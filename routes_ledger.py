# -*- coding: utf-8 -*-
"""模块一：公司/银行账户/费用类型/流水表/流水导入。"""
import re

from flask import Blueprint, jsonify, request

import exports as xls
from core import (
    account_sheet_name,
    accounts_with_stats,
    body,
    ensure_type,
    fee_types,
    get_account_or_404,
    get_company_or_404,
    is_unique_error,
    period_label,
    period_suffix,
    query_int,
    range_args,
    tx_key,
    xlsx_response,
)
from db import (
    EXPENSE_CATEGORIES,
    INCOME_CATEGORY,
    NEUTRAL_CATEGORY,
    create_company,
    db_session,
    now_str,
    recalc_account_balance,
    seed_default_types,
)
from parsers import (
    clean_name,
    clean_text,
    normalize_name,
    parse_bank_file,
    parse_daily_workbook,
    parse_date,
    to_float,
)

bp = Blueprint("ledger", __name__)


# ---------------------------------------------------------------------------
# 启动数据 / 公司
# ---------------------------------------------------------------------------

@bp.get("/api/bootstrap")
def api_bootstrap():
    cid = query_int("company_id")
    with db_session() as conn:
        companies = [dict(r) for r in conn.execute("SELECT * FROM companies ORDER BY id").fetchall()]
        if not companies:
            new_id = create_company(conn, "我的公司")
            companies = [dict(r) for r in conn.execute("SELECT * FROM companies ORDER BY id").fetchall()]
            cid = new_id
        ids = [c["id"] for c in companies]
        if cid not in ids:
            cid = ids[0]
        accounts = accounts_with_stats(conn, cid)
        types = fee_types(conn, cid)
    return jsonify(ok=True, companies=companies, company_id=cid, accounts=accounts, fee_types=types)


@bp.post("/api/companies")
def api_company_create():
    data = body()
    name = clean_text(data.get("name"))
    if not name:
        raise ValueError("请填写公司名称")
    with db_session() as conn:
        if conn.execute("SELECT 1 FROM companies WHERE name = ?", (name,)).fetchone():
            raise ValueError("该公司名称已存在")
        cid = create_company(conn, name)
        companies = [dict(r) for r in conn.execute("SELECT * FROM companies ORDER BY id").fetchall()]
        accounts = accounts_with_stats(conn, cid)
        types = fee_types(conn, cid)
    return jsonify(ok=True, company_id=cid, companies=companies, accounts=accounts, fee_types=types)


@bp.put("/api/companies/<int:cid>")
def api_company_update(cid):
    data = body()
    name = clean_text(data.get("name"))
    if not name:
        raise ValueError("请填写公司名称")
    with db_session() as conn:
        get_company_or_404(conn, cid)
        try:
            conn.execute("UPDATE companies SET name = ? WHERE id = ?", (name, cid))
        except Exception as e:
            if is_unique_error(e):
                raise ValueError("该公司名称已存在")
            raise
        companies = [dict(r) for r in conn.execute("SELECT * FROM companies ORDER BY id").fetchall()]
    return jsonify(ok=True, companies=companies, company_id=cid)


# ---------------------------------------------------------------------------
# 银行账户
# ---------------------------------------------------------------------------

@bp.post("/api/accounts")
def api_account_create():
    data = body()
    cid = int(data.get("company_id") or 0)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        bank_name = clean_text(data.get("bank_name"))
        if not bank_name:
            raise ValueError("请填写开户银行")
        account_name = clean_text(data.get("account_name")) or "基本户"
        account_no = clean_text(data.get("account_no"))
        opening = round(to_float(data.get("opening_balance")), 2)
        sort_order = conn.execute("SELECT COALESCE(MAX(sort_order), 0) + 1 FROM bank_accounts WHERE company_id = ?", (cid,)).fetchone()[0]
        cur = conn.execute(
            "INSERT INTO bank_accounts(company_id, bank_name, account_name, account_no, opening_balance, sort_order, created_at) VALUES (?,?,?,?,?,?,?)",
            (cid, bank_name, account_name, account_no, opening, sort_order, now_str()),
        )
        aid = cur.lastrowid
        accounts = accounts_with_stats(conn, cid)
    return jsonify(ok=True, account_id=aid, accounts=accounts)


