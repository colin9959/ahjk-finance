# -*- coding: utf-8 -*-
"""Excel 导出：流水表沿用附件版式，其余模块统一财务表格样式。"""
import io
from datetime import date, datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

SONG = "宋体"
INK = "1B2B3A"
ACCENT = "0F766E"
ACCENT_LIGHT = "E6F2F0"
HEADER_FILL = PatternFill("solid", fgColor="17324A")
SUBTOTAL_FILL = PatternFill("solid", fgColor="EDF2F5")
TOTAL_FILL = PatternFill("solid", fgColor="DCEDE9")
ZEBRA_FILL = PatternFill("solid", fgColor="F8F9FA")
THIN = Side(style="thin", color="D5DDE3")
BORDER_ALL = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
BORDER_BOTTOM = Border(bottom=Side(style="hair", color="BFC9D1"))
CURRENCY_FMT = '_ "¥"* #,##0.00_ ;_ "¥"* \\-#,##0.00_ ;_ "¥"* "-"??_ ;_ @_ '
DATE_FMT = "yyyy-mm-dd"
PCT_FMT = "0.0%"


def as_date(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str) and len(v) >= 10 and v[4] == "-" and v[7] == "-":
        try:
            return date(int(v[:4]), int(v[5:7]), int(v[8:10]))
        except ValueError:
            return v
    return v


def _save(wb) -> io.BytesIO:
    bio = io.BytesIO()
    wb.save(bio)
    bio.seek(0)
    return bio


def _safe_sheet_name(name: str, used=None) -> str:
    s = str(name or "Sheet")
    for ch in r"[]:*?/\\":
        s = s.replace(ch, "-")
    s = s.strip()[:31] or "Sheet"
    used = used if used is not None else set()
    base = s
    i = 2
    while s in used:
        suffix = f"({i})"
        s = base[: 31 - len(suffix)] + suffix
        i += 1
    used.add(s)
    return s


# ---------------------------------------------------------------------------
# 模块一：流水表（与附件“日常流水”版式一致）
# ---------------------------------------------------------------------------

def flow_workbook(sheets, default_title="日常流水账") -> io.BytesIO:
    """sheets: [{sheet_name, title, rows:[{date,counterparty,income,expense,balance,detail,type}]}]"""
    wb = Workbook()
    wb.remove(wb.active)
    used = set()
    headers = ["序号", "日期", "交易方名称", "收入", "支出", "余额", "明细", "类型"]
    widths = [8, 14, 40, 15, 15, 17, 36, 12]
    for sd in sheets:
        ws = wb.create_sheet(_safe_sheet_name(sd.get("sheet_name") or sd.get("title") or "流水", used))
        title = sd.get("title") or default_title
        ncols = len(headers)
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
        c = ws.cell(row=1, column=1, value=title)
        c.font = Font(name=SONG, size=18)
        c.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[1].height = 34
        for j, h in enumerate(headers, start=1):
            cell = ws.cell(row=2, column=j, value=h)
            cell.font = Font(name=SONG, size=11, bold=True)
            cell.alignment = Alignment(horizontal="center", vertical="center")
            ws.column_dimensions[get_column_letter(j)].width = widths[j - 1]
        ws.row_dimensions[2].height = 22
        r = 3
        for idx, row in enumerate(sd.get("rows") or [], start=1):
            income = row.get("income") or 0
            expense = row.get("expense") or 0
            vals = [
                idx,
                as_date(row.get("date")),
                row.get("counterparty") or "",
                round(income, 2) if abs(income) > 1e-9 else None,
                round(expense, 2) if abs(expense) > 1e-9 else None,
                round(row.get("balance") or 0, 2),
                row.get("detail") or "",
                row.get("type") or "",
            ]
            for j, v in enumerate(vals, start=1):
                cell = ws.cell(row=r, column=j, value=v)
                cell.font = Font(name=SONG, size=11)
                if j == 1:
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                elif j == 2:
                    cell.number_format = DATE_FMT
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                elif j in (4, 5, 6):
                    cell.number_format = CURRENCY_FMT
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                elif j in (3, 7):
                    cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
                else:
                    cell.alignment = Alignment(horizontal="center", vertical="center")
            ws.row_dimensions[r].height = 21
            r += 1
        ws.freeze_panes = "A3"
        ws.sheet_view.showGridLines = True
    if not wb.sheetnames:
        ws = wb.create_sheet("流水")
        ws["A1"] = default_title
    return _save(wb)


# ---------------------------------------------------------------------------
# 通用数据表导出
# ---------------------------------------------------------------------------

