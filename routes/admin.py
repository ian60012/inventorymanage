"""
管理员路由
"""
from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, current_app, send_file
from flask_login import login_required, current_user
from sqlalchemy.orm import selectinload
from werkzeug.utils import secure_filename
from extensions import db
from models import (
    Item, ItemInventory, ItemZoneInventory, StockMovement, AuditLog,
    StocktakePlan, StocktakeLine, Location, User,
    InOutDoc, InOutLine, StockTransfer, ZoneArchiveRecord,
)
from datetime import datetime, date
from utils.excel_importer import import_items_from_excel
from utils.template_generator import generate_import_template, TEMPLATE_DOWNLOAD_FILENAME
from utils.stocktake_exporter import export_stocktake_to_excel
from utils.sku_tags import apply_sku_tag_filter, sku_tag_choices, sku_tag_id_from_query
from utils.inventory_helpers import (
    get_or_create_item_inventory, get_or_create_zone_inventory,
    apply_movement, apply_movement_zone, apply_transfer,
    sync_item_inventory_from_zones,
    next_inbound_doc_no,
    InsufficientStockError,
)
from pathlib import Path
import os
import json
from io import BytesIO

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


def manager_required(f):
    """装饰器：要求经理或管理员权限"""
    from functools import wraps
    @wraps(f)
    @login_required
    def decorated_function(*args, **kwargs):
        if not current_user.is_manager():
            flash('需要经理或管理员权限', 'error')
            return redirect(url_for('main.dashboard'))
        return f(*args, **kwargs)
    return decorated_function

# ========== 开设账户（仅 Admin）==========

@bp.route('/users')
@admin_required
def users_list():
    """用户列表（仅管理员）；默认不显示已封存，筛选可开启；可封存/恢复/改密码"""
    show_archived = request.args.get('show_archived') == '1'
    q = User.query.order_by(User.id)
    if not show_archived:
        q = q.filter_by(is_active=True)
    users = q.all()
    return render_template('admin/users_list.html', users=users, show_archived=show_archived)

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

# ========== 用户封存/恢复/改密码（仅 Admin）==========

@bp.route('/users/<int:user_id>/archive', methods=['POST'])
@admin_required
def user_archive(user_id):
    """封存用户（仅管理员）；封存后不可登录"""
    user = User.query.get_or_404(user_id)
    if user.id == current_user.id:
        flash('不能封存当前登录账户', 'error')
        return redirect(url_for('admin.users_list'))
    user.is_active = False
    db.session.commit()
    flash(f'已封存用户：{user.username}', 'success')
    return redirect(url_for('admin.users_list'))

@bp.route('/users/<int:user_id>/restore', methods=['POST'])
@admin_required
def user_restore(user_id):
    """恢复已封存用户（仅管理员）"""
    user = User.query.get_or_404(user_id)
    user.is_active = True
    db.session.commit()
    flash(f'已恢复用户：{user.username}', 'success')
    return redirect(url_for('admin.users_list', show_archived=1))

@bp.route('/users/<int:user_id>/reset-password', methods=['GET', 'POST'])
@admin_required
def user_reset_password(user_id):
    """管理员为用户重设密码（无强度要求）"""
    user = User.query.get_or_404(user_id)
    if request.method == 'POST':
        new_password = request.form.get('new_password', '').strip()
        if not new_password:
            flash('请输入新密码', 'error')
            return redirect(url_for('admin.user_reset_password', user_id=user_id))
        user.set_password(new_password)
        db.session.commit()
        flash(f'已为 {user.username} 重设密码', 'success')
        return redirect(url_for('admin.users_list'))
    return render_template('admin/user_reset_password.html', user=user)

# ========== 库区（可维护，盘点/出入库按库区；仅管理员可封存）==========

@bp.route('/locations')
@login_required
def locations_list():
    """库区列表；默认不显示已封存，筛选可开启；仅管理员可封存"""
    show_archived = request.args.get('show_archived') == '1'
    q = Location.query.order_by(Location.name)
    if not show_archived:
        q = q.filter_by(is_active=True)
    locations = q.all()
    # 用于封存时选择目标库区（仅当前未封存的其它库区）
    active_locations = Location.query.filter_by(is_active=True).order_by(Location.name).all()
    return render_template(
        'admin/locations_list.html',
        locations=locations,
        show_archived=show_archived,
        active_locations=active_locations,
    )

