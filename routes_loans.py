# -*- coding: utf-8 -*-
"""财务部：借账还款明细表（编号 11）。

版式对应《借账还款明细表.xlsx》，并在其后新增
「按年利率3%计算未还款金额截止今日已产生利息」一列。

计算口径：
- 结息时间/天 = 本次还款日 − 该笔还款对应借款的日期；
- 产生利息 = 还款金额 × 年利率 × 结息天数 ÷ 365；
- 利息合计、剩余借款合计按借款人合并统计（剩余 = 借款合计 − 还款合计）；
- 按年利率 3% 计算未还款金额截止今日已产生利息：按“先借先还”冲减已还款本金后，
  剩余未还本金自借款日起按年利率 3% 计至今日（天数 ÷ 365）。

借款、还款均可从流水表搜索勾选：借款选转出（支出）流水，还款选转入（收入）流水；
也支持不关联流水的手工录入。删除流水后，借款/还款记录保留原日期金额（flow_id 置空）。
"""
from datetime import date, datetime

from flask import Blueprint, jsonify, request

import exports as xls
from core import body, get_company_or_404, query_int, xlsx_response
from db import db_session, now_str
from parsers import clean_text, parse_date, to_float

bp = Blueprint("loans", __name__)

STAT_RATE = 0.03


def _iso_date(s):
    s = clean_text(s)
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def _days_between(d1: str, d2: str):
    a, b = _iso_date(d1), _iso_date(d2)
    if not a or not b:
        return None
    return (b - a).days


def _flow_map(conn, flow_ids):
    ids = sorted({int(x) for x in flow_ids if x not in (None, "", 0, "0")})
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"""SELECT t.id, t.date, t.income, t.expense, t.counterparty, t.detail, t.type,
                   a.bank_name, a.account_name, c.name AS company_name
            FROM transactions t
            LEFT JOIN bank_accounts a ON a.id = t.account_id
            LEFT JOIN companies c ON c.id = t.company_id
            WHERE t.id IN ({marks})""",
        ids,
    ).fetchall()
    out = {}
    for r in rows:
        d = dict(r)
        parts = [d.get("company_name") or "", d.get("bank_name") or "", d.get("account_name") or ""]
        d["label"] = " · ".join(p for p in parts if p)
        out[d["id"]] = d
    return out


