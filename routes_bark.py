# -*- coding: utf-8 -*-
"""Bark 推送（iPhone / Bark App）—— v2.1.3，v2.1.5 增强。

设计要点：
- 每个用户在自己账号菜单 →「消息推送（Bark）」里填写设备 Key（可粘贴完整推送地址自动识别），
  只接收与自己有关的通知；自建 bark-server 可同时填写服务器地址（默认 https://api.day.app）。
- 推送在后台队列线程里异步发送（超时 6 秒、失败重试 1 次），绝不阻塞业务请求；
  每次发送结果写入 bark_logs（保留最近 200 条），管理员可查看。
- 事件（可在个人设置里逐项开关）：
  approval    审批提醒：待我审批 / 审批通过 / 被退回 / 待办理 / 办理完成
  summary     每日待办摘要：每天定时把本人待办汇总推送一条
  cert        证件到期提醒（管理员）：到期前 90 / 30 / 7 天及已过期各提醒一次
  security    登录安全提醒（管理员）：同一用户名 15 分钟内连续登录失败 5 次
  backup_ok   备份成功提醒（管理员）：自动 / 手动备份完成时提醒（v2.1.5 起独立选项）
  backup_fail 备份失败提醒（管理员）：自动 / 手动备份失败或部分失败时提醒（v2.1.5 起独立选项）
  system      系统升级提示（管理员）：升级前（命令行 --bark-upgrade-note pre）与升级后（首次启动检测到版本变化）
  旧版事件串里的 "backup" 自动展开为 backup_ok + backup_fail（兼容旧库 / 旧前端）。
- 推送声音（v2.1.5）：每用户可选内置 Bark 提示音（user_bark.sound，空 = 系统默认），随 `/push` 的 `sound` 字段发送。
- 推送图标（v2.1.5）：默认使用公司品牌 Logo（系统设置 → 品牌设置，未自定义时为内置默认 Logo），
  随 `/push` 的 `icon` 字段发送绝对地址；地址前缀取管理员配置的「外网访问地址」（bark_config.public_base），
  未配置时不附带 icon（使用 Bark 默认图标）。
- 调度线程只在单进程启动一次（app.main() 调用 start_scheduler），每天到点各执行一次（错过后当天补发）。
"""
import ipaddress
import json
import queue
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

from flask import Blueprint, jsonify, request, session

from db import db_session, now_str

bp = Blueprint("bark", __name__)

DEFAULT_SERVER = "https://api.day.app"
GROUP = "ahjk"
LOG_KEEP = 200

# (key, 名称, 说明, 是否仅管理员)
EVENTS = [
    ("approval", "审批提醒", "有新待办、审批通过 / 被退回、待办理与办理完成", False),
    ("summary", "每日待办摘要", "每天定时推送一条本人的待办汇总", False),
    ("cert", "证件到期提醒", "证件到期前 90 / 30 / 7 天及已过期时提醒管理员", True),
    ("security", "登录安全提醒", "同一账号连续登录失败时提醒管理员", True),
    ("backup_ok", "备份成功提醒", "自动 / 手动备份完成时提醒管理员（成功单独一项）", True),
    ("backup_fail", "备份失败提醒", "自动 / 手动备份失败或部分失败时提醒管理员（失败单独一项）", True),
    ("system", "系统升级提示", "系统升级前与升级完成后提醒管理员", True),
]
EVENT_KEYS = [e[0] for e in EVENTS]
ADMIN_ONLY_EVENTS = {e[0] for e in EVENTS if e[3]}
# 旧版事件别名（v2.1.3 的 backup 一项拆为成功 / 失败两项）
_LEGACY_EVENT_ALIASES = {"backup": ("backup_ok", "backup_fail")}

# 内置推送声音（Bark `sound` 字段，空 = 系统默认，不发送该字段）
SOUNDS = [
    ("", "系统默认（Bark 默认提示音）"),
    ("bell", "Bell · 铃音"),
    ("alarm", "Alarm · 警报"),
    ("anticipate", "Anticipate · 预示"),
    ("birdsong", "Birdsong · 鸟鸣"),
    ("chime", "Chime · 钟声"),
    ("electronic", "Electronic · 电子音"),
    ("horn", "Horn · 号角"),
    ("keys", "Keys · 琴键"),
    ("minuet", "Minuet · 小步舞曲"),
    ("piano", "Piano · 钢琴"),
    ("popcorn", "Popcorn · 爆米花"),
    ("robot", "Robot · 机器人"),
    ("signal", "Signal · 信号"),
    ("sparkle", "Sparkle · 星光"),
    ("sunny", "Sunny · 阳光"),
    ("suspense", "Suspense · 悬疑"),
    ("twinkle", "Twinkle · 闪烁"),
    ("silence", "Silence · 静音"),
]
SOUND_KEYS = {k for k, _ in SOUNDS}

DEFAULT_GLOBAL = {
    "summary_time": "08:30",
    "cert_time": "09:00",
    "last_summary_date": "",
    "last_cert_date": "",
    "public_base": "",
}
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_SERVER_RE = re.compile(r"^https?://[^\s/?#]+(/[^\s?#]*)?$")
_KEY_RE = re.compile(r"^[A-Za-z0-9_.\-]{4,128}$")

LOGIN_FAIL_THRESHOLD = 5      # 同一用户名连续失败次数阈值
LOGIN_FAIL_WINDOW_MIN = 15    # 统计时间窗（分钟）
LOGIN_ALERT_CD_MIN = 30       # 同一用户名两次安全提醒的最小间隔（分钟）

