# -*- coding: utf-8 -*-
"""SQLCipher 加密数据库访问与建库逻辑（v2.0.0 起全库加密）。"""
import os
import sys
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

# v2.0.0：使用 SQLCipher 驱动（DB-API 2.0 兼容 sqlite3），表结构/SQL/事务写法不变
from sqlcipher3 import dbapi2 as sqlite3

import crypto_store


def app_base_dir() -> Path:
    """可写数据目录：打包后为 exe 所在目录，源码运行为项目目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def resource_dir() -> Path:
    """静态资源目录：打包冻结运行时为解包临时目录 _MEIPASS，否则为项目目录。"""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


DB_PATH = Path(os.environ.get("FINANCE_DB", str(app_base_dir() / "data" / "finance.db")))

# 大类定义（顺序即汇总展示顺序）
EXPENSE_CATEGORIES = ["公司管理费", "项目费用", "车辆费用", "其它费用"]
INCOME_CATEGORY = "收入"
NEUTRAL_CATEGORY = "资金往来"

DEFAULT_TYPES = [
    # (名称, 大类, 方向)
    ("办公用费", "公司管理费", "expense"),
    ("资质办理费", "公司管理费", "expense"),
    ("标书费", "公司管理费", "expense"),
    ("办公差旅费", "公司管理费", "expense"),
    ("公司业务费", "公司管理费", "expense"),
    ("员工福利费", "公司管理费", "expense"),
    ("工资", "公司管理费", "expense"),
    ("社保", "公司管理费", "expense"),
    ("税款缴纳", "公司管理费", "expense"),
    ("材料费", "项目费用", "expense"),
    ("劳务费", "项目费用", "expense"),
    ("招标费", "项目费用", "expense"),
    ("项目管理费", "项目费用", "expense"),
    ("项目业务费", "项目费用", "expense"),
    ("预缴税款", "项目费用", "expense"),
    ("车辆款", "车辆费用", "expense"),
    ("车辆保险费", "车辆费用", "expense"),
    ("保养维修", "车辆费用", "expense"),
    ("加油卡充值", "车辆费用", "expense"),
    ("手续费", "其它费用", "expense"),
    ("融资费", "其它费用", "expense"),
    ("利息", "收入", "income"),
    ("工程款", "收入", "income"),
    ("退税退款", "收入", "income"),
    ("标书费收入", "收入", "income"),
    ("往来", "资金往来", "neutral"),
    ("贷款", "资金往来", "neutral"),
    ("还贷款", "资金往来", "neutral"),
    ("报销", "资金往来", "neutral"),
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bank_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    bank_name TEXT NOT NULL,
    account_name TEXT NOT NULL DEFAULT '',
    account_no TEXT NOT NULL DEFAULT '',
    opening_balance REAL NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fee_types (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    direction TEXT NOT NULL DEFAULT 'expense',
    sort_order INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1,
    UNIQUE(company_id, name)
);

CREATE TABLE IF NOT EXISTS import_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    account_id INTEGER REFERENCES bank_accounts(id) ON DELETE SET NULL,
    filename TEXT NOT NULL DEFAULT '',
    source_type TEXT NOT NULL DEFAULT 'bank',
    bank_name TEXT NOT NULL DEFAULT '',
    row_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    account_id INTEGER NOT NULL REFERENCES bank_accounts(id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    counterparty TEXT NOT NULL DEFAULT '',
    income REAL NOT NULL DEFAULT 0,
    expense REAL NOT NULL DEFAULT 0,
    balance REAL NOT NULL DEFAULT 0,
    detail TEXT NOT NULL DEFAULT '',
    type TEXT NOT NULL DEFAULT '',
    import_batch_id INTEGER REFERENCES import_batches(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tx_account_date ON transactions(account_id, date, id);
CREATE INDEX IF NOT EXISTS idx_tx_company_date ON transactions(company_id, date);

-- 项目编码库：同一账户下的所有公司共用一份（company_id 仅记录创建来源，查询不再按公司隔离）
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    seq INTEGER,
    code TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    contract_amount REAL,
    sign_date TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    party_a TEXT NOT NULL DEFAULT '',
    party_b TEXT NOT NULL DEFAULT '',
    invoice_tax_rate TEXT NOT NULL DEFAULT '',
    manager TEXT NOT NULL DEFAULT '',
    archive_no TEXT NOT NULL DEFAULT '',
    archive_content TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(code)
);

CREATE TABLE IF NOT EXISTS invoices_in (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    date TEXT NOT NULL DEFAULT '',
    seller TEXT NOT NULL DEFAULT '',
    invoice_type TEXT NOT NULL DEFAULT '',
    amount_total REAL NOT NULL DEFAULT 0,
    amount_excl REAL NOT NULL DEFAULT 0,
    tax_amount REAL NOT NULL DEFAULT 0,
    tax_rate REAL,
    invoice_no TEXT NOT NULL DEFAULT '',
    buyer TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    filename TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(company_id, invoice_no)
);

CREATE TABLE IF NOT EXISTS invoices_out (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    date TEXT NOT NULL DEFAULT '',
    invoice_kind TEXT NOT NULL DEFAULT '',
    invoice_no TEXT NOT NULL DEFAULT '',
    buyer TEXT NOT NULL DEFAULT '',
    seller TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    amount REAL NOT NULL DEFAULT 0,
    amount_excl REAL NOT NULL DEFAULT 0,
    tax_amount REAL NOT NULL DEFAULT 0,
    tax_rate REAL,
    project_code TEXT NOT NULL DEFAULT '',
    project_name TEXT NOT NULL DEFAULT '',
    has_contract INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    filename TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(company_id, invoice_no)
);

CREATE TABLE IF NOT EXISTS receipts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    invoice_id INTEGER NOT NULL REFERENCES invoices_out(id) ON DELETE CASCADE,
    flow_id INTEGER REFERENCES transactions(id) ON DELETE CASCADE,
    receipt_date TEXT NOT NULL DEFAULT '',
    amount REAL NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'manual',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_receipts_invoice ON receipts(invoice_id);
CREATE INDEX IF NOT EXISTS idx_receipts_flow ON receipts(flow_id);

CREATE TABLE IF NOT EXISTS reimbursements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    date TEXT NOT NULL DEFAULT '',
    payee TEXT NOT NULL DEFAULT '',
    amount REAL NOT NULL DEFAULT 0,
    project_code TEXT NOT NULL DEFAULT '',
    project_name TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    type TEXT NOT NULL DEFAULT '',
    pay_method TEXT NOT NULL DEFAULT '',
    pay_date TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reimb_company_date ON reimbursements(company_id, date);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'admin',
    title TEXT NOT NULL DEFAULT '',
    -- v1.3.8：管理员创建 / 重置的密码为初始密码，普通用户须重新设置登录密码（1=需修改）
    must_change_password INTEGER NOT NULL DEFAULT 0,
    -- v1.3.9：管理员登录二次验证（TOTP）：已启用密钥 / 待验证绑定密钥 / 开关 / 恢复码哈希（JSON）
    totp_secret TEXT NOT NULL DEFAULT '',
    totp_pending_secret TEXT NOT NULL DEFAULT '',
    totp_enabled INTEGER NOT NULL DEFAULT 0,
    totp_recovery TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- v1.3.6：用户所属部门（可多选：综合部 / 财务部 / 采购部 / 工程部 / 经营部）
CREATE TABLE IF NOT EXISTS user_departments (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    dept TEXT NOT NULL,
    PRIMARY KEY (user_id, dept)
);

CREATE TABLE IF NOT EXISTS supplier_flow_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    supplier_norm TEXT NOT NULL,
    supplier_name TEXT NOT NULL DEFAULT '',
    flow_id INTEGER NOT NULL REFERENCES transactions(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    UNIQUE(company_id, flow_id)
);
CREATE INDEX IF NOT EXISTS idx_supplier_link_norm ON supplier_flow_links(company_id, supplier_norm);

-- 供应商库“查流水”中手动删除的名称自动匹配：该流水不再自动匹配到该供应商，只能手动查询流水关联
-- v1.4.3：增加 flow_fp（流水指纹）；flow_id 不再级联删除，流水被删除后重导入（新 id）仍按指纹继续忽略
CREATE TABLE IF NOT EXISTS supplier_flow_ignores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    supplier_norm TEXT NOT NULL,
    supplier_name TEXT NOT NULL DEFAULT '',
    flow_id INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    flow_fp TEXT NOT NULL DEFAULT '',
    UNIQUE(company_id, supplier_norm, flow_id)
);
CREATE INDEX IF NOT EXISTS idx_supplier_ignore_flow ON supplier_flow_ignores(company_id, flow_id);

CREATE TABLE IF NOT EXISTS collection_flow_ignores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    flow_id INTEGER NOT NULL REFERENCES transactions(id) ON DELETE CASCADE,
    invoice_id INTEGER NOT NULL REFERENCES invoices_out(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    UNIQUE(company_id, flow_id, invoice_id)
);
CREATE INDEX IF NOT EXISTS idx_coll_ignore_flow ON collection_flow_ignores(company_id, flow_id);

CREATE TABLE IF NOT EXISTS deposit_meta (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    tx_id INTEGER NOT NULL REFERENCES transactions(id) ON DELETE CASCADE,
    project_name TEXT NOT NULL DEFAULT '',
    refund_mode TEXT NOT NULL DEFAULT 'auto',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(company_id, tx_id)
);

CREATE TABLE IF NOT EXISTS deposit_refunds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    deposit_tx_id INTEGER NOT NULL REFERENCES transactions(id) ON DELETE CASCADE,
    flow_id INTEGER NOT NULL REFERENCES transactions(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    UNIQUE(deposit_tx_id, flow_id)
);
CREATE INDEX IF NOT EXISTS idx_deposit_refund_dep ON deposit_refunds(deposit_tx_id);

CREATE TABLE IF NOT EXISTS app_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- =========================================================================
-- v1.3.0：部门扩展（业务部 / 综合部）与用户模块权限
-- =========================================================================

-- 业务部：合作项目结算（一个项目一条结算台账）
CREATE TABLE IF NOT EXISTS biz_settlements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    project_code TEXT NOT NULL DEFAULT '',
    project_name TEXT NOT NULL DEFAULT '',
    remark TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(company_id, project_code)
);

-- 合作项目结算 · 开票信息统计（不影响财务部发票查询统计）
CREATE TABLE IF NOT EXISTS biz_invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    settlement_id INTEGER NOT NULL REFERENCES biz_settlements(id) ON DELETE CASCADE,
    company_id INTEGER NOT NULL,
    date TEXT NOT NULL DEFAULT '',
    amount REAL NOT NULL DEFAULT 0,
    tax_amount REAL NOT NULL DEFAULT 0,
    tax_rate REAL,
    prepay_tax REAL NOT NULL DEFAULT 0,
    invoice_no TEXT NOT NULL DEFAULT '',
    buyer TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    remark TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual',
    filename TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_biz_invoices_st ON biz_invoices(settlement_id);

-- 合作项目结算 · 回款信息（手动录入 / v2.1.2 起可从流水搜索添加，flow_id 非空表示来源于该流水）
CREATE TABLE IF NOT EXISTS biz_receipts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    settlement_id INTEGER NOT NULL REFERENCES biz_settlements(id) ON DELETE CASCADE,
    company_id INTEGER NOT NULL,
    flow_id INTEGER,
    date TEXT NOT NULL DEFAULT '',
    amount REAL NOT NULL DEFAULT 0,
    remark TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_biz_receipts_st ON biz_receipts(settlement_id);

-- 合作项目结算 · 成本发票明细（不影响财务部发票查询统计）
CREATE TABLE IF NOT EXISTS biz_cost_invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    settlement_id INTEGER NOT NULL REFERENCES biz_settlements(id) ON DELETE CASCADE,
    company_id INTEGER NOT NULL,
    date TEXT NOT NULL DEFAULT '',
    supplier TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT '专',
    tax_rate REAL,
    tax_amount REAL NOT NULL DEFAULT 0,
    amount_total REAL NOT NULL DEFAULT 0,
    invoice_no TEXT NOT NULL DEFAULT '',
    buyer TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    remark TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual',
    filename TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_biz_cost_st ON biz_cost_invoices(settlement_id);

-- 合作项目结算 · 支付明细（发票剩余金额 / 库存金额按规则实时计算；flow_id 非空表示来源于该支出流水）
CREATE TABLE IF NOT EXISTS biz_payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    settlement_id INTEGER NOT NULL REFERENCES biz_settlements(id) ON DELETE CASCADE,
    company_id INTEGER NOT NULL,
    flow_id INTEGER,
    date TEXT NOT NULL DEFAULT '',
    payee TEXT NOT NULL DEFAULT '',
    linked_supplier TEXT NOT NULL DEFAULT '',
    amount REAL NOT NULL DEFAULT 0,
    remark TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_biz_payments_st ON biz_payments(settlement_id);

-- 合作项目结算 · 收费情况明细（手动录入；flow_id 非空表示来源于该收入流水）
CREATE TABLE IF NOT EXISTS biz_fees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    settlement_id INTEGER NOT NULL REFERENCES biz_settlements(id) ON DELETE CASCADE,
    company_id INTEGER NOT NULL,
    flow_id INTEGER,
    date TEXT NOT NULL DEFAULT '',
    management_fee REAL NOT NULL DEFAULT 0,
    tax_fee REAL NOT NULL DEFAULT 0,
    other_fee REAL NOT NULL DEFAULT 0,
    remark TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_biz_fees_st ON biz_fees(settlement_id);

-- 综合部 · 仓管台账：参数表
CREATE TABLE IF NOT EXISTS wh_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    wh_code TEXT NOT NULL DEFAULT '',
    dept TEXT NOT NULL DEFAULT '',
    unit TEXT NOT NULL DEFAULT '',
    l4_code TEXT NOT NULL DEFAULT '',
    l4_name TEXT NOT NULL DEFAULT '',
    asset_name TEXT NOT NULL DEFAULT '',
    brand TEXT NOT NULL DEFAULT '',
    spec TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    measure_unit TEXT NOT NULL DEFAULT '',
    purchase_qty REAL NOT NULL DEFAULT 0,
    price REAL NOT NULL DEFAULT 0,
    receive_date TEXT NOT NULL DEFAULT '',
    remark TEXT NOT NULL DEFAULT '',
    shelf TEXT NOT NULL DEFAULT '',
    opening_stock REAL NOT NULL DEFAULT 0,
    min_stock REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(company_id, wh_code)
);

-- 综合部 · 仓管台账：入库记录
CREATE TABLE IF NOT EXISTS wh_inbound (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    date TEXT NOT NULL DEFAULT '',
    wh_code TEXT NOT NULL DEFAULT '',
    qty REAL NOT NULL DEFAULT 0,
    asset_name TEXT NOT NULL DEFAULT '',
    brand TEXT NOT NULL DEFAULT '',
    spec TEXT NOT NULL DEFAULT '',
    unit TEXT NOT NULL DEFAULT '',
    price REAL NOT NULL DEFAULT 0,
    total REAL NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT '',
    remark TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_wh_in_company ON wh_inbound(company_id, wh_code);

-- 综合部 · 仓管台账：出库记录
CREATE TABLE IF NOT EXISTS wh_outbound (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    date TEXT NOT NULL DEFAULT '',
    wh_code TEXT NOT NULL DEFAULT '',
    qty REAL NOT NULL DEFAULT 0,
    picker TEXT NOT NULL DEFAULT '',
    asset_name TEXT NOT NULL DEFAULT '',
    brand TEXT NOT NULL DEFAULT '',
    spec TEXT NOT NULL DEFAULT '',
    unit TEXT NOT NULL DEFAULT '',
    price REAL NOT NULL DEFAULT 0,
    total REAL NOT NULL DEFAULT 0,
    project_code TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    remark TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_wh_out_company ON wh_outbound(company_id, wh_code);
CREATE INDEX IF NOT EXISTS idx_wh_out_project ON wh_outbound(company_id, project_code);

-- 综合部 · 证书统计：公司证书
CREATE TABLE IF NOT EXISTS cert_company (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    name TEXT NOT NULL DEFAULT '',
    cert_no TEXT NOT NULL DEFAULT '',
    long_term INTEGER NOT NULL DEFAULT 0,
    expiry_date TEXT NOT NULL DEFAULT '',
    remark TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cert_company ON cert_company(company_id);

-- 综合部 · 证书统计：人员证书（一行一张证书）
CREATE TABLE IF NOT EXISTS cert_person (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    name TEXT NOT NULL DEFAULT '',
    id_card TEXT NOT NULL DEFAULT '',
    cert_type TEXT NOT NULL DEFAULT '',
    cert_no TEXT NOT NULL DEFAULT '',
    long_term INTEGER NOT NULL DEFAULT 0,
    expiry_date TEXT NOT NULL DEFAULT '',
    remark TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cert_person ON cert_person(company_id);

-- 用户可访问模块权限（仅普通用户需要配置；管理员默认拥有全部权限）
-- v1.3.7：level 为模块权限级别：all=全部、add=只新增不可删除、view=只浏览（旧数据默认 all）
CREATE TABLE IF NOT EXISTS user_permissions (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    module_key TEXT NOT NULL,
    level TEXT NOT NULL DEFAULT 'all',
    PRIMARY KEY (user_id, module_key)
);

-- 通用附件：证书扫描件（数据目录/附件/证书）、项目合同扫描件（数据目录/附件/合同）
CREATE TABLE IF NOT EXISTS attachments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL DEFAULT 0,
    kind TEXT NOT NULL DEFAULT '',
    owner_type TEXT NOT NULL,
    owner_id INTEGER NOT NULL,
    orig_name TEXT NOT NULL DEFAULT '',
    stored_name TEXT NOT NULL DEFAULT '',
    rel_path TEXT NOT NULL DEFAULT '',
    mime TEXT NOT NULL DEFAULT '',
    size INTEGER NOT NULL DEFAULT 0,
    uploaded_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attachments_owner ON attachments(owner_type, owner_id);

-- v1.3.5：项目级回款（回款流水不再对应到发票，改为对应到项目）
--   flow_id 为空：手工录入回款（source='manual'）；flow_id 非空：手动关联的收入流水（source='flow'）
--   自动匹配（购买方名称一致）由系统实时计算，不落库。
CREATE TABLE IF NOT EXISTS project_receipts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    project_code TEXT NOT NULL DEFAULT '',
    flow_id INTEGER REFERENCES transactions(id) ON DELETE CASCADE,
    receipt_date TEXT NOT NULL DEFAULT '',
    amount REAL NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'flow',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    sales_company_id INTEGER
);
CREATE INDEX IF NOT EXISTS idx_proj_rc_company_code ON project_receipts(company_id, project_code);
CREATE INDEX IF NOT EXISTS idx_proj_rc_flow ON project_receipts(flow_id);

-- 项目回款：被手动取消的自动关联流水（整笔退出自动匹配，可手动关联到项目恢复）
-- v1.4.3：增加 flow_fp（流水指纹）；flow_id 不再级联删除，流水被删除后重导入（新 id）仍按指纹继续忽略
CREATE TABLE IF NOT EXISTS project_flow_ignores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    flow_id INTEGER NOT NULL DEFAULT 0,
    project_code TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    flow_fp TEXT NOT NULL DEFAULT '',
    UNIQUE(company_id, flow_id)
);
CREATE INDEX IF NOT EXISTS idx_proj_ignore_flow ON project_flow_ignores(company_id, flow_id);

-- =========================================================================
-- v1.3.6：审批模块（付款申请 / 开票申请 / 保证金申请 / 采购申请）
-- =========================================================================

-- 收款单位 / 收款账户库（付款申请、保证金申请共用，支持模糊匹配后直接带出）
CREATE TABLE IF NOT EXISTS payees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL DEFAULT '',
    bank TEXT NOT NULL DEFAULT '',
    account_no TEXT NOT NULL DEFAULT '',
    bank_city TEXT NOT NULL DEFAULT '',
    branch TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_payees_name ON payees(name);
CREATE INDEX IF NOT EXISTS idx_payees_acct ON payees(account_no);

-- 审批申请主表
--   kind: payment(付款) / invoice(开票) / deposit(保证金) / purchase(采购)
--   status: pending(审批中) / rejected(已退回) / processing(待办理) / done(已完成)
--   data: JSON，存放各类型专有字段
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    no TEXT NOT NULL UNIQUE,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    project_code TEXT NOT NULL DEFAULT '',
    project_name TEXT NOT NULL DEFAULT '',
    dept TEXT NOT NULL DEFAULT '',
    applicant_id INTEGER NOT NULL,
    applicant_name TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    current_step INTEGER NOT NULL DEFAULT 1,
    amount REAL NOT NULL DEFAULT 0,
    account_id INTEGER NOT NULL DEFAULT 0,
    account_label TEXT NOT NULL DEFAULT '',
    payee_id INTEGER NOT NULL DEFAULT 0,
    payee_name TEXT NOT NULL DEFAULT '',
    payee_bank TEXT NOT NULL DEFAULT '',
    payee_account_no TEXT NOT NULL DEFAULT '',
    payee_bank_city TEXT NOT NULL DEFAULT '',
    payee_branch TEXT NOT NULL DEFAULT '',
    data TEXT NOT NULL DEFAULT '{}',
    handler_id INTEGER NOT NULL DEFAULT 0,
    handler_name TEXT NOT NULL DEFAULT '',
    handled_at TEXT NOT NULL DEFAULT '',
    -- v1.3.8：采购申请确认收货时填写的收货时间（YYYY-MM-DD）
    receipt_date TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    finished_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_approvals_company ON approvals(company_id, kind, status);
CREATE INDEX IF NOT EXISTS idx_approvals_applicant ON approvals(applicant_id);

-- 审批步骤（按 seq 依次审批；任一不同意整单退回）
CREATE TABLE IF NOT EXISTS approval_steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    approval_id INTEGER NOT NULL REFERENCES approvals(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    node_name TEXT NOT NULL DEFAULT '',
    approver_id INTEGER NOT NULL,
    approver_name TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    comment TEXT NOT NULL DEFAULT '',
    acted_at TEXT NOT NULL DEFAULT '',
    UNIQUE(approval_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_approval_steps_appr ON approval_steps(approval_id, seq);
CREATE INDEX IF NOT EXISTS idx_approval_steps_user ON approval_steps(approver_id, status);

-- 审批附件（stage: apply 申请附件 / receipt 回单 / invoice 发票 / delivery 收货单）
CREATE TABLE IF NOT EXISTS approval_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    approval_id INTEGER NOT NULL REFERENCES approvals(id) ON DELETE CASCADE,
    stage TEXT NOT NULL DEFAULT 'apply',
    orig_name TEXT NOT NULL DEFAULT '',
    stored_name TEXT NOT NULL DEFAULT '',
    rel_path TEXT NOT NULL DEFAULT '',
    mime TEXT NOT NULL DEFAULT '',
    size INTEGER NOT NULL DEFAULT 0,
    uploaded_by TEXT NOT NULL DEFAULT '',
    uploaded_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_approval_files_approval ON approval_files(approval_id);

-- 密码重置申请（v1.3.8：登录页「忘记密码」提交，管理员在用户设置中重置初始密码）
CREATE TABLE IF NOT EXISTS password_reset_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    username TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    handled_at TEXT NOT NULL DEFAULT '',
    handled_by TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_pw_reset_status ON password_reset_requests(status, id);

-- v2.1.0：登录记录（成功 / 失败均记录；管理员在用户设置中查看，按用户名只保留最近 10 条）
CREATE TABLE IF NOT EXISTS login_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    username TEXT NOT NULL DEFAULT '',
    success INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL DEFAULT '',
    ip TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_login_logs_username ON login_logs(username, id);

-- v2.1.3：Bark 推送（iOS）——每用户自行填写设备 Key 与订阅事件；推送日志保留最近 200 条
CREATE TABLE IF NOT EXISTS user_bark (
    user_id INTEGER PRIMARY KEY,
    server TEXT NOT NULL DEFAULT '',
    device_key TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    events TEXT NOT NULL DEFAULT '',
    sound TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS bark_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    username TEXT NOT NULL DEFAULT '',
    event TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    ok INTEGER NOT NULL DEFAULT 0,
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_bark_logs_created ON bark_logs(created_at, id);

-- 各类型默认审批流程（管理员在「审批流程设置」中维护；发起时快照到 approval_steps）
CREATE TABLE IF NOT EXISTS approval_workflows (
    kind TEXT PRIMARY KEY,
    steps_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
);

-- v1.4.0：业务部 · 招投标一览表（按公司隔离；字段对应《招投标一览表.xlsx》投标信息汇总表）
CREATE TABLE IF NOT EXISTS bids (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    date TEXT NOT NULL DEFAULT '',
    time TEXT NOT NULL DEFAULT '',
    project_name TEXT NOT NULL DEFAULT '',
    region TEXT NOT NULL DEFAULT '',
    owner_unit TEXT NOT NULL DEFAULT '',
    control_price REAL,
    bid_price REAL,
    participated TEXT NOT NULL DEFAULT '',
    bidder_unit TEXT NOT NULL DEFAULT '',
    winner_unit TEXT NOT NULL DEFAULT '',
    remark TEXT NOT NULL DEFAULT '',
    signup_fee REAL,
    guarantee_fee REAL,
    bid_doc_fee REAL,
    qualification_fee REAL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bids_company ON bids(company_id, date);

-- v1.4.0：项目编码库 / 发票查询统计 / 报销登记 的导入记录与新增记录
CREATE TABLE IF NOT EXISTS op_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    module TEXT NOT NULL DEFAULT '',
    op_type TEXT NOT NULL DEFAULT 'import',
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    title TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    row_count INTEGER NOT NULL DEFAULT 0,
    created_by INTEGER,
    created_by_name TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_op_batches_module ON op_batches(company_id, module, id);
CREATE TABLE IF NOT EXISTS op_batch_items (
    batch_id INTEGER NOT NULL REFERENCES op_batches(id) ON DELETE CASCADE,
    record_id INTEGER NOT NULL,
    kind TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (batch_id, record_id, kind)
);

-- v1.4.2：财务部 · 借账还款明细表
--   借款 / 还款均从流水表勾选带出（借款=转出流水，还款=转入流水），按借款人分组；
--   还款通过 loan_id 对应到具体某笔借款，计息天数 = 本次还款日 − 该笔对应借款的日期。
CREATE TABLE IF NOT EXISTS loans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    borrower TEXT NOT NULL DEFAULT '',
    flow_id INTEGER REFERENCES transactions(id) ON DELETE SET NULL,
    loan_date TEXT NOT NULL DEFAULT '',
    loan_amount REAL NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_loans_company ON loans(company_id, borrower);

CREATE TABLE IF NOT EXISTS loan_repayments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    borrower TEXT NOT NULL DEFAULT '',
    flow_id INTEGER REFERENCES transactions(id) ON DELETE SET NULL,
    loan_id INTEGER REFERENCES loans(id) ON DELETE SET NULL,
    repay_date TEXT NOT NULL DEFAULT '',
    repay_amount REAL NOT NULL DEFAULT 0,
    rate REAL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_loan_repay_company ON loan_repayments(company_id, borrower);
"""


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


