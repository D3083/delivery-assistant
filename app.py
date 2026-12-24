"""越南配送助手 —— Flask 后端入口。

启动：python app.py   或双击 start.bat
默认地址：http://127.0.0.1:5001
"""
import logging
import os
import time
from logging.handlers import RotatingFileHandler

from flask import Flask, g, request, send_from_directory
from werkzeug.exceptions import HTTPException

import config
import database as db
import seed_data
from api import register as register_api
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
        app.logger.info("首次启动，演示数据初始化完成")

    register_api(app)

    @app.before_request
    def _start_timer():
        g.start_time = time.time()

    @app.after_request
    def _access_log(resp):
        cost = (time.time() - g.get("start_time", time.time())) * 1000
        if request.path.startswith("/api/"):
            app.logger.info("%s %s -> %s %.1fms", request.method, request.path,
                            resp.status_code, cost)
        if cost > 800:
            app.logger.warning("慢请求 %s %s 耗时 %.0fms", request.method, request.path, cost)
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
                "data": {"service": "delivery-assistant", "time": int(time.time())},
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


app = create_app()

if __name__ == "__main__":
    app.logger.info("服务启动 http://%s:%s", config.HOST, config.PORT)
    app.run(host=config.HOST, port=config.PORT, debug=config.DEBUG, threaded=True)
