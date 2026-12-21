"""
主路由
"""
from flask import Blueprint, render_template, redirect, url_for
from flask_login import login_required
from models import Item, StockMovement, StocktakePlan, RawItem, RawStockMovement

bp = Blueprint('main', __name__)


def _low_stock_items(limit=20):
    """当前账面（总包数）低于最低库存的品项列表，按缺口从大到小排序"""
    out = []
    for item in Item.query.filter_by(is_active=True).all():
        safety = item.safety_stock_packs()
        if safety is None:
            continue
        inv = item.inventory
        total = (inv.book_qty_case * max(1, item.packs_per_case or 1) + inv.book_qty_inner) if inv else 0
        if total < safety:
            out.append({
                'item': item,
                'book_case': inv.book_qty_case if inv else 0,
                'book_inner': inv.book_qty_inner if inv else 0,
                'total_packs': total,
                'safety_stock': safety,
            })
    out.sort(key=lambda x: x['safety_stock'] - x['total_packs'], reverse=True)
    return out[:limit]


def _raw_low_stock_items(limit=20):
    """原材料帐面低于安全库存的品项列表（优先使用公式计算值，否则使用手动输入值）"""
    out = []
    for item in RawItem.query.filter_by(is_active=True).all():
        safety = item.effective_safety_stock()
        if safety is None:
            continue
        inv = item.inventory
        qty = inv.quantity if inv else 0
        if qty < safety:
            out.append({
                'item': item,
                'quantity': qty,
                'safety_stock': safety,
            })
    out.sort(key=lambda x: x['safety_stock'] - x['quantity'], reverse=True)
    return out[:limit]


@bp.route('/')
def index():
    return redirect(url_for('main.dashboard'))

@bp.route('/dashboard')
@login_required
def dashboard():
    low_stock = _low_stock_items(limit=15)
    raw_low_stock = _raw_low_stock_items(limit=15)
    recent_movements = StockMovement.query.order_by(StockMovement.created_at.desc()).limit(10).all()
    recent_raw_movements = RawStockMovement.query.order_by(RawStockMovement.created_at.desc()).limit(10).all()
    recent_stocktakes = StocktakePlan.query.order_by(StocktakePlan.created_at.desc()).limit(5).all()
    return render_template(
        'main/dashboard.html',
        low_stock_items=low_stock,
        raw_low_stock_items=raw_low_stock,
        recent_movements=recent_movements,
        recent_raw_movements=recent_raw_movements,
        recent_stocktakes=recent_stocktakes,
    )