@bp.route('/locations/<int:location_id>/archive', methods=['GET', 'POST'])
@admin_required
def location_archive(location_id):
    """封存库区：将本区库存并入目标库区后本区归零并封存，仅管理员；封存后不可恢复"""
    loc = Location.query.get_or_404(location_id)
    if not loc.is_active:
        flash('该库区已封存', 'error')
        return redirect(url_for('admin.locations_list', show_archived=1))
    if request.method == 'POST':
        to_location_id = request.form.get('to_location_id', type=int)
        if not to_location_id or to_location_id == location_id:
            flash('请选择不同的目标库区', 'error')
            return redirect(url_for('admin.location_archive', location_id=location_id))
        to_loc = Location.query.filter_by(id=to_location_id, is_active=True).first()
        if not to_loc:
            flash('目标库区无效或已封存', 'error')
            return redirect(url_for('admin.location_archive', location_id=location_id))
        # 合并：该库区所有 ItemZoneInventory 加总到目标区，本区归零
        lines = ItemZoneInventory.query.filter_by(location_id=location_id).all()
        merged_count = 0
        for zi in lines:
            if zi.book_qty_case == 0 and zi.book_qty_inner == 0:
                continue
            to_zi = get_or_create_zone_inventory(zi.item_id, to_location_id)
            to_zi.book_qty_case += zi.book_qty_case
            to_zi.book_qty_inner += zi.book_qty_inner
            zi.book_qty_case = 0
            zi.book_qty_inner = 0
            sync_item_inventory_from_zones(zi.item_id)
            merged_count += 1
        details = f'合并 {merged_count} 个品项'
        rec = ZoneArchiveRecord(
            from_location_id=location_id,
            to_location_id=to_location_id,
            archived_by_id=current_user.id,
            details=details,
        )
        db.session.add(rec)
        loc.is_active = False
        db.session.commit()
        flash(f'已封存库区「{loc.name}」，库存已并入「{to_loc.name}」', 'success')
        return redirect(url_for('admin.locations_list'))
    active_locations = [l for l in Location.query.filter_by(is_active=True).order_by(Location.name).all() if l.id != location_id]
    return render_template('admin/location_archive.html', loc=loc, active_locations=active_locations)

@bp.route('/zone-archive-records')
@admin_required
def zone_archive_records_list():
    """库区封存合并记录（仅管理员）"""
    records = ZoneArchiveRecord.query.order_by(ZoneArchiveRecord.archived_at.desc()).all()
    return render_template('admin/zone_archive_records_list.html', records=records)

@bp.route('/locations/new', methods=['GET', 'POST'])
@login_required
def location_new():
    """添加库区（经理及以上可操作）"""
    if not current_user.is_manager():
        flash('需要经理或管理员权限', 'error')
        return redirect(url_for('main.dashboard'))
    if request.method == 'POST':
        name = (request.form.get('name') or '').strip()
        if not name:
            flash('请填写库区名称', 'error')
            return redirect(url_for('admin.location_new'))
        if Location.query.filter_by(name=name).first():
            flash(f'库区「{name}」已存在', 'error')
            return redirect(url_for('admin.location_new'))
        loc = Location(name=name, description=request.form.get('description', '').strip() or None)
        db.session.add(loc)
        db.session.commit()
        flash(f'已添加库区：{name}', 'success')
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
            download_name=TEMPLATE_DOWNLOAD_FILENAME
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
    search = request.args.get('search', '').strip()
    status = request.args.get('status', '').strip()
    sku_tag_id = sku_tag_id_from_query(request.args.get('sku_tag_id'))

    q = Item.query.options(selectinload(Item.sku_tags))
    if search:
        q = q.filter(db.or_(
            Item.item_code.ilike(f'%{search}%'),
            Item.name.ilike(f'%{search}%'),
        ))
    if status == 'active':
        q = q.filter_by(is_active=True)
    elif status == 'inactive':
        q = q.filter_by(is_active=False)

    items = apply_sku_tag_filter(q, sku_tag_id).order_by(Item.item_code).paginate(
        page=page, per_page=per_page, error_out=False
    )

    return render_template(
        'admin/items_list.html', items=items, search=search, status=status,
        sku_tags=sku_tag_choices(), sku_tag_id=sku_tag_id,
    )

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

# ========== 出入库单（按库区、一张单多行）==========

@bp.route('/movements')
@login_required
def movements():
    """重定向到出入库单列表"""
    return redirect(url_for('admin.in_out_docs_list'))

