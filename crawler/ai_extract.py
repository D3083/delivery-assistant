"""AI 字段抽取：把爬到的杂乱标题、价格文本整理成结构化商品数据。

两种模式：
- llm   ：配置了 AI_API_KEY 时调用大模型接口，按 JSON schema 返回；
- rule  ：未配置时使用本地规则（品牌词典 + 正则 + 类目关键词），离线也能跑。
大模型返回结果会做字段校验，失败自动退回规则模式，保证流水线不中断。
"""
import json
import re

import requests

import config

BRANDS = ["Samsung", "Xiaomi", "Apple", "Anker", "Baseus", "Logitech", "Trung Nguyên",
          "Vinamilk", "Sabeco", "Lock&Lock", "Sunhouse", "Thiên Long", "Kingfood",
          "G7", "Lavie", "Coca-Cola", "Unilever", "Nivea", "Sunplay",
          "瑞幸", "百果园", "钱大妈", "嘻来碗", "华润万家", "美宜佳", "麦当劳", "喜茶", "星巴克"]

CATEGORY_RULES = [
    ("数码配件", ["tai nghe", "耳机", "蓝牙", "ốp lưng", "手机壳", "sạc", "cáp", "chuột", "bàn phím"]),
    ("食品饮料", ["cà phê", "咖啡", "hạt điều", "腰果", "bánh", "饼", "nước mắm", "鱼露",
                  "phở", "米粉", "bia", "啤酒",
                  "拿铁", "奶茶", "水果", "生鲜", "蔬菜", "麻辣烫", "套餐", "果汁", "盒饭"]),
    ("美妆个护", ["kem chống nắng", "防晒", "sữa rửa mặt", "洗面奶", "son", "口红"]),
    ("鞋服箱包", ["giày", "鞋", "dép", "凉鞋", "túi", "包", "áo", "衣服"]),
    ("家居日用", ["nồi", "锅", "hộp", "盒", "bình", "杯", "đèn", "灯",
                  "日用", "洗衣液", "纸巾", "抽纸", "雨伞", "清洁"]),
]

STOPWORDS = {"và", "cho", "với", "của", "siêu", "hot", "sale", "giảm", "giá", "chính",
             "hãng", "mới", "loại", "combo", "tặng", "kèm", "freeship"}

PRICE_RE = re.compile(r"([\d.,]+)\s*(?:₫|đ|vnd|VNĐ)?", re.IGNORECASE)
SOLD_RE = re.compile(r"([\d.,]+)\s*([kKmM]?)")
PROMO_RE = re.compile(r"(-?\s?\d{1,2}\s?%)", re.IGNORECASE)


def parse_price(text):
    """把 '₫299.000'、'1.250.000₫'、'299,000'、'¥29.9' 统一成数字价格。

    带越南盾符号的按千分位整除（越南盾无小数）；人民币保留 1~2 位小数。
    """
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return round(float(text), 2)
    s = str(text).strip()
    if any(mark in s.lower() for mark in ("₫", "đ", "vnd")):
        digits = re.sub(r"[^\d]", "", s)
        return int(digits) if digits else None
    m = re.search(r"\d[\d,.]*", s)
    if not m:
        return None
    num = m.group(0)
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", num):
        return int(num.replace(".", ""))
    if re.fullmatch(r"\d{1,3}(,\d{3})+", num):
        return int(num.replace(",", ""))
    value = float(num.replace(",", ""))
    return int(value) if value == int(value) else round(value, 2)


def parse_sold(text):
    """把 '已售 1,200'、'Đã bán 1,2k' 解析成整数。"""
    if not text:
        return 0
    cleaned = str(text).replace("Đã bán", "").replace("已售", "")
    m = SOLD_RE.search(cleaned)
    if not m:
        return 0
    raw, unit = m.group(1), m.group(2).lower()
    if re.fullmatch(r"\d{1,3}(,\d{3})+", raw):
        value = float(raw.replace(",", ""))
    else:
        num = raw.replace(".", "").replace(",", ".")
        try:
            value = float(num)
        except ValueError:
            return 0
    if unit == "k":
        value *= 1000
    elif unit == "m":
        value *= 1000000
    return int(value)


