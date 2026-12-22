/* 财务部：借账还款明细表（编号 11，版式对应《借账还款明细表.xlsx》并新增 3% 计息列） */
(function () {
  'use strict';
  const { api, esc, fmtNum, toast, ico, qs, loadingHtml, emptyHtml, openModal, formModal,
    doubleConfirmDelete, fieldVal } = App;

  const state = { data: null, borrower: '' };
  let seq = 0;
  let borrowById = {};

  function reset() {
    seq++;
    state.data = null;
    state.borrower = '';
    borrowById = {};
  }

  function fmtRate(r) {
    if (r === null || r === undefined) return '—';
    const p = Number(r) * 100;
    return (Math.round(p * 1000) / 1000) + '%';
  }

  function groupsAll() {
    return ((state.data && state.data.groups) || []);
  }

  function borrowerList() {
    return groupsAll().map((g) => g.borrower).filter(Boolean);
  }

  function borrowsOf(name) {
    const g = groupsAll().find((x) => x.borrower === name);
    return g ? g.rows.filter((r) => r.kind === 'borrow') : [];
  }

  function moneyOrDash(v) {
    if (v === null || v === undefined || v === '') return '<span class="num-zero">—</span>';
    return fmtNum(v);
  }

  async function render(container) {
    await load(container, false);
  }

  async function load(container, keep) {
    const my = ++seq;
    if (!keep) container.innerHTML = loadingHtml('正在加载借账还款明细表…');
    let d;
    try {
      d = await api('/api/loans' + qs({ company_id: App.state.companyId }));
    } catch (e) {
      if (my === seq) App.renderError(container, e);
      return;
    }
    if (my !== seq) return;
    state.data = d;
    borrowById = {};
    (d.groups || []).forEach((g) => (g.rows || []).forEach((r) => {
      if (r.kind === 'borrow') borrowById[r.id] = Object.assign({ borrower: g.borrower }, r);
    }));
    state.recIndex = {};
    (d.groups || []).forEach((g) => (g.rows || []).forEach((r) => {
      state.recIndex[r.kind + ':' + r.id] = { rec: r, group: g };
    }));
    paint(container);
  }

  function paint(container) {
    const d = state.data || { groups: [], totals: {}, today: '' };
    const all = d.groups || [];
    const groups = all.filter((g) => !state.borrower || g.borrower === state.borrower);
    const canAdd = App.canAdd('loans');
    const canEdit = App.canEdit('loans');
    const canDelete = App.canDelete('loans');
    const sumOf = (k) => Math.round(groups.reduce((s, g) => s + Number(g[k] || 0), 0) * 100) / 100;
    const totals = {
      borrowers: groups.length,
      borrow_total: sumOf('borrow_total'),
      repay_total: sumOf('repay_total'),
      remaining_total: sumOf('remaining_total'),
      interest_total: sumOf('interest_total'),
      interest3_total: sumOf('interest3_total'),
    };
    const allRowCount = all.reduce((s, g) => s + (g.rows || []).length, 0);

    const head =
      `<div class="page-head">` +
      `<div><div class="page-title"><span class="num-tag">11</span>借账还款明细表</div>` +
      `<div class="page-desc">借款、还款可直接从流水表搜索选择（借款选<b>转出</b>流水，还款选<b>转入</b>流水），也可手工录入。结息天数 = 本次还款日 − 该笔对应借款日期；产生利息 = 还款金额 × 年利率 × 天数 ÷ 365；利息合计、剩余借款合计按借款人合并统计；新增「<b>按年利率3%计算未还款金额截止今日已产生利息</b>」列：按先借先还冲减已还款本金后，剩余未还本金自借款日起按年利率 3% 计至今日。</div></div>` +
      `<div class="page-actions">` +
      `<button class="btn soft" type="button" data-act="refresh">${ico('refresh')}刷新</button>` +
      `<button class="btn gold" type="button" data-act="export">${ico('download')}导出 Excel</button>` +
      (canAdd ? `<button class="btn" type="button" data-act="new-borrow">${ico('plus')}新增借款</button>` : '') +
      (canAdd ? `<button class="btn primary" type="button" data-act="new-repay">${ico('plus')}新增还款</button>` : '') +
      `</div></div>`;

    const statHtml =
      `<div class="stat-row" style="grid-template-columns:repeat(auto-fit,minmax(172px,1fr))">` +
      `<div class="stat-card"><div class="label">借款人</div><div class="value">${totals.borrowers}<small> 人</small></div><div class="sub">${state.borrower ? '当前筛选借款人' : '当前公司全部借款人'}</div></div>` +
      `<div class="stat-card expense"><div class="label">借款金额合计</div><div class="value">¥${fmtNum(totals.borrow_total)}</div><div class="sub">所有借款本金合计</div></div>` +
      `<div class="stat-card income"><div class="label">还款金额合计</div><div class="value">¥${fmtNum(totals.repay_total)}</div><div class="sub">所有还款金额合计</div></div>` +
      `<div class="stat-card balance"><div class="label">剩余借款合计</div><div class="value">¥${fmtNum(totals.remaining_total)}</div><div class="sub">借款金额合计 − 还款金额合计</div></div>` +
      `<div class="stat-card net"><div class="label">利息合计</div><div class="value">¥${fmtNum(totals.interest_total)}</div><div class="sub">按各笔还款填写的年利率计算</div></div>` +
      `<div class="stat-card"><div class="label">按3%计息（截止今日）</div><div class="value">¥${fmtNum(totals.interest3_total)}</div><div class="sub">未还本金自借款日起按年利率 3% 计至 ${esc(d.today || '')}</div></div>` +
      `</div>`;

    const toolbar =
      `<div class="toolbar">` +
      `<div class="field"><label>借款人</label><select class="select" data-loan-borrower style="min-width:156px">` +
      `<option value="">全部借款人</option>` +
      borrowerList().map((n) => `<option value="${esc(n)}" ${n === state.borrower ? 'selected' : ''}>${esc(n)}</option>`).join('') +
      `</select></div>` +
      `<span class="spacer"></span>` +
      `<span class="small muted">统计截止今日 <b>${esc(d.today || '')}</b> · 共 ${allRowCount} 条明细 · 年利率按 % 填写（如 3 表示 3%）</span>` +
      `</div>`;

    let tableHtml;
    if (!groups.length) {
      const hasFilter = !!state.borrower;
      tableHtml = emptyHtml(
        hasFilter ? '该借款人暂无记录' : '还没有借账还款记录',
        hasFilter ? '可以切换借款人后再查看。' : '点击右上角“新增借款”选择流水转出记录，再点“新增还款”选择流水转入记录；不关联流水时也可手工录入日期与金额。',
        hasFilter ? '' : (canAdd ? `<button class="btn primary" type="button" data-act="new-borrow">${ico('plus')}新增借款</button>` : ''), 'ledger'
      );
    } else {
      const body = groups.map((g) => {
        const n = (g.rows || []).length || 1;
        return (g.rows || []).map((r, i) => {
          let tds = '';
          if (i === 0) {
            tds += `<td rowspan="${n}" class="center strong loan-grp">${g.seq}</td>` +
              `<td rowspan="${n}" class="center strong loan-grp">${esc(g.borrower)}</td>`;
          }
          if (r.kind === 'borrow') {
            tds += `<td class="mono nowrap">${esc(r.loan_date || '—')}</td>` +
              `<td class="num">${fmtNum(r.loan_amount)}</td>` +
              `<td class="mono nowrap"><span class="num-zero">—</span></td>` +
              `<td class="num"><span class="num-zero">—</span></td>` +
              `<td class="num"><span class="num-zero">—</span></td>` +
              `<td class="num"><span class="num-zero">—</span></td>` +
              `<td class="num"><span class="num-zero">—</span></td>`;
          } else {
            const corrTip = r.corr_loan_date
              ? `对应借款：${esc(r.corr_loan_date)} · ¥${fmtNum(r.corr_loan_amount)}`
              : '未匹配到对应借款';
            tds += `<td class="mono nowrap"><span class="num-zero">—</span></td>` +
              `<td class="num"><span class="num-zero">—</span></td>` +
              `<td class="mono nowrap">${esc(r.repay_date || '—')}</td>` +
              `<td class="num">${fmtNum(r.repay_amount)}</td>` +
              `<td class="num" title="${corrTip}">${r.days == null ? '<span class="num-zero">—</span>' : r.days}</td>` +
              `<td class="num" title="年利率">${r.rate == null ? '<span class="num-zero">—</span>' : fmtRate(r.rate)}</td>` +
              `<td class="num">${fmtNum(r.interest || 0)}</td>`;
          }
          if (i === 0) {
            tds += `<td rowspan="${n}" class="num strong loan-grp">${fmtNum(g.interest_total)}</td>` +
              `<td rowspan="${n}" class="num strong loan-grp">${fmtNum(g.remaining_total)}</td>` +
              `<td rowspan="${n}" class="num strong loan-grp" title="按年利率3%计算未还款金额截止今日（${esc(d.today || '')}）已产生利息">${fmtNum(g.interest3_total)}</td>`;
          }
          const flowTag = r.flow_id
            ? `<div><span class="loan-flow-tag" title="已关联流水：${esc(r.flow_label || '')}">已关联流水</span></div>`
            : '';
          tds += `<td class="wrap small muted"><div title="${esc(r.note || '')}">${esc(r.note) || '—'}</div>${flowTag}</td>`;
          let ops = '<td class="ops">';
          const kindName = r.kind === 'borrow' ? 'borrow' : 'repay';
          if (canEdit) ops += `<button class="btn link" type="button" data-edit-${kindName}="${r.id}">编辑</button>`;
          if (canDelete) ops += `<button class="btn link danger" type="button" data-del-${kindName}="${r.id}">删除</button>`;
          if (!canEdit && !canDelete) ops += '<span class="muted small">—</span>';
          ops += '</td>';
          return `<tr class="${r.kind === 'repay' ? 'loan-repay-row' : 'loan-borrow-row'}">${tds}${ops}</tr>`;
        }).join('');
      }).join('');
      tableHtml =
        `<div class="table-wrap"><table class="tbl tbl-loans">` +
        `<thead><tr>` +
        `<th class="center" style="width:48px">序号</th><th class="center" style="width:84px">借款人</th>` +
        `<th>借款日期</th><th class="num">借款金额</th><th>还款日期</th><th class="num">还款金额</th>` +
        `<th class="num">结息时间/天</th><th class="num">年利率（自定义填写）</th><th class="num">产生利息</th>` +
        `<th class="num">利息合计</th><th class="num">剩余借款合计</th>` +
        `<th class="num" title="按年利率3%计算未还款金额截止今日已产生利息">按年利率3%计算未还款金额截止今日已产生利息</th>` +
        `<th style="min-width:110px">备注</th><th class="right" style="width:84px">操作</th>` +
        `</tr></thead><tbody>${body}</tbody>` +
        `<tfoot><tr class="total">` +
        `<td colspan="2" class="center strong">总计</td>` +
        `<td></td><td class="num strong">${fmtNum(totals.borrow_total)}</td>` +
        `<td></td><td class="num strong">${fmtNum(totals.repay_total)}</td>` +
        `<td colspan="3"></td>` +
        `<td class="num strong">${fmtNum(totals.interest_total)}</td>` +
        `<td class="num strong">${fmtNum(totals.remaining_total)}</td>` +
        `<td class="num strong">${fmtNum(totals.interest3_total)}</td>` +
        `<td></td><td></td>` +
        `</tr></tfoot></table></div>`;
    }

    container.innerHTML = head + statHtml + toolbar + `<div class="card">${tableHtml}</div>`;

    const sel = container.querySelector('[data-loan-borrower]');
    if (sel) sel.addEventListener('change', () => {
      state.borrower = sel.value;
      paint(container);
    });
    container.querySelector('[data-act="refresh"]').addEventListener('click', () => load(container, true));
    container.querySelector('[data-act="export"]').addEventListener('click', () => {
      App.download('/api/export/loans' + qs({ company_id: App.state.companyId })).catch((e) => toast(e.message || '导出失败', 'err'));
    });
    container.querySelectorAll('[data-act="new-borrow"]').forEach((b) => b.addEventListener('click', () => openBorrowForm(container, null)));
    container.querySelectorAll('[data-act="new-repay"]').forEach((b) => b.addEventListener('click', () => openRepayForm(container, null)));
    container.querySelectorAll('[data-edit-borrow]').forEach((b) => b.addEventListener('click', () => {
      const it = state.recIndex && state.recIndex['borrow:' + b.dataset.editBorrow];
      if (it) openBorrowForm(container, it.rec, it.group.borrower);
    }));
    container.querySelectorAll('[data-del-borrow]').forEach((b) => b.addEventListener('click', () => {
      const it = state.recIndex && state.recIndex['borrow:' + b.dataset.delBorrow];
      if (it) deleteRecord(container, 'borrow', it.rec, it.group.borrower);
    }));
    container.querySelectorAll('[data-edit-repay]').forEach((b) => b.addEventListener('click', () => {
      const it = state.recIndex && state.recIndex['repay:' + b.dataset.editRepay];
      if (it) openRepayForm(container, it.rec, it.group.borrower);
    }));
    container.querySelectorAll('[data-del-repay]').forEach((b) => b.addEventListener('click', () => {
      const it = state.recIndex && state.recIndex['repay:' + b.dataset.delRepay];
      if (it) deleteRecord(container, 'repay', it.rec, it.group.borrower);
    }));
  }

  // ============================================================ 流水选择器
  function openFlowPicker(kind, allowFlowId, onPick) {
    const isBorrow = kind === 'borrow';
    let rows = [];
    const m = openModal({
      title: isBorrow ? '选择转出流水（借款）' : '选择转入流水（还款）',
      size: 'xxl',
      html:
        `<div class="notice info" style="margin-bottom:12px">${ico('info')}<div>${isBorrow
          ? '从当前公司流水表中查询<b>转出（支出）流水</b>，点击“选择”后会带出该笔流水的日期与金额作为借款日期和借款金额。'
          : '从当前公司流水表中查询<b>转入（收入）流水</b>，点击“选择”后会带出该笔流水的日期与金额作为还款日期和还款金额。'}</div></div>` +
        `<div class="toolbar" style="margin-bottom:10px">` +
        `<div class="field"><label>开始日期</label><input class="input" type="date" data-lf="df" style="width:148px"></div>` +
        `<div class="field"><label>结束日期</label><input class="input" type="date" data-lf="dt" style="width:148px"></div>` +
        `<div class="field grow"><label>关键字</label><input class="input" data-lf="q" placeholder="交易方 / 明细 / 类型 / 日期，回车查询"></div>` +
        `<div class="field"><label>金额≥</label><input class="input" type="number" step="0.01" data-lf="min" style="width:104px" placeholder="最小"></div>` +
        `<div class="field"><label>金额≤</label><input class="input" type="number" step="0.01" data-lf="max" style="width:104px" placeholder="最大"></div>` +
        `<button class="btn soft" type="button" data-lf-search>${ico('search')}查询流水</button>` +
        `</div>` +
        `<div data-lf-list>${loadingHtml('正在查询流水…')}</div>`,
      foot: `<button class="btn" type="button" data-close>关闭</button>`,
    });

    function renderList() {
      const host = m.body.querySelector('[data-lf-list]');
      if (!rows.length) {
        host.innerHTML = emptyHtml('没有匹配的流水', '可以调整日期、关键字或金额范围后重新查询；也可以关闭后在表单中手工填写日期与金额。', '', 'ledger');
        return;
      }
      host.innerHTML =
        `<div class="row between mb-8"><div class="small muted">共 <b>${rows.length}</b> 笔${isBorrow ? '转出（支出）' : '转入（收入）'}流水（最多显示 300 笔）</div><div class="small muted">点击行末“选择”带出日期与金额</div></div>` +
        `<div class="preview-box" style="max-height:380px;overflow:auto"><table class="tbl"><thead><tr>` +
        `<th>日期</th><th>所属账户（公司）</th><th>交易方名称</th><th class="num">${isBorrow ? '支出金额' : '收入金额'}</th><th>明细</th><th>类型</th><th>状态</th><th class="right">操作</th>` +
        `</tr></thead><tbody>` +
        rows.map((r) => {
          const isCurrent = allowFlowId && r.id === Number(allowFlowId);
          const disabled = r.used && !isCurrent;
          const st = isCurrent ? '<span class="badge green">当前关联</span>'
            : (disabled ? `<span class="badge gold" title="已被引用：${esc(r.used_by || '')}">已引用</span>` : '<span class="badge outline">可选用</span>');
          return (
            `<tr>` +
            `<td class="mono nowrap">${esc(r.date || '')}</td>` +
            `<td class="nowrap small">${esc(r.account_label || '')}</td>` +
            `<td class="wrap small">${esc(r.counterparty || '—')}</td>` +
            `<td class="num ${isBorrow ? 'expense' : 'income'}">${fmtNum(r.amount)}</td>` +
            `<td class="wrap small muted"><div class="cell-2line" title="${esc(r.detail || '')}">${esc(r.detail || '—')}</div></td>` +
            `<td class="nowrap small">${esc(r.type || '—')}</td>` +
            `<td class="nowrap">${st}</td>` +
            `<td class="ops"><button class="btn soft sm" type="button" data-lf-pick="${r.id}" ${disabled ? 'disabled' : ''}>选择</button></td>` +
            `</tr>`
          );
        }).join('') + `</tbody></table></div>`;
      host.querySelectorAll('[data-lf-pick]').forEach((b) => b.addEventListener('click', () => {
        const row = rows.find((x) => x.id === Number(b.dataset.lfPick));
        if (!row) return;
        m.close();
        if (onPick) onPick(row);
      }));
    }

    async function search() {
      const val = (k) => (m.body.querySelector(`[data-lf="${k}"]`).value || '').trim();
      const host = m.body.querySelector('[data-lf-list]');
      host.innerHTML = loadingHtml('正在查询流水…');
      try {
        const res = await api('/api/loans/flows/search' + qs({
          company_id: App.state.companyId, kind, q: val('q'),
          date_from: val('df'), date_to: val('dt'), amount_min: val('min'), amount_max: val('max'),
        }));
        rows = res.flows || [];
        renderList();
      } catch (e) {
        host.innerHTML = emptyHtml('查询失败', e.message);
      }
    }
    m.body.querySelector('[data-lf-search]').addEventListener('click', search);
    m.body.querySelectorAll('[data-lf]').forEach((inp) => inp.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); search(); }
    }));
    search();
  }

  // ============================================================ 新增 / 编辑借款
  function flowLabelText(row) {
    const cp = row.counterparty || row.detail || '流水';
    return `${row.date || ''} · ${cp} · ¥${fmtNum(row.amount)}（${row.account_label || ''}）`;
  }

  function openBorrowForm(container, rec, borrowerName) {
    const isEdit = !!rec;
    const d = rec || {};
    const flowLabel = d.flow_label || '';
    formModal({
      title: isEdit ? '编辑借款记录' : '新增借款记录',
      size: 'md',
      html:
        `<div class="form-grid">` +
        `<div class="field"><label class="req">借款人</label><input class="input" name="borrower" list="loan-borrower-list" value="${esc(d.borrower || borrowerName || '')}" maxlength="60" placeholder="借款人姓名或单位" autocomplete="off"></div>` +
        `<div class="field"><label>关联流水（转出 / 支出）</label>` +
        `<div class="loan-flow-pick"><button class="btn soft sm" type="button" data-pick-flow>${ico('search')}搜索选择转出流水</button>` +
        `<span class="loan-flow-label" data-flow-label>${flowLabel ? esc(flowLabel) : '未选择（也可手工填写日期与金额）'}</span></div>` +
        `<input type="hidden" name="flow_id" value="${d.flow_id || ''}">` +
        `</div>` +
        `<div class="field"><label class="req">借款日期</label><input class="input" type="date" name="loan_date" value="${esc(d.loan_date || '')}"></div>` +
        `<div class="field"><label class="req">借款金额（元）</label><input class="input" type="number" step="0.01" min="0" name="loan_amount" value="${d.loan_amount != null ? esc(d.loan_amount) : ''}" placeholder="如 400000"></div>` +
        `<div class="field span-2"><label>备注</label><input class="input" name="note" maxlength="300" value="${esc(d.note || '')}" placeholder="可留空"></div>` +
        `</div>` +
        `<div class="notice info" style="margin-top:12px;margin-bottom:0">${ico('info')}<div>点击“搜索选择转出流水”从当前公司流水表勾选一笔支出流水，带出日期与金额（可再手工修改）；不关联流水时直接填写日期与金额也可保存。</div></div>` +
        `<datalist id="loan-borrower-list">${borrowerList().map((n) => `<option value="${esc(n)}"></option>`).join('')}</datalist>`,
      submitText: isEdit ? '保存修改' : '保存借款',
      onMount: (el) => {
        el.querySelector('[data-pick-flow]').addEventListener('click', () => {
          openFlowPicker('borrow', d.flow_id || null, (row) => {
            el.querySelector('[name="flow_id"]').value = String(row.id);
            el.querySelector('[name="loan_date"]').value = row.date || '';
            el.querySelector('[name="loan_amount"]').value = row.amount != null ? row.amount : '';
            el.querySelector('[data-flow-label]').textContent = flowLabelText(row);
          });
        });
      },
      onSubmit: async (m) => {
        const payload = {
          company_id: App.state.companyId,
          borrower: fieldVal(m.el, 'borrower'),
          flow_id: fieldVal(m.el, 'flow_id') || null,
          loan_date: fieldVal(m.el, 'loan_date'),
          loan_amount: fieldVal(m.el, 'loan_amount'),
          note: fieldVal(m.el, 'note'),
        };
        if (!payload.borrower) throw new Error('请填写借款人');
        if (!payload.loan_date) throw new Error('请填写借款日期');
        if (!payload.loan_amount) throw new Error('请填写借款金额');
        if (Number(payload.loan_amount) <= 0) throw new Error('借款金额必须大于 0');
        if (isEdit) await api('/api/loans/borrows/' + d.id, { method: 'PUT', body: payload });
        else await api('/api/loans/borrows', { method: 'POST', body: payload });
        toast(isEdit ? '借款记录已更新' : '借款记录已新增', 'ok');
        if (!isEdit) state.borrower = '';
        await load(container, true);
      },
    });
  }

  // ============================================================ 新增 / 编辑还款
  function openRepayForm(container, rec, borrowerName) {
    const isEdit = !!rec;
    const d = rec || {};
    const flowLabel = d.flow_label || '';
    const initRate = isEdit ? (d.rate == null ? '' : String(Math.round(Number(d.rate) * 1000000) / 10000)) : '3';
    const initBorrower = d.borrower || borrowerName || '';
    const initLoanId = d.loan_id ? String(d.loan_id) : '';

    function loanOptionsHtml(borrower, selected) {
      const list = borrower ? borrowsOf(borrower) : [];
      return `<option value="">自动匹配（按先借先还）</option>` +
        list.map((r) => `<option value="${r.id}" ${String(r.id) === String(selected || '') ? 'selected' : ''}>${esc(r.loan_date || '')} · ¥${fmtNum(r.loan_amount)}${r.note ? '（' + esc(r.note) + '）' : ''}</option>`).join('');
    }

    function syncHint(el) {
      const hint = el.querySelector('[data-repay-hint]');
      if (!hint) return;
      const b = fieldVal(el, 'borrower');
      const date = fieldVal(el, 'repay_date');
      const amt = parseFloat(fieldVal(el, 'repay_amount') || '0') || 0;
      const ratePctRaw = fieldVal(el, 'rate');
      const lid = fieldVal(el, 'loan_id');
      let loan = lid ? borrowById[lid] : null;
      if (!loan && b) {
        const list = borrowsOf(b);
        loan = list.find((x) => x.loan_date && date && x.loan_date <= date) || list[0] || null;
      }
      let days = null;
      if (loan && loan.loan_date && date) {
        const t1 = Date.parse(loan.loan_date), t2 = Date.parse(date);
        if (!isNaN(t1) && !isNaN(t2)) days = Math.round((t2 - t1) / 86400000);
      }
      const rate = ratePctRaw === '' ? null : Number(ratePctRaw) / 100;
      const interest = (days != null && rate != null && amt > 0) ? amt * rate * days / 365 : 0;
      if (!loan) {
        hint.innerHTML = '尚未匹配到对应借款：保存后将按借款人自动匹配最早的一笔借款计算天数，也可以先在“对应借款”中指定。';
        return;
      }
      hint.innerHTML =
        `对应借款：<b>${esc(loan.loan_date || '—')} · ¥${fmtNum(loan.loan_amount)}</b>　` +
        `结息天数：<b>${days == null ? '—' : days + ' 天'}</b>　` +
        `产生利息：<b>¥${fmtNum(interest)}</b>` +
        `<span class="small muted">（${fmtNum(amt)} × ${rate == null ? '—' : (Math.round(rate * 1000000) / 10000) + '%'} × ${days == null ? '—' : days} ÷ 365）</span>`;
    }

    formModal({
      title: isEdit ? '编辑还款记录' : '新增还款记录',
      size: 'md',
      html:
        `<div class="form-grid">` +
        `<div class="field"><label class="req">借款人</label><input class="input" name="borrower" list="loan-borrower-list2" value="${esc(initBorrower)}" maxlength="60" placeholder="借款人姓名或单位" autocomplete="off"></div>` +
        `<div class="field"><label>对应借款</label><select class="select" name="loan_id">${loanOptionsHtml(initBorrower, initLoanId)}</select><div class="hint">选择这笔还款对应哪一笔借款，系统按该笔借款日期计算结息天数</div></div>` +
        `<div class="field span-2"><label>关联流水（转入 / 收入）</label>` +
        `<div class="loan-flow-pick"><button class="btn soft sm" type="button" data-pick-flow>${ico('search')}搜索选择转入流水</button>` +
        `<span class="loan-flow-label" data-flow-label>${flowLabel ? esc(flowLabel) : '未选择（也可手工填写日期与金额）'}</span></div>` +
        `<input type="hidden" name="flow_id" value="${d.flow_id || ''}">` +
        `</div>` +
        `<div class="field"><label class="req">还款日期</label><input class="input" type="date" name="repay_date" value="${esc(d.repay_date || '')}"></div>` +
        `<div class="field"><label class="req">还款金额（元）</label><input class="input" type="number" step="0.01" min="0" name="repay_amount" value="${d.repay_amount != null ? esc(d.repay_amount) : ''}" placeholder="如 100000"></div>` +
        `<div class="field"><label>年利率（%）</label><input class="input" type="number" step="0.01" min="0" max="100" name="rate" value="${esc(initRate)}" placeholder="如 3 表示 3%"><div class="hint">留空则不计息；按年利率计算产生利息</div></div>` +
        `<div class="field"><label>备注</label><input class="input" name="note" maxlength="300" value="${esc(d.note || '')}" placeholder="可留空"></div>` +
        `</div>` +
        `<div class="notice info" style="margin-top:12px;margin-bottom:0">${ico('info')}<div data-repay-hint>结息天数自动按<b>本次还款日 − 该笔对应借款日期</b>计算；产生利息 = 还款金额 × 年利率 × 天数 ÷ 365。</div></div>` +
        `<datalist id="loan-borrower-list2">${borrowerList().map((n) => `<option value="${esc(n)}"></option>`).join('')}</datalist>`,
      submitText: isEdit ? '保存修改' : '保存还款',
      onMount: (el) => {
        const bInput = el.querySelector('[name="borrower"]');
        const loanSel = el.querySelector('[name="loan_id"]');
        bInput.addEventListener('input', () => {
          const cur = loanSel.value;
          loanSel.innerHTML = loanOptionsHtml(bInput.value.trim(), cur);
          syncHint(el);
        });
        loanSel.addEventListener('change', () => {
          const loan = loanSel.value ? borrowById[loanSel.value] : null;
          if (loan) {
            bInput.value = loan.borrower || '';
            loanSel.innerHTML = loanOptionsHtml(loan.borrower || '', loanSel.value);
          }
          syncHint(el);
        });
        ['repay_date', 'repay_amount', 'rate'].forEach((nm) => {
          const inp = el.querySelector(`[name="${nm}"]`);
          if (inp) inp.addEventListener('input', () => syncHint(el));
        });
        el.querySelector('[data-pick-flow]').addEventListener('click', () => {
          openFlowPicker('repay', d.flow_id || null, (row) => {
            el.querySelector('[name="flow_id"]').value = String(row.id);
            el.querySelector('[name="repay_date"]').value = row.date || '';
            el.querySelector('[name="repay_amount"]').value = row.amount != null ? row.amount : '';
            el.querySelector('[data-flow-label]').textContent = flowLabelText(row);
            syncHint(el);
          });
        });
        syncHint(el);
      },
      onSubmit: async (m) => {
        const rateRaw = fieldVal(m.el, 'rate');
        const payload = {
          company_id: App.state.companyId,
          borrower: fieldVal(m.el, 'borrower'),
          loan_id: fieldVal(m.el, 'loan_id') || null,
          flow_id: fieldVal(m.el, 'flow_id') || null,
          repay_date: fieldVal(m.el, 'repay_date'),
          repay_amount: fieldVal(m.el, 'repay_amount'),
          rate: rateRaw === '' ? null : Number((Number(rateRaw) / 100).toFixed(6)),
          note: fieldVal(m.el, 'note'),
        };
        if (!payload.borrower && !payload.loan_id) throw new Error('请填写借款人或选择对应借款');
        if (!payload.repay_date) throw new Error('请填写还款日期');
        if (!payload.repay_amount) throw new Error('请填写还款金额');
        if (Number(payload.repay_amount) <= 0) throw new Error('还款金额必须大于 0');
        if (rateRaw !== '' && (!isFinite(Number(rateRaw)) || Number(rateRaw) < 0 || Number(rateRaw) > 100)) {
          throw new Error('年利率应在 0% ~ 100% 之间');
        }
        if (isEdit) await api('/api/loans/repayments/' + d.id, { method: 'PUT', body: payload });
        else await api('/api/loans/repayments', { method: 'POST', body: payload });
        toast(isEdit ? '还款记录已更新' : '还款记录已新增', 'ok');
        if (!isEdit) state.borrower = '';
        await load(container, true);
      },
    });
  }

  function deleteRecord(container, kind, rec, borrower) {
    const isBorrow = kind === 'borrow';
    const box = isBorrow
      ? `<div><b>${esc(borrower || rec.borrower || '')}</b> · 借款</div><div class="muted">${esc(rec.loan_date || '')} · ¥${fmtNum(rec.loan_amount)}${rec.note ? ' · ' + esc(rec.note) : ''}</div>`
      : `<div><b>${esc(borrower || rec.borrower || '')}</b> · 还款</div><div class="muted">${esc(rec.repay_date || '')} · ¥${fmtNum(rec.repay_amount)} · ${rec.rate == null ? '未填利率' : fmtRate(rec.rate)}${rec.note ? ' · ' + esc(rec.note) : ''}</div>`;
    doubleConfirmDelete({
      title: isBorrow ? '删除借款记录' : '删除还款记录',
      text: '请核对以下记录，确认无误后进入第二步。',
      box,
      secondText: isBorrow
        ? '再次确认：将永久删除这条借款记录，关联该笔借款的还款记录会保留（可重新指定对应借款），删除后无法恢复。'
        : '再次确认：将永久删除这条还款记录，删除后无法恢复。',
      confirmLabel: '我已知晓，确认删除',
      onConfirm: async () => {
        if (isBorrow) await api('/api/loans/borrows/' + rec.id, { method: 'DELETE' });
        else await api('/api/loans/repayments/' + rec.id, { method: 'DELETE' });
        toast(isBorrow ? '借款记录已删除' : '还款记录已删除', 'ok');
        await load(container, true);
      },
    });
  }

  App.Pages.loans = { render, reset };
})();