@bp.route('/in-out-docs')
@manager_required
def in_out_docs_list():
    """出入库单列表，支持按单号、日期、库区、产品、建立人、类型筛选"""
    q = InOutDoc.query
    doc_type = request.args.get('doc_type')
    if doc_type in ('in', 'out'):
        q = q.filter(InOutDoc.doc_type == doc_type)
    doc_no = request.args.get('doc_no', '').strip()
    if doc_no:
        q = q.filter(InOutDoc.doc_no.ilike(f'%{doc_no}%'))
    date_from = request.args.get('date_from')
    if date_from:
        try:
            q = q.filter(InOutDoc.doc_date >= datetime.strptime(date_from, '%Y-%m-%d').date())
        except ValueError:
            pass
    date_to = request.args.get('date_to')
    if date_to:
        try:
            q = q.filter(InOutDoc.doc_date <= datetime.strptime(date_to, '%Y-%m-%d').date())
        except ValueError:
            pass
    location_id = request.args.get('location_id', type=int)
    if location_id:
        q = q.filter(InOutDoc.location_id == location_id)
    created_by_id = request.args.get('created_by_id', type=int)
    if created_by_id:
        q = q.filter(InOutDoc.created_by_id == created_by_id)
    item_id = request.args.get('item_id', type=int)
    if item_id:
        q = q.join(InOutLine).filter(InOutLine.item_id == item_id).distinct()
    q = q.order_by(InOutDoc.created_at.desc())
    page = request.args.get('page', 1, type=int)
    per_page = 20
    docs_page = q.paginate(page=page, per_page=per_page, error_out=False)
    locations = Location.query.filter_by(is_active=True).order_by(Location.name).all()
    items = Item.query.filter_by(is_active=True).options(selectinload(Item.sku_tags)).order_by(Item.item_code).all()
    users = User.query.filter_by(is_active=True).order_by(User.username).all()
    return render_template(
        'admin/in_out_docs_list.html',
        docs_page=docs_page,
        locations=locations,
        items=items,
        users=users,
        doc_type=doc_type,
        doc_no=doc_no,
        date_from=date_from,
        date_to=date_to,
        location_id=location_id,
        created_by_id=created_by_id,
        item_id=item_id,
        sku_tags=sku_tag_choices(),
    )

@bp.route('/in-out-docs/in/new', methods=['GET', 'POST'])
@manager_required
def in_out_doc_new_in():
    """新建入库单：入库单号自动生成 日期-序号，可选填 INVOICE NUMBER，整单一个库区"""
    locations = Location.query.filter_by(is_active=True).order_by(Location.name).all()
    default_zone = Location.query.filter_by(name='HQ Freezer').first() or (locations[0] if locations else None)
    items = Item.query.filter_by(is_active=True).options(selectinload(Item.sku_tags)).order_by(Item.item_code).all()
    if request.method == 'POST':
        location_id = request.form.get('location_id', type=int)
        doc_date_str = request.form.get('doc_date')
        invoice_number = (request.form.get('invoice_number') or '').strip() or None
        if not location_id or not doc_date_str:
            flash('请选择库区并填写日期', 'error')
            return redirect(url_for('admin.in_out_doc_new_in'))
        try:
            doc_date = datetime.strptime(doc_date_str, '%Y-%m-%d').date()
        except ValueError:
            flash('日期格式错误', 'error')
            return redirect(url_for('admin.in_out_doc_new_in'))
        doc_no = next_inbound_doc_no(doc_date)
        if InOutDoc.query.filter_by(doc_no=doc_no).first():
            flash('当日入库单号冲突，请重试', 'error')
            return redirect(url_for('admin.in_out_doc_new_in'))
        doc = InOutDoc(
            doc_no=doc_no,
            doc_type='in',
            location_id=location_id,
            doc_date=doc_date,
            invoice_number=invoice_number,
            created_by_id=current_user.id,
        )
        db.session.add(doc)
        db.session.flush()
        # 解析多行：item_id_1, qty_case_1, qty_inner_1, notes_1 ...
        line_count = 0
        for key in request.form:
            if key.startswith('item_id_') and request.form.get(key, type=int):
                idx = key.replace('item_id_', '')
                item_id = request.form.get(f'item_id_{idx}', type=int)
                qty_case = request.form.get(f'qty_case_{idx}', type=int) or 0
                qty_inner = request.form.get(f'qty_inner_{idx}', type=int) or 0
                notes = (request.form.get(f'notes_{idx}') or '').strip() or None
                if item_id and (qty_case != 0 or qty_inner != 0):
                    line = InOutLine(doc_id=doc.id, item_id=item_id, qty_case=qty_case, qty_inner=qty_inner, notes=notes)
                    db.session.add(line)
                    apply_movement_zone(item_id, location_id, 'in', qty_case, qty_inner,
                                        user_id=current_user.id, notes=notes, in_out_doc_id=doc.id)
                    line_count += 1
        if line_count == 0:
            db.session.rollback()
            flash('请至少添加一行有效明细（产品+数量）', 'error')
            return redirect(url_for('admin.in_out_doc_new_in'))
        db.session.commit()
        flash(f'入库单 {doc_no} 已保存，共 {line_count} 行', 'success')
        return redirect(url_for('admin.in_out_doc_detail', doc_id=doc.id))
    today = date.today().isoformat()
    return render_template(
        'admin/in_out_doc_form.html',
        doc_type='in',
        doc_no_preview=next_inbound_doc_no(date.today()),
        locations=locations,
        default_location_id=default_zone.id if default_zone else None,
        items=items,
        sku_tags=sku_tag_choices(),
        today=today,
    )

