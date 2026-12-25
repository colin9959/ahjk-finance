# -*- coding: utf-8 -*-
"""登录认证与用户权限：首次进入可自定义管理员账号与密码；管理员可新增普通用户并分配可访问模块。"""
from datetime import timedelta
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import struct
import time
import uuid
from pathlib import Path
from urllib.parse import quote

from flask import Blueprint, current_app, jsonify, request, send_file, session
from werkzeug.security import check_password_hash, generate_password_hash

import crypto_store
from db import DB_PATH, db_session, now_str
import routes_bark as bark

bp = Blueprint("auth", __name__)

BRAND_NAME = "安徽交科"
DEFAULT_COMPANY_NAME = "安徽交科智能科技有限公司"  # 登录页左上角与页面标题的公司名称
DEFAULT_SHORT_NAME = "安徽交科"                  # 首页左上角公司简称
BRAND_LOGO_MAX_BYTES = 2 * 1024 * 1024
BRAND_LOGO_MIME = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp",
}
ADMIN_USERNAME = "安徽交科"  # 旧账本 / 重置后的默认管理员用户名（首次设置时可自行修改）
HASH_METHOD = "pbkdf2:sha256"
PW_MIN, PW_MAX = 6, 64
USERNAME_MIN, USERNAME_MAX = 2, 32
SESSION_DAYS = 30

# 可分配权限的模块（顺序即前端展示顺序）
# public=True：所有登录用户默认开通（审批模块：所有人可发起申请，不随用户权限勾选变化）
PERMISSION_MODULES = [
    {"key": "projects", "name": "项目编码库", "dept": "finance"},
    {"key": "approval_payment", "name": "付款申请", "dept": "finance", "public": True},
    {"key": "reimburse", "name": "报销登记", "dept": "finance"},
    {"key": "approval_invoice", "name": "开票申请", "dept": "finance", "public": True},
    {"key": "invoices", "name": "发票查询统计", "dept": "finance"},
    {"key": "parties", "name": "供应商库", "dept": "finance"},
    {"key": "collections", "name": "项目回款统计", "dept": "finance"},
    {"key": "approval_deposit", "name": "保证金申请", "dept": "finance", "public": True},
    {"key": "guarantee", "name": "保证金查询", "dept": "finance"},
    {"key": "ledger", "name": "流水表", "dept": "finance"},
    # v1.4.2：财务部新增借账还款明细表（11），其后编号顺延（汇总 12、采购申请 13、招投标 14、合作项目结算 15、仓管 16、证书 17）
    {"key": "loans", "name": "借账还款明细表", "dept": "finance"},
    {"key": "summary", "name": "汇总查询统计", "dept": "finance"},
    # v1.3.9：采购申请归属工程部（dept 键沿用 purchase 以兼容既有权限与接口），排在财务部之后（12）
    {"key": "approval_purchase", "name": "采购申请", "dept": "purchase", "public": True},
    # v1.4.0：业务部新增招投标一览表（13），合作项目结算顺延为 14
    {"key": "bidding", "name": "招投标一览表", "dept": "business"},
    {"key": "biz_settlement", "name": "合作项目结算", "dept": "business"},
    {"key": "warehouse", "name": "仓管台账", "dept": "general"},
    {"key": "certificates", "name": "证书统计", "dept": "general"},
]
MODULE_KEYS = [m["key"] for m in PERMISSION_MODULES]
MODULE_NAMES = {m["key"]: m["name"] for m in PERMISSION_MODULES}
PUBLIC_MODULE_KEYS = [m["key"] for m in PERMISSION_MODULES if m.get("public")]

# 模块权限级别（v1.3.7）：all=全部；view=只浏览（可查看、导出、打印）；add=只新增不可删除（可查看、新增/导入/上传新记录，不能修改、删除已有记录）
PERM_LEVELS = [
    {"key": "all", "name": "全部"},
    {"key": "view", "name": "只浏览"},
    {"key": "add", "name": "只新增不可删除"},
]
PERM_LEVEL_KEYS = [x["key"] for x in PERM_LEVELS]
PERM_LEVEL_NAMES = {x["key"]: x["name"] for x in PERM_LEVELS}
PERM_LEVEL_ALIASES = {
    "all": "all", "full": "all", "write": "all", "admin": "all", "全部": "all",
    "view": "view", "read": "view", "readonly": "view", "browse": "view", "只浏览": "view",
    "add": "add", "create": "add", "addonly": "add", "只新增不可删除": "add",
}

# 普通用户所属部门（可多选），职务可自定义填写
DEPARTMENTS = ["综合部", "财务部", "采购部", "工程部", "经营部"]

# 无需登录即可访问的接口
PUBLIC_API = {
    "/api/health",
    "/api/brand",
    "/api/brand/logo",
    "/api/auth/status",
    "/api/auth/setup",
    "/api/auth/login",
    "/api/auth/login-2fa",
    "/api/auth/logout",
    "/api/auth/forgot-password",
}

# ---- 公司品牌（v1.4.5）：管理员可自定义首页左上角图标、公司名称与简称；设置后登录页左上角同步改变
# 配置存于 app_meta 表 brand 键（JSON）；自定义图标文件存于附件根目录下「附件/brand/」（v2.1.7 起随 FINANCE_ATTACH_DIR 走）。


def brand_logo_dir() -> Path:
    """品牌图标目录：附件根目录下的 brand（默认 data/附件/brand，可用 FINANCE_ATTACH_DIR 指定）。"""
    return crypto_store.attach_root() / "brand"


def _brand_defaults() -> dict:
    return {"company_name": DEFAULT_COMPANY_NAME, "short_name": DEFAULT_SHORT_NAME, "logo": ""}


def _norm_brand_text(v) -> str:
    return " ".join(str(v or "").replace("\r", " ").replace("\n", " ").replace("\t", " ").split())


def _safe_brand_logo_name(name) -> str:
    s = str(name or "").strip()
    if not s or "/" in s or "\\" in s or s in (".", ".."):
        return ""
    return s


def read_brand_config(conn) -> dict:
    """读取品牌配置（未设置时返回默认值：安徽交科智能科技有限公司 / 安徽交科 / 默认图标）。"""
    cfg = _brand_defaults()
    row = conn.execute("SELECT value FROM app_meta WHERE key='brand'").fetchone()
    if row and row["value"]:
        try:
            d = json.loads(row["value"])
        except Exception:
            d = None
        if isinstance(d, dict):
            cn = _norm_brand_text(d.get("company_name"))
            sn = _norm_brand_text(d.get("short_name"))
            if cn:
                cfg["company_name"] = cn[:40]
            if sn:
                cfg["short_name"] = sn[:20]
            cfg["logo"] = _safe_brand_logo_name(d.get("logo"))
    return cfg


def write_brand_config(conn, cfg):
    conn.execute(
        "INSERT OR REPLACE INTO app_meta(key, value) VALUES ('brand', ?)",
        (json.dumps({
            "company_name": cfg.get("company_name") or DEFAULT_COMPANY_NAME,
            "short_name": cfg.get("short_name") or DEFAULT_SHORT_NAME,
            "logo": _safe_brand_logo_name(cfg.get("logo")),
        }, ensure_ascii=False),),
    )


