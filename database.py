"""SQLite 数据访问层：建表、连接、通用查询。"""
import os
import sqlite3

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS riders (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    phone         TEXT NOT NULL UNIQUE,
    password      TEXT NOT NULL,
    vehicle       TEXT DEFAULT '电动车',
    role          TEXT DEFAULT 'rider',
    status        TEXT DEFAULT 'online',
    token         TEXT,
    created_at    TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS customers (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    phone         TEXT NOT NULL,
    address       TEXT NOT NULL,
    district      TEXT NOT NULL,
    lat           REAL NOT NULL,
    lng           REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    order_no      TEXT NOT NULL UNIQUE,
    customer_id   INTEGER NOT NULL,
    rider_id      INTEGER,
    status        TEXT NOT NULL DEFAULT 'pending',
    goods         TEXT,
    weight_kg     REAL DEFAULT 1.0,
    cod_vnd       INTEGER DEFAULT 0,
    fee_vnd       INTEGER DEFAULT 0,
    note          TEXT,
    created_at    TEXT DEFAULT (datetime('now','localtime')),
    deadline      TEXT,
    accepted_at   TEXT,
    delivered_at  TEXT,
    shop_name     TEXT,
    shop_addr     TEXT,
    shop_lat      REAL,
    shop_lng      REAL,
    items         TEXT,
    FOREIGN KEY (customer_id) REFERENCES customers(id)
);

CREATE TABLE IF NOT EXISTS locations (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    rider_id      INTEGER NOT NULL,
    task_id       INTEGER,
    lat           REAL NOT NULL,
    lng           REAL NOT NULL,
    accuracy      REAL,
    speed         REAL,
    source        TEXT DEFAULT 'gps',
    client_id     TEXT UNIQUE,
    device_ts     INTEGER,
    server_ts     TEXT DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_loc_task ON locations(task_id, id);

CREATE TABLE IF NOT EXISTS route_history (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id       INTEGER,
    rider_id      INTEGER,
    district      TEXT,
    points        TEXT NOT NULL,
    distance_m    INTEGER,
    duration_s    INTEGER,
    created_at    TEXT DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_route_district ON route_history(district);

CREATE TABLE IF NOT EXISTS products (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    sku             TEXT NOT NULL UNIQUE,
    title           TEXT NOT NULL,
    shop            TEXT,
    category        TEXT,
    brand           TEXT,
    price_vnd       INTEGER,
    prev_price_vnd  INTEGER,
    sold_count      INTEGER DEFAULT 0,
    promo           TEXT,
    keywords        TEXT,
    confidence      REAL DEFAULT 0,
    extract_mode    TEXT,
    raw_title       TEXT,
    url             TEXT,
    first_crawled_at TEXT,
    last_crawled_at TEXT,
    crawl_count     INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS ops_alerts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    type          TEXT NOT NULL,
    level         TEXT DEFAULT 'warn',
    ref           TEXT,
    message       TEXT NOT NULL,
    status        TEXT DEFAULT 'open',
    created_at    TEXT DEFAULT (datetime('now','localtime')),
    UNIQUE(type, ref)
);

CREATE TABLE IF NOT EXISTS crawl_runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at    TEXT,
    finished_at   TEXT,
    pages         INTEGER DEFAULT 0,
    items         INTEGER DEFAULT 0,
    status        TEXT DEFAULT 'running',
    detail        TEXT
);

CREATE TABLE IF NOT EXISTS client_logs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    level         TEXT,
    message       TEXT,
    url           TEXT,
    ua            TEXT,
    detail        TEXT,
    created_at    TEXT DEFAULT (datetime('now','localtime'))
);
"""


def get_conn():
    os.makedirs(config.DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = get_conn()
    try:
        conn.executescript(SCHEMA)
        # 老库补列：取货商家信息（新增字段，忽略已存在的情况）
        for col, decl in (("shop_name", "TEXT"), ("shop_addr", "TEXT"),
                          ("shop_lat", "REAL"), ("shop_lng", "REAL"),
                          ("items", "TEXT")):
            try:
                conn.execute(f"ALTER TABLE tasks ADD COLUMN {col} {decl}")
            except Exception:
                pass
        # 老库补列：账号角色（rider 骑手 / admin 管理员）
        try:
            conn.execute("ALTER TABLE riders ADD COLUMN role TEXT DEFAULT 'rider'")
        except Exception:
            pass
        conn.execute("UPDATE riders SET role = 'rider' WHERE role IS NULL OR role = ''")
        conn.commit()
    finally:
        conn.close()


def query_all(sql, params=()):
    conn = get_conn()
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def query_one(sql, params=()):
    conn = get_conn()
    try:
        row = conn.execute(sql, params).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def execute(sql, params=()):
    conn = get_conn()
    try:
        cur = conn.execute(sql, params)
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def execute_rowcount(sql, params=()):
    """返回受影响行数，用于 INSERT OR IGNORE 判断是否真的写入。"""
    conn = get_conn()
    try:
        cur = conn.execute(sql, params)
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()
