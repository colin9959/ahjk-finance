# -*- coding: utf-8 -*-
"""模块 05-08：供应商库、项目回款统计、报销登记、保证金查询、汇总查询统计。"""
from collections import defaultdict
from difflib import SequenceMatcher

from flask import Blueprint, jsonify, request

import exports as xls
from core import (
    account_label,
    accounts_with_stats,
    body,
    fee_types,
    get_company_or_404,
    period_label,
    period_suffix,
    project_code_sort_key,
    project_lookup,
    query_int,
    range_args,
    sort_projects,
    xlsx_response,
)
from db import (
    EXPENSE_CATEGORIES,
    INCOME_CATEGORY,
    NEUTRAL_CATEGORY,
    db_session,
    flow_fingerprint,
    now_str,
)
from parsers import (
    clean_name,
    clean_text,
    normalize_name,
    parse_date,
    parse_reimburse_workbook,
    to_float,
)
from routes_records import log_operation

bp = Blueprint("analysis", __name__)


def _r2(v) -> float:
    return round(float(v or 0), 2)


def _pct(part, total) -> float:
    return round(part / total, 6) if total else 0.0


# ===========================================================================
# 模块 05：供应商库（由进项发票销售方建立；流水自动过滤往来 / 工程款，支持手动查询关联）
# ===========================================================================

# 供应商查流水 / 关联时自动过滤的流水类型
SUPPLIER_EXCLUDED_FLOW_TYPES = ("往来", "工程款")
# 供应商库支持排序的数值列
PARTY_SORT_FIELDS = ("invoice_amount", "flow_expense", "debt_amount")


def _name_key(name) -> str:
    return normalize_name(clean_name(name))


def _name_match(key_a: str, key_b: str) -> bool:
    """单位名称匹配：归一化后相同，或较短名称（>=8 字）包含于另一名称（兼容发票名称截断）。"""
    if not key_a or not key_b:
        return False
    if key_a == key_b:
        return True
    short, long_ = (key_a, key_b) if len(key_a) <= len(key_b) else (key_b, key_a)
    return len(short) >= 8 and short in long_


def _supplier_link_map(conn, cid):
    """流水 → 手动关联的供应商：{flow_id: {norm, name}}"""
    out = {}
    for r in conn.execute(
        "SELECT flow_id, supplier_norm, supplier_name FROM supplier_flow_links WHERE company_id=?", (cid,)
    ).fetchall():
        out[int(r["flow_id"])] = {"norm": r["supplier_norm"] or "", "name": r["supplier_name"] or ""}
    return out


def _supplier_ignore_map(conn, cid):
    """已手动删除的名称自动匹配：{supplier_norm: set(flow_id)}。
    这些流水不再按名称自动匹配到该供应商，只能手动查询流水后重新关联。"""
    out = {}
    for r in conn.execute(
        "SELECT supplier_norm, flow_id FROM supplier_flow_ignores WHERE company_id=?", (cid,)
    ).fetchall():
        out.setdefault(r["supplier_norm"] or "", set()).add(int(r["flow_id"]))
    return out


def _ignored_by_fp(flow, fp_map):
    """流水指纹命中的“已取消自动关联”：覆盖流水被删除后重新导入（id 变化）的情况。
    fp_map：{flow_fingerprint: 取消时间}；仅当流水创建时间晚于取消时间（即取消后重新导入的记录）才生效，
    避免影响取消之前就已存在的同内容重复流水。"""
    if not fp_map:
        return False
    try:
        when = fp_map.get(flow_fingerprint(flow))
    except Exception:
        return False
    if not when:
        return False
    try:
        created = flow["created_at"] or ""
    except Exception:
        created = ""
    return bool(created) and created > when


def _supplier_ignore_fp_map(conn, cid):
    """已取消自动关联的流水指纹：{supplier_norm: {flow_fp: created_at}}（v1.4.3）。"""
    out = {}
    for r in conn.execute(
        "SELECT supplier_norm, flow_fp, created_at FROM supplier_flow_ignores "
        "WHERE company_id=? AND COALESCE(flow_fp,'')<>''", (cid,)
    ).fetchall():
        out.setdefault(r["supplier_norm"] or "", {})[r["flow_fp"]] = r["created_at"] or ""
    return out


def _supplier_inv_key(key, inv_groups):
    """若流水交易方名称与发票销售方名称仅存在截断 / 包含差异，归入对应发票单位。"""
    if key in inv_groups:
        return key
    for ik in inv_groups.keys():
        if _name_match(key, ik):
            return ik
    return key


def _party_sort(sort, order):
    """供应商库排序：支持 进项发票金额 / 流水支出 / 欠款金额 的正序、倒序。"""
    field = sort if sort in PARTY_SORT_FIELDS else "invoice_amount"
    direction = (order or "desc").lower()
    if direction not in ("asc", "desc"):
        direction = "desc"
    return field, direction


def _party_data(conn, cid, date_from, date_to, q="", sort="", order=""):
    get_company_or_404(conn, cid)
    ql = q.lower()
    # 1) 进项成本发票销售方
    inv_where = ["company_id = ?", "TRIM(seller) <> ''"]
    inv_args = [cid]
    if date_from:
        inv_where.append("date >= ?")
        inv_args.append(date_from)
    if date_to:
        inv_where.append("date <= ?")
        inv_args.append(date_to)
    inv_sql = (
        f"SELECT seller AS name, amount_total AS amount, tax_amount, date FROM invoices_in "
        f"WHERE {' AND '.join(inv_where)} ORDER BY date DESC, id DESC"
    )
    inv_groups = {}
    for r in conn.execute(inv_sql, inv_args).fetchall():
        nm = clean_name(r["name"])
        if not nm:
            continue
        key = _name_key(nm)
        g = inv_groups.setdefault(key, {"name": nm, "invoice_count": 0, "invoice_amount": 0.0, "tax_amount": 0.0})
        g["invoice_count"] += 1
        g["invoice_amount"] = _r2(g["invoice_amount"] + float(r["amount"] or 0))
        g["tax_amount"] = _r2(g["tax_amount"] + float(r["tax_amount"] or 0))
    inv_norms = set(inv_groups.keys())

    # 2) 流水（自动过滤 往来 / 工程款；手动关联的流水按供应商归属）
    tx_where = ["company_id = ?"]
    tx_args = [cid]
    if date_from:
        tx_where.append("date >= ?")
        tx_args.append(date_from)
    if date_to:
        tx_where.append("date <= ?")
        tx_args.append(date_to)
    txs = conn.execute(
        f"SELECT * FROM transactions WHERE {' AND '.join(tx_where)} ORDER BY date DESC, id DESC", tx_args
    ).fetchall()
    links = _supplier_link_map(conn, cid)
    ignores = _supplier_ignore_map(conn, cid)
    ignores_fp = _supplier_ignore_fp_map(conn, cid)
    flow_groups = {}
    no_inv_groups = {}
    for t in txs:
        link = links.get(int(t["id"]))
        if link:
            key = link["norm"] or _name_key(t["counterparty"])
            nm = link["name"] or clean_name(t["counterparty"])
        else:
            if (t["type"] or "").strip() in SUPPLIER_EXCLUDED_FLOW_TYPES:
                continue
            nm = clean_name(t["counterparty"])
            if not nm:
                continue
            key = _supplier_inv_key(_name_key(nm), inv_groups)
            # 已手动删除自动匹配的流水：不再按名称归入该供应商（含无发票交易方）
            if int(t["id"]) in ignores.get(key, ()) or _ignored_by_fp(t, ignores_fp.get(key)):
                continue
        if not key:
            continue
        g = flow_groups.setdefault(key, {"flow_count": 0, "flow_income": 0.0, "flow_expense": 0.0})
        g["flow_count"] += 1
        g["flow_income"] = _r2(g["flow_income"] + float(t["income"] or 0))
        g["flow_expense"] = _r2(g["flow_expense"] + float(t["expense"] or 0))
        # 无发票交易方：供应商库看有支出流水、但没有对应进项发票销售方的交易方
        if float(t["expense"] or 0) > 0 and key not in inv_norms:
            ng = no_inv_groups.setdefault(key, {"name": nm, "flow_count": 0, "flow_income": 0.0, "flow_expense": 0.0})
            ng["flow_count"] += 1
            ng["flow_income"] = _r2(ng["flow_income"] + float(t["income"] or 0))
            ng["flow_expense"] = _r2(ng["flow_expense"] + float(t["expense"] or 0))

    entities = []
    for key, g in inv_groups.items():
        f = flow_groups.get(key, {"flow_count": 0, "flow_income": 0.0, "flow_expense": 0.0})
        row = {**g, **f, "norm": key}
        # 欠款金额 = 进项发票金额 − 流水支出 + 流水收入（与供应商对账口径一致）
        row["debt_amount"] = _r2(row["invoice_amount"] - row["flow_expense"] + row["flow_income"])
        if ql and ql not in row["name"].lower():
            continue
        entities.append(row)
    sort_field, sort_dir = _party_sort(sort, order)
    if sort_dir == "asc":
        entities.sort(key=lambda x: (float(x.get(sort_field) or 0), x["name"]))
    else:
        entities.sort(key=lambda x: (-float(x.get(sort_field) or 0), x["name"]))

    no_invoice = []
    for key, g in no_inv_groups.items():
        if ql and ql not in g["name"].lower():
            continue
        row = {**g, "norm": key}
        no_invoice.append(row)
    no_invoice.sort(key=lambda x: (-x["flow_expense"], x["name"]))
    no_invoice_amount = _r2(sum(x["flow_expense"] for x in no_invoice))

    summary = {
        "entity_count": len(entities),
        "invoice_amount": _r2(sum(x["invoice_amount"] for x in entities)),
        "invoice_count": sum(x["invoice_count"] for x in entities),
        "flow_count": sum(x["flow_count"] for x in entities),
        "flow_income": _r2(sum(x["flow_income"] for x in entities)),
        "flow_expense": _r2(sum(x["flow_expense"] for x in entities)),
        "debt_amount": _r2(sum(x["debt_amount"] for x in entities)),
        "no_invoice_count": len(no_invoice),
        "no_invoice_amount": no_invoice_amount,
    }
    return {"kind": "supplier", "entities": entities, "no_invoice": no_invoice, "summary": summary,
            "sort": sort_field, "order": sort_dir}


@bp.get("/api/parties")
def api_parties():
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    date_from, date_to = range_args()
    q = clean_text(request.args.get("q"))
    sort = clean_text(request.args.get("sort"))
    order = clean_text(request.args.get("order"))
    with db_session() as conn:
        data = _party_data(conn, cid, date_from, date_to, q, sort, order)
    return jsonify(ok=True, **data, date_from=date_from, date_to=date_to)


def _supplier_flows(conn, cid, name, date_from="", date_to=""):
    """某供应商的流水：交易方名称一致或已手动关联；自动过滤 往来 / 工程款 类型。"""
    target = _name_key(name)
    sql = (
        "SELECT t.*, a.bank_name, a.account_name FROM transactions t "
        "JOIN bank_accounts a ON a.id=t.account_id WHERE t.company_id=?"
    )
    args = [cid]
    if date_from:
        sql += " AND t.date >= ?"
        args.append(date_from)
    if date_to:
        sql += " AND t.date <= ?"
        args.append(date_to)
    sql += " ORDER BY t.date DESC, t.id DESC"
    links = _supplier_link_map(conn, cid)
    ignored = _supplier_ignore_map(conn, cid).get(target, set())
    ignored_fp = _supplier_ignore_fp_map(conn, cid).get(target, {})
    rows = []
    excluded = 0
    for r in conn.execute(sql, args).fetchall():
        d = dict(r)
        d["account_label"] = account_label(d)
        link = links.get(int(d["id"]))
        belongs = (link["norm"] == target) if link else _name_match(_name_key(d["counterparty"]), target)
        if not belongs:
            continue
        # 名称匹配的流水：自动过滤 往来 / 工程款 类型；已手动删除自动匹配的不再显示
        if not link:
            if (d.get("type") or "").strip() in SUPPLIER_EXCLUDED_FLOW_TYPES:
                excluded += 1
                continue
            if int(d["id"]) in ignored or _ignored_by_fp(d, ignored_fp):
                continue
        d["linked"] = bool(link)
        rows.append(d)
    totals = {
        "count": len(rows),
        "income": _r2(sum(r["income"] for r in rows)),
        "expense": _r2(sum(r["expense"] for r in rows)),
        "excluded_count": excluded,
    }
    return rows, totals


def _party_invoices(conn, cid, name, date_from="", date_to=""):
    """某供应商（进项发票销售方）的进项成本发票，按开票日期倒序。"""
    target = _name_key(name)
    sql = "SELECT * FROM invoices_in WHERE company_id=? AND TRIM(seller)<>''"
    args = [cid]
    if date_from:
        sql += " AND date >= ?"
        args.append(date_from)
    if date_to:
        sql += " AND date <= ?"
        args.append(date_to)
    sql += " ORDER BY date DESC, id DESC"
    rows = []
    for r in conn.execute(sql, args).fetchall():
        if _name_key(r["seller"]) != target:
            continue
        rows.append(dict(r))
    return rows


def _party_reconcile_data(conn, cid, name, date_from="", date_to=""):
    """供应商对账：进项成本发票明细 + 流水记录 + 对账汇总（欠款 = 含税金额 − 支出合计 + 收入合计）。"""
    get_company_or_404(conn, cid)
    invoices = _party_invoices(conn, cid, name, date_from, date_to)
    flows, totals = _supplier_flows(conn, cid, name, date_from, date_to)
    invoice_amount = _r2(sum(float(i.get("amount_total") or 0) for i in invoices))
    tax_amount = _r2(sum(float(i.get("tax_amount") or 0) for i in invoices))
    summary = {
        "invoice_count": len(invoices),
        "invoice_amount": invoice_amount,
        "tax_amount": tax_amount,
        "flow_count": totals["count"],
        "flow_income": totals["income"],
        "flow_expense": totals["expense"],
        "excluded_count": totals["excluded_count"],
        "debt_amount": _r2(invoice_amount - totals["expense"] + totals["income"]),
    }
    return invoices, flows, summary