_app_version = ""
_version_checked = False
_sched_started = threading.Event()

# ---------------------------------------------------------------------------
# 异步发送队列
# ---------------------------------------------------------------------------
_q = queue.Queue(maxsize=500)
_worker_started = threading.Event()
_worker_lock = threading.Lock()


def _ensure_worker():
    if _worker_started.is_set():
        return
    with _worker_lock:
        if _worker_started.is_set():
            return
        _worker_started.set()
        t = threading.Thread(target=_worker_loop, name="ahjk-bark-push", daemon=True)
        t.start()


def _enqueue(item):
    try:
        _ensure_worker()
        _q.put_nowait(item)
    except Exception:  # noqa: BLE001
        pass


def _worker_loop():
    while True:
        item = _q.get()
        try:
            _deliver(item)
        except Exception as e:  # noqa: BLE001
            print(f"[bark] 推送线程异常：{e}", flush=True)
        finally:
            _q.task_done()


def wait_queue(timeout=8.0):
    """等待队列中已入队的推送全部处理完（测试 / 升级前提示用）。"""
    deadline = time.time() + timeout
    while getattr(_q, "unfinished_tasks", 0) > 0 and time.time() < deadline:
        time.sleep(0.05)
    return getattr(_q, "unfinished_tasks", 0) == 0


# ---------------------------------------------------------------------------
# 配置规范化 / 读写
# ---------------------------------------------------------------------------
def _default_events(is_admin):
    return [k for k in EVENT_KEYS if is_admin or k not in ADMIN_ONLY_EVENTS]


def _expand_events(got):
    out = set()
    for k in got:
        if k in _LEGACY_EVENT_ALIASES:
            out.update(_LEGACY_EVENT_ALIASES[k])
        else:
            out.add(k)
    return out


def _split_events(raw):
    if isinstance(raw, (list, tuple, set)):
        got = {str(x).strip() for x in raw}
    else:
        got = {x.strip() for x in str(raw or "").split(",") if x.strip()}
    got = _expand_events(got)
    return [k for k in EVENT_KEYS if k in got]


def _norm_events(raw, is_admin):
    if isinstance(raw, str):
        items = [x.strip() for x in raw.split(",")]
    elif isinstance(raw, (list, tuple, set)):
        items = [str(x).strip() for x in raw]
    else:
        items = []
    wanted = _expand_events(items)
    return [k for k in EVENT_KEYS if k in wanted and (is_admin or k not in ADMIN_ONLY_EVENTS)]


def _norm_sound(raw):
    s = str(raw or "").strip().lower()
    if not s:
        return ""
    if s not in SOUND_KEYS:
        raise ValueError("推送声音选项无效，请从下拉列表中选择")
    return s


def _norm_key(raw):
    key = urllib.parse.unquote(str(raw or "").strip()).strip("/")
    if not key:
        return ""
    if not _KEY_RE.match(key):
        raise ValueError("设备 Key 格式不正确：应在 Bark App 首页复制（仅字母、数字、- _ . 组成）")
    return key


def _norm_server(raw):
    s = str(raw or "").strip().rstrip("/")
    if not s:
        return ""
    if len(s) > 200:
        raise ValueError("Bark 服务器地址过长")
    if s.lower().endswith("/push"):
        s = s[:-5].rstrip("/")
    if not _SERVER_RE.match(s):
        raise ValueError("Bark 服务器地址格式不正确（示例：https://api.day.app）")
    return s


def _parse_key_and_server(raw_key, raw_server):
    """支持直接粘贴完整推送地址（https://api.day.app/设备Key/...）：自动拆出设备 Key 与服务器地址。"""
    key = str(raw_key or "").strip()
    server = str(raw_server or "").strip()
    if key.lower().startswith(("http://", "https://")):
        try:
            u = urllib.parse.urlparse(key)
            segs = [s for s in (u.path or "").split("/") if s]
            if u.scheme in ("http", "https") and u.netloc and segs:
                if not server:
                    server = f"{u.scheme}://{u.netloc}"
                key = urllib.parse.unquote(segs[0])
        except ValueError:
            pass
    return key, server


def _meta_get(conn, key):
    row = conn.execute("SELECT value FROM app_meta WHERE key=?", (key,)).fetchone()
    return (row["value"] if row else "") or ""


def _meta_set(conn, key, value):
    conn.execute("INSERT OR REPLACE INTO app_meta(key, value) VALUES (?, ?)", (key, str(value)))


def _load_json_meta(conn, key, default):
    raw = _meta_get(conn, key)
    if not raw:
        return default
    try:
        v = json.loads(raw)
    except (TypeError, ValueError):
        return default
    return v if isinstance(v, type(default)) else default


def _save_json_meta(conn, key, value):
    _meta_set(conn, key, json.dumps(value, ensure_ascii=False))


def load_global(conn):
    cfg = dict(DEFAULT_GLOBAL)
    raw = _load_json_meta(conn, "bark_config", {})
    for k in DEFAULT_GLOBAL:
        v = raw.get(k)
        if isinstance(v, str) and v.strip():
            cfg[k] = v.strip()
    for k in ("summary_time", "cert_time"):
        if not _HHMM_RE.match(cfg[k]):
            cfg[k] = DEFAULT_GLOBAL[k]
    return cfg


