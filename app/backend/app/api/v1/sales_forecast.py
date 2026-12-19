"""M5 销量预测 Agent API。"""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.agents.sales_forecast.service import SalesForecastService
from app.core.deps import require_button_permission, require_permission
from app.infrastructure.database.session import get_db
from app.models.commerce import ProductSku
from app.models.forecast import ForecastEvaluation, ForecastRun
from app.models.user import User
from app.services import task_center
from app.utils.response import model_to_dict, ok

router = APIRouter(prefix="/sales-forecast", tags=["M5-sales-forecast"])


class RunIn(BaseModel):
    model_id: int
    horizon_days: int = 7
    sku_ids: list[int] | None = None
    async_mode: bool = False


class ToggleIn(BaseModel):
    is_enabled: bool


class ModelIn(BaseModel):
    code: str
    name: str
    model_type: str
    version: str = "1.0.0"
    config: dict = {}
    description: str | None = None


@router.get("/models")
def models(request: Request, db: Session = Depends(get_db),
           user: User = Depends(require_permission("forecast:manage"))):
    svc = SalesForecastService(db, user.org_id, user.id)
    out = []
    for m in svc.list_models():
        d = model_to_dict(m)
        d["executable"] = svc.model_executable(m)
        out.append(d)
    return ok(request, out)


@router.post("/models")
def create_model(payload: ModelIn, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_button_permission("button:sales_forecast:manage_forecast_models", "forecast:manage"))):
    from app.models.forecast import ForecastModelDefinition
    m = ForecastModelDefinition(org_id=user.org_id, created_by=user.id, **payload.model_dump())
    db.add(m)
    db.commit()
    db.refresh(m)
    return ok(request, model_to_dict(m), "模型已注册")


@router.patch("/models/{model_id}")
def toggle_model(model_id: int, payload: ToggleIn, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_button_permission("button:sales_forecast:manage_forecast_models", "forecast:manage"))):
    svc = SalesForecastService(db, user.org_id, user.id)
    try:
        return ok(request, svc.toggle_model(model_id, payload.is_enabled), "模型状态已更新")
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/skus")
def skus(request: Request, db: Session = Depends(get_db),
         user: User = Depends(require_permission("forecast:manage"))):
    rows = db.query(ProductSku).filter(ProductSku.org_id == user.org_id,
                                       ProductSku.is_active == True).all()  # noqa: E712 —— 忽略与 True/False 的比较告警
    return ok(request, [{"id": s.id, "sku_code": s.sku_code, "product_id": s.product_id} for s in rows])


@router.get("/skus/{sku_id}/history")
def history(sku_id: int, request: Request, days: int = 90, db: Session = Depends(get_db),
            user: User = Depends(require_permission("forecast:manage"))):
    svc = SalesForecastService(db, user.org_id, user.id)
    return ok(request, svc.sku_history(sku_id, days))


@router.post("/runs")
def create_and_execute(payload: RunIn, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(require_button_permission("button:sales_forecast:run_forecast", "forecast:manage"))):
    svc = SalesForecastService(db, user.org_id, user.id)
    try:
        run = svc.create_run(payload.model_id, payload.horizon_days, payload.sku_ids)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if payload.async_mode:
        t = task_center.create_task(db, user.org_id, user.id, "FORECAST_RUN", f"预测 run {run.id}",
                                    {"model_id": payload.model_id, "horizon_days": payload.horizon_days,
                                     "sku_ids": payload.sku_ids})
        task_center.run_task_async(t.id)
        return ok(request, {"run_id": run.id, "task_id": t.id, "status": "PENDING", "async": True},
                  "预测任务已提交后台队列")
    return ok(request, svc.execute_run(run.id, payload.sku_ids))


@router.get("/runs")
def runs(request: Request, db: Session = Depends(get_db),
         user: User = Depends(require_permission("forecast:manage"))):
    rows = db.query(ForecastRun).filter(ForecastRun.org_id == user.org_id).order_by(
        ForecastRun.id.desc()).limit(50).all()
    return ok(request, [model_to_dict(r) for r in rows])


@router.get("/runs/{run_id}")
def run_detail(run_id: int, request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_permission("forecast:manage"))):
    svc = SalesForecastService(db, user.org_id, user.id)
    try:
        return ok(request, svc.run_results(run_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


class CorrectIn(BaseModel):
    result_id: int
    actual_qty: float | None = None
    reason: str


@router.post("/runs/{run_id}/collect-actuals")
def collect_actuals(run_id: int, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_button_permission("button:sales_forecast:collect_actuals", "forecast:manage"))):
    """采集真实订单销量回填预测结果；采集不到的实际值保持空值，不补零。"""
    svc = SalesForecastService(db, user.org_id, user.id)
    try:
        return ok(request, svc.collect_actuals(run_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/results/correct")
def correct_result(payload: CorrectIn, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_button_permission("button:sales_forecast:correct_actuals", "forecast:manage"))):
    """人工修正实际值；预测值不变，必须写明原因。"""
    svc = SalesForecastService(db, user.org_id, user.id)
    try:
        return ok(request, svc.correct_actual(payload.result_id, payload.actual_qty, payload.reason))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/runs/{run_id}/export.json")
def export_json(run_id: int, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_permission("forecast:manage"))):
    """导出一次预测运行的 JSON 留痕（模型、指标、逐条结果与实际值）。"""
    from fastapi.responses import Response
    svc = SalesForecastService(db, user.org_id, user.id)
    try:
        payload = svc.export_json(run_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    from app.agents.sales_forecast.actuals import to_json_text
    return Response(
        content=to_json_text(payload),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="forecast-run-{run_id}.json"'},
    )


@router.get("/evaluations")
def evaluations(request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_permission("forecast:manage"))):
    rows = db.query(ForecastEvaluation).filter(ForecastEvaluation.org_id == user.org_id).order_by(
        ForecastEvaluation.id.desc()).limit(100).all()
    return ok(request, [model_to_dict(r) for r in rows])
