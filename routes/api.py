"""
JSON API v1：认证 + 成品/原材料出入库单（含草稿）。
未登录或权限不足时返回 JSON，不重定向到 HTML 登录页。
"""
from functools import wraps

from flask import Blueprint, jsonify, request
from flask_login import login_user, logout_user, current_user

from models import User
from utils.in_out_doc_service import (
    InOutDocError,
    STATUS_DRAFT,
    create_fg_doc, update_fg_draft, delete_fg_draft, post_fg_doc,
    create_raw_doc, update_raw_draft, delete_raw_draft, post_raw_doc,
    get_fg_doc, get_raw_doc, query_fg_docs, query_raw_docs,
    serialize_fg_doc, serialize_raw_doc, normalize_status,
)

bp = Blueprint('api', __name__)


def _json_error(message, status_code=400, code='error'):
    return jsonify({'error': {'code': code, 'message': message}}), status_code


def api_login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated:
            return _json_error('请先登录', 401, 'unauthorized')
        return f(*args, **kwargs)
    return decorated


def api_manager_required(f):
    @wraps(f)
    @api_login_required
    def decorated(*args, **kwargs):
        if not current_user.is_manager():
            return _json_error('需要经理或管理员权限', 403, 'forbidden')
        return f(*args, **kwargs)
    return decorated


def _handle_doc_error(exc):
    return _json_error(exc.message, exc.status_code, exc.code)


def _pagination_args():
    page = request.args.get('page', 1, type=int) or 1
    per_page = request.args.get('per_page', 20, type=int) or 20
    page = max(1, page)
    per_page = min(max(1, per_page), 100)
    return page, per_page


def _list_payload(pagination, serializer):
    return {
        'items': [serializer(doc, include_lines=False) for doc in pagination.items],
        'page': pagination.page,
        'per_page': pagination.per_page,
        'total': pagination.total,
        'pages': pagination.pages,
    }


def _wants_draft(payload):
    status = normalize_status(payload.get('status'), default='posted')
    return status == STATUS_DRAFT


# ---------- 认证 ----------

@bp.route('/auth/login', methods=['POST'])
def api_login():
    payload = request.get_json(silent=True) or {}
    username = (payload.get('username') or '').strip()
    password = payload.get('password') or ''
    if not username or not password:
        return _json_error('请提供 username 和 password', 400, 'validation_error')
    user = User.query.filter_by(username=username).first()
    if not user or not user.check_password(password) or not user.is_active:
        return _json_error('用户名或密码错误', 401, 'unauthorized')
    login_user(user)
    return jsonify({
        'user': {
            'id': user.id,
            'username': user.username,
            'role': user.role,
        }
    })


@bp.route('/auth/logout', methods=['POST'])
@api_login_required
def api_logout():
    logout_user()
    return jsonify({'ok': True})


@bp.route('/auth/me', methods=['GET'])
@api_login_required
def api_me():
    return jsonify({
        'user': {
            'id': current_user.id,
            'username': current_user.username,
            'role': current_user.role,
        }
    })


# ---------- 成品出入库单 ----------

@bp.route('/in-out-docs', methods=['GET'])
@api_manager_required
def fg_docs_list():
    try:
        q = query_fg_docs(
            status=request.args.get('status') or None,
            doc_type=request.args.get('doc_type') or None,
            doc_no=request.args.get('doc_no') or None,
            date_from=request.args.get('date_from') or None,
            date_to=request.args.get('date_to') or None,
            location_id=request.args.get('location_id', type=int),
            created_by_id=request.args.get('created_by_id', type=int),
            item_id=request.args.get('item_id', type=int),
        )
    except InOutDocError as e:
        return _handle_doc_error(e)
    page, per_page = _pagination_args()
    pagination = q.paginate(page=page, per_page=per_page, error_out=False)
    return jsonify(_list_payload(pagination, serialize_fg_doc))


@bp.route('/in-out-docs', methods=['POST'])
@api_manager_required
def fg_docs_create():
    payload = request.get_json(silent=True) or {}
    try:
        as_draft = _wants_draft(payload)
        doc = create_fg_doc(
            doc_type=payload.get('doc_type'),
            location_id=payload.get('location_id'),
            doc_date=payload.get('doc_date'),
            invoice_number=payload.get('invoice_number'),
            doc_no=payload.get('doc_no'),
            lines=payload.get('lines') or [],
            user_id=current_user.id,
            as_draft=as_draft,
        )
    except InOutDocError as e:
        return _handle_doc_error(e)
    return jsonify(serialize_fg_doc(doc)), 201


@bp.route('/in-out-docs/<int:doc_id>', methods=['GET'])
@api_manager_required
def fg_docs_detail(doc_id):
    try:
        doc = get_fg_doc(doc_id)
    except InOutDocError as e:
        return _handle_doc_error(e)
    return jsonify(serialize_fg_doc(doc))


