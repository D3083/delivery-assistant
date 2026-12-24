"""路线推荐：基于历史轨迹的相似任务路线复用。

思路：
1. 取目标客户所在城区的历史路线样本；
2. 用「直线距离差 + 时间新旧」打分，挑最相似的一条；
3. 把骑手当前位置接到历史路线上离他最近的节点，再补上客户终点；
4. 无样本时退化为直线参考路线，并明确告知来源，避免误导。
"""
import json
from datetime import datetime

import database as db
import geo
import config
from services.task_service import rider_latest_location


def _parse_time(text):
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return datetime.now()


def _clean_points(points):
    out = []
    for p in points:
        if not out or (abs(out[-1]["lat"] - p["lat"]) > 1e-6 or
                       abs(out[-1]["lng"] - p["lng"]) > 1e-6):
            out.append({"lat": round(p["lat"], 6), "lng": round(p["lng"], 6)})
    return out


def recommend(task, rider_id):
    customer = db.query_one("SELECT * FROM customers WHERE id = ?", (task["customer_id"],))
    rider_loc = rider_latest_location(rider_id)
    start = {"lat": rider_loc["lat"], "lng": rider_loc["lng"]}
    end = {"lat": customer["lat"], "lng": customer["lng"]}
    straight = geo.road_distance(start["lat"], start["lng"], end["lat"], end["lng"])

    history = db.query_all(
        "SELECT * FROM route_history WHERE district = ? ORDER BY id DESC LIMIT 20",
        (customer["district"],),
    )

    best, best_score = None, None
    for row in history:
        pts = json.loads(row["points"])
        if len(pts) < 2:
            continue
        sample_start = pts[0]
        sample_len = geo.haversine(sample_start["lat"], sample_start["lng"],
                                   end["lat"], end["lng"]) * config.ROAD_FACTOR
        length_gap = abs(sample_len - straight)
        age_days = max(0.0, (datetime.now() - _parse_time(row["created_at"])).total_seconds() / 86400)
        # 距离越接近越好，越新越好；旧样本每天衰减 15 米权重
        score = length_gap + age_days * 15
        if best_score is None or score < best_score:
            best, best_score = (row, pts), score

    if best is None:
        points = geo.interpolate(start, end, 10)
        dist = int(round(straight))
        return {
            "source": "straight",
            "confidence": 0.0,
            "points": points,
            "distance_m": dist,
            "duration_s": geo.eta_seconds(dist),
            "reason": f"{customer['district']} 暂无历史路线样本，已按直线距离估算，骑行后会自动沉淀为新样本",
            "samples": 0,
        }

    row, pts = best
    # 找到历史路线上离骑手最近的接入点
    nearest_idx = min(
        range(len(pts)),
        key=lambda i: geo.haversine(start["lat"], start["lng"], pts[i]["lat"], pts[i]["lng"]),
    )
    route = _clean_points([start] + pts[nearest_idx:] + [end])
    dist = int(round(geo.polyline_distance(route)))
    diff_ratio = abs(dist - straight) / max(straight, 1)
    confidence = round(max(0.35, min(0.96, 1 - diff_ratio * 0.8)), 2)
    return {
        "source": "history",
        "confidence": confidence,
        "points": route,
        "distance_m": dist,
        "duration_s": geo.eta_seconds(dist),
        "reason": (f"命中 {customer['district']} 的历史路线 #{row['id']}"
                   f"（样本长 {row['distance_m']} 米，接入点第 {nearest_idx + 1} 个节点）"),
        "samples": len(history),
        "history_task_id": row["task_id"],
    }


def history_list(limit=10):
    rows = db.query_all(
        "SELECT id, task_id, district, distance_m, duration_s, created_at, points "
        "FROM route_history ORDER BY id DESC LIMIT ?", (limit,))
    for r in rows:
        r["points"] = json.loads(r["points"])
    return rows
