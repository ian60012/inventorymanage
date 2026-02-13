"""
原材料路由
"""
from flask import Blueprint, render_template, request, redirect, url_for, flash, current_app, send_file
from flask_login import login_required, current_user
from werkzeug.utils import secure_filename
from extensions import db
from models import (
    RawItem, RawItemInventory, RawInOutDoc, RawInOutLine,
    RawStockMovement, RawStocktakePlan, RawStocktakeLine, AuditLog,
)
from datetime import datetime, date
from pathlib import Path
import os
import json
from utils.raw_material_importer import import_raw_items_from_excel
from utils.raw_template_generator import generate_raw_import_template, RAW_TEMPLATE_DOWNLOAD_FILENAME
from utils.raw_material_helpers import (
    get_or_create_raw_inventory,
    apply_raw_movement,
    next_raw_outbound_doc_no,
    RawInsufficientStockError,
)

bp = Blueprint('raw_material', __name__)


def admin_required(f):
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
    from functools import wraps
    @wraps(f)
    @login_required
    def decorated_function(*args, **kwargs):
        if not current_user.is_manager():
            flash('需要经理或管理员权限', 'error')
            return redirect(url_for('main.dashboard'))
        return f(*args, **kwargs)
    return decorated_function


# ========== 原材料品项 ==========

@bp.route('/items')
@manager_required
def items_list():
    """原材料列表（搜索+状态筛选+分页）"""
    page = request.args.get('page', 1, type=int)
    per_page = 50
    search = request.args.get('search', '').strip()
    status = request.args.get('status', '').strip()

    q = RawItem.query
    if search:
        q = q.filter(db.or_(
            RawItem.item_code.ilike(f'%{search}%'),
            RawItem.name.ilike(f'%{search}%'),
        ))
    if status == 'active':
        q = q.filter_by(is_active=True)
    elif status == 'inactive':
        q = q.filter_by(is_active=False)

    items = q.order_by(RawItem.item_code).paginate(
        page=page, per_page=per_page, error_out=False
    )
    return render_template('raw_material/items_list.html', items=items, search=search, status=status)


@bp.route('/items/new', methods=['GET', 'POST'])
@admin_required
def item_new():
    """新增原材料"""
    if request.method == 'POST':
        item_code = (request.form.get('item_code') or '').strip()
        name = (request.form.get('name') or '').strip()
        spec = (request.form.get('spec') or '').strip() or None
        unit = (request.form.get('unit') or 'kg').strip()
        safety_stock_str = (request.form.get('safety_stock') or '').strip()
        safety_stock = float(safety_stock_str) if safety_stock_str else None

        if not item_code or not name:
            flash('请填写物料编码和名称', 'error')
            return redirect(url_for('raw_material.item_new'))
        if RawItem.query.filter_by(item_code=item_code).first():
            flash(f'物料编码「{item_code}」已存在', 'error')
            return redirect(url_for('raw_material.item_new'))

        # 安全库存计算参数
        max_du = (request.form.get('max_daily_usage') or '').strip()
        avg_du = (request.form.get('avg_daily_usage') or '').strip()
        max_lt = (request.form.get('max_lead_time_days') or '').strip()
        avg_lt = (request.form.get('avg_lead_time_days') or '').strip()

        item = RawItem(item_code=item_code, name=name, spec=spec, unit=unit,
                       safety_stock=safety_stock,
                       max_daily_usage=float(max_du) if max_du else None,
                       avg_daily_usage=float(avg_du) if avg_du else None,
                       max_lead_time_days=int(max_lt) if max_lt else None,
                       avg_lead_time_days=int(avg_lt) if avg_lt else None)
        db.session.add(item)
        db.session.flush()
        # 同时创建库存记录
        db.session.add(RawItemInventory(item_id=item.id, quantity=0))
        db.session.commit()
        flash(f'已新增原材料：{item_code}', 'success')
        return redirect(url_for('raw_material.items_list'))
    return render_template('raw_material/item_new.html')


