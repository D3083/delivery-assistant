"""实时定位上报与轨迹查询接口。

支持批量补传：弱网时前端把点缓存在本地，恢复网络后一次性提交，
用 client_id 做幂等去重，避免重复点污染轨迹。
"""
from flask import Blueprint, g, request

import database as db
import geo
from common import fail, login_required, ok
from services.task_service import rider_latest_location, task_with_customer

bp = Blueprint("location", __name__)


@bp.post("/rider/location")
@login_required
def upload_location():
    body = request.get_json(silent=True) or {}
    points = body.get("points")
    if points is None and body.get("lat") is not None:
        points = [body]
    if not isinstance(points, list) or not points:
        return fail(400, "points 不能为空")
    if len(points) > 200:
        return fail(400, "单次最多上报 200 个点")

    task_id = body.get("task_id")
    source = body.get("source", "gps")
    saved, duplicated, invalid = 0, 0, 0

    conn = db.get_conn()
    try:
        for p in points:
            try:
                lat, lng = float(p["lat"]), float(p["lng"])
            except (KeyError, TypeError, ValueError):
                invalid += 1
                continue
            if not (-90 <= lat <= 90 and -180 <= lng <= 180):
                invalid += 1
                continue
            client_id = p.get("client_id") or None
            cur = conn.execute(
                "INSERT OR IGNORE INTO locations(rider_id, task_id, lat, lng, accuracy, "
                "speed, source, client_id, device_ts) VALUES (?,?,?,?,?,?,?,?,?)",
                (g.rider["id"], task_id, lat, lng, p.get("accuracy"), p.get("speed"),
                 source, client_id, p.get("ts")),
            )
            if cur.rowcount:
                saved += 1
            else:
                duplicated += 1
        conn.commit()
    finally:
        conn.close()

    latest = rider_latest_location(g.rider["id"])
    result = {
        "saved": saved,
        "duplicated": duplicated,
        "invalid": invalid,
        "latest": latest,
        "server_ts": db.query_one("SELECT datetime('now','localtime') AS t")["t"],
    }
    if task_id:
        task = task_with_customer(task_id)
        if task:
            dist = geo.road_distance(latest["lat"], latest["lng"],
                                     task["customer_lat"], task["customer_lng"])
            result["distance_m"] = int(round(dist))
            result["eta_min"] = int(round(geo.eta_seconds(dist) / 60))
    return ok(result)


@bp.get("/rider/location/latest")
@login_required
def latest_location():
    return ok(rider_latest_location(g.rider["id"]))


@bp.get("/rider/track")
@login_required
def track():
    task_id = request.args.get("task_id", type=int)
    limit = min(request.args.get("limit", default=500, type=int), 2000)
    sql = ("SELECT * FROM locations WHERE rider_id = ?")
    params = [g.rider["id"]]
    if task_id:
        sql += " AND task_id = ?"
        params.append(task_id)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    rows = db.query_all(sql, tuple(params))
    rows.reverse()
    points = [{"lat": r["lat"], "lng": r["lng"], "accuracy": r["accuracy"],
               "speed": r["speed"], "source": r["source"], "server_ts": r["server_ts"]}
              for r in rows]
    return ok({
        "task_id": task_id,
        "count": len(points),
        "distance_m": int(round(geo.polyline_distance(points))) if len(points) > 1 else 0,
        "points": points,
    })
