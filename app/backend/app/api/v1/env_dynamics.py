"""动态经营环境分析与智能选品策略调整中心 API（需求 §2~§9）。

统一挂载在 `/api/v1/env-analysis` 下，和选品工作台共用商品库与参数版本，
但**审批、重算、模拟全部走独立入口**——避免「顺手改个参数」绕过审计。
"""
from __future__ import annotations


from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.deps import (require_any_button_api_permission,
                           require_button_permission, require_permission)
from app.infrastructure.database.session import get_db
from app.models.env_dynamics import CostParameter, CostParameterVersion
from app.models.user import User
from app.services.cost_parameter_service import PARAM_LABELS
from app.services.env_dynamics_service import (EnvDynamicsService, document_dict, event_dict,
                                               param_dict, request_dict, scenario_dict,
                                               source_dict, version_dict, _recalc_dict,
                                               _strategy_dict)
from app.utils.response import ok

router = APIRouter(prefix="/env-analysis", tags=["M4-env-analysis"])


# ------------------------------------------------------------------ 入参模型
class SourceIn(BaseModel):
    name: str
    source_type: str = "REPORT"
    publisher: str | None = None
    regions: list[str] | None = None
    currency: str | None = None
    unit: str | None = None
    credibility: float | None = None
    credibility_basis: str | None = None
    typical_lag_hours: int | None = None
    url: str | None = None
    is_official: bool = False
    notes: str | None = None


class DocumentIn(BaseModel):
    title: str
    raw_text: str
    doc_type: str = "REPORT"
    source_id: int | None = None
    filename: str | None = None
    file_url: str | None = None
    storage_object_id: int | None = None
    period_start: str | None = None
    period_end: str | None = None
    valid_until: str | None = None


class NoteIn(BaseModel):
    note: str = Field(default="", description="必须写理由/证据，否则审计链不完整")


class StrategyIn(BaseModel):
    name: str = "选品策略"
    business_line: str = "SELECTION"
    country: str | None = None
    market: str | None = None
    category: str | None = None
    channel: str | None = None
    margin_threshold: float = 0.30
    weights: dict[str, float] | None = None
    hard_gates: dict | None = None
    rules: dict | None = None
    change_note: str | None = None


class ScenarioIn(BaseModel):
    item_id: int
    method: str = "BASE"              # BASE | MONTE_CARLO
    selling_price: float | None = None
    threshold: float | None = None
    overrides: dict[str, dict[str, float]] | None = None
    iterations: int | None = None
    seed: int | None = None
    sigma: dict[str, float] | None = None


class SupplierQuoteIn(BaseModel):
    """供应商新报价（§9-2）：直接落到 unit_cost 参数申请，不让用户手改表。"""
    asin: str | None = None
    item_id: int | None = None
    param_key: str = "unit_cost"
    new_value: float
    currency: str = "CNY"
    unit: str = "件"
    source_id: int | None = None
    note: str = ""
    effective_from: str | None = None


def _svc(db: Session, user: User) -> EnvDynamicsService:
    return EnvDynamicsService(db, user.org_id, user.id, user.display_name or user.username)


# ------------------------------------------------------------------ 概览
@router.get("/overview")
def overview(request: Request, db: Session = Depends(get_db), user: User = Depends(require_permission("product:view"))):
    return ok(request, _svc(db, user).overview())


@router.get("/param-labels")
def param_labels(request: Request, _: User = Depends(require_permission("product:view"))):
    return ok(request, PARAM_LABELS)


# ------------------------------------------------------------------ 数据源
@router.get("/sources")
def list_sources(request: Request, db: Session = Depends(get_db), user: User = Depends(require_permission("product:view"))):
    return ok(request, {"items": [source_dict(s) for s in _svc(db, user).list_sources()]})


@router.post("/sources")
def create_source(request: Request, payload: SourceIn, db: Session = Depends(get_db),
                  user: User = Depends(require_button_permission("button:product_selection_env:submit_risk_events", "risk:event:submit"))):
    s = _svc(db, user).create_source(payload.model_dump())
    return ok(request, source_dict(s))


# ------------------------------------------------------------------ 文档与事件
@router.get("/documents")
def list_documents(request: Request, db: Session = Depends(get_db), user: User = Depends(require_permission("product:view"))):
    return ok(request, {"items": [document_dict(d) for d in _svc(db, user).list_documents()]})


