"""接口与爬虫单元测试。

运行：python -m unittest discover -s tests -v
使用独立的临时数据库，不影响演示数据。
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import config

config.DB_PATH = os.path.join(tempfile.mkdtemp(prefix="delivery_test_"), "test.db")

import database as db  # noqa: E402
import seed_data  # noqa: E402
from app import app  # noqa: E402
from crawler import ai_extract, pipeline  # noqa: E402
from crawler.spider import ShopSpider, local_file_base  # noqa: E402

db.init_db()
seed_data.seed(force=True)


class BaseCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.test_client()
        resp = cls.client.post("/api/v1/auth/login",
                               json={"phone": "13800000001", "password": "123456"})
        cls.token = resp.get_json()["data"]["token"]
        cls.h = {"Authorization": f"Bearer {cls.token}"}
        # 管理员账号：运营模块相关接口需要该角色
        adm = cls.client.post("/api/v1/auth/login",
                              json={"phone": "13900000000", "password": "123456"})
        cls.admin_token = adm.get_json()["data"]["token"]
        cls.admin_h = {"Authorization": f"Bearer {cls.admin_token}"}

    @classmethod
    def admin_headers(cls):
        """重新登录管理员：登录会刷新 token，避免用例之间互相失效。"""
        resp = cls.client.post("/api/v1/auth/login",
                               json={"phone": "13900000000", "password": "123456"})
        cls.admin_token = resp.get_json()["data"]["token"]
        cls.admin_h = {"Authorization": f"Bearer {cls.admin_token}"}
        return cls.admin_h

    def tearDown(self):
        pass


class AuthTest(BaseCase):
    def test_health(self):
        r = self.client.get("/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["code"], 0)

    def test_login_success(self):
        r = self.client.post("/api/v1/auth/login",
                             json={"phone": "13800000002", "password": "123456"})
        body = r.get_json()
        self.assertEqual(body["code"], 0)
        self.assertTrue(body["data"]["token"])
        self.assertEqual(body["data"]["rider"]["phone"], "13800000002")

    def test_login_wrong_password(self):
        r = self.client.post("/api/v1/auth/login",
                             json={"phone": "13800000001", "password": "bad"})
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.get_json()["code"], 401)

    def test_login_missing_field(self):
        r = self.client.post("/api/v1/auth/login", json={"phone": ""})
        self.assertEqual(r.status_code, 400)

    def test_requires_token(self):
        r = self.client.get("/api/v1/tasks")
        self.assertEqual(r.status_code, 401)

    def test_me(self):
        r = self.client.get("/api/v1/auth/me", headers=self.h)
        self.assertEqual(r.get_json()["data"]["phone"], "13800000001")


class TaskTest(BaseCase):
    def _pending_task(self):
        rows = db.query_all("SELECT * FROM tasks WHERE status = 'pending' ORDER BY id")
        return rows[-1]

    def test_list_tasks(self):
        r = self.client.get("/api/v1/tasks", headers=self.h)
        data = r.get_json()["data"]
        self.assertGreater(data["total"], 0)
        first = data["list"][0]
        for key in ("order_no", "status_text", "distance_m", "eta_min", "customer_name"):
            self.assertIn(key, first)

    def test_filter_tasks(self):
        r = self.client.get("/api/v1/tasks?status=done", headers=self.h)
        rows = r.get_json()["data"]["list"]
        self.assertTrue(all(t["status"] == "done" for t in rows))

    def test_accept_task(self):
        task = self._pending_task()
        r = self.client.post(f"/api/v1/tasks/{task['id']}/accept", headers=self.h)
        self.assertEqual(r.get_json()["code"], 0)
        self.assertEqual(r.get_json()["data"]["status"], "accepted")

    def test_accept_twice(self):
        task = self._pending_task()
        self.client.post(f"/api/v1/tasks/{task['id']}/accept", headers=self.h)
        r = self.client.post(f"/api/v1/tasks/{task['id']}/accept", headers=self.h)
        self.assertEqual(r.status_code, 400)

    def test_illegal_status_jump(self):
        task = self._pending_task()
        r = self.client.post(f"/api/v1/tasks/{task['id']}/status",
                             json={"status": "done"}, headers=self.h)
        self.assertEqual(r.status_code, 400)

    def test_task_detail_404(self):
        r = self.client.get("/api/v1/tasks/999999", headers=self.h)
        self.assertEqual(r.status_code, 404)


class LocationTest(BaseCase):
    def _accept(self):
        row = db.query_all("SELECT * FROM tasks WHERE status = 'pending' ORDER BY id")[-1]
        self.client.post(f"/api/v1/tasks/{row['id']}/accept", headers=self.h)
        return row["id"]

    def test_batch_upload(self):
        task_id = self._accept()
        points = [{"lat": 10.7800 + i * 0.0002, "lng": 106.7000 + i * 0.0002,
                   "accuracy": 10, "client_id": f"t{i}"} for i in range(5)]
        r = self.client.post("/api/v1/rider/location",
                             json={"task_id": task_id, "points": points}, headers=self.h)
        data = r.get_json()["data"]
        self.assertEqual(data["saved"], 5)
        self.assertEqual(data["invalid"], 0)
        self.assertIn("distance_m", data)

    def test_idempotent_by_client_id(self):
        points = [{"lat": 10.7810, "lng": 106.7010, "client_id": "dup-1"}]
        self.client.post("/api/v1/rider/location", json={"points": points}, headers=self.h)
        r = self.client.post("/api/v1/rider/location", json={"points": points}, headers=self.h)
        self.assertEqual(r.get_json()["data"]["duplicated"], 1)

    def test_invalid_point_rejected(self):
        r = self.client.post("/api/v1/rider/location",
                             json={"points": [{"lat": 999, "lng": 0}]}, headers=self.h)
        self.assertEqual(r.get_json()["data"]["invalid"], 1)

    def test_empty_points(self):
        r = self.client.post("/api/v1/rider/location", json={"points": []}, headers=self.h)
        self.assertEqual(r.status_code, 400)

    def test_track_query(self):
        task_id = self._accept()
        self.client.post("/api/v1/rider/location",
                         json={"task_id": task_id, "points": [
                             {"lat": 10.78, "lng": 106.70, "client_id": "tr-1"},
                             {"lat": 10.782, "lng": 106.702, "client_id": "tr-2"}]},
                         headers=self.h)
        r = self.client.get(f"/api/v1/rider/track?task_id={task_id}", headers=self.h)
        data = r.get_json()["data"]
        self.assertGreaterEqual(data["count"], 2)
        self.assertGreater(data["distance_m"], 0)


class RouteTest(BaseCase):
    def test_recommend_roadnet(self):
        task = db.query_one(
            "SELECT t.* FROM tasks t JOIN customers c ON c.id = t.customer_id "
            "WHERE c.district = '南山区' AND t.status = 'pending' LIMIT 1")
        if not task:
            self.skipTest("无对应城区任务")
        r = self.client.get(f"/api/v1/tasks/{task['id']}/route-recommend", headers=self.h)
        data = r.get_json()["data"]
        self.assertIn(data["source"], ("roadnet", "straight"))
        self.assertGreaterEqual(len(data["points"]), 2)
        self.assertIn("reason", data)
        if data["source"] == "roadnet":
            self.assertGreater(len(data["steps"]), 0)
            self.assertIn("traffic", data)
            self.assertGreater(len(data["alternatives"]), 0)

    def test_recommend_avoid_strategy(self):
        task = db.query_one("SELECT * FROM tasks WHERE status = 'pending' LIMIT 1")
        if not task:
            self.skipTest("无待接单任务")
        r = self.client.get(f"/api/v1/tasks/{task['id']}/route-recommend?strategy=avoid",
                            headers=self.h)
        data = r.get_json()["data"]
        self.assertIn(data["strategy"], ("avoid", "fastest"))
        self.assertGreater(data["distance_m"], 0)

    def test_traffic_snapshot(self):
        r = self.client.get("/api/v1/traffic/roads", headers=self.h)
        data = r.get_json()["data"]
        self.assertGreater(len(data["roads"]), 50)
        self.assertEqual(len(data["levels"]), 4)
        self.assertIn("updated", data)

    def test_history_list(self):
        r = self.client.get("/api/v1/routes/history?limit=5", headers=self.h)
        self.assertIn("list", r.get_json()["data"])


class CrawlerTest(BaseCase):
    def setUp(self):
        super().setUp()
        # 规则抽取用例固定走本地规则，避免受真实大模型通道影响
        self._patch = mock.patch.object(ai_extract, "llm_conf", lambda: ("", "", ""))
        self._patch.start()
        self.addCleanup(self._patch.stop)

    def test_parse_price(self):
        self.assertEqual(ai_extract.parse_price("¥29.9"), 29.9)
        self.assertEqual(ai_extract.parse_price("1,290"), 1290)
        self.assertEqual(ai_extract.parse_price("159"), 159)
        self.assertIsNone(ai_extract.parse_price(""))

    def test_parse_sold(self):
        self.assertEqual(ai_extract.parse_sold("已售 1.2k"), 1200)
        self.assertEqual(ai_extract.parse_sold("已售 3.5万"), 35000)
        self.assertEqual(ai_extract.parse_sold("已售 980"), 980)
        self.assertEqual(ai_extract.parse_sold(""), 0)

    def test_category_detect(self):
        self.assertEqual(ai_extract.detect_category("蓝牙耳机 TWS Pro 2"), "数码配件")
        self.assertEqual(ai_extract.detect_category("瑞幸 生椰拿铁 双杯装"), "食品饮料")
        self.assertEqual(ai_extract.detect_category("防晒喷雾 SPF50+"), "美妆个护")

    def test_brand_detect(self):
        self.assertEqual(ai_extract.detect_brand("百果园 鲜切水果拼盘"), "百果园")
        self.assertEqual(ai_extract.detect_brand("钱大妈 生鲜蔬菜组合装"), "钱大妈")

    def test_rule_extract(self):
        raw = {"title": "瑞幸 生椰拿铁 双杯装 - 8折 | 瑞幸咖啡（龙华店）",
               "price_text": "¥35", "sold_text": "已售 1.2k", "shop": "瑞幸咖啡（龙华店）"}
        out = ai_extract.extract(raw)
        self.assertEqual(out["price_vnd"], 35)
        self.assertEqual(out["sold_count"], 1200)
        self.assertEqual(out["category"], "食品饮料")
        self.assertGreater(out["confidence"], 0.7)

    def test_spider_local(self):
        spider = ShopSpider(local_file_base())
        result = spider.crawl(limit=3)
        self.assertEqual(len(result["items"]), 3)
        self.assertTrue(result["items"][0]["title"])
        self.assertGreaterEqual(result["pages"], 3)

    def test_pipeline_insert_then_update(self):
        first = pipeline.run(limit=3, base_url=local_file_base())
        self.assertGreaterEqual(first["inserted"], 1)
        second = pipeline.run(limit=3, base_url=local_file_base())
        self.assertEqual(second["inserted"], 0)
        self.assertGreaterEqual(second["updated"], 1)

    def test_products_in_db(self):
        pipeline.run(limit=3, base_url=local_file_base())
        rows = db.query_all("SELECT * FROM products")
        self.assertGreater(len(rows), 0)
        self.assertTrue(all(r["price_vnd"] > 0 for r in rows))


class OpsTest(BaseCase):
    def test_summary(self):
        r = self.client.get("/api/v1/ops/summary", headers=self.admin_headers())
        data = r.get_json()["data"]
        self.assertIn("orders", data)
        self.assertIn("today_total", data["orders"])

    def test_alert_dedupe(self):
        from services import ops_service
        ops_service.generate_alerts()
        before = db.query_one("SELECT COUNT(*) AS c FROM ops_alerts")["c"]
        ops_service.generate_alerts()
        after = db.query_one("SELECT COUNT(*) AS c FROM ops_alerts")["c"]
        self.assertEqual(before, after)

    def test_handle_alert(self):
        row = db.query_one("SELECT * FROM ops_alerts WHERE status = 'open' LIMIT 1")
        if not row:
            self.skipTest("无待处理提醒")
        r = self.client.post(f"/api/v1/ops/alerts/{row['id']}/handle", headers=self.admin_headers())
        self.assertEqual(r.get_json()["data"]["status"], "handled")

    def test_rider_cannot_open_ops(self):
        """骑手账号访问运营任何接口都应 403。"""
        for path in ("/api/v1/ops/summary", "/api/v1/ops/products",
                     "/api/v1/ops/alerts", "/api/v1/ops/logs"):
            r = self.client.get(path, headers=self.h)
            self.assertEqual(r.status_code, 403, path)
            self.assertEqual(r.get_json()["code"], 403)

    def test_rider_cannot_run_crawler(self):
        r = self.client.post("/api/v1/ops/crawler/run", json={"limit": 1}, headers=self.h)
        self.assertEqual(r.status_code, 403)

    def test_admin_can_open_ops(self):
        r = self.client.get("/api/v1/ops/summary", headers=self.admin_headers())
        self.assertEqual(r.get_json()["code"], 0)

    def test_login_returns_role(self):
        rider = self.client.post("/api/v1/auth/login",
                                 json={"phone": "13800000002", "password": "123456"})
        self.assertEqual(rider.get_json()["data"]["rider"]["role"], "rider")
        adm = self.client.post("/api/v1/auth/login",
                               json={"phone": "13900000000", "password": "123456"})
        self.assertEqual(adm.get_json()["data"]["rider"]["role"], "admin")

    def test_me_returns_role(self):
        r = self.client.get("/api/v1/auth/me", headers=self.admin_headers())
        self.assertEqual(r.get_json()["data"]["role"], "admin")

    def test_ops_requires_login(self):
        r = self.client.get("/api/v1/ops/summary")
        self.assertEqual(r.status_code, 401)

    def test_client_log(self):
        r = self.client.post("/api/v1/client-log",
                             json={"level": "error", "message": "定位超时"})
        self.assertEqual(r.get_json()["code"], 0)

    def test_client_log_requires_message(self):
        r = self.client.post("/api/v1/client-log", json={})
        self.assertEqual(r.status_code, 400)

    def test_mock_site(self):
        r = self.client.get("/mock/index.html")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"p-item", r.data)


class DeliverTest(BaseCase):
    def _report_track(self, tid, tag, near_customer=True):
        """上报一条配送轨迹：末点默认落在签收点坐标上（模拟已到达）。"""
        cust = db.query_one(
            "SELECT c.lat, c.lng FROM tasks t JOIN customers c ON c.id = t.customer_id "
            "WHERE t.id = ?", (tid,))
        points = [{"lat": cust["lat"] + 0.002, "lng": cust["lng"] + 0.002,
                   "client_id": f"{tag}-a"},
                  {"lat": cust["lat"] + 0.001, "lng": cust["lng"] + 0.001,
                   "client_id": f"{tag}-b"}]
        if near_customer:
            points.append({"lat": cust["lat"], "lng": cust["lng"], "client_id": f"{tag}-c"})
        self.client.post("/api/v1/rider/location",
                         json={"task_id": tid, "points": points}, headers=self.h)

    def test_full_flow(self):
        task = db.query_one(
            "SELECT * FROM tasks WHERE status = 'pending' AND rider_id IS NULL ORDER BY id LIMIT 1")
        tid = task["id"]
        self.client.post(f"/api/v1/tasks/{tid}/accept", headers=self.h)
        self._report_track(tid, "flow")
        for step in ("picking", "delivering", "done"):
            r = self.client.post(f"/api/v1/tasks/{tid}/status",
                                 json={"status": step}, headers=self.h)
            self.assertEqual(r.get_json()["code"], 0)
        detail = self.client.get(f"/api/v1/tasks/{tid}", headers=self.h).get_json()["data"]
        self.assertEqual(detail["status"], "done")
        self.assertIsNotNone(detail["delivered_at"])

    def test_route_history_saved_after_deliver(self):
        before = db.query_one("SELECT COUNT(*) AS c FROM route_history")["c"]
        task = db.query_one(
            "SELECT * FROM tasks WHERE status = 'pending' AND rider_id IS NULL ORDER BY id DESC LIMIT 1")
        tid = task["id"]
        self.client.post(f"/api/v1/tasks/{tid}/accept", headers=self.h)
        self._report_track(tid, f"rh-{tid}")
        for step in ("picking", "delivering", "done"):
            self.client.post(f"/api/v1/tasks/{tid}/status", json={"status": step}, headers=self.h)
        after = db.query_one("SELECT COUNT(*) AS c FROM route_history")["c"]
        self.assertEqual(after, before + 1)

    def test_deliver_rejected_out_of_range(self):
        """距签收点超过 10 米时不允许确认送达，订单保持配送中。"""
        task = db.query_one(
            "SELECT * FROM tasks WHERE status = 'pending' AND rider_id IS NULL ORDER BY id LIMIT 1")
        tid = task["id"]
        self.client.post(f"/api/v1/tasks/{tid}/accept", headers=self.h)
        self._report_track(tid, f"far-{tid}", near_customer=False)
        for step in ("picking", "delivering"):
            self.client.post(f"/api/v1/tasks/{tid}/status", json={"status": step}, headers=self.h)
        r = self.client.post(f"/api/v1/tasks/{tid}/status", json={"status": "done"}, headers=self.h)
        body = r.get_json()
        self.assertEqual(body["code"], 400)
        self.assertIn("未到达送货点附近", body["message"])
        detail = self.client.get(f"/api/v1/tasks/{tid}", headers=self.h).get_json()["data"]
        self.assertEqual(detail["status"], "delivering")

    def test_deliver_allowed_within_radius(self):
        """进入签收点 10 米范围内即可确认送达。"""
        task = db.query_one(
            "SELECT * FROM tasks WHERE status = 'pending' AND rider_id IS NULL ORDER BY id DESC LIMIT 1")
        tid = task["id"]
        self.client.post(f"/api/v1/tasks/{tid}/accept", headers=self.h)
        self._report_track(tid, f"near-{tid}")
        for step in ("picking", "delivering", "done"):
            r = self.client.post(f"/api/v1/tasks/{tid}/status", json={"status": step}, headers=self.h)
        self.assertEqual(r.get_json()["code"], 0)


class MetaTest(BaseCase):
    """版本与可观测性：健康检查扩展字段、请求链路 ID。"""

    def test_health_has_version(self):
        data = self.client.get("/health").get_json()["data"]
        self.assertIn("version", data)
        self.assertIn("uptime_min", data)
        self.assertEqual(data["name"], "配送小助手")

    def test_response_has_request_id(self):
        r = self.client.get("/api/v1/meta/version")
        self.assertTrue(r.headers.get("X-Request-Id"))
        self.assertEqual(r.get_json()["code"], 0)
        self.assertIn("version", r.get_json()["data"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

