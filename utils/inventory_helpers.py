"""
账面与出入库辅助：按 Item 维度的当前账面、出入库驱动、get_or_create
"""
from extensions import db
from models import Item, ItemInventory, StockMovement


def get_or_create_item_inventory(item_id):
    """获取或创建该 Item 的 ItemInventory（无则创建 0,0）"""
    inv = ItemInventory.query.filter_by(item_id=item_id).first()
    if inv is None:
        inv = ItemInventory(item_id=item_id, book_qty_case=0, book_qty_inner=0)
        db.session.add(inv)
        db.session.flush()
    return inv


def apply_movement(item_id, movement_type, qty_case, qty_inner, user_id=None, notes=None):
    """
    记录出入库或调整并更新当前账面。
    movement_type: 'in' | 'out' | 'adjustment'
    in: 账面增加；out: 账面减少；adjustment: 不按增减，见下方说明。
    若为 adjustment，这里仅记录流水；账面由调用方单独更新（如手动调整接口直接设 book_qty）。
    """
    inv = get_or_create_item_inventory(item_id)
    qty_case = int(qty_case or 0)
    qty_inner = int(qty_inner or 0)
    if movement_type == 'in':
        inv.book_qty_case += qty_case
        inv.book_qty_inner += qty_inner
    elif movement_type == 'out':
        inv.book_qty_case -= qty_case
        inv.book_qty_inner -= qty_inner
    # 'adjustment' 只记流水，不在这里改 inv，由调用方先改 inv 再记一条 adjustment
    rec = StockMovement(
        item_id=item_id,
        movement_type=movement_type,
        qty_case=qty_case,
        qty_inner=qty_inner,
        notes=notes,
        user_id=user_id,
    )
    db.session.add(rec)
    db.session.flush()
    return rec
