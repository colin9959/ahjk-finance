# -*- coding: utf-8 -*-
"""业务部：合作项目结算（独立于财务部发票查询统计）。

数据表：biz_settlements / biz_invoices / biz_receipts / biz_cost_invoices / biz_payments / biz_fees
公式口径（与《合作项目结算.xlsx》模板一致）：
  进项税差额 = 开票信息税额合计 - 预缴税款税额合计 - 成本发票税额合计（普票税额记为 -，不计入）
  成本票差额 = 开票信息含税金额合计 - 成本发票含税金额合计
  发票剩余金额：按成本发票销售单位累计，首次 = 该单位发票含税合计 - 本次支付，之后 = 上次剩余 - 本次支付
  库存金额：首笔 = 回款金额 - 本次支付，之后 = 上次库存金额 - 本次支付
"""
import io
import re

from flask import Blueprint, jsonify, request
from openpyxl import Workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from core import body, get_company_or_404, project_lookup, xlsx_response
from db import db_session, now_str
from parsers import (
    _inv_guess_kind,
    clean_text,
    normalize_name,
    parse_date,
    parse_invoice_excel,
    parse_invoice_pdf,
    to_float,
)

bp = Blueprint("business", __name__)


def _r2(v) -> float:
    return round(float(v or 0), 2)


def _rate(v):
    """税率归一化为小数（9 / 9% / 0.09 → 0.09）。"""
    if v is None or v == "":
        return None
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return None
        pct = "%" in s
        s = s.replace("%", "").strip()
        try:
            x = float(s)
        except ValueError:
            return None
        if pct or x > 1:
            x = x / 100.0
        return round(x, 6)
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if x > 1:
        x = x / 100.0
    return round(x, 6)


def _auto_tax(amount, rate) -> float:
    """税额 = 含税金额 / (1+税率) * 税率。"""
    amount = float(amount or 0)
    if rate is None or rate <= 0:
        return 0.0
    return _r2(amount / (1 + rate) * rate)


def _auto_prepay(amount, rate) -> float:
    """预缴税款 2% = 含税金额 / (1+税率) * 0.02。"""
    amount = float(amount or 0)
    if rate is None or rate <= 0:
        return 0.0
    return _r2(amount / (1 + rate) * 0.02)


def _settlement_or_404(conn, sid):
    row = conn.execute("SELECT * FROM biz_settlements WHERE id=?", (sid,)).fetchone()
    if not row:
        raise ValueError("结算项目不存在或已删除")
    return dict(row)


def _child_or_404(conn, table, rid):
    row = conn.execute(f"SELECT * FROM {table} WHERE id=?", (rid,)).fetchone()
    if not row:
        raise ValueError("记录不存在或已删除")
    return dict(row)


# ===========================================================================
# 计算：汇总、支付明细剩余金额
# ===========================================================================

def _compute_settlement(conn, st):
    sid = st["id"]
    invoices = [dict(r) for r in conn.execute(
        "SELECT * FROM biz_invoices WHERE settlement_id=? ORDER BY date ASC, id ASC", (sid,)).fetchall()]
    receipts = [dict(r) for r in conn.execute(
        "SELECT * FROM biz_receipts WHERE settlement_id=? ORDER BY date ASC, id ASC", (sid,)).fetchall()]
    costs = [dict(r) for r in conn.execute(
        "SELECT * FROM biz_cost_invoices WHERE settlement_id=? ORDER BY date ASC, id ASC", (sid,)).fetchall()]
    payments = [dict(r) for r in conn.execute(
        "SELECT * FROM biz_payments WHERE settlement_id=? ORDER BY date ASC, id ASC", (sid,)).fetchall()]
    fees = [dict(r) for r in conn.execute(
        "SELECT * FROM biz_fees WHERE settlement_id=? ORDER BY date ASC, id ASC", (sid,)).fetchall()]

    for i, row in enumerate(invoices, start=1):
        row["seq"] = i
        row["tax_amount"] = _r2(row["tax_amount"])
        row["amount"] = _r2(row["amount"])
        row["prepay_tax"] = _r2(row["prepay_tax"])
    for i, row in enumerate(receipts, start=1):
        row["seq"] = i
        row["amount"] = _r2(row["amount"])
    for i, row in enumerate(costs, start=1):
        row["seq"] = i
        row["amount_total"] = _r2(row["amount_total"])
        row["tax_amount"] = 0.0 if (row.get("kind") or "专") == "普" else _r2(row["tax_amount"])
    for i, row in enumerate(fees, start=1):
        row["seq"] = i
        row["total"] = _r2(_r2(row["management_fee"]) + _r2(row["tax_fee"]) + _r2(row["other_fee"]))

    invoice_total = _r2(sum(x["amount"] for x in invoices))
    invoice_tax_total = _r2(sum(x["tax_amount"] for x in invoices))
    prepay_total = _r2(sum(x["prepay_tax"] for x in invoices))
    cost_total = _r2(sum(x["amount_total"] for x in costs))
    cost_tax_total = _r2(sum(x["tax_amount"] for x in costs if (x.get("kind") or "专") != "普"))
    receipt_total = _r2(sum(x["amount"] for x in receipts))
    payment_total = _r2(sum(x["amount"] for x in payments))
    fee_total = _r2(sum(x["total"] for x in fees))

    input_tax_diff = _r2(invoice_tax_total - prepay_total - cost_tax_total)
    cost_diff = _r2(invoice_total - cost_total)

    # 各成本发票销售单位含税合计
    sup_total = {}
    sup_names = {}
    for c in costs:
        nm = clean_text(c.get("supplier"))
        if not nm:
            continue
        k = normalize_name(nm)
        sup_total[k] = sup_total.get(k, 0.0) + float(c.get("amount_total") or 0)
        sup_names.setdefault(k, nm)
    sup_list = [{"name": sup_names[k], "amount_total": _r2(v)} for k, v in sup_total.items()]

    # 支付明细：按时间顺序累计
    prev_inv = {}
    stock_prev = None
    for idx, p in enumerate(payments, start=1):
        p["seq"] = idx
        p["amount"] = _r2(p["amount"])
        linked = clean_text(p.get("linked_supplier"))
        payee = clean_text(p.get("payee"))
        eff = linked or payee
        ek = normalize_name(eff)
        if ek not in prev_inv:
            prev_inv[ek] = _r2(sup_total.get(ek, 0.0))
        p["invoice_remaining"] = _r2(prev_inv[ek] - p["amount"])
        prev_inv[ek] = p["invoice_remaining"]
        if stock_prev is None:
            stock_prev = receipt_total
        p["stock_remaining"] = _r2(stock_prev - p["amount"])
        stock_prev = p["stock_remaining"]
        p["effective_supplier"] = eff
        p["has_link"] = bool(linked)
        p["supplier_matched"] = bool(ek) and ek in sup_total
    for p in payments:
        p["remark"] = clean_text(p.get("remark"))

    summary = {
        "invoice_total": invoice_total,
        "invoice_tax_total": invoice_tax_total,
        "prepay_total": prepay_total,
        "cost_total": cost_total,
        "cost_tax_total": cost_tax_total,
        "input_tax_diff": input_tax_diff,   # 进项税差额
        "cost_diff": cost_diff,             # 成本票差额
        "receipt_total": receipt_total,
        "payment_total": payment_total,
        "fee_total": fee_total,
        "stock_remaining": receipt_total if stock_prev is None else stock_prev,
        "invoice_remaining_total": _r2(sum(prev_inv.values())),
        "counts": {
            "invoices": len(invoices), "receipts": len(receipts), "cost_invoices": len(costs),
            "payments": len(payments), "fees": len(fees),
        },
        "suppliers": sup_list,
    }
    st_out = dict(st)
    st_out["summary"] = summary
    return {
        "settlement": st_out,
        "invoices": invoices,
        "receipts": receipts,
        "cost_invoices": costs,
        "payments": payments,
        "fees": fees,
        "summary": summary,
    }


