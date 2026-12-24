"""爬虫流水线：抓取 → AI 抽取 → 清洗校验 → 入库 → 生成运营异常。"""
import hashlib
import time
from urllib.parse import urlparse

import database as db
from crawler import ai_extract
from crawler.spider import ShopSpider, local_file_base
from services import ops_service

PRICE_MIN, PRICE_MAX = 1000, 50000000


def _sku_of(raw):
    """用商品 URL 的末段生成稳定 SKU，重复抓取可幂等更新。"""
    path = urlparse(raw.get("url", "")).path
    name = path.rsplit("/", 1)[-1] or raw.get("title", "")
    return hashlib.md5(name.encode("utf-8")).hexdigest()[:12]


def _clean(item):
    """清洗校验：价格区间、标题长度、必要字段。"""
    errors = []
    if not item.get("title") or len(item["title"]) < 4:
        errors.append("标题缺失或过短")
    price = item.get("price_vnd")
    if not price or price < PRICE_MIN or price > PRICE_MAX:
        errors.append(f"价格异常({price})")
    item["errors"] = errors
    return item


def _upsert(item):
    existing = db.query_one("SELECT * FROM products WHERE sku = ?", (item["sku"],))
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    if existing:
        db.execute(
            "UPDATE products SET title=?, shop=?, category=?, brand=?, prev_price_vnd=?, "
            "price_vnd=?, sold_count=?, promo=?, keywords=?, confidence=?, extract_mode=?, "
            "raw_title=?, last_crawled_at=?, crawl_count=crawl_count+1 WHERE sku=?",
            (item["title"], item["shop"], item["category"], item["brand"],
             existing["price_vnd"], item["price_vnd"], item["sold_count"], item["promo"],
             item["keywords"], item["confidence"], item["extract_mode"], item["raw_title"],
             now, item["sku"]),
        )
        return False
    db.execute(
        "INSERT INTO products(sku, title, shop, category, brand, price_vnd, sold_count, promo, "
        "keywords, confidence, extract_mode, raw_title, url, first_crawled_at, last_crawled_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (item["sku"], item["title"], item["shop"], item["category"], item["brand"],
         item["price_vnd"], item["sold_count"], item["promo"], item["keywords"],
         item["confidence"], item["extract_mode"], item["raw_title"], item["url"], now, now),
    )
    return True


def run(limit=8, base_url=None):
    """执行一次完整抓取流程，返回可展示的运行报告。"""
    started = time.strftime("%Y-%m-%d %H:%M:%S")
    run_id = db.execute(
        "INSERT INTO crawl_runs(started_at, status) VALUES (?, 'running')", (started,))

    base = base_url or f"http://127.0.0.1:5001/mock/"
    spider = ShopSpider(base)
    result = spider.crawl(limit)
    source = "http"
    # HTTP 抓不到（服务未启动/离线）时退回本地文件，保证流水线可跑
    if not result["items"]:
        spider = ShopSpider(local_file_base())
        result = spider.crawl(limit)
        source = "local-file"

    inserted, updated, invalid = 0, 0, 0
    for raw in result["items"]:
        extracted = ai_extract.extract(raw)
        extracted.update({"sku": _sku_of(raw), "shop": raw.get("shop", ""),
                          "raw_title": raw.get("title", ""), "url": raw.get("url", "")})
        extracted = _clean(extracted)
        if extracted["errors"]:
            invalid += 1
            continue
        if _upsert(extracted):
            inserted += 1
        else:
            updated += 1

    alerts = ops_service.generate_alerts()
    detail = {
        "source": source,
        "pages": result["pages"],
        "failed": result["failed"],
        "inserted": inserted,
        "updated": updated,
        "invalid": invalid,
        "alerts_created": alerts,
        "ai_mode": ai_extract.ai_mode(),
    }
    finished = time.strftime("%Y-%m-%d %H:%M:%S")
    db.execute(
        "UPDATE crawl_runs SET finished_at=?, pages=?, items=?, status=?, detail=? WHERE id=?",
        (finished, result["pages"], inserted + updated, "success", str(detail), run_id),
    )
    return {"run_id": run_id, "started_at": started, "finished_at": finished, **detail}