@router.post("/documents")
def upload_document(request: Request, payload: DocumentIn, db: Session = Depends(get_db),
                    user: User = Depends(require_button_permission("button:product_selection_env:submit_risk_events", "risk:event:submit"))):
    """上传/粘贴报告正文 → 解析出结构化事件（§9-1）。"""
    svc = _svc(db, user)
    try:
        res = svc.ingest_document(payload.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail={"code": "PARSE_FAILED", "message": str(e)})
    except LookupError as e:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(e)})
    return ok(request, {"document": document_dict(res["document"]),
               "events": [event_dict(e) for e in res["events"]],
               "duplicated": res["duplicated"], "note": res["note"]})


@router.get("/events")
def list_events(request: Request, status: str | None = None, claim_type: str | None = None,
                event_type: str | None = None, min_credibility: float | None = None,
                market: str | None = None, category: str | None = None, keyword: str | None = None,
                limit: int = Query(100, ge=1, le=500),
                db: Session = Depends(get_db), user: User = Depends(require_permission("product:view"))):
    svc = _svc(db, user)
    rows = svc.list_events(status=status, claim_type=claim_type, event_type=event_type,
                           min_credibility=min_credibility, market=market, category=category,
                           keyword=keyword, limit=limit)
    return ok(request, {"items": [event_dict(e) for e in rows], "count": len(rows)})


@router.post("/events/{event_id}/confirm")
def confirm_event(request: Request, event_id: int, payload: NoteIn, db: Session = Depends(get_db),
                  user: User = Depends(require_button_permission("button:product_selection_env:submit_risk_events", "risk:event:submit"))):
    svc = _svc(db, user)
    try:
        ev = svc.confirm_event(event_id, payload.note)
    except LookupError as e:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(e)})
    except ValueError as e:
        raise HTTPException(status_code=409, detail={"code": "CLAIM_NOT_FACT", "message": str(e)})
    return ok(request, event_dict(ev))


@router.post("/events/{event_id}/reject")
def reject_event(request: Request, event_id: int, payload: NoteIn, db: Session = Depends(get_db),
                 user: User = Depends(require_button_permission("button:product_selection_env:submit_risk_events", "risk:event:submit"))):
    svc = _svc(db, user)
    try:
        ev = svc.reject_event(event_id, payload.note)
    except (LookupError, ValueError) as e:
        raise HTTPException(status_code=400, detail={"code": "REJECT_FAILED", "message": str(e)})
    return ok(request, event_dict(ev))


@router.post("/events/{event_id}/recalc")
def recalc_from_event(request: Request, event_id: int,
                      force: bool = Query(False, description="人工重跑：同事件不新建任务，重跑同一行"),
                      db: Session = Depends(get_db),
                      user: User = Depends(require_button_permission("button:product_selection_env:submit_risk_events", "risk:event:submit"))):
    """事件影响范围试算（不改任何正式参数，只出「如果按这个幅度变」的对比）。

    幂等：同一事件 + 模式重复调用直接返回已有任务；确需重跑传 `force=true`
    （复用同一行并记录重跑次数，不会无限建任务）。
    """
    svc = _svc(db, user)
    from app.models.env_dynamics import EnvEvent
    ev = db.get(EnvEvent, event_id)
    if not ev or ev.org_id != user.org_id:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "事件不存在"})
    task = svc.params.recalc_for_event(ev, force=force)
    db.commit()
    return ok(request, _recalc_dict(task, detail=True))


@router.post("/events/{event_id}/change-request")
def propose_change(request: Request, event_id: int, db: Session = Depends(get_db),
                   user: User = Depends(require_button_permission("button:product_selection_env:submit_risk_events", "risk:event:submit"))):
    """事件 → 参数变更申请（AI 建议，待人工审批；§8）。"""
    from app.models.env_dynamics import EnvEvent
    svc = _svc(db, user)
    ev = db.get(EnvEvent, event_id)
    if not ev or ev.org_id != user.org_id:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "事件不存在"})
    try:
        req = svc.params.propose_from_event(ev)
    except ValueError as e:
        raise HTTPException(status_code=400, detail={"code": "NO_PARAM_MAPPING", "message": str(e)})
    return ok(request, request_dict(req))


