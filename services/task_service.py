"""配送任务、实时定位、路线推荐相关的数据服务。"""
import json
from datetime import datetime

import database as db
import geo

STATUS_FLOW = {
    "pending": ["accepted"],
    "accepted": ["picking"],
    "picking": ["delivering"],
    "delivering": ["done"],
    "done": [],
}

STATUS_TEXT = {
    "pending": "待接单",
    "accepted": "已接单",
    "picking": "已取货",
    "delivering": "配送中",
    "done": "已送达",
}


def rider_latest_location(rider_id):
    row = db.query_one(
        "SELECT lat, lng, accuracy, server_ts FROM locations "
        "WHERE rider_id = ? ORDER BY id DESC LIMIT 1",
        (rider_id,),
    )
    if row:
        return row
    return {"lat": 10.779800, "lng": 106.699000, "accuracy": None,
            "server_ts": None, "is_default": True}


def task_with_customer(task_id):
    return db.query_one(
        "SELECT t.*, c.name AS customer_name, c.phone AS customer_phone, "
        "c.address AS customer_address, c.district AS customer_district, "
        "c.lat AS customer_lat, c.lng AS customer_lng "
        "FROM tasks t JOIN customers c ON c.id = t.customer_id WHERE t.id = ?",
        (task_id,),
    )


def decorate_task(task, rider_loc=None):
    """给任务补充距离、预计送达时间等实时字段。"""
    if not task:
        return None
    loc = rider_loc or rider_latest_location(task["rider_id"] or 0)
    dist = geo.road_distance(loc["lat"], loc["lng"],
                             task["customer_lat"], task["customer_lng"])
    task["distance_m"] = int(round(dist))
    task["eta_min"] = int(round(geo.eta_seconds(dist) / 60))
    task["status_text"] = STATUS_TEXT.get(task["status"], task["status"])
    task["rider_lat"] = loc["lat"]
    task["rider_lng"] = loc["lng"]
    return task


def list_tasks(rider_id, status=None, keyword=None):
    sql = ("SELECT t.*, c.name AS customer_name, c.phone AS customer_phone, "
           "c.address AS customer_address, "
           "c.district AS customer_district, c.lat AS customer_lat, c.lng AS customer_lng "
           "FROM tasks t JOIN customers c ON c.id = t.customer_id WHERE 1=1")
    params = []
    if rider_id:
        sql += " AND t.rider_id = ?"
        params.append(rider_id)
    if status and status != "all":
        sql += " AND t.status = ?"
        params.append(status)
    if keyword:
        sql += " AND (t.order_no LIKE ? OR c.address LIKE ? OR t.goods LIKE ?)"
        like = f"%{keyword}%"
        params.extend([like, like, like])
    sql += " ORDER BY CASE t.status WHEN 'pending' THEN 0 WHEN 'accepted' THEN 1 " \
           "WHEN 'picking' THEN 2 WHEN 'delivering' THEN 3 ELSE 4 END, t.deadline ASC"
    rows = db.query_all(sql, tuple(params))
    loc = rider_latest_location(rider_id)
    return [decorate_task(r, loc) for r in rows]


def accept_task(task_id, rider_id):
    task = db.query_one("SELECT * FROM tasks WHERE id = ?", (task_id,))
    if not task:
        return None, "任务不存在"
    if task["status"] != "pending":
        return None, f"任务当前状态为{STATUS_TEXT.get(task['status'])}，不能重复接单"
    db.execute(
        "UPDATE tasks SET status = 'accepted', rider_id = ?, accepted_at = ? WHERE id = ?",
        (rider_id, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), task_id),
    )
    return task_with_customer(task_id), None


def change_status(task_id, target, rider_id):
    task = db.query_one("SELECT * FROM tasks WHERE id = ?", (task_id,))
    if not task:
        return None, "任务不存在"
    if task["rider_id"] != rider_id:
        return None, "该任务不属于当前骑手"
    allowed = STATUS_FLOW.get(task["status"], [])
    if target not in allowed:
        return None, f"状态不允许从{STATUS_TEXT.get(task['status'])}直接变更为{STATUS_TEXT.get(target, target)}"
    if target == "done":
        return deliver_task(task_id, rider_id)
    db.execute("UPDATE tasks SET status = ? WHERE id = ?", (target, task_id))
    return task_with_customer(task_id), None


def deliver_task(task_id, rider_id):
    task = db.query_one("SELECT * FROM tasks WHERE id = ?", (task_id,))
    if not task:
        return None, "任务不存在"
    customer = db.query_one("SELECT * FROM customers WHERE id = ?", (task["customer_id"],))
    points = db.query_all(
        "SELECT lat, lng FROM locations WHERE task_id = ? AND rider_id = ? ORDER BY id ASC",
        (task_id, rider_id),
    )
    if len(points) < 2:
        rider_loc = rider_latest_location(rider_id)
        points = geo.interpolate(rider_loc, {"lat": customer["lat"], "lng": customer["lng"]}, 10)
    else:
        points = [{"lat": p["lat"], "lng": p["lng"]} for p in points]

    distance = int(round(geo.polyline_distance(points)))
    duration = geo.eta_seconds(distance)
    db.execute("UPDATE tasks SET status = 'done', delivered_at = ? WHERE id = ?",
               (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), task_id))
    # 轨迹沉淀为历史路线，供后续相似任务推荐
    db.execute(
        "INSERT INTO route_history(task_id, rider_id, district, points, distance_m, "
        "duration_s) VALUES (?,?,?,?,?,?)",
        (task_id, rider_id, customer["district"],
         json.dumps(points, ensure_ascii=False), distance, duration),
    )
    result = task_with_customer(task_id)
    result["route_summary"] = {
        "points": len(points),
        "distance_m": distance,
        "duration_min": int(round(duration / 60)),
        "district": customer["district"],
    }
    return result, None


def save_route(task_id, rider_id):
    """任务未送达也允许手动沉淀轨迹（用于路线样本积累）。"""
    customer = db.query_one(
        "SELECT c.* FROM tasks t JOIN customers c ON c.id = t.customer_id WHERE t.id = ?",
        (task_id,),
    )
    if not customer:
        return None
    points = db.query_all(
        "SELECT lat, lng FROM locations WHERE task_id = ? ORDER BY id ASC", (task_id,))
    if len(points) < 2:
        return None
    points = [{"lat": p["lat"], "lng": p["lng"]} for p in points]
    dist = int(round(geo.polyline_distance(points)))
    db.execute(
        "INSERT INTO route_history(task_id, rider_id, district, points, distance_m, duration_s) "
        "VALUES (?,?,?,?,?,?)",
        (task_id, rider_id, customer["district"], json.dumps(points, ensure_ascii=False),
         dist, geo.eta_seconds(dist)),
    )
    return {"points": len(points), "distance_m": dist}