@bp.put("/api/accounts/<int:aid>")
def api_account_update(aid):
    data = body()
    with db_session() as conn:
        acc = get_account_or_404(conn, aid)
        bank_name = clean_text(data.get("bank_name")) if "bank_name" in data else acc["bank_name"]
        if not bank_name:
            raise ValueError("请填写开户银行")
        account_name = clean_text(data.get("account_name")) if "account_name" in data else acc["account_name"]
        account_no = clean_text(data.get("account_no")) if "account_no" in data else acc["account_no"]
        opening = round(to_float(data.get("opening_balance")), 2) if "opening_balance" in data else acc["opening_balance"]
        conn.execute(
            "UPDATE bank_accounts SET bank_name=?, account_name=?, account_no=?, opening_balance=? WHERE id=?",
            (bank_name, account_name, account_no, opening, aid),
        )
        recalc_account_balance(conn, aid)
        accounts = accounts_with_stats(conn, acc["company_id"])
        txs = _tx_list(conn, acc["company_id"], aid, "", "", "", "")
    return jsonify(ok=True, accounts=accounts, transactions=txs)


@bp.delete("/api/accounts/<int:aid>")
def api_account_delete(aid):
    data = body()
    with db_session() as conn:
        acc = get_account_or_404(conn, aid)
        cnt = conn.execute("SELECT COUNT(*) FROM transactions WHERE account_id = ?", (aid,)).fetchone()[0]
        if cnt > 0:
            raise ValueError("该账户下仍有流水记录，请先删除流水后再删除账户")
        conn.execute("DELETE FROM bank_accounts WHERE id = ?", (aid,))
        accounts = accounts_with_stats(conn, acc["company_id"])
    return jsonify(ok=True, accounts=accounts)


# ---------------------------------------------------------------------------
# 费用类型
# ---------------------------------------------------------------------------

def _normalize_type_fields(direction, category):
    if direction not in ("expense", "income", "neutral"):
        raise ValueError("收支方向无效")
    if direction == "expense":
        if category not in EXPENSE_CATEGORIES:
            raise ValueError("支出类型的大类必须是：" + "、".join(EXPENSE_CATEGORIES))
    elif direction == "income":
        category = INCOME_CATEGORY
    else:
        category = NEUTRAL_CATEGORY
    return direction, category


@bp.post("/api/fee-types")
def api_type_create():
    data = body()
    cid = int(data.get("company_id") or 0)
    name = clean_text(data.get("name"))
    if not name:
        raise ValueError("请填写类型名称")
    direction, category = _normalize_type_fields(data.get("direction") or "expense", clean_text(data.get("category")))
    with db_session() as conn:
        get_company_or_404(conn, cid)
        if conn.execute("SELECT 1 FROM fee_types WHERE company_id=? AND name=?", (cid, name)).fetchone():
            raise ValueError(f"类型“{name}”已存在")
        sort_order = conn.execute("SELECT COALESCE(MAX(sort_order), 0) + 1 FROM fee_types WHERE company_id=?", (cid,)).fetchone()[0]
        conn.execute(
            "INSERT INTO fee_types(company_id, name, category, direction, sort_order, active) VALUES (?,?,?,?,?,1)",
            (cid, name, category, direction, sort_order),
        )
        types = fee_types(conn, cid)
    return jsonify(ok=True, fee_types=types)


@bp.put("/api/fee-types/<int:tid>")
def api_type_update(tid):
    data = body()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM fee_types WHERE id=?", (tid,)).fetchone()
        if not row:
            raise ValueError("费用类型不存在")
        old = dict(row)
        cid = old["company_id"]
        new_name = clean_text(data.get("name")) if "name" in data else old["name"]
        if not new_name:
            raise ValueError("类型名称不能为空")
        direction = data.get("direction") or old["direction"]
        category = data.get("category") if "category" in data else old["category"]
        direction, category = _normalize_type_fields(direction, clean_text(category))
        active = int(data.get("active")) if "active" in data else old["active"]
        if new_name != old["name"]:
            if conn.execute("SELECT 1 FROM fee_types WHERE company_id=? AND name=? AND id<>?", (cid, new_name, tid)).fetchone():
                raise ValueError(f"类型“{new_name}”已存在")
            conn.execute("UPDATE transactions SET type=? WHERE company_id=? AND type=?", (new_name, cid, old["name"]))
            conn.execute("UPDATE reimbursements SET type=? WHERE company_id=? AND type=?", (new_name, cid, old["name"]))
        conn.execute(
            "UPDATE fee_types SET name=?, category=?, direction=?, active=? WHERE id=?",
            (new_name, category, direction, active, tid),
        )
        types = fee_types(conn, cid)
    return jsonify(ok=True, fee_types=types)


