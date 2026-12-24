/* 页面逻辑：登录、任务、地图、运营、我的 */
const S = {
  rider: null,
  tasks: [],
  filter: 'all',
  currentTask: null,
  currentRoute: null,
  map: null,
  opsLoaded: false,
  crawlerBusy: false,
};

const STATUS_TEXT = {
  pending: '待接单', accepted: '已接单', picking: '已取货',
  delivering: '配送中', done: '已送达',
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

/* ---------------- 基础工具 ---------------- */
function toast(msg, ms = 2200) {
  const el = $('#toast');
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(el._timer);
  el._timer = setTimeout(() => el.classList.remove('show'), ms);
}

function money(v) {
  return (v || 0).toLocaleString('vi-VN') + '₫';
}

function fmtDistance(m) {
  if (m == null) return '--';
  return m >= 1000 ? (m / 1000).toFixed(2) + ' km' : Math.round(m) + ' m';
}

function timeAgo(text) {
  if (!text) return '';
  const t = new Date(text.replace(' ', 'T'));
  const diff = (Date.now() - t.getTime()) / 1000;
  if (diff < 60) return '刚刚';
  if (diff < 3600) return Math.floor(diff / 60) + ' 分钟前';
  if (diff < 86400) return Math.floor(diff / 3600) + ' 小时前';
  return text.slice(5, 16);
}

function haversine(a, b) {
  const R = 6371000, rad = Math.PI / 180;
  const dLat = (b.lat - a.lat) * rad, dLng = (b.lng - a.lng) * rad;
  const x = Math.sin(dLat / 2) ** 2 +
    Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(x));
}

/* ---------------- 视图切换 ---------------- */
function switchView(name) {
  $$('.view').forEach((v) => v.classList.toggle('active', v.id === 'view-' + name));
  $$('.tabbar .tab').forEach((t) => t.classList.toggle('active', t.dataset.view === name));
  if (name === 'map') {
    setTimeout(() => {
      S.map.resize();
      S.map.fit();
      S.map.draw();
      S.map.startLoop();
    }, 30);
  } else {
    S.map.stopLoop();
  }
  if (name === 'ops' && !S.opsLoaded) loadOps();
  if (name === 'me') loadMe();
}

/* ---------------- 登录 ---------------- */
async function doLogin() {
  const phone = $('#loginPhone').value.trim();
  const password = $('#loginPass').value.trim();
  if (!phone || !password) return toast('请输入手机号和密码');
  try {
    const data = await API.post('/auth/login', { phone, password }, { auth: false });
    API.setToken(data.token);
    $('#login').classList.add('hidden');
    await boot();
    toast('登录成功，欢迎 ' + data.rider.name);
  } catch (err) {
    toast(err.message || '登录失败');
  }
}

async function boot() {
  try {
    const me = await API.get('/auth/me');
    S.rider = me;
    $('#riderName').textContent = me.name;
    $('#meName').textContent = me.name;
    $('#meAvatar').textContent = me.name.slice(0, 1);
    $('#meSub').textContent = `${me.vehicle} · ${me.phone}`;
    renderMeStats(me);
    await tracker.initPermission();
    const latest = await API.get('/rider/location/latest');
    S.map.setData({ rider: { ...latest, source: 'gps' } });
    updateDiag();
    await loadTasks();
    /* 页面刷新后先把上次缓存的定位点补传掉 */
    tracker.flush(true);
  } catch (err) {
    if (err.code === 401) {
      API.setToken('');
      $('#login').classList.remove('hidden');
    } else {
      toast(err.message || '加载失败');
    }
  }
}

/* ---------------- 任务 ---------------- */
async function loadTasks() {
  const list = $('#taskList');
  try {
    const data = await API.get(`/tasks?status=${S.filter}`);
    S.tasks = data.list;
    renderTasks();
  } catch (err) {
    list.innerHTML = `<div class="empty">任务加载失败：${err.message}</div>`;
  }
}

