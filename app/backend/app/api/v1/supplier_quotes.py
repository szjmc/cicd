"""D4 供应商报价 API：标准化提交、偏离分级、审核后才改成本、阈值配置。

挂 `/api/v1/supplier-quotes`：
    POST /quotes                采购录入报价（自动标准化 + 偏离分级 + 生成待审）
    GET  /quotes                报价历史（原始报价不覆盖）
    GET  /reviews               待审/已审列表（按等级/状态筛选）
    POST /reviews/{id}/decide   审核决定（超 40% 必须填 8 类原因之一 + 文字说明）
    GET/POST /thresholds        10/20/40% 阈值配置（版本 + 原因 + 前后值）
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.deps import (require_any_button_api_permission, require_button_permission,
                           require_permission)
from app.infrastructure.database.session import get_db
from app.models.d1d7 import (QUOTE_LEVELS, QUOTE_REASON_CODES, QUOTE_REVIEW_RESULTS,
                             SupplierQuoteHistory, SupplierQuoteReview)
from app.models.user import User
from app.services import strategy_config
from app.services.quote_service import REASON_LABELS, QuoteService
from app.utils.response import ok

router = APIRouter(prefix="/supplier-quotes", tags=["M4-supplier-quotes"])

WRITE_PERMS = ["procurement:quote:review", "product:manage", "risk:event:submit"]


def _svc(db: Session, user: User) -> QuoteService:
    return QuoteService(db, user.org_id, user.id, user.display_name)


def _quote_dict(q: SupplierQuoteHistory) -> dict:
    def f(v):
        return float(v) if v is not None else None
    return {
        "id": q.id, "item_id": q.item_id, "asin": q.asin, "supplier_id": q.supplier_id,
        "supplier_name": q.supplier_name,
        "product_identity": q.product_identity, "spec": q.spec, "material": q.material,
        "dimensions": q.dimensions, "weight_kg": f(q.weight_kg),
        "set_pieces": q.set_pieces, "purchase_qty": q.purchase_qty, "moq": q.moq,
        "price_unit": q.price_unit, "currency": q.currency,
        "quoted_at": q.quoted_at.isoformat() if q.quoted_at else None,
        "tax_included": q.tax_included, "freight_included": q.freight_included,
        "quote_amount": f(q.quote_amount), "fx_to_cny": f(q.fx_to_cny),
        "normalized_unit_price": f(q.normalized_unit_price),
        "normalization": q.normalization, "comparable": q.comparable,
        "incomparable_reason": q.incomparable_reason,
        "raw_payload": q.raw_payload,
    }


def _review_dict(r: SupplierQuoteReview) -> dict:
    def f(v):
        return float(v) if v is not None else None
    return {
        "id": r.id, "quote_id": r.quote_id, "item_id": r.item_id,
        "baseline_quote_id": r.baseline_quote_id,
        "baseline_price": f(r.baseline_price), "new_price": f(r.new_price),
        "deviation_rate": f(r.deviation_rate), "level": r.level,
        "threshold_used": r.threshold_used,
        "reason_code": r.reason_code,
        "reason_label": REASON_LABELS.get(r.reason_code) if r.reason_code else None,
        "reason_note": r.reason_note, "review_status": r.review_status,
        "reviewer_id": r.reviewer_id,
        "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
        "review_note": r.review_note, "needs_manual_check": r.needs_manual_check,
        "applied_param_id": r.applied_param_id, "recalc_task_id": r.recalc_task_id,
        "can_confirm": r.level != "BLOCK" and not r.needs_manual_check,
    }


class QuoteIn(BaseModel):
    item_id: int
    supplier_id: int | None = None
    supplier_name: str | None = None
    offer_id: int | None = None
    product_identity: str | None = None
    spec: str | None = Field(None, description="规格（标准化必填）")
    material: str | None = None
    dimensions: str | None = None
    weight_kg: float | None = Field(None, ge=0)
    set_pieces: int | None = Field(None, ge=1)
    purchase_qty: int | None = Field(None, ge=1)
    moq: int | None = Field(None, ge=1)
    price_unit: str | None = "件"
    currency: str = "CNY"
    quoted_at: datetime | None = None
    tax_included: bool | None = Field(None, description="未知请留空，不要默认 false")
    freight_included: bool | None = None
    freight_per_unit: float | None = Field(None, ge=0)
    quote_amount: float = Field(..., gt=0)
    fx_to_cny: float | None = Field(None, gt=0)
    source_id: int | None = None
    raw_payload: dict | None = None


class DecideIn(BaseModel):
    result: str = Field(..., description=" / ".join(QUOTE_REVIEW_RESULTS))
    reviewer_note: str = ""
    reason_code: str | None = Field(None, description=" / ".join(QUOTE_REASON_CODES))
    reason_note: str | None = None
    apply_to_cost: bool = Field(True, description="审核通过后是否更新正式采购成本并重算")


class ThresholdIn(BaseModel):
    section: str = Field("quote", description="quote | fx | amortization")
    values: dict
    reason: str = Field(..., min_length=2)


# ------------------------------------------------------------------ 报价
@router.post("/quotes")
def submit_quote(request: Request, payload: QuoteIn, db: Session = Depends(get_db),
                 user: User = Depends(require_button_permission("button:cost_control_quotes:review_quotes", "procurement:quote:review"))):
    try:
        out = _svc(db, user).submit(payload.model_dump())
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return ok(request, {
        "quote": _quote_dict(out["quote"]),
        "review": _review_dict(out["review"]),
        "normalization": out["normalization"],
        "baseline": out["baseline"],
        "deviation": out["deviation"],
        "can_confirm": out["can_confirm"],
        "reason_options": out["reason_options"],
        "message": out["message"],
    }, message=out["message"])


@router.get("/quotes")
def list_quotes(request: Request, item_id: int | None = Query(None),
                limit: int = Query(50, ge=1, le=200),
                db: Session = Depends(get_db),
                user: User = Depends(require_permission("procurement:quote:view"))):
    rows = _svc(db, user).quotes(item_id=item_id, limit=limit)
    return ok(request, {"items": [_quote_dict(q) for q in rows], "count": len(rows),
                        "note": "报价只追加不覆盖，任何修改都会产生新记录"})


@router.get("/reviews")
def list_reviews(request: Request, level: str | None = Query(None),
                 status: str | None = Query(None), limit: int = Query(50, ge=1, le=200),
                 db: Session = Depends(get_db),
                 user: User = Depends(require_permission("procurement:quote:view"))):
    rows = _svc(db, user).reviews(level=level, status=status, limit=limit)
    return ok(request, {"items": [_review_dict(r) for r in rows], "count": len(rows),
                        "levels": QUOTE_LEVELS})


@router.post("/reviews/{review_id}/decide")
def decide_review(request: Request, review_id: int, payload: DecideIn,
                  db: Session = Depends(get_db),
                  user: User = Depends(require_button_permission("button:cost_control_quotes:review_quotes", "procurement:quote:review"))):
    try:
        out = _svc(db, user).decide(
            review_id, result=payload.result, reviewer_note=payload.reviewer_note,
            reason_code=payload.reason_code, reason_note=payload.reason_note,
            apply_to_cost=payload.apply_to_cost, reviewer_role="PROCUREMENT_OWNER")
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    data = {"review": _review_dict(out["review"]), "applied": out["applied"],
            "message": out["message"]}
    if out.get("param") is not None:
        data["param"] = {"id": out["param"].id, "param_key": out["param"].param_key,
                         "value": out["param"].value, "asin": getattr(out["param"], "asin", None),
                         "version": out["param"].version}
    if out.get("recalc_task") is not None:
        data["recalc_task_id"] = out["recalc_task"].id
    if out.get("change_request_id"):
        data["change_request_id"] = out["change_request_id"]
    return ok(request, data, message=out["message"])


# ------------------------------------------------------------------ 阈值
@router.get("/thresholds")
def get_thresholds(request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_permission("procurement:quote:view"))):
    cfg = strategy_config.get_thresholds(db, user.org_id)
    quote = strategy_config.thresholds_for_quote(db, user.org_id)
    fx = strategy_config.thresholds_for_fx(db, user.org_id)
    return ok(request, {"all": cfg["thresholds"], "quote": quote, "fx": fx,
                        "source": cfg["source"], "bootstrap": cfg["bootstrap"],
                        "note": "阈值存放在策略配置（strategy_profiles.rules），改动生成新版本并记录前后值"})


@router.post("/thresholds")
def set_thresholds(request: Request, payload: ThresholdIn, db: Session = Depends(get_db),
                   user: User = Depends(require_any_button_api_permission([
                       ("button:cost_control_quotes:review_quotes", "procurement:quote:review"),
                       ("button:cost_control_fx:manage_fx", "finance:fx:manage"),
                       ("button:cost_control_credibility:manage_credibility", "risk:credibility:manage"),
                   ]))):
    try:
        out = strategy_config.set_thresholds(db, user.org_id, payload.section,
                                             payload.values, reason=payload.reason,
                                             user_id=user.id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return ok(request, out, message=f"阈值已更新至策略 v{out['version']}，旧版本置 SUPERSEDED")
