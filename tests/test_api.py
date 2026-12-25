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
        self.assertEqual(ai_extract.parse_price("₫299.000"), 299000)
        self.assertEqual(ai_extract.parse_price("1.290.000₫"), 1290000)
        self.assertEqual(ai_extract.parse_price("159,000"), 159000)
        self.assertIsNone(ai_extract.parse_price(""))

    def test_parse_sold(self):
        self.assertEqual(ai_extract.parse_sold("Đã bán 1,2k"), 1200)
        self.assertEqual(ai_extract.parse_sold("Đã bán 3,5k"), 3500)
        self.assertEqual(ai_extract.parse_sold("Đã bán 980"), 980)
        self.assertEqual(ai_extract.parse_sold(""), 0)

    def test_category_detect(self):
        self.assertEqual(ai_extract.detect_category("Tai nghe Bluetooth"), "数码配件")
        self.assertEqual(ai_extract.detect_category("Cà phê G7 3in1"), "食品饮料")
        self.assertEqual(ai_extract.detect_category("Kem chống nắng SPF50"), "美妆个护")

    def test_brand_detect(self):
        self.assertEqual(ai_extract.detect_brand("Sạc dự phòng Anker 20000mAh"), "Anker")
        self.assertEqual(ai_extract.detect_brand("Nồi chiên Sunhouse 5L"), "Sunhouse")

    def test_rule_extract(self):
        raw = {"title": "Tai nghe Bluetooth TWS Pro 2 - Giảm 50% | Shop ABC",
               "price_text": "299.000₫", "sold_text": "Đã bán 1,2k", "shop": "ABC"}
        out = ai_extract.extract(raw)
        self.assertEqual(out["price_vnd"], 299000)
        self.assertEqual(out["sold_count"], 1200)
        self.assertEqual(out["category"], "数码配件")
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
        r = self.client.get("/api/v1/ops/summary", headers=self.h)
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
        r = self.client.post(f"/api/v1/ops/alerts/{row['id']}/handle", headers=self.h)
        self.assertEqual(r.get_json()["data"]["status"], "handled")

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
    def test_full_flow(self):
        task = db.query_one(
            "SELECT * FROM tasks WHERE status = 'pending' AND rider_id IS NULL ORDER BY id LIMIT 1")
        tid = task["id"]
        self.client.post(f"/api/v1/tasks/{tid}/accept", headers=self.h)
        for i in range(3):
            self.client.post("/api/v1/rider/location",
                             json={"task_id": tid, "points": [
                                 {"lat": 10.779 + i * 0.001, "lng": 106.700 + i * 0.001,
                                  "client_id": f"flow-{i}"}]}, headers=self.h)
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
        self.client.post(f"/api/v1/rider/location",
                         json={"task_id": tid, "points": [
                             {"lat": 10.779, "lng": 106.700, "client_id": f"rh-{tid}-1"},
                             {"lat": 10.781, "lng": 106.702, "client_id": f"rh-{tid}-2"}]},
                         headers=self.h)
        for step in ("picking", "delivering", "done"):
            self.client.post(f"/api/v1/tasks/{tid}/status", json={"status": step}, headers=self.h)
        after = db.query_one("SELECT COUNT(*) AS c FROM route_history")["c"]
        self.assertEqual(after, before + 1)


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