function badgeOf(task) {
  if (task.status !== 'done' && task.deadline) {
    const d = new Date(task.deadline.replace(' ', 'T'));
    if (d.getTime() < Date.now()) return '<span class="badge danger">已超时</span>';
  }
  const cls = { pending: 'warn', accepted: 'blue', picking: 'blue', delivering: 'blue', done: 'ok' };
  return `<span class="badge ${cls[task.status] || ''}">${STATUS_TEXT[task.status] || task.status}</span>`;
}

function actionButtons(task) {
  const id = task.id;
  if (task.status === 'pending') {
    return `<button class="btn primary" data-act="accept" data-id="${id}">立即接单</button>
            <button class="btn ghost" data-act="detail" data-id="${id}">详情</button>`;
  }
  if (task.status === 'accepted') {
    return `<button class="btn blue" data-act="picking" data-id="${id}">已取货</button>
            <button class="btn ghost" data-act="detail" data-id="${id}">详情</button>`;
  }
  if (task.status === 'picking') {
    return `<button class="btn blue" data-act="delivering" data-id="${id}">开始配送</button>
            <button class="btn ghost" data-act="detail" data-id="${id}">详情</button>`;
  }
  if (task.status === 'delivering') {
    return `<button class="btn ok" data-act="done" data-id="${id}">确认送达</button>
            <button class="btn ghost" data-act="nav" data-id="${id}">导航</button>`;
  }
  return `<button class="btn ghost" data-act="nav" data-id="${id}">查看轨迹</button>`;
}

function renderTasks() {
  const box = $('#taskList');
  if (!S.tasks.length) {
    box.innerHTML = '<div class="empty">当前筛选下没有任务<br>试试切换上方状态或点刷新</div>';
    return;
  }
  box.innerHTML = S.tasks.map((t) => `
    <div class="card task ${t.status}" data-act="detail" data-id="${t.id}">
      <div class="row1">
        <span class="no">${t.order_no}</span>
        ${badgeOf(t)}
      </div>
      <div class="goods">${t.goods || '配送包裹'}</div>
      <div class="addr">${t.customer_name} · ${t.customer_phone}<br>${t.customer_address}</div>
      <div class="metrics">
        <span>距离 <b>${fmtDistance(t.distance_m)}</b></span>
        <span>预计 <b>${t.eta_min}</b> 分</span>
        <span>COD ${t.cod_vnd ? money(t.cod_vnd) : '无'}</span>
      </div>
      <div class="actions">${actionButtons(t)}</div>
    </div>
  `).join('');
}

async function acceptTask(id) {
  try {
    await API.post(`/tasks/${id}/accept`);
    toast('接单成功，记得开启实时定位');
    await loadTasks();
  } catch (err) { toast(err.message); }
}

async function changeStatus(id, status) {
  try {
    const data = await API.post(`/tasks/${id}/status`, { status });
    toast(status === 'done' ? '已送达，轨迹已沉淀为路线样本' : '状态已更新');
    await loadTasks();
    if (status === 'done' && data.route_summary) {
      toast(`本次路线 ${fmtDistance(data.route_summary.distance_m)}，已加入推荐样本库`, 2600);
    }
  } catch (err) { toast(err.message); }
}

/* ---------------- 任务详情弹层 ---------------- */
function openSheet(html) {
  const sheet = $('#sheet');
  sheet.innerHTML = html;
  sheet.classList.add('show');
  $('#mask').classList.add('show');
}

function closeSheet() {
  $('#sheet').classList.remove('show');
  $('#mask').classList.remove('show');
}