def _fill_table_sheet(ws, title, headers, rows, widths=None, money_cols=(), date_cols=(), pct_cols=(),
                      subtitle="", center_cols=(), wrap_cols=()):
    ncols = max(len(headers), 1)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
    c = ws.cell(row=1, column=1, value=title)
    c.font = Font(name=SONG, size=16, bold=True, color=INK)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 32
    r = 2
    if subtitle:
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=ncols)
        c = ws.cell(row=2, column=1, value=subtitle)
        c.font = Font(name=SONG, size=10, color="5B6B7A")
        c.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[2].height = 20
        r = 3
    header_row = r
    for j, h in enumerate(headers, start=1):
        cell = ws.cell(row=r, column=j, value=h)
        cell.font = Font(name=SONG, size=11, bold=True, color="FFFFFF")
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER_ALL
    ws.row_dimensions[r].height = 26
    for i, row in enumerate(rows):
        r += 1
        for j in range(1, ncols + 1):
            v = row[j - 1] if j - 1 < len(row) else ""
            if j - 1 in date_cols:
                v = as_date(v)
            elif j - 1 in money_cols:
                v = round(float(v), 2) if v not in (None, "") else None
            elif j - 1 in pct_cols:
                v = float(v) if v not in (None, "") else None
            cell = ws.cell(row=r, column=j, value=v)
            cell.font = Font(name=SONG, size=10.5)
            if j - 1 in date_cols:
                cell.number_format = DATE_FMT
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif j - 1 in money_cols:
                cell.number_format = CURRENCY_FMT
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif j - 1 in pct_cols:
                cell.number_format = PCT_FMT
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif j - 1 in center_cols:
                cell.alignment = Alignment(horizontal="center", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=(j - 1 in wrap_cols))
            cell.border = BORDER_BOTTOM
            if i % 2 == 1:
                cell.fill = ZEBRA_FILL
        ws.row_dimensions[r].height = 21 if not wrap_cols else 24
    if widths:
        for j, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(j)].width = w
    else:
        for j in range(1, ncols + 1):
            ws.column_dimensions[get_column_letter(j)].width = 16
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    if rows:
        ws.auto_filter.ref = f"A{header_row}:{get_column_letter(ncols)}{header_row + len(rows)}"


def table_workbook(title, headers, rows, widths=None, money_cols=(), date_cols=(), pct_cols=(),
                   sheet_name="数据", subtitle="", center_cols=(), wrap_cols=()) -> io.BytesIO:
    wb = Workbook()
    ws = wb.active
    ws.title = _safe_sheet_name(sheet_name)
    _fill_table_sheet(ws, title, headers, rows, widths, money_cols, date_cols, pct_cols, subtitle, center_cols, wrap_cols)
    return _save(wb)


def multi_table_workbook(sheets_spec) -> io.BytesIO:
    """sheets_spec: [{sheet_name,title,headers,rows,widths,money_cols,date_cols,pct_cols,subtitle,center_cols,wrap_cols}]"""
    wb = Workbook()
    wb.remove(wb.active)
    used = set()
    for spec in sheets_spec:
        ws = wb.create_sheet(_safe_sheet_name(spec.get("sheet_name") or spec.get("title") or "数据", used))
        ws.sheet_view.showGridLines = False
        _fill_table_sheet(ws, spec.get("title") or "数据", spec["headers"], spec["rows"],
                          spec.get("widths"), tuple(spec.get("money_cols", ())), tuple(spec.get("date_cols", ())),
                          tuple(spec.get("pct_cols", ())), spec.get("subtitle", ""),
                          tuple(spec.get("center_cols", ())), tuple(spec.get("wrap_cols", ())))
    if not wb.sheetnames:
        wb.create_sheet("数据")
    return _save(wb)


# ---------------------------------------------------------------------------
# 模块七：汇总统计导出（参照附件“年度统计”矩阵版式）
# ---------------------------------------------------------------------------