@bp.get("/api/parties/flows")
def api_party_flows():
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    name = clean_text(request.args.get("name"))
    if not name:
        raise ValueError("缺少交易方名称")
    date_from, date_to = range_args()
    with db_session() as conn:
        invoices, rows, summary = _party_reconcile_data(conn, cid, name, date_from, date_to)
    totals = {
        "count": summary["flow_count"], "income": summary["flow_income"],
        "expense": summary["flow_expense"], "excluded_count": summary["excluded_count"],
    }
    return jsonify(ok=True, name=name, flows=rows, totals=totals, invoices=invoices, summary=summary)


@bp.get("/api/parties/flows/search")
def api_party_flows_search():
    """手动查询流水（用于关联到当前供应商）。不屏蔽流水类型，已删除自动匹配的流水也可查到并重新关联。"""
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    name = clean_text(request.args.get("name"))
    if not name:
        raise ValueError("缺少供应商名称")
    target = _name_key(name)
    date_from, date_to = range_args()
    q = clean_text(request.args.get("q"))
    min_amt = round(to_float(request.args.get("min_amount")), 2)
    max_amt = round(to_float(request.args.get("max_amount")), 2)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        sql = (
            "SELECT t.*, a.bank_name, a.account_name FROM transactions t "
            "JOIN bank_accounts a ON a.id=t.account_id WHERE t.company_id=?"
        )
        args = [cid]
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
            sql += " AND (CASE WHEN t.expense > 0 THEN t.expense ELSE t.income END) >= ?"
            args.append(min_amt)
        if max_amt > 0:
            sql += " AND (CASE WHEN t.expense > 0 THEN t.expense ELSE t.income END) <= ?"
            args.append(max_amt)
        sql += " ORDER BY t.date DESC, t.id DESC LIMIT 300"
        links = _supplier_link_map(conn, cid)
        rows = []
        for r in conn.execute(sql, args).fetchall():
            # 手动查询不屏蔽流水类型（往来 / 工程款也可以勾选关联）
            d = dict(r)
            d["account_label"] = account_label(d)
            link = links.get(int(d["id"]))
            d["linked_name"] = link["name"] if link else ""
            d["linked_this"] = bool(link and link["norm"] == target)
            d["linked_other"] = bool(link and link["norm"] != target)
            rows.append(d)
    return jsonify(ok=True, name=name, flows=rows, count=len(rows))


@bp.post("/api/parties/flows/link")
def api_party_flows_link():
    """手动关联 / 取消关联流水到供应商。body: {company_id, name, flow_ids, action: add|remove}"""
    data = body()
    cid = int(data.get("company_id") or 0)
    name = clean_text(data.get("name"))
    if not name:
        raise ValueError("缺少供应商名称")
    action = clean_text(data.get("action") or "add").lower()
    if action not in ("add", "remove"):
        raise ValueError("关联操作无效")
    try:
        flow_ids = sorted({int(x) for x in (data.get("flow_ids") or [])})
    except (TypeError, ValueError):
        raise ValueError("流水编号无效")
    if not flow_ids:
        raise ValueError("请先勾选要操作的流水")
    target = _name_key(name)
    added = removed = 0
    with db_session() as conn:
        get_company_or_404(conn, cid)
        links = _supplier_link_map(conn, cid)
        if action == "add":
            for fid in flow_ids:
                flow = conn.execute("SELECT * FROM transactions WHERE id=? AND company_id=?", (fid, cid)).fetchone()
                if not flow:
                    raise ValueError(f"流水 #{fid} 不存在")
                link = links.get(fid)
                if link and link["norm"] != target:
                    raise ValueError(
                        f"流水 {flow['date']}（{flow['counterparty']}）已关联到供应商「{link['name'] or link['norm']}」，不能重复关联"
                    )
                if link and link["norm"] == target:
                    continue
                conn.execute(
                    "INSERT OR IGNORE INTO supplier_flow_links(company_id, supplier_norm, supplier_name, flow_id, created_at) VALUES (?,?,?,?,?)",
                    (cid, target, name[:200], fid, now_str()),
                )
                added += 1
        else:
            for fid in flow_ids:
                cur = conn.execute(
                    "DELETE FROM supplier_flow_links WHERE company_id=? AND supplier_norm=? AND flow_id=?",
                    (cid, target, fid),
                )
                removed += cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
    return jsonify(ok=True, action=action, added=added, removed=removed)


@bp.post("/api/parties/flows/auto/ignore")
def api_party_flows_auto_ignore():
    """供应商查流水中删除一条“名称匹配”的自动关联：该流水不再自动匹配到本供应商，
    也不会再计入本供应商的流水笔数 / 流水收支 / 欠款金额；只能通过“手动查询流水关联”重新关联。
    body: {company_id, name, flow_id}"""
    data = body()
    cid = int(data.get("company_id") or 0)
    name = clean_text(data.get("name"))
    if not name:
        raise ValueError("缺少供应商名称")
    flow_id = int(data.get("flow_id") or 0)
    if not flow_id:
        raise ValueError("缺少流水参数")
    target = _name_key(name)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        flow = conn.execute("SELECT * FROM transactions WHERE id=? AND company_id=?", (flow_id, cid)).fetchone()
        if not flow:
            raise ValueError("流水不存在")
        if conn.execute(
            "SELECT 1 FROM supplier_flow_links WHERE company_id=? AND flow_id=?", (cid, flow_id)
        ).fetchone():
            raise ValueError("该流水已手动关联到供应商，请使用“取消关联”")
        fp = flow_fingerprint(flow)
        ts = now_str()
        cur = conn.execute(
            "UPDATE supplier_flow_ignores SET supplier_name=?, created_at=?, flow_fp=? "
            "WHERE company_id=? AND supplier_norm=? AND flow_id=?",
            (name[:200], ts, fp, cid, target, flow_id),
        )
        if not cur.rowcount:
            conn.execute(
                "INSERT INTO supplier_flow_ignores(company_id, supplier_norm, supplier_name, flow_id, created_at, flow_fp) VALUES (?,?,?,?,?,?)",
                (cid, target, name[:200], flow_id, ts, fp),
            )
    return jsonify(ok=True, flow_id=flow_id, name=name)


def _supplier_suggestion_data(conn, cid, flow_id, exclude=""):
    """为某笔流水给出供应商关联建议（名称相似 / 同金额进项发票 / 该供应商已关联同一交易方）。"""
    get_company_or_404(conn, cid)
    flow = conn.execute("SELECT * FROM transactions WHERE id=? AND company_id=?", (flow_id, cid)).fetchone()
    if not flow:
        raise ValueError("流水不存在")
    flow = dict(flow)
    groups = {}
    for r in conn.execute(
        "SELECT seller, amount_total FROM invoices_in WHERE company_id=? AND TRIM(seller)<>''", (cid,)
    ).fetchall():
        nm = clean_name(r["seller"])
        key = _name_key(nm)
        if not key:
            continue
        g = groups.setdefault(key, {"norm": key, "name": nm, "amounts": []})
        g["amounts"].append(_r2(r["amount_total"]))
    linked_cp = {}
    for r in conn.execute(
        """SELECT l.supplier_norm, t.counterparty FROM supplier_flow_links l
           JOIN transactions t ON t.id=l.flow_id WHERE l.company_id=?""",
        (cid,),
    ).fetchall():
        k = _name_key(r["counterparty"])
        if k:
            linked_cp.setdefault(r["supplier_norm"], set()).add(k)
    cp_key = _name_key(flow.get("counterparty"))
    amt = _r2(flow.get("expense"))
    if amt <= 0.004:
        amt = _r2(flow.get("income"))
    ex_key = _name_key(exclude)
    suggestions = []
    for key, g in groups.items():
        if ex_key and key == ex_key:
            continue
        score = 0
        reasons = []
        if cp_key and key:
            if cp_key == key:
                score += 100
                reasons.append("交易方名称与供应商名称一致")
            elif _name_match(cp_key, key):
                score += 95
                reasons.append("交易方名称与供应商名称高度相近")
            else:
                ratio = SequenceMatcher(None, cp_key, key).ratio()
                if ratio >= 0.6:
                    score += int(ratio * 70)
                    reasons.append(f"单位名称相似度约 {int(ratio * 100)}%")
        if amt > 0.004 and any(abs(a - amt) <= 0.01 for a in g["amounts"]):
            score += 55
            reasons.append(f"该供应商有金额一致的进项发票（¥{amt:,.2f}）")
        if cp_key and cp_key in linked_cp.get(key, set()):
            score += 45
            reasons.append("该供应商已关联同一交易方的其他流水")
        if score >= 40 and reasons:
            suggestions.append({"norm": key, "name": g["name"], "score": score, "reason": "；".join(reasons[:3])})
    suggestions.sort(key=lambda x: (-x["score"], x["name"]))
    return flow, suggestions[:6]


@bp.get("/api/parties/flows/suggest")
def api_party_flows_suggest():
    """删除关联后为流水给出供应商关联建议。"""
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    flow_id = query_int("flow_id")
    if not flow_id:
        raise ValueError("缺少流水参数")
    exclude = clean_text(request.args.get("exclude"))
    with db_session() as conn:
        flow, suggestions = _supplier_suggestion_data(conn, cid, flow_id, exclude)
    return jsonify(ok=True, flow=flow, suggestions=suggestions, exclude=exclude)


@bp.get("/api/export/parties")
def api_export_parties():
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    date_from, date_to = range_args()
    q = clean_text(request.args.get("q"))
    sort = clean_text(request.args.get("sort"))
    order = clean_text(request.args.get("order"))
    with db_session() as conn:
        data = _party_data(conn, cid, date_from, date_to, q, sort, order)
    period = period_label(date_from, date_to)
    rows = [[e["name"], e["invoice_count"], e["invoice_amount"], e["tax_amount"], e["flow_count"],
             e["flow_income"], e["flow_expense"], e["debt_amount"]] for e in data["entities"]]
    no_rows = [[e["name"], e["flow_count"], e["flow_income"], e["flow_expense"]] for e in data["no_invoice"]]
    bio = xls.multi_table_workbook([
        {"sheet_name": "供应商库", "title": "供应商库（进项发票销售方）",
         "headers": ["单位名称", "发票张数", "进项发票金额", "税额", "关联流水笔数", "流水收入", "流水支出", "欠款金额"],
         "rows": rows, "widths": [36, 10, 16, 14, 14, 16, 16, 16],
         "money_cols": (2, 3, 5, 6, 7), "center_cols": (1, 4),
         "subtitle": f"统计区间：{period}；欠款金额 = 进项发票金额 − 流水支出 + 流水收入（流水已过滤往来、工程款类型并含手动关联流水）",
         "wrap_cols": (0,)},
        {"sheet_name": "无发票交易方", "title": "无发票交易方（有支出流水无进项发票）",
         "headers": ["交易方名称", "流水笔数", "流水收入", "流水支出"], "rows": no_rows,
         "widths": [36, 12, 16, 16], "money_cols": (2, 3), "center_cols": (1,),
         "subtitle": f"统计区间：{period}；列出有支出流水但无对应进项发票销售方的交易方",
         "wrap_cols": (0,)},
    ])
    return xlsx_response(bio, f"供应商库_{period_suffix(date_from, date_to)}.xlsx")


@bp.get("/api/export/party-flows")
def api_export_party_flows():
    """导出供应商对账（与「对账」模板同版式：统计 + 进项成本发票明细 / 流水记录并排）。"""
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    name = clean_text(request.args.get("name"))
    if not name:
        raise ValueError("缺少交易方名称")
    date_from, date_to = range_args()
    with db_session() as conn:
        invoices, rows, summary = _party_reconcile_data(conn, cid, name, date_from, date_to)
    bio = xls.reconcile_workbook(name, invoices, rows, summary, date_from, date_to)
    return xlsx_response(bio, f"供应商对账_{name[:20]}_{period_suffix(date_from, date_to)}.xlsx")


# ===========================================================================
# 模块 06：项目回款统计（回款流水对应到项目，不再对应到发票）
# ===========================================================================

def _proj_key(code) -> str:
    """项目键：未填写项目编码的发票 / 回款统一归入空字符串（前端以 __unassigned__ 标识）。"""
    return (code or "").strip()


def _project_label(conn, cid, code):
    """项目名称：先查项目编码库，再查销售发票上的工程名称（全部公司）。"""
    code = _proj_key(code)
    if not code:
        return "未分配项目"
    row = conn.execute("SELECT name FROM projects WHERE code=?", (code,)).fetchone()
    if row and (row["name"] or "").strip():
        return row["name"]
    row = conn.execute(
        "SELECT project_name FROM invoices_out WHERE project_code=? "
        "AND TRIM(COALESCE(project_name,''))<>'' ORDER BY id LIMIT 1",
        (code,),
    ).fetchone()
    return (row["project_name"] if row else "") or ""


def _all_out_invoices(conn, cid=None):
    """全部公司的销售发票 + 全部公司的收入流水（v1.4.2 起项目回款统计不区分公司、合并统计）。"""
    invs = [dict(r) for r in conn.execute(
        "SELECT i.*, c.name AS company_name FROM invoices_out i "
        "LEFT JOIN companies c ON c.id=i.company_id ORDER BY i.date ASC, i.id ASC").fetchall()]
    flows = []
    for r in conn.execute(
        """SELECT t.*, a.bank_name, a.account_name, c.name AS company_name FROM transactions t
           JOIN bank_accounts a ON a.id=t.account_id JOIN companies c ON c.id=t.company_id
           WHERE t.income > 0 ORDER BY t.date ASC, t.id ASC"""
    ).fetchall():
        d = dict(r)
        d["account_label"] = f"{d.get('bank_name') or ''} · {d.get('account_name') or ''}".strip(" ·")
        d["company_name"] = d.get("company_name") or ""
        flows.append(d)
    return invs, flows