async function showTaskDetail(id) {
  try {
    const t = await API.get(`/tasks/${id}`);
    S.currentTask = t;
    openSheet(`
      <h3>${t.order_no}</h3>
      <div class="sub">${STATUS_TEXT[t.status]} · 承诺 ${t.deadline || '--'} 前送达</div>
      <div class="kv"><span class="k">商品</span><span class="v">${t.goods || '--'}</span></div>
      <div class="kv"><span class="k">重量</span><span class="v">${t.weight_kg} kg</span></div>
      <div class="kv"><span class="k">收件人</span><span class="v">${t.customer_name} · ${t.customer_phone}</span></div>
      <div class="kv"><span class="k">地址</span><span class="v" style="max-width:60%;text-align:right">${t.customer_address}</span></div>
      <div class="kv"><span class="k">代收货款</span><span class="v">${t.cod_vnd ? money(t.cod_vnd) : '无'}</span></div>
      <div class="kv"><span class="k">配送费</span><span class="v">${money(t.fee_vnd)}</span></div>
      <div class="kv"><span class="k">距离 / 预计</span><span class="v">${fmtDistance(t.distance_m)} · ${t.eta_min} 分钟</span></div>
      ${t.note ? `<div class="kv"><span class="k">备注</span><span class="v" style="max-width:60%;text-align:right">${t.note}</span></div>` : ''}
      <div class="actions" style="display:flex;gap:8px;margin-top:16px">
        <button class="btn primary" style="flex:1" data-act="nav" data-id="${t.id}">在地图查看路线</button>
        <button class="btn ghost" data-act="close">关闭</button>
      </div>
    `);
  } catch (err) { toast(err.message); }
}

/* ---------------- 地图 ---------------- */
function updateHud(distance, eta) {
  if (!S.currentTask) return;
  $('#mapTaskNo').textContent = S.currentTask.order_no;
  $('#mapTaskAddr').textContent = S.currentTask.customer_address;
  if (distance != null) $('#mapDistance').textContent = fmtDistance(distance);
  $('#mapEta').textContent = eta != null ? `约 ${eta} 分钟` : '距客户';
}

async function selectTaskOnMap(taskId) {
  try {
    const t = await API.get(`/tasks/${taskId}`);
    S.currentTask = t;
    tracker.setTask(t.id);
    const rec = await API.get(`/tasks/${t.id}/route-recommend`);
    S.currentRoute = rec;
    let track = [];
    try {
      const tr = await API.get(`/rider/track?task_id=${t.id}&limit=300`);
      track = tr.points;
    } catch (e) { /* 无轨迹时忽略 */ }
    const rider = await API.get('/rider/location/latest');
    S.map.setData({
      rider: { ...rider, source: tracker.state === 'running' ? (tracker.simTimer ? 'sim' : 'gps') : 'gps' },
      customer: { lat: t.customer_lat, lng: t.customer_lng },
      route: rec.points,
      track,
    });
    updateHud(rec.distance_m, Math.round(rec.duration_s / 60));
    toast(`推荐路线：${rec.distance_m} 米，来源${rec.source === 'history' ? '历史轨迹' : '直线估算'}`);
    closeSheet();
    switchView('map');
  } catch (err) { toast(err.message); }
}

function ensureRouteForSim() {
  if (S.currentRoute && S.currentRoute.points && S.currentRoute.points.length > 1) {
    return S.currentRoute.points;
  }
  if (!S.currentTask) return null;
  const from = { lat: S.currentTask.rider_lat, lng: S.currentTask.rider_lng };
  const to = { lat: S.currentTask.customer_lat, lng: S.currentTask.customer_lng };
  const pts = [];
  for (let i = 0; i <= 18; i++) {
    const t = i / 18;
    pts.push({ lat: from.lat + (to.lat - from.lat) * t, lng: from.lng + (to.lng - from.lng) * t });
  }
  return pts;
}

/* ---------------- 运营 ---------------- */
async function loadOps() {
  try {
    const data = await API.get('/ops/summary');
    renderStats(data);
    const products = await API.get('/ops/products?limit=50');
    renderProducts(products);
    await loadAlerts();
    S.opsLoaded = true;
  } catch (err) {
    toast('运营数据加载失败：' + err.message);
  }
}

