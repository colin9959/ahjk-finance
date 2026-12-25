# -*- coding: utf-8 -*-
"""审批模块：财务部-付款申请 / 开票申请 / 保证金申请，工程部-采购申请。

流程：所有人可发起 → 按管理员配置的审批流程逐人审批（同意后流转到下一位，任一不同意整单退回申请人）
     → 最后一位审批人同意后审批结束 → 推送待办（财务部人员办理上传回单/发票；采购申请人办理上传收货单（可选）-填写收货时间-点击确认收货）
     → 办理完成（已完成），支持打印 / 导出 PDF（版式参照《审批格式》模板）与列表 Excel 导出。

附件存放（附件根目录默认 data/附件，Docker 即 /data/附件；v2.1.7 起可用 FINANCE_ATTACH_DIR 指定其他目录）：
  - 付款：申请附件 附件/财务/[项目编码]/付款/        回单 附件/财务/[项目编码]/付款/回单/[当天日期]/
  - 开票：发票     附件/财务/[项目编码]/开票/[当天日期]/
  - 保证金：回单   附件/财务/保证金/[项目名称]/[当天日期]/
  - 采购：申请附件 附件/采购/[项目编码]/[采购内容]/  收货单 附件/采购/[项目编码]/[采购内容]/收货单/[当天日期]/
"""
import io
import json
import mimetypes
import os
import random
import re
import uuid
from datetime import date, datetime
from xml.sax.saxutils import escape as xml_escape

from flask import Blueprint, jsonify, request, send_file

from core import (
    body,
    get_company_or_404,
    xlsx_response,
)
from db import db_session, now_str
from exports import table_workbook
from parsers import clean_text, parse_date, to_float
from routes_attachments import (
    _prune_empty_dirs,
    _safe_orig_name,
    _safe_seg,
    attach_root,
    remove_files,
    send_attachment_response,
    write_attachment_file,
)
from routes_auth import (
    DEPARTMENTS,
    _user_departments,
    current_user_row,
)
import routes_bark as bark

bp = Blueprint("approval", __name__)

# ---------------------------------------------------------------------------
# 类型 / 状态定义
# ---------------------------------------------------------------------------
KINDS = {
    "payment": {
        "label": "付款申请", "dept": "finance", "handle_node": "财务办理并上传回单",
        "handle_stage": "receipt", "handle_done_text": "已办理",
        "todo_text": "该笔付款需办理上传回单", "apply_stage": "apply",
    },
    "invoice": {
        "label": "开票申请", "dept": "finance", "handle_node": "财务确认并办理",
        "handle_stage": "invoice", "handle_done_text": "已同意",
        "todo_text": "该开票申请需办理上传发票", "apply_stage": "",
    },
    "deposit": {
        "label": "保证金申请", "dept": "finance", "handle_node": "财务办理并上传回单",
        "handle_stage": "receipt", "handle_done_text": "已办理",
        "todo_text": "该笔付款需办理上传回单", "apply_stage": "",
    },
    "purchase": {
        "label": "采购申请", "pdf_title": "材料采购", "dept": "purchase", "handle_node": "确认收货",
        "handle_stage": "delivery", "handle_done_text": "已确认收货",
        "todo_text": "该笔采购需办理上传收货单（可选）-填写收货时间-点击确认收货", "apply_stage": "apply",
    },
}
KIND_KEYS = ["payment", "invoice", "deposit", "purchase"]
FINANCE_KINDS = ("payment", "invoice", "deposit")

STATUS_LABEL = {"pending": "审批中", "rejected": "已退回", "processing": "待办理", "done": "已完成"}
STEP_STATUS_LABEL = {"pending": "待审批", "approved": "已同意", "rejected": "已拒绝"}
STAGE_LABEL = {"apply": "申请附件", "receipt": "回单", "invoice": "发票", "delivery": "收货单"}

MAX_FILE_BYTES = 80 * 1024 * 1024
MAX_FILES_PER_STAGE = 40
MAX_STEPS = 10

# 人民币大写
_UPPER_DIGITS = "零壹贰叁肆伍陆柒捌玖"
_UPPER_UNITS = ["", "拾", "佰", "仟"]
_UPPER_BIG = ["", "万", "亿", "万亿"]


def _r2(v) -> float:
    return round(float(v or 0), 2)


def _text(v, n=200) -> str:
    return clean_text(v)[:n]


def _today() -> str:
    return date.today().isoformat()


def _four_upper(seg: int) -> str:
    s = ""
    pos = 0
    while seg > 0:
        d = seg % 10
        if d == 0:
            if s and not s.startswith("零"):
                s = "零" + s
        else:
            s = _UPPER_DIGITS[d] + _UPPER_UNITS[pos] + s
        seg //= 10
        pos += 1
    return s


def rmb_upper(amount) -> str:
    """金额转人民币大写（如 23544 → 贰万叁仟伍佰肆拾肆元整）。"""
    try:
        n = round(float(amount or 0), 2)
    except (TypeError, ValueError):
        return ""
    neg = n < 0
    n = abs(n)
    yuan = int(n + 1e-9)
    cents = int(round((n - yuan) * 100))
    if cents >= 100:
        yuan += 1
        cents -= 100
    jiao, fen = divmod(cents, 10)
    if yuan == 0 and cents == 0:
        return "零元整"
    res = ""
    if yuan > 0:
        segs = []
        y = yuan
        while y > 0:
            segs.append(y % 10000)
            y //= 10000
        out = ""
        need_zero = False
        for i in range(len(segs) - 1, -1, -1):
            seg = segs[i]
            if seg == 0:
                if out:
                    need_zero = True
                continue
            part = _four_upper(seg)
            if out and (need_zero or seg < 1000):
                out += "零"
            out += part + _UPPER_BIG[i]
            need_zero = False
        res = out + "元"
    if cents == 0:
        res += "整"
    else:
        if jiao:
            res += _UPPER_DIGITS[jiao] + "角"
        elif yuan > 0:
            res += "零"
        if fen:
            res += _UPPER_DIGITS[fen] + "分"
        else:
            res += "整"
    return ("负" if neg else "") + res


def _fmt_size(n) -> str:
    n = int(n or 0)
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / 1024 / 1024:.2f} MB"


# ---------------------------------------------------------------------------
# 基础查询 / 权限
# ---------------------------------------------------------------------------

def _current_user(conn):
    row = current_user_row(conn)
    if not row:
        raise ValueError("请先登录后再操作")
    return row


def _is_admin(user) -> bool:
    return bool(user) and user["role"] == "admin"


def _require_admin(user):
    if not _is_admin(user):
        raise ValueError("该操作仅管理员可执行")


def _approval_or_404(conn, aid):
    row = conn.execute("SELECT * FROM approvals WHERE id=?", (aid,)).fetchone()
    if not row:
        raise ValueError("审批申请不存在或已删除")
    return row


def _kind_meta(kind) -> dict:
    m = KINDS[kind]
    return {
        "kind": kind, "label": m["label"], "dept": m["dept"],
        "handle_node": m["handle_node"], "handle_stage": m["handle_stage"],
        "handle_done_text": m["handle_done_text"], "todo_text": m["todo_text"],
        "apply_stage": m["apply_stage"],
    }


def _load_data(row) -> dict:
    try:
        d = json.loads(row["data"] or "{}")
        return d if isinstance(d, dict) else {}
    except (TypeError, ValueError):
        return {}


def _gen_no(conn) -> str:
    base = datetime.now().strftime("%Y%m%d%H%M%S")
    for _ in range(30):
        no = base + "".join(str(random.randint(0, 9)) for _ in range(7))
        if not conn.execute("SELECT 1 FROM approvals WHERE no=?", (no,)).fetchone():
            return no
    raise ValueError("生成审批编号失败，请重试")


def _public_file(row) -> dict:
    orig = row["orig_name"] or row["stored_name"] or ""
    mime = row["mime"] or mimetypes.guess_type(orig)[0] or "application/octet-stream"
    return {
        "id": row["id"],
        "approval_id": row["approval_id"],
        "stage": row["stage"],
        "stage_label": STAGE_LABEL.get(row["stage"], row["stage"]),
        "name": orig,
        "mime": mime,
        "size": int(row["size"] or 0),
        "size_label": _fmt_size(row["size"]),
        "is_image": mime.startswith("image/"),
        "is_pdf": mime == "application/pdf",
        "uploaded_by": row["uploaded_by"] or "",
        "uploaded_at": row["uploaded_at"] or "",
        "view_url": f"/api/approvals/files/{row['id']}/view",
        "download_url": f"/api/approvals/files/{row['id']}/download",
    }


