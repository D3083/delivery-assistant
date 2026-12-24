"""地理计算：球面距离、道路距离估算、预计到达时间。"""
import math

import config

EARTH_R = 6371000.0


def haversine(lat1, lng1, lat2, lng2):
    """两点球面距离，单位米。"""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_R * math.asin(math.sqrt(a))


def road_distance(lat1, lng1, lat2, lng2):
    """直线距离乘以道路绕行系数，作为市区骑行距离估算。"""
    return haversine(lat1, lng1, lat2, lng2) * config.ROAD_FACTOR


def eta_seconds(distance_m):
    return int(round(distance_m / config.AVG_SPEED_MPS))


def polyline_distance(points):
    """轨迹点串联距离（米）。"""
    total = 0.0
    for i in range(1, len(points)):
        total += haversine(points[i - 1]["lat"], points[i - 1]["lng"],
                           points[i]["lat"], points[i]["lng"])
    return total


def interpolate(p1, p2, steps):
    """在两点间线性插值，生成 steps 个中间点（用于无历史路线时的直线参考）。"""
    pts = []
    for i in range(steps + 1):
        t = i / steps
        pts.append({
            "lat": round(p1["lat"] + (p2["lat"] - p1["lat"]) * t, 6),
            "lng": round(p1["lng"] + (p2["lng"] - p1["lng"]) * t, 6),
        })
    return pts


def bbox(points):
    lats = [p["lat"] for p in points]
    lngs = [p["lng"] for p in points]
    return {"min_lat": min(lats), "max_lat": max(lats),
            "min_lng": min(lngs), "max_lng": max(lngs)}
