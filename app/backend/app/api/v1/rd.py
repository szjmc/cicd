"""D6 研发一次性成本摊销 —— API。

端点（12 个，10 条路径）：

    POST /api/v1/rd/projects                     立项（可空关联选品条目）
    GET  /api/v1/rd/projects                     项目列表（按状态筛选）
    GET  /api/v1/rd/projects/{id}                项目详情（含成本项与摊销汇总 8 项）
    POST /api/v1/rd/projects/{id}/update         改预计月销/首批量/关联商品
    POST /api/v1/rd/projects/{id}/terminate      停售/终止（未摊余额冻结）
    GET  /api/v1/rd/cost-types                   9 类一次性成本字典
    POST /api/v1/rd/projects/{id}/cost-items     录入一次性成本
    GET  /api/v1/rd/projects/{id}/cost-items     成本项列表
    POST /api/v1/rd/cost-items/{id}/void         作废成本项（需原因）
    POST /api/v1/rd/projects/{id}/amortize       计算本期摊销（幂等，不重复摊销）
    GET  /api/v1/rd/projects/{id}/amortization   摊销记录
    GET  /api/v1/rd/unit-cost?item_id=           某商品当前单件摊销（供成本口径核对）

写操作需要 `finance:rd:manage`；只读需要 `cost:snapshot:view` / `product:view`。
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.deps import require_any_permission, require_button_permission, require_permission
from app.infrastructure.database.session import get_db
from app.models.user import User
from app.services.rd_service import (AMORTIZATION_MODES, MODE_LABELS, RD_COST_TYPES,
                                     RD_COST_TYPE_LABELS, RdService, cost_item_dict,
                                     project_dict, record_dict)
from app.utils.response import ok

router = APIRouter(prefix="/rd", tags=["D6-rd-amortization"])

VIEW_PERMS = ["cost:snapshot:view", "product:view", "finance:rd:manage"]
WRITE_PERM = "finance:rd:manage"


class ProjectIn(BaseModel):
    project_code: str = Field(..., min_length=1, max_length=60)
    name: str = Field(..., min_length=1, max_length=300)
    business_line: str = "RND"
    product_ref: str | None = None
    linked_item_id: int | None = None
    linked_product_id: int | None = None
    status: str = "ACTIVE"
    target_launch_at: date | None = None
    expected_monthly_sales: int | None = Field(None, ge=0)
    planned_first_batch_qty: int | None = Field(None, ge=0)
    amortization_mode: str | None = Field(None, description="FIRST_BATCH / LIFECYCLE")
    currency: str = "CNY"
    note: str | None = None


class ProjectUpdateIn(BaseModel):
    name: str | None = None
    product_ref: str | None = None
    linked_item_id: int | None = None
    expected_monthly_sales: int | None = Field(None, ge=0)
    planned_first_batch_qty: int | None = Field(None, ge=0)
    status: str | None = None
    note: str | None = None


class TerminateIn(BaseModel):
    reason: str = Field(..., min_length=2)


class CostItemIn(BaseModel):
    cost_type: str = Field(..., description=" | ".join(RD_COST_TYPES))
    name: str | None = None
    amount: float = Field(..., gt=0, description="金额；未知时先不录，不要填 0")
    currency: str | None = None
    incurred_at: date | None = None
    payment_status: str = "UNPAID"
    amortizable: bool = True
    amortization_mode: str | None = Field(None, description="FIRST_BATCH / LIFECYCLE")
    amortization_months: int | None = Field(None, gt=0)
    first_batch_qty: int | None = Field(None, gt=0)
    supplier_name: str | None = None
    invoice_url: str | None = None
    note: str | None = None


class VoidIn(BaseModel):
    reason: str = Field(..., min_length=2)


class AmortizeIn(BaseModel):
    period: str | None = Field(None, description="期次：LIFECYCLE 用 YYYY-MM，FIRST_BATCH 用 BATCH-1")
    as_of: date | None = None


def _svc(db: Session, user: User) -> RdService:
    return RdService(db, user.org_id, user.id, user.display_name)


@router.get("/cost-types")
def cost_types(request: Request,
               user: User = Depends(require_any_permission(VIEW_PERMS))):
    return ok(request, {
        "items": [{"code": c, "label": RD_COST_TYPE_LABELS[c]} for c in RD_COST_TYPES],
        "modes": [{"code": m, "label": MODE_LABELS[m]} for m in AMORTIZATION_MODES],
        "note": "9 类一次性成本；摊销方式 FIRST_BATCH（总额÷首批量）/ LIFECYCLE（总额÷月数÷月销）",
    })


# ------------------------------------------------------------------ 项目
@router.post("/projects")
def create_project(request: Request, payload: ProjectIn, db: Session = Depends(get_db),
                   user: User = Depends(require_button_permission("button:cost_control_rd:manage_rd", WRITE_PERM))):
    try:
        proj = _svc(db, user).create_project(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return ok(request, project_dict(proj), message=f"研发项目 {proj.project_code} 已立项")


@router.get("/projects")
def list_projects(request: Request, status: str | None = None,
                  limit: int = Query(50, ge=1, le=200),
                  db: Session = Depends(get_db),
                  user: User = Depends(require_any_permission(VIEW_PERMS))):
    rows = _svc(db, user).projects(status=status, limit=limit)
    return ok(request, {"items": [project_dict(r) for r in rows], "count": len(rows)})


@router.get("/projects/{project_id}")
def project_detail(request: Request, project_id: int, db: Session = Depends(get_db),
                   user: User = Depends(require_any_permission(VIEW_PERMS))):
    svc = _svc(db, user)
    try:
        proj = svc.project(project_id)
        items = svc.cost_items(project_id)
        summary = svc.summary(project_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return ok(request, {**project_dict(proj), "cost_items": [cost_item_dict(c) for c in items],
                        "amortization": summary})


@router.post("/projects/{project_id}/update")
def update_project(request: Request, project_id: int, payload: ProjectUpdateIn,
                   db: Session = Depends(get_db),
                   user: User = Depends(require_button_permission("button:cost_control_rd:manage_rd", WRITE_PERM))):
    try:
        proj = _svc(db, user).update_project(project_id,
                                             {k: v for k, v in payload.model_dump().items()
                                              if v is not None})
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return ok(request, project_dict(proj), message="已更新（销量/首批量变更只影响本期及以后摊销）")


@router.post("/projects/{project_id}/terminate")
def terminate_project(request: Request, project_id: int, payload: TerminateIn,
                      db: Session = Depends(get_db),
                      user: User = Depends(require_button_permission("button:cost_control_rd:manage_rd", WRITE_PERM))):
    try:
        proj = _svc(db, user).terminate(project_id, reason=payload.reason)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return ok(request, project_dict(proj),
              message="项目已终止：不再新增摊销，未摊余额冻结（不写 0、不丢弃）")


# ------------------------------------------------------------------ 成本项
@router.post("/projects/{project_id}/cost-items")
def add_cost_item(request: Request, project_id: int, payload: CostItemIn,
                  db: Session = Depends(get_db),
                  user: User = Depends(require_button_permission("button:cost_control_rd:manage_rd", WRITE_PERM))):
    try:
        row = _svc(db, user).add_cost_item(project_id, payload.model_dump())
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return ok(request, cost_item_dict(row), message="一次性成本已录入")


@router.get("/projects/{project_id}/cost-items")
def list_cost_items(request: Request, project_id: int, db: Session = Depends(get_db),
                    user: User = Depends(require_any_permission(VIEW_PERMS))):
    try:
        rows = _svc(db, user).cost_items(project_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return ok(request, {"items": [cost_item_dict(c) for c in rows], "count": len(rows)})


@router.post("/cost-items/{cost_item_id}/void")
def void_cost_item(request: Request, cost_item_id: int, payload: VoidIn,
                   db: Session = Depends(get_db),
                   user: User = Depends(require_button_permission("button:cost_control_rd:manage_rd", WRITE_PERM))):
    try:
        row = _svc(db, user).void_cost_item(cost_item_id, reason=payload.reason)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return ok(request, cost_item_dict(row), message="已作废，不再参与摊销（历史摊销记录保留）")


# ------------------------------------------------------------------ 摊销
@router.post("/projects/{project_id}/amortize")
def amortize(request: Request, project_id: int, payload: AmortizeIn | None = None,
             db: Session = Depends(get_db),
             user: User = Depends(require_button_permission("button:cost_control_rd:manage_rd", WRITE_PERM))):
    body = payload.model_dump() if payload else {}
    try:
        out = _svc(db, user).amortize(project_id, period=body.get("period"),
                                      as_of=body.get("as_of"))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return ok(request, {**{k: v for k, v in out.items() if k != "items"},
                        "items": [record_dict(r) for r in out["items"]]},
              message=(f"期次 {out['period']}：本期摊销 {out['amortized_this_period']}，"
                       f"未摊余额 {out['remaining_unamortized']}，缺项 {len(out['skipped'])} 条"))


@router.get("/projects/{project_id}/amortization")
def amortization_records(request: Request, project_id: int,
                         limit: int = Query(100, ge=1, le=500),
                         db: Session = Depends(get_db),
                         user: User = Depends(require_any_permission(VIEW_PERMS))):
    svc = _svc(db, user)
    try:
        svc.project(project_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    rows = svc.records(project_id=project_id, limit=limit)
    return ok(request, {"items": [record_dict(r) for r in rows], "count": len(rows),
                        "summary": svc.summary(project_id)})


@router.get("/unit-cost")
def unit_cost(request: Request, item_id: int = Query(..., description="选品条目 ID"),
              db: Session = Depends(get_db),
              user: User = Depends(require_any_permission(VIEW_PERMS))):
    return ok(request, _svc(db, user).unit_cost_for_item(item_id))
