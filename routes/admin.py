"""
管理员路由
"""
from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, current_app, send_file
from flask_login import login_required, current_user
from werkzeug.utils import secure_filename
from extensions import db
from models import Item, ItemInventory, StockMovement, AuditLog, StocktakePlan, StocktakeLine, Location, User
from datetime import datetime, date
from utils.excel_importer import import_items_from_excel
from utils.template_generator import generate_import_template
from utils.stocktake_exporter import export_stocktake_to_excel
from utils.inventory_helpers import get_or_create_item_inventory, apply_movement
from pathlib import Path
import os

bp = Blueprint('admin', __name__)

def admin_required(f):
    """装饰器：要求管理员权限"""
    from functools import wraps
    @wraps(f)
    @login_required
    def decorated_function(*args, **kwargs):
        if not current_user.is_admin():
            flash('需要管理员权限', 'error')
            return redirect(url_for('main.dashboard'))
        return f(*args, **kwargs)
    return decorated_function

# ========== 开设账户（仅 Admin）==========

@bp.route('/users')
@admin_required
def users_list():
    """用户列表（仅管理员）"""
    users = User.query.order_by(User.id).all()
    return render_template('admin/users_list.html', users=users)

@bp.route('/users/new', methods=['GET', 'POST'])
@admin_required
def create_user():
    """开设账户：创建新用户并选择权限（仅管理员）"""
    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        email = (request.form.get('email') or '').strip()
        password = request.form.get('password') or ''
        role = request.form.get('role') or 'user'
        if not username:
            flash('请填写用户名', 'error')
            return redirect(url_for('admin.create_user'))
        if not email:
            flash('请填写邮箱', 'error')
            return redirect(url_for('admin.create_user'))
        if len(password) < 6:
            flash('密码至少 6 位', 'error')
            return redirect(url_for('admin.create_user'))
        if role not in ('admin', 'manager', 'user'):
            role = 'user'
        if User.query.filter_by(username=username).first():
            flash(f'用户名 "{username}" 已存在', 'error')
            return redirect(url_for('admin.create_user'))
        if User.query.filter_by(email=email).first():
            flash(f'邮箱 "{email}" 已被使用', 'error')
            return redirect(url_for('admin.create_user'))
        user = User(username=username, email=email, role=role)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        flash(f'已开设账户：{username}（{role}）', 'success')
        return redirect(url_for('admin.users_list'))
    return render_template('admin/create_user.html')

# ========== 库位（盘点需要产品+库位才能添加行）==========

@bp.route('/locations')
@login_required
def locations_list():
    """库位列表（经理可管理，普通用户可查看）"""
    locations = Location.query.filter_by(is_active=True).order_by(Location.name).all()
    return render_template('admin/locations_list.html', locations=locations)

@bp.route('/locations/new', methods=['GET', 'POST'])
@login_required
def location_new():
    """添加库位（经理及以上可操作，无库位时无法添加盘点行）"""
    if not current_user.is_manager():
        flash('需要经理或管理员权限', 'error')
        return redirect(url_for('main.dashboard'))
    if request.method == 'POST':
        name = (request.form.get('name') or '').strip()
        if not name:
            flash('请填写库位名称', 'error')
            return redirect(url_for('admin.location_new'))
        if Location.query.filter_by(name=name).first():
            flash(f'库位「{name}」已存在', 'error')
            return redirect(url_for('admin.location_new'))
        loc = Location(name=name, description=request.form.get('description', '').strip() or None)
        db.session.add(loc)
        db.session.commit()
        flash(f'已添加库位：{name}', 'success')
        return redirect(url_for('admin.locations_list'))
    return render_template('admin/location_new.html')

@bp.route('/download_template')
@admin_required
def download_template():
    """下载导入模板"""
    try:
        template_file = generate_import_template()
        return send_file(
            template_file,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name='盘点模板.xlsx'
        )
    except Exception as e:
        flash(f'生成模板失败: {str(e)}', 'error')
        return redirect(url_for('admin.import_initial_stocktake'))

