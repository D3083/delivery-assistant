/* 轻量地图渲染层：墨卡托近似投影 + Canvas 绘制
   不依赖第三方地图 SDK，离线也能演示；换成高德/MapLibre 只需替换本文件。 */
class CanvasMap {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.data = { rider: null, customer: null, route: [], track: [], depot: null, label: '' };
    this.k = 4000;          // 每纬度多少像素
    this.center = { x: 0, y: 0 };
    this.pan = { x: 0, y: 0 };
    this.lat0 = 10.7769;
    this.w = 0;
    this.h = 0;
    this.dpr = window.devicePixelRatio || 1;
    this.loop = null;
    this.resize();
    this.bindEvents();
  }

  /* ---------- 坐标 ---------- */
  mx(lng) { return lng * Math.cos((this.lat0 * Math.PI) / 180); }
  my(lat) { return -lat; }

  project(lat, lng) {
    return {
      x: (this.mx(lng) - this.center.x) * this.k + this.w / 2 + this.pan.x,
      y: (this.my(lat) - this.center.y) * this.k + this.h / 2 + this.pan.y,
    };
  }

  unproject(x, y) {
    return {
      mx: (x - this.w / 2 - this.pan.x) / this.k + this.center.x,
      my: (y - this.h / 2 - this.pan.y) / this.k + this.center.y,
    };
  }

  /* ---------- 尺寸 ---------- */
  resize() {
    const rect = this.canvas.getBoundingClientRect();
    this.w = rect.width || 360;
    this.h = rect.height || 480;
    this.dpr = window.devicePixelRatio || 1;
    this.canvas.width = Math.max(1, Math.round(this.w * this.dpr));
    this.canvas.height = Math.max(1, Math.round(this.h * this.dpr));
    this.ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    this.draw();
  }

  /* ---------- 数据 ---------- */
  setData(patch) {
    Object.assign(this.data, patch);
    this.fit();
    this.draw();
  }

  setRider(pos) {
    this.data.rider = pos;
    this.draw();
  }

  allPoints() {
    const pts = [];
    const d = this.data;
    if (d.rider) pts.push(d.rider);
    if (d.customer) pts.push(d.customer);
    if (d.depot) pts.push(d.depot);
    (d.route || []).forEach((p) => pts.push(p));
    (d.track || []).forEach((p) => pts.push(p));
    return pts;
  }

  fit() {
    const pts = this.allPoints();
    if (!pts.length) {
      this.k = 4000;
      return;
    }
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    pts.forEach((p) => {
      const x = this.mx(p.lng);
      const y = this.my(p.lat);
      minX = Math.min(minX, x); maxX = Math.max(maxX, x);
      minY = Math.min(minY, y); maxY = Math.max(maxY, y);
    });
    this.center = { x: (minX + maxX) / 2, y: (minY + maxY) / 2 };
    /* 顶部 HUD 会遮住约 70px，整体下移留出空间 */
    this.pan = { x: 0, y: 34 };
    const spanX = maxX - minX;
    const spanY = maxY - minY;
    /* 只有一个点时不强行缩放，给一个街区级视野 */
    if (spanX < 1e-6 && spanY < 1e-6) {
      this.k = 12000;
      return;
    }
    const kx = spanX > 1e-6 ? (this.w - 90) / spanX : Infinity;
    const ky = spanY > 1e-6 ? (this.h - 220) / spanY : Infinity;
    this.k = Math.max(1500, Math.min(Math.min(kx, ky), 60000));
  }

  /* ---------- 绘制 ---------- */
  draw() {
    const ctx = this.ctx;
    const w = this.w, h = this.h;
    if (!w || !h) return;

    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = '#eef2f7';
    ctx.fillRect(0, 0, w, h);
    this.drawBase(ctx, w, h);
    this.drawTrack(ctx);
    this.drawRoute(ctx);
    this.drawCustomer(ctx);
    this.drawRider(ctx);
    this.drawScale(ctx, w, h);
  }

  drawBase(ctx, w, h) {
    /* 用经纬网格模拟街道底图，纯离线，避免依赖地图服务 */
    const step = 0.0025;
    const left = this.unproject(0, 0);
    const right = this.unproject(w, h);
    const startLat = Math.floor(-right.my / step) * step;
    const startLng = Math.floor(left.mx / Math.cos((this.lat0 * Math.PI) / 180) / step) * step;

    ctx.lineWidth = 1;
    for (let i = 0; i < 40; i++) {
      const lat = startLat + i * step;
      const y1 = this.project(lat, 0).y;
      ctx.strokeStyle = i % 4 === 0 ? '#dbe3ec' : '#e6ecf3';
      ctx.beginPath(); ctx.moveTo(0, y1); ctx.lineTo(w, y1); ctx.stroke();
      if (y1 > h + 50) break;
    }
    for (let i = 0; i < 40; i++) {
      const lng = startLng + i * step;
      const x1 = this.project(0, lng).x;
      ctx.strokeStyle = i % 4 === 0 ? '#dbe3ec' : '#e6ecf3';
      ctx.beginPath(); ctx.moveTo(x1, 0); ctx.lineTo(x1, h); ctx.stroke();
      if (x1 > w + 50) break;
    }

    /* “主干道”斜向装饰线 */
    ctx.strokeStyle = '#d5dfea';
    ctx.lineWidth = 6;
    ctx.beginPath();
    ctx.moveTo(-40, h * 0.72);
    ctx.bezierCurveTo(w * 0.28, h * 0.5, w * 0.62, h * 0.86, w + 40, h * 0.42);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(w * 0.18, -40);
    ctx.bezierCurveTo(w * 0.36, h * 0.4, w * 0.72, h * 0.56, w * 0.9, h + 40);
    ctx.stroke();

    /* 区域水印 */
    ctx.fillStyle = 'rgba(120,140,165,.35)';
    ctx.font = '11px -apple-system, "PingFang SC", sans-serif';
    ctx.textAlign = 'right';
    ctx.fillText('TP. Hồ Chí Minh', w - 14, h - 14);
    ctx.textAlign = 'left';
  }

  drawPath(ctx, points, color, width, dash) {
    if (!points || points.length < 2) return;
    ctx.save();
    ctx.setLineDash(dash || []);
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.beginPath();
    points.forEach((p, i) => {
      const pt = this.project(p.lat, p.lng);
      if (i === 0) ctx.moveTo(pt.x, pt.y);
      else ctx.lineTo(pt.x, pt.y);
    });
    ctx.stroke();
    ctx.restore();
  }

  drawTrack(ctx) {
    this.drawPath(ctx, this.data.track, 'rgba(120,132,148,.55)', 3);
  }

  drawRoute(ctx) {
    if (!this.data.route || this.data.route.length < 2) return;
    this.drawPath(ctx, this.data.route, 'rgba(255,255,255,.9)', 7);
    this.drawPath(ctx, this.data.route, '#12b886', 4);
  }

  marker(ctx, lat, lng, fill, label) {
    const p = this.project(lat, lng);
    ctx.beginPath();
    ctx.arc(p.x, p.y, 9, 0, Math.PI * 2);
    ctx.fillStyle = '#fff';
    ctx.fill();
    ctx.beginPath();
    ctx.arc(p.x, p.y, 6, 0, Math.PI * 2);
    ctx.fillStyle = fill;
    ctx.fill();
    if (label) {
      ctx.font = '11px -apple-system, "PingFang SC", sans-serif';
      const width = ctx.measureText(label).width + 12;
      ctx.fillStyle = 'rgba(31,35,41,.82)';
      roundRect(ctx, p.x + 12, p.y - 10, width, 20, 6);
      ctx.fill();
      ctx.fillStyle = '#fff';
      ctx.textAlign = 'left';
      ctx.fillText(label, p.x + 18, p.y + 4);
    }
  }

  drawCustomer(ctx) {
    const c = this.data.customer;
    if (!c) return;
    this.marker(ctx, c.lat, c.lng, '#ee4d2d', '客户');
  }

  drawRider(ctx) {
    const r = this.data.rider;
    if (!r) return;
    const p = this.project(r.lat, r.lng);
    const pulse = 14 + Math.sin(performance.now() / 420) * 4;
    ctx.beginPath();
    ctx.arc(p.x, p.y, pulse, 0, Math.PI * 2);
    ctx.fillStyle = 'rgba(28,126,214,.16)';
    ctx.fill();

    ctx.beginPath();
    ctx.arc(p.x, p.y, 10, 0, Math.PI * 2);
    ctx.fillStyle = '#fff';
    ctx.fill();
    ctx.beginPath();
    ctx.arc(p.x, p.y, 7, 0, Math.PI * 2);
    ctx.fillStyle = '#1c7ed6';
    ctx.fill();

    ctx.font = '11px -apple-system, "PingFang SC", sans-serif';
    ctx.fillStyle = '#1864ab';
    ctx.textAlign = 'left';
    ctx.fillText(r.source === 'sim' ? '骑手（模拟）' : '骑手', p.x + 13, p.y - 10);
  }

  drawScale(ctx, w, h) {
    /* 比例尺：以中心纬度换算 100 米对应像素 */
    const metersPerDeg = 111320;
    const pxPer100m = (100 / metersPerDeg) * this.k;
    const len = Math.max(24, Math.min(pxPer100m, w * 0.4));
    const x = 14, y = h - 22;
    ctx.strokeStyle = '#5c6773';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(x, y); ctx.lineTo(x + len, y);
    ctx.moveTo(x, y - 4); ctx.lineTo(x, y + 4);
    ctx.moveTo(x + len, y - 4); ctx.lineTo(x + len, y + 4);
    ctx.stroke();
    ctx.fillStyle = '#5c6773';
    ctx.font = '10px -apple-system, sans-serif';
    ctx.textAlign = 'left';
    const meters = this.k ? Math.round((len / this.k) * metersPerDeg) : 100;
    ctx.fillText(`${meters} m`, x, y - 8);
  }

  /* ---------- 交互 ---------- */
  bindEvents() {
    let dragging = false, last = null;
    const el = this.canvas;

    el.addEventListener('pointerdown', (e) => {
      dragging = true; last = { x: e.clientX, y: e.clientY };
      el.setPointerCapture(e.pointerId);
    });
    el.addEventListener('pointermove', (e) => {
      if (!dragging || !last) return;
      this.pan.x += e.clientX - last.x;
      this.pan.y += e.clientY - last.y;
      last = { x: e.clientX, y: e.clientY };
      this.draw();
    });
    const end = () => { dragging = false; last = null; };
    el.addEventListener('pointerup', end);
    el.addEventListener('pointercancel', end);
    el.addEventListener('wheel', (e) => {
      e.preventDefault();
      const rect = el.getBoundingClientRect();
      const cx = e.clientX - rect.left, cy = e.clientY - rect.top;
      const before = this.unproject(cx, cy);
      const factor = e.deltaY < 0 ? 1.12 : 0.89;
      this.k = Math.max(800, Math.min(this.k * factor, 200000));
      const after = this.unproject(cx, cy);
      this.center.x += after.mx - before.mx;
      this.center.y += after.my - before.my;
      this.draw();
    }, { passive: false });
  }

  centerOn(kind) {
    const d = this.data;
    const target = kind === 'rider' ? d.rider : (kind === 'customer' ? d.customer : null);
    if (target) {
      this.center = { x: this.mx(target.lng), y: this.my(target.lat) };
      this.pan = { x: 0, y: 0 };
      this.k = Math.max(this.k, 12000);
      this.draw();
    } else {
      this.fit();
      this.draw();
    }
  }

  startLoop() {
    if (this.loop) return;
    const tick = () => {
      this.draw();
      this.loop = requestAnimationFrame(tick);
    };
    this.loop = requestAnimationFrame(tick);
  }

  stopLoop() {
    if (this.loop) cancelAnimationFrame(this.loop);
    this.loop = null;
  }
}

function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}
