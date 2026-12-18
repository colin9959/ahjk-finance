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