def _files_map(conn, aid) -> dict:
    out = {"apply": [], "receipt": [], "invoice": [], "delivery": []}
    for r in conn.execute("SELECT * FROM approval_files WHERE approval_id=? ORDER BY id", (aid,)).fetchall():
        out.setdefault(r["stage"], []).append(_public_file(r))
    return out


def _steps_rows(conn, aid):
    return conn.execute("SELECT * FROM approval_steps WHERE approval_id=? ORDER BY seq", (aid,)).fetchall()


def _payee_text(d: dict) -> str:
    name = d.get("payee_name") or ""
    parts = [d.get("payee_bank") or "", d.get("payee_account_no") or "",
             d.get("payee_bank_city") or "", d.get("payee_branch") or ""]
    parts = [p for p in parts if p]
    if not name and not parts:
        return ""
    return f"{name}（{' '.join(parts)}）" if parts else name


def _project_title(project_code, project_name) -> str:
    code = (project_code or "").strip()
    name = (project_name or "").strip()
    if code and name and not name.startswith(code):
        return f"{code} {name}"
    return name or code


def _permissions(conn, row, user, steps=None, files=None) -> dict:
    """当前用户对某审批单可执行的操作。"""
    uid = user["id"]
    is_admin = _is_admin(user)
    status = row["status"]
    kind = row["kind"]
    is_applicant = row["applicant_id"] == uid
    can_act = False
    if status == "pending":
        if steps is None:
            steps = _steps_rows(conn, row["id"])
        cur = next((s for s in steps if s["seq"] == row["current_step"]), None)
        if cur and cur["status"] == "pending" and (cur["approver_id"] == uid or is_admin):
            can_act = True
    depts = _user_departments(conn, uid)
    can_handle = False
    if status == "processing":
        if kind in FINANCE_KINDS:
            can_handle = is_admin or ("财务部" in depts)
        else:
            can_handle = is_admin or is_applicant
    return {
        "can_approve": can_act,
        "can_adjust_steps": is_admin and status == "pending",
        "can_handle": can_handle,
        "can_edit": is_applicant and status == "rejected",
        "can_delete": is_admin or (is_applicant and status == "rejected"),
        "can_print": status in ("processing", "done"),
        "is_applicant": is_applicant,
        "can_upload_apply": (not is_admin and is_applicant and status in ("pending", "rejected")
                             and bool(KINDS[kind]["apply_stage"])) or (is_admin and status in ("pending", "rejected")
                                                                       and bool(KINDS[kind]["apply_stage"])),
    }


def _current_approver(conn, row, steps=None) -> str:
    if row["status"] == "pending":
        if steps is None:
            steps = _steps_rows(conn, row["id"])
        cur = next((s for s in steps if s["seq"] == row["current_step"]), None)
        if cur:
            return f"{cur['node_name']} · {cur['approver_name']}"
        return ""
    if row["status"] == "processing":
        return KINDS[row["kind"]]["handle_node"]
    if row["status"] == "done":
        return row["handler_name"] or KINDS[row["kind"]]["handle_node"]
    return ""


def _serialize(conn, row, user, detail=False) -> dict:
    d = dict(row)
    data = _load_data(row)
    kind = row["kind"]
    meta = KINDS[kind]
    steps = _steps_rows(conn, row["id"]) if detail else None
    files = _files_map(conn, row["id"]) if detail else None
    perms = _permissions(conn, row, user, steps=steps, files=files)
    amount = _r2(row["amount"])
    item = {
        "id": row["id"],
        "no": row["no"],
        "company_id": row["company_id"],
        "kind": kind,
        "kind_label": meta["label"],
        "status": row["status"],
        "status_label": STATUS_LABEL.get(row["status"], row["status"]),
        "project_code": row["project_code"] or "",
        "project_name": row["project_name"] or "",
        "title": row["project_name"] or data.get("content") or "",
        "dept": row["dept"] or "",
        "applicant_id": row["applicant_id"],
        "applicant_name": row["applicant_name"] or "",
        "amount": amount,
        "amount_text": f"{amount:,.2f}",
        "amount_upper": rmb_upper(amount) if amount else "",
        "account_id": row["account_id"] or 0,
        "account_label": row["account_label"] or "",
        "payee": {
            "id": row["payee_id"] or 0,
            "name": row["payee_name"] or "",
            "bank": row["payee_bank"] or "",
            "account_no": row["payee_account_no"] or "",
            "bank_city": row["payee_bank_city"] or "",
            "branch": row["payee_branch"] or "",
            "text": _payee_text(d),
        },
        "data": data,
        "summary": _summary(row, data),
        "current_step": row["current_step"] or 1,
        "steps_total": len(steps) if steps is not None else conn.execute(
            "SELECT COUNT(*) FROM approval_steps WHERE approval_id=?", (row["id"],)).fetchone()[0],
        "current_approver": _current_approver(conn, row, steps),
        "handler_name": row["handler_name"] or "",
        "handled_at": row["handled_at"] or "",
        "receipt_date": (row["receipt_date"] if "receipt_date" in row.keys() else "") or "",
        "created_at": row["created_at"] or "",
        "updated_at": row["updated_at"] or "",
        "finished_at": row["finished_at"] or "",
        "permissions": perms,
        "can_approve": perms["can_approve"],
        "can_handle": perms["can_handle"],
        "can_adjust_steps": perms["can_adjust_steps"],
        "can_edit": perms["can_edit"],
        "can_delete": perms["can_delete"],
        "can_print": perms["can_print"],
    }
    if detail:
        item["steps"] = [{
            "seq": s["seq"], "node_name": s["node_name"] or "",
            "approver_id": s["approver_id"], "approver_name": s["approver_name"] or "",
            "status": s["status"], "status_label": STEP_STATUS_LABEL.get(s["status"], s["status"]),
            "comment": s["comment"] or "", "acted_at": s["acted_at"] or "",
            "is_current": row["status"] == "pending" and s["seq"] == row["current_step"],
        } for s in (steps or [])]
        item["files"] = files
        item["flow"] = _flow_lines(row, steps or [], files or {}, include_files=False)
        item["handle"] = _handle_info(row, files or {})
        item["kind_meta"] = _kind_meta(kind)
        # 可上传的办理阶段说明
        item["can_upload_apply_now"] = perms["can_upload_apply"]
    return item


def _summary(row, data) -> str:
    """列表「摘要」列：各类型挑一项最能说明用途的内容。"""
    kind = row["kind"]
    if kind == "payment":
        return data.get("reason") or ""
    if kind == "invoice":
        return data.get("buyer") or ""
    if kind == "deposit":
        return data.get("remark") or "保证金"
    if kind == "purchase":
        return data.get("content") or ""
    return ""


def _handle_info(row, files) -> dict:
    kind = row["kind"]
    meta = KINDS[kind]
    stage = meta["handle_stage"]
    status = row["status"]
    done = status == "done"
    if done:
        status_label = meta["handle_done_text"]
    elif status == "processing":
        status_label = "待确认收货" if kind == "purchase" else "办理中"
    else:
        status_label = "待审批"
    return {
        "node_name": meta["handle_node"],
        "stage": stage,
        "done": done,
        "status": "done" if done else ("processing" if status == "processing" else "pending"),
        "status_label": status_label,
        "handler_name": row["handler_name"] or "",
        "handled_at": row["handled_at"] or "",
        "receipt_date": (row["receipt_date"] if "receipt_date" in row.keys() else "") or "",
        "files": files.get(stage, []),
        "done_text": meta["handle_done_text"],
    }