# ------------------------------------------------------------------ 供应商报价（§9-2）
@router.post("/supplier-quotes")
def supplier_quote(request: Request, payload: SupplierQuoteIn, db: Session = Depends(get_db),
                   user: User = Depends(require_button_permission("button:product_selection_env:submit_risk_events", "risk:event:submit"))):
    svc = _svc(db, user)
    from datetime import date
    from app.models.env_dynamics import ParamChangeRequest
    from app.models.selection_pipeline import SelectionItem
    from app.services.cost_parameter_service import scope_sig

    item = None
    if payload.item_id:
        item = db.get(SelectionItem, payload.item_id)
    elif payload.asin:
        item = (db.query(SelectionItem)
                .filter(SelectionItem.org_id == user.org_id, SelectionItem.asin == payload.asin)
                .order_by(SelectionItem.id.desc()).first())
    if item is None or item.org_id != user.org_id:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "商品不存在"})

    # 拿货价是单品属性：scope 必须带 ASIN，否则会顶掉同类所有商品的成本
    scope = {"asin": item.asin, "market": item.market, "category": item.category,
             "channel": item.fulfillment}
    current = svc.params.resolve(payload.param_key, **scope)
    old_value = current.value if current else None
    old_note = "取自现行参数版本"
    if old_value is None:
        # 拿货价通常来自货源报价而非参数表：退回到该商品最近一次测算记录，并写明出处
        from app.models.selection_pipeline import SelectionCostModel
        model = (db.query(SelectionCostModel)
                 .filter(SelectionCostModel.item_id == item.id)
                 .order_by(SelectionCostModel.id.desc()).first())
        if model is not None:
            old_value = model.unit_cost
            old_note = f"取自最近测算记录 cost_model#{model.id}（{model.computed_at:%Y-%m-%d}）"
    if old_value and abs(payload.new_value - old_value) / old_value > 0.4 and not payload.note.strip():
        raise HTTPException(status_code=400, detail={
            "code": "QUOTE_DEVIATION_TOO_LARGE",
            "message": f"新报价与旧值偏离 {abs(payload.new_value - old_value) / old_value:.0%} 超过 40%，"
                       f"必须填写核对说明（同款同规格、是否含税、是否含模具摊销）后再提交"})
    req = ParamChangeRequest(
        org_id=user.org_id, param_key=payload.param_key,
        scope_sig=scope_sig(payload.param_key, None, item.market, item.category,
                            item.fulfillment, asin=item.asin),
        scope={**scope, "old_value_source": old_note}, old_value=old_value,
        old_param_id=current.id if current else None, proposed_value=payload.new_value,
        proposed_value_type="ACTUAL", currency=payload.currency, unit=payload.unit,
        effective_from=date.fromisoformat(payload.effective_from) if payload.effective_from else date.today(),
        requested_by_type="HUMAN", requested_by=user.id,
        reason=payload.note or f"{item.asin} 供应商新报价 {payload.new_value} {payload.currency}",
        evidence=(f"人工录入的供应商报价（商品 {item.asin}，来源 id={payload.source_id}）；"
                  f"需与 1688 同款同规格报价核对后生效"),
        credibility=0.80, status="PENDING",
        impact={"affected_items": 1, "item_id": item.id, "asin": item.asin},
        data_source="TEST",
    )
    db.add(req)
    db.commit()
    db.refresh(req)
    return ok(request, request_dict(req))


@router.post("/supplier-quotes/{request_id}/apply")
def supplier_quote_apply(request: Request, request_id: int, payload: NoteIn, db: Session = Depends(get_db),
                         user: User = Depends(require_button_permission("button:product_selection_env:approve_risk_events", "risk:event:approve"))):
    """审批供应商报价 → 更新该商品成本 → 自动重算（§9-2）。"""
    svc = _svc(db, user)
    try:
        res = svc.params.approve(request_id, payload.note, user.display_name or user.username)
    except LookupError as e:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(e)})
    except ValueError as e:
        raise HTTPException(status_code=409, detail={"code": "APPROVE_BLOCKED", "message": str(e)})
    return ok(request, {"request": request_dict(res["request"]), "param": param_dict(res["param"]),
               "recalc_task": _recalc_dict(res["recalc_task"], detail=True)})


