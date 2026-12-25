"""路线推荐接口。"""
from flask import Blueprint, g, request

from common import fail, login_required, ok
from services import roadnet, route_service

bp = Blueprint("route", __name__)


@bp.get("/tasks/<int:task_id>/route-recommend")
@login_required
def recommend(task_id):
    task = db_task(task_id)
    if not task:
        return fail(404, "任务不存在", 404)
    strategy = request.args.get("strategy", default="fastest")
    if strategy not in ("fastest", "avoid"):
        strategy = "fastest"
    to = request.args.get("to")
    if to not in ("pickup", "deliver"):
        to = None
    return ok(route_service.recommend(task, g.rider["id"], strategy, to))


@bp.get("/traffic/roads")
@login_required
def traffic_roads():
    """全路网路况快照，用于地图底图按拥堵等级着色。"""
    return ok(roadnet.snapshot())


@bp.get("/routes/history")
@login_required
def history():
    limit = min(request.args.get("limit", default=10, type=int), 50)
    return ok({"list": route_service.history_list(limit)})


def db_task(task_id):
    import database as db
    return db.query_one("SELECT * FROM tasks WHERE id = ?", (task_id,))