def _flow_lines(row, steps, files, include_files=True) -> list:
    """审批流程文本行（详情、打印、导出共用）。"""
    kind = row["kind"]
    meta = KINDS[kind]
    status = row["status"]
    lines = []
    for s in steps:
        node = s["node_name"] or "审批"
        name = s["approver_name"] or ""
        st = s["status"]
        if st == "approved":
            line = f"【{node}】 {name} 已同意 {s['acted_at'] or ''}".strip()
            if s["comment"]:
                line += f"（意见：{s['comment']}）"
        elif st == "rejected":
            line = f"【{node}】 {name} 已拒绝 {s['acted_at'] or ''}".strip()
            if s["comment"]:
                line += f"（退回原因：{s['comment']}）"
        else:
            if status == "pending" and s["seq"] == row["current_step"]:
                line = f"【{node}】 {name} 审批中"
            else:
                line = f"【{node}】 {name} 待审批"
        lines.append(line)
    stage = meta["handle_stage"]
    if status in ("processing", "done"):
        hfiles = files.get(stage, []) if include_files else []
        if hfiles:
            lines.append("(" + ";".join(f["name"] for f in hfiles) + ")")
        if status == "done":
            line = f"【{meta['handle_node']}】 {row['handler_name'] or ''} {meta['handle_done_text']} {row['handled_at'] or ''}".strip()
            if kind == "purchase":
                rd = (row["receipt_date"] if "receipt_date" in row.keys() else "") or ""
                if rd:
                    line += f"（收货时间：{rd}）"
            lines.append(line)
        elif kind == "purchase":
            lines.append(f"【{meta['handle_node']}】 待上传收货单（可选）-填写收货时间-点击确认收货")
        else:
            lines.append(f"【{meta['handle_node']}】 办理中")
    return lines


# ---------------------------------------------------------------------------
# 审批流程配置
# ---------------------------------------------------------------------------

def _workflow_steps(conn, kind) -> list:
    """读取某类型默认审批流程；未配置时默认由第一位管理员审批。"""
    row = conn.execute("SELECT steps_json FROM approval_workflows WHERE kind=?", (kind,)).fetchone()
    raw = []
    if row:
        try:
            raw = json.loads(row["steps_json"] or "[]")
        except (TypeError, ValueError):
            raw = []
    steps = []
    if isinstance(raw, list):
        for s in raw:
            if not isinstance(s, dict):
                continue
            try:
                aid = int(s.get("approver_id") or 0)
            except (TypeError, ValueError):
                continue
            u = conn.execute("SELECT id, username FROM users WHERE id=?", (aid,)).fetchone()
            if not u:
                continue
            node = _text(s.get("node_name"), 30) or "审批"
            steps.append({"node_name": node, "approver_id": aid, "approver_name": u["username"]})
    if steps:
        return steps
    admin = conn.execute("SELECT id, username FROM users WHERE role='admin' ORDER BY id LIMIT 1").fetchone()
    if admin:
        return [{"node_name": "审批", "approver_id": admin["id"], "approver_name": admin["username"]}]
    return []


def _normalize_steps(conn, raw, applicant_id=None) -> list:
    if not isinstance(raw, list) or not raw:
        raise ValueError("请至少配置一位审批人")
    if len(raw) > MAX_STEPS:
        raise ValueError(f"审批步骤最多 {MAX_STEPS} 级")
    out = []
    for i, s in enumerate(raw, start=1):
        if not isinstance(s, dict):
            raise ValueError(f"第 {i} 步审批人格式不正确")
        try:
            aid = int(s.get("approver_id") or 0)
        except (TypeError, ValueError):
            raise ValueError(f"第 {i} 步请选择审批人")
        u = conn.execute("SELECT id, username FROM users WHERE id=?", (aid,)).fetchone()
        if not u:
            raise ValueError(f"第 {i} 步审批人不存在或已被删除")
        node = _text(s.get("node_name"), 30) or f"审批{i}"
        out.append({"node_name": node, "approver_id": aid, "approver_name": u["username"]})
    return out


def _insert_steps(conn, aid, steps, start_seq=1):
    seq = start_seq
    for s in steps:
        conn.execute(
            "INSERT INTO approval_steps(approval_id, seq, node_name, approver_id, approver_name, status) VALUES (?,?,?,?,?,'pending')",
            (aid, seq, s["node_name"], s["approver_id"], s["approver_name"]),
        )
        seq += 1


@bp.get("/api/approvals/meta")
def api_approval_meta():
    with db_session() as conn:
        user = _current_user(conn)
        users = [{
            "id": r["id"], "username": r["username"], "role": r["role"],
            "title": r["title"] or "", "departments": _user_departments(conn, r["id"]),
        } for r in conn.execute("SELECT * FROM users ORDER BY CASE WHEN role='admin' THEN 0 ELSE 1 END, id").fetchall()]
        workflows = {k: _workflow_steps(conn, k) for k in KIND_KEYS}
        me = {"id": user["id"], "username": user["username"], "role": user["role"],
              "title": user["title"] or "", "departments": _user_departments(conn, user["id"])}
    return jsonify(
        ok=True,
        kinds=[_kind_meta(k) for k in KIND_KEYS],
        kind_meta={k: _kind_meta(k) for k in KIND_KEYS},
        departments=DEPARTMENTS,
        statuses=[{"key": k, "label": v} for k, v in STATUS_LABEL.items()],
        users=users,
        workflows=workflows,
        is_admin=_is_admin(user),
        current_user=me,
    )


@bp.get("/api/approval-workflows")
def api_workflows_get():
    with db_session() as conn:
        _current_user(conn)
        workflows = {k: _workflow_steps(conn, k) for k in KIND_KEYS}
        users = [{
            "id": r["id"], "username": r["username"], "role": r["role"],
            "title": r["title"] or "", "departments": _user_departments(conn, r["id"]),
        } for r in conn.execute("SELECT * FROM users ORDER BY CASE WHEN role='admin' THEN 0 ELSE 1 END, id").fetchall()]
    return jsonify(ok=True, workflows=workflows, kinds=[_kind_meta(k) for k in KIND_KEYS],
                   departments=DEPARTMENTS, users=users)


@bp.put("/api/approval-workflows/<kind>")
def api_workflows_put(kind):
    if kind not in KINDS:
        raise ValueError("审批类型不正确")
    data = body()
    with db_session() as conn:
        user = _current_user(conn)
        _require_admin(user)
        steps = _normalize_steps(conn, data.get("steps"))
        conn.execute(
            "INSERT INTO approval_workflows(kind, steps_json, updated_at) VALUES (?,?,?) "
            "ON CONFLICT(kind) DO UPDATE SET steps_json=excluded.steps_json, updated_at=excluded.updated_at",
            (kind, json.dumps(steps, ensure_ascii=False), now_str()),
        )
    return jsonify(ok=True, steps=steps)


# ---------------------------------------------------------------------------
# 收款单位 / 收款账户库（模糊匹配）
# ---------------------------------------------------------------------------

