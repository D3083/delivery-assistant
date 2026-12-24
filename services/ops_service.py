"""运营数据服务：订单汇总、履约异常提醒、日志。"""
from datetime import datetime

import database as db


def _today():
    return datetime.now().strftime("%Y-%m-%d")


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
        "SELECT order_no, cod_vnd FROM tasks WHERE cod_vnd >= 500000 "
        "AND status IN ('accepted','picking','delivering')")
    for t in cod_rows:
        created += db.execute_rowcount(
            sql, ("cod_high", "warn", t["order_no"],
                  f"订单 {t['order_no']} 代收货款 {t['cod_vnd']}₫ 偏高，建议二次确认"))

    price_rows = db.query_all(
        "SELECT sku, title, price_vnd, prev_price_vnd FROM products "
        "WHERE prev_price_vnd IS NOT NULL AND prev_price_vnd > 0 "
        "AND ABS(price_vnd - prev_price_vnd) * 1.0 / prev_price_vnd >= 0.15")
    for p in price_rows:
        created += db.execute_rowcount(
            sql, ("price_change", "info", p["sku"],
                  f"{p['title']} 价格由 {p['prev_price_vnd']}₫ 变为 {p['price_vnd']}₫，波动超过 15%"))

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