def _detail(conn, sid):
    st = _settlement_or_404(conn, sid)
    # 项目名称/编码以项目编码库为准（已删除项目则保留快照）
    proj = project_lookup(conn, st["company_id"], st["project_code"])
    if proj:
        st["project_name"] = proj["name"]
    return _compute_settlement(conn, st)


# ===========================================================================
# 结算项目 CRUD / 查询
# ===========================================================================

@bp.get("/api/biz/settlements")
def api_biz_list():
    cid = int(request.args.get("company_id") or 0)
    code_q = clean_text(request.args.get("project_code"))
    with db_session() as conn:
        get_company_or_404(conn, cid)
        where, params = ["company_id=?"], [cid]
        if code_q:
            where.append("project_code LIKE ?")
            params.append(f"%{code_q}%")
        rows = conn.execute(
            f"SELECT * FROM biz_settlements WHERE {' AND '.join(where)} ORDER BY project_code, id", params
        ).fetchall()
        items = []
        for r in rows:
            d = _detail(conn, r["id"])
            st = d["settlement"]
            items.append({
                "id": st["id"],
                "project_code": st["project_code"],
                "project_name": st["project_name"],
                "remark": st["remark"],
                "updated_at": st["updated_at"],
                "summary": d["summary"],
            })
    return jsonify(ok=True, items=items, project_code=code_q)


@bp.post("/api/biz/settlements")
def api_biz_create():
    data = body()
    cid = int(data.get("company_id") or 0)
    code = clean_text(data.get("project_code"))
    if not code:
        raise ValueError("请选择项目编码")
    with db_session() as conn:
        get_company_or_404(conn, cid)
        proj = project_lookup(conn, cid, code)
        if not proj:
            raise ValueError(f"项目编码“{code}”不在公司项目编码库中，请先在“项目编码库”维护")
        if conn.execute("SELECT 1 FROM biz_settlements WHERE company_id=? AND project_code=?", (cid, code)).fetchone():
            raise ValueError(f"项目“{code}”的结算台账已存在，可直接打开填写")
        ts = now_str()
        cur = conn.execute(
            "INSERT INTO biz_settlements(company_id, project_code, project_name, remark, created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (cid, code, proj["name"], clean_text(data.get("remark"))[:300], ts, ts),
        )
        sid = cur.lastrowid
    return jsonify(ok=True, id=sid)


@bp.get("/api/biz/settlements/<int:sid>")
def api_biz_detail(sid):
    with db_session() as conn:
        data = _detail(conn, sid)
    return jsonify(ok=True, **data)


@bp.put("/api/biz/settlements/<int:sid>")
def api_biz_update(sid):
    data = body()
    with db_session() as conn:
        st = _settlement_or_404(conn, sid)
        remark = clean_text(data.get("remark"))[:300] if "remark" in data else st["remark"]
        conn.execute("UPDATE biz_settlements SET remark=?, updated_at=? WHERE id=?", (remark, now_str(), sid))
    return jsonify(ok=True)


@bp.delete("/api/biz/settlements/<int:sid>")
def api_biz_delete(sid):
    with db_session() as conn:
        _settlement_or_404(conn, sid)
        for table in ("biz_invoices", "biz_receipts", "biz_cost_invoices", "biz_payments", "biz_fees"):
            conn.execute(f"DELETE FROM {table} WHERE settlement_id=?", (sid,))
        conn.execute("DELETE FROM biz_settlements WHERE id=?", (sid,))
    return jsonify(ok=True)


# ===========================================================================
# 开票信息
# ===========================================================================

def _invoice_payload(data, existing=None):
    ex = existing or {}
    date_s = parse_date(data.get("date") if "date" in data else ex.get("date"))
    if not date_s:
        raise ValueError("开票时间无效，请按 2025-01-20 格式填写")
    amount = _r2(to_float(data.get("amount") if "amount" in data else ex.get("amount")))
    rate = _rate(data.get("tax_rate")) if "tax_rate" in data else ex.get("tax_rate")
    if "tax_amount" in data and str(data.get("tax_amount", "")).strip() != "":
        tax = _r2(to_float(data.get("tax_amount")))
    else:
        tax = _auto_tax(amount, rate)
    if "prepay_tax" in data and str(data.get("prepay_tax", "")).strip() != "":
        prepay = _r2(to_float(data.get("prepay_tax")))
    else:
        prepay = _auto_prepay(amount, rate)
    return {
        "date": date_s, "amount": amount, "tax_rate": rate, "tax_amount": tax, "prepay_tax": prepay,
        "invoice_no": clean_text(data.get("invoice_no") if "invoice_no" in data else ex.get("invoice_no"))[:40],
        "buyer": clean_text(data.get("buyer") if "buyer" in data else ex.get("buyer"))[:200],
        "content": clean_text(data.get("content") if "content" in data else ex.get("content"))[:200],
        "remark": clean_text(data.get("remark") if "remark" in data else ex.get("remark"))[:200],
    }


