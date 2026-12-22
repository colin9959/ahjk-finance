/* 首页：部门概览与待办（财务部余额 / 保证金 / 待办；工程部采购待办；综合部证书预警；待我审批；手机端优先展示待审批与提醒） */
(function () {
  'use strict';
  const { api, esc, fmtNum, ico, qs, loadingHtml } = App;

  const DEPT_ICON = { finance: 'bank', business: 'coins', general: 'shield', purchase: 'inbox' };
  const MOD_ICON = {
    ledger: 'ledger', loans: 'coins', reimburse: 'wallet', projects: 'folder', invoices: 'receipt', parties: 'building',
    collections: 'coins', guarantee: 'shield', summary: 'chart',
    approval_payment: 'stamp', approval_invoice: 'stamp', approval_deposit: 'stamp', approval_purchase: 'stamp',
    biz_settlement: 'coins', warehouse: 'layers', certificates: 'shield',
  };
  const PAGE_OF_KIND = {
    payment: 'approval_payment', invoice: 'approval_invoice', deposit: 'approval_deposit', purchase: 'approval_purchase',
  };

  let seq = 0;
  let mobileDesktopView = false;
  function reset() { seq++; mobileDesktopView = false; }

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

  function isFinanceUser(data) {
    const u = data.user || {};
    return !!data.is_admin || (u.departments || []).indexOf('财务部') >= 0;
  }

  function modLinks(mods) {
    if (!mods || !mods.length) return `<div class="dept-empty">暂无可访问模块，请联系管理员在「用户设置」中分配权限。</div>`;
    return `<div class="dept-mods">` + mods.map((m) =>
      `<a class="dept-mod" href="#/${esc(m.key)}"><span class="dept-mod-ico">${ico(MOD_ICON[m.key] || 'layers')}</span>` +
      `<span>${esc(m.name)}</span>${ico('arrow', 14)}</a>`
    ).join('') + `</div>`;
  }

  // 待办条目（财务部 / 工程部）：点击直接打开对应审批详情
  function todoItemHtml(x, goText) {
    const page = PAGE_OF_KIND[x.kind] || 'approval_payment';
    const title = x.project_name || x.summary || x.kind_label;
    return (
      `<a class="todo-item" href="#/${page}" data-approval-kind="${esc(x.kind)}" data-approval-id="${x.id}">` +
      `<span class="todo-ico">${ico('stamp')}</span>` +
      `<span class="todo-main">` +
      `<span class="todo-title"><b>${esc(x.kind_label)}</b> · ${esc(title)}</span>` +
      `<span class="todo-sub">${esc(x.todo_text || '')}${x.amount ? ' · ' + esc(x.amount_text) + ' 元' : ''}${x.applicant_name ? ' · 申请人 ' + esc(x.applicant_name) : ''}</span>` +
      `</span>` +
      `<span class="todo-go">${esc(goText || '去办理')}${ico('arrow', 13)}</span>` +
      `</a>`
    );
  }

  // 待我审批条目
  function approveTodoHtml(x) {
    const page = PAGE_OF_KIND[x.kind] || 'approval_payment';
    const title = x.project_name || x.summary || x.kind_label;
    const sub = [
      x.summary || '', x.amount ? x.amount_text + ' 元' : '',
      '申请人 ' + (x.applicant_name || '—'), (x.created_at || '').slice(0, 16),
    ].filter(Boolean).join(' · ');
    return (
      `<a class="todo-item" href="#/${page}" data-approval-kind="${esc(x.kind)}" data-approval-id="${x.id}">` +
      `<span class="todo-ico warn">${ico('check')}</span>` +
      `<span class="todo-main">` +
      `<span class="todo-title"><b>${esc(x.kind_label)}</b> · ${esc(title)}</span>` +
      `<span class="todo-sub">${esc(sub)}</span>` +
      `</span>` +
      `<span class="todo-go">去审批${ico('arrow', 13)}</span>` +
      `</a>`
    );
  }

  function financeBlock(d, data) {
    const ov = d.overview;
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
    let stats = '';
    if (ov) {
      stats =
        `<div class="dept-stats">` +
        stat('income', '账户余额合计', money(ov.account_balance), `${ov.account_count || 0} 个银行账户`, '#/ledger', canLedger) +
        stat('balance', '保证金待退还金额', money(ov.deposit_pending), `${ov.deposit_pending_count || 0} 笔待退回`, '#/guarantee', canDep) +
        `</div>`;
    }
    let todoHtml = '';
    if (isFinanceUser(data)) {
      const list = (data.todos && data.todos.finance) || [];
      todoHtml =
        `<div class="dept-sec-title">财务部待办事项${list.length ? `（${list.length}）` : ''}</div>` +
        (list.length
          ? `<div class="todo-list">${list.map((x) => todoItemHtml(x, '去办理')).join('')}</div>`
          : `<div class="dept-ok">${ico('check')}暂无待办理的付款 / 开票 / 保证金事项</div>`);
    }
    return stats + todoHtml;
  }

  function businessBlock(d) {
    const ov = d && d.overview;
    if (!ov) {
      return `<div class="dept-note">招投标一览表 · 合作项目结算台账（进项税差额、成本票差额、支付与发票剩余金额、库存金额等）。</div>`;
    }
    const items = ov.items || [];
    const total = Number(ov.total || 0);
    const urgent = Number(ov.urgent_count || 0);
    const soonOnly = Number(ov.soon_count || 0);
    const limit = 5;
    const more = Math.max(0, total - limit);
    const list = items.length
      ? `<div class="dept-alert-list">` + items.slice(0, limit).map((x) => {
          const days = Number(x.days_left || 0);
          const tail = days <= 0 ? '今天开标' : `剩 ${days} 天`;
          const isUrgent = x.level === 'urgent';
          return (
            `<a class="dept-alert-item" href="#/bidding" title="${esc(x.project_name || '')}">` +
            `<span class="badge ${isUrgent ? 'red' : 'gold'}">${isUrgent ? '临期' : '临近'}</span>` +
            `<span class="dept-alert-name ellipsis">${esc(x.project_name || '—')}</span>` +
            `<span class="dept-alert-date mono">${esc(x.date || '')}${x.time ? ' ' + esc(x.time) : ''} · ${tail}</span>` +
            `</a>`
          );
        }).join('') +
        (more ? `<div class="small muted dept-alert-more">还有 ${more} 项 10 天内开标，点击首页业务部或招投标一览表查看全部…</div>` : '') +
        `</div>`
      : `<div class="dept-ok">${ico('check')}近 10 天内暂无“是否参与 = 是”项目的开标</div>`;
    return (
      `<div class="dept-stats">` +
      `<a class="dept-stat" href="#/bidding"><span class="label">3 天内临期开标</span><span class="value ${urgent ? 'danger' : ''}">${urgent}<small> 项</small></span><span class="sub">剩余 ≤3 天（含今天）· 是否参与 = 是</span><span class="dept-stat-go">查看招投标一览表 ${ico('arrow', 12)}</span></a>` +
      `<a class="dept-stat" href="#/bidding"><span class="label">10 天内即将开标</span><span class="value ${total ? 'warn' : ''}">${total}<small> 项</small></span><span class="sub">其中 3 天内临期 ${urgent} 项 · 4–10 天临近 ${soonOnly} 项</span><span class="dept-stat-go">查看招投标一览表 ${ico('arrow', 12)}</span></a>` +
      `</div>` + list
    );
  }

  function purchaseBlock(d, data) {
    const list = (data.todos && data.todos.purchase) || [];
    return (
      `<div class="dept-note">采购申请审批全部通过后，推送至该笔采购申请人的「工程部待办事项」：该笔采购需办理“上传收货单（可选）-填写收货时间-点击确认收货”。</div>` +
      `<div class="dept-sec-title">工程部待办事项${list.length ? `（${list.length}）` : ''}</div>` +
      (list.length
        ? `<div class="todo-list">${list.map((x) => todoItemHtml(x, '去确认收货')).join('')}</div>`
        : `<div class="dept-ok">${ico('check')}暂无待确认收货的采购事项</div>`)
    );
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

  // ------------------------------------------------------------------ 手机端首页（v1.3.9）
  // 手机网页登录后：待我审批（最醒目）→ 我的待办 → 主要提醒事项 → 全部功能九宫格
  function mobileReminders(data) {
    const depts = data.departments || [];
    const fin = depts.find((d) => d.key === 'finance');
    const gen = depts.find((d) => d.key === 'general');
    const biz = depts.find((d) => d.key === 'business');
    const finOv = fin && fin.overview;
    const genOv = gen && gen.overview;
    const bizOv = biz && biz.overview;
    const items = [];
    if (bizOv && (bizOv.total || 0) > 0) {
      const list = (bizOv.items || []).slice(0, 4);
      list.forEach((x) => {
        const days = Number(x.days_left || 0);
        const tail = days <= 0 ? '今天开标' : `剩 ${days} 天`;
        const isUrgent = x.level === 'urgent';
        items.push({
          cls: isUrgent ? 'red' : 'gold', ico: 'clock',
          title: `开标${isUrgent ? '临期' : '临近'} · ${x.project_name || ''}`,
          sub: `${x.date || ''}${x.time ? ' ' + x.time : ''} · ${tail}${x.region ? ' · ' + x.region : ''} · 点击查看招投标一览表`,
          href: '#/bidding',
        });
      });
      const moreBiz = Math.max(0, Number(bizOv.total || 0) - list.length);
      if (moreBiz > 0) {
        items.push({
          cls: 'gold', ico: 'clock',
          title: `还有 ${moreBiz} 项 10 天内开标`,
          sub: '业务部 · 招投标一览表 · 点击查看全部',
          href: '#/bidding',
        });
      }
    }
    if (finOv && (finOv.deposit_pending_count || 0) > 0) {
      items.push({
        cls: 'gold', ico: 'shield',
        title: `保证金待退还 ${finOv.deposit_pending_count} 笔 · ${money(finOv.deposit_pending)}`,
        sub: '财务部 · 保证金查询 · 点击查看明细',
        href: '#/guarantee',
      });
    }
    if (genOv) {
      const urgent = (genOv.urgent_items || []).slice(0, 5);
      urgent.forEach((x) => {
        const days = x.days_left;
        const tail = days == null ? '' : (days < 0 ? `已过期 ${Math.abs(days)} 天` : `剩 ${days} 天`);
        items.push({
          cls: x.state === 'expired' ? 'red' : 'gold', ico: 'clock',
          title: `${x.kind === 'person' ? '人员证书' : '公司证书'} · ${x.name || ''}`,
          sub: `${x.expiry_date || ''}${tail ? ' · ' + tail : ''} · 点击查看证书统计`,
          href: '#/certificates',
        });
      });
      const more = Math.max(0, (genOv.cert_urgent_count || 0) + (genOv.cert_expired_count || 0) - urgent.length);
      if (more > 0) {
        items.push({
          cls: 'red', ico: 'clock',
          title: `还有 ${more} 项证书 3 个月内到期或已过期`,
          sub: '综合部 · 证书统计 · 点击查看全部',
          href: '#/certificates',
        });
      }
    }
    return items;
  }

  function mobileTodoHtml(data) {
    const todos = data.todos || {};
    const fin = todos.finance || [];
    const pur = todos.purchase || [];
    const parts = [];
    if (isFinanceUser(data)) {
      parts.push(
        `<div class="m-sec-title">财务部待办${fin.length ? `（${fin.length}）` : ''}</div>` +
        (fin.length
          ? `<div class="todo-list">${fin.map((x) => todoItemHtml(x, '去办理')).join('')}</div>`
          : `<div class="dept-ok">${ico('check')}暂无待办理的付款 / 开票 / 保证金事项</div>`)
      );
    }
    if (data.is_admin || pur.length) {
      parts.push(
        `<div class="m-sec-title">工程部待办${pur.length ? `（${pur.length}）` : ''}</div>` +
        (pur.length
          ? `<div class="todo-list">${pur.map((x) => todoItemHtml(x, '去确认收货')).join('')}</div>`
          : `<div class="dept-ok">${ico('check')}暂无待确认收货的采购事项</div>`)
      );
    }
    if (!parts.length) return `<div class="dept-ok">${ico('check')}暂无待办事项</div>`;
    return parts.join('');
  }

  function paintMobile(container, data) {
    const depts = data.departments || [];
    const user = data.user || {};
    const appTodos = (data.todos && data.todos.approval) || [];
    const mods = [];
    depts.forEach((d) => (d.modules || []).forEach((m) => mods.push(m)));
    if (data.is_admin) {
      mods.push({ key: 'users', name: '用户设置', _ico: 'user' });
      mods.push({ key: 'types', name: '费用类型管理', _ico: 'sliders' });
    }
    const grid = mods.length
      ? `<div class="m-grid" data-m-grid>` + mods.map((m) =>
          `<a class="m-grid-item" href="#/${esc(m.key)}"><span class="m-grid-ico">${ico(m._ico || MOD_ICON[m.key] || 'layers')}</span>` +
          `<span class="m-grid-name">${esc(m.name)}</span></a>`
        ).join('') + `</div>`
      : `<div class="dept-empty">暂无可访问模块，请联系管理员在「用户设置」中分配权限。</div>`;

    const approveBody = appTodos.length
      ? `<div class="todo-list">${appTodos.map(approveTodoHtml).join('')}</div>`
      : `<div class="dept-ok">${ico('check')}暂无待您审批的事项</div>`;

    const reminders = mobileReminders(data);
    const remindBody = reminders.length
      ? `<div class="m-remind-list">` + reminders.map((r) =>
          `<a class="m-remind-item ${r.cls}" href="${r.href}"><span class="m-remind-ico">${ico(r.ico)}</span>` +
          `<span class="m-remind-main"><span class="m-remind-title">${esc(r.title)}</span><span class="m-remind-sub">${esc(r.sub)}</span></span>` +
          `<span class="m-remind-go">${ico('chevron', 14)}</span></a>`
        ).join('') + `</div>`
      : `<div class="dept-ok">${ico('check')}暂无需要关注的提醒事项</div>`;

    const roleText = data.is_admin ? '管理员' : '普通用户';
    const deptList = (user.departments || []).length ? ` · ${esc((user.departments || []).join(' / '))}` : '';
    const dateText = App.todayStr ? App.todayStr() : '';

    container.innerHTML =
      `<div class="m-home">` +
        `<div class="m-home-head">` +
          `<div class="m-home-hi">您好，<b>${esc(user.username || '')}</b><span class="badge outline">${roleText}${deptList}</span></div>` +
          `<div class="m-home-sub">${esc(App.companyName() || '')}${dateText ? ' · ' + dateText : ''} · 点击待审批事项可直接打开办理</div>` +
        `</div>` +
        `<div class="card m-approve-card${appTodos.length ? ' has' : ''}">` +
          `<div class="m-card-head">` +
            `<div class="m-card-title">${ico('stamp')}待我审批${appTodos.length ? `<span class="m-badge">${appTodos.length}</span>` : ''}</div>` +
            `<span class="m-card-tip">${appTodos.length ? '优先处理' : '当前无待审批'}</span>` +
          `</div>` +
          `<div class="m-card-body">${approveBody}</div>` +
        `</div>` +
        `<div class="card m-sec-card">` +
          `<div class="m-card-head"><div class="m-card-title">${ico('inbox')}我的待办</div></div>` +
          `<div class="m-card-body">${mobileTodoHtml(data)}</div>` +
        `</div>` +
        `<div class="card m-sec-card">` +
          `<div class="m-card-head"><div class="m-card-title">${ico('alert')}主要提醒事项${reminders.length ? `<span class="m-badge soft">${reminders.length}</span>` : ''}</div></div>` +
          `<div class="m-card-body">${remindBody}</div>` +
        `</div>` +
        `<div class="card m-sec-card">` +
          `<div class="m-card-head"><div class="m-card-title">${ico('layers')}全部功能</div>` +
            `<button class="btn link sm" type="button" data-m-act="dept">按部门查看概览</button></div>` +
          `<div class="m-card-body">${grid}</div>` +
        `</div>` +
      `</div>`;

    bindApprovalClicks(container);
    const deptBtn = container.querySelector('[data-m-act="dept"]');
    if (deptBtn) deptBtn.addEventListener('click', () => {
      mobileDesktopView = true;
      paint(container, data);
    });
  }

  function bindApprovalClicks(container) {
    container.querySelectorAll('[data-approval-id]').forEach((el) => el.addEventListener('click', (e) => {
      if (typeof App.openApproval !== 'function') return;
      e.preventDefault();
      App.openApproval(el.dataset.approvalKind, Number(el.dataset.approvalId));
    }));
  }

  function paint(container, data) {
    if (App.isMobile() && !mobileDesktopView) { paintMobile(container, data); return; }
    const depts = data.departments || [];
    const user = data.user || {};
    const todos = data.todos || {};
    const appTodos = todos.approval || [];
    const cards = depts.map((d) => {
      let body = '';
      if (d.key === 'finance') body = financeBlock(d, data);
      else if (d.key === 'general') body = generalBlock(d);
      else if (d.key === 'business') body = businessBlock(d);
      else if (d.key === 'purchase') body = purchaseBlock(d, data);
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
        `<div class="dept-title-wrap"><div class="dept-name">系统管理</div><div class="dept-desc">用户部门 / 职务 / 权限与费用类型维护（仅管理员可见）</div></div>` +
        `</div>` +
        `<div class="dept-body"><div class="dept-mods">` +
        `<a class="dept-mod" href="#/users"><span class="dept-mod-ico">${ico('user')}</span><span>用户设置</span>${ico('arrow', 14)}</a>` +
        `<a class="dept-mod" href="#/types"><span class="dept-mod-ico">${ico('sliders')}</span><span>费用类型管理</span>${ico('arrow', 14)}</a>` +
        `</div></div></div>`
      : '';

    const todoCard = appTodos.length
      ? `<div class="card home-todo-card">` +
        `<div class="card-head"><div><div class="card-title"><span class="dot"></span>待我审批（${appTodos.length}）</div>` +
        `<div class="card-sub">以下申请当前流转到您审批，点击可直接打开审批详情</div></div></div>` +
        `<div class="card-body"><div class="todo-list">${appTodos.map(approveTodoHtml).join('')}</div></div></div>`
      : '';

    const roleText = data.is_admin ? '管理员' : '普通用户';
    const deptText = (user.departments || []).length ? ` · ${esc((user.departments || []).join(' / '))}` : '';
    const titleText = user.title ? ` · ${esc(user.title)}` : '';
    container.innerHTML =
      `<div class="page-head home-head">` +
      `<div>` +
      `<div class="page-title"><span class="num-tag">首页</span>企业自用办公系统</div>` +
      `<div class="page-desc">${esc(App.companyName() || '')} · 欢迎，<b>${esc(user.username || '')}</b>（${roleText}${deptText}${titleText}）。按部门查看概览、待办与模块入口，点击待办可直接打开对应审批申请。</div>` +
      `</div>` +
      `<div class="page-actions"><span class="badge outline">${data.is_admin ? '全部模块' : `已开通 ${(user.permissions || []).length} 个模块`}</span>` +
      (App.isMobile() ? `<button class="btn soft sm" type="button" data-m-act="mhome">${ico('arrow', 13)}返回手机版首页</button>` : '') +
      `</div>` +
      `</div>` +
      todoCard +
      (depts.length || adminCard ? `<div class="dept-grid">${cards}${adminCard}</div>` : '<div class="card"><div class="empty">暂无可访问的部门与模块</div></div>');

    bindApprovalClicks(container);
    const backBtn = container.querySelector('[data-m-act="mhome"]');
    if (backBtn) backBtn.addEventListener('click', () => {
      mobileDesktopView = false;
      paint(container, data);
    });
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
