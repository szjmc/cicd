"""
补货任务 API（阶段五）。前缀 ``/replenishments``（复数）。

旧版单 SKU 的 ``/replenishment/*`` 接口为兼容保留；本路由才是
多 SKU、约束驱动、审批把关的引擎。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.deps import require_any_permission, require_button_permission, require_permission
from app.infrastructure.database.session import get_db
from app.models.user import User
from app.services.replenishment_service import (ReplenishmentPermissionError,
                                                ReplenishmentTaskService)
from app.utils.response import model_to_dict, ok, paginated

router = APIRouter(prefix="/replenishments", tags=["M6-replenishments"])

MANAGE = "replenishment:manage"
# 读权限：任一补货权限即可（兼容既有 RBAC 目录，不新增权限码）
VIEW_ANY = ["replenishment:view", "replenishment:manage", "replenishment:approve",
            "replenishment:fulfill"]


def view_guard():
    return require_any_permission(VIEW_ANY)


class PreviewIn(BaseModel):
    sku_ids: list[int] = Field(min_length=1, max_length=50)
    plan_type: str = "SMART"
    store_id: int | None = None
    warehouse_id: int | None = None
    forecast_task_id: int | None = None
    rule_id: int | None = None


class CreateIn(PreviewIn):
    idempotency_key: str | None = None
    submit: bool = True


class DecideIn(BaseModel):
    approve: bool
    comment: str = ""


class TransitionIn(BaseModel):
    target: str
    note: str = ""
    evidence_url: str | None = None
    tracking_no: str | None = None
    carrier: str | None = None


class RuleIn(BaseModel):
    rule_id: int | None = None
    name: str | None = None
    service_level: float | None = Field(default=None, ge=0.5, le=0.999)
    review_period_days: int | None = Field(default=None, ge=1, le=90)
    budget_limit: float | None = Field(default=None, ge=0)
    allow_budget_override: bool | None = None
    constraints: dict | None = None
    is_default: bool | None = None


def _svc(db: Session, user: User) -> ReplenishmentTaskService:
    return ReplenishmentTaskService(db, user.org_id, user.id)


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, ReplenishmentPermissionError):
        return HTTPException(status_code=403, detail=str(exc))
    text = str(exc)
    if text.startswith("FORECAST_REQUIRED"):
        return HTTPException(status_code=409, detail=text)
    if "NOT_FOUND" in text:
        return HTTPException(status_code=404, detail=text)
    return HTTPException(status_code=400, detail=text)


# ------------------------------------------------------------------ 规则
@router.get("/rules")
def list_rules(request: Request, db: Session = Depends(get_db),
               user: User = Depends(view_guard())):
    return ok(request, [model_to_dict(r) for r in _svc(db, user).list_rules()])


@router.post("/rules")
def upsert_rule(payload: RuleIn, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_button_permission("button:replenishment_planner:manage_replenishment_rules", MANAGE))):
    try:
        row = _svc(db, user).upsert_rule(payload.model_dump())
    except ValueError as exc:
        raise _error(exc)
    return ok(request, model_to_dict(row), "补货规则已保存")


# ------------------------------------------------------------------ 预览 / 创建
@router.post("/preview")
def preview(payload: PreviewIn, request: Request, db: Session = Depends(get_db),
            user: User = Depends(require_button_permission("button:replenishment_planner:run_replenishment", MANAGE))):
    try:
        return ok(request, _svc(db, user).preview(
            payload.sku_ids, payload.plan_type, payload.store_id, payload.warehouse_id,
            payload.forecast_task_id, payload.rule_id))
    except ValueError as exc:
        raise _error(exc)


@router.post("/tasks")
def create_task(payload: CreateIn, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_button_permission("button:replenishment_planner:run_replenishment", MANAGE))):
    try:
        data = _svc(db, user).create_task(
            sku_ids=payload.sku_ids, plan_type=payload.plan_type, store_id=payload.store_id,
            warehouse_id=payload.warehouse_id, forecast_task_id=payload.forecast_task_id,
            rule_id=payload.rule_id, idempotency_key=payload.idempotency_key,
            submit=payload.submit)
    except ValueError as exc:
        raise _error(exc)
    return ok(request, data, "补货任务已创建（需人工审批后才可执行）")


@router.get("/tasks")
def list_tasks(request: Request, page: int = 1, page_size: int = 20,
               status: str | None = None, plan_type: str | None = None,
               db: Session = Depends(get_db), user: User = Depends(view_guard())):
    svc = _svc(db, user)
    rows = svc.list_tasks(status=status, plan_type=plan_type, limit=page * page_size)
    items = [{"id": t.id, "task_no": t.task_no, "plan_type": t.plan_type, "status": t.status,
              "demand_source": t.demand_source, "total_qty": t.total_qty,
              "total_amount": t.total_amount, "currency": t.currency,
              "risk_summary": t.risk_summary, "warnings": t.warnings,
              "budget_limit": t.budget_limit, "budget_committed": t.budget_committed,
              "submitted_by": t.submitted_by, "approved_by": t.approved_by,
              "created_at": t.created_at.isoformat() if t.created_at else None}
             for t in rows[(page - 1) * page_size: page * page_size]]
    return paginated(request, items, total=len(rows), page=page, page_size=page_size)


@router.get("/tasks/{task_id}")
def task_detail(task_id: int, request: Request, db: Session = Depends(get_db),
                user: User = Depends(view_guard())):
    try:
        return ok(request, _svc(db, user).task_detail(task_id))
    except ValueError as exc:
        raise _error(exc)


@router.post("/tasks/{task_id}/submit")
def submit(task_id: int, request: Request, db: Session = Depends(get_db),
           user: User = Depends(require_button_permission("button:replenishment_planner:run_replenishment", MANAGE))):
    try:
        return ok(request, _svc(db, user).submit(task_id), "已提交审批")
    except ValueError as exc:
        raise _error(exc)


@router.post("/tasks/{task_id}/decide")
def decide(task_id: int, payload: DecideIn, request: Request, db: Session = Depends(get_db),
           user: User = Depends(require_button_permission("button:replenishment_planner:decide_replenishment", "replenishment:approve"))):
    try:
        data = _svc(db, user).decide(task_id, payload.approve, payload.comment)
    except (ValueError, ReplenishmentPermissionError) as exc:
        raise _error(exc)
    return ok(request, data, "审批完成" if payload.approve else "已驳回")


@router.post("/tasks/{task_id}/transition")
def transition(task_id: int, payload: TransitionIn, request: Request,
               db: Session = Depends(get_db),
               user: User = Depends(require_button_permission("button:replenishment_planner:fulfill_replenishment", "replenishment:fulfill"))):
    try:
        data = _svc(db, user).transition(task_id, payload.target, payload.note,
                                         payload.evidence_url, payload.tracking_no,
                                         payload.carrier)
    except ValueError as exc:
        raise _error(exc)
    return ok(request, data, f"状态已流转到 {payload.target}")


@router.get("/tasks/{task_id}/snapshots")
def snapshots(task_id: int, request: Request, db: Session = Depends(get_db),
              user: User = Depends(view_guard())):
    try:
        rows = _svc(db, user).snapshots(task_id)
    except ValueError as exc:
        raise _error(exc)
    return ok(request, [{"id": s.id, "stage": s.stage, "input_hash": s.input_hash,
                         "rules_version": s.rules_version, "service_level": s.service_level,
                         "data_version": s.data_version, "inputs": s.inputs,
                         "calculation": s.calculation,
                         "created_at": s.created_at.isoformat() if s.created_at else None}
                        for s in rows])


@router.post("/tasks/{task_id}/verify-reproducible")
def verify(task_id: int, request: Request, db: Session = Depends(get_db),
           user: User = Depends(require_button_permission("button:replenishment_planner:run_replenishment", MANAGE))):
    try:
        return ok(request, _svc(db, user).verify_reproducible(task_id))
    except ValueError as exc:
        raise _error(exc)


@router.get("/overview")
def overview(request: Request, db: Session = Depends(get_db),
             user: User = Depends(view_guard())):
    return ok(request, _svc(db, user).overview())
