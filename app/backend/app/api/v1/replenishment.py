"""M6 智能补货 Agent API。"""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.agents.replenishment.service import ReplenishmentService
from app.core.deps import require_button_permission, require_permission
from app.infrastructure.database.session import get_db
from app.models.replenishment import ReplenishmentCostCard, ReplenishmentEvent
from app.models.user import User
from app.utils.response import model_to_dict, ok

router = APIRouter(prefix="/replenishment", tags=["M6-replenishment"])


class PreviewIn(BaseModel):
    sku_id: int
    plan_type: str = "SMART"
    store_id: int | None = None
    forecast_run_id: int | None = None
    safety_days: int = 7


class SubmitIn(PreviewIn):
    idempotency_key: str | None = None


class ApproveIn(BaseModel):
    approve: bool
    reason: str = ""


class TransitionIn(BaseModel):
    target: str
    note: str = ""
    evidence_url: str | None = None


class InspectIn(BaseModel):
    passed_qty: int = 0
    failed_qty: int = 0
    evidence_url: str | None = None
    note: str | None = None


class ShipIn(BaseModel):
    tracking_no: str | None = None
    carrier: str | None = None
    evidence_url: str | None = None


class CostCardIn(BaseModel):
    sku_id: int
    supplier_name: str | None = None
    unit_cost: float | None = None
    currency: str = "CNY"
    lead_time_days: int = 30
    moq: int = 1
    logistics_cost_per_unit: float = 0.0
    # 运输方式：一条成本卡 = 一种路线。留空表示「路线未指定」，
    # 路线对比时该卡不会参与择优（不会用参考提前期冒充真实成本）。
    transport_mode: str | None = None
    # 数据来源：MOCK=演示数据，IMPORT=人工录入，ERP/PORTAL=外部系统。
    data_source: str = "IMPORT"


@router.get("/overview")
def overview(request: Request, db: Session = Depends(get_db),
             user: User = Depends(require_permission("replenishment:manage"))):
    return ok(request, ReplenishmentService(db, user.org_id, user.id).overview())


@router.post("/preview")
def preview(payload: PreviewIn, request: Request, db: Session = Depends(get_db),
            user: User = Depends(require_button_permission("button:replenishment:run_replenishment", "replenishment:manage"))):
    svc = ReplenishmentService(db, user.org_id, user.id)
    try:
        return ok(request, svc.preview(payload.sku_id, payload.plan_type, payload.store_id,
                                       payload.forecast_run_id, payload.safety_days))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class RouteCompareIn(BaseModel):
    sku_id: int
    qty: int | None = None
    store_id: int | None = None
    forecast_run_id: int | None = None
    safety_days: int = 7


@router.post("/route-comparison")
def route_comparison(payload: RouteCompareIn, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_button_permission("button:replenishment:run_replenishment", "replenishment:manage"))):
    """多运输路线方案对比（海运/空运/铁路/卡航/公路）：成本、时效与缺货风险。"""
    svc = ReplenishmentService(db, user.org_id, user.id)
    try:
        return ok(request, svc.route_options(payload.sku_id, payload.qty, payload.store_id,
                                              payload.forecast_run_id, payload.safety_days))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/plans")
def submit(payload: SubmitIn, request: Request, db: Session = Depends(get_db),
           user: User = Depends(require_button_permission("button:replenishment:run_replenishment", "replenishment:manage"))):
    svc = ReplenishmentService(db, user.org_id, user.id)
    try:
        return ok(request, svc.submit(payload.model_dump()), "补货计划已提交，等待审批")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/plans")
def plans(request: Request, status: str | None = None, db: Session = Depends(get_db),
          user: User = Depends(require_permission("replenishment:manage"))):
    svc = ReplenishmentService(db, user.org_id, user.id)
    return ok(request, [model_to_dict(p) for p in svc.list_plans(status)])