def _project_receipt_rows(conn, cid=None):
    """项目级回款记录（project_receipts）：
    flow_id 为空 → 手工录入（source='manual'，sales_company_id 为所选销售公司）；
    flow_id 非空 → 手动关联流水（source='flow'）。
    cid=None 返回全部公司（回款统计合并全部公司统计）。"""
    sql = (
        """SELECT r.*, t.date AS flow_date, t.counterparty AS flow_counterparty, t.detail AS flow_detail,
                  t.type AS flow_type, t.income AS flow_income, t.company_id AS flow_company_id,
                  fc.name AS flow_company_name, a.bank_name AS flow_bank_name, a.account_name AS flow_account_name,
                  sc.name AS sales_company_name
           FROM project_receipts r
           LEFT JOIN transactions t ON t.id = r.flow_id
           LEFT JOIN companies fc ON fc.id = t.company_id
           LEFT JOIN bank_accounts a ON a.id = t.account_id
           LEFT JOIN companies sc ON sc.id = r.sales_company_id"""
    )
    args = []
    if cid is not None:
        sql += " WHERE r.company_id=?"
        args.append(cid)
    sql += " ORDER BY r.receipt_date ASC, r.id ASC"
    out = []
    for r in conn.execute(sql, args).fetchall():
        d = dict(r)
        d["flow_account_label"] = f"{d.get('flow_bank_name') or ''} · {d.get('flow_account_name') or ''}".strip(" ·")
        d["flow_company_name"] = d.get("flow_company_name") or ""
        d["sales_company_name"] = d.get("sales_company_name") or ""
        try:
            fcid = int(d["flow_company_id"]) if d.get("flow_company_id") is not None else None
        except (TypeError, ValueError):
            fcid = None
        d["flow_company_id"] = fcid
        d["cross_company"] = bool(fcid and fcid != int(d["company_id"]))
        out.append(d)
    return out


def _collection_ignore_set(conn, cid=None):
    """已取消自动关联的流水：{flow_id}（全部公司合并）。整笔退出自动匹配，可手动关联到项目恢复。"""
    return {
        int(r["flow_id"])
        for r in conn.execute("SELECT flow_id FROM project_flow_ignores").fetchall()
    }


def _collection_ignore_fp_map(conn):
    """已取消自动关联的流水指纹：{flow_fp: created_at}（v1.4.3，覆盖流水重导入后 id 变化的情况）。"""
    return {
        r["flow_fp"]: (r["created_at"] or "")
        for r in conn.execute(
            "SELECT flow_fp, created_at FROM project_flow_ignores WHERE COALESCE(flow_fp,'')<>''"
        ).fetchall()
    }


def _auto_project_map(invs, flows, linked_flow_ids=None, ignores=None, ignore_fps=None):
    """自动匹配：收入流水交易方名称与项目销售发票购买方名称一致 → 自动归入该项目。

    - 同一笔流水若与多个项目的购买方匹配，归入开票最早的那张发票所属项目（整笔归入，不拆分、不按发票金额封顶）；
    - linked_flow_ids：已被手动关联到项目的流水（全库），不再参与自动匹配；
    - ignores：已取消自动关联的流水，不再参与自动匹配；
    - ignore_fps：已取消自动关联的流水指纹（流水被删除后重新导入、id 变化时仍不再自动匹配）。
    返回 {flow_id: project_key}（project_key 为项目编码，未填编码为空字符串）。
    """
    linked_flow_ids = {int(x) for x in (linked_flow_ids or ())}
    ignores = set(ignores or ())
    buyer_invs = []
    for inv in sorted(invs, key=lambda x: (x.get("date") or "", int(x.get("id") or 0))):
        bk = _name_key(inv.get("buyer"))
        if bk:
            buyer_invs.append((bk, _proj_key(inv.get("project_code"))))
    auto = {}
    for f in flows:
        fid = int(f["id"])
        if fid in linked_flow_ids or fid in ignores or _ignored_by_fp(f, ignore_fps):
            continue
        if _r2(f.get("income")) <= 0.004:
            continue
        ck = _name_key(f.get("counterparty"))
        if not ck:
            continue
        for bk, pcode in buyer_invs:
            if _name_match(ck, bk):
                auto[fid] = pcode
                break
    return auto


def _flow_receipt_item(f, source, cid, receipt_id=None, stored=None):
    """构造一条项目回款明细（来源：auto 自动匹配 / flow 手动关联流水）。"""
    try:
        fcid = int(f.get("company_id")) if f.get("company_id") is not None else None
    except (TypeError, ValueError):
        fcid = None
    # 合并统计后，所属公司始终显示在账户前；只有手动关联（跨公司账户关联）保留“跨公司”标记
    cross = bool(source == "flow" and fcid and fcid != int(cid))
    company_name = f.get("company_name") or ""
    base_account = f.get("account_label") or ""
    account_label = f"{company_name} · {base_account}" if (company_name and base_account) else (company_name or base_account)
    stored = stored or {}
    amt = f.get("income") if f.get("income") is not None else stored.get("amount")
    return {
        "id": receipt_id,
        "receipt_id": receipt_id,
        "flow_id": int(f["id"]),
        "project_code": _proj_key(stored.get("project_code")),
        "receipt_date": (f.get("date") or stored.get("receipt_date") or ""),
        "amount": _r2(amt),
        "income": _r2(f.get("income")),
        "source": source,
        "linked": source == "flow",
        "note": stored.get("note") or ("购买方名称一致自动匹配" if source == "auto" else "回款统计手动关联"),
        "counterparty": f.get("counterparty") or "",
        "detail": f.get("detail") or "",
        "type": f.get("type") or "",
        "account_label": account_label,
        "flow_account_label": base_account,
        "company_name": company_name,
        "company_id": fcid,
        "cross_company": cross,
        "flow_date": f.get("date") or "",
        "created_at": stored.get("created_at"),
    }


def _project_effective(conn, cid, invs, flows):
    """计算每个项目（项目编码，未分配为空字符串）的有效回款明细（全部公司合并统计）。

    回款由三部分组成：
      1. 自动匹配：购买方名称与流水交易方名称一致的收入流水（不分公司，按项目整笔计入，不按发票金额封顶）；
      2. 手动关联：在项目回款明细中手动查询流水关联到项目（source='flow'，可跨公司）；
      3. 手工录入：仅登记收款日期、金额与销售公司（source='manual'，flow_id 为空）。
    返回 {project_key: [receipt_item, ...]}。
    """
    flow_by_id = {int(f["id"]): f for f in flows}
    all_rows = _project_receipt_rows(conn, None)
    linked_flow_ids = {int(r["flow_id"]) for r in all_rows if r.get("flow_id")}
    ignores = _collection_ignore_set(conn)
    ignore_fps = _collection_ignore_fp_map(conn)
    eff = {}

    def push(pcode, item):
        key = _proj_key(pcode)
        item["project_code"] = key
        eff.setdefault(key, []).append(item)

    for r in all_rows:
        if r.get("flow_id"):
            f = flow_by_id.get(int(r["flow_id"]))
            if f is None:
                f = {
                    "id": int(r["flow_id"]),
                    "date": r.get("flow_date") or r.get("receipt_date") or "",
                    "counterparty": r.get("flow_counterparty") or "",
                    "detail": r.get("flow_detail") or "",
                    "type": r.get("flow_type") or "",
                    "income": r.get("flow_income"),
                    "account_label": r.get("flow_account_label") or "",
                    "company_name": r.get("flow_company_name") or "",
                    "company_id": r.get("flow_company_id"),
                }
            push(r.get("project_code"), _flow_receipt_item(f, "flow", r.get("company_id") or cid, receipt_id=r["id"], stored=r))
        else:
            scid = r.get("sales_company_id")
            try:
                scid = int(scid) if scid is not None else None
            except (TypeError, ValueError):
                scid = None
            if not scid:
                scid = int(r["company_id"]) if r.get("company_id") is not None else None
            scname = r.get("sales_company_name") or ""
            if not scname and scid:
                c_row = conn.execute("SELECT name FROM companies WHERE id=?", (scid,)).fetchone()
                scname = c_row["name"] if c_row else ""
            push(r.get("project_code"), {
                "id": r["id"],
                "receipt_id": r["id"],
                "flow_id": None,
                "project_code": _proj_key(r.get("project_code")),
                "receipt_date": r.get("receipt_date") or "",
                "amount": _r2(r.get("amount")),
                "income": 0.0,
                "source": "manual",
                "linked": False,
                "note": r.get("note") or "",
                "counterparty": "",
                "detail": r.get("note") or "",
                "type": "",
                "account_label": f"{scname} · 手工录入" if scname else "",
                "flow_account_label": "",
                "company_name": scname,
                "company_id": scid,
                "sales_company_id": scid,
                "sales_company_name": scname,
                "cross_company": False,
                "flow_date": "",
                "created_at": r.get("created_at"),
            })
    auto = _auto_project_map(invs, flows, linked_flow_ids, ignores, ignore_fps)
    for f in flows:
        fid = int(f["id"])
        if fid not in auto:
            continue
        push(auto[fid], _flow_receipt_item(f, "auto", cid))
    for pcode in eff:
        eff[pcode].sort(key=lambda x: (x.get("receipt_date") or "", x.get("flow_id") or 0, x.get("id") or 0))
    return eff


# 项目回款统计支持排序的列（project_code 按项目编码库规则排序，其余为数值列）
COLLECTION_SORT_FIELDS = ("project_code", "contract_amount", "invoice_amount", "received_amount", "outstanding")
# 不列入项目回款统计的项目编码：AHJK001；以及 C 开头（合作项目）整类不列入此表
COLLECTION_EXCLUDED_CODES = ("AHJK001",)
COLLECTION_EXCLUDED_PREFIXES = ("C",)


def _collection_excluded(code) -> bool:
    u = (code or "").strip().upper()
    if not u:
        return False
    return u in COLLECTION_EXCLUDED_CODES or u.startswith(COLLECTION_EXCLUDED_PREFIXES)


def _collection_sort(sort, order):
    """项目回款统计排序（v1.4.5）：默认按项目编码升序（沿用项目编码库排列规则：
    AHJK 开头优先，其后按字母前缀 A→B→C、年份、尾数，无法解析的排最后）；
    支持项目编码 / 合同金额 / 开票金额 / 已收金额 / 未收金额的正序、倒序。"""
    if sort not in COLLECTION_SORT_FIELDS:
        return "project_code", "asc"
    default_dir = "asc" if sort == "project_code" else "desc"
    direction = (order or "").lower()
    if direction not in ("asc", "desc"):
        direction = default_dir
    return sort, direction


