/* ============================================================
   客户电联辅助系统 · 前端逻辑（单页应用）
   结构：App.nav(view) 切换视图 -> 各 renderXxx() 拉取 /api 渲染
   ============================================================ */
(function () {
  'use strict';
  var USER = window.__USER__ || {};
  var $ = function (s, el) { return (el || document).querySelector(s); };
  var $$ = function (s, el) { return Array.prototype.slice.call((el || document).querySelectorAll(s)); };

  var state = {
    meta: null,
    filters: { keyword: '', province: '', city: '', source: '', grades: [], date_from: '', date_to: '', comm_min: '', comm_max: '', sort: 'grade' },
    page: 1, size: 20, total: 0,
    currentId: null,
    adminTab: 'users',
    recRules: null,
    recList: [],
    owner: '',
    todos: { scope: 'all', status: '', q: '', sel: {} },
    sales: { cols: null, meta: null, items: [], groups: [], total: 0, page: 1, size: 20, sel: {},
      expandedCusts: {}, expandedOrders: {}, readonly: false,
      filters: { keyword: '', receive: '', ship: '', invoice: '', commission: '', cmonth: '' } }
  };

  var TITLES = {
    dashboard: ['工作台', '客户电联辅助系统 · 数据总览'],
    customers: ['客户管理', '客户信息展示 · 筛选 · 搜索 · 增删改查'],
    recommend: ['每日推荐', '今日应联系客户 · 智能推荐 · 规则可配置'],
    todos: ['待办', '待办事项管理 · 关联客户 · 筛选 · 多选导出'],
    sales: ['销售明细', '客户 → 订单 → 商品 · 自动计算 · 筛选导出 · 标签提醒'],
    reports: ['统计报表', '多维度客户与沟通数据分析'],
    today: ['今日联系客户', '今日已联系的客户清单 · 标准表格下载'],
    import: ['导入 / 导出', '新客户导入 · 模板下载 · 数据库导出 · 批次管理'],
    admin: ['管理员中心', '用户管理 · 导入批次 · 系统设置 · 操作日志'],
    detail: ['客户详情', '客户信息 · 沟通记录时间线 · 新增沟通']
  };

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function fmt(v) { return (v === null || v === undefined || v === '') ? '—' : esc(v); }
  function fmtSize(b) { if (!b) return '0'; b = Number(b); var u = ['B', 'KB', 'MB', 'GB']; var i = 0; while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; } return (Math.round(b * 10) / 10) + u[i]; }
  function short(s, n) { s = s || ''; return s.length > n ? s.slice(0, n) + '…' : s; }
  function gp(g) { g = (g || 'C').toUpperCase(); return '<span class="gpill ' + g + '">' + g + ' 级</span>'; }
  var GRADE_STYLE = { A: ['#e5484d', '#fdecec'], B: ['#f79009', '#fff4e5'], C: ['#2463eb', '#eaf0fe'], D: ['#8a94a6', '#eef1f5'] };
  function gradeSelect(r) {
    var g = (r.grade || 'C').toUpperCase(), st = GRADE_STYLE[g] || GRADE_STYLE.C;
    var opts = ['A', 'B', 'C', 'D'].map(function (gg) { return '<option value="' + gg + '" ' + (gg === g ? 'selected' : '') + '>' + gg + ' 级</option>'; }).join('');
    return '<select class="gpill-select" title="点击选择分级" style="color:' + st[0] + ';background:' + st[1] + ';border-color:' + st[0] + '22" onchange="App.saveGrade(\'' + r.customer_id + '\', this)">' + opts + '</select>';
  }
  function dt(s) { return s ? String(s).replace('T', ' ') : '—'; }

  /* ---------- 无感刷新：只更新发生变化的数据 ---------- */
  function _toDiv(html) { var d = document.createElement('div'); d.innerHTML = html; return d; }
  function patchChildren(container, html) {
    if (!container) return;
    var tmp = _toDiv(html), desired = Array.prototype.slice.call(tmp.children);
    var current = Array.prototype.slice.call(container.children);
    var byId = {}; current.forEach(function (n) { if (n.id) byId[n.id] = n; });
    var used = [];
    var out = desired.map(function (sn) {
      var old = (sn.id && byId[sn.id]) ? byId[sn.id] : null;
      if (!old) { for (var j = 0; j < current.length; j++) { if (used.indexOf(current[j]) < 0) { old = current[j]; break; } } }
      if (old && old.tagName === sn.tagName) {
        used.push(old);
        if (old.outerHTML !== sn.outerHTML) { container.replaceChild(sn, old); return sn; }
        return old;
      }
      return sn;
    });
    current.forEach(function (n) { if (used.indexOf(n) < 0 && n.parentNode === container) container.removeChild(n); });
    out.forEach(function (n, i) { if (container.children[i] !== n) container.insertBefore(n, container.children[i] || null); });
  }
  function setView(el, html, silent) {
    if (!el) return;
    if (!silent || !el.children.length) { el.innerHTML = html; return; }
    patchChildren(el, html);
  }
  /* 视图已渲染过：再次进入一律走静默 patch，避免整页“加载中…”闪白 */
  function enterView(el, silent) {
    if (!el) return !!silent;
    if (silent === 'force') return false;   /* force：强制整页重建（重置筛选/规则等需要同步工具栏状态的场景） */
    return !!silent || el.dataset.rendered === '1';
  }
  function _rowsFromHtml(html) {
    var tb = document.createElement('tbody');
    var t = document.createElement('table');
    t.appendChild(tb); tb.innerHTML = html || '';
    return Array.prototype.slice.call(tb.children);
  }
  function paintRowCells(crow, newTr) {
    if (!crow || !newTr) return;
    var newTds = Array.prototype.slice.call(newTr.children);
    newTds.forEach(function (nt, i) {
      var cur = crow.children[i];
      if (!cur) { crow.appendChild(nt); return; }
      if (cur.outerHTML !== nt.outerHTML) crow.replaceChild(nt, cur);
    });
    while (crow.children.length > newTds.length) crow.removeChild(crow.lastElementChild);
  }
  function patchRows(ob, html) {
    if (!ob) return;
    var desired = _rowsFromHtml(html);
    var oldNodes = Array.prototype.slice.call(ob.children);
    var byId = {};
    oldNodes.forEach(function (n) { if (n.id) byId[n.id] = n; });
    var out = [];
    desired.forEach(function (sn) {
      var old = (sn.id && byId[sn.id]) ? byId[sn.id] : null;
      if (!old) { out.push(sn); return; }
      delete byId[sn.id];
      var isDetail = sn.classList.contains('cust-detail');
      var isRow = sn.classList.contains('cust-row');
      if (isDetail && !old.classList.contains('hidden')) {
        // 已展开的面板：保留原节点，避免收起/重绘造成高度塌陷和跳动
        out.push(old); return;
      }
      if (isRow) {
        // 行：只替换发生变化的单元格，节点本身与展开状态保持不变
        paintRowCells(old, sn);
        if (old.className !== sn.className) old.className = sn.className;
        out.push(old); return;
      }
      if (old.outerHTML === sn.outerHTML) { out.push(old); return; }
      out.push(sn);
    });
    oldNodes.forEach(function (n) { if (out.indexOf(n) < 0 && n.parentNode === ob) ob.removeChild(n); });
    out.forEach(function (n, i) { if (ob.children[i] !== n) ob.insertBefore(n, ob.children[i] || null); });
    while (ob.children.length > out.length) ob.removeChild(ob.lastElementChild);
  }
  function patchTable(container, html) {
    if (!container) return;
    var oldTable = container.querySelector('table');
    var newTable = oldTable ? _toDiv(html).querySelector('table') : null;
    if (!oldTable || !newTable) { container.innerHTML = html; return; }
    var oh = oldTable.querySelector('thead'), nh = newTable.querySelector('thead');
    if (oh && nh && oh.outerHTML !== nh.outerHTML) oh.replaceWith(nh);
    var ob = oldTable.querySelector('tbody'), nb = newTable.querySelector('tbody');
    if (ob && nb) patchRows(ob, nb.innerHTML); else container.innerHTML = html;
  }

  function toast(msg, type) {
    var box = $('#toastbox');
    var el = document.createElement('div');
    el.className = 'toast ' + (type || 'ok');
    el.textContent = msg;
    box.appendChild(el);
    setTimeout(function () { el.remove(); }, 3200);
  }

  function isScoped() { return !!(state.owner && USER.role === 'admin'); }
  function withOwner(url) {
    if (!isScoped()) return url;
    var sep = url.indexOf('?') >= 0 ? '&' : '?';
    return url + sep + 'owner=' + encodeURIComponent(state.owner);
  }
  async function api(url, opts) {
    opts = opts || {};
    var method = String((opts.method || 'GET')).toUpperCase();
    if (url.indexOf('/api/') === 0) {
      if (method === 'GET') url = withOwner(url);
      else if (isScoped() && url.indexOf('/api/version') < 0) {
        throw new Error('当前是「查看其他账号」的只读视图，请先切回我的数据再操作');
      }
    }
    var r = await fetch(url, opts);
    if (r.status === 401) { location.href = '/login'; throw new Error('未登录'); }
    var d = null;
    try { d = await r.json(); } catch (e) { d = {}; }
    if (!r.ok) throw new Error((d && d.detail) || ('请求失败 ' + r.status));
    if (method !== 'GET' && url.indexOf('/api/version') < 0) markDataChanged();
    return d;
  }
  function qs(obj) {
    var p = new URLSearchParams();
    Object.keys(obj).forEach(function (k) {
      var v = obj[k];
      if (v === null || v === undefined || v === '') return;
      if (Array.isArray(v)) v = v.join(',');
      if (v !== '') p.append(k, v);
    });
    return p.toString();
  }
  function openModal(html) { $('#modalRoot').innerHTML = '<div class="overlay" onclick="if(event.target===this)App.closeModal()"><div class="modal">' + html + '</div></div>'; if (window.killAutocomplete) window.killAutocomplete($('#modalRoot')); }
  function closeModal() { $('#modalRoot').innerHTML = ''; }

  /* ---------------- 管理员：数据范围切换 ---------------- */
  async function loadOwnerSwitch() {
    var wrap = $('#scopeSwitchWrap');
    if (!wrap) return;
    if (USER.role !== 'admin') { wrap.classList.add('hidden'); return; }
    try {
      var d = await api('/api/admin/users');
      var items = (d.items || []).filter(function (u) { return String(u.user_id) !== String(USER.user_id) && u.status !== 'disabled'; });
      var opts = '<option value="">我的数据</option>' + items.map(function (u) {
        return '<option value="' + u.user_id + '">' + esc(u.display_name || u.username) + '（' + esc(u.username) + '）</option>';
      }).join('');
      var sel = $('#ownerSwitch');
      sel.innerHTML = opts;
      sel.value = isScoped() ? String(state.owner) : '';
      wrap.classList.remove('hidden');
    } catch (e) { wrap.classList.add('hidden'); }
  }
  function renderScopeBanner() {
    var b = $('#scopeBanner'); if (!b) return;
    var wrap = $('#scopeSwitchWrap'); if (wrap && USER.role === 'admin') wrap.classList.remove('hidden');
    if (!isScoped()) { b.classList.add('hidden'); b.innerHTML = ''; return; }
    var sel = $('#ownerSwitch');
    var name = sel && sel.selectedOptions[0] ? sel.selectedOptions[0].textContent : String(state.owner);
    b.className = 'scope-banner';
    b.innerHTML = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>' +
      '<div class="sb-txt"><b>正在查看其他账号的数据（只读）</b><div class="sub">数据范围：' + esc(name) + ' · 只展示该账号名下客户，不能修改 / 删除 / 新增</div></div>' +
      '<button class="btn ghost sm" onclick="App.switchOwner(\'\')">切回我的数据</button>';
  }
  function switchOwner(v) {
    state.owner = v || '';
    var sel = $('#ownerSwitch'); if (sel) sel.value = state.owner;
    renderScopeBanner();
    $$('.view').forEach(function (x) { x.innerHTML = ''; });
    var cur = state.currentView;
    if (!cur || cur === 'detail') cur = 'customers';
    nav(cur);
    loadSideStats();
    toast(state.owner ? '已切换为只读查看其他账号' : '已切回我的数据', state.owner ? 'warn' : 'ok');
  }

  /* ---------------- 导航 ---------------- */
  var TABS = [];
  /* 当前视图写进 URL hash（#/customers、#/detail/C000123），刷新后回到原页面 */
  var ROUTABLE = ['dashboard', 'customers', 'recommend', 'sales', 'todos', 'reports', 'today', 'import', 'admin'];
  function parseHash() {
    var h = (location.hash || '').replace(/^#\/?/, '');
    if (!h) return { view: '' };
    var parts = h.split('/'), v = parts[0];
    if (v === 'detail') return { view: 'detail', id: decodeURIComponent(parts.slice(1).join('/')) };
    return { view: ROUTABLE.indexOf(v) >= 0 ? v : '' };
  }
  function setHash(p) {
    var target = '#' + p;
    if (location.hash === target) return;
    try { history.replaceState(null, '', target); } catch (e) { location.hash = target; }
  }
  function nav(view) {
    if (view === 'admin' && USER.role !== 'admin') { toast('需要管理员权限', 'err'); return; }
    if (TABS.indexOf(view) < 0) {
      if (!tabFits(view)) {
        openModal('<div class="modal-h"><div><b>标签数量已达上限</b><div class="sub">再开新标签会挤压搜索框</div></div><button class="btn ghost sm" onclick="App.closeModal()">✕</button></div>' +
          '<div class="modal-b"><div class="mfld full"><label>请先关闭一个不用的标签</label><div class="tagrow">' +
          TABS.map(function (v) { return '<span class="tag-chip tag-pick" onclick="App.closeTab(\'' + v + '\');App.nav(\'' + view + '\');App.closeModal()">' + esc((TITLES[v] || [v])[0]) + ' ×</span>'; }).join('') +
          '</div></div></div><div class="modal-f"><button class="btn ghost" onclick="App.closeModal()">知道了</button></div>');
        return;
      }
      TABS.push(view);
    }
    state.currentView = view;
    setHash('/' + view);
    renderTabbar();
    $$('.nav-item[data-view]').forEach(function (b) { b.classList.toggle('active', b.dataset.view === view); });
    $$('.view').forEach(function (v) { v.classList.add('hidden'); });
    var el = $('#view-' + view); if (el) el.classList.remove('hidden');
    var t = TITLES[view] || ['', '']; $('#pageTitle').textContent = t[0]; $('#pageSub').textContent = t[1];
    if (window.innerWidth <= 1024) $('#sidebar').classList.remove('open');
    renderScopeBanner();
    if (view === 'dashboard') renderDashboard();
    else if (view === 'customers') renderCustomers();
    else if (view === 'recommend') renderRecommend();
    else if (view === 'sales') renderSales();
    else if (view === 'todos') renderTodos();
    else if (view === 'reports') renderReports();
    else if (view === 'today') renderToday();
    else if (view === 'import') renderImport();
    else if (view === 'admin') renderAdmin();
    // 推荐/工作台视图内部会用自己的数据刷新徽标，其它视图切过来时补刷一次
    if (view !== 'recommend' && view !== 'dashboard') loadRecBadge();
  }
  function tabFits(view) {
    var bar = $('#tabbar'); if (!bar) return true;
    var probe = document.createElement('span');
    probe.className = 'vtab';
    probe.style.visibility = 'hidden';
    probe.textContent = (TITLES[view] || [view])[0] + '×';
    bar.appendChild(probe);
    var fits = bar.scrollWidth <= bar.clientWidth + 2;
    probe.remove();
    return fits;
  }
  function renderTabbar() {
    var bar = $('#tabbar'); if (!bar) return null;
    bar.innerHTML = TABS.map(function (v) {
      var t = (TITLES[v] || [v])[0];
      return '<span class="vtab ' + (state.currentView === v ? 'on' : '') + '" onclick="App.nav(\'' + v + '\')">' + esc(t) +
        '<button class="x" title="关闭标签" onclick="event.stopPropagation();App.closeTab(\'' + v + '\')">×</button></span>';
    }).join('');
    return bar;
  }
  function closeTab(view) {
    var i = TABS.indexOf(view);
    if (i >= 0) TABS.splice(i, 1);
    var elv = $('#view-' + view); if (elv) elv.innerHTML = '';
    if (state.currentView === view) {
      var next = TABS[Math.max(0, i - 1)] || 'dashboard';
      state.currentView = null;
      nav(TABS.indexOf(next) >= 0 ? next : 'dashboard');
    } else renderTabbar();
  }

  /* ---------------- 实时刷新 ---------------- */
  var _verTimer = null, _lastVer = null, _refreshing = false, _dirty = false;

  function isBusyEditing() {
    if ($('#modalRoot').children.length) return true;
    var a = document.activeElement;
    if (!a || a === document.body) return false;
    var tag = (a.tagName || '').toLowerCase();
    if ((tag === 'input' || tag === 'textarea' || tag === 'select') && a.closest && a.closest('.view')) return true;
    if (a.isContentEditable) return true;
    return false;
  }

  var _soonTimer = null;
  function markDataChanged() {
    _dirty = true;
    if (_soonTimer) clearTimeout(_soonTimer);
    _soonTimer = setTimeout(function () {
      _soonTimer = null;
      refreshAll({ force: true }).then(function () { syncVersion(true); });
    }, 300);
  }

  async function refreshAll(opts) {
    opts = opts || {};
    if (_refreshing) { _dirty = true; return false; }
    if (!opts.force && opts.background && isBusyEditing()) { _dirty = true; return false; }
    var v = state.currentView;
    if (!v || v === 'import' || v === 'admin') { await loadSideStats(); return false; }
    if (!$('#view-detail').classList.contains('hidden') && state.currentId && v === 'detail') {
      try { await openCustomer(state.currentId); } catch (e) {}
      await loadSideStats(); _dirty = false; return true;
    }
    _refreshing = true;
    var y = window.scrollY, focusSel = null;
    try {
      await loadSideStats();
      if (v === 'customers') { if ($('#custTable')) await loadCustomers(true); }
      else if (v === 'recommend') { if ($('#view-recommend') && !$('#view-recommend').classList.contains('hidden')) await renderRecommend(true); }
      else if (v === 'dashboard') { if (!$('#view-dashboard').classList.contains('hidden')) await renderDashboard(true); }
      else if (v === 'reports') { if (!$('#view-reports').classList.contains('hidden')) await renderReports(true); }
      else if (v === 'today') { if (!$('#view-today').classList.contains('hidden')) await renderToday(true); }
      else if (v === 'todos') { if (!$('#view-todos').classList.contains('hidden')) await renderTodos(true); }
      else if (v === 'sales') { if (!$('#view-sales').classList.contains('hidden')) await renderSales(true); }
      loadTodoBadge();
      loadRecBadge();
    } catch (e) {}
    finally { _refreshing = false; _dirty = false; }
    window.scrollTo(0, y);
    return true;
  }

  async function syncVersion(store) {
    try {
      var r = await api('/api/version');
      if (store) _lastVer = r.v;
      return r.v === _lastVer;
    } catch (e) { return true; }
  }

  function startAutoRefresh() {
    if (_verTimer) clearInterval(_verTimer);
    syncVersion(true);
    _verTimer = setInterval(async function () {
      if (document.hidden || _refreshing) return;
      try {
        var same = await syncVersion(false);
        if (!same || _dirty) { await refreshAll({ background: true }); }
      } catch (e) {}
    }, 10000);
    // 切回页面/窗口聚焦时立即核对一次
    document.addEventListener('visibilitychange', function () { if (!document.hidden) refreshIfChanged(); });
    window.addEventListener('focus', function () { refreshIfChanged(); });
  }

  async function refreshIfChanged() {
    if (_refreshing) return;
    var same = await syncVersion(false);
    if (!same || _dirty) await refreshAll({ background: true });
  }

  async function loadTodoBadge() {
    var b = $('#todoBadge'); if (!b) return;
    try {
      var d = await api('/api/todos?scope=all&size=1');
      var n = d.due_count != null ? d.due_count : (d.today_count || 0);
      b.textContent = n > 99 ? '99+' : n;
      b.title = '到期未完结待办 ' + n + ' 条（今日 ' + (d.today_count || 0) + ' · 逾期 ' + (d.overdue_count || 0) + '）';
      b.classList.toggle('hidden', n === 0);
    } catch (e) { b.classList.add('hidden'); }
  }

  async function loadSideStats() {
    try {
      var d = await api('/api/reports');
      var a = $('#ssToday'), b = $('#ssMonth');
      if (a) a.textContent = d.today_contacted != null ? d.today_contacted : '-';
      if (b) b.textContent = d.month_contacted != null ? d.month_contacted : '-';
    } catch (e) {}
  }

  /* ---------------- 工作台 ---------------- */
  async function renderDashboard(silent) {
    loadSideStats();
    var el = $('#view-dashboard');
    silent = enterView(el, silent);
    el.dataset.rendered = '1';
    if (!silent) el.innerHTML = '<div class="empty">加载中…</div>';
    var d;
    try { d = await api('/api/dashboard'); } catch (e) { el.innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; return; }
    var avg = d.total_customers ? (d.total_communications / Math.max(1, d.total_customers - d.no_comm_customers)) : 0;
    var g = d.grade_distribution || {};
    var tot = (g.A || 0) + (g.B || 0) + (g.C || 0) + (g.D || 0);
    var pa = tot ? Math.round((g.A || 0) / tot * 100) : 0, pb = tot ? Math.round((g.B || 0) / tot * 100) : 0, pc = tot ? Math.round((g.C || 0) / tot * 100) : 0;
    var donut = 'background:conic-gradient(#e5484d 0 ' + pa + '%,#f79009 ' + pa + '% ' + (pa + pb) + '%,#2463eb ' + (pa + pb) + '% ' + (pa + pb + pc) + '%,#c7cfdb ' + (pa + pb + pc) + '% 100%)';
    var maxv = Math.max.apply(null, (d.trend || []).map(function (x) { return x.count; }).concat([1]));
    var bars = (d.trend || []).map(function (x) {
      var h = Math.max(6, Math.round(x.count / maxv * 140));
      return '<div class="bar"><span class="bar-val">' + x.count + '</span><i style="height:' + h + 'px"></i><em>' + esc(x.month.slice(5)) + '月</em></div>';
    }).join('') || '<div class="empty">暂无沟通数据</div>';
    var recRows = (d.recommend_top || []).map(function (r) {
      return '<tr><td class="cname">' + esc(short(r.customer_name, 22)) + '</td><td>' + fmt(r.province) + ' ' + fmt(r.city) + '</td><td>' + gp(r.grade) + '</td><td class="nowrap">' + fmt(r.last_communication_date) + '</td><td class="nowrap"><b style="color:#e5484d">' + (r.gap_days == null ? '—' : r.gap_days) + '</b> 天</td></tr>';
    }).join('') || '<tr><td colspan="5" class="empty">暂无推荐</td></tr>';
    var backupBanner = '';
    if (USER.role === 'admin') {
      try {
        var bk = await api('/api/admin/backups'); var latest = bk.latest;
        var stale = true, txt = '尚未创建备份';
        if (latest) { var ageH = (Date.now() / 1000 - latest.mtime) / 3600; stale = ageH > 24; txt = '最近备份 ' + new Date(latest.mtime * 1000).toLocaleString() + '（' + fmtSize(latest.size) + '）'; }
        backupBanner = '<div class="backup-banner ' + (stale ? 'warn' : 'ok') + '">💾 数据备份：' + txt + ' · 建议每日下载到本地保存 · <button class="link" onclick="App.nav(\'admin\');App.adminTab(\'backups\')">前往数据备份 →</button></div>';
      } catch (e) {}
    }
    setView(el, backupBanner +
      '<div class="kpis">' +
        kpi('#eaf0fe', '#2463eb', 'users', d.total_customers, '客户总数', '我的客户', '#12b76a') +
        kpi('#f1eefe', '#7a5af8', 'phone', d.total_communications, '沟通记录总数', '覆盖 ' + (d.total_customers - d.no_comm_customers) + ' 位客户', '#12b76a') +
        kpi('#fff4e5', '#f79009', 'calendar', d.recommend_count, '今日推荐待联系', '按推荐规则筛选', '#f79009') +
        kpi('#eafaf3', '#12b76a', 'chart', avg.toFixed(1), '平均沟通次数 / 客户', '有沟通客户维度', '#6b7787') +
      '</div>' +
      '<div class="grid2" style="margin-top:14px">' +
        '<div class="card"><div class="card-h"><b>沟通记录趋势</b><span class="sub">按沟通日期统计</span></div><div class="card-b"><div class="bars">' + bars + '</div></div></div>' +
        '<div class="card"><div class="card-h"><b>客户质量分级分布</b><span class="sub">共 ' + tot + ' 位客户</span></div><div class="card-b" style="display:flex;align-items:center;gap:24px;flex-wrap:wrap">' +
          '<div class="donut" style="' + donut + '"><div class="mid"><b>' + tot + '</b><span>客户总数</span></div></div>' +
          '<div class="legend">' + legendRow('#e5484d', 'A 级 · 高价值', g.A || 0) + legendRow('#f79009', 'B 级 · 意向客户', g.B || 0) + legendRow('#2463eb', 'C 级 · 普通待培育', g.C || 0) + legendRow('#c7cfdb', 'D 级 · 无效/暂停', g.D || 0) + '</div>' +
        '</div></div>' +
      '</div>' +
      '<div class="card" style="margin-top:14px"><div class="card-h"><b>今日推荐 TOP 5</b><span class="sub">规则：距最后沟通 ≥ ' + (d.rules.last_contact_days) + ' 天 · ' + (d.rules.include_grades || []).join('/') + ' 级 · 每日上限 ' + d.rules.daily_limit + '</span><button class="link" onclick="App.nav(\'recommend\')">查看全部 →</button></div>' +
        '<div class="card-b" style="padding:0"><div class="table-wrap"><table class="table"><thead><tr><th>客户名称</th><th>省市</th><th>分级</th><th>最近沟通</th><th>距今天数</th></tr></thead><tbody>' + recRows + '</tbody></table></div></div></div>', silent);
    setRecBadge(d.recommend_count || 0);
  }
  function setRecBadge(n, total) {
    var b = $('#recBadge'); if (!b) return;
    n = n || 0;
    b.textContent = n > 99 ? '99+' : n;
    b.title = '今日推荐 ' + n + ' 位' + (total != null ? '（候选 ' + total + ' 位）' : '');
    b.classList.toggle('hidden', n === 0);
  }
  async function loadRecBadge() {
    var b = $('#recBadge'); if (!b) return;
    try {
      var d = await api('/api/recommend');
      setRecBadge(d.count != null ? d.count : (d.items || []).length, d.total);
    } catch (e) {}
  }
  function kpi(bg, color, icon, val, label, delta, dcolor) {
    return '<div class="kpi"><div class="ico" style="background:' + bg + ';color:' + color + '">' + iconSvg(icon) + '</div>' +
      '<div><div class="v">' + esc(val) + '</div><div class="l">' + label + '</div><div class="d" style="color:' + dcolor + '">' + delta + '</div></div></div>';
  }
  function legendRow(c, label, n) { return '<div class="row"><span class="sw" style="background:' + c + '"></span>' + label + '<b>' + n + '</b></div>'; }
  function svgDonut(parts, total, centerLabel) {
    var C = 2 * Math.PI * 62, acc = 0;
    var arcs = parts.map(function (p2) {
      var len = total ? (p2.v / total) * C : 0;
      var dash = len + ' ' + (C - len);
      var off = -acc; acc += len;
      if (!p2.v) return '';
      return '<circle cx="80" cy="80" r="62" fill="none" stroke="' + p2.c + '" stroke-width="24" stroke-dasharray="' + dash + '" stroke-dashoffset="' + off + '"/>';
    }).join('');
    var labels = parts.filter(function (p2) { return p2.v > 0 && total > 0; }).map(function (p2) {
      var pct = p2.v / total * 100;
      return '<text x="' + p2.lx.toFixed(1) + '" y="' + p2.ly.toFixed(1) + '" text-anchor="middle" dominant-baseline="central" font-size="11" font-weight="700" fill="#fff">' + (pct >= 10 ? Math.round(pct) : Math.round(pct * 10) / 10) + '%</text>';
    }).join('');
    return '<svg class="donut-svg" viewBox="0 0 160 160" width="160" height="160" role="img" aria-label="客户分级占比">' +
      '<g transform="rotate(-90 80 80)">' + arcs + '</g>' + labels +
      '<text x="80" y="75" text-anchor="middle" font-size="22" font-weight="800" fill="#1f2937">' + total + '</text>' +
      '<text x="80" y="95" text-anchor="middle" font-size="11" fill="#8a94a6">' + esc(centerLabel) + '</text></svg>';
  }
  function iconSvg(name) {
    var p = {
      users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
      phone: '<path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3 19.5 19.5 0 0 1-6-6 19.8 19.8 0 0 1-3-8.6A2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1.9.3 1.8.6 2.6a2 2 0 0 1-.5 2.1L8.1 9.9a16 16 0 0 0 6 6l1.5-1.5a2 2 0 0 1 2.1-.5c.8.3 1.7.5 2.6.6a2 2 0 0 1 1.7 2z"/>',
      calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/><path d="m9 16 2 2 4-4"/>',
      chart: '<path d="M3 3v18h18"/><path d="m19 9-5 5-4-4-3 3"/>',
      check: '<path d="M20 6 9 17l-5-5"/>'
    };
    return '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' + (p[name] || '') + '</svg>';
  }

  /* ---------------- 列显示选项 ---------------- */
  var COLS = [
    { key: 'name', label: '客户联系人', def: true },
    { key: 'unit', label: '客户单位', def: true },
    { key: 'phone', label: '联系电话', def: true },
    { key: 'address', label: '地址', def: true },
    { key: 'comm', label: '沟通次数', def: true },
    { key: 'last', label: '最近沟通', def: true },
    { key: 'grade', label: '分级', def: true },
    { key: 'region', label: '省市', def: false },
    { key: 'data_source', label: '数据源', def: false },
    { key: 'other_info', label: '其他信息', def: false }
  ];
  function defaultCols() { var o = {}; COLS.forEach(function (c) { o[c.key] = c.def; }); return o; }
  function loadCols() {
    try { var raw = localStorage.getItem('crm_cols_v2'); if (raw) { var o = JSON.parse(raw), d = defaultCols(); COLS.forEach(function (c) { if (typeof o[c.key] === 'boolean') d[c.key] = o[c.key]; }); return d; } } catch (e) {}
    return defaultCols();
  }
  function saveCols() { try { localStorage.setItem('crm_cols_v2', JSON.stringify(state.cols)); } catch (e) {} }
  function colPanelHTML() {
    return '<span class="mini muted" style="margin-right:4px">显示列：</span>' + COLS.map(function (c) {
      return '<label class="colchk"><input type="checkbox" ' + (state.cols[c.key] ? 'checked' : '') + ' onchange="App.setCol(\'' + c.key + '\',this.checked)"> ' + c.label + '</label>';
    }).join('') + '<button class="btn soft sm" onclick="App.resetCols()" style="margin-left:auto">恢复默认显示</button>';
  }
  function colCell(key, r) {
    if (key === 'name') return '<button class="link cname-btn" onclick="App.toggleCustomer(\'' + r.customer_id + '\')">' + esc(short(r.customer_name, 20)) + '</button> ' + tagChips(r) + '<div class="mini muted">' + esc(r.customer_id) + '</div>';
    if (key === 'unit') return '<span class="cell-strong">' + esc(short(r.customer_unit || '—', 30)) + '</span>';
    if (key === 'phone') return '<span class="cell-strong">' + esc(r.phone_raw || '—') + '</span>';
    if (key === 'address') return '<span class="cell-strong" title="' + esc(r.address || '') + '">' + esc(short(r.address || '—', 34)) + '</span>';
    if (key === 'comm') return '<span class="pill cell-strong">' + r.communication_count + ' 次</span>';
    if (key === 'last') return '<span class="cell-strong nowrap">' + (r.last_communication_date ? esc(r.last_communication_date) : '<span class="date-missing">日期缺失</span>') + '</span>';
    if (key === 'grade') return gradeSelect(r);
    if (key === 'region') return '<span class="mini">' + esc((r.province || '—') + ' · ' + (r.city || '未填')) + '</span>';
    if (key === 'data_source') return '<span class="mini">' + esc(r.data_source || '—') + '</span>';
    if (key === 'other_info') return '<span class="mini" title="' + esc(r.other_info || '') + '">' + esc(short(r.other_info || '—', 30)) + '</span>';
    return '';
  }
  function toggleColPanel(panelId) { var p = $('#' + (panelId || 'colPanel')); if (p) p.classList.toggle('hidden'); }
  function setCol(k, v) { state.cols[k] = v; saveCols(); if ($('#recTable')) renderRecommendTable(); else loadCustomers(true); }
  function resetCols() { state.cols = defaultCols(); saveCols(); renderCustomers('force'); }

  /* ---------------- 客户列表 ---------------- */
  async function renderCustomers(silent) {
    var el = $('#view-customers');
    var force = silent === 'force';
    /* 已渲染过：只静默刷新表格，不重建工具栏、不闪“加载中” */
    if (!force && !silent && enterView(el)) { loadCustomers(true); return; }
    if (force) silent = false;
    el.dataset.rendered = '1';
    if (!silent && !force) el.innerHTML = '<div class="empty">加载中…</div>';
    if (!state.cols) state.cols = loadCols();
    if (!state.meta) { try { state.meta = await api('/api/customers/meta'); } catch (e) { state.meta = { provinces: [], cities: [], sources: [], grades: {} }; } }
    var m = state.meta, f = state.filters;
    var provOpts = '<option value="">全部省份</option>' + m.provinces.map(function (p) { return '<option ' + (f.province === p ? 'selected' : '') + '>' + esc(p) + '</option>'; }).join('');
    var cityOpts = '<option value="">全部城市</option>' + m.cities.map(function (p) { return '<option ' + (f.city === p ? 'selected' : '') + '>' + esc(p) + '</option>'; }).join('');
    var srcOpts = '<option value="">全部来源</option>' + m.sources.map(function (p) { return '<option ' + (f.source === p ? 'selected' : '') + '>' + esc(p) + '</option>'; }).join('');
    var dsOpts = '<option value="">全部数据源</option>' + (m.data_sources || []).map(function (p) { return '<option ' + (f.data_source === p ? 'selected' : '') + '>' + esc(p) + '</option>'; }).join('');
    var gradeChips = ['A', 'B', 'C', 'D'].map(function (g) { return '<span class="chip ' + (f.grades.indexOf(g) >= 0 ? 'on' : '') + '" data-grade="' + g + '" onclick="App.toggleGrade(\'' + g + '\',this)">' + g + ' 级</span>'; }).join('');

    setView(el,
      '<div class="toolbar">' +
        '<div class="searchbox"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>' +
        '<input id="custSearch" autocomplete="off" autocorrect="off" spellcheck="false" placeholder="全库关键词模糊搜索：联系人 / 客户单位 / 数据源 / 地址 / 电话 / 沟通内容" value="' + esc(f.keyword) + '"></div>' +
        '<button class="btn" onclick="App.newCustomer()">＋ 新增客户</button>' +
        '<button class="btn ghost" onclick="App.nav(\'import\')">导入</button>' +
        '<button class="btn ghost" onclick="App.nav(\'import\')">导出</button>' +
        '<button class="btn ghost" onclick="App.exportComms()">导出沟通记录</button>' +
        '<button class="btn ghost" onclick="App.toggleColPanel()">⚙ 显示选项</button>' +
      '</div>' +
      '<div class="col-panel hidden" id="colPanel">' + colPanelHTML() + '</div>' +
      '<div class="filterbar">' +
        '<div class="fld"><label>省份</label><select id="fProvince" onchange="App.applyFilters()">' + provOpts + '</select></div>' +
        '<div class="fld"><label>城市</label><select id="fCity" onchange="App.applyFilters()">' + cityOpts + '</select></div>' +
        '<div class="fld"><label>沟通日期</label><div style="display:flex;align-items:center;gap:6px"><input type="date" id="fFrom" value="' + esc(f.date_from) + '" onchange="App.applyFilters()"><span class="muted mini">至</span><input type="date" id="fTo" value="' + esc(f.date_to) + '" onchange="App.applyFilters()"></div></div>' +
        '<div class="fld"><label>沟通次数</label><div style="display:flex;align-items:center;gap:6px"><input type="number" id="fMin" value="' + esc(f.comm_min) + '" style="min-width:56px" onchange="App.applyFilters()"><span class="muted mini">~</span><input type="number" id="fMax" value="' + esc(f.comm_max) + '" style="min-width:56px" onchange="App.applyFilters()"></div></div>' +
        '<div class="fld"><label>客户质量分级</label><div class="chips">' + gradeChips + '</div></div>' +
        '<div class="fld"><label>来源</label><select id="fSource" onchange="App.applyFilters()">' + srcOpts + '</select></div>' +
        '<div class="fld"><label>数据源</label><select id="fDataSource" onchange="App.applyFilters()">' + dsOpts + '</select></div>' +
        '<div class="fld"><label>排序</label><select id="fSort" onchange="App.applyFilters()"><option value="grade" ' + (f.sort === 'grade' ? 'selected' : '') + '>分级优先</option><option value="days" ' + (f.sort === 'days' ? 'selected' : '') + '>最近沟通</option><option value="comm" ' + (f.sort === 'comm' ? 'selected' : '') + '>沟通次数</option><option value="name" ' + (f.sort === 'name' ? 'selected' : '') + '>名称</option></select></div>' +
        '<button class="btn" onclick="App.applyFilters()">查询</button>' +
        '<button class="btn ghost" onclick="App.resetFilters()">重置</button>' +
      '</div>' +
      '<div class="result-meta" id="custMeta"></div>' +
      '<div class="card"><div class="card-b" style="padding:0" id="custTable"><div class="empty">加载中…</div></div><div class="pager" id="custPager"></div></div>', silent);
    if (f.keyword && !silent) $('#custSearch').value = f.keyword;
    $('#custSearch').addEventListener('keydown', function (e) { if (e.key === 'Enter') { state.filters.keyword = this.value.trim(); state.page = 1; loadCustomers(true); } });
    loadCustomers(force ? true : silent);
  }

  function buildFilterQuery() { return qs(Object.assign({}, state.filters, { page: state.page, size: state.size })); }

  function buildCustomerRows(items, prefix, startIdx) {
    prefix = prefix || 'customers';
    startIdx = startIdx || 0;
    var visible = COLS.filter(function (c) { return state.cols[c.key]; });
    var colCount = visible.length + 2;
    var rows = items.map(function (r, idx) {
      var alt = (idx % 2 === 1) ? ' alt' : '';
      var tds = '<td class="idx">' + (startIdx + idx + 1) + '</td>' + visible.map(function (c) { return '<td>' + colCell(c.key, r) + '</td>'; }).join('');
      return '<tr class="cust-row' + alt + '" id="crow-' + prefix + '-' + r.customer_id + '" onclick="App.rowToggle(\'' + r.customer_id + '\', event, \'' + prefix + '\')">' + tds +
        '<td><span class="row-toggle-tip">点击行展开 ▾</span></td></tr>' +
        '<tr class="cust-detail hidden' + alt + '" id="cdetail-' + prefix + '-' + r.customer_id + '"><td colspan="' + colCount + '"><div class="cust-panel" id="cpanel-' + prefix + '-' + r.customer_id + '"><div class="empty">加载中…</div></div></td></tr>';
    }).join('');
    var ths = '<th class="idx">序号</th>' + visible.map(function (c) { return '<th>' + c.label + '</th>'; }).join('') + '<th>操作</th>';
    return { ths: ths, rows: rows, colCount: colCount };
  }

  async function loadCustomers(silent) {
    var tbl = $('#custTable'); if (!tbl) return;
    if (!silent) tbl.innerHTML = '<div class="empty">加载中…</div>';
    var d;
    try { d = await api('/api/customers?' + buildFilterQuery()); } catch (e) { tbl.innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; return; }
    state.total = d.total;
    $('#custMeta').innerHTML = '<b style="color:#28374a">共 ' + d.total + ' 位客户</b><span>· 第 ' + d.page + ' 页 · 每页 ' + d.size + ' 条 · 按' + ({ grade: '客户分级', days: '最近沟通', comm: '沟通次数', name: '名称' }[state.filters.sort] || '分级') + '排序</span>';
    if (!d.items.length) {
      var emptyHtml = '<div class="empty">没有符合条件的客户</div>';
      if (silent && tbl.querySelector('table')) tbl.innerHTML = emptyHtml; else tbl.innerHTML = emptyHtml;
      $('#custPager').innerHTML = ''; return;
    }
    var t = buildCustomerRows(d.items, 'customers', (d.page - 1) * d.size);
    var fullHtml = '<div class="table-wrap"><table class="table"><thead><tr>' + t.ths + '</tr></thead><tbody>' + t.rows + '</tbody></table></div>';
    if (silent && tbl.querySelector('table')) patchTable(tbl, fullHtml); else tbl.innerHTML = fullHtml;
    renderPager(d.total, d.page, d.size);
  }

  function renderPager(total, page, size) {
    var pages = Math.max(1, Math.ceil(total / size));
    var html = '<span class="mini muted">显示 ' + ((page - 1) * size + 1) + ' – ' + Math.min(page * size, total) + ' 条，共 ' + total + ' 条</span><div class="pages">';
    html += '<button class="pg" onclick="App.gotoPage(' + Math.max(1, page - 1) + ')">上一页</button>';
    var start = Math.max(1, page - 2), end = Math.min(pages, start + 4);
    if (start > 1) html += '<button class="pg" onclick="App.gotoPage(1)">1</button>' + (start > 2 ? '<span class="muted mini">…</span>' : '');
    for (var i = start; i <= end; i++) html += '<button class="pg ' + (i === page ? 'on' : '') + '" onclick="App.gotoPage(' + i + ')">' + i + '</button>';
    if (end < pages) html += (end < pages - 1 ? '<span class="muted mini">…</span>' : '') + '<button class="pg" onclick="App.gotoPage(' + pages + ')">' + pages + '</button>';
    html += '<button class="pg" onclick="App.gotoPage(' + Math.min(pages, page + 1) + ')">下一页</button></div>';
    $('#custPager').innerHTML = html;
  }

  function applyFilters() {
    var f = state.filters;
    f.province = ($('#fProvince') || {}).value || '';
    f.city = ($('#fCity') || {}).value || '';
    f.source = ($('#fSource') || {}).value || '';
    f.data_source = ($('#fDataSource') || {}).value || '';
    f.date_from = ($('#fFrom') || {}).value || '';
    f.date_to = ($('#fTo') || {}).value || '';
    f.comm_min = ($('#fMin') || {}).value || '';
    f.comm_max = ($('#fMax') || {}).value || '';
    f.sort = ($('#fSort') || {}).value || 'grade';
    f.keyword = ($('#custSearch') || {}).value || '';
    state.page = 1; loadCustomers(true);
  }
  function resetFilters() {
    state.filters = { keyword: '', province: '', city: '', source: '', data_source: '', grades: [], date_from: '', date_to: '', comm_min: '', comm_max: '', sort: 'grade' };
    state.page = 1; renderCustomers('force');
  }
  function toggleGrade(g, el) {
    var arr = state.filters.grades, i = arr.indexOf(g);
    if (i >= 0) arr.splice(i, 1); else arr.push(g);
    el.classList.toggle('on'); state.page = 1; loadCustomers(true);
  }
  function gotoPage(p) { state.page = p; loadCustomers(true); }
  function globalSearch(e) { e.preventDefault(); state.filters.keyword = $('#globalSearch').value.trim(); state.page = 1; nav('customers'); }

  /* ---------------- 客户详情 ---------------- */
  async function openCustomer(id, autoAdd) {
    /* 同一个客户的详情重复打开时：就地静默刷新，不显示占位、不重置滚动位置 */
    var same = (state.currentId === id) && !$('#view-detail').classList.contains('hidden');
    var keepY = window.scrollY;
    state.currentId = id;
    setHash('/detail/' + encodeURIComponent(id));
    $$('.nav-item[data-view]').forEach(function (b) { b.classList.remove('active'); });
    $$('.view').forEach(function (v) { v.classList.add('hidden'); });
    $('#view-detail').classList.remove('hidden');
    $('#pageTitle').textContent = TITLES.detail[0]; $('#pageSub').textContent = TITLES.detail[1];
    var el = $('#view-detail');
    if (!same) { el.innerHTML = '<div class="empty">加载中…</div>'; window.scrollTo(0, 0); }
    var d;
    try { d = await api('/api/customers/' + encodeURIComponent(id)); } catch (e) { el.innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; return; }
    var c = d.customer, comms = d.communications || [];
    state.currentCustomer = c; window.__curComms = comms;
    var pc = (c.province || '') + ' ' + (c.city || '');
    var tags = '<span class="pill">' + esc(c.customer_source_type || '—') + '</span> <span class="pill">' + esc(short(c.instrument_models, 16) || '—') + '</span> <span class="pill">负责人：' + esc(c.owner_name || '—') + '</span>';
    var tl = comms.map(function (m) {
      var ga = m.grade_after ? gp(m.grade_after) : '';
      var missing = m.communication_date ? '' : '<span class="date-missing">· 日期缺失（可补录）</span>';
      var atts = (m.attachments || []).map(function (a) { return '<a class="att-chip" href="/api/attachments/' + a.attachment_id + '">📎 ' + esc(short(a.filename, 20)) + '</a><button class="att-del" title="删除" onclick="App.deleteAttach(' + a.attachment_id + ')">×</button>'; }).join('');
      return '<div class="tl-item"><div class="tl-top"><span class="tl-round editable" title="点击修改轮次" onclick="App.editRound(\'' + m.communication_id + '\', this)">第 ' + m.round_number + ' 轮</span><span class="tl-date">' + (m.communication_date ? esc(m.communication_date) : '日期缺失') + missing + '</span>' + ga +
        '<span style="margin-left:auto;display:flex;gap:5px"><button class="btn ghost sm" onclick="App.uploadAttach(\'' + m.communication_id + '\')">附件</button><button class="btn ghost sm" onclick="App.editComm(\'' + m.communication_id + '\')">编辑</button><button class="btn danger sm" onclick="App.deleteComm(\'' + m.communication_id + '\')">删除</button></span></div>' +
        '<div class="tl-body">' + esc(m.content || '（空）') + '<div class="mini muted" style="margin-top:4px">通话结果：<span class="editable cr-edit" title="点击修改通话结果" onclick="App.editContactResult(\'' + m.communication_id + '\', this)">' + esc(m.contact_result || '未填写') + '</span>' + (m.next_follow_up_date ? ' · 下次跟进：' + esc(m.next_follow_up_date) : '') + '</div>' + (atts ? '<div class="att-list">' + atts + '</div>' : '') + '</div></div>';
    }).join('') || '<div class="empty">暂无沟通记录</div>';
    var gap = '—';
    if (c.last_communication_date) { var dd = (new Date(c.last_communication_date) - new Date(new Date().toISOString().slice(0, 10))) / 86400000; gap = Math.round(-dd); }

    el.innerHTML =
      '<div class="detail-head">' +
        '<div class="dh-ava">' + esc((c.customer_name || '客').slice(0, 1)) + '</div>' +
        '<div class="dh-main"><b>' + esc(short(c.customer_name, 26)) + '</b> ' + gp(c.grade) + '<div class="dh-id">' + esc(c.customer_id) + ' · ' + esc(pc) + ' &nbsp; ' + tags + '</div></div>' +
        '<div class="dh-stats"><div class="s"><b>' + c.communication_count + '</b><span>沟通次数</span></div><div class="s"><b>' + (c.last_communication_date ? esc(c.last_communication_date) : '—') + '</b><span>最近沟通</span></div><div class="s"><b>' + gap + '</b><span>距今天数</span></div></div>' +
        '<div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn ghost" onclick="App.exportCustomerComms(\'' + c.customer_id + '\')">导出沟通</button><button class="btn ghost" onclick="App.editCustomer(\'' + c.customer_id + '\')">编辑资料</button><button class="btn" onclick="App.openAddComm(\'' + c.customer_id + '\')">＋ 新增沟通记录</button></div>' +
      '</div>' +
      '<div style="margin-bottom:12px"><button class="link" onclick="App.nav(\'customers\')">← 返回客户列表</button></div>' +
      '<div class="cols">' +
        '<div class="card"><div class="card-h"><b>客户画像</b><span class="sub">基础档案</span></div><div class="card-b" style="padding-top:6px">' +
          kv('省份 / 城市', pc) + kv('详细地址', c.address) + kv('联系人', c.contact_name) + kv('联系电话', c.phone_raw) +
          kv('仪器型号', c.instrument_models) + kv('产品族', c.product_families) + kv('服务工程师', c.engineer) + kv('来源表', c.source_types) +
        '</div></div>' +
        '<div class="card"><div class="card-h"><b>沟通记录</b><span class="sub">共 ' + comms.length + ' 轮 · 按轮次排列</span></div><div class="card-b"><div class="tl">' + tl + '</div></div></div>' +
      '</div>';
    if (same) window.scrollTo(0, keepY);
    if (autoAdd) openAddComm(c.customer_id);
  }
  function kv(k, v) { return '<div class="kv"><div class="k">' + k + '</div><div class="v">' + fmt(v) + '</div></div>'; }

  /* ---------------- 弹窗：客户 / 沟通 ---------------- */
  function customerForm(c) {
    c = c || {};
    var opt = function (v, label, cur) { return '<option value="' + v + '" ' + ((cur || '') === v ? 'selected' : '') + '>' + label + '</option>'; };
    return '<div class="mfld"><label>客户名称(联系人) *</label><input name="customer_name" value="' + esc(c.customer_name || '') + '"></div>' +
      '<div class="mfld"><label>客户单位</label><input name="customer_unit" value="' + esc(c.customer_unit || '') + '"></div>' +
      '<div class="mfld"><label>数据源</label><input name="data_source" value="' + esc(c.data_source || '') + '"></div>' +
      '<div class="mfld"><label>客户分级</label><select name="grade">' + opt('A', 'A 级 · 高价值', c.grade) + opt('B', 'B 级 · 意向', c.grade) + opt('C', 'C 级 · 普通', c.grade) + opt('D', 'D 级 · 无效/暂停', c.grade) + '</select></div>' +
      '<div class="mfld"><label>省份</label><input name="province" value="' + esc(c.province || '') + '"></div>' +
      '<div class="mfld"><label>城市</label><input name="city" value="' + esc(c.city || '') + '"></div>' +
      '<div class="mfld full"><label>详细地址</label><input name="address" value="' + esc(c.address || '') + '"></div>' +
      '<div class="mfld"><label>联系人</label><input name="contact_name" value="' + esc(c.contact_name || '') + '"></div>' +
      '<div class="mfld"><label>联系电话</label><input name="phone_raw" value="' + esc(c.phone_raw || '') + '"></div>' +
      '<div class="mfld"><label>仪器型号</label><input name="instrument_models" value="' + esc(c.instrument_models || '') + '"></div>' +
      '<div class="mfld"><label>产品族/品名</label><input name="product_families" value="' + esc(c.product_families || '') + '"></div>' +
      '<div class="mfld full"><label>客户其他信息</label><textarea name="other_info" style="min-height:56px">' + esc(c.other_info || '') + '</textarea></div>';
  }
  function newCustomer() {
    openModal('<div class="modal-h"><div><b>新增客户</b><div class="sub">手动创建客户档案</div></div><button class="btn ghost sm" onclick="App.closeModal()">✕</button></div>' +
      '<form onsubmit="App.saveCustomer(event,\'\')"><div class="modal-b">' + customerForm({}) + '</div>' +
      '<div class="modal-f"><button type="button" class="btn ghost" onclick="App.closeModal()">取消</button><button class="btn" type="submit">保存</button></div></form>');
  }
  async function editCustomer(id) {
    var d;
    try { d = await api('/api/customers/' + encodeURIComponent(id)); } catch (e) { return toast(e.message, 'err'); }
    openModal('<div class="modal-h"><div><b>编辑客户</b><div class="sub">' + esc(d.customer.customer_id) + '</div></div><button class="btn ghost sm" onclick="App.closeModal()">✕</button></div>' +
      '<form onsubmit="App.saveCustomer(event,\'' + id + '\')"><div class="modal-b">' + customerForm(d.customer) + '</div>' +
      '<div class="modal-f"><button type="button" class="btn ghost" onclick="App.closeModal()">取消</button><button class="btn" type="submit">保存</button></div></form>');
  }
  function readForm(f, keys) {
    var data = {};
    keys.forEach(function (k) {
      var el = f.querySelector('[name="' + k + '"]') || f.querySelector('[data-f="' + k + '"]') || f[k];
      if (el && el.value !== undefined) data[k] = el.value;
    });
    return data;
  }
  async function saveCustomer(e, id) {
    e.preventDefault();
    var f = e.target;
    var data = readForm(f, ['customer_name', 'customer_unit', 'data_source', 'grade', 'province', 'city', 'address', 'contact_name', 'phone_raw', 'instrument_models', 'product_families', 'other_info']);
    if (!data.customer_name || !String(data.customer_name).trim()) { toast('客户名称必填', 'err'); return; }
    try {
      if (id) await api('/api/customers/' + encodeURIComponent(id), { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
      else await api('/api/customers', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
      closeModal(); toast('已保存');
      if (id) {
        state.meta = null;
        await refreshCustomerInPlace(id);
      } else { state.meta = null; nav('customers'); }
    } catch (ex) { toast(ex.message, 'err'); }
  }
  async function deleteCustomer(id) {
    if (!confirm('确定删除该客户吗？删除后可在管理端恢复（软删除）。')) return;
    try { await api('/api/customers/' + encodeURIComponent(id), { method: 'DELETE' }); toast('已删除'); state.meta = null; var onRec = !$('#view-recommend').classList.contains('hidden'); nav(onRec ? 'recommend' : 'customers'); }
    catch (e) { toast(e.message, 'err'); }
  }

  /* ---------------- 列表内展开：客户信息 + 沟通记录 ---------------- */
  function kvrow(k, v, cls) { return '<div class="kv ' + (cls || '') + '"><div class="k">' + k + '</div><div class="v">' + fmt(v) + '</div></div>'; }
  function kvEdit(field, label, value, cls) { return '<div class="kv ' + (cls || '') + '"><div class="k">' + label + '</div><div class="v"><span class="editable" title="点击修改" onclick="App.editField(\'' + field + '\', this)">' + fmt(value) + '</span></div></div>'; }
  function attChips(m) {
    var atts = (m.attachments || []).map(function (a) { return '<a class="att-chip" href="/api/attachments/' + a.attachment_id + '">📎 ' + esc(short(a.filename, 18)) + '</a><button class="att-del" title="删除" onclick="App.deleteAttach(' + a.attachment_id + ')">×</button>'; }).join('');
    return atts ? '<div class="att-list">' + atts + '</div>' : '';
  }
  function customerPanelHTML(c, comms) {
    var tl = (comms || []).map(function (m) {
      var ga = m.grade_after ? gp(m.grade_after) : '';
      var miss = m.communication_date ? '' : '<span class="date-missing"> · 日期缺失（可补录）</span>';
      return '<div class="tl-item"><div class="tl-top"><span class="tl-round editable" title="点击修改轮次" onclick="App.editRound(\'' + m.communication_id + '\', this)">第 ' + m.round_number + ' 轮</span>' +
        '<span class="tl-date"><span class="editable" title="点击修改日期" onclick="App.editCommDate(\'' + m.communication_id + '\', this)">' + (m.communication_date ? esc(m.communication_date) : '日期缺失') + '</span>' + miss + '</span>' + ga +
        '<span style="margin-left:auto;display:flex;gap:5px"><button class="btn ghost sm" onclick="App.uploadAttach(\'' + m.communication_id + '\')">附件</button>' +
        '<button class="btn danger sm" onclick="App.deleteComm(\'' + m.communication_id + '\')">删除</button></span></div>' +
        '<div class="tl-body"><div class="editable-comm" title="点击修改内容" onclick="App.editCommInline(\'' + m.communication_id + '\', this)">' + esc(m.content || '（空）') + '</div>' + '<div class="mini muted" style="margin-top:4px">通话结果：<span class="editable cr-edit" title="点击修改通话结果" onclick="App.editContactResult(\'' + m.communication_id + '\', this)">' + esc(m.contact_result || '未填写') + '</span>' + (m.next_follow_up_date ? ' · 下次跟进：' + esc(m.next_follow_up_date) : '') + '</div>' + attChips(m) + '</div></div>';
    }).join('') || '<div class="empty">暂无沟通记录</div>';
    return '<div class="cust-panel-head"><div><b>' + esc(c.customer_name) + '</b> ' + gradeSelect(c) + ' ' + tagChips(c) + '</div>' +
      '<div class="rowact"><button class="btn ghost sm" onclick="App.editTags(\'' + c.customer_id + '\')">标签</button>' +
      '<button class="btn ghost sm" onclick="App.copyCustomer(\'' + c.customer_id + '\')">复制</button>' +
      '<button class="btn ghost sm" onclick="App.editCustomer(\'' + c.customer_id + '\')">编辑资料</button>' +
      '<button class="btn ghost sm" onclick="App.exportCustomerComms(\'' + c.customer_id + '\')">导出沟通</button>' +
      '<button class="btn sm" onclick="App.openAddComm(\'' + c.customer_id + '\')">＋ 新增沟通</button>' +
      '<button class="btn danger sm" onclick="App.deleteCustomer(\'' + c.customer_id + '\')">删除</button></div></div>' +
      '<div class="pgrid">' +
      kvEdit('customer_unit', '客户单位', c.customer_unit, 'primary') +
      kvEdit('phone_raw', '联系电话', c.phone_raw, 'primary') +
      kvEdit('address', '地址', c.address, 'primary') +
      kvrow('沟通次数', c.communication_count, 'primary') + kvrow('最近沟通', c.last_communication_date, 'primary') +
      kvEdit('province', '省份', c.province) + kvEdit('city', '城市', c.city) +
      kvEdit('instrument_models', '仪器型号', c.instrument_models) + kvEdit('product_families', '产品族', c.product_families) +
      kvEdit('engineer', '服务工程师', c.engineer) + kvEdit('data_source', '数据源', c.data_source) +
      kvEdit('other_info', '客户其他信息', c.other_info, 'full') + '</div>' +
      '<div class="panel-tl"><b>沟通记录（' + (comms || []).length + ' 轮）</b><div class="tl">' + tl + '</div></div>';
  }
  function tagChips(c) {
    var ts = c.tags || [];
    if (!ts.length) return '';
    return ts.map(function (t) { return '<span class="tag-chip">' + esc(t.name) + '</span>'; }).join('');
  }
  async function editTags(cid) {
    var all, cur;
    try {
      all = (await api('/api/tags')).items;
      var d = await api('/api/customers/' + encodeURIComponent(cid));
      cur = (d.customer.tags || []).map(function (t) { return t.tag_id; });
    } catch (e) { return toast(e.message, 'err'); }
    var html = all.map(function (t) {
      return '<span class="tag-chip tag-pick ' + (cur.indexOf(t.tag_id) >= 0 ? 'on' : '') + '" data-tid="' + t.tag_id + '" onclick="this.classList.toggle(\'on\')">' + esc(t.name) + '</span>';
    }).join('') || '<span class="mini muted">暂无备选标签，请到管理员中心添加</span>';
    openModal('<div class="modal-h"><div><b>设置客户标签</b><div class="sub">点击切换选中状态</div></div><button class="btn ghost sm" onclick="App.closeModal()">✕</button></div>' +
      '<div class="modal-b"><div class="mfld full"><label>可选标签</label><div class="tagrow">' + html + '</div></div></div>' +
      '<div class="modal-f"><button class="btn ghost" onclick="App.closeModal()">取消</button><button class="btn" onclick="App.saveTags(\'' + cid + '\')">保存标签</button></div>');
  }
  async function saveTags(cid) {
    var ids = $$('#modalRoot .tag-pick.on').map(function (x) { return Number(x.dataset.tid); });
    try { await api('/api/customers/' + encodeURIComponent(cid) + '/tags', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ tag_ids: ids }) }); closeModal(); toast('标签已保存'); refreshCustomerInPlace(cid); }
    catch (e) { toast(e.message, 'err'); }
  }
  async function copyCustomer(cid) {
    var d;
    try { d = await api('/api/customers/' + encodeURIComponent(cid)); } catch (e) { return toast(e.message, 'err'); }
    var c = d.customer;
    openModal('<div class="modal-h"><div><b>复制并新建客户</b><div class="sub">已按「' + esc(c.customer_name) + '」预填，请修改后保存</div></div><button class="btn ghost sm" onclick="App.closeModal()">✕</button></div>' +
      '<form onsubmit="App.saveCustomer(event,\'\')"><div class="modal-b">' + customerForm(c) + '</div>' +
      '<div class="modal-f"><button type="button" class="btn ghost" onclick="App.closeModal()">取消</button><button class="btn" type="submit">保存为新客户</button></div></form>');
  }
  function editField(field, el) {
    if (!state.currentCustomer) return;
    var cid = state.currentCustomer.customer_id;
    var old = (el.textContent === '—') ? '' : el.textContent;
    var inp = document.createElement('input'); inp.type = 'text'; inp.value = old; inp.className = 'inline-input';
    el.replaceWith(inp); inp.focus(); inp.select();
    var done = false;
    function finish(cancel) {
      if (done) return; done = true;
      var val = inp.value.trim();
      if (cancel || val === old) { refreshCustomerInPlace(cid); return; }
      var data = {}; data[field] = val;
      api('/api/customers/' + encodeURIComponent(cid), { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) })
        .then(function () { toast('已保存'); state.meta = null; refreshCustomerInPlace(cid); })
        .catch(function (e) { toast(e.message, 'err'); refreshCustomerInPlace(cid); });
    }
    inp.addEventListener('blur', function () { finish(false); });
    inp.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); inp.blur(); } else if (e.key === 'Escape') { finish(true); } });
  }
  function editCommInline(cid, el) {
    var old = el.textContent;
    var ta = document.createElement('textarea'); ta.className = 'inline-textarea'; ta.value = old;
    el.replaceWith(ta); ta.focus(); ta.select();
    var done = false;
    function finish(cancel) {
      if (done) return; done = true;
      var val = ta.value.trim();
      if (cancel || val === old.trim()) { refreshAfterCommChange(); return; }
      if (!val) { toast('沟通内容不能为空', 'err'); refreshAfterCommChange(); return; }
      api('/api/communications/' + encodeURIComponent(cid), { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ content: val }) })
        .then(function () { toast('已保存'); refreshAfterCommChange(); })
        .catch(function (e) { toast(e.message, 'err'); refreshAfterCommChange(); });
    }
    ta.addEventListener('blur', function () { finish(false); });
    ta.addEventListener('keydown', function (e) { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); ta.blur(); } else if (e.key === 'Escape') { finish(true); } });
  }
  function editCommDate(cid, el) {
    var cur = (el.textContent.indexOf('日期缺失') >= 0) ? '' : el.textContent.trim();
    var inp = document.createElement('input'); inp.type = 'date'; inp.value = cur; inp.className = 'inline-input';
    el.replaceWith(inp); inp.focus();
    var done = false;
    function finish(cancel) {
      if (done) return; done = true;
      if (cancel || inp.value === cur) { refreshAfterCommChange(); return; }
      api('/api/communications/' + encodeURIComponent(cid), { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ communication_date: inp.value }) })
        .then(function () { toast('已保存日期'); refreshAfterCommChange(); })
        .catch(function (e) { toast(e.message, 'err'); refreshAfterCommChange(); });
    }
    inp.addEventListener('blur', function () { finish(false); });
    inp.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); inp.blur(); } else if (e.key === 'Escape') { finish(true); } });
  }
  function editRound(cid, el) {
    var cur = (el.textContent.match(/\d+/) || [])[0] || '1';
    var inp = document.createElement('input'); inp.type = 'number'; inp.min = '1'; inp.step = '1';
    inp.value = cur; inp.className = 'inline-input'; inp.style.width = '78px';
    el.replaceWith(inp); inp.focus(); inp.select();
    var done = false;
    function finish(cancel) {
      if (done) return; done = true;
      var v = parseInt(inp.value, 10);
      if (cancel || !v || String(v) === String(cur)) { refreshAfterCommChange(); return; }
      api('/api/communications/' + encodeURIComponent(cid), { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ round_number: v }) })
        .then(function () { toast('轮次已改为第 ' + v + ' 轮'); refreshAfterCommChange(); })
        .catch(function (e) { toast(e.message, 'err'); refreshAfterCommChange(); });
    }
    inp.addEventListener('blur', function () { finish(false); });
    inp.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); inp.blur(); } else if (e.key === 'Escape') { finish(true); } });
  }
  var CONTACT_RESULTS = ['接通', '未接听', '挂断', '微信沟通'];
  function editContactResult(cid, el) {
    var cur = el.textContent.trim(); if (cur === '未填写') cur = '';
    if (cur === '接通 · 有效沟通') cur = '接通'; // 兼容旧值
    var sel = document.createElement('select'); sel.className = 'inline-select';
    var list = [''].concat(CONTACT_RESULTS);
    if (cur && list.indexOf(cur) < 0) list.push(cur);
    list.forEach(function (v) {
      var o = document.createElement('option'); o.value = v; o.textContent = v || '未选择'; if (v === cur) o.selected = true; sel.appendChild(o);
    });
    el.replaceWith(sel); sel.focus();
    var done = false;
    function finish() {
      if (done) return; done = true;
      var v = sel.value;
      if (v === cur) { refreshAfterCommChange(); return; }
      api('/api/communications/' + encodeURIComponent(cid), { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ contact_result: v }) })
        .then(function () { toast(v ? '通话结果已更新' : '已清空通话结果'); refreshAfterCommChange(); })
        .catch(function (e) { toast(e.message, 'err'); refreshAfterCommChange(); });
    }
    sel.addEventListener('change', finish);
    sel.addEventListener('blur', function () { setTimeout(finish, 0); });
    sel.addEventListener('keydown', function (e) { if (e.key === 'Escape') { done = true; refreshAfterCommChange(); } });
  }
  function saveGrade(id, sel) {
    var g = sel.value;
    api('/api/customers/' + encodeURIComponent(id), { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ grade: g }) })
      .then(function () { toast('分级已更新为 ' + g + ' 级'); state.meta = null; refreshAfterGrade(id); })
      .catch(function (e) { toast(e.message, 'err'); refreshAfterGrade(id); });
  }
  function editGrade(id, el, cur) {
    var sel = document.createElement('select'); sel.className = 'grade-select';
    ['A', 'B', 'C', 'D'].forEach(function (gg) { var o = document.createElement('option'); o.value = gg; o.textContent = gg + ' 级'; if (gg === cur) o.selected = true; sel.appendChild(o); });
    el.replaceWith(sel); sel.focus();
    var done = false;
    function finish() {
      if (done) return; done = true;
      var gg = sel.value;
      if (gg === cur) { refreshAfterGrade(id); return; }
      api('/api/customers/' + encodeURIComponent(id), { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ grade: gg }) })
        .then(function () { toast('分级已更新为 ' + gg + ' 级'); state.meta = null; refreshAfterGrade(id); })
        .catch(function (e) { toast(e.message, 'err'); refreshAfterGrade(id); });
    }
    sel.addEventListener('change', finish);
    sel.addEventListener('blur', function () { setTimeout(finish, 0); });
    sel.addEventListener('keydown', function (e) { if (e.key === 'Escape') { done = true; refreshAfterGrade(id); } });
  }
  function refreshAfterGrade(id) {
    if (id) return refreshCustomerInPlace(id);
    if ($('#recTable')) renderRecommend();
    else if ($('#custTable')) loadCustomers();
    else reloadCurrent();
  }
  function rowToggle(id, ev, prefix) {
    var t = ev && ev.target;
    if (t && t.closest && t.closest('button,a,input,select,textarea,.editable,.gpill-select')) return;
    toggleCustomer(id, prefix);
  }
  async function toggleCustomer(id, prefix) {
    prefix = prefix || (state.currentView === 'recommend' ? 'recommend' : 'customers');
    var row = $('#cdetail-' + prefix + '-' + id); if (!row) return;
    if (row.classList.contains('hidden')) {
      row.classList.remove('hidden');
      var panel = $('#cpanel-' + prefix + '-' + id); panel.innerHTML = '<div class="empty">加载中…</div>';
      try {
        var d = await api('/api/customers/' + encodeURIComponent(id));
        state.expandedId = id; state.expandedPrefix = prefix; state.currentId = id; state.currentCustomer = d.customer; window.__curComms = d.communications;
        panel.innerHTML = customerPanelHTML(d.customer, d.communications);
      } catch (e) { panel.innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; }
    } else {
      row.classList.add('hidden'); if (state.expandedId === id && state.expandedPrefix === prefix) { state.expandedId = null; state.expandedPrefix = null; }
    }
  }
  async function reloadCurrent(silent) {
    // 列表、展开面板、左侧统计一起刷新
    cancelSoonRefresh();
    await refreshAll({ force: true });
    await syncVersion(true);
    _dirty = false;
  }

  /* ---------- 就地刷新：不收起详情、不跳动滚动位置 ---------- */
  function cancelSoonRefresh() {
    if (_soonTimer) { clearTimeout(_soonTimer); _soonTimer = null; }
  }
  function currentListPrefix() {
    return ($('#recTable') && !$('#view-recommend').classList.contains('hidden')) ? 'recommend' : 'customers';
  }
  async function refreshCustomerInPlace(cid) {
    cancelSoonRefresh();
    var d;
    try { d = await api('/api/customers/' + encodeURIComponent(cid)); }
    catch (e) { return reloadCurrent(); }
    // 每日推荐名单：客户资料/沟通被修改后可能已不符合推荐规则 -> 重算名单（不合格的即时移出显示，不补位）
    if (state.currentView === 'recommend' && $('#view-recommend') && !$('#view-recommend').classList.contains('hidden')) {
      await renderRecommend(true);
      cancelSoonRefresh(); loadSideStats(); syncVersion(true); _dirty = false;
      return;
    }
    state.currentCustomer = d.customer; window.__curComms = d.communications;
    if (!$('#view-detail').classList.contains('hidden') && state.currentId === cid) {
      return openCustomer(cid);   // 详情页：重渲染但保留滚动位置
    }
    var prefix = currentListPrefix();
    var crow = $('#crow-' + prefix + '-' + cid);
    if (crow) {
      var tmp = buildCustomerRows([d.customer], prefix);
      var tr = _rowsFromHtml(tmp.rows)[0];
      if (tr) paintRowCells(crow, tr);
    }
    var panel = $('#cpanel-' + prefix + '-' + cid);
    var prow = $('#cdetail-' + prefix + '-' + cid);
    if (panel && prow && !prow.classList.contains('hidden')) {
      panel.innerHTML = customerPanelHTML(d.customer, d.communications);
    }
    cancelSoonRefresh();
    loadSideStats();
    syncVersion(true);
    _dirty = false;
  }
  async function refreshAfterCommChange() {
    var c = state.currentCustomer || {};
    if (!c.customer_id) return reloadCurrent();
    return refreshCustomerInPlace(c.customer_id);
  }
  async function refreshExpandedPanel(prefix, quiet) {
    var id = state.expandedId;
    if (!id || state.expandedPrefix !== prefix) return;
    var panel = $('#cpanel-' + prefix + '-' + id), prow = $('#cdetail-' + prefix + '-' + id);
    if (!panel || !prow || prow.classList.contains('hidden')) return;
    if (!quiet && isBusyEditing()) return;
    try {
      var d = await api('/api/customers/' + encodeURIComponent(id));
      state.currentCustomer = d.customer; window.__curComms = d.communications;
      panel.innerHTML = customerPanelHTML(d.customer, d.communications);
    } catch (e) {}
  }

  function openAddComm(id) {
    var c = state.currentCustomer || {};
    var opt = function (v, label, cur) { return '<option value="' + v + '" ' + ((cur || '') === v ? 'selected' : '') + '>' + label + '</option>'; };
    var today = new Date().toISOString().slice(0, 10);
    var maxR = 0;
    (window.__curComms || []).forEach(function (m) { if (m && m.round_number > maxR) maxR = m.round_number; });
    var nextR = Math.max((c.communication_count || 0), maxR) + 1;
    openModal('<div class="modal-h"><div><b>新增沟通记录</b><div class="sub">客户：' + esc(short(c.customer_name || '', 24)) + ' · ' + esc(id) + '</div></div><button class="btn ghost sm" onclick="App.closeModal()">✕</button></div>' +
      '<form onsubmit="App.saveComm(event,\'' + id + '\')"><div class="modal-b">' +
        '<div class="mfld"><label>沟通时间</label><input type="date" name="communication_date" value="' + today + '"></div>' +
        '<div class="mfld"><label>沟通轮次</label><input type="number" min="1" step="1" name="round_number" placeholder="自动（第 ' + nextR + ' 轮）" autocomplete="off"><span class="hint">留空 = 自动（第 ' + nextR + ' 轮，即现有最大轮次 + 1）；也可直接输入任意轮次</span></div>' +
        '<div class="mfld full"><label>沟通内容 *</label><textarea name="content" placeholder="记录本次通话要点、客户需求、后续安排…"></textarea></div>' +
        '<div class="mfld"><label>通话结果</label><select name="contact_result">' + opt('', '未选择') + opt('接通', '接通') + opt('未接听', '未接听') + opt('挂断', '挂断') + opt('微信沟通', '微信沟通') + '</select></div>' +
        '<div class="mfld"><label>下次跟进日期</label><input type="date" name="next_follow_up_date"></div>' +
        '<div class="mfld full"><label>附件（可选，可多选）</label><input type="file" name="files" multiple></div>' +
        '<div class="mfld full"><label>修改客户分级</label><div class="radio-row">' + ['A', 'B', 'C', 'D'].map(function (g) { return '<span class="chip ' + ((c.grade || 'C') === g ? 'on' : '') + '" data-g="' + g + '" onclick="App.pickGrade(this)">' + g + ' 级</span>'; }).join('') + '</div><input type="hidden" name="grade_after" value="' + esc(c.grade || 'C') + '"><span class="hint">保存后同步更新客户主表分级</span></div>' +
      '</div><div class="modal-f"><button type="button" class="btn ghost" onclick="App.closeModal()">取消</button><button class="btn" type="submit">保存沟通记录</button></div></form>');
  }
  function pickGrade(el) {
    var row = el.parentNode; $$('.chip', row).forEach(function (x) { x.classList.remove('on'); }); el.classList.add('on');
    var inp = row.parentNode.querySelector('input[name="grade_after"]'); if (inp) inp.value = el.dataset.g;
  }
  async function saveComm(e, id) {
    e.preventDefault();
    var f = e.target, data = {
      communication_date: f.communication_date.value, content: f.content.value,
      round_number: (f.round_number && f.round_number.value.trim()) || 'auto',
      contact_result: f.contact_result.value, next_follow_up_date: f.next_follow_up_date.value,
      grade_after: f.grade_after.value
    };
    if (!data.content.trim()) return toast('沟通内容必填', 'err');
    try {
      var d = await api('/api/customers/' + encodeURIComponent(id) + '/communications', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
      if (f.files && f.files.files && f.files.files.length) { await uploadCommFiles(d.communication_id, f.files.files); }
      closeModal(); toast('已保存沟通记录'); refreshCustomerInPlace(id);
    }
    catch (ex) { toast(ex.message, 'err'); }
  }
  async function editComm(cid) {
    var c = state.currentCustomer || {}, comms = (window.__curComms || []);
    var m = comms.filter(function (x) { return x.communication_id === cid; })[0];
    if (!m) { // refetch
      try { var d = await api('/api/customers/' + encodeURIComponent(c.customer_id)); comms = d.communications; m = comms.filter(function (x) { return x.communication_id === cid; })[0]; } catch (e) { return toast(e.message, 'err'); }
    }
    if (!m) return;
    openModal('<div class="modal-h"><div><b>编辑沟通记录</b><div class="sub">第 ' + m.round_number + ' 轮 · ' + esc(cid) + '</div></div><button class="btn ghost sm" onclick="App.closeModal()">✕</button></div>' +
      '<form onsubmit="App.updateComm(event,\'' + cid + '\')"><div class="modal-b">' +
        '<div class="mfld"><label>沟通时间（可补录）</label><input type="date" name="communication_date" value="' + esc(m.communication_date || '') + '"></div>' +
        '<div class="mfld"><label>轮次</label><input type="number" name="round_number" value="' + m.round_number + '"></div>' +
        '<div class="mfld full"><label>沟通内容</label><textarea name="content">' + esc(m.content || '') + '</textarea></div>' +
        '<div class="mfld"><label>通话结果</label><input name="contact_result" value="' + esc(m.contact_result || '') + '"></div>' +
        '<div class="mfld"><label>下次跟进</label><input type="date" name="next_follow_up_date" value="' + esc(m.next_follow_up_date || '') + '"></div>' +
      '</div><div class="modal-f"><button type="button" class="btn ghost" onclick="App.closeModal()">取消</button><button class="btn" type="submit">保存</button></div></form>');
  }
  async function updateComm(e, cid) {
    e.preventDefault(); var f = e.target;
    var data = { communication_date: f.communication_date.value, content: f.content.value, round_number: f.round_number.value, contact_result: f.contact_result.value, next_follow_up_date: f.next_follow_up_date.value };
    try { await api('/api/communications/' + encodeURIComponent(cid), { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) }); closeModal(); toast('已保存'); refreshAfterCommChange(); }
    catch (ex) { toast(ex.message, 'err'); }
  }
  async function deleteComm(cid) {
    if (!confirm('确定删除这条沟通记录？')) return;
    try { await api('/api/communications/' + encodeURIComponent(cid), { method: 'DELETE' }); toast('已删除'); refreshAfterCommChange(); }
    catch (e) { toast(e.message, 'err'); }
  }

  /* ---------------- 每日推荐 ---------------- */
  async function renderRecommend(silent) {
    var el = $('#view-recommend');
    var force = silent === 'force';
    if (force) silent = false; else silent = enterView(el, silent);
    el.dataset.rendered = '1';
    if (!state.cols) state.cols = loadCols();
    if (!silent && !force) el.innerHTML = '<div class="empty">加载中…</div>';
    var d, rr;
    try { d = await api('/api/recommend'); rr = await api('/api/settings/recommend'); } catch (e) { el.innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; return; }
    state.recRules = rr.rules; state.recItems = d.items; state.recTotal = (d.total != null ? d.total : d.count);
    var g = {}; d.items.forEach(function (x) { g[x.grade] = (g[x.grade] || 0) + 1; });
    var rules = rr.rules;
    var chip = function (gg) { return '<span class="chip ' + ((rules.include_grades || []).indexOf(gg) >= 0 ? 'on' : '') + '" data-g="' + gg + '" onclick="App.pickRuleGrade(this)">' + gg + '</span>'; };
    var kpisHtml =
      '<div class="kpis" style="margin-bottom:14px">' +
        kpi('#eaf0fe', '#2463eb', 'calendar', (d.total != null ? d.total : d.count), '候选总数 (N)', '符合推荐规则', '#2463eb') +
        kpi('#f1eefe', '#7a5af8', 'check', d.count, '今日推荐 (M)', '每日上限 ' + rules.daily_limit, '#7a5af8') +
        kpi('#fdecec', '#e5484d', 'users', g.A || 0, 'A 级待跟进', '优先联系', '#e5484d') +
        kpi('#fff4e5', '#f79009', 'users', g.B || 0, 'B 级待跟进', '本页展示', '#f79009') +
      '</div>';
    var fullHtml = kpisHtml + '<div class="grid-cols">' +
        '<div class="card"><div class="card-h"><b>今日推荐沟通清单</b><span class="sub">排序：' + (rules.order === 'days_then_grade' ? '间隔优先' : '分级优先 → 间隔大') + ' · 显示/操作与「客户管理」一致</span>' +
          '<div style="display:flex;gap:8px;align-items:center"><button class="btn ghost sm" onclick="App.toggleColPanel(\'recColPanel\')">⚙ 显示选项</button>' +
          '<button class="btn sm" onclick="window.location=\'/api/export-recommend\'">导出名单</button></div></div>' +
          '<div class="col-panel hidden" id="recColPanel">' + colPanelHTML() + '</div>' +
          '<div class="result-meta" id="recMeta" style="padding:8px 16px 0"></div>' +
          '<div class="card-b" style="padding:0" id="recTable"><div class="empty">加载中…</div></div></div>' +
        '<div style="display:flex;flex-direction:column;gap:14px"><div class="card"><div class="card-h"><b>推荐规则设置</b><span class="sub">仅对当前账号生效 · 保存后立即重新生成</span></div><div class="card-b">' +
          '<div class="setrow"><div class="lab"><b>距最后沟通 ≥ 天数</b><span>超过该天数进入推荐</span></div><input class="num" id="rDays" type="number" value="' + rules.last_contact_days + '"></div>' +
          '<div class="setrow"><div class="lab"><b>包含客户分级</b><span>多选</span></div><div class="chips">' + chip('A') + chip('B') + chip('C') + chip('D') + '</div></div>' +
          '<div class="setrow"><div class="lab"><b>每日推荐上限</b><span>控制每日工作量</span></div><input class="num" id="rLimit" type="number" value="' + rules.daily_limit + '"></div>' +
          '<div class="setrow"><div class="lab"><b>排除无电话客户</b><span>无号码不推荐</span></div><div class="toggle ' + (rules.exclude_no_phone ? 'on' : '') + '" id="rNoPhone" onclick="App.toggleRule(this)"></div></div>' +
          '<div class="setrow"><div class="lab"><b>包含从未联系客户</b><span>无沟通记录者置顶</span></div><div class="toggle ' + (rules.include_never_contact ? 'on' : '') + '" id="rNever" onclick="App.toggleRule(this)"></div></div>' +
          '<div class="setrow" style="border:0"><div class="lab"><b>排序策略</b><span>决定推荐顺序</span></div><select id="rOrder" style="border:1px solid var(--line);border-radius:8px;padding:6px 8px"><option value="grade_then_days" ' + (rules.order === 'grade_then_days' ? 'selected' : '') + '>分级优先 → 间隔大</option><option value="days_then_grade" ' + (rules.order === 'days_then_grade' ? 'selected' : '') + '>间隔大优先</option></select></div>' +
          '<div style="display:flex;gap:8px;margin-top:14px"><button class="btn" style="flex:1;justify-content:center" onclick="App.saveRules()">保存推荐规则</button>' +
          '<button class="btn ghost" onclick="App.resetRules()" title="删除本账号的规则覆盖，恢复系统默认">恢复默认</button></div>' +
          '<div class="mini muted" style="margin-top:10px;text-align:center" id="recCounters">候选 <b style="color:#2463eb">' + (d.total != null ? d.total : d.count) + '</b> · 今日推荐 <b style="color:#2463eb">' + d.count + '</b> 位</div>' +
        '</div></div>' +
        '<div class="card today-entry" role="button" tabindex="0" onclick="App.nav(\'today\')"><div class="card-b" style="display:flex;align-items:center;gap:12px;cursor:pointer;padding:14px 16px">' +
          '<div class="ico" style="width:38px;height:38px;border-radius:10px;background:#eafaf3;color:#12b76a;display:flex;align-items:center;justify-content:center;flex:0 0 auto">' + iconSvg('check') + '</div>' +
          '<div style="flex:1;min-width:0"><div style="font-weight:700;color:#28374a">今日联系客户</div><div class="mini muted">查看今日已联系客户 · 下载标准表（与报表导出同一份）</div></div>' +
          '<span style="color:#8a94a6;font-size:18px">→</span>' +
        '</div></div>' +
      '</div></div>';
    if (silent && el.children.length >= 2) {
      var kbox = el.querySelector('.kpis');
      var ksrc = _toDiv(kpisHtml).firstElementChild;
      if (kbox && ksrc) patchChildren(kbox, ksrc.innerHTML);
    }
    else el.innerHTML = fullHtml;
    window.__recGrades = (rules.include_grades || []).slice();
    setRecBadge(d.count, d.total);
    renderRecommendTable();
  }

  function renderRecommendTable() {
    var tbl = $('#recTable'); if (!tbl) return;
    var items = state.recItems || [];
    if (!items.length) { tbl.innerHTML = '<div class="empty">当前规则下暂无推荐</div>'; var m0 = $('#recMeta'); if (m0) m0.innerHTML = ''; return; }
    var t = buildCustomerRows(items, 'recommend');
    var recHtml = '<div class="table-wrap"><table class="table"><thead><tr>' + t.ths + '</tr></thead><tbody>' + t.rows + '</tbody></table></div>';
    if (tbl.querySelector('table')) patchTable(tbl, recHtml); else tbl.innerHTML = recHtml;
    var m = $('#recMeta');
    if (m) m.innerHTML = '<b style="color:#28374a">今日推荐 ' + items.length + ' 位</b><span>· 候选 ' + (state.recTotal || items.length) + ' 位 · 可展开查看/编辑沟通记录</span>';
  }

  function pickRuleGrade(el, readonly) {
    if (readonly) return;
    var g = el.dataset.g, arr = window.__recGrades || [], i = arr.indexOf(g);
    if (i >= 0) arr.splice(i, 1); else arr.push(g);
    el.classList.toggle('on'); window.__recGrades = arr;
  }
  function toggleRule(el) { el.classList.toggle('on'); }
  async function saveRules() {
    var rules = {
      last_contact_days: parseInt($('#rDays').value || '30', 10),
      include_grades: window.__recGrades || ['A', 'B'],
      daily_limit: parseInt($('#rLimit').value || '20', 10),
      exclude_no_phone: $('#rNoPhone').classList.contains('on'),
      include_never_contact: $('#rNever').classList.contains('on'),
      order: ($('#rOrder') ? $('#rOrder').value : ((state.recRules && state.recRules.order) || 'grade_then_days'))
    };
    try { await api('/api/settings/recommend', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(rules) }); toast('推荐规则已保存（仅对本账号生效）'); renderRecommend(); }
    catch (e) { toast(e.message, 'err'); }
  }
  async function resetRules() {
    if (!confirm('恢复默认推荐规则？\n将删除本账号保存的规则设置，回到系统默认（不影响其他账号）。')) return;
    try { await api('/api/settings/recommend', { method: 'DELETE' }); toast('已恢复默认推荐规则'); renderRecommend('force'); }
    catch (e) { toast(e.message, 'err'); }
  }

  /* ---------------- 导入 / 导出 ---------------- */
  async function renderImport() {
    var el = $('#view-import');
    el.innerHTML =
      '<div class="grid2">' +
        '<div class="card"><div class="card-h"><b>新客户导入</b><span class="sub">Excel · 字段映射与去重校验</span></div><div class="card-b">' +
          '<div class="drop" onclick="document.getElementById(\'impFile\').click()"><div class="di">' +
            '<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="M17 8l-5-5-5 5"/><path d="M12 3v12"/></svg></div>' +
            '<b>点击选择 Excel 文件</b><div class="mini" style="margin-top:6px">支持 .xlsx / .xlsm，最大 30MB；仅导入到你自己的客户库</div></div>' +
          '<input type="file" id="impFile" accept=".xlsx,.xlsm" class="hidden" onchange="App.onFilePick(this)">' +
          '<div class="mini" id="impFileName" style="margin-top:10px;color:#2463eb"></div>' +
          '<div class="switch-line" style="margin-top:12px"><label class="mini muted">导入模板</label>' +
            '<select id="impMode" style="border:1px solid var(--line);border-radius:8px;padding:7px 9px" onchange="App.impReset()"><option value="two_sheet">两 Sheet（客户 + 沟通）</option><option value="wide">单表宽表</option></select>' +
            '<a class="btn ghost sm" href="/api/template?mode=two_sheet">下载两Sheet模板</a>' +
            '<a class="btn ghost sm" href="/api/template?mode=wide">下载宽表模板</a></div>' +
          '<div id="impCheck" style="margin-top:12px"></div>' +
          '<div style="display:flex;gap:8px;margin-top:14px">' +
            '<button class="btn ghost" style="flex:1;justify-content:center" onclick="App.previewImport()">检查文件</button>' +
            '<button class="btn" style="flex:1;justify-content:center" onclick="App.doImport()">开始导入</button></div>' +
        '</div></div>' +
        '<div class="card"><div class="card-h"><b>数据库导出</b><span class="sub">导出 Excel / CSV</span></div><div class="card-b">' +
          '<div class="mfld" style="margin-bottom:12px"><label>导出范围</label><div class="chips"><span class="chip on" data-exp="scope" data-v="all" onclick="App.pickExp(this)">全库导出</span><span class="chip" data-exp="scope" data-v="filtered" onclick="App.pickExp(this)">当前筛选结果</span></div></div>' +
          '<div class="mfld" style="margin-bottom:12px"><label>导出内容</label><div class="chips"><span class="chip on" data-exp="inc" data-v="customers" onclick="App.pickExp(this)">客户主表</span><span class="chip on" data-exp="inc" data-v="communications" onclick="App.pickExp(this)">沟通记录</span><span class="chip on" data-exp="inc" data-v="wide" onclick="App.pickExp(this)">合并宽表</span><span class="chip" data-exp="inc" data-v="standard" onclick="App.pickExp(this)" title="按客户合并沟通记录，时间取最新">标准(按客户合并沟通)</span></div></div>' +
          '<div class="mfld" style="margin-bottom:12px"><label>文件格式</label><div class="chips"><span class="chip on" data-exp="fmt" data-v="xlsx" onclick="App.pickExp(this,true)">.xlsx</span><span class="chip" data-exp="fmt" data-v="csv" onclick="App.pickExp(this,true)">.csv</span></div></div>' +
          '<button class="btn" style="width:100%;justify-content:center;margin-top:8px" onclick="App.doExport()">导出数据</button>' +
          '<div class="mini muted" style="margin-top:10px">导出包含原始备注全文与来源追溯，确保可回溯；销售仅导出自己名下客户。</div>' +
        '</div></div>' +
      '</div>' +
      '<div class="card" style="margin-top:14px"><div class="card-h"><b>导入批次记录</b><span class="sub">删除批次需密码校验 · 客户归档保留 · 删除前自动备份</span></div>' +
        '<div class="card-b" style="padding:0" id="batchTable"><div class="empty">加载中…</div></div></div>';
    loadBatches();
  }
  var impCheck = null, impNameCol = '';
  function onFilePick(inp) {
    $('#impFileName').textContent = inp.files[0] ? ('已选择：' + inp.files[0].name) : '';
    impCheck = null; impNameCol = '';
    if (inp.files[0]) previewImport(true);
  }
  function impPickName(sel) { impNameCol = sel.value; previewImport(true); }
  function impReset() { impCheck = null; var box = $('#impCheck'); if (box) box.innerHTML = ''; previewImport(true); }
  async function previewImport(quiet) {
    var inp = $('#impFile');
    if (!inp || !inp.files[0]) { if (!quiet) toast('请先选择 Excel 文件', 'err'); return; }
    var box = $('#impCheck'); if (!box) return;
    box.innerHTML = '<div class="mini muted">正在检查文件（列对齐、表头识别、跳过原因）…</div>';
    impCheck = null;
    var fd = new FormData(); fd.append('file', inp.files[0]); fd.append('mode', $('#impMode').value);
    fd.append('name_col', impNameCol || '');
    try {
      var d = await api('/api/import/preview', { method: 'POST', body: fd });
      impCheck = d; renderImpCheck(d);
      if (d.mode_suggest && $('#impMode').value !== d.mode_suggest) {
        $('#impMode').value = d.mode_suggest;
        toast('已自动识别为「' + (d.mode_suggest === 'wide' ? '单表宽表' : '两 Sheet') + '」文件');
      }
    } catch (e) {
      box.innerHTML = '<div class="imp-check warn"><b>⚠ 文件检查失败</b><div class="mini" style="margin-top:6px">' + esc(e.message) + '</div></div>';
    }
  }
  function renderImpCheck(d) {
    var box = $('#impCheck'); if (!box) return;
    var bad = (d.skipped_missing_name || 0) > 0 || (d.importable || 0) === 0;
    var out = [];
    out.push('<div class="imp-check ' + (bad ? 'warn' : 'ok') + '">');
    out.push('<div><b>' + (bad ? '⚠ 文件可能有问题' : '✓ 文件可导入') + '</b>' +
             '<span class="mini muted">· 工作表「' + esc(d.sheet) + '」· 表头第 ' + d.header_row + ' 行 · 数据 ' + d.rows + ' 行</span></div>');
    out.push('<div class="imp-nums"><span>可导入 <b>' + (d.importable || 0) + '</b> 行</span>' +
             '<span>缺客户名称 <b>' + (d.skipped_missing_name || 0) + '</b> 行</span>' +
             '<span>无沟通内容 <b>' + (d.skipped_missing_content || 0) + '</b> 行</span></div>');
    if (d.missing_required && d.missing_required.length)
      out.push('<div class="mini" style="color:#b42318;margin-top:6px">未识别到列：' + esc(d.missing_required.join('、')) + '</div>');
    var cols = (d.header || []).slice(0, 16).map(function (c) { return c.col + ' ' + esc(c.header) + (c.mapped ? '' : '(未识别)'); }).join(' · ');
    out.push('<div class="mini muted" style="margin-top:6px;line-height:1.6">表头：' + cols + '</div>');
    if (d.note) out.push('<div class="mini" style="margin-top:6px;color:#2463eb">' + esc(d.note) + '</div>');
    if (d.hint) out.push('<div class="imp-hint">' + esc(d.hint) + '</div>');
    // 列错位时允许手工指定「客户名称」所在列
    if ((d.skipped_missing_name || 0) > 0 && (d.columns || []).length) {
      var candCols = (d.name_candidates || []).map(function (c) { return c.col; });
      var opts = ['<option value="">自动识别（当前' + (d.name_column ? '取 ' + d.name_column + ' 列' : '未识别到') + '）</option>'];
      d.columns.forEach(function (c) {
        if (!c.filled) return;
        var star = candCols.indexOf(c.col) >= 0 ? '★ ' : '';
        var title = (c.header || '（无表头）') + (c.mapped ? '｜已识别：' + c.mapped : '');
        var sample = (c.samples || []).slice(0, 2).join(' / ');
        opts.push('<option value="' + c.col + '">' + star + c.col + ' 列 ' + esc(title) + ' · 示例：' + esc(sample) + '</option>');
      });
      out.push('<div class="imp-map"><label>「客户名称」实际所在的列：</label>' +
               '<select id="impNameCol" onchange="App.impPickName(this)">' + opts.join('') + '</select>' +
               '<div class="mini muted" style="margin-top:4px">数据整体错列时，可在这里选择真正的名称列后重新检查；带 ★ 的系统推测列。</div></div>');
    }
    if ((d.samples || []).length) {
      out.push('<div class="mini muted" style="margin-top:8px">被跳过行的内容示例（可据此判断是否列错位）：</div>');
      out.push('<div class="imp-samples">' + d.samples.slice(0, 4).map(function (sm) {
        var kv = Object.keys(sm.values || {}).map(function (k) { return esc(k) + '=' + esc(sm.values[k]); }).join('　');
        return '<div class="imp-sample"><b>第 ' + sm.row + ' 行</b>　' + (kv || '(该行只有空列)') + '</div>';
      }).join('') + '</div>');
    }
    out.push('</div>');
    box.innerHTML = out.join('');
    var sel = $('#impNameCol');
    if (sel && impNameCol) sel.value = impNameCol;
  }
  function showImpReport(d) {
    var det = d.detail || {};
    var h = '<div class="modal-h"><div><b>导入结果明细</b><div class="sub">新增 ' + d.inserted + ' · 更新 ' + d.updated + ' · 跳过 ' + d.skipped + ' · 沟通 ' + d.communications + '</div></div><button class="btn ghost sm" onclick="App.closeModal()">✕</button></div><div class="modal-b">';
    if (det.skipped_missing_name) h += '<div class="imp-hint">有 <b>' + det.skipped_missing_name + '</b> 行因「客户名称」为空被跳过' + (det.name_column ? '（该列是 ' + det.name_column + ' 列）' : '') + '。</div>';
    if (det.hint) h += '<div class="mini muted" style="margin:8px 0">' + esc(det.hint) + '</div>';
    if ((det.samples || []).length) {
      h += '<div class="mini muted" style="margin-top:8px">被跳过行示例：</div><div class="imp-samples">' + det.samples.slice(0, 6).map(function (sm) {
        var kv = Object.keys(sm.values || {}).map(function (k) { return esc(k) + '=' + esc(sm.values[k]); }).join('　');
        return '<div class="imp-sample"><b>第 ' + sm.row + ' 行</b>　' + (kv || '(空行)') + '</div>';
      }).join('') + '</div>';
    }
    if (det.skipped_missing_content) h += '<div class="mini muted" style="margin-top:8px">另有 ' + det.skipped_missing_content + ' 行客户已导入，但「沟通内容」为空，未生成沟通记录。</div>';
    h += '</div><div class="modal-f"><button class="btn" onclick="App.closeModal()">知道了</button></div>';
    openModal(h);
  }
  async function doImport() {
    var inp = $('#impFile');
    if (!inp.files[0]) return toast('请先选择 Excel 文件', 'err');
    var mode = $('#impMode').value;
    if (!impCheck) { await previewImport(true); }
    if (impCheck && (impCheck.skipped_missing_name || 0) > 0) {
      if (!confirm('检查发现 ' + impCheck.rows + ' 行数据中有 ' + impCheck.skipped_missing_name +
                   ' 行「客户名称」为空会被跳过，实际只能导入 ' + (impCheck.importable || 0) + ' 行。\n\n确定继续导入吗？')) return;
    }
    var fd = new FormData(); fd.append('file', inp.files[0]); fd.append('mode', mode);
    fd.append('name_col', impNameCol || '');
    toast('正在导入，请稍候…');
    try {
      var d = await api('/api/import', { method: 'POST', body: fd });
      toast('导入完成：新增 ' + d.inserted + '，更新 ' + d.updated + '，跳过 ' + d.skipped + '，沟通 ' + d.communications);
      impCheck = null; var box = $('#impCheck'); if (box) box.innerHTML = '';
      inp.value = ''; $('#impFileName').textContent = ''; state.meta = null; loadBatches();
      if (d.detail && ((d.detail.skipped_missing_name || 0) > 0 || (d.detail.skipped_missing_content || 0) > 0)) showImpReport(d);
    } catch (e) { toast(e.message, 'err'); }
  }
  async function loadBatches() {
    var el = $('#batchTable'); if (!el) return;
    var d;
    try { d = await api('/api/batches'); } catch (e) { el.innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; return; }
    if (!d.items.length) { el.innerHTML = '<div class="empty">暂无导入记录</div>'; return; }
    var rows = d.items.map(function (b) {
      var act = b.status === 'deleted' ? '<span class="mini muted">—</span>'
        : '<button class="btn danger sm" onclick="App.deleteBatch(' + b.batch_id + ')">删除</button>';
      return '<tr><td>#' + b.batch_id + '</td><td class="mini">' + esc(short(b.filename, 30)) + '</td><td class="mini">' + (b.import_mode === 'wide' ? '宽表' : '两Sheet') + '</td><td class="mini">' + esc(dt(b.uploaded_at)) + '</td><td>' + b.total_rows + '</td><td><b style="color:#12b76a">+' + b.inserted + '</b></td><td>' + b.updated + '</td><td>' + b.skipped + '</td>' + (USER.role === 'admin' ? '<td class="mini">' + esc(b.owner_name || '') + '</td>' : '') + '<td>' + batchStatusPill(b.status) + '</td><td>' + act + '</td></tr>';
    }).join('');
    el.innerHTML = '<div class="table-wrap"><table class="table"><thead><tr><th>批次</th><th>文件名</th><th>模式</th><th>时间</th><th>行数</th><th>新增</th><th>更新</th><th>跳过</th>' + (USER.role === 'admin' ? '<th>上传人</th>' : '') + '<th>状态</th><th>操作</th></tr></thead><tbody>' + rows + '</tbody></table></div>';
  }
  function batchStatusPill(st) {
    if (st === 'success') return '<span class="gpill A" style="color:#12b76a;background:#eafaf3;border-color:#12b76a33">成功</span>';
    if (st === 'deleted') return '<span class="pill" style="color:#b42318;background:#fef3f2;border-color:#fecdca">已删除</span>';
    return '<span class="pill">' + esc(st) + '</span>';
  }
  async function deleteBatch(id) {
    var b = null;
    try { var d = await api('/api/batches'); b = (d.items || []).filter(function (x) { return x.batch_id === id; })[0]; } catch (e) { }
    if (b && b.status === 'deleted') { toast('该批次已删除', 'err'); return; }
    var title = b ? ('批次 #' + id + '「' + b.filename + '」') : ('批次 #' + id);
    if (!confirm('删除导入批次？\n\n' + title + '\n该批次导入的客户会从客户列表 / 每日推荐中隐藏（归档保留），批次记录标记为已删除。\n删除前系统会自动生成独立备份，该备份不受本次删除影响。\n\n此操作不可撤销，是否继续？')) return;
    openBatchDeleteModal(id, b);
  }
  function openBatchDeleteModal(id, b) {
    var info = b
      ? ('批次 #' + b.batch_id + ' · ' + esc(b.filename) + ' · ' + (b.import_mode === 'wide' ? '宽表' : '两Sheet') +
         '<br>行数 ' + b.total_rows + ' · 新增 ' + b.inserted + ' · 更新 ' + b.updated + ' · 跳过 ' + b.skipped +
         '<br>上传人 ' + esc(b.owner_name || '') + ' · ' + esc(dt(b.uploaded_at)))
      : ('批次 #' + id);
    openModal('<div class="modal-h"><div><b>二次确认 · 删除导入批次</b><div class="sub">需输入当前登录账号的密码</div></div><button class="btn ghost sm" onclick="App.closeModal()">✕</button></div>' +
      '<form onsubmit="App.confirmDeleteBatch(event,' + id + ')"><div class="modal-b">' +
        '<div class="imp-hint" style="margin-bottom:12px">' + info + '</div>' +
        '<div class="mfld full"><label>当前账号登录密码 *</label><input type="password" id="dbBatchPwd" autocomplete="current-password" placeholder="请输入密码后确认删除"></div>' +
        '<div class="mini muted">删除前系统会自动创建一份独立备份（管理员可在「备份」页下载）；删除批次不会删除该备份。客户将被归档隐藏，可由备份恢复。</div>' +
      '</div><div class="modal-f"><button type="button" class="btn ghost" onclick="App.closeModal()">取消</button>' +
      '<button type="submit" class="btn danger">确认删除</button></div></form>');
    setTimeout(function () { var el = $('#dbBatchPwd'); if (el) el.focus(); }, 60);
  }
  async function confirmDeleteBatch(e, id) {
    if (e && e.preventDefault) e.preventDefault();
    var el = $('#dbBatchPwd'); var pwd = el ? el.value : '';
    if (!pwd) { toast('请输入当前账号的登录密码', 'err'); return; }
    var btn = $('.modal .btn.danger'); if (btn) { btn.disabled = true; btn.textContent = '删除中…'; }
    try {
      var r = await api('/api/batches/' + id, { method: 'DELETE', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ password: pwd }) });
      closeModal();
      toast('已删除批次' + (r.backup && r.backup.name ? '，已自动备份' : ''));
      state.meta = null;
      if (typeof markDataChanged === 'function') markDataChanged();
      if (state.currentView === 'admin') adminBatches(); else loadBatches();
    } catch (err) {
      if (btn) { btn.disabled = false; btn.textContent = '确认删除'; }
      toast(err.message, 'err');
    }
  }
  var expState = { scope: 'all', fmt: 'xlsx', inc: { customers: true, communications: true, wide: true } };
  function pickExp(el, single) {
    var group = el.dataset.exp;
    if (single) { $$('.chip[data-exp="' + group + '"]').forEach(function (x) { x.classList.remove('on'); }); el.classList.add('on'); }
    else  el.classList.toggle('on');
    if (group === 'scope') expState.scope = ($$('.chip[data-exp="scope"].on')[0] || el).dataset.v;
    else if (group === 'fmt') expState.fmt = ($$('.chip[data-exp="fmt"].on')[0] || el).dataset.v;
    else { expState.inc = {}; $$('.chip[data-exp="inc"].on').forEach(function (x) { expState.inc[x.dataset.v] = true; }); }
  }
  function doExport() {
    var others = Object.keys(expState.inc).filter(function (k) { return k !== 'standard' && expState.inc[k]; });
    if (expState.inc.standard && others.length === 0) {
      var b2 = { scope: expState.scope };
      if (expState.scope === 'filtered') Object.assign(b2, state.filters);
      window.location = withOwner('/api/export-standard?' + qs(b2)); toast('正在导出标准格式…'); return;
    }
    var inc = others.join(',') || 'customers';
    var base = { scope: expState.scope, fmt: expState.fmt, include: inc };
    if (expState.scope === 'filtered') Object.assign(base, state.filters);
    window.location = withOwner('/api/export?' + qs(base));
    toast('正在导出…');
  }

  /* ---------------- 待办 ---------------- */
  var TD_STATUS = { waiting: ['等待', 'wait'], doing: ['办理中', 'doing'], done: ['已完结', 'done'] };

  function todoFilterBarHtml() {
    var st = state.todos;
    return '<span class="flabel">时间范围</span><span class="chips">' +
        [['day', '按日'], ['week', '按周'], ['month', '按月'], ['all', '全部']].map(function (x) {
          return '<span class="chip ' + (st.scope === x[0] ? 'on' : '') + '" onclick="App.todoScope(\'' + x[0] + '\')">' + x[1] + '</span>';
        }).join('') + '</span>' +
        '<span class="flabel" style="margin-left:14px">办理状态</span><span class="chips">' +
        [['', '全部'], ['waiting', '等待'], ['doing', '办理中'], ['done', '已完结']].map(function (x) {
          return '<span class="chip ' + (st.status === x[0] ? 'on' : '') + '" onclick="App.todoStatus(\'' + x[0] + '\')">' + x[1] + '</span>';
        }).join('') + '</span>';
  }
  function todoShell() {
    var st = state.todos;
    return '<div class="card" style="margin-bottom:14px"><div class="card-b td-toolbar">' +
      '<div class="td-top"><div class="searchbox td-search"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>' +
        '<input id="todoSearch" placeholder="搜索待办内容 / 客户名称 / 单位 / 电话" value="' + esc(st.q) + '"><kbd>Enter</kbd></div>' +
        '<div style="display:flex;gap:8px;margin-left:auto"><button class="btn sm" onclick="App.todoNew()">＋ 新建待办</button>' +
        '<button class="btn ghost sm" onclick="App.todoExport()">导出表格</button></div></div>' +
      '<div class="td-filters">' + todoFilterBarHtml() + '</div></div></div>' +
      '<div class="result-meta" id="todoMeta"></div>' +
      '<div class="td-bulk hidden" id="tdBulk"></div>' +
      '<div class="card"><div class="card-b" style="padding:0" id="todoTable"><div class="empty">加载中…</div></div></div>';
  }

  function todoRows(items) {
    if (!items.length) return '<tr><td colspan="10" class="empty">当前筛选下暂无待办</td></tr>';
    return items.map(function (t, i) {
      var stt = TD_STATUS[t.status] || TD_STATUS.waiting;
      var cname = t.customer_name || '—';
      var nameCell = t.customer_id
        ? '<button class="link td-cust-name" onclick="App.gotoTodoCustomer(\'' + esc(t.customer_id) + '\')">' + esc(short(cname, 20)) + '</button>'
        : '<span>' + esc(short(cname, 20)) + '</span>';
      var ttl = (t.todo_title || '').trim();
      var titleLine = ttl ? '<div class="td-sub-title" title="' + esc(ttl) + '">' + esc(short(ttl, 24)) + '</div>' : '';
      var due = esc(t.due_date || '—');
      if (t.due_state === 'overdue') due = '<span class="ovd">' + esc(t.due_date) + ' · 逾期</span>';
      else if (t.due_state === 'today') due = '<span class="due-now">' + esc(t.due_date) + ' · 今天到期</span>';
      var opt = ['waiting', 'doing', 'done'].map(function (k) { return '<option value="' + k + '" ' + (t.status === k ? 'selected' : '') + '>' + TD_STATUS[k][0] + '</option>'; }).join('');
      return '<tr class="td-row' + (t.due_state ? ' due-row' : '') + '" id="tdrow-' + t.todo_id + '">' +
        '<td class="idx"><input type="checkbox" class="td-check" data-id="' + t.todo_id + '" ' + (state.todos.sel[t.todo_id] ? 'checked' : '') + ' onchange="App.todoSel(this)"></td>' +
        '<td class="idx">' + (i + 1) + '</td>' +
        '<td>' + nameCell + titleLine + '</td>' +
        '<td><span class="td-cust-sub">' + esc(short(t.customer_unit || '—', 26)) + '</span></td>' +
        '<td><span class="td-cust-sub">' + esc(t.customer_phone || '—') + '</span></td>' +
        '<td class="nowrap mini">' + esc(dt(t.created_at)) + '</td>' +
        '<td class="nowrap">' + due + '</td>' +
        '<td><select class="td-status ' + stt[1] + '" onchange="App.todoSetStatus(' + t.todo_id + ', this.value)">' + opt + '</select></td>' +
        '<td class="td-text">' + esc(t.title || '') + '</td>' +
        '<td class="nowrap"><button class="btn ghost sm" onclick="App.todoEdit(' + t.todo_id + ')">编辑</button> <button class="btn danger sm" onclick="App.todoDel(' + t.todo_id + ')">删除</button></td></tr>';
    }).join('');
  }

  function todoTableHtml(items) {
    return '<div class="table-wrap"><table class="table"><thead><tr>' +
      '<th class="idx"><input type="checkbox" class="td-check" onchange="App.todoSelAll(this)"></th>' +
      '<th class="idx">序号</th><th>客户名称</th><th>客户单位</th><th>客户联系方式</th><th>新建时间</th><th>待办时间</th><th>办理状态</th><th>待办事项内容</th><th>操作</th></tr></thead>' +
      '<tbody id="todoRows">' + todoRows(items) + '</tbody></table></div>';
  }

  async function renderTodos(silent) {
    var el = $('#view-todos'); if (!el) return;
    silent = enterView(el, silent);
    el.dataset.rendered = '1';
    if (!el.children.length) el.innerHTML = todoShell();
    var ini = $('#todoSearch');
    if (ini && !ini.dataset.bound) {
      ini.dataset.bound = '1';
      ini.addEventListener('keydown', function (e) { if (e.key === 'Enter') { state.todos.q = this.value.trim(); state.todos.sel = {}; renderTodos(); } });
    }
    var st = state.todos;
    var fb = $('#view-todos .td-filters');
    if (fb) fb.innerHTML = todoFilterBarHtml();
    var d;
    try {
      d = await api('/api/todos?' + qs({ scope: st.scope, status: st.status, q: st.q, size: 1000 }));
    } catch (e) { var tb0 = $('#todoTable'); if (tb0) tb0.innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; return; }
    state.todoItems = d.items || [];
    var badge = $('#todoBadge');
    if (badge) {
      var bn = d.due_count != null ? d.due_count : (d.today_count || 0);
      badge.textContent = bn > 99 ? '99+' : bn;
      badge.title = '到期未完结待办 ' + bn + ' 条（今日 ' + (d.today_count || 0) + ' · 逾期 ' + (d.overdue_count || 0) + '）';
      badge.classList.toggle('hidden', bn === 0);
    }
    var meta = $('#todoMeta');
    if (meta) {
      var c = d.counts || {};
      var scopes = { day: '今日', week: '本周', month: '本月', all: '全部' };
      meta.innerHTML = '<b style="color:#28374a">共 ' + (d.items || []).length + ' 条待办</b><span>· ' + scopes[st.scope] + '范围 · 等待 ' + (c.waiting || 0) + ' / 办理中 ' + (c.doing || 0) + ' / 已完结 ' + (c.done || 0) + ' · 今日待办 ' + (d.today_count || 0) + ' 条' +
        ' · <b style="color:#e5484d">已到期待办 ' + (d.due_count || 0) + ' 条</b>' + ((d.overdue_count || 0) ? '（逾期 ' + d.overdue_count + '）' : '') +
        (d.readonly ? ' · <b style="color:#f79009">只读视图</b>' : '') + '</span>';
    }
    var tbl = $('#todoTable');
    if (tbl) {
      var tbody = $('#todoRows');
      if (silent && tbody) patchRows(tbody, todoRows(d.items || []));
      else tbl.innerHTML = todoTableHtml(d.items || []);
    }
    renderTodoBulk();
  }

  function renderTodoBulk() {
    var box = $('#tdBulk'); if (!box) return;
    var n = Object.keys(state.todos.sel).length;
    box.classList.toggle('hidden', n === 0);
    if (!n) { box.innerHTML = ''; return; }
    box.innerHTML = '<span class="tbulk-n">已选 <b>' + n + '</b> 条</span>' +
      '<button class="btn ghost sm" onclick="App.todoBulk(\'doing\')">标记办理中</button>' +
      '<button class="btn ghost sm" onclick="App.todoBulk(\'done\')">标记已完结</button>' +
      '<button class="btn ghost sm" onclick="App.todoBulk(\'waiting\')">标记等待</button>' +
      '<button class="btn sm" onclick="App.todoExport()">导出所选</button>' +
      '<button class="btn danger sm" onclick="App.todoBulk(\'delete\')">批量删除</button>' +
      '<button class="btn ghost sm" onclick="App.todoSelClear()">清空选择</button>';
  }
  function todoSel(el) {
    var id = el.dataset.id;
    if (el.checked) state.todos.sel[id] = 1; else delete state.todos.sel[id];
    renderTodoBulk();
  }
  function todoSelAll(el) {
    $$('#todoRows .td-check').forEach(function (c) {
      c.checked = el.checked;
      if (el.checked) state.todos.sel[c.dataset.id] = 1; else delete state.todos.sel[c.dataset.id];
    });
    renderTodoBulk();
  }
  function todoSelClear() { state.todos.sel = {}; $$('#todoRows .td-check').forEach(function (c) { c.checked = false; }); renderTodoBulk(); }
  function todoScope(v) { state.todos.scope = v; state.todos.sel = {}; renderTodos(); }
  function todoStatus(v) { state.todos.status = v; state.todos.sel = {}; renderTodos(); }
  function gotoTodoCustomer(cid) { if (cid) openCustomer(cid); }

  var _tdCust = null;
  function todoCustSearch(kw) {
    kw = (kw || '').trim();
    var list = $('#tdCustList'); if (!list) return;
    if (!kw) { list.classList.add('hidden'); list.innerHTML = ''; return; }
    api('/api/customers?' + qs({ keyword: kw, size: 8 })).then(function (d) {
      var items = d.items || [];
      list.innerHTML = items.length ? items.map(function (c) {
        return '<div class="td-opt" onclick="App.todoPickCust(\'' + esc(c.customer_id) + '\')"><b>' + esc(c.customer_name) + '</b><span class="mini muted">' + esc(short(c.customer_unit || '—', 26)) + ' · ' + esc(c.phone_raw || '无电话') + '</span></div>';
      }).join('') : '<div class="td-opt empty">没有匹配的客户，可直接手填客户信息</div>';
      list.classList.remove('hidden');
    }).catch(function () {});
  }
  function todoPickCust(cid) {
    api('/api/customers/' + encodeURIComponent(cid)).then(function (d) {
      var c = d.customer || {};
      _tdCust = c;
      $('#tdName').value = c.customer_name || '';
      $('#tdUnit').value = c.customer_unit || '';
      $('#tdPhone').value = c.phone_raw || '';
      var sel = $('#tdSelCust');
      sel.classList.remove('hidden');
      sel.innerHTML = '<span class="tag-chip">' + esc(c.customer_name) + ' · ' + esc(c.customer_unit || '无单位') + '<button class="x" onclick="App.todoClearCust()">×</button></span>';
      $('#tdCustKw').value = '';
      $('#tdCustList').classList.add('hidden');
    }).catch(function (e) { toast(e.message, 'err'); });
  }
  function todoClearCust() {
    _tdCust = null;
    var sel = $('#tdSelCust'); if (sel) { sel.classList.add('hidden'); sel.innerHTML = ''; }
  }
  function openTodoModal(it) {
    it = it || {};
    _tdCust = null;
    var today = new Date().toISOString().slice(0, 10);
    openModal('<div class="modal-h"><div><b>' + (it.todo_id ? '编辑待办' : '新建待办') + '</b><div class="sub">可关联一个客户，客户名称 / 单位 / 电话会自动带入</div></div><button class="btn ghost sm" onclick="App.closeModal()">✕</button></div>' +
      '<form onsubmit="App.saveTodo(event,' + (it.todo_id || 0) + ')"><div class="modal-b">' +
        '<div class="mfld full"><label>关联客户（可选）</label><div class="td-cust-pick">' +
          '<div id="tdSelCust" class="' + (it.customer_id ? '' : 'hidden') + '">' + (it.customer_id ? '<span class="tag-chip">' + esc(it.customer_name || '') + ' · ' + esc(it.customer_unit || '无单位') + '<button class="x" onclick="App.todoClearCust()">×</button></span>' : '') + '</div>' +
          '<input id="tdCustKw" placeholder="输入客户名称 / 单位 / 电话搜索后选择…" oninput="App.todoCustSearch(this.value)">' +
          '<div id="tdCustList" class="td-cust-list hidden"></div></div></div>' +
        '<div class="mfld"><label>客户名称</label><input id="tdName" value="' + esc(it.customer_name || '') + '"></div>' +
        '<div class="mfld"><label>客户单位</label><input id="tdUnit" value="' + esc(it.customer_unit || '') + '"></div>' +
        '<div class="mfld"><label>客户联系方式</label><input id="tdPhone" value="' + esc(it.customer_phone || '') + '"></div>' +
        '<div class="mfld"><label>待办时间</label><input type="date" id="tdDue" value="' + esc(it.due_date || today) + '"></div>' +
        '<div class="mfld"><label>办理状态</label><select id="tdState">' + ['waiting', 'doing', 'done'].map(function (k) { return '<option value="' + k + '" ' + ((it.status || 'waiting') === k ? 'selected' : '') + '>' + TD_STATUS[k][0] + '</option>'; }).join('') + '</select></div>' +
        '<div class="mfld full"><label>待办标题</label><input id="tdShort" maxlength="60" value="' + esc(it.todo_title || '') + '" placeholder="短标题，显示在客户名称下方；可留空"></div>' +
        '<div class="mfld full"><label>待办事项内容 <span class="req">*</span></label><textarea id="tdTitle" rows="3" placeholder="例如：回访确认报价单是否收到">' + esc(it.title || '') + '</textarea></div>' +
      '</div><div class="modal-f"><button type="button" class="btn ghost" onclick="App.closeModal()">取消</button><button type="submit" class="btn">保存待办</button></div></form>');
    if (it.customer_id) _tdCust = { customer_id: it.customer_id };
  }
  function todoNew() { if (isScoped()) return toast('只读视图不能新建待办', 'err'); openTodoModal(null); }
  function todoEdit(id) {
    if (isScoped()) return toast('只读视图不能修改待办', 'err');
    var it = (state.todoItems || []).filter(function (x) { return Number(x.todo_id) === Number(id); })[0];
    if (it) openTodoModal(it);
  }
  async function saveTodo(e, id) {
    e.preventDefault();
    var title = ($('#tdTitle') || {}).value || '';
    if (!title.trim()) return toast('请填写待办事项内容', 'err');
    var payload = {
      todo_title: (($('#tdShort') || {}).value || '').trim(),
      title: title.trim(),
      customer_id: (_tdCust && _tdCust.customer_id) || '',
      customer_name: ($('#tdName') || {}).value || '',
      customer_unit: ($('#tdUnit') || {}).value || '',
      customer_phone: ($('#tdPhone') || {}).value || '',
      due_date: ($('#tdDue') || {}).value || '',
      status: ($('#tdState') || {}).value || 'waiting'
    };
    try {
      if (id) await api('/api/todos/' + id, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
      else await api('/api/todos', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
      closeModal(); toast(id ? '待办已更新' : '待办已创建');
      await renderTodos(); loadTodoBadge();
    } catch (err) { toast(err.message, 'err'); }
  }
  async function todoSetStatus(id, v) {
    try { await api('/api/todos/' + id, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ status: v }) }); toast('办理状态已更新'); await renderTodos(); loadTodoBadge(); }
    catch (e) { toast(e.message, 'err'); }
  }
  async function todoDel(id) {
    if (!confirm('删除这条待办？')) return;
    try { delete state.todos.sel[id]; await api('/api/todos/' + id, { method: 'DELETE' }); toast('待办已删除'); await renderTodos(); loadTodoBadge(); }
    catch (e) { toast(e.message, 'err'); }
  }
  async function todoBulk(action) {
    var ids = Object.keys(state.todos.sel).map(Number);
    if (!ids.length) return;
    if (action === 'delete' && !confirm('删除选中的 ' + ids.length + ' 条待办？')) return;
    try {
      await api('/api/todos/bulk', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ids: ids, action: action }) });
      state.todos.sel = {};
      toast(action === 'delete' ? '已删除所选待办' : '已批量更新办理状态');
      await renderTodos(); loadTodoBadge();
    } catch (e) { toast(e.message, 'err'); }
  }
  function todoExport() {
    var ids = Object.keys(state.todos.sel);
    var q = ids.length ? { ids: ids.join(',') } : { scope: state.todos.scope, status: state.todos.status, q: state.todos.q };
    window.location = withOwner('/api/todos/export?' + qs(q));
    toast(ids.length ? '正在导出所选 ' + ids.length + ' 条待办…' : '正在导出待办清单…');
  }

  /* ---------------- 管理员 ---------------- */
  async function renderAdmin() {
    if (USER.role !== 'admin') { nav('dashboard'); return; }
    var el = $('#view-admin');
    var tabs = '<div class="tabs">' +
      tabBtn('users', '用户管理', state.adminTab) + tabBtn('tags', '标签管理', state.adminTab) + tabBtn('batches', '导入批次', state.adminTab) + tabBtn('settings', '系统设置', state.adminTab) + tabBtn('backups', '数据备份', state.adminTab) + tabBtn('logs', '操作日志', state.adminTab) + '</div>';
    el.innerHTML = tabs + '<div id="adminBody"><div class="empty">加载中…</div></div>';
    if (state.adminTab === 'users') await adminUsers();
    else if (state.adminTab === 'batches') await adminBatches();
    else if (state.adminTab === 'settings') await adminSettings();
    else if (state.adminTab === 'tags') await adminTags();
    else if (state.adminTab === 'backups') await adminBackups();
    else await adminLogs();
  }
  function tabBtn(k, label, cur) { return '<button class="tab ' + (cur === k ? 'on' : '') + '" onclick="App.adminTab(\'' + k + '\')">' + label + '</button>'; }
  function adminTab(t) { state.adminTab = t; renderAdmin(); }

  function editAdminField(uid, field, el) {
    var old = el.textContent;
    var inp = document.createElement('input'); inp.type = 'text'; inp.value = (old === '未设置' ? '' : old); inp.className = 'inline-input';
    el.replaceWith(inp); inp.focus(); inp.select();
    var done = false;
    function finish(cancel) {
      if (done) return; done = true;
      var val = inp.value.trim();
      if (cancel || val === old) { adminUsers(); return; }
      if (!val) { toast('不能为空', 'err'); adminUsers(); return; }
      var body = {}; body[field] = val;
      api('/api/admin/users/' + uid, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
        .then(function () { toast('已保存'); adminUsers(); })
        .catch(function (e) { toast(e.message, 'err'); adminUsers(); });
    }
    inp.addEventListener('blur', function () { finish(false); });
    inp.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); inp.blur(); } else if (e.key === 'Escape') { finish(true); } });
  }

  async function adminUsers() {
    var body = $('#adminBody'); var d;
    try { d = await api('/api/admin/users'); } catch (e) { body.innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; return; }
    var rows = d.items.map(function (u) {
      var role = u.role === 'admin' ? '<span class="pill" style="background:#eaf0fe;color:#2463eb">管理员</span>' : '<span class="pill">销售</span>';
      var st = u.status === 'active' ? '<span class="gpill" style="color:#12b76a;background:#eafaf3;border-color:#12b76a33">正常</span>' : '<span class="pill" style="background:#fdecec;color:#e5484d">已禁用</span>';
      var unameCell = '<span class="editable" title="点击修改用户名" onclick="App.editAdminField(' + u.user_id + ',\'username\',this)">' + esc(u.username) + '</span>';
      var pwdCell = '<span class="editable" title="点击修改密码" onclick="App.editAdminField(' + u.user_id + ',\'password\',this)">' + (u.password_plain ? esc(u.password_plain) : '<span class="muted">未设置</span>') + '</span>';
      return '<tr><td class="cname">' + unameCell + '</td><td>' + pwdCell + '</td><td>' + esc(u.display_name) + '</td><td>' + role + '</td><td>' + st + '</td><td>' + u.customer_count + '</td><td class="mini">' + esc(dt(u.last_login)) + '</td>' +
        '<td><div class="rowact"><button class="btn ghost sm" onclick="App.editUser(' + u.user_id + ')">编辑</button><button class="btn ghost sm" onclick="App.resetPwd(' + u.user_id + ')">重置密码</button>' +
        '<button class="btn ' + (u.status === 'active' ? 'danger' : 'green') + ' sm" onclick="App.toggleUser(' + u.user_id + ',' + (u.status === 'active') + ')">' + (u.status === 'active' ? '禁用' : '启用') + '</button>' +
        '<button class="btn danger sm" onclick="App.delUser(' + u.user_id + ')">删除</button></div></td></tr>';
    }).join('');
    body.innerHTML = '<div class="card"><div class="card-h"><b>用户账号</b><span class="sub">共 ' + d.items.length + ' 个</span><button class="btn sm" onclick="App.addUser()">＋ 新增用户</button></div>' +
      '<div class="card-b" style="padding:0"><div class="table-wrap"><table class="table"><thead><tr><th>用户名</th><th>密码</th><th>显示名</th><th>角色</th><th>状态</th><th>客户数</th><th>最近登录</th><th>操作</th></tr></thead><tbody>' + rows + '</tbody></table></div></div></div>';
  }
  function addUser() {
    openModal('<div class="modal-h"><div><b>新增用户</b></div><button class="btn ghost sm" onclick="App.closeModal()">✕</button></div>' +
      '<form onsubmit="App.saveUser(event)"><div class="modal-b">' +
        '<div class="mfld"><label>用户名 *</label><input name="username"></div><div class="mfld"><label>显示名称</label><input name="display_name"></div>' +
        '<div class="mfld"><label>密码 *（≥6位）</label><input name="password" type="text"></div>' +
        '<div class="mfld"><label>角色</label><select name="role"><option value="sales">销售</option><option value="admin">管理员</option></select></div>' +
      '</div><div class="modal-f"><button type="button" class="btn ghost" onclick="App.closeModal()">取消</button><button class="btn" type="submit">创建</button></div></form>');
  }
  async function saveUser(e) {
    e.preventDefault(); var f = e.target;
    try { await api('/api/admin/users', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username: f.username.value, display_name: f.display_name.value, password: f.password.value, role: f.role.value }) }); closeModal(); toast('已创建'); adminUsers(); }
    catch (ex) { toast(ex.message, 'err'); }
  }
  async function editUser(id) {
    var d = await api('/api/admin/users'); var u = d.items.filter(function (x) { return x.user_id === id; })[0]; if (!u) return;
    openModal('<div class="modal-h"><div><b>编辑用户 · ' + esc(u.username) + '</b></div><button class="btn ghost sm" onclick="App.closeModal()">✕</button></div>' +
      '<form onsubmit="App.updateUser(event,' + id + ')"><div class="modal-b">' +
        '<div class="mfld"><label>显示名称</label><input name="display_name" value="' + esc(u.display_name) + '"></div>' +
        '<div class="mfld"><label>角色</label><select name="role"><option value="sales" ' + (u.role === 'sales' ? 'selected' : '') + '>销售</option><option value="admin" ' + (u.role === 'admin' ? 'selected' : '') + '>管理员</option></select></div>' +
      '</div><div class="modal-f"><button type="button" class="btn ghost" onclick="App.closeModal()">取消</button><button class="btn" type="submit">保存</button></div></form>');
  }
  async function updateUser(e, id) {
    e.preventDefault(); var f = e.target;
    try { await api('/api/admin/users/' + id, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ display_name: f.display_name.value, role: f.role.value }) }); closeModal(); toast('已保存'); adminUsers(); }
    catch (ex) { toast(ex.message, 'err'); }
  }
  async function resetPwd(id) {
    var p = prompt('输入新密码（至少6位）：'); if (!p) return;
    try { await api('/api/admin/users/' + id, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ password: p }) }); toast('密码已重置'); }
    catch (e) { toast(e.message, 'err'); }
  }
  async function toggleUser(id, active) {
    try { await api('/api/admin/users/' + id, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ status: active ? 'disabled' : 'active' }) }); toast('已更新'); adminUsers(); }
    catch (e) { toast(e.message, 'err'); }
  }
  async function delUser(id) {
    if (!confirm('删除该用户？其名下客户将转移给当前管理员。')) return;
    try { await api('/api/admin/users/' + id, { method: 'DELETE' }); toast('已删除'); adminUsers(); }
    catch (e) { toast(e.message, 'err'); }
  }

  async function adminBatches() {
    var body = $('#adminBody'); var d;
    try { d = await api('/api/batches'); } catch (e) { body.innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; return; }
    var rows = d.items.map(function (b) {
      var act = b.status === 'deleted' ? '<span class="mini muted">—</span>'
        : '<button class="btn danger sm" onclick="App.deleteBatch(' + b.batch_id + ')">删除</button>';
      return '<tr><td>#' + b.batch_id + '</td><td class="mini">' + esc(short(b.filename, 34)) + '</td><td>' + b.total_rows + '</td><td>+' + b.inserted + '</td><td>' + b.updated + '</td><td>' + b.skipped + '</td><td class="mini">' + esc(b.owner_name || '') + '</td><td class="mini">' + esc(dt(b.uploaded_at)) + '</td><td>' + batchStatusPill(b.status) + '</td><td>' + act + '</td></tr>';
    }).join('') || '<tr><td colspan="10" class="empty">暂无</td></tr>';
    body.innerHTML = '<div class="card"><div class="card-b" style="padding:0"><div class="table-wrap"><table class="table"><thead><tr><th>批次</th><th>文件名</th><th>行数</th><th>新增</th><th>更新</th><th>跳过</th><th>上传人</th><th>时间</th><th>状态</th><th>操作</th></tr></thead><tbody>' + rows + '</tbody></table></div></div></div>';
  }
  function deleteBatch2(id) { return deleteBatch(id); }

  async function adminSettings() {
    var body = $('#adminBody'); var rr;
    try { rr = await api('/api/settings/recommend'); } catch (e) { body.innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; return; }
    var r = rr.rules;
    window.__recGrades = (r.include_grades || []).slice();
    body.innerHTML = '<div class="grid2"><div class="card"><div class="card-h"><b>推荐规则</b><span class="sub">仅对当前账号生效</span></div><div class="card-b">' +
      '<div class="setrow"><div class="lab"><b>距最后沟通 ≥ 天数</b></div><input class="num" id="rDays" type="number" value="' + r.last_contact_days + '"></div>' +
      '<div class="setrow"><div class="lab"><b>包含分级</b></div><div class="chips">' + ['A', 'B', 'C', 'D'].map(function (g) { return '<span class="chip ' + ((r.include_grades || []).indexOf(g) >= 0 ? 'on' : '') + '" data-g="' + g + '" onclick="App.pickRuleGrade(this)">' + g + '</span>'; }).join('') + '</div></div>' +
      '<div class="setrow"><div class="lab"><b>每日上限</b></div><input class="num" id="rLimit" type="number" value="' + r.daily_limit + '"></div>' +
      '<div class="setrow"><div class="lab"><b>排除无电话</b></div><div class="toggle ' + (r.exclude_no_phone ? 'on' : '') + '" id="rNoPhone" onclick="App.toggleRule(this)"></div></div>' +
      '<div class="setrow" style="border:0"><div class="lab"><b>包含从未联系</b></div><div class="toggle ' + (r.include_never_contact ? 'on' : '') + '" id="rNever" onclick="App.toggleRule(this)"></div></div>' +
      '<button class="btn" style="width:100%;justify-content:center;margin-top:12px" onclick="App.saveRules()">保存规则</button></div></div>' +
      '<div class="card"><div class="card-h"><b>系统信息</b></div><div class="card-b"><div class="kv"><div class="k">数据备份</div><div class="v">建议定期备份 data/crm.db</div></div><div class="kv"><div class="k">模板下载</div><div class="v"><a href="/api/template?mode=two_sheet">两Sheet模板</a> · <a href="/api/template?mode=wide">宽表模板</a></div></div><div class="kv" style="border:0"><div class="k">技术栈</div><div class="v">FastAPI + SQLite + OpenPyXL</div></div></div></div></div>';
  }
  async function adminTags() {
    var body = $('#adminBody'); var d;
    try { d = await api('/api/tags'); } catch (e) { body.innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; return; }
    var items = d.items || [];
    var rows = items.map(function (t) {
      return '<tr><td><span class="tag-chip">' + esc(t.name) + '</span></td><td>' + (t.usage || 0) + ' 位客户</td>' +
        '<td><button class="btn danger sm" onclick="App.delTag(' + t.tag_id + ',\'' + esc(t.name) + '\')">删除</button></td></tr>';
    }).join('') || '<tr><td colspan="3" class="empty">暂无标签</td></tr>';
    body.innerHTML = '<div class="card"><div class="card-h"><b>备选标签</b><span class="sub">共 ' + items.length + ' 个 · 删除标签会同时从所有客户移除</span>' +
      '<button class="btn sm" onclick="App.addTag()">＋ 新增标签</button></div>' +
      '<div class="card-b" style="padding:0"><div class="table-wrap"><table class="table"><thead><tr><th>标签</th><th>使用情况</th><th>操作</th></tr></thead><tbody>' + rows + '</tbody></table></div></div></div>';
  }
  function addTag() {
    openModal('<div class="modal-h"><div><b>新增标签</b></div><button class="btn ghost sm" onclick="App.closeModal()">✕</button></div>' +
      '<form onsubmit="App.saveTag(event)"><div class="modal-b"><div class="mfld full"><label>标签名称 *</label><input name="name" placeholder="如：已加微信"></div></div>' +
      '<div class="modal-f"><button type="button" class="btn ghost" onclick="App.closeModal()">取消</button><button class="btn" type="submit">创建</button></div></form>');
  }
  async function saveTag(e) {
    e.preventDefault();
    var nm = e.target.name.value.trim();
    if (!nm) return toast('标签名不能为空', 'err');
    try { await api('/api/tags', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: nm }) }); closeModal(); toast('已创建'); adminTags(); }
    catch (ex) { toast(ex.message, 'err'); }
  }
  async function delTag(id, name) {
    if (!confirm('删除标签「' + name + '」？该标签会从所有客户上移除。')) return;
    try { await api('/api/tags/' + id, { method: 'DELETE' }); toast('已删除'); adminTags(); } catch (e) { toast(e.message, 'err'); }
  }

  async function adminBackups() {
    var body = $('#adminBody'); var d;
    try { d = await api('/api/admin/backups'); } catch (e) { body.innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; return; }
    var items = d.items || [];
    var latestAge = items.length ? (Date.now() / 1000 - items[0].mtime) / 3600 : null;
    var warn = (!items.length) || latestAge > 24;
    var rows = items.map(function (b) {
      return '<tr><td>' + esc(b.name) + '</td><td>' + fmtSize(b.size) + '</td><td class="mini">' + new Date(b.mtime * 1000).toLocaleString() + '</td>' +
        '<td><div class="rowact"><a class="btn sm" href="/api/admin/backups/' + encodeURIComponent(b.name) + '">下载到本地</a>' +
        '<button class="btn danger sm" onclick="App.deleteBackup(\'' + b.name + '\')">删除</button></div></td></tr>';
    }).join('') || '<tr><td colspan="4" class="empty">暂无备份</td></tr>';
    body.innerHTML =
      '<div class="backup-banner ' + (warn ? 'warn' : 'ok') + '">' + (warn ? '⚠️ 建议立即备份并下载到本地保存。' : '✅ 备份正常。') +
        ' 服务器每日 02:00 自动备份（保留最近 ' + d.keep + ' 份），建议定期把备份文件下载到本机。</div>' +
      '<div class="card"><div class="card-h"><b>数据备份文件</b><span class="sub">目录：' + esc(d.dir) + '</span>' +
        '<button class="btn sm" onclick="App.createBackup()">＋ 立即备份</button></div>' +
      '<div class="card-b" style="padding:0"><div class="table-wrap"><table class="table"><thead><tr><th>备份文件</th><th>大小</th><th>时间</th><th>操作</th></tr></thead><tbody>' + rows + '</tbody></table></div></div></div>';
    var auto = null;
    try { auto = await api('/api/admin/backups/auto'); } catch (e) { auto = null; }
    if (auto) {
      var arows = (auto.items || []).slice(0, 50).map(function (a) {
        return '<tr><td>' + esc(a.label) + '</td><td class="mini">' + esc(a.name) + '</td><td>' + fmtSize(a.size) + '</td><td class="mini">' + new Date(a.mtime * 1000).toLocaleString() + '</td>' +
          '<td><a class="btn sm" href="/api/admin/backups/auto/' + encodeURIComponent(a.name) + '">下载到本地</a></td></tr>';
      }).join('') || '<tr><td colspan="5" class="empty">暂无自动备份（每次导入 / 删除批次时自动生成）</td></tr>';
      body.innerHTML += '<div class="card" style="margin-top:14px"><div class="card-h"><b>导入 / 删除批次自动备份</b><span class="sub">独立保存 · 最近 ' + auto.keep + ' 份 · 不受批次删除影响</span></div>' +
        '<div class="card-b" style="padding:0"><div class="table-wrap"><table class="table"><thead><tr><th>类型</th><th>文件</th><th>大小</th><th>时间</th><th>操作</th></tr></thead><tbody>' + arows + '</tbody></table></div></div></div>';
    }
  }
  async function createBackup() { try { var d = await api('/api/admin/backups', { method: 'POST' }); toast('已创建备份：' + d.name); adminBackups(); } catch (e) { toast(e.message, 'err'); } }
  async function deleteBackup(name) { if (!confirm('删除该备份文件？')) return; try { await api('/api/admin/backups/' + encodeURIComponent(name), { method: 'DELETE' }); toast('已删除'); adminBackups(); } catch (e) { toast(e.message, 'err'); } }

  async function adminLogs() {
    var body = $('#adminBody'); var d;
    try { d = await api('/api/admin/logs'); } catch (e) { body.innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; return; }
    var rows = d.items.map(function (l) { return '<tr><td class="mini">' + esc(dt(l.created_at)) + '</td><td>' + esc(l.display_name || l.username || '') + '</td><td><span class="pill">' + esc(l.action) + '</span></td><td class="mini">' + esc(l.target_table || '') + ' ' + esc(l.target_id || '') + '</td><td class="mini muted">' + esc(short(l.detail || '', 60)) + '</td></tr>'; }).join('') || '<tr><td colspan="5" class="empty">暂无</td></tr>';
    body.innerHTML = '<div class="card"><div class="card-b" style="padding:0"><div class="table-wrap"><table class="table"><thead><tr><th>时间</th><th>操作人</th><th>动作</th><th>对象</th><th>详情</th></tr></thead><tbody>' + rows + '</tbody></table></div></div></div>';
  }


  /* ---------------- 附件 / 导出 / 统计报表 ---------------- */
  async function uploadCommFiles(commId, fileList) {
    var fd = new FormData();
    for (var i = 0; i < fileList.length; i++) fd.append('files', fileList[i]);
    await api('/api/communications/' + encodeURIComponent(commId) + '/attachments', { method: 'POST', body: fd });
    toast('附件已上传');
  }
  function uploadAttach(commId) {
    var inp = document.createElement('input'); inp.type = 'file'; inp.multiple = true;
    inp.onchange = async function () {
      if (!inp.files || !inp.files.length) return;
      try { await uploadCommFiles(commId, inp.files); refreshAfterCommChange(); }
      catch (e) { toast(e.message, 'err'); }
    };
    inp.click();
  }
  async function deleteAttach(aid) {
    if (!confirm('删除该附件？')) return;
    try { await api('/api/attachments/' + aid, { method: 'DELETE' }); toast('附件已删除'); refreshAfterCommChange(); }
    catch (e) { toast(e.message, 'err'); }
  }
  function exportCustomerComms(cid) { window.location = withOwner('/api/customers/' + encodeURIComponent(cid) + '/communications/export'); toast('正在导出沟通记录…'); }
  function exportComms() { window.location = withOwner('/api/export-communications?' + qs(Object.assign({ scope: 'filtered' }, state.filters))); toast('正在导出沟通记录…'); }

  function exportContacted(kind) {
    var q = (kind === 'today')
      ? { scope: 'filtered', contacted_on: (new Date()).toISOString().slice(0, 10) }
      : { scope: 'filtered', contacted_month: (new Date()).toISOString().slice(0, 7) };
    window.location = withOwner('/api/export-standard?' + qs(q));
    toast('正在导出' + (kind === 'today' ? '今日' : '本月') + '联系客户标准表…');
  }
  /* ---------------- 今日联系客户（每日推荐页入口） ---------------- */
  async function renderToday(silent) {
    var el = $('#view-today'); if (!el) return;
    silent = enterView(el, silent);
    el.dataset.rendered = '1';
    if (!silent) el.innerHTML = '<div class="empty">加载中…</div>';
    var d;
    try { d = await api('/api/reports/contacted-today'); } catch (e) { el.innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; return; }
    var kpisHtml = '<div class="kpis" style="margin-bottom:14px">' +
        kpi('#eaf0fe', '#2463eb', 'users', d.count, '今日联系客户', '当天有沟通记录的客户', '#2463eb') +
        kpi('#fff4e5', '#f79009', 'calendar', d.date, '统计日期', '本地时区', '#f79009') +
      '</div>';
    var rowsHtml = (d.items || []).map(function (r) {
      var comms = (r.today_comms || []).map(function (m) {
        return '<div class="mini" style="line-height:1.5"><b>第 ' + m.round_number + ' 轮</b> <span class="muted">' + esc(m.communication_date || '') + '</span> · ' + esc(short(m.content || '—', 56)) + '</div>';
      }).join('') || '<span class="mini muted">—</span>';
      return '<tr id="trow-' + esc(r.customer_id) + '"><td><button class="link" onclick="App.openCustomer(\'' + esc(r.customer_id) + '\')">' + esc(short(r.customer_name, 20)) + '</button><div class="mini muted">' + esc(r.customer_id) + '</div></td>' +
        '<td><span class="cell-strong">' + esc(short(r.customer_unit || '—', 26)) + '</span></td>' +
        '<td><span class="cell-strong">' + esc(r.phone_raw || '—') + '</span></td>' +
        '<td class="mini">' + esc((r.province || '—') + ' · ' + (r.city || '未填')) + '</td>' +
        '<td>' + gp(r.grade) + '</td>' +
        '<td>' + comms + '</td>' +
        '<td><b>' + (r.today_count || 0) + '</b> 条</td></tr>';
    }).join('') || '<tr><td colspan="7" class="empty">今日暂无联系记录</td></tr>';
    var fullHtml = kpisHtml +
      '<div class="card"><div class="card-h"><b>今日联系客户清单</b><span class="sub">与「统计报表 → 今日联系客户 → 下载」为同一份标准表</span>' +
        '<div style="display:flex;gap:8px;align-items:center"><button class="btn sm" onclick="App.exportContacted(\'today\')">下载标准表</button>' +
        '<button class="btn ghost sm" onclick="App.nav(\'reports\')">统计报表</button></div></div>' +
        '<div class="card-b" style="padding:0"><div class="table-wrap"><table class="table"><thead><tr><th>客户名称</th><th>客户单位</th><th>联系电话</th><th>省 / 市</th><th>分级</th><th>今日沟通内容</th><th>今日条数</th></tr></thead><tbody id="todayRows">' + rowsHtml + '</tbody></table></div></div></div>';
    if (silent && el.children.length >= 2 && $('#todayRows')) {
      var tk = $('#view-today .kpis');
      var tsrc = _toDiv(kpisHtml).firstElementChild;
      if (tk && tsrc) patchChildren(tk, tsrc.innerHTML); else el.innerHTML = fullHtml;
      patchRows($('#todayRows'), rowsHtml);
    } else el.innerHTML = fullHtml;
  }

  async function renderReports(silent) {
    var el = $('#view-reports');
    silent = enterView(el, silent);
    el.dataset.rendered = '1';
    if (!silent) el.innerHTML = '<div class="empty">加载中…</div>';
    var d;
    try { d = await api('/api/reports'); } catch (e) { el.innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; return; }
    function hbars(list) {
      if (!list || !list.length) return '<div class="empty">暂无数据</div>';
      var max = Math.max.apply(null, list.map(function (x) { return x.v; }).concat([1]));
      return list.map(function (x) { return '<div class="hbar"><span class="hb-k">' + esc(x.k) + '</span><span class="hb-track"><i style="width:' + Math.round(x.v / max * 100) + '%"></i></span><b>' + x.v + '</b></div>'; }).join('');
    }
    function bars(list) {
      if (!list || !list.length) return '<div class="empty">暂无数据</div>';
      var max = Math.max.apply(null, list.map(function (x) { return x.v; }).concat([1]));
      return list.map(function (x) { var h = Math.max(6, Math.round(x.v / max * 140)); return '<div class="bar"><span class="bar-val">' + x.v + '</span><i style="height:' + h + 'px"></i><em>' + esc(String(x.k).slice(-2)) + '</em></div>'; }).join('');
    }
    function mtFmt(v) {
      v = Number(v) || 0;
      var a = Math.abs(v);
      if (a >= 10000) return (v / 10000).toFixed(1) + '万';
      if (a >= 100) return String(Math.round(v));
      if (a >= 10) return String(Math.round(v * 10) / 10);
      return String(Math.round(v * 100) / 100);
    }
    function mtChart(list, series, total) {
      var rows = list || [];
      var max = 1;
      rows.forEach(function (r) { series.forEach(function (s2) { var v = Number(r[s2.key] || 0); if (v > max) max = v; }); });
      var minw = series.length * 34;
      var body = rows.length ? rows.map(function (r) {
        var cols = series.map(function (s2) {
          var v = Number(r[s2.key] || 0);
          var h = Math.max(3, Math.round(v / max * 108));
          return '<div class="mcol"><span class="mval" style="color:' + (s2.lc || s2.color) + '">' + mtFmt(v) + '</span>' +
            '<i style="height:' + h + 'px;background:' + s2.color + '" title="' + esc(r.k + ' ' + s2.label + '：¥' + v.toFixed(2)) + '"></i></div>';
        }).join('');
        return '<div class="mgroup" style="min-width:' + minw + 'px"><div class="mcols">' + cols + '</div><em>' + esc(String(r.k).slice(-2)) + '月</em></div>';
      }).join('') : '<div class="empty">暂无销售数据</div>';
      var legend = '<div class="mle">' + series.map(function (s2) {
        return '<span><i class="sw" style="background:' + s2.color + '"></i>' + s2.label + '</span>';
      }).join('') + '</div>';
      var foot = '<div class="mfoot">' + series.map(function (s2) {
        return '<span>' + s2.label + '<b>¥' + Number((total || {})[s2.key] || 0).toLocaleString('zh-CN', { maximumFractionDigits: 2 }) + '</b></span>';
      }).join('') + '</div>';
      return legend + '<div class="mbars">' + body + '</div>' + foot;
    }
    var g = {}; (d.grade || []).forEach(function (x) { g[x.k] = x.v; });
    var tot = (d.grade || []).reduce(function (s, x) { return s + x.v; }, 0);
    var gd = d.grade_delta || {};
    function pctText(v) { var p = tot ? (v / tot * 100) : 0; return (p >= 10 ? Math.round(p) : Math.round(p * 10) / 10) + '%'; }
    function deltaPart(o, pre) {
      var up = (o && o.up) || 0, down = (o && o.down) || 0, net = up - down;
      var tip = pre + '升级 +' + up + ' / 降级 -' + down;
      if (!net) return '<span class="gdelta zero" title="' + tip + '">' + pre + ' 0</span>';
      return '<span class="gdelta ' + (net > 0 ? 'up' : 'down') + '" title="' + tip + '">' + pre + ' ' + (net > 0 ? '+' : '') + net + '</span>';
    }
    function gradeLegend(color, key, label, n) {
      return '<div class="row"><span class="sw" style="background:' + color + '"></span>' + label +
        '<b>' + n + '</b><span class="gpct">' + pctText(n) + '</span>' +
        '<span class="gds">' + deltaPart((gd.today || {})[key], '今日') + deltaPart((gd.month || {})[key], '本月') + '</span></div>';
    }
    var donutParts = [{ k: 'A', v: g.A || 0, c: '#e5484d' }, { k: 'B', v: g.B || 0, c: '#f79009' }, { k: 'C', v: g.C || 0, c: '#2463eb' }, { k: 'D', v: g.D || 0, c: '#c7cfdb' }];
    var _acc = 0;
    donutParts.forEach(function (p2) {
      var frac = tot ? p2.v / tot : 0;
      var ang = (-90 + 360 * (_acc + frac / 2)) * Math.PI / 180;
      p2.lx = 80 + 62 * Math.cos(ang); p2.ly = 80 + 62 * Math.sin(ang);
      _acc += frac;
    });
    var donut = svgDonut(donutParts, tot, '客户');
    var top = (d.top_customers || []).map(function (r) { return '<tr><td><button class="link" onclick="App.openCustomer(\'' + r.customer_id + '\')">' + esc(short(r.customer_name, 20)) + '</button></td><td>' + gp(r.grade) + '</td><td>' + r.v + ' 次</td></tr>'; }).join('') || '<tr><td colspan="3" class="empty">暂无</td></tr>';
    setView(el,
      '<div class="kpis" style="margin-bottom:14px">' +
        '<div class="kpi"><div class="ico" style="background:#eaf0fe;color:#2463eb">' + iconSvg('calendar') + '</div>' +
          '<div style="flex:1;min-width:0"><div class="v">' + (d.today_contacted || 0) + '</div>' +
            '<div class="l">今日联系的客户（' + esc(d.today || '') + '）</div>' +
            '<div class="d" style="color:#2463eb">当天有沟通记录</div></div>' +
          '<button class="btn sm" onclick="App.exportContacted(\'today\')">下载</button></div>' +
        '<div class="kpi"><div class="ico" style="background:#f1eefe;color:#7a5af8">' + iconSvg('chart') + '</div>' +
          '<div style="flex:1;min-width:0"><div class="v">' + (d.month_contacted || 0) + '</div>' +
            '<div class="l">本月联系的客户（' + esc(d.month || '') + '）</div>' +
            '<div class="d" style="color:#7a5af8">当月有沟通记录</div></div>' +
          '<button class="btn sm" onclick="App.exportContacted(\'month\')">下载</button></div>' +
      '</div>' +
      '<div class="kpis" style="margin-bottom:14px">' +
        kpi('#eaf0fe', '#2463eb', 'users', d.kpis.total_customers, '客户总数', '在库客户', '#2463eb') +
        kpi('#f1eefe', '#7a5af8', 'phone', d.kpis.total_communications, '沟通记录总数', '累计', '#7a5af8') +
        kpi('#eafaf3', '#12b76a', 'chart', d.kpis.avg_comm, '平均沟通次数', '有沟通客户维度', '#12b76a') +
        kpi('#fff4e5', '#f79009', 'users', d.kpis.no_comm_customers, '无沟通客户', '待激活', '#f79009') +
      '</div>' +
      '<div class="grid2" style="margin-top:14px"><div class="card"><div class="card-h"><b>沟通趋势（按月）</b></div><div class="card-b"><div class="bars">' + bars(d.trend) + '</div></div></div>' +
        '<div class="card"><div class="card-h"><b>客户分级分布</b><span class="sub">共 ' + tot + ' 位</span></div><div class="card-b" style="display:flex;align-items:center;gap:24px;flex-wrap:wrap">' + donut + '<div class="legend legend-g">' + gradeLegend('#e5484d', 'A', 'A 级', g.A || 0) + gradeLegend('#f79009', 'B', 'B 级', g.B || 0) + gradeLegend('#2463eb', 'C', 'C 级', g.C || 0) + gradeLegend('#c7cfdb', 'D', 'D 级', g.D || 0) + '</div></div></div></div>' +
      '<div class="grid2" style="margin-top:14px"><div class="card"><div class="card-h"><b>销售 / 回款 / 未回款（按月）</b><span class="sub">按客户合同日期归月；回款=当月合同明细已收金额</span></div><div class="card-b">' +
        mtChart(d.sales_trend, [{ key: 'sales', label: '销售金额', color: '#2463eb', lc: '#1746b8' }, { key: 'receive', label: '回款金额', color: '#12b76a', lc: '#0b8552' }, { key: 'unpaid', label: '未回款金额', color: '#f79009', lc: '#b35c00' }], d.sales_trend_total) + '</div></div>' +
        '<div class="card"><div class="card-h"><b>利润 / 应发提成（按月）</b><span class="sub">按客户合同日期归月</span></div><div class="card-b">' +
        mtChart(d.sales_trend, [{ key: 'profit', label: '利润', color: '#7a5af8', lc: '#5636d6' }, { key: 'commission', label: '应发提成', color: '#e5484d', lc: '#c0282d' }], d.sales_trend_total) + '</div></div></div>' +
      '<div class="grid2" style="margin-top:14px"><div class="card"><div class="card-h"><b>省份分布</b></div><div class="card-b">' + hbars(d.province) + '</div></div><div class="card"><div class="card-h"><b>沟通次数分布</b></div><div class="card-b">' + hbars(d.comm_dist) + '</div></div></div>' +
      '<div class="grid2" style="margin-top:14px"><div class="card"><div class="card-h"><b>通话结果分布</b></div><div class="card-b">' + hbars(d.contact_result) + '</div></div><div class="card"><div class="card-h"><b>距最后沟通天数分布</b></div><div class="card-b">' + hbars(d.gap_dist) + '</div></div></div>' +
      '<div class="grid2" style="margin-top:14px"><div class="card"><div class="card-h"><b>客户来源分布</b></div><div class="card-b">' + hbars(d.source) + '</div></div><div class="card"><div class="card-h"><b>沟通最活跃客户 TOP</b></div><div class="card-b" style="padding:0"><div class="table-wrap"><table class="table"><thead><tr><th>客户</th><th>分级</th><th>沟通次数</th></tr></thead><tbody>' + top + '</tbody></table></div></div></div></div>', silent);
  }

  /* ---------------- 销售明细（客户 → 订单 → 商品） ---------------- */
  var SALE_COMPUTED = ['purchase_price', 'sale_price', 'sale_amount', 'profit', 'commission_payable', 'commission_remaining'];
  var SALE_REQUIRED = ['customer_id', 'product_no', 'product_name', 'market_price', 'purchase_discount', 'sale_discount', 'contract_date'];
  var SALE_DATE_FIELDS = ['contract_date', 'ship_date', 'invoice_apply_date', 'invoice_date', 'receive_date', 'rebate_apply_date'];
  var SALE_NUM_FIELDS = ['market_price', 'quantity', 'purchase_discount', 'sale_discount', 'receive_amount', 'commission_paid', 'high_invoice_amount', 'rebate_payable', 'extra_freight', 'total_commission'];
  var SALE_COLS = [
    { key: 'province', label: '省份' },
    { key: 'customer_name', label: '客户名称' },
    { key: 'status', label: '状态' },
    { key: 'instrument_model', label: '仪器型号' },
    { key: 'contract_date', label: '客户合同日期' },
    { key: 'product_no', label: '产品货号' },
    { key: 'product_name', label: '产品名' },
    { key: 'market_price', label: '市场价' },
    { key: 'quantity', label: '数量' },
    { key: 'purchase_discount', label: '采购折扣' },
    { key: 'purchase_price', label: '采购价' },
    { key: 'sale_discount', label: '销售折扣' },
    { key: 'sale_price', label: '销售单价' },
    { key: 'sale_amount', label: '销售金额' },
    { key: 'lead_time', label: '货期' },
    { key: 'ship_date', label: '发货时间' },
    { key: 'tracking_number', label: '物流单号' },
    { key: 'invoice_apply_date', label: '申请开票日期' },
    { key: 'invoice_date', label: '开票日期' },
    { key: 'receive_date', label: '收款日期' },
    { key: 'receive_amount', label: '收款金额' },
    { key: 'profit', label: '利润' },
    { key: 'commission_payable', label: '应发提成' },
    { key: 'commission_month', label: '提成应发月份' },
    { key: 'commission_paid', label: '已发提成' },
    { key: 'commission_remaining', label: '剩余应发提成' },
    { key: 'total_commission', label: '总提成' },
    { key: 'high_invoice_amount', label: '高开票金额' },
    { key: 'rebate_payable', label: '应返佣' },
    { key: 'rebate_apply_date', label: '返佣申请日期' },
    { key: 'rebate_form', label: '返佣形式' },
    { key: 'extra_freight', label: '另支付运费' },
    { key: 'engineer', label: '关联工程师' },
    { key: 'remark', label: '备注' }
  ];
  var SALE_LABEL = (function () { var o = {}; SALE_COLS.forEach(function (c) { o[c.key] = c.label; }); return o; })();
  var _saleCust = null, _saleCalcKeep = {}, _saleImportCheck = null, _saleCtx = null;

  function defaultSaleCols() { var o = {}; SALE_COLS.forEach(function (c) { o[c.key] = true; }); return o; }
  function loadSaleCols() {
    try {
      var raw = localStorage.getItem('crm_sales_cols_v1');
      if (raw) {
        var o = JSON.parse(raw), d = defaultSaleCols();
        SALE_COLS.forEach(function (c) { if (typeof o[c.key] === 'boolean') d[c.key] = o[c.key]; });
        return d;
      }
    } catch (e) { }
    return defaultSaleCols();
  }
  function saveSaleCols() { try { localStorage.setItem('crm_sales_cols_v1', JSON.stringify(state.sales.cols)); } catch (e) { } }
  function saleNum(v) {
    if (v === null || v === undefined || v === '') return '—';
    var n = Number(v);
    if (!isFinite(n)) return esc(v);
    return (Math.round(n * 100) / 100).toLocaleString('zh-CN', { maximumFractionDigits: 2 });
  }
  function saleMissing(r, key) {
    if (SALE_REQUIRED.indexOf(key) < 0) return false;
    if (key === 'customer_id') return !r.customer_id;
    var v = r[key];
    return v === null || v === undefined || String(v).trim() === '';
  }
  function saleTagChips(tags, cls) {
    tags = tags || [];
    if (!tags.length) return '';
    return tags.map(function (t) { return '<span class="tag-chip ' + (cls || '') + '">' + esc(t) + '</span>'; }).join(' ');
  }
  function saleCell(key, r) {
    if (key === 'customer_name') {
      var nm = r.customer_name || '';
      var cls2 = r.customer_id ? '' : ' req-missing';
      return '<button class="link' + cls2 + '" title="查看该客户信息与沟通记录" onclick="event.stopPropagation();App.saleGotoCustomer(\'' + esc(r.customer_id || '') + '\')">' + esc(short(nm || '未关联', 22)) + '</button>' +
        (r.customer_id ? '<div class="mini muted">' + esc(r.customer_id) + '</div>' : '');
    }
    if (key === 'status') {
      var st = r.status || '正常';
      return '<select class="td-status ' + (st === '退货' ? 'wait' : 'done') + '" ' + (isScoped() ? 'disabled' : '') + ' onchange="App.saveSaleField(' + r.sale_id + ',\'status\',this.value)">' +
        ['正常', '退货'].map(function (x) { return '<option ' + (st === x ? 'selected' : '') + '>' + x + '</option>'; }).join('') + '</select>';
    }
    if (SALE_COMPUTED.indexOf(key) >= 0) {
      var cval = saleNum(r[key]);
      var extra = '';
      if (key === 'sale_amount' && r.receive_mismatch) extra = ' <span class="sale-mismatch-tag" title="收款金额与销售金额不一致">!</span>';
      if (isScoped()) return '<span class="sale-computed">' + cval + '</span>' + extra;
      return '<span class="sale-computed editable" title="点击修改（按输入反向推算）" onclick="event.stopPropagation();App.editSaleField(' + r.sale_id + ',\'' + key + '\',this)">' + cval + '</span>' + extra;
    }
    var val = r[key];
    var txt;
    if (key === 'receive_amount') {
      txt = saleNum(val);
      if (r.receive_mismatch) return '<span class="editable sale-mismatch" title="收款金额与销售金额不一致" onclick="event.stopPropagation();App.editSaleField(' + r.sale_id + ',\'' + key + '\',this)">' + txt + '</span>';
    } else if (key === 'ship_date') {
      if (val) txt = esc(String(val).slice(0, 10));
      else if (r.tracking_number) txt = '<span class="sale-warn" title="已填物流单号但缺发货时间">缺物流时间</span>';
      else txt = '—';
    } else if (key === 'tracking_number') {
      if (val) txt = esc(String(val));
      else if (r.ship_date) txt = '<span class="sale-warn" title="已填发货时间但缺物流单号">缺物流单号</span>';
      else txt = '—';
    } else if (SALE_DATE_FIELDS.indexOf(key) >= 0) {
      txt = val ? esc(String(val).slice(0, 10)) : '—';
    } else if (SALE_NUM_FIELDS.indexOf(key) >= 0) {
      txt = saleNum(val);
    } else {
      txt = (val === null || val === undefined || val === '') ? '—' : esc(String(val));
    }
    var missing = saleMissing(r, key) ? ' req-missing' : '';
    if (isScoped()) return '<span class="' + missing + '">' + txt + '</span>';
    return '<span class="editable' + missing + '" title="点击修改" onclick="event.stopPropagation();App.editSaleField(' + r.sale_id + ',\'' + key + '\',this)">' + txt + '</span>';
  }
  function saleVisibleCols() { return SALE_COLS.filter(function (c) { return state.sales.cols[c.key]; }); }

  /* ---------- 树渲染：客户 → 订单 → 商品 ---------- */
  function saleCustRowHtml(g, idx) {
    var cid = g.customer_id || '';
    var ex = !!state.sales.expandedCusts[cid];
    var tags = saleTagChips(g.tags, 'tag-red');
    var money = function (v) { return v === null || v === undefined ? '—' : saleNum(v); };
    var row = '<tr class="cust-row sale-cust-row" id="salecust-' + esc(cid) + '" onclick="App.saleToggleCust(\'' + esc(cid) + '\', event)">' +
      '<td class="idx"></td>' +
      '<td class="idx"><span class="sale-caret">' + (ex ? '▾' : '▸') + '</span> ' + (idx + 1) + '</td>' +
      '<td><button class="link cname-btn" onclick="event.stopPropagation();App.saleGotoCustomer(\'' + esc(cid) + '\')">' + esc(short(g.customer_name || '未注明客户', 22)) + '</button> ' + tags +
        '<div class="mini muted">' + esc(cid) + '</div></td>' +
      '<td><span class="cell-strong">' + esc(short(g.customer_unit || '—', 26)) + '</span></td>' +
      '<td><span class="mini">' + esc(g.province || '—') + '</span></td>' +
      '<td><span class="pill">' + (g.order_count || 0) + ' 单</span> <span class="pill">' + (g.item_count || 0) + ' 件</span></td>' +
      '<td><span class="cell-strong">' + money(g.sale_amount) + '</span></td>' +
      '<td><span class="cell-strong">' + money(g.receive_amount) + '</span></td>' +
      '<td><span class="cell-strong nowrap">' + (g.last_contract_date ? esc(g.last_contract_date) : '—') + '</span></td>' +
      '<td><span class="row-toggle-tip">' + (ex ? '收起' : '点击行展开订单') + ' ▾</span>' +
        (isScoped() ? '' : ' <button class="btn ghost sm" onclick="event.stopPropagation();App.saleNewOrderFor(\'' + esc(cid) + '\',\'' + esc((g.customer_name || '').replace(/'/g, '')) + '\')">+ 订单</button>') +
        '</td></tr>';
    var detail = '<tr class="cust-detail sale-cust-detail' + (ex ? '' : ' hidden') + '"><td colspan="10"><div class="cust-panel sale-orders">' +
      (ex ? saleOrdersHtml(g) : '') + '</div></td></tr>';
    return row + detail;
  }
  function saleOrdersHtml(g) {
    var orders = g.orders || [];
    if (!orders.length) return '<div class="empty">该客户暂无关联订单</div>';
    return orders.map(function (o) {
      var oid = o.order_id;
      var ex = !!state.sales.expandedOrders[oid];
      var tags = saleTagChips(o.tags, 'tag-red');
      var cid = o.customer_id || g.customer_id || '';
      var cname = (o.customer_name || g.customer_name || '').replace(/'/g, '');
      var head = '<div class="sale-order-head" onclick="App.saleToggleOrder(' + oid + ', event)">' +
        '<span class="sale-caret">' + (ex ? '▾' : '▸') + '</span>' +
        '<b class="sale-order-no">' + esc(o.order_no || ('订单 #' + oid)) + '</b>' +
        '<span class="mini muted">' + esc(String(o.created_at || '').slice(0, 10)) + '</span>' +
        '<span class="pill">' + (o.item_count || 0) + ' 件商品</span>' +
        '<div style="flex:1"></div>' +
        (isScoped() ? '' :
          '<button class="btn ghost sm" onclick="event.stopPropagation();App.saleAddItem(' + oid + ',\'' + esc(cid) + '\',\'' + esc(cname) + '\')">+ 商品</button>' +
          '<button class="btn ghost sm" onclick="event.stopPropagation();App.saleEditOrder(' + oid + ')">编辑订单</button>' +
          '<button class="btn ghost sm" onclick="event.stopPropagation();App.saleDelOrder(' + oid + ')">删除订单</button>') +
        '</div>';
      var tagline = '<div class="sale-order-tags">标签：' + (tags || '<span class="mini muted">无</span>') +
        ' <span class="mini muted">· 订单备注：' + (o.remark ? esc(o.remark) : '—') + '</span></div>';
      return '<div class="sale-order" id="saleord-' + oid + '">' + head + tagline + (ex ? saleItemsTableHtml(o, oid) : '') + '</div>';
    }).join('');
  }
  function saleItemsTableHtml(o, oid) {
    var visible = saleVisibleCols();
    var ths = '<th class="idx"><input type="checkbox" title="全选本订单商品" onchange="App.saleSelOrder(this,' + oid + ')"></th><th class="idx">序号</th>' +
      visible.map(function (c) { return '<th>' + c.label + '</th>'; }).join('') + '<th>操作</th>';
    var rows = '';
    (o.items || []).forEach(function (r, i) {
      var alt = (i % 2 === 1) ? ' alt' : '';
      var tds = '<td class="idx"><input type="checkbox" class="sale-check" data-id="' + r.sale_id + '" ' + (state.sales.sel[r.sale_id] ? 'checked' : '') + ' onchange="App.saleSel(this)"></td>' +
        '<td class="idx">' + (i + 1) + '</td>' +
        visible.map(function (c) { return '<td>' + saleCell(c.key, r) + '</td>'; }).join('') +
        '<td>' + (isScoped() ? '<span class="mini muted">只读</span>' :
          '<button class="btn ghost sm" onclick="event.stopPropagation();App.saleEdit(' + r.sale_id + ')">编辑</button> ' +
          '<button class="btn ghost sm" onclick="event.stopPropagation();App.saleDel(' + r.sale_id + ')">删除</button>') + '</td>';
      rows += '<tr class="cust-row sale-item-row' + alt + '" id="salerow-' + r.sale_id + '">' + tds + '</tr>';
      var ilt = (r.tags || []).filter(function (t) { return t !== '已发货'; });
      var warn = '';
      if (r.tracking_number && !r.ship_date) warn += ' <span class="sale-warn">缺物流时间</span>';
      if (r.ship_date && !r.tracking_number) warn += ' <span class="sale-warn">缺物流单号</span>';
      var tagPart = ilt.length ? ('标签：' + saleTagChips(ilt, 'tag-red') + ' ') : '';
      rows += '<tr class="sale-tagline"><td class="idx"></td><td class="idx"></td><td colspan="' + (visible.length + 1) + '">' +
        tagPart +
        '<span class="mini muted">' + (ilt.length ? '· ' : '') + (r.tracking_number ? '物流单号 ' + esc(r.tracking_number) : '未填物流单号') + '</span>' +
        (r.ship_date ? ' <span class="mini muted">· 发货时间 ' + esc(String(r.ship_date).slice(0, 10)) + '</span>' : '') +
        warn +
        (r.remark ? ' <span class="mini muted">· 备注 ' + esc(r.remark) + '</span>' : '') + '</td></tr>';
    });
    return '<div class="table-wrap"><table class="table sale-item-table"><thead><tr>' + ths + '</tr></thead><tbody>' + rows + '</tbody></table></div>';
  }
  function saleTreeHtml() {
    var groups = state.sales.groups || [];
    if (!groups.length) return '<div class="empty">没有符合条件的销售明细</div>';
    var rows = groups.map(function (g, i) { return saleCustRowHtml(g, i); }).join('');
    var ths = '<th class="idx"><input type="checkbox" title="全选本页商品" onchange="App.saleSelAll(this)"></th><th class="idx">序号</th>' +
      '<th>客户名称</th><th>客户单位</th><th>省份</th><th>订单 / 商品</th><th>销售金额</th><th>收款金额</th><th>最近合同日期</th><th>操作</th>';
    return '<div class="table-wrap"><table class="table sale-tree-table"><thead><tr>' + ths + '</tr></thead><tbody id="saleTreeRows">' + rows + '</tbody></table></div>';
  }
  function paintSaleTree() {
    var box = $('#saleTreeBox');
    if (!box) return;
    var html = saleTreeHtml();
    if (box.innerHTML !== html) box.innerHTML = html;
  }

  function saleColPanelHTML() {
    return '<span class="mini muted" style="margin-right:4px">显示列（默认全部显示）：</span>' + SALE_COLS.map(function (c) {
      return '<label class="colchk"><input type="checkbox" ' + (state.sales.cols[c.key] ? 'checked' : '') + ' onchange="App.saleSetCol(\'' + c.key + '\',this.checked)"> ' + c.label + '</label>';
    }).join('') + '<button class="btn soft sm" onclick="App.saleResetCols()" style="margin-left:auto">恢复默认显示</button>';
  }

  function buildSaleQuery() {
    var f = state.sales.filters;
    var q = { keyword: f.keyword, receive: f.receive, ship: f.ship, invoice: f.invoice, commission: f.commission, cmonth: f.cmonth, page: state.sales.page, size: state.sales.size };
    return withOwner('/api/sales/grouped?' + qs(q));
  }

  async function renderSales(silent) {
    var el = $('#view-sales');
    var force = silent === 'force';
    if (!force && !silent && enterView(el)) { loadSales(true); return; }
    if (force) silent = false;
    el.dataset.rendered = '1';
    if (!silent && !force) el.innerHTML = '<div class="empty">加载中…</div>';
    if (!state.sales.cols) state.sales.cols = loadSaleCols();
    if (!state.sales.meta) {
      try { state.sales.meta = await api(withOwner('/api/sales/meta')); }
      catch (e) { state.sales.meta = { customers: [], months: [], provinces: [] }; }
    }
    var m = state.sales.meta, f = state.sales.filters;
    var monthOpts = '<option value="">全部月份</option>' + (m.months || []).map(function (x) { return '<option ' + (f.cmonth === x ? 'selected' : '') + '>' + esc(x) + '</option>'; }).join('');
    var stOpt = function (id, cur, opts) {
      return '<select class="td-status" id="' + id + '" onchange="App.saleApplyFilters()">' +
        opts.map(function (o) { return '<option value="' + o[0] + '" ' + (cur === o[0] ? 'selected' : '') + '>' + o[1] + '</option>'; }).join('') + '</select>';
    };
    var html =
      '<div class="card"><div class="card-b td-toolbar">' +
        '<div class="td-top">' +
          '<div class="searchbox td-search"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#8a94a6" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/></svg>' +
          '<input id="saleSearch" placeholder="搜索客户 / 货号 / 产品 / 工程师 / 订单号 / 物流单号 / 备注" value="' + esc(f.keyword) + '"></div>' +
          '<button class="btn" onclick="App.saleNewOrder()">+ 新建订单</button>' +
          '<button class="btn soft" onclick="App.saleToggleCols()">⚙ 显示选项</button>' +
          '<button class="btn ghost" onclick="App.saleImportOpen()">导入明细</button>' +
          '<button class="btn ghost" onclick="App.saleExport()">导出</button>' +
          '<a class="btn ghost" href="/api/sales/template">下载模板</a>' +
        '</div>' +
        '<div class="td-filters">' +
          '<span class="flabel">收款状态</span>' + stOpt('sRecv', f.receive, [['', '全部'], ['paid', '已收款'], ['unpaid', '未收款']]) +
          '<span class="flabel">发货状态</span>' + stOpt('sShip', f.ship, [['', '全部'], ['paid', '已发货'], ['unpaid', '未发货']]) +
          '<span class="flabel">开票状态</span>' + stOpt('sInv', f.invoice, [['', '全部'], ['paid', '已开票'], ['unpaid', '未开票']]) +
          '<span class="flabel">已发提成</span>' + stOpt('sComm', f.commission, [['', '全部'], ['paid', '有已发提成'], ['unpaid', '无已发提成']]) +
          '<span class="flabel">提成发放月份</span><select class="td-status" id="sMonth" onchange="App.saleApplyFilters()">' + monthOpts + '</select>' +
          '<button class="btn sm" onclick="App.saleApplyFilters()">查询</button>' +
          '<button class="btn ghost sm" onclick="App.saleResetFilters()">重置</button>' +
        '</div>' +
        '<div class="col-panel hidden" id="saleColPanel" style="margin-top:10px">' + saleColPanelHTML() + '</div>' +
        '<div class="result-meta" id="salesMeta"></div>' +
        '<div id="saleBulk"></div>' +
      '</div></div>' +
      '<div class="card" id="salesTable"><div class="card-b" style="padding:0"><div id="saleTreeBox"><div class="empty">加载中…</div></div></div>' +
      '<div class="pager" id="salesPager"></div></div>';
    if (silent) patchChildren(el, html); else el.innerHTML = html;
    var sInp = $('#saleSearch');
    if (sInp) sInp.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter') { ev.preventDefault(); state.sales.filters.keyword = sInp.value.trim(); state.sales.page = 1; loadSales(true); }
    });
    await loadSales(silent);
  }

  async function loadSales(silent) {
    var box = $('#saleTreeBox'); if (!box) return;
    if (!silent) box.innerHTML = '<div class="empty">加载中…</div>';
    var y = window.scrollY;
    var d;
    try { d = await api(buildSaleQuery()); }
    catch (e) { box.innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; return; }
    state.sales.groups = d.items || [];
    state.sales.total = d.total || 0;
    state.sales.page = d.page || 1;
    state.sales.size = d.size || state.sales.size;
    state.sales.readonly = !!d.readonly;
    var flat = [];
    state.sales.groups.forEach(function (g) {
      (g.orders || []).forEach(function (o) { (o.items || []).forEach(function (r) { r.__order_no = o.order_no; flat.push(r); }); });
    });
    state.sales.items = flat;
    var metaEl = $('#salesMeta');
    if (metaEl) {
      metaEl.innerHTML = '<b style="color:#28374a">共 ' + d.total + ' 位客户</b><span>· 第 ' + d.page + ' 页 · 每页 ' + d.size + ' 位客户 · ' +
        flat.length + ' 件商品' + (d.readonly ? ' · <span style="color:#a3700a">只读视图</span>' : '') + '</span>';
    }
    paintSaleTree();
    renderSalePager(d.total, d.page, d.size);
    renderSaleBulk();
    if (y) window.scrollTo(0, y);
  }

  function renderSalePager(total, page, size) {
    var box = $('#salesPager'); if (!box) return;
    var pages = Math.max(1, Math.ceil(total / size));
    var html = '<span class="mini muted">显示 ' + ((page - 1) * size + 1) + ' – ' + Math.min(page * size, total) + ' 位客户，共 ' + total + ' 位</span><div class="pages">';
    html += '<button class="pg" onclick="App.saleGotoPage(' + Math.max(1, page - 1) + ')">上一页</button>';
    var start = Math.max(1, page - 2), end = Math.min(pages, start + 4);
    if (start > 1) html += '<button class="pg" onclick="App.saleGotoPage(1)">1</button>' + (start > 2 ? '<span class="muted mini">…</span>' : '');
    for (var i = start; i <= end; i++) html += '<button class="pg ' + (i === page ? 'on' : '') + '" onclick="App.saleGotoPage(' + i + ')">' + i + '</button>';
    if (end < pages) html += (end < pages - 1 ? '<span class="muted mini">…</span>' : '') + '<button class="pg" onclick="App.saleGotoPage(' + pages + ')">' + pages + '</button>';
    html += '<button class="pg" onclick="App.saleGotoPage(' + Math.min(pages, page + 1) + ')">下一页</button></div>';
    box.innerHTML = html;
  }

  function saleApplyFilters() {
    var f = state.sales.filters;
    f.receive = ($('#sRecv') || {}).value || '';
    f.ship = ($('#sShip') || {}).value || '';
    f.invoice = ($('#sInv') || {}).value || '';
    f.commission = ($('#sComm') || {}).value || '';
    f.cmonth = ($('#sMonth') || {}).value || '';
    state.sales.page = 1;
    state.sales.sel = {};
    state.sales.expandedCusts = {};
    state.sales.expandedOrders = {};
    loadSales(true);
  }
  function saleResetFilters() {
    state.sales.filters = { keyword: '', receive: '', ship: '', invoice: '', commission: '', cmonth: '' };
    state.sales.page = 1; state.sales.sel = {};
    state.sales.expandedCusts = {}; state.sales.expandedOrders = {};
    renderSales('force');
  }
  function saleGotoPage(p) { state.sales.page = p; loadSales(true); }
  function saleToggleCols() { var p = $('#saleColPanel'); if (p) p.classList.toggle('hidden'); }
  function saleSetCol(k, v) { state.sales.cols[k] = v; saveSaleCols(); paintSaleTree(); }
  function saleResetCols() { state.sales.cols = defaultSaleCols(); saveSaleCols(); paintSaleTree(); }
  function saleGotoCustomer(cid) {
    if (!cid) return toast('该明细未关联客户', 'warn');
    nav('customers');
    openCustomer(cid);
  }
  function saleToggleCust(cid, ev) {
    if (ev && ev.target && ev.target.closest && ev.target.closest('button,a,select')) return;
    state.sales.expandedCusts[cid] = !state.sales.expandedCusts[cid];
    if (!state.sales.expandedCusts[cid]) delete state.sales.expandedCusts[cid];
    paintSaleTree();
  }
  function saleToggleOrder(oid, ev) {
    if (ev && ev.target && ev.target.closest && ev.target.closest('button,a,select')) return;
    state.sales.expandedOrders[oid] = !state.sales.expandedOrders[oid];
    if (!state.sales.expandedOrders[oid]) delete state.sales.expandedOrders[oid];
    paintSaleTree();
  }

  /* 多选 */
  function saleSel(input) {
    var id = input.getAttribute('data-id');
    if (input.checked) state.sales.sel[id] = true; else delete state.sales.sel[id];
    renderSaleBulk();
  }
  function saleSelAll(input) {
    var on = !!input.checked;
    (state.sales.items || []).forEach(function (r) { if (on) state.sales.sel[r.sale_id] = true; else delete state.sales.sel[r.sale_id]; });
    $$('#saleTreeBox .sale-check').forEach(function (c) { c.checked = on; });
    renderSaleBulk();
  }
  function saleSelOrder(input, oid) {
    var on = !!input.checked;
    $$('#saleord-' + oid + ' .sale-check').forEach(function (c) {
      var id = c.getAttribute('data-id');
      if (on) state.sales.sel[id] = true; else delete state.sales.sel[id];
      c.checked = on;
    });
    renderSaleBulk();
  }
  function saleSelClear() {
    state.sales.sel = {};
    $$('#saleTreeBox .sale-check').forEach(function (c) { c.checked = false; });
    renderSaleBulk();
  }
  function renderSaleBulk() {
    var box = $('#saleBulk'); if (!box) return;
    var ids = Object.keys(state.sales.sel);
    if (!ids.length) { box.innerHTML = ''; return; }
    box.innerHTML = '<div class="td-bulk"><span class="tbulk-n">已选 <b>' + ids.length + '</b> 件商品</span>' +
      '<button class="btn sm" onclick="App.saleExport()">导出所选</button>' +
      '<button class="btn ghost sm" onclick="App.saleSelClear()">清空选择</button></div>';
  }
  function saleExport() {
    var ids = Object.keys(state.sales.sel);
    var f = state.sales.filters;
    var q = ids.length ? { ids: ids.join(',') } : { keyword: f.keyword, receive: f.receive, ship: f.ship, invoice: f.invoice, commission: f.commission, cmonth: f.cmonth };
    window.location = withOwner('/api/sales/export?' + qs(q));
    toast(ids.length ? '正在导出所选 ' + ids.length + ' 件商品…' : '正在导出筛选结果…');
  }

  /* 行内修改 */
  function editSaleField(id, key, el) {
    if (isScoped()) return toast('只读视图不能修改销售明细', 'err');
    var it = (state.sales.items || []).filter(function (x) { return Number(x.sale_id) === Number(id); })[0];
    if (!it) return;
    var cur = it[key];
    var inp;
    if (key === 'status') {
      inp = document.createElement('select'); inp.className = 'inline-select';
      ['正常', '退货'].forEach(function (x) { var o = document.createElement('option'); o.value = x; o.textContent = x; if ((cur || '正常') === x) o.selected = true; inp.appendChild(o); });
    } else {
      inp = document.createElement('input'); inp.className = 'inline-input';
      if (SALE_DATE_FIELDS.indexOf(key) >= 0) inp.type = 'date';
      else if (SALE_NUM_FIELDS.indexOf(key) >= 0 || SALE_COMPUTED.indexOf(key) >= 0) { inp.type = 'number'; inp.step = key === 'quantity' ? '1' : '0.01'; }
      else inp.type = 'text';
      inp.value = (cur === null || cur === undefined) ? '' : cur;
    }
    el.replaceWith(inp); inp.focus();
    if (inp.select && inp.tagName === 'INPUT') inp.select();
    var done = false;
    function finish(cancel) {
      if (done) return; done = true;
      if (cancel) { loadSales(true); return; }
      var val = inp.value;
      if (String(val) === String(cur === null || cur === undefined ? '' : cur)) { loadSales(true); return; }
      saveSaleField(id, key, val);
    }
    inp.addEventListener('blur', function () { finish(false); });
    inp.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter') { ev.preventDefault(); inp.blur(); }
      else if (ev.key === 'Escape') { ev.preventDefault(); finish(true); }
    });
  }
  var SALE_CALC_IDS = { purchase_price: 'salePP', sale_price: 'saleSP', sale_amount: 'saleSA', profit: 'saleProfit', commission_payable: 'salePayable', commission_remaining: 'saleRemain', total_commission: 'saleTotalComm' };
  var SALE_CALC_KEYS = ['purchase_price', 'sale_price', 'sale_amount', 'profit', 'commission_payable', 'commission_remaining', 'total_commission'];
  var SALE_SRC_IDS = { market_price: 'saleMarket', quantity: 'saleQty', purchase_discount: 'salePdisc', sale_discount: 'saleSdisc', commission_paid: 'saleCommPaid' };
  function _saleR6(x) { return Math.round(x * 1e6) / 1e6; }
  function saleReversePayload(r, key, raw) {
    var num = function (v) { var x = parseFloat(v); return isNaN(x) ? null : x; };
    var r2 = function (x) { return Math.round(x * 100) / 100; };
    var mp = num(r.market_price), qty = num(r.quantity), pd = num(r.purchase_discount), paid = num(r.commission_paid) || 0;
    if (qty === null) qty = 1;
    var v = num(raw); if (v === null) return null;
    var body = {}; body[key] = v;
    var pp = (mp !== null && pd !== null) ? r2(mp * pd) : null;
    var deriveSa = function (profit) { return r2(profit + (pp || 0) * qty); };
    var setSd = function (sa) { if (mp !== null && mp > 0 && qty > 0) body.sale_discount = _saleR6(sa / (mp * qty)); };
    if (key === 'purchase_price') { if (mp !== null && mp > 0) body.purchase_discount = _saleR6(v / mp); }
    else if (key === 'sale_price') { if (mp !== null && mp > 0) body.sale_discount = _saleR6(v / mp); }
    else if (key === 'sale_amount') { setSd(v); }
    else if (key === 'profit') { var sa1 = deriveSa(v); body.sale_amount = sa1; setSd(sa1); }
    else if (key === 'commission_payable') { var pr1 = v / 0.1; var sa2 = deriveSa(pr1); body.profit = r2(pr1); body.sale_amount = sa2; setSd(sa2); }
    else if (key === 'commission_remaining') { var pay = v + paid; var pr2 = pay / 0.1; var sa3 = deriveSa(pr2); body.commission_payable = r2(pay); body.profit = r2(pr2); body.sale_amount = sa3; setSd(sa3); }
    else if (key === 'total_commission') { var pr3 = v / 0.2; var sa4 = deriveSa(pr3); body.profit = r2(pr3); body.sale_amount = sa4; setSd(sa4); }
    return body;
  }
  async function saveSaleField(id, key, val) {
    var body = {};
    if (SALE_COMPUTED.indexOf(key) >= 0) {
      var rec = (state.sales.items || []).filter(function (x) { return Number(x.sale_id) === Number(id); })[0];
      body = (rec && saleReversePayload(rec, key, val)) || {};
      if (!Object.keys(body).length) body[key] = val;
    } else { body[key] = val; }
    try {
      await api('/api/sales/' + id, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      toast('已保存');
      await loadSales(true);
      refreshSaleMonthOptions();
    } catch (e) {
      toast(e.message, 'err');
      await loadSales(true);
    }
  }
  async function refreshSaleMonthOptions() {
    try {
      var m = await api(withOwner('/api/sales/meta'));
      state.sales.meta = m;
      var sel = $('#sMonth'); if (!sel) return;
      var cur = state.sales.filters.cmonth;
      sel.innerHTML = '<option value="">全部月份</option>' + (m.months || []).map(function (x) { return '<option ' + (cur === x ? 'selected' : '') + '>' + esc(x) + '</option>'; }).join('');
    } catch (e) { }
  }

  /* 新建 / 编辑商品弹窗 */
  function saleFld(id, label, kind, value, required, full) {
    var req = required ? ' <span class="req">*</span>' : '';
    var cls = 'mfld' + (full ? ' full' : '');
    if (kind === 'select') {
      return '<div class="' + cls + '"><label>' + label + req + '</label><select id="' + id + '">' +
        ['正常', '退货'].map(function (x) { return '<option ' + ((value || '正常') === x ? 'selected' : '') + '>' + x + '</option>'; }).join('') + '</select></div>';
    }
    var type = kind === 'date' ? 'date' : (kind === 'number' ? 'number' : 'text');
    var extra = kind === 'number' ? ' step="any"' : '';
    var v = (value === null || value === undefined) ? '' : value;
    return '<div class="' + cls + '"><label>' + label + req + '</label><input id="' + id + '" type="' + type + '"' + extra + ' value="' + esc(String(v)) + '"></div>';
  }
  function salePickerHtml() {
    return '<div class="td-cust-pick"><div class="searchbox"><input id="saleCustSearch" placeholder="输入客户名称/单位搜索并选择（必须关联客户管理中的客户）" oninput="App.saleCustSearch(this.value)"></div>' +
      '<div class="td-cust-list hidden" id="saleCustList"></div>' +
      '<div id="saleCustPicked" class="mini" style="margin-top:4px"></div>' +
      '<input type="hidden" id="saleCustomerId" value=""></div>';
  }
  function openSaleModal(item, ctx) {
    if (isScoped()) return toast('只读视图不能修改销售明细', 'err');
    var it = item || {};
    _saleCtx = ctx || null;
    var fixedOrder = !!(ctx && ctx.order_id);
    _saleCust = fixedOrder || it.customer_id
      ? { customer_id: (ctx && ctx.customer_id) || it.customer_id, customer_name: (ctx && ctx.customer_name) || it.customer_name }
      : null;
    if (ctx && ctx.customer_id && !ctx.customer_name) {
      var mc = ((state.sales.meta || {}).customers || []).filter(function (c) { return c.customer_id === ctx.customer_id; })[0];
      if (mc) _saleCust.customer_name = mc.customer_name;
    }
    var v = function (k) { var x = it[k]; return (x === null || x === undefined) ? '' : x; };
    var title = it.sale_id ? '编辑商品明细' : (fixedOrder ? '添加商品' : '新建订单');
    var orderInfo = fixedOrder
      ? '<div class="mini muted" style="margin-bottom:8px">所属订单：<b style="color:#28374a">' + esc((ctx && ctx.order_no) || ('#' + ctx.order_id)) + '</b>　客户：<b style="color:#28374a">' + esc((_saleCust && _saleCust.customer_name) || '') + '</b></div>'
      : '';
    var body =
      '<form onsubmit="App.saveSale(event,' + (it.sale_id || 0) + ')">' +
      '<div class="modal-h"><div><b>' + title + '</b><div class="sub">带 <span class="req">*</span> 为必填；灰色字段自动计算</div></div>' +
      '<button type="button" class="btn ghost sm" onclick="App.closeModal()">✕</button></div>' +
      '<div class="modal-b" style="display:block">' +
        orderInfo +
        (fixedOrder ? '' : '<div class="mfld full"><label>客户名称 <span class="req">*</span></label>' + salePickerHtml() + '</div>' +
          '<div class="sale-order-fields" style="margin-top:10px">' +
          saleFld('saleOrdNo', '订单号（留空自动生成）', 'text', '') +
          saleFld('saleOrdRemark', '订单备注（选填）', 'text', '') +
          '</div>') +
        '<div class="sale-cols" style="margin-top:12px">' +
        '<div class="sale-fields">' +
          saleFld('saleProvince', '省份', 'text', v('province')) +
          saleFld('saleStatus', '状态（正常/退货）', 'select', v('status') || '正常') +
          saleFld('saleInstrument', '仪器型号', 'text', v('instrument_model')) +
          saleFld('saleContract', '客户合同日期', 'date', String(v('contract_date')).slice(0, 10), true) +
          saleFld('saleProductNo', '产品货号', 'text', v('product_no'), true) +
          saleFld('saleProductName', '产品名', 'text', v('product_name'), true) +
          saleFld('saleMarket', '市场价', 'number', v('market_price'), true) +
          saleFld('saleQty', '数量', 'number', v('quantity')) +
          saleFld('salePdisc', '采购折扣（0.52=52折）', 'number', v('purchase_discount'), true) +
          saleFld('saleSdisc', '销售折扣（0.62=62折）', 'number', v('sale_discount'), true) +
          saleFld('saleLead', '货期', 'text', v('lead_time')) +
          saleFld('saleShip', '发货时间', 'date', String(v('ship_date')).slice(0, 10)) +
          saleFld('saleTracking', '物流单号（有单号=已发货）', 'text', v('tracking_number')) +
          saleFld('saleInvApply', '申请开票日期', 'date', String(v('invoice_apply_date')).slice(0, 10)) +
          saleFld('saleInv', '开票日期', 'date', String(v('invoice_date')).slice(0, 10)) +
          saleFld('saleReceiveDate', '收款日期', 'date', String(v('receive_date')).slice(0, 10)) +
          saleFld('saleReceiveAmt', '收款金额', 'number', v('receive_amount')) +
          saleFld('saleCommPaid', '已发提成', 'number', v('commission_paid')) +
          saleFld('saleCommMonth', '提成发放月份（如 2026-12）', 'text', v('commission_month')) +
          saleFld('saleHighInvoice', '高开票金额', 'number', v('high_invoice_amount')) +
          saleFld('saleRebate', '应返佣金额', 'number', v('rebate_payable')) +
          saleFld('saleRebateApply', '返佣申请日期', 'date', String(v('rebate_apply_date')).slice(0, 10)) +
          saleFld('saleRebateForm', '返佣形式', 'text', v('rebate_form')) +
          saleFld('saleFreight', '另支付运费', 'number', v('extra_freight')) +
          saleFld('saleEngineer', '关联工程师', 'text', v('engineer')) +
          saleFld('saleRemark', '备注（商品）', 'text', v('remark')) +
        '</div>' +
        saleCalcPanelHtml(it) +
        '</div>' +
      '</div>' +
      '<div class="modal-f"><button type="button" class="btn ghost" onclick="App.closeModal()">取消</button>' +
      '<button type="submit" class="btn">' + (it.sale_id ? '保存修改' : (fixedOrder ? '添加商品' : '创建订单')) + '</button></div></form>';
    openModal(body);
    var md = $('#modalRoot .modal'); if (md) md.style.width = 'min(1000px,96vw)';
    _saleCalcKeep = {};
    SALE_CALC_KEYS.forEach(function (k) { if (it && it[k] !== null && it[k] !== undefined && it[k] !== '') _saleCalcKeep[k] = true; });
    Object.keys(SALE_SRC_IDS).forEach(function (k) {
      var el = $('#' + SALE_SRC_IDS[k]);
      if (el) el.addEventListener('input', function () { _saleCalcKeep = {}; _saleCalcForward(); });
    });
    var recvEl = $('#saleReceiveAmt'); if (recvEl) recvEl.addEventListener('input', function () { _saleCalcForward(_saleCalcKeep); });
    if (_saleCust) {
      var hid = $('#saleCustomerId'); if (hid) hid.value = _saleCust.customer_id;
      var picked = $('#saleCustPicked'); if (picked) picked.innerHTML = '已选：<b>' + esc(_saleCust.customer_name) + '</b>';
      var si = $('#saleCustSearch'); if (si) si.value = _saleCust.customer_name || '';
    }
    _saleCalcForward(_saleCalcKeep);
  }
  function saleNewOrder() { if (isScoped()) return toast('只读视图不能修改销售明细', 'err'); openSaleModal(null, {}); }
  function saleNewOrderFor(cid, name) { if (isScoped()) return toast('只读视图不能修改销售明细', 'err'); openSaleModal(null, { customer_id: cid, customer_name: name }); }
  function saleAddItem(oid, cid, cname) { if (isScoped()) return toast('只读视图不能修改销售明细', 'err'); openSaleModal(null, { order_id: oid, customer_id: cid, customer_name: cname }); }
  function saleEdit(id) {
    var it = (state.sales.items || []).filter(function (x) { return Number(x.sale_id) === Number(id); })[0];
    if (it) openSaleModal(it, null);
  }
  function saleCustSearch(q) {
    var box = $('#saleCustList'); if (!box) return;
    q = (q || '').trim().toLowerCase();
    var list = ((state.sales.meta || {}).customers || []).filter(function (c) {
      if (!q) return true;
      return (c.customer_name || '').toLowerCase().indexOf(q) >= 0 || (c.customer_unit || '').toLowerCase().indexOf(q) >= 0;
    }).slice(0, 20);
    box.classList.remove('hidden');
    if (!list.length) { box.innerHTML = '<div class="td-opt empty">没有匹配的客户</div>'; return; }
    box.innerHTML = list.map(function (c) {
      return '<div class="td-opt" onclick="App.salePickCust(\'' + esc(c.customer_id) + '\',\'' + esc((c.customer_name || '').replace(/'/g, '')) + '\',\'' + esc((c.customer_unit || '').replace(/'/g, '')) + '\')"><b>' + esc(c.customer_name) + '</b><span class="mini muted">' + esc(c.customer_unit || '') + '</span></div>';
    }).join('');
  }
  function salePickCust(cid, name, unit) {
    _saleCust = { customer_id: cid, customer_name: name };
    var hid = $('#saleCustomerId'); if (hid) hid.value = cid;
    var picked = $('#saleCustPicked');
    if (picked) picked.innerHTML = '已选：<b>' + esc(name) + '</b>' + (unit ? ' <span class="mini muted">' + esc(unit) + '</span>' : '');
    var list = $('#saleCustList'); if (list) list.classList.add('hidden');
    var inp = $('#saleCustSearch'); if (inp) inp.value = name || '';
  }
  function _salePanel(id) { var e = $('#' + id); if (!e) return null; var v = parseFloat(e.value); return isNaN(v) ? null : v; }
  function _saleSet(id, v) { var e = $('#' + id); if (e) e.value = (v === null || v === undefined) ? '' : String(v); }
  function saleCalcPanelHtml(it) {
    var v = function (k) { var x = it ? it[k] : null; return (x === null || x === undefined) ? '' : x; };
    var row = function (key, label) {
      var id = SALE_CALC_IDS[key];
      return '<div class="sale-calc-k"><label for="' + id + '">' + label + '</label><input id="' + id + '" type="number" step="any" value="' + esc(String(v(key))) + '" oninput="App.saleCalcInput(\'' + key + '\')"></div>';
    };
    return '<div id="saleCalc" class="sale-calc"><div class="sale-calc-h">自动计算（可编辑，修改任一项会反向推算）</div><div class="sale-calc-grid">' +
      row('purchase_price', '采购价') + row('sale_price', '销售单价') + row('sale_amount', '销售金额') + row('profit', '利润') +
      row('commission_payable', '应发提成（利润×0.1）') + row('commission_remaining', '剩余应发提成') + row('total_commission', '总提成（默认利润×0.2）') +
      '</div><div id="saleCalcHint" class="mini" style="margin-top:6px"></div>' +
      '<div class="mini muted" style="margin-top:4px">反推规则：采购价/销售单价/销售金额 → 回推折扣；利润 → 回推销售金额与折扣；应发提成/剩余应发/总提成 → 回推利润、销售金额与折扣；修改市场价/折扣/数量/已发提成则按公式重算。</div></div>';
  }
  function _saleCalcForward(keep, forceAll) {
    keep = keep || {};
    var r2 = function (x) { return (x === null || x === undefined || isNaN(x)) ? null : Math.round(x * 100) / 100; };
    var mp = _salePanel('saleMarket'), qty = _salePanel('saleQty'), pd = _salePanel('salePdisc'), sd = _salePanel('saleSdisc');
    var paid = _salePanel('saleCommPaid') || 0;
    if (qty === null) qty = 1;
    var cur = {};
    SALE_CALC_KEYS.forEach(function (k) { cur[k] = _salePanel(SALE_CALC_IDS[k]); });
    var pp = (keep.purchase_price && cur.purchase_price !== null) ? r2(cur.purchase_price)
      : ((mp !== null && pd !== null) ? r2(mp * pd) : null);
    var sp = (keep.sale_price && cur.sale_price !== null) ? r2(cur.sale_price)
      : ((mp !== null && sd !== null) ? r2(mp * sd) : null);
    var sa = (keep.sale_amount && cur.sale_amount !== null) ? r2(cur.sale_amount)
      : (sp !== null ? r2(sp * qty) : null);
    var profit = (keep.profit && cur.profit !== null) ? r2(cur.profit)
      : ((sa !== null && pp !== null) ? r2(sa - pp * qty) : null);
    var payable = (keep.commission_payable && cur.commission_payable !== null) ? r2(cur.commission_payable)
      : (profit !== null ? r2(profit * 0.1) : null);
    var remain = (keep.commission_remaining && cur.commission_remaining !== null) ? r2(cur.commission_remaining)
      : (payable !== null ? r2(payable - paid) : null);
    var total = (keep.total_commission && cur.total_commission !== null) ? r2(cur.total_commission)
      : (profit !== null ? r2(profit * 0.2) : null);
    var out = { purchase_price: pp, sale_price: sp, sale_amount: sa, profit: profit, commission_payable: payable, commission_remaining: remain, total_commission: total };
    SALE_CALC_KEYS.forEach(function (k) {
      var el = $('#' + SALE_CALC_IDS[k]);
      if (!el || (el === document.activeElement && !forceAll)) return;
      el.value = (out[k] === null) ? '' : String(out[k]);
    });
    var hint = $('#saleCalcHint'), recv = _salePanel('saleReceiveAmt');
    if (hint) {
      if (sa !== null && recv !== null && Math.abs(recv - sa) > 0.009) {
        hint.innerHTML = '<span style="color:#e5484d">⚠ 收款金额（' + saleNum(recv) + '）与销售金额（' + saleNum(sa) + '）不一致</span>';
      } else { hint.innerHTML = ''; }
    }
    return out;
  }
  function saleCalcInput(key) {
    if (!SALE_CALC_IDS[key]) { _saleCalcKeep = {}; _saleCalcForward(null, true); return; }
    var v = _salePanel(SALE_CALC_IDS[key]);
    var keep = {}; keep[key] = true;
    var r2 = function (x) { return Math.round(x * 100) / 100; };
    var mp = _salePanel('saleMarket'), qty = _salePanel('saleQty'), pd = _salePanel('salePdisc');
    var paid = _salePanel('saleCommPaid') || 0;
    if (qty === null) qty = 1;
    var pp = (mp !== null && pd !== null) ? r2(mp * pd) : _salePanel(SALE_CALC_IDS.purchase_price);
    var setSd = function (sa) { if (mp !== null && mp > 0 && qty > 0) _saleSet('saleSdisc', _saleR6(sa / (mp * qty))); };
    if (v !== null) {
      if (key === 'purchase_price') {
        if (mp !== null && mp > 0) _saleSet('salePdisc', _saleR6(v / mp));
      } else if (key === 'sale_price') {
        if (mp !== null && mp > 0) _saleSet('saleSdisc', _saleR6(v / mp));
      } else if (key === 'sale_amount') {
        setSd(v);
      } else if (key === 'profit') {
        var sa1 = r2(v + (pp || 0) * qty); _saleSet('saleSA', sa1); setSd(sa1); keep.sale_amount = true;
      } else if (key === 'commission_payable') {
        var pr1 = v / 0.1, sa2 = r2(pr1 + (pp || 0) * qty);
        _saleSet('saleProfit', r2(pr1)); _saleSet('saleSA', sa2); setSd(sa2); keep.profit = true; keep.sale_amount = true;
      } else if (key === 'commission_remaining') {
        var pay = v + paid, pr2 = pay / 0.1, sa3 = r2(pr2 + (pp || 0) * qty);
        _saleSet('salePayable', r2(pay)); _saleSet('saleProfit', r2(pr2)); _saleSet('saleSA', sa3); setSd(sa3);
        keep.commission_payable = true; keep.profit = true; keep.sale_amount = true;
      } else if (key === 'total_commission') {
        var pr3 = v / 0.2, sa4 = r2(pr3 + (pp || 0) * qty);
        _saleSet('saleProfit', r2(pr3)); _saleSet('saleSA', sa4); setSd(sa4); keep.profit = true; keep.sale_amount = true;
      }
    }
    _saleCalcKeep = keep;
    _saleCalcForward(keep, v === null);
  }
  async function saveSale(e, id) {
    e.preventDefault();
    if (!_saleCust || !_saleCust.customer_id) return toast('请选择关联客户（必须是客户管理中的客户）', 'err');
    var g = function (k) { var el = $('#' + k); return el ? el.value : ''; };
    var payload = {
      customer_id: _saleCust.customer_id,
      province: g('saleProvince'), status: g('saleStatus') || '正常', instrument_model: g('saleInstrument'),
      contract_date: g('saleContract'), product_no: g('saleProductNo'), product_name: g('saleProductName'),
      market_price: g('saleMarket'), quantity: g('saleQty'), purchase_discount: g('salePdisc'),
      sale_discount: g('saleSdisc'), lead_time: g('saleLead'), ship_date: g('saleShip'),
      tracking_number: g('saleTracking'),
      invoice_apply_date: g('saleInvApply'), invoice_date: g('saleInv'), receive_date: g('saleReceiveDate'),
      receive_amount: g('saleReceiveAmt'), commission_month: g('saleCommMonth'), commission_paid: g('saleCommPaid'),
      total_commission: g('saleTotalComm'),
      purchase_price: g('salePP'), sale_price: g('saleSP'), sale_amount: g('saleSA'),
      profit: g('saleProfit'), commission_payable: g('salePayable'), commission_remaining: g('saleRemain'),
      high_invoice_amount: g('saleHighInvoice'), rebate_payable: g('saleRebate'), rebate_apply_date: g('saleRebateApply'),
      rebate_form: g('saleRebateForm'), extra_freight: g('saleFreight'), engineer: g('saleEngineer'),
      remark: g('saleRemark')
    };
    if (_saleCtx && _saleCtx.order_id) payload.order_id = _saleCtx.order_id;
    else if (!id) { payload.order_no = String(g('saleOrdNo') || '').trim(); payload.order_remark = String(g('saleOrdRemark') || '').trim(); }
    var reqFields = [['saleProductNo', '产品货号'], ['saleProductName', '产品名'], ['saleMarket', '市场价'], ['salePdisc', '采购折扣'], ['saleSdisc', '销售折扣'], ['saleContract', '客户合同日期']];
    for (var i = 0; i < reqFields.length; i++) {
      if (!String(g(reqFields[i][0])).trim()) {
        var el = $('#' + reqFields[i][0]); if (el) { el.style.borderColor = '#e5484d'; el.focus(); }
        return toast(reqFields[i][1] + '必填', 'err');
      }
    }
    try {
      var res;
      if (id) res = await api('/api/sales/' + id, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
      else res = await api('/api/sales', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
      closeModal();
      toast(id ? '商品已更新' : (_saleCtx && _saleCtx.order_id ? '商品已添加' : '订单已创建'));
      if (!id && res && res.order_id) {
        state.sales.expandedCusts[payload.customer_id] = true;
        state.sales.expandedOrders[res.order_id] = true;
      }
      await refreshSaleMonthOptions();
      await loadSales(true);
    } catch (err) { toast(err.message, 'err'); }
  }
  async function saleDel(id) {
    if (isScoped()) return toast('只读视图不能删除销售明细', 'err');
    if (!confirm('删除这件商品？删除后不可恢复。')) return;
    try {
      await api('/api/sales/' + id, { method: 'DELETE' });
      delete state.sales.sel[id];
      toast('商品已删除');
      await loadSales(true);
    } catch (e) { toast(e.message, 'err'); }
  }
  async function salePickCustomer(id) {
    if (isScoped()) return toast('只读视图不能修改', 'err');
    var it = (state.sales.items || []).filter(function (x) { return Number(x.sale_id) === Number(id); })[0];
    _saleCust = it && it.customer_id ? { customer_id: it.customer_id, customer_name: it.customer_name } : null;
    openModal('<div class="modal-h"><div><b>更换关联客户</b><div class="sub">明细的客户信息与客户管理保持关联</div></div>' +
      '<button class="btn ghost sm" onclick="App.closeModal()">✕</button></div>' +
      '<div class="modal-b"><div class="mfld full"><label>客户名称</label>' + salePickerHtml() + '</div></div>' +
      '<div class="modal-f"><button class="btn ghost" onclick="App.closeModal()">取消</button>' +
      '<button class="btn" onclick="App.saleApplyCustomer(' + id + ')">确定更换</button></div>');
  }
  async function saleApplyCustomer(id) {
    if (!_saleCust || !_saleCust.customer_id) return toast('请先选择客户', 'err');
    try {
      await api('/api/sales/' + id, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ customer_id: _saleCust.customer_id }) });
      closeModal(); toast('已更换关联客户'); await loadSales(true);
    } catch (e) { toast(e.message, 'err'); }
  }

  /* 订单编辑 / 删除 */
  function saleEditOrder(oid) {
    if (isScoped()) return toast('只读视图不能修改订单', 'err');
    var found = null;
    (state.sales.groups || []).forEach(function (g) {
      (g.orders || []).forEach(function (o) { if (Number(o.order_id) === Number(oid)) found = o; });
    });
    if (!found) return toast('订单不存在或已被删除', 'err');
    openModal('<form onsubmit="App.saveOrder(event,' + oid + ')">' +
      '<div class="modal-h"><div><b>编辑订单</b><div class="sub">订单包含 ' + (found.item_count || 0) + ' 件商品 · 客户：' + esc(found.customer_name || '') + '</div></div>' +
      '<button type="button" class="btn ghost sm" onclick="App.closeModal()">✕</button></div>' +
      '<div class="modal-b"><div class="mfld full"><label>订单号（留空自动生成）</label><input id="ordNo" value="' + esc(found.order_no || '') + '"></div>' +
      '<div class="mfld full" style="margin-top:10px"><label>订单备注</label><input id="ordRemark" value="' + esc(found.remark || '') + '"></div></div>' +
      '<div class="modal-f"><button type="button" class="btn ghost" onclick="App.closeModal()">取消</button>' +
      '<button type="submit" class="btn">保存</button></div></form>');
  }
  async function saveOrder(e, oid) {
    e.preventDefault();
    try {
      await api('/api/sales/orders/' + oid, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ order_no: String(($('#ordNo') || {}).value || '').trim(), remark: String(($('#ordRemark') || {}).value || '').trim() }) });
      closeModal(); toast('订单已更新'); await loadSales(true);
    } catch (err) { toast(err.message, 'err'); }
  }
  async function saleDelOrder(oid) {
    if (isScoped()) return toast('只读视图不能删除订单', 'err');
    var found = null;
    (state.sales.groups || []).forEach(function (g) { (g.orders || []).forEach(function (o) { if (Number(o.order_id) === Number(oid)) found = o; }); });
    var n = found ? (found.item_count || 0) : 0;
    if (!confirm('删除该订单' + (n ? '及其 ' + n + ' 件商品' : '') + '？删除后不可恢复。')) return;
    try {
      var d = await api('/api/sales/orders/' + oid, { method: 'DELETE' });
      delete state.sales.expandedOrders[oid];
      toast('订单已删除' + (d.deleted_items ? '（含 ' + d.deleted_items + ' 件商品）' : ''));
      await loadSales(true);
    } catch (e) { toast(e.message, 'err'); }
  }

  /* 导入 */
  function saleImportOpen() {
    if (isScoped()) return toast('只读视图不能导入销售明细', 'err');
    _saleImportCheck = null;
    openModal('<div class="modal-h"><div><b>导入销售明细</b><div class="sub">请使用「下载模板」的格式；客户名称需与客户管理中已有客户一致；相同订单号会归入同一订单</div></div>' +
      '<button class="btn ghost sm" onclick="App.closeModal()">✕</button></div>' +
      '<div class="modal-b"><div class="mfld full"><label>Excel 文件</label><input type="file" id="saleImpFile" accept=".xlsx,.xls" onchange="App.saleImpPreview()"></div>' +
      '<div id="saleImpCheck"></div></div>' +
      '<div class="modal-f"><button class="btn ghost" onclick="App.closeModal()">取消</button>' +
      '<button class="btn" id="saleImpBtn" onclick="App.saleImpDo()">确认导入</button></div>');
  }
  async function saleImpPreview() {
    var inp = $('#saleImpFile'); var box = $('#saleImpCheck');
    if (!inp || !inp.files[0] || !box) return;
    box.innerHTML = '<div class="mini muted">正在检查文件…</div>';
    _saleImportCheck = null;
    var fd = new FormData(); fd.append('file', inp.files[0]);
    try {
      var d = await api('/api/sales/import/preview', { method: 'POST', body: fd });
      _saleImportCheck = d;
      var out = ['<div class="imp-check ' + (d.error_count ? 'warn' : 'ok') + '"><div><b>' + (d.error_count ? '⚠ 部分行有问题' : '✓ 文件可导入') + '</b>' +
        '<span class="mini muted">· ' + esc(d.filename) + '</span></div>' +
        '<div class="imp-nums"><span>可导入 <b>' + d.valid + '</b> 行</span><span>有问题 <b>' + d.error_count + '</b> 行</span>' +
        (d.warning_count ? '<span>提示 <b>' + d.warning_count + '</b> 行</span>' : '') + '</div>'];
      if (d.errors && d.errors.length) {
        out.push('<div class="mini" style="margin-top:6px;max-height:140px;overflow:auto;line-height:1.7">' +
          d.errors.map(function (e) { return (e.warning ? '提示：' : '') + '第 ' + e.row + ' 行：' + esc(e.message); }).join('<br>') + '</div>');
      }
      out.push('</div>');
      box.innerHTML = out.join('');
    } catch (e) {
      box.innerHTML = '<div class="imp-check warn"><b>⚠ 文件检查失败</b><div class="mini">' + esc(e.message) + '</div></div>';
    }
  }
  async function saleImpDo() {
    var inp = $('#saleImpFile');
    if (!inp || !inp.files[0]) return toast('请先选择 Excel 文件', 'err');
    var fd = new FormData(); fd.append('file', inp.files[0]);
    try {
      var d = await api('/api/sales/import', { method: 'POST', body: fd });
      closeModal();
      toast('导入完成：成功 ' + d.imported + ' 行' + (d.failed ? '，失败 ' + d.failed + ' 行' : '') + (d.orders ? '，生成/更新 ' + d.orders + ' 个订单' : ''));
      await refreshSaleMonthOptions();
      await loadSales(true);
      if (d.failed && d.errors && d.errors.length) {
        openModal('<div class="modal-h"><div><b>部分行导入失败</b><div class="sub">成功 ' + d.imported + ' 行，失败 ' + d.failed + ' 行</div></div>' +
          '<button class="btn ghost sm" onclick="App.closeModal()">✕</button></div>' +
          '<div class="modal-b"><div class="mini" style="max-height:320px;overflow:auto;line-height:1.8">' +
          d.errors.map(function (e) { return '第 ' + e.row + ' 行：' + esc(e.message); }).join('<br>') + '</div></div>' +
          '<div class="modal-f"><button class="btn" onclick="App.closeModal()">知道了</button></div>');
      }
    } catch (e) { toast(e.message, 'err'); }
  }

  /* ---------------- 其他 ---------------- */
  async function logout() { try { await api('/api/auth/logout', { method: 'POST' }); } catch (e) { } location.href = '/login'; }
  function toggleSidebar() { $('#sidebar').classList.toggle('open'); }

  // 保存当前客户沟通列表供编辑使用
  var _origOpen = openCustomer;
  openCustomer = async function (id, autoAdd) {
    await _origOpen(id, autoAdd);
    try { var d = await api('/api/customers/' + encodeURIComponent(id)); window.__curComms = d.communications; } catch (e) { }
  };

  window.App = {
    nav: nav, toggleSidebar: toggleSidebar, logout: logout, globalSearch: globalSearch,
    applyFilters: applyFilters, resetFilters: resetFilters, toggleGrade: toggleGrade, gotoPage: gotoPage,
    openCustomer: openCustomer, newCustomer: newCustomer, editCustomer: editCustomer, saveCustomer: saveCustomer, deleteCustomer: deleteCustomer,
    openAddComm: openAddComm, saveComm: saveComm, pickGrade: pickGrade, editComm: editComm, updateComm: updateComm, deleteComm: deleteComm,
    toggleCustomer: toggleCustomer, reloadCurrent: reloadCurrent, toggleColPanel: toggleColPanel, setCol: setCol, resetCols: resetCols, editField: editField, editCommInline: editCommInline, editCommDate: editCommDate, editRound: editRound, editContactResult: editContactResult, editGrade: editGrade, saveGrade: saveGrade, editTags: editTags, saveTags: saveTags, copyCustomer: copyCustomer, rowToggle: rowToggle,
    uploadAttach: uploadAttach, deleteAttach: deleteAttach, exportComms: exportComms, exportCustomerComms: exportCustomerComms,
    pickRuleGrade: pickRuleGrade, toggleRule: toggleRule, saveRules: saveRules, resetRules: resetRules,
    onFilePick: onFilePick, previewImport: previewImport, impReset: impReset, impPickName: impPickName, doImport: doImport, doExport: doExport, pickExp: pickExp, deleteBatch: deleteBatch,
    adminTab: adminTab, editAdminField: editAdminField, addTag: addTag, saveTag: saveTag, delTag: delTag, addUser: addUser, saveUser: saveUser, editUser: editUser, updateUser: updateUser, resetPwd: resetPwd, toggleUser: toggleUser, delUser: delUser, deleteBatch2: deleteBatch2,
    closeModal: closeModal, openBatchDeleteModal: openBatchDeleteModal, confirmDeleteBatch: confirmDeleteBatch, createBackup: createBackup, deleteBackup: deleteBackup, closeTab: closeTab, exportContacted: exportContacted, loadSideStats: loadSideStats,
    refreshAll: refreshAll, reloadCurrent: reloadCurrent, startAutoRefresh: startAutoRefresh, refreshIfChanged: refreshIfChanged,
    switchOwner: switchOwner, loadOwnerSwitch: loadOwnerSwitch,
    todoNew: todoNew, todoEdit: todoEdit, todoDel: todoDel, todoSetStatus: todoSetStatus, todoScope: todoScope, todoStatus: todoStatus,
    todoSel: todoSel, todoSelAll: todoSelAll, todoSelClear: todoSelClear, todoBulk: todoBulk, todoExport: todoExport,
    todoCustSearch: todoCustSearch, todoPickCust: todoPickCust, todoClearCust: todoClearCust, saveTodo: saveTodo, gotoTodoCustomer: gotoTodoCustomer,
    saleNew: saleNewOrder, saleNewOrder: saleNewOrder, saleNewOrderFor: saleNewOrderFor, saleAddItem: saleAddItem, saleEdit: saleEdit, saveSale: saveSale, saleDel: saleDel,
    saleToggleCust: saleToggleCust, saleToggleOrder: saleToggleOrder, saleEditOrder: saleEditOrder, saveOrder: saveOrder, saleDelOrder: saleDelOrder,
    saleApplyFilters: saleApplyFilters, saleResetFilters: saleResetFilters, saleGotoPage: saleGotoPage,
    saleToggleCols: saleToggleCols, saleSetCol: saleSetCol, saleResetCols: saleResetCols, saleSel: saleSel, saleSelAll: saleSelAll, saleSelOrder: saleSelOrder, saleSelClear: saleSelClear, saleExport: saleExport,
    editSaleField: editSaleField, saveSaleField: saveSaleField, saleCalcInput: saleCalcInput, saleCustSearch: saleCustSearch, salePickCust: salePickCust, salePickCustomer: salePickCustomer, saleApplyCustomer: saleApplyCustomer, saleGotoCustomer: saleGotoCustomer,
    saleImportOpen: saleImportOpen, saleImpPreview: saleImpPreview, saleImpDo: saleImpDo,
  };

  function killAutocomplete(root) {
    $$('input,textarea,select', root || document).forEach(function (el) {
      if (el.dataset.acOff) return;
      el.dataset.acOff = '1';
      el.setAttribute('autocomplete', 'off');
      el.setAttribute('autocorrect', 'off');
      el.setAttribute('autocapitalize', 'off');
      el.setAttribute('spellcheck', 'false');
      el.setAttribute('autocomplete', 'off');
      el.setAttribute('data-lpignore', 'true');
      el.setAttribute('data-form-type', 'other');
    });
  }
  window.killAutocomplete = killAutocomplete;

  // 初始化
  document.addEventListener('DOMContentLoaded', function () {
    if (USER.role !== 'admin') { var na = $('#navAdmin'); if (na) na.style.display = 'none'; }
    var ava = (USER.display_name || 'U').slice(0, 1);
    ['#sideAva', '#topAva'].forEach(function (s) { var e = $(s); if (e) e.textContent = ava; });
    // 导航绑定
    $$('.nav-item[data-view]').forEach(function (b) { b.addEventListener('click', function () { nav(b.dataset.view); }); });
    var h0 = parseHash();
    if (h0.view === 'detail' && h0.id) { nav('customers'); openCustomer(h0.id); }
    else if (h0.view && (h0.view !== 'admin' || USER.role === 'admin')) nav(h0.view);
    else nav('dashboard');
    window.addEventListener('hashchange', function () {
      var h = parseHash();
      if (h.view === 'detail' && h.id) {
        if (state.currentId !== h.id) { nav('customers'); openCustomer(h.id); }
      } else if (h.view && h.view !== state.currentView) nav(h.view);
      else if (!h.view && state.currentView !== 'dashboard') nav('dashboard');
    });
    loadOwnerSwitch();
    loadTodoBadge();
    loadRecBadge();
    loadSideStats();
    startAutoRefresh();
    setInterval(function () { if (!document.hidden) { loadSideStats(); loadTodoBadge(); loadRecBadge(); } }, 30000);
    killAutocomplete();
    new MutationObserver(function (ms) { ms.forEach(function () { killAutocomplete(); }); })
      .observe(document.getElementById('modalRoot') || document.body, { childList: true, subtree: true });
  });
})();
