#!/bin/sh
set -e

# 确保数据目录存在且有正确的权限
echo "检查数据目录..."
mkdir -p /app/data
chmod 755 /app/data

# 旧库升级：为 items 表添加 v2 新增列（必须在 init_db 之前，避免 app 导入时查表报错）
echo "检查数据库结构..."
python /app/scripts/migrate_sqlite_v2.py

# 初始化数据库（建表、默认用户）
echo "初始化数据库..."
python init_db.py

# 启动应用
echo "启动应用..."
exec python app.py