@bp.route('/items/<int:item_id>/edit', methods=['GET', 'POST'])
@admin_required
def item_edit(item_id):
    """编辑原材料"""
    item = RawItem.query.get_or_404(item_id)
    if request.method == 'POST':
        item.name = (request.form.get('name') or '').strip()
        item.spec = (request.form.get('spec') or '').strip() or None
        item.unit = (request.form.get('unit') or 'kg').strip()
        item.is_active = request.form.get('is_active') == 'on'
        safety_stock_str = (request.form.get('safety_stock') or '').strip()
        item.safety_stock = float(safety_stock_str) if safety_stock_str else None
        # 安全库存计算参数
        max_du = (request.form.get('max_daily_usage') or '').strip()
        avg_du = (request.form.get('avg_daily_usage') or '').strip()
        max_lt = (request.form.get('max_lead_time_days') or '').strip()
        avg_lt = (request.form.get('avg_lead_time_days') or '').strip()
        item.max_daily_usage = float(max_du) if max_du else None
        item.avg_daily_usage = float(avg_du) if avg_du else None
        item.max_lead_time_days = int(max_lt) if max_lt else None
        item.avg_lead_time_days = int(avg_lt) if avg_lt else None
        db.session.commit()
        flash('原材料已更新', 'success')
        return redirect(url_for('raw_material.items_list'))
    return render_template('raw_material/item_edit.html', item=item)


@bp.route('/items/<int:item_id>/deactivate', methods=['POST'])
@admin_required
def deactivate_item(item_id):
    """停用原材料"""
    item = RawItem.query.get_or_404(item_id)
    item.is_active = False
    db.session.commit()
    flash('原材料已停用', 'success')
    return redirect(url_for('raw_material.items_list'))


# ========== 出入库单 ==========

@bp.route('/in-out-docs')
@manager_required
def in_out_docs_list():
    """原材料出入库单列表"""
    q = RawInOutDoc.query
    doc_type = request.args.get('doc_type')
    if doc_type in ('in', 'out'):
        q = q.filter(RawInOutDoc.doc_type == doc_type)
    doc_no = request.args.get('doc_no', '').strip()
    if doc_no:
        q = q.filter(RawInOutDoc.doc_no.ilike(f'%{doc_no}%'))
    date_from = request.args.get('date_from')
    if date_from:
        try:
            q = q.filter(RawInOutDoc.doc_date >= datetime.strptime(date_from, '%Y-%m-%d').date())
        except ValueError:
            pass
    date_to = request.args.get('date_to')
    if date_to:
        try:
            q = q.filter(RawInOutDoc.doc_date <= datetime.strptime(date_to, '%Y-%m-%d').date())
        except ValueError:
            pass

    q = q.order_by(RawInOutDoc.created_at.desc())
    page = request.args.get('page', 1, type=int)
    docs_page = q.paginate(page=page, per_page=20, error_out=False)
    return render_template(
        'raw_material/in_out_docs_list.html',
        docs_page=docs_page,
        doc_type=doc_type,
        doc_no=doc_no,
        date_from=date_from,
        date_to=date_to,
    )


@bp.route('/in-out-docs/in/new', methods=['GET', 'POST'])
@manager_required
def in_out_doc_new_in():
    """新建原材料入库单：单号 = 使用者输入 Invoice Number"""
    items = RawItem.query.filter_by(is_active=True).order_by(RawItem.item_code).all()
    if request.method == 'POST':
        doc_no = (request.form.get('doc_no') or '').strip()
        doc_date_str = request.form.get('doc_date')
        notes = (request.form.get('notes') or '').strip() or None
        if not doc_no or not doc_date_str:
            flash('请填写 Invoice Number 和日期', 'error')
            return redirect(url_for('raw_material.in_out_doc_new_in'))
        if RawInOutDoc.query.filter_by(doc_no=doc_no).first():
            flash(f'单号「{doc_no}」已存在', 'error')
            return redirect(url_for('raw_material.in_out_doc_new_in'))
        try:
            doc_date = datetime.strptime(doc_date_str, '%Y-%m-%d').date()
        except ValueError:
            flash('日期格式错误', 'error')
            return redirect(url_for('raw_material.in_out_doc_new_in'))

        doc = RawInOutDoc(
            doc_no=doc_no, doc_type='in', doc_date=doc_date,
            notes=notes, created_by_id=current_user.id,
        )
        db.session.add(doc)
        db.session.flush()

        line_count = 0
        for key in request.form:
            if key.startswith('item_id_') and request.form.get(key, type=int):
                idx = key.replace('item_id_', '')
                item_id = request.form.get(f'item_id_{idx}', type=int)
                quantity = request.form.get(f'quantity_{idx}', type=float) or 0
                line_notes = (request.form.get(f'notes_{idx}') or '').strip() or None
                if item_id and quantity != 0:
                    line = RawInOutLine(doc_id=doc.id, item_id=item_id,
                                        quantity=quantity, notes=line_notes)
                    db.session.add(line)
                    apply_raw_movement(item_id, 'in', quantity,
                                       user_id=current_user.id, notes=line_notes,
                                       in_out_doc_id=doc.id)
                    line_count += 1
        if line_count == 0:
            db.session.rollback()
            flash('请至少添加一行有效明细（产品+数量）', 'error')
            return redirect(url_for('raw_material.in_out_doc_new_in'))
        db.session.commit()
        flash(f'入库单 {doc_no} 已保存，共 {line_count} 行', 'success')
        return redirect(url_for('raw_material.in_out_doc_detail', doc_id=doc.id))

    today = date.today().isoformat()
    return render_template('raw_material/in_out_doc_form.html',
                           doc_type='in', items=items, today=today)


