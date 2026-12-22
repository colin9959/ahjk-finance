# -*- coding: utf-8 -*-
"""银行流水、日常流水表、项目编码表、报销表、电子发票 PDF、招标公告的识别解析。"""
import csv
import io
import re
import unicodedata
import zipfile
from datetime import date, datetime, time, timedelta
from html import unescape
from html.parser import HTMLParser

import pdfplumber
import xlrd
from openpyxl import load_workbook

# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def clean_text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        # 账号等长数字被读成浮点时的保护（仅用于文本展示字段）
        v = int(v)
    s = str(v).replace("\u3000", " ").replace("\xa0", " ")
    s = s.replace("\t", " ").replace("\r", " ").replace("\n", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def clean_name(v) -> str:
    return clean_text(v).strip(" \t\r\n\"'“”")


def to_float(v) -> float:
    if v is None:
        return 0.0
    if isinstance(v, (int, float)):
        try:
            if isinstance(v, float) and (v != v):
                return 0.0
        except Exception:
            pass
        return float(v)
    s = str(v).strip().replace(",", "").replace("¥", "").replace("￥", "").replace(" ", "")
    if not s or s in ("-", "--", "/", "—"):
        return 0.0
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1]
    try:
        val = float(s)
    except ValueError:
        return 0.0
    return -val if neg else val