def _collection_data(conn, cid, date_from, date_to, q="", sort="", order=""):
    get_company_or_404(conn, cid)
    invs, flows = _all_out_invoices(conn, cid)
    eff = _project_effective(conn, cid, invs, flows)
    # 项目编码库为同一账户下所有公司共用
    projects = sort_projects([dict(r) for r in conn.execute("SELECT * FROM projects").fetchall()])
    pdata = {}
    for p in projects:
        pdata[p["code"]] = {"code": p["code"], "name": p["name"], "library": True, "seq": p["seq"],
                            "contract_amount": float(p.get("contract_amount") or 0)}
    for inv in invs:
        code = _proj_key(inv["project_code"])
        if code and code not in pdata:
            pdata[code] = {"code": code, "name": inv["project_name"] or "（未命名项目）", "library": False, "seq": 999999,
                           "contract_amount": 0.0}
        elif code and not pdata[code]["name"] and inv["project_name"]:
            pdata[code]["name"] = inv["project_name"]
    for code in eff:
        if code and code not in pdata:
            pdata[code] = {"code": code, "name": _project_label(conn, cid, code) or "（未命名项目）",
                           "library": False, "seq": 999999, "contract_amount": 0.0}

    # v1.4.5 / v2.1.0：AHJK001 与 C 开头（合作项目）不列入项目回款统计（列表、汇总、各公司回款情况、未分配、导出均不含）
    for _code in [k for k in pdata.keys() if _collection_excluded(k)]:
        pdata.pop(_code, None)

    def in_range(d):
        if date_from and (not d or d < date_from):
            return False
        if date_to and (not d or d > date_to):
            return False
        return True

    stats = {code: {"invoice_count": 0, "invoice_amount": 0.0, "tax_amount": 0.0,
                     "received_amount": 0.0, "receipt_count": 0, "auto_amount": 0.0} for code in pdata}
    unassigned = {"invoice_count": 0, "invoice_amount": 0.0, "tax_amount": 0.0,
                  "received_amount": 0.0, "receipt_count": 0, "auto_amount": 0.0}
    for inv in invs:
        if not in_range(inv["date"]):
            continue
        code = _proj_key(inv["project_code"])
        target = stats.get(code) if code else unassigned
        if target is None:
            continue
        target["invoice_count"] += 1
        target["invoice_amount"] = _r2(target["invoice_amount"] + float(inv["amount"] or 0))
        target["tax_amount"] = _r2(target["tax_amount"] + float(inv["tax_amount"] or 0))
    for code, items in eff.items():
        target = stats.get(code) if code else unassigned
        if target is None:
            continue
        for rc in items:
            if not in_range(rc.get("receipt_date")):
                continue
            target["receipt_count"] += 1
            target["received_amount"] = _r2(target["received_amount"] + float(rc.get("amount") or 0))
            if rc.get("source") == "auto":
                target["auto_amount"] = _r2(target["auto_amount"] + float(rc.get("amount") or 0))

    ql = q.lower()
    rows = []
    included = set()
    for code, meta in pdata.items():
        st = stats[code]
        contract_amt = _r2(meta.get("contract_amount") or 0)
        invoice_rate = _pct(st["received_amount"], st["invoice_amount"])
        row = {
            "project_code": code, "project_name": meta["name"], "library": meta["library"],
            "contract_amount": contract_amt,
            "invoice_count": st["invoice_count"], "invoice_amount": st["invoice_amount"],
            "received_amount": st["received_amount"], "receipt_count": st["receipt_count"],
            "auto_amount": st["auto_amount"],
            "outstanding": _r2(st["invoice_amount"] - st["received_amount"]),
            # v2.1.0：回款率拆分为「合同金额回款率」（已收 ÷ 合同金额）与「发票金额回款率」（已收 ÷ 开票金额）；
            # collection_rate 保留为发票金额回款率（兼容既有调用）
            "contract_collection_rate": _pct(st["received_amount"], contract_amt),
            "invoice_collection_rate": invoice_rate,
            "collection_rate": invoice_rate,
        }
        if ql and ql not in code.lower() and ql not in (meta["name"] or "").lower():
            continue
        rows.append(row)
        included.add(code)
    sort_field, sort_dir = _collection_sort(sort, order)
    desc = sort_dir == "desc"
    if sort_field == "project_code":
        # 项目编码列：沿用项目编码库的排列规则（AHJK 优先 → 字母前缀 → 年份 → 尾数）
        rows.sort(key=lambda x: (project_code_sort_key(x["project_code"]), x["project_code"]), reverse=desc)
    elif sort_field == "invoice_amount" and desc:
        # 开票金额倒序：保持原有次序（开票金额 → 未收金额 → 项目编码）
        rows.sort(key=lambda x: (-x["invoice_amount"], -(x["outstanding"]),
                                 project_code_sort_key(x["project_code"]), x["project_code"]))
    elif desc:
        rows.sort(key=lambda x: (-float(x.get(sort_field) or 0),
                                 project_code_sort_key(x["project_code"]), x["project_code"]))
    else:
        rows.sort(key=lambda x: (float(x.get(sort_field) or 0),
                                 project_code_sort_key(x["project_code"]), x["project_code"]))

    # 各公司分别统计（合并口径）：开票金额按销售发票所属公司归集；已收按到账流水所属公司归集，
    # 手工录入回款按所选「销售公司」归集；均与当前筛选项目范围、统计区间一致
    company_names = {int(c["id"]): (c["name"] or "") for c in conn.execute("SELECT id, name FROM companies ORDER BY id").fetchall()}
    comp = {}

    def comp_entry(coid):
        coid = int(coid)
        if coid not in comp:
            comp[coid] = {"company_id": coid, "company_name": company_names.get(coid, ""),
                          "invoice_count": 0, "invoice_amount": 0.0, "received_amount": 0.0,
                          "receipt_count": 0, "outstanding": 0.0, "collection_rate": 0.0,
                          "invoice_collection_rate": 0.0}
        return comp[coid]

    for inv in invs:
        if not in_range(inv["date"]):
            continue
        code = _proj_key(inv["project_code"])
        if code not in included:
            continue
        ce = comp_entry(inv["company_id"])
        ce["invoice_count"] += 1
        ce["invoice_amount"] = _r2(ce["invoice_amount"] + float(inv["amount"] or 0))
    for code, items in eff.items():
        if code not in included:
            continue
        for rc in items:
            if not in_range(rc.get("receipt_date")):
                continue
            rcid = rc.get("company_id")
            if rcid is None:
                continue
            try:
                rcid = int(rcid)
            except (TypeError, ValueError):
                continue
            ce = comp_entry(rcid)
            ce["receipt_count"] += 1
            ce["received_amount"] = _r2(ce["received_amount"] + float(rc.get("amount") or 0))
    companies = []
    for ce in comp.values():
        ce["outstanding"] = _r2(ce["invoice_amount"] - ce["received_amount"])
        ce["collection_rate"] = _pct(ce["received_amount"], ce["invoice_amount"])
        ce["invoice_collection_rate"] = ce["collection_rate"]
        companies.append(ce)
    companies.sort(key=lambda x: x["company_id"])

    inv_total = _r2(sum(x["invoice_amount"] for x in rows))
    recv_total = _r2(sum(x["received_amount"] for x in rows))
    contract_total = _r2(sum(x.get("contract_amount") or 0 for x in rows))
    summary = {
        "project_count": len(rows),
        "contract_amount": contract_total,
        "invoice_count": sum(x["invoice_count"] for x in rows),
        "invoice_amount": inv_total,
        "received_amount": recv_total,
        "auto_amount": _r2(sum(x["auto_amount"] for x in rows)),
        "outstanding": _r2(inv_total - recv_total),
        # v2.1.0：整体回款率拆分为合同金额回款率 / 发票金额回款率；collection_rate 保留为发票金额回款率
        "contract_collection_rate": _pct(recv_total, contract_total),
        "invoice_collection_rate": _pct(recv_total, inv_total),
        "collection_rate": _pct(recv_total, inv_total),
        "unassigned_count": unassigned["invoice_count"],
        "unassigned_amount": unassigned["invoice_amount"],
        "unassigned_received": unassigned["received_amount"],
        "unassigned_receipt_count": unassigned["receipt_count"],
    }
    return {"projects": rows, "summary": summary, "unassigned": unassigned, "companies": companies,
            "all_projects": {**stats, "": unassigned}, "invoices": invs, "pdata": pdata,
            "effective": eff, "ignores": _collection_ignore_set(conn),
            "sort": sort_field, "order": sort_dir}


@bp.get("/api/collections")
def api_collections():
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    date_from, date_to = range_args()
    q = clean_text(request.args.get("q") or request.args.get("code"))
    sort = clean_text(request.args.get("sort"))
    order = clean_text(request.args.get("order"))
    with db_session() as conn:
        data = _collection_data(conn, cid, date_from, date_to, q, sort, order)
    return jsonify(ok=True, projects=data["projects"], summary=data["summary"], unassigned=data["unassigned"],
                   companies=data["companies"], date_from=date_from, date_to=date_to,
                   sort=data["sort"], order=data["order"])


@bp.get("/api/collections/detail")
def api_collection_detail():
    """项目回款明细：开票信息（项目全部销售发票）+ 回款信息（项目级回款流水 / 手工录入）+ 汇总。"""
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    code = clean_text(request.args.get("code"))
    date_from, date_to = range_args()
    key = "" if code in ("", "__unassigned__") else code
    with db_session() as conn:
        data = _collection_data(conn, cid, date_from, date_to, "")
        invs = []
        for inv in data["invoices"]:
            if _proj_key(inv["project_code"]) != key:
                continue
            if date_from and inv["date"] < date_from:
                continue
            if date_to and inv["date"] > date_to:
                continue
            invs.append(dict(inv))
        invs.sort(key=lambda x: (x["date"], x["id"]))
        flows = []
        for rc in data["effective"].get(key, []):
            rd = rc.get("receipt_date") or ""
            if date_from and rd < date_from:
                continue
            if date_to and rd > date_to:
                continue
            item = dict(rc)
            item["project_code"] = key
            flows.append(item)
        flows.sort(key=lambda x: ((x.get("receipt_date") or ""), x.get("id") or 0), reverse=True)
        if key:
            meta = data["pdata"].get(key) or {}
            name = meta.get("name") or _project_label(conn, cid, key)
        else:
            meta = {}
            name = "未关联项目编码的销售发票"
        inv_amount = _r2(sum(float(i.get("amount") or 0) for i in invs))
        recv_amount = _r2(sum(float(x.get("amount") or 0) for x in flows))
        auto_amount = _r2(sum(float(x.get("amount") or 0) for x in flows if x.get("source") == "auto"))
        contract_amt = _r2(meta.get("contract_amount") or 0) if key else 0.0
        summary = {
            "invoice_count": len(invs),
            "invoice_amount": inv_amount,
            "received_amount": recv_amount,
            "outstanding": _r2(inv_amount - recv_amount),
            "contract_amount": contract_amt,
            # v2.1.0：拆分合同金额回款率 / 发票金额回款率；collection_rate 保留为发票金额回款率
            "contract_collection_rate": _pct(recv_amount, contract_amt),
            "invoice_collection_rate": _pct(recv_amount, inv_amount),
            "collection_rate": _pct(recv_amount, inv_amount),
            "receipt_count": len(flows),
            "auto_amount": auto_amount,
        }
    return jsonify(ok=True, code=(key or "__unassigned__"), project_code=key, name=name,
                   invoices=invs, flows=flows, summary=summary, date_from=date_from, date_to=date_to)


