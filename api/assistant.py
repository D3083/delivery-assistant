"""AI 小助手（服务中心）接口：接入 DeepSeek 大模型，失败时回退内置业务指南。"""
import json
import urllib.error
import urllib.request

from flask import Blueprint, request

import config
from common import fail, login_required, ok

bp = Blueprint("assistant", __name__)

SYSTEM_PROMPT = (
    "你是「配送小助手」App 的骑手客服助手，服务深圳本地即时配送骑手。"
    "回答简短口语化，80 字以内，只输出纯文本，不要使用 Markdown 符号、表情或链接。"
    "金额一律用人民币元。骑手关心的是接单、取货、配送、超时、代收货款、定位与申诉等问题。"
)

# 大模型不可用时的内置业务指南
KB = (
    ("超时", "订单超时会记入履约异常。先联系客户说明情况，再在订单详情里上报异常，"
             "送达后系统会按实际时长核算，非骑手原因可申诉。"),
    ("代收", "代收货款在订单卡片上有标注，送达时向客户收取现金或扫码，"
             "确认收款后再点「确认送达」，货款会在当日结算里体现。"),
    ("取货", "到店后点「上报到店」，商家出货后点「开始配送」；"
             "若商家缺货，可在「遇到问题」里选择商家缺货并申请取消。"),
    ("抢单", "需要先在页面底部点「上线接单」，上线后新任务卡片的按钮会变成「抢 单」。"
             "同时接单量超出上限只做提醒，不影响继续抢单。"),
    ("定位", "首次使用请允许浏览器定位权限；定位偏移时点地图页的定位按钮重新获取，"
             "断网期间的点位会缓存，恢复后自动补传。"),
    ("配送费", "配送费按距离、时段和天气综合计算，重货、代收货款会有额外补贴，"
               "当日已完成订单的配送费会在「我的」里汇总。"),
    ("申诉", "在「我的 - 异常日志」里可以看到上报记录，配送相关申诉需要在订单详情提交，"
             "客服会在 24 小时内处理。"),
)


def _fallback(text):
    for keyword, answer in KB:
        if keyword in text:
            return answer
    return ("已收到你的问题，可以补充一下订单号或具体情况，"
            "也可以到「我的 - 异常日志」查看已上报的记录。")


def _ask_llm(messages):
    """调用 DeepSeek 对话接口，成功返回 (reply, None)，失败返回 (None, reason)。"""
    key = config.llm_credentials()
    if not key:
        return None, "未配置大模型密钥"
    payload = {
        "model": config.LLM_MODEL,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT}] + messages,
        "temperature": 0.5,
        "max_tokens": 400,
        "stream": False,
    }
    req = urllib.request.Request(
        config.LLM_API_BASE + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=config.LLM_TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        reply = data["choices"][0]["message"]["content"].strip()
        if not reply:
            return None, "大模型返回为空"
        return reply, None
    except urllib.error.HTTPError as exc:
        return None, f"大模型接口返回 {exc.code}"
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError, IndexError) as exc:
        return None, f"大模型调用失败：{str(exc)[:80]}"


@bp.post("/assistant/chat")
@login_required
def chat():
    body = request.get_json(silent=True) or {}
    text = (body.get("message") or "").strip()
    if not text:
        return fail(400, "请输入要咨询的问题")
    messages = []
    for item in (body.get("history") or [])[-8:]:
        role = item.get("role")
        content = (item.get("content") or "").strip()
        if role in ("user", "assistant") and content:
            messages.append({"role": role, "content": content[:500]})
    messages.append({"role": "user", "content": text[:500]})

    reply, reason = _ask_llm(messages)
    if reply:
        return ok({"reply": reply, "source": "llm", "model": config.LLM_MODEL})
    return ok({"reply": _fallback(text), "source": "builtin", "reason": reason})
