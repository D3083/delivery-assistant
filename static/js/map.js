/* 轻量地图渲染层：墨卡托近似投影 + Canvas 绘制
   不依赖第三方地图 SDK，离线也能演示；换成高德/MapLibre 只需替换本文件。 */
class CanvasMap {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.data = { rider: null, customer: null, shop: null, route: [], segments: [], roads: [],
                  track: [], depot: null, label: '' };
    this.k = 4000;          // 每纬度多少像素
    this.center = { x: 0, y: 0 };
    this.pan = { x: 0, y: 0 };
    this.lat0 = 22.5406;
    this.w = 0;
    this.h = 0;
    this.dpr = window.devicePixelRatio || 1;
    this.loop = null;
    this.onUserPan = null;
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
    if (patch && patch.route) this.traveled = 0;
    Object.assign(this.data, patch);
    this.fit();
    this.draw();
  }

  setRider(pos) {
    this.data.rider = { ...this.data.rider, ...pos };
    this.draw();
  }

  allPoints() {
    const pts = [];
    const d = this.data;
    if (d.rider) pts.push(d.rider);
    if (d.customer) pts.push(d.customer);
    if (d.shop) pts.push(d.shop);
    if (d.depot) pts.push(d.depot);
    (d.route || []).forEach((p) => pts.push(p));
    (d.track || []).forEach((p) => pts.push(p));
    return pts;
  }

  fit() {
    const rider = this.data.rider;
    const others = [];
    if (this.data.customer) others.push(this.data.customer);
    if (this.data.shop) others.push(this.data.shop);
    (this.data.route || []).forEach((p) => others.push(p));
    /* 真实定位与任务点相隔太远（例如骑手在其他城市）时，
       一律以定位位置为准给街区视野，不把两地强行塞进一屏 */
    if (rider && others.length && others.some((p) =>
      Math.abs(p.lat - rider.lat) > 0.2 || Math.abs(p.lng - rider.lng) > 0.2)) {
      this.center = { x: this.mx(rider.lng), y: this.my(rider.lat) };
      this.pan = { x: 0, y: 0 };
      this.k = 16000;
      return;
    }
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
    /* 顶部提示条与底部卡片会遮挡，整体下移留出空间 */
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
    this.k = Math.max(200, Math.min(Math.min(kx, ky), 60000));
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
    (this.marks || []).forEach((m) => this.badgeMarker(ctx, m.lat, m.lng, '#1f2329', '标'));
    this.drawShop(ctx);
    this.drawCustomer(ctx);
    this.drawRider(ctx);
    this.drawScale(ctx, w, h);
  }

  /* 点击地图添加标记 */
  setMarkMode(on) {
    this.markMode = !!on;
    this.marks = this.marks || [];
  }

  drawBase(ctx, w, h) {
    /* 底图：有路网快照时按路况着色（绿/黄/红/深红），否则用经纬网格占位 */
    if (this.data.roads && this.data.roads.length) {
      this.drawRoadNet(ctx);
      return;
    }
    const step = 0.0025;
    const left = this.unproject(0, 0);
    const right = this.unproject(w, h);
    const startLat = Math.floor(-right.my / step) * step;
    const startLng = Math.floor(left.mx / Math.cos((this.lat0 * Math.PI) / 180) / step) * step;

    ctx.lineWidth = 1;
    for (let i = 0; i < 40; i++) {
      const lat = startLat + i * step;
      const y1 = this.project(lat, 0).y;
      ctx.strokeStyle = i % 4 === 0 ? '#e2e8f0' : '#e9eef4';
      ctx.beginPath(); ctx.moveTo(0, y1); ctx.lineTo(w, y1); ctx.stroke();
      if (y1 > h + 50) break;
    }
    for (let i = 0; i < 40; i++) {
      const lng = startLng + i * step;
      const x1 = this.project(0, lng).x;
      ctx.strokeStyle = i % 4 === 0 ? '#e2e8f0' : '#e9eef4';
      ctx.beginPath(); ctx.moveTo(x1, 0); ctx.lineTo(x1, h); ctx.stroke();
      if (x1 > w + 50) break;
    }

    /* “主干道”斜向装饰线 */
    ctx.strokeStyle = '#ffffff';
    ctx.lineWidth = 7;
    ctx.beginPath();
    ctx.moveTo(-40, h * 0.72);
    ctx.bezierCurveTo(w * 0.28, h * 0.5, w * 0.62, h * 0.86, w + 40, h * 0.42);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(w * 0.18, -40);
    ctx.bezierCurveTo(w * 0.36, h * 0.4, w * 0.72, h * 0.56, w * 0.9, h + 40);
    ctx.stroke();

    /* 区域水印 */
    ctx.fillStyle = 'rgba(120,130,145,.55)';
    ctx.font = '11px -apple-system, "PingFang SC", sans-serif';
    ctx.textAlign = 'right';
    ctx.fillText('演示底图 · 深圳市', w - 14, h - 14);
    ctx.textAlign = 'left';
  }

  /* 路网：白色描边 + 路况配色 */
  drawRoadNet(ctx) {
    const colors = ['#12b886', '#f5a623', '#f03e3e', '#8f1d1d'];
    const roads = this.data.roads;
    /* 浅色底图：先铺白色路面，再按路况着色 */
    roads.forEach((r) => {
      this.drawPath(ctx, r.points, '#ffffff', r.class === 1 ? 10 : 7);
    });
    roads.forEach((r) => {
      this.drawPath(ctx, r.points, colors[r.level] || colors[0], r.class === 1 ? 5 : 3.5);
    });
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
    this.drawPath(ctx, this.data.track, 'rgba(134,142,150,.45)', 3, [6, 6]);
  }

  /* 按已行驶里程切分路线：已走（蓝）/ 未走（绿） */
  routeSplit() {
    const pts = this.data.route || [];
    if (pts.length < 2) return null;
    const traveled = this.traveled || 0;
    let acc = 0;
    const done = [pts[0]];
    for (let i = 1; i < pts.length; i++) {
      const seg = this.distM(pts[i - 1], pts[i]);
      if (acc + seg <= traveled) {
        done.push(pts[i]);
        acc += seg;
        continue;
      }
      const t = seg > 0 ? (traveled - acc) / seg : 0;
      const cut = {
        lat: pts[i - 1].lat + (pts[i].lat - pts[i - 1].lat) * t,
        lng: pts[i - 1].lng + (pts[i].lng - pts[i - 1].lng) * t,
      };
      done.push(cut);
      return { done, todo: [cut].concat(pts.slice(i)) };
    }
    return { done, todo: [pts[pts.length - 1]] };
  }

  distM(a, b) {
    const rad = Math.PI / 180;
    const dLat = (b.lat - a.lat) * rad;
    const dLng = (b.lng - a.lng) * rad;
    const x = Math.sin(dLat / 2) ** 2 +
      Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLng / 2) ** 2;
    return 2 * 6371000 * Math.asin(Math.sqrt(x));
  }

  drawRoute(ctx) {
    if (!this.data.route || this.data.route.length < 2) return;
    this.drawPath(ctx, this.data.route, '#ffffff', 11);
    const parts = this.routeSplit();
    const todo = parts && parts.todo.length > 1 ? parts.todo : this.data.route;
    this.drawPath(ctx, todo, '#00b26a', 7);
    this.drawArrows(ctx, todo, 'rgba(255,255,255,.95)');
    if (parts && parts.done.length > 1) {
      this.drawPath(ctx, parts.done, '#1a73e8', 7);
    }
  }

  /* 沿路线画方向箭头，间隔约 70 像素 */
  drawArrows(ctx, points, color) {
    if (!points || points.length < 2) return;
    const gap = 70;
    let acc = 0, next = 28;
    ctx.fillStyle = color;
    for (let i = 1; i < points.length; i++) {
      const a = this.project(points[i - 1].lat, points[i - 1].lng);
      const b = this.project(points[i].lat, points[i].lng);
      const dx = b.x - a.x, dy = b.y - a.y;
      const seg = Math.hypot(dx, dy);
      if (seg < 0.5) continue;
      const ang = Math.atan2(dy, dx);
      while (next <= acc + seg) {
        const t = (next - acc) / seg;
        const x = a.x + dx * t, y = a.y + dy * t;
        ctx.save();
        ctx.translate(x, y);
        ctx.rotate(ang);
        ctx.beginPath();
        ctx.moveTo(5.5, 0); ctx.lineTo(-4, 3.6); ctx.lineTo(-4, -3.6);
        ctx.closePath();
        ctx.fill();
        ctx.restore();
        next += gap;
      }
      acc += seg;
    }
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

  /* 方形编号标记：取货点 / 送货点，样式贴近配送 App */
  badgeMarker(ctx, lat, lng, fill, text, label) {
    const p = this.project(lat, lng);
    const size = 24;
    ctx.save();
    ctx.shadowColor = 'rgba(0,0,0,.18)';
    ctx.shadowBlur = 6;
    ctx.fillStyle = fill;
    roundRect(ctx, p.x - size / 2, p.y - size, size, size, 8);
    ctx.fill();
    ctx.shadowColor = 'transparent';
    ctx.fillStyle = '#fff';
    ctx.font = 'bold 12px -apple-system, "PingFang SC", sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText(text, p.x, p.y - size / 2 + 1);
    if (label) {
      ctx.font = '10.5px -apple-system, "PingFang SC", sans-serif';
      const width = ctx.measureText(label).width + 10;
      ctx.fillStyle = 'rgba(31,35,41,.82)';
      roundRect(ctx, p.x + 16, p.y - size + 4, width, 18, 5);
      ctx.fill();
      ctx.fillStyle = '#fff';
      ctx.textAlign = 'left';
      ctx.fillText(label, p.x + 21, p.y - size + 17);
    }
    ctx.restore();
  }

  drawCustomer(ctx) {
    const c = this.data.customer;
    if (!c) return;
    this.badgeMarker(ctx, c.lat, c.lng, '#0ca678', '送', '收货点');
  }

  drawShop(ctx) {
    const s = this.data.shop;
    if (!s) return;
    this.badgeMarker(ctx, s.lat, s.lng, '#f76707', '取', s.name || '取货点');
  }

  drawRider(ctx) {
    const r = this.data.rider;
    if (!r) return;
    const p = this.project(r.lat, r.lng);
    const pulse = 16 + Math.sin(performance.now() / 420) * 5;
    ctx.beginPath();
    ctx.arc(p.x, p.y, pulse, 0, Math.PI * 2);
    ctx.fillStyle = 'rgba(77,171,247,.16)';
    ctx.fill();

    /* 导航锥：以骑手为顶点朝行进方向，外圈带柔和光晕 */
    const heading = r.heading != null ? r.heading : 0;
    ctx.save();
    ctx.translate(p.x, p.y);
    ctx.rotate((heading * Math.PI) / 180);
    ctx.shadowColor = 'rgba(61,139,255,.75)';
    ctx.shadowBlur = 12;
    const grad = ctx.createLinearGradient(0, -18, 0, 14);
    grad.addColorStop(0, '#74c0fc');
    grad.addColorStop(1, '#1c7ed6');
    ctx.beginPath();
    ctx.moveTo(0, -18);
    ctx.lineTo(11, 12);
    ctx.lineTo(0, 6);
    ctx.lineTo(-11, 12);
    ctx.closePath();
    ctx.fillStyle = grad;
    ctx.fill();
    ctx.shadowColor = 'transparent';
    ctx.restore();

    ctx.beginPath();
    ctx.arc(p.x, p.y, 4, 0, Math.PI * 2);
    ctx.fillStyle = '#fff';
    ctx.fill();

    ctx.font = '11px -apple-system, "PingFang SC", sans-serif';
    ctx.fillStyle = '#495057';
    ctx.textAlign = 'left';
    ctx.fillText(r.source === 'sim' ? '骑手（模拟）' : '我的位置', p.x + 14, p.y - 12);
  }

  drawScale(ctx, w, h) {
    /* 比例尺：以中心纬度换算 100 米对应像素 */
    const metersPerDeg = 111320;
    const pxPer100m = (100 / metersPerDeg) * this.k;
    const len = Math.max(24, Math.min(pxPer100m, w * 0.4));
    const x = 14, y = h - 22;
    ctx.strokeStyle = '#98a1ac';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(x, y); ctx.lineTo(x + len, y);
    ctx.moveTo(x, y - 4); ctx.lineTo(x, y + 4);
    ctx.moveTo(x + len, y - 4); ctx.lineTo(x + len, y + 4);
    ctx.stroke();
    ctx.fillStyle = '#98a1ac';
    ctx.font = '10px -apple-system, sans-serif';
    ctx.textAlign = 'left';
    const meters = this.k ? Math.round((len / this.k) * metersPerDeg) : 100;
    ctx.fillText(`${meters} m`, x, y - 8);
  }

  /* ---------- 交互：拖动 / 双指缩放 / 滚轮 / 双击 ---------- */
  bindEvents() {
    const el = this.canvas;
    const pointers = new Map();
    let dragging = false;
    let last = null;
    let pinchDist = 0;
    let moved = 0;
    const notifyPan = () => { if (this.onUserPan) this.onUserPan(); };

    el.addEventListener('pointerdown', (e) => {
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      el.setPointerCapture(e.pointerId);
      if (pointers.size === 1) {
        dragging = true;
        moved = 0;
        last = { x: e.clientX, y: e.clientY };
      } else if (pointers.size === 2) {
        const [a, b] = Array.from(pointers.values());
        pinchDist = Math.hypot(a.x - b.x, a.y - b.y);
      }
    });

    el.addEventListener('pointermove', (e) => {
      if (!pointers.has(e.pointerId)) return;
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });

      /* 双指：按两指间距缩放 */
      if (pointers.size === 2) {
        const [a, b] = Array.from(pointers.values());
        const dist = Math.hypot(a.x - b.x, a.y - b.y);
        if (pinchDist > 0 && dist > 0) {
          const rect = el.getBoundingClientRect();
          const cx = (a.x + b.x) / 2 - rect.left;
          const cy = (a.y + b.y) / 2 - rect.top;
          const before = this.unproject(cx, cy);
          this.k = Math.max(800, Math.min(this.k * (dist / pinchDist), 200000));
          const after = this.unproject(cx, cy);
          this.center.x += after.mx - before.mx;
          this.center.y += after.my - before.my;
          this.draw();
          notifyPan();
        }
        pinchDist = dist;
        return;
      }

      /* 单指/鼠标：平移 */
      if (!dragging || !last) return;
      const dx = e.clientX - last.x;
      const dy = e.clientY - last.y;
      moved += Math.abs(dx) + Math.abs(dy);
      this.pan.x += dx;
      this.pan.y += dy;
      last = { x: e.clientX, y: e.clientY };
      if (moved > 6) notifyPan();
      this.draw();
    });

    const end = (e) => {
      pointers.delete(e.pointerId);
      if (dragging && moved <= 6 && this.markMode) {
        const rect = el.getBoundingClientRect();
        const pt = this.unproject(e.clientX - rect.left, e.clientY - rect.top);
        this.marks = this.marks || [];
        this.marks.push({
          lat: -pt.my,
          lng: pt.mx / Math.cos((this.lat0 * Math.PI) / 180),
        });
        this.markMode = false;
        this.draw();
      }
      dragging = false;
      last = null;
      if (pointers.size < 2) pinchDist = 0;
    };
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

    el.addEventListener('dblclick', () => this.zoomIn());
  }

  zoom(delta) {
    this.k = Math.max(800, Math.min((this.k || 12000) * (delta > 0 ? 1.3 : 0.77), 200000));
    this.draw();
  }

  zoomIn() { this.zoom(1); }

  zoomOut() { this.zoom(-1); }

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

  setTraveled(meters) {
    const next = Math.max(0, meters || 0);
    if (Math.abs(next - (this.traveled || 0)) < 20) return;
    this.traveled = next;
    this.draw();
  }

  /* 演示底图为平面视角，沉浸/正北只调整缩放与视野 */
  setImmersive(on) {
    this.k = Math.max(8000, Math.min((this.k || 16000) * (on ? 1.35 : 0.75), 120000));
    this.draw();
  }

  setNorth() {
    this.fit();
    this.draw();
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
