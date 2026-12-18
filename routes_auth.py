# -*- coding: utf-8 -*-
"""登录认证：管理员账号「安徽交科」，密码在初次登录时由用户设置。"""
from datetime import timedelta
import secrets

from flask import Blueprint, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from db import db_session, now_str

bp = Blueprint("auth", __name__)

BRAND_NAME = "安徽交科"
ADMIN_USERNAME = "安徽交科"
HASH_METHOD = "pbkdf2:sha256"
PW_MIN, PW_MAX = 6, 64
SESSION_DAYS = 30

# 无需登录即可访问的接口
PUBLIC_API = {
    "/api/health",
    "/api/auth/status",
    "/api/auth/setup",
    "/api/auth/login",
    "/api/auth/logout",
}


def _user_public(row):
    if not row:
        return None
    return {"id": row["id"], "username": row["username"], "role": row["role"]}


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
    return None


@bp.get("/api/auth/status")
def auth_status():
    with db_session() as conn:
        initialized = _users_exist(conn)
        row = current_user_row(conn)
    return jsonify(
        ok=True,
        brand=BRAND_NAME,
        admin_username=ADMIN_USERNAME,
        initialized=initialized,
        authenticated=bool(row),
        user=_user_public(row),
    )


@bp.post("/api/auth/setup")
def auth_setup():
    """初次使用：为管理员账号「安徽交科」设置密码，并自动登录。"""
    data = request.get_json(silent=True) or {}
    pw = data.get("password")
    confirm = data.get("confirm")
    with db_session() as conn:
        if _users_exist(conn):
            return jsonify(ok=False, error="管理员密码已设置，请直接登录", initialized=True), 409
        _check_new_password(pw, confirm)
        ts = now_str()
        cur = conn.execute(
            "INSERT INTO users(username, password_hash, role, created_at, updated_at) VALUES (?,?,?,?,?)",
            (ADMIN_USERNAME, generate_password_hash(pw, method=HASH_METHOD), "admin", ts, ts),
        )
        uid = cur.lastrowid
    session.clear()
    session["uid"] = uid
    session.permanent = True
    return jsonify(ok=True, user={"id": uid, "username": ADMIN_USERNAME, "role": "admin"})


@bp.post("/api/auth/login")
def auth_login():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    if not username or not password:
        raise ValueError("请输入用户名和密码")
    with db_session() as conn:
        if not _users_exist(conn):
            return jsonify(ok=False, error="尚未设置管理员密码，请先完成初次设置", need_setup=True), 400
        row = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    if not row or not check_password_hash(row["password_hash"], password):
        return jsonify(ok=False, error="用户名或密码错误"), 401
    session.clear()
    session["uid"] = row["id"]
    session.permanent = True
    return jsonify(ok=True, user=_user_public(row))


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
        if not check_password_hash(row["password_hash"], old):
            raise ValueError("原密码不正确")
        _check_new_password(new, confirm)
        conn.execute(
            "UPDATE users SET password_hash=?, updated_at=? WHERE id=?",
            (generate_password_hash(new, method=HASH_METHOD), now_str(), row["id"]),
        )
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
    """清空所有登录账号，下次启动时重新进入“初次设置密码”流程；业务数据不受影响。"""
    with db_session() as conn:
        conn.execute("DELETE FROM users")
    return True


def session_config():
    return {
        "SESSION_COOKIE_NAME": "ahjk_session",
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "PERMANENT_SESSION_LIFETIME": timedelta(days=SESSION_DAYS),
    }