@bp.route('/import_initial_stocktake', methods=['GET', 'POST'])
@admin_required
def import_initial_stocktake():
    """初始导入页面"""
    if request.method == 'POST':
        if 'file' not in request.files:
            flash('请选择文件', 'error')
            return redirect(request.url)
        
        file = request.files['file']
        if file.filename == '':
            flash('请选择文件', 'error')
            return redirect(request.url)
        
        if not file.filename.endswith('.xlsx'):
            flash('只支持 .xlsx 格式文件', 'error')
            return redirect(request.url)
        
        # 保存上传的文件
        upload_folder = Path(current_app.config['UPLOAD_FOLDER'])
        filename = secure_filename(file.filename)
        file_path = upload_folder / filename
        file.save(str(file_path))
        
        try:
            create_plan = request.form.get('create_plan') == 'on'
            result = import_items_from_excel(str(file_path), create_plan=create_plan)
            
            flash(
                f'导入成功！创建 {result["items_created"]} 个产品，更新 {result["items_updated"]} 个产品，'
                f'扫描 {result["raw_rows_scanned"]} 行，去重后 {result["unique_items"]} 个唯一产品。',
                'success'
            )
            
            if create_plan and result.get('plan_created'):
                flash(f'已创建初始盘点计划（ID: {result["plan_created"]}），包含 {result["plan_lines_created"]} 行。', 'success')
            
        except ValueError as e:
            # ValueError通常是格式问题，显示详细错误信息
            error_msg = str(e)
            flash(f'导入失败（格式错误）: {error_msg}', 'error')
        except Exception as e:
            # 其他异常，显示完整错误信息
            import traceback
            error_detail = traceback.format_exc()
            current_app.logger.error(f"导入异常: {error_detail}")
            flash(f'导入失败: {str(e)}', 'error')
        finally:
            # 删除临时文件
            if file_path.exists():
                os.remove(file_path)
        
        return redirect(url_for('admin.import_initial_stocktake'))
    
    # 显示最近导入记录
    recent_imports = AuditLog.query.filter_by(action='import_initial_excel')\
        .order_by(AuditLog.created_at.desc()).limit(10).all()
    
    return render_template('admin/import_initial_stocktake.html', recent_imports=recent_imports)

@bp.route('/items')
@login_required
def items_list():
    """产品列表页面（Admin和Manager可访问）"""
    if not current_user.is_manager():
        flash('需要管理员或经理权限', 'error')
        return redirect(url_for('main.dashboard'))
    
    page = request.args.get('page', 1, type=int)
    per_page = 50
    
    items = Item.query.order_by(Item.item_code).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    return render_template('admin/items_list.html', items=items)

@bp.route('/items/<int:item_id>/edit', methods=['GET', 'POST'])
@admin_required
def edit_item(item_id):
    """编辑产品"""
    item = Item.query.get_or_404(item_id)
    
    if request.method == 'POST':
        item.name = request.form.get('name')
        item.spec = request.form.get('spec')
        item.pack_info = request.form.get('pack_info')
        item.base_unit = request.form.get('base_unit')
        item.is_active = request.form.get('is_active') == 'on'
        # 最低库存计算参数
        v = request.form.get('max_daily_usage')
        item.max_daily_usage = float(v) if v and v.strip() else None
        v = request.form.get('avg_daily_usage')
        item.avg_daily_usage = float(v) if v and v.strip() else None
        v = request.form.get('max_lead_time_days')
        item.max_lead_time_days = int(v) if v and v.strip() else None
        v = request.form.get('avg_lead_time_days')
        item.avg_lead_time_days = int(v) if v and v.strip() else None
        v = request.form.get('packs_per_case')
        item.packs_per_case = int(v) if v and v.strip() else 1
        if item.packs_per_case < 1:
            item.packs_per_case = 1
        db.session.commit()
        
        flash('产品已更新', 'success')
        return redirect(url_for('admin.items_list'))
    
    return render_template('admin/edit_item.html', item=item)

@bp.route('/items/<int:item_id>/deactivate', methods=['POST'])
@admin_required
def deactivate_item(item_id):
    """停用产品"""
    item = Item.query.get_or_404(item_id)
    item.is_active = False
    db.session.commit()
    
    flash('产品已停用', 'success')
    return redirect(url_for('admin.items_list'))

# ========== 出入库 ==========