def summary_workbook(data: dict, period_label: str, sheet_name="费用收支统计") -> io.BytesIO:
    wb = Workbook()
    ws = wb.active
    ws.title = _safe_sheet_name(sheet_name)
    accounts = data["accounts"]
    na = len(accounts)
    # 列：类别 | 类型 | 各账户... | 报销登记 | 合计 | 占比
    col_cat, col_type = 1, 2
    col_acc_start = 3
    col_reimb = col_acc_start + na
    col_total = col_reimb + 1
    col_pct = col_total + 1
    ncols = col_pct

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
    c = ws.cell(row=1, column=1, value=data.get("title") or "费用收支统计")
    c.font = Font(name=SONG, size=18, bold=True, color=INK)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 36

    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=ncols)
    sub = f"统计区间：{period_label}    金额单位：元"
    cn = data.get("company_names") or []
    if len(cn) > 1:
        sub = f"公司：{'、'.join(cn)}    {sub}"
    c = ws.cell(row=2, column=1, value=sub)
    c.font = Font(name=SONG, size=10, color="5B6B7A")
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20

    header_row = 3
    groups = [g for g in (data.get("column_groups") or []) if g.get("account_ids")]
    grouped_header = data.get("mode") == "companies" and bool(groups)

    def header_style(cell):
        cell.font = Font(name=SONG, size=11, bold=True, color="FFFFFF")
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER_ALL

    data_row = header_row
    if grouped_header:
        # 两行表头：第 3 行公司名（跨该公司各账户列）、第 4 行该公司各银行账户
        for rr in (3, 4):
            for j in range(1, ncols + 1):
                header_style(ws.cell(row=rr, column=j))
        ws.cell(row=3, column=1).value = "类别"
        ws.merge_cells(start_row=3, start_column=1, end_row=4, end_column=1)
        ws.cell(row=3, column=2).value = "类型"
        ws.merge_cells(start_row=3, start_column=2, end_row=4, end_column=2)
        col = col_acc_start
        for g in groups:
            n = len(g["account_ids"])
            ws.cell(row=3, column=col).value = g["company_name"]
            if n > 1:
                ws.merge_cells(start_row=3, start_column=col, end_row=3, end_column=col + n - 1)
            col += n
        for k, h in enumerate(["报销登记（合计）", "合计", "占比"]):
            j = col_reimb + k
            ws.cell(row=3, column=j).value = h
            ws.merge_cells(start_row=3, start_column=j, end_row=4, end_column=j)
        for j, a in enumerate(accounts, start=col_acc_start):
            ws.cell(row=4, column=j).value = a["label"]
        ws.row_dimensions[3].height = 24
        ws.row_dimensions[4].height = 22
        data_row = 4
    else:
        headers = ["类别", "类型"] + [a["label"] for a in accounts] + ["报销登记", "合计", "占比"]
        for j, h in enumerate(headers, start=1):
            header_style(ws.cell(row=header_row, column=j, value=h))
        ws.row_dimensions[header_row].height = 28

    widths = [14, 16] + [19] * na + [16, 17, 10]
    for j, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(j)].width = w

    r = data_row

    def write_row(cat, typ, vals_acc, reimb, total, pct, style="data"):
        nonlocal r
        r += 1
        fill = None
        bold = False
        if style == "subtotal":
            fill = SUBTOTAL_FILL
            bold = True
        elif style == "total":
            fill = TOTAL_FILL
            bold = True
        elif style == "section":
            fill = SUBTOTAL_FILL
            bold = True
        values = [cat, typ] + list(vals_acc) + [reimb, total, pct]
        for j, v in enumerate(values, start=1):
            cell = ws.cell(row=r, column=j, value=v)
            cell.font = Font(name=SONG, size=10.5, bold=bold, color=INK)
            cell.border = BORDER_BOTTOM
            if j in (1, 2):
                cell.alignment = Alignment(horizontal="center" if j == 1 else "left", vertical="center")
            elif j == col_pct:
                cell.number_format = PCT_FMT
                cell.alignment = Alignment(horizontal="center", vertical="center")
            else:
                cell.number_format = CURRENCY_FMT
                cell.alignment = Alignment(horizontal="right", vertical="center")
            if fill is not None:
                cell.fill = fill
        ws.row_dimensions[r].height = 22
        return r

    # 支出分组
    for cat in data["expense_categories"]:
        start_row = r + 1
        for item in cat["rows"]:
            write_row("", item["name"], [item["accounts"].get(a["id"], 0) for a in accounts],
                      item["reimburse"], item["total"], item["pct"])
        write_row("小计", f"{cat['name']} 小计", [cat["subtotal_accounts"].get(a["id"], 0) for a in accounts],
                  cat["subtotal_reimburse"], cat["subtotal_total"], cat["pct"], style="subtotal")
        end_row = r
        ws.merge_cells(start_row=start_row, start_column=col_cat, end_row=end_row, end_column=col_cat)
        c = ws.cell(row=start_row, column=col_cat, value=cat["name"])
        c.font = Font(name=SONG, size=11, bold=True, color=INK)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        for rr in range(start_row + 1, end_row + 1):
            ws.cell(row=rr, column=col_cat).border = BORDER_BOTTOM
    exp = data["expense_total"]
    write_row("支出合计", "", [exp["accounts"].get(a["id"], 0) for a in accounts], exp["reimburse"], exp["total"], exp["pct"], style="total")

    # 收入分组
    inc_start = r + 1
    for item in data["income_rows"]:
        write_row("", item["name"], [item["accounts"].get(a["id"], 0) for a in accounts], None, item["total"], item["pct"])
    inc_end_items = r
    if inc_end_items >= inc_start:
        ws.merge_cells(start_row=inc_start, start_column=col_cat, end_row=inc_end_items, end_column=col_cat)
        c = ws.cell(row=inc_start, column=col_cat, value="收入")
        c.font = Font(name=SONG, size=11, bold=True, color=INK)
        c.alignment = Alignment(horizontal="center", vertical="center")
        for rr in range(inc_start + 1, inc_end_items + 1):
            ws.cell(row=rr, column=col_cat).border = BORDER_BOTTOM
    inc = data["income_total"]
    write_row("收入合计", "", [inc["accounts"].get(a["id"], 0) for a in accounts], None, inc["total"], inc["pct"], style="total")
    # 收入行的“报销登记”列显示为 -
    for rr in range(inc_start, r + 1):
        cell = ws.cell(row=rr, column=col_reimb)
        if cell.value is None:
            cell.value = "—"
            cell.alignment = Alignment(horizontal="center", vertical="center")

    # 净额
    net = data["net"]
    write_row("净额", "收入合计 - 支出合计", [net["accounts"].get(a["id"], 0) for a in accounts], None, net["total"], None, style="total")
    ws.merge_cells(start_row=r, start_column=col_reimb, end_row=r, end_column=col_reimb)

    ws.freeze_panes = ws.cell(row=data_row + 1, column=3)
    ws.sheet_view.showGridLines = False
    return _save(wb)


# ---------------------------------------------------------------------------
# 供应商对账 / 项目回款明细（按附件「供应商对账、项目回款模板.xlsx」版式）
# ---------------------------------------------------------------------------