function renderStats(d) {
  const o = d.orders;
  const cards = [
    { k: '今日订单', v: o.today_total, cls: '' },
    { k: '进行中', v: o.doing, cls: '' },
    { k: '超时订单', v: o.overdue, cls: o.overdue ? 'danger' : 'ok' },
    { k: '待处理异常', v: d.alerts.open, cls: d.alerts.open ? 'warn' : 'ok' },
    { k: '商品资料', v: d.products.total, cls: '' },
    { k: '平均价格', v: (d.products.avg_price_vnd / 1000).toFixed(0) + 'k', cls: '' },
  ];
  $('#opsStats').innerHTML = cards.map((c) => `
    <div class="stat ${c.cls}"><div class="v">${c.v}</div><div class="k">${c.k}</div></div>
  `).join('');
}

function renderProducts(data) {
  const box = $('#productBox');
  $('#productCount').textContent = data.total ? `共 ${data.total} 条` : '';
  if (!data.list.length) {
    box.innerHTML = '<div class="empty">还没有商品数据<br>点右上角「运行爬虫」抓取演示商城</div>';
    return;
  }
  const icon = { 数码配件: '🎧', 食品饮料: '☕', 美妆个护: '🧴', 鞋服箱包: '👟', 家居日用: '🍳', 其他: '📦' };
  box.innerHTML = data.list.map((p) => `
    <div class="product">
      <div class="thumb">${icon[p.category] || '📦'}</div>
      <div class="info">
        <div class="t">${p.title}</div>
        <div class="m">
          <span>${p.category || '未分类'}</span>
          ${p.brand ? `<span>${p.brand}</span>` : ''}
          <span>销量 ${p.sold_count}</span>
          <span class="pill ${p.extract_mode === 'llm' ? 'ai' : 'rule'}">
            ${p.extract_mode === 'llm' ? 'AI 抽取' : '规则抽取'} ${Math.round((p.confidence || 0) * 100)}%
          </span>
        </div>
      </div>
      <div class="price">${money(p.price_vnd)}</div>
    </div>
  `).join('');
}

async function loadAlerts() {
  const data = await API.get('/ops/alerts?status=open');
  const box = $('#alertBox');
  if (!data.list.length) {
    box.innerHTML = '<div class="empty">暂无待处理异常</div>';
    return;
  }
  box.innerHTML = data.list.map((a) => `
    <div class="alert-item ${a.level}">
      <div class="lv"></div>
      <div class="msg">
        ${a.message}
        <div class="time">${timeAgo(a.created_at)}</div>
      </div>
      <button class="btn sm ghost" data-alert="${a.id}">处理</button>
    </div>
  `).join('');
}

async function runCrawler() {
  if (S.crawlerBusy) return;
  S.crawlerBusy = true;
  const btn = $('#btnCrawl');
  const origin = btn.textContent;
  btn.innerHTML = '<span class="spinner"></span> 抓取中';
  btn.disabled = true;
  try {
    const r = await API.post('/ops/crawler/run', { limit: 8 }, { timeout: 60000 });
    toast(`抓取 ${r.pages} 页：新增 ${r.inserted}，更新 ${r.updated}，异常 ${r.invalid}，生成提醒 ${r.alerts_created}`, 3200);
    await loadOps();
  } catch (err) {
    toast('抓取失败：' + err.message);
  } finally {
    S.crawlerBusy = false;
    btn.textContent = origin;
    btn.disabled = false;
  }
}

/* ---------------- 我的 ---------------- */
function renderMeStats(me) {
  const s = me.stats || {};
  $('#meStats').innerHTML = `
    <div class="kv"><span class="k">累计任务</span><span class="v">${s.total || 0} 单</span></div>
    <div class="kv"><span class="k">已送达</span><span class="v">${s.done || 0} 单</span></div>
    <div class="kv"><span class="k">配送费合计</span><span class="v">${money(s.income_vnd)}</span></div>
  `;
}

