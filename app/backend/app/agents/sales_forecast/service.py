"""销量预测 Agent 服务：历史、运行、回测、评估。"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.agents.sales_forecast import models as fm
from app.models.commerce import Order, OrderItem, Product, ProductSku
from app.models.forecast import (
    ForecastEvaluation, ForecastModelDefinition, ForecastResult, ForecastRun,
)

MIN_HISTORY_DAYS = 14


class SalesForecastService:
    def __init__(self, db: Session, org_id: int, user_id: int | None = None):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id

    # ---- 模型 ----
    def list_models(self):
        return self.db.query(ForecastModelDefinition).filter(
            ForecastModelDefinition.org_id == self.org_id).order_by(ForecastModelDefinition.id).all()

    def toggle_model(self, model_id: int, enabled: bool) -> dict:
        m = self.db.query(ForecastModelDefinition).filter(
            ForecastModelDefinition.id == model_id, ForecastModelDefinition.org_id == self.org_id).first()
        if not m:
            raise ValueError("Model not found in current organization")
        m.is_enabled = enabled
        self.db.commit()
        return {"model_id": m.id, "code": m.code, "is_enabled": m.is_enabled,
                "executable": self.model_executable(m)}

    def model_executable(self, m: ForecastModelDefinition) -> bool:
        if m.model_type in ("MOVING_AVERAGE", "EXP_SMOOTHING", "CROSTON"):
            return True
        return fm.require_optional_model(m.model_type)

    # ---- 历史 ----
    def sku_history(self, sku_id: int, days: int = 90) -> dict:
        end = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        start = end - timedelta(days=days)
        rows = (self.db.query(func.date(Order.ordered_at).label("d"),
                              func.coalesce(func.sum(OrderItem.quantity), 0).label("qty"))
                .join(OrderItem, OrderItem.order_id == Order.id)
                .filter(Order.org_id == self.org_id, OrderItem.sku_id == sku_id,
                        Order.ordered_at >= start, Order.ordered_at < end)
                .group_by(func.date(Order.ordered_at)).order_by("d").all())
        sales = {str(r[0]): float(r[1]) for r in rows}
        series = []
        for i in range(days):
            d = (start + timedelta(days=i)).date()
            series.append({"date": str(d), "qty": sales.get(str(d), 0.0)})
        sku = self.db.query(ProductSku).filter(ProductSku.id == sku_id,
                                               ProductSku.org_id == self.org_id).first()
        return {"sku_id": sku_id,
                "sku_code": sku.sku_code if sku else None,
                "product": (self.db.query(Product).filter(Product.id == sku.product_id).first().name
                            if sku else None),
                "days": days, "series": series,
                "total_qty": sum(s["qty"] for s in series),
                "stockout_note": "缺货期间销量为 0，不能直接视为真实需求为 0"}

    def _history_values(self, sku_id: int, days: int) -> list[float]:
        h = self.sku_history(sku_id, days)
        return [s["qty"] for s in h["series"]]

    # ---- 执行 ----
    def create_run(self, model_id: int, horizon_days: int, sku_ids: list[int] | None = None) -> ForecastRun:
        if horizon_days not in (7, 14, 30):
            raise ValueError("horizon_days must be 7, 14 or 30")
        model = self.db.query(ForecastModelDefinition).filter(
            ForecastModelDefinition.id == model_id,
            ForecastModelDefinition.org_id == self.org_id).first()
        if not model:
            raise ValueError("Model not found in current organization")
        if not model.is_enabled:
            raise ValueError("MODEL_DISABLED: 模型未启用")
        if not self.model_executable(model):
            raise ValueError(f"DEPENDENCY_MISSING: 模型 {model.code} 已启用但依赖未安装，无法执行")
        end = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        start = end - timedelta(days=90)
        run = ForecastRun(org_id=self.org_id, model_id=model.id, horizon_days=horizon_days,
                          status="PENDING", input_start=start, input_end=end,
                          model_version=model.version, created_by=self.user_id)
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)
        return run

    def execute_run(self, run_id: int, sku_ids: list[int] | None = None) -> dict:
        run = self.db.query(ForecastRun).filter(ForecastRun.id == run_id,
                                                ForecastRun.org_id == self.org_id).first()
        if not run:
            raise ValueError("Run not found in current organization")
        model = self.db.query(ForecastModelDefinition).filter(
            ForecastModelDefinition.id == run.model_id).first()
        run.status = "RUNNING"
        run.started_at = datetime.now(timezone.utc)
        self.db.commit()

        if sku_ids is None:
            sku_ids = [s.id for s in self.db.query(ProductSku).filter(
                ProductSku.org_id == self.org_id, ProductSku.is_active == True).all()]  # noqa: E712 —— 忽略与 True/False 的比较告警
        if not sku_ids:
            run.status = "FAILED"
            run.error_message = "NO_SKU_DATA"
            self.db.commit()
            return {"run_id": run_id, "status": "FAILED", "error": "没有可预测的 SKU"}

        produced = 0
        skipped = []
        today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        for sku_id in sku_ids:
            history = self._history_values(sku_id, 90)
            nonzero_days = sum(1 for v in history if v > 0)
            if nonzero_days < MIN_HISTORY_DAYS:
                skipped.append({"sku_id": sku_id, "reason": f"INSUFFICIENT_HISTORY: 非零销量天数 {nonzero_days} < {MIN_HISTORY_DAYS}"})
                continue
            try:
                preds = fm.predict(model.model_type, history, run.horizon_days, model.config)
            except RuntimeError as exc:
                run.status = "FAILED"
                run.error_message = str(exc)
                self.db.commit()
                return {"run_id": run_id, "status": "FAILED", "error": str(exc)}
            for i, p in enumerate(preds):
                self.db.add(ForecastResult(org_id=self.org_id, run_id=run.id, sku_id=sku_id,
                                           forecast_date=today + timedelta(days=i + 1),
                                           predicted_qty=p,
                                           lower_bound=round(p * 0.8, 3),
                                           upper_bound=round(p * 1.2, 3)))
                produced += 1

        # 使用留出窗口回测（最后 7 天）
        metrics = self._backtest(model, sku_ids)
        # Preserve explicit demo-seed ownership tags through the service's metrics write.
        # This keeps an interrupted, marker-owned run discoverable/idempotent on rerun;
        # ordinary forecast runs have no such keys and retain the same payload as before.
        prior_metrics = run.metrics if isinstance(run.metrics, dict) else {}
        demo_tags = {key: prior_metrics[key] for key in ("seed_marker", "simulation_only")
                     if key in prior_metrics}
        run.metrics = {**metrics, **demo_tags}
        run.status = "SUCCESS" if produced else "FAILED"
        run.error_message = None if produced else "NO_RESULTS"
        run.finished_at = datetime.now(timezone.utc)
        self.db.commit()
        return {"run_id": run_id, "status": run.status, "results_created": produced,
                "skipped": skipped, "metrics": metrics, "model_code": model.code,
                "model_version": model.version, "horizon_days": run.horizon_days,
                "input_start": run.input_start.isoformat() if run.input_start else None,
                "input_end": run.input_end.isoformat() if run.input_end else None}

    def _backtest(self, model: ForecastModelDefinition, sku_ids: list[int]) -> dict:
        holdout = 7
        per_sku = []
        for sku_id in sku_ids:
            history = self._history_values(sku_id, 90)
            if len(history) < holdout + MIN_HISTORY_DAYS:
                continue
            train, test = history[:-holdout], history[-holdout:]
            try:
                preds = fm.predict(model.model_type, train, holdout, model.config)
            except RuntimeError:
                return {}
            ev = fm.evaluate(test, preds)
            per_sku.append((sku_id, ev))
            self.db.add(ForecastEvaluation(org_id=self.org_id, run_id=None, sku_id=sku_id,
                                           wape=ev["wape"], mae=ev["mae"], rmse=ev["rmse"],
                                           mape=ev["mape"], bias=ev["bias"],
                                           holdout_start=datetime.now(timezone.utc) - timedelta(days=holdout),
                                           holdout_end=datetime.now(timezone.utc),
                                           sample_size=ev["sample_size"]))
        if not per_sku:
            return {"note": "历史数据不足，未执行回测"}
        def avg(key):
            vals = [e[key] for _, e in per_sku if e[key] is not None]
            return round(sum(vals) / len(vals), 4) if vals else None
        return {"wape": avg("wape"), "mae": avg("mae"), "rmse": avg("rmse"),
                "mape": avg("mape"), "bias": avg("bias"), "skus_evaluated": len(per_sku),
                "holdout_days": holdout,
                "note": "回测基于留出窗口，仅反映历史拟合表现，不代表未来准确率"}

    def latest_success_run(self, sku_id: int | None = None) -> ForecastRun | None:
        q = self.db.query(ForecastRun).filter(ForecastRun.org_id == self.org_id,
                                              ForecastRun.status == "SUCCESS")
        if sku_id:
            q = q.join(ForecastResult, ForecastResult.run_id == ForecastRun.id).filter(
                ForecastResult.sku_id == sku_id)
        return q.order_by(ForecastRun.id.desc()).first()

    def run_results(self, run_id: int) -> dict:
        run = self.db.query(ForecastRun).filter(ForecastRun.id == run_id,
                                                ForecastRun.org_id == self.org_id).first()
        if not run:
            raise ValueError("Run not found in current organization")
        rows = self.db.query(ForecastResult).filter(ForecastResult.run_id == run_id).order_by(
            ForecastResult.sku_id, ForecastResult.forecast_date).all()
        skus = {s.id: s.sku_code for s in self.db.query(ProductSku).filter(
            ProductSku.org_id == self.org_id).all()}
        return {
            "run": {"id": run.id, "status": run.status, "horizon_days": run.horizon_days,
                    "model_version": run.model_version, "metrics": run.metrics,
                    "created_at": run.created_at.isoformat() if run.created_at else None},
            # actual_qty 为 None 表示「未采集到真实销量」，**不是 0**；
            # prediction_status 区分 FORECAST / ACTUAL / MANUAL_CORRECTED。
            "results": [{"result_id": r.id, "sku_id": r.sku_id, "sku_code": skus.get(r.sku_id),
                         "date": r.forecast_date.date().isoformat(), "qty": r.predicted_qty,
                         "lower": r.lower_bound, "upper": r.upper_bound,
                         "actual_qty": r.actual_qty,
                         "prediction_status": r.prediction_status} for r in rows],
        }

    # ---- 实际值采集 / 人工修正 / JSON 导出 ----
    def collect_actuals(self, run_id: int) -> dict:
        """采集真实订单销量回填到预测结果（未采集到的不补零）。"""
        from app.agents.sales_forecast.actuals import collect_actual_orders
        return collect_actual_orders(self.db, self.org_id, run_id)

    def correct_actual(self, result_id: int, actual_qty: float | None, reason: str) -> dict:
        """人工修正实际值（预测值不变，保证可复现）。"""
        from app.agents.sales_forecast.actuals import apply_manual_correction
        return apply_manual_correction(self.db, self.org_id, result_id, actual_qty, reason,
                                        self.user_id)

    def export_json(self, run_id: int) -> dict:
        """导出一次预测运行的 JSON 留痕。"""
        from app.agents.sales_forecast.actuals import export_run_json, summarize_actuals
        payload = export_run_json(self.db, self.org_id, run_id)
        payload["summary"].update(summarize_actuals(self.db, self.org_id, run_id))
        return payload

    def daily_demand_from_forecast(self, run_id: int, sku_id: int) -> float | None:
        """读取一条已成功（SUCCESS）的预测任务，取其日均预测需求。"""
        run = self.db.query(ForecastRun).filter(ForecastRun.id == run_id,
                                                ForecastRun.org_id == self.org_id,
                                                ForecastRun.status == "SUCCESS").first()
        if not run:
            return None
        rows = self.db.query(ForecastResult).filter(ForecastResult.run_id == run_id,
                                                    ForecastResult.sku_id == sku_id).all()
        if not rows:
            return None
        return sum(r.predicted_qty for r in rows) / len(rows)

    def historical_daily_avg(self, sku_id: int, days: int = 30) -> float | None:
        h = self.sku_history(sku_id, days)
        if h["total_qty"] <= 0:
            return None
        return h["total_qty"] / days
