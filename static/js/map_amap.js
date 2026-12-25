/* 高德地图（AMap JS API 2.0）接入层
   设计：
   1. 与 map.js 的 CanvasMap 保持同一套接口（setData/setRider/fit/centerOn...），
      上层页面逻辑无需关心当前用的是高德底图还是内置演示底图；
   2. 底图用高德深色样式 + 实时路况瓦片，骑手用蓝色导航锥，取/送点用编号气泡；
   3. Key 由后端 /api/v1/config/map 下发（环境变量或 map.key），
      未配置或 SDK 加载失败时 createMap() 自动回退 Canvas 底图。 */

let amapSdkPromise = null;

function loadAmapSdk(cfg) {
  if (window.AMap) return Promise.resolve();
  if (amapSdkPromise) return amapSdkPromise;
  amapSdkPromise = new Promise((resolve, reject) => {
    /* 安全密钥必须在 SDK 脚本加载前挂到 window 上 */
    window._AMapSecurityConfig = { securityJsCode: cfg.security || '' };
    const script = document.createElement('script');
    script.async = true;
    script.src = `https://webapi.amap.com/maps?v=${cfg.version || '2.0'}`
      + `&key=${encodeURIComponent(cfg.key)}&plugin=AMap.Scale`;
    script.onload = () => (window.AMap ? resolve() : reject(new Error('高德 SDK 未就绪')));
    script.onerror = () => {
      amapSdkPromise = null;
      reject(new Error('高德地图 SDK 加载失败，请检查 Key 与网络'));
    };
    document.head.appendChild(script);
    setTimeout(() => {
      if (!window.AMap) {
        amapSdkPromise = null;
        reject(new Error('高德地图 SDK 加载超时'));
      }
    }, 8000);
  });
  return amapSdkPromise;
}

const TRAFFIC_COLORS = ['#12b886', '#f5a623', '#f03e3e', '#8f1d1d'];
const ROUTE_DONE = '#1a73e8';   /* 已行驶：蓝 */
const ROUTE_TODO = '#00b26a';   /* 未行驶：绿 */

/* WGS-84 → GCJ-02：设备定位是 WGS84，高德底图是 GCJ02，转换后不偏移 */
const GCJ_PI = Math.PI;
const GCJ_A = 6378245.0;
const GCJ_EE = 0.00669342162296594323;

function _gcjOutOfChina(lng, lat) {
  return lng < 72.004 || lng > 137.8347 || lat < 0.8293 || lat > 55.8271;
}

function _gcjTransformLat(x, y) {
  let ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * Math.sqrt(Math.abs(x));
  ret += (20.0 * Math.sin(6.0 * x * GCJ_PI) + 20.0 * Math.sin(2.0 * x * GCJ_PI)) * 2.0 / 3.0;
  ret += (20.0 * Math.sin(y * GCJ_PI) + 40.0 * Math.sin(y / 3.0 * GCJ_PI)) * 2.0 / 3.0;
  ret += (160.0 * Math.sin(y / 12.0 * GCJ_PI) + 320 * Math.sin(y * GCJ_PI / 30.0)) * 2.0 / 3.0;
  return ret;
}

function _gcjTransformLng(x, y) {
  let ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * Math.sqrt(Math.abs(x));
  ret += (20.0 * Math.sin(6.0 * x * GCJ_PI) + 20.0 * Math.sin(2.0 * x * GCJ_PI)) * 2.0 / 3.0;
  ret += (20.0 * Math.sin(x * GCJ_PI) + 40.0 * Math.sin(x / 3.0 * GCJ_PI)) * 2.0 / 3.0;
  ret += (150.0 * Math.sin(x / 12.0 * GCJ_PI) + 300.0 * Math.sin(x / 30.0 * GCJ_PI)) * 2.0 / 3.0;
  return ret;
}