R_INK = "14231F"
R_MUTED = "6F807A"
R_MUTED2 = "9AA8A3"
R_RED = "B5432F"
R_GREEN = "12756A"
R_AMBER = "7D5A22"
R_SLATE = "31443E"
R_LINK = "2A5D8F"
R_FILL_SEC = PatternFill("solid", fgColor="E7F0EC")
R_FILL_HEAD = PatternFill("solid", fgColor="EDF4F1")
R_MONEY = '"¥"#,##0.00_);[Red]\\("¥"#,##0.00\\)'
R_NUM = "#,##0.00"
R_RATE = "0.00%"
R_TAX = "0%"


def _rc(ws, r, c, v, size=12, bold=False, color=None, fmt=None, align=None, fill=None, wrap=False):
    cell = ws.cell(row=r, column=c, value=v)
    cell.font = Font(name=SONG, size=size, bold=bold, color=color)
    if fmt:
        cell.number_format = fmt
    if align:
        cell.alignment = Alignment(horizontal=align, vertical="center", wrap_text=wrap)
    else:
        cell.alignment = Alignment(vertical="center", wrap_text=wrap)
    if fill is not None:
        cell.fill = fill
    return cell


def _reconcile_section(ws, name, invoices, rows, summary, date_from="", date_to="") -> int:
    """写入「对账」sheet，返回最后一个使用行号。"""
    widths = {"A": 12.5, "B": 14.5, "C": 27, "D": 8.5, "E": 12.5, "F": 18, "G": 32,
              "H": 13, "I": 13.5, "J": 20, "K": 10, "L": 18}
    for col, w in widths.items():
        ws.column_dimensions[col].width = w
    summary = summary or {}
    inv_n = int(summary.get("invoice_count") or len(invoices))
    inv_amt = float(summary.get("invoice_amount") or 0)
    flow_n = int(summary.get("flow_count") or len(rows))
    flow_inc = float(summary.get("flow_income") or 0)
    flow_exp = float(summary.get("flow_expense") or 0)
    excluded = int(summary.get("excluded_count") or 0)
    debt = inv_amt - flow_exp + flow_inc

    ws.merge_cells("A1:L1")
    _rc(ws, 1, 1, f"对账 · {name}", size=17, bold=True, color=R_INK, align="left")
    ws.row_dimensions[1].height = 30
    sub = f"交易方名称与「{name}」匹配或已手动关联的流水 · 共 {flow_n} 笔"
    if excluded:
        sub += f" · 已自动过滤往来 / 工程款 {excluded} 笔"
    if date_from or date_to:
        sub += f" · 统计区间：{date_from or '最早'} 至 {date_to or '最新'}"
    ws.merge_cells("A2:L2")
    _rc(ws, 2, 1, sub, size=12, color=R_MUTED, align="left", wrap=True)
    ws.row_dimensions[2].height = 20

    # 统计区（3 行标签 / 4 行数值）
    _rc(ws, 3, 1, "进项发票张数", color=R_MUTED)
    ws.merge_cells("B3:E3")
    _rc(ws, 3, 2, "含税金额", color=R_MUTED, align="center")
    _rc(ws, 3, 6, "流水笔数", color=R_MUTED)
    _rc(ws, 3, 8, "收入合计", color=R_MUTED)
    _rc(ws, 3, 9, "支出合计", color=R_MUTED)
    _rc(ws, 3, 10, "欠款金额", bold=True, color=R_MUTED, align="center")
    _rc(ws, 4, 1, f"{inv_n}张", size=21, bold=True, color=R_INK)
    _rc(ws, 4, 2, round(inv_amt, 2), fmt=R_NUM)
    _rc(ws, 4, 6, f"{flow_n} 笔", size=21, bold=True, color=R_INK)
    _rc(ws, 4, 8, round(flow_inc, 2), color=R_SLATE, fmt=R_MONEY)
    _rc(ws, 4, 9, round(flow_exp, 2), color=R_SLATE, fmt=R_MONEY)
    _rc(ws, 4, 10, round(debt, 2), color=(R_RED if debt > 0.005 else R_SLATE), fmt=R_MONEY)
    ws.row_dimensions[4].height = 26
    if excluded:
        _rc(ws, 5, 6, f"已过滤往来 / 工程款 {excluded} 笔", color=R_MUTED2)
    if excluded:
        notice = (f"已按规则自动过滤类型为“往来”“工程款”的流水 {excluded} 笔；如需纳入其他交易方或上述被过滤类型的流水，"
                  "请在系统中点击“手动查询流水关联”进行手动关联（手动查询不屏蔽流水类型）。")
    else:
        notice = "流水为交易方名称匹配或已手动关联的记录，未过滤到类型为“往来”“工程款”的流水。"
    ws.merge_cells("A6:L6")
    _rc(ws, 6, 1, notice, color=R_MUTED, align="left")

    # 分区标题 + 表头
    ws.merge_cells("A7:D7")
    _rc(ws, 7, 1, "进项成本发票明细", fill=R_FILL_SEC, color=R_INK, align="center")
    ws.merge_cells("E7:L7")
    _rc(ws, 7, 5, "流水记录", fill=R_FILL_SEC, color=R_INK, align="center")
    heads = ["开票日期", "含税金额", "发票类型", "税率", "日期", "所属账户", "交易方名称",
             "收入", "支出", "明细", "类型", "关联"]
    for j, h in enumerate(heads, start=1):
        _rc(ws, 8, j, h, color=R_SLATE, fill=R_FILL_HEAD,
            align=("center" if j in (1, 4, 8, 9, 12) else None))
    ws.row_dimensions[8].height = 20

    n = max(len(invoices), len(rows), 1)
    for i in range(n):
        r = 9 + i
        ws.row_dimensions[r].height = 19
        if i < len(invoices):
            inv = invoices[i]
            d = as_date(inv.get("date"))
            if d not in (None, ""):
                _rc(ws, r, 1, d, size=13, color=R_SLATE, fmt=DATE_FMT, align="center")
            _rc(ws, r, 2, round(float(inv.get("amount_total") or 0), 2), size=13, color=R_RED, fmt=R_NUM)
            _rc(ws, r, 3, inv.get("invoice_type") or "", color=R_AMBER, wrap=True)
            rate = inv.get("tax_rate")
            if rate in (None, ""):
                _rc(ws, r, 4, "—", size=13, color=R_MUTED2, align="center")
            else:
                _rc(ws, r, 4, float(rate), size=13, color=R_INK, fmt=R_TAX, align="center")
        if i < len(rows):
            f = rows[i]
            d = as_date(f.get("date"))
            if d not in (None, ""):
                _rc(ws, r, 5, d, size=13, color=R_SLATE, fmt=DATE_FMT, align="center")
            _rc(ws, r, 6, f.get("account_label") or "", color=R_INK)
            _rc(ws, r, 7, f.get("counterparty") or "", color=R_INK, wrap=True)
            inc = float(f.get("income") or 0)
            exp = float(f.get("expense") or 0)
            if abs(inc) > 1e-9:
                _rc(ws, r, 8, round(inc, 2), size=13, color=R_GREEN, fmt=R_NUM)
            else:
                _rc(ws, r, 8, "—", size=13, color=R_MUTED2, align="center")
            if abs(exp) > 1e-9:
                _rc(ws, r, 9, round(exp, 2), size=13, color=R_RED, fmt=R_NUM)
            else:
                _rc(ws, r, 9, "—", size=13, color=R_MUTED2, align="center")
            _rc(ws, r, 10, f.get("detail") or "—", color=R_MUTED, wrap=True)
            _rc(ws, r, 11, f.get("type") or "—", color=R_MUTED)
            tag = "手动关联 取消关联" if f.get("linked") else "自动关联 取消关联"
            _rc(ws, r, 12, tag, color=R_LINK)
    return 8 + n


