"""配送任务、实时定位、路线推荐相关的数据服务。"""
import json
import random
from datetime import datetime, timedelta

import config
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


DEFAULT_LOCATION = {"lat": 22.540600, "lng": 113.934800, "accuracy": None,
                    "server_ts": None, "is_default": True}


def rider_latest_location(rider_id):
    """返回骑手上报的最新真实定位。

    不做任何城市/区域过滤：不论骑手在深圳哪个区，都以设备上报的
    最后一个点为基准，只有从未上报过才用配送站坐标兜底。
    """
    row = db.query_one(
        "SELECT lat, lng, accuracy, server_ts FROM locations "
        "WHERE rider_id = ? ORDER BY id DESC LIMIT 1",
        (rider_id,),
    )
    if row:
        row["is_default"] = False
        return row
    return dict(DEFAULT_LOCATION)


def task_with_customer(task_id):
    return db.query_one(
        "SELECT t.*, c.name AS customer_name, c.phone AS customer_phone, "
        "c.address AS customer_address, c.district AS customer_district, "
        "c.lat AS customer_lat, c.lng AS customer_lng "
        "FROM tasks t JOIN customers c ON c.id = t.customer_id WHERE t.id = ?",
        (task_id,),
    )


def _parse_items(raw):
    """把库里的 JSON 商品明细解析成列表，兼容空值/脏数据。"""
    if not raw:
        return []
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return []
    return [i for i in data if isinstance(i, dict) and i.get("name")]


def decorate_task(task, rider_loc=None):
    """给任务补充距离、预计送达时间、取货点距离等实时字段。"""
    if not task:
        return None
    loc = rider_loc or rider_latest_location(task["rider_id"] or 0)
    dist = geo.road_distance(loc["lat"], loc["lng"],
                             task["customer_lat"], task["customer_lng"])
    task["distance_m"] = int(round(dist))
    task["eta_min"] = int(round(geo.eta_seconds(dist) / 60))
    # 取货点（商家）距离：待取货阶段导航用
    if task.get("shop_lat") and task.get("shop_lng"):
        shop_dist = geo.road_distance(loc["lat"], loc["lng"],
                                     task["shop_lat"], task["shop_lng"])
        task["pickup_distance_m"] = int(round(shop_dist))
        task["pickup_eta_min"] = max(1, int(round(geo.eta_seconds(shop_dist) / 60)))
    # 商品明细与实付金额（配送卡片展示）
    items = _parse_items(task.get("items"))
    total = sum(float(i.get("price") or 0) * int(i.get("qty") or 1) for i in items)
    task["items"] = items
    task["item_count"] = sum(int(i.get("qty") or 1) for i in items) if items else 1
    task["pay_total"] = round(total, 2) if total else round(float(task.get("cod_vnd") or 0), 2)
    # 距离截止时间还有多少分钟（用于「剩余 xx 分钟内送达」）
    remain = None
    if task.get("deadline"):
        try:
            deadline = datetime.strptime(task["deadline"], "%Y-%m-%d %H:%M:%S")
            remain = int(round((deadline - datetime.now()).total_seconds() / 60))
        except (TypeError, ValueError):
            remain = None
    task["remain_min"] = remain
    task["status_text"] = STATUS_TEXT.get(task["status"], task["status"])
    task["stage"] = "pickup" if task["status"] in ("pending", "accepted") else "deliver"
    task["rider_lat"] = loc["lat"]
    task["rider_lng"] = loc["lng"]
    return task


def summary_of(tasks):
    """按阶段汇总：待接单 / 待取货 / 配送中 / 已完成。"""
    counts = {"pending": 0, "accepted": 0, "delivering": 0, "done": 0}
    for t in tasks:
        s = t["status"]
        if s == "pending":
            counts["pending"] += 1
        elif s == "accepted":
            counts["accepted"] += 1
        elif s in ("picking", "delivering"):
            counts["delivering"] += 1
        else:
            counts["done"] += 1
    return {"total": len(tasks), **counts}


def list_tasks(rider_id, status=None, keyword=None):
    sql = ("SELECT t.*, c.name AS customer_name, c.phone AS customer_phone, "
           "c.address AS customer_address, "
           "c.district AS customer_district, c.lat AS customer_lat, c.lng AS customer_lng "
           "FROM tasks t JOIN customers c ON c.id = t.customer_id WHERE 1=1")
    params = []
    if rider_id:
        # 新任务是公共单池：未分配骑手的待接单所有人都能看到
        sql += " AND (t.rider_id = ? OR (t.status = 'pending' AND t.rider_id IS NULL))"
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


def ensure_pending_pool(minimum=7):
    """保证待接单大厅始终有足够的单子，少于 minimum 时自动补单。"""
    db.execute("UPDATE tasks SET rider_id = NULL WHERE status = 'pending'")
    row = db.query_one("SELECT COUNT(*) AS c FROM tasks WHERE status = 'pending'")
    need = minimum - (row["c"] if row else 0)
    if need <= 0:
        return 0
    customers = db.query_all("SELECT id FROM customers")
    shops = db.query_all(
        "SELECT shop_name, shop_addr, shop_lat, shop_lng, goods, items, fee_vnd, cod_vnd "
        "FROM tasks WHERE shop_name IS NOT NULL AND items IS NOT NULL "
        "ORDER BY RANDOM() LIMIT 12")
    if not customers or not shops:
        return 0
    now = datetime.now()
    made = 0
    for _ in range(need):
        cust = random.choice(customers)
        shop = random.choice(shops)
        created = now - timedelta(minutes=random.randint(1, 6))
        deadline = now + timedelta(minutes=random.choice([45, 60, 90, 120, 150]))
        order_no = f"SZ{now.strftime('%Y%m%d')}{random.randint(100000, 999999)}"
        db.execute(
            "INSERT INTO tasks(order_no, customer_id, rider_id, status, goods, weight_kg, "
            "cod_vnd, fee_vnd, note, created_at, deadline, shop_name, shop_addr, shop_lat, "
            "shop_lng, items) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (order_no, cust["id"], None, "pending", shop["goods"],
             round(random.uniform(0.5, 4.0), 1), shop["cod_vnd"], shop["fee_vnd"], "",
             created.strftime("%Y-%m-%d %H:%M:%S"),
             deadline.strftime("%Y-%m-%d %H:%M:%S"),
             shop["shop_name"], shop["shop_addr"], shop["shop_lat"], shop["shop_lng"],
             shop["items"]),
        )
        made += 1
    return made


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

    # 送达距离校验：必须在签收点 ARRIVE_RADIUS_M 范围内，按设备最新定位计算
    loc = rider_latest_location(rider_id)
    radius = float(getattr(config, "ARRIVE_RADIUS_M", 10))
    dist = geo.haversine(loc["lat"], loc["lng"], customer["lat"], customer["lng"])
    if dist > radius:
        return None, (f"你未到达送货点附近，当前距签收点约 {int(round(dist))} 米，"
                      f"需进入 {int(radius)} 米范围内才能确认送达")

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
