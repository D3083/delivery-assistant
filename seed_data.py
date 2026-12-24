"""初始化演示数据：越南胡志明市配送场景。

首次启动时自动生成骑手、客户、配送任务与历史轨迹，后续启动不重复写入。
"""
import json
import random
from datetime import datetime, timedelta

import database as db
import geo

SEED = 20261223
DEPOT = {"lat": 10.779800, "lng": 106.699000, "name": "Quận 1 配送站"}

DISTRICTS = [
    ("Quận 1", 10.7769, 106.7009),
    ("Quận 3", 10.7798, 106.6900),
    ("Quận 5", 10.7540, 106.6660),
    ("Quận 7", 10.7340, 106.7210),
    ("Bình Thạnh", 10.8030, 106.7100),
    ("Phú Nhuận", 10.7990, 106.6800),
]

CUSTOMER_NAMES = [
    ("阮氏梅", "Nguyễn Thị Mai"), ("陈文海", "Trần Văn Hải"), ("黎光中", "Lê Quang Trung"),
    ("黄氏兰", "Huỳnh Thị Lan"), ("吴明俊", "Ngô Minh Tuấn"), ("范氏秋", "Phạm Thị Thu"),
    ("武德胜", "Vũ Đức Thắng"), ("邓氏花", "Đặng Thị Hoa"), ("阮文平", "Nguyễn Văn Bình"),
    ("黎氏香", "Lê Thị Hương"), ("陈明科", "Trần Minh Khoa"), ("黄文南", "Huỳnh Văn Nam"),
    ("阮氏玉", "Nguyễn Thị Ngọc"), ("范文雄", "Phạm Văn Hùng"), ("吴氏秋", "Ngô Thị Thu"),
    ("武文立", "Vũ Văn Lập"), ("邓明德", "Đặng Minh Đức"), ("黎文泰", "Lê Văn Thái"),
    ("阮氏雪", "Nguyễn Thị Tuyết"), ("陈文强", "Trần Văn Cường"), ("黄明勇", "Huỳnh Minh Dũng"),
    ("范氏梅", "Phạm Thị Mai"), ("吴文松", "Ngô Văn Tùng"), ("黎德英", "Lê Đức Anh"),
]

STREETS = ["Nguyễn Huệ", "Lê Lợi", "Hai Bà Trưng", "Võ Văn Tần", "Nguyễn Trãi",
           "Trần Hưng Đạo", "Pasteur", "Điện Biên Phủ", "Cách Mạng Tháng 8", "Nguyễn Thị Minh Khai"]

GOODS = ["越南腰果礼盒 500g", "G7 速溶咖啡 30 条", "西贡啤酒 6 罐装", "榴莲饼 2 盒",
         "鱼露 500ml", "越南米粉 5 包装", "手机壳（跨境仓发）", "蓝牙耳机", "防晒喷雾",
         "儿童凉鞋", "手工藤编包", "电动牙刷"]

RIDERS = [
    ("阮文安", "13800000001", "电动车 · 49K1-12345"),
    ("陈氏梅", "13800000002", "电动车 · 49K1-23456"),
    ("黎光中", "13800000003", "摩托车 · 49K1-34567"),
    ("黄氏兰", "13800000004", "电动车 · 49K1-45678"),
]

STATUS_PLAN = (["pending"] * 12 + ["accepted"] * 4 + ["picking"] * 3 +
               ["delivering"] * 5 + ["done"] * 6)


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
            "INSERT OR IGNORE INTO riders(name, phone, password, vehicle, status) "
            "VALUES (?,?,?,?,?)",
            (name, phone, "123456", vehicle, "online"),
        )

    # 客户
    cust_rows = []
    for i, (cn, vn) in enumerate(CUSTOMER_NAMES):
        district, dlat, dlng = DISTRICTS[i % len(DISTRICTS)]
        lat, lng = _jitter(dlat, dlng)
        addr = f"{random.randint(1, 220)} {random.choice(STREETS)}, {district}, TP.HCM"
        cid = db.execute(
            "INSERT INTO customers(name, phone, address, district, lat, lng) VALUES (?,?,?,?,?,?)",
            (f"{cn}（{vn}）", f"09{random.randint(10000000, 99999999)}", addr, district, lat, lng),
        )
        cust_rows.append((cid, district, lat, lng))

    # 任务
    for idx, status in enumerate(STATUS_PLAN):
        cid, district, clat, clng = cust_rows[idx % len(cust_rows)]
        rider_id = 1 if idx % 3 else random.randint(1, len(RIDERS))
        if status == "done":
            created = now - timedelta(hours=random.randint(2, 26))
            deadline = created + timedelta(hours=random.choice([2, 3, 4]))
        else:
            created = now - timedelta(minutes=random.randint(8, 120))
            # 大部分订单还有余量，少量故意超时用于演示履约预警
            deadline = now + timedelta(minutes=random.choice([-75, -25, 40, 65, 95, 140, 190, 240]))
        order_no = f"VN{created.strftime('%Y%m%d')}{idx + 1:04d}"
        cod = random.choice([0, 0, 129000, 259000, 399000, 899000])
        accepted_at = delivered_at = None
        if status != "pending":
            accepted_at = (created + timedelta(minutes=random.randint(3, 20))).strftime("%Y-%m-%d %H:%M:%S")
        if status == "done":
            delivered_at = (created + timedelta(minutes=random.randint(35, 150))).strftime("%Y-%m-%d %H:%M:%S")

        task_id = db.execute(
            "INSERT INTO tasks(order_no, customer_id, rider_id, status, goods, weight_kg, "
            "cod_vnd, fee_vnd, note, created_at, deadline, accepted_at, delivered_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (order_no, cid, rider_id, status, random.choice(GOODS),
             round(random.uniform(0.4, 6.5), 1), cod, random.choice([18000, 22000, 26000, 32000]),
             "请电话联系，小区门禁需登记" if idx % 5 == 0 else "",
             created.strftime("%Y-%m-%d %H:%M:%S"), deadline.strftime("%Y-%m-%d %H:%M:%S"),
             accepted_at, delivered_at),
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
