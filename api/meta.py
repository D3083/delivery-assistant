"""版本信息接口：发布核对与部署探活用，只读。"""
import platform
import time

from flask import Blueprint

import config
from common import ok

bp = Blueprint("meta", __name__)

# 进程启动时间，供 /meta/version 与 /health 计算运行时长
START_TS = time.time()


@bp.get("/meta/version")
def version():
    return ok({
        "name": config.APP_NAME,
        "version": config.APP_VERSION,
        "python": platform.python_version(),
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S",
                                   time.localtime(START_TS)),
        "uptime_min": int((time.time() - START_TS) / 60),
    })
