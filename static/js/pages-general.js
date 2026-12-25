/* 综合部：仓管台账（参数表 / 入库记录 / 出库记录 / 库存统计）、证书统计；系统管理：用户设置 */
(function () {
  'use strict';
  const { api, esc, fmtNum, toast, ico, qs, loadingHtml, emptyHtml, noticeHtml, openModal, formModal, confirm,
    doubleConfirmDelete, dropZoneHtml, bindDropZone, fieldVal, todayStr, paginate, pagerHtml, bindPager, pagerReset } = App;

  const WH_LABEL = { items: '参数记录', inbound: '入库记录', outbound: '出库记录' };
  const WH_EP = { items: '/api/warehouse/items', inbound: '/api/warehouse/inbound', outbound: '/api/warehouse/outbound' };

  // =====================================================================
  // 综合部 · 仓管台账
  // =====================================================================
  const W = { tab: 'items', q: '', date_from: '', date_to: '', project_code: '', data: null, counts: {}, selected: new Set(), refs: null };
  let whSeq = 0;

  function whReset() {
    whSeq++;
    W.tab = 'items';
    W.q = '';
    W.date_from = '';
    W.date_to = '';
    W.project_code = '';
    W.data = null;
    W.counts = {};
    W.selected = new Set();
    W.refs = null;
  }

  function whShell() {
    const tabs = [['items', '参数表'], ['inbound', '入库记录'], ['outbound', '出库记录'], ['stats', '库存统计']];
    const cnt = (k) => (W.counts[k] == null ? '' : `<span class="count" data-wh-count="${k}">${W.counts[k]}</span>`);
    return (
      `<div class="page-head">` +
      `<div><div class="page-title"><span class="num-tag">综合部</span>仓管台账</div>` +
      `<div class="page-desc">参数表、入库记录、出库记录、库存统计四个小模块；支持导入现有《仓库台账》Excel，项目编码采用公司项目编码库，出库记录支持按<b>项目编码</b>查询与导出。</div></div>` +
      `<div class="page-actions">` +
      (App.canEdit('warehouse') ? `<button class="btn soft" type="button" data-wh-act="import">${ico('upload')}导入现有台账</button>` : '') +
      `<button class="btn gold" type="button" data-wh-act="export">${ico('download')}导出当前表</button>` +
      `</div></div>` +
      `<div class="tabs" id="wh-tabs">` +
      tabs.map(([k, label]) =>
        `<button class="tab ${W.tab === k ? 'active' : ''}" type="button" data-wh-tab="${k}">${label}${cnt(k)}</button>`
      ).join('') +
      `</div>` +
      `<div id="wh-dyn"></div>`
    );
  }

  async function renderWarehouse(container) {
    whSeq++;
    container.innerHTML = whShell();
    const tabs = container.querySelector('#wh-tabs');
    tabs.querySelectorAll('[data-wh-tab]').forEach((b) => b.addEventListener('click', () => {
      const k = b.dataset.whTab;
      if (k === W.tab) return;
      W.tab = k;
      W.selected.clear();
      tabs.querySelectorAll('[data-wh-tab]').forEach((x) => x.classList.toggle('active', x.dataset.whTab === k));
      pagerReset('wh-' + k);
      loadWh(container);
    }));
    const whImpBtn = container.querySelector('[data-wh-act="import"]');
    if (whImpBtn) whImpBtn.addEventListener('click', () => openWarehouseImport(container));
    container.querySelector('[data-wh-act="export"]').addEventListener('click', () => exportWhCurrent());
    await loadWh(container);
  }

  function whQuery(tab) {
    const q = { company_id: App.state.companyId };
    if (tab === 'items' || tab === 'stats') {
      q.q = W.q;
    } else {
      q.q = W.q;
      q.date_from = W.date_from;
      q.date_to = W.date_to;
      if (tab === 'outbound') q.project_code = W.project_code;
    }
    return q;
  }

  async function loadWh(container) {
    const tab = W.tab;
    const host = container.querySelector('#wh-dyn');
    if (!host) return;
    host.innerHTML = loadingHtml('正在加载仓管台账…');
    const my = ++whSeq;
    let res;
    try {
      res = await api('/api/warehouse/' + tab + qs(whQuery(tab)));
    } catch (e) {
      if (my === whSeq && container.querySelector('#wh-dyn')) App.renderError(host, e);
      return;
    }
    if (my !== whSeq || !container.querySelector('#wh-dyn')) return;
    W.data = res;
    W.counts[tab] = (res.items || []).length;
    const countEl = container.querySelector(`[data-wh-count="${tab}"]`);
    if (countEl) countEl.textContent = W.counts[tab];
    else {
      const tabBtn = container.querySelector(`[data-wh-tab="${tab}"]`);
      if (tabBtn) tabBtn.insertAdjacentHTML('beforeend', `<span class="count" data-wh-count="${tab}">${W.counts[tab]}</span>`);
    }
    paintWhDyn(container);
  }

  function whRowDesc(tab, r) {
    if (tab === 'items') return `${r.wh_code} · ${r.asset_name || ''}${r.brand ? ' · ' + r.brand : ''}`;
    return `${r.date || ''} · ${r.wh_code} · 数量 ${fmtNum(r.qty)}${tab === 'outbound' && r.project_code ? ' · 项目 ' + r.project_code : ''}`;
  }

  function whToolbar(tab) {
    let fields = '';
    if (tab === 'inbound' || tab === 'outbound') {
      fields +=
        `<div class="field"><label>日期区间</label><div class="range-box">` +
        `<input type="date" class="input" data-wh="from" value="${esc(W.date_from)}" aria-label="开始日期">` +
        `<span class="sep">至</span>` +
        `<input type="date" class="input" data-wh="to" value="${esc(W.date_to)}" aria-label="结束日期">` +
        `</div></div>`;
    }
    if (tab === 'outbound') {
      fields += `<div class="field"><label>项目编码</label><input class="input mono" data-wh="project" value="${esc(W.project_code)}" placeholder="输入项目编码，模糊查询" maxlength="60" autocomplete="off" style="width:190px"></div>`;
    }
    fields += `<div class="field grow"><label>关键字</label><input class="input" data-wh="q" value="${esc(W.q)}" placeholder="仓库编码 / 资产名称 / 品牌 / 规格 / 备注" autocomplete="off"></div>`;
    const addBtn = (tab === 'stats' || !App.canAdd('warehouse')) ? '' : `<button class="btn primary" type="button" data-wh-act="new">${ico('plus')}新增${WH_LABEL[tab]}</button>`;
    return (
      `<div class="toolbar">` + fields +
      `<button class="btn soft" type="button" data-wh-act="query">${ico('search')}查询</button>` +
      `<button class="btn ghost" type="button" data-wh-act="reset">重置</button>` +
      `<span class="spacer"></span>${addBtn}` +
      `</div>`
    );
  }

  function whSelBar() {
    return (
      `<div class="sel-bar ${W.selected.size ? 'show' : ''}">` +
      `<span class="sel-count">已选 <b>${W.selected.size}</b> 条</span><span class="spacer"></span>` +
      `<button class="btn sm danger" type="button" data-wh-act="bulk-del">${ico('trash')}批量删除所选</button>` +
      `<button class="btn sm" type="button" data-wh-act="clear-sel">取消选择</button>` +
      `</div>`
    );
  }

  function paintWhDyn(container) {
    const host = container.querySelector('#wh-dyn');
    if (!host || !W.data) return;
    const tab = W.tab;
    const rows = W.data.items || [];
    const canEdit = App.canEdit('warehouse');
    const canDelete = App.canDelete('warehouse');
    const rowOps = (id) => {
      const btns = (canEdit ? `<button class="btn link" type="button" data-wh-edit="${id}">编辑</button>` : '') +
        (canDelete ? `<button class="btn link danger" type="button" data-wh-del="${id}">删除</button>` : '');
      return `<td class="ops">${btns || '<span class="muted small">—</span>'}</td>`;
    };
    const pg = paginate('wh-' + tab, rows);
    let tableHtml = '';

    if (tab === 'stats') {
      const sm = W.data.summary || {};
      const stats =
        `<div class="stat-row">` +
        `<div class="stat-card"><div class="label">库存物资项</div><div class="value">${sm.count || 0}<small> 项</small></div><div class="sub">按仓库编码 / 四级编码汇总</div></div>` +
        `<div class="stat-card balance"><div class="label">库存数量合计</div><div class="value">${fmtNum(sm.total_stock)}</div><div class="sub">期初 + 入库 − 出库</div></div>` +
        `<div class="stat-card income"><div class="label">入库数量合计</div><div class="value">${fmtNum(sm.total_inbound)}</div><div class="sub">入库记录累计</div></div>` +
        `<div class="stat-card expense"><div class="label">出库数量合计</div><div class="value">${fmtNum(sm.total_outbound)}</div><div class="sub">出库记录累计</div></div>` +
        `<div class="stat-card ${sm.low_count ? 'expense' : ''}"><div class="label">低于最低库存</div><div class="value">${sm.low_count || 0}<small> 项</small></div><div class="sub">库存数量 &lt; 最低库存</div></div>` +
        `</div>`;
      if (!rows.length) {
        tableHtml = emptyHtml('还没有库存数据', '请先在“参数表”维护仓库物资信息，并录入入库 / 出库记录，或导入现有《仓库台账》。', '', 'layers');
      } else {
        tableHtml =
          `<div class="table-wrap"><table class="tbl"><thead><tr>` +
          `<th class="w-idx">序号</th><th>仓库编码</th><th>四级编码</th><th>四级名称</th><th>名称</th><th>品牌</th><th>规格型号</th>` +
          `<th>单位</th><th class="num">单价</th><th class="num">期初库存</th><th class="num">入库数量</th><th class="num">出库数量</th>` +
          `<th class="num">库存数量</th><th>货架编码</th><th class="num">最低库存</th><th>状态</th>` +
          `</tr></thead><tbody>` +
          pg.rows.map((r, i) =>
            `<tr>` +
            `<td class="num dim">${pg.start + i + 1}</td>` +
            `<td class="mono">${esc(r.wh_code)}</td><td class="mono small">${esc(r.l4_code) || '—'}</td>` +
            `<td class="small">${esc(r.l4_name) || '—'}</td><td>${esc(r.asset_name) || '—'}</td>` +
            `<td>${esc(r.brand) || '—'}</td><td class="small">${esc(r.spec) || '—'}</td>` +
            `<td>${esc(r.unit) || '—'}</td><td class="num">${fmtNum(r.price)}</td>` +
            `<td class="num">${fmtNum(r.opening_stock)}</td><td class="num">${fmtNum(r.inbound_qty)}</td><td class="num">${fmtNum(r.outbound_qty)}</td>` +
            `<td class="num ${r.low ? 'expense strong' : ''}">${fmtNum(r.stock)}</td>` +
            `<td class="small">${esc(r.shelf) || '—'}</td><td class="num">${fmtNum(r.min_stock)}</td>` +
            `<td class="nowrap">${r.low ? '<span class="badge red">低于最低库存</span>' : '<span class="badge green">正常</span>'}${r.in_params ? '' : ' <span class="badge outline">仅流水</span>'}</td>` +
            `</tr>`
          ).join('') +
          `</tbody></table></div>` + pagerHtml(pg);
      }
      host.innerHTML = stats + whToolbar('stats') + `<div class="card">${tableHtml}</div>`;
    } else {
      if (!rows.length) {
        tableHtml = emptyHtml(
          `还没有${WH_LABEL[tab]}`,
          tab === 'items' ? '可以手动新增参数记录，或点击右上方“导入现有台账”导入《仓库台账》Excel。' : '可以点击“新增”手动录入，或先导入现有《仓库台账》Excel。',
          '', tab === 'items' ? 'layers' : 'ledger'
        );
      } else {
        const chkAll = canDelete ? `<th class="w-chk"><input type="checkbox" data-wh-chkall aria-label="全选本页" title="全选本页"></th>` : '';
        let thead = '', body = '';
        if (tab === 'items') {
          thead = chkAll + `<th class="w-idx">序号</th><th>仓库编码</th><th>所属部门</th><th>四级编码</th><th>四级名称</th><th>资产名称</th><th>品牌</th><th>规格型号</th><th>资产类别</th><th>单位</th><th class="num">采购数量</th><th class="num">单价</th><th>收货日期</th><th class="num">期初库存</th><th class="num">最低库存</th><th>货架编码</th><th class="right">操作</th>`;
          body = pg.rows.map((r, i) =>
            `<tr data-wh-row="${r.id}" class="${W.selected.has(r.id) ? 'sel' : ''}">` +
            (canDelete ? `<td class="w-chk"><input type="checkbox" data-wh-chk="${r.id}" ${W.selected.has(r.id) ? 'checked' : ''}></td>` : '') +
            `<td class="num dim">${pg.start + i + 1}</td>` +
            `<td class="mono"><span class="strong" style="font-weight:600">${esc(r.wh_code)}</span></td>` +
            `<td>${esc(r.dept) || '—'}</td><td class="mono small">${esc(r.l4_code) || '—'}</td>` +
            `<td class="small">${esc(r.l4_name) || '—'}</td><td class="wrap">${esc(r.asset_name) || '—'}</td>` +
            `<td>${esc(r.brand) || '—'}</td><td class="small">${esc(r.spec) || '—'}</td>` +
            `<td class="small">${esc(r.category) || '—'}</td><td>${esc(r.measure_unit) || '—'}</td>` +
            `<td class="num">${fmtNum(r.purchase_qty)}</td><td class="num">${fmtNum(r.price)}</td>` +
            `<td class="mono small">${esc(r.receive_date) || '—'}</td>` +
            `<td class="num">${fmtNum(r.opening_stock)}</td><td class="num">${fmtNum(r.min_stock)}</td>` +
            `<td class="small">${esc(r.shelf) || '—'}</td>` +
            rowOps(r.id) +
            `</tr>`
          ).join('');
        } else if (tab === 'inbound') {
          thead = chkAll + `<th class="w-idx">序号</th><th>入库日期</th><th>仓库编码</th><th class="num">数量</th><th>资产名称</th><th>品牌</th><th>规格型号</th><th>单位</th><th class="num">单价</th><th class="num">总价</th><th>来源</th><th>备注</th><th class="right">操作</th>`;
          body = pg.rows.map((r, i) =>
            `<tr data-wh-row="${r.id}" class="${W.selected.has(r.id) ? 'sel' : ''}">` +
            (canDelete ? `<td class="w-chk"><input type="checkbox" data-wh-chk="${r.id}" ${W.selected.has(r.id) ? 'checked' : ''}></td>` : '') +
            `<td class="num dim">${pg.start + i + 1}</td><td class="mono nowrap">${esc(r.date)}</td>` +
            `<td class="mono">${esc(r.wh_code)}</td><td class="num">${fmtNum(r.qty)}</td>` +
            `<td class="wrap">${esc(r.asset_name) || '—'}</td><td>${esc(r.brand) || '—'}</td>` +
            `<td class="small">${esc(r.spec) || '—'}</td><td>${esc(r.unit) || '—'}</td>` +
            `<td class="num">${fmtNum(r.price)}</td><td class="num">${fmtNum(r.total)}</td>` +
            `<td class="small">${esc(r.source) || '—'}</td><td class="small muted">${esc(r.remark) || '—'}</td>` +
            rowOps(r.id) +
            `</tr>`
          ).join('');
        } else {
          thead = chkAll + `<th class="w-idx">序号</th><th>出库日期</th><th>仓库编码</th><th class="num">数量</th><th>领料人</th><th>资产名称</th><th>品牌</th><th>规格型号</th><th>单位</th><th class="num">单价</th><th class="num">总价</th><th>项目编码</th><th>项目名称</th><th>出库原因</th><th>备注</th><th class="right">操作</th>`;
          body = pg.rows.map((r, i) =>
            `<tr data-wh-row="${r.id}" class="${W.selected.has(r.id) ? 'sel' : ''}">` +
            (canDelete ? `<td class="w-chk"><input type="checkbox" data-wh-chk="${r.id}" ${W.selected.has(r.id) ? 'checked' : ''}></td>` : '') +
            `<td class="num dim">${pg.start + i + 1}</td><td class="mono nowrap">${esc(r.date)}</td>` +
            `<td class="mono">${esc(r.wh_code)}</td><td class="num">${fmtNum(r.qty)}</td>` +
            `<td>${esc(r.picker) || '—'}</td><td class="wrap">${esc(r.asset_name) || '—'}</td>` +
            `<td>${esc(r.brand) || '—'}</td><td class="small">${esc(r.spec) || '—'}</td><td>${esc(r.unit) || '—'}</td>` +
            `<td class="num">${fmtNum(r.price)}</td><td class="num">${fmtNum(r.total)}</td>` +
            `<td class="mono">${esc(r.project_code) || '—'}</td><td class="small wrap">${esc(r.project_name) || '—'}</td>` +
            `<td class="small">${esc(r.reason) || '—'}</td><td class="small muted">${esc(r.remark) || '—'}</td>` +
            rowOps(r.id) +
            `</tr>`
          ).join('');
        }
        tableHtml = `<div class="table-wrap"><table class="tbl"><thead><tr>${thead}</tr></thead><tbody>${body}</tbody></table></div>` + pagerHtml(pg);
      }
      host.innerHTML = whToolbar(tab) + (canDelete ? whSelBar() : '') + `<div class="card">${tableHtml}</div>`;
    }

    App.bindPager(host, 'wh-' + tab, () => paintWhDyn(container));

    // 筛选 / 新增
    const readFilters = () => {
      const qEl = host.querySelector('[data-wh="q"]');
      if (qEl) W.q = (qEl.value || '').trim();
      const fEl = host.querySelector('[data-wh="from"]');
      const tEl = host.querySelector('[data-wh="to"]');
      if (fEl) W.date_from = fEl.value || '';
      if (tEl) W.date_to = tEl.value || '';
      const pEl = host.querySelector('[data-wh="project"]');
      if (pEl) W.project_code = (pEl.value || '').trim();
      if (W.date_from && W.date_to && W.date_from > W.date_to) { toast('开始日期不能晚于结束日期', 'warn'); return false; }
      return true;
    };
    const doQuery = () => { if (!readFilters()) return; W.selected.clear(); pagerReset('wh-' + tab); loadWh(container); };
    const qBtn = host.querySelector('[data-wh-act="query"]');
    if (qBtn) qBtn.addEventListener('click', doQuery);
    const rBtn = host.querySelector('[data-wh-act="reset"]');
    if (rBtn) rBtn.addEventListener('click', () => {
      W.q = ''; W.date_from = ''; W.date_to = ''; W.project_code = '';
      W.selected.clear();
      pagerReset('wh-' + tab);
      loadWh(container);
    });
    host.querySelectorAll('[data-wh="q"], [data-wh="project"]').forEach((inp) => inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') doQuery(); }));
    const newBtn = host.querySelector('[data-wh-act="new"]');
    if (newBtn) newBtn.addEventListener('click', () => openWhModal(container, tab, null));

    if (tab === 'stats') return;

    // 选择 / 删除
    const syncSel = () => {
      const cnt = host.querySelector('.sel-bar .sel-count b');
      if (cnt) cnt.textContent = W.selected.size;
      const bar = host.querySelector('.sel-bar');
      if (bar) bar.classList.toggle('show', W.selected.size > 0);
      host.querySelectorAll('tr[data-wh-row]').forEach((tr) => tr.classList.toggle('sel', W.selected.has(Number(tr.dataset.whRow))));
      const all = host.querySelector('[data-wh-chkall]');
      if (all) {
        const boxes = Array.from(host.querySelectorAll('[data-wh-chk]'));
        all.checked = boxes.length > 0 && boxes.every((b) => W.selected.has(Number(b.dataset.whChk)));
      }
    };
    host.querySelectorAll('[data-wh-chk]').forEach((chk) => chk.addEventListener('change', () => {
      const id = Number(chk.dataset.whChk);
      if (chk.checked) W.selected.add(id); else W.selected.delete(id);
      syncSel();
    }));
    const allChk = host.querySelector('[data-wh-chkall]');
    if (allChk) allChk.addEventListener('change', () => {
      host.querySelectorAll('[data-wh-chk]').forEach((chk) => {
        const id = Number(chk.dataset.whChk);
        chk.checked = allChk.checked;
        if (allChk.checked) W.selected.add(id); else W.selected.delete(id);
      });
      syncSel();
    });
    const bulkBtn = host.querySelector('[data-wh-act="bulk-del"]');
    if (bulkBtn) bulkBtn.addEventListener('click', () => whBulkDelete(container, tab));
    const clearBtn = host.querySelector('[data-wh-act="clear-sel"]');
    if (clearBtn) clearBtn.addEventListener('click', () => { W.selected.clear(); paintWhDyn(container); });
    host.querySelectorAll('[data-wh-edit]').forEach((b) => b.addEventListener('click', () => {
      const rec = rows.find((x) => x.id === Number(b.dataset.whEdit));
      if (rec) openWhModal(container, tab, rec);
    }));
    host.querySelectorAll('[data-wh-del]').forEach((b) => b.addEventListener('click', () => {
      const rec = rows.find((x) => x.id === Number(b.dataset.whDel));
      if (rec) whDeleteOne(container, tab, rec);
    }));
  }

  function whBulkDelete(container, tab) {
    if (!W.selected.size) { toast('请先勾选要删除的记录', 'warn'); return; }
    const label = WH_LABEL[tab];
    const ids = Array.from(W.selected);
    const all = (W.data && W.data.items) || [];
    const picked = all.filter((r) => W.selected.has(r.id));
    const sample = picked.slice(0, 6).map((r) => esc(whRowDesc(tab, r))).join('<br>');
    doubleConfirmDelete({
      title: `批量删除${label}`,
      text: `确定删除已勾选的 <b>${ids.length}</b> 条${label}吗？`,
      box: sample + (ids.length > 6 ? `<br>…等共 ${ids.length} 条` : ''),
      secondText: '这是最后一次确认。删除后数据无法恢复，库存统计将按剩余数据自动重算。',
      onConfirm: async () => {
        const r = await api(`/api/warehouse/${tab}/batch-delete`, { method: 'POST', body: { ids } });
        toast(`已删除 ${r.deleted != null ? r.deleted : ids.length} 条${label}`, 'ok');
        W.selected.clear();
      },
    }).then((ok) => { if (ok) loadWh(container); });
  }

  function whDeleteOne(container, tab, rec) {
    const label = WH_LABEL[tab];
    doubleConfirmDelete({
      title: `删除${label}`,
      text: `确定删除以下${label}吗？`,
      box: esc(whRowDesc(tab, rec)),
      secondText: '这是最后一次确认。删除后数据无法恢复，库存统计将按剩余数据自动重算。',
      onConfirm: async () => {
        await api(`${WH_EP[tab]}/${rec.id}`, { method: 'DELETE' });
        W.selected.delete(rec.id);
        toast(`${label}已删除`, 'ok');
      },
    }).then((ok) => { if (ok) loadWh(container); });
  }

  async function loadWhRefs() {
    if (W.refs) return W.refs;
    const [ir, pr] = await Promise.all([
      api('/api/warehouse/items' + qs({ company_id: App.state.companyId })),
      api('/api/projects'),
    ]);
    W.refs = { items: ir.items || [], projects: pr.projects || [] };
    return W.refs;
  }

  async function openWhModal(container, tab, rec) {
    W.refs = null;
    let refs;
    try { refs = await loadWhRefs(); } catch (e) { toast(e.message || '读取基础数据失败', 'err'); return; }
    if (tab === 'items') openWhItemModal(container, rec);
    else if (tab === 'inbound') openWhInModal(container, rec, refs);
    else if (tab === 'outbound') openWhOutModal(container, rec, refs);
  }

  function whItemField(label, name, v, type, extra) {
    let cls = 'input';
    let ex = extra || '';
    if (ex.indexOf('class="') >= 0) {
      cls = (cls + ' ' + (ex.match(/class="([^"]*)"/) || ['', ''])[1]).trim();
      ex = ex.replace(/class="[^"]*"/, '').trim();
    }
    return `<div class="field"><label>${label}</label><input class="${cls}" ${type ? `type="${type}"` : ''} name="${name}" value="${v == null ? '' : esc(v)}" ${ex}></div>`;
  }

  function openWhItemModal(container, rec) {
    const isEdit = !!rec;
    const d = rec || { wh_code: '', dept: '', unit: '', l4_code: '', l4_name: '', asset_name: '', brand: '', spec: '', category: '', measure_unit: '', purchase_qty: '', price: '', receive_date: '', shelf: '', opening_stock: 0, min_stock: 0, remark: '' };
    formModal({
      title: isEdit ? '编辑参数记录' : '新增参数记录', size: 'lg',
      html:
        `<div class="form-grid cols-3">` +
        whItemField('<span class="req">仓库编码</span>', 'wh_code', d.wh_code, '', 'maxlength="60" class="input mono" placeholder="唯一编码，如 2100101003"') +
        whItemField('所属部门', 'dept', d.dept, '', 'maxlength="80"') +
        whItemField('四级单位', 'unit', d.unit, '', 'maxlength="20"') +
        whItemField('四级编码', 'l4_code', d.l4_code, '', 'maxlength="60" class="input mono"') +
        whItemField('四级名称', 'l4_name', d.l4_name, '', 'maxlength="120"') +
        whItemField('资产名称', 'asset_name', d.asset_name, '', 'maxlength="120"') +
        whItemField('品牌', 'brand', d.brand, '', 'maxlength="80"') +
        whItemField('规格型号', 'spec', d.spec, '', 'maxlength="120"') +
        whItemField('资产类别', 'category', d.category, '', 'maxlength="60"') +
        whItemField('单位', 'measure_unit', d.measure_unit, '', 'maxlength="20" placeholder="如 个 / 台 / 米"') +
        whItemField('采购数量', 'purchase_qty', d.purchase_qty, 'number', 'step="0.01"') +
        whItemField('单价', 'price', d.price, 'number', 'step="0.01"') +
        whItemField('收货日期', 'receive_date', d.receive_date, 'date', '') +
        whItemField('货架编码', 'shelf', d.shelf, '', 'maxlength="60"') +
        whItemField('期初库存', 'opening_stock', d.opening_stock, 'number', 'step="0.01"') +
        whItemField('最低库存', 'min_stock', d.min_stock, 'number', 'step="0.01"') +
        `<div class="field span-2"><label>备注</label><input class="input" name="remark" value="${esc(d.remark || '')}" maxlength="300"></div>` +
        `</div>` +
        `<div class="hint" style="margin-top:10px">库存统计中的“库存数量”= 期初库存 + 入库合计 − 出库合计；低于最低库存时在库存统计中提示。</div>`,
      submitText: isEdit ? '保存修改' : '保存参数',
      onSubmit: async (m) => {
        const wh_code = fieldVal(m.el, 'wh_code');
        if (!wh_code) throw new Error('请填写仓库编码');
        const g = (n) => fieldVal(m.el, n);
        const payload = {
          wh_code, dept: g('dept'), unit: g('unit'), l4_code: g('l4_code'), l4_name: g('l4_name'),
          asset_name: g('asset_name'), brand: g('brand'), spec: g('spec'), category: g('category'),
          measure_unit: g('measure_unit'), purchase_qty: Number(g('purchase_qty') || 0), price: Number(g('price') || 0),
          receive_date: g('receive_date'), shelf: g('shelf'),
          opening_stock: Number(g('opening_stock') || 0), min_stock: Number(g('min_stock') || 0), remark: g('remark'),
        };
        if (isEdit) await api('/api/warehouse/items/' + rec.id, { method: 'PUT', body: payload });
        else await api('/api/warehouse/items', { method: 'POST', body: Object.assign({ company_id: App.state.companyId }, payload) });
        toast(isEdit ? '参数记录已更新' : '参数记录已新增', 'ok');
        await loadWh(container);
      },
    });
  }

  function whCodeDataList(refs, id) {
    return `<datalist id="${id}">` + (refs.items || []).map((it) =>
      `<option value="${esc(it.wh_code)}">${esc(it.asset_name || '')}${it.brand ? ' · ' + esc(it.brand) : ''}</option>`
    ).join('') + `</datalist>`;
  }

  function openWhInModal(container, rec, refs) {
    const isEdit = !!rec;
    const d = rec || { date: todayStr(), wh_code: '', qty: '', asset_name: '', brand: '', spec: '', unit: '', price: '', total: '', source: '', remark: '' };
    formModal({
      title: isEdit ? '编辑入库记录' : '新增入库记录', size: 'lg',
      html:
        `<div class="form-grid cols-3">` +
        `<div class="field"><label class="req">入库日期</label><input class="input" type="date" name="date" value="${esc(d.date || todayStr())}"></div>` +
        `<div class="field"><label class="req">仓库编码</label><input class="input mono" name="wh_code" list="dl-wh-in" value="${esc(d.wh_code || '')}" maxlength="60" autocomplete="off" placeholder="可从参数表选择">${whCodeDataList(refs, 'dl-wh-in')}</div>` +
        whItemField('数量', 'qty', d.qty, 'number', 'step="0.01"') +
        whItemField('资产名称', 'asset_name', d.asset_name, '', 'maxlength="120" placeholder="留空自动取自参数表"') +
        whItemField('品牌', 'brand', d.brand, '', 'maxlength="80"') +
        whItemField('规格型号', 'spec', d.spec, '', 'maxlength="120"') +
        whItemField('单位', 'unit', d.unit, '', 'maxlength="20"') +
        whItemField('单价', 'price', d.price, 'number', 'step="0.01" placeholder="留空取自参数表"') +
        whItemField('总价', 'total', d.total, 'number', 'step="0.01" placeholder="留空 = 数量 × 单价"') +
        whItemField('来源', 'source', d.source, '', 'maxlength="80" placeholder="如 采购 / 调拨 / 期初"') +
        `<div class="field span-2" style="grid-column:1/-1"><label>备注</label><input class="input" name="remark" value="${esc(d.remark || '')}" maxlength="300"></div>` +
        `</div>` +
        `<div class="hint" style="margin-top:10px">资产名称、品牌、规格型号、单位、单价留空时按仓库编码自动从参数表带出；总价留空自动按 数量 × 单价 计算。</div>`,
      submitText: isEdit ? '保存修改' : '保存入库记录',
      onMount: (el) => {
        const codeInput = el.querySelector('[name="wh_code"]');
        codeInput.addEventListener('change', () => {
          const it = (refs.items || []).find((x) => String(x.wh_code) === codeInput.value.trim());
          if (!it) return;
          [['asset_name', 'asset_name'], ['brand', 'brand'], ['spec', 'spec'], ['unit', 'measure_unit'], ['price', 'price']].forEach(([f, k]) => {
            const inp = el.querySelector(`[name="${f}"]`);
            if (inp && !inp.value) inp.value = it[k] == null ? '' : it[k];
          });
        });
      },
      onSubmit: async (m) => {
        const date = fieldVal(m.el, 'date');
        const wh_code = fieldVal(m.el, 'wh_code');
        if (!date) throw new Error('请选择入库日期');
        if (!wh_code) throw new Error('请填写仓库编码');
        const g = (n) => fieldVal(m.el, n);
        const payload = {
          date, wh_code, qty: Number(g('qty') || 0), asset_name: g('asset_name'), brand: g('brand'),
          spec: g('spec'), unit: g('unit'), source: g('source'), remark: g('remark'),
        };
        if (g('price') !== '') payload.price = Number(g('price'));
        if (g('total') !== '') payload.total = Number(g('total'));
        if (isEdit) await api('/api/warehouse/inbound/' + rec.id, { method: 'PUT', body: payload });
        else await api('/api/warehouse/inbound', { method: 'POST', body: Object.assign({ company_id: App.state.companyId }, payload) });
        toast(isEdit ? '入库记录已更新' : '入库记录已新增', 'ok');
        await loadWh(container);
      },
    });
  }

  function openWhOutModal(container, rec, refs) {
    const isEdit = !!rec;
    const d = rec || { date: todayStr(), wh_code: '', qty: '', picker: '', price: '', total: '', project_code: '', reason: '', remark: '' };
    const projOpts = `<option value="">不填写项目编码（可留空）</option>` + (refs.projects || []).map((p) => `<option value="${esc(p.code)}">${esc(p.code)}${p.name ? ' · ' + esc(p.name) : ''}</option>`).join('');
    formModal({
      title: isEdit ? '编辑出库记录' : '新增出库记录', size: 'lg',
      html:
        `<div class="form-grid cols-3">` +
        `<div class="field"><label class="req">出库日期</label><input class="input" type="date" name="date" value="${esc(d.date || todayStr())}"></div>` +
        `<div class="field"><label class="req">仓库编码</label><input class="input mono" name="wh_code" list="dl-wh-out" value="${esc(d.wh_code || '')}" maxlength="60" autocomplete="off" placeholder="可从参数表选择">${whCodeDataList(refs, 'dl-wh-out')}</div>` +
        whItemField('数量', 'qty', d.qty, 'number', 'step="0.01"') +
        whItemField('领料人', 'picker', d.picker, '', 'maxlength="60"') +
        `<div class="field"><label>项目编码</label><select class="select" name="project_code" data-combo>${projOpts}</select><div class="hint">可输入项目编码或名称模糊搜索；填写时必须在公司项目编码库中存在，可留空</div></div>` +
        whItemField('单价', 'price', d.price, 'number', 'step="0.01" placeholder="留空取自参数表"') +
        whItemField('总价', 'total', d.total, 'number', 'step="0.01" placeholder="留空 = 数量 × 单价"') +
        whItemField('出库原因', 'reason', d.reason, '', 'maxlength="200" placeholder="如 项目领用 / 维修"') +
        `<div class="field" style="grid-column:1/-1"><label>备注</label><input class="input" name="remark" value="${esc(d.remark || '')}" maxlength="300"></div>` +
        `</div>` +
        `<div class="hint" style="margin-top:10px">资产名称、品牌、规格型号、单位、单价留空时按仓库编码自动从参数表带出；项目编码用于出库记录按项目查询与导出。</div>`,
      submitText: isEdit ? '保存修改' : '保存出库记录',
      onMount: (el) => {
        const codeInput = el.querySelector('[name="wh_code"]');
        codeInput.addEventListener('change', () => {
          const it = (refs.items || []).find((x) => String(x.wh_code) === codeInput.value.trim());
          if (!it) return;
          const p = el.querySelector('[name="price"]');
          if (p && !p.value) p.value = it.price == null ? '' : it.price;
        });
      },
      onSubmit: async (m) => {
        const date = fieldVal(m.el, 'date');
        const wh_code = fieldVal(m.el, 'wh_code');
        const project_code = fieldVal(m.el, 'project_code');
        if (!date) throw new Error('请选择出库日期');
        if (!wh_code) throw new Error('请填写仓库编码');
        if (project_code && !(refs.projects || []).some((p) => String(p.code) === project_code)) {
          throw new Error(`项目编码“${project_code}”不在公司项目编码库中，请核对或从下拉中选择`);
        }
        const g = (n) => fieldVal(m.el, n);
        const payload = {
          date, wh_code, qty: Number(g('qty') || 0), picker: g('picker'), project_code,
          reason: g('reason'), remark: g('remark'),
        };
        if (g('price') !== '') payload.price = Number(g('price'));
        if (g('total') !== '') payload.total = Number(g('total'));
        if (isEdit) await api('/api/warehouse/outbound/' + rec.id, { method: 'PUT', body: payload });
        else await api('/api/warehouse/outbound', { method: 'POST', body: Object.assign({ company_id: App.state.companyId }, payload) });
        toast(isEdit ? '出库记录已更新' : '出库记录已新增', 'ok');
        await loadWh(container);
      },
    });
  }

  function exportWhCurrent() {
    const tab = W.tab;
    const q = { company_id: App.state.companyId };
    if (tab === 'stats') q.q = W.q;
    else if (tab === 'items') q.q = W.q;
    else {
      q.q = W.q; q.date_from = W.date_from; q.date_to = W.date_to;
      if (tab === 'outbound') q.project_code = W.project_code;
    }
    App.download('/api/export/warehouse/' + tab + qs(q)).catch((e) => toast(e.message || '导出失败', 'err'));
  }

  function openWarehouseImport(container) {
    let lastFile = null;
    let preview = null;
    const m = openModal({
      title: '导入现有仓管台账（《仓库台账》格式）', size: 'xl',
      html:
        dropZoneHtml('点击选择现有《仓库台账》Excel，或拖到此处',
          '支持 .xlsx / .xls 工作簿，自动识别“参数表 / 入库记录 / 出库记录 / 库存统计（读取期初库存与最低库存）”，其余工作表忽略',
          false, '.xlsx,.xls') +
        `<div data-wh-import-step style="margin-top:14px"></div>`,
      foot: `<button class="btn" type="button" data-close>取消</button>`,
    });
    const step = m.el.querySelector('[data-wh-import-step]');
    const zone = m.el.querySelector('[data-dropzone]');
    const input = zone.querySelector('input[type=file]');

    bindDropZone(zone, input, async (files) => {
      const file = files[0];
      if (!file) return;
      lastFile = file;
      preview = null;
      step.innerHTML = loadingHtml('正在解析《仓库台账》，请稍候…');
      m.setFoot(`<button class="btn" type="button" data-close>取消</button>`);
      const fd = new FormData();
      fd.append('file', file);
      try {
        preview = await api('/api/warehouse/import/preview', { method: 'POST', form: fd });
      } catch (e) {
        step.innerHTML = noticeHtml('danger', '解析失败：' + esc(e.message || '未知错误'));
        return;
      }
      renderPreview();
    });

    function renderPreview() {
      const c = preview.counts || {};
      if (!c.items && !c.inbound && !c.outbound) {
        step.innerHTML = noticeHtml('danger', `文件「${esc(preview.filename || '')}」中未识别到参数表 / 入库记录 / 出库记录数据，请检查是否为《仓库台账》格式。`) +
          (preview.sheets && preview.sheets.length ? `<div class="small muted">已识别工作表：${preview.sheets.map((s) => esc(s.sheet)).join('、')}</div>` : '');
        m.setFoot(`<button class="btn" type="button" data-close>取消</button>`);
        return;
      }
      const sheetRows = (preview.sheets || []).map((s) =>
        `<tr><td>${esc(s.sheet)}</td><td>${esc(s.kind || '')}</td><td class="num">${s.count || 0}</td></tr>`
      ).join('');
      const skipped = (preview.skipped_sheets || []).map((s) => esc(s.sheet || s.name || '')).join('、');
      const sample = (preview.sample && preview.sample.items || []).slice(0, 3).map((it) =>
        `<div class="small muted">· ${esc(it.wh_code || '')}　${esc(it.asset_name || '')}　${esc(it.brand || '')}　${esc(it.spec || '')}</div>`
      ).join('');
      step.innerHTML =
        noticeHtml('info', `已解析文件「<b>${esc(preview.filename || '')}</b>」：参数表 <b>${c.items || 0}</b> 条、入库记录 <b>${c.inbound || 0}</b> 条、出库记录 <b>${c.outbound || 0}</b> 条；库存统计表中的“期初库存 / 最低库存”已按仓库编码回填到参数表。`) +
        `<div class="preview-box" style="max-height:220px"><table class="tbl"><thead><tr><th>工作表</th><th>识别为</th><th class="num">条数</th></tr></thead><tbody>${sheetRows}</tbody></table></div>` +
        (sample ? `<div style="margin-top:8px"><div class="small" style="font-weight:600;margin-bottom:2px">参数表样例</div>${sample}</div>` : '') +
        (skipped ? `<div class="small muted" style="margin-top:6px">忽略的工作表：${skipped}</div>` : '') +
        `<div class="mini-title"><span>导入方式</span><span class="line"></span></div>` +
        `<div class="form-grid">` +
        `<div class="field span-2"><label class="check-line"><input type="radio" name="wh-mode" value="replace" checked> 清空当前公司已有仓管数据后导入（覆盖）</label>` +
        `<label class="check-line"><input type="radio" name="wh-mode" value="merge"> 合并导入（参数表按仓库编码更新，入库 / 出库记录追加）</label></div>` +
        `</div>` +
        `<div class="hint" style="margin-top:8px">导入到当前公司：${esc(App.companyName() || '')}</div>`;
      m.setFoot(
        `<button class="btn" type="button" data-close>取消</button>` +
        `<button class="btn primary" type="button" data-wh-commit>${ico('upload')}确认导入</button>`
      );
      const btn = m.foot.querySelector('[data-wh-commit]');
      btn.addEventListener('click', async () => {
        if (btn.disabled || !lastFile) return;
        const modeEl = step.querySelector('input[name="wh-mode"]:checked');
        const mode = modeEl ? modeEl.value : 'replace';
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner sm"></span>正在导入…';
        const fd = new FormData();
        fd.append('company_id', String(App.state.companyId));
        fd.append('mode', mode);
        fd.append('file', lastFile);
        try {
          const r = await api('/api/warehouse/import/commit', { method: 'POST', form: fd });
          toast(`导入完成：参数表 ${r.items || 0} 条、入库 ${r.inbound || 0} 条、出库 ${r.outbound || 0} 条`, 'ok');
          m.close();
          W.refs = null;
          W.selected.clear();
          W.counts = {};
          container.querySelector('#wh-tabs').querySelectorAll('.count').forEach((c) => c.remove());
          await loadWh(container);
        } catch (e) {
          btn.disabled = false;
          btn.innerHTML = ico('upload') + '确认导入';
          toast(e.message || '导入失败', 'err');
        }
      });
    }
  }

  // =====================================================================
  // 综合部 · 证书统计
  // =====================================================================
  const C = { q: '', cert_type: '', data: null, selCompany: new Set(), selPerson: new Set(), expanded: new Set() };
  let certSeq = 0;

  function certReset() {
    certSeq++;
    C.q = '';
    C.cert_type = '';
    C.data = null;
    C.selCompany.clear();
    C.selPerson.clear();
    C.expanded.clear();
  }

  function certBadge(x) {
    const map = {
      expired: ['red', '已过期'], urgent: ['gold', '临期（3个月内）'], warn: ['blue', '预警（6个月内）'],
      long: ['neutral', '长期有效'], ok: ['green', '正常'],
    };
    const p = map[x.state] || ['neutral', x.state_label || '—'];
    return `<span class="badge ${p[0]}">${esc(x.state_label || p[1])}</span>`;
  }
  function certDays(x) {
    if (x.long_term) return '<span class="muted">长期</span>';
    const d = x.days_left;
    if (d == null) return '<span class="muted">—</span>';
    if (d < 0) return `<span style="color:var(--red);font-weight:600">已过期 ${Math.abs(d)} 天</span>`;
    if (d <= 92) return `<span style="color:var(--amber);font-weight:600">剩 ${d} 天</span>`;
    return `<span class="muted">剩 ${d} 天</span>`;
  }

  // 把人员证书按人员归并：同一人（身份证号相同，无身份证号时按姓名）只占一个序号，多本证书合并在该序号下
  function certPersonGroups(persons) {
    const map = new Map();
    const out = [];
    (persons || []).forEach((r) => {
      const idc = String(r.id_card || '').replace(/\s+/g, '').toUpperCase();
      const key = idc ? ('id:' + idc) : ('name:' + String(r.name || ''));
      let g = map.get(key);
      if (!g) {
        g = { key, name: r.name || '', id_card: r.id_card || '', certs: [] };
        map.set(key, g);
        out.push(g);
      } else if (!g.id_card && r.id_card) {
        g.id_card = r.id_card;
      }
      g.certs.push(r);
    });
    return out;
  }

  async function loadCerts(container) {
    const my = ++certSeq;
    container.innerHTML = loadingHtml('正在加载证书统计…');
    let d;
    try {
      d = await api('/api/certificates' + qs({ company_id: App.state.companyId, q: C.q, cert_type: C.cert_type }));
    } catch (e) {
      if (my === certSeq) App.renderError(container, e);
      return;
    }
    if (my !== certSeq) return;
    C.data = d;
    paintCerts(container);
  }

  function paintCerts(container) {
    const d = C.data;
    if (!d) return;
    const s = d.summary || {};
    const types = d.types || [];
    const company = d.company || [];
    const persons = d.persons || [];
    const personGroups = certPersonGroups(persons);
    const pgC = paginate('cert-company', company);
    const pgP = paginate('cert-person', personGroups);
    const urgentAll = s.urgent_count || 0;
    const expiredAll = s.expired_count || 0;
    const canAdd = App.canAdd('certificates');
    const canEdit = App.canEdit('certificates');
    const canDelete = App.canDelete('certificates');

    const head =
      `<div class="page-head">` +
      `<div><div class="page-title"><span class="num-tag">综合部</span>证书统计</div>` +
      `<div class="page-desc">分公司证书与人员证书两部分，手动录入并记录有效期；同一人员多本证书合并在同一序号下，默认<b>折叠只显示第一本</b>，点“N 本”展开。到期前 6 个月预警（蓝）、3 个月内临期（黄）、已过期标红，进入本栏目时弹窗提醒。每本证书可在「扫描件」列上传附件（默认存放于 data/附件/证书/，可用环境变量 FINANCE_ATTACH_DIR 自定义附件目录）。</div></div>` +
      `<div class="page-actions">` +
      (canAdd ? `<button class="btn soft" type="button" data-cert-new="company">${ico('plus')}新增公司证书</button>` : '') +
      (canAdd ? `<button class="btn soft" type="button" data-cert-new="person">${ico('plus')}新增人员证书</button>` : '') +
      `<button class="btn gold" type="button" data-cert-export>${ico('download')}导出证书统计</button>` +
      `</div></div>`;

    const stats =
      `<div class="stat-row">` +
      `<div class="stat-card"><div class="label">证书总数</div><div class="value">${s.total_count || 0}<small> 本</small></div><div class="sub">公司证书 ${s.company_count || 0} · 人员证书 ${s.person_count || 0}${s.person_people_count ? `（${s.person_people_count} 人）` : ''}</div></div>` +
      `<div class="stat-card income"><div class="label">正常 / 长期有效</div><div class="value">${(s.ok_count || 0) + (s.long_count || 0)}<small> 本</small></div><div class="sub">正常 ${s.ok_count || 0} · 长期有效 ${s.long_count || 0}</div></div>` +
      `<div class="stat-card"><div class="label">6 个月内预警</div><div class="value">${s.warn_count || 0}<small> 本</small></div><div class="sub">到期前 6 个月开始预警</div></div>` +
      `<div class="stat-card balance"><div class="label">3 个月内临期</div><div class="value">${urgentAll}<small> 本</small></div><div class="sub">剩余 3 个月，每次进入证书统计提醒</div></div>` +
      `<div class="stat-card expense"><div class="label">已过期</div><div class="value">${expiredAll}<small> 本</small></div><div class="sub">请尽快办理延续</div></div>` +
      `</div>`;

    let alertHtml = '';
    if (urgentAll + expiredAll > 0) {
      const list = (d.urgent_items || []).slice(0, 6).map((x) => `${esc(x.name || '')}（${esc(x.expiry_date || '长期')}）`).join('、');
      alertHtml = noticeHtml('danger', `当前有 <b>${urgentAll + expiredAll}</b> 项证书将在 3 个月内到期或已过期：${list}${(d.urgent_items || []).length > 6 ? ' 等' : ''}，请及时处理。`);
    } else if (s.warn_count) {
      alertHtml = noticeHtml('warn', `有 <b>${s.warn_count}</b> 项证书将在 6 个月内到期（预警），请提前安排延续 / 继续教育等手续。`);
    }

    const toolbar =
      `<div class="toolbar">` +
      `<div class="field grow"><label>关键字</label><input class="input" id="cert-q" value="${esc(C.q)}" placeholder="证书名称 / 姓名 / 编号 / 身份证号 / 备注" autocomplete="off"></div>` +
      `<div class="field"><label>人员证书类别</label><select class="select" id="cert-type" style="width:190px"><option value="">全部类别</option>` +
      types.map((t) => `<option value="${esc(t)}" ${C.cert_type === t ? 'selected' : ''}>${esc(t)}</option>`).join('') +
      `</select></div>` +
      `<button class="btn soft" type="button" data-cert-act="query">${ico('search')}查询</button>` +
      `<button class="btn ghost" type="button" data-cert-act="reset">重置</button>` +
      `</div>`;

    function selBar(kind, sel) {
      if (!canDelete) return '';
      return (
        `<div class="sel-bar ${sel.size ? 'show' : ''}" data-cert-bar="${kind}">` +
        `<span class="sel-count">已选 <b>${sel.size}</b> 条</span><span class="spacer"></span>` +
        `<button class="btn sm danger" type="button" data-cert-bulk="${kind}">${ico('trash')}批量删除所选</button>` +
        `<button class="btn sm" type="button" data-cert-clear="${kind}">取消选择</button>` +
        `</div>`
      );
    }

    const compBody = !company.length
      ? emptyHtml('还没有公司证书', '点击右上方“新增公司证书”录入公司资质证书及有效期。', '', 'shield')
      : `<div class="table-wrap"><table class="tbl"><thead><tr>` +
        (canDelete ? `<th class="w-chk"><input type="checkbox" data-cert-all="company" aria-label="全选本页" title="全选本页"></th>` : '') +
        `<th class="w-idx">序号</th><th>证书名称</th><th>证书编号</th><th>有效期至</th><th>状态</th><th>剩余时间</th><th>备注</th><th class="right">操作</th>` +
        `</tr></thead><tbody>` +
        pgC.rows.map((r, i) =>
          `<tr data-cert-row="company-${r.id}" class="${C.selCompany.has(r.id) ? 'sel' : ''}">` +
          (canDelete ? `<td class="w-chk"><input type="checkbox" data-cert-chk="company" data-id="${r.id}" ${C.selCompany.has(r.id) ? 'checked' : ''}></td>` : '') +
          `<td class="num dim">${pgC.start + i + 1}</td><td class="wrap"><span class="strong" style="font-weight:600">${esc(r.name)}</span></td>` +
          `<td class="mono">${esc(r.cert_no) || '—'}</td>` +
          `<td class="mono nowrap">${r.long_term ? '长期有效' : esc(r.expiry_date) || '—'}</td>` +
          `<td class="nowrap">${certBadge(r)}</td><td class="nowrap small">${certDays(r)}</td>` +
          `<td class="small muted">${esc(r.remark) || '—'}</td>` +
          `<td class="ops"><button class="btn link" type="button" data-cert-att="company" data-id="${r.id}">扫描件${r.attachment_count ? `(${r.attachment_count})` : ''}</button>${canEdit ? `<button class="btn link" type="button" data-cert-edit="company" data-id="${r.id}">编辑</button>` : ''}${canDelete ? `<button class="btn link danger" type="button" data-cert-del="company" data-id="${r.id}">删除</button>` : ''}</td>` +
          `</tr>`
        ).join('') + `</tbody></table></div>` + pagerHtml(pgC);

    const personBody = !personGroups.length
      ? emptyHtml('还没有人员证书', '点击右上方“新增人员证书”录入人员证书类别、证书编号及有效期。', '', 'shield')
      : `<div class="table-wrap"><table class="tbl cert-person-tbl"><thead><tr>` +
        (canDelete ? `<th class="w-chk"><input type="checkbox" data-cert-all="person" aria-label="全选本页" title="全选本页"></th>` : '') +
        `<th class="w-idx">序号</th><th>姓名</th><th>身份证号</th><th>证书类别</th><th>证书编号</th><th>有效期至</th><th>状态</th><th>剩余时间</th><th>备注</th><th class="right">操作</th>` +
        `</tr></thead><tbody>` +
        pgP.rows.map((g, gi) => {
          const n = g.certs.length;
          const open = n > 1 && C.expanded.has(g.key);
          const shown = open ? g.certs : g.certs.slice(0, 1);
          const span = shown.length;
          return shown.map((r, ci) => {
            const first = ci === 0;
            const lead = first
              ? `<td class="num dim" rowspan="${span}">${pgP.start + gi + 1}</td>` +
                `<td class="nowrap cert-person-cell" rowspan="${span}"><span class="strong" style="font-weight:600">${esc(g.name)}</span>` +
                (n > 1 ? ` <button class="cert-toggle" type="button" data-cert-toggle="${esc(g.key)}" title="${open ? '收起该人员的其余证书，只显示第一本' : `展开查看该人员全部 ${n} 本证书（其余 ${n - 1} 本已折叠）`}" aria-expanded="${open ? 'true' : 'false'}">${open ? '收起 ▴' : `${n} 本 ▾`}</button>` : '') +
                `</td>` +
                `<td class="mono small cert-person-cell" rowspan="${span}">${esc(g.id_card) || '—'}</td>`
              : '';
            return (
              `<tr data-cert-row="person-${r.id}" data-cert-group="${esc(g.key)}" class="${C.selPerson.has(r.id) ? 'sel' : ''} ${first ? 'cert-group-first' : 'cert-subrow'}">` +
              (canDelete ? `<td class="w-chk"><input type="checkbox" data-cert-chk="person" data-id="${r.id}" ${C.selPerson.has(r.id) ? 'checked' : ''}></td>` : '') +
              lead +
              `<td class="nowrap">${esc(r.cert_type)}</td><td class="mono">${esc(r.cert_no) || '—'}</td>` +
              `<td class="mono nowrap">${r.long_term ? '长期有效' : esc(r.expiry_date) || '—'}</td>` +
              `<td class="nowrap">${certBadge(r)}</td><td class="nowrap small">${certDays(r)}</td>` +
              `<td class="small muted">${esc(r.remark) || '—'}</td>` +
              `<td class="ops"><button class="btn link" type="button" data-cert-att="person" data-id="${r.id}">扫描件${r.attachment_count ? `(${r.attachment_count})` : ''}</button>${canEdit ? `<button class="btn link" type="button" data-cert-edit="person" data-id="${r.id}">编辑</button>` : ''}${canDelete ? `<button class="btn link danger" type="button" data-cert-del="person" data-id="${r.id}">删除</button>` : ''}</td>` +
              `</tr>`
            );
          }).join('');
        }).join('') + `</tbody></table></div>` + pagerHtml(pgP);

    const compCard =
      `<div class="card"><div class="card-head"><div><div class="card-title"><span class="dot"></span>公司证书 <span class="badge outline">${s.company_count || 0} 本</span></div>` +
      `<div class="card-sub">企业资质、安全生产许可证等公司名下证书</div></div>` +
      (canAdd ? `<div class="page-actions"><button class="btn primary sm" type="button" data-cert-new="company">${ico('plus')}新增公司证书</button></div>` : '') + `</div>` +
      `<div class="card-body">${selBar('company', C.selCompany)}${compBody}</div></div>`;

    const personCard =
      `<div class="card"><div class="card-head"><div><div class="card-title"><span class="dot"></span>人员证书 <span class="badge outline">${s.person_count || 0} 本</span>${s.person_people_count ? `<span class="badge outline">${s.person_people_count} 人</span>` : ''}</div>` +
      `<div class="card-sub">建造师、安全生产考核合格证书、职称证书、八大员、特种工证书及其他证书；同一人员多本证书合并在同一序号，默认只显示第一本证书，点击“N 本”展开其余</div></div>` +
      (canAdd ? `<div class="page-actions"><button class="btn primary sm" type="button" data-cert-new="person">${ico('plus')}新增人员证书</button></div>` : '') + `</div>` +
      `<div class="card-body">${selBar('person', C.selPerson)}${personBody}</div></div>`;

    container.innerHTML = head + stats + alertHtml + toolbar + compCard + personCard;

    // 事件
    const qEl = container.querySelector('#cert-q');
    const tEl = container.querySelector('#cert-type');
    const doQuery = () => {
      C.q = (qEl.value || '').trim();
      C.cert_type = tEl.value || '';
      C.selCompany.clear(); C.selPerson.clear();
      pagerReset('cert-company'); pagerReset('cert-person');
      loadCerts(container);
    };
    container.querySelector('[data-cert-act="query"]').addEventListener('click', doQuery);
    qEl.addEventListener('keydown', (e) => { if (e.key === 'Enter') doQuery(); });
    container.querySelector('[data-cert-act="reset"]').addEventListener('click', () => {
      C.q = ''; C.cert_type = '';
      pagerReset('cert-company'); pagerReset('cert-person');
      loadCerts(container);
    });
    container.querySelector('[data-cert-export]').addEventListener('click', () => {
      App.download('/api/export/certificates' + qs({ company_id: App.state.companyId, q: C.q, cert_type: C.cert_type }))
        .catch((e) => toast(e.message || '导出失败', 'err'));
    });
    container.querySelectorAll('[data-cert-new]').forEach((b) => b.addEventListener('click', () => openCertModal(container, b.dataset.certNew, null)));

    App.bindPager(container, 'cert-company', () => paintCerts(container));
    App.bindPager(container, 'cert-person', () => paintCerts(container));
    container.querySelectorAll('[data-cert-toggle]').forEach((b) => b.addEventListener('click', () => {
      const k = b.dataset.certToggle;
      if (C.expanded.has(k)) C.expanded.delete(k); else C.expanded.add(k);
      paintCerts(container);
    }));

    const syncCert = (kind) => {
      const sel = kind === 'company' ? C.selCompany : C.selPerson;
      const bar = container.querySelector(`[data-cert-bar="${kind}"]`);
      if (bar) {
        bar.classList.toggle('show', sel.size > 0);
        const cnt = bar.querySelector('.sel-count b');
        if (cnt) cnt.textContent = sel.size;
      }
      container.querySelectorAll(`[data-cert-row^="${kind}-"]`).forEach((tr) => {
        const id = Number(tr.dataset.certRow.split('-')[1]);
        tr.classList.toggle('sel', sel.has(id));
      });
      const all = container.querySelector(`[data-cert-all="${kind}"]`);
      if (all) {
        const boxes = Array.from(container.querySelectorAll(`[data-cert-chk="${kind}"]`));
        all.checked = boxes.length > 0 && boxes.every((b) => sel.has(Number(b.dataset.id)));
      }
    };
    ['company', 'person'].forEach((kind) => {
      const sel = kind === 'company' ? C.selCompany : C.selPerson;
      container.querySelectorAll(`[data-cert-chk="${kind}"]`).forEach((chk) => chk.addEventListener('change', () => {
        const id = Number(chk.dataset.id);
        if (chk.checked) sel.add(id); else sel.delete(id);
        syncCert(kind);
      }));
      const all = container.querySelector(`[data-cert-all="${kind}"]`);
      if (all) all.addEventListener('change', () => {
        container.querySelectorAll(`[data-cert-chk="${kind}"]`).forEach((chk) => {
          const id = Number(chk.dataset.id);
          chk.checked = all.checked;
          if (all.checked) sel.add(id); else sel.delete(id);
        });
        syncCert(kind);
      });
      const bulk = container.querySelector(`[data-cert-bulk="${kind}"]`);
      if (bulk) bulk.addEventListener('click', () => certBulkDelete(container, kind, sel));
      const clear = container.querySelector(`[data-cert-clear="${kind}"]`);
      if (clear) clear.addEventListener('click', () => { sel.clear(); paintCerts(container); });
      container.querySelectorAll(`[data-cert-edit="${kind}"]`).forEach((b) => b.addEventListener('click', () => {
        const rec = (kind === 'company' ? company : persons).find((x) => x.id === Number(b.dataset.id));
        if (rec) openCertModal(container, kind, rec);
      }));
      container.querySelectorAll(`[data-cert-del="${kind}"]`).forEach((b) => b.addEventListener('click', () => {
        const rec = (kind === 'company' ? company : persons).find((x) => x.id === Number(b.dataset.id));
        if (rec) certDeleteOne(container, kind, rec, sel);
      }));
      container.querySelectorAll(`[data-cert-att="${kind}"]`).forEach((b) => b.addEventListener('click', () => {
        const rec = (kind === 'company' ? company : persons).find((x) => x.id === Number(b.dataset.id));
        if (!rec) return;
        App.openAttachmentsModal({
          ownerType: kind === 'company' ? 'cert_company' : 'cert_person',
          ownerId: rec.id,
          title: `证书扫描件 · ${certLabel(kind)}`,
          subtitle: certDesc(kind, rec),
          canUpload: canAdd,
          canDelete: canDelete,
          onChange: () => { if (container.isConnected) loadCerts(container); },
        });
      }));
    });
  }

  function certLabel(kind) { return kind === 'company' ? '公司证书' : '人员证书'; }
  function certDesc(kind, r) {
    return kind === 'company'
      ? `${r.name || ''}${r.cert_no ? ' · ' + r.cert_no : ''} · 有效期至 ${r.long_term ? '长期有效' : (r.expiry_date || '—')}`
      : `${r.name || ''} · ${r.cert_type || ''}${r.cert_no ? ' · ' + r.cert_no : ''} · 有效期至 ${r.long_term ? '长期有效' : (r.expiry_date || '—')}`;
  }

  function certDeleteOne(container, kind, rec, sel) {
    doubleConfirmDelete({
      title: `删除${certLabel(kind)}`,
      text: `确定删除以下${certLabel(kind)}吗？`,
      box: esc(certDesc(kind, rec)),
      onConfirm: async () => {
        await api(`/api/certificates/${kind}/${rec.id}`, { method: 'DELETE' });
        if (sel) sel.delete(rec.id);
        toast(`${certLabel(kind)}已删除`, 'ok');
      },
    }).then((ok) => { if (ok) loadCerts(container); });
  }

  function certBulkDelete(container, kind, sel) {
    if (!sel.size) { toast('请先勾选要删除的证书', 'warn'); return; }
    const d = C.data || {};
    const all = kind === 'company' ? (d.company || []) : (d.persons || []);
    const ids = Array.from(sel);
    const picked = all.filter((r) => sel.has(r.id));
    const sample = picked.slice(0, 6).map((r) => esc(certDesc(kind, r))).join('<br>');
    doubleConfirmDelete({
      title: `批量删除${certLabel(kind)}`,
      text: `确定删除已勾选的 <b>${ids.length}</b> 本${certLabel(kind)}吗？`,
      box: sample + (ids.length > 6 ? `<br>…等共 ${ids.length} 本` : ''),
      onConfirm: async () => {
        const r = await api(`/api/certificates/${kind}/batch-delete`, { method: 'POST', body: { ids } });
        toast(`已删除 ${r.deleted != null ? r.deleted : ids.length} 本${certLabel(kind)}`, 'ok');
        sel.clear();
      },
    }).then((ok) => { if (ok) loadCerts(container); });
  }

  function openCertModal(container, kind, rec) {
    const isEdit = !!rec;
    const types = (C.data && C.data.types) || ['建造师', '安全生产考核合格证书', '职称证书', '八大员', '特种工证书', '其他证书'];
    const isPerson = kind === 'person';
    const multi = isPerson && !isEdit;
    const hint = `<div class="hint" style="margin-top:10px">到期前 6 个月开始预警（蓝色）；剩余 3 个月为临期（黄色），已过期标红；每次进入“证书统计”栏目时会弹窗提醒 3 个月内到期或已过期的证书（仓管台账不弹窗）。</div>`;
    const certTypeOptions = (cur) => types.map((t) => `<option value="${esc(t)}" ${cur === t ? 'selected' : ''}>${esc(t)}</option>`).join('');

    function personEntryHtml(idx, v) {
      const d = v || { cert_type: types[0] || '', cert_no: '', long_term: 0, expiry_date: '', remark: '' };
      return (
        `<div class="cert-entry" data-cert-entry>` +
        `<div class="cert-entry-head"><span class="cert-entry-title">证书 <b data-cert-no>${idx}</b></span>` +
        `<button class="btn link danger" type="button" data-cert-remove>移除</button></div>` +
        `<div class="form-grid">` +
        `<div class="field"><label class="req">证书类别</label><select class="select" name="cert_type">${certTypeOptions(d.cert_type)}</select></div>` +
        `<div class="field"><label>证书编号</label><input class="input mono" name="cert_no" value="${esc(d.cert_no || '')}" maxlength="120"></div>` +
        `<div class="field"><label>有效期至</label><input class="input" type="date" name="expiry_date" value="${esc(d.expiry_date || '')}"></div>` +
        `<div class="field"><label class="check-line"><input type="checkbox" name="long_term" ${d.long_term ? 'checked' : ''}> 长期有效（无固定到期日）</label></div>` +
        `<div class="field span-2"><label>备注</label><input class="input" name="remark" value="${esc(d.remark || '')}" maxlength="300"></div>` +
        `</div>` +
        `</div>`
      );
    }

    let html, foot;
    if (isPerson) {
      const base = rec || { name: '', id_card: '' };
      html =
        `<div class="form-grid">` +
        `<div class="field"><label class="req">姓名</label><input class="input" name="name" value="${esc(base.name || '')}" maxlength="60"></div>` +
        `<div class="field"><label>身份证号</label><input class="input mono" name="id_card" value="${esc(base.id_card || '')}" maxlength="40"></div>` +
        `</div>` +
        `<div class="cert-entries" data-cert-entries>${personEntryHtml(1, rec)}</div>` +
        hint;
      if (multi) {
        foot = `<button class="btn soft left" type="button" data-cert-add>${ico('plus')}增加证书</button>` +
          `<button class="btn" type="button" data-close>取消</button>` +
          `<button class="btn primary" type="button" data-submit>保存证书</button>`;
      }
    } else {
      const d = rec || { name: '', cert_no: '', long_term: 0, expiry_date: '', remark: '' };
      html =
        `<div class="form-grid">` +
        `<div class="field span-2"><label class="req">证书名称</label><input class="input" name="name" value="${esc(d.name || '')}" maxlength="120"></div>` +
        `<div class="field"><label>证书编号</label><input class="input mono" name="cert_no" value="${esc(d.cert_no || '')}" maxlength="120"></div>` +
        `<div class="field"><label>有效期至</label><input class="input" type="date" name="expiry_date" value="${esc(d.expiry_date || '')}"></div>` +
        `<div class="field span-2"><label class="check-line"><input type="checkbox" name="long_term" ${d.long_term ? 'checked' : ''}> 长期有效（无固定到期日，无需填写有效期）</label></div>` +
        `<div class="field span-2"><label>备注</label><input class="input" name="remark" value="${esc(d.remark || '')}" maxlength="300"></div>` +
        `</div>` + hint;
    }

    formModal({
      title: isEdit ? `编辑${certLabel(kind)}` : `新增${certLabel(kind)}`, size: 'md', html, foot,
      submitText: isEdit ? '保存修改' : '保存证书',
      onMount: (el, modal) => {
        const entriesBox = el.querySelector('[data-cert-entries]');
        const syncEntry = (entry) => {
          const lt = entry.querySelector('[name="long_term"]');
          const ex = entry.querySelector('[name="expiry_date"]');
          if (!lt || !ex) return;
          ex.disabled = lt.checked;
          if (lt.checked) ex.value = '';
        };
        const renumber = () => {
          const list = Array.from(entriesBox.querySelectorAll('[data-cert-entry]'));
          list.forEach((entry, i) => {
            const no = entry.querySelector('[data-cert-no]');
            if (no) no.textContent = String(i + 1);
            const rm = entry.querySelector('[data-cert-remove]');
            if (rm) rm.hidden = list.length <= 1;
          });
        };
        entriesBox.querySelectorAll('[data-cert-entry]').forEach(syncEntry);
        renumber();
        entriesBox.addEventListener('change', (e) => {
          const t = e.target;
          if (t && t.name === 'long_term') {
            const entry = t.closest('[data-cert-entry]');
            if (entry) syncEntry(entry);
          }
        });
        entriesBox.addEventListener('click', (e) => {
          const btn = e.target && e.target.closest ? e.target.closest('[data-cert-remove]') : null;
          if (!btn) return;
          const list = entriesBox.querySelectorAll('[data-cert-entry]');
          if (list.length <= 1) return;
          const entry = btn.closest('[data-cert-entry]');
          if (entry) entry.remove();
          renumber();
        });
        const addBtn = modal && modal.foot ? modal.foot.querySelector('[data-cert-add]') : null;
        if (addBtn) {
          addBtn.addEventListener('click', () => {
            const list = entriesBox.querySelectorAll('[data-cert-entry]');
            if (list.length >= 30) { toast('一次最多录入 30 本证书', 'warn'); return; }
            entriesBox.insertAdjacentHTML('beforeend', personEntryHtml(list.length + 1));
            const added = entriesBox.querySelectorAll('[data-cert-entry]')[list.length];
            if (added) {
              syncEntry(added);
              const sel = added.querySelector('[name="cert_type"]');
              if (sel) sel.focus();
              if (added.scrollIntoView) added.scrollIntoView({ block: 'nearest' });
            }
            renumber();
          });
        }
      },
      onSubmit: async (m) => {
        const name = fieldVal(m.el, 'name');
        if (!name) throw new Error(isPerson ? '请填写姓名' : '请填写证书名称');
        if (isPerson) {
          const idCard = fieldVal(m.el, 'id_card');
          const entries = Array.from(m.el.querySelectorAll('[data-cert-entry]'));
          const certs = [];
          for (let i = 0; i < entries.length; i++) {
            const entry = entries[i];
            const certType = entry.querySelector('[name="cert_type"]').value;
            const isLong = entry.querySelector('[name="long_term"]').checked;
            const expiry = (entry.querySelector('[name="expiry_date"]').value || '').trim();
            if (!certType) throw new Error(`第 ${i + 1} 本证书：请选择证书类别`);
            if (!isLong && !expiry) throw new Error(`第 ${i + 1} 本证书：请填写有效期，或勾选“长期有效”`);
            certs.push({
              cert_type: certType,
              cert_no: (entry.querySelector('[name="cert_no"]').value || '').trim(),
              long_term: isLong ? 1 : 0,
              expiry_date: isLong ? '' : expiry,
              remark: (entry.querySelector('[name="remark"]').value || '').trim(),
            });
          }
          if (!certs.length) throw new Error('请至少填写一本证书');
          if (isEdit) {
            const payload = Object.assign({ name, id_card: idCard }, certs[0]);
            await api(`/api/certificates/person/${rec.id}`, { method: 'PUT', body: payload });
            toast('人员证书已更新', 'ok');
          } else if (certs.length === 1) {
            await api('/api/certificates/person', {
              method: 'POST',
              body: Object.assign({ company_id: App.state.companyId, name, id_card: idCard }, certs[0]),
            });
            toast('人员证书已新增', 'ok');
          } else {
            await api('/api/certificates/person/batch-create', {
              method: 'POST',
              body: { company_id: App.state.companyId, name, id_card: idCard, certs },
            });
            toast(`已新增 ${certs.length} 本人员证书`, 'ok');
          }
        } else {
          const isLong = m.el.querySelector('[name="long_term"]').checked;
          const expiry = fieldVal(m.el, 'expiry_date');
          if (!isLong && !expiry) throw new Error('请填写有效期，或勾选“长期有效”');
          const payload = {
            name, cert_no: fieldVal(m.el, 'cert_no'),
            long_term: isLong ? 1 : 0, expiry_date: isLong ? '' : expiry,
            remark: fieldVal(m.el, 'remark'),
          };
          if (isEdit) await api(`/api/certificates/company/${rec.id}`, { method: 'PUT', body: payload });
          else await api('/api/certificates/company', { method: 'POST', body: Object.assign({ company_id: App.state.companyId }, payload) });
          toast(isEdit ? '公司证书已更新' : '公司证书已新增', 'ok');
        }
        await loadCerts(container);
      },
    });
  }

  // =====================================================================
  // 系统管理 · 用户设置（仅管理员）
  // =====================================================================
  const U = { users: null, modules: null, deptOptions: [], permLevels: [], resetRequests: [], brand: null };
  const DEPT_LABEL = { finance: '财务部', business: '业务部', general: '综合部', purchase: '工程部' };
  const DEFAULT_DEPTS = ['综合部', '财务部', '采购部', '工程部', '经营部'];
  const DEFAULT_PERM_LEVELS = [
    { key: 'all', name: '全部' },
    { key: 'view', name: '只浏览' },
    { key: 'add', name: '只新增不可删除' },
  ];
  const PERM_LEVEL_NAMES = { all: '全部', view: '只浏览', add: '只新增不可删除' };
  let usersSeq = 0;

  function usersReset() { usersSeq++; U.users = null; U.modules = null; U.deptOptions = []; U.permLevels = []; U.resetRequests = []; U.brand = null; }

  async function loadUsers(container) {
    const my = ++usersSeq;
    container.innerHTML = loadingHtml('正在加载用户列表…');
    let d;
    let b = null;
    try {
      d = await api('/api/auth/users');
      try { b = await api('/api/settings/brand'); } catch (e) { b = null; }
    } catch (e) {
      if (my === usersSeq) App.renderError(container, e);
      return;
    }
    if (my !== usersSeq) return;
    U.users = d.users || [];
    U.modules = d.modules || [];
    U.deptOptions = (d.dept_options && d.dept_options.length) ? d.dept_options : DEFAULT_DEPTS.slice();
    U.permLevels = (d.perm_levels && d.perm_levels.length) ? d.perm_levels : DEFAULT_PERM_LEVELS.slice();
    U.resetRequests = d.reset_requests || [];
    U.brand = b || null;
    paintUsers(container);
  }

  function moduleNames(keys) {
    const mods = U.modules || [];
    const map = {};
    mods.forEach((m) => { map[m.key] = m.name; });
    return (keys || []).map((k) => map[k] || k);
  }

  function permLevelName(lv) { return PERM_LEVEL_NAMES[lv] || '全部'; }

  function collectPerms(el) {
    const out = {};
    el.querySelectorAll('input[name="perm"]:checked').forEach((cb) => {
      const sel = el.querySelector(`select[data-perm-level="${cb.value}"]`);
      out[cb.value] = sel ? sel.value : 'all';
    });
    return out;
  }

  function brandCardHtml() {
    const bd = U.brand || App.state.brand || {};
    return (
      `<div class="card brand-card" id="brand-card">` +
      `<div class="mini-title"><span>公司名称与图标</span><span class="line"></span></div>` +
      `<div class="brand-setting">` +
      `<div class="brand-logo-box"><img id="brand-logo-preview" src="${esc(bd.logo_url || '/static/img/logo.png')}" alt="公司图标"></div>` +
      `<div class="brand-setting-main">` +
      `<div class="form-grid">` +
      `<div class="field"><label>公司名称（登录页左上角显示）</label><input class="input" id="brand-company-name" maxlength="40" value="${esc(bd.company_name || '')}" placeholder="例如 安徽交科智能科技有限公司"></div>` +
      `<div class="field"><label>公司简称（首页左上角显示）</label><input class="input" id="brand-short-name" maxlength="20" value="${esc(bd.short_name || '')}" placeholder="例如 安徽交科"></div>` +
      `</div>` +
      `<div class="brand-setting-actions">` +
      `<button class="btn soft sm" type="button" data-brand-act="logo">${ico('upload')}选择图标</button>` +
      `<button class="btn ghost sm" type="button" data-brand-act="logo-reset">${ico('refresh')}恢复默认图标</button>` +
      `<span class="small muted">支持 PNG / JPG / WebP / GIF / BMP，建议方形，不超过 2MB；保存后登录页左上角图标与公司名称同步改变。</span>` +
      `<input type="file" id="brand-logo-file" accept="image/png,image/jpeg,image/webp,image/gif,image/bmp" hidden>` +
      `</div>` +
      `</div>` +
      `<button class="btn primary brand-save-btn" type="button" data-brand-act="save">保存名称</button>` +
      `</div></div>`
    );
  }

  function bindBrandCard(container) {
    const card = container.querySelector('#brand-card');
    if (!card) return;
    const fileInput = card.querySelector('#brand-logo-file');
    const preview = card.querySelector('#brand-logo-preview');
    const applyResp = (r) => {
      if (!r) return;
      const next = { company_name: r.company_name, short_name: r.short_name, logo_url: r.logo_url };
      if (App.applyBrand) App.applyBrand(next);
      if (preview && next.logo_url) preview.src = next.logo_url;
      if (U.brand) U.brand = Object.assign({}, U.brand, next);
    };
    card.querySelector('[data-brand-act="logo"]').addEventListener('click', () => fileInput.click());
    fileInput.addEventListener('change', async () => {
      const f = fileInput.files && fileInput.files[0];
      if (!f) return;
      if (f.size > 2 * 1024 * 1024) { toast('图标文件不能超过 2MB，请压缩后再选择', 'warn'); fileInput.value = ''; return; }
      const fd = new FormData();
      fd.append('file', f);
      try {
        const r = await api('/api/settings/brand/logo', { method: 'POST', form: fd });
        applyResp(r);
        toast('公司图标已更新，登录页左上角同步改变', 'ok');
      } catch (e) {
        toast(e.message || '图标上传失败', 'err');
      }
      fileInput.value = '';
    });
    card.querySelector('[data-brand-act="logo-reset"]').addEventListener('click', async () => {
      try {
        const r = await api('/api/settings/brand/logo', { method: 'DELETE' });
        applyResp(r);
        toast('已恢复默认图标', 'ok');
      } catch (e) {
        toast(e.message || '恢复默认图标失败', 'err');
      }
    });
    card.querySelector('[data-brand-act="save"]').addEventListener('click', async () => {
      const company_name = (card.querySelector('#brand-company-name').value || '').trim();
      const short_name = (card.querySelector('#brand-short-name').value || '').trim();
      if (!company_name) { toast('请填写公司名称', 'warn'); return; }
      if (short_name.length > 20) { toast('公司简称最多 20 个字符', 'warn'); return; }
      if (!short_name) { toast('请填写公司简称', 'warn'); return; }
      const btn = card.querySelector('[data-brand-act="save"]');
      btn.disabled = true;
      try {
        const r = await api('/api/settings/brand', { method: 'POST', body: { company_name, short_name } });
        applyResp(r);
        toast('公司名称与简称已保存，登录页左上角同步改变', 'ok');
      } catch (e) {
        toast(e.message || '保存失败', 'err');
      } finally {
        btn.disabled = false;
      }
    });
  }

  function paintUsers(container) {
    const users = U.users || [];
    const mods = U.modules || [];
    const reqs = U.resetRequests || [];
    const head =
      `<div class="page-head">` +
      `<div><div class="page-title"><span class="num-tag">系统管理</span>用户设置</div>` +
      `<div class="page-desc">管理员可新增普通用户，设置所属部门（可多选）与职务，并分配可访问模块及权限级别（全部 / 只浏览 / 只新增不可删除）；未开通的模块在侧栏隐藏且接口拒绝访问，审批模块默认对所有登录用户开放。管理员创建账号或重置密码时设置的均为<b>初始密码</b>，用户首次登录后须重新设置。点击用户行的「登录记录」可查看该用户最近 10 次登录时间与 IP（成功、失败都记录，按登录时间倒序）。</div></div>` +
      `<div class="page-actions">` +
      `<button class="btn soft" type="button" data-users-act="refresh">${ico('refresh')}刷新</button>` +
      `<button class="btn primary" type="button" data-users-act="new">${ico('plus')}新增普通用户</button>` +
      `</div></div>`;
    const notice = noticeHtml('info',
      `部门可选：${(U.deptOptions.length ? U.deptOptions : DEFAULT_DEPTS).join('、')}（可多选）；职务可自定义填写，用于审批流程与首页展示。普通用户只能看到管理员分配的部门与模块，首页只展示有权限的部门概览与待办（财务部待办仅推送给管理员或所属部门含「财务部」的用户）；权限修改后即时生效。模块权限级别：<b>全部</b>＝可查看、新增、修改、删除；<b>只浏览</b>＝只能查看、导出、打印，不能新增/修改/删除；<b>只新增不可删除</b>＝可查看、新增/导入/上传新记录，不能修改已有记录、不能删除（含批量删除、覆盖导入）。普通用户忘记密码时可在登录页点击「忘记密码」提交申请，管理员在本页看到申请后为其重新设置新的初始密码，用户用新密码登录后需再次重新设置登录密码。`);
    const reqHtml = reqs.length
      ? `<div class="card"><div class="mini-title"><span>密码重置申请（${reqs.length}）</span><span class="line"></span></div>` +
        `<div class="hint" style="margin-bottom:10px">以下普通用户在登录页点击了「忘记密码」，请点击「重置登录密码」为其设置新的初始密码（重置后用户登录须再次重新设置登录密码）；也可点击「忽略」不处理。</div>` +
        `<div class="table-wrap"><table class="tbl"><thead><tr><th>用户名</th><th>申请时间</th><th class="right">操作</th></tr></thead><tbody>` +
        reqs.map((r) => (
          `<tr><td><span class="strong" style="font-weight:600">${esc(r.username)}</span></td>` +
          `<td class="small muted nowrap">${esc((r.created_at || '').slice(0, 16))}</td>` +
          `<td class="ops">` +
          `<button class="btn link" type="button" data-reset-user="${r.user_id}">重置登录密码</button>` +
          `<button class="btn link danger" type="button" data-reset-dismiss="${r.id}">忽略</button>` +
          `</td></tr>`
        )).join('') +
        `</tbody></table></div></div>`
      : '';
    const tableHtml =
      `<div class="table-wrap"><table class="tbl"><thead><tr>` +
      `<th class="w-idx">序号</th><th>用户名</th><th>角色</th><th>部门 / 职务</th><th>可访问模块</th><th>最近登录</th><th>创建时间</th><th>更新时间</th><th class="right">操作</th>` +
      `</tr></thead><tbody>` +
      users.map((u, i) => {
        const isAdmin = u.role === 'admin';
        const lvMap = u.permission_levels || {};
        const names = isAdmin ? mods.map((m) => m.name) : moduleNames(u.permissions || []);
        const chips = isAdmin
          ? `<span class="badge income">全部模块（${mods.length} 个）</span>`
          : (names.length
              ? `<div class="user-perm-badges">` + (u.permissions || []).map((k) => {
                  const nm = mods.find((m) => m.key === k);
                  const lv = lvMap[k] || 'all';
                  return `<span class="badge outline perm-badge perm-${esc(lv)}">${esc(nm ? nm.name : k)} · ${esc(permLevelName(lv))}</span>`;
                }).join('') + `</div>`
              : `<span class="muted small">未分配模块</span>`);
        const deptChips = (u.departments || []).length
          ? `<div class="user-dept-badges">` + (u.departments || []).map((dp) => `<span class="badge blue">${esc(dp)}</span>`).join('') + `</div>`
          : `<span class="muted small">未设置部门</span>`;
        const titleText = u.title ? `<div class="small user-title">${esc(u.title)}</div>` : `<div class="small muted">未填写职务</div>`;
        const lastLog = (u.login_logs || [])[0];
        const lastLogHtml = lastLog
          ? `<div class="small nowrap">${esc((lastLog.created_at || '').slice(0, 16))} <span class="badge ${lastLog.success ? 'green' : 'red'}">${lastLog.success ? '成功' : '失败'}</span></div>` +
            `<div class="small muted mono nowrap">${esc(lastLog.ip || '—')}</div>`
          : `<span class="muted small">暂无记录</span>`;
        return (
          `<tr>` +
          `<td class="num dim">${i + 1}</td>` +
          `<td><span class="strong" style="font-weight:600">${esc(u.username)}</span>${(!isAdmin && u.must_change_password) ? ` <span class="badge gold" title="当前为初始密码，用户登录后需重新设置登录密码">待重新设置密码</span>` : ''}</td>` +
          `<td><span class="badge ${isAdmin ? 'gold' : 'neutral'}">${isAdmin ? '管理员' : '普通用户'}</span></td>` +
          `<td>${deptChips}${titleText}</td>` +
          `<td>${chips}</td>` +
          `<td>${lastLogHtml}</td>` +
          `<td class="small muted nowrap">${esc((u.created_at || '').slice(0, 16))}</td>` +
          `<td class="small muted nowrap">${esc((u.updated_at || '').slice(0, 16))}</td>` +
          `<td class="ops">` +
          `<button class="btn link" type="button" data-user-logs="${u.id}">登录记录</button>` +
          (isAdmin
            ? `<button class="btn link" type="button" data-user-edit="${u.id}">编辑部门 / 职务</button><span class="small muted" style="margin-left:10px">密码在右上角修改</span>`
            : `<button class="btn link" type="button" data-user-edit="${u.id}">编辑用户</button><button class="btn link danger" type="button" data-user-del="${u.id}">删除</button>`) +
          `</td></tr>`
        );
      }).join('') +
      `</tbody></table></div>`;
    container.innerHTML = head + notice + brandCardHtml() + reqHtml + `<div class="card">${tableHtml}</div>`;

    bindBrandCard(container);
    container.querySelector('[data-users-act="refresh"]').addEventListener('click', () => loadUsers(container));
    container.querySelector('[data-users-act="new"]').addEventListener('click', () => openUserModal(container, null));
    container.querySelectorAll('[data-reset-user]').forEach((b) => b.addEventListener('click', () => {
      const rec = users.find((x) => x.id === Number(b.dataset.resetUser));
      if (rec) openUserModal(container, rec, { focusPassword: true });
    }));
    container.querySelectorAll('[data-reset-dismiss]').forEach((b) => b.addEventListener('click', () => {
      confirm({
        title: '忽略密码重置申请', okText: '确认忽略',
        text: '忽略后不会重置该用户的密码；用户仍可在登录页再次点击「忘记密码」重新提交申请。',
        onOk: async () => {
          await api('/api/auth/reset-requests/' + b.dataset.resetDismiss + '/dismiss', { method: 'POST' });
          toast('已忽略该密码重置申请', 'ok');
          await loadUsers(container);
        },
      });
    }));
    container.querySelectorAll('[data-user-edit]').forEach((b) => b.addEventListener('click', () => {
      const rec = users.find((x) => x.id === Number(b.dataset.userEdit));
      if (rec) openUserModal(container, rec);
    }));
    container.querySelectorAll('[data-user-logs]').forEach((b) => b.addEventListener('click', () => {
      const rec = users.find((x) => x.id === Number(b.dataset.userLogs));
      if (rec) openLoginLogsModal(rec);
    }));
    container.querySelectorAll('[data-user-del]').forEach((b) => b.addEventListener('click', () => {
      const rec = users.find((x) => x.id === Number(b.dataset.userDel));
      if (!rec) return;
      confirm({
        title: '删除普通用户', danger: true, okText: '确认删除',
        text: `确定删除用户「<b>${esc(rec.username)}</b>」吗？删除后该用户将无法登录，已分配的模块权限一并清除。`,
        onOk: async () => {
          await api('/api/auth/users/' + rec.id, { method: 'DELETE' });
          toast('用户已删除', 'ok');
          await loadUsers(container);
        },
      });
    }));
  }

  function openLoginLogsModal(u) {
    const logs = u.login_logs || [];
    const body = logs.length
      ? `<div class="table-wrap"><table class="tbl"><thead><tr>` +
        `<th class="w-idx">序号</th><th>登录时间</th><th>结果</th><th>IP</th><th>说明</th>` +
        `</tr></thead><tbody>` +
        logs.map((l, i) =>
          `<tr>` +
          `<td class="num dim">${i + 1}</td>` +
          `<td class="mono nowrap">${esc(l.created_at || '')}</td>` +
          `<td class="nowrap"><span class="badge ${l.success ? 'green' : 'red'}">${l.success ? '成功' : '失败'}</span></td>` +
          `<td class="mono nowrap">${esc(l.ip || '—')}</td>` +
          `<td class="small muted">${esc(l.reason || '—')}</td>` +
          `</tr>`
        ).join('') +
        `</tbody></table></div>`
      : `<div class="hint" style="padding:14px 0">该用户暂无登录记录。</div>`;
    openModal({
      title: `登录记录 · ${esc(u.username)}`,
      size: 'lg',
      html: `<div class="hint" style="margin-bottom:10px">按登录时间倒序；成功与失败都记录，每个用户仅保留最近 10 条。</div>` + body,
      foot: `<button class="btn primary" type="button" data-close>关闭</button>`,
    });
  }

  function openUserModal(container, rec, opts) {
    const isEdit = !!rec;
    const focusPw = !!(opts && opts.focusPassword);
    const isAdminRow = isEdit && rec.role === 'admin';
    const mods = U.modules || [];
    const deptOpts = U.deptOptions && U.deptOptions.length ? U.deptOptions : DEFAULT_DEPTS;
    const has = new Set(isEdit ? (rec.permissions || []) : []);
    const lvMap = isEdit ? (rec.permission_levels || {}) : {};
    const levelOpts = U.permLevels && U.permLevels.length ? U.permLevels : DEFAULT_PERM_LEVELS;
    const hasDept = new Set(isEdit ? (rec.departments || []) : []);
    const groups = isAdminRow ? '' : ['finance', 'purchase', 'business', 'general'].map((dept) => {
      const arr = mods.filter((m) => m.dept === dept && !m.public);
      if (!arr.length) return '';
      return (
        `<div class="perm-group"><div class="perm-group-title">${DEPT_LABEL[dept] || dept}</div><div class="perm-list">` +
        arr.map((m) => {
          const checked = has.has(m.key);
          const lv = lvMap[m.key] || 'all';
          return (
            `<div class="perm-row" data-perm-row="${esc(m.key)}">` +
            `<label class="check-line"><input type="checkbox" name="perm" value="${esc(m.key)}" ${checked ? 'checked' : ''}> ${esc(m.name)}</label>` +
            `<select class="select perm-level" name="perm_level" data-perm-level="${esc(m.key)}" ${checked ? '' : 'disabled'} title="选择「${esc(m.name)}」模块的权限级别">` +
            levelOpts.map((x) => `<option value="${esc(x.key)}" ${x.key === lv ? 'selected' : ''}>${esc(x.name)}</option>`).join('') +
            `</select></div>`
          );
        }).join('') +
        `</div></div>`
      );
    }).join('');
    const permSection = isAdminRow ? '' : (
      `<div class="mini-title"><span>可访问模块与权限级别</span><span class="line"></span></div>` +
      `<div class="perm-groups">${groups}</div>` +
      `<div class="hint" style="margin-top:8px">勾选模块后请选择该模块的权限级别：<b>全部</b>＝可查看、新增、修改、删除；<b>只浏览</b>＝只能查看、导出、打印；<b>只新增不可删除</b>＝可查看、新增/导入/上传新记录，不能修改已有记录、不能删除。未勾选的模块不会出现在其侧栏中，直接调用接口也会被拒绝。审批模块（付款申请 / 开票申请 / 保证金申请 / 采购申请）默认对所有登录用户开放，无需勾选。管理员默认拥有全部模块。</div>`
    );
    const deptChecks = deptOpts.map((dp) =>
      `<label class="check-line"><input type="checkbox" name="dept" value="${esc(dp)}" ${hasDept.has(dp) ? 'checked' : ''}> ${esc(dp)}</label>`
    ).join('');
    formModal({
      title: isEdit ? (isAdminRow ? '编辑管理员部门 / 职务' : (focusPw ? `重置登录密码 · ${esc(rec.username)}` : `编辑用户 · ${esc(rec.username)}`)) : '新增普通用户', size: 'lg',
      html:
        (isAdminRow
          ? `<div class="notice info">${ico('info')}<div>管理员账号的用户名与密码请在右上角账号菜单中修改；此处可设置管理员的所属部门与职务。</div></div>`
          : (focusPw ? `<div class="notice warn">${ico('alert')}<div>用户 <b>${esc(rec.username)}</b> 已提交「忘记密码」申请，请为其设置新的登录密码（作为<b>初始密码</b>）。用户使用新密码登录后，系统会要求其再次重新设置登录密码。</div></div>` : '') +
            `<div class="form-grid">` +
            `<div class="field"><label class="req">用户名</label><input class="input" name="username" value="${esc(isEdit ? rec.username : '')}" ${isEdit ? 'disabled' : ''} maxlength="32" placeholder="2–32 个字符，不含空格" autocomplete="off"></div>` +
            `<div class="field"><label${isEdit && !focusPw ? '' : ' class="req"'}>${isEdit ? '重置登录密码（留空不修改，重置后为初始密码）' : '初始登录密码'}</label><input class="input" type="password" name="password" maxlength="64" placeholder="${isEdit ? '留空不修改；重置后为初始密码' : '至少 6 位，首次登录时需重新设置'}" autocomplete="new-password"></div>` +
            `<div class="field"><label>确认密码</label><input class="input" type="password" name="confirm" maxlength="64" placeholder="再输入一次密码" autocomplete="new-password"></div>` +
            `<div class="hint" style="grid-column:1/-1">管理员设置的密码为<b>初始密码</b>：普通用户首次登录时须重新设置登录密码后才能使用系统；管理员重置密码后，用户用新的初始密码登录时同样须再次重新设置登录密码。</div>` +
            `</div>`) +
        `<div class="mini-title"><span>部门与职务</span><span class="line"></span></div>` +
        `<div class="form-grid">` +
        `<div class="field span-2"><label>所属部门（可多选）</label><div class="dept-checks">${deptChecks}</div><div class="hint">可同时属于多个部门（如 财务部 + 采购部）；财务部待办仅推送给管理员或所属部门含「财务部」的用户。</div></div>` +
        `<div class="field"><label>职务</label><input class="input" name="title" maxlength="40" value="${esc(isEdit ? rec.title || '' : '')}" placeholder="可自定义填写，如 出纳 / 项目经理 / 总经理"><div class="hint">最多 40 个字符</div></div>` +
        `</div>` +
        permSection,
      submitText: isEdit ? '保存修改' : '创建用户',
      onMount: (el) => {
        el.querySelectorAll('input[name="perm"]').forEach((cb) => {
          const sel = el.querySelector(`select[data-perm-level="${cb.value}"]`);
          if (!sel) return;
          cb.addEventListener('change', () => {
            sel.disabled = !cb.checked;
            if (cb.checked && !sel.value) sel.value = 'all';
          });
        });
        if (focusPw) {
          const pwEl = el.querySelector('input[name="password"]');
          if (pwEl) setTimeout(() => pwEl.focus(), 80);
        }
      },
      onSubmit: async (m) => {
        const departments = Array.from(m.el.querySelectorAll('input[name="dept"]:checked')).map((x) => x.value);
        const title = fieldVal(m.el, 'title');
        const pwEl = m.el.querySelector('[name="password"]');
        const cfEl = m.el.querySelector('[name="confirm"]');
        const pw = pwEl ? pwEl.value : '';
        const confirmPw = cfEl ? cfEl.value : '';
        if (pw || confirmPw) {
          if (pw.length < 6) throw new Error('密码至少 6 位');
          if (pw !== confirmPw) throw new Error('两次输入的密码不一致');
        }
        if (focusPw && !pw) throw new Error('请输入新的登录密码（作为初始密码）');
        if (isAdminRow) {
          await api('/api/auth/users/' + rec.id, { method: 'PUT', body: { departments, title } });
          toast('管理员部门 / 职务已更新', 'ok');
        } else if (isEdit) {
          const perms = collectPerms(m.el);
          const payload = { permissions: perms, departments, title };
          if (pw) { payload.password = pw; payload.confirm = confirmPw; }
          await api('/api/auth/users/' + rec.id, { method: 'PUT', body: payload });
          toast(pw ? '用户信息已更新，登录密码已重置为初始密码（用户登录后需重新设置）' : '用户信息已更新', 'ok');
        } else {
          const username = fieldVal(m.el, 'username');
          if (!username) throw new Error('请填写用户名');
          if (!pw) throw new Error('请设置初始登录密码');
          const perms = collectPerms(m.el);
          await api('/api/auth/users', { method: 'POST', body: { username, password: pw, confirm: confirmPw, permissions: perms, departments, title } });
          toast('普通用户已创建（初始密码，用户首次登录需重新设置登录密码）', 'ok');
        }
        await loadUsers(container);
      },
    });
  }

  App.Pages.warehouse = { render: renderWarehouse, reset: whReset };
  App.Pages.certificates = { render: loadCerts, reset: certReset };
  App.Pages.users = { render: loadUsers, reset: usersReset };
})();