@bp.get("/api/collections/flows/search")
def api_collection_flows_search():
    """手动查询流水表数据（收入流水），用于在项目回款明细中关联到项目。
    scope：own（默认，仅本公司）/ all（全部公司）/ 数字公司 id（指定公司）；支持跨公司账户关联。"""
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    code = clean_text(request.args.get("project_code") if request.args.get("project_code") is not None else request.args.get("code"))
    target = "" if code in ("", "__unassigned__") else code
    date_from, date_to = range_args()
    q = clean_text(request.args.get("q"))
    scope = clean_text(request.args.get("scope") or "own")
    min_amt = round(to_float(request.args.get("min_amount")), 2)
    max_amt = round(to_float(request.args.get("max_amount")), 2)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        sql = (
            "SELECT t.*, a.bank_name, a.account_name, c.name AS company_name FROM transactions t "
            "JOIN bank_accounts a ON a.id=t.account_id JOIN companies c ON c.id=t.company_id "
            "WHERE t.income > 0"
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
            sql += " AND t.income >= ?"
            args.append(min_amt)
        if max_amt > 0:
            sql += " AND t.income <= ?"
            args.append(max_amt)
        sql += " ORDER BY t.date DESC, t.id DESC LIMIT 300"
        invs, all_flows = _all_out_invoices(conn, cid)
        all_rows = _project_receipt_rows(conn, None)
        manual_link = {}
        for r in all_rows:
            if r.get("flow_id"):
                manual_link[int(r["flow_id"])] = {
                    "company_id": int(r["company_id"]),
                    "project_code": _proj_key(r.get("project_code")),
                }
        ignores = _collection_ignore_set(conn)
        ignore_fps = _collection_ignore_fp_map(conn)
        auto = _auto_project_map(invs, all_flows, set(manual_link.keys()), ignores, ignore_fps)
        name_cache = {}

        def plabel(pcode):
            if pcode not in name_cache:
                name_cache[pcode] = _project_label(conn, cid, pcode) or "（未命名项目）"
            return name_cache[pcode]

        rows = []
        for r in conn.execute(sql, args).fetchall():
            d = dict(r)
            d["account_label"] = f"{d.get('bank_name') or ''} · {d.get('account_name') or ''}".strip(" ·")
            d["is_cross_company"] = int(d["company_id"]) != int(cid)
            d["company_name"] = d.get("company_name") or ""
            fid = int(d["id"])
            lk = manual_link.get(fid)
            # 合并统计后，是否已关联/自动匹配只看项目编码，不再区分公司
            d["linked_this"] = bool(lk and lk["project_code"] == target)
            d["linked_other"] = bool(lk and not d["linked_this"])
            d["linked_project"] = lk["project_code"] if lk else ""
            d["linked_label"] = (lk["project_code"] or "未分配项目") if lk else ""
            ap = auto.get(fid)
            d["auto_project"] = ap if ap is not None else ""
            d["auto_this"] = bool(ap is not None and ap == target)
            d["auto_label"] = ((ap or "未分配项目") + " · " + plabel(ap)) if ap is not None and not d["auto_this"] else ""
            d["ignored"] = bool(fid in ignores or _ignored_by_fp(d, ignore_fps))
            rows.append(d)
    return jsonify(ok=True, flows=rows, count=len(rows))


@bp.post("/api/collections/flows/link")
def api_collection_flows_link():
    """手动把勾选的收入流水关联到项目（写入 project_receipts，source='flow'）。
    允许关联其他公司银行账户的收入流水（跨公司账户关联），备注中记录所属公司与账户。
    body: {company_id, project_code, flow_ids}；project_code='__unassigned__' 表示未分配项目。"""
    data = body()
    cid = int(data.get("company_id") or 0)
    code = clean_text(data.get("project_code") if data.get("project_code") is not None else data.get("code"))
    if code == "__unassigned__":
        code = ""
    try:
        flow_ids = sorted({int(x) for x in (data.get("flow_ids") or [])})
    except (TypeError, ValueError):
        raise ValueError("流水编号无效")
    if not flow_ids:
        raise ValueError("请先勾选要关联的流水")
    linked = 0
    with db_session() as conn:
        get_company_or_404(conn, cid)
        if code:
            ok = conn.execute("SELECT 1 FROM projects WHERE code=?", (code,)).fetchone() or conn.execute(
                "SELECT 1 FROM invoices_out WHERE project_code=?", (code,)
            ).fetchone()
            if not ok:
                raise ValueError(f"项目编码 {code} 不存在")
        ts = now_str()
        for fid in flow_ids:
            flow = conn.execute(
                """SELECT t.*, c.name AS company_name, a.bank_name, a.account_name FROM transactions t
                   LEFT JOIN companies c ON c.id=t.company_id LEFT JOIN bank_accounts a ON a.id=t.account_id
                   WHERE t.id=?""",
                (fid,),
            ).fetchone()
            if not flow:
                raise ValueError(f"流水 #{fid} 不存在")
            if float(flow["income"] or 0) <= 0.004:
                raise ValueError(f"流水 {flow['date']}（{flow['counterparty']}）不是收入流水，不能关联为回款")
            other = conn.execute(
                "SELECT company_id, project_code FROM project_receipts WHERE flow_id=?", (fid,)
            ).fetchone()
            if other:
                if int(other["company_id"]) == cid and _proj_key(other["project_code"]) == code:
                    continue
                pl = other["project_code"] or "未分配项目"
                raise ValueError(
                    f"流水 {flow['date']}（{flow['counterparty']}，¥{float(flow['income']):.2f}）已关联到项目 {pl}，不能重复关联。"
                )
            note = "回款统计手动关联"
            if int(flow["company_id"]) != int(cid):
                acc_label = f"{flow['bank_name'] or ''} · {flow['account_name'] or ''}".strip(" ·")
                note = f"跨公司账户关联（{flow['company_name'] or ''} · {acc_label}）"
            conn.execute(
                "INSERT INTO project_receipts(company_id, project_code, flow_id, receipt_date, amount, source, note, created_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (cid, code, fid, flow["date"], _r2(flow["income"]), "flow", note, ts),
            )
            linked += 1
    return jsonify(ok=True, project_code=code, linked=linked)


@bp.post("/api/collections/flows/unlink")
def api_collection_flows_unlink():
    """取消手动关联到项目的流水（合并统计，不区分公司）。body: {company_id, flow_id} 或 {company_id, receipt_id}。"""
    data = body()
    cid = int(data.get("company_id") or 0)
    flow_id = int(data.get("flow_id") or 0)
    receipt_id = int(data.get("receipt_id") or 0)
    if not cid:
        raise ValueError("缺少公司参数")
    if not flow_id and not receipt_id:
        raise ValueError("缺少流水参数")
    with db_session() as conn:
        get_company_or_404(conn, cid)
        if receipt_id:
            cur = conn.execute(
                "DELETE FROM project_receipts WHERE id=? AND flow_id IS NOT NULL", (receipt_id,)
            )
        else:
            cur = conn.execute(
                "DELETE FROM project_receipts WHERE flow_id=?", (flow_id,)
            )
        removed = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
    return jsonify(ok=True, removed=removed)


@bp.post("/api/collections/receipts/manual")
def api_collection_receipt_manual():
    """在项目回款明细中手动录入一条回款记录（source='manual'，flow_id 为空），不会在流水表中新增记录。
    body: {company_id, project_code, receipt_date, amount, sales_company_id, note}；sales_company_id 为所选「销售公司」。"""
    data = body()
    cid = int(data.get("company_id") or 0)
    code = clean_text(data.get("project_code") if data.get("project_code") is not None else data.get("code"))
    if code == "__unassigned__":
        code = ""
    with db_session() as conn:
        get_company_or_404(conn, cid)
        if code:
            ok = conn.execute("SELECT 1 FROM projects WHERE code=?", (code,)).fetchone() or conn.execute(
                "SELECT 1 FROM invoices_out WHERE project_code=?", (code,)
            ).fetchone()
            if not ok:
                raise ValueError(f"项目编码 {code} 不存在")
        rd = parse_date(data.get("receipt_date") or data.get("date"))
        if not rd:
            raise ValueError("请选择有效的收款日期")
        amt = _r2(to_float(data.get("amount") if data.get("amount") is not None else data.get("income")))
        if amt <= 0.004:
            raise ValueError("收款金额必须大于 0")
        sales_cid = cid
        raw_sc = data.get("sales_company_id")
        if raw_sc is not None and str(raw_sc).strip() != "":
            try:
                sales_cid = int(raw_sc)
            except (TypeError, ValueError):
                raise ValueError("销售公司无效")
        sc_row = conn.execute("SELECT id, name FROM companies WHERE id=?", (sales_cid,)).fetchone()
        if not sc_row:
            raise ValueError("所选销售公司不存在")
        note = clean_text(data.get("note"))[:200] or "回款统计手动录入回款"
        ts = now_str()
        cur = conn.execute(
            "INSERT INTO project_receipts(company_id, project_code, flow_id, receipt_date, amount, source, note, created_at, sales_company_id) "
            "VALUES (?,?,NULL,?,?,?,?,?,?)",
            (cid, code, rd, amt, "manual", note, ts, sales_cid),
        )
        rid = cur.lastrowid
        receipt = dict(conn.execute("SELECT * FROM project_receipts WHERE id=?", (rid,)).fetchone())
        receipt["sales_company_name"] = sc_row["name"] or ""
    return jsonify(ok=True, project_code=code, receipt_id=rid, receipt=receipt,
                   sales_company_id=sales_cid, sales_company_name=sc_row["name"] or "", linked=1)


@bp.delete("/api/collections/receipts/manual/<int:rid>")
def api_collection_receipt_manual_delete(rid):
    """删除手工录入的回款记录（仅 source='manual' 且 flow_id 为空）。"""
    with db_session() as conn:
        row = conn.execute("SELECT * FROM project_receipts WHERE id=?", (rid,)).fetchone()
        if not row:
            raise ValueError("回款记录不存在")
        if row["flow_id"] is not None:
            raise ValueError("该记录为流水关联回款，请使用“取消关联”")
        conn.execute("DELETE FROM project_receipts WHERE id=?", (rid,))
    return jsonify(ok=True)


@bp.post("/api/collections/auto/ignore")
def api_collection_auto_ignore():
    """取消一条自动关联（项目级，合并统计，不区分公司）：该流水整笔退出自动匹配，只能通过“关联流水”手动关联到项目恢复。
    body: {company_id, flow_id, project_code}"""
    data = body()
    cid = int(data.get("company_id") or 0)
    flow_id = int(data.get("flow_id") or 0)
    code = clean_text(data.get("project_code") if data.get("project_code") is not None else data.get("code"))
    if code == "__unassigned__":
        code = ""
    if not cid or not flow_id:
        raise ValueError("缺少参数")
    with db_session() as conn:
        get_company_or_404(conn, cid)
        flow = conn.execute("SELECT * FROM transactions WHERE id=?", (flow_id,)).fetchone()
        if not flow:
            raise ValueError("流水不存在")
        if float(flow["income"] or 0) <= 0.004:
            raise ValueError("该流水不是收入流水，不能作为回款")
        if conn.execute(
            "SELECT 1 FROM project_receipts WHERE flow_id=?", (flow_id,)
        ).fetchone():
            raise ValueError("该流水已手动关联到项目，请使用“取消关联”")
        ts = now_str()
        fp = flow_fingerprint(flow)
        cur = conn.execute(
            "UPDATE project_flow_ignores SET project_code=?, created_at=?, flow_fp=? WHERE flow_id=?",
            (code, ts, fp, flow_id),
        )
        if not cur.rowcount:
            conn.execute(
                "INSERT INTO project_flow_ignores(company_id, flow_id, project_code, created_at, flow_fp) VALUES (?,?,?,?,?)",
                (int(flow["company_id"]), flow_id, code, ts, fp),
            )
    return jsonify(ok=True, flow_id=flow_id, project_code=code)


@bp.post("/api/collections/auto/restore")
def api_collection_auto_restore():
    """恢复被取消的自动关联流水（移除忽略记录，重新参与自动匹配）。body: {company_id, flow_id}"""
    data = body()
    cid = int(data.get("company_id") or 0)
    flow_id = int(data.get("flow_id") or 0)
    if not cid or not flow_id:
        raise ValueError("缺少参数")
    with db_session() as conn:
        get_company_or_404(conn, cid)
        flow = conn.execute("SELECT * FROM transactions WHERE id=?", (flow_id,)).fetchone()
        if flow:
            # 同时按指纹清除：覆盖该流水被删除后重新导入（新 id）时留下的指纹忽略记录（v1.4.3）
            cur = conn.execute(
                "DELETE FROM project_flow_ignores WHERE flow_id=? OR (COALESCE(flow_fp,'')<>'' AND flow_fp=?)",
                (flow_id, flow_fingerprint(flow)),
            )
        else:
            cur = conn.execute(
                "DELETE FROM project_flow_ignores WHERE flow_id=?", (flow_id,)
            )
        restored = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
    return jsonify(ok=True, restored=restored)


@bp.get("/api/export/collections")
def api_export_collections():
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    date_from, date_to = range_args()
    q = clean_text(request.args.get("q") or request.args.get("code"))
    sort = clean_text(request.args.get("sort"))
    order = clean_text(request.args.get("order"))
    with db_session() as conn:
        data = _collection_data(conn, cid, date_from, date_to, q, sort, order)
        eff = data["effective"]
        pdata = data["pdata"]
        inv_rows = []
        for inv in sorted(data["invoices"], key=lambda x: (x["date"], x["id"])):
            if date_from and inv["date"] < date_from:
                continue
            if date_to and inv["date"] > date_to:
                continue
            # 与项目回款统计口径一致：AHJK001 与 C 开头（合作项目）的发票不列入开票明细
            if _collection_excluded(_proj_key(inv["project_code"])):
                continue
            inv_rows.append([inv["date"], inv.get("company_name") or "", inv["invoice_no"], inv["invoice_kind"],
                             inv["buyer"], inv["project_code"], inv["project_name"], inv["amount"], inv["tax_amount"],
                             "有" if inv["has_contract"] else "无"])
        def in_rng(d):
            if date_from and (not d or d < date_from):
                return False
            if date_to and (not d or d > date_to):
                return False
            return True

        un = data["unassigned"]
        # 按关键字只导出指定项目时，未分配项目仅在关键字为未分配（或未指定关键字）时一并导出
        q_txt = (q or "").strip()
        include_un = (not q_txt) or q_txt == "__unassigned__" or ("未分配" in q_txt)
        blocks = []
        for p in data["projects"]:
            code = p["project_code"]
            if not (p["invoice_count"] or p["receipt_count"]):
                continue
            pinvs = sorted([dict(i) for i in data["invoices"]
                            if _proj_key(i["project_code"]) == code and in_rng(i["date"])],
                           key=lambda x: (x["date"], x["id"]))
            pflows = sorted([dict(rc) for rc in eff.get(code, []) if in_rng(rc.get("receipt_date"))],
                            key=lambda x: ((x.get("receipt_date") or ""), x.get("id") or 0), reverse=True)
            blocks.append({"code": code, "name": p["project_name"], "invoices": pinvs, "flows": pflows,
                           "summary": {"invoice_count": p["invoice_count"], "invoice_amount": p["invoice_amount"],
                                       "received_amount": p["received_amount"], "receipt_count": p["receipt_count"]}})
        if include_un and (un["invoice_count"] or un["receipt_count"]):
            pinvs = sorted([dict(i) for i in data["invoices"]
                            if not _proj_key(i["project_code"]) and in_rng(i["date"])],
                           key=lambda x: (x["date"], x["id"]))
            pflows = sorted([dict(rc) for rc in eff.get("", []) if in_rng(rc.get("receipt_date"))],
                            key=lambda x: ((x.get("receipt_date") or ""), x.get("id") or 0), reverse=True)
            blocks.append({"code": "", "name": "未分配项目（未关联项目编码的销售发票）", "invoices": pinvs,
                           "flows": pflows,
                           "summary": {"invoice_count": un["invoice_count"], "invoice_amount": un["invoice_amount"],
                                       "received_amount": un["received_amount"], "receipt_count": un["receipt_count"]}})
    period = period_label(date_from, date_to)
    sum_rows = [[p["project_code"], p["project_name"], p.get("contract_amount") or 0, p["invoice_count"], p["invoice_amount"], p["receipt_count"],
                 p["received_amount"], p["outstanding"],
                 (p.get("contract_collection_rate") or 0) if (p.get("contract_amount") or 0) > 0 else "",
                 p.get("invoice_collection_rate", p["collection_rate"]), "项目编码库" if p["library"] else "历史发票"]
                for p in data["projects"]]
    if include_un and (un["invoice_count"] or un["receipt_count"]):
        sum_rows.append(["（未分配）", "未分配项目", "", un["invoice_count"], un["invoice_amount"], un["receipt_count"],
                         un["received_amount"], _r2(un["invoice_amount"] - un["received_amount"]),
                         "", _pct(un["received_amount"], un["invoice_amount"]), "未关联工程编号"])
    summary_spec = {
        "title": "项目回款统计",
        "headers": ["项目编码", "项目名称", "合同金额", "开票张数", "开票金额", "收款笔数", "已收款", "欠款金额", "合同金额回款率", "发票金额回款率", "项目来源"],
        "rows": sum_rows, "widths": [13, 32, 16, 10, 16, 10, 16, 15, 15, 15, 14],
        "money_cols": (2, 4, 6, 7), "pct_cols": (8, 9), "center_cols": (0, 3, 5, 10), "wrap_cols": (1,),
        "subtitle": f"统计区间：{period}（不区分公司合并统计；开票按开票日期、收款按收款日期；已收款 = 购买方与流水交易方一致自动关联 + 手动关联流水 + 手工录入回款，回款按项目归属、不再对应到单张发票；合同金额回款率 = 已收款 ÷ 合同金额，发票金额回款率 = 已收款 ÷ 开票金额；AHJK001 与 C 开头合作项目不列入）",
    }
    invoice_spec = {
        "title": "项目开票明细（销售发票）",
        "headers": ["开票日期", "销售公司名称", "发票号码", "种类", "购买方", "工程编号", "工程名称", "开票金额", "税额", "有无合同"],
        "rows": inv_rows, "widths": [12, 24, 22, 8, 30, 12, 30, 15, 12, 9],
        "money_cols": (7, 8), "date_cols": (0,), "center_cols": (2, 3, 5, 9), "wrap_cols": (1, 4, 6),
        "subtitle": f"统计区间：{period}（按开票日期，含全部公司的销售发票）",
    }
    bio = xls.collection_detail_workbook(blocks, summary_spec, invoice_spec)
    return xlsx_response(bio, f"项目回款统计_{period_suffix(date_from, date_to)}.xlsx")


# ===========================================================================
# 模块 07：保证金查询
# ===========================================================================

def _is_deposit_tx(conn, cid, tx_id):
    row = conn.execute("SELECT * FROM transactions WHERE id=? AND company_id=?", (tx_id, cid)).fetchone()
    if not row:
        raise ValueError("保证金对应的流水记录不存在")
    if (row["type"] or "").strip() != "往来" or float(row["expense"] or 0) <= 0.004 or "保证金" not in (row["detail"] or ""):
        raise ValueError("该流水不是“类型为往来且明细含保证金”的支出流水，不能按保证金维护")
    return dict(row)


def _deposit_data(conn, cid, date_from="", date_to="", q=""):
    """保证金统计：支出（类型=往来、明细含“保证金”）+ 退回记录（交易方相同且金额相同的收入流水自动匹配，可手动查询勾选确认）。"""
    get_company_or_404(conn, cid)
    txs = []
    for r in conn.execute(
        """SELECT t.*, a.bank_name, a.account_name FROM transactions t
           JOIN bank_accounts a ON a.id=t.account_id WHERE t.company_id=? ORDER BY t.date ASC, t.id ASC""",
        (cid,),
    ).fetchall():
        d = dict(r)
        d["account_label"] = f"{d.get('bank_name') or ''} · {d.get('account_name') or ''}".strip(" ·")
        txs.append(d)
    tx_by_id = {int(t["id"]): t for t in txs}
    deposits_all = [
        t for t in txs
        if (t["type"] or "").strip() == "往来" and float(t["expense"] or 0) > 0.004 and "保证金" in (t["detail"] or "")
    ]
    meta = {}
    for r in conn.execute("SELECT * FROM deposit_meta WHERE company_id=?", (cid,)).fetchall():
        meta[int(r["tx_id"])] = dict(r)
    manual = defaultdict(list)
    for r in conn.execute("SELECT * FROM deposit_refunds WHERE company_id=? ORDER BY id ASC", (cid,)).fetchall():
        manual[int(r["deposit_tx_id"])].append(int(r["flow_id"]))
    income_by_key = defaultdict(list)
    for t in txs:
        if float(t["income"] or 0) > 0.004:
            income_by_key[_name_key(t["counterparty"])].append(t)

    used_flows = set()
    refunds_map = {}
    modes = {}
    # 1) 手动维护的退回记录优先占用对应流水
    for dep in deposits_all:
        md = meta.get(int(dep["id"])) or {}
        mode = (md.get("refund_mode") or "auto").lower()
        modes[int(dep["id"])] = mode
        if mode == "manual":
            rlist = []
            for fid in manual.get(int(dep["id"]), []):
                f = tx_by_id.get(fid)
                if not f or float(f["income"] or 0) <= 0.004:
                    continue
                used_flows.add(fid)
                rlist.append(f)
            refunds_map[int(dep["id"])] = rlist
    # 2) 自动匹配：交易方名称相同、金额相同的收入流水（一笔流水只归为一笔保证金的退回记录）
    for dep in deposits_all:
        dep_id = int(dep["id"])
        if modes.get(dep_id) == "manual":
            continue
        amt = round(float(dep["expense"] or 0), 2)
        key = _name_key(dep["counterparty"])
        cands = [
            f for f in income_by_key.get(key, [])
            if int(f["id"]) not in used_flows and abs(round(float(f["income"] or 0), 2) - amt) <= 0.005
        ]
        if not cands:
            refunds_map[dep_id] = []
            continue
        after = sorted([f for f in cands if f["date"] >= dep["date"]], key=lambda f: (f["date"], f["id"]))
        before = sorted([f for f in cands if f["date"] < dep["date"]], key=lambda f: (f["date"], f["id"]))
        pick = (after + before)[0]
        used_flows.add(int(pick["id"]))
        refunds_map[dep_id] = [pick]

    def in_range(d):
        if date_from and (not d or d < date_from):
            return False
        if date_to and (not d or d > date_to):
            return False
        return True

    ql = (q or "").lower()
    rows = []
    for dep in deposits_all:
        if not in_range(dep["date"]):
            continue
        dep_id = int(dep["id"])
        md = meta.get(dep_id) or {}
        mode = modes.get(dep_id, "auto")
        rlist = refunds_map.get(dep_id, [])
        refunds = [{
            "flow_id": int(f["id"]),
            "date": f["date"],
            "counterparty": f["counterparty"],
            "amount": _r2(f["income"]),
            "detail": f["detail"] or "",
            "account_label": f.get("account_label") or "",
        } for f in rlist]
        amount = _r2(dep["expense"])
        refunded = _r2(sum(x["amount"] for x in refunds))
        pending = max(round(amount - refunded, 2), 0.0)
        row = {
            "id": dep_id,
            "date": dep["date"],
            "counterparty": dep["counterparty"],
            "detail": dep["detail"] or "",
            "amount": amount,
            "account_label": dep.get("account_label") or "",
            "project_name": md.get("project_name") or "",
            "refund_mode": mode,
            "refunds": refunds,
            "refund_count": len(refunds),
            "refunded_amount": refunded,
            "pending_amount": pending,
            "status": "returned" if pending <= 0.005 else ("partial" if refunded > 0.005 else "unreturned"),
        }
        if ql:
            hay = " ".join([row["counterparty"] or "", row["project_name"] or "", row["detail"] or ""]).lower()
            if ql not in hay:
                continue
        rows.append(row)
    rows.sort(key=lambda x: (x["date"], x["id"]), reverse=True)
    pending_rows = [r for r in rows if r["pending_amount"] > 0.005]
    pending_rows.sort(key=lambda x: (x["date"], x["id"]))
    summary = {
        "count": len(rows),
        "amount": _r2(sum(r["amount"] for r in rows)),
        "refunded_amount": _r2(sum(r["refunded_amount"] for r in rows)),
        "pending_amount": _r2(sum(r["pending_amount"] for r in rows)),
        "returned_count": sum(1 for r in rows if r["status"] == "returned"),
        "partial_count": sum(1 for r in rows if r["status"] == "partial"),
        "unreturned_count": sum(1 for r in rows if r["status"] == "unreturned"),
        "pending_count": len(pending_rows),
    }
    return {"deposits": rows, "pending": pending_rows, "summary": summary}


@bp.get("/api/deposits")
def api_deposits():
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    date_from, date_to = range_args()
    q = clean_text(request.args.get("q"))
    with db_session() as conn:
        data = _deposit_data(conn, cid, date_from, date_to, q)
    return jsonify(ok=True, deposits=data["deposits"], pending=data["pending"], summary=data["summary"],
                   date_from=date_from, date_to=date_to, q=q)


@bp.post("/api/deposits/meta")
def api_deposit_meta():
    """维护某笔保证金的项目名称。"""
    data = body()
    cid = int(data.get("company_id") or 0)
    tx_id = int(data.get("tx_id") or 0)
    project_name = clean_text(data.get("project_name"))[:120]
    with db_session() as conn:
        get_company_or_404(conn, cid)
        _is_deposit_tx(conn, cid, tx_id)
        ts = now_str()
        row = conn.execute("SELECT * FROM deposit_meta WHERE company_id=? AND tx_id=?", (cid, tx_id)).fetchone()
        if row:
            conn.execute("UPDATE deposit_meta SET project_name=?, updated_at=? WHERE id=?", (project_name, ts, row["id"]))
        else:
            conn.execute(
                "INSERT INTO deposit_meta(company_id, tx_id, project_name, refund_mode, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                (cid, tx_id, project_name, "auto", ts, ts),
            )
    return jsonify(ok=True, tx_id=tx_id, project_name=project_name)


@bp.get("/api/deposits/flows/search")
def api_deposit_flows_search():
    """查询流水（收入流水）用于勾选确认某笔保证金的退回记录。"""
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    tx_id = query_int("tx_id")
    date_from, date_to = range_args()
    q = clean_text(request.args.get("q"))
    min_amt = round(to_float(request.args.get("min_amount")), 2)
    max_amt = round(to_float(request.args.get("max_amount")), 2)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        data = _deposit_data(conn, cid, "", "", "")
        usage = {}
        for dep in data["deposits"]:
            for rf in dep["refunds"]:
                usage[int(rf["flow_id"])] = {
                    "tx_id": dep["id"], "deposit_date": dep["date"], "deposit_amount": dep["amount"],
                    "deposit_counterparty": dep["counterparty"], "auto": dep["refund_mode"] == "auto",
                }
        sql = (
            "SELECT t.*, a.bank_name, a.account_name FROM transactions t "
            "JOIN bank_accounts a ON a.id=t.account_id WHERE t.company_id=? AND t.income > 0"
        )
        args = [cid]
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
            sql += " AND t.income >= ?"
            args.append(min_amt)
        if max_amt > 0:
            sql += " AND t.income <= ?"
            args.append(max_amt)
        sql += " ORDER BY t.date DESC, t.id DESC LIMIT 300"
        rows = []
        for r in conn.execute(sql, args).fetchall():
            d = dict(r)
            d["account_label"] = f"{d.get('bank_name') or ''} · {d.get('account_name') or ''}".strip(" ·")
            u = usage.get(int(d["id"]))
            d["used_tx_id"] = u["tx_id"] if u else None
            d["used_label"] = f"{u['deposit_date']} {u['deposit_counterparty']} ¥{u['deposit_amount']:.2f}" if u else ""
            d["selected_this"] = bool(u and tx_id and int(u["tx_id"]) == int(tx_id))
            d["used_other"] = bool(u and not d["selected_this"])
            rows.append(d)
    return jsonify(ok=True, flows=rows, count=len(rows))


@bp.post("/api/deposits/refunds")
def api_deposit_refunds():
    """保存某笔保证金的退回记录（手动勾选确认）或恢复自动匹配。body: {company_id, tx_id, mode, flow_ids}"""
    data = body()
    cid = int(data.get("company_id") or 0)
    tx_id = int(data.get("tx_id") or 0)
    mode = clean_text(data.get("mode") or "manual").lower()
    if mode not in ("manual", "auto"):
        raise ValueError("退回记录维护方式无效")
    with db_session() as conn:
        get_company_or_404(conn, cid)
        _is_deposit_tx(conn, cid, tx_id)
        ts = now_str()
        meta_row = conn.execute("SELECT * FROM deposit_meta WHERE company_id=? AND tx_id=?", (cid, tx_id)).fetchone()
        if mode == "auto":
            conn.execute("DELETE FROM deposit_refunds WHERE company_id=? AND deposit_tx_id=?", (cid, tx_id))
            if meta_row:
                conn.execute("UPDATE deposit_meta SET refund_mode='auto', updated_at=? WHERE id=?", (ts, meta_row["id"]))
            else:
                conn.execute(
                    "INSERT INTO deposit_meta(company_id, tx_id, project_name, refund_mode, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                    (cid, tx_id, "", "auto", ts, ts),
                )
            return jsonify(ok=True, mode="auto", count=0)
        try:
            flow_ids = sorted({int(x) for x in (data.get("flow_ids") or [])})
        except (TypeError, ValueError):
            raise ValueError("流水编号无效")
        # 已经被其他保证金占用的流水（自动匹配或手动确认）不能重复确认为本笔保证金的退回记录
        eff = _deposit_data(conn, cid, "", "", "")
        used_other = {}
        for dep in eff["deposits"]:
            if int(dep["id"]) == tx_id:
                continue
            for rf in dep["refunds"]:
                used_other[int(rf["flow_id"])] = dep
        for fid in flow_ids:
            flow = conn.execute("SELECT * FROM transactions WHERE id=? AND company_id=?", (fid, cid)).fetchone()
            if not flow:
                raise ValueError(f"流水 #{fid} 不存在")
            if float(flow["income"] or 0) <= 0.004:
                raise ValueError(f"流水 {flow['date']}（{flow['counterparty']}）不是收入流水，不能作为退回记录")
            other = conn.execute(
                "SELECT deposit_tx_id FROM deposit_refunds WHERE flow_id=? AND deposit_tx_id<>?", (fid, tx_id)
            ).fetchone()
            if other:
                raise ValueError(
                    f"流水 {flow['date']}（{flow['counterparty']}，¥{float(flow['income']):.2f}）已确认为其他保证金的退回记录，不能重复关联"
                )
            dep_used = used_other.get(fid)
            if dep_used:
                raise ValueError(
                    f"流水 {flow['date']}（{flow['counterparty']}，¥{float(flow['income']):.2f}）已作为保证金 {dep_used['date']}（{dep_used['counterparty']}，¥{dep_used['amount']:.2f}）的退回记录，不能重复关联"
                )
        conn.execute("DELETE FROM deposit_refunds WHERE company_id=? AND deposit_tx_id=?", (cid, tx_id))
        for fid in flow_ids:
            conn.execute(
                "INSERT OR IGNORE INTO deposit_refunds(company_id, deposit_tx_id, flow_id, created_at) VALUES (?,?,?,?)",
                (cid, tx_id, fid, ts),
            )
        if meta_row:
            conn.execute("UPDATE deposit_meta SET refund_mode='manual', updated_at=? WHERE id=?", (ts, meta_row["id"]))
        else:
            conn.execute(
                "INSERT INTO deposit_meta(company_id, tx_id, project_name, refund_mode, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                (cid, tx_id, "", "manual", ts, ts),
            )
    return jsonify(ok=True, mode="manual", count=len(flow_ids))


@bp.get("/api/export/deposits")
def api_export_deposits():
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    date_from, date_to = range_args()
    q = clean_text(request.args.get("q"))
    with db_session() as conn:
        data = _deposit_data(conn, cid, date_from, date_to, q)
    period = period_label(date_from, date_to)
    status_label = {"returned": "已退回", "partial": "部分退回", "unreturned": "未退回"}
    all_rows = []
    for idx, r in enumerate(data["deposits"], start=1):
        refund_txt = "；".join(f"{x['date']} ¥{x['amount']:.2f}" for x in r["refunds"]) if r["refunds"] else ""
        all_rows.append([
            idx, r["date"], r["counterparty"], r["project_name"], r["amount"], r["refunded_amount"],
            r["pending_amount"], status_label.get(r["status"], r["status"]), refund_txt,
            "手动确认" if r["refund_mode"] == "manual" else "自动匹配", r["account_label"], r["detail"],
        ])
    pending_rows = [
        [idx, r["project_name"], r["counterparty"], r["amount"], r["pending_amount"]]
        for idx, r in enumerate(data["pending"], start=1)
    ]
    bio = xls.multi_table_workbook([
        {"sheet_name": "保证金明细", "title": "保证金统计表（全部保证金明细）",
         "headers": ["序号", "日期", "交易方名称", "项目名称", "保证金金额", "已退回金额", "待退回金额", "退回状态",
                     "退回记录（日期 / 金额）", "退回记录来源", "所属账户", "流水明细"],
         "rows": all_rows, "widths": [8, 12, 32, 22, 16, 16, 16, 10, 32, 12, 22, 32],
         "money_cols": (4, 5, 6), "date_cols": (1,), "center_cols": (0, 7, 9),
         "wrap_cols": (2, 3, 8, 10, 11),
         "subtitle": f"统计区间：{period}；来源：流水表中类型为“往来”、明细含“保证金”的支出流水；交易方名称相同且金额相同的收入流水自动归为退回记录"},
        {"sheet_name": "未退回保证金", "title": "未退回保证金明细",
         "headers": ["序号", "项目名称", "交易方名称", "保证金金额", "待退回金额"],
         "rows": pending_rows, "widths": [8, 28, 36, 18, 18],
         "money_cols": (3, 4), "center_cols": (0,), "wrap_cols": (1, 2),
         "subtitle": f"统计区间：{period}（保证金支出日期）；待退回金额 = 保证金金额 − 已退回金额"},
    ])
    return xlsx_response(bio, f"保证金查询_{period_suffix(date_from, date_to)}.xlsx")


# ===========================================================================
# 模块 02：报销登记
# ===========================================================================

REIMB_COLS = ["id", "date", "payee", "amount", "project_code", "project_name", "content", "type", "pay_method", "pay_date", "note", "source"]


def _reimb_where(args, ignore=()):
    """构造报销查询条件。ignore 可传入 'project' / 'type' / 'q' 以忽略某个筛选（用于按项目汇总时不受项目筛选影响）。"""
    where, params = [], []
    cid = query_int("company_id")
    if cid:
        where.append("company_id = ?")
        params.append(cid)
    df = parse_date(args.get("date_from") or "")
    dt = parse_date(args.get("date_to") or "")
    if df and dt and df > dt:
        raise ValueError("开始日期不能晚于结束日期")
    stat = "COALESCE(NULLIF(pay_date,''), date)"
    if df:
        where.append(f"{stat} >= ?")
        params.append(df)
    if dt:
        where.append(f"{stat} <= ?")
        params.append(dt)
    q = clean_text(args.get("q"))
    if q and "q" not in ignore:
        like = f"%{q}%"
        where.append("(payee LIKE ? OR content LIKE ? OR project_code LIKE ? OR project_name LIKE ? OR note LIKE ? OR pay_method LIKE ?)")
        params.extend([like] * 6)
    typ = clean_text(args.get("type"))
    if typ and "type" not in ignore:
        where.append("type = ?")
        params.append(typ)
    proj = clean_text(args.get("project"))
    if proj and "project" not in ignore:
        if proj in ("__none__", "__unassigned__", "无", "未关联"):
            where.append("(project_code IS NULL OR TRIM(project_code) = '')")
        else:
            where.append("UPPER(TRIM(project_code)) = ?")
            params.append(proj.upper())
    return ((" WHERE " + " AND ".join(where)) if where else ""), params


def _reimb_rows(conn, where, params):
    rows = [dict(r) for r in conn.execute(f"SELECT * FROM reimbursements{where} ORDER BY COALESCE(NULLIF(pay_date,''), date) DESC, id DESC", params).fetchall()]
    for r in rows:
        r["stat_date"] = r["pay_date"] or r["date"]
    return rows


def _reimb_project_summary(conn, cid, args):
    """按项目编码汇总报销费用（忽略 project 筛选，保留日期/类型/关键字条件）。"""
    where, params = _reimb_where(args, ignore=("project",))
    rows = _reimb_rows(conn, where, params)
    lib = {}
    for p in conn.execute("SELECT code, name FROM projects").fetchall():
        lib[(p["code"] or "").strip().upper()] = p["name"] or ""
    groups = {}
    unassigned = {"count": 0, "amount": 0.0}
    for r in rows:
        code = (r["project_code"] or "").strip()
        amt = float(r["amount"] or 0)
        if not code:
            unassigned["count"] += 1
            unassigned["amount"] += amt
            continue
        key = code.upper()
        g = groups.get(key)
        if not g:
            g = groups[key] = {"project_code": code, "project_name": lib.get(key) or (r["project_name"] or ""),
                               "count": 0, "amount": 0.0, "types": {}, "in_library": key in lib}
        g["count"] += 1
        g["amount"] += amt
        if not g["project_name"] and r["project_name"]:
            g["project_name"] = r["project_name"]
        t = g["types"].setdefault(r["type"] or "未分类", {"type": r["type"] or "未分类", "count": 0, "amount": 0.0})
        t["count"] += 1
        t["amount"] += amt
    out = []
    for g in groups.values():
        g["amount"] = _r2(g["amount"])
        g["types"] = sorted(({**t, "amount": _r2(t["amount"])} for t in g["types"].values()),
                            key=lambda x: -x["amount"])
        g["pct"] = 0.0
        out.append(g)
    out.sort(key=lambda x: (-x["amount"], x["project_code"]))
    total_amt = sum(g["amount"] for g in out) + _r2(unassigned["amount"])
    for g in out:
        g["pct"] = round(g["amount"] / total_amt, 4) if total_amt else 0.0
    unassigned["amount"] = _r2(unassigned["amount"])
    unassigned["pct"] = round(unassigned["amount"] / total_amt, 4) if total_amt else 0.0
    return {"projects": out, "unassigned": unassigned, "total_amount": _r2(total_amt),
            "project_count": len(out)}


@bp.get("/api/reimburse")
def api_reimburse():
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    where, params = _reimb_where(request.args)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        rows = _reimb_rows(conn, where, params)
        types = fee_types(conn, cid)
        psum = _reimb_project_summary(conn, cid, request.args)
    summary = {"count": len(rows), "amount": _r2(sum(r["amount"] for r in rows))}
    return jsonify(ok=True, reimbursements=rows, summary=summary, fee_types=types,
                   project_summary=psum, project=clean_text(request.args.get("project")) or "")


def _reimb_payload(conn, cid, data, existing=None):
    def pick(key, default=None):
        return data.get(key) if key in data else (existing[key] if existing is not None else default)

    d = parse_date(pick("date", ""))
    if not d:
        raise ValueError("请选择报销日期")
    payee = clean_text(pick("payee", ""))
    if not payee:
        raise ValueError("请填写支付对象")
    amount = round(to_float(pick("amount", 0)), 2)
    if amount <= 0:
        raise ValueError("支付金额必须大于 0")
    code = clean_text(pick("project_code", ""))
    name = clean_text(pick("project_name", ""))
    if code:
        proj = project_lookup(conn, cid, code)
        if proj:
            name = proj["name"]
    typ = clean_text(pick("type", ""))
    tm = {t["name"]: t for t in fee_types(conn, cid)}
    if not typ or typ not in tm:
        raise ValueError("请选择有效的费用类型")
    if tm[typ]["direction"] != "expense":
        raise ValueError("报销类型必须是费用类类型（如办公用费、员工福利费、材料费等）")
    pay_raw = pick("pay_date", "")
    pay_date = ""
    if pay_raw:
        pay_date = parse_date(pay_raw)
        if not pay_date:
            raise ValueError("支付日期格式无效")
    return {
        "date": d, "payee": payee[:100], "amount": amount, "project_code": code[:60], "project_name": name[:200],
        "content": clean_text(pick("content", ""))[:500], "type": typ, "pay_method": clean_text(pick("pay_method", ""))[:100],
        "pay_date": pay_date, "note": clean_text(pick("note", ""))[:300],
    }


@bp.post("/api/reimburse")
def api_reimburse_create():
    data = body()
    cid = int(data.get("company_id") or 0)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        p = _reimb_payload(conn, cid, data)
        ts = now_str()
        cur = conn.execute(
            """INSERT INTO reimbursements(company_id, date, payee, amount, project_code, project_name, content, type, pay_method, pay_date, note, source, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,'manual',?,?)""",
            (cid, p["date"], p["payee"], p["amount"], p["project_code"], p["project_name"], p["content"], p["type"],
             p["pay_method"], p["pay_date"], p["note"], ts, ts),
        )
        row = dict(conn.execute("SELECT * FROM reimbursements WHERE id=?", (cur.lastrowid,)).fetchone())
        row["stat_date"] = row["pay_date"] or row["date"]
        log_operation(
            conn, "reimburse", "manual", cid,
            f"新增报销 {p['payee']} ¥{p['amount']:.2f}",
            " ".join(x for x in (p["project_code"], p["project_name"], p["content"]) if x),
            [row["id"]],
        )
    return jsonify(ok=True, reimbursement=row)


@bp.put("/api/reimburse/<int:rid>")
def api_reimburse_update(rid):
    data = body()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM reimbursements WHERE id=?", (rid,)).fetchone()
        if not row:
            raise ValueError("报销记录不存在")
        existing = dict(row)
        cid = existing["company_id"]
        p = _reimb_payload(conn, cid, data, existing)
        conn.execute(
            """UPDATE reimbursements SET date=?, payee=?, amount=?, project_code=?, project_name=?, content=?, type=?, pay_method=?, pay_date=?, note=?, updated_at=? WHERE id=?""",
            (p["date"], p["payee"], p["amount"], p["project_code"], p["project_name"], p["content"], p["type"],
             p["pay_method"], p["pay_date"], p["note"], now_str(), rid),
        )
        row = dict(conn.execute("SELECT * FROM reimbursements WHERE id=?", (rid,)).fetchone())
        row["stat_date"] = row["pay_date"] or row["date"]
    return jsonify(ok=True, reimbursement=row)


@bp.delete("/api/reimburse/<int:rid>")
def api_reimburse_delete(rid):
    with db_session() as conn:
        conn.execute("DELETE FROM reimbursements WHERE id=?", (rid,))
    return jsonify(ok=True)


@bp.post("/api/reimburse/batch-delete")
def api_reimburse_batch_delete():
    """批量删除报销记录；删除后汇总查询统计按剩余记录重新计算。"""
    data = body()
    cid = int(data.get("company_id") or 0)
    try:
        ids = sorted({int(x) for x in (data.get("ids") or [])})
    except (TypeError, ValueError):
        raise ValueError("报销记录编号无效")
    if not ids:
        raise ValueError("请先勾选要删除的报销记录")
    deleted = 0
    with db_session() as conn:
        get_company_or_404(conn, cid)
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            ph = ",".join("?" for _ in chunk)
            cur = conn.execute(f"DELETE FROM reimbursements WHERE company_id=? AND id IN ({ph})", [cid] + chunk)
            if cur.rowcount and cur.rowcount > 0:
                deleted += cur.rowcount
    if deleted <= 0:
        raise ValueError("所选报销记录不存在或已被删除")
    return jsonify(ok=True, deleted=deleted)


@bp.post("/api/reimburse/import/preview")
def api_reimburse_import_preview():
    f = request.files.get("file")
    if not f or not f.filename:
        raise ValueError("请选择包含报销登记表的工作簿")
    parsed = parse_reimburse_workbook(f.filename, f.read())
    cid = int(request.form.get("company_id") or 0)
    with db_session() as conn:
        types = fee_types(conn, cid) if cid else []
        projects = {}
        if cid:
            # 项目编码库全公司共用
            projects = {p["code"]: p["name"] for p in conn.execute("SELECT code, name FROM projects").fetchall()}
    expense_names = {t["name"] for t in types if t["direction"] == "expense"}
    for sh in parsed["sheets"]:
        sh["invalid_types"] = sorted({r["type"] for r in sh["rows"] if r["type"] not in expense_names})
        sh["suggested_sheet"] = ("报销" in (sh["name"] or "")) or ("报销" in (sh["title"] or ""))
    return jsonify(ok=True, **parsed, filename=f.filename)


@bp.post("/api/reimburse/import/commit")
def api_reimburse_import_commit():
    data = body()
    cid = int(data.get("company_id") or 0)
    rows = data.get("rows") or []
    if not rows:
        raise ValueError("没有可导入的报销记录")
    inserted = skipped = invalid = 0
    errors = []
    inserted_ids = []
    with db_session() as conn:
        get_company_or_404(conn, cid)
        # 项目编码库全公司共用
        projects = {p["code"]: p["name"] for p in conn.execute("SELECT code, name FROM projects").fetchall()}
        existing = set()
        for r in conn.execute("SELECT date, payee, amount, content, type, pay_date FROM reimbursements WHERE company_id=?", (cid,)).fetchall():
            existing.add((r["date"], normalize_name(r["payee"]), _r2(r["amount"]), clean_text(r["content"]), r["type"], r["pay_date"] or ""))
        ts = now_str()
        for idx, raw in enumerate(rows, start=1):
            d = parse_date(raw.get("date"))
            amount = _r2(raw.get("amount"))
            payee = clean_text(raw.get("payee"))
            if not d or amount <= 0 or not payee:
                invalid += 1
                errors.append(f"第 {idx} 行缺少日期、支付对象或金额无效")
                continue
            code = clean_text(raw.get("project_code"))
            pname = projects.get(code) or clean_text(raw.get("project_name"))
            pay_date = parse_date(raw.get("pay_date")) or ""
            content = clean_text(raw.get("content"))[:500]
            typ = clean_text(raw.get("type"))
            key = (d, normalize_name(payee), amount, content, typ, pay_date)
            if key in existing:
                skipped += 1
                continue
            existing.add(key)
            cur = conn.execute(
                """INSERT INTO reimbursements(company_id, date, payee, amount, project_code, project_name, content, type, pay_method, pay_date, note, source, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,'import',?,?)""",
                (cid, d, payee[:100], amount, code[:60], pname[:200], content, typ, clean_text(raw.get("pay_method"))[:100],
                 pay_date, clean_text(raw.get("note"))[:300], ts, ts),
            )
            inserted_ids.append(cur.lastrowid)
            inserted += 1
        if inserted_ids:
            detail = f"新增 {inserted} 条"
            if skipped:
                detail += f" · 跳过重复 {skipped} 条"
            if invalid:
                detail += f" · 无效 {invalid} 条"
            log_operation(
                conn, "reimburse", "import", cid,
                clean_text(data.get("filename")) or "导入报销数据",
                detail, inserted_ids, row_count=inserted,
            )
    return jsonify(ok=True, inserted=inserted, skipped=skipped, invalid=invalid, errors=errors[:20])


@bp.get("/api/export/reimburse")
def api_export_reimburse():
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    date_from, date_to = range_args()
    where, params = _reimb_where(request.args)
    with db_session() as conn:
        rows = _reimb_rows(conn, where, params)
    headers = ["日期", "支付对象", "支付金额", "项目编码", "项目名称", "报销内容（详细）", "类型", "支付方式", "支付日期", "备注（实际发生）"]
    data_rows = [[r["date"], r["payee"], r["amount"], r["project_code"], r["project_name"], r["content"], r["type"],
                  r["pay_method"], r["pay_date"], r["note"]] for r in rows]
    proj = clean_text(request.args.get("project"))
    sub = f"统计区间：{period_label(date_from, date_to)}（按支付日期，未填则按报销日期）"
    fname = f"报销登记_{period_suffix(date_from, date_to)}.xlsx"
    if proj:
        if proj in ("__none__", "__unassigned__", "无", "未关联"):
            pname = "未关联项目"
        else:
            with db_session() as conn:
                p = project_lookup(conn, cid, proj)
            pname = f"{proj} · {p['name']}" if p else proj
        sub += f" · 项目：{pname}"
        safe = pname.replace("/", "_").replace("\\", "_").replace(" ", "")[:40]
        fname = f"报销登记_{safe}_{period_suffix(date_from, date_to)}.xlsx"
    bio = xls.table_workbook("报销登记", headers, data_rows,
                             widths=[12, 14, 14, 12, 30, 40, 14, 12, 12, 24], money_cols=(2,), date_cols=(0, 8),
                             sheet_name="报销登记", subtitle=sub,
                             center_cols=(0, 3, 6, 7, 8), wrap_cols=(2, 4, 5, 9))
    return xlsx_response(bio, fname)


# ===========================================================================
# 模块 08：汇总查询统计
# ===========================================================================

def _summary_cids_arg():
    """统计公司参数：优先 company_ids（逗号分隔，可多选合计），否则兼容单公司 company_id。"""
    raw = (request.args.get("company_ids") or "").strip()
    if raw:
        ids = []
        for part in raw.replace("，", ",").split(","):
            part = part.strip()
            if not part:
                continue
            try:
                v = int(part)
            except (TypeError, ValueError):
                raise ValueError("公司参数格式不正确")
            if v not in ids:
                ids.append(v)
        if not ids:
            raise ValueError("请至少选择一家公司")
        return ids
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    return [cid]


def _summary_data(conn, cid_or_cids, date_from, date_to):
    """汇总统计。cid_or_cids 可为单个公司 id 或多个公司 id 列表：
    列 = 所选公司各自的每个银行账户（多公司按公司分组，前端/导出以公司名作分组表头）；
    “报销登记”列为所选公司报销合计。"""
    if isinstance(cid_or_cids, (int, str)):
        cids = [int(cid_or_cids)]
    else:
        cids = []
        for c in (cid_or_cids or []):
            c = int(c)
            if c not in cids:
                cids.append(c)
    if not cids:
        raise ValueError("请至少选择一家公司")
    companies = [get_company_or_404(conn, c) for c in cids]
    multi = len(cids) > 1

    # 统计列：按所选公司顺序，逐个列出该公司的每个银行账户
    cols = []
    column_groups = []
    empty_companies = []
    for c in companies:
        accounts = accounts_with_stats(conn, c["id"])
        acc_cols = []
        for a in accounts:
            col = {"id": a["id"], "label": a["label"], "kind": "account"}
            if multi:
                col["company_id"] = c["id"]
                col["company_name"] = c["name"]
            cols.append(col)
            acc_cols.append(col)
        column_groups.append({
            "company_id": c["id"], "company_name": c["name"],
            "account_ids": [a["id"] for a in acc_cols],
            "accounts": acc_cols,
        })
        if not accounts:
            empty_companies.append(c["name"])
    acc_ids = [c["id"] for c in cols]

    # 费用类型（多公司按名称合并，保留首次出现顺序）
    types = []
    seen_type = set()
    for c in cids:
        for t in fee_types(conn, c):
            if t["name"] not in seen_type:
                seen_type.add(t["name"])
                types.append(t)

    # 流水聚合（按账户）
    flow_cell = {}
    if acc_ids:
        sql = (
            "SELECT account_id AS col, type, COALESCE(SUM(income),0) AS inc, "
            "COALESCE(SUM(expense),0) AS exp, COUNT(*) AS cnt FROM transactions "
            f"WHERE account_id IN ({','.join('?' for _ in acc_ids)})"
        )
        args = list(acc_ids)
        if date_from:
            sql += " AND date >= ?"
            args.append(date_from)
        if date_to:
            sql += " AND date <= ?"
            args.append(date_to)
        sql += " GROUP BY type, col"
        for r in conn.execute(sql, args).fetchall():
            flow_cell[(r["type"], int(r["col"]))] = {"income": _r2(r["inc"]), "expense": _r2(r["exp"]), "count": int(r["cnt"])}

    # 报销聚合（按支付日期，未填取报销日期；所选公司合计）
    stat_expr = "substr(COALESCE(NULLIF(pay_date,''), date), 1, 10)"
    rb_sql = "SELECT * FROM reimbursements WHERE company_id IN (%s)" % ",".join("?" for _ in cids)
    rb_args = list(cids)
    if date_from:
        rb_sql += f" AND {stat_expr} >= ?"
        rb_args.append(date_from)
    if date_to:
        rb_sql += f" AND {stat_expr} <= ?"
        rb_args.append(date_to)
    rb_rows = [dict(r) for r in conn.execute(rb_sql, rb_args).fetchall()]
    reimb_by_type = defaultdict(float)
    reimb_count_by_type = defaultdict(int)
    for r in rb_rows:
        reimb_by_type[r["type"]] = _r2(reimb_by_type[r["type"]] + float(r["amount"] or 0))
        reimb_count_by_type[r["type"]] += 1

    # 支出分类
    expense_categories = []
    grand_acc = {aid: 0.0 for aid in acc_ids}
    grand_reimb = 0.0
    for cat in EXPENSE_CATEGORIES:
        cat_types = [t for t in types if t["category"] == cat and t["direction"] == "expense"]
        cat_rows = []
        sub_acc = {aid: 0.0 for aid in acc_ids}
        sub_reimb = 0.0
        for t in cat_types:
            accs = {aid: _r2(flow_cell.get((t["name"], aid), {}).get("expense", 0.0)) for aid in acc_ids}
            rb = _r2(reimb_by_type.get(t["name"], 0.0))
            total = _r2(sum(accs.values()) + rb)
            for aid in acc_ids:
                sub_acc[aid] = _r2(sub_acc[aid] + accs[aid])
                grand_acc[aid] = _r2(grand_acc[aid] + accs[aid])
            sub_reimb = _r2(sub_reimb + rb)
            cat_rows.append({"name": t["name"], "accounts": accs, "reimburse": rb, "total": total,
                             "flow_count": sum(flow_cell.get((t["name"], aid), {}).get("count", 0) for aid in acc_ids),
                             "reimburse_count": reimb_count_by_type.get(t["name"], 0)})
        sub_total = _r2(sum(sub_acc.values()) + sub_reimb)
        grand_reimb = _r2(grand_reimb + sub_reimb)
        expense_categories.append({"name": cat, "rows": cat_rows, "subtotal_accounts": sub_acc,
                                   "subtotal_reimburse": sub_reimb, "subtotal_total": sub_total})
    grand_total = _r2(sum(grand_acc.values()) + grand_reimb)

    # 收入分类
    inc_types = [t for t in types if t["direction"] == "income"]
    inc_acc_total = {aid: 0.0 for aid in acc_ids}
    income_rows = []
    for t in inc_types:
        accs = {aid: _r2(flow_cell.get((t["name"], aid), {}).get("income", 0.0)) for aid in acc_ids}
        total = _r2(sum(accs.values()))
        for aid in acc_ids:
            inc_acc_total[aid] = _r2(inc_acc_total[aid] + accs[aid])
        income_rows.append({"name": t["name"], "accounts": accs, "total": total,
                            "flow_count": sum(flow_cell.get((t["name"], aid), {}).get("count", 0) for aid in acc_ids)})
    income_grand = _r2(sum(inc_acc_total.values()))

    # 占比
    for cat in expense_categories:
        for row in cat["rows"]:
            row["pct"] = _pct(row["total"], grand_total)
        cat["pct"] = _pct(cat["subtotal_total"], grand_total)
    for row in income_rows:
        row["pct"] = _pct(row["total"], income_grand)

    # 资金往来（不计入收支）
    neutral_rows = []
    neutral_inc = neutral_exp = 0.0
    for t in types:
        if t["direction"] != "neutral":
            continue
        inc = _r2(sum(flow_cell.get((t["name"], aid), {}).get("income", 0.0) for aid in acc_ids))
        exp = _r2(sum(flow_cell.get((t["name"], aid), {}).get("expense", 0.0) for aid in acc_ids))
        cnt = sum(flow_cell.get((t["name"], aid), {}).get("count", 0) for aid in acc_ids)
        neutral_inc = _r2(neutral_inc + inc)
        neutral_exp = _r2(neutral_exp + exp)
        neutral_rows.append({"name": t["name"], "income": inc, "expense": exp, "count": cnt})

    # 报销未归类
    exp_type_names = {t["name"] for t in types if t["direction"] == "expense"}
    uncls = [r for r in rb_rows if r["type"] not in exp_type_names]
    unclassified = {"count": len(uncls), "amount": _r2(sum(float(r["amount"] or 0) for r in uncls)),
                    "types": sorted({r["type"] or "（空）" for r in uncls})}

    # 报销按项目分布
    proj_map = {}
    for r in rb_rows:
        code = r["project_code"] or ""
        key = code or "__none__"
        g = proj_map.setdefault(key, {"project_code": code, "project_name": r["project_name"] or ("未归属项目" if not code else "（未命名项目）"),
                                      "count": 0, "amount": 0.0, "types": defaultdict(float)})
        g["count"] += 1
        g["amount"] = _r2(g["amount"] + float(r["amount"] or 0))
        g["types"][r["type"] or "待归类"] = _r2(g["types"][r["type"] or "待归类"] + float(r["amount"] or 0))
    project_stats = []
    for g in proj_map.values():
        tops = sorted(g["types"].items(), key=lambda kv: -kv[1])[:4]
        project_stats.append({"project_code": g["project_code"], "project_name": g["project_name"], "count": g["count"],
                              "amount": g["amount"], "top_types": [{"name": k, "amount": v} for k, v in tops]})
    project_stats.sort(key=lambda x: -x["amount"])

    year = (date_from or date_to or "")[:4]
    title = f"{year}年费用收支统计" if year and (not date_from or not date_to or date_from[:4] == date_to[:4]) else "费用收支统计"
    if multi:
        title += f"（{len(cids)}家公司合计）"
    company_names = [c["name"] for c in companies]
    return {
        "title": title,
        "mode": "companies" if multi else "accounts",
        "company_id": companies[0]["id"],
        "company_name": "、".join(company_names),
        "company_names": company_names,
        "companies": [{"id": c["id"], "name": c["name"]} for c in companies],
        "company_count": len(cids),
        "account_count": len(cols),
        "empty_companies": empty_companies,
        "column_groups": column_groups,
        "accounts": cols,
        "expense_categories": expense_categories,
        "expense_total": {"accounts": grand_acc, "reimburse": grand_reimb, "total": grand_total, "pct": 1.0 if grand_total else 0.0},
        "income_rows": income_rows,
        "income_total": {"accounts": inc_acc_total, "total": income_grand, "pct": 1.0 if income_grand else 0.0},
        "net": {"accounts": {aid: _r2(inc_acc_total[aid] - grand_acc[aid]) for aid in acc_ids}, "total": _r2(income_grand - grand_total)},
        "neutral_rows": neutral_rows,
        "neutral_total": {"income": neutral_inc, "expense": neutral_exp},
        "unclassified": unclassified,
        "project_stats": project_stats,
        "flow_count": sum(v["count"] for v in flow_cell.values()),
        "reimburse_count": len(rb_rows),
        "income_type_count": len(inc_types),
    }


@bp.get("/api/summary")
def api_summary():
    cids = _summary_cids_arg()
    date_from, date_to = range_args()
    with db_session() as conn:
        data = _summary_data(conn, cids, date_from, date_to)
    return jsonify(ok=True, **data, date_from=date_from, date_to=date_to,
                   company_ids=[c["id"] for c in data["companies"]],
                   period_label=period_label(date_from, date_to))


@bp.get("/api/export/summary")
def api_export_summary():
    cids = _summary_cids_arg()
    date_from, date_to = range_args()
    label = period_label(date_from, date_to)
    with db_session() as conn:
        data = _summary_data(conn, cids, date_from, date_to)
    bio = xls.summary_workbook(data, label)
    if len(cids) > 1:
        fname = f"费用收支统计_{len(cids)}家公司合计_{period_suffix(date_from, date_to)}.xlsx"
    else:
        fname = f"费用收支统计_{period_suffix(date_from, date_to)}.xlsx"
    return xlsx_response(bio, fname)
