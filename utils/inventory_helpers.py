"""
账面与出入库辅助：按 Item 维度与按 Item+库区 维度
"""
from datetime import date
from extensions import db
from models import Item, ItemInventory, ItemZoneInventory, StockMovement, StockTransfer, InOutDoc


class InsufficientStockError(ValueError):
    """库存不足异常"""
    pass


def get_or_create_item_inventory(item_id):
    """获取或创建该 Item 的 ItemInventory（无则创建 0,0）"""
    inv = ItemInventory.query.filter_by(item_id=item_id).first()
    if inv is None:
        inv = ItemInventory(item_id=item_id, book_qty_case=0, book_qty_inner=0)
        db.session.add(inv)
        db.session.flush()
    return inv


def get_or_create_zone_inventory(item_id, location_id):
    """获取或创建该 Item 在指定库区的 ItemZoneInventory（无则创建 0,0）"""
    zi = ItemZoneInventory.query.filter_by(item_id=item_id, location_id=location_id).first()
    if zi is None:
        zi = ItemZoneInventory(
            item_id=item_id,
            location_id=location_id,
            book_qty_case=0,
            book_qty_inner=0,
        )
        db.session.add(zi)
        db.session.flush()
    return zi


def sync_item_inventory_from_zones(item_id):
    """将 ItemInventory 设为该产品在所有库区的账面汇总（箱、包分别相加）"""
    total_case = 0
    total_inner = 0
    for zi in ItemZoneInventory.query.filter_by(item_id=item_id).all():
        total_case += zi.book_qty_case
        total_inner += zi.book_qty_inner
    inv = get_or_create_item_inventory(item_id)
    inv.book_qty_case = total_case
    inv.book_qty_inner = total_inner
    db.session.flush()


def apply_movement(item_id, movement_type, qty_case, qty_inner, user_id=None, notes=None):
    """
    记录出入库或调整并更新当前总账面（ItemInventory）。用于无库区场景如手动调整。
    movement_type: 'in' | 'out' | 'adjustment'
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


def apply_movement_zone(item_id, location_id, movement_type, qty_case, qty_inner,
                        user_id=None, notes=None, in_out_doc_id=None):
    """
    按库区记录出入库并更新该库区账面；同时同步总账 ItemInventory。
    movement_type: 'in' | 'out'
    """
    zi = get_or_create_zone_inventory(item_id, location_id)
    qty_case = int(qty_case or 0)
    qty_inner = int(qty_inner or 0)
    if movement_type == 'out':
        if zi.book_qty_case < qty_case or zi.book_qty_inner < qty_inner:
            item = Item.query.get(item_id)
            raise InsufficientStockError(
                f'庫存不足：{item.item_code if item else ""} '
                f'現有 {zi.book_qty_case}箱{zi.book_qty_inner}包，'
                f'嘗試出庫 {qty_case}箱{qty_inner}包'
            )
    if movement_type == 'in':
        zi.book_qty_case += qty_case
        zi.book_qty_inner += qty_inner
    elif movement_type == 'out':
        zi.book_qty_case -= qty_case
        zi.book_qty_inner -= qty_inner
    rec = StockMovement(
        item_id=item_id,
        movement_type=movement_type,
        qty_case=qty_case,
        qty_inner=qty_inner,
        notes=notes,
        user_id=user_id,
        location_id=location_id,
        in_out_doc_id=in_out_doc_id,
    )
    db.session.add(rec)
    db.session.flush()
    sync_item_inventory_from_zones(item_id)
    return rec


def apply_transfer(item_id, from_location_id, to_location_id, qty_case, qty_inner,
                   user_id=None, notes=None):
    """挪库：从 from 库区减、向 to 库区加，总账不变。"""
    qty_case = int(qty_case or 0)
    qty_inner = int(qty_inner or 0)
    z_from = get_or_create_zone_inventory(item_id, from_location_id)
    if z_from.book_qty_case < qty_case or z_from.book_qty_inner < qty_inner:
        item = Item.query.get(item_id)
        raise InsufficientStockError(
            f'來源庫區庫存不足：{item.item_code if item else ""} '
            f'現有 {z_from.book_qty_case}箱{z_from.book_qty_inner}包，'
            f'嘗試挪出 {qty_case}箱{qty_inner}包'
        )
    z_to = get_or_create_zone_inventory(item_id, to_location_id)
    z_from.book_qty_case -= qty_case
    z_from.book_qty_inner -= qty_inner
    z_to.book_qty_case += qty_case
    z_to.book_qty_inner += qty_inner
    tr = StockTransfer(
        item_id=item_id,
        from_location_id=from_location_id,
        to_location_id=to_location_id,
        qty_case=qty_case,
        qty_inner=qty_inner,
        notes=notes,
        user_id=user_id,
    )
    db.session.add(tr)
    db.session.flush()
    sync_item_inventory_from_zones(item_id)
    return tr


def next_inbound_doc_no(doc_date):
    """生成当日下一张入库单号，格式 20260212-001"""
    prefix = doc_date.strftime('%Y%m%d') + '-'
    last = (
        InOutDoc.query.filter(InOutDoc.doc_type == 'in', InOutDoc.doc_no.like(prefix + '%'))
        .order_by(InOutDoc.doc_no.desc())
        .first()
    )
    if not last:
        seq = 1
    else:
        try:
            seq = int(last.doc_no.split('-')[1]) + 1
        except (IndexError, ValueError):
            seq = 1
    return f'{prefix}{seq:03d}'
