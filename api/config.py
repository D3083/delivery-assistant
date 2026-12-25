"""前端运行配置：地图服务商与高德 JS API 凭据下发，以及大模型密钥维护。"""
import os

from flask import Blueprint, request

import config
from common import fail, login_required, ok

bp = Blueprint("config", __name__)


def _mask(key):
    if not key:
        return ""
    if len(key) <= 12:
        return "****"
    return key[:6] + "****" + key[-4:]


@bp.get("/config/llm")
@login_required
def llm_config():
    """查看大模型接入状态，密钥一律脱敏返回。"""
    key = config.llm_credentials()
    return ok({"configured": bool(key), "masked": _mask(key), "model": config.LLM_MODEL})


@bp.post("/config/llm")
@login_required
def save_llm_key():
    """由骑手在界面里填写并保存密钥，落盘到 llm.key（已在 .gitignore 中）。"""
    body = request.get_json(silent=True) or {}
    key = (body.get("key") or "").strip()
    if not key.startswith("sk-") or len(key) < 20:
        return fail(400, "请填写有效的大模型 API Key")
    path = os.path.join(config.BASE_DIR, "llm.key")
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(key + "\n")
    except OSError:
        return fail(500, "密钥保存失败，请检查目录权限", 500)
    return ok({"configured": True, "masked": _mask(key), "model": config.LLM_MODEL})


@bp.get("/config/map")
def map_config():
    """下发地图接入配置。

    高德 JS API 的 Key 与安全密钥需要由浏览器侧加载 SDK 时使用，
    因此这里按配置原样下发；未配置时 provider 为 canvas，前端回退内置底图。
    """
    key, security = config.amap_credentials()
    return ok({
        "provider": "amap" if key else "canvas",
        "key": key,
        "security": security,
        "version": "2.0",
        "style": "amap://styles/normal",
        "traffic": True,
    })
