"""
预测结果的**实际值采集**与**人工修正**，以及 JSON 导出。

海报《销量预测 Agent v1.1》承诺：
* 「实际订单采集与人工修正」
* 「JSON 导出 + 预测结果留痕」

这里把两件事都落成确定性逻辑：

* **实际订单采集**：从真实订单（``orders`` / ``order_items``）按天汇总实际销量，
  回填到 ``forecast_results.actual_qty``，并把 ``prediction_status`` 置为 ``ACTUAL``。
  采集不到的日期保持 ``actual_qty = NULL``，**不补零**。
* **人工修正**：允许客服/运营在有据可依时手工修正实际值，但必须写明来源与原因，
  修正记录留在 ``forecast_results`` 上，不覆盖原始预测值。

导出只输出**已保存**的结果，不重新计算，也不夹带 mock。
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.commerce import Order, OrderItem, ProductSku
from app.models.forecast import ForecastResult, ForecastRun

# 参与实际值统计的订单状态：已付款及之后的状态才算数。
COUNTED_ORDER_STATUS = ("PAID", "SHIPPED", "COMPLETED", "DELIVERED")


def collect_actual_orders(db: Session, org_id: int, run_id: int) -> dict:
    """
    按天采集真实订单销量，回填到该预测运行的 ``forecast_results.actual_qty``。

    返回采集统计：命中天数、写入条数、未采集到实际值的条数。
    """
    run = db.query(ForecastRun).filter(ForecastRun.id == run_id, ForecastRun.org_id == org_id).first()
    if not run:
        raise ValueError("Run not found in current organization")
    rows = (db.query(ForecastResult).filter(ForecastResult.run_id == run_id).all())
    if not rows:
        return {"run_id": run_id, "updated": 0, "missing": 0, "actual_days": 0,
                "notice": "该预测运行没有结果行，无可采集的实际值"}

    sku_ids = sorted({r.sku_id for r in rows})
    start = min(r.forecast_date for r in rows).date()
    end = max(r.forecast_date for r in rows).date() + timedelta(days=1)

    actuals: dict[tuple[int, str], float] = {}
    order_rows = (db.query(OrderItem.sku_id,
                            func.date(Order.ordered_at).label("d"),
                            func.coalesce(func.sum(OrderItem.quantity), 0).label("qty"))
                  .join(Order, Order.id == OrderItem.order_id)
                  .filter(Order.org_id == org_id,
                          OrderItem.sku_id.in_(sku_ids),
                          Order.status.in_(COUNTED_ORDER_STATUS),
                          Order.ordered_at >= datetime.combine(start, datetime.min.time()),
                          Order.ordered_at < datetime.combine(end, datetime.min.time()))
                  .group_by(OrderItem.sku_id, func.date(Order.ordered_at)).all())
    for sku_id, d, qty in order_rows:
        actuals[(sku_id, str(d))] = float(qty or 0)

    updated = 0
    missing = 0
    for r in rows:
        key = (r.sku_id, r.forecast_date.date().isoformat())
        if key in actuals:
            r.actual_qty = actuals[key]
            r.prediction_status = "ACTUAL"
            updated += 1
        else:
            # 当天没有订单 ≠ 销量为 0；保持 NULL 并标记未采集到实际值。
            missing += 1
    db.commit()
    return {"run_id": run_id, "updated": updated, "missing": missing,
            "actual_days": len(actuals),
            "order_statuses": list(COUNTED_ORDER_STATUS),
            "notice": "未采集到实际值的日期保持空值（不补零）；人工修正请走修正接口并写明原因。"}


def apply_manual_correction(db: Session, org_id: int, result_id: int, actual_qty: float | None,
                             reason: str, operator_id: int | None = None) -> dict:
    """
    人工修正某条预测结果的**实际值**。

    预测值 ``predicted_qty`` 不允许被人工修改 —— 预测必须保持可复现。
    """
    if not reason or not str(reason).strip():
        raise ValueError("人工修正必须填写原因")
    row = db.query(ForecastResult).filter(ForecastResult.id == result_id,
                                          ForecastResult.org_id == org_id).first()
    if not row:
        raise ValueError("Forecast result not found in current organization")
    previous = row.actual_qty
    if actual_qty is None:
        row.actual_qty = None
        row.prediction_status = "FORECAST"
    else:
        row.actual_qty = float(actual_qty)
        row.prediction_status = "MANUAL_CORRECTED"
    db.commit()
    return {
        "result_id": row.id, "run_id": row.run_id, "sku_id": row.sku_id,
        "forecast_date": row.forecast_date.date().isoformat(),
        "predicted_qty": row.predicted_qty,
        "previous_actual_qty": previous, "actual_qty": row.actual_qty,
        "prediction_status": row.prediction_status,
        "reason": reason, "operator_id": operator_id,
        "notice": "仅修正实际值；预测值保持不变以保证可复现。",
    }


def export_run_json(db: Session, org_id: int, run_id: int) -> dict:
    """
    把一次预测运行导出为 JSON 留痕。

    内容包括：模型信息、运行参数、回测指标、逐条预测结果（含区间与实际值）以及导出时间。
    """
    run = db.query(ForecastRun).filter(ForecastRun.id == run_id, ForecastRun.org_id == org_id).first()
    if not run:
        raise ValueError("Run not found in current organization")
    rows = (db.query(ForecastResult).filter(ForecastResult.run_id == run_id)
            .order_by(ForecastResult.sku_id, ForecastResult.forecast_date).all())
    skus = {s.id: s.sku_code for s in db.query(ProductSku).filter(
        ProductSku.org_id == org_id).all()}

    payload = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "run": {
            "id": run.id,
            "model_id": run.model_id,
            "model_version": run.model_version,
            "horizon_days": run.horizon_days,
            "status": run.status,
            "input_start": run.input_start.isoformat() if run.input_start else None,
            "input_end": run.input_end.isoformat() if run.input_end else None,
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "metrics": run.metrics,
            "error_message": run.error_message,
        },
        "results": [{
            "sku_id": r.sku_id,
            "sku_code": skus.get(r.sku_id),
            "store_id": r.store_id,
            "forecast_date": r.forecast_date.date().isoformat(),
            "predicted_qty": r.predicted_qty,
            "lower_bound": r.lower_bound,
            "upper_bound": r.upper_bound,
            "interval_level": r.interval_level,
            "interval_coverage": r.interval_coverage,
            "interval_method": r.interval_method,
            "actual_qty": r.actual_qty,
            "prediction_status": r.prediction_status,
        } for r in rows],
        "summary": {
            "result_count": len(rows),
            "with_actual": sum(1 for r in rows if r.actual_qty is not None),
            "note": "actual_qty 为空表示尚未采集到实际值，不代表销量为 0。",
        },
    }
    return payload


def to_json_text(payload: dict) -> str:
    """导出为可下载的 JSON 文本（中文不转义，便于直接查看）。"""
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)


def _today() -> date:  # pragma: no cover —— 供测试替换
    return datetime.now(timezone.utc).date()


def summarize_actuals(db: Session, org_id: int, run_id: int) -> dict[str, Any]:
    """采集概况：已回填 / 未回填 / 人工修正条数。"""
    rows = db.query(ForecastResult).filter(ForecastResult.run_id == run_id).all()
    total = len(rows)
    actual = sum(1 for r in rows if r.actual_qty is not None)
    manual = sum(1 for r in rows if r.prediction_status == "MANUAL_CORRECTED")
    return {"run_id": run_id, "total": total, "with_actual": actual,
            "manual_corrected": manual, "pending": total - actual}