function wgs2gcj(lng, lat) {
  if (_gcjOutOfChina(lng, lat)) return [lng, lat];
  let dLat = _gcjTransformLat(lng - 105.0, lat - 35.0);
  let dLng = _gcjTransformLng(lng - 105.0, lat - 35.0);
  const radLat = lat / 180.0 * GCJ_PI;
  let magic = Math.sin(radLat);
  magic = 1 - GCJ_EE * magic * magic;
  const sqrtMagic = Math.sqrt(magic);
  dLat = (dLat * 180.0) / ((GCJ_A * (1 - GCJ_EE)) / (magic * sqrtMagic) * GCJ_PI);
  dLng = (dLng * 180.0) / (GCJ_A / sqrtMagic * Math.cos(radLat) * GCJ_PI);
  return [lng + dLng, lat + dLat];
}

function _dist(a, b) {
  const rad = Math.PI / 180;
  const dLat = (b.lat - a.lat) * rad;
  const dLng = (b.lng - a.lng) * rad;
  const x = Math.sin(dLat / 2) ** 2 +
    Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLng / 2) ** 2;
  return 2 * 6371000 * Math.asin(Math.sqrt(x));
}

class AmapMap {
  constructor(cfg) {
    this.cfg = cfg || {};
    this.map = null;
    this.data = { rider: null, customer: null, shop: null, route: [],
                  segments: [], roads: [], track: [] };
    this.markers = {};
    this.riderEl = null;
    this.routeLines = [];
    this.trackLine = null;
    this.accCircle = null;
    this.heading = 0;
    this.follow = true;
    this.traffic = null;
    this.pitch = 0;
    this.immersive = true;
    this.overviewMode = true;
    this.traveled = 0;
    this.onUserPan = null;
    this.ready = false;
  }

  async init(host) {
    this.map = new AMap.Map(host, {
      viewMode: '2D',
      pitch: 0,
      rotation: 0,
      zoom: 17,
      center: wgs2gcj(113.9348, 22.5406),
      mapStyle: this.cfg.style || 'amap://styles/normal',
      features: ['bg', 'road', 'building', 'point'],
      showLabel: true,
      showBuildingBlock: true,
      resizeEnable: true,
      dragEnable: true,
      zoomEnable: true,
      scrollWheel: true,
      touchZoom: true,
      doubleClickZoom: true,
      rotateEnable: false,
      animateEnable: true,
    });
    /* 用户手动拖动后暂停自动跟随，点「回到骑手」恢复 */
    this.map.on('dragstart', () => {
      if (this.onUserPan) this.onUserPan();
    });
    if (this.cfg.traffic !== false) {
      /* 高德实时路况图层，3 分钟自动刷新，和导航里的路况一致 */
      this.traffic = new AMap.TileLayer.Traffic({ zIndex: 10, autoRefresh: true, interval: 180 });
      this.map.add(this.traffic);
    }
    this.map.on('complete', () => { this.ready = true; this.render(); });
    return this;
  }

  /* ---------- 覆盖物 ---------- */
  _badgeEl(text, cls, label) {
    const el = document.createElement('div');
    el.className = 'amap-badge ' + cls;
    el.innerHTML = `<b>${text}</b>${label ? `<span>${label}</span>` : ''}`;
    return el;
  }

  _riderEl() {
    const el = document.createElement('div');
    el.className = 'amap-rider';
    el.innerHTML = '<i class="cone"></i><i class="core"></i>';
    return el;
  }

  _pos(p) { return wgs2gcj(p.lng, p.lat); }

  _upsertStop(kind, point, cls, text, label) {
    if (!point) {
      if (this.markers[kind]) {
        this.map.remove(this.markers[kind]);
        this.markers[kind] = null;
      }
      return;
    }
    const pos = this._pos(point);
    if (!this.markers[kind]) {
      this.markers[kind] = new AMap.Marker({
        position: pos,
        content: this._badgeEl(text, cls, label),
        anchor: 'bottom-center',
        offset: new AMap.Pixel(0, -4),
        zIndex: 120,
      });
      this.map.add(this.markers[kind]);
    } else {
      this.markers[kind].setPosition(pos);
      this.markers[kind].setContent(this._badgeEl(text, cls, label));
    }
  }

