# -*- coding: utf-8 -*-
"""业务部：招投标一览表（字段对应《招投标一览表.xlsx》投标信息汇总表）。

支持：列表查询（开标日期区间 / 区域 / 业主单位 / 投标单位 / 中标单位模糊筛选 / 关键字）、新增、修改、删除、
按原表格式导入预览与提交、导入招标公告（PDF / 粘贴正文 / 网址抓取，规则识别，多标段拆行）、按原表版式导出 Excel（跟随筛选条件）。
"""
import ipaddress
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

from flask import Blueprint, jsonify, request

import exports as xls
from core import body, get_company_or_404, query_int, xlsx_response
from db import db_session, now_str
from parsers import (
    _decode_text,
    clean_text,
    parse_bidding_announcement,
    parse_bidding_announcement_text,
    parse_bidding_workbook,
    parse_date,
    to_float,
)

bp = Blueprint("bidding", __name__)

_TEXT_FIELDS = ("date", "time", "project_name", "region", "owner_unit", "participated",
                "bidder_unit", "winner_unit", "remark")
_MONEY_FIELDS = ("control_price", "bid_price", "signup_fee", "guarantee_fee", "bid_doc_fee", "qualification_fee")


def _opt_money(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, str) and not v.strip():
        return None
    if v in ("/", "-", "—", ""):
        return None
    amt = round(to_float(v), 2)
    if amt < 0:
        raise ValueError("金额不能为负数")
    return amt


def _norm_time(v) -> str:
    s = clean_text(v)
    if not s:
        return ""
    m = re.match(r"^(\d{1,2})[:：时](\d{1,2})?", s)
    if m:
        hh, mm = int(m.group(1)), int(m.group(2) or 0)
        if 0 <= hh < 24 and 0 <= mm < 60:
            return f"{hh:02d}:{mm:02d}"
    if re.fullmatch(r"\d{1,2}", s):
        hh = int(s)
        if 0 <= hh < 24:
            return f"{hh:02d}:00"
    raise ValueError(f"时间格式无效：{s}（请使用 09:00 形式）")


def _bid_payload(data, existing=None):
    def pick(key, default=""):
        if key in data:
            return data.get(key)
        return existing[key] if existing is not None else default

    raw_name = clean_text(pick("project_name"))
    if not raw_name:
        raise ValueError("请填写项目名称")
    raw_date = clean_text(pick("date"))
    date_s = ""
    if raw_date:
        date_s = parse_date(raw_date)
        if not date_s:
            raise ValueError("日期格式无效，请使用 2023-01-19 形式")
    p = {
        "date": date_s,
        "time": _norm_time(pick("time")),
        "project_name": raw_name[:300],
        "region": clean_text(pick("region"))[:60],
        "owner_unit": clean_text(pick("owner_unit"))[:200],
        "control_price": _opt_money(data.get("control_price") if "control_price" in data else (existing["control_price"] if existing is not None else None)),
        "bid_price": _opt_money(data.get("bid_price") if "bid_price" in data else (existing["bid_price"] if existing is not None else None)),
        "participated": clean_text(pick("participated"))[:20],
        "bidder_unit": clean_text(pick("bidder_unit"))[:200],
        "winner_unit": clean_text(pick("winner_unit"))[:200],
        "remark": clean_text(pick("remark"))[:500],
        "signup_fee": _opt_money(data.get("signup_fee") if "signup_fee" in data else (existing["signup_fee"] if existing is not None else None)),
        "guarantee_fee": _opt_money(data.get("guarantee_fee") if "guarantee_fee" in data else (existing["guarantee_fee"] if existing is not None else None)),
        "bid_doc_fee": _opt_money(data.get("bid_doc_fee") if "bid_doc_fee" in data else (existing["bid_doc_fee"] if existing is not None else None)),
        "qualification_fee": _opt_money(data.get("qualification_fee") if "qualification_fee" in data else (existing["qualification_fee"] if existing is not None else None)),
    }
    return p


def _money_key(v):
    return "" if v is None else f"{round(float(v), 2):.2f}"


def _bid_dedupe_key(row):
    return (
        clean_text(row.get("date")),
        clean_text(row.get("time")),
        clean_text(row.get("project_name")),
        clean_text(row.get("region")),
        clean_text(row.get("owner_unit")),
        clean_text(row.get("bidder_unit")),
        clean_text(row.get("winner_unit")),
        _money_key(row.get("control_price")),
        _money_key(row.get("bid_price")),
    )


