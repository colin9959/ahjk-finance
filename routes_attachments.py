# -*- coding: utf-8 -*-
"""通用附件：证书扫描件、项目合同扫描件。

存储位置：附件根目录默认是数据库所在目录下的「附件」文件夹（Docker / NAS 即 /data/附件）；
v2.1.7 起可用环境变量 FINANCE_ATTACH_DIR 指定到数据目录之外的独立目录（如 /attachments，compose 卷映射），
统一由 crypto_store.attach_root() 解析（routes_approval / routes_auth 公司图标 / 启动迁移同一来源）。
按业务归类到子文件夹：
  - 项目合同：附件/合同/<项目编码-项目名称>/
  - 企业证书：附件/证书/企业资料/<证书名称>/
  - 人员证书：附件/证书/人员证书/<姓名>/<证书名称>/
数据库 finance.db 在 data/ 下，默认附件与它同级放在 data/附件/；使用自定义附件目录时请与 .attach_key
（默认仍在 data/ 下）一起备份，旧 data/附件 在首次启动时自动复制到新目录且原样保留。

- 文件名用随机编号保存（避免重名与非法字符），原文件名记录在 attachments.orig_name，下载时还原。
- 子目录名称按项目编码/名称、证书名称、人员姓名生成并清洗非法字符；旧版扁平存放的文件在上传时自动归入对应子目录。
- 支持常见扫描件格式：JPG / PNG / WebP / BMP / GIF / TIF / PDF；单个文件 ≤ 30MB，每个记录最多 20 个附件。
- 删除证书 / 项目时由对应路由调用 purge_owner_attachments 一并清理附件记录与文件。
"""
import io
import os
import re
import shutil
import uuid
from pathlib import Path

from flask import Blueprint, jsonify, request, send_file

import crypto_store
from db import db_session, now_str
from routes_auth import current_user_row

bp = Blueprint("attachments", __name__)


# ---- 附件加密（v2.1.0）：附件文件在磁盘上为 AES-256-GCM 密文（AHJKATT1 魔数头），
#      上传时加密落盘、查看/下载时内存解密返回；读取时兼容尚未迁移的旧明文文件。
def write_attachment_file(path: Path, data: bytes):
    """把附件明文加密后原子写入磁盘（先写 .enc_tmp 再替换）。"""
    crypto_store.write_encrypted_file(path, data)


def read_attachment_file(path: Path) -> bytes:
    """读取附件明文（自动解密；旧明文附件原样返回）。"""
    try:
        return crypto_store.read_decrypted_file(path)
    except crypto_store.AttachmentError as e:
        raise ValueError(str(e)) from None


def send_attachment_response(path: Path, filename: str, mime: str, as_attachment: bool):
    """发送解密后的附件内容（不回传密文）；禁止缓存，避免浏览器留存明文副本。"""
    data = read_attachment_file(path)
    resp = send_file(io.BytesIO(data), mimetype=mime, as_attachment=as_attachment,
                     download_name=filename or path.name, conditional=False, max_age=0)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "private, no-store"
    return resp

# 归属类型 → 附件类别
OWNER_KIND = {
    "cert_company": "cert",
    "cert_person": "cert",
    "project": "contract",
}
# 附件类别 → 存放子目录（附件/<子目录>）
KIND_FOLDER = {"cert": "证书", "contract": "合同"}

EXT_MIME = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".webp": "image/webp", ".bmp": "image/bmp", ".gif": "image/gif",
    ".tif": "image/tiff", ".tiff": "image/tiff", ".pdf": "application/pdf",
}
ALLOWED_EXTS = list(EXT_MIME.keys())
EXT_LABEL = "JPG / JPEG / PNG / WEBP / BMP / GIF / TIF / PDF"
MAX_FILE_BYTES = 30 * 1024 * 1024
MAX_PER_OWNER = 20

OWNER_TABLE = {
    "cert_company": "cert_company",
    "cert_person": "cert_person",
    "project": "projects",
}


def attach_root() -> Path:
    """附件根目录：FINANCE_ATTACH_DIR 优先，默认数据库同级「附件」（与 crypto_store.attach_root 同一配置）。"""
    return crypto_store.attach_root()


def folder_for(owner_type: str) -> Path:
    """附件类别根目录（旧扁平目录，兼容保留）。"""
    return attach_root() / KIND_FOLDER[OWNER_KIND[owner_type]]


def _safe_seg(value, fallback="", max_len=60) -> str:
    """清洗用作文件夹名的单个路径段：去掉非法字符、首尾空格与点，限制长度。"""
    s = str(value or "").strip()
    s = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", s)
    s = re.sub(r"\s+", " ", s).strip(" .")
    if not s:
        return fallback
    s = s[:max_len].strip(" .")
    return s or fallback


