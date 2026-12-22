# -*- coding: utf-8 -*-
"""综合部：仓管台账（参数表 / 入库记录 / 出库记录 / 库存统计）、证书统计，以及首页部门概览。"""
import calendar
import re
from datetime import date, datetime

from flask import Blueprint, jsonify, request

from core import (
    accounts_with_stats,
    body,
    get_company_or_404,
    project_lookup,
    range_args,
    xlsx_response,
)
from db import db_session, now_str
from exports import multi_table_workbook, table_workbook
from parsers import clean_text, normalize_name, parse_date, read_tabular, to_float
from routes_attachments import attachments_by_owner, purge_owner_attachments, remove_files
from routes_approval import todos_for_home
from routes_auth import (
    MODULE_KEYS,
    PERMISSION_MODULES,
    _user_departments,
    _user_permission_levels,
    _user_permissions,
    current_user_row,
)

bp = Blueprint("general", __name__)


def _r2(v) -> float:
    return round(float(v or 0), 2)


def _text(v, n=200) -> str:
    return clean_text(v)[:n]


def _code_text(v) -> str:
    """编码类单元格：数值型（如 2100101003.0）转为整数字符串。"""
    if v is None:
        return ""
    if isinstance(v, bool):
        return ""
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if v != v:
            return ""
        if v.is_integer():
            return str(int(v))
        return str(v)
    s = clean_text(v)
    if re.fullmatch(r"-?\d+\.0+", s):
        s = s.split(".", 1)[0]
    return s


# ===========================================================================
# 综合部 · 仓管台账
# ===========================================================================

WH_ITEM_FIELDS = ["wh_code", "dept", "unit", "l4_code", "l4_name", "asset_name", "brand", "spec",
                  "category", "measure_unit", "purchase_qty", "price", "receive_date", "remark",
                  "shelf", "opening_stock", "min_stock"]


def _wh_item_payload(data, existing=None, partial=False):
    ex = existing or {}
    def pick(key, default=""):
        if key in data:
            return data.get(key)
        return ex.get(key, default)

    wh_code = _code_text(pick("wh_code"))
    if not wh_code:
        raise ValueError("请填写仓库编码")
    receive_raw = pick("receive_date")
    if isinstance(receive_raw, str) and receive_raw.strip():
        rd = parse_date(receive_raw)
        if not rd:
            raise ValueError("收货日期格式无效")
    else:
        rd = parse_date(receive_raw) if not isinstance(receive_raw, str) else ""
    return {
        "wh_code": wh_code[:60],
        "dept": _text(pick("dept"), 80),
        "unit": _text(pick("unit"), 20),
        "l4_code": _code_text(pick("l4_code"))[:60],
        "l4_name": _text(pick("l4_name"), 120),
        "asset_name": _text(pick("asset_name"), 120),
        "brand": _text(pick("brand"), 80),
        "spec": _text(pick("spec"), 120),
        "category": _text(pick("category"), 60),
        "measure_unit": _text(pick("measure_unit"), 20),
        "purchase_qty": _r2(to_float(pick("purchase_qty"))),
        "price": _r2(to_float(pick("price"))),
        "receive_date": rd,
        "remark": _text(pick("remark"), 300),
        "shelf": _text(pick("shelf"), 60),
        "opening_stock": _r2(to_float(pick("opening_stock"))),
        "min_stock": _r2(to_float(pick("min_stock"))),
    }


@bp.get("/api/warehouse/items")
def api_wh_items():
    cid = int(request.args.get("company_id") or 0)
    q = clean_text(request.args.get("q")).lower()
    with db_session() as conn:
        get_company_or_404(conn, cid)
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM wh_items WHERE company_id=? ORDER BY wh_code, id", (cid,)).fetchall()]
    if q:
        rows = [r for r in rows if q in " ".join(str(r.get(k) or "") for k in (
            "wh_code", "dept", "l4_code", "l4_name", "asset_name", "brand", "spec", "shelf", "remark")).lower()]
    return jsonify(ok=True, items=rows)


@bp.post("/api/warehouse/items")
def api_wh_item_create():
    data = body()
    cid = int(data.get("company_id") or 0)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        p = _wh_item_payload(data)
        if conn.execute("SELECT 1 FROM wh_items WHERE company_id=? AND wh_code=?", (cid, p["wh_code"])).fetchone():
            raise ValueError(f"仓库编码“{p['wh_code']}”已存在")
        ts = now_str()
        cur = conn.execute(
            f"""INSERT INTO wh_items(company_id, {', '.join(WH_ITEM_FIELDS)}, created_at, updated_at)
                VALUES (?, {', '.join('?' for _ in WH_ITEM_FIELDS)}, ?, ?)""",
            [cid] + [p[k] for k in WH_ITEM_FIELDS] + [ts, ts],
        )
        rid = cur.lastrowid
    return jsonify(ok=True, id=rid)


@bp.put("/api/warehouse/items/<int:rid>")
def api_wh_item_update(rid):
    data = body()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM wh_items WHERE id=?", (rid,)).fetchone()
        if not row:
            raise ValueError("记录不存在或已删除")
        ex = dict(row)
        p = _wh_item_payload(data, ex)
        if p["wh_code"] != ex["wh_code"]:
            if conn.execute("SELECT 1 FROM wh_items WHERE company_id=? AND wh_code=? AND id<>?",
                            (ex["company_id"], p["wh_code"], rid)).fetchone():
                raise ValueError(f"仓库编码“{p['wh_code']}”已存在")
        sets = ", ".join(f"{k}=?" for k in WH_ITEM_FIELDS)
        conn.execute(f"UPDATE wh_items SET {sets}, updated_at=? WHERE id=?",
                     [p[k] for k in WH_ITEM_FIELDS] + [now_str(), rid])
    return jsonify(ok=True)


@bp.delete("/api/warehouse/items/<int:rid>")
def api_wh_item_delete(rid):
    with db_session() as conn:
        row = conn.execute("SELECT id FROM wh_items WHERE id=?", (rid,)).fetchone()
        if not row:
            raise ValueError("记录不存在或已删除")
        conn.execute("DELETE FROM wh_items WHERE id=?", (rid,))
    return jsonify(ok=True)


@bp.post("/api/warehouse/items/batch-delete")
def api_wh_item_batch_delete():
    data = body()
    ids = _ids_from(data)
    with db_session() as conn:
        deleted = _batch_delete(conn, "wh_items", ids)
    return jsonify(ok=True, deleted=deleted)


def _ids_from(data):
    try:
        ids = sorted({int(x) for x in (data.get("ids") or [])})
    except (TypeError, ValueError):
        raise ValueError("记录编号无效")
    if not ids:
        raise ValueError("请先勾选要删除的记录")
    return ids


def _batch_delete(conn, table, ids):
    deleted = 0
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        ph = ",".join("?" for _ in chunk)
        cur = conn.execute(f"DELETE FROM {table} WHERE id IN ({ph})", chunk)
        deleted += cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
    return deleted


# ------------------------------ 入库记录 ------------------------------

