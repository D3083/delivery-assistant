/* 实时定位：GPS 监听 + 批量上报 + 弱网缓存补传 + 模拟骑行
   设计要点（面试可讲）：
   1. watchPosition 持续监听，配合 maximumAge 降低重复回调；
   2. 点位先入内存缓冲，按 5 秒或 8 个点批量上报，减少弱网下的请求次数；
   3. 上报失败不丢点，落 localStorage 队列，指数退避重试，网络恢复后自动补传；
   4. client_id 由「时间戳 + 坐标」生成，服务端唯一索引幂等去重；
   5. 前后台切换、页面隐藏时暂停监听，回到前台自动恢复，避免锁屏后位置停更。 */
const tracker = new (class LocationTracker {
  constructor() {
    this.state = 'idle';             // idle | running | paused | error
    this.taskId = null;
    this.buffer = [];
    this.queue = this.loadQueue();
    this.watchId = null;
    this.flushTimer = null;
    this.simTimer = null;
    this.simFlush = null;
    this.simRoute = null;
    this.simIndex = 0;
    this.errors = 0;
    this.lastUpload = null;
    this.lastRtt = 0;
    this.permission = 'unknown';
    this.retryDelay = 1500;
    this.nextRetryAt = 0;
    this.retryTimer = null;
    this.handlers = {};
    this.lastPoint = null;
  }

  on(event, fn) { (this.handlers[event] = this.handlers[event] || []).push(fn); }
  emit(event, payload) { (this.handlers[event] || []).forEach((fn) => fn(payload)); }

  /* ---------- 队列持久化 ---------- */
  loadQueue() {
    try {
      const all = JSON.parse(localStorage.getItem('loc_queue') || '[]');
      /* 超过 6 小时的点视为过期，避免旧会话数据一直占着队列 */
      const alive = Date.now() - 6 * 3600 * 1000;
      return all.filter((p) => !p.ts || p.ts > alive);
    } catch (e) { return []; }
  }

  saveQueue() {
    try {
      localStorage.setItem('loc_queue', JSON.stringify(this.queue.slice(-500)));
    } catch (e) { /* 隐私模式下忽略 */ }
  }

  queueLength() { return this.queue.length; }

  /* ---------- 权限 ---------- */
  async initPermission() {
    if (!navigator.permissions || !navigator.permissions.query) return this.permission;
    try {
      const status = await navigator.permissions.query({ name: 'geolocation' });
      this.permission = status.state;
      status.onchange = () => {
        this.permission = status.state;
        this.emit('permission', this.permission);
      };
    } catch (e) { this.permission = 'unknown'; }
    this.emit('permission', this.permission);
    return this.permission;
  }

  /* ---------- 启动 / 停止 ---------- */
  setTask(taskId) { this.taskId = taskId; }

  start() {
    if (this.watchId !== null) return true;
    if (!navigator.geolocation) {
      this.state = 'error';
      this.emit('state', { state: this.state, message: '当前浏览器不支持定位' });
      return false;
    }
    if (!window.isSecureContext) {
      this.emit('error', '非安全上下文：局域网 http 下浏览器会禁用定位，请改用「模拟骑行」演示');
    }
    this.state = 'running';
    this.emit('state', { state: this.state });

    this.watchId = navigator.geolocation.watchPosition(
      (pos) => this.handlePosition(pos),
      (err) => this.handleError(err),
      { enableHighAccuracy: true, timeout: 8000, maximumAge: 3000 }
    );
    this.flushTimer = setInterval(() => this.flush(), 5000);
    this.flush();
    return true;
  }

  stop(reason) {
    if (this.watchId !== null) {
      navigator.geolocation.clearWatch(this.watchId);
      this.watchId = null;
    }
    if (this.flushTimer) { clearInterval(this.flushTimer); this.flushTimer = null; }
    this.stopSimulation(true);
    this.state = 'idle';
    this.emit('state', { state: this.state, message: reason || '定位已停止' });
  }

  pause(reason) {
    if (this.state !== 'running') return;
    if (this.watchId !== null) {
      navigator.geolocation.clearWatch(this.watchId);
      this.watchId = null;
    }
    this.state = 'paused';
    this.emit('state', { state: this.state, message: reason || '页面隐藏，已暂停定位' });
  }

  resume() {
    if (this.state !== 'paused') return;
    this.start();
  }

  /* ---------- 定位回调 ---------- */
  handlePosition(pos) {
    const c = pos.coords;
    const point = {
      lat: +c.latitude.toFixed(6),
      lng: +c.longitude.toFixed(6),
      accuracy: Math.round(c.accuracy || 0),
      speed: c.speed ? +c.speed.toFixed(2) : null,
      ts: pos.timestamp || Date.now(),
      source: 'gps',
    };
    this.acceptPoint(point);
  }

  handleError(err) {
    this.errors += 1;
    let message = '定位失败';
    if (err.code === 1) {
      this.permission = 'denied';
      message = '定位权限被拒绝，请在浏览器设置中允许后重试';
      this.state = 'error';
      this.emit('state', { state: this.state, message });
    } else if (err.code === 2) {
      message = '暂时无法获取位置（信号弱），继续重试';
    } else if (err.code === 3) {
      message = '定位超时（8 秒无响应），继续重试';
    }
    API.reportLog('warn', `定位异常: ${message}`, { code: err.code });
    this.emit('error', message);
  }

  /* ---------- 点位处理 ---------- */
  acceptPoint(point) {
    /* 精度过滤 + 抖动去重，避免静止时刷出大量重复点 */
    if (point.accuracy && point.accuracy > 300) {
      this.emit('error', `定位精度过低（${point.accuracy}m），已丢弃该点`);
      return;
    }
    if (this.lastPoint) {
      const d = this.distance(this.lastPoint, point);
      if (d < 2 && point.source === 'gps') return;
    }
    this.lastPoint = point;
    point.client_id = `${point.ts}-${point.lat.toFixed(6)}-${point.lng.toFixed(6)}`;
    this.buffer.push(point);
    this.queue.push({ ...point, task_id: this.taskId });
    this.saveQueue();
    this.emit('point', point);

    if (this.buffer.length >= 8) this.flush();
  }

  distance(a, b) {
    const R = 6371000, rad = Math.PI / 180;
    const dLat = (b.lat - a.lat) * rad, dLng = (b.lng - a.lng) * rad;
    const x = Math.sin(dLat / 2) ** 2 +
      Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLng / 2) ** 2;
    return 2 * R * Math.asin(Math.sqrt(x));
  }

  /* ---------- 上报 ---------- */
  async flush(force) {
    if (!this.queue.length) return;
    if (!force && Date.now() < this.nextRetryAt) return;

    /* 按任务分组上报：不同任务、甚至旧任务遗留的点都能清掉，
       否则只发「当前任务」的点，其他点会永远挂在队列里。 */
    const groups = new Map();
    this.queue.forEach((p) => {
      const key = p.task_id == null ? 'none' : String(p.task_id);
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(p);
    });

    for (const group of Array.from(groups.values()).slice(0, 3)) {
      const batch = group.slice(0, 40);
      const payload = {
        task_id: batch[0].task_id == null ? null : batch[0].task_id,
        source: batch[0].source || 'gps',
        points: batch.map((p) => ({
          lat: p.lat, lng: p.lng, accuracy: p.accuracy,
          speed: p.speed, ts: p.ts, client_id: p.client_id,
        })),
      };
      try {
        const data = await API.post('/rider/location', payload);
        const sent = new Set(batch.map((p) => p.client_id));
        this.queue = this.queue.filter((p) => !sent.has(p.client_id));
        this.saveQueue();
        this.buffer = [];
        this.lastRtt = API.stats.lastRtt;
        this.lastUpload = { at: new Date(), saved: data.saved, duplicated: data.duplicated,
          distance: data.distance_m, eta: data.eta_min };
        this.retryDelay = 1500;
        this.nextRetryAt = 0;
        this.emit('upload', { data, rtt: this.lastRtt });
      } catch (err) {
        this.errors += 1;
        this.nextRetryAt = Date.now() + this.retryDelay;
        this.retryDelay = Math.min(this.retryDelay * 2, 30000);
        this.emit('offline', { queued: this.queue.length, retryIn: this.retryDelay });
        /* 失败后主动排一次重试，保证没有新点位时缓存也能补传 */
        clearTimeout(this.retryTimer);
        this.retryTimer = setTimeout(() => this.flush(true), this.retryDelay);
        return;
      }
    }
    /* 还有剩余的分组时继续清下一批 */
    if (this.queue.length && groups.size > 3) this.flush(true);
  }

  /* ---------- 模拟骑行 ---------- */
  simulate(route) {
    if (!route || route.length < 2) return false;
    this.stopSimulation(true);
    this.simRoute = route;
    this.simIndex = 0;
    this.state = 'running';
    this.emit('state', { state: this.state, message: '模拟骑行中' });
    this.simFlush = setInterval(() => this.flush(), 5000);

    this.simTimer = setInterval(() => {
      if (this.simIndex >= this.simRoute.length) {
        this.stopSimulation(true);
        this.emit('state', { state: 'idle', message: '模拟骑行已到达终点' });
        return;
      }
      const base = this.simRoute[this.simIndex];
      const noise = () => (Math.random() - 0.5) * 0.00016;
      this.acceptPoint({
        lat: +(base.lat + noise()).toFixed(6),
        lng: +(base.lng + noise()).toFixed(6),
        accuracy: 8 + Math.round(Math.random() * 10),
        speed: +(3.5 + Math.random()).toFixed(2),
        ts: Date.now(),
        source: 'sim',
      });
      this.simIndex += 1;
    }, 900);
    return true;
  }

  stopSimulation(silent) {
    if (this.simTimer) {
      clearInterval(this.simTimer);
      this.simTimer = null;
    }
    if (this.simFlush) {
      clearInterval(this.simFlush);
      this.simFlush = null;
    }
    this.simRoute = null;
    if (!silent && this.state === 'running') {
      this.state = 'idle';
      this.emit('state', { state: this.state });
    }
    /* 模拟结束后立刻补传剩余点位，避免「待补传点」一直挂着 */
    this.flush(true);
  }
})();