def _build_groups(conn, cid):
    today = date.today()
    loans = [dict(r) for r in conn.execute(
        "SELECT * FROM loans WHERE company_id=? ORDER BY CASE WHEN loan_date='' THEN 1 ELSE 0 END, loan_date ASC, id ASC",
        (cid,),
    ).fetchall()]
    repayments = [dict(r) for r in conn.execute(
        "SELECT * FROM loan_repayments WHERE company_id=? ORDER BY CASE WHEN repay_date='' THEN 1 ELSE 0 END, repay_date ASC, id ASC",
        (cid,),
    ).fetchall()]
    flows = _flow_map(conn, [x.get("flow_id") for x in loans] + [x.get("flow_id") for x in repayments])
    loan_by_id = {x["id"]: x for x in loans}

    borrowers = []
    bucket = {}

    def ensure(name):
        name = name or ""
        if name not in bucket:
            bucket[name] = {"loans": [], "repayments": []}
            borrowers.append(name)
        return bucket[name]

    for l in loans:
        ensure(l["borrower"])["loans"].append(l)
    for r in repayments:
        linked = loan_by_id.get(r.get("loan_id"))
        if linked is not None and linked["borrower"] != r["borrower"]:
            r["borrower"] = linked["borrower"]
        ensure(r["borrower"])["repayments"].append(r)

    groups = []
    for name in borrowers:
        b = bucket[name]
        bl = sorted(b["loans"], key=lambda x: (x["loan_date"] or "9999-99-99", x["id"]))
        rp = sorted(b["repayments"], key=lambda x: (x["repay_date"] or "9999-99-99", x["id"]))
        events = []
        for l in bl:
            events.append((l["loan_date"] or "9999-99-99", 0, l["id"], "borrow", l))
        for r in rp:
            events.append((r["repay_date"] or "9999-99-99", 1, r["id"], "repay", r))
        events.sort(key=lambda e: (e[0], e[1], e[2]))

        rows = []
        interest_total = 0.0
        for _, _, _, kind, rec in events:
            fid = rec.get("flow_id")
            f = flows.get(fid) if fid else None
            flow_label = f["label"] if f else ""
            if kind == "borrow":
                rows.append({
                    "kind": "borrow", "id": rec["id"], "borrower": name,
                    "loan_date": rec["loan_date"] or "",
                    "loan_amount": round(float(rec["loan_amount"] or 0), 2),
                    "repay_date": "", "repay_amount": None,
                    "loan_id": None, "corr_loan_date": "", "corr_loan_amount": None,
                    "days": None, "rate": None, "interest": None,
                    "note": rec["note"] or "",
                    "flow_id": fid, "flow_label": flow_label,
                })
            else:
                corr = loan_by_id.get(rec.get("loan_id"))
                if corr is not None and corr["borrower"] != name:
                    corr = None
                if corr is None and bl:
                    picks = [x for x in bl if x["loan_date"] and rec["repay_date"] and x["loan_date"] <= rec["repay_date"]]
                    corr = picks[0] if picks else bl[0]
                days = _days_between(corr["loan_date"], rec["repay_date"]) if corr else None
                rate = rec.get("rate")
                rate = None if rate is None else round(float(rate), 6)
                amt = round(float(rec["repay_amount"] or 0), 2)
                if rate is not None and days is not None:
                    interest = round(amt * rate * days / 365.0, 2)
                else:
                    interest = 0.0
                interest_total += interest
                rows.append({
                    "kind": "repay", "id": rec["id"], "borrower": name,
                    "loan_date": "", "loan_amount": None,
                    "repay_date": rec["repay_date"] or "", "repay_amount": amt,
                    "loan_id": corr["id"] if corr else None,
                    "corr_loan_date": (corr["loan_date"] or "") if corr else "",
                    "corr_loan_amount": round(float(corr["loan_amount"] or 0), 2) if corr else None,
                    "days": days, "rate": rate, "interest": interest,
                    "note": rec["note"] or "",
                    "flow_id": fid, "flow_label": flow_label,
                })

        borrow_total = round(sum(x["loan_amount"] for x in rows if x["kind"] == "borrow"), 2)
        repay_total = round(sum(x["repay_amount"] for x in rows if x["kind"] == "repay"), 2)
        remaining_total = round(borrow_total - repay_total, 2)

        # 按年利率 3% 计算未还款金额截止今日已产生利息：先借先还冲减本金
        rem = [[x["id"], float(x["loan_amount"] or 0), x["loan_date"] or ""] for x in bl]
        pool = sum(float(x["repay_amount"] or 0) for x in rp)
        for item in rem:
            if pool <= 0:
                break
            pay = min(item[1], pool)
            item[1] -= pay
            pool -= pay
        interest3 = 0.0
        for _, left, ldate in rem:
            if left <= 1e-9 or not ldate:
                continue
            ld = _iso_date(ldate)
            if not ld:
                continue
            d = (today - ld).days
            if d > 0:
                interest3 += left * STAT_RATE * d / 365.0

        groups.append({
            "borrower": name,
            "borrow_total": borrow_total,
            "repay_total": repay_total,
            "remaining_total": remaining_total,
            "interest_total": round(interest_total, 2),
            "interest3_total": round(interest3, 2),
            "borrow_count": len(bl),
            "repay_count": len(rp),
            "rows": rows,
        })

    def _gkey(g):
        ds = [x["loan_date"] or x["repay_date"] for x in g["rows"] if (x["loan_date"] or x["repay_date"])]
        return (min(ds) if ds else "9999-99-99", g["borrower"])

    groups.sort(key=_gkey)
    for i, g in enumerate(groups, 1):
        g["seq"] = i

    totals = {
        "borrowers": len(groups),
        "borrow_total": round(sum(g["borrow_total"] for g in groups), 2),
        "repay_total": round(sum(g["repay_total"] for g in groups), 2),
        "remaining_total": round(sum(g["remaining_total"] for g in groups), 2),
        "interest_total": round(sum(g["interest_total"] for g in groups), 2),
        "interest3_total": round(sum(g["interest3_total"] for g in groups), 2),
    }
    return {"groups": groups, "totals": totals, "today": today.isoformat(), "stat_rate": STAT_RATE}


# ---------------------------------------------------------------------------
# 借款 / 还款 参数校验
# ---------------------------------------------------------------------------

