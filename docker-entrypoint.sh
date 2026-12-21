#!/bin/sh
set -e

echo "检查数据目录..."
mkdir -p /app/data
chmod 755 /app/data

echo "检查数据库结构..."
python /app/scripts/migrate_sqlite_v2.py

echo "启动应用..."
exec python app.py
