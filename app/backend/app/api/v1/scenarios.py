"""D5 四情景模拟与情景参数配置 —— API。

端点（7 个）：

    GET    /api/v1/scenarios/profiles            四情景当前生效参数（含版本/生效时间）
    POST   /api/v1/scenarios/profiles            改情景默认参数（新版本 + 原因 + 前后值）
    GET    /api/v1/scenarios/profiles/history    版本历史
    POST   /api/v1/scenarios/simulate            单商品四情景模拟（成本/净利润/净利率/变化/风险/推荐）
    POST   /api/v1/scenarios/simulate-batch      批量模拟 + 需重评选品清单
    GET    /api/v1/scenarios/runs                模拟记录列表
    GET    /api/v1/scenarios/runs/{id}           模拟记录详情（含参数快照）

红线：模拟只写 `scenario_runs`（`value_type=SIMULATED`），任何端点都不改
`cost_parameters` 与正式成本快照；`NORMAL` 一律按 `BASELINE` 处理。
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.deps import require_any_permission, require_button_permission, require_permission
from app.infrastructure.database.session import get_db
from app.models.user import User
from app.services.scenario_service import (ALIASES, KEY_LABELS, LABELS, SCENARIO_KEYS,
                                           SCENARIO_NAMES, ScenarioService, profile_dict,
                                           run_dict)
from app.utils.response import ok

router = APIRouter(prefix="/scenarios", tags=["D5-scenarios"])

VIEW_PERMS = ["cost:snapshot:view", "product:view", "cost:scenario:manage"]
MANAGE_PERM = "cost:scenario:manage"


class ProfileIn(BaseModel):
    name: str = Field(..., description="OPTIMISTIC / BASELINE / PESSIMISTIC / EXTREME（NORMAL 视为 BASELINE）")
    params: dict = Field(..., description="8 类参数中的任意子集，值形如 0.15 = +15%")
    reason: str = Field(..., min_length=2, description="修改原因（审计必填）")
    effective_date: date | None = Field(None, description="生效日期，默认立即生效")
    business_line: str = Field("SELECTION", description="SELECTION / RND")


class SimulateIn(BaseModel):
    item_id: int
    selling_price: float | None = None
    threshold: float | None = Field(None, ge=0, le=0.95)
    effective_date: date | None = None
    overrides: dict | None = Field(None, description='{"PESSIMISTIC": {"tariff_pct": 0.25}}')
    source_event_ids: list[int] | None = Field(None, description="具体政策事件（ACTUAL+APPROVED 才生效）")
    method: str = Field("BASE", description="BASE / SENSITIVITY")


class BatchIn(BaseModel):
    item_ids: list[int] = Field(..., min_length=1, max_length=200)
    threshold: float | None = Field(None, ge=0, le=0.95)
    effective_date: date | None = None
    overrides: dict | None = None
    source_event_ids: list[int] | None = None


def _svc(db: Session, user: User) -> ScenarioService:
    return ScenarioService(db, user.org_id, user.id, user.display_name)


# ------------------------------------------------------------------ 配置
@router.get("/profiles")
def list_profiles(request: Request,
                  as_of: date | None = Query(None, description="按这一天的生效版本取"),
                  business_line: str = Query("SELECTION"),
                  db: Session = Depends(get_db),
                  user: User = Depends(require_any_permission(VIEW_PERMS))):
    svc = _svc(db, user)
    effective = svc.profiles(as_of=as_of, business_line=business_line)
    items = []
    for name in SCENARIO_NAMES:
        row = effective.get(name)
        if row is None:
            continue
        items.append({**row,
                      "label": LABELS.get(name, name),
                      "param_labels": {k: KEY_LABELS[k] for k in SCENARIO_KEYS},
                      "business_line": business_line})
    return ok(request, {
        "items": items, "count": len(items),
        "scenario_keys": list(SCENARIO_KEYS), "names": list(SCENARIO_NAMES),
        "aliases": ALIASES,
        "note": ("参数来自 scenario_profiles 当前生效版本（按 effective_date 取）；"
                 "NORMAL 等同 BASELINE；这些是模拟假设，不是成本参数"),
    })


@router.post("/profiles")
def set_profile(request: Request, payload: ProfileIn, db: Session = Depends(get_db),
                user: User = Depends(require_button_permission("button:cost_control_scenarios:manage_scenarios", MANAGE_PERM))):
    try:
        out = _svc(db, user).set_params(payload.name, payload.params, reason=payload.reason,
                                        effective_date=payload.effective_date,
                                        business_line=payload.business_line)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return ok(request, out, message=f"{out['name']} 情景已更新至 v{out['version']}（旧版本置 SUPERSEDED）")


@router.get("/profiles/history")
def profile_history(request: Request, name: str | None = None,
                    business_line: str = Query("SELECTION"),
                    db: Session = Depends(get_db),
                    user: User = Depends(require_any_permission(VIEW_PERMS))):
    rows = _svc(db, user).history(name=name, business_line=business_line)
    return ok(request, {"items": [profile_dict(r) for r in rows], "count": len(rows)})


# ------------------------------------------------------------------ 模拟
@router.post("/simulate")
def simulate(request: Request, payload: SimulateIn, db: Session = Depends(get_db),
             user: User = Depends(require_button_permission("button:cost_control_scenarios:manage_scenarios", MANAGE_PERM))):
    try:
        out = _svc(db, user).simulate(payload.model_dump())
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(request, out, message="四情景模拟完成（SIMULATED，不改变正式成本）")


@router.post("/simulate-batch")
def simulate_batch(request: Request, payload: BatchIn, db: Session = Depends(get_db),
                   user: User = Depends(require_button_permission("button:cost_control_scenarios:manage_scenarios", MANAGE_PERM))):
    try:
        out = _svc(db, user).simulate_batch(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(request, out,
              message=f"批量模拟完成 {out['summary']['done']}/{out['summary']['requested']}"
                      f"（失败 {out['summary']['failed']} 条，原因逐条列出）")


@router.get("/runs")
def list_runs(request: Request, item_id: int | None = None,
              limit: int = Query(20, ge=1, le=100),
              db: Session = Depends(get_db),
              user: User = Depends(require_any_permission(VIEW_PERMS))):
    rows = _svc(db, user).runs(item_id=item_id, limit=limit)
    return ok(request, {"items": [run_dict(r) for r in rows], "count": len(rows)})


@router.get("/runs/{run_id}")
def run_detail(request: Request, run_id: int, db: Session = Depends(get_db),
               user: User = Depends(require_any_permission(VIEW_PERMS))):
    try:
        run = _svc(db, user).run_detail(run_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return ok(request, run_dict(run))
