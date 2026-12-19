"""
预测引擎 API（阶段四）。

每个接口都是薄壳：参数 → ``ForecastService`` → 响应信封。
耗时工作（全算法回测）一律走任务中心并立即返回 ``task_id``，
因此 FastAPI worker 不会被训练阻塞。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.deps import require_button_permission, require_permission
from app.infrastructure.database.session import get_db
from app.models.user import User
from app.services import task_center
from app.services.forecast_service import ForecastService
from app.utils.response import ok, paginated

router = APIRouter(prefix="/forecasts", tags=["forecasts"])

PERM = "forecast:manage"


class TaskIn(BaseModel):
    sku_id: int
    horizon_days: int = 7
    algorithm: str = "AUTO"
    store_id: int | None = None
    history_days: int | None = Field(default=None, ge=28, le=730)
    folds: int | None = Field(default=None, ge=2, le=8)
    sync: bool = False  # 默认：任务入队，先返回 task_id


class TrainIn(BaseModel):
    algorithm: str
    sku_id: int
    store_id: int | None = None
    horizon_days: int = 7
    history_days: int | None = Field(default=None, ge=28, le=730)
    folds: int | None = Field(default=None, ge=2, le=8)
    publish: bool = False
    note: str | None = None


class PredictIn(BaseModel):
    horizon_days: int = 7
    sku_id: int | None = None


class RollbackIn(BaseModel):
    algorithm: str
    version_id: int


def _svc(db: Session, user_org: int, user_id: int) -> ForecastService:
    return ForecastService(db, user_org, user_id)


# ------------------------------------------------------------------ 注册表 / 画像
@router.get("/algorithms")
def algorithms(request: Request, user: User = Depends(require_permission(PERM))):
    """已注册的 16 个算法及其真实依赖可用性（不是一厢情愿的声明）。"""
    from app.algorithms.forecasting.model_registry import catalog
    rows = catalog()
    return ok(request, {"total": len(rows), "available": sum(1 for r in rows if r["available"]),
                        "algorithms": rows})


@router.get("/skus")
def skus_for_forecast(request: Request, db: Session = Depends(get_db),
                      user: User = Depends(require_permission(PERM))):
    svc = _svc(db, user.org_id, user.id)
    return ok(request, {"skus": svc.data.available_skus(), "coverage": svc.data.coverage_note(180)})


@router.get("/profile/{sku_id}")
def profile(sku_id: int, request: Request, store_id: int | None = None,
            history_days: int | None = Query(default=None, ge=28, le=730),
            db: Session = Depends(get_db), user: User = Depends(require_permission(PERM))):
    svc = _svc(db, user.org_id, user.id)
    try:
        return ok(request, svc.profile_preview(sku_id, store_id, history_days))
    except Exception as exc:  # noqa: BLE001 —— NO_DAILY_SALES 等情况
        raise HTTPException(status_code=400, detail=str(exc))


# ------------------------------------------------------------------ 任务
@router.post("/tasks")
def create_task(payload: TaskIn, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_button_permission("button:sales_forecast_engine:run_forecast", PERM))):
    svc = _svc(db, user.org_id, user.id)
    try:
        task = svc.create_task(sku_id=payload.sku_id, horizon_days=payload.horizon_days,
                               algorithm=payload.algorithm, store_id=payload.store_id,
                               history_days=payload.history_days, folds=payload.folds)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if payload.sync:
        outcome = svc.execute_task(task.id)
        return ok(request, {"task_id": task.id, "async": False, "outcome": outcome}, "预测完成")
    async_task = task_center.create_task(db, user.org_id, user.id, "FORECAST_TASK",
                                         f"预测任务 {task.task_no}",
                                         {"forecast_task_id": task.id})
    task.async_task_id = async_task.id
    db.commit()
    task_center.run_task_async(async_task.id)
    return ok(request, {"task_id": task.id, "async_task_id": async_task.id, "async": True,
                        "status": "PENDING",
                        "poll": f"/api/v1/tasks/{async_task.id}"}, "预测任务已提交后台队列")


@router.get("/tasks")
def list_tasks(request: Request, page: int = 1, page_size: int = 20,
               sku_id: int | None = None, status: str | None = None,
               db: Session = Depends(get_db), user: User = Depends(require_permission(PERM))):
    svc = _svc(db, user.org_id, user.id)
    rows = svc.list_tasks(sku_id=sku_id, status=status, limit=page * page_size)
    items = [svc._task_dict(t) for t in rows[(page - 1) * page_size: page * page_size]]
    return paginated(request, items, total=len(rows), page=page, page_size=page_size)


@router.get("/tasks/{task_id}")
def task_detail(task_id: int, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_permission(PERM))):
    svc = _svc(db, user.org_id, user.id)
    try:
        return ok(request, svc.task_detail(task_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/tasks/{task_id}/rerun")
def rerun(task_id: int, request: Request, db: Session = Depends(get_db),
          user: User = Depends(require_button_permission("button:sales_forecast_engine:run_forecast", PERM))):
    """重跑任务并比对 —— 供可复现性检查使用。"""
    svc = _svc(db, user.org_id, user.id)
    try:
        detail_before = svc.task_detail(task_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    task = svc.list_tasks(limit=1)  # noqa: F841 —— 触碰 service 以保持会话状态新鲜
    original = db.query(type(svc.list_tasks(limit=1)[0])).filter_by(id=task_id).first()
    clone = svc.create_task(sku_id=original.sku_id, horizon_days=original.horizon_days,
                            algorithm=original.algorithm, store_id=original.store_id,
                            history_days=original.history_days,
                            folds=(original.parameters or {}).get("folds"))
    outcome = svc.execute_task(clone.id)
    after = svc.task_detail(clone.id)
    identical = ([r["qty"] for r in detail_before["results"]]
                 == [r["qty"] for r in after["results"]])
    return ok(request, {"source_task_id": task_id, "task_id": clone.id,
                        "identical": identical,
                        "selected_algorithm": after["task"]["selected_algorithm"],
                        "data_version_before": detail_before["task"]["input_data_version"],
                        "data_version_after": after["task"]["input_data_version"],
                        "outcome": outcome}, "重跑完成（用于可复现性校验）")


# ------------------------------------------------------------------ 结果 / 回测
@router.get("/results")
def results(request: Request, task_id: int | None = None, sku_id: int | None = None,
            db: Session = Depends(get_db), user: User = Depends(require_permission(PERM))):
    svc = _svc(db, user.org_id, user.id)
    rows = svc.list_results(task_id=task_id, sku_id=sku_id)
    return ok(request, [{"task_id": r.task_id, "sku_id": r.sku_id,
                         "date": r.forecast_date.date().isoformat(),
                         "predicted_qty": r.predicted_qty, "lower": r.lower_bound,
                         "upper": r.upper_bound, "interval_method": r.interval_method,
                         "interval_coverage": r.interval_coverage,
                         "status": r.prediction_status} for r in rows])


@router.get("/backtests")
def backtests(request: Request, task_id: int | None = None,
              db: Session = Depends(get_db), user: User = Depends(require_permission(PERM))):
    svc = _svc(db, user.org_id, user.id)
    rows = svc.list_backtests(task_id=task_id)
    return ok(request, [{"id": b.id, "task_id": b.task_id, "algorithm": b.algorithm,
                         "family": b.family, "horizon_days": b.horizon_days,
                         "status": b.status, "rank": b.rank, "final_score": b.final_score,
                         "stability_score": b.stability_score, "cost_score": b.cost_score,
                         "aggregate": b.aggregate_metrics,
                         "windows": b.windows, "duration_ms": b.duration_ms} for b in rows])


@router.get("/evaluations")
def evaluations(request: Request, task_id: int | None = None,
                db: Session = Depends(get_db), user: User = Depends(require_permission(PERM))):
    svc = _svc(db, user.org_id, user.id)
    rows = svc.list_evaluations(task_id=task_id)
    return ok(request, [{"task_id": e.task_id, "algorithm": e.algorithm,
                         "sku_id": e.sku_id, "horizon_days": e.horizon_days,
                         "wape": e.wape, "mae": e.mae, "rmse": e.rmse, "mape": e.mape,
                         "bias": e.bias, "sample_size": e.sample_size,
                         "status": e.status} for e in rows])


# ------------------------------------------------------------------ 模型版本
@router.post("/models/train")
def train(payload: TrainIn, request: Request, db: Session = Depends(get_db),
          user: User = Depends(require_button_permission("button:sales_forecast_engine:train_forecast_model", PERM))):
    # Training may optionally publish in the same request; publishing is a separate
    # high-impact action and must not be authorized by the training button alone.
    if payload.publish:
        require_button_permission("button:sales_forecast_engine:publish_forecast_model", PERM)(user=user, db=db)
    svc = _svc(db, user.org_id, user.id)
    try:
        version = svc.train_model(algorithm=payload.algorithm, sku_id=payload.sku_id,
                                  store_id=payload.store_id,
                                  horizon_days=payload.horizon_days,
                                  history_days=payload.history_days, folds=payload.folds,
                                  note=payload.note)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if payload.publish:
        version = svc.publish_version(version["id"])
    return ok(request, version, "模型已训练并登记版本（产物在 MinIO，PG 仅存元数据）")


@router.get("/models")
def list_models(request: Request, algorithm: str | None = None, status: str | None = None,
                db: Session = Depends(get_db), user: User = Depends(require_permission(PERM))):
    svc = _svc(db, user.org_id, user.id)
    return ok(request, [svc._version_dict(v) for v in svc.list_versions(algorithm, status)])


@router.post("/models/{version_id}/publish")
def publish(version_id: int, request: Request, db: Session = Depends(get_db),
            user: User = Depends(require_button_permission("button:sales_forecast_engine:publish_forecast_model", PERM))):
    svc = _svc(db, user.org_id, user.id)
    try:
        return ok(request, svc.publish_version(version_id), "已发布（同算法旧版本自动下线）")
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/models/{version_id}/offline")
def offline(version_id: int, request: Request, reason: str | None = None,
            db: Session = Depends(get_db), user: User = Depends(require_button_permission("button:sales_forecast_engine:manage_forecast_models", PERM))):
    svc = _svc(db, user.org_id, user.id)
    try:
        return ok(request, svc.offline_version(version_id, reason), "已下线")
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/models/rollback")
def rollback(payload: RollbackIn, request: Request, db: Session = Depends(get_db),
             user: User = Depends(require_button_permission("button:sales_forecast_engine:manage_forecast_models", PERM))):
    svc = _svc(db, user.org_id, user.id)
    try:
        return ok(request, svc.rollback(payload.algorithm, payload.version_id),
                  "已回滚到历史版本（产物未删除）")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/models/{version_id}/predict")
def predict_with_version(version_id: int, payload: PredictIn, request: Request,
                         db: Session = Depends(get_db),
                         user: User = Depends(require_button_permission("button:sales_forecast_engine:run_forecast", PERM))):
    svc = _svc(db, user.org_id, user.id)
    try:
        return ok(request, svc.load_and_predict(version_id, payload.horizon_days,
                                                payload.sku_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
