from extensions import db
from datetime import datetime
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

class User(UserMixin, db.Model):
    __tablename__ = 'users'
    
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), default='user')  # 'admin', 'manager', 'user'
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_active = db.Column(db.Boolean, default=True)
    
    def set_password(self, password):
        self.password_hash = generate_password_hash(password)
    
    def check_password(self, password):
        return check_password_hash(self.password_hash, password)
    
    def is_admin(self):
        return self.role == 'admin'
    
    def is_manager(self):
        return self.role in ['admin', 'manager']

item_sku_tags = db.Table(
    'item_sku_tags',
    db.Column('sku_tag_id', db.Integer, db.ForeignKey('sku_tags.id', ondelete='CASCADE'), primary_key=True),
    db.Column('item_id', db.Integer, db.ForeignKey('items.id', ondelete='CASCADE'), primary_key=True, index=True),
)


class SkuTag(db.Model):
    __tablename__ = 'sku_tags'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(60), nullable=False)
    name_key = db.Column(db.String(180), unique=True, nullable=False)
    revision = db.Column(db.Integer, nullable=False, default=1)

    items = db.relationship('Item', secondary=item_sku_tags, back_populates='sku_tags')
    __mapper_args__ = {'version_id_col': revision}


class Item(db.Model):
    __tablename__ = 'items'
    
    id = db.Column(db.Integer, primary_key=True)
    item_code = db.Column(db.String(100), unique=True, nullable=False, index=True)
    name = db.Column(db.String(200), nullable=False)
    spec = db.Column(db.String(200))
    pack_info = db.Column(db.String(100))  # e.g., "10包/箱"
    base_unit = db.Column(db.String(20), default='pack')  # 'pack', 'case', etc.
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # 最低库存（安全库存）计算参数（手動填入）
    # Safety Stock = (Max Daily Usage × Max Lead Time) − (Average Daily Usage × Average Lead Time)，单位：包
    max_daily_usage = db.Column(db.Float, default=None)   # 最大日用量（包/天）
    avg_daily_usage = db.Column(db.Float, default=None) # 平均日用量（包/天）
    max_lead_time_days = db.Column(db.Integer, default=None)  # 最大提前期（天）
    avg_lead_time_days = db.Column(db.Integer, default=None)  # 平均提前期（天）
    packs_per_case = db.Column(db.Integer, default=1)    # 每箱包数，用于账面(箱+包)换算成总包数以便与安全库存比较

    sku_tags = db.relationship('SkuTag', secondary=item_sku_tags, back_populates='items')
    
    def safety_stock_packs(self):
        """计算安全库存（包）。公式：(最大日用量×最大提前期) - (平均日用量×平均提前期)，低于0视为0"""
        if None in (self.max_daily_usage, self.avg_daily_usage, self.max_lead_time_days, self.avg_lead_time_days):
            return None
        v = (self.max_daily_usage * self.max_lead_time_days) - (self.avg_daily_usage * self.avg_lead_time_days)
        return max(0.0, v)
    
    def __repr__(self):
        return f'<Item {self.item_code}: {self.name}>'


class ItemInventory(db.Model):
    """按 Item 维度的当前账面库存（箱+包），由出入库驱动；与库区库存同步汇总"""
    __tablename__ = 'item_inventory'
    
    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey('items.id'), nullable=False, unique=True)
    book_qty_case = db.Column(db.Integer, default=0)
    book_qty_inner = db.Column(db.Integer, default=0)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    item = db.relationship('Item', backref=db.backref('inventory', uselist=False))
    
    def total_packs(self, packs_per_case=1):
        """账面总包数（用于与安全库存比较）。packs_per_case 来自 Item.packs_per_case"""
        return self.book_qty_case * max(1, packs_per_case) + self.book_qty_inner
    
    def __repr__(self):
        return f'<ItemInventory item_id={self.item_id} case={self.book_qty_case} inner={self.book_qty_inner}>'