@bp.route('/in-out-docs/out/new', methods=['GET', 'POST'])
@manager_required
def in_out_doc_new_out():
    """新建出库单：出库单号手动输入（INVOICE NUMBER），整单一个库区"""
    locations = Location.query.filter_by(is_active=True).order_by(Location.name).all()
    default_zone = Location.query.filter_by(name='HQ Freezer').first() or (locations[0] if locations else None)
    items = Item.query.filter_by(is_active=True).options(selectinload(Item.sku_tags)).order_by(Item.item_code).all()
    if request.method == 'POST':
        doc_no = (request.form.get('doc_no') or '').strip()
        location_id = request.form.get('location_id', type=int)
        doc_date_str = request.form.get('doc_date')
        if not doc_no or not location_id or not doc_date_str:
            flash('请填写出库单号、选择库区并填写日期', 'error')
            return redirect(url_for('admin.in_out_doc_new_out'))
        if InOutDoc.query.filter_by(doc_no=doc_no).first():
            flash(f'单号「{doc_no}」已存在', 'error')
            return redirect(url_for('admin.in_out_doc_new_out'))
        try:
            doc_date = datetime.strptime(doc_date_str, '%Y-%m-%d').date()
        except ValueError:
            flash('日期格式错误', 'error')
            return redirect(url_for('admin.in_out_doc_new_out'))
        doc = InOutDoc(
            doc_no=doc_no,
            doc_type='out',
            location_id=location_id,
            doc_date=doc_date,
            invoice_number=doc_no,
            created_by_id=current_user.id,
        )
        db.session.add(doc)
        db.session.flush()
        line_count = 0
        for key in request.form:
            if key.startswith('item_id_') and request.form.get(key, type=int):
                idx = key.replace('item_id_', '')
                item_id = request.form.get(f'item_id_{idx}', type=int)
                qty_case = request.form.get(f'qty_case_{idx}', type=int) or 0
                qty_inner = request.form.get(f'qty_inner_{idx}', type=int) or 0
                notes = (request.form.get(f'notes_{idx}') or '').strip() or None
                if item_id and (qty_case != 0 or qty_inner != 0):
                    line = InOutLine(doc_id=doc.id, item_id=item_id, qty_case=qty_case, qty_inner=qty_inner, notes=notes)
                    db.session.add(line)
                    try:
                        apply_movement_zone(item_id, location_id, 'out', qty_case, qty_inner,
                                            user_id=current_user.id, notes=notes, in_out_doc_id=doc.id)
                    except InsufficientStockError as e:
                        db.session.rollback()
                        flash(str(e), 'error')
                        return redirect(url_for('admin.in_out_doc_new_out'))
                    line_count += 1
        if line_count == 0:
            db.session.rollback()
            flash('请至少添加一行有效明细', 'error')
            return redirect(url_for('admin.in_out_doc_new_out'))
        db.session.commit()
        flash(f'出库单 {doc.doc_no} 已保存，共 {line_count} 行', 'success')
        return redirect(url_for('admin.in_out_doc_detail', doc_id=doc.id))
    today = date.today().isoformat()
    return render_template(
        'admin/in_out_doc_form.html',
        doc_type='out',
        doc_no_preview=None,
        locations=locations,
        default_location_id=None,  # 出库单库区默认空置，避免误选
        items=items,
        sku_tags=sku_tag_choices(),
        today=today,
    )

@bp.route('/in-out-docs/<int:doc_id>')
@manager_required
def in_out_doc_detail(doc_id):
    """出入库单详情"""
    doc = InOutDoc.query.get_or_404(doc_id)
    return render_template('admin/in_out_doc_detail.html', doc=doc)

# ========== 挪库 ==========

@bp.route('/transfers', methods=['GET'])
@manager_required
def transfers_list():
    """挪库记录列表"""
    page = request.args.get('page', 1, type=int)
    per_page = 20
    q = StockTransfer.query.order_by(StockTransfer.created_at.desc())
    transfers_page = q.paginate(page=page, per_page=per_page, error_out=False)
    return render_template('admin/transfers_list.html', transfers_page=transfers_page)