def _wh_in_payload(conn, data, existing=None):
    ex = existing or {}
    def pick(key, default=""):
        if key in data:
            return data.get(key)
        return ex.get(key, default)

    date_raw = pick("date")
    date_s = parse_date(date_raw) or _text(date_raw, 20)
    if not date_s:
        raise ValueError("请填写入库日期")
    wh_code = _code_text(pick("wh_code"))
    if not wh_code:
        raise ValueError("请填写仓库编码")
    qty = _r2(to_float(pick("qty")))
    price = _r2(to_float(pick("price")))
    total_raw = pick("total")
    total = _r2(to_float(total_raw)) if str(total_raw if total_raw is not None else "").strip() != "" else _r2(qty * price)
    item = conn.execute("SELECT * FROM wh_items WHERE company_id=? AND wh_code=?",
                        (ex.get("company_id") or int(data.get("company_id") or 0), wh_code)).fetchone()
    it = dict(item) if item else {}
    return {
        "date": date_s, "wh_code": wh_code[:60], "qty": qty,
        "asset_name": _text(pick("asset_name") or it.get("asset_name"), 120),
        "brand": _text(pick("brand") or it.get("brand"), 80),
        "spec": _text(pick("spec") or it.get("spec"), 120),
        "unit": _text(pick("unit") or it.get("measure_unit") or it.get("unit"), 20),
        "price": price if price or "price" in data else _r2(to_float(it.get("price"))),
        "total": total,
        "source": _text(pick("source"), 80),
        "remark": _text(pick("remark"), 300),
    }


@bp.get("/api/warehouse/inbound")
def api_wh_inbound():
    cid = int(request.args.get("company_id") or 0)
    q = clean_text(request.args.get("q")).lower()
    date_from, date_to = range_args()
    with db_session() as conn:
        get_company_or_404(conn, cid)
        where, params = ["company_id=?"], [cid]
        if date_from:
            where.append("date >= ?")
            params.append(date_from)
        if date_to:
            where.append("date <= ?")
            params.append(date_to)
        rows = [dict(r) for r in conn.execute(
            f"SELECT * FROM wh_inbound WHERE {' AND '.join(where)} ORDER BY date DESC, id DESC", params).fetchall()]
    if q:
        rows = [r for r in rows if q in " ".join(str(r.get(k) or "") for k in (
            "wh_code", "asset_name", "brand", "spec", "source", "remark")).lower()]
    return jsonify(ok=True, items=rows)


