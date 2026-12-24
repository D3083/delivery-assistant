"""配送任务接口。"""
from flask import Blueprint, g, request

from common import fail, login_required, ok
from services import task_service as svc

bp = Blueprint("tasks", __name__)


@bp.get("/tasks")
@login_required
def list_tasks():
    status = request.args.get("status", "all")
    keyword = request.args.get("keyword", "").strip()
    scope = request.args.get("scope", "mine")
    rider_id = None if scope == "all" else g.rider["id"]
    data = svc.list_tasks(rider_id, status, keyword)
    return ok({"list": data, "total": len(data)})


@bp.get("/tasks/<int:task_id>")
@login_required
def task_detail(task_id):
    task = svc.task_with_customer(task_id)
    if not task:
        return fail(404, "任务不存在", 404)
    return ok(svc.decorate_task(task))


@bp.post("/tasks/<int:task_id>/accept")
@login_required
def accept(task_id):
    task, err = svc.accept_task(task_id, g.rider["id"])
    if err:
        return fail(400, err)
    return ok(svc.decorate_task(task), "接单成功")


@bp.post("/tasks/<int:task_id>/status")
@login_required
def change_status(task_id):
    body = request.get_json(silent=True) or {}
    target = body.get("status", "")
    if target not in ("accepted", "picking", "delivering", "done"):
        return fail(400, "status 取值非法")
    task, err = svc.change_status(task_id, target, g.rider["id"])
    if err:
        return fail(400, err)
    return ok(svc.decorate_task(task), "状态已更新")


@bp.post("/tasks/<int:task_id>/deliver")
@login_required
def deliver(task_id):
    task = svc.task_with_customer(task_id)
    if not task:
        return fail(404, "任务不存在", 404)
    if task["rider_id"] != g.rider["id"]:
        return fail(403, "该任务不属于当前骑手", 403)
    result, err = svc.change_status(task_id, "done", g.rider["id"])
    if err:
        return fail(400, err)
    return ok(result, "送达完成，轨迹已沉淀为路线样本")
