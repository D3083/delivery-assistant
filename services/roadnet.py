"""路网与实时路况：按路口建图，沿道路拓扑规划路线，按时段拥堵计算通行时间。

思路（贴近高德导航的工作方式，但不依赖外部地图服务）：
1. 用纵横交错的主次干道构建路口图，每条边带道路名、等级、限速；
2. 路况按「5 分钟时间片 + 早高峰/晚高峰系数 + 道路等级」生成，
   分为畅通 / 缓行 / 拥堵 / 严重拥堵四级，并折算成实际通行速度；
3. 规划用 A* 找最优路径，可切换「最快路线」与「少拥堵路线」两种策略；
4. 按道路名分组生成转向指引（直行/左转/右转/到达），并统计红绿灯等待时间。
"""
import hashlib
import math
from datetime import datetime

import geo

# 东西向道路：(名称, 纬度, 等级) 等级 1=主干道 2=次干道
LAT_ROADS = [
    ("滨海大道", 22.5000, 1),
    ("白石路", 22.5170, 2),
    ("深南大道", 22.5408, 1),
    ("红荔路", 22.5470, 2),
    ("北环大道", 22.5610, 1),
]

# 南北向道路
LNG_ROADS = [
    ("宝安大道", 113.8830, 1),
    ("南海大道", 113.9260, 1),
    ("科苑南路", 113.9410, 2),
    ("沙河西路", 113.9550, 1),
    ("侨城东路", 113.9800, 2),
    ("益田路", 114.0550, 1),
    ("红岭中路", 114.1030, 2),
    ("文锦北路", 114.1300, 2),
]

LEVEL_NAMES = ["畅通", "缓行", "拥堵", "严重拥堵"]
# 各等级对应的速度折减系数
LEVEL_FACTOR = [1.0, 0.7, 0.45, 0.26]
# 道路等级基础速度（km/h）
CLASS_SPEED = {1: 24.0, 2: 18.0}
LEVEL_COLOR = ["#12b886", "#f5a623", "#f03e3e", "#8f1d1d"]
# 演示路网覆盖半径（米）：真实定位超出该范围时不再强行贴到路网
COVERAGE_M = 25000


def _hash(text):
    return int(hashlib.md5(text.encode('utf-8')).hexdigest()[:8], 16)


def _peak_factor(moment):
    hour = moment.hour + moment.minute / 60.0
    if 7 <= hour < 9.5 or 16.5 <= hour < 19.5:
        return 1.55
    if 11.5 <= hour < 13.5:
        return 1.18
    if 0 <= hour < 6:
        return 0.55
    return 0.9


