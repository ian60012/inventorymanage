"""
数据库结构升级：在保留现有数据的前提下，为旧库添加 v2 新增的列和表。
SQLite 的 create_all() 不会给已有表加列，需在此用 ALTER TABLE 补上。
使用 Python 内置 sqlite3 直接操作数据库文件，确保 ALTER 立即落盘，避免与 SQLAlchemy 连接混用导致未生效。
"""
import sqlite3


# items 表 v2 新增列：(列名, SQLite 类型, 默认值表达式，用于 ALTER)
ITEMS_V2_COLUMNS = [
    ('max_daily_usage', 'REAL', None),
    ('avg_daily_usage', 'REAL', None),
    ('max_lead_time_days', 'INTEGER', None),
    ('avg_lead_time_days', 'INTEGER', None),
    ('packs_per_case', 'INTEGER', '1'),
]


def _sqlite_uri_to_path(uri):
    """从 SQLAlchemy sqlite URI 解析出路径。sqlite:////app/data/inventory.db -> /app/data/inventory.db"""
    uri = uri.split('?')[0].strip()
    if not uri.startswith('sqlite:///'):
        return None
    # 去掉前缀 sqlite:/// 得到 path（可能为 /app/data/xx 或 data/xx）
    path = uri[len('sqlite:///'):]
    return path


def upgrade_sqlite_file(db_path):
    """对 SQLite 数据库文件执行 v2 结构升级（直接写文件，不依赖 SQLAlchemy）"""
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='items'")
        if cur.fetchone() is None:
            return  # 表不存在，交给 create_all
        cur = conn.execute("PRAGMA table_info(items)")
        existing = [row[1] for row in cur]
        for col_name, col_type, default in ITEMS_V2_COLUMNS:
            if col_name in existing:
                continue
            default_clause = f" DEFAULT {default}" if default else ""
            sql = f"ALTER TABLE items ADD COLUMN {col_name} {col_type}{default_clause}"
            conn.execute(sql)
        conn.commit()
    finally:
        conn.close()


# v3: 库区、按库区库存、出入库单、挪库
def upgrade_sqlite_v3(db_path):
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='items'")
        if cur.fetchone() is None:
            return
        # 新表
        if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='item_zone_inventory'").fetchone() is None:
            conn.execute("""
                CREATE TABLE item_zone_inventory (
                    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                    item_id INTEGER NOT NULL,
                    location_id INTEGER NOT NULL,
                    book_qty_case INTEGER DEFAULT 0,
                    book_qty_inner INTEGER DEFAULT 0,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(item_id) REFERENCES items (id),
                    FOREIGN KEY(location_id) REFERENCES locations (id),
                    UNIQUE (item_id, location_id)
                )
            """)
        if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='in_out_docs'").fetchone() is None:
            conn.execute("""
                CREATE TABLE in_out_docs (
                    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                    doc_no VARCHAR(80) NOT NULL UNIQUE,
                    doc_type VARCHAR(10) NOT NULL,
                    location_id INTEGER NOT NULL,
                    doc_date DATE NOT NULL,
                    invoice_number VARCHAR(120),
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    created_by_id INTEGER,
                    FOREIGN KEY(location_id) REFERENCES locations (id),
                    FOREIGN KEY(created_by_id) REFERENCES users (id)
                )
            """)
        if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='in_out_lines'").fetchone() is None:
            conn.execute("""
                CREATE TABLE in_out_lines (
                    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                    doc_id INTEGER NOT NULL,
                    item_id INTEGER NOT NULL,
                    qty_case INTEGER DEFAULT 0,
                    qty_inner INTEGER DEFAULT 0,
                    notes TEXT,
                    FOREIGN KEY(doc_id) REFERENCES in_out_docs (id),
                    FOREIGN KEY(item_id) REFERENCES items (id)
                )
            """)
        if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='stock_transfers'").fetchone() is None:
            conn.execute("""
                CREATE TABLE stock_transfers (
                    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                    item_id INTEGER NOT NULL,
                    from_location_id INTEGER NOT NULL,
                    to_location_id INTEGER NOT NULL,
                    qty_case INTEGER DEFAULT 0,
                    qty_inner INTEGER DEFAULT 0,
                    notes TEXT,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    user_id INTEGER,
                    FOREIGN KEY(item_id) REFERENCES items (id),
                    FOREIGN KEY(from_location_id) REFERENCES locations (id),
                    FOREIGN KEY(to_location_id) REFERENCES locations (id),
                    FOREIGN KEY(user_id) REFERENCES users (id)
                )
            """)
        # stock_movements 新增列
        cur = conn.execute("PRAGMA table_info(stock_movements)")
        existing_sm = [row[1] for row in cur]
        for col, typ in [('location_id', 'INTEGER'), ('in_out_doc_id', 'INTEGER')]:
            if col not in existing_sm:
                conn.execute(f"ALTER TABLE stock_movements ADD COLUMN {col} {typ}")
        # stocktake_plans 新增列
        cur = conn.execute("PRAGMA table_info(stocktake_plans)")
        existing_sp = [row[1] for row in cur]
        if 'location_id' not in existing_sp:
            conn.execute("ALTER TABLE stocktake_plans ADD COLUMN location_id INTEGER")
        conn.commit()
    finally:
        conn.close()


# v4: 库区封存合并记录
def upgrade_sqlite_v4(db_path):
    conn = sqlite3.connect(db_path)
    try:
        if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='zone_archive_records'").fetchone() is None:
            conn.execute("""
                CREATE TABLE zone_archive_records (
                    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                    from_location_id INTEGER NOT NULL,
                    to_location_id INTEGER NOT NULL,
                    archived_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    archived_by_id INTEGER,
                    details TEXT,
                    FOREIGN KEY(from_location_id) REFERENCES locations (id),
                    FOREIGN KEY(to_location_id) REFERENCES locations (id),
                    FOREIGN KEY(archived_by_id) REFERENCES users (id)
                )
            """)
        conn.commit()
    finally:
        conn.close()


def run_upgrade(engine):
    """根据数据库类型执行升级（目前仅处理 SQLite）"""
    url = str(engine.url)
    if 'sqlite' not in url:
        return
    db_path = _sqlite_uri_to_path(url)
    if not db_path:
        return
    upgrade_sqlite_file(db_path)
    upgrade_sqlite_v3(db_path)
    upgrade_sqlite_v4(db_path)