@bp.delete("/api/fee-types/<int:tid>")
def api_type_delete(tid):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM fee_types WHERE id=?", (tid,)).fetchone()
        if not row:
            raise ValueError("费用类型不存在")
        old = dict(row)
        cid = old["company_id"]
        used_tx = conn.execute("SELECT COUNT(*) FROM transactions WHERE company_id=? AND type=?", (cid, old["name"])).fetchone()[0]
        used_rb = conn.execute("SELECT COUNT(*) FROM reimbursements WHERE company_id=? AND type=?", (cid, old["name"])).fetchone()[0]
        if used_tx or used_rb:
            raise ValueError(f"该类型已被 {used_tx + used_rb} 条记录使用，无法删除；可将其停用，历史记录仍会保留并参与统计。")
        conn.execute("DELETE FROM fee_types WHERE id=?", (tid,))
        types = fee_types(conn, cid)
    return jsonify(ok=True, fee_types=types)


# ---------------------------------------------------------------------------
# 流水表
# ---------------------------------------------------------------------------

def _tx_parties(conn, cid, limit=800):
    """当前公司出现过的交易方名称（按流水笔数降序），用于查询框下拉联想。"""
    rows = conn.execute(
        """SELECT TRIM(counterparty) AS name, COUNT(*) AS cnt FROM transactions
           WHERE company_id=? AND TRIM(COALESCE(counterparty,''))<>''
           GROUP BY TRIM(counterparty) ORDER BY cnt DESC, name ASC LIMIT ?""",
        (cid, limit),
    ).fetchall()
    return [{"name": r["name"], "count": r["cnt"]} for r in rows]


def _tx_list(conn, cid, account_id=None, date_from="", date_to="", q="", typ="", party="", order="asc"):
    """流水列表查询。order="asc"（默认，导出 / 重算按时间正序）或 "desc"（date DESC, id DESC）。

    注意：账户余额（transactions.balance）始终按 date ASC, id ASC 计算（recalc_account_balance）；
    流水表页面默认倒序展示时，汇总与期末余额仍按正序行计算，不受展示顺序影响。
    """
    sql = "SELECT * FROM transactions WHERE company_id=?"
    args = [cid]
    if account_id:
        sql += " AND account_id=?"
        args.append(int(account_id))
    if date_from:
        sql += " AND date>=?"
        args.append(date_from)
    if date_to:
        sql += " AND date<=?"
        args.append(date_to)
    if typ:
        sql += " AND type=?"
        args.append(typ)
    if party:
        # 交易方名称：模糊匹配（不区分给出的多个关键词顺序，空格分隔时逐词 AND）
        for token in [t for t in party.split() if t]:
            sql += " AND counterparty LIKE ?"
            args.append(f"%{token}%")
    if q:
        sql += " AND (counterparty LIKE ? OR detail LIKE ? OR type LIKE ?)"
        like = f"%{q}%"
        args.extend([like, like, like])
    sql += " ORDER BY date DESC, id DESC" if order == "desc" else " ORDER BY date ASC, id ASC"
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def _tx_summary(rows, account=None):
    inc = round(sum(r["income"] for r in rows), 2)
    exp = round(sum(r["expense"] for r in rows), 2)
    opening = round(float(account["opening_balance"]), 2) if account else 0
    if account:
        closing = round(float(account.get("current_balance", 0)), 2)
    else:
        closing = round(rows[-1]["balance"], 2) if rows else 0
    return {
        "count": len(rows),
        "income": inc,
        "expense": exp,
        "net": round(inc - exp, 2),
        "opening_balance": opening,
        "closing_balance": closing,
    }


