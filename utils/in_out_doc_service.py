"""
成品 / 原材料出入库单业务：草稿保存、编辑、删除、过账。
Web 路由与 JSON API 共用，保证库存校验与账面更新只走同一套逻辑。
"""
from datetime import datetime, date

from extensions import db
from models import (
    Item, Location, InOutDoc, InOutLine, StockMovement,
    RawItem, RawInOutDoc, RawInOutLine, RawStockMovement,
)
from utils.inventory_helpers import (
    apply_movement_zone,
    next_inbound_doc_no,
    InsufficientStockError,
)
from utils.raw_material_helpers import (
    apply_raw_movement,
    next_raw_outbound_doc_no,
    RawInsufficientStockError,
)


STATUS_DRAFT = 'draft'
STATUS_POSTED = 'posted'


class InOutDocError(Exception):
    """出入库单业务错误，带 HTTP 状态码与机器可读 code。"""

    def __init__(self, message, status_code=400, code='validation_error'):
        self.message = message
        self.status_code = status_code
        self.code = code
        super().__init__(message)


def parse_date(value, field_name='doc_date'):
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if not value:
        raise InOutDocError(f'请填写{field_name}')
    try:
        return datetime.strptime(str(value).strip(), '%Y-%m-%d').date()
    except ValueError:
        raise InOutDocError('日期格式错误，应为 YYYY-MM-DD')


def normalize_status(value, default=STATUS_POSTED):
    if value is None or str(value).strip() == '':
        return default
    status = str(value).strip().lower()
    if status not in (STATUS_DRAFT, STATUS_POSTED):
        raise InOutDocError('status 只能是 draft 或 posted')
    return status


def _require_lines(lines):
    if not lines:
        raise InOutDocError('请至少添加一行有效明细（产品+数量）')


def _parse_int(value, default=0):
    if value is None or value == '':
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        raise InOutDocError('数量必须为整数')


def _parse_float(value, default=0.0):
    if value is None or value == '':
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        raise InOutDocError('数量必须为数字')


def parse_fg_lines(raw_lines):
    """规范化成品明细：[{item_id, qty_case, qty_inner, notes}]"""
    lines = []
    for raw in raw_lines or []:
        item_id = raw.get('item_id')
        try:
            item_id = int(item_id) if item_id not in (None, '') else None
        except (TypeError, ValueError):
            raise InOutDocError('产品 ID 无效')
        qty_case = _parse_int(raw.get('qty_case'), 0)
        qty_inner = _parse_int(raw.get('qty_inner'), 0)
        notes = (raw.get('notes') or '').strip() or None
        if not item_id:
            continue
        if qty_case == 0 and qty_inner == 0:
            continue
        if qty_case < 0 or qty_inner < 0:
            raise InOutDocError('箱数和包数不能为负数')
        lines.append({
            'item_id': item_id,
            'qty_case': qty_case,
            'qty_inner': qty_inner,
            'notes': notes,
        })
    _require_lines(lines)
    return lines


def parse_raw_lines(raw_lines):
    """规范化原材料明细：[{item_id, quantity, notes}]"""
    lines = []
    for raw in raw_lines or []:
        item_id = raw.get('item_id')
        try:
            item_id = int(item_id) if item_id not in (None, '') else None
        except (TypeError, ValueError):
            raise InOutDocError('原材料 ID 无效')
        quantity = _parse_float(raw.get('quantity'), 0)
        notes = (raw.get('notes') or '').strip() or None
        if not item_id:
            continue
        if quantity == 0:
            continue
        if quantity < 0:
            raise InOutDocError('数量不能为负数')
        lines.append({
            'item_id': item_id,
            'quantity': quantity,
            'notes': notes,
        })
    _require_lines(lines)
    return lines


def parse_fg_lines_from_form(form):
    raw_lines = []
    for key in form:
        if key.startswith('item_id_') and form.get(key):
            idx = key.replace('item_id_', '', 1)
            raw_lines.append({
                'item_id': form.get(f'item_id_{idx}'),
                'qty_case': form.get(f'qty_case_{idx}'),
                'qty_inner': form.get(f'qty_inner_{idx}'),
                'notes': form.get(f'notes_{idx}'),
            })
    return parse_fg_lines(raw_lines)


