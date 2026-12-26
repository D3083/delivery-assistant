import json
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
LOG_DIR = os.path.join(BASE_DIR, "logs")
DB_PATH = os.path.join(DATA_DIR, "delivery.db")

# 版本号：接口 /meta/version 与 App「项目研发」页读取
APP_VERSION = os.environ.get("APP_VERSION", "1.2.0")
APP_NAME = "配送小助手"

# 服务配置：端口避开毕业设计的 5000，方便两个项目同时开
HOST = "0.0.0.0"
PORT = int(os.environ.get("PORT", "5001"))
DEBUG = os.environ.get("DEBUG", "0") == "1"

# 骑手登录默认口令（演示用）
DEFAULT_PASSWORD = "123456"

# 派送参数：市区电动车平均速度 m/s，道路绕行系数
AVG_SPEED_MPS = 4.2
ROAD_FACTOR = 1.28
# 确认送达的地理围栏：骑手最新定位距签收点超过该距离则不允许点送达
ARRIVE_RADIUS_M = float(os.environ.get("ARRIVE_RADIUS_M", "10"))

# 大模型抽取配置（可选）：不配置也能跑，自动退化为规则抽取
AI_API_BASE = os.environ.get("AI_API_BASE", "").rstrip("/")
AI_API_KEY = os.environ.get("AI_API_KEY", "")
AI_MODEL = os.environ.get("AI_MODEL", "qwen-plus")
AI_TIMEOUT = 20

# 大模型（AI 小助手）：环境变量优先，其次项目根目录 llm.key
LLM_API_BASE = os.environ.get("LLM_API_BASE", "https://api.deepseek.com").rstrip("/")
LLM_MODEL = os.environ.get("LLM_MODEL", "deepseek-chat")
LLM_TIMEOUT = 20

# 爬虫配置
CRAWLER_TIMEOUT = 8
CRAWLER_RETRY = 2
MOCK_SITE_DIR = os.path.join(BASE_DIR, "mock_site")
# 自动化巡检：服务启动后按固定间隔自动抓取合作商家商品页
AUTO_CRAWL_ENABLED = os.environ.get("AUTO_CRAWL", "1") != "0"
AUTO_CRAWL_INTERVAL_MIN = int(os.environ.get("AUTO_CRAWL_MIN", "5"))


def llm_credentials():
    """读取大模型密钥：环境变量 LLM_API_KEY 优先，其次项目根目录 llm.key。"""
    key = os.environ.get("LLM_API_KEY", "").strip()
    if key:
        return key
    path = os.path.join(BASE_DIR, "llm.key")
    if not os.path.exists(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            for line in f.read().splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    return line
            return ""
    except OSError:
        return ""


def amap_credentials():
    """读取高德 JS API 凭据：环境变量优先，其次项目根目录 map.key。

    map.key 支持两种写法：
    1) 两行纯文本：第一行 Key，第二行安全密钥；
    2) JSON：{"key": "...", "security": "..."}
    未配置时返回空串，前端自动回退到内置演示底图。
    """
    key = os.environ.get("AMAP_KEY", "").strip()
    security = os.environ.get("AMAP_SECURITY", "").strip()
    if key and security:
        return key, security
    path = os.path.join(BASE_DIR, "map.key")
    if not os.path.exists(path):
        return key, security
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            raw = f.read().strip()
    except OSError:
        return key, security
    try:
        if raw.startswith("{"):
            data = json.loads(raw)
            key = key or str(data.get("key") or "").strip()
            security = security or str(data.get("security") or "").strip()
        else:
            lines = [line.strip() for line in raw.splitlines() if line.strip()]
            if lines and not key:
                key = lines[0]
            if len(lines) > 1 and not security:
                security = lines[1]
    except ValueError:
        pass
    return key, security