def reconcile_workbook(name, invoices, rows, summary, date_from="", date_to="") -> io.BytesIO:
    """供应商对账（「对账」sheet：统计 + 进项成本发票明细 / 流水记录左右并排）。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "对账"
    ws.sheet_view.showGridLines = False
    _reconcile_section(ws, name, invoices or [], rows or [], summary or {}, date_from, date_to)
    return _save(wb)


def _receipt_block(ws, start, block) -> int:
    """写入一个项目回款明细块（开票信息 / 回款信息左右并排），返回下一块起始行。"""
    code = block.get("code") or ""
    name = block.get("name") or ""
    invoices = block.get("invoices") or []
    flows = block.get("flows") or []
    s = block.get("summary") or {}
    inv_amt = float(s.get("invoice_amount") or 0)
    recv = float(s.get("received_amount") or 0)
    out = inv_amt - recv
    rate = (recv / inv_amt) if inv_amt else 0

    r = start
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=11)
    _rc(ws, r, 1, f"回款明细 · {code or '未分配项目'}", size=17, bold=True, color=R_INK, align="left")
    ws.row_dimensions[r].height = 28
    ws.merge_cells(start_row=r + 1, start_column=1, end_row=r + 1, end_column=11)
    _rc(ws, r + 1, 1, name or "（未命名项目）", size=13, color=R_MUTED, align="left")
    # 统计标签（第 3 行）与数值（第 4 行）
    _rc(ws, r + 2, 1, "开票金额", color=R_MUTED2)
    _rc(ws, r + 2, 3, "已收金额", color=R_MUTED2)
    _rc(ws, r + 2, 5, "未收金额", color=R_MUTED2)
    _rc(ws, r + 2, 7, "回款率", color=R_MUTED2)
    _rc(ws, r + 3, 1, round(inv_amt, 2), size=19, bold=True, color=R_INK, fmt=R_MONEY)
    _rc(ws, r + 3, 3, round(recv, 2), size=19, bold=True, color=R_GREEN, fmt=R_MONEY)
    _rc(ws, r + 3, 5, round(out, 2), size=19, bold=True, color=R_RED, fmt=R_MONEY)
    _rc(ws, r + 3, 7, round(rate, 6), color=R_SLATE, fmt=R_RATE)
    ws.row_dimensions[r + 3].height = 26
    _rc(ws, r + 4, 1, f"{len(invoices)} 张发票", color=R_MUTED)
    _rc(ws, r + 4, 3, "按收款日期落入区间", color=R_MUTED)
    # 分区标题（第 7 行）与表头（第 8 行）
    ws.merge_cells(start_row=r + 6, start_column=1, end_row=r + 6, end_column=4)
    _rc(ws, r + 6, 1, "开票信息", fill=R_FILL_SEC, color=R_INK, align="center")
    ws.merge_cells(start_row=r + 6, start_column=5, end_row=r + 6, end_column=11)
    _rc(ws, r + 6, 5, "回款信息", fill=R_FILL_SEC, color=R_INK, align="center")
    heads = ["开票日期", "发票号码", "购买方单位名称", "开票金额（含税）",
             "日期", "所属账户（公司）", "交易方名称", "收入金额", "明细", "类型", "关联"]
    for j, h in enumerate(heads, start=1):
        _rc(ws, r + 7, j, h, color=R_SLATE, fill=R_FILL_HEAD,
            align=("center" if j in (1, 2, 3, 4, 8, 11) else None))
    ws.row_dimensions[r + 7].height = 20
    src_tag = {"auto": "自动关联", "flow": "手动关联", "manual": "手工录入"}
    n = max(len(invoices), len(flows), 1)
    for i in range(n):
        rr = r + 8 + i
        ws.row_dimensions[rr].height = 19
        if i < len(invoices):
            inv = invoices[i]
            d = as_date(inv.get("date") or inv.get("receipt_date"))
            if d not in (None, ""):
                _rc(ws, rr, 1, d, size=13, color=R_SLATE, fmt=DATE_FMT, align="center")
            _rc(ws, rr, 2, str(inv.get("invoice_no") or ""), size=12, color=R_SLATE, align="center")
            _rc(ws, rr, 3, inv.get("buyer") or "", align="center", wrap=True)
            _rc(ws, rr, 4, round(float(inv.get("amount") or 0), 2), size=13, color=R_SLATE,
                fmt=R_NUM, align="center")
        if i < len(flows):
            f = flows[i]
            d = as_date(f.get("receipt_date") or f.get("flow_date") or f.get("date"))
            if d not in (None, ""):
                _rc(ws, rr, 5, d, size=13, color=R_SLATE, fmt=DATE_FMT, align="center")
            _rc(ws, rr, 6, f.get("account_label") or "", color=R_INK)
            _rc(ws, rr, 7, f.get("counterparty") or "", color=R_INK, wrap=True)
            _rc(ws, rr, 8, round(float(f.get("amount") or 0), 2), size=13, color=R_GREEN, fmt=R_NUM)
            _rc(ws, rr, 9, f.get("detail") or "—", color=R_MUTED, wrap=True)
            _rc(ws, rr, 10, f.get("type") or "—", color=R_MUTED)
            _rc(ws, rr, 11, src_tag.get(f.get("source"), "手工录入"), color=R_LINK)
    return r + 8 + n + 7  # 块间空 7 行


def collection_detail_workbook(blocks, summary_spec=None, invoice_spec=None) -> io.BytesIO:
    """项目回款导出：项目回款统计（数据表）+ 开票明细（数据表）+ 回款明细（模板分块版式）。"""
    wb = Workbook()
    wb.remove(wb.active)
    if summary_spec:
        ws = wb.create_sheet("项目回款统计")
        ws.sheet_view.showGridLines = False
        _fill_table_sheet(ws, summary_spec.get("title") or "项目回款统计", summary_spec["headers"],
                          summary_spec["rows"], summary_spec.get("widths"),
                          tuple(summary_spec.get("money_cols", ())), tuple(summary_spec.get("date_cols", ())),
                          tuple(summary_spec.get("pct_cols", ())), summary_spec.get("subtitle", ""),
                          tuple(summary_spec.get("center_cols", ())), tuple(summary_spec.get("wrap_cols", ())))
    if invoice_spec:
        ws = wb.create_sheet("开票明细")
        ws.sheet_view.showGridLines = False
        _fill_table_sheet(ws, invoice_spec.get("title") or "项目开票明细", invoice_spec["headers"],
                          invoice_spec["rows"], invoice_spec.get("widths"),
                          tuple(invoice_spec.get("money_cols", ())), tuple(invoice_spec.get("date_cols", ())),
                          tuple(invoice_spec.get("pct_cols", ())), invoice_spec.get("subtitle", ""),
                          tuple(invoice_spec.get("center_cols", ())), tuple(invoice_spec.get("wrap_cols", ())))
    ws = wb.create_sheet("回款明细")
    ws.sheet_view.showGridLines = False
    widths = {"A": 22, "B": 16, "C": 28, "D": 18, "E": 14.5, "F": 20, "G": 26,
              "H": 14.5, "I": 16, "J": 10, "K": 14}
    for col, w in widths.items():
        ws.column_dimensions[col].width = w
    r = 1
    for b in (blocks or []):
        r = _receipt_block(ws, r, b)
    if not blocks:
        _rc(ws, 1, 1, "暂无回款明细", size=14, color=R_MUTED)
    if not wb.sheetnames:
        wb.create_sheet("回款明细")
    return _save(wb)


# ---------------------------------------------------------------------------
# 业务部：招投标一览表（版式与附件《招投标一览表.xlsx》投标信息汇总表一致）
# ---------------------------------------------------------------------------

_BID_HEADERS = ["序号", "日期", "时间", "项目名称", "区域", "业主单位", "控制价", "中标价",
                "是否参与", "投标单位", "中标单位", "备注", "报名费", "保函费", "标书费", "资质费"]
_BID_WIDTHS = {"A": 5.375, "B": 12.125, "C": 7.875, "D": 69.0, "E": 8.5, "F": 28.375,
               "G": 15.875, "H": 14.0, "I": 6.375, "J": 10.875, "K": 17.75, "L": 13.375,
               "M": 5.375, "N": 5.375, "O": 5.375, "P": 5.375, "Q": 9.0}


def _bid_date_text(s) -> str:
    """YYYY-MM-DD → 原表习惯的 2023.1.19 文本；其它文本原样保留。"""
    s = str(s or "").strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        try:
            y, m, d = int(s[:4]), int(s[5:7]), int(s[8:10])
            return f"{y}.{m}.{d}"
        except ValueError:
            return s
    return s


def _bid_time_value(s):
    s = str(s or "").strip()
    if not s:
        return ""
    try:
        return datetime.strptime(s[:5], "%H:%M").time()
    except ValueError:
        return s


def bidding_workbook(rows) -> io.BytesIO:
    """rows: 招投标记录列表（字段与 bids 表一致），按当前顺序写入。"""
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = Workbook()
    ws = wb.active
    ws.title = "投标信息汇总表"
    for col, w in _BID_WIDTHS.items():
        ws.column_dimensions[col].width = w

    black = Side(style="thin", color="FF000000")
    border = Border(left=black, right=black, top=black, bottom=black)
    blue_fill = PatternFill("solid", fgColor="FF00B0F0")
    money_fmt = "0.00_);[Red]\\(0.00\\)"

    # 第 1 行：标题（A1:L1 安徽交科招投标一览表；M1:P1 拟投标费用）
    ws.merge_cells("A1:L1")
    ws.merge_cells("M1:P1")
    ws["A1"] = "安徽交科招投标一览表"
    ws["M1"] = "拟投标费用"
    for col in range(1, 17):
        cell = ws.cell(row=1, column=col)
        cell.font = Font(name=SONG, size=12, bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = Border(bottom=black)
    ws.row_dimensions[1].height = 27.95

    # 第 2 行：表头（A~L 蓝底加粗，M~P 无底色）
    for j, h in enumerate(_BID_HEADERS, start=1):
        cell = ws.cell(row=2, column=j, value=h)
        cell.font = Font(name=SONG, size=12, bold=(j <= 12))
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=(j == 4))
        cell.border = border
        if j <= 12:
            cell.fill = blue_fill
    ws.cell(row=2, column=2).number_format = "mm-dd-yy"
    ws.row_dimensions[2].height = 33.75

    # 数据行（第 3 行起）
    r = 3
    for idx, b in enumerate(rows or [], start=1):
        vals = [
            "=ROW()-2",
            _bid_date_text(b.get("date")),
            _bid_time_value(b.get("time")),
            b.get("project_name") or "",
            b.get("region") or "",
            b.get("owner_unit") or "",
            b.get("control_price"),
            b.get("bid_price"),
            b.get("participated") or "",
            b.get("bidder_unit") or "",
            b.get("winner_unit") or "",
            b.get("remark") or "",
            b.get("signup_fee"),
            b.get("guarantee_fee"),
            b.get("bid_doc_fee"),
            b.get("qualification_fee"),
        ]
        for j, v in enumerate(vals, start=1):
            cell = ws.cell(row=r, column=j, value=v)
            cell.font = Font(name=SONG, size=10)
            cell.border = border
            if j == 1:
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif j == 2:
                cell.number_format = "mm-dd-yy"
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif j == 3:
                cell.number_format = "h:mm"
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif j == 4:
                cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            elif j in (7, 8):
                cell.number_format = money_fmt
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif j in (5, 6, 9, 10, 11, 12):
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=(j in (6, 10, 11, 12)))
            else:  # M~P 拟投标费用
                cell.alignment = Alignment(horizontal="center", vertical="center")
            # 空金额不写成 0，保持空白
            if j in (7, 8, 13, 14, 15, 16) and v is None:
                cell.value = None
        ws.row_dimensions[r].height = 27.95
        r += 1

    # 是否参与下拉（是 / 否 / 弃），与附件一致：T1:T3 存放选项
    for i, opt in enumerate(("是", "否", "弃"), start=1):
        tc = ws.cell(row=i, column=20, value=opt)
        tc.font = Font(name=SONG, size=12 if i < 3 else 10)
        tc.alignment = Alignment(horizontal="center", vertical="center")
    if r > 3:
        dv = DataValidation(type="list", formula1="$T$1:$T$3", allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(f"I3:I{r - 1}")
        ws.auto_filter.ref = f"A2:P{r - 1}"
    ws.freeze_panes = "A3"
    return _save(wb)


# ---------------------------------------------------------------------------
# 借账还款明细表（v1.4.2，版式对应《借账还款明细表.xlsx》并新增 3% 计息列）
# ---------------------------------------------------------------------------

_LOAN_HEADERS = [
    "序号", "借款人", "借款日期", "借款金额", "还款日期", "还款金额", "结息时间/天",
    "年利率（自定义填写）", "产生利息", "利息合计", "剩余借款合计",
    "按年利率3%计算未还款金额截止今日已产生利息", "备注",
]
_LOAN_WIDTHS = [6.0, 14.0, 12.5, 14.0, 12.5, 14.0, 10.5, 16.5, 11.5, 12.0, 13.0, 26.0, 22.0]
_LOAN_FONT = "等线"


def loans_workbook(groups, totals, today_str, company_name="") -> io.BytesIO:
    """groups/totals 为 routes_loans._build_groups 的计算结果。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "借账还款明细表"
    ncols = len(_LOAN_HEADERS)
    for j, w in enumerate(_LOAN_WIDTHS, start=1):
        ws.column_dimensions[get_column_letter(j)].width = w

    black = Side(style="thin", color="FF000000")
    border = Border(left=black, right=black, top=black, bottom=black)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    money_fmt = "#,##0.00"
    calc_fmt = "0.00"
    date_fmt = "mm-dd-yy"

    # 标题
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
    c = ws.cell(row=1, column=1, value="借账还款明细表")
    c.font = Font(name=_LOAN_FONT, size=16, bold=True)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28.5

    # 表头
    for j, h in enumerate(_LOAN_HEADERS, start=1):
        cell = ws.cell(row=2, column=j, value=h)
        cell.font = Font(name=_LOAN_FONT, size=11, bold=True)
        cell.alignment = center
        cell.border = border
    ws.row_dimensions[2].height = 42.75

    bold_font = Font(name=_LOAN_FONT, size=11, bold=True)
    base_font = Font(name=_LOAN_FONT, size=11)
    r = 3
    for g in groups or []:
        rows = g.get("rows") or []
        if not rows:
            continue
        start = r
        for row in rows:
            for j in range(1, ncols + 1):
                cell = ws.cell(row=r, column=j)
                cell.font = base_font
                cell.border = border
                cell.alignment = center
            if row.get("kind") == "borrow":
                if row.get("loan_date"):
                    ws.cell(row=r, column=3, value=as_date(row["loan_date"])).number_format = date_fmt
                if row.get("loan_amount") is not None:
                    ws.cell(row=r, column=4, value=round(float(row["loan_amount"]), 2)).number_format = money_fmt
            else:
                if row.get("repay_date"):
                    ws.cell(row=r, column=5, value=as_date(row["repay_date"])).number_format = date_fmt
                if row.get("repay_amount") is not None:
                    ws.cell(row=r, column=6, value=round(float(row["repay_amount"]), 2)).number_format = money_fmt
                if row.get("days") is not None:
                    ws.cell(row=r, column=7, value=int(row["days"])).number_format = "0"
                if row.get("rate") is not None:
                    ws.cell(row=r, column=8, value=float(row["rate"])).number_format = "0.00%"
                if row.get("interest") is not None:
                    ws.cell(row=r, column=9, value=round(float(row["interest"]), 2)).number_format = calc_fmt
            if row.get("note"):
                nc = ws.cell(row=r, column=13, value=row["note"])
                nc.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            ws.row_dimensions[r].height = 23.25
            r += 1
        end = r - 1
        # 组内合并列：序号 / 借款人 / 利息合计 / 剩余借款合计 / 3% 计息
        group_cells = (
            (1, g.get("seq")),
            (2, g.get("borrower") or ""),
            (10, round(float(g.get("interest_total") or 0), 2)),
            (11, round(float(g.get("remaining_total") or 0), 2)),
            (12, round(float(g.get("interest3_total") or 0), 2)),
        )
        for col, val in group_cells:
            if end > start:
                ws.merge_cells(start_row=start, start_column=col, end_row=end, end_column=col)
            cell = ws.cell(row=start, column=col, value=val)
            cell.font = base_font
            cell.alignment = center
            cell.border = border
            if col in (10, 11, 12):
                cell.number_format = calc_fmt

    # 总计行
    tr = r
    for j in range(1, ncols + 1):
        cell = ws.cell(row=tr, column=j)
        cell.font = bold_font
        cell.border = border
        cell.alignment = center
        cell.fill = PatternFill("solid", fgColor="F2F2F2")
    ws.merge_cells(start_row=tr, start_column=1, end_row=tr, end_column=2)
    ws.cell(row=tr, column=1, value="总计").font = bold_font
    ws.cell(row=tr, column=1).alignment = center
    tvals = {
        4: (totals or {}).get("borrow_total", 0),
        6: (totals or {}).get("repay_total", 0),
        10: (totals or {}).get("interest_total", 0),
        11: (totals or {}).get("remaining_total", 0),
        12: (totals or {}).get("interest3_total", 0),
    }
    for col, val in tvals.items():
        cell = ws.cell(row=tr, column=col, value=round(float(val or 0), 2))
        cell.font = bold_font
        cell.alignment = center
        cell.number_format = calc_fmt if col >= 10 else money_fmt
    ws.row_dimensions[tr].height = 21.75

    # 说明
    nr = tr + 2
    ws.merge_cells(start_row=nr, start_column=1, end_row=nr, end_column=ncols)
    note_parts = []
    if company_name:
        note_parts.append(f"公司：{company_name}")
    note_parts.append(
        "借款日期、借款金额直接搜索选择勾选流水转出金额，还款日期、还款金额直接搜索选择勾选流水转入，"
        "结息时间、利息根据填写的利率自动计算。"
    )
    note_parts.append(
        f"按年利率3%计算未还款金额截止今日已产生利息：先借先还冲减已还款本金后，"
        f"剩余未还本金自借款日起按年利率 3% 计至统计截止日期 {today_str or ''}（天数 ÷ 365）。"
    )
    nc = ws.cell(row=nr, column=1, value="　".join(note_parts))
    nc.font = Font(name=_LOAN_FONT, size=10)
    nc.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws.row_dimensions[nr].height = 42.0

    ws.freeze_panes = "A3"
    return _save(wb)