async function loadMe() {
  try {
    const me = await API.get('/auth/me');
    S.rider = me;
    renderMeStats(me);
    const logs = await API.get('/ops/logs?limit=8');
    const box = $('#logBox');
    if (!logs.list.length) {
      box.innerHTML = '<div class="empty">暂无异常记录</div>';
    } else {
      box.innerHTML = logs.list.map((l) => `
        <div class="kv" style="display:block">
          <div style="font-size:12.5px">${l.message}</div>
          <div style="font-size:10.5px;color:#adb5bd;margin-top:4px">
            ${l.level} · ${timeAgo(l.created_at)} · 已上报服务端
          </div>
        </div>
      `).join('');
    }
    updateDiag();
  } catch (err) { /* 静默 */ }
}

function updateDiag() {
  const permText = { granted: '已允许', denied: '已拒绝', prompt: '待授权', unknown: '未知' };
  $('#diagPerm').textContent = permText[tracker.permission] || tracker.permission;
  const stateText = { idle: '未开启', running: '定位中', paused: '已暂停', error: '异常' };
  $('#diagState').textContent = stateText[tracker.state] || tracker.state;
  const dot = $('#diagDot');
  dot.className = 'dot-status ' + (tracker.state === 'running' ? 'on'
    : tracker.state === 'error' ? 'err' : tracker.state === 'paused' ? 'warn' : '');

  $('#diagLast').textContent = tracker.lastUpload
    ? `${tracker.lastUpload.saved} 点 · ${tracker.lastUpload.at.toLocaleTimeString('zh-CN', { hour12: false })}`
    : '--';
  $('#diagRtt').textContent = tracker.lastRtt ? tracker.lastRtt + ' ms' : '--';
  $('#diagQueue').textContent = tracker.queueLength();
  $('#diagNet').textContent = navigator.onLine ? '在线' : '离线（已缓存）';
  $('#diagErr').textContent = tracker.errors;

  const dotTop = $('#gpsDot');
  const textTop = $('#gpsText');
  if (tracker.state === 'running') {
    dotTop.className = 'dot on';
    textTop.textContent = tracker.simTimer ? '模拟定位中' : '定位中';
  } else if (tracker.state === 'paused') {
    dotTop.className = 'dot warn';
    textTop.textContent = '已暂停';
  } else if (tracker.state === 'error') {
    dotTop.className = 'dot err';
    textTop.textContent = '定位异常';
  } else {
    dotTop.className = 'dot';
    textTop.textContent = '未开启定位';
  }
}

