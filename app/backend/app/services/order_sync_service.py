"""
订单同步：幂等 upsert + 账本 + outbox 事件。

支持两种真实来源：
* ``IMPORT`` —— 调用方提供规范化订单记录（真实流水线、真实数据库）。
* ``MOCK_PLATFORM`` —— 未配置平台 API 时使用的确定性生成器；
  每条记录都标注 ``data_source=MOCK``，因此绝不可能冒充真实平台数据。

未配置的平台 API **不会**被悄悄模拟：选择 ``PLATFORM_API`` 但没有凭证时返回 ``NOT_CONFIGURED`` 错误。
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.infrastructure.outbox.publisher import publish
from app.models.commerce import Order, OrderItem, ProductSku, Store
from app.models.supply import OrderSyncLog

SUPPORTED_SOURCES = ("IMPORT", "MOCK_PLATFORM", "PLATFORM_API")
FINAL_STATUSES = {"PAID", "SHIPPED", "COMPLETED"}
RETURN_STATUSES = {"RETURNED", "REFUNDED"}


class SyncNotConfigured(Exception):
    """请求的数据源需要凭证，但凭证未配置。"""


class OrderSyncService:
    def __init__(self, db: Session, org_id: int, user_id: int | None = None):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id

    # ------------------------------------------------------------------ 对外接口
    def sync(self, source: str, records: list[dict] | None = None,
             store_id: int | None = None, days: int = 1,
             window_start: datetime | None = None,
             window_end: datetime | None = None) -> dict:
        source = (source or "").upper()
        if source not in SUPPORTED_SOURCES:
            raise ValueError(f"不支持的同步来源 {source}，可选: {SUPPORTED_SOURCES}")
        if source == "PLATFORM_API":
            raise SyncNotConfigured(
                "平台 API 未配置（无凭证）：不能伪造平台订单同步，请使用 IMPORT 或 MOCK_PLATFORM")

        if source == "MOCK_PLATFORM":
            records = records or self._mock_records(store_id=store_id, days=days)

        log = OrderSyncLog(
            org_id=self.org_id, source=source, store_id=store_id,
            window_start=window_start, window_end=window_end,
            data_source="MOCK" if source == "MOCK_PLATFORM" else "INTERNAL",
            status="SUCCESS", created_by=self.user_id, updated_by=self.user_id,
        )
        self.db.add(log)
        self.db.flush()

        inserted = updated = skipped = failed = 0
        errors: list[str] = []
        for position, record in enumerate(records or []):
            try:
                outcome = self._upsert_order(record, mock=(source == "MOCK_PLATFORM"))
            except Exception as exc:  # noqa: BLE001 —— 单条坏记录不应中断整批
                failed += 1
                errors.append(f"#{position}: {exc}")
                continue
            if outcome == "INSERTED":
                inserted += 1
            elif outcome == "UPDATED":
                updated += 1
            else:
                skipped += 1

        log.fetched = len(records or [])
        log.inserted = inserted
        log.updated = updated
        log.skipped = skipped
        log.failed = failed
        log.status = "SUCCESS" if failed == 0 else ("PARTIAL" if inserted + updated else "FAILED")
        log.message = "; ".join(errors[:10]) or None
        self.db.commit()
        self.db.refresh(log)

        if inserted or updated:
            publish(self.db, event_type="ORDER_SYNCED",
                    aggregate_type="order_sync_log", aggregate_id=str(log.id),
                    org_id=self.org_id,
                    payload={"sync_log_id": log.id, "inserted": inserted,
                             "updated": updated, "source": source,
                             "window_start": str(window_start) if window_start else None,
                             "window_end": str(window_end) if window_end else None},
                    idempotency_key=f"order-synced:{log.id}")
            self.db.commit()

        return {
            "sync_log_id": log.id, "source": source, "status": log.status,
            "fetched": log.fetched, "inserted": inserted, "updated": updated,
            "skipped": skipped, "failed": failed, "errors": errors[:10],
            "data_source": log.data_source,
        }

    # ------------------------------------------------------------------ 内部实现
    def _resolve_store(self, store_code: str | None, store_id: int | None) -> Store:
        query = self.db.query(Store).filter(Store.org_id == self.org_id)
        store = None
        if store_id:
            store = query.filter(Store.id == store_id).first()
        elif store_code:
            # 物理列是 `stores.code`；`store_code` 是规格别名（D-1）
            store = query.filter(Store.code == store_code).first()
        if store is None:
            store = query.order_by(Store.id).first()
        if store is None:
            raise ValueError("组织内没有可用店铺，无法同步订单")
        return store

    def _resolve_sku(self, sku_code: str | None) -> ProductSku | None:
        if not sku_code:
            return None
        return (self.db.query(ProductSku)
                .filter(ProductSku.org_id == self.org_id,
                        ProductSku.sku_code == sku_code).first())

    def _upsert_order(self, record: dict, mock: bool = False) -> str:
        order_no = str(record.get("order_no") or "").strip()
        if not order_no:
            raise ValueError("缺少 order_no")

        store = self._resolve_store(record.get("store_code"), record.get("store_id"))
        items = record.get("items") or []
        if not items:
            raise ValueError(f"订单 {order_no} 没有明细")

        status = str(record.get("status") or "PAID").upper()
        ordered_at = record.get("ordered_at")
        if isinstance(ordered_at, str):
            ordered_at = datetime.fromisoformat(ordered_at.replace("Z", "+00:00"))
        ordered_at = ordered_at or datetime.now(timezone.utc)
        total_amount = float(record.get("total_amount") or 0) or sum(
            float(i.get("quantity", 0)) * float(i.get("unit_price", 0)) for i in items)
        currency = record.get("currency") or "CNY"

        existing = (self.db.query(Order)
                    .filter(Order.org_id == self.org_id, Order.order_no == order_no).first())
        if existing is not None:
            version = int(record.get("version") or 1)
            if existing.status == status and not record.get("force_update"):
                return "SKIPPED"          # 重复同步：幂等空操作
            existing.status = status
            existing.total_amount = total_amount
            existing.currency = currency
            existing.version = max(existing.version or 1, version) + 1
            existing.updated_by = self.user_id
            self.db.add(existing)
            self.db.flush()
            return "UPDATED"

        order = Order(
            org_id=self.org_id, order_no=order_no, platform_id=store.platform_id,
            store_id=store.id, status=status, total_amount=total_amount,
            currency=currency, ordered_at=ordered_at, version=1,
            data_source="MOCK" if mock else (record.get("data_source") or "INTERNAL"),
            created_by=self.user_id, updated_by=self.user_id,
        )
        self.db.add(order)
        self.db.flush()

        for item in items:
            sku = self._resolve_sku(item.get("sku_code"))
            if sku is None and item.get("sku_id"):
                sku = (self.db.query(ProductSku)
                       .filter(ProductSku.org_id == self.org_id,
                               ProductSku.id == int(item["sku_id"])).first())
            if sku is None:
                raise ValueError(f"SKU 不存在: {item.get('sku_code') or item.get('sku_id')}")
            self.db.add(OrderItem(
                org_id=self.org_id, order_id=order.id, sku_id=sku.id,
                quantity=int(item.get("quantity") or 0),
                unit_price=float(item.get("unit_price") or sku.sale_price or 0),
                cost_price=float(item.get("cost_price") or sku.cost_price or 0),
                created_by=self.user_id, updated_by=self.user_id,
            ))
        return "INSERTED"

    def _mock_records(self, store_id: int | None, days: int) -> list[dict]:
        """确定性的 MOCK 数据源 —— 显式标注，绝不称为"真实"。"""
        store = self._resolve_store(None, store_id)
        skus = (self.db.query(ProductSku)
                .filter(ProductSku.org_id == self.org_id).order_by(ProductSku.id).limit(6).all())
        if not skus:
            raise ValueError("组织内没有 SKU，无法生成 MOCK 订单")
        rng = random.Random(20261117)
        records = []
        now = datetime.now(timezone.utc)
        for day in range(max(1, min(days, 7))):
            for idx, sku in enumerate(skus[:3], start=1):
                qty = rng.randint(1, 4)
                stamp = (now - timedelta(days=day)).replace(
                    hour=9 + idx, minute=rng.randint(0, 59), second=0, microsecond=0)
                records.append({
                    "order_no": f"MOCK-{stamp:%Y%m%d}-{store.id}-{sku.id}-{idx}",
                    "store_code": store.code,
                    "status": "PAID",
                    "currency": sku.currency or "CNY",
                    "ordered_at": stamp.isoformat(),
                    "data_source": "MOCK",
                    "items": [{"sku_code": sku.sku_code, "quantity": qty,
                               "unit_price": float(sku.sale_price or 0)}],
                })
        return records

    # ------------------------------------------------------------------ 查询
    def list_logs(self, page: int = 1, page_size: int = 20) -> tuple[list[OrderSyncLog], int]:
        query = self.db.query(OrderSyncLog).filter(OrderSyncLog.org_id == self.org_id)
        total = query.count()
        rows = (query.order_by(OrderSyncLog.id.desc())
                .offset((page - 1) * page_size).limit(page_size).all())
        return rows, total
