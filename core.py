# -*- coding: utf-8 -*-
"""公共工具：错误处理、账户统计、筛选、导出响应。"""
import io
import re
from datetime import date, datetime

from flask import jsonify, request, send_file

from db import (
    EXPENSE_CATEGORIES,
    INCOME_CATEGORY,
    NEUTRAL_CATEGORY,
    db_session,
    now_str,
    recalc_account_balance,
)
from parsers import clean_name, clean_text, normalize_name, parse_date, to_float

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def body() -> dict:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def query_int(name, default=None):
    v = request.args.get(name)
    if v in (None, ""):
        return default
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _range(src) -> tuple:
    df = parse_date(src.get("date_from") or "")
    dt = parse_date(src.get("date_to") or "")
    if df and dt and df > dt:
        raise ValueError("开始日期不能晚于结束日期")
    return df, dt


def range_args() -> tuple:
    return _range(request.args)


def range_body(data: dict) -> tuple:
    return _range(data)


def period_label(date_from: str, date_to: str) -> str:
    if date_from and date_to:
        return f"{date_from} 至 {date_to}"
    if date_from:
        return f"{date_from} 起"
    if date_to:
        return f"截至 {date_to}"
    return "全部期间"


def period_suffix(date_from: str, date_to: str) -> str:
    if date_from and date_to:
        return f"{date_from.replace('-', '')}-{date_to.replace('-', '')}"
    if date_from:
        return f"{date_from.replace('-', '')}起"
    if date_to:
        return f"截至{date_to.replace('-', '')}"
    return "全部"


def xlsx_response(bio: io.BytesIO, filename: str):
    return send_file(bio, mimetype=XLSX_MIME, as_attachment=True, download_name=filename)


def account_label(a) -> str:
    a = dict(a)
    bank = (a.get("bank_name") or "银行").strip()
    name = (a.get("account_name") or "").strip()
    return f"{bank} · {name}" if name else bank


def account_sheet_name(a) -> str:
    a = dict(a)
    name = (a.get("bank_name") or "银行").strip()
    acc = (a.get("account_name") or "").strip()
    if acc and acc not in ("基本户", "一般户", "个人账户"):
        return f"{name}-{acc}"
    return name


def accounts_with_stats(conn, company_id: int):
    rows = conn.execute(
        """
        SELECT a.*,
          COALESCE((SELECT t.balance FROM transactions t WHERE t.account_id = a.id ORDER BY t.date DESC, t.id DESC LIMIT 1),
                   a.opening_balance) AS current_balance,
          (SELECT COUNT(*) FROM transactions t WHERE t.account_id = a.id) AS tx_count,
          (SELECT COALESCE(SUM(t.income), 0) FROM transactions t WHERE t.account_id = a.id) AS total_income,
          (SELECT COALESCE(SUM(t.expense), 0) FROM transactions t WHERE t.account_id = a.id) AS total_expense
        FROM bank_accounts a
        WHERE a.company_id = ?
        ORDER BY a.sort_order, a.id
        """,
        (company_id,),
    ).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d["label"] = account_label(d)
        d["sheet_name"] = account_sheet_name(d)
        no = (d.get("account_no") or "").strip()
        digits = re.sub(r"\D", "", no)
        d["last4"] = digits[-4:] if len(digits) >= 4 else (no[-4:] if no else "")
        d["masked_no"] = no if ("*" in no or len(no) <= 8) else (no[:4] + " **** " + no[-4:])
        result.append(d)
    return result


def fee_types(conn, company_id: int, active_only=False):
    sql = "SELECT * FROM fee_types WHERE company_id = ?"
    if active_only:
        sql += " AND active = 1"
    sql += " ORDER BY sort_order ASC, id ASC"
    return [dict(r) for r in conn.execute(sql, (company_id,)).fetchall()]


def type_map(conn, company_id: int):
    return {t["name"]: t for t in fee_types(conn, company_id)}


def get_company_or_404(conn, company_id):
    c = conn.execute("SELECT * FROM companies WHERE id = ?", (company_id,)).fetchone()
    if not c:
        raise ValueError("公司不存在或已被删除")
    return dict(c)


