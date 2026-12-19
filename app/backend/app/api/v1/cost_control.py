"""D3 可信度配置 + 统一成本重算 API。

挂在 `/api/v1/cost-control`，与 `/env-analysis`（事件、参数、变更申请）互补：

- `/credibility-rules*`  阈值配置中心（改一次 = 新版本 + 原因 + 审计）
- `/recalc/*`            统一重算入口、任务列表、暂停/取消/恢复/重跑、快照查询

所有写接口都要权限；审批类动作与提交类动作分属不同权限码。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.deps import (require_any_button_api_permission, require_button_permission,
                           require_permission)
from app.infrastructure.database.session import get_db
from app.models.d1d7 import (CredibilityRule, ProductCostSnapshot, ProductProfitSnapshot,
                             RECALC_EVENT_TYPES)
from app.models.env_dynamics import EnvEvent
from app.models.user import User
from app.services import credibility_service as cred
from app.services.recalc_engine import RecalcEngine, trigger_cost_recalculation
from app.utils.response import ok

router = APIRouter(prefix="/cost-control", tags=["M4-cost-control"])


# ------------------------------------------------------------------ 序列化
def _rule_dict(r: CredibilityRule) -> dict:
    return {
        "id": r.id, "scope": r.scope, "scope_key": r.scope_key,
        "gate": float(r.gate) if r.gate is not None else None,
        "notice_level": float(r.notice_level) if r.notice_level is not None else None,
        "second_source_required": bool(r.second_source_required),
        "approval_required": True,      # 恒定：可信度不能替代审批
        "version": r.version, "status": r.status, "reason": r.reason,
        "effective_from": r.effective_from.isoformat() if r.effective_from else None,
        "changed_by": r.changed_by, "created_at": r.created_at.isoformat() if r.created_at else None,
        "superseded_by": r.superseded_by,
    }


def _cost_dict(s: ProductCostSnapshot) -> dict:
    def f(v):
        return float(v) if v is not None else None
    return {
        "id": s.id, "item_id": s.item_id, "asin": s.asin, "mode": s.mode,
        "currency": s.currency,
        "purchase_cost": f(s.purchase_cost), "first_leg_cost": f(s.first_leg_cost),
        "last_leg_cost": f(s.last_leg_cost), "fulfillment_cost": f(s.fulfillment_cost),
        "storage_cost": f(s.storage_cost), "customs_duty": f(s.customs_duty),
        "clearance_fee": f(s.clearance_fee), "other_cost": f(s.other_cost),
        "amortized_rd_cost": f(s.amortized_rd_cost), "total_cost": f(s.total_cost),
        "breakdown": s.breakdown, "param_versions": s.param_versions,
        "duty_calc_id": s.duty_calc_id, "trigger_type": s.trigger_type,
        "trigger_id": s.trigger_id, "recalc_task_id": s.recalc_task_id,
        "model_version": s.model_version, "is_current": s.is_current,
        "snapshot_at": s.snapshot_at.isoformat() if s.snapshot_at else None,
    }


def _profit_dict(s: ProductProfitSnapshot) -> dict:
    def f(v):
        return float(v) if v is not None else None
    return {
        "id": s.id, "item_id": s.item_id, "asin": s.asin, "mode": s.mode,
        "scenario": s.scenario, "currency": s.currency,
        "price": f(s.price), "unit_cost": f(s.unit_cost), "total_cost": f(s.total_cost),
        "gross_profit": f(s.gross_profit), "net_profit": f(s.net_profit),
        "net_margin": f(s.net_margin), "break_even_price": f(s.break_even_price),
        "risk_level": s.risk_level, "recommendation": s.recommendation,
        "cost_snapshot_id": s.cost_snapshot_id, "trigger_type": s.trigger_type,
        "recalc_task_id": s.recalc_task_id, "model_version": s.model_version,
        "is_current": s.is_current,
        "snapshot_at": s.snapshot_at.isoformat() if s.snapshot_at else None,
    }


def _task_dict(t) -> dict:
    return {
        "id": t.id, "event_type": t.event_type, "event_key": t.event_key,
        "mode": t.mode, "status": t.status, "trigger_type": t.trigger_type,
        "trigger_event_id": t.trigger_event_id, "async_task_id": t.async_task_id,
        "reason": t.reason, "scope": t.scope, "param_versions": t.param_versions,
        "affected_item_count": t.affected_item_count,
        "below_threshold_count": t.below_threshold_count,
        "affected_product_ids": t.affected_product_ids,
        "attempts": t.attempts, "idempotency_hit": t.idempotency_hit,
        "items": t.items,
        "started_at": t.started_at.isoformat() if t.started_at else None,
        "finished_at": t.finished_at.isoformat() if t.finished_at else None,
        "paused_at": t.paused_at.isoformat() if t.paused_at else None,
    }


# ------------------------------------------------------------------ 入参
class RuleIn(BaseModel):
    scope: str = Field("GLOBAL", description="GLOBAL | EVENT_TYPE | SOURCE_TIER")
    scope_key: str | None = Field(None, description="EVENT_TYPE 用事件类别，SOURCE_TIER 用 S1~S5")
    gate: float = Field(..., gt=0, le=1, description="阈值 (0,1]，如 tariff_policy 0.85")
    notice_level: float | None = Field(None, gt=0, le=1)
    second_source_required: bool | None = None
    reason: str = Field(..., min_length=2, description="修改原因（审计留痕，必填）")
    effective_from: str | None = Field(None, description="ISO 时间，留空=立即生效")


class EvaluateIn(BaseModel):
    event_id: int
    # 可选：用假设的可信度试算，不落库
    credibility: float | None = Field(None, ge=0, le=1)
    source_tier: str | None = None


class RecalcTriggerIn(BaseModel):
    event_type: str = Field(..., description=" / ".join(RECALC_EVENT_TYPES))
    event_id: int = Field(..., description="事件 id；SUPPLIER_PRICE_CHANGED 时为报价审核/变更申请 id")
    affected_product_ids: list[int] | None = Field(None, description="留空=按事件范围匹配")
    calculation_mode: str = Field("ACTUAL", pattern="^(ACTUAL|FORECAST)$")
    reason: str | None = None
    force: bool = Field(False, description="同一事件已算过时是否强制重跑（复用同一任务行）")
    run_async: bool = Field(True, description="false 时同步执行并直接返回结果（调试/测试用）")


class TaskActionIn(BaseModel):
    note: str | None = None


# ------------------------------------------------------------------ D3 配置
@router.get("/credibility-rules")
def list_credibility_rules(request: Request, include_superseded: bool = Query(False),
                           db: Session = Depends(get_db),
                           user: User = Depends(require_permission("risk:event:view"))):
    rows = cred.list_rules(db, user.org_id, include_superseded)
    return ok(request, {
        "items": [_rule_dict(r) for r in rows],
        "effective": {k: cred.gate_for(db, user.org_id, k)
                      for k in ("TARIFF", "LOGISTICS_RATE", "RAW_MATERIAL", "FX",
                                "SUPPLIER_PRICE", "PLATFORM_FEE")},
        "note": "阈值来自 credibility_rules 表；修改即刻生效但不回溯历史事件评分与历史审批",
    })


@router.post("/credibility-rules")
def create_credibility_rule(request: Request, payload: RuleIn, db: Session = Depends(get_db),
                            user: User = Depends(require_button_permission("button:cost_control_credibility:manage_credibility", "risk:credibility:manage"))):
    from datetime import datetime
    eff = None
    if payload.effective_from:
        try:
            eff = datetime.fromisoformat(payload.effective_from.replace("Z", "+00:00"))
        except ValueError:
            raise HTTPException(status_code=422, detail="effective_from 不是合法 ISO 时间")
    try:
        rule = cred.upsert_rule(
            db, user.org_id, payload.scope, payload.scope_key, payload.gate,
            reason=payload.reason, user_id=user.id,
            second_source_required=payload.second_source_required,
            notice_level=payload.notice_level, effective_from=eff)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return ok(request, _rule_dict(rule), message=f"已写入 v{rule.version}，旧版本置为 SUPERSEDED")


@router.get("/credibility-rules/history")
def credibility_history(request: Request, scope: str = Query("GLOBAL"),
                        scope_key: str | None = Query(None),
                        db: Session = Depends(get_db),
                        user: User = Depends(require_permission("risk:event:view"))):
    rows = cred.history(db, user.org_id, scope, scope_key)
    return ok(request, {"items": [_rule_dict(r) for r in rows], "count": len(rows)})


@router.post("/credibility/evaluate")
def evaluate_event(request: Request, payload: EvaluateIn, db: Session = Depends(get_db),
                   user: User = Depends(require_button_permission("button:cost_control_credibility:view_risk_events", "risk:event:view"))):
    ev = db.get(EnvEvent, payload.event_id)
    if ev is None or ev.org_id != user.org_id:
        raise HTTPException(status_code=404, detail="事件不存在")
    if payload.credibility is not None:
        ev.credibility = payload.credibility          # 仅内存试算，不 commit
    if payload.source_tier:
        ev.source_tier = payload.source_tier
    res = cred.evaluate(db, user.org_id, ev)
    db.rollback()                                     # 试算绝不落库
    return ok(request, {**res, "event_id": payload.event_id})


# ------------------------------------------------------------------ 统一重算
@router.post("/recalc/trigger")
def recalc_trigger(request: Request, payload: RecalcTriggerIn, db: Session = Depends(get_db),
                   user: User = Depends(require_any_button_api_permission([
                       ("button:cost_control_recalc:manage_recalc", "cost:recalc:manage"),
                       ("button:cost_control_fx:manage_fx", "finance:fx:manage"),
                       ("button:cost_control_duty:manage_duty", "customs:duty:manage"),
                   ]))):
    try:
        out = trigger_cost_recalculation(
            db, user.org_id, payload.event_type, payload.event_id,
            affected_product_ids=payload.affected_product_ids,
            calculation_mode=payload.calculation_mode,
            reason=payload.reason, force=payload.force,
            run_async=payload.run_async, user_id=user.id, user_name=user.display_name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return ok(request, {
        "task": _task_dict(out["task"]),
        "idempotency_hit": out.get("idempotency_hit", False),
        "mode": out.get("mode"),
        "downgrade_note": out.get("downgrade_note"),
        "dedupe_reason": out.get("dedupe_reason"),
        "async_task_id": out.get("async_task_id"),
    }, message="已提交重算；同一事件不会重复建任务")


@router.get("/recalc/tasks")
def list_recalc_tasks(request: Request, event_type: str | None = Query(None),
                      status: str | None = Query(None), mode: str | None = Query(None),
                      page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100),
                      db: Session = Depends(get_db),
                      user: User = Depends(require_permission("cost:snapshot:view"))):
    eng = RecalcEngine(db, user.org_id, user.id, user.display_name)
    rows, total = eng.list_tasks(event_type=event_type, status=status, mode=mode,
                                 limit=size, offset=(page - 1) * size)
    return ok(request, {"items": [_task_dict(t) for t in rows], "total": total,
                        "page": page, "size": size})


@router.get("/recalc/tasks/{task_id}")
def get_recalc_task(request: Request, task_id: int, db: Session = Depends(get_db),
                    user: User = Depends(require_permission("cost:snapshot:view"))):
    eng = RecalcEngine(db, user.org_id, user.id, user.display_name)
    try:
        t = eng.get_task(task_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return ok(request, _task_dict(t))


@router.post("/recalc/tasks/{task_id}/{action}")
def recalc_task_action(request: Request, task_id: int, action: str,
                       payload: TaskActionIn | None = None,
                       db: Session = Depends(get_db),
                       user: User = Depends(require_button_permission("button:cost_control_recalc:manage_recalc", "cost:recalc:manage"))):
    eng = RecalcEngine(db, user.org_id, user.id, user.display_name)
    note = (payload.note if payload else None)
    try:
        if action == "pause":
            t = eng.pause(task_id, note)
        elif action == "cancel":
            t = eng.cancel(task_id, note)
        elif action == "resume":
            t = eng.resume(task_id, note)
        elif action == "retry":
            t = eng.retry(task_id, note)
        else:
            raise HTTPException(status_code=404, detail=f"不支持的动作 {action}")
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return ok(request, _task_dict(t), message=f"已执行 {action}")


@router.get("/snapshots/{item_id}")
def item_snapshots(request: Request, item_id: int, mode: str | None = Query(None),
                   limit: int = Query(20, ge=1, le=100),
                   db: Session = Depends(get_db),
                   user: User = Depends(require_permission("cost:snapshot:view"))):
    eng = RecalcEngine(db, user.org_id, user.id, user.display_name)
    data = eng.snapshots(item_id, mode=mode, limit=limit)
    return ok(request, {
        "costs": [_cost_dict(s) for s in data["costs"]],
        "profits": [_profit_dict(s) for s in data["profits"]],
        "counts": data["counts"],
        "note": "ACTUAL 与 FORECAST 分表存放，FORECAST 不会覆盖 ACTUAL",
    })