class ItemZoneInventory(db.Model):
    """按 Item + 库区(Location) 维度的当前账面库存（箱+包）"""
    __tablename__ = 'item_zone_inventory'
    
    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey('items.id'), nullable=False)
    location_id = db.Column(db.Integer, db.ForeignKey('locations.id'), nullable=False)
    book_qty_case = db.Column(db.Integer, default=0)
    book_qty_inner = db.Column(db.Integer, default=0)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    __table_args__ = (db.UniqueConstraint('item_id', 'location_id', name='uq_item_zone_inventory'),)
    
    item = db.relationship('Item', backref='zone_inventories')
    location = db.relationship('Location', backref='zone_inventories')
    
    def total_packs(self, packs_per_case=1):
        return self.book_qty_case * max(1, packs_per_case) + self.book_qty_inner
    
    def __repr__(self):
        return f'<ItemZoneInventory item_id={self.item_id} location_id={self.location_id}>'


class StockMovement(db.Model):
    """出入库及调整记录；可关联库区与出入库单"""
    __tablename__ = 'stock_movements'
    
    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey('items.id'), nullable=False)
    movement_type = db.Column(db.String(20), nullable=False)  # 'in', 'out', 'adjustment', 'transfer'
    qty_case = db.Column(db.Integer, default=0)
    qty_inner = db.Column(db.Integer, default=0)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    location_id = db.Column(db.Integer, db.ForeignKey('locations.id'))  # 库区（出入库时）
    in_out_doc_id = db.Column(db.Integer, db.ForeignKey('in_out_docs.id'))
    
    item = db.relationship('Item', backref='stock_movements')
    user = db.relationship('User', backref='stock_movements')
    location = db.relationship('Location', backref='stock_movements')
    
    def __repr__(self):
        return f'<StockMovement {self.movement_type} item_id={self.item_id}>'


class InOutDoc(db.Model):
    """出入库单（一张单单一方向、单一库区）"""
    __tablename__ = 'in_out_docs'

    STATUS_DRAFT = 'draft'
    STATUS_POSTED = 'posted'
    
    id = db.Column(db.Integer, primary_key=True)
    doc_no = db.Column(db.String(80), unique=True, nullable=False, index=True)  # 入库单号 20260212-001 或 出库单号(INVOICE)
    doc_type = db.Column(db.String(10), nullable=False)  # 'in' | 'out'
    location_id = db.Column(db.Integer, db.ForeignKey('locations.id'), nullable=False)
    doc_date = db.Column(db.Date, nullable=False)
    invoice_number = db.Column(db.String(120))  # 入库可选填，出库即单号
    status = db.Column(db.String(20), nullable=False, default=STATUS_POSTED, index=True)  # draft | posted
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    created_by_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    posted_at = db.Column(db.DateTime)
    posted_by_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    
    location = db.relationship('Location', backref='in_out_docs')
    created_by = db.relationship('User', foreign_keys=[created_by_id], backref='in_out_docs')
    posted_by = db.relationship('User', foreign_keys=[posted_by_id], backref='posted_in_out_docs')
    lines = db.relationship('InOutLine', backref='doc', lazy=True, cascade='all, delete-orphan', order_by='InOutLine.id')

    def is_draft(self):
        return (self.status or self.STATUS_POSTED) == self.STATUS_DRAFT

    def is_posted(self):
        return not self.is_draft()
    
    def __repr__(self):
        return f'<InOutDoc {self.doc_no} {self.doc_type} {self.status}>'


class InOutLine(db.Model):
    """出入库单明细（每行一个产品，箱+包+备注）"""
    __tablename__ = 'in_out_lines'
    
    id = db.Column(db.Integer, primary_key=True)
    doc_id = db.Column(db.Integer, db.ForeignKey('in_out_docs.id'), nullable=False)
    item_id = db.Column(db.Integer, db.ForeignKey('items.id'), nullable=False)
    qty_case = db.Column(db.Integer, default=0)
    qty_inner = db.Column(db.Integer, default=0)
    notes = db.Column(db.Text)
    
    item = db.relationship('Item', backref='in_out_lines')
    
    def __repr__(self):
        return f'<InOutLine doc_id={self.doc_id} item_id={self.item_id}>'


