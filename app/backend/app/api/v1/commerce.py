"""电商接口：平台、店铺、商品、SKU、订单、库存。"""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.deps import require_permission
from app.infrastructure.database.session import get_db
from app.models.commerce import (
    InventoryPosition, Order, OrderItem, Platform, Product, ProductSku, Store,
)
from app.models.user import User
from app.utils.response import model_to_dict, ok, paginated

router = APIRouter(tags=["commerce"])


class ProductCreate(BaseModel):
    name: str = Field(min_length=1)
    brand: str | None = None
    category: str | None = None
    description: str | None = None
    data_source: str = "INTERNAL"


class SkuCreate(BaseModel):
    product_id: int
    sku_code: str
    title: str | None = None
    cost_price: float | None = None
    sale_price: float | None = None
    currency: str = "CNY"


class OrderCreate(BaseModel):
    order_no: str
    store_id: int | None = None
    currency: str = "CNY"
    items: list[dict] = []


@router.get("/platforms")
def list_platforms(request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_permission("product:view"))):
    rows = db.query(Platform).filter(Platform.org_id == user.org_id).all()
    return ok(request, [model_to_dict(r) for r in rows])


@router.get("/stores")
def list_stores(request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_permission("product:view"))):
    rows = db.query(Store).filter(Store.org_id == user.org_id).all()
    return ok(request, [model_to_dict(r) for r in rows])


@router.get("/products")
def list_products(request: Request, page: int = 1, page_size: int = 20, keyword: str | None = None,
                  category: str | None = None, db: Session = Depends(get_db),
                  user: User = Depends(require_permission("product:view"))):
    q = db.query(Product).filter(Product.org_id == user.org_id)
    if keyword:
        q = q.filter(Product.name.contains(keyword))
    if category:
        q = q.filter(Product.category == category)
    total = q.count()
    rows = q.order_by(Product.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    items = []
    for p in rows:
        d = model_to_dict(p)
        d["sku_count"] = db.query(ProductSku).filter(ProductSku.product_id == p.id,
                                                     ProductSku.org_id == user.org_id).count()
        items.append(d)
    return paginated(request, items, total, page, page_size)


@router.post("/products")
def create_product(payload: ProductCreate, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_permission("product:manage"))):
    p = Product(org_id=user.org_id, created_by=user.id, **payload.model_dump())
    db.add(p)
    db.commit()
    db.refresh(p)
    return ok(request, model_to_dict(p), "商品已创建")


@router.put("/products/{product_id}")
def update_product(product_id: int, payload: ProductCreate, request: Request,
                   db: Session = Depends(get_db),
                   user: User = Depends(require_permission("product:manage"))):
    p = db.query(Product).filter(Product.id == product_id, Product.org_id == user.org_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="商品不存在")
    for k, v in payload.model_dump().items():
        setattr(p, k, v)
    p.updated_by = user.id
    db.commit()
    return ok(request, model_to_dict(p), "商品已更新")


@router.delete("/products/{product_id}")
def delete_product(product_id: int, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_permission("product:manage"))):
    p = db.query(Product).filter(Product.id == product_id, Product.org_id == user.org_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="商品不存在")
    p.is_active = False
    p.updated_by = user.id
    db.commit()
    return ok(request, {"id": p.id, "is_active": False}, "商品已停用（软删除）")


@router.get("/skus")
def list_skus(request: Request, product_id: int | None = None, db: Session = Depends(get_db),
              user: User = Depends(require_permission("product:view"))):
    q = db.query(ProductSku).filter(ProductSku.org_id == user.org_id)
    if product_id:
        q = q.filter(ProductSku.product_id == product_id)
    rows = q.order_by(ProductSku.id).all()
    names = {p.id: p.name for p in db.query(Product).filter(Product.org_id == user.org_id).all()}
    out = []
    for s in rows:
        d = model_to_dict(s)
        d["product_name"] = names.get(s.product_id)
        out.append(d)
    return ok(request, out)