@bp.post("/api/biz/settlements/<int:sid>/invoices")
def api_biz_invoice_create(sid):
    data = body()
    with db_session() as conn:
        st = _settlement_or_404(conn, sid)
        p = _invoice_payload(data)
        ts = now_str()
        cur = conn.execute(
            """INSERT INTO biz_invoices(settlement_id, company_id, date, amount, tax_amount, tax_rate, prepay_tax,
               invoice_no, buyer, content, remark, source, filename, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (sid, st["company_id"], p["date"], p["amount"], p["tax_amount"], p["tax_rate"], p["prepay_tax"],
             p["invoice_no"], p["buyer"], p["content"], p["remark"], "manual", "", ts, ts),
        )
        rid = cur.lastrowid
    return jsonify(ok=True, id=rid)


@bp.put("/api/biz/invoices/<int:rid>")
def api_biz_invoice_update(rid):
    data = body()
    with db_session() as conn:
        row = _child_or_404(conn, "biz_invoices", rid)
        p = _invoice_payload(data, row)
        conn.execute(
            """UPDATE biz_invoices SET date=?, amount=?, tax_amount=?, tax_rate=?, prepay_tax=?, invoice_no=?,
               buyer=?, content=?, remark=?, updated_at=? WHERE id=?""",
            (p["date"], p["amount"], p["tax_amount"], p["tax_rate"], p["prepay_tax"], p["invoice_no"],
             p["buyer"], p["content"], p["remark"], now_str(), rid),
        )
    return jsonify(ok=True)


@bp.delete("/api/biz/invoices/<int:rid>")
def api_biz_invoice_delete(rid):
    with db_session() as conn:
        _child_or_404(conn, "biz_invoices", rid)
        conn.execute("DELETE FROM biz_invoices WHERE id=?", (rid,))
    return jsonify(ok=True)


# ===========================================================================
# 回款信息
# ===========================================================================

def _receipt_payload(data, existing=None):
    ex = existing or {}
    date_s = parse_date(data.get("date") if "date" in data else ex.get("date"))
    if not date_s:
        raise ValueError("回款时间无效，请按 2025-01-20 格式填写")
    amount = _r2(to_float(data.get("amount") if "amount" in data else ex.get("amount")))
    if amount <= 0:
        raise ValueError("请填写到账金额")
    remark = clean_text(data.get("remark") if "remark" in data else ex.get("remark"))[:200]
    return {"date": date_s, "amount": amount, "remark": remark}


@bp.post("/api/biz/settlements/<int:sid>/receipts")
def api_biz_receipt_create(sid):
    data = body()
    with db_session() as conn:
        st = _settlement_or_404(conn, sid)
        p = _receipt_payload(data)
        ts = now_str()
        cur = conn.execute(
            "INSERT INTO biz_receipts(settlement_id, company_id, date, amount, remark, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
            (sid, st["company_id"], p["date"], p["amount"], p["remark"], ts, ts),
        )
        rid = cur.lastrowid
    return jsonify(ok=True, id=rid)


@bp.put("/api/biz/receipts/<int:rid>")
def api_biz_receipt_update(rid):
    data = body()
    with db_session() as conn:
        row = _child_or_404(conn, "biz_receipts", rid)
        p = _receipt_payload(data, row)
        conn.execute("UPDATE biz_receipts SET date=?, amount=?, remark=?, updated_at=? WHERE id=?",
                     (p["date"], p["amount"], p["remark"], now_str(), rid))
    return jsonify(ok=True)


@bp.delete("/api/biz/receipts/<int:rid>")
def api_biz_receipt_delete(rid):
    with db_session() as conn:
        _child_or_404(conn, "biz_receipts", rid)
        conn.execute("DELETE FROM biz_receipts WHERE id=?", (rid,))
    return jsonify(ok=True)


# ===========================================================================
# 成本发票明细
# ===========================================================================

def _cost_payload(data, existing=None):
    ex = existing or {}
    date_s = parse_date(data.get("date") if "date" in data else ex.get("date"))
    if not date_s:
        raise ValueError("开票时间无效，请按 2025-01-20 格式填写")
    supplier = clean_text(data.get("supplier") if "supplier" in data else ex.get("supplier"))[:200]
    if not supplier:
        raise ValueError("请填写销售单位名称")
    kind_raw = clean_text(data.get("kind") if "kind" in data else ex.get("kind")) or "专"
    kind = "普" if kind_raw.startswith("普") else "专"
    rate = _rate(data.get("tax_rate")) if "tax_rate" in data else ex.get("tax_rate")
    amount = _r2(to_float(data.get("amount_total") if "amount_total" in data else ex.get("amount_total")))
    if kind == "普":
        # 普通发票税额记为 “-”，不计算到成本发票税额合计中
        tax = 0.0
    elif "tax_amount" in data and str(data.get("tax_amount", "")).strip() != "":
        tax = _r2(to_float(data.get("tax_amount")))
    else:
        tax = _auto_tax(amount, rate)
    return {
        "date": date_s, "supplier": supplier, "kind": kind, "tax_rate": rate,
        "tax_amount": tax, "amount_total": amount,
        "invoice_no": clean_text(data.get("invoice_no") if "invoice_no" in data else ex.get("invoice_no"))[:40],
        "buyer": clean_text(data.get("buyer") if "buyer" in data else ex.get("buyer"))[:200],
        "content": clean_text(data.get("content") if "content" in data else ex.get("content"))[:200],
        "remark": clean_text(data.get("remark") if "remark" in data else ex.get("remark"))[:200],
    }


@bp.post("/api/biz/settlements/<int:sid>/cost-invoices")
def api_biz_cost_create(sid):
    data = body()
    with db_session() as conn:
        st = _settlement_or_404(conn, sid)
        p = _cost_payload(data)
        ts = now_str()
        cur = conn.execute(
            """INSERT INTO biz_cost_invoices(settlement_id, company_id, date, supplier, kind, tax_rate, tax_amount,
               amount_total, invoice_no, buyer, content, remark, source, filename, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (sid, st["company_id"], p["date"], p["supplier"], p["kind"], p["tax_rate"], p["tax_amount"],
             p["amount_total"], p["invoice_no"], p["buyer"], p["content"], p["remark"], "manual", "", ts, ts),
        )
        rid = cur.lastrowid
    return jsonify(ok=True, id=rid)


@bp.put("/api/biz/cost-invoices/<int:rid>")
def api_biz_cost_update(rid):
    data = body()
    with db_session() as conn:
        row = _child_or_404(conn, "biz_cost_invoices", rid)
        p = _cost_payload(data, row)
        conn.execute(
            """UPDATE biz_cost_invoices SET date=?, supplier=?, kind=?, tax_rate=?, tax_amount=?, amount_total=?,
               invoice_no=?, buyer=?, content=?, remark=?, updated_at=? WHERE id=?""",
            (p["date"], p["supplier"], p["kind"], p["tax_rate"], p["tax_amount"], p["amount_total"],
             p["invoice_no"], p["buyer"], p["content"], p["remark"], now_str(), rid),
        )
    return jsonify(ok=True)


@bp.delete("/api/biz/cost-invoices/<int:rid>")
def api_biz_cost_delete(rid):
    with db_session() as conn:
        _child_or_404(conn, "biz_cost_invoices", rid)
        conn.execute("DELETE FROM biz_cost_invoices WHERE id=?", (rid,))
    return jsonify(ok=True)


# ===========================================================================
# 发票识别（开票信息 / 成本发票明细）：独立于财务部发票查询统计
# ===========================================================================

def _is_special(it) -> bool:
    if it.get("is_special"):
        return True
    txt = f"{it.get('invoice_type') or ''} {it.get('full_type') or ''} {it.get('invoice_kind') or ''}"
    return ("专用" in txt) or ("专票" in txt) or (clean_text(it.get("invoice_kind")) == "专")


def _recognize_files(files, company_names, want_kind):
    """识别 PDF / Excel 发票，只保留指定方向（out=开票信息 / in=成本发票）。"""
    out_items = []
    metas = []
    for f in files:
        fname = f.filename
        meta = {"filename": fname, "ok": True, "count": 0, "message": "", "skipped": []}
        try:
            data = f.read()
            raw_items = []
            if data[:4] == b"%PDF" or fname.lower().endswith(".pdf"):
                p = parse_invoice_pdf(fname, data)
                if want_kind == "out":
                    k, _auto = _inv_guess_kind(p.get("seller"), p.get("buyer"), company_names, want_kind)
                    p["kind"] = k
                    p["auto_kind"] = _auto
                else:
                    # 合作项目结算的成本发票按项目口径录入：本公司（或其分支机构）也可能是销售方
                    # （如《合作项目结算》模板中“安徽交科智能科技有限公司”作为成本票销售单位），
                    # 因此成本票识别不做购销方向过滤，识别到的发票一律按成本发票处理。
                    p["kind"] = "in"
                    p["auto_kind"] = False
                raw_items = [p]
            else:
                parsed = parse_invoice_excel(fname, data, company_names=company_names, default_kind=want_kind)
                raw_items = parsed.get("items") or []
                meta["skipped"] = parsed.get("skipped") or []
                meta["sheets"] = parsed.get("sheets") or []
            kept = 0
            for it in raw_items:
                # 仅“开票信息（out）”按销售方是否本公司过滤；成本发票（in）不过滤方向
                if want_kind == "out" and (it.get("kind") or want_kind) != want_kind:
                    continue
                kept += 1
                fname_it = it.get("filename") or fname
                date_s = parse_date(it.get("date"))
                rate = it.get("tax_rate")
                if rate is not None:
                    try:
                        rate = round(float(rate), 6)
                    except (TypeError, ValueError):
                        rate = None
                amount = _r2(it.get("amount_total"))
                if want_kind == "out":
                    out_items.append({
                        "ok": True, "kind": "out", "filename": fname_it,
                        "date": date_s or clean_text(it.get("date")),
                        "invoice_no": clean_text(it.get("invoice_no")),
                        "buyer": clean_text(it.get("buyer"))[:200],
                        "seller": clean_text(it.get("seller"))[:200],
                        "content": clean_text(it.get("content"))[:200],
                        "amount": amount, "tax_rate": rate,
                        "tax_amount": _r2(it.get("tax_amount")),
                        "prepay_tax": _auto_prepay(amount, rate),
                        "remark": "",
                        "warnings": list(it.get("warnings") or []),
                    })
                else:
                    special = _is_special(it)
                    raw_tax = _r2(it.get("tax_amount"))
                    out_items.append({
                        "ok": True, "kind": "in", "filename": fname_it,
                        "date": date_s or clean_text(it.get("date")),
                        "invoice_no": clean_text(it.get("invoice_no")),
                        "seller": clean_text(it.get("seller"))[:200],
                        "buyer": clean_text(it.get("buyer"))[:200],
                        "content": clean_text(it.get("content"))[:200],
                        "supplier": clean_text(it.get("seller"))[:200],
                        "cik": "专" if special else "普",
                        "tax_rate": rate,
                        "tax_amount": raw_tax if special else 0.0,
                        "amount_total": amount,
                        "remark": "",
                        "warnings": list(it.get("warnings") or []),
                    })
            meta["count"] = kept
            if not kept:
                meta["message"] = "未识别到" + ("销项（开票）" if want_kind == "out" else "进项（成本）") + "发票"
        except Exception as e:
            meta["ok"] = False
            meta["message"] = str(e)
            meta["error"] = str(e)
        metas.append(meta)
    return out_items, metas


def _mark_duplicates(conn, table, settlement_id, items, no_key="invoice_no"):
    existing = set()
    for r in conn.execute(f"SELECT invoice_no FROM {table} WHERE settlement_id=?", (settlement_id,)).fetchall():
        if r["invoice_no"]:
            existing.add(r["invoice_no"])
    seen = set()
    for it in items:
        no = clean_text(it.get(no_key))
        if no and no in existing:
            it["duplicate"] = True
            it["duplicate_kind"] = "existing"
        elif no and no in seen:
            it["duplicate"] = True
            it["duplicate_kind"] = "batch"
        else:
            it["duplicate"] = False
            it["duplicate_kind"] = ""
        if no:
            seen.add(no)


@bp.post("/api/biz/settlements/<int:sid>/invoices/preview")
def api_biz_invoice_preview(sid):
    files = [f for f in request.files.getlist("files") if f and f.filename]
    if not files:
        raise ValueError("请选择要识别的发票 PDF / Excel 文件")
    with db_session() as conn:
        st = _settlement_or_404(conn, sid)
        company = get_company_or_404(conn, st["company_id"])
        items, metas = _recognize_files(files, [company.get("name") or ""], "out")
        _mark_duplicates(conn, "biz_invoices", sid, items)
    return jsonify(ok=True, items=items, files=metas)


@bp.post("/api/biz/settlements/<int:sid>/invoices/commit")
def api_biz_invoice_commit(sid):
    data = body()
    items = data.get("items") or []
    if not items:
        raise ValueError("请先勾选要入库的开票信息")
    inserted = skipped = 0
    errors = []
    with db_session() as conn:
        st = _settlement_or_404(conn, sid)
        ts = now_str()
        for it in items:
            try:
                no = clean_text(it.get("invoice_no"))[:40]
                if no and conn.execute("SELECT 1 FROM biz_invoices WHERE settlement_id=? AND invoice_no=?", (sid, no)).fetchone():
                    skipped += 1
                    continue
                p = _invoice_payload({
                    "date": it.get("date"), "amount": it.get("amount"),
                    "tax_rate": it.get("tax_rate"), "tax_amount": it.get("tax_amount"),
                    "prepay_tax": it.get("prepay_tax"), "invoice_no": no,
                    "buyer": it.get("buyer"), "content": it.get("content"),
                    "remark": it.get("remark"),
                })
                conn.execute(
                    """INSERT INTO biz_invoices(settlement_id, company_id, date, amount, tax_amount, tax_rate, prepay_tax,
                       invoice_no, buyer, content, remark, source, filename, created_at, updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (sid, st["company_id"], p["date"], p["amount"], p["tax_amount"], p["tax_rate"], p["prepay_tax"],
                     p["invoice_no"], p["buyer"], p["content"], p["remark"], "invoice",
                     clean_text(it.get("filename"))[:260], ts, ts),
                )
                inserted += 1
            except Exception as e:
                errors.append({"invoice_no": it.get("invoice_no"), "error": str(e)})
    return jsonify(ok=True, inserted=inserted, skipped=skipped, errors=errors)


@bp.post("/api/biz/settlements/<int:sid>/cost-invoices/preview")
def api_biz_cost_preview(sid):
    files = [f for f in request.files.getlist("files") if f and f.filename]
    if not files:
        raise ValueError("请选择要识别的发票 PDF / Excel 文件")
    with db_session() as conn:
        st = _settlement_or_404(conn, sid)
        company = get_company_or_404(conn, st["company_id"])
        items, metas = _recognize_files(files, [company.get("name") or ""], "in")
        _mark_duplicates(conn, "biz_cost_invoices", sid, items)
    return jsonify(ok=True, items=items, files=metas)


@bp.post("/api/biz/settlements/<int:sid>/cost-invoices/commit")
def api_biz_cost_commit(sid):
    data = body()
    items = data.get("items") or []
    if not items:
        raise ValueError("请先勾选要入库的成本发票")
    inserted = skipped = 0
    errors = []
    with db_session() as conn:
        st = _settlement_or_404(conn, sid)
        ts = now_str()
        for it in items:
            try:
                no = clean_text(it.get("invoice_no"))[:40]
                if no and conn.execute("SELECT 1 FROM biz_cost_invoices WHERE settlement_id=? AND invoice_no=?", (sid, no)).fetchone():
                    skipped += 1
                    continue
                p = _cost_payload({
                    "date": it.get("date"), "supplier": it.get("supplier") or it.get("seller"),
                    "kind": it.get("cik") or it.get("kind"), "tax_rate": it.get("tax_rate"),
                    "tax_amount": it.get("tax_amount"), "amount_total": it.get("amount_total") or it.get("amount"),
                    "invoice_no": no, "buyer": it.get("buyer"), "content": it.get("content"),
                    "remark": it.get("remark"),
                })
                conn.execute(
                    """INSERT INTO biz_cost_invoices(settlement_id, company_id, date, supplier, kind, tax_rate, tax_amount,
                       amount_total, invoice_no, buyer, content, remark, source, filename, created_at, updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (sid, st["company_id"], p["date"], p["supplier"], p["kind"], p["tax_rate"], p["tax_amount"],
                     p["amount_total"], p["invoice_no"], p["buyer"], p["content"], p["remark"], "invoice",
                     clean_text(it.get("filename"))[:260], ts, ts),
                )
                inserted += 1
            except Exception as e:
                errors.append({"invoice_no": it.get("invoice_no"), "error": str(e)})
    return jsonify(ok=True, inserted=inserted, skipped=skipped, errors=errors)


# ===========================================================================
# 支付明细
# ===========================================================================

def _payment_payload(data, existing=None):
    ex = existing or {}
    date_s = parse_date(data.get("date") if "date" in data else ex.get("date"))
    if not date_s:
        raise ValueError("支付时间无效，请按 2025-01-20 格式填写")
    payee = clean_text(data.get("payee") if "payee" in data else ex.get("payee"))[:200]
    if not payee:
        raise ValueError("请填写收款公司名称")
    linked = clean_text(data.get("linked_supplier") if "linked_supplier" in data else ex.get("linked_supplier"))[:200]
    if linked and normalize_name(linked) == normalize_name(payee):
        # 收款单位与销售单位一致时无需关联
        linked = ""
    amount = _r2(to_float(data.get("amount") if "amount" in data else ex.get("amount")))
    if amount <= 0:
        raise ValueError("请填写支付金额")
    remark = clean_text(data.get("remark") if "remark" in data else ex.get("remark"))[:200]
    return {"date": date_s, "payee": payee, "linked_supplier": linked, "amount": amount, "remark": remark}


@bp.post("/api/biz/settlements/<int:sid>/payments")
def api_biz_payment_create(sid):
    data = body()
    with db_session() as conn:
        st = _settlement_or_404(conn, sid)
        p = _payment_payload(data)
        ts = now_str()
        cur = conn.execute(
            """INSERT INTO biz_payments(settlement_id, company_id, date, payee, linked_supplier, amount, remark, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (sid, st["company_id"], p["date"], p["payee"], p["linked_supplier"], p["amount"], p["remark"], ts, ts),
        )
        rid = cur.lastrowid
    return jsonify(ok=True, id=rid)


@bp.put("/api/biz/payments/<int:rid>")
def api_biz_payment_update(rid):
    data = body()
    with db_session() as conn:
        row = _child_or_404(conn, "biz_payments", rid)
        p = _payment_payload(data, row)
        conn.execute(
            "UPDATE biz_payments SET date=?, payee=?, linked_supplier=?, amount=?, remark=?, updated_at=? WHERE id=?",
            (p["date"], p["payee"], p["linked_supplier"], p["amount"], p["remark"], now_str(), rid),
        )
    return jsonify(ok=True)


@bp.delete("/api/biz/payments/<int:rid>")
def api_biz_payment_delete(rid):
    with db_session() as conn:
        _child_or_404(conn, "biz_payments", rid)
        conn.execute("DELETE FROM biz_payments WHERE id=?", (rid,))
    return jsonify(ok=True)


# ===========================================================================
# 从流水搜索添加（回款信息 / 支付明细 / 收费情况明细，v2.1.2 / v2.1.5；保留原有手动录入）
# ===========================================================================

_FLOW_KIND_CFG = {
    "receipt": {"table": "biz_receipts", "col": "income", "label": "收入"},
    "payment": {"table": "biz_payments", "col": "expense", "label": "支出"},
    "fee": {"table": "biz_fees", "col": "income", "label": "收入"},
}


def _flow_link_maps(conn):
    """流水 id → 结算项目标签（回款 / 支付 / 收费三表分别统计，用于标记已添加过的流水）。"""
    labels = {}
    for r in conn.execute("SELECT id, project_code, project_name FROM biz_settlements").fetchall():
        nm = clean_text(r["project_name"])
        labels[int(r["id"])] = (clean_text(r["project_code"]) or "结算项目") + (f" · {nm}" if nm else "")
    maps = {}
    for table in ("biz_receipts", "biz_payments", "biz_fees"):
        m = {}
        for r in conn.execute(
            f"SELECT flow_id, settlement_id FROM {table} WHERE flow_id IS NOT NULL AND flow_id<>0"
        ).fetchall():
            fid = int(r["flow_id"] or 0)
            if fid:
                m[fid] = int(r["settlement_id"])
        maps[table] = m
    return maps, labels


@bp.get("/api/biz/settlements/<int:sid>/flows/search")
def api_biz_flows_search(sid):
    """搜索流水（回款→收入流水 / 支付→支出流水），用于添加到合作项目结算。"""
    kind = clean_text(request.args.get("kind") or "receipt").lower()
    cfg = _FLOW_KIND_CFG.get(kind)
    if not cfg:
        raise ValueError("流水类型参数无效")
    date_from = parse_date(request.args.get("date_from")) or ""
    date_to = parse_date(request.args.get("date_to")) or ""
    q = clean_text(request.args.get("q"))
    scope = clean_text(request.args.get("scope") or "own")
    min_amt = round(to_float(request.args.get("min_amount")), 2)
    max_amt = round(to_float(request.args.get("max_amount")), 2)
    col = cfg["col"]
    table = cfg["table"]
    with db_session() as conn:
        st = _settlement_or_404(conn, sid)
        cid = int(st["company_id"])
        sql = (
            "SELECT t.*, a.bank_name, a.account_name, c.name AS company_name FROM transactions t "
            "JOIN bank_accounts a ON a.id=t.account_id JOIN companies c ON c.id=t.company_id "
            f"WHERE t.{col} > 0"
        )
        args = []
        if scope == "all":
            pass
        elif scope.isdigit():
            sql += " AND t.company_id=?"
            args.append(int(scope))
        else:
            sql += " AND t.company_id=?"
            args.append(cid)
        if date_from:
            sql += " AND t.date >= ?"
            args.append(date_from)
        if date_to:
            sql += " AND t.date <= ?"
            args.append(date_to)
        if q:
            like = f"%{q}%"
            sql += " AND (t.counterparty LIKE ? OR t.detail LIKE ? OR t.type LIKE ?)"
            args.extend([like, like, like])
        if min_amt > 0:
            sql += f" AND t.{col} >= ?"
            args.append(min_amt)
        if max_amt > 0:
            sql += f" AND t.{col} <= ?"
            args.append(max_amt)
        sql += " ORDER BY t.date DESC, t.id DESC LIMIT 300"
        maps, labels = _flow_link_maps(conn)
        link_map = maps.get(table, {})
        rows = []
        for r in conn.execute(sql, args).fetchall():
            d = dict(r)
            d["account_label"] = f"{d.get('bank_name') or ''} · {d.get('account_name') or ''}".strip(" ·")
            d["is_cross_company"] = int(d["company_id"]) != cid
            fid = int(d["id"])
            other = link_map.get(fid)
            d["linked_this"] = bool(other is not None and other == sid)
            d["linked_other"] = bool(other is not None and other != sid)
            d["linked_settlement"] = labels.get(other, "") if other is not None else ""
            rows.append(d)
    return jsonify(ok=True, kind=kind, flows=rows, count=len(rows))


def _import_flows_to_settlement(conn, sid, kind, flow_ids):
    """把勾选的流水写入回款（收入流水）、支付（支出流水）或收费情况（收入流水）。

    - 回款 / 支付：仅允许当前结算项目所在公司的流水；
    - 收费情况（fee，v2.1.5）：支持跨公司流水，时间 = 流水日期、管理费 = 收入金额、税金 / 其它 = 0，
      跨公司时备注标明来源公司与账户；
    - 同一流水（同一张表）只能添加一次：本结算已存在跳过，其他结算项目报错。
    """
    cfg = _FLOW_KIND_CFG.get(kind)
    if not cfg:
        raise ValueError("流水类型参数无效")
    table, col = cfg["table"], cfg["col"]
    st = _settlement_or_404(conn, sid)
    cid = int(st["company_id"])
    ts = now_str()
    added = skipped = 0
    errors = []
    seen = set()
    for fid in flow_ids:
        if fid in seen:
            skipped += 1
            continue
        seen.add(fid)
        flow = conn.execute(
            "SELECT t.*, a.bank_name, a.account_name, c.name AS company_name FROM transactions t "
            "LEFT JOIN bank_accounts a ON a.id=t.account_id LEFT JOIN companies c ON c.id=t.company_id WHERE t.id=?",
            (fid,),
        ).fetchone()
        if not flow:
            errors.append(f"流水 #{fid} 不存在")
            continue
        cross = int(flow["company_id"]) != cid
        if cross and kind != "fee":
            errors.append(f"流水 {flow['date']}（{flow['counterparty']}）不属于当前结算项目所在公司")
            continue
        amt = _r2(flow[col])
        if amt <= 0:
            errors.append(f"流水 {flow['date']}（{flow['counterparty']}）不是{cfg['label']}流水")
            continue
        hit = conn.execute(f"SELECT settlement_id FROM {table} WHERE flow_id=? LIMIT 1", (fid,)).fetchone()
        if hit:
            if int(hit["settlement_id"]) == int(sid):
                skipped += 1
            else:
                errors.append(f"流水 {flow['date']}（{flow['counterparty']}）已添加到其他结算项目，不能重复添加")
            continue
        date_s = parse_date(flow["date"]) or clean_text(flow["date"])
        if not date_s:
            errors.append(f"流水 #{fid} 日期无效")
            continue
        cp = clean_text(flow["counterparty"])
        detail = clean_text(flow["detail"])
        if cross:
            acct = " ".join(x for x in (clean_text(flow["bank_name"]), clean_text(flow["account_name"])) if x)
            src = " · ".join(x for x in (clean_text(flow["company_name"]), acct) if x) or "其他公司"
            remark = (f"流水（{src}）：{cp or '—'}" + (f" · {detail}" if detail else ""))[:200]
        else:
            remark = (f"流水：{cp or '—'}" + (f" · {detail}" if detail else ""))[:200]
        if kind == "receipt":
            conn.execute(
                "INSERT INTO biz_receipts(settlement_id, company_id, flow_id, date, amount, remark, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (sid, cid, fid, date_s, amt, remark, ts, ts),
            )
        elif kind == "fee":
            conn.execute(
                "INSERT INTO biz_fees(settlement_id, company_id, flow_id, date, management_fee, tax_fee, other_fee, remark, created_at, updated_at) "
                "VALUES (?,?,?,?,?,0,0,?,?,?)",
                (sid, cid, fid, date_s, amt, remark, ts, ts),
            )
        else:
            payee = (cp or "（未知收款方）")[:200]
            conn.execute(
                "INSERT INTO biz_payments(settlement_id, company_id, flow_id, date, payee, linked_supplier, amount, remark, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (sid, cid, fid, date_s, payee, "", amt, remark, ts, ts),
            )
        added += 1
    return added, skipped, errors


def _parse_flow_ids(data):
    try:
        ids = sorted({int(x) for x in (data.get("flow_ids") or []) if int(x) > 0})
    except (TypeError, ValueError):
        raise ValueError("流水编号无效")
    if not ids:
        raise ValueError("请先勾选要添加的流水")
    return ids


@bp.post("/api/biz/settlements/<int:sid>/receipts/from-flows")
def api_biz_receipt_from_flows(sid):
    data = body()
    ids = _parse_flow_ids(data)
    with db_session() as conn:
        added, skipped, errors = _import_flows_to_settlement(conn, sid, "receipt", ids)
    return jsonify(ok=True, added=added, skipped=skipped, errors=errors)


@bp.post("/api/biz/settlements/<int:sid>/payments/from-flows")
def api_biz_payment_from_flows(sid):
    data = body()
    ids = _parse_flow_ids(data)
    with db_session() as conn:
        added, skipped, errors = _import_flows_to_settlement(conn, sid, "payment", ids)
    return jsonify(ok=True, added=added, skipped=skipped, errors=errors)


@bp.post("/api/biz/settlements/<int:sid>/fees/from-flows")
def api_biz_fee_from_flows(sid):
    """收费情况明细从收入流水添加（v2.1.5，支持跨公司流水）。"""
    data = body()
    ids = _parse_flow_ids(data)
    with db_session() as conn:
        added, skipped, errors = _import_flows_to_settlement(conn, sid, "fee", ids)
    return jsonify(ok=True, added=added, skipped=skipped, errors=errors)


# ===========================================================================
# 收费情况明细
# ===========================================================================

def _fee_payload(data, existing=None):
    ex = existing or {}
    date_s = parse_date(data.get("date") if "date" in data else ex.get("date"))
    if not date_s:
        raise ValueError("时间无效，请按 2025-01-20 格式填写")
    return {
        "date": date_s,
        "management_fee": _r2(to_float(data.get("management_fee") if "management_fee" in data else ex.get("management_fee"))),
        "tax_fee": _r2(to_float(data.get("tax_fee") if "tax_fee" in data else ex.get("tax_fee"))),
        "other_fee": _r2(to_float(data.get("other_fee") if "other_fee" in data else ex.get("other_fee"))),
        "remark": clean_text(data.get("remark") if "remark" in data else ex.get("remark"))[:200],
    }


@bp.post("/api/biz/settlements/<int:sid>/fees")
def api_biz_fee_create(sid):
    data = body()
    with db_session() as conn:
        st = _settlement_or_404(conn, sid)
        p = _fee_payload(data)
        ts = now_str()
        cur = conn.execute(
            """INSERT INTO biz_fees(settlement_id, company_id, date, management_fee, tax_fee, other_fee, remark, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (sid, st["company_id"], p["date"], p["management_fee"], p["tax_fee"], p["other_fee"], p["remark"], ts, ts),
        )
        rid = cur.lastrowid
    return jsonify(ok=True, id=rid)


@bp.put("/api/biz/fees/<int:rid>")
def api_biz_fee_update(rid):
    data = body()
    with db_session() as conn:
        row = _child_or_404(conn, "biz_fees", rid)
        p = _fee_payload(data, row)
        conn.execute(
            "UPDATE biz_fees SET date=?, management_fee=?, tax_fee=?, other_fee=?, remark=?, updated_at=? WHERE id=?",
            (p["date"], p["management_fee"], p["tax_fee"], p["other_fee"], p["remark"], now_str(), rid),
        )
    return jsonify(ok=True)


@bp.delete("/api/biz/fees/<int:rid>")
def api_biz_fee_delete(rid):
    with db_session() as conn:
        _child_or_404(conn, "biz_fees", rid)
        conn.execute("DELETE FROM biz_fees WHERE id=?", (rid,))
    return jsonify(ok=True)


# ===========================================================================
# 导出（按《合作项目结算.xlsx》版式）
# ===========================================================================

_THIN = Side(style="thin", color="9AA8A3")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_HEAD_FILL = None


def _style_cell(cell, bold=False, align="center", fmt=None):
    cell.font = Font(name="宋体", size=10.5, bold=bold, color="14231F")
    cell.alignment = Alignment(horizontal=align, vertical="center", wrap_text=True)
    cell.border = _BORDER
    if fmt:
        cell.number_format = fmt


def _put(ws, r, c, v, bold=False, align="center", fmt=None):
    cell = ws.cell(row=r, column=c, value=v)
    _style_cell(cell, bold=bold, align=align, fmt=fmt)
    return cell


def _fill_row(ws, row, cols, color="DCEBE6"):
    fill = PatternFill("solid", fgColor=color)
    for c in range(1, cols + 1):
        cell = ws.cell(row=row, column=c)
        if not isinstance(cell, MergedCell):
            cell.fill = fill


def _write_settlement_sheet(ws, detail):
    st = detail["settlement"]
    s = detail["summary"]
    money = "#,##0.00"
    pct = "0.00%"

    for c, w in zip(range(1, 10), (6, 12, 14, 13, 8, 15, 13, 14, 26)):
        ws.column_dimensions[ws.cell(row=1, column=c).column_letter].width = w

    # 第 1 行：项目名称 / 项目编码
    ws.merge_cells("A1:B1")
    _put(ws, 1, 1, "项目名称：", bold=True, align="right")
    ws.merge_cells("C1:F1")
    _put(ws, 1, 3, st.get("project_name") or "", bold=True, align="left")
    _put(ws, 1, 7, "项目编码：", bold=True, align="right")
    ws.merge_cells("H1:I1")
    _put(ws, 1, 8, st.get("project_code") or "", bold=True, align="center")
    ws.row_dimensions[1].height = 24

    r = 2
    # 开票信息统计 + 回款信息
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
    _put(ws, r, 1, "开票信息统计", bold=True)
    ws.merge_cells(start_row=r, start_column=7, end_row=r, end_column=9)
    _put(ws, r, 7, "回款信息", bold=True)
    _fill_row(ws, r, 9)
    r += 1
    inv_headers = ["序号", "开票时间", "开票金额", "税额", "税率", "预缴税款2%（若为异地需填写）"]
    rc_headers = ["回款时间", "到账金额", "备注"]
    for j, h in enumerate(inv_headers + rc_headers, start=1):
        _put(ws, r, j, h, bold=True)
    r += 1
    invs, recs = detail["invoices"], detail["receipts"]
    n = max(len(invs), len(recs), 1)
    for i in range(n):
        if i < len(invs):
            it = invs[i]
            _put(ws, r, 1, it["seq"])
            _put(ws, r, 2, it["date"])
            _put(ws, r, 3, it["amount"], fmt=money)
            _put(ws, r, 4, it["tax_amount"], fmt=money)
            _put(ws, r, 5, it["tax_rate"] if it["tax_rate"] is not None else None, fmt=pct)
            _put(ws, r, 6, it["prepay_tax"], fmt=money)
        else:
            for c in range(1, 7):
                _put(ws, r, c, None)
        if i < len(recs):
            rc = recs[i]
            _put(ws, r, 7, rc["date"])
            _put(ws, r, 8, rc["amount"], fmt=money)
            _put(ws, r, 9, rc["remark"] or "")
        else:
            for c in range(7, 10):
                _put(ws, r, c, None)
        r += 1
    _put(ws, r, 1, "合计", bold=True)
    _put(ws, r, 2, None)
    _put(ws, r, 3, s["invoice_total"], bold=True, fmt=money)
    _put(ws, r, 4, s["invoice_tax_total"], bold=True, fmt=money)
    _put(ws, r, 5, None)
    _put(ws, r, 6, s["prepay_total"], bold=True, fmt=money)
    _put(ws, r, 7, None)
    _put(ws, r, 8, s["receipt_total"], bold=True, fmt=money)
    _put(ws, r, 9, None)
    r += 2

    # 成本发票明细
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=9)
    _put(ws, r, 1, "成本发票明细", bold=True, align="left")
    _fill_row(ws, r, 9)
    r += 1
    headers = ["序号", "时间", "销售单位名称", "种类", "税率", "税额", "金额（含税）", "备注", "发票号码"]
    for j, h in enumerate(headers, start=1):
        _put(ws, r, j, h, bold=True)
    r += 1
    for it in detail["cost_invoices"]:
        _put(ws, r, 1, it["seq"])
        _put(ws, r, 2, it["date"])
        _put(ws, r, 3, it["supplier"], align="left")
        _put(ws, r, 4, it["kind"])
        _put(ws, r, 5, it["tax_rate"] if it["tax_rate"] is not None else None, fmt=pct)
        if it["kind"] == "普":
            _put(ws, r, 6, "-")
        else:
            _put(ws, r, 6, it["tax_amount"], fmt=money)
        _put(ws, r, 7, it["amount_total"], fmt=money)
        _put(ws, r, 8, it.get("remark") or "", align="left")
        _put(ws, r, 9, it.get("invoice_no") or "")
        r += 1
    if not detail["cost_invoices"]:
        for c in range(1, 10):
            _put(ws, r, c, None)
        r += 1
    _put(ws, r, 1, "合计", bold=True)
    for c in range(2, 6):
        _put(ws, r, c, None)
    _put(ws, r, 6, s["cost_tax_total"], bold=True, fmt=money)
    _put(ws, r, 7, s["cost_total"], bold=True, fmt=money)
    _put(ws, r, 8, None)
    _put(ws, r, 9, None)
    r += 2

    # 差额
    _put(ws, r, 6, "进项税差额", bold=True)
    _put(ws, r, 7, "成本票差额", bold=True)
    r += 1
    _put(ws, r, 6, s["input_tax_diff"], bold=True, fmt=money)
    _put(ws, r, 7, s["cost_diff"], bold=True, fmt=money)
    r += 2

    # 支付明细
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=9)
    _put(ws, r, 1, "支付明细", bold=True, align="left")
    _fill_row(ws, r, 9)
    r += 1
    p_headers = ["序号", "支付时间", "收款公司名称", "关联成本发票销售单位", "支付金额", "发票剩余金额", "库存金额", "说明 / 备注", ""]
    for j, h in enumerate(p_headers[:8], start=1):
        _put(ws, r, j, h, bold=True)
    _put(ws, r, 9, None)
    r += 1
    for p in detail["payments"]:
        _put(ws, r, 1, p["seq"])
        _put(ws, r, 2, p["date"])
        _put(ws, r, 3, p["payee"], align="left")
        _put(ws, r, 4, p.get("linked_supplier") or "", align="left")
        _put(ws, r, 5, p["amount"], fmt=money)
        _put(ws, r, 6, p["invoice_remaining"], fmt=money)
        _put(ws, r, 7, p["stock_remaining"], fmt=money)
        _put(ws, r, 8, p.get("remark") or "", align="left")
        _put(ws, r, 9, None)
        r += 1
    if not detail["payments"]:
        for c in range(1, 10):
            _put(ws, r, c, None)
        r += 1
    _put(ws, r, 1, "合计", bold=True)
    _put(ws, r, 2, None)
    _put(ws, r, 3, None)
    _put(ws, r, 4, None)
    _put(ws, r, 5, s["payment_total"], bold=True, fmt=money)
    _put(ws, r, 6, None)
    _put(ws, r, 7, None)
    _put(ws, r, 8, None)
    _put(ws, r, 9, None)
    r += 2

    # 收费情况
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=9)
    _put(ws, r, 1, "收费情况", bold=True, align="left")
    _fill_row(ws, r, 9)
    r += 1
    f_headers = ["序号", "时间", "管理费", "税金", "其它", "合计", "备注"]
    for j, h in enumerate(f_headers, start=1):
        _put(ws, r, j, h, bold=True)
    _put(ws, r, 8, None)
    _put(ws, r, 9, None)
    r += 1
    for f in detail["fees"]:
        _put(ws, r, 1, f["seq"])
        _put(ws, r, 2, f["date"])
        _put(ws, r, 3, f["management_fee"], fmt=money)
        _put(ws, r, 4, f["tax_fee"], fmt=money)
        _put(ws, r, 5, f["other_fee"], fmt=money)
        _put(ws, r, 6, f["total"], fmt=money)
        ws.merge_cells(start_row=r, start_column=7, end_row=r, end_column=9)
        _put(ws, r, 7, f.get("remark") or "", align="left")
        r += 1
    if not detail["fees"]:
        for c in range(1, 10):
            _put(ws, r, c, None)
        r += 1
    _put(ws, r, 1, "合计", bold=True)
    _put(ws, r, 2, None)
    _put(ws, r, 3, _r2(sum(f["management_fee"] for f in detail["fees"])), bold=True, fmt=money)
    _put(ws, r, 4, _r2(sum(f["tax_fee"] for f in detail["fees"])), bold=True, fmt=money)
    _put(ws, r, 5, _r2(sum(f["other_fee"] for f in detail["fees"])), bold=True, fmt=money)
    _put(ws, r, 6, s["fee_total"], bold=True, fmt=money)
    ws.merge_cells(start_row=r, start_column=7, end_row=r, end_column=9)
    _put(ws, r, 7, None)
    ws.freeze_panes = "A2"
    ws.sheet_view.showGridLines = True