def parse_raw_lines_from_form(form):
    raw_lines = []
    for key in form:
        if key.startswith('item_id_') and form.get(key):
            idx = key.replace('item_id_', '', 1)
            raw_lines.append({
                'item_id': form.get(f'item_id_{idx}'),
                'quantity': form.get(f'quantity_{idx}'),
                'notes': form.get(f'notes_{idx}'),
            })
    return parse_raw_lines(raw_lines)


def _get_active_location(location_id):
    if not location_id:
        raise InOutDocError('请选择库区')
    try:
        location_id = int(location_id)
    except (TypeError, ValueError):
        raise InOutDocError('库区无效')
    loc = Location.query.get(location_id)
    if not loc or not loc.is_active:
        raise InOutDocError('库区无效或已封存')
    return loc


def _get_active_item(item_id):
    item = Item.query.get(item_id)
    if not item or not item.is_active:
        raise InOutDocError(f'产品不存在或已停用（ID {item_id}）')
    return item


def _get_active_raw_item(item_id):
    item = RawItem.query.get(item_id)
    if not item or not item.is_active:
        raise InOutDocError(f'原材料不存在或已停用（ID {item_id}）')
    return item


def _validate_fg_lines(lines):
    for line in lines:
        _get_active_item(line['item_id'])


def _validate_raw_lines(lines):
    for line in lines:
        _get_active_raw_item(line['item_id'])


def _replace_fg_lines(doc, lines):
    InOutLine.query.filter_by(doc_id=doc.id).delete()
    db.session.flush()
    for line in lines:
        db.session.add(InOutLine(
            doc_id=doc.id,
            item_id=line['item_id'],
            qty_case=line['qty_case'],
            qty_inner=line['qty_inner'],
            notes=line['notes'],
        ))
    db.session.flush()


def _replace_raw_lines(doc, lines):
    RawInOutLine.query.filter_by(doc_id=doc.id).delete()
    db.session.flush()
    for line in lines:
        db.session.add(RawInOutLine(
            doc_id=doc.id,
            item_id=line['item_id'],
            quantity=line['quantity'],
            notes=line['notes'],
        ))
    db.session.flush()


def _fg_already_moved(doc_id):
    return StockMovement.query.filter_by(in_out_doc_id=doc_id).first() is not None


def _raw_already_moved(doc_id):
    return RawStockMovement.query.filter_by(in_out_doc_id=doc_id).first() is not None


def _apply_fg_stock(doc, user_id):
    _get_active_location(doc.location_id)
    if not doc.lines:
        raise InOutDocError('请至少添加一行有效明细（产品+数量）')
    for line in doc.lines:
        _get_active_item(line.item_id)
        try:
            apply_movement_zone(
                line.item_id, doc.location_id, doc.doc_type,
                line.qty_case, line.qty_inner,
                user_id=user_id, notes=line.notes, in_out_doc_id=doc.id,
            )
        except InsufficientStockError as e:
            raise InOutDocError(str(e), status_code=400, code='insufficient_stock')


def _apply_raw_stock(doc, user_id):
    if not doc.lines:
        raise InOutDocError('请至少添加一行有效明细（产品+数量）')
    for line in doc.lines:
        _get_active_raw_item(line.item_id)
        try:
            apply_raw_movement(
                line.item_id, doc.doc_type, line.quantity,
                user_id=user_id, notes=line.notes, in_out_doc_id=doc.id,
            )
        except RawInsufficientStockError as e:
            raise InOutDocError(str(e), status_code=400, code='insufficient_stock')


def _mark_posted(doc, user_id):
    now = datetime.utcnow()
    doc.status = STATUS_POSTED
    doc.posted_at = now
    doc.posted_by_id = user_id
    doc.updated_at = now


def get_fg_doc(doc_id):
    doc = InOutDoc.query.get(doc_id)
    if not doc:
        raise InOutDocError('单据不存在', status_code=404, code='not_found')
    return doc


