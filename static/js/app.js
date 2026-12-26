/* 页面逻辑：登录、任务、地图、运营、我的 */
const S = {
  rider: null,
  tasks: [],
  filter: 'pending',
  currentTask: null,
  currentRoute: null,
  map: null,
  opsLoaded: false,
  crawlerBusy: false,
  muted: true,
  mapMode: 'overview',
  follow: true,
  online: false,
  autoBusy: false,
  chat: [],
  chatBusy: false,
  settings: {
    mode: 'dispatch',
    limit: 5,
    area: '南山区科技园科苑南路',
    areaLat: 22.5404,
    areaLng: 113.9346,
    areaRadius: 3,
    autoAccept: false,
    special: false,
  },
};

const STATUS_TEXT = {
  pending: '待接单', accepted: '待取货', picking: '已取货',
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
  return '¥' + Number(v || 0).toFixed(2);
}

/* 客户电话脱敏：张****** 尾号1234 */
function maskPhone(name, phone) {
  const head = (name || '').slice(0, 1) || '客';
  const tail = (phone || '').slice(-4) || '----';
  return `${head}****** 尾号${tail}`;
}

/* 把时间戳/时间串格式化成 HH:MM */
function hhmm(date) {
  const d = date instanceof Date ? date : new Date(date);
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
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
/* 按登录角色渲染导航：运营模块只对管理员开放，骑手端不出现入口 */
function applyRole(role) {
  const isAdmin = (role || (S.rider && S.rider.role)) === 'admin';
  const opsTab = document.querySelector('.tab[data-view="ops"]');
  if (opsTab) opsTab.style.display = isAdmin ? '' : 'none';
  if (!isAdmin && $('#view-ops').classList.contains('active')) switchView('tasks');
  /* 异常日志属于运营侧数据，骑手端连入口带卡片一起隐藏 */
  const logCard = $('#meLogCard');
  if (logCard) logCard.style.display = isAdmin ? '' : 'none';
  $$('[data-me="logs"]').forEach((el) => { el.style.display = isAdmin ? '' : 'none'; });
  const badge = document.querySelector('.me-badge');
  if (badge) badge.textContent = `✦ ${isAdmin ? '管理员' : '骑手'} · ${S.online ? '在线' : '离线'}`;
  document.body.dataset.role = isAdmin ? 'admin' : 'rider';
}

function switchView(name) {
  $$('.view').forEach((v) => v.classList.toggle('active', v.id === 'view-' + name));
  $$('.tabbar .tab').forEach((t) => t.classList.toggle('active', t.dataset.view === name));
  if (name === 'map') {
    loadTraffic();
    /* 进入地图即请求真实定位：位置一律以设备上报的坐标为准 */
    if (tracker.state === 'idle' && !S.locateStopped && navigator.geolocation) {
      tracker.start();
    }
    $('#mapEngine').textContent = S.map instanceof AmapMap ? '高德地图' : '演示底图';
    if (!S.currentTask) {
      renderTaskCard(null);
      setMapMode('overview');
    }
    setTimeout(() => {
      S.map.resize();
      if (!S.route) S.map.fit();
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
  loadSettings();
  try {
    const me = await API.get('/auth/me');
    S.rider = me;
    const tbAvatar = $('#tbAvatar');
    if (tbAvatar) tbAvatar.textContent = me.name.slice(0, 1);
    $('#meName').textContent = `${me.name} ›`;
    $('#meAvatar').textContent = me.name.slice(0, 1);
    applyRole(me.role);
    renderMeStats(me);
    await tracker.initPermission();
    const latest = await API.get('/rider/location/latest');
    S.map.setData({ rider: { ...latest, source: 'gps' } });
    updateDiag();
    updateOnline();
    await loadTasks();
    renderMeStats(me);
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
    const data = await API.get('/tasks?status=all');
    S.tasks = data.list;
    S.summary = data.summary || {};
    renderSummary();
    renderTasks();
    maybeAutoAccept();
  } catch (err) {
    list.innerHTML = `<div class="empty">任务加载失败：${err.message}</div>`;
  }
}

function renderSummary() {
  const s = S.summary || {};
  const box = $('#orderSummary');
  if (box) {
    box.innerHTML = `共 ${s.total || 0} 单：待接单 <b>${s.pending || 0}</b> 单 · `
      + `待取货 <b>${s.accepted || 0}</b> 单 · 配送中 <b>${s.delivering || 0}</b> 单`
      + (S.online ? '' : '<span class="offline-tip">未上线 · 暂不可抢单</span>');
  }
  const bell = $('#bellCount');
  if (bell) {
    const active = (s.accepted || 0) + (s.delivering || 0);
    bell.textContent = active > 99 ? '99+' : active;
    bell.style.display = active ? 'block' : 'none';
  }
  const banner = $('#newsBanner');
  if (banner) banner.classList.toggle('hidden', !(s.pending > 0));
}

function updateOnline() {
  const running = !!S.online;
  const btn = $('#onlineText');
  if (btn) btn.textContent = running ? '下线休息' : '上线接单';
  const pill = $('#gpsPill');
  if (pill) pill.classList.toggle('online', running);
  const txt = $('#gpsText');
  if (txt && !tracker.simTimer) txt.textContent = running ? '上线中' : '下线中';
  const badge = document.querySelector('.me-badge');
  if (badge) {
    const isAdmin = (S.rider && S.rider.role) === 'admin';
    badge.textContent = `✦ ${isAdmin ? '管理员' : '骑手'} · ${running ? '在线' : '离线'}`;
  }
}

function filteredTasks() {
  const f = S.filter || 'all';
  if (f === 'all') return S.tasks;
  if (f === 'delivering') return S.tasks.filter((t) => t.status === 'picking' || t.status === 'delivering');
  return S.tasks.filter((t) => t.status === f);
}

function timeText(task) {
  const dl = task.deadline ? task.deadline.slice(11, 16) : '--:--';
  const m = task.remain_min;
  if (m == null) return `请在 ${dl} 前送达`;
  if (m < 0) {
    const over = Math.abs(m);
    const text = over > 1440 ? `${Math.round(over / 1440)} 天` : (over > 90 ? `${Math.round(over / 60)} 小时` : `${over} 分钟`);
    return `<span class="overdue">已超时 ${text}</span>（${dl} 前应送达）`;
  }
  if (m > 90) return `剩余 ${Math.round(m / 60)} 小时内（${dl} 前）送达`;
  return `剩余 ${m} 分钟内（${dl} 前）送达`;
}

function tagList(task) {
  const tags = [];
  if (task.cod_vnd) tags.push(`代收货款 ${money(task.cod_vnd)}`);
  if (task.weight_kg >= 3) tags.push('重货加价');
  if (task.status === 'accepted') tags.push('商家确认已出货');
  if (task.status === 'picking' || task.status === 'delivering') tags.push('配送中');
  if (task.status === 'pending' && task.remain_min != null
      && task.remain_min >= 0 && task.remain_min <= 60) tags.push('时效紧张');
  return tags.map((x) => `<span class="reward-tag">${x}</span>`).join('');
}

function bidButton(task) {
  /* 未上线时只允许查看订单信息，抢单按钮置灰并提示先上线 */
  if (task.status === 'pending' && !S.online) {
    return `<button class="btn-bid ghost locked" data-act="needonline" data-id="${task.id}">上线后接单</button>`;
  }
  const map = {
    pending: ['accept', '抢 单'],
    accepted: ['picking', '确认取货'],
    picking: ['delivering', '开始配送'],
    delivering: ['done', '确认送达'],
    done: ['detail', '查看详情'],
  };
  const [act, label] = map[task.status] || ['detail', '查看详情'];
  return `<button class="btn-bid ${task.status === 'done' ? 'ghost' : ''}" data-act="${act}" data-id="${task.id}">${label}</button>`;
}

function renderTasks() {
  const box = $('#taskList');
  const list = filteredTasks();
  if (!list.length) {
    box.innerHTML = '<div class="empty">该分类下暂无订单<br>切换上方标签看看其他订单</div>';
    return;
  }
  box.innerHTML = list.map((t) => `
    <div class="job-card ${t.status}" data-act="detail" data-id="${t.id}">
      <div class="job-head">
        <div class="job-time">${timeText(t)}</div>
        <div class="job-price">
          <b>${t.fee_vnd ? money(t.fee_vnd) : '--'}</b>
          <small>含配送费 · 奖励另计</small>
        </div>
      </div>
      <div class="reward-row">${tagList(t)}</div>
      <div class="stop-row">
        <span class="dist">${t.pickup_distance_m != null ? fmtDistance(t.pickup_distance_m) : '--'}</span>
        <div class="stop-main">
          <div class="stop-name"><i class="pin pickup">取</i>${t.shop_name || '取货商家'}
            <button class="mini-nav" data-act="nav" data-id="${t.id}">导航</button></div>
          <div class="stop-addr">${t.shop_addr || '待商家补充地址'}</div>
        </div>
      </div>
      <div class="stop-row">
        <span class="dist">${fmtDistance(t.distance_m)}</span>
        <div class="stop-main">
          <div class="stop-name"><i class="pin deliver">送</i>${t.customer_name}
            <button class="mini-nav" data-act="nav" data-id="${t.id}">导航</button></div>
          <div class="stop-addr">${t.customer_address}</div>
        </div>
      </div>
      <div class="goods-row">货品：${t.goods || '配送包裹'} · ${t.weight_kg || 1} kg · 1 件</div>
      ${bidButton(t)}
    </div>`).join('');
}

async function acceptTask(id) {
  if (!S.online) {
    toast('请先点击底部「上线接单」，上线后才能抢单');
    return;
  }
  /* 同时接单量只做提醒：超出仍可抢单，但提示注意时效 */
  const over = activeCount() >= S.settings.limit;
  try {
    await API.post(`/tasks/${id}/accept`);
    toast(over
      ? `接单成功，已超出同时接单量 ${S.settings.limit} 单，注意时效`
      : '接单成功，记得开启实时定位');
    await loadTasks();
  } catch (err) { toast(err.message); }
}

async function changeStatus(id, status) {
  /* 送达前先本地校验距离，不在签收点 10 米内直接弹居中提示，不发请求 */
  if (status === 'done') {
    const t = S.tasks.find((x) => x.id === id) || S.currentTask;
    const d = distanceToCustomer(t, S.lastPoint);
    if (d != null && d > ARRIVE_RADIUS) {
      showDialog('你未到达送货点附近',
        `当前距签收点约 ${Math.round(d)} 米，进入 ${ARRIVE_RADIUS} 米范围内才能确认送达`);
      return;
    }
  }
  try {
    const data = await API.post(`/tasks/${id}/status`, { status });
    if (status === 'done') finishNavigation();
    toast(status === 'done' ? '已送达，轨迹已沉淀为路线样本' : '状态已更新');
    await loadTasks();
    if (status === 'done' && data.route_summary) {
      toast(`本次路线 ${fmtDistance(data.route_summary.distance_m)}，已加入推荐样本库`, 2600);
    }
  } catch (err) {
    /* 后端兜底校验（无本地定位、定位过期等情况）同样弹居中提示 */
    if (status === 'done' && err.message && err.message.indexOf('未到达送货点') >= 0) {
      showDialog('你未到达送货点附近', err.message);
      return;
    }
    toast(err.message);
  }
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

/* ---------------- 居中弹窗与导航收尾 ---------------- */
/* 与后端 config.ARRIVE_RADIUS_M 保持一致：签收点 10 米内才允许确认送达 */
const ARRIVE_RADIUS = 10;

function showDialog(title, text, okText = '知道了', icon = '📍') {
  $('#dlgTitle').textContent = title;
  $('#dlgText').textContent = text || '';
  $('#dlgOk').textContent = okText;
  $('#dlgIcon').textContent = icon;
  $('#dlgMask').classList.add('show');
  $('#dlg').classList.add('show');
}

function hideDialog() {
  $('#dlgMask').classList.remove('show');
  $('#dlg').classList.remove('show');
}

/* 结束导航：清路线、清当前订单、退出详细导航态；可在任何视图调用 */
function finishNavigation(message) {
  speak('');
  S.route = null;
  S.currentRoute = null;
  S.currentTask = null;
  S.arrived = false;
  S.traveled = 0;
  if (S.map && S.map.setData) {
    S.map.setData({ route: [], segments: [], track: [], shop: null, customer: null });
  }
  renderTaskCard(null);
  if (S.mapMode === 'nav') setMapMode('overview');
  if (message) toast(message, 3200);
}

/* 骑手当前定位到本单签收点的直线距离（米）；无定位或无订单时返回 null */
function distanceToCustomer(task, point) {
  if (!task || !point || task.customer_lat == null) return null;
  return haversine(point, { lat: task.customer_lat, lng: task.customer_lng });
}

/* ---------------- 接单设置 ---------------- */
const SETTINGS_KEY = 'sz_rider_settings';

function loadSettings() {
  try {
    Object.assign(S.settings, JSON.parse(localStorage.getItem(SETTINGS_KEY) || '{}'));
  } catch (e) { /* 本地配置损坏时用默认值 */ }
}

function saveSettings() {
  localStorage.setItem(SETTINGS_KEY, JSON.stringify(S.settings));
}

/* ---------------- 常驻区域选点（高德地图） ---------------- */
let apMapObj = null;
let apCenter = null;
let apGeoSeq = 0;

/* 逆地理编码：返回 Promise，拿不到地址时返回空串 */
function geocodeAddress(pt) {
  return new Promise((resolve) => {
    if (!window.AMap) { resolve(''); return; }
    AMap.plugin('AMap.Geocoder', () => {
      const geo = new AMap.Geocoder({ radius: 300 });
      geo.getAddress([pt.lng, pt.lat], (status, result) => {
        if (status === 'complete' && result.regeocode) {
          const rc = result.regeocode;
          const poi = (rc.pois && rc.pois[0] && rc.pois[0].name) || '';
          const addr = rc.formattedAddress || '';
          resolve(poi ? `${poi} · ${addr}` : addr);
        } else {
          resolve('');
        }
      });
    });
  });
}

function openAreaPicker() {
  const lat = Number(S.settings.areaLat) || 22.5404;
  const lng = Number(S.settings.areaLng) || 113.9346;
  apCenter = { lat, lng, address: S.settings.area || '' };
  $('#areaPicker').classList.add('show');
  $('#apAddr').textContent = S.settings.area || '拖动地图或点一下地图，把中心点对准你的常驻区域';
  $$('#apRadius button').forEach((b) => b.classList.toggle(
    'on', Number(b.dataset.r) === Number(S.settings.areaRadius)));
  setTimeout(() => initAreaMap(lat, lng), 40);
}

function initAreaMap(lat, lng) {
  if (!window.AMap) {
    $('#apAddr').textContent = `高德地图未就绪，已按坐标 ${lat.toFixed(4)}, ${lng.toFixed(4)} 定位`;
    return;
  }
  if (!apMapObj) {
    apMapObj = new AMap.Map('apMap', {
      zoom: 14,
      center: [lng, lat],
      mapStyle: 'amap://styles/normal',
      showLabel: true,
    });
    apMapObj.on('moveend', () => {
      if (!$('#areaPicker').classList.contains('show')) return;
      const c = apMapObj.getCenter();
      apCenter = { lat: c.lat, lng: c.lng, address: '' };
      describeArea(apCenter);
    });
    /* 手指点一下地图，中心准星就移到该处，便于精准选点 */
    apMapObj.on('click', (e) => {
      if (!e.lnglat) return;
      apMapObj.setCenter([e.lnglat.lng, e.lnglat.lat]);
    });
  } else {
    apMapObj.setZoomAndCenter(14, [lng, lat]);
  }
  setTimeout(() => apMapObj.resize(), 40);
  describeArea(apCenter);
}

/* 中心点变化后异步解析地址；只接受最后一次请求的结果，避免旧结果覆盖新位置 */
function describeArea(pt) {
  const seq = ++apGeoSeq;
  $('#apAddr').textContent = `定位中 ${pt.lat.toFixed(5)}, ${pt.lng.toFixed(5)}`;
  geocodeAddress(pt).then((addr) => {
    if (seq !== apGeoSeq || !apCenter) return;
    if (addr) apCenter.address = addr;
    $('#apAddr').textContent = apCenter.address
      || `已选中心 ${apCenter.lat.toFixed(5)}, ${apCenter.lng.toFixed(5)}`;
  });
}

/* 保存：以地图当前中心为准，先取地址再落盘，保证「保存的就是看到的位置」 */
async function saveAreaPick() {
  const btn = $('#apDone');
  let lat = apCenter ? apCenter.lat : null;
  let lng = apCenter ? apCenter.lng : null;
  if (apMapObj) {
    const c = apMapObj.getCenter();
    lat = c.getLat ? c.getLat() : c.lat;
    lng = c.getLng ? c.getLng() : c.lng;
  }
  if (lat == null || lng == null) return;
  apGeoSeq += 1;                      // 让飞行中的旧逆地理结果失效
  if (btn.disabled) return;
  btn.disabled = true;
  btn.textContent = '保存中';
  const addr = await geocodeAddress({ lat, lng });
  S.settings.area = addr || `自定义区域（${lat.toFixed(4)}, ${lng.toFixed(4)}）`;
  S.settings.areaLat = lat;
  S.settings.areaLng = lng;
  saveSettings();
  renderSettings();
  btn.disabled = false;
  btn.textContent = '保存';
  $('#areaPicker').classList.remove('show');
  toast(`常驻区域已保存：${S.settings.area}`);
}

function bindAreaPicker() {
  $('#apClose').addEventListener('click', () => $('#areaPicker').classList.remove('show'));
  $('#apDone').addEventListener('click', saveAreaPick);
  $('#apRadius').addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-r]');
    if (!btn) return;
    S.settings.areaRadius = Number(btn.dataset.r);
    saveSettings();
    renderSettings();
    $$('#apRadius button').forEach((b) => b.classList.toggle('on', b === btn));
    toast(`派单半径已设为 ${btn.dataset.r} km`);
  });
}

function activeCount() {
  const rid = S.rider && S.rider.id;
  const list = (S.tasks || []).filter((t) => !rid || t.rider_id === rid || t.rider_id == null);
  return list.filter((t) =>
    t.status === 'accepted' || t.status === 'picking' || t.status === 'delivering').length;
}

function renderSettings() {
  const st = S.settings;
  $('#spModeText').textContent = st.mode === 'grab' ? '抢单模式' : '派单模式';
  $('#spLimit').textContent = st.limit;
  $('#spArea').innerHTML = `${st.area}<i class="sp-coord">${Number(st.areaLat).toFixed(4)}, `
    + `${Number(st.areaLng).toFixed(4)}</i> <em>${st.areaRadius || 3}km ›</em>`;
  $('#spSpecial').innerHTML = st.special
    ? '已开启 <b>特价单优先</b>'
    : '未开启权限 <b>如何获取?</b>';
  $('#spSpecial').classList.toggle('warn', !st.special);
  $('#spAuto').classList.toggle('on', !!st.autoAccept);
}

function openSettings() {
  renderSettings();
  $('#settingsPage').classList.add('show');
}

function closeSettings() {
  $('#settingsPage').classList.remove('show');
}

/* 自动接派单：派单模式下把新单接到「同时接单量」上限 */
async function maybeAutoAccept() {
  if (S.autoBusy || !S.settings.autoAccept) return;
  if (S.settings.mode !== 'dispatch') return;
  if (!S.online) return;
  const room = S.settings.limit - activeCount();
  if (room <= 0) return;
  const pending = (S.tasks || []).filter((t) => t.status === 'pending').slice(0, room);
  if (!pending.length) return;
  /* 派单优先派发常驻区域内的订单 */
  if (Number.isFinite(Number(S.settings.areaLat))) {
    const center = { lat: S.settings.areaLat, lng: S.settings.areaLng };
    const dist = (t) => haversine(center, {
      lat: t.shop_lat != null ? t.shop_lat : t.customer_lat,
      lng: t.shop_lng != null ? t.shop_lng : t.customer_lng,
    });
    pending.sort((a, b) => dist(a) - dist(b));
  }
  S.autoBusy = true;
  try {
    for (const t of pending) await API.post(`/tasks/${t.id}/accept`);
    toast(`派单助手已自动接单 ${pending.length} 单`);
    const data = await API.get('/tasks?status=all');
    S.tasks = data.list;
    S.summary = data.summary || {};
    renderSummary();
    renderTasks();
  } catch (e) { /* 失败留待下一轮 */ }
  S.autoBusy = false;
}

async function showTaskDetail(id) {
  try {
    const t = await API.get(`/tasks/${id}`);
    S.currentTask = t;
    openSheet(`
      <h3>${t.order_no}</h3>
      <div class="sub">${STATUS_TEXT[t.status]} · 承诺 ${t.deadline || '--'} 前送达</div>
      <div class="kv"><span class="k">取货商家</span><span class="v">${t.shop_name || '--'}</span></div>
      <div class="kv"><span class="k">取货地址</span><span class="v" style="max-width:60%;text-align:right">${t.shop_addr || '--'}</span></div>
      <div class="kv"><span class="k">送货地址</span><span class="v" style="max-width:60%;text-align:right">${t.customer_address}</span></div>
      <div class="kv"><span class="k">商品</span><span class="v">${t.goods || '--'}</span></div>
      <div class="kv"><span class="k">收件人</span><span class="v">${t.customer_name} · ${t.customer_phone}</span></div>
      <div class="kv"><span class="k">重量</span><span class="v">${t.weight_kg} kg</span></div>
      <div class="kv"><span class="k">商品明细</span><span class="v" style="max-width:62%;text-align:right">${(t.items || []).map((i) => `${i.name} x${i.qty || 1}`).join('、') || t.goods || '--'}</span></div>
      <div class="kv"><span class="k">实付金额</span><span class="v">${money(t.pay_total || t.cod_vnd)}</span></div>
      <div class="kv"><span class="k">配送费</span><span class="v">${money(t.fee_vnd)}</span></div>
      <div class="kv"><span class="k">${t.stage === 'pickup' ? '距取货点' : '距客户'}</span><span class="v">${fmtDistance(t.stage === 'pickup' ? t.pickup_distance_m : t.distance_m)} · ${t.stage === 'pickup' ? t.pickup_eta_min : t.eta_min} 分钟</span></div>
      ${t.note ? `<div class="kv"><span class="k">备注</span><span class="v" style="max-width:60%;text-align:right">${t.note}</span></div>` : ''}
      <div class="actions" style="display:flex;gap:8px;margin-top:16px">
        <button class="btn primary" style="flex:1" data-act="nav" data-id="${t.id}">${t.stage === 'pickup' ? '导航到取货点' : '导航到收货点'}</button>
        <button class="btn ghost" data-act="close">关闭</button>
      </div>
    `);
  } catch (err) { toast(err.message); }
}

/* ---------------- 地图与配送 ---------------- */
function loadTraffic(force) {
  if (S.trafficAt && !force && Date.now() - S.trafficAt < 300000) return;
  API.get('/traffic/roads').then((d) => {
    S.traffic = d;
    S.trafficAt = Date.now();
    S.map.setData({ roads: d.roads });
  }).catch(() => {});
}

/* 语音播报（默认静音，左侧按钮可切换） */
function speak(text) {
  if (S.muted !== false || !window.speechSynthesis || !text) return;
  try {
    speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = 'zh-CN';
    speechSynthesis.speak(utter);
  } catch (e) { /* 浏览器不支持时静默 */ }
}

/* 卡片：概览态（图1）填完整信息，导航态（图2）只填剩余时效与地址 */
function renderTaskCard(task, rec) {
  const set = (id, text) => {
    const el = $('#' + id);
    if (el) el.textContent = text;
  };
  if (!task) {
    set('ovRemainPrefix', '剩余');
    set('ovRemain', '--');
    set('ovDeadline', '分钟（--:-- 前送达）');
    set('ovNo', '#--');
    set('ovShopName', '暂无进行中的订单');
    set('ovShopAddr', '到任务页点「导航」开始配送');
    set('ovCustDist', '--');
    set('ovCustAddr', '--');
    set('ovCustPhone', '--');
    set('ovArriveTip', '建议到店时间 --:--');
    set('ovGoods', '货品 --');
    if ($('#ovItems')) $('#ovItems').innerHTML = '';
    set('tsRemainPrefix', '剩余');
    set('tsRemain', '--');
    set('tsDeadline', '分钟');
    set('tsAddr', '--');
    set('nfOrders', '送 0 单 ⌃');
    set('hudDist', '--');
    set('hudRoad', '进入 --');
    set('hudRemain', '--');
    set('hudEta', '--');
    set('hudSignals', '0 个');
    $('#altBubble').classList.remove('show');
    syncCardHeight();
    return;
  }
  const pickup = task.stage === 'pickup';
  const dl = task.deadline ? task.deadline.slice(11, 16) : '--:--';
  const remain = task.remain_min;
  const overdue = remain != null && remain < 0;
  const remainVal = overdue ? Math.abs(remain) : (remain != null ? remain : '--');
  const deadlineText = overdue ? `分钟（${dl} 前应送达）` : `分钟（${dl} 前送达）`;
  ['ov', 'ts'].forEach((prefix) => {
    set(`${prefix}RemainPrefix`, overdue ? '已超时' : '剩余');
    set(`${prefix}Remain`, remainVal);
    set(`${prefix}Deadline`, deadlineText);
  });
  const targetAddr = pickup
    ? (task.shop_addr || '商家地址待补充')
    : (task.customer_address || '收货地址待补充');
  set('tsAddr', targetAddr);
  set('ovNo', '#' + String(task.order_no || task.id).slice(-4));
  set('ovShopName', task.shop_name || '取货商家');
  set('ovShopAddr', task.shop_addr || '商家地址待补充');
  set('ovCustAddr', task.customer_address || '收货地址待补充');
  set('ovCustPhone', maskPhone(task.customer_name, task.customer_phone));
  set('ovCustDist', fmtDistance(pickup ? task.pickup_distance_m : task.distance_m));
  const eta = pickup ? task.pickup_eta_min : task.eta_min;
  const arriveAt = hhmm(new Date(Date.now() + (eta || 10) * 60000));
  set('ovArriveTip', pickup ? `建议 ${arriveAt} 到店` : `建议 ${arriveAt} 送达`);
  set('ovGoods', `货品 ${task.goods || '配送包裹'} · ${task.item_count || 1} 件 · 实付 ${money(task.pay_total || task.cod_vnd)}`);
  if ($('#ovItems')) {
    $('#ovItems').innerHTML = (task.items || []).map((i) => `
      <li><span>${i.name} x${i.qty || 1}</span><em>${money(i.price)}</em></li>`).join('');
  }
  const stageText = { pending: '接单', accepted: '上报到店', picking: '开始配送', delivering: '确认送达' };
  const nextStatus = { pending: 'accept', accepted: 'picking', picking: 'delivering', delivering: 'done' };
  const primary = $('#ovPrimary');
  if (primary) {
    primary.textContent = stageText[task.status] || '查看详情';
    primary.dataset.status = nextStatus[task.status] || '';
  }
  const active = activeCount();
  set('nfOrders', `送 ${active || 1} 单 ⌃`);
  if (rec && rec.distance_m != null) {
    set('hudRemain', fmtDistance(rec.distance_m));
    set('hudEta', `${Math.max(1, Math.round(rec.duration_s / 60))} 分钟`);
    set('hudSignals', `${rec.signals != null ? rec.signals : 0} 个`);
  }
  syncCardHeight();
}

/* 按当前卡片高度给缩放控件 / 骑行按钮留出位置 */
function syncCardHeight() {
  const el = S.mapMode === 'nav' ? $('#navFoot') : $('#taskSheet');
  const h = el ? el.offsetHeight : 0;
  document.documentElement.style.setProperty('--card-h', `${h || 320}px`);
}

/* 概览态（图1）↔ 详细导航态（图2） */
function setMapMode(mode) {
  S.mapMode = mode;
  const wrap = $('#mapWrap');
  wrap.classList.toggle('mode-overview', mode !== 'nav');
  wrap.classList.toggle('mode-nav', mode === 'nav');
  syncCardHeight();
  if (mode === 'nav') {
    renderNav(S.traveled || 0);
    if (S.map && S.map.setOverviewMode) S.map.setOverviewMode(false);
    if (S.map && S.map.setImmersive) S.map.setImmersive(true);
  } else if (S.map && S.map.fit) {
    if (S.map.setOverviewMode) S.map.setOverviewMode(true);
    S.map.fit();
    S.map.draw();
  }
}

/* 计算骑手点在路线上的已行驶里程（米） */
function progressOnRoute(points, p) {
  if (!points || points.length < 2) return 0;
  let best = 0, bestDist = Infinity, acc = 0;
  for (let i = 1; i < points.length; i++) {
    const a = points[i - 1], b = points[i];
    const segLen = haversine(a, b);
    const d = haversine(p, b);
    if (d < bestDist) { bestDist = d; best = acc + segLen; }
    acc += segLen;
  }
  return Math.min(best, acc);
}

/* 转向指引：按已行驶距离定位当前步骤，刷新顶部转向卡 */
function renderNav(traveled) {
  const r = S.route;
  if (!r) return;
  const steps = (r.steps || []).filter((s) => s.action !== 'arrive');
  const total = r.total || 1;
  const remaining = Math.max(0, total - (traveled || 0));
  const etaMin = Math.max(1, Math.round(((r.duration || 0) * (remaining / total)) / 60));
  S.traveled = traveled || 0;
  if (S.map && S.map.setTraveled) S.map.setTraveled(S.traveled);
  $('#hudRemain').textContent = fmtDistance(remaining);
  $('#hudEta').textContent = `${etaMin} 分钟`;
  $('#hudSignals').textContent = `${r.signals != null ? r.signals : 0} 个`;
  if (!steps.length) {
    $('#hudDist').textContent = '--';
    $('#hudRoad').textContent = remaining > 50 ? '按路况前往目的点' : '已到达目的地附近';
    return;
  }
  const stepTotal = steps.reduce((a, s) => a + s.distance_m, 0) || 1;
  const scale = total / stepTotal;
  let acc = 0, idx = steps.length - 1, leftInStep = 0;
  for (let i = 0; i < steps.length; i++) {
    const len = steps[i].distance_m * scale;
    if ((traveled || 0) < acc + len) {
      idx = i;
      leftInStep = acc + len - (traveled || 0);
      break;
    }
    acc += len;
  }
  const cur = steps[idx];
  const text = (cur.text || '').replace(/接驳路段/g, '主路');
  const parts = text.split('进入');
  $('#hudIcon').textContent = cur.icon || '↑';
  $('#hudDist').textContent = Math.max(0, Math.round(leftInStep));
  $('#hudRoad').textContent = parts.length > 1 ? `进入 ${parts[1]}` : text;
  if (S.lastSpokenIdx !== idx) {
    S.lastSpokenIdx = idx;
    speak(text);
  }
}

/* 备选路线气泡：少走多少米 / 用时差异 */
function renderAlt() {
  const box = $('#altBubble');
  const alts = (S.currentRoute && S.currentRoute.alternatives) || [];
  if (alts.length < 2 || !S.route || !S.route.strategy) {
    box.classList.remove('show');
    return;
  }
  const cur = alts.find((a) => a.strategy === S.route.strategy) || alts[0];
  const other = alts.find((a) => a.strategy !== cur.strategy);
  if (!other) { box.classList.remove('show'); return; }
  const diff = cur.distance_m - other.distance_m;
  const dt = Math.round((other.duration_s - cur.duration_s) / 60);
  $('#altTitle').textContent = `${other.label} · ${diff >= 0 ? '少' : '多'} ${fmtDistance(Math.abs(diff))}`;
  $('#altSub').textContent = Math.abs(dt) <= 1 ? '用时接近 相同' : `${dt > 0 ? '多' : '少'} ${Math.abs(dt)} 分钟`;
  box.dataset.strategy = other.strategy;
  box.classList.add('show');
}

/* 按实时路况规划路线并渲染导航卡片 */
async function selectTaskOnMap(taskId, strategy) {
  try {
    const t = await API.get(`/tasks/${taskId}`);
    S.currentTask = t;
    S.arrived = false;
    tracker.setTask(t.id);
    const q = `?to=${t.stage === 'pickup' ? 'pickup' : 'deliver'}`
      + (strategy ? `&strategy=${strategy}` : '');
    const rec = await API.get(`/tasks/${t.id}/route-recommend${q}`);
    S.currentRoute = rec;
    S.route = {
      points: rec.points,
      steps: rec.steps || [],
      total: rec.distance_m,
      duration: rec.duration_s,
      signals: rec.signals,
      strategy: rec.strategy || strategy || 'fastest',
      source: rec.source,
    };
    let track = [];
    try {
      const tr = await API.get(`/rider/track?task_id=${t.id}&limit=300`);
      track = tr.points;
    } catch (e) { /* 无轨迹时忽略 */ }
    const rider = await API.get('/rider/location/latest');
    S.map.setData({
      rider: { ...rider, source: tracker.simTimer ? 'sim' : 'gps' },
      shop: t.shop_lat ? { lat: t.shop_lat, lng: t.shop_lng, name: t.shop_name } : null,
      customer: { lat: t.customer_lat, lng: t.customer_lng },
      route: rec.points,
      segments: rec.segments || [],
      roads: S.traffic ? S.traffic.roads : [],
      track,
    });
    S.lastSpokenIdx = null;
    S.follow = true;
    renderTaskCard(t, rec);
    renderNav(0);
    renderAlt();
    closeSheet();
    switchView('map');
    setMapMode('overview');
    setTimeout(() => { S.map.fit(); S.map.draw(); }, 40);
    if (rec.source !== 'roadnet') toast(rec.reason || '路网不可用，已按直线估算', 2800);
  } catch (err) { toast(err.message); }
}

/* 定位点变化时刷新卡片与转向卡上的剩余距离 */
function updateCardDistance(p) {
  const t = S.currentTask;
  if (!t) return;
  const pickup = t.stage === 'pickup';
  const target = pickup
    ? { lat: t.shop_lat, lng: t.shop_lng }
    : { lat: t.customer_lat, lng: t.customer_lng };
  if (target.lat == null) return;
  const d = Math.round(haversine(p, target) * 1.28);
  /* 概览态与详细导航态的距离节点不同，逐个判空，避免抛错中断定位回调 */
  const distEl = $('#tsDist') || $('#ovCustDist');
  if (distEl) distEl.textContent = fmtDistance(d);
  if (S.route) {
    renderNav(progressOnRoute(S.route.points, p));
  } else {
    const remain = $('#hudRemain');
    const eta = $('#hudEta');
    if (remain) remain.textContent = fmtDistance(d);
    if (eta) eta.textContent = `${Math.max(1, Math.round(d / 4.2 / 60))} 分钟`;
  }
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
    renderOpsExtra(data);
    const products = await API.get('/ops/products?limit=50');
    renderProducts(products);
    await loadAlerts();
    S.opsLoaded = true;
    /* 运营页每 5 分钟自动刷新，模拟自动化巡检 */
    clearTimeout(S.opsTimer);
    S.opsTimer = setTimeout(() => {
      if ($('#view-ops').classList.contains('active')) loadOps();
    }, 300000);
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
    { k: '平均价格', v: money(d.products.avg_price_vnd), cls: '' },
  ];
  $('#opsStats').innerHTML = cards.map((c) => `
    <div class="stat ${c.cls}"><div class="v">${c.v}</div><div class="k">${c.k}</div></div>
  `).join('');
}

function renderOpsExtra(d) {
  const au = d.automation || {};
  const crawl = d.last_crawl || null;
  const total = au.product_total || 0;
  const ai = au.ai_items || 0;
  const llm = au.mode === 'llm';
  $('#autoFreq').textContent = `每 ${au.interval_min || 5} 分钟自动巡检`;
  $('#autoState').textContent = au.enabled === false ? '已关闭' : '自动巡检 · 运行中';
  $('#autoNext').textContent = au.next_run
    ? `${au.next_run}（${au.interval_min || 5} 分钟后）`
    : (au.enabled === false ? '未开启' : '等待首次巡检');
  if (crawl) {
    const start = crawl.started_at ? new Date(crawl.started_at.replace(' ', 'T')) : null;
    const end = crawl.finished_at ? new Date(crawl.finished_at.replace(' ', 'T')) : null;
    const dur = start && end ? ` · 耗时 ${Math.max(1, Math.round((end - start) / 1000))} 秒` : '';
    $('#autoLast').textContent = (crawl.finished_at || crawl.started_at || '--').slice(5, 16) + dur;
    $('#autoPages').textContent = `${crawl.pages || 0} 页 / ${crawl.items || 0} 件`;
    $('#autoState').textContent = crawl.status === 'success' ? '自动巡检 · 最近成功' : '自动巡检 · 运行中';
  } else {
    $('#autoLast').textContent = '尚未运行';
    $('#autoPages').textContent = '--';
  }
  $('#autoAi').textContent = total
    ? `${ai}/${total} 条（${Math.round(ai / total * 100)}%）${llm ? ' · DeepSeek' : ' · 规则模式'}`
    : (llm ? 'DeepSeek 已接入' : '规则模式（未配置密钥）');

  const box = $('#pipelineBox');
  if (!crawl) {
    box.innerHTML = '<div class="empty">暂无运行记录，点右上角「运行爬虫」</div>';
    $('#pipelineAt').textContent = '';
  } else {
    $('#pipelineAt').textContent = '数据来源：合作商家演示商城';
    const steps = [
      { t: '抓取商城页面', v: `${crawl.pages || 0} 页` },
      { t: '解析商品条目', v: `${crawl.items || 0} 件` },
      { t: 'AI 字段抽取', v: llm ? `${ai} 条走大模型` : '规则模式（未配置密钥）' },
      { t: '写入商品库', v: `${total} 条在库` },
    ];
    box.innerHTML = steps.map((s, i) => `
      <div class="pipe-step">
        <span class="pipe-idx">${i + 1}</span>
        <span class="pipe-name">${s.t}</span>
        <span class="pipe-val">${s.v}</span>
      </div>`).join('');
  }

  const hot = d.hot_goods || [];
  $('#hotBox').innerHTML = hot.length
    ? hot.map((h) => `
      <div class="hot-row">
        <span class="hot-name">${h.goods}</span>
        <span class="hot-meta">${h.c} 单 · ${money(h.fee)}</span>
      </div>`).join('')
      + '<div class="hot-tip">商品资料由爬虫自动采集，与订单明细联动用于补货与履约监控</div>'
    : '<div class="empty">暂无订单数据</div>';

  const links = d.shop_links || [];
  const linkBox = $('#linkBox');
  if (!links.length) {
    linkBox.innerHTML = '<div class="empty">运行爬虫后展示商家商品与订单的对应关系</div>';
    $('#linkAt').textContent = '';
  } else {
    $('#linkAt').textContent = '采集时间 ' + (links[0].crawled_at || '').slice(5, 16);
    linkBox.innerHTML = links.map((l) => `
      <div class="hot-row shop-link">
        <span class="hot-name">${l.shop}</span>
        <span class="hot-meta">在售 ${l.sku_count} 件 · 均价 ${money(l.avg_price)} · `
          + `订单 ${l.order_total} 单（在途 ${l.order_open}）</span>
      </div>`).join('')
      + '<div class="hot-tip">爬虫抓取的商家在售商品与骑手订单按商家自动对齐，'
      + '价格波动会生成履约异常提醒</div>';
  }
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
  const s = (me && me.stats) || {};
  const today = new Date().toISOString().slice(0, 10);
  const doneToday = (S.tasks || []).filter((t) => t.status === 'done'
    && String(t.delivered_at || t.created_at || '').slice(0, 10) === today);
  const orders = doneToday.length || s.done || 0;
  const income = doneToday.reduce((a, t) => a + (t.fee_vnd || 0), 0) || s.income_vnd || 0;
  S.meStats = { orders, income, done: s.done || 0, total: s.total || 0 };
  if ($('#meIncome')) $('#meIncome').textContent = Number(income).toFixed(2);
  if ($('#meOrders')) $('#meOrders').textContent = orders;
}

async function loadMe() {
  try {
    const me = await API.get('/auth/me');
    S.rider = me;
    applyRole(me.role);
    renderMeStats(me);
    const box = $('#logBox');
    /* 异常日志属于运营侧数据，骑手端整块已隐藏，不再请求 */
    if (me.role !== 'admin') {
      updateDiag();
      return;
    }
    const logs = await API.get('/ops/logs?limit=8');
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
/* ---------------- AI 小助手（服务中心） ---------------- */
function openService() {
  switchView('service');
  setTimeout(() => {
    const box = $('#svcChat');
    if (box) box.scrollTop = box.scrollHeight;
  }, 50);
}

function addMsg(role, html, note) {
  const box = $('#svcChat');
  const row = document.createElement('div');
  row.className = 'msg ' + role;
  row.innerHTML = role === 'bot'
    ? `<span class="msg-avatar">🤖</span><div class="bubble">${html}`
      + `${note ? `<em class="msg-note">${note}</em>` : ''}</div>`
    : `<div class="bubble">${html}</div>`;
  box.appendChild(row);
  box.scrollTop = box.scrollHeight;
  return row;
}

const escapeHtml = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;');

async function sendChat(raw) {
  const text = (raw || '').trim();
  if (!text || S.chatBusy) return;
  S.chatBusy = true;
  $('#svcInput').value = '';
  addMsg('me', escapeHtml(text));
  const typing = addMsg('bot', '正在输入…');
  typing.classList.add('typing');
  try {
    const data = await API.post('/assistant/chat', {
      message: text,
      history: S.chat.slice(-8),
    });
    typing.remove();
    const note = data.source === 'llm'
      ? ''
      : `大模型暂不可用，已使用内置指南（${data.reason || '未配置密钥'}）`;
    addMsg('bot', escapeHtml(data.reply).replace(/\n/g, '<br>'), note);
    S.chat.push({ role: 'user', content: text });
    S.chat.push({ role: 'assistant', content: data.reply });
    if (S.chat.length > 10) S.chat = S.chat.slice(-10);
  } catch (err) {
    typing.remove();
    addMsg('bot', '网络开小差了，请稍后再问一次');
  } finally {
    S.chatBusy = false;
  }
}

async function openLlmSetting() {
  let info = { configured: false, masked: '', model: 'deepseek-chat' };
  try { info = await API.get('/config/llm'); } catch (err) { /* 忽略，按未接入展示 */ }
  openSheet(`<h3>大模型接入</h3>
    <div class="sub">当前状态：${info.configured
      ? `已接入 ${info.masked} · 模型 ${info.model}`
      : '未接入，回答将使用内置业务指南'}</div>
    <div class="field"><label>API Key</label>
      <input id="llmKeyInput" type="password" placeholder="sk-..." autocomplete="off"></div>
    <button class="sheet-main" id="llmKeySave">保存并启用</button>`);
  const btn = $('#llmKeySave');
  btn.addEventListener('click', async () => {
    const key = ($('#llmKeyInput').value || '').trim();
    if (!key) return toast('请填写 API Key');
    try {
      const res = await API.post('/config/llm', { key });
      closeSheet();
      toast('已保存，当前密钥 ' + res.masked);
    } catch (err) { toast(err.message || '保存失败'); }
  });
}

function bindEvents() {
  /* ---------- 我的 ---------- */
  $('#view-me').addEventListener('click', (e) => {
    const item = e.target.closest('[data-me]');
    if (!item) return;
    const kind = item.dataset.me;
    const me = S.rider || {};
    const st = S.meStats || { orders: 0, income: 0, done: 0, total: 0 };
    if (kind === 'profile') {
      openSheet(`
        <h3>个人资料</h3>
        <div class="kv"><span class="k">姓名</span><span class="v">${me.name || '--'}</span></div>
        <div class="kv"><span class="k">手机号</span><span class="v">${me.phone || '--'}</span></div>
        <div class="kv"><span class="k">车辆</span><span class="v">${me.vehicle || '--'}</span></div>
        <div class="kv"><span class="k">所属站点</span><span class="v">深圳南山科技园站</span></div>
        <div class="actions" style="margin-top:14px">
          <button class="btn ghost block" data-act="close">关闭</button>
        </div>`);
      return;
    }
    if (kind === 'income') {
      openSheet(`
        <h3>我的账户</h3>
        <div class="sub">今日预计收入按已送达订单配送费统计</div>
        <div class="kv"><span class="k">今日预计收入</span><span class="v">${money(st.income)}</span></div>
        <div class="kv"><span class="k">已完成配送费</span><span class="v">${money(st.income)}</span></div>
        <div class="kv"><span class="k">结算方式</span><span class="v">次日 10:00 打款</span></div>
        <div class="actions" style="margin-top:14px">
          <button class="btn ghost block" data-act="close">关闭</button>
        </div>`);
      return;
    }
    if (kind === 'orders') {
      const rate = st.total ? Math.round((st.done / st.total) * 100) : 0;
      openSheet(`
        <h3>订单统计</h3>
        <div class="kv"><span class="k">今日完成</span><span class="v">${st.orders} 单</span></div>
        <div class="kv"><span class="k">累计任务</span><span class="v">${st.total} 单</span></div>
        <div class="kv"><span class="k">已送达</span><span class="v">${st.done} 单（完成率 ${rate}%）</span></div>
        <div class="kv"><span class="k">同时接单量</span><span class="v">${S.settings.limit} 单</span></div>
        <div class="actions" style="margin-top:14px">
          <button class="btn ghost block" data-act="close">关闭</button>
        </div>`);
      return;
    }
    if (kind === 'settings') { openSettings(); return; }
    if (kind === 'heat') {
      switchView('map');
      toast('已打开热力地图（道路按实时路况着色）');
      return;
    }
    if (kind === 'diagnose') {
      const s = S.summary || {};
      openSheet(`
        <h3>接单诊断</h3>
        <div class="kv"><span class="k">今日订单</span><span class="v">${s.total || 0} 单</span></div>
        <div class="kv"><span class="k">待接单 / 进行中</span><span class="v">${s.pending || 0} / ${activeCount()}</span></div>
        <div class="kv"><span class="k">常驻区域</span><span class="v">${S.settings.area}</span></div>
        <div class="kv"><span class="k">接单模式</span><span class="v">${S.settings.mode === 'grab' ? '抢单模式' : '派单模式'}</span></div>
        <div class="actions" style="margin-top:14px">
          <button class="btn ghost block" data-act="close">关闭</button>
        </div>`);
      return;
    }
    if (kind === 'diag') {
      $('#meDiagCard').scrollIntoView({ behavior: 'smooth', block: 'center' });
      return;
    }
    if (kind === 'logs') {
      $('#meLogCard').scrollIntoView({ behavior: 'smooth', block: 'center' });
      return;
    }
    openSheet(`
      <h3>使用说明</h3>
      <div class="sub">骑手工作台主要功能</div>
      <div class="kv"><span class="k">任务</span><span class="v">抢单 → 上报到店 → 开始配送 → 确认送达</span></div>
      <div class="kv"><span class="k">地图</span><span class="v">概览看路线，点 ➤ 进入骑行导航</span></div>
      <div class="kv"><span class="k">定位</span><span class="v">以设备实际位置为准，断网自动补传</span></div>
      <div class="kv"><span class="k">设置</span><span class="v">接单量、常驻区域、自动接派单</span></div>
      <div class="actions" style="margin-top:14px">
        <button class="btn ghost block" data-act="close">关闭</button>
      </div>`);
  });
  $('#meDiagRefresh').addEventListener('click', () => {
    updateDiag();
    toast('诊断信息已刷新');
  });
  $('#btnLogout').addEventListener('click', async () => {
    API.post('/auth/logout').catch(() => {});
    API.setToken('');
    S.currentTask = null;
    S.route = null;
    S.currentRoute = null;
    S.rider = null;
    S.opsLoaded = false;
    applyRole('rider');
    $('#login').classList.remove('hidden');
    toast('已退出登录');
  });

  $('#btnLogin').addEventListener('click', doLogin);
  $('#loginPass').addEventListener('keydown', (e) => { if (e.key === 'Enter') doLogin(); });

  $$('.tabbar .tab').forEach((tab) => {
    tab.addEventListener('click', () => switchView(tab.dataset.view));
  });

  $$('#taskTabs .seg').forEach((tab) => {
    tab.addEventListener('click', () => {
      $$('#taskTabs .seg').forEach((c) => c.classList.remove('active'));
      tab.classList.add('active');
      const key = tab.dataset.tab;
      if (key === 'map') { switchView('map'); return; }
      S.filter = key;
      renderTasks();
    });
  });

  $('#bannerRefresh').addEventListener('click', (e) => { e.stopPropagation(); loadTasks(); });
  $('#newsBanner').addEventListener('click', () => loadTasks());
  $('#btnOnline').addEventListener('click', () => {
    if (S.online) {
      S.online = false;
      tracker.stop();
      toast('已下线，停止接收新订单');
    } else {
      S.online = true;
      /* 上线后可抢单；定位失败不影响接单，只是没有轨迹上报 */
      if (!tracker.start()) toast('已上线，但定位未开启，将无轨迹上报');
      else toast('已上线，开始接收新订单');
    }
    updateOnline();
    renderSummary();
    renderTasks();
  });
  /* ---------- 接单设置页 ---------- */
  $('#btnSettings').addEventListener('click', openSettings);
  $('#spBack').addEventListener('click', closeSettings);
  $('#spMode').addEventListener('click', () => openSheet(`
    <h3>接单模式</h3>
    <div class="sub">派单模式由系统按常驻区域分配，抢单模式由你主动抢</div>
    <div class="kv" data-setting="mode:dispatch"><span class="k">派单模式</span><span class="v">系统派单 ›</span></div>
    <div class="kv" data-setting="mode:grab"><span class="k">抢单模式</span><span class="v">大厅抢单 ›</span></div>
    <div class="actions" style="margin-top:14px">
      <button class="btn ghost block" data-act="close">取消</button>
    </div>
  `));
  $('#spLimitRow').addEventListener('click', () => {
    const rows = [1, 2, 3, 4, 5, 6, 8].map((n) => `
      <div class="kv" data-setting="limit:${n}">
        <span class="k">${n} 单</span>
        <span class="v">${n === S.settings.limit ? '当前 ›' : '选择 ›'}</span>
      </div>`).join('');
    openSheet(`<h3>同时接单量</h3>
      <div class="sub">达到上限后仍可抢单，但会提示注意时效</div>${rows}
      <div class="actions" style="margin-top:14px">
        <button class="btn ghost block" data-act="close">取消</button>
      </div>`);
  });
  $('#spAreaRow').addEventListener('click', () => { closeSheet(); openAreaPicker(); });
  bindAreaPicker();
  $('#spSpecialRow').addEventListener('click', () => openSheet(`
    <h3>优先派特价单</h3>
    <div class="sub">特价单单价低、时效紧，开启后需要先获得权限</div>
    <div class="kv"><span class="k">近 30 天准时率</span><span class="v">≥ 98%</span></div>
    <div class="kv"><span class="k">近 30 天超时</span><span class="v">≤ 1 单</span></div>
    <div class="actions" style="margin-top:14px">
      <button class="btn primary block" data-setting="special:1">模拟满足条件并开启</button>
      <button class="btn ghost block" data-act="close" style="margin-top:8px">关闭</button>
    </div>
  `));
  $('#spAuto').addEventListener('click', () => {
    S.settings.autoAccept = !S.settings.autoAccept;
    saveSettings();
    renderSettings();
    toast(S.settings.autoAccept ? '已开启自动接派单' : '已关闭自动接派单');
  });
  $('#settingsPage').addEventListener('click', (e) => {
    const tool = e.target.closest('[data-tool]');
    if (!tool) return;
    const kind = tool.dataset.tool;
    if (kind === 'heat') {
      closeSettings();
      switchView('map');
      toast('已打开热力地图（道路按实时路况着色）');
      return;
    }
    if (kind === 'diag') {
      const s = S.summary || {};
      openSheet(`
        <h3>接单诊断</h3>
        <div class="sub">基于今日订单与履约情况</div>
        <div class="kv"><span class="k">今日订单</span><span class="v">${s.total || 0} 单</span></div>
        <div class="kv"><span class="k">待接单 / 进行中</span><span class="v">${s.pending || 0} / ${activeCount()}</span></div>
        <div class="kv"><span class="k">同时接单量</span><span class="v">${S.settings.limit} 单</span></div>
        <div class="kv"><span class="k">常驻区域</span><span class="v">${S.settings.area}</span></div>
        <div class="actions" style="margin-top:14px">
          <button class="btn ghost block" data-act="close">关闭</button>
        </div>`);
      return;
    }
    if (kind === 'perm') {
      openSheet(`
        <h3>接单权限</h3>
        <div class="sub">不同订单类型需要对应权限</div>
        <div class="kv"><span class="k">普通外卖单</span><span class="v">已开通</span></div>
        <div class="kv"><span class="k">特价单</span><span class="v">${S.settings.special ? '已开通' : '未开通'}</span></div>
        <div class="kv"><span class="k">大额代收单</span><span class="v">已开通</span></div>
        <div class="actions" style="margin-top:14px">
          <button class="btn ghost block" data-act="close">关闭</button>
        </div>`);
      return;
    }
    if (kind === 'scan') {
      toast('演示环境未接入摄像头，可在任务页搜索订单号');
      return;
    }
    openSheet(`
      <h3>基础设置</h3>
      <div class="kv"><span class="k">自动刷新订单</span><span class="v">开启（30 秒）</span></div>
      <div class="kv"><span class="k">定位上报间隔</span><span class="v">5 秒 / 8 点批量</span></div>
      <div class="kv"><span class="k">导航偏好</span><span class="v">最快路线</span></div>
      <div class="kv"><span class="k">语音播报</span><span class="v">${S.muted ? '已静音' : '开启'}</span></div>
      <div class="actions" style="margin-top:14px">
        <button class="btn ghost block" data-act="close">关闭</button>
      </div>`);
  });
  /* 设置项选择（模式 / 接单量 / 区域 / 特价单权限） */
  $('#sheet').addEventListener('click', (e) => {
    const item = e.target.closest('[data-setting]');
    if (!item) return;
    const raw = item.dataset.setting;
    const idx = raw.indexOf(':');
    const key = raw.slice(0, idx);
    const value = raw.slice(idx + 1);
    if (key === 'limit') S.settings.limit = Number(value);
    else if (key === 'area') S.settings.area = value;
    else if (key === 'mode') S.settings.mode = value;
    else if (key === 'special') S.settings.special = value === '1';
    saveSettings();
    renderSettings();
    closeSheet();
    if (key === 'mode') toast(value === 'grab' ? '已切换为抢单模式' : '已切换为派单模式');
    else if (key === 'limit') toast(`同时接单量已设为 ${value} 单`);
    else if (key === 'area') toast(`常驻区域已设为 ${value}`);
    else if (key === 'special') toast('特价单权限已开通');
  });
  $('#btnBell').addEventListener('click', () => { switchView('ops'); toast('已跳转到运营提醒'); });
  $('#btnAssistant').addEventListener('click', openService);
  $('#meService').addEventListener('click', openService);
  $('#svcKeyBtn').addEventListener('click', openLlmSetting);
  $('#svcBack').addEventListener('click', () => switchView('tasks'));
  $('#svcSend').addEventListener('click', () => sendChat($('#svcInput').value));
  $('#svcInput').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') sendChat($('#svcInput').value);
  });
  $('#svcQuick').addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-q]');
    if (btn) sendChat(btn.dataset.q);
  });
  $('#btnSideMenu').addEventListener('click', () => switchView('me'));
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
    if (act === 'needonline') {
      toast('请先点击底部「上线接单」，上线后才能抢单');
      return;
    }
    if (act === 'detail') return showTaskDetail(id);
    if (act === 'nav') return selectTaskOnMap(id);
    if (act === 'picking' || act === 'delivering' || act === 'done') {
      return changeStatus(id, act);
    }
  });

  /* 弹层 */
  $('#mask').addEventListener('click', closeSheet);
  $('#dlgOk').addEventListener('click', hideDialog);
  $('#dlgMask').addEventListener('click', hideDialog);
  $('#sheet').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-act]');
    if (!btn) return;
    if (btn.dataset.act === 'close') return closeSheet();
    if (btn.dataset.act === 'nav') return selectTaskOnMap(+btn.dataset.id);
  });

  /* 地图：返回 / 结束导航 / 定位 / 重新规划 / 模拟骑行 */
  $('#mapBack').addEventListener('click', () => switchView('tasks'));
  /* 手动结束导航：随时可点，清路线并回任务页 */
  $('#navEnd').addEventListener('click', () => {
    finishNavigation();
    switchView('tasks');
    toast('已结束本次导航');
  });
  $('#nfOrders').addEventListener('click', () => {
    toast(`当前待配送 ${activeCount()} 单`);
  });
  /* 概览 → 详细导航 */
  $('#btnRide').addEventListener('click', () => {
    if (!S.currentTask) return toast('请先在任务页选择一单');
    setMapMode('nav');
  });
  $('#ovNavShop').addEventListener('click', () => {
    if (!S.currentTask) return toast('请先在任务页选择一单');
    setMapMode('nav');
  });
  $('#ovNavCust').addEventListener('click', () => {
    if (!S.currentTask) return toast('请先在任务页选择一单');
    setMapMode('nav');
  });
  /* 详细导航 → 概览 */
  $('#navBack').addEventListener('click', () => setMapMode('overview'));
  $('#mapMark').addEventListener('click', () => {
    if (S.map && S.map.setMarkMode) S.map.setMarkMode(true);
    toast('点击地图位置添加标记');
  });
  $('#mapFeedback').addEventListener('click', () => openSheet(`
    <h3>反馈路线问题</h3>
    <div class="sub">取送路线按实时路况推算，非专业导航</div>
    <div class="kv"><span class="k">当前订单</span><span class="v">${S.currentTask ? S.currentTask.order_no : '--'}</span></div>
    <div class="actions" style="margin-top:14px">
      <button class="btn ghost block" data-act="close">关闭</button>
    </div>
  `));
  $('#btnImmerse').addEventListener('click', () => {
    const on = !$('#btnImmerse').classList.contains('on');
    $('#btnImmerse').classList.toggle('on', on);
    if (S.map && S.map.setImmersive) S.map.setImmersive(on);
    $('#btnImmerse').querySelector('em').textContent = on ? '沉浸导航' : '普通视图';
  });
  $('#btnMute').addEventListener('click', () => {
    S.muted = S.muted === false;
    $('#btnMute').classList.toggle('on', S.muted);
    $('#btnMute').querySelector('i').textContent = S.muted ? '🔇' : '🔊';
    $('#btnMute').querySelector('em').textContent = S.muted ? '已静音' : '语音播报';
    if (!S.muted) speak('语音播报已开启');
  });
  $('#btnNorth').addEventListener('click', () => {
    if (S.map && S.map.setNorth) S.map.setNorth();
    toast('已切换为正北朝上');
  });
  $('#btnOverview').addEventListener('click', () => {
    if (S.map && S.map.fit) { S.map.fit(); S.map.draw(); }
    toast('已切换到全览视图');
  });
  $('#altBubble').addEventListener('click', () => {
    const strategy = $('#altBubble').dataset.strategy;
    if (!S.currentTask || !strategy) return;
    selectTaskOnMap(S.currentTask.id, strategy);
    toast(strategy === 'avoid' ? '已切换为少拥堵路线' : '已切换为最快路线');
  });
  /* 缩放 / 回到骑手 */
  $('#zoomIn').addEventListener('click', () => S.map.zoomIn && S.map.zoomIn());
  $('#zoomOut').addEventListener('click', () => S.map.zoomOut && S.map.zoomOut());
  $('#zoomReset').addEventListener('click', () => {
    S.follow = true;
    if (S.map.centerOn) S.map.centerOn('rider');
    if (S.map.draw) S.map.draw();
    toast('已回到骑手位置');
  });
  $('#mapFit').addEventListener('click', () => {
    if (!S.currentTask) return toast('请先在任务页选择一单');
    selectTaskOnMap(S.currentTask.id);
    toast('已按实时路况重新规划');
  });
  $('#btnLocate').addEventListener('click', () => {
    if (tracker.state === 'running') {
      S.locateStopped = true;
      tracker.stop();
      toast('已停止定位上报');
    } else {
      S.locateStopped = false;
      S.follow = true;
      if (tracker.start()) toast('已开启实时定位，位置以设备上报为准');
    }
    updateDiag();
  });

  /* 卡片底部操作 */
  $('#taskSheet').addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-sheet-act]');
    if (!btn) return;
    const act = btn.dataset.sheetAct;
    const t = S.currentTask;
    if (act === 'call') {
      if (!t) return toast('请先选择一单');
      window.location.href = `tel:${t.customer_phone}`;
      return;
    }
    if (act === 'issue') {
      openSheet(`
        <h3>遇到问题</h3>
        <div class="sub">选择问题类型，调度会同步处理</div>
        <div class="kv"><span class="k">客户电话打不通</span><span class="v">›</span></div>
        <div class="kv"><span class="k">商家出餐慢</span><span class="v">›</span></div>
        <div class="kv"><span class="k">小区无法进入</span><span class="v">›</span></div>
        <div class="kv"><span class="k">车辆故障</span><span class="v">›</span></div>
        <div class="actions" style="margin-top:14px">
          <button class="btn ghost block" data-act="close">关闭</button>
        </div>
      `);
      return;
    }
    if (act === 'transfer') {
      toast('定向转单已提交，等待调度确认');
      return;
    }
    if (act === 'status') {
      if (!t) return toast('请先选择一单');
      const next = btn.dataset.status;
      if (!next) return toast('该订单已完成');
      if (next === 'accept') {
        await acceptTask(t.id);
        await selectTaskOnMap(t.id);
        return;
      }
      await changeStatus(t.id, next);
      if (next === 'done') {
        S.route = null;
        S.currentRoute = null;
        S.currentTask = null;
        S.map.setData({ route: [], segments: [], track: [], shop: null, customer: null });
        switchView('tasks');
      } else {
        await selectTaskOnMap(t.id);
      }
    }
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
    toast('模拟骑行开始，观察剩余距离变化');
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
    const prev = S.lastPoint;
    let heading = null;
    if (prev) {
      const dLng = (p.lng - prev.lng) * Math.cos((p.lat * Math.PI) / 180);
      const dLat = p.lat - prev.lat;
      if (Math.abs(dLng) + Math.abs(dLat) > 1e-7) {
        heading = (Math.atan2(dLng, dLat) * 180) / Math.PI;
      }
    }
    S.lastPoint = p;
    const riderPatch = { lat: p.lat, lng: p.lng, accuracy: p.accuracy, source: p.source };
    if (heading != null) riderPatch.heading = heading;
    S.map.setRider(riderPatch);
    const speed = p.speed ? Math.round(p.speed * 3.6) : 0;
    const speedEl = $('#hudSpeed');
    if (speedEl) speedEl.textContent = speed;

    if (S.currentTask) updateCardDistance(p);
    /* 到达签收点 10 米内：自动结束导航并提示（不依赖路线对象，概览/导航态都生效） */
    if (S.currentTask && !S.arrived && S.currentTask.stage === 'deliver') {
      const d = distanceToCustomer(S.currentTask, p);
      if (d != null && d <= ARRIVE_RADIUS) {
        S.arrived = true;
        finishNavigation('你已到达目的地附近，导航结束');
      }
    }
    /* 跟随开关：用户手动拖动地图后不再自动回中，点 ◎ 恢复 */
    if (S.follow && S.map.centerOn) S.map.centerOn('rider');
    updateDiag();
  });
  tracker.on('upload', ({ data, rtt }) => {
    $('#offlineBar').classList.remove('show');
    updateDiag();
    if (data.saved) {
      $('#diagLast').textContent = `${data.saved} 点 · ${new Date().toLocaleTimeString('zh-CN', { hour12: false })}`;
    }
  });
  tracker.on('state', () => { updateDiag(); updateOnline(); });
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
  window.addEventListener('resize', () => { S.map.resize(); syncCardHeight(); });
}

/* ---------------- 启动 ---------------- */
document.addEventListener('DOMContentLoaded', async () => {
  /* 有高德 Key 走 AMap JS API，没有则回退内置 Canvas 底图 */
  S.map = await createMap($('#mapCanvas'), $('#amapHost'));
  /* 手动拖动地图后停止自动跟随，避免每次定位把视野拉回 */
  S.map.onUserPan = () => { S.follow = false; };
  const engine = $('#mapEngine');
  if (engine) engine.textContent = S.map instanceof AmapMap ? '高德地图' : '演示底图';
  bindEvents();
  syncCardHeight();
  await tracker.initPermission();
  updateDiag();
  if (API.getToken()) {
    $('#login').classList.add('hidden');
    await boot();
  } else {
    $('#login').classList.remove('hidden');
  }
});