@bp.route('/movements', methods=['GET', 'POST'])
@login_required
def movements():
    """出入库记录列表 + 登记入库/出库（所有登录用户可操作）"""
    
    if request.method == 'POST':
        item_id = request.form.get('item_id', type=int)
        movement_type = request.form.get('movement_type')  # 'in' | 'out'
        qty_case = request.form.get('qty_case', type=int) or 0
        qty_inner = request.form.get('qty_inner', type=int) or 0
        notes = request.form.get('notes', '').strip() or None
        if not item_id:
            flash('请选择产品', 'error')
            return redirect(url_for('admin.movements'))
        if movement_type not in ('in', 'out'):
            flash('请选择入库或出库', 'error')
            return redirect(url_for('admin.movements'))
        if qty_case == 0 and qty_inner == 0:
            flash('请填写数量（箱或包）', 'error')
            return redirect(url_for('admin.movements'))
        item = Item.query.get(item_id)
        if not item or not item.is_active:
            flash('产品不存在或已停用', 'error')
            return redirect(url_for('admin.movements'))
        try:
            apply_movement(item_id, movement_type, qty_case, qty_inner, user_id=current_user.id, notes=notes)
            db.session.commit()
            flash(f'已登记{"入库" if movement_type == "in" else "出库"}：{item.item_code} 箱{qty_case} 包{qty_inner}', 'success')
        except Exception as e:
            db.session.rollback()
            flash(f'登记失败: {str(e)}', 'error')
        return redirect(url_for('admin.movements'))
    
    page = request.args.get('page', 1, type=int)
    per_page = 20
    movements_page = StockMovement.query.order_by(StockMovement.created_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    items = Item.query.filter_by(is_active=True).order_by(Item.item_code).all()
    return render_template('admin/movements.html', movements_page=movements_page, items=items)

@bp.route('/inventory/adjust', methods=['GET', 'POST'])
@login_required
def inventory_adjust():
    """手动调整账面（Manager 可操作）：将指定产品的账面设为指定值并记录一条 adjustment"""
    if not current_user.is_manager():
        flash('需要管理员或经理权限', 'error')
        return redirect(url_for('main.dashboard'))
    
    if request.method == 'POST':
        item_id = request.form.get('item_id', type=int)
        new_case = request.form.get('book_qty_case', type=int) or 0
        new_inner = request.form.get('book_qty_inner', type=int) or 0
        notes = request.form.get('notes', '').strip() or None
        if not item_id:
            flash('请选择产品', 'error')
            return redirect(url_for('admin.inventory_adjust'))
        item = Item.query.get(item_id)
        if not item or not item.is_active:
            flash('产品不存在或已停用', 'error')
            return redirect(url_for('admin.inventory_adjust'))
        inv = get_or_create_item_inventory(item_id)
        old_case, old_inner = inv.book_qty_case, inv.book_qty_inner
        delta_case = new_case - old_case
        delta_inner = new_inner - old_inner
        inv.book_qty_case = new_case
        inv.book_qty_inner = new_inner
        rec = StockMovement(
            item_id=item_id,
            movement_type='adjustment',
            qty_case=delta_case,
            qty_inner=delta_inner,
            notes=notes or f'手动调整 账面 {old_case}箱{old_inner}包 → {new_case}箱{new_inner}包',
            user_id=current_user.id,
        )
        db.session.add(rec)
        db.session.commit()
        flash(f'已调整账面：{item.item_code} → 箱{new_case} 包{new_inner}', 'success')
        return redirect(url_for('admin.inventory_adjust'))
    
    items = Item.query.filter_by(is_active=True).order_by(Item.item_code).all()
    for item in items:
        get_or_create_item_inventory(item.id)
    db.session.commit()
    return render_template('admin/inventory_adjust.html', items=items)

# ========== 盘点功能 ==========

@bp.route('/stocktakes')
@login_required
def stocktakes_list():
    """盘点计划列表（所有登录用户可查看）"""
    
    page = request.args.get('page', 1, type=int)
    per_page = 20
    
    plans = StocktakePlan.query.order_by(StocktakePlan.created_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    return render_template('admin/stocktakes_list.html', plans=plans)

@bp.route('/stocktakes/new', methods=['GET', 'POST'])
@login_required
def new_stocktake():
    """创建新盘点计划（所有登录用户可操作）"""
    if request.method == 'POST':
        plan = StocktakePlan(
            name=request.form.get('name'),
            scope_text=request.form.get('scope_text'),
            locations_text=request.form.get('locations_text'),
            base_date=datetime.strptime(request.form.get('base_date'), '%Y-%m-%d').date() if request.form.get('base_date') else None,
            status='draft',
            check_location=request.form.get('check_location') == 'on',
            check_item_code=request.form.get('check_item_code') == 'on',
            check_spec=request.form.get('check_spec') == 'on',
            created_by_id=current_user.id
        )
        db.session.add(plan)
        db.session.flush()
        
        # 添加盘点行：从产品列表中选择
        selected_items = request.form.getlist('selected_items')
        selected_locations = request.form.getlist('selected_locations')
        
        if selected_items and selected_locations:
            for item_id in selected_items:
                item = Item.query.get(int(item_id))
                if not item or not item.is_active:
                    continue
                inv = get_or_create_item_inventory(item.id)
                book_case = inv.book_qty_case
                book_inner = inv.book_qty_inner
                for location_id in selected_locations:
                    location = Location.query.get(int(location_id))
                    if not location:
                        continue
                    line = StocktakeLine(
                        plan_id=plan.id,
                        item_id=item.id,
                        location_id=location.id,
                        book_qty_case=book_case,
                        book_qty_inner=book_inner
                    )
                    db.session.add(line)
        
        db.session.commit()
        flash('盘点计划已创建', 'success')
        return redirect(url_for('admin.stocktake_detail', plan_id=plan.id))
    
    # GET请求：显示创建表单
    items = Item.query.filter_by(is_active=True).order_by(Item.item_code).all()
    locations = Location.query.filter_by(is_active=True).order_by(Location.name).all()
    
    # 按产品代码前缀分组
    items_by_prefix = {}
    for item in items:
        # 提取前缀（第一个字母段，如DP、HDL、RM）
        prefix = item.item_code.split('-')[0] if '-' in item.item_code else item.item_code[:3]
        if prefix not in items_by_prefix:
            items_by_prefix[prefix] = []
        items_by_prefix[prefix].append(item)
    
    return render_template('admin/new_stocktake.html', 
                         items_by_prefix=items_by_prefix, 
                         locations=locations)

@bp.route('/stocktakes/<int:plan_id>')
@login_required
def stocktake_detail(plan_id):
    """盘点详情页面（所有登录用户可查看、录入实盘）"""
    
    plan = StocktakePlan.query.get_or_404(plan_id)
    lines = StocktakeLine.query.filter_by(plan_id=plan_id)\
        .join(Item).join(Location)\
        .order_by(Location.name, Item.item_code).all()
    
    return render_template('admin/stocktake_detail.html', plan=plan, lines=lines)

@bp.route('/stocktakes/<int:plan_id>/update_count', methods=['POST'])
@login_required
def update_stocktake_count(plan_id):
    """更新盘点数量（所有登录用户可操作）"""
    
    plan = StocktakePlan.query.get_or_404(plan_id)
    
    # 更新每个盘点行的数量
    for line in plan.lines:
        line_id = str(line.id)
        counted_case = request.form.get(f'counted_case_{line_id}')
        counted_inner = request.form.get(f'counted_inner_{line_id}')
        notes = request.form.get(f'notes_{line_id}')
        
        if counted_case is not None and counted_case != '':
            try:
                line.counted_qty_case = int(counted_case)
            except ValueError:
                pass
        
        if counted_inner is not None and counted_inner != '':
            try:
                line.counted_qty_inner = int(counted_inner)
            except ValueError:
                pass
        
        if notes is not None:
            line.notes = notes
    
    # 更新计划状态
    new_status = request.form.get('status')
    if new_status in ['draft', 'counting', 'reviewing', 'completed']:
        plan.status = new_status
    
    plan.updated_at = datetime.utcnow()
    db.session.commit()
    
    flash('盘点数量已更新', 'success')
    return redirect(url_for('admin.stocktake_detail', plan_id=plan_id))

@bp.route('/stocktakes/<int:plan_id>/add_lines', methods=['GET', 'POST'])
@login_required
def add_stocktake_lines(plan_id):
    """向盘点计划添加行（所有登录用户可操作）"""
    # #region agent log
    import json
    import sys
    _log_dir = Path(current_app.config.get('UPLOAD_FOLDER', 'data'))
    if not _log_dir.is_absolute():
        _log_dir = Path(current_app.root_path) / _log_dir
    _log_path = _log_dir / 'debug.log'  # Docker 掛載 ./data:/app/data 時會寫入主機的 data/debug.log
    def _dlog(msg, data, hid=None):
        payload = {"timestamp": __import__('time').time()*1000, "location": "admin.add_stocktake_lines", "message": msg, "data": data, **({"hypothesisId": hid} if hid else {})}
        line = json.dumps(payload, ensure_ascii=False) + "\n"
        try:
            _log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(_log_path, 'a', encoding='utf-8') as _f:
                _f.write(line)
        except Exception:
            pass
        sys.stderr.write("[add_stocktake_lines] " + line)
        sys.stderr.flush()
    # #endregion
    plan = StocktakePlan.query.get_or_404(plan_id)
    
    if request.method == 'POST':
        selected_items = request.form.getlist('selected_items')
        selected_locations = request.form.getlist('selected_locations')
        _dlog("POST add_lines form", {"form_keys": list(request.form.keys()), "selected_items": selected_items, "selected_locations": selected_locations, "plan_id": plan_id}, "A")
        
        if not selected_items or not selected_locations:
            _dlog("Early exit: missing items or locations", {"selected_items_len": len(selected_items), "selected_locations_len": len(selected_locations)}, "B")
            flash('请至少选择一种产品和一种库位，再点击「添加盘点行」。', 'error')
            return redirect(url_for('admin.add_stocktake_lines', plan_id=plan_id))
        
        added_count = 0
        for item_id in selected_items:
            item = Item.query.get(int(item_id))
            if not item or not item.is_active:
                _dlog("Skip item", {"item_id": item_id, "found": item is not None, "active": getattr(item, 'is_active', None)}, "D")
                continue
            inv = get_or_create_item_inventory(item.id)
            book_case = inv.book_qty_case
            book_inner = inv.book_qty_inner
            for location_id in selected_locations:
                location = Location.query.get(int(location_id))
                if not location:
                    _dlog("Skip location", {"location_id": location_id}, "D")
                    continue
                existing = StocktakeLine.query.filter_by(
                    plan_id=plan.id,
                    item_id=item.id,
                    location_id=location.id
                ).first()
                if not existing:
                    line = StocktakeLine(
                        plan_id=plan.id,
                        item_id=item.id,
                        location_id=location.id,
                        book_qty_case=book_case,
                        book_qty_inner=book_inner
                    )
                    db.session.add(line)
                    added_count += 1
        
        _dlog("Before commit", {"added_count": added_count, "selected_items_len": len(selected_items), "selected_locations_len": len(selected_locations)}, "C")
        try:
            db.session.commit()
        except Exception as e:
            _dlog("Commit failed", {"error": str(e)}, "E")
            raise
        if added_count == 0:
            flash('没有新增任何行：所选的产品+库位组合可能都已存在于本盘点计划中。请勾选尚未加入的计划行。', 'error')
        else:
            flash(f'已添加 {added_count} 条盘点行', 'success')
        return redirect(url_for('admin.stocktake_detail', plan_id=plan_id))
    
    # GET请求
    items = Item.query.filter_by(is_active=True).order_by(Item.item_code).all()
    locations = Location.query.filter_by(is_active=True).order_by(Location.name).all()
    
    # 获取已存在的组合
    existing_combinations = set()
    for line in plan.lines:
        existing_combinations.add((line.item_id, line.location_id))
    
    # 按产品代码前缀分组
    items_by_prefix = {}
    for item in items:
        prefix = item.item_code.split('-')[0] if '-' in item.item_code else item.item_code[:3]
        if prefix not in items_by_prefix:
            items_by_prefix[prefix] = []
        items_by_prefix[prefix].append(item)
    
    return render_template('admin/add_stocktake_lines.html', 
                         plan=plan, items_by_prefix=items_by_prefix, locations=locations,
                         existing_combinations=existing_combinations)

@bp.route('/stocktakes/<int:plan_id>/export')
@login_required
def export_stocktake(plan_id):
    """导出盘点计划为Excel（所有登录用户可操作）"""
    
    plan = StocktakePlan.query.get_or_404(plan_id)
    lines = StocktakeLine.query.filter_by(plan_id=plan_id)\
        .join(Item).join(Location)\
        .order_by(Location.name, Item.item_code).all()
    
    try:
        excel_file = export_stocktake_to_excel(plan, lines)
        # 生成文件名，清理非法字符
        safe_name = "".join(c for c in plan.name if c.isalnum() or c in (' ', '-', '_', '(', ')')).strip()
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"盘点报告_{safe_name}_{timestamp}.xlsx"
        
        return send_file(
            excel_file,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=filename
        )
    except Exception as e:
        flash(f'导出失败: {str(e)}', 'error')
        current_app.logger.error(f"导出盘点计划失败: {str(e)}")
        return redirect(url_for('admin.stocktake_detail', plan_id=plan_id))

@bp.route('/stocktakes/<int:plan_id>/delete', methods=['POST'])
@admin_required
def delete_stocktake(plan_id):
    """删除盘点计划（仅Admin）"""
    plan = StocktakePlan.query.get_or_404(plan_id)
    plan_name = plan.name
    
    # 删除关联的盘点行（cascade会自动处理，但显式删除更清晰）
    StocktakeLine.query.filter_by(plan_id=plan.id).delete()
    
    # 删除盘点计划
    db.session.delete(plan)
    db.session.commit()
    
    flash(f'盘点计划 "{plan_name}" 已删除', 'success')
    return redirect(url_for('admin.stocktakes_list'))

