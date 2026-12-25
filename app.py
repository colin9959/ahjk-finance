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
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_file
from werkzeug.exceptions import HTTPException

import crypto_store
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

    try:
        conn = connect()
    except crypto_store.CryptoError as e:
        print("=" * 56, file=sys.stderr, flush=True)
        print("  启动失败：数据加密检查未通过", file=sys.stderr, flush=True)
        print(f"  {e}", file=sys.stderr, flush=True)
        print("=" * 56, file=sys.stderr, flush=True)
        sys.exit(2)
    try:
        init_schema(conn)
        n = conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
        if n == 0:
            create_company(conn, "我的公司")
        secret = ensure_session_secret(conn)
        conn.commit()
    finally:
        conn.close()
    # v2.1.0：附件加密（证书 / 合同 / 审批附件）：确保附件密钥可用，并把遗留明文附件自动加密
    # v2.1.7：附件目录可由环境变量 FINANCE_ATTACH_DIR 指定（默认仍是数据库同级「附件」）；
    #         设置了自定义目录时，首次启动把旧 data/附件 复制到新目录（旧目录原样保留）
    attach_root = crypto_store.attach_root()
    try:
        ainfo = crypto_store.ensure_attachment_key(DB_PATH, attach_root)
        mres = crypto_store.migrate_legacy_attach_dir()
    except crypto_store.CryptoError as e:
        print("=" * 56, file=sys.stderr, flush=True)
        print("  启动失败：附件目录 / 加密检查未通过", file=sys.stderr, flush=True)
        print(f"  {e}", file=sys.stderr, flush=True)
        print("=" * 56, file=sys.stderr, flush=True)
        sys.exit(2)
    if mres.get("migrated"):
        print(
            f"[attach] 附件目录：{mres['root']}（由 {crypto_store.ATTACH_DIR_ENV} 指定）；"
            f"已从旧目录 {mres['legacy']} 复制 {mres['copied']} 个附件（跳过已存在 {mres['skipped']} 个；"
            "旧目录原样保留，确认新目录附件可正常查看后可自行清理）",
            flush=True,
        )
    elif mres.get("custom"):
        print(f"[attach] 附件目录：{mres['root']}（由 {crypto_store.ATTACH_DIR_ENV} 指定）", flush=True)
    ares = crypto_store.migrate_attachments_encrypt(attach_root)
    if ainfo.get("generated"):
        print(f"[crypto] 已生成附件密钥文件：{ainfo['source']}（请与 .dbkey 一起备份）", flush=True)
    if ares["converted"] or ares["failed"]:
        line = f"[crypto] 附件加密：本次加密遗留明文附件 {ares['converted']} 个（已加密跳过 {ares['skipped']} 个）"
        if ares["failed"]:
            line += f"；失败 {len(ares['failed'])} 个，已保留原文件、下次启动自动重试：{', '.join(ares['failed'][:5])}"
        print(line, flush=True)
    app.secret_key = secret
    app.config.update(session_config())
    info = crypto_store.get_status()
    if info.get("migrated"):
        print("[crypto] 检测到明文旧库，已自动迁移为 SQLCipher 加密库（原明文备份见 data/backup/）", flush=True)


# 密钥运维命令（--set-db-key / --rekey）不依赖常规启动流程，避免“密钥缺失时无法执行命令”
_SKIP_BOOT = any(a in ("--set-db-key", "--rekey") for a in sys.argv[1:])
if not _SKIP_BOOT:
    ensure_runtime_db()

# 注册路由
from routes_analysis import bp as analysis_bp  # noqa: E402
from routes_approval import bp as approval_bp  # noqa: E402
from routes_attachments import bp as attachments_bp  # noqa: E402
from routes_auth import bp as auth_bp  # noqa: E402
from routes_backup import bp as backup_bp  # noqa: E402
from routes_bark import bp as bark_bp  # noqa: E402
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
app.register_blueprint(bark_bp)
app.register_blueprint(attachments_bp)
app.register_blueprint(approval_bp)
app.register_blueprint(records_bp)