def traffic_level(edge_key, road_class, moment=None):
    """按时间片生成路况等级：同一 5 分钟内稳定，跨片平滑变化。"""
    moment = moment or datetime.now()
    bucket = int(moment.timestamp() // 300)
    base = _hash(f"{edge_key}|{bucket}") % 1000 / 1000.0
    score = base * _peak_factor(moment) * (1.12 if road_class == 1 else 1.0)
    if score < 0.52:
        return 0
    if score < 0.78:
        return 1
    if score < 0.94:
        return 2
    return 3


def _signal_wait(node_key, moment=None):
    """主干道交叉口视为有红绿灯，按周期等待 0~45 秒。"""
    moment = moment or datetime.now()
    bucket = int(moment.timestamp() // 60)
    return _hash(f"signal|{node_key}|{bucket}") % 46


def _node(i, j):
    return {"i": i, "j": j, "lat": LAT_ROADS[i][1], "lng": LNG_ROADS[j][1],
            "key": f"{i}-{j}"}


def _edge(a, b, road, road_class):
    length = geo.haversine(a["lat"], a["lng"], b["lat"], b["lng"])
    key = f"{a['key']}>{b['key']}"
    level = traffic_level(key, road_class)
    speed = CLASS_SPEED[road_class] * LEVEL_FACTOR[level] / 3.6
    return {"from": a, "to": b, "road": road, "class": road_class, "level": level,
            "length": length, "time": length / max(speed, 0.4), "key": key}


def build_graph(moment=None):
    """构建路口图：邻接表 + 边信息。每次调用按当前时刻刷新路况。"""
    moment = moment or datetime.now()
    nodes = {}
    for i in range(len(LAT_ROADS)):
        for j in range(len(LNG_ROADS)):
            n = _node(i, j)
            nodes[n["key"]] = n

    adj = {k: [] for k in nodes}
    edges = []

    def add(a, b, road, road_class):
        e = _edge(a, b, road, road_class)
        r = _edge(b, a, road, road_class)
        edges.extend([e, r])
        adj[a["key"]].append(e)
        adj[b["key"]].append(r)

    for i, (road, _, road_class) in enumerate(LAT_ROADS):
        for j in range(len(LNG_ROADS) - 1):
            add(nodes[f"{i}-{j}"], nodes[f"{i}-{j + 1}"], road, road_class)
    for j, (road, _, road_class) in enumerate(LNG_ROADS):
        for i in range(len(LAT_ROADS) - 1):
            add(nodes[f"{i}-{j}"], nodes[f"{i + 1}-{j}"], road, road_class)
    return nodes, adj, edges


def _nearest_node(nodes, point):
    return min(nodes.values(),
               key=lambda n: geo.haversine(point["lat"], point["lng"], n["lat"], n["lng"]))


def coverage_gap(point):
    """坐标到演示路网最近路口的直线距离（米），用于判断是否超出覆盖范围。"""
    nodes, _, _ = build_graph()
    nearest = _nearest_node(nodes, point)
    return geo.haversine(point["lat"], point["lng"], nearest["lat"], nearest["lng"])


def _bearing(a, b):
    lat1, lat2 = math.radians(a["lat"]), math.radians(b["lat"])
    dlng = math.radians(b["lng"] - a["lng"])
    x = math.sin(dlng) * math.cos(lat2)
    y = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlng)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def _turn_of(prev_bearing, next_bearing):
    delta = (next_bearing - prev_bearing + 540) % 360 - 180
    if abs(delta) < 28:
        return "straight", "直行"
    if delta >= 28:
        return ("right" if delta < 150 else "sharp_right",
                "右转" if delta < 150 else "向右前方行驶")
    return ("left" if delta > -150 else "sharp_left",
            "左转" if delta > -150 else "向左前方行驶")


def _astar(nodes, adj, start_key, goal_key, strategy="fastest"):
    import heapq

    def weight(edge):
        if strategy == "avoid":
            return edge["time"] * (1 + 2.2 * edge["level"])
        return edge["time"]

    goal = nodes[goal_key]
    h0 = geo.haversine(nodes[start_key]["lat"], nodes[start_key]["lng"],
                       goal["lat"], goal["lng"]) / (24.0 / 3.6) * 0.85
    open_heap = [(h0, 0.0, start_key)]
    best = {start_key: 0.0}
    came = {}
    done = set()
    while open_heap:
        _, cost, key = heapq.heappop(open_heap)
        if key in done:
            continue
        done.add(key)
        if key == goal_key:
            break
        for edge in adj[key]:
            nxt = edge["to"]["key"]
            new_cost = cost + weight(edge)
            if new_cost < best.get(nxt, float("inf")) - 1e-9:
                best[nxt] = new_cost
                came[nxt] = (key, edge)
                h = geo.haversine(edge["to"]["lat"], edge["to"]["lng"],
                                  goal["lat"], goal["lng"]) / (24.0 / 3.6) * 0.85
                heapq.heappush(open_heap, (new_cost + h, new_cost, nxt))
    if goal_key not in came:
        return None
    path, cur = [], goal_key
    while cur != start_key:
        prev, edge = came[cur]
        path.append(edge)
        cur = prev
    path.reverse()
    return path


def _steps_of(path, start, end):
    """按道路名把连续路段合并成导航步骤，并计算转向动作。"""
    groups = []
    for edge in path:
        if groups and groups[-1]["road"] == edge["road"]:
            groups[-1]["edges"].append(edge)
        else:
            groups.append({"road": edge["road"], "edges": [edge]})

    steps, signal_total = [], 0
    prev_bearing = _bearing(start, {"lat": path[0]["from"]["lat"], "lng": path[0]["from"]["lng"]}) \
        if geo.haversine(start["lat"], start["lng"], path[0]["from"]["lat"],
                         path[0]["from"]["lng"]) > 3 else None

    for idx, group in enumerate(groups):
        edges = group["edges"]
        first, last = edges[0], edges[-1]
        bearing = _bearing(first["from"], first["to"])
        if prev_bearing is None:
            action, text = "straight", f"从起点出发，驶入{group['road']}"
            icon = "↑"
        elif group["road"] == "接驳路段" and idx == len(groups) - 1:
            action, text = "straight", "驶入收货点所在路段"
            icon = "↑"
        else:
            action, phrase = _turn_of(prev_bearing, bearing)
            text = f"{phrase}进入{group['road']}"
            icon = {"straight": "↑", "left": "↰", "right": "↱",
                    "sharp_left": "⤺", "sharp_right": "⤻"}[action]
        prev_bearing = _bearing(last["from"], last["to"])

        distance = sum(e["length"] for e in edges)
        duration = sum(e["time"] for e in edges)
        signals = 0
        for i in range(len(edges) - 1):
            node = edges[i]["to"]
            if LAT_ROADS[node["i"]][2] == 1 and LNG_ROADS[node["j"]][2] == 1:
                signals += 1
                duration += _signal_wait(node["key"])
        signal_total += signals
        steps.append({
            "index": idx, "icon": icon, "action": action, "road": group["road"],
            "text": text, "distance_m": int(round(distance)),
            "duration_s": int(round(duration)), "signals": signals,
            "level": max(e["level"] for e in edges),
        })

    steps.append({"index": len(steps), "icon": "🏁", "action": "arrive",
                  "road": "", "text": "到达客户收货点", "distance_m": 0,
                  "duration_s": 0, "signals": 0, "level": 0})
    return steps, signal_total


def _summary(path):
    counts = [0, 0, 0, 0]
    lengths = [0.0, 0.0, 0.0, 0.0]
    for edge in path:
        counts[edge["level"]] += 1
        lengths[edge["level"]] += edge["length"]
    total_len = sum(lengths) or 1.0
    return {
        "levels": counts,
        "names": LEVEL_NAMES,
        "colors": LEVEL_COLOR,
        "lengths": [int(round(v)) for v in lengths],
        "ratio": [round(v / total_len, 3) for v in lengths],
    }


def _attach_virtual(nodes, adj, point, tag, nearest=4):
    """把起点/终点接驳到最近的若干路口，避免只能从路口出发造成绕远。"""
    vkey = f"@{tag}"
    nodes[vkey] = {"key": vkey, "lat": point["lat"], "lng": point["lng"],
                   "i": None, "j": None}
    adj[vkey] = []
    ranked = sorted(nodes.values(),
                    key=lambda n: geo.haversine(point["lat"], point["lng"],
                                                n["lat"], n["lng"]))[:nearest]
    for node in ranked:
        if node["key"] == vkey:
            continue
        length = geo.haversine(point["lat"], point["lng"], node["lat"], node["lng"])
        for a, b in ((nodes[vkey], node), (node, nodes[vkey])):
            edge = {"from": a, "to": b, "road": "接驳路段", "class": 2, "level": 0,
                    "length": length, "time": length / (14.0 / 3.6),
                    "key": f"{a['key']}>{b['key']}"}
            adj[a["key"]].append(edge)
    return vkey


def plan(start, end, strategy="fastest", moment=None):
    """规划一条路线，返回坐标点、距离、耗时、导航步骤与路况构成。"""
    moment = moment or datetime.now()
    nodes, adj, _ = build_graph(moment)
    s_node = _nearest_node(nodes, start)
    e_node = _nearest_node(nodes, end)
    straight = geo.haversine(start["lat"], start["lng"], end["lat"], end["lng"])
    if straight < 120:
        # 起终点非常近，直接给出短距离指引
        dist = int(round(straight))
        road = LAT_ROADS[s_node["i"]][0]
        steps = [{"index": 0, "icon": "↑", "action": "straight", "road": road,
                  "text": f"沿{road}直行至收货点", "distance_m": dist,
                  "duration_s": max(30, int(dist / 4.2)), "signals": 0, "level": 0},
                 {"index": 1, "icon": "🏁", "action": "arrive", "road": "",
                  "text": "到达客户收货点", "distance_m": 0, "duration_s": 0,
                  "signals": 0, "level": 0}]
        return {"points": [start, end], "distance_m": dist,
                "duration_s": max(30, int(dist / 4.2)), "steps": steps, "signals": 0,
                "summary": _summary([]), "segments": [], "strategy": strategy,
                "snapped": [s_node["key"], e_node["key"]]}

    s_key = _attach_virtual(nodes, adj, start, "S")
    e_key = _attach_virtual(nodes, adj, end, "E")
    path = _astar(nodes, adj, s_key, e_key, strategy)
    if not path:
        raise ValueError("路网无法连通起终点")

    points = [start] + [{"lat": e["from"]["lat"], "lng": e["from"]["lng"]} for e in path]
    points.append({"lat": path[-1]["to"]["lat"], "lng": path[-1]["to"]["lng"]})
    points.append(end)

    # 去掉重复点
    dedup = []
    for p in points:
        if not dedup or abs(dedup[-1]["lat"] - p["lat"]) > 1e-7 or \
                abs(dedup[-1]["lng"] - p["lng"]) > 1e-7:
            dedup.append({"lat": round(p["lat"], 6), "lng": round(p["lng"], 6)})

    steps, signals = _steps_of(path, start, end)
    distance = sum(e["length"] for e in path)
    duration = sum(e["time"] for e in path)
    for i in range(len(path) - 1):
        node = path[i]["to"]
        if node.get("i") is not None and node.get("j") is not None and \
                LAT_ROADS[node["i"]][2] == 1 and LNG_ROADS[node["j"]][2] == 1:
            duration += _signal_wait(node["key"])

    segments = [{"road": e["road"], "level": e["level"],
                 "points": [{"lat": e["from"]["lat"], "lng": e["from"]["lng"]},
                            {"lat": e["to"]["lat"], "lng": e["to"]["lng"]}]} for e in path]

    return {
        "points": dedup,
        "distance_m": int(round(distance)),
        "duration_s": int(round(duration)),
        "steps": steps,
        "signals": signals,
        "summary": _summary(path),
        "segments": segments,
        "strategy": strategy,
        "snapped": [s_node["key"], e_node["key"]],
    }


def alternatives(start, end, moment=None):
    """同时给出最快路线与少拥堵路线，供前端切换。"""
    moment = moment or datetime.now()
    out = []
    for strategy, label in (("fastest", "最快路线"), ("avoid", "少拥堵路线")):
        try:
            r = plan(start, end, strategy, moment)
            congested = sum(r["summary"]["lengths"][2:])
            out.append({"strategy": strategy, "label": label,
                        "distance_m": r["distance_m"], "duration_s": r["duration_s"],
                        "congested_m": congested, "signals": r["signals"]})
        except ValueError:
            continue
    return out


def snapshot(moment=None):
    """返回全路网路况快照，用于地图底图着色。"""
    moment = moment or datetime.now()
    _, _, edges = build_graph(moment)
    roads, counts = [], [0, 0, 0, 0]
    seen = set()
    for e in edges:
        pair = tuple(sorted([e["from"]["key"], e["to"]["key"]]))
        if pair in seen:
            continue
        seen.add(pair)
        counts[e["level"]] += 1
        roads.append({
            "road": e["road"], "class": e["class"], "level": e["level"],
            "points": [{"lat": e["from"]["lat"], "lng": e["from"]["lng"]},
                       {"lat": e["to"]["lat"], "lng": e["to"]["lng"]}],
        })
    total = sum(counts) or 1
    return {
        "roads": roads,
        "levels": counts,
        "names": LEVEL_NAMES,
        "colors": LEVEL_COLOR,
        "clear_ratio": round(counts[0] / total, 3),
        "updated": moment.strftime("%H:%M"),
        "refresh_s": 300,
    }
