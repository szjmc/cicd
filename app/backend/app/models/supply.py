"""
供应链与日销事实（阶段三）。

这里引入的表遵循规格命名（`warehouses`、`suppliers`、
`supplier_skus`、`purchase_order_items`、`inbound_records`、
`order_sync_logs`、`sku_daily_sales`）。

`skus` 保持物理名 `product_skus`（见 docs/阶段一/07-技术决策记录.md D-1）；
数据库视图 `skus` 暴露规格名，`Sku` 是 ORM 别名。
"""
from sqlalchemy import (
    Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer, Numeric, String,
    Text, UniqueConstraint,
)

from app.models.base import OrgBase, utcnow


class Warehouse(OrgBase):
    __tablename__ = "warehouses"

    warehouse_code = Column(String(100), nullable=False)
    name = Column(String(200), nullable=False)
    region = Column(String(100), nullable=True)
    address = Column(String(500), nullable=True)
    capacity_units = Column(Integer, default=0, nullable=False)
    is_default = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)

    __table_args__ = (
        UniqueConstraint("org_id", "warehouse_code", name="uq_warehouse_org_code"),
    )


class Supplier(OrgBase):
    __tablename__ = "suppliers"

    supplier_code = Column(String(100), nullable=False)
    name = Column(String(300), nullable=False)
    contact_name = Column(String(100), nullable=True)
    contact_phone = Column(String(100), nullable=True)
    contact_email = Column(String(200), nullable=True)
    lead_time_days = Column(Integer, default=15, nullable=False)
    moq = Column(Integer, default=1, nullable=False)
    case_pack_qty = Column(Integer, default=1, nullable=False)
    monthly_capacity = Column(Integer, default=0, nullable=False)
    # 阶段五：有效期与单件物流成本，供补货约束使用（0/None = 未设置，视为不限制）
    shelf_life_days = Column(Integer, nullable=True)
    logistics_cost_per_unit = Column(Numeric(18, 4), default=0.0, nullable=False)
    currency = Column(String(10), default="CNY", nullable=False)
    payment_terms = Column(String(200), nullable=True)
    status = Column(String(30), default="ACTIVE", nullable=False)  # ACTIVE|SUSPENDED（启用|停用）
    rating = Column(Float, nullable=True)
    data_source = Column(String(30), default="INTERNAL", nullable=False)

    __table_args__ = (
        UniqueConstraint("org_id", "supplier_code", name="uq_supplier_org_code"),
        Index("ix_suppliers_org_status", "org_id", "status"),
    )


class SupplierSku(OrgBase):
    __tablename__ = "supplier_skus"

    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=False, index=True)
    sku_id = Column(Integer, ForeignKey("product_skus.id"), nullable=False, index=True)
    unit_cost = Column(Numeric(18, 4), default=0.0, nullable=False)
    currency = Column(String(10), default="CNY", nullable=False)
    moq = Column(Integer, default=1, nullable=False)
    case_pack_qty = Column(Integer, default=1, nullable=False)
    lead_time_days = Column(Integer, default=15, nullable=False)
    is_primary = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)

    __table_args__ = (
        UniqueConstraint("org_id", "supplier_id", "sku_id", name="uq_supplier_sku"),
    )


class PurchaseOrderItem(OrgBase):
    __tablename__ = "purchase_order_items"

    purchase_order_id = Column(Integer, ForeignKey("purchase_orders.id"), nullable=False, index=True)
    sku_id = Column(Integer, ForeignKey("product_skus.id"), nullable=False, index=True)
    quantity = Column(Integer, nullable=False)
    unit_cost = Column(Numeric(18, 4), default=0.0, nullable=False)
    amount = Column(Numeric(18, 2), default=0.0, nullable=False)
    currency = Column(String(10), default="CNY", nullable=False)


class InboundRecord(OrgBase):
    __tablename__ = "inbound_records"

    purchase_order_id = Column(Integer, ForeignKey("purchase_orders.id"), nullable=False, index=True)
    sku_id = Column(Integer, ForeignKey("product_skus.id"), nullable=True, index=True)
    received_qty = Column(Integer, default=0, nullable=False)
    rejected_qty = Column(Integer, default=0, nullable=False)
    inspection_object_id = Column(Integer, ForeignKey("storage_objects.id"), nullable=True)
    inspection_note = Column(Text, nullable=True)
    received_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class OrderSyncLog(OrgBase):
    """增量订单同步账本（幂等 + 可观测）。"""

    __tablename__ = "order_sync_logs"

    source = Column(String(50), nullable=False)          # IMPORT|MOCK_PLATFORM|PLATFORM_API（导入|模拟平台|平台接口）
    store_id = Column(Integer, ForeignKey("stores.id"), nullable=True)
    cursor = Column(String(200), nullable=True)          # 源侧水位
    window_start = Column(DateTime(timezone=True), nullable=True)
    window_end = Column(DateTime(timezone=True), nullable=True)
    fetched = Column(Integer, default=0, nullable=False)
    inserted = Column(Integer, default=0, nullable=False)
    updated = Column(Integer, default=0, nullable=False)
    skipped = Column(Integer, default=0, nullable=False)
    failed = Column(Integer, default=0, nullable=False)
    status = Column(String(30), default="SUCCESS", nullable=False)  # SUCCESS|PARTIAL|FAILED（成功|部分成功|失败）
    message = Column(Text, nullable=True)
    data_source = Column(String(30), default="INTERNAL", nullable=False)

    __table_args__ = (
        Index("ix_order_sync_org_created", "org_id", "created_at"),
        Index("ix_order_sync_org_status", "org_id", "status"),
    )


class SkuDailySales(OrgBase):
    """
    日聚合销售事实 —— 整个预测栈的唯一输入。

    ``quality_flag`` 保留规格要求的口径区分：真实的零销量日
    与缺记录、上线前、缺货日**不是**一回事。

    """

    __tablename__ = "sku_daily_sales"

    store_id = Column(Integer, ForeignKey("stores.id"), nullable=False, index=True)
    sku_id = Column(Integer, ForeignKey("product_skus.id"), nullable=False, index=True)
    sales_date = Column(Date, nullable=False, index=True)
    gross_qty = Column(Integer, default=0, nullable=False)
    return_qty = Column(Integer, default=0, nullable=False)
    net_qty = Column(Integer, default=0, nullable=False)
    gross_revenue = Column(Numeric(18, 2), default=0.0, nullable=False)
    net_revenue = Column(Numeric(18, 2), default=0.0, nullable=False)
    currency = Column(String(10), default="CNY", nullable=False)
    stockout_flag = Column(Boolean, default=False, nullable=False)
    promotion_flag = Column(Boolean, default=False, nullable=False)
    price = Column(Numeric(18, 4), nullable=True)
    # OK | TRUE_ZERO | MISSING | PRE_LAUNCH | STOCKOUT | COLLECT_FAIL（质量标记枚举）
    quality_flag = Column(String(30), default="OK", nullable=False)
    is_outlier = Column(Boolean, default=False, nullable=False)
    data_version = Column(String(64), nullable=True)
    data_source = Column(String(30), default="INTERNAL", nullable=False)

    __table_args__ = (
        UniqueConstraint("org_id", "store_id", "sku_id", "sales_date",
                         name="uq_daily_sales_org_store_sku_date"),
        Index("ix_daily_sales_org_sku_date", "org_id", "sku_id", "sales_date"),
        Index("ix_daily_sales_org_date", "org_id", "sales_date"),
    )