APP_VERSION = "2.1.7"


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
    return jsonify(ok=True, app="安徽交科", version=APP_VERSION, encrypted=True)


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
        # waitress 3.x 默认会清除 X-Forwarded-* 请求头（ProxyFix 因此拿不到真实客户端 IP）。
        # FINANCE_TRUST_PROXY=1 时：设了 FINANCE_TRUSTED_PROXY（反代来源 IP）则只信任该来源，
        # 否则关闭清除、由 ProxyFix 统一还原（与旧版行为一致）。
        kw = {}
        try:
            from waitress.adjustments import Adjustments

            has_proxy_cfg = "clear_untrusted_proxy_headers" in Adjustments._param_map
        except Exception:
            has_proxy_cfg = False
        if has_proxy_cfg and os.environ.get("FINANCE_TRUST_PROXY") == "1":
            trusted = (os.environ.get("FINANCE_TRUSTED_PROXY") or "").strip()
            if trusted:
                kw.update(
                    trusted_proxy=trusted,
                    trusted_proxy_count=1,
                    trusted_proxy_headers={
                        "x-forwarded-for",
                        "x-forwarded-proto",
                        "x-forwarded-host",
                        "x-forwarded-port",
                    },
                )
            else:
                kw["clear_untrusted_proxy_headers"] = False
        serve(app, host=host, port=port, threads=threads, ident="ahjk-finance", **kw)
    else:
        print("  服务模式：Flask 内置服务器", flush=True)
        app.run(host=host, port=port, debug=False, threaded=True, use_reloader=False)


def _parse_flag_value(flag):
    """取 --xxx value 或 --xxx=value 形式的参数值。"""
    for i, a in enumerate(sys.argv[1:], start=1):
        if a == flag and i + 1 < len(sys.argv):
            return sys.argv[i + 1]
        if a.startswith(flag + "="):
            return a.split("=", 1)[1]
    return ""


def cmd_set_db_key():
    """--set-db-key：生成新的数据库密钥文件（已有密钥不覆盖）。"""
    try:
        if (os.environ.get("FINANCE_DB_KEY") or "").strip():
            raise crypto_store.DbKeyError("当前通过环境变量 FINANCE_DB_KEY 提供密钥，无需再生成密钥文件")
        path = crypto_store.db_key_path(DB_PATH)
        if path.exists():
            all_lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
            if all_lines:
                fp = crypto_store.key_fingerprint(crypto_store.normalize_key(all_lines[0]))
                print(f"密钥文件已存在：{path}（指纹 {fp}），未覆盖。", flush=True)
                print("如确需更换密钥，请使用 --rekey（会先自动备份数据库再换密钥）。", flush=True)
                return
        if DB_PATH.exists() and DB_PATH.stat().st_size > 0 and not crypto_store.is_plaintext_db(DB_PATH):
            raise crypto_store.DbKeyError(
                f"数据库已加密但密钥文件不存在，不能重新生成新密钥（那样打不开原库）。请恢复原密钥文件到 {path}。"
            )
        key = crypto_store.generate_db_key()
        crypto_store.write_key_file(path, key)
        print(f"已生成数据库密钥文件：{path}", flush=True)
        print(f"密钥指纹：{crypto_store.key_fingerprint(key)}", flush=True)
        print("请立即把该文件单独备份到与数据库备份不同的位置；丢失密钥后数据库将永久无法打开。", flush=True)
    except (crypto_store.CryptoError, OSError) as e:
        print(f"操作失败：{e}", file=sys.stderr, flush=True)
        sys.exit(2)


