from flask import Flask, jsonify, request
from config import Config, APP_VERSION
from pathlib import Path
from extensions import db, login_manager
import os

app = Flask(__name__)
app.config.from_object(Config)

# 供模板中显示版本，便于确认部署的是新代码（v2.0 含出入库、最低库存、仪表板等）
@app.context_processor
def inject_app_version():
    return {'app_version': APP_VERSION}

# Ensure data directory exists
upload_folder = Path(app.config['UPLOAD_FOLDER'])
upload_folder.mkdir(parents=True, exist_ok=True)

# Ensure database directory exists
db_uri = app.config['SQLALCHEMY_DATABASE_URI']
if db_uri.startswith('sqlite:///'):
    # 提取数据库文件路径
    db_file_path = db_uri.replace('sqlite:///', '')
    db_dir = Path(db_file_path).parent
    if db_dir:
        db_dir.mkdir(parents=True, exist_ok=True)

# Initialize extensions
db.init_app(app)
login_manager.init_app(app)
login_manager.login_view = 'auth.login'
login_manager.login_message = '请先登录'


@login_manager.unauthorized_handler
def _unauthorized():
    if request.path.startswith('/api/'):
        return jsonify({'error': {'code': 'unauthorized', 'message': '请先登录'}}), 401
    from flask import flash, redirect, url_for
    flash(login_manager.login_message, 'error')
    return redirect(url_for('auth.login', next=request.url))

# Import models (must be after db initialization)
from models import (
    Item, ItemInventory, ItemZoneInventory, StockMovement,
    InOutDoc, InOutLine, StockTransfer,
    StocktakePlan, StocktakeLine, Location, AuditLog, User,
    ZoneArchiveRecord,
    RawItem, RawItemInventory, RawInOutDoc, RawInOutLine,
    RawStockMovement, RawStocktakePlan, RawStocktakeLine,
)

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# Import routes
from routes import main, admin, auth, raw_material, sku_tags, api

# Register blueprints
app.register_blueprint(main.bp)
app.register_blueprint(admin.bp, url_prefix='/admin')
app.register_blueprint(auth.bp, url_prefix='/auth')
app.register_blueprint(raw_material.bp, url_prefix='/admin/raw-materials')
app.register_blueprint(sku_tags.bp, url_prefix='/admin/sku-tags')
app.register_blueprint(api.bp, url_prefix='/api/v1')


@app.errorhandler(404)
def _not_found(e):
    if request.path.startswith('/api/'):
        return jsonify({'error': {'code': 'not_found', 'message': '资源不存在'}}), 404
    return e.get_response()


@app.errorhandler(405)
def _method_not_allowed(e):
    if request.path.startswith('/api/'):
        return jsonify({'error': {'code': 'method_not_allowed', 'message': '方法不允许'}}), 405
    return e.get_response()

# Register Jinja2 filters for timezone conversion
from utils.timezone_utils import format_datetime_melbourne
app.jinja_env.filters['melbourne_time'] = format_datetime_melbourne

# Initialize database
with app.app_context():
    db.create_all()
    # 旧库升级：为已有 items 表添加 v2 新增列（SQLite 下 create_all 不会加列）
    try:
        from utils.db_migrate import run_upgrade
        run_upgrade(db.engine)
    except Exception as e:
        import traceback
        print(f"⚠ 数据库结构升级跳过或失败: {e}")
        traceback.print_exc()
    # 为已有 Item 补建 ItemInventory（若不存在）
    for item in Item.query.all():
        inv = ItemInventory.query.filter_by(item_id=item.id).first()
        if inv is None:
            db.session.add(ItemInventory(item_id=item.id, book_qty_case=0, book_qty_inner=0))
    # 为已有 RawItem 补建 RawItemInventory（若不存在）
    for raw_item in RawItem.query.all():
        rinv = RawItemInventory.query.filter_by(item_id=raw_item.id).first()
        if rinv is None:
            db.session.add(RawItemInventory(item_id=raw_item.id, quantity=0))
    db.session.commit()

    # v3: 种子库区（若不存在）并将现有总账迁移到默认库区 HQ Freezer
    _default_zone_names = ['室內凍庫', '外凍櫃', '悉尼倉庫', '試吃庫', 'HQ Freezer']
    for name in _default_zone_names:
        if Location.query.filter_by(name=name).first() is None:
            db.session.add(Location(name=name, is_active=True))
    db.session.commit()
    default_zone = Location.query.filter_by(name='HQ Freezer').first()
    if default_zone:
        for inv in ItemInventory.query.all():
            zi = ItemZoneInventory.query.filter_by(item_id=inv.item_id, location_id=default_zone.id).first()
            if zi is None:
                zi = ItemZoneInventory(
                    item_id=inv.item_id,
                    location_id=default_zone.id,
                    book_qty_case=inv.book_qty_case,
                    book_qty_inner=inv.book_qty_inner,
                )
                db.session.add(zi)
        db.session.commit()
    
    # Check for first-run import
    if Item.query.count() == 0:
        initial_file = app.config['INITIAL_STOCKTAKE_FILE']
        if initial_file.exists():
            from utils.excel_importer import import_initial_stocktake
            try:
                import_initial_stocktake(str(initial_file), create_plan=False)
                print(f"✓ 首次启动：已从 {initial_file} 导入初始产品列表")
            except Exception as e:
                print(f"⚠ 首次启动导入失败: {e}")

if __name__ == '__main__':
    # 从环境变量获取配置，Docker环境使用0.0.0.0，开发环境可以使用127.0.0.1
    debug_mode = os.environ.get('FLASK_ENV') != 'production'
    host = os.environ.get('FLASK_HOST', '0.0.0.0')
    port = int(os.environ.get('FLASK_PORT', 8765))
    
    app.run(debug=debug_mode, host=host, port=port)