def detect_category(title):
    low = title.lower()
    for category, words in CATEGORY_RULES:
        if any(w in low for w in words):
            return category
    return "其他"


def detect_brand(title):
    low = title.lower()
    for brand in BRANDS:
        if brand.lower() in low:
            return brand
    return ""


def extract_keywords(title, limit=5):
    tokens = re.split(r"[\s,|/\-–]+", title.lower())
    words = [t for t in tokens if len(t) > 2 and t not in STOPWORDS and not t.isdigit()]
    seen, out = set(), []
    for w in words:
        if w not in seen:
            seen.add(w)
            out.append(w)
    return ",".join(out[:limit])


def _rule_extract(raw):
    title = (raw.get("title") or "").strip()
    price = parse_price(raw.get("price_text"))
    sold = parse_sold(raw.get("sold_text"))
    promo = PROMO_RE.search(title)
    category = detect_category(title)
    brand = detect_brand(title)
    confidence = 0.62
    if price:
        confidence += 0.12
    if brand:
        confidence += 0.1
    if category != "其他":
        confidence += 0.1
    if promo:
        confidence += 0.03
    return {
        "title": title,
        "brand": brand,
        "category": category,
        "price_vnd": price,
        "sold_count": sold,
        "promo": promo.group(1).replace(" ", "") if promo else "",
        "keywords": extract_keywords(title),
        "confidence": round(min(confidence, 0.96), 2),
        "extract_mode": "rule",
    }


def _llm_extract(raw):
    prompt = (
        "你是跨境电商商品数据结构化助手。根据给定文本抽取字段，只返回 JSON，不要解释。\n"
        "字段：title(清洗后的中文商品名)、brand、category(数码配件/食品饮料/美妆个护/"
        "鞋服箱包/家居日用/其他)、price_vnd(数字，人民币元)、sold_count(整数)、promo(如 -50%)、"
        "keywords(逗号分隔，最多5个)。\n"
        f"原始标题：{raw.get('title')}\n价格文本：{raw.get('price_text')}\n"
        f"销量文本：{raw.get('sold_text')}\n店铺：{raw.get('shop')}"
    )
    base, key, model = llm_conf()
    resp = requests.post(
        f"{base}/chat/completions",
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": "application/json"},
        json={"model": model, "temperature": 0,
              "messages": [{"role": "user", "content": prompt}]},
        timeout=config.AI_TIMEOUT,
    )
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]
    match = re.search(r"\{.*\}", content, re.S)
    if not match:
        raise ValueError("大模型未返回 JSON")
    data = json.loads(match.group(0))
    rule = _rule_extract(raw)
    merged = {**rule, **{k: v for k, v in data.items() if v not in (None, "")}}
    merged["price_vnd"] = int(merged.get("price_vnd") or 0) or rule["price_vnd"]
    merged["sold_count"] = int(merged.get("sold_count") or 0)
    merged["confidence"] = 0.9
    merged["extract_mode"] = "llm"
    return merged


def llm_conf():
    """解析大模型通道：优先 AI_* 环境变量，其次复用 AI 小助手的 DeepSeek 密钥。

    返回 (api_base, api_key, model)；未配置时 key 为空。
    """
    if config.AI_API_KEY and config.AI_API_BASE:
        return config.AI_API_BASE, config.AI_API_KEY, config.AI_MODEL
    key = config.llm_credentials()
    return config.LLM_API_BASE, key, config.LLM_MODEL


def ai_mode():
    """有可用密钥即走大模型抽取，否则退回规则抽取。"""
    return "llm" if llm_conf()[1] else "rule"


def extract(raw):
    """对外统一入口：优先大模型，失败自动回退规则。"""
    if ai_mode() == "llm":
        try:
            return _llm_extract(raw)
        except Exception as exc:  # 大模型不可用时不能阻塞整条流水线
            result = _rule_extract(raw)
            result["llm_error"] = str(exc)[:120]
            return result
    return _rule_extract(raw)