def _get_flow(conn, cid, flow_id, direction):
    if flow_id in (None, "", 0, "0"):
        return None
    try:
        fid = int(flow_id)
    except (TypeError, ValueError):
        raise ValueError("所选流水无效")
    row = conn.execute(
        """SELECT t.*, a.bank_name, a.account_name, c.name AS company_name
           FROM transactions t
           LEFT JOIN bank_accounts a ON a.id = t.account_id
           LEFT JOIN companies c ON c.id = t.company_id
           WHERE t.id=? AND t.company_id=?""",
        (fid, cid),
    ).fetchone()
    if not row:
        raise ValueError("所选流水不存在或不属于当前公司")
    d = dict(row)
    col = "expense" if direction == "borrow" else "income"
    if float(d.get(col) or 0) <= 0:
        raise ValueError("所选流水不是转出（支出）记录" if direction == "borrow" else "所选流水不是转入（收入）记录")
    return d


def _pos_amount(v, label):
    if isinstance(v, bool):
        raise ValueError(f"请填写{label}")
    if v is None or (isinstance(v, str) and not v.strip()):
        raise ValueError(f"请填写{label}")
    amt = round(to_float(v), 2)
    if amt <= 0:
        raise ValueError(f"{label}必须大于 0")
    return amt


def _parse_rate(v):
    if v is None:
        return None
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return None
        if s.endswith("%"):
            try:
                r = float(s[:-1]) / 100.0
            except ValueError:
                raise ValueError("年利率格式无效")
        else:
            try:
                r = float(s)
            except ValueError:
                raise ValueError("年利率格式无效")
    else:
        r = to_float(v)
    if r < 0 or r > 1:
        raise ValueError("年利率应在 0% ~ 100% 之间")
    return round(r, 6)


def _borrow_payload(conn, cid, data, existing=None):
    def pick(key, default=""):
        if key in data:
            return data.get(key)
        return existing[key] if existing is not None else default

    flow = _get_flow(conn, cid, pick("flow_id", None), "borrow")
    borrower = clean_text(pick("borrower"))[:60]
    if not borrower:
        raise ValueError("请填写借款人")
    raw_date = clean_text(pick("loan_date"))
    if not raw_date and flow:
        raw_date = flow["date"]
    if not raw_date:
        raise ValueError("请填写借款日期")
    loan_date = parse_date(raw_date)
    if not loan_date:
        raise ValueError("借款日期格式无效，请使用 2025-12-22 形式")
    raw_amt = pick("loan_amount", None)
    if (raw_amt is None or (isinstance(raw_amt, str) and not raw_amt.strip())) and flow:
        raw_amt = flow["expense"]
    amount = _pos_amount(raw_amt, "借款金额")
    return {
        "borrower": borrower,
        "flow_id": flow["id"] if flow else None,
        "loan_date": loan_date,
        "loan_amount": amount,
        "note": clean_text(pick("note"))[:300],
    }


def _repay_payload(conn, cid, data, existing=None):
    def pick(key, default=""):
        if key in data:
            return data.get(key)
        return existing[key] if existing is not None else default

    flow = _get_flow(conn, cid, pick("flow_id", None), "repay")
    loan = None
    raw_lid = pick("loan_id", None)
    if raw_lid not in (None, "", 0, "0"):
        try:
            lid = int(raw_lid)
        except (TypeError, ValueError):
            raise ValueError("对应借款无效")
        row = conn.execute("SELECT * FROM loans WHERE id=? AND company_id=?", (lid, cid)).fetchone()
        if not row:
            raise ValueError("对应借款不存在或不属于当前公司")
        loan = dict(row)
    borrower = loan["borrower"] if loan else clean_text(pick("borrower"))[:60]
    if not borrower:
        raise ValueError("请填写借款人或选择对应借款")
    raw_date = clean_text(pick("repay_date"))
    if not raw_date and flow:
        raw_date = flow["date"]
    if not raw_date:
        raise ValueError("请填写还款日期")
    repay_date = parse_date(raw_date)
    if not repay_date:
        raise ValueError("还款日期格式无效，请使用 2025-12-22 形式")
    raw_amt = pick("repay_amount", None)
    if (raw_amt is None or (isinstance(raw_amt, str) and not raw_amt.strip())) and flow:
        raw_amt = flow["income"]
    amount = _pos_amount(raw_amt, "还款金额")
    rate = _parse_rate(pick("rate", None))
    if loan is None:
        cands = [dict(x) for x in conn.execute(
            """SELECT * FROM loans WHERE company_id=? AND borrower=?
               ORDER BY CASE WHEN loan_date='' THEN 1 ELSE 0 END, loan_date ASC, id ASC""",
            (cid, borrower),
        ).fetchall()]
        if cands:
            picks = [x for x in cands if x["loan_date"] and x["loan_date"] <= repay_date]
            loan = picks[0] if picks else cands[0]
    return {
        "borrower": loan["borrower"] if loan else borrower,
        "flow_id": flow["id"] if flow else None,
        "loan_id": loan["id"] if loan else None,
        "repay_date": repay_date,
        "repay_amount": amount,
        "rate": rate,
        "note": clean_text(pick("note"))[:300],
    }