def get_raw_doc(doc_id):
    doc = RawInOutDoc.query.get(doc_id)
    if not doc:
        raise InOutDocError('单据不存在', status_code=404, code='not_found')
    return doc


def _ensure_draft(doc, action='操作'):
    if not doc.is_draft():
        raise InOutDocError(
            f'已过账单据不可{action}',
            status_code=409,
            code='already_posted',
        )


def create_fg_doc(*, doc_type, location_id, doc_date, lines, user_id,
                  invoice_number=None, doc_no=None, as_draft=False, commit=True):
    if doc_type not in ('in', 'out'):
        raise InOutDocError('doc_type 只能是 in 或 out')
    loc = _get_active_location(location_id)
    doc_date = parse_date(doc_date)
    lines = parse_fg_lines(lines)
    _validate_fg_lines(lines)
    invoice_number = (invoice_number or '').strip() or None

    if doc_type == 'in':
        doc_no = next_inbound_doc_no(doc_date)
        if InOutDoc.query.filter_by(doc_no=doc_no).first():
            raise InOutDocError('当日入库单号冲突，请重试', status_code=409, code='doc_no_conflict')
    else:
        doc_no = (doc_no or '').strip()
        if not doc_no:
            raise InOutDocError('请填写出库单号')
        if InOutDoc.query.filter_by(doc_no=doc_no).first():
            raise InOutDocError(f'单号「{doc_no}」已存在', status_code=409, code='doc_no_conflict')
        invoice_number = doc_no

    now = datetime.utcnow()
    doc = InOutDoc(
        doc_no=doc_no,
        doc_type=doc_type,
        location_id=loc.id,
        doc_date=doc_date,
        invoice_number=invoice_number,
        status=STATUS_DRAFT if as_draft else STATUS_POSTED,
        created_by_id=user_id,
        created_at=now,
        updated_at=now,
    )
    try:
        db.session.add(doc)
        db.session.flush()
        _replace_fg_lines(doc, lines)

        if not as_draft:
            _apply_fg_stock(doc, user_id)
            _mark_posted(doc, user_id)

        if commit:
            db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return doc


def update_fg_draft(doc_id, *, location_id, doc_date, lines, user_id,
                    invoice_number=None, doc_no=None, commit=True):
    doc = get_fg_doc(doc_id)
    _ensure_draft(doc, '编辑')
    loc = _get_active_location(location_id)
    doc_date = parse_date(doc_date)
    lines = parse_fg_lines(lines)
    _validate_fg_lines(lines)
    invoice_number = (invoice_number or '').strip() or None

    if doc.doc_type == 'out':
        new_doc_no = (doc_no or '').strip() or doc.doc_no
        if new_doc_no != doc.doc_no and InOutDoc.query.filter_by(doc_no=new_doc_no).first():
            raise InOutDocError(f'单号「{new_doc_no}」已存在', status_code=409, code='doc_no_conflict')
        doc.doc_no = new_doc_no
        doc.invoice_number = new_doc_no
    else:
        doc.invoice_number = invoice_number

    try:
        doc.location_id = loc.id
        doc.doc_date = doc_date
        doc.updated_at = datetime.utcnow()
        _replace_fg_lines(doc, lines)
        if commit:
            db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return doc


def delete_fg_draft(doc_id, commit=True):
    doc = get_fg_doc(doc_id)
    _ensure_draft(doc, '删除')
    db.session.delete(doc)
    if commit:
        db.session.commit()
    return True


def post_fg_doc(doc_id, user_id, commit=True):
    doc = get_fg_doc(doc_id)
    if doc.is_posted() or _fg_already_moved(doc.id):
        raise InOutDocError('单据已过账，不能重复过账', status_code=409, code='already_posted')
    # 先占用状态，防止并发重复过账；失败时由调用方 rollback
    claimed = (
        InOutDoc.query
        .filter_by(id=doc.id, status=STATUS_DRAFT)
        .update({'status': STATUS_POSTED}, synchronize_session=False)
    )
    if claimed != 1:
        raise InOutDocError('单据已过账，不能重复过账', status_code=409, code='already_posted')
    db.session.flush()
    db.session.refresh(doc)
    try:
        _apply_fg_stock(doc, user_id)
        _mark_posted(doc, user_id)
        if commit:
            db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return doc


