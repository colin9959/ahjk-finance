/* 模块一：流水表（账户标签、筛选、增删改、批量设置类型、银行流水导入、已有流水表导入、两遍确认删除、导出） */
(function () {
  'use strict';
  const { api, esc, fmtNum, toast, ico, qs, loadingHtml, emptyHtml, noticeHtml, typeOptions, typeBadge, amtCell,
    rangeFieldHtml, quickRangeHtml, bindRange, debounce, openModal, openDrawer, doubleConfirmDelete, formModal,
    todayStr, fieldVal, dropZoneHtml } = App;

  const state = {
    accountId: 0,
    order: 'desc', // v2.1.7：默认按时间倒序（date DESC, id DESC）；点击表头「日期」可切换正序
    filters: { date_from: '', date_to: '', party: '', q: '', type: '' },
    data: null,
    selected: new Set(),
  };
  let loadSeq = 0;

  function partyOptions(data) {
    const list = (data && data.parties) || [];
    return list.map((p) => `<option value="${esc(p.name)}">${esc(p.name)}${p.count ? '（' + p.count + ' 笔）' : ''}</option>`).join('');
  }

  function partySig(data) {
    const list = (data && data.parties) || [];
    return list.length + '|' + (list[0] ? list[0].name : '');
  }

  function reset() {
    state.accountId = 0;
    state.order = 'desc';
    state.selected.clear();
    state.data = null;
  }

  function accShort(a) {
    if (!a) return '—';
    const nm = (a.account_name || '').trim();
    return nm ? `${a.bank_name} · ${nm}` : a.bank_name;
  }

  // ============================================================ 加载 / 绘制
  async function render(container) {
    if (state.accountId && !App.state.accounts.some((a) => a.id === state.accountId)) state.accountId = 0;
    container.innerHTML = loadingHtml('正在加载流水表…');
    await load(container, { full: true });
  }

  async function load(container, opts) {
    opts = opts || {};
    const seq = ++loadSeq;
    const f = state.filters;
    const query = qs({
      company_id: App.state.companyId,
      account_id: state.accountId || '',
      date_from: f.date_from, date_to: f.date_to, party: f.party, q: f.q, type: f.type,
      order: state.order,
    });
    let data;
    try {
      data = await api('/api/transactions' + query);
    } catch (e) {
      if (seq !== loadSeq) return;
      App.renderError(container, e);
      return;
    }
    if (seq !== loadSeq) return;
    state.data = data;
    App.state.accounts = data.accounts;
    if (state.accountId && !data.accounts.some((a) => a.id === state.accountId)) state.accountId = 0;
    state.selected.clear();
    if (opts.full) paint(container);
    else paintDyn(container);
  }

  function paint(container) {
    const f = state.filters;
    const accounts = App.state.accounts;
    const canAdd = App.canAdd('ledger');
    const canEdit = App.canEdit('ledger');
    const canDelete = App.canDelete('ledger');
    const isAdmin = App.isAdmin();
    const totalBal = accounts.reduce((s, a) => s + Number(a.current_balance || 0), 0);
    const totalCnt = accounts.reduce((s, a) => s + Number(a.tx_count || 0), 0);
    const accTabs =
      `<div class="account-tabs" id="acc-tabs">` +
      `<div class="acc-tab ${state.accountId === 0 ? 'active' : ''}" data-acc="0" role="button" tabindex="0">` +
      `<span class="acc-name"><span class="bk"></span>全部账户</span>` +
      `<span class="acc-bal">¥${fmtNum(totalBal)}</span>` +
      `<span class="acc-meta">${accounts.length} 个账户 · 共 ${totalCnt} 笔流水</span>` +
      `</div>` +
      accounts.map((a) =>
        `<div class="acc-tab ${state.accountId === a.id ? 'active' : ''}" data-acc="${a.id}" role="button" tabindex="0">` +
        `<span class="acc-name"><span class="bk"></span>${esc(a.bank_name)}${a.account_name ? ' · ' + esc(a.account_name) : ''}</span>` +
        `<span class="acc-bal">¥${fmtNum(a.current_balance)}</span>` +
        `<span class="acc-meta">${esc(a.masked_no || '未填写账号')} · ${a.tx_count} 笔</span>` +
        (isAdmin
          ? `<button class="acc-edit" type="button" title="编辑账户" data-acc-edit="${a.id}">${ico('edit')}</button>`
          : `<span class="acc-edit" style="visibility:hidden"></span>`) +
        `</div>`
      ).join('') +
      (isAdmin ? `<button class="acc-tab add" type="button" data-act="new-account">${ico('plus')}新增账户</button>` : '') +
      `</div>`;

    container.innerHTML =
      `<div class="page-head">` +
      `<div><div class="page-title"><span class="num-tag">10</span>流水表</div>` +
      `<div class="page-desc">每个银行账户独立建账；支持导入中行、建行、徽商银行等银行流水并自动识别归类，也可导入已有日常流水表。默认按日期倒序（最新在前），点击表头<b>「日期」</b>可切换正序 / 倒序；可按<b>交易方名称</b>模糊查询，导出 Excel 会带上当前筛选条件。</div></div>` +
      `<div class="page-actions">` +
      `<button class="btn ghost" type="button" data-act="batches">${ico('clock')}导入记录</button>` +
      (canAdd ? `<button class="btn" type="button" data-act="import-daily">${ico('file')}导入已有流水表</button>` : '') +
      (canAdd ? `<button class="btn" type="button" data-act="import-bank">${ico('upload')}导入银行流水</button>` : '') +
      (canAdd ? `<button class="btn primary" type="button" data-act="new-tx">${ico('plus')}新增流水</button>` : '') +
      `<button class="btn gold" type="button" data-act="export">${ico('download')}导出 Excel</button>` +
      `</div></div>` +
      accTabs +
      `<div class="toolbar" id="ledger-filters">` +
      rangeFieldHtml(f, '日期区间') +
      quickRangeHtml(f) +
      `<div class="field"><label>交易方名称</label><input class="input" data-f="party" list="dl-party" value="${esc(f.party)}" placeholder="输入交易方名称，模糊查询" maxlength="100" autocomplete="off" style="width:216px"></div>` +
      `<datalist id="dl-party" data-sig="${esc(partySig(state.data))}">${partyOptions(state.data)}</datalist>` +
      `<div class="field"><label>费用类型</label><select class="select" data-f="type" style="width:158px">${typeOptions(f.type, { emptyLabel: '全部类型', activeOnly: false })}</select></div>` +
      `<div class="field grow"><label>关键字</label><input class="input" data-f="q" value="${esc(f.q)}" placeholder="搜索交易方 / 明细 / 类型，回车查询"></div>` +
      `<button class="btn soft" type="button" data-act="query">${ico('search')}查询</button>` +
      `<button class="btn ghost" type="button" data-act="reset">重置</button>` +
      `</div>` +
      `<div id="ledger-dyn"></div>`;

    // 账户切换
    container.querySelectorAll('.acc-tab[data-acc]').forEach((tab) => {
      tab.addEventListener('click', (e) => {
        const editBtn = e.target.closest('[data-acc-edit]');
        if (editBtn) {
          e.stopPropagation();
          const acc = App.account(Number(editBtn.dataset.accEdit));
          if (acc) openAccountModal(container, acc);
          return;
        }
        const id = Number(tab.dataset.acc);
        if (id === state.accountId) return;
        state.accountId = id;
        App.pagerReset('ledger');
        load(container, { full: true });
      });
    });
    const bNewAcc = container.querySelector('[data-act="new-account"]');
    if (bNewAcc) bNewAcc.addEventListener('click', () => openAccountModal(container, null));
    const bNewTx = container.querySelector('[data-act="new-tx"]');
    if (bNewTx) bNewTx.addEventListener('click', () => openTxModal(container, null));
    container.querySelector('[data-act="export"]').addEventListener('click', exportFlows);
    const bImpBank = container.querySelector('[data-act="import-bank"]');
    if (bImpBank) bImpBank.addEventListener('click', () => openImportBank(container));
    const bImpDaily = container.querySelector('[data-act="import-daily"]');
    if (bImpDaily) bImpDaily.addEventListener('click', () => openImportDaily(container));
    container.querySelector('[data-act="batches"]').addEventListener('click', () => openBatches(container));

    // 筛选
    bindRange(container, state.filters, () => load(container, { full: false }));
    container.querySelector('[data-f="type"]').addEventListener('change', () => applyFilters(container));
    const partyInput = container.querySelector('[data-f="party"]');
    partyInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); applyFilters(container); } });
    partyInput.addEventListener('input', debounce(() => applyFilters(container), 400));
    const qInput = container.querySelector('[data-f="q"]');
    qInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); applyFilters(container); } });
    qInput.addEventListener('input', debounce(() => applyFilters(container), 400));
    container.querySelector('[data-act="query"]').addEventListener('click', () => applyFilters(container));
    container.querySelector('[data-act="reset"]').addEventListener('click', () => {
      state.filters = { date_from: '', date_to: '', party: '', q: '', type: '' };
      state.order = 'desc';
      App.pagerReset('ledger');
      load(container, { full: true });
    });

    paintDyn(container);
  }

  function applyFilters(container) {
    state.filters.type = container.querySelector('[data-f="type"]').value;
    state.filters.party = (container.querySelector('[data-f="party"]').value || '').trim();
    state.filters.q = (container.querySelector('[data-f="q"]').value || '').trim();
    App.pagerReset('ledger');
    load(container, { full: false });
  }

  function paintDyn(container) {
    const host = container.querySelector('#ledger-dyn');
    if (!host || !state.data) return;
    const data = state.data;
    const rows = data.transactions || [];
    const s = data.summary || {};
    const accounts = data.accounts || [];
    const single = !!state.accountId;
    const acc = single ? App.account(state.accountId) : null;
    const incCnt = rows.filter((r) => r.income > 0).length;
    const expCnt = rows.filter((r) => r.expense > 0).length;
    let opening, closing;
    if (single && acc) {
      opening = Number(acc.opening_balance || 0);
      closing = Number(acc.current_balance || 0);
    } else {
      opening = accounts.reduce((t, a) => t + Number(a.opening_balance || 0), 0);
      closing = accounts.reduce((t, a) => t + Number(a.current_balance || 0), 0);
    }
    const net = Number(s.income || 0) - Number(s.expense || 0);
    const party = state.filters.party;
    const pg = App.paginate('ledger', rows);
    const pageRows = pg.rows;

    const stats =
      `<div class="stat-row">` +
      `<div class="stat-card"><div class="label">流水笔数</div><div class="value">${rows.length}<small> 笔</small></div><div class="sub">当前筛选范围${state.filters.date_from || state.filters.date_to ? '（按日期区间）' : ''}</div></div>` +
      `<div class="stat-card income"><div class="label">收入合计</div><div class="value"><small>¥</small>${fmtNum(s.income)}</div><div class="sub">${incCnt} 笔收入流水</div></div>` +
      `<div class="stat-card expense"><div class="label">支出合计</div><div class="value"><small>¥</small>${fmtNum(s.expense)}</div><div class="sub">${expCnt} 笔支出流水</div></div>` +
      `<div class="stat-card balance"><div class="label">${single ? '账户当前余额' : '全部账户余额'}</div><div class="value"><small>¥</small>${fmtNum(closing)}</div><div class="sub">期初余额 ¥${fmtNum(opening)} · 筛选净额 ${net >= 0 ? '+' : '−'}¥${fmtNum(Math.abs(net))}</div></div>` +
      `</div>`;

    const partyNotice = party
      ? noticeHtml('info', `当前按交易方 <b>${esc(party)}</b> 查询：共 <b>${rows.length}</b> 笔流水，收入 <b>¥${fmtNum(s.income)}</b> · 支出 <b>¥${fmtNum(s.expense)}</b>。` +
          `<button class="btn xs soft" type="button" data-clear-party style="margin-left:8px">查看全部交易方</button>`)
      : '';
    const canAdd = App.canAdd('ledger');
    const canEdit = App.canEdit('ledger');
    const canDelete = App.canDelete('ledger');
    const canSelect = canEdit || canDelete;
    const sel = state.selected;
    const selBar = !canSelect ? '' :
      `<div class="sel-bar ${sel.size ? 'show' : ''}" id="sel-bar">` +
      `<span class="sel-count">已选 <b id="sel-num">${sel.size}</b> 条</span>` +
      `<span class="spacer"></span>` +
      (canEdit ? `<select class="select" data-sel="bulk-type" style="width:168px">${typeOptions('', { emptyLabel: '批量设置类型…', activeOnly: true })}</select>` : '') +
      (canDelete ? `<button class="btn sm danger" type="button" data-act="bulk-delete">${ico('trash')}删除所选</button>` : '') +
      `<button class="btn sm" type="button" data-act="clear-sel">取消选择</button>` +
      `</div>`;

    const showAcc = !single;
    const rowOps = (r) => {
      const btns = [];
      if (canEdit) btns.push(`<button class="btn link" type="button" data-edit="${r.id}">编辑</button>`);
      if (canDelete) btns.push(`<button class="btn link danger" type="button" data-del="${r.id}">删除</button>`);
      return btns.length ? btns.join('') : '<span class="muted small">—</span>';
    };
    let tableHtml;
    if (!rows.length) {
      const hasAny = App.state.accounts.some((a) => a.tx_count > 0);
      tableHtml = emptyHtml(
        hasAny ? '当前筛选条件下没有流水' : '还没有流水记录',
        hasAny ? '可以调整日期区间、费用类型、交易方名称或关键字后再试。' : (canAdd ? '可以导入银行下载的流水表格，或直接新增一笔流水开始记账。' : '当前账号没有新增或导入流水的权限。'),
        canAdd ? `<button class="btn primary" type="button" data-act="empty-import">${ico('upload')}导入银行流水</button>` : '',
        'ledger'
      );
    } else {
      tableHtml =
        `<div class="table-wrap"><table class="tbl" id="tx-table">` +
        `<thead><tr>` +
        (canSelect ? `<th class="w-chk"><input type="checkbox" id="chk-all" aria-label="全选本页" title="全选本页"></th>` : '') +
        `<th class="w-idx">序号</th>` +
        (showAcc ? `<th>所属账户</th>` : '') +
        `<th class="sortable active" data-sort-order title="点击切换时间排序（当前：${state.order === 'asc' ? '时间正序，最早在前' : '时间倒序，最新在前'}）"><span class="sort-label">日期</span><span class="sort-ico">${state.order === 'asc' ? '▲' : '▼'}</span></th>` +
        `<th>交易方名称</th><th class="num">收入</th><th class="num">支出</th><th class="num">余额</th><th>明细</th><th>类型</th><th class="right">操作</th>` +
        `</tr></thead><tbody>` +
        pageRows.map((r, i) => {
          const a = App.account(r.account_id);
          return (
            `<tr data-id="${r.id}" class="${sel.has(r.id) ? 'sel' : ''}">` +
            (canSelect ? `<td class="w-chk"><input type="checkbox" data-chk="${r.id}" ${sel.has(r.id) ? 'checked' : ''}></td>` : '') +
            `<td class="num dim">${pg.start + i + 1}</td>` +
            (showAcc ? `<td class="nowrap"><span class="badge outline">${esc(accShort(a))}</span></td>` : '') +
            `<td class="mono nowrap">${esc(r.date)}</td>` +
            `<td class="wrap"><span class="strong" style="font-weight:600">${esc(r.counterparty)}</span></td>` +
            amtCell(r.income, 'income') +
            amtCell(r.expense, 'expense') +
            `<td class="num ${Number(r.balance) < 0 ? 'expense' : ''}">${fmtNum(r.balance)}</td>` +
            `<td class="wrap small muted"><div class="cell-2line" title="${esc(r.detail)}">${esc(r.detail) || '—'}</div></td>` +
            `<td class="nowrap">${typeBadge(r.type)}</td>` +
            `<td class="ops">${rowOps(r)}</td>` +
            `</tr>`
          );
        }).join('') +
        `</tbody></table></div>` + App.pagerHtml(pg);
    }

    host.innerHTML = stats + partyNotice + selBar + `<div class="card">${tableHtml}</div>`;
    App.bindPager(host, 'ledger', () => paintDyn(container));
    // 点击表头「日期」切换时间正序 / 倒序（默认倒序：date DESC, id DESC）
    const sortTh = host.querySelector('th[data-sort-order]');
    if (sortTh) sortTh.addEventListener('click', () => {
      state.order = state.order === 'desc' ? 'asc' : 'desc';
      App.pagerReset('ledger');
      load(container, { full: false });
    });
    // 刷新交易方下拉联想（仅在名单变化时替换，避免打断输入）
    const dlParty = container.querySelector('#dl-party');
    if (dlParty && dlParty.dataset.sig !== partySig(data)) {
      dlParty.dataset.sig = partySig(data);
      dlParty.innerHTML = partyOptions(data);
    }
    const clearPartyBtn = host.querySelector('[data-clear-party]');
    if (clearPartyBtn) clearPartyBtn.addEventListener('click', () => {
      state.filters.party = '';
      const inp = container.querySelector('#ledger-filters [data-f="party"]');
      if (inp) inp.value = '';
      App.pagerReset('ledger');
      load(container, { full: false });
    });

    // 选择（全选仅针对当前页；已选跨页保留，批量操作对全部已选记录生效）
    const chkAll = host.querySelector('#chk-all');
    const pageSelCount = () => pageRows.reduce((n, r) => n + (sel.has(r.id) ? 1 : 0), 0);
    function syncSel() {
      const bar = host.querySelector('#sel-bar');
      const num = host.querySelector('#sel-num');
      if (num) num.textContent = String(sel.size);
      if (bar) bar.classList.toggle('show', sel.size > 0);
      host.querySelectorAll('tr[data-id]').forEach((tr) => tr.classList.toggle('sel', sel.has(Number(tr.dataset.id))));
      if (chkAll) {
        const pc = pageSelCount();
        chkAll.checked = pageRows.length > 0 && pc === pageRows.length;
        chkAll.indeterminate = pc > 0 && pc < pageRows.length;
      }
      host.querySelectorAll('[data-chk]').forEach((cb) => { cb.checked = sel.has(Number(cb.dataset.chk)); });
    }
    if (chkAll) chkAll.addEventListener('change', () => {
      if (chkAll.checked) pageRows.forEach((r) => sel.add(r.id));
      else pageRows.forEach((r) => sel.delete(r.id));
      syncSel();
    });
    host.querySelectorAll('[data-chk]').forEach((cb) => cb.addEventListener('change', () => {
      const id = Number(cb.dataset.chk);
      if (cb.checked) sel.add(id); else sel.delete(id);
      syncSel();
    }));
    const bulkSel = host.querySelector('[data-sel="bulk-type"]');
    if (bulkSel) bulkSel.addEventListener('change', async () => {
      const val = bulkSel.value;
      if (!val) return;
      if (!sel.size) { toast('请先勾选要修改的流水', 'warn'); bulkSel.value = ''; return; }
      try {
        await api('/api/transactions/bulk-type', { method: 'POST', body: { ids: Array.from(sel), company_id: App.state.companyId, type: val } });
        toast(`已将 ${sel.size} 条流水设置为「${val}」`, 'ok');
        await load(container, { full: true });
      } catch (e) { toast(e.message, 'err'); bulkSel.value = ''; }
    });
    const clearBtn = host.querySelector('[data-act="clear-sel"]');
    if (clearBtn) clearBtn.addEventListener('click', () => { sel.clear(); syncSel(); });
    const bulkDel = host.querySelector('[data-act="bulk-delete"]');
    if (bulkDel) bulkDel.addEventListener('click', () => bulkDelete(container));
    const emptyImp = host.querySelector('[data-act="empty-import"]');
    if (emptyImp) emptyImp.addEventListener('click', () => openImportBank(container));

    // 单行操作
    host.querySelectorAll('[data-edit]').forEach((b) => b.addEventListener('click', () => {
      const tx = rows.find((r) => r.id === Number(b.dataset.edit));
      if (tx) openTxModal(container, tx);
    }));
    host.querySelectorAll('[data-del]').forEach((b) => b.addEventListener('click', () => {
      const tx = rows.find((r) => r.id === Number(b.dataset.del));
      if (tx) deleteOne(container, tx);
    }));
    syncSel();
  }

  // ============================================================ 导出
  function exportFlows() {
    const f = state.filters;
    const query = qs({
      company_id: App.state.companyId,
      account_id: state.accountId || '',
      date_from: f.date_from, date_to: f.date_to, party: f.party, q: f.q, type: f.type,
    });
    App.download('/api/export/flows' + query).catch((e) => toast(e.message, 'err'));
  }

  // ============================================================ 账户新增 / 编辑
  function openAccountModal(container, acc) {
    const isEdit = !!acc;
    const d = acc || { bank_name: '', account_name: '基本户', account_no: '', opening_balance: 0 };
    const banks = ['中国银行', '建设银行', '工商银行', '农业银行', '交通银行', '徽商银行', '招商银行', '邮储银行', '民生银行', '浦发银行', '兴业银行', '中信银行', '光大银行', '华夏银行', '合肥科技农村商业银行'];
    const html =
      `<div class="form-grid">` +
      `<div class="field"><label class="req">开户银行</label><input class="input" name="bank_name" list="dl-banks" value="${esc(d.bank_name)}" placeholder="例如：中国银行"><datalist id="dl-banks">${banks.map((b) => `<option value="${b}">`).join('')}</datalist></div>` +
      `<div class="field"><label>账户性质</label><input class="input" name="account_name" list="dl-accname" value="${esc(d.account_name || '')}" placeholder="基本户 / 一般户 / 个人账户 / 专户（可自行填写）" maxlength="30"><datalist id="dl-accname"><option value="基本户"><option value="一般户"><option value="个人账户"><option value="专户"><option value="临时户"><option value="外币户"></datalist></div>` +
      `<div class="field"><label>银行账号</label><input class="input" name="account_no" value="${esc(d.account_no || '')}" placeholder="选填，用于导入时自动匹配账户"></div>` +
      `<div class="field"><label>期初余额（元）</label><input class="input" name="opening_balance" type="number" step="0.01" value="${d.opening_balance == null ? '' : d.opening_balance}" placeholder="0.00"></div>` +
      `</div>` +
      (isEdit
        ? `<div class="notice info" style="margin-top:14px;margin-bottom:0">${ico('info')}<div>账户性质（基本户 / 一般户 / 个人账户 / 专户等）可直接修改或自行填写，开户银行、账号也能随时改；修改期初余额或账户信息后，系统会按日期顺序自动重算该账户下所有流水的余额。</div></div>`
        : `<div class="notice info" style="margin-top:14px;margin-bottom:0">${ico('info')}<div>每个银行账户单独建账、单独导出。首次导入银行流水时，若期初余额留空或为 0，会自动按最早一条带余额的流水倒推期初。</div></div>`);

    formModal({
      title: (isEdit ? '编辑账户' : '新增银行账户'),
      size: 'md',
      html,
      submitText: isEdit ? '保存修改' : '创建账户',
      onSubmit: async (m) => {
        const payload = {
          company_id: App.state.companyId,
          bank_name: fieldVal(m.el, 'bank_name'),
          account_name: fieldVal(m.el, 'account_name'),
          account_no: fieldVal(m.el, 'account_no'),
          opening_balance: Number(fieldVal(m.el, 'opening_balance') || 0),
        };
        if (!payload.bank_name) throw new Error('请填写开户银行');
        if (isEdit) {
          await api('/api/accounts/' + acc.id, { method: 'PUT', body: payload });
          toast('账户信息已更新，余额已重算', 'ok');
        } else {
          const res = await api('/api/accounts', { method: 'POST', body: payload });
          state.accountId = res.account_id;
          toast('账户已创建', 'ok');
        }
        await App.reloadBootstrap();
        await load(container, { full: true });
      },
    });
  }

  // ============================================================ 流水的增改删
  function openTxModal(container, tx) {
    const accounts = App.state.accounts;
    if (!accounts.length) {
      toast('请先新增一个银行账户', 'warn');
      openAccountModal(container, null);
      return;
    }
    const isEdit = !!tx;
    const d = tx || {
      account_id: state.accountId || accounts[0].id, date: todayStr(), counterparty: '',
      income: '', expense: '', detail: '', type: '',
    };
    const html =
      `<div class="form-grid">` +
      `<div class="field"><label class="req">银行账户</label><select class="select" name="account_id">${accounts.map((a) => `<option value="${a.id}" ${a.id === d.account_id ? 'selected' : ''}>${esc(accShort(a))}（${esc(a.masked_no || '未填写账号')}）</option>`).join('')}</select></div>` +
      `<div class="field"><label class="req">日期</label><input class="input" type="date" name="date" value="${esc(d.date || '')}"></div>` +
      `<div class="field span-2"><label class="req">交易方名称</label><input class="input" name="counterparty" value="${esc(d.counterparty || '')}" placeholder="对方单位或个人姓名" maxlength="160"></div>` +
      `<div class="field"><label>收入（元）</label><input class="input" type="number" step="0.01" min="0" name="income" value="${d.income ? d.income : ''}" placeholder="0.00"></div>` +
      `<div class="field"><label>支出（元）</label><input class="input" type="number" step="0.01" min="0" name="expense" value="${d.expense ? d.expense : ''}" placeholder="0.00"></div>` +
      `<div class="field span-2"><label class="req">费用类型</label><select class="select" name="type">${typeOptions(d.type || '', { emptyLabel: '请选择费用类型', activeOnly: false })}</select>` +
      `<div class="hint">类型决定汇总统计口径：费用类（办公用费、材料费等）计入支出统计，收入类计入收入统计，往来 / 贷款 / 还贷款 / 报销不计入收支合计。</div></div>` +
      `<div class="field span-2"><label>明细（用途 / 附言 / 备注）</label><textarea class="textarea" name="detail" placeholder="例如：支付XX项目材料款">${esc(d.detail || '')}</textarea></div>` +
      `</div>` +
      `<div class="notice info" style="margin-top:14px;margin-bottom:0">${ico('info')}<div>同一笔流水只能填写收入或支出其中一项，填写一项后另一项会自动清空。保存后账户余额将按日期顺序自动重算。</div></div>`;

    const m = formModal({
      title: isEdit ? `编辑流水 · ${esc(d.date)}` : '新增流水',
      size: 'md',
      html,
      submitText: isEdit ? '保存修改' : '保存流水',
      onMount: (el) => {
        const inc = el.querySelector('[name="income"]');
        const exp = el.querySelector('[name="expense"]');
        inc.addEventListener('input', () => { if (Number(inc.value) > 0) exp.value = ''; });
        exp.addEventListener('input', () => { if (Number(exp.value) > 0) inc.value = ''; });
      },
      onSubmit: async (m2) => {
        const payload = {
          company_id: App.state.companyId,
          account_id: Number(fieldVal(m2.el, 'account_id')),
          date: fieldVal(m2.el, 'date'),
          counterparty: fieldVal(m2.el, 'counterparty'),
          income: Number(fieldVal(m2.el, 'income') || 0),
          expense: Number(fieldVal(m2.el, 'expense') || 0),
          detail: fieldVal(m2.el, 'detail'),
          type: fieldVal(m2.el, 'type'),
        };
        if (!payload.date) throw new Error('请选择流水日期');
        if (!payload.counterparty) throw new Error('请填写交易方名称');
        if (payload.income <= 0 && payload.expense <= 0) throw new Error('收入与支出至少填写一项');
        if (payload.income > 0 && payload.expense > 0) throw new Error('同一笔流水不能同时填写收入和支出');
        if (!payload.type) throw new Error('请选择费用类型');
        if (isEdit) await api('/api/transactions/' + tx.id, { method: 'PUT', body: payload });
        else await api('/api/transactions', { method: 'POST', body: payload });
        toast(isEdit ? '流水已更新，余额已重算' : '流水已保存', 'ok');
        await App.reloadBootstrap();
        await load(container, { full: true });
      },
    });
    return m;
  }

  function txBoxLine(r, extra) {
    const amt = r.income > 0 ? `收入 ¥${fmtNum(r.income)}` : `支出 ¥${fmtNum(r.expense)}`;
    return `<div><b>${esc(r.date)}</b> · ${esc(r.counterparty)} <span class="muted">· ${esc(r.type || '未分类')} · ${amt}${extra || ''}</span></div>`;
  }

  function deleteOne(container, tx) {
    doubleConfirmDelete({
      title: '删除流水记录',
      text: '请核对以下将要删除的流水，确认无误后进入第二步。',
      box: txBoxLine(tx) + `<div class="muted">${esc(tx.detail || '（无明细）')}</div>`,
      secondText: '再次确认：将永久删除这笔流水，该账户余额会按剩余流水自动重算，相关统计与回款关联也会同步变化。',
      confirmLabel: '我已知晓，确认删除该笔流水',
      onConfirm: async () => {
        await api('/api/transactions/delete', { method: 'POST', body: { ids: [tx.id], confirm1: true, confirm2: true, company_id: App.state.companyId } });
        toast('已删除 1 条流水', 'ok');
        await App.reloadBootstrap();
        await load(container, { full: true });
      },
    });
  }

  function bulkDelete(container) {
    const ids = Array.from(state.selected);
    if (!ids.length) { toast('请先勾选要删除的流水', 'warn'); return; }
    const rows = (state.data.transactions || []).filter((r) => state.selected.has(r.id));
    const shown = rows.slice(0, 6).map((r) => txBoxLine(r)).join('') + (rows.length > 6 ? `<div class="muted">…… 等共 ${rows.length} 条</div>` : '');
    doubleConfirmDelete({
      title: `删除所选 ${ids.length} 条流水`,
      text: '请核对以下将要删除的流水，确认无误后进入第二步。',
      box: shown,
      secondText: `再次确认：将永久删除这 ${ids.length} 条流水，涉及账户的余额会全部重算，且无法恢复。`,
      confirmLabel: `我已知晓，确认删除这 ${ids.length} 条`,
      onConfirm: async () => {
        const res = await api('/api/transactions/delete', { method: 'POST', body: { ids, confirm1: true, confirm2: true, company_id: App.state.companyId } });
        toast(`已删除 ${res.deleted} 条流水`, 'ok');
        await App.reloadBootstrap();
        await load(container, { full: true });
      },
    });
  }

  // ============================================================ 导入记录（批次）
  function openBatches(container) {
    const dr = openDrawer({ title: '导入记录', sub: '按批次查看、整批撤销已导入的流水', html: loadingHtml('正在加载导入记录…') });
    async function loadList() {
      let res;
      try { res = await api('/api/import/batches' + qs({ company_id: App.state.companyId })); }
      catch (e) { dr.setBody(`<div class="empty"><div class="empty-text">${esc(e.message)}</div></div>`); return; }
      const list = res.batches || [];
      if (!list.length) {
        dr.setBody(emptyHtml('暂无导入记录', '通过“导入银行流水”或“导入已有流水表”导入后，会在这里留下批次记录，可整批删除。', '', 'clock'));
        return;
      }
      const canDelBatch = App.isAdmin();
      dr.setBody(
        `<div class="mini-table"><div class="table-wrap"><table class="tbl">` +
        `<thead><tr><th>导入时间</th><th>来源</th><th>文件 / 账户</th><th class="num">条数</th><th class="right">操作</th></tr></thead><tbody>` +
        list.map((b) =>
          `<tr>` +
          `<td class="mono small nowrap">${esc((b.created_at || '').slice(0, 16))}</td>` +
          `<td><span class="badge ${b.source_type === 'bank' ? 'blue' : 'green'}">${b.source_type === 'bank' ? '银行流水' : '已有流水表'}</span></td>` +
          `<td class="wrap small"><div class="strong">${esc(b.filename || '—')}</div><div class="muted">${esc(b.bank_name || '')}${b.bank_name && b.account_name ? ' · ' : ''}${esc(b.account_name || '')}</div></td>` +
          `<td class="num">${b.row_count}</td>` +
          `<td class="ops">${canDelBatch ? `<button class="btn link danger" type="button" data-bdel="${b.id}">整批删除</button>` : '<span class="muted small">—</span>'}</td>` +
          `</tr>`
        ).join('') +
        `</tbody></table></div></div>` +
        noticeHtml('info', canDelBatch
          ? '整批删除会移除该次导入写入的全部流水（已覆盖的旧记录归属也会随之清除），并自动重算账户余额；需要两次确认。'
          : '仅管理员可整批删除导入记录，当前账号仅可查看。'));
      dr.body.querySelectorAll('[data-bdel]').forEach((btn) => btn.addEventListener('click', () => {
        const b = list.find((x) => x.id === Number(btn.dataset.bdel));
        doubleConfirmDelete({
          title: `删除导入批次（${b.row_count} 条）`,
          text: '请核对以下导入批次，确认无误后进入第二步。',
          box: `<div><b>${esc((b.created_at || '').slice(0, 16))}</b> · ${esc(b.filename || '')}</div><div class="muted">${b.source_type === 'bank' ? '银行流水' : '已有流水表'} · ${esc(b.bank_name || '')} · ${b.row_count} 条</div>`,
          secondText: `再次确认：将删除该批次导入的 ${b.row_count} 条流水（手动修改过的记录同样会被删除），账户余额会重新计算，且无法恢复。`,
          confirmLabel: `我已知晓，删除批次内 ${b.row_count} 条流水`,
          onConfirm: async () => {
            const res = await api('/api/import/batches/' + b.id, { method: 'DELETE', body: { confirm1: true, confirm2: true } });
            toast(`已删除 ${res.deleted} 条流水`, 'ok');
            await App.reloadBootstrap();
            await load(container, { full: true });
            await loadList();
          },
        });
      }));
    }
    loadList();
  }

  // ============================================================ 导入银行流水
  function previewTableHtml(rows, limit, editable) {
    const list = rows.slice(0, limit || 80);
    return (
      `<div class="preview-box"><table class="tbl">` +
      `<thead><tr><th>日期</th><th>交易方名称</th><th class="num">收入</th><th class="num">支出</th><th class="num">余额</th><th>${editable ? '明细（可修改）' : '明细'}</th><th>${editable ? '类型（可修改）' : '类型'}</th></tr></thead><tbody>` +
      list.map((r, idx) =>
        `<tr><td class="mono nowrap">${esc(r.date)}</td><td class="wrap small">${esc(r.counterparty)}</td>` +
        `<td class="num income">${r.income ? fmtNum(r.income) : '<span class="num-zero">—</span>'}</td>` +
        `<td class="num expense">${r.expense ? fmtNum(r.expense) : '<span class="num-zero">—</span>'}</td>` +
        `<td class="num">${r.balance == null || r.balance === '' ? '<span class="num-zero">—</span>' : fmtNum(r.balance)}</td>` +
        (editable
          ? `<td class="wrap small"><input class="input prev-detail" type="text" data-row-detail="${idx}" maxlength="400" value="${esc(r.detail || '')}" placeholder="—" title="可直接修改明细"></td>`
          : `<td class="wrap small muted"><div class="cell-2line" title="${esc(r.detail)}">${esc(r.detail) || '—'}</div></td>`) +
        (editable
          ? `<td class="nowrap"><select class="select prev-type" data-row-type="${idx}" title="选择费用类型">${typeOptions(r.type || '', { activeOnly: false, emptyLabel: r.type ? null : '未分类' })}</select></td>`
          : `<td class="nowrap">${typeBadge(r.type)}</td>`) + `</tr>`
      ).join('') +
      `</tbody></table></div>`
    );
  }

  // 预览表格中“明细”“类型”列改动后，同步写回提交用的 rows 对象（确认导入 / 覆盖旧记录均按修改后的值入库）
  function bindPreviewEditors(host, rows) {
    host.querySelectorAll('[data-row-detail]').forEach((inp) => {
      const idx = Number(inp.dataset.rowDetail);
      inp.addEventListener('input', () => { if (rows[idx]) rows[idx].detail = inp.value; });
    });
    host.querySelectorAll('[data-row-type]').forEach((sel) => {
      const idx = Number(sel.dataset.rowType);
      const cur = (rows[idx] && rows[idx].type) || '';
      // 原行类型不在当前费用类型列表时补一个选项，避免下拉显示与提交值不一致
      if (cur && sel.value !== cur) {
        const o = document.createElement('option');
        o.value = cur; o.textContent = cur; o.selected = true;
        sel.insertBefore(o, sel.firstChild);
      }
      sel.addEventListener('change', () => { if (rows[idx]) rows[idx].type = sel.value; });
    });
  }

  function openImportBank(container) {
    const accounts = App.state.accounts;
    let parsed = null;
    let filename = '';
    const m = openModal({
      title: '导入银行流水',
      size: 'xl',
      html: dropZoneHtml('点击选择银行流水文件，或拖到此处', '支持中行、建行、徽商银行等下载的 .xls / .xlsx / .csv 流水表（单文件）', false, '.xls,.xlsx,.csv') + `<div data-step style="margin-top:14px"></div>`,
      foot: `<button class="btn" type="button" data-close>取消</button>`,
    });
    const step = m.el.querySelector('[data-step]');
    const zone = m.el.querySelector('[data-dropzone]');
    const input = zone.querySelector('input[type=file]');
    App.bindDropZone(zone, input, async (files) => {
      const file = files[0];
      filename = file.name;
      step.innerHTML = loadingHtml('正在解析 ' + file.name + ' …');
      m.setFoot(`<button class="btn" type="button" data-close>取消</button>`);
      const fd = new FormData();
      fd.append('file', file);
      fd.append('company_id', App.state.companyId);
      let res;
      try { res = await api('/api/import/bank/preview', { method: 'POST', form: fd }); }
      catch (e) {
        step.innerHTML = noticeHtml('danger', '解析失败：' + esc(e.message));
        return;
      }
      parsed = res.parsed;
      // 更新账户列表
      App.state.accounts = res.accounts || App.state.accounts;
      renderBankPreview(container, step, m, res, filename, () => { parsed = null; step.innerHTML = ''; m.setFoot(`<button class="btn" type="button" data-close>取消</button>`); zone.classList.remove('hide'); });
    });

    function renderBankPreview(container, host, modal, res, fname, resetFn) {
      const p = res.parsed;
      const accs = res.accounts || [];
      zone.classList.add('hide');
      const meta =
        `<div class="import-meta">` +
        `<div><div class="k">识别银行</div><div class="v">${esc(p.bank_name || '未识别')}</div></div>` +
        `<div><div class="k">文件格式</div><div class="v">${esc(p.detected_format || '—')}</div></div>` +
        `<div><div class="k">识别表头行</div><div class="v">第 ${p.header_row || '—'} 行</div></div>` +
        `<div><div class="k">流水期间</div><div class="v">${esc(p.period_hint || '—')}</div></div>` +
        `<div><div class="k">账号提示</div><div class="v">${esc(p.account_no_hint || '—')}</div></div>` +
        `<div><div class="k">可导入条数</div><div class="v">${p.total} 条</div></div>` +
        `<div><div class="k">跳过行数</div><div class="v">${p.skipped || 0} 行</div></div>` +
        `</div>`;
      let bodyHtml = `<div class="row between mb-8"><div class="small muted">文件：<b>${esc(fname)}</b></div><button class="btn xs" type="button" data-repick>${ico('refresh')}重新选择文件</button></div>` + meta;
      if (!p.total) {
        bodyHtml += noticeHtml('warn', '没有从该文件中识别到有效流水，请确认是否为银行下载的明细表，或换一个文件重试。');
      } else {
        if (!accs.length) {
          bodyHtml += noticeHtml('warn', `当前公司还没有银行账户，请先新增账户后再导入。<button class="btn xs soft" type="button" data-new-acc style="margin-left:6px">${ico('plus')}新增账户</button>`);
        } else {
          bodyHtml +=
            `<div class="row mb-12" style="align-items:flex-end;gap:12px">` +
            `<div class="field" style="flex:1 1 300px"><label class="req">导入到哪个银行账户</label>` +
            `<select class="select" data-acc-select>${accs.map((a) => `<option value="${a.id}" ${a.id === res.suggested_account_id ? 'selected' : ''}>${esc(accShort(a))}（${esc(a.masked_no || '未填写账号')} · 现有 ${a.tx_count} 笔）</option>`).join('')}</select></div>` +
            `<div class="field" style="flex:0 0 auto"><label>重复流水</label><div class="small muted" style="padding:7px 0">按“日期 + 交易方 + 金额”自动查重，已导入的不会重复入账</div></div>` +
            `</div>`;
        }
        bodyHtml += noticeHtml('info', `系统已按摘要 / 用途 / 附言自动推断费用类型，可在下表直接修改“明细”与“类型”（下拉选择），确认导入时按修改后的明细和类型入库。预览仅显示前 80 条，共 ${p.total} 条。`);
        bodyHtml += previewTableHtml(p.rows, 80, true);
      }
      host.innerHTML = bodyHtml;
      bindPreviewEditors(host, p.rows);
      host.querySelector('[data-repick]').addEventListener('click', resetFn);
      const na = host.querySelector('[data-new-acc]');
      if (na) na.addEventListener('click', () => { modal.close(); openAccountModal(container, null); });

      if (!p.total || !accs.length) {
        modal.setFoot(`<button class="btn" type="button" data-close>取消</button>`);
        return;
      }
      modal.setFoot(
        `<button class="btn" type="button" data-close>取消</button>` +
        `<button class="btn primary" type="button" data-commit>${ico('check')}确认导入 ${p.total} 条流水</button>`
      );
      const commitBtn = modal.foot.querySelector('[data-commit]');
      commitBtn.addEventListener('click', async () => {
        if (commitBtn.disabled) return;
        const accId = Number(host.querySelector('[data-acc-select]').value);
        commitBtn.disabled = true;
        const prev = commitBtn.innerHTML;
        commitBtn.innerHTML = '<span class="spinner sm"></span>正在导入…';
        try {
          const r = await api('/api/import/bank/commit', {
            method: 'POST',
            body: { company_id: App.state.companyId, account_id: accId, rows: p.rows, bank_name: p.bank_name || '银行流水', filename: fname },
          });
          toast(`导入完成：新增 ${r.inserted} 条${r.skipped ? `，跳过重复 ${r.skipped} 条` : ''}`, 'ok');
          modal.close();
          state.accountId = accId;
          App.state.accounts = r.accounts || App.state.accounts;
          await App.reloadBootstrap();
          await load(container, { full: true });
        } catch (e) {
          commitBtn.disabled = false;
          commitBtn.innerHTML = prev;
          toast(e.message || '导入失败', 'err');
        }
      });
    }
  }

  // ============================================================ 导入已有流水表
  function openImportDaily(container) {
    let parsedSheets = null;
    let accounts = [];
    let filename = '';
    const m = openModal({
      title: '导入已有流水表',
      size: 'xl',
      html: dropZoneHtml('点击选择已有的日常流水表，或拖到此处', '支持 .xls / .xlsx 工作簿，按工作表（sheet）识别“日期 / 交易方 / 收入 / 支出”等列；每个工作表可导入到对应银行账户', false, '.xls,.xlsx') + `<div data-step style="margin-top:14px"></div>`,
      foot: `<button class="btn" type="button" data-close>取消</button>`,
    });
    const step = m.el.querySelector('[data-step]');
    const zone = m.el.querySelector('[data-dropzone]');
    const input = zone.querySelector('input[type=file]');
    let curSheetIdx = 0;

    App.bindDropZone(zone, input, async (files) => {
      const file = files[0];
      filename = file.name;
      step.innerHTML = loadingHtml('正在解析 ' + file.name + ' …');
      m.setFoot(`<button class="btn" type="button" data-close>取消</button>`);
      const fd = new FormData();
      fd.append('file', file);
      fd.append('company_id', App.state.companyId);
      let res;
      try { res = await api('/api/import/daily/preview', { method: 'POST', form: fd }); }
      catch (e) { step.innerHTML = noticeHtml('danger', '解析失败：' + esc(e.message)); return; }
      parsedSheets = res.sheets || [];
      accounts = res.accounts || [];
      App.state.accounts = accounts;
      curSheetIdx = Math.max(0, parsedSheets.findIndex((s) => s.suggested_account_id));
      zone.classList.add('hide');
      renderSheet();
    });

    function resetPick() {
      parsedSheets = null;
      step.innerHTML = '';
      zone.classList.remove('hide');
      m.setFoot(`<button class="btn" type="button" data-close>取消</button>`);
    }

    function renderSheet() {
      if (!parsedSheets.length) {
        step.innerHTML = `<div class="row between mb-8"><div class="small muted">文件：<b>${esc(filename)}</b></div><button class="btn xs" type="button" data-repick>${ico('refresh')}重新选择</button></div>` +
          noticeHtml('warn', '该工作簿中没有找到包含“日期 / 交易方 / 收入 / 支出”列的工作表。');
        step.querySelector('[data-repick]').addEventListener('click', resetPick);
        m.setFoot(`<button class="btn" type="button" data-close>取消</button>`);
        return;
      }
      const sh = parsedSheets[curSheetIdx];
      let html = `<div class="row between mb-8"><div class="small muted">文件：<b>${esc(filename)}</b></div><button class="btn xs" type="button" data-repick>${ico('refresh')}重新选择文件</button></div>`;
      if (parsedSheets.length > 1) {
        html += `<div class="tabs" style="margin-bottom:12px">` + parsedSheets.map((s, i) =>
          `<button class="tab ${i === curSheetIdx ? 'active' : ''}" type="button" data-sheet="${i}">${esc(s.name || ('工作表' + (i + 1)))}<span class="count">${s.count}</span></button>`
        ).join('') + `</div>`;
      }
      html +=
        `<div class="import-meta">` +
        `<div><div class="k">工作表</div><div class="v">${esc(sh.name || '—')}</div></div>` +
        `<div><div class="k">标题</div><div class="v">${esc(sh.title || '—')}</div></div>` +
        `<div><div class="k">识别表头行</div><div class="v">第 ${sh.header_row || '—'} 行</div></div>` +
        `<div><div class="k">可导入条数</div><div class="v">${sh.count} 条</div></div>` +
        `</div>`;
      if (sh.unknown_types && sh.unknown_types.length) {
        html += noticeHtml('warn', `以下类型当前公司尚未建立：<b>${esc(sh.unknown_types.join('、'))}</b>。导入时会自动建档：支出方向归入“其它费用”（可在费用类型管理中调整大类），收入方向归入“收入”。`);
      }
      if (!accounts.length) {
        html += noticeHtml('warn', `当前公司还没有银行账户，请先新增账户后再导入。<button class="btn xs soft" type="button" data-new-acc style="margin-left:6px">${ico('plus')}新增账户</button>`);
      } else {
        html +=
          `<div class="field mb-12" style="max-width:420px"><label class="req">导入到哪个银行账户</label>` +
          `<select class="select" data-acc-select>${accounts.map((a) => `<option value="${a.id}" ${a.id === sh.suggested_account_id ? 'selected' : ''}>${esc(accShort(a))}（${esc(a.masked_no || '未填写账号')} · 现有 ${a.tx_count} 笔）</option>`).join('')}</select></div>`;
      }
      if (!sh.count) {
        html += noticeHtml('warn', '该工作表没有可导入的流水记录。');
      } else {
        html += noticeHtml('info', '导入时会校验“日期 + 交易方 + 收入 + 支出”完全相同的已有流水，并弹出提示让你选择覆盖或跳过。可在下表直接修改“明细”与“类型”（下拉选择），确认导入或覆盖旧记录时均按修改后的明细和类型入库。预览仅显示前 80 条。');
        html += previewTableHtml(sh.rows, 80, true);
      }
      html += `<div data-conflict></div>`;
      step.innerHTML = html;
      bindPreviewEditors(step, sh.rows);

      step.querySelector('[data-repick]').addEventListener('click', resetPick);
      step.querySelectorAll('[data-sheet]').forEach((b) => b.addEventListener('click', () => { curSheetIdx = Number(b.dataset.sheet); renderSheet(); }));
      const na = step.querySelector('[data-new-acc]');
      if (na) na.addEventListener('click', () => { m.close(); openAccountModal(container, null); });
      if (!sh.count || !accounts.length) {
        m.setFoot(`<button class="btn" type="button" data-close>取消</button>`);
        return;
      }
      m.setFoot(
        `<button class="btn" type="button" data-close>取消</button>` +
        `<button class="btn primary" type="button" data-commit>${ico('check')}开始导入 ${sh.count} 条</button>`
      );
      const commitBtn = m.foot.querySelector('[data-commit]');
      commitBtn.addEventListener('click', () => doCommit('ask'));
    }

    async function doCommit(policy) {
      const sh = parsedSheets[curSheetIdx];
      const accId = Number(step.querySelector('[data-acc-select]').value);
      const conflictBox = step.querySelector('[data-conflict]');
      if (m.foot.querySelector('[data-commit]')) m.foot.querySelector('[data-commit]').disabled = true;
      m.foot.querySelectorAll('button').forEach((b) => { if (b.dataset.act !== 'close') b.disabled = true; });
      let res;
      try {
        res = await api('/api/import/daily/commit', {
          method: 'POST', allowStatus: [409],
          body: { company_id: App.state.companyId, account_id: accId, sheet_name: sh.name || '流水表', rows: sh.rows, conflict_policy: policy, filename },
        });
      } catch (e) {
        toast(e.message || '导入失败', 'err');
        m.foot.querySelectorAll('button').forEach((b) => { b.disabled = false; });
        if (m.foot.querySelector('[data-commit]')) m.foot.querySelector('[data-commit]').disabled = false;
        return;
      }
      if (res.code === 'conflicts') {
        const list = res.conflicts || [];
        const canOverwrite = App.canEdit('ledger');
        conflictBox.innerHTML =
          noticeHtml('warn', `发现 <b>${res.conflict_count}</b> 条日期、交易方、金额都相同的已有流水，请选择 ` +
            (canOverwrite ? '<b>覆盖已有记录</b>（用导入表里的明细 / 类型更新旧记录）或 ' : '') +
            `<b>跳过相同记录</b>（保留旧记录）。` + (canOverwrite ? '' : '当前账号为「只新增不可删除」权限，不能覆盖已有记录。')) +
          `<div class="conflict-list mb-12">` + list.map((c) =>
            `<div><span><b>${esc(c.date)}</b> · ${esc(c.counterparty)}</span><span class="money">${c.income ? '收 ' + fmtNum(c.income) : '支 ' + fmtNum(c.expense)}</span></div>`
          ).join('') + (res.conflict_count > list.length ? `<div class="muted">…… 另有 ${res.conflict_count - list.length} 条</div>` : '') + `</div>`;
        conflictBox.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        m.setFoot(
          `<button class="btn" type="button" data-close>取消</button>` +
          `<button class="btn" type="button" data-policy="skip">${ico('check')}跳过相同记录</button>` +
          (canOverwrite ? `<button class="btn danger-solid" type="button" data-policy="overwrite">${ico('refresh')}覆盖已有记录</button>` : '')
        );
        m.foot.querySelectorAll('[data-policy]').forEach((b) => b.addEventListener('click', () => doCommit(b.dataset.policy)));
        return;
      }
      toast(`导入完成：新增 ${res.inserted} 条${res.overwritten ? `，覆盖 ${res.overwritten} 条` : ''}${res.skipped ? `，跳过 ${res.skipped} 条` : ''}`, 'ok');
      m.close();
      state.accountId = accId;
      App.state.accounts = res.accounts || App.state.accounts;
      await App.reloadBootstrap();
      await load(container, { full: true });
    }
  }

  App.Pages.ledger = { render, reset };
})();
