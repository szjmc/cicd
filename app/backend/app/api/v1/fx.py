"""D7 汇率 —— API。

端点（12 个）：

    GET  /api/v1/fx/config              波动分档阈值（全局 + 按币种对）+ 支持币种对
    POST /api/v1/fx/config              改分档阈值（新版本 + 原因，旧版本 SUPERSEDED）
    GET  /api/v1/fx/rates               汇率历史（按币种对/状态筛选）
    GET  /api/v1/fx/rates/latest        最新有效汇率（含有效期检查与 STALE 提示）
    GET  /api/v1/fx/rates/{id}          单笔汇率详情
    POST /api/v1/fx/rates               录入汇率（人工 / 脚本），自动去重、异常过滤、分级
    POST /api/v1/fx/rates/import        批量导入（逐条校验，失败逐条报因）
    POST /api/v1/fx/rates/fetch         从真实行情源取数（失败不写任何数据）
    POST /api/v1/fx/rates/{id}/review   人工复核（>5% 或可疑汇率）
    GET  /api/v1/fx/impact              分币种成本影响预览（禁止只乘总成本）
    POST /api/v1/fx/recalc              按分级触发：记录 / 提示 / 模拟 / 重算 / 人工复核
    GET  /api/v1/fx/alerts              波动告警列表（按档位筛选）

写操作需要 `finance:fx:manage`；重算也接受 `cost:recalc:manage`。
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.deps import (require_any_button_api_permission, require_any_permission,
                           require_button_permission, require_permission)
from app.infrastructure.database.session import get_db
from app.models.user import User
from app.services import strategy_config
from app.services.fx_service import (BAND_LABELS, BANDS, FX_RATE_TYPES, FX_SOURCES,
                                     SUPPORTED_PAIRS, FxService, rate_dict)
from app.utils.response import ok

router = APIRouter(prefix="/fx", tags=["D7-fx"])

READ_PERMS = ["finance:fx:view", "cost:snapshot:view", "product:view", "finance:fx:manage"]
WRITE_PERMS = ["finance:fx:manage", "cost:recalc:manage"]


class RateIn(BaseModel):
    base_ccy: str = Field(..., min_length=3, max_length=3, description="基准币种，如 USD")
    quote_ccy: str = Field(..., min_length=3, max_length=3, description="目标币种，如 CNY")
    rate: float = Field(..., gt=0, description="1 base_ccy = rate quote_ccy")
    rate_type: str = "SPOT"
    source: str = "MANUAL"
    source_detail: str | None = None
    collected_at: datetime | None = None
    effective_at: datetime | None = None
    raw_payload: dict | None = None


class ImportIn(BaseModel):
    rows: list[RateIn] = Field(..., min_length=1, max_length=500)


class FetchIn(BaseModel):
    base: str = "USD"
    pairs: list[list[str]] | None = Field(None, description='[["USD","CNY"],["EUR","USD"]]')
    url: str | None = None
    record: bool = True


class ReviewIn(BaseModel):
    result: str = Field(..., description="APPROVED / REJECTED")
    note: str = ""


class RecalcIn(BaseModel):
    base: str = "USD"
    quote: str = "CNY"
    rate_id: int | None = None
    item_ids: list[int] | None = Field(None, description="只重算指定商品（空=全部有测算记录的商品）")
    run_async: bool = False
    force: bool = False


class FxConfigIn(BaseModel):
    values: dict = Field(..., description='{"alert":0.01,"notice":0.02,"recalc":0.03,"high_risk":0.05,"by_currency":{}}')
    reason: str = Field(..., min_length=2)


def _svc(db: Session, user: User) -> FxService:
    return FxService(db, user.org_id, user.id, user.display_name)


# ------------------------------------------------------------------ 配置
@router.get("/config")
def get_config(request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_any_permission(READ_PERMS))):
    th = strategy_config.get_thresholds(db, user.org_id)
    return ok(request, {
        "fx": th["thresholds"]["fx"], "source": th["source"],
        "bootstrap": th["bootstrap"],
        "bands": [{"code": b, "label": BAND_LABELS[b]} for b in BANDS],
        "pairs": [f"{b}/{q}" for b, q in SUPPORTED_PAIRS],
        "sources": list(FX_SOURCES), "rate_types": list(FX_RATE_TYPES),
        "note": ("≤1% 只记录 / 1–2% 提示 / 2–3% 模拟 / >3% 重算 / >5% 人工复核；"
                 "阈值存 strategy_profiles，可按币种对覆盖"),
    })


@router.post("/config")
def set_config(request: Request, payload: FxConfigIn, db: Session = Depends(get_db),
               user: User = Depends(require_button_permission("button:cost_control_fx:manage_fx", "finance:fx:manage"))):
    try:
        out = strategy_config.set_thresholds(db, user.org_id, "fx", payload.values,
                                             reason=payload.reason, user_id=user.id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return ok(request, out, message=f"汇率分档阈值已更新至策略 v{out['version']}")


# ------------------------------------------------------------------ 汇率
@router.get("/rates")
def list_rates(request: Request, base: str | None = None, quote: str | None = None,
               status: str | None = None, limit: int = Query(50, ge=1, le=200),
               db: Session = Depends(get_db),
               user: User = Depends(require_any_permission(READ_PERMS))):
    rows = _svc(db, user).rates(base=base, quote=quote, status=status, limit=limit)
    return ok(request, {"items": [rate_dict(r) for r in rows], "count": len(rows)})


@router.get("/rates/latest")
def latest_rate(request: Request, base: str = "USD", quote: str = "CNY",
                max_age_hours: int = Query(24, ge=1, le=168),
                db: Session = Depends(get_db),
                user: User = Depends(require_any_permission(READ_PERMS))):
    return ok(request, _svc(db, user).latest(base, quote, max_age_hours=max_age_hours))


@router.get("/rates/{rate_id}")
def rate_detail(request: Request, rate_id: int, db: Session = Depends(get_db),
                user: User = Depends(require_any_permission(READ_PERMS))):
    try:
        row = _svc(db, user).rate(rate_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return ok(request, {**rate_dict(row), "raw_payload": row.raw_payload})


@router.post("/rates")
def create_rate(request: Request, payload: RateIn, db: Session = Depends(get_db),
                user: User = Depends(require_button_permission("button:cost_control_fx:manage_fx", "finance:fx:manage"))):
    try:
        out = _svc(db, user).record(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    data = {**rate_dict(out["rate"]), "band": out["band"], "action": out["action"],
            "dedupe": out["dedupe"], "thresholds_used": out.get("thresholds_used")}
    return ok(request, data, message=out["note"] or "已记录")


@router.post("/rates/import")
def import_rates(request: Request, payload: ImportIn, db: Session = Depends(get_db),
                 user: User = Depends(require_button_permission("button:cost_control_fx:manage_fx", "finance:fx:manage"))):
    out = _svc(db, user).import_batch([r.model_dump() for r in payload.rows])
    return ok(request, out,
              message=(f"导入 {out['imported']} 条，去重 {out['deduped']} 条，"
                       f"失败 {out['failed']} 条"))


@router.post("/rates/fetch")
def fetch_rates(request: Request, payload: FetchIn, db: Session = Depends(get_db),
                user: User = Depends(require_button_permission("button:cost_control_fx:manage_fx", "finance:fx:manage"))):
    pairs = [tuple(p) for p in payload.pairs] if payload.pairs else None
    out = _svc(db, user).fetch_from_api(
        base=payload.base, pairs=pairs, url=payload.url or "https://open.er-api.com/v6/latest/USD",
        record=payload.record)
    if not out.get("ok"):
        raise HTTPException(status_code=502, detail=out.get("error") or "行情源不可用")
    return ok(request, out, message=f"已从 {out['provider']} 取数并保存 {out['saved']} 条")


@router.post("/rates/{rate_id}/review")
def review_rate(request: Request, rate_id: int, payload: ReviewIn,
                db: Session = Depends(get_db),
                user: User = Depends(require_button_permission("button:cost_control_fx:manage_fx", "finance:fx:manage"))):
    try:
        row = _svc(db, user).review(rate_id, result=payload.result, note=payload.note)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return ok(request, rate_dict(row),
              message=("复核通过，可用于正式成本重算" if row.status == "VALID"
                       else "已驳回，该汇率不参与任何计算"))


# ------------------------------------------------------------------ 影响与重算
@router.get("/impact")
def impact(request: Request, base: str = "USD", quote: str = "CNY",
           new_rate: float | None = None, item_id: int | None = None,
           limit: int = Query(5, ge=1, le=20),
           db: Session = Depends(get_db),
           user: User = Depends(require_any_permission(READ_PERMS))):
    out = _svc(db, user).impact(base=base, quote=quote, new_rate=new_rate,
                                item_ids=[item_id] if item_id else None, limit=limit)
    return ok(request, out, message="分币种影响预览（只预览，不改成本）")


@router.post("/recalc")
def recalc(request: Request, payload: RecalcIn, db: Session = Depends(get_db),
           user: User = Depends(require_any_button_api_permission([
               ("button:cost_control_fx:manage_fx", "finance:fx:manage"),
               ("button:cost_control_recalc:manage_recalc", "cost:recalc:manage"),
           ]))):
    out = _svc(db, user).recalc(base=payload.base, quote=payload.quote,
                                rate_id=payload.rate_id, item_ids=payload.item_ids,
                                run_async=payload.run_async, force=payload.force)
    return ok(request, out, message=out.get("note") or "")


@router.get("/alerts")
def alerts(request: Request, band: str | None = None,
           limit: int = Query(50, ge=1, le=200),
           db: Session = Depends(get_db),
           user: User = Depends(require_any_permission(READ_PERMS))):
    rows = _svc(db, user).alerts(band=band, limit=limit)
    return ok(request, {"items": rows, "count": len(rows)})
