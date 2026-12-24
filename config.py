import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
LOG_DIR = os.path.join(BASE_DIR, "logs")
DB_PATH = os.path.join(DATA_DIR, "delivery.db")

# 服务配置：端口避开毕业设计的 5000，方便两个项目同时开
HOST = "0.0.0.0"
PORT = int(os.environ.get("PORT", "5001"))
DEBUG = os.environ.get("DEBUG", "0") == "1"

# 骑手登录默认口令（演示用）
DEFAULT_PASSWORD = "123456"

# 派送参数：越南市区电动车平均速度 m/s，道路绕行系数
AVG_SPEED_MPS = 4.2
ROAD_FACTOR = 1.28

# 大模型抽取配置（可选）：不配置也能跑，自动退化为规则抽取
AI_API_BASE = os.environ.get("AI_API_BASE", "").rstrip("/")
AI_API_KEY = os.environ.get("AI_API_KEY", "")
AI_MODEL = os.environ.get("AI_MODEL", "qwen-plus")
AI_TIMEOUT = 20

# 爬虫配置
CRAWLER_TIMEOUT = 8
CRAWLER_RETRY = 2
MOCK_SITE_DIR = os.path.join(BASE_DIR, "mock_site")