@router.post("/skus")
def create_sku(payload: SkuCreate, request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_permission("product:manage"))):
    prod = db.query(Product).filter(Product.id == payload.product_id, Product.org_id == user.org_id).first()
    if not prod:
        raise HTTPException(status_code=404, detail="商品不存在")
    if db.query(ProductSku).filter(ProductSku.org_id == user.org_id,
                                   ProductSku.sku_code == payload.sku_code).first():
        raise HTTPException(status_code=400, detail="SKU 编码已存在")
    s = ProductSku(org_id=user.org_id, created_by=user.id, **payload.model_dump())
    db.add(s)
    db.commit()
    db.refresh(s)
    return ok(request, model_to_dict(s), "SKU 已创建")


@router.get("/orders")
def list_orders(request: Request, page: int = 1, page_size: int = 20, status: str | None = None,
                db: Session = Depends(get_db),
                user: User = Depends(require_permission("order:view"))):
    q = db.query(Order).filter(Order.org_id == user.org_id)
    if status:
        q = q.filter(Order.status == status)
    total = q.count()
    rows = q.order_by(Order.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return paginated(request, [model_to_dict(r) for r in rows], total, page, page_size)


@router.get("/orders/{order_id}")
def order_detail(order_id: int, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_permission("order:view"))):
    o = db.query(Order).filter(Order.id == order_id, Order.org_id == user.org_id).first()
    if not o:
        raise HTTPException(status_code=404, detail="订单不存在")
    items = db.query(OrderItem).filter(OrderItem.order_id == o.id, OrderItem.org_id == user.org_id).all()
    d = model_to_dict(o)
    d["items"] = [model_to_dict(i) for i in items]
    return ok(request, d)


@router.post("/orders")
def create_order(payload: OrderCreate, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_permission("order:view"))):
    if db.query(Order).filter(Order.org_id == user.org_id, Order.order_no == payload.order_no).first():
        raise HTTPException(status_code=400, detail="订单号已存在")
    store = None
    if payload.store_id:
        store = db.query(Store).filter(Store.id == payload.store_id, Store.org_id == user.org_id).first()
    from datetime import datetime, timezone
    o = Order(org_id=user.org_id, order_no=payload.order_no, store_id=payload.store_id,
              platform_id=store.platform_id if store else None, currency=payload.currency,
              status="PENDING", ordered_at=datetime.now(timezone.utc), total_amount=0, created_by=user.id)
    db.add(o)
    db.commit()
    db.refresh(o)
    total = 0.0
    for it in payload.items:
        sku = db.query(ProductSku).filter(ProductSku.id == it.get("sku_id"),
                                          ProductSku.org_id == user.org_id).first()
        if not sku:
            continue
        qty = int(it.get("quantity", 1))
        price = float(it.get("unit_price", sku.sale_price or 0))
        total += qty * price
        db.add(OrderItem(org_id=user.org_id, order_id=o.id, sku_id=sku.id, product_id=sku.product_id,
                         quantity=qty, unit_price=price, cost_price=sku.cost_price, created_by=user.id))
    o.total_amount = round(total, 2)
    db.commit()
    return ok(request, model_to_dict(o), "订单已创建")


@router.get("/inventory")
def list_inventory(request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_permission("inventory:view"))):
    rows = db.query(InventoryPosition).filter(InventoryPosition.org_id == user.org_id).all()
    skus = {s.id: s for s in db.query(ProductSku).filter(ProductSku.org_id == user.org_id).all()}
    stores = {s.id: s.name for s in db.query(Store).filter(Store.org_id == user.org_id).all()}
    out = []
    for r in rows:
        s = skus.get(r.sku_id)
        out.append({**model_to_dict(r), "sku_code": s.sku_code if s else None,
                    "store_name": stores.get(r.store_id),
                    "available": r.on_hand - r.committed,
                    "below_safety": (r.on_hand - r.committed) < r.safety_stock})
    return ok(request, out)