@bp.route('/transfers/new', methods=['GET', 'POST'])
@manager_required
def transfer_new():
    """新建挪库：选择源库区、目标库区，多行产品+数量+备注"""
    locations = Location.query.filter_by(is_active=True).order_by(Location.name).all()
    items = Item.query.filter_by(is_active=True).options(selectinload(Item.sku_tags)).order_by(Item.item_code).all()
    if request.method == 'POST':
        from_location_id = request.form.get('from_location_id', type=int)
        to_location_id = request.form.get('to_location_id', type=int)
        if not from_location_id or not to_location_id:
            flash('请选择源库区和目标库区', 'error')
            return redirect(url_for('admin.transfer_new'))
        if from_location_id == to_location_id:
            flash('源库区与目标库区不能相同', 'error')
            return redirect(url_for('admin.transfer_new'))
        count = 0
        for key in request.form:
            if key.startswith('item_id_') and request.form.get(key, type=int):
                idx = key.replace('item_id_', '')
                item_id = request.form.get(f'item_id_{idx}', type=int)
                qty_case = request.form.get(f'qty_case_{idx}', type=int) or 0
                qty_inner = request.form.get(f'qty_inner_{idx}', type=int) or 0
                notes = (request.form.get(f'notes_{idx}') or '').strip() or None
                if item_id and (qty_case != 0 or qty_inner != 0):
                    try:
                        apply_transfer(item_id, from_location_id, to_location_id, qty_case, qty_inner,
                                       user_id=current_user.id, notes=notes)
                        count += 1
                    except Exception as e:
                        db.session.rollback()
                        flash(f'挪库失败: {str(e)}', 'error')
                        return redirect(url_for('admin.transfer_new'))
        if count == 0:
            flash('请至少添加一行有效明细', 'error')
            return redirect(url_for('admin.transfer_new'))
        db.session.commit()
        flash(f'已登记 {count} 条挪库', 'success')
        return redirect(url_for('admin.transfers_list'))
    return render_template('admin/transfer_new.html', locations=locations, items=items, sku_tags=sku_tag_choices())

# ========== 库区库存报表 ==========

def _filter_zone_items(query, sku_tag_id, search):
    if search:
        term = f'%{search}%'
        query = query.filter(db.or_(Item.item_code.ilike(term), Item.name.ilike(term)))
    return apply_sku_tag_filter(query, sku_tag_id)


@bp.route('/zone-inventory')
@manager_required
def zone_inventory_report():
    """按库区汇总库存"""
    sku_tag_id = sku_tag_id_from_query(request.args.get('sku_tag_id'))
    search = request.args.get('search', '').strip()
    locations = Location.query.filter_by(is_active=True).order_by(Location.name).all()
    # 每个库区下 (item, zone_inv)，无库存的品项也列出（zone_inv 为 None）
    result = []
    for loc in locations:
        query = (
            db.session.query(Item, ItemZoneInventory)
            .outerjoin(
                ItemZoneInventory,
                db.and_(ItemZoneInventory.item_id == Item.id, ItemZoneInventory.location_id == loc.id),
            )
            .filter(Item.is_active == True)
            .order_by(Item.item_code)
        )
        rows = _filter_zone_items(query, sku_tag_id, search).all()
        result.append((loc, rows))
    return render_template(
        'admin/zone_inventory_report.html', result=result,
        sku_tags=sku_tag_choices(), sku_tag_id=sku_tag_id, search=search,
    )

# ========== 导出 ==========

def _export_in_out_docs_excel():
    """导出出入库单+明细，每行带单据头"""
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment
    from utils.timezone_utils import format_datetime_melbourne
    wb = Workbook()
    ws = wb.active
    ws.title = '出入库单明细'
    headers = ['单号', '类型', '日期', '库区', 'INVOICE', '建立人', '建立时间', '产品编码', '产品名称', '箱数', '包数', '备注']
    for col, h in enumerate(headers, 1):
        ws.cell(row=1, column=col, value=h)
    row = 2
    for doc in InOutDoc.query.order_by(InOutDoc.created_at.desc()).all():
        for line in doc.lines:
            ws.cell(row=row, column=1, value=doc.doc_no)
            ws.cell(row=row, column=2, value='入库' if doc.doc_type == 'in' else '出库')
            ws.cell(row=row, column=3, value=doc.doc_date.isoformat() if doc.doc_date else '')
            ws.cell(row=row, column=4, value=doc.location.name if doc.location else '')
            ws.cell(row=row, column=5, value=doc.invoice_number or '')
            ws.cell(row=row, column=6, value=doc.created_by.username if doc.created_by else '')
            ws.cell(row=row, column=7, value=format_datetime_melbourne(doc.created_at) if doc.created_at else '')
            ws.cell(row=row, column=8, value=line.item.item_code if line.item else '')
            ws.cell(row=row, column=9, value=line.item.name if line.item else '')
            ws.cell(row=row, column=10, value=line.qty_case)
            ws.cell(row=row, column=11, value=line.qty_inner)
            ws.cell(row=row, column=12, value=line.notes or '')
            row += 1
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf

def _export_transfers_excel():
    """导出挪库记录"""
    from openpyxl import Workbook
    from utils.timezone_utils import format_datetime_melbourne
    wb = Workbook()
    ws = wb.active
    ws.title = '挪库记录'
    headers = ['时间', '产品编码', '产品名称', '源库区', '目标库区', '箱数', '包数', '备注', '操作人']
    for col, h in enumerate(headers, 1):
        ws.cell(row=1, column=col, value=h)
    row = 2
    for t in StockTransfer.query.order_by(StockTransfer.created_at.desc()).all():
        ws.cell(row=row, column=1, value=format_datetime_melbourne(t.created_at) if t.created_at else '')
        ws.cell(row=row, column=2, value=t.item.item_code if t.item else '')
        ws.cell(row=row, column=3, value=t.item.name if t.item else '')
        ws.cell(row=row, column=4, value=t.from_location.name if t.from_location else '')
        ws.cell(row=row, column=5, value=t.to_location.name if t.to_location else '')
        ws.cell(row=row, column=6, value=t.qty_case)
        ws.cell(row=row, column=7, value=t.qty_inner)
        ws.cell(row=row, column=8, value=t.notes or '')
        ws.cell(row=row, column=9, value=t.user.username if t.user else '')
        row += 1
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf

def _export_zone_inventory_excel(sku_tag_id=None, search=''):
    """导出库区库存报表"""
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = '库区库存'
    headers = ['库区', '产品编码', '产品名称', '规格', '箱规', '账面箱数', '账面包数']
    for col, h in enumerate(headers, 1):
        ws.cell(row=1, column=col, value=h)
    row = 2
    for loc in Location.query.filter_by(is_active=True).order_by(Location.name).all():
        query = (
            ItemZoneInventory.query.filter_by(location_id=loc.id)
            .join(Item)
            .filter(Item.is_active == True)
            .order_by(Item.item_code)
        )
        for zi in _filter_zone_items(query, sku_tag_id, search):
            ws.cell(row=row, column=1, value=loc.name)
            ws.cell(row=row, column=2, value=zi.item.item_code)
            ws.cell(row=row, column=3, value=zi.item.name)
            ws.cell(row=row, column=4, value=zi.item.spec or '')
            ws.cell(row=row, column=5, value=zi.item.pack_info or '')
            ws.cell(row=row, column=6, value=zi.book_qty_case)
            ws.cell(row=row, column=7, value=zi.book_qty_inner)
            row += 1
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf

@bp.route('/export/in-out-docs')
@manager_required
def export_in_out_docs():
    """导出出入库单+明细"""
    try:
        buf = _export_in_out_docs_excel()
        return send_file(
            buf,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=f'出入库单明细_{date.today().isoformat()}.xlsx',
        )
    except Exception as e:
        flash(f'导出失败: {str(e)}', 'error')
        return redirect(url_for('admin.in_out_docs_list'))

@bp.route('/export/transfers')
@manager_required
def export_transfers():
    """导出挪库记录"""
    try:
        buf = _export_transfers_excel()
        return send_file(
            buf,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=f'挪库记录_{date.today().isoformat()}.xlsx',
        )
    except Exception as e:
        flash(f'导出失败: {str(e)}', 'error')
        return redirect(url_for('admin.transfers_list'))

@bp.route('/export/zone-inventory')
@manager_required
def export_zone_inventory():
    """导出库区库存报表"""
    sku_tag_id = sku_tag_id_from_query(request.args.get('sku_tag_id'))
    search = request.args.get('search', '').strip()
    try:
        buf = _export_zone_inventory_excel(sku_tag_id, search)
        return send_file(
            buf,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=f'库区库存_{date.today().isoformat()}.xlsx',
        )
    except Exception as e:
        flash(f'导出失败: {str(e)}', 'error')
        return redirect(url_for('admin.zone_inventory_report', sku_tag_id=sku_tag_id, search=search))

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
    
    items = Item.query.filter_by(is_active=True).options(selectinload(Item.sku_tags)).order_by(Item.item_code).all()
    for item in items:
        get_or_create_item_inventory(item.id)
    db.session.commit()
    return render_template('admin/inventory_adjust.html', items=items, sku_tags=sku_tag_choices())

# ========== 盘点功能 ==========

def _stocktake_items_by_prefix():
    items = Item.query.filter_by(is_active=True).options(selectinload(Item.sku_tags)).order_by(Item.item_code).all()
    items_by_prefix = {}
    for item in items:
        prefix = item.item_code.split('-')[0] if '-' in item.item_code else item.item_code[:3]
        items_by_prefix.setdefault(prefix, []).append(item)
    return items_by_prefix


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
        location_id = request.form.get('location_id', type=int)
        if not location_id:
            flash('请选择盘点库区', 'error')
            return redirect(url_for('admin.new_stocktake'))
        plan = StocktakePlan(
            name=request.form.get('name'),
            scope_text=request.form.get('scope_text'),
            locations_text=request.form.get('locations_text'),
            base_date=datetime.strptime(request.form.get('base_date'), '%Y-%m-%d').date() if request.form.get('base_date') else None,
            status='draft',
            location_id=location_id,
            check_location=request.form.get('check_location') == 'on',
            check_item_code=request.form.get('check_item_code') == 'on',
            check_spec=request.form.get('check_spec') == 'on',
            created_by_id=current_user.id,
        )
        db.session.add(plan)
        db.session.flush()
        
        selected_items = request.form.getlist('selected_items')
        location = Location.query.get(location_id)
        if selected_items and location:
            for item_id in selected_items:
                item = Item.query.get(int(item_id))
                if not item or not item.is_active:
                    continue
                zi = get_or_create_zone_inventory(item.id, location_id)
                line = StocktakeLine(
                    plan_id=plan.id,
                    item_id=item.id,
                    location_id=location_id,
                    book_qty_case=zi.book_qty_case,
                    book_qty_inner=zi.book_qty_inner,
                    counted_qty_case=0,
                    counted_qty_inner=0,
                )
                db.session.add(line)

        db.session.commit()
        flash('盘点计划已创建', 'success')
        return redirect(url_for('admin.stocktake_detail', plan_id=plan.id))
    
    locations = Location.query.filter_by(is_active=True).order_by(Location.name).all()
    return render_template(
        'admin/new_stocktake.html',
        items_by_prefix=_stocktake_items_by_prefix(),
        locations=locations,
        sku_tags=sku_tag_choices(),
    )