def owner_rel_dir(conn, owner_type, owner_id) -> str:
    """归属记录对应的附件子目录（相对「附件」目录，用 / 分隔）。

    - project      → 合同/<项目编码-项目名称>
    - cert_company → 证书/企业资料/<证书名称>
    - cert_person  → 证书/人员证书/<姓名>/<证书名称>
    """
    if owner_type not in OWNER_KIND:
        raise ValueError("附件归属类型不正确")
    kind_folder = KIND_FOLDER[OWNER_KIND[owner_type]]
    if owner_type == "project":
        row = conn.execute("SELECT code, name FROM projects WHERE id=?", (owner_id,)).fetchone()
        code = _safe_seg(row["code"] if row else "", "", 40)
        name = _safe_seg(row["name"] if row else "", "", 60)
        seg = f"{code}-{name}" if (code and name) else (code or name or "未命名项目")
        return f"{kind_folder}/{_safe_seg(seg, '未命名项目', 100)}"
    if owner_type == "cert_company":
        row = conn.execute("SELECT name FROM cert_company WHERE id=?", (owner_id,)).fetchone()
        cert_name = _safe_seg(row["name"] if row else "", "未命名证书", 60)
        return f"{kind_folder}/企业资料/{cert_name}"
    row = conn.execute("SELECT name, cert_type FROM cert_person WHERE id=?", (owner_id,)).fetchone()
    person = _safe_seg(row["name"] if row else "", "未命名人员", 40)
    cert_name = _safe_seg(row["cert_type"] if row else "", "未分类证书", 60)
    return f"{kind_folder}/人员证书/{person}/{cert_name}"


def _dir_path(rel_dir: str) -> Path:
    return attach_root().joinpath(*[seg for seg in rel_dir.split("/") if seg])


def _owner_row(conn, owner_type, owner_id):
    table = OWNER_TABLE[owner_type]
    return conn.execute(f"SELECT id, company_id FROM {table} WHERE id=?", (owner_id,)).fetchone()


def _safe_orig_name(name) -> str:
    """保留原文件名（仅用于展示与下载），去掉路径与非法字符，限制长度。"""
    base = os.path.basename(str(name or "").replace("\\", "/"))
    base = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", base).strip(" .")
    if not base:
        base = "未命名文件"
    stem, ext = os.path.splitext(base)
    ext = ext[:12]
    stem = (stem or "未命名文件")[:96]
    return stem + ext


def _fmt_size(n) -> str:
    n = int(n or 0)
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / 1024 / 1024:.2f} MB"


def public_attachment(row) -> dict:
    orig = row["orig_name"] or row["stored_name"] or ""
    ext = os.path.splitext(orig)[1].lower()
    mime = row["mime"] or EXT_MIME.get(ext, "application/octet-stream")
    return {
        "id": row["id"],
        "owner_type": row["owner_type"],
        "owner_id": row["owner_id"],
        "name": orig,
        "mime": mime,
        "size": int(row["size"] or 0),
        "size_label": _fmt_size(row["size"]),
        "is_image": mime.startswith("image/"),
        "is_pdf": mime == "application/pdf",
        "uploaded_by": row["uploaded_by"] or "",
        "created_at": row["created_at"] or "",
        "view_url": f"/api/attachments/{row['id']}/view",
        "download_url": f"/api/attachments/{row['id']}/download",
    }


def attachments_by_owner(conn, owner_type, owner_ids=None):
    """批量取某类归属记录的附件：{owner_id: [public_attachment, ...]}。"""
    sql = "SELECT * FROM attachments WHERE owner_type=?"
    params = [owner_type]
    if owner_ids is not None:
        ids = [int(x) for x in owner_ids]
        if not ids:
            return {}
        sql += " AND owner_id IN (" + ",".join("?" for _ in ids) + ")"
        params += ids
    sql += " ORDER BY id"
    out = {}
    for r in conn.execute(sql, params).fetchall():
        out.setdefault(r["owner_id"], []).append(public_attachment(r))
    return out


def purge_owner_attachments(conn, owner_type, owner_ids):
    """删除若干归属记录的全部附件数据库行；返回待删除的物理文件路径（调用方在事务提交后 remove_files）。"""
    ids = []
    for x in owner_ids or []:
        try:
            ids.append(int(x))
        except (TypeError, ValueError):
            continue
    if not ids or owner_type not in OWNER_KIND:
        return []
    ph = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"SELECT rel_path FROM attachments WHERE owner_type=? AND owner_id IN ({ph})",
        [owner_type] + ids,
    ).fetchall()
    if not rows:
        return []
    conn.execute(f"DELETE FROM attachments WHERE owner_type=? AND owner_id IN ({ph})", [owner_type] + ids)
    root = attach_root().resolve()
    paths = []
    for r in rows:
        p = (attach_root() / (r["rel_path"] or "")).resolve()
        try:
            p.relative_to(root)
        except ValueError:
            continue
        paths.append(p)
    return paths