def write_global(conn, cfg):
    data = {k: str(cfg.get(k) or "") for k in DEFAULT_GLOBAL}
    _save_json_meta(conn, "bark_config", data)


def _get_row(conn, uid):
    return conn.execute("SELECT * FROM user_bark WHERE user_id=?", (int(uid),)).fetchone()


def _norm_public_base(raw):
    """外网访问地址（用于拼接推送图标绝对地址）：空或 http(s)://host[:port][/path]，去掉末尾斜杠。"""
    s = str(raw or "").strip().rstrip("/")
    if not s:
        return ""
    if len(s) > 200:
        raise ValueError("外网访问地址过长")
    if not _SERVER_RE.match(s):
        raise ValueError("外网访问地址格式不正确（示例：https://oa.example.com:8443）")
    return s


def _guess_public_base():
    """从当前请求推导外网访问地址；Host 为本机 / 内网地址或 IP 时返回空串（手机流量下不可达）。"""
    try:
        proto = (request.headers.get("X-Forwarded-Proto") or request.scheme or "http").split(",")[0].strip().lower()
        host = (request.headers.get("X-Forwarded-Host") or request.headers.get("Host") or request.host or "").split(",")[0].strip()
    except Exception:  # noqa: BLE001
        return ""
    if proto not in ("http", "https") or not host:
        return ""
    if not re.match(r"^[A-Za-z0-9.\-:\[\]]+$", host):
        return ""
    hname = host.lower()
    if hname.startswith("["):
        hname = hname.split("]")[0].lstrip("[")
    elif ":" in hname:
        hname = hname.rsplit(":", 1)[0]
    if not hname or hname == "localhost" or hname.endswith(".local") or hname.endswith(".localhost"):
        return ""
    try:
        ip = ipaddress.ip_address(hname)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified:
            return ""
    except ValueError:
        pass
    return f"{proto}://{host}"


def _brand_logo_rel(conn):
    """公司品牌 Logo 的相对地址（自定义图标带版本参数，未自定义时为内置默认图标）。"""
    try:
        from routes_auth import brand_logo_url, read_brand_config
        return brand_logo_url(read_brand_config(conn))
    except Exception:  # noqa: BLE001
        return "/static/img/logo.png"


def _brand_icon_url(conn, base=""):
    """Bark 推送图标绝对地址：外网基地址 + 公司 Logo 相对地址；未配置外网地址时返回空串。"""
    b = str(base or "").strip().rstrip("/")
    if not b:
        return ""
    return b + _brand_logo_rel(conn)


def _settings_payload(conn, u, is_admin):
    row = _get_row(conn, u["id"])
    g = load_global(conn)
    if row is not None:
        events = _split_events(row["events"])
        if not is_admin:
            events = [e for e in events if e not in ADMIN_ONLY_EVENTS]
    else:
        events = _default_events(is_admin)
    sound = ""
    if row is not None:
        try:
            sound = _norm_sound(row["sound"])
        except Exception:  # noqa: BLE001
            sound = ""
    stored_base = (g.get("public_base") or "").strip()
    shown_base = stored_base
    if is_admin and not shown_base:
        shown_base = _guess_public_base()
    last = conn.execute(
        "SELECT * FROM bark_logs WHERE user_id=? ORDER BY id DESC LIMIT 1", (u["id"],)
    ).fetchone()
    out = {
        "configured": row is not None,
        "enabled": bool(row["enabled"]) if row is not None else True,
        "server": (row["server"] if row is not None else "") or "",
        "default_server": DEFAULT_SERVER,
        "device_key": (row["device_key"] if row is not None else "") or "",
        "has_key": bool(row["device_key"]) if row is not None else False,
        "sound": sound,
        "sounds_catalog": [{"key": k, "label": lb} for (k, lb) in SOUNDS],
        "brand_logo_path": _brand_logo_rel(conn),
        "icon_url": _brand_icon_url(conn, shown_base),
        "events": events,
        "events_catalog": [
            {"key": k, "label": lb, "desc": ds, "admin_only": ao}
            for (k, lb, ds, ao) in EVENTS if is_admin or not ao
        ],
        "is_admin": bool(is_admin),
        "summary_time": g["summary_time"],
        "cert_time": g["cert_time"] if is_admin else "",
        "public_base": shown_base if is_admin else "",
        "last_push": ({
            "ok": bool(last["ok"]), "event": last["event"], "title": last["title"],
            "detail": last["detail"], "created_at": last["created_at"],
        } if last else None),
    }
    return out


