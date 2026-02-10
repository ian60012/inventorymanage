# Docker 部署指南

本指南说明如何在 NAS 中使用 Docker 部署库存管理系统。

**当前版本功能概览**：产品主表与盘点、Excel 导入、**出入库记录**（驱动当前账面）、**最低库存预警**（安全库存公式）、**手动调整账面**、**仪表板**（预警、最近流水、最近盘点、快捷操作）。详见项目根目录 `README.md`。

## 前置要求

- Docker 和 Docker Compose 已安装
- NAS 支持 Docker（如 Synology DSM、QNAP QTS 等）

## 快速开始

### 1. 准备文件

确保以下文件在项目目录中：
- `Dockerfile`
- `docker-compose.yml`
- `docker-entrypoint.sh`
- `requirements.txt`
- 所有应用代码文件

### 2. 配置环境变量（可选）

创建 `.env` 文件（可选）：

```env
SECRET_KEY=your-secret-key-here
DATABASE_URL=sqlite:///data/inventory.db
FLASK_ENV=production
FLASK_HOST=0.0.0.0
FLASK_PORT=8765
```

### 3. 构建和启动

#### 方法一：使用 Docker Compose（推荐）

```bash
# 构建镜像
docker-compose build

# 启动服务
docker-compose up -d

# 查看日志
docker-compose logs -f

# 停止服务
docker-compose down
```

#### 方法二：使用 Docker 命令

```bash
# 构建镜像
docker build -t inventorymanage:latest .

# 运行容器
docker run -d \
  --name inventorymanage \
  -p 8765:8765 \
  -v $(pwd)/data:/app/data \
  -e SECRET_KEY=your-secret-key \
  --restart unless-stopped \
  inventorymanage:latest
```

## NAS 特定配置

### Synology DSM

1. 打开 **Docker** 应用
2. 进入 **镜像** 标签，点击 **添加** > **从文件添加**
3. 选择项目目录，上传 `Dockerfile` 和相关文件
4. 或者使用 **终端机** 执行 `docker-compose up -d`

### QNAP QTS

1. 打开 **Container Station**
2. 使用 **创建** 功能，选择 **docker-compose.yml**
3. 或者使用 SSH 连接到 NAS，执行 `docker-compose up -d`

## 数据持久化

数据存储在 `./data` 目录中，包括：
- `inventory.db` - SQLite 数据库（含产品、账面、出入库流水、盘点计划等）
- `盘点模板.xlsx` - 初始导入文件（可选）
- 上传的 Excel 文件

确保该目录有正确的权限：
```bash
chmod -R 755 data/
```

## 端口配置

默认端口：**8765**

如需修改端口，编辑 `docker-compose.yml`：
```yaml
ports:
  - "8080:8765"  # 将外部端口改为8080
```

## 环境变量

| 变量名 | 说明 | 默认值 |
|--------|------|--------|
| `SECRET_KEY` | Flask密钥 | `dev-secret-key-change-in-production` |
| `DATABASE_URL` | 数据库连接 | `sqlite:///data/inventory.db` |
| `FLASK_ENV` | 运行环境 | `production` |
| `FLASK_HOST` | 监听地址 | `0.0.0.0` |
| `FLASK_PORT` | 监听端口 | `8765` |

## 访问应用

启动后，在浏览器中访问：
```
http://your-nas-ip:8765
```

默认账号：
- 管理员：`admin` / `FDCS0536inv`
- 操作员：`operator` / `operator123`

## 更新应用

**重要**：代码更新后必须**重新构建镜像**再启动，否则容器里跑的仍是旧代码，新功能不会出现。

```bash
# 停止容器
docker-compose down

# 拉取最新代码（如果使用 git）
git pull

# 必须重新构建镜像（否则功能不会更新）
docker-compose build --no-cache

# 启动
docker-compose up -d
```

**如何确认新代码已生效**：登录后看页面顶部导航栏，若显示 **v2.0**，说明已部署含「出入库、最低库存预警、仪表板」等的新版本；若没有版本号或仍是旧界面，说明还在跑旧镜像，请按上面步骤重新 `build` 再 `up`。

**数据库变更说明**：新版本可能会增加数据库表（如 `item_inventory`、`stock_movements`）或 Item 表字段。应用在启动时会自动执行 `db.create_all()`，**无需手动迁移**。数据目录 `./data` 中的现有 `inventory.db` 会被保留，新表/新字段会自动创建；首次启动后也会为已有产品补建账面记录（`ItemInventory`）。

## 查看日志

```bash
# 使用 docker-compose
docker-compose logs -f

# 或使用 docker
docker logs -f inventorymanage
```

## 备份数据

备份 `data` 目录：
```bash
# 停止容器
docker-compose down

# 备份数据目录
tar -czf inventory_backup_$(date +%Y%m%d).tar.gz data/

# 重启容器
docker-compose up -d
```

## 故障排除

### 部署后功能没有更新

1. **必须重新构建镜像**：只执行 `docker-compose up -d` 或 `restart` 不会加载新代码。请执行：
   ```bash
   docker-compose down
   docker-compose build --no-cache
   docker-compose up -d
   ```
2. **确认版本**：登录后看顶部导航栏是否显示 **v2.0**。若没有，说明仍在跑旧镜像。
3. **浏览器**：强制刷新页面（Ctrl+F5 或 Cmd+Shift+R），避免看到旧页面缓存。

### 容器无法启动

1. 检查日志：`docker-compose logs`
2. 检查端口是否被占用：`netstat -tuln | grep 8765`
3. 检查数据目录权限

### 数据库错误

1. 确保 `data` 目录存在且有写权限
2. **升级到 v2 后报错 `no such column: items.max_daily_usage`**：说明旧库缺少新列。当前版本在**容器启动时**会先执行 `scripts/migrate_sqlite_v2.py`（为 `items` 表添加新列），再执行 init_db 和 app。请务必**重新构建镜像**（`docker-compose build --no-cache`）并确保镜像内包含 `scripts/migrate_sqlite_v2.py` 和更新后的 `docker-entrypoint.sh`。若仍报错，可备份后删库让系统重建：
   ```bash
   # 备份
   cp data/inventory.db data/inventory.db.bak
   rm data/inventory.db
   docker-compose up -d
   ```
   重建后需重新导入 Excel 或重新初始化数据。

### 时区问题

容器默认使用 UTC 时区。如需修改，在 `docker-compose.yml` 中添加：
```yaml
environment:
  - TZ=Australia/Melbourne
```

## 安全建议

1. **修改默认密码**：首次登录后立即修改管理员密码
2. **使用强密钥**：设置复杂的 `SECRET_KEY`
3. **限制访问**：使用 NAS 防火墙限制访问端口
4. **使用 HTTPS**：在生产环境中配置反向代理（如 Nginx）启用 HTTPS

## 性能优化

对于大型部署，建议：
1. 使用 PostgreSQL 或 MySQL 替代 SQLite
2. 配置反向代理（Nginx）
3. 使用 Gunicorn 作为 WSGI 服务器

修改 `Dockerfile` 使用 Gunicorn：
```dockerfile
RUN pip install gunicorn
CMD ["gunicorn", "-w", "4", "-b", "0.0.0.0:8765", "app:app"]
```