def create_raw_doc(*, doc_type, doc_date, lines, user_id,
                   doc_no=None, notes=None, as_draft=False, commit=True):
    if doc_type not in ('in', 'out'):
        raise InOutDocError('doc_type 只能是 in 或 out')
    doc_date = parse_date(doc_date)
    lines = parse_raw_lines(lines)
    _validate_raw_lines(lines)
    notes = (notes or '').strip() or None

    if doc_type == 'in':
        doc_no = (doc_no or '').strip()
        if not doc_no:
            raise InOutDocError('请填写 Invoice Number')
        if RawInOutDoc.query.filter_by(doc_no=doc_no).first():
            raise InOutDocError(f'单号「{doc_no}」已存在', status_code=409, code='doc_no_conflict')
    else:
        doc_no = next_raw_outbound_doc_no(doc_date)
        if RawInOutDoc.query.filter_by(doc_no=doc_no).first():
            raise InOutDocError('当日出库单号冲突，请重试', status_code=409, code='doc_no_conflict')

    now = datetime.utcnow()
    doc = RawInOutDoc(
        doc_no=doc_no,
        doc_type=doc_type,
        doc_date=doc_date,
        notes=notes,
        status=STATUS_DRAFT if as_draft else STATUS_POSTED,
        created_by_id=user_id,
        created_at=now,
        updated_at=now,
    )
    try:
        db.session.add(doc)
        db.session.flush()
        _replace_raw_lines(doc, lines)

        if not as_draft:
            _apply_raw_stock(doc, user_id)
            _mark_posted(doc, user_id)

        if commit:
            db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return doc


def update_raw_draft(doc_id, *, doc_date, lines, user_id,
                     doc_no=None, notes=None, commit=True):
    doc = get_raw_doc(doc_id)
    _ensure_draft(doc, '编辑')
    doc_date = parse_date(doc_date)
    lines = parse_raw_lines(lines)
    _validate_raw_lines(lines)
    notes = (notes or '').strip() or None

    if doc.doc_type == 'in':
        new_doc_no = (doc_no or '').strip() or doc.doc_no
        if not new_doc_no:
            raise InOutDocError('请填写 Invoice Number')
        if new_doc_no != doc.doc_no and RawInOutDoc.query.filter_by(doc_no=new_doc_no).first():
            raise InOutDocError(f'单号「{new_doc_no}」已存在', status_code=409, code='doc_no_conflict')
        doc.doc_no = new_doc_no

    try:
        doc.doc_date = doc_date
        doc.notes = notes
        doc.updated_at = datetime.utcnow()
        _replace_raw_lines(doc, lines)
        if commit:
            db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return doc


def delete_raw_draft(doc_id, commit=True):
    doc = get_raw_doc(doc_id)
    _ensure_draft(doc, '删除')
    db.session.delete(doc)
    if commit:
        db.session.commit()
    return True


def post_raw_doc(doc_id, user_id, commit=True):
    doc = get_raw_doc(doc_id)
    if doc.is_posted() or _raw_already_moved(doc.id):
        raise InOutDocError('单据已过账，不能重复过账', status_code=409, code='already_posted')
    claimed = (
        RawInOutDoc.query
        .filter_by(id=doc.id, status=STATUS_DRAFT)
        .update({'status': STATUS_POSTED}, synchronize_session=False)
    )
    if claimed != 1:
        raise InOutDocError('单据已过账，不能重复过账', status_code=409, code='already_posted')
    db.session.flush()
    db.session.refresh(doc)
    try:
        _apply_raw_stock(doc, user_id)
        _mark_posted(doc, user_id)
        if commit:
            db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return doc


