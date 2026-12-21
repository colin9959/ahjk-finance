# -*- coding: utf-8 -*-
"""登录认证与用户权限：首次进入可自定义管理员账号与密码；管理员可新增普通用户并分配可访问模块。"""
from datetime import timedelta
import re
import secrets

from flask import Blueprint, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from db import db_session, now_str

bp = Blueprint("auth", __name__)

BRAND_NAME = "安徽交科"
ADMIN_USERNAME = "安徽交科"  # 旧账本 / 重置后的默认管理员用户名（首次设置时可自行修改）
HASH_METHOD = "pbkdf2:sha256"
PW_MIN, PW_MAX = 6, 64
USERNAME_MIN, USERNAME_MAX = 2, 32
SESSION_DAYS = 30

# 可分配权限的模块（顺序即前端展示顺序）
# public=True：所有登录用户默认开通（审批模块：所有人可发起申请，不随用户权限勾选变化）
PERMISSION_MODULES = [
    {"key": "ledger", "name": "流水表", "dept": "finance"},
    {"key": "reimburse", "name": "报销登记", "dept": "finance"},
    {"key": "projects", "name": "项目编码库", "dept": "finance"},
    {"key": "invoices", "name": "发票查询统计", "dept": "finance"},
    {"key": "parties", "name": "供应商库", "dept": "finance"},
    {"key": "collections", "name": "项目回款统计", "dept": "finance"},
    {"key": "guarantee", "name": "保证金查询", "dept": "finance"},
    {"key": "summary", "name": "汇总查询统计", "dept": "finance"},
    {"key": "approval_payment", "name": "付款申请", "dept": "finance", "public": True},
    {"key": "approval_invoice", "name": "开票申请", "dept": "finance", "public": True},
    {"key": "approval_deposit", "name": "保证金申请", "dept": "finance", "public": True},
    {"key": "biz_settlement", "name": "合作项目结算", "dept": "business"},
    {"key": "warehouse", "name": "仓管台账", "dept": "general"},
    {"key": "certificates", "name": "证书统计", "dept": "general"},
    {"key": "approval_purchase", "name": "采购申请", "dept": "purchase", "public": True},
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
    "/api/auth/status",
    "/api/auth/setup",
    "/api/auth/login",
    "/api/auth/logout",
    "/api/auth/forgot-password",
}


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
    if path.startswith("/api/auth/") or path == "/api/health":
        return ("any", "")
    if path in ("/api/bootstrap", "/api/home/overview"):
        return ("any", "")
    if path.startswith("/api/backup"):
        return ("admin", "")
    if (path.startswith("/api/companies") or path.startswith("/api/accounts")
            or path.startswith("/api/fee-types")):
        return ("admin", "")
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
    if path.startswith("/api/transactions") or path.startswith("/api/import") or path.startswith("/api/export/flows"):
        return ("perm", "ledger")
    if path.startswith("/api/reimburse") or path.startswith("/api/export/reimburse"):
        return ("perm", "reimburse")
    if (path.startswith("/api/parties") or path.startswith("/api/export/parties")
            or path.startswith("/api/export/party-flows")):
        return ("perm", "parties")
    if path.startswith("/api/collections") or path.startswith("/api/export/collections"):
        return ("perm", "collections")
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


@bp.get("/api/auth/status")
def auth_status():
    with db_session() as conn:
        initialized = _users_exist(conn)
        row = current_user_row(conn)
        admin = conn.execute("SELECT username FROM users WHERE role='admin' ORDER BY id LIMIT 1").fetchone()
        admin_username = admin["username"] if admin else ADMIN_USERNAME
        user = _user_public(conn, row)
    return jsonify(
        ok=True,
        brand=BRAND_NAME,
        admin_username=admin_username,
        initialized=initialized,
        authenticated=bool(row),
        user=user,
        modules=PERMISSION_MODULES,
        departments=DEPARTMENTS,
        perm_levels=PERM_LEVELS,
    )


@bp.post("/api/auth/setup")
def auth_setup():
    """初次使用：设置管理员账号（默认“安徽交科”，可修改）与密码，并自动登录。"""
    data = request.get_json(silent=True) or {}
    username = _check_username(data.get("username") or ADMIN_USERNAME)
    pw = data.get("password")
    confirm = data.get("confirm")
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
        row = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        user = _user_public(conn, row)
    session.clear()
    session["uid"] = uid
    session.permanent = True
    return jsonify(ok=True, user=user)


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
        if not row or not check_password_hash(row["password_hash"], password):
            return jsonify(ok=False, error="用户名或密码错误"), 401
        user = _user_public(conn, row)
    session.clear()
    session["uid"] = row["id"]
    session.permanent = True
    return jsonify(ok=True, user=user, need_set_password=bool(user.get("must_change_password")))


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
        users = []
        for r in rows:
            u = _user_public(conn, r)
            u["created_at"] = r["created_at"]
            u["updated_at"] = r["updated_at"]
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
        conn.execute("DELETE FROM users WHERE id=?", (uid,))
    return jsonify(ok=True)


def ensure_session_secret(conn):
    """读取或生成会话签名密钥（存于 app_meta，随数据库文件一起保存）。"""
    row = conn.execute("SELECT value FROM app_meta WHERE key='session_secret'").fetchone()
    if row and row["value"]:
        return row["value"]
    secret = secrets.token_hex(32)
    conn.execute("INSERT OR REPLACE INTO app_meta(key, value) VALUES ('session_secret', ?)", (secret,))
    return secret


def reset_admin_password():
    """清空所有登录账号，下次启动时重新进入“初次设置账号密码”流程；业务数据不受影响。"""
    with db_session() as conn:
        conn.execute("DELETE FROM user_permissions")
        conn.execute("DELETE FROM user_departments")
        conn.execute("DELETE FROM password_reset_requests")
        conn.execute("DELETE FROM users")
    return True


def session_config():
    return {
        "SESSION_COOKIE_NAME": "ahjk_session",
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "PERMANENT_SESSION_LIFETIME": timedelta(days=SESSION_DAYS),
    }
