"""运营数据服务：订单汇总、履约异常提醒、日志。"""
from datetime import datetime, timedelta

import config
import database as db
from crawler import ai_extract


def _today():
    return datetime.now().strftime("%Y-%m-%d")


def _next_run(finished_at):
    if not finished_at or not config.AUTO_CRAWL_ENABLED:
        return ""
    try:
        base = datetime.strptime(finished_at, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return ""
    return (base + timedelta(minutes=config.AUTO_CRAWL_INTERVAL_MIN)).strftime("%H:%M")


def summary():
    today = _today()
    order_total = db.query_one(
        "SELECT COUNT(*) AS c, COALESCE(SUM(cod_vnd),0) AS cod, COALESCE(SUM(fee_vnd),0) AS fee "
        "FROM tasks WHERE date(created_at) = ?", (today,))
    by_status = db.query_all(
        "SELECT status, COUNT(*) AS c FROM tasks GROUP BY status")
    doing = db.query_one(
        "SELECT COUNT(*) AS c FROM tasks WHERE status IN ('accepted','picking','delivering')")
    overdue = db.query_one(
        "SELECT COUNT(*) AS c FROM tasks WHERE status IN ('accepted','picking','delivering') "
        "AND deadline < datetime('now','localtime')")
    product = db.query_one(
        "SELECT COUNT(*) AS c, COALESCE(AVG(price_vnd),0) AS avg_price, "
        "COALESCE(MAX(last_crawled_at),'') AS last_crawl FROM products")
    alert = db.query_one("SELECT COUNT(*) AS c FROM ops_alerts WHERE status = 'open'")
    crawl = db.query_one(
        "SELECT * FROM crawl_runs ORDER BY id DESC LIMIT 1")
    hot = db.query_all(
        "SELECT goods, COUNT(*) AS c, COALESCE(SUM(fee_vnd),0) AS fee "
        "FROM tasks WHERE goods IS NOT NULL AND goods <> '' "
        "GROUP BY goods ORDER BY c DESC LIMIT 5")
    ai = db.query_one(
        "SELECT SUM(CASE WHEN extract_mode = 'llm' THEN 1 ELSE 0 END) AS ai, "
        "COUNT(*) AS c FROM products")
    # 商家维度联动：爬虫抓到的在售商品 ↔ 该商家在平台上的骑手订单
    links = db.query_all(
        "SELECT p.shop AS shop, COUNT(*) AS sku_count, "
        "COALESCE(AVG(p.price_vnd),0) AS avg_price, MAX(p.last_crawled_at) AS crawled_at, "
        "(SELECT COUNT(*) FROM tasks t WHERE t.shop_name = p.shop) AS order_total, "
        "(SELECT COUNT(*) FROM tasks t WHERE t.shop_name = p.shop "
        " AND t.status IN ('pending','accepted','picking','delivering')) AS order_open "
        "FROM products p WHERE p.shop IS NOT NULL AND p.shop <> '' "
        "GROUP BY p.shop ORDER BY order_total DESC, sku_count DESC LIMIT 8")
    for row in links:
        row["avg_price"] = round(row["avg_price"] or 0, 2)
    return {
        "date": today,
        "orders": {
            "today_total": order_total["c"],
            "today_cod_vnd": order_total["cod"],
            "today_fee_vnd": order_total["fee"],
            "doing": doing["c"],
            "overdue": overdue["c"],
            "by_status": {r["status"]: r["c"] for r in by_status},
        },
        "products": {
            "total": product["c"],
            "avg_price_vnd": int(round(product["avg_price"])),
            "last_crawled_at": product["last_crawl"],
        },
        "alerts": {"open": alert["c"]},
        "last_crawl": crawl,
        "hot_goods": hot,
        "shop_links": links,
        "automation": {
            "interval_min": config.AUTO_CRAWL_INTERVAL_MIN,
            "enabled": config.AUTO_CRAWL_ENABLED,
            "next_run": _next_run(crawl["finished_at"] if crawl else ""),
            "mode": ai_extract.ai_mode(),
            "ai_items": (ai["ai"] or 0) if ai else 0,
            "product_total": (ai["c"] or 0) if ai else 0,
        },
    }


def generate_alerts():
    """履约异常提醒：超时未送达、COD 偏高、商品价格波动。重复写入自动忽略。"""
    created = 0

    sql = "INSERT OR IGNORE INTO ops_alerts(type, level, ref, message) VALUES (?,?,?,?)"

    overdue = db.query_all(
        "SELECT order_no, deadline FROM tasks "
        "WHERE status IN ('accepted','picking','delivering') "
        "AND deadline < datetime('now','localtime')")
    for t in overdue:
        created += db.execute_rowcount(
            sql, ("delay", "high", t["order_no"],
                  f"订单 {t['order_no']} 已超过承诺送达时间 {t['deadline']}，请催办"))

    cod_rows = db.query_all(
        "SELECT order_no, cod_vnd FROM tasks WHERE cod_vnd >= 200 "
        "AND status IN ('accepted','picking','delivering')")
    for t in cod_rows:
        created += db.execute_rowcount(
            sql, ("cod_high", "warn", t["order_no"],
                  f"订单 {t['order_no']} 代收货款 ¥{t['cod_vnd']:.2f} 偏高，建议二次确认"))

    price_rows = db.query_all(
        "SELECT sku, title, shop, price_vnd, prev_price_vnd FROM products "
        "WHERE prev_price_vnd IS NOT NULL AND prev_price_vnd > 0 "
        "AND ABS(price_vnd - prev_price_vnd) * 1.0 / prev_price_vnd >= 0.15")
    for p in price_rows:
        affected = db.query_one(
            "SELECT COUNT(*) AS c FROM tasks WHERE shop_name = ? "
            "AND status IN ('pending','accepted','picking','delivering')", (p["shop"],))
        pct = round(abs(p["price_vnd"] - p["prev_price_vnd"]) * 100.0 / p["prev_price_vnd"])
        created += db.execute_rowcount(
            sql, ("price_change", "info", p["sku"],
                  f"{p['shop']} 的 {p['title']} 价格由 ¥{p['prev_price_vnd']} 变为 "
                  f"¥{p['price_vnd']}（波动 {pct}%），本店关联在途订单 {affected['c']} 单，"
                  f"建议同步核对配送费与代收金额"))

    return created


def list_alerts(status=None, limit=50):
    sql = "SELECT * FROM ops_alerts WHERE 1=1"
    params = []
    if status and status != "all":
        sql += " AND status = ?"
        params.append(status)
    sql += " ORDER BY CASE level WHEN 'high' THEN 0 WHEN 'warn' THEN 1 ELSE 2 END, id DESC LIMIT ?"
    params.append(limit)
    return db.query_all(sql, tuple(params))


def handle_alert(alert_id):
    row = db.query_one("SELECT * FROM ops_alerts WHERE id = ?", (alert_id,))
    if not row:
        return None
    db.execute("UPDATE ops_alerts SET status = 'handled' WHERE id = ?", (alert_id,))
    row["status"] = "handled"
    return row


def client_log(payload):
    db.execute(
        "INSERT INTO client_logs(level, message, url, ua, detail) VALUES (?,?,?,?,?)",
        (payload.get("level", "info"), str(payload.get("message", ""))[:500],
         str(payload.get("url", ""))[:300], str(payload.get("ua", ""))[:300],
         str(payload.get("detail", ""))[:1000]),
    )


def recent_client_logs(limit=20):
    return db.query_all(
        "SELECT * FROM client_logs ORDER BY id DESC LIMIT ?", (limit,))