@bp.get("/api/transactions")
def api_transactions():
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    aid = query_int("account_id")
    date_from, date_to = range_args()
    q = clean_text(request.args.get("q"))
    typ = clean_text(request.args.get("type"))
    party = clean_text(request.args.get("party"))
    # v2.1.7：流水表默认按时间倒序（date DESC, id DESC）；order=asc 可切回正序，非法值回退默认倒序
    order = (request.args.get("order") or "desc").strip().lower()
    if order not in ("asc", "desc"):
        order = "desc"
    with db_session() as conn:
        get_company_or_404(conn, cid)
        acc = get_account_or_404(conn, aid, cid) if aid else None
        if acc:
            accounts = accounts_with_stats(conn, cid)
            acc = next((a for a in accounts if a["id"] == aid), acc)
        # 先按时间正序取数：汇总（期末余额取最后一条正序流水）与账户余额口径不受展示顺序影响
        rows_asc = _tx_list(conn, cid, aid, date_from, date_to, q, typ, party, "asc")
        summary = _tx_summary(rows_asc, acc)
        rows = list(reversed(rows_asc)) if order == "desc" else rows_asc
        accounts = accounts_with_stats(conn, cid)
        parties = _tx_parties(conn, cid)
        batches = [dict(r) for r in conn.execute(
            "SELECT b.*, a.bank_name, a.account_name FROM import_batches b LEFT JOIN bank_accounts a ON a.id=b.account_id WHERE b.company_id=? ORDER BY b.id DESC LIMIT 200",
            (cid,),
        ).fetchall()]
    return jsonify(ok=True, transactions=rows, summary=summary, account=acc, accounts=accounts,
                   parties=parties, party=party, batches=batches, order=order)


# ---------------------------------------------------------------------------
# 流水导入（银行流水 / 已有日常流水表）
# ---------------------------------------------------------------------------

@bp.post("/api/import/bank/preview")
def api_import_bank_preview():
    f = request.files.get("file")
    if not f or not f.filename:
        raise ValueError("请选择要导入的银行流水文件")
    cid = int(request.form.get("company_id") or 0)
    data = f.read()
    parsed = parse_bank_file(f.filename, data)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        accounts = accounts_with_stats(conn, cid)
    hint_no = parsed.get("account_no_hint") or ""
    hint_bank = parsed.get("bank_name") or ""
    best_id, best_score = None, 0
    for a in accounts:
        score = 0
        if hint_bank and a["bank_name"] == hint_bank:
            score += 3
        if hint_no:
            no = (a.get("account_no") or "").replace(" ", "")
            if no and (no == hint_no or hint_no.endswith(no[-4:]) or no.endswith(hint_no[-4:]) or (len(hint_no) >= 4 and hint_no[-4:] in no)):
                score += 6
        if score > best_score:
            best_id, best_score = a["id"], score
    if best_id is None and accounts:
        # 仅按银行名称匹配
        for a in accounts:
            if hint_bank and a["bank_name"] == hint_bank:
                best_id = a["id"]
                break
    return jsonify(ok=True, parsed=parsed, accounts=accounts, suggested_account_id=best_id, filename=f.filename)


