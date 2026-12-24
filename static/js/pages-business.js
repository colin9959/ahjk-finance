/* 业务部：合作项目结算（独立台账，不写入财务部发票查询统计） */
(function () {
  'use strict';
  const { api, esc, fmtNum, toast, ico, qs, loadingHtml, emptyHtml, noticeHtml, openModal, formModal, confirm,
    doubleConfirmDelete, dropZoneHtml, bindDropZone, fieldVal, todayStr, paginate, pagerHtml, bindPager, pagerReset } = App;

  const state = { sid: 0, items: [], query: '', detail: null };
  let seq = 0;

  function reset() {
    seq++;
    state.sid = 0;
    state.items = [];
    state.query = '';
    state.detail = null;
  }

  function rateText(r) {
    if (r === null || r === undefined || r === '') return '—';
    const n = Number(r);
    if (!isFinite(n)) return esc(r);
    const pct = n * 100;
    return (Math.abs(pct - Math.round(pct)) < 1e-6 ? pct.toFixed(0) : pct.toFixed(2).replace(/0+$/, '').replace(/\.$/, '')) + '%';
  }
  function rateInput(r) {
    if (r === null || r === undefined || r === '') return '';
    const n = Number(r);
    if (!isFinite(n)) return String(r);
    const pct = n * 100;
    return (Math.abs(pct - Math.round(pct)) < 1e-6 ? pct.toFixed(0) : pct.toFixed(4).replace(/0+$/, '').replace(/\.$/, '')) + '%';
  }
  function val(v) {
    return v === null || v === undefined ? '' : esc(v);
  }
  function numInput(label, name, v, extra) {
    return `<div class="field"><label>${label}</label><input class="input" type="number" step="0.01" name="${name}" value="${val(v)}" ${extra || ''}></div>`;
  }

  // ============================================================ 列表
  async function render(container) {
    if (state.sid) return loadDetail(container);
    return loadList(container);
  }

  async function loadList(container) {
    const my = ++seq;
    container.innerHTML = loadingHtml('正在加载合作项目结算台账…');
    let d;
    try {
      d = await api('/api/biz/settlements' + qs({ company_id: App.state.companyId, project_code: state.query }));
    } catch (e) {
      if (my === seq) App.renderError(container, e);
      return;
    }
    if (my !== seq) return;
    state.items = d.items || [];
    paintList(container);
  }

  function paintList(container) {
    const rows = state.items || [];
    const canAdd = App.canAdd('biz_settlement');
    const canDelete = App.canDelete('biz_settlement');
    const pg = paginate('biz-list', rows);
    const head =
      `<div class="page-head">` +
      `<div><div class="page-title"><span class="num-tag">业务部</span>合作项目结算</div>` +
      `<div class="page-desc">按项目编码建立独立结算台账（开票、回款、成本发票、支付、收费情况），<b>数据独立保存，不写入发票查询统计</b>；支持电子发票识别导入或手动录入，可按项目编号查询并导出同版式 Excel。「进项税差额」「成本票差额」为正数时加粗标红。</div></div>` +
      `<div class="page-actions">` +
      `<button class="btn soft" type="button" data-act="refresh">${ico('refresh')}刷新</button>` +
      `<button class="btn gold" type="button" data-act="export-all">${ico('download')}导出${state.query ? '当前查询' : '全部'}</button>` +
      (canAdd ? `<button class="btn primary" type="button" data-act="new">${ico('plus')}新建结算项目</button>` : '') +
      `</div></div>`;

    const toolbar =
      `<div class="toolbar">` +
      `<div class="field"><label>项目编号</label><input class="input" id="biz-q" value="${esc(state.query)}" placeholder="输入项目编码，模糊查询" maxlength="60" autocomplete="off" style="width:220px"></div>` +
      `<button class="btn soft" type="button" data-act="query">${ico('search')}查询</button>` +
      `<button class="btn ghost" type="button" data-act="reset-query">重置</button>` +
      `<span class="spacer"></span><span class="small muted">共 ${rows.length} 个结算项目</span>` +
      `</div>`;

    let tableHtml;
    if (!rows.length) {
      const hasQuery = !!state.query;
      tableHtml = emptyHtml(
        hasQuery ? '没有符合条件的结算项目' : '还没有合作项目结算台账',
        hasQuery ? '可以更换项目编号或重置查询条件后再试。' : '点击右上角“新建结算项目”，从公司项目编码库选择项目后开始录入开票、回款、成本票与支付明细。',
        hasQuery ? '' : (canAdd ? `<button class="btn primary" type="button" data-act="new">${ico('plus')}新建结算项目</button>` : ''), 'coins'
      );
    } else {
      tableHtml =
        `<div class="table-wrap"><table class="tbl"><thead><tr>` +
        `<th class="w-idx">序号</th><th>项目编码</th><th>项目名称</th>` +
        `<th class="num">开票含税合计</th><th class="num">开票税额</th><th class="num">成本票含税合计</th>` +
        `<th class="num">进项税差额</th><th class="num">成本票差额</th><th class="num">回款合计</th><th class="num">支付合计</th>` +
        `<th>更新时间</th><th class="right">操作</th>` +
        `</tr></thead><tbody>` +
        pg.rows.map((r, i) => {
          const s = r.summary || {};
          return (
            `<tr data-id="${r.id}">` +
            `<td class="num dim">${pg.start + i + 1}</td>` +
            `<td class="mono"><span class="strong" style="font-weight:600">${esc(r.project_code)}</span></td>` +
            `<td class="wrap">${esc(r.project_name || '—')}</td>` +
            `<td class="num">${fmtNum(s.invoice_total)}</td>` +
            `<td class="num">${fmtNum(s.invoice_tax_total)}</td>` +
            `<td class="num">${fmtNum(s.cost_total)}</td>` +
            `<td class="num ${Number(s.input_tax_diff) > 0.005 ? 'diff-pos' : ''}">${fmtNum(s.input_tax_diff)}</td>` +
            `<td class="num ${Number(s.cost_diff) > 0.005 ? 'diff-pos' : ''}">${fmtNum(s.cost_diff)}</td>` +
            `<td class="num">${fmtNum(s.receipt_total)}</td>` +
            `<td class="num">${fmtNum(s.payment_total)}</td>` +
            `<td class="small muted nowrap">${esc((r.updated_at || '').slice(0, 16))}</td>` +
            `<td class="ops"><button class="btn link" type="button" data-open="${r.id}">打开</button>${canDelete ? `<button class="btn link danger" type="button" data-del="${r.id}">删除</button>` : ''}</td>` +
            `</tr>`
          );
        }).join('') +
        `</tbody></table></div>` + pagerHtml(pg);
    }

    container.innerHTML = head + toolbar + `<div class="card">${tableHtml}</div>`;

    App.bindPager(container, 'biz-list', () => paintList(container));
    const qInput = container.querySelector('#biz-q');
    const doQuery = () => { state.query = (qInput.value || '').trim(); pagerReset('biz-list'); loadList(container); };
    container.querySelector('[data-act="query"]').addEventListener('click', doQuery);
    qInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') doQuery(); });
    container.querySelector('[data-act="reset-query"]').addEventListener('click', () => {
      state.query = ''; qInput.value = ''; pagerReset('biz-list'); loadList(container);
    });
    container.querySelectorAll('[data-act="new"]').forEach((b) => b.addEventListener('click', () => openNewProject(container)));
    container.querySelector('[data-act="refresh"]').addEventListener('click', () => loadList(container));
    container.querySelector('[data-act="export-all"]').addEventListener('click', () => {
      App.download('/api/export/biz/settlements' + qs({ company_id: App.state.companyId, project_code: state.query }))
        .catch((e) => toast(e.message || '导出失败', 'err'));
    });
    container.querySelectorAll('[data-open]').forEach((b) => b.addEventListener('click', () => {
      state.sid = Number(b.dataset.open);
      state.detail = null;
      loadDetail(container);
    }));
    container.querySelectorAll('[data-del]').forEach((b) => b.addEventListener('click', () => {
      const rec = state.items.find((x) => x.id === Number(b.dataset.del));
      if (rec) deleteProject(container, rec, false);
    }));
  }

  async function openNewProject(container) {
    let projects = [];
    try {
      const r = await api('/api/projects');
      projects = r.projects || [];
    } catch (e) {
      toast(e.message || '读取项目编码库失败', 'err');
      return;
    }
    if (!projects.length) {
      toast('项目编码库为空，请先在「财务部 · 项目编码库」维护项目', 'warn');
      return;
    }
    const existing = new Set((state.items || []).map((x) => x.project_code));
    const free = projects.filter((p) => !existing.has(p.code));
    if (!free.length) {
      toast('项目编码库中的项目都已建立结算台账', 'info');
      return;
    }
    const opts = projects.map((p) =>
      `<option value="${esc(p.code)}" ${existing.has(p.code) ? 'disabled' : ''}>${esc(p.code)} · ${esc(p.name || '')}${existing.has(p.code) ? '（已建结算台账）' : ''}</option>`
    ).join('');
    formModal({
      title: '新建合作项目结算', size: 'md',
      html:
        `<div class="form-grid">` +
        `<div class="field span-2"><label class="req">项目编码（取自公司项目编码库）</label><select class="select" name="project_code" data-combo>${opts}</select></div>` +
        `<div class="field span-2"><label>备注</label><input class="input" name="remark" maxlength="300" placeholder="可留空，后续也可编辑"></div>` +
        `</div>` +
        noticeHtml('info', '项目名称随公司项目编码库同步显示；开票信息、回款、成本发票、支付与收费明细均只保存在本项目结算台账中，不纳入财务部发票查询统计。') +
        `<div class="hint" style="margin-top:8px">当前公司：${esc(App.companyName() || '')}</div>`,
      submitText: '创建并打开',
      onSubmit: async (m) => {
        const code = fieldVal(m.el, 'project_code');
        if (!code) throw new Error('请选择项目编码');
        const res = await api('/api/biz/settlements', {
          method: 'POST',
          body: { company_id: App.state.companyId, project_code: code, remark: fieldVal(m.el, 'remark') },
        });
        toast('结算项目已创建', 'ok');
        state.sid = res.id;
        state.detail = null;
        await loadDetail(container);
      },
    });
  }

  function deleteProject(container, rec, fromDetail) {
    doubleConfirmDelete({
      title: '删除合作项目结算台账',
      text: `确定删除项目「<b>${esc(rec.project_code)}${rec.project_name ? ' · ' + esc(rec.project_name) : ''}</b>」的结算台账吗？`,
      box: `将同时删除该项目的开票信息、回款信息、成本发票明细、支付明细与收费情况明细，删除后不可恢复。`,
      onConfirm: async () => {
        await api('/api/biz/settlements/' + rec.id, { method: 'DELETE' });
        toast('结算项目已删除', 'ok');
        if (fromDetail) {
          state.sid = 0;
          state.detail = null;
        }
      },
    }).then((ok) => {
      if (ok && fromDetail) loadList(container);
      else if (ok) loadList(container);
    });
  }

  // ============================================================ 明细
  async function loadDetail(container) {
    const my = ++seq;
    if (!state.detail) container.innerHTML = loadingHtml('正在加载项目结算明细…');
    let d;
    try {
      d = await api('/api/biz/settlements/' + state.sid);
    } catch (e) {
      if (my === seq) App.renderError(container, e);
      return;
    }
    if (my !== seq) return;
    state.detail = d;
    paintDetail(container);
  }

  async function reloadDetail(container) {
    const my = ++seq;
    let d;
    try {
      d = await api('/api/biz/settlements/' + state.sid);
    } catch (e) {
      toast(e.message || '刷新失败', 'err');
      return;
    }
    if (my !== seq) return;
    state.detail = d;
    paintDetail(container);
  }

  function tbl(headers, bodyHtml, emptyText) {
    if (!bodyHtml) return `<div class="empty" style="padding:22px 10px"><div class="empty-text" style="margin-bottom:0">${esc(emptyText || '暂无数据')}</div></div>`;
    return `<div class="table-wrap" style="border:1px solid var(--line);border-radius:11px"><table class="tbl"><thead><tr>${headers}</tr></thead><tbody>${bodyHtml}</tbody></table></div>`;
  }
  function section(title, sub, actions, body) {
    return (
      `<div class="card"><div class="card-head"><div><div class="card-title"><span class="dot"></span>${title}</div>` +
      `<div class="card-sub">${sub}</div></div><div class="page-actions">${actions}</div></div>` +
      `<div class="card-body">${body}</div></div>`
    );
  }
  function statCard(cls, label, value, sub, valCls) {
    return `<div class="stat-card ${cls}"><div class="label">${label}</div><div class="value ${valCls || ''}"><small>¥</small>${fmtNum(value)}</div><div class="sub">${sub}</div></div>`;
  }

  function paintDetail(container) {
    const d = state.detail;
    const st = d.settlement;
    const s = d.summary;
    const counts = s.counts || {};
    const suppliers = (s.suppliers || []).map((x) => x.name);
    const canAdd = App.canAdd('biz_settlement');
    const canEdit = App.canEdit('biz_settlement');
    const canDelete = App.canDelete('biz_settlement');
    const childOps = (kind, id) => {
      const btns = (canEdit ? `<button class="btn link" type="button" data-edit-${kind}="${id}">编辑</button>` : '') +
        (canDelete ? `<button class="btn link danger" type="button" data-del-${kind}="${id}">删除</button>` : '');
      return `<td class="ops">${btns || '<span class="muted small">—</span>'}</td>`;
    };

    const head =
      `<div class="page-head">` +
      `<div><div class="page-title"><span class="num-tag">业务部</span>${esc(st.project_code)}` +
      `<span class="biz-title-name">${esc(st.project_name || '')}</span></div>` +
      `<div class="page-desc">合作项目结算台账 · 仅本项目独立数据${st.remark ? ' · 备注：' + esc(st.remark) : ''}</div></div>` +
      `<div class="page-actions">` +
      `<button class="btn ghost" type="button" data-act="back">${ico('arrow')}返回列表</button>` +
      (canEdit ? `<button class="btn soft" type="button" data-act="edit-remark">${ico('edit')}编辑备注</button>` : '') +
      `<button class="btn gold" type="button" data-act="export">${ico('download')}导出本项目</button>` +
      (canDelete ? `<button class="btn danger" type="button" data-act="del-project">${ico('trash')}删除项目</button>` : '') +
      `</div></div>`;

    const stats =
      `<div class="stat-row">` +
      statCard('income', '开票信息含税金额', s.invoice_total, `${counts.invoices || 0} 张开票`) +
      statCard('', '开票税额合计', s.invoice_tax_total, `预缴税款合计 ¥${fmtNum(s.prepay_total)}`) +
      statCard('expense', '成本发票含税金额', s.cost_total, `${counts.cost_invoices || 0} 张成本票`) +
      statCard('', '成本发票税额合计', s.cost_tax_total, '专票税额，普票记 “-” 不计入') +
      statCard('net', '进项税差额', s.input_tax_diff, '开票税额 − 预缴 − 成本税额', Number(s.input_tax_diff) > 0.005 ? 'diff-pos' : '') +
      statCard('net', '成本票差额', s.cost_diff, '开票含税 − 成本含税', Number(s.cost_diff) > 0.005 ? 'diff-pos' : '') +
      statCard('income', '回款合计', s.receipt_total, `${counts.receipts || 0} 笔回款`) +
      statCard('expense', '支付合计', s.payment_total, `${counts.payments || 0} 笔支付`) +
      statCard('balance', '收费情况合计', s.fee_total, `${counts.fees || 0} 笔收费`) +
      statCard('', '发票剩余金额合计', s.invoice_remaining_total, '按成本票销售单位累计剩余') +
      statCard('', '库存金额（当前）', s.stock_remaining, '首次=回款金额−首笔支付') +
      `</div>` +
      noticeHtml('info',
        `计算口径：<b>进项税差额</b> = 开票税额合计 − 预缴税款税额合计 − 成本发票税额合计（成本发票为增值税普通发票时税额记 “-”，不计入成本税额合计）；` +
        `<b>成本票差额</b> = 开票信息含税金额 − 成本发票含税金额；<b>发票剩余金额</b>按成本票销售单位分别累计：首次 = 该单位成本票含税合计 − 本次支付，之后 = 上次剩余 − 本次支付；` +
        `<b>库存金额</b>：首次 = 回款金额 − 本次支付，之后 = 上次库存金额 − 本次支付。`
      );

    // 1. 开票信息
    const invRows = (d.invoices || []).map((r) =>
      `<tr><td class="num dim">${r.seq}</td><td class="mono nowrap">${esc(r.date)}</td>` +
      `<td class="mono">${esc(r.invoice_no) || '<span class="muted">—</span>'}</td>` +
      `<td class="wrap">${esc(r.buyer) || '<span class="muted">—</span>'}</td>` +
      `<td class="small wrap">${esc(r.content) || '—'}</td>` +
      `<td class="num">${fmtNum(r.amount)}</td><td class="nowrap">${rateText(r.tax_rate)}</td>` +
      `<td class="num">${fmtNum(r.tax_amount)}</td><td class="num">${fmtNum(r.prepay_tax)}</td>` +
      `<td class="small muted">${esc(r.remark) || '—'}</td>` +
      childOps('inv', r.id) + `</tr>`
    ).join('');
    const invCard = section('开票信息统计',
      `共 ${counts.invoices || 0} 张 · 含税金额合计 ¥${fmtNum(s.invoice_total)} · 税额合计 ¥${fmtNum(s.invoice_tax_total)} · 预缴合计 ¥${fmtNum(s.prepay_total)}`,
      canAdd
        ? `<button class="btn soft sm" type="button" data-act="recog-inv">${ico('upload')}识别发票导入</button>` +
          `<button class="btn primary sm" type="button" data-act="new-inv">${ico('plus')}新增开票</button>`
        : '',
      tbl(`<th class="w-idx">序号</th><th>开票时间</th><th>发票号码</th><th>购买方</th><th>开票内容</th><th class="num">含税金额</th><th>税率</th><th class="num">税额</th><th class="num">预缴税款</th><th>备注</th><th class="right">操作</th>`,
        invRows, '还没有开票信息，可手动新增或识别发票导入')
    );

    // 2. 回款信息
    const recRows = (d.receipts || []).map((r) =>
      `<tr><td class="num dim">${r.seq}</td><td class="mono nowrap">${esc(r.date)}</td><td class="num">${fmtNum(r.amount)}</td>` +
      `<td class="small muted">${r.flow_id ? '<span class="badge outline" title="由流水表搜索添加">流水</span> ' : ''}${esc(r.remark) || '—'}</td>` +
      childOps('rec', r.id) + `</tr>`
    ).join('');
    const recCard = section('回款信息',
      `共 ${counts.receipts || 0} 笔 · 回款金额合计 ¥${fmtNum(s.receipt_total)}`,
      canAdd
        ? `<button class="btn soft sm" type="button" data-act="rec-flow">${ico('search')}搜索流水添加</button>` +
          `<button class="btn primary sm" type="button" data-act="new-rec">${ico('plus')}新增回款</button>`
        : '',
      tbl(`<th class="w-idx">序号</th><th>到账时间</th><th class="num">回款金额</th><th>备注</th><th class="right">操作</th>`, recRows, '还没有回款记录，点击“新增回款”手动录入，或点击“搜索流水添加”从流水表勾选收入流水')
    );

    // 3. 成本发票明细
    const costRows = (d.cost_invoices || []).map((r) =>
      `<tr><td class="num dim">${r.seq}</td><td class="mono nowrap">${esc(r.date)}</td>` +
      `<td class="wrap">${esc(r.supplier)}</td>` +
      `<td><span class="badge ${r.kind === '普' ? 'neutral' : 'blue'}">${esc(r.kind)}票</span></td>` +
      `<td class="mono">${esc(r.invoice_no) || '<span class="muted">—</span>'}</td>` +
      `<td class="wrap">${esc(r.buyer) || '<span class="muted">—</span>'}</td>` +
      `<td class="small wrap">${esc(r.content) || '—'}</td>` +
      `<td class="nowrap">${rateText(r.tax_rate)}</td>` +
      `<td class="num">${r.kind === '普' ? '<span class="num-zero" title="增值税普通发票税额记为 -，不计入成本发票税额合计">-</span>' : fmtNum(r.tax_amount)}</td>` +
      `<td class="num">${fmtNum(r.amount_total)}</td>` +
      `<td class="small muted">${esc(r.remark) || '—'}</td>` +
      childOps('cost', r.id) + `</tr>`
    ).join('');
    const costCard = section('成本发票明细',
      `共 ${counts.cost_invoices || 0} 张 · 含税金额合计 ¥${fmtNum(s.cost_total)} · 可抵扣税额合计（专票）¥${fmtNum(s.cost_tax_total)}`,
      canAdd
        ? `<button class="btn soft sm" type="button" data-act="recog-cost">${ico('upload')}识别发票导入</button>` +
          `<button class="btn primary sm" type="button" data-act="new-cost">${ico('plus')}新增成本票</button>`
        : '',
      tbl(`<th class="w-idx">序号</th><th>开票时间</th><th>销售单位</th><th>发票种类</th><th>发票号码</th><th>购买方</th><th>开票内容</th><th>税率</th><th class="num">税额</th><th class="num">含税金额</th><th>备注</th><th class="right">操作</th>`,
        costRows, '还没有成本发票，可手动新增或识别发票导入')
    );

    // 4. 支付明细
    const payRows = (d.payments || []).map((r) => {
      let linkCell = '<span class="muted small">—</span>';
      if (r.linked_supplier) {
        linkCell = `<span class="badge gold">关联：${esc(r.linked_supplier)}</span>` +
          (r.supplier_matched ? '' : ` <span class="badge red">未匹配成本票</span>`);
      }
      return (
        `<tr><td class="num dim">${r.seq}</td><td class="mono nowrap">${esc(r.date)}</td>` +
        `<td class="wrap">${esc(r.payee)}</td><td>${linkCell}</td>` +
        `<td class="num">${fmtNum(r.amount)}</td><td class="num">${fmtNum(r.invoice_remaining)}</td>` +
        `<td class="num">${fmtNum(r.stock_remaining)}</td>` +
        `<td class="small muted">${r.flow_id ? '<span class="badge outline" title="由流水表搜索添加">流水</span> ' : ''}${esc(r.remark) || '—'}</td>` +
        childOps('pay', r.id) + `</tr>`
      );
    }).join('');
    const payCard = section('支付明细',
      `共 ${counts.payments || 0} 笔 · 支付金额合计 ¥${fmtNum(s.payment_total)} · 当前发票剩余合计 ¥${fmtNum(s.invoice_remaining_total)} · 当前库存金额 ¥${fmtNum(s.stock_remaining)}`,
      canAdd
        ? `<button class="btn soft sm" type="button" data-act="pay-flow">${ico('search')}搜索流水添加</button>` +
          `<button class="btn primary sm" type="button" data-act="new-pay">${ico('plus')}新增支付</button>`
        : '',
      tbl(`<th class="w-idx">序号</th><th>支付时间</th><th>收款公司名称</th><th>关联成本发票销售单位（说明）</th><th class="num">支付金额</th><th class="num">发票剩余金额</th><th class="num">库存金额</th><th>备注</th><th class="right">操作</th>`,
        payRows, '还没有支付记录，点击“新增支付”手动录入，或点击“搜索流水添加”从流水表勾选支出流水；收款单位为该项目成本票销售单位以外的单位时，请勾选关联对应的成本发票销售单位')
    );

    // 5. 收费情况明细
    const feeRows = (d.fees || []).map((r) =>
      `<tr><td class="num dim">${r.seq}</td><td class="mono nowrap">${esc(r.date)}</td>` +
      `<td class="num">${fmtNum(r.management_fee)}</td><td class="num">${fmtNum(r.tax_fee)}</td>` +
      `<td class="num">${fmtNum(r.other_fee)}</td><td class="num strong">${fmtNum(r.total)}</td>` +
      `<td class="small muted">${r.flow_id ? '<span class="badge outline" title="由流水表搜索添加">流水</span> ' : ''}${esc(r.remark) || '—'}</td>` +
      childOps('fee', r.id) + `</tr>`
    ).join('');
    const feeCard = section('收费情况明细',
      `共 ${counts.fees || 0} 笔 · 收费合计 ¥${fmtNum(s.fee_total)}`,
      canAdd
        ? `<button class="btn soft sm" type="button" data-act="fee-flow">${ico('search')}搜索流水添加</button>` +
          `<button class="btn primary sm" type="button" data-act="new-fee">${ico('plus')}新增收费</button>`
        : '',
      tbl(`<th class="w-idx">序号</th><th>时间</th><th class="num">管理费</th><th class="num">税金</th><th class="num">其它</th><th class="num">合计</th><th>备注</th><th class="right">操作</th>`,
        feeRows, '还没有收费记录，点击“新增收费”手动录入，或点击“搜索流水添加”从流水表勾选收入流水（支持跨公司流水）')
    );

    container.innerHTML = head + stats + invCard + recCard + costCard + payCard + feeCard;

    // -------------------- 事件绑定
    container.querySelector('[data-act="back"]').addEventListener('click', () => {
      state.sid = 0;
      state.detail = null;
      loadList(container);
    });
    const bindAct = (name, fn) => {
      const b = container.querySelector(`[data-act="${name}"]`);
      if (b) b.addEventListener('click', fn);
    };
    bindAct('edit-remark', () => {
      formModal({
        title: '编辑项目备注', size: 'md',
        html: `<div class="field"><label>备注</label><input class="input" name="remark" value="${esc(st.remark || '')}" maxlength="300" placeholder="项目备注信息，可留空"></div>`,
        submitText: '保存备注',
        onSubmit: async (m) => {
          await api('/api/biz/settlements/' + state.sid, { method: 'PUT', body: { remark: fieldVal(m.el, 'remark') } });
          toast('备注已更新', 'ok');
          await reloadDetail(container);
        },
      });
    });
    container.querySelector('[data-act="export"]').addEventListener('click', () => {
      App.download('/api/export/biz/settlements' + qs({ company_id: App.state.companyId, id: state.sid }))
        .catch((e) => toast(e.message || '导出失败', 'err'));
    });
    bindAct('del-project', () => deleteProject(container, st, true));

    bindAct('new-inv', () => openInvoiceModal(container, null));
    bindAct('recog-inv', () => openRecognize(container, 'out'));
    bindAct('new-rec', () => openReceiptModal(container, null));
    bindAct('rec-flow', () => openFlowAdd(container, 'receipt'));
    bindAct('new-cost', () => openCostModal(container, null));
    bindAct('recog-cost', () => openRecognize(container, 'in'));
    bindAct('new-pay', () => openPaymentModal(container, null, suppliers));
    bindAct('pay-flow', () => openFlowAdd(container, 'payment'));
    bindAct('fee-flow', () => openFlowAdd(container, 'fee'));
    bindAct('new-fee', () => openFeeModal(container, null));

    const delChild = (headers) => doubleConfirmDelete(Object.assign({
      onConfirm: async () => {
        await api(headers.url, { method: 'DELETE' });
        toast('记录已删除', 'ok');
      },
    }, headers.opts)).then((ok) => { if (ok) reloadDetail(container); });

    container.querySelectorAll('[data-edit-inv]').forEach((b) => b.addEventListener('click', () => {
      const r = (d.invoices || []).find((x) => x.id === Number(b.dataset.editInv));
      if (r) openInvoiceModal(container, r);
    }));
    container.querySelectorAll('[data-del-inv]').forEach((b) => b.addEventListener('click', () => {
      const r = (d.invoices || []).find((x) => x.id === Number(b.dataset.delInv));
      if (r) delChild({ url: '/api/biz/invoices/' + r.id, opts: { title: '删除开票信息', text: '确定删除以下开票信息记录吗？', box: `${esc(r.date)} · 发票号码 ${esc(r.invoice_no || '—')} · 含税金额 ¥${fmtNum(r.amount)}` } });
    }));
    container.querySelectorAll('[data-edit-rec]').forEach((b) => b.addEventListener('click', () => {
      const r = (d.receipts || []).find((x) => x.id === Number(b.dataset.editRec));
      if (r) openReceiptModal(container, r);
    }));
    container.querySelectorAll('[data-del-rec]').forEach((b) => b.addEventListener('click', () => {
      const r = (d.receipts || []).find((x) => x.id === Number(b.dataset.delRec));
      if (r) delChild({ url: '/api/biz/receipts/' + r.id, opts: { title: '删除回款信息', text: '确定删除以下回款记录吗？', box: `${esc(r.date)} · 回款金额 ¥${fmtNum(r.amount)}` } });
    }));
    container.querySelectorAll('[data-edit-cost]').forEach((b) => b.addEventListener('click', () => {
      const r = (d.cost_invoices || []).find((x) => x.id === Number(b.dataset.editCost));
      if (r) openCostModal(container, r, suppliers);
    }));
    container.querySelectorAll('[data-del-cost]').forEach((b) => b.addEventListener('click', () => {
      const r = (d.cost_invoices || []).find((x) => x.id === Number(b.dataset.delCost));
      if (r) delChild({ url: '/api/biz/cost-invoices/' + r.id, opts: { title: '删除成本发票', text: '确定删除以下成本发票记录吗？', box: `${esc(r.date)} · ${esc(r.supplier)} · ${esc(r.kind)}票 · 含税金额 ¥${fmtNum(r.amount_total)}` } });
    }));
    container.querySelectorAll('[data-edit-pay]').forEach((b) => b.addEventListener('click', () => {
      const r = (d.payments || []).find((x) => x.id === Number(b.dataset.editPay));
      if (r) openPaymentModal(container, r, suppliers);
    }));
    container.querySelectorAll('[data-del-pay]').forEach((b) => b.addEventListener('click', () => {
      const r = (d.payments || []).find((x) => x.id === Number(b.dataset.delPay));
      if (r) delChild({ url: '/api/biz/payments/' + r.id, opts: { title: '删除支付记录', text: '确定删除以下支付记录吗？', box: `${esc(r.date)} · 收款单位 ${esc(r.payee)} · 支付金额 ¥${fmtNum(r.amount)}` } });
    }));
    container.querySelectorAll('[data-edit-fee]').forEach((b) => b.addEventListener('click', () => {
      const r = (d.fees || []).find((x) => x.id === Number(b.dataset.editFee));
      if (r) openFeeModal(container, r);
    }));
    container.querySelectorAll('[data-del-fee]').forEach((b) => b.addEventListener('click', () => {
      const r = (d.fees || []).find((x) => x.id === Number(b.dataset.delFee));
      if (r) delChild({ url: '/api/biz/fees/' + r.id, opts: { title: '删除收费记录', text: '确定删除以下收费记录吗？', box: `${esc(r.date)} · 合计 ¥${fmtNum(r.total)}` } });
    }));
  }

  // ============================================================ 表单：开票信息
  function openInvoiceModal(container, rec) {
    const isEdit = !!rec;
    const d = rec || { date: todayStr(), amount: '', tax_rate: 0.09, tax_amount: '', prepay_tax: '', invoice_no: '', buyer: '', content: '', remark: '' };
    formModal({
      title: isEdit ? '编辑开票信息' : '新增开票信息', size: 'lg',
      html:
        `<div class="form-grid">` +
        `<div class="field"><label class="req">开票时间</label><input class="input" type="date" name="date" value="${esc(d.date || todayStr())}"></div>` +
        numInput('开票含税金额（元）', 'amount', d.amount == null ? '' : d.amount, '') +
        `<div class="field"><label>税率</label><input class="input" name="tax_rate" value="${esc(isEdit ? rateInput(d.tax_rate) : '9%')}" placeholder="如 9% 或 0.09"></div>` +
        `<div class="field"><label>发票号码</label><input class="input mono" name="invoice_no" value="${esc(d.invoice_no || '')}" maxlength="40"></div>` +
        `<div class="field"><label>购买方</label><input class="input" name="buyer" value="${esc(d.buyer || '')}" maxlength="200"></div>` +
        `<div class="field"><label>开票内容</label><input class="input" name="content" value="${esc(d.content || '')}" maxlength="200"></div>` +
        numInput('税额（留空自动计算）', 'tax_amount', isEdit ? d.tax_amount : '', 'placeholder="金额 / (1+税率) × 税率"') +
        numInput('预缴税款（留空自动按 2%）', 'prepay_tax', isEdit ? d.prepay_tax : '', 'placeholder="金额 / (1+税率) × 2%"') +
        `<div class="field span-2"><label>备注</label><input class="input" name="remark" value="${esc(d.remark || '')}" maxlength="200"></div>` +
        `</div>` +
        `<div class="hint" style="margin-top:10px">税额与预缴税款留空时由系统自动计算：税额 = 含税金额 ÷ (1+税率) × 税率；预缴税款 = 含税金额 ÷ (1+税率) × 2%。开票信息仅用于本项目结算台账。</div>`,
      submitText: isEdit ? '保存修改' : '保存开票信息',
      onSubmit: async (m) => {
        const date = fieldVal(m.el, 'date');
        const amount = fieldVal(m.el, 'amount');
        if (!date) throw new Error('请选择开票时间');
        if (amount === '') throw new Error('请填写开票含税金额');
        const payload = {
          date, amount: Number(amount),
          tax_rate: fieldVal(m.el, 'tax_rate'),
          tax_amount: fieldVal(m.el, 'tax_amount'),
          prepay_tax: fieldVal(m.el, 'prepay_tax'),
          invoice_no: fieldVal(m.el, 'invoice_no'),
          buyer: fieldVal(m.el, 'buyer'),
          content: fieldVal(m.el, 'content'),
          remark: fieldVal(m.el, 'remark'),
        };
        if (isEdit) await api('/api/biz/invoices/' + rec.id, { method: 'PUT', body: payload });
        else await api('/api/biz/settlements/' + state.sid + '/invoices', { method: 'POST', body: payload });
        toast(isEdit ? '开票信息已更新' : '开票信息已新增', 'ok');
        await reloadDetail(container);
      },
    });
  }

  // ============================================================ 表单：回款信息
  function openReceiptModal(container, rec) {
    const isEdit = !!rec;
    const d = rec || { date: todayStr(), amount: '', remark: '' };
    formModal({
      title: isEdit ? '编辑回款信息' : '新增回款信息', size: 'sm',
      html:
        `<div class="form-grid">` +
        `<div class="field"><label class="req">到账时间</label><input class="input" type="date" name="date" value="${esc(d.date || todayStr())}"></div>` +
        numInput('回款金额（元）', 'amount', d.amount == null ? '' : d.amount, '') +
        `<div class="field span-2"><label>备注</label><input class="input" name="remark" value="${esc(d.remark || '')}" maxlength="200"></div>` +
        `</div>`,
      submitText: isEdit ? '保存修改' : '保存回款',
      onSubmit: async (m) => {
        const date = fieldVal(m.el, 'date');
        const amount = fieldVal(m.el, 'amount');
        if (!date) throw new Error('请选择到账时间');
        if (amount === '' || Number(amount) <= 0) throw new Error('请填写大于 0 的回款金额');
        const payload = { date, amount: Number(amount), remark: fieldVal(m.el, 'remark') };
        if (isEdit) await api('/api/biz/receipts/' + rec.id, { method: 'PUT', body: payload });
        else await api('/api/biz/settlements/' + state.sid + '/receipts', { method: 'POST', body: payload });
        toast(isEdit ? '回款信息已更新' : '回款信息已新增', 'ok');
        await reloadDetail(container);
      },
    });
  }

  // ============================================================ 表单：成本发票
  function openCostModal(container, rec, suppliers) {
    const isEdit = !!rec;
    const d = rec || { date: todayStr(), supplier: '', kind: '专', tax_rate: 0.13, amount_total: '', tax_amount: '', invoice_no: '', buyer: '', content: '', remark: '' };
    const supList = suppliers || ((state.detail && state.detail.summary && state.detail.summary.suppliers) || []).map((x) => x.name);
    const dlId = 'dl-cost-sup';
    formModal({
      title: isEdit ? '编辑成本发票' : '新增成本发票', size: 'lg',
      html:
        `<div class="form-grid">` +
        `<div class="field"><label class="req">开票时间</label><input class="input" type="date" name="date" value="${esc(d.date || todayStr())}"></div>` +
        `<div class="field"><label class="req">销售单位（开票方）</label><input class="input" name="supplier" list="${dlId}" value="${esc(d.supplier || '')}" maxlength="200" autocomplete="off">` +
        `<datalist id="${dlId}">${supList.map((n) => `<option value="${esc(n)}"></option>`).join('')}</datalist></div>` +
        `<div class="field"><label class="req">发票种类</label><select class="select" name="kind">` +
        `<option value="专" ${d.kind !== '普' ? 'selected' : ''}>增值税专用发票（专票）</option>` +
        `<option value="普" ${d.kind === '普' ? 'selected' : ''}>增值税普通发票（普票）</option></select></div>` +
        `<div class="field"><label>税率</label><input class="input" name="tax_rate" value="${esc(isEdit ? rateInput(d.tax_rate) : '13%')}" placeholder="如 13% / 9% / 0.13"></div>` +
        numInput('价税合计（含税金额）', 'amount_total', d.amount_total == null ? '' : d.amount_total, '') +
        `<div class="field" id="cost-tax-field"><label>税额</label><input class="input" type="number" step="0.01" name="tax_amount" value="${d.kind === '普' ? '' : (d.tax_amount == null ? '' : esc(d.tax_amount))}" placeholder="留空自动：金额/(1+税率)×税率"></div>` +
        `<div class="field"><label>发票号码</label><input class="input mono" name="invoice_no" value="${esc(d.invoice_no || '')}" maxlength="40"></div>` +
        `<div class="field"><label>购买方</label><input class="input" name="buyer" value="${esc(d.buyer || '')}" maxlength="200"></div>` +
        `<div class="field"><label>开票内容</label><input class="input" name="content" value="${esc(d.content || '')}" maxlength="200"></div>` +
        `<div class="field"><label>备注</label><input class="input" name="remark" value="${esc(d.remark || '')}" maxlength="200"></div>` +
        `</div>` +
        `<div class="notice warn" style="margin-top:12px;margin-bottom:0" id="cost-putong-note" ${d.kind === '普' ? '' : 'hidden'}>${ico('alert')}<div>增值税普通发票的税额记为 “-”，不计算到成本发票税额合计中（进项税差额不减普票税额）。</div></div>`,
      submitText: isEdit ? '保存修改' : '保存成本发票',
      onMount: (el) => {
        const kindSel = el.querySelector('[name="kind"]');
        const taxField = el.querySelector('#cost-tax-field');
        const note = el.querySelector('#cost-putong-note');
        const taxInput = el.querySelector('[name="tax_amount"]');
        const sync = () => {
          const isP = kindSel.value === '普';
          note.hidden = !isP;
          taxInput.disabled = isP;
          if (isP) taxInput.value = '';
          taxField.style.opacity = isP ? '.55' : '1';
        };
        kindSel.addEventListener('change', sync);
        sync();
      },
      onSubmit: async (m) => {
        const date = fieldVal(m.el, 'date');
        const supplier = fieldVal(m.el, 'supplier');
        const amount = fieldVal(m.el, 'amount_total');
        const kind = fieldVal(m.el, 'kind') || '专';
        if (!date) throw new Error('请选择开票时间');
        if (!supplier) throw new Error('请填写销售单位（开票方）');
        if (amount === '') throw new Error('请填写价税合计（含税金额）');
        const payload = {
          date, supplier, kind,
          tax_rate: fieldVal(m.el, 'tax_rate'),
          amount_total: Number(amount),
          tax_amount: kind === '普' ? '' : fieldVal(m.el, 'tax_amount'),
          invoice_no: fieldVal(m.el, 'invoice_no'),
          buyer: fieldVal(m.el, 'buyer'),
          content: fieldVal(m.el, 'content'),
          remark: fieldVal(m.el, 'remark'),
        };
        if (isEdit) await api('/api/biz/cost-invoices/' + rec.id, { method: 'PUT', body: payload });
        else await api('/api/biz/settlements/' + state.sid + '/cost-invoices', { method: 'POST', body: payload });
        toast(isEdit ? '成本发票已更新' : '成本发票已新增', 'ok');
        await reloadDetail(container);
      },
    });
  }

  // ============================================================ 表单：支付明细
  function openPaymentModal(container, rec, suppliers) {
    const isEdit = !!rec;
    const d = rec || { date: todayStr(), payee: '', linked_supplier: '', amount: '', remark: '' };
    const hasLink = !!d.linked_supplier;
    let sups = (suppliers || []).slice();
    if (hasLink && sups.indexOf(d.linked_supplier) < 0) sups.push(d.linked_supplier);
    const options = sups.map((n) => `<option value="${esc(n)}" ${d.linked_supplier === n ? 'selected' : ''}>${esc(n)}</option>`).join('');
    formModal({
      title: isEdit ? '编辑支付记录' : '新增支付记录', size: 'lg',
      html:
        `<div class="form-grid">` +
        `<div class="field"><label class="req">支付时间</label><input class="input" type="date" name="date" value="${esc(d.date || todayStr())}"></div>` +
        numInput('支付金额（元）', 'amount', d.amount == null ? '' : d.amount, '') +
        `<div class="field span-2"><label class="req">收款公司名称</label><input class="input" name="payee" list="dl-pay-sup" value="${esc(d.payee || '')}" maxlength="200" autocomplete="off" placeholder="可选择该项目的成本发票销售单位，也可手动输入其他收款单位">` +
        `<datalist id="dl-pay-sup">${sups.map((n) => `<option value="${esc(n)}"></option>`).join('')}</datalist>` +
        `<div class="hint">输入时可从该项目已录入的成本发票销售单位中选择，或直接手动输入收款单位名称。</div></div>` +
        `<div class="field span-2"><label class="check-line"><input type="checkbox" name="need_link" ${hasLink ? 'checked' : ''}> 收款单位与成本发票销售单位不一致（在说明栏勾选关联的成本发票销售单位）</label></div>` +
        `<div class="field span-2" id="pay-link-box" ${hasLink ? '' : 'hidden'}><label class="req">关联成本发票销售单位</label><select class="select" name="linked_supplier">` +
        `<option value="">请选择关联的成本发票销售单位</option>${options}</select>` +
        `<div class="hint">勾选关联后，本笔支付按所选销售单位累计冲减“发票剩余金额”，收款单位名称可与销售单位不同。</div></div>` +
        `<div class="field span-2"><label>说明 / 备注</label><input class="input" name="remark" value="${esc(d.remark || '')}" maxlength="200"></div>` +
        `</div>` +
        noticeHtml('info', '发票剩余金额：该销售单位首次 = 该单位成本发票含税金额合计 − 本次支付，之后 = 上次剩余金额 − 本次支付；库存金额：首次 = 回款金额 − 本次支付，之后 = 上次库存金额 − 本次支付。'),
      submitText: isEdit ? '保存修改' : '保存支付',
      onMount: (el) => {
        const chk = el.querySelector('[name="need_link"]');
        const box = el.querySelector('#pay-link-box');
        chk.addEventListener('change', () => { box.hidden = !chk.checked; });
      },
      onSubmit: async (m) => {
        const date = fieldVal(m.el, 'date');
        const payee = fieldVal(m.el, 'payee');
        const amount = fieldVal(m.el, 'amount');
        const need = m.el.querySelector('[name="need_link"]').checked;
        const linked = need ? fieldVal(m.el, 'linked_supplier') : '';
        if (!date) throw new Error('请选择支付时间');
        if (!payee) throw new Error('请填写收款公司名称');
        if (amount === '' || Number(amount) <= 0) throw new Error('请填写大于 0 的支付金额');
        if (need && !linked) throw new Error('请选择要关联的成本发票销售单位');
        const payload = { date, payee, amount: Number(amount), linked_supplier: linked, remark: fieldVal(m.el, 'remark') };
        if (isEdit) await api('/api/biz/payments/' + rec.id, { method: 'PUT', body: payload });
        else await api('/api/biz/settlements/' + state.sid + '/payments', { method: 'POST', body: payload });
        toast(isEdit ? '支付记录已更新' : '支付记录已新增', 'ok');
        await reloadDetail(container);
      },
    });
  }

  // ============================================================ 表单：收费情况
  function openFeeModal(container, rec) {
    const isEdit = !!rec;
    const d = rec || { date: todayStr(), management_fee: '', tax_fee: '', other_fee: '', remark: '' };
    formModal({
      title: isEdit ? '编辑收费记录' : '新增收费记录', size: 'md',
      html:
        `<div class="form-grid">` +
        `<div class="field"><label class="req">时间</label><input class="input" type="date" name="date" value="${esc(d.date || todayStr())}"></div>` +
        numInput('管理费', 'management_fee', d.management_fee == null ? '' : d.management_fee, '') +
        numInput('税金', 'tax_fee', d.tax_fee == null ? '' : d.tax_fee, '') +
        numInput('其它', 'other_fee', d.other_fee == null ? '' : d.other_fee, '') +
        `<div class="field span-2"><label>备注</label><input class="input" name="remark" value="${esc(d.remark || '')}" maxlength="200"></div>` +
        `</div>` +
        `<div class="hint" style="margin-top:10px">合计 = 管理费 + 税金 + 其它，由系统自动汇总。</div>`,
      submitText: isEdit ? '保存修改' : '保存收费',
      onSubmit: async (m) => {
        const date = fieldVal(m.el, 'date');
        if (!date) throw new Error('请选择时间');
        const payload = {
          date,
          management_fee: Number(fieldVal(m.el, 'management_fee') || 0),
          tax_fee: Number(fieldVal(m.el, 'tax_fee') || 0),
          other_fee: Number(fieldVal(m.el, 'other_fee') || 0),
          remark: fieldVal(m.el, 'remark'),
        };
        if (isEdit) await api('/api/biz/fees/' + rec.id, { method: 'PUT', body: payload });
        else await api('/api/biz/settlements/' + state.sid + '/fees', { method: 'POST', body: payload });
        toast(isEdit ? '收费记录已更新' : '收费记录已新增', 'ok');
        await reloadDetail(container);
      },
    });
  }

  // ============================================================ 搜索流水添加（回款 / 支付 / 收费情况）
  function openFlowAdd(container, kind) {
    const isFee = kind === 'fee';
    const isRec = kind === 'receipt';
    const isIncome = isRec || isFee;
    const label = isFee ? '收费情况' : (isRec ? '回款信息' : '支付明细');
    const moneyLabel = isIncome ? '收入金额' : '支出金额';
    const defScope = isFee ? 'all' : 'own';
    let rows = [];
    let picked = new Set();
    const others = (App.state.companies || []).filter((c) => c.id !== App.state.companyId);
    const scopeOpts =
      `<option value="own" ${defScope === 'own' ? 'selected' : ''}>仅本公司（${esc(App.companyName())}）</option>` +
      `<option value="all" ${defScope === 'all' ? 'selected' : ''}>全部公司账户${isFee ? '（含跨公司流水）' : ''}</option>` +
      others.map((c) => `<option value="${c.id}">指定公司：${esc(c.name)}</option>`).join('');
    const intro = isFee
      ? `从流水表搜索<b>收入流水</b>，勾选后添加到本项目收费情况（<b>时间=流水日期、管理费=收入金额、税金与其它为 0</b>，备注自动记录流水交易方与明细）；<b>支持跨公司流水</b>（可选择其他公司的收入流水录入），已添加过的流水不会重复添加。流水表里没有对应记录时，仍可用原有的<b>“新增收费”</b>手动录入。`
      : `从流水表搜索<b>${isRec ? '收入流水' : '支出流水'}</b>，勾选后添加到本项目${label}（${isRec ? '到账时间=流水日期、回款金额=收入金额' : '支付时间=流水日期、收款公司名称=交易方名称、支付金额=支出金额'}，备注自动记录流水交易方与明细）；已添加过的流水不会重复添加。流水表里没有对应记录时，仍可用原有的<b>“${isRec ? '新增回款' : '新增支付'}”</b>手动录入。`;
    const m = openModal({
      title: `搜索流水添加 · ${label}`,
      size: 'xxl',
      html:
        `<div class="notice info" style="margin-bottom:12px">${ico('info')}<div>${intro}</div></div>` +
        `<div class="toolbar" style="margin-bottom:10px">` +
        `<div class="field"><label>开始日期</label><input class="input" type="date" data-fl="df" style="width:148px"></div>` +
        `<div class="field"><label>结束日期</label><input class="input" type="date" data-fl="dt" style="width:148px"></div>` +
        `<div class="field"><label>账户范围</label><select class="select" data-fl="scope" style="width:220px">${scopeOpts}</select></div>` +
        `<div class="field grow"><label>关键字</label><input class="input" data-fl="q" placeholder="交易方名称 / 明细 / 类型，回车查询"></div>` +
        `<div class="field"><label>金额≥</label><input class="input" type="number" step="0.01" data-fl="min" style="width:104px" placeholder="最小"></div>` +
        `<div class="field"><label>金额≤</label><input class="input" type="number" step="0.01" data-fl="max" style="width:104px" placeholder="最大"></div>` +
        `<button class="btn soft" type="button" data-fl-search>${ico('search')}查询流水</button>` +
        `</div>` +
        `<div class="row between mb-8"><div class="small muted">已选 <b data-fl-count style="color:var(--brand)">0</b> 笔流水</div><div class="small muted">${isIncome ? '仅显示收入流水' : '仅显示支出流水'} · 每笔标明所属公司与银行账户${isFee ? ' · 支持跨公司' : ''}</div></div>` +
        `<div data-fl-list>${loadingHtml('正在查询流水…')}</div>`,
      foot:
        `<button class="btn" type="button" data-close>取消</button>` +
        `<button class="btn primary" type="button" data-fl-add>${ico('plus')}添加所选流水</button>`,
    });

    function selectedIds() {
      return rows.filter((r) => picked.has(r.id) && !r.linked_other && !r.linked_this).map((r) => r.id);
    }
    function updateCount() {
      const el = m.body.querySelector('[data-fl-count]');
      if (el) el.textContent = String(selectedIds().length);
    }
    function statusCell(r) {
      const cross = r.is_cross_company
        ? '<span class="badge gold" title="该流水属于其他公司的银行账户">跨公司</span> '
        : '';
      if (r.linked_this) return cross + '<span class="badge green">已添加至本项目</span>';
      if (r.linked_other) return cross + `<span class="badge gold" title="已添加到：${esc(r.linked_settlement || '')}">已添加至其他结算项目</span>`;
      if (r.is_cross_company && !isFee) return cross + '<span class="badge red" title="回款信息 / 支付明细仅可添加本公司的流水">不可添加</span>';
      return cross + '<span class="badge outline">可添加</span>';
    }
    function renderList() {
      const host = m.body.querySelector('[data-fl-list]');
      if (!rows.length) {
        host.innerHTML = emptyHtml(`没有匹配的${isIncome ? '收入' : '支出'}流水`, '可以调整关键字、日期或金额范围后重新查询。', '', 'ledger');
        updateCount();
        return;
      }
      const pg = paginate('pick-biz-flows', rows);
      host.innerHTML =
        `<div class="preview-box" style="max-height:360px;overflow:auto"><table class="tbl"><thead><tr>` +
        `<th style="width:34px"></th><th>日期</th><th>所属账户（公司）</th><th>交易方名称</th><th class="num">${moneyLabel}</th><th>明细</th><th>类型</th><th>状态</th>` +
        `</tr></thead><tbody>` +
        pg.rows.map((r) => {
          const dis = !!(r.linked_other || r.linked_this) || (r.is_cross_company && !isFee);
          const amt = isIncome ? r.income : r.expense;
          return (
            `<tr>` +
            `<td><input type="checkbox" data-fl-sel="${r.id}" ${picked.has(r.id) && !dis ? 'checked' : ''} ${dis ? 'disabled' : ''}></td>` +
            `<td class="mono nowrap">${esc(r.date)}</td>` +
            `<td class="nowrap small">${r.company_name ? `<span class="strong" style="font-weight:600">${esc(r.company_name)}</span> · ` : ''}${esc(r.account_label || '—')}</td>` +
            `<td class="wrap small">${esc(r.counterparty) || '<span class="muted">—</span>'}</td>` +
            `<td class="num">${fmtNum(amt)}</td>` +
            `<td class="wrap small muted"><div class="cell-2line" title="${esc(r.detail || '')}">${esc(r.detail) || '—'}</div></td>` +
            `<td class="nowrap">${r.type ? `<span class="badge outline">${esc(r.type)}</span>` : '<span class="num-zero">—</span>'}</td>` +
            `<td class="nowrap">${statusCell(r)}</td>` +
            `</tr>`
          );
        }).join('') + `</tbody></table></div>` + pagerHtml(pg, 'standalone');
      host.querySelectorAll('[data-fl-sel]').forEach((cb) => cb.addEventListener('change', () => {
        const id = Number(cb.dataset.flSel);
        if (cb.checked) picked.add(id); else picked.delete(id);
        updateCount();
      }));
      bindPager(host, 'pick-biz-flows', renderList);
      updateCount();
    }
    async function search() {
      const p = (k) => (m.body.querySelector(`[data-fl="${k}"]`).value || '').trim();
      const host = m.body.querySelector('[data-fl-list]');
      host.innerHTML = loadingHtml('正在查询流水…');
      try {
        const res = await api('/api/biz/settlements/' + state.sid + '/flows/search' + qs({
          kind, q: p('q'), date_from: p('df'), date_to: p('dt'),
          min_amount: p('min'), max_amount: p('max'), scope: p('scope') || defScope,
        }));
        rows = res.flows || [];
        picked = new Set();
        pagerReset('pick-biz-flows');
        renderList();
      } catch (e) {
        host.innerHTML = emptyHtml('查询失败', e.message);
      }
    }
    m.body.querySelector('[data-fl-search]').addEventListener('click', search);
    m.body.querySelector('[data-fl="scope"]').addEventListener('change', search);
    m.body.querySelectorAll('[data-fl]').forEach((inp) => inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); search(); } }));
    m.foot.querySelector('[data-fl-add]').addEventListener('click', async () => {
      const ids = selectedIds();
      if (!ids.length) { toast('请先勾选要添加的流水', 'warn'); return; }
      const addUrl = '/api/biz/settlements/' + state.sid + (
        isFee ? '/fees/from-flows' : (isRec ? '/receipts/from-flows' : '/payments/from-flows')
      );
      try {
        const res = await api(addUrl, {
          method: 'POST', body: { flow_ids: ids },
        });
        const errs = res.errors || [];
        if (errs.length) console.warn('流水添加失败项', errs);
        toast(`已添加 ${res.added || 0} 笔${res.skipped ? `，跳过已存在 ${res.skipped} 笔` : ''}${errs.length ? `，失败 ${errs.length} 笔` : ''}`, errs.length ? 'warn' : 'ok');
        m.close();
        await reloadDetail(container);
      } catch (e) { toast(e.message || '添加失败', 'err'); }
    });
    search();
  }

  // ============================================================ 发票识别（PDF / 税务局导出 Excel）
  function openRecognize(container, kind) {
    const isOut = kind === 'out';
    const base = '/api/biz/settlements/' + state.sid + (isOut ? '/invoices' : '/cost-invoices');
    let lastRes = null;

    const m = openModal({
      title: isOut ? '识别开票信息发票（销项）' : '识别成本发票（进项）',
      size: 'xl',
      html:
        dropZoneHtml('点击选择一个或多个发票 PDF / Excel，或拖到此处',
          isOut ? '支持电子发票 PDF，以及税务局导出的“全量发票查询导出结果”Excel、原有发票台账 Excel；仅保留销项（开票）方向发票'
            : '支持电子发票 PDF，以及税务局导出的“全量发票查询导出结果”Excel、原有进项台账 Excel；不做购销方向过滤，销售方为本公司或关联公司的成本票同样会识别',
          true, '.pdf,.xlsx,.xls,.csv') +
        `<div data-step style="margin-top:14px"></div>`,
      foot: `<button class="btn" type="button" data-close>取消</button>`,
    });
    const step = m.el.querySelector('[data-step]');
    const zone = m.el.querySelector('[data-dropzone]');
    const input = zone.querySelector('input[type=file]');

    function repickHtml() {
      return `<div class="row between mb-8"><div class="small muted">识别结果不满意？可重新选择文件。</div><button class="btn xs" type="button" data-repick>${ico('refresh')}重新选择文件</button></div>`;
    }

    function bindRepick() {
      const b = step.querySelector('[data-repick]');
      if (b) b.addEventListener('click', () => { lastRes = null; step.innerHTML = ''; zone.classList.remove('hide'); m.setFoot(`<button class="btn" type="button" data-close>取消</button>`); });
    }

    function renderResult() {
      const items = (lastRes.items || []);
      const files = (lastRes.files || []);
      const bad = files.filter((f) => !f.ok || !f.count);
      let html = '';
      if (bad.length) {
        html += noticeHtml('warn', `以下 ${bad.length} 个文件未识别到${isOut ? '销项（开票）' : '进项（成本）'}发票：` +
          bad.map((f) => `<br>· ${esc(f.filename)}：${esc(f.message || '未识别到匹配方向的发票')}`).join(''));
      }
      const dups = items.filter((it) => it.duplicate);
      if (dups.length) {
        html += noticeHtml('warn', `以下 ${dups.length} 条发票号码已存在于本项目，已默认不勾选（如需修改请到明细列表中编辑原记录）：` +
          dups.slice(0, 12).map((f) => `<br>· ${esc(f.invoice_no)}（${esc(f.filename || '')}）`).join('') + (dups.length > 12 ? `<br>…等共 ${dups.length} 条` : ''));
      }
      if (!items.length) {
        step.innerHTML = html + `<div class="empty" style="padding:20px 10px"><div class="empty-text" style="margin-bottom:0">没有可入库的识别结果</div></div>`;
        return;
      }
      html += noticeHtml('info', '识别结果可在表格中直接修改，确认无误后点击“识别入库所选”。数据仅写入本项目结算台账，<b>不会写入财务部发票查询统计</b>。');
      html += `<div class="preview-cap"><span>共识别 ${items.length} 条（勾选需要入库的记录，可直接修改字段）</span></div>`;
      if (isOut) {
        html +=
          `<div class="preview-box" style="max-height:360px"><table class="tbl"><thead><tr>` +
          `<th style="width:30px"></th><th>文件</th><th>开票时间</th><th>发票号码</th><th>购买方</th><th>开票内容</th><th class="num">含税金额</th><th>税率</th><th class="num">税额</th><th class="num">预缴税款</th>` +
          `</tr></thead><tbody>` +
          items.map((it, i) =>
            `<tr data-ok="${i}">` +
            `<td><input type="checkbox" data-inc ${it.duplicate ? '' : 'checked'}></td>` +
            `<td class="small muted" style="max-width:96px"><div class="ellipsis" title="${esc(it.filename || '')}">${esc(it.filename || '')}</div></td>` +
            `<td><input class="input sm" type="date" data-f="date" value="${esc(it.date || '')}" style="width:126px"></td>` +
            `<td><input class="input sm mono" data-f="invoice_no" value="${esc(it.invoice_no || '')}" style="width:160px"></td>` +
            `<td><input class="input sm" data-f="buyer" value="${esc(it.buyer || '')}" style="width:170px"></td>` +
            `<td><input class="input sm" data-f="content" value="${esc(it.content || '')}" style="width:160px"></td>` +
            `<td><input class="input sm num" type="number" step="0.01" data-f="amount" value="${it.amount == null ? '' : esc(it.amount)}" style="width:92px;text-align:right"></td>` +
            `<td><input class="input sm" data-f="tax_rate" value="${esc(rateInput(it.tax_rate))}" style="width:58px"></td>` +
            `<td><input class="input sm num" type="number" step="0.01" data-f="tax_amount" value="${it.tax_amount == null ? '' : esc(it.tax_amount)}" style="width:86px;text-align:right"></td>` +
            `<td><input class="input sm num" type="number" step="0.01" data-f="prepay_tax" value="${it.prepay_tax == null ? '' : esc(it.prepay_tax)}" style="width:86px;text-align:right"></td>` +
            `</tr>`
          ).join('') + `</tbody></table></div>`;
      } else {
        html +=
          `<div class="preview-box" style="max-height:360px"><table class="tbl"><thead><tr>` +
          `<th style="width:30px"></th><th>文件</th><th>开票时间</th><th>销售单位</th><th>发票种类</th><th>发票号码</th><th>购买方</th><th>开票内容</th><th>税率</th><th class="num">税额</th><th class="num">含税金额</th>` +
          `</tr></thead><tbody>` +
          items.map((it, i) => {
            const isP = (it.cik || '专') === '普';
            return (
              `<tr data-ok="${i}">` +
              `<td><input type="checkbox" data-inc ${it.duplicate ? '' : 'checked'}></td>` +
              `<td class="small muted" style="max-width:96px"><div class="ellipsis" title="${esc(it.filename || '')}">${esc(it.filename || '')}</div></td>` +
              `<td><input class="input sm" type="date" data-f="date" value="${esc(it.date || '')}" style="width:126px"></td>` +
              `<td><input class="input sm" data-f="supplier" value="${esc(it.supplier || '')}" style="width:170px"></td>` +
              `<td><select class="select sm" data-f="cik" style="width:68px"><option value="专" ${isP ? '' : 'selected'}>专票</option><option value="普" ${isP ? 'selected' : ''}>普票</option></select></td>` +
              `<td><input class="input sm mono" data-f="invoice_no" value="${esc(it.invoice_no || '')}" style="width:160px"></td>` +
              `<td><input class="input sm" data-f="buyer" value="${esc(it.buyer || '')}" style="width:150px"></td>` +
              `<td><input class="input sm" data-f="content" value="${esc(it.content || '')}" style="width:150px"></td>` +
              `<td><input class="input sm" data-f="tax_rate" value="${esc(rateInput(it.tax_rate))}" style="width:58px"></td>` +
              `<td><input class="input sm num" type="number" step="0.01" data-f="tax_amount" value="${isP ? '' : (it.tax_amount == null ? '' : esc(it.tax_amount))}" ${isP ? 'disabled' : ''} style="width:86px;text-align:right"></td>` +
              `<td><input class="input sm num" type="number" step="0.01" data-f="amount_total" value="${it.amount_total == null ? '' : esc(it.amount_total)}" style="width:92px;text-align:right"></td>` +
              `</tr>`
            );
          }).join('') + `</tbody></table></div>`;
      }
      html += repickHtml();
      step.innerHTML = html;
      bindRepick();
      step.querySelectorAll('select[data-f="cik"]').forEach((sel) => {
        sel.addEventListener('change', () => {
          const tr = sel.closest('tr');
          const tax = tr.querySelector('[data-f="tax_amount"]');
          const isP = sel.value === '普';
          tax.disabled = isP;
          if (isP) tax.value = '';
        });
      });
      const selectable = items.filter((it) => !it.duplicate).length;
      m.setFoot(
        `<button class="btn" type="button" data-close>取消</button>` +
        `<button class="btn primary" type="button" data-commit>${ico('check')}识别入库所选（${selectable} 条）</button>`
      );
      const btn = m.foot.querySelector('[data-commit]');
      btn.addEventListener('click', async () => {
        if (btn.disabled) return;
        const picked = [];
        step.querySelectorAll('tr[data-ok]').forEach((tr) => {
          const chk = tr.querySelector('[data-inc]');
          if (!chk || !chk.checked) return;
          const it = items[Number(tr.dataset.ok)];
          const g = (f) => { const el = tr.querySelector(`[data-f="${f}"]`); return el ? String(el.value == null ? '' : el.value).trim() : ''; };
          if (isOut) {
            picked.push({
              date: g('date'), invoice_no: g('invoice_no'), buyer: g('buyer'), content: g('content'),
              amount: Number(g('amount') || 0), tax_rate: g('tax_rate'), tax_amount: g('tax_amount'),
              prepay_tax: g('prepay_tax'), filename: it.filename || '',
            });
          } else {
            const cik = g('cik') || '专';
            picked.push({
              date: g('date'), supplier: g('supplier'), cik,
              invoice_no: g('invoice_no'), buyer: g('buyer'), content: g('content'),
              tax_rate: g('tax_rate'), tax_amount: cik === '普' ? 0 : g('tax_amount'),
              amount_total: Number(g('amount_total') || 0), filename: it.filename || '',
            });
          }
        });
        if (!picked.length) { toast('请至少勾选一条要入库的发票记录', 'warn'); return; }
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner sm"></span>正在入库…';
        try {
          const r = await api(base + '/commit', { method: 'POST', body: { items: picked } });
          toast(`入库完成：新增 ${r.inserted || 0} 条${r.skipped ? `，跳过重复 ${r.skipped} 条` : ''}${(r.errors && r.errors.length) ? `，失败 ${r.errors.length} 条` : ''}`, 'ok');
          if (r.errors && r.errors.length) console.warn('发票识别入库失败项', r.errors);
          m.close();
          await reloadDetail(container);
        } catch (e) {
          btn.disabled = false;
          btn.innerHTML = ico('check') + '识别入库所选';
          toast(e.message || '入库失败', 'err');
        }
      });
    }

    bindDropZone(zone, input, async (files) => {
      if (!files.length) return;
      zone.classList.add('hide');
      step.innerHTML = repickHtml() + loadingHtml('正在识别 ' + files.length + ' 个文件中的发票…');
      bindRepick();
      m.setFoot(`<button class="btn" type="button" data-close>取消</button>`);
      const fd = new FormData();
      files.forEach((f) => fd.append('files', f));
      try {
        lastRes = await api(base + '/preview', { method: 'POST', form: fd });
        renderResult();
      } catch (e) {
        step.innerHTML = noticeHtml('danger', '识别失败：' + esc(e.message || '未知错误')) + repickHtml();
        bindRepick();
      }
    });
  }

  App.Pages.bizSettlement = { render, reset };
})();