@bp.route('/in-out-docs/out/new', methods=['GET', 'POST'])
@manager_required
def in_out_doc_new_out():
    """新建原材料出库单：单号 = 自动生成 RM-YYYYMMDD-001"""
    items = RawItem.query.filter_by(is_active=True).order_by(RawItem.item_code).all()
    if request.method == 'POST':
        doc_date_str = request.form.get('doc_date')
        notes = (request.form.get('notes') or '').strip() or None
        if not doc_date_str:
            flash('请填写日期', 'error')
            return redirect(url_for('raw_material.in_out_doc_new_out'))
        try:
            doc_date = datetime.strptime(doc_date_str, '%Y-%m-%d').date()
        except ValueError:
            flash('日期格式错误', 'error')
            return redirect(url_for('raw_material.in_out_doc_new_out'))

        doc_no = next_raw_outbound_doc_no(doc_date)
        if RawInOutDoc.query.filter_by(doc_no=doc_no).first():
            flash('当日出库单号冲突，请重试', 'error')
            return redirect(url_for('raw_material.in_out_doc_new_out'))

        doc = RawInOutDoc(
            doc_no=doc_no, doc_type='out', doc_date=doc_date,
            notes=notes, created_by_id=current_user.id,
        )
        db.session.add(doc)
        db.session.flush()

        line_count = 0
        for key in request.form:
            if key.startswith('item_id_') and request.form.get(key, type=int):
                idx = key.replace('item_id_', '')
                item_id = request.form.get(f'item_id_{idx}', type=int)
                quantity = request.form.get(f'quantity_{idx}', type=float) or 0
                line_notes = (request.form.get(f'notes_{idx}') or '').strip() or None
                if item_id and quantity != 0:
                    line = RawInOutLine(doc_id=doc.id, item_id=item_id,
                                        quantity=quantity, notes=line_notes)
                    db.session.add(line)
                    try:
                        apply_raw_movement(item_id, 'out', quantity,
                                           user_id=current_user.id, notes=line_notes,
                                           in_out_doc_id=doc.id)
                    except RawInsufficientStockError as e:
                        db.session.rollback()
                        flash(str(e), 'error')
                        return redirect(url_for('raw_material.in_out_doc_new_out'))
                    line_count += 1
        if line_count == 0:
            db.session.rollback()
            flash('请至少添加一行有效明细', 'error')
            return redirect(url_for('raw_material.in_out_doc_new_out'))
        db.session.commit()
        flash(f'出库单 {doc_no} 已保存，共 {line_count} 行', 'success')
        return redirect(url_for('raw_material.in_out_doc_detail', doc_id=doc.id))

    today = date.today().isoformat()
    doc_no_preview = next_raw_outbound_doc_no(date.today())
    return render_template('raw_material/in_out_doc_form.html',
                           doc_type='out', items=items, today=today,
                           doc_no_preview=doc_no_preview)


@bp.route('/in-out-docs/<int:doc_id>')
@manager_required
def in_out_doc_detail(doc_id):
    """原材料出入库单详情"""
    doc = RawInOutDoc.query.get_or_404(doc_id)
    return render_template('raw_material/in_out_doc_detail.html', doc=doc)


# ========== 手动调帐 ==========