@bp.post("/api/import/bank/commit")
def api_import_bank_commit():
    data = body()
    cid = int(data.get("company_id") or 0)
    aid = int(data.get("account_id") or 0)
    rows = data.get("rows") or []
    if not rows:
        raise ValueError("没有可导入的流水记录")
    filename = clean_text(data.get("filename")) or "银行流水"
    bank_name = clean_text(data.get("bank_name")) or "银行流水"
    with db_session() as conn:
        get_company_or_404(conn, cid)
        acc = get_account_or_404(conn, aid, cid)
        clean_rows = []
        for i, r in enumerate(rows, start=1):
            rr = dict(r)
            rr["_idx"] = i
            clean_rows.append(rr)
        # 打开余额：账户无流水时，按最早一条带余额的记录倒推期初
        cnt = conn.execute("SELECT COUNT(*) FROM transactions WHERE account_id=?", (aid,)).fetchone()[0]
        if cnt == 0:
            ordered = sorted(clean_rows, key=lambda x: parse_date(x.get("date")) or "9999-99-99")
            net = 0.0
            for r in ordered:
                net += round(to_float(r.get("income")), 2) - round(to_float(r.get("expense")), 2)
                if r.get("balance") is not None and clean_text(r.get("balance")) != "":
                    opening = round(to_float(r.get("balance")) - net, 2)
                    conn.execute("UPDATE bank_accounts SET opening_balance=? WHERE id=?", (opening, aid))
                    break
        # 查重：按“日期+交易方+金额”计数匹配，既避免重复导入，也保留同文件内真实的多笔相同流水
        existing_counts = {}
        for t in conn.execute("SELECT date, counterparty, income, expense FROM transactions WHERE account_id=?", (aid,)).fetchall():
            k = tx_key(t["date"], t["counterparty"], t["income"], t["expense"])
            existing_counts[k] = existing_counts.get(k, 0) + 1
        clean_rows.sort(key=lambda x: parse_date(x.get("date")) or "9999-99-99")
        cur = conn.execute(
            "INSERT INTO import_batches(company_id, account_id, filename, source_type, bank_name, row_count, created_at) VALUES (?,?,?,?,?,0,?)",
            (cid, aid, filename, "bank", bank_name, now_str()),
        )
        batch_id = cur.lastrowid
        inserted = skipped = 0
        for r in clean_rows:
            row = _sanitize_tx_row(r)
            key = tx_key(row["date"], row["counterparty"], row["income"], row["expense"])
            if existing_counts.get(key, 0) > 0:
                existing_counts[key] -= 1
                skipped += 1
                continue
            typ = ensure_type(conn, cid, row["type"] or "往来", row["income"], row["expense"])
            ts = now_str()
            conn.execute(
                "INSERT INTO transactions(company_id, account_id, date, counterparty, income, expense, balance, detail, type, import_batch_id, created_at, updated_at) VALUES (?,?,?,?,?,?,0,?,?,?,?,?)",
                (cid, aid, row["date"], row["counterparty"], row["income"], row["expense"], row["detail"], typ, batch_id, ts, ts),
            )
            inserted += 1
        if inserted == 0:
            conn.execute("DELETE FROM import_batches WHERE id=?", (batch_id,))
        else:
            conn.execute("UPDATE import_batches SET row_count=? WHERE id=?", (inserted, batch_id))
            recalc_account_balance(conn, aid)
        accounts = accounts_with_stats(conn, cid)
        batches = [dict(r) for r in conn.execute(
            "SELECT b.*, a.bank_name, a.account_name FROM import_batches b LEFT JOIN bank_accounts a ON a.id=b.account_id WHERE b.company_id=? ORDER BY b.id DESC",
            (cid,),
        ).fetchall()]
    return jsonify(ok=True, batch_id=batch_id if inserted else None, inserted=inserted, skipped=skipped, accounts=accounts, batches=batches)


def _sanitize_tx_row(row: dict):
    from core import sanitize_tx_row as _s
    return _s(row)


@bp.post("/api/import/daily/preview")
def api_import_daily_preview():
    f = request.files.get("file")
    if not f or not f.filename:
        raise ValueError("请选择已有的日常流水表文件")
    cid = int(request.form.get("company_id") or 0)
    data = f.read()
    parsed = parse_daily_workbook(f.filename, data)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        accounts = accounts_with_stats(conn, cid)
        types = fee_types(conn, cid)
    type_names = {t["name"] for t in types}
    for sh in parsed["sheets"]:
        sh["unknown_types"] = sorted({r["type"] for r in sh["rows"] if r["type"] and r["type"] not in type_names})
        matched = None
        for a in accounts:
            sname = sh["name"] or ""
            if a["bank_name"] and (a["bank_name"] in sname or sname in a["bank_name"]):
                matched = a["id"]
                break
            if a["account_name"] and a["account_name"] and a["account_name"] in sname:
                matched = a["id"]
                break
        sh["suggested_account_id"] = matched
    return jsonify(ok=True, sheets=parsed["sheets"], accounts=accounts, filename=f.filename)