@bp.route('/stocktakes/<int:plan_id>')
@login_required
def stocktake_detail(plan_id):
    """盘点详情页面（所有登录用户可查看、录入实盘）"""

    plan = StocktakePlan.query.get_or_404(plan_id)
    lines = StocktakeLine.query.filter_by(plan_id=plan_id)\
        .join(Item).join(Location)\
        .options(selectinload(StocktakeLine.item).selectinload(Item.sku_tags))\
        .order_by(Location.name, Item.item_code).all()

    # 查詢套用紀錄
    apply_record = None
    if plan.status == 'applied':
        audit_logs = AuditLog.query.filter_by(action='stocktake_apply') \
            .order_by(AuditLog.created_at.desc()).limit(50).all()
        for log in audit_logs:
            try:
                data = json.loads(log.details)
                if data.get('plan_id') == plan.id:
                    apply_record = {
                        'applied_at': log.created_at,
                        'applied_by': log.user.username if log.user else '-',
                        'applied_count': data.get('applied_count', 0),
                        'adjustments': data.get('adjustments', []),
                    }
                    break
            except (json.JSONDecodeError, TypeError, AttributeError):
                continue

    return render_template(
        'admin/stocktake_detail.html',
        plan=plan,
        lines=lines,
        apply_record=apply_record,
        sku_tags=sku_tag_choices(),
    )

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
    
    # 更新计划状态（含状态转换验证）
    new_status = request.form.get('status')
    if new_status and new_status != plan.status:
        allowed = StocktakePlan.VALID_TRANSITIONS.get(plan.status, [])
        if new_status in allowed:
            plan.status = new_status
        else:
            flash(f'狀態不允許從「{plan.status}」變更為「{new_status}」', 'error')
            return redirect(url_for('admin.stocktake_detail', plan_id=plan_id))

    plan.updated_at = datetime.utcnow()
    db.session.commit()

    flash('盘点数量已更新', 'success')
    return redirect(url_for('admin.stocktake_detail', plan_id=plan_id))


@bp.route('/stocktakes/<int:plan_id>/apply', methods=['POST'])
@manager_required
def apply_stocktake(plan_id):
    """將盤點結果套用到庫存：以實盤數更新庫區帳面，記錄調整 movement"""
    plan = StocktakePlan.query.get_or_404(plan_id)

    if plan.status != 'completed':
        flash('只有「已完成」狀態的盤點計畫才能套用庫存', 'error')
        return redirect(url_for('admin.stocktake_detail', plan_id=plan_id))

    # 套用：对每行设定库区库存为实盘数，记录 movement
    adjustments = []
    for line in plan.lines:
        zi = get_or_create_zone_inventory(line.item_id, line.location_id)
        old_case = zi.book_qty_case
        old_inner = zi.book_qty_inner
        delta_case = line.counted_qty_case - old_case
        delta_inner = line.counted_qty_inner - old_inner

        if delta_case == 0 and delta_inner == 0:
            continue

        zi.book_qty_case = line.counted_qty_case
        zi.book_qty_inner = line.counted_qty_inner

        notes = (
            f'盤點套用（計畫#{plan.id} {plan.name}）'
            f' 帳面 {old_case}箱{old_inner}包 → 實盤 {line.counted_qty_case}箱{line.counted_qty_inner}包'
        )
        rec = StockMovement(
            item_id=line.item_id,
            movement_type='adjustment',
            qty_case=delta_case,
            qty_inner=delta_inner,
            notes=notes,
            user_id=current_user.id,
            location_id=line.location_id,
        )
        db.session.add(rec)
        sync_item_inventory_from_zones(line.item_id)
        adjustments.append({
            'item_code': line.item.item_code if line.item else '',
            'item_name': line.item.name if line.item else '',
            'location': line.location.name if line.location else '',
            'before': {'case': old_case, 'inner': old_inner},
            'after': {'case': line.counted_qty_case, 'inner': line.counted_qty_inner},
            'delta': {'case': delta_case, 'inner': delta_inner},
        })

    applied_count = len(adjustments)
    plan.status = 'applied'
    plan.updated_at = datetime.utcnow()

    audit_details = json.dumps({
        'plan_id': plan.id,
        'plan_name': plan.name,
        'applied_count': applied_count,
        'adjustments': adjustments,
    }, ensure_ascii=False)
    audit = AuditLog(
        action='stocktake_apply',
        user_id=current_user.id,
        details=audit_details,
    )
    db.session.add(audit)

    db.session.commit()
    flash(f'盤點結果已套用庫存，共調整 {applied_count} 個品項', 'success')
    return redirect(url_for('admin.stocktake_detail', plan_id=plan_id))


