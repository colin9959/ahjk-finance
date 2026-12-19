# -*- coding: utf-8 -*-
"""模块二/三：项目编码库、进项与销售发票、收款关联。"""
import re

from flask import Blueprint, jsonify, request

import exports as xls
from core import (
    body,
    get_company_or_404,
    period_label,
    period_suffix,
    project_lookup,
    query_int,
    range_args,
    range_body,
    sort_projects,
    xlsx_response,
)
from db import db_session, now_str
from routes_attachments import attachments_by_owner, purge_owner_attachments, remove_files
from parsers import (
    clean_name,
    clean_text,
    fmt_percent,
    normalize_name,
    parse_date,
    parse_invoice_excel,
    parse_invoice_pdf,
    parse_project_workbook,
    to_float,
)

bp = Blueprint("invoice", __name__)


def _money(v) -> float:
    return round(to_float(v), 2)


def _rate(v):
    if v is None or v == "":
        return None
    if isinstance(v, str):
        s = v.strip().replace("%", "")
        if not s:
            return None
        try:
            x = float(s)
        except ValueError:
            return None
        if "%" in v:
            return round(x / 100.0, 6)
        return round(x / 100.0, 6) if x > 1 else round(x, 6)
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return round(x, 6)


# ===========================================================================
# 模块二：项目编码库
# ===========================================================================

PROJECT_FIELDS = ["seq", "code", "name", "contract_amount", "sign_date", "source", "party_a", "party_b",
                  "invoice_tax_rate", "manager", "archive_no", "archive_content"]


def _project_filters(args, alias=""):
    p = (alias + ".") if alias else ""
    where, params = [], []
    date_from, date_to = range_args()
    if date_from:
        where.append(f"{p}sign_date <> '' AND {p}sign_date >= ?")
        params.append(date_from)
    if date_to:
        where.append(f"{p}sign_date <> '' AND {p}sign_date <= ?")
        params.append(date_to)
    q = clean_text(args.get("q"))
    if q:
        like = f"%{q}%"
        where.append(f"({p}code LIKE ? OR {p}name LIKE ? OR {p}party_a LIKE ? OR {p}party_b LIKE ? OR {p}manager LIKE ? OR {p}archive_no LIKE ?)")
        params.extend([like] * 6)
    return (" WHERE " + " AND ".join(where)) if where else "", params


@bp.get("/api/projects")
def api_projects():
    # 项目编码库为同一账户下所有公司共用，不再按公司过滤（company_id 参数仅为兼容保留）
    where, params = _project_filters(request.args)
    with db_session() as conn:
        rows = [dict(r) for r in conn.execute(
            f"SELECT * FROM projects{where}",
            params,
        ).fetchall()]
        # 每个项目附带合同扫描件列表（附件存放于 数据目录/附件/合同）
        amap = attachments_by_owner(conn, "project", [r["id"] for r in rows])
    for r in rows:
        r["attachments"] = amap.get(r["id"], [])
        r["attachment_count"] = len(r["attachments"])
    return jsonify(ok=True, projects=sort_projects(rows))


def _project_payload(conn, cid, data, existing=None):
    code = clean_text(data.get("code")) if "code" in data else (existing["code"] if existing else "")
    if not code:
        raise ValueError("请填写项目编码")
    name = clean_text(data.get("name")) if "name" in data else (existing["name"] if existing else "")
    if not name:
        raise ValueError("请填写项目名称")
    seq_raw = data.get("seq") if "seq" in data else (existing["seq"] if existing else None)
    if seq_raw in (None, ""):
        seq = conn.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM projects").fetchone()[0]
    else:
        try:
            seq = int(float(seq_raw))
        except (TypeError, ValueError):
            raise ValueError("序号必须是整数")
    sign_raw = data.get("sign_date") if "sign_date" in data else (existing["sign_date"] if existing else "")
    if sign_raw:
        sign_date = parse_date(sign_raw)
        if not sign_date:
            raise ValueError("签订日期格式无效")
    else:
        sign_date = ""
    ca_raw = data.get("contract_amount") if "contract_amount" in data else (existing["contract_amount"] if existing else None)
    contract_amount = None if ca_raw in (None, "", "/") else _money(ca_raw)
    return {
        "seq": seq,
        "code": code[:60],
        "name": name[:200],
        "contract_amount": contract_amount,
        "sign_date": sign_date,
        "source": clean_text(data.get("source")) if "source" in data else (existing["source"] if existing else ""),
        "party_a": clean_text(data.get("party_a")) if "party_a" in data else (existing["party_a"] if existing else ""),
        "party_b": clean_text(data.get("party_b")) if "party_b" in data else (existing["party_b"] if existing else ""),
        "invoice_tax_rate": clean_text(data.get("invoice_tax_rate")) if "invoice_tax_rate" in data else (existing["invoice_tax_rate"] if existing else ""),
        "manager": clean_text(data.get("manager")) if "manager" in data else (existing["manager"] if existing else ""),
        "archive_no": clean_text(data.get("archive_no")) if "archive_no" in data else (existing["archive_no"] if existing else ""),
        "archive_content": clean_text(data.get("archive_content")) if "archive_content" in data else (existing["archive_content"] if existing else ""),
    }


