"""D1 风险事件：提交核实 / 审批 / 驳回 / 撤销 / 多来源 / 版本 / 适用性判定。

挂在 `/api/v1/risk-events`。与 `/env-analysis`（老的事件抽取与变更申请）并存：
老接口继续可用，新接口补齐「事实状态 vs 审批状态」「多来源」「版本与撤销」。

权限分工（提交与审批分离）：
    risk:event:view     查看
    risk:event:submit   提交/补来源/提交核实
    risk:event:approve  审批/驳回/撤销（且不得审批自己提交的事件）
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.deps import require_any_permission, require_permission
from app.infrastructure.database.session import get_db
from app.models.d1d7 import EVENT_APPROVAL_STATES, EVENT_STATES, SOURCE_TIERS
from app.models.env_dynamics import EnvEvent
from app.models.selection_pipeline import SelectionItem
from app.models.user import User
from app.services.env_dynamics_service import event_dict
from app.services.recalc_engine import trigger_cost_recalculation
from app.services.risk_event_service import RiskEventError, RiskEventService
from app.utils.response import ok

router = APIRouter(prefix="/risk-events", tags=["M4-risk-events"])


def _svc(db: Session, user: User) -> RiskEventService:
    return RiskEventService(db, user.org_id, user.id, user.display_name)


# ------------------------------------------------------------------ 入参
class PolicyFieldsIn(BaseModel):
    agency: str | None = None
    title: str | None = None
    source_url: str | None = None
    published_at: str | None = None
    effective_from: str | None = None
    effective_to: str | None = None
    scope_countries: list[str] | None = None
    scope_regions: list[str] | None = None
    scope_categories: list[str] | None = None
    hs_code: str | None = None
    origin_country: str | None = None
    dest_country: str | None = None
    policy_content: str | None = None
    tax_rate: float | None = Field(None, ge=0, le=1)
    exemptions: str | None = None
    scope_note: str | None = None


class SubmitIn(BaseModel):
    policy_fields: PolicyFieldsIn | None = None
    source_conflict: bool = Field(False, description="是否已知与其他官方来源冲突")
    item_matched: bool | None = Field(None, description="是否能对应到具体商品")
    note: str | None = None


class SourceIn(BaseModel):
    source_id: int | None = None
    url: str | None = None
    quote: str | None = None
    role: str = Field("CORROBORATING", pattern="^(PRIMARY|CORROBORATING)$")
    independent: bool = Field(True, description="是否独立来源（转载/同集团填 false）")
    published_at: str | None = None


class DecisionIn(BaseModel):
    reason: str = Field(..., min_length=2, description="审批/驳回/撤销理由，必填")
    reject_claim: bool = Field(False, description="驳回时是否连事实状态一起否掉")
    auto_recalc: bool = Field(True, description="审批通过后是否自动触发成本重算")


class ApplicabilityIn(BaseModel):
    item_id: int


# ------------------------------------------------------------------ 查询
@router.get("/{event_id}")
def event_detail(request: Request, event_id: int, db: Session = Depends(get_db),
                 user: User = Depends(require_permission("risk:event:view"))):
    svc = _svc(db, user)
    try:
        ev = svc._get(event_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return ok(request, {
        "event": event_dict(ev),
        "sources": [{"id": s.id, "source_id": s.source_id, "role": s.role,
                     "source_tier": s.source_tier, "independent": s.independent,
                     "url": s.url, "quote": s.quote,
                     "fetched_at": s.fetched_at.isoformat() if s.fetched_at else None}
                    for s in svc.sources_of(event_id)],
        "approvals": [{"id": a.id, "action": a.action, "from_state": a.from_state,
                       "to_state": a.to_state, "from_approval_status": a.from_approval_status,
                       "to_approval_status": a.to_approval_status,
                       "actor_id": a.actor_id, "actor_role": a.actor_role,
                       "submitted_by": a.submitted_by,
                       "is_self_approval": a.is_self_approval,
                       "reason": a.reason,
                       "decided_at": a.decided_at.isoformat() if a.decided_at else None}
                      for a in svc.approvals_of(event_id)],
        "versions": [{"version": v.version, "change_reason": v.change_reason,
                      "created_at": v.created_at.isoformat() if v.created_at else None}
                     for v in svc.versions_of(event_id)],
        "dicts": {"states": EVENT_STATES, "approval_states": EVENT_APPROVAL_STATES,
                  "source_tiers": SOURCE_TIERS},
    })


@router.get("")
def list_events(request: Request, event_state: str | None = Query(None),
                approval_status: str | None = Query(None),
                source_tier: str | None = Query(None),
                page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100),
                db: Session = Depends(get_db),
                user: User = Depends(require_permission("risk:event:view"))):
    q = db.query(EnvEvent).filter(EnvEvent.org_id == user.org_id)
    if event_state:
        q = q.filter(EnvEvent.event_state == event_state)
    if approval_status:
        q = q.filter(EnvEvent.event_approval_status == approval_status)
    if source_tier:
        q = q.filter(EnvEvent.source_tier == source_tier)
    total = q.count()
    rows = q.order_by(EnvEvent.id.desc()).offset((page - 1) * size).limit(size).all()
    return ok(request, {"items": [event_dict(e) for e in rows], "total": total,
                        "page": page, "size": size})


# ------------------------------------------------------------------ 提交与核实
@router.post("/{event_id}/submit")
def submit_event(request: Request, event_id: int, payload: SubmitIn,
                 db: Session = Depends(get_db),
                 user: User = Depends(require_permission("risk:event:submit"))):
    svc = _svc(db, user)
    fields = payload.policy_fields.model_dump() if payload.policy_fields else None
    if fields:
        fields = {k: v for k, v in fields.items() if v not in (None, [], "")}
    try:
        out = svc.submit(event_id, policy_fields=fields,
                         source_conflict=payload.source_conflict,
                         item_matched=payload.item_matched,
                         versions_note=payload.note or "")
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except RiskEventError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return ok(request, {"event": event_dict(out["event"]), "tier": out["tier"],
                        "credibility": out["credibility"], "state": out["state"],
                        "gaps": out["gaps"], "authenticity": out["authenticity"],
                        "approval_status": out["approval_status"], "note": out["note"]})


@router.post("/{event_id}/sources")
def add_event_source(request: Request, event_id: int, payload: SourceIn,
                     db: Session = Depends(get_db),
                     user: User = Depends(require_permission("risk:event:submit"))):
    svc = _svc(db, user)
    try:
        row = svc.add_source(event_id, source_id=payload.source_id, url=payload.url,
                             quote=payload.quote, role=payload.role,
                             independent=payload.independent)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    ev = db.get(EnvEvent, event_id)
    return ok(request, {
        "source": {"id": row.id, "role": row.role, "source_tier": row.source_tier,
                   "independent": row.independent, "url": row.url},
        "cross_verified": ev.cross_verified, "second_source_ok": ev.second_source_ok,
        "credibility": ev.credibility,
        "note": "只有独立来源 ≥2 才算交叉验证通过；转载/同集团请设 independent=false",
    })


@router.get("/{event_id}/credibility")
def event_credibility(request: Request, event_id: int, db: Session = Depends(get_db),
                      user: User = Depends(require_permission("risk:event:view"))):
    svc = _svc(db, user)
    try:
        res = svc.evaluate_against_config(event_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    ev = db.get(EnvEvent, event_id)
    return ok(request, {**res, "event_id": event_id,
                        "credibility_breakdown": ev.credibility_breakdown,
                        "verification_gaps": ev.verification_gaps,
                        "event_state": ev.event_state,
                        "event_approval_status": ev.event_approval_status})


@router.post("/{event_id}/applicability")
def check_applicability(request: Request, event_id: int, payload: ApplicabilityIn,
                        db: Session = Depends(get_db),
                        user: User = Depends(require_permission("risk:event:view"))):
    svc = _svc(db, user)
    item = db.get(SelectionItem, payload.item_id)
    if item is None or item.org_id != user.org_id:
        raise HTTPException(status_code=404, detail="商品不存在")
    try:
        return ok(request, svc.check_applicability(event_id, item))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


# ------------------------------------------------------------------ 审批
@router.post("/{event_id}/approve")
def approve_event(request: Request, event_id: int, payload: DecisionIn,
                  db: Session = Depends(get_db),
                  user: User = Depends(require_permission("risk:event:approve"))):
    svc = _svc(db, user)
    try:
        out = svc.approve(event_id, reason=payload.reason, actor_id=user.id,
                          actor_role="RISK_OWNER")
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except RiskEventError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    recalc = None
    if payload.auto_recalc:
        try:
            recalc = trigger_cost_recalculation(
                db, user.org_id, "RISK_EVENT_APPROVED", event_id,
                calculation_mode="ACTUAL", reason=f"事件 #{event_id} 审批通过后重算",
                run_async=True, user_id=user.id, user_name=user.display_name)
        except Exception as exc:      # 重算失败不能把审批回滚掉
            recalc = {"error": str(exc)}
    return ok(request, {
        "event": event_dict(out["event"]),
        "approval_status": out["approval_status"],
        "recalc": ({"task_id": recalc["task"].id, "mode": recalc.get("mode"),
                    "idempotency_hit": recalc.get("idempotency_hit")}
                   if isinstance(recalc, dict) and recalc.get("task") else recalc),
        "note": "ACTUAL + APPROVED 才参与正式成本；审批与事实成立是两件事",
    }, message="审批通过")


@router.post("/{event_id}/reject")
def reject_event(request: Request, event_id: int, payload: DecisionIn,
                 db: Session = Depends(get_db),
                 user: User = Depends(require_permission("risk:event:approve"))):
    svc = _svc(db, user)
    try:
        out = svc.reject(event_id, reason=payload.reason, actor_id=user.id,
                         actor_role="RISK_OWNER", reject_claim=payload.reject_claim)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except RiskEventError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return ok(request, {"event": event_dict(out["event"]),
                        "approval_status": out["approval_status"]}, message="已驳回")


@router.post("/{event_id}/revoke")
def revoke_event(request: Request, event_id: int, payload: DecisionIn,
                 db: Session = Depends(get_db),
                 user: User = Depends(require_any_permission(
                     ["risk:event:approve", "risk:credibility:manage"]))):
    svc = _svc(db, user)
    try:
        out = svc.revoke(event_id, reason=payload.reason, actor_id=user.id,
                         actor_role="RISK_OWNER")
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except RiskEventError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return ok(request, {"event": event_dict(out["event"]),
                        "event_state": out["event_state"],
                        "approval_status": out["approval_status"],
                        "follow_up": out["follow_up"]}, message="已撤销审批")


@router.post("/sweep-expired")
def sweep_expired(request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_permission("risk:credibility:manage"))):
    svc = _svc(db, user)
    ids = svc.sweep_expired()
    return ok(request, {"expired_event_ids": ids, "count": len(ids)},
              message="已把过期事件置 EXPIRED")