# ---------------------------------------------------------------------------
# 发送
# ---------------------------------------------------------------------------
def _send(server, key, title, body, level="active", timeout=6, sound="", icon=""):
    """向 Bark 服务器发一条推送；返回 (ok, detail)。不抛异常（网络异常作为失败返回）。"""
    base = (server or "").strip().rstrip("/") or DEFAULT_SERVER
    url = base + "/push"
    if level in ("warn", "error", "urgent"):
        bark_level = "timeSensitive"
    elif level == "passive":
        bark_level = "passive"
    else:
        bark_level = "active"
    payload = {
        "device_key": (key or "").strip(),
        "title": (title or "")[:80],
        "body": (body or "")[:600],
        "group": GROUP,
        "level": bark_level,
    }
    snd = str(sound or "").strip()
    if snd:
        payload["sound"] = snd
    ic = str(icon or "").strip()
    if ic:
        payload["icon"] = ic
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json; charset=utf-8", "User-Agent": "ahjk-finance-bark/1.0"}
    last_err = ""
    for attempt in (1, 2):
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read(4096).decode("utf-8", "replace")
                try:
                    j = json.loads(raw)
                except ValueError:
                    j = None
                code = None
                if isinstance(j, dict):
                    try:
                        code = int(j.get("code") or 0)
                    except (TypeError, ValueError):
                        code = None
                if resp.status == 200 and (j is None or code == 200):
                    return True, "ok"
                msg = (j.get("message") if isinstance(j, dict) else "") or raw[:120] or f"HTTP {resp.status}"
                return False, f"Bark 返回失败：{msg}（code={code if code is not None else resp.status}）"
        except urllib.error.HTTPError as e:
            err_body = ""
            try:
                err_body = e.read(300).decode("utf-8", "replace")
            except Exception:  # noqa: BLE001
                pass
            try:
                ej = json.loads(err_body)
                emsg = ej.get("message") if isinstance(ej, dict) else ""
            except ValueError:
                emsg = ""
            last_err = f"HTTP {e.code}：{emsg or err_body[:120]}"
            if 400 <= e.code < 500:
                return False, f"Bark 拒绝请求（请检查设备 Key 是否正确）：{last_err}"
        except urllib.error.URLError as e:
            last_err = f"无法连接 Bark 服务器：{getattr(e, 'reason', e)}"[:180]
        except (OSError, ValueError) as e:
            last_err = f"无法连接 Bark 服务器：{e}"[:180]
        if attempt == 1:
            time.sleep(1.0)
    return False, last_err or "无法连接 Bark 服务器"


def _record_log(conn, uid, username, event, title, body, ok, detail):
    conn.execute(
        "INSERT INTO bark_logs(user_id, username, event, title, body, ok, detail, created_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (int(uid), (username or "")[:64], event, (title or "")[:120], (body or "")[:300],
         1 if ok else 0, (detail or "")[:200], now_str()),
    )
    conn.execute(
        "DELETE FROM bark_logs WHERE id NOT IN (SELECT id FROM bark_logs ORDER BY id DESC LIMIT ?)",
        (LOG_KEEP,),
    )


def _deliver(item):
    uid = int(item.get("uid") or 0)
    if uid <= 0:
        return
    with db_session() as conn:
        row = conn.execute("SELECT * FROM user_bark WHERE user_id=?", (uid,)).fetchone()
        u = conn.execute("SELECT id, username, role FROM users WHERE id=?", (uid,)).fetchone()
        icon = ""
        if row:
            try:
                icon = _brand_icon_url(conn, load_global(conn).get("public_base") or "")
            except Exception:  # noqa: BLE001
                icon = ""
    if not row or not u or not row["enabled"]:
        return
    ev = item.get("event") or ""
    events = _split_events(row["events"])
    if ev not in events:
        return
    if ev in ADMIN_ONLY_EVENTS and u["role"] != "admin":
        return
    key = (row["device_key"] or "").strip()
    if not key:
        return
    server = (row["server"] or "").strip() or DEFAULT_SERVER
    title = item.get("title") or ""
    body = item.get("body") or ""
    try:
        sound = _norm_sound(row["sound"]) if "sound" in row.keys() else ""
    except Exception:  # noqa: BLE001
        sound = ""
    try:
        ok, detail = _send(server, key, title, body, level=item.get("level") or "active",
                           sound=sound, icon=icon)
    except Exception as e:  # noqa: BLE001
        ok, detail = False, f"发送异常：{e}"[:200]
    try:
        with db_session() as conn:
            _record_log(conn, uid, u["username"], ev, title, body, ok, detail)
    except Exception:  # noqa: BLE001
        pass


def notify_user(uid, event, title, body, level="active"):
    """给某个用户入队一条推送（异步；发送前再按该用户最新设置过滤事件 / 开关）。"""
    try:
        uid = int(uid or 0)
        if uid <= 0:
            return
        _enqueue({"uid": uid, "event": event, "title": title, "body": body, "level": level})
    except Exception:  # noqa: BLE001
        pass


def notify_admins(event, title, body, level="active", exclude_uid=None):
    """给所有管理员入队一条推送（管理员各自可在个人设置里开关对应事件）。"""
    try:
        with db_session() as conn:
            ids = [r["id"] for r in conn.execute("SELECT id FROM users WHERE role='admin'").fetchall()]
    except Exception:  # noqa: BLE001
        return
    ex = int(exclude_uid or 0)
    for uid in ids:
        if int(uid) == ex:
            continue
        _enqueue({"uid": uid, "event": event, "title": title, "body": body, "level": level})


