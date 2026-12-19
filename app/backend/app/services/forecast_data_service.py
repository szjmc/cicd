"""
ForecastDataService —— ``sku_daily_sales`` 与算法之间的唯一桥梁。

这里遵守的规则（阶段一 §1）：
* 只读取*净*数量一次（绝不重复扣退货/退款），
* 完整保留 ``quality_flag`` / ``stockout_flag`` 语义，
* 未指定店铺时跨店汇总，并拒绝把 PRE_LAUNCH / MISSING 日悄悄合并成 0，
* 暴露与 ``forecast_tasks.input_data_version`` 完全一致的 ``data_version`` 哈希。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.algorithms.forecasting.base import InsufficientDataError
from app.algorithms.forecasting.config import ForecastConfig
from app.algorithms.forecasting.data_preprocessing import PreparedSeries, prepare_series
from app.models.commerce import ProductSku
from app.models.supply import SkuDailySales


@dataclass
class SeriesSnapshot:
    sku_id: int
    sku_code: str | None
    store_id: int | None
    rows: list[dict]
    prepared: PreparedSeries
    window_start: date
    window_end: date

    def as_summary(self) -> dict:
        return {
            "sku_id": self.sku_id, "sku_code": self.sku_code, "store_id": self.store_id,
            "window_start": str(self.window_start), "window_end": str(self.window_end),
            "rows": len(self.rows), "data_version": self.prepared.data_version,
            "quality_report": self.prepared.quality_report,
        }


class ForecastDataService:
    def __init__(self, db: Session, org_id: int, config: ForecastConfig | None = None):
        self.db = db
        self.org_id = org_id
        self.config = config or ForecastConfig()

    def load_rows(self, sku_id: int, store_id: int | None = None,
                  days: int | None = None) -> list[dict]:
        """单个 SKU（可选限定单店）最近 ``days`` 天的日行。"""
        days = days or self.config.default_history_days
        query = self.db.query(
            SkuDailySales.sales_date.label("date"),
            func.sum(SkuDailySales.net_qty).label("net_qty"),
            func.sum(SkuDailySales.gross_qty).label("gross_qty"),
            func.sum(SkuDailySales.return_qty).label("return_qty"),
            func.bool_or(SkuDailySales.stockout_flag).label("stockout_flag"),
            func.bool_or(SkuDailySales.promotion_flag).label("promotion_flag"),
            func.avg(SkuDailySales.price).label("price"),
        ).filter(SkuDailySales.org_id == self.org_id, SkuDailySales.sku_id == sku_id)
        if store_id is not None:
            query = query.filter(SkuDailySales.store_id == store_id)
        query = query.group_by(SkuDailySales.sales_date).order_by(SkuDailySales.sales_date)
        rows = query.all()
        if not rows:
            raise InsufficientDataError(
                f"NO_DAILY_SALES: SKU {sku_id} 没有日销量记录，请先执行订单同步与日聚合")
        payload = [{
            "date": r.date, "net_qty": float(r.net_qty or 0.0),
            "gross_qty": float(r.gross_qty or 0.0), "return_qty": float(r.return_qty or 0.0),
            "stockout_flag": bool(r.stockout_flag), "promotion_flag": bool(r.promotion_flag),
            "price": float(r.price or 0.0),
        } for r in rows]
        return payload[-days:]

    def load_series(self, sku_id: int, store_id: int | None = None,
                    days: int | None = None) -> SeriesSnapshot:
        rows = self.load_rows(sku_id, store_id, days)
        styled = []
        for row in rows:
            flag = "OK" if row["net_qty"] > 0 else "TRUE_ZERO"
            if row["stockout_flag"]:
                flag = "STOCKOUT"
            styled.append({**row, "quality_flag": flag})
        prepared = prepare_series(styled, self.config)
        sku = self.db.query(ProductSku).filter(ProductSku.id == sku_id,
                                               ProductSku.org_id == self.org_id).first()
        return SeriesSnapshot(
            sku_id=sku_id, sku_code=(sku.sku_code if sku else None), store_id=store_id,
            rows=styled, prepared=prepared,
            window_start=prepared.dates[0].date(), window_end=prepared.dates[-1].date(),
        )

    def available_skus(self) -> list[dict]:
        rows = (self.db.query(SkuDailySales.sku_id, func.count(SkuDailySales.id),
                              func.min(SkuDailySales.sales_date), func.max(SkuDailySales.sales_date))
                .filter(SkuDailySales.org_id == self.org_id).group_by(SkuDailySales.sku_id).all())
        codes = {s.id: s.sku_code for s in self.db.query(ProductSku).filter(
            ProductSku.org_id == self.org_id).all()}
        return [{"sku_id": r[0], "sku_code": codes.get(r[0]), "rows": int(r[1]),
                 "first_date": str(r[2]), "last_date": str(r[3])} for r in rows]

    def coverage_note(self, days: int) -> dict:
        """实际有多少历史数据 —— UI 里展示真实范围，而不是编一个区间。"""
        last = (self.db.query(func.max(SkuDailySales.sales_date))
                .filter(SkuDailySales.org_id == self.org_id).scalar())
        if last is None:
            return {"available": False, "requested_days": days}
        first = (self.db.query(func.min(SkuDailySales.sales_date))
                 .filter(SkuDailySales.org_id == self.org_id).scalar())
        span = (last - first).days + 1 if first else 0
        return {"available": True, "first_date": str(first), "last_date": str(last),
                "requested_days": days, "span_days": span,
                "covers_request": span >= days,
                "note": ("历史覆盖足够" if span >= days
                         else f"库内仅 {span} 天历史，少于请求的 {days} 天")}

    def window_bounds(self, days: int) -> tuple[date, date]:
        last = (self.db.query(func.max(SkuDailySales.sales_date))
                .filter(SkuDailySales.org_id == self.org_id).scalar())
        end = last or date.today()
        return end - timedelta(days=days - 1), end
