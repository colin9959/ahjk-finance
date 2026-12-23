# -*- coding: utf-8 -*-
"""自动备份：本机 SQLite 快照 + WebDAV 远程上传，备份周期可自定义。

- 配置与备份记录保存在数据库 app_meta 表（backup_config / backup_logs），随 finance.db 一起走。
- 本机备份用 SQLite 在线备份 API 做一致性快照（不停服务也安全），默认放在数据库同级 backup/ 目录。
- WebDAV 用标准库 urllib 实现（Basic 认证、MKCOL 建目录、PUT 上传、PROPFIND 列目录清理旧备份），
  不引入额外依赖，NAS 镜像无需重装依赖。
- 后台守护线程每 10 秒检查一次是否到点；每分钟/小时/天间隔或每天/每周固定时刻均可。
"""
import base64
import json
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path

from flask import Blueprint, jsonify, request

import crypto_store
from db import DB_PATH, db_session, now_str

bp = Blueprint("backup", __name__)

META_KEY = "backup_config"
LOGS_KEY = "backup_logs"
LOG_LIMIT = 30
MAX_KEEP = 200
DT_FMT = "%Y-%m-%d %H:%M:%S"
BACKUP_RE = re.compile(r"^finance_\d{8}-\d{6}(?:_\d+)?\.db$")
TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})$")
WEEKDAY_NAMES = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
UNIT_NAMES = {"minute": "分钟", "hour": "小时", "day": "天"}

DEFAULT_CONFIG = {
    "enabled": False,
    "mode": "interval",        # interval=按间隔 / daily=每天固定时刻 / weekly=每周固定时刻
    "interval_value": 1,
    "interval_unit": "day",    # minute / hour / day
    "at_time": "03:00",
    "weekday": 1,              # 1=周一 … 7=周日
    "keep": 10,                # 本地保留份数
    "local_dir": "",           # 留空 = 数据库同级 backup 目录
    "webdav_enabled": False,
    "webdav_url": "",
    "webdav_username": "",
    "webdav_password": "",
    "webdav_dir": "ahjk-finance-backup",
    "webdav_keep": 10,         # 远程保留份数
    "next_run": "",
}

_run_lock = threading.Lock()
_sched_started = threading.Event()