def _prune_empty_dirs(start: Path, root: Path):
    """删除文件后向上清理空的子文件夹（只删到附件根目录为止）。"""
    try:
        cur = start.resolve()
        root = root.resolve()
        cur.relative_to(root)
    except (OSError, ValueError):
        return
    while cur != root:
        try:
            cur.rmdir()
        except OSError:
            break
        cur = cur.parent


def remove_files(paths):
    """删除物理文件（忽略不存在的文件），并清理因此变空的子文件夹。"""
    root = attach_root()
    for p in paths or []:
        try:
            pp = Path(p).resolve()
            os.remove(str(pp))
        except OSError:
            continue
        _prune_empty_dirs(pp.parent, root)


def _relocate_legacy_files(conn, owner_type, owner_id, rel_dir: str, folder: Path):
    """旧版扁平存放在 附件/证书/ 或 附件/合同/ 的该记录附件，顺带移动到新的业务子目录。"""
    rows = conn.execute(
        "SELECT id, stored_name, rel_path FROM attachments WHERE owner_type=? AND owner_id=? ORDER BY id",
        (owner_type, owner_id),
    ).fetchall()
    root = attach_root()
    for r in rows:
        rp = (r["rel_path"] or "").replace("\\", "/")
        if rp.startswith(rel_dir + "/"):
            continue
        stored = r["stored_name"] or os.path.basename(rp)
        if not stored:
            continue
        src = (attach_root() / rp).resolve()
        try:
            src.relative_to(root.resolve())
        except ValueError:
            continue
        dst = folder / stored
        new_rel = f"{rel_dir}/{stored}"
        try:
            if src.is_file():
                if dst.exists():
                    continue
                folder.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dst))
                _prune_empty_dirs(src.parent, root)
                # 旧版明文附件搬迁后立即加密（已加密的保持原样）
                try:
                    if not crypto_store.is_encrypted_attachment_file(dst):
                        write_attachment_file(dst, dst.read_bytes())
                except Exception:
                    pass
            conn.execute("UPDATE attachments SET rel_path=?, stored_name=? WHERE id=?", (new_rel, stored, r["id"]))
        except OSError:
            continue


def _resolve_file(conn, aid):
    row = conn.execute("SELECT * FROM attachments WHERE id=?", (aid,)).fetchone()
    if not row:
        raise ValueError("附件不存在或已删除")
    d = dict(row)
    root = attach_root().resolve()
    path = (attach_root() / (d.get("rel_path") or "")).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        raise ValueError("附件路径异常")
    if not path.is_file():
        raise ValueError(f"附件文件已丢失（当前附件目录：{root}；请确认该目录已随数据一起迁移）")
    return d, path


# ===========================================================================
# 接口
# ===========================================================================

@bp.get("/api/attachments")
def api_attachments_list():
    owner_type = (request.args.get("owner_type") or "").strip()
    try:
        owner_id = int(request.args.get("owner_id") or 0)
    except (TypeError, ValueError):
        owner_id = 0
    if owner_type not in OWNER_KIND:
        raise ValueError("附件归属类型不正确")
    with db_session() as conn:
        if not _owner_row(conn, owner_type, owner_id):
            raise ValueError("记录不存在或已删除")
        rel_dir = owner_rel_dir(conn, owner_type, owner_id)
        rows = conn.execute(
            "SELECT * FROM attachments WHERE owner_type=? AND owner_id=? ORDER BY id",
            (owner_type, owner_id),
        ).fetchall()
        items = [public_attachment(r) for r in rows]
    return jsonify(
        ok=True, attachments=items, owner_type=owner_type, owner_id=owner_id,
        max_per_owner=MAX_PER_OWNER, max_file_mb=MAX_FILE_BYTES // (1024 * 1024),
        allowed_ext=[e.lstrip(".") for e in ALLOWED_EXTS],
        folder="/".join(["附件"] + rel_dir.split("/")),
        attach_dir=str(attach_root()), attach_dir_custom=crypto_store.attach_dir_custom(),
    )