@bp.post("/api/import/daily/commit")
def api_import_daily_commit():
    data = body()
    cid = int(data.get("company_id") or 0)
    aid = int(data.get("account_id") or 0)
    rows = data.get("rows") or []
    policy = data.get("conflict_policy") or "ask"
    if policy not in ("ask", "overwrite", "skip"):
        raise ValueError("重复处理策略无效")
    if not rows:
        raise ValueError("没有可导入的流水记录")
    filename = clean_text(data.get("filename")) or "日常流水表"
    sheet_name = clean_text(data.get("sheet_name")) or "流水表"
    with db_session() as conn:
        get_company_or_404(conn, cid)
        get_account_or_404(conn, aid, cid)
        # 现有记录索引（按日期、交易方、金额）
        existing_map = {}
        for t in conn.execute("SELECT id, date, counterparty, income, expense FROM transactions WHERE account_id=? ORDER BY id ASC", (aid,)).fetchall():
            existing_map.setdefault(tx_key(t["date"], t["counterparty"], t["income"], t["expense"]), []).append(t["id"])
        temp = {k: list(v) for k, v in existing_map.items()}
        conflicts = []
        for idx, raw in enumerate(rows):
            r = _sanitize_tx_row({**raw, "_idx": idx + 1})
            k = tx_key(r["date"], r["counterparty"], r["income"], r["expense"])
            ids = temp.get(k) or []
            if ids:
                existing_id = ids.pop(0)
                conflicts.append({"index": idx, "existing_id": existing_id, "date": r["date"], "counterparty": r["counterparty"],
                                  "income": r["income"], "expense": r["expense"], "detail": r["detail"], "type": r["type"]})
        if policy == "ask" and conflicts:
            return jsonify(ok=False, code="conflicts", conflict_count=len(conflicts),
                           conflicts=conflicts[:30], message=f"发现 {len(conflicts)} 条日期、交易方、金额相同的流水，请选择覆盖或跳过。"), 409

        cur = conn.execute(
            "INSERT INTO import_batches(company_id, account_id, filename, source_type, bank_name, row_count, created_at) VALUES (?,?,?,?,?,0,?)",
            (cid, aid, filename, "daily", f"已有流水表 · {sheet_name}", now_str()),
        )
        batch_id = cur.lastrowid
        inserted = overwritten = skipped = 0
        temp = {k: list(v) for k, v in existing_map.items()}
        auto_types = set()
        for idx, raw in enumerate(rows):
            r = _sanitize_tx_row({**raw, "_idx": idx + 1})
            k = tx_key(r["date"], r["counterparty"], r["income"], r["expense"])
            ids = temp.get(k) or []
            typ = ensure_type(conn, cid, r["type"], r["income"], r["expense"])
            if typ not in {t["name"] for t in fee_types(conn, cid)}:
                auto_types.add(typ)
            ts = now_str()
            if ids:
                existing_id = ids.pop(0)
                if policy == "skip":
                    skipped += 1
                    continue
                conn.execute(
                    "UPDATE transactions SET counterparty=?, income=?, expense=?, detail=?, type=?, import_batch_id=?, updated_at=? WHERE id=? AND account_id=?",
                    (r["counterparty"], r["income"], r["expense"], r["detail"], typ, batch_id, ts, existing_id, aid),
                )
                overwritten += 1
            else:
                conn.execute(
                    "INSERT INTO transactions(company_id, account_id, date, counterparty, income, expense, balance, detail, type, import_batch_id, created_at, updated_at) VALUES (?,?,?,?,?,?,0,?,?,?,?,?)",
                    (cid, aid, r["date"], r["counterparty"], r["income"], r["expense"], r["detail"], typ, batch_id, ts, ts),
                )
                inserted += 1
        total_changed = inserted + overwritten
        if total_changed == 0:
            conn.execute("DELETE FROM import_batches WHERE id=?", (batch_id,))
        else:
            conn.execute("UPDATE import_batches SET row_count=? WHERE id=?", (total_changed, batch_id))
            recalc_account_balance(conn, aid)
        accounts = accounts_with_stats(conn, cid)
    return jsonify(ok=True, batch_id=batch_id if total_changed else None, inserted=inserted, overwritten=overwritten,
                   skipped=skipped, conflict_count=len(conflicts), accounts=accounts)


# ---------------------------------------------------------------------------
# 流水增删改 / 批次
# ---------------------------------------------------------------------------

