"""
供应链与日销接口（阶段三）。

覆盖：供应商、供应商-SKU 供货关系、仓库、订单同步、
sku_daily_sales 事实表。所有查询在服务端按组织隔离。
"""
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, require_permission
from app.infrastructure.database.session import get_db
from app.models.commerce import ProductSku, Store
from app.models.supply import (
    OrderSyncLog, SkuDailySales, Supplier, SupplierSku, Warehouse,
)
from app.models.user import User
from app.services.order_sync_service import OrderSyncService, SyncNotConfigured
from app.services.sales_aggregation import SalesAggregationService
from app.utils.response import model_to_dict, ok, paginated

router = APIRouter(tags=["supply"])


# --------------------------------------------------------------------- 表结构
class WarehouseCreate(BaseModel):
    warehouse_code: str = Field(min_length=2, max_length=100)
    name: str = Field(min_length=1, max_length=200)
    region: str | None = None
    address: str | None = None
    capacity_units: int = 0
    is_default: bool = False


class SupplierCreate(BaseModel):
    supplier_code: str = Field(min_length=2, max_length=100)
    name: str = Field(min_length=1, max_length=300)
    contact_name: str | None = None
    contact_phone: str | None = None
    contact_email: str | None = None
    lead_time_days: int = Field(default=15, ge=0, le=365)
    moq: int = Field(default=1, ge=1)
    case_pack_qty: int = Field(default=1, ge=1)
    monthly_capacity: int = Field(default=0, ge=0)
    currency: str = "CNY"
    payment_terms: str | None = None
    status: str = "ACTIVE"


class SupplierUpdate(BaseModel):
    name: str | None = None
    lead_time_days: int | None = Field(default=None, ge=0, le=365)
    moq: int | None = Field(default=None, ge=1)
    case_pack_qty: int | None = Field(default=None, ge=1)
    monthly_capacity: int | None = Field(default=None, ge=0)
    status: str | None = None


class SupplierSkuCreate(BaseModel):
    sku_id: int
    unit_cost: float = Field(default=0, ge=0)
    currency: str = "CNY"
    moq: int = Field(default=1, ge=1)
    case_pack_qty: int = Field(default=1, ge=1)
    lead_time_days: int = Field(default=15, ge=0, le=365)
    is_primary: bool = False


class OrderSyncRequest(BaseModel):
    source: str = "MOCK_PLATFORM"
    records: list[dict] | None = None
    store_id: int | None = None
    days: int = Field(default=1, ge=1, le=7)


# ------------------------------------------------------------------ 仓库
@router.get("/warehouses")
def list_warehouses(request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_permission("inventory:view"))):
    rows = (db.query(Warehouse).filter(Warehouse.org_id == user.org_id)
            .order_by(Warehouse.id).all())
    return ok(request, [model_to_dict(r) for r in rows])