# ------------------------------------------------------------------ 参数与审批
@router.get("/params")
def list_params(request: Request, param_key: str | None = None, include_forecast: bool = True,
                db: Session = Depends(get_db), user: User = Depends(require_permission("product:view"))):
    q = db.query(CostParameter).filter(CostParameter.org_id == user.org_id)
    if param_key:
        q = q.filter(CostParameter.param_key == param_key)
    if not include_forecast:
        q = q.filter(CostParameter.value_type == "ACTUAL")
    rows = q.order_by(CostParameter.param_key, CostParameter.version.desc()).all()
    return ok(request, {"items": [param_dict(p) for p in rows], "count": len(rows)})


@router.get("/params/resolve")
def resolve_params(request: Request, market: str | None = None, category: str | None = None,
                   channel: str | None = None,
                   db: Session = Depends(get_db), user: User = Depends(require_permission("product:view"))):
    """按范围取现行正式参数 + 对应版本号（§9-7 用哪套参数）。"""
    svc = _svc(db, user)
    keys = list(PARAM_LABELS.keys())
    resolved = svc.params.resolve_many(keys, {"market": market, "category": category,
                                              "channel": channel})
    return ok(request, {"scope": {"market": market, "category": category, "channel": channel},
               "items": [{"param_key": k, "label": PARAM_LABELS[k], **v} for k, v in resolved.items()],
               "note": "取不到 = 未知（返回 value=None），不会按 0 参与测算"})


@router.get("/params/{param_key}/history")
def param_history(request: Request, param_key: str, db: Session = Depends(get_db),
                  user: User = Depends(require_permission("product:view"))):
    rows = (db.query(CostParameterVersion)
            .filter(CostParameterVersion.org_id == user.org_id,
                    CostParameterVersion.param_key == param_key)
            .order_by(CostParameterVersion.id).all())
    return ok(request, {"param_key": param_key, "label": PARAM_LABELS.get(param_key),
               "items": [version_dict(v) for v in rows], "count": len(rows)})


@router.get("/change-requests")
def list_requests(request: Request, status: str | None = None, db: Session = Depends(get_db),
                  user: User = Depends(require_permission("product:view"))):
    from app.models.env_dynamics import ParamChangeRequest
    q = db.query(ParamChangeRequest).filter(ParamChangeRequest.org_id == user.org_id)
    if status:
        q = q.filter(ParamChangeRequest.status == status)
    rows = q.order_by(ParamChangeRequest.id.desc()).all()
    return ok(request, {"items": [request_dict(r) for r in rows], "count": len(rows)})


@router.post("/change-requests/{request_id}/approve")
def approve_request(request: Request, request_id: int, payload: NoteIn, db: Session = Depends(get_db),
                    user: User = Depends(require_button_permission("button:product_selection_env:approve_risk_events", "risk:event:approve"))):
    svc = _svc(db, user)
    try:
        res = svc.params.approve(request_id, payload.note, user.display_name or user.username)
    except LookupError as e:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(e)})
    except ValueError as e:
        raise HTTPException(status_code=409, detail={"code": "APPROVE_BLOCKED", "message": str(e)})
    return ok(request, {"request": request_dict(res["request"]), "param": param_dict(res["param"]),
               "recalc_task": _recalc_dict(res["recalc_task"], detail=True),
               "note": ("正式参数已生成新版本并触发相关商品重算" if res["param"].is_current
                        else "该值只写入 FORECAST 旁路参数，未改动正式成本参数")})


@router.post("/change-requests/{request_id}/reject")
def reject_request(request: Request, request_id: int, payload: NoteIn, db: Session = Depends(get_db),
                   user: User = Depends(require_button_permission("button:product_selection_env:approve_risk_events", "risk:event:approve"))):
    svc = _svc(db, user)
    try:
        req = svc.params.reject(request_id, payload.note, user.display_name or user.username)
    except LookupError as e:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(e)})
    except ValueError as e:
        raise HTTPException(status_code=409, detail={"code": "REJECT_BLOCKED", "message": str(e)})
    return ok(request, request_dict(req))


# ------------------------------------------------------------------ 重算
@router.get("/recalc-tasks")
def list_recalc(request: Request, db: Session = Depends(get_db), user: User = Depends(require_permission("product:view"))):
    from app.models.env_dynamics import RecalcTask
    rows = (db.query(RecalcTask).filter(RecalcTask.org_id == user.org_id)
            .order_by(RecalcTask.id.desc()).limit(30).all())
    return ok(request, {"items": [_recalc_dict(t, detail=False) for t in rows], "count": len(rows)})


