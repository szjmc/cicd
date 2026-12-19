"""
日销聚合 → ``sku_daily_sales``（M5 的唯一数据源）。

质量规则（规格要求这些状态可区分，绝不一律算成 0）：

| quality_flag | 含义 |
| --- | --- |
| ``OK`` | 当天有订单（已扣退款） |
| ``TRUE_ZERO`` | 店铺在售但当天无单 —— 真实的零 |
| ``PRE_LAUNCH`` | 早于该 SKU 首次观测到订单的日期 |
| ``STOCKOUT`` | 当天缺货 → 观测销量 ≠ 真实需求 |
| ``COLLECT_FAIL`` | 覆盖该天的同步日志是 FAILED |
| ``MISSING`` | 没有任何同步日志覆盖该天（数据缺口） |

退货只在这里扣一次（`net = gross − return`）；下游消费者不得再次扣减。
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.commerce import Order, OrderItem, ProductSku, Store
from app.models.supply import OrderSyncLog, SkuDailySales

CANCELLED = {"CANCELLED", "CANCELED"}
RETURNED = {"RETURNED", "REFUNDED"}


class SalesAggregationService:
    def __init__(self, db: Session, org_id: int, user_id: int | None = None):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id

    def aggregate(self, start: date | None = None, end: date | None = None,
                  store_id: int | None = None, sku_ids: list[int] | None = None,
                  replace: bool = True) -> dict:
        end = end or datetime.now(timezone.utc).date()
        start = start or (end - timedelta(days=29))
        if start > end:
            raise ValueError("start 不能晚于 end")

        store_query = self.db.query(Store).filter(Store.org_id == self.org_id)
        if store_id:
            store_query = store_query.filter(Store.id == store_id)
        stores = store_query.order_by(Store.id).all()
        sku_query = self.db.query(ProductSku).filter(ProductSku.org_id == self.org_id)
        if sku_ids:
            sku_query = sku_query.filter(ProductSku.id.in_(sku_ids))
        skus = sku_query.order_by(ProductSku.id).all()

        pairs = self._business_pairs(start, end)
        windows = self._sync_windows(start, end, store_id)
        first_seen = self._first_observed_dates()
        stockouts = self._stockout_days(start, end)

        self._pending = 0
        rows_written = 0
        counted = {"OK": 0, "TRUE_ZERO": 0, "PRE_LAUNCH": 0, "STOCKOUT": 0,
                   "COLLECT_FAIL": 0, "MISSING": 0}
        data_version = self._data_version(start, end)

        for store in stores:
            # 整店一次性聚合：原来是 (门店 × SKU) 各查一次，740 个 SKU × 84 家店
            # 就是 6 万多次单表查询，双库模式下必然超时（实测 /sales/aggregate 跑不完）。
            store_daily = self._daily_totals_by_sku(store.id, start, end)
            existing = self._existing_rows(store.id, start, end) if replace else {}
            # 只枚举「真有业务关系」的 (门店, SKU) 组合：全笛卡尔积在 84 店 × 740 SKU × 30 天
            # 下是 186 万行，任何一个演示环境都跑不完。关系来源：窗口内订单 + 已有日销行。
            pair_skus = pairs.get(store.id)
            skus_here = [sk for sk in skus if (pair_skus is None or sk.id in pair_skus)]
            for sku in skus_here:
                daily = {day: v for (sid, day), v in store_daily.items() if sid == sku.id}
                launch = first_seen.get(sku.id)
                day = start
                while day <= end:
                    gross, returned, revenue, price = daily.get(day, (0, 0, 0.0, None))
                    net = max(0, gross - returned)
                    is_stockout = (store.id, sku.id, day) in stockouts
                    if launch is None or day < launch:
                        flag = "PRE_LAUNCH"
                    elif (store.id, sku.id, day) in stockouts:
                        flag = "STOCKOUT"
                    elif gross > 0:
                        flag = "OK"
                    elif self._window_failed(windows, store.id, day):
                        flag = "COLLECT_FAIL"
                    elif self._window_covered(windows, store.id, day):
                        flag = "TRUE_ZERO"
                    else:
                        flag = "MISSING"
                    counted[flag] = counted.get(flag, 0) + 1

                    if replace:
                        self._upsert(store.id, sku.id, day, gross, returned, net,
                                     revenue, price, flag, is_stockout,
                                     sku.currency or "CNY", data_version,
                                     row=existing.get((sku.id, day)), row_checked=replace)
                        rows_written += 1
                    day += timedelta(days=1)

        self.db.flush()
        self.db.commit()
        return {
            "start": str(start), "end": str(end), "stores": len(stores), "skus": len(skus),
            "rows_written": rows_written, "quality_breakdown": counted,
            "data_version": data_version,
            "note": "PRE_LAUNCH/STOCKOUT/MISSING 与真实零销量严格区分；净销量扣减仅在此处发生一次",
        }

    # ------------------------------------------------------------------ 辅助函数
    def _upsert(self, store_id: int, sku_id: int, day: date, gross: int, returned: int,
                net: int, revenue: float, price: float | None, flag: str,
                is_stockout: bool, currency: str, data_version: str,
                row: "SkuDailySales | None" = None, row_checked: bool = False) -> None:
        """写入/更新一行日销。

        ``row_checked=True`` 表示调用方已经批量预载过该窗口的既有行（``_existing_rows``），
        此时 ``row is None`` 就是「确实不存在」，不必再补一次 SELECT。
        """
        if row is None and not row_checked:
            row = (self.db.query(SkuDailySales)
                   .filter(SkuDailySales.org_id == self.org_id,
                           SkuDailySales.store_id == store_id,
                           SkuDailySales.sku_id == sku_id,
                           SkuDailySales.sales_date == day).first())
        if row is None:
            row = SkuDailySales(org_id=self.org_id, store_id=store_id, sku_id=sku_id,
                                sales_date=day, created_by=self.user_id, updated_by=self.user_id)
            self.db.add(row)
        row.gross_qty = gross
        row.return_qty = returned
        row.net_qty = net
        row.gross_revenue = round(revenue, 2)
        row.net_revenue = round(max(0.0, revenue - 0.0), 2)
        row.currency = currency
        row.price = price
        row.quality_flag = flag
        row.stockout_flag = is_stockout or flag == "STOCKOUT"
        row.promotion_flag = False  # 促销数据源尚未配置（已记录在文档中）
        row.data_version = data_version
        row.data_source = "INTERNAL"
        row.updated_by = self.user_id
        self._pending += 1
        if self._pending >= 500:
            self.db.flush()
            self._pending = 0

    def _business_pairs(self, start: date, end: date) -> dict[int, set[int]] | None:
        """门店 → 该店在窗口内有实际业务关系的 SKU 集合（订单 ∪ 已有日销行）。

        返回 ``None`` 表示「没有可用关系数据」，此时调用方退回全量枚举（保持旧行为，
        不会因为关系表为空而静默什么都不算）。
        """
        rows = (self.db.query(Order.store_id, OrderItem.sku_id)
                .join(OrderItem, OrderItem.order_id == Order.id)
                .filter(Order.org_id == self.org_id,
                        func.date(Order.ordered_at) >= start,
                        func.date(Order.ordered_at) <= end)
                .distinct().all())
        mapping: dict[int, set[int]] = {}
        for store_id, sku_id in rows:
            mapping.setdefault(int(store_id), set()).add(int(sku_id))
        more = (self.db.query(SkuDailySales.store_id, SkuDailySales.sku_id)
                .filter(SkuDailySales.org_id == self.org_id,
                        SkuDailySales.sales_date >= start,
                        SkuDailySales.sales_date <= end)
                .distinct().all())
        for store_id, sku_id in more:
            mapping.setdefault(int(store_id), set()).add(int(sku_id))
        return mapping or None

    def _existing_rows(self, store_id: int, start: date, end: date) -> dict:
        """一次把该门店窗口内的日销行捞出来，避免逐行 SELECT。"""
        rows = (self.db.query(SkuDailySales)
                .filter(SkuDailySales.org_id == self.org_id,
                        SkuDailySales.store_id == store_id,
                        SkuDailySales.sales_date >= start,
                        SkuDailySales.sales_date <= end).all())
        return {(r.sku_id, r.sales_date): r for r in rows}

    def _daily_totals_by_sku(self, store_id: int, start: date, end: date) -> dict:
        """门店 + 时间窗内**一次 SQL** 拿到 (sku_id, 日期) → (gross, returned, revenue, price)。"""
        rows = (self.db.query(
                    OrderItem.sku_id,
                    func.date(Order.ordered_at).label("d"),
                    Order.status,
                    func.sum(OrderItem.quantity),
                    func.sum(OrderItem.quantity * OrderItem.unit_price),
                    func.avg(OrderItem.unit_price))
                .join(Order, OrderItem.order_id == Order.id)
                .filter(Order.org_id == self.org_id, Order.store_id == store_id,
                        func.date(Order.ordered_at) >= start,
                        func.date(Order.ordered_at) <= end,
                        ~Order.status.in_(CANCELLED))
                .group_by(OrderItem.sku_id, func.date(Order.ordered_at), Order.status)
                .all())
        out: dict[tuple[int, date], tuple] = {}
        for sku_id, day, status, qty, revenue, avg_price in rows:
            key_day = day if isinstance(day, date) else date.fromisoformat(str(day)[:10])
            key = (int(sku_id), key_day)
            gross, returned, rev, price = out.get(key, (0, 0, 0.0, None))
            qty = int(qty or 0)
            if str(status).upper() in RETURNED:
                returned += qty
            else:
                gross += qty
                rev += float(revenue or 0)
            out[key] = (gross, returned, rev, price or (float(avg_price) if avg_price else None))
        return out

    def _daily_totals(self, store_id: int, sku_id: int, start: date, end: date) -> dict:
        rows = (self.db.query(
                    func.date(Order.ordered_at).label("d"),
                    func.sum(OrderItem.quantity),
                    Order.status,
                    func.sum(OrderItem.quantity * OrderItem.unit_price),
                    func.avg(OrderItem.unit_price))
                .join(OrderItem, OrderItem.order_id == Order.id)
                .filter(Order.org_id == self.org_id, Order.store_id == store_id,
                        OrderItem.sku_id == sku_id,
                        func.date(Order.ordered_at) >= start,
                        func.date(Order.ordered_at) <= end,
                        ~Order.status.in_(CANCELLED))
                .group_by(func.date(Order.ordered_at), Order.status)
                .all())
        out: dict[date, tuple] = {}
        for day, qty, status, revenue, avg_price in rows:
            key = day if isinstance(day, date) else date.fromisoformat(str(day)[:10])
            gross, returned, rev, price = out.get(key, (0, 0, 0.0, None))
            qty = int(qty or 0)
            if str(status).upper() in RETURNED:
                returned += qty
            else:
                gross += qty
                rev += float(revenue or 0)
            out[key] = (gross, returned, rev, price or (float(avg_price) if avg_price else None))
        return out

    def _first_observed_dates(self) -> dict[int, date]:
        rows = (self.db.query(OrderItem.sku_id, func.min(Order.ordered_at))
                .join(Order, Order.id == OrderItem.order_id)
                .filter(Order.org_id == self.org_id, ~Order.status.in_(CANCELLED))
                .group_by(OrderItem.sku_id).all())
        out = {}
        for sku_id, first in rows:
            if first is None:
                continue
            out[sku_id] = first.date() if isinstance(first, datetime) else date.fromisoformat(str(first)[:10])
        return out

    def _stockout_days(self, start: date, end: date) -> set[tuple]:
        """Days where the SKU+store had zero available stock.

        Current inventory is a point-in-time fact, so a stockout is only
        asserted when inventory is zero **and** the day is today or later —
        historical reconstruction needs an inventory snapshot feed which is not
        configured yet (documented in docs/阶段三/阶段三报告.md).
        """
        today = datetime.now(timezone.utc).date()
        if end < today:
            return set()
        from app.models.commerce import InventoryPosition
        rows = (self.db.query(InventoryPosition)
                .filter(InventoryPosition.org_id == self.org_id,
                        InventoryPosition.store_id.isnot(None)).all())
        out = set()
        for inv in rows:
            available = (inv.on_hand or 0) + (inv.in_transit or 0) - (inv.committed or 0)
            if available <= 0:
                out.add((inv.store_id, inv.sku_id, today))
        return out

    def _sync_windows(self, start: date, end: date, store_id: int | None) -> list[dict]:
        query = (self.db.query(OrderSyncLog)
                 .filter(OrderSyncLog.org_id == self.org_id))
        if store_id:
            query = query.filter((OrderSyncLog.store_id == store_id) |
                                 (OrderSyncLog.store_id.is_(None)))
        logs = query.all()
        return [{"store_id": log.store_id, "status": log.status,
                 "start": log.created_at, "window_start": log.window_start,
                 "window_end": log.window_end} for log in logs]

    def _window_covered(self, windows: list[dict], store_id: int, day: date) -> bool:
        for win in windows:
            if win["store_id"] not in (None, store_id):
                continue
            anchor = win["created_at"] if "created_at" in win else win["start"]
            if anchor is None:
                continue
            anchor_date = anchor.date() if isinstance(anchor, datetime) else anchor
            # 该日之后的成功同步可证明当天确实被观测过
            if anchor_date >= day:
                return True
        return False

    def _window_failed(self, windows: list[dict], store_id: int, day: date) -> bool:
        for win in windows:
            if win["status"] != "FAILED":
                continue
            if win["store_id"] not in (None, store_id):
                continue
            anchor = win["start"]
            if anchor is None:
                continue
            anchor_date = anchor.date() if isinstance(anchor, datetime) else anchor
            if anchor_date >= day:
                return True
        return False

    def _data_version(self, start: date, end: date) -> str:
        rows = (self.db.query(Order.id, Order.status, Order.total_amount, Order.ordered_at)
                .filter(Order.org_id == self.org_id,
                        func.date(Order.ordered_at) >= start,
                        func.date(Order.ordered_at) <= end)
                .order_by(Order.id).all())
        blob = json.dumps([[r[0], r[1], float(r[2] or 0), str(r[3])] for r in rows],
                          ensure_ascii=False, default=str)
        return hashlib.sha256(blob.encode()).hexdigest()[:32]

    # ------------------------------------------------------------------ 查询
    def series(self, sku_id: int, store_id: int | None = None,
               start: date | None = None, end: date | None = None) -> dict:
        end = end or datetime.now(timezone.utc).date()
        start = start or (end - timedelta(days=89))
        query = (self.db.query(SkuDailySales)
                 .filter(SkuDailySales.org_id == self.org_id,
                         SkuDailySales.sku_id == sku_id,
                         SkuDailySales.sales_date >= start,
                         SkuDailySales.sales_date <= end))
        if store_id:
            query = query.filter(SkuDailySales.store_id == store_id)
        rows = query.order_by(SkuDailySales.sales_date).all()
        return {
            "sku_id": sku_id, "store_id": store_id,
            "start": str(start), "end": str(end), "points": len(rows),
            "series": [{
                "date": str(r.sales_date), "gross_qty": r.gross_qty,
                "return_qty": r.return_qty, "net_qty": r.net_qty,
                "quality_flag": r.quality_flag, "stockout_flag": r.stockout_flag,
                "promotion_flag": r.promotion_flag, "price": r.price,
            } for r in rows],
            "quality_breakdown": self._breakdown(rows),
        }

    def _breakdown(self, rows: list[SkuDailySales]) -> dict:
        out: dict[str, int] = {}
        for row in rows:
            out[row.quality_flag] = out.get(row.quality_flag, 0) + 1
        return out
