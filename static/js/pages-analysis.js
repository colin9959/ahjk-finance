/* 模块 02 / 05 / 06 / 07 / 08：报销登记、供应商库、项目回款统计、保证金查询、汇总查询统计 */
(function () {
  'use strict';
  const { api, esc, fmtNum, toast, ico, qs, loadingHtml, emptyHtml, noticeHtml, rangeFieldHtml, quickRangeHtml, bindRange,
    debounce, openModal, openDrawer, confirm, formModal, todayStr, fieldVal, typeOptions, typeBadge, amtCell, progressHtml } = App;

  function numTd(v, extraCls) {
    const n = Number(v || 0);
    if (!n) return `<td class="${extraCls || ''}"><span class="z">—</span></td>`;
    return `<td class="${extraCls || ''}">${fmtNum(n)}</td>`;
  }
  function pctCell(v) {
    const n = Number(v || 0);
    if (!n) return '<span class="z">—</span>';
    return (n * 100).toFixed(1) + '%';
  }
  function openAccName(a) {
    return (a.bank_name || '') + (a.account_name ? ' · ' + a.account_name : '');
  }

  // ==========================================================================
  // 模块 05：供应商库
  // ==========================================================================
  const PT_DEFAULT_SORT = { sort: 'invoice_amount', order: 'desc' };
  const pt = { filters: { date_from: '', date_to: '', q: '', ...PT_DEFAULT_SORT }, data: null };
  let ptSeq = 0;

  function ptReset() { pt.filters = { date_from: '', date_to: '', q: '', ...PT_DEFAULT_SORT }; pt.data = null; }

  function partySortTh(label, field) {
    const active = pt.filters.sort === field;
    const arrow = active ? (pt.filters.order === 'asc' ? '▲' : '▼') : '⇅';
    return `<th class="num sortable${active ? ' active' : ''}" data-sort="${field}" title="点击按${label}排序（正序 / 倒序切换）"><span class="sort-label">${label}</span><span class="sort-ico">${arrow}</span></th>`;
  }

  async function renderParties(container) {
    container.innerHTML = loadingHtml('正在加载供应商库…');
    await loadParties(container, true);
  }

  async function loadParties(container, full) {
    const seq = ++ptSeq;
    const f = pt.filters;
    let res;
    try {
      res = await api('/api/parties' + qs({ company_id: App.state.companyId, date_from: f.date_from, date_to: f.date_to, q: f.q, sort: f.sort, order: f.order }));
    } catch (e) { if (seq === ptSeq) App.renderError(container, e); return; }
    if (seq !== ptSeq) return;
    pt.data = res;
    if (full) paintParties(container);
    else paintPartiesDyn(container);
  }

  function paintParties(container) {
    const f = pt.filters;
    container.innerHTML =
      `<div class="page-head">` +
      `<div><div class="page-title"><span class="num-tag">06</span>供应商库</div>` +
      `<div class="page-desc">由进项成本发票的销售方建立，自动关联流水表交易方名称；点击“对账”查看发票明细与流水（自动过滤“往来”“工程款”类型），可手动关联流水或取消自动关联。“欠款金额”= 进项发票金额 − 流水支出 + 流水收入；表头可点击切换正序 / 倒序排序。</div></div>` +
      `<div class="page-actions"><button class="btn gold" type="button" data-act="export">${ico('download')}导出 Excel</button></div>` +
      `</div>` +
      `<div class="toolbar" id="pt-filters">` +
      rangeFieldHtml(f, '日期区间') + quickRangeHtml(f) +
      `<div class="field grow"><label>关键字</label><input class="input" data-f="q" value="${esc(f.q)}" placeholder="搜索供应商名称 / 交易方名称，回车查询"></div>` +
      `<button class="btn soft" type="button" data-act="query">${ico('search')}查询</button>` +
      `<button class="btn ghost" type="button" data-act="reset">重置</button>` +
      `</div>` +
      `<div id="pt-dyn"></div>`;

    container.querySelector('[data-act="export"]').addEventListener('click', () => {
      const q = qs({ company_id: App.state.companyId, date_from: f.date_from, date_to: f.date_to, q: f.q, sort: f.sort, order: f.order });
      App.download('/api/export/parties' + q).catch((e) => toast(e.message, 'err'));
    });
    bindRange(container, pt.filters, () => { App.pagerReset('parties'); App.pagerReset('parties-noinv'); loadParties(container, false); });
    const qInput = container.querySelector('[data-f="q"]');
    qInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); pt.filters.q = qInput.value.trim(); App.pagerReset('parties'); App.pagerReset('parties-noinv'); loadParties(container, false); } });
    qInput.addEventListener('input', debounce(() => { pt.filters.q = qInput.value.trim(); App.pagerReset('parties'); App.pagerReset('parties-noinv'); loadParties(container, false); }, 400));
    container.querySelector('[data-act="query"]').addEventListener('click', () => { pt.filters.q = qInput.value.trim(); App.pagerReset('parties'); App.pagerReset('parties-noinv'); loadParties(container, false); });
    container.querySelector('[data-act="reset"]').addEventListener('click', () => { pt.filters = { date_from: '', date_to: '', q: '', ...PT_DEFAULT_SORT }; App.pagerReset('parties'); App.pagerReset('parties-noinv'); loadParties(container, true); });
    paintPartiesDyn(container);
  }

  function paintPartiesDyn(container) {
    const host = container.querySelector('#pt-dyn');
    if (!host || !pt.data) return;
    const d = pt.data;
    const s = d.summary || {};
    const entities = d.entities || [];
    const noInv = d.no_invoice || [];
    const pgEnt = App.paginate('parties', entities);
    const pgNo = App.paginate('parties-noinv', noInv);

    let html =
      `<div class="stat-row">` +
      `<div class="stat-card"><div class="label">供应商单位数</div><div class="value">${s.entity_count}<small> 家</small></div><div class="sub">进项发票共 ${s.invoice_count} 张</div></div>` +
      `<div class="stat-card net"><div class="label">进项发票金额合计</div><div class="value"><small>¥</small>${fmtNum(s.invoice_amount)}</div><div class="sub">按开票日期落入统计区间</div></div>` +
      `<div class="stat-card income"><div class="label">关联流水</div><div class="value">${s.flow_count}<small> 笔</small></div><div class="sub">收入 ¥${fmtNum(s.flow_income)} · 支出 ¥${fmtNum(s.flow_expense)}</div></div>` +
      `<div class="stat-card expense"><div class="label">欠款金额合计</div><div class="value"><small>¥</small>${fmtNum(s.debt_amount)}</div><div class="sub">进项发票金额 − 流水支出 + 流水收入</div></div>` +
      `<div class="stat-card"><div class="label">无发票交易方</div><div class="value">${s.no_invoice_count}<small> 个</small></div><div class="sub">涉及支出流水 ¥${fmtNum(s.no_invoice_amount)}</div></div>` +
      `</div>`;

    html +=
      `<div class="card"><div class="card-head"><div><div class="card-title"><span class="dot"></span>供应商单位</div>` +
      `<div class="card-sub">按供应商单位汇总进项发票、流水与欠款；表头可点击切换正序 / 倒序排序</div></div>` +
      `<span class="badge outline">${entities.length} 家</span></div><div class="card-body flush">`;
    if (!entities.length) {
      html += emptyHtml('暂无供应商', '导入或新增进项成本发票后，销售方单位会自动进入供应商库。', '', 'building');
    } else {
      html +=
        `<div class="table-wrap"><table class="tbl"><thead><tr>` +
        `<th>单位名称</th><th class="num">发票张数</th>${partySortTh('进项发票金额', 'invoice_amount')}<th class="num">税额</th><th class="num">关联流水笔数</th><th class="num">流水收入</th>${partySortTh('流水支出', 'flow_expense')}${partySortTh('欠款金额', 'debt_amount')}<th class="right">操作</th>` +
        `</tr></thead><tbody>` +
        pgEnt.rows.map((e) =>
          `<tr>` +
          `<td class="wrap"><span class="strong" style="font-weight:600">${esc(e.name)}</span></td>` +
          `<td class="num">${e.invoice_count}</td>` +
          `<td class="num">${fmtNum(e.invoice_amount)}</td>` +
          `<td class="num">${fmtNum(e.tax_amount)}</td>` +
          `<td class="num">${e.flow_count ? e.flow_count : '<span class="num-zero">0</span>'}</td>` +
          amtCell(e.flow_income, 'income') +
          amtCell(e.flow_expense, 'expense') +
          `<td class="num ${Number(e.debt_amount || 0) > 0.005 ? 'expense' : ''}" title="欠款金额 = 进项发票金额 − 流水支出 + 流水收入">${fmtNum(e.debt_amount)}</td>` +
          `<td class="ops"><button class="btn link" type="button" data-flows="${esc(e.name)}">对账</button></td>` +
          `</tr>`
        ).join('') +
        `</tbody></table></div>` + App.pagerHtml(pgEnt);
    }
    html += `</div></div>`;

    // 无发票交易方
    html +=
      `<div class="card"><div class="card-head"><div><div class="card-title"><span class="dot" style="background:var(--gold)"></span>无发票交易方</div>` +
      `<div class="card-sub">有支出流水但无对应进项发票销售方的交易方（已过滤往来、工程款类型）</div></div>` +
      `<span class="badge gold">${noInv.length} 个 · 涉及支出流水 ¥${fmtNum(s.no_invoice_amount)}</span></div><div class="card-body flush">`;
    if (!noInv.length) {
      html += emptyHtml('没有无发票交易方', '统计区间内所有有支出流水的交易方都能匹配到进项发票销售方。', '', 'check');
    } else {
      html +=
        `<div class="table-wrap"><table class="tbl"><thead><tr>` +
        `<th>交易方名称</th><th class="num">流水笔数</th><th class="num">流水收入</th><th class="num">流水支出</th><th class="right">操作</th>` +
        `</tr></thead><tbody>` +
        pgNo.rows.map((e) =>
          `<tr>` +
          `<td class="wrap"><span class="strong" style="font-weight:600">${esc(e.name)}</span></td>` +
          `<td class="num">${e.flow_count}</td>` +
          amtCell(e.flow_income, 'income') +
          amtCell(e.flow_expense, 'expense') +
          `<td class="ops"><button class="btn link" type="button" data-flows="${esc(e.name)}">对账</button></td>` +
          `</tr>`
        ).join('') +
        `</tbody></table></div>` + App.pagerHtml(pgNo);
    }
    html += `</div></div>`;
    host.innerHTML = html;

    App.bindPager(host, 'parties', () => paintPartiesDyn(container));
    App.bindPager(host, 'parties-noinv', () => paintPartiesDyn(container));
    host.querySelectorAll('th[data-sort]').forEach((th) => th.addEventListener('click', () => {
      const field = th.dataset.sort;
      if (pt.filters.sort === field) pt.filters.order = pt.filters.order === 'desc' ? 'asc' : 'desc';
      else { pt.filters.sort = field; pt.filters.order = 'desc'; }
      App.pagerReset('parties');
      loadParties(container, false);
    }));
    host.querySelectorAll('[data-flows]').forEach((b) => b.addEventListener('click', () => openPartyFlows(container, b.dataset.flows)));
  }

  function pctRateLabel(v) {
    if (v === null || v === undefined || v === '') return '—';
    return (Number(v) * 100).toFixed(0) + '%';
  }

  function openPartyFlows(container, name) {
    const f = pt.filters;
    const canEdit = App.canEdit('parties');
    const dr = openDrawer({ title: `对账 · ${esc(name)}`, sub: '', xwide: true, html: loadingHtml('正在加载对账数据…') });
    const query = qs({ company_id: App.state.companyId, name, date_from: f.date_from, date_to: f.date_to });
    let lastRes = null;

    function draw() {
      const res = lastRes || {};
      const flows = res.flows || [];
      const invoices = res.invoices || [];
      const s = res.summary || {};
      const excluded = Number(s.excluded_count || 0);
      let sub = `交易方名称与「${esc(name)}」匹配或已手动关联的流水 · 共 ${s.flow_count || 0} 笔`;
      if (excluded) sub += ` · 已自动过滤往来 / 工程款 ${excluded} 笔`;
      dr.setTitle(`对账 · ${esc(name)}`, sub);
      let html =
        `<div class="stat-row" style="grid-template-columns:repeat(6,minmax(0,1fr))">` +
        `<div class="stat-card"><div class="label">进项发票张数</div><div class="value">${s.invoice_count || 0}<small> 张</small></div></div>` +
        `<div class="stat-card net"><div class="label">含税金额</div><div class="value"><small>¥</small>${fmtNum(s.invoice_amount)}</div></div>` +
        `<div class="stat-card"><div class="label">流水笔数</div><div class="value">${s.flow_count || 0}<small> 笔</small></div>${excluded ? `<div class="sub">已过滤往来 / 工程款 ${excluded} 笔</div>` : ''}</div>` +
        `<div class="stat-card income"><div class="label">收入合计</div><div class="value"><small>¥</small>${fmtNum(s.flow_income)}</div></div>` +
        `<div class="stat-card expense"><div class="label">支出合计</div><div class="value"><small>¥</small>${fmtNum(s.flow_expense)}</div></div>` +
        `<div class="stat-card ${Number(s.debt_amount || 0) > 0.005 ? 'expense' : ''}"><div class="label">欠款金额</div><div class="value"><small>¥</small>${fmtNum(s.debt_amount)}</div><div class="sub">含税金额 − 支出合计 + 收入合计</div></div>` +
        `</div>`;
      html += excluded
        ? noticeHtml('info', `已按规则自动过滤类型为“往来”“工程款”的流水 <b>${excluded}</b> 笔；如需纳入其他交易方或上述被过滤类型的流水，请点击下方“手动查询流水关联”（手动查询不屏蔽流水类型）。`)
        : noticeHtml('info', '流水为交易方名称匹配或已手动关联的记录，未过滤到类型为“往来”“工程款”的流水。');

      const invRows = invoices.length
        ? invoices.map((iv) =>
            `<tr>` +
            `<td class="mono nowrap">${esc(iv.date || '')}</td>` +
            `<td class="num strong" style="font-weight:600;color:#b5432f">${fmtNum(iv.amount_total)}</td>` +
            `<td class="wrap small">${esc(iv.invoice_type || '—')}</td>` +
            `<td class="center nowrap">${iv.tax_rate === null || iv.tax_rate === undefined || iv.tax_rate === '' ? '<span class="num-zero">—</span>' : pctRateLabel(iv.tax_rate)}</td>` +
            `</tr>`
          ).join('')
        : `<tr><td colspan="4"><div class="small muted" style="padding:10px 0">暂无进项成本发票</div></td></tr>`;
      const flowRows = flows.length
        ? flows.map((r) =>
            `<tr>` +
            `<td class="mono nowrap">${esc(r.date)}</td>` +
            `<td class="small">${esc(r.account_label || openAccName(r))}</td>` +
            `<td class="wrap small">${esc(r.counterparty)}</td>` +
            `<td class="num">${Number(r.income || 0) > 0.005 ? `<span style="color:#12756a;font-weight:600">${fmtNum(r.income)}</span>` : '<span class="num-zero">—</span>'}</td>` +
            `<td class="num">${Number(r.expense || 0) > 0.005 ? `<span style="color:#b5432f;font-weight:600">${fmtNum(r.expense)}</span>` : '<span class="num-zero">—</span>'}</td>` +
            `<td class="wrap small muted"><div class="cell-2line" title="${esc(r.detail)}">${esc(r.detail) || '—'}</div></td>` +
            `<td class="nowrap">${typeBadge(r.type)}</td>` +
            `<td class="center nowrap">` +
            (r.linked
              ? `<span class="badge blue">手动关联</span>` + (canEdit ? ` <button class="btn xs ghost" type="button" data-unlink="${r.id}" title="取消该流水与当前供应商的手动关联">取消关联</button>` : '')
              : `<span class="badge outline">自动关联</span>` + (canEdit ? ` <button class="btn xs ghost" type="button" data-del-auto-flow="${r.id}" title="取消该流水的自动匹配（取消后不再自动匹配到本供应商，只能手动查询流水重新关联）">取消关联</button>` : '')) +
            `</td></tr>`
          ).join('')
        : `<tr><td colspan="8"><div class="small muted" style="padding:10px 0">暂无匹配的流水记录；可点击“手动查询流水关联”查询流水表并勾选关联。</div></td></tr>`;

      html +=
        `<div class="recon-cols">` +
        `<div class="recon-col"><div class="recon-title">进项成本发票明细 <span class="badge outline">${invoices.length} 张</span></div>` +
        `<div class="table-wrap"><table class="tbl recon-tbl"><thead><tr><th>开票日期</th><th class="num">含税金额</th><th>发票类型</th><th class="center">税率</th></tr></thead><tbody>${invRows}</tbody></table></div></div>` +
        `<div class="recon-col"><div class="recon-title">流水记录 <span class="badge outline">${flows.length} 笔</span></div>` +
        `<div class="table-wrap"><table class="tbl recon-tbl"><thead><tr><th>日期</th><th>所属账户</th><th>交易方名称</th><th class="num">收入</th><th class="num">支出</th><th>明细</th><th>类型</th><th class="center">关联</th></tr></thead><tbody>${flowRows}</tbody></table></div></div>` +
        `</div>`;
      dr.setBody(html);
      dr.body.querySelectorAll('[data-unlink]').forEach((b) => b.addEventListener('click', () => {
        const fid = Number(b.dataset.unlink);
        const row = flows.find((x) => x.id === fid);
        confirm({
          title: '取消关联', danger: true, okText: '取消关联',
          text: `确定取消流水 ${row ? row.date + '（' + esc(row.counterparty) + '）' : ''} 与供应商「${esc(name)}」的手动关联吗？取消后可查看关联建议。`,
          onOk: async () => {
            await api('/api/parties/flows/link', { method: 'POST', body: { company_id: App.state.companyId, name, flow_ids: [fid], action: 'remove' } });
            toast('已取消关联', 'ok');
            load();
            loadParties(container, false);
            if (row) openSupplierSuggest(row, name, () => { load(); loadParties(container, false); });
          },
        });
      }));
      dr.body.querySelectorAll('[data-del-auto-flow]').forEach((b) => b.addEventListener('click', () => {
        const fid = Number(b.dataset.delAutoFlow);
        const row = flows.find((x) => x.id === fid);
        confirm({
          title: '取消自动关联', danger: true, okText: '取消自动关联',
          text: `确定取消流水 ${row ? row.date + '（' + esc(row.counterparty) + '）' : ''} 与供应商「${esc(name)}」的自动关联吗？取消后该流水不再自动匹配到本供应商（流水笔数、流水支出与欠款金额同步调整），只有点击“手动查询流水关联”才能重新关联。`,
          onOk: async () => {
            await api('/api/parties/flows/auto/ignore', { method: 'POST', body: { company_id: App.state.companyId, name, flow_id: fid } });
            toast('已取消自动关联', 'ok');
            load();
            loadParties(container, false);
          },
        });
      }));
      dr.setFoot(
        `<button class="btn" type="button" data-close>关闭</button>` +
        (canEdit ? `<button class="btn soft" type="button" data-manual-link>${ico('search')}手动查询流水关联</button>` : '') +
        `<button class="btn gold" type="button" data-export-flow>${ico('download')}导出对账 Excel</button>`
      );
      const mlBtn = dr.foot.querySelector('[data-manual-link]');
      if (mlBtn) mlBtn.addEventListener('click', () => {
        openSupplierFlowPicker(name, () => { load(); loadParties(container, false); });
      });
      dr.foot.querySelector('[data-export-flow]').addEventListener('click', () => {
        App.download('/api/export/party-flows' + query).catch((e) => toast(e.message, 'err'));
      });
    }

    function load() {
      dr.setBody(loadingHtml('正在加载对账数据…'));
      api('/api/parties/flows' + query).then((res) => {
        lastRes = res;
        draw();
      }).catch((e) => { dr.setBody(emptyHtml('查询失败', e.message)); });
    }
    load();
  }

  function openSupplierSuggest(flow, fromName, onChanged) {
    const cp = flow.counterparty || '（无交易方）';
    const isExp = Number(flow.expense || 0) > 0;
    const amt = isExp ? flow.expense : flow.income;
    const m = openModal({
      title: `关联建议 · ${esc(cp)}`,
      size: 'lg',
      html: loadingHtml('正在生成关联建议…'),
      foot:
        `<button class="btn" type="button" data-close>关闭</button>` +
        (fromName ? `<button class="btn soft" type="button" data-sg-relink>${ico('link')}重新关联到「${esc(fromName)}」</button>` : ''),
    });
    function bindRelink() {
      const btn = m.foot.querySelector('[data-sg-relink]');
      if (!btn) return;
      btn.addEventListener('click', async () => {
        try {
          await api('/api/parties/flows/link', { method: 'POST', body: { company_id: App.state.companyId, name: fromName, flow_ids: [flow.id], action: 'add' } });
          toast(`已重新关联到「${fromName}」`, 'ok');
          m.close();
          if (onChanged) onChanged();
        } catch (e) { toast(e.message, 'err'); }
      });
    }
    bindRelink();
    api('/api/parties/flows/suggest' + qs({ company_id: App.state.companyId, flow_id: flow.id, exclude: fromName || '' })).then((res) => {
      const list = res.suggestions || [];
      let html =
        `<div class="notice info" style="margin-bottom:12px">${ico('info')}<div>已删除该流水与供应商「${esc(fromName || '')}」的手动关联。系统按交易方名称相似度、同金额进项发票以及该供应商已关联同一交易方的流水给出以下<b>关联建议</b>，可一键关联到对应供应商。</div></div>` +
        `<div class="detail-grid" style="grid-template-columns:repeat(auto-fit,minmax(130px,1fr));margin-bottom:12px">` +
        `<div><div class="k small muted">流水日期</div><div class="strong" style="font-weight:600">${esc(flow.date)}</div></div>` +
        `<div><div class="k small muted">交易方名称</div><div class="strong" style="font-weight:600">${esc(cp)}</div></div>` +
        `<div><div class="k small muted">${isExp ? '支出' : '收入'}金额</div><div class="strong money" style="font-weight:700">¥${fmtNum(amt)}</div></div>` +
        `<div><div class="k small muted">类型 / 明细</div><div class="small">${esc(flow.type || '—')} · ${esc(flow.detail || '—')}</div></div>` +
        `</div>`;
      if (!list.length) {
        html += emptyHtml('暂无关联建议', '没有找到名称相近或金额一致的供应商，可重新关联到原供应商，或在“对账”抽屉里点“手动查询流水关联”勾选其他流水。', '', 'building');
      } else {
        html +=
          `<div class="mini-table"><div class="table-wrap"><table class="tbl"><thead><tr>` +
          `<th>建议供应商</th><th>建议理由</th><th class="center">匹配度</th><th class="right">操作</th></tr></thead><tbody>` +
          list.map((x) =>
            `<tr><td class="wrap"><span class="strong" style="font-weight:600">${esc(x.name)}</span></td>` +
            `<td class="wrap small muted">${esc(x.reason)}</td>` +
            `<td class="center"><span class="badge ${x.score >= 90 ? 'green' : (x.score >= 70 ? 'blue' : 'outline')}">${x.score}</span></td>` +
            `<td class="ops"><button class="btn link" type="button" data-sg-link="${esc(x.name)}">${ico('link')}关联到该供应商</button></td></tr>`
          ).join('') +
          `</tbody></table></div></div>`;
      }
      m.setBody(html);
      m.body.querySelectorAll('[data-sg-link]').forEach((b) => b.addEventListener('click', async () => {
        const target = b.dataset.sgLink;
        if (!target) return;
        try {
          await api('/api/parties/flows/link', { method: 'POST', body: { company_id: App.state.companyId, name: target, flow_ids: [flow.id], action: 'add' } });
          toast(`已关联至供应商「${target}」`, 'ok');
          m.close();
          if (onChanged) onChanged();
        } catch (e) { toast(e.message, 'err'); }
      }));
    }).catch((e) => m.setBody(emptyHtml('建议生成失败', e.message)));
  }

  function openSupplierFlowPicker(name, onDone) {
    let rows = [];
    const m = openModal({
      title: `手动查询流水关联 · ${esc(name)}`,
      size: 'xxl',
      html:
        `<div class="notice info" style="margin-bottom:12px">${ico('info')}<div>手动查询<b>不屏蔽流水类型</b>（往来 / 工程款也可以勾选关联）。按关键字、日期、金额查询流水表，勾选后关联到当前供应商；关联后该流水在供应商库的流水笔数、流水收入 / 支出与欠款金额中按本供应商统计。</div></div>` +
        `<div class="toolbar" style="margin-bottom:10px">` +
        `<div class="field"><label>开始日期</label><input class="input" type="date" data-pf="df" style="width:148px"></div>` +
        `<div class="field"><label>结束日期</label><input class="input" type="date" data-pf="dt" style="width:148px"></div>` +
        `<div class="field grow"><label>关键字</label><input class="input" data-pf="q" placeholder="交易方名称 / 明细 / 类型，回车查询"></div>` +
        `<div class="field"><label>金额≥</label><input class="input" type="number" step="0.01" data-pf="min" style="width:104px" placeholder="最小"></div>` +
        `<div class="field"><label>金额≤</label><input class="input" type="number" step="0.01" data-pf="max" style="width:104px" placeholder="最大"></div>` +
        `<button class="btn soft" type="button" data-pf-search>${ico('search')}查询流水</button>` +
        `</div>` +
        `<div class="row between mb-8"><div class="small muted">已选 <b data-pf-count style="color:var(--brand)">0</b> 笔流水（关联 / 取消关联均针对已勾选的流水）</div></div>` +
        `<div data-pf-list>${loadingHtml('正在查询流水…')}</div>`,
      foot:
        `<button class="btn" type="button" data-close>关闭</button>` +
        `<button class="btn ghost" type="button" data-pf-unlink>取消关联所选</button>` +
        `<button class="btn primary" type="button" data-pf-link>${ico('link')}关联所选流水</button>`,
    });

    let picked = new Set();
    function selectedIds() {
      return rows.filter((r) => picked.has(r.id) && !r.linked_other).map((r) => r.id);
    }

    function updateCount() {
      const el = m.body.querySelector('[data-pf-count]');
      if (el) el.textContent = String(selectedIds().length);
    }

    function renderList() {
      const host = m.body.querySelector('[data-pf-list]');
      if (!rows.length) {
        host.innerHTML = emptyHtml('没有匹配的流水', '可以调整关键字、日期或金额范围后重新查询。', '', 'ledger');
        updateCount();
        return;
      }
      const pg = App.paginate('pick-supplier-flows', rows);
      host.innerHTML =
        `<div class="preview-box" style="max-height:360px;overflow:auto"><table class="tbl"><thead><tr>` +
        `<th style="width:34px"></th><th>日期</th><th>所属账户</th><th>交易方名称</th><th class="num">收入</th><th class="num">支出</th><th>明细</th><th>类型</th><th>关联状态</th>` +
        `</tr></thead><tbody>` +
        pg.rows.map((r) =>
          `<tr>` +
          `<td><input type="checkbox" data-pf-sel="${r.id}" ${picked.has(r.id) && !r.linked_other ? 'checked' : ''} ${r.linked_other ? 'disabled' : ''}></td>` +
          `<td class="mono nowrap">${esc(r.date)}</td>` +
          `<td class="nowrap small">${esc(openAccName(r))}</td>` +
          `<td class="wrap small">${esc(r.counterparty)}</td>` +
          amtCell(r.income, 'income') + amtCell(r.expense, 'expense') +
          `<td class="wrap small muted"><div class="cell-2line" title="${esc(r.detail)}">${esc(r.detail) || '—'}</div></td>` +
          `<td class="nowrap">${typeBadge(r.type)}</td>` +
          `<td class="nowrap">${r.linked_this ? '<span class="badge green">已关联本供应商</span>' : (r.linked_other ? `<span class="badge gold" title="已关联到：${esc(r.linked_name)}">已关联其他供应商</span>` : '<span class="badge outline">可关联</span>')}</td>` +
          `</tr>`
        ).join('') + `</tbody></table></div>` + App.pagerHtml(pg, 'standalone');
      host.querySelectorAll('[data-pf-sel]').forEach((cb) => cb.addEventListener('change', () => {
        const id = Number(cb.dataset.pfSel);
        if (cb.checked) picked.add(id); else picked.delete(id);
        updateCount();
      }));
      App.bindPager(host, 'pick-supplier-flows', renderList);
      updateCount();
    }

    async function search() {
      const p = (k) => (m.body.querySelector(`[data-pf="${k}"]`).value || '').trim();
      const host = m.body.querySelector('[data-pf-list]');
      host.innerHTML = loadingHtml('正在查询流水…');
      try {
        const res = await api('/api/parties/flows/search' + qs({
          company_id: App.state.companyId, name, q: p('q'), date_from: p('df'), date_to: p('dt'), min_amount: p('min'), max_amount: p('max'),
        }));
        rows = res.flows || [];
        picked = new Set(rows.filter((r) => r.linked_this && !r.linked_other).map((r) => r.id));
        App.pagerReset('pick-supplier-flows');
        renderList();
      } catch (e) {
        host.innerHTML = emptyHtml('查询失败', e.message);
      }
    }

    async function act(action) {
      const ids = selectedIds();
      if (!ids.length) { toast('请先勾选要操作的流水', 'warn'); return; }
      try {
        const res = await api('/api/parties/flows/link', { method: 'POST', body: { company_id: App.state.companyId, name, flow_ids: ids, action } });
        toast(action === 'add' ? `已关联 ${res.added} 笔流水到「${name}」` : `已取消关联 ${res.removed} 笔流水`, 'ok');
        await search();
        if (onDone) onDone();
      } catch (e) { toast(e.message, 'err'); }
    }

    m.body.querySelector('[data-pf-search]').addEventListener('click', search);
    m.body.querySelectorAll('[data-pf]').forEach((inp) => inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); search(); } }));
    m.foot.querySelector('[data-pf-link]').addEventListener('click', () => act('add'));
    m.foot.querySelector('[data-pf-unlink]').addEventListener('click', () => act('remove'));
    search();
  }

  // ==========================================================================
  // 模块 06：项目回款统计
  // ==========================================================================
  const CL_DEFAULT_SORT = { sort: 'project_code', order: 'asc' };
  const cl = { filters: { date_from: '', date_to: '', q: '', ...CL_DEFAULT_SORT }, data: null };
  let clSeq = 0;

  function clReset() { cl.filters = { date_from: '', date_to: '', q: '', ...CL_DEFAULT_SORT }; cl.data = null; }

  function clSortTh(label, field, cls) {
    const active = cl.filters.sort === field;
    const arrow = active ? (cl.filters.order === 'asc' ? '▲' : '▼') : '⇅';
    return `<th class="${cls ? cls + ' ' : ''}sortable${active ? ' active' : ''}" data-sort="${field}" title="点击按${label}排序（正序 / 倒序切换）"><span class="sort-label">${label}</span><span class="sort-ico">${arrow}</span></th>`;
  }

  async function renderCollections(container) {
    container.innerHTML = loadingHtml('正在加载项目回款统计…');
    await loadCollections(container, true);
  }

  async function loadCollections(container, full) {
    const seq = ++clSeq;
    const f = cl.filters;
    let res;
    try { res = await api('/api/collections' + qs({ company_id: App.state.companyId, date_from: f.date_from, date_to: f.date_to, q: f.q, sort: f.sort, order: f.order })); }
    catch (e) { if (seq === clSeq) App.renderError(container, e); return; }
    if (seq !== clSeq) return;
    cl.data = res;
    if (full) paintCollections(container);
    else paintCollectionsDyn(container);
  }

  function paintCollections(container) {
    const f = cl.filters;
    container.innerHTML =
      `<div class="page-head">` +
      `<div><div class="page-title"><span class="num-tag">07</span>项目回款统计</div>` +
      `<div class="page-desc">按项目编码汇总全部公司的开票与回款（<b>不区分公司、合并统计</b>），顶部同时按销售公司分别显示开票、已收、未收、回款率。已收金额 = 购买方与流水交易方一致<b>自动关联</b> + <b>手动关联</b>流水 + <b>手工录入</b>回款，自动关联可取消；开票按开票日期、收款按收款日期落入统计区间。整体回款率分为<b>合同金额回款率</b>（已收 ÷ 合同金额）与<b>发票金额回款率</b>（已收 ÷ 开票金额）。默认按项目编码升序（与项目编码库排列规则一致，<b>AHJK001 与 C 开头合作项目不列入</b>），表头可点击切换正序 / 倒序排序。</div></div>` +
      `<div class="page-actions"><button class="btn gold" type="button" data-act="export">${ico('download')}导出 Excel</button></div>` +
      `</div>` +
      `<div class="toolbar" id="cl-filters">` +
      rangeFieldHtml(f, '统计区间（开票 / 收款日期）') + quickRangeHtml(f) +
      `<div class="field grow"><label>项目编码 / 项目名称</label><input class="input" data-f="q" value="${esc(f.q)}" placeholder="单独查询某个项目，例如 AHJK002 或 B2023001" style="min-width:220px"></div>` +
      `<button class="btn soft" type="button" data-act="query">${ico('search')}查询</button>` +
      `<button class="btn ghost" type="button" data-act="reset">重置</button>` +
      `</div>` +
      `<div id="cl-dyn"></div>`;

    container.querySelector('[data-act="export"]').addEventListener('click', () => {
      const q = qs({ company_id: App.state.companyId, date_from: f.date_from, date_to: f.date_to, q: f.q, sort: f.sort, order: f.order });
      App.download('/api/export/collections' + q).catch((e) => toast(e.message, 'err'));
    });
    bindRange(container, cl.filters, () => { App.pagerReset('collections'); loadCollections(container, false); });
    const qInput = container.querySelector('[data-f="q"]');
    qInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); cl.filters.q = qInput.value.trim(); App.pagerReset('collections'); loadCollections(container, false); } });
    qInput.addEventListener('input', debounce(() => { cl.filters.q = qInput.value.trim(); App.pagerReset('collections'); loadCollections(container, false); }, 420));
    container.querySelector('[data-act="query"]').addEventListener('click', () => { cl.filters.q = qInput.value.trim(); App.pagerReset('collections'); loadCollections(container, false); });
    container.querySelector('[data-act="reset"]').addEventListener('click', () => { cl.filters = { date_from: '', date_to: '', q: '', ...CL_DEFAULT_SORT }; App.pagerReset('collections'); loadCollections(container, true); });
    paintCollectionsDyn(container);
  }

  function paintCollectionsDyn(container) {
    const host = container.querySelector('#cl-dyn');
    if (!host || !cl.data) return;
    const d = cl.data;
    const s = d.summary || {};
    const rows = d.projects || [];
    const un = d.unassigned || {};
    const q = cl.filters.q;
    const pg = App.paginate('collections', rows);

    const invRate = Number(s.invoice_collection_rate != null ? s.invoice_collection_rate : (s.collection_rate || 0));
    const conRate = Number(s.contract_collection_rate || 0);
    let html =
      `<div class="stat-row">` +
      `<div class="stat-card"><div class="label">项目数量</div><div class="value">${s.project_count}<small> 个</small></div><div class="sub">当前筛选范围内的项目</div></div>` +
      `<div class="stat-card"><div class="label">合同金额</div><div class="value"><small>¥</small>${fmtNum(s.contract_amount)}</div><div class="sub">项目编码库合同金额合计</div></div>` +
      `<div class="stat-card net"><div class="label">开票金额</div><div class="value"><small>¥</small>${fmtNum(s.invoice_amount)}</div><div class="sub">销售发票 ${s.invoice_count} 张</div></div>` +
      `<div class="stat-card income"><div class="label">已收金额</div><div class="value"><small>¥</small>${fmtNum(s.received_amount)}</div><div class="sub">${s.auto_amount ? `自动匹配 ¥${fmtNum(s.auto_amount)}` : '自动关联 + 手动关联 + 手工录入'}</div></div>` +
      `<div class="stat-card expense"><div class="label">未收金额</div><div class="value"><small>¥</small>${fmtNum(s.outstanding)}</div><div class="sub">开票金额 − 已收金额</div></div>` +
      `<div class="stat-card balance"><div class="label">合同金额回款率</div><div class="value" style="font-size:19px">${progressHtml(conRate)}</div><div class="sub">已收金额 ÷ 合同金额</div></div>` +
      `<div class="stat-card balance"><div class="label">发票金额回款率</div><div class="value" style="font-size:19px">${progressHtml(invRate)}</div><div class="sub">已收金额 ÷ 开票金额</div></div>` +
      `</div>`;

    const comps = d.companies || [];
    if (comps.length) {
      html +=
        `<div class="cl-company-head">各公司回款情况 <span class="small muted" style="font-weight:400">（合并统计口径 · 按销售公司分别统计，已收含手工回款所选销售公司）</span></div>` +
        `<div class="cl-company-grid">` +
        comps.map((c) =>
          `<div class="cl-company-card" data-company="${esc(c.company_id)}">` +
          `<div class="cl-company-name">${esc(c.company_name || ('公司#' + c.company_id))}<span class="small muted" style="font-weight:400">销售发票 ${c.invoice_count || 0} 张 · 回款 ${c.receipt_count || 0} 笔</span></div>` +
          `<div class="cl-company-metrics">` +
          `<div><span class="k">开票金额</span><span class="v">¥${fmtNum(c.invoice_amount)}</span></div>` +
          `<div><span class="k">已收</span><span class="v income">¥${fmtNum(c.received_amount)}</span></div>` +
          `<div><span class="k">未收</span><span class="v ${c.outstanding > 0.005 ? 'expense' : ''}">¥${fmtNum(c.outstanding)}</span></div>` +
          `<div><span class="k">发票回款率</span><span class="v">${(Number(c.invoice_collection_rate != null ? c.invoice_collection_rate : (c.collection_rate || 0)) * 100).toFixed(1)}%</span></div>` +
          `</div></div>`
        ).join('') +
        `</div>`;
    }

    if (un.invoice_count > 0) {
      html += noticeHtml('warn', `另有 <b>${un.invoice_count}</b> 张销售发票（开票 ¥${fmtNum(un.invoice_amount)}，已收 ¥${fmtNum(un.received_amount)}）尚未关联项目编码，未计入上述项目统计。` +
        `<button class="btn xs soft" type="button" data-unassigned style="margin-left:8px">查看未分配明细</button>`);
    }

    if (!rows.length) {
      html += `<div class="card">${emptyHtml('没有匹配的项目', '可以调整统计区间或项目编码关键字。库中没有的项目编码，只要销售发票填写了工程编号，也会自动列出。', '', 'coins')}</div>`;
    } else {
      const showUnRow = !q && un.invoice_count > 0;
      html +=
        `<div class="card"><div class="table-wrap"><table class="tbl">` +
        `<thead><tr>${clSortTh('项目编码', 'project_code')}<th>项目名称</th>${clSortTh('合同金额', 'contract_amount', 'num')}<th class="num">开票张数</th>${clSortTh('开票金额', 'invoice_amount', 'num')}<th class="num">收款笔数</th>${clSortTh('已收金额', 'received_amount', 'num')}${clSortTh('未收金额', 'outstanding', 'num')}<th>回款率</th><th class="right">操作</th></tr></thead><tbody>` +
        pg.rows.map((r) =>
          `<tr class="clickable" data-code="${esc(r.project_code)}">` +
          `<td class="nowrap"><span class="badge ${r.library ? 'blue' : 'outline'} mono">${esc(r.project_code)}</span>${r.library ? '' : ' <span class="badge gold" title="该编码不在项目编码库中，来自销售发票的工程编号">库外</span>'}</td>` +
          `<td class="wrap"><span class="strong" style="font-weight:600">${esc(r.project_name || '—')}</span></td>` +
          `<td class="num">${r.library ? fmtNum(r.contract_amount) : '—'}</td>` +
          `<td class="num">${r.invoice_count}</td>` +
          `<td class="num">${fmtNum(r.invoice_amount)}</td>` +
          `<td class="num">${r.receipt_count}</td>` +
          `<td class="num income">${fmtNum(r.received_amount)}</td>` +
          `<td class="num ${r.outstanding > 0.005 ? 'expense' : ''}">${fmtNum(r.outstanding)}</td>` +
          `<td>${progressHtml(r.invoice_collection_rate != null ? r.invoice_collection_rate : r.collection_rate)}${r.library ? `<div class="small muted" style="margin-top:2px">合同 ${(Number(r.contract_collection_rate || 0) * 100).toFixed(1)}%</div>` : ''}</td>` +
          `<td class="ops"><button class="btn link" type="button" data-detail="${esc(r.project_code)}">明细</button></td>` +
          `</tr>`
        ).join('') +
        (showUnRow && pg.page === pg.pages
          ? `<tr class="clickable" data-code="__unassigned__">` +
            `<td class="nowrap"><span class="badge outline">未分配</span></td>` +
            `<td class="wrap muted">未关联项目编码的销售发票</td>` +
            `<td class="num">—</td>` +
            `<td class="num">${un.invoice_count}</td><td class="num">${fmtNum(un.invoice_amount)}</td>` +
            `<td class="num">${un.receipt_count || 0}</td><td class="num income">${fmtNum(un.received_amount)}</td>` +
            `<td class="num ${un.invoice_amount - un.received_amount > 0.005 ? 'expense' : ''}">${fmtNum(un.invoice_amount - un.received_amount)}</td>` +
            `<td>—</td><td class="ops"><button class="btn link" type="button" data-detail="__unassigned__">明细</button></td></tr>`
          : '') +
        `</tbody></table></div>` + App.pagerHtml(pg) + `</div>`;
    }
    host.innerHTML = html;
    App.bindPager(host, 'collections', () => paintCollectionsDyn(container));
    host.querySelectorAll('th[data-sort]').forEach((th) => th.addEventListener('click', () => {
      const field = th.dataset.sort;
      if (cl.filters.sort === field) cl.filters.order = cl.filters.order === 'desc' ? 'asc' : 'desc';
      else { cl.filters.sort = field; cl.filters.order = 'desc'; }
      App.pagerReset('collections');
      loadCollections(container, false);
    }));

    const unBtn = host.querySelector('[data-unassigned]');
    if (unBtn) unBtn.addEventListener('click', () => openCollectionDetail(container, '__unassigned__'));
    host.querySelectorAll('[data-detail]').forEach((b) => b.addEventListener('click', (e) => { e.stopPropagation(); openCollectionDetail(container, b.dataset.detail); }));
    host.querySelectorAll('tr[data-code]').forEach((tr) => tr.addEventListener('click', (e) => {
      if (e.target.closest('[data-detail]')) return;
      openCollectionDetail(container, tr.dataset.code);
    }));
  }

  function collectionKey(code) { return (!code || code === '__unassigned__') ? '' : code; }

  function openManualCollectionReceipt(code, pname, onDone) {
    const key = collectionKey(code);
    const companies = App.state.companies || [];
    const curCid = App.state.companyId;
    const salesOpts = companies.length
      ? companies.map((c) => `<option value="${c.id}" ${c.id === curCid ? 'selected' : ''}>${esc(c.name)}</option>`).join('')
      : `<option value="${curCid}">${esc(App.companyName())}</option>`;
    const html =
      `<div class="form-grid">` +
      `<div class="field"><label class="req">收款日期</label><input class="input" type="date" name="receipt_date" value="${esc(todayStr())}"></div>` +
      `<div class="field"><label class="req">收款金额（元）</label><input class="input" type="number" step="0.01" min="0" name="amount" placeholder="0.00"></div>` +
      `<div class="field span-2"><label class="req">销售公司</label><select class="select" name="sales_company_id">${salesOpts}</select>` +
      `<div class="small muted" style="margin-top:4px">这笔回款归属的销售公司（收款公司），用于顶部“各公司回款情况”按公司统计已收 / 未收 / 回款率</div></div>` +
      `<div class="field span-2"><label>备注（可选）</label><textarea class="textarea" name="note" placeholder="例如：现金收款 / 承兑到账（不填默认为“回款统计手动录入回款”）"></textarea></div>` +
      `</div>` +
      `<div class="notice info" style="margin-top:14px;margin-bottom:0">${ico('info')}<div>保存后在项目 <b class="mono">${esc(key || '未分配项目')}</b>${pname ? `（${esc(pname)}）` : ''} 下新增一条<b>回款记录</b>（回款明细中记为「手工录入」），<b>不会在流水表中新增记录</b>；回款归入所选<b>销售公司</b>。</div></div>`;
    formModal({
      title: `手动录入回款 · 项目 <span class="mono">${esc(key || '未分配项目')}</span>`,
      size: 'md',
      html,
      submitText: '保存回款记录',
      onSubmit: async (m2) => {
        const payload = {
          company_id: App.state.companyId,
          project_code: key,
          receipt_date: fieldVal(m2.el, 'receipt_date'),
          amount: Number(fieldVal(m2.el, 'amount') || 0),
          sales_company_id: Number(fieldVal(m2.el, 'sales_company_id') || App.state.companyId),
          note: fieldVal(m2.el, 'note'),
        };
        if (!payload.receipt_date) throw new Error('请选择收款日期');
        if (!(payload.amount > 0)) throw new Error('收款金额必须大于 0');
        if (!payload.sales_company_id) throw new Error('请选择销售公司');
        const res = await api('/api/collections/receipts/manual', { method: 'POST', body: payload });
        toast(`已录入回款记录 ¥${fmtNum(payload.amount)}（销售公司：${res.sales_company_name || '—'}，仅记回款，不写流水表）`, 'ok');
        if (onDone) onDone();
        return res;
      },
    });
  }

  function openCollectionDetail(container, code) {
    const f = cl.filters;
    const canAdd = App.canAdd('collections');
    const canEdit = App.canEdit('collections');
    const canDelete = App.canDelete('collections');
    const key = collectionKey(code);
    const dr = openDrawer({ title: '回款明细', sub: '', xwide: true, html: loadingHtml('正在加载项目明细…') });
    dr.el.classList.add('drawer-collection');
    const query = '/api/collections/detail' + qs({ company_id: App.state.companyId, code, date_from: f.date_from, date_to: f.date_to });
    const srcLabel = { auto: '自动关联', flow: '手动关联', manual: '手工录入' };

    function reloadAll() {
      load();
      loadCollections(container, false);
    }

    function load() {
      dr.setBody(loadingHtml('正在加载项目明细…'));
      api(query).then((d) => {
        const s = d.summary || {};
        const invs = d.invoices || [];
        const flows = d.flows || [];
        const pname = d.name || (key ? '' : '未关联项目编码的销售发票');
        const outstanding = Number(s.outstanding || 0);
        dr.setTitle(`回款明细 · ${key ? esc(key) : '未分配项目'}`, esc(pname));
        let html =
          `<div class="detail-grid recon-head" style="grid-template-columns:repeat(4,minmax(0,1fr));margin-bottom:12px">` +
          `<div><div class="k" style="font-size:12px;color:var(--faint)">开票金额</div><div class="v money" style="font-family:var(--num);font-size:20px;font-weight:700;color:#14231f">¥${fmtNum(s.invoice_amount)}</div><div class="small muted">${s.invoice_count || 0} 张发票（全部公司合并）</div></div>` +
          `<div><div class="k" style="font-size:12px;color:var(--faint)">已收金额</div><div class="v money" style="font-family:var(--num);font-size:20px;font-weight:700;color:#12756a">¥${fmtNum(s.received_amount)}</div><div class="small muted">按收款日期落入区间</div></div>` +
          `<div><div class="k" style="font-size:12px;color:var(--faint)">未收金额</div><div class="v money" style="font-family:var(--num);font-size:20px;font-weight:700;color:${outstanding > 0.005 ? '#b5432f' : 'var(--faint)'}">¥${fmtNum(outstanding)}</div><div class="small muted">开票金额 − 已收金额</div></div>` +
          `<div><div class="k" style="font-size:12px;color:var(--faint)">回款率</div><div class="v money" style="font-family:var(--num);font-size:20px;font-weight:700;color:#31443e">发票 ${(Number(s.invoice_collection_rate != null ? s.invoice_collection_rate : (s.collection_rate || 0)) * 100).toFixed(2)}%</div><div class="small muted">合同 ${Number(s.contract_amount || 0) > 0 ? `${(Number(s.contract_collection_rate || 0) * 100).toFixed(2)}%` : '—'} · ${s.receipt_count || 0} 笔回款${Number(s.auto_amount || 0) > 0.005 ? ` · 自动匹配 ¥${fmtNum(s.auto_amount)}` : ''}</div></div>` +
          `</div>` +
          `<div class="cl-detail-tip">已收金额 = 购买方与流水交易方一致<b>自动关联</b> + <b>手动关联</b>流水 + <b>手工录入</b>回款（按收款日期落入区间，不按发票金额封顶）；回款按<b>项目</b>归属、不区分公司合并统计。自动关联可“取消关联”后再手动关联。</div>`;

        const invRows = invs.length
          ? invs.map((iv) =>
              `<tr>` +
              `<td class="mono nowrap">${esc(iv.date || '')}</td>` +
              `<td class="wrap small"><div class="cell-2line" title="${esc(iv.company_name || '')}">${esc(iv.company_name || '—')}</div></td>` +
              `<td class="mono nowrap small">${esc(iv.invoice_no || '')}</td>` +
              `<td class="wrap small">${esc(iv.buyer || '')}</td>` +
              `<td class="num strong" style="font-weight:600;color:#31443e">${fmtNum(iv.amount)}</td>` +
              `</tr>`
            ).join('')
          : `<tr><td colspan="5"><div class="small muted" style="padding:10px 0">统计区间内没有该项目的销售发票</div></td></tr>`;

        const flowRows = flows.length
          ? flows.map((r) => {
              const cross = !!r.cross_company;
              const src = r.source || 'manual';
              const date = esc(r.receipt_date || '');
              const cp = esc(r.counterparty || '');
              const amt = fmtNum(r.amount);
              let linkCell = '';
              if (src === 'auto') {
                linkCell = `<span class="badge outline">自动关联</span>` + (canEdit ? ` <button class="btn xs ghost" type="button" data-del-auto="${r.flow_id}" title="取消该流水对本项目的自动关联（整笔退出自动匹配，不影响原始流水）">取消关联</button>` : '');
              } else if (src === 'flow') {
                linkCell = `<span class="badge blue">手动关联</span>` + (canEdit ? ` <button class="btn xs ghost" type="button" data-unlink-flow="${r.flow_id}" data-receipt="${r.receipt_id || ''}" title="取消该流水与项目的手动关联">取消关联</button>` : '');
              } else {
                linkCell = `<span class="badge gold">手工录入</span>` + (canDelete ? ` <button class="btn xs ghost" type="button" data-del-manual="${r.receipt_id || r.id}" title="删除这条手工录入的回款记录">删除</button>` : '');
              }
              return (
                `<tr>` +
                `<td class="mono nowrap">${date}</td>` +
                `<td class="small">${cross ? `<span class="badge gold" title="跨公司账户：${esc(r.company_name || '')}${r.flow_account_label ? ' · ' + esc(r.flow_account_label) : ''}">跨公司</span> ` : ''}${esc(r.account_label || '—')}</td>` +
                `<td class="wrap small">${cp || `<span class="muted">${src === 'manual' ? '手工录入' : '—'}</span>`}</td>` +
                `<td class="num"><span style="color:#12756a;font-weight:600">${amt}</span></td>` +
                `<td class="wrap small muted"><div class="cell-2line" title="${esc(r.detail || r.note || '')}">${esc(r.detail || r.note || '—')}</div></td>` +
                `<td class="nowrap">${r.type ? typeBadge(r.type) : '<span class="num-zero">—</span>'}</td>` +
                `<td class="center nowrap">${linkCell}</td>` +
                `</tr>`
              );
            }).join('')
          : `<tr><td colspan="7"><div class="small muted" style="padding:10px 0">暂无回款记录；可点击下方“关联流水”从流水表勾选收入流水，或“手动录入回款”。</div></td></tr>`;

        html +=
          `<div class="recon-cols recon-cols-collection cl-recon-cols">` +
          `<div class="recon-col"><div class="recon-title">开票信息 <span class="badge outline">${invs.length} 张</span></div>` +
          `<div class="table-wrap"><table class="tbl recon-tbl"><thead><tr><th>开票日期</th><th>销售公司名称</th><th>发票号码</th><th>购买方单位名称</th><th class="num">开票金额（含税）</th></tr></thead><tbody>${invRows}</tbody></table></div></div>` +
          `<div class="recon-col"><div class="recon-title">回款信息 <span class="badge outline">${flows.length} 笔</span></div>` +
          `<div class="table-wrap"><table class="tbl recon-tbl"><thead><tr><th>日期</th><th>所属账户（公司）</th><th>交易方名称</th><th class="num">收入金额</th><th>明细</th><th>类型</th><th class="center">关联</th></tr></thead><tbody>${flowRows}</tbody></table></div></div>` +
          `</div>`;
        dr.setBody(html);
        dr.setFoot(
          `<button class="btn" type="button" data-close>关闭</button>` +
          (canEdit ? `<button class="btn soft" type="button" data-link-flow>${ico('link')}关联流水</button>` : '') +
          (canAdd ? `<button class="btn gold" type="button" data-manual-rc>${ico('plus')}手动录入回款</button>` : '') +
          `<button class="btn gold" type="button" data-export-cl>${ico('download')}导出 Excel</button>`
        );
        const lfBtn = dr.foot.querySelector('[data-link-flow]');
        if (lfBtn) lfBtn.addEventListener('click', () => {
          openCollectionFlowPicker(code, pname, reloadAll);
        });
        const mrBtn = dr.foot.querySelector('[data-manual-rc]');
        if (mrBtn) mrBtn.addEventListener('click', () => {
          openManualCollectionReceipt(code, pname, reloadAll);
        });
        dr.foot.querySelector('[data-export-cl]').addEventListener('click', () => {
          const q = qs({ company_id: App.state.companyId, date_from: f.date_from, date_to: f.date_to, q: key || '__unassigned__' });
          App.download('/api/export/collections' + q).catch((e) => toast(e.message, 'err'));
        });

        dr.body.querySelectorAll('[data-del-auto]').forEach((b) => b.addEventListener('click', () => {
          const fid = Number(b.dataset.delAuto);
          const row = flows.find((x) => Number(x.flow_id) === fid);
          confirm({
            title: '取消自动关联', danger: true, okText: '取消关联',
            text: `确定取消 ${row ? row.receipt_date + '（' + esc(row.counterparty || '') + '，¥' + fmtNum(row.amount) + '）' : '该笔流水'} 对项目「${key || '未分配项目'}」的自动关联吗？取消后该笔流水<b>整笔退出自动匹配</b>（不会再自动匹配到任何项目，不影响原始流水），如需计入可通过“关联流水”手动关联。`,
            onOk: async () => {
              await api('/api/collections/auto/ignore', { method: 'POST', body: { company_id: App.state.companyId, flow_id: fid, project_code: key } });
              toast('已取消自动关联', 'ok');
              reloadAll();
            },
          });
        }));
        dr.body.querySelectorAll('[data-unlink-flow]').forEach((b) => b.addEventListener('click', () => {
          const fid = Number(b.dataset.unlinkFlow);
          const rid = b.dataset.receipt ? Number(b.dataset.receipt) : 0;
          const row = flows.find((x) => Number(x.flow_id) === fid && x.source === 'flow');
          confirm({
            title: '取消手动关联', danger: true, okText: '取消关联',
            text: `确定取消 ${row ? row.receipt_date + '（' + esc(row.counterparty || '') + '，¥' + fmtNum(row.amount) + '）' : '该笔流水'} 与项目「${key || '未分配项目'}」的手动关联吗？取消后该流水恢复按自动匹配规则统计（交易方名称与购买方名称一致时仍会自动计入），也可通过“关联流水”重新手动关联。`,
            onOk: async () => {
              await api('/api/collections/flows/unlink', { method: 'POST', body: { company_id: App.state.companyId, flow_id: fid, receipt_id: rid || undefined } });
              toast('已取消手动关联', 'ok');
              reloadAll();
            },
          });
        }));
        dr.body.querySelectorAll('[data-del-manual]').forEach((b) => b.addEventListener('click', () => {
          const rid = Number(b.dataset.delManual);
          const row = flows.find((x) => Number(x.receipt_id || x.id) === rid && x.source === 'manual');
          confirm({
            title: '删除手工录入回款', danger: true, okText: '确认删除',
            text: `确定删除 ${row ? row.receipt_date + ' 的手工录入回款（¥' + fmtNum(row.amount) + '）' : '这条手工录入回款'} 吗？删除后不可恢复（不影响流水表）。`,
            onOk: async () => {
              await api('/api/collections/receipts/manual/' + rid, { method: 'DELETE' });
              toast('已删除手工录入回款', 'ok');
              reloadAll();
            },
          });
        }));
      }).catch((e) => dr.setBody(emptyHtml('加载失败', e.message)));
    }
    load();
  }

  function openCollectionFlowPicker(code, pname, onDone) {
    const key = collectionKey(code);
    let rows = [];
    const others = (App.state.companies || []).filter((c) => c.id !== App.state.companyId);
    const scopeOpts =
      `<option value="all" selected>全部公司账户</option>` +
      `<option value="own">仅本公司（${esc(App.companyName())}）</option>` +
      others.map((c) => `<option value="${c.id}">指定公司：${esc(c.name)}</option>`).join('');
    const m = openModal({
      title: `手动查询流水关联 · 项目 <span class="mono">${esc(key || '未分配项目')}</span>`,
      size: 'xxl',
      html:
        `<div class="notice info" style="margin-bottom:12px">${ico('info')}<div>从流水表查询<b>收入流水</b>（默认查询<b>全部公司账户</b>），勾选后关联为项目 <b class="mono">${esc(key || '未分配项目')}</b>${pname ? `（${esc(pname)}）` : ''} 的回款（记为「手动关联」）；回款对应到<b>项目</b>，不区分公司合并统计。已手动关联到其他项目的流水不能重复关联。流水表里没有这笔收款时，可点<b>“手动录入回款”</b>直接填写收款日期、金额与<b>销售公司</b>，只记为回款记录（<b>不会在流水表中新增记录</b>）。</div></div>` +
        `<div class="toolbar" style="margin-bottom:10px">` +
        `<div class="field"><label>开始日期</label><input class="input" type="date" data-cf="df" style="width:148px"></div>` +
        `<div class="field"><label>结束日期</label><input class="input" type="date" data-cf="dt" style="width:148px"></div>` +
        `<div class="field"><label>账户范围</label><select class="select" data-cf="scope" style="width:236px">${scopeOpts}</select></div>` +
        `<div class="field grow"><label>关键字</label><input class="input" data-cf="q" placeholder="交易方名称 / 明细 / 类型，回车查询"></div>` +
        `<div class="field"><label>金额≥</label><input class="input" type="number" step="0.01" data-cf="min" style="width:104px" placeholder="最小"></div>` +
        `<div class="field"><label>金额≤</label><input class="input" type="number" step="0.01" data-cf="max" style="width:104px" placeholder="最大"></div>` +
        `<button class="btn soft" type="button" data-cf-search>${ico('search')}查询流水</button>` +
        `<button class="btn gold" type="button" data-cf-manual>${ico('plus')}手动录入回款</button>` +
        `</div>` +
        `<div class="row between mb-8"><div class="small muted">已选 <b data-cf-count style="color:var(--brand)">0</b> 笔流水</div><div class="small muted">每笔流水标明所属公司与银行账户</div></div>` +
        `<div data-cf-list>${loadingHtml('正在查询流水…')}</div>`,
      foot:
        `<button class="btn" type="button" data-close>关闭</button>` +
        `<button class="btn primary" type="button" data-cf-link>${ico('link')}关联所选流水</button>`,
    });

    let picked = new Set();
    function selectedIds() {
      return rows.filter((r) => picked.has(r.id) && !r.linked_other && !r.linked_this).map((r) => r.id);
    }
    function updateCount() {
      const el = m.body.querySelector('[data-cf-count]');
      if (el) el.textContent = String(selectedIds().length);
    }
    function statusCell(r) {
      if (r.linked_this) return '<span class="badge green">已手动关联本项目</span>';
      if (r.linked_other) return `<span class="badge gold" title="已手动关联到项目：${esc(r.linked_label || '')}">已关联 ${esc(r.linked_label || '其他项目')}</span>`;
      if (r.auto_this) return '<span class="badge blue" title="交易方名称与项目购买方一致，已自动匹配本项目；如需改为手动关联可勾选">自动匹配本项目</span>';
      if (r.auto_label) return `<span class="badge outline" title="自动匹配到项目：${esc(r.auto_label)}">自动匹配 ${esc(r.auto_label)}</span>`;
      if (r.ignored) return '<span class="badge outline">已取消自动关联（可手动关联）</span>';
      return '<span class="badge outline">可关联</span>';
    }
    function renderList() {
      const host = m.body.querySelector('[data-cf-list]');
      if (!rows.length) {
        host.innerHTML = emptyHtml('没有匹配的收入流水', '可以调整关键字、日期或金额范围后重新查询。', '', 'ledger');
        updateCount();
        return;
      }
      const pg = App.paginate('pick-collection-flows', rows);
      host.innerHTML =
        `<div class="preview-box" style="max-height:360px;overflow:auto"><table class="tbl"><thead><tr>` +
        `<th style="width:34px"></th><th>日期</th><th>所属账户（公司）</th><th>交易方名称</th><th class="num">收入金额</th><th>明细</th><th>类型</th><th>关联状态</th>` +
        `</tr></thead><tbody>` +
        pg.rows.map((r) => {
          const dis = !!(r.linked_other || r.linked_this);
          return (
            `<tr>` +
            `<td><input type="checkbox" data-cf-sel="${r.id}" ${picked.has(r.id) && !dis ? 'checked' : ''} ${dis ? 'disabled' : ''}></td>` +
            `<td class="mono nowrap">${esc(r.date)}</td>` +
            `<td class="nowrap small">${r.company_name ? `<span class="strong" style="font-weight:600">${esc(r.company_name)}</span> · ` : ''}${esc(r.account_label || openAccName(r))}</td>` +
            `<td class="wrap small">${esc(r.counterparty)}</td>` +
            `<td class="num income">${fmtNum(r.income)}</td>` +
            `<td class="wrap small muted"><div class="cell-2line" title="${esc(r.detail)}">${esc(r.detail) || '—'}</div></td>` +
            `<td class="nowrap">${typeBadge(r.type)}</td>` +
            `<td class="nowrap">${statusCell(r)}</td>` +
            `</tr>`
          );
        }).join('') + `</tbody></table></div>` + App.pagerHtml(pg, 'standalone');
      host.querySelectorAll('[data-cf-sel]').forEach((cb) => cb.addEventListener('change', () => {
        const id = Number(cb.dataset.cfSel);
        if (cb.checked) picked.add(id); else picked.delete(id);
        updateCount();
      }));
      App.bindPager(host, 'pick-collection-flows', renderList);
      updateCount();
    }
    async function search() {
      const p = (k) => (m.body.querySelector(`[data-cf="${k}"]`).value || '').trim();
      const host = m.body.querySelector('[data-cf-list]');
      host.innerHTML = loadingHtml('正在查询流水…');
      try {
        const res = await api('/api/collections/flows/search' + qs({
          company_id: App.state.companyId, project_code: key, q: p('q'), date_from: p('df'), date_to: p('dt'),
          min_amount: p('min'), max_amount: p('max'), scope: p('scope') || 'all',
        }));
        rows = res.flows || [];
        picked = new Set();
        App.pagerReset('pick-collection-flows');
        renderList();
      } catch (e) {
        host.innerHTML = emptyHtml('查询失败', e.message);
      }
    }
    m.body.querySelector('[data-cf-search]').addEventListener('click', search);
    m.body.querySelector('[data-cf-manual]').addEventListener('click', () => openManualCollectionReceipt(code, pname, onDone));
    m.body.querySelector('[data-cf="scope"]').addEventListener('change', search);
    m.body.querySelectorAll('[data-cf]').forEach((inp) => inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); search(); } }));
    m.foot.querySelector('[data-cf-link]').addEventListener('click', async () => {
      const ids = selectedIds();
      if (!ids.length) { toast('请先勾选要关联的流水', 'warn'); return; }
      const crossN = rows.filter((r) => picked.has(r.id) && !r.linked_other && !r.linked_this && r.is_cross_company).length;
      try {
        const res = await api('/api/collections/flows/link', { method: 'POST', body: { company_id: App.state.companyId, project_code: key, flow_ids: ids } });
        toast(`已关联 ${res.linked} 笔流水到项目「${key || '未分配项目'}」${crossN ? `（其中其他公司账户 ${crossN} 笔）` : ''}`, 'ok');
        m.close();
        if (onDone) onDone();
      } catch (e) { toast(e.message, 'err'); }
    });
    search();
  }

  // ==========================================================================
  // 模块 07：保证金查询
  // ==========================================================================
  const dp = { filters: { date_from: '', date_to: '', q: '' }, data: null };
  let dpSeq = 0;

  function dpReset() { dp.filters = { date_from: '', date_to: '', q: '' }; dp.data = null; }

  async function renderDeposits(container) {
    container.innerHTML = loadingHtml('正在加载保证金数据…');
    await loadDeposits(container, true);
  }

  async function loadDeposits(container, full) {
    const seq = ++dpSeq;
    const f = dp.filters;
    let res;
    try {
      res = await api('/api/deposits' + qs({ company_id: App.state.companyId, date_from: f.date_from, date_to: f.date_to, q: f.q }));
    } catch (e) { if (seq === dpSeq) App.renderError(container, e); return; }
    if (seq !== dpSeq) return;
    dp.data = res;
    if (full) paintDeposits(container);
    else paintDepositsDyn(container);
  }

  function paintDeposits(container) {
    const f = dp.filters;
    container.innerHTML =
      `<div class="page-head">` +
      `<div><div class="page-title"><span class="num-tag">09</span>保证金查询</div>` +
      `<div class="page-desc">自动筛选流水表中<b>类型为“往来”、明细含“保证金”的支出流水</b>生成统计；交易方名称与金额相同的收入流水自动归为退回记录，可维护项目名称与退回记录（支持从流水表查询勾选确认）。</div></div>` +
      `<div class="page-actions"><button class="btn gold" type="button" data-act="export">${ico('download')}导出 Excel</button></div>` +
      `</div>` +
      `<div class="toolbar" id="dp-filters">` +
      rangeFieldHtml(f, '保证金支出日期') + quickRangeHtml(f) +
      `<div class="field grow"><label>关键字</label><input class="input" data-f="q" value="${esc(f.q)}" placeholder="搜索交易方名称 / 项目名称 / 明细，回车查询"></div>` +
      `<button class="btn soft" type="button" data-act="query">${ico('search')}查询</button>` +
      `<button class="btn ghost" type="button" data-act="reset">重置</button>` +
      `</div>` +
      `<div id="dp-dyn"></div>`;

    container.querySelector('[data-act="export"]').addEventListener('click', () => {
      const q = qs({ company_id: App.state.companyId, date_from: f.date_from, date_to: f.date_to, q: f.q });
      App.download('/api/export/deposits' + q).catch((e) => toast(e.message, 'err'));
    });
    bindRange(container, dp.filters, () => { App.pagerReset('deposits'); App.pagerReset('deposits-pending'); loadDeposits(container, false); });
    const qInput = container.querySelector('[data-f="q"]');
    qInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); dp.filters.q = qInput.value.trim(); App.pagerReset('deposits'); App.pagerReset('deposits-pending'); loadDeposits(container, false); } });
    qInput.addEventListener('input', debounce(() => { dp.filters.q = qInput.value.trim(); App.pagerReset('deposits'); App.pagerReset('deposits-pending'); loadDeposits(container, false); }, 420));
    container.querySelector('[data-act="query"]').addEventListener('click', () => { dp.filters.q = qInput.value.trim(); App.pagerReset('deposits'); App.pagerReset('deposits-pending'); loadDeposits(container, false); });
    container.querySelector('[data-act="reset"]').addEventListener('click', () => { dp.filters = { date_from: '', date_to: '', q: '' }; App.pagerReset('deposits'); App.pagerReset('deposits-pending'); loadDeposits(container, true); });
    paintDepositsDyn(container);
  }

  function paintDepositsDyn(container) {
    const host = container.querySelector('#dp-dyn');
    if (!host || !dp.data) return;
    const d = dp.data;
    const s = d.summary || {};
    const rows = d.deposits || [];
    const pending = d.pending || [];
    const canEdit = App.canEdit('guarantee');
    const pgDep = App.paginate('deposits', rows);
    const pgPend = App.paginate('deposits-pending', pending);

    const statusBadge = (st) => {
      if (st === 'returned') return '<span class="badge green">已退回</span>';
      if (st === 'partial') return '<span class="badge gold">部分退回</span>';
      return '<span class="badge outline">未退回</span>';
    };

    let html =
      `<div class="stat-row">` +
      `<div class="stat-card"><div class="label">保证金笔数</div><div class="value">${s.count}<small> 笔</small></div><div class="sub">已退回 ${s.returned_count || 0} · 未退回 ${s.pending_count || 0}</div></div>` +
      `<div class="stat-card net"><div class="label">保证金金额合计</div><div class="value"><small>¥</small>${fmtNum(s.amount)}</div><div class="sub">流水类型往来 · 明细含保证金 · 支出</div></div>` +
      `<div class="stat-card income"><div class="label">已退回金额</div><div class="value"><small>¥</small>${fmtNum(s.refunded_amount)}</div><div class="sub">同交易方同金额收入流水自动归集 + 手动确认</div></div>` +
      `<div class="stat-card expense"><div class="label">待退回金额</div><div class="value"><small>¥</small>${fmtNum(s.pending_amount)}</div><div class="sub">未退回保证金 ${pending.length} 笔</div></div>` +
      `</div>`;

    // 保证金统计表（全部，放在下方）
    let statsHtml = '';
    statsHtml +=
      `<div class="card"><div class="card-head"><div><div class="card-title"><span class="dot"></span>保证金统计表</div>` +
      `<div class="card-sub">来源：流水表中类型为“往来”、明细包含“保证金”的支出流水；交易方名称相同且金额相同的收入流水自动归为退回记录，可点击“维护退回记录”查询流水勾选确认，项目名称可直接在表格中修改</div></div>` +
      `<span class="badge outline">${rows.length} 笔 · ¥${fmtNum(s.amount)}</span></div><div class="card-body flush">`;
    if (!rows.length) {
      statsHtml += emptyHtml('暂无保证金记录', '流水表中没有找到类型为“往来”且明细包含“保证金”的支出流水；请确认流水表中相关记录的明细包含“保证金”且类型为“往来”。', '', 'shield');
    } else {
      statsHtml +=
        `<div class="table-wrap"><table class="tbl"><thead><tr>` +
        `<th class="center" style="width:52px">序号</th><th>日期</th><th>交易方名称</th><th>项目名称</th>` +
        `<th class="num">保证金金额</th><th class="num">已退回金额</th><th class="num">待退回金额</th><th class="center">退回状态</th>` +
        `<th>退回记录</th><th class="right">操作</th>` +
        `</tr></thead><tbody>` +
        pgDep.rows.map((r, idx) => {
          const refunds = r.refunds || [];
          const chips = refunds.length
            ? refunds.map((rf) => `<span class="chip" title="${esc(rf.detail || '')}${rf.account_label ? ' · ' + esc(rf.account_label) : ''}">${esc(rf.date)} · ¥${fmtNum(rf.amount)}</span>`).join('') +
              (r.refund_mode === 'auto' ? ' <span class="badge outline" title="系统按交易方相同、金额相同自动匹配">自动</span>' : ' <span class="badge blue" title="手动查询流水勾选确认">手动确认</span>')
            : '<span class="num-zero">暂无退回</span>';
          return (
            `<tr>` +
            `<td class="center mono">${pgDep.start + idx + 1}</td>` +
            `<td class="mono nowrap">${esc(r.date)}</td>` +
            `<td class="wrap small"><span class="strong" style="font-weight:600">${esc(r.counterparty)}</span>${r.detail ? `<div class="small muted cell-2line" title="${esc(r.detail)}">${esc(r.detail)}</div>` : ''}</td>` +
            `<td><input class="input" data-proj="${r.id}" value="${esc(r.project_name)}" placeholder="${canEdit ? '填写项目名称' : '—'}" maxlength="120" style="width:158px;height:28px;padding:2px 6px;font-size:12px" ${canEdit ? '' : 'disabled'}></td>` +
            `<td class="num">${fmtNum(r.amount)}</td>` +
            `<td class="num income">${r.refunded_amount ? fmtNum(r.refunded_amount) : '<span class="num-zero">—</span>'}</td>` +
            `<td class="num ${r.pending_amount > 0.005 ? 'expense' : ''}">${fmtNum(r.pending_amount)}</td>` +
            `<td class="center nowrap">${statusBadge(r.status)}</td>` +
            `<td class="wrap"><div style="display:flex;flex-wrap:wrap;gap:2px;max-width:330px">${chips}</div></td>` +
            `<td class="ops">${canEdit ? `<button class="btn link" type="button" data-refund="${r.id}">维护退回记录</button>` : '<span class="muted small">—</span>'}</td>` +
            `</tr>`
          );
        }).join('') +
        `</tbody></table></div>` + App.pagerHtml(pgDep);
    }
    statsHtml += `</div></div>`;

    // 未退回保证金明细（放在上方）
    let pendingHtml = '';
    pendingHtml +=
      `<div class="card"><div class="card-head"><div><div class="card-title"><span class="dot" style="background:var(--red)"></span>未退回保证金明细</div>` +
      `<div class="card-sub">自动列出待退回金额大于 0 的保证金（待退回金额 = 保证金金额 − 已退回金额）</div></div>` +
      `<span class="badge gold">${pending.length} 笔 · 待退回 ¥${fmtNum(s.pending_amount)}</span></div><div class="card-body flush">`;
    if (!pending.length) {
      pendingHtml += emptyHtml('没有未退回的保证金', '当前筛选范围内所有保证金的待退回金额均为 0。', '', 'check');
    } else {
      pendingHtml +=
        `<div class="table-wrap"><table class="tbl"><thead><tr>` +
        `<th class="center" style="width:52px">序号</th><th>项目名称</th><th>交易方名称</th><th class="num">保证金金额</th><th class="num">待退回金额</th>` +
        `</tr></thead><tbody>` +
        pgPend.rows.map((r, idx) =>
          `<tr>` +
          `<td class="center mono">${pgPend.start + idx + 1}</td>` +
          `<td class="wrap">${esc(r.project_name) || '<span class="num-zero">—</span>'}</td>` +
          `<td class="wrap"><span class="strong" style="font-weight:600">${esc(r.counterparty)}</span></td>` +
          `<td class="num">${fmtNum(r.amount)}</td>` +
          `<td class="num expense">${fmtNum(r.pending_amount)}</td>` +
          `</tr>`
        ).join('') +
        `</tbody></table></div>` + App.pagerHtml(pgPend);
    }
    pendingHtml += `</div></div>`;
    html += pendingHtml + statsHtml;
    host.innerHTML = html;
    App.bindPager(host, 'deposits', () => paintDepositsDyn(container));
    App.bindPager(host, 'deposits-pending', () => paintDepositsDyn(container));

    host.querySelectorAll('[data-proj]').forEach((inp) => {
      if (!canEdit) return;
      const save = async () => {
        const txId = Number(inp.dataset.proj);
        const row = rows.find((x) => x.id === txId);
        const val = inp.value.trim();
        if (row && val === (row.project_name || '').trim()) return;
        try {
          await api('/api/deposits/meta', { method: 'POST', body: { company_id: App.state.companyId, tx_id: txId, project_name: val } });
          toast('项目名称已保存', 'ok');
          await loadDeposits(container, false);
        } catch (e) {
          toast(e.message, 'err');
          inp.value = row ? (row.project_name || '') : '';
        }
      };
      inp.addEventListener('change', save);
      inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); inp.blur(); } });
    });
    host.querySelectorAll('[data-refund]').forEach((b) => b.addEventListener('click', () => {
      const row = rows.find((x) => x.id === Number(b.dataset.refund));
      if (row) openDepositRefundModal(container, row);
    }));
  }

  function openDepositRefundModal(container, dep) {
    let rows = [];
    const m = openModal({
      title: `维护退回记录 · ${esc(dep.counterparty)} ¥${fmtNum(dep.amount)}`,
      size: 'xxl',
      html:
        `<div class="detail-grid" style="grid-template-columns:repeat(auto-fit,minmax(130px,1fr));margin-bottom:12px">` +
        `<div><div class="k" style="font-size:11.5px;color:var(--faint)">保证金日期</div><div class="v mono">${esc(dep.date)}</div></div>` +
        `<div><div class="k" style="font-size:11.5px;color:var(--faint)">项目名称</div><div class="v">${esc(dep.project_name) || '—'}</div></div>` +
        `<div><div class="k" style="font-size:11.5px;color:var(--faint)">保证金金额</div><div class="v money">¥${fmtNum(dep.amount)}</div></div>` +
        `<div><div class="k" style="font-size:11.5px;color:var(--faint)">已退回 / 待退回</div><div class="v money">¥${fmtNum(dep.refunded_amount)} / ¥${fmtNum(dep.pending_amount)}</div></div>` +
        `</div>` +
        `<div class="notice info" style="margin-bottom:12px">${ico('info')}<div>系统默认按“交易方名称相同且金额相同”的收入流水自动归为退回记录；也可在下方查询流水表并勾选确认，保存后以手动勾选的流水为准。点击“恢复自动匹配”可恢复系统自动归集。</div></div>` +
        `<div class="toolbar" style="margin-bottom:10px">` +
        `<div class="field"><label>开始日期</label><input class="input" type="date" data-rf="df" style="width:148px"></div>` +
        `<div class="field"><label>结束日期</label><input class="input" type="date" data-rf="dt" style="width:148px"></div>` +
        `<div class="field grow"><label>关键字</label><input class="input" data-rf="q" value="${esc(dep.counterparty || '')}" placeholder="交易方名称 / 明细 / 类型，回车查询"></div>` +
        `<div class="field"><label>金额≥</label><input class="input" type="number" step="0.01" data-rf="min" value="${dep.amount}" style="width:110px"></div>` +
        `<div class="field"><label>金额≤</label><input class="input" type="number" step="0.01" data-rf="max" value="${dep.amount}" style="width:110px"></div>` +
        `<button class="btn soft" type="button" data-rf-search>${ico('search')}查询流水</button>` +
        `</div>` +
        `<div class="row between mb-8"><div class="small muted">已勾选 <b data-rf-count style="color:var(--brand)">0</b> 笔收入流水作为退回记录（已作为其他保证金退回的流水不能重复勾选）</div></div>` +
        `<div data-rf-list>${loadingHtml('正在查询流水…')}</div>`,
      foot:
        `<button class="btn" type="button" data-close>关闭</button>` +
        `<button class="btn ghost" type="button" data-rf-auto>${ico('refresh')}恢复自动匹配</button>` +
        `<button class="btn primary" type="button" data-rf-save>${ico('check')}保存勾选确认</button>`,
    });

    let picked = new Set();
    function selectedIds() {
      return rows.filter((r) => picked.has(r.id) && !r.used_other).map((r) => r.id);
    }
    function updateCount() {
      const el = m.body.querySelector('[data-rf-count]');
      if (el) el.textContent = String(selectedIds().length);
    }
    function renderList() {
      const host = m.body.querySelector('[data-rf-list]');
      if (!rows.length) {
        host.innerHTML = emptyHtml('没有匹配的收入流水', '可以调整关键字、日期或金额范围后重新查询；例如清空金额条件查看该交易方的全部收入流水。', '', 'ledger');
        updateCount();
        return;
      }
      const pg = App.paginate('pick-deposit-flows', rows);
      host.innerHTML =
        `<div class="preview-box" style="max-height:340px;overflow:auto"><table class="tbl"><thead><tr>` +
        `<th style="width:34px"></th><th>日期</th><th>所属账户</th><th>交易方名称</th><th class="num">收入金额</th><th>明细</th><th>类型</th><th>关联状态</th>` +
        `</tr></thead><tbody>` +
        pg.rows.map((r) =>
          `<tr>` +
          `<td><input type="checkbox" data-rf-sel="${r.id}" ${picked.has(r.id) && !r.used_other ? 'checked' : ''} ${r.used_other ? 'disabled' : ''}></td>` +
          `<td class="mono nowrap">${esc(r.date)}</td>` +
          `<td class="nowrap small">${esc(openAccName(r))}</td>` +
          `<td class="wrap small">${esc(r.counterparty)}</td>` +
          `<td class="num income">${fmtNum(r.income)}</td>` +
          `<td class="wrap small muted"><div class="cell-2line" title="${esc(r.detail)}">${esc(r.detail) || '—'}</div></td>` +
          `<td class="nowrap">${typeBadge(r.type)}</td>` +
          `<td class="nowrap">${r.selected_this ? '<span class="badge green">本保证金退回</span>' : (r.used_other ? `<span class="badge gold" title="已归为：${esc(r.used_label)}">其他保证金退回</span>` : '<span class="badge outline">可勾选</span>')}</td>` +
          `</tr>`
        ).join('') + `</tbody></table></div>` + App.pagerHtml(pg, 'standalone');
      host.querySelectorAll('[data-rf-sel]').forEach((cb) => cb.addEventListener('change', () => {
        const id = Number(cb.dataset.rfSel);
        if (cb.checked) picked.add(id); else picked.delete(id);
        updateCount();
      }));
      App.bindPager(host, 'pick-deposit-flows', renderList);
      updateCount();
    }
    async function search() {
      const p = (k) => (m.body.querySelector(`[data-rf="${k}"]`).value || '').trim();
      const host = m.body.querySelector('[data-rf-list]');
      host.innerHTML = loadingHtml('正在查询流水…');
      try {
        const res = await api('/api/deposits/flows/search' + qs({
          company_id: App.state.companyId, tx_id: dep.id, q: p('q'), date_from: p('df'), date_to: p('dt'),
          min_amount: p('min'), max_amount: p('max'),
        }));
        rows = res.flows || [];
        picked = new Set(rows.filter((r) => r.selected_this && !r.used_other).map((r) => r.id));
        App.pagerReset('pick-deposit-flows');
        renderList();
      } catch (e) {
        host.innerHTML = emptyHtml('查询失败', e.message);
      }
    }
    async function save(mode) {
      const body = { company_id: App.state.companyId, tx_id: dep.id, mode };
      if (mode === 'manual') {
        const ids = selectedIds();
        body.flow_ids = ids;
      }
      try {
        const res = await api('/api/deposits/refunds', { method: 'POST', body });
        toast(mode === 'auto' ? '已恢复自动匹配退回记录' : `已保存退回记录（${res.count} 笔）`, 'ok');
        m.close();
        await loadDeposits(container, false);
      } catch (e) { toast(e.message, 'err'); }
    }
    m.body.querySelector('[data-rf-search]').addEventListener('click', search);
    m.body.querySelectorAll('[data-rf]').forEach((inp) => inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); search(); } }));
    m.foot.querySelector('[data-rf-save]').addEventListener('click', () => save('manual'));
    m.foot.querySelector('[data-rf-auto]').addEventListener('click', () => save('auto'));
    search();
  }

  // ==========================================================================
  // 模块 02：报销登记
  // ==========================================================================
  const rb = { filters: { date_from: '', date_to: '', q: '', type: '', project: '' }, data: null, projects: [], sel: new Set() };
  let rbSeq = 0;

  function rbReset() { rb.filters = { date_from: '', date_to: '', q: '', type: '', project: '' }; rb.data = null; rb.sel = new Set(); }

  async function renderReimburse(container) {
    container.innerHTML = loadingHtml('正在加载报销登记…');
    await loadReimburse(container, true);
  }

  async function loadReimburse(container, full) {
    const seq = ++rbSeq;
    rb.sel = new Set();
    const f = rb.filters;
    let res, pres;
    try {
      const arr = await Promise.all([
        api('/api/reimburse' + qs({ company_id: App.state.companyId, date_from: f.date_from, date_to: f.date_to, q: f.q, type: f.type, project: f.project })),
        api('/api/projects' + qs({ company_id: App.state.companyId })),
      ]);
      res = arr[0]; pres = arr[1];
    } catch (e) { if (seq === rbSeq) App.renderError(container, e); return; }
    if (seq !== rbSeq) return;
    rb.data = res;
    rb.projects = pres.projects || [];
    if (res.fee_types) App.state.feeTypes = res.fee_types;
    if (full) paintReimburse(container);
    else paintReimburseDyn(container);
  }

  function rbProjectOptions(selected) {
    const seen = {};
    const list = [];
    (rb.projects || []).forEach((p) => {
      const c = (p.code || '').trim();
      if (!c || seen[c.toUpperCase()]) return;
      seen[c.toUpperCase()] = 1;
      list.push({ code: c, name: p.name || '', outside: false });
    });
    const ps = (rb.data && rb.data.project_summary && rb.data.project_summary.projects) || [];
    ps.forEach((g) => {
      const c = (g.project_code || '').trim();
      if (!c || seen[c.toUpperCase()]) return;
      seen[c.toUpperCase()] = 1;
      list.push({ code: c, name: g.project_name || '', outside: true });
    });
    list.sort((a, b) => App.compareProjectCodes(a.code, b.code));
    let html = `<option value="">全部项目</option>` +
      `<option value="__none__" ${selected === '__none__' ? 'selected' : ''}>未关联项目</option>` +
      list.map((p) => `<option value="${esc(p.code)}" ${selected && selected !== '__none__' && selected.toUpperCase() === p.code.toUpperCase() ? 'selected' : ''}>${esc(p.code)}${p.name ? ' · ' + esc(p.name) : ''}${p.outside ? '（库外）' : ''}</option>`).join('');
    if (selected && selected !== '__none__' && !list.some((p) => p.code.toUpperCase() === selected.toUpperCase())) {
      html += `<option value="${esc(selected)}" selected>${esc(selected)}</option>`;
    }
    return html;
  }

  function rbProjectLabel(code) {
    if (!code) return '';
    if (code === '__none__') return '未关联项目';
    const p = (rb.projects || []).find((x) => (x.code || '').toUpperCase() === code.toUpperCase());
    const g = ((rb.data && rb.data.project_summary && rb.data.project_summary.projects) || []).find((x) => (x.project_code || '').toUpperCase() === code.toUpperCase());
    const nm = (p && p.name) || (g && g.project_name) || '';
    return nm ? `${code} · ${nm}` : code;
  }

  function paintReimburse(container) {
    const f = rb.filters;
    const canAdd = App.canAdd('reimburse');
    container.innerHTML =
      `<div class="page-head">` +
      `<div><div class="page-title"><span class="num-tag">03</span>报销登记</div>` +
      `<div class="page-desc">支持从日常流水表的“报销”工作表导入或逐笔登记；<b>类型</b>决定该笔报销在“汇总查询统计”中的归入小类。统计区间按支付日期（未填则按报销日期）归属，可按项目编码筛选，下方按项目汇总报销费用。</div></div>` +
      `<div class="page-actions">` +
      `<button class="btn" type="button" data-act="records">${ico('clock')}导入/新增记录</button>` +
      (canAdd ? `<button class="btn" type="button" data-act="import">${ico('upload')}导入报销数据</button>` : '') +
      (canAdd ? `<button class="btn primary" type="button" data-act="new">${ico('plus')}新增报销</button>` : '') +
      `<button class="btn gold" type="button" data-act="export">${ico('download')}导出 Excel</button>` +
      `</div></div>` +
      `<div class="toolbar" id="rb-filters">` +
      rangeFieldHtml(f, '日期区间（按支付日期）') + quickRangeHtml(f) +
      `<div class="field"><label>项目编码</label><select class="select" data-f="project" data-combo data-combo-tip="输入项目编码或名称模糊搜索" style="width:210px">${rbProjectOptions(f.project)}</select></div>` +
      `<div class="field"><label>费用类型</label><select class="select" data-f="type" style="width:150px">${typeOptions(f.type, { onlyExpense: true, emptyLabel: '全部费用类型', activeOnly: false })}</select></div>` +
      `<div class="field grow"><label>关键字</label><input class="input" data-f="q" value="${esc(f.q)}" placeholder="搜索支付对象 / 报销内容 / 备注，回车查询"></div>` +
      `<button class="btn soft" type="button" data-act="query">${ico('search')}查询</button>` +
      `<button class="btn ghost" type="button" data-act="reset">重置</button>` +
      `</div>` +
      `<div id="rb-dyn"></div>`;

    App.enhanceCombos(container);
    const bImport = container.querySelector('[data-act="import"]');
    if (bImport) bImport.addEventListener('click', () => openReimbImport(container));
    container.querySelector('[data-act="records"]').addEventListener('click', () => {
      App.openRecordsDrawer({ module: 'reimburse', onChanged: () => loadReimburse(container, false) });
    });
    const bNew = container.querySelector('[data-act="new"]');
    if (bNew) bNew.addEventListener('click', () => reimbModal(container, null));
    container.querySelector('[data-act="export"]').addEventListener('click', () => {
      const q = qs({ company_id: App.state.companyId, date_from: f.date_from, date_to: f.date_to, q: f.q, type: f.type, project: f.project });
      App.download('/api/export/reimburse' + q).catch((e) => toast(e.message, 'err'));
    });
    bindRange(container, rb.filters, () => { App.pagerReset('rb-pj'); App.pagerReset('rb-reimburse'); loadReimburse(container, false); });
    container.querySelector('[data-f="type"]').addEventListener('change', () => applyRbFilters(container));
    container.querySelector('[data-f="project"]').addEventListener('change', () => applyRbFilters(container));
    const qInput = container.querySelector('[data-f="q"]');
    qInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); applyRbFilters(container); } });
    qInput.addEventListener('input', debounce(() => applyRbFilters(container), 420));
    container.querySelector('[data-act="query"]').addEventListener('click', () => applyRbFilters(container));
    container.querySelector('[data-act="reset"]').addEventListener('click', () => { rb.filters = { date_from: '', date_to: '', q: '', type: '', project: '' }; App.pagerReset('rb-pj'); App.pagerReset('rb-reimburse'); loadReimburse(container, true); });
    paintReimburseDyn(container);
  }

  function applyRbFilters(container) {
    rb.filters.type = container.querySelector('[data-f="type"]').value;
    rb.filters.project = container.querySelector('[data-f="project"]').value;
    rb.filters.q = (container.querySelector('[data-f="q"]').value || '').trim();
    App.pagerReset('rb-pj'); App.pagerReset('rb-reimburse');
    loadReimburse(container, false);
  }

  function paintReimburseDyn(container) {
    const host = container.querySelector('#rb-dyn');
    if (!host || !rb.data) return;
    const rows = rb.data.reimbursements || [];
    const s = rb.data.summary || {};
    const canAdd = App.canAdd('reimburse');
    const canEdit = App.canEdit('reimburse');
    const canDelete = App.canDelete('reimburse');
    const f = rb.filters;
    const ps = rb.data.project_summary || { projects: [], unassigned: { count: 0, amount: 0 }, total_amount: 0 };
    const pgPj = App.paginate('rb-pj', ps.projects || []);
    const pgRb = App.paginate('rb-reimburse', rows);
    const byType = {};
    rows.forEach((r) => { const k = (r.type || '').trim() || '未分类'; byType[k] = (byType[k] || 0) + Number(r.amount || 0); });
    const topTypes = Object.keys(byType).filter((t) => t !== '未分类').sort((a, b) => byType[b] - byType[a]).slice(0, 4);
    const curLabel = rbProjectLabel(f.project);
    let html =
      `<div class="stat-row" style="grid-template-columns:repeat(auto-fit,minmax(180px,260px))">` +
      `<div class="stat-card"><div class="label">报销笔数</div><div class="value">${s.count}<small> 笔</small></div><div class="sub">${f.project ? esc(curLabel) : '当前筛选范围'}</div></div>` +
      `<div class="stat-card expense"><div class="label">支付金额合计</div><div class="value"><small>¥</small>${fmtNum(s.amount)}</div><div class="sub">${topTypes.length ? topTypes.map((t) => `${esc(t)} ¥${fmtNum(byType[t])}`).join(' · ') : (s.count ? '未填写费用类型' : '按类型计入汇总统计')}</div></div>` +
      `</div>`;

    if (f.project) {
      html += noticeHtml('info', `当前按项目 <b>${esc(curLabel)}</b> 查询：共 <b>${s.count}</b> 笔报销，合计 <b>¥${fmtNum(s.amount)}</b>。` +
        `<button class="btn xs soft" type="button" data-clear-proj style="margin-left:8px">查看全部项目</button>`);
    }

    // 报销明细卡片（放在上方）；按项目汇总报销费用卡片（放在下方）
    const pjList = ps.projects || [];
    const un = ps.unassigned || { count: 0, amount: 0 };
    let summaryHtml = '';
    if (pjList.length || un.count) {
      const pjRow = (g) => {
        const active = f.project && f.project.toUpperCase() === String(g.code || '').toUpperCase();
        const types = (g.types || []).filter((t) => t.type && t.type !== '未分类').slice(0, 3).map((t) => `<span class="chip">${esc(t.type)} ¥${fmtNum(t.amount)}</span>`).join(' ');
        return (
          `<tr class="clickable ${active ? 'sel' : ''}" data-pcode="${esc(g.code)}" title="点击查看该项目的报销明细">` +
          `<td class="nowrap">${g.code ? `<span class="badge blue mono">${esc(g.code)}</span>` : '<span class="badge outline">未关联</span>'}${g.outside ? ' <span class="badge outline">库外</span>' : ''}</td>` +
          `<td class="wrap small">${esc(g.name) || '<span class="num-zero">—</span>'}</td>` +
          `<td class="num center">${g.count}</td>` +
          `<td class="num strong"><b>${fmtNum(g.amount)}</b></td>` +
          `<td style="min-width:120px">${progressHtml(g.pct || 0)}</td>` +
          `<td class="wrap small">${types || '<span class="num-zero">未填写类型</span>'}</td>` +
          `</tr>`
        );
      };
      summaryHtml +=
        `<div class="card"><div class="card-head"><div><div class="card-title">按项目汇总报销费用</div>` +
        `<div class="card-sub">按项目编码汇总当前条件下的报销支出，点击任意一行即可查看该项目的报销明细；合计 ¥${fmtNum(ps.total_amount || 0)} · 共 ${pjList.length} 个项目${un.count ? ` · 未关联项目 ${un.count} 笔 ¥${fmtNum(un.amount)}` : ''}</div></div>` +
        `<button class="btn xs ghost" type="button" data-clear-proj>${f.project ? '查看全部项目' : '全部项目'}</button></div>` +
        `<div class="card-body flush"><div class="table-wrap"><table class="tbl" id="rb-pj-table">` +
        `<thead><tr><th>项目编码</th><th>项目名称</th><th class="center">报销笔数</th><th class="num">报销金额</th><th>占比</th><th>费用类型构成</th></tr></thead><tbody>` +
        pgPj.rows.map((g) => pjRow({ code: g.project_code, name: g.project_name, outside: !g.in_library, count: g.count, amount: g.amount, pct: g.pct, types: g.types })).join('') +
        (un.count && pgPj.page === pgPj.pages ? pjRow({ code: '', name: '未填写项目编码的报销（不计入任何项目）', outside: false, count: un.count, amount: un.amount, pct: un.pct, types: [] }) : '') +
        `</tbody></table></div>` + App.pagerHtml(pgPj) + `</div></div>`;
    }

    if (!rows.length) {
      html += `<div class="card">${emptyHtml(f.project ? `「${curLabel}」暂无报销记录` : '暂无报销记录',
        f.project ? '当前日期区间、费用类型或关键字条件下，该项目没有报销记录；可调整筛选条件或点击“查看全部项目”。' : '可以导入日常流水表中的“报销”工作表，或点击“新增报销”逐笔登记。',
        canAdd ? `<button class="btn primary" type="button" data-act="empty-new">${ico('plus')}新增报销</button>` : '', 'wallet')}</div>`;
    } else {
      html +=
        (canDelete
          ? `<div class="row between mb-8" data-rb-bulk style="gap:12px;flex-wrap:wrap">` +
            `<div class="small muted">已选 <b data-sel-count style="color:var(--brand)">0</b> 笔报销记录，勾选多笔后可在右侧批量删除</div>` +
            `<button class="btn sm danger" type="button" data-bulk-del disabled>${ico('trash')}批量删除所选<span data-bulk-n></span></button>` +
            `</div>`
          : '') +
        `<div class="card"><div class="card-head"><div class="card-title">报销明细${f.project ? ` · ${esc(curLabel)}` : ''}</div></div><div class="card-body flush"><div class="table-wrap"><table class="tbl">` +
        `<thead><tr>${canDelete ? '<th class="center" style="width:34px"><input type="checkbox" data-check-all title="全选本页"></th>' : ''}<th>日期</th><th>支付对象</th><th class="num">支付金额</th><th>项目编码</th><th>项目名称</th><th>报销内容（详细）</th><th>类型</th><th>支付方式</th><th>支付日期</th><th>备注（实际发生）</th><th class="center">来源</th><th class="right">操作</th></tr></thead><tbody>` +
        pgRb.rows.map((r) =>
          `<tr data-rid="${r.id}"${rb.sel.has(r.id) ? ' class="sel"' : ''}>` +
          (canDelete ? `<td class="center"><input type="checkbox" data-rb-sel="${r.id}" title="勾选后可批量删除"${rb.sel.has(r.id) ? ' checked' : ''}></td>` : '') +
          `<td class="mono nowrap">${esc(r.date)}</td>` +
          `<td class="nowrap"><span class="strong" style="font-weight:600">${esc(r.payee)}</span></td>` +
          `<td class="num expense">${fmtNum(r.amount)}</td>` +
          `<td class="nowrap">${r.project_code ? `<span class="badge blue mono">${esc(r.project_code)}</span>` : '<span class="num-zero">—</span>'}</td>` +
          `<td class="wrap small">${esc(r.project_name) || '<span class="num-zero">—</span>'}</td>` +
          `<td class="wrap small"><div class="cell-2line" title="${esc(r.content)}">${esc(r.content) || '—'}</div></td>` +
          `<td class="nowrap">${typeBadge(r.type)}</td>` +
          `<td class="nowrap small">${esc(r.pay_method) || '<span class="num-zero">—</span>'}</td>` +
          `<td class="mono nowrap">${esc(r.pay_date) || '<span class="num-zero">—</span>'}</td>` +
          `<td class="wrap small muted"><div class="cell-2line" title="${esc(r.note)}">${esc(r.note) || '—'}</div></td>` +
          `<td class="center nowrap"><span class="badge ${r.source === 'import' ? 'green' : 'outline'}">${r.source === 'import' ? '导入' : '手工'}</span></td>` +
          `<td class="ops">${canEdit || canDelete ? `${canEdit ? `<button class="btn link" type="button" data-edit="${r.id}">编辑</button>` : ''}${canDelete ? `<button class="btn link danger" type="button" data-del="${r.id}">删除</button>` : ''}` : '<span class="muted small">—</span>'}</td>` +
          `</tr>`
        ).join('') +
        `</tbody></table></div>` + App.pagerHtml(pgRb) + `</div></div>`;
    }
    html += summaryHtml;
    host.innerHTML = html;
    App.bindPager(host, 'rb-pj', () => paintReimburseDyn(container));
    App.bindPager(host, 'rb-reimburse', () => paintReimburseDyn(container));
    // 点击“按项目汇总”行 → 筛选该项目；再次点击当前行 / 点“查看全部项目” → 取消项目筛选
    const setRbProject = (code) => {
      rb.filters.project = code;
      const sel = container.querySelector('[data-f="project"]');
      if (sel) {
        if (code && ![...sel.options].some((o) => o.value === code)) {
          const o = document.createElement('option');
          o.value = code;
          o.textContent = code === '__none__' ? '未关联项目' : code;
          sel.insertBefore(o, sel.options[1] || null);
        }
        sel.value = code;
      }
      applyRbFilters(container);
    };
    host.querySelectorAll('[data-clear-proj]').forEach((b) => b.addEventListener('click', () => setRbProject('')));
    host.querySelectorAll('tr[data-pcode]').forEach((tr) => tr.addEventListener('click', () => {
      const code = tr.dataset.pcode ? tr.dataset.pcode : '__none__';
      const cur = (f.project || '').toUpperCase();
      setRbProject(cur && cur === code.toUpperCase() ? '' : code);
    }));
    const en = host.querySelector('[data-act="empty-new"]');
    if (en) en.addEventListener('click', () => reimbModal(container, null));
    host.querySelectorAll('[data-edit]').forEach((b) => b.addEventListener('click', () => {
      const rec = rows.find((x) => x.id === Number(b.dataset.edit));
      if (rec) reimbModal(container, rec);
    }));
    host.querySelectorAll('[data-del]').forEach((b) => b.addEventListener('click', () => {
      const rec = rows.find((x) => x.id === Number(b.dataset.del));
      if (!rec) return;
      confirm({
        title: '删除报销记录', danger: true, okText: '确认删除',
        text: `确定删除 ${esc(rec.date)} 支付给「${esc(rec.payee)}」的报销（${esc(rec.type)}，¥${fmtNum(rec.amount)}）吗？<br>删除后汇总查询统计中该费用小类会同步减少。`,
        onOk: async () => {
          await api('/api/reimburse/' + rec.id, { method: 'DELETE' });
          toast('报销记录已删除', 'ok');
          await loadReimburse(container, false);
        },
      });
    }));

    // 批量选择与批量删除
    const bulkBtn = host.querySelector('[data-bulk-del]');
    const selCount = host.querySelector('[data-sel-count]');
    const checkAll = host.querySelector('[data-check-all]');
    function updateBulk() {
      const n = rb.sel.size;
      if (selCount) selCount.textContent = String(n);
      if (bulkBtn) {
        bulkBtn.disabled = n === 0;
        const sp = bulkBtn.querySelector('[data-bulk-n]');
        if (sp) sp.textContent = n ? `（${n}）` : '';
      }
      if (checkAll) {
        const pageSel = pgRb.rows.reduce((n, r) => n + (rb.sel.has(r.id) ? 1 : 0), 0);
        checkAll.checked = pgRb.rows.length > 0 && pageSel === pgRb.rows.length;
        checkAll.indeterminate = pageSel > 0 && pageSel < pgRb.rows.length;
      }
    }
    host.querySelectorAll('[data-rb-sel]').forEach((cb) => cb.addEventListener('change', () => {
      const id = Number(cb.dataset.rbSel);
      if (cb.checked) rb.sel.add(id);
      else rb.sel.delete(id);
      const tr = cb.closest('tr');
      if (tr) tr.classList.toggle('sel', cb.checked);
      updateBulk();
    }));
    if (checkAll) checkAll.addEventListener('change', () => {
      pgRb.rows.forEach((r) => { if (checkAll.checked) rb.sel.add(r.id); else rb.sel.delete(r.id); });
      host.querySelectorAll('[data-rb-sel]').forEach((cb) => {
        const id = Number(cb.dataset.rbSel);
        cb.checked = rb.sel.has(id);
        const tr = cb.closest('tr');
        if (tr) tr.classList.toggle('sel', cb.checked);
      });
      updateBulk();
    });
    updateBulk();
    if (bulkBtn) bulkBtn.addEventListener('click', async () => {
      const selected = rows.filter((r) => rb.sel.has(r.id));
      if (!selected.length) { toast('请先勾选要删除的报销记录', 'warn'); return; }
      const total = selected.reduce((a, r) => a + Number(r.amount || 0), 0);
      const box = `<div class="small">` +
        selected.slice(0, 8).map((r) =>
          `<div class="row between" style="gap:10px"><span class="mono">${esc(r.date)}</span><span class="ellipsis" style="flex:1">${esc(r.payee || '')}${r.type ? ' · ' + esc(r.type) : ''}</span><span class="mono">¥${fmtNum(r.amount)}</span></div>`
        ).join('') +
        (selected.length > 8 ? `<div class="muted" style="margin-top:4px">…等共 ${selected.length} 笔</div>` : '') +
        `</div>`;
      await App.doubleConfirmDelete({
        title: `批量删除 ${selected.length} 笔报销记录`,
        text: `确定删除所选的 <b>${selected.length}</b> 笔报销记录（合计 ¥${fmtNum(total)}）吗？<br>删除后汇总查询统计中对应费用小类与项目报销汇总会同步减少。`,
        secondText: `再次确认：将永久删除这 ${selected.length} 笔报销记录，删除后无法恢复。`,
        box,
        confirmLabel: `我已知晓，删除 ${selected.length} 笔`,
        onConfirm: async () => {
          const r = await api('/api/reimburse/batch-delete', {
            method: 'POST',
            body: { company_id: App.state.companyId, ids: selected.map((x) => x.id) },
          });
          toast(`已删除 ${r.deleted} 笔报销记录`, 'ok');
          await loadReimburse(container, false);
        },
      });
    });
  }

  function reimbModal(container, rec) {
    const isEdit = !!rec;
    const d = rec || { date: todayStr(), payee: '', amount: '', project_code: '', project_name: '', content: '', type: '', pay_method: '', pay_date: '', note: '' };
    let projOptions = `<option value="">不关联项目</option>` + rb.projects.map((p) => `<option value="${esc(p.code)}" ${p.code === d.project_code ? 'selected' : ''}>${esc(p.code)} · ${esc(p.name)}</option>`).join('');
    if (d.project_code && !rb.projects.some((p) => p.code === d.project_code)) projOptions += `<option value="${esc(d.project_code)}" selected>${esc(d.project_code)}（库外编码）</option>`;
    const html =
      `<div class="form-grid">` +
      `<div class="field"><label class="req">报销日期</label><input class="input" type="date" name="date" value="${esc(d.date || '')}"></div>` +
      `<div class="field"><label class="req">支付对象</label><input class="input" name="payee" value="${esc(d.payee || '')}" placeholder="收款人 / 垫付人 / 报销人" maxlength="100"></div>` +
      `<div class="field"><label class="req">支付金额（元）</label><input class="input" type="number" step="0.01" min="0" name="amount" value="${d.amount ? d.amount : ''}" placeholder="0.00"></div>` +
      `<div class="field"><label class="req">类型（决定汇总归入的费用小类）</label><select class="select" name="type">${typeOptions(d.type || '', { onlyExpense: true, emptyLabel: '请选择费用类型', activeOnly: false })}</select></div>` +
      `<div class="field"><label>项目编码</label><select class="select" name="project_code" data-combo>${projOptions}</select></div>` +
      `<div class="field"><label>项目名称</label><input class="input" name="project_name" value="${esc(d.project_name || '')}" placeholder="选择项目编码后自动带出"></div>` +
      `<div class="field span-2"><label>报销内容（详细）</label><textarea class="textarea" name="content" placeholder="写明报销的具体事项，例如：XX项目现场差旅住宿费">${esc(d.content || '')}</textarea></div>` +
      `<div class="field"><label>支付方式</label><input class="input" name="pay_method" list="dl-pay" value="${esc(d.pay_method || '')}" placeholder="银行转账 / 微信 / 现金"><datalist id="dl-pay"><option value="银行转账"><option value="微信"><option value="支付宝"><option value="现金"><option value="个人垫付"><option value="冲抵往来"></datalist></div>` +
      `<div class="field"><label>支付日期</label><input class="input" type="date" name="pay_date" value="${esc(d.pay_date || '')}"><div class="hint">选填。统计时按支付日期归属区间；不填则按报销日期统计。</div></div>` +
      `<div class="field span-2"><label>备注（实际发生）</label><input class="input" name="note" value="${esc(d.note || '')}" placeholder="选填，例如：实际发生时间 / 补充说明"></div>` +
      `</div>`;
    formModal({
      title: isEdit ? '编辑报销记录' : '新增报销登记',
      size: 'lg',
      html,
      submitText: isEdit ? '保存修改' : '保存报销',
      onMount: (el) => {
        const sel = el.querySelector('[name="project_code"]');
        const nm = el.querySelector('[name="project_name"]');
        sel.addEventListener('change', () => {
          const p = rb.projects.find((x) => x.code === sel.value);
          nm.value = p ? p.name : '';
        });
      },
      onSubmit: async (m) => {
        const payload = {
          company_id: App.state.companyId,
          date: fieldVal(m.el, 'date'),
          payee: fieldVal(m.el, 'payee'),
          amount: Number(fieldVal(m.el, 'amount') || 0),
          project_code: fieldVal(m.el, 'project_code'),
          project_name: fieldVal(m.el, 'project_name'),
          content: fieldVal(m.el, 'content'),
          type: fieldVal(m.el, 'type'),
          pay_method: fieldVal(m.el, 'pay_method'),
          pay_date: fieldVal(m.el, 'pay_date'),
          note: fieldVal(m.el, 'note'),
        };
        if (!payload.date) throw new Error('请选择报销日期');
        if (!payload.payee) throw new Error('请填写支付对象');
        if (payload.amount <= 0) throw new Error('支付金额必须大于 0');
        if (!payload.type) throw new Error('请选择费用类型');
        if (isEdit) await api('/api/reimburse/' + rec.id, { method: 'PUT', body: payload });
        else await api('/api/reimburse', { method: 'POST', body: payload });
        toast(isEdit ? '报销记录已更新' : '报销记录已保存', 'ok');
        await loadReimburse(container, false);
      },
    });
  }

  function openReimbImport(container) {
    let res = null;
    let filename = '';
    let curIdx = 0;
    const m = openModal({
      title: '导入报销数据',
      size: 'xl',
      html: App.dropZoneHtml('点击选择含“报销”工作表的日常流水表，或拖到此处', '支持 .xls / .xlsx 工作簿，需包含“支付对象 / 支付金额 / 报销内容 / 类型”等列；自动优先选择名称含“报销”的工作表', false, '.xls,.xlsx') + `<div data-step style="margin-top:14px"></div>`,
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
      try { res = await api('/api/reimburse/import/preview', { method: 'POST', form: fd }); }
      catch (e) { step.innerHTML = noticeHtml('danger', '解析失败：' + esc(e.message)); return; }
      zone.classList.add('hide');
      const sheets = res.sheets || [];
      curIdx = Math.max(0, sheets.findIndex((s) => s.suggested_sheet && s.count > 0));
      if (curIdx < 0) curIdx = Math.max(0, sheets.findIndex((s) => s.count > 0));
      renderSheet();
    });

    function resetPick() {
      res = null; step.innerHTML = ''; zone.classList.remove('hide');
      m.setFoot(`<button class="btn" type="button" data-close>取消</button>`);
    }

    function renderSheet() {
      const sheets = (res && res.sheets) || [];
      if (!sheets.length) {
        step.innerHTML = `<div class="row between mb-8"><div class="small muted">文件：<b>${esc(filename)}</b></div><button class="btn xs" type="button" data-repick>${ico('refresh')}重新选择</button></div>` + noticeHtml('warn', '该工作簿中没有识别到报销登记数据（需包含“支付对象 + 支付金额 + 报销内容 / 类型”等列）。');
        step.querySelector('[data-repick]').addEventListener('click', resetPick);
        m.setFoot(`<button class="btn" type="button" data-close>取消</button>`);
        return;
      }
      const sh = sheets[curIdx];
      const rows = sh.rows || [];
      let html = `<div class="row between mb-8"><div class="small muted">文件：<b>${esc(filename)}</b></div><button class="btn xs" type="button" data-repick>${ico('refresh')}重新选择文件</button></div>`;
      if (sheets.length > 1) {
        html += `<div class="tabs" style="margin-bottom:12px">` + sheets.map((s, i) =>
          `<button class="tab ${i === curIdx ? 'active' : ''}" type="button" data-sheet="${i}">${esc(s.name || ('工作表' + (i + 1)))}<span class="count">${s.count}</span>${s.suggested_sheet ? '<span class="badge green">推荐</span>' : ''}</button>`
        ).join('') + `</div>`;
      }
      html +=
        `<div class="import-meta">` +
        `<div><div class="k">工作表</div><div class="v">${esc(sh.name || '—')}</div></div>` +
        `<div><div class="k">标题</div><div class="v">${esc(sh.title || '—')}</div></div>` +
        `<div><div class="k">识别表头行</div><div class="v">第 ${sh.header_row || '—'} 行</div></div>` +
        `<div><div class="k">可导入条数</div><div class="v">${rows.length} 条</div></div>` +
        `</div>`;
      if (sh.invalid_types && sh.invalid_types.length) {
        html += noticeHtml('warn', `以下类型不是有效的费用类类型：<b>${esc(sh.invalid_types.join('、'))}</b>。这些记录仍会导入，但不会计入汇总统计的支出小计，导入后请到报销登记中修改类型。`);
      }
      if (!rows.length) {
        html += noticeHtml('warn', '该工作表没有可导入的报销记录。');
      } else {
        html += noticeHtml('info', '按“日期 + 支付对象 + 金额 + 报销内容 + 类型 + 支付日期”自动去重，已存在的记录会跳过。预览仅显示前 60 条。');
        html +=
          `<div class="preview-box"><table class="tbl"><thead><tr><th>日期</th><th>支付对象</th><th class="num">支付金额</th><th>项目编码</th><th>项目名称</th><th>报销内容</th><th>类型</th><th>支付方式</th><th>支付日期</th></tr></thead><tbody>` +
          rows.slice(0, 60).map((r) =>
            `<tr><td class="mono nowrap">${esc(r.date || '')}</td><td class="small">${esc(r.payee || '')}</td><td class="num">${r.amount ? fmtNum(r.amount) : '<span class="num-zero">—</span>'}</td>` +
            `<td class="mono small nowrap">${esc(r.project_code || '')}</td><td class="small wrap">${esc(r.project_name || '')}</td><td class="small wrap"><div class="cell-2line">${esc(r.content || '')}</div></td>` +
            `<td class="nowrap">${typeBadge(r.type)}</td><td class="small nowrap">${esc(r.pay_method || '')}</td><td class="mono nowrap">${esc(r.pay_date || '')}</td></tr>`
          ).join('') + `</tbody></table></div>`;
      }
      step.innerHTML = html;
      step.querySelector('[data-repick]').addEventListener('click', resetPick);
      step.querySelectorAll('[data-sheet]').forEach((b) => b.addEventListener('click', () => { curIdx = Number(b.dataset.sheet); renderSheet(); }));
      if (!rows.length) { m.setFoot(`<button class="btn" type="button" data-close>取消</button>`); return; }
      m.setFoot(`<button class="btn" type="button" data-close>取消</button><button class="btn primary" type="button" data-commit>${ico('check')}确认导入 ${rows.length} 条</button>`);
      const btn = m.foot.querySelector('[data-commit]');
      btn.addEventListener('click', async () => {
        if (btn.disabled) return;
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner sm"></span>正在导入…';
        try {
          const title = (filename + (sh && sh.name ? ' · ' + sh.name : '')).trim() || '导入报销数据';
          const r = await api('/api/reimburse/import/commit', { method: 'POST', body: { company_id: App.state.companyId, rows, filename: title } });
          toast(`导入完成：新增 ${r.inserted} 条${r.skipped ? `，跳过重复 ${r.skipped} 条` : ''}${r.invalid ? `，无效 ${r.invalid} 条` : ''}`, r.invalid ? 'warn' : 'ok');
          m.close();
          await loadReimburse(container, false);
        } catch (e) {
          btn.disabled = false;
          btn.innerHTML = ico('check') + '确认导入';
          toast(e.message || '导入失败', 'err');
        }
      });
    }
  }

  // ==========================================================================
  // 模块 08：汇总查询统计
  // ==========================================================================
  const sm = { filters: { date_from: '', date_to: '', company_ids: [] }, data: null };
  let smSeq = 0;

  function smDefaultCompanies() {
    const ids = (App.state.companies || []).map((c) => c.id);
    if (ids.includes(App.state.companyId)) return [App.state.companyId];
    return ids.length ? [ids[0]] : [App.state.companyId];
  }
  function smSelected() {
    // 保留仍然存在的已选公司；为空时默认当前公司
    const valid = (App.state.companies || []).map((c) => c.id);
    let ids = (sm.filters.company_ids || []).filter((id) => valid.includes(id));
    if (!ids.length) {
      ids = smDefaultCompanies();
      sm.filters.company_ids = ids;
    }
    return ids;
  }
  function smReset() { sm.filters = { date_from: '', date_to: '', company_ids: [] }; sm.data = null; }

  async function renderSummary(container) {
    container.innerHTML = loadingHtml('正在生成汇总统计…');
    await loadSummary(container, true);
  }

  async function loadSummary(container, full) {
    const seq = ++smSeq;
    const f = sm.filters;
    const cids = smSelected();
    let res;
    try { res = await api('/api/summary' + qs({ company_ids: cids.join(','), date_from: f.date_from, date_to: f.date_to })); }
    catch (e) { if (seq === smSeq) App.renderError(container, e); return; }
    if (seq !== smSeq) return;
    sm.data = res;
    if (full) paintSummary(container);
    else paintSummaryDyn(container);
  }

  function paintSummary(container) {
    const f = sm.filters;
    const sel = smSelected();
    container.innerHTML =
      `<div class="page-head">` +
      `<div><div class="page-title"><span class="num-tag">12</span>汇总查询统计</div>` +
      `<div class="page-desc">按时间区间将支出小类汇总为四大类：<b>公司管理费、项目费用、车辆费用、其它费用</b>（收入统计含利息、工程款、退税退款、标书费收入）；报销登记按费用类型并入对应小类，支持勾选多家公司合计汇总。</div></div>` +
      `<div class="page-actions"><button class="btn gold" type="button" data-act="export">${ico('download')}导出统计表</button></div>` +
      `</div>` +
      `<div class="toolbar" id="sm-filters">` +
      rangeFieldHtml(f, '统计区间（按流水日期 / 支付日期）') + quickRangeHtml(f) +
      `<div class="field"><label>统计公司（可勾选多家合计汇总）</label><div class="co-checks" id="sm-companies">` +
      (App.state.companies || []).map((c) => `<label class="co-check"><input type="checkbox" value="${c.id}" ${sel.includes(c.id) ? 'checked' : ''}><span>${esc(c.name)}</span></label>`).join('') +
      `</div></div>` +
      `<div class="spacer"></div>` +
      `<button class="btn soft" type="button" data-act="query">${ico('search')}查询</button>` +
      `<button class="btn ghost" type="button" data-act="reset">重置</button>` +
      `</div>` +
      `<div id="sm-dyn"></div>`;

    const coBox = container.querySelector('#sm-companies');
    if (coBox) {
      coBox.querySelectorAll('input[type="checkbox"]').forEach((cb) => {
        cb.addEventListener('change', () => {
          const ids = Array.from(coBox.querySelectorAll('input[type="checkbox"]:checked')).map((x) => Number(x.value));
          if (!ids.length) {
            cb.checked = true;
            toast('至少保留一家公司参与统计', 'warn');
            return;
          }
          sm.filters.company_ids = ids;
          App.pagerReset('summary-proj');
          loadSummary(container, false);
        });
      });
    }

    container.querySelector('[data-act="export"]').addEventListener('click', () => {
      const q = qs({ company_ids: smSelected().join(','), date_from: f.date_from, date_to: f.date_to });
      App.download('/api/export/summary' + q).catch((e) => toast(e.message, 'err'));
    });
    bindRange(container, sm.filters, () => { App.pagerReset('summary-proj'); loadSummary(container, false); });
    container.querySelector('[data-act="query"]').addEventListener('click', () => { App.pagerReset('summary-proj'); loadSummary(container, false); });
    container.querySelector('[data-act="reset"]').addEventListener('click', () => { sm.filters = { date_from: '', date_to: '', company_ids: smDefaultCompanies() }; App.pagerReset('summary-proj'); loadSummary(container, true); });
    paintSummaryDyn(container);
  }

  function paintSummaryDyn(container) {
    const host = container.querySelector('#sm-dyn');
    if (!host || !sm.data) return;
    const d = sm.data;
    const accs = d.accounts || [];
    const multi = d.mode === 'companies';
    const compNames = d.company_names || [];
    const z = '<span class="z">—</span>';
    const cell = (v) => { const n = Number(v || 0); return n ? fmtNum(n) : z; };

    // ---- 矩阵
    let rowsHtml = '';
    (d.expense_categories || []).forEach((cat) => {
      const rows = cat.rows || [];
      rows.forEach((r, idx) => {
        rowsHtml +=
          `<tr>` +
          (idx === 0 ? `<td class="cat" rowspan="${rows.length + 1}">${esc(cat.name)}</td>` : '') +
          `<td class="type">${esc(r.name)}</td>` +
          accs.map((a) => `<td>${cell(r.accounts[a.id])}</td>`).join('') +
          `<td class="sep">${cell(r.reimburse)}</td>` +
          `<td><b>${cell(r.total)}</b></td>` +
          `<td>${pctCell(r.pct)}</td>` +
          `</tr>`;
      });
      if (!rows.length) {
        rowsHtml += `<tr class="subtotal"><td class="cat" rowspan="1">${esc(cat.name)}</td><td class="type">（该大类暂无小类）</td>` + accs.map(() => `<td>${z}</td>`).join('') + `<td class="sep">${z}</td><td>${z}</td><td>${z}</td></tr>`;
      } else {
        rowsHtml +=
          `<tr class="subtotal"><td>小计</td>` +
          accs.map((a) => `<td>${cell(cat.subtotal_accounts[a.id])}</td>`).join('') +
          `<td class="sep">${cell(cat.subtotal_reimburse)}</td><td>${cell(cat.subtotal_total)}</td><td>${pctCell(cat.pct)}</td></tr>`;
      }
    });
    const et = d.expense_total || { accounts: {}, reimburse: 0, total: 0, pct: 0 };
    rowsHtml +=
      `<tr class="grand"><td>支出合计</td><td class="type">全部支出小类</td>` +
      accs.map((a) => `<td>${fmtNum(et.accounts[a.id])}</td>`).join('') +
      `<td class="sep">${fmtNum(et.reimburse)}</td><td>${fmtNum(et.total)}</td><td>${et.total ? '100.0%' : z}</td></tr>`;

    const incRows = d.income_rows || [];
    (incRows.length ? incRows : [{ name: '（暂无收入类型）', accounts: {}, total: 0, pct: 0 }]).forEach((r, idx) => {
      rowsHtml +=
        `<tr>` +
        (idx === 0 ? `<td class="cat income" rowspan="${incRows.length || 1}">收入</td>` : '') +
        `<td class="type">${esc(r.name)}</td>` +
        accs.map((a) => `<td>${cell(r.accounts[a.id])}</td>`).join('') +
        `<td class="sep">${z}</td>` +
        `<td><b>${cell(r.total)}</b></td>` +
        `<td>${pctCell(r.pct)}</td>` +
        `</tr>`;
    });
    const it = d.income_total || { accounts: {}, total: 0 };
    rowsHtml +=
      `<tr class="grand"><td>收入合计</td><td class="type">全部收入小类</td>` +
      accs.map((a) => `<td>${fmtNum(it.accounts[a.id])}</td>`).join('') +
      `<td class="sep">${z}</td><td>${fmtNum(it.total)}</td><td>${it.total ? '100.0%' : z}</td></tr>`;
    const net = d.net || { accounts: {}, total: 0 };
    rowsHtml +=
      `<tr class="net"><td>净额</td><td class="type">收入 − 支出</td>` +
      accs.map((a) => `<td>${fmtNum(net.accounts[a.id])}</td>`).join('') +
      `<td class="sep">${fmtNum(-Number(et.reimburse || 0))}</td><td>${fmtNum(net.total)}</td><td>${z}</td></tr>`;

    const groups = (d.column_groups || []).filter((g) => (g.account_ids || []).length);
    const grouped = multi && groups.length > 0;
    const thead = grouped
      ? `<thead><tr>` +
        `<th rowspan="2">类别</th><th rowspan="2">类型</th>` +
        groups.map((g, gi) => `<th colspan="${g.account_ids.length}" class="${gi ? 'sep ' : ''}co-group">${esc(g.company_name)}</th>`).join('') +
        `<th rowspan="2" class="sep">报销登记（合计）</th><th rowspan="2">合计</th><th rowspan="2">占比</th>` +
        `</tr><tr class="acct-row">` +
        groups.map((g, gi) => (g.accounts || []).map((a, ai) => `<th class="${gi && ai === 0 ? 'sep' : ''}">${esc(a.label)}</th>`).join('')).join('') +
        `</tr></thead>`
      : `<thead><tr><th>类别</th><th>类型</th>` +
        accs.map((a) => `<th>${esc(a.label)}</th>`).join('') +
        `<th class="sep">${multi ? '报销登记（合计）' : '报销登记'}</th><th>合计</th><th>占比</th>` +
        `</tr></thead>`;

    const matrix =
      `<div class="card matrix-card">` +
      `<div class="matrix-head"><div><div class="matrix-title">${esc(d.title)}</div>` +
      `<div class="matrix-sub">${multi ? `统计公司（合计）：${esc(compNames.join('、'))}（各公司每个银行账户单独成列）` : esc(d.company_name)} · 统计区间：${esc(d.period_label || '全部期间')}</div></div>` +
      `<div class="matrix-meta"><span>流水笔数<b>${d.flow_count}</b></span><span>报销笔数<b>${d.reimburse_count}</b></span>` +
      (multi ? `<span>公司数<b>${d.company_count || compNames.length}</b></span><span>银行账户<b>${accs.length}</b></span>` : `<span>银行账户<b>${accs.length}</b></span>`) +
      `</div></div>` +
      `<div class="table-wrap"><table class="matrix">${thead}<tbody>${rowsHtml}</tbody></table></div>` +
      `<div class="card-body" style="padding:12px 22px 16px;border-top:1px solid var(--line-2)">` +
      `<div class="small muted">` +
      (multi
        ? `多公司合计口径：表头第一行为公司，第二行为该公司各银行账户，各账户列取自流水表支出（按流水日期）；“报销登记（合计）”列为所选公司报销登记合计（按支付日期，未填按报销日期），按“类型”并入对应费用小类；合计 = 各公司各账户流水支出 + 报销登记合计；占比 = 该小类合计 ÷ 支出合计（收入行 = 收入小类 ÷ 收入合计）；收入行不参与报销。资金往来、贷款、还贷款、报销类型的流水不计入支出 / 收入合计，单独列示在下方“资金往来”。`
        : `口径说明：银行账户列取自流水表（按流水日期）；“报销登记”列取自报销登记（按支付日期，未填按报销日期），按“类型”并入对应费用小类；占比 = 该小类合计 ÷ 支出合计（收入行 = 收入小类 ÷ 收入合计）；收入行不参与报销。资金往来、贷款、还贷款、报销类型的流水不计入支出 / 收入合计，单独列示在下方“资金往来”。`) +
      `</div>` +
      `</div></div>`;

    let unclsNotice = '';
    if (d.unclassified && d.unclassified.count > 0) {
      unclsNotice = noticeHtml('warn', `有 <b>${d.unclassified.count}</b> 笔报销（合计 ¥${fmtNum(d.unclassified.amount)}）的类型不是费用类（${esc((d.unclassified.types || []).join('、'))}），未计入支出小计。请到“报销登记”中把类型改为具体费用类型。`);
    }
    if (multi && d.empty_companies && d.empty_companies.length) {
      unclsNotice += noticeHtml('warn', `所选公司 <b>${esc(d.empty_companies.join('、'))}</b> 暂无银行账户，仅统计其报销登记。`);
    }

    // ---- 资金往来
    const neutralRows = d.neutral_rows || [];
    const nt = d.neutral_total || { income: 0, expense: 0 };
    const neutralCard =
      `<div class="card"><div class="card-head"><div class="card-title"><span class="dot" style="background:#8a9a94"></span>资金往来（不计入收支合计）</div></div>` +
      `<div class="card-body flush"><div class="table-wrap"><table class="tbl"><thead><tr><th>类型</th><th class="num">笔数</th><th class="num">收入</th><th class="num">支出</th></tr></thead><tbody>` +
      neutralRows.map((r) =>
        `<tr><td>${esc(r.name)}</td><td class="num">${r.count || '<span class="num-zero">0</span>'}</td>` +
        amtCell(r.income, 'income') + amtCell(r.expense, 'expense') + `</tr>`
      ).join('') +
      `<tr class="total"><td>合计</td><td class="num">—</td><td class="num">${fmtNum(nt.income)}</td><td class="num">${fmtNum(nt.expense)}</td></tr>` +
      `</tbody></table></div></div>` +
      `<div class="card-body" style="padding:10px 18px 14px;border-top:1px solid var(--line-2)"><div class="small muted">往来、贷款、还贷款、报销属于资金往来或已在报销登记中单独归集，因此不重复计入上方支出 / 收入合计。</div></div></div>`;

    // ---- 报销按项目
    const ps = d.project_stats || [];
    const pgPj = App.paginate('summary-proj', ps);
    const projCard =
      `<div class="card"><div class="card-head"><div><div class="card-title"><span class="dot" style="background:var(--gold)"></span>报销按项目分布</div><div class="card-sub">统计区间内报销登记按项目编码汇总，列出金额最高的报销类型</div></div></div>` +
      `<div class="card-body">` +
      (ps.length
        ? `<div class="pj-list">` + pgPj.rows.map((p) =>
            `<div class="pj-item">` +
            `<div class="pj-main"><div class="pj-name">${p.project_code ? `<span class="badge blue mono">${esc(p.project_code)}</span>` : '<span class="badge outline">未归属</span>'} ${esc(p.project_name)}</div>` +
            `<div class="pj-types">${(p.top_types || []).map((t) => `<span class="chip">${esc(t.name)} ¥${fmtNum(t.amount)}</span>`).join('')}</div></div>` +
            `<div class="pj-amt"><div class="v">¥${fmtNum(p.amount)}</div><div class="c">${p.count} 笔</div></div>` +
            `</div>`
          ).join('') + `</div>` + App.pagerHtml(pgPj, 'standalone')
        : `<div class="small muted" style="padding:8px 0">统计区间内没有报销登记记录。</div>`) +
      `</div></div>`;

    host.innerHTML = unclsNotice + matrix + `<div class="summary-side">${projCard}${neutralCard}</div>`;
    App.bindPager(host, 'summary-proj', () => paintSummaryDyn(container));
  }

  App.Pages.parties = { render: renderParties, reset: ptReset };
  App.Pages.collections = { render: renderCollections, reset: clReset };
  App.Pages.guarantee = { render: renderDeposits, reset: dpReset };
  App.Pages.reimburse = { render: renderReimburse, reset: rbReset };
  App.Pages.summary = { render: renderSummary, reset: smReset };
})();