def get_account_or_404(conn, account_id, company_id=None):
    a = conn.execute("SELECT * FROM bank_accounts WHERE id = ?", (account_id,)).fetchone()
    if not a:
        raise ValueError("银行账户不存在")
    if company_id is not None and a["company_id"] != company_id:
        raise ValueError("银行账户不属于当前公司")
    return dict(a)


def ensure_type(conn, company_id: int, name: str, income: float = 0, expense: float = 0):
    """确保费用类型存在；未知类型自动按收支方向加入自定义类型。"""
    name = clean_text(name)
    if not name:
        name = "往来"
    row = conn.execute("SELECT * FROM fee_types WHERE company_id = ? AND name = ?", (company_id, name)).fetchone()
    if row:
        return name
    if income > 0 and expense <= 0:
        category, direction = INCOME_CATEGORY, "income"
    elif expense > 0:
        category, direction = "其它费用", "expense"
    else:
        category, direction = NEUTRAL_CATEGORY, "neutral"
    sort_order = conn.execute("SELECT COALESCE(MAX(sort_order), 0) + 1 FROM fee_types WHERE company_id = ?", (company_id,)).fetchone()[0]
    conn.execute(
        "INSERT INTO fee_types(company_id, name, category, direction, sort_order, active) VALUES (?,?,?,?,?,1)",
        (company_id, name, category, direction, sort_order),
    )
    return name


def project_lookup(conn, company_id: int, code: str):
    """按项目编码查找项目库记录。

    项目编码库为同一账户下所有公司共用，不再按公司过滤（company_id 参数仅为兼容调用方保留）。
    """
    code = clean_text(code)
    if not code:
        return None
    row = conn.execute("SELECT * FROM projects WHERE code = ? ORDER BY id LIMIT 1", (code,)).fetchone()
    return dict(row) if row else None


_PROJ_CODE_RE = re.compile(r"^([A-Za-z]+)([0-9]*)$")


def project_code_sort_key(code):
    """项目编码排序键：AHJK 开头排首位；其后按字母前缀（A→B→C…）、年份、尾数升序；
    其它无法解析的编码排在最后，按编码原文排序。"""
    c = (code or "").strip().upper()
    m = _PROJ_CODE_RE.match(c)
    letters, digits = (m.group(1), m.group(2)) if m else (c, "")
    if letters.startswith("AHJK"):
        num = int(digits) if digits else 0
        return (0, letters, 0, num, c)
    if letters and "A" <= letters[0] <= "Z" and letters.isascii():
        if digits:
            if len(digits) >= 4:
                year, tail = int(digits[:4]), int(digits[4:] or 0)
            else:
                year, tail = 0, int(digits)
        else:
            year, tail = 9999, 0
        return (1, letters, year, tail, c)
    return (2, "", 0, 0, c)


def sort_projects(rows, renumber=True):
    """按项目编码规则排序项目列表；renumber=True 时按新顺序重写展示用序号 seq（1..N，不写回数据库）。"""
    out = sorted(rows, key=lambda r: project_code_sort_key(r.get("code")))
    if renumber:
        for i, r in enumerate(out, start=1):
            r["seq"] = i
    return out


def tx_key(date_str, counterparty, income, expense):
    return (str(date_str), normalize_name(counterparty), round(float(income or 0), 2), round(float(expense or 0), 2))


def sanitize_tx_row(row: dict):
    d = parse_date(row.get("date"))
    if not d:
        raise ValueError(f"第 {row.get('_idx', '?')} 行流水日期无效：{row.get('date')}")
    income = round(max(to_float(row.get("income")), 0.0), 2)
    expense = round(max(to_float(row.get("expense")), 0.0), 2)
    if income <= 0 and expense <= 0:
        raise ValueError(f"第 {row.get('_idx', '?')} 行流水收入与支出均为 0")
    if income > 0 and expense > 0:
        raise ValueError(f"第 {row.get('_idx', '?')} 行流水同时存在收入和支出")
    cp = clean_name(row.get("counterparty")) or "未知交易方"
    return {
        "date": d,
        "counterparty": cp[:160],
        "income": income,
        "expense": expense,
        "detail": clean_text(row.get("detail"))[:400],
        "type": clean_text(row.get("type")),
        "balance": row.get("balance"),
    }


def is_unique_error(e: Exception) -> bool:
    return "UNIQUE constraint failed" in str(e)