_wal_ready = False


def connect() -> sqlite3.Connection:
    """打开加密数据库连接（SQLCipher 4，密钥来自 crypto_store）。

    - 首次打开明文旧库：自动迁移为加密库（见 crypto_store.migrate_plaintext_db）；
    - 密钥缺失/错误：抛 crypto_store.CryptoError，绝不建空库；
    - busy_timeout：多用户/多线程同时写入时等待而不是立刻报 database is locked
    - WAL 日志模式：读写并发更友好（NAS 多端同时访问场景）
    """
    global _wal_ready
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    info = crypto_store.ensure_ready(DB_PATH)
    key = info["key"]
    crypto_store.set_active_key(key)
    conn = crypto_store.connect_encrypted(DB_PATH, key, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 20000")
    conn.execute("PRAGMA synchronous = NORMAL")
    if not _wal_ready:
        try:
            conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.Error:
            pass
        _wal_ready = True
    return conn


@contextmanager
def db_session():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


_PROJECT_MERGE_FIELDS = ("seq", "name", "contract_amount", "sign_date", "source", "party_a", "party_b",
                         "invoice_tax_rate", "manager", "archive_no", "archive_content")


def migrate_shared_projects(conn: sqlite3.Connection):
    """项目编码库改为同一账户下所有公司共用。

    旧版本按公司各存一份，同一项目编码可能在多家公司下各有一条记录；
    这里按项目编码合并为一条（保留最早一条，空字段用其他公司记录补齐），
    并建立全库唯一索引，之后任何公司都读写同一份项目编码库。
    """
    rows = conn.execute("SELECT * FROM projects ORDER BY id").fetchall()
    keep = {}
    for r in rows:
        code = (r["code"] or "").strip()
        if not code:
            continue
        base = keep.get(code)
        if base is None:
            keep[code] = dict(r)
            continue
        changed = False
        for f in _PROJECT_MERGE_FIELDS:
            cur_val = base.get(f)
            cur_empty = cur_val is None or (isinstance(cur_val, str) and not cur_val.strip())
            new_val = r[f]
            new_empty = new_val is None or (isinstance(new_val, str) and not new_val.strip())
            if cur_empty and not new_empty:
                base[f] = new_val
                changed = True
        if changed:
            conn.execute(
                """UPDATE projects SET seq=?, name=?, contract_amount=?, sign_date=?, source=?, party_a=?, party_b=?,
                   invoice_tax_rate=?, manager=?, archive_no=?, archive_content=? WHERE id=?""",
                (base["seq"], base["name"], base["contract_amount"], base["sign_date"], base["source"], base["party_a"],
                 base["party_b"], base["invoice_tax_rate"], base["manager"], base["archive_no"], base["archive_content"],
                 base["id"]),
            )
        conn.execute("DELETE FROM projects WHERE id=?", (r["id"],))
    try:
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_projects_code_uq ON projects(code)")
    except sqlite3.IntegrityError:
        pass


_INVOICE_PLACEHOLDER_NOS = ("", "-", "--", "—", "——", "/", "*", "***", "无")


def cleanup_placeholder_invoices(conn: sqlite3.Connection):
    """清理旧版导入遗留的“占位号码”发票。

    税务局导出中纸质发票的“数电发票号码”列是 “--”，旧版解析把它当成了发票号码，
    导致所有纸质发票被合并成一条号码为 “--” 的记录；修复解析后这些记录需要清掉，
    重新导入原文件即可得到完整的逐张发票。
    """
    ph = ",".join("?" for _ in _INVOICE_PLACEHOLDER_NOS)
    bad_out = conn.execute(
        f"SELECT id FROM invoices_out WHERE TRIM(COALESCE(invoice_no,'')) IN ({ph})", _INVOICE_PLACEHOLDER_NOS
    ).fetchall()
    for r in bad_out:
        conn.execute("DELETE FROM receipts WHERE invoice_id=?", (r["id"],))
    conn.execute(f"DELETE FROM invoices_out WHERE TRIM(COALESCE(invoice_no,'')) IN ({ph})", _INVOICE_PLACEHOLDER_NOS)
    conn.execute(f"DELETE FROM invoices_in WHERE TRIM(COALESCE(invoice_no,'')) IN ({ph})", _INVOICE_PLACEHOLDER_NOS)


def migrate_project_collections(conn: sqlite3.Connection):
    """v1.3.5：回款由“对应发票”改为“对应项目”。

    - 旧版按发票记录的 receipts 按发票所属项目编码迁移为 project_receipts
      （flow_id 非空 → source='flow' 手动关联流水；否则 source='manual' 手工录入）；
    - 旧版 collection_flow_ignores 按发票项目编码迁移为 project_flow_ignores；
    - 通过 app_meta 标记只执行一次；旧表保留只读，不再写入。
    """
    try:
        done = conn.execute("SELECT value FROM app_meta WHERE key='project_receipts_migrated_v135'").fetchone()
    except sqlite3.OperationalError:
        done = None
    if done:
        return
    try:
        old_rows = conn.execute(
            """SELECT r.company_id, COALESCE(i.project_code, '') AS project_code, r.flow_id, r.receipt_date,
                      r.amount, r.note, r.created_at
               FROM receipts r JOIN invoices_out i ON i.id = r.invoice_id
               ORDER BY r.id"""
        ).fetchall()
    except sqlite3.OperationalError:
        old_rows = []
    for r in old_rows:
        if r["flow_id"] and conn.execute(
            "SELECT 1 FROM project_receipts WHERE flow_id=?", (r["flow_id"],)
        ).fetchone():
            continue
        source = "flow" if r["flow_id"] else "manual"
        conn.execute(
            """INSERT INTO project_receipts(company_id, project_code, flow_id, receipt_date, amount, source, note, created_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (r["company_id"], r["project_code"] or "", r["flow_id"], r["receipt_date"] or "",
             round(float(r["amount"] or 0), 2), source, r["note"] or "", r["created_at"] or now_str()),
        )
    try:
        ign_rows = conn.execute(
            """SELECT g.company_id, g.flow_id, COALESCE(i.project_code, '') AS project_code, g.created_at
               FROM collection_flow_ignores g LEFT JOIN invoices_out i ON i.id = g.invoice_id
               ORDER BY g.id"""
        ).fetchall()
    except sqlite3.OperationalError:
        ign_rows = []
    for r in ign_rows:
        conn.execute(
            "INSERT OR IGNORE INTO project_flow_ignores(company_id, flow_id, project_code, created_at) VALUES (?,?,?,?)",
            (r["company_id"], r["flow_id"], r["project_code"] or "", r["created_at"] or now_str()),
        )
    conn.execute(
        "INSERT OR REPLACE INTO app_meta(key, value) VALUES ('project_receipts_migrated_v135', ?)", (now_str(),)
    )


def migrate_approval_v136(conn: sqlite3.Connection):
    """v1.3.6：用户表增加「职务」列；已有数据库自动补列（新库在 SCHEMA 中已包含）。"""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
    if "title" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN title TEXT NOT NULL DEFAULT ''")


def migrate_permission_levels_v137(conn: sqlite3.Connection):
    """v1.3.7：模块权限增加级别列 level（all 全部 / add 只新增不可删除 / view 只浏览）；旧数据默认全部。"""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(user_permissions)").fetchall()}
    if "level" not in cols:
        conn.execute("ALTER TABLE user_permissions ADD COLUMN level TEXT NOT NULL DEFAULT 'all'")
    conn.execute("UPDATE user_permissions SET level='all' WHERE level IS NULL OR TRIM(level)=''")


def migrate_user_password_v138(conn: sqlite3.Connection):
    """v1.3.8：普通用户初始密码须首次登录后重新设置。

    - users 增加 must_change_password 列（1=需重新设置登录密码）；
    - 旧库首次升级时，现有普通用户的密码均为管理员设置、从未在系统内改过，统一标记为需重新设置；
      管理员账号不受影响（0）。仅在补列时执行一次，之后不会覆盖用户已完成的修改。
    """
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
    if "must_change_password" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0")
        conn.execute("UPDATE users SET must_change_password=1 WHERE role<>'admin'")
    conn.execute(
        "UPDATE users SET must_change_password=0 WHERE role='admin' AND must_change_password<>0"
    )


def migrate_purchase_receipt_v138(conn: sqlite3.Connection):
    """v1.3.8：采购申请确认收货增加收货时间列 receipt_date（旧库自动补列）。"""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(approvals)").fetchall()}
    if "receipt_date" not in cols:
        conn.execute("ALTER TABLE approvals ADD COLUMN receipt_date TEXT NOT NULL DEFAULT ''")


def migrate_totp_v139(conn: sqlite3.Connection):
    """v1.3.9：管理员登录二次验证（TOTP）：users 增加密钥 / 待绑定密钥 / 开关 / 恢复码列（旧库自动补列）。"""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
    if "totp_secret" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN totp_secret TEXT NOT NULL DEFAULT ''")
    if "totp_pending_secret" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN totp_pending_secret TEXT NOT NULL DEFAULT ''")
    if "totp_enabled" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN totp_enabled INTEGER NOT NULL DEFAULT 0")
    if "totp_recovery" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN totp_recovery TEXT NOT NULL DEFAULT ''")


def migrate_collection_v142(conn: sqlite3.Connection):
    """v1.4.2：项目回款统计改为不区分公司合并统计，手工录入回款增加「销售公司」列 sales_company_id。
    旧库自动补列；历史手工回款按录入时所在公司（company_id）回填销售公司。"""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(project_receipts)").fetchall()}
    if "sales_company_id" not in cols:
        conn.execute("ALTER TABLE project_receipts ADD COLUMN sales_company_id INTEGER")
    conn.execute(
        "UPDATE project_receipts SET sales_company_id=company_id "
        "WHERE sales_company_id IS NULL AND flow_id IS NULL"
    )


def flow_fingerprint(tx) -> str:
    """流水指纹：日期|交易方|收入|支出|公司。用于“已取消自动关联”的流水在重导入（id 变化）后仍能识别。"""
    def g(k):
        try:
            return tx[k]
        except Exception:
            return ""
    cp = " ".join(str(g("counterparty") or "").split())
    try:
        inc = round(float(g("income") or 0), 2)
    except (TypeError, ValueError):
        inc = 0.0
    try:
        exp = round(float(g("expense") or 0), 2)
    except (TypeError, ValueError):
        exp = 0.0
    return f"{str(g('date') or '').strip()}|{cp}|{inc:.2f}|{exp:.2f}|{g('company_id') if g('company_id') is not None else ''}"


_IGNORE_TABLE_DDL_V143 = {
    "supplier_flow_ignores": (
        """CREATE TABLE supplier_flow_ignores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
            supplier_norm TEXT NOT NULL,
            supplier_name TEXT NOT NULL DEFAULT '',
            flow_id INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            flow_fp TEXT NOT NULL DEFAULT '',
            UNIQUE(company_id, supplier_norm, flow_id)
        )""",
        ["id", "company_id", "supplier_norm", "supplier_name", "flow_id", "created_at"],
        "idx_supplier_ignore_flow",
        "CREATE INDEX IF NOT EXISTS idx_supplier_ignore_flow ON supplier_flow_ignores(company_id, flow_id)",
    ),
    "project_flow_ignores": (
        """CREATE TABLE project_flow_ignores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
            flow_id INTEGER NOT NULL DEFAULT 0,
            project_code TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            flow_fp TEXT NOT NULL DEFAULT '',
            UNIQUE(company_id, flow_id)
        )""",
        ["id", "company_id", "flow_id", "project_code", "created_at"],
        "idx_proj_ignore_flow",
        "CREATE INDEX IF NOT EXISTS idx_proj_ignore_flow ON project_flow_ignores(company_id, flow_id)",
    ),
}


def migrate_flow_ignore_fp_v143(conn: sqlite3.Connection):
    """v1.4.3：自动关联取消表（供应商对账 / 项目回款）增加 flow_fp 流水指纹列，并去掉 flow_id 对流水的级联删除。

    - 旧库补 flow_fp 列并按现有流水回填指纹；
    - 旧库表若带 flow_id → transactions 的 ON DELETE CASCADE 外键，重建表去掉该外键：
      这样流水被删除、重新导入（生成新 id）后，取消自动关联的记录不会随旧流水一起被级联删掉，
      新流水再由指纹匹配继续忽略（不会再次被自动关联）。
    """
    for t, (ddl, cols, idx_name, idx_sql) in _IGNORE_TABLE_DDL_V143.items():
        info = conn.execute(f"PRAGMA table_info({t})").fetchall()
        if not info:
            continue
        names = {r["name"] for r in info}
        if "flow_fp" not in names:
            conn.execute(f"ALTER TABLE {t} ADD COLUMN flow_fp TEXT NOT NULL DEFAULT ''")
            names.add("flow_fp")
        fks = conn.execute(f"PRAGMA foreign_key_list({t})").fetchall()
        if any((fk["table"] or "") == "transactions" for fk in fks):
            copy_cols = ", ".join(cols + ["flow_fp"])
            # 原索引会跟随旧表改名，先删除，重建新表后再建，避免 IF NOT EXISTS 命中间接残留名
            conn.execute(f"DROP INDEX IF EXISTS {idx_name}")
            conn.execute(f"ALTER TABLE {t} RENAME TO {t}_old_v143")
            conn.execute(ddl)
            conn.execute(f"INSERT INTO {t}({copy_cols}) SELECT {copy_cols} FROM {t}_old_v143")
            conn.execute(f"DROP TABLE {t}_old_v143")
            conn.execute(idx_sql)
        rows = conn.execute(f"SELECT id, flow_id FROM {t} WHERE COALESCE(flow_fp,'')=''").fetchall()
        for r in rows:
            tx = conn.execute("SELECT * FROM transactions WHERE id=?", (r["flow_id"],)).fetchone()
            if tx:
                conn.execute(f"UPDATE {t} SET flow_fp=? WHERE id=?", (flow_fingerprint(tx), r["id"]))


def migrate_totp_secrets_v200(conn: sqlite3.Connection):
    """v2.0.0：TOTP 密钥加密存储（AES-256-GCM，enc:v1: 前缀），存量明文幂等加密。

    - 已加密的值保持不变；空值保持空串；明文（旧版）加密后写回。
    """
    try:
        rows = conn.execute("SELECT id, totp_secret, totp_pending_secret FROM users").fetchall()
    except Exception:
        return
    for r in rows:
        sec = r["totp_secret"] or ""
        pend = r["totp_pending_secret"] or ""
        nsec = crypto_store.encrypt_secret(sec)
        npend = crypto_store.encrypt_secret(pend)
        if nsec != sec or npend != pend:
            conn.execute(
                "UPDATE users SET totp_secret=?, totp_pending_secret=? WHERE id=?",
                (nsec, npend, r["id"]),
            )


def migrate_business_flow_links_v212(conn: sqlite3.Connection):
    """v2.1.2：合作项目结算回款信息 / 支付明细支持从流水搜索添加，记录来源流水 flow_id（旧库自动补列）。"""
    for t in ("biz_receipts", "biz_payments"):
        cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({t})").fetchall()}
        if cols and "flow_id" not in cols:
            conn.execute(f"ALTER TABLE {t} ADD COLUMN flow_id INTEGER")


def migrate_business_fee_flow_v215(conn: sqlite3.Connection):
    """v2.1.5：合作项目结算收费情况明细支持从流水搜索添加（含跨公司），记录来源流水 flow_id（旧库自动补列）。"""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(biz_fees)").fetchall()}
    if cols and "flow_id" not in cols:
        conn.execute("ALTER TABLE biz_fees ADD COLUMN flow_id INTEGER")


def migrate_bark_sound_v215(conn: sqlite3.Connection):
    """v2.1.5：Bark 推送支持选择提示音（user_bark.sound，空 = 系统默认；旧库自动补列）。"""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(user_bark)").fetchall()}
    if cols and "sound" not in cols:
        conn.execute("ALTER TABLE user_bark ADD COLUMN sound TEXT NOT NULL DEFAULT ''")


def init_schema(conn: sqlite3.Connection):
    conn.executescript(SCHEMA)
    migrate_shared_projects(conn)
    cleanup_placeholder_invoices(conn)
    migrate_project_collections(conn)
    migrate_approval_v136(conn)
    migrate_permission_levels_v137(conn)
    migrate_user_password_v138(conn)
    migrate_purchase_receipt_v138(conn)
    migrate_totp_v139(conn)
    migrate_collection_v142(conn)
    migrate_flow_ignore_fp_v143(conn)
    migrate_totp_secrets_v200(conn)
    migrate_business_flow_links_v212(conn)
    migrate_business_fee_flow_v215(conn)
    migrate_bark_sound_v215(conn)


def seed_default_types(conn: sqlite3.Connection, company_id: int):
    for idx, (name, category, direction) in enumerate(DEFAULT_TYPES, start=1):
        conn.execute(
            "INSERT OR IGNORE INTO fee_types(company_id, name, category, direction, sort_order, active) VALUES (?,?,?,?,?,1)",
            (company_id, name, category, direction, idx),
        )


def create_company(conn: sqlite3.Connection, name: str) -> int:
    cur = conn.execute("INSERT INTO companies(name, created_at) VALUES (?,?)", (name.strip(), now_str()))
    cid = cur.lastrowid
    seed_default_types(conn, cid)
    return cid


def recalc_account_balance(conn: sqlite3.Connection, account_id: int):
    """按日期、录入顺序重算某账户的序号余额（运行余额）。"""
    acc = conn.execute("SELECT opening_balance FROM bank_accounts WHERE id=?", (account_id,)).fetchone()
    if not acc:
        return
    bal = float(acc["opening_balance"] or 0)
    rows = conn.execute(
        "SELECT id, income, expense FROM transactions WHERE account_id=? ORDER BY date ASC, id ASC",
        (account_id,),
    ).fetchall()
    for r in rows:
        bal = round(bal + float(r["income"] or 0) - float(r["expense"] or 0), 2)
        conn.execute("UPDATE transactions SET balance=? WHERE id=?", (bal, r["id"]))