def query_fg_docs(*, status=None, doc_type=None, doc_no=None, date_from=None,
                  date_to=None, location_id=None, created_by_id=None, item_id=None):
    q = InOutDoc.query
    if status:
        status = normalize_status(status)
        q = q.filter(InOutDoc.status == status)
    if doc_type in ('in', 'out'):
        q = q.filter(InOutDoc.doc_type == doc_type)
    if doc_no:
        q = q.filter(InOutDoc.doc_no.ilike(f'%{doc_no}%'))
    if date_from:
        q = q.filter(InOutDoc.doc_date >= parse_date(date_from, 'date_from'))
    if date_to:
        q = q.filter(InOutDoc.doc_date <= parse_date(date_to, 'date_to'))
    if location_id:
        q = q.filter(InOutDoc.location_id == int(location_id))
    if created_by_id:
        q = q.filter(InOutDoc.created_by_id == int(created_by_id))
    if item_id:
        q = q.join(InOutLine).filter(InOutLine.item_id == int(item_id)).distinct()
    return q.order_by(InOutDoc.created_at.desc())


def query_raw_docs(*, status=None, doc_type=None, doc_no=None, date_from=None, date_to=None):
    q = RawInOutDoc.query
    if status:
        status = normalize_status(status)
        q = q.filter(RawInOutDoc.status == status)
    if doc_type in ('in', 'out'):
        q = q.filter(RawInOutDoc.doc_type == doc_type)
    if doc_no:
        q = q.filter(RawInOutDoc.doc_no.ilike(f'%{doc_no}%'))
    if date_from:
        q = q.filter(RawInOutDoc.doc_date >= parse_date(date_from, 'date_from'))
    if date_to:
        q = q.filter(RawInOutDoc.doc_date <= parse_date(date_to, 'date_to'))
    return q.order_by(RawInOutDoc.created_at.desc())


def serialize_fg_doc(doc, include_lines=True):
    data = {
        'id': doc.id,
        'doc_no': doc.doc_no,
        'doc_type': doc.doc_type,
        'status': doc.status or STATUS_POSTED,
        'location_id': doc.location_id,
        'location_name': doc.location.name if doc.location else None,
        'doc_date': doc.doc_date.isoformat() if doc.doc_date else None,
        'invoice_number': doc.invoice_number,
        'created_at': doc.created_at.isoformat() if doc.created_at else None,
        'updated_at': doc.updated_at.isoformat() if doc.updated_at else None,
        'created_by_id': doc.created_by_id,
        'created_by': doc.created_by.username if doc.created_by else None,
        'posted_at': doc.posted_at.isoformat() if doc.posted_at else None,
        'posted_by_id': doc.posted_by_id,
        'posted_by': doc.posted_by.username if doc.posted_by else None,
        'line_count': len(doc.lines),
    }
    if include_lines:
        data['lines'] = [
            {
                'id': line.id,
                'item_id': line.item_id,
                'item_code': line.item.item_code if line.item else None,
                'item_name': line.item.name if line.item else None,
                'qty_case': line.qty_case,
                'qty_inner': line.qty_inner,
                'notes': line.notes,
            }
            for line in doc.lines
        ]
    return data


def serialize_raw_doc(doc, include_lines=True):
    data = {
        'id': doc.id,
        'doc_no': doc.doc_no,
        'doc_type': doc.doc_type,
        'status': doc.status or STATUS_POSTED,
        'doc_date': doc.doc_date.isoformat() if doc.doc_date else None,
        'notes': doc.notes,
        'created_at': doc.created_at.isoformat() if doc.created_at else None,
        'updated_at': doc.updated_at.isoformat() if doc.updated_at else None,
        'created_by_id': doc.created_by_id,
        'created_by': doc.created_by.username if doc.created_by else None,
        'posted_at': doc.posted_at.isoformat() if doc.posted_at else None,
        'posted_by_id': doc.posted_by_id,
        'posted_by': doc.posted_by.username if doc.posted_by else None,
        'line_count': len(doc.lines),
    }
    if include_lines:
        data['lines'] = [
            {
                'id': line.id,
                'item_id': line.item_id,
                'item_code': line.item.item_code if line.item else None,
                'item_name': line.item.name if line.item else None,
                'unit': line.item.unit if line.item else None,
                'quantity': line.quantity,
                'notes': line.notes,
            }
            for line in doc.lines
        ]
    return data