def _split_bidders(text: str):
    return [x.strip() for x in re.split(r"[、,，;；/|]+", text or "") if x.strip()]


def _bid_options(conn, cid: int):
    regions, owners, bidders, winners = set(), set(), set(), set()
    for r in conn.execute(
        "SELECT DISTINCT region, owner_unit, bidder_unit, winner_unit FROM bids WHERE company_id=?", (cid,)
    ).fetchall():
        if clean_text(r["region"]):
            regions.add(clean_text(r["region"]))
        if clean_text(r["owner_unit"]):
            owners.add(clean_text(r["owner_unit"]))
        for b in _split_bidders(r["bidder_unit"]):
            bidders.add(b)
        if clean_text(r["winner_unit"]):
            winners.add(clean_text(r["winner_unit"]))
    return {
        "regions": sorted(regions),
        "owner_units": sorted(owners),
        "bidder_units": sorted(bidders),
        "winner_units": sorted(winners),
    }


def _bid_date_bound(v, label: str) -> str:
    s = clean_text(v)
    if not s:
        return ""
    d = parse_date(s)
    if not d:
        raise ValueError(f"{label}格式无效，请使用 2024-01-31 形式")
    return d


def _bid_where(args, cid: int):
    """筛选条件：开标日期区间（date_from/date_to，按 date 字段过滤）、
    区域 / 业主单位 / 投标单位 / 中标单位（均按包含模糊匹配）、关键字。"""
    where = ["company_id=?"]
    params = [cid]
    date_from = _bid_date_bound(args.get("date_from"), "开始日期")
    date_to = _bid_date_bound(args.get("date_to"), "结束日期")
    if date_from or date_to:
        where.append("date<>''")
        if date_from:
            where.append("date>=?")
            params.append(date_from)
        if date_to:
            where.append("date<=?")
            params.append(date_to)
    for key in ("region", "owner_unit", "bidder_unit", "winner_unit"):
        val = clean_text(args.get(key))
        if val:
            where.append(f"{key} LIKE ?")
            params.append(f"%{val}%")
    q = clean_text(args.get("q"))
    if q:
        like = f"%{q}%"
        where.append("(project_name LIKE ? OR region LIKE ? OR owner_unit LIKE ? OR bidder_unit LIKE ? OR winner_unit LIKE ? OR remark LIKE ?)")
        params.extend([like] * 6)
    return " AND ".join(where), params


@bp.get("/api/bids")
def api_bids():
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    with db_session() as conn:
        get_company_or_404(conn, cid)
        where, params = _bid_where(request.args, cid)
        rows = [dict(r) for r in conn.execute(
            f"SELECT * FROM bids WHERE {where} ORDER BY CASE WHEN date='' THEN 1 ELSE 0 END, date DESC, id DESC",
            params,
        ).fetchall()]
        options = _bid_options(conn, cid)
    return jsonify(ok=True, bids=rows, total=len(rows), options=options)