@router.get("/recalc-tasks/{task_id}")
def get_recalc(request: Request, task_id: int, db: Session = Depends(get_db),
               user: User = Depends(require_permission("product:view"))):
    from app.models.env_dynamics import RecalcTask
    t = db.get(RecalcTask, task_id)
    if not t or t.org_id != user.org_id:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "任务不存在"})
    return ok(request, _recalc_dict(t, detail=True))


# ------------------------------------------------------------------ 情景模拟
@router.post("/scenarios")
def run_scenarios(request: Request, payload: ScenarioIn, db: Session = Depends(get_db),
                  user: User = Depends(require_button_permission("button:product_selection_env:submit_risk_events", "risk:event:submit"))):
    svc = _svc(db, user)
    try:
        run = svc.run_scenarios(payload.model_dump())
    except LookupError as e:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(e)})
    except ValueError as e:
        raise HTTPException(status_code=400, detail={"code": "SCENARIO_FAILED", "message": str(e)})
    return ok(request, scenario_dict(run))


@router.get("/scenarios")
def list_scenarios(request: Request, item_id: int | None = None, db: Session = Depends(get_db),
                   user: User = Depends(require_permission("product:view"))):
    from app.models.env_dynamics import ScenarioRun
    q = db.query(ScenarioRun).filter(ScenarioRun.org_id == user.org_id)
    if item_id:
        q = q.filter(ScenarioRun.item_id == item_id)
    rows = q.order_by(ScenarioRun.id.desc()).limit(20).all()
    return ok(request, {"items": [scenario_dict(s) for s in rows], "count": len(rows)})


# ------------------------------------------------------------------ 策略版本
@router.get("/strategies")
def list_strategies(request: Request, db: Session = Depends(get_db), user: User = Depends(require_permission("product:view"))):
    from app.models.env_dynamics import StrategyProfile
    rows = (db.query(StrategyProfile).filter(StrategyProfile.org_id == user.org_id)
            .order_by(StrategyProfile.business_line, StrategyProfile.version.desc()).all())
    return ok(request, {"items": [_strategy_dict(s) for s in rows], "count": len(rows)})


@router.post("/strategies")
def create_strategy(request: Request, payload: StrategyIn, db: Session = Depends(get_db),
                    user: User = Depends(require_any_button_api_permission([
                        ("button:product_selection_env:manage_env_strategies", "product:manage"),
                        ("button:product_selection_env:submit_risk_events", "risk:event:submit")]))):
    sp = _svc(db, user).create_strategy(payload.model_dump())
    return ok(request, _strategy_dict(sp))


@router.post("/strategies/{sid}/submit")
def submit_strategy(request: Request, sid: int, db: Session = Depends(get_db),
                    user: User = Depends(require_any_button_api_permission([
                        ("button:product_selection_env:manage_env_strategies", "product:manage"),
                        ("button:product_selection_env:submit_risk_events", "risk:event:submit")]))):
    try:
        sp = _svc(db, user).submit_strategy(sid)
    except (LookupError, ValueError) as e:
        raise HTTPException(status_code=400, detail={"code": "SUBMIT_FAILED", "message": str(e)})
    return ok(request, _strategy_dict(sp))


@router.post("/strategies/{sid}/approve")
def approve_strategy(request: Request, sid: int, payload: NoteIn, db: Session = Depends(get_db),
                     user: User = Depends(require_button_permission("button:product_selection_env:approve_env_strategies", "risk:event:approve"))):
    try:
        sp = _svc(db, user).approve_strategy(sid, payload.note)
    except (LookupError, ValueError) as e:
        raise HTTPException(status_code=400, detail={"code": "APPROVE_FAILED", "message": str(e)})
    return ok(request, _strategy_dict(sp))


@router.get("/strategies/score")
def score(request: Request, business_line: str = "SELECTION", run_id: int | None = None, limit: int = 20,
          db: Session = Depends(get_db), user: User = Depends(require_permission("product:view"))):
    return ok(request, _svc(db, user).score_items(business_line=business_line, run_id=run_id, limit=limit))


@router.get("/items/{item_id}/profit-history")
def profit_history(request: Request, item_id: int, db: Session = Depends(get_db),
                   user: User = Depends(require_permission("product:view"))):
    try:
        return ok(request, _svc(db, user).profit_history(item_id))
    except LookupError as e:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(e)})