  _clearRoute() {
    if (this.routeLines.length && this.map) {
      this.map.remove(this.routeLines);
    }
    this.routeLines = [];
  }

  _line(points, color, weight, opts) {
    const path = points.map((p) => this._pos(p));
    const line = new AMap.Polyline({
      path,
      strokeColor: color,
      strokeWeight: weight,
      strokeOpacity: (opts && opts.opacity) != null ? opts.opacity : 1,
      lineJoin: 'round',
      lineCap: 'round',
      showDir: !!(opts && opts.dir),
      dirColor: '#ffffff',
      zIndex: (opts && opts.zIndex) || 60,
      strokeStyle: (opts && opts.dash) ? 'dashed' : 'solid',
    });
    this.routeLines.push(line);
    return line;
  }

  render() {
    if (!this.map) return;
    this._renderRider();
    this._renderStops();
    this._renderRoute();
  }

  _renderStops() {
    const d = this.data;
    this._upsertStop('shop', d.shop, 'pickup', '取', d.shop && d.shop.name);
    this._upsertStop('customer', d.customer, 'deliver', '送', '收货点');
  }

  /* 按已行驶里程把路线切成「已走（蓝）」与「未走（绿）」 */
  _splitRoute() {
    const pts = this.data.route || [];
    if (pts.length < 2) return null;
    const traveled = this.traveled || 0;
    if (traveled <= 1) return { done: [], todo: pts };
    let acc = 0;
    const done = [pts[0]];
    for (let i = 1; i < pts.length; i++) {
      const seg = _dist(pts[i - 1], pts[i]);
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

  _renderRoute() {
    const d = this.data;
    this._clearRoute();
    if (d.track && d.track.length > 1) {
      const trackLine = this._line(d.track, '#8a949e', 3,
        { opacity: .5, zIndex: 40, dash: true });
      this.map.add(trackLine);
    }
    if (d.route && d.route.length > 1) {
      this.map.add(this._line(d.route, '#ffffff', 11, { opacity: .95, zIndex: 50 }));
      const parts = this._splitRoute();
      const todo = parts && parts.todo.length > 1 ? parts.todo : d.route;
      this.map.add(this._line(todo, ROUTE_TODO, 7, { zIndex: 60, dir: true }));
      if (parts && parts.done.length > 1) {
        this.map.add(this._line(parts.done, ROUTE_DONE, 7, { zIndex: 61 }));
      }
    }
  }

  _renderRider() {
    const d = this.data;
    if (!d.rider || !this.map) return;
    const pos = this._pos(d.rider);
    if (!this.markers.rider) {
      this.riderEl = this._riderEl();
      this.markers.rider = new AMap.Marker({
        position: pos, content: this.riderEl, anchor: 'center', zIndex: 200,
      });
      this.map.add(this.markers.rider);
    } else {
      this.markers.rider.setPosition(pos);
    }
    const heading = d.rider.heading != null ? d.rider.heading : this.heading;
    this.heading = heading;
    const cone = this.riderEl && this.riderEl.querySelector('.cone');
    if (cone) cone.style.transform = `rotate(${heading}deg)`;

    const acc = d.rider.accuracy;
    if (acc && acc > 0 && acc < 300) {
      if (!this.accCircle) {
        this.accCircle = new AMap.Circle({
          center: pos, radius: acc, strokeColor: '#4dabf7', strokeOpacity: .5,
          strokeWeight: 1, fillColor: '#4dabf7', fillOpacity: .12, zIndex: 30,
        });
        this.map.add(this.accCircle);
      } else {
        this.accCircle.setCenter(pos);
        this.accCircle.setRadius(acc);
      }
    }
    if (this.follow) this.map.setCenter(pos);
  }

  /* ---------- 与 CanvasMap 对齐的接口 ---------- */
  setData(patch) {
    if (patch && patch.route) this.traveled = 0;
    Object.assign(this.data, patch);
    if (this.map) {
      this.render();
      this.fit();
    }
  }

  setRider(pos) {
    this.data.rider = { ...this.data.rider, ...pos };
    if (this.map) this._renderRider();
  }

  setFollow(on) { this.follow = !!on; }

  setTraveled(meters) {
    const next = Math.max(0, meters || 0);
    if (Math.abs(next - this.traveled) < 20) return;
    this.traveled = next;
    if (this.map) this._renderRoute();
  }

  setImmersive(on) {
    this.immersive = !!on;
    if (!this.map) return;
    const target = this.data.rider || { lng: 113.9348, lat: 22.5406 };
    this.map.setZoomAndCenter(this.immersive ? 18 : 16, this._pos(target));
  }

  setNorth() {
    if (!this.map) return;
    this.map.setRotation(0);
    this.map.setPitch(0);
  }

  setOverviewMode(on) {
    this.overviewMode = !!on;
    if (this.map) this.fit();
  }

  /* ---------- 缩放 ---------- */
  zoom(delta) {
    if (!this.map) return;
    const z = this.map.getZoom() || 17;
    this.map.setZoom(Math.max(4, Math.min(20, z + delta)));
  }

  zoomIn() { this.zoom(1); }

  zoomOut() { this.zoom(-1); }

  /* 点击地图添加标记 */
  setMarkMode(on) {
    this.markMode = !!on;
    if (!this.map) return;
    if (!this._markClick) {
      this._markClick = (e) => {
        if (!this.markMode) return;
        const marker = new AMap.Marker({
          position: e.lnglat,
          content: '<div class="amap-badge" style="background:#1f2329">标记</div>',
          offset: new AMap.Pixel(-16, -12),
          zIndex: 95,
        });
        this.map.add(marker);
        this.marks = this.marks || [];
        this.marks.push(marker);
        this.markMode = false;
      };
      this.map.on('click', this._markClick);
    }
  }

  farFromRider(points) {
    const r = this.data.rider;
    if (!r || !points.length) return false;
    return points.some((p) => Math.abs(p.lat - r.lat) > 0.2 || Math.abs(p.lng - r.lng) > 0.2);
  }

  fit() {
    if (!this.map) return;
    const d = this.data;
    const others = [];
    if (d.shop) others.push(d.shop);
    if (d.customer) others.push(d.customer);
    (d.route || []).forEach((p) => others.push(p));
    if (d.rider && (!others.length || this.farFromRider(others))) {
      /* 真实定位与任务点相距太远时，以定位位置为准，不强行把两地塞进一屏 */
      this.map.setZoomAndCenter(16, this._pos(d.rider));
      return;
    }
    this.map.setFitView(null, false, [70, 60, this.overviewMode === false ? 200 : 320, 60]);
  }

  centerOn(kind) {
    const target = kind === 'rider' ? this.data.rider : this.data[kind];
    if (!target || !this.map) return this.fit();
    this.map.setZoomAndCenter(17, this._pos(target));
  }

  setTraffic(on) {
    if (!this.map || !this.traffic) return;
    if (on) this.map.add(this.traffic);
    else this.map.remove(this.traffic);
  }

  togglePitch() {
    if (!this.map) return 45;
    this.pitch = this.pitch > 10 ? 0 : 45;
    this.map.setPitch(this.pitch);
    return this.pitch;
  }

  resize() { if (this.map) this.map.resize(); }
  draw() { /* 高德自身渲染，无需逐帧重绘 */ }
  startLoop() { /* 同上 */ }
  stopLoop() { /* 同上 */ }
}

/* 工厂：有 Key 走高德，没有则回退内置 Canvas 底图 */
async function createMap(canvas, host) {
  try {
    const cfg = await API.get('/config/map', { auth: false });
    if (cfg && cfg.provider === 'amap' && cfg.key) {
      await loadAmapSdk(cfg);
      const map = new AmapMap(cfg);
      await map.init(host);
      host.classList.add('show');
      canvas.style.display = 'none';
      return map;
    }
  } catch (err) {
    console.warn('[地图] 高德底图不可用，回退演示底图：', err.message);
  }
  host.classList.remove('show');
  host.innerHTML = '';
  canvas.style.display = '';
  return new CanvasMap(canvas);
}
