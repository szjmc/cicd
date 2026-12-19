"""电商域：商品、SKU、店铺、平台、订单、库存。"""
from sqlalchemy import (
    Boolean, Column, DateTime, ForeignKey, Index, Integer, Numeric, String, Text,
    UniqueConstraint,
)
from app.models.base import OrgBase, utcnow


class Platform(OrgBase):
    __tablename__ = "platforms"
    name = Column(String(100), nullable=False)
    code = Column(String(50), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    __table_args__ = (UniqueConstraint("org_id", "code", name="uq_platform_org_code"),)


class Store(OrgBase):
    __tablename__ = "stores"
    platform_id = Column(Integer, ForeignKey("platforms.id"), nullable=True)
    name = Column(String(200), nullable=False)
    code = Column(String(100), nullable=False)
    region = Column(String(100), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    __table_args__ = (UniqueConstraint("org_id", "code", name="uq_store_org_code"),)


class Product(OrgBase):
    __tablename__ = "products"
    name = Column(String(500), nullable=False)
    brand = Column(String(200), nullable=True)
    category = Column(String(200), nullable=True)
    description = Column(Text, nullable=True)
    data_source = Column(String(50), default="INTERNAL", nullable=False)  # INTERNAL|PAID_EXTERNAL|OPEN_PUBLIC|MOCK（内部|付费外部|公开|模拟）
    is_active = Column(Boolean, default=True, nullable=False)


class ProductSku(OrgBase):
    __tablename__ = "product_skus"
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    sku_code = Column(String(200), nullable=False)
    title = Column(String(500), nullable=True)
    cost_price = Column(Numeric(18, 4), nullable=True)
    sale_price = Column(Numeric(18, 4), nullable=True)
    currency = Column(String(10), default="USD", nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    __table_args__ = (UniqueConstraint("org_id", "sku_code", name="uq_sku_org_code"),)


class Order(OrgBase):
    __tablename__ = "orders"
    order_no = Column(String(200), nullable=False, index=True)
    platform_id = Column(Integer, ForeignKey("platforms.id"), nullable=True)
    store_id = Column(Integer, ForeignKey("stores.id"), nullable=True)
    status = Column(String(50), default="PENDING", nullable=False)
    total_amount = Column(Numeric(18, 2), default=0.0, nullable=False)
    currency = Column(String(10), default="USD", nullable=False)
    ordered_at = Column(DateTime(timezone=True), nullable=True, index=True)
    version = Column(Integer, default=1, nullable=False)  # 状态变更使用乐观锁
    # 规格别名：orders.data_source 标记 MOCK 与 INTERNAL 数据源
    data_source = Column(String(30), default="INTERNAL", nullable=False)
    __table_args__ = (UniqueConstraint("org_id", "order_no", name="uq_order_org_no"),)


class OrderItem(OrgBase):
    __tablename__ = "order_items"
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False, index=True)
    sku_id = Column(Integer, ForeignKey("product_skus.id"), nullable=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=True)
    quantity = Column(Integer, default=1, nullable=False)
    unit_price = Column(Numeric(18, 4), default=0.0, nullable=False)
    cost_price = Column(Numeric(18, 4), nullable=True)


class InventoryPosition(OrgBase):
    __tablename__ = "inventory_positions"
    sku_id = Column(Integer, ForeignKey("product_skus.id"), nullable=False, index=True)
    store_id = Column(Integer, ForeignKey("stores.id"), nullable=True)
    # 规格对齐（D-1）：库存按仓库管理；保留 store_id 以
    # 向后兼容，并桥接到组织默认仓库。
    warehouse_id = Column(Integer, ForeignKey("warehouses.id"), nullable=True, index=True)
    on_hand = Column(Integer, default=0, nullable=False)
    in_transit = Column(Integer, default=0, nullable=False)
    committed = Column(Integer, default=0, nullable=False)
    safety_stock = Column(Integer, default=0, nullable=False)
    version = Column(Integer, default=1, nullable=False)  # 乐观锁
    __table_args__ = (
        UniqueConstraint("org_id", "sku_id", "store_id", name="uq_inventory_sku_store"),
        Index("ix_inventory_org_warehouse", "org_id", "warehouse_id"),
    )


class InventoryTransaction(OrgBase):
    __tablename__ = "inventory_transactions"
    sku_id = Column(Integer, ForeignKey("product_skus.id"), nullable=False, index=True)
    store_id = Column(Integer, ForeignKey("stores.id"), nullable=True)
    tx_type = Column(String(50), nullable=False)  # INBOUND|OUTBOUND|ADJUST|RETURN（入库|出库|调整|退货）
    quantity = Column(Integer, nullable=False)
    ref_no = Column(String(200), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