@bp.route('/stocktakes/<int:plan_id>/add_lines', methods=['GET', 'POST'])
@login_required
def add_stocktake_lines(plan_id):
    """向盘点计划添加行：仅选产品，库区由计划决定（plan.location_id），行 location_id 与计划一致"""
    plan = StocktakePlan.query.get_or_404(plan_id)
    plan_location_id = plan.location_id
    if not plan_location_id:
        flash('该盘点计划未指定库区，无法添加行', 'error')
        return redirect(url_for('admin.stocktake_detail', plan_id=plan_id))
    
    if request.method == 'POST':
        selected_items = request.form.getlist('selected_items')
        if not selected_items:
            flash('请至少选择一种产品，再点击「添加盘点行」。', 'error')
            return redirect(url_for('admin.add_stocktake_lines', plan_id=plan_id))
        added_count = 0
        for item_id in selected_items:
            item = Item.query.get(int(item_id))
            if not item or not item.is_active:
                continue
            existing = StocktakeLine.query.filter_by(
                plan_id=plan.id,
                item_id=item.id,
                location_id=plan_location_id,
            ).first()
            if not existing:
                zi = get_or_create_zone_inventory(item.id, plan_location_id)
                line = StocktakeLine(
                    plan_id=plan.id,
                    item_id=item.id,
                    location_id=plan_location_id,
                    book_qty_case=zi.book_qty_case,
                    book_qty_inner=zi.book_qty_inner,
                    counted_qty_case=0,
                    counted_qty_inner=0,
                )
                db.session.add(line)
                added_count += 1
        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            flash(f'保存失败: {str(e)}', 'error')
            return redirect(url_for('admin.add_stocktake_lines', plan_id=plan_id))
        if added_count == 0:
            flash('所选产品均已在本盘点计划中，未新增行。', 'error')
        else:
            flash(f'已添加 {added_count} 条盘点行', 'success')
        return redirect(url_for('admin.stocktake_detail', plan_id=plan_id))
    
    return render_template(
        'admin/add_stocktake_lines.html',
        plan=plan,
        items_by_prefix=_stocktake_items_by_prefix(),
        existing_item_ids={line.item_id for line in plan.lines},
        sku_tags=sku_tag_choices(),
    )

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

@bp.route('/stocktakes/<int:plan_id>/export_apply_report')
@login_required
def export_stocktake_apply_report(plan_id):
    """匯出盤點套用報告為 Excel"""
    from utils.stocktake_apply_exporter import export_apply_report_to_excel

    plan = StocktakePlan.query.get_or_404(plan_id)
    if plan.status != 'applied':
        flash('只有已套用的盤點計畫才能匯出套用報告', 'error')
        return redirect(url_for('admin.stocktake_detail', plan_id=plan_id))

    # 查詢套用紀錄
    apply_record = None
    audit_logs = AuditLog.query.filter_by(action='stocktake_apply') \
        .order_by(AuditLog.created_at.desc()).limit(50).all()
    for log in audit_logs:
        try:
            data = json.loads(log.details)
            if data.get('plan_id') == plan.id:
                apply_record = {
                    'applied_at': log.created_at,
                    'applied_by': log.user.username if log.user else '-',
                    'applied_count': data.get('applied_count', 0),
                    'adjustments': data.get('adjustments', []),
                }
                break
        except (json.JSONDecodeError, TypeError, AttributeError):
            continue

    if not apply_record:
        flash('找不到此計畫的套用紀錄（可能為舊資料）', 'error')
        return redirect(url_for('admin.stocktake_detail', plan_id=plan_id))

    try:
        excel_file = export_apply_report_to_excel(plan, apply_record)
        safe_name = "".join(c for c in plan.name if c.isalnum() or c in (' ', '-', '_', '(', ')')).strip()
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"盤點套用報告_{safe_name}_{timestamp}.xlsx"
        return send_file(
            excel_file,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=filename
        )
    except Exception as e:
        flash(f'匯出失敗: {str(e)}', 'error')
        current_app.logger.error(f"匯出盤點套用報告失敗: {str(e)}")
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

