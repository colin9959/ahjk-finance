/* 审批模块：财务部-付款申请 / 开票申请 / 保证金申请；工程部-采购申请（列表、发起、详情审批流转、附件、打印导出） */
(function () {
  'use strict';
  const { api, esc, ico, qs, toast, loadingHtml, emptyHtml, noticeHtml, openModal, openDrawer, formModal, confirm,
    dropZoneHtml, bindDropZone, fieldVal, paginate, pagerHtml, bindPager, pagerReset } = App;

  const KIND_CFG = {
    payment: {
      page: 'approval_payment', num: '02', title: '付款申请', deptTag: '财务部', deptErr: '请选择所在部门',
      desc: '项目付款 / 费用支付申请：选择项目与付款账户，填写付款事由、金额与收款单位；审批全部通过后推送财务部待办办理并上传回单。',
      notice: '所有人均可发起付款申请：按管理员配置的审批流程逐人审批，同意后流转至下一位，任一人退回则整单退回申请人（可修改后重新提交）；最后一位同意后审批结束，推送至<b>财务部首页待办</b>办理并上传回单（<code>附件/财务/[项目编码]/付款/回单/[当天日期]</code>）。<b>审批全部通过后支持打印与导出 PDF</b>。',
    },
    invoice: {
      page: 'approval_invoice', num: '04', title: '开票申请', deptTag: '财务部', deptErr: '请选择所在部门',
      desc: '开票申请：选择项目、填写开票金额、发票类型、税率、销售方 / 购方信息；审批全部通过后推送财务部待办办理并上传发票。',
      notice: '所有人均可发起开票申请：逐人审批，任一人退回则整单退回申请人（可修改后重新提交）；最后一位同意后审批结束，推送至<b>财务部首页待办</b>办理并上传发票（<code>附件/财务/[项目编码]/开票/[当天日期]</code>）。<b>审批全部通过后支持打印与导出 PDF</b>。',
    },
    deposit: {
      page: 'approval_deposit', num: '08', title: '保证金申请', deptTag: '财务部', deptErr: '请选择所在部门',
      desc: '保证金转账申请：项目名称可自定义填写，选择转出账户与收款账户；审批全部通过后推送财务部待办办理并上传回单。',
      notice: '所有人均可发起保证金申请：逐人审批，任一人退回则整单退回申请人（可修改后重新提交）；最后一位同意后审批结束，推送至<b>财务部首页待办</b>办理并上传回单（<code>附件/财务/保证金/[项目名称]/[当天日期]</code>）。<b>审批全部通过后支持打印与导出 PDF</b>。',
    },
    purchase: {
      page: 'approval_purchase', num: '13', title: '采购申请', deptTag: '工程部', deptErr: '请选择申请部门',
      desc: '采购申请：选择项目编码、填写采购内容、申请部门、采购批数与期望交付日期；审批全部通过后推送采购申请人待办：上传收货单（可选）-填写收货时间-点击确认收货。',
      notice: '所有人均可发起采购申请：逐人审批，任一人退回则整单退回申请人（可修改后重新提交）；最后一位同意后审批结束，推送至<b>首页工程部该笔采购申请人待办</b>：该笔采购需办理“上传收货单（可选）-填写收货时间-点击确认收货”（收货单存放 <code>附件/采购/[项目编码]/[采购内容]/收货单/[当天日期]</code>）。<b>审批全部通过后支持打印与导出 PDF</b>。',
    },
  };

  const STATUS_CLS = { pending: 'blue', rejected: 'red', processing: 'gold', done: 'green' };
  const STATUS_TEXT = { pending: '审批中', rejected: '已退回', processing: '待办理', done: '已完成' };
  const STAGE_LABEL = { apply: '申请附件', receipt: '回单', invoice: '发票', delivery: '收货单' };
  const MAX_STEPS = 10;

  const S = {
    kind: '',
    meta: null,
    projects: [],
    seq: 0,
    items: [],
    filter: { scope: 'all', status: '', q: '' },
  };

  function resetFilter() { S.filter = { scope: 'all', status: '', q: '' }; }

  function statusBadge(status, label) {
    return `<span class="badge ${STATUS_CLS[status] || 'neutral'}">${esc(label || STATUS_TEXT[status] || status || '—')}</span>`;
  }

  function projectTitle(code, name) {
    const c = (code || '').trim();
    const n = (name || '').trim();
    if (c && n && n.indexOf(c) !== 0) return `${c} ${n}`;
    return n || c;
  }

  function fmtSize(n) {
    n = Number(n || 0);
    if (n >= 1048576) return (n / 1048576).toFixed(2) + ' MB';
    if (n >= 1024) return (n / 1024).toFixed(1) + ' KB';
    return n + ' B';
  }

  // 人民币大写（与后端保持一致，仅用于表单实时预览）
  function rmbUpper(num) {
    let n = Number(num);
    if (!isFinite(n)) return '';
    if (Math.abs(n) < 0.005) return '零元整';
    const neg = n < 0;
    n = Math.abs(n);
    const digits = '零壹贰叁肆伍陆柒捌玖';
    const units = ['', '拾', '佰', '仟'];
    const big = ['', '万', '亿', '万亿'];
    let intPart = Math.floor(n + 1e-9);
    let cents = Math.round((n - intPart) * 100);
    if (cents >= 100) { intPart += 1; cents -= 100; }
    function groupToUpper(g) {
      let s = '';
      let zero = false;
      let started = false;
      for (let i = 3; i >= 0; i--) {
        const p = Math.pow(10, i);
        const d = Math.floor(g / p) % 10;
        if (d === 0) { if (started) zero = true; }
        else {
          if (zero) { s += '零'; zero = false; }
          s += digits[d] + units[i];
          started = true;
        }
      }
      return s;
    }
    let intStr = '';
    if (intPart > 0) {
      const groups = [];
      let x = intPart;
      while (x > 0) { groups.push(x % 10000); x = Math.floor(x / 10000); }
      let needZero = false;
      for (let gi = groups.length - 1; gi >= 0; gi--) {
        const g = groups[gi];
        if (g === 0) { if (intStr) needZero = true; continue; }
        if (intStr && (needZero || g < 1000)) intStr += '零';
        intStr += groupToUpper(g) + big[gi];
        needZero = false;
      }
      intStr += '元';
    }
    const jiao = Math.floor(cents / 10);
    const fen = cents % 10;
    let decStr = '';
    if (cents === 0) decStr = intStr ? '整' : '零元整';
    else if (jiao > 0 && fen > 0) decStr = digits[jiao] + '角' + digits[fen] + '分';
    else if (jiao > 0) decStr = digits[jiao] + '角整';
    else decStr = (intStr ? '零' : '') + digits[fen] + '分';
    return (neg ? '负' : '') + intStr + decStr;
  }

  // ============================================================ 页面：列表
  function listParams() {
    return {
      company_id: App.state.companyId, kind: S.kind,
      scope: S.filter.scope === 'all' ? '' : S.filter.scope,
      status: S.filter.status, q: S.filter.q,
    };
  }

  async function renderPage(container, kind) {
    S.kind = kind;
    const my = ++S.seq;
    container.innerHTML = loadingHtml('正在加载审批列表…');
    const pend = (App.pendingApproval && App.pendingApproval.kind === kind) ? App.pendingApproval : null;
    if (pend) App.pendingApproval = null;
    let meta, list, projs;
    try {
      const r = await Promise.all([
        api('/api/approvals/meta'),
        api('/api/approvals' + qs(listParams())),
        api('/api/projects' + qs({ company_id: App.state.companyId })),
      ]);
      meta = r[0]; list = r[1]; projs = r[2];
    } catch (e) {
      if (my === S.seq) App.renderError(container, e);
      return;
    }
    if (my !== S.seq) return;
    S.meta = meta || {};
    S.projects = (projs && projs.projects) || [];
    S.items = (list && list.items) || [];
    if (!container.isConnected) return;
    paintPage(container);
    if (pend) openDetail(container, pend.id);
  }

  async function reloadPage(container) {
    const my = ++S.seq;
    try {
      const list = await api('/api/approvals' + qs(listParams()));
      if (my !== S.seq) return;
      S.items = (list && list.items) || [];
    } catch (e) {
      if (my === S.seq) toast(e.message || '加载失败', 'err');
      return;
    }
    if (container && container.isConnected) paintPage(container);
  }

  function exportExcel() {
    const p = listParams();
    const url = '/api/export/approvals' + qs({ company_id: p.company_id, kind: p.kind, scope: p.scope, status: p.status, q: p.q });
    App.download(url).catch((e) => toast(e.message || '导出失败', 'err'));
  }

  function paintPage(container) {
    const kind = S.kind;
    const cfg = KIND_CFG[kind];
    const meta = S.meta || {};
    const items = S.items || [];
    const f = S.filter;
    const pg = paginate('ap-' + kind, items);

    const head =
      `<div class="page-head">` +
      `<div><div class="page-title"><span class="num-tag">${esc(cfg.deptTag)}${cfg.num ? ' ' + esc(cfg.num) : ''}</span>${esc(cfg.title)}</div>` +
      `<div class="page-desc">${esc(cfg.desc)}</div></div>` +
      `<div class="page-actions">` +
      `<button class="btn soft" type="button" data-act="refresh">${ico('refresh')}刷新</button>` +
      (meta.is_admin ? `<button class="btn soft" type="button" data-act="workflow">${ico('sliders')}审批流程设置</button>` : '') +
      `<button class="btn gold" type="button" data-act="export">${ico('download')}导出 Excel</button>` +
      `<button class="btn primary" type="button" data-act="new">${ico('plus')}新建${esc(cfg.title)}</button>` +
      `</div></div>`;
    const notice = noticeHtml('info', cfg.notice);
    const scopes = [['all', '全部'], ['mine', '我的申请'], ['todo', '待我审批'], ['handling', '待办理']];
    const tabs =
      `<div class="tabs" data-tabs>` +
      scopes.map(([k, l]) => `<button class="tab${f.scope === k ? ' active' : ''}" type="button" data-scope="${k}">${l}</button>`).join('') +
      `<span class="tab-right small muted">共 ${items.length} 条</span>` +
      `</div>`;
    const statuses = meta.statuses || [];
    const toolbar =
      `<div class="toolbar">` +
      `<div class="field"><label>状态</label><select class="select" data-f="status" style="width:130px"><option value="">全部状态</option>` +
      statuses.map((s) => `<option value="${esc(s.key)}" ${f.status === s.key ? 'selected' : ''}>${esc(s.label)}</option>`).join('') +
      `</select></div>` +
      `<div class="field grow"><label>关键字</label><input class="input" data-f="q" value="${esc(f.q)}" placeholder="审批编号 / 项目 / 申请人 / 部门 / 摘要，模糊查询" maxlength="60" autocomplete="off"></div>` +
      `<button class="btn soft" type="button" data-act="query">${ico('search')}查询</button>` +
      `<button class="btn ghost" type="button" data-act="reset">重置</button>` +
      `<span class="spacer"></span><span class="small muted">当前显示 ${pg.total} 条</span>` +
      `</div>`;

    let tableHtml;
    if (!items.length) {
      const hasFilter = !!(f.status || f.q || f.scope !== 'all');
      tableHtml = emptyHtml(
        hasFilter ? '没有符合条件的申请' : `还没有${cfg.title}`,
        hasFilter ? '可切换标签、更换状态或重置查询条件后再试。' : `点击右上角「新建${cfg.title}」发起第一笔申请。`,
        hasFilter ? '' : `<button class="btn primary" type="button" data-act="new">${ico('plus')}新建${esc(cfg.title)}</button>`,
        'stamp'
      );
    } else {
      tableHtml =
        `<div class="table-wrap"><table class="tbl"><thead><tr>` +
        `<th class="w-idx">序号</th><th>审批编号</th><th>项目名称</th><th>摘要</th><th class="num">金额（元）</th>` +
        `<th>申请人</th><th>部门</th><th>状态</th><th>当前节点 / 办理人</th><th>申请时间</th><th class="right">操作</th>` +
        `</tr></thead><tbody>` +
        pg.rows.map((it, i) => {
          const title = it.project_name || it.title || '—';
          const p = it.permissions || {};
          return (
            `<tr data-id="${it.id}" class="clickable">` +
            `<td class="num dim">${pg.start + i + 1}</td>` +
            `<td class="mono">${esc(it.no)}</td>` +
            `<td class="wrap"><div class="strong" style="font-weight:600">${esc(title)}</div>${it.project_code ? `<div class="sub-line">${esc(it.project_code)}</div>` : ''}</td>` +
            `<td class="wrap"><div class="cell-2line" title="${esc(it.summary || '')}">${esc(it.summary || '—')}</div></td>` +
            `<td class="num">${it.amount ? esc(it.amount_text) : '—'}</td>` +
            `<td class="nowrap">${esc(it.applicant_name || '—')}</td>` +
            `<td class="nowrap">${esc(it.dept || '—')}</td>` +
            `<td>${statusBadge(it.status, it.status_label)}</td>` +
            `<td class="small">${esc(it.current_approver || '—')}</td>` +
            `<td class="small muted nowrap">${esc((it.created_at || '').slice(0, 16))}</td>` +
            `<td class="ops">` +
            `<button class="btn link" type="button" data-open="${it.id}">${p.can_approve ? '审批' : '查看'}</button>` +
            (p.can_print ? `<button class="btn link" type="button" data-print="${it.id}">打印</button>` : '') +
            `</td></tr>`
          );
        }).join('') +
        `</tbody></table></div>` + pagerHtml(pg);
    }

    container.innerHTML = head + notice + tabs + toolbar + `<div class="card">${tableHtml}</div>`;

    container.querySelector('[data-act="refresh"]').addEventListener('click', () => renderPage(container, kind));
    const wfBtn = container.querySelector('[data-act="workflow"]');
    if (wfBtn) wfBtn.addEventListener('click', () => openWorkflowModal());
    container.querySelector('[data-act="export"]').addEventListener('click', exportExcel);
    container.querySelectorAll('[data-act="new"]').forEach((b) => b.addEventListener('click', () => openApplyForm(container, kind, null)));

    container.querySelectorAll('[data-scope]').forEach((b) => b.addEventListener('click', () => {
      if (S.filter.scope === b.dataset.scope) return;
      S.filter.scope = b.dataset.scope;
      pagerReset('ap-' + kind);
      reloadPage(container);
    }));
    const stSel = container.querySelector('[data-f="status"]');
    if (stSel) stSel.addEventListener('change', () => {
      S.filter.status = stSel.value;
      pagerReset('ap-' + kind);
      reloadPage(container);
    });
    const qInput = container.querySelector('[data-f="q"]');
    if (qInput) qInput.addEventListener('keydown', (e) => {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      S.filter.q = qInput.value.trim();
      pagerReset('ap-' + kind);
      reloadPage(container);
    });
    container.querySelector('[data-act="query"]').addEventListener('click', () => {
      const qi = container.querySelector('[data-f="q"]');
      const si = container.querySelector('[data-f="status"]');
      S.filter.q = qi ? qi.value.trim() : '';
      S.filter.status = si ? si.value : '';
      pagerReset('ap-' + kind);
      reloadPage(container);
    });
    container.querySelector('[data-act="reset"]').addEventListener('click', () => {
      S.filter = { scope: S.filter.scope, status: '', q: '' };
      pagerReset('ap-' + kind);
      reloadPage(container);
    });
    container.querySelectorAll('[data-open]').forEach((b) => b.addEventListener('click', (e) => {
      e.stopPropagation();
      openDetail(container, Number(b.dataset.open));
    }));
    container.querySelectorAll('[data-print]').forEach((b) => b.addEventListener('click', (e) => {
      e.stopPropagation();
      window.open('/api/approvals/' + b.dataset.print + '/pdf', '_blank', 'noopener');
    }));
    container.querySelectorAll('tbody tr[data-id]').forEach((tr) => tr.addEventListener('click', () => {
      openDetail(container, Number(tr.dataset.id));
    }));
    bindPager(container, 'ap-' + kind, () => paintPage(container));
  }

  // ============================================================ 附件预览 / 下载
  function openFilePreview(f) {
    const body = f.is_image
      ? `<div class="att-preview img"><img src="${esc(f.view_url)}" alt=""></div>`
      : `<div class="att-preview pdf"><iframe src="${esc(f.view_url)}" title="${esc(f.name)}"></iframe></div>`;
    const m = openModal({
      title: esc(f.name), size: 'xl', html: body,
      foot: `<button class="btn soft" type="button" data-dl>${ico('download')}下载</button><button class="btn" type="button" data-close>关闭</button>`,
    });
    m.foot.querySelector('[data-dl]').addEventListener('click', () => {
      App.download(f.download_url).catch((e) => toast(e.message || '下载失败', 'err'));
    });
  }

  function fileRowHtml(f, canDel) {
    const thumb = f.is_image
      ? `<span class="att-thumb"><img src="${esc(f.view_url)}" alt=""></span>`
      : `<span class="att-thumb${f.is_pdf ? ' pdf' : ''}">${ico('file')}</span>`;
    return (
      `<div class="att-row" data-file="${f.id}">` + thumb +
      `<div class="att-info"><div class="att-name" title="${esc(f.name)}">${esc(f.name)}</div>` +
      `<div class="att-meta">${esc(f.size_label || fmtSize(f.size))} · ${esc(f.uploaded_by || '')}${f.uploaded_at ? ' · ' + esc((f.uploaded_at || '').slice(0, 16)) : ''}</div></div>` +
      `<div class="att-ops">` +
      (f.is_image || f.is_pdf ? `<button class="btn xs soft" type="button" data-file-view="${f.id}">${ico('eye')}预览</button>` : '') +
      `<button class="btn xs soft" type="button" data-file-dl="${f.id}">${ico('download')}下载</button>` +
      (canDel ? `<button class="btn xs danger" type="button" data-file-del="${f.id}">${ico('trash')}删除</button>` : '') +
      `</div></div>`
    );
  }

  // ============================================================ 审批流程步骤编辑器
  function userLabel(u) {
    const extra = [u.title, (u.departments || []).join('/')].filter(Boolean).join(' · ');
    return u.username + (u.role === 'admin' ? '（管理员）' : '') + (extra ? ' · ' + extra : '');
  }
  function userOptionList(selectedId, users) {
    return users.map((u) => `<option value="${u.id}" ${Number(selectedId) === Number(u.id) ? 'selected' : ''}>${esc(userLabel(u))}</option>`).join('');
  }
  function stepRowHtml(step, users) {
    return (
      `<div class="ap-step-row" data-step-row>` +
      `<input class="input" data-step-node placeholder="审批节点名称（如 副总审批）" maxlength="30" value="${esc(step.node_name || '')}">` +
      `<select class="select" data-step-user>${userOptionList(step.approver_id, users)}</select>` +
      `<button class="btn xs ghost" type="button" data-step-del title="移除该审批人" aria-label="移除该审批人">${ico('trash')}</button>` +
      `</div>`
    );
  }
  function stepsEditorHtml(steps, users) {
    return (
      `<div class="ap-steps-editor" data-steps-editor>` +
      `<div class="ap-steps-list" data-steps-list>${(steps || []).map((s) => stepRowHtml(s, users || [])).join('')}</div>` +
      `<div class="row mt-8"><button class="btn soft sm" type="button" data-step-add>${ico('plus')}添加审批人</button>` +
      `<span class="small muted">按顺序逐人审批，最多 ${MAX_STEPS} 级；任一人退回则整单退回申请人</span></div>` +
      `</div>`
    );
  }
  function mountStepsEditor(root) {
    const editor = root && root.matches && root.matches('[data-steps-editor]') ? root : (root ? root.querySelector('[data-steps-editor]') : null);
    if (!editor) return null;
    const list = editor.querySelector('[data-steps-list]');
    const users = (S.meta && S.meta.users) || [];
    const firstAdmin = users.find((u) => u.role === 'admin') || users[0] || {};
    function bindDel(row) {
      const b = row.querySelector('[data-step-del]');
      if (b) b.addEventListener('click', () => row.remove());
    }
    list.querySelectorAll('[data-step-row]').forEach(bindDel);
    const addBtn = editor.querySelector('[data-step-add]');
    if (addBtn) addBtn.addEventListener('click', () => {
      if (list.querySelectorAll('[data-step-row]').length >= MAX_STEPS) { toast(`审批步骤最多 ${MAX_STEPS} 级`, 'warn'); return; }
      const tmp = document.createElement('div');
      tmp.innerHTML = stepRowHtml({ node_name: '', approver_id: firstAdmin.id }, users);
      const row = tmp.firstElementChild;
      list.appendChild(row);
      bindDel(row);
    });
    return {
      read() {
        return Array.from(list.querySelectorAll('[data-step-row]')).map((row) => ({
          node_name: (row.querySelector('[data-step-node]').value || '').trim(),
          approver_id: Number(row.querySelector('[data-step-user]').value || 0),
        }));
      },
      set(steps) {
        list.innerHTML = (steps || []).map((s) => stepRowHtml(s, users)).join('');
        list.querySelectorAll('[data-step-row]').forEach(bindDel);
      },
    };
  }

  // ============================================================ 管理员：审批流程设置
  async function openWorkflowModal() {
    let data;
    try { data = await api('/api/approval-workflows'); } catch (e) { toast(e.message || '读取审批流程设置失败', 'err'); return; }
    const users = data.users || [];
    const kinds = data.kinds || [];
    const draft = {};
    kinds.forEach((k) => {
      const arr = (data.workflows && data.workflows[k.kind]) || [];
      draft[k.kind] = arr.map((s) => ({ node_name: s.node_name, approver_id: s.approver_id }));
    });
    let curKind = kinds[0] ? kinds[0].kind : 'payment';
    const m = openModal({
      title: '审批流程设置（仅管理员）', size: 'lg',
      html:
        `<div class="notice info">${ico('info')}<div>为各类型申请设置默认审批流程：所有人发起申请时按此流程<b>逐人审批</b>，同意后流转至下一位，任一人退回则整单退回申请人；最后一位同意后审批结束并推送办理待办。管理员发起时还可单独调整本单审批人，审批中的申请也可调整后续审批人。</div></div>` +
        `<div class="tabs" data-wf-tabs>${kinds.map((k) => `<button class="tab${k.kind === curKind ? ' active' : ''}" type="button" data-wf-kind="${esc(k.kind)}">${esc(k.label)}</button>`).join('')}</div>` +
        `<div data-wf-editor></div>` +
        `<div class="hint" style="margin-top:8px">审批节点名称会出现在审批流程与打印的审批单中（如「副总审批」「总经理审批」「财务负责人」）。</div>`,
      foot:
        `<button class="btn" type="button" data-close>关闭</button>` +
        `<button class="btn primary" type="button" data-wf-save>保存当前类型的审批流程</button>`,
    });
    let ed = null;
    function mount() {
      const box = m.el.querySelector('[data-wf-editor]');
      if (!box) return;
      box.innerHTML = stepsEditorHtml(draft[curKind] || [], users);
      ed = mountStepsEditor(box);
    }
    function stash() { if (ed) draft[curKind] = ed.read(); }
    mount();
    m.el.querySelectorAll('[data-wf-kind]').forEach((b) => b.addEventListener('click', () => {
      if (b.dataset.wfKind === curKind) return;
      stash();
      curKind = b.dataset.wfKind;
      m.el.querySelectorAll('[data-wf-kind]').forEach((x) => x.classList.toggle('active', x === b));
      mount();
    }));
    const saveBtn = m.foot.querySelector('[data-wf-save]');
    saveBtn.addEventListener('click', async () => {
      stash();
      const steps = draft[curKind] || [];
      if (!steps.length) { toast('请至少配置一位审批人', 'warn'); return; }
      saveBtn.disabled = true;
      try {
        const r = await api('/api/approval-workflows/' + curKind, { method: 'PUT', body: { steps } });
        draft[curKind] = (r.steps || steps).map((s) => ({ node_name: s.node_name, approver_id: s.approver_id }));
        if (S.meta && S.meta.workflows) S.meta.workflows[curKind] = r.steps || steps;
        const label = ((kinds.find((k) => k.kind === curKind) || {}).label) || curKind;
        toast(`${label}默认审批流程已保存`, 'ok');
        mount();
      } catch (e) {
        toast(e.message || '保存失败', 'err');
      } finally {
        saveBtn.disabled = false;
      }
    });
  }

  // ============================================================ 发起 / 修改申请表单
  function projectSelectHtml(v) {
    const list = (S.projects || []).slice().sort((a, b) => App.compareProjectCodes(a.code, b.code));
    const sel = v.project_code || '';
    if (sel && !list.some((p) => p.code === sel)) list.unshift({ code: sel, name: v.project_name || '' });
    return (
      `<option value="">请选择项目编码（可输入项目编码或名称模糊搜索）</option>` +
      list.map((p) => `<option value="${esc(p.code)}" data-name="${esc(p.name || '')}" ${p.code === sel ? 'selected' : ''}>${esc(p.code)} · ${esc(p.name || '')}</option>`).join('')
    );
  }

  function invTypeOptions(cur) {
    const list = ['专票', '普票', '电子专票', '电子普票'];
    if (cur && list.indexOf(cur) < 0) list.push(cur);
    return list.map((x) => `<option value="${esc(x)}" ${x === cur ? 'selected' : ''}>${esc(x)}</option>`).join('');
  }
  function taxRateOptions(cur) {
    const list = ['13%', '9%', '6%', '5%', '3%', '1%', '0%', '免税'];
    if (cur && list.indexOf(cur) < 0) list.push(cur);
    return list.map((x) => `<option value="${esc(x)}" ${x === cur ? 'selected' : ''}>${esc(x)}</option>`).join('');
  }

  function formCoreHtml(kind, v) {
    const meta = S.meta || {};
    const me = meta.current_user || {};
    const isAdmin = !!meta.is_admin;
    const accounts = App.state.accounts || [];
    const defDept = v.dept || (me.departments && me.departments[0]) || '';
    const deptField =
      `<div class="field"><label class="req">${kind === 'purchase' ? '申请部门' : '所在部门'}</label>` +
      `<select class="select" name="dept"><option value="">请选择部门</option>` +
      (meta.departments || []).map((dp) => `<option value="${esc(dp)}" ${dp === defDept ? 'selected' : ''}>${esc(dp)}</option>`).join('') +
      `</select></div>`;
    const accField = (label) =>
      `<div class="field"><label class="req">${label}</label><select class="select" name="account_id"><option value="">请选择账户</option>` +
      accounts.map((a) => `<option value="${a.id}" ${Number(v.account_id) === Number(a.id) ? 'selected' : ''}>${esc(a.label || a.account_name || a.bank_name || '')}</option>`).join('') +
      `</select></div>`;
    let amountLabel = '付款金额（元）';
    if (kind === 'invoice') amountLabel = '开票金额（元）';
    else if (kind === 'deposit') amountLabel = '保证金金额（元）';
    const amountField =
      `<div class="field"><label class="req">${amountLabel}</label><input class="input" type="number" step="0.01" min="0" name="amount" value="${v.amount !== undefined && v.amount !== null && v.amount !== '' ? esc(v.amount) : ''}" placeholder="0.00" autocomplete="off"><div class="hint" data-upper>大写：—</div></div>`;
    const projectCombo =
      `<div class="field span-2"><label class="req">项目编码 - 项目名称</label>` +
      `<select class="select" name="project_code" data-combo data-combo-tip="输入项目编码或名称模糊搜索，可用鼠标滚轮切换">${projectSelectHtml(v)}</select>` +
      `<div class="hint">项目名称随项目编码库自动带出${kind === 'purchase' ? '；采购附件保存至 附件/采购/[项目编码]/[采购内容]' : ''}</div></div>` +
      `<input type="hidden" name="project_name" value="${esc(v.project_name || '')}">`;

    if (kind === 'payment') {
      return (
        `<div class="form-section">项目与付款信息</div><div class="form-grid">` +
        projectCombo + deptField +
        `<div class="field span-2"><label class="req">付款详细事由</label><textarea class="textarea" name="reason" maxlength="1000" placeholder="请填写付款详细事由">${esc(v.reason || '')}</textarea></div>` +
        amountField +
        `<div class="field"><label class="req">付款时间</label><input class="input" type="date" name="pay_date" value="${esc(v.pay_date || App.todayStr())}"></div>` +
        accField('付款账户') +
        `</div>`
      );
    }
    if (kind === 'invoice') {
      return (
        `<div class="form-section">项目与开票信息</div><div class="form-grid">` +
        projectCombo + deptField + amountField +
        `<div class="field"><label class="req">发票类型</label><select class="select" name="invoice_type">${invTypeOptions(v.invoice_type)}</select><div class="hint">与税率组合显示，如 13%专票</div></div>` +
        `<div class="field"><label class="req">税率</label><select class="select" name="tax_rate">${taxRateOptions(v.tax_rate)}</select></div>` +
        `<div class="field span-2"><label class="req">销售方抬头名称</label><input class="input" name="seller" list="ap-seller-list" value="${esc(v.seller || '')}" maxlength="160" placeholder="可选择公司名称，也可自定义填写"><datalist id="ap-seller-list">${(App.state.companies || []).map((c) => `<option value="${esc(c.name)}"></option>`).join('')}</datalist></div>` +
        `<div class="field"><label class="req">购方抬头名称</label><input class="input" name="buyer" value="${esc(v.buyer || '')}" maxlength="160" placeholder="购买方公司全称"></div>` +
        `<div class="field"><label class="req">购方税号</label><input class="input" name="buyer_tax_no" value="${esc(v.buyer_tax_no || '')}" maxlength="40" placeholder="统一社会信用代码 / 纳税人识别号"></div>` +
        `<div class="field"><label>购方地址电话（选填）</label><input class="input" name="buyer_addr_tel" value="${esc(v.buyer_addr_tel || '')}" maxlength="200"></div>` +
        `<div class="field"><label>购方开户行及账号（选填）</label><input class="input" name="buyer_bank_acc" value="${esc(v.buyer_bank_acc || '')}" maxlength="160"></div>` +
        `<div class="field span-2"><label>发票备注内容</label><textarea class="textarea" name="invoice_remark" maxlength="1000" placeholder="选填，如项目名称、规格型号等">${esc(v.invoice_remark || '')}</textarea></div>` +
        `</div>`
      );
    }
    if (kind === 'deposit') {
      return (
        `<div class="form-section">项目与保证金信息</div><div class="form-grid">` +
        `<div class="field span-2"><label class="req">项目名称</label><input class="input" name="project_name" value="${esc(v.project_name || '')}" maxlength="200" placeholder="可自定义填写项目名称，不要求在项目编码库中"><div class="hint">保证金申请可不选项目编码，直接填写项目名称</div></div>` +
        deptField + amountField +
        `<div class="field"><label class="req">转账日期</label><input class="input" type="date" name="pay_date" value="${esc(v.pay_date || App.todayStr())}"></div>` +
        accField('转出账户') +
        `</div>`
      );
    }
    // purchase
    return (
      `<div class="form-section">项目与采购信息</div><div class="form-grid">` +
      projectCombo + deptField +
      `<div class="field span-2"><label class="req">采购内容</label><input class="input" name="content" value="${esc(v.content || '')}" maxlength="200" placeholder="如 管材第2次采购（钢管）"></div>` +
      `<div class="field"><label class="req">申请采购批数</label><input class="input" type="number" step="1" min="1" name="batches" value="${v.batches !== undefined && v.batches !== null && v.batches !== '' ? esc(v.batches) : '1'}"></div>` +
      `<div class="field"><label class="req">期望交付日期</label><input class="input" type="date" name="expect_date" value="${esc(v.expect_date || '')}"></div>` +
      `</div>`
    );
  }

  function payeeSectionHtml(kind, v) {
    const word = kind === 'deposit' ? '收款账户' : '收款单位';
    return (
      `<div class="form-section">${word}</div><div class="form-grid">` +
      `<div class="field span-2 ap-payee-field"><label class="req">${word}账户名称</label>` +
      `<input class="input" name="payee_name" value="${esc(v.payee_name || '')}" maxlength="120" placeholder="输入名称 / 账号 / 银行可模糊匹配已保存记录，也可直接填写" autocomplete="off">` +
      `<div class="ap-sug" data-sug hidden></div>` +
      `<div class="hint">保存过的收款${kind === 'deposit' ? '账户' : '单位'}会自动匹配带出银行、账号、所在地及支行，可再手动修改</div></div>` +
      `<div class="field"><label class="req">开户银行</label><input class="input" name="payee_bank" value="${esc(v.payee_bank || '')}" maxlength="120" placeholder="如 中国工商银行"></div>` +
      `<div class="field"><label class="req">银行账号</label><input class="input" name="payee_account_no" value="${esc(v.payee_account_no || '')}" maxlength="60" placeholder="收款账号" autocomplete="off"></div>` +
      `<div class="field"><label>开户行所在地</label><input class="input" name="payee_bank_city" value="${esc(v.payee_bank_city || '')}" maxlength="60" placeholder="如 安徽省合肥市（选填）"></div>` +
      `<div class="field"><label>开户支行</label><input class="input" name="payee_branch" value="${esc(v.payee_branch || '')}" maxlength="120" placeholder="如 中国工商银行合肥市四牌楼支行（选填）"></div>` +
      `</div>`
    );
  }

  function remarkSectionHtml(kind, v) {
    if (kind !== 'payment' && kind !== 'deposit') return '';
    return (
      `<div class="form-section">${kind === 'payment' ? '付款备注' : '备注'}</div>` +
      `<div class="form-grid"><div class="field span-2"><textarea class="textarea" name="remark" maxlength="500" placeholder="选填，可留空">${esc(v.remark || '')}</textarea></div></div>`
    );
  }

  function formAttachSectionHtml(kind, existing) {
    const folder = kind === 'payment' ? '附件/财务/[项目编码]/付款' : '附件/采购/[项目编码]/[采购内容]';
    const files = (existing && existing.files && existing.files.apply) || [];
    return (
      `<div class="form-section">申请附件</div>` +
      (files.length
        ? `<div class="ap-files">${files.map((f) => fileRowHtml(f, false)).join('')}</div>` +
          `<div class="hint" style="margin:6px 0 8px">以上为已上传的申请附件；如需删除请到申请详情中操作。</div>`
        : '') +
      `<div data-dropzone-wrap>` +
      dropZoneHtml('点击选择申请附件，或将文件拖到此处（支持所有格式）', `单个文件 ≤ 80MB，可多选；提交申请后自动保存至 ${folder}`, true, '') +
      `</div><div class="ap-pending" data-pending-files></div>`
    );
  }

  function formStepsSectionHtml(kind, existing) {
    const wf = (S.meta && S.meta.workflows && S.meta.workflows[kind]) || [];
    const steps = existing && existing.steps
      ? existing.steps.map((s) => ({ node_name: s.node_name, approver_id: s.approver_id }))
      : wf;
    return (
      `<div class="form-section">审批流程（管理员可调整本单审批人）</div>` +
      stepsEditorHtml(steps, (S.meta && S.meta.users) || []) +
      `<div class="hint" style="margin-top:6px">默认为「审批流程设置」中的流程；可按需增删本单审批人与节点名称。全部移除时按默认流程提交。</div>`
    );
  }

  function bindUpper(root) {
    const amt = root.querySelector('[name="amount"]');
    const out = root.querySelector('[data-upper]');
    if (!amt || !out) return;
    const upd = () => {
      const n = Number(amt.value);
      out.textContent = n > 0 ? `大写：${rmbUpper(n)}` : '大写：—';
    };
    amt.addEventListener('input', upd);
    upd();
  }

  function bindPayeeLookup(root) {
    const input = root.querySelector('[name="payee_name"]');
    const sug = root.querySelector('[data-sug]');
    if (!input || !sug) return;
    let rows = [];
    let timer = null;
    let seq = 0;
    const hide = () => { sug.hidden = true; };
    const render = (list) => {
      rows = list;
      if (!list.length) { sug.hidden = true; return; }
      sug.innerHTML = list.map((r, i) => (
        `<button type="button" class="ap-sug-item" data-idx="${i}">` +
        `<span class="ap-sug-name">${esc(r.name || '（未填写名称）')}</span>` +
        `<span class="ap-sug-meta">${esc([r.bank, r.account_no, r.bank_city, r.branch].filter(Boolean).join(' · '))}</span>` +
        `</button>`
      )).join('');
      sug.hidden = false;
    };
    const search = async () => {
      const my = ++seq;
      try {
        const r = await api('/api/payees' + qs({ q: input.value.trim() }));
        if (my !== seq) return;
        render(r.payees || []);
      } catch (e) { /* 忽略匹配失败，可继续手动填写 */ }
    };
    input.addEventListener('input', () => {
      clearTimeout(timer);
      timer = setTimeout(search, 220);
    });
    input.addEventListener('focus', () => { if (input.value.trim() === '') search(); });
    input.addEventListener('blur', () => { setTimeout(hide, 180); });
    sug.addEventListener('mousedown', (e) => {
      const btn = e.target.closest ? e.target.closest('[data-idx]') : null;
      if (!btn) return;
      e.preventDefault();
      const r = rows[Number(btn.dataset.idx)];
      if (!r) return;
      const set = (name, val) => {
        const el = root.querySelector(`[name="${name}"]`);
        if (el) el.value = val || '';
      };
      input.value = r.name || '';
      set('payee_bank', r.bank);
      set('payee_account_no', r.account_no);
      set('payee_bank_city', r.bank_city);
      set('payee_branch', r.branch);
      hide();
    });
  }

  function collectForm(el, kind) {
    const g = (n) => fieldVal(el, n);
    const out = { dept: g('dept') };
    if (kind === 'deposit') {
      out.project_name = g('project_name');
    } else {
      out.project_code = g('project_code');
      out.project_name = g('project_name');
    }
    if (kind === 'payment') {
      out.amount = g('amount');
      out.account_id = Number(g('account_id') || 0);
      out.reason = g('reason');
      out.pay_date = g('pay_date');
      out.remark = g('remark');
      out.payee_name = g('payee_name');
      out.payee_bank = g('payee_bank');
      out.payee_account_no = g('payee_account_no');
      out.payee_bank_city = g('payee_bank_city');
      out.payee_branch = g('payee_branch');
    } else if (kind === 'invoice') {
      out.amount = g('amount');
      out.invoice_type = g('invoice_type');
      out.tax_rate = g('tax_rate');
      out.seller = g('seller');
      out.buyer = g('buyer');
      out.buyer_tax_no = g('buyer_tax_no');
      out.buyer_addr_tel = g('buyer_addr_tel');
      out.buyer_bank_acc = g('buyer_bank_acc');
      out.invoice_remark = g('invoice_remark');
    } else if (kind === 'deposit') {
      out.amount = g('amount');
      out.pay_date = g('pay_date');
      out.account_id = Number(g('account_id') || 0);
      out.remark = g('remark');
      out.payee_name = g('payee_name');
      out.payee_bank = g('payee_bank');
      out.payee_account_no = g('payee_account_no');
      out.payee_bank_city = g('payee_bank_city');
      out.payee_branch = g('payee_branch');
    } else if (kind === 'purchase') {
      out.content = g('content');
      out.batches = g('batches');
      out.expect_date = g('expect_date');
    }
    return out;
  }

  function paintPending(root, files) {
    const box = root.querySelector('[data-pending-files]');
    if (!box) return;
    if (!files.length) {
      box.innerHTML = `<div class="ap-files-empty">尚未选择附件</div>`;
      return;
    }
    box.innerHTML = files.map((f, i) => (
      `<div class="att-row" data-pending="${i}"><span class="att-thumb">${ico('file')}</span>` +
      `<div class="att-info"><div class="att-name">${esc(f.name)}</div><div class="att-meta">${esc(fmtSize(f.size))} · 提交申请后自动上传</div></div>` +
      `<div class="att-ops"><button class="btn xs danger" type="button" data-pending-del="${i}">${ico('trash')}移除</button></div></div>`
    )).join('');
    box.querySelectorAll('[data-pending-del]').forEach((b) => b.addEventListener('click', () => {
      files.splice(Number(b.dataset.pendingDel), 1);
      paintPending(root, files);
    }));
  }

  async function uploadFilesFor(aid, files, stage) {
    if (!files || !files.length) return 0;
    const fd = new FormData();
    fd.append('stage', stage || 'apply');
    files.forEach((f) => fd.append('files', f, f.name));
    const r = await api('/api/approvals/' + aid + '/files', { method: 'POST', form: fd });
    return r.count || 0;
  }

  function openApplyForm(container, kind, existing, after) {
    const cfg = KIND_CFG[kind];
    const isEdit = !!existing;
    const meta = S.meta || {};
    const isAdmin = !!meta.is_admin;
    const d = (existing && existing.data) || {};
    const v = isEdit
      ? Object.assign({
          project_code: existing.project_code || '',
          project_name: existing.project_name || '',
          dept: existing.dept || '',
          amount: existing.amount !== undefined && existing.amount !== null ? existing.amount : '',
          account_id: existing.account_id || '',
          payee_name: (existing.payee && existing.payee.name) || '',
          payee_bank: (existing.payee && existing.payee.bank) || '',
          payee_account_no: (existing.payee && existing.payee.account_no) || '',
          payee_bank_city: (existing.payee && existing.payee.bank_city) || '',
          payee_branch: (existing.payee && existing.payee.branch) || '',
        }, d)
      : { pay_date: App.todayStr(), batches: 1 };
    const pendingFiles = [];
    let savedFlag = false;
    let ed = null;
    const m = formModal({
      title: isEdit ? `修改${cfg.title}并重新提交` : `新建${cfg.title}`,
      size: 'lg',
      submitText: isEdit ? '保存并重新提交审批' : '提交审批',
      html:
        noticeHtml('info', isEdit
          ? '修改后重新提交，审批流程将重新从第一位审批人开始；全部同意后推送办理待办。'
          : '提交后进入审批流程：按管理员配置的流程逐人审批，全部同意后推送待办办理；审批全部通过后支持打印与导出 PDF。') +
        `<div class="ap-form" data-ap-form>` +
        formCoreHtml(kind, v) +
        ((kind === 'payment' || kind === 'deposit') ? payeeSectionHtml(kind, v) : '') +
        remarkSectionHtml(kind, v) +
        ((kind === 'payment' || kind === 'purchase') ? formAttachSectionHtml(kind, existing) : '') +
        (isAdmin ? formStepsSectionHtml(kind, existing) : '') +
        `</div>`,
      onSubmit: async (mm) => {
        if (savedFlag) return;
        const payload = collectForm(mm.el, kind);
        if (!payload.dept) throw new Error(cfg.deptErr);
        if (kind === 'deposit') {
          if (!payload.project_name) throw new Error('请填写项目名称');
        } else {
          if (!payload.project_code) throw new Error('请选择项目编码');
          if (!payload.project_name) throw new Error('请填写项目名称');
        }
        if (isAdmin && ed) {
          const steps = ed.read();
          if (steps.length) payload.steps = steps;
        }
        let aid;
        if (isEdit) {
          await api('/api/approvals/' + existing.id, { method: 'PUT', body: payload });
          aid = existing.id;
        } else {
          const r = await api('/api/approvals', { method: 'POST', body: Object.assign({ company_id: App.state.companyId, kind }, payload) });
          aid = r.id;
        }
        savedFlag = true;
        let note = '';
        let noteType = 'ok';
        if (pendingFiles.length) {
          try {
            const n = await uploadFilesFor(aid, pendingFiles.slice(), 'apply');
            note = `，已上传 ${n} 个附件`;
          } catch (e) {
            note = `；附件上传失败：${e.message}（可在申请详情中重新上传）`;
            noteType = 'warn';
          }
          pendingFiles.length = 0;
        }
        toast((isEdit ? '申请已修改并重新提交审批' : '申请已提交，进入审批流程') + note, noteType);
        if (after) await after(aid);
        else await reloadPage(container);
      },
    });

    if (isAdmin) {
      const edBox = m.el.querySelector('[data-steps-editor]');
      if (edBox) ed = mountStepsEditor(edBox);
    }
    bindUpper(m.el);
    bindPayeeLookup(m.el);
    const projSel = m.el.querySelector('select[name="project_code"]');
    if (projSel) {
      projSel.addEventListener('change', () => {
        const opt = projSel.options[projSel.selectedIndex];
        const nm = m.el.querySelector('input[name="project_name"]');
        if (nm && opt) nm.value = opt.getAttribute('data-name') || '';
      });
    }
    const dzWrap = m.el.querySelector('[data-dropzone-wrap]');
    if (dzWrap) {
      const zone = dzWrap.querySelector('.drop-zone');
      const fileInput = dzWrap.querySelector('input[type="file"]');
      bindDropZone(zone, fileInput, (files) => {
        files.forEach((f) => pendingFiles.push(f));
        fileInput.value = '';
        paintPending(m.el, pendingFiles);
      });
    }
    paintPending(m.el, pendingFiles);
    return m;
  }

  // ============================================================ 详情抽屉
  function folderHint(item, stage) {
    const code = item.project_code || '项目编码';
    const name = item.project_name || '项目名称';
    const content = (item.data && item.data.content) || '采购内容';
    const today = App.todayStr();
    if (item.kind === 'payment') return stage === 'apply' ? `附件/财务/${code}/付款` : `附件/财务/${code}/付款/回单/${today}`;
    if (item.kind === 'invoice') return `附件/财务/${code}/开票/${today}`;
    if (item.kind === 'deposit') return `附件/财务/保证金/${name}/${today}`;
    if (item.kind === 'purchase') return stage === 'apply' ? `附件/采购/${code}/${content}` : `附件/采购/${code}/${content}/收货单/${today}`;
    return '附件';
  }

  function infoHtml(item) {
    const d = item.data || {};
    const rows = [];
    const add = (k, val, opt) => rows.push({ k, v: val === null || val === undefined ? '' : String(val), wide: !!(opt && opt.wide), mono: !!(opt && opt.mono) });
    add('审批编号', item.no, { mono: true });
    add('创建人', item.applicant_name || '');
    add('创建人部门', item.dept || '');
    add('创建时间', item.created_at || '');
    if (item.kind === 'payment') {
      add('项目名称', projectTitle(item.project_code, item.project_name), { wide: true });
      add('付款事由', d.reason || '', { wide: true });
      add('付款金额（元）', `${item.amount_text}（${item.amount_upper}）`, { wide: true });
      add('付款账户', item.account_label || '');
      add('付款时间', d.pay_date || '');
      add('收款账户', (item.payee && item.payee.text) || '', { wide: true });
      add('备注', d.remark || '', { wide: true });
    } else if (item.kind === 'invoice') {
      add('项目名称', projectTitle(item.project_code, item.project_name), { wide: true });
      add('开票金额（元）', `${item.amount_text}（${item.amount_upper}）`, { wide: true });
      add('发票类型', `${d.tax_rate || ''}${d.invoice_type || ''}`);
      add('销售方抬头名称', d.seller || '', { wide: true });
      add('购方抬头名称', d.buyer || '', { wide: true });
      add('购方税号', d.buyer_tax_no || '');
      add('购方地址电话', d.buyer_addr_tel || '', { wide: true });
      add('购方开户行及账号', d.buyer_bank_acc || '', { wide: true });
      add('发票备注内容', d.invoice_remark || '', { wide: true });
    } else if (item.kind === 'deposit') {
      add('项目名称', item.project_name || '', { wide: true });
      add('保证金金额（元）', `${item.amount_text}（${item.amount_upper}）`, { wide: true });
      add('转账日期', d.pay_date || '');
      add('转出账户', item.account_label || '');
      add('收款账户', (item.payee && item.payee.text) || '', { wide: true });
      add('备注', d.remark || '', { wide: true });
    } else if (item.kind === 'purchase') {
      add('项目名称', projectTitle(item.project_code, item.project_name), { wide: true });
      add('项目编码', item.project_code || '');
      add('采购内容', d.content || '', { wide: true });
      add('申请部门', item.dept || '');
      add('申请采购批数', d.batches !== undefined && d.batches !== null ? d.batches : '');
      add('期望交付日期', d.expect_date || '');
      if (item.receipt_date) add('收货时间', item.receipt_date);
    }
    return (
      `<div class="ap-info">` +
      rows.map((r) => (
        `<div class="ap-info-row${r.wide ? ' wide' : ''}">` +
        `<div class="k">${esc(r.k)}</div>` +
        `<div class="v${r.mono ? ' mono' : ''}">${r.v ? esc(r.v) : '<span class="muted">—</span>'}</div>` +
        `</div>`
      )).join('') +
      `</div>`
    );
  }

  function attSectionHtml(item, stage, title, list, canDel, canUpload) {
    const hint = folderHint(item, stage);
    let html = `<div class="mini-title"><span>${esc(title)}${list.length ? `（${list.length}）` : ''}</span><span class="line"></span></div>`;
    if (list.length) {
      html += `<div class="ap-files">` + list.map((f) => fileRowHtml(f, canDel)).join('') + `</div>`;
    } else {
      html += `<div class="ap-files-empty">暂无${esc(STAGE_LABEL[stage] || '附件')}</div>`;
    }
    if (canUpload) {
      const isPurchaseDelivery = item.kind === 'purchase' && stage === 'delivery';
      const stageWord = STAGE_LABEL[stage] || '办理';
      const titleText = stage === 'apply'
        ? '点击选择申请附件，或将文件拖到此处（支持所有格式）'
        : (isPurchaseDelivery
          ? '点击选择收货单（可选），或将文件拖到此处（支持所有格式；上传后请填写收货时间并点击「确认收货」）'
          : `点击选择${stageWord}文件，或将文件拖到此处（支持所有格式，上传后完成办理）`);
      const hintText = stage === 'apply'
        ? `支持所有格式，单个 ≤ 80MB，可多选；保存至 ${hint}`
        : (isPurchaseDelivery
          ? `收货单为可选附件，支持所有格式，单个 ≤ 80MB，可多选；确认收货前可补充或删除；保存至 ${hint}`
          : `支持所有格式，单个 ≤ 80MB，可多选；上传后该申请自动标记为「已完成」；保存至 ${hint}`);
      html += `<div class="ap-upload" data-stage="${esc(stage)}">` + dropZoneHtml(titleText, hintText, true, '') + `</div>`;
    }
    return html;
  }

  function attsHtml(item) {
    const meta = S.meta || {};
    const me = meta.current_user || {};
    const isAdmin = !!meta.is_admin;
    const files = item.files || {};
    const h = item.handle || {};
    const out = [];
    const canDelApply = isAdmin || (me.id === item.applicant_id && (item.status === 'pending' || item.status === 'rejected'));
    if (item.kind_meta && item.kind_meta.apply_stage) {
      out.push(attSectionHtml(item, 'apply', '申请附件', files.apply || [], canDelApply, !!item.can_upload_apply_now));
    }
    if (h.stage) {
      const label = STAGE_LABEL[h.stage] || h.stage;
      const canUpload = !!item.can_handle && item.status === 'processing';
      const canDelHandle = isAdmin || (item.kind === 'purchase' && h.stage === 'delivery'
        && me.id === item.applicant_id && item.status === 'processing');
      out.push(attSectionHtml(item, h.stage, `${label}（${h.node_name || ''}）`, files[h.stage] || [], canDelHandle, canUpload));
    }
    return out.join('');
  }

  function flowHtml(item) {
    const steps = item.steps || [];
    const h = item.handle || {};
    const parts = [];
    steps.forEach((s, i) => {
      const cls = s.status === 'approved' ? 'done' : (s.status === 'rejected' ? 'rejected' : (s.is_current ? 'current' : 'wait'));
      const bcls = s.status === 'approved' ? 'green' : (s.status === 'rejected' ? 'red' : (s.is_current ? 'gold' : 'neutral'));
      const label = s.status === 'approved' ? '已同意' : (s.status === 'rejected' ? '已拒绝' : (s.is_current ? '审批中' : '待审批'));
      const dot = s.status === 'approved' ? ico('check') : (s.status === 'rejected' ? ico('close') : `<span>${i + 1}</span>`);
      parts.push(
        `<div class="ap-step ${cls}">` +
        `<div class="ap-step-dot">${dot}</div>` +
        `<div class="ap-step-main">` +
        `<div class="ap-step-top"><span class="ap-step-node">${esc(s.node_name || '审批')}</span><span class="badge ${bcls}">${label}</span></div>` +
        `<div class="ap-step-sub">${esc(s.approver_name || '')}${s.acted_at ? ' · ' + esc(s.acted_at) : ''}</div>` +
        (s.comment ? `<div class="ap-step-cmt">${s.status === 'rejected' ? '退回原因' : '审批意见'}：${esc(s.comment)}</div>` : '') +
        `</div></div>`
      );
    });
    if (h.stage && (item.status === 'processing' || item.status === 'done')) {
      const done = item.status === 'done';
      const files = h.files || [];
      const statusLabel = h.status_label || (done ? '已办理' : '办理中');
      const doneSub = esc(h.handler_name || '') + (h.handled_at ? ' · ' + esc(h.handled_at) : '')
        + (h.receipt_date ? ' · 收货时间 ' + esc(h.receipt_date) : '');
      const waitSub = item.kind === 'purchase'
        ? '待上传收货单（可选）-填写收货时间-点击确认收货'
        : '等待办理并上传' + esc(STAGE_LABEL[h.stage] || '');
      parts.push(
        `<div class="ap-step ${done ? 'done' : 'current'}">` +
        `<div class="ap-step-dot">${done ? ico('check') : ico('clock')}</div>` +
        `<div class="ap-step-main">` +
        `<div class="ap-step-top"><span class="ap-step-node">${esc(h.node_name || '')}</span><span class="badge ${done ? 'green' : 'gold'}">${esc(statusLabel)}</span></div>` +
        `<div class="ap-step-sub">${done ? doneSub : waitSub}</div>` +
        (files.length ? `<div class="ap-step-cmt">附件：${files.map((f) => esc(f.name)).join('；')}</div>` : '') +
        `</div></div>`
      );
    }
    return `<div class="mini-title"><span>审批流程</span><span class="line"></span></div><div class="ap-flow">${parts.join('')}</div>`;
  }

  function detailBodyHtml(item) {
    const parts = [];
    const h = item.handle || {};
    const km = item.kind_meta || {};
    if (item.status === 'rejected') {
      const rej = (item.steps || []).filter((s) => s.status === 'rejected').slice(-1)[0] || {};
      parts.push(noticeHtml('danger',
        `申请被【${esc(rej.node_name || '审批')}】${esc(rej.approver_name || '')} 退回${rej.acted_at ? '（' + esc(rej.acted_at) + '）' : ''}：<b>${esc(rej.comment || '未填写退回原因')}</b>。申请人可修改后重新提交，审批流程将重新从第一位审批人开始。`));
    } else if (item.status === 'pending') {
      const cur = (item.steps || []).find((s) => s.is_current) || {};
      parts.push(noticeHtml('info',
        `当前审批节点：<b>${esc(cur.node_name || '')}</b> · 审批人 <b>${esc(cur.approver_name || '')}</b>（第 ${item.current_step} / ${item.steps_total} 步）。`));
    } else if (item.status === 'processing') {
      if (item.kind === 'purchase') {
        parts.push(noticeHtml('warn',
          `审批已全部通过：<b>${esc(km.todo_text || '该笔采购需办理上传收货单（可选）-填写收货时间-点击确认收货')}</b>。请该笔采购申请人 <b>${esc(item.applicant_name || '')}</b> 办理：上传收货单（可选）→ 填写收货时间 → 点击「确认收货」（收货单保存至 <code>${esc(folderHint(item, h.stage))}</code>）。`));
      } else {
        const who = '<b>财务部人员</b>';
        parts.push(noticeHtml('warn',
          `审批已全部通过：<b>${esc(km.todo_text || '')}</b>。请${who}办理并上传${esc(STAGE_LABEL[h.stage] || '附件')}（保存至 <code>${esc(folderHint(item, h.stage))}</code>）。`));
      }
    } else if (item.status === 'done') {
      const extra = item.kind === 'purchase' && item.receipt_date ? `，收货时间 ${esc(item.receipt_date)}` : '';
      parts.push(noticeHtml('ok',
        `已完成：<b>${esc(item.handler_name || '')}</b> 于 ${esc((item.handled_at || '').slice(0, 19))} 办理完成（${esc(h.node_name || '')}${extra}）。`));
    }
    parts.push(infoHtml(item));
    parts.push(attsHtml(item));
    parts.push(flowHtml(item));
    return parts.join('');
  }

  function detailFootHtml(item, isAdmin) {
    const p = item.permissions || {};
    const b = [];
    b.push(`<button class="btn soft" type="button" data-act="refresh">${ico('refresh')}刷新</button>`);
    if (p.can_print) {
      b.push(`<button class="btn soft" type="button" data-act="pdf">${ico('download')}导出 PDF</button>`);
      b.push(`<button class="btn soft" type="button" data-act="print">${ico('file')}打印</button>`);
    }
    if (p.can_delete) b.push(`<button class="btn danger" type="button" data-act="del">${ico('trash')}删除</button>`);
    if (p.can_edit) b.push(`<button class="btn soft" type="button" data-act="edit">${ico('edit')}修改</button>`);
    if (p.can_adjust_steps) b.push(`<button class="btn soft" type="button" data-act="steps">${ico('user')}调整后续审批人</button>`);
    if (item.kind === 'purchase' && item.status === 'processing' && item.can_handle) {
      b.push(`<button class="btn primary" type="button" data-act="confirm-receipt">${ico('check')}确认收货</button>`);
    }
    if (p.can_approve) {
      b.push(`<button class="btn danger-solid" type="button" data-act="reject">退回</button>`);
      b.push(`<button class="btn primary" type="button" data-act="approve">${ico('check')}同意</button>`);
    }
    b.push(`<button class="btn" type="button" data-close>关闭</button>`);
    return b.join('');
  }

  function findFile(item, id) {
    const files = item.files || {};
    const all = [].concat(files.apply || [], files.receipt || [], files.invoice || [], files.delivery || []);
    return all.find((f) => Number(f.id) === Number(id)) || null;
  }

  async function openDetail(container, id) {
    let item = null;
    const dr = openDrawer({
      title: '审批详情', sub: '', wide: true,
      html: loadingHtml('正在加载审批详情…'), foot: '',
    });
    const reloadQuiet = async () => {
      try { if (container && container.isConnected) await reloadPage(container); } catch (e) { /* ignore */ }
    };
    const refresh = async () => {
      const r = await api('/api/approvals/' + id);
      item = r.approval;
      paint();
      await reloadQuiet();
    };

    function paint() {
      const meta = S.meta || {};
      const isAdmin = !!meta.is_admin;
      dr.setTitle(
        `${esc(item.kind_label)} <span class="badge ${STATUS_CLS[item.status] || 'neutral'}">${esc(item.status_label)}</span>`,
        `${esc(item.no)} · 申请人 ${esc(item.applicant_name || '—')} · ${esc((item.created_at || '').slice(0, 16))}`
      );
      dr.setBody(detailBodyHtml(item));
      dr.setFoot(detailFootHtml(item, isAdmin));
      bind();
    }

    function bind() {
      const foot = dr.foot;
      const body = dr.body;
      foot.querySelectorAll('[data-close]').forEach((b) => b.addEventListener('click', () => dr.close()));
      const on = (act, fn) => {
        const b = foot.querySelector(`[data-act="${act}"]`);
        if (b) b.addEventListener('click', fn);
      };
      on('refresh', async () => { try { await refresh(); toast('已刷新', 'ok'); } catch (e) { toast(e.message || '刷新失败', 'err'); } });
      on('pdf', () => { App.download('/api/approvals/' + item.id + '/pdf?download=1').catch((e) => toast(e.message || '导出失败', 'err')); });
      on('print', () => { window.open('/api/approvals/' + item.id + '/pdf', '_blank', 'noopener'); });
      on('approve', () => openApproveModal());
      on('reject', () => openRejectModal());
      on('confirm-receipt', () => openConfirmReceiptModal());
      on('steps', () => openAdjustStepsModal());
      on('edit', () => openApplyForm(container, item.kind, item, async () => { await refresh(); }));
      on('del', () => {
        confirm({
          title: `删除${item.kind_label}`, danger: true, okText: '确认删除',
          text: `确定删除 <b>${esc(item.kind_label)}</b>（${esc(item.no)}）吗？`,
          box: '该申请的审批记录与已上传的附件文件将一并删除，删除后不可恢复。',
          onOk: async () => {
            await api('/api/approvals/' + item.id, { method: 'DELETE' });
            toast('申请已删除', 'ok');
            dr.close();
            await reloadQuiet();
          },
        });
      });

      // 附件操作
      body.querySelectorAll('[data-file-view]').forEach((b) => b.addEventListener('click', () => {
        const f = findFile(item, b.dataset.fileView);
        if (f) openFilePreview(f);
      }));
      body.querySelectorAll('[data-file-dl]').forEach((b) => b.addEventListener('click', () => {
        const f = findFile(item, b.dataset.fileDl);
        if (f) App.download(f.download_url).catch((e) => toast(e.message || '下载失败', 'err'));
      }));
      body.querySelectorAll('[data-file-del]').forEach((b) => b.addEventListener('click', () => {
        const f = findFile(item, b.dataset.fileDel);
        if (!f) return;
        confirm({
          title: '删除附件', danger: true, okText: '确认删除',
          text: `确定删除附件「<b>${esc(f.name)}</b>」吗？删除后不可恢复。`,
          onOk: async () => {
            await api('/api/approvals/files/' + f.id, { method: 'DELETE' });
            toast('附件已删除', 'ok');
            await refresh();
          },
        });
      }));
      // 上传区
      body.querySelectorAll('.ap-upload').forEach((wrap) => {
        const stage = wrap.dataset.stage;
        const zone = wrap.querySelector('.drop-zone');
        const fileInput = wrap.querySelector('input[type="file"]');
        if (!zone || !fileInput) return;
        bindDropZone(zone, fileInput, (files) => doUpload(stage, files, wrap));
      });
    }

    async function doUpload(stage, files, wrap) {
      if (!files || !files.length || wrap.dataset.busy === '1') return;
      wrap.dataset.busy = '1';
      wrap.classList.add('is-busy');
      const zone = wrap.querySelector('.drop-zone');
      const titleEl = zone ? zone.querySelector('.dz-title') : null;
      const prevTitle = titleEl ? titleEl.textContent : '';
      if (titleEl) titleEl.textContent = '正在上传，请稍候…';
      try {
        const fd = new FormData();
        fd.append('stage', stage);
        files.forEach((f) => fd.append('files', f, f.name));
        const r = await api('/api/approvals/' + item.id + '/files', { method: 'POST', form: fd });
        if (r.need_confirm) {
          toast(`已上传 ${r.count} 个收货单，保存至 ${r.folder}，请填写收货时间并点击「确认收货」`, 'ok');
        } else {
          toast(
            `已上传 ${r.count} 个${STAGE_LABEL[stage] || '附件'}，保存至 ${r.folder}` + (stage !== 'apply' ? '，办理完成' : ''),
            'ok'
          );
        }
        await refresh();
      } catch (e) {
        toast(e.message || '上传失败', 'err');
        wrap.dataset.busy = '';
        wrap.classList.remove('is-busy');
        if (titleEl) titleEl.textContent = prevTitle;
      }
    }

    function openConfirmReceiptModal() {
      const rdate = item.receipt_date || App.todayStr();
      const m = openModal({
        title: '确认收货', size: 'sm',
        html:
          `<div class="notice info">${ico('info')}<div>请确认本笔采购已收货并填写<b>收货时间</b>；点击「确认收货」后该采购申请将标记为「已完成」。收货单为可选附件，可在确认前上传或补充。</div></div>` +
          `<div class="field"><label class="req">收货时间</label><input class="input" type="date" name="receipt_date" value="${esc(rdate)}"></div>`,
        foot: `<button class="btn" type="button" data-close>取消</button><button class="btn primary" type="button" data-ok>${ico('check')}确认收货</button>`,
      });
      const okBtn = m.foot.querySelector('[data-ok]');
      okBtn.addEventListener('click', async () => {
        if (okBtn.disabled) return;
        const receipt_date = fieldVal(m.el, 'receipt_date');
        if (!receipt_date) { toast('请选择收货时间', 'warn'); return; }
        okBtn.disabled = true;
        try {
          await api('/api/approvals/' + item.id + '/confirm-receipt', { method: 'POST', body: { receipt_date } });
          toast('已确认收货', 'ok');
          m.close();
          await refresh();
        } catch (e) {
          okBtn.disabled = false;
          toast(e.message || '确认收货失败', 'err');
        }
      });
    }

    function openApproveModal() {
      const cur = (item.steps || []).find((s) => s.is_current) || {};
      const isLast = (item.current_step || 1) >= (item.steps_total || 1);
      const m = openModal({
        title: `同意 · ${esc(cur.node_name || '审批')}`, size: 'sm',
        html:
          `<div class="notice info">${ico('info')}<div>当前节点：<b>${esc(cur.node_name || '')}</b> · 审批人 <b>${esc(cur.approver_name || '')}</b>。同意后将${isLast ? '结束审批并推送办理待办' : '流转至下一位审批人'}。</div></div>` +
          `<div class="field"><label>审批意见（选填）</label><textarea class="textarea" name="comment" maxlength="300" placeholder="可留空"></textarea></div>`,
        foot: `<button class="btn" type="button" data-close>取消</button><button class="btn primary" type="button" data-ok>${ico('check')}确认同意</button>`,
      });
      const okBtn = m.foot.querySelector('[data-ok]');
      okBtn.addEventListener('click', async () => {
        if (okBtn.disabled) return;
        okBtn.disabled = true;
        try {
          const r = await api('/api/approvals/' + item.id + '/approve', { method: 'POST', body: { comment: fieldVal(m.el, 'comment') } });
          toast(r.status === 'processing' ? '审批全部通过，已推送办理待办' : '已同意，流转至下一位审批人', 'ok');
          m.close();
          await refresh();
        } catch (e) {
          okBtn.disabled = false;
          toast(e.message || '审批失败', 'err');
        }
      });
    }

    function openRejectModal() {
      const cur = (item.steps || []).find((s) => s.is_current) || {};
      const m = openModal({
        title: `退回申请 · ${esc(cur.node_name || '审批')}`, size: 'sm',
        html:
          `<div class="notice danger">${ico('alert')}<div>退回后本单将退回申请人 <b>${esc(item.applicant_name || '')}</b>，申请人可修改后重新提交，审批流程将重新从第一位审批人开始。</div></div>` +
          `<div class="field"><label class="req">退回原因</label><textarea class="textarea" name="comment" maxlength="300" placeholder="请填写退回原因（必填）"></textarea></div>`,
        foot: `<button class="btn" type="button" data-close>取消</button><button class="btn danger-solid" type="button" data-ok>确认退回</button>`,
      });
      const okBtn = m.foot.querySelector('[data-ok]');
      okBtn.addEventListener('click', async () => {
        if (okBtn.disabled) return;
        const comment = fieldVal(m.el, 'comment');
        if (!comment) { toast('请填写退回原因', 'warn'); return; }
        okBtn.disabled = true;
        try {
          await api('/api/approvals/' + item.id + '/reject', { method: 'POST', body: { comment } });
          toast('已退回申请人', 'ok');
          m.close();
          await refresh();
        } catch (e) {
          okBtn.disabled = false;
          toast(e.message || '退回失败', 'err');
        }
      });
    }

    function openAdjustStepsModal() {
      const start = item.current_step || 1;
      const remain = (item.steps || [])
        .filter((s) => s.seq >= start && s.status === 'pending')
        .map((s) => ({ node_name: s.node_name, approver_id: s.approver_id }));
      const users = (S.meta && S.meta.users) || [];
      const m = openModal({
        title: '调整后续审批人', size: 'lg',
        html:
          `<div class="notice info">${ico('info')}<div>仅调整<b>当前节点及之后</b>的审批人（已完成同意的节点保留不变）；当前处于第 ${start} 步。</div></div>` +
          stepsEditorHtml(remain.length ? remain : [{ node_name: '', approver_id: users[0] && users[0].id }], users),
        foot: `<button class="btn" type="button" data-close>取消</button><button class="btn primary" type="button" data-ok>保存调整</button>`,
      });
      const ed = mountStepsEditor(m.el);
      const okBtn = m.foot.querySelector('[data-ok]');
      okBtn.addEventListener('click', async () => {
        if (okBtn.disabled) return;
        const steps = ed ? ed.read() : [];
        if (!steps.length) { toast('请至少保留一位审批人', 'warn'); return; }
        okBtn.disabled = true;
        try {
          await api('/api/approvals/' + item.id + '/steps', { method: 'PUT', body: { steps } });
          toast('后续审批人已调整', 'ok');
          m.close();
          await refresh();
        } catch (e) {
          okBtn.disabled = false;
          toast(e.message || '保存失败', 'err');
        }
      });
    }

    try {
      const r = await api('/api/approvals/' + id);
      item = r.approval;
      paint();
    } catch (e) {
      dr.setBody(`<div class="notice danger">${esc(e.message || '读取审批详情失败')}</div>`);
    }
  }

  // ============================================================ 页面注册
  function pageFor(kind) {
    return {
      render(container) { return renderPage(container, kind); },
      reset() {
        S.seq++;
        if (S.kind === kind) { S.items = []; resetFilter(); }
      },
    };
  }

  App.Pages.approvalPayment = pageFor('payment');
  App.Pages.approvalInvoice = pageFor('invoice');
  App.Pages.approvalDeposit = pageFor('deposit');
  App.Pages.approvalPurchase = pageFor('purchase');

  // 从首页待办跳转并直接打开对应审批详情
  App.openApproval = function (kind, id) {
    const cfg = KIND_CFG[kind];
    if (!cfg) return;
    App.pendingApproval = { kind, id: Number(id) };
    App.go(cfg.page);
  };
})();
