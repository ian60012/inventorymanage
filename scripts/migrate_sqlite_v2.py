#!/usr/bin/env python3
"""
独立迁移脚本：在启动应用前为旧版 SQLite 的 items 表添加 v2 新增列。
仅使用 os.environ 和 sqlite3，不导入 Flask/app，供 docker-entrypoint 在 init_db 之前执行。
"""
import os
import sqlite3
import sys

# 从环境变量读取数据库 URL（与 config.py / docker-compose 一致）
DATABASE_URL = os.environ.get('DATABASE_URL', 'sqlite:////app/data/inventory.db')
if not DATABASE_URL.strip().startswith('sqlite:///'):
    sys.exit(0)  # 非 SQLite，跳过

# 解析路径：sqlite:////app/data/inventory.db -> /app/data/inventory.db
db_path = DATABASE_URL.split('?')[0].strip()[len('sqlite:///'):]
if not db_path.startswith('/'):
    # 相对路径，相对于当前工作目录
    db_path = os.path.join(os.getcwd(), db_path)

if not os.path.exists(db_path):
    sys.exit(0)  # 库文件不存在，交给 create_all 创建

conn = sqlite3.connect(db_path)
try:
    cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='items'")
    if cur.fetchone() is None:
        sys.exit(0)
    cur = conn.execute("PRAGMA table_info(items)")
    existing = [row[1] for row in cur]
    columns_to_add = [
        ('max_daily_usage', 'REAL', None),
        ('avg_daily_usage', 'REAL', None),
        ('max_lead_time_days', 'INTEGER', None),
        ('avg_lead_time_days', 'INTEGER', None),
        ('packs_per_case', 'INTEGER', '1'),
    ]
    for col_name, col_type, default in columns_to_add:
        if col_name in existing:
            continue
        default_clause = f" DEFAULT {default}" if default else ""
        sql = f"ALTER TABLE items ADD COLUMN {col_name} {col_type}{default_clause}"
        conn.execute(sql)
    conn.commit()
    print("✓ 数据库结构已升级（items 表已添加 v2 列）")
finally:
    conn.close()

# 出入库单草稿列：与 app.py 启动时的 run_upgrade 保持一致，Docker 启动即可幂等补列
try:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from utils.db_migrate import upgrade_sqlite_v7
    upgrade_sqlite_v7(db_path)
    print("✓ 数据库结构已升级（出入库单草稿状态列）")
except Exception as e:
    print(f"⚠ 出入库单草稿结构升级跳过或失败: {e}")
