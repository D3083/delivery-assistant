"""路线推荐接口。"""
from flask import Blueprint, g, request

from common import fail, login_required, ok
from services import route_service

bp = Blueprint("route", __name__)


@bp.get("/tasks/<int:task_id>/route-recommend")
@login_required
def recommend(task_id):
    task = db_task(task_id)
    if not task:
        return fail(404, "任务不存在", 404)
    return ok(route_service.recommend(task, g.rider["id"]))


@bp.get("/routes/history")
@login_required
def history():
    limit = min(request.args.get("limit", default=10, type=int), 50)
    return ok({"list": route_service.history_list(limit)})


def db_task(task_id):
    import database as db
    return db.query_one("SELECT * FROM tasks WHERE id = ?", (task_id,))