def _validate_tx_payload(conn, cid, data, existing=None):
    aid = int(data.get("account_id") or (existing["account_id"] if existing else 0))
    acc = get_account_or_404(conn, aid, cid)
    d = parse_date(data.get("date"))
    if not d:
        raise ValueError("请选择有效的流水日期")
    income = round(to_float(data.get("income")), 2)
    expense = round(to_float(data.get("expense")), 2)
    if income < 0 or expense < 0:
        raise ValueError("收入、支出金额不能为负数")
    if income <= 0 and expense <= 0:
        raise ValueError("收入与支出至少填写一项")
    if income > 0 and expense > 0:
        raise ValueError("同一笔流水不能同时填写收入和支出")
    cp = clean_name(data.get("counterparty"))
    if not cp:
        raise ValueError("请填写交易方名称")
    typ = clean_text(data.get("type")) or "往来"
    if typ not in {t["name"] for t in fee_types(conn, cid)}:
        # 手工新增/编辑不允许自动创建未知类型
        raise ValueError(f"费用类型“{typ}”不存在，请先在费用类型管理中新增")
    return {
        "account_id": aid,
        "date": d,
        "counterparty": cp[:160],
        "income": income,
        "expense": expense,
        "detail": clean_text(data.get("detail"))[:400],
        "type": typ,
    }


@bp.post("/api/transactions")
def api_tx_create():
    data = body()
    cid = int(data.get("company_id") or 0)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        p = _validate_tx_payload(conn, cid, data)
        ts = now_str()
        cur = conn.execute(
            "INSERT INTO transactions(company_id, account_id, date, counterparty, income, expense, balance, detail, type, created_at, updated_at) VALUES (?,?,?,?,?,?,0,?,?,?,?)",
            (cid, p["account_id"], p["date"], p["counterparty"], p["income"], p["expense"], p["detail"], p["type"], ts, ts),
        )
        recalc_account_balance(conn, p["account_id"])
        tid = cur.lastrowid
        row = dict(conn.execute("SELECT * FROM transactions WHERE id=?", (tid,)).fetchone())
        accounts = accounts_with_stats(conn, cid)
    return jsonify(ok=True, transaction=row, accounts=accounts)


@bp.put("/api/transactions/<int:tid>")
def api_tx_update(tid):
    data = body()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM transactions WHERE id=?", (tid,)).fetchone()
        if not row:
            raise ValueError("流水记录不存在")
        existing = dict(row)
        cid = existing["company_id"]
        p = _validate_tx_payload(conn, cid, data, existing)
        conn.execute(
            "UPDATE transactions SET account_id=?, date=?, counterparty=?, income=?, expense=?, detail=?, type=?, updated_at=? WHERE id=?",
            (p["account_id"], p["date"], p["counterparty"], p["income"], p["expense"], p["detail"], p["type"], now_str(), tid),
        )
        recalc_account_balance(conn, existing["account_id"])
        if p["account_id"] != existing["account_id"]:
            recalc_account_balance(conn, p["account_id"])
        row = dict(conn.execute("SELECT * FROM transactions WHERE id=?", (tid,)).fetchone())
        accounts = accounts_with_stats(conn, cid)
    return jsonify(ok=True, transaction=row, accounts=accounts)


@bp.post("/api/transactions/delete")
def api_tx_delete():
    data = body()
    ids = [int(x) for x in (data.get("ids") or []) if str(x).isdigit()]
    if not ids:
        raise ValueError("请选择要删除的流水")
    if data.get("confirm1") is not True or data.get("confirm2") is not True:
        raise ValueError("删除流水需要完成两次确认")
    cid = int(data.get("company_id") or 0)
    with db_session() as conn:
        q = ",".join("?" for _ in ids)
        rows = conn.execute(f"SELECT id, account_id, company_id FROM transactions WHERE id IN ({q})", ids).fetchall()
        rows = [dict(r) for r in rows if (not cid or r["company_id"] == cid)]
        if not rows:
            raise ValueError("未找到可删除的流水记录")
        acc_ids = sorted({r["account_id"] for r in rows})
        real_ids = [r["id"] for r in rows]
        q2 = ",".join("?" for _ in real_ids)
        conn.execute(f"DELETE FROM transactions WHERE id IN ({q2})", real_ids)
        for aid in acc_ids:
            recalc_account_balance(conn, aid)
        cid2 = cid or rows[0]["company_id"]
        accounts = accounts_with_stats(conn, cid2)
    return jsonify(ok=True, deleted=len(real_ids), accounts=accounts)