@bp.route('/in-out-docs/<int:doc_id>', methods=['PUT', 'PATCH'])
@api_manager_required
def fg_docs_update(doc_id):
    payload = request.get_json(silent=True) or {}
    try:
        doc = get_fg_doc(doc_id)
        updated = update_fg_draft(
            doc.id,
            location_id=payload.get('location_id', doc.location_id),
            doc_date=payload.get('doc_date', doc.doc_date.isoformat() if doc.doc_date else None),
            invoice_number=payload.get('invoice_number', doc.invoice_number),
            doc_no=payload.get('doc_no', doc.doc_no),
            lines=payload.get('lines') if 'lines' in payload else [
                {
                    'item_id': line.item_id,
                    'qty_case': line.qty_case,
                    'qty_inner': line.qty_inner,
                    'notes': line.notes,
                }
                for line in doc.lines
            ],
            user_id=current_user.id,
        )
    except InOutDocError as e:
        return _handle_doc_error(e)
    return jsonify(serialize_fg_doc(updated))


@bp.route('/in-out-docs/<int:doc_id>', methods=['DELETE'])
@api_manager_required
def fg_docs_delete(doc_id):
    try:
        delete_fg_draft(doc_id)
    except InOutDocError as e:
        return _handle_doc_error(e)
    return jsonify({'ok': True, 'id': doc_id})


@bp.route('/in-out-docs/<int:doc_id>/post', methods=['POST'])
@api_manager_required
def fg_docs_post(doc_id):
    try:
        doc = post_fg_doc(doc_id, current_user.id)
    except InOutDocError as e:
        return _handle_doc_error(e)
    return jsonify(serialize_fg_doc(doc))


# ---------- 原材料出入库单 ----------

@bp.route('/raw-in-out-docs', methods=['GET'])
@api_manager_required
def raw_docs_list():
    try:
        q = query_raw_docs(
            status=request.args.get('status') or None,
            doc_type=request.args.get('doc_type') or None,
            doc_no=request.args.get('doc_no') or None,
            date_from=request.args.get('date_from') or None,
            date_to=request.args.get('date_to') or None,
        )
    except InOutDocError as e:
        return _handle_doc_error(e)
    page, per_page = _pagination_args()
    pagination = q.paginate(page=page, per_page=per_page, error_out=False)
    return jsonify(_list_payload(pagination, serialize_raw_doc))


@bp.route('/raw-in-out-docs', methods=['POST'])
@api_manager_required
def raw_docs_create():
    payload = request.get_json(silent=True) or {}
    try:
        as_draft = _wants_draft(payload)
        doc = create_raw_doc(
            doc_type=payload.get('doc_type'),
            doc_date=payload.get('doc_date'),
            doc_no=payload.get('doc_no'),
            notes=payload.get('notes'),
            lines=payload.get('lines') or [],
            user_id=current_user.id,
            as_draft=as_draft,
        )
    except InOutDocError as e:
        return _handle_doc_error(e)
    return jsonify(serialize_raw_doc(doc)), 201


@bp.route('/raw-in-out-docs/<int:doc_id>', methods=['GET'])
@api_manager_required
def raw_docs_detail(doc_id):
    try:
        doc = get_raw_doc(doc_id)
    except InOutDocError as e:
        return _handle_doc_error(e)
    return jsonify(serialize_raw_doc(doc))


@bp.route('/raw-in-out-docs/<int:doc_id>', methods=['PUT', 'PATCH'])
@api_manager_required
def raw_docs_update(doc_id):
    payload = request.get_json(silent=True) or {}
    try:
        doc = get_raw_doc(doc_id)
        updated = update_raw_draft(
            doc.id,
            doc_date=payload.get('doc_date', doc.doc_date.isoformat() if doc.doc_date else None),
            doc_no=payload.get('doc_no', doc.doc_no),
            notes=payload.get('notes', doc.notes),
            lines=payload.get('lines') if 'lines' in payload else [
                {
                    'item_id': line.item_id,
                    'quantity': line.quantity,
                    'notes': line.notes,
                }
                for line in doc.lines
            ],
            user_id=current_user.id,
        )
    except InOutDocError as e:
        return _handle_doc_error(e)
    return jsonify(serialize_raw_doc(updated))


@bp.route('/raw-in-out-docs/<int:doc_id>', methods=['DELETE'])
@api_manager_required
def raw_docs_delete(doc_id):
    try:
        delete_raw_draft(doc_id)
    except InOutDocError as e:
        return _handle_doc_error(e)
    return jsonify({'ok': True, 'id': doc_id})


@bp.route('/raw-in-out-docs/<int:doc_id>/post', methods=['POST'])
@api_manager_required
def raw_docs_post(doc_id):
    try:
        doc = post_raw_doc(doc_id, current_user.id)
    except InOutDocError as e:
        return _handle_doc_error(e)
    return jsonify(serialize_raw_doc(doc))
