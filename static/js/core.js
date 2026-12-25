/* 安徽交科 · 前端公共库：API、图标、弹窗、抽屉、Toast、格式化、通用控件 */
(function () {
  'use strict';

  const App = {
    state: {
      companyId: null,
      companies: [],
      accounts: [],
      feeTypes: [],
      page: 'home',
      filters: {},
      loaded: false,
      user: null,
      permissions: [],
      permissionLevels: {},
      isAdmin: false,
      modules: [],
      brand: { company_name: '安徽交科智能科技有限公司', short_name: '安徽交科', logo_url: '/static/img/logo.png' },
    },
    Pages: {},
  };
  window.App = App;

  // ------------------------------------------------------------------ 常量
  const EXPENSE_CATS = ['公司管理费', '项目费用', '车辆费用', '其它费用'];
  const DIR_LABEL = { expense: '支出', income: '收入', neutral: '资金往来' };
  App.EXPENSE_CATS = EXPENSE_CATS;
  App.DIR_LABEL = DIR_LABEL;

  // ------------------------------------------------------------------ 账号权限
  // 管理员拥有全部模块；普通用户按分配的模块及级别判断：
  //   all=全部；add=只新增不可删除（可查看、新增/导入/上传新记录，不能修改/删除）；view=只浏览（只能查看、导出、打印）
  App.can = function (perm) {
    if (!perm || perm === 'any') return true;
    if (perm === 'admin') return !!App.state.isAdmin;
    return !!App.state.isAdmin || (App.state.permissions || []).indexOf(perm) >= 0;
  };
  App.permLevel = function (perm) {
    if (!perm || perm === 'any' || perm === 'admin') return 'all';
    if (App.state.isAdmin) return 'all';
    const lv = (App.state.permissionLevels || {})[perm];
    if (lv) return lv;
    return (App.state.permissions || []).indexOf(perm) >= 0 ? 'all' : 'none';
  };
  // 可新增 / 导入 / 上传附件（全部、只新增不可删除）
  App.canAdd = function (perm) {
    const lv = App.permLevel(perm);
    return lv === 'all' || lv === 'add';
  };
  // 可修改已有记录（仅全部）
  App.canEdit = function (perm) { return App.permLevel(perm) === 'all'; };
  // 可删除记录 / 附件（仅全部）
  App.canDelete = function (perm) { return App.permLevel(perm) === 'all'; };
  App.isAdmin = function () { return !!App.state.isAdmin; };

  // ------------------------------------------------------------------ 手机端检测（v1.3.9）
  // 以窄屏 / 触摸为主，UA 兜底；结果写入 body.mobile，CSS 与首页据此切换手机端布局
  function detectMobile() {
    const w = window.innerWidth || (document.documentElement && document.documentElement.clientWidth) || 0;
    const ua = navigator.userAgent || '';
    const uaMobile = /Android|iPhone|iPod|iPad|Windows Phone|HarmonyOS|Mobile|MicroMessenger/i.test(ua);
    const coarse = !!(window.matchMedia && window.matchMedia('(pointer: coarse)').matches);
    const touch = ('ontouchstart' in window) || (navigator.maxTouchPoints || 0) > 0;
    if (w <= 768) return true;
    if (uaMobile && (coarse || touch) && w <= 1024) return true;
    return false;
  }
  App.isMobile = function () {
    return !!(document.body && document.body.classList.contains('mobile'));
  };
  App.refreshMobile = function () {
    const on = detectMobile();
    if (document.body) document.body.classList.toggle('mobile', on);
    return on;
  };

  // ------------------------------------------------------------------ 图标
  const ICONS = {
    home: '<path d="M4 11.2 12 4.2l8 7"/><path d="M6.3 9.8v9.7h11.4V9.8"/><path d="M9.8 19.5v-5.3h4.4v5.3"/>',
    ledger: '<path d="M5 4.5h11.5A2.5 2.5 0 0 1 19 7v12.5H7.5A2.5 2.5 0 0 1 5 17z"/><path d="M5 17a2.5 2.5 0 0 1 2.5-2.5H19"/><path d="M9 8.5h6M9 12h4"/>',
    wallet: '<rect x="3.5" y="6" width="17" height="13" rx="2.5"/><path d="M3.5 10h17"/><path d="M16 14.6h2"/>',
    folder: '<path d="M3.5 7.5a2 2 0 0 1 2-2h4l2 2.2h7a2 2 0 0 1 2 2v7.3a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>',
    receipt: '<path d="M6 3.5h12v17l-2.4-1.6-2.4 1.6-2.4-1.6L8.4 20.5 6 18.9z"/><path d="M9 8.5h6M9 12h6M9 15.5h4"/>',
    building: '<path d="M4.5 20.5V6.2L12 3.5v17"/><path d="M12 9.5l7.5 2.2v8.8"/><path d="M3 20.5h18"/><path d="M7.5 9h1.5M7.5 12.5h1.5M7.5 16h1.5M15 14h1.5M15 17h1.5"/>',
    coins: '<ellipse cx="12" cy="6.5" rx="7.5" ry="3"/><path d="M4.5 6.5v5c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3v-5"/><path d="M4.5 11.5v5c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3v-5"/>',
    chart: '<path d="M4 20h16"/><rect x="6" y="11" width="3" height="6" rx=".8"/><rect x="10.5" y="7" width="3" height="10" rx=".8"/><rect x="15" y="4" width="3" height="13" rx=".8"/>',
    sliders: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.2a2.6 2.6 0 1 1 3.7 2.3c-.8.4-1.2.9-1.2 1.8"/><circle cx="12" cy="16.8" r=".9" fill="currentColor" stroke="none"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    upload: '<path d="M12 16V4.5M7.5 9 12 4.5 16.5 9"/><path d="M4.5 15.5V19a1.5 1.5 0 0 0 1.5 1.5h12a1.5 1.5 0 0 0 1.5-1.5v-3.5"/>',
    download: '<path d="M12 4.5V16M7.5 11.5 12 16l4.5-4.5"/><path d="M4.5 15.5V19a1.5 1.5 0 0 0 1.5 1.5h12a1.5 1.5 0 0 0 1.5-1.5v-3.5"/>',
    trash: '<path d="M4.5 7h15M9.5 7V4.8h5V7M6.5 7l.9 12.2a1.5 1.5 0 0 0 1.5 1.3h6.2a1.5 1.5 0 0 0 1.5-1.3L17.5 7"/><path d="M10 11v6M14 11v6"/>',
    edit: '<path d="M4.5 19.5l1-4.2L16.2 4.6a1.6 1.6 0 0 1 2.3 0l.9.9a1.6 1.6 0 0 1 0 2.3L8.7 18.5z"/><path d="M14.5 6.3l3.2 3.2"/>',
    search: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4 4"/>',
    close: '<path d="M6 6l12 12M18 6 6 18"/>',
    check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    alert: '<path d="M12 4 3 20h18z"/><path d="M12 10v4.5"/><circle cx="12" cy="17.2" r=".9" fill="currentColor" stroke="none"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5.5"/><circle cx="12" cy="7.8" r=".9" fill="currentColor" stroke="none"/>',
    link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1.2 1.2"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1.2-1.2"/>',
    refresh: '<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3"/><path d="M19.5 4.5v4h-4"/>',
    file: '<path d="M6.5 3.5h7l4.5 4.5v12.5h-11.5z"/><path d="M13.5 3.5V8H18"/>',
    bank: '<path d="M3.5 9.5 12 4l8.5 5.5"/><path d="M5 10v7M9.7 10v7M14.3 10v7M19 10v7"/><path d="M3 20h18"/>',
    eye: '<path d="M2.5 12S6 6 12 6s9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6z"/><circle cx="12" cy="12" r="2.6"/>',
    arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
    clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    layers: '<path d="M12 3.5 3.5 8 12 12.5 20.5 8z"/><path d="M3.5 12 12 16.5 20.5 12"/><path d="M3.5 16 12 20.5 20.5 16"/>',
    user: '<circle cx="12" cy="8.2" r="3.7"/><path d="M4.8 20c.6-3.6 3.5-5.6 7.2-5.6s6.6 2 7.2 5.6"/>',
    chevron: '<path d="M6.5 9.5 12 15l5.5-5.5"/>',
    logout: '<path d="M10 4.5H6.5A1.5 1.5 0 0 0 5 6v12a1.5 1.5 0 0 0 1.5 1.5H10"/><path d="M15 8l4 4-4 4"/><path d="M19 12H9.5"/>',
    lock: '<rect x="5" y="10.5" width="14" height="9.5" rx="2"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/>',
    shield: '<path d="M12 3.5 5 6.2v5.4c0 4.2 2.9 7.4 7 8.9 4.1-1.5 7-4.7 7-8.9V6.2z"/><path d="M9.2 12l2.1 2.1 3.8-4"/>',
    cloud: '<path d="M7.5 18.5h9.3a3.7 3.7 0 0 0 .7-7.35 5.6 5.6 0 0 0-10.85-1.2A4.3 4.3 0 0 0 7.5 18.5z"/><path d="M12 15.5v-5M9.8 12.4 12 10.2l2.2 2.2"/>',
    stamp: '<path d="M5 4.5h14v15H5z"/><path d="M8 8.5h8M8 12h8M8 15.5h5"/><path d="M16.2 15.2l1.4 1.4 2.2-2.4"/>',
    send: '<path d="M4 11.5 20 5l-6.5 15-2.6-6.4z"/><path d="M10.9 13.6 20 5"/>',
    inbox: '<path d="M4 13.5 6.2 5.5h11.6L20 13.5V19a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1z"/><path d="M4 13.5h4.5l1.2 2.2h4.6l1.2-2.2H20"/>',
    menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
    qr: '<rect x="4" y="4" width="6" height="6" rx="1"/><rect x="14" y="4" width="6" height="6" rx="1"/><rect x="4" y="14" width="6" height="6" rx="1"/><path d="M14 14h2.5v2.5H14zM18 18h2M18 14h2v2M14 19v1.5M17.5 20.5H20"/>',
  };
  function ico(name, size) {
    const body = ICONS[name] || ICONS.info;
    const s = size ? ` width="${size}" height="${size}"` : '';
    return `<svg${s} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${body}</svg>`;
  }
  App.ico = ico;
  function renderIcons(root) {
    (root || document).querySelectorAll('[data-ico]').forEach((el) => {
      el.innerHTML = ico(el.dataset.ico);
    });
  }
  App.renderIcons = renderIcons;

  // ------------------------------------------------------------------ 格式化
  function esc(v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }
  App.esc = esc;
  function fmtNum(v, digits) {
    const d = digits == null ? 2 : digits;
    const n = Number(v || 0);
    return n.toLocaleString('zh-CN', { minimumFractionDigits: d, maximumFractionDigits: d });
  }
  App.fmtNum = fmtNum;
  function fmtMoney(v) {
    const n = Number(v || 0);
    return (n < 0 ? '-¥' : '¥') + fmtNum(Math.abs(n), 2);
  }
  App.fmtMoney = fmtMoney;
  function fmtCompact(v) {
    const n = Number(v || 0);
    return '¥' + fmtNum(n, Math.abs(n) >= 100000 ? 0 : 2);
  }
  App.fmtCompact = fmtCompact;
  function pctText(v) {
    return (Number(v || 0) * 100).toFixed(1) + '%';
  }
  App.pctText = pctText;
  function todayStr() {
    const d = new Date();
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  }
  App.todayStr = todayStr;
  function nowStr() {
    const d = new Date();
    return todayStr() + ' ' + String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
  }
  App.nowStr = nowStr;

  // 金额单元格：0 显示占位符
  function amtCell(v, kind, cls) {
    const n = Number(v || 0);
    if (!n) return `<td class="num ${cls || ''}"><span class="num-zero">—</span></td>`;
    const k = kind === 'income' ? 'income' : (kind === 'expense' ? 'expense' : '');
    return `<td class="num ${k} ${cls || ''}">${fmtNum(n)}</td>`;
  }
  App.amtCell = amtCell;

  // ------------------------------------------------------------------ 类型相关
  function typeInfo(name) {
    return App.state.feeTypes.find((t) => t.name === name) || null;
  }
  App.typeInfo = typeInfo;
  function typeBadge(name) {
    const t = typeInfo(name);
    let cls = 'neutral';
    if (t) {
      if (t.direction === 'income') cls = 'income';
      else if (t.direction === 'expense') cls = 'cat-' + Math.max(0, EXPENSE_CATS.indexOf(t.category));
      else cls = 'neutral';
    }
    return `<span class="badge ${cls}">${esc(name || '未分类')}</span>`;
  }
  App.typeBadge = typeBadge;
  function typeOptions(selected, opts) {
    opts = opts || {};
    const onlyExpense = !!opts.onlyExpense;
    const emptyLabel = opts.emptyLabel;
    const activeOnly = opts.activeOnly !== false;
    const types = App.state.feeTypes.filter((t) => !activeOnly || t.active || t.name === selected);
    let html = '';
    if (emptyLabel != null) html += `<option value="">${esc(emptyLabel)}</option>`;
    const opt = (t) => `<option value="${esc(t.name)}" ${t.name === selected ? 'selected' : ''}>${esc(t.name)}</option>`;
    if (onlyExpense) {
      EXPENSE_CATS.forEach((cat) => {
        const arr = types.filter((t) => t.direction === 'expense' && t.category === cat);
        if (arr.length) html += `<optgroup label="${cat}">` + arr.map(opt).join('') + '</optgroup>';
      });
      return html;
    }
    EXPENSE_CATS.forEach((cat) => {
      const arr = types.filter((t) => t.direction === 'expense' && t.category === cat);
      if (arr.length) html += `<optgroup label="${cat}">` + arr.map(opt).join('') + '</optgroup>';
    });
    const inc = types.filter((t) => t.direction === 'income');
    if (inc.length) html += '<optgroup label="收入">' + inc.map(opt).join('') + '</optgroup>';
    const neu = types.filter((t) => t.direction === 'neutral');
    if (neu.length) html += '<optgroup label="资金往来">' + neu.map(opt).join('') + '</optgroup>';
    return html;
  }
  App.typeOptions = typeOptions;

  // ------------------------------------------------------------------ API
  async function api(path, opts) {
    opts = opts || {};
    const init = { method: opts.method || 'GET', headers: {} };
    if (opts.form) {
      init.body = opts.form;
    } else if (opts.body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(opts.body);
    }
    let res;
    try {
      res = await fetch(path, init);
    } catch (e) {
      throw new Error('无法连接到本地服务，请确认程序仍在运行');
    }
    let data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    if (res.status === 401 && !opts.allow401) {
      if (App.Auth && typeof App.Auth.onUnauthorized === 'function') App.Auth.onUnauthorized();
      const err401 = new Error((data && data.error) || '请先登录后再操作');
      err401.status = 401;
      err401.needLogin = true;
      err401.data = data;
      throw err401;
    }
    if (!res.ok) {
      if (opts.allowStatus && opts.allowStatus.indexOf(res.status) >= 0 && data) return data;
      if (res.status === 403 && data && data.need_set_password && App.Auth && typeof App.Auth.onNeedSetPassword === 'function') {
        App.Auth.onNeedSetPassword();
      }
      const msg = (data && (data.error || data.message)) || ('请求失败（' + res.status + '）');
      const err = new Error(msg);
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }
  App.api = api;

  function qs(obj) {
    const p = new URLSearchParams();
    Object.keys(obj || {}).forEach((k) => {
      const v = obj[k];
      if (v !== null && v !== undefined && v !== '') p.append(k, v);
    });
    const s = p.toString();
    return s ? '?' + s : '';
  }
  App.qs = qs;

  async function downloadFile(url) {
    let res;
    try { res = await fetch(url); } catch (e) { throw new Error('无法连接到本地服务，请确认程序仍在运行'); }
    if (!res.ok) {
      if (res.status === 401) {
        if (App.Auth && typeof App.Auth.onUnauthorized === 'function') App.Auth.onUnauthorized();
        throw new Error('登录已失效，请重新登录');
      }
      let msg = '导出失败（' + res.status + '）';
      try { const d = await res.json(); msg = d.error || msg; } catch (e) { /* ignore */ }
      throw new Error(msg);
    }
    const blob = await res.blob();
    let name = '导出文件.xlsx';
    const cd = res.headers.get('Content-Disposition') || '';
    const m = /filename\*=UTF-8''([^;]+)/i.exec(cd) || /filename="?([^";]+)"?/i.exec(cd);
    if (m) { try { name = decodeURIComponent(m[1]); } catch (e) { name = m[1]; } }
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
    toast('已导出：' + name, 'ok');
  }
  App.download = downloadFile;

  // ------------------------------------------------------------------ Toast
  const TOAST_ICON = { ok: 'check', err: 'alert', warn: 'alert', info: 'info' };
  function toast(msg, type) {
    const t = type || 'ok';
    const root = document.getElementById('toast-root');
    const el = document.createElement('div');
    el.className = 'toast ' + t;
    el.innerHTML = ico(TOAST_ICON[t] || 'info') + '<span>' + esc(msg) + '</span>';
    root.appendChild(el);
    setTimeout(() => {
      el.classList.add('out');
      setTimeout(() => el.remove(), 240);
    }, t === 'err' ? 4200 : 3000);
  }
  App.toast = toast;

  // ------------------------------------------------------------------ 项目编码排序 / 可搜索下拉
  // 排序规则（与后端 core.project_code_sort_key 一致）：AHJK 开头排首位；其后按字母前缀（A→B→C…）、
  // 年份、尾数升序；无法解析的编码排最后。
  function projectSortKey(code) {
    const c = String(code == null ? '' : code).trim().toUpperCase();
    const m = /^([A-Z]+)([0-9]*)$/.exec(c);
    const letters = m ? m[1] : c;
    const digits = m ? m[2] : '';
    if (letters.indexOf('AHJK') === 0) return [0, letters, 0, digits ? Number(digits) : 0, c];
    if (letters && letters[0] >= 'A' && letters[0] <= 'Z') {
      let year = 0, tail = 0;
      if (digits) {
        if (digits.length >= 4) { year = Number(digits.slice(0, 4)); tail = Number(digits.slice(4) || 0); }
        else { tail = Number(digits); }
      } else { year = 9999; }
      return [1, letters, year, tail, c];
    }
    return [2, '', 0, 0, c];
  }
  function compareKeys(a, b) {
    const n = Math.max(a.length, b.length);
    for (let i = 0; i < n; i++) {
      const x = a[i], y = b[i];
      if (x === y) continue;
      if (typeof x === 'number' && typeof y === 'number') return x - y;
      return String(x) < String(y) ? -1 : 1;
    }
    return 0;
  }
  function compareProjectCodes(a, b) { return compareKeys(projectSortKey(a), projectSortKey(b)); }
  App.projectSortKey = projectSortKey;
  App.compareProjectCodes = compareProjectCodes;

  let comboPanelEl = null;
  let comboCurrent = null;
  let comboHover = false;

  function ensureComboPanel() {
    if (comboPanelEl) return comboPanelEl;
    comboPanelEl = document.createElement('div');
    comboPanelEl.className = 'combo-panel';
    comboPanelEl.hidden = true;
    document.body.appendChild(comboPanelEl);
    comboPanelEl.addEventListener('mousedown', (e) => {
      const btn = e.target && e.target.closest ? e.target.closest('.combo-opt') : null;
      if (!btn) return; // 非选项区域（滚动条、空白）放行默认行为，允许鼠标拖动滚动条滑动列表
      e.preventDefault(); // 保持输入框焦点，避免先触发 blur
      if (btn.disabled || btn.classList.contains('disabled')) return;
      if (comboCurrent) comboCurrent.pick(Number(btn.dataset.idx));
    });
    // 鼠标滑入列表即高亮对应项：此时按回车或点击选中的就是当前指向的那一项
    comboPanelEl.addEventListener('mousemove', (e) => {
      if (!comboCurrent || !comboCurrent.hover) return;
      const btn = e.target && e.target.closest ? e.target.closest('.combo-opt') : null;
      if (!btn || btn.disabled || btn.classList.contains('disabled')) return;
      comboCurrent.hover(Number(btn.dataset.idx));
    });
    comboPanelEl.addEventListener('mouseenter', () => { comboHover = true; });
    comboPanelEl.addEventListener('mouseleave', () => {
      comboHover = false;
      setTimeout(() => {
        if (comboHover || !comboCurrent) return;
        const inst = comboCurrent;
        if (document.activeElement === inst.input) return;
        inst.dismiss();
      }, 150);
    });
    return comboPanelEl;
  }

  function closeCombo() {
    if (comboCurrent) {
      const inst = comboCurrent;
      comboCurrent = null;
      if (inst.onClose) inst.onClose();
    }
    if (comboPanelEl) comboPanelEl.hidden = true;
  }
  App.closeCombo = closeCombo;

  window.addEventListener('resize', () => { if (comboCurrent) comboCurrent.reposition(); });
  document.addEventListener('scroll', (e) => {
    if (!comboCurrent) return;
    const t = e.target;
    // 下拉列表自身的滚动（鼠标滚轮 / 拖动滚动条）不重新定位，避免列表被拉回当前高亮项、无法滑动选择
    if (comboPanelEl && (t === comboPanelEl || (t && comboPanelEl.contains && comboPanelEl.contains(t)))) return;
    comboCurrent.reposition();
  }, true);

  function enhanceCombo(sel) {
    if (!sel || sel.dataset.comboDone === '1') return;
    sel.dataset.comboDone = '1';
    const wrap = document.createElement('div');
    wrap.className = 'combo';
    const inlineW = sel.style && sel.style.width;
    if (inlineW) wrap.style.width = inlineW;
    sel.parentNode.insertBefore(wrap, sel);
    wrap.appendChild(sel);
    sel.classList.add('combo-native');

    const input = document.createElement('input');
    input.type = 'text';
    input.className = 'input combo-input';
    input.autocomplete = 'off';
    input.spellcheck = false;
    const clearBtn = document.createElement('button');
    clearBtn.type = 'button';
    clearBtn.className = 'combo-clear';
    clearBtn.title = '清除选择';
    clearBtn.setAttribute('aria-label', '清除选择');
    clearBtn.innerHTML = '&times;';
    const caret = document.createElement('span');
    caret.className = 'combo-caret';
    caret.setAttribute('aria-hidden', 'true');
    caret.textContent = '▾';
    wrap.appendChild(input);
    wrap.appendChild(clearBtn);
    wrap.appendChild(caret);

    let items = [];
    let activeIdx = -1;
    let wheelAcc = 0;
    let wheelAt = 0;
    const inst = { pick: null, reposition: null, onClose: null, hover: null, dismiss: null, input };

    function labelOf(opt) { return opt ? String(opt.textContent || '').replace(/\s+/g, ' ').trim() : ''; }
    function defaultOpt() {
      for (let i = 0; i < sel.options.length; i++) if (sel.options[i].value === '') return sel.options[i];
      return sel.options[0] || null;
    }
    function syncInput() {
      const o = sel.options[sel.selectedIndex] || null;
      const def = !o || o.value === '';
      const tip = sel.getAttribute('data-combo-tip') || '可输入项目编码或名称模糊搜索';
      if (def) {
        input.value = '';
        input.placeholder = labelOf(o) || (sel.getAttribute('data-combo-placeholder') || '输入关键字搜索');
        input.title = tip;
        clearBtn.hidden = true;
      } else {
        input.value = labelOf(o);
        input.placeholder = sel.getAttribute('data-combo-placeholder') || '输入关键字搜索';
        input.title = labelOf(o);
        clearBtn.hidden = false;
      }
    }
    function buildItems(query) {
      const terms = String(query || '').toLowerCase().split(/\s+/).filter(Boolean);
      items = [];
      Array.from(sel.options).forEach((opt) => {
        const label = labelOf(opt);
        const hay = (label + ' ' + (opt.value || '')).toLowerCase();
        if (terms.length && !terms.every((t) => hay.indexOf(t) >= 0)) return;
        items.push({ opt, label, value: opt.value, disabled: !!opt.disabled });
      });
    }
    function enabledIdx(from, step) {
      if (!items.length) return -1;
      let i = from;
      for (let n = 0; n < items.length; n++) {
        if (i < 0) i = items.length - 1;
        if (i >= items.length) i = 0;
        if (!items[i].disabled) return i;
        i += step;
      }
      return -1;
    }
    function renderPanel() {
      const panel = ensureComboPanel();
      if (!items.length) {
        panel.innerHTML = '<div class="combo-empty">没有匹配的项目编码，可换个关键字试试</div>';
        return;
      }
      const cur = sel.value;
      panel.innerHTML = items.map((it, i) => {
        const parts = it.label.split(' · ');
        const codeHtml = `<span class="combo-code">${esc(parts[0])}</span>`;
        const nameHtml = parts.length > 1 ? `<span class="combo-name">${esc(parts.slice(1).join(' · '))}</span>` : '';
        const special = it.value === '' || it.value.indexOf('__') === 0;
        const cls = 'combo-opt' + (special ? ' special' : '') + (it.disabled ? ' disabled' : '') +
          (i === activeIdx ? ' active' : '') + (it.value === cur ? ' selected' : '');
        return `<button type="button" class="${cls}" data-idx="${i}" ${it.disabled ? 'disabled' : ''}>${codeHtml}${nameHtml}</button>`;
      }).join('');
    }
    function placePanel() {
      const panel = ensureComboPanel();
      if (panel.hidden) return;
      if (!document.body.contains(input)) { closeCombo(); return; }
      const r = input.getBoundingClientRect();
      if (!r.width && !r.height) { closeCombo(); return; }
      const vw = window.innerWidth, vh = window.innerHeight;
      panel.style.width = Math.max(220, Math.min(Math.max(r.width, 260), vw - 16)) + 'px';
      const h = panel.offsetHeight;
      const left = Math.max(8, Math.min(r.left, vw - panel.offsetWidth - 8));
      let top = r.bottom + 4;
      if (top + h > vh - 8 && r.top - h - 4 > 8) top = r.top - h - 4;
      panel.style.left = left + 'px';
      panel.style.top = top + 'px';
    }
    inst.reposition = placePanel;

    // 只滚动下拉面板本身（不用 scrollIntoView，避免把整页也带着滚，或把用户手动滑动的位置拉回去）
    function scrollActiveIntoView() {
      const panel = ensureComboPanel();
      if (panel.hidden) return;
      const act = panel.querySelector('.combo-opt.active');
      if (!act) return;
      const pr = panel.getBoundingClientRect();
      const ar = act.getBoundingClientRect();
      const pad = 4;
      if (ar.top < pr.top + pad) panel.scrollTop -= (pr.top + pad - ar.top);
      else if (ar.bottom > pr.bottom - pad) panel.scrollTop += (ar.bottom - (pr.bottom - pad));
    }

    function open(query) {
      if (comboCurrent && comboCurrent !== inst) closeCombo();
      buildItems(query);
      const curIdx = items.findIndex((it) => it.value === sel.value && !it.disabled);
      activeIdx = curIdx >= 0 ? curIdx : enabledIdx(0, 1);
      renderPanel();
      const panel = ensureComboPanel();
      panel.hidden = false;
      panel.scrollTop = 0;
      comboCurrent = inst;
      placePanel();
      scrollActiveIntoView();
    }
    function pick(i) {
      const it = items[i];
      if (!it || it.disabled) return;
      const changed = sel.value !== it.value;
      if (changed) sel.value = it.value;
      syncInput();
      closeCombo();
      input.blur();
      if (changed) sel.dispatchEvent(new Event('change', { bubbles: true }));
    }
    inst.pick = pick;

    function setActive(idx) {
      if (idx < 0 || idx >= items.length || idx === activeIdx) return;
      activeIdx = idx;
      const panel = ensureComboPanel();
      panel.querySelectorAll('.combo-opt').forEach((b, i) => b.classList.toggle('active', i === activeIdx));
    }
    inst.hover = setActive; // 鼠标滑过时同步高亮项

    function moveActive(step) {
      if (!items.length) return;
      const start = activeIdx < 0 ? (step > 0 ? -1 : items.length) : activeIdx + step;
      const next = enabledIdx(start, step);
      if (next < 0) return;
      setActive(next);
      scrollActiveIntoView();
    }

    inst.dismiss = function () {
      syncInput();
      if (comboCurrent === inst) closeCombo();
    };

    input.addEventListener('focus', () => {
      syncInput();
      open('');
      try { input.select(); } catch (e) { /* ignore */ }
    });
    input.addEventListener('click', () => {
      if (comboCurrent !== inst) { syncInput(); open(''); }
    });
    input.addEventListener('input', () => { open(input.value); });
    // 鼠标滚轮在输入框上滑动即可上下切换选项（列表打开时），不必去拖滚动条
    input.addEventListener('wheel', (e) => {
      if (comboCurrent !== inst || !items.length) return;
      if (document.activeElement !== input) return;
      e.preventDefault();
      const now = Date.now();
      if (now - wheelAt > 260) wheelAcc = 0;
      wheelAt = now;
      wheelAcc += e.deltaY;
      if (Math.abs(wheelAcc) < 24) return;
      const dir = wheelAcc > 0 ? 1 : -1;
      wheelAcc = 0;
      moveActive(dir);
    }, { passive: false });
    input.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        if (comboCurrent !== inst) { open(''); } else { moveActive(1); }
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        if (comboCurrent !== inst) { open(''); } else { moveActive(-1); }
      } else if (e.key === 'Enter') {
        if (comboCurrent === inst) {
          e.preventDefault();
          e.stopPropagation();
          if (activeIdx >= 0) pick(activeIdx);
        }
      } else if (e.key === 'Escape') {
        if (comboCurrent === inst) {
          e.preventDefault();
          e.stopPropagation();
          syncInput();
          closeCombo();
          input.blur();
        }
      }
    });
    input.addEventListener('blur', () => {
      setTimeout(() => {
        // 鼠标正悬停/拖动列表滚动条时不收起（否则拖滚动条会先触发 blur 把列表关掉）
        if (comboCurrent === inst && !comboHover) { syncInput(); closeCombo(); }
      }, 150);
    });
    clearBtn.addEventListener('mousedown', (e) => e.preventDefault());
    clearBtn.addEventListener('click', () => {
      const d = defaultOpt();
      if (!d) return;
      const changed = sel.value !== d.value;
      sel.value = d.value;
      syncInput();
      closeCombo();
      if (changed) sel.dispatchEvent(new Event('change', { bubbles: true }));
    });

    syncInput();
    sel._combo = { sync: syncInput, close: () => { if (comboCurrent === inst) closeCombo(); } };
  }

  // 把容器内所有 select[data-combo] 升级为可模糊搜索的下拉框（保留原 select 作为取值来源）
  function enhanceCombos(root) {
    if (!root || !root.querySelectorAll) return;
    root.querySelectorAll('select[data-combo]').forEach((sel) => enhanceCombo(sel));
  }
  App.enhanceCombos = enhanceCombos;

  // ------------------------------------------------------------------ 弹窗 / 抽屉
  const layers = [];
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && layers.length) {
      const top = layers[layers.length - 1];
      if (top.dismissable !== false) top.close();
    }
  });

  function openModal(opts) {
    opts = opts || {};
    const root = document.getElementById('modal-root');
    const mask = document.createElement('div');
    mask.className = 'modal-mask';
    const hasHead = opts.title !== false && opts.title !== undefined && opts.title !== null;
    mask.innerHTML =
      `<div class="modal-card ${opts.size || 'md'}" role="dialog" aria-modal="true">` +
      (hasHead ? `<div class="modal-head"><div class="modal-title">${opts.title || ''}</div><button class="modal-x" type="button" aria-label="关闭">&times;</button></div>` : '') +
      `<div class="modal-body"></div>` +
      (opts.foot !== null ? `<div class="modal-foot"></div>` : '') +
      `</div>`;
    root.appendChild(mask);
    const card = mask.querySelector('.modal-card');
    const body = mask.querySelector('.modal-body');
    const foot = mask.querySelector('.modal-foot');
    body.innerHTML = opts.html || '';
    if (foot) foot.innerHTML = opts.foot || '';
    if (hasHead) mask.querySelector('.modal-head').innerHTML = `<div class="modal-title">${opts.title || ''}</div><button class="modal-x" type="button" aria-label="关闭">&times;</button>`;
    enhanceCombos(card);
    let closed = false;
    const layer = { dismissable: opts.dismissable !== false, close: () => close() };
    function close() {
      if (closed) return;
      closed = true;
      if (comboCurrent) closeCombo();
      const i = layers.indexOf(layer);
      if (i >= 0) layers.splice(i, 1);
      mask.classList.add('closing');
      document.removeEventListener('keydown', onKey);
      setTimeout(() => mask.remove(), 140);
      if (opts.onClose) opts.onClose();
    }
    function onKey(e) { if (e.key === 'Escape' && layers[layers.length - 1] === layer && layer.dismissable) close(); }
    document.addEventListener('keydown', onKey);
    mask.addEventListener('mousedown', (e) => { if (e.target === mask && layer.dismissable) close(); });
    mask.querySelectorAll('[data-close]').forEach((b) => b.addEventListener('click', close));
    if (foot) foot.addEventListener('click', (e) => {
      const btn = e.target && e.target.closest ? e.target.closest('[data-close]') : null;
      if (btn) close();
    });
    const headX = mask.querySelector('.modal-x');
    if (headX) headX.addEventListener('click', close);
    layers.push(layer);
    renderIcons(mask);
    const handle = {
      el: card, mask, body, foot, close,
      setBody(html) { body.innerHTML = html; renderIcons(body); enhanceCombos(body); },
      setFoot(html) { if (foot) { foot.innerHTML = html; renderIcons(foot); } },
      setTitle(html) { const t = mask.querySelector('.modal-title'); if (t) t.innerHTML = html; },
      setBusy(on, text) {
        if (!foot) return;
        foot.querySelectorAll('button').forEach((b) => { b.disabled = !!on; });
        if (on) {
          let sp = foot.querySelector('.busy-text');
          if (!sp) { sp = document.createElement('span'); sp.className = 'busy-text left'; foot.insertBefore(sp, foot.firstChild); }
          sp.innerHTML = '<span class="spinner sm dark"></span>' + esc(text || '处理中…');
        } else {
          const sp = foot.querySelector('.busy-text');
          if (sp) sp.remove();
        }
      },
    };
    if (opts.onMount) opts.onMount(card, handle);
    return handle;
  }
  App.openModal = openModal;

  function openDrawer(opts) {
    opts = opts || {};
    const root = document.getElementById('drawer-root');
    const mask = document.createElement('div');
    mask.className = 'drawer-mask';
    mask.innerHTML =
      `<aside class="drawer ${opts.wide ? 'wide' : ''}${opts.xwide ? ' xwide' : ''}" role="dialog" aria-modal="true">` +
      `<div class="drawer-head"><div><div class="drawer-title">${opts.title || ''}</div><div class="drawer-sub">${opts.sub || ''}</div></div><button class="modal-x" type="button" data-close aria-label="关闭">&times;</button></div>` +
      `<div class="drawer-body"></div>` +
      `<div class="drawer-foot"></div>` +
      `</aside>`;
    root.appendChild(mask);
    const drawer = mask.querySelector('.drawer');
    const body = mask.querySelector('.drawer-body');
    const foot = mask.querySelector('.drawer-foot');
    body.innerHTML = opts.html || '';
    if (foot) foot.innerHTML = opts.foot || '';
    enhanceCombos(mask);
    let closed = false;
    const layer = { dismissable: true, close: () => close() };
    function close() {
      if (closed) return;
      closed = true;
      if (comboCurrent) closeCombo();
      const i = layers.indexOf(layer);
      if (i >= 0) layers.splice(i, 1);
      mask.classList.add('closing');
      setTimeout(() => mask.remove(), 150);
      if (opts.onClose) opts.onClose();
    }
    mask.addEventListener('mousedown', (e) => { if (e.target === mask) close(); });
    mask.querySelectorAll('[data-close]').forEach((b) => b.addEventListener('click', close));
    if (foot) foot.addEventListener('click', (e) => {
      const btn = e.target && e.target.closest ? e.target.closest('[data-close]') : null;
      if (btn) close();
    });
    layers.push(layer);
    renderIcons(mask);
    const handle = {
      el: drawer, mask, body, foot, close,
      setTitle(html, sub) { drawer.querySelector('.drawer-title').innerHTML = html; if (sub !== undefined) drawer.querySelector('.drawer-sub').innerHTML = sub; },
      setBody(html) { body.innerHTML = html; renderIcons(body); enhanceCombos(body); },
      setFoot(html) { if (foot) { foot.innerHTML = html; renderIcons(foot); } },
    };
    if (opts.onMount) opts.onMount(drawer, handle);
    return handle;
  }
  App.openDrawer = openDrawer;

  // ------------------------------------------------------------------ 确认对话框
  function confirmDialog(opts) {
    return new Promise((resolve) => {
      let settled = false;
      const m = openModal({
        size: 'sm',
        title: false,
        html:
          `<div class="confirm-body">` +
          `<div class="confirm-ico" style="${opts.danger === false ? 'background:var(--brand-soft);color:var(--brand-2)' : ''}">${ico(opts.icon || (opts.danger === false ? 'info' : 'alert'))}</div>` +
          `<div class="confirm-title">${esc(opts.title || '请确认')}</div>` +
          `<div class="confirm-text">${opts.text || ''}</div>` +
          (opts.box ? `<div class="confirm-box">${opts.box}</div>` : '') +
          `</div>`,
        foot: `<button class="btn" type="button" data-act="cancel">${esc(opts.cancelText || '取消')}</button>` +
          `<button class="btn ${opts.danger === false ? 'primary' : 'danger-solid'}" type="button" data-act="ok">${esc(opts.okText || '确定')}</button>`,
        onClose: () => { if (!settled) { settled = true; resolve(false); } },
      });
      m.foot.querySelector('[data-act="cancel"]').addEventListener('click', () => m.close());
      m.foot.querySelector('[data-act="ok"]').addEventListener('click', async () => {
        const btn = m.foot.querySelector('[data-act="ok"]');
        btn.disabled = true;
        try {
          if (opts.onOk) await opts.onOk();
          settled = true;
          m.close();
          resolve(true);
        } catch (e) {
          btn.disabled = false;
          toast(e.message || '操作失败', 'err');
        }
      });
    });
  }
  App.confirm = confirmDialog;

  /**
   * 两遍确认删除：第一遍核对内容 → 第二遍明确“不可恢复”后再执行。
   * onConfirm 在第二遍确认后调用，返回 Promise；成功才关闭并 resolve(true)。
   */
  function doubleConfirmDelete(opts) {
    return new Promise((resolve) => {
      let settled = false;
      let step = 1;
      const stepsHtml = (cur) =>
        `<div class="confirm-step">` +
        `<span class="st ${cur > 1 ? 'done' : 'on'}"><b>${cur > 1 ? '✓' : '1'}</b>核对内容</span><span class="ar">›</span>` +
        `<span class="st ${cur === 2 ? 'on' : ''}"><b>2</b>再次确认</span><span class="ar">›</span>` +
        `<span class="st"><b>3</b>完成删除</span>` +
        `</div>`;
      const m = openModal({
        size: 'sm',
        title: false,
        html: '',
        foot: '',
        onClose: () => { if (!settled) { settled = true; resolve(false); } },
      });
      function render() {
        if (step === 1) {
          m.setBody(
            `<div class="confirm-body">` + stepsHtml(1) +
            `<div class="confirm-ico">${ico('alert')}</div>` +
            `<div class="confirm-title">${esc(opts.title || '确认删除')}</div>` +
            `<div class="confirm-text">${opts.text || '请核对以下将要删除的内容：'}</div>` +
            `<div class="confirm-box">${opts.box || ''}</div>` +
            `</div>`
          );
          m.setFoot(
            `<button class="btn" type="button" data-act="cancel">取消</button>` +
            `<button class="btn danger" type="button" data-act="next">下一步：确认删除</button>`
          );
          m.foot.querySelector('[data-act="cancel"]').addEventListener('click', () => m.close());
          m.foot.querySelector('[data-act="next"]').addEventListener('click', () => { step = 2; render(); });
        } else {
          m.setBody(
            `<div class="confirm-body">` + stepsHtml(2) +
            `<div class="confirm-ico" style="background:#f7dcd5">${ico('trash')}</div>` +
            `<div class="confirm-title">再次确认：删除后不可恢复</div>` +
            `<div class="confirm-text">${opts.secondText || '这是最后一次确认。删除后数据无法恢复，相关余额与统计将自动重新计算。'}</div>` +
            `<div class="confirm-box">${opts.box || ''}</div>` +
            `</div>`
          );
          m.setFoot(
            `<button class="btn" type="button" data-act="back">返回上一步</button>` +
            `<button class="btn danger-solid" type="button" data-act="ok">${esc(opts.confirmLabel || '我已知晓，确认删除')}</button>`
          );
          m.foot.querySelector('[data-act="back"]').addEventListener('click', () => { step = 1; render(); });
          m.foot.querySelector('[data-act="ok"]').addEventListener('click', async () => {
            const btn = m.foot.querySelector('[data-act="ok"]');
            const prev = btn.innerHTML;
            btn.disabled = true;
            m.foot.querySelector('[data-act="back"]').disabled = true;
            btn.innerHTML = '<span class="spinner sm"></span>正在删除…';
            try {
              if (opts.onConfirm) await opts.onConfirm();
              settled = true;
              m.close();
              resolve(true);
            } catch (e) {
              btn.disabled = false;
              m.foot.querySelector('[data-act="back"]').disabled = false;
              btn.innerHTML = prev;
              toast(e.message || '删除失败', 'err');
            }
          });
        }
      }
      render();
    });
  }
  App.doubleConfirmDelete = doubleConfirmDelete;

  // ------------------------------------------------------------------ 导入 / 新增记录
  // 项目编码库 / 发票查询统计 / 报销登记 共用：列出近期导入与新增记录；
  // 删除记录会连带删除该次写入的数据，仅管理员可见可用（两次确认）。
  const RECORD_MODULE_LABEL = { projects: '项目编码库', invoices: '发票查询统计', reimburse: '报销登记' };
  function openRecordsDrawer(opts) {
    opts = opts || {};
    const module = opts.module || '';
    const label = opts.title || RECORD_MODULE_LABEL[module] || '操作记录';
    const dr = openDrawer({
      title: `${label} · 导入/新增记录`,
      sub: '近期导入与新增记录；删除记录会同时删除该次写入的数据（仅管理员）',
      html: loadingHtml('正在加载记录…'),
    });
    async function loadList() {
      let res;
      try {
        res = await api('/api/records' + qs({ company_id: App.state.companyId, module: module, limit: 50 }));
      } catch (e) {
        dr.setBody(emptyHtml('无法加载记录', e.message || '', '', 'clock'));
        return;
      }
      const list = res.records || [];
      if (!list.length) {
        dr.setBody(emptyHtml('暂无导入/新增记录', '导入或新增数据后，会在这里留下近期记录，管理员可删除该次写入的数据。', '', 'clock'));
        return;
      }
      const isAdmin = App.isAdmin();
      dr.setBody(
        `<div class="mini-table"><div class="table-wrap"><table class="tbl">` +
        `<thead><tr><th>时间</th><th>方式</th><th>说明</th><th class="num">条数</th><th>操作人</th><th class="right">操作</th></tr></thead><tbody>` +
        list.map((r) =>
          `<tr>` +
          `<td class="mono small nowrap">${esc((r.created_at || '').slice(0, 16))}</td>` +
          `<td><span class="badge ${r.op_type === 'import' ? 'blue' : 'green'}">${r.op_type === 'import' ? '导入' : '新增'}</span></td>` +
          `<td class="wrap small"><div class="strong">${esc(r.title || '—')}</div>${r.detail ? `<div class="muted">${esc(r.detail)}</div>` : ''}</td>` +
          `<td class="num">${Number(r.row_count) || 0}</td>` +
          `<td class="small nowrap">${esc(r.created_by_name || '—')}</td>` +
          `<td class="ops">${isAdmin ? `<button class="btn link danger" type="button" data-rdel="${r.id}">删除记录</button>` : '<span class="muted small">—</span>'}</td>` +
          `</tr>`
        ).join('') +
        `</tbody></table></div></div>` +
        noticeHtml('info', isAdmin
          ? '删除记录会同时删除该次导入或新增写入的数据，仅管理员可操作，需要两次确认。'
          : '仅管理员可删除记录，当前账号仅可查看。'));
      dr.body.querySelectorAll('[data-rdel]').forEach((btn) => btn.addEventListener('click', () => {
        const r = list.find((x) => x.id === Number(btn.dataset.rdel));
        if (!r) return;
        const cnt = Number(r.row_count) || 0;
        const way = r.op_type === 'import' ? '导入' : '新增';
        doubleConfirmDelete({
          title: `删除${way}记录（${cnt} 条）`,
          text: '请核对以下记录，确认无误后进入第二步。',
          box: `<div><b>${esc((r.created_at || '').slice(0, 16))}</b> · ${way} · ${cnt} 条</div><div class="muted">${esc(r.title || '')}${r.detail ? ' · ' + esc(r.detail) : ''}</div>`,
          secondText: `再次确认：将删除该记录写入的 ${cnt} 条数据，且无法恢复。`,
          confirmLabel: `我已知晓，删除该记录及 ${cnt} 条数据`,
          onConfirm: async () => {
            const res = await api('/api/records/' + r.id, { method: 'DELETE', body: { confirm1: true, confirm2: true } });
            const deleted = Number(res.deleted) || 0;
            if (res.skipped_note) toast(`已删除 ${deleted} 条；${res.skipped_note}`, 'warn');
            else toast(`已删除 ${deleted} 条数据`, 'ok');
            if (opts.onChanged) { try { await opts.onChanged(); } catch (e) { /* 页面刷新失败不影响记录列表 */ } }
            await loadList();
          },
        });
      }));
    }
    loadList();
    return dr;
  }
  App.openRecordsDrawer = openRecordsDrawer;

  // ------------------------------------------------------------------ 日期区间
  function ymd(d) {
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  }
  function presetRange(key) {
    const now = new Date();
    if (key === 'year') return { date_from: now.getFullYear() + '-01-01', date_to: now.getFullYear() + '-12-31' };
    if (key === 'month') {
      const m = now.getMonth();
      return { date_from: ymd(new Date(now.getFullYear(), m, 1)), date_to: ymd(new Date(now.getFullYear(), m + 1, 0)) };
    }
    if (key === 'last90') {
      const s = new Date(now.getTime() - 89 * 86400000);
      return { date_from: ymd(s), date_to: ymd(now) };
    }
    return { date_from: '', date_to: '' };
  }
  function rangeFieldHtml(f, label) {
    return (
      `<div class="field"><label>${esc(label || '日期区间')}</label>` +
      `<div class="range-box">` +
      `<input type="date" class="input" data-range="from" value="${esc(f.date_from || '')}" aria-label="开始日期">` +
      `<span class="sep">至</span>` +
      `<input type="date" class="input" data-range="to" value="${esc(f.date_to || '')}" aria-label="结束日期">` +
      `</div></div>`
    );
  }
  function quickRangeHtml(f) {
    const presets = [['all', '全部'], ['month', '本月'], ['year', '本年'], ['last90', '近90天']];
    let active = '';
    presets.forEach(([k]) => {
      const p = presetRange(k);
      if ((f.date_from || '') === p.date_from && (f.date_to || '') === p.date_to) active = k;
    });
    return (
      `<div class="field"><label>快捷区间</label><div class="quick-range">` +
      presets.map(([k, label]) => `<button type="button" data-quick="${k}" class="${active === k ? 'active' : ''}">${label}</button>`).join('') +
      `</div></div>`
    );
  }
  function bindRange(root, f, apply) {
    root.querySelectorAll('[data-range]').forEach((inp) => {
      inp.addEventListener('change', () => {
        const from = root.querySelector('[data-range="from"]').value;
        const to = root.querySelector('[data-range="to"]').value;
        if (from && to && from > to) { toast('开始日期不能晚于结束日期', 'warn'); return; }
        f.date_from = from; f.date_to = to; apply();
      });
    });
    root.querySelectorAll('[data-quick]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const p = presetRange(btn.dataset.quick);
        f.date_from = p.date_from; f.date_to = p.date_to; apply();
      });
    });
  }
  App.rangeFieldHtml = rangeFieldHtml;
  App.quickRangeHtml = quickRangeHtml;
  App.bindRange = bindRange;
  App.presetRange = presetRange;

  // ------------------------------------------------------------------ 小工具
  function debounce(fn, ms) {
    let t = null;
    return function () {
      const args = arguments, ctx = this;
      clearTimeout(t);
      t = setTimeout(() => fn.apply(ctx, args), ms || 260);
    };
  }
  App.debounce = debounce;
  function loadingHtml(text) {
    return `<div class="loading"><div class="spinner"></div><div>${esc(text || '正在加载…')}</div></div>`;
  }
  App.loadingHtml = loadingHtml;
  function emptyHtml(title, text, actionHtml, icon) {
    return (
      `<div class="empty"><div class="empty-ico">${ico(icon || 'layers')}</div>` +
      `<div class="empty-title">${esc(title || '暂无数据')}</div>` +
      (text ? `<div class="empty-text">${esc(text)}</div>` : '') +
      (actionHtml || '') + `</div>`
    );
  }
  App.emptyHtml = emptyHtml;
  function noticeHtml(type, html) {
    return `<div class="notice ${type}">${ico(type === 'info' ? 'info' : 'alert')}<div>${html}</div></div>`;
  }
  App.noticeHtml = noticeHtml;
  function statusPill(status) {
    const map = { paid: ['paid', '已收清'], partial: ['partial', '部分收款'], unpaid: ['unpaid', '未收款'] };
    const p = map[status] || ['unpaid', status || '—'];
    return `<span class="pill ${p[0]}">${p[1]}</span>`;
  }
  App.statusPill = statusPill;
  function progressHtml(rate) {
    const r = Math.max(0, Math.min(1, Number(rate || 0)));
    const cls = r >= 0.999 ? '' : (r > 0 ? 'warn' : 'danger');
    return `<div class="progress ${cls}"><div class="bar"><i style="width:${(r * 100).toFixed(1)}%"></i></div><span class="pct">${(r * 100).toFixed(1)}%</span></div>`;
  }
  App.progressHtml = progressHtml;

  // ------------------------------------------------------------------ 分页
  // 所有列表默认每页 50 条，可切换 50 / 100 / 200 / 全部（选择记忆在浏览器本地）
  const PAGE_SIZES = [50, 100, 200, 0]; // 0 表示全部
  const PAGE_SIZE_KEY = 'ahjk.pageSize';
  const DEFAULT_PAGE_SIZE = 50;
  const pagerState = {};
  function pageSize() {
    let raw = null;
    try { raw = window.localStorage.getItem(PAGE_SIZE_KEY); } catch (e) { raw = null; }
    if (raw === null || raw === undefined) return DEFAULT_PAGE_SIZE;
    const n = Number(raw);
    return PAGE_SIZES.indexOf(n) >= 0 ? n : DEFAULT_PAGE_SIZE;
  }
  function setPageSize(n) {
    const v = Number(n);
    if (PAGE_SIZES.indexOf(v) < 0) return;
    try { window.localStorage.setItem(PAGE_SIZE_KEY, String(v)); } catch (e) { /* ignore */ }
  }
  function pagerReset(key) {
    if (key) { if (pagerState[key]) pagerState[key].page = 1; return; }
    Object.keys(pagerState).forEach((k) => { pagerState[k].page = 1; });
  }
  App.pageSize = pageSize;
  App.setPageSize = setPageSize;
  App.PAGE_SIZES = PAGE_SIZES;
  App.pagerReset = pagerReset;

  /**
   * 按当前每页条数切出当前页数据，并记住该列表的页码。
   * 返回 { rows: 当前页数据, total, page, pages, size, start }，rows 为原数组切片。
   */
  function paginate(key, rows) {
    const all = rows || [];
    const total = all.length;
    const size = pageSize();
    const pages = size > 0 ? Math.max(1, Math.ceil(total / size)) : 1;
    const st = pagerState[key] || (pagerState[key] = { page: 1 });
    let page = Number(st.page) || 1;
    if (page > pages) page = pages;
    if (page < 1) page = 1;
    st.page = page;
    const start = size > 0 ? (page - 1) * size : 0;
    const list = size > 0 ? all.slice(start, start + size) : all.slice();
    return { key, rows: list, total, page, pages, size, start };
  }
  App.paginate = paginate;

  function pagerNums(page, pages) {
    const out = [];
    if (pages <= 7) {
      for (let i = 1; i <= pages; i++) out.push(i);
      return out;
    }
    out.push(1);
    const from = Math.max(2, page - 1);
    const to = Math.min(pages - 1, page + 1);
    if (from > 2) out.push('...');
    for (let i = from; i <= to; i++) out.push(i);
    if (to < pages - 1) out.push('...');
    out.push(pages);
    return out;
  }

  // 分页条：左侧“共 N 条 · 第 x / y 页”，中间数字页码 + 上一页 / 下一页，右侧每页 50 / 100 / 200 / 全部
  function pagerHtml(pg, extraCls) {
    if (!pg || !pg.total) return '';
    const size = pg.size;
    const nums = pagerNums(pg.page, pg.pages);
    const nav = pg.pages > 1
      ? `<button class="pg-btn nav" type="button" data-pg="prev" ${pg.page <= 1 ? 'disabled' : ''}>上一页</button>` +
        nums.map((n) => (n === '...'
          ? '<span class="pg-gap">…</span>'
          : `<button class="pg-btn num${n === pg.page ? ' active' : ''}" type="button" data-pgnum="${n}"${n === pg.page ? ' aria-current="page"' : ''}>${n}</button>`)).join('') +
        `<button class="pg-btn nav" type="button" data-pg="next" ${pg.page >= pg.pages ? 'disabled' : ''}>下一页</button>`
      : '';
    const sizes = PAGE_SIZES.map((n) =>
      `<button class="pg-size${n === size ? ' active' : ''}" type="button" data-pgsize="${n}">${n === 0 ? '全部' : n}</button>`
    ).join('');
    return (
      `<div class="pager${extraCls ? ' ' + extraCls : ''}" data-pager="${esc(pg.key)}">` +
      `<div class="pager-info">共 <b>${pg.total}</b> 条` +
      (size > 0 ? ` · 第 <b>${pg.page}</b> / ${pg.pages} 页` : ' · 已显示全部') +
      (size > 0 && pg.total > 0 ? `（当前第 ${pg.start + 1}–${pg.start + pg.rows.length} 条）` : '') +
      `</div>` +
      `<div class="pager-nav">${nav}</div>` +
      `<div class="pager-size"><span>每页</span>${sizes}<span>条</span></div>` +
      `</div>`
    );
  }
  App.pagerHtml = pagerHtml;

  // 给 root 内的分页条绑定事件：翻页时改页码后调用 onChange() 重绘；切换每页条数后所有列表回到第 1 页
  function bindPager(root, key, onChange) {
    if (!root) return;
    const el = root.querySelector(`[data-pager="${key}"]`);
    if (!el) return;
    const st = pagerState[key] || (pagerState[key] = { page: 1 });
    function go(p) {
      if (p === st.page) return;
      st.page = p;
      onChange();
    }
    el.querySelectorAll('[data-pgnum]').forEach((b) => b.addEventListener('click', () => go(Number(b.dataset.pgnum))));
    const prev = el.querySelector('[data-pg="prev"]');
    if (prev) prev.addEventListener('click', () => { if (st.page > 1) go(st.page - 1); });
    const next = el.querySelector('[data-pg="next"]');
    if (next) next.addEventListener('click', () => go(st.page + 1));
    el.querySelectorAll('[data-pgsize]').forEach((b) => b.addEventListener('click', () => {
      const n = Number(b.dataset.pgsize);
      if (n === pageSize()) return;
      setPageSize(n);
      pagerReset(); // 所有分页列表回到第 1 页
      onChange();
    }));
  }
  App.bindPager = bindPager;

  // 读取表单值
  function fieldVal(root, name) {
    const el = root.querySelector(`[name="${name}"]`);
    if (!el) return '';
    return (el.value == null ? '' : String(el.value)).trim();
  }
  App.fieldVal = fieldVal;

  // 表单弹窗：onSubmit 返回 Promise；提交时禁用按钮
  function formModal(opts) {
    const m = openModal({
      title: opts.title,
      size: opts.size || 'md',
      html: opts.html,
      foot: opts.foot || (`<button class="btn" type="button" data-close>取消</button>` +
        `<button class="btn primary" type="button" data-submit>${esc(opts.submitText || '保存')}</button>`),
      onMount: opts.onMount,
      onClose: opts.onClose,
    });
    const btn = m.foot.querySelector('[data-submit]');
    btn.addEventListener('click', async () => {
      if (btn.disabled) return;
      const prev = btn.innerHTML;
      btn.disabled = true;
      btn.innerHTML = '<span class="spinner sm"></span>保存中…';
      try {
        await opts.onSubmit(m);
        m.close();
      } catch (e) {
        btn.disabled = false;
        btn.innerHTML = prev;
        toast(e.message || '保存失败', 'err');
      }
    });
    return m;
  }
  App.formModal = formModal;

  // 文件选择区（拖拽 + 点击）
  function bindDropZone(zone, input, onFiles) {
    zone.addEventListener('click', (e) => { if (e.target !== input) input.click(); });
    const pick = (files) => {
      if (!files.length) return;
      const bad = files.find((f) => !f.size);
      if (bad) { toast(`文件「${bad.name}」内容为空（0 字节），请确认文件已完整下载后重新选择`, 'warn'); input.value = ''; return; }
      onFiles(files);
    };
    input.addEventListener('change', () => { if (input.files && input.files.length) pick(Array.from(input.files)); });
    ['dragenter', 'dragover'].forEach((ev) => zone.addEventListener(ev, (e) => { e.preventDefault(); e.stopPropagation(); zone.classList.add('drag'); }));
    ['dragleave', 'drop'].forEach((ev) => zone.addEventListener(ev, (e) => { e.preventDefault(); e.stopPropagation(); zone.classList.remove('drag'); }));
    zone.addEventListener('drop', (e) => {
      const files = Array.from((e.dataTransfer && e.dataTransfer.files) || []);
      pick(files);
    });
  }
  App.bindDropZone = bindDropZone;

  function dropZoneHtml(title, hint, multiple, accept) {
    return (
      `<div class="drop-zone" data-dropzone>` +
      `<div class="dz-ico">${ico('upload')}</div>` +
      `<div class="dz-title">${esc(title || '点击选择文件，或将文件拖到此处')}</div>` +
      `<div class="dz-hint">${esc(hint || '')}</div>` +
      `<input type="file" ${multiple ? 'multiple' : ''} accept="${accept || ''}">` +
      `</div>`
    );
  }
  App.dropZoneHtml = dropZoneHtml;

  // ------------------------------------------------ 通用附件（证书扫描件 / 项目合同）
  const ATT_ACCEPT = '.jpg,.jpeg,.png,.webp,.bmp,.gif,.tif,.tiff,.pdf';

  function attLimitText(d) {
    const exts = (d && d.allowed_ext && d.allowed_ext.length ? d.allowed_ext : ['jpg', 'png', 'pdf'])
      .map((x) => String(x).toUpperCase()).join(' / ');
    const mb = (d && d.max_file_mb) || 30;
    const max = (d && d.max_per_owner) || 20;
    return `支持 ${exts}，单个文件 ≤ ${mb}MB，每条记录最多 ${max} 个；可点击选择或直接拖拽文件到列表区域`;
  }

  /**
   * 附件（扫描件）弹窗：列表、上传、预览、下载、删除。
   * opts: { ownerType: 'cert_company'|'cert_person'|'project', ownerId, title, subtitle, onChange(items), canUpload, canDelete }
   * canUpload / canDelete 默认 true；模块权限为「只新增不可删除」或「只浏览」时由调用方传入 false 隐藏对应操作。
   */
  App.openAttachmentsModal = function (opts) {
    opts = opts || {};
    const ownerType = opts.ownerType;
    const ownerId = Number(opts.ownerId || 0);
    const canUpload = opts.canUpload !== false;
    const canDelete = opts.canDelete !== false;
    const st = { items: [], meta: {} };

    const m = openModal({
      title: opts.title || '扫描件附件',
      size: 'lg',
      html:
        `<div class="att-wrap">` +
        (opts.subtitle ? `<div class="att-sub">${esc(opts.subtitle)}</div>` : '') +
        (canUpload
          ? `<div class="att-bar">` +
            `<button class="btn primary sm" type="button" data-att-pick><span data-ico="upload"></span>上传扫描件</button>` +
            `<input type="file" data-att-input multiple accept="${ATT_ACCEPT}" hidden>` +
            `<span class="att-hint" data-att-hint></span>` +
            `</div>`
          : `<div class="att-bar"><span class="att-hint" data-att-hint></span></div>`) +
        `<div class="att-loc" data-att-loc></div>` +
        `<div class="att-list" data-att-list></div>` +
        `</div>`,
      foot: `<button class="btn soft" type="button" data-close>关闭</button>`,
      onClose: () => { if (typeof opts.onChange === 'function') opts.onChange(st.items.slice()); },
    });

    const card = m.el;
    const listEl = card.querySelector('[data-att-list]');
    const hintEl = card.querySelector('[data-att-hint]');
    const locEl = card.querySelector('[data-att-loc]');
    const input = card.querySelector('[data-att-input]');
    const pickBtn = card.querySelector('[data-att-pick]');

    function renderList() {
      if (!st.items.length) {
        listEl.innerHTML =
          `<div class="att-empty">${ico('file')}<div><b>还没有上传扫描件</b><br>` +
          `<span>${canUpload ? '点击上方「上传扫描件」，或把文件拖到这里' : '当前账号对该模块没有上传权限'}</span></div></div>`;
        return;
      }
      listEl.innerHTML = st.items.map((a) => {
        const thumb = a.is_image
          ? `<span class="att-thumb"><img src="${esc(a.view_url)}" alt="" loading="lazy"></span>`
          : `<span class="att-thumb pdf">${ico('file')}</span>`;
        return (
          `<div class="att-row" data-id="${a.id}">` +
          thumb +
          `<div class="att-info">` +
            `<div class="att-name" title="${esc(a.name)}">${esc(a.name)}</div>` +
            `<div class="att-meta">${esc(a.size_label || '')}${a.uploaded_by ? ' · ' + esc(a.uploaded_by) : ''}${a.created_at ? ' · ' + esc(a.created_at) : ''}</div>` +
          `</div>` +
          `<div class="att-ops">` +
            `<button class="btn soft sm" type="button" data-att-view="${a.id}"><span data-ico="eye"></span>预览</button>` +
            `<button class="btn soft sm" type="button" data-att-dl="${a.id}"><span data-ico="download"></span>下载</button>` +
            (canDelete ? `<button class="btn soft sm danger" type="button" data-att-del="${a.id}"><span data-ico="trash"></span>删除</button>` : '') +
          `</div>` +
          `</div>`
        );
      }).join('');
      renderIcons(listEl);
    }

    async function load() {
      listEl.innerHTML = loadingHtml('正在加载扫描件…');
      try {
        const d = await api('/api/attachments' + qs({ owner_type: ownerType, owner_id: ownerId }));
        st.items = d.attachments || [];
        st.meta = d || {};
        hintEl.textContent = attLimitText(d);
        if (d.folder) {
          if (d.attach_dir_custom && d.attach_dir) {
            const rel = String(d.folder).replace(/^附件\/?/, '');
            locEl.innerHTML = `存放位置：<b>${esc(d.attach_dir.replace(/[\\/]+$/, '') + (rel ? '/' + rel : ''))}</b>（自定义附件目录 FINANCE_ATTACH_DIR，请与 data 目录一起备份）`;
          } else {
            locEl.innerHTML = `存放位置：<b>data/${esc(d.folder)}</b>（Docker / NAS 为 <b>/data/${esc(d.folder)}</b>，随 data 目录一起备份）`;
          }
        } else {
          locEl.innerHTML = '';
        }
        renderList();
      } catch (e) {
        listEl.innerHTML = `<div class="att-empty err">${ico('alert')}<div>${esc((e && e.message) || '加载失败')}</div></div>`;
      }
    }

    async function upload(files) {
      const arr = Array.from(files || []);
      if (!arr.length) return;
      const maxMb = Number(st.meta.max_file_mb || 30);
      const bad = arr.find((f) => !f.size);
      if (bad) { toast(`文件「${bad.name}」内容为空（0 字节），请确认扫描件已完整保存后重新选择`, 'warn'); input.value = ''; return; }
      const tooBig = arr.find((f) => f.size > maxMb * 1024 * 1024);
      if (tooBig) { toast(`文件「${tooBig.name}」超过 ${maxMb}MB，请压缩后再上传`, 'warn'); input.value = ''; return; }
      const fd = new FormData();
      fd.append('owner_type', ownerType);
      fd.append('owner_id', String(ownerId));
      arr.forEach((f) => fd.append('files', f, f.name));
      const prev = pickBtn.innerHTML;
      pickBtn.disabled = true;
      pickBtn.innerHTML = `<span class="spinner sm"></span>上传中…`;
      try {
        const d = await api('/api/attachments', { method: 'POST', form: fd });
        toast(`已上传 ${d.count || arr.length} 个扫描件`, 'ok');
        await load();
        if (typeof opts.onChange === 'function') opts.onChange(st.items.slice());
      } catch (e) {
        toast((e && e.message) || '上传失败', 'err');
      } finally {
        pickBtn.disabled = false;
        pickBtn.innerHTML = prev;
        renderIcons(pickBtn);
        input.value = '';
      }
    }

    async function download(a) {
      try {
        let res;
        try { res = await fetch(a.download_url); } catch (e) { throw new Error('无法连接到本地服务，请确认程序仍在运行'); }
        if (!res.ok) {
          let msg = '下载失败（' + res.status + '）';
          try { const d = await res.json(); msg = d.error || msg; } catch (e) { /* ignore */ }
          throw new Error(msg);
        }
        const blob = await res.blob();
        const href = URL.createObjectURL(blob);
        const el = document.createElement('a');
        el.href = href;
        el.download = a.name || '附件';
        document.body.appendChild(el);
        el.click();
        setTimeout(() => { URL.revokeObjectURL(href); el.remove(); }, 1000);
        toast('已下载：' + (a.name || '附件'), 'ok');
      } catch (e) {
        toast((e && e.message) || '下载失败', 'err');
      }
    }

    function preview(a) {
      const title = `预览 · ${esc(a.name)}`;
      const foot =
        `<a class="btn soft" href="${esc(a.view_url)}" target="_blank" rel="noopener">新窗口打开</a>` +
        `<button class="btn soft" type="button" data-att-pv-dl>下载</button>` +
        `<button class="btn primary" type="button" data-close>关闭</button>`;
      const html = a.is_pdf
        ? `<div class="att-preview pdf"><iframe src="${esc(a.view_url)}" title="${esc(a.name)}"></iframe></div>`
        : `<div class="att-preview img"><img src="${esc(a.view_url)}" alt="${esc(a.name)}"></div>`;
      openModal({
        title,
        size: 'xl',
        html,
        foot,
        onMount: (pcard) => {
          const dl = pcard.querySelector('[data-att-pv-dl]');
          if (dl) dl.addEventListener('click', () => download(a));
        },
      });
    }

    function remove(a) {
      confirmDialog({
        title: '删除扫描件',
        text: `确定删除「${esc(a.name)}」吗？<br>附件文件会一并从磁盘删除，<b>不可恢复</b>。`,
        okText: '删除',
        onOk: async () => {
          await api('/api/attachments/' + a.id, { method: 'DELETE' });
          toast('已删除扫描件', 'ok');
          await load();
          if (typeof opts.onChange === 'function') opts.onChange(st.items.slice());
        },
      });
    }

    if (pickBtn && input) {
      pickBtn.addEventListener('click', () => input.click());
      input.addEventListener('change', () => { if (input.files && input.files.length) upload(input.files); });

      ['dragenter', 'dragover'].forEach((ev) => listEl.addEventListener(ev, (e) => { e.preventDefault(); e.stopPropagation(); listEl.classList.add('drag'); }));
      ['dragleave', 'drop'].forEach((ev) => listEl.addEventListener(ev, (e) => { e.preventDefault(); e.stopPropagation(); listEl.classList.remove('drag'); }));
      listEl.addEventListener('drop', (e) => {
        const files = Array.from((e.dataTransfer && e.dataTransfer.files) || []);
        if (files.length) upload(files);
      });
    }

    listEl.addEventListener('click', (e) => {
      const t = e.target && e.target.closest ? e.target.closest('button') : null;
      if (!t) return;
      const id = Number(t.dataset.attView || t.dataset.attDl || t.dataset.attDel || 0);
      const a = st.items.find((x) => x.id === id);
      if (!a) return;
      if (t.dataset.attView) preview(a);
      else if (t.dataset.attDl) download(a);
      else if (t.dataset.attDel) remove(a);
    });

    load();
    return m;
  };


  // 刷新 bootstrap 数据
  App.reloadBootstrap = async function (companyId) {
    const cid = companyId || App.state.companyId;
    const d = await api('/api/bootstrap' + qs({ company_id: cid }));
    App.state.companies = d.companies;
    App.state.companyId = d.company_id;
    App.state.accounts = d.accounts;
    App.state.feeTypes = d.fee_types;
    App.state.loaded = true;
    return d;
  };
  App.company = function () {
    return App.state.companies.find((c) => c.id === App.state.companyId) || null;
  };
  App.companyName = function () { const c = App.company(); return c ? c.name : ''; };
  App.account = function (id) {
    return App.state.accounts.find((a) => a.id === Number(id)) || null;
  };
  App.accountLabel = function (id) {
    const a = App.account(id);
    return a ? a.label : '—';
  };

  // 通用错误渲染
  App.renderError = function (container, err) {
    container.innerHTML =
      `<div class="card"><div class="empty">` +
      `<div class="empty-ico" style="background:var(--red-soft);color:var(--red)">${ico('alert')}</div>` +
      `<div class="empty-title">加载失败</div>` +
      `<div class="empty-text">${esc((err && err.message) || '未知错误')}</div>` +
      `<button class="btn soft" type="button" onclick="location.reload()">${ico('refresh')}重新加载</button>` +
      `</div></div>`;
  };

  // 在容器上绑定“点击事件委托”
  App.on = function (root, selector, event, handler) {
    root.querySelectorAll(selector).forEach((el) => el.addEventListener(event, (e) => handler(e, el)));
  };
})();
