"""运营侧接口：汇总、商品、异常提醒、爬虫触发、日志（仅管理员账号可访问）。"""
from flask import Blueprint, request

import database as db
from common import admin_required, fail, ok
from crawler import pipeline
from services import ops_service

bp = Blueprint("ops", __name__)


@bp.get("/ops/summary")
@admin_required
def summary():
    return ok(ops_service.summary())


@bp.get("/ops/products")
@admin_required
def products():
    keyword = request.args.get("keyword", "").strip()
    category = request.args.get("category", "").strip()
    limit = min(request.args.get("limit", default=100, type=int), 300)
    sql = "SELECT * FROM products WHERE 1=1"
    params = []
    if keyword:
        sql += " AND (title LIKE ? OR keywords LIKE ?)"
        params.extend([f"%{keyword}%", f"%{keyword}%"])
    if category and category != "all":
        sql += " AND category = ?"
        params.append(category)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    rows = db.query_all(sql, tuple(params))
    cats = db.query_all("SELECT DISTINCT category FROM products ORDER BY category")
    return ok({"list": rows, "categories": [c["category"] for c in cats], "total": len(rows)})


@bp.get("/ops/alerts")
@admin_required
def alerts():
    status = request.args.get("status", "open")
    return ok({"list": ops_service.list_alerts(status)})


@bp.post("/ops/alerts/<int:alert_id>/handle")
@admin_required
def handle_alert(alert_id):
    row = ops_service.handle_alert(alert_id)
    if not row:
        return fail(404, "提醒不存在", 404)
    return ok(row, "已处理")


@bp.post("/ops/crawler/run")
@admin_required
def run_crawler():
    body = request.get_json(silent=True) or {}
    limit = max(1, min(int(body.get("limit", 8)), 20))
    base = body.get("base_url") or f"http://127.0.0.1:{request.host.split(':')[-1]}/mock/"
    return ok(pipeline.run(limit=limit, base_url=base), "抓取完成")


@bp.get("/ops/crawler/runs")
@admin_required
def crawl_runs():
    limit = min(request.args.get("limit", default=10, type=int), 50)
    rows = db.query_all("SELECT * FROM crawl_runs ORDER BY id DESC LIMIT ?", (limit,))
    return ok({"list": rows})


@bp.get("/ops/logs")
@admin_required
def logs():
    limit = min(request.args.get("limit", default=20, type=int), 100)
    rows = db.query_all(
        "SELECT * FROM client_logs ORDER BY id DESC LIMIT ?", (limit,))
    return ok({"list": rows})


@bp.post("/client-log")
def client_log():
    body = request.get_json(silent=True) or {}
    if not body.get("message"):
        return fail(400, "message 不能为空")
    body.setdefault("ua", request.headers.get("User-Agent", ""))
    ops_service.client_log(body)
    return ok(message="已记录")

