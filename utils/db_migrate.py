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


# v5: 原材料模組 7 張新表
def upgrade_sqlite_v5(db_path):
    conn = sqlite3.connect(db_path)
    try:
        # raw_items
        if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='raw_items'").fetchone() is None:
            conn.execute("""
                CREATE TABLE raw_items (
                    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                    item_code VARCHAR(100) NOT NULL UNIQUE,
                    name VARCHAR(200) NOT NULL,
                    spec VARCHAR(200),
                    unit VARCHAR(20) DEFAULT 'kg',
                    safety_stock REAL,
                    is_active BOOLEAN DEFAULT 1,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS ix_raw_items_item_code ON raw_items (item_code)")

        # raw_item_inventory
        if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='raw_item_inventory'").fetchone() is None:
            conn.execute("""
                CREATE TABLE raw_item_inventory (
                    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                    item_id INTEGER NOT NULL UNIQUE,
                    quantity REAL DEFAULT 0,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(item_id) REFERENCES raw_items (id)
                )
            """)

        # raw_in_out_docs
        if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='raw_in_out_docs'").fetchone() is None:
            conn.execute("""
                CREATE TABLE raw_in_out_docs (
                    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                    doc_no VARCHAR(120) NOT NULL UNIQUE,
                    doc_type VARCHAR(10) NOT NULL,
                    doc_date DATE NOT NULL,
                    notes TEXT,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    created_by_id INTEGER,
                    FOREIGN KEY(created_by_id) REFERENCES users (id)
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS ix_raw_in_out_docs_doc_no ON raw_in_out_docs (doc_no)")
            conn.execute("CREATE INDEX IF NOT EXISTS ix_raw_in_out_docs_created_at ON raw_in_out_docs (created_at)")

        # raw_in_out_lines
        if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='raw_in_out_lines'").fetchone() is None:
            conn.execute("""
                CREATE TABLE raw_in_out_lines (
                    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                    doc_id INTEGER NOT NULL,
                    item_id INTEGER NOT NULL,
                    quantity REAL DEFAULT 0,
                    notes TEXT,
                    FOREIGN KEY(doc_id) REFERENCES raw_in_out_docs (id),
                    FOREIGN KEY(item_id) REFERENCES raw_items (id)
                )
            """)

        # raw_stock_movements
        if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='raw_stock_movements'").fetchone() is None:
            conn.execute("""
                CREATE TABLE raw_stock_movements (
                    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                    item_id INTEGER NOT NULL,
                    movement_type VARCHAR(20) NOT NULL,
                    quantity REAL DEFAULT 0,
                    notes TEXT,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    user_id INTEGER,
                    in_out_doc_id INTEGER,
                    FOREIGN KEY(item_id) REFERENCES raw_items (id),
                    FOREIGN KEY(user_id) REFERENCES users (id),
                    FOREIGN KEY(in_out_doc_id) REFERENCES raw_in_out_docs (id)
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS ix_raw_stock_movements_created_at ON raw_stock_movements (created_at)")

        # raw_stocktake_plans
        if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='raw_stocktake_plans'").fetchone() is None:
            conn.execute("""
                CREATE TABLE raw_stocktake_plans (
                    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                    name VARCHAR(200) NOT NULL,
                    scope_text TEXT,
                    base_date DATE,
                    status VARCHAR(20) DEFAULT 'draft',
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    created_by_id INTEGER,
                    FOREIGN KEY(created_by_id) REFERENCES users (id)
                )
            """)

        # raw_stocktake_lines
        if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='raw_stocktake_lines'").fetchone() is None:
            conn.execute("""
                CREATE TABLE raw_stocktake_lines (
                    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                    plan_id INTEGER NOT NULL,
                    item_id INTEGER NOT NULL,
                    book_qty REAL DEFAULT 0,
                    counted_qty REAL,
                    notes TEXT,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(plan_id) REFERENCES raw_stocktake_plans (id),
                    FOREIGN KEY(item_id) REFERENCES raw_items (id)
                )
            """)

        conn.commit()
    finally:
        conn.close()


# v6: raw_items 新增安全库存计算参数（4 列）
def upgrade_sqlite_v6(db_path):
    conn = sqlite3.connect(db_path)
    try:
        if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='raw_items'").fetchone() is None:
            return  # 表不存在，交给 create_all
        cur = conn.execute("PRAGMA table_info(raw_items)")
        existing = [row[1] for row in cur]
        new_cols = [
            ('max_daily_usage', 'REAL', None),
            ('avg_daily_usage', 'REAL', None),
            ('max_lead_time_days', 'INTEGER', None),
            ('avg_lead_time_days', 'INTEGER', None),
        ]
        for col_name, col_type, default in new_cols:
            if col_name in existing:
                continue
            default_clause = f" DEFAULT {default}" if default else ""
            conn.execute(f"ALTER TABLE raw_items ADD COLUMN {col_name} {col_type}{default_clause}")
        conn.commit()
    finally:
        conn.close()


# v7: 出入库单草稿状态（成品 + 原材料）
_DOC_STATUS_COLUMNS = [
    ('status', "VARCHAR(20) DEFAULT 'posted'"),
    ('updated_at', 'DATETIME'),
    ('posted_at', 'DATETIME'),
    ('posted_by_id', 'INTEGER'),
]


def _table_columns(conn, table_name):
    cur = conn.execute(f"PRAGMA table_info({table_name})")
    return [row[1] for row in cur]


def _ensure_doc_status_columns(conn, table_name):
    """为已有出入库单表补上草稿相关列，并把历史单据标为已过账。"""
    if conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone() is None:
        return
    existing = _table_columns(conn, table_name)
    for col_name, col_def in _DOC_STATUS_COLUMNS:
        if col_name not in existing:
            conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_def}")
    conn.execute(
        f"UPDATE {table_name} SET status = 'posted' "
        f"WHERE status IS NULL OR TRIM(status) = ''"
    )
    conn.execute(
        f"UPDATE {table_name} SET posted_at = created_at "
        f"WHERE (posted_at IS NULL) AND (status = 'posted' OR status IS NULL)"
    )
    conn.execute(
        f"UPDATE {table_name} SET updated_at = created_at WHERE updated_at IS NULL"
    )
    conn.execute(
        f"CREATE INDEX IF NOT EXISTS ix_{table_name}_status ON {table_name} (status)"
    )


def upgrade_sqlite_v7(db_path):
    """出入库单草稿工作流：新增 status / posted_at 等列，历史单据一律视为已过账。"""
    conn = sqlite3.connect(db_path)
    try:
        _ensure_doc_status_columns(conn, 'in_out_docs')
        _ensure_doc_status_columns(conn, 'raw_in_out_docs')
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
    upgrade_sqlite_v5(db_path)
    upgrade_sqlite_v6(db_path)
    upgrade_sqlite_v7(db_path)