@bp.post("/api/attachments")
def api_attachment_upload():
    owner_type = (request.form.get("owner_type") or "").strip()
    try:
        owner_id = int(request.form.get("owner_id") or 0)
    except (TypeError, ValueError):
        owner_id = 0
    if owner_type not in OWNER_KIND:
        raise ValueError("附件归属类型不正确")
    files = [f for f in request.files.getlist("files") if f and f.filename]
    if not files:
        raise ValueError(f"请选择要上传的扫描件（支持 {EXT_LABEL}）")
    # 先校验全部文件，再统一落盘 + 入库，避免部分成功
    staged = []
    for f in files:
        orig = _safe_orig_name(f.filename)
        ext = os.path.splitext(orig)[1].lower()
        if ext not in EXT_MIME:
            raise ValueError(f"文件「{orig}」格式不支持，仅支持 {EXT_LABEL} 扫描件")
        data = f.read(MAX_FILE_BYTES + 1)
        if not data:
            raise ValueError(f"文件「{orig}」内容为空（0 字节），请确认文件已完整保存后重新选择")
        if len(data) > MAX_FILE_BYTES:
            raise ValueError(f"文件「{orig}」超过 {MAX_FILE_BYTES // (1024 * 1024)}MB，请压缩后再上传")
        staged.append((orig, ext, data))

    kind = OWNER_KIND[owner_type]
    written = []
    rel_dir = ""
    try:
        with db_session() as conn:
            owner = _owner_row(conn, owner_type, owner_id)
            if not owner:
                raise ValueError("记录不存在或已删除")
            existing = conn.execute(
                "SELECT COUNT(*) FROM attachments WHERE owner_type=? AND owner_id=?",
                (owner_type, owner_id),
            ).fetchone()[0]
            if existing + len(staged) > MAX_PER_OWNER:
                raise ValueError(
                    f"每条记录最多保存 {MAX_PER_OWNER} 个附件（当前已有 {existing} 个，本次选择 {len(staged)} 个），请先删除不需要的附件"
                )
            user = current_user_row(conn)
            uploaded_by = (user["username"] if user else "") or ""
            company_id = int(owner["company_id"] or 0) if owner["company_id"] is not None else 0
            # 按业务归类到子目录：合同/<项目编码-项目名称>、证书/企业资料/<证书名称>、证书/人员证书/<姓名>/<证书名称>
            rel_dir = owner_rel_dir(conn, owner_type, owner_id)
            folder = _dir_path(rel_dir)
            folder.mkdir(parents=True, exist_ok=True)
            _relocate_legacy_files(conn, owner_type, owner_id, rel_dir, folder)
            ts = now_str()
            ids = []
            for orig, ext, data in staged:
                stored = uuid.uuid4().hex + ext
                target = folder / stored
                write_attachment_file(target, data)
                written.append(target)
                cur = conn.execute(
                    """INSERT INTO attachments(company_id, kind, owner_type, owner_id, orig_name, stored_name,
                       rel_path, mime, size, uploaded_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (company_id, kind, owner_type, owner_id, orig, stored,
                     f"{rel_dir}/{stored}", EXT_MIME[ext], len(data), uploaded_by, ts),
                )
                ids.append(cur.lastrowid)
            ph = ",".join("?" for _ in ids)
            rows = conn.execute(f"SELECT * FROM attachments WHERE id IN ({ph}) ORDER BY id", ids).fetchall()
            items = [public_attachment(r) for r in rows]
    except Exception:
        if written:
            remove_files(written)
        if rel_dir:
            _prune_empty_dirs(_dir_path(rel_dir), attach_root())
        raise
    return jsonify(ok=True, attachments=items, count=len(items), folder="/".join(["附件"] + rel_dir.split("/")),
                   attach_dir=str(attach_root()), attach_dir_custom=crypto_store.attach_dir_custom())


@bp.get("/api/attachments/<int:aid>/view")
def api_attachment_view(aid):
    with db_session() as conn:
        d, path = _resolve_file(conn, aid)
    ext = os.path.splitext(d["orig_name"] or "")[1].lower()
    mime = d["mime"] or EXT_MIME.get(ext, "application/octet-stream")
    if mime not in EXT_MIME.values():
        mime = "application/octet-stream"
    return send_attachment_response(path, d["orig_name"] or path.name, mime, as_attachment=False)


@bp.get("/api/attachments/<int:aid>/download")
def api_attachment_download(aid):
    with db_session() as conn:
        d, path = _resolve_file(conn, aid)
    ext = os.path.splitext(d["orig_name"] or "")[1].lower()
    mime = d["mime"] or EXT_MIME.get(ext, "application/octet-stream")
    if mime not in EXT_MIME.values():
        mime = "application/octet-stream"
    return send_attachment_response(path, d["orig_name"] or path.name, mime, as_attachment=True)


@bp.delete("/api/attachments/<int:aid>")
def api_attachment_delete(aid):
    paths = []
    with db_session() as conn:
        row = conn.execute("SELECT * FROM attachments WHERE id=?", (aid,)).fetchone()
        if not row:
            raise ValueError("附件不存在或已删除")
        conn.execute("DELETE FROM attachments WHERE id=?", (aid,))
        root = attach_root().resolve()
        p = (attach_root() / (row["rel_path"] or "")).resolve()
        try:
            p.relative_to(root)
            paths.append(p)
        except ValueError:
            pass
    remove_files(paths)
    return jsonify(ok=True)
