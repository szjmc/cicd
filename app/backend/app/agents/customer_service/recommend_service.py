"""
售前商品推荐的**数据装配**层：把数据库里的真实商品 / SKU / 库存 / 订单事实
装配成 ``recommend.Candidate``，交由纯函数打分。

这里只做取数，不做业务判断；打分逻辑全部在 ``recommend.py``（可单测）。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.agents.customer_service.recommend import (
    Candidate, MAX_RECOMMENDATIONS, build_selling_points, rank_candidates, to_public_dict,
)
from app.models.commerce import (
    InventoryPosition, Order, OrderItem, Product, ProductSku, Store,
)


def _parse_budget(text: str | None) -> float | None:
    """从买家文本里解析预算上限（如 "budget is around $80" / "预算 80 美元"）。

    只认明确的货币数字；解析不出来返回 None（不猜、不限制）。
    """
    if not text:
        return None
    import re
    # 优先匹配 "$80" / "80 美元" / "80 USD" 这类紧跟 budget/预算 关键词的数字。
    budget_kw = re.compile(
        r"(?:budget|预算|max|不超过|under|below|within|最高)\D{0,12}?([0-9][0-9,]*(?:\.[0-9]+)?)\s*(?:usd|美元|dollars?|\$)?",
        re.I,
    )
    money_kw = re.compile(
        r"(?:budget|预算|max|不超过|under|below|within|最高)\D{0,12}?([0-9][0-9,]*(?:\.[0-9]+)?)\s*(?:usd|美元|dollars?)",
        re.I,
    )
    m = money_kw.search(text) or budget_kw.search(text)
    if not m:
        return None
    try:
        value = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    return value if value > 0 else None


def _parse_store_code(text: str | None) -> str | None:
    """从文本里解析店铺代码（如 "A 店" / "store A"）。"""
    if not text:
        return None
    import re
    m = re.search(r"(?:store|shop|店铺)\s*([A-Za-z0-9]{1,10})", text, re.I)
    if m:
        return m.group(1).upper()
    m = re.search(r"([A-Za-z0-9]{1,10})\s*(?:店|号店)", text)
    if m:
        return m.group(1).upper()
    return None


def load_candidates(db: Session, org_id: int, store_code: str | None = None,
                    limit: int = 200) -> list[Candidate]:
    """按组织（可选店铺）装载候选商品及其真实事实。"""
    q = (db.query(ProductSku, Product)
         .join(Product, Product.id == ProductSku.product_id)
         .filter(ProductSku.org_id == org_id,
                 ProductSku.is_active.is_(True),
                 Product.is_active.is_(True)))
    rows = q.limit(limit).all()

    sku_ids = [sku.id for sku, _ in rows]
    sku_map = {sku.id: (sku, prod) for sku, prod in rows}

    # 库存：按 SKU 汇总真实可售库存。
    on_hand: dict[int, int] = {}
    if sku_ids:
        for row in (db.query(InventoryPosition.sku_id, InventoryPosition.on_hand)
                    .filter(InventoryPosition.org_id == org_id,
                            InventoryPosition.sku_id.in_(sku_ids)).all()):
            on_hand[row.sku_id] = on_hand.get(row.sku_id, 0) + int(row.on_hand or 0)

    # 累计销量：按已确认订单的明细汇总（不把草稿订单算进去）。
    sold: dict[int, int] = {}
    if sku_ids:
        order_rows = (db.query(OrderItem.sku_id, OrderItem.quantity)
                      .join(Order, Order.id == OrderItem.order_id)
                      .filter(OrderItem.org_id == org_id,
                              OrderItem.sku_id.in_(sku_ids),
                              Order.status.in_(("PAID", "SHIPPED", "COMPLETED", "DELIVERED")))
                      .all())
        for row in order_rows:
            if row.sku_id:
                sold[row.sku_id] = sold.get(row.sku_id, 0) + int(row.quantity or 0)

    # 店铺过滤：按店铺取该店在售 SKU。
    store_sku_ids: set[int] | None = None
    if store_code:
        store = (db.query(Store).filter(Store.org_id == org_id,
                                        Store.code == store_code,
                                        Store.is_active.is_(True)).first())
        if store:
            store_sku_ids = {
                row.sku_id for row in db.query(InventoryPosition.sku_id).filter(
                    InventoryPosition.org_id == org_id,
                    InventoryPosition.store_id == store.id).all()
                if row.sku_id
            }

    candidates: list[Candidate] = []
    for sku_id, (sku, prod) in sku_map.items():
        if store_sku_ids is not None and sku_id not in store_sku_ids:
            continue
        price = sku.sale_price if sku.sale_price is not None else sku.cost_price
        try:
            price_value = float(price) if price is not None else 0.0
        except (TypeError, ValueError):
            price_value = 0.0
        candidates.append(Candidate(
            sku_id=sku.id,
            product_id=prod.id,
            name=prod.name,
            sku_code=sku.sku_code,
            price=price_value,
            currency=sku.currency or "USD",
            brand=prod.brand,
            category=prod.category,
            sold_units=sold.get(sku_id, 0),
            on_hand=on_hand.get(sku_id, 0),
            store_code=store_code,
            description=prod.description,
        ))
    return candidates


def recommend_products(db: Session, org_id: int, query: str | None = None,
                       budget: float | None = None, store_code: str | None = None,
                       limit: int = MAX_RECOMMENDATIONS) -> dict:
    """售前推荐主入口：召回 → 打分 → 取前 N。

    ``budget`` / ``store_code`` 未显式给出时，尝试从买家文本里解析；都解析不到就不过滤。
    """
    resolved_budget = budget if budget is not None else _parse_budget(query)
    resolved_store = store_code or _parse_store_code(query)
    candidates = load_candidates(db, org_id, resolved_store)
    ranked = rank_candidates(candidates, query, resolved_budget, limit=limit)
    items = [to_public_dict(r) for r in ranked]
    return {
        "items": items,
        "count": len(items),
        "budget": resolved_budget,
        "store_code": resolved_store,
        "candidate_pool": len(candidates),
        "selling_points": build_selling_points(ranked),
        "notice": "推荐依据为真实商品、库存与订单事实；不满足预算或无库存的商品已被淘汰。",
    }
