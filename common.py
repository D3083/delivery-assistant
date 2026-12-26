"""统一响应格式与鉴权装饰器。

响应体统一为 {code, message, data, timestamp}，与毕业设计系统的 API 规范保持一致。
"""
import functools
import time

from flask import g, jsonify, request

import database as db


def ok(data=None, message="success"):
    return jsonify({
        "code": 0,
        "message": message,
        "data": data,
        "timestamp": int(time.time()),
    })


def fail(code=400, message="参数错误", http_status=400, data=None):
    resp = jsonify({
        "code": code,
        "message": message,
        "data": data,
        "timestamp": int(time.time()),
    })
    resp.status_code = http_status
    return resp


def current_token():
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.headers.get("X-Token", "").strip()


def login_required(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        token = current_token()
        if not token:
            return fail(401, "未登录：缺少 token", 401)
        rider = db.query_one("SELECT * FROM riders WHERE token = ?", (token,))
        if not rider:
            return fail(401, "token 无效或已失效，请重新登录", 401)
        g.rider = rider
        return fn(*args, **kwargs)

    return wrapper


def admin_required(fn):
    """运营侧接口：仅管理员账号可访问，骑手账号返回 403。"""
    @functools.wraps(fn)
    @login_required
    def wrapper(*args, **kwargs):
        if (g.rider.get("role") or "rider") != "admin":
            return fail(403, "无权限：该功能仅管理员账号可用", 403)
        return fn(*args, **kwargs)

    return wrapper
