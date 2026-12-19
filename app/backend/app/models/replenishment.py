"""补货 / 采购域。"""
from sqlalchemy import (Boolean, Column, Date, DateTime, Float, ForeignKey, Integer, JSON,
                        Numeric, String, Text)
from app.models.base import OrgBase, utcnow


class ReplenishmentCostCard(OrgBase):
    __tablename__ = "replenishment_cost_cards"
    sku_id = Column(Integer, ForeignKey("product_skus.id"), nullable=False, index=True)
    supplier_name = Column(String(300), nullable=True)
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=True, index=True)
    evidence_object_id = Column(Integer, ForeignKey("storage_objects.id"), nullable=True)
    unit_cost = Column(Numeric(18, 4), nullable=True)
    currency = Column(String(10), default="USD", nullable=False)
    lead_time_days = Column(Integer, default=30, nullable=False)
    moq = Column(Integer, default=1, nullable=False)
    logistics_cost_per_unit = Column(Numeric(18, 4), default=0.0, nullable=False)
    # 数据来源：MOCK=演示数据，IMPORT=人工录入，ERP/PORTAL=外部系统。
    # 路线对比会把这条属性透出，避免把演示成本当成真实报价。
    data_source = Column(String(30), default="IMPORT", nullable=False)
    # 运输方式：SEA(海运)|AIR(空运)|RAIL(铁路)|TRUCK(卡航)|ROAD(公路)，用于多路线方案对比。
    transport_mode = Column(String(20), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)


