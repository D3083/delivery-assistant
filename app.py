"""配送小助手 —— Flask 后端入口。

启动：python app.py   或双击 start.bat
默认地址：http://127.0.0.1:5001
"""
import logging
import os
import time
import uuid
from logging.handlers import RotatingFileHandler

from flask import Flask, g, request, send_from_directory
from werkzeug.exceptions import HTTPException

import config
import database as db
import seed_data
from api import register as register_api
from api.meta import START_TS
from common import fail


def _setup_logging(app):
    os.makedirs(config.LOG_DIR, exist_ok=True)
    handler = RotatingFileHandler(os.path.join(config.LOG_DIR, "app.log"),
                                  maxBytes=2 * 1024 * 1024, backupCount=3,
                                  encoding="utf-8")
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S"))
    app.logger.addHandler(handler)
    app.logger.setLevel(logging.INFO)


def create_app():
    os.makedirs(config.DATA_DIR, exist_ok=True)
    os.makedirs(config.LOG_DIR, exist_ok=True)

    app = Flask(__name__,
                static_folder=os.path.join(config.BASE_DIR, "static"),
                static_url_path="/static")
    _setup_logging(app)
    db.init_db()
    if seed_data.seed():
        app.logger.info("首次启动，深圳演示数据初始化完成")
    if seed_data.ensure_city():
        app.logger.info("检测到旧城市数据，已重建为深圳本地数据")
    seed_data.backfill_shops()
    seed_data.ensure_admin()

    register_api(app)

    @app.before_request
    def _start_timer():
        g.start_time = time.time()
        # 请求链路标识：同一次请求的访问日志与前端问题可对应排查
        g.req_id = uuid.uuid4().hex[:8]

    @app.after_request
    def _access_log(resp):
        cost = (time.time() - g.get("start_time", time.time())) * 1000
        resp.headers["X-Request-Id"] = g.get("req_id", "-")
        if request.path.startswith("/api/"):
            app.logger.info("[%s] %s %s -> %s %.1fms", g.get("req_id", "-"),
                            request.method, request.path, resp.status_code, cost)
        if cost > 800:
            app.logger.warning("[%s] 慢请求 %s %s 耗时 %.0fms", g.get("req_id", "-"),
                               request.method, request.path, cost)
        return resp

    @app.get("/")
    def index():
        return send_from_directory(os.path.join(config.BASE_DIR, "static"), "index.html")

    @app.get("/mock/<path:filename>")
    def mock_site(filename):
        # 被爬虫抓取的本地演示商城页面
        return send_from_directory(config.MOCK_SITE_DIR, filename)

    @app.get("/health")
    def health():
        return {"code": 0, "message": "ok",
                "data": {"service": "delivery-assistant",
                         "name": config.APP_NAME,
                         "version": config.APP_VERSION,
                         "uptime_min": int((time.time() - START_TS) / 60),
                         "time": int(time.time())},
                "timestamp": int(time.time())}

    @app.errorhandler(HTTPException)
    def _http_error(err):
        if request.path.startswith("/api/"):
            return fail(err.code, err.description, err.code)
        return err

    @app.errorhandler(Exception)
    def _server_error(err):
        app.logger.exception("未捕获异常: %s", err)
        if request.path.startswith("/api/"):
            return fail(500, f"服务端异常: {err}", 500)
        raise err

    return app


def _start_auto_crawler(app):
    """后台定时巡检：按固定间隔自动抓取合作商家商品页，形成「抓取→抽取→入库→提醒」闭环。"""
    import threading
    from crawler import pipeline

    def loop():
        while True:
            time.sleep(max(1, config.AUTO_CRAWL_INTERVAL_MIN) * 60)
            try:
                with app.app_context():
                    base = f"http://127.0.0.1:{config.PORT}/mock/"
                    report = pipeline.run(limit=8, base_url=base)
                    app.logger.info("自动巡检完成：新增 %s，更新 %s，提醒 %s",
                                    report.get("inserted"), report.get("updated"),
                                    report.get("alerts_created"))
            except Exception as exc:  # 定时任务异常不能影响主服务
                app.logger.warning("自动巡检失败：%s", exc)

    threading.Thread(target=loop, name="auto-crawler", daemon=True).start()


app = create_app()

if __name__ == "__main__":
    # 保证「新任务」大厅始终有不少于 7 条待接单
    app.config["PENDING_POOL_MIN"] = 7
    if config.AUTO_CRAWL_ENABLED:
        _start_auto_crawler(app)
    app.logger.info("服务启动 http://%s:%s", config.HOST, config.PORT)
    app.run(host=config.HOST, port=config.PORT, debug=config.DEBUG, threaded=True)