@router.get("/plans/{plan_id}")
def plan_detail(plan_id: int, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_permission("replenishment:manage"))):
    svc = ReplenishmentService(db, user.org_id, user.id)
    p = svc.get(plan_id)
    if not p:
        raise HTTPException(status_code=404, detail="补货计划不存在")
    events = db.query(ReplenishmentEvent).filter(ReplenishmentEvent.plan_id == p.id).order_by(
        ReplenishmentEvent.id).all()
    return ok(request, {"plan": model_to_dict(p), "events": [model_to_dict(e) for e in events]})


@router.post("/plans/{plan_id}/approve")
def approve(plan_id: int, payload: ApproveIn, request: Request, db: Session = Depends(get_db),
            user: User = Depends(require_button_permission("button:replenishment_approval:decide_replenishment", "replenishment:approve"))):
    svc = ReplenishmentService(db, user.org_id, user.id)
    try:
        return ok(request, svc.approve(plan_id, payload.approve, payload.reason), "审批已记录")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/plans/{plan_id}/transition")
def transition(plan_id: int, payload: TransitionIn, request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_button_permission("button:replenishment:fulfill_replenishment", "replenishment:fulfill"))):
    svc = ReplenishmentService(db, user.org_id, user.id)
    try:
        return ok(request, svc.transition(plan_id, payload.target, payload.note, payload.evidence_url))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/plans/{plan_id}/inspections")
def inspection(plan_id: int, payload: InspectIn, request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_button_permission("button:replenishment:fulfill_replenishment", "replenishment:fulfill"))):
    svc = ReplenishmentService(db, user.org_id, user.id)
    try:
        return ok(request, svc.record_inspection(plan_id, payload.model_dump()), "验收已记录")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/plans/{plan_id}/shipments")
def shipment(plan_id: int, payload: ShipIn, request: Request, db: Session = Depends(get_db),
             user: User = Depends(require_button_permission("button:replenishment:fulfill_replenishment", "replenishment:fulfill"))):
    svc = ReplenishmentService(db, user.org_id, user.id)
    try:
        return ok(request, svc.record_shipment(plan_id, payload.model_dump()), "发货已记录")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/plans/{plan_id}/ai-note")
def ai_note(plan_id: int, request: Request, db: Session = Depends(get_db),
            user: User = Depends(require_button_permission("button:replenishment:use_replenishment_agent", "agent:replenishment"))):
    svc = ReplenishmentService(db, user.org_id, user.id)
    try:
        return ok(request, svc.generate_ai_note(plan_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/purchase-orders")
def purchase_orders(request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_permission("replenishment:fulfill"))):
    svc = ReplenishmentService(db, user.org_id, user.id)
    return ok(request, [model_to_dict(p) for p in svc.list_purchase_orders()])


@router.get("/shipments")
def shipments(request: Request, db: Session = Depends(get_db),
              user: User = Depends(require_permission("replenishment:fulfill"))):
    svc = ReplenishmentService(db, user.org_id, user.id)
    return ok(request, [model_to_dict(s) for s in svc.list_shipments()])


@router.get("/cost-cards")
def cost_cards(request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_permission("replenishment:manage"))):
    rows = db.query(ReplenishmentCostCard).filter(
        ReplenishmentCostCard.org_id == user.org_id).order_by(ReplenishmentCostCard.id).all()
    return ok(request, [model_to_dict(r) for r in rows])


@router.post("/cost-cards")
def create_cost_card(payload: CostCardIn, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_button_permission("button:replenishment:manage_replenishment_costs", "replenishment:manage"))):
    from app.algorithms.replenishment.routes import TRANSPORT_MODES
    mode = (payload.transport_mode or "").upper() or None
    if mode and mode not in TRANSPORT_MODES:
        raise HTTPException(status_code=400,
                            detail=f"transport_mode 必须是 {'/'.join(TRANSPORT_MODES)}")
    data = payload.model_dump()
    data["transport_mode"] = mode
    data["data_source"] = (payload.data_source or "IMPORT").upper()
    c = ReplenishmentCostCard(org_id=user.org_id, created_by=user.id, **data)
    db.add(c)
    db.commit()
    db.refresh(c)
    return ok(request, model_to_dict(c), "采购成本卡已创建")
