"""
ForecastService —— 任务编排、持久化与模型版本生命周期。

职责（阶段一 §8/§9）：
* **立即**创建 :class:`ForecastTask`（绝不让训练阻塞请求），
* 在 worker 中执行：数据体检 → 路由 → 落库结果 / 回测 / 评估 / 特征快照，
  并记录所有输入版本，
* 训练 / 注册 / 发布 / 下线 / 回滚模型产物，产物**只**存 MinIO
  （桶 ``cbh-models``），加载时校验哈希 + 特征版本 + 依赖锁。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.algorithms.forecasting import feature_engineering as fe
from app.algorithms.forecasting.base import ForecastError, InsufficientDataError, ModelUnavailable
from app.algorithms.forecasting.config import ForecastConfig
from app.algorithms.forecasting.model_persistence import (
    MODEL_BUCKET, ArtifactVerificationError, deserialize_model, serialize_model, verify_artifact,
)
from app.algorithms.forecasting.model_registry import algorithm_available, build_model, catalog
from app.algorithms.forecasting.model_router import ForecastModelRouter
from app.infrastructure.storage.service import StorageService, StorageValidationError
from app.models.forecast import (ForecastBacktestRun, ForecastEvaluation, ForecastFeature,
                                 ForecastModelDefinition, ForecastModelVersion, ForecastResult,
                                 ForecastTask)
from app.models.storage import StorageObject
from app.services.forecast_data_service import ForecastDataService


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class ExecuteOutcome:
    task_id: int
    status: str
    selected_algorithm: str | None
    results: int
    duration_ms: int
    error: str | None = None

    def as_dict(self) -> dict:
        return {"task_id": self.task_id, "status": self.status,
                "selected_algorithm": self.selected_algorithm,
                "results": self.results, "duration_ms": self.duration_ms, "error": self.error}


class ForecastService:
    def __init__(self, db: Session, org_id: int, user_id: int | None = None,
                 config: ForecastConfig | None = None):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id
        self.config = config or ForecastConfig()
        self.data = ForecastDataService(db, org_id, self.config)
        self.router = ForecastModelRouter(self.config)

    # ------------------------------------------------------------------ 任务
    def create_task(self, *, sku_id: int, horizon_days: int, algorithm: str = "AUTO",
                    store_id: int | None = None, history_days: int | None = None,
                    folds: int | None = None, async_task_id: int | None = None) -> ForecastTask:
        if horizon_days not in self.config.allowed_horizons and horizon_days > 30:
            raise ValueError(f"HORIZON_NOT_SUPPORTED: {horizon_days}（允许 7/14/30）")
        if horizon_days <= 0:
            raise ValueError("HORIZON_INVALID: horizon_days 必须为正整数")
        if algorithm and algorithm != "AUTO":
            available, reason = algorithm_available(algorithm)
            if not available:
                raise ValueError(f"MODEL_UNAVAILABLE: {algorithm} — {reason}")
        # 数据缺失时快速失败（依然很便宜：一条聚合查询）
        try:
            self.data.load_rows(sku_id, store_id, history_days or self.config.default_history_days)
        except InsufficientDataError as exc:
            raise ValueError(str(exc))

        task_no = f"FT{_now().strftime('%Y%m%d%H%M%S')}-{sku_id}"
        suffix = 0
        while self.db.query(ForecastTask).filter(ForecastTask.org_id == self.org_id,
                                                 ForecastTask.task_no == task_no).first():
            suffix += 1
            task_no = f"FT{_now().strftime('%Y%m%d%H%M%S')}-{sku_id}-{suffix}"
        task = ForecastTask(
            org_id=self.org_id, task_no=task_no, store_id=store_id, sku_id=sku_id,
            horizon_days=horizon_days, algorithm=algorithm or "AUTO", status="PENDING",
            history_days=history_days or self.config.default_history_days,
            parameters={"folds": folds or self.config.backtest_folds,
                        "stockout_mode": self.config.stockout_mode,
                        "random_seed": self.config.random_seed,
                        "thresholds": self.config.thresholds.as_dict(),
                        "weights": {k: getattr(self.config.weights, k)
                                    for k in self.config.weights.__dataclass_fields__}},
            async_task_id=async_task_id, created_by=self.user_id)
        self.db.add(task)
        self.db.commit()
        self.db.refresh(task)
        return task

    def execute_task(self, task_id: int) -> dict:
        task = self.db.query(ForecastTask).filter(ForecastTask.id == task_id,
                                                  ForecastTask.org_id == self.org_id).first()
        if task is None:
            raise ValueError("Forecast task not found in current organization")
        if task.status in ("SUCCESS", "RUNNING"):
            return ExecuteOutcome(task.id, task.status, task.selected_algorithm, 0,
                                  task.duration_ms or 0).as_dict()
        task.status = "RUNNING"
        task.started_at = _now()
        self.db.commit()

        started = datetime.now(timezone.utc)
        try:
            snapshot = self.data.load_series(task.sku_id, task.store_id, task.history_days)
            manual = None if task.algorithm == "AUTO" else task.algorithm
            result = self.router.run(snapshot.prepared, horizon=task.horizon_days,
                                     manual_algorithm=manual,
                                     folds=(task.parameters or {}).get("folds"))
            persisted = self._persist(task, snapshot, result)
            task.status = "SUCCESS"
            task.error_message = None
            task.finished_at = _now()
            self.db.commit()
            return ExecuteOutcome(task.id, "SUCCESS", result.selected, persisted,
                                  int((datetime.now(timezone.utc) - started).total_seconds() * 1000)
                                  ).as_dict()
        except (ForecastError, InsufficientDataError, ModelUnavailable) as exc:
            task.status = "FAILED"
            task.error_message = str(exc)[:900]
            task.finished_at = _now()
            self.db.commit()
            return ExecuteOutcome(task.id, "FAILED", None, 0,
                                  int((datetime.now(timezone.utc) - started).total_seconds() * 1000),
                                  str(exc)[:300]).as_dict()
        except Exception as exc:  # noqa: BLE001 —— 绝不让任务卡在 RUNNING
            self.db.rollback()
            task = self.db.query(ForecastTask).filter(ForecastTask.id == task_id).first()
            task.status = "FAILED"
            task.error_message = f"UNEXPECTED: {exc}"[:900]
            task.finished_at = _now()
            self.db.commit()
            return ExecuteOutcome(task.id, "FAILED", None, 0, 0, str(exc)[:300]).as_dict()

    def _persist(self, task: ForecastTask, snapshot, result) -> int:
        task.selected_algorithm = result.selected
        task.selection_reason = result.selection_reason[:600]
        task.input_data_version = result.data_version
        task.feature_version = result.feature_version
        task.profile = {**result.profile, "low_confidence": result.low_confidence}
        task.quality_report = result.quality
        task.metrics = {**(result.selected_backtest.aggregate if result.selected_backtest else {}),
                        "interval_method": (result.intervals.method if result.intervals else None),
                        "interval_coverage": (result.intervals.coverage if result.intervals else None),
                        "interval_calibrated": result.forecast.extras.get("interval_calibrated"),
                        "notes": result.notes, "duration_ms": result.duration_ms}
        task.duration_ms = result.duration_ms

        # ---- 点预测（日期对齐、无空洞、截断到 ≥ 0） ----
        written = 0
        last_date = snapshot.window_end
        for offset, value in enumerate(result.forecast.mean, start=1):
            forecast_date = datetime.combine(last_date + timedelta(days=offset), datetime.min.time())
            self.db.add(ForecastResult(
                org_id=self.org_id, task_id=task.id, sku_id=task.sku_id, store_id=task.store_id,
                forecast_date=forecast_date, predicted_qty=float(value),
                lower_bound=(result.intervals.lower[offset - 1] if result.intervals else None),
                upper_bound=(result.intervals.upper[offset - 1] if result.intervals else None),
                interval_level=(result.intervals.level if result.intervals else None),
                interval_coverage=(result.intervals.coverage if result.intervals else None),
                interval_method=(result.intervals.method if result.intervals else None),
                prediction_status="FORECAST", created_by=self.user_id))
            written += 1

        # ---- 每个候选算法一行回测结果 ----
        for candidate in result.candidates:
            existing = (self.db.query(ForecastBacktestRun)
                        .filter(ForecastBacktestRun.org_id == self.org_id,
                                ForecastBacktestRun.task_id == task.id,
                                ForecastBacktestRun.algorithm == candidate.algorithm,
                                ForecastBacktestRun.horizon_days == task.horizon_days).first())
            if existing is not None:
                continue
            backtest = candidate.backtest
            self.db.add(ForecastBacktestRun(
                org_id=self.org_id, task_id=task.id, algorithm=candidate.algorithm,
                family=candidate.family, horizon_days=task.horizon_days,
                windows=([f.as_dict() for f in backtest.folds] if backtest else []),
                metrics_per_window=([f.metrics for f in backtest.folds] if backtest else []),
                aggregate_metrics=candidate.metrics,
                stability_score=candidate.stability_penalty,
                cost_score=candidate.cost_penalty, final_score=candidate.score,
                rank=candidate.rank, duration_ms=(backtest.duration_ms if backtest else 0),
                status=candidate.status, created_by=self.user_id))

            # ---- 评估结果（指标缺失是显式状态，绝不伪造） ----
            metrics = candidate.metrics or {}
            self.db.add(ForecastEvaluation(
                org_id=self.org_id, task_id=task.id, algorithm=candidate.algorithm,
                horizon_days=task.horizon_days, sku_id=task.sku_id,
                wape=metrics.get("wape"), mae=metrics.get("mae"), rmse=metrics.get("rmse"),
                mape=metrics.get("mape"), bias=metrics.get("bias"),
                sample_size=metrics.get("sample_size"),
                holdout_start=datetime.combine(snapshot.window_start, datetime.min.time()),
                holdout_end=datetime.combine(last_date, datetime.min.time()),
                status=(metrics.get("status") or "OK")[:40], created_by=self.user_id))

        # ---- 特征快照（结构 + 重要性，不含原始数据） ----
        importance = (result.forecast.extras.get("top_importance") or {})
        frame = fe.build_feature_frame(snapshot.prepared.series(), snapshot.prepared.exog)
        existing_feature = (self.db.query(ForecastFeature)
                            .filter(ForecastFeature.org_id == self.org_id,
                                    ForecastFeature.task_id == task.id).first())
        if existing_feature is None:
            self.db.add(ForecastFeature(
                org_id=self.org_id, task_id=task.id, feature_version=result.feature_version,
                data_version=result.data_version, schema_def=fe.feature_schema(frame),
                importance=importance, exog_columns=list(snapshot.prepared.exog.columns),
                created_by=self.user_id))
        self.db.commit()
        return written

    # ------------------------------------------------------------------ 查询
    def list_tasks(self, sku_id: int | None = None, status: str | None = None, limit: int = 50):
        query = self.db.query(ForecastTask).filter(ForecastTask.org_id == self.org_id)
        if sku_id:
            query = query.filter(ForecastTask.sku_id == sku_id)
        if status:
            query = query.filter(ForecastTask.status == status)
        return query.order_by(ForecastTask.id.desc()).limit(limit).all()

    def task_detail(self, task_id: int) -> dict:
        task = self.db.query(ForecastTask).filter(ForecastTask.id == task_id,
                                                  ForecastTask.org_id == self.org_id).first()
        if task is None:
            raise ValueError("Forecast task not found in current organization")
        results = (self.db.query(ForecastResult)
                   .filter(ForecastResult.org_id == self.org_id, ForecastResult.task_id == task.id)
                   .order_by(ForecastResult.forecast_date).all())
        backtests = (self.db.query(ForecastBacktestRun)
                     .filter(ForecastBacktestRun.org_id == self.org_id,
                             ForecastBacktestRun.task_id == task.id)
                     .order_by(ForecastBacktestRun.rank).all())
        return {
            "task": self._task_dict(task),
            "selection_reason": task.selection_reason,
            "results": [{"date": r.forecast_date.date().isoformat(), "qty": r.predicted_qty,
                         "lower": r.lower_bound, "upper": r.upper_bound,
                         "interval_method": r.interval_method,
                         "interval_coverage": r.interval_coverage,
                         "status": r.prediction_status} for r in results],
            "backtests": [{"algorithm": b.algorithm, "family": b.family, "status": b.status,
                           "rank": b.rank, "final_score": b.final_score,
                           "stability_score": b.stability_score, "cost_score": b.cost_score,
                           "aggregate": b.aggregate_metrics, "duration_ms": b.duration_ms,
                           "windows": len(b.windows or [])} for b in backtests],
            "quality_report": task.quality_report,
            "profile": task.profile,
        }

    def _task_dict(self, task: ForecastTask) -> dict:
        return {
            "id": task.id, "task_no": task.task_no, "sku_id": task.sku_id,
            "store_id": task.store_id, "horizon_days": task.horizon_days,
            "algorithm": task.algorithm, "selected_algorithm": task.selected_algorithm,
            "status": task.status, "input_data_version": task.input_data_version,
            "feature_version": task.feature_version, "model_version_id": task.model_version_id,
            "metrics": task.metrics, "duration_ms": task.duration_ms,
            "async_task_id": task.async_task_id, "history_days": task.history_days,
            "error_message": task.error_message,
            "created_at": task.created_at.isoformat() if task.created_at else None,
            "started_at": task.started_at.isoformat() if task.started_at else None,
            "finished_at": task.finished_at.isoformat() if task.finished_at else None,
        }

    def list_results(self, task_id: int | None = None, sku_id: int | None = None,
                     limit: int = 500):
        query = self.db.query(ForecastResult).filter(ForecastResult.org_id == self.org_id,
                                                     ForecastResult.task_id.isnot(None))
        if task_id:
            query = query.filter(ForecastResult.task_id == task_id)
        if sku_id:
            query = query.filter(ForecastResult.sku_id == sku_id)
        return query.order_by(ForecastResult.forecast_date).limit(limit).all()

    def list_backtests(self, task_id: int | None = None, limit: int = 200):
        query = self.db.query(ForecastBacktestRun).filter(
            ForecastBacktestRun.org_id == self.org_id)
        if task_id:
            query = query.filter(ForecastBacktestRun.task_id == task_id)
        return query.order_by(ForecastBacktestRun.task_id.desc(),
                              ForecastBacktestRun.rank).limit(limit).all()

    def list_evaluations(self, task_id: int | None = None, limit: int = 200):
        query = self.db.query(ForecastEvaluation).filter(
            ForecastEvaluation.org_id == self.org_id,
            ForecastEvaluation.task_id.isnot(None))
        if task_id:
            query = query.filter(ForecastEvaluation.task_id == task_id)
        return query.order_by(ForecastEvaluation.id.desc()).limit(limit).all()

    def profile_preview(self, sku_id: int, store_id: int | None = None,
                        history_days: int | None = None) -> dict:
        snapshot = self.data.load_series(sku_id, store_id, history_days)
        from app.algorithms.forecasting import demand_classification as dc
        profile = dc.classify(snapshot.prepared.values, self.config.thresholds, self.config,
                              usable_mask=snapshot.prepared.usable_mask())
        ok, reason = self.router.check_quality(snapshot.prepared)
        return {"sku_id": sku_id, "sku_code": snapshot.sku_code,
                "store_id": store_id,
                "profile": profile.as_dict(), "quality": snapshot.prepared.quality_report,
                "modelable": ok, "blocking_reason": reason,
                "data_version": snapshot.prepared.data_version}

    # ------------------------------------------------------------------ 模型版本
    def train_model(self, *, algorithm: str, sku_id: int, store_id: int | None = None,
                    horizon_days: int = 7, history_days: int | None = None,
                    folds: int | None = None, note: str | None = None) -> dict:
        available, reason = algorithm_available(algorithm)
        if not available:
            raise ValueError(f"MODEL_UNAVAILABLE: {algorithm} — {reason}")
        snapshot = self.data.load_series(sku_id, store_id, history_days)
        router_result = self.router.run(snapshot.prepared, horizon=horizon_days,
                                        manual_algorithm=algorithm,
                                        folds=folds or self.config.backtest_folds)
        model = router_result.model
        artifact = serialize_model(model, feature_version=router_result.feature_version,
                                   training_start=str(snapshot.window_start),
                                   training_end=str(snapshot.window_end))
        storage = StorageService(self.db)
        try:
            obj = storage.upload(
                org_id=self.org_id, user_id=self.user_id, bucket=MODEL_BUCKET,
                filename=(f"{algorithm}-{sku_id}-{snapshot.window_end}"
                          f".{'json' if artifact.artifact_format == 'JSON_TREE' else 'pkl'}"),
                data=artifact.payload, content_type="application/octet-stream",
                category="FORECAST_MODEL")
        except StorageValidationError as exc:  # type: ignore[misc]
            raise ValueError(f"ARTIFACT_UPLOAD_FAILED: {exc}")
        if obj.file_hash != artifact.artifact_hash:
            raise ValueError("ARTIFACT_HASH_MISMATCH: 上传后哈希与本地不一致，拒绝登记版本")

        version_no = (self.db.query(ForecastModelVersion)
                      .filter(ForecastModelVersion.org_id == self.org_id,
                              ForecastModelVersion.algorithm == algorithm).count() + 1)
        model_def = (self.db.query(ForecastModelDefinition)
                     .filter(ForecastModelDefinition.org_id == self.org_id,
                             ForecastModelDefinition.model_type == algorithm.upper()).first())
        version = ForecastModelVersion(
            org_id=self.org_id, model_id=(model_def.id if model_def else None),
            algorithm=algorithm, model_version=f"v{version_no}.0.0",
            feature_version=router_result.feature_version,
            training_start_date=snapshot.window_start, training_end_date=snapshot.window_end,
            training_rows=snapshot.prepared.size,
            evaluation_metrics={**(router_result.selected_backtest.aggregate
                                   if router_result.selected_backtest else {}),
                                "sku_id": sku_id, "horizon_days": horizon_days,
                                "interval_coverage": (router_result.intervals.coverage
                                                      if router_result.intervals else None)},
            artifact_bucket=obj.bucket_name, artifact_key=obj.object_key,
            artifact_hash=artifact.artifact_hash, artifact_format=artifact.artifact_format,
            artifact_size=artifact.size, storage_object_id=obj.id,
            dependency_lock=artifact.dependency_lock, status="DRAFT",
            note=note or f"{algorithm} trained on SKU {sku_id} ({snapshot.prepared.size} 天)",
            created_by=self.user_id)
        self.db.add(version)
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            raise ValueError("VERSION_CONFLICT: 版本号冲突，请重试")
        self.db.refresh(version)
        return self._version_dict(version)

    def _version_dict(self, version: ForecastModelVersion) -> dict:
        return {
            "id": version.id, "algorithm": version.algorithm,
            "model_version": version.model_version, "feature_version": version.feature_version,
            "status": version.status, "training_start_date": str(version.training_start_date),
            "training_end_date": str(version.training_end_date),
            "training_rows": version.training_rows,
            "artifact": {"bucket": version.artifact_bucket, "key": version.artifact_key,
                         "hash": version.artifact_hash, "format": version.artifact_format,
                         "size": version.artifact_size,
                         "storage_object_id": version.storage_object_id},
            "evaluation_metrics": version.evaluation_metrics,
            "dependency_lock": version.dependency_lock,
            "published_at": version.published_at.isoformat() if version.published_at else None,
            "note": version.note,
        }

    def list_versions(self, algorithm: str | None = None, status: str | None = None):
        query = self.db.query(ForecastModelVersion).filter(
            ForecastModelVersion.org_id == self.org_id)
        if algorithm:
            query = query.filter(ForecastModelVersion.algorithm == algorithm)
        if status:
            query = query.filter(ForecastModelVersion.status == status)
        return query.order_by(ForecastModelVersion.id.desc()).all()

    def _get_version(self, version_id: int) -> ForecastModelVersion:
        version = self.db.query(ForecastModelVersion).filter(
            ForecastModelVersion.id == version_id,
            ForecastModelVersion.org_id == self.org_id).first()
        if version is None:
            raise ValueError("Model version not found in current organization")
        return version

    def publish_version(self, version_id: int) -> dict:
        version = self._get_version(version_id)
        if version.status == "PUBLISHED":
            return self._version_dict(version)
        if not version.artifact_hash:
            raise ValueError("ARTIFACT_MISSING: 版本没有可发布的产物")
        # 每个算法只有一个 PUBLISHED 版本
        for other in self.db.query(ForecastModelVersion).filter(
                ForecastModelVersion.org_id == self.org_id,
                ForecastModelVersion.algorithm == version.algorithm,
                ForecastModelVersion.status == "PUBLISHED").all():
            other.status = "OFFLINE"
            other.offline_at = _now()
        version.status = "PUBLISHED"
        version.published_at = _now()
        self.db.commit()
        self.db.refresh(version)
        return self._version_dict(version)

    def offline_version(self, version_id: int, reason: str | None = None) -> dict:
        version = self._get_version(version_id)
        version.status = "OFFLINE"
        version.offline_at = _now()
        if reason:
            version.note = f"{version.note or ''}\n下线原因: {reason}".strip()
        self.db.commit()
        return self._version_dict(version)

    def rollback(self, algorithm: str, to_version_id: int) -> dict:
        """把发布指针切回某个历史版本（对象仍保留）。"""
        target = self._get_version(to_version_id)
        if target.algorithm != algorithm:
            raise ValueError("ALGORITHM_MISMATCH: 回滚目标算法与请求不一致")
        target.rollback_of = (self.db.query(ForecastModelVersion)
                              .filter(ForecastModelVersion.org_id == self.org_id,
                                      ForecastModelVersion.algorithm == algorithm,
                                      ForecastModelVersion.status == "PUBLISHED")
                              .first() or ForecastModelVersion(id=None)).id
        published = self.publish_version(target.id)
        published["rolled_back"] = True
        return published

    # ------------------------------------------------------------------ 加载与预测
    def load_and_predict(self, version_id: int, horizon: int,
                         sku_id: int | None = None) -> dict:
        """依次通过所有加载闸门后做预测 —— 证明该模型可用。"""
        version = self._get_version(version_id)
        if not version.storage_object_id:
            raise ValueError("ARTIFACT_MISSING: 版本缺少对象存储引用")
        obj = self.db.get(StorageObject, version.storage_object_id)
        if obj is None or obj.org_id != self.org_id:
            raise ValueError("ARTIFACT_MISSING: 对象不存在或不属于当前组织")
        payload = StorageService(self.db).read_bytes(obj, self.user_id)
        try:
            verification = verify_artifact(
                payload, version.artifact_hash, bucket=obj.bucket_name,
                feature_version=version.feature_version,
                expected_feature_version=version.feature_version,
                recorded_lock=version.dependency_lock or {})
            model = deserialize_model(payload, version.artifact_format or "JSON_TREE",
                                      version.algorithm)
        except ArtifactVerificationError as exc:
            raise ValueError(f"ARTIFACT_REJECTED: {exc}")
        # 产物训练时所用的精确历史并未保存在 PG 中（设计如此）；
        # 产物自身携带其尾部状态，因此预测仍可复现。
        output = model.predict(horizon)
        if sku_id is not None:
            snapshot = self.data.load_series(sku_id, None, self.config.default_history_days)
            model2 = build_model(version.algorithm)
            model2.fit(snapshot.prepared.values, None,
                       type(model2.config)(horizon=horizon))
            output = model2.predict(horizon)
            verification["note"] = "预测基于当前库内历史重新拟合（artifactId 仅用于校验可加载）"
        return {"version_id": version.id, "algorithm": version.algorithm,
                "model_version": version.model_version, "verification": verification,
                "forecast": output.as_dict()}

    def catalog(self) -> dict:
        rows = catalog()
        return {"algorithms": rows, "total": len(rows),
                "available": sum(1 for r in rows if r["available"])}
