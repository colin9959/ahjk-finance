# -*- coding: utf-8 -*-
"""通用附件：证书扫描件、项目合同扫描件。

存储位置：数据库所在目录下的「附件」文件夹——
  - 证书扫描件：<数据目录>/附件/证书（Docker / NAS 即 /data/附件/证书）
  - 合同扫描件：<数据目录>/附件/合同（Docker / NAS 即 /data/附件/合同）
数据库 finance.db 在 data/ 下，附件与它同级放在 data/附件/，整目录拷贝 data/ 即可一起迁移。

- 文件名用随机编号保存（避免重名与非法字符），原文件名记录在 attachments.orig_name，下载时还原。
- 支持常见扫描件格式：JPG / PNG / WebP / BMP / GIF / TIF / PDF；单个文件 ≤ 30MB，每个记录最多 20 个附件。
- 删除证书 / 项目时由对应路由调用 purge_owner_attachments 一并清理附件记录与文件。
"""
import os
import re
import uuid
from pathlib import Path

from flask import Blueprint, jsonify, request, send_file

from db import DB_PATH, db_session, now_str
from routes_auth import current_user_row

bp = Blueprint("attachments", __name__)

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
    """附件根目录：与 finance.db 同级的「附件」文件夹（Docker / NAS 为 /data/附件）。"""
    return Path(DB_PATH).parent / "附件"


def folder_for(owner_type: str) -> Path:
    return attach_root() / KIND_FOLDER[OWNER_KIND[owner_type]]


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


def remove_files(paths):
    """删除物理文件（忽略不存在的文件）。"""
    for p in paths or []:
        try:
            os.remove(str(p))
        except OSError:
            pass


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
        raise ValueError("附件文件已丢失（请确认数据目录下的「附件」文件夹已随数据一起迁移）")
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
        rows = conn.execute(
            "SELECT * FROM attachments WHERE owner_type=? AND owner_id=? ORDER BY id",
            (owner_type, owner_id),
        ).fetchall()
        items = [public_attachment(r) for r in rows]
    return jsonify(
        ok=True, attachments=items, owner_type=owner_type, owner_id=owner_id,
        max_per_owner=MAX_PER_OWNER, max_file_mb=MAX_FILE_BYTES // (1024 * 1024),
        allowed_ext=[e.lstrip(".") for e in ALLOWED_EXTS],
        folder="/".join(["附件", KIND_FOLDER[OWNER_KIND[owner_type]]]),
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
    folder = folder_for(owner_type)
    rel_dir = KIND_FOLDER[kind]
    written = []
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
            folder.mkdir(parents=True, exist_ok=True)
            ts = now_str()
            ids = []
            for orig, ext, data in staged:
                stored = uuid.uuid4().hex + ext
                target = folder / stored
                target.write_bytes(data)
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
        remove_files(written)
        raise
    return jsonify(ok=True, attachments=items, count=len(items), folder="/".join(["附件", rel_dir]))


@bp.get("/api/attachments/<int:aid>/view")
def api_attachment_view(aid):
    with db_session() as conn:
        d, path = _resolve_file(conn, aid)
    ext = os.path.splitext(d["orig_name"] or "")[1].lower()
    mime = d["mime"] or EXT_MIME.get(ext, "application/octet-stream")
    if mime not in EXT_MIME.values():
        mime = "application/octet-stream"
    resp = send_file(str(path), mimetype=mime, as_attachment=False, download_name=d["orig_name"] or path.name,
                     conditional=True, max_age=0)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


@bp.get("/api/attachments/<int:aid>/download")
def api_attachment_download(aid):
    with db_session() as conn:
        d, path = _resolve_file(conn, aid)
    ext = os.path.splitext(d["orig_name"] or "")[1].lower()
    mime = d["mime"] or EXT_MIME.get(ext, "application/octet-stream")
    if mime not in EXT_MIME.values():
        mime = "application/octet-stream"
    resp = send_file(str(path), mimetype=mime, as_attachment=True, download_name=d["orig_name"] or path.name,
                     conditional=True, max_age=0)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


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
