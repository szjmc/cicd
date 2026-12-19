"""D2 关税规则与计算 API。

挂 `/api/v1/duty`：
    规则 CRUD + 审批/撤销（未审批的 DRAFT 规则不参与任何计算）
    报关档案（HS/原产国/申报货值）
    计税（ACTUAL 留痕 / FORECAST 情景试算）
    规则匹配预检、计算历史
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.deps import require_button_permission, require_permission
from app.infrastructure.database.session import get_db
from app.models.d1d7 import DUTY_BASES, DUTY_TYPES, DutyCalculation, DutyRule
from app.models.user import User
from app.services.duty_service import DEFAULT_BASIS, DUTY_ORDER, DutyService
from app.utils.response import ok

router = APIRouter(prefix="/duty", tags=["M4-duty"])


def _svc(db: Session, user: User) -> DutyService:
    return DutyService(db, user.org_id, user.id, user.display_name)


def _rule_dict(r: DutyRule) -> dict:
    def f(v):
        return float(v) if v is not None else None
    return {
        "id": r.id, "hs_code": r.hs_code, "origin_country": r.origin_country,
        "dest_country": r.dest_country, "dest_region": r.dest_region,
        "duty_type": r.duty_type, "rate": f(r.rate), "amount_per_unit": f(r.amount_per_unit),
        "currency": r.currency, "basis": r.basis,
        "exemption_amount": f(r.exemption_amount), "is_exempt": r.is_exempt,
        "calc_order": r.calc_order, "policy_title": r.policy_title,
        "policy_url": r.policy_url, "source_id": r.source_id, "event_id": r.event_id,
        "effective_from": r.effective_from.isoformat() if r.effective_from else None,
        "effective_to": r.effective_to.isoformat() if r.effective_to else None,
        "version": r.version, "status": r.status, "superseded_by": r.superseded_by,
        "approved_by": r.approved_by,
        "approved_at": r.approved_at.isoformat() if r.approved_at else None,
        "conditions": r.conditions,
    }


def _calc_dict(c: DutyCalculation) -> dict:
    def f(v):
        return float(v) if v is not None else None
    return {
        "id": c.id, "item_id": c.item_id, "asin": c.asin, "hs_code": c.hs_code,
        "origin_country": c.origin_country, "dest_country": c.dest_country,
        "declared_value": f(c.declared_value), "declared_currency": c.declared_currency,
        "duty_amount": f(c.duty_amount), "other_tax_amount": f(c.other_tax_amount),
        "total_tax": f(c.total_tax), "landed_cost": f(c.landed_cost),
        "landed_currency": c.landed_currency,
        "rule_ids": c.rule_ids, "rule_versions": c.rule_versions,
        "rule_version": c.rule_version, "model_version": c.model_version,
        "breakdown": c.breakdown, "status": c.status, "status_note": c.status_note,
        "mode": c.mode,
        "computed_at": c.computed_at.isoformat() if c.computed_at else None,
    }


class RuleIn(BaseModel):
    dest_country: str = Field(..., min_length=2)
    hs_code: str | None = None
    origin_country: str | None = None
    dest_region: str | None = None
    duty_type: str = Field("BASE", description=" / ".join(DUTY_TYPES))
    rate: float | None = Field(None, ge=0, le=3, description="0.075 = 7.5%")
    amount_per_unit: float | None = Field(None, ge=0, description="从量税，与 rate 二选一")
    basis: str | None = Field(None, description=" / ".join(DUTY_BASES))
    exemption_amount: float | None = Field(None, ge=0)
    is_exempt: bool = False
    calc_order: int | None = Field(None, description=f"默认 {DUTY_ORDER}")
    policy_title: str | None = None
    policy_url: str | None = None
    source_id: int | None = None
    event_id: int | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    conditions: dict | None = None


class NoteIn(BaseModel):
    note: str = Field("", description="审批/撤销说明")


class ProfileIn(BaseModel):
    item_id: int | None = None
    asin: str | None = None
    hs_code: str | None = None
    hs_source: str | None = None
    hs_confirmed: bool | None = None
    origin_country: str | None = None
    dest_country: str = Field(..., min_length=2)
    declared_value: float | None = Field(None, ge=0)
    currency: str = "CNY"
    incoterm: str | None = None
    weight_kg: float | None = Field(None, ge=0)
    note: str | None = None


class CalculateIn(BaseModel):
    item_id: int | None = None
    hs_code: str | None = None
    origin_country: str | None = None
    dest_country: str | None = None
    dest_region: str | None = None
    declared_value: float | None = Field(None, ge=0)
    currency: str = "CNY"
    purchase_cost: float | None = Field(None, ge=0, description="landed_cost 要用")
    freight: float | None = Field(None, ge=0, description="国际运费")
    clearance_fee: float | None = Field(None, ge=0, description="清关费")
    other_cost: float | None = Field(None, ge=0)
    quantity: float | None = Field(None, ge=0)
    weight_kg: float | None = Field(None, ge=0)
    as_of: date | None = None
    mode: str = Field("ACTUAL", pattern="^(ACTUAL|FORECAST)$")


# ------------------------------------------------------------------ 规则
@router.get("/rules")
def list_rules(request: Request, status: str | None = Query("ACTIVE"),
               hs_code: str | None = Query(None), dest_country: str | None = Query(None),
               db: Session = Depends(get_db),
               user: User = Depends(require_permission("customs:duty:view"))):
    rows = _svc(db, user).list_rules(status=status, hs_code=hs_code,
                                     dest_country=dest_country)
    return ok(request, {"items": [_rule_dict(r) for r in rows], "count": len(rows),
                        "defaults": {"order": DUTY_ORDER, "basis": DEFAULT_BASIS}})


@router.post("/rules")
def create_rule(request: Request, payload: RuleIn, db: Session = Depends(get_db),
                user: User = Depends(require_button_permission("button:cost_control_duty:save_duty_rule", "customs:duty:manage"))):
    try:
        rule = _svc(db, user).create_rule(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return ok(request, _rule_dict(rule),
              message="规则已建为 DRAFT，审批通过后才参与计算")


@router.post("/rules/{rule_id}/approve")
def approve_rule(request: Request, rule_id: int, payload: NoteIn | None = None,
                 db: Session = Depends(get_db),
                 user: User = Depends(require_button_permission("button:cost_control_duty:save_duty_rule", "customs:duty:manage"))):
    try:
        rule = _svc(db, user).approve_rule(rule_id, note=(payload.note if payload else ""))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return ok(request, _rule_dict(rule), message="规则已生效（旧版本按生效日切断或失效）")


@router.post("/rules/{rule_id}/revoke")
def revoke_rule(request: Request, rule_id: int, payload: NoteIn,
                db: Session = Depends(get_db),
                user: User = Depends(require_button_permission("button:cost_control_duty:save_duty_rule", "customs:duty:manage"))):
    try:
        rule = _svc(db, user).revoke_rule(rule_id, note=payload.note)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return ok(request, _rule_dict(rule), message="规则已撤销，不再参与计算")


@router.post("/matches")
def match_rules(request: Request, payload: CalculateIn, db: Session = Depends(get_db),
                user: User = Depends(require_permission("customs:duty:view"))):
    try:
        res = _svc(db, user).match_rules(
            hs_code=payload.hs_code, origin_country=payload.origin_country,
            dest_country=payload.dest_country or "US", dest_region=payload.dest_region,
            as_of=payload.as_of)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return ok(request, {"rules": [_rule_dict(r) for r in res["rules"]],
                        "conflicts": res["conflicts"], "as_of": res["as_of"],
                        "matched_count": res["matched_count"]})


# ------------------------------------------------------------------ 报关档案
@router.post("/customs-profiles")
def upsert_profile(request: Request, payload: ProfileIn, db: Session = Depends(get_db),
                   user: User = Depends(require_button_permission("button:cost_control_duty:manage_duty", "customs:duty:manage"))):
    try:
        row = _svc(db, user).upsert_customs_profile(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return ok(request, {
        "id": row.id, "item_id": row.item_id, "asin": row.asin, "hs_code": row.hs_code,
        "hs_confirmed": row.hs_confirmed, "hs_source": row.hs_source,
        "origin_country": row.origin_country, "dest_country": row.dest_country,
        "declared_value": float(row.declared_value) if row.declared_value is not None else None,
        "currency": row.currency, "weight_kg": float(row.weight_kg) if row.weight_kg is not None else None,
        "note": row.note,
    }, message="报关档案已保存（HS 未确认时不参与正式关税计算）")


@router.get("/customs-profiles")
def get_profile(request: Request, item_id: int = Query(...), dest_country: str = Query("US"),
                db: Session = Depends(get_db),
                user: User = Depends(require_permission("customs:duty:view"))):
    row = _svc(db, user).get_customs_profile(item_id, dest_country)
    if row is None:
        return ok(request, {"found": False,
                            "note": "该商品还没有报关档案；缺 HS 时关税计算会返回 HS_MISSING"})
    return ok(request, {"found": True, "profile": {
        "id": row.id, "hs_code": row.hs_code, "hs_confirmed": row.hs_confirmed,
        "hs_source": row.hs_source, "origin_country": row.origin_country,
        "dest_country": row.dest_country,
        "declared_value": float(row.declared_value) if row.declared_value is not None else None,
        "currency": row.currency}})


# ------------------------------------------------------------------ 计算
@router.post("/calculate")
def calculate(request: Request, payload: CalculateIn, db: Session = Depends(get_db),
              user: User = Depends(require_button_permission("button:cost_control_duty:manage_duty", "customs:duty:manage"))):
    data = payload.model_dump()
    mode = data.pop("mode")
    try:
        res = _svc(db, user).calculate(mode=mode, **data)
    except (ValueError, LookupError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return ok(request, res,
              message={"OK": "关税计算完成并已留痕",
                       "HS_MISSING": "缺 HS，未套任何税率，需关务补全",
                       "RATE_MISSING": "缺申报货值，未计算",
                       "RULE_CONFLICT": "规则冲突，需关务确认",
                       "MANUAL_REVIEW": "无匹配规则，转人工核实"}.get(res["status"], ""))


@router.post("/simulate")
def simulate(request: Request, payload: CalculateIn, db: Session = Depends(get_db),
             user: User = Depends(require_button_permission("button:cost_control_duty:manage_duty", "customs:duty:manage"))):
    if payload.item_id is None:
        raise HTTPException(status_code=422, detail="情景试算必须指定 item_id")
    res = _svc(db, user).simulate(item_id=payload.item_id, as_of=payload.as_of,
                                  hs_code=payload.hs_code,
                                  declared_value=payload.declared_value,
                                  dest_country=payload.dest_country)
    return ok(request, res, message="FORECAST 试算，不写正式成本")


@router.get("/calculations")
def list_calculations(request: Request, item_id: int = Query(...),
                      mode: str | None = Query(None), limit: int = Query(20, ge=1, le=100),
                      db: Session = Depends(get_db),
                      user: User = Depends(require_permission("customs:duty:view"))):
    rows = _svc(db, user).history(item_id, mode=mode, limit=limit)
    return ok(request, {"items": [_calc_dict(c) for c in rows], "count": len(rows)})
