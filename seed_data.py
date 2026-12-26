"""初始化演示数据：深圳同城配送场景。

首次启动时自动生成骑手、客户、配送任务与历史轨迹，后续启动不重复写入。
"""
import json
import random
from datetime import datetime, timedelta

import database as db
import geo

SEED = 20261225
DEPOT = {"lat": 22.540600, "lng": 113.934800, "name": "南山科技园配送站"}

DISTRICTS = [
    ("南山区", 22.533300, 113.930000, ["科苑南路", "后海大道", "沙河西路", "白石路", "深南大道"]),
    ("福田区", 22.541000, 114.048000, ["福华路", "益田路", "红荔路", "深南大道"]),
    ("罗湖区", 22.548000, 114.125000, ["深南大道", "文锦北路", "红岭中路", "东门中路"]),
    ("宝安区", 22.553500, 113.883000, ["宝安大道", "新湖路", "创业一路"]),
    ("龙华区", 22.656000, 114.030000, ["龙华大道", "民治大道", "梅龙路"]),
    ("龙岗区", 22.720000, 114.130000, ["龙岗大道", "布吉路", "吉华路"]),
]

# 订单分布：南山区（配送站所在区）最密集，其余区少量，贴近真实同城配送半径
DISTRICT_WEIGHTS = [10, 6, 3, 1, 2, 2]

CUSTOMER_NAMES = [
    "张伟", "李娜", "王芳", "刘洋", "陈静", "杨帆",
    "赵磊", "周敏", "吴强", "徐婷", "孙悦", "马超",
    "朱琳", "胡军", "郭静", "林涛", "何平", "高雅",
    "罗成", "梁静", "宋佳", "唐磊", "许飞", "邓超",
]

STREETS = ["深南大道", "滨海大道", "后海大道", "科苑南路", "沙河西路",
           "白石路", "南海大道", "福华路", "益田路", "红荔路"]
RIDERS = [
    ("陈志强", "13800000001", "电动车 · 粤B·D12345"),
    ("李伟", "13800000002", "电动车 · 粤B·D23456"),
    ("王海", "13800000003", "摩托车 · 粤B·D34567"),
    ("刘敏", "13800000004", "电动车 · 粤B·D45678"),
]

# 管理员账号：仅该角色可进入运营模块
ADMIN = ("运营管理员", "13900000000", "admin")

STATUS_PLAN = (["pending"] * 12 + ["accepted"] * 3 + ["picking"] * 2 +
               ["delivering"] * 2 + ["done"] * 5)


def _jitter(lat, lng, radius=0.012):
    return (round(lat + random.uniform(-radius, radius), 6),
            round(lng + random.uniform(-radius, radius), 6))


def _build_track(start, end, curve=0.0018, steps=14):
    """生成带轻微弯折的轨迹，模拟真实骑行路线。"""
    points = []
    dx = end["lat"] - start["lat"]
    dy = end["lng"] - start["lng"]
    # 垂直方向偏移，制造弯折
    nx, ny = -dy, dx
    norm = (nx ** 2 + ny ** 2) ** 0.5 or 1
    nx, ny = nx / norm, ny / norm
    for i in range(steps + 1):
        t = i / steps
        bend = curve * (1 - abs(2 * t - 1))
        points.append({
            "lat": round(start["lat"] + dx * t + nx * bend, 6),
            "lng": round(start["lng"] + dy * t + ny * bend, 6),
        })
    return points


def is_seeded():
    row = db.query_one("SELECT COUNT(*) AS c FROM riders")
    return bool(row and row["c"] > 0)


def ensure_admin():
    """保证管理员账号存在：老库升级后也能直接登录运营模块。"""
    name, phone, _ = ADMIN
    db.execute(
        "INSERT OR IGNORE INTO riders(name, phone, password, vehicle, role, status) "
        "VALUES (?,?,?,?,?,?)",
        (name, phone, "123456", "运营中心", "admin", "online"),
    )
    db.execute("UPDATE riders SET role = 'admin' WHERE phone = ?", (phone,))


SHOPS = [
    ("嘻来碗麻辣烫（科技园店）", "南山区", 22.540000, 113.935400),
    ("钱大妈生鲜（后海店）", "南山区", 22.518600, 113.940100),
    ("美宜佳便利店（福田店）", "福田区", 22.541200, 114.054300),
    ("百果园（车公庙店）", "福田区", 22.535000, 114.029800),
    ("华润万家（罗湖店）", "罗湖区", 22.548200, 114.130200),
    ("麦当劳（宝安中心店）", "宝安区", 22.553200, 113.883500),
    ("瑞幸咖啡（龙华店）", "龙华区", 22.655800, 114.029600),
]