# ---------------------------------------------------------------------------
# 查询 / 流水搜索
# ---------------------------------------------------------------------------

@bp.get("/api/loans")
def api_loans():
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    with db_session() as conn:
        get_company_or_404(conn, cid)
        data = _build_groups(conn, cid)
    return jsonify(ok=True, **data)


@bp.get("/api/loans/flows/search")
def api_loan_flows_search():
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    kind = clean_text(request.args.get("kind")) or "borrow"
    if kind not in ("borrow", "repay"):
        kind = "borrow"
    col = "expense" if kind == "borrow" else "income"
    where = ["t.company_id=?", f"t.{col} > 0"]
    params = [cid]
    df = parse_date(request.args.get("date_from") or "")
    dt = parse_date(request.args.get("date_to") or "")
    if df and dt and df > dt:
        raise ValueError("开始日期不能晚于结束日期")
    if df:
        where.append("t.date >= ?")
        params.append(df)
    if dt:
        where.append("t.date <= ?")
        params.append(dt)
    q = clean_text(request.args.get("q"))
    if q:
        like = f"%{q}%"
        where.append("(t.counterparty LIKE ? OR t.detail LIKE ? OR t.type LIKE ? OR a.bank_name LIKE ? OR a.account_name LIKE ? OR t.date LIKE ?)")
        params.extend([like] * 6)
    for key, op in (("amount_min", ">="), ("amount_max", "<=")):
        raw = request.args.get(key)
        if raw not in (None, ""):
            try:
                v = float(raw)
            except ValueError:
                continue
            where.append(f"t.{col} {op} ?")
            params.append(v)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        rows = [dict(r) for r in conn.execute(
            f"""SELECT t.id, t.date, t.counterparty, t.income, t.expense, t.detail, t.type,
                       a.bank_name, a.account_name, c.name AS company_name
                FROM transactions t
                LEFT JOIN bank_accounts a ON a.id = t.account_id
                LEFT JOIN companies c ON c.id = t.company_id
                WHERE {' AND '.join(where)}
                ORDER BY t.date DESC, t.id DESC LIMIT 300""",
            params,
        ).fetchall()]
        used = {}
        for r in conn.execute(
            "SELECT flow_id, borrower FROM loans WHERE company_id=? AND flow_id IS NOT NULL", (cid,)
        ).fetchall():
            used.setdefault(r["flow_id"], []).append(f"{r['borrower']} 借款")
        for r in conn.execute(
            "SELECT flow_id, borrower FROM loan_repayments WHERE company_id=? AND flow_id IS NOT NULL", (cid,)
        ).fetchall():
            used.setdefault(r["flow_id"], []).append(f"{r['borrower']} 还款")
        for d in rows:
            parts = [d.get("company_name") or "", d.get("bank_name") or "", d.get("account_name") or ""]
            d["account_label"] = " · ".join(p for p in parts if p)
            d["amount"] = round(float(d[col] or 0), 2)
            d["used"] = d["id"] in used
            d["used_by"] = "、".join(used.get(d["id"], []))
    return jsonify(ok=True, flows=rows, kind=kind, total=len(rows))


# ---------------------------------------------------------------------------
# 借款 CRUD
# ---------------------------------------------------------------------------