class StockTransfer(db.Model):
    """挪库记录：从一库区移至另一库区"""
    __tablename__ = 'stock_transfers'
    
    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey('items.id'), nullable=False)
    from_location_id = db.Column(db.Integer, db.ForeignKey('locations.id'), nullable=False)
    to_location_id = db.Column(db.Integer, db.ForeignKey('locations.id'), nullable=False)
    qty_case = db.Column(db.Integer, default=0)
    qty_inner = db.Column(db.Integer, default=0)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    
    item = db.relationship('Item', backref='stock_transfers')
    from_location = db.relationship('Location', foreign_keys=[from_location_id])
    to_location = db.relationship('Location', foreign_keys=[to_location_id])
    user = db.relationship('User', backref='stock_transfers')
    
    def __repr__(self):
        return f'<StockTransfer item_id={self.item_id} {self.from_location_id}->{self.to_location_id}>'

class Location(db.Model):
    __tablename__ = 'locations'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    description = db.Column(db.Text)
    is_active = db.Column(db.Boolean, default=True)  # False = 已封存（不可恢复）
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    def __repr__(self):
        return f'<Location {self.name}>'


class ZoneArchiveRecord(db.Model):
    """库区封存时的合并记录：源库区库存并入目标库区后源区封存"""
    __tablename__ = 'zone_archive_records'
    
    id = db.Column(db.Integer, primary_key=True)
    from_location_id = db.Column(db.Integer, db.ForeignKey('locations.id'), nullable=False)
    to_location_id = db.Column(db.Integer, db.ForeignKey('locations.id'), nullable=False)
    archived_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    archived_by_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    details = db.Column(db.Text)  # 合并明细摘要（可选 JSON 或文本）
    
    from_location = db.relationship('Location', foreign_keys=[from_location_id])
    to_location = db.relationship('Location', foreign_keys=[to_location_id])
    archived_by = db.relationship('User', backref='zone_archive_records')
    
    def __repr__(self):
        return f'<ZoneArchiveRecord {self.from_location_id}->{self.to_location_id}>'

class StocktakePlan(db.Model):
    __tablename__ = 'stocktake_plans'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    scope_text = db.Column(db.Text)
    locations_text = db.Column(db.Text)
    base_date = db.Column(db.Date)
    status = db.Column(db.String(20), default='draft')  # 'draft', 'counting', 'reviewing', 'completed', 'applied'
    location_id = db.Column(db.Integer, db.ForeignKey('locations.id'))  # 盘点库区（按库区盘点）

    VALID_TRANSITIONS = {
        'draft': ['counting'],
        'counting': ['reviewing', 'draft'],
        'reviewing': ['completed', 'counting'],
        'completed': ['applied'],
        'applied': [],
    }
    
    # Checklist booleans
    check_location = db.Column(db.Boolean, default=False)
    check_item_code = db.Column(db.Boolean, default=False)
    check_spec = db.Column(db.Boolean, default=False)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    created_by_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    
    location = db.relationship('Location', backref='stocktake_plans')
    lines = db.relationship('StocktakeLine', backref='plan', lazy=True, cascade='all, delete-orphan')
    
    def __repr__(self):
        return f'<StocktakePlan {self.name}>'