@bp.post("/api/bids")
def api_bid_create():
    data = body()
    cid = int(data.get("company_id") or 0)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        p = _bid_payload(data)
        ts = now_str()
        cur = conn.execute(
            """INSERT INTO bids(company_id, date, time, project_name, region, owner_unit, control_price, bid_price,
               participated, bidder_unit, winner_unit, remark, signup_fee, guarantee_fee, bid_doc_fee, qualification_fee,
               created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (cid, p["date"], p["time"], p["project_name"], p["region"], p["owner_unit"], p["control_price"],
             p["bid_price"], p["participated"], p["bidder_unit"], p["winner_unit"], p["remark"], p["signup_fee"],
             p["guarantee_fee"], p["bid_doc_fee"], p["qualification_fee"], ts, ts),
        )
        row = dict(conn.execute("SELECT * FROM bids WHERE id=?", (cur.lastrowid,)).fetchone())
    return jsonify(ok=True, bid=row)


@bp.put("/api/bids/<int:bid>")
def api_bid_update(bid):
    data = body()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM bids WHERE id=?", (bid,)).fetchone()
        if not row:
            raise ValueError("投标记录不存在")
        existing = dict(row)
        p = _bid_payload(data, existing)
        conn.execute(
            """UPDATE bids SET date=?, time=?, project_name=?, region=?, owner_unit=?, control_price=?, bid_price=?,
               participated=?, bidder_unit=?, winner_unit=?, remark=?, signup_fee=?, guarantee_fee=?, bid_doc_fee=?,
               qualification_fee=?, updated_at=? WHERE id=?""",
            (p["date"], p["time"], p["project_name"], p["region"], p["owner_unit"], p["control_price"], p["bid_price"],
             p["participated"], p["bidder_unit"], p["winner_unit"], p["remark"], p["signup_fee"], p["guarantee_fee"],
             p["bid_doc_fee"], p["qualification_fee"], now_str(), bid),
        )
        row = dict(conn.execute("SELECT * FROM bids WHERE id=?", (bid,)).fetchone())
    return jsonify(ok=True, bid=row)


@bp.delete("/api/bids/<int:bid>")
def api_bid_delete(bid):
    with db_session() as conn:
        row = conn.execute("SELECT id FROM bids WHERE id=?", (bid,)).fetchone()
        if not row:
            raise ValueError("投标记录不存在")
        conn.execute("DELETE FROM bids WHERE id=?", (bid,))
    return jsonify(ok=True)


@bp.post("/api/bids/import/preview")
def api_bid_import_preview():
    f = request.files.get("file")
    if not f or not f.filename:
        raise ValueError("请选择招投标一览表文件")
    parsed = parse_bidding_workbook(f.filename, f.read())
    return jsonify(ok=True, **parsed, filename=f.filename)


def _ann_validate_url(url: str) -> str:
    u = clean_text(url)[:1000]
    if not u:
        raise ValueError("请填写公告网址")
    if "://" not in u:
        u = "https://" + u
    p = urllib.parse.urlparse(u)
    if p.scheme not in ("http", "https"):
        raise ValueError("网址仅支持 http / https 协议")
    if not p.hostname:
        raise ValueError("网址格式不正确，请填写完整的网页地址")
    return u


def _ann_check_public_host(host: str):
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        raise ValueError(f"无法解析网址域名：{host}，请检查网址是否正确")
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0].split("%")[0])
        except ValueError:
            continue
        if getattr(ip, "ipv4_mapped", None):
            ip = ip.ipv4_mapped
        if not ip.is_global:
            raise ValueError("仅支持抓取公网网址的公告页面（本机 / 内网地址不可用）")


class _AnnSafeRedirect(urllib.request.HTTPRedirectHandler):
    """跟随跳转时逐跳校验目标地址，避免被跳转到内网。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        u = _ann_validate_url(newurl)
        _ann_check_public_host(urllib.parse.urlparse(u).hostname)
        return super().redirect_request(req, fp, code, msg, headers, u)


def _fetch_announcement_url(url: str):
    """抓取公网招标公告页面（HTML 或 PDF 链接）并识别。受反爬限制时给出粘贴正文的提示。"""
    u = _ann_validate_url(url)
    _ann_check_public_host(urllib.parse.urlparse(u).hostname)
    req = urllib.request.Request(u, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/pdf,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    opener = urllib.request.build_opener(_AnnSafeRedirect)
    try:
        with opener.open(req, timeout=18) as resp:
            ctype = resp.headers.get("Content-Type") or ""
            charset = resp.headers.get_content_charset()
            raw = resp.read(4 * 1024 * 1024 + 1)
    except urllib.error.HTTPError as e:
        if e.code in (403, 412, 429, 520, 521, 522, 523, 524, 503):
            raise ValueError(
                f"目标网站限制了自动抓取（HTTP {e.code}，可能有反爬验证）。"
                "请用浏览器打开该网址，复制公告正文后改用「粘贴正文」识别")
        raise ValueError(f"网页打开失败（HTTP {e.code}），请检查网址是否正确")
    except ValueError:
        raise
    except Exception as e:
        raise ValueError(f"网页读取失败：{e}（请检查网络或改用「粘贴正文」识别）")
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("网页内容超过 4MB，请用浏览器打开后复制公告正文改用「粘贴正文」识别")
    if raw[:5] == b"%PDF":
        return parse_bidding_announcement("download.pdf", raw)
    head = raw[:6000].decode("utf-8", "ignore").lower()
    if ("__jsl_clearance" in head or "jiasule" in head or "加速乐" in head
            or "yunsuo" in head or "__jsl_" in head):
        raise ValueError("目标网站有反爬验证（如加速乐 / 云锁等），程序无法直接抓取。请用浏览器打开该网址，复制公告正文后改用「粘贴正文」识别")
    if charset:
        try:
            text = raw.decode(charset, errors="replace")
        except LookupError:
            text = _decode_text(raw)
    else:
        m = re.search(rb"charset=[\"']?([A-Za-z0-9_\-]+)", raw[:4000], re.I)
        if m:
            try:
                text = raw.decode(m.group(1).decode("ascii", "ignore"), errors="replace")
            except LookupError:
                text = _decode_text(raw)
        else:
            text = _decode_text(raw)
    visible = re.sub(r"\s+", "", re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", text))
    visible = re.sub(r"<[^>]+>", "", visible)
    if len(visible) < 60:
        raise ValueError("未能从该网页提取到公告正文（页面可能依赖脚本加载或需要登录），请用浏览器打开后复制正文改用「粘贴正文」识别")
    return parse_bidding_announcement_text(text)


@bp.post("/api/bids/import/announcement/preview")
def api_bid_announcement_preview():
    """导入招标公告预览：上传文件（file）/ 粘贴正文（text）/ 网址（url）三选一。"""
    f = request.files.get("file")
    if f and f.filename:
        data = f.read(30 * 1024 * 1024 + 1)
        if len(data) > 30 * 1024 * 1024:
            raise ValueError("公告文件超过 30MB，请压缩或改用「粘贴正文」识别")
        parsed = parse_bidding_announcement(f.filename, data)
        source = f.filename
    else:
        data = body() or {}
        url = clean_text(data.get("url"))
        if url:
            parsed = _fetch_announcement_url(url)
            source = url
        else:
            text = str(data.get("text") or "")
            if not text.strip():
                raise ValueError("请上传公告文件、粘贴公告正文，或填写公告网址")
            if len(text) > 600000:
                raise ValueError("粘贴的正文过长，请只复制公告正文部分再试")
            parsed = parse_bidding_announcement_text(text)
            source = "粘贴正文"
    return jsonify(ok=True, **parsed, source=source)


@bp.post("/api/bids/import/commit")
def api_bid_import_commit():
    data = body()
    cid = int(data.get("company_id") or 0)
    rows = data.get("rows") or []
    if not rows:
        raise ValueError("没有可导入的投标记录")
    inserted = skipped = invalid = 0
    with db_session() as conn:
        get_company_or_404(conn, cid)
        existing = set()
        existing_pairs = set()
        for r in conn.execute(
            """SELECT date, time, project_name, region, owner_unit, bidder_unit, winner_unit, control_price, bid_price
               FROM bids WHERE company_id=?""", (cid,),
        ).fetchall():
            rr = dict(r)
            existing.add(_bid_dedupe_key(rr))
            existing_pairs.add((clean_text(rr.get("project_name")), clean_text(rr.get("date"))))
        ts = now_str()
        for raw in rows:
            try:
                p = _bid_payload(raw)
            except ValueError:
                invalid += 1
                continue
            key = _bid_dedupe_key(p)
            if key in existing:
                skipped += 1
                continue
            # 公告导入的行没有投标/中标信息：同一项目 + 同一开标日期已存在（即使已人工补录投标单位等）也视为重复
            if (not p["bidder_unit"] and not p["winner_unit"] and p["bid_price"] is None
                    and p["date"] and (p["project_name"], p["date"]) in existing_pairs):
                skipped += 1
                continue
            existing.add(key)
            if p["date"]:
                existing_pairs.add((p["project_name"], p["date"]))
            conn.execute(
                """INSERT INTO bids(company_id, date, time, project_name, region, owner_unit, control_price, bid_price,
                   participated, bidder_unit, winner_unit, remark, signup_fee, guarantee_fee, bid_doc_fee, qualification_fee,
                   created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (cid, p["date"], p["time"], p["project_name"], p["region"], p["owner_unit"], p["control_price"],
                 p["bid_price"], p["participated"], p["bidder_unit"], p["winner_unit"], p["remark"], p["signup_fee"],
                 p["guarantee_fee"], p["bid_doc_fee"], p["qualification_fee"], ts, ts),
            )
            inserted += 1
    return jsonify(ok=True, inserted=inserted, skipped=skipped, invalid=invalid)


@bp.get("/api/export/bids")
def api_export_bids():
    cid = query_int("company_id")
    if not cid:
        raise ValueError("缺少公司参数")
    with db_session() as conn:
        get_company_or_404(conn, cid)
        where, params = _bid_where(request.args, cid)
        rows = [dict(r) for r in conn.execute(
            f"SELECT * FROM bids WHERE {where} ORDER BY CASE WHEN date='' THEN 1 ELSE 0 END, date ASC, id ASC",
            params,
        ).fetchall()]
    bio = xls.bidding_workbook(rows)
    return xlsx_response(bio, f"招投标一览表_{datetime.now().strftime('%Y%m%d')}.xlsx")
