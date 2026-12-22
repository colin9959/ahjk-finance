# -*- coding: utf-8 -*-
"""操作记录：项目编码库 / 发票查询统计 / 报销登记 的近期导入记录与新增记录。

- 各写入接口在入库成功后调用 log_operation() 记录一批操作的记录 ID；
- 列表所有登录用户可查看（按模块校验访问权限）；
- 删除记录会按模块级联删除该批写入的数据，且仅管理员可操作（路由内再次校验角色）。
"""
from flask import Blueprint, jsonify, request, session

from core import body, get_company_or_404, query_int
from db import db_session, now_str
from routes_attachments import purge_owner_attachments, remove_files
from routes_auth import _user_permission_levels, current_user_row

bp = Blueprint("records", __name__)

RECORD_MODULES = {
    "projects": "项目编码库",
    "invoices": "发票查询统计",
    "reimburse": "报销登记",
}

MODULE_PERM_KEY = {
    "projects": "projects",
    "invoices": "invoices",
    "reimburse": "reimburse",
}


def log_operation(conn, module, op_type, company_id, title, detail, record_ids, kinds=None, row_count=None):
    """写入一条操作记录（同一批新增/导入的 record_ids 归到一条记录下）。

    - module: projects / invoices / reimburse
    - op_type: import（导入）/ manual（新增）
    - kinds: 与 record_ids 等长的类别列表（发票用 'in' / 'out'，其余留空）
    返回新记录批次 ID；record_ids 为空时不写入，返回 None。
    """
    ids = []
    for x in (record_ids or []):
        try:
            v = int(x)
        except (TypeError, ValueError):
            continue
        if v > 0:
            ids.append(v)
    if not ids:
        return None
    uid = session.get("uid")
    uname = ""
    if uid:
        u = conn.execute("SELECT username FROM users WHERE id=?", (uid,)).fetchone()
        if u:
            uname = u["username"] or ""
    cur = conn.execute(
        """INSERT INTO op_batches(module, op_type, company_id, title, detail, row_count, created_by, created_by_name, created_at)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (module, op_type, int(company_id or 0), (title or "")[:260], (detail or "")[:400],
         int(row_count if row_count is not None else len(ids)), uid, uname, now_str()),
    )
    batch_id = cur.lastrowid
    for i, rid in enumerate(ids):
        kind = kinds[i] if (kinds and i < len(kinds)) else ""
        conn.execute(
            "INSERT OR IGNORE INTO op_batch_items(batch_id, record_id, kind) VALUES (?,?,?)",
            (batch_id, rid, kind or ""),
        )
    return batch_id


def _chunks(seq, size=400):
    for i in range(0, len(seq), size):
        yield seq[i:i + size]


@bp.get("/api/records")
def api_records():
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    module = (request.args.get("module") or "").strip()
    if module and module not in RECORD_MODULES:
        raise ValueError("记录类型无效")
    try:
        limit = int(request.args.get("limit") or 30)
    except (TypeError, ValueError):
        limit = 30
    limit = max(1, min(limit, 100))
    with db_session() as conn:
        get_company_or_404(conn, cid)
        user = current_user_row(conn)
        if not user:
            return jsonify(ok=False, error="请先登录后再操作"), 401
        allowed = None
        if user["role"] != "admin":
            levels = _user_permission_levels(conn, user)
            allowed = {m for m in RECORD_MODULES if MODULE_PERM_KEY[m] in levels}
            if module and module not in allowed:
                name = RECORD_MODULES[module]
                return jsonify(ok=False, error=f"当前账号没有访问「{name}」模块的权限，请联系管理员开通", need_permission=True), 403
        where = ["company_id=?"]
        params = [cid]
        if module:
            where.append("module=?")
            params.append(module)
        elif allowed is not None:
            # 未指定模块时，普通用户只能看到其有权限模块的记录
            if not allowed:
                rows = []
                return jsonify(ok=True, records=rows, modules=RECORD_MODULES)
            where.append("module IN (%s)" % ",".join("?" for _ in sorted(allowed)))
            params.extend(sorted(allowed))
        rows = [dict(r) for r in conn.execute(
            f"SELECT * FROM op_batches WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT ?",
            params + [limit],
        ).fetchall()]
    for r in rows:
        if r.get("created_at") and len(r["created_at"]) >= 16:
            r["created_at"] = r["created_at"][:19]
    return jsonify(ok=True, records=rows, modules=RECORD_MODULES)


@bp.delete("/api/records/<int:bid>")
def api_record_delete(bid):
    data = body()
    if not data.get("confirm1") or not data.get("confirm2"):
        raise ValueError("删除记录需要两次确认")
    files_to_remove = []
    with db_session() as conn:
        user = current_user_row(conn)
        if not user or user["role"] != "admin":
            return jsonify(ok=False, error="该功能仅管理员可使用", need_permission=True), 403
        b = conn.execute("SELECT * FROM op_batches WHERE id=?", (bid,)).fetchone()
        if not b:
            raise ValueError("记录不存在或已被删除")
        module = b["module"]
        cid = b["company_id"]
        if module not in RECORD_MODULES:
            raise ValueError("记录类型无效")
        items = conn.execute("SELECT record_id, kind FROM op_batch_items WHERE batch_id=?", (bid,)).fetchall()
        deleted = 0
        skipped = 0
        skipped_note = ""
        if module == "projects":
            ids = sorted({int(r["record_id"]) for r in items})
            if ids:
                proj_rows = []
                for chunk in _chunks(ids):
                    ph = ",".join("?" for _ in chunk)
                    proj_rows.extend(conn.execute(f"SELECT id, code FROM projects WHERE id IN ({ph})", chunk).fetchall())
                codes = [r["code"] for r in proj_rows]
                used_codes = set()
                for chunk in _chunks(codes):
                    ph = ",".join("?" for _ in chunk)
                    for u in conn.execute(f"SELECT DISTINCT project_code FROM invoices_out WHERE project_code IN ({ph})", chunk).fetchall():
                        used_codes.add(u["project_code"])
                del_ids = []
                for r in proj_rows:
                    if r["code"] in used_codes:
                        skipped += 1
                    else:
                        del_ids.append(int(r["id"]))
                if del_ids:
                    files_to_remove = purge_owner_attachments(conn, "project", del_ids)
                    for chunk in _chunks(del_ids):
                        ph = ",".join("?" for _ in chunk)
                        cur = conn.execute(f"DELETE FROM projects WHERE id IN ({ph})", chunk)
                        deleted += cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
                if skipped:
                    skipped_note = f"其中 {skipped} 个项目已被销售发票引用，无法删除"
        elif module == "invoices":
            out_ids = sorted({int(r["record_id"]) for r in items if r["kind"] == "out"})
            in_ids = sorted({int(r["record_id"]) for r in items if r["kind"] == "in"})
            other_ids = sorted({int(r["record_id"]) for r in items if r["kind"] not in ("in", "out")})
            for chunk in _chunks(out_ids):
                ph = ",".join("?" for _ in chunk)
                conn.execute(f"DELETE FROM receipts WHERE company_id=? AND invoice_id IN ({ph})", [cid] + chunk)
                cur = conn.execute(f"DELETE FROM invoices_out WHERE company_id=? AND id IN ({ph})", [cid] + chunk)
                deleted += cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
            for chunk in _chunks(in_ids):
                ph = ",".join("?" for _ in chunk)
                cur = conn.execute(f"DELETE FROM invoices_in WHERE company_id=? AND id IN ({ph})", [cid] + chunk)
                deleted += cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
            # 兼容旧记录未区分类别的情况（按存在的表兜底）
            if other_ids:
                for chunk in _chunks(other_ids):
                    ph = ",".join("?" for _ in chunk)
                    cur = conn.execute(f"DELETE FROM invoices_in WHERE company_id=? AND id IN ({ph})", [cid] + chunk)
                    deleted += cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
        elif module == "reimburse":
            ids = sorted({int(r["record_id"]) for r in items})
            for chunk in _chunks(ids):
                ph = ",".join("?" for _ in chunk)
                cur = conn.execute(f"DELETE FROM reimbursements WHERE company_id=? AND id IN ({ph})", [cid] + chunk)
                deleted += cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
        if skipped_note and deleted == 0 and skipped > 0:
            raise ValueError(f"该记录中有 {skipped} 个项目已被销售发票引用，无法删除；请先处理相关发票后再试")
        conn.execute("DELETE FROM op_batch_items WHERE batch_id=?", (bid,))
        conn.execute("DELETE FROM op_batches WHERE id=?", (bid,))
    if files_to_remove:
        remove_files(files_to_remove)
    return jsonify(ok=True, deleted=deleted, skipped=skipped, skipped_note=skipped_note)
