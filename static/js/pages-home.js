/* 首页：部门概览（财务部账户余额 / 保证金待退还；业务部无概览；综合部证书数量与临期预警） */
(function () {
  'use strict';
  const { api, esc, fmtNum, ico, qs, loadingHtml, toast } = App;

  const DEPT_ICON = { finance: 'bank', business: 'coins', general: 'shield' };
  const MOD_ICON = {
    ledger: 'ledger', reimburse: 'wallet', projects: 'folder', invoices: 'receipt', parties: 'building',
    collections: 'coins', guarantee: 'shield', summary: 'chart',
    biz_settlement: 'coins', warehouse: 'layers', certificates: 'shield',
  };

  let seq = 0;
  function reset() { seq++; }

  function money(v) {
    const n = Number(v || 0);
    return (n < 0 ? '-¥' : '¥') + fmtNum(Math.abs(n));
  }

  function stateBadge(x) {
    const map = {
      expired: ['red', '已过期'], urgent: ['gold', '临期'], warn: ['blue', '预警'],
      long: ['neutral', '长期有效'], ok: ['green', '正常'],
    };
    const p = map[x.state] || ['neutral', x.state_label || '—'];
    return `<span class="badge ${p[0]}">${p[1]}</span>`;
  }

  function modLinks(mods) {
    if (!mods || !mods.length) return `<div class="dept-empty">暂无可访问模块，请联系管理员在「用户设置」中分配权限。</div>`;
    return `<div class="dept-mods">` + mods.map((m) =>
      `<a class="dept-mod" href="#/${esc(m.key)}"><span class="dept-mod-ico">${ico(MOD_ICON[m.key] || 'layers')}</span>` +
      `<span>${esc(m.name)}</span>${ico('arrow', 14)}</a>`
    ).join('') + `</div>`;
  }

  function financeBlock(d) {
    const ov = d.overview;
    if (!ov) return '';
    const mods = d.modules || [];
    const canLedger = mods.some((m) => m.key === 'ledger');
    const canDep = mods.some((m) => m.key === 'guarantee');
    const stat = (cls, label, value, sub, href, can) => {
      const inner =
        `<span class="label">${label}</span>` +
        `<span class="value ${cls}">${value}</span>` +
        `<span class="sub">${sub}</span>`;
      return can
        ? `<a class="dept-stat" href="${href}">${inner}<span class="dept-stat-go">查看明细 ${ico('arrow', 12)}</span></a>`
        : `<div class="dept-stat">${inner}</div>`;
    };
    return (
      `<div class="dept-stats">` +
      stat('income', '账户余额合计', money(ov.account_balance), `${ov.account_count || 0} 个银行账户`, '#/ledger', canLedger) +
      stat('balance', '保证金待退还金额', money(ov.deposit_pending), `${ov.deposit_pending_count || 0} 笔待退回`, '#/guarantee', canDep) +
      `</div>`
    );
  }

  function businessBlock() {
    return `<div class="dept-note">按项目编码独立建立结算台账（进项税差额、成本票差额、支付与发票剩余金额、库存金额等），首页不显示概览。</div>`;
  }

  function generalBlock(d) {
    const ov = d.overview;
    if (!ov) return '';
    const urgent = (ov.urgent_items || []).slice(0, 5);
    const moreUrgent = Math.max(0, (ov.cert_urgent_count || 0) + (ov.cert_expired_count || 0) - urgent.length);
    const list = urgent.length
      ? `<div class="dept-alert-list">` + urgent.map((x) => {
          const days = x.days_left;
          const tail = days == null ? '' : (days < 0 ? `已过期 ${Math.abs(days)} 天` : `剩 ${days} 天`);
          return (
            `<div class="dept-alert-item">` +
            `${stateBadge(x)}` +
            `<span class="dept-alert-name ellipsis" title="${esc(x.name || '')}">${x.kind === 'person' ? '人员 · ' : '公司 · '}${esc(x.name || '')}</span>` +
            `<span class="dept-alert-date mono">${esc(x.expiry_date || '')}${tail ? ' · ' + tail : ''}</span>` +
            `</div>`
          );
        }).join('') +
        (moreUrgent ? `<div class="small muted dept-alert-more">还有 ${moreUrgent} 项临期 / 过期证书…</div>` : '') +
        `</div>`
      : `<div class="dept-ok">${ico('check')}暂无 3 个月内到期或已过期的证书</div>`;
    return (
      `<div class="dept-stats three">` +
      `<a class="dept-stat" href="#/certificates"><span class="label">证书总数</span><span class="value">${ov.cert_total || 0}<small> 本</small></span><span class="sub">公司证书 ${ov.cert_company_count || 0} · 人员证书 ${ov.cert_person_count || 0}</span></a>` +
      `<a class="dept-stat" href="#/certificates"><span class="label">6 个月内预警</span><span class="value ${ov.cert_warn_count ? 'warn' : ''}">${ov.cert_warn_count || 0}<small> 项</small></span><span class="sub">到期前 6 个月开始预警</span></a>` +
      `<a class="dept-stat" href="#/certificates"><span class="label">3 个月内临期 / 已过期</span><span class="value ${((ov.cert_urgent_count || 0) + (ov.cert_expired_count || 0)) ? 'danger' : ''}">${(ov.cert_urgent_count || 0) + (ov.cert_expired_count || 0)}<small> 项</small></span><span class="sub">过期 ${ov.cert_expired_count || 0} 项 · 临期 ${ov.cert_urgent_count || 0} 项</span></a>` +
      `</div>` + list
    );
  }

  function paint(container, data) {
    const depts = data.departments || [];
    const user = data.user || {};
    const cards = depts.map((d) => {
      let body = '';
      if (d.key === 'finance') body = financeBlock(d);
      else if (d.key === 'general') body = generalBlock(d);
      else if (d.key === 'business') body = businessBlock();
      return (
        `<div class="dept-card">` +
        `<div class="dept-head">` +
        `<div class="dept-ico">${ico(DEPT_ICON[d.key] || 'layers')}</div>` +
        `<div class="dept-title-wrap"><div class="dept-name">${esc(d.name)}</div><div class="dept-desc">${esc(d.desc || '')}</div></div>` +
        (d.modules && d.modules.length ? `<span class="badge outline dept-count">${d.modules.length} 个模块</span>` : '') +
        `</div>` +
        `<div class="dept-body">` + body +
        (d.modules && d.modules.length ? `<div class="dept-sec-title">模块入口</div>` + modLinks(d.modules) : '') +
        `</div></div>`
      );
    }).join('');

    const adminCard = data.is_admin
      ? `<div class="dept-card admin-card">` +
        `<div class="dept-head">` +
        `<div class="dept-ico">${ico('sliders')}</div>` +
        `<div class="dept-title-wrap"><div class="dept-name">系统管理</div><div class="dept-desc">用户权限与费用类型维护（仅管理员可见）</div></div>` +
        `</div>` +
        `<div class="dept-body"><div class="dept-mods">` +
        `<a class="dept-mod" href="#/users"><span class="dept-mod-ico">${ico('user')}</span><span>用户设置</span>${ico('arrow', 14)}</a>` +
        `<a class="dept-mod" href="#/types"><span class="dept-mod-ico">${ico('sliders')}</span><span>费用类型管理</span>${ico('arrow', 14)}</a>` +
        `</div></div></div>`
      : '';

    container.innerHTML =
      `<div class="page-head home-head">` +
      `<div>` +
      `<div class="page-title"><span class="num-tag">首页</span>企业自用办公系统</div>` +
      `<div class="page-desc">${esc(App.companyName() || '')} · 欢迎，<b>${esc(user.username || '')}</b>（${data.is_admin ? '管理员' : '普通用户'}）。按部门查看概览与模块入口，点击模块卡片进入对应功能。</div>` +
      `</div>` +
      `<div class="page-actions"><span class="badge outline">${data.is_admin ? '全部模块' : `已开通 ${(user.permissions || []).length} 个模块`}</span></div>` +
      `</div>` +
      (depts.length || adminCard ? `<div class="dept-grid">${cards}${adminCard}</div>` : '<div class="card"><div class="empty">暂无可访问的部门与模块</div></div>');
  }

  async function render(container) {
    container.innerHTML = loadingHtml('正在加载部门概览…');
    const my = ++seq;
    let data;
    try {
      data = await api('/api/home/overview' + qs({ company_id: App.state.companyId }));
    } catch (e) {
      if (my !== seq) return;
      App.renderError(container, e);
      return;
    }
    if (my !== seq) return;
    paint(container, data);
  }

  App.Pages.home = { render, reset };
})();
