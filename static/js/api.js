/* 统一请求封装：token、超时、错误上报、耗时统计 */
const API = (() => {
  const BASE = '/api/v1';
  const stats = { errors: 0, lastRtt: 0, ok: 0 };

  function getToken() {
    return localStorage.getItem('token') || '';
  }

  function setToken(t) {
    if (t) localStorage.setItem('token', t);
    else localStorage.removeItem('token');
  }

  class ApiError extends Error {
    constructor(message, code) {
      super(message);
      this.code = code;
    }
  }

  /** 前端异常上报，走原生 fetch，避免与业务请求互相影响 */
  function reportLog(level, message, detail) {
    try {
      fetch('/api/v1/client-log', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          level,
          message,
          detail: typeof detail === 'string' ? detail : JSON.stringify(detail || ''),
          url: location.href,
          ua: navigator.userAgent,
        }),
      }).catch(() => {});
    } catch (e) { /* 日志失败不影响业务 */ }
  }

  async function request(path, options = {}) {
    const { method = 'GET', body, auth = true, timeout = 12000 } = options;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeout);
    const started = performance.now();
    const headers = { 'Content-Type': 'application/json' };
    if (auth && getToken()) headers['Authorization'] = 'Bearer ' + getToken();

    try {
      const res = await fetch(BASE + path, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: controller.signal,
      });
      const json = await res.json().catch(() => ({ code: res.status, message: '响应不是合法 JSON' }));
      stats.lastRtt = Math.round(performance.now() - started);
      if (json.code !== 0) {
        stats.errors += 1;
        if (json.code !== 401) {
          reportLog('warn', `API ${method} ${path} 业务失败: ${json.message}`);
        }
        throw new ApiError(json.message || '请求失败', json.code);
      }
      stats.ok += 1;
      return json.data;
    } catch (err) {
      if (!(err instanceof ApiError)) {
        stats.errors += 1;
        const msg = err.name === 'AbortError' ? '请求超时' : (err.message || '网络异常');
        reportLog('error', `API ${method} ${path} 失败: ${msg}`);
      }
      throw err;
    } finally {
      clearTimeout(timer);
    }
  }

  return {
    get: (path, opt) => request(path, { ...opt, method: 'GET' }),
    post: (path, body, opt) => request(path, { ...opt, method: 'POST', body }),
    setToken,
    getToken,
    stats,
    reportLog,
    ApiError,
  };
})();