@bp.get("/api/payees")
def api_payees():
    q = _text(request.args.get("q"), 60)
    with db_session() as conn:
        _current_user(conn)
        if q:
            like = f"%{q}%"
            rows = conn.execute(
                "SELECT * FROM payees WHERE name LIKE ? OR bank LIKE ? OR account_no LIKE ? OR branch LIKE ? "
                "ORDER BY updated_at DESC, id DESC LIMIT 30",
                (like, like, like, like),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM payees ORDER BY updated_at DESC, id DESC LIMIT 30").fetchall()
    return jsonify(ok=True, payees=[dict(r) for r in rows])


def _upsert_payee(conn, p: dict, username: str):
    name = _text(p.get("name"), 120)
    bank = _text(p.get("bank"), 120)
    acct = _text(p.get("account_no"), 60)
    city = _text(p.get("bank_city"), 60)
    branch = _text(p.get("branch"), 120)
    if not (name or acct):
        return None
    ts = now_str()
    row = conn.execute("SELECT * FROM payees WHERE name=? AND account_no=?", (name, acct)).fetchone()
    if not row and acct:
        row = conn.execute("SELECT * FROM payees WHERE account_no=? AND name=''", (acct,)).fetchone()
    if row:
        conn.execute(
            "UPDATE payees SET bank=CASE WHEN ?<>'' THEN ? ELSE bank END, "
            "bank_city=CASE WHEN ?<>'' THEN ? ELSE bank_city END, "
            "branch=CASE WHEN ?<>'' THEN ? ELSE branch END, updated_at=? WHERE id=?",
            (bank, bank, city, city, branch, branch, ts, row["id"]),
        )
        return row["id"]
    cur = conn.execute(
        "INSERT INTO payees(name, bank, account_no, bank_city, branch, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
        (name, bank, acct, city, branch, username, ts, ts),
    )
    return cur.lastrowid


# ---------------------------------------------------------------------------
# 申请单字段校验
# ---------------------------------------------------------------------------

def _date_field(v, label, required=True) -> str:
    s = _text(v, 30)
    if not s:
        if required:
            raise ValueError(f"请选择{label}")
        return ""
    d = parse_date(s)
    if not d:
        raise ValueError(f"{label}格式无效（应为 YYYY-MM-DD）")
    return d


def _account_row(conn, account_id, company_id):
    try:
        aid = int(account_id or 0)
    except (TypeError, ValueError):
        aid = 0
    if not aid:
        raise ValueError("请选择账户")
    row = conn.execute("SELECT * FROM bank_accounts WHERE id=? AND company_id=?", (aid, company_id)).fetchone()
    if not row:
        raise ValueError("所选账户不存在或不属于当前公司")
    a = dict(row)
    bank = (a.get("bank_name") or "").strip()
    name = (a.get("account_name") or "").strip()
    no = re.sub(r"\D", "", a.get("account_no") or "")
    last4 = no[-4:] if len(no) >= 4 else ""
    base = name or bank or "账户"
    if bank and name and name != bank:
        tail = bank + (f" 尾号{last4}" if last4 else "")
        label = f"{base}（{tail}）"
    else:
        label = base + (f"（尾号{last4}）" if last4 else "")
    return a, label


def _parse_payload(conn, kind, data: dict, company_id: int, user, existing=None):
    """校验并整理申请字段；返回可直接写库的 dict。"""
    if kind not in KINDS:
        raise ValueError("审批类型不正确")
    is_purchase = kind == "purchase"
    dept = _text(data.get("dept"), 20)
    if dept not in DEPARTMENTS:
        raise ValueError(("请选择申请部门" if is_purchase else "请选择所在部门") + f"（{'/'.join(DEPARTMENTS)}）")

    project_code = _text(data.get("project_code"), 60)
    project_name = _text(data.get("project_name"), 200)
    if kind != "deposit":
        if not project_code:
            raise ValueError("请选择项目（项目编码）")
        if not project_name:
            raise ValueError("请填写项目名称")
    else:
        if not project_name:
            raise ValueError("请填写项目名称")
        project_code = ""

    out = {
        "project_code": project_code,
        "project_name": project_name,
        "dept": dept,
        "amount": 0.0,
        "account_id": 0,
        "account_label": "",
        "payee": {"name": "", "bank": "", "account_no": "", "bank_city": "", "branch": ""},
        "data": {},
    }

    if kind in ("payment", "invoice", "deposit"):
        amt = to_float(data.get("amount"))
        if amt is None or amt <= 0:
            raise ValueError("请填写正确的金额（必须大于 0）")
        if amt > 1e12:
            raise ValueError("金额过大，请核对后重新填写")
        out["amount"] = _r2(amt)

    if kind in ("payment", "deposit"):
        acc, label = _account_row(conn, data.get("account_id"), company_id)
        out["account_id"] = acc["id"]
        out["account_label"] = label
        pname = _text(data.get("payee_name"), 120)
        pbank = _text(data.get("payee_bank"), 120)
        pacct = _text(data.get("payee_account_no"), 60)
        pcity = _text(data.get("payee_bank_city"), 60)
        pbranch = _text(data.get("payee_branch"), 120)
        if not pname:
            raise ValueError("请填写收款单位账户名称")
        if not pacct:
            raise ValueError("请填写收款账号")
        if not pbank:
            raise ValueError("请填写收款开户银行")
        out["payee"] = {"name": pname, "bank": pbank, "account_no": pacct, "bank_city": pcity, "branch": pbranch}

    if kind == "payment":
        reason = _text(data.get("reason"), 1000)
        if not reason:
            raise ValueError("请填写付款详细事由")
        pay_date = _date_field(data.get("pay_date"), "付款时间")
        remark = _text(data.get("remark"), 500)
        out["data"] = {"reason": reason, "pay_date": pay_date, "remark": remark}
    elif kind == "invoice":
        inv_type = _text(data.get("invoice_type"), 40)
        tax_rate = _text(data.get("tax_rate"), 20)
        if not inv_type:
            raise ValueError("请选择发票类型")
        if not tax_rate:
            raise ValueError("请选择或填写税率（如 13%、9%、6%、免税）")
        seller = _text(data.get("seller"), 160)
        buyer = _text(data.get("buyer"), 160)
        buyer_tax = _text(data.get("buyer_tax_no"), 40)
        if not seller:
            raise ValueError("请填写销售方抬头名称")
        if not buyer:
            raise ValueError("请填写购方抬头名称")
        if not buyer_tax:
            raise ValueError("请填写购方税号")
        out["data"] = {
            "invoice_type": inv_type, "tax_rate": tax_rate, "seller": seller, "buyer": buyer,
            "buyer_tax_no": buyer_tax,
            "buyer_addr_tel": _text(data.get("buyer_addr_tel"), 200),
            "buyer_bank_acc": _text(data.get("buyer_bank_acc"), 160),
            "invoice_remark": _text(data.get("invoice_remark"), 1000),
        }
    elif kind == "deposit":
        pay_date = _date_field(data.get("pay_date"), "转账日期")
        remark = _text(data.get("remark"), 500)
        out["data"] = {"pay_date": pay_date, "remark": remark}
    elif kind == "purchase":
        content = _text(data.get("content"), 200)
        if not content:
            raise ValueError("请填写采购内容")
        batches = to_float(data.get("batches"))
        if batches is None or batches <= 0:
            raise ValueError("请填写正确的申请采购批数（必须大于 0）")
        if float(batches).is_integer():
            batches = int(batches)
        expect_date = _date_field(data.get("expect_date"), "期望交付日期")
        out["data"] = {"content": content, "batches": batches, "expect_date": expect_date}
    return out


def _save_payee_for(conn, out: dict, user):
    p = out["payee"]
    pid = _upsert_payee(conn, p, user["username"] or "")
    return pid or 0


# ---------------------------------------------------------------------------
# 发起 / 修改 / 删除 / 列表 / 详情
# ---------------------------------------------------------------------------

@bp.get("/api/approvals")
def api_approvals_list():
    cid = int(request.args.get("company_id") or 0)
    kind = (request.args.get("kind") or "").strip()
    scope = (request.args.get("scope") or "all").strip()
    status = (request.args.get("status") or "").strip()
    q = _text(request.args.get("q"), 60).lower()
    with db_session() as conn:
        get_company_or_404(conn, cid)
        user = _current_user(conn)
        sql = "SELECT * FROM approvals WHERE company_id=?"
        params = [cid]
        if kind:
            if kind not in KINDS:
                raise ValueError("审批类型不正确")
            sql += " AND kind=?"
            params.append(kind)
        if status:
            sql += " AND status=?"
            params.append(status)
        rows = conn.execute(sql + " ORDER BY id DESC", params).fetchall()
        uid = user["id"]
        items = []
        for r in rows:
            if scope == "mine" and r["applicant_id"] != uid:
                continue
            if scope == "todo":
                if r["status"] != "pending":
                    continue
                st = conn.execute(
                    "SELECT 1 FROM approval_steps WHERE approval_id=? AND seq=? AND status='pending' AND approver_id=?",
                    (r["id"], r["current_step"], uid),
                ).fetchone()
                if not st:
                    continue
            if scope == "handling":
                perms = _permissions(conn, r, user)
                if not perms["can_handle"]:
                    continue
            it = _serialize(conn, r, user)
            if q:
                hay = " ".join(str(x or "") for x in [
                    it["no"], it["kind_label"], it["project_code"], it["project_name"], it["title"],
                    it["applicant_name"], it["dept"], it["summary"], it["status_label"], it["current_approver"],
                ]).lower()
                if q not in hay:
                    continue
            items.append(it)
    return jsonify(ok=True, items=items, total=len(items))


@bp.post("/api/approvals")
def api_approval_create():
    data = body()
    kind = (data.get("kind") or "").strip()
    if kind not in KINDS:
        raise ValueError("审批类型不正确")
    cid = int(data.get("company_id") or 0)
    with db_session() as conn:
        get_company_or_404(conn, cid)
        user = _current_user(conn)
        out = _parse_payload(conn, kind, data, cid, user)
        steps = _workflow_steps(conn, kind)
        if not steps:
            raise ValueError("尚未配置审批流程，请管理员在「审批流程设置」中设置审批人")
        # 管理员发起时可自定义本次审批流程
        if _is_admin(user) and isinstance(data.get("steps"), list) and data.get("steps"):
            steps = _normalize_steps(conn, data.get("steps"))
        ts = now_str()
        no = _gen_no(conn)
        payee_id = _save_payee_for(conn, out, user) if kind in ("payment", "deposit") else 0
        p = out["payee"]
        cur = conn.execute(
            """INSERT INTO approvals(no, company_id, kind, project_code, project_name, dept, applicant_id, applicant_name,
                   status, current_step, amount, account_id, account_label, payee_id, payee_name, payee_bank,
                   payee_account_no, payee_bank_city, payee_branch, data, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (no, cid, kind, out["project_code"], out["project_name"], out["dept"], user["id"], user["username"],
             "pending", 1, out["amount"], out["account_id"], out["account_label"], payee_id,
             p["name"], p["bank"], p["account_no"], p["bank_city"], p["branch"],
             json.dumps(out["data"], ensure_ascii=False), ts, ts),
        )
        aid = cur.lastrowid
        _insert_steps(conn, aid, steps, 1)
        row = conn.execute("SELECT * FROM approvals WHERE id=?", (aid,)).fetchone()
        item = _serialize(conn, row, user, detail=True)
    if steps and steps[0]["approver_id"] != user["id"]:
        bark.notify_approval(steps[0]["approver_id"], "approve", KINDS[kind]["label"], no,
                             applicant=user["username"], project=out["project_name"], amount=out["amount"])
    return jsonify(ok=True, id=aid, approval=item)


@bp.get("/api/approvals/<int:aid>")
def api_approval_detail(aid):
    with db_session() as conn:
        row = _approval_or_404(conn, aid)
        user = _current_user(conn)
        item = _serialize(conn, row, user, detail=True)
    return jsonify(ok=True, approval=item)


@bp.put("/api/approvals/<int:aid>")
def api_approval_update(aid):
    """申请人修改被退回的申请并重新提交审批（审批流程重新从第一位审批人开始）。"""
    data = body()
    with db_session() as conn:
        row = _approval_or_404(conn, aid)
        user = _current_user(conn)
        if row["applicant_id"] != user["id"] and not _is_admin(user):
            raise ValueError("只有申请人可以修改申请")
        if row["status"] != "rejected":
            raise ValueError("只有已退回的申请可以修改并重新提交")
        kind = row["kind"]
        out = _parse_payload(conn, kind, data, row["company_id"], user)
        ts = now_str()
        payee_id = _save_payee_for(conn, out, user) if kind in ("payment", "deposit") else 0
        p = out["payee"]
        conn.execute(
            """UPDATE approvals SET project_code=?, project_name=?, dept=?, amount=?, account_id=?, account_label=?,
                   payee_id=?, payee_name=?, payee_bank=?, payee_account_no=?, payee_bank_city=?, payee_branch=?,
                   data=?, status='pending', current_step=1, handler_id=0, handler_name='', handled_at='',
                   finished_at='', updated_at=? WHERE id=?""",
            (out["project_code"], out["project_name"], out["dept"], out["amount"], out["account_id"],
             out["account_label"], payee_id, p["name"], p["bank"], p["account_no"], p["bank_city"], p["branch"],
             json.dumps(out["data"], ensure_ascii=False), ts, aid),
        )
        conn.execute("UPDATE approval_steps SET status='pending', comment='', acted_at='' WHERE approval_id=?", (aid,))
        first = conn.execute("SELECT * FROM approval_steps WHERE approval_id=? AND seq=1", (aid,)).fetchone()
        row = conn.execute("SELECT * FROM approvals WHERE id=?", (aid,)).fetchone()
        item = _serialize(conn, row, user, detail=True)
    if first and first["approver_id"] != user["id"]:
        bark.notify_approval(first["approver_id"], "resubmit", KINDS[row["kind"]]["label"], row["no"],
                             applicant=user["username"], project=row["project_name"])
    return jsonify(ok=True, approval=item)


@bp.delete("/api/approvals/<int:aid>")
def api_approval_delete(aid):
    paths = []
    with db_session() as conn:
        row = _approval_or_404(conn, aid)
        user = _current_user(conn)
        is_applicant = row["applicant_id"] == user["id"]
        if not _is_admin(user) and not (is_applicant and row["status"] == "rejected"):
            raise ValueError("只有申请人可以删除已退回的申请（或由管理员删除）")
        root = attach_root().resolve()
        for f in conn.execute("SELECT rel_path FROM approval_files WHERE approval_id=?", (aid,)).fetchall():
            p = (attach_root() / (f["rel_path"] or "")).resolve()
            try:
                p.relative_to(root)
                paths.append(p)
            except ValueError:
                pass
        conn.execute("DELETE FROM approval_files WHERE approval_id=?", (aid,))
        conn.execute("DELETE FROM approval_steps WHERE approval_id=?", (aid,))
        conn.execute("DELETE FROM approvals WHERE id=?", (aid,))
    remove_files(paths)
    return jsonify(ok=True)


# ---------------------------------------------------------------------------
# 审批操作：同意 / 退回 / 调整后续审批人
# ---------------------------------------------------------------------------

def _pending_cur_step(conn, row):
    step = conn.execute(
        "SELECT * FROM approval_steps WHERE approval_id=? AND seq=?",
        (row["id"], row["current_step"]),
    ).fetchone()
    if not step or step["status"] != "pending":
        raise ValueError("当前没有待审批的节点")
    return step


@bp.post("/api/approvals/<int:aid>/approve")
def api_approval_approve(aid):
    data = body()
    comment = _text(data.get("comment"), 300)
    with db_session() as conn:
        row = _approval_or_404(conn, aid)
        user = _current_user(conn)
        if row["status"] != "pending":
            raise ValueError("该申请当前状态不可审批")
        step = _pending_cur_step(conn, row)
        if step["approver_id"] != user["id"] and not _is_admin(user):
            raise ValueError("当前节点不是由您审批")
        ts = now_str()
        conn.execute(
            "UPDATE approval_steps SET status='approved', comment=?, acted_at=?, approver_name=? WHERE id=?",
            (comment, ts, user["username"], step["id"]),
        )
        nxt = conn.execute(
            "SELECT * FROM approval_steps WHERE approval_id=? AND seq=?",
            (aid, row["current_step"] + 1),
        ).fetchone()
        if nxt:
            conn.execute("UPDATE approvals SET current_step=?, updated_at=? WHERE id=?",
                         (nxt["seq"], ts, aid))
        else:
            # 最后一位审批人同意 → 审批结束，进入待办理，推送待办
            conn.execute(
                "UPDATE approvals SET status='processing', finished_at=?, updated_at=? WHERE id=?",
                (ts, ts, aid),
            )
        row = conn.execute("SELECT * FROM approvals WHERE id=?", (aid,)).fetchone()
        item = _serialize(conn, row, user, detail=True)
        status = row["status"]
    label = KINDS[row["kind"]]["label"]
    if nxt:
        if nxt["approver_id"] != user["id"]:
            bark.notify_approval(nxt["approver_id"], "next", label, row["no"],
                                 applicant=row["applicant_name"], project=row["project_name"], amount=row["amount"])
    else:
        if row["applicant_id"] != user["id"]:
            hint = "，请确认收货。" if row["kind"] == "purchase" else "，请等待财务办理。"
            bark.notify_approval(row["applicant_id"], "approved", label, row["no"],
                                 project=row["project_name"], amount=row["amount"], hint=hint)
        if row["kind"] in FINANCE_KINDS:
            bark.notify_finance_handlers(user["id"], label, row["no"], applicant=row["applicant_name"],
                                         project=row["project_name"], amount=row["amount"])
    return jsonify(ok=True, status=status, approval=item)


@bp.post("/api/approvals/<int:aid>/reject")
def api_approval_reject(aid):
    data = body()
    comment = _text(data.get("comment"), 300)
    if not comment:
        raise ValueError("请填写退回原因")
    with db_session() as conn:
        row = _approval_or_404(conn, aid)
        user = _current_user(conn)
        if row["status"] != "pending":
            raise ValueError("该申请当前状态不可审批")
        step = _pending_cur_step(conn, row)
        if step["approver_id"] != user["id"] and not _is_admin(user):
            raise ValueError("当前节点不是由您审批")
        ts = now_str()
        conn.execute(
            "UPDATE approval_steps SET status='rejected', comment=?, acted_at=?, approver_name=? WHERE id=?",
            (comment, ts, user["username"], step["id"]),
        )
        conn.execute("UPDATE approvals SET status='rejected', updated_at=? WHERE id=?", (ts, aid))
        row = conn.execute("SELECT * FROM approvals WHERE id=?", (aid,)).fetchone()
        item = _serialize(conn, row, user, detail=True)
    if row["applicant_id"] != user["id"]:
        bark.notify_approval(row["applicant_id"], "rejected", KINDS[row["kind"]]["label"], row["no"],
                             project=row["project_name"], comment=comment, actor=user["username"])
    return jsonify(ok=True, status="rejected", approval=item)


@bp.put("/api/approvals/<int:aid>/steps")
def api_approval_steps_update(aid):
    """管理员调整审批中申请的后续审批人（从当前节点起替换，已完成的节点保留）。"""
    data = body()
    with db_session() as conn:
        row = _approval_or_404(conn, aid)
        user = _current_user(conn)
        _require_admin(user)
        if row["status"] != "pending":
            raise ValueError("只有审批中的申请可以调整后续审批人")
        steps = _normalize_steps(conn, data.get("steps"))
        start = int(row["current_step"] or 1)
        conn.execute("DELETE FROM approval_steps WHERE approval_id=? AND seq>=?", (aid, start))
        _insert_steps(conn, aid, steps, start)
        conn.execute("UPDATE approvals SET current_step=?, updated_at=? WHERE id=?", (start, now_str(), aid))
        cur_step = conn.execute(
            "SELECT * FROM approval_steps WHERE approval_id=? AND seq=?", (aid, start)
        ).fetchone()
        row = conn.execute("SELECT * FROM approvals WHERE id=?", (aid,)).fetchone()
        item = _serialize(conn, row, user, detail=True)
    if cur_step and cur_step["approver_id"] != user["id"]:
        bark.notify_approval(cur_step["approver_id"], "adjust", KINDS[row["kind"]]["label"], row["no"],
                             applicant=row["applicant_name"], project=row["project_name"], amount=row["amount"])
    return jsonify(ok=True, approval=item)


# ---------------------------------------------------------------------------
# 审批附件
# ---------------------------------------------------------------------------

def _rel_dir_for(row, stage, today=None) -> str:
    kind = row["kind"]
    meta = KINDS[kind]
    data = _load_data(row)
    today = today or _today()
    if kind == "payment":
        code = _safe_seg(row["project_code"] or row["project_name"], "未指定项目", 60)
        if stage == "apply":
            return f"财务/{code}/付款"
        if stage == "receipt":
            return f"财务/{code}/付款/回单/{today}"
    elif kind == "invoice":
        code = _safe_seg(row["project_code"] or row["project_name"], "未指定项目", 60)
        if stage == "invoice":
            return f"财务/{code}/开票/{today}"
    elif kind == "deposit":
        nm = _safe_seg(row["project_name"], "未命名项目", 80)
        if stage == "receipt":
            return f"财务/保证金/{nm}/{today}"
    elif kind == "purchase":
        code = _safe_seg(row["project_code"] or row["project_name"], "未指定项目", 60)
        content = _safe_seg(data.get("content") or "", "未填写采购内容", 80)
        base = f"采购/{code}/{content}"
        if stage == "apply":
            return base
        if stage == "delivery":
            return f"{base}/收货单/{today}"
    raise ValueError("附件类型与申请类型不匹配")


def _check_stage_permission(conn, row, stage, user):
    kind = row["kind"]
    meta = KINDS[kind]
    is_admin = _is_admin(user)
    uid = user["id"]
    if stage == "apply":
        if not meta["apply_stage"] or kind not in ("payment", "purchase"):
            raise ValueError("该申请类型无需上传申请附件")
        if not (is_admin or row["applicant_id"] == uid):
            raise ValueError("只有申请人可以上传申请附件")
        if row["status"] not in ("pending", "rejected"):
            raise ValueError("当前状态不允许修改申请附件")
        return
    if stage != meta["handle_stage"]:
        raise ValueError("附件类型与申请类型不匹配")
    if row["status"] == "done":
        raise ValueError("该申请已办理完成，无需重复上传")
    if row["status"] != "processing":
        raise ValueError("审批全部通过后才可上传办理附件")
    if kind in FINANCE_KINDS:
        if not (is_admin or "财务部" in _user_departments(conn, uid)):
            raise ValueError("仅财务部人员可以办理并上传附件")
    else:
        if not (is_admin or row["applicant_id"] == uid):
            raise ValueError("仅该采购申请的申请人可以上传收货单")


def _dir_path(rel_dir: str):
    return attach_root().joinpath(*[seg for seg in rel_dir.split("/") if seg])


@bp.post("/api/approvals/<int:aid>/files")
def api_approval_upload(aid):
    stage = (request.form.get("stage") or "apply").strip()
    files = [f for f in request.files.getlist("files") if f and f.filename]
    if not files:
        raise ValueError("请选择要上传的文件")
    staged = []
    for f in files:
        orig = _safe_orig_name(f.filename)
        data = f.read(MAX_FILE_BYTES + 1)
        if not data:
            raise ValueError(f"文件「{orig}」内容为空（0 字节），请确认文件完整后重新选择")
        if len(data) > MAX_FILE_BYTES:
            raise ValueError(f"文件「{orig}」超过 {MAX_FILE_BYTES // (1024 * 1024)}MB，请压缩后再上传")
        staged.append((orig, data))
    written = []
    rel_dir = ""
    try:
        with db_session() as conn:
            row = _approval_or_404(conn, aid)
            user = _current_user(conn)
            _check_stage_permission(conn, row, stage, user)
            existing = conn.execute(
                "SELECT COUNT(*) FROM approval_files WHERE approval_id=? AND stage=?", (aid, stage)
            ).fetchone()[0]
            if existing + len(staged) > MAX_FILES_PER_STAGE:
                raise ValueError(f"每类附件最多保存 {MAX_FILES_PER_STAGE} 个（当前已有 {existing} 个）")
            rel_dir = _rel_dir_for(row, stage)
            folder = _dir_path(rel_dir)
            folder.mkdir(parents=True, exist_ok=True)
            ts = now_str()
            ids = []
            for orig, data in staged:
                ext = os.path.splitext(orig)[1].lower()[:12]
                stored = uuid.uuid4().hex + ext
                target = folder / stored
                write_attachment_file(target, data)
                written.append(target)
                mime = mimetypes.guess_type(orig)[0] or "application/octet-stream"
                cur = conn.execute(
                    """INSERT INTO approval_files(approval_id, stage, orig_name, stored_name, rel_path, mime, size,
                           uploaded_by, uploaded_at) VALUES (?,?,?,?,?,?,?,?,?)""",
                    (aid, stage, orig, stored, f"{rel_dir}/{stored}", mime, len(data),
                     user["username"] or "", ts),
                )
                ids.append(cur.lastrowid)
            purchase_delivery = (row["kind"] == "purchase" and stage == "delivery")
            if stage == "apply" or purchase_delivery:
                # 申请附件、采购收货单（可选）上传后不自动完成：采购需填写收货时间并点击「确认收货」
                conn.execute("UPDATE approvals SET updated_at=? WHERE id=?", (ts, aid))
            else:
                # 财务办理阶段上传完成 → 已完成
                conn.execute(
                    "UPDATE approvals SET status='done', handler_id=?, handler_name=?, handled_at=?, updated_at=? WHERE id=?",
                    (user["id"], user["username"] or "", ts, ts, aid),
                )
            ph = ",".join("?" for _ in ids)
            rows = conn.execute(f"SELECT * FROM approval_files WHERE id IN ({ph}) ORDER BY id", ids).fetchall()
            items = [_public_file(r) for r in rows]
            new_status = conn.execute("SELECT status FROM approvals WHERE id=?", (aid,)).fetchone()["status"]
    except Exception:
        if written:
            remove_files(written)
        if rel_dir:
            _prune_empty_dirs(_dir_path(rel_dir), attach_root())
        raise
    if new_status == "done" and row["applicant_id"] != user["id"]:
        bark.notify_approval(row["applicant_id"], "done", KINDS[row["kind"]]["label"], row["no"],
                             project=row["project_name"])
    return jsonify(ok=True, files=items, count=len(items), folder="附件/" + rel_dir, status=new_status,
                   need_confirm=bool(purchase_delivery))


@bp.post("/api/approvals/<int:aid>/confirm-receipt")
def api_approval_confirm_receipt(aid):
    """采购申请确认收货：填写收货时间并点击确认收货 → 办理完成（已完成）。收货单附件为选填。"""
    data = body()
    receipt_date = _date_field(data.get("receipt_date"), "收货时间", required=True)
    with db_session() as conn:
        row = _approval_or_404(conn, aid)
        user = _current_user(conn)
        if row["kind"] != "purchase":
            raise ValueError("仅采购申请需要确认收货")
        if row["status"] == "done":
            raise ValueError("该采购申请已确认收货，无需重复操作")
        if row["status"] != "processing":
            raise ValueError("审批全部通过后才可确认收货")
        if not (_is_admin(user) or row["applicant_id"] == user["id"]):
            raise ValueError("仅该采购申请的申请人可以确认收货")
        ts = now_str()
        conn.execute(
            "UPDATE approvals SET status='done', handler_id=?, handler_name=?, handled_at=?, receipt_date=?, updated_at=? WHERE id=?",
            (user["id"], user["username"] or "", ts, receipt_date, ts, aid),
        )
        row = conn.execute("SELECT * FROM approvals WHERE id=?", (aid,)).fetchone()
        item = _serialize(conn, row, user, detail=True)
    if row["applicant_id"] != user["id"]:
        bark.notify_approval(row["applicant_id"], "done", KINDS[row["kind"]]["label"], row["no"],
                             project=row["project_name"])
    return jsonify(ok=True, status="done", approval=item)


def _file_or_404(conn, fid):
    row = conn.execute("SELECT * FROM approval_files WHERE id=?", (fid,)).fetchone()
    if not row:
        raise ValueError("附件不存在或已删除")
    return row


def _resolve_file_path(frow):
    root = attach_root().resolve()
    p = (attach_root() / (frow["rel_path"] or "")).resolve()
    try:
        p.relative_to(root)
    except ValueError:
        raise ValueError("附件路径异常")
    if not p.is_file():
        raise ValueError(f"附件文件已丢失（当前附件目录：{root}；请确认该目录已随数据一起迁移）")
    return p


@bp.get("/api/approvals/files/<int:fid>/view")
def api_approval_file_view(fid):
    with db_session() as conn:
        _current_user(conn)
        frow = _file_or_404(conn, fid)
        d = dict(frow)
        path = _resolve_file_path(frow)
    mime = d["mime"] or mimetypes.guess_type(d["orig_name"] or "")[0] or "application/octet-stream"
    return send_attachment_response(path, d["orig_name"] or path.name, mime, as_attachment=False)


@bp.get("/api/approvals/files/<int:fid>/download")
def api_approval_file_download(fid):
    with db_session() as conn:
        _current_user(conn)
        frow = _file_or_404(conn, fid)
        d = dict(frow)
        path = _resolve_file_path(frow)
    mime = d["mime"] or mimetypes.guess_type(d["orig_name"] or "")[0] or "application/octet-stream"
    return send_attachment_response(path, d["orig_name"] or path.name, mime, as_attachment=True)


@bp.delete("/api/approvals/files/<int:fid>")
def api_approval_file_delete(fid):
    paths = []
    with db_session() as conn:
        frow = _file_or_404(conn, fid)
        row = _approval_or_404(conn, frow["approval_id"])
        user = _current_user(conn)
        allowed = _is_admin(user)
        if not allowed and frow["stage"] == "apply" and row["applicant_id"] == user["id"] \
                and row["status"] in ("pending", "rejected"):
            allowed = True
        if not allowed and frow["stage"] == "delivery" and row["kind"] == "purchase" \
                and row["applicant_id"] == user["id"] and row["status"] == "processing":
            # 采购申请人在确认收货前可删除自己上传的收货单（收货单为选填附件）
            allowed = True
        if not allowed:
            raise ValueError("无权删除该附件（仅管理员可删除；申请人可在待审批/已退回时删除申请附件，采购申请人可在确认收货前删除收货单）")
        root = attach_root().resolve()
        p = (attach_root() / (frow["rel_path"] or "")).resolve()
        try:
            p.relative_to(root)
            paths.append(p)
        except ValueError:
            pass
        conn.execute("DELETE FROM approval_files WHERE id=?", (fid,))
        conn.execute("UPDATE approvals SET updated_at=? WHERE id=?", (now_str(), row["id"]))
    remove_files(paths)
    return jsonify(ok=True)


# ---------------------------------------------------------------------------
# 打印 / 导出 PDF 与 Excel
# ---------------------------------------------------------------------------

def _pdf_rows(item: dict) -> list:
    """构造审批单 PDF 的表格行：[(label, value_text), ...]。"""
    kind = item["kind"]
    d = item["data"] or {}
    files = item["files"] or {}
    rows = [
        ("审批编号", item["no"]),
        ("创建人", item["applicant_name"]),
        ("创建人部门", item["dept"]),
    ]
    if kind == "payment":
        rows += [
            ("项目名称", _project_title(item["project_code"], item["project_name"])),
            ("付款事由", d.get("reason") or ""),
            ("付款金额（元）", f"{item['amount']:,.2f} ({item['amount_upper']})"),
            ("付款账户", item["account_label"]),
            ("付款时间", d.get("pay_date") or ""),
            ("收款账户", item["payee"]["text"]),
            ("备注", d.get("remark") or ""),
            ("附件-合同等资料", "; ".join(f["name"] for f in files.get("apply", []))),
        ]
    elif kind == "invoice":
        inv_type = d.get("invoice_type") or ""
        rate = d.get("tax_rate") or ""
        type_text = f"{rate}{inv_type}" if (rate and inv_type) else (inv_type or rate)
        rows += [
            ("项目名称", _project_title(item["project_code"], item["project_name"])),
            ("开票金额（元）", f"{item['amount']:,.2f} ({item['amount_upper']})"),
            ("发票类型", type_text),
            ("销售方抬头名称", d.get("seller") or ""),
            ("购方抬头名称", d.get("buyer") or ""),
            ("购方税号", d.get("buyer_tax_no") or ""),
            ("购方地址电话", d.get("buyer_addr_tel") or ""),
            ("购方开户行及账号", d.get("buyer_bank_acc") or ""),
            ("发票备注内容", d.get("invoice_remark") or ""),
        ]
    elif kind == "deposit":
        rows += [
            ("项目名称", item["project_name"]),
            ("转账日期", d.get("pay_date") or ""),
            ("保证金金额（元）", f"{item['amount']:,.2f} ({item['amount_upper']})"),
            ("转出账户", item["account_label"]),
            ("收款账户", item["payee"]["text"]),
            ("备注", d.get("remark") or ""),
        ]
    elif kind == "purchase":
        rows += [
            ("项目名称", _project_title(item["project_code"], item["project_name"])),
            ("项目编码", item["project_code"]),
            ("采购内容", d.get("content") or ""),
            ("申请部门", item["dept"]),
            ("申请采购批数", str(d.get("batches") if d.get("batches") is not None else "")),
            ("期望交付日期", d.get("expect_date") or ""),
            ("附件（材料采购单）", "; ".join(f["name"] for f in files.get("apply", []))),
        ]
        if item.get("receipt_date"):
            rows.append(("收货时间", item["receipt_date"]))
    flow_lines = item["flow"]
    rows.append(("审批流程", "\n".join(flow_lines)))
    return rows


def _pdf_paragraph(text, style):
    from reportlab.platypus import Paragraph
    s = xml_escape(str(text or "")).replace("\n", "<br/>")
    return Paragraph(s, style)


def build_approval_pdf(item: dict, printed_by: str) -> io.BytesIO:
    """生成审批单 PDF（A4 单页或自动分页，版式参照《审批格式》模板）。"""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    font_name = "STSong-Light"
    try:
        pdfmetrics.getFont(font_name)
    except Exception:
        pdfmetrics.registerFont(UnicodeCIDFont(font_name))

    buf = io.BytesIO()
    title = KINDS[item["kind"]].get("pdf_title") or KINDS[item["kind"]]["label"]
    now = datetime.now()
    created = (item.get("created_at") or "")[:10]
    printed_at = now.strftime("%Y-%m-%d %H:%M")

    st_title = ParagraphStyle("t", fontName=font_name, fontSize=17, leading=24, alignment=TA_CENTER, spaceAfter=4)
    st_sub = ParagraphStyle("s", fontName=font_name, fontSize=9.5, leading=14, alignment=0)
    st_label = ParagraphStyle("l", fontName=font_name, fontSize=10, leading=14)
    st_val = ParagraphStyle("v", fontName=font_name, fontSize=10, leading=14.5)
    st_foot = ParagraphStyle("f", fontName=font_name, fontSize=9.5, leading=14)

    def _footer(canvas, doc):
        canvas.saveState()
        canvas.setFont(font_name, 9)
        w, _h = A4
        canvas.drawCentredString(w / 2.0, 26, f"第 {doc.page} 页")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=18 * mm,
        title=f"{title}_{item.get('no', '')}", author="安徽交科",
    )
    story = [
        Paragraph(xml_escape(title), st_title),
        Spacer(1, 4),
        Paragraph(f"安徽交科　创建时间：{xml_escape(created)}", st_sub),
        Spacer(1, 8),
    ]
    data = []
    for label, value in _pdf_rows(item):
        data.append([_pdf_paragraph(label, st_label), _pdf_paragraph(value, st_val)])
    col_w = doc.width
    tbl = Table(data, colWidths=[col_w * 0.24, col_w * 0.76], repeatRows=0)
    tbl.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.7, colors.HexColor("#1a1a1a")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("BACKGROUND", (0, 0), (0, -1), colors.white),
    ]))
    story.append(tbl)
    story.append(Spacer(1, 16))
    story.append(Paragraph(
        f"打印时间：{xml_escape(printed_at)}　　　　打印人：{xml_escape(printed_by or '')}", st_foot))
    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    buf.seek(0)
    return buf


@bp.get("/api/approvals/<int:aid>/pdf")
def api_approval_pdf(aid):
    with db_session() as conn:
        row = _approval_or_404(conn, aid)
        user = _current_user(conn)
        if row["status"] not in ("processing", "done"):
            raise ValueError("审批全部通过后才支持打印和导出")
        item = _serialize(conn, row, user, detail=True)
        # PDF 审批流程中显示办理阶段附件文件名（如发票文件）
        item["flow"] = _flow_lines(row, _steps_rows(conn, aid), _files_map(conn, aid), include_files=True)
        printed_by = user["username"] or ""
    buf = build_approval_pdf(item, printed_by)
    download = request.args.get("download") == "1"
    fname = f"{KINDS[row['kind']].get('pdf_title') or KINDS[row['kind']]['label']}_{row['no']}.pdf"
    return send_file(
        buf, mimetype="application/pdf", as_attachment=download, download_name=fname,
        max_age=0,
    )


@bp.get("/api/export/approvals")
def api_export_approvals():
    cid = int(request.args.get("company_id") or 0)
    kind = (request.args.get("kind") or "").strip()
    status = (request.args.get("status") or "").strip()
    scope = (request.args.get("scope") or "all").strip()
    q = _text(request.args.get("q"), 60).lower()
    with db_session() as conn:
        get_company_or_404(conn, cid)
        user = _current_user(conn)
        sql = "SELECT * FROM approvals WHERE company_id=?"
        params = [cid]
        if kind:
            if kind not in KINDS:
                raise ValueError("审批类型不正确")
            sql += " AND kind=?"
            params.append(kind)
        if status:
            sql += " AND status=?"
            params.append(status)
        rows = conn.execute(sql + " ORDER BY id DESC", params).fetchall()
        uid = user["id"]
        data_rows = []
        for r in rows:
            if scope == "mine" and r["applicant_id"] != uid:
                continue
            if scope == "todo":
                ok = r["status"] == "pending" and conn.execute(
                    "SELECT 1 FROM approval_steps WHERE approval_id=? AND seq=? AND status='pending' AND approver_id=?",
                    (r["id"], r["current_step"], uid)).fetchone()
                if not ok:
                    continue
            it = _serialize(conn, r, user)
            if q:
                hay = " ".join(str(x or "") for x in [
                    it["no"], it["kind_label"], it["project_code"], it["project_name"], it["title"],
                    it["applicant_name"], it["dept"], it["summary"], it["status_label"], it["current_approver"],
                ]).lower()
                if q not in hay:
                    continue
            data_rows.append([
                it["no"], it["kind_label"], it["project_name"], it["summary"],
                it["amount"], it["applicant_name"], it["dept"], it["status_label"],
                it["current_approver"], it["created_at"], it["handled_at"] or it["finished_at"] or "",
            ])
    title = f"{KINDS[kind]['label']}记录" if kind else "审批记录汇总"
    bio = table_workbook(
        title,
        ["审批编号", "申请类型", "项目名称", "摘要", "金额（元）", "申请人", "部门", "状态", "当前节点 / 办理人", "申请时间", "完成时间"],
        data_rows,
        widths=[24, 12, 34, 36, 15, 12, 10, 10, 30, 19, 19],
        money_cols=(4,), center_cols=(1, 5, 6, 7),
        sheet_name="审批记录",
        subtitle=f"共 {len(data_rows)} 条",
    )
    fname = f"{title}.xlsx"
    return xlsx_response(bio, fname)


# ---------------------------------------------------------------------------
# 首页待办（供 /api/home/overview 调用）
# ---------------------------------------------------------------------------

def _todo_item(row) -> dict:
    kind = row["kind"]
    meta = KINDS[kind]
    d = _load_data(row)
    return {
        "id": row["id"],
        "no": row["no"],
        "kind": kind,
        "kind_label": meta["label"],
        "status": row["status"],
        "project_name": row["project_name"] or "",
        "project_code": row["project_code"] or "",
        "applicant_id": row["applicant_id"],
        "applicant_name": row["applicant_name"] or "",
        "amount": _r2(row["amount"]),
        "amount_text": f"{_r2(row['amount']):,.2f}",
        "summary": _summary(row, d),
        "todo_text": meta["todo_text"],
        "handle_node": meta["handle_node"],
        "receipt_date": (row["receipt_date"] if "receipt_date" in row.keys() else "") or "",
        "created_at": row["created_at"] or "",
        "finished_at": row["finished_at"] or "",
    }


def todos_for_home(conn, company_id: int, user) -> dict:
    """首页待办：财务部待办（财务办理上传回单/发票）、工程部待办（采购申请人上传收货单）、待我审批。"""
    uid = user["id"]
    is_admin = _is_admin(user)
    depts = _user_departments(conn, uid)
    out = {"finance": [], "purchase": [], "approval": []}
    try:
        if is_admin or "财务部" in depts:
            rows = conn.execute(
                "SELECT * FROM approvals WHERE company_id=? AND status='processing' AND kind IN ('payment','invoice','deposit') "
                "ORDER BY finished_at DESC, id DESC", (company_id,)).fetchall()
            out["finance"] = [_todo_item(r) for r in rows]
        rows = conn.execute(
            "SELECT * FROM approvals WHERE company_id=? AND status='processing' AND kind='purchase' "
            "AND (applicant_id=? OR ?=1) ORDER BY finished_at DESC, id DESC",
            (company_id, uid, 1 if is_admin else 0)).fetchall()
        out["purchase"] = [_todo_item(r) for r in rows]
        rows = conn.execute(
            """SELECT a.* FROM approvals a JOIN approval_steps s ON s.approval_id = a.id
               WHERE a.company_id=? AND a.status='pending' AND s.status='pending' AND s.seq=a.current_step
                 AND s.approver_id=? ORDER BY a.id DESC""", (company_id, uid)).fetchall()
        out["approval"] = [_todo_item(r) for r in rows]
    except Exception:
        pass
    return out