# ---------------------------------------------------------------------------
# 业务事件：审批 / 登录安全 / 备份 / 升级
# ---------------------------------------------------------------------------
def notify_approval(uid, stage, kind_label, no, applicant="", project="", amount=0,
                    comment="", actor="", hint=""):
    """审批流转推送（事件 approval）。
    stage: approve 新申请待审批 / next 上一节点已同意待审批 / resubmit 退回后重新提交待审批 /
           adjust 管理员调整审批人待审批 / handle 审批通过待办理 / approved 申请已审批通过 /
           rejected 申请被退回 / done 办理完成
    """
    try:
        uid = int(uid or 0)
        if uid <= 0:
            return
        base = "｜".join([x for x in (str(no or "").strip(), str(project or "").strip()) if x])
        amt_txt = ""
        try:
            a = float(amount or 0)
            if a > 0:
                amt_txt = f"金额 ¥{a:,.2f}"
        except (TypeError, ValueError):
            amt_txt = ""
        label = kind_label or "审批"
        if stage == "approve":
            title = f"待您审批 · {label}"
            body = f"{applicant} 提交了{label}" + (f"（{base}）" if base else "") + (f"，{amt_txt}" if amt_txt else "") + "，请及时处理。"
        elif stage == "next":
            title = f"待您审批 · {label}"
            body = f"{applicant} 的{label}已通过上一节点" + (f"，{base}" if base else "") + (f"，{amt_txt}" if amt_txt else "") + "，请继续审批。"
        elif stage == "resubmit":
            title = f"待您审批 · {label}"
            body = f"{applicant} 已修改并重新提交{label}" + (f"（{base}）" if base else "") + "，请重新审批。"
        elif stage == "adjust":
            title = f"待您审批 · {label}"
            body = f"{applicant} 的{label}已调整审批流程" + (f"（{base}）" if base else "") + "，请您审批。"
        elif stage == "handle":
            title = f"待办理 · {label}"
            body = f"{applicant} 的{label}已审批通过" + (f"（{base}）" if base else "") + (f"，{amt_txt}" if amt_txt else "") + "，请及时办理。"
        elif stage == "approved":
            title = f"审批通过 · {label}"
            body = f"您提交的{label}" + (f"（{base}）" if base else "") + "已通过全部审批" + (hint or "。")
        elif stage == "rejected":
            title = f"申请被退回 · {label}"
            body = f"您提交的{label}" + (f"（{base}）" if base else "") + (f"被 {actor} 退回" if actor else "被退回") + (f"：{comment}" if comment else "") + "。请修改后重新提交。"
        elif stage == "done":
            title = f"办理完成 · {label}"
            body = f"您申请的{label}" + (f"（{base}）" if base else "") + "已办理完成。"
        else:
            title = label
            body = base
        notify_user(uid, "approval", title, body[:500], level="active")
    except Exception:  # noqa: BLE001
        pass


def notify_finance_handlers(exclude_uid, kind_label, no, applicant="", project="", amount=0):
    """财务类申请审批全部通过后，通知管理员及财务部人员办理（与首页「财务部待办事项」口径一致）。"""
    try:
        with db_session() as conn:
            ids = {int(r["id"]) for r in conn.execute("SELECT id FROM users WHERE role='admin'").fetchall()}
            for r in conn.execute("SELECT DISTINCT user_id FROM user_departments WHERE dept='财务部'").fetchall():
                ids.add(int(r["user_id"]))
        ex = int(exclude_uid or 0)
        for uid in sorted(ids):
            if uid == ex:
                continue
            notify_approval(uid, "handle", kind_label, no, applicant=applicant, project=project, amount=amount)
    except Exception:  # noqa: BLE001
        pass


