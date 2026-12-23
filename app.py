# -*- coding: utf-8 -*-
"""安徽交科 · 企业自用流水查询软件 —— Flask 入口。

桌面版：默认只监听 127.0.0.1 并自动打开浏览器（行为不变）。
NAS / 服务器版：设置环境变量 FINANCE_HOST=0.0.0.0、FINANCE_NO_BROWSER=1 即可对外提供服务。
"""
import os
import socket
import sys
import threading
import traceback
import webbrowser

from flask import Flask, jsonify, render_template, request, send_file
from werkzeug.exceptions import HTTPException

from db import DB_PATH, connect, create_company, init_schema, resource_dir

BASE = resource_dir()
app = Flask(
    __name__,
    template_folder=str(BASE / "templates"),
    static_folder=str(BASE / "static"),
)
app.config["MAX_CONTENT_LENGTH"] = 80 * 1024 * 1024  # 单次上传上限 80MB
app.json.ensure_ascii = False

# 经反向代理（如 lucky + https）访问时，设置 FINANCE_TRUST_PROXY=1 让 Flask 识别真实协议/主机
if os.environ.get("FINANCE_TRUST_PROXY") == "1":
    from werkzeug.middleware.proxy_fix import ProxyFix

    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1)


def ensure_runtime_db():
    from routes_auth import ensure_session_secret, session_config

    conn = connect()
    try:
        init_schema(conn)
        n = conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
        if n == 0:
            create_company(conn, "我的公司")
        secret = ensure_session_secret(conn)
        conn.commit()
    finally:
        conn.close()
    app.secret_key = secret
    app.config.update(session_config())


ensure_runtime_db()

# 注册路由
from routes_analysis import bp as analysis_bp  # noqa: E402
from routes_approval import bp as approval_bp  # noqa: E402
from routes_attachments import bp as attachments_bp  # noqa: E402
from routes_auth import bp as auth_bp  # noqa: E402
from routes_backup import bp as backup_bp  # noqa: E402
from routes_bidding import bp as bidding_bp  # noqa: E402
from routes_business import bp as business_bp  # noqa: E402
from routes_general import bp as general_bp  # noqa: E402
from routes_invoice import bp as invoice_bp  # noqa: E402
from routes_ledger import bp as ledger_bp  # noqa: E402
from routes_loans import bp as loans_bp  # noqa: E402
from routes_records import bp as records_bp  # noqa: E402

app.register_blueprint(auth_bp)
app.register_blueprint(ledger_bp)
app.register_blueprint(loans_bp)
app.register_blueprint(invoice_bp)
app.register_blueprint(analysis_bp)
app.register_blueprint(business_bp)
app.register_blueprint(bidding_bp)
app.register_blueprint(general_bp)
app.register_blueprint(backup_bp)
app.register_blueprint(attachments_bp)
app.register_blueprint(approval_bp)
app.register_blueprint(records_bp)

APP_VERSION = "1.4.5"


@app.get("/")
def index():
    from routes_auth import get_brand_public

    return render_template("index.html", version=APP_VERSION, brand=get_brand_public())


@app.get("/favicon.ico")
def favicon():
    from routes_auth import BRAND_LOGO_MIME, brand_logo_path

    p = brand_logo_path()
    if p is not None:
        mime = BRAND_LOGO_MIME.get(os.path.splitext(p.name)[1].lower(), "image/png")
        resp = send_file(str(p), mimetype=mime, conditional=False, max_age=0)
        resp.headers["Cache-Control"] = "no-cache"
        return resp
    return app.send_static_file("img/logo.png")


@app.get("/api/health")
def health():
    return jsonify(ok=True, app="安徽交科", version=APP_VERSION)


@app.errorhandler(ValueError)
def handle_value_error(e):
    return jsonify(ok=False, error=str(e)), 400


@app.errorhandler(413)
def handle_too_large(e):
    return jsonify(ok=False, error="上传文件过大，单次上传请控制在 80MB 以内"), 413


@app.errorhandler(HTTPException)
def handle_http(e):
    if request.path.startswith("/api/"):
        return jsonify(ok=False, error=e.description or "请求失败"), e.code or 500
    return e


@app.errorhandler(Exception)
def handle_unexpected(e):
    traceback.print_exc()
    if request.path.startswith("/api/"):
        return jsonify(ok=False, error=f"服务器处理失败：{e}"), 500
    raise e


LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _pick_port(host, start=8765, tries=30):
    for port in range(start, start + tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    return start


def _lan_ip():
    """探测本机局域网 IP（仅用于启动日志提示，失败返回空串）。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return ""


def _serve(host: str, port: int):
    """优先用 waitress（纯 Python、多线程、适合常驻服务），没装则回退 Flask 自带服务器。"""
    threads = int(os.environ.get("FINANCE_THREADS") or 8)
    try:
        from waitress import serve
    except ImportError:
        serve = None
    if serve is not None:
        print(f"  服务模式：waitress（{threads} 线程）", flush=True)
        serve(app, host=host, port=port, threads=threads, ident="ahjk-finance")
    else:
        print("  服务模式：Flask 内置服务器", flush=True)
        app.run(host=host, port=port, debug=False, threaded=True, use_reloader=False)


def main():
    if "--reset-password" in sys.argv:
        from routes_auth import ADMIN_USERNAME, reset_admin_password

        reset_admin_password()
        print(f"已清除登录账号，下次打开软件时请重新设置管理员账号（默认「{ADMIN_USERNAME}」）和密码（业务数据不受影响）。", flush=True)
        return
    # 启动后台自动备份调度（按 app_meta 中的 backup_config 定时执行）
    from routes_backup import start_scheduler

    start_scheduler()
    host = (os.environ.get("FINANCE_HOST") or "127.0.0.1").strip() or "127.0.0.1"
    is_local = host in LOOPBACK_HOSTS
    port_env = (os.environ.get("FINANCE_PORT") or "").strip()
    if port_env:
        port = int(port_env)
    else:
        port = _pick_port(host, 8765)
    local_url = f"http://127.0.0.1:{port}"
    print("=" * 56, flush=True)
    print("  安徽交科 · 企业自用办公系统", flush=True)
    if is_local:
        print(f"  访问地址：{local_url}", flush=True)
    else:
        print(f"  监听地址：{host}:{port}（服务器 / 容器模式）", flush=True)
        lan_ip = _lan_ip()
        if lan_ip and host in ("0.0.0.0", "::"):
            print(f"  局域网访问：http://{lan_ip}:{port}", flush=True)
        print(f"  本机访问：{local_url}", flush=True)
    print(f"  数据文件：{DB_PATH}", flush=True)
    if is_local:
        print("  关闭本窗口即可退出软件（数据自动保存）", flush=True)
    else:
        print("  服务运行中，按 Ctrl+C 或停止容器退出（数据自动保存）", flush=True)
    print("=" * 56, flush=True)
    if is_local and not os.environ.get("FINANCE_NO_BROWSER"):
        threading.Timer(0.9, lambda: webbrowser.open(local_url)).start()
    if not is_local:
        _serve(host, port)
        return
    app.run(host=host, port=port, debug=False, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
