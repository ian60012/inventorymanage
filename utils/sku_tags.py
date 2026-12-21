"""Shared SKU tag options and filters for the finished-goods inventory."""
from models import Item, SkuTag


def sku_tag_choices():
    return SkuTag.query.order_by(SkuTag.name_key, SkuTag.id).all()


def sku_tag_id_from_query(raw):
    if raw is None or raw == '':
        return None
    try:
        tag_id = int(raw)
    except ValueError:
        return 0
    return tag_id if 0 < tag_id <= (2**63 - 1) else 0


def apply_sku_tag_filter(query, sku_tag_id):
    if sku_tag_id is None:
        return query
    return query.filter(Item.sku_tags.any(SkuTag.id == sku_tag_id))