def on_login_failure(conn, username, ip=""):
    """登录失败后调用（与调用方共用 conn，避免嵌套写事务）：
    同一用户名 15 分钟内连续失败 ≥5 次且窗口内没有成功登录 → 推送管理员（同一用户名 30 分钟内只提醒一次）。"""
    try:
        uname = str(username or "").strip()[:64]
        if not uname:
            return
        now = datetime.now()
        since = (now - timedelta(minutes=LOGIN_FAIL_WINDOW_MIN)).strftime("%Y-%m-%d %H:%M:%S")
        cnt = conn.execute(
            "SELECT COUNT(*) FROM login_logs WHERE username=? AND success=0 AND created_at>=?",
            (uname, since),
        ).fetchone()[0]
        if cnt < LOGIN_FAIL_THRESHOLD:
            return
        ok_cnt = conn.execute(
            "SELECT COUNT(*) FROM login_logs WHERE username=? AND success=1 AND created_at>=?",
            (uname, since),
        ).fetchone()[0]
        if ok_cnt > 0:
            return
        alerts = _load_json_meta(conn, "bark_login_alert", {})
        last = str(alerts.get(uname) or "")
        if last:
            try:
                lt = datetime.strptime(last, "%Y-%m-%d %H:%M:%S")
                if (now - lt).total_seconds() < LOGIN_ALERT_CD_MIN * 60:
                    return
            except ValueError:
                pass
        alerts[uname] = now.strftime("%Y-%m-%d %H:%M:%S")
        cutoff = (now - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
        alerts = {k: v for k, v in alerts.items() if isinstance(v, str) and v >= cutoff}
        _save_json_meta(conn, "bark_login_alert", alerts)
        notify_admins(
            "security",
            "登录安全提醒",
            f"账号「{uname}」在 {LOGIN_FAIL_WINDOW_MIN} 分钟内连续登录失败 {cnt} 次"
            + (f"（最近来源 IP：{ip}）" if ip else "")
            + "，请确认是否为本人操作，必要时及时修改密码。",
            level="warn",
        )
    except Exception:  # noqa: BLE001
        pass


def notify_backup_result(status, message="", filename="", trigger="auto"):
    """备份结果推送（仅管理员）：成功 → backup_ok；失败或部分成功 → backup_fail（v2.1.5 拆为两个独立开关）。"""
    try:
        trig = "手动" if trigger == "manual" else "自动"
        if status == "ok":
            event = "backup_ok"
            title = f"{trig}备份成功"
            level = "active"
        elif status == "partial":
            event = "backup_fail"
            title = f"{trig}备份部分成功"
            level = "warn"
        else:
            event = "backup_fail"
            title = f"{trig}备份失败"
            level = "warn"
        body = str(message or "").strip()
        if filename and status != "error":
            body += f"（文件：{filename}）"
        notify_admins(event, title, body[:500] or title, level=level)
    except Exception:  # noqa: BLE001
        pass


def _check_version_notice():
    """启动后检测版本变化：与上次记录的版本不同 → 推送管理员「已升级」。首次安装只记录不推送。"""
    ver = (_app_version or "").strip().lstrip("vV")
    if not ver:
        return
    with db_session() as conn:
        old = (_meta_get(conn, "bark_app_version") or "").strip().lstrip("vV")
        if old == ver:
            return
        _meta_set(conn, "bark_app_version", ver)
    if old:
        notify_admins(
            "system",
            f"系统已升级至 v{ver}",
            f"版本已由 v{old} 升级到 v{ver}，升级已完成，服务已恢复运行。",
            level="active",
        )


def send_upgrade_pre(target_version=""):
    """升级前提示（升级脚本在停止服务前调用：python app.py --bark-upgrade-note pre 新版本号）。"""
    tv = str(target_version or "").strip().lstrip("vV")
    body = (f"系统即将升级到 v{tv}，升级期间将短暂无法访问，请耐心等待升级完成。"
            if tv else "系统即将进行升级，升级期间将短暂无法访问，请耐心等待升级完成。")
    notify_admins("system", "系统升级提醒", body, level="warn")
    return wait_queue(8.0)


# ---------------------------------------------------------------------------
# 定时任务：每日待办摘要 / 证件到期提醒
# ---------------------------------------------------------------------------
def _parse_ymd(text):
    s = str(text or "").strip()[:10]
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        return None


def _cert_level(days):
    if days < 0:
        return "expired"
    if days <= 7:
        return "7"
    if days <= 30:
        return "30"
    if days <= 90:
        return "90"
    return ""


def _collect_certs(conn, today):
    items = []
    bases = set()
    rows = conn.execute(
        "SELECT c.id, c.name, c.cert_no, c.expiry_date, COALESCE(co.name,'') AS company_name "
        "FROM cert_company c LEFT JOIN companies co ON co.id=c.company_id "
        "WHERE COALESCE(c.long_term,0)=0 AND COALESCE(c.expiry_date,'')<>''"
    ).fetchall()
    for r in rows:
        exp = _parse_ymd(r["expiry_date"])
        if not exp:
            continue
        days = (exp - today).days
        base = f"company:{r['id']}:{exp.isoformat()}"
        bases.add(base)
        items.append({
            "base": base, "level": _cert_level(days), "days": days, "expiry": exp.isoformat(),
            "name": (r["name"] or "").strip() or "未命名证书",
            "company": (r["company_name"] or "").strip(),
        })
    rows = conn.execute(
        "SELECT p.id, p.name, p.cert_type, p.expiry_date, COALESCE(co.name,'') AS company_name "
        "FROM cert_person p LEFT JOIN companies co ON co.id=p.company_id "
        "WHERE COALESCE(p.long_term,0)=0 AND COALESCE(p.expiry_date,'')<>''"
    ).fetchall()
    for r in rows:
        exp = _parse_ymd(r["expiry_date"])
        if not exp:
            continue
        days = (exp - today).days
        base = f"person:{r['id']}:{exp.isoformat()}"
        bases.add(base)
        nm = (r["name"] or "").strip() or "未命名人员"
        ct = (r["cert_type"] or "").strip()
        items.append({
            "base": base, "level": _cert_level(days), "days": days, "expiry": exp.isoformat(),
            "name": f"{nm}（{ct}）" if ct else nm,
            "company": (r["company_name"] or "").strip(),
        })
    return items, bases


def _run_cert_check(today_str):
    """检查证件到期（90 / 30 / 7 天与已过期各提醒一次，按证件 + 有效期 + 档位去重）。

    返回本次新提醒数量；当前没有任何管理员开启「证件到期提醒」时返回 None（不消费状态，
    待有人开启后当天即可补发）。
    """
    today = _parse_ymd(today_str) or date.today()
    fresh = []
    with db_session() as conn:
        admins = conn.execute(
            "SELECT u.id, b.events FROM users u JOIN user_bark b ON b.user_id=u.id "
            "WHERE b.enabled=1 AND u.role='admin'"
        ).fetchall()
        if not any("cert" in _split_events(a["events"]) for a in admins):
            return None
        items, bases = _collect_certs(conn, today)
        state = _load_json_meta(conn, "bark_cert_state", {})
        new_state = {k: v for k, v in state.items() if any(k.startswith(b + ":") for b in bases)}
        for it in items:
            lv = it["level"]
            if not lv:
                continue
            k = it["base"] + ":" + lv
            if k in state:
                continue
            new_state[k] = today_str
            fresh.append(it)
        if new_state != state:
            _save_json_meta(conn, "bark_cert_state", new_state)
    if not fresh:
        return 0
    fresh.sort(key=lambda x: x["days"])
    lines = []
    for it in fresh[:8]:
        tail = f"已过期 {abs(it['days'])} 天" if it["days"] < 0 else f"剩 {it['days']} 天"
        prefix = (it["company"] + " · ") if it["company"] else ""
        lines.append(f"{prefix}{it['name']}（{it['expiry']} 到期，{tail}）")
    if len(fresh) > 8:
        lines.append(f"等共 {len(fresh)} 项，请打开证书统计查看")
    urgent = any(it["days"] <= 30 for it in fresh)
    notify_admins(
        "cert",
        f"证件到期提醒（{len(fresh)} 项）",
        "\n".join(lines),
        level="warn" if urgent else "active",
    )
    return len(fresh)


def _run_daily_summary(today_str):
    """给已开启「每日待办摘要」的用户各推一条本人待办汇总（口径同首页待办 todos_for_home）；无待办不推送。

    返回实际推送人数；当前没有启用推送且勾选「每日待办摘要」的用户时返回 None（不占当天名额，
    待有人开启后当天即可补发）。
    """
    try:
        from routes_approval import todos_for_home
    except Exception:  # noqa: BLE001
        return 0
    sent = 0
    with db_session() as conn:
        users = conn.execute(
            "SELECT u.*, b.events AS bark_events FROM users u JOIN user_bark b ON b.user_id=u.id "
            "WHERE b.enabled=1"
        ).fetchall()
        if not any("summary" in _split_events(u["bark_events"]) for u in users):
            return None
        companies = conn.execute("SELECT id, name FROM companies ORDER BY id").fetchall()
    for u in users:
        try:
            if "summary" not in _split_events(u["bark_events"]):
                continue
            parts = []
            total = 0
            with db_session() as conn:
                for c in companies:
                    t = todos_for_home(conn, c["id"], u)
                    n_appr = len(t.get("approval") or [])
                    n_fin = len(t.get("finance") or [])
                    n_pur = len(t.get("purchase") or [])
                    n = n_appr + n_fin + n_pur
                    if not n:
                        continue
                    total += n
                    sub = []
                    if n_appr:
                        sub.append(f"待审批 {n_appr}")
                    if n_fin:
                        sub.append(f"财务待办 {n_fin}")
                    if n_pur:
                        sub.append(f"采购待收货 {n_pur}")
                    text = "、".join(sub)
                    if len(companies) > 1:
                        text = f"{(c['name'] or '公司')}：{text}"
                    parts.append(text)
            if not total:
                continue
            body = "；".join(parts) + f"。共 {total} 项待办，请及时处理。"
            notify_user(u["id"], "summary", "每日待办汇总", body, level="active")
            sent += 1
        except Exception:  # noqa: BLE001
            continue
    return sent


def _tick(now=None):
    """调度一次：启动版本提示 + 每日摘要 + 证件到期检查（同一天只执行一次，错过时间点当天补发）。"""
    global _version_checked
    now = now or datetime.now()
    today = now.strftime("%Y-%m-%d")
    hhmm = now.strftime("%H:%M")
    if not _version_checked:
        _version_checked = True
        try:
            _check_version_notice()
        except Exception as e:  # noqa: BLE001
            print(f"[bark] 版本变更提示异常：{e}", flush=True)
    do_summary = False
    do_cert = False
    with db_session() as conn:
        cfg = load_global(conn)
        if cfg.get("summary_time") and hhmm >= cfg["summary_time"] and cfg.get("last_summary_date") != today:
            do_summary = True
        if cfg.get("cert_time") and hhmm >= cfg["cert_time"] and cfg.get("last_cert_date") != today:
            do_cert = True
    changed = False
    if do_summary:
        res = _run_daily_summary(today)
        if res is not None:
            cfg["last_summary_date"] = today
            changed = True
    if do_cert:
        res = _run_cert_check(today)
        if res is not None:
            cfg["last_cert_date"] = today
            changed = True
    if changed:
        with db_session() as conn:
            write_global(conn, cfg)
    return {"summary": do_summary, "cert": do_cert}


def _scheduler_loop():
    time.sleep(20)
    while True:
        try:
            _tick()
        except Exception as e:  # noqa: BLE001
            print(f"[bark] 调度线程异常：{e}", flush=True)
        time.sleep(30)


def start_scheduler(app_version=""):
    """启动 Bark 推送调度线程（每日摘要 / 证件到期 / 升级后提示；单进程只启动一次）。"""
    global _app_version
    v = str(app_version or "").strip()
    if v:
        _app_version = v
    if _sched_started.is_set():
        return
    _sched_started.set()
    t = threading.Thread(target=_scheduler_loop, name="ahjk-bark-scheduler", daemon=True)
    t.start()


# ---------------------------------------------------------------------------
# 个人设置接口（所有登录用户）
# ---------------------------------------------------------------------------
@bp.get("/api/me/bark")
def api_me_bark_get():
    uid = int(session.get("uid") or 0)
    with db_session() as conn:
        u = conn.execute("SELECT id, username, role FROM users WHERE id=?", (uid,)).fetchone()
        if not u:
            raise ValueError("请先登录后再操作")
        is_admin = u["role"] == "admin"
        payload = _settings_payload(conn, u, is_admin)
    return jsonify(ok=True, **payload)


@bp.post("/api/me/bark")
def api_me_bark_save():
    data = request.get_json(silent=True) or {}
    uid = int(session.get("uid") or 0)
    with db_session() as conn:
        u = conn.execute("SELECT id, username, role FROM users WHERE id=?", (uid,)).fetchone()
        if not u:
            raise ValueError("请先登录后再操作")
        is_admin = u["role"] == "admin"
        old = _get_row(conn, uid)
        raw_key = data.get("device_key") if "device_key" in data else (old["device_key"] if old else "")
        raw_server = data.get("server") if "server" in data else (old["server"] if old else "")
        raw_enabled = data.get("enabled") if "enabled" in data else (bool(old["enabled"]) if old else True)
        raw_events = data.get("events") if "events" in data else (old["events"] if old else _default_events(is_admin))
        raw_sound = data.get("sound") if "sound" in data else ((old["sound"] if "sound" in old.keys() else "") if old else "")
        key, server = _parse_key_and_server(raw_key, raw_server)
        key = _norm_key(key)
        server = _norm_server(server)
        enabled = 1 if raw_enabled else 0
        events = _norm_events(raw_events, is_admin)
        sound = _norm_sound(raw_sound)
        if enabled and not key:
            raise ValueError("请填写 Bark 设备 Key（在 iPhone 的 Bark App 首页复制）")
        if enabled and not events:
            raise ValueError("请至少开启一项推送内容")
        ts = now_str()
        conn.execute(
            "INSERT OR REPLACE INTO user_bark(user_id, server, device_key, enabled, events, sound, updated_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (uid, server, key, enabled, ",".join(events), sound, ts),
        )
        payload = _settings_payload(conn, u, is_admin)
    return jsonify(ok=True, **payload)


@bp.post("/api/me/bark/test")
def api_me_bark_test():
    """发送测试推送：优先使用请求里刚填写的 Key / 服务器 / 声音（未保存也可测试）。"""
    data = request.get_json(silent=True) or {}
    uid = int(session.get("uid") or 0)
    with db_session() as conn:
        u = conn.execute("SELECT id, username, role FROM users WHERE id=?", (uid,)).fetchone()
        if not u:
            raise ValueError("请先登录后再操作")
        old = _get_row(conn, uid)
        raw_key = data.get("device_key") if str(data.get("device_key") or "").strip() else (
            old["device_key"] if old else "")
        raw_server = data.get("server") if "server" in data else (old["server"] if old else "")
        if not str(raw_key or "").strip():
            return jsonify(ok=False, message="请先填写 Bark 设备 Key 再测试")
        raw_sound = data.get("sound") if "sound" in data else ((old["sound"] if "sound" in old.keys() else "") if old else "")
        key, server = _parse_key_and_server(raw_key, raw_server)
        key = _norm_key(key)
        server = _norm_server(server) or DEFAULT_SERVER
        sound = _norm_sound(raw_sound)
        if "public_base" in data and u["role"] == "admin":
            # 管理员在弹窗里刚填（未保存）的外网访问地址也可用于本次测试图标，与预览保持一致
            base = _norm_public_base(data.get("public_base"))
        else:
            base = (load_global(conn).get("public_base") or "").strip() or _guess_public_base()
        icon = _brand_icon_url(conn, base)
        username = u["username"]
    title = "企业办公系统 · 推送测试"
    body = "这是一条测试通知，收到说明 Bark 推送配置正确。"
    ok, detail = _send(server, key, title, body, level="active", sound=sound, icon=icon)
    try:
        with db_session() as conn:
            _record_log(conn, uid, username, "test", title, body, ok, detail)
    except Exception:  # noqa: BLE001
        pass
    msg = "测试推送已发送，请查看 iPhone 通知" if ok else f"测试推送失败：{detail}"
    return jsonify(ok=bool(ok), message=msg, detail=detail)


# ---------------------------------------------------------------------------
# 管理端接口（仅管理员）
# ---------------------------------------------------------------------------
def _admin_or_raise(conn):
    uid = int(session.get("uid") or 0)
    u = conn.execute("SELECT id, username, role FROM users WHERE id=?", (uid,)).fetchone()
    if not u:
        raise ValueError("请先登录后再操作")
    if u["role"] != "admin":
        raise ValueError("该功能仅管理员可使用")
    return u


def _norm_time(raw, label):
    t = str(raw or "").strip()
    if not _HHMM_RE.match(t):
        raise ValueError(f"{label}格式不正确，请填写 24 小时制 HH:MM（如 08:30）")
    return t


@bp.post("/api/bark/global")
def api_bark_global_save():
    data = request.get_json(silent=True) or {}
    with db_session() as conn:
        _admin_or_raise(conn)
        cfg = load_global(conn)
        if "summary_time" in data:
            cfg["summary_time"] = _norm_time(data.get("summary_time"), "每日摘要时间")
        if "cert_time" in data:
            cfg["cert_time"] = _norm_time(data.get("cert_time"), "证件到期检查时间")
        if "public_base" in data:
            cfg["public_base"] = _norm_public_base(data.get("public_base"))
        write_global(conn, cfg)
        out = {"summary_time": cfg["summary_time"], "cert_time": cfg["cert_time"]}
        base = cfg.get("public_base") or ""
        icon_url = _brand_icon_url(conn, base)
    return jsonify(ok=True, global_time=out, public_base=base, icon_url=icon_url)


@bp.get("/api/bark/logs")
def api_bark_logs():
    try:
        limit = int(request.args.get("limit") or 30)
    except (TypeError, ValueError):
        limit = 30
    limit = max(1, min(100, limit))
    with db_session() as conn:
        _admin_or_raise(conn)
        rows = conn.execute("SELECT * FROM bark_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    logs = [{
        "id": r["id"], "user_id": r["user_id"], "username": r["username"],
        "event": r["event"], "title": r["title"], "body": r["body"],
        "ok": bool(r["ok"]), "detail": r["detail"], "created_at": r["created_at"],
    } for r in rows]
    return jsonify(ok=True, logs=logs, total=len(logs))
