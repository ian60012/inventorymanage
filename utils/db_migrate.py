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


def run_upgrade(engine):
    """根据数据库类型执行升级（目前仅处理 SQLite）"""
    url = str(engine.url)
    if 'sqlite' not in url:
        return
    db_path = _sqlite_uri_to_path(url)
    if not db_path:
        return
    upgrade_sqlite_file(db_path)
