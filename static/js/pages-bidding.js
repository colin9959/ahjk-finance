/* 业务部：招投标一览表（版式对应《招投标一览表.xlsx》投标信息汇总表） */
(function () {
  'use strict';
  const { api, esc, fmtNum, toast, ico, qs, loadingHtml, emptyHtml, noticeHtml, openModal, formModal,
    doubleConfirmDelete, dropZoneHtml, bindDropZone, fieldVal, paginate, pagerHtml, bindPager, pagerReset } = App;

  const FILTER_KEYS = ['region', 'owner_unit', 'bidder_unit', 'winner_unit'];
  const state = {
    rows: [],
    options: { regions: [], owner_units: [], bidder_units: [], winner_units: [] },
    filters: { region: '', owner_unit: '', bidder_unit: '', winner_unit: '', q: '' },
  };
  let seq = 0;

  function reset() {
    seq++;
    state.rows = [];
    state.options = { regions: [], owner_units: [], bidder_units: [], winner_units: [] };
    FILTER_KEYS.forEach((k) => { state.filters[k] = ''; });
    state.filters.q = '';
  }

  function moneyCell(v, cls) {
    if (v === null || v === undefined || v === '') return `<td class="num ${cls || ''}"><span class="num-zero">—</span></td>`;
    return `<td class="num ${cls || ''}">${fmtNum(v)}</td>`;
  }

  function apiParams() {
    const p = { company_id: App.state.companyId };
    FILTER_KEYS.forEach((k) => { if (state.filters[k]) p[k] = state.filters[k]; });
    if (state.filters.q) p.q = state.filters.q;
    return p;
  }

  async function render(container) {
    await load(container, false);
  }

  async function load(container, keepPage) {
    const my = ++seq;
    if (!keepPage) container.innerHTML = loadingHtml('正在加载招投标一览表…');
    let d;
    try {
      d = await api('/api/bids' + qs(apiParams()));
    } catch (e) {
      if (my === seq) App.renderError(container, e);
      return;
    }
    if (my !== seq) return;
    state.rows = d.bids || [];
    state.options = d.options || state.options;
    paint(container);
  }

  function paint(container) {
    const rows = state.rows || [];
    const canAdd = App.canAdd('bidding');
    const canEdit = App.canEdit('bidding');
    const canDelete = App.canDelete('bidding');
    const o = state.options;
    const f = state.filters;
    const pg = paginate('bids-list', rows);

    const head =
      `<div class="page-head">` +
      `<div><div class="page-title"><span class="num-tag">业务部</span>招投标一览表</div>` +
      `<div class="page-desc">按《招投标一览表》原版格式登记投标项目：日期、时间、项目名称、区域、业主单位、控制价、中标价、是否参与、投标单位、中标单位及拟投标费用（报名费 / 保函费 / 标书费 / 资质费）。支持按区域、业主单位、投标单位、中标单位筛选，支持导入原格式表格与按原表版式导出 Excel。</div></div>` +
      `<div class="page-actions">` +
      `<button class="btn soft" type="button" data-act="refresh">${ico('refresh')}刷新</button>` +
      `<button class="btn gold" type="button" data-act="export">${ico('download')}导出 Excel</button>` +
      (canAdd ? `<button class="btn" type="button" data-act="import">${ico('upload')}导入表格</button>` : '') +
      (canAdd ? `<button class="btn primary" type="button" data-act="new">${ico('plus')}新增投标记录</button>` : '') +
      `</div></div>`;

    const sel = (key, label, list) =>
      `<div class="field"><label>${label}</label><select class="select" data-filter="${key}" style="min-width:132px;max-width:220px">` +
      `<option value="">全部</option>` +
      list.map((v) => `<option value="${esc(v)}" ${v === f[key] ? 'selected' : ''}>${esc(v)}</option>`).join('') +
      `</select></div>`;

    const toolbar =
      `<div class="toolbar">` +
      sel('region', '区域', o.regions || []) +
      sel('owner_unit', '业主单位', o.owner_units || []) +
      sel('bidder_unit', '投标单位', o.bidder_units || []) +
      sel('winner_unit', '中标单位', o.winner_units || []) +
      `<div class="field"><label>关键字</label><input class="input" id="bid-q" value="${esc(f.q)}" placeholder="项目名称 / 单位 / 备注" maxlength="60" autocomplete="off" style="width:190px"></div>` +
      `<button class="btn soft" type="button" data-act="query">${ico('search')}查询</button>` +
      `<button class="btn ghost" type="button" data-act="reset-filters">重置</button>` +
      `<span class="spacer"></span><span class="small muted">共 ${rows.length} 条投标记录</span>` +
      `</div>`;

    let tableHtml;
    if (!rows.length) {
      const hasFilter = FILTER_KEYS.some((k) => f[k]) || !!f.q;
      tableHtml = emptyHtml(
        hasFilter ? '没有符合条件的招投标记录' : '还没有招投标记录',
        hasFilter ? '可以更换筛选条件或重置后再试。' : '点击右上角“导入表格”导入《招投标一览表》工作簿中的「投标信息汇总表」，或手动新增投标记录。',
        hasFilter ? '' : (canAdd ? `<button class="btn primary" type="button" data-act="import">${ico('upload')}导入表格</button>` : ''), 'file'
      );
    } else {
      tableHtml =
        `<div class="table-wrap"><table class="tbl tbl-bids">` +
        `<colgroup>` +
        `<col style="width:28px"><col style="width:74px"><col style="width:46px"><col>` +
        `<col style="width:44px"><col style="width:74px"><col style="width:80px"><col style="width:80px"><col style="width:52px"><col style="width:74px"><col style="width:66px">` +
        `<col style="width:44px"><col style="width:44px"><col style="width:44px"><col style="width:44px"><col style="width:56px"><col style="width:58px">` +
        `</colgroup>` +
        `<thead><tr>` +
        `<th class="w-idx">序号</th><th>日期</th><th>时间</th><th>项目名称</th><th>区域</th><th>业主单位</th>` +
        `<th class="num">控制价</th><th class="num">中标价</th><th class="center">是否参与</th><th>投标单位</th><th>中标单位</th>` +
        `<th class="num">报名费</th><th class="num">保函费</th><th class="num">标书费</th><th class="num">资质费</th><th>备注</th><th class="right">操作</th>` +
        `</tr></thead><tbody>` +
        pg.rows.map((r, i) =>
          `<tr data-id="${r.id}">` +
          `<td class="num dim">${pg.start + i + 1}</td>` +
          `<td class="mono nowrap">${esc(r.date || '—')}</td>` +
          `<td class="mono nowrap">${esc(r.time || '—')}</td>` +
          `<td class="wrap"><div class="cell-2line" title="${esc(r.project_name || '')}">${esc(r.project_name || '—')}</div></td>` +
          `<td class="nowrap"><div class="ellipsis" title="${esc(r.region || '')}">${esc(r.region || '—')}</div></td>` +
          `<td class="wrap small"><div class="cell-2line" title="${esc(r.owner_unit || '')}">${esc(r.owner_unit || '—')}</div></td>` +
          moneyCell(r.control_price) +
          moneyCell(r.bid_price) +
          `<td class="nowrap center">${r.participated ? `<span class="badge ${r.participated === '是' ? 'green' : (r.participated === '否' ? 'neutral' : 'gold')}">${esc(r.participated)}</span>` : '<span class="num-zero">—</span>'}</td>` +
          `<td class="wrap small"><div class="cell-2line" title="${esc(r.bidder_unit || '')}">${esc(r.bidder_unit || '—')}</div></td>` +
          `<td class="wrap small"><div class="cell-2line" title="${esc(r.winner_unit || '')}">${esc(r.winner_unit || '—')}</div></td>` +
          moneyCell(r.signup_fee) + moneyCell(r.guarantee_fee) + moneyCell(r.bid_doc_fee) + moneyCell(r.qualification_fee) +
          `<td class="wrap small muted"><div class="cell-2line" title="${esc(r.remark || '')}">${esc(r.remark || '—')}</div></td>` +
          `<td class="ops">${canEdit ? `<button class="btn link" type="button" data-edit="${r.id}">编辑</button>` : ''}` +
          `${canDelete ? `<button class="btn link danger" type="button" data-del="${r.id}">删除</button>` : ''}` +
          `${!canEdit && !canDelete ? '<span class="muted small">—</span>' : ''}</td>` +
          `</tr>`
        ).join('') +
        `</tbody></table></div>` + pagerHtml(pg);
    }

    container.innerHTML = head + toolbar + `<div class="card">${tableHtml}</div>`;

    App.bindPager(container, 'bids-list', () => paint(container));
    container.querySelectorAll('[data-filter]').forEach((el) => el.addEventListener('change', () => {
      state.filters[el.dataset.filter] = el.value;
      pagerReset('bids-list');
      load(container, false);
    }));
    const qInput = container.querySelector('#bid-q');
    const doQuery = () => {
      state.filters.q = (qInput.value || '').trim();
      pagerReset('bids-list');
      load(container, false);
    };
    container.querySelector('[data-act="query"]').addEventListener('click', doQuery);
    qInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') doQuery(); });
    container.querySelector('[data-act="reset-filters"]').addEventListener('click', () => {
      FILTER_KEYS.forEach((k) => { state.filters[k] = ''; });
      state.filters.q = '';
      pagerReset('bids-list');
      load(container, false);
    });
    container.querySelector('[data-act="refresh"]').addEventListener('click', () => load(container, true));
    container.querySelector('[data-act="export"]').addEventListener('click', () => {
      App.download('/api/export/bids' + qs(apiParams())).catch((e) => toast(e.message || '导出失败', 'err'));
    });
    container.querySelectorAll('[data-act="import"]').forEach((b) => b.addEventListener('click', () => openImport(container)));
    container.querySelectorAll('[data-act="new"]').forEach((b) => b.addEventListener('click', () => openBidForm(container, null)));
    container.querySelectorAll('[data-edit]').forEach((b) => b.addEventListener('click', () => {
      const rec = rows.find((x) => x.id === Number(b.dataset.edit));
      if (rec) openBidForm(container, rec);
    }));
    container.querySelectorAll('[data-del]').forEach((b) => b.addEventListener('click', () => {
      const rec = rows.find((x) => x.id === Number(b.dataset.del));
      if (rec) deleteBid(container, rec);
    }));
  }

  // ============================================================ 新增 / 编辑
  function bidFormHtml(d) {
    d = d || {};
    const v = (x) => (x === null || x === undefined ? '' : esc(x));
    const parts = (d.participated === '否') ? '否' : (d.participated === '弃' ? '弃' : (d.participated === '是' ? '是' : ''));
    return (
      `<div class="form-grid cols-3">` +
      `<div class="field span-2"><label class="req">项目名称</label><input class="input" name="project_name" maxlength="300" value="${v(d.project_name)}" placeholder="请输入项目名称"></div>` +
      `<div class="field"><label>日期</label><input class="input" type="date" name="date" value="${v(d.date)}"></div>` +
      `<div class="field"><label>时间</label><input class="input" type="time" name="time" value="${v(d.time)}"></div>` +
      `<div class="field"><label>区域</label><input class="input" name="region" maxlength="60" value="${v(d.region)}" placeholder="如：霍邱"></div>` +
      `<div class="field"><label>是否参与</label><select class="select" name="participated">` +
      `<option value="">未填写</option>` +
      ['是', '否', '弃'].map((x) => `<option value="${x}" ${parts === x ? 'selected' : ''}>${x}</option>`).join('') +
      `</select></div>` +
      `<div class="field span-2"><label>业主单位</label><input class="input" name="owner_unit" maxlength="200" value="${v(d.owner_unit)}" placeholder="业主 / 招标单位名称"></div>` +
      `<div class="field"><label>控制价（元）</label><input class="input" type="number" step="0.01" min="0" name="control_price" value="${v(d.control_price)}"></div>` +
      `<div class="field"><label>中标价（元）</label><input class="input" type="number" step="0.01" min="0" name="bid_price" value="${v(d.bid_price)}"></div>` +
      `<div class="field"><label>投标单位</label><input class="input" name="bidder_unit" maxlength="200" value="${v(d.bidder_unit)}" placeholder="多个单位可用顿号分隔"></div>` +
      `<div class="field"><label>中标单位</label><input class="input" name="winner_unit" maxlength="200" value="${v(d.winner_unit)}" placeholder="未中标可填“流标”等"></div>` +
      `<div class="field"><label>报名费（元）</label><input class="input" type="number" step="0.01" min="0" name="signup_fee" value="${v(d.signup_fee)}"></div>` +
      `<div class="field"><label>保函费（元）</label><input class="input" type="number" step="0.01" min="0" name="guarantee_fee" value="${v(d.guarantee_fee)}"></div>` +
      `<div class="field"><label>标书费（元）</label><input class="input" type="number" step="0.01" min="0" name="bid_doc_fee" value="${v(d.bid_doc_fee)}"></div>` +
      `<div class="field"><label>资质费（元）</label><input class="input" type="number" step="0.01" min="0" name="qualification_fee" value="${v(d.qualification_fee)}"></div>` +
      `<div class="field span-2"><label>备注</label><input class="input" name="remark" maxlength="500" value="${v(d.remark)}" placeholder="可留空"></div>` +
      `</div>`
    );
  }

  function collectBidForm(el) {
    const payload = {
      company_id: App.state.companyId,
      project_name: fieldVal(el, 'project_name'),
      date: fieldVal(el, 'date'),
      time: fieldVal(el, 'time'),
      region: fieldVal(el, 'region'),
      owner_unit: fieldVal(el, 'owner_unit'),
      control_price: fieldVal(el, 'control_price'),
      bid_price: fieldVal(el, 'bid_price'),
      participated: fieldVal(el, 'participated'),
      bidder_unit: fieldVal(el, 'bidder_unit'),
      winner_unit: fieldVal(el, 'winner_unit'),
      signup_fee: fieldVal(el, 'signup_fee'),
      guarantee_fee: fieldVal(el, 'guarantee_fee'),
      bid_doc_fee: fieldVal(el, 'bid_doc_fee'),
      qualification_fee: fieldVal(el, 'qualification_fee'),
      remark: fieldVal(el, 'remark'),
    };
    if (!payload.project_name) throw new Error('请填写项目名称');
    return payload;
  }

  function openBidForm(container, rec) {
    formModal({
      title: rec ? '编辑投标记录' : '新增投标记录',
      size: 'lg',
      html: bidFormHtml(rec),
      submitText: rec ? '保存修改' : '保存',
      onSubmit: async (m) => {
        const payload = collectBidForm(m.el);
        if (rec) await api('/api/bids/' + rec.id, { method: 'PUT', body: payload });
        else await api('/api/bids', { method: 'POST', body: payload });
        toast(rec ? '投标记录已更新' : '投标记录已新增', 'ok');
        await load(container, true);
      },
    });
  }

  function deleteBid(container, rec) {
    doubleConfirmDelete({
      title: '删除投标记录',
      text: '请核对以下投标记录，确认无误后进入第二步。',
      box: `<div><b>${esc(rec.project_name || '')}</b></div><div class="muted">${esc(rec.date || '')} ${esc(rec.time || '')} · 区域：${esc(rec.region || '—')} · 投标单位：${esc(rec.bidder_unit || '—')}</div>`,
      secondText: '再次确认：将永久删除这条招投标记录，删除后无法恢复。',
      confirmLabel: '我已知晓，确认删除',
      onConfirm: async () => {
        await api('/api/bids/' + rec.id, { method: 'DELETE' });
        toast('投标记录已删除', 'ok');
        await load(container, true);
      },
    });
  }

  // ============================================================ 导入（原表格式）
  function importPreviewHtml(p) {
    const list = (p.rows || []).slice(0, 80);
    return (
      `<div class="preview-box"><table class="tbl"><thead><tr>` +
      `<th>日期</th><th>时间</th><th>项目名称</th><th>区域</th><th>业主单位</th>` +
      `<th class="num">控制价</th><th class="num">中标价</th><th>是否参与</th><th>投标单位</th><th>中标单位</th>` +
      `<th class="num">报名费</th><th class="num">保函费</th><th class="num">标书费</th><th class="num">资质费</th><th>备注</th>` +
      `</tr></thead><tbody>` +
      list.map((r) =>
        `<tr>` +
        `<td class="mono nowrap">${esc(r.date || '—')}</td>` +
        `<td class="mono nowrap">${esc(r.time || '—')}</td>` +
        `<td class="wrap small">${esc(r.project_name || '—')}</td>` +
        `<td class="nowrap">${esc(r.region || '—')}</td>` +
        `<td class="wrap small">${esc(r.owner_unit || '—')}</td>` +
        `<td class="num">${r.control_price == null ? '<span class="num-zero">—</span>' : fmtNum(r.control_price)}</td>` +
        `<td class="num">${r.bid_price == null ? '<span class="num-zero">—</span>' : fmtNum(r.bid_price)}</td>` +
        `<td class="nowrap">${esc(r.participated || '—')}</td>` +
        `<td class="wrap small">${esc(r.bidder_unit || '—')}</td>` +
        `<td class="wrap small">${esc(r.winner_unit || '—')}</td>` +
        `<td class="num">${r.signup_fee == null ? '<span class="num-zero">—</span>' : fmtNum(r.signup_fee)}</td>` +
        `<td class="num">${r.guarantee_fee == null ? '<span class="num-zero">—</span>' : fmtNum(r.guarantee_fee)}</td>` +
        `<td class="num">${r.bid_doc_fee == null ? '<span class="num-zero">—</span>' : fmtNum(r.bid_doc_fee)}</td>` +
        `<td class="num">${r.qualification_fee == null ? '<span class="num-zero">—</span>' : fmtNum(r.qualification_fee)}</td>` +
        `<td class="wrap small muted">${esc(r.remark || '—')}</td>` +
        `</tr>`
      ).join('') +
      `</tbody></table></div>`
    );
  }

  function openImport(container) {
    let parsed = null;
    let filename = '';
    const m = openModal({
      title: '导入招投标一览表',
      size: 'xl',
      html: dropZoneHtml('点击选择《招投标一览表》工作簿，或拖到此处', '支持 .xlsx / .xls，按原表格式读取「投标信息汇总表」；其他投标单位费用明细子表不导入', false, '.xls,.xlsx') +
        `<div data-step style="margin-top:14px"></div>`,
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
      let res;
      try { res = await api('/api/bids/import/preview', { method: 'POST', form: fd }); }
      catch (e) { step.innerHTML = noticeHtml('danger', '解析失败：' + esc(e.message)); return; }
      parsed = res;
      renderPreview(container, step, m, zone);
    });

    function renderPreview(container, host, modal, zoneEl) {
      const p = parsed;
      zoneEl.classList.add('hide');
      let html =
        `<div class="row between mb-8"><div class="small muted">文件：<b>${esc(filename)}</b></div>` +
        `<button class="btn xs" type="button" data-repick>${ico('refresh')}重新选择文件</button></div>` +
        `<div class="import-meta">` +
        `<div><div class="k">工作表</div><div class="v">${esc(p.sheet || '—')}</div></div>` +
        `<div><div class="k">识别表头行</div><div class="v">第 ${p.header_row || '—'} 行</div></div>` +
        `<div><div class="k">识别条数</div><div class="v">${p.total} 条</div></div>` +
        `<div><div class="k">忽略的子表</div><div class="v">${(p.other_sheets && p.other_sheets.length) ? esc(p.other_sheets.join('、')) : '无'}</div></div>` +
        `</div>`;
      if (!p.total) {
        html += noticeHtml('warn', '没有从该工作簿中识别到有效的投标记录，请确认是《招投标一览表》格式（投标信息汇总表包含项目名称、区域、业主单位、控制价等表头）。');
      } else {
        html += noticeHtml('info', `已识别「${esc(p.sheet || '')}」工作表共 ${p.total} 条记录，导入时会按“日期 + 时间 + 项目名称 + 业主/投标/中标单位 + 控制价/中标价”自动跳过已存在的重复记录。预览仅显示前 80 条。`);
        html += importPreviewHtml(p);
      }
      host.innerHTML = html;
      host.querySelector('[data-repick]').addEventListener('click', () => {
        parsed = null;
        host.innerHTML = '';
        zoneEl.classList.remove('hide');
        modal.setFoot(`<button class="btn" type="button" data-close>取消</button>`);
      });
      if (!p.total) {
        modal.setFoot(`<button class="btn" type="button" data-close>取消</button>`);
        return;
      }
      modal.setFoot(
        `<button class="btn" type="button" data-close>取消</button>` +
        `<button class="btn primary" type="button" data-commit>${ico('check')}确认导入 ${p.total} 条</button>`
      );
      const commitBtn = modal.foot.querySelector('[data-commit]');
      commitBtn.addEventListener('click', async () => {
        if (commitBtn.disabled) return;
        commitBtn.disabled = true;
        const prev = commitBtn.innerHTML;
        commitBtn.innerHTML = '<span class="spinner sm"></span>正在导入…';
        try {
          const r = await api('/api/bids/import/commit', {
            method: 'POST',
            body: { company_id: App.state.companyId, rows: p.rows, filename },
          });
          toast(`导入完成：新增 ${r.inserted} 条${r.skipped ? `，跳过重复 ${r.skipped} 条` : ''}${r.invalid ? `，无效 ${r.invalid} 条` : ''}`, 'ok');
          modal.close();
          await load(container, false);
        } catch (e) {
          commitBtn.disabled = false;
          commitBtn.innerHTML = prev;
          toast(e.message || '导入失败', 'err');
        }
      });
    }
  }

  App.Pages.bidding = { render, reset };
})();