def _safe_sheet(name, used):
    base = re.sub(r"[\[\]:*?/\\]", "_", (name or "结算").strip()) or "结算"
    base = base[:31]
    cand = base
    i = 2
    while cand in used:
        suf = f"_{i}"
        cand = base[:31 - len(suf)] + suf
        i += 1
    used.add(cand)
    return cand


@bp.get("/api/export/biz/settlements")
def api_biz_export():
    cid = int(request.args.get("company_id") or 0)
    sid = int(request.args.get("id") or 0)
    code_q = clean_text(request.args.get("project_code"))
    with db_session() as conn:
        get_company_or_404(conn, cid)
        if sid:
            data = _detail(conn, sid)
            if data["settlement"]["company_id"] != cid:
                raise ValueError("结算项目不属于当前公司")
            details = [data]
        else:
            where, params = ["company_id=?"], [cid]
            if code_q:
                where.append("project_code LIKE ?")
                params.append(f"%{code_q}%")
            rows = conn.execute(
                f"SELECT id FROM biz_settlements WHERE {' AND '.join(where)} ORDER BY project_code, id", params
            ).fetchall()
            if not rows:
                raise ValueError("没有可导出的合作项目结算数据")
            details = [_detail(conn, r["id"]) for r in rows]
    wb = Workbook()
    wb.remove(wb.active)
    used = set()
    for d in details:
        name = _safe_sheet(d["settlement"]["project_code"] or d["settlement"]["project_name"], used)
        ws = wb.create_sheet(name)
        _write_settlement_sheet(ws, d)
    if not wb.sheetnames:
        wb.create_sheet("合作项目结算")
    bio = io.BytesIO()
    wb.save(bio)
    bio.seek(0)
    if sid:
        st = details[0]["settlement"]
        fname = f"合作项目结算_{st['project_code'] or st['project_name']}.xlsx"
    else:
        fname = "合作项目结算" + (f"_{code_q}" if code_q else "") + ".xlsx"
    return xlsx_response(bio, fname)