def parse_date(v) -> str:
    """任意常见日期格式 -> YYYY-MM-DD；无法识别返回 ''。"""
    if v is None or v == "":
        return ""
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, date):
        return v.strftime("%Y-%m-%d")
    s = clean_text(v)
    if not s:
        return ""
    # Excel 序列号（作为字符串出现时）
    if re.fullmatch(r"\d{5}(\.\d+)?", s):
        try:
            d = datetime(1899, 12, 30) + timedelta(days=float(s))
            if 1990 <= d.year <= 2100:
                return d.strftime("%Y-%m-%d")
        except Exception:
            pass
    m = re.search(r"(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).strftime("%Y-%m-%d")
        except ValueError:
            return ""
    m = re.match(r"^(\d{4})(\d{2})(\d{2})(?!\d)", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).strftime("%Y-%m-%d")
        except ValueError:
            return ""
    return ""


def parse_datetime_key(v, time_text="") -> str:
    """生成用于排序的日期时间字符串。"""
    d = parse_date(v)
    if not d:
        return ""
    t = clean_text(time_text)
    m = re.search(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", t)
    if isinstance(v, datetime) and not time_text:
        return v.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(v, str) and re.search(r"\d{1,2}:\d{2}", v) and not time_text:
        m2 = re.search(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", v)
        if m2:
            return f"{d} {int(m2.group(1)):02d}:{m2.group(2)}:{m2.group(3) or '00'}"
    if m:
        return f"{d} {int(m.group(1)):02d}:{m.group(2)}:{m.group(3) or '00'}"
    return d


def normalize_name(name: str) -> str:
    """单位名称比对归一化：全半角统一、去空白、去首尾标点。"""
    s = unicodedata.normalize("NFKC", str(name or ""))
    s = re.sub(r"\s+", "", s)
    s = s.strip("　 \"'“”‘’·.,，。;；:：")
    return s.lower()


def fmt_percent(rate) -> str:
    if rate is None or rate == "":
        return ""
    try:
        r = float(rate)
    except (TypeError, ValueError):
        return str(rate)
    return f"{round(r * 100, 4):g}%"


# ---------------------------------------------------------------------------
# 表格文件读取（xlsx / xls / csv / 伪装成 xls 的 html）
# ---------------------------------------------------------------------------

class _HTMLTableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables = []
        self._table = None
        self._row = None
        self._cell = None

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "table":
            self._table = []
        elif tag == "tr" and self._table is not None:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in ("td", "th") and self._cell is not None:
            self._row.append("".join(self._cell).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self._table.append(self._row)
            self._row = None
        elif tag == "table" and self._table is not None:
            self.tables.append(self._table)
            self._table = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def _decode_text(data: bytes) -> str:
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except Exception:
            pass
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig", errors="replace")
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("gb18030", errors="replace")


def _read_csv_rows(data: bytes):
    text = _decode_text(data)
    sample = text[:4096]
    delim = ","
    try:
        if sample.count("\t") > sample.count(",") and sample.count("\t") > 5:
            delim = "\t"
        elif sample.count(",") < 2 and ";" in sample:
            delim = ";"
    except Exception:
        pass
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    return [list(r) for r in rows]


def read_tabular(filename: str, data: bytes):
    """返回 [{name, rows}]；自动判断 xlsx / xls / csv / html。"""
    ext = (filename or "").lower().rsplit(".", 1)[-1] if "." in (filename or "") else ""
    sheets = []
    if data[:2] == b"PK":
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        for ws in wb.worksheets:
            rows = [list(r) for r in ws.iter_rows(values_only=True)]
            sheets.append({"name": ws.title, "rows": rows})
        try:
            wb.close()
        except Exception:
            pass
        return sheets
    if data[:4] == b"\xd0\xcf\x11\xe0":
        wb = xlrd.open_workbook(file_contents=data)
        for sh in wb.sheets():
            rows = []
            for r in range(sh.nrows):
                vals = []
                for c in range(sh.ncols):
                    cell = sh.cell(r, c)
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        try:
                            vals.append(xlrd.xldate_as_datetime(cell.value, wb.datemode))
                        except Exception:
                            vals.append(cell.value)
                    elif cell.ctype == xlrd.XL_CELL_EMPTY:
                        vals.append("")
                    else:
                        vals.append(cell.value)
                rows.append(vals)
            sheets.append({"name": sh.name, "rows": rows})
        return sheets
    head = data[:2000].lstrip().lower()
    if ext in ("html", "htm") or head.startswith(b"<") or b"<table" in head:
        txt = _decode_text(data)
        parser = _HTMLTableParser()
        parser.feed(txt)
        for i, t in enumerate(parser.tables, start=1):
            sheets.append({"name": f"Sheet{i}", "rows": t})
        if sheets:
            return sheets
    # 默认 csv / 文本
    sheets.append({"name": "CSV", "rows": _read_csv_rows(data)})
    return sheets


# ---------------------------------------------------------------------------
# 类型自动推断
# ---------------------------------------------------------------------------

TYPE_RULES = [
    # (类型, 关键词列表)
    ("利息", ["结息", "存款利息", "利息收入", "活期利息"]),
    ("手续费", ["手续费", "短信费", "短信收费", "年费", "账户管理费", "工本费", "汇划费", "电子汇划", "企业网银", "网银服务", "结算套餐", "收费"]),
    ("预缴税款", ["预缴", "预交税", "预缴税"]),
    ("税款缴纳", ["缴税", "个人所得税", "企业所得税", "增值税", "附加税", "印花税", "房产税", "土地使用税", "税款", "税务局", "国家金库", "财政"]),
    ("社保", ["社保", "社会保险", "养老保险", "医疗保险", "失业保险", "工伤保险", "生育保险", "公积金"]),
    ("融资费", ["融资费", "融资", "贷款利息", "借款利息"]),
    ("还贷款", ["归还贷款", "还贷", "偿还贷款", "贷款还款", "还款"]),
    ("贷款", ["发放贷款", "贷款发放", "银行放款", "贷款"]),
    ("工资", ["工资", "代发工资", "薪资", "奖金"]),
    ("报销", ["报销"]),
]


def guess_type(counterparty: str, detail: str, income: float, expense: float, extra_text: str = "") -> str:
    text = " ".join([str(detail or ""), str(counterparty or ""), str(extra_text or "")])
    if income > 0 and any(k in text for k in ("结息", "存款利息", "利息收入", "活期利息")):
        return "利息"
    for t, kws in TYPE_RULES:
        if t == "利息":
            continue
        if any(k in text for k in kws):
            if t == "手续费" and "手续费" in text and income > 0:
                # 收入方向不太可能是手续费支出
                continue
            if t == "贷款" and expense > 0:
                # 支出中的“贷款”更可能是还贷款
                if any(k in text for k in ("还", "归还", "偿还", "扣款")):
                    return "还贷款"
            if t == "还贷款" and income > 0:
                continue
            return t
    if income > 0 and any(k in text for k in ("退税", "退款", "退回", "返还")):
        return "退税退款"
    return "往来"


# ---------------------------------------------------------------------------
# 银行流水解析
# ---------------------------------------------------------------------------

def _hdr_norm(v) -> str:
    s = unicodedata.normalize("NFKC", str(v or ""))
    s = re.sub(r"\s+", "", s)
    return s.lower()


def _find_col(headers, exact=(), contains=(), exclude=()):
    for i, h in enumerate(headers):
        if any(h == e for e in exact):
            return i
    for i, h in enumerate(headers):
        if any(c in h for c in contains) and not any(x in h for x in exclude):
            return i
    return None


def _detect_bank_name(filename: str, context_text: str) -> str:
    text = (filename or "") + " " + context_text
    patterns = [
        ("徽商银行", ["徽商银行", "徽商"]),
        ("建设银行", ["建设银行", "建行", "CCB"]),
        ("中国银行", ["中国银行", "中行", "BOC"]),
        ("工商银行", ["工商银行", "工行", "ICBC"]),
        ("农业银行", ["农业银行", "农行", "ABC"]),
        ("交通银行", ["交通银行", "交行", "BOCOM"]),
        ("招商银行", ["招商银行", "招行", "CMB"]),
        ("邮储银行", ["邮储银行", "邮政储蓄", "邮储"]),
        ("浦发银行", ["浦发银行", "浦发"]),
        ("中信银行", ["中信银行"]),
        ("兴业银行", ["兴业银行"]),
        ("民生银行", ["民生银行"]),
        ("光大银行", ["光大银行"]),
        ("平安银行", ["平安银行"]),
        ("华夏银行", ["华夏银行"]),
        ("广发银行", ["广发银行"]),
    ]
    for name, kws in patterns:
        for kw in kws:
            if kw.lower() in text.lower():
                return name
    return "银行流水"


def _map_bank_header(row):
    h = [_hdr_norm(x) for x in row]
    if len([x for x in h if x]) < 3:
        return None
    mapping = {}

    # 日期列：优先交易时间/交易日期，其次记账日期/入账日期/日期
    mapping["date"] = _find_col(h, exact=("交易时间", "交易日期", "记账日期", "入账日期", "日期"),
                                contains=("交易时间", "交易日期", "记账日期", "入账日期"),
                                exclude=("起息", "查询", "打印", "下载"))
    if mapping["date"] is None:
        mapping["date"] = _find_col(h, exact=("日期",), contains=("日期",), exclude=("起息", "查询", "打印", "下载"))
    mapping["time_sep"] = _find_col(h, exact=("交易时间",), contains=("交易时间",))
    if mapping["date"] is not None and mapping["date"] != mapping["time_sep"]:
        mapping["time_sep"] = mapping["time_sep"] if mapping["time_sep"] is not None and "日期" in h[mapping["time_sep"]] else None

    # 收入 / 支出列
    mapping["income"] = _find_col(h, exact=("贷方发生额", "收入金额", "收入", "贷方金额", "存入金额", "收款金额"),
                                  contains=("贷方发生额", "收入金额", "贷方金额", "存入金额", "收款金额", "收入"),
                                  exclude=("笔数", "借方"))
    mapping["expense"] = _find_col(h, exact=("借方发生额", "支出金额", "支出", "借方金额", "支取金额", "付款金额"),
                                   contains=("借方发生额", "支出金额", "借方金额", "支取金额", "付款金额", "支出"),
                                   exclude=("笔数", "贷方"))
    # 单列金额
    mapping["amount"] = _find_col(h, exact=("交易金额", "发生额", "金额"), contains=("交易金额", "发生额"),
                                  exclude=("借方", "贷方", "余额", "收入", "支出", "笔数", "总额"))
    if mapping["income"] is None and mapping["expense"] is None and mapping["amount"] is None:
        # 通用“金额”列兜底（非余额、非笔数）
        mapping["amount"] = _find_col(h, exact=("金额",), contains=("金额",), exclude=("余额", "借方", "贷方", "收入", "支出", "笔数", "总额", "税额", "费"))
    if mapping["date"] is None:
        return None
    if mapping["income"] is None and mapping["expense"] is None and mapping["amount"] is None:
        return None

    mapping["balance"] = _find_col(h, exact=("交易后余额", "账户余额", "余额", "当前余额"),
                                   contains=("交易后余额", "账户余额", "余额"), exclude=("笔数", "起息"))
    if mapping["balance"] is None:
        mapping["balance"] = _find_col(h, exact=("余额",), contains=("余额",))

    # 对方户名
    mapping["cp_single"] = _find_col(h, exact=("对方户名", "对方名称", "交易对方", "对方单位名称", "对方账户名称", "对方姓名"),
                                     contains=("对方户名", "对方名称", "交易对方", "对方单位名称", "对方账户名称", "对方姓名"),
                                     exclude=("账号", "账户", "行", "机构"))
    mapping["cp_payee"] = _find_col(h, exact=("收款人名称", "收款方名称", "收款人户名"),
                                    contains=("收款人名称", "收款方名称", "收款人户名"))
    mapping["cp_payer"] = _find_col(h, exact=("付款人名称", "付款方名称", "付款人户名"),
                                    contains=("付款人名称", "付款方名称", "付款人户名"))

    # 摘要等文本列
    def _text_col(*names):
        for n in names:
            idx = _find_col(h, exact=(n,), contains=(n,))
            if idx is not None:
                return idx
        return None

    mapping["purpose"] = _text_col("用途")
    mapping["remark"] = _text_col("交易附言", "附言")
    mapping["memo"] = _text_col("备注")
    mapping["summary"] = _text_col("摘要", "交易摘要")
    mapping["biz"] = _text_col("业务类型", "交易类型")
    mapping["direction"] = _find_col(h, exact=("借贷标志", "收支标志", "交易方向", "借贷方向", "收付标志"),
                                     contains=("借贷标志", "收支标志", "交易方向", "借贷方向", "收付标志"))
    mapping["account_no"] = _find_col(h, exact=("账号", "交易卡号", "付款人账号", "查询账号"), contains=("账号", "交易卡号", "卡号"))
    mapping["account_name"] = _find_col(h, exact=("账户名称", "户名", "账户名", "付款人名称"), contains=("账户名称", "户名"))

    mapping["kind"] = "split" if (mapping["income"] is not None or mapping["expense"] is not None) else "signed"
    if mapping["kind"] == "split" and mapping["income"] is None:
        mapping["income"] = None
    return mapping


def _cell(row, idx):
    if idx is None or idx >= len(row):
        return ""
    return row[idx]


def _clean_cell(row, idx):
    return clean_text(_cell(row, idx))


def _extract_meta(rows, header_idx):
    """从表头之前的说明行里提取账号、户名、查询区间。"""
    hints = {"account_no": "", "account_name": "", "period": ""}
    for r in rows[:header_idx]:
        cells = [clean_text(x) for x in r]
        for i, c in enumerate(cells):
            if not c:
                continue
            val = cells[i + 1] if i + 1 < len(cells) else ""
            if not hints["account_no"] and ("账号" in c or "卡号" in c) and "查询" in c:
                hints["account_no"] = val
            elif not hints["account_no"] and c in ("账号", "交易卡号", "查询账号"):
                hints["account_no"] = val
            elif not hints["account_name"] and ("户名" in c or "账户名称" in c):
                hints["account_name"] = val
            elif not hints["period"] and ("查询" in c and ("时间" in c or "日期" in c or "区间" in c or "范围" in c)):
                hints["period"] = val
    # 单行 "查询账号,181***644"
    if not hints["account_no"]:
        for r in rows[:header_idx]:
            cells = [clean_text(x) for x in r]
            for i, c in enumerate(cells):
                if "查询账号" in c and i + 1 < len(cells) and cells[i + 1]:
                    hints["account_no"] = cells[i + 1]
                    break
            if hints["account_no"]:
                break
    return hints


def parse_bank_file(filename: str, data: bytes):
    sheets = read_tabular(filename, data)
    best = None
    for sh in sheets:
        rows = sh["rows"]
        for ridx, row in enumerate(rows[:40]):
            m = _map_bank_header(row)
            if not m:
                continue
            # 必须含有像样的表头名（防止把数据行误判）
            text_hdr = " ".join(_hdr_norm(x) for x in row)
            if not any(k in text_hdr for k in ("日期", "时间")):
                continue
            score = 0
            if "余额" in text_hdr:
                score += 2
            if any(k in text_hdr for k in ("对方", "收款人", "付款人")):
                score += 2
            if any(k in text_hdr for k in ("借方", "贷方", "金额")):
                score += 2
            if any(k in text_hdr for k in ("摘要", "用途", "附言", "备注")):
                score += 1
            if best is None or score > best["score"]:
                best = {"sheet": sh["name"], "rows": rows, "header_idx": ridx, "header": row, "map": m, "score": score}
    if not best:
        raise ValueError("未能识别该银行流水格式：请确认文件包含日期、收入/支出（或交易金额）、对方户名等列。")

    rows = best["rows"]
    header = best["header"]
    mapping = best["map"]
    h_norm = [_hdr_norm(x) for x in header]
    meta = _extract_meta(rows, best["header_idx"])

    # 识别银行
    context_parts = []
    for r in rows[:best["header_idx"] + 1]:
        context_parts.append(" ".join(clean_text(x) for x in r))
    for r in rows[best["header_idx"] + 1:best["header_idx"] + 6]:
        context_parts.append(" ".join(clean_text(x) for x in r[:12]))
    context = " ".join(context_parts)
    bank = _detect_bank_name(filename, context)

    # 账号/户名补充：从数据行取表头中的账号/账户名称
    if not meta["account_no"] and mapping.get("account_no") is not None:
        for r in rows[best["header_idx"] + 1:]:
            v = _clean_cell(r, mapping["account_no"])
            if v:
                meta["account_no"] = v
                break
    if not meta["account_name"] and mapping.get("account_name") is not None:
        for r in rows[best["header_idx"] + 1:]:
            v = _clean_cell(r, mapping["account_name"])
            if v:
                meta["account_name"] = v
                break

    parsed = []
    skipped = 0
    for ridx in range(best["header_idx"] + 1, len(rows)):
        r = rows[ridx]
        if not any(clean_text(x) for x in r):
            continue
        raw_date = _cell(r, mapping["date"])
        d = parse_date(raw_date)
        if not d:
            skipped += 1
            continue
        # 跳过“合计/总计”行
        joined_short = " ".join(clean_text(x) for x in r[:8])
        if any(k in joined_short for k in ("合计", "总计", "小计", "总笔数")) and not re.search(r"\d", clean_text(raw_date)):
            skipped += 1
            continue

        income = expense = 0.0
        if mapping["kind"] == "split":
            income = max(to_float(_cell(r, mapping["income"])), 0.0) if mapping["income"] is not None else 0.0
            expense = max(to_float(_cell(r, mapping["expense"])), 0.0) if mapping["expense"] is not None else 0.0
            # 某些银行借方列用负数
            if expense < 0:
                expense = abs(expense)
            signed_amount = income - expense
        else:
            signed_amount = to_float(_cell(r, mapping["amount"]))
            if signed_amount >= 0:
                income, expense = signed_amount, 0.0
            else:
                income, expense = 0.0, abs(signed_amount)

        direction_flag = _clean_cell(r, mapping.get("direction"))
        if mapping["kind"] == "signed" and any(k in direction_flag for k in ("借", "付", "出")) and not any(k in direction_flag for k in ("贷", "收", "入")):
            if income > 0 and expense == 0:
                expense, income = income, 0.0
                signed_amount = -expense
        elif mapping["kind"] == "signed" and any(k in direction_flag for k in ("贷", "收", "入")) and not any(k in direction_flag for k in ("借", "付", "出")):
            if expense > 0 and income == 0:
                income, expense = expense, 0.0
                signed_amount = income

        if abs(income) < 1e-9 and abs(expense) < 1e-9:
            # 0 金额流水一般无意义（部分银行有 0 元验证交易），跳过
            skipped += 1
            continue

        income = round(income, 2)
        expense = round(expense, 2)
        bal_val = _cell(r, mapping["balance"]) if mapping.get("balance") is not None else None
        balance = round(to_float(bal_val), 2) if clean_text(bal_val) != "" else None

        # 对方户名
        cp = _clean_cell(r, mapping.get("cp_single"))
        if not cp:
            if signed_amount < 0 or expense > 0:
                cp = _clean_cell(r, mapping.get("cp_payee")) or _clean_cell(r, mapping.get("cp_payer"))
            else:
                cp = _clean_cell(r, mapping.get("cp_payer")) or _clean_cell(r, mapping.get("cp_payee"))
        if not cp:
            # 中行有独立列，其他列名可能仍在 cp_payee / cp_payer
            cp = _clean_cell(r, mapping.get("cp_payee")) or _clean_cell(r, mapping.get("cp_payer"))
        cp = clean_name(cp)
        if not cp:
            cp = _clean_cell(r, mapping.get("summary")) or "未知交易方"
        cp = cp[:120]

        purpose = _clean_cell(r, mapping.get("purpose"))
        remark = _clean_cell(r, mapping.get("remark"))
        memo = _clean_cell(r, mapping.get("memo"))
        summary = _clean_cell(r, mapping.get("summary"))
        biz = _clean_cell(r, mapping.get("biz"))

        if bank == "徽商银行":
            parts = [remark, summary, memo, purpose, biz]
        elif bank == "中国银行":
            parts = [purpose, remark, memo, biz, summary]
        else:
            parts = [purpose, remark, memo, summary, biz]
        detail = ""
        for p in parts:
            p = clean_text(p)
            if not p:
                continue
            # 去掉纯英文摘要（如 SMSP Service Charge），除非没有其他文本
            if p is summary and re.fullmatch(r"[A-Za-z0-9 .,\-_/()]+", p) and any(clean_text(x) for x in parts if x is not summary):
                continue
            detail = p
            break
        if not detail:
            detail = summary or biz or purpose or remark or memo
        detail = detail[:300]

        extra = " ".join([purpose, remark, memo, summary, biz])
        typ = guess_type(cp, detail, income, expense, extra)
        time_val = _cell(r, mapping.get("time_sep")) if mapping.get("time_sep") is not None else ""
        sort_key = parse_datetime_key(raw_date, time_val)
        if len(sort_key) == 10 and isinstance(time_val, str):
            sort_key = parse_datetime_key(raw_date, time_val)

        parsed.append({
            "date": d,
            "counterparty": cp,
            "income": income,
            "expense": expense,
            "balance": balance,
            "detail": detail,
            "type": typ,
            "_sort": sort_key,
            "_idx": ridx,
        })

    # 按时间正序排列（同一时间保持文件顺序）
    parsed.sort(key=lambda x: (x["_sort"], x["_idx"]))
    for p in parsed:
        p.pop("_sort", None)
        p.pop("_idx", None)

    return {
        "bank_name": bank,
        "detected_format": "明细列（收入/支出）" if mapping["kind"] == "split" else "单列交易金额（正负方向）",
        "sheet": best["sheet"],
        "header_row": best["header_idx"] + 1,
        "columns": [clean_text(x) for x in header if clean_text(x)],
        "account_no_hint": clean_text(meta["account_no"]),
        "account_name_hint": clean_text(meta["account_name"]),
        "period_hint": clean_text(meta["period"]),
        "rows": parsed,
        "total": len(parsed),
        "skipped": skipped,
    }


# ---------------------------------------------------------------------------
# 日常流水表（已有流水表）解析
# ---------------------------------------------------------------------------

def parse_daily_workbook(filename: str, data: bytes):
    sheets = read_tabular(filename, data)
    result = []
    for sh in sheets:
        rows = sh["rows"]
        header_idx = None
        for i, r in enumerate(rows[:15]):
            h = [_hdr_norm(x) for x in r]
            joined = "|".join(h)
            if "日期" in joined and ("交易方名称" in joined or "交易方" in joined or "对方户名" in joined) and ("收入" in joined or "支出" in joined or "金额" in joined):
                header_idx = i
                break
        if header_idx is None:
            continue
        h = [_hdr_norm(x) for x in rows[header_idx]]
        cols = {
            "seq": _find_col(h, exact=("序号",), contains=("序号",)),
            "date": _find_col(h, exact=("日期", "交易日期"), contains=("日期",)),
            "counterparty": _find_col(h, exact=("交易方名称", "交易方", "对方户名"), contains=("交易方", "对方户名")),
            "income": _find_col(h, exact=("收入", "收入金额"), contains=("收入",), exclude=("类型",)),
            "expense": _find_col(h, exact=("支出", "支出金额"), contains=("支出",), exclude=("类型",)),
            "balance": _find_col(h, exact=("余额",), contains=("余额",)),
            "detail": _find_col(h, exact=("明细", "用途", "摘要"), contains=("明细", "用途", "摘要")),
            "type": _find_col(h, exact=("类型", "费用类型"), contains=("类型",)),
        }
        title = ""
        for r in rows[:header_idx]:
            for c in r:
                if clean_text(c):
                    title = clean_text(c)
                    break
            if title:
                break
        parsed = []
        for r in rows[header_idx + 1:]:
            if not any(clean_text(x) for x in r):
                continue
            d = parse_date(_cell(r, cols["date"]))
            if not d:
                continue
            income = max(to_float(_cell(r, cols["income"])), 0.0) if cols["income"] is not None else 0.0
            expense = max(to_float(_cell(r, cols["expense"])), 0.0) if cols["expense"] is not None else 0.0
            if income == 0 and expense == 0:
                continue
            cp = clean_name(_cell(r, cols["counterparty"]))
            detail = clean_text(_cell(r, cols["detail"]))
            typ = clean_text(_cell(r, cols["type"]))
            parsed.append({
                "date": d,
                "counterparty": cp,
                "income": round(income, 2),
                "expense": round(expense, 2),
                "balance": None,
                "detail": detail,
                "type": typ,
                "_row": header_idx + 2 + len(parsed),
            })
        # 行号仅用于错误定位
        for p in parsed:
            p.pop("_row", None)
        if parsed:
            result.append({
                "name": sh["name"],
                "title": title or sh["name"],
                "header_row": header_idx + 1,
                "rows": parsed,
                "count": len(parsed),
            })
    if not result:
        raise ValueError("未在文件中找到日常流水表：需要包含“日期、交易方名称、收入、支出”等表头。")
    return {"sheets": result}


def parse_project_workbook(filename: str, data: bytes):
    sheets = read_tabular(filename, data)
    for sh in sheets:
        rows = sh["rows"]
        header_idx = None
        for i, r in enumerate(rows[:20]):
            h = [_hdr_norm(x) for x in r]
            joined = "|".join(h)
            if "项目编码" in joined and "项目名称" in joined:
                header_idx = i
                break
        if header_idx is None:
            continue
        h = [_hdr_norm(x) for x in rows[header_idx]]
        cols = {
            "seq": _find_col(h, exact=("序号",), contains=("序号",)),
            "code": _find_col(h, exact=("项目编码", "编码"), contains=("项目编码",)),
            "name": _find_col(h, exact=("项目名称", "名称"), contains=("项目名称",)),
            "contract_amount": _find_col(h, exact=("合同金额",), contains=("合同金额",)),
            "sign_date": _find_col(h, exact=("签订日期", "合同签订日期"), contains=("签订日期",)),
            "source": _find_col(h, exact=("项目来源",), contains=("项目来源",)),
            "party_a": _find_col(h, exact=("甲方", "发包方", "建设单位"), contains=("甲方",)),
            "party_b": _find_col(h, exact=("乙方", "承包方", "施工单位"), contains=("乙方",)),
            "invoice_tax_rate": _find_col(h, exact=("开票税率",), contains=("开票税率",)),
            "manager": _find_col(h, exact=("项目负责人", "负责人"), contains=("负责人",)),
            "archive_no": _find_col(h, exact=("档案编号",), contains=("档案编号",)),
            "archive_content": _find_col(h, exact=("档案内容",), contains=("档案内容",)),
        }
        if cols["code"] is None:
            continue
        parsed = []
        for r in rows[header_idx + 1:]:
            code = clean_text(_cell(r, cols["code"]))
            name = clean_text(_cell(r, cols["name"]))
            if not code and not name:
                continue
            if not code:
                continue
            if code in ("合计", "总计", "项目编码"):
                continue
            seq_val = clean_text(_cell(r, cols["seq"])) if cols["seq"] is not None else ""
            try:
                seq = int(float(seq_val)) if seq_val else None
            except ValueError:
                seq = None
            ca_txt = clean_text(_cell(r, cols["contract_amount"])) if cols["contract_amount"] is not None else ""
            contract_amount = None
            if ca_txt and ca_txt not in ("/", "-", "—"):
                contract_amount = round(to_float(ca_txt), 2)
            sign_date = parse_date(_cell(r, cols["sign_date"])) if cols["sign_date"] is not None else ""
            item = {
                "seq": seq,
                "code": code,
                "name": name,
                "contract_amount": contract_amount,
                "sign_date": sign_date,
                "source": clean_text(_cell(r, cols["source"])) if cols["source"] is not None else "",
                "party_a": clean_text(_cell(r, cols["party_a"])) if cols["party_a"] is not None else "",
                "party_b": clean_text(_cell(r, cols["party_b"])) if cols["party_b"] is not None else "",
                "invoice_tax_rate": clean_text(_cell(r, cols["invoice_tax_rate"])) if cols["invoice_tax_rate"] is not None else "",
                "manager": clean_text(_cell(r, cols["manager"])) if cols["manager"] is not None else "",
                "archive_no": clean_text(_cell(r, cols["archive_no"])) if cols["archive_no"] is not None else "",
                "archive_content": clean_text(_cell(r, cols["archive_content"])) if cols["archive_content"] is not None else "",
            }
            for k in ("source", "party_a", "party_b", "invoice_tax_rate", "manager", "archive_no", "archive_content"):
                if item[k] == "/":
                    item[k] = ""
            parsed.append(item)
        if parsed:
            return {"sheet": sh["name"], "header_row": header_idx + 1, "rows": parsed, "total": len(parsed)}
    raise ValueError("未找到项目编码表：需要包含“项目编码、项目名称”表头的工作表。")


# ---------------------------------------------------------------------------
# 招投标一览表解析（业务部）
# ---------------------------------------------------------------------------

def _bidding_time_text(v) -> str:
    """把时间单元格统一为 HH:MM 文本；支持 time / datetime / Excel 小数 / 文本。"""
    if v is None or v == "":
        return ""
    if isinstance(v, datetime):
        return v.strftime("%H:%M")
    if isinstance(v, time):
        return v.strftime("%H:%M")
    if isinstance(v, bool):
        return ""
    if isinstance(v, (int, float)):
        try:
            fv = float(v)
        except (TypeError, ValueError):
            return ""
        if 0 <= fv < 1:
            total = int(round(fv * 24 * 60))
        else:
            total = int(round(fv * 60))
        total %= 24 * 60
        return f"{total // 60:02d}:{total % 60:02d}"
    s = clean_text(v)
    if not s:
        return ""
    m = re.search(r"(\d{1,2})\s*[:：时点]\s*(\d{1,2})?", s)
    if m:
        hh, mm = int(m.group(1)), int(m.group(2) or 0)
        if 0 <= hh < 24 and 0 <= mm < 60:
            return f"{hh:02d}:{mm:02d}"
    if re.fullmatch(r"\d{1,2}", s):
        hh = int(s)
        if 0 <= hh < 24:
            return f"{hh:02d}:00"
    return s


def _bidding_opt_money(v):
    """可选金额：空 / 无内容返回 None，其余转为两位小数。"""
    if v is None:
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        try:
            if isinstance(v, float) and v != v:
                return None
        except Exception:
            pass
        return round(float(v), 2)
    s = clean_text(v)
    if not s or s in ("/", "-", "--", "—", "无"):
        return None
    return round(to_float(v), 2)


def parse_bidding_workbook(filename: str, data: bytes):
    """解析《招投标一览表》工作簿中的「投标信息汇总表」（忽略各投标单位费用明细子表）。"""
    sheets = read_tabular(filename, data)
    # 优先找名称含“投标 / 汇总”的工作表，其次按原顺序
    ordered = sorted(sheets, key=lambda s: (0 if ("投标" in (s["name"] or "") or "汇总" in (s["name"] or "")) else 1))
    for sh in ordered:
        rows = sh["rows"]
        header_idx = None
        for i, r in enumerate(rows[:20]):
            h = [_hdr_norm(x) for x in r]
            joined = "|".join(h)
            if "项目名称" in joined and ("区域" in joined or "业主单位" in joined or "控制价" in joined):
                header_idx = i
                break
        if header_idx is None:
            continue
        h = [_hdr_norm(x) for x in rows[header_idx]]
        cols = {
            "seq": _find_col(h, exact=("序号",), contains=("序号",)),
            "date": _find_col(h, exact=("日期",), contains=("日期",)),
            "time": _find_col(h, exact=("时间",), contains=("时间",)),
            "project_name": _find_col(h, exact=("项目名称",), contains=("项目名称",)),
            "region": _find_col(h, exact=("区域",), contains=("区域",)),
            "owner_unit": _find_col(h, exact=("业主单位",), contains=("业主单位",)),
            "control_price": _find_col(h, exact=("控制价",), contains=("控制价",)),
            "bid_price": _find_col(h, exact=("中标价",), contains=("中标价",)),
            "participated": _find_col(h, exact=("是否参与",), contains=("是否参与",)),
            "bidder_unit": _find_col(h, exact=("投标单位",), contains=("投标单位",)),
            "winner_unit": _find_col(h, exact=("中标单位",), contains=("中标单位",)),
            "remark": _find_col(h, exact=("备注",), contains=("备注",)),
            "signup_fee": _find_col(h, exact=("报名费",), contains=("报名费",)),
            "guarantee_fee": _find_col(h, exact=("保函费",), contains=("保函费",)),
            "bid_doc_fee": _find_col(h, exact=("标书费",), contains=("标书费",)),
            "qualification_fee": _find_col(h, exact=("资质费",), contains=("资质费",)),
        }
        if cols["project_name"] is None:
            continue

        def cval(r, key):
            idx = cols[key]
            return _cell(r, idx) if idx is not None else None

        parsed = []
        for r in rows[header_idx + 1:]:
            if all(x is None or (isinstance(x, str) and not x.strip()) for x in r):
                continue
            project_name = clean_text(cval(r, "project_name"))
            raw_date = cval(r, "date")
            date_s = parse_date(raw_date)
            if not date_s:
                txt = clean_text(raw_date)
                date_s = txt if re.search(r"\d", txt) else ""
            region = clean_text(cval(r, "region"))
            owner = clean_text(cval(r, "owner_unit"))
            bidder = clean_text(cval(r, "bidder_unit"))
            winner = clean_text(cval(r, "winner_unit"))
            if not any([project_name, date_s, region, owner, bidder, winner]):
                continue
            if project_name in ("合计", "总计", "小计") or region in ("合计", "总计", "小计"):
                continue
            item = {
                "date": date_s,
                "time": _bidding_time_text(cval(r, "time")),
                "project_name": project_name,
                "region": region,
                "owner_unit": owner,
                "control_price": _bidding_opt_money(cval(r, "control_price")),
                "bid_price": _bidding_opt_money(cval(r, "bid_price")),
                "participated": clean_text(cval(r, "participated")),
                "bidder_unit": bidder,
                "winner_unit": winner,
                "remark": clean_text(cval(r, "remark")),
                "signup_fee": _bidding_opt_money(cval(r, "signup_fee")),
                "guarantee_fee": _bidding_opt_money(cval(r, "guarantee_fee")),
                "bid_doc_fee": _bidding_opt_money(cval(r, "bid_doc_fee")),
                "qualification_fee": _bidding_opt_money(cval(r, "qualification_fee")),
            }
            parsed.append(item)
        other = [s["name"] for s in sheets if s["name"] != sh["name"]]
        return {"sheet": sh["name"], "header_row": header_idx + 1, "rows": parsed,
                "total": len(parsed), "other_sheets": other}
    raise ValueError("未找到招投标一览表：需要包含“项目名称、区域、业主单位、控制价”等表头的工作表。")


# ---------------------------------------------------------------------------
# 招标公告识别（招投标一览表 → 导入招标公告）
# 纯规则抽取：支持 PDF / Word(.docx) / HTML / TXT / 粘贴正文；多标段拆成多行。
# ---------------------------------------------------------------------------

_ANN_DATE = r"(\d{4})\s*[年\-/.]\s*(\d{1,2})\s*[月\-/.]\s*(\d{1,2})\s*日?"
_ANN_TIME = r"(\d{1,2})\s*[点:：时]\s*(\d{1,2})?"
_ANN_NUM = r"(\d[\d,，]*(?:\.\d+)?)"
_ANN_LOT_MARK = (
    r"(?:(?:第\s*)?[一二三四五六七八九十百\d]{1,3}\s*(?:标段|标项|标包|分包|包)"
    r"|(?:标段|标项|标包|分包|包)\s*第?\s*[一二三四五六七八九十百\d]{1,3})"
)


def _ann_looks_like_html(raw: str) -> bool:
    head = (raw or "")[:5000]
    return bool(re.search(r"<(?:!doctype\s+html|html|head|body|meta|div|p|table|br|span|script|h[1-6])\b", head, re.I))


def _ann_html_to_text(html: str) -> str:
    """网页 HTML → 纯文本：取 <title> 首段作标题行，去掉 script/style，块级标签换行。"""
    title = ""
    m = re.search(r"(?is)<title[^>]*>(.*?)</title>", html)
    if m:
        t = re.sub(r"<[^>]+>", "", m.group(1))
        t = unescape(t).replace("\u3000", " ").replace("\xa0", " ")
        t = re.sub(r"\s+", " ", t).strip()
        t = re.split(r"[_|｜]", t)[0].strip()
        t = re.split(r"\s+[-—–]\s+", t)[0].strip()
        if len(t) >= 4:
            title = t
    s = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", html)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>|</h[1-6]>|</table>|</section>", "\n", s)
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    s = unescape(s)
    s = s.replace("\u3000", " ").replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.splitlines()]
    body = [ln for ln in lines if ln]
    if title:
        if not body or title not in body[0]:
            body.insert(0, title)
    return "\n".join(body)


def _ann_clean_lines(raw: str) -> str:
    s = (raw or "").replace("\u3000", " ").replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _ann_norm(s: str) -> str:
    s = s.replace("：", ":").replace("（", "(").replace("）", ")")
    s = re.sub(r"[ \t]+", " ", s)
    return s


def _ann_money(text: str, unit: str) -> float:
    try:
        v = float(str(text).replace(",", "").replace("，", ""))
    except (TypeError, ValueError):
        return 0.0
    if unit == "万元":
        v *= 10000
    elif unit == "亿元":
        v *= 100000000
    return round(v, 2)


def _ann_iso(y, mo, d) -> str:
    try:
        return date(int(y), int(mo), int(d)).strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        return ""


def _ann_hhmm(hh, mm) -> str:
    if hh is None or hh == "":
        return ""
    try:
        h, m = int(hh), int(mm or 0)
    except (TypeError, ValueError):
        return ""
    if 0 <= h < 24 and 0 <= m < 60:
        return f"{h:02d}:{m:02d}"
    return ""


def _ann_head_text(text: str) -> str:
    """取公告标题：前 80 行中「以公告/公示/邀请/磋商/谈判结尾」且像标题的完整行，取最长的一行。"""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    cands = []
    for s in lines[:80]:
        if len(s) < 8 or len(s) > 120:
            continue
        if not re.search(r"(公告|公示|邀请|磋商|谈判)$", s):
            continue
        if re.search(r"(招标预告|标书下载|拟建项目|核实项目|跟踪项目|VIP项目|App下载|导出Word)", s):
            continue  # 导航菜单串
        cands.append(s)
    gg = [s for s in cands if "公告" in s]
    if gg:
        return max(gg, key=len)
    if cands:
        return max(cands, key=len)
    return "\n".join(lines[:6])[:400]


def _ann_detect_type(text: str, head: str):
    """返回 (公告类型文案, kind)；kind: tender / reject（更正公告、结果公告不处理）。"""
    head = head or _ann_head_text(text)
    reject_rules = (
        ("更正公告", ("更正公告", "更正事项", "更正内容")),
        ("更正公告", ("变更公告", "澄清公告", "答疑公告", "补遗公告", "澄清文件", "答疑文件")),
        ("中标结果公告", ("中标结果", "中标（成交）结果", "中标(成交)结果", "成交结果", "结果公告", "中标公告")),
        ("中标候选人公示", ("中标候选人",)),
        ("终止公告", ("终止公告", "废标公告", "流标公告", "异常公告")),
    )
    for label, kws in reject_rules:
        if any(k in head for k in kws):
            return label, "reject"
    if "更正" in head or "变更" in head:
        return "更正公告", "reject"
    head_rules = (
        ("竞争性磋商", "竞争性磋商公告"), ("竞争性谈判", "竞争性谈判公告"),
        ("询价", "询价公告"), ("单一来源", "单一来源公示"), ("公开招标", "公开招标公告"),
        ("邀请招标", "邀请招标公告"),
    )
    for kw, label in head_rules:
        if kw in head:
            return label, "tender"
    # 标题只写“采购公告 / 招标公告”时，再看正文里的文件/会议措辞判定采购方式（不扫导航区）
    body = text[:6000]
    if "磋商文件" in body or "磋商时间" in body or "竞争性磋商" in body:
        return "竞争性磋商公告", "tender"
    if "谈判文件" in body or "谈判时间" in body or "竞争性谈判" in body:
        return "竞争性谈判公告", "tender"
    return ("采购公告" if "采购" in head else "招标公告"), "tender"


def _ann_title_name(head: str) -> str:
    s = (head or "").splitlines()[0] if (head or "").strip() else ""
    if not re.search(r"(公告|公示|邀请)", s):
        return ""
    s = re.sub(r"^[\[【][^\]】]{0,14}[\]】]\s*", "", s).strip()
    s = re.sub(
        r"(?:公开招标|邀请招标|竞争性磋商|竞争性谈判|询价|单一来源|采购|招标|磋商|谈判)?(?:公告|公示|邀请)$",
        "", s)
    return s.strip(" ：:、-—")


def _ann_extract_open_dt(text: str):
    """开标 / 截止时间：优先带具体时间的匹配；只有日期没有时间的先记下作兜底。"""
    fallback = ("", "")
    for label in ("开标时间", "响应文件开启时间", "响应文件开启", "磋商时间", "谈判时间",
                  "提交投标文件截止时间", "递交投标文件截止时间", "投标文件递交截止时间",
                  "投标截止时间", "响应文件提交截止时间", "响应文件递交截止时间",
                  "提交响应文件截止时间", "递交响应文件截止时间", "截止时间"):
        m = re.search(
            label + r"[\s\S]{0,30}?" + _ANN_DATE + r"(?:[^\d]{0,6}" + _ANN_TIME + r")?", text)
        if m and m.group(1):
            d = _ann_iso(m.group(1), m.group(2), m.group(3))
            if not d:
                continue
            tm = _ann_hhmm(m.group(4), m.group(5))
            if tm:
                return d, tm
            if not fallback[0]:
                fallback = (d, "")
    return fallback


def _ann_extract_price(text: str):
    rules = (
        ("最高投标限价", "最高限价"), ("最高限价", "最高限价"), ("招标控制价", "招标控制价"),
        ("采购控制价", "控制价"), ("控制价", "控制价"),
        ("采购预算", "预算金额"), ("预算金额", "预算金额"), ("项目预算", "预算金额"),
        ("预算总价", "预算金额"),
    )
    for label, kind in rules:
        m = re.search(
            label + r"\s*(?:\([^)]{0,10}\))?\s*[:：]?\s*(?:人民币)?\s*" + _ANN_NUM
            + r"\s*[（(]?(亿元|万元|元)[）)]?", text)
        if m and m.group(1):
            amt = _ann_money(m.group(1), m.group(2) or "元")
            if amt > 0:
                return amt, kind
    return None, ""


def _ann_extract_fee(text: str):
    """文件（标书）售价：免费返回 0.0，未提及返回 None。"""
    if (re.search(r"(?:售价|费用|工本费|标书费)\s*[:：]?\s*(?:人民币)?\s*(?:免费|0(?:\.0+)?\s*元)", text)
            or re.search(r"(?:采购|招标|磋商|谈判)?文件\s*(?:售价|费用)?\s*[:：]?\s*免费", text)
            or "免费获取" in text or "文件不收费" in text
            or re.search(r"不收取(?:任何)?(?:采购|招标|磋商|谈判)?(?:文件|标书)费", text)):
        return 0.0
    m = re.search(
        r"(?:售价|标书费|工本费|每套|每份)\s*[:：]?\s*(?:人民币)?\s*" + _ANN_NUM + r"\s*(万元|元)?", text)
    if m and m.group(1):
        amt = _ann_money(m.group(1), m.group(2) or "元")
        if amt >= 0:
            return amt
    return None


def _ann_clean_unit(v: str) -> str:
    s = re.split(r"\s{2,}|地址|联系人|联系电话|联系方式|电话|邮编|电子邮箱|开户行|账号|项目联系人", v or "")[0]
    return s.strip(" ：:；;，,。.、")


def _ann_region_from_text(s: str) -> str:
    """从地址/地点文本里取最具体的行政区（去掉“开发区/小区”等非行政区后缀）。"""
    toks = re.findall(r"[\u4e00-\u9fa5]{2,6}?(?:市|区|县)", s or "")
    toks = [re.sub(r"^[\u4e00-\u9fa5]{2,3}省", "", x) for x in toks]
    good = [x for x in toks if not re.search(r"(开发区|高新区|示范区|工业园|小区|社区|园区|校区|片区|景区|库区)", x)]
    if good:
        return good[-1]
    return toks[-1] if toks else ""


def _ann_single_base(t: str, head: str):
    r = {}
    # 项目名称
    m = re.search(r"(?:采购项目名称|招标项目名称|工程名称|项目名称)\s*[:：]\s*([^\n]+)", t)
    if m:
        name = re.sub(r"^[（(][^）)]*[）)]\s*", "", m.group(1))
        name = re.split(r"\s{2,}|\s+(?=项目编号|采购编号|招标编号|采购人|招标人|预算|最高限价|采购方式)", name)[0]
        name = name.strip(" ：:；;。")
    else:
        name = _ann_title_name(head)
    r["project_name"] = name[:300]
    # 采购人 / 招标人
    owner = ""
    m = re.search(r"(?:采购人|招标人|采购单位|项目单位)(?:名称|信息)?[\s\S]{0,30}?(?:名\s*称)?\s*[:：]\s*([^\n]+)", t)
    if m:
        owner = _ann_clean_unit(m.group(1))
    if not owner:
        m = re.search(r"(?:采购人|招标人)(?:信息)?[^\n]{0,10}\n\s*名\s*称\s*[:：]\s*([^\n]+)", t)
        if m:
            owner = _ann_clean_unit(m.group(1))
    r["owner_unit"] = owner[:200]
    # 区域
    region = ""
    m = re.search(r"【([^】]{2,8}(?:区|县|市))】", t)
    if m:
        region = m.group(1)
    if not region:
        for label in ("项目地点", "建设地点", "所属地区", "项目所在地"):
            m = re.search(label + r"\s*[:：]\s*([^\n]+)", t)
            if m:
                region = _ann_region_from_text(m.group(1)) or _ann_clean_unit(m.group(1))[:20]
                break
    if not region:
        m = re.search(r"(?:地\s*址)\s*[:：]\s*([^\n]*(?:省|市|区|县)[^\n]*)", t)
        if m:
            region = _ann_region_from_text(m.group(1)) or _ann_clean_unit(m.group(1))[:20]
    r["region"] = region[:60]
    r["date"], r["time"] = _ann_extract_open_dt(t)
    r["control_price"], r["price_kind"] = _ann_extract_price(t)
    r["bid_doc_fee"] = _ann_extract_fee(t)
    return r


def _ann_lot_header_matches(t: str):
    """多标段公告：找出各标段标题位置，返回 [(pos, label)]；不足 2 个不同标段返回 []。"""
    def valid_start(s: int, label: str) -> bool:
        if s > 0 and t[s - 1] == "分" and not label.startswith("分"):
            return False  # “分2标段”不是标段标题
        return True

    def uniq(items):
        seen, out = set(), []
        for pos, lab in items:
            k = re.sub(r"\s+", "", lab)
            if k in seen:
                continue
            seen.add(k)
            out.append((pos, lab))
        return out

    line_re = re.compile(
        r"(?m)^[ \t]*(?:[（(]?[一二三四五六七八九十\d]{1,3}[）)]?[、.．]?[ \t]*)?"
        r"(" + _ANN_LOT_MARK + r")(?![一二三四五六七八九十百\d])"
        r"(?=[ \t]*(?:[:：、.．\-—]|名称|内容|编号|预算|最高限价|控制价|金额|标段名称|标包名称|工程|项目|施工|采购|服务|货物|[（(]|[ \t]|$))"
    )
    cands = []
    for m in line_re.finditer(t):
        lab = m.group(1).strip()
        if not valid_start(m.start(1), lab):
            continue
        cands.append((m.start(), lab))
    cands = uniq(cands)
    if len(cands) >= 2:
        return cands
    # 行内写法：“标段一：xxx；标段二：yyy”
    inline_re = re.compile(r"(" + _ANN_LOT_MARK + r"[ \t]*)[:：]")
    cands2 = []
    for m in inline_re.finditer(t):
        lab = m.group(1).strip()
        if not valid_start(m.start(1), lab):
            continue
        cands2.append((m.start(), lab))
    cands2 = uniq(cands2)
    if len(cands2) >= 2:
        return cands2
    return []


def _ann_lot_unlabeled_price(seg: str):
    """标段段落里没有“最高限价/预算”等标注时，从表格/行文里的金额兜底（如表格单元格 1800000）。"""
    m = re.search(r"(?:人民币)?\s*" + _ANN_NUM + r"\s*(亿元|万元|元)", seg)
    if m and m.group(1):
        prefix = seg[max(0, m.start() - 8):m.start()]
        if not re.search(r"(保证金|履约|质保|代理服务|中标服务|报名)", prefix):
            v = _ann_money(m.group(1), m.group(2))
            if v > 0:
                return v
    for mm in re.finditer(r"(?<![\d.,\-/])(\d{4,}(?:\.\d+)?)(?![\d.,\-/])", seg[:240]):
        v = float(mm.group(1))
        if 1900 <= v <= 2100:  # 年份
            continue
        if v >= 1000:
            return round(v, 2)
    return None


def _ann_lot_first_line_name(seg: str, label: str) -> str:
    first = seg.split("\n", 1)[0]
    idx = first.find(label)
    rest = first[idx + len(label):] if idx >= 0 else first
    rest = re.sub(r"^[\s（(]*[）)]?[\s：:、.．\-—]*", "", rest)
    rest = re.split(r"[（(]|[；;。，,]|最高限价|最高投标限价|招标控制价|控制价|预算金额|项目预算|采购预算|预算|金额|工期|数量|单位|备注|招标文件|采购文件", rest)[0]
    rest = re.sub(r"[\s\d.,，、：:\-—]+$", "", rest)
    return rest.strip(" ：:、-—（）()")


def _ann_lot_name(seg: str, label: str) -> str:
    m = re.search(r"(?:标段|标项|标包|分包|包)\s*(?:名称|内容|项目名称)\s*[:：]\s*([^\n；;。]+)", seg)
    if m:
        return m.group(1).strip()[:120]
    nm = _ann_lot_first_line_name(seg, label)
    if 2 <= len(nm) <= 80 and re.search(r"[\u4e00-\u9fa5]{2,}", nm):
        # 排除“标段一”这类纯标记或只有数字/标点的内容
        if not re.fullmatch(r"[（(]?[一二三四五六七八九十百\d]{1,3}[）)]?", nm):
            return nm
    return ""


def _ann_rows(t: str, base: dict):
    """单标段返回 1 行；多标段按标段拆成多行。"""
    marks = _ann_lot_header_matches(t)
    if not marks:
        return [_ann_make_row(base, base["project_name"], base["control_price"], base["bid_doc_fee"],
                              base["date"], base["time"], "")]
    rows = []
    for i, (pos, label) in enumerate(marks):
        end = marks[i + 1][0] if i + 1 < len(marks) else len(t)
        seg = t[pos:end]
        lot_name = _ann_lot_name(seg, label)
        price, kind = _ann_extract_price(seg)
        if price is None:
            price = _ann_lot_unlabeled_price(seg)
            if price is not None:
                kind = ""
        fee = _ann_extract_fee(seg)
        if fee is None:
            fee = base["bid_doc_fee"]
        d, tm = _ann_extract_open_dt(seg)
        if not d:
            d, tm = base["date"], base["time"]
        r_name = base["project_name"]
        if r_name:
            if lot_name:
                full = f"{r_name}（{lot_name}）" if re.search(r"(标段|标项|标包|分包|包)", lot_name) \
                    else f"{r_name}（{label}：{lot_name}）"
            else:
                full = f"{r_name}（{label}）"
        else:
            full = f"{lot_name}（{label}）" if lot_name else label
        rows.append(_ann_make_row(base, full, price, fee, d, tm, kind))
    return rows


def _ann_make_row(base: dict, name: str, price, fee, d: str, tm: str, kind: str):
    return {
        "date": d or "",
        "time": tm or "",
        "project_name": (name or "").strip()[:300],
        "region": base.get("region", ""),
        "owner_unit": base.get("owner_unit", ""),
        "control_price": price,
        "bid_price": None,
        "participated": "",
        "bidder_unit": "",
        "winner_unit": "",
        "remark": "",
        "signup_fee": None,
        "guarantee_fee": None,
        "bid_doc_fee": fee,
        "qualification_fee": None,
    }


def parse_bidding_announcement_text(raw: str):
    """解析招标/采购/磋商/谈判公告正文（纯文本或 HTML 源码）→ 招投标一览表行。"""
    raw = raw or ""
    if _ann_looks_like_html(raw):
        text = _ann_html_to_text(raw)
    else:
        text = _ann_clean_lines(raw)
    t = _ann_norm(text)
    head = _ann_head_text(t)
    label, kind = _ann_detect_type(t, head)
    if kind == "reject":
        raise ValueError(f"识别到该公告为「{label}」，暂不支持导入（仅支持招标 / 采购 / 磋商 / 谈判 / 询价类公告）")
    base = _ann_single_base(t, head)
    rows = _ann_rows(t, base)
    rows = [r for r in rows if r.get("project_name")]
    if not rows:
        raise ValueError("未能识别到项目名称，请检查公告内容是否完整（需包含“项目名称”或标题中带项目名）")
    warnings = []
    if not any(r.get("date") for r in rows):
        warnings.append("未识别到开标时间，请在预览表中手动填写开标日期 / 时间")
    if all(r.get("control_price") is None for r in rows):
        warnings.append("未识别到最高限价 / 预算金额，请在预览表中手动填写控制价")
    return {
        "rows": rows,
        "total": len(rows),
        "announcement_type": label,
        "warnings": warnings,
    }


def _ann_pdf_text(data: bytes) -> str:
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            parts = [(pg.extract_text() or "") for pg in pdf.pages[:60]]
    except Exception as e:
        raise ValueError(f"PDF 文件读取失败：{e}")
    text = "\n".join(parts)
    if len(re.sub(r"\s+", "", text)) < 30:
        raise ValueError("该 PDF 未提取到文字内容（可能是扫描件或图片版），请用浏览器打开后复制公告正文，改用「粘贴正文」识别")
    return text


def _ann_docx_text(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
    except Exception:
        raise ValueError("Word 文件读取失败，请确认文件为 .docx 格式且未损坏")
    xml = re.sub(r"(?i)</w:p>", "\n", xml)
    xml = re.sub(r"(?i)<w:tab[^>]*/>", " ", xml)
    xml = re.sub(r"(?i)<w:br[^>]*/>", "\n", xml)
    s = re.sub(r"<[^>]+>", "", xml)
    return unescape(s)


def parse_bidding_announcement(filename: str, data: bytes):
    """按文件解析招标公告：支持 PDF、.docx、.html/.htm、.txt。"""
    fname = filename or ""
    ext = fname.lower().rsplit(".", 1)[-1] if "." in fname else ""
    if data[:5] == b"%PDF" or ext == "pdf":
        text = _ann_pdf_text(data)
    elif data[:4] == b"\xd0\xcf\x11\xe0" or ext == "doc":
        raise ValueError("暂不支持旧版 .doc 格式的 Word 文件，请另存为 .docx 或 PDF 后再上传")
    elif data[:2] == b"PK":
        is_docx = False
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                is_docx = "word/document.xml" in z.namelist()
        except Exception:
            is_docx = False
        if not is_docx:
            raise ValueError("Excel 表格请使用「导入表格」功能；导入招标公告仅支持 PDF / Word(.docx) / HTML / TXT 文件或粘贴正文")
        text = _ann_docx_text(data)
    else:
        raw = _decode_text(data)
        if ext in ("xls", "xlsx"):
            raise ValueError("Excel 表格请使用「导入表格」功能；导入招标公告仅支持 PDF / Word(.docx) / HTML / TXT 文件或粘贴正文")
        text = _ann_html_to_text(raw) if _ann_looks_like_html(raw) else raw
    return parse_bidding_announcement_text(text)


# ---------------------------------------------------------------------------
# 报销登记表解析
# ---------------------------------------------------------------------------

def parse_reimburse_workbook(filename: str, data: bytes):
    sheets = read_tabular(filename, data)
    found = []
    for sh in sheets:
        rows = sh["rows"]
        header_idx = None
        for i, r in enumerate(rows[:20]):
            h = [_hdr_norm(x) for x in r]
            joined = "|".join(h)
            if "支付对象" in joined and ("支付金额" in joined or "金额" in joined) and ("报销内容" in joined or "类型" in joined):
                header_idx = i
                break
        if header_idx is None:
            continue
        h = [_hdr_norm(x) for x in rows[header_idx]]
        cols = {
            "date": _find_col(h, exact=("日期", "报销日期"), contains=("日期",), exclude=("支付",)),
            "payee": _find_col(h, exact=("支付对象", "报销人", "收款人"), contains=("支付对象", "报销人")),
            "amount": _find_col(h, exact=("支付金额", "金额", "报销金额"), contains=("支付金额", "报销金额", "金额")),
            "project_code": _find_col(h, exact=("项目编码",), contains=("项目编码",)),
            "project_name": _find_col(h, exact=("项目名称",), contains=("项目名称",)),
            "content": _find_col(h, exact=("报销内容（详细）", "报销内容(详细)", "报销内容"), contains=("报销内容",)),
            "type": _find_col(h, exact=("类型", "费用类型", "报销类型"), contains=("类型",), exclude=("支付",)),
            "pay_method": _find_col(h, exact=("支付方式",), contains=("支付方式",)),
            "pay_date": _find_col(h, exact=("支付日期",), contains=("支付日期",)),
            "note": _find_col(h, exact=("备注（实际发生）", "备注(实际发生)", "备注"), contains=("备注",)),
        }
        if cols["date"] is None or cols["payee"] is None or cols["amount"] is None:
            continue
        parsed = []
        for r in rows[header_idx + 1:]:
            if not any(clean_text(x) for x in r):
                continue
            d = parse_date(_cell(r, cols["date"]))
            amount = round(to_float(_cell(r, cols["amount"])), 2)
            payee = clean_name(_cell(r, cols["payee"]))
            content = clean_text(_cell(r, cols["content"])) if cols["content"] is not None else ""
            if not d and not payee and amount == 0:
                continue
            if not d or amount == 0:
                continue
            parsed.append({
                "date": d,
                "payee": payee,
                "amount": abs(amount),
                "project_code": clean_text(_cell(r, cols["project_code"])) if cols["project_code"] is not None else "",
                "project_name": clean_text(_cell(r, cols["project_name"])) if cols["project_name"] is not None else "",
                "content": content,
                "type": clean_text(_cell(r, cols["type"])) if cols["type"] is not None else "",
                "pay_method": clean_text(_cell(r, cols["pay_method"])) if cols["pay_method"] is not None else "",
                "pay_date": parse_date(_cell(r, cols["pay_date"])) if cols["pay_date"] is not None else "",
                "note": clean_text(_cell(r, cols["note"])) if cols["note"] is not None else "",
            })
        if parsed:
            title = ""
            for r in rows[:header_idx]:
                for c in r:
                    if clean_text(c):
                        title = clean_text(c)
                        break
                if title:
                    break
            found.append({"name": sh["name"], "title": title or sh["name"], "header_row": header_idx + 1,
                          "rows": parsed, "count": len(parsed)})
    if not found:
        raise ValueError("未找到报销登记表：需要包含“支付对象、支付金额、报销内容、类型”等表头。")
    return {"sheets": found}


# ---------------------------------------------------------------------------
# 电子发票 PDF 解析
# ---------------------------------------------------------------------------

def _normalize_invoice_pdf_text(text: str) -> str:
    """清理老版 PDF 发票文字里的缺字占位符（如 (cid:58)/(cid:61)），避免影响字段匹配。"""
    if not text:
        return ""
    # 部分老版增值税发票（BWSimKai 等字体）把全角括号输出为 (cid:58) / (cid:61)
    text = text.replace("(cid:58)", "（").replace("(cid:61)", "）")
    text = re.sub(r"\(cid:[0-9]+\)", " ", text)
    return text


def _parse_invoice_names_from_tables(tables):
    """发票表格中的购买方、销售方名称（按出现顺序）。"""
    names = []
    for t in tables or []:
        for row in t:
            for cell in row:
                if not cell:
                    continue
                txt = str(cell).replace("\n", " ")
                # 老版发票表头常写作“名 称：”，税号列写作“纳税人识别号”
                if re.search(r"名\s*称\s*[:：]", txt) and ("统一社会信用代码" in txt or "纳税人识别号" in txt):
                    m = re.search(r"名\s*称\s*[:：]\s*(.+?)(?=\s*(?:统一社会信用代码|纳税人识别号)|$)", txt)
                    if m:
                        nm = clean_name(m.group(1))
                        if nm and nm not in names:
                            names.append(nm)
    return names


def _parse_invoice_names_from_text(text: str):
    """兜底：从原始文本行解析购买方/销售方名称。"""
    # 1) 同一行出现两个“名称：”
    for line in text.splitlines():
        if len(re.findall(r"名\s*称\s*[:：]", line)) >= 2:
            parts = re.split(r"名\s*称\s*[:：]", line)[1:]
            if len(parts) >= 2:
                def _clean_name_part(p):
                    p = re.sub(r"\s+", " ", p).strip()
                    p = re.sub(r"(\s+[购销买卖方信息])+\s*$", "", p).strip()
                    p = re.sub(r"([购销买卖])\s*$", "", p).strip()
                    return p
                a, b = _clean_name_part(parts[0]), _clean_name_part(parts[1])
                if a and b:
                    return [a, b]
    # 2) 整段压缩后匹配
    compact = re.sub(r"\s+", "", text)
    m = re.search(
        r"(?:购买方|购方)(?:信息)?名称[:：](.+?)(?:销售方|销方)(?:信息)?名称[:：](.+?)(?=统一社会信用代码|纳税人识别号|项目名称|货物或应税劳务|规格型号|$)",
        compact,
    )
    if m:
        return [m.group(1).strip(), m.group(2).strip()]
    # 3) 逐行单个名称
    names = []
    for line in text.splitlines():
        m = re.search(r"名\s*称\s*[:：]\s*(.+)", line)
        if m:
            nm = re.sub(r"\s+", " ", m.group(1)).strip()
            nm = re.sub(r"\s*(统一社会信用代码|纳税人识别号).*$", "", nm).strip()
            # 老版发票名称右侧可能有“密 码区”/地址/开户行，截断
            nm = re.split(r"\s+(?:密(?:\s|$)|密\s*码|地\s*址|开户行)", nm)[0].strip()
            nm = re.sub(r"(\s+[购销买卖方信息])+\s*$", "", nm).strip()
            if nm and nm not in names:
                names.append(nm)
    return names


def _extract_items_from_pdf(pg, text: str):
    """优先用词坐标提取“项目名称/货物或应税劳务”列，失败则用正则兜底。"""
    items = []
    try:
        words = pg.extract_words(x_tolerance=1.5, y_tolerance=3, keep_blank_chars=False)
        # 找表头行：“项目名称”或“货物或应税劳务名称”
        header_words = [w for w in words if w["text"] in ("项目名称", "货物或应税劳务名称", "货物或应税劳务、服务名称")]
        if header_words:
            hw = sorted(header_words, key=lambda w: w["top"])[0]
            header_top = hw["top"]
            # 表头同一行中，位于“项目名称”右侧的最近列标题
            same_line = sorted([w for w in words if abs(w["top"] - header_top) <= 4 and w["x0"] > hw["x1"] - 2], key=lambda w: w["x0"])
            right_x = same_line[0]["x0"] if same_line else hw["x0"] + 130
            # 合计行顶边
            total_top = None
            for w in sorted(words, key=lambda w: w["top"]):
                if w["top"] > header_top + 5 and ("合计" in w["text"] or w["text"] == "合"):
                    # “合 计”可能拆成两个词
                    same = [x for x in words if abs(x["top"] - w["top"]) <= 3 and x["x0"] >= w["x0"] - 2 and x["x0"] < w["x0"] + 90]
                    if any("计" in x["text"] for x in same):
                        total_top = w["top"]
                        break
            if total_top is None:
                total_top = 10 ** 9
            # 项目列词
            col_words = [w for w in words if w["top"] > header_top + 3 and w["top"] < total_top - 1 and w["x0"] < right_x - 2]
            # 按行聚合（top 相差 <= 3 视为同一行）
            col_words.sort(key=lambda w: (round(w["top"], 1), w["x0"]))
            lines = []
            for w in col_words:
                if lines and abs(lines[-1]["top"] - w["top"]) <= 3:
                    lines[-1]["words"].append(w)
                else:
                    lines.append({"top": w["top"], "words": [w]})
            cur = None
            for ln in lines:
                txt = "".join(x["text"] for x in sorted(ln["words"], key=lambda x: x["x0"])).strip()
                if not txt:
                    continue
                m = re.match(r"^[*＊]([^*＊]+)[*＊](.+)$", txt)
                if m:
                    cur = {"category": m.group(1).strip(), "name": m.group(2).strip()}
                    items.append(cur)
                elif cur is not None and not re.search(r"[¥￥\d]", txt) and "合计" not in txt:
                    cur["name"] += txt
    except Exception:
        items = []
    if not items:
        # 正则兜底：*类别*名称
        for m in re.finditer(r"\*([^*\n]+)\*([^\s\n]+)", text):
            items.append({"category": m.group(1).strip(), "name": m.group(2).strip()})
    # 清理与去重
    cleaned, seen = [], set()
    for it in items:
        nm = clean_name(it["name"])
        cat = clean_name(it["category"])
        if not nm:
            continue
        key = (cat, nm)
        if key in seen:
            continue
        seen.add(key)
        cleaned.append({"category": cat, "name": nm})
    return cleaned


def parse_invoice_pdf(filename: str, data: bytes):
    try:
        pdf = pdfplumber.open(io.BytesIO(data))
    except Exception as e:
        raise ValueError(f"无法打开 PDF 文件：{e}")
    try:
        pages_text = []
        tables = []
        first_page = pdf.pages[0] if pdf.pages else None
        for pg in pdf.pages:
            pages_text.append(pg.extract_text() or "")
            try:
                tables.extend(pg.extract_tables() or [])
            except Exception:
                pass
        text = _normalize_invoice_pdf_text("\n".join(pages_text))
        if not text.strip():
            raise ValueError("PDF 中没有可提取的文字，可能是扫描件或图片型发票，暂不支持识别。")
        compact = re.sub(r"\s+", "", text)

        m = re.search(r"发票号码[:：]?(\d{8,20})", compact)
        invoice_no = m.group(1) if m else ""
        if not invoice_no:
            # 旧版发票代码+号码
            m = re.search(r"发票号码[:：]?(\d{8})", compact)
            invoice_no = m.group(1) if m else ""

        m = re.search(r"开票日期[:：]?(\d{4})年(\d{1,2})月(\d{1,2})日", compact)
        if m:
            inv_date = date(int(m.group(1)), int(m.group(2)), int(m.group(3))).strftime("%Y-%m-%d")
        else:
            m2 = re.search(r"开票日期[:：]?(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", compact)
            inv_date = date(int(m2.group(1)), int(m2.group(2)), int(m2.group(3))).strftime("%Y-%m-%d") if m2 else ""

        # 发票类型 / 种类
        head = compact[:160]
        if "增值税专用发票" in head or "专用发票" in head:
            full_type = "电子发票（增值税专用发票）" if ("电子发票" in head or "电子" in head) else "增值税专用发票"
            kind_short = "专票"
            is_special = True
        elif "普通发票" in head:
            full_type = "电子发票（普通发票）" if ("电子发票" in head or "电子" in head) else "增值税普通发票"
            kind_short = "普票"
            is_special = False
        else:
            full_type = "发票"
            kind_short = "普票"
            is_special = False

        # 购买方、销售方
        names = _parse_invoice_names_from_tables(tables)
        if len(names) < 2:
            names = _parse_invoice_names_from_text(text)
        buyer = names[0] if len(names) >= 1 else ""
        seller = names[1] if len(names) >= 2 else ""
        buyer = clean_name(buyer)
        seller = clean_name(seller)

        # 金额
        total = None
        m = re.search(r"[（(]小写[）)]\s*[¥￥]?\s*([\d,]+\.\d{2})", compact)
        if m:
            total = round(to_float(m.group(1)), 2)
        if total is None:
            for mm in re.finditer(r"价税合计.{0,40}?[¥￥]([\d,]+\.\d{2})", compact):
                total = round(to_float(mm.group(1)), 2)
        amount_excl = None
        tax_amount = None
        # “合计 ¥金额 ¥税额” —— 在压缩文本中定位
        for mm in re.finditer(r"合计[¥￥]?([\d,]+\.\d{2})[¥￥]?([\d,]+\.\d{2})", compact):
            amount_excl = round(to_float(mm.group(1)), 2)
            tax_amount = round(to_float(mm.group(2)), 2)
        if amount_excl is None or tax_amount is None:
            # 使用表格/文本中项目行：取最后两列数值兜底
            if total is not None and tax_amount is not None:
                amount_excl = round(total - tax_amount, 2)
            elif total is not None:
                amount_excl, tax_amount = total, 0.0
            else:
                raise ValueError("未能识别发票金额（价税合计）。")
        if total is None:
            total = round(amount_excl + tax_amount, 2)
        if amount_excl is None:
            amount_excl = round(total - tax_amount, 2)

        # 税率：取项目行中出现的第一个百分比
        rate = None
        rate_area = text
        # 尽量截取表头到“合计”之间
        m = re.search(r"(项目名称|货物或应税劳务|货物或应税劳务、服务名称)", text)
        if m:
            rate_area = text[m.start():]
            cut = re.search(r"\n\s*合\s*计", rate_area)
            if cut:
                rate_area = rate_area[:cut.start()]
        rates = re.findall(r"(\d+(?:\.\d+)?)\s*%", rate_area)
        if rates:
            rate = round(float(rates[0]) / 100.0, 6)
        elif amount_excl and tax_amount is not None:
            rate = round(tax_amount / amount_excl, 6) if amount_excl else 0.0
        else:
            rate = 0.0

        # 开票内容
        items = _extract_items_from_pdf(first_page, text) if first_page is not None else []
        content = "、".join(it["name"] for it in items if it["name"])
        categories = []
        for it in items:
            if it["category"] and it["category"] not in categories:
                categories.append(it["category"])

        result = {
            "filename": filename,
            "invoice_no": invoice_no,
            "date": inv_date,
            "buyer": buyer,
            "seller": seller,
            "amount_total": total,
            "amount_excl": amount_excl,
            "tax_amount": tax_amount,
            "tax_rate": rate,
            "tax_rate_text": fmt_percent(rate),
            "full_type": full_type,
            "invoice_kind": kind_short,
            "is_special": is_special,
            "content": content or ("、".join(categories)) or "—",
            "items": items,
            "page_count": len(pdf.pages),
        }
        if not invoice_no:
            raise ValueError("未能识别发票号码。")
        if not inv_date:
            raise ValueError("未能识别开票日期。")
        if not seller:
            raise ValueError("未能识别销售方名称。")
        return result
    finally:
        try:
            pdf.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 发票 Excel 识别：税务局“全量发票查询导出” + 原有发票台账 / 本软件导出的发票表
# ---------------------------------------------------------------------------

_INV_HEADER_ALIASES = {
    "digital_no": ["数电发票号码", "数电票号码", "电子发票号码"],
    "invoice_no": ["发票号码", "发票号", "票据号码"],
    "invoice_code": ["发票代码"],
    "date": ["开票日期", "售票日期", "购票日期", "开票时间", "日期", "开票日"],
    "seller": ["销方名称", "销售方名称", "销售方单位名称", "销货单位名称", "销售方", "销货单位", "销方", "开票单位", "销售单位", "销货方"],
    "buyer": ["购买方名称", "购方名称", "购买方单位名称", "购方单位名称", "购方单位", "购买方", "购方", "客户名称", "付款单位", "受票方"],
    "amount_total": ["价税合计", "价税合计金额", "含税金额", "开票金额", "总金额", "价税合计(小写)"],
    "amount_excl": ["金额", "不含税金额", "计税金额", "未税金额", "不含税价"],
    "tax_amount": ["税额", "税额合计", "税金", "税款"],
    "tax_rate": ["税率", "征收率", "发票税率", "税点", "税率/征收率"],
    "invoice_type": ["发票票种", "发票类型", "票种", "发票种类", "种类", "开具类型"],
    "content": ["货物或应税劳务名称", "货物或应税劳务、服务名称", "货物或应税劳务", "开票内容", "发票内容", "项目名称",
                "货物名称", "商品名称", "货物", "开票项目", "劳务名称", "服务名称"],
    "status": ["发票状态", "状态"],
    "positive": ["是否正数发票", "正数发票", "正负"],
    "remark": ["备注"],
    "special_biz": ["特定业务类型"],
    "drawer": ["开票人"],
    "project_code": ["工程编号", "项目编码", "工程编码"],
    "project_name": ["工程名称"],
    "has_contract": ["有无合同", "是否合同"],
    "receipt_date": ["收款日期", "到账日期", "回款日期"],
    "receipt_amount": ["收款金额", "到账金额", "回款金额"],
}


def _norm_header(v) -> str:
    s = unicodedata.normalize("NFKC", str(v or ""))
    s = s.replace("\u3000", " ").replace("\xa0", " ")
    s = re.sub(r"\s+", "", s)
    s = s.replace("（", "(").replace("）", ")")
    s = re.sub(r"\((元|人民币|小写|含税|不含税|税额|金额)\)$", "", s)
    return s.strip("*:：")


_INV_ALIAS_LOOKUP = {}
for _fld, _names in _INV_HEADER_ALIASES.items():
    for _nm in _names:
        _INV_ALIAS_LOOKUP.setdefault(_norm_header(_nm), _fld)


def _inv_opt_float(v):
    if v is None:
        return None
    if isinstance(v, str) and not v.strip():
        return None
    s = clean_text(v)
    if s in ("", "-", "--", "—", "/", "***"):
        return None
    return to_float(v)


def _inv_rate(v):
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        x = float(v)
        if x == 0:
            return 0.0
        if 0 < x < 1:
            return round(x, 6)
        if 1 <= x <= 20:
            return round(x / 100.0, 6)
        return None
    s = clean_text(v).replace("％", "%")
    if not s:
        return None
    if any(k in s for k in ("免税", "不征税", "不征", "零税率", "免征")):
        return 0.0
    m = re.search(r"(\d+(?:\.\d+)?)\s*%", s)
    if m:
        return round(float(m.group(1)) / 100.0, 6)
    try:
        x = float(s)
    except ValueError:
        return None
    if x == 0:
        return 0.0
    if 0 < x < 1:
        return round(x, 6)
    if 1 <= x <= 20:
        return round(x / 100.0, 6)
    return None


def _inv_snap_rate(excl, tax):
    try:
        ex = float(excl or 0)
        tx = float(tax or 0)
    except (TypeError, ValueError):
        return None
    if ex > 0:
        r = tx / ex
        for c in (0.0, 0.01, 0.03, 0.05, 0.06, 0.09, 0.13):
            if abs(r - c) <= 0.004:
                return round(c, 6)
    return None


def _inv_name_clean(s: str) -> str:
    """去除单位名称中的开票备注噪音（“开票信息:”“税号…”、重复的“有限公司”），便于与本公司名称比对。"""
    s = re.sub(r"^(?:开票信息|开票资料|购买方名称|销售方名称|名称)[:：]?", "", s)
    s = re.sub(r"(?:税号|纳税人识别号|统一社会信用代码).*$", "", s)
    s = re.sub(r"(?:有限公司|有限责任公司)(?:有限公司|有限责任公司)+$", "有限公司", s)
    return s.strip(":：,，;；.。 ")


def _inv_names_match(a: str, b: str) -> bool:
    """判断两个单位名称是否指向同一家公司：容忍开票备注噪音与个别错别字。"""
    na, nb = normalize_name(a), normalize_name(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    sa, sb = _inv_name_clean(na), _inv_name_clean(nb)
    if sa and sb and sa == sb:
        return True
    # 个别错别字（如 安徽/安微、科/料）容错；注意不能按“包含”匹配，
    # 否则“某某公司芜湖分公司”会被误认成“某某公司”本身
    if min(len(sa), len(sb)) >= 8:
        from difflib import SequenceMatcher
        if SequenceMatcher(None, sa, sb).ratio() >= 0.85:
            return True
    return False


def _inv_guess_kind(seller, buyer, company_names, default_kind):
    """按购方/销方与本公司的匹配关系判断进项/销项。返回 (kind, auto)。"""
    comps = [clean_text(c) for c in (company_names or []) if clean_text(c)]
    if comps:
        s_hit = bool(clean_text(seller)) and any(_inv_names_match(seller, c) for c in comps)
        b_hit = bool(clean_text(buyer)) and any(_inv_names_match(buyer, c) for c in comps)
        if b_hit and not s_hit:
            return "in", True
        if s_hit and not b_hit:
            return "out", True
        if s_hit and b_hit:
            return "out", True
    return ("out" if default_kind == "out" else "in"), False


def _inv_kind_text(raw_type, kind):
    t = clean_text(raw_type)
    if kind == "out":
        ik = "专票" if "专" in t else "普票"
        return ik, (t or ik)
    return "", (t or "发票")


def _inv_make_item(source, filename, sheet, kind, auto_kind, date_s, no, seller, buyer, raw_type,
                   content, total, excl, taxv, rate, note, positive):
    invoice_kind, invoice_type = _inv_kind_text(raw_type, kind)
    warnings = []
    if not auto_kind:
        warnings.append("未能与本公司名称匹配，已按当前页签归类，可在预览中修改进项/销项")
    if positive and ("否" in positive or "红" in positive):
        warnings.append("红字（负数）发票")
    if not content:
        warnings.append("无开票内容")
    return {
        "ok": True,
        "source": source,
        "filename": filename,
        "sheet": sheet,
        "kind": kind,
        "auto_kind": bool(auto_kind),
        "date": date_s,
        "invoice_no": no,
        "seller": seller,
        "buyer": buyer,
        "invoice_type": invoice_type,
        "invoice_kind": invoice_kind,
        "content": content,
        "amount_total": round(float(total or 0), 2),
        "amount_excl": round(float(excl or 0), 2),
        "tax_amount": round(float(taxv or 0), 2),
        "tax_rate": (round(float(rate), 6) if rate is not None else None),
        "tax_rate_text": fmt_percent(rate),
        "note": note[:200],
        "warnings": warnings,
    }


_INV_BLANK_NOS = {"", "-", "--", "—", "——", "/", "//", "*", "**", "***", "无", "none", "null", "nan"}


def _inv_norm_no(v) -> str:
    """发票号码归一化：Excel 数值型号码（如 13874346.0）转为整数字符串；
    “--”“-”“/”“无”等占位符视为空（税务局导出中纸质发票的数电发票号码列为 “--”，
    不能当作发票号码，否则所有纸质发票会被归并成同一张）。"""
    if v is None:
        return ""
    if isinstance(v, float):
        if v != v:  # NaN
            return ""
        if v.is_integer():
            return str(int(v))
        return clean_text(v)
    if isinstance(v, int):
        return str(v)
    s = clean_text(v)
    if re.fullmatch(r"\d+\.0+", s):
        s = s.split(".", 1)[0]
    if s.strip().lower() in _INV_BLANK_NOS:
        return ""
    return s


def _inv_header_map(row):
    mp = {}
    for j, cell in enumerate(row or []):
        key = _INV_ALIAS_LOOKUP.get(_norm_header(cell))
        if key and key not in mp:
            mp[key] = j
    return mp


def _inv_detect_header(rows):
    """自动定位表头行，支持单行表头与两行合并表头；返回 (数据起始行前一行索引, 列映射)。"""
    best_i, best_map, best_score = -1, None, 0
    n = min(len(rows), 25)
    for i in range(n):
        row = rows[i]
        if not row:
            continue
        mp = _inv_header_map(row)
        score = len(mp)
        if score > best_score and score >= 3 and ("invoice_no" in mp or "digital_no" in mp) and any(
                k in mp for k in ("amount_total", "amount_excl", "tax_amount", "date")):
            best_i, best_map, best_score = i, mp, score
        # 两行表头（第一行大类、第二行子列，如销售台账：日期/种类/开票内容[发票号 购买方 开票内容 开票金额 税率 税额 工程名称]/工程编号…）
        if i + 1 < len(rows):
            nxt = _inv_header_map(rows[i + 1])
            if nxt:
                comb = dict(mp)
                comb.update(nxt)
                cscore = len(comb)
                if cscore > best_score and cscore >= 4 and ("invoice_no" in comb or "digital_no" in comb) and any(
                        k in comb for k in ("amount_total", "amount_excl", "tax_amount", "date")):
                    best_i, best_map, best_score = i + 1, comb, cscore
    return best_i, (best_map or {})


def _inv_cell(row, mp, key):
    j = mp.get(key)
    if j is None or row is None or j >= len(row):
        return None
    return row[j]


def _inv_eff_no(row, mp):
    d = _inv_norm_no(_inv_cell(row, mp, "digital_no"))
    if d:
        return d
    n = _inv_norm_no(_inv_cell(row, mp, "invoice_no"))
    return n


def parse_invoice_excel(filename: str, data: bytes, company_names=None, default_kind="in"):
    """识别发票 Excel（税务局全量发票查询导出 / 原有发票台账），返回逐张发票结果。"""
    company_names = [clean_text(c) for c in (company_names or []) if clean_text(c)]
    try:
        sheets = read_tabular(filename, data)
    except Exception as e:
        raise ValueError(f"无法读取 Excel 文件：{e}")
    if not sheets:
        raise ValueError("文件中没有工作表")

    tax_inv = {}     # 发票号码 -> 基础信息记录
    tax_lines = {}   # 发票号码 -> 明细行汇总
    void_nos = set()  # 已作废发票号码（多行明细 / 多个工作表重复出现时只统计一次）
    items = []
    skipped = {}
    used_sheets = []
    ignored_sheets = []
    formats = set()

    def skip(reason, n=1):
        skipped[reason] = skipped.get(reason, 0) + n

    for sh in sheets:
        rows = sh.get("rows") or []
        sname = sh.get("name") or ""
        hdr, mp = _inv_detect_header(rows)
        if hdr < 0:
            if any(any(clean_text(c) for c in (r or [])) for r in rows[:3]):
                ignored_sheets.append(sname)
            continue
        is_tax = ("digital_no" in mp) or (
            ("status" in mp or "positive" in mp or "special_biz" in mp)
            and "invoice_type" in mp and "seller" in mp and "buyer" in mp
        )
        is_sales_ledger = (
            not is_tax
            and "invoice_no" in mp and "buyer" in mp and ("amount_total" in mp or "amount_excl" in mp)
            and "seller" not in mp
            and any(k in mp for k in ("receipt_date", "receipt_amount", "project_code", "has_contract", "project_name"))
        )
        if is_tax:
            formats.add("tax")
            line_sheet = "content" in mp
            used_sheets.append({"name": sname, "role": "税务局导出 · 发票明细行" if line_sheet else "税务局导出 · 发票基础信息"})
            for row in rows[hdr + 1:]:
                if not row or all(clean_text(c) == "" for c in row):
                    continue
                head_txt = [clean_text(c) for c in row[:5]]
                if any(t in ("合计", "合计行", "总计", "小计") or t.startswith("合计") for t in head_txt):
                    continue
                no = _inv_eff_no(row, mp)
                if not no:
                    continue
                status = clean_text(_inv_cell(row, mp, "status"))
                if "作废" in status:
                    void_nos.add(no)
                    continue
                date_s = parse_date(_inv_cell(row, mp, "date"))
                seller = clean_name(_inv_cell(row, mp, "seller"))
                buyer = clean_name(_inv_cell(row, mp, "buyer"))
                raw_type = clean_text(_inv_cell(row, mp, "invoice_type"))
                content = clean_text(_inv_cell(row, mp, "content"))
                a_ex = _inv_opt_float(_inv_cell(row, mp, "amount_excl"))
                taxv = _inv_opt_float(_inv_cell(row, mp, "tax_amount"))
                a_tot = _inv_opt_float(_inv_cell(row, mp, "amount_total"))
                rate = _inv_rate(_inv_cell(row, mp, "tax_rate"))
                remark = clean_text(_inv_cell(row, mp, "remark"))
                pos = clean_text(_inv_cell(row, mp, "positive"))
                if line_sheet:
                    ln = tax_lines.setdefault(no, {"names": [], "rates": [], "excl": 0.0, "tax": 0.0, "total": 0.0})
                    if content and content not in ln["names"]:
                        ln["names"].append(content)
                    if rate is not None and rate not in ln["rates"]:
                        ln["rates"].append(rate)
                    ln["excl"] += a_ex or 0.0
                    ln["tax"] += taxv or 0.0
                    ln["total"] += a_tot if a_tot is not None else ((a_ex or 0.0) + (taxv or 0.0))
                    base = tax_inv.get(no)
                    if not base:
                        tax_inv[no] = {
                            "date": date_s, "seller": seller, "buyer": buyer, "raw_type": raw_type,
                            "remark": remark, "positive": pos, "amount_total": None,
                            "amount_excl": None, "tax_amount": None, "sheet": sname,
                        }
                    else:
                        if not base.get("date"):
                            base["date"] = date_s
                        if not base.get("seller"):
                            base["seller"] = seller
                        if not base.get("buyer"):
                            base["buyer"] = buyer
                        if not base.get("raw_type"):
                            base["raw_type"] = raw_type
                else:
                    prev = tax_inv.get(no)
                    if prev is not None and prev.get("amount_total") is not None:
                        continue
                    tax_inv[no] = {
                        "date": date_s, "seller": seller, "buyer": buyer, "raw_type": raw_type,
                        "remark": remark, "positive": pos, "amount_total": a_tot,
                        "amount_excl": a_ex, "tax_amount": taxv, "sheet": sname,
                    }
        elif is_sales_ledger:
            formats.add("excel")
            used_sheets.append({"name": sname, "role": "销售发票台账（开票 + 到账明细）"})
            seller_name = company_names[0] if company_names else ""
            last_item = None

            def _sales_receipt(row):
                rd = parse_date(_inv_cell(row, mp, "receipt_date"))
                ra = _inv_opt_float(_inv_cell(row, mp, "receipt_amount"))
                if rd and ra is not None and ra > 0.004:
                    return {"date": rd, "amount": round(ra, 2)}
                return None

            for row in rows[hdr + 1:]:
                if not row or all(clean_text(c) == "" for c in row):
                    continue
                head_txt = [clean_text(c) for c in row[:3]]
                if any(t in ("合计", "合计行", "总计", "小计") or t.startswith("合计") for t in head_txt):
                    continue
                no = _inv_norm_no(_inv_cell(row, mp, "invoice_no"))
                if no:
                    date_s = parse_date(_inv_cell(row, mp, "date"))
                    if not date_s:
                        skip("缺少或无法识别开票日期")
                        last_item = None
                        continue
                    buyer = clean_name(_inv_cell(row, mp, "buyer"))
                    if not buyer:
                        skip("缺少购买方名称")
                        last_item = None
                        continue
                    total = _inv_opt_float(_inv_cell(row, mp, "amount_total"))
                    if total is None:
                        # 部分销售台账把“开票金额”简写为“金额”，该列实际为价税合计
                        total = _inv_opt_float(_inv_cell(row, mp, "amount_excl"))
                    if total is None:
                        skip("缺少开票金额")
                        last_item = None
                        continue
                    if abs(total) < 0.005:
                        skip("金额为 0")
                        last_item = None
                        continue
                    taxv = _inv_opt_float(_inv_cell(row, mp, "tax_amount"))
                    rate = _inv_rate(_inv_cell(row, mp, "tax_rate"))
                    if taxv is None:
                        taxv = round(total - total / (1 + rate), 2) if rate is not None else 0.0
                    excl = round(total - taxv, 2)
                    if rate is None:
                        rate = _inv_snap_rate(excl, taxv)
                    raw_type = clean_text(_inv_cell(row, mp, "invoice_type"))
                    content = clean_text(_inv_cell(row, mp, "content"))
                    code = clean_text(_inv_cell(row, mp, "project_code"))
                    pname = clean_text(_inv_cell(row, mp, "project_name"))
                    contract = clean_text(_inv_cell(row, mp, "has_contract"))
                    note = clean_text(_inv_cell(row, mp, "remark"))
                    item = _inv_make_item("excel", filename, sname, "out", True, date_s, no, seller_name, buyer,
                                          raw_type, content, total, excl, taxv, rate, note, "")
                    if re.search(r"[；;、,，]", no) or re.search(r"\d\s*[-~—]\s*\d", no):
                        item["warnings"].append("发票号码单元格含多个号码，已按原样登记，可按需拆分或修改")
                    rc = _sales_receipt(row)
                    item["receipts"] = [rc] if rc else []
                    item["project_code"] = code[:60]
                    item["project_name"] = pname[:200]
                    item["has_contract"] = 1 if ("有" in contract or contract.lower() in ("1", "true", "yes", "是", "y")) else 0
                    items.append(item)
                    last_item = item
                else:
                    rc = _sales_receipt(row)
                    if rc and last_item is not None:
                        last_item["receipts"].append(rc)
                    elif rc or _inv_cell(row, mp, "receipt_date") not in (None, "") or _inv_cell(row, mp, "receipt_amount") not in (None, ""):
                        skip("缺少发票号码（或无对应发票的收款行）")
        else:
            if not (("seller" in mp or "buyer" in mp) and ("amount_total" in mp or "amount_excl" in mp or "tax_amount" in mp)):
                ignored_sheets.append(sname)
                continue
            formats.add("excel")
            used_sheets.append({"name": sname, "role": "原有发票 Excel 台账"})
            has_seller = "seller" in mp
            has_buyer = "buyer" in mp
            carry = {"seller": "", "buyer": ""}
            for row in rows[hdr + 1:]:
                if not row or all(clean_text(c) == "" for c in row):
                    continue
                head_txt = [clean_text(c) for c in row[:3]]
                if any(t in ("合计", "合计行", "总计", "小计") or t.startswith("合计") for t in head_txt):
                    continue
                s_raw = clean_name(_inv_cell(row, mp, "seller"))
                if s_raw:
                    carry["seller"] = s_raw
                seller = carry["seller"] if has_seller else ""
                b_raw = clean_name(_inv_cell(row, mp, "buyer"))
                if b_raw:
                    carry["buyer"] = b_raw
                buyer = carry["buyer"] if has_buyer else ""
                raw_type = clean_text(_inv_cell(row, mp, "invoice_type"))
                no = _inv_eff_no(row, mp)
                if not no:
                    if _inv_cell(row, mp, "date") not in (None, "") or any(
                            _inv_cell(row, mp, k) not in (None, "") for k in ("amount_total", "amount_excl", "tax_amount")):
                        skip("缺少发票号码（可能为付款登记行或汇总行）")
                    continue
                date_s = parse_date(_inv_cell(row, mp, "date"))
                if not date_s:
                    skip("缺少或无法识别开票日期")
                    continue
                total = _inv_opt_float(_inv_cell(row, mp, "amount_total"))
                excl = _inv_opt_float(_inv_cell(row, mp, "amount_excl"))
                taxv = _inv_opt_float(_inv_cell(row, mp, "tax_amount"))
                rate = _inv_rate(_inv_cell(row, mp, "tax_rate"))
                if raw_type:
                    rt = raw_type.strip()
                    m2 = re.match(r"^(\d+(?:\.\d+)?)\s*(专|普)?$", rt)
                    if m2:
                        v = float(m2.group(1))
                        if 0 < v <= 20:
                            if rate is None:
                                rate = round(v / 100.0, 6)
                            if m2.group(2) == "普":
                                raw_type = "普通发票"
                            else:
                                raw_type = "增值税专用发票"
                        elif v == 0:
                            if rate is None:
                                rate = 0.0
                            raw_type = "普通发票"
                    elif rt in ("普", "普票", "普通发票", "普专"):
                        raw_type = "普通发票"
                    elif rt in ("专", "专票", "专用发票"):
                        raw_type = "增值税专用发票"
                if total is None and excl is None and taxv is None:
                    skip("缺少金额")
                    continue
                if total is None and (excl is not None or taxv is not None):
                    total = round((excl or 0.0) + (taxv or 0.0), 2)
                if excl is None and taxv is not None:
                    excl = round(total - taxv, 2)
                if taxv is None and excl is not None:
                    taxv = round(total - excl, 2)
                if excl is None and rate:
                    ex = round(total / (1 + rate), 2)
                    excl = ex
                    taxv = round(total - ex, 2)
                if excl is None:
                    excl = total
                    taxv = 0.0
                if rate is None:
                    rate = _inv_snap_rate(excl, taxv)
                if abs(total) < 0.005:
                    skip("金额为 0")
                    continue
                kind, auto_kind = _inv_guess_kind(seller, buyer, company_names, default_kind)
                if not auto_kind:
                    if has_seller and not has_buyer:
                        kind, auto_kind = "in", True
                    elif has_buyer and not has_seller:
                        kind, auto_kind = "out", True
                if kind == "in" and not seller:
                    skip("缺少销售方名称")
                    continue
                if kind == "out" and not buyer:
                    skip("缺少购买方名称")
                    continue
                content = clean_text(_inv_cell(row, mp, "content"))
                note = clean_text(_inv_cell(row, mp, "remark"))
                items.append(_inv_make_item("excel", filename, sname, kind, auto_kind, date_s, no, seller, buyer,
                                            raw_type, content, total, excl, taxv, rate, note, ""))

    for no in void_nos:
        tax_inv.pop(no, None)
        tax_lines.pop(no, None)
    if void_nos:
        skip("作废发票", len(void_nos))
    for no, rec in tax_inv.items():
        ln = tax_lines.get(no) or {}
        names = ln.get("names") or []
        content = "；".join(names)
        excl = rec["amount_excl"] if rec["amount_excl"] is not None else (round(ln.get("excl", 0.0), 2) if ln else None)
        taxv = rec["tax_amount"] if rec["tax_amount"] is not None else (round(ln.get("tax", 0.0), 2) if ln else None)
        total = rec["amount_total"] if rec["amount_total"] is not None else (round(ln.get("total", 0.0), 2) if ln else None)
        rates = ln.get("rates") or []
        if len(rates) == 1:
            rate = rates[0]
        elif len(rates) > 1:
            rate = None
        else:
            rate = _inv_snap_rate(excl, taxv)
        if total is None:
            total = round((excl or 0.0) + (taxv or 0.0), 2)
        if excl is None:
            excl = round(total - (taxv or 0.0), 2)
        if taxv is None:
            taxv = round(total - excl, 2)
        if not rec.get("date"):
            skip("缺少开票日期")
            continue
        kind, auto_kind = _inv_guess_kind(rec.get("seller"), rec.get("buyer"), company_names, default_kind)
        if kind == "in" and not rec.get("seller"):
            skip("缺少销售方名称")
            continue
        if kind == "out" and not rec.get("buyer"):
            skip("缺少购买方名称")
            continue
        items.append(_inv_make_item("tax", filename, rec.get("sheet") or "", kind, auto_kind,
                                    rec.get("date"), no, rec.get("seller") or "", rec.get("buyer") or "",
                                    rec.get("raw_type") or "", content, total, excl, taxv, rate,
                                    rec.get("remark") or "", rec.get("positive") or ""))

    if "tax" in formats and "excel" in formats:
        fmt = "mixed"
    elif "tax" in formats:
        fmt = "tax"
    elif "excel" in formats:
        fmt = "excel"
    else:
        fmt = "unknown"
    if not items and not used_sheets:
        raise ValueError("未识别到发票数据：请确认文件是税务局导出的“全量发票查询导出”Excel，或包含发票号码、开票日期、金额/价税合计的发票台账 Excel。")
    return {
        "filename": filename,
        "format": fmt,
        "items": items,
        "sheets": used_sheets,
        "ignored_sheets": ignored_sheets,
        "skipped": [{"reason": k, "count": v} for k, v in skipped.items()],
    }