@router.post("/warehouses")
def create_warehouse(payload: WarehouseCreate, request: Request,
                     db: Session = Depends(get_db),
                     user: User = Depends(require_permission("product:manage"))):
    exists = (db.query(Warehouse)
              .filter(Warehouse.org_id == user.org_id,
                      Warehouse.warehouse_code == payload.warehouse_code).first())
    if exists:
        raise HTTPException(status_code=409, detail="仓库编码已存在")
    row = Warehouse(org_id=user.org_id, created_by=user.id, updated_by=user.id,
                    **payload.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    return ok(request, model_to_dict(row), "仓库创建成功")


# ------------------------------------------------------------------- 供应商
@router.get("/suppliers")
def list_suppliers(request: Request, status: str | None = None,
                   q: str | None = None, page: int = 1, page_size: int = 20,
                   db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    query = db.query(Supplier).filter(Supplier.org_id == user.org_id)
    if status:
        query = query.filter(Supplier.status == status)
    if q:
        query = query.filter(Supplier.name.ilike(f"%{q}%") |
                             Supplier.supplier_code.ilike(f"%{q}%"))
    total = query.count()
    rows = (query.order_by(Supplier.id)
            .offset((page - 1) * page_size).limit(page_size).all())
    return paginated(request, [model_to_dict(r) for r in rows], total, page, page_size)


@router.post("/suppliers")
def create_supplier(payload: SupplierCreate, request: Request,
                    db: Session = Depends(get_db),
                    user: User = Depends(require_permission("replenishment:manage"))):
    exists = (db.query(Supplier)
              .filter(Supplier.org_id == user.org_id,
                      Supplier.supplier_code == payload.supplier_code).first())
    if exists:
        raise HTTPException(status_code=409, detail="供应商编码已存在")
    row = Supplier(org_id=user.org_id, created_by=user.id, updated_by=user.id,
                   data_source="INTERNAL", **payload.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    return ok(request, model_to_dict(row), "供应商创建成功")


@router.patch("/suppliers/{supplier_id}")
def update_supplier(supplier_id: int, payload: SupplierUpdate, request: Request,
                    db: Session = Depends(get_db),
                    user: User = Depends(require_permission("replenishment:manage"))):
    row = (db.query(Supplier)
           .filter(Supplier.id == supplier_id, Supplier.org_id == user.org_id).first())
    if row is None:
        raise HTTPException(status_code=404, detail="供应商不存在")
    for key, value in payload.model_dump(exclude_none=True).items():
        setattr(row, key, value)
    row.updated_by = user.id
    db.commit()
    db.refresh(row)
    return ok(request, model_to_dict(row), "供应商已更新")


@router.get("/suppliers/{supplier_id}/skus")
def supplier_skus(supplier_id: int, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    supplier = (db.query(Supplier)
                .filter(Supplier.id == supplier_id, Supplier.org_id == user.org_id).first())
    if supplier is None:
        raise HTTPException(status_code=404, detail="供应商不存在")
    rows = (db.query(SupplierSku, ProductSku)
            .join(ProductSku, ProductSku.id == SupplierSku.sku_id)
            .filter(SupplierSku.org_id == user.org_id,
                    SupplierSku.supplier_id == supplier_id).all())
    return ok(request, [{
        **model_to_dict(link),
        "sku_code": sku.sku_code,
        "product_name": sku.product_id,
        "sale_price": sku.sale_price,
    } for link, sku in rows])


@router.post("/suppliers/{supplier_id}/skus")
def link_supplier_sku(supplier_id: int, payload: SupplierSkuCreate, request: Request,
                      db: Session = Depends(get_db),
                      user: User = Depends(require_permission("replenishment:manage"))):
    supplier = (db.query(Supplier)
                .filter(Supplier.id == supplier_id, Supplier.org_id == user.org_id).first())
    if supplier is None:
        raise HTTPException(status_code=404, detail="供应商不存在")
    sku = (db.query(ProductSku)
           .filter(ProductSku.id == payload.sku_id, ProductSku.org_id == user.org_id).first())
    if sku is None:
        raise HTTPException(status_code=404, detail="SKU 不存在")
    existing = (db.query(SupplierSku)
                .filter(SupplierSku.org_id == user.org_id,
                        SupplierSku.supplier_id == supplier_id,
                        SupplierSku.sku_id == payload.sku_id).first())
    if existing:
        raise HTTPException(status_code=409, detail="该供应商已关联此 SKU")
    row = SupplierSku(org_id=user.org_id, supplier_id=supplier_id,
                      created_by=user.id, updated_by=user.id, **payload.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    return ok(request, model_to_dict(row), "供货关系已建立")


# ------------------------------------------------------------- 订单同步
@router.post("/orders/sync")
def sync_orders(payload: OrderSyncRequest, request: Request,
                db: Session = Depends(get_db),
                user: User = Depends(require_permission("order:view"))):
    service = OrderSyncService(db, org_id=user.org_id, user_id=user.id)
    try:
        result = service.sync(source=payload.source, records=payload.records,
                             store_id=payload.store_id, days=payload.days)
    except SyncNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(request, result, "同步完成")


@router.get("/orders/sync-logs")
def sync_logs(request: Request, page: int = 1, page_size: int = 20,
              db: Session = Depends(get_db),
              user: User = Depends(require_permission("order:view"))):
    query = db.query(OrderSyncLog).filter(OrderSyncLog.org_id == user.org_id)
    total = query.count()
    rows = (query.order_by(OrderSyncLog.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    return paginated(request, [model_to_dict(r) for r in rows], total, page, page_size)


# ------------------------------------------------------------ 日销数据
@router.post("/sales/aggregate")
def aggregate_sales(request: Request, start: date | None = None, end: date | None = None,
                    store_id: int | None = None,
                    db: Session = Depends(get_db),
                    user: User = Depends(require_permission("forecast:manage"))):
    service = SalesAggregationService(db, org_id=user.org_id, user_id=user.id)
    try:
        return ok(request, service.aggregate(start=start, end=end, store_id=store_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/sales/daily")
def daily_sales(request: Request, sku_id: int | None = None,
                store_id: int | None = None, start: date | None = None,
                end: date | None = None, quality_flag: str | None = None,
                page: int = 1, page_size: int = 50,
                db: Session = Depends(get_db),
                user: User = Depends(require_permission("order:view"))):
    query = db.query(SkuDailySales).filter(SkuDailySales.org_id == user.org_id)
    if sku_id:
        query = query.filter(SkuDailySales.sku_id == sku_id)
    if store_id:
        query = query.filter(SkuDailySales.store_id == store_id)
    if start:
        query = query.filter(SkuDailySales.sales_date >= start)
    if end:
        query = query.filter(SkuDailySales.sales_date <= end)
    if quality_flag:
        query = query.filter(SkuDailySales.quality_flag == quality_flag)
    total = query.count()
    rows = (query.order_by(SkuDailySales.sales_date.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    return paginated(request, [model_to_dict(r) for r in rows], total, page, page_size)


@router.get("/sales/series/{sku_id}")
def sales_series(sku_id: int, request: Request, store_id: int | None = None,
                 start: date | None = None, end: date | None = None,
                 db: Session = Depends(get_db),
                 user: User = Depends(require_permission("order:view"))):
    sku = (db.query(ProductSku)
           .filter(ProductSku.id == sku_id, ProductSku.org_id == user.org_id).first())
    if sku is None:
        raise HTTPException(status_code=404, detail="SKU 不存在")
    service = SalesAggregationService(db, org_id=user.org_id, user_id=user.id)
    return ok(request, service.series(sku_id, store_id=store_id, start=start, end=end))


@router.get("/sales/data-quality")
def data_quality(request: Request, days: int = Query(30, ge=1, le=365),
                 db: Session = Depends(get_db),
                 user: User = Depends(require_permission("order:view"))):
    """建模前由预测栈使用的数据质量报告。"""
    from sqlalchemy import func as sqlfunc
    since = datetime.now().date()
    rows = (db.query(SkuDailySales.quality_flag, sqlfunc.count(SkuDailySales.id))
            .filter(SkuDailySales.org_id == user.org_id,
                    SkuDailySales.sales_date >= since.fromordinal(since.toordinal() - days))
            .group_by(SkuDailySales.quality_flag).all())
    breakdown = {flag: count for flag, count in rows}
    total = sum(breakdown.values())
    unmodelled = sum(breakdown.get(flag, 0)
                     for flag in ("PRE_LAUNCH", "MISSING", "COLLECT_FAIL"))
    return ok(request, {
        "window_days": days, "rows": total, "breakdown": breakdown,
        "unusable_ratio": round(unmodelled / total, 4) if total else 0.0,
        "stores": db.query(Store).filter(Store.org_id == user.org_id).count(),
        "note": "MISSING/COLLECT_FAIL 表示数据缺口，会在预测前置检查中被剔除或告警",
    })