@bp.post("/api/transactions/bulk-type")
def api_tx_bulk_type():
    data = body()
    ids = [int(x) for x in (data.get("ids") or []) if str(x).isdigit()]
    cid = int(data.get("company_id") or 0)
    typ = clean_text(data.get("type"))
    if not ids or not typ:
        raise ValueError("请选择流水和要设置的类型")
    with db_session() as conn:
        if typ not in {t["name"] for t in fee_types(conn, cid)}:
            raise ValueError("费用类型不存在")
        q = ",".join("?" for _ in ids)
        conn.execute(f"UPDATE transactions SET type=?, updated_at=? WHERE company_id=? AND id IN ({q})", [typ, now_str(), cid] + ids)
    return jsonify(ok=True)


@bp.get("/api/import/batches")
def api_batches():
    cid = query_int("company_id")
    with db_session() as conn:
        batches = [dict(r) for r in conn.execute(
            "SELECT b.*, a.bank_name, a.account_name FROM import_batches b LEFT JOIN bank_accounts a ON a.id=b.account_id WHERE b.company_id=? ORDER BY b.id DESC",
            (cid,),
        ).fetchall()]
    return jsonify(ok=True, batches=batches)


@bp.delete("/api/import/batches/<int:bid>")
def api_batch_delete(bid):
    data = body()
    if data.get("confirm1") is not True or data.get("confirm2") is not True:
        raise ValueError("删除导入批次需要完成两次确认")
    with db_session() as conn:
        batch = conn.execute("SELECT * FROM import_batches WHERE id=?", (bid,)).fetchone()
        if not batch:
            raise ValueError("导入批次不存在")
        batch = dict(batch)
        rows = conn.execute("SELECT id, account_id FROM transactions WHERE import_batch_id=?", (bid,)).fetchall()
        acc_ids = sorted({r["account_id"] for r in rows})
        count = len(rows)
        conn.execute("DELETE FROM transactions WHERE import_batch_id=?", (bid,))
        conn.execute("DELETE FROM import_batches WHERE id=?", (bid,))
        for aid in acc_ids:
            recalc_account_balance(conn, aid)
        accounts = accounts_with_stats(conn, batch["company_id"])
    return jsonify(ok=True, deleted=count, accounts=accounts)


# ---------------------------------------------------------------------------
# 流水导出（与附件格式一致）
# ---------------------------------------------------------------------------

@bp.get("/api/export/flows")
def api_export_flows():
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    aid = query_int("account_id")
    date_from, date_to = range_args()
    q = clean_text(request.args.get("q"))
    typ = clean_text(request.args.get("type"))
    party = clean_text(request.args.get("party"))
    with db_session() as conn:
        get_company_or_404(conn, cid)
        accounts = accounts_with_stats(conn, cid)
        if aid:
            target_accounts = [get_account_or_404(conn, aid, cid)]
        else:
            target_accounts = accounts
        sheets = []
        for acc in target_accounts:
            rows = _tx_list(conn, cid, acc["id"], date_from, date_to, q, typ, party)
            sheets.append({
                "sheet_name": account_sheet_name(acc),
                "title": f"{acc['bank_name']}日常流水账",
                "rows": rows,
            })
    if not sheets:
        raise ValueError("当前公司还没有银行账户")
    bio = xls.flow_workbook(sheets)
    suffix = period_suffix(date_from, date_to)
    party_suffix = ""
    if party:
        safe_party = re.sub(r'[\\/:*?"<>|\s]+', '', party)[:20]
        if safe_party:
            party_suffix = f"_交易方{safe_party}"
    if aid and len(sheets) == 1:
        name = f"流水表_{account_sheet_name(target_accounts[0])}{party_suffix}_{suffix}.xlsx"
    else:
        name = f"流水表_全部账户{party_suffix}_{suffix}.xlsx"
    return xlsx_response(bio, name)