class ReplenishmentPlan(OrgBase):
    __tablename__ = "replenishment_plans"
    plan_no = Column(String(100), nullable=False, index=True)
    plan_type = Column(String(50), default="SMART", nullable=False)  # NORMAL|SMART（普通|智能）
    status = Column(String(50), default="READY_FOR_REVIEW", nullable=False)
    sku_id = Column(Integer, ForeignKey("product_skus.id"), nullable=False, index=True)
    store_id = Column(Integer, ForeignKey("stores.id"), nullable=True)
    forecast_run_id = Column(Integer, ForeignKey("forecast_runs.id"), nullable=True)
    suggested_qty = Column(Integer, default=0, nullable=False)
    suggested_amount = Column(Numeric(18, 2), default=0.0, nullable=False)
    currency = Column(String(10), default="USD", nullable=False)
    calculation_snapshot = Column(JSON, nullable=True)
    warnings = Column(JSON, nullable=True)
    idempotency_key = Column(String(200), nullable=True, index=True)
    submitted_by = Column(Integer, nullable=True)
    approved_by = Column(Integer, nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    rejection_reason = Column(Text, nullable=True)
    ai_note = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class ReplenishmentEvent(OrgBase):
    __tablename__ = "replenishment_events"
    plan_id = Column(Integer, ForeignKey("replenishment_plans.id"), nullable=False, index=True)
    event_type = Column(String(50), nullable=False)
    from_status = Column(String(50), nullable=True)
    to_status = Column(String(50), nullable=True)
    operator_id = Column(Integer, nullable=True)
    note = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class PurchaseOrder(OrgBase):
    __tablename__ = "purchase_orders"
    po_no = Column(String(100), nullable=False, index=True)
    plan_id = Column(Integer, ForeignKey("replenishment_plans.id"), nullable=True)
    supplier_name = Column(String(300), nullable=True)
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=True, index=True)
    evidence_object_id = Column(Integer, ForeignKey("storage_objects.id"), nullable=True)
    sku_id = Column(Integer, ForeignKey("product_skus.id"), nullable=True)
    quantity = Column(Integer, nullable=False)
    unit_cost = Column(Numeric(18, 4), nullable=True)
    total_amount = Column(Numeric(18, 2), nullable=True)
    currency = Column(String(10), default="USD", nullable=False)
    status = Column(String(50), default="ISSUED", nullable=False)  # ISSUED|CONFIRMED|CANCELLED（已下达|已确认|已取消）
    evidence_url = Column(String(500), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class InboundInspection(OrgBase):
    __tablename__ = "inbound_inspections"
    po_id = Column(Integer, ForeignKey("purchase_orders.id"), nullable=False, index=True)
    inspected_qty = Column(Integer, nullable=False)
    passed_qty = Column(Integer, nullable=False)
    failed_qty = Column(Integer, default=0, nullable=False)
    result = Column(String(50), nullable=False)  # PASS|PARTIAL|FAIL（通过|部分通过|失败）
    evidence_url = Column(String(500), nullable=True)
    note = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class ShipmentRecord(OrgBase):
    __tablename__ = "shipment_records"
    po_id = Column(Integer, ForeignKey("purchase_orders.id"), nullable=False, index=True)
    tracking_no = Column(String(200), nullable=True)
    carrier = Column(String(200), nullable=True)
    shipped_at = Column(DateTime(timezone=True), nullable=True)
    eta = Column(DateTime(timezone=True), nullable=True)
    status = Column(String(50), default="IN_TRANSIT", nullable=False)
    evidence_url = Column(String(500), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


# =====================================================================================
# 阶段五：智能补货任务（规则 / 任务 / 明细 / 审批 / 快照）
# 只追加，既有 replenishment_plans 保留（D-1 渐进迁移）
# =====================================================================================


class ReplenishmentRule(OrgBase):
    """按组织的补货策略（服务水平、复核周期、约束）。"""

    __tablename__ = "replenishment_rules"

    name = Column(String(200), nullable=False)
    is_default = Column(Boolean, default=False, nullable=False)
    service_level = Column(Float, default=0.95, nullable=False)   # 0.90 / 0.95 / 0.98
    review_period_days = Column(Integer, default=7, nullable=False)
    budget_limit = Column(Numeric(18, 2), nullable=True)
    allow_budget_override = Column(Boolean, default=False, nullable=False)
    constraints = Column(JSON, nullable=True)   # case_pack / capacity / shelf_life / safety_days ...（整箱/产能/保质期/安全天数）
    version = Column(String(32), default="rv1", nullable=False)


class ReplenishmentTask(OrgBase):
    """一个可能含多个 SKU、在审批状态机中流转的补货任务。"""

    __tablename__ = "replenishment_tasks"

    task_no = Column(String(100), nullable=False, index=True)
    plan_type = Column(String(20), default="SMART", nullable=False)  # NORMAL | SMART（普通模式 | 智能模式）
    status = Column(String(30), default="DRAFT", nullable=False)
    rule_id = Column(Integer, ForeignKey("replenishment_rules.id"), nullable=True)
    forecast_task_id = Column(Integer, ForeignKey("forecast_tasks.id"), nullable=True)
    store_id = Column(Integer, ForeignKey("stores.id"), nullable=True)
    warehouse_id = Column(Integer, ForeignKey("warehouses.id"), nullable=True)
    demand_source = Column(String(30), nullable=True)   # FORECAST | AVG_FALLBACK（预测值 | 均值兜底）
    idempotency_key = Column(String(200), nullable=True, index=True)
    submitted_by = Column(Integer, nullable=True)
    approved_by = Column(Integer, nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    rejection_reason = Column(Text, nullable=True)
    total_qty = Column(Integer, default=0, nullable=False)
    total_amount = Column(Numeric(18, 2), default=0.0, nullable=False)
    currency = Column(String(10), default="CNY", nullable=False)
    budget_limit = Column(Numeric(18, 2), nullable=True)
    budget_committed = Column(Numeric(18, 2), nullable=True)
    risk_summary = Column(JSON, nullable=True)
    warnings = Column(JSON, nullable=True)
    dependency_snapshot = Column(JSON, nullable=True)   # 使用的预测/数据版本
    rules_version = Column(String(32), nullable=True)
    ai_note = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class ReplenishmentItem(OrgBase):
    """任务中单个 SKU 的明细行 —— 每个数字都能从快照复现。"""

    __tablename__ = "replenishment_items"

    task_id = Column(Integer, ForeignKey("replenishment_tasks.id"), nullable=False, index=True)
    sku_id = Column(Integer, ForeignKey("product_skus.id"), nullable=False, index=True)
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=True)
    warehouse_id = Column(Integer, ForeignKey("warehouses.id"), nullable=True)
    on_hand = Column(Integer, default=0, nullable=False)
    in_transit = Column(Integer, default=0, nullable=False)
    committed = Column(Integer, default=0, nullable=False)
    inventory_position = Column(Float, default=0.0, nullable=False)
    forecast_demand = Column(Float, default=0.0, nullable=False)
    safety_stock = Column(Float, default=0.0, nullable=False)
    reorder_point = Column(Float, default=0.0, nullable=False)
    target_stock = Column(Float, default=0.0, nullable=False)
    raw_quantity = Column(Integer, default=0, nullable=False)
    suggested_qty = Column(Integer, default=0, nullable=False)
    unit_cost = Column(Numeric(18, 4), default=0.0, nullable=False)
    suggested_amount = Column(Numeric(18, 2), default=0.0, nullable=False)
    currency = Column(String(10), default="CNY", nullable=False)
    expected_stockout_date = Column(Date, nullable=True)
    expected_arrival_date = Column(Date, nullable=True)
    risk_level = Column(String(20), default="LOW", nullable=False)
    suggestion_type = Column(String(20), default="PURCHASE", nullable=False)
    reason = Column(Text, nullable=True)
    warnings = Column(JSON, nullable=True)
    calculation = Column(JSON, nullable=True)


class ReplenishmentApproval(OrgBase):
    """每一次通过 / 驳回决定（提交人 ≠ 审批人由 service 强制）。"""

    __tablename__ = "replenishment_approvals"

    task_id = Column(Integer, ForeignKey("replenishment_tasks.id"), nullable=False, index=True)
    approver_id = Column(Integer, nullable=False)
    decision = Column(String(20), nullable=False)  # APPROVE | REJECT（通过 | 驳回）
    comment = Column(Text, nullable=True)
    from_status = Column(String(30), nullable=True)
    to_status = Column(String(30), nullable=True)
    decided_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class ReplenishmentSnapshot(OrgBase):
    """每次状态变更时不可变的输入与中间值记录。"""

    __tablename__ = "replenishment_snapshots"

    task_id = Column(Integer, ForeignKey("replenishment_tasks.id"), nullable=False, index=True)
    stage = Column(String(30), nullable=False)   # CREATED | SUBMITTED | APPROVED | …（已创建|已提交|已审批|…）
    inputs = Column(JSON, nullable=True)
    calculation = Column(JSON, nullable=True)
    rules_version = Column(String(32), nullable=True)
    service_level = Column(Float, nullable=True)
    data_version = Column(JSON, nullable=True)   # 预测任务 / 输入数据版本
    input_hash = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