# ------------------------------------------------------------------ 配置读写
def _meta_get(conn, key, default=""):
    row = conn.execute("SELECT value FROM app_meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def _meta_set(conn, key, value):
    conn.execute("INSERT OR REPLACE INTO app_meta(key, value) VALUES (?,?)", (key, value))


def load_config(conn):
    cfg = dict(DEFAULT_CONFIG)
    try:
        raw = _meta_get(conn, META_KEY, "")
        data = json.loads(raw) if raw else {}
        if isinstance(data, dict):
            for k in DEFAULT_CONFIG:
                if k in data:
                    cfg[k] = data[k]
    except (ValueError, TypeError):
        pass
    return cfg


def _save_config(conn, cfg):
    data = {k: cfg.get(k, DEFAULT_CONFIG[k]) for k in DEFAULT_CONFIG}
    _meta_set(conn, META_KEY, json.dumps(data, ensure_ascii=False))


def load_logs(conn):
    try:
        raw = _meta_get(conn, LOGS_KEY, "")
        arr = json.loads(raw) if raw else []
        return arr if isinstance(arr, list) else []
    except (ValueError, TypeError):
        return []


def _save_logs(conn, logs):
    _meta_set(conn, LOGS_KEY, json.dumps(logs[:LOG_LIMIT], ensure_ascii=False))


def resolve_local_dir(cfg):
    raw = str(cfg.get("local_dir") or "").strip()
    if not raw:
        return DB_PATH.parent / "backup"
    p = Path(os.path.expanduser(raw))
    if not p.is_absolute():
        p = DB_PATH.parent / p
    return p


def _parse_time(s):
    m = TIME_RE.match(str(s or "").strip())
    if not m:
        return None
    hh, mm = int(m.group(1)), int(m.group(2))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return None
    return hh, mm


def _fmt_dt(dt):
    return dt.strftime(DT_FMT)


def _parse_dt(s):
    if not s:
        return None
    for fmt in (DT_FMT, "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(str(s).strip(), fmt)
        except ValueError:
            pass
    return None


def describe_schedule(cfg):
    mode = cfg.get("mode") or "interval"
    if mode == "daily":
        return f"每天 {cfg.get('at_time') or '03:00'}"
    if mode == "weekly":
        try:
            wd = int(cfg.get("weekday") or 1)
        except (TypeError, ValueError):
            wd = 1
        wd = max(1, min(7, wd))
        return f"每{WEEKDAY_NAMES[wd - 1]} {cfg.get('at_time') or '03:00'}"
    try:
        v = int(cfg.get("interval_value") or 1)
    except (TypeError, ValueError):
        v = 1
    unit = cfg.get("interval_unit") or "day"
    return f"每 {v} {UNIT_NAMES.get(unit, '天')}"


def compute_next_run(cfg, base=None):
    """按周期配置计算下一次执行时刻（严格晚于 base）。"""
    base = base or datetime.now()
    mode = cfg.get("mode") or "interval"
    if mode in ("daily", "weekly"):
        hh, mm = _parse_time(cfg.get("at_time") or "03:00") or (3, 0)
        if mode == "daily":
            cand = base.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if cand <= base:
                cand += timedelta(days=1)
            return cand
        try:
            wd = int(cfg.get("weekday") or 1)
        except (TypeError, ValueError):
            wd = 1
        wd = max(1, min(7, wd))
        days_ahead = ((wd - 1) - base.weekday()) % 7
        cand = (base + timedelta(days=days_ahead)).replace(hour=hh, minute=mm, second=0, microsecond=0)
        if cand <= base:
            cand += timedelta(days=7)
        return cand
    try:
        v = max(1, int(cfg.get("interval_value") or 1))
    except (TypeError, ValueError):
        v = 1
    unit = cfg.get("interval_unit") or "day"
    if unit == "minute":
        return base + timedelta(minutes=v)
    if unit == "hour":
        return base + timedelta(hours=v)
    return base + timedelta(days=v)


def public_config(cfg):
    out = dict(cfg)
    pw = out.pop("webdav_password", "") or ""
    out["webdav_password_set"] = bool(pw)
    out["local_dir_effective"] = str(resolve_local_dir(cfg))
    out["mode_label"] = describe_schedule(cfg)
    return out


def _as_bool(v):
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on")
    return bool(v)


def _as_int(v, label, lo, hi):
    try:
        n = int(float(str(v).strip()))
    except (TypeError, ValueError):
        raise ValueError(f"{label}需为整数")
    if n < lo or n > hi:
        raise ValueError(f"{label}需在 {lo}–{hi} 之间")
    return n


def validate_config(data, old):
    """校验并合并配置；密码留空表示沿用已保存的密码。"""
    data = data if isinstance(data, dict) else {}
    old = old if isinstance(old, dict) else {}
    cfg = dict(DEFAULT_CONFIG)
    for k in DEFAULT_CONFIG:
        if k in old:
            cfg[k] = old[k]

    cfg["enabled"] = _as_bool(data.get("enabled", cfg["enabled"]))
    mode = str(data.get("mode", cfg.get("mode")) or "interval")
    if mode not in ("interval", "daily", "weekly"):
        raise ValueError("备份周期模式无效")
    cfg["mode"] = mode

    unit = str(data.get("interval_unit", cfg.get("interval_unit")) or "day")
    if unit not in ("minute", "hour", "day"):
        raise ValueError("间隔单位只能是 分钟 / 小时 / 天")
    cfg["interval_unit"] = unit
    unit_max = {"minute": 1440, "hour": 744, "day": 365}[unit]
    cfg["interval_value"] = _as_int(data.get("interval_value", cfg.get("interval_value")), "间隔数值", 1, unit_max)

    tm = _parse_time(data.get("at_time", cfg.get("at_time")) or "03:00")
    if tm is None:
        raise ValueError("备份时刻格式应为 HH:MM（例如 03:00）")
    cfg["at_time"] = f"{tm[0]:02d}:{tm[1]:02d}"
    cfg["weekday"] = _as_int(data.get("weekday", cfg.get("weekday")), "星期", 1, 7)
    cfg["keep"] = _as_int(data.get("keep", cfg.get("keep")), "本地保留份数", 1, MAX_KEEP)

    local_dir = str(data.get("local_dir", cfg.get("local_dir")) or "").strip()
    if len(local_dir) > 300:
        raise ValueError("本地备份目录过长")
    try:
        probe = dict(cfg, local_dir=local_dir)
        resolve_local_dir(probe).mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise ValueError(f"本地备份目录无法创建或不可写：{e}")
    cfg["local_dir"] = local_dir

    cfg["webdav_enabled"] = _as_bool(data.get("webdav_enabled", cfg.get("webdav_enabled")))
    url = str(data.get("webdav_url", cfg.get("webdav_url")) or "").strip()
    if url and not re.match(r"(?i)^https?://", url):
        raise ValueError("WebDAV 地址需以 http:// 或 https:// 开头")
    if cfg["webdav_enabled"] and not url:
        raise ValueError("已勾选 WebDAV 远程备份，请填写 WebDAV 地址")
    cfg["webdav_url"] = url.rstrip("/")

    cfg["webdav_username"] = str(data.get("webdav_username", cfg.get("webdav_username")) or "").strip()
    new_pw = data.get("webdav_password")
    if data.get("clear_webdav_password"):
        cfg["webdav_password"] = ""
    elif isinstance(new_pw, str) and new_pw != "":
        cfg["webdav_password"] = new_pw
    else:
        cfg["webdav_password"] = str(old.get("webdav_password") or "")
    if "webdav_username" in data and not cfg["webdav_username"]:
        cfg["webdav_password"] = ""

    d = str(data.get("webdav_dir", cfg.get("webdav_dir")) or "").strip().replace("\\", "/")
    segs = [s for s in d.split("/") if s not in ("", ".")]
    if any(s == ".." for s in segs):
        raise ValueError("远程目录不能包含 ..")
    d = "/".join(segs)
    if len(d) > 200:
        raise ValueError("远程目录过长")
    cfg["webdav_dir"] = d or "ahjk-finance-backup"
    cfg["webdav_keep"] = _as_int(data.get("webdav_keep", cfg.get("webdav_keep")), "远程保留份数", 1, MAX_KEEP)
    return cfg


# ------------------------------------------------------------------ 本机备份
def prune_local(local_dir, keep):
    removed = []
    try:
        files = [p for p in Path(local_dir).iterdir() if p.is_file() and BACKUP_RE.match(p.name)]
    except OSError:
        return removed
    files.sort(key=lambda p: p.name, reverse=True)
    for p in files[max(1, int(keep)):]:
        try:
            p.unlink()
            removed.append(p.name)
        except OSError:
            pass
    return removed


def _local_files(cfg, limit=20):
    out = []
    d = resolve_local_dir(cfg)
    try:
        items = [p for p in d.iterdir() if p.is_file() and BACKUP_RE.match(p.name)]
    except OSError:
        return out
    items.sort(key=lambda p: p.name, reverse=True)
    for p in items[:limit]:
        try:
            st = p.stat()
            out.append({
                "name": p.name,
                "size": st.st_size,
                "mtime": datetime.fromtimestamp(st.st_mtime).strftime(DT_FMT),
            })
        except OSError:
            pass
    return out


# ------------------------------------------------------------------ WebDAV 客户端
class WebDAVError(Exception):
    pass


def _dav_quote(seg):
    return urllib.parse.quote(str(seg), safe="")


def _dav_base(cfg):
    url = str(cfg.get("webdav_url") or "").strip().rstrip("/")
    if not re.match(r"(?i)^https?://", url):
        raise WebDAVError("请填写以 http:// 或 https:// 开头的 WebDAV 地址")
    return url


def _dav_headers(cfg, extra=None):
    h = {"User-Agent": "ahjk-finance-backup/1.0"}
    user = cfg.get("webdav_username") or ""
    pw = cfg.get("webdav_password") or ""
    if user or pw:
        token = base64.b64encode(f"{user}:{pw}".encode("utf-8")).decode("ascii")
        h["Authorization"] = "Basic " + token
    if extra:
        h.update(extra)
    return h


def _http_err_text(code, reason="", allow=""):
    if code == 401:
        return "WebDAV 认证失败（401）：请检查用户名和密码（坚果云等网盘需填写应用密码）"
    if code == 403:
        return "WebDAV 无权限（403）：账号无权访问该目录或执行该操作"
    if code == 404:
        return "WebDAV 地址或目录不存在（404）：请检查 WebDAV 地址"
    if code == 409:
        return "WebDAV 上级目录不存在（409）：请检查 WebDAV 地址是否正确"
    if code == 507:
        return "WebDAV 空间不足（507）"
    text = f"WebDAV 请求失败（{code}）"
    if reason:
        text += f"：{reason}"
    if code == 405 and allow:
        text += f"（该地址允许的方法：{allow}）"
    return text


def _dav_request(method, url, cfg, data=None, headers=None, timeout=30, allow=()):
    """发送 WebDAV 请求，自动跟随 301/302/307/308。返回 (status, body)。
    allow 中的 HTTP 错误码不抛异常而是照常返回 status，方便判断“目录已存在(405)”等。"""
    cur = url
    for _ in range(5):
        req = urllib.request.Request(cur, data=data, method=method, headers=_dav_headers(cfg, headers))
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308):
                loc = e.headers.get("Location") if e.headers else None
                if loc:
                    try:
                        e.read()
                    except Exception:
                        pass
                    cur = urllib.parse.urljoin(cur, loc)
                    continue
            if e.code in allow:
                try:
                    body = e.read()
                except Exception:
                    body = b""
                return e.code, body
            allow_hdr = ""
            try:
                allow_hdr = (e.headers.get("Allow") or "").strip() if e.headers else ""
            except Exception:
                allow_hdr = ""
            raise WebDAVError(_http_err_text(e.code, getattr(e, "reason", "") or "", allow_hdr)) from None
        except urllib.error.URLError as e:
            if isinstance(e.reason, (socket.timeout, TimeoutError)):
                raise WebDAVError("连接 WebDAV 服务器超时，请检查地址与网络") from None
            raise WebDAVError(f"无法连接 WebDAV 服务器：{e.reason}") from None
        except (socket.timeout, TimeoutError):
            raise WebDAVError("连接 WebDAV 服务器超时，请检查地址与网络") from None
        except OSError as e:
            raise WebDAVError(f"WebDAV 请求失败：{e}") from None
    raise WebDAVError("WebDAV 重定向次数过多")


def _dav_dir_probe(cfg, url):
    """PROPFIND Depth:0 判断远程路径是否为已存在的 WebDAV 目录。
    存在返回 True，不存在返回 False；服务器根本不支持 WebDAV 方法时抛 WebDAVError。"""
    body = (
        b'<?xml version="1.0" encoding="utf-8"?>'
        b'<d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/></d:prop></d:propfind>'
    )
    status, _ = _dav_request(
        "PROPFIND", url + "/", cfg, data=body,
        headers={"Depth": "0", "Content-Type": "application/xml; charset=utf-8"},
        timeout=20, allow=(404, 405, 501),
    )
    if status in (200, 207):
        return True
    if status == 404:
        return False
    raise WebDAVError(
        f"该地址不支持 WebDAV 方法（PROPFIND 返回 {status}）：请确认填写的是 WebDAV 入口地址"
        "（坚果云：https://dav.jianguoyun.com/dav/ ，Nextcloud：https://域名/remote.php/dav/files/用户名/ ，"
        "群晖/飞牛等 NAS：确认 WebDAV 服务已开启且端口/路径正确）"
    )


def _dav_ensure_dir(cfg):
    """逐级 MKCOL 创建远程目录（已存在视为成功），返回最终目录 URL。"""
    url = _dav_base(cfg)
    segs = [s for s in str(cfg.get("webdav_dir") or "").split("/") if s]
    for seg in segs:
        url += "/" + _dav_quote(seg)
        # 先试带斜杠的 MKCOL（大多数服务）；405/400/409 可能是目录已存在，也可能是不支持该方法
        status, _ = _dav_request("MKCOL", url + "/", cfg, timeout=20, allow=(400, 405, 409))
        if status in (200, 201, 204):
            continue
        if _dav_dir_probe(cfg, url):
            continue
        # 目录不存在：再试不带斜杠的 MKCOL（部分服务不接受带斜杠的 MKCOL）
        status2, _ = _dav_request("MKCOL", url, cfg, timeout=20, allow=(400, 405, 409))
        if status2 in (200, 201, 204) or _dav_dir_probe(cfg, url):
            continue
        raise WebDAVError(
            f"创建远程目录失败（MKCOL 返回 {status2}）：服务器不允许在该地址创建目录，"
            "请检查 WebDAV 地址与远程目录（部分服务的 WebDAV 目录需先在网页端建好）"
        )
    return url


def _dav_upload(cfg, local_path, timeout=300):
    try:
        dir_url = _dav_ensure_dir(cfg)
    except WebDAVError as e:
        raise WebDAVError(f"创建/检查远程目录失败：{e}") from None
    file_url = dir_url + "/" + _dav_quote(local_path.name)
    data = local_path.read_bytes()
    try:
        status, _ = _dav_request(
            "PUT", file_url, cfg, data=data,
            headers={"Content-Type": "application/octet-stream"}, timeout=timeout,
        )
    except WebDAVError as e:
        raise WebDAVError(f"上传文件失败：{e}") from None
    if status not in (200, 201, 204):
        raise WebDAVError(f"上传文件失败（PUT 返回 {status}）")
    return dir_url, file_url


def _dav_prune(cfg, dir_url, keep):
    """按 PROPFIND 列远程目录，只清理本软件生成且超出保留份数的 finance_*.db。"""
    body = (
        b'<?xml version="1.0" encoding="utf-8"?>'
        b'<d:propfind xmlns:d="DAV:"><d:prop><d:getlastmodified/></d:prop></d:propfind>'
    )
    status, resp = _dav_request(
        "PROPFIND", dir_url + "/", cfg, data=body,
        headers={"Depth": "1", "Content-Type": "application/xml; charset=utf-8"},
        timeout=30, allow=(404, 405, 501),
    )
    if status not in (200, 207):
        return 0
    names = []
    try:
        root = ET.fromstring(resp)
    except ET.ParseError:
        return 0
    for el in root.iter():
        if str(el.tag).split("}")[-1].lower() != "href" or not (el.text or "").strip():
            continue
        path = urllib.parse.unquote(urllib.parse.urlsplit(el.text.strip()).path)
        name = path.rstrip("/").rsplit("/", 1)[-1]
        if BACKUP_RE.match(name) and name not in names:
            names.append(name)
    names.sort(reverse=True)
    deleted = 0
    for old in names[max(1, int(keep)):]:
        try:
            _dav_request("DELETE", dir_url + "/" + _dav_quote(old), cfg, timeout=30, allow=(404,))
            deleted += 1
        except WebDAVError:
            pass
    return deleted


def test_webdav_connection(cfg):
    """测试 WebDAV 连通性：建目录 → 写测试文件 → 删测试文件。出错时标明失败步骤。"""
    try:
        dir_url = _dav_ensure_dir(cfg)
    except WebDAVError as e:
        raise WebDAVError(f"创建/检查远程目录失败：{e}") from None
    probe = dir_url + "/" + _dav_quote("_ahjk_write_test.txt")
    data = ("ahjk-finance webdav ok " + now_str()).encode("utf-8")
    try:
        status, _ = _dav_request(
            "PUT", probe, cfg, data=data,
            headers={"Content-Type": "text/plain; charset=utf-8"}, timeout=30,
        )
    except WebDAVError as e:
        raise WebDAVError(
            f"写入测试文件失败：{e}；请确认该地址允许写入（部分服务只读、或地址不是 WebDAV 入口）"
        ) from None
    if status not in (200, 201, 204):
        raise WebDAVError(f"写入测试文件失败（PUT 返回 {status}）")
    try:
        _dav_request("DELETE", probe, cfg, timeout=20, allow=(404, 405))
    except WebDAVError:
        pass
    return f"连接成功：已可向 {dir_url} 写入备份文件"


# ------------------------------------------------------------------ 执行备份
def _record_log(log):
    """写入备份记录，并在启用自动备份时顺延下次执行时间；返回最新配置。"""
    with db_session() as conn:
        logs = load_logs(conn)
        logs.insert(0, log)
        _save_logs(conn, logs)
        cfg = load_config(conn)
        cfg["next_run"] = _fmt_dt(compute_next_run(cfg, datetime.now())) if cfg.get("enabled") else ""
        _save_config(conn, cfg)
    return cfg


def run_backup(trigger="auto"):
    """执行一次备份：本机 SQLite 快照 → 清理旧备份 →（可选）上传 WebDAV 并清理远程旧备份。"""
    if not _run_lock.acquire(blocking=False):
        return {"ok": False, "status": "busy", "message": "已有备份任务正在执行，请稍候"}
    started = time.time()
    try:
        with db_session() as conn:
            cfg = load_config(conn)
        local_dir = resolve_local_dir(cfg)
        local_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        final = local_dir / f"finance_{ts}.db"
        seq = 2
        while final.exists():
            final = local_dir / f"finance_{ts}_{seq}.db"
            seq += 1
        tmp = local_dir / (final.name + ".tmp")
        # v2.0.0：备份用加密连接做在线快照（同密钥），备份文件保持 SQLCipher 密文
        key = crypto_store.get_active_key()
        src = crypto_store.connect_encrypted(DB_PATH, key, timeout=30)
        try:
            dst = crypto_store.connect_encrypted(tmp, key, timeout=30)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        os.replace(str(tmp), str(final))
        size = final.stat().st_size
        removed = prune_local(local_dir, int(cfg.get("keep") or 10))

        dav_enabled = bool(cfg.get("webdav_enabled"))
        dav_ok = True
        dav_msg = ""
        dav_url = ""
        if dav_enabled:
            try:
                dir_url, dav_url = _dav_upload(cfg, final)
                try:
                    _dav_prune(cfg, dir_url, int(cfg.get("webdav_keep") or 10))
                except WebDAVError:
                    pass
                dav_msg = "上传成功：" + dav_url
            except WebDAVError as e:
                dav_ok = False
                dav_msg = str(e)

        if not dav_enabled:
            status = "ok"
            msg = f"本地备份成功：{final.name}"
        elif dav_ok:
            status = "ok"
            msg = f"本地备份成功，WebDAV 上传成功：{final.name}"
        else:
            status = "partial"
            msg = f"本地备份成功，但 WebDAV 上传失败：{dav_msg}"

        log = {
            "time": now_str(),
            "trigger": "manual" if trigger == "manual" else "auto",
            "status": status,
            "file": final.name,
            "size": size,
            "dir": str(local_dir),
            "message": msg,
            "webdav_enabled": dav_enabled,
            "webdav_ok": (dav_ok if dav_enabled else None),
            "webdav_message": dav_msg,
            "webdav_url": dav_url,
            "removed": removed,
            "elapsed_ms": int((time.time() - started) * 1000),
        }
        new_cfg = _record_log(log)
        try:
            from routes_bark import notify_backup_result

            notify_backup_result(status, msg, final.name, trigger)
        except Exception:  # noqa: BLE001
            pass
        return {
            "ok": True,
            "status": status,
            "message": msg,
            "log": log,
            "local": {
                "file": final.name, "path": str(final), "size": size,
                "dir": str(local_dir), "removed": removed,
            },
            "webdav": {
                "enabled": dav_enabled,
                "ok": (dav_ok if dav_enabled else None),
                "message": dav_msg,
                "url": dav_url,
            },
            "next_run": new_cfg.get("next_run") or "",
        }
    except Exception as e:  # noqa: BLE001
        msg = f"备份失败：{e}"
        try:
            _record_log({
                "time": now_str(),
                "trigger": "manual" if trigger == "manual" else "auto",
                "status": "error",
                "file": "",
                "size": 0,
                "message": msg,
                "elapsed_ms": int((time.time() - started) * 1000),
            })
        except Exception:  # noqa: BLE001
            pass
        try:
            from routes_bark import notify_backup_result

            notify_backup_result("error", msg, "", trigger)
        except Exception:  # noqa: BLE001
            pass
        return {"ok": False, "status": "error", "message": msg}
    finally:
        _run_lock.release()


# ------------------------------------------------------------------ 调度线程
def _scheduler_loop():
    time.sleep(3)
    while True:
        try:
            due = False
            with db_session() as conn:
                cfg = load_config(conn)
                if cfg.get("enabled"):
                    nr = _parse_dt(cfg.get("next_run"))
                    if nr is None:
                        cfg["next_run"] = _fmt_dt(compute_next_run(cfg, datetime.now()))
                        _save_config(conn, cfg)
                    elif datetime.now() >= nr:
                        due = True
            if due:
                res = run_backup("auto")
                if not res.get("ok") and res.get("status") != "busy":
                    print(f"[backup] 自动备份失败：{res.get('message')}", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[backup] 调度线程异常：{e}", flush=True)
        time.sleep(10)


def start_scheduler():
    """启动后台自动备份调度线程（单进程只启动一次）。"""
    if _sched_started.is_set():
        return
    _sched_started.set()
    t = threading.Thread(target=_scheduler_loop, name="ahjk-auto-backup", daemon=True)
    t.start()


# ------------------------------------------------------------------ HTTP 接口
@bp.get("/api/backup/config")
def backup_config_get():
    with db_session() as conn:
        cfg = load_config(conn)
        logs = load_logs(conn)
    return jsonify(
        ok=True,
        config=public_config(cfg),
        logs=logs,
        local_files=_local_files(cfg),
        server_time=now_str(),
    )


@bp.post("/api/backup/config")
def backup_config_save():
    data = request.get_json(silent=True) or {}
    with db_session() as conn:
        old = load_config(conn)
        cfg = validate_config(data, old)
        cfg["next_run"] = _fmt_dt(compute_next_run(cfg, datetime.now())) if cfg.get("enabled") else ""
        _save_config(conn, cfg)
    return jsonify(
        ok=True,
        config=public_config(cfg),
        local_files=_local_files(cfg),
        server_time=now_str(),
    )


@bp.post("/api/backup/run")
def backup_run():
    res = run_backup("manual")
    if not res.get("ok"):
        if res.get("status") == "busy":
            return jsonify(ok=False, error=res["message"]), 409
        raise ValueError(res["message"])
    return jsonify(res)


@bp.post("/api/backup/test-webdav")
def backup_test_webdav():
    data = request.get_json(silent=True) or {}
    with db_session() as conn:
        old = load_config(conn)
    cfg = dict(old)
    if "webdav_url" in data:
        cfg["webdav_url"] = str(data.get("webdav_url") or "").strip().rstrip("/")
    if "webdav_username" in data:
        cfg["webdav_username"] = str(data.get("webdav_username") or "").strip()
        if not cfg["webdav_username"]:
            cfg["webdav_password"] = ""
    if data.get("clear_webdav_password"):
        cfg["webdav_password"] = ""
    elif isinstance(data.get("webdav_password"), str) and data.get("webdav_password") != "":
        cfg["webdav_password"] = data["webdav_password"]
    if "webdav_dir" in data:
        d = str(data.get("webdav_dir") or "").strip().replace("\\", "/")
        segs = [s for s in d.split("/") if s not in ("", ".")]
        if any(s == ".." for s in segs):
            raise ValueError("远程目录不能包含 ..")
        cfg["webdav_dir"] = "/".join(segs) or "ahjk-finance-backup"
    try:
        msg = test_webdav_connection(cfg)
    except WebDAVError as e:
        raise ValueError(str(e))
    return jsonify(ok=True, message=msg)


@bp.get("/api/backup/logs")
def backup_logs():
    with db_session() as conn:
        logs = load_logs(conn)
    return jsonify(ok=True, logs=logs)
