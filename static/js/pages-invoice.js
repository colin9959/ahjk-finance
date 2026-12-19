/* 模块二 / 三：项目编码库、发票查询统计（PDF 识别入库、手工登记、项目归属、候选收款流水勾选、手动录入收款） */
(function () {
  'use strict';
  const { api, esc, fmtNum, toast, ico, qs, loadingHtml, emptyHtml, noticeHtml, rangeFieldHtml, quickRangeHtml, bindRange,
    debounce, openModal, openDrawer, confirm, formModal, todayStr, fieldVal, statusPill } = App;

  function rateText(v) {
    if (v === null || v === undefined || v === '') return '—';
    const n = Number(v);
    if (isNaN(n)) return '—';
    return (Math.round(n * 10000) / 100) + '%';
  }
  function rateInput(v) {
    if (v === null || v === undefined || v === '') return '';
    const n = Number(v);
    if (isNaN(n)) return '';
    return (Math.round(n * 10000) / 100) + '%';
  }
  function parseRate(v) {
    const s = String(v == null ? '' : v).trim().replace('%', '');
    if (!s) return null;
    const n = Number(s);
    if (isNaN(n)) return null;
    return n / 100;
  }

  // ==========================================================================
  // 模块二：项目编码库
  // ==========================================================================
  const pj = { filters: { date_from: '', date_to: '', q: '' }, list: [] };
  let pjSeq = 0;

  function pjReset() { pj.filters = { date_from: '', date_to: '', q: '' }; pj.list = []; }

  async function renderProjects(container) {
    container.innerHTML = loadingHtml('正在加载项目编码库…');
    await loadProjects(container, true);
  }

  async function loadProjects(container, full) {
    const seq = ++pjSeq;
    const f = pj.filters;
    let res;
    try {
      res = await api('/api/projects' + qs({ company_id: App.state.companyId, date_from: f.date_from, date_to: f.date_to, q: f.q }));
    } catch (e) {
      if (seq === pjSeq) App.renderError(container, e);
      return;
    }
    if (seq !== pjSeq) return;
    pj.list = res.projects || [];
    if (full) paintProjects(container);
    else paintProjectsDyn(container);
  }

  function paintProjects(container) {
    const f = pj.filters;
    container.innerHTML =
      `<div class="page-head">` +
      `<div><div class="page-title"><span class="num-tag">03</span>项目编码库</div>` +
      `<div class="page-desc">按项目编码表直接导入。项目编码用于销售发票的工程编号、报销登记以及回款统计；<b>同一账户下的所有公司共用同一份项目编码库</b>，任一公司新增、导入或修改后，其他公司立即可见可用；在销售发票中勾选项目编码后会自动带出工程名称。项目编码表按 <b>AHJK 开头优先，其后按字母前缀（A→B→C）、年份、尾数</b>顺序排列；各模块选择项目编码的下拉框均可输入编码或名称模糊搜索。每个项目可在操作列「合同」中上传<b>合同扫描件</b>（存放于 data/附件/合同，Docker / NAS 为 /data/附件/合同），支持预览、下载。</div></div>` +
      `<div class="page-actions">` +
      `<button class="btn" type="button" data-act="import">${ico('upload')}导入项目编码表</button>` +
      `<button class="btn primary" type="button" data-act="new">${ico('plus')}新增项目</button>` +
      `<button class="btn gold" type="button" data-act="export">${ico('download')}导出 Excel</button>` +
      `</div></div>` +
      `<div class="toolbar" id="pj-filters">` +
      rangeFieldHtml(f, '签订日期') + quickRangeHtml(f) +
      `<div class="field grow"><label>关键字</label><input class="input" data-f="q" value="${esc(f.q)}" placeholder="搜索项目编码 / 项目名称 / 甲方 / 乙方 / 负责人 / 档案编号，回车查询"></div>` +
      `<button class="btn soft" type="button" data-act="query">${ico('search')}查询</button>` +
      `<button class="btn ghost" type="button" data-act="reset">重置</button>` +
      `</div>` +
      `<div id="pj-dyn"></div>`;

    container.querySelector('[data-act="new"]').addEventListener('click', () => projectModal(container, null));
    container.querySelector('[data-act="import"]').addEventListener('click', () => openProjectImport(container));
    container.querySelector('[data-act="export"]').addEventListener('click', () => {
      const q = qs({ company_id: App.state.companyId, date_from: f.date_from, date_to: f.date_to, q: f.q });
      App.download('/api/export/projects' + q).catch((e) => toast(e.message, 'err'));
    });
    bindRange(container, pj.filters, () => { App.pagerReset('projects'); loadProjects(container, false); });
    const qInput = container.querySelector('[data-f="q"]');
    qInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); pj.filters.q = qInput.value.trim(); App.pagerReset('projects'); loadProjects(container, false); } });
    qInput.addEventListener('input', debounce(() => { pj.filters.q = qInput.value.trim(); App.pagerReset('projects'); loadProjects(container, false); }, 400));
    container.querySelector('[data-act="query"]').addEventListener('click', () => { pj.filters.q = qInput.value.trim(); App.pagerReset('projects'); loadProjects(container, false); });
    container.querySelector('[data-act="reset"]').addEventListener('click', () => { pj.filters = { date_from: '', date_to: '', q: '' }; App.pagerReset('projects'); loadProjects(container, true); });
    paintProjectsDyn(container);
  }

  function paintProjectsDyn(container) {
    const host = container.querySelector('#pj-dyn');
    if (!host) return;
    const list = pj.list;
    const totalAmount = list.reduce((s, p) => s + Number(p.contract_amount || 0), 0);
    const pg = App.paginate('projects', list);
    const pageRows = pg.rows;
    let table;
    if (!list.length) {
      table = emptyHtml('暂无项目编码', '可以导入项目编码表（.xls / .xlsx），或手动新增单个项目。',
        `<button class="btn primary" type="button" data-act="empty-import">${ico('upload')}导入项目编码表</button>`, 'folder');
    } else {
      table =
        `<div class="table-wrap"><table class="tbl">` +
        `<thead><tr><th class="w-idx">序号</th><th>项目编码</th><th>项目名称</th><th class="num">合同金额</th><th>签订日期</th><th>项目来源</th><th>甲方</th><th>乙方</th><th class="center">开票税率</th><th>项目负责人</th><th>档案编号</th><th class="right">操作</th></tr></thead><tbody>` +
        pageRows.map((p, i) =>
          `<tr>` +
          `<td class="num dim">${p.seq != null ? esc(p.seq) : pg.start + i + 1}</td>` +
          `<td class="nowrap"><span class="badge blue mono">${esc(p.code)}</span></td>` +
          `<td class="wrap"><span class="strong" style="font-weight:600">${esc(p.name)}</span></td>` +
          `<td class="num">${p.contract_amount != null ? fmtNum(p.contract_amount) : '<span class="num-zero">—</span>'}</td>` +
          `<td class="mono nowrap">${esc(p.sign_date) || '<span class="num-zero">—</span>'}</td>` +
          `<td class="nowrap small">${esc(p.source) || '<span class="num-zero">—</span>'}</td>` +
          `<td class="wrap small">${esc(p.party_a) || '<span class="num-zero">—</span>'}</td>` +
          `<td class="wrap small">${esc(p.party_b) || '<span class="num-zero">—</span>'}</td>` +
          `<td class="center nowrap">${esc(p.invoice_tax_rate) || '<span class="num-zero">—</span>'}</td>` +
          `<td class="nowrap small">${esc(p.manager) || '<span class="num-zero">—</span>'}</td>` +
          `<td class="nowrap small mono">${esc(p.archive_no) || '<span class="num-zero">—</span>'}</td>` +
          `<td class="ops"><button class="btn link" type="button" data-contract="${p.id}">合同${p.attachment_count ? `(${p.attachment_count})` : ''}</button><button class="btn link" type="button" data-edit="${p.id}">编辑</button><button class="btn link danger" type="button" data-del="${p.id}">删除</button></td>` +
          `</tr>`
        ).join('') +
        `</tbody></table></div>` + App.pagerHtml(pg);
    }
    host.innerHTML =
      `<div class="stat-row" style="grid-template-columns:repeat(auto-fit,minmax(180px,240px))">` +
      `<div class="stat-card"><div class="label">项目数量</div><div class="value">${list.length}<small> 个</small></div><div class="sub">当前筛选范围</div></div>` +
      `<div class="stat-card balance"><div class="label">合同金额合计</div><div class="value"><small>¥</small>${fmtNum(totalAmount)}</div><div class="sub">已填写合同金额的项目</div></div>` +
      `</div>` +
      `<div class="card">${table}</div>`;
    App.bindPager(host, 'projects', () => paintProjectsDyn(container));
    const ei = host.querySelector('[data-act="empty-import"]');
    if (ei) ei.addEventListener('click', () => openProjectImport(container));
    host.querySelectorAll('[data-edit]').forEach((b) => b.addEventListener('click', () => {
      const p = list.find((x) => x.id === Number(b.dataset.edit));
      if (p) projectModal(container, p);
    }));
    host.querySelectorAll('[data-contract]').forEach((b) => b.addEventListener('click', () => {
      const p = list.find((x) => x.id === Number(b.dataset.contract));
      if (!p) return;
      App.openAttachmentsModal({
        ownerType: 'project',
        ownerId: p.id,
        title: '合同扫描件 · 项目编码库',
        subtitle: `${p.code || ''}${p.name ? ' · ' + p.name : ''}`,
        onChange: () => { if (container.isConnected) loadProjects(container, false); },
      });
    }));
    host.querySelectorAll('[data-del]').forEach((b) => b.addEventListener('click', () => {
      const p = list.find((x) => x.id === Number(b.dataset.del));
      if (!p) return;
      confirm({
        title: '删除项目编码',
        danger: true,
        okText: '确认删除',
        text: `确定删除项目「${esc(p.code)} ${esc(p.name)}」吗？<br>若该项目已被销售发票引用，将无法删除；已有报销记录引用的编码不会被自动清除。` +
          (p.attachment_count ? `<br><b>该项目已上传 ${p.attachment_count} 个合同扫描件，将一并删除。</b>` : ''),
        onOk: async () => {
          await api('/api/projects/' + p.id, { method: 'DELETE' });
          toast('项目已删除', 'ok');
          await loadProjects(container, false);
        },
      });
    }));
  }

  function projectModal(container, rec) {
    const isEdit = !!rec;
    const d = rec || { seq: '', code: '', name: '', contract_amount: '', sign_date: '', source: '', party_a: '', party_b: '', invoice_tax_rate: '', manager: '', archive_no: '', archive_content: '' };
    const html =
      `<div class="form-grid">` +
      `<div class="field"><label>序号</label><input class="input" name="seq" type="number" value="${d.seq == null ? '' : esc(d.seq)}" placeholder="留空自动排序"></div>` +
      `<div class="field"><label class="req">项目编码</label><input class="input" name="code" value="${esc(d.code)}" placeholder="例如：AHJK001 / B2023001" maxlength="60"></div>` +
      `<div class="field span-2"><label class="req">项目名称</label><input class="input" name="name" value="${esc(d.name)}" placeholder="填写完整项目名称" maxlength="200"></div>` +
      `<div class="field"><label>合同金额（元）</label><input class="input" name="contract_amount" type="number" step="0.01" value="${d.contract_amount == null ? '' : d.contract_amount}" placeholder="0.00"></div>` +
      `<div class="field"><label>签订日期</label><input class="input" name="sign_date" type="date" value="${esc(d.sign_date || '')}"></div>` +
      `<div class="field"><label>项目来源</label><input class="input" name="source" list="dl-pj-src" value="${esc(d.source || '')}" placeholder="中标 / 比选 / 委托"><datalist id="dl-pj-src"><option value="中标"><option value="比选"><option value="委托"><option value="续签"></datalist></div>` +
      `<div class="field"><label>开票税率</label><input class="input" name="invoice_tax_rate" list="dl-pj-rate" value="${esc(d.invoice_tax_rate || '')}" placeholder="例如 9% / 6% / 3%"><datalist id="dl-pj-rate"><option value="13%"><option value="9%"><option value="6%"><option value="3%"><option value="1%"></datalist></div>` +
      `<div class="field"><label>甲方</label><input class="input" name="party_a" value="${esc(d.party_a || '')}" placeholder="建设单位 / 发包方"></div>` +
      `<div class="field"><label>乙方</label><input class="input" name="party_b" value="${esc(d.party_b || '')}" placeholder="承接方"></div>` +
      `<div class="field"><label>项目负责人</label><input class="input" name="manager" value="${esc(d.manager || '')}"></div>` +
      `<div class="field"><label>档案编号</label><input class="input" name="archive_no" value="${esc(d.archive_no || '')}"></div>` +
      `<div class="field span-2"><label>档案内容</label><textarea class="textarea" name="archive_content" placeholder="档案存放位置 / 归档说明">${esc(d.archive_content || '')}</textarea></div>` +
      `</div>`;
    formModal({
      title: isEdit ? '编辑项目编码' : '新增项目',
      size: 'lg',
      html,
      submitText: isEdit ? '保存修改' : '保存项目',
      onSubmit: async (m) => {
        const payload = {
          company_id: App.state.companyId,
          seq: fieldVal(m.el, 'seq'),
          code: fieldVal(m.el, 'code'),
          name: fieldVal(m.el, 'name'),
          contract_amount: fieldVal(m.el, 'contract_amount'),
          sign_date: fieldVal(m.el, 'sign_date'),
          source: fieldVal(m.el, 'source'),
          party_a: fieldVal(m.el, 'party_a'),
          party_b: fieldVal(m.el, 'party_b'),
          invoice_tax_rate: fieldVal(m.el, 'invoice_tax_rate'),
          manager: fieldVal(m.el, 'manager'),
          archive_no: fieldVal(m.el, 'archive_no'),
          archive_content: fieldVal(m.el, 'archive_content'),
        };
        if (!payload.code) throw new Error('请填写项目编码');
        if (!payload.name) throw new Error('请填写项目名称');
        if (isEdit) {
          await api('/api/projects/' + rec.id, { method: 'PUT', body: payload });
          toast('项目已更新', 'ok');
        } else {
          await api('/api/projects', { method: 'POST', body: payload });
          toast('项目已新增', 'ok');
        }
        await loadProjects(container, false);
      },
    });
  }

  function openProjectImport(container) {
    let parsed = null;
    const m = openModal({
      title: '导入项目编码表',
      size: 'xl',
      html: App.dropZoneHtml('点击选择项目编码表，或拖到此处', '支持 .xls / .xlsx 工作簿，自动识别包含“项目编码 / 项目名称”的工作表', false, '.xls,.xlsx') + noticeHtml('info', '项目编码库由同一账户下的所有公司共用，导入后对所有公司即时生效。') + `<div data-step style="margin-top:14px"></div>`,
      foot: `<button class="btn" type="button" data-close>取消</button>`,
    });
    const step = m.el.querySelector('[data-step]');
    const zone = m.el.querySelector('[data-dropzone]');
    const input = zone.querySelector('input[type=file]');
    let filename = '';
    App.bindDropZone(zone, input, async (files) => {
      const file = files[0];
      filename = file.name;
      step.innerHTML = loadingHtml('正在解析 ' + file.name + ' …');
      const fd = new FormData();
      fd.append('file', file);
      let res;
      try { res = await api('/api/projects/import/preview', { method: 'POST', form: fd }); }
      catch (e) { step.innerHTML = noticeHtml('danger', '解析失败：' + esc(e.message)); return; }
      parsed = res;
      zone.classList.add('hide');
      renderPreview();
    });

    function renderPreview() {
      const p = parsed;
      const rows = p.rows || [];
      let html =
        `<div class="row between mb-8"><div class="small muted">文件：<b>${esc(filename)}</b></div><button class="btn xs" type="button" data-repick>${ico('refresh')}重新选择</button></div>` +
        `<div class="import-meta">` +
        `<div><div class="k">工作表</div><div class="v">${esc(p.sheet || '—')}</div></div>` +
        `<div><div class="k">识别表头行</div><div class="v">第 ${p.header_row || '—'} 行</div></div>` +
        `<div><div class="k">可导入项目</div><div class="v">${rows.length} 个</div></div>` +
        `</div>`;
      if (!rows.length) {
        html += noticeHtml('warn', '未在文件中识别到项目编码数据，请确认表头包含“项目编码 / 项目名称”等列。');
        step.innerHTML = html;
        step.querySelector('[data-repick]').addEventListener('click', () => { parsed = null; step.innerHTML = ''; zone.classList.remove('hide'); m.setFoot(`<button class="btn" type="button" data-close>取消</button>`); });
        m.setFoot(`<button class="btn" type="button" data-close>取消</button>`);
        return;
      }
      html +=
        `<div class="row mb-12" style="align-items:center;gap:18px">` +
        `<div class="field" style="flex:0 0 auto"><label>遇到相同项目编码时</label><div class="row" style="height:34px">` +
        `<label class="check-line"><input type="radio" name="pj-mode" value="upsert" checked> 覆盖更新已有项目</label>` +
        `<label class="check-line" style="margin-left:14px"><input type="radio" name="pj-mode" value="skip"> 跳过，保留已有项目</label>` +
        `</div></div></div>`;
      html += `<div class="preview-cap"><span>预览（最多显示 40 个，共 ${rows.length} 个）</span></div>`;
      html +=
        `<div class="preview-box"><table class="tbl"><thead><tr><th>序号</th><th>项目编码</th><th>项目名称</th><th class="num">合同金额</th><th>签订日期</th><th>项目来源</th><th>甲方</th><th>乙方</th><th>开票税率</th><th>负责人</th></tr></thead><tbody>` +
        rows.slice(0, 40).map((r) =>
          `<tr><td class="num dim">${esc(r.seq == null ? '' : r.seq)}</td><td class="mono nowrap">${esc(r.code || '')}</td><td class="wrap small">${esc(r.name || '')}</td>` +
          `<td class="num">${r.contract_amount != null && r.contract_amount !== '' ? fmtNum(r.contract_amount) : '<span class="num-zero">—</span>'}</td>` +
          `<td class="mono nowrap">${esc(r.sign_date || '') || '<span class="num-zero">—</span>'}</td><td class="small">${esc(r.source || '')}</td>` +
          `<td class="small wrap">${esc(r.party_a || '')}</td><td class="small wrap">${esc(r.party_b || '')}</td>` +
          `<td class="small nowrap">${esc(r.invoice_tax_rate || '')}</td><td class="small nowrap">${esc(r.manager || '')}</td></tr>`
        ).join('') + `</tbody></table></div>`;
      step.innerHTML = html;
      step.querySelector('[data-repick]').addEventListener('click', () => { parsed = null; step.innerHTML = ''; zone.classList.remove('hide'); m.setFoot(`<button class="btn" type="button" data-close>取消</button>`); });
      m.setFoot(`<button class="btn" type="button" data-close>取消</button><button class="btn primary" type="button" data-commit>${ico('check')}确认导入 ${rows.length} 个项目</button>`);
      const btn = m.foot.querySelector('[data-commit]');
      btn.addEventListener('click', async () => {
        if (btn.disabled) return;
        const mode = (step.querySelector('input[name="pj-mode"]:checked') || {}).value || 'upsert';
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner sm"></span>正在导入…';
        try {
          const r = await api('/api/projects/import/commit', { method: 'POST', body: { company_id: App.state.companyId, rows, mode } });
          toast(`导入完成：新增 ${r.inserted} 个，更新 ${r.updated} 个${r.skipped ? `，跳过 ${r.skipped} 个` : ''}`, 'ok');
          m.close();
          await loadProjects(container, false);
        } catch (e) {
          btn.disabled = false;
          btn.innerHTML = ico('check') + '确认导入';
          toast(e.message || '导入失败', 'err');
        }
      });
    }
  }

  // ==========================================================================
  // 模块三：发票查询统计
  // ==========================================================================
  const inv = {
    kind: 'out',
    filters: { date_from: '', date_to: '', q: '', project: '' },
    projects: [],
    data: null,
    sel: new Set(),
  };
  let invSeq = 0;

  function invReset() {
    inv.kind = 'out';
    inv.filters = { date_from: '', date_to: '', q: '', project: '' };
    inv.data = null;
    inv.projects = [];
    inv.sel = new Set();
  }

  async function renderInvoices(container) {
    container.innerHTML = loadingHtml('正在加载发票数据…');
    await loadInvoices(container, true);
  }

  async function loadInvoices(container, full) {
    const seq = ++invSeq;
    inv.sel = new Set();
    const f = inv.filters;
    const params = { company_id: App.state.companyId, kind: inv.kind, date_from: f.date_from, date_to: f.date_to, q: f.q };
    if (inv.kind === 'out') { params.project = f.project; }
    let res, pres;
    try {
      const arr = await Promise.all([api('/api/invoices' + qs(params)), api('/api/projects' + qs({ company_id: App.state.companyId }))]);
      res = arr[0]; pres = arr[1];
    } catch (e) {
      if (seq === invSeq) App.renderError(container, e);
      return;
    }
    if (seq !== invSeq) return;
    inv.data = res;
    inv.projects = pres.projects || [];
    if (full) paintInvoices(container);
    else paintInvoicesDyn(container);
  }

  function paintInvoices(container) {
    const f = inv.filters;
    const isOut = inv.kind === 'out';
    let extra = '';
    if (isOut) {
      extra +=
        `<div class="field"><label>项目编码</label><select class="select" data-f="project" data-combo data-combo-tip="输入项目编码或名称模糊搜索" style="width:210px">` +
        `<option value="">全部项目</option><option value="__unassigned__" ${f.project === '__unassigned__' ? 'selected' : ''}>未分配项目</option>` +
        inv.projects.map((p) => `<option value="${esc(p.code)}" ${f.project === p.code ? 'selected' : ''}>${esc(p.code)} · ${esc(p.name)}</option>`).join('') +
        `</select></div>`;
    }
    container.innerHTML =
      `<div class="page-head">` +
      `<div><div class="page-title"><span class="num-tag">04</span>发票查询统计</div>` +
      `<div class="page-desc">导入进项成本发票与销售发票，支持 PDF 电子发票自动识别、税务局导出 Excel（全量发票查询导出结果）与原有发票台账 Excel 导入。销售发票可勾选项目编码自动带出工程名称、勾选有无合同；销售发票列表不再显示已收金额与收款状态，项目回款情况请到“项目回款统计”查看（已收金额按购买方单位名称与流水交易方自动匹配统计）。</div></div>` +
      `<div class="page-actions">` +
      `<button class="btn" type="button" data-act="pdf">${ico('receipt')}识别发票 PDF</button>` +
      `<button class="btn" type="button" data-act="excel">${ico('upload')}导入发票 Excel</button>` +
      `<button class="btn primary" type="button" data-act="new">${ico('plus')}手工新增</button>` +
      `<button class="btn gold" type="button" data-act="export">${ico('download')}导出 Excel</button>` +
      `</div></div>` +
      `<div class="tabs" id="inv-tabs">` +
      `<button class="tab ${isOut ? 'active' : ''}" type="button" data-kind="out">销售发票</button>` +
      `<button class="tab ${!isOut ? 'active' : ''}" type="button" data-kind="in">进项成本发票</button>` +
      `</div>` +
      `<div class="toolbar" id="inv-filters">` +
      rangeFieldHtml(f, '开票日期') + quickRangeHtml(f) +
      `<div class="field grow"><label>关键字</label><input class="input" data-f="q" value="${esc(f.q)}" placeholder="${isOut ? '发票号码 / 购买方 / 开票内容 / 工程编号' : '发票号码 / 销售方 / 购买方 / 开票内容'}" style="min-width:170px"></div>` +
      extra +
      `<button class="btn soft" type="button" data-act="query">${ico('search')}查询</button>` +
      `<button class="btn ghost" type="button" data-act="reset">重置</button>` +
      `</div>` +
      `<div id="inv-dyn"></div>`;

    App.enhanceCombos(container);
    container.querySelectorAll('#inv-tabs .tab').forEach((t) => t.addEventListener('click', () => {
      if (inv.kind === t.dataset.kind) return;
      inv.kind = t.dataset.kind;
      inv.filters = { date_from: '', date_to: '', q: '', project: '' };
      App.pagerReset('inv-out'); App.pagerReset('inv-in');
      loadInvoices(container, true);
    }));
    container.querySelector('[data-act="pdf"]').addEventListener('click', () => openPdfModal(container, inv.kind));
    container.querySelector('[data-act="excel"]').addEventListener('click', () => openExcelModal(container, inv.kind));
    container.querySelector('[data-act="new"]').addEventListener('click', () => {
      if (inv.kind === 'out') invoiceOutModal(container, null);
      else invoiceInModal(container, null);
    });
    container.querySelector('[data-act="export"]').addEventListener('click', () => {
      const q = qs({ company_id: App.state.companyId, kind: inv.kind, date_from: f.date_from, date_to: f.date_to, q: f.q });
      App.download('/api/export/invoices' + q).catch((e) => toast(e.message, 'err'));
    });
    bindRange(container, inv.filters, () => { App.pagerReset('inv-out'); App.pagerReset('inv-in'); loadInvoices(container, false); });
    const qInput = container.querySelector('[data-f="q"]');
    qInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); applyInvFilters(container); } });
    qInput.addEventListener('input', debounce(() => applyInvFilters(container), 420));
    container.querySelectorAll('#inv-filters select[data-f]').forEach((s) => s.addEventListener('change', () => applyInvFilters(container)));
    container.querySelector('[data-act="query"]').addEventListener('click', () => applyInvFilters(container));
    container.querySelector('[data-act="reset"]').addEventListener('click', () => {
      inv.filters = { date_from: '', date_to: '', q: '', project: '' };
      App.pagerReset('inv-out'); App.pagerReset('inv-in');
      loadInvoices(container, true);
    });
    paintInvoicesDyn(container);
  }

  function applyInvFilters(container) {
    const f = inv.filters;
    f.q = (container.querySelector('[data-f="q"]').value || '').trim();
    const pjSel = container.querySelector('[data-f="project"]');
    f.project = pjSel ? pjSel.value : '';
    App.pagerReset('inv-out'); App.pagerReset('inv-in');
    loadInvoices(container, false);
  }

  function paintInvoicesDyn(container) {
    const host = container.querySelector('#inv-dyn');
    if (!host || !inv.data) return;
    const res = inv.data;
    const rows = res.invoices || [];
    const s = res.summary || {};
    const isOut = res.kind === 'out';
    const pgKey = isOut ? 'inv-out' : 'inv-in';
    const pg = App.paginate(pgKey, rows);
    const pageRows = pg.rows;
    let stats, table;
    if (isOut) {
      stats =
        `<div class="stat-row">` +
        `<div class="stat-card"><div class="label">销售发票张数</div><div class="value">${s.count}<small> 张</small></div><div class="sub">当前筛选范围</div></div>` +
        `<div class="stat-card net"><div class="label">开票金额</div><div class="value"><small>¥</small>${fmtNum(s.amount)}</div><div class="sub">税额合计 ¥${fmtNum(s.tax_amount)}</div></div>` +
        `<div class="stat-card expense"><div class="label">未分配项目</div><div class="value">${s.unassigned_count || 0}<small> 张</small></div><div class="sub">开票金额 ¥${fmtNum(s.unassigned_amount)}</div></div>` +
        `</div>`;
    } else {
      stats =
        `<div class="stat-row">` +
        `<div class="stat-card"><div class="label">进项发票张数</div><div class="value">${s.count}<small> 张</small></div><div class="sub">当前筛选范围</div></div>` +
        `<div class="stat-card expense"><div class="label">价税合计金额</div><div class="value"><small>¥</small>${fmtNum(s.amount_total)}</div><div class="sub">含税成本合计</div></div>` +
        `<div class="stat-card"><div class="label">不含税金额</div><div class="value"><small>¥</small>${fmtNum(s.amount_excl)}</div><div class="sub">可抵扣进项成本</div></div>` +
        `<div class="stat-card net"><div class="label">税额合计</div><div class="value"><small>¥</small>${fmtNum(s.tax_amount)}</div><div class="sub">进项税额</div></div>` +
        `</div>`;
    }
    const unassignedNotice = (isOut && s.unassigned_count > 0)
      ? noticeHtml('warn', `有 <b>${s.unassigned_count}</b> 张销售发票（合计 ¥${fmtNum(s.unassigned_amount)}）尚未关联项目编码。点击发票号码打开详情，在“项目归属”中勾选项目编码即可归入对应项目回款。`)
      : '';

    if (!rows.length) {
      table = emptyHtml('暂无发票记录', isOut ? '可以点击“识别发票 PDF”批量识别电子发票入库，也可以导入税务局导出的 Excel 或原有发票台账 Excel，或手工新增一张销售发票。' : '可以点击“识别发票 PDF”批量识别进项电子发票入库，也可以导入税务局导出的 Excel 或原有发票台账 Excel，或手工新增一张进项成本发票。',
        `<button class="btn primary" type="button" data-act="empty-pdf">${ico('receipt')}识别发票 PDF</button><button class="btn" type="button" data-act="empty-excel" style="margin-left:8px">${ico('upload')}导入发票 Excel</button>`, 'receipt');
    } else if (isOut) {
      table =
        `<div class="table-wrap"><table class="tbl">` +
        `<thead><tr><th class="center" style="width:34px"><input type="checkbox" data-check-all title="全选本页"></th><th>开票日期</th><th>种类</th><th>发票号码</th><th>购买方单位名称</th><th>开票内容</th><th class="num">开票金额</th><th class="num">税率</th><th class="num">税额</th><th>工程编号</th><th>工程名称</th><th class="center">合同</th><th class="right">操作</th></tr></thead><tbody>` +
        pageRows.map((r) =>
          `<tr data-iid="${r.id}">` +
          `<td class="center"><input type="checkbox" data-sel="${r.id}" ${inv.sel.has(r.id) ? 'checked' : ''} title="勾选后可批量删除"></td>` +
          `<td class="mono nowrap">${esc(r.date)}</td>` +
          `<td class="nowrap"><span class="badge ${String(r.invoice_kind || '').indexOf('专') >= 0 ? 'gold' : 'outline'}">${esc(r.invoice_kind || '—')}</span></td>` +
          `<td class="mono nowrap"><button class="btn link mono" type="button" data-open="${r.id}" title="点击查看详情与收款">${esc(r.invoice_no)}</button></td>` +
          `<td class="wrap"><span class="strong" style="font-weight:600">${esc(r.buyer)}</span></td>` +
          `<td class="wrap small muted"><div class="cell-2line" title="${esc(r.content)}">${esc(r.content) || '—'}</div></td>` +
          `<td class="num">${fmtNum(r.amount)}</td>` +
          `<td class="num">${rateText(r.tax_rate)}</td>` +
          `<td class="num">${fmtNum(r.tax_amount)}</td>` +
          `<td class="nowrap">${r.project_code ? `<span class="badge blue mono">${esc(r.project_code)}</span>` : '<span class="num-zero">未分配</span>'}</td>` +
          `<td class="wrap small">${esc(r.project_name) || '<span class="num-zero">—</span>'}</td>` +
          `<td class="center">${r.has_contract ? '<span class="badge green">有</span>' : '<span class="badge outline">无</span>'}</td>` +
          `<td class="ops"><button class="btn link" type="button" data-open="${r.id}">详情</button><button class="btn link" type="button" data-edit="${r.id}">编辑</button><button class="btn link danger" type="button" data-del="${r.id}">删除</button></td>` +
          `</tr>`
        ).join('') +
        `</tbody></table></div>` + App.pagerHtml(pg);
    } else {
      table =
        `<div class="table-wrap"><table class="tbl">` +
        `<thead><tr><th class="center" style="width:34px"><input type="checkbox" data-check-all title="全选本页"></th><th>开票日期</th><th>销售方单位名称</th><th>发票类型</th><th>发票号码</th><th class="num">价税合计金额</th><th class="num">不含税金额</th><th class="num">税率</th><th class="num">税额</th><th>开票内容</th><th class="right">操作</th></tr></thead><tbody>` +
        pageRows.map((r) =>
          `<tr data-iid="${r.id}">` +
          `<td class="center"><input type="checkbox" data-sel="${r.id}" ${inv.sel.has(r.id) ? 'checked' : ''} title="勾选后可批量删除"></td>` +
          `<td class="mono nowrap">${esc(r.date)}</td>` +
          `<td class="wrap"><span class="strong" style="font-weight:600">${esc(r.seller)}</span></td>` +
          `<td class="nowrap"><span class="badge ${String(r.invoice_type || '').indexOf('专用') >= 0 ? 'gold' : 'outline'}">${esc(r.invoice_type || '—')}</span></td>` +
          `<td class="mono nowrap">${esc(r.invoice_no)}</td>` +
          `<td class="num expense">${fmtNum(r.amount_total)}</td>` +
          `<td class="num">${fmtNum(r.amount_excl)}</td>` +
          `<td class="num">${rateText(r.tax_rate)}</td>` +
          `<td class="num">${fmtNum(r.tax_amount)}</td>` +
          `<td class="wrap small muted"><div class="cell-2line" title="${esc(r.content)}">${esc(r.content) || '—'}</div></td>` +
          `<td class="ops"><button class="btn link" type="button" data-edit="${r.id}">编辑</button><button class="btn link danger" type="button" data-del="${r.id}">删除</button></td>` +
          `</tr>`
        ).join('') +
        `</tbody></table></div>` + App.pagerHtml(pg);
    }

    const bulkBar = rows.length
      ? `<div class="row between mb-8" data-bulk-bar style="gap:12px;flex-wrap:wrap">` +
        `<div class="small muted">已选 <b data-sel-count style="color:var(--brand)">0</b> 张${isOut ? '销售发票' : '进项发票'}，勾选多张后可在右侧批量删除</div>` +
        `<button class="btn sm danger" type="button" data-bulk-del disabled>${ico('trash')}批量删除所选<span data-bulk-n></span></button>` +
        `</div>`
      : '';
    host.innerHTML = stats + unassignedNotice + bulkBar + `<div class="card">${table}</div>`;
    App.bindPager(host, pgKey, () => paintInvoicesDyn(container));
    const ep = host.querySelector('[data-act="empty-pdf"]');
    if (ep) ep.addEventListener('click', () => openPdfModal(container, inv.kind));
    const ee = host.querySelector('[data-act="empty-excel"]');
    if (ee) ee.addEventListener('click', () => openExcelModal(container, inv.kind));
    if (isOut) {
      host.querySelectorAll('[data-open]').forEach((b) => b.addEventListener('click', () => openInvoiceDrawer(container, Number(b.dataset.open))));
    }
    host.querySelectorAll('[data-edit]').forEach((b) => b.addEventListener('click', () => {
      const rec = rows.find((r) => r.id === Number(b.dataset.edit));
      if (!rec) return;
      if (isOut) invoiceOutModal(container, rec);
      else invoiceInModal(container, rec);
    }));
    host.querySelectorAll('[data-del]').forEach((b) => b.addEventListener('click', () => {
      const rec = rows.find((r) => r.id === Number(b.dataset.del));
      if (!rec) return;
      const label = isOut ? `销售发票 ${rec.invoice_no}` : `进项发票 ${rec.invoice_no}`;
      confirm({
        title: '删除发票',
        danger: true,
        okText: '确认删除',
        text: `确定删除${label}（${esc(rec.buyer || rec.seller)}，¥${fmtNum(isOut ? rec.amount : rec.amount_total)}）吗？<br>${isOut ? '该发票下已确认的收款记录也会一并删除，对应流水会重新变为可关联状态。' : '删除后供应商库中该单位的发票统计会相应减少。'}`,
        onOk: async () => {
          await api(`/api/invoices/${isOut ? 'out' : 'in'}/${rec.id}`, { method: 'DELETE' });
          toast('发票已删除', 'ok');
          await loadInvoices(container, false);
        },
      });
    }));

    // 批量选择与批量删除
    const bulkBtn = host.querySelector('[data-bulk-del]');
    const selCount = host.querySelector('[data-sel-count]');
    const checkAll = host.querySelector('[data-check-all]');
    function updateBulk() {
      const n = inv.sel.size;
      if (selCount) selCount.textContent = String(n);
      if (bulkBtn) {
        bulkBtn.disabled = n === 0;
        const sp = bulkBtn.querySelector('[data-bulk-n]');
        if (sp) sp.textContent = n ? `（${n}）` : '';
      }
      if (checkAll) {
        const pc = pageRows.reduce((c, r) => c + (inv.sel.has(r.id) ? 1 : 0), 0);
        checkAll.checked = pageRows.length > 0 && pc === pageRows.length;
        checkAll.indeterminate = pc > 0 && pc < pageRows.length;
      }
    }
    host.querySelectorAll('[data-sel]').forEach((cb) => cb.addEventListener('change', () => {
      const id = Number(cb.dataset.sel);
      if (cb.checked) inv.sel.add(id);
      else inv.sel.delete(id);
      updateBulk();
    }));
    if (checkAll) checkAll.addEventListener('change', () => {
      pageRows.forEach((r) => { if (checkAll.checked) inv.sel.add(r.id); else inv.sel.delete(r.id); });
      host.querySelectorAll('[data-sel]').forEach((cb) => { cb.checked = checkAll.checked; });
      updateBulk();
    });
    updateBulk();
    if (bulkBtn) bulkBtn.addEventListener('click', async () => {
      const selected = rows.filter((r) => inv.sel.has(r.id));
      if (!selected.length) { toast('请先勾选要删除的发票', 'warn'); return; }
      const label = isOut ? '销售发票' : '进项发票';
      const total = selected.reduce((a, r) => a + Number((isOut ? r.amount : r.amount_total) || 0), 0);
      const box = `<div class="small">` +
        selected.slice(0, 8).map((r) =>
          `<div class="row between" style="gap:10px"><span class="mono">${esc(r.invoice_no)}</span><span class="ellipsis" style="flex:1">${esc((isOut ? r.buyer : r.seller) || '')}</span><span class="mono">¥${fmtNum(isOut ? r.amount : r.amount_total)}</span></div>`
        ).join('') +
        (selected.length > 8 ? `<div class="muted" style="margin-top:4px">…等共 ${selected.length} 张</div>` : '') +
        `</div>`;
      await App.doubleConfirmDelete({
        title: `批量删除 ${selected.length} 张${label}`,
        text: `确定删除所选的 <b>${selected.length}</b> 张${label}（合计 ¥${fmtNum(total)}）吗？` +
          (isOut ? '<br>这些发票下已确认的收款记录也会一并删除，对应流水会重新变为可关联状态。' : '<br>删除后供应商库中相关单位的发票统计会相应减少。'),
        secondText: `再次确认：将永久删除这 ${selected.length} 张${label}及其关联收款记录，删除后无法恢复。`,
        box,
        confirmLabel: `我已知晓，删除 ${selected.length} 张`,
        onConfirm: async () => {
          const r = await api('/api/invoices/batch-delete', {
            method: 'POST',
            body: { company_id: App.state.companyId, kind: inv.kind, ids: selected.map((x) => x.id) },
          });
          toast(`已删除 ${r.deleted} 张${label}`, 'ok');
          await loadInvoices(container, false);
        },
      });
    });
  }

  // ---------------------------------------------------------------- PDF 识别
  function openPdfModal(container, kind) {
    let stepHtml = loadingHtml('正在读取文件…');
    let lastRes = null;
    const m = openModal({
      title: (kind === 'out' ? '识别销售发票 PDF' : '识别进项成本发票 PDF'),
      size: 'xl',
      html:
        App.dropZoneHtml('点击选择一个或多个电子发票 PDF，或拖到此处', '支持税务局下载的电子发票（PDF）批量识别：发票号码、开票日期、购买方、销售方、开票金额、税率、税额、开票内容', true, '.pdf,application/pdf') +
        `<div data-step style="margin-top:14px"></div>`,
      foot: `<button class="btn" type="button" data-close>取消</button>`,
    });
    const step = m.el.querySelector('[data-step]');
    const zone = m.el.querySelector('[data-dropzone]');
    const input = zone.querySelector('input[type=file]');
    const isOut = kind === 'out';

    function renderResult() {
      const items = lastRes.items || [];
      const oks = items.filter((i) => i.ok);
      const fails = items.filter((i) => !i.ok);
      const dups = oks.filter((i) => i.duplicate);
      if (!oks.length) {
        step.innerHTML = noticeHtml('danger', '没有成功识别的发票。' + fails.map((f) => `<br>· ${esc(f.filename)}：${esc(f.error || '识别失败')}`).join(''));
        m.setFoot(`<button class="btn" type="button" data-close>取消</button>`);
        return;
      }
      let html = '';
      if (fails.length) {
        html += noticeHtml('danger', `以下 ${fails.length} 个文件识别失败：` + fails.map((f) => `<br>· ${esc(f.filename)}：${esc(f.error || '识别失败')}`).join(''));
      }
      if (dups.length) {
        html += noticeHtml('warn', `以下 ${dups.length} 张发票号码已存在，已默认不勾选（如需更新信息，可到列表中编辑原发票）：` + dups.map((f) => `<br>· ${esc(f.invoice_no)}（${esc(f.filename)}）`).join(''));
      }
      html += noticeHtml('info', '识别结果可直接在表格中修改，确认无误后点击“识别入库所选”。入库后销售发票还需在详情中勾选项目编码与补充收款信息。');
      html += `<div class="preview-cap"><span>共识别 ${oks.length} 张（勾选需要入库的发票，可直接修改字段）</span></div>`;
      if (isOut) {
        html +=
          `<div class="preview-box" style="max-height:340px"><table class="tbl"><thead><tr>` +
          `<th style="width:30px"></th><th>文件</th><th>开票日期</th><th>种类</th><th>发票号码</th><th>购买方单位名称</th><th>销售方单位名称</th><th>开票内容</th><th class="num">开票金额</th><th>税率</th><th class="num">税额</th>` +
          `</tr></thead><tbody>` +
          oks.map((it, i) =>
            `<tr data-ok="${i}">` +
            `<td><input type="checkbox" data-inc ${it.duplicate ? '' : 'checked'}></td>` +
            `<td class="small muted" style="max-width:110px"><div class="ellipsis" title="${esc(it.filename)}">${esc(it.filename)}</div></td>` +
            `<td><input class="input sm" type="date" data-f="date" value="${esc(it.date || '')}" style="width:126px"></td>` +
            `<td><input class="input sm" data-f="invoice_kind" value="${esc(it.invoice_kind || '')}" style="width:58px"></td>` +
            `<td><input class="input sm mono" data-f="invoice_no" value="${esc(it.invoice_no || '')}" style="width:168px"></td>` +
            `<td><input class="input sm" data-f="buyer" value="${esc(it.buyer || '')}" style="width:190px"></td>` +
            `<td><input class="input sm" data-f="seller" value="${esc(it.seller || '')}" style="width:190px"></td>` +
            `<td><input class="input sm" data-f="content" value="${esc(it.content || '')}" style="width:180px"></td>` +
            `<td><input class="input sm num" type="number" step="0.01" data-f="amount_total" value="${it.amount_total == null ? '' : it.amount_total}" style="width:92px;text-align:right"></td>` +
            `<td><input class="input sm" data-f="tax_rate" value="${esc(it.tax_rate_text || rateInput(it.tax_rate))}" style="width:56px"></td>` +
            `<td><input class="input sm num" type="number" step="0.01" data-f="tax_amount" value="${it.tax_amount == null ? '' : it.tax_amount}" style="width:88px;text-align:right"></td>` +
            `</tr>`
          ).join('') + `</tbody></table></div>`;
      } else {
        html +=
          `<div class="preview-box" style="max-height:340px"><table class="tbl"><thead><tr>` +
          `<th style="width:30px"></th><th>文件</th><th>开票日期</th><th>销售方单位名称</th><th>发票类型</th><th>发票号码</th><th class="num">价税合计</th><th>税率</th><th class="num">税额</th><th class="num">不含税金额</th><th>购买方</th><th>开票内容</th>` +
          `</tr></thead><tbody>` +
          oks.map((it, i) =>
            `<tr data-ok="${i}">` +
            `<td><input type="checkbox" data-inc ${it.duplicate ? '' : 'checked'}></td>` +
            `<td class="small muted" style="max-width:100px"><div class="ellipsis" title="${esc(it.filename)}">${esc(it.filename)}</div></td>` +
            `<td><input class="input sm" type="date" data-f="date" value="${esc(it.date || '')}" style="width:126px"></td>` +
            `<td><input class="input sm" data-f="seller" value="${esc(it.seller || '')}" style="width:190px"></td>` +
            `<td><input class="input sm" data-f="invoice_type" value="${esc(it.full_type || it.invoice_type || '')}" style="width:170px"></td>` +
            `<td><input class="input sm mono" data-f="invoice_no" value="${esc(it.invoice_no || '')}" style="width:168px"></td>` +
            `<td><input class="input sm num" type="number" step="0.01" data-f="amount_total" value="${it.amount_total == null ? '' : it.amount_total}" style="width:92px;text-align:right"></td>` +
            `<td><input class="input sm" data-f="tax_rate" value="${esc(it.tax_rate_text || rateInput(it.tax_rate))}" style="width:56px"></td>` +
            `<td><input class="input sm num" type="number" step="0.01" data-f="tax_amount" value="${it.tax_amount == null ? '' : it.tax_amount}" style="width:84px;text-align:right"></td>` +
            `<td><input class="input sm num" type="number" step="0.01" data-f="amount_excl" value="${it.amount_excl == null ? '' : it.amount_excl}" style="width:92px;text-align:right"></td>` +
            `<td><input class="input sm" data-f="buyer" value="${esc(it.buyer || '')}" style="width:150px"></td>` +
            `<td><input class="input sm" data-f="content" value="${esc(it.content || '')}" style="width:170px"></td>` +
            `</tr>`
          ).join('') + `</tbody></table></div>`;
      }
      step.innerHTML = html;
      const selectable = oks.filter((i) => !i.duplicate).length;
      m.setFoot(
        `<button class="btn" type="button" data-close>取消</button>` +
        `<button class="btn primary" type="button" data-commit>${ico('check')}识别入库所选（${selectable} 张）</button>`
      );
      const btn = m.foot.querySelector('[data-commit]');
      btn.addEventListener('click', async () => {
        if (btn.disabled) return;
        const picked = [];
        step.querySelectorAll('tr[data-ok]').forEach((tr) => {
          const chk = tr.querySelector('[data-inc]');
          if (!chk || !chk.checked) return;
          const it = oks[Number(tr.dataset.ok)];
          const g = (f) => { const el = tr.querySelector(`[data-f="${f}"]`); return el ? el.value.trim() : ''; };
          const payload = {
            date: g('date'), invoice_no: g('invoice_no'),
            buyer: g('buyer'), seller: g('seller'), content: g('content'),
            amount_total: Number(g('amount_total') || 0), tax_amount: Number(g('tax_amount') || 0),
            amount_excl: Number(g('amount_excl') || 0), tax_rate: g('tax_rate'), filename: it.filename,
          };
          if (isOut) payload.invoice_kind = g('invoice_kind') || '普票';
          else payload.invoice_type = g('invoice_type') || '发票';
          picked.push(payload);
        });
        if (!picked.length) { toast('请至少勾选一张要入库的发票', 'warn'); return; }
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner sm"></span>正在入库…';
        try {
          const r = await api('/api/invoices/commit', { method: 'POST', body: { kind, company_id: App.state.companyId, items: picked } });
          toast(`入库完成：新增 ${r.inserted} 张${r.receipts_added ? `，含到账收款 ${r.receipts_added} 笔` : ''}${r.skipped ? `，跳过重复 ${r.skipped} 张` : ''}${(r.errors && r.errors.length) ? `，失败 ${r.errors.length} 张` : ''}`, 'ok');
          if (r.errors && r.errors.length) console.warn('发票入库失败项', r.errors);
          m.close();
          await loadInvoices(container, false);
        } catch (e) {
          btn.disabled = false;
          btn.innerHTML = ico('check') + '识别入库所选';
          toast(e.message || '入库失败', 'err');
        }
      });
    }

    App.bindDropZone(zone, input, async (files) => {
      if (!files.length) return;
      zone.classList.add('hide');
      step.innerHTML = `<div class="row between mb-8"><div class="small muted">已选择 <b>${files.length}</b> 个 PDF 文件</div><button class="btn xs" type="button" data-repick>${ico('refresh')}重新选择文件</button></div>` + loadingHtml('正在识别 ' + files.length + ' 个 PDF 发票…');
      m.setFoot(`<button class="btn" type="button" data-close>取消</button>`);
      const repick = step.querySelector('[data-repick]');
      if (repick) repick.addEventListener('click', () => { lastRes = null; step.innerHTML = ''; zone.classList.remove('hide'); });
      const fd = new FormData();
      fd.append('kind', kind);
      fd.append('company_id', App.state.companyId);
      files.forEach((f) => fd.append('files', f));
      try {
        lastRes = await api('/api/invoices/preview', { method: 'POST', form: fd });
      } catch (e) {
        step.innerHTML = noticeHtml('danger', '识别失败：' + esc(e.message));
        return;
      }
      renderResult();
    });
  }

  // ---------------------------------------------------------------- 发票 Excel 导入
  const INV_FMT_LABEL = { tax: '税务局导出（全量发票查询）', excel: '原有发票 Excel 台账', mixed: '税局导出 + 原有台账', unknown: '未识别' };

  function openExcelModal(container, kind) {
    let lastRes = null;
    const m = openModal({
      title: '导入发票 Excel（税务局导出 / 原有台账）',
      size: 'xxl',
      html:
        App.dropZoneHtml('点击选择一个或多个发票 Excel，或拖到此处', '支持税务局“全量发票查询导出结果”工作簿（信息汇总表 / 发票基础信息），以及原有发票台账 Excel：进项台账（含发票号码、开票日期、销货单位、价税合计等列）与销售发票到账台账（含日期、种类、发票号、购买方名称、开票金额、税率、税额、工程编号、有无合同、收款日期、收款金额等列）；系统按购方/销方与本公司名称自动区分进项与销项，可在预览中逐张修改', true, '.xlsx,.xls,.csv') +
        `<div data-step style="margin-top:14px"></div>`,
      foot: `<button class="btn" type="button" data-close>取消</button>`,
    });
    const step = m.el.querySelector('[data-step]');
    const zone = m.el.querySelector('[data-dropzone]');
    const input = zone.querySelector('input[type=file]');

    function repick() {
      lastRes = null;
      step.innerHTML = '';
      zone.classList.remove('hide');
      m.setFoot(`<button class="btn" type="button" data-close>取消</button>`);
    }

    function renderResult() {
      const res = lastRes;
      const items = res.items || [];
      const files = res.files || [];
      const fails = files.filter((f) => !f.ok);
      const dupSets = { in: new Set((res.existing || {}).in || []), out: new Set((res.existing || {}).out || []) };
      if (!items.length) {
        let html = noticeHtml('danger', '没有识别到可入库的发票。' + fails.map((f) => `<br>· ${esc(f.filename)}：${esc(f.error || '识别失败')}`).join(''));
        step.innerHTML =
          html +
          `<div class="row between mt-12"><span class="small muted">可重新选择其他文件</span><button class="btn xs" type="button" data-repick>${ico('refresh')}重新选择</button></div>`;
        step.querySelector('[data-repick]').addEventListener('click', repick);
        m.setFoot(`<button class="btn" type="button" data-close>取消</button>`);
        return;
      }
      let html = '';
      if (fails.length) {
        html += noticeHtml('danger', `以下 ${fails.length} 个文件识别失败（不影响其他文件）：` + fails.map((f) => `<br>· ${esc(f.filename)}：${esc(f.error || '识别失败')}`).join(''));
      }
      html += noticeHtml('info', '已按购方/销方与本公司名称自动判断进项或销项，可在“归类”列逐张修改；发票号码已存在（或本次导入中重复）的默认不勾选。日期、号码、单位、金额等字段均可直接编辑；销售台账中的工程编号、工程名称、有无合同会一并入库，到账/收款行会自动记为对应发票的收款记录。确认后点击“识别入库所选”。');
      html += `<div class="row between mb-8"><div class="small muted">共选择 <b>${files.length}</b> 个文件，识别 <b>${items.length}</b> 张发票</div><button class="btn xs" type="button" data-repick>${ico('refresh')}重新选择</button></div>`;
      html += `<div class="import-meta" style="display:block">` +
        files.map((f) => {
          if (!f.ok) {
            return `<div class="mb-8 small"><b>${esc(f.filename)}</b> <span class="badge outline">识别失败</span> <span class="muted">${esc(f.error || '')}</span></div>`;
          }
          const sheetsTxt = (f.sheets || []).map((s) => `${esc(s.name)}（${esc(s.role)}）`).join('、');
          const skipTxt = (f.skipped || []).map((s) => `${esc(s.reason)} ×${s.count}`).join('、');
          const ignTxt = (f.ignored_sheets || []).map(esc).join('、');
          return (
            `<div class="mb-8" style="margin-bottom:10px">` +
            `<b>${esc(f.filename)}</b> <span class="badge blue">${esc(INV_FMT_LABEL[f.format] || f.format || '已识别')}</span> <span class="badge outline">${f.count} 张</span>` +
            (sheetsTxt ? `<div class="small muted">已识别工作表：${sheetsTxt}</div>` : '') +
            (ignTxt ? `<div class="small muted">已忽略工作表（非发票表）：${ignTxt}</div>` : '') +
            (skipTxt ? `<div class="small muted">已跳过：${skipTxt}</div>` : '') +
            `</div>`
          );
        }).join('') +
        `</div>`;
      html += `<div class="preview-cap"><span>识别结果（共 ${items.length} 张，勾选需要入库的发票，可直接修改字段）</span></div>`;
      html +=
        `<div class="preview-box" style="max-height:380px"><table class="tbl"><thead><tr>` +
        `<th style="width:30px"></th><th>文件 / 工作表</th><th>归类</th><th>开票日期</th><th>发票号码</th><th>销售方单位名称</th><th>购买方单位名称</th><th>票种 / 种类</th><th class="num">价税合计</th><th>税率</th><th class="num">税额</th><th class="num">不含税</th><th>开票内容</th><th>工程编号</th><th>工程名称</th><th class="center">合同</th><th>台账到账（自动入库）</th><th>提示</th>` +
        `</tr></thead><tbody>` +
        items.map((it, i) => {
          const k = it.kind === 'out' ? 'out' : 'in';
          const isDup = it.duplicate != null ? !!it.duplicate : dupSets[k].has(it.invoice_no);
          const warns = [];
          if (isDup) warns.push(it.duplicate_kind === 'batch' ? '与本次导入中另一张发票号码重复，默认不勾选' : '号码已存在，默认不勾选');
          (it.warnings || []).forEach((w) => warns.push(w));
          const typeVal = k === 'out' ? (it.invoice_kind || '普票') : (it.invoice_type || '发票');
          const rcts = it.receipts || [];
          const rctText = rcts.map((r) => `${r.date} ¥${fmtNum(r.amount)}`).join('；');
          return (
            `<tr data-row="${i}" data-kind="${k}" data-warn-base="${esc((it.warnings || []).join('；'))}" data-dup-base="${isDup ? (it.duplicate_kind === 'batch' ? 'batch' : 'existing') : ''}">` +
            `<td><input type="checkbox" data-inc ${isDup ? '' : 'checked'}></td>` +
            `<td class="small muted" style="max-width:104px"><div class="ellipsis" title="${esc(it.filename)}">${esc(it.filename)}</div>${it.sheet ? `<div class="ellipsis muted" title="${esc(it.sheet)}" style="font-size:10.5px">${esc(it.sheet)}</div>` : ''}</td>` +
            `<td><select class="select" data-f="kind" style="width:72px;height:28px;padding:0 4px;font-size:12px"><option value="in" ${k === 'in' ? 'selected' : ''}>进项</option><option value="out" ${k === 'out' ? 'selected' : ''}>销项</option></select></td>` +
            `<td><input class="input sm" type="date" data-f="date" value="${esc(it.date || '')}" style="width:124px"></td>` +
            `<td><input class="input sm mono" data-f="invoice_no" value="${esc(it.invoice_no || '')}" style="width:162px"></td>` +
            `<td><input class="input sm" data-f="seller" value="${esc(it.seller || '')}" style="width:170px"></td>` +
            `<td><input class="input sm" data-f="buyer" value="${esc(it.buyer || '')}" style="width:170px"></td>` +
            `<td><input class="input sm" data-f="inv_type" value="${esc(typeVal)}" style="width:150px"></td>` +
            `<td><input class="input sm num" type="number" step="0.01" data-f="amount_total" value="${it.amount_total == null ? '' : it.amount_total}" style="width:90px;text-align:right"></td>` +
            `<td><input class="input sm" data-f="tax_rate" value="${esc(it.tax_rate_text || rateInput(it.tax_rate))}" style="width:54px"></td>` +
            `<td><input class="input sm num" type="number" step="0.01" data-f="tax_amount" value="${it.tax_amount == null ? '' : it.tax_amount}" style="width:84px;text-align:right"></td>` +
            `<td><input class="input sm num" type="number" step="0.01" data-f="amount_excl" value="${it.amount_excl == null ? '' : it.amount_excl}" style="width:90px;text-align:right"></td>` +
            `<td><input class="input sm" data-f="content" value="${esc(it.content || '')}" style="width:150px"></td>` +
            `<td><input class="input sm mono" data-f="project_code" value="${esc(it.project_code || '')}" style="width:86px"></td>` +
            `<td><input class="input sm" data-f="project_name" value="${esc(it.project_name || '')}" style="width:170px"></td>` +
            `<td class="center"><input type="checkbox" data-f="has_contract" ${it.has_contract ? 'checked' : ''}></td>` +
            `<td class="small muted" style="min-width:150px;max-width:220px">${rctText ? esc(rctText) : '<span class="num-zero">—</span>'}</td>` +
            `<td class="small" data-warn style="min-width:140px;max-width:200px;color:${warns.length ? 'var(--red)' : 'var(--faint)'}">${esc(warns.join('；')) || '—'}</td>` +
            `</tr>`
          );
        }).join('') +
        `</tbody></table></div>`;
      step.innerHTML = html;
      step.querySelector('[data-repick]').addEventListener('click', repick);

      const trs = [...step.querySelectorAll('tr[data-row]')];
      const commitBtn = () => m.foot.querySelector('[data-commit]');
      function refreshCount() {
        const b = commitBtn();
        if (!b || b.dataset.busy === '1') return;
        const n = trs.filter((tr) => tr.querySelector('[data-inc]').checked).length;
        b.disabled = n === 0;
        b.innerHTML = ico('check') + `识别入库所选（${n} 张）`;
      }
      trs.forEach((tr) => {
        const it = items[Number(tr.dataset.row)];
        tr.querySelector('[data-inc]').addEventListener('change', refreshCount);
        const sel = tr.querySelector('[data-f="kind"]');
        sel.addEventListener('change', () => {
          const nk = sel.value;
          tr.dataset.kind = nk;
          const typeEl = tr.querySelector('[data-f="inv_type"]');
          if (typeEl) typeEl.value = nk === 'out' ? (it.invoice_kind || '普票') : (it.invoice_type || '发票');
          const no = (tr.querySelector('[data-f="invoice_no"]').value || '').trim();
          const isDup = dupSets[nk].has(no);
          tr.querySelector('[data-inc]').checked = !isDup;
          const warns = [];
          if (isDup) warns.push('号码已存在，默认不勾选');
          const base = tr.dataset.warnBase ? tr.dataset.warnBase.split('；').filter(Boolean) : [];
          base.forEach((w) => warns.push(w));
          const wEl = tr.querySelector('[data-warn]');
          if (wEl) {
            wEl.textContent = warns.join('；') || '—';
            wEl.style.color = warns.length ? 'var(--red)' : 'var(--faint)';
          }
          refreshCount();
        });
      });

      m.setFoot(
        `<button class="btn" type="button" data-close>取消</button>` +
        `<button class="btn primary" type="button" data-commit>${ico('check')}识别入库所选</button>`
      );
      refreshCount();
      const btn = commitBtn();
      btn.addEventListener('click', async () => {
        if (btn.disabled || btn.dataset.busy === '1') return;
        const picked = [];
        trs.forEach((tr) => {
          const chk = tr.querySelector('[data-inc]');
          if (!chk || !chk.checked) return;
          const it = items[Number(tr.dataset.row)];
          const g = (f) => { const el = tr.querySelector(`[data-f="${f}"]`); return el ? el.value.trim() : ''; };
          const rk = tr.querySelector('[data-f="kind"]').value === 'out' ? 'out' : 'in';
          const payload = {
            kind: rk,
            date: g('date'), invoice_no: g('invoice_no'),
            seller: g('seller'), buyer: g('buyer'), content: g('content'),
            amount_total: Number(g('amount_total') || 0),
            tax_amount: Number(g('tax_amount') || 0),
            amount_excl: Number(g('amount_excl') || 0),
            tax_rate: g('tax_rate'), filename: it.filename,
          };
          if (rk === 'out') {
            payload.invoice_kind = g('inv_type') || '普票';
            payload.project_code = g('project_code');
            payload.project_name = g('project_name');
            const hc = tr.querySelector('[data-f="has_contract"]');
            payload.has_contract = hc && hc.checked ? 1 : 0;
            payload.receipts = it.receipts || [];
          } else {
            payload.invoice_type = g('inv_type') || '发票';
          }
          picked.push(payload);
        });
        if (!picked.length) { toast('请至少勾选一张要入库的发票', 'warn'); return; }
        btn.dataset.busy = '1';
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner sm"></span>正在入库…';
        try {
          const r = await api('/api/invoices/commit', { method: 'POST', body: { kind, company_id: App.state.companyId, items: picked } });
          toast(`入库完成：新增 ${r.inserted} 张${r.receipts_added ? `，含到账收款 ${r.receipts_added} 笔` : ''}${r.skipped ? `，跳过重复 ${r.skipped} 张` : ''}${(r.errors && r.errors.length) ? `，失败 ${r.errors.length} 张` : ''}`, 'ok');
          if (r.errors && r.errors.length) {
            console.warn('发票入库失败项', r.errors);
            toast(`部分发票未入库：${r.errors[0].invoice_no || ''} ${r.errors[0].error || ''}`, 'err');
          }
          m.close();
          await loadInvoices(container, false);
        } catch (e) {
          btn.dataset.busy = '';
          btn.disabled = false;
          btn.innerHTML = ico('check') + `识别入库所选（${picked.length} 张）`;
          toast(e.message || '入库失败', 'err');
        }
      });
    }

    App.bindDropZone(zone, input, async (files) => {
      if (!files.length) return;
      zone.classList.add('hide');
      step.innerHTML = `<div class="row between mb-8"><div class="small muted">已选择 <b>${files.length}</b> 个文件</div><button class="btn xs" type="button" data-repick>${ico('refresh')}重新选择文件</button></div>` + loadingHtml('正在识别 ' + files.length + ' 个发票 Excel…');
      m.setFoot(`<button class="btn" type="button" data-close>取消</button>`);
      const rp = step.querySelector('[data-repick]');
      if (rp) rp.addEventListener('click', repick);
      const fd = new FormData();
      fd.append('kind', kind);
      fd.append('company_id', App.state.companyId);
      files.forEach((f) => fd.append('files', f));
      try {
        lastRes = await api('/api/invoices/excel/preview', { method: 'POST', form: fd });
      } catch (e) {
        step.innerHTML = noticeHtml('danger', '识别失败：' + esc(e.message)) + `<div class="row between mt-12"><span class="small muted">可重新选择其他文件</span><button class="btn xs" type="button" data-repick>${ico('refresh')}重新选择</button></div>`;
        const rp2 = step.querySelector('[data-repick]');
        if (rp2) rp2.addEventListener('click', repick);
        return;
      }
      renderResult();
    });
  }

  // ---------------------------------------------------------------- 手工登记 / 编辑
  function bindTaxCalc(el, totalName) {
    const total = el.querySelector(`[name="${totalName}"]`);
    const rate = el.querySelector('[name="tax_rate"]');
    const tax = el.querySelector('[name="tax_amount"]');
    const excl = el.querySelector('[name="amount_excl"]');
    let manual = false;
    tax.addEventListener('input', () => { manual = true; });
    function calc() {
      if (manual) return;
      const t = Number(total.value || 0);
      const r = parseFloat(String(rate.value || '').replace('%', ''));
      if (!t || isNaN(r)) return;
      const taxVal = Math.round((t - t / (1 + r / 100)) * 100) / 100;
      tax.value = taxVal.toFixed(2);
      if (excl) excl.value = (Math.round((t - taxVal) * 100) / 100).toFixed(2);
    }
    total.addEventListener('input', calc);
    rate.addEventListener('input', calc);
  }

  function projectSelectHtml(selected) {
    let html = `<option value="">不关联项目（未分配）</option>`;
    html += inv.projects.map((p) => `<option value="${esc(p.code)}" ${p.code === selected ? 'selected' : ''}>${esc(p.code)} · ${esc(p.name)}</option>`).join('');
    if (selected && !inv.projects.some((p) => p.code === selected)) {
      html += `<option value="${esc(selected)}" selected>${esc(selected)}（库外编码）</option>`;
    }
    return html;
  }

  function invoiceOutModal(container, rec, after) {
    const isEdit = !!rec;
    const d = rec || {
      date: todayStr(), invoice_kind: '普票', invoice_no: '', buyer: '', seller: App.companyName(), content: '',
      amount: '', tax_rate: null, tax_amount: '', amount_excl: '', project_code: '', project_name: '', has_contract: 0, note: '',
    };
    const html =
      `<div class="form-grid">` +
      `<div class="field"><label class="req">开票日期</label><input class="input" type="date" name="date" value="${esc(d.date || '')}"></div>` +
      `<div class="field"><label>发票种类</label><input class="input" name="invoice_kind" list="dl-kind" value="${esc(d.invoice_kind || '普票')}" placeholder="普票 / 专票"><datalist id="dl-kind"><option value="普票"><option value="专票"><option value="电子普票"><option value="电子专票"></datalist></div>` +
      `<div class="field"><label class="req">发票号码</label><input class="input mono" name="invoice_no" value="${esc(d.invoice_no || '')}" maxlength="40"></div>` +
      `<div class="field"><label class="req">购买方单位名称</label><input class="input" name="buyer" value="${esc(d.buyer || '')}" placeholder="甲方 / 发包方名称" maxlength="200"></div>` +
      `<div class="field span-2"><label>销售方单位名称</label><input class="input" name="seller" value="${esc(d.seller || '')}" placeholder="本开票方名称" maxlength="200"></div>` +
      `<div class="field span-2"><label>开票内容</label><input class="input" name="content" value="${esc(d.content || '')}" placeholder="例如：工程款 / 技术服务费" maxlength="200"></div>` +
      `<div class="field"><label class="req">开票金额（价税合计）</label><input class="input" type="number" step="0.01" min="0" name="amount" value="${d.amount ? d.amount : ''}" placeholder="0.00"></div>` +
      `<div class="field"><label>发票税率（%）</label><input class="input" name="tax_rate" value="${esc(rateInput(d.tax_rate))}" placeholder="例如 9%"></div>` +
      `<div class="field"><label>税额（元）</label><input class="input" type="number" step="0.01" name="tax_amount" value="${d.tax_amount ? d.tax_amount : ''}" placeholder="填写金额与税率后自动计算，可手动修改"></div>` +
      `<div class="field"><label>不含税金额（元）</label><input class="input" type="number" step="0.01" name="amount_excl" value="${d.amount_excl ? d.amount_excl : ''}" placeholder="自动计算，可修改"></div>` +
      `<div class="form-section span-2">项目归属与合同</div>` +
      `<div class="field"><label>项目编码（勾选后自动带出工程名称）</label><select class="select" name="project_code" data-combo>${projectSelectHtml(d.project_code || '')}</select></div>` +
      `<div class="field"><label>工程名称</label><input class="input" name="project_name" value="${esc(d.project_name || '')}" placeholder="选择项目编码后自动带出"></div>` +
      `<div class="field span-2"><label class="check-line" style="margin-top:2px"><input type="checkbox" name="has_contract" ${d.has_contract ? 'checked' : ''}> 有无合同（已签订合同请勾选）</label></div>` +
      `<div class="field span-2"><label>备注</label><input class="input" name="note" value="${esc(d.note || '')}" placeholder="选填"></div>` +
      `</div>`;

    formModal({
      title: isEdit ? `编辑销售发票 · ${esc(d.invoice_no)}` : '新增销售发票',
      size: 'lg',
      html,
      submitText: isEdit ? '保存修改' : '保存发票',
      onMount: (el) => {
        bindTaxCalc(el, 'amount');
        const sel = el.querySelector('[name="project_code"]');
        const nm = el.querySelector('[name="project_name"]');
        const applyProj = () => {
          const p = inv.projects.find((x) => x.code === sel.value);
          nm.value = p ? p.name : '';
        };
        sel.addEventListener('change', applyProj);
        if (isEdit && rec.project_code && !rec.project_name) applyProj();
      },
      onSubmit: async (m) => {
        const payload = {
          company_id: App.state.companyId,
          date: fieldVal(m.el, 'date'),
          invoice_kind: fieldVal(m.el, 'invoice_kind') || '普票',
          invoice_no: fieldVal(m.el, 'invoice_no'),
          buyer: fieldVal(m.el, 'buyer'),
          seller: fieldVal(m.el, 'seller'),
          content: fieldVal(m.el, 'content'),
          amount: Number(fieldVal(m.el, 'amount') || 0),
          tax_rate: fieldVal(m.el, 'tax_rate'),
          tax_amount: Number(fieldVal(m.el, 'tax_amount') || 0),
          amount_excl: Number(fieldVal(m.el, 'amount_excl') || 0),
          project_code: fieldVal(m.el, 'project_code'),
          project_name: fieldVal(m.el, 'project_name'),
          has_contract: m.el.querySelector('[name="has_contract"]').checked ? 1 : 0,
          note: fieldVal(m.el, 'note'),
        };
        if (!payload.date) throw new Error('请选择开票日期');
        if (!payload.invoice_no) throw new Error('请填写发票号码');
        if (!payload.buyer) throw new Error('请填写购买方单位名称');
        if (payload.amount <= 0) throw new Error('开票金额必须大于 0');
        if (isEdit) await api('/api/invoices/out/' + rec.id, { method: 'PUT', body: payload });
        else await api('/api/invoices/out', { method: 'POST', body: payload });
        toast(isEdit ? '销售发票已更新' : '销售发票已保存', 'ok');
        await loadInvoices(container, false);
        if (after) await after();
      },
    });
  }

  function invoiceInModal(container, rec) {
    const isEdit = !!rec;
    const d = rec || {
      date: todayStr(), seller: '', invoice_type: '', invoice_no: '', amount_total: '', tax_rate: null,
      tax_amount: '', amount_excl: '', buyer: App.companyName(), content: '',
    };
    const html =
      `<div class="form-grid">` +
      `<div class="field"><label class="req">开票日期</label><input class="input" type="date" name="date" value="${esc(d.date || '')}"></div>` +
      `<div class="field"><label class="req">发票号码</label><input class="input mono" name="invoice_no" value="${esc(d.invoice_no || '')}" maxlength="40"></div>` +
      `<div class="field span-2"><label class="req">销售方单位名称</label><input class="input" name="seller" value="${esc(d.seller || '')}" placeholder="供应商名称" maxlength="200"></div>` +
      `<div class="field"><label>发票类型</label><input class="input" name="invoice_type" list="dl-invtype2" value="${esc(d.invoice_type || '')}" placeholder="选择或输入发票类型"><datalist id="dl-invtype2"><option value="电子发票（普通发票）"><option value="电子发票（增值税专用发票）"><option value="增值税专用发票"><option value="增值税普通发票"><option value="普通发票"></datalist></div>` +
      `<div class="field"><label>价税合计金额（元）</label><input class="input" type="number" step="0.01" min="0" name="amount_total" value="${d.amount_total ? d.amount_total : ''}" placeholder="0.00"></div>` +
      `<div class="field"><label>发票税率（%）</label><input class="input" name="tax_rate" value="${esc(rateInput(d.tax_rate))}" placeholder="例如 13%"></div>` +
      `<div class="field"><label>税额（元）</label><input class="input" type="number" step="0.01" name="tax_amount" value="${d.tax_amount ? d.tax_amount : ''}" placeholder="自动计算，可修改"></div>` +
      `<div class="field"><label>不含税金额（元）</label><input class="input" type="number" step="0.01" name="amount_excl" value="${d.amount_excl ? d.amount_excl : ''}" placeholder="自动计算，可修改"></div>` +
      `<div class="field"><label>购买方单位名称</label><input class="input" name="buyer" value="${esc(d.buyer || '')}" placeholder="本单位名称" maxlength="200"></div>` +
      `<div class="field span-2"><label>开票内容</label><input class="input" name="content" value="${esc(d.content || '')}" placeholder="例如：*材料*LED灯"></div>` +
      `</div>`;
    formModal({
      title: isEdit ? `编辑进项发票 · ${esc(d.invoice_no)}` : '新增进项成本发票',
      size: 'lg',
      html,
      submitText: isEdit ? '保存修改' : '保存发票',
      onMount: (el) => bindTaxCalc(el, 'amount_total'),
      onSubmit: async (m) => {
        const payload = {
          company_id: App.state.companyId,
          date: fieldVal(m.el, 'date'),
          invoice_no: fieldVal(m.el, 'invoice_no'),
          seller: fieldVal(m.el, 'seller'),
          invoice_type: fieldVal(m.el, 'invoice_type') || '发票',
          amount_total: Number(fieldVal(m.el, 'amount_total') || 0),
          tax_rate: fieldVal(m.el, 'tax_rate'),
          tax_amount: Number(fieldVal(m.el, 'tax_amount') || 0),
          amount_excl: Number(fieldVal(m.el, 'amount_excl') || 0),
          buyer: fieldVal(m.el, 'buyer'),
          content: fieldVal(m.el, 'content'),
        };
        if (!payload.date) throw new Error('请选择开票日期');
        if (!payload.invoice_no) throw new Error('请填写发票号码');
        if (!payload.seller) throw new Error('请填写销售方单位名称');
        if (payload.amount_total <= 0) throw new Error('价税合计金额必须大于 0');
        if (isEdit) await api('/api/invoices/in/' + rec.id, { method: 'PUT', body: payload });
        else await api('/api/invoices/in', { method: 'POST', body: payload });
        toast(isEdit ? '进项发票已更新' : '进项发票已保存', 'ok');
        await loadInvoices(container, false);
      },
    });
  }

  // ---------------------------------------------------------------- 销售发票详情抽屉（项目归属 + 收款）
  function openInvoiceDrawer(container, iid) {
    const dr = openDrawer({
      title: '销售发票详情', sub: '', wide: true, html: loadingHtml('正在加载发票详情…'),
      foot: `<button class="btn" type="button" data-close>关闭</button><button class="btn soft" type="button" data-edit-inv>${ico('edit')}编辑发票信息</button>`,
    });
    let detail = null;

    async function loadDetail() {
      try { detail = await api('/api/invoices/out/' + iid); }
      catch (e) { dr.setBody(emptyHtml('加载失败', e.message)); return; }
      renderDetail(detail);
    }

    function renderDetail(d) {
      const invv = d.invoice;
      const receipts = d.receipts || [];
      const cands = d.candidates || [];
      const outstanding = Math.max(Number(invv.outstanding || 0), 0);
      dr.setTitle(`发票 <span class="mono">${esc(invv.invoice_no)}</span>`, `${esc(invv.buyer)} · 开票日期 ${esc(invv.date)} · ${esc(invv.invoice_kind || '')}`);
      let html = '';
      html +=
        `<div class="detail-grid" style="grid-template-columns:repeat(auto-fit,minmax(150px,1fr));margin-bottom:14px">` +
        `<div><div class="k" style="font-size:11.5px;color:var(--faint)">开票金额</div><div class="v money" style="font-family:var(--num);font-size:19px;font-weight:700">¥${fmtNum(invv.amount)}</div></div>` +
        `<div><div class="k" style="font-size:11.5px;color:var(--faint)">已收金额</div><div class="v money" style="font-family:var(--num);font-size:19px;font-weight:700;color:#12756a">¥${fmtNum(invv.paid_amount)}</div><div class="small muted">${receipts.length} 笔收款</div></div>` +
        `<div><div class="k" style="font-size:11.5px;color:var(--faint)">未收金额</div><div class="v money" style="font-family:var(--num);font-size:19px;font-weight:700;color:${outstanding > 0 ? 'var(--red)' : 'var(--faint)'}">¥${fmtNum(outstanding)}</div></div>` +
        `</div>`;
      html +=
        `<div class="detail-grid" style="background:var(--panel-2);border:1px solid var(--line-2);border-radius:12px;padding:12px 14px">` +
        `<div class="detail-item"><div class="k">发票种类</div><div class="v">${esc(invv.invoice_kind || '—')}</div></div>` +
        `<div class="detail-item"><div class="k">开票日期</div><div class="v mono">${esc(invv.date)}</div></div>` +
        `<div class="detail-item"><div class="k">发票税率</div><div class="v">${rateText(invv.tax_rate)}</div></div>` +
        `<div class="detail-item"><div class="k">税额</div><div class="v money">${fmtNum(invv.tax_amount)}</div></div>` +
        `<div class="detail-item"><div class="k">不含税金额</div><div class="v money">${fmtNum(invv.amount_excl)}</div></div>` +
        `<div class="detail-item"><div class="k">有无合同</div><div class="v">${invv.has_contract ? '<span class="badge green">有合同</span>' : '<span class="badge outline">无合同</span>'}</div></div>` +
        `<div class="detail-item" style="grid-column:1/-1"><div class="k">销售方单位名称</div><div class="v">${esc(invv.seller) || '—'}</div></div>` +
        `<div class="detail-item" style="grid-column:1/-1"><div class="k">开票内容</div><div class="v">${esc(invv.content) || '—'}</div></div>` +
        (invv.note ? `<div class="detail-item" style="grid-column:1/-1"><div class="k">备注</div><div class="v">${esc(invv.note)}</div></div>` : '') +
        (invv.filename ? `<div class="detail-item" style="grid-column:1/-1"><div class="k">来源文件</div><div class="v small muted">${esc(invv.filename)}</div></div>` : '') +
        `</div>`;

      // 项目归属
      html +=
        `<div class="mini-title"><span>项目归属</span><span class="line"></span><span class="small muted">勾选项目编码自动带出工程名称</span></div>` +
        `<div class="row" style="align-items:flex-end;gap:10px">` +
        `<div class="field" style="flex:1 1 200px"><label>项目编码</label><select class="select" data-d="project_code" data-combo>${projectSelectHtml(invv.project_code || '')}</select></div>` +
        `<div class="field" style="flex:1 1 200px"><label>工程名称</label><input class="input" data-d="project_name" value="${esc(invv.project_name || '')}" placeholder="选择项目编码后自动带出"></div>` +
        `<label class="check-line" style="height:34px"><input type="checkbox" data-d="has_contract" ${invv.has_contract ? 'checked' : ''}> 有无合同</label>` +
        `<button class="btn primary" type="button" data-save-proj>保存项目归属</button>` +
        `</div>`;

      // 收款记录
      html += `<div class="mini-title"><span>收款记录</span><span class="badge ${receipts.length ? 'green' : 'outline'}">${receipts.length} 笔 · 合计 ¥${fmtNum(invv.paid_amount)}</span><span class="line"></span></div>`;
      if (!receipts.length) {
        html += `<div class="notice info" style="margin-bottom:0">${ico('info')}<div>还没有确认收款。可在下方“自动匹配的收款流水”中勾选对应的收入流水，或手动录入收款信息。</div></div>`;
      } else {
        html += `<div class="rec-list">` + receipts.map((r) =>
          `<div class="rec-item">` +
          `<div class="rec-date">${esc(r.receipt_date)}</div>` +
          `<div class="rec-main">` +
          `<div class="t">${r.flow_id ? `<span class="badge blue">流水关联</span> ${esc(r.flow_counterparty || '')}` : '<span class="badge gold">手动录入</span> ' + (esc(r.note) || '手动确认收款')}</div>` +
          `<div class="s">${r.flow_id ? `${esc(r.account_label || '')} · 明细：${esc(r.flow_detail || '—')}` : '无关联流水，仅登记收款日期与金额'}</div>` +
          `</div>` +
          `<div class="rec-amt">+¥${fmtNum(r.amount)}</div>` +
          `<button class="rec-del" type="button" data-del-rec="${r.id}" title="删除这条收款记录">${ico('trash')}</button>` +
          `</div>`
        ).join('') + `</div>`;
      }

      // 手动录入
      html +=
        `<div class="mini-title"><span>手动录入收款</span><span class="line"></span><span class="small muted">购买方名称与流水交易方不一致、或分批收款时使用</span></div>` +
        `<div class="row" style="align-items:flex-end;gap:8px">` +
        `<div class="field" style="flex:0 0 136px"><label>收款日期</label><input type="date" class="input sm" data-m="date" value="${todayStr()}"></div>` +
        `<div class="field" style="flex:0 0 118px"><label>收款金额</label><input type="number" step="0.01" min="0" class="input sm" data-m="amount" value="${outstanding > 0 ? outstanding : ''}" placeholder="0.00"></div>` +
        `<div class="field flex1"><label>备注</label><input class="input sm" data-m="note" placeholder="例如：由XX公司代付 / 首付款"></div>` +
        `<button class="btn soft" type="button" data-add-manual>${ico('plus')}录入收款</button>` +
        `</div>`;

      // 候选流水
      html += `<div class="mini-title"><span>自动匹配的收款流水</span><span class="badge ${cands.length ? 'income' : 'outline'}">${cands.length} 笔</span><span class="line"></span><span class="small muted">交易方名称 = 购买方单位名称的收入流水</span></div>`;
      if (!cands.length) {
        html += `<div class="notice info" style="margin-bottom:0">${ico('info')}<div>没有找到交易方名称与本发票购买方（${esc(invv.buyer)}）一致的收入流水。可能原因：购买方名称与流水交易方名称写法不同，或款项尚未进入流水表。可在上方手动录入收款，或先到“流水表”核对交易方名称。</div></div>`;
      } else {
        html +=
          `<div class="mini-table"><div class="table-wrap"><table class="tbl">` +
          `<thead><tr><th style="width:34px"></th><th>日期</th><th>账户</th><th>交易方名称</th><th class="num">收入金额</th><th>明细</th><th>状态</th></tr></thead><tbody>` +
          cands.map((c) => {
            const other = c.linked_invoice_id && !c.linked_this;
            return (
              `<tr>` +
              `<td><input type="checkbox" data-cand="${c.id}" ${c.linked_this ? 'checked' : ''} ${other ? 'disabled' : ''}></td>` +
              `<td class="mono nowrap">${esc(c.date)}</td>` +
              `<td class="nowrap small">${esc(c.bank_name || '')}${c.account_name ? ' · ' + esc(c.account_name) : ''}</td>` +
              `<td class="wrap small">${esc(c.counterparty)}</td>` +
              `<td class="num income">${fmtNum(c.income)}</td>` +
              `<td class="wrap small muted"><div class="cell-2line" title="${esc(c.detail)}">${esc(c.detail) || '—'}</div></td>` +
              `<td class="nowrap">${c.linked_this ? '<span class="badge green">已关联本发票</span>' : (other ? '<span class="badge gold">已关联其他发票</span>' : '<span class="badge outline">可勾选</span>')}</td>` +
              `</tr>`
            );
          }).join('') +
          `</tbody></table></div></div>` +
          `<div class="row end mt-12" style="align-items:center"><span class="small muted flex1">勾选表示把该笔流水确认为本发票的收款；取消勾选后保存则取消关联。已关联其他发票的流水不能重复关联。</span><button class="btn primary" type="button" data-save-sync>${ico('link')}保存勾选的收款流水</button></div>`;
      }

      dr.setBody(html);

      // 事件：项目归属
      const projSel = dr.body.querySelector('[data-d="project_code"]');
      const projName = dr.body.querySelector('[data-d="project_name"]');
      projSel.addEventListener('change', () => {
        const p = inv.projects.find((x) => x.code === projSel.value);
        projName.value = p ? p.name : '';
      });
      dr.body.querySelector('[data-save-proj]').addEventListener('click', async (e) => {
        const btn = e.currentTarget;
        btn.disabled = true;
        try {
          await api('/api/invoices/out/' + iid, { method: 'PUT', body: { project_code: projSel.value, project_name: projName.value.trim(), has_contract: dr.body.querySelector('[data-d="has_contract"]').checked ? 1 : 0 } });
          toast('项目归属已保存', 'ok');
          await loadDetail();
          await loadInvoices(container, false);
        } catch (err) { toast(err.message, 'err'); btn.disabled = false; }
      });

      // 事件：删除收款
      dr.body.querySelectorAll('[data-del-rec]').forEach((btn) => btn.addEventListener('click', () => {
        const r = receipts.find((x) => x.id === Number(btn.dataset.delRec));
        if (!r) return;
        confirm({
          title: '删除收款记录', danger: true, okText: '确认删除',
          text: `确定删除 ${esc(r.receipt_date)} 的收款记录（¥${fmtNum(r.amount)}）吗？${r.flow_id ? '<br>删除后该流水会变为可重新关联状态，可再次勾选确认。' : ''}`,
          onOk: async () => {
            const res = await api('/api/receipts/' + r.id, { method: 'DELETE' });
            toast('已删除收款记录', 'ok');
            detail = res; renderDetail(res);
            await loadInvoices(container, false);
          },
        });
      }));

      // 事件：手动录入
      dr.body.querySelector('[data-add-manual]').addEventListener('click', async (e) => {
        const btn = e.currentTarget;
        const rdate = dr.body.querySelector('[data-m="date"]').value;
        const amt = Number(dr.body.querySelector('[data-m="amount"]').value || 0);
        const note = dr.body.querySelector('[data-m="note"]').value.trim();
        if (!rdate) { toast('请选择收款日期', 'warn'); return; }
        if (amt <= 0) { toast('收款金额必须大于 0', 'warn'); return; }
        btn.disabled = true;
        try {
          const res = await api(`/api/invoices/out/${iid}/receipts/manual`, { method: 'POST', body: { receipt_date: rdate, amount: amt, note } });
          toast(`已录入收款 ¥${fmtNum(amt)}`, 'ok');
          detail = res; renderDetail(res);
          await loadInvoices(container, false);
        } catch (err) { toast(err.message, 'err'); btn.disabled = false; }
      });

      // 事件：保存勾选收款
      const saveSync = dr.body.querySelector('[data-save-sync]');
      if (saveSync) saveSync.addEventListener('click', async () => {
        const ids = [];
        dr.body.querySelectorAll('[data-cand]').forEach((cb) => { if (cb.checked && !cb.disabled) ids.push(Number(cb.dataset.cand)); });
        saveSync.disabled = true;
        try {
          const res = await api(`/api/invoices/out/${iid}/receipts/sync`, { method: 'POST', body: { flow_ids: ids } });
          toast(ids.length ? `已确认 ${ids.length} 笔流水为收款，累计已收 ¥${fmtNum(res.invoice.paid_amount)}` : '已取消勾选的收款关联', 'ok');
          detail = res; renderDetail(res);
          await loadInvoices(container, false);
        } catch (err) { toast(err.message, 'err'); saveSync.disabled = false; }
      });
    }

    dr.foot.querySelector('[data-edit-inv]').addEventListener('click', () => {
      if (!detail) return;
      const rec = Object.assign({}, detail.invoice);
      invoiceOutModal(container, rec, async () => { await loadDetail(); });
    });

    loadDetail();
  }

  App.Pages.projects = { render: renderProjects, reset: pjReset };
  App.Pages.invoices = { render: renderInvoices, reset: invReset };
})();