def cmd_rekey():
    """--rekey [--new-key <64位hex>]：更换数据库密钥（先自动备份，失败可用备份恢复）。"""
    new_env = (os.environ.get("FINANCE_DB_KEY_NEW") or "").strip()
    new_arg = _parse_flag_value("--new-key") or new_env
    try:
        if (os.environ.get("FINANCE_DB_KEY") or "").strip():
            raise crypto_store.DbKeyError(
                "当前密钥来自环境变量 FINANCE_DB_KEY，不支持直接 --rekey。"
                "请先把密钥写入密钥文件并去掉该环境变量后再执行。"
            )
        key_path = crypto_store.db_key_path(DB_PATH)
        if not DB_PATH.exists() or DB_PATH.stat().st_size == 0:
            raise crypto_store.DbKeyError(f"数据库文件不存在：{DB_PATH}")
        info = crypto_store.ensure_ready(DB_PATH)
        old_key = info["key"]
        new_key = crypto_store.normalize_key(new_arg) if new_arg else crypto_store.generate_db_key()
        if new_key == old_key:
            raise crypto_store.DbKeyError("新密钥与当前密钥相同，无需更换")
        plain_totp = crypto_store.read_encrypted_totp_secrets(DB_PATH, old_key)
        bk = crypto_store.rekey_database(DB_PATH, old_key, new_key)
        crypto_store.write_key_file(key_path, new_key)
        crypto_store.set_active_key(new_key)
        n_totp = 0
        try:
            n_totp = crypto_store.rewrite_encrypted_totp_secrets(DB_PATH, new_key, plain_totp)
        except Exception as e:  # noqa: BLE001
            print(f"警告：数据库密钥已更换，但 TOTP 二次验证密钥重新加密失败：{e}", file=sys.stderr, flush=True)
            print(f"  请用换密钥前备份 {bk} 与旧密钥恢复后重试。", file=sys.stderr, flush=True)
            sys.exit(3)
        print("数据库密钥已更换成功。", flush=True)
        print(f"  旧密钥指纹：{crypto_store.key_fingerprint(old_key)}", flush=True)
        print(f"  新密钥指纹：{crypto_store.key_fingerprint(new_key)}", flush=True)
        if n_totp:
            print(f"  已用新密钥重新加密 TOTP 二次验证密钥 {n_totp} 条", flush=True)
        print(f"  换密钥前备份：{bk}（用旧密钥加密，请妥善保存）", flush=True)
        print(f"  新密钥已写入：{key_path}", flush=True)
        print("  如其它地方保存了旧密钥备份，请更新；升级/迁移时请携带该密钥文件。", flush=True)
    except (crypto_store.CryptoError, OSError) as e:
        print(f"操作失败：{e}", file=sys.stderr, flush=True)
        sys.exit(2)


def main():
    if "--set-db-key" in sys.argv:
        cmd_set_db_key()
        return
    if "--rekey" in sys.argv:
        cmd_rekey()
        return
    if "--reset-password" in sys.argv:
        from routes_auth import ADMIN_USERNAME, reset_admin_password

        reset_admin_password()
        print(f"已清除登录账号，下次打开软件时请重新设置管理员账号（默认「{ADMIN_USERNAME}」）和密码（业务数据不受影响）。", flush=True)
        return
    if "--bark-upgrade-note" in sys.argv:
        # 系统升级前提醒：python app.py --bark-upgrade-note pre 新版本号（升级脚本在停止服务前调用）
        from routes_bark import send_upgrade_pre

        idx = sys.argv.index("--bark-upgrade-note")
        target = ""
        for a in sys.argv[idx + 1:]:
            if a.startswith("-") or a.strip().lower() in ("pre", "before", "post", "after"):
                continue
            target = a.strip()
        ok = send_upgrade_pre(target)
        print("升级前提示已推送给管理员" if ok else "升级前提示未发送（未配置 Bark 推送或发送超时）", flush=True)
        return
    # 启动后台自动备份调度（按 app_meta 中的 backup_config 定时执行）
    from routes_backup import start_scheduler

    start_scheduler()
    # 启动 Bark 推送调度（每日待办摘要 / 证件到期提醒 / 升级完成后提示）
    from routes_bark import start_scheduler as start_bark_scheduler

    start_bark_scheduler(APP_VERSION)
    host = (os.environ.get("FINANCE_HOST") or "127.0.0.1").strip() or "127.0.0.1"
    is_local = host in LOOPBACK_HOSTS
    port_env = (os.environ.get("FINANCE_PORT") or "").strip()
    if port_env:
        port = int(port_env)
    else:
        port = _pick_port(host, 8765)
    local_url = f"http://127.0.0.1:{port}"
    status = crypto_store.get_status()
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
    if status.get("encrypted"):
        print(f"  数据库加密：已启用（SQLCipher 4，密钥指纹 {status.get('key_fp') or '-'}，来源：{status.get('key_source') or '-'}）", flush=True)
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