@bp.post("/api/loans/borrows")
def api_loan_borrow_create():
    data = body()
    cid = int(data.get("company_id") or 0)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        p = _borrow_payload(conn, cid, data)
        cur = conn.execute(
            "INSERT INTO loans(company_id, borrower, flow_id, loan_date, loan_amount, note, created_at) VALUES (?,?,?,?,?,?,?)",
            (cid, p["borrower"], p["flow_id"], p["loan_date"], p["loan_amount"], p["note"], now_str()),
        )
        row = dict(conn.execute("SELECT * FROM loans WHERE id=?", (cur.lastrowid,)).fetchone())
    return jsonify(ok=True, borrow=row)


@bp.put("/api/loans/borrows/<int:bid>")
def api_loan_borrow_update(bid):
    data = body()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM loans WHERE id=?", (bid,)).fetchone()
        if not row:
            raise ValueError("借款记录不存在")
        existing = dict(row)
        cid = existing["company_id"]
        p = _borrow_payload(conn, cid, data, existing)
        conn.execute(
            "UPDATE loans SET borrower=?, flow_id=?, loan_date=?, loan_amount=?, note=? WHERE id=?",
            (p["borrower"], p["flow_id"], p["loan_date"], p["loan_amount"], p["note"], bid),
        )
        if p["borrower"] != existing["borrower"]:
            conn.execute("UPDATE loan_repayments SET borrower=? WHERE loan_id=?", (p["borrower"], bid))
        row = dict(conn.execute("SELECT * FROM loans WHERE id=?", (bid,)).fetchone())
    return jsonify(ok=True, borrow=row)


@bp.delete("/api/loans/borrows/<int:bid>")
def api_loan_borrow_delete(bid):
    with db_session() as conn:
        row = conn.execute("SELECT id FROM loans WHERE id=?", (bid,)).fetchone()
        if not row:
            raise ValueError("借款记录不存在")
        conn.execute("DELETE FROM loans WHERE id=?", (bid,))
    return jsonify(ok=True)


# ---------------------------------------------------------------------------
# 还款 CRUD
# ---------------------------------------------------------------------------

@bp.post("/api/loans/repayments")
def api_loan_repay_create():
    data = body()
    cid = int(data.get("company_id") or 0)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        p = _repay_payload(conn, cid, data)
        cur = conn.execute(
            """INSERT INTO loan_repayments(company_id, borrower, flow_id, loan_id, repay_date, repay_amount, rate, note, created_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (cid, p["borrower"], p["flow_id"], p["loan_id"], p["repay_date"], p["repay_amount"], p["rate"], p["note"], now_str()),
        )
        row = dict(conn.execute("SELECT * FROM loan_repayments WHERE id=?", (cur.lastrowid,)).fetchone())
    return jsonify(ok=True, repayment=row)


@bp.put("/api/loans/repayments/<int:rid>")
def api_loan_repay_update(rid):
    data = body()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM loan_repayments WHERE id=?", (rid,)).fetchone()
        if not row:
            raise ValueError("还款记录不存在")
        existing = dict(row)
        cid = existing["company_id"]
        p = _repay_payload(conn, cid, data, existing)
        conn.execute(
            """UPDATE loan_repayments SET borrower=?, flow_id=?, loan_id=?, repay_date=?, repay_amount=?, rate=?, note=?
               WHERE id=?""",
            (p["borrower"], p["flow_id"], p["loan_id"], p["repay_date"], p["repay_amount"], p["rate"], p["note"], rid),
        )
        row = dict(conn.execute("SELECT * FROM loan_repayments WHERE id=?", (rid,)).fetchone())
    return jsonify(ok=True, repayment=row)


@bp.delete("/api/loans/repayments/<int:rid>")
def api_loan_repay_delete(rid):
    with db_session() as conn:
        row = conn.execute("SELECT id FROM loan_repayments WHERE id=?", (rid,)).fetchone()
        if not row:
            raise ValueError("还款记录不存在")
        conn.execute("DELETE FROM loan_repayments WHERE id=?", (rid,))
    return jsonify(ok=True)


# ---------------------------------------------------------------------------
# 导出
# ---------------------------------------------------------------------------

@bp.get("/api/export/loans")
def api_export_loans():
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    with db_session() as conn:
        comp = get_company_or_404(conn, cid)
        data = _build_groups(conn, cid)
    bio = xls.loans_workbook(data["groups"], data["totals"], data["today"], company_name=comp.get("name") or "")
    return xlsx_response(bio, f"借账还款明细表_{datetime.now().strftime('%Y%m%d')}.xlsx")