@bp.route('/inventory/adjust', methods=['GET', 'POST'])
@manager_required
def inventory_adjust():
    """原材料手动调帐：将指定产品的帐面设为指定值"""
    if request.method == 'POST':
        item_id = request.form.get('item_id', type=int)
        new_qty_str = request.form.get('quantity', '').strip()
        notes = request.form.get('notes', '').strip() or None
        if not item_id or new_qty_str == '':
            flash('请选择产品并填写数量', 'error')
            return redirect(url_for('raw_material.inventory_adjust'))
        item = RawItem.query.get(item_id)
        if not item or not item.is_active:
            flash('产品不存在或已停用', 'error')
            return redirect(url_for('raw_material.inventory_adjust'))

        new_qty = float(new_qty_str)
        inv = get_or_create_raw_inventory(item_id)
        old_qty = inv.quantity
        delta = new_qty - old_qty
        inv.quantity = new_qty
        rec = RawStockMovement(
            item_id=item_id,
            movement_type='adjustment',
            quantity=delta,
            notes=notes or f'手动调整 帐面 {old_qty} → {new_qty}',
            user_id=current_user.id,
        )
        db.session.add(rec)
        db.session.commit()
        flash(f'已调整帐面：{item.item_code} → {new_qty} {item.unit}', 'success')
        return redirect(url_for('raw_material.inventory_adjust'))

    items = RawItem.query.filter_by(is_active=True).order_by(RawItem.item_code).all()
    for item in items:
        get_or_create_raw_inventory(item.id)
    db.session.commit()
    return render_template('raw_material/inventory_adjust.html', items=items)


# ========== 异动记录 ==========

@bp.route('/movements')
@login_required
def movements():
    """原材料异动记录列表"""
    q = RawStockMovement.query
    item_id = request.args.get('item_id', type=int)
    if item_id:
        q = q.filter(RawStockMovement.item_id == item_id)
    movement_type = request.args.get('movement_type', '').strip()
    if movement_type in ('in', 'out', 'adjustment'):
        q = q.filter(RawStockMovement.movement_type == movement_type)

    q = q.order_by(RawStockMovement.created_at.desc())
    page = request.args.get('page', 1, type=int)
    movements_page = q.paginate(page=page, per_page=30, error_out=False)
    items = RawItem.query.filter_by(is_active=True).order_by(RawItem.item_code).all()
    return render_template('raw_material/movements.html',
                           movements_page=movements_page, items=items,
                           item_id=item_id, movement_type=movement_type)


# ========== 盘点 ==========

@bp.route('/stocktakes')
@login_required
def stocktakes_list():
    """原材料盘点计划列表"""
    page = request.args.get('page', 1, type=int)
    plans = RawStocktakePlan.query.order_by(RawStocktakePlan.created_at.desc()) \
        .paginate(page=page, per_page=20, error_out=False)
    return render_template('raw_material/stocktakes_list.html', plans=plans)


@bp.route('/stocktakes/new', methods=['GET', 'POST'])
@login_required
def new_stocktake():
    """创建原材料盘点计划（无库区选择）"""
    if request.method == 'POST':
        plan = RawStocktakePlan(
            name=request.form.get('name'),
            scope_text=request.form.get('scope_text'),
            base_date=datetime.strptime(request.form.get('base_date'), '%Y-%m-%d').date()
                      if request.form.get('base_date') else None,
            status='draft',
            created_by_id=current_user.id,
        )
        db.session.add(plan)
        db.session.flush()

        selected_items = request.form.getlist('selected_items')
        for item_id_str in selected_items:
            item = RawItem.query.get(int(item_id_str))
            if not item or not item.is_active:
                continue
            inv = get_or_create_raw_inventory(item.id)
            line = RawStocktakeLine(
                plan_id=plan.id,
                item_id=item.id,
                book_qty=inv.quantity,
            )
            db.session.add(line)

        db.session.commit()
        flash('原材料盘点计划已创建', 'success')
        return redirect(url_for('raw_material.stocktake_detail', plan_id=plan.id))

    items = RawItem.query.filter_by(is_active=True).order_by(RawItem.item_code).all()
    items_by_prefix = {}
    for item in items:
        prefix = item.item_code.split('-')[0] if '-' in item.item_code else item.item_code[:3]
        items_by_prefix.setdefault(prefix, []).append(item)
    return render_template('raw_material/new_stocktake.html', items_by_prefix=items_by_prefix)


@bp.route('/stocktakes/<int:plan_id>')
@login_required
def stocktake_detail(plan_id):
    """原材料盘点详情"""
    plan = RawStocktakePlan.query.get_or_404(plan_id)
    lines = RawStocktakeLine.query.filter_by(plan_id=plan_id) \
        .join(RawItem).order_by(RawItem.item_code).all()

    # 查詢套用紀錄
    apply_record = None
    if plan.status == 'applied':
        audit_logs = AuditLog.query.filter_by(action='raw_stocktake_apply') \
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

    return render_template('raw_material/stocktake_detail.html', plan=plan, lines=lines, apply_record=apply_record)