@bp.post("/api/warehouse/inbound")
def api_wh_inbound_create():
    data = body()
    cid = int(data.get("company_id") or 0)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        data = dict(data, company_id=cid)
        p = _wh_in_payload(conn, data)
        cur = conn.execute(
            """INSERT INTO wh_inbound(company_id, date, wh_code, qty, asset_name, brand, spec, unit, price, total, source, remark, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (cid, p["date"], p["wh_code"], p["qty"], p["asset_name"], p["brand"], p["spec"], p["unit"],
             p["price"], p["total"], p["source"], p["remark"], now_str()),
        )
        rid = cur.lastrowid
    return jsonify(ok=True, id=rid)


@bp.put("/api/warehouse/inbound/<int:rid>")
def api_wh_inbound_update(rid):
    data = body()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM wh_inbound WHERE id=?", (rid,)).fetchone()
        if not row:
            raise ValueError("记录不存在或已删除")
        ex = dict(row)
        p = _wh_in_payload(conn, data, ex)
        conn.execute(
            """UPDATE wh_inbound SET date=?, wh_code=?, qty=?, asset_name=?, brand=?, spec=?, unit=?, price=?, total=?,
               source=?, remark=? WHERE id=?""",
            (p["date"], p["wh_code"], p["qty"], p["asset_name"], p["brand"], p["spec"], p["unit"], p["price"],
             p["total"], p["source"], p["remark"], rid),
        )
    return jsonify(ok=True)


@bp.delete("/api/warehouse/inbound/<int:rid>")
def api_wh_inbound_delete(rid):
    with db_session() as conn:
        if not conn.execute("SELECT id FROM wh_inbound WHERE id=?", (rid,)).fetchone():
            raise ValueError("记录不存在或已删除")
        conn.execute("DELETE FROM wh_inbound WHERE id=?", (rid,))
    return jsonify(ok=True)


@bp.post("/api/warehouse/inbound/batch-delete")
def api_wh_inbound_batch_delete():
    data = body()
    ids = _ids_from(data)
    with db_session() as conn:
        deleted = _batch_delete(conn, "wh_inbound", ids)
    return jsonify(ok=True, deleted=deleted)


# ------------------------------ 出库记录 ------------------------------

def _wh_out_payload(conn, data, existing=None):
    ex = existing or {}
    def pick(key, default=""):
        if key in data:
            return data.get(key)
        return ex.get(key, default)

    date_raw = pick("date")
    date_s = parse_date(date_raw) or _text(date_raw, 20)
    if not date_s:
        raise ValueError("请填写出库日期")
    wh_code = _code_text(pick("wh_code"))
    if not wh_code:
        raise ValueError("请填写仓库编码")
    cid = ex.get("company_id") or int(data.get("company_id") or 0)
    project_code = _code_text(pick("project_code"))[:60]
    if project_code:
        proj = project_lookup(conn, cid, project_code)
        if not proj:
            raise ValueError(f"项目编码“{project_code}”不在公司项目编码库中，请先在“项目编码库”维护或从下拉中选择")
    qty = _r2(to_float(pick("qty")))
    price = _r2(to_float(pick("price")))
    total_raw = pick("total")
    total = _r2(to_float(total_raw)) if str(total_raw if total_raw is not None else "").strip() != "" else _r2(qty * price)
    item = conn.execute("SELECT * FROM wh_items WHERE company_id=? AND wh_code=?", (cid, wh_code)).fetchone()
    it = dict(item) if item else {}
    return {
        "date": date_s, "wh_code": wh_code[:60], "qty": qty,
        "picker": _text(pick("picker"), 60),
        "asset_name": _text(pick("asset_name") or it.get("asset_name"), 120),
        "brand": _text(pick("brand") or it.get("brand"), 80),
        "spec": _text(pick("spec") or it.get("spec"), 120),
        "unit": _text(pick("unit") or it.get("measure_unit") or it.get("unit"), 20),
        "price": price if price or "price" in data else _r2(to_float(it.get("price"))),
        "total": total,
        "project_code": project_code,
        "reason": _text(pick("reason"), 200),
        "remark": _text(pick("remark"), 300),
    }


@bp.get("/api/warehouse/outbound")
def api_wh_outbound():
    cid = int(request.args.get("company_id") or 0)
    q = clean_text(request.args.get("q")).lower()
    project_code = clean_text(request.args.get("project_code"))
    date_from, date_to = range_args()
    with db_session() as conn:
        get_company_or_404(conn, cid)
        where, params = ["company_id=?"], [cid]
        if date_from:
            where.append("date >= ?")
            params.append(date_from)
        if date_to:
            where.append("date <= ?")
            params.append(date_to)
        if project_code:
            where.append("project_code LIKE ?")
            params.append(f"%{project_code}%")
        rows = [dict(r) for r in conn.execute(
            f"SELECT * FROM wh_outbound WHERE {' AND '.join(where)} ORDER BY date DESC, id DESC", params).fetchall()]
        proj_names = {r["code"]: r["name"] for r in conn.execute("SELECT code, name FROM projects").fetchall()}
    if q:
        rows = [r for r in rows if q in " ".join(str(r.get(k) or "") for k in (
            "wh_code", "asset_name", "brand", "spec", "picker", "project_code", "reason", "remark")).lower()]
    for r in rows:
        r["project_name"] = proj_names.get(r.get("project_code") or "", "")
    return jsonify(ok=True, items=rows, project_code=project_code)


@bp.post("/api/warehouse/outbound")
def api_wh_outbound_create():
    data = body()
    cid = int(data.get("company_id") or 0)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        data = dict(data, company_id=cid)
        p = _wh_out_payload(conn, data)
        cur = conn.execute(
            """INSERT INTO wh_outbound(company_id, date, wh_code, qty, picker, asset_name, brand, spec, unit, price, total,
               project_code, reason, remark, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (cid, p["date"], p["wh_code"], p["qty"], p["picker"], p["asset_name"], p["brand"], p["spec"],
             p["unit"], p["price"], p["total"], p["project_code"], p["reason"], p["remark"], now_str()),
        )
        rid = cur.lastrowid
    return jsonify(ok=True, id=rid)


@bp.put("/api/warehouse/outbound/<int:rid>")
def api_wh_outbound_update(rid):
    data = body()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM wh_outbound WHERE id=?", (rid,)).fetchone()
        if not row:
            raise ValueError("记录不存在或已删除")
        ex = dict(row)
        p = _wh_out_payload(conn, data, ex)
        conn.execute(
            """UPDATE wh_outbound SET date=?, wh_code=?, qty=?, picker=?, asset_name=?, brand=?, spec=?, unit=?, price=?,
               total=?, project_code=?, reason=?, remark=? WHERE id=?""",
            (p["date"], p["wh_code"], p["qty"], p["picker"], p["asset_name"], p["brand"], p["spec"], p["unit"],
             p["price"], p["total"], p["project_code"], p["reason"], p["remark"], rid),
        )
    return jsonify(ok=True)


@bp.delete("/api/warehouse/outbound/<int:rid>")
def api_wh_outbound_delete(rid):
    with db_session() as conn:
        if not conn.execute("SELECT id FROM wh_outbound WHERE id=?", (rid,)).fetchone():
            raise ValueError("记录不存在或已删除")
        conn.execute("DELETE FROM wh_outbound WHERE id=?", (rid,))
    return jsonify(ok=True)


@bp.post("/api/warehouse/outbound/batch-delete")
def api_wh_outbound_batch_delete():
    data = body()
    ids = _ids_from(data)
    with db_session() as conn:
        deleted = _batch_delete(conn, "wh_outbound", ids)
    return jsonify(ok=True, deleted=deleted)


# ------------------------------ 库存统计 ------------------------------

def _wh_stats_rows(conn, cid, q=""):
    items = [dict(r) for r in conn.execute(
        "SELECT * FROM wh_items WHERE company_id=? ORDER BY wh_code, id", (cid,)).fetchall()]
    in_map = {}
    for r in conn.execute(
        "SELECT wh_code, COALESCE(SUM(qty),0) AS q, MAX(asset_name) AS an FROM wh_inbound WHERE company_id=? GROUP BY wh_code",
        (cid,)).fetchall():
        in_map[r["wh_code"]] = {"qty": float(r["q"] or 0), "asset_name": r["an"] or ""}
    out_map = {}
    for r in conn.execute(
        "SELECT wh_code, COALESCE(SUM(qty),0) AS q, MAX(asset_name) AS an FROM wh_outbound WHERE company_id=? GROUP BY wh_code",
        (cid,)).fetchall():
        out_map[r["wh_code"]] = {"qty": float(r["q"] or 0), "asset_name": r["an"] or ""}
    rows = []
    seen = set()
    for it in items:
        code = it["wh_code"]
        seen.add(code)
        inq = in_map.get(code, {}).get("qty", 0.0)
        outq = out_map.get(code, {}).get("qty", 0.0)
        opening = float(it.get("opening_stock") or 0)
        stock = _r2(opening + inq - outq)
        min_stock = float(it.get("min_stock") or 0)
        rows.append({
            "wh_code": code, "l4_code": it.get("l4_code") or "", "l4_name": it.get("l4_name") or "",
            "asset_name": it.get("asset_name") or "", "brand": it.get("brand") or "",
            "spec": it.get("spec") or "", "unit": it.get("measure_unit") or it.get("unit") or "",
            "price": float(it.get("price") or 0), "opening_stock": opening,
            "inbound_qty": _r2(inq), "outbound_qty": _r2(outq), "stock": stock,
            "shelf": it.get("shelf") or "", "min_stock": min_stock,
            "low": stock < min_stock - 1e-9, "dept": it.get("dept") or "",
            "in_params": True,
        })
    # 入库/出库中出现但参数表没有的仓库编码：按流水汇总展示
    for code in sorted((set(in_map) | set(out_map)) - seen):
        if not code:
            continue
        inq = in_map.get(code, {}).get("qty", 0.0)
        outq = out_map.get(code, {}).get("qty", 0.0)
        stock = _r2(inq - outq)
        rows.append({
            "wh_code": code, "l4_code": "", "l4_name": "", "asset_name": in_map.get(code, {}).get("asset_name") or out_map.get(code, {}).get("asset_name") or "",
            "brand": "", "spec": "", "unit": "", "price": 0.0, "opening_stock": 0.0,
            "inbound_qty": _r2(inq), "outbound_qty": _r2(outq), "stock": stock,
            "shelf": "", "min_stock": 0.0, "low": stock < 0, "dept": "", "in_params": False,
        })
    ql = (q or "").lower()
    if ql:
        rows = [r for r in rows if ql in " ".join(str(r.get(k) or "") for k in (
            "wh_code", "l4_code", "l4_name", "asset_name", "brand", "spec", "shelf", "dept")).lower()]
    rows.sort(key=lambda x: (x["wh_code"], x["l4_code"]))
    return rows


@bp.get("/api/warehouse/stats")
def api_wh_stats():
    cid = int(request.args.get("company_id") or 0)
    q = clean_text(request.args.get("q"))
    with db_session() as conn:
        get_company_or_404(conn, cid)
        rows = _wh_stats_rows(conn, cid, q)
    summary = {
        "count": len(rows),
        "total_stock": _r2(sum(r["stock"] for r in rows)),
        "total_inbound": _r2(sum(r["inbound_qty"] for r in rows)),
        "total_outbound": _r2(sum(r["outbound_qty"] for r in rows)),
        "low_count": sum(1 for r in rows if r["low"]),
    }
    return jsonify(ok=True, items=rows, summary=summary)


# ------------------------------ 现有台账导入 ------------------------------

_ITEM_HDR = {
    "仓库编码": "wh_code", "所属部门": "dept", "四级单位": "unit", "四级编码": "l4_code", "四级名称": "l4_name",
    "资产名称": "asset_name", "品牌": "brand", "规格型号": "spec", "资产类别": "category",
    "单位": "measure_unit", "采购数量": "purchase_qty", "单价": "price", "收货日期": "receive_date",
    "备注": "remark", "货架编码": "shelf", "期初库存": "opening_stock", "最低库存": "min_stock",
}
_IN_HDR = {
    "入库日期": "date", "仓库编码": "wh_code", "数量": "qty", "资产名称": "asset_name", "品牌": "brand",
    "规格型号": "spec", "规格": "spec", "单位": "unit", "单价": "price", "总价": "total",
    "来源": "source", "备注": "remark",
}
_OUT_HDR = {
    "出库日期": "date", "仓库编码": "wh_code", "数量": "qty", "领料人": "picker", "资产名称": "asset_name",
    "品牌": "brand", "规格型号": "spec", "规格": "spec", "单位": "unit", "单价": "price", "总价": "total",
    "项目编码": "project_code", "出库原因": "reason", "备注": "remark",
}
_STATS_HDR = {"仓库编码": "wh_code", "期初库存": "opening_stock", "最低库存": "min_stock"}


def _norm_hdr(v):
    return re.sub(r"\s+", "", str(v or "")).replace("（", "(").replace("）", ")")


def _find_header(rows, aliases, required):
    for i, row in enumerate(rows[:15]):
        cells = [_norm_hdr(c) for c in row]
        mp = {}
        for j, c in enumerate(cells):
            key = aliases.get(c)
            if key and key not in mp:
                mp[key] = j
        if all(k in mp for k in required):
            return i, mp
    return -1, {}


def _cell(row, mp, key):
    j = mp.get(key)
    if j is None or j >= len(row):
        return ""
    return row[j]


def _parse_date_cell(v):
    return parse_date(v) or _text(v, 20)


def _parse_warehouse_workbook(fname, data):
    sheets = read_tabular(fname, data)
    out = {"items": [], "inbound": [], "outbound": [], "stats_meta": {}, "sheets": [], "skipped": []}
    for sh in sheets:
        name = sh.get("name") or ""
        rows = sh.get("rows") or []
        if "参数" in name:
            hi, mp = _find_header(rows, _ITEM_HDR, ("wh_code",))
            if hi < 0:
                out["skipped"].append({"sheet": name, "reason": "未识别到参数表表头（需包含“仓库编码”）"})
                continue
            cnt = 0
            for row in rows[hi + 1:]:
                code = _code_text(_cell(row, mp, "wh_code"))
                if not code or "合计" in code:
                    continue
                out["items"].append({
                    "wh_code": code[:60],
                    "dept": _text(_cell(row, mp, "dept"), 80),
                    "unit": _text(_cell(row, mp, "unit"), 20),
                    "l4_code": _code_text(_cell(row, mp, "l4_code"))[:60],
                    "l4_name": _text(_cell(row, mp, "l4_name"), 120),
                    "asset_name": _text(_cell(row, mp, "asset_name"), 120),
                    "brand": _text(_cell(row, mp, "brand"), 80),
                    "spec": _text(_cell(row, mp, "spec"), 120),
                    "category": _text(_cell(row, mp, "category"), 60),
                    "measure_unit": _text(_cell(row, mp, "measure_unit"), 20),
                    "purchase_qty": _r2(to_float(_cell(row, mp, "purchase_qty"))),
                    "price": _r2(to_float(_cell(row, mp, "price"))),
                    "receive_date": _parse_date_cell(_cell(row, mp, "receive_date")),
                    "remark": _text(_cell(row, mp, "remark"), 300),
                    "shelf": _text(_cell(row, mp, "shelf"), 60),
                    "opening_stock": _r2(to_float(_cell(row, mp, "opening_stock"))),
                    "min_stock": _r2(to_float(_cell(row, mp, "min_stock"))),
                })
                cnt += 1
            out["sheets"].append({"sheet": name, "kind": "参数表", "count": cnt})
        elif "入库" in name:
            hi, mp = _find_header(rows, _IN_HDR, ("wh_code", "date", "qty"))
            if hi < 0:
                out["skipped"].append({"sheet": name, "reason": "未识别到入库记录表头（需包含“入库日期、仓库编码、数量”）"})
                continue
            cnt = 0
            for row in rows[hi + 1:]:
                code = _code_text(_cell(row, mp, "wh_code"))
                if not code or "合计" in code:
                    continue
                qty = _r2(to_float(_cell(row, mp, "qty")))
                asset = _text(_cell(row, mp, "asset_name"), 120)
                if not qty and not asset:
                    continue
                price = _r2(to_float(_cell(row, mp, "price")))
                total_v = _cell(row, mp, "total")
                total = _r2(to_float(total_v)) if str(total_v if total_v is not None else "").strip() != "" else _r2(qty * price)
                out["inbound"].append({
                    "date": _parse_date_cell(_cell(row, mp, "date")), "wh_code": code[:60], "qty": qty,
                    "asset_name": asset, "brand": _text(_cell(row, mp, "brand"), 80),
                    "spec": _text(_cell(row, mp, "spec"), 120), "unit": _text(_cell(row, mp, "unit"), 20),
                    "price": price, "total": total, "source": _text(_cell(row, mp, "source"), 80),
                    "remark": _text(_cell(row, mp, "remark"), 300),
                })
                cnt += 1
            out["sheets"].append({"sheet": name, "kind": "入库记录", "count": cnt})
        elif "出库" in name and "领料查询" not in name:
            hi, mp = _find_header(rows, _OUT_HDR, ("wh_code", "date", "qty"))
            if hi < 0:
                out["skipped"].append({"sheet": name, "reason": "未识别到出库记录表头（需包含“出库日期、仓库编码、数量”）"})
                continue
            cnt = 0
            for row in rows[hi + 1:]:
                code = _code_text(_cell(row, mp, "wh_code"))
                if not code or "合计" in code:
                    continue
                qty = _r2(to_float(_cell(row, mp, "qty")))
                asset = _text(_cell(row, mp, "asset_name"), 120)
                if not qty and not asset:
                    continue
                price = _r2(to_float(_cell(row, mp, "price")))
                total_v = _cell(row, mp, "total")
                total = _r2(to_float(total_v)) if str(total_v if total_v is not None else "").strip() != "" else _r2(qty * price)
                out["outbound"].append({
                    "date": _parse_date_cell(_cell(row, mp, "date")), "wh_code": code[:60], "qty": qty,
                    "picker": _text(_cell(row, mp, "picker"), 60), "asset_name": asset,
                    "brand": _text(_cell(row, mp, "brand"), 80), "spec": _text(_cell(row, mp, "spec"), 120),
                    "unit": _text(_cell(row, mp, "unit"), 20), "price": price, "total": total,
                    "project_code": _code_text(_cell(row, mp, "project_code"))[:60],
                    "reason": _text(_cell(row, mp, "reason"), 200), "remark": _text(_cell(row, mp, "remark"), 300),
                })
                cnt += 1
            out["sheets"].append({"sheet": name, "kind": "出库记录", "count": cnt})
        elif "库存" in name and "统计" in name:
            hi, mp = _find_header(rows, _STATS_HDR, ("wh_code",))
            if hi < 0:
                continue
            cnt = 0
            for row in rows[hi + 1:]:
                code = _code_text(_cell(row, mp, "wh_code"))
                if not code:
                    continue
                out["stats_meta"][code] = {
                    "opening_stock": _r2(to_float(_cell(row, mp, "opening_stock"))),
                    "min_stock": _r2(to_float(_cell(row, mp, "min_stock"))),
                }
                cnt += 1
            out["sheets"].append({"sheet": name, "kind": "库存统计（用于读取期初库存/最低库存）", "count": cnt})
        else:
            out["skipped"].append({"sheet": name, "reason": "非仓管台账工作表，已忽略"})
    # 把库存统计里的期初库存/最低库存补充到参数表
    for it in out["items"]:
        sm = out["stats_meta"].get(it["wh_code"])
        if sm:
            it["opening_stock"] = sm["opening_stock"]
            it["min_stock"] = sm["min_stock"]
    # 参数表内按仓库编码去重（保留第一条）
    uniq, seen = [], set()
    for it in out["items"]:
        if it["wh_code"] in seen:
            continue
        seen.add(it["wh_code"])
        uniq.append(it)
    out["items"] = uniq
    return out


@bp.post("/api/warehouse/import/preview")
def api_wh_import_preview():
    f = request.files.get("file")
    if not f or not f.filename:
        raise ValueError("请选择仓管台账 Excel 文件")
    data = f.read()
    parsed = _parse_warehouse_workbook(f.filename, data)
    return jsonify(
        ok=True,
        filename=f.filename,
        counts={"items": len(parsed["items"]), "inbound": len(parsed["inbound"]), "outbound": len(parsed["outbound"])},
        sheets=parsed["sheets"],
        skipped_sheets=parsed["skipped"],
        sample={
            "items": parsed["items"][:5],
            "inbound": parsed["inbound"][:5],
            "outbound": parsed["outbound"][:5],
        },
    )


@bp.post("/api/warehouse/import/commit")
def api_wh_import_commit():
    cid = int(request.form.get("company_id") or 0)
    mode = (request.form.get("mode") or "replace").strip()
    f = request.files.get("file")
    if not f or not f.filename:
        raise ValueError("请选择仓管台账 Excel 文件")
    data = f.read()
    parsed = _parse_warehouse_workbook(f.filename, data)
    if not (parsed["items"] or parsed["inbound"] or parsed["outbound"]):
        raise ValueError("未在文件中识别到参数表 / 入库记录 / 出库记录数据，请检查表格格式")
    ts = now_str()
    with db_session() as conn:
        get_company_or_404(conn, cid)
        if mode == "replace":
            conn.execute("DELETE FROM wh_items WHERE company_id=?", (cid,))
            conn.execute("DELETE FROM wh_inbound WHERE company_id=?", (cid,))
            conn.execute("DELETE FROM wh_outbound WHERE company_id=?", (cid,))
        for p in parsed["items"]:
            ex = conn.execute("SELECT id FROM wh_items WHERE company_id=? AND wh_code=?", (cid, p["wh_code"])).fetchone()
            vals = [p[k] for k in WH_ITEM_FIELDS]
            if ex:
                sets = ", ".join(f"{k}=?" for k in WH_ITEM_FIELDS)
                conn.execute(f"UPDATE wh_items SET {sets}, updated_at=? WHERE id=?", vals + [ts, ex["id"]])
            else:
                conn.execute(
                    f"""INSERT INTO wh_items(company_id, {', '.join(WH_ITEM_FIELDS)}, created_at, updated_at)
                        VALUES (?, {', '.join('?' for _ in WH_ITEM_FIELDS)}, ?, ?)""",
                    [cid] + vals + [ts, ts],
                )
        for p in parsed["inbound"]:
            conn.execute(
                """INSERT INTO wh_inbound(company_id, date, wh_code, qty, asset_name, brand, spec, unit, price, total, source, remark, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (cid, p["date"], p["wh_code"], p["qty"], p["asset_name"], p["brand"], p["spec"], p["unit"],
                 p["price"], p["total"], p["source"], p["remark"], ts),
            )
        for p in parsed["outbound"]:
            conn.execute(
                """INSERT INTO wh_outbound(company_id, date, wh_code, qty, picker, asset_name, brand, spec, unit, price,
                   total, project_code, reason, remark, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (cid, p["date"], p["wh_code"], p["qty"], p["picker"], p["asset_name"], p["brand"], p["spec"],
                 p["unit"], p["price"], p["total"], p["project_code"], p["reason"], p["remark"], ts),
            )
    return jsonify(ok=True, mode=mode, items=len(parsed["items"]), inbound=len(parsed["inbound"]),
                   outbound=len(parsed["outbound"]))


# ------------------------------ 仓管导出 ------------------------------

@bp.get("/api/export/warehouse/items")
def api_wh_export_items():
    cid = int(request.args.get("company_id") or 0)
    q = clean_text(request.args.get("q")).lower()
    with db_session() as conn:
        get_company_or_404(conn, cid)
        rows = [dict(r) for r in conn.execute("SELECT * FROM wh_items WHERE company_id=? ORDER BY wh_code, id", (cid,)).fetchall()]
    if q:
        rows = [r for r in rows if q in " ".join(str(r.get(k) or "") for k in (
            "wh_code", "dept", "l4_code", "l4_name", "asset_name", "brand", "spec", "shelf", "remark")).lower()]
    headers = ["仓库编码", "所属部门", "四级单位", "四级编码", "四级名称", "资产名称", "品牌", "规格型号", "资产类别",
               "单位", "采购数量", "单价", "收货日期", "货架编码", "期初库存", "最低库存", "备注"]
    out_rows = [[r["wh_code"], r["dept"], r["unit"], r["l4_code"], r["l4_name"], r["asset_name"], r["brand"],
                 r["spec"], r["category"], r["measure_unit"], r["purchase_qty"], r["price"], r["receive_date"],
                 r["shelf"], r["opening_stock"], r["min_stock"], r["remark"]] for r in rows]
    bio = table_workbook("仓管台账 · 参数表", headers, out_rows,
                         widths=[11, 12, 9, 13, 16, 18, 10, 14, 10, 7, 9, 10, 12, 9, 9, 9, 20],
                         money_cols=(11, 15, 16), date_cols=(12,), center_cols=(0, 2, 3, 8, 9, 13, 14),
                         sheet_name="参数表")
    return xlsx_response(bio, "仓管台账_参数表.xlsx")


@bp.get("/api/export/warehouse/inbound")
def api_wh_export_inbound():
    cid = int(request.args.get("company_id") or 0)
    q = clean_text(request.args.get("q")).lower()
    date_from, date_to = range_args()
    with db_session() as conn:
        get_company_or_404(conn, cid)
        where, params = ["company_id=?"], [cid]
        if date_from:
            where.append("date >= ?")
            params.append(date_from)
        if date_to:
            where.append("date <= ?")
            params.append(date_to)
        rows = [dict(r) for r in conn.execute(
            f"SELECT * FROM wh_inbound WHERE {' AND '.join(where)} ORDER BY date ASC, id ASC", params).fetchall()]
    if q:
        rows = [r for r in rows if q in " ".join(str(r.get(k) or "") for k in (
            "wh_code", "asset_name", "brand", "spec", "source", "remark")).lower()]
    headers = ["入库日期", "仓库编码", "数量", "资产名称", "品牌", "规格型号", "单位", "单价", "总价", "来源", "备注"]
    out_rows = [[r["date"], r["wh_code"], r["qty"], r["asset_name"], r["brand"], r["spec"], r["unit"],
                 r["price"], r["total"], r["source"], r["remark"]] for r in rows]
    bio = table_workbook("仓管台账 · 入库记录", headers, out_rows,
                         widths=[12, 11, 9, 18, 10, 14, 7, 10, 11, 10, 20],
                         money_cols=(2, 7, 8), date_cols=(0,), center_cols=(1, 6), sheet_name="入库记录")
    return xlsx_response(bio, "仓管台账_入库记录.xlsx")


@bp.get("/api/export/warehouse/outbound")
def api_wh_export_outbound():
    cid = int(request.args.get("company_id") or 0)
    q = clean_text(request.args.get("q")).lower()
    project_code = clean_text(request.args.get("project_code"))
    date_from, date_to = range_args()
    with db_session() as conn:
        get_company_or_404(conn, cid)
        where, params = ["company_id=?"], [cid]
        if date_from:
            where.append("date >= ?")
            params.append(date_from)
        if date_to:
            where.append("date <= ?")
            params.append(date_to)
        if project_code:
            where.append("project_code LIKE ?")
            params.append(f"%{project_code}%")
        rows = [dict(r) for r in conn.execute(
            f"SELECT * FROM wh_outbound WHERE {' AND '.join(where)} ORDER BY date ASC, id ASC", params).fetchall()]
        proj_names = {r["code"]: r["name"] for r in conn.execute("SELECT code, name FROM projects").fetchall()}
    if q:
        rows = [r for r in rows if q in " ".join(str(r.get(k) or "") for k in (
            "wh_code", "asset_name", "brand", "spec", "picker", "project_code", "reason", "remark")).lower()]
    headers = ["出库日期", "仓库编码", "数量", "领料人", "资产名称", "品牌", "规格型号", "单位", "单价", "总价",
               "项目编码", "项目名称", "出库原因", "备注"]
    out_rows = [[r["date"], r["wh_code"], r["qty"], r["picker"], r["asset_name"], r["brand"], r["spec"],
                 r["unit"], r["price"], r["total"], r["project_code"], proj_names.get(r["project_code"] or "", ""),
                 r["reason"], r["remark"]] for r in rows]
    bio = table_workbook(
        "仓管台账 · 出库记录", headers, out_rows,
        widths=[12, 11, 8, 9, 18, 10, 14, 7, 10, 11, 13, 20, 16, 20],
        money_cols=(2, 8, 9), date_cols=(0,), center_cols=(1, 3, 7, 10),
        subtitle=(f"项目编码：{project_code} · " if project_code else "") + f"共 {len(out_rows)} 条",
        sheet_name="出库记录",
    )
    suffix = f"_{project_code}" if project_code else ""
    return xlsx_response(bio, f"仓管台账_出库记录{suffix}.xlsx")


@bp.get("/api/export/warehouse/stats")
def api_wh_export_stats():
    cid = int(request.args.get("company_id") or 0)
    q = clean_text(request.args.get("q"))
    with db_session() as conn:
        get_company_or_404(conn, cid)
        rows = _wh_stats_rows(conn, cid, q)
    headers = ["仓库编码", "四级编码", "四级名称", "名称", "品牌", "规格型号", "单位", "单价", "期初库存",
               "入库数量", "出库数量", "库存数量", "货架编码", "最低库存", "是否低于最低库存"]
    out_rows = [[r["wh_code"], r["l4_code"], r["l4_name"], r["asset_name"], r["brand"], r["spec"], r["unit"],
                 r["price"], r["opening_stock"], r["inbound_qty"], r["outbound_qty"], r["stock"], r["shelf"],
                 r["min_stock"], "是" if r["low"] else "否"] for r in rows]
    bio = table_workbook("仓管台账 · 库存统计", headers, out_rows,
                         widths=[11, 13, 16, 18, 10, 14, 7, 10, 10, 10, 10, 10, 15, 9, 12],
                         money_cols=(7, 8, 9, 10, 11, 13), center_cols=(0, 1, 6, 12, 14), sheet_name="库存统计")
    return xlsx_response(bio, "仓管台账_库存统计.xlsx")


# ===========================================================================
# 综合部 · 证书统计
# ===========================================================================

PERSON_CERT_TYPES = ["建造师", "安全生产考核合格证书", "职称证书", "八大员", "特种工证书", "其他证书"]


def _shift_months(d, delta):
    y = d.year + (d.month - 1 + delta) // 12
    m = (d.month - 1 + delta) % 12 + 1
    day = min(d.day, calendar.monthrange(y, m)[1])
    return date(y, m, day)


def _parse_expiry(data, existing=None):
    ex = existing or {}
    if "long_term" in data:
        lt_raw = data.get("long_term")
        long_term = str(lt_raw).lower() in ("1", "true", "yes", "on", "长期") or lt_raw is True
    else:
        long_term = bool(ex.get("long_term"))
    raw_exp = data.get("expiry_date") if "expiry_date" in data else ex.get("expiry_date")
    exp_text = clean_text(raw_exp)
    if exp_text in ("长期", "长期有效", "永久", "无固定期限"):
        long_term = True
    if long_term:
        return 1, ""
    exp = parse_date(exp_text)
    if not exp:
        raise ValueError("请填写有效期（YYYY-MM-DD）或勾选“长期有效”")
    return 0, exp


def _cert_status(expiry_date, long_term, today=None):
    today = today or date.today()
    if long_term or not expiry_date:
        return {"state": "long", "state_label": "长期有效", "days_left": None}
    try:
        exp = datetime.strptime(expiry_date, "%Y-%m-%d").date()
    except ValueError:
        return {"state": "unknown", "state_label": "有效期格式异常", "days_left": None}
    days = (exp - today).days
    if days < 0:
        return {"state": "expired", "state_label": "已过期", "days_left": days}
    if exp <= _shift_months(today, 3):
        return {"state": "urgent", "state_label": "临期（3个月内）", "days_left": days}
    if exp <= _shift_months(today, 6):
        return {"state": "warn", "state_label": "预警（6个月内）", "days_left": days}
    return {"state": "ok", "state_label": "正常", "days_left": days}


def _person_group_key(r):
    """同一人员的归并键：优先身份证号，其次姓名。"""
    idc = re.sub(r"\s+", "", clean_text(r.get("id_card"))).upper()
    if idc:
        return "id:" + idc
    return "name:" + clean_text(r.get("name"))


def _group_person_rows(rows):
    """把人员证书按人员归并：同一人（身份证号相同，无身份证号时按姓名）只占一个序号。"""
    groups = {}
    out = []
    for r in rows:
        k = _person_group_key(r)
        g = groups.get(k)
        if g is None:
            g = {"key": k, "name": r.get("name") or "", "id_card": r.get("id_card") or "", "certs": []}
            groups[k] = g
            out.append(g)
        else:
            if not g.get("id_card") and r.get("id_card"):
                g["id_card"] = r.get("id_card")
        g["certs"].append(r)
    return out


def _cert_all(conn, cid, today=None):
    today = today or date.today()
    company_rows = [dict(r) for r in conn.execute(
        "SELECT * FROM cert_company WHERE company_id=? ORDER BY id", (cid,)).fetchall()]
    person_rows = [dict(r) for r in conn.execute(
        "SELECT * FROM cert_person WHERE company_id=? ORDER BY id", (cid,)).fetchall()]
    # 每个证书附带其扫描件列表（附件存放于 数据目录/附件/证书）
    cmap = attachments_by_owner(conn, "cert_company", [r["id"] for r in company_rows])
    pmap = attachments_by_owner(conn, "cert_person", [r["id"] for r in person_rows])
    for r in company_rows:
        r["attachments"] = cmap.get(r["id"], [])
        r["attachment_count"] = len(r["attachments"])
    for r in person_rows:
        r["attachments"] = pmap.get(r["id"], [])
        r["attachment_count"] = len(r["attachments"])
    items = []
    for r in company_rows:
        st = _cert_status(r.get("expiry_date") or "", r.get("long_term"), today)
        r.update(st)
        r["kind"] = "company"
        r["type_label"] = "公司证书"
        items.append(r)
    for r in person_rows:
        st = _cert_status(r.get("expiry_date") or "", r.get("long_term"), today)
        r.update(st)
        r["kind"] = "person"
        r["type_label"] = r.get("cert_type") or "人员证书"
        items.append(r)
    summary = {
        "company_count": len(company_rows), "person_count": len(person_rows),
        "person_people_count": len(_group_person_rows(person_rows)),
        "total_count": len(company_rows) + len(person_rows),
        "warn_count": sum(1 for x in items if x["state"] == "warn"),
        "urgent_count": sum(1 for x in items if x["state"] == "urgent"),
        "expired_count": sum(1 for x in items if x["state"] == "expired"),
        "long_count": sum(1 for x in items if x["state"] == "long"),
        "ok_count": sum(1 for x in items if x["state"] == "ok"),
    }
    urgent_items = sorted([x for x in items if x["state"] in ("urgent", "expired")],
                          key=lambda x: (x["days_left"] if x["days_left"] is not None else 0))
    warn_items = sorted([x for x in items if x["state"] == "warn"], key=lambda x: x["days_left"] or 0)
    return {"company": company_rows, "persons": person_rows, "items": items, "summary": summary,
            "urgent_items": urgent_items, "warn_items": warn_items, "types": PERSON_CERT_TYPES}


@bp.get("/api/certificates")
def api_certs():
    cid = int(request.args.get("company_id") or 0)
    q = clean_text(request.args.get("q")).lower()
    cert_type = clean_text(request.args.get("cert_type"))
    with db_session() as conn:
        get_company_or_404(conn, cid)
        data = _cert_all(conn, cid)
    company = data["company"]
    persons = data["persons"]
    if q:
        company = [r for r in company if q in " ".join(str(r.get(k) or "") for k in ("name", "cert_no", "remark")).lower()]
        persons = [r for r in persons if q in " ".join(str(r.get(k) or "") for k in ("name", "id_card", "cert_type", "cert_no", "remark")).lower()]
    if cert_type:
        persons = [r for r in persons if r.get("cert_type") == cert_type]
    return jsonify(ok=True, company=company, persons=persons,
                   person_groups=_group_person_rows(persons), summary=data["summary"],
                   urgent_items=data["urgent_items"], types=PERSON_CERT_TYPES)


@bp.get("/api/certificates/alerts")
def api_cert_alerts():
    cid = int(request.args.get("company_id") or 0)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        data = _cert_all(conn, cid)
    return jsonify(ok=True, urgent_items=data["urgent_items"], warn_items=data["warn_items"],
                   summary=data["summary"])


def _cert_company_payload(data, existing=None):
    ex = existing or {}
    name = _text(data.get("name") if "name" in data else ex.get("name"), 120)
    if not name:
        raise ValueError("请填写证书名称")
    long_term, expiry = _parse_expiry(data, ex)
    return {
        "name": name,
        "cert_no": _text(data.get("cert_no") if "cert_no" in data else ex.get("cert_no"), 120),
        "long_term": long_term, "expiry_date": expiry,
        "remark": _text(data.get("remark") if "remark" in data else ex.get("remark"), 300),
    }


def _cert_person_payload(data, existing=None):
    ex = existing or {}
    name = _text(data.get("name") if "name" in data else ex.get("name"), 60)
    if not name:
        raise ValueError("请填写姓名")
    cert_type = _text(data.get("cert_type") if "cert_type" in data else ex.get("cert_type"), 40)
    if cert_type not in PERSON_CERT_TYPES:
        raise ValueError("请选择证书类别")
    long_term, expiry = _parse_expiry(data, ex)
    return {
        "name": name,
        "id_card": _text(data.get("id_card") if "id_card" in data else ex.get("id_card"), 40),
        "cert_type": cert_type,
        "cert_no": _text(data.get("cert_no") if "cert_no" in data else ex.get("cert_no"), 120),
        "long_term": long_term, "expiry_date": expiry,
        "remark": _text(data.get("remark") if "remark" in data else ex.get("remark"), 300),
    }


@bp.post("/api/certificates/company")
def api_cert_company_create():
    data = body()
    cid = int(data.get("company_id") or 0)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        p = _cert_company_payload(data)
        ts = now_str()
        cur = conn.execute(
            """INSERT INTO cert_company(company_id, name, cert_no, long_term, expiry_date, remark, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (cid, p["name"], p["cert_no"], p["long_term"], p["expiry_date"], p["remark"], ts, ts),
        )
        rid = cur.lastrowid
    return jsonify(ok=True, id=rid)


@bp.put("/api/certificates/company/<int:rid>")
def api_cert_company_update(rid):
    data = body()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM cert_company WHERE id=?", (rid,)).fetchone()
        if not row:
            raise ValueError("证书不存在或已删除")
        p = _cert_company_payload(data, dict(row))
        conn.execute(
            "UPDATE cert_company SET name=?, cert_no=?, long_term=?, expiry_date=?, remark=?, updated_at=? WHERE id=?",
            (p["name"], p["cert_no"], p["long_term"], p["expiry_date"], p["remark"], now_str(), rid),
        )
    return jsonify(ok=True)


@bp.delete("/api/certificates/company/<int:rid>")
def api_cert_company_delete(rid):
    files = []
    with db_session() as conn:
        if not conn.execute("SELECT id FROM cert_company WHERE id=?", (rid,)).fetchone():
            raise ValueError("证书不存在或已删除")
        files = purge_owner_attachments(conn, "cert_company", [rid])
        conn.execute("DELETE FROM cert_company WHERE id=?", (rid,))
    remove_files(files)
    return jsonify(ok=True)


@bp.post("/api/certificates/company/batch-delete")
def api_cert_company_batch_delete():
    data = body()
    ids = _ids_from(data)
    files = []
    with db_session() as conn:
        files = purge_owner_attachments(conn, "cert_company", ids)
        deleted = _batch_delete(conn, "cert_company", ids)
    remove_files(files)
    return jsonify(ok=True, deleted=deleted)


@bp.post("/api/certificates/person")
def api_cert_person_create():
    data = body()
    cid = int(data.get("company_id") or 0)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        p = _cert_person_payload(data)
        ts = now_str()
        cur = conn.execute(
            """INSERT INTO cert_person(company_id, name, id_card, cert_type, cert_no, long_term, expiry_date, remark, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (cid, p["name"], p["id_card"], p["cert_type"], p["cert_no"], p["long_term"], p["expiry_date"],
             p["remark"], ts, ts),
        )
        rid = cur.lastrowid
    return jsonify(ok=True, id=rid)


@bp.post("/api/certificates/person/batch-create")
def api_cert_person_batch_create():
    """同一人一次录入多本证书：姓名/身份证号共用，certs 为证书列表。"""
    data = body()
    cid = int(data.get("company_id") or 0)
    name = _text(data.get("name"), 60)
    if not name:
        raise ValueError("请填写姓名")
    id_card = _text(data.get("id_card"), 40)
    certs = data.get("certs")
    if not isinstance(certs, list) or not certs:
        raise ValueError("请至少填写一本证书")
    if len(certs) > 30:
        raise ValueError("一次最多录入 30 本证书")
    with db_session() as conn:
        get_company_or_404(conn, cid)
        payloads = []
        for i, c in enumerate(certs, start=1):
            if not isinstance(c, dict):
                raise ValueError(f"第 {i} 本证书记录格式不正确")
            raw = {
                "name": name, "id_card": id_card,
                "cert_type": c.get("cert_type"),
                "cert_no": c.get("cert_no"),
                "long_term": c.get("long_term"),
                "expiry_date": c.get("expiry_date"),
                "remark": c.get("remark"),
            }
            try:
                payloads.append(_cert_person_payload(raw))
            except ValueError as e:
                raise ValueError(f"第 {i} 本证书：{e}")
        ts = now_str()
        ids = []
        for p in payloads:
            cur = conn.execute(
                """INSERT INTO cert_person(company_id, name, id_card, cert_type, cert_no, long_term, expiry_date, remark, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (cid, p["name"], p["id_card"], p["cert_type"], p["cert_no"], p["long_term"], p["expiry_date"],
                 p["remark"], ts, ts),
            )
            ids.append(cur.lastrowid)
    return jsonify(ok=True, ids=ids, count=len(ids))


@bp.put("/api/certificates/person/<int:rid>")
def api_cert_person_update(rid):
    data = body()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM cert_person WHERE id=?", (rid,)).fetchone()
        if not row:
            raise ValueError("证书不存在或已删除")
        p = _cert_person_payload(data, dict(row))
        conn.execute(
            """UPDATE cert_person SET name=?, id_card=?, cert_type=?, cert_no=?, long_term=?, expiry_date=?, remark=?, updated_at=?
               WHERE id=?""",
            (p["name"], p["id_card"], p["cert_type"], p["cert_no"], p["long_term"], p["expiry_date"], p["remark"],
             now_str(), rid),
        )
    return jsonify(ok=True)


@bp.delete("/api/certificates/person/<int:rid>")
def api_cert_person_delete(rid):
    files = []
    with db_session() as conn:
        if not conn.execute("SELECT id FROM cert_person WHERE id=?", (rid,)).fetchone():
            raise ValueError("证书不存在或已删除")
        files = purge_owner_attachments(conn, "cert_person", [rid])
        conn.execute("DELETE FROM cert_person WHERE id=?", (rid,))
    remove_files(files)
    return jsonify(ok=True)


@bp.post("/api/certificates/person/batch-delete")
def api_cert_person_batch_delete():
    data = body()
    ids = _ids_from(data)
    files = []
    with db_session() as conn:
        files = purge_owner_attachments(conn, "cert_person", ids)
        deleted = _batch_delete(conn, "cert_person", ids)
    remove_files(files)
    return jsonify(ok=True, deleted=deleted)


# ===========================================================================
# 证书统计导出
# ===========================================================================

@bp.get("/api/export/certificates")
def api_cert_export():
    cid = int(request.args.get("company_id") or 0)
    q = clean_text(request.args.get("q")).lower()
    cert_type = clean_text(request.args.get("cert_type"))
    with db_session() as conn:
        get_company_or_404(conn, cid)
        data = _cert_all(conn, cid)
    company, persons = data["company"], data["persons"]
    if q:
        company = [r for r in company if q in " ".join(str(r.get(k) or "") for k in ("name", "cert_no", "remark")).lower()]
        persons = [r for r in persons if q in " ".join(str(r.get(k) or "") for k in ("name", "id_card", "cert_type", "cert_no", "remark")).lower()]
    if cert_type:
        persons = [r for r in persons if r.get("cert_type") == cert_type]
    comp_rows = []
    for i, r in enumerate(company, start=1):
        comp_rows.append([
            i, r.get("name") or "", r.get("cert_no") or "",
            "长期有效" if r.get("long_term") else (r.get("expiry_date") or ""),
            r.get("state_label") or "", r.get("days_left") if r.get("days_left") is not None else "",
            r.get("remark") or "",
        ])
    person_rows = []
    person_groups = _group_person_rows(persons)
    for i, g in enumerate(person_groups, start=1):
        for r in g["certs"]:
            person_rows.append([
                i, r.get("name") or "", r.get("id_card") or "", r.get("cert_type") or "",
                r.get("cert_no") or "", "长期有效" if r.get("long_term") else (r.get("expiry_date") or ""),
                r.get("state_label") or "", r.get("days_left") if r.get("days_left") is not None else "",
                r.get("remark") or "",
            ])
    bio = multi_table_workbook([
        {
            "sheet_name": "公司证书", "title": "公司证书统计", "subtitle": f"共 {len(comp_rows)} 本",
            "headers": ["序号", "证书名称", "证书编号", "有效期", "状态", "剩余天数", "备注"],
            "rows": comp_rows, "widths": [7, 26, 22, 14, 16, 10, 26],
            "date_cols": (3,), "center_cols": (0, 3, 4, 5),
        },
        {
            "sheet_name": "人员证书", "title": "人员证书统计",
            "subtitle": f"共 {len(person_rows)} 本 · {len(person_groups)} 人（同一人员多本证书合并在同一序号）",
            "headers": ["序号", "姓名", "身份证号", "证书类别", "证书编号", "有效期", "状态", "剩余天数", "备注"],
            "rows": person_rows, "widths": [7, 12, 22, 20, 22, 14, 16, 10, 24],
            "date_cols": (5,), "center_cols": (0, 1, 3, 5, 6, 7),
        },
    ])
    return xlsx_response(bio, "证书统计.xlsx")


# ===========================================================================
# 首页：部门概览
# ===========================================================================

DEPT_ORDER = [
    {"key": "finance", "name": "财务部", "desc": "项目编码 · 付款/开票/保证金申请 · 账务 · 统计与分析"},
    {"key": "purchase", "name": "工程部", "desc": "采购申请 · 收货单办理"},
    {"key": "business", "name": "业务部", "desc": "招投标一览表 · 合作项目结算"},
    {"key": "general", "name": "综合部", "desc": "仓管台账 · 证书统计"},
]


@bp.get("/api/home/overview")
def api_home_overview():
    cid = int(request.args.get("company_id") or 0)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        row = current_user_row(conn)
        if not row:
            return jsonify(ok=False, error="请先登录后再操作", need_login=True), 401
        perms = _user_permissions(conn, row)
        is_admin = row["role"] == "admin"

        # 财务部概览：账户余额合计 + 保证金待退还金额
        finance_overview = None
        if is_admin or any(k in perms for k in ("ledger", "loans", "reimburse", "projects", "invoices", "parties",
                                                 "collections", "guarantee", "summary")):
            accounts = accounts_with_stats(conn, cid)
            balance = _r2(sum(float(a.get("current_balance") or 0) for a in accounts))
            deposit_pending = 0.0
            deposit_pending_count = 0
            try:
                from routes_analysis import _deposit_data
                dep = _deposit_data(conn, cid, "", "", "")
                deposit_pending = _r2(dep["summary"].get("pending_amount"))
                deposit_pending_count = int(dep["summary"].get("pending_count") or 0)
            except Exception:
                deposit_pending = 0.0
            finance_overview = {
                "account_balance": balance,
                "account_count": len(accounts),
                "deposit_pending": deposit_pending,
                "deposit_pending_count": deposit_pending_count,
            }

        # 综合部概览：证书数量与预警
        general_overview = None
        if is_admin or "certificates" in perms:
            cert = _cert_all(conn, cid)
            s = cert["summary"]
            general_overview = {
                "cert_total": s["total_count"],
                "cert_company_count": s["company_count"],
                "cert_person_count": s["person_count"],
                "cert_warn_count": s["warn_count"],
                "cert_urgent_count": s["urgent_count"],
                "cert_expired_count": s["expired_count"],
                "urgent_items": cert["urgent_items"][:8],
                "warn_items": cert["warn_items"][:8],
            }

        # 业务部概览：招投标开标临期提醒（是否参与=是、开标日未过；剩余 ≤3 天紧急临期，4–10 天临近）
        business_overview = None
        if is_admin or "bidding" in perms:
            today = date.today()
            bid_items = []
            for r in conn.execute(
                """SELECT id, date, time, project_name, region, owner_unit, control_price
                   FROM bids WHERE company_id=? AND participated='是' AND date<>''""", (cid,)
            ).fetchall():
                d = parse_date(r["date"]) or ""
                if not d:
                    continue
                try:
                    dd = date.fromisoformat(d)
                except ValueError:
                    continue
                days = (dd - today).days
                if days < 0 or days > 10:
                    continue
                bid_items.append({
                    "id": r["id"],
                    "project_name": r["project_name"] or "",
                    "date": d,
                    "time": r["time"] or "",
                    "region": r["region"] or "",
                    "owner_unit": r["owner_unit"] or "",
                    "control_price": _r2(r["control_price"]) if r["control_price"] is not None else None,
                    "days_left": days,
                    "level": "urgent" if days <= 3 else "soon",
                })
            bid_items.sort(key=lambda x: (x["date"], x["time"] or "99:99", x["id"]))
            urgent_n = sum(1 for x in bid_items if x["level"] == "urgent")
            business_overview = {
                "urgent_count": urgent_n,
                "soon_count": len(bid_items) - urgent_n,
                "total": len(bid_items),
                "urgent_days": 3,
                "soon_days": 10,
                "items": bid_items,
            }

        # 审批待办：财务部待办（上传回单 / 发票）、工程部采购待办（申请人上传收货单）、待我审批
        todos = todos_for_home(conn, cid, row)
        user_public = {
            "id": row["id"], "username": row["username"], "role": row["role"],
            "title": (row["title"] if "title" in row.keys() else "") or "",
            "departments": _user_departments(conn, row["id"]),
            "permissions": list(MODULE_KEYS) if is_admin else perms,
            "permission_levels": _user_permission_levels(conn, row),
        }

    allowed = set(MODULE_KEYS) if is_admin else set(perms)
    departments = []
    for d in DEPT_ORDER:
        mods = [m for m in PERMISSION_MODULES if m["dept"] == d["key"] and m["key"] in allowed]
        if d["key"] == "finance":
            ov = finance_overview
            visible = is_admin or bool(mods) or finance_overview is not None
        elif d["key"] == "general":
            ov = general_overview
            visible = is_admin or bool(mods)
        elif d["key"] == "business":
            ov = business_overview
            visible = is_admin or bool(mods) or business_overview is not None
        else:
            ov = None
            visible = is_admin or bool(mods)
        if not visible and not is_admin:
            continue
        departments.append({
            "key": d["key"], "name": d["name"], "desc": d["desc"],
            "modules": mods, "overview": ov,
        })
    return jsonify(
        ok=True,
        departments=departments,
        is_admin=is_admin,
        user=user_public,
        todos=todos,
        company_id=cid,
    )