# 每个任务一份商品明细：(商品名, 数量, 单价/元)，实付金额按明细合计
GOODS = [
    {"name": "麻辣烫套餐", "shop": 0,
     "items": [("惠来章卷", 1, 4.02), ("波波肠", 1, 4.02),
               ("肥牛卷", 1, 3.31), ("小酥肉", 1, 8.36)]},
    {"name": "鲜切水果拼盘", "shop": 3,
     "items": [("麒麟西瓜 500g", 1, 9.90), ("阳光玫瑰 300g", 1, 16.80)]},
    {"name": "奶茶两杯", "shop": 2,
     "items": [("珍珠奶茶 大杯", 2, 9.50)]},
    {"name": "生鲜蔬菜", "shop": 1,
     "items": [("本地菜心 400g", 1, 5.80), ("土鸡蛋 10 枚", 1, 9.90)]},
    {"name": "便利店日用品", "shop": 2,
     "items": [("抽纸 3 包", 1, 12.50), ("矿泉水 550ml", 2, 2.00)]},
    {"name": "咖啡两杯", "shop": 6,
     "items": [("生椰拿铁 中杯", 2, 13.90)]},
    {"name": "家庭套餐", "shop": 5,
     "items": [("麦辣鸡腿堡", 2, 19.50), ("薯条 大份", 1, 11.00),
               ("可乐 中杯", 2, 8.50)]},
    {"name": "超市日用补给", "shop": 4,
     "items": [("洗衣液 2kg", 1, 29.90), ("卷纸 10 卷", 1, 19.90)]},
    {"name": "水果礼盒", "shop": 3,
     "items": [("智利车厘子 1kg", 1, 49.90), ("赣南脐橙 2kg", 1, 19.90)]},
    {"name": "早餐组合", "shop": 2,
     "items": [("鲜肉包", 2, 3.50), ("豆浆 400ml", 1, 4.00)]},
]


def _streets_of(district):
    for name, _, _, streets in DISTRICTS:
        if name == district:
            return streets
    return STREETS


def backfill_shops():
    """为任务补取货商家信息（名称/地址/坐标），幂等。"""
    rows = db.query_all("SELECT id, customer_id FROM tasks WHERE shop_name IS NULL")
    for row in rows:
        cust = db.query_one("SELECT district FROM customers WHERE id = ?",
                            (row["customer_id"],))
        district = (cust or {}).get("district") or "南山区"
        pool = [s for s in SHOPS if s[1] == district] or SHOPS
        name, shop_district, slat, slng = pool[row["id"] % len(pool)]
        street = _streets_of(shop_district)[row["id"] % len(_streets_of(shop_district))]
        addr = f"{row['id'] * 7 % 200 + 1}号 {street}，{shop_district}，深圳市"
        db.execute(
            "UPDATE tasks SET shop_name = ?, shop_addr = ?, shop_lat = ?, shop_lng = ? "
            "WHERE id = ?", (name, addr, slat, slng, row["id"]))


def ensure_city():
    """确保演示数据是深圳本地数据：检测到旧城市数据时整体重建一次。"""
    row = db.query_one("SELECT order_no FROM tasks ORDER BY id LIMIT 1")
    if row and str(row["order_no"]).startswith("SZ"):
        return False
    seed(force=True)
    return True