@bp.route('/stocktakes/<int:plan_id>/update_count', methods=['POST'])
@login_required
def update_stocktake_count(plan_id):
    """更新原材料盘点数量"""
    plan = RawStocktakePlan.query.get_or_404(plan_id)

    for line in plan.lines:
        lid = str(line.id)
        counted = request.form.get(f'counted_{lid}')
        notes = request.form.get(f'notes_{lid}')
        if counted is not None and counted != '':
            try:
                line.counted_qty = float(counted)
            except ValueError:
                pass
        if notes is not None:
            line.notes = notes

    new_status = request.form.get('status')
    if new_status and new_status != plan.status:
        allowed = RawStocktakePlan.VALID_TRANSITIONS.get(plan.status, [])
        if new_status in allowed:
            plan.status = new_status
        else:
            flash(f'状态不允许从「{plan.status}」变更为「{new_status}」', 'error')
            return redirect(url_for('raw_material.stocktake_detail', plan_id=plan_id))

    plan.updated_at = datetime.utcnow()
    db.session.commit()
    flash('盘点数据已更新', 'success')
    return redirect(url_for('raw_material.stocktake_detail', plan_id=plan_id))


@bp.route('/stocktakes/<int:plan_id>/apply', methods=['POST'])
@manager_required
def apply_stocktake(plan_id):
    """将原材料盘点结果套用到库存"""
    plan = RawStocktakePlan.query.get_or_404(plan_id)
    if plan.status != 'completed':
        flash('只有「已完成」状态的盘点计划才能套用库存', 'error')
        return redirect(url_for('raw_material.stocktake_detail', plan_id=plan_id))

    uncounted = [line.item.item_code for line in plan.lines
                 if line.counted_qty is None]
    if uncounted:
        flash(f'以下品项尚未填写盘点数量：{", ".join(uncounted[:10])}', 'error')
        return redirect(url_for('raw_material.stocktake_detail', plan_id=plan_id))

    adjustments = []
    for line in plan.lines:
        inv = get_or_create_raw_inventory(line.item_id)
        old_qty = inv.quantity
        delta = line.counted_qty - old_qty
        if delta == 0:
            continue
        inv.quantity = line.counted_qty
        item = RawItem.query.get(line.item_id)
        notes = (
            f'盘点套用（计划#{plan.id} {plan.name}）'
            f' 帐面 {old_qty} → 实盘 {line.counted_qty}'
        )
        rec = RawStockMovement(
            item_id=line.item_id,
            movement_type='adjustment',
            quantity=delta,
            notes=notes,
            user_id=current_user.id,
        )
        db.session.add(rec)
        adjustments.append({
            'item_code': item.item_code if item else '',
            'item_name': item.name if item else '',
            'unit': item.unit if item else '',
            'before_qty': old_qty,
            'after_qty': line.counted_qty,
            'delta': delta,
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
        action='raw_stocktake_apply',
        user_id=current_user.id,
        details=audit_details,
    )
    db.session.add(audit)
    db.session.commit()
    flash(f'盘点结果已套用库存，共调整 {applied_count} 个品项', 'success')
    return redirect(url_for('raw_material.stocktake_detail', plan_id=plan_id))


@bp.route('/stocktakes/<int:plan_id>/export_apply_report')
@login_required
def export_stocktake_apply_report(plan_id):
    """匯出原材料盤點套用報告為 Excel"""
    from utils.stocktake_apply_exporter import export_raw_apply_report_to_excel

    plan = RawStocktakePlan.query.get_or_404(plan_id)
    if plan.status != 'applied':
        flash('只有已套用的盤點計畫才能匯出套用報告', 'error')
        return redirect(url_for('raw_material.stocktake_detail', plan_id=plan_id))

    apply_record = None
    audit_logs = AuditLog.query.filter_by(action='raw_stocktake_apply') \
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
        return redirect(url_for('raw_material.stocktake_detail', plan_id=plan_id))

    try:
        excel_file = export_raw_apply_report_to_excel(plan, apply_record)
        safe_name = "".join(c for c in plan.name if c.isalnum() or c in (' ', '-', '_', '(', ')')).strip()
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"原材料盤點套用報告_{safe_name}_{timestamp}.xlsx"
        return send_file(
            excel_file,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=filename
        )
    except Exception as e:
        flash(f'匯出失敗: {str(e)}', 'error')
        return redirect(url_for('raw_material.stocktake_detail', plan_id=plan_id))


@bp.route('/stocktakes/<int:plan_id>/add_lines', methods=['GET', 'POST'])
@login_required
def add_stocktake_lines(plan_id):
    """向原材料盘点计划添加行"""
    plan = RawStocktakePlan.query.get_or_404(plan_id)

    if request.method == 'POST':
        selected_items = request.form.getlist('selected_items')
        if not selected_items:
            flash('请至少选择一种原材料', 'error')
            return redirect(url_for('raw_material.add_stocktake_lines', plan_id=plan_id))
        added_count = 0
        for item_id_str in selected_items:
            item = RawItem.query.get(int(item_id_str))
            if not item or not item.is_active:
                continue
            existing = RawStocktakeLine.query.filter_by(
                plan_id=plan.id, item_id=item.id).first()
            if not existing:
                inv = get_or_create_raw_inventory(item.id)
                line = RawStocktakeLine(
                    plan_id=plan.id,
                    item_id=item.id,
                    book_qty=inv.quantity,
                )
                db.session.add(line)
                added_count += 1
        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            flash(f'保存失败: {str(e)}', 'error')
            return redirect(url_for('raw_material.add_stocktake_lines', plan_id=plan_id))
        if added_count == 0:
            flash('所选品项均已在本盘点计划中，未新增行。', 'error')
        else:
            flash(f'已添加 {added_count} 条盘点行', 'success')
        return redirect(url_for('raw_material.stocktake_detail', plan_id=plan_id))

    items = RawItem.query.filter_by(is_active=True).order_by(RawItem.item_code).all()
    existing_item_ids = {line.item_id for line in plan.lines}
    items_by_prefix = {}
    for item in items:
        prefix = item.item_code.split('-')[0] if '-' in item.item_code else item.item_code[:3]
        items_by_prefix.setdefault(prefix, []).append(item)
    return render_template('raw_material/add_stocktake_lines.html',
                           plan=plan, items_by_prefix=items_by_prefix,
                           existing_item_ids=existing_item_ids)


@bp.route('/stocktakes/<int:plan_id>/delete', methods=['POST'])
@admin_required
def delete_stocktake(plan_id):
    """删除原材料盘点计划（仅Admin）"""
    plan = RawStocktakePlan.query.get_or_404(plan_id)
    plan_name = plan.name
    RawStocktakeLine.query.filter_by(plan_id=plan.id).delete()
    db.session.delete(plan)
    db.session.commit()
    flash(f'盘点计划 "{plan_name}" 已删除', 'success')
    return redirect(url_for('raw_material.stocktakes_list'))


# ========== Excel 批量匯入 ==========

@bp.route('/import', methods=['GET', 'POST'])
@admin_required
def import_raw_items():
    """批量匯入原材料（Excel 上傳）"""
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

        upload_folder = Path(current_app.config['UPLOAD_FOLDER'])
        filename = secure_filename(file.filename)
        file_path = upload_folder / filename
        file.save(str(file_path))

        try:
            result = import_raw_items_from_excel(str(file_path))
            flash(
                f'匯入成功！新增 {result["items_created"]} 个原材料，'
                f'更新 {result["items_updated"]} 个，'
                f'扫描 {result["raw_rows_scanned"]} 行，'
                f'去重后 {result["unique_items"]} 个唯一品项。',
                'success'
            )
        except ValueError as e:
            flash(f'匯入失败（格式错误）: {str(e)}', 'error')
        except Exception as e:
            import traceback
            current_app.logger.error(f"原材料匯入异常: {traceback.format_exc()}")
            flash(f'匯入失败: {str(e)}', 'error')
        finally:
            if file_path.exists():
                os.remove(file_path)

        return redirect(url_for('raw_material.import_raw_items'))

    recent_imports = AuditLog.query.filter_by(action='import_raw_materials_excel') \
        .order_by(AuditLog.created_at.desc()).limit(10).all()
    return render_template('raw_material/import_items.html', recent_imports=recent_imports)


@bp.route('/download_template')
@admin_required
def download_raw_template():
    """下载原材料匯入範本"""
    try:
        template_file = generate_raw_import_template()
        return send_file(
            template_file,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=RAW_TEMPLATE_DOWNLOAD_FILENAME,
        )
    except Exception as e:
        flash(f'生成范本失败: {str(e)}', 'error')
        return redirect(url_for('raw_material.import_raw_items'))
