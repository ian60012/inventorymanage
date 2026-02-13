"""
原材料帳面與出入庫輔助：單一數量、無庫區
"""
from datetime import date
from extensions import db
from models import RawItem, RawItemInventory, RawStockMovement, RawInOutDoc


class RawInsufficientStockError(ValueError):
    """原材料庫存不足異常"""
    pass


def get_or_create_raw_inventory(item_id):
    """獲取或建立該 RawItem 的 RawItemInventory（無則建立 quantity=0）"""
    inv = RawItemInventory.query.filter_by(item_id=item_id).first()
    if inv is None:
        inv = RawItemInventory(item_id=item_id, quantity=0)
        db.session.add(inv)
        db.session.flush()
    return inv


def apply_raw_movement(item_id, movement_type, quantity, user_id=None, notes=None,
                       in_out_doc_id=None):
    """
    記錄原材料出入庫或調整並更新當前帳面。
    movement_type: 'in' | 'out' | 'adjustment'
    quantity: 正數（adjustment 時可為正或負）
    """
    inv = get_or_create_raw_inventory(item_id)
    quantity = float(quantity or 0)

    if movement_type == 'in':
        inv.quantity += quantity
    elif movement_type == 'out':
        if inv.quantity < quantity:
            item = RawItem.query.get(item_id)
            raise RawInsufficientStockError(
                f'原材料庫存不足：{item.item_code if item else ""} '
                f'現有 {inv.quantity}{item.unit if item else ""}，'
                f'嘗試出庫 {quantity}{item.unit if item else ""}'
            )
        inv.quantity -= quantity
    elif movement_type == 'adjustment':
        inv.quantity += quantity  # adjustment 可為正或負

    rec = RawStockMovement(
        item_id=item_id,
        movement_type=movement_type,
        quantity=quantity,
        notes=notes,
        user_id=user_id,
        in_out_doc_id=in_out_doc_id,
    )
    db.session.add(rec)
    db.session.flush()
    return rec


def next_raw_outbound_doc_no(doc_date):
    """生成當日下一張原材料出庫單號，格式 RM-20260212-001"""
    prefix = 'RM-' + doc_date.strftime('%Y%m%d') + '-'
    last = (
        RawInOutDoc.query
        .filter(RawInOutDoc.doc_type == 'out', RawInOutDoc.doc_no.like(prefix + '%'))
        .order_by(RawInOutDoc.doc_no.desc())
        .first()
    )
    if not last:
        seq = 1
    else:
        try:
            seq = int(last.doc_no.split('-')[-1]) + 1
        except (IndexError, ValueError):
            seq = 1
    return f'{prefix}{seq:03d}'
