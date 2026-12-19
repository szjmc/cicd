#!/usr/bin/env python3
"""Append an explicitly labelled, idempotent demo dataset to org 1 only.

Safety properties:
- PostgreSQL database and organization code are hard-guarded.
- No DELETE, TRUNCATE, drop/create, or edits to pre-existing business records.
- Every created business record is scoped to org_id=1; synthetic identifiers include
  ARENA-DEMO-ALL-MODULES-V1 and/or a visible DEMO label.
- Existing Amazon crawl run/items and data-center collection records are not modified.
- Amazon offer_list data is never written to selection_offers; that table receives a
  separately labelled mock 1688 supplier quote only.
- External LLM, Amazon, supplier, carrier, and image-generation calls are not made.

Run first without --apply for a read-only preflight. Use --apply to write.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from time import sleep
from typing import Any

SCRIPT_ROOT = str(Path(__file__).resolve().parents[1])
if SCRIPT_ROOT not in sys.path:
    sys.path.insert(0, SCRIPT_ROOT)

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.infrastructure.database.json_codec import json_serializer
from app.infrastructure.database.session import engine
from app.infrastructure.database.resilient_session import is_transient_db_error

# This script uses a plain Session instead of the application's ResilientSession.
# ResilientSession retries SELECTs after rolling back the whole transaction; that is
# unsafe after a phase has staged inserts because the caller would continue with stale IDs.
# Per-statement/connect timeouts also keep a bad tunnel from hanging an apply indefinitely.
SEED_ENGINE = create_engine(
    engine.url, pool_pre_ping=False, pool_size=1, max_overflow=0, pool_recycle=300,
    json_serializer=json_serializer,
    connect_args={
        "sslmode": "disable", "connect_timeout": 15,
        "keepalives": 1, "keepalives_idle": 30,
        "keepalives_interval": 10, "keepalives_count": 3,
        "options": "-c statement_timeout=60000 -c lock_timeout=15000",
    },
)
SeedSessionLocal = sessionmaker(bind=SEED_ENGINE, autocommit=False, autoflush=False,
                                class_=Session)
from app.models.user import Organization, User
from app.models.commerce import (
    InventoryPosition, InventoryTransaction, Order, OrderItem, Platform, Product,
    ProductSku, Store,
)
from app.models.supply import (
    InboundRecord, OrderSyncLog, PurchaseOrderItem, SkuDailySales, Supplier,
    SupplierSku, Warehouse,
)
from app.models.replenishment import (
    InboundInspection, PurchaseOrder, ReplenishmentApproval, ReplenishmentCostCard,
    ReplenishmentEvent, ReplenishmentItem, ReplenishmentPlan, ReplenishmentRule,
    ReplenishmentTask, ShipmentRecord,
)
from app.models.forecast import ForecastModelDefinition, ForecastResult, ForecastRun, ForecastTask
from app.models.selection_pipeline import (
    SelectionCostModel, SelectionItem, SelectionOffer, SelectionQuestion,
    SelectionRiskCheck, SelectionRun, SelectionSnapshot,
)
from app.models.selection import (
    ProductResearchProfile, ProductResearchSource, ProductSelectionResult,
    ProductWeeklyFact,
)
from app.models.customer import (
    CustomerConversation, CustomerMessage, CustomerProduct, CustomerTicket,
)
from app.models.content import (
    ContentAsset, ContentGenerationResult, ContentGenerationTask, ContentReview,
)
from app.models.env_dynamics import (
    CostParameter, CostParameterVersion, EnvDocument, EnvEvent, EnvSource,
    ParamChangeRequest, RecalcTask, ScenarioRun, StrategyProfile,
)
from app.models.d1d7 import (
    CredibilityRule, ProductCostSnapshot, ProductProfitSnapshot,
    ScenarioProfile, SupplierQuoteHistory,
)
from app.models.bi import (
    BiMetricBinding, BiMetricDefinition, BiMetricPoint, BiSimulationApp,
)
from app.models.knowledge import KnowledgeBase, KnowledgeChunk, KnowledgeDocument
from app.models.agent_runtime import AgentMessage, AgentRun, SkillExecution


ORG_ID = 1
ORG_CODE = "YUANYE-SCM"
ORG_NAME = "东莞原野供应链管理有限公司"
MARKER = "ARENA-DEMO-ALL-MODULES-V1"
SKU_CODE = "SKU-DEMO-ALL-001"
PRODUCT_NAME = "【模拟】硅胶保鲜收纳套装（全链路联调样例）"
SUPPLIER_CODE = "SUP-DEMO-ALL-V1"
SELECTION_RUN_NAME = "【模拟数据】全平台联调演示 ARENA-DEMO-ALL-MODULES-V1"
PROFILE_NAME = "【模拟】硅胶保鲜收纳套装市场研究"
BI_METRIC_CODE = "demo_mock_gmv_v1"
BI_APP_CODE = "DEMO-MOCK-KPI-V1"
RAG_BASE_CODE = "arena-demo-all-modules-v1"
DEMO_DATE = date(2026, 11, 17)  # system-provided current local date, Singapore UTC+8
SG_TZ = timezone(timedelta(hours=8))
DEMO_NOW = datetime(2026, 11, 17, 12, 0, tzinfo=SG_TZ).astimezone(timezone.utc)
PRICE_USD = Decimal("39.99")
UNIT_COST_CNY = Decimal("12.5000")


def stamp(**values: Any) -> dict[str, Any]:
    """Common org-scoped audit fields for rows created directly by this script."""
    return {
        **values,
        "created_at": values.get("created_at", DEMO_NOW),
        "updated_at": values.get("updated_at", DEMO_NOW),
    }


def rows_for(db, model, **filters):
    return db.query(model).filter(model.org_id == ORG_ID, *[
        getattr(model, key) == value for key, value in filters.items()
    ])


def add_once(db, model, filters: dict[str, Any], values: dict[str, Any]):
    """Insert only when absent. Existing rows are never updated by this helper."""
    q = db.query(model).filter(model.org_id == ORG_ID)
    for key, value in filters.items():
        q = q.filter(getattr(model, key) == value)
    row = q.first()
    if row is not None:
        return row, False
    row = model(org_id=ORG_ID, **stamp(**values))
    db.add(row)
    db.flush()
    return row, True


def json_has_marker(value: Any) -> bool:
    return isinstance(value, dict) and value.get("seed_marker") == MARKER


def require_owned(row, description: str, marker_ok: bool) -> None:
    if not marker_ok:
        raise RuntimeError(
            f"Safety stop: {description} already exists but is not marked as this demo dataset; "
            "no existing record was changed."
        )


def validate_target(db) -> tuple[User, User]:
    if engine.url.get_backend_name() != "postgresql" or engine.url.database != "crossborder":
        raise RuntimeError("Safety stop: expected the PostgreSQL database named 'crossborder'.")
    org = db.query(Organization).filter(Organization.id == ORG_ID).first()
    if not org or org.code != ORG_CODE or org.name != ORG_NAME:
        raise RuntimeError("Safety stop: organization id/code/name does not match the confirmed target.")
    admin = db.query(User).filter(User.org_id == ORG_ID, User.username == "admin",
                                  User.is_active.is_(True)).first()
    approver = db.query(User).filter(User.org_id == ORG_ID, User.username == "operator",
                                     User.is_active.is_(True)).first()
    if not admin or not approver or admin.id == approver.id:
        raise RuntimeError("Safety stop: expected separate active org-1 submitter and approver users.")
    return admin, approver


def demo_order_no(day: date) -> str:
    return f"DEMO-ALL-V1-ORD-{day:%Y%m%d}"


def seed_commerce_entities(db, admin_id: int) -> dict[str, Any]:
    """Create/reuse the isolated demo product, supplier and inventory references."""
    platform = rows_for(db, Platform, code="AMAZON").first()
    store = rows_for(db, Store, code="AMZ-US").first()
    warehouse = rows_for(db, Warehouse, warehouse_code="WH-CN-01").first()
    if not platform or not store or not warehouse:
        raise RuntimeError("Safety stop: expected org-1 Amazon US store and default South China warehouse.")

    sku = rows_for(db, ProductSku, sku_code=SKU_CODE).first()
    if sku:
        product = db.query(Product).filter(Product.id == sku.product_id,
                                           Product.org_id == ORG_ID).first()
        require_owned(sku, SKU_CODE, bool(product and product.data_source == "MOCK"
                                         and MARKER in (product.description or "")
                                         and sku.title and MARKER in sku.title))
    else:
        product = Product(
            org_id=ORG_ID, name=PRODUCT_NAME, brand="DEMO ONLY", category="Home & Kitchen",
            description=(f"{MARKER}; simulation-only product. No real listing, supplier, sales, "
                         "or product specification is asserted."),
            data_source="MOCK", is_active=True, created_by=admin_id,
            **stamp(),
        )
        db.add(product)
        db.flush()
        sku = ProductSku(
            org_id=ORG_ID, product_id=product.id, sku_code=SKU_CODE,
            title=f"{MARKER} / 6-piece mock set", cost_price=Decimal("12.5000"),
            sale_price=PRICE_USD, currency="USD", is_active=True, created_by=admin_id,
            **stamp(),
        )
        db.add(sku)
        db.flush()

    supplier = rows_for(db, Supplier, supplier_code=SUPPLIER_CODE).first()
    if supplier:
        require_owned(supplier, SUPPLIER_CODE, supplier.data_source == "MOCK"
                      and MARKER in (supplier.name or ""))
    else:
        supplier = Supplier(
            org_id=ORG_ID, supplier_code=SUPPLIER_CODE,
            name=f"【模拟】华南样例供应商（虚构）-{MARKER}",
            contact_name="演示联系人", lead_time_days=15, moq=12, case_pack_qty=6,
            monthly_capacity=1000, logistics_cost_per_unit=Decimal("0.9000"),
            currency="CNY", payment_terms="演示字段；非真实交易条件", status="ACTIVE",
            rating=4.7, data_source="MOCK", created_by=admin_id, **stamp(),
        )
        db.add(supplier)
        db.flush()

    supplier_link = rows_for(db, SupplierSku, supplier_id=supplier.id, sku_id=sku.id).first()
    if supplier_link is None:
        db.add(SupplierSku(
            org_id=ORG_ID, supplier_id=supplier.id, sku_id=sku.id,
            unit_cost=UNIT_COST_CNY, currency="CNY", moq=12, case_pack_qty=6,
            lead_time_days=15, is_primary=True, is_active=True, created_by=admin_id, **stamp(),
        ))

    cost_card = (rows_for(db, ReplenishmentCostCard, sku_id=sku.id)
                 .filter(ReplenishmentCostCard.supplier_id == supplier.id,
                         ReplenishmentCostCard.data_source == "MOCK").first())
    if cost_card is None:
        cost_card = ReplenishmentCostCard(
            org_id=ORG_ID, sku_id=sku.id, supplier_id=supplier.id,
            supplier_name=supplier.name, unit_cost=UNIT_COST_CNY, currency="CNY",
            lead_time_days=15, moq=12, logistics_cost_per_unit=Decimal("0.9000"),
            data_source="MOCK", transport_mode="SEA", is_active=True,
            created_by=admin_id, **stamp(),
        )
        db.add(cost_card)

    position = rows_for(db, InventoryPosition, sku_id=sku.id, store_id=store.id).first()
    if position is None:
        db.add(InventoryPosition(
            org_id=ORG_ID, sku_id=sku.id, store_id=store.id, warehouse_id=warehouse.id,
            on_hand=8, in_transit=60, committed=6, safety_stock=12, version=1,
            created_by=admin_id, **stamp(),
        ))
    elif position.warehouse_id != warehouse.id:
        raise RuntimeError("Safety stop: demo SKU inventory exists with an unexpected warehouse.")

    db.flush()
    return {
        "product_id": product.id, "sku_id": sku.id, "supplier_id": supplier.id,
        "store_id": store.id, "warehouse_id": warehouse.id,
        "platform_id": platform.id, "cost_card_id": cost_card.id if cost_card.id else None,
    }


def seed_commerce_demand(db, admin_id: int, refs: dict[str, Any]) -> dict[str, Any]:
    """Append/reuse 90 synthetic daily-sales rows and 28 matching mock orders."""
    product = db.query(Product).filter(Product.org_id == ORG_ID,
                                       Product.id == refs["product_id"]).first()
    sku = db.query(ProductSku).filter(ProductSku.org_id == ORG_ID,
                                      ProductSku.id == refs["sku_id"]).first()
    store = db.query(Store).filter(Store.org_id == ORG_ID,
                                   Store.id == refs["store_id"]).first()
    if not product or not sku or not store:
        raise RuntimeError("Core demo product/SKU/store references are missing.")

    sales_by_date: dict[date, dict[str, Any]] = {}
    sales_start = DEMO_DATE - timedelta(days=89)
    existing_sales = {
        row.sales_date: row for row in rows_for(db, SkuDailySales, sku_id=sku.id,
                                               store_id=store.id)
        .filter(SkuDailySales.sales_date >= sales_start,
                SkuDailySales.sales_date <= DEMO_DATE).all()
    }
    pending_sales = 0
    for i in range(90):
        day = DEMO_DATE - timedelta(days=89 - i)
        gross = 3 + (i % 4)
        returned = 1 if i % 23 == 0 else 0
        net = gross - returned
        sales_by_date[day] = {"gross": gross, "returned": returned, "net": net}
        row = existing_sales.get(day)
        if row is None:
            db.add(SkuDailySales(
                org_id=ORG_ID, store_id=store.id, sku_id=sku.id, sales_date=day,
                gross_qty=gross, return_qty=returned, net_qty=net,
                gross_revenue=Decimal(net) * PRICE_USD,
                net_revenue=Decimal(net) * PRICE_USD, currency="USD",
                stockout_flag=False, promotion_flag=(i % 14 == 0), price=PRICE_USD,
                quality_flag="OK", is_outlier=False, data_version=MARKER,
                data_source="MOCK", created_by=admin_id, **stamp(),
            ))
            pending_sales += 1
            # Keep INSERT ... RETURNING batches small across the remote tunnel.
            if pending_sales >= 10:
                db.flush()
                pending_sales = 0
        elif row.data_source != "MOCK" or row.data_version != MARKER:
            raise RuntimeError(f"Safety stop: daily sales for {SKU_CODE} contain a non-demo row.")
    if pending_sales:
        db.flush()

    order_days = [DEMO_DATE - timedelta(days=offset) for offset in range(27, -1, -1)]
    order_nos = [demo_order_no(day) for day in order_days]
    existing_orders = {row.order_no: row for row in rows_for(db, Order)
                       .filter(Order.order_no.in_(order_nos)).all()}
    existing_order_ids = [row.id for row in existing_orders.values()]
    existing_items = {}
    if existing_order_ids:
        for item in db.query(OrderItem).filter(
                OrderItem.org_id == ORG_ID,
                OrderItem.order_id.in_(existing_order_ids)).all():
            existing_items.setdefault(item.order_id, []).append(item)

    new_orders = []
    for day, order_no in zip(order_days, order_nos):
        if order_no in existing_orders:
            order = existing_orders[order_no]
            if order.data_source != "MOCK" or order.store_id != store.id:
                raise RuntimeError(f"Safety stop: order {order_no} exists but is not this demo order.")
            continue
        qty = int(sales_by_date[day]["net"])
        ordered_at = datetime.combine(day, time(12, 0), tzinfo=SG_TZ).astimezone(timezone.utc)
        new_orders.append(Order(
            org_id=ORG_ID, order_no=order_no, platform_id=refs["platform_id"], store_id=store.id,
            status="SHIPPED", total_amount=Decimal(qty) * PRICE_USD, currency="USD",
            ordered_at=ordered_at, version=1, data_source="MOCK", created_by=admin_id,
            **stamp(created_at=ordered_at, updated_at=ordered_at),
        ))
    for offset in range(0, len(new_orders), 10):
        batch = new_orders[offset:offset + 10]
        db.add_all(batch)
        db.flush()
        for order in batch:
            existing_orders[order.order_no] = order

    last_orders: list[Order] = []
    for day, order_no in zip(order_days, order_nos):
        order = existing_orders[order_no]
        items = existing_items.get(order.id, [])
        if not items:
            qty = int(sales_by_date[day]["net"])
            db.add(OrderItem(
                org_id=ORG_ID, order_id=order.id, sku_id=sku.id, product_id=product.id,
                quantity=qty, unit_price=PRICE_USD, cost_price=UNIT_COST_CNY,
                created_by=admin_id,
                **stamp(created_at=order.ordered_at, updated_at=order.ordered_at),
            ))
        elif not any(item.sku_id == sku.id for item in items):
            raise RuntimeError(f"Safety stop: order {order_no} has unexpected existing items.")
        last_orders.append(order)

    sync_log = (rows_for(db, OrderSyncLog, source="MOCK_PLATFORM")
                .filter(OrderSyncLog.message.like(f"%{MARKER}%")).first())
    if sync_log is None:
        db.add(OrderSyncLog(
            org_id=ORG_ID, source="MOCK_PLATFORM", store_id=store.id,
            cursor=f"{MARKER}:cursor", window_start=DEMO_NOW - timedelta(days=28),
            window_end=DEMO_NOW, fetched=28, inserted=28, updated=0, skipped=0, failed=0,
            status="SUCCESS", message=f"{MARKER}; simulated order-sync sample only.",
            data_source="MOCK", created_by=admin_id, **stamp(),
        ))

    db.flush()
    return {**refs, "order_id": last_orders[-1].id,
            "order_no": demo_order_no(DEMO_DATE), "daily_sales_rows": 90, "orders": 28}


def seed_commerce_and_supply(db, admin_id: int) -> dict[str, Any]:
    """Convenience wrapper used by local tests; production main uses short phases."""
    refs = seed_commerce_entities(db, admin_id)
    return seed_commerce_demand(db, admin_id, refs)


def seed_selection_and_costs(db, admin_id: int, refs: dict[str, Any]) -> dict[str, Any]:
    """Seed a separate, explicitly test-marked selection run and forecast-only costs."""
    run = rows_for(db, SelectionRun, name=SELECTION_RUN_NAME).first()
    if run is None:
        run = SelectionRun(
            org_id=ORG_ID, name=SELECTION_RUN_NAME, market="US", category="Home & Kitchen",
            criteria={"seed_marker": MARKER, "simulation_only": True,
                      "note": "预置样例，不来自 Amazon 实时榜单"},
            margin_threshold=0.30, status="COMPLETED",
            funnel={"collected": 3, "filtered": 2, "pending": 1, "excluded": 1},
            total_scanned=3, collected_at=DEMO_NOW, finished_at=DEMO_NOW,
            data_source="TEST", contains_test_data=True,
            notes=f"{MARKER}; separate demo run; existing CRAWL run is untouched.",
            created_by=admin_id, **stamp(),
        )
        db.add(run)
        db.flush()
    else:
        require_owned(run, SELECTION_RUN_NAME,
                      run.data_source == "TEST" and run.contains_test_data
                      and json_has_marker(run.criteria))

    item_specs = [
        {
            "asin": "DEMO000001", "title": "【模拟】Reusable Silicone Food Storage Set",
            "category": "Home & Kitchen", "price": Decimal("29.9900"),
            "listing_date": DEMO_DATE - timedelta(days=180), "fulfillment": "FBA",
            "monthly_bought_text": "100+ (simulated)", "monthly_bought_low": 100,
            "monthly_bought_high": 199, "rank": 1234, "rank_category": "Kitchen Storage",
            "stage": "REVIEW", "bucket": "CANDIDATE", "ai_advice": "KEEP",
            "ai_reason": "模拟筛选结果；仅供界面走查。",
        },
        {
            "asin": "DEMO000002", "title": "【模拟】Compact Pantry Container Pair",
            "category": "Home & Kitchen", "price": None, "listing_date": None,
            "fulfillment": None, "monthly_bought_text": None, "monthly_bought_low": None,
            "monthly_bought_high": None, "rank": None, "rank_category": None,
            "stage": "SOURCING", "bucket": "PENDING", "ai_advice": "UNSURE",
            "ai_reason": "模拟记录故意保留缺项；不得将缺失字段解释为零。",
            "uncertainty_reason": "演示数据没有为此条目提供售价或履约方式。",
        },
        {
            "asin": "DEMO000003", "title": "【模拟】Oversized Storage Rack Sample",
            "category": "Home & Kitchen", "price": Decimal("49.9900"),
            "listing_date": DEMO_DATE - timedelta(days=90), "fulfillment": "FBM",
            "monthly_bought_text": "35 (simulated)", "monthly_bought_low": 35,
            "monthly_bought_high": 35, "rank": 9876, "rank_category": "Storage",
            "stage": "RISK", "bucket": "EXCLUDED", "ai_advice": "DROP",
            "ai_reason": "模拟排除样例。", "exclude_code": "BULKY",
            "exclude_reason": "仅为演示的体积/物流风险分类，不是实际测量结论。",
        },
    ]
    selection_items: list[SelectionItem] = []
    for spec in item_specs:
        row = rows_for(db, SelectionItem, asin=spec["asin"]).first()
        if row is None:
            values = dict(spec)
            values.pop("ai_reason", None)
            item = SelectionItem(
                org_id=ORG_ID, run_id=run.id, market="US", variant_role="STANDALONE",
                variant_confirmed=True, url=None, main_image_url=None, brand="DEMO ONLY",
                currency="USD", source="MOCK", collected_at=DEMO_NOW,
                data_source="TEST", contains_test_data=True,
                test_fields={"seed_marker": MARKER, "simulation_only": True},
                **values,
                ai_reason=spec.get("ai_reason"),
                created_by=admin_id, **stamp(),
            )
            db.add(item)
            db.flush()
            row = item
        else:
            require_owned(row, f"selection item {spec['asin']}",
                          row.contains_test_data and row.data_source == "TEST"
                          and json_has_marker(row.test_fields))
        selection_items.append(row)

        snapshot = rows_for(db, SelectionSnapshot, item_id=row.id,
                            snapshot_date=DEMO_DATE).first()
        if snapshot is None:
            db.add(SelectionSnapshot(
                org_id=ORG_ID, item_id=row.id, snapshot_date=DEMO_DATE,
                price=row.price, currency="USD", monthly_bought_text=row.monthly_bought_text,
                monthly_bought_low=row.monthly_bought_low,
                monthly_bought_high=row.monthly_bought_high, rank=row.rank,
                fulfillment=row.fulfillment, source_status="OK",
                note=f"{MARKER}; generated sample snapshot, not a real web capture.",
                collected_at=DEMO_NOW, created_by=admin_id, **stamp(),
            ))

    candidate = selection_items[0]
    question_specs = [
        (selection_items[1], "MISSING_PRICE", "演示样例没有提供售价；请保持为未采集。",
         "模拟源未给价格，不得补零或用历史值填充。"),
        (candidate, "IP_UNKNOWN", "模拟商标/专利风险需要人工复核。",
         "此演示未执行 USPTO 或专利检索，不构成清白结论。"),
    ]
    for item, code, question, required in question_specs:
        q = rows_for(db, SelectionQuestion, item_id=item.id, code=code,
                     status="OPEN").first()
        if q is None:
            db.add(SelectionQuestion(
                org_id=ORG_ID, item_id=item.id, stage="REVIEW", code=code,
                question=question, required_info=required, status="OPEN",
                created_by=admin_id, **stamp(),
            ))

    offer = rows_for(db, SelectionOffer, item_id=candidate.id,
                     supplier_name=f"【模拟】1688供应商-{MARKER}").first()
    if offer is None:
        db.add(SelectionOffer(
            org_id=ORG_ID, item_id=candidate.id,
            supplier_name=f"【模拟】1688供应商-{MARKER}", url=None,
            spec="6-piece set (simulated)", set_pieces=6, unit_price=Decimal("10.5000"),
            currency="CNY", price_condition="模拟报价；税费与运费未提供",
            spec_matched=True, is_comparable=False, is_selected=False,
            evidence={"seed_marker": MARKER, "source_type": "1688_MOCK_QUOTE"},
            quoted_at=DEMO_NOW, operator_id=admin_id,
            note=f"{MARKER}; separate mock 1688 quote, not Amazon offer_list and not a real supplier quote.",
            created_by=admin_id, **stamp(),
        ))

    cost_model = None
    for row in rows_for(db, SelectionCostModel, item_id=candidate.id).all():
        if isinstance(row.test_fields, dict) and row.test_fields.get("seed_marker") == MARKER:
            cost_model = row
            break
    if cost_model is None:
        db.add(SelectionCostModel(
            org_id=ORG_ID, item_id=candidate.id, mode="FBA",
            selling_price=Decimal("29.99"), price_currency="USD",
            fx_rate=Decimal("0.14000000"), fx_source="DEMO ASSUMPTION ONLY (not a live FX quote)",
            fx_at=DEMO_NOW, unit_cost=Decimal("10.5000"), first_leg=Decimal("2.2000"),
            last_leg=Decimal("0.0000"), fulfillment_fee=Decimal("4.2000"),
            storage_share=Decimal("0.4000"), ad_reserve=Decimal("1.0000"),
            platform_fee_rate=0.15, total_cost=Decimal("16.20"), margin=0.4595,
            threshold=0.30, passes_threshold=True, missing_inputs=[],
            rules={"seed_marker": MARKER, "simulation_only": True}, transit_days_max=45,
            contains_test_data=True,
            test_fields={"seed_marker": MARKER, "simulated_fields": ["price", "cost", "fx", "fees"]},
            computed_at=DEMO_NOW, operator_id=admin_id,
            note=f"{MARKER}; hypothetical values for UI testing only.",
            created_by=admin_id, **stamp(),
        ))

    risk = None
    for row in rows_for(db, SelectionRiskCheck, item_id=candidate.id).all():
        if MARKER in (row.note or ""):
            risk = row
            break
    if risk is None:
        db.add(SelectionRiskCheck(
            org_id=ORG_ID, item_id=candidate.id, check_type="TRADEMARK",
            query_terms=["DEMO ONLY"], source="NOT_SEARCHED",
            searched_at=DEMO_NOW, matches=[], images=[],
            similarity_note="未执行真实检索；此行只验证风险卡片和未知状态显示。",
            similarity_level="UNKNOWN", conclusion="UNKNOWN", evidence_url=None,
            operator_id=admin_id,
            note=f"{MARKER}; not a legal or marketplace clearance result.",
            created_by=admin_id, **stamp(),
        ))

    profile = rows_for(db, ProductResearchProfile, name=PROFILE_NAME).first()
    if profile is None:
        profile = ProductResearchProfile(
            org_id=ORG_ID, name=PROFILE_NAME, category="Home & Kitchen",
            target_platform="Amazon US", target_market="US", status="RESEARCH",
            notes=f"{MARKER}; simulated research profile only.", data_source="MOCK",
            created_by=admin_id, **stamp(),
        )
        db.add(profile)
        db.flush()
    else:
        require_owned(profile, PROFILE_NAME,
                      profile.data_source == "MOCK" and MARKER in (profile.notes or ""))

    source = rows_for(db, ProductResearchSource, profile_id=profile.id,
                      source_name=f"Synthetic research sample {MARKER}").first()
    if source is None:
        db.add(ProductResearchSource(
            org_id=ORG_ID, profile_id=profile.id, source_type="MOCK",
            source_name=f"Synthetic research sample {MARKER}", reference=None,
            fetched_at=DEMO_NOW, confidence=0.35,
            payload={"seed_marker": MARKER, "simulation_only": True,
                     "notice": "No real Amazon or paid market data was used."},
            created_by=admin_id, **stamp(),
        ))

    for week_offset, qty in enumerate((72, 78, 84, 91)):
        week = datetime.combine(DEMO_DATE - timedelta(days=7 * (3 - week_offset)),
                                time.min, tzinfo=SG_TZ).astimezone(timezone.utc)
        fact = rows_for(db, ProductWeeklyFact, profile_id=profile.id,
                        week_start=week).first()
        if fact is None:
            db.add(ProductWeeklyFact(
                org_id=ORG_ID, profile_id=profile.id, week_start=week,
                net_sales_qty=qty, net_revenue=Decimal(qty) * Decimal("29.99"),
                gross_profit=None, competition_index=0.62, trend_score=0.71,
                currency="USD", data_source="MOCK", created_by=admin_id, **stamp(),
            ))

    result = rows_for(db, ProductSelectionResult, profile_id=profile.id).first()
    if result is None:
        db.add(ProductSelectionResult(
            org_id=ORG_ID, profile_id=profile.id, total_score=58.0,
            score_breakdown={"demand": 71, "competition": 62, "cost": None,
                             "seed_marker": MARKER, "simulation_only": True},
            competition_score=62.0, profit_score=None, trend_score=71.0,
            estimated_cost=None, estimated_profit=None, currency="USD",
            recommendation="REVIEW", has_unknown_cost=True,
            created_by=admin_id, **stamp(),
        ))

    return {"selection_run_id": run.id, "selection_item_id": candidate.id,
            "research_profile_id": profile.id}


def seed_environment_and_cost_control(db, admin_id: int, selection_refs: dict[str, Any],
                                      core_refs: dict[str, Any]) -> dict[str, Any]:
    """Add forecast-only environmental/cost examples; none can become an actual cost."""
    source_name = f"【模拟】运价趋势来源-{MARKER}"
    source = rows_for(db, EnvSource, name=source_name).first()
    if source is None:
        source = EnvSource(
            org_id=ORG_ID, name=source_name, source_type="LOGISTICS_QUOTE",
            publisher="Synthetic demo publisher", regions=["US"], currency="USD",
            unit="per unit (simulated)", credibility=0.40,
            credibility_basis="Only a fabricated sample for interface testing.",
            typical_lag_hours=None, url=None, is_official=False, active=True,
            notes=f"{MARKER}; no live or external data was collected.", data_source="TEST",
            created_by=admin_id, **stamp(),
        )
        db.add(source)
        db.flush()

    document_title = f"【模拟】经营环境样例报告-{MARKER}"
    doc = rows_for(db, EnvDocument, title=document_title).first()
    if doc is None:
        raw_text = (f"{MARKER}. Synthetic-only sample: hypothetical logistics rates may change. "
                    "This is not a real carrier quote, policy notice, or market observation.")
        doc = EnvDocument(
            org_id=ORG_ID, source_id=source.id, title=document_title,
            doc_type="REPORT", filename=f"{MARKER}.txt", storage_object_id=None,
            file_url=None, raw_text=raw_text,
            text_hash=hashlib.sha256(raw_text.encode("utf-8")).hexdigest(),
            period_start=DEMO_DATE - timedelta(days=7), period_end=DEMO_DATE,
            valid_until=DEMO_DATE + timedelta(days=7), collected_at=DEMO_NOW,
            parse_status="PARSED", parse_note="预置模拟解析结果；未读取外部文件。",
            parse_result={"seed_marker": MARKER, "simulation_only": True,
                          "candidate_event_type": "LOGISTICS_RATE"},
            parser_version="DEMO-MANUAL-V1", event_count=1, data_source="TEST",
            contains_test_data=True, created_by=admin_id, **stamp(),
        )
        db.add(doc)
        db.flush()

    event = None
    for row in rows_for(db, EnvEvent, doc_id=doc.id).all():
        if row.contains_test_data and row.object_name == f"{MARKER} / hypothetical US route":
            event = row
            break
    if event is None:
        event = EnvEvent(
            org_id=ORG_ID, doc_id=doc.id, source_id=source.id,
            event_type="LOGISTICS_RATE", object_name=f"{MARKER} / hypothetical US route",
            change_text="Synthetic-only example; no real rate change was observed.",
            direction="UP", change_pct=5.0, change_value=None, currency="USD",
            unit="percent (simulated)", apply_countries=["US"], apply_markets=["US"],
            apply_categories=["Home & Kitchen"], apply_channels=["FBA"],
            apply_routes=["DEMO ROUTE ONLY"], effective_from=DEMO_DATE,
            effective_to=DEMO_DATE + timedelta(days=14), claim_type="FORECAST",
            claim_evidence="Pre-seeded synthetic sample", credibility=0.40,
            credibility_basis="Fabricated demonstration value; not independently verified.",
            cross_verified=False, cross_check_note="No second source; this is a demo record.",
            impact_level="LOW", impact_note="Forecast-only interface sample.",
            affected_item_estimate=1, status="NEW",
            structured_payload={"seed_marker": MARKER, "simulation_only": True},
            suggested_param_key="first_leg", suggested_param_value=Decimal("0.050000"),
            data_source="TEST", contains_test_data=True,
            event_state="FORECAST", event_approval_status="PENDING_APPROVAL",
            source_tier="S5", credibility_breakdown={"demo_only": True},
            verification_gaps=["No real source", "No second source"],
            require_second_source=True, second_source_ok=False,
            applicable_ok=None, applicable_note="Demo scope only; not checked against a real product.",
            version=1, created_by=admin_id, **stamp(),
        )
        db.add(event)
        db.flush()

    scope_sig = f"DEMO:{MARKER}:US:FBA"
    parameter = None
    for row in rows_for(db, CostParameter, param_key="first_leg", scope_sig=scope_sig).all():
        if row.contains_test_data and row.value_type == "SIMULATED":
            parameter = row
            break
    if parameter is None:
        parameter = CostParameter(
            org_id=ORG_ID, param_key="first_leg", scope_sig=scope_sig,
            country="US", market="US", category="Home & Kitchen", channel="FBA",
            route="DEMO ONLY", asin="DEMO000001", value=Decimal("1.150000"),
            value_text=None, currency="USD", unit="USD/unit (simulated)",
            value_type="SIMULATED", source_id=source.id, event_id=event.id,
            evidence=f"{MARKER}; not a real shipping rate.", credibility=0.40,
            effective_from=DEMO_DATE, effective_to=DEMO_DATE + timedelta(days=14),
            version=1, approval_status="PENDING", approved_by=None, approved_at=None,
            is_current=False, superseded_by=None, data_source="TEST",
            contains_test_data=True, created_by=admin_id, **stamp(),
        )
        db.add(parameter)
        db.flush()

    param_version = rows_for(db, CostParameterVersion, param_id=parameter.id, version=1).first()
    if param_version is None:
        db.add(CostParameterVersion(
            org_id=ORG_ID, param_id=parameter.id, param_key=parameter.param_key,
            scope_sig=parameter.scope_sig, version=1, old_value=None,
            new_value=parameter.value, old_value_type=None, new_value_type="SIMULATED",
            change_pct=None, reason=f"{MARKER}; simulated value awaiting review.",
            evidence=f"Synthetic sample only; no carrier document exists.",
            source_event_id=event.id, request_id=None, operator_id=admin_id,
            operator_name="admin (demo seed)", approver_id=None, approver_name=None,
            approved_at=None, data_source="TEST", created_by=admin_id, **stamp(),
        ))

    request_row = None
    for row in rows_for(db, ParamChangeRequest, param_key="first_leg").all():
        if MARKER in (row.reason or ""):
            request_row = row
            break
    if request_row is None:
        request_row = ParamChangeRequest(
            org_id=ORG_ID, event_id=event.id, param_key="first_leg", scope_sig=scope_sig,
            scope={"country": "US", "market": "US", "channel": "FBA",
                   "asin": "DEMO000001", "seed_marker": MARKER},
            old_value=None, old_param_id=None, proposed_value=Decimal("1.150000"),
            proposed_value_type="SIMULATED", currency="USD", unit="USD/unit",
            effective_from=DEMO_DATE, requested_by_type="AI", requested_by=admin_id,
            requested_at=DEMO_NOW, reason=f"{MARKER}; mock-only parameter proposal.",
            evidence="No external quote; explicit synthetic example.", credibility=0.40,
            impact={"affected_items": 1, "simulation_only": True, "seed_marker": MARKER},
            status="PENDING", blocked_reason="Simulation-only value; not an approved actual parameter.",
            decided_by=None, decided_at=None, decision_note=None, result_param_id=None,
            data_source="TEST", created_by=admin_id, **stamp(),
        )
        db.add(request_row)
        db.flush()

    rule = None
    for row in rows_for(db, CredibilityRule, scope="GLOBAL").all():
        if MARKER in (row.reason or ""):
            rule = row
            break
    if rule is None:
        rule = CredibilityRule(
            org_id=ORG_ID, scope="GLOBAL", scope_key=None, gate=0.65,
            notice_level=0.50, second_source_required=True, approval_required=True,
            effective_from=DEMO_NOW, version=1,
            reason=f"{MARKER}; inactive historical example only.",
            status="SUPERSEDED", superseded_by=None, changed_by=admin_id,
            contains_test_data=True, created_by=admin_id, **stamp(),
        )
        db.add(rule)

    scenario_run = None
    for row in rows_for(db, ScenarioRun, asin="DEMO000001").all():
        if json_has_marker(row.assumptions):
            scenario_run = row
            break
    if scenario_run is None:
        scenario_run = ScenarioRun(
            org_id=ORG_ID, item_id=selection_refs["selection_item_id"],
            asin="DEMO000001", title="【模拟】硅胶收纳套装敏感性分析",
            method="SENSITIVITY", base_param_versions=[{"param_key": "first_leg",
                "version": 1, "value_type": "SIMULATED", "seed_marker": MARKER}],
            assumptions={"seed_marker": MARKER, "simulation_only": True,
                         "price_usd": 29.99, "cost_inputs_are_hypothetical": True},
            results={"value_type": "SIMULATED", "scenarios": [
                {"name": "OPTIMISTIC", "net_margin": 0.48},
                {"name": "BASELINE", "net_margin": 0.40},
                {"name": "PESSIMISTIC", "net_margin": 0.27}],
                "seed_marker": MARKER},
            conclusion="只用于界面演示；需以真实报价、汇率和费用重新计算。",
            uncertainty="All figures are synthetic assumptions.",
            inputs_source="ARENA demo seed; no external input.", iterations=300, seed=71,
            value_type="SIMULATED", contains_test_data=True, data_source="TEST",
            created_by=admin_id, **stamp(),
        )
        db.add(scenario_run)
        db.flush()

    strategy = rows_for(db, StrategyProfile, name=f"【模拟】选品策略-{MARKER}").first()
    if strategy is None:
        strategy = StrategyProfile(
            org_id=ORG_ID, name=f"【模拟】选品策略-{MARKER}",
            business_line="SELECTION", country="US", market="US",
            category="Home & Kitchen", channel="FBA", version=1,
            margin_threshold=0.30,
            weights={"demand": 0.35, "competition": 0.25,
                     "supply_stability": 0.25, "compliance": 0.15},
            hard_gates={"seed_marker": MARKER, "simulation_only": True,
                        "require_known_cost": True, "require_compliance_review": True},
            rules={"note": "Draft only; not applied to production decisions."},
            status="DRAFT", approved_by=None, approved_by_name=None, approved_at=None,
            change_note=f"{MARKER}; draft only, no operational effect.", data_source="TEST",
            created_by=admin_id, **stamp(),
        )
        db.add(strategy)

    recalc_key = f"{MARKER}:EVENT:{event.id}:FORECAST"
    recalc = rows_for(db, RecalcTask, event_key=recalc_key).first()
    if recalc is None:
        recalc = RecalcTask(
            org_id=ORG_ID, trigger_type="EVENT", trigger_event_id=event.id,
            trigger_request_id=request_row.id, reason=f"{MARKER}; forecast-only recalculation sample.",
            scope={"asin": "DEMO000001", "market": "US", "seed_marker": MARKER},
            param_versions=[{"param_key": "first_leg", "version": 1,
                             "value": 1.15, "value_type": "SIMULATED"}],
            affected_item_count=1, status="DONE",
            items=[{"item_id": selection_refs["selection_item_id"], "asin": "DEMO000001",
                    "old_margin": None, "new_margin": 0.40,
                    "value_type": "SIMULATED", "seed_marker": MARKER}],
            below_threshold_count=0, started_at=DEMO_NOW, finished_at=DEMO_NOW,
            contains_test_data=True, data_source="TEST", event_type="LOGISTICS_RATE",
            event_key=recalc_key, mode="FORECAST", async_task_id=None,
            affected_product_ids=[core_refs["product_id"]],
            idempotency_hit=False, attempts=1, created_by=admin_id, **stamp(),
        )
        db.add(recalc)
        db.flush()

    cost_snapshot = None
    for row in rows_for(db, ProductCostSnapshot, item_id=selection_refs["selection_item_id"],
                        mode="FORECAST").all():
        if isinstance(row.breakdown, dict) and row.breakdown.get("seed_marker") == MARKER:
            cost_snapshot = row
            break
    if cost_snapshot is None:
        cost_snapshot = ProductCostSnapshot(
            org_id=ORG_ID, item_id=selection_refs["selection_item_id"], asin="DEMO000001",
            mode="FORECAST", currency="USD", purchase_cost=Decimal("1.47"),
            first_leg_cost=Decimal("0.31"), last_leg_cost=None,
            fulfillment_cost=Decimal("4.20"), storage_cost=Decimal("0.40"),
            customs_duty=None, clearance_fee=None, other_cost=None,
            amortized_rd_cost=None, total_cost=Decimal("16.20"),
            breakdown={"seed_marker": MARKER, "simulation_only": True,
                       "unknowns": ["real freight", "real exchange rate", "real duty"]},
            param_versions=[{"param_key": "first_leg", "version": 1,
                             "value_type": "SIMULATED", "seed_marker": MARKER}],
            trigger_type="EVENT", trigger_id=event.id, recalc_task_id=recalc.id,
            model_version="DEMO-FORECAST-V1", is_current=True, snapshot_at=DEMO_NOW,
            contains_test_data=True, created_by=admin_id, **stamp(),
        )
        db.add(cost_snapshot)
        db.flush()

    profit_snapshot = None
    for row in rows_for(db, ProductProfitSnapshot, item_id=selection_refs["selection_item_id"],
                        mode="FORECAST", scenario="BASELINE").all():
        if row.cost_snapshot_id == cost_snapshot.id and row.contains_test_data:
            profit_snapshot = row
            break
    if profit_snapshot is None:
        profit_snapshot = ProductProfitSnapshot(
            org_id=ORG_ID, item_id=selection_refs["selection_item_id"], asin="DEMO000001",
            mode="FORECAST", scenario="BASELINE", currency="USD",
            price=Decimal("29.99"), unit_cost=Decimal("16.20"),
            total_cost=Decimal("16.20"), gross_profit=Decimal("13.79"),
            net_profit=Decimal("11.99"), net_margin=Decimal("0.3995"),
            contribution_margin=Decimal("0.3995"), break_even_price=Decimal("23.10"),
            break_even_qty=None, risk_level="LOW",
            recommendation="演示测算；真实成本未确认。",
            cost_snapshot_id=cost_snapshot.id, trigger_type="EVENT", trigger_id=event.id,
            recalc_task_id=recalc.id, model_version="DEMO-FORECAST-V1",
            is_current=True, snapshot_at=DEMO_NOW, contains_test_data=True,
            created_by=admin_id, **stamp(),
        )
        db.add(profit_snapshot)

    quote = None
    for row in rows_for(db, SupplierQuoteHistory, item_id=selection_refs["selection_item_id"],
                        asin="DEMO000001").all():
        if isinstance(row.raw_payload, dict) and row.raw_payload.get("seed_marker") == MARKER:
            quote = row
            break
    if quote is None:
        quote = SupplierQuoteHistory(
            org_id=ORG_ID, item_id=selection_refs["selection_item_id"], asin="DEMO000001",
            supplier_id=refs_supplier_id(db),
            supplier_name=f"【模拟】虚构 1688 供应商-{MARKER}",
            product_identity="【模拟】Reusable Silicone Food Storage Set",
            spec="6-piece set (simulated)", material="silicone (sample label)",
            dimensions=None, weight_kg=None, set_pieces=6, purchase_qty=12, moq=12,
            price_unit="set", currency="CNY", quoted_at=DEMO_NOW,
            tax_included=None, freight_included=None, quote_amount=Decimal("10.5000"),
            fx_to_cny=None, normalized_unit_price=None,
            normalization={"seed_marker": MARKER, "status": "NOT_NORMALIZED",
                           "reason": "tax/freight/FX evidence is intentionally unknown"},
            comparable=False,
            incomparable_reason="演示报价未提供税费、运费和真实汇率口径。",
            raw_payload={"seed_marker": MARKER, "simulation_only": True,
                         "source": "synthetic 1688-style quote; not a real supplier"},
            source_id=source.id, captured_by=admin_id, contains_test_data=True,
            created_by=admin_id, **stamp(),
        )
        db.add(quote)

    return {"env_source_id": source.id, "env_document_id": doc.id,
            "env_event_id": event.id, "cost_parameter_id": parameter.id,
            "change_request_id": request_row.id, "recalc_task_id": recalc.id,
            "cost_snapshot_id": cost_snapshot.id, "scenario_run_id": scenario_run.id}


def refs_supplier_id(db) -> int:
    row = rows_for(db, Supplier, supplier_code=SUPPLIER_CODE).first()
    if row is None:
        raise RuntimeError("Expected synthetic supplier before quote history creation.")
    return row.id


def seed_bi(db, admin_id: int) -> dict[str, Any]:
    metric = rows_for(db, BiMetricDefinition, metric_code=BI_METRIC_CODE).first()
    if metric is None:
        metric = BiMetricDefinition(
            org_id=ORG_ID, metric_code=BI_METRIC_CODE,
            metric_name="【模拟】演示 GMV（仅联调用）",
            description=f"{MARKER}; all points are explicitly simulated and must not be read as actual GMV.",
            formula="sum(synthetic order line amount)", unit="USD (simulated)",
            is_active=True, platform_code="DEMO",
            display_rule={"chart_type": "line", "simulation_only": True,
                          "seed_marker": MARKER},
            created_by=admin_id, **stamp(),
        )
        db.add(metric)
        db.flush()
    else:
        require_owned(metric, BI_METRIC_CODE,
                      MARKER in (metric.description or "") and metric.platform_code == "DEMO")

    points = []
    for i in range(7):
        day = DEMO_DATE - timedelta(days=6 - i)
        points.append({"date": day.isoformat(), "value": round(120.5 + i * 13.25, 2)})
    app = rows_for(db, BiSimulationApp, app_code=BI_APP_CODE).first()
    if app is None:
        app = BiSimulationApp(
            org_id=ORG_ID, app_code=BI_APP_CODE,
            name="【模拟】GMV 指标模拟应用",
            description=f"{MARKER}; static response for integration tests only.",
            return_mode="STATIC", response_payload=points, enabled=True,
            created_by=admin_id, **stamp(),
        )
        db.add(app)
        db.flush()
    else:
        require_owned(app, BI_APP_CODE, MARKER in (app.description or ""))

    binding = rows_for(db, BiMetricBinding, metric_code=BI_METRIC_CODE, mode="SIMULATION").first()
    if binding is None:
        binding = BiMetricBinding(
            org_id=ORG_ID, metric_code=BI_METRIC_CODE, mode="SIMULATION",
            endpoint=BI_APP_CODE, method="GET", auth_ref=None,
            params={"seed_marker": MARKER}, body_template=None,
            response_path=None, schedule=None, enabled=True, created_by=admin_id,
            **stamp(),
        )
        db.add(binding)
    else:
        require_owned(binding, f"BI binding {BI_METRIC_CODE}", binding.endpoint == BI_APP_CODE)
    return {"metric_code": BI_METRIC_CODE, "app_code": BI_APP_CODE}


def seed_content_and_customer(db, admin_id: int) -> dict[str, Any]:
    product = rows_for(db, Product, name=PRODUCT_NAME).first()
    sku = rows_for(db, ProductSku, sku_code=SKU_CODE).first()
    store = rows_for(db, Store, code="AMZ-US").first()
    order = rows_for(db, Order, order_no=demo_order_no(DEMO_DATE)).first()
    if not product or not sku or not store or not order:
        raise RuntimeError("Core demo product/order dependencies are missing.")

    listing_text = (
        f"{MARKER} — SIMULATED LISTING; NOT FOR PUBLICATION.\n"
        "Reusable food storage set sample with a simple, stackable layout. "
        "This copy is synthetic and makes no verified performance, safety, or certification claims."
    )
    prompt_text = (
        f"{MARKER} — SIMULATED IMAGE PROMPT ONLY; no image was generated. "
        "Neutral studio scene of a generic kitchen storage sample, without logos or claims."
    )
    tasks: dict[str, ContentGenerationTask] = {}
    for task_type, text, result_type in (
        ("LISTING", listing_text, "LISTING"),
        ("IMAGE_PROMPT", prompt_text, "IMAGE_PROMPT"),
    ):
        task = None
        for candidate in rows_for(db, ContentGenerationTask, product_id=product.id,
                                  task_type=task_type).all():
            if json_has_marker(candidate.input_params):
                task = candidate
                break
        if task is None:
            task = ContentGenerationTask(
                org_id=ORG_ID, product_id=product.id, sku_id=sku.id,
                task_type=task_type, platform_code="AMAZON", language="en",
                status="SUCCESS",
                input_params={"seed_marker": MARKER, "simulation_only": True,
                              "note": "No external model or image generator was called."},
                model_name="DEMO-TEMPLATE-NO-LLM", prompt_template=text,
                workflow_id=None, async_task_id=None, error_message=None,
                created_by=admin_id, **stamp(),
            )
            db.add(task)
            db.flush()
        else:
            require_owned(task, f"content task {task_type}", json_has_marker(task.input_params))
        tasks[task_type] = task
        result = None
        for candidate in rows_for(db, ContentGenerationResult, task_id=task.id).all():
            if candidate.result_type == result_type and isinstance(candidate.structured, dict) \
                    and candidate.structured.get("seed_marker") == MARKER:
                result = candidate
                break
        if result is None:
            structured = {"seed_marker": MARKER, "simulation_only": True}
            if result_type == "LISTING":
                structured.update({"title": "【模拟】Reusable Food Storage Set",
                                   "bullets": ["Synthetic sample", "Not a live listing"]})
            else:
                structured["notice"] = "Prompt only; no media asset generated."
            db.add(ContentGenerationResult(
                org_id=ORG_ID, task_id=task.id, result_type=result_type,
                content=text, structured=structured, model_name="DEMO-TEMPLATE-NO-LLM",
                tokens_used=None, provider="LOCAL-DEMO", created_by=admin_id, **stamp(),
            ))

    asset_task = tasks["IMAGE_PROMPT"]
    asset = None
    for candidate in rows_for(db, ContentAsset, task_id=asset_task.id).all():
        if isinstance(candidate.generation_params, dict) \
                and candidate.generation_params.get("seed_marker") == MARKER:
            asset = candidate
            break
    if asset is None:
        placeholder = (
            f"{MARKER}: demo-only asset manifest; no binary file was generated or uploaded."
        )
        asset = ContentAsset(
            org_id=ORG_ID, task_id=asset_task.id, asset_type="DOCUMENT",
            file_path=f"DEMO-ONLY://{MARKER}/no-binary-created.txt", file_url=None,
            mime_type="text/plain", file_size=0,
            checksum=hashlib.sha256(placeholder.encode("utf-8")).hexdigest(),
            generation_params={"seed_marker": MARKER, "simulation_only": True,
                               "mode": "NO_FILE", "notice": placeholder},
            is_real_file=False, storage_object_id=None, created_by=admin_id, **stamp(),
        )
        db.add(asset)

    conversation = rows_for(db, CustomerConversation, buyer_id=f"DEMO-BUYER-{MARKER}").first()
    if conversation is None:
        conversation = CustomerConversation(
            org_id=ORG_ID, buyer_id=f"DEMO-BUYER-{MARKER}",
            buyer_name="【模拟】Customer Sample", platform_id=1, store_id=store.id,
            channel="AMAZON", language="en", status="PENDING",
            subject=f"【模拟】订单咨询 {MARKER}", last_message_at=DEMO_NOW,
            created_by=admin_id, **stamp(),
        )
        db.add(conversation)
        db.flush()
    else:
        require_owned(conversation, "customer conversation", MARKER in (conversation.subject or ""))

    msg_specs = [
        ("BUYER", f"【模拟数据】Could you check my sample order {demo_order_no(DEMO_DATE)}?", "RECEIVED", False),
        ("AI_DRAFT", f"【模拟回复】This is a demo-only response for {MARKER}; no message was sent.",
         "PENDING_CONFIRM", True),
    ]
    for sender, text, status, is_draft in msg_specs:
        existing = rows_for(db, CustomerMessage, conversation_id=conversation.id,
                            content=text).first()
        if existing is None:
            db.add(CustomerMessage(
                org_id=ORG_ID, conversation_id=conversation.id, sender_type=sender,
                content=text, translated_content=None, language="en", status=status,
                is_ai_draft=is_draft, created_at=DEMO_NOW, updated_at=DEMO_NOW,
                created_by=admin_id, updated_by=admin_id,
            ))

    relation = rows_for(db, CustomerProduct, conversation_id=conversation.id,
                        product_id=product.id, sku_id=sku.id, order_id=order.id).first()
    if relation is None:
        db.add(CustomerProduct(
            org_id=ORG_ID, conversation_id=conversation.id, product_id=product.id,
            sku_id=sku.id, order_id=order.id, relation_type="MENTIONED",
            created_by=admin_id, **stamp(),
        ))

    # One deliberately unlinked agent trace: it is a sample, not a claimed model execution.
    run_no = f"{MARKER}-AGENT-001"
    agent_run = rows_for(db, AgentRun, run_no=run_no).first()
    if agent_run is None:
        agent_run = AgentRun(
            org_id=ORG_ID, run_no=run_no, agent_id="customer_service",
            agent_name="客服 Agent（模拟记录）", action="DEMO_SEED_ONLY",
            status="REJECTED", graph_version="demo-v1", thread_id=run_no,
            user_id=admin_id,
            input_payload={"seed_marker": MARKER, "simulation_only": True,
                           "executed": False},
            output={"simulation_only": True,
                    "notice": "预置 UI 样例，未调用真实 Agent、LLM 或外部工具。"},
            error_code="DEMO_NOT_EXECUTED",
            error_message="仅用于页面联调；不是一次真实 Agent 执行。",
            nodes_executed=["demo_seed_record"], path_taken=["simulation_only"],
            requires_approval=0, approval_ref=None, duration_ms=0,
            started_at=DEMO_NOW, finished_at=DEMO_NOW,
            created_by=admin_id, **stamp(),
        )
        db.add(agent_run)
        db.flush()
    else:
        require_owned(agent_run, run_no, json_has_marker(agent_run.input_payload))

    if rows_for(db, AgentMessage, run_id=agent_run.id).count() == 0:
        for step, role, content in (
            (0, "system", f"{MARKER}: simulation-only trace; not a real run."),
            (1, "user", "演示：核对模拟订单并生成待确认回复。"),
            (2, "assistant", "该预置记录未执行真实模型或工具。"),
        ):
            db.add(AgentMessage(
                org_id=ORG_ID, run_id=agent_run.id, role=role, content=content,
                node="demo_seed_record", step=step,
                payload={"seed_marker": MARKER, "simulation_only": True},
                token_estimate=0, created_by=admin_id, **stamp(),
            ))
        db.add(SkillExecution(
            org_id=ORG_ID, run_id=agent_run.id, skill_id="demo_stub",
            skill_name="DEMO only (not executed)", node_name="demo_seed_record", step=1,
            status="SKIPPED", params={"seed_marker": MARKER},
            result={"simulation_only": True, "executed": False},
            result_summary="预置样例；无真实 Skill 调用。", error_message=None,
            duration_ms=0.0, created_by=admin_id, **stamp(),
        ))

    db.flush()
    return {"content_listing_task_id": tasks["LISTING"].id,
            "content_prompt_task_id": tasks["IMAGE_PROMPT"].id,
            "conversation_id": conversation.id, "agent_run_id": agent_run.id,
            "customer_order_id": order.id}


def seed_purchase_documents(db, admin_id: int, refs: dict[str, Any]) -> dict[str, Any]:
    """Append clearly-labelled standalone mock POs, inspection and shipment records.

    These records deliberately have no plan_id: the replenishment task/plan remains at
    its service-approved/executing state until a real evidence object is supplied.
    """
    sku = rows_for(db, ProductSku, sku_code=SKU_CODE).first()
    supplier = rows_for(db, Supplier, supplier_code=SUPPLIER_CODE).first()
    if not sku or not supplier:
        raise RuntimeError("Synthetic SKU/supplier missing for purchase sample.")

    po_transit_no = f"{MARKER}-PO-TRANSIT-001"
    po_received_no = f"{MARKER}-PO-RECEIVED-001"
    transit = rows_for(db, PurchaseOrder, po_no=po_transit_no).first()
    if transit is None:
        transit = PurchaseOrder(
            org_id=ORG_ID, po_no=po_transit_no, plan_id=None,
            supplier_name=supplier.name, supplier_id=supplier.id,
            sku_id=sku.id, quantity=60, unit_cost=UNIT_COST_CNY,
            total_amount=Decimal("750.00"), currency="CNY", status="CONFIRMED",
            evidence_url=None, created_by=admin_id, **stamp(),
        )
        db.add(transit)
        db.flush()
    else:
        require_owned(transit, po_transit_no, transit.supplier_id == supplier.id
                      and transit.sku_id == sku.id and MARKER in transit.po_no)

    received = rows_for(db, PurchaseOrder, po_no=po_received_no).first()
    if received is None:
        received = PurchaseOrder(
            org_id=ORG_ID, po_no=po_received_no, plan_id=None,
            supplier_name=supplier.name, supplier_id=supplier.id,
            sku_id=sku.id, quantity=44, unit_cost=UNIT_COST_CNY,
            total_amount=Decimal("550.00"), currency="CNY", status="CONFIRMED",
            evidence_url=None, created_by=admin_id, **stamp(),
        )
        db.add(received)
        db.flush()
    else:
        require_owned(received, po_received_no, received.supplier_id == supplier.id
                      and received.sku_id == sku.id and MARKER in received.po_no)

    for po, qty in ((transit, 60), (received, 44)):
        item = rows_for(db, PurchaseOrderItem, purchase_order_id=po.id, sku_id=sku.id).first()
        if item is None:
            db.add(PurchaseOrderItem(
                org_id=ORG_ID, purchase_order_id=po.id, sku_id=sku.id,
                quantity=qty, unit_cost=UNIT_COST_CNY,
                amount=Decimal(qty) * UNIT_COST_CNY, currency="CNY",
                created_by=admin_id, **stamp(),
            ))

    inbound = rows_for(db, InboundRecord, purchase_order_id=received.id,
                       sku_id=sku.id).first()
    if inbound is None:
        db.add(InboundRecord(
            org_id=ORG_ID, purchase_order_id=received.id, sku_id=sku.id,
            received_qty=44, rejected_qty=1,
            inspection_note=f"{MARKER}; synthetic receipt, 43 accepted / 1 rejected.",
            received_at=DEMO_NOW, created_by=admin_id, **stamp(),
        ))

    inspection = None
    for row in rows_for(db, InboundInspection, po_id=received.id).all():
        if MARKER in (row.note or ""):
            inspection = row
            break
    if inspection is None:
        db.add(InboundInspection(
            org_id=ORG_ID, po_id=received.id, inspected_qty=44, passed_qty=43,
            failed_qty=1, result="PARTIAL", evidence_url=None,
            note=f"{MARKER}; synthetic inspection only, not a real QC report.",
            created_by=admin_id, **stamp(),
        ))

    tracking_no = f"{MARKER}-TRACK-001"
    shipment = rows_for(db, ShipmentRecord, po_id=transit.id,
                        tracking_no=tracking_no).first()
    if shipment is None:
        shipment = ShipmentRecord(
            org_id=ORG_ID, po_id=transit.id, tracking_no=tracking_no,
            carrier="DEMO carrier (fictional)",
            shipped_at=DEMO_NOW - timedelta(days=3), eta=DEMO_NOW + timedelta(days=12),
            status="IN_TRANSIT", evidence_url=None, created_by=admin_id, **stamp(),
        )
        db.add(shipment)

    for tx_type, qty, ref_no in (
        ("INBOUND", 43, po_received_no),
        ("OUTBOUND", 35, f"{MARKER}-SALES-AGGREGATE"),
    ):
        tx = rows_for(db, InventoryTransaction, sku_id=sku.id, tx_type=tx_type,
                      ref_no=ref_no).first()
        if tx is None:
            db.add(InventoryTransaction(
                org_id=ORG_ID, sku_id=sku.id, store_id=refs["store_id"],
                tx_type=tx_type, quantity=qty, ref_no=ref_no,
                created_at=DEMO_NOW, updated_at=DEMO_NOW, created_by=admin_id,
            ))
    return {"purchase_order_transit_id": transit.id,
            "purchase_order_received_id": received.id,
            "shipment_id": shipment.id if shipment.id else None}


def seed_forecasts(db, admin_id: int, sku_id: int, store_id: int) -> dict[str, Any]:
    """Run both forecast engines on the explicitly synthetic SKU."""
    from app.algorithms.forecasting.config import ForecastConfig
    from app.algorithms.forecasting.model_registry import algorithm_available
    from app.services.forecast_service import ForecastService
    from app.agents.sales_forecast.service import SalesForecastService

    modern_svc = ForecastService(db, ORG_ID, admin_id, config=ForecastConfig())
    modern = None
    for row in rows_for(db, ForecastTask, sku_id=sku_id).order_by(ForecastTask.id).all():
        if json_has_marker(row.parameters):
            modern = row
            break
    modern_task_no = f"{MARKER}-FORECAST-TASK-001"
    if modern is None:
        collision = rows_for(db, ForecastTask, task_no=modern_task_no).first()
        if collision is not None:
            raise RuntimeError("Safety stop: reserved demo forecast task number is already owned by another row.")
        algorithm = "moving_average"
        available, reason = algorithm_available(algorithm)
        if not available:
            raise RuntimeError(f"Synthetic forecast algorithm unavailable: {algorithm}: {reason}")
        config = modern_svc.config
        modern = ForecastTask(
            org_id=ORG_ID, task_no=modern_task_no, store_id=store_id, sku_id=sku_id,
            horizon_days=14, algorithm=algorithm, status="PENDING", history_days=90,
            parameters={
                "folds": 3, "stockout_mode": config.stockout_mode,
                "random_seed": config.random_seed,
                "thresholds": config.thresholds.as_dict(),
                "weights": {k: getattr(config.weights, k)
                            for k in config.weights.__dataclass_fields__},
                "seed_marker": MARKER, "simulation_only": True,
            },
            created_by=admin_id, **stamp(),
        )
        db.add(modern)
        db.flush()

    if modern.status in ("RUNNING", "FAILED"):
        # This marker-owned task may have been interrupted after its RUNNING commit.
        # Reset only our own task so the supported service path can safely resume it.
        modern.status = "PENDING"
        modern.error_message = None
        modern.started_at = None
        modern.finished_at = None
        db.commit()
        db.refresh(modern)
    if modern.status == "PENDING":
        outcome = modern_svc.execute_task(modern.id)
        db.refresh(modern)
    else:
        outcome = {"task_id": modern.id, "status": modern.status,
                   "selected_algorithm": modern.selected_algorithm,
                   "results": db.query(ForecastResult).filter(
                       ForecastResult.org_id == ORG_ID,
                       ForecastResult.task_id == modern.id).count()}
    if modern.status != "SUCCESS":
        raise RuntimeError(f"Synthetic forecast task did not succeed: {outcome}")

    legacy_svc = SalesForecastService(db, ORG_ID, admin_id)
    legacy = None
    for row in rows_for(db, ForecastRun).order_by(ForecastRun.id.desc()).all():
        if isinstance(row.metrics, dict) and row.metrics.get("seed_marker") == MARKER:
            legacy = row
            break
    if legacy is None:
        model = rows_for(db, ForecastModelDefinition, code="MA_7").first()
        if not model or not model.is_enabled or not legacy_svc.model_executable(model):
            raise RuntimeError("Expected enabled and executable MA_7 model for legacy sales forecast.")
        legacy = ForecastRun(
            org_id=ORG_ID, model_id=model.id, horizon_days=7, status="PENDING",
            input_start=DEMO_NOW - timedelta(days=90), input_end=DEMO_NOW,
            model_version=model.version,
            metrics={"seed_marker": MARKER, "simulation_only": True},
            created_by=admin_id, **stamp(),
        )
        db.add(legacy)
        db.flush()
    elif not json_has_marker(legacy.metrics):
        raise RuntimeError("Safety stop: existing forecast run is not owned by this demo seed.")

    if legacy.status in ("PENDING", "RUNNING", "FAILED"):
        outcome_legacy = legacy_svc.execute_run(legacy.id, [sku_id])
        db.refresh(legacy)
        if legacy.status != "SUCCESS":
            raise RuntimeError(f"Legacy sales forecast did not succeed: {outcome_legacy}")
    if legacy.status != "SUCCESS":
        raise RuntimeError(f"Existing demo sales forecast is not successful: {legacy.status}")
    legacy.metrics = {**(legacy.metrics or {}), "seed_marker": MARKER,
                      "simulation_only": True}
    db.commit()
    return {"forecast_task_id": modern.id, "forecast_task_status": modern.status,
            "forecast_task_results": db.query(ForecastResult).filter(
                ForecastResult.org_id == ORG_ID, ForecastResult.task_id == modern.id).count(),
            "forecast_run_id": legacy.id, "forecast_run_status": legacy.status,
            "forecast_run_results": db.query(ForecastResult).filter(
                ForecastResult.org_id == ORG_ID, ForecastResult.run_id == legacy.id).count()}


def seed_replenishment(db, admin_id: int, approver_id: int, refs: dict[str, Any],
                       forecasts: dict[str, Any]) -> dict[str, Any]:
    from app.agents.replenishment.service import ReplenishmentService
    from app.services.replenishment_service import ReplenishmentTaskService

    legacy_svc = ReplenishmentService(db, ORG_ID, admin_id)
    key = f"{MARKER}:LEGACY-PLAN"
    plan = rows_for(db, ReplenishmentPlan, idempotency_key=key).first()
    if plan is None:
        response = legacy_svc.submit({
            "sku_id": refs["sku_id"], "plan_type": "SMART",
            "store_id": refs["store_id"], "forecast_run_id": forecasts["forecast_run_id"],
            "safety_days": 7, "idempotency_key": key,
        })
        plan = rows_for(db, ReplenishmentPlan, id=response["plan_id"]).first()
        if plan:
            plan.plan_no = f"{MARKER}-LEGACY-PLAN-001"
            plan.created_at = DEMO_NOW
            plan.updated_at = DEMO_NOW
            db.commit()
    if not plan:
        raise RuntimeError("Could not create/read the legacy replenishment plan.")
    if plan.status == "READY_FOR_REVIEW":
        legacy_approver = ReplenishmentService(db, ORG_ID, approver_id)
        legacy_approver.approve(plan.id, True,
                                f"{MARKER}; approved for UI workflow testing only.")
        db.refresh(plan)
    if plan.status == "APPROVED":
        legacy_approver = ReplenishmentService(db, ORG_ID, approver_id)
        legacy_approver.transition(plan.id, "EXECUTING",
                                   f"{MARKER}; no real purchase evidence was supplied.")
        db.refresh(plan)

    rule = rows_for(db, ReplenishmentRule, name=f"【模拟】补货规则-{MARKER}").first()
    if rule is None:
        rule = ReplenishmentRule(
            org_id=ORG_ID, name=f"【模拟】补货规则-{MARKER}", is_default=False,
            service_level=0.95, review_period_days=7, budget_limit=Decimal("100000.00"),
            allow_budget_override=False,
            constraints={"case_pack": 6, "lead_time_days": 15, "seed_marker": MARKER,
                         "simulation_only": True},
            version="DEMO-V1", created_by=admin_id, **stamp(),
        )
        db.add(rule)
        db.commit()
        db.refresh(rule)

    task_service = ReplenishmentTaskService(db, ORG_ID, admin_id)
    task_key = f"{MARKER}:SMART-REPLENISHMENT-TASK"
    task = rows_for(db, ReplenishmentTask, idempotency_key=task_key).first()
    if task is None:
        detail = task_service.create_task(
            sku_ids=[refs["sku_id"]], plan_type="SMART", store_id=refs["store_id"],
            warehouse_id=refs["warehouse_id"], forecast_task_id=forecasts["forecast_task_id"],
            rule_id=rule.id, idempotency_key=task_key, submit=True,
        )
        task = rows_for(db, ReplenishmentTask, id=detail["id"]).first()
        if task:
            task.task_no = f"{MARKER}-SMART-RTASK-001"
            task.ai_note = f"{MARKER}; sample only, not a purchase instruction."
            db.commit()
    if not task:
        raise RuntimeError("Could not create/read the modern replenishment task.")
    if task.status == "DRAFT":
        task_service.submit(task.id)
        db.refresh(task)
    if task.status == "READY_FOR_REVIEW":
        approver_service = ReplenishmentTaskService(db, ORG_ID, approver_id)
        approver_service.decide(task.id, True,
                                f"{MARKER}; approval is only for workflow testing.")
        db.refresh(task)
    return {"legacy_plan_id": plan.id, "legacy_plan_status": plan.status,
            "modern_task_id": task.id, "modern_task_status": task.status,
            "modern_task_items": db.query(ReplenishmentItem).filter_by(
                org_id=ORG_ID, task_id=task.id).count(),
            "rule_id": rule.id}


def seed_customer_followups(db, admin_id: int, approver_id: int,
                            customer: dict[str, Any]) -> dict[str, Any]:
    """Exercise ticket approval and content review only on demo-owned fixtures."""
    from app.agents.customer_service.service import CustomerServiceAgentService

    tickets = []
    for title, ticket_type, order_no, amount, should_approve in (
        (f"【模拟】待审批退款工单-{MARKER}", "REFUND",
         demo_order_no(DEMO_DATE), 39.99, False),
        (f"【模拟】已审批补偿工单-{MARKER}", "COMPENSATION",
         demo_order_no(DEMO_DATE - timedelta(days=1)), 5.00, True),
    ):
        ticket = rows_for(db, CustomerTicket, title=title).first()
        if ticket is None:
            cs_submitter = CustomerServiceAgentService(db, ORG_ID, admin_id)
            created = cs_submitter.create_ticket({
                "ticket_type": ticket_type, "title": title,
                "description": (f"{MARKER}; synthetic test ticket. Do not treat as a real buyer claim. "
                                f"Order reference: {order_no}."),
                "order_no": order_no, "amount": amount, "currency": "USD",
                "conversation_id": customer["conversation_id"],
            })
            ticket = created["ticket"]
        else:
            require_owned(ticket, title, ticket.created_by == admin_id
                          and MARKER in (ticket.description or ""))
        if should_approve and ticket.status == "PENDING_APPROVAL":
            cs_approver = CustomerServiceAgentService(db, ORG_ID, approver_id)
            cs_approver.approve_ticket(
                ticket.id, "APPROVED",
                f"{MARKER}; approved only to test the demo workflow, not a real refund.",
            )
            db.refresh(ticket)
        tickets.append({"id": ticket.id, "title": title, "status": ticket.status})

    from app.agents.content_generation.service import ContentGenerationService
    listing_task_id = customer["content_listing_task_id"]
    compliance_exists = rows_for(db, ContentReview, task_id=listing_task_id,
                                 review_type="COMPLIANCE").first()
    if compliance_exists is None:
        ContentGenerationService(db, ORG_ID, admin_id).check_compliance(listing_task_id)
    human_exists = rows_for(db, ContentReview, task_id=listing_task_id,
                            review_type="HUMAN").first()
    if human_exists is None:
        ContentGenerationService(db, ORG_ID, approver_id).human_review(
            listing_task_id, "APPROVED",
            f"{MARKER}; approved only for UI acceptance; not for publication.",
        )
    return {"tickets": tickets, "compliance_checked": True, "human_reviewed": True,
            "real_refund_or_message_sent": False}


def seed_service_knowledge(db, admin_id: int,
                           core_refs: dict[str, Any]) -> dict[str, Any]:
    """Create/recover one isolated text-only demo RAG document without duplicates."""
    from app.services.rag_service import RagService

    rag = RagService(db, ORG_ID, admin_id)
    base = rows_for(db, KnowledgeBase, code=RAG_BASE_CODE).first()
    if base is None:
        base = rag.create_base(
            name="【模拟】全链路联调知识库", code=RAG_BASE_CODE,
            description=f"{MARKER}; isolated non-default knowledge base.",
            chunk_size=600, chunk_overlap=80, is_default=False,
        )
    else:
        require_owned(base, RAG_BASE_CODE, MARKER in (base.description or ""))
    title = f"【模拟】商品与订单联调说明-{MARKER}"
    mock_doc_text = (
        f"{MARKER}. This is synthetic demo content, not a real product specification or store policy. "
        f"The sample product SKU is {SKU_CODE}. A synthetic order example is "
        f"{demo_order_no(DEMO_DATE)}. Both identifiers are seeded only for interface testing. "
        "Do not use this text to make a real safety, refund, delivery, or compliance claim."
    )
    metadata = {"seed_marker": MARKER, "simulation_only": True}
    digest = hashlib.sha256(mock_doc_text.encode("utf-8")).hexdigest()
    documents = rows_for(db, KnowledgeDocument, knowledge_base_id=base.id,
                         title=title).order_by(KnowledgeDocument.id).all()
    for document in documents:
        require_owned(document, "demo knowledge document",
                      isinstance(document.metadata_json, dict)
                      and document.metadata_json.get("seed_marker") == MARKER)

    indexed = next((doc for doc in documents
                    if doc.status == "INDEXED" and doc.content_hash == digest), None)
    if indexed is not None:
        rag_doc = {
            "document": rag._document_dict(indexed),
            "chunks": [rag._chunk_dict(row) for row in rag.chunks_of(indexed.id)],
            "ok": True, "deduplicated": True, "vector_provider": rag.vs.provider,
        }
    else:
        pending = next((doc for doc in documents if doc.status in ("PENDING", "FAILED")), None)
        if pending is None:
            if documents:
                raise RuntimeError("Safety stop: demo knowledge document exists in an unexpected state/hash.")
            rag_doc = rag.ingest(
                title=title, base_id=base.id, doc_type="FAQ", text=mock_doc_text,
                product_id=core_refs["product_id"], metadata=metadata,
            )
        else:
            if pending.content_hash not in (None, digest):
                raise RuntimeError("Safety stop: pending demo knowledge document has a different content hash.")
            stale_chunks = rows_for(db, KnowledgeChunk, document_id=pending.id).all()
            if stale_chunks:
                # Never delete/rewrite chunks during a seed retry. A human can inspect
                # any partially persisted index state rather than silently replacing it.
                raise RuntimeError("Safety stop: pending demo knowledge document already has chunks; no rows changed.")
            from app.services.document_parsing import chunk_text, parse_document
            parsed = parse_document(None, pending.filename, pending.content_type,
                                    text=mock_doc_text)
            chunks = chunk_text(parsed.text, base.chunk_size, base.chunk_overlap)
            if not chunks:
                raise RuntimeError("Demo knowledge text produced no chunks.")
            # With stale_chunks verified empty, this service helper only appends chunks;
            # deterministic vector IDs make the mock vector-store upsert idempotent.
            rag._persist_chunks(base, pending, chunks, parsed.parser, parsed.warnings,
                                product_id=core_refs["product_id"], metadata=metadata)
            pending.content_hash = digest
            pending.status = "INDEXED"
            pending.parser = parsed.parser
            pending.text_length = len(parsed.text)
            pending.chunk_count = len(chunks)
            pending.indexed_at = DEMO_NOW
            pending.error_message = None
            rag._refresh_base_stats(base)
            db.commit()
            rag_doc = {
                "document": rag._document_dict(pending),
                "chunks": [rag._chunk_dict(row) for row in rag.chunks_of(pending.id)],
                "ok": True, "recovered": True, "vector_provider": rag.vs.provider,
            }
    if not rag_doc.get("ok"):
        raise RuntimeError(f"RAG demo document failed to index: {rag_doc.get('document')}")
    rag_check = RagService(db, ORG_ID, admin_id).search(
        f"{SKU_CODE} simulated sample product", base_id=base.id, top_k=3,
        min_score=0.0, verify=True,
    )
    return {"base_id": base.id, "document_id": rag_doc["document"]["id"],
            "chunks": rag_doc["document"]["chunk_count"],
            "search_hits": rag_check.get("count", 0),
            "fact_check_ok": (rag_check.get("fact_check") or {}).get("ok")}


def seed_bi_points(db, admin_id: int) -> dict[str, Any]:
    """Sync only the dedicated simulation metric; never alter actual BI points."""
    from app.agents.business_intelligence.metrics import sync_metric

    metric_rows = rows_for(db, BiMetricPoint, metric_code=BI_METRIC_CODE).all()
    expected_dates = {(DEMO_DATE - timedelta(days=i)).isoformat() for i in range(7)}
    existing_dates = {row.point_date for row in metric_rows}
    if not metric_rows:
        bi_sync = sync_metric(db, ORG_ID, BI_METRIC_CODE, admin_id)
    elif all(row.source == "SIMULATION:SYNC" for row in metric_rows):
        if expected_dates.issubset(existing_dates):
            bi_sync = {"metric_code": BI_METRIC_CODE, "written": 0,
                       "notice": "Existing demo points were detected; no rows were overwritten."}
        else:
            # Repair only our own explicitly simulated date points if a prior run stopped mid-sync.
            bi_sync = sync_metric(db, ORG_ID, BI_METRIC_CODE, admin_id)
    else:
        raise RuntimeError("Safety stop: BI demo metric has a non-demo data point; no point was changed.")
    return bi_sync


def seed_services(db, admin_id: int, approver_id: int,
                  refs: dict[str, Any], selection_refs: dict[str, Any],
                  core_refs: dict[str, Any]) -> dict[str, Any]:
    """Combined convenience wrapper; main() commits these service paths separately."""
    forecasts = seed_forecasts(db, admin_id, refs["sku_id"], refs["store_id"])
    replenishment = seed_replenishment(db, admin_id, approver_id, refs, forecasts)
    customer = seed_content_and_customer(db, admin_id)
    followups = seed_customer_followups(db, admin_id, approver_id, customer)
    rag = seed_service_knowledge(db, admin_id, core_refs)
    bi_sync = seed_bi_points(db, admin_id)
    return {
        "forecasts": forecasts,
        "replenishment": replenishment,
        "customer": {"conversation_id": customer["conversation_id"],
                     "tickets_created_or_reused": len(followups["tickets"]),
                     "tickets": followups["tickets"]},
        "content": {"listing_task_id": customer["content_listing_task_id"],
                    "image_prompt_task_id": customer["content_prompt_task_id"],
                    "compliance_checked": followups["compliance_checked"],
                    "human_reviewed": followups["human_reviewed"],
                    "real_media_file_created": False},
        "rag": rag,
        "bi_sync": bi_sync,
    }


def print_counts(db) -> None:
    tables = [
        "products", "product_skus", "orders", "order_items", "inventory_positions",
        "inventory_transactions", "sku_daily_sales", "suppliers", "supplier_skus",
        "purchase_orders", "purchase_order_items", "inbound_records", "inbound_inspections",
        "shipment_records", "selection_runs", "selection_items", "selection_offers",
        "forecast_tasks", "forecast_runs", "forecast_results", "forecast_evaluations",
        "forecast_backtest_runs", "forecast_features", "replenishment_plans",
        "replenishment_tasks", "replenishment_items", "replenishment_approvals",
        "customer_conversations", "customer_messages", "customer_tickets",
        "customer_ticket_events", "customer_approvals", "content_generation_tasks",
        "content_generation_results", "content_assets", "content_reviews",
        "env_sources", "env_documents", "env_events", "cost_parameters",
        "cost_parameter_versions", "param_change_requests", "scenario_runs",
        "recalc_tasks", "strategy_profiles", "product_cost_snapshots",
        "product_profit_snapshots", "supplier_quote_history", "bi_metric_bindings",
        "bi_metric_points", "bi_simulation_apps", "knowledge_bases",
        "knowledge_documents", "knowledge_chunks", "agent_runs", "agent_messages",
        "skill_executions",
    ]
    print("Current org-1 counts (post-seed):")
    for table in tables:
        try:
            n = db.execute(text(f"SELECT count(*) FROM {table} WHERE org_id = :org_id"),
                           {"org_id": ORG_ID}).scalar_one()
            print(f"  {table}: {n}")
        except Exception as exc:  # some ancillary table may not be in the live schema
            print(f"  {table}: count unavailable ({type(exc).__name__})")


def _retryable_disconnect(exc: BaseException) -> bool:
    message = str(exc).lower()
    return is_transient_db_error(exc) or "canceling statement due to statement timeout" in message


def run_seed_phase(label: str, operation, attempts: int = 3) -> Any:
    """Run one idempotent phase with a fresh DB session; retry only tunnel disconnects."""
    for attempt in range(1, max(1, attempts) + 1):
        db = SeedSessionLocal()
        result = None
        retry = False
        try:
            admin, approver = validate_target(db)
            result = operation(db, admin, approver)
            db.commit()
        except Exception as exc:
            try:
                db.rollback()
            except Exception:
                pass
            retry = attempt < max(1, attempts) and _retryable_disconnect(exc)
            if not retry:
                raise
            print(f"Transient DB disconnect during '{label}' (attempt {attempt}/{attempts}); "
                  "rolling back and retrying the idempotent phase.", file=sys.stderr)
        finally:
            try:
                db.close()
            except Exception:
                pass
            # The remote PostgreSQL tunnel has a finite connection lifetime. Reopen
            # between phases/attempts rather than holding one connection for the full run.
            SEED_ENGINE.dispose()
        if retry:
            sleep(min(attempt, 2))
            continue
        print(f"Committed phase: {label}")
        return result
    raise RuntimeError(f"Phase '{label}' exhausted its connection retry budget.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write the org-1 demo dataset")
    args = parser.parse_args()

    print(f"Database: {engine.url.database}; target organization: {ORG_ID} {ORG_CODE}; "
          f"marker: {MARKER}")
    db = SeedSessionLocal()
    try:
        # Guard validation itself against accidental writes.  This transaction ends
        # before any apply phase starts.
        db.execute(text("SET TRANSACTION READ ONLY"))
        validate_target(db)
        if not args.apply:
            print("READ-ONLY PREFLIGHT OK. No rows were written. Re-run with --apply to append demo rows.")
            return 0
    except Exception as exc:
        print(f"READ-ONLY PREFLIGHT FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        try:
            db.rollback()
        finally:
            db.close()
            SEED_ENGINE.dispose()

    try:
        core_entities = run_seed_phase(
            "demo product, supplier and inventory entities",
            lambda db, admin, _approver: seed_commerce_entities(db, admin.id),
        )
        core = run_seed_phase(
            "synthetic daily sales and mock orders",
            lambda db, admin, _approver: seed_commerce_demand(
                db, admin.id, core_entities),
        )
        selection = run_seed_phase(
            "separate mock selection and cost records",
            lambda db, admin, _approver: seed_selection_and_costs(db, admin.id, core),
        )
        environment = run_seed_phase(
            "environment and forecast-only cost control",
            lambda db, admin, _approver: seed_environment_and_cost_control(
                db, admin.id, selection, core),
        )
        bi = run_seed_phase(
            "BI demo definitions and simulation binding",
            lambda db, admin, _approver: seed_bi(db, admin.id),
        )
        core_summary = {"core": core, "selection": selection,
                        "environment": environment, "bi": bi}
        print("Appended/reused core demo fixtures:")
        print(json.dumps(core_summary, ensure_ascii=False, indent=2, default=str))

        purchase_docs = run_seed_phase(
            "standalone purchase, inbound and shipment examples",
            lambda db, admin, _approver: seed_purchase_documents(db, admin.id, core),
        )
        print("Purchase/inbound/shipment fixtures:")
        print(json.dumps(purchase_docs, ensure_ascii=False, indent=2, default=str))

        forecasts = run_seed_phase(
            "forecast service paths",
            lambda db, admin, _approver: seed_forecasts(
                db, admin.id, core["sku_id"], core["store_id"]),
        )
        replenishment = run_seed_phase(
            "replenishment approval service paths",
            lambda db, admin, approver: seed_replenishment(
                db, admin.id, approver.id, core, forecasts),
        )
        customer = run_seed_phase(
            "content, customer conversation and non-executed agent sample",
            lambda db, admin, _approver: seed_content_and_customer(db, admin.id),
        )
        customer_followups = run_seed_phase(
            "customer ticket and human content-review workflows",
            lambda db, admin, approver: seed_customer_followups(
                db, admin.id, approver.id, customer),
        )
        rag = run_seed_phase(
            "isolated mock knowledge base and retrieval check",
            lambda db, admin, _approver: seed_service_knowledge(
                db, admin.id, core),
        )
        bi_sync = run_seed_phase(
            "simulated BI metric points",
            lambda db, admin, _approver: seed_bi_points(db, admin.id),
        )

        services = {
            "forecasts": forecasts,
            "replenishment": replenishment,
            "customer": {"conversation_id": customer["conversation_id"],
                         "tickets": customer_followups["tickets"],
                         "agent_run_id": customer["agent_run_id"]},
            "content": {"listing_task_id": customer["content_listing_task_id"],
                        "image_prompt_task_id": customer["content_prompt_task_id"],
                        "compliance_checked": customer_followups["compliance_checked"],
                        "human_reviewed": customer_followups["human_reviewed"],
                        "real_media_file_created": False},
            "rag": rag,
            "bi_sync": bi_sync,
        }
        print("Service-path outcomes:")
        print(json.dumps(services, ensure_ascii=False, indent=2, default=str))
        print("All rows were limited to org_id=1. Existing non-demo rows were not updated or deleted.")
        return 0
    except Exception as exc:
        print(f"SEED STOPPED: {type(exc).__name__}: {exc}", file=sys.stderr)
        print("Previously committed phases, if any, are limited to this marker/org and can be "
              "reused by rerunning the same script; no delete/cleanup was attempted.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