def brand_logo_url(cfg) -> str:
    logo = _safe_brand_logo_name((cfg or {}).get("logo"))
    if logo:
        return "/api/brand/logo?v=" + quote(logo)
    return "/static/img/logo.png"


def public_brand(cfg) -> dict:
    cfg = cfg or _brand_defaults()
    return {
        "company_name": cfg.get("company_name") or DEFAULT_COMPANY_NAME,
        "short_name": cfg.get("short_name") or DEFAULT_SHORT_NAME,
        "logo_url": brand_logo_url(cfg),
        "has_custom_logo": bool(_safe_brand_logo_name(cfg.get("logo"))),
    }


def get_brand_public() -> dict:
    with db_session() as conn:
        cfg = read_brand_config(conn)
    return public_brand(cfg)


def brand_logo_path() -> Path | None:
    """当前自定义图标文件路径；未自定义或文件不存在返回 None（调用方回退默认图标）。"""
    with db_session() as conn:
        cfg = read_brand_config(conn)
    name = _safe_brand_logo_name(cfg.get("logo"))
    if not name:
        return None
    p = brand_logo_dir() / name
    return p if p.is_file() else None


def _brand_logo_bytes(f):
    """校验并读取上传的品牌图标；返回 (ext, data)。"""
    if not f or not f.filename:
        raise ValueError("请选择图标图片")
    ext = os.path.splitext(f.filename)[1].lower()
    if ext not in BRAND_LOGO_MIME:
        raise ValueError("图标仅支持 PNG / JPG / WebP / GIF / BMP 图片")
    data = f.read(BRAND_LOGO_MAX_BYTES + 1)
    if not data:
        raise ValueError("图标文件内容为空，请重新选择")
    if len(data) > BRAND_LOGO_MAX_BYTES:
        raise ValueError("图标文件不能超过 2MB，请压缩后再上传")
    head = data[:16]
    ok = (
        head.startswith(b"\x89PNG\r\n\x1a\n")
        or head.startswith(b"\xff\xd8\xff")
        or head.startswith(b"GIF87a")
        or head.startswith(b"GIF89a")
        or (head[:4] == b"RIFF" and data[8:12] == b"WEBP")
        or head.startswith(b"BM")
    )
    if not ok:
        raise ValueError("图标文件不是有效的图片（仅支持 PNG / JPG / WebP / GIF / BMP）")
    return ext, data


def _remove_brand_logo_file(filename):
    name = _safe_brand_logo_name(filename)
    if not name:
        return
    try:
        (brand_logo_dir() / name).unlink()
    except OSError:
        pass


def _save_brand_logo_file(blob: bytes, ext: str) -> str:
    folder = brand_logo_dir()
    folder.mkdir(parents=True, exist_ok=True)
    filename = "logo_" + uuid.uuid4().hex[:12] + ext
    (folder / filename).write_bytes(blob)
    return filename


# ---- 管理员登录二次验证（v1.3.9）：标准 TOTP（HMAC-SHA1 / 6 位 / 30 秒）
# 兼容 Google Authenticator、Microsoft Authenticator、手机厂商自带验证器等
TOTP_ISSUER = "安徽交科OA"
TOTP_PERIOD = 30
TOTP_DIGITS = 6
TOTP_WINDOW = 1          # 允许前后各 1 个时间步（±30 秒）时钟误差
TOTP_PENDING_TTL = 600   # 二次验证待完成会话有效期（秒）
RECOVERY_CODE_COUNT = 8


def _norm_level(v):
    """规范化权限级别：默认/空/True → all；无法识别返回 None。"""
    if v is None or v is True:
        return "all"
    if v is False:
        return None
    s = str(v).strip().lower()
    if not s:
        return "all"
    return PERM_LEVEL_ALIASES.get(s) or PERM_LEVEL_ALIASES.get(str(v).strip())


def _user_permission_levels(conn, row):
    """返回该用户的模块权限级别映射 {module_key: all|add|view}（管理员全部模块为 all；审批模块所有登录用户默认 all）。"""
    if not row:
        return {}
    if row["role"] == "admin":
        return {k: "all" for k in MODULE_KEYS}
    levels = {}
    try:
        rows = conn.execute("SELECT module_key, level FROM user_permissions WHERE user_id=?", (row["id"],)).fetchall()
    except Exception:
        rows = []
        try:
            rows = [{"module_key": r[0], "level": "all"} for r in conn.execute("SELECT module_key FROM user_permissions WHERE user_id=?", (row["id"],)).fetchall()]
        except Exception:
            rows = []
    got = {}
    for r in rows:
        mk = r["module_key"]
        if mk in MODULE_NAMES:
            got[mk] = _norm_level(r["level"]) or "all"
    for k in PUBLIC_MODULE_KEYS:
        got[k] = "all"
    for k in MODULE_KEYS:
        if k in got:
            levels[k] = got[k]
    return levels


def _user_permissions(conn, row):
    """返回该用户可访问的模块 key 列表（管理员拥有全部模块；审批模块所有登录用户默认开通）。"""
    return [k for k in MODULE_KEYS if k in _user_permission_levels(conn, row)]


def _user_departments(conn, uid):
    """返回用户所属部门列表（按固定顺序）。"""
    try:
        rows = conn.execute("SELECT dept FROM user_departments WHERE user_id=?", (uid,)).fetchall()
    except Exception:
        return []
    got = {r["dept"] for r in rows}
    return [d for d in DEPARTMENTS if d in got]


def _norm_departments(raw):
    """规范化部门多选：支持列表或逗号分隔字符串，仅保留五个法定部门，去重并按固定顺序排列。"""
    if isinstance(raw, str):
        raw = [x for x in raw.replace("，", ",").split(",")]
    if not isinstance(raw, list):
        return []
    got = set()
    for x in raw:
        s = str(x or "").strip()
        if s in DEPARTMENTS:
            got.add(s)
    return [d for d in DEPARTMENTS if d in got]


def _norm_title(raw):
    s = str(raw or "").strip()
    return s[:40]


def _must_change_password(row):
    """是否需要重新设置登录密码（v1.3.8）：普通用户被管理员创建或重置密码后为初始密码，须先改密；管理员恒为 False。"""
    if not row or row["role"] == "admin":
        return False
    keys = row.keys() if hasattr(row, "keys") else []
    if "must_change_password" not in keys:
        return False
    try:
        return bool(row["must_change_password"])
    except Exception:
        return False


def _row_get(row, key, default=""):
    keys = row.keys() if hasattr(row, "keys") else []
    if key not in keys:
        return default
    try:
        v = row[key]
    except Exception:
        return default
    return default if v is None else v


# ------------------------------------------------------------------ TOTP 二次验证
def _totp_enabled(row):
    """该账号是否已开启登录二次验证（仅管理员账号可开启）。"""
    if not row or _row_get(row, "role") != "admin":
        return False
    try:
        return bool(int(_row_get(row, "totp_enabled", 0) or 0)) and bool(_row_get(row, "totp_secret", ""))
    except Exception:
        return False


def _b32_secret(nbytes=20):
    return base64.b32encode(secrets.token_bytes(nbytes)).decode("ascii").rstrip("=")


def _b32_decode(secret):
    s = re.sub(r"[^A-Z2-7]", "", str(secret or "").upper())
    if not s:
        raise ValueError("二次验证密钥无效")
    s += "=" * ((8 - len(s) % 8) % 8)
    return base64.b32decode(s, casefold=True)


