/* 入口：路由、公司切换、帮助、费用类型管理 */
(function () {
  'use strict';
  const { api, esc, fmtNum, toast, ico, qs, openModal, confirm, formModal, loadingHtml, fieldVal } = App;

  const PAGE_META = {
    home: { title: '首页概览', perm: 'any', render: (c) => App.Pages.home.render(c) },
    ledger: { title: '流水表', perm: 'ledger', render: (c) => App.Pages.ledger.render(c) },
    loans: { title: '借账还款明细表', perm: 'loans', render: (c) => App.Pages.loans.render(c) },
    reimburse: { title: '报销登记', perm: 'reimburse', render: (c) => App.Pages.reimburse.render(c) },
    projects: { title: '项目编码库', perm: 'projects', render: (c) => App.Pages.projects.render(c) },
    invoices: { title: '发票查询统计', perm: 'invoices', render: (c) => App.Pages.invoices.render(c) },
    parties: { title: '供应商库', perm: 'parties', render: (c) => App.Pages.parties.render(c) },
    collections: { title: '项目回款统计', perm: 'collections', render: (c) => App.Pages.collections.render(c) },
    guarantee: { title: '保证金查询', perm: 'guarantee', render: (c) => App.Pages.guarantee.render(c) },
    summary: { title: '汇总查询统计', perm: 'summary', render: (c) => App.Pages.summary.render(c) },
    approval_payment: { title: '付款申请', perm: 'approval_payment', render: (c) => App.Pages.approvalPayment.render(c) },
    approval_invoice: { title: '开票申请', perm: 'approval_invoice', render: (c) => App.Pages.approvalInvoice.render(c) },
    approval_deposit: { title: '保证金申请', perm: 'approval_deposit', render: (c) => App.Pages.approvalDeposit.render(c) },
    bidding: { title: '招投标一览表', perm: 'bidding', render: (c) => App.Pages.bidding.render(c) },
    biz_settlement: { title: '合作项目结算', perm: 'biz_settlement', render: (c) => App.Pages.bizSettlement.render(c) },
    warehouse: { title: '仓管台账', perm: 'warehouse', render: (c) => App.Pages.warehouse.render(c) },
    certificates: { title: '证书统计', perm: 'certificates', render: (c) => App.Pages.certificates.render(c) },
    approval_purchase: { title: '采购申请', perm: 'approval_purchase', render: (c) => App.Pages.approvalPurchase.render(c) },
    users: { title: '用户设置', perm: 'admin', render: (c) => App.Pages.users.render(c) },
    types: { title: '费用类型管理', perm: 'admin', render: (c) => renderTypes(c) },
  };
  const PAGE_ORDER = ['home', 'projects', 'approval_payment', 'reimburse', 'approval_invoice', 'invoices', 'parties',
    'collections', 'approval_deposit', 'guarantee', 'ledger', 'loans', 'summary', 'approval_purchase', 'bidding', 'biz_settlement', 'warehouse', 'certificates', 'users', 'types'];

  let currentPage = '';
  let certAlertShowing = false;

  // v1.4.5 公司品牌：管理员可自定义首页左上角图标、公司名称与简称；登录页左上角同步改变
  const DEFAULT_BRAND = { company_name: '安徽交科智能科技有限公司', short_name: '安徽交科', logo_url: '/static/img/logo.png' };
  App.brandDefault = DEFAULT_BRAND;

  function brandFromResp(r) {
    if (!r || typeof r !== 'object') return null;
    return {
      company_name: r.company_name || DEFAULT_BRAND.company_name,
      short_name: r.short_name || DEFAULT_BRAND.short_name,
      logo_url: r.logo_url || DEFAULT_BRAND.logo_url,
    };
  }

  function applyBrand(b) {
    const next = brandFromResp(b);
    if (next) App.state.brand = Object.assign({}, DEFAULT_BRAND, App.state.brand || {}, next);
    const cur = App.state.brand || DEFAULT_BRAND;
    document.querySelectorAll('.login-hero-logo').forEach((el) => { el.src = cur.logo_url; el.alt = cur.company_name; });
    const cn = document.querySelector('.login-hero-cn');
    if (cn) cn.textContent = cur.company_name;
    const bm = document.querySelector('.brand-mark img');
    if (bm) { bm.src = cur.logo_url; bm.alt = cur.short_name; }
    const bn = document.querySelector('.brand-name');
    if (bn) bn.textContent = cur.short_name;
    const sv = document.querySelector('.sidebar-version');
    if (sv) sv.textContent = cur.short_name + ' v' + (sv.dataset.ver || '');
    const fav = document.querySelector('link[rel="icon"]');
    if (fav) fav.href = cur.logo_url;
    const loginRoot = document.getElementById('login-root');
    if (loginRoot && !loginRoot.hidden) document.title = cur.company_name + ' · OA办公系统';
    else if (currentPage && PAGE_META[currentPage]) document.title = PAGE_META[currentPage].title + ' · ' + cur.short_name;
    return cur;
  }
  App.applyBrand = applyBrand;

  function renderCompanySelect() {
    const sel = document.getElementById('company-select');
    sel.innerHTML = App.state.companies.map((c) => `<option value="${c.id}" ${c.id === App.state.companyId ? 'selected' : ''}>${esc(c.name)}</option>`).join('');
    sel.value = String(App.state.companyId);
  }

  function parseHash() {
    const h = (location.hash || '').replace(/^#\/?/, '').split('?')[0].trim();
    if (!h) return 'home';
    return PAGE_META[h] ? h : 'home';
  }

  function firstAllowedPage() {
    for (let i = 0; i < PAGE_ORDER.length; i++) {
      const k = PAGE_ORDER[i];
      if (PAGE_META[k] && App.can(PAGE_META[k].perm)) return k;
    }
    return 'home';
  }

  function certStateBadge(state) {
    const map = {
      expired: ['red', '已过期'], urgent: ['gold', '临期（3个月内）'], warn: ['blue', '预警（6个月内）'],
      long: ['neutral', '长期有效'], ok: ['green', '正常'],
    };
    const p = map[state] || ['neutral', state || '—'];
    return `<span class="badge ${p[0]}">${p[1]}</span>`;
  }
  App.certStateBadge = certStateBadge;

  // 仅在进入“证书统计”栏目时，如存在 3 个月内到期或已过期证书则弹窗提醒（仓管台账不弹窗）
  function maybeCertAlert(page) {
    if (page !== 'certificates') return;
    if (!App.can('certificates')) return;
    if (certAlertShowing) return;
    const cid = App.state.companyId;
    setTimeout(async () => {
      if (certAlertShowing) return;
      let res;
      try {
        res = await api('/api/certificates/alerts' + qs({ company_id: cid }));
      } catch (e) {
        return;
      }
      const urgent = (res && res.urgent_items) || [];
      if (!urgent.length || certAlertShowing) return;
      certAlertShowing = true;
      const items = urgent.slice(0, 30);
      const warnCount = (res.summary && res.summary.warn_count) || 0;
      const rows = items.map((x) => {
        const days = x.days_left;
        const tail = days == null ? '' : (days < 0 ? `已过期 ${Math.abs(days)} 天` : `剩余 ${days} 天`);
        return (
          `<tr><td>${x.kind === 'company' ? '公司证书' : '人员证书'}</td>` +
          `<td>${esc(x.name || '')}</td>` +
          `<td>${esc(x.cert_type || x.type_label || '')}</td>` +
          `<td class="mono">${esc(x.expiry_date || '')}</td>` +
          `<td>${esc(tail)}</td></tr>`
        );
      }).join('');
      openModal({
        title: '证书到期提醒',
        size: 'lg',
        dismissable: true,
        html:
          `<div class="notice danger">${ico('alert')}<div>以下 <b>${urgent.length}</b> 项证书将在 <b>3 个月内到期或已过期</b>，请及时办理延续 / 继续教育等手续：</div></div>` +
          `<div class="preview-box" style="max-height:340px"><table class="tbl"><thead><tr>` +
          `<th>类别</th><th>证书名称 / 姓名</th><th>证书类别</th><th>有效期至</th><th>状态</th>` +
          `</tr></thead><tbody>${rows}</tbody></table></div>` +
          (urgent.length > items.length ? `<div class="small muted" style="margin-top:8px">仅显示最紧急的 ${items.length} 项，完整清单请到「综合部 · 证书统计」查看。</div>` : '') +
          (warnCount ? `<div class="small muted" style="margin-top:8px">另有 ${warnCount} 项证书将在 6 个月内到期（预警）。</div>` : '') +
          `<div style="margin-top:12px"><a class="btn soft sm" href="#/certificates" data-close>${ico('shield')}查看证书统计</a></div>`,
        foot: `<button class="btn primary" type="button" data-close>知道了</button>`,
        onClose: () => { certAlertShowing = false; },
      });
    }, 320);
  }

  function renderPage(page) {
    if (!PAGE_META[page]) page = 'home';
    const meta = PAGE_META[page];
    if (!App.can(meta.perm)) {
      const fallback = firstAllowedPage();
      if (fallback !== page) {
        location.hash = '#/' + fallback;
        return;
      }
    }
    currentPage = page;
    if (typeof App.closeSidebar === 'function') App.closeSidebar();
    document.querySelectorAll('.nav-item').forEach((el) => el.classList.toggle('active', el.dataset.page === page));
    const crumb = document.getElementById('topbar-page');
    if (crumb) crumb.textContent = meta.title;
    document.title = meta.title + ' · ' + ((App.state.brand && App.state.brand.short_name) || '安徽交科');
    const container = document.getElementById('page');
    try {
      const ret = meta.render(container);
      if (ret && typeof ret.catch === 'function') {
        ret.catch((e) => App.renderError(container, e));
      }
    } catch (e) {
      App.renderError(container, e);
    }
    maybeCertAlert(page);
  }

  function onHashChange() {
    const page = parseHash();
    if (page === currentPage) return;
    renderPage(page);
  }
  App.go = function (page) {
    if (!PAGE_META[page]) page = 'home';
    if (location.hash === '#/' + page) { renderPage(page); return; }
    location.hash = '#/' + page;
  };

  function resetAllPages() {
    Object.keys(App.Pages).forEach((k) => { if (App.Pages[k] && typeof App.Pages[k].reset === 'function') App.Pages[k].reset(); });
    if (typeof App.pagerReset === 'function') App.pagerReset();
  }

  async function switchCompany(cid) {
    try {
      const sel = document.getElementById('company-select');
      sel.disabled = true;
      await App.reloadBootstrap(cid);
      resetAllPages();
      renderCompanySelect();
      renderPage(currentPage || parseHash());
    } catch (e) {
      toast(e.message || '切换公司失败', 'err');
    } finally {
      document.getElementById('company-select').disabled = false;
    }
  }

  // ------------------------------------------------------------------ 帮助
  function openHelp() {
    App.openModal({
      title: '使用说明',
      size: 'lg',
      html:
        `<div class="notice info">${ico('info')}<div>本软件为「安徽交科 · 企业自用办公系统」，所有数据保存在 <code>data/finance.db</code>（SQLite）中，无需联网、不会上传。系统分为<b>财务部</b>、<b>工程部</b>、<b>业务部</b>、<b>综合部</b> 四个部门，管理员可在「用户设置」中为普通用户设置所属部门（可多选）与职务，并分配可访问的模块；可在右上角账号菜单 →「自动备份」中设置定时自动备份（本机目录，可选上传到自己的 WebDAV 网盘）。</div></div>` +
        `<div class="mini-title"><span>部门与模块</span><span class="line"></span></div>` +
        `<div class="help-steps">` +
        `<div class="help-step"><div class="n">财务部</div><div class="t">项目与发票 · 账务 · 统计与分析 · 审批</div><div class="d">01 项目编码库、02 付款申请、03 报销登记、04 开票申请、05 发票查询统计、06 供应商库、07 项目回款统计、08 保证金申请、09 保证金查询、10 流水表、11 借账还款明细表、12 汇总查询统计。付款 / 开票 / 保证金申请审批全部通过后推送财务部首页待办办理并上传回单 / 发票。</div></div>` +
        `<div class="help-step"><div class="n">工程部</div><div class="t">13 采购申请 · 确认收货</div><div class="d">所有人可发起采购申请，按管理员配置的审批流程逐人审批；全部同意后推送至首页工程部该笔采购申请人待办：该笔采购需办理“上传收货单（可选）-填写收货时间-点击确认收货”。审批完成后支持打印与导出 PDF。</div></div>` +
        `<div class="help-step"><div class="n">业务部</div><div class="t">14 招投标一览表 · 15 合作项目结算</div><div class="d">招投标一览表按《招投标一览表》原表格式导入与导出 Excel，字段含日期、时间、项目名称、区域、业主单位、控制价、中标价、是否参与、投标单位、中标单位、备注及报名费 / 保函费 / 标书费 / 资质费，支持按区域、业主单位、投标单位、中标单位筛选。合作项目结算按项目编码建立独立结算台账：开票信息、回款信息、成本发票明细、支付明细、收费情况明细；开票与成本票支持电子发票 PDF / 税务局导出 Excel 识别，也可手动录入；回款信息与支付明细支持搜索流水勾选添加（保留手动录入）；数据独立保存，不写入财务部发票查询统计。可按项目编号查询并导出与《合作项目结算》同版式的 Excel。</div></div>` +
        `<div class="help-step"><div class="n">综合部</div><div class="t">16 仓管台账 · 17 证书统计</div><div class="d">仓管台账包含参数表、入库记录、出库记录、库存统计四个小模块，支持导入现有《仓库台账》Excel；出库记录可按项目编码查询与导出，四类数据均支持批量删除。证书统计分为公司证书与人员证书，记录有效期，到期前 6 个月开始预警，剩余 3 个月或已过期时每次进入证书统计栏目会弹窗提醒（仓管台账不弹窗）。</div></div>` +
        `</div>` +
        `<div class="mini-title"><span>审批模块</span><span class="line"></span></div>` +
        `<ul class="help-list">` +
        `<li><b>发起与审批：</b>付款申请、开票申请、保证金申请、采购申请对所有登录用户开放；按管理员在「审批流程设置」中配置的流程逐人审批（管理员发起时还可单独调整本单审批人），同意后流转至下一位，任一人退回则整单退回申请人（可修改后重新提交），最后一位同意后审批结束。</li>` +
        `<li><b>办理待办：</b>财务类申请（付款 / 开票 / 保证金）审批结束后推送到财务部人员首页「财务部待办事项」，由财务部人员上传回单（<code>附件/财务/[项目编码]/付款/回单/[当天日期]</code>）或发票（<code>附件/财务/[项目编码]/开票/[当天日期]</code>）、保证金回单（<code>附件/财务/保证金/[项目名称]/[当天日期]</code>）；采购申请推送到首页工程部申请人的待办，需办理“上传收货单（可选）-填写收货时间-点击确认收货”（收货单存放于 <code>附件/采购/[项目编码]/[采购内容]/收货单/[当天日期]</code>），点击确认收货后该申请才标记为已完成。</li>` +
        `<li><b>打印与导出：</b>审批全部通过后，详情内可打印 / 导出 PDF（单张审批单，版式参照《审批格式》模板），列表页可按筛选条件导出 Excel。</li>` +
        `</ul>` +
        `<div class="mini-title"><span>首页与账号</span><span class="line"></span></div>` +
        `<ul class="help-list">` +
        `<li><b>首页概览：</b>登录后默认显示部门卡片、待办与概览——财务部显示账户余额合计、保证金待退还金额与财务部待办事项；工程部显示待确认收货的采购事项；综合部显示证书数量与临期预警；另有「待我审批」待办列表。手机端网页登录后首页自动改为「待我审批」→「我的待办」→「主要提醒事项」→「全部功能」的顺序，方便手机办理审批。</li>` +
        `<li><b>管理员账号：</b>首次进入系统时可自定义管理员用户名（留空默认「安徽交科」）并设置密码；管理员可新增普通用户，设置所属部门（可多选）与职务，并勾选可访问的模块；审批模块默认对所有登录用户开放。</li>` +
        `<li><b>登录二次验证（管理员）：</b>管理员可在右上角账号菜单 →「登录二次验证」中开启 TOTP 动态验证码（用手机验证器 App 扫描二维码绑定），开启后管理员登录需在密码之后再输入 6 位动态码；同时生成一次性恢复码，请妥善保存，手机丢失时可用恢复码登录，也可用命令行 <code>--reset-password</code> 重置管理员密码并关闭二次验证。普通用户登录流程不变。</li>` +
        `<li><b>消息推送（Bark · iPhone）：</b>在 iPhone 安装 Bark App，复制首页显示的推送地址；登录本系统后点右上角账号菜单 →「消息推送（Bark）」，粘贴设备 Key（可直接粘贴完整地址，自动识别）并勾选需要接收的通知，先点「发送测试推送」确认能收到，再点「保存设置」。可在弹窗内选择推送声音（内置多种 Bark 提示音，测试推送即可试听）；推送图标默认使用公司设置的 Logo（管理员在「系统设置 → 品牌设置」更换后自动同步），管理员需在弹窗「管理员设置」中填写外网访问地址（如 <code>https://oa.example.com:8443</code>，需手机流量可访问）后才会随推送附带图标。每个用户只接收与自己有关的通知：审批提醒（待您审批、审批通过、被退回、待办理、办理完成）；管理员还可接收登录安全提醒（同一账号 15 分钟内连续登录失败 5 次）、备份成功提醒、备份失败提醒（成功与失败为两个独立勾选项：部分成功归入失败提醒）、证件到期提醒（到期前 90 / 30 / 7 天及已过期各提醒一次）与系统升级前后提示；「每日待办摘要」按管理员设置的时间（默认 08:30）推送，仅推送本人当日待办，无待办不推送。自建 bark-server 可在弹窗内填写服务器地址。</li>` +
        `<li><b>普通用户密码：</b>管理员创建用户时设置的密码、以及管理员重置的密码均为<b>初始密码</b>，用户登录后需先重新设置登录密码才能使用系统；若忘记密码，可在登录页点击「忘记密码」提交申请，由管理员在「用户设置」中查看并重新设置新的初始密码，用户用新的登录密码登录后需再次设置新的登录密码。登录后也可在右上角账号菜单修改自己的登录密码。</li>` +
        `</ul>` +
        `<div class="mini-title"><span>常见问题</span><span class="line"></span></div>` +
        `<ul class="help-list">` +
        `<li><b>导入/新增记录与删除：</b>项目编码库、发票查询统计、报销登记页面右上角均有「导入/新增记录」按钮，与流水表的导入记录一样按批次列出近期的导入与新增记录；在记录中删除会同时删除该次写入的全部数据，<b>仅管理员可操作</b>并需两次确认；若项目已被销售发票引用，该项目不会被删除并会提示。</li>` +
        `<li><b>流水表导入预览改明细与类型：</b>导入银行流水或导入已有流水表时，预览表格的「明细」列可直接修改文字、「类型」列可下拉修改费用类型，确认导入后按修改后的明细和类型入库（覆盖旧记录时同样按修改后的明细和类型更新）。</li>` +
        `<li><b>借账还款明细表：</b>财务部 11 号模块，版式对应《借账还款明细表》。借款、还款可直接从流水表搜索选择（借款选转出/支出流水，还款选转入/收入流水，自动带出日期与金额），也可手工录入；结息天数 = 本次还款日 − 该笔对应借款日期，产生利息 = 还款金额 × 年利率 × 天数 ÷ 365，年利率按 % 填写（如 3 表示 3%）；利息合计、剩余借款合计按借款人合并统计；新增「按年利率3%计算未还款金额截止今日已产生利息」列，按先借先还冲减已还款本金后，剩余未还本金自借款日起按年利率 3% 计至今日。支持导出 Excel。</li>` +
        `<li><b>模块权限级别：</b>管理员为普通用户分配模块时可选择「全部」「只浏览（可导出和打印）」「只新增不可删除（严格只新增）」，各模块按钮会按所选级别显示或禁用。</li>` +
        `<li><b>删除流水为什么要点两次？</b>删除属于不可恢复操作：第一遍核对内容，第二遍确认“不可恢复”后才会真正删除；仓管台账、证书统计的批量删除同样需要两遍确认。</li>` +
        `<li><b>合作项目结算的计算口径？</b>进项税差额 = 开票信息税额合计 − 预缴税款税额合计 − 成本发票税额合计（增值税普通发票税额记为“-”，不计入成本发票税额合计）；成本票差额 = 开票信息含税金额合计 − 成本发票含税金额合计；支付明细中，该销售单位首次发票剩余金额 = 该单位成本发票含税金额合计 − 本次支付，之后 = 上次剩余金额 − 本次支付；库存金额首次 = 回款金额合计 − 本次支付，之后 = 上次库存金额 − 本次支付。</li>` +
        `<li><b>导入已有流水表提示“冲突”怎么办？</b>日期、交易方、金额都相同的记录会被识别为冲突，弹出提示后可选择“覆盖已有记录”或“跳过相同记录”。</li>` +
        `<li><b>数据在哪里？</b>程序目录下 <code>data/finance.db</code>。在右上角账号菜单 →「自动备份」可设置定时自动备份到本机 <code>data/backup</code>，勾选 WebDAV 后同时上传到自己的 WebDAV 网盘，超出保留份数的旧备份自动清理。</li>` +
        `</ul>`,
      foot: `<button class="btn primary" type="button" data-close>知道了</button>`,
    });
  }

  // ------------------------------------------------------------------ 自动备份（本机 + WebDAV）
  function bkSize(n) {
    n = Number(n || 0);
    if (n >= 1048576) return (n / 1048576).toFixed(2) + ' MB';
    if (n >= 1024) return (n / 1024).toFixed(1) + ' KB';
    return n + ' B';
  }

  function openBackup() {
    const state = { config: {}, logs: [], localFiles: [] };
    let draft = {};
    let clearPw = false;

    const m = openModal({
      title: '自动备份',
      size: 'lg',
      html: loadingHtml('正在读取备份设置…'),
      foot:
        `<button class="btn" type="button" data-close>关闭</button>` +
        `<button class="btn soft" type="button" data-act="test">${ico('link')}测试 WebDAV</button>` +
        `<button class="btn soft" type="button" data-act="run">${ico('cloud')}立即备份</button>` +
        `<button class="btn primary" type="button" data-act="save">保存设置</button>`,
    });

    function currentCfg() {
      return Object.assign({}, state.config || {}, draft);
    }

    function modeFieldsHtml(cfg) {
      const mode = cfg.mode || 'interval';
      const unitOpts = [['minute', '分钟'], ['hour', '小时'], ['day', '天']];
      const wdOpts = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
      if (mode === 'daily') {
        return `<div class="field"><label>每天备份时刻</label><input class="input" type="time" name="at_time" value="${esc(cfg.at_time || '03:00')}"></div>`;
      }
      if (mode === 'weekly') {
        const wd = Number(cfg.weekday || 1);
        return (
          `<div class="field"><label>每周备份时间</label><div class="bk-inline">每 ` +
          `<select class="select bk-unit" name="weekday">${wdOpts.map((l, i) => `<option value="${i + 1}" ${wd === i + 1 ? 'selected' : ''}>${l}</option>`).join('')}</select>` +
          `<input class="input bk-time" type="time" name="at_time" value="${esc(cfg.at_time || '03:00')}"></div></div>`
        );
      }
      return (
        `<div class="field"><label>备份间隔</label><div class="bk-inline">每 ` +
        `<input class="input bk-num" type="number" name="interval_value" min="1" max="3650" value="${esc(cfg.interval_value || 1)}">` +
        `<select class="select bk-unit" name="interval_unit">${unitOpts.map(([v, l]) => `<option value="${v}" ${cfg.interval_unit === v ? 'selected' : ''}>${l}</option>`).join('')}</select></div>` +
        `<div class="hint">例如每 1 小时、每 6 小时、每 1 天（分钟最多 1440、小时最多 744、天最多 365）</div></div>`
      );
    }

    function logsHtml(logs) {
      if (!logs || !logs.length) return `<div class="bk-empty">还没有备份记录。保存设置后可点「立即备份」试一次。</div>`;
      const stMap = { ok: ['ok', '成功'], partial: ['warn', '部分成功'], error: ['err', '失败'] };
      return `<div class="bk-logs">` + logs.slice(0, 10).map((lg) => {
        const st = stMap[lg.status] || ['warn', lg.status || '—'];
        return (
          `<div class="bk-log ${st[0]}">` +
          `<div class="bk-log-top"><span class="bk-log-time">${esc(lg.time || '')}</span>` +
          `<span class="bk-badge ${st[0]}">${st[1]}</span>` +
          `<span class="bk-log-tag">${lg.trigger === 'auto' ? '自动' : '手动'}</span>` +
          `<span class="bk-log-msg">${esc(lg.message || '')}</span></div>` +
          (lg.file ? `<div class="bk-log-sub">${esc(lg.file)}${lg.size ? ' · ' + bkSize(lg.size) : ''}${lg.dir ? ' · ' + esc(lg.dir) : ''}</div>` : '') +
          `</div>`
        );
      }).join('') + `</div>`;
    }

    function filesHtml(files) {
      if (!files || !files.length) return `<div class="bk-empty">本机备份目录里还没有备份文件。</div>`;
      return `<div class="bk-files">` + files.slice(0, 8).map((f) =>
        `<span class="bk-file">${esc(f.name)} <i>${bkSize(f.size)}</i></span>`
      ).join('') + `</div>`;
    }

    function collect() {
      const el = m.body;
      const base = currentCfg();
      const val = (name, fb) => {
        const node = el.querySelector(`[name="${name}"]`);
        if (!node) return fb;
        const v = node.value == null ? '' : String(node.value).trim();
        return v === '' ? fb : v;
      };
      const raw = (name) => {
        const node = el.querySelector(`[name="${name}"]`);
        return node ? String(node.value == null ? '' : node.value) : '';
      };
      const chk = (name, fb) => {
        const node = el.querySelector(`[name="${name}"]`);
        return node ? !!node.checked : fb;
      };
      return {
        enabled: chk('enabled', !!base.enabled),
        mode: val('mode', base.mode || 'interval'),
        interval_value: val('interval_value', base.interval_value != null ? base.interval_value : 1),
        interval_unit: val('interval_unit', base.interval_unit || 'day'),
        at_time: val('at_time', base.at_time || '03:00'),
        weekday: val('weekday', base.weekday || 1),
        keep: val('keep', base.keep || 10),
        local_dir: raw('local_dir'),
        webdav_enabled: chk('webdav_enabled', !!base.webdav_enabled),
        webdav_url: raw('webdav_url').trim(),
        webdav_username: raw('webdav_username').trim(),
        webdav_password: raw('webdav_password'),
        clear_webdav_password: chk('clear_webdav_password', false),
        webdav_dir: raw('webdav_dir').trim(),
        webdav_keep: val('webdav_keep', base.webdav_keep || 10),
      };
    }

    function render() {
      const cfg = state.config || {};
      const last = state.logs && state.logs[0];
      const lastSt = last ? ({ ok: '成功', partial: '部分成功', error: '失败' }[last.status] || last.status) : '';
      const nextText = cfg.enabled
        ? `自动备份已启用 · ${esc(cfg.mode_label || '')}${cfg.next_run ? ` · 下次执行：<b>${esc(cfg.next_run)}</b>` : ''}`
        : '自动备份未启用（仍可点击下方「立即备份」手动备份）';
      const lastText = last
        ? `<div class="bk-last-line">上次备份：${esc(last.time || '')} · ${last.trigger === 'auto' ? '自动' : '手动'} · ${esc(lastSt)}</div>` +
          `<div class="bk-last-msg ${last.status === 'ok' ? '' : 'warn'}">${esc(last.message || '')}</div>`
        : `<div class="bk-last-line">还没有备份记录</div>`;
      const body =
        `<div class="notice info">${ico('info')}<div>自动备份会把数据库 <b>finance.db</b> 完整备份到本机目录（默认 <code>data/backup</code>，即 NAS 容器内的 <code>/data/backup</code>）；勾选 WebDAV 后，每次备份还会同时上传到你的 WebDAV 网盘（坚果云、Nextcloud、群晖 / 飞牛 WebDAV 等），超出保留份数的旧备份自动清理。备份过程不停服务、不影响正常记账。</div></div>` +
        `<div class="bk-status">${ico('clock')}<div><div class="bk-status-line">${nextText}</div>${lastText}</div></div>` +
        `<div class="mini-title"><span>备份设置</span><span class="line"></span></div>` +
        `<div class="form-grid">` +
        `<div class="field"><label>自动备份</label><label class="check-line"><input type="checkbox" name="enabled" ${cfg.enabled ? 'checked' : ''}> 启用自动备份（按下方周期定时执行）</label></div>` +
        `<div class="field"><label>备份周期</label><select class="select" name="mode">` +
        `<option value="interval" ${cfg.mode === 'interval' ? 'selected' : ''}>按间隔（每 N 分钟 / 小时 / 天）</option>` +
        `<option value="daily" ${cfg.mode === 'daily' ? 'selected' : ''}>每天固定时刻</option>` +
        `<option value="weekly" ${cfg.mode === 'weekly' ? 'selected' : ''}>每周固定时刻</option>` +
        `</select></div>` +
        `<div class="span-2" id="bk-mode-fields"><div class="form-grid">${modeFieldsHtml(cfg)}</div></div>` +
        `<div class="field"><label>本机保留份数</label><input class="input" type="number" name="keep" min="1" max="200" value="${esc(cfg.keep || 10)}"><div class="hint">超出份数自动删除最旧的（1–200）</div></div>` +
        `<div class="field"><label>本机备份目录</label><input class="input" name="local_dir" value="${esc(cfg.local_dir || '')}" placeholder="${esc(cfg.local_dir_effective || 'data/backup')}"><div class="hint">留空使用默认目录：${esc(cfg.local_dir_effective || 'data/backup')}</div></div>` +
        `</div>` +
        `<div class="mini-title"><span>WebDAV 远程备份（可选）</span><span class="line"></span></div>` +
        `<div class="form-grid">` +
        `<div class="field span-2"><label>WebDAV 地址</label><input class="input" name="webdav_url" value="${esc(cfg.webdav_url || '')}" placeholder="https://dav.jianguoyun.com/dav/ 或 https://你的域名/webdav"></div>` +
        `<div class="field"><label>用户名</label><input class="input" name="webdav_username" value="${esc(cfg.webdav_username || '')}" autocomplete="off" placeholder="WebDAV 账号"></div>` +
        `<div class="field"><label>密码 / 应用密码</label><input class="input" type="password" name="webdav_password" value="" draggable="false" placeholder="${cfg.webdav_password_set ? '已保存密码，留空表示不修改' : '请输入密码（坚果云请填应用密码）'}" autocomplete="new-password">` +
        (cfg.webdav_password_set ? `<label class="check-line bk-clear-pw"><input type="checkbox" name="clear_webdav_password" ${clearPw ? 'checked' : ''}> 清除已保存的 WebDAV 密码</label>` : '') +
        `</div>` +
        `<div class="field"><label>远程目录</label><input class="input" name="webdav_dir" value="${esc(cfg.webdav_dir || 'ahjk-finance-backup')}" placeholder="ahjk-finance-backup"><div class="hint">相对 WebDAV 地址的目录，不存在会自动创建</div></div>` +
        `<div class="field"><label>远程保留份数</label><input class="input" type="number" name="webdav_keep" min="1" max="200" value="${esc(cfg.webdav_keep || 10)}"><div class="hint">只清理本软件上传的旧备份（1–200）</div></div>` +
        `<div class="field span-2"><label class="check-line"><input type="checkbox" name="webdav_enabled" ${cfg.webdav_enabled ? 'checked' : ''}> 每次备份（自动 / 手动）同时上传到 WebDAV</label></div>` +
        `<div class="field span-2"><div class="bk-test-row"><button class="btn soft" type="button" data-act="test2">${ico('link')}测试 WebDAV 连接</button><span class="bk-test-msg" id="bk-test-msg"></span></div></div>` +
        `</div>` +
        `<div class="mini-title"><span>最近的备份记录</span><span class="line"></span></div>` +
        `<div id="bk-logs">${logsHtml(state.logs)}</div>` +
        `<div class="mini-title"><span>本机已有备份（最近 8 份）</span><span class="line"></span></div>` +
        `<div id="bk-files">${filesHtml(state.localFiles)}</div>`;
      m.setBody(body);

      const modeSel = m.body.querySelector('[name="mode"]');
      if (modeSel) modeSel.addEventListener('change', () => {
        draft = Object.assign({}, draft, collect(), { mode: modeSel.value });
        const box = m.body.querySelector('#bk-mode-fields');
        if (box) box.innerHTML = `<div class="form-grid">${modeFieldsHtml(currentCfg())}</div>`;
      });
      const clr = m.body.querySelector('[name="clear_webdav_password"]');
      if (clr) clr.addEventListener('change', () => { clearPw = !!clr.checked; });
      const test2 = m.body.querySelector('[data-act="test2"]');
      if (test2) test2.addEventListener('click', () => runTest(test2));
    }

    async function reload() {
      const res = await api('/api/backup/config');
      state.config = res.config || {};
      state.logs = res.logs || [];
      state.localFiles = res.local_files || [];
      draft = {};
      clearPw = false;
    }

    async function runTest(btn) {
      const msg = m.body.querySelector('#bk-test-msg');
      const p = collect();
      btn.disabled = true;
      if (msg) { msg.className = 'bk-test-msg'; msg.textContent = '正在测试连接…'; }
      try {
        const res = await api('/api/backup/test-webdav', {
          method: 'POST',
          body: {
            webdav_url: p.webdav_url, webdav_username: p.webdav_username,
            webdav_password: p.webdav_password, clear_webdav_password: p.clear_webdav_password,
            webdav_dir: p.webdav_dir,
          },
        });
        if (msg) { msg.className = 'bk-test-msg ok'; msg.textContent = res.message || '连接成功'; }
        toast(res.message || 'WebDAV 连接成功', 'ok');
      } catch (e) {
        if (msg) { msg.className = 'bk-test-msg err'; msg.textContent = e.message || '连接失败'; }
        toast(e.message || 'WebDAV 连接失败', 'err');
      } finally {
        btn.disabled = false;
      }
    }

    const btnSave = m.foot.querySelector('[data-act="save"]');
    const btnRun = m.foot.querySelector('[data-act="run"]');
    const btnTest = m.foot.querySelector('[data-act="test"]');

    btnTest.addEventListener('click', () => runTest(btnTest));

    btnSave.addEventListener('click', async () => {
      btnSave.disabled = true;
      try {
        await api('/api/backup/config', { method: 'POST', body: collect() });
        toast('备份设置已保存', 'ok');
        await reload();
        render();
      } catch (e) {
        toast(e.message || '保存失败', 'err');
      } finally {
        btnSave.disabled = false;
      }
    });

    btnRun.addEventListener('click', async () => {
      const prev = btnRun.innerHTML;
      btnRun.disabled = true;
      btnRun.innerHTML = '<span class="spinner sm"></span>正在备份…';
      try {
        await api('/api/backup/config', { method: 'POST', body: collect() });
        const res = await api('/api/backup/run', { method: 'POST', body: {} });
        toast(res.message || '备份成功', res.status === 'ok' ? 'ok' : 'warn');
        await reload();
        render();
      } catch (e) {
        toast(e.message || '备份失败', 'err');
        try { await reload(); render(); } catch (e2) { /* ignore */ }
      } finally {
        btnRun.disabled = false;
        btnRun.innerHTML = prev;
      }
    });

    (async () => {
      try {
        await reload();
        render();
      } catch (e) {
        m.setBody(`<div class="notice danger">${ico('alert')}<div>${esc(e.message || '读取备份设置失败')}</div></div>`);
        m.setFoot(`<button class="btn" type="button" data-close>关闭</button>`);
        const b = m.foot.querySelector('[data-close]');
        if (b) b.addEventListener('click', () => m.close());
      }
    })();
  }

  // ------------------------------------------------------------------ 费用类型管理 / 公司管理
  async function renderTypes(container) {
    container.innerHTML = loadingHtml('正在加载费用类型…');
    try { await App.reloadBootstrap(); } catch (e) { App.renderError(container, e); return; }
    renderCompanySelect();
    paintTypes(container);
  }

  function paintTypes(container) {
    const company = App.company() || { id: App.state.companyId, name: '' };
    const types = App.state.feeTypes || [];
    const accounts = App.state.accounts || [];

    const groupHtml = (title, arr, colorCls) => {
      if (!arr.length) return '';
      return (
        `<div class="type-group"><div class="tg-head"><div class="tg-name"><span class="badge ${colorCls}">${esc(title)}</span><span class="small muted">${arr.length} 个类型</span></div></div>` +
        `<div class="tg-items">` +
        arr.map((t) =>
          `<span class="type-chip ${t.active ? '' : 'off'}" title="${esc(t.category)} · ${App.DIR_LABEL[t.direction] || ''}">` +
          `${esc(t.name)}${t.active ? '' : '<span class="tg-flag">已停用</span>'}` +
          `<button type="button" data-edit-type="${t.id}" title="编辑">${ico('edit')}</button>` +
          `<button type="button" data-toggle-type="${t.id}" title="${t.active ? '停用（历史记录保留并继续统计）' : '启用'}">${ico(t.active ? 'close' : 'check')}</button>` +
          `<button type="button" class="del" data-del-type="${t.id}" title="删除">${ico('trash')}</button>` +
          `</span>`
        ).join('') +
        `</div></div>`
      );
    };

    let groupsHtml = '';
    App.EXPENSE_CATS.forEach((cat, i) => {
      groupsHtml += groupHtml(cat, types.filter((t) => t.direction === 'expense' && t.category === cat), 'cat-' + i);
    });
    groupsHtml += groupHtml('收入', types.filter((t) => t.direction === 'income'), 'income');
    groupsHtml += groupHtml('资金往来', types.filter((t) => t.direction === 'neutral'), 'neutral');

    container.innerHTML =
      `<div class="page-head">` +
      `<div><div class="page-title"><span class="num-tag">设置</span>费用类型管理</div>` +
      `<div class="page-desc">费用类型决定流水与报销在“汇总查询统计”中的归类：支出类归入四大类之一，收入类计入收入统计，资金往来类不计入收支合计。可新增自定义类型、修改名称或大类、停用被使用的类型。</div></div>` +
      `<div class="page-actions"><button class="btn primary" type="button" data-act="new-type">${ico('plus')}新增费用类型</button></div>` +
      `</div>` +

      `<div class="card"><div class="card-head"><div><div class="card-title"><span class="dot"></span>公司与银行账户</div><div class="card-sub">每个公司独立保存自己的账户、流水、项目、发票、报销与费用类型</div></div></div>` +
      `<div class="card-body">` +
      `<div class="row" style="align-items:flex-end;gap:10px;margin-bottom:14px">` +
      `<div class="field" style="flex:1 1 280px;max-width:420px"><label>当前公司名称</label><input class="input" id="company-name-input" value="${esc(company.name)}" maxlength="80"></div>` +
      `<button class="btn soft" type="button" data-act="rename-company">保存名称</button>` +
      `<button class="btn" type="button" data-act="new-company">${ico('plus')}新建公司</button>` +
      `</div>` +
      (accounts.length
        ? `<div class="table-wrap" style="border:1px solid var(--line);border-radius:11px"><table class="tbl"><thead><tr><th>开户银行</th><th>账户性质</th><th>账号</th><th class="num">期初余额</th><th class="num">当前余额</th><th class="num">流水笔数</th></tr></thead><tbody>` +
          accounts.map((a) =>
            `<tr><td class="nowrap"><span class="strong" style="font-weight:600">${esc(a.bank_name)}</span></td><td class="nowrap">${esc(a.account_name || '—')}</td><td class="mono nowrap">${esc(a.masked_no || '—')}</td>` +
            `<td class="num">${fmtNum(a.opening_balance)}</td><td class="num">${fmtNum(a.current_balance)}</td><td class="num">${a.tx_count}</td></tr>`
          ).join('') + `</tbody></table></div>`
        : `<div class="notice info" style="margin-bottom:0">${ico('info')}<div>当前公司还没有银行账户，请到“流水表”页面点击“新增账户”。</div></div>`) +
      `</div></div>` +

      `<div class="card"><div class="card-head"><div><div class="card-title"><span class="dot" style="background:var(--gold)"></span>费用类型（${types.length} 个）</div><div class="card-sub">“已停用”的类型不会出现在新增选择列表中，但历史流水与报销仍保留并继续参与统计；改名会同步历史记录</div></div></div>` +
      `<div class="card-body"><div class="type-grid">${groupsHtml || '<div class="muted">暂无费用类型</div>'}</div></div></div>`;

    // 事件
    container.querySelector('[data-act="new-type"]').addEventListener('click', () => typeModal(container, null));
    const nameInput = container.querySelector('#company-name-input');
    container.querySelector('[data-act="rename-company"]').addEventListener('click', async () => {
      const nm = nameInput.value.trim();
      if (!nm) { toast('请填写公司名称', 'warn'); return; }
      if (nm === company.name) { toast('公司名称未变化', 'info'); return; }
      try {
        await api('/api/companies/' + company.id, { method: 'PUT', body: { name: nm } });
        await App.reloadBootstrap();
        renderCompanySelect();
        toast('公司名称已更新', 'ok');
        paintTypes(container);
      } catch (e) { toast(e.message, 'err'); }
    });
    container.querySelector('[data-act="new-company"]').addEventListener('click', () => {
      formModal({
        title: '新建公司', size: 'sm',
        html: `<div class="field"><label class="req">公司名称</label><input class="input" name="name" placeholder="填写公司全称" maxlength="80"></div>` +
          `<div class="notice info" style="margin-top:12px;margin-bottom:0">${ico('info')}<div>新公司会自动创建默认的 29 个费用类型，不包含任何账户、流水与发票。创建后将自动切换到新公司。</div></div>`,
        submitText: '创建并切换',
        onSubmit: async (m) => {
          const nm = fieldVal(m.el, 'name');
          if (!nm) throw new Error('请填写公司名称');
          const res = await api('/api/companies', { method: 'POST', body: { name: nm } });
          await App.reloadBootstrap(res.company_id);
          resetAllPages();
          renderCompanySelect();
          toast(`已创建并切换到「${nm}」`, 'ok');
          paintTypes(container);
        },
      });
    });
    container.querySelectorAll('[data-edit-type]').forEach((b) => b.addEventListener('click', () => {
      const t = types.find((x) => x.id === Number(b.dataset.editType));
      if (t) typeModal(container, t);
    }));
    container.querySelectorAll('[data-toggle-type]').forEach((b) => b.addEventListener('click', async () => {
      const t = types.find((x) => x.id === Number(b.dataset.toggleType));
      if (!t) return;
      try {
        await api('/api/fee-types/' + t.id, { method: 'PUT', body: { active: t.active ? 0 : 1 } });
        await App.reloadBootstrap();
        toast(t.active ? `已停用「${t.name}」` : `已启用「${t.name}」`, 'ok');
        paintTypes(container);
      } catch (e) { toast(e.message, 'err'); }
    }));
    container.querySelectorAll('[data-del-type]').forEach((b) => b.addEventListener('click', () => {
      const t = types.find((x) => x.id === Number(b.dataset.delType));
      if (!t) return;
      confirm({
        title: '删除费用类型', danger: true, okText: '确认删除',
        text: `确定删除费用类型「${esc(t.name)}」吗？<br>已被流水或报销使用的类型无法删除，可改为“停用”。`,
        onOk: async () => {
          await api('/api/fee-types/' + t.id, { method: 'DELETE' });
          await App.reloadBootstrap();
          toast('费用类型已删除', 'ok');
          paintTypes(container);
        },
      });
    }));
  }

  function typeModal(container, rec) {
    const isEdit = !!rec;
    const d = rec || { name: '', direction: 'expense', category: '公司管理费' };
    const html =
      `<div class="form-grid">` +
      `<div class="field span-2"><label class="req">类型名称</label><input class="input" name="name" value="${esc(d.name)}" placeholder="例如：办公用费、材料费、咨询费" maxlength="30"></div>` +
      `<div class="field"><label class="req">收支方向</label><select class="select" name="direction">` +
      `<option value="expense" ${d.direction === 'expense' ? 'selected' : ''}>支出（归入四大费用类）</option>` +
      `<option value="income" ${d.direction === 'income' ? 'selected' : ''}>收入（计入收入统计）</option>` +
      `<option value="neutral" ${d.direction === 'neutral' ? 'selected' : ''}>资金往来（不计入收支合计）</option>` +
      `</select></div>` +
      `<div class="field"><label>所属大类（仅支出类型）</label><select class="select" name="category">${App.EXPENSE_CATS.map((c) => `<option value="${c}" ${d.category === c ? 'selected' : ''}>${c}</option>`).join('')}</select></div>` +
      `</div>` +
      `<div class="notice info" style="margin-top:14px;margin-bottom:0">${ico('info')}<div>改名会同步更新所有已使用该类型的流水与报销记录；修改大类会改变其在汇总统计中的归属。被使用中的类型不能删除，只能停用。</div></div>`;
    const m = formModal({
      title: isEdit ? `编辑费用类型 · ${esc(d.name)}` : '新增费用类型',
      size: 'md',
      html,
      submitText: isEdit ? '保存修改' : '保存类型',
      onMount: (el) => {
        const dir = el.querySelector('[name="direction"]');
        const cat = el.querySelector('[name="category"]');
        const sync = () => {
          const isExp = dir.value === 'expense';
          cat.disabled = !isExp;
          cat.parentElement.style.opacity = isExp ? '1' : '.55';
        };
        dir.addEventListener('change', sync);
        sync();
      },
      onSubmit: async (m2) => {
        const direction = fieldVal(m2.el, 'direction');
        const payload = {
          company_id: App.state.companyId,
          name: fieldVal(m2.el, 'name'),
          direction,
          category: direction === 'expense' ? fieldVal(m2.el, 'category') : (direction === 'income' ? '收入' : '资金往来'),
        };
        if (!payload.name) throw new Error('请填写类型名称');
        if (isEdit) await api('/api/fee-types/' + rec.id, { method: 'PUT', body: payload });
        else await api('/api/fee-types', { method: 'POST', body: payload });
        await App.reloadBootstrap();
        toast(isEdit ? '费用类型已更新' : '费用类型已新增', 'ok');
        paintTypes(container);
      },
    });
    return m;
  }

  // ------------------------------------------------------------------ 登录认证
  const auth = { info: { initialized: false, user: null, adminUsername: '安徽交科', modules: [], brand: null }, appBound: false };

  function applyAuth(user, modules) {
    const u = user || null;
    App.state.user = u;
    App.state.isAdmin = !!(u && u.role === 'admin');
    App.state.permissions = u && Array.isArray(u.permissions) ? u.permissions.slice() : [];
    App.state.permissionLevels = u && u.permission_levels && typeof u.permission_levels === 'object' ? Object.assign({}, u.permission_levels) : {};
    if (Array.isArray(modules) && modules.length) App.state.modules = modules;
  }

  // 根据可访问模块隐藏侧栏无权限的菜单与空分组
  function applyNavPermissions() {
    const sidebar = document.getElementById('sidebar');
    if (!sidebar) return;
    sidebar.querySelectorAll('.nav-item[data-perm]').forEach((el) => {
      el.hidden = !App.can(el.dataset.perm);
    });
    const groups = {};
    sidebar.querySelectorAll('[data-nav-group]').forEach((el) => { groups[el.dataset.navGroup] = true; });
    Object.keys(groups).forEach((g) => {
      let any = false;
      sidebar.querySelectorAll(`.nav[data-nav-group="${g}"]`).forEach((nav) => {
        const has = Array.from(nav.querySelectorAll('.nav-item')).some((it) => !it.hidden);
        nav.hidden = !has;
        if (has) any = true;
      });
      sidebar.querySelectorAll(`.nav-group-label[data-nav-group="${g}"]`).forEach((lb) => { lb.hidden = !any; });
    });
    const btnUsers = document.getElementById('btn-users');
    if (btnUsers) btnUsers.hidden = !App.state.isAdmin;
    const btn2fa = document.getElementById('btn-2fa');
    if (btn2fa) btn2fa.hidden = !App.state.isAdmin;
    const popRole = document.getElementById('user-pop-role');
    if (popRole) popRole.textContent = App.state.isAdmin ? '管理员' : '普通用户';
  }

  function setLoginErr(id, msg) {
    const el = document.getElementById(id);
    if (!el) return;
    el.textContent = msg || '';
    el.classList.toggle('show', !!msg);
  }

  async function refreshAuth() {
    try {
      const st = await api('/api/auth/status', { allow401: true });
      auth.info = {
        initialized: !!st.initialized, user: st.user || null,
        adminUsername: st.admin_username || '安徽交科', modules: st.modules || [],
        totp_enabled: !!st.totp_enabled, twofa_pending: !!st.twofa_pending,
        brand: st.brand_config || null,
      };
      applyAuth(st.user, st.modules);
      applyBrand(st.brand_config || null);
    } catch (e) {
      auth.info = { initialized: false, user: null, adminUsername: '安徽交科', modules: [], brand: null };
      applyAuth(null);
    }
    return auth.info;
  }

  function renderUserChip() {
    const u = auth.info.user || {};
    const name = u.username || auth.info.adminUsername || '安徽交科';
    const role = u.role === 'admin' ? '管理员' : '普通用户';
    const nm = document.getElementById('user-name');
    if (nm) nm.textContent = name;
    const pn = document.getElementById('user-pop-name');
    if (pn) pn.textContent = name;
    const pr = document.getElementById('user-pop-role');
    if (pr) pr.textContent = role;
  }

  function needSetPassword() {
    return !!(auth.info && auth.info.user && auth.info.user.must_change_password);
  }

  function showForcePwForm() {
    const root = document.getElementById('login-root');
    const setupForm = document.getElementById('setup-form');
    const loginForm = document.getElementById('login-form');
    const ff = document.getElementById('forcepw-form');
    const tf = document.getElementById('totp-form');
    document.getElementById('app').hidden = true;
    root.hidden = false;
    document.body.classList.add('login-open');
    setupForm.hidden = true;
    loginForm.hidden = true;
    if (tf) tf.hidden = true;
    if (ff) {
      ff.hidden = false;
      ff.querySelector('[name="new_password"]').value = '';
      ff.querySelector('[name="confirm"]').value = '';
      setLoginErr('forcepw-err', '');
      const hint = document.getElementById('forcepw-hint');
      if (hint) {
        const uname = (auth.info.user && auth.info.user.username) || '';
        hint.textContent = `账号「${uname}」当前使用初始密码，首次登录或管理员重置密码后需重新设置登录密码`;
      }
      App.renderIcons(root);
      const target = ff.querySelector('[name="new_password"]');
      if (target) setTimeout(() => target.focus(), 60);
    }
  }

  function showLogin() {
    if (needSetPassword()) { showForcePwForm(); return; }
    const root = document.getElementById('login-root');
    const setupForm = document.getElementById('setup-form');
    const loginForm = document.getElementById('login-form');
    const forceForm = document.getElementById('forcepw-form');
    const totpForm = document.getElementById('totp-form');
    const initialized = !!auth.info.initialized;
    document.getElementById('app').hidden = true;
    root.hidden = false;
    document.body.classList.add('login-open');
    setupForm.hidden = initialized;
    loginForm.hidden = !initialized;
    if (forceForm) forceForm.hidden = true;
    if (totpForm) totpForm.hidden = true;
    setLoginErr('setup-err', '');
    setLoginErr('login-err', '');
    applyBrand(auth.info.brand || App.state.brand || null);
    App.renderIcons(root);
    const target = initialized ? loginForm.querySelector('[name="password"]') : setupForm.querySelector('[name="password"]');
    if (target) setTimeout(() => target.focus(), 60);
  }

  // 管理员登录第二步：手机验证器动态码 / 恢复码
  function showTotpForm(username) {
    const root = document.getElementById('login-root');
    const setupForm = document.getElementById('setup-form');
    const loginForm = document.getElementById('login-form');
    const forceForm = document.getElementById('forcepw-form');
    const tf = document.getElementById('totp-form');
    document.getElementById('app').hidden = true;
    root.hidden = false;
    document.body.classList.add('login-open');
    if (setupForm) setupForm.hidden = true;
    if (loginForm) loginForm.hidden = true;
    if (forceForm) forceForm.hidden = true;
    if (!tf) return;
    tf.hidden = false;
    const input = tf.querySelector('[name="code"]');
    if (input) input.value = '';
    setLoginErr('totp-err', '');
    const hint = document.getElementById('totp-hint');
    if (hint) hint.textContent = `管理员账号「${username || ''}」已开启登录二次验证，请输入手机验证器中的 6 位动态验证码（手机不在身边时可输入一枚恢复码）`;
    App.renderIcons(root);
    if (input) setTimeout(() => input.focus(), 60);
  }

  function hideLogin() {
    document.getElementById('login-root').hidden = true;
    document.getElementById('app').hidden = false;
    document.body.classList.remove('login-open');
  }

  function clearAppView() {
    resetAllPages();
    if (typeof App.closeSidebar === 'function') App.closeSidebar();
    const container = document.getElementById('page');
    if (container) container.innerHTML = '';
    const pop = document.getElementById('user-pop');
    if (pop) pop.hidden = true;
  }

  App.Auth = {
    onUnauthorized() {
      const root = document.getElementById('login-root');
      if (root && !root.hidden) return;
      clearAppView();
      refreshAuth().then(() => { if (!auth.info.user) showLogin(); });
    },
    onNeedSetPassword() {
      const root = document.getElementById('login-root');
      if (root && !root.hidden) return;
      clearAppView();
      refreshAuth().then(() => showLogin());
    },
  };

  function bindAuthForms() {
    const setupForm = document.getElementById('setup-form');
    const loginForm = document.getElementById('login-form');

    setupForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      setLoginErr('setup-err', '');
      const username = (setupForm.querySelector('[name="username"]').value || '').trim();
      const pw = setupForm.querySelector('[name="password"]').value;
      const confirmPw = setupForm.querySelector('[name="confirm"]').value;
      const companyName = ((setupForm.querySelector('[name="company_name"]') || {}).value || '').trim();
      const shortName = ((setupForm.querySelector('[name="short_name"]') || {}).value || '').trim();
      if (username && username.length < 2) { setLoginErr('setup-err', '管理员账号至少 2 个字符（留空使用默认账号）'); return; }
      if (username && /\s/.test(username)) { setLoginErr('setup-err', '管理员账号不能包含空格'); return; }
      if (!pw) { setLoginErr('setup-err', '请设置登录密码'); return; }
      if (pw !== pw.trim()) { setLoginErr('setup-err', '密码首尾不能包含空格'); return; }
      if (pw.length < 6) { setLoginErr('setup-err', '密码至少 6 位'); return; }
      if (pw !== confirmPw) { setLoginErr('setup-err', '两次输入的密码不一致'); return; }
      if (!companyName) { setLoginErr('setup-err', '请填写公司名称（登录页左上角显示）'); return; }
      if (!shortName) { setLoginErr('setup-err', '请填写公司简称（首页左上角显示）'); return; }
      const logoInput = setupForm.querySelector('[name="logo"]');
      const logoFile = logoInput && logoInput.files && logoInput.files[0] ? logoInput.files[0] : null;
      if (logoFile && logoFile.size > 2 * 1024 * 1024) { setLoginErr('setup-err', '图标文件不能超过 2MB，请压缩后再选择'); return; }
      const btn = document.getElementById('setup-btn');
      btn.disabled = true;
      btn.textContent = '正在设置…';
      try {
        const fd = new FormData();
        fd.append('username', username || '安徽交科');
        fd.append('password', pw);
        fd.append('confirm', confirmPw);
        fd.append('company_name', companyName);
        fd.append('short_name', shortName);
        if (logoFile) fd.append('logo', logoFile);
        const res = await api('/api/auth/setup', { method: 'POST', form: fd, allow401: true });
        auth.info = { initialized: true, user: res.user, adminUsername: res.user.username, modules: auth.info.modules || [], brand: res.brand_config || auth.info.brand || null };
        applyAuth(res.user, auth.info.modules);
        applyBrand(res.brand_config || null);
        setupForm.reset();
        toast('管理员账号与公司信息已设置', 'ok');
        await enterApp(true);
      } catch (err) {
        setLoginErr('setup-err', err.message || '设置失败');
        if (err.status === 409) { await refreshAuth(); showLogin(); }
      } finally {
        btn.disabled = false;
        btn.textContent = '设置并进入系统';
      }
    });

    loginForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      setLoginErr('login-err', '');
      const u = loginForm.querySelector('[name="username"]').value.trim();
      const pInput = loginForm.querySelector('[name="password"]');
      const p = pInput.value;
      if (!u) { setLoginErr('login-err', '请输入用户名'); return; }
      if (!p) { setLoginErr('login-err', '请输入密码'); return; }
      const btn = document.getElementById('login-btn');
      btn.disabled = true;
      btn.textContent = '正在登录…';
      try {
        const res = await api('/api/auth/login', { method: 'POST', body: { username: u, password: p }, allow401: true });
        if (res && res.need_2fa) {
          // 管理员已开启二次验证：进入第二步输入动态码
          auth.info = { initialized: true, user: null, adminUsername: res.username || u, modules: auth.info.modules || [], twofa_pending: true };
          applyAuth(null);
          pInput.value = '';
          showTotpForm(res.username || u);
          return;
        }
        auth.info = { initialized: true, user: res.user, adminUsername: res.user.username, modules: auth.info.modules || [] };
        applyAuth(res.user, auth.info.modules);
        pInput.value = '';
        if (res.user && res.user.must_change_password) {
          loginForm.reset();
          showForcePwForm();
          toast('当前为初始密码，请先重新设置登录密码', 'warn');
        } else {
          toast('登录成功', 'ok');
          await enterApp(true);
        }
      } catch (err) {
        setLoginErr('login-err', err.message || '登录失败');
        if (err.status === 400 && err.data && err.data.need_setup) { await refreshAuth(); showLogin(); }
      } finally {
        btn.disabled = false;
        btn.textContent = '登 录';
      }
    });

    // 管理员登录二次验证（动态码 / 恢复码）
    const totpForm = document.getElementById('totp-form');
    if (totpForm) {
      const codeInput = totpForm.querySelector('[name="code"]');
      totpForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        setLoginErr('totp-err', '');
        const code = (codeInput.value || '').trim();
        if (!code) { setLoginErr('totp-err', '请输入 6 位动态验证码或恢复码'); return; }
        const btn = document.getElementById('totp-btn');
        btn.disabled = true;
        btn.textContent = '正在验证…';
        try {
          const res = await api('/api/auth/login-2fa', { method: 'POST', body: { code }, allow401: true });
          auth.info = { initialized: true, user: res.user, adminUsername: res.user.username, modules: auth.info.modules || [] };
          applyAuth(res.user, auth.info.modules);
          codeInput.value = '';
          if (res.used_recovery) {
            toast(`已使用恢复码登录，剩余 ${res.recovery_left != null ? res.recovery_left : 0} 个恢复码，建议尽快重新生成`, 'warn');
          } else {
            toast('登录成功', 'ok');
          }
          await enterApp(true);
        } catch (err) {
          setLoginErr('totp-err', err.message || '验证失败');
          if (err.data && err.data.need_login) { await refreshAuth(); showLogin(); }
        } finally {
          btn.disabled = false;
          btn.textContent = '验证并进入系统';
        }
      });
      const backBtn = document.getElementById('totp-back');
      if (backBtn) backBtn.addEventListener('click', async () => {
        try { await api('/api/auth/logout', { method: 'POST' }); } catch (e) { /* ignore */ }
        auth.info = { initialized: true, user: null, adminUsername: auth.info.adminUsername, modules: auth.info.modules || [] };
        applyAuth(null);
        showLogin();
      });
    }

    const forceForm = document.getElementById('forcepw-form');
    if (forceForm) {
      forceForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        setLoginErr('forcepw-err', '');
        const nInput = forceForm.querySelector('[name="new_password"]');
        const cInput = forceForm.querySelector('[name="confirm"]');
        const newPw = nInput.value;
        const confirmPw = cInput.value;
        if (!newPw) { setLoginErr('forcepw-err', '请设置新的登录密码'); return; }
        if (newPw !== newPw.trim()) { setLoginErr('forcepw-err', '密码首尾不能包含空格'); return; }
        if (newPw.length < 6) { setLoginErr('forcepw-err', '密码至少 6 位'); return; }
        if (newPw !== confirmPw) { setLoginErr('forcepw-err', '两次输入的新密码不一致'); return; }
        const btn = document.getElementById('forcepw-btn');
        btn.disabled = true;
        btn.textContent = '正在保存…';
        try {
          await api('/api/auth/change-password', { method: 'POST', body: { new_password: newPw, confirm: confirmPw }, allow401: true });
          auth.info.user = Object.assign({}, auth.info.user, { must_change_password: false });
          applyAuth(auth.info.user, auth.info.modules);
          nInput.value = '';
          cInput.value = '';
          toast('登录密码已设置', 'ok');
          await enterApp(true);
        } catch (err) {
          setLoginErr('forcepw-err', err.message || '设置失败');
        } finally {
          btn.disabled = false;
          btn.textContent = '保存新密码并进入系统';
        }
      });
      const outBtn = document.getElementById('forcepw-logout');
      if (outBtn) outBtn.addEventListener('click', async () => {
        try { await api('/api/auth/logout', { method: 'POST' }); } catch (e) { /* ignore */ }
        auth.info = { initialized: true, user: null, adminUsername: auth.info.adminUsername, modules: auth.info.modules || [] };
        applyAuth(null);
        showLogin();
      });
    }

    const forgotBtn = document.getElementById('forgot-pw-btn');
    if (forgotBtn) forgotBtn.addEventListener('click', () => openForgotPassword());
  }

  function openForgotPassword() {
    formModal({
      title: '忘记密码',
      size: 'sm',
      html:
        `<div class="notice info">${ico('info')}<div>请输入您的用户名并提交申请，管理员在「用户设置」中看到申请后会为您重新设置新的初始密码；您用新的登录密码登录后需再次设置新的登录密码。</div></div>` +
        `<div class="field"><label class="req">用户名</label><input class="input" name="username" maxlength="32" placeholder="请输入您的登录用户名" autocomplete="username"></div>`,
      submitText: '提交申请',
      onSubmit: async (m) => {
        const username = fieldVal(m.el, 'username').trim();
        if (!username) throw new Error('请填写用户名');
        const r = await api('/api/auth/forgot-password', { method: 'POST', body: { username }, allow401: true });
        toast((r && r.message) || '已提交密码重置申请，请联系管理员重新设置初始密码', 'ok');
      },
    });
  }

  function openChangePassword() {
    formModal({
      title: '修改登录密码',
      size: 'sm',
      html:
        `<div class="login-form">` +
        `<div class="field"><label class="req">原密码</label><input class="input" type="password" name="old_password" maxlength="64" autocomplete="current-password"></div>` +
        `<div class="field"><label class="req">新密码</label><input class="input" type="password" name="new_password" placeholder="至少 6 位" maxlength="64" autocomplete="new-password"></div>` +
        `<div class="field"><label class="req">确认新密码</label><input class="input" type="password" name="confirm" maxlength="64" autocomplete="new-password"></div>` +
        `</div>`,
      submitText: '保存新密码',
      onSubmit: async (m) => {
        const oldPw = fieldVal(m.el, 'old_password');
        const newPw = fieldVal(m.el, 'new_password');
        const confirmPw = fieldVal(m.el, 'confirm');
        if (!oldPw) throw new Error('请输入原密码');
        if (!newPw) throw new Error('请输入新密码');
        if (newPw.length < 6) throw new Error('新密码至少 6 位');
        if (newPw !== confirmPw) throw new Error('两次输入的新密码不一致');
        await api('/api/auth/change-password', { method: 'POST', body: { old_password: oldPw, new_password: newPw, confirm: confirmPw } });
        toast('登录密码已修改，下次登录请使用新密码', 'ok');
      },
    });
  }

  // ------------------------------------------------------------------ 管理员登录二次验证（TOTP）
  function openTwofa() {
    const S = { enabled: false, recovery_left: 0, username: '', setup: null, codes: null, mode: 'view', err: '' };
    const m = openModal({
      title: '登录二次验证',
      size: 'md',
      html: loadingHtml('正在读取二次验证状态…'),
      foot:
        `<button class="btn" type="button" data-close>关闭</button>` +
        `<button class="btn soft" type="button" data-act="refresh">${ico('refresh')}刷新状态</button>`,
    });

    function errHtml() {
      return `<div class="login-err${S.err ? ' show' : ''}" id="twofa-err">${esc(S.err || '')}</div>`;
    }

    function codesHtml() {
      const codes = S.codes || [];
      if (!codes.length) return '';
      return (
        `<div class="twofa-codes">` +
        `<div class="twofa-codes-title">${ico('alert')}一次性恢复码（仅本次显示，请立即抄写或拍照保存）</div>` +
        `<div class="twofa-codes-grid">${codes.map((c) => `<span class="mono">${esc(c)}</span>`).join('')}</div>` +
        `<div class="small muted">每个恢复码只能使用一次：手机丢失或无法获取动态码时，在登录第二步输入一枚恢复码即可登录。重新生成后旧恢复码全部失效。</div>` +
        `<div style="margin-top:8px"><button class="btn soft sm" type="button" data-act="copy-codes">${ico('file')}复制全部恢复码</button></div>` +
        `</div>`
      );
    }

    function codePromptHtml(kind) {
      const isDisable = kind === 'disable';
      return (
        `<div class="notice ${isDisable ? 'danger' : 'info'}">${ico('shield')}<div>${isDisable
          ? '关闭后管理员登录将不再需要动态验证码，安全性会降低。请输入手机验证器当前显示的 6 位动态码（或一枚恢复码）以确认关闭。'
          : '重新生成后，之前保存的恢复码将全部失效。请输入手机验证器当前显示的 6 位动态码以确认操作。'}</div></div>` +
        `<div class="field"><label class="req">${isDisable ? '动态验证码 / 恢复码' : '6 位动态验证码'}</label>` +
        `<input class="input" id="twofa-code" inputmode="numeric" maxlength="24" placeholder="${isDisable ? '6 位动态码或恢复码 XXXX-XXXX' : '6 位数字'}" autocomplete="one-time-code"></div>` +
        errHtml() +
        `<div class="twofa-actions">` +
        `<button class="btn ${isDisable ? 'danger-solid' : 'primary'}" type="button" data-act="${isDisable ? 'do-disable' : 'do-recover'}">${isDisable ? '确认关闭二次验证' : '确认重新生成'}</button>` +
        `<button class="btn" type="button" data-act="cancel">取消</button>` +
        `</div>`
      );
    }

    function bindHtml() {
      const s = S.setup || {};
      const qr = s.qr_svg
        ? `<div class="twofa-qr">${s.qr_svg}</div>`
        : `<div class="twofa-qr twofa-qr-empty">${ico('qr')}<div class="small muted">当前环境未安装二维码组件，请手动输入下方密钥</div></div>`;
      return (
        `<div class="twofa-bind">` +
        qr +
        `<div class="twofa-bind-main">` +
        `<ol class="twofa-steps">` +
        `<li>在手机安装任意 TOTP 验证器 App（如 Google Authenticator、Microsoft Authenticator、微信小程序「腾讯身份验证器」或手机自带验证器）。</li>` +
        `<li>用验证器扫描左侧二维码；无法扫码时手动添加，输入下方密钥并选择「基于时间」。</li>` +
        `<li>输入验证器当前显示的 6 位动态码，点击「验证并开启」。</li>` +
        `</ol>` +
        `<div class="twofa-secret"><span>密钥</span><code class="mono" id="twofa-secret">${esc(s.secret || '')}</code></div>` +
        `<div class="small muted">账号：${esc(s.account || '')} · 发行方：${esc(s.issuer || '')} · 6 位数字 / 30 秒</div>` +
        `<div class="field" style="margin-top:10px"><label class="req">手机验证器中的 6 位动态码</label>` +
        `<input class="input" id="twofa-code" inputmode="numeric" maxlength="6" placeholder="6 位数字" autocomplete="one-time-code"></div>` +
        errHtml() +
        `<div class="twofa-actions">` +
        `<button class="btn primary" type="button" data-act="enable">${ico('check')}验证并开启</button>` +
        `<button class="btn" type="button" data-act="cancel">取消</button>` +
        `</div>` +
        `</div></div>`
      );
    }

    function viewHtml() {
      if (S.mode === 'bind') return bindHtml();
      if (S.mode === 'disable') return codePromptHtml('disable');
      if (S.mode === 'recover') return codePromptHtml('recover');
      if (!S.enabled) {
        return (
          `<div class="notice info">${ico('shield')}<div>登录二次验证采用标准 TOTP 动态口令（6 位数字，每 30 秒更新）。开启后，管理员用密码登录后还需输入手机验证器中的动态码才能进入系统，可显著提升管理员账号安全性；普通用户登录流程不变。</div></div>` +
          codesHtml() +
          `<div class="twofa-status"><span class="badge neutral">当前状态：未开启</span><span class="muted">账号：${esc(S.username || '')}</span></div>` +
          errHtml() +
          `<div class="twofa-actions"><button class="btn primary" type="button" data-act="setup">${ico('qr')}开始绑定手机验证器</button></div>`
        );
      }
      return (
        `<div class="notice ok">${ico('shield')}<div><b>已开启登录二次验证</b>：管理员登录时需在密码之后输入 6 位动态验证码。剩余一次性恢复码 <b>${S.recovery_left}</b> 个。</div></div>` +
        codesHtml() +
        `<ul class="help-list">` +
        `<li><b>更换手机或重装验证器：</b>先点击「关闭二次验证」，再重新开始绑定。</li>` +
        `<li><b>手机丢失且恢复码已用完：</b>在服务器执行 <code>python app.py --reset-password</code> 清空登录账号后重新初始化管理员账号与密码（业务数据不受影响），二次验证同时关闭。</li>` +
        `</ul>` +
        errHtml() +
        `<div class="twofa-actions">` +
        `<button class="btn soft" type="button" data-act="recover">${ico('refresh')}重新生成恢复码</button>` +
        `<button class="btn danger" type="button" data-act="disable">${ico('lock')}关闭二次验证</button>` +
        `</div>`
      );
    }

    function render() {
      m.setBody(viewHtml());
      const ci = m.el.querySelector('#twofa-code');
      if (ci) setTimeout(() => ci.focus(), 40);
    }

    function setErr(msg) {
      S.err = msg || '';
      const el = m.el.querySelector('#twofa-err');
      if (el) {
        el.textContent = S.err;
        el.classList.toggle('show', !!S.err);
      }
    }

    async function load() {
      try {
        const r = await api('/api/auth/totp/status');
        S.enabled = !!r.enabled;
        S.recovery_left = r.recovery_left || 0;
        S.username = r.username || '';
        S.mode = 'view';
        S.err = '';
        render();
      } catch (e) {
        m.setBody(`<div class="notice danger">${ico('alert')}<div>${esc(e.message || '读取二次验证状态失败')}</div></div>`);
      }
    }

    m.el.addEventListener('click', async (e) => {
      const btn = e.target.closest('[data-act]');
      if (!btn) return;
      const act = btn.dataset.act;
      if (act === 'refresh') { load(); return; }
      if (act === 'cancel') { S.mode = 'view'; S.err = ''; render(); return; }
      if (act === 'copy-codes') {
        const txt = (S.codes || []).join('\n');
        try {
          await navigator.clipboard.writeText(txt);
          toast('恢复码已复制到剪贴板', 'ok');
        } catch (err) {
          toast('复制失败，请手动抄写恢复码', 'warn');
        }
        return;
      }
      if (act === 'setup') {
        setErr('');
        btn.disabled = true;
        try {
          S.setup = await api('/api/auth/totp/setup', { method: 'POST', body: {} });
          S.mode = 'bind';
          S.err = '';
          render();
        } catch (err) {
          setErr(err.message || '获取二维码失败');
          btn.disabled = false;
        }
        return;
      }
      if (act === 'enable') {
        const code = ((m.el.querySelector('#twofa-code') || {}).value || '').trim();
        if (!code) { setErr('请输入手机验证器中的 6 位动态验证码'); return; }
        btn.disabled = true;
        try {
          const r = await api('/api/auth/totp/enable', { method: 'POST', body: { code } });
          S.enabled = true;
          S.codes = r.recovery_codes || [];
          S.recovery_left = S.codes.length;
          S.setup = null;
          S.mode = 'view';
          S.err = '';
          render();
          toast('已开启登录二次验证，请立即保存恢复码', 'ok');
        } catch (err) {
          setErr(err.message || '验证码不正确');
          btn.disabled = false;
        }
        return;
      }
      if (act === 'recover' || act === 'disable') {
        S.mode = act;
        S.err = '';
        render();
        return;
      }
      if (act === 'do-recover' || act === 'do-disable') {
        const code = ((m.el.querySelector('#twofa-code') || {}).value || '').trim();
        if (!code) { setErr('请输入动态验证码'); return; }
        btn.disabled = true;
        try {
          if (act === 'do-recover') {
            const r = await api('/api/auth/totp/recovery-codes', { method: 'POST', body: { code } });
            S.codes = r.recovery_codes || [];
            S.recovery_left = S.codes.length;
            S.mode = 'view';
            S.err = '';
            render();
            toast('已重新生成恢复码，旧恢复码已全部失效', 'ok');
          } else {
            await api('/api/auth/totp/disable', { method: 'POST', body: { code } });
            S.enabled = false;
            S.codes = null;
            S.recovery_left = 0;
            S.mode = 'view';
            S.err = '';
            if (auth.info.user) auth.info.user.totp_enabled = false;
            render();
            toast('已关闭登录二次验证', 'ok');
          }
        } catch (err) {
          setErr(err.message || '操作失败');
          btn.disabled = false;
        }
        return;
      }
    });

    load();
  }

  // ------------------------------------------------------------------ 消息推送（Bark · iPhone）
  function openBark() {
    const S = { cfg: null, err: '' };
    const m = openModal({
      title: '消息推送（Bark · iPhone）',
      size: 'md',
      html: loadingHtml('正在读取推送设置…'),
      foot:
        `<button class="btn" type="button" data-close>关闭</button>` +
        `<button class="btn soft" type="button" data-act="test">${ico('send')}发送测试推送</button>` +
        `<button class="btn primary" type="button" data-act="save">${ico('check')}保存设置</button>`,
    });

    function viewHtml() {
      const c = S.cfg || {};
      const catalog = c.events_catalog || [];
      const on = new Set(c.events || []);
      const dft = c.default_server || 'https://api.day.app';
      const sounds = c.sounds_catalog || [];
      const curSound = c.sound || '';
      const soundOpts = sounds.map((s) =>
        `<option value="${esc(s.key)}" ${curSound === s.key ? 'selected' : ''}>${esc(s.label)}</option>`
      ).join('');
      const iconUrl = c.icon_url || '';
      return (
        `<div class="notice info">${ico('send')}<div>在 iPhone 上安装 <b>Bark</b> App（App Store 搜索「Bark」），首页会显示一条专属推送地址（形如 <code>https://api.day.app/设备Key</code>）。把设备 Key 填到下方即可收到与本账号有关的待办与提醒，无需打开本系统；每个用户只接收自己的通知。</div></div>` +
        `<div class="field"><label class="check-line"><input type="checkbox" id="bark-enabled" ${c.enabled !== false ? 'checked' : ''}> 启用消息推送（取消勾选后不再向我发送任何通知）</label></div>` +
        `<div class="field"><label>Bark 设备 Key <span class="small muted">（可直接粘贴完整推送地址，保存 / 测试时自动识别）</span></label>` +
        `<input class="input" id="bark-key" autocomplete="off" placeholder="在 Bark App 首页复制，例如 aBcDeFgHiJkLmNoPqRsTuV" value="${esc(c.device_key || '')}"></div>` +
        `<div class="field"><label>Bark 服务器 <span class="small muted">（留空使用官方服务器；自建 bark-server 请填写其地址）</span></label>` +
        `<input class="input" id="bark-server" autocomplete="off" placeholder="${esc(dft)}" value="${esc(c.server || '')}"></div>` +
        `<div class="field"><label>推送声音 <span class="small muted">（iPhone 收到通知时播放的提示音，可在下方「发送测试推送」试听）</span></label>` +
        `<select class="select" id="bark-sound">${soundOpts}</select></div>` +
        `<div class="field"><label>推送图标 <span class="small muted">（默认使用公司设置的 Logo，管理员在「系统设置 → 品牌设置」更换后自动同步）</span></label>` +
        `<div class="bark-icon-row">` +
        `<img id="bark-icon-preview" class="bark-icon-preview" alt="推送图标" ${iconUrl ? `src="${esc(iconUrl)}"` : 'hidden'} onerror="this.hidden=true">` +
        `<div class="small muted" id="bark-icon-url">${iconUrl ? esc(iconUrl) : '未配置外网访问地址：暂不附带图标（使用 Bark 默认图标）'}</div>` +
        `</div></div>` +
        `<div class="field"><label>接收哪些通知</label><div class="bark-events">` +
        catalog.map((ev) =>
          `<label class="check-line"><input type="checkbox" data-bark-event="${esc(ev.key)}" ${on.has(ev.key) ? 'checked' : ''}> <b>${esc(ev.label)}</b><span class="small muted">${esc(ev.desc)}</span></label>`
        ).join('') +
        `</div></div>` +
        (c.is_admin
          ? `<div class="mini-title"><span>管理员设置</span><span class="line"></span></div>` +
            `<div class="bark-admin-row">` +
            `<div class="field"><label>每日待办摘要时间</label><input class="input" id="bark-summary-time" type="time" value="${esc(c.summary_time || '08:30')}"></div>` +
            `<div class="field"><label>证件到期检查时间</label><input class="input" id="bark-cert-time" type="time" value="${esc(c.cert_time || '09:00')}"></div>` +
            `</div>` +
            `<div class="field" style="margin-top:8px"><label>外网访问地址 <span class="small muted">（用于拼接推送图标的公网地址，需手机流量下可访问，如 https://oa.example.com:8443；留空则不附带图标）</span></label>` +
            `<input class="input" id="bark-public-base" autocomplete="off" placeholder="https://oa.example.com:8443" value="${esc(c.public_base || '')}"></div>` +
            `<div class="small muted">每日摘要只推送给开启「每日待办摘要」且当日有待办的用户；证件到期提醒只推送给开启「证件到期提醒」的管理员（到期前 90 / 30 / 7 天及已过期各提醒一次）。管理员设置随下方「保存设置」一起保存。</div>` +
            `<div id="bark-logs-box" class="bark-logs small muted">正在读取推送记录…</div>`
          : '') +
        `<div class="login-err${S.err ? ' show' : ''}" id="bark-err">${esc(S.err || '')}</div>` +
        (c.last_push
          ? `<div class="small muted" style="margin-top:8px">我的最近一次推送：${esc(c.last_push.created_at || '')}（${c.last_push.ok ? '成功' : '失败'}${c.last_push.ok ? '' : '：' + esc(c.last_push.detail || '')}）</div>`
          : '')
      );
    }

    function syncIconPreview() {
      const baseEl = m.el.querySelector('#bark-public-base');
      const img = m.el.querySelector('#bark-icon-preview');
      const txt = m.el.querySelector('#bark-icon-url');
      const base = baseEl ? String(baseEl.value || '').trim().replace(/\/+$/, '') : '';
      const path = (S.cfg && S.cfg.brand_logo_path) || '/api/brand/logo';
      const url = base ? base + path : '';
      if (img) {
        if (url) {
          img.hidden = false;
          img.src = url;
        } else {
          img.hidden = true;
          img.removeAttribute('src');
        }
      }
      if (txt) txt.textContent = url || '未配置外网访问地址：暂不附带图标（使用 Bark 默认图标）';
    }

    function showErr() {
      const el = m.el.querySelector('#bark-err');
      if (el) {
        el.textContent = S.err || '';
        el.classList.toggle('show', !!S.err);
      }
    }

    function readForm() {
      const val = (sel) => {
        const el = m.el.querySelector(sel);
        return el ? el.value.trim() : '';
      };
      const enabledEl = m.el.querySelector('#bark-enabled');
      const events = Array.from(m.el.querySelectorAll('[data-bark-event]'))
        .filter((x) => x.checked)
        .map((x) => x.dataset.barkEvent);
      return {
        enabled: enabledEl ? enabledEl.checked : true,
        device_key: val('#bark-key'),
        server: val('#bark-server'),
        sound: val('#bark-sound'),
        events,
      };
    }

    function readGlobal() {
      const a = m.el.querySelector('#bark-summary-time');
      const b = m.el.querySelector('#bark-cert-time');
      const base = m.el.querySelector('#bark-public-base');
      return {
        summary_time: a ? a.value : '',
        cert_time: b ? b.value : '',
        public_base: base ? base.value.trim() : '',
      };
    }

    async function loadLogs() {
      const box = m.el.querySelector('#bark-logs-box');
      if (!box) return;
      try {
        const r = await api('/api/bark/logs?limit=8');
        const logs = r.logs || [];
        if (!logs.length) {
          box.innerHTML = '暂无推送记录';
          return;
        }
        box.innerHTML =
          `<div class="mini-title"><span>最近推送记录</span><span class="line"></span></div>` +
          logs.map((l) =>
            `<div class="bark-log-row"><span class="mono">${esc((l.created_at || '').slice(5, 16))}</span> ` +
            `<b>${esc(l.username || '')}</b> · ${esc(l.title || l.event || '')} ` +
            `<span class="${l.ok ? 'bark-ok' : 'bark-fail'}">${l.ok ? '成功' : '失败'}</span>` +
            (l.ok ? '' : ` <span class="small muted">${esc(l.detail || '')}</span>`) +
            `</div>`
          ).join('');
      } catch (e) {
        box.innerHTML = '暂无推送记录';
      }
    }

    function render() {
      m.setBody(viewHtml());
      const baseInp = m.el.querySelector('#bark-public-base');
      if (baseInp) baseInp.addEventListener('input', syncIconPreview);
      if (S.cfg && S.cfg.is_admin) loadLogs();
    }

    async function load() {
      try {
        const r = await api('/api/me/bark');
        S.cfg = r;
        S.err = '';
        render();
      } catch (e) {
        m.setBody(`<div class="notice danger">${ico('alert')}<div>${esc(e.message || '读取推送设置失败')}</div></div>`);
      }
    }

    m.el.addEventListener('click', async (e) => {
      const btn = e.target.closest('[data-act]');
      if (!btn) return;
      const act = btn.dataset.act;
      if (act === 'test') {
        S.err = '';
        const form = readForm();
        if (!form.device_key) {
          S.err = '请先填写 Bark 设备 Key';
          showErr();
          return;
        }
        btn.disabled = true;
        try {
          const tbody = { device_key: form.device_key, server: form.server, sound: form.sound };
          const baseEl = m.el.querySelector('#bark-public-base');
          if (baseEl && S.cfg && S.cfg.is_admin) tbody.public_base = baseEl.value.trim();
          const r = await api('/api/me/bark/test', { method: 'POST', body: tbody });
          if (r.ok) {
            S.err = '';
            showErr();
            toast(r.message || '测试推送已发送', 'ok');
          } else {
            S.err = r.message || '测试推送失败';
            showErr();
          }
        } catch (err) {
          S.err = err.message || '测试推送失败';
          showErr();
        } finally {
          btn.disabled = false;
        }
        return;
      }
      if (act === 'save') {
        S.err = '';
        const payload = readForm();
        btn.disabled = true;
        try {
          const r = await api('/api/me/bark', { method: 'POST', body: payload });
          if (S.cfg && S.cfg.is_admin) {
            const gv = readGlobal();
            const gbody = { public_base: gv.public_base };
            if (gv.summary_time) gbody.summary_time = gv.summary_time;
            if (gv.cert_time) gbody.cert_time = gv.cert_time;
            const g = await api('/api/bark/global', { method: 'POST', body: gbody });
            if (g && g.global_time) {
              r.summary_time = g.global_time.summary_time;
              r.cert_time = g.global_time.cert_time;
            }
            if (g && typeof g.public_base === 'string') {
              r.public_base = g.public_base;
              r.icon_url = g.icon_url || '';
            }
          }
          S.cfg = r;
          render();
          toast('推送设置已保存', 'ok');
        } catch (err) {
          S.err = err.message || '保存失败';
          showErr();
        } finally {
          btn.disabled = false;
        }
        return;
      }
    });

    load();
  }

  function bindAppChrome() {
    App.renderIcons(document.getElementById('app'));
    const sel = document.getElementById('company-select');
    sel.addEventListener('change', () => switchCompany(Number(sel.value)));
    document.getElementById('btn-help').addEventListener('click', openHelp);

    // 账号菜单
    const pop = document.getElementById('user-pop');
    const chip = document.getElementById('btn-user');
    chip.addEventListener('click', (e) => { e.stopPropagation(); pop.hidden = !pop.hidden; });
    document.addEventListener('click', (e) => {
      if (!pop.hidden && !pop.contains(e.target) && e.target !== chip && !chip.contains(e.target)) pop.hidden = true;
    });
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !pop.hidden) pop.hidden = true; });
    const btnUsers = pop.querySelector('#btn-users');
    if (btnUsers) btnUsers.addEventListener('click', () => { pop.hidden = true; location.hash = '#/users'; });
    pop.querySelector('#btn-backup').addEventListener('click', () => { pop.hidden = true; openBackup(); });
    const btn2fa = pop.querySelector('#btn-2fa');
    if (btn2fa) btn2fa.addEventListener('click', () => { pop.hidden = true; openTwofa(); });
    const btnBark = pop.querySelector('#btn-bark');
    if (btnBark) btnBark.addEventListener('click', () => { pop.hidden = true; openBark(); });
    pop.querySelector('#btn-change-pw').addEventListener('click', () => { pop.hidden = true; openChangePassword(); });
    pop.querySelector('#btn-logout').addEventListener('click', () => {
      pop.hidden = true;
      confirm({
        title: '退出登录', okText: '退出登录',
        text: '确定退出当前账号吗？退出后需要重新输入用户名和密码才能进入。',
        onOk: async () => {
          try { await api('/api/auth/logout', { method: 'POST' }); } catch (e) { /* ignore */ }
          auth.info = { initialized: true, user: null, adminUsername: auth.info.adminUsername, modules: auth.info.modules || [] };
          applyAuth(null);
          currentPage = '';
          clearAppView();
          showLogin();
        },
      });
    });

    window.addEventListener('hashchange', onHashChange);

    // 手机端侧栏抽屉（v1.3.9）：汉堡按钮打开，遮罩 / 关闭按钮 / 点击菜单项 / Esc 收起
    const sidebarMask = document.getElementById('sidebar-mask');
    const openSidebar = () => {
      if (!App.isMobile()) return;
      document.body.classList.add('sidebar-open');
      if (sidebarMask) sidebarMask.hidden = false;
    };
    const closeSidebar = () => {
      document.body.classList.remove('sidebar-open');
      if (sidebarMask) sidebarMask.hidden = true;
    };
    App.closeSidebar = closeSidebar;
    const menuBtn = document.getElementById('btn-menu');
    if (menuBtn) menuBtn.addEventListener('click', openSidebar);
    const closeBtn = document.getElementById('btn-sidebar-close');
    if (closeBtn) closeBtn.addEventListener('click', closeSidebar);
    if (sidebarMask) sidebarMask.addEventListener('click', closeSidebar);
    const sidebarEl = document.getElementById('sidebar');
    if (sidebarEl) sidebarEl.addEventListener('click', (e) => {
      if (e.target && e.target.closest && e.target.closest('.nav-item')) closeSidebar();
    });
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeSidebar(); });
  }

  async function enterApp(fresh) {
    hideLogin();
    applyNavPermissions();
    renderUserChip();
    if (!auth.appBound) { bindAppChrome(); auth.appBound = true; }
    if (fresh) {
      resetAllPages();
      currentPage = '';
      try { history.replaceState(null, '', '#/home'); } catch (e) { location.hash = '#/home'; }
    }
    await loadAppData();
  }

  async function loadAppData() {
    const container = document.getElementById('page');
    try {
      const d = await api('/api/bootstrap');
      App.state.companies = d.companies;
      App.state.companyId = d.company_id;
      App.state.accounts = d.accounts;
      App.state.feeTypes = d.fee_types;
      App.state.loaded = true;
    } catch (e) {
      if (e && e.needLogin) return;
      container.innerHTML =
        `<div class="card"><div class="empty"><div class="empty-ico" style="background:var(--red-soft);color:var(--red)">${ico('alert')}</div>` +
        `<div class="empty-title">无法启动</div><div class="empty-text">${esc(e.message || '无法连接到本地服务')}</div>` +
        `<button class="btn soft" type="button" onclick="location.reload()">${ico('refresh')}重试</button></div></div>`;
      return;
    }
    renderCompanySelect();
    applyNavPermissions();
    if (!location.hash) location.hash = '#/home';
    renderPage(parseHash());
  }

  // ------------------------------------------------------------------ 启动
  async function boot() {
    App.renderIcons(document);
    App.refreshMobile();
    bindAuthForms();
    window.addEventListener('resize', () => {
      const was = App.isMobile();
      const now = App.refreshMobile();
      if (was !== now) {
        if (!now && typeof App.closeSidebar === 'function') App.closeSidebar();
        if (App.state.loaded && currentPage === 'home') renderPage('home');
      }
    });
    window.addEventListener('orientationchange', () => setTimeout(() => {
      const was = App.isMobile();
      const now = App.refreshMobile();
      if (was !== now && App.state.loaded && currentPage === 'home') renderPage('home');
    }, 220));
    const st = await refreshAuth();
    if (st.user && !st.user.must_change_password) await enterApp(false);
    else if (st.twofa_pending) showTotpForm(st.adminUsername);
    else showLogin();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
