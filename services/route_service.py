"""路线推荐：基于自建路网与实时路况规划路线（贴近高德导航的规划方式）。

流程：
1. 取骑手当前位置与客户坐标，吸附到最近路口；
2. 用 A* 在路网上按「实际通行时间」寻路，时间由路况等级折算的速度决定；
3. 输出转向指引、红绿灯数量、路况构成，并给出「最快 / 少拥堵」两条备选；
4. 路网不可用时退化为直线估算，并明确标注来源，避免误导。
"""
import json
from datetime import datetime

import database as db
import geo
import config
from services import roadnet
from services.task_service import rider_latest_location


def _history_hint(district):
    """历史样本只作为参考信息，不再决定主路线。"""
    rows = db.query_all(
        "SELECT id, distance_m, created_at FROM route_history WHERE district = ? "
        "ORDER BY id DESC LIMIT 20", (district,))
    return rows


def _off_map_note(start, end):
    """真实定位可能远离演示路网（例如在深圳打开页面），此时给出明确说明。"""
    for name, point in (("当前位置", start), ("目的地", end)):
        gap = roadnet.coverage_gap(point)
        if gap > roadnet.COVERAGE_M:
            return f"{name}距演示路网约 {gap / 1000:.0f} 公里，超出路网覆盖范围"
    return None


def _straight_plan(start, end, straight, stage, target, reason, samples):
    points = geo.interpolate(start, end, 10)
    dist = int(round(straight))
    return {
        "source": "straight",
        "stage": stage,
        "target": target,
        "confidence": 0.0,
        "points": points,
        "distance_m": dist,
        "duration_s": geo.eta_seconds(dist),
        "steps": [],
        "segments": [],
        "traffic": {"levels": [0, 0, 0, 0], "names": roadnet.LEVEL_NAMES,
                    "colors": roadnet.LEVEL_COLOR, "lengths": [0, 0, 0, 0],
                    "ratio": [0, 0, 0, 0]},
        "signals": 0,
        "alternatives": [],
        "strategy": "fastest",
        "reason": reason,
        "samples": samples,
    }


def recommend(task, rider_id, strategy="fastest", to=None):
    customer = db.query_one("SELECT * FROM customers WHERE id = ?", (task["customer_id"],))
    rider_loc = rider_latest_location(rider_id)
    start = {"lat": rider_loc["lat"], "lng": rider_loc["lng"]}
    stage = "pickup" if task["status"] in ("pending", "accepted") else "deliver"
    if to in ("pickup", "deliver"):
        stage = to
    if stage == "pickup" and task.get("shop_lat") and task.get("shop_lng"):
        end = {"lat": task["shop_lat"], "lng": task["shop_lng"]}
        target = task.get("shop_name") or "取货商家"
    else:
        stage = "deliver"
        end = {"lat": customer["lat"], "lng": customer["lng"]}
        target = customer["name"]
    straight = geo.road_distance(start["lat"], start["lng"], end["lat"], end["lng"])
    history = _history_hint(customer["district"])

    off_map = _off_map_note(start, end)
    if off_map:
        return _straight_plan(start, end, straight, stage, target,
                              f"{off_map}，已按直线距离估算；配置高德 Key 后可获取真实路线",
                              len(history))

    try:
        primary = roadnet.plan(start, end, strategy)
        plans = roadnet.alternatives(start, end)
        ratio = primary["summary"]["ratio"]
        reason = (f"按路网与实时路况规划：畅通 {round(ratio[0] * 100)}%、"
                  f"缓行 {round(ratio[1] * 100)}%、拥堵 {round(ratio[2] * 100)}%，"
                  f"途经 {primary['signals']} 个红绿灯")
        return {
            "source": "roadnet",
            "stage": stage,
            "target": target,
            "confidence": 0.92,
            "points": primary["points"],
            "distance_m": primary["distance_m"],
            "duration_s": primary["duration_s"],
            "steps": primary["steps"],
            "segments": primary["segments"],
            "traffic": primary["summary"],
            "signals": primary["signals"],
            "alternatives": plans,
            "strategy": primary["strategy"],
            "reason": reason,
            "samples": len(history),
        }
    except Exception as exc:  # 路网异常时不能挡住骑手
        return _straight_plan(start, end, straight, stage, target,
                              f"路网规划失败（{str(exc)[:40]}），已按直线距离估算",
                              len(history))


def history_list(limit=10):
    rows = db.query_all(
        "SELECT id, task_id, district, distance_m, duration_s, created_at, points "
        "FROM route_history ORDER BY id DESC LIMIT ?", (limit,))
    for r in rows:
        r["points"] = json.loads(r["points"])
    return rows
