"""Manage business labels for finished-goods SKUs."""
from unicodedata import normalize

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_wtf import FlaskForm
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.exc import StaleDataError

from extensions import db
from models import Item, SkuTag
from routes.admin import admin_required
from utils.sku_tags import sku_tag_choices

bp = Blueprint('sku_tags', __name__)


def tag_name():
    return normalize('NFKC', request.form.get('name', '')).strip()


def manage_url(tag_id=None):
    return url_for('sku_tags.manage', tag_id=tag_id)


@bp.route('', methods=['GET', 'POST'])
@admin_required
def manage():
    csrf_form = FlaskForm()
    if request.method == 'POST':
        if not csrf_form.validate_on_submit():
            flash('表单已失效，请刷新后重试。', 'error')
            return redirect(manage_url())
        name = tag_name()
        if not 1 <= len(name) <= 60:
            flash('请输入 1 至 60 个字符作为标签名称。', 'error')
            return redirect(manage_url())
        tag = SkuTag(name=name, name_key=name.casefold())
        db.session.add(tag)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash('该标签名称已存在。', 'error')
            return redirect(manage_url())
        flash('SKU 标签已创建。请勾选要加入的成品。', 'success')
        return redirect(manage_url(tag.id))

    tags = sku_tag_choices()
    selected_id = request.args.get('tag_id', type=int)
    active_tag = next((tag for tag in tags if tag.id == selected_id), tags[0] if tags else None)
    items = Item.query.options(selectinload(Item.sku_tags)).order_by(Item.item_code).all() if active_tag else []
    return render_template(
        'admin/sku_tags.html',
        tags=tags,
        active_tag=active_tag,
        items=items,
        selected_ids={item.id for item in active_tag.items} if active_tag else set(),
        csrf_form=csrf_form,
    )


@bp.post('/<int:tag_id>')
@admin_required
def update(tag_id):
    tag = SkuTag.query.get_or_404(tag_id)
    destination = manage_url(tag.id)
    if not FlaskForm().validate_on_submit():
        flash('表单已失效，请刷新后重试。', 'error')
        return redirect(destination)
    if request.form.get('revision', type=int) != tag.revision:
        flash('标签已被更新，请核对最新选品后再保存。', 'error')
        return redirect(destination)
    name = tag_name()
    if not 1 <= len(name) <= 60:
        flash('请输入 1 至 60 个字符作为标签名称。', 'error')
        return redirect(destination)

    selected_ids = set(request.form.getlist('selected_items'))
    items = [item for item in Item.query.all() if str(item.id) in selected_ids]
    if len(items) != len(selected_ids):
        flash('部分 SKU 已不可用，请核对后重新保存。', 'error')
        return redirect(destination)

    tag.name = name
    tag.name_key = name.casefold()
    tag.items = items
    tag.revision += 1
    try:
        db.session.commit()
    except StaleDataError:
        db.session.rollback()
        flash('标签已被更新，请核对最新选品后再保存。', 'error')
    except IntegrityError:
        db.session.rollback()
        flash('该标签名称已存在。', 'error')
    else:
        flash(f'已保存「{name}」，包含 {len(items)} 个 SKU。', 'success')
    return redirect(destination)
