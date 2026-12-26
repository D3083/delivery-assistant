"""登录鉴权接口。"""
import uuid

from flask import Blueprint, g, request

import database as db
import config
from common import fail, login_required, ok

bp = Blueprint("auth", __name__)


@bp.post("/auth/login")
def login():
    body = request.get_json(silent=True) or {}
    phone = str(body.get("phone", "")).strip()
    password = str(body.get("password", "")).strip()
    if not phone or not password:
        return fail(400, "手机号和密码不能为空")

    rider = db.query_one("SELECT * FROM riders WHERE phone = ?", (phone,))
    if not rider or rider["password"] != (password or config.DEFAULT_PASSWORD):
        return fail(401, "账号或密码错误", 401)

    token = uuid.uuid4().hex
    db.execute("UPDATE riders SET token = ?, status = 'online' WHERE id = ?", (token, rider["id"]))
    role = rider.get("role") or "rider"
    return ok({
        "token": token,
        "rider": {
            "id": rider["id"],
            "name": rider["name"],
            "phone": rider["phone"],
            "vehicle": rider["vehicle"],
            "role": role,
            "role_name": "管理员" if role == "admin" else "骑手",
        },
        "expire_hint": "演示环境 token 长期有效，重新登录会刷新",
    }, "登录成功")


@bp.post("/auth/logout")
@login_required
def logout():
    db.execute("UPDATE riders SET token = NULL WHERE id = ?", (g.rider["id"],))
    return ok(message="已退出登录")


@bp.get("/auth/me")
@login_required
def me():
    r = g.rider
    role = r.get("role") or "rider"
    stat = db.query_one(
        "SELECT COUNT(*) AS total, "
        "SUM(CASE WHEN status='done' THEN 1 ELSE 0 END) AS done, "
        "COALESCE(SUM(CASE WHEN status='done' THEN fee_vnd ELSE 0 END),0) AS income "
        "FROM tasks WHERE rider_id = ?", (r["id"],))
    return ok({
        "id": r["id"], "name": r["name"], "phone": r["phone"], "vehicle": r["vehicle"],
        "role": role, "role_name": "管理员" if role == "admin" else "骑手",
        "status": r["status"],
        "stats": {"total": stat["total"] or 0, "done": stat["done"] or 0,
                  "income_vnd": stat["income"] or 0},
    })