/* ---------------- 事件绑定 ---------------- */
function bindEvents() {
  $('#btnLogin').addEventListener('click', doLogin);
  $('#loginPass').addEventListener('keydown', (e) => { if (e.key === 'Enter') doLogin(); });

  $$('.tabbar .tab').forEach((tab) => {
    tab.addEventListener('click', () => switchView(tab.dataset.view));
  });

  $$('#chips .chip').forEach((chip) => {
    chip.addEventListener('click', () => {
      $$('#chips .chip').forEach((c) => c.classList.remove('active'));
      chip.classList.add('active');
      S.filter = chip.dataset.status;
      loadTasks();
    });
  });

  $('#refreshTasks').addEventListener('click', loadTasks);
  $('#refreshAlerts').addEventListener('click', loadAlerts);
  $('#btnCrawl').addEventListener('click', runCrawler);

  /* 任务列表事件委托 */
  $('#taskList').addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-act]');
    if (!btn) return;
    e.stopPropagation();
    const id = +btn.dataset.id;
    const act = btn.dataset.act;
    if (act === 'accept') return acceptTask(id);
    if (act === 'detail') return showTaskDetail(id);
    if (act === 'nav') return selectTaskOnMap(id);
    if (act === 'picking' || act === 'delivering' || act === 'done') {
      return changeStatus(id, act);
    }
  });

  /* 弹层 */
  $('#mask').addEventListener('click', closeSheet);
  $('#sheet').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-act]');
    if (!btn) return;
    if (btn.dataset.act === 'close') return closeSheet();
    if (btn.dataset.act === 'nav') return selectTaskOnMap(+btn.dataset.id);
  });

  /* 地图工具 */
  $('#mapCenter').addEventListener('click', () => S.map.centerOn('rider'));
  $('#mapFit').addEventListener('click', () => { S.map.fit(); S.map.draw(); });
  $('#btnLocate').addEventListener('click', () => {
    const ok = tracker.start();
    if (ok) toast('已开启定位，每 5 秒批量上报一次');
    updateDiag();
  });
  $('#btnStop').addEventListener('click', () => { tracker.stop(); updateDiag(); });

  $('#btnRoute').addEventListener('click', async () => {
    if (!S.currentTask) {
      toast('请先在任务页点「导航」选择一单');
      return;
    }
    await selectTaskOnMap(S.currentTask.id);
  });

  $('#btnSim').addEventListener('click', () => {
    if (!S.currentTask) {
      toast('请先选择一单任务再模拟');
      return;
    }
    const route = ensureRouteForSim();
    if (!route) return toast('没有可用路线');
    switchView('map');
    tracker.simulate(route);
    toast('模拟骑行开始，观察定位点与距离变化');
    updateDiag();
  });

  /* 异常处理 */
  $('#alertBox').addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-alert]');
    if (!btn) return;
    try {
      await API.post(`/ops/alerts/${btn.dataset.alert}/handle`);
      await loadAlerts();
      const s = await API.get('/ops/summary');
      renderStats(s);
    } catch (err) { toast(err.message); }
  });

  /* 定位器事件 */
  tracker.on('point', (p) => {
    S.map.setRider({ lat: p.lat, lng: p.lng, accuracy: p.accuracy, source: p.source });
    if (S.currentTask) {
      const d = haversine(p, { lat: S.currentTask.customer_lat, lng: S.currentTask.customer_lng }) * 1.28;
      updateHud(Math.round(d), Math.max(1, Math.round(d / 4.2 / 60)));
    }
    updateDiag();
  });
  tracker.on('upload', ({ data, rtt }) => {
    $('#offlineBar').classList.remove('show');
    if (data.distance_m != null) updateHud(data.distance_m, data.eta_min);
    updateDiag();
    if (data.saved) {
      $('#diagLast').textContent = `${data.saved} 点 · ${new Date().toLocaleTimeString('zh-CN', { hour12: false })}`;
    }
  });
  tracker.on('state', () => updateDiag());
  tracker.on('permission', () => updateDiag());
  tracker.on('error', (msg) => { toast(msg, 2800); updateDiag(); });
  tracker.on('offline', ({ queued, retryIn }) => {
    $('#offlineBar').classList.add('show');
    $('#offlineBar').textContent = `上报失败，${queued} 个点已缓存，${Math.round(retryIn / 1000)} 秒后重试`;
    updateDiag();
  });

  /* 网络与前后台 */
  window.addEventListener('online', () => {
    $('#offlineBar').classList.remove('show');
    toast('网络已恢复，开始补传缓存点');
    tracker.flush(true);
    updateDiag();
  });
  window.addEventListener('offline', () => {
    $('#offlineBar').textContent = '网络已断开，定位点本地缓存，恢复后自动补传';
    $('#offlineBar').classList.add('show');
    updateDiag();
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) tracker.pause('页面隐藏，已暂停定位');
    else { tracker.resume(); tracker.flush(true); }
    updateDiag();
  });
  window.addEventListener('resize', () => S.map.resize());
}

/* ---------------- 启动 ---------------- */
document.addEventListener('DOMContentLoaded', async () => {
  S.map = new CanvasMap($('#mapCanvas'));
  bindEvents();
  await tracker.initPermission();
  updateDiag();
  if (API.getToken()) {
    $('#login').classList.add('hidden');
    await boot();
  } else {
    $('#login').classList.remove('hidden');
  }
});