class StocktakeLine(db.Model):
    __tablename__ = 'stocktake_lines'
    
    id = db.Column(db.Integer, primary_key=True)
    plan_id = db.Column(db.Integer, db.ForeignKey('stocktake_plans.id'), nullable=False)
    item_id = db.Column(db.Integer, db.ForeignKey('items.id'), nullable=False)
    location_id = db.Column(db.Integer, db.ForeignKey('locations.id'), nullable=False)
    
    # Book quantities
    book_qty_case = db.Column(db.Integer, default=0)
    book_qty_inner = db.Column(db.Integer, default=0)
    
    # Counted quantities (default 0 — 盤點單建立時默認所有數字為 0)
    counted_qty_case = db.Column(db.Integer, default=0)
    counted_qty_inner = db.Column(db.Integer, default=0)
    
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    item = db.relationship('Item', backref='stocktake_lines')
    location = db.relationship('Location', backref='stocktake_lines')
    
    def __repr__(self):
        return f'<StocktakeLine plan={self.plan_id} item={self.item_id}>'

class AuditLog(db.Model):
    __tablename__ = 'audit_logs'

    id = db.Column(db.Integer, primary_key=True)
    action = db.Column(db.String(100), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    details = db.Column(db.Text)  # JSON string or text
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    user = db.relationship('User', backref='audit_logs')

    def __repr__(self):
        return f'<AuditLog {self.action} at {self.created_at}>'


# ─────────────────────────────────────────────────────────────
#  原材料（Raw Material）模組
# ─────────────────────────────────────────────────────────────

class RawItem(db.Model):
    """原材料品項主表"""
    __tablename__ = 'raw_items'

    id = db.Column(db.Integer, primary_key=True)
    item_code = db.Column(db.String(100), unique=True, nullable=False, index=True)
    name = db.Column(db.String(200), nullable=False)
    spec = db.Column(db.String(200))          # 规格，如"25kg/袋"
    unit = db.Column(db.String(20), default='kg')  # 计量单位：kg, L, pcs, 袋, 桶 ...
    safety_stock = db.Column(db.Float, default=None)  # 安全库存（直接数值，单位同 unit）
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # 安全库存计算参数（选填，四项皆填则自动计算，否则使用 safety_stock 直接值）
    # Safety Stock = (Max Daily Usage × Max Lead Time) − (Avg Daily Usage × Avg Lead Time)，单位同 unit
    max_daily_usage = db.Column(db.Float, default=None)       # 最大日用量（单位/天）
    avg_daily_usage = db.Column(db.Float, default=None)       # 平均日用量（单位/天）
    max_lead_time_days = db.Column(db.Integer, default=None)  # 最大提前期（天）
    avg_lead_time_days = db.Column(db.Integer, default=None)  # 平均提前期（天）

    def calculated_safety_stock(self):
        """计算安全库存。公式：(最大日用量×最大提前期) - (平均日用量×平均提前期)，低于0视为0"""
        if None in (self.max_daily_usage, self.avg_daily_usage,
                    self.max_lead_time_days, self.avg_lead_time_days):
            return None
        v = (self.max_daily_usage * self.max_lead_time_days) - \
            (self.avg_daily_usage * self.avg_lead_time_days)
        return max(0.0, v)

    def effective_safety_stock(self):
        """取得生效的安全库存：优先使用公式计算值，否则使用手动输入值"""
        calc = self.calculated_safety_stock()
        if calc is not None:
            return calc
        return self.safety_stock

    def __repr__(self):
        return f'<RawItem {self.item_code}: {self.name}>'


class RawItemInventory(db.Model):
    """原材料当前账面库存（单一数量，无库区）"""
    __tablename__ = 'raw_item_inventory'

    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey('raw_items.id'), nullable=False, unique=True)
    quantity = db.Column(db.Float, default=0)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    item = db.relationship('RawItem', backref=db.backref('inventory', uselist=False))

    def __repr__(self):
        return f'<RawItemInventory item_id={self.item_id} qty={self.quantity}>'