def seed(force=False):
    if is_seeded() and not force:
        return False

    random.seed(SEED)
    now = datetime.now()

    if force:
        for table in ("locations", "route_history", "tasks", "customers", "riders",
                      "products", "ops_alerts", "crawl_runs", "client_logs"):
            db.execute(f"DELETE FROM {table}")
        # 重置自增序列，保证重复初始化时主键从 1 开始
        db.execute("DELETE FROM sqlite_sequence")

    # 骑手
    for name, phone, vehicle in RIDERS:
        db.execute(
            "INSERT OR IGNORE INTO riders(name, phone, password, vehicle, role, status) "
            "VALUES (?,?,?,?,?,?)",
            (name, phone, "123456", vehicle, "rider", "online"),
        )
    ensure_admin()

    # 客户
    info = {d[0]: d for d in DISTRICTS}
    district_pool = []
    for (name, _, _, _), weight in zip(DISTRICTS, DISTRICT_WEIGHTS):
        district_pool.extend([name] * weight)

    cust_rows = []
    for i, cn in enumerate(CUSTOMER_NAMES):
        district = district_pool[i % len(district_pool)]
        _, dlat, dlng, streets = info[district]
        lat, lng = _jitter(dlat, dlng)
        addr = f"{random.randint(1, 220)}号 {random.choice(streets)}，{district}，深圳市"
        phone = f"1{random.choice('3589')}{random.randint(100000000, 999999999)}"
        cid = db.execute(
            "INSERT INTO customers(name, phone, address, district, lat, lng) VALUES (?,?,?,?,?,?)",
            (cn, phone, addr, district, lat, lng),
        )
        cust_rows.append((cid, district, lat, lng))

    # 任务
    for idx, status in enumerate(STATUS_PLAN):
        cid, district, clat, clng = cust_rows[idx % len(cust_rows)]
        # 待接单是公共单池（不绑定骑手），其余订单按四位骑手轮流分配
        rider_id = None if status == "pending" else idx % len(RIDERS) + 1
        # 优先取客户所在区的商家，让取货段也控制在几公里内
        candidates = [g for g in GOODS if SHOPS[g["shop"]][1] == district] or \
                     [g for g in GOODS if SHOPS[g["shop"]][1] in ("南山区", "福田区")] or GOODS
        goods = candidates[idx % len(candidates)]
        shop_name, shop_district, shop_lat, shop_lng = SHOPS[goods["shop"]]
        shop_addr = (f"{random.randint(1, 180)}号 {random.choice(info[shop_district][3])}，"
                     f"{shop_district}，深圳市")
        items = [{"name": n, "qty": q, "price": p} for n, q, p in goods["items"]]
        pay_total = round(sum(q * p for _, q, p in goods["items"]), 2)

        if status == "done":
            created = now - timedelta(hours=random.randint(2, 26))
            deadline = created + timedelta(hours=random.choice([2, 3, 4]))
        else:
            created = now - timedelta(minutes=random.randint(8, 120))
            # 待接单的新订单都留有余量；超时样本放在已接单/配送中的订单里
            if status == "pending":
                deadline = now + timedelta(minutes=random.choice([40, 65, 95, 140, 190, 240]))
            else:
                deadline = now + timedelta(minutes=random.choice([-75, -25, 40, 65, 95]))
        order_no = f"SZ{created.strftime('%Y%m%d')}{idx + 1:04d}"
        accepted_at = delivered_at = None
        if status != "pending":
            accepted_at = (created + timedelta(minutes=random.randint(3, 20))).strftime("%Y-%m-%d %H:%M:%S")
        if status == "done":
            delivered_at = (created + timedelta(minutes=random.randint(35, 150))).strftime("%Y-%m-%d %H:%M:%S")

        task_id = db.execute(
            "INSERT INTO tasks(order_no, customer_id, rider_id, status, goods, weight_kg, "
            "cod_vnd, fee_vnd, note, created_at, deadline, accepted_at, delivered_at, "
            "shop_name, shop_addr, shop_lat, shop_lng, items) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (order_no, cid, rider_id, status, goods["name"],
             round(random.uniform(0.4, 6.5), 1), pay_total,
             random.choice([4.5, 5.0, 5.5, 6.0, 7.0, 8.0]),
             "请电话联系，小区门禁需登记" if idx % 5 == 0 else "",
             created.strftime("%Y-%m-%d %H:%M:%S"), deadline.strftime("%Y-%m-%d %H:%M:%S"),
             accepted_at, delivered_at, shop_name, shop_addr, shop_lat, shop_lng,
             json.dumps(items, ensure_ascii=False)),
        )

        # 已完成任务补一份历史轨迹，供后续路线推荐使用
        if status == "done":
            end = {"lat": clat, "lng": clng}
            pts = _build_track(DEPOT, end)
            dist = int(geo.road_distance(DEPOT["lat"], DEPOT["lng"], clat, clng))
            dur = int(dist / 4.2)
            db.execute(
                "INSERT INTO route_history(task_id, rider_id, district, points, distance_m, "
                "duration_s, created_at) VALUES (?,?,?,?,?,?,?)",
                (task_id, rider_id, district, json.dumps(pts, ensure_ascii=False), dist, dur,
                 delivered_at or created.strftime("%Y-%m-%d %H:%M:%S")),
            )

    return True


if __name__ == "__main__":
    db.init_db()
    print("seeded:", seed(force=True))