@bp.post("/api/projects")
def api_project_create():
    data = body()
    cid = int(data.get("company_id") or 0)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        p = _project_payload(conn, cid, data)
        if conn.execute("SELECT 1 FROM projects WHERE code=?", (p["code"],)).fetchone():
            raise ValueError(f"项目编码“{p['code']}”已存在（项目编码库为所有公司共用）")
        ts = now_str()
        cur = conn.execute(
            """INSERT INTO projects(company_id, seq, code, name, contract_amount, sign_date, source, party_a, party_b,
               invoice_tax_rate, manager, archive_no, archive_content, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (cid, p["seq"], p["code"], p["name"], p["contract_amount"], p["sign_date"], p["source"], p["party_a"],
             p["party_b"], p["invoice_tax_rate"], p["manager"], p["archive_no"], p["archive_content"], ts, ts),
        )
        row = dict(conn.execute("SELECT * FROM projects WHERE id=?", (cur.lastrowid,)).fetchone())
    return jsonify(ok=True, project=row)


@bp.put("/api/projects/<int:pid>")
def api_project_update(pid):
    data = body()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
        if not row:
            raise ValueError("项目不存在")
        existing = dict(row)
        cid = existing["company_id"]
        p = _project_payload(conn, cid, data, existing)
        if p["code"] != existing["code"]:
            if conn.execute("SELECT 1 FROM projects WHERE code=? AND id<>?", (p["code"], pid)).fetchone():
                raise ValueError(f"项目编码“{p['code']}”已存在（项目编码库为所有公司共用）")
            # 项目编码库全公司共用：所有公司发票、报销中引用了旧编码的快照同步更新编码与名称
            conn.execute("UPDATE invoices_out SET project_code=? WHERE project_code=?", (p["code"], existing["code"]))
            conn.execute("UPDATE reimbursements SET project_code=? WHERE project_code=?", (p["code"], existing["code"]))
        conn.execute("UPDATE invoices_out SET project_name=? WHERE project_code=?", (p["name"], p["code"]))
        conn.execute("UPDATE reimbursements SET project_name=? WHERE project_code=?", (p["name"], p["code"]))
        conn.execute(
            """UPDATE projects SET seq=?, code=?, name=?, contract_amount=?, sign_date=?, source=?, party_a=?, party_b=?,
               invoice_tax_rate=?, manager=?, archive_no=?, archive_content=?, updated_at=? WHERE id=?""",
            (p["seq"], p["code"], p["name"], p["contract_amount"], p["sign_date"], p["source"], p["party_a"],
             p["party_b"], p["invoice_tax_rate"], p["manager"], p["archive_no"], p["archive_content"], now_str(), pid),
        )
        row = dict(conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone())
    return jsonify(ok=True, project=row)


@bp.delete("/api/projects/<int:pid>")
def api_project_delete(pid):
    files = []
    with db_session() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
        if not row:
            raise ValueError("项目不存在")
        code = row["code"]
        used = conn.execute("SELECT COUNT(*) FROM invoices_out WHERE project_code=?", (code,)).fetchone()[0]
        if used:
            raise ValueError(f"该项目编码已被 {used} 张销售发票引用，无法删除；可修改项目信息，发票中的历史编码会保留。")
        files = purge_owner_attachments(conn, "project", [pid])
        conn.execute("DELETE FROM projects WHERE id=?", (pid,))
    remove_files(files)
    return jsonify(ok=True)


@bp.post("/api/projects/import/preview")
def api_project_import_preview():
    f = request.files.get("file")
    if not f or not f.filename:
        raise ValueError("请选择项目编码表文件")
    parsed = parse_project_workbook(f.filename, f.read())
    return jsonify(ok=True, **parsed, filename=f.filename)


@bp.post("/api/projects/import/commit")
def api_project_import_commit():
    data = body()
    cid = int(data.get("company_id") or 0)
    rows = data.get("rows") or []
    mode = data.get("mode") or "upsert"
    if mode not in ("upsert", "skip"):
        raise ValueError("导入模式无效")
    if not rows:
        raise ValueError("没有可导入的项目")
    inserted = updated = skipped = 0
    with db_session() as conn:
        get_company_or_404(conn, cid)
        ts = now_str()
        for raw in rows:
            code = clean_text(raw.get("code"))
            name = clean_text(raw.get("name"))
            if not code or not name:
                skipped += 1
                continue
            existing = conn.execute("SELECT * FROM projects WHERE code=?", (code,)).fetchone()
            if existing and mode == "skip":
                skipped += 1
                continue
            sign_date = parse_date(raw.get("sign_date")) or ""
            ca_raw = raw.get("contract_amount")
            try:
                ca = None if ca_raw in (None, "", "/") else _money(ca_raw)
            except Exception:
                ca = None
            seq_raw = raw.get("seq")
            try:
                seq = int(float(seq_raw)) if seq_raw not in (None, "") else None
            except (TypeError, ValueError):
                seq = None
            vals = [name[:200], ca, sign_date, clean_text(raw.get("source")), clean_text(raw.get("party_a")),
                    clean_text(raw.get("party_b")), clean_text(raw.get("invoice_tax_rate")), clean_text(raw.get("manager")),
                    clean_text(raw.get("archive_no")), clean_text(raw.get("archive_content"))]
            if existing:
                old_code = existing["code"]
                conn.execute(
                    """UPDATE projects SET name=?, contract_amount=?, sign_date=?, source=?, party_a=?, party_b=?,
                       invoice_tax_rate=?, manager=?, archive_no=?, archive_content=?, updated_at=? WHERE id=?""",
                    vals + [ts, existing["id"]],
                )
                if code != old_code:
                    conn.execute("UPDATE invoices_out SET project_code=? WHERE project_code=?", (code, old_code))
                    conn.execute("UPDATE reimbursements SET project_code=? WHERE project_code=?", (code, old_code))
                conn.execute("UPDATE invoices_out SET project_name=? WHERE project_code=?", (name[:200], code))
                conn.execute("UPDATE reimbursements SET project_name=? WHERE project_code=?", (name[:200], code))
                updated += 1
            else:
                if seq is None:
                    seq = conn.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM projects").fetchone()[0]
                conn.execute(
                    """INSERT INTO projects(company_id, seq, code, name, contract_amount, sign_date, source, party_a, party_b,
                       invoice_tax_rate, manager, archive_no, archive_content, created_at, updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    [cid, seq, code[:60]] + vals + [ts, ts],
                )
                inserted += 1
        projects = sort_projects([dict(r) for r in conn.execute("SELECT * FROM projects").fetchall()])
    return jsonify(ok=True, inserted=inserted, updated=updated, skipped=skipped, projects=projects)


@bp.get("/api/export/projects")
def api_export_projects():
    # 项目编码库全公司共用：不按公司过滤，company_id 参数仅为兼容保留
    date_from, date_to = range_args()
    where, params = _project_filters(request.args)
    with db_session() as conn:
        sql = f"SELECT * FROM projects{where}"
        rows = sort_projects([dict(r) for r in conn.execute(sql, params).fetchall()])
    headers = ["序号", "项目编码", "项目名称", "合同金额", "签订日期", "项目来源", "甲方", "乙方", "开票税率", "项目负责人", "档案编号", "档案内容"]
    data_rows = [[r["seq"], r["code"], r["name"], r["contract_amount"], r["sign_date"], r["source"], r["party_a"],
                  r["party_b"], r["invoice_tax_rate"], r["manager"], r["archive_no"], r["archive_content"]] for r in rows]
    bio = xls.table_workbook("项目编码库", headers, data_rows,
                             widths=[7, 14, 34, 16, 13, 11, 26, 26, 11, 12, 11, 22],
                             money_cols=(3,), date_cols=(4,), sheet_name="项目编码库",
                             subtitle=f"统计区间：{period_label(date_from, date_to)}（按签订日期筛选）",
                             center_cols=(0, 1, 4, 8, 10), wrap_cols=(2, 6, 7, 11))
    return xlsx_response(bio, f"项目编码库_{period_suffix(date_from, date_to)}.xlsx")


# ===========================================================================
# 模块三：发票查询统计
# ===========================================================================

def _invoice_in_filters(args):
    where, params = [], []
    date_from, date_to = range_args()
    if date_from:
        where.append("date >= ?")
        params.append(date_from)
    if date_to:
        where.append("date <= ?")
        params.append(date_to)
    q = clean_text(args.get("q"))
    if q:
        like = f"%{q}%"
        where.append("(invoice_no LIKE ? OR seller LIKE ? OR buyer LIKE ? OR content LIKE ? OR invoice_type LIKE ?)")
        params.extend([like] * 5)
    return ((" AND " + " AND ".join(where)) if where else ""), params


def _out_with_receipts(conn, cid):
    invs = []
    for r in conn.execute("SELECT * FROM invoices_out WHERE company_id=? ORDER BY date DESC, id DESC", (cid,)).fetchall():
        invs.append(dict(r))
    agg = {}
    for r in conn.execute(
        "SELECT invoice_id, COUNT(*) AS cnt, COALESCE(SUM(amount),0) AS paid, MIN(receipt_date) AS first_date, MAX(receipt_date) AS last_date FROM receipts WHERE company_id=? GROUP BY invoice_id",
        (cid,),
    ).fetchall():
        agg[r["invoice_id"]] = dict(r)
    for inv in invs:
        a = agg.get(inv["id"], {"cnt": 0, "paid": 0.0, "first_date": "", "last_date": ""})
        inv["paid_amount"] = round(float(a["paid"] or 0), 2)
        inv["receipt_count"] = int(a["cnt"] or 0)
        inv["receipt_dates"] = [d for d in (a["first_date"], a["last_date"]) if d]
        inv["outstanding"] = round(inv["amount"] - inv["paid_amount"], 2)
        if inv["paid_amount"] >= inv["amount"] - 0.005:
            inv["status"] = "paid"
        elif inv["paid_amount"] > 0.005:
            inv["status"] = "partial"
        else:
            inv["status"] = "unpaid"
    return invs


@bp.post("/api/invoices/preview")
def api_invoice_preview():
    kind = request.form.get("kind") or "out"
    if kind not in ("in", "out"):
        raise ValueError("发票类别无效")
    cid = int(request.form.get("company_id") or 0)
    files = request.files.getlist("files")
    if not files:
        raise ValueError("请选择要识别的发票 PDF 文件")
    table = "invoices_in" if kind == "in" else "invoices_out"
    items = []
    with db_session() as conn:
        get_company_or_404(conn, cid)
        for f in files:
            if not f or not f.filename:
                continue
            fname = f.filename
            try:
                data = f.read()
                parsed = parse_invoice_pdf(fname, data)
                dup = conn.execute(f"SELECT id FROM {table} WHERE company_id=? AND invoice_no=?", (cid, parsed["invoice_no"])).fetchone()
                parsed["duplicate"] = bool(dup)
                parsed["ok"] = True
                items.append(parsed)
            except Exception as e:
                items.append({"ok": False, "filename": fname, "error": str(e)})
    return jsonify(ok=True, kind=kind, items=items)


@bp.post("/api/invoices/excel/preview")
def api_invoice_excel_preview():
    """识别发票 Excel：税务局“全量发票查询导出”或原有发票台账，逐张返回进项/销项判定结果。"""
    kind = request.form.get("kind") or "in"
    if kind not in ("in", "out"):
        kind = "in"
    cid = int(request.form.get("company_id") or 0)
    files = request.files.getlist("files")
    files = [f for f in files if f and f.filename]
    if not files:
        raise ValueError("请选择要识别的发票 Excel 文件")
    items = []
    metas = []
    dup_in = set()
    dup_out = set()
    with db_session() as conn:
        company = get_company_or_404(conn, cid)
        company_names = [company.get("name") or ""]
        for f in files:
            fname = f.filename
            try:
                data = f.read()
                parsed = parse_invoice_excel(fname, data, company_names=company_names, default_kind=kind)
                for it in parsed.get("items") or []:
                    it["filename"] = fname
                    items.append(it)
                metas.append({
                    "filename": fname, "ok": True, "format": parsed.get("format"),
                    "sheets": parsed.get("sheets") or [], "ignored_sheets": parsed.get("ignored_sheets") or [],
                    "skipped": parsed.get("skipped") or [], "count": len(parsed.get("items") or []),
                })
            except Exception as e:
                metas.append({"filename": fname, "ok": False, "error": str(e), "count": 0,
                              "format": "unknown", "sheets": [], "ignored_sheets": [], "skipped": []})
        for r in conn.execute("SELECT invoice_no FROM invoices_in WHERE company_id=?", (cid,)).fetchall():
            dup_in.add(r["invoice_no"])
        for r in conn.execute("SELECT invoice_no FROM invoices_out WHERE company_id=?", (cid,)).fetchall():
            dup_out.add(r["invoice_no"])
    seen = set()
    for it in items:
        k = it.get("kind") or "in"
        no = it.get("invoice_no") or ""
        existing = no in (dup_in if k == "in" else dup_out)
        if existing:
            it["duplicate"] = True
            it["duplicate_kind"] = "existing"
        elif (k, no) in seen:
            it["duplicate"] = True
            it["duplicate_kind"] = "batch"
        else:
            it["duplicate"] = False
            it["duplicate_kind"] = ""
        seen.add((k, no))
    return jsonify(ok=True, kind=kind, items=items, files=metas,
                   existing={"in": sorted(dup_in), "out": sorted(dup_out)})


@bp.post("/api/invoices/commit")
def api_invoice_commit():
    data = body()
    kind = data.get("kind") or "out"
    cid = int(data.get("company_id") or 0)
    items = data.get("items") or []
    if not items:
        raise ValueError("没有可入库的发票")
    inserted = skipped = 0
    receipts_added = 0
    errors = []
    with db_session() as conn:
        get_company_or_404(conn, cid)
        ts = now_str()
        for it in items:
            try:
                item_kind = it.get("kind") or kind
                if item_kind not in ("in", "out"):
                    item_kind = kind if kind in ("in", "out") else "out"
                invoice_no = clean_text(it.get("invoice_no"))
                if not invoice_no:
                    raise ValueError("缺少发票号码")
                inv_date = parse_date(it.get("date"))
                if not inv_date:
                    raise ValueError("开票日期无效")
                rate = _rate(it.get("tax_rate"))
                if item_kind == "in":
                    seller = clean_text(it.get("seller"))
                    if not seller:
                        raise ValueError("缺少销售方名称")
                    if conn.execute("SELECT 1 FROM invoices_in WHERE company_id=? AND invoice_no=?", (cid, invoice_no)).fetchone():
                        skipped += 1
                        continue
                    conn.execute(
                        """INSERT INTO invoices_in(company_id, date, seller, invoice_type, amount_total, amount_excl, tax_amount, tax_rate, invoice_no, buyer, content, filename, created_at, updated_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (cid, inv_date, seller[:200], clean_text(it.get("invoice_type") or it.get("full_type")) or "发票",
                         _money(it.get("amount_total")), _money(it.get("amount_excl")), _money(it.get("tax_amount")), rate,
                         invoice_no[:40], clean_text(it.get("buyer"))[:200], clean_text(it.get("content"))[:200],
                         clean_text(it.get("filename"))[:260], ts, ts),
                    )
                    inserted += 1
                else:
                    buyer = clean_text(it.get("buyer"))
                    if not buyer:
                        raise ValueError("缺少购买方名称")
                    if conn.execute("SELECT 1 FROM invoices_out WHERE company_id=? AND invoice_no=?", (cid, invoice_no)).fetchone():
                        skipped += 1
                        continue
                    code = clean_text(it.get("project_code"))[:60]
                    pname = clean_text(it.get("project_name"))[:200]
                    if code:
                        proj = project_lookup(conn, cid, code)
                        if proj:
                            pname = proj["name"]
                    elif pname:
                        prow = conn.execute(
                            "SELECT code, name FROM projects WHERE TRIM(name)=?", (pname,)
                        ).fetchone()
                        if prow:
                            code = prow["code"]
                            pname = prow["name"]
                    has_contract = 1 if str(it.get("has_contract") or "").lower() in ("1", "true", "yes", "有", "on") else 0
                    cur = conn.execute(
                        """INSERT INTO invoices_out(company_id, date, invoice_kind, invoice_no, buyer, seller, content, amount, amount_excl, tax_amount, tax_rate, project_code, project_name, has_contract, note, filename, created_at, updated_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (cid, inv_date, clean_text(it.get("invoice_kind")) or "普票", invoice_no[:40], buyer[:200],
                         clean_text(it.get("seller"))[:200], clean_text(it.get("content"))[:200],
                         _money(it.get("amount_total")), _money(it.get("amount_excl")), _money(it.get("tax_amount")), rate,
                         code, pname, has_contract, clean_text(it.get("note"))[:300],
                         clean_text(it.get("filename"))[:260], ts, ts),
                    )
                    inv_id = cur.lastrowid
                    for rc in (it.get("receipts") or []):
                        rd = parse_date(rc.get("date"))
                        ramt = _money(rc.get("amount"))
                        if rd and ramt > 0.004:
                            conn.execute(
                                "INSERT INTO receipts(company_id, invoice_id, flow_id, receipt_date, amount, source, note, created_at) VALUES (?,?,NULL,?,?,?,?,?)",
                                (cid, inv_id, rd, ramt, "manual", clean_text(rc.get("note"))[:200] or "原有销售台账导入", ts),
                            )
                            receipts_added += 1
                    inserted += 1
            except Exception as e:
                errors.append({"invoice_no": it.get("invoice_no"), "error": str(e)})
    return jsonify(ok=True, inserted=inserted, skipped=skipped, receipts_added=receipts_added, errors=errors)


@bp.post("/api/invoices/batch-delete")
def api_invoice_batch_delete():
    """批量删除已录入的进项/销售发票；销售发票同时删除其收款记录（流水恢复可关联）。"""
    data = body()
    cid = int(data.get("company_id") or 0)
    kind = data.get("kind") or ""
    if kind not in ("in", "out"):
        raise ValueError("发票类别无效")
    try:
        ids = sorted({int(x) for x in (data.get("ids") or [])})
    except (TypeError, ValueError):
        raise ValueError("发票编号无效")
    if not ids:
        raise ValueError("请先勾选要删除的发票")
    deleted = 0
    with db_session() as conn:
        get_company_or_404(conn, cid)
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            ph = ",".join("?" for _ in chunk)
            if kind == "out":
                conn.execute(f"DELETE FROM receipts WHERE company_id=? AND invoice_id IN ({ph})", [cid] + chunk)
                cur = conn.execute(f"DELETE FROM invoices_out WHERE company_id=? AND id IN ({ph})", [cid] + chunk)
            else:
                cur = conn.execute(f"DELETE FROM invoices_in WHERE company_id=? AND id IN ({ph})", [cid] + chunk)
            deleted += cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
    if deleted <= 0:
        raise ValueError("所选发票不存在或已被删除")
    return jsonify(ok=True, deleted=deleted)


@bp.get("/api/invoices")
def api_invoices():
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    kind = request.args.get("kind") or "out"
    date_from, date_to = range_args()
    q = clean_text(request.args.get("q"))
    status_filter = request.args.get("status") or ""
    project_filter = request.args.get("project") or ""
    with db_session() as conn:
        get_company_or_404(conn, cid)
        if kind == "in":
            where, params = _invoice_in_filters(request.args)
            rows = [dict(r) for r in conn.execute(
                f"SELECT * FROM invoices_in WHERE company_id=?{where} ORDER BY date DESC, id DESC", [cid] + params
            ).fetchall()]
            summary = {
                "count": len(rows),
                "amount_total": round(sum(r["amount_total"] for r in rows), 2),
                "amount_excl": round(sum(r["amount_excl"] for r in rows), 2),
                "tax_amount": round(sum(r["tax_amount"] for r in rows), 2),
            }
            return jsonify(ok=True, kind="in", invoices=rows, summary=summary)

        # 销售发票：先按日期、关键字 SQL 过滤，再计算收款状态
        where, params = [], [cid]
        if date_from:
            where.append("date >= ?")
            params.append(date_from)
        if date_to:
            where.append("date <= ?")
            params.append(date_to)
        if q:
            like = f"%{q}%"
            where.append("(invoice_no LIKE ? OR buyer LIKE ? OR seller LIKE ? OR content LIKE ? OR project_code LIKE ? OR project_name LIKE ?)")
            params.extend([like] * 6)
        all_rows = _out_with_receipts(conn, cid)
        rows = []
        for r in all_rows:
            if date_from and r["date"] < date_from:
                continue
            if date_to and r["date"] > date_to:
                continue
            if q and not any(q.lower() in str(r.get(k) or "").lower() for k in ("invoice_no", "buyer", "seller", "content", "project_code", "project_name")):
                continue
            if status_filter and r["status"] != status_filter:
                continue
            if project_filter:
                if project_filter == "__unassigned__":
                    if r["project_code"]:
                        continue
                elif r["project_code"] != project_filter:
                    continue
            rows.append(r)
        # 汇总基于日期、关键字、项目筛选后的结果（不受状态筛选影响）
        base_rows = [r for r in all_rows if (not date_from or r["date"] >= date_from) and (not date_to or r["date"] <= date_to)
                     and (not q or any(q.lower() in str(r.get(k) or "").lower() for k in ("invoice_no", "buyer", "seller", "content", "project_code", "project_name")))
                     and (not project_filter or (r["project_code"] == "" if project_filter == "__unassigned__" else r["project_code"] == project_filter))]
        summary = {
            "count": len(base_rows),
            "amount": round(sum(r["amount"] for r in base_rows), 2),
            "tax_amount": round(sum(r["tax_amount"] for r in base_rows), 2),
            "paid_amount": round(sum(r["paid_amount"] for r in base_rows), 2),
            "outstanding": round(sum(max(r["outstanding"], 0) for r in base_rows), 2),
            "paid_count": sum(1 for r in base_rows if r["status"] == "paid"),
            "partial_count": sum(1 for r in base_rows if r["status"] == "partial"),
            "unpaid_count": sum(1 for r in base_rows if r["status"] == "unpaid"),
            "unassigned_count": sum(1 for r in base_rows if not r["project_code"]),
            "unassigned_amount": round(sum(r["amount"] for r in base_rows if not r["project_code"]), 2),
        }
    return jsonify(ok=True, kind="out", invoices=rows, summary=summary)


def _invoice_in_payload(data, existing=None):
    def pick(key, default=None):
        return data.get(key) if key in data else (existing[key] if existing is not None else default)

    invoice_no = clean_text(pick("invoice_no", ""))
    if not invoice_no:
        raise ValueError("请填写发票号码")
    inv_date = parse_date(pick("date", ""))
    if not inv_date:
        raise ValueError("请选择开票日期")
    seller = clean_text(pick("seller", ""))
    if not seller:
        raise ValueError("请填写销售方单位名称")
    total = _money(pick("amount_total", 0))
    if total <= 0:
        raise ValueError("价税合计金额必须大于 0")
    amount_excl = _money(pick("amount_excl", 0))
    tax_amount = _money(pick("tax_amount", 0))
    rate = _rate(pick("tax_rate", None))
    return {
        "date": inv_date, "seller": seller[:200], "invoice_type": clean_text(pick("invoice_type", "发票")) or "发票",
        "amount_total": total, "amount_excl": amount_excl, "tax_amount": tax_amount, "tax_rate": rate,
        "invoice_no": invoice_no[:40], "buyer": clean_text(pick("buyer", ""))[:200], "content": clean_text(pick("content", ""))[:200],
    }


def _invoice_out_payload(conn, cid, data, existing=None):
    def pick(key, default=None):
        return data.get(key) if key in data else (existing[key] if existing is not None else default)

    invoice_no = clean_text(pick("invoice_no", ""))
    if not invoice_no:
        raise ValueError("请填写发票号码")
    inv_date = parse_date(pick("date", ""))
    if not inv_date:
        raise ValueError("请选择开票日期")
    buyer = clean_text(pick("buyer", ""))
    if not buyer:
        raise ValueError("请填写购买方单位名称")
    amount = _money(pick("amount", 0))
    if amount <= 0:
        raise ValueError("开票金额必须大于 0")
    code = clean_text(pick("project_code", ""))
    if code:
        proj = project_lookup(conn, cid, code)
        if proj:
            name = proj["name"]
        else:
            name = clean_text(pick("project_name", "")) if ("project_name" in data or existing is None) else existing["project_name"]
            if existing is not None and code == existing["project_code"]:
                name = clean_text(data.get("project_name")) if "project_name" in data else existing["project_name"]
    else:
        name = ""
    return {
        "date": inv_date, "invoice_kind": clean_text(pick("invoice_kind", "普票")) or "普票",
        "invoice_no": invoice_no[:40], "buyer": buyer[:200], "seller": clean_text(pick("seller", ""))[:200],
        "content": clean_text(pick("content", ""))[:200], "amount": amount,
        "amount_excl": _money(pick("amount_excl", 0)), "tax_amount": _money(pick("tax_amount", 0)),
        "tax_rate": _rate(pick("tax_rate", None)), "project_code": code[:60], "project_name": name[:200],
        "has_contract": 1 if str(pick("has_contract", 0)).lower() in ("1", "true", "yes", "有", "on") else 0,
        "note": clean_text(pick("note", ""))[:300],
    }


@bp.post("/api/invoices/in")
def api_invoice_in_create():
    data = body()
    cid = int(data.get("company_id") or 0)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        p = _invoice_in_payload(data)
        if conn.execute("SELECT 1 FROM invoices_in WHERE company_id=? AND invoice_no=?", (cid, p["invoice_no"])).fetchone():
            raise ValueError("该发票号码已存在")
        ts = now_str()
        cur = conn.execute(
            """INSERT INTO invoices_in(company_id, date, seller, invoice_type, amount_total, amount_excl, tax_amount, tax_rate, invoice_no, buyer, content, filename, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,'',?,?)""",
            (cid, p["date"], p["seller"], p["invoice_type"], p["amount_total"], p["amount_excl"], p["tax_amount"], p["tax_rate"],
             p["invoice_no"], p["buyer"], p["content"], ts, ts),
        )
        row = dict(conn.execute("SELECT * FROM invoices_in WHERE id=?", (cur.lastrowid,)).fetchone())
    return jsonify(ok=True, invoice=row)


@bp.put("/api/invoices/in/<int:iid>")
def api_invoice_in_update(iid):
    data = body()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM invoices_in WHERE id=?", (iid,)).fetchone()
        if not row:
            raise ValueError("进项发票不存在")
        existing = dict(row)
        cid = existing["company_id"]
        p = _invoice_in_payload(data, existing)
        if p["invoice_no"] != existing["invoice_no"] and conn.execute(
            "SELECT 1 FROM invoices_in WHERE company_id=? AND invoice_no=? AND id<>?", (cid, p["invoice_no"], iid)
        ).fetchone():
            raise ValueError("该发票号码已存在")
        conn.execute(
            """UPDATE invoices_in SET date=?, seller=?, invoice_type=?, amount_total=?, amount_excl=?, tax_amount=?, tax_rate=?, invoice_no=?, buyer=?, content=?, updated_at=? WHERE id=?""",
            (p["date"], p["seller"], p["invoice_type"], p["amount_total"], p["amount_excl"], p["tax_amount"], p["tax_rate"],
             p["invoice_no"], p["buyer"], p["content"], now_str(), iid),
        )
        row = dict(conn.execute("SELECT * FROM invoices_in WHERE id=?", (iid,)).fetchone())
    return jsonify(ok=True, invoice=row)


@bp.delete("/api/invoices/in/<int:iid>")
def api_invoice_in_delete(iid):
    with db_session() as conn:
        conn.execute("DELETE FROM invoices_in WHERE id=?", (iid,))
    return jsonify(ok=True)


@bp.post("/api/invoices/out")
def api_invoice_out_create():
    data = body()
    cid = int(data.get("company_id") or 0)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        p = _invoice_out_payload(conn, cid, data)
        if conn.execute("SELECT 1 FROM invoices_out WHERE company_id=? AND invoice_no=?", (cid, p["invoice_no"])).fetchone():
            raise ValueError("该发票号码已存在")
        ts = now_str()
        cur = conn.execute(
            """INSERT INTO invoices_out(company_id, date, invoice_kind, invoice_no, buyer, seller, content, amount, amount_excl, tax_amount, tax_rate, project_code, project_name, has_contract, note, filename, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'',?,?)""",
            (cid, p["date"], p["invoice_kind"], p["invoice_no"], p["buyer"], p["seller"], p["content"], p["amount"],
             p["amount_excl"], p["tax_amount"], p["tax_rate"], p["project_code"], p["project_name"], p["has_contract"], p["note"], ts, ts),
        )
        row = dict(conn.execute("SELECT * FROM invoices_out WHERE id=?", (cur.lastrowid,)).fetchone())
    return jsonify(ok=True, invoice=row)


@bp.put("/api/invoices/out/<int:iid>")
def api_invoice_out_update(iid):
    data = body()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM invoices_out WHERE id=?", (iid,)).fetchone()
        if not row:
            raise ValueError("销售发票不存在")
        existing = dict(row)
        cid = existing["company_id"]
        p = _invoice_out_payload(conn, cid, data, existing)
        if p["invoice_no"] != existing["invoice_no"] and conn.execute(
            "SELECT 1 FROM invoices_out WHERE company_id=? AND invoice_no=? AND id<>?", (cid, p["invoice_no"], iid)
        ).fetchone():
            raise ValueError("该发票号码已存在")
        conn.execute(
            """UPDATE invoices_out SET date=?, invoice_kind=?, invoice_no=?, buyer=?, seller=?, content=?, amount=?, amount_excl=?, tax_amount=?, tax_rate=?, project_code=?, project_name=?, has_contract=?, note=?, updated_at=? WHERE id=?""",
            (p["date"], p["invoice_kind"], p["invoice_no"], p["buyer"], p["seller"], p["content"], p["amount"], p["amount_excl"],
             p["tax_amount"], p["tax_rate"], p["project_code"], p["project_name"], p["has_contract"], p["note"], now_str(), iid),
        )
        inv = _invoice_out_detail(conn, iid)
    return jsonify(ok=True, **inv)


@bp.delete("/api/invoices/out/<int:iid>")
def api_invoice_out_delete(iid):
    with db_session() as conn:
        conn.execute("DELETE FROM invoices_out WHERE id=?", (iid,))
    return jsonify(ok=True)


def _invoice_out_detail(conn, iid):
    row = conn.execute("SELECT * FROM invoices_out WHERE id=?", (iid,)).fetchone()
    if not row:
        raise ValueError("销售发票不存在")
    inv = dict(row)
    cid = inv["company_id"]
    receipts = []
    for r in conn.execute(
        """SELECT r.*, t.counterparty AS flow_counterparty, t.detail AS flow_detail, t.income AS flow_income,
                  t.date AS flow_date, a.bank_name, a.account_name
           FROM receipts r
           LEFT JOIN transactions t ON t.id = r.flow_id
           LEFT JOIN bank_accounts a ON a.id = t.account_id
           WHERE r.invoice_id=? ORDER BY r.receipt_date ASC, r.id ASC""",
        (iid,),
    ).fetchall():
        d = dict(r)
        d["account_label"] = (f"{d.get('bank_name') or ''} · {d.get('account_name') or ''}".strip(" ·") if d.get("flow_id") else "")
        receipts.append(d)
    paid = round(sum(r["amount"] for r in receipts), 2)
    inv["paid_amount"] = paid
    inv["outstanding"] = round(inv["amount"] - paid, 2)
    inv["receipt_count"] = len(receipts)
    inv["status"] = "paid" if paid >= inv["amount"] - 0.005 else ("partial" if paid > 0.005 else "unpaid")
    inv["receipts"] = receipts

    # 同名交易方的收入流水（自动列出候选收款）
    linked = {r["flow_id"]: r["invoice_id"] for r in conn.execute("SELECT flow_id, invoice_id FROM receipts WHERE flow_id IS NOT NULL").fetchall()}
    target = normalize_name(inv["buyer"])
    candidates = []
    if target:
        for t in conn.execute(
            """SELECT t.*, a.bank_name, a.account_name, a.account_no FROM transactions t JOIN bank_accounts a ON a.id=t.account_id
               WHERE t.company_id=? AND t.income > 0 ORDER BY t.date ASC, t.id ASC""",
            (cid,),
        ).fetchall():
            if normalize_name(t["counterparty"]) != target:
                continue
            td = dict(t)
            td["account_label"] = f"{t['bank_name']} · {t['account_name']}".strip(" ·")
            li = linked.get(t["id"])
            td["linked_invoice_id"] = li
            td["linked_this"] = (li == iid)
            candidates.append(td)
    inv["candidates"] = candidates
    return {"invoice": inv, "receipts": receipts, "candidates": candidates}


@bp.get("/api/invoices/out/<int:iid>")
def api_invoice_out_detail(iid):
    with db_session() as conn:
        data = _invoice_out_detail(conn, iid)
    return jsonify(ok=True, **data)


@bp.post("/api/invoices/out/<int:iid>/receipts/sync")
def api_invoice_receipts_sync(iid):
    data = body()
    flow_ids = sorted({int(x) for x in (data.get("flow_ids") or [])})
    with db_session() as conn:
        row = conn.execute("SELECT * FROM invoices_out WHERE id=?", (iid,)).fetchone()
        if not row:
            raise ValueError("销售发票不存在")
        cid = row["company_id"]
        existing = {r["flow_id"]: r["id"] for r in conn.execute("SELECT id, flow_id FROM receipts WHERE invoice_id=? AND flow_id IS NOT NULL", (iid,)).fetchall()}
        target = set(flow_ids)
        # 取消勾选
        for fid, rid in existing.items():
            if fid not in target:
                conn.execute("DELETE FROM receipts WHERE id=?", (rid,))
        # 新增勾选
        for fid in flow_ids:
            if fid in existing:
                continue
            flow = conn.execute("SELECT * FROM transactions WHERE id=? AND company_id=?", (fid, cid)).fetchone()
            if not flow:
                raise ValueError(f"流水 #{fid} 不存在")
            if flow["income"] <= 0:
                raise ValueError(f"流水 #{fid} 不是收入流水，不能确认为收款")
            other = conn.execute("SELECT invoice_id FROM receipts WHERE flow_id=?", (fid,)).fetchone()
            if other and other["invoice_id"] != iid:
                raise ValueError(f"流水 {flow['date']}（{flow['counterparty']}，¥{flow['income']:.2f}）已关联到其他发票，不能重复关联。")
            conn.execute(
                "INSERT INTO receipts(company_id, invoice_id, flow_id, receipt_date, amount, source, note, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (cid, iid, fid, flow["date"], round(float(flow["income"]), 2), "flow", "流水自动关联", now_str()),
            )
        detail = _invoice_out_detail(conn, iid)
    return jsonify(ok=True, **detail)


@bp.post("/api/invoices/out/<int:iid>/receipts/manual")
def api_invoice_receipt_manual(iid):
    data = body()
    rd = parse_date(data.get("receipt_date"))
    if not rd:
        raise ValueError("请选择收款日期")
    amount = _money(data.get("amount"))
    if amount <= 0:
        raise ValueError("收款金额必须大于 0")
    with db_session() as conn:
        inv = conn.execute("SELECT * FROM invoices_out WHERE id=?", (iid,)).fetchone()
        if not inv:
            raise ValueError("销售发票不存在")
        conn.execute(
            "INSERT INTO receipts(company_id, invoice_id, flow_id, receipt_date, amount, source, note, created_at) VALUES (?,?,NULL,?,?,?,?,?)",
            (inv["company_id"], iid, rd, amount, "manual", clean_text(data.get("note"))[:200], now_str()),
        )
        detail = _invoice_out_detail(conn, iid)
    return jsonify(ok=True, **detail)


@bp.delete("/api/receipts/<int:rid>")
def api_receipt_delete(rid):
    with db_session() as conn:
        r = conn.execute("SELECT * FROM receipts WHERE id=?", (rid,)).fetchone()
        if not r:
            raise ValueError("收款记录不存在")
        iid = r["invoice_id"]
        conn.execute("DELETE FROM receipts WHERE id=?", (rid,))
        detail = _invoice_out_detail(conn, iid)
    return jsonify(ok=True, **detail)


def _receipts_for_export(conn, cid):
    rows = []
    for r in conn.execute(
        """SELECT r.*, i.invoice_no, i.buyer, i.project_code, i.project_name
           FROM receipts r JOIN invoices_out i ON i.id=r.invoice_id WHERE r.company_id=? ORDER BY r.receipt_date ASC, r.id ASC""",
        (cid,),
    ).fetchall():
        rows.append(dict(r))
    return rows


@bp.get("/api/export/invoices")
def api_export_invoices():
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    kind = request.args.get("kind") or "out"
    date_from, date_to = range_args()
    with db_session() as conn:
        get_company_or_404(conn, cid)
        if kind == "in":
            where, params = _invoice_in_filters(request.args)
            rows = [dict(r) for r in conn.execute(f"SELECT * FROM invoices_in WHERE company_id=?{where} ORDER BY date ASC, id ASC", [cid] + params).fetchall()]
            headers = ["日期", "销售方单位名称", "发票类型", "发票号码", "价税合计金额", "发票税率", "税额", "购买方单位名称", "开票内容"]
            data_rows = [[r["date"], r["seller"], r["invoice_type"], r["invoice_no"], r["amount_total"], r["tax_rate"],
                          r["tax_amount"], r["buyer"], r["content"]] for r in rows]
            bio = xls.table_workbook("进项成本发票明细", headers, data_rows,
                                     widths=[12, 30, 24, 22, 15, 10, 13, 30, 26],
                                     money_cols=(4, 6), date_cols=(0,), pct_cols=(5,), sheet_name="进项成本发票",
                                     subtitle=f"统计区间：{period_label(date_from, date_to)}（按开票日期）",
                                     center_cols=(0, 3, 5), wrap_cols=(1, 2, 7, 8))
            return xlsx_response(bio, f"进项成本发票_{period_suffix(date_from, date_to)}.xlsx")
        # 销售发票
        all_rows = _out_with_receipts(conn, cid)
        q = clean_text(request.args.get("q"))
        rows = []
        for r in all_rows:
            if date_from and r["date"] < date_from:
                continue
            if date_to and r["date"] > date_to:
                continue
            if q and not any(q.lower() in str(r.get(k) or "").lower() for k in ("invoice_no", "buyer", "seller", "content", "project_code", "project_name")):
                continue
            rows.append(r)
        rows.sort(key=lambda x: (x["date"], x["id"]))
        receipts = _receipts_for_export(conn, cid)
    headers = ["日期", "种类", "发票号码", "购买方单位名称", "销售方单位名称", "开票内容", "开票金额", "发票税率", "税额",
               "工程编号", "工程名称", "有无合同", "收款日期", "收款金额", "欠款金额", "备注"]
    data_rows = []
    for r in rows:
        dates = r.get("receipt_dates") or []
        recv_date = dates[0] if len(dates) == 1 else ("、".join(dates) if dates else "")
        data_rows.append([r["date"], r["invoice_kind"], r["invoice_no"], r["buyer"], r["seller"], r["content"],
                          r["amount"], r["tax_rate"], r["tax_amount"], r["project_code"], r["project_name"],
                          "有" if r["has_contract"] else "无", recv_date, r["paid_amount"], r["outstanding"], r["note"]])
    rec_rows = []
    date_filtered_ids = {r["id"] for r in rows}
    for rc in receipts:
        if rc["invoice_id"] not in date_filtered_ids:
            continue
        if date_from and rc["receipt_date"] < date_from:
            continue
        if date_to and rc["receipt_date"] > date_to:
            continue
        rec_rows.append([rc["invoice_no"], rc["buyer"], rc["project_code"], rc["project_name"], rc["receipt_date"],
                         rc["amount"], "流水确认" if rc["source"] == "flow" else "手工录入", rc["note"]])
    bio = xls.multi_table_workbook([
        {"sheet_name": "销售发票", "title": "销售发票明细", "headers": headers, "rows": data_rows,
         "widths": [12, 8, 22, 30, 30, 20, 15, 10, 12, 12, 30, 9, 18, 14, 14, 20],
         "money_cols": (6, 8, 13, 14), "date_cols": (0,), "pct_cols": (7,), "center_cols": (1, 2, 7, 11),
         "wrap_cols": (3, 4, 5, 10, 15), "subtitle": f"统计区间：{period_label(date_from, date_to)}（按开票日期）"},
        {"sheet_name": "收款明细", "title": "销售发票收款明细",
         "headers": ["发票号码", "购买方", "工程编号", "工程名称", "收款日期", "收款金额", "来源", "备注"], "rows": rec_rows,
         "widths": [22, 30, 12, 30, 13, 15, 11, 22], "money_cols": (5,), "date_cols": (4,), "center_cols": (0, 2, 6),
         "wrap_cols": (1, 3, 7), "subtitle": f"统计区间：{period_label(date_from, date_to)}（按收款日期）"},
    ])
    return xlsx_response(bio, f"销售发票_{period_suffix(date_from, date_to)}.xlsx")