def _totp_code(secret, counter):
    key = _b32_decode(secret)
    digest = hmac.new(key, struct.pack(">Q", int(counter)), hashlib.sha1).digest()
    off = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[off:off + 4])[0] & 0x7FFFFFFF) % (10 ** TOTP_DIGITS)
    return str(code).zfill(TOTP_DIGITS)


def _totp_at(secret, ts=None, step=0):
    if ts is None:
        ts = time.time()
    return _totp_code(secret, int(ts // TOTP_PERIOD) + step)


def _norm_code(code):
    return re.sub(r"\s+", "", str(code or "")).strip().upper()


def _verify_totp(secret, code):
    """校验 6 位动态验证码（允许 ±TOTP_WINDOW 个时间步误差）。

    v2.0.0：数据库中的 TOTP 密钥为 AES-GCM 密文（enc:v1: 前缀），此处先解密；兼容旧明文。
    """
    code = _norm_code(code)
    try:
        secret = crypto_store.decrypt_secret(secret or "")
    except Exception:
        return False
    if not secret or not re.fullmatch(r"\d{%d}" % TOTP_DIGITS, code):
        return False
    for step in range(-TOTP_WINDOW, TOTP_WINDOW + 1):
        try:
            want = _totp_at(secret, step=step)
        except Exception:
            return False
        if hmac.compare_digest(want, code):
            return True
    return False


def _recovery_hashes(row):
    raw = _row_get(row, "totp_recovery", "")
    if not raw:
        return []
    try:
        arr = json.loads(raw)
        return [str(x) for x in arr] if isinstance(arr, list) else []
    except Exception:
        return []


def _gen_recovery_codes(n=RECOVERY_CODE_COUNT):
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    codes = []
    while len(codes) < n:
        s = "".join(secrets.choice(alphabet) for _ in range(8))
        c = s[:4] + "-" + s[4:]
        if c not in codes:
            codes.append(c)
    return codes


def _recovery_hash(code):
    norm = re.sub(r"[^A-Z0-9]", "", str(code or "").upper())
    return hashlib.sha256(("ahjk-2fa:" + norm).encode("utf-8")).hexdigest()


def _consume_recovery(conn, row, code, ts=None):
    """校验并消费一枚一次性恢复码；成功返回 True 并写回数据库。"""
    h = _recovery_hash(code)
    arr = _recovery_hashes(row)
    if h not in arr:
        return False
    arr = [x for x in arr if x != h]
    conn.execute(
        "UPDATE users SET totp_recovery=?, updated_at=? WHERE id=?",
        (json.dumps(arr), ts or now_str(), row["id"]),
    )
    return True


def _qr_svg(text):
    """生成二维码内联 SVG（依赖 segno）；未安装时返回空串，前端改用手动输入密钥。"""
    try:
        import segno
        qr = segno.make(text, error="m")
        return qr.svg_inline(scale=4, border=2, dark="#111827", light="#ffffff")
    except Exception:
        return ""


def _otpauth_uri(username, secret):
    label = quote(f"{TOTP_ISSUER}:{username or ''}", safe="")
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={quote(TOTP_ISSUER, safe='')}"
        f"&algorithm=SHA1&digits={TOTP_DIGITS}&period={TOTP_PERIOD}"
    )


def _user_public(conn, row):
    if not row:
        return None
    keys = row.keys() if hasattr(row, "keys") else []
    return {
        "id": row["id"],
        "username": row["username"],
        "role": row["role"],
        "title": (row["title"] if "title" in keys else "") or "",
        "departments": _user_departments(conn, row["id"]),
        "permissions": _user_permissions(conn, row),
        "permission_levels": _user_permission_levels(conn, row),
        "must_change_password": _must_change_password(row),
        "totp_enabled": _totp_enabled(row),
    }


def current_user_row(conn):
    uid = session.get("uid")
    if not uid:
        return None
    return conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()


def _users_exist(conn):
    return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0


def _check_new_password(pw, confirm):
    if not isinstance(pw, str) or not pw:
        raise ValueError("请填写密码")
    if pw != pw.strip():
        raise ValueError("密码首尾不能包含空格")
    if len(pw) < PW_MIN:
        raise ValueError(f"密码至少 {PW_MIN} 位")
    if len(pw) > PW_MAX:
        raise ValueError(f"密码最长 {PW_MAX} 位")
    if confirm is not None and pw != confirm:
        raise ValueError("两次输入的密码不一致")


def _check_username(username):
    username = str(username or "").strip()
    if not username:
        raise ValueError("请填写用户名")
    if len(username) < USERNAME_MIN:
        raise ValueError(f"用户名至少 {USERNAME_MIN} 个字符")
    if len(username) > USERNAME_MAX:
        raise ValueError(f"用户名最长 {USERNAME_MAX} 个字符")
    if any(ch.isspace() for ch in username):
        raise ValueError("用户名不能包含空格")
    if any(ord(ch) < 32 for ch in username):
        raise ValueError("用户名包含无效字符")
    return username


def _norm_permissions(raw):
    """规范化模块权限：支持旧格式列表（视为全部）或字典 {module_key: level}，返回按模块顺序的 {key: level}。"""
    if raw is None:
        return {}
    pairs = []
    if isinstance(raw, str):
        pairs = [(x, "all") for x in raw.split(",")]
    elif isinstance(raw, dict):
        pairs = list(raw.items())
    elif isinstance(raw, list):
        for x in raw:
            if isinstance(x, dict):
                k = x.get("key") or x.get("module_key") or x.get("module") or ""
                lv = x.get("level") if "level" in x else x.get("permission")
                pairs.append((k, lv if lv is not None else "all"))
            elif isinstance(x, (list, tuple)) and len(x) >= 2:
                pairs.append((x[0], x[1]))
            else:
                pairs.append((x, "all"))
    got = {}
    for k, lv in pairs:
        k = str(k or "").strip()
        if k not in MODULE_NAMES or k in PUBLIC_MODULE_KEYS:
            continue
        level = _norm_level(lv if lv is not None else "all")
        if not level:
            raise ValueError(f"模块「{MODULE_NAMES[k]}」的权限级别无效")
        got[k] = level
    return {k: got[k] for k in MODULE_KEYS if k in got}


# 写操作分类：create 新增（含导入新增、上传附件）；preview 预览解析（不落库）；update 修改；delete 删除
_CREATE_PATH_RE = [
    re.compile(p) for p in (
        r"^/api/transactions$", r"^/api/reimburse$", r"^/api/projects$",
        r"^/api/import/bank/commit$", r"^/api/reimburse/import/commit$",
        r"^/api/invoices/(commit|in|out)$",
        r"^/api/biz/settlements$",
        r"^/api/biz/settlements/\d+/(invoices|receipts|cost-invoices|payments|fees)$",
        r"^/api/biz/settlements/\d+/(invoices|cost-invoices)/commit$",
        r"^/api/warehouse/(items|inbound|outbound)$",
        r"^/api/certificates/(company|person)$", r"^/api/certificates/person/batch-create$",
        r"^/api/collections/receipts/manual$",
        r"^/api/bids$", r"^/api/bids/import/commit$",
        r"^/api/loans/borrows$", r"^/api/loans/repayments$",
    )
]


def _mutation_action(path, method):
    """判断写操作属于 create / preview / update / delete。"""
    if method == "DELETE":
        return "delete"
    if "/delete" in path or "-delete" in path or path.endswith("/unlink"):
        return "delete"
    if path.endswith("/preview"):
        return "preview"
    if path == "/api/import/daily/commit":
        data = request.get_json(silent=True) or {}
        policy = (data.get("conflict_policy") or "ask")
        return "create" if policy != "overwrite" else "update"
    if path == "/api/projects/import/commit":
        data = request.get_json(silent=True) or {}
        return "create" if (data.get("mode") or "upsert") == "skip" else "update"
    if path == "/api/warehouse/import/commit":
        # 覆盖导入会删除原有台账；合并导入会更新已有参数行 → 均按修改处理，只新增级别不可用
        return "update"
    for rx in _CREATE_PATH_RE:
        if rx.match(path):
            return "create"
    return "update"


def _level_denied(name, level, action):
    """按权限级别判断该写操作是否允许；返回 None 表示允许，否则返回错误文案。"""
    if level == "all":
        return None
    if level == "view":
        return f"当前账号对「{name}」模块仅有「只浏览」权限，不能执行新增、修改或删除操作"
    if level == "add":
        if action in ("create", "preview"):
            return None
        return f"当前账号对「{name}」模块权限为「只新增不可删除」，不能修改或删除已有数据"
    return f"当前账号对「{name}」模块仅有「只浏览」权限，不能执行该操作"


def _attachment_module(conn):
    """附件接口归属的权限模块：证书扫描件→certificates，项目合同→projects。"""
    if request.path.rstrip("/") == "/api/attachments":
        if request.method == "GET":
            ot = (request.args.get("owner_type") or "").strip()
        else:
            ot = (request.form.get("owner_type") or "").strip()
    else:
        parts = request.path.strip("/").split("/")
        try:
            aid = int(parts[2])
        except (IndexError, ValueError):
            return None
        row = conn.execute("SELECT owner_type FROM attachments WHERE id=?", (aid,)).fetchone()
        ot = row["owner_type"] if row else ""
    if ot in ("cert_company", "cert_person"):
        return "certificates"
    if ot == "project":
        return "projects"
    return None


def _permission_for(path, method):
    """按接口路径判断所需权限：('any'|'admin'|'perm', module_key)。"""
    if path.startswith("/api/auth/users"):
        return ("admin", "")
    if path.startswith("/api/settings/brand"):
        return ("admin", "")
    if path.startswith("/api/auth/") or path == "/api/health":
        return ("any", "")
    if path in ("/api/bootstrap", "/api/home/overview"):
        return ("any", "")
    if path.startswith("/api/records"):
        # 导入/新增记录：列表所有登录用户可看（路由内按模块校验权限）；删除记录仅管理员
        return ("admin", "") if method == "DELETE" else ("any", "")
    if path.startswith("/api/me/bark"):
        return ("any", "")
    if path == "/api/bark" or path.startswith("/api/bark/"):
        return ("admin", "")
    if path.startswith("/api/backup"):
        return ("admin", "")
    if (path.startswith("/api/companies") or path.startswith("/api/accounts")
            or path.startswith("/api/fee-types")):
        return ("admin", "")
    if path.startswith("/api/bids") or path.startswith("/api/export/bids"):
        return ("perm", "bidding")
    if path.startswith("/api/biz") or path.startswith("/api/export/biz"):
        return ("perm", "biz_settlement")
    if path.startswith("/api/approval-workflows") or path.startswith("/api/approval-workflow"):
        return ("admin", "")
    if (path.startswith("/api/approvals") or path.startswith("/api/export/approvals")
            or path.startswith("/api/payees")):
        # 审批模块：所有人可发起与查看；审批人配置等管理操作在路由内部校验管理员身份
        return ("any", "")
    if path.startswith("/api/warehouse") or path.startswith("/api/export/warehouse"):
        return ("perm", "warehouse")
    if path.startswith("/api/certificates") or path.startswith("/api/export/certificates"):
        return ("perm", "certificates")
    if path.startswith("/api/projects") or path.startswith("/api/export/projects"):
        if method == "GET":
            # 项目编码库为共享基础数据：业务部结算、综合部仓管选择项目时可读取
            return ("any", "")
        return ("perm", "projects")
    if path.startswith("/api/import/batches"):
        # 流水表导入批次查看沿用流水表权限；删除导入批次仅管理员（与 v1.4.0 记录删除权限一致）
        return ("admin", "") if method == "DELETE" else ("perm", "ledger")
    if path.startswith("/api/transactions") or path.startswith("/api/import") or path.startswith("/api/export/flows"):
        return ("perm", "ledger")
    if path.startswith("/api/reimburse") or path.startswith("/api/export/reimburse"):
        return ("perm", "reimburse")
    if (path.startswith("/api/parties") or path.startswith("/api/export/parties")
            or path.startswith("/api/export/party-flows")):
        return ("perm", "parties")
    if path.startswith("/api/collections") or path.startswith("/api/export/collections"):
        return ("perm", "collections")
    if path.startswith("/api/loans") or path.startswith("/api/export/loans"):
        return ("perm", "loans")
    if path.startswith("/api/deposits") or path.startswith("/api/export/deposits"):
        return ("perm", "guarantee")
    if path.startswith("/api/summary") or path.startswith("/api/export/summary"):
        return ("perm", "summary")
    if (path.startswith("/api/invoices") or path.startswith("/api/receipts")
            or path.startswith("/api/export/invoices")):
        return ("perm", "invoices")
    return ("any", "")


@bp.before_app_request
def _auth_guard():
    path = request.path
    if not path.startswith("/api/"):
        return None
    if path in PUBLIC_API:
        return None
    with db_session() as conn:
        row = current_user_row(conn)
        if not row:
            return jsonify(ok=False, error="请先登录后再操作", need_login=True), 401
        if _must_change_password(row) and not path.startswith("/api/auth/"):
            # 普通用户使用初始密码登录后，须先重新设置登录密码才能使用系统
            return jsonify(ok=False, error="请先重新设置登录密码后再使用系统", need_set_password=True), 403
        if path == "/api/attachments" or path.startswith("/api/attachments/"):
            # 附件（证书扫描件 / 项目合同）按归属记录对应的模块校验权限
            if row["role"] != "admin":
                key = _attachment_module(conn)
                if key:
                    levels = _user_permission_levels(conn, row)
                    name = MODULE_NAMES.get(key, key)
                    if key not in levels:
                        return jsonify(ok=False, error=f"当前账号没有访问「{name}」模块的权限，请联系管理员开通", need_permission=True), 403
                    if request.method not in ("GET", "HEAD", "OPTIONS"):
                        action = "create" if request.method == "POST" else "delete"
                        msg = _level_denied(name, levels.get(key), action)
                        if msg:
                            return jsonify(ok=False, error=msg, need_permission=True), 403
            return None
        kind, key = _permission_for(path, request.method)
        if kind == "admin":
            if row["role"] != "admin":
                return jsonify(ok=False, error="该功能仅管理员可使用", need_permission=True), 403
        elif kind == "perm":
            if row["role"] != "admin":
                levels = _user_permission_levels(conn, row)
                name = MODULE_NAMES.get(key, key)
                if key not in levels:
                    return jsonify(ok=False, error=f"当前账号没有访问「{name}」模块的权限，请联系管理员开通", need_permission=True), 403
                if request.method not in ("GET", "HEAD", "OPTIONS"):
                    action = _mutation_action(path, request.method)
                    msg = _level_denied(name, levels.get(key), action)
                    if msg:
                        return jsonify(ok=False, error=msg, need_permission=True), 403
    return None


@bp.get("/api/brand")
def api_brand_public():
    """当前品牌配置（无需登录：登录页左上角图标与公司名称读取用）。"""
    with db_session() as conn:
        cfg = read_brand_config(conn)
    return jsonify(ok=True, **public_brand(cfg))


@bp.get("/api/brand/logo")
def api_brand_logo():
    """品牌图标（无需登录）：自定义图标文件，未自定义时回退默认 static/img/logo.png。"""
    name = ""
    with db_session() as conn:
        name = _safe_brand_logo_name(read_brand_config(conn).get("logo"))
    if name:
        p = brand_logo_dir() / name
        if p.is_file():
            mime = BRAND_LOGO_MIME.get(os.path.splitext(name)[1].lower(), "application/octet-stream")
            resp = send_file(str(p), mimetype=mime, conditional=False, max_age=0)
            resp.headers["X-Content-Type-Options"] = "nosniff"
            resp.headers["Cache-Control"] = "no-cache"
            return resp
    return current_app.send_static_file("img/logo.png")


@bp.get("/api/settings/brand")
def api_settings_brand_get():
    """管理员读取品牌设置（含默认值）。"""
    with db_session() as conn:
        cfg = read_brand_config(conn)
    return jsonify(ok=True, **public_brand(cfg),
                   defaults={"company_name": DEFAULT_COMPANY_NAME, "short_name": DEFAULT_SHORT_NAME})


@bp.post("/api/settings/brand")
def api_settings_brand_save():
    """管理员保存公司名称与简称（图标通过 /api/settings/brand/logo 上传）。"""
    data = request.get_json(silent=True) or {}
    company_name = _norm_brand_text(data.get("company_name"))
    short_name = _norm_brand_text(data.get("short_name"))
    if not company_name:
        raise ValueError("请填写公司名称")
    if len(company_name) > 40:
        raise ValueError("公司名称最多 40 个字符")
    if not short_name:
        raise ValueError("请填写公司简称")
    if len(short_name) > 20:
        raise ValueError("公司简称最多 20 个字符")
    with db_session() as conn:
        cfg = read_brand_config(conn)
        cfg["company_name"] = company_name
        cfg["short_name"] = short_name
        write_brand_config(conn, cfg)
    return jsonify(ok=True, **public_brand(cfg))


@bp.post("/api/settings/brand/logo")
def api_settings_brand_logo_upload():
    """管理员上传自定义图标（multipart 字段 file 或 logo）。"""
    f = request.files.get("file") or request.files.get("logo")
    ext, blob = _brand_logo_bytes(f)
    filename = _save_brand_logo_file(blob, ext)
    old = ""
    try:
        with db_session() as conn:
            cfg = read_brand_config(conn)
            old = _safe_brand_logo_name(cfg.get("logo"))
            cfg["logo"] = filename
            write_brand_config(conn, cfg)
    except Exception:
        try:
            (brand_logo_dir() / filename).unlink()
        except OSError:
            pass
        raise
    if old and old != filename:
        _remove_brand_logo_file(old)
    return jsonify(ok=True, **public_brand(cfg))


@bp.delete("/api/settings/brand/logo")
def api_settings_brand_logo_reset():
    """管理员恢复默认图标。"""
    old = ""
    with db_session() as conn:
        cfg = read_brand_config(conn)
        old = _safe_brand_logo_name(cfg.get("logo"))
        cfg["logo"] = ""
        write_brand_config(conn, cfg)
    if old:
        _remove_brand_logo_file(old)
    return jsonify(ok=True, **public_brand(cfg))


@bp.get("/api/auth/status")
def auth_status():
    with db_session() as conn:
        initialized = _users_exist(conn)
        row = current_user_row(conn)
        admin = conn.execute("SELECT username FROM users WHERE role='admin' ORDER BY id LIMIT 1").fetchone()
        admin_username = admin["username"] if admin else ADMIN_USERNAME
        user = _user_public(conn, row)
        totp_enabled = _totp_enabled(row)
        brand_cfg = public_brand(read_brand_config(conn))
    return jsonify(
        ok=True,
        brand=brand_cfg["short_name"],
        brand_config=brand_cfg,
        admin_username=admin_username,
        initialized=initialized,
        authenticated=bool(row),
        user=user,
        totp_enabled=totp_enabled,
        twofa_pending=bool(session.get("pending_2fa_uid")),
        modules=PERMISSION_MODULES,
        departments=DEPARTMENTS,
        perm_levels=PERM_LEVELS,
    )


# ---------------------------------------------------------------------------
# v2.1.0：登录记录（成功 / 失败均记录；按用户名只保留最近 10 条，按登录时间倒序展示）
# ---------------------------------------------------------------------------

LOGIN_LOG_KEEP = 10        # 每个用户名保留的最近登录记录条数
LOGIN_LOG_MAX_TOTAL = 500  # 全表上限（含不存在用户名的尝试），避免恶意尝试无限堆积


def _client_ip() -> str:
    """客户端 IP：直连取 remote_addr；反代场景下（FINANCE_TRUST_PROXY=1 启用 ProxyFix）已还原真实来源。"""
    return (request.remote_addr or "").strip()[:64]


def _login_log(conn, username, success: bool, reason: str = "", user_id=None):
    """记录一次登录结果（成功 / 失败都记录），并裁剪到该用户名最近 10 条；记录失败不影响登录流程。"""
    uname = (username or "").strip()[:64] or "(空)"
    try:
        conn.execute(
            "INSERT INTO login_logs(user_id, username, success, reason, ip, created_at) VALUES (?,?,?,?,?,?)",
            (user_id, uname, 1 if success else 0, (reason or "")[:60], _client_ip(), now_str()),
        )
        conn.execute(
            "DELETE FROM login_logs WHERE username=? AND id NOT IN "
            "(SELECT id FROM login_logs WHERE username=? ORDER BY created_at DESC, id DESC LIMIT ?)",
            (uname, uname, LOGIN_LOG_KEEP),
        )
        conn.execute(
            "DELETE FROM login_logs WHERE id NOT IN (SELECT id FROM login_logs ORDER BY id DESC LIMIT ?)",
            (LOGIN_LOG_MAX_TOTAL,),
        )
    except Exception:
        pass


@bp.post("/api/auth/setup")
def auth_setup():
    """初次使用：设置管理员账号（默认“安徽交科”，可修改）与密码，并同时设置公司名称、简称与图标（可选）；自动登录。"""
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data:
        data = request.form.to_dict() if request.form else {}
    username = _check_username(data.get("username") or ADMIN_USERNAME)
    pw = data.get("password")
    confirm = data.get("confirm")
    company_name = _norm_brand_text(data.get("company_name"))
    short_name = _norm_brand_text(data.get("short_name"))
    if company_name and len(company_name) > 40:
        raise ValueError("公司名称最多 40 个字符")
    if short_name and len(short_name) > 20:
        raise ValueError("公司简称最多 20 个字符")
    logo_staged = None
    logo_file = request.files.get("logo") if request.files else None
    if logo_file and logo_file.filename:
        logo_staged = _brand_logo_bytes(logo_file)  # 先校验（格式 / 大小），再随事务保存
    old_logo = ""
    with db_session() as conn:
        if _users_exist(conn):
            return jsonify(ok=False, error="管理员账号与密码已设置，请直接登录", initialized=True), 409
        _check_new_password(pw, confirm)
        ts = now_str()
        cur = conn.execute(
            "INSERT INTO users(username, password_hash, role, created_at, updated_at) VALUES (?,?,?,?,?)",
            (username, generate_password_hash(pw, method=HASH_METHOD), "admin", ts, ts),
        )
        uid = cur.lastrowid
        if company_name or short_name or logo_staged:
            cfg = read_brand_config(conn)
            if company_name:
                cfg["company_name"] = company_name
            if short_name:
                cfg["short_name"] = short_name
            if logo_staged:
                old_logo = _safe_brand_logo_name(cfg.get("logo"))
                cfg["logo"] = _save_brand_logo_file(logo_staged[1], logo_staged[0])
            write_brand_config(conn, cfg)
        row = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        _login_log(conn, row["username"], True, "初始化管理员", uid)
        user = _user_public(conn, row)
        brand_cfg = public_brand(read_brand_config(conn))
    if old_logo:
        _remove_brand_logo_file(old_logo)
    session.clear()
    session["uid"] = uid
    session.permanent = True
    return jsonify(ok=True, user=user, brand_config=brand_cfg)


@bp.post("/api/auth/login")
def auth_login():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    if not username or not password:
        raise ValueError("请输入用户名和密码")
    with db_session() as conn:
        if not _users_exist(conn):
            return jsonify(ok=False, error="尚未设置管理员账号，请先完成初次设置", need_setup=True), 400
        row = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if not row:
            _login_log(conn, username, False, "用户名不存在")
            bark.on_login_failure(conn, username, _client_ip())
            return jsonify(ok=False, error="用户名或密码错误"), 401
        if not check_password_hash(row["password_hash"], password):
            _login_log(conn, row["username"], False, "密码错误", row["id"])
            bark.on_login_failure(conn, row["username"], _client_ip())
            return jsonify(ok=False, error="用户名或密码错误"), 401
        if _totp_enabled(row):
            # 管理员已开启登录二次验证：密码校验通过后先进入“待验证”状态，不建立正式会话
            # 登录记录在二次验证通过 / 失败时写入，避免同一次登录记两条
            session.clear()
            session["pending_2fa_uid"] = row["id"]
            session["pending_2fa_at"] = int(time.time())
            session.permanent = True
            return jsonify(ok=True, need_2fa=True, username=row["username"])
        user = _user_public(conn, row)
        _login_log(conn, row["username"], True, "", row["id"])
    session.clear()
    session["uid"] = row["id"]
    session.permanent = True
    return jsonify(ok=True, user=user, need_set_password=bool(user.get("must_change_password")))


@bp.post("/api/auth/login-2fa")
def auth_login_2fa():
    """管理员登录第二步：校验 6 位 TOTP 动态码（或一次性恢复码），通过后才建立正式会话。"""
    data = request.get_json(silent=True) or {}
    code = _norm_code(data.get("code"))
    if not code:
        raise ValueError("请输入 6 位动态验证码或恢复码")
    uid = session.get("pending_2fa_uid")
    if not uid:
        return jsonify(ok=False, error="登录验证已失效，请重新输入用户名和密码", need_login=True), 401
    if time.time() - int(session.get("pending_2fa_at") or 0) > TOTP_PENDING_TTL:
        session.clear()
        return jsonify(ok=False, error="二次验证超时，请重新输入用户名和密码", need_login=True), 401
    with db_session() as conn:
        row = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if not row or not _totp_enabled(row):
            session.clear()
            return jsonify(ok=False, error="账号状态已变更，请重新登录", need_login=True), 401
        ok = _verify_totp(_row_get(row, "totp_secret", ""), code)
        used_recovery = False
        if not ok:
            used_recovery = _consume_recovery(conn, row, code)
            ok = used_recovery
        if not ok:
            _login_log(conn, row["username"], False, "两步验证失败", row["id"])
            bark.on_login_failure(conn, row["username"], _client_ip())
            return jsonify(ok=False, error="验证码不正确或已过期，请核对手机验证器后重新输入", need_2fa=True), 401
        user = _user_public(conn, row)
        recovery_left = max(0, len(_recovery_hashes(row)) - 1) if used_recovery else None
        _login_log(conn, row["username"], True, "两步验证（恢复码）" if used_recovery else "两步验证", row["id"])
    session.clear()
    session["uid"] = row["id"]
    session.permanent = True
    payload = dict(ok=True, user=user, need_set_password=bool(user.get("must_change_password")))
    if used_recovery:
        payload["used_recovery"] = True
        payload["recovery_left"] = recovery_left if recovery_left is not None else 0
    return jsonify(**payload)


@bp.post("/api/auth/logout")
def auth_logout():
    session.clear()
    return jsonify(ok=True)


@bp.post("/api/auth/change-password")
def auth_change_password():
    data = request.get_json(silent=True) or {}
    old = data.get("old_password") or ""
    new = data.get("new_password")
    confirm = data.get("confirm")
    with db_session() as conn:
        row = current_user_row(conn)
        if not row:
            return jsonify(ok=False, error="请先登录后再操作", need_login=True), 401
        forced = _must_change_password(row)
        if not forced and not check_password_hash(row["password_hash"], old):
            raise ValueError("原密码不正确")
        _check_new_password(new, confirm)
        if forced and check_password_hash(row["password_hash"], new):
            raise ValueError("新密码不能与初始密码相同，请设置新的登录密码")
        ts = now_str()
        conn.execute(
            "UPDATE users SET password_hash=?, must_change_password=0, updated_at=? WHERE id=?",
            (generate_password_hash(new, method=HASH_METHOD), ts, row["id"]),
        )
        # 用户已自行重新设置登录密码：其待处理的忘记密码申请一并标记为已处理
        conn.execute(
            "UPDATE password_reset_requests SET status='handled', handled_at=?, handled_by=? WHERE user_id=? AND status='pending'",
            (ts, row["username"] or "", row["id"]),
        )
    return jsonify(ok=True)


# ---------------------------------------------------------------------------
# 管理员登录二次验证（TOTP）管理接口（仅管理员）
# ---------------------------------------------------------------------------

def _totp_admin_denied(conn):
    me = current_user_row(conn)
    if not me or me["role"] != "admin":
        return None, (jsonify(ok=False, error="该功能仅管理员可使用", need_permission=True), 403)
    return me, None


@bp.get("/api/auth/totp/status")
def auth_totp_status():
    with db_session() as conn:
        me, denied = _totp_admin_denied(conn)
        if denied:
            return denied
        enabled = _totp_enabled(me)
        pending = bool(_row_get(me, "totp_pending_secret", "")) and not enabled
        left = len(_recovery_hashes(me)) if enabled else 0
        username = me["username"]
    return jsonify(
        ok=True, enabled=enabled, pending=pending, recovery_left=left, username=username,
        issuer=TOTP_ISSUER, digits=TOTP_DIGITS, period=TOTP_PERIOD,
    )


@bp.post("/api/auth/totp/setup")
def auth_totp_setup():
    """开启二次验证第一步：生成待绑定密钥与二维码（尚未生效，需输入动态码完成绑定）。"""
    with db_session() as conn:
        me, denied = _totp_admin_denied(conn)
        if denied:
            return denied
        if _totp_enabled(me):
            raise ValueError("登录二次验证已开启；如需更换绑定，请先关闭后再重新绑定")
        secret = _b32_secret()
        conn.execute(
            "UPDATE users SET totp_pending_secret=?, updated_at=? WHERE id=?",
            (crypto_store.encrypt_secret(secret), now_str(), me["id"]),
        )
        uri = _otpauth_uri(me["username"], secret)
        qr_svg = _qr_svg(uri)
        username = me["username"]
    return jsonify(
        ok=True, secret=secret, uri=uri, qr_svg=qr_svg,
        issuer=TOTP_ISSUER, account=username, digits=TOTP_DIGITS, period=TOTP_PERIOD,
    )


@bp.post("/api/auth/totp/enable")
def auth_totp_enable():
    """开启二次验证第二步：校验动态码后正式启用，并生成一次性恢复码（仅本次返回明文）。"""
    data = request.get_json(silent=True) or {}
    code = _norm_code(data.get("code"))
    if not code:
        raise ValueError("请输入手机验证器中的 6 位动态验证码")
    with db_session() as conn:
        me, denied = _totp_admin_denied(conn)
        if denied:
            return denied
        if _totp_enabled(me):
            raise ValueError("登录二次验证已开启，无需重复绑定")
        pending = _row_get(me, "totp_pending_secret", "")
        if not pending:
            raise ValueError("绑定二维码已失效，请重新获取二维码后再试")
        if not _verify_totp(pending, code):
            return jsonify(ok=False, error="验证码不正确或已过期，请核对手机验证器时间后重新输入", need_code=True), 400
        codes = _gen_recovery_codes()
        hashes = [_recovery_hash(c) for c in codes]
        conn.execute(
            "UPDATE users SET totp_secret=?, totp_pending_secret='', totp_enabled=1, totp_recovery=?, updated_at=? WHERE id=?",
            (crypto_store.encrypt_secret(pending), json.dumps(hashes), now_str(), me["id"]),
        )
    return jsonify(ok=True, enabled=True, recovery_codes=codes)


@bp.post("/api/auth/totp/disable")
def auth_totp_disable():
    """关闭二次验证：需校验当前动态码或一枚恢复码。"""
    data = request.get_json(silent=True) or {}
    code = _norm_code(data.get("code"))
    if not code:
        raise ValueError("请输入当前动态验证码或一枚恢复码")
    with db_session() as conn:
        me, denied = _totp_admin_denied(conn)
        if denied:
            return denied
        if not _totp_enabled(me):
            conn.execute(
                "UPDATE users SET totp_secret='', totp_pending_secret='', totp_enabled=0, totp_recovery='', updated_at=? WHERE id=?",
                (now_str(), me["id"]),
            )
            return jsonify(ok=True, enabled=False)
        ok = _verify_totp(_row_get(me, "totp_secret", ""), code)
        if not ok:
            ok = _consume_recovery(conn, me, code)
        if not ok:
            return jsonify(ok=False, error="动态验证码或恢复码不正确，无法关闭二次验证", need_code=True), 400
        conn.execute(
            "UPDATE users SET totp_secret='', totp_pending_secret='', totp_enabled=0, totp_recovery='', updated_at=? WHERE id=?",
            (now_str(), me["id"]),
        )
    return jsonify(ok=True, enabled=False)


@bp.post("/api/auth/totp/recovery-codes")
def auth_totp_recovery_codes():
    """重新生成一次性恢复码（旧恢复码全部失效）；需校验当前动态码。"""
    data = request.get_json(silent=True) or {}
    code = _norm_code(data.get("code"))
    if not code:
        raise ValueError("请输入手机验证器中的 6 位动态验证码")
    with db_session() as conn:
        me, denied = _totp_admin_denied(conn)
        if denied:
            return denied
        if not _totp_enabled(me):
            raise ValueError("尚未开启登录二次验证，无需生成恢复码")
        if not _verify_totp(_row_get(me, "totp_secret", ""), code):
            return jsonify(ok=False, error="验证码不正确或已过期，请重新输入", need_code=True), 400
        codes = _gen_recovery_codes()
        conn.execute(
            "UPDATE users SET totp_recovery=?, updated_at=? WHERE id=?",
            (json.dumps([_recovery_hash(c) for c in codes]), now_str(), me["id"]),
        )
    return jsonify(ok=True, recovery_codes=codes)


@bp.post("/api/auth/forgot-password")
def auth_forgot_password():
    """登录页「忘记密码」：提交重置申请，由管理员在「用户设置」中重新设置初始密码（公开接口，不泄露账号是否存在）。"""
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    if not username:
        raise ValueError("请填写用户名")
    with db_session() as conn:
        row = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if row and row["role"] != "admin":
            exist = conn.execute(
                "SELECT id FROM password_reset_requests WHERE user_id=? AND status='pending'", (row["id"],)
            ).fetchone()
            if not exist:
                conn.execute(
                    "INSERT INTO password_reset_requests(user_id, username, status, created_at) VALUES (?,?, 'pending', ?)",
                    (row["id"], row["username"], now_str()),
                )
    return jsonify(ok=True, message="已提交密码重置申请，请联系管理员重新设置初始密码")


@bp.get("/api/auth/reset-requests")
def api_reset_requests():
    """管理员查看待处理的密码重置申请。"""
    with db_session() as conn:
        me = current_user_row(conn)
        if not me or me["role"] != "admin":
            return jsonify(ok=False, error="该功能仅管理员可使用", need_permission=True), 403
        rows = conn.execute(
            """SELECT r.*, u.title AS title, u.role AS role FROM password_reset_requests r
               LEFT JOIN users u ON u.id = r.user_id
               WHERE r.status='pending' ORDER BY r.id DESC"""
        ).fetchall()
        items = [{
            "id": r["id"], "user_id": r["user_id"], "username": r["username"],
            "title": r["title"] or "", "created_at": r["created_at"],
        } for r in rows]
    return jsonify(ok=True, requests=items)


@bp.post("/api/auth/reset-requests/<int:rid>/dismiss")
def api_reset_request_dismiss(rid):
    """管理员忽略一条密码重置申请（不重置密码）。"""
    with db_session() as conn:
        me = current_user_row(conn)
        if not me or me["role"] != "admin":
            return jsonify(ok=False, error="该功能仅管理员可使用", need_permission=True), 403
        row = conn.execute("SELECT * FROM password_reset_requests WHERE id=?", (rid,)).fetchone()
        if not row:
            raise ValueError("申请不存在")
        if row["status"] == "pending":
            conn.execute(
                "UPDATE password_reset_requests SET status='dismissed', handled_at=?, handled_by=? WHERE id=?",
                (now_str(), me["username"] or "", rid),
            )
    return jsonify(ok=True)


# ---------------------------------------------------------------------------
# 用户管理（仅管理员）
# ---------------------------------------------------------------------------

@bp.get("/api/auth/users")
def api_users():
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM users ORDER BY CASE WHEN role='admin' THEN 0 ELSE 1 END, id").fetchall()
        logs_by_user = {}
        for r in conn.execute(
            "SELECT user_id, username, success, reason, ip, created_at FROM login_logs ORDER BY created_at DESC, id DESC"
        ).fetchall():
            logs_by_user.setdefault(r["username"], []).append({
                "success": bool(r["success"]),
                "reason": r["reason"] or "",
                "ip": r["ip"] or "",
                "created_at": r["created_at"] or "",
            })
        users = []
        for r in rows:
            u = _user_public(conn, r)
            u["created_at"] = r["created_at"]
            u["updated_at"] = r["updated_at"]
            u["login_logs"] = logs_by_user.get(r["username"], [])[:LOGIN_LOG_KEEP]
            users.append(u)
        pending = conn.execute(
            "SELECT * FROM password_reset_requests WHERE status='pending' ORDER BY id DESC"
        ).fetchall()
        reset_requests = [{
            "id": r["id"], "user_id": r["user_id"], "username": r["username"],
            "created_at": r["created_at"],
        } for r in pending]
    return jsonify(ok=True, users=users, modules=PERMISSION_MODULES, dept_options=DEPARTMENTS,
                   perm_levels=PERM_LEVELS, reset_requests=reset_requests)


@bp.post("/api/auth/users")
def api_user_create():
    data = request.get_json(silent=True) or {}
    username = _check_username(data.get("username"))
    pw = data.get("password")
    confirm = data.get("confirm") if data.get("confirm") is not None else pw
    raw_perms = data.get("permissions") if "permissions" in data else data.get("permission_levels")
    permissions = _norm_permissions(raw_perms)
    departments = _norm_departments(data.get("departments"))
    title = _norm_title(data.get("title"))
    with db_session() as conn:
        if conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            raise ValueError(f"用户名“{username}”已存在")
        _check_new_password(pw, confirm)
        ts = now_str()
        # 管理员设置的密码为初始密码：普通用户首次登录后须重新设置登录密码
        cur = conn.execute(
            "INSERT INTO users(username, password_hash, role, title, must_change_password, created_at, updated_at) VALUES (?,?,?,?,1,?,?)",
            (username, generate_password_hash(pw, method=HASH_METHOD), "user", title, ts, ts),
        )
        uid = cur.lastrowid
        for key, level in permissions.items():
            conn.execute("INSERT OR REPLACE INTO user_permissions(user_id, module_key, level) VALUES (?,?,?)", (uid, key, level))
        for dept in departments:
            conn.execute("INSERT OR IGNORE INTO user_departments(user_id, dept) VALUES (?,?)", (uid, dept))
        row = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        user = _user_public(conn, row)
    return jsonify(ok=True, user=user)


@bp.put("/api/auth/users/<int:uid>")
def api_user_update(uid):
    data = request.get_json(silent=True) or {}
    with db_session() as conn:
        row = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if not row:
            raise ValueError("用户不存在")
        ts = now_str()
        is_admin = row["role"] == "admin"
        if is_admin:
            # 管理员账号只允许维护部门/职务，密码请在右上角账号菜单修改
            if data.get("password") or "permissions" in data or "permission_levels" in data:
                raise ValueError("管理员账号请在右上角账号菜单中修改密码")
        if not is_admin and data.get("password"):
            pw = data.get("password")
            confirm = data.get("confirm") if data.get("confirm") is not None else pw
            _check_new_password(pw, confirm)
            # 管理员重置的密码同样为初始密码：用户下次登录须重新设置登录密码
            conn.execute(
                "UPDATE users SET password_hash=?, must_change_password=1, updated_at=? WHERE id=?",
                (generate_password_hash(pw, method=HASH_METHOD), ts, uid),
            )
            me = current_user_row(conn)
            conn.execute(
                "UPDATE password_reset_requests SET status='handled', handled_at=?, handled_by=? WHERE user_id=? AND status='pending'",
                (ts, (me["username"] if me else "") or "", uid),
            )
        if not is_admin and ("permissions" in data or "permission_levels" in data):
            raw_perms = data.get("permissions") if "permissions" in data else data.get("permission_levels")
            permissions = _norm_permissions(raw_perms)
            conn.execute("DELETE FROM user_permissions WHERE user_id=?", (uid,))
            for key, level in permissions.items():
                conn.execute("INSERT OR REPLACE INTO user_permissions(user_id, module_key, level) VALUES (?,?,?)", (uid, key, level))
        if "departments" in data:
            departments = _norm_departments(data.get("departments"))
            conn.execute("DELETE FROM user_departments WHERE user_id=?", (uid,))
            for dept in departments:
                conn.execute("INSERT OR IGNORE INTO user_departments(user_id, dept) VALUES (?,?)", (uid, dept))
        if "title" in data:
            conn.execute("UPDATE users SET title=? WHERE id=?", (_norm_title(data.get("title")), uid))
        conn.execute("UPDATE users SET updated_at=? WHERE id=?", (ts, uid))
        row = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        user = _user_public(conn, row)
    return jsonify(ok=True, user=user)


@bp.delete("/api/auth/users/<int:uid>")
def api_user_delete(uid):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if not row:
            raise ValueError("用户不存在")
        if row["role"] == "admin":
            raise ValueError("管理员账号不能删除")
        conn.execute("DELETE FROM user_permissions WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM user_departments WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM password_reset_requests WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM user_bark WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM login_logs WHERE user_id=? OR username=?", (uid, row["username"]))
        conn.execute("DELETE FROM users WHERE id=?", (uid,))
    return jsonify(ok=True)


def ensure_session_secret(conn=None):
    """读取或生成会话签名密钥（v2.0.0 起移出数据库：独立文件 data/.session_key，或 FINANCE_SESSION_SECRET）。

    - 文件/环境变量都没有时自动生成写入文件（权限 600）；
    - 旧版存在 app_meta.session_secret 的值会被清理（该值曾可被伪造管理员会话，不可再使用），
      升级后所有人需重新登录一次。
    """
    secret = crypto_store.load_or_create_session_secret(DB_PATH)
    if conn is not None:
        try:
            conn.execute("DELETE FROM app_meta WHERE key='session_secret'")
        except Exception:
            pass
    return secret


def reset_admin_password():
    """清空所有登录账号，下次启动时重新进入“初次设置账号密码”流程；业务数据不受影响。"""
    with db_session() as conn:
        conn.execute("DELETE FROM user_permissions")
        conn.execute("DELETE FROM user_departments")
        conn.execute("DELETE FROM password_reset_requests")
        conn.execute("DELETE FROM login_logs")
        conn.execute("DELETE FROM user_bark")
        conn.execute("DELETE FROM bark_logs")
        conn.execute("DELETE FROM app_meta WHERE key IN ('bark_login_alert')")
        conn.execute("DELETE FROM users")
    return True


def session_config():
    return {
        "SESSION_COOKIE_NAME": "ahjk_session",
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "PERMANENT_SESSION_LIFETIME": timedelta(days=SESSION_DAYS),
    }