class RawInOutDoc(db.Model):
    """原材料出入库单"""
    __tablename__ = 'raw_in_out_docs'

    STATUS_DRAFT = 'draft'
    STATUS_POSTED = 'posted'

    id = db.Column(db.Integer, primary_key=True)
    doc_no = db.Column(db.String(120), unique=True, nullable=False, index=True)
    # 入库：doc_no = 使用者输入的 Invoice Number
    # 出库：doc_no = 自动生成 RM-YYYYMMDD-001
    doc_type = db.Column(db.String(10), nullable=False)  # 'in' | 'out'
    doc_date = db.Column(db.Date, nullable=False)
    notes = db.Column(db.Text)
    status = db.Column(db.String(20), nullable=False, default=STATUS_POSTED, index=True)  # draft | posted
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    created_by_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    posted_at = db.Column(db.DateTime)
    posted_by_id = db.Column(db.Integer, db.ForeignKey('users.id'))

    created_by = db.relationship('User', foreign_keys=[created_by_id], backref='raw_in_out_docs')
    posted_by = db.relationship('User', foreign_keys=[posted_by_id], backref='posted_raw_in_out_docs')
    lines = db.relationship('RawInOutLine', backref='doc', lazy=True,
                            cascade='all, delete-orphan', order_by='RawInOutLine.id')

    def is_draft(self):
        return (self.status or self.STATUS_POSTED) == self.STATUS_DRAFT

    def is_posted(self):
        return not self.is_draft()

    def __repr__(self):
        return f'<RawInOutDoc {self.doc_no} {self.doc_type} {self.status}>'


class RawInOutLine(db.Model):
    """原材料出入库单明细行"""
    __tablename__ = 'raw_in_out_lines'

    id = db.Column(db.Integer, primary_key=True)
    doc_id = db.Column(db.Integer, db.ForeignKey('raw_in_out_docs.id'), nullable=False)
    item_id = db.Column(db.Integer, db.ForeignKey('raw_items.id'), nullable=False)
    quantity = db.Column(db.Float, default=0)
    notes = db.Column(db.Text)

    item = db.relationship('RawItem', backref='in_out_lines')

    def __repr__(self):
        return f'<RawInOutLine doc_id={self.doc_id} item_id={self.item_id}>'


class RawStockMovement(db.Model):
    """原材料异动记录"""
    __tablename__ = 'raw_stock_movements'

    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey('raw_items.id'), nullable=False)
    movement_type = db.Column(db.String(20), nullable=False)  # 'in', 'out', 'adjustment'
    quantity = db.Column(db.Float, default=0)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    in_out_doc_id = db.Column(db.Integer, db.ForeignKey('raw_in_out_docs.id'))

    item = db.relationship('RawItem', backref='stock_movements')
    user = db.relationship('User', backref='raw_stock_movements')

    def __repr__(self):
        return f'<RawStockMovement {self.movement_type} item_id={self.item_id}>'


class RawStocktakePlan(db.Model):
    """原材料盘点计划"""
    __tablename__ = 'raw_stocktake_plans'

    VALID_TRANSITIONS = {
        'draft': ['counting'],
        'counting': ['reviewing', 'draft'],
        'reviewing': ['completed', 'counting'],
        'completed': ['applied'],
        'applied': [],
    }

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    scope_text = db.Column(db.Text)
    base_date = db.Column(db.Date)
    status = db.Column(db.String(20), default='draft')

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    created_by_id = db.Column(db.Integer, db.ForeignKey('users.id'))

    lines = db.relationship('RawStocktakeLine', backref='plan', lazy=True,
                            cascade='all, delete-orphan')

    def __repr__(self):
        return f'<RawStocktakePlan {self.name}>'


class RawStocktakeLine(db.Model):
    """原材料盘点明细行"""
    __tablename__ = 'raw_stocktake_lines'

    id = db.Column(db.Integer, primary_key=True)
    plan_id = db.Column(db.Integer, db.ForeignKey('raw_stocktake_plans.id'), nullable=False)
    item_id = db.Column(db.Integer, db.ForeignKey('raw_items.id'), nullable=False)

    book_qty = db.Column(db.Float, default=0)
    counted_qty = db.Column(db.Float, default=0)

    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    item = db.relationship('RawItem', backref='stocktake_lines')

    def __repr__(self):
        return f'<RawStocktakeLine plan={self.plan_id} item={self.item_id}>'

