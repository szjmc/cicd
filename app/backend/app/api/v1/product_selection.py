"""M4 商品选品分析 Agent API."""
import io

from fastapi import (APIRouter, Depends, File, HTTPException, Query, Request,
                     UploadFile)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agents.product_selection.calculators import ProfitInput, calculate_profit
from app.agents.product_selection.service import ProductSelectionService
from app.core.deps import require_button_permission, require_permission
from app.infrastructure.database.session import get_db
from app.models.selection import (
    ProductResearchProfile, ProductResearchSource, ProductWeeklyFact,
)
from app.models.user import User
from app.utils.response import model_to_dict, ok

router = APIRouter(prefix="/product-selection", tags=["M4-product-selection"])


class ProfileIn(BaseModel):
    name: str
    category: str | None = None
    target_platform: str | None = None
    target_market: str | None = None
    sku: str | None = Field(default=None, max_length=200)
    main_image_url: str | None = Field(default=None, max_length=1000)
    image_urls: list[str] = Field(default_factory=list, max_length=40)
    video_urls: list[str] = Field(default_factory=list, max_length=20)
    notes: str | None = None
    data_source: str = "MOCK"


class ProfileMediaIn(BaseModel):
    sku: str | None = Field(default=None, max_length=200)
    main_image_url: str | None = Field(default=None, max_length=1000)
    image_urls: list[str] = Field(default_factory=list, max_length=40)
    video_urls: list[str] = Field(default_factory=list, max_length=20)


class SourceIn(BaseModel):
    source_type: str = "MOCK"
    source_name: str
    reference: str | None = None
    confidence: float | None = None
    payload: dict = {}


class FactIn(BaseModel):
    week_start: str
    net_sales_qty: int
    net_revenue: float = Field(allow_inf_nan=False)
    gross_profit: float | None = Field(default=None, allow_inf_nan=False)
    competition_index: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    trend_score: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    currency: str = Field(pattern=r"^[A-Za-z]{3}$")
    data_source: str = "MOCK"


class AnalyzeIn(BaseModel):
    weights: dict | None = None
    include_test_data: bool = False


class ReviewIn(BaseModel):
    decision: str
    comment: str = ""


class DecisionIn(BaseModel):
    decision: str
    reason: str = ""


class ProfitIn(BaseModel):
    net_revenue: float
    unit_cost: float | None = None
    units_sold: int
    platform_fee_rate: float = 0.15
    logistics_cost: float = 0.0
    currency: str = "CNY"


# ---------------- 数据导入（CSV / XLSX 异步导入与去重覆盖） ----------------
@router.get("/imports/template")
def import_template(request: Request, format: str = Query("csv", pattern="^(csv|xlsx)$"),
                    user: User = Depends(require_permission("product:view"))):
    """下载选品数据导入模板（含填写说明）。"""
    from app.agents.product_selection.import_service import build_template
    from urllib.parse import quote
    content, filename, media = build_template(format)
    return StreamingResponse(io.BytesIO(content), media_type=media, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
        "X-Template-Filename": quote(filename), "Cache-Control": "no-store"})


@router.post("/profiles/{pid}/imports/preview")
async def preview_import(pid: int, request: Request, file: UploadFile = File(...),
                         db: Session = Depends(get_db),
                         user: User = Depends(require_permission("product:view"))):
    """预检导入文件：列映射、有效行数与错误行；不落库。"""
    from app.agents.product_selection.import_service import (
        SelectionImportError, preview_import as svc_preview,
    )
    raw = await file.read()
    try:
        result = svc_preview(db, user.org_id, pid, file.filename or "upload.csv", raw)
    except SelectionImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(request, result)


@router.post("/profiles/{pid}/imports")
async def run_import(pid: int, request: Request, file: UploadFile = File(...),
                     source_type: str = Query("INTERNAL"),
                     db: Session = Depends(get_db),
                     user: User = Depends(require_button_permission("button:product_selection:manage_research", "selection:manage"))):
    """执行导入：按「档案 + 周起始日」去重覆盖，并登记来源。"""
    from app.agents.product_selection.import_service import (
        SelectionImportError, execute_import as svc_import,
    )
    raw = await file.read()
    try:
        result = svc_import(db, user.org_id, pid, file.filename or "upload.csv", raw,
                            user.id, source_type)
    except SelectionImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(request, result)


@router.get("/profiles/{pid}/imports/summary")
def import_summary(pid: int, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_permission("product:view"))):
    """周维度商品事实汇总 + 来源登记清单。"""
    from app.agents.product_selection.import_service import week_start_of
    profile = (db.query(ProductResearchProfile).filter(
        ProductResearchProfile.id == pid,
        ProductResearchProfile.org_id == user.org_id).first())
    if not profile:
        raise HTTPException(status_code=404, detail="选品档案不存在")
    facts = (db.query(ProductWeeklyFact).filter(
        ProductWeeklyFact.profile_id == pid,
        ProductWeeklyFact.org_id == user.org_id)
        .order_by(ProductWeeklyFact.week_start.desc()).all())
    sources = (db.query(ProductResearchSource).filter(
        ProductResearchSource.profile_id == pid,
        ProductResearchSource.org_id == user.org_id)
        .order_by(ProductResearchSource.id.desc()).all())
    weeks = sorted({f.week_start for f in facts}, reverse=True)
    return ok(request, {
        "profile_id": pid,
        "profile_name": profile.name,
        "fact_count": len(facts),
        "week_count": len(weeks),
        "weeks": [w.date().isoformat() if hasattr(w, "date") else str(w) for w in weeks[:52]],
        "data_source": profile.data_source,
        "sources": [model_to_dict(s) for s in sources],
        "facts": [model_to_dict(f) for f in facts],
        "notice": ("未知成本/退款/费用在事实表里保持空值；"
                   "净销量与净销售额为 0 表示该周确实没有销量，而不是数据缺失。"),
    })


@router.get("/profiles")
def profiles(request: Request, db: Session = Depends(get_db),
             user: User = Depends(require_permission("product:view"))):
    svc = ProductSelectionService(db, user.org_id, user.id)
    stats = svc.dashboard_stats()
    rows = []
    for p in svc.list_profiles():
        d = model_to_dict(p)
        d.update(stats.get(p.id, {}))
        d.setdefault("weekly_fact_count", 0)
        d.setdefault("source_count", 0)
        rows.append(d)
    return ok(request, rows)


@router.get("/sources")
def list_research_sources(request: Request, profile_id: int | None = None,
                          db: Session = Depends(get_db),
                          user: User = Depends(require_permission("product:view"))):
    """研究档案的数据来源总表；组织范围通过来源表和档案表双重约束。"""
    q = (db.query(ProductResearchSource, ProductResearchProfile.name,
                  ProductResearchProfile.sku)
         .join(ProductResearchProfile,
               (ProductResearchProfile.id == ProductResearchSource.profile_id) &
               (ProductResearchProfile.org_id == ProductResearchSource.org_id))
         .filter(ProductResearchSource.org_id == user.org_id))
    if profile_id is not None:
        q = q.filter(ProductResearchSource.profile_id == profile_id)
    rows = q.order_by(ProductResearchSource.fetched_at.desc().nullslast(),
                      ProductResearchSource.id.desc()).all()
    result = []
    for source, profile_name, sku in rows:
        row = model_to_dict(source)
        row["profile_name"] = profile_name
        row["profile_sku"] = sku
        result.append(row)
    return ok(request, result)


@router.post("/profiles")
def create_profile(payload: ProfileIn, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_button_permission("button:product_selection:manage_research", "selection:manage"))):
    svc = ProductSelectionService(db, user.org_id, user.id)
    return ok(request, model_to_dict(svc.create_profile(payload.model_dump())), "研究档案已创建")


@router.get("/profiles/{pid}")
def profile_detail(pid: int, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_permission("product:view"))):
    svc = ProductSelectionService(db, user.org_id, user.id)
    p = svc.get(pid)
    if not p:
        raise HTTPException(status_code=404, detail="档案不存在")
    sources = db.query(ProductResearchSource).filter(ProductResearchSource.profile_id == pid,
                                                     ProductResearchSource.org_id == user.org_id).all()
    facts = db.query(ProductWeeklyFact).filter(ProductWeeklyFact.profile_id == pid,
                                               ProductWeeklyFact.org_id == user.org_id).all()
    return ok(request, {"profile": model_to_dict(p),
                        "sources": [model_to_dict(s) for s in sources],
                        "weekly_facts": [model_to_dict(f) for f in facts]})


@router.put("/profiles/{pid}/media")
def update_profile_media(pid: int, payload: ProfileMediaIn, request: Request,
                         db: Session = Depends(get_db),
                         user: User = Depends(require_button_permission("button:product_selection:manage_research", "selection:manage"))):
    """维护候选 SKU 标识与商品图集/视频链接；不触发商品采集或正式 SKU 建档。"""
    svc = ProductSelectionService(db, user.org_id, user.id)
    try:
        profile = svc.update_profile_media(pid, payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="研究档案不存在") from exc
    return ok(request, model_to_dict(profile), "商品资料已更新")


@router.post("/profiles/{pid}/sources")
def add_source(pid: int, payload: SourceIn, request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_button_permission("button:product_selection:manage_research", "selection:manage"))):
    svc = ProductSelectionService(db, user.org_id, user.id)
    try:
        s = svc.add_source(pid, payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return ok(request, model_to_dict(s), "数据来源已记录")


@router.post("/profiles/{pid}/facts")
def add_fact(pid: int, payload: FactIn, request: Request, db: Session = Depends(get_db),
             user: User = Depends(require_button_permission("button:product_selection:manage_research", "selection:manage"))):
    svc = ProductSelectionService(db, user.org_id, user.id)
    try:
        f = svc.add_weekly_fact(pid, payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(request, model_to_dict(f), "周度事实已录入")


@router.post("/profiles/{pid}/analyze")
def analyze(pid: int, payload: AnalyzeIn, request: Request, db: Session = Depends(get_db),
            user: User = Depends(require_button_permission("button:product_selection:manage_research", "selection:manage"))):
    svc = ProductSelectionService(db, user.org_id, user.id)
    try:
        return ok(request, svc.analyze(pid, payload.weights, payload.include_test_data))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/results")
def results(request: Request, db: Session = Depends(get_db),
            user: User = Depends(require_permission("product:view"))):
    svc = ProductSelectionService(db, user.org_id, user.id)
    return ok(request, [model_to_dict(r) for r in svc.list_results()])


@router.post("/profiles/{pid}/review")
def review(pid: int, payload: ReviewIn, request: Request, db: Session = Depends(get_db),
           user: User = Depends(require_button_permission("button:product_selection:review_research", "selection:review"))):
    svc = ProductSelectionService(db, user.org_id, user.id)
    try:
        return ok(request, svc.review(pid, payload.decision, payload.comment), "评审已记录")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/profiles/{pid}/decision")
def decision(pid: int, payload: DecisionIn, request: Request, db: Session = Depends(get_db),
             user: User = Depends(require_button_permission("button:product_selection:manage_research", "selection:manage"))):
    svc = ProductSelectionService(db, user.org_id, user.id)
    try:
        return ok(request, svc.decide(pid, payload.decision, payload.reason), "决策已记录")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/profit-calc")
def profit_calc(payload: ProfitIn, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_button_permission("button:product_selection:manage_research", "selection:manage"))):
    return ok(request, calculate_profit(ProfitInput(**payload.model_dump())))


# ══════════════════════════════════════════════════════════════════
# 选品工作台 v2（需求 DQ/DT/SE/SO/PR/LG/IP 落地）
# ══════════════════════════════════════════════════════════════════
from app.services.selection_service import SelectionService  # noqa: E402


class RunIn(BaseModel):
    name: str | None = None
    criteria: dict = {}
    margin_threshold: float = 0.30
    status: str = "RUNNING"
    funnel: dict = {}
    total_scanned: int = 0
    data_source: str = "TEST"
    contains_test_data: bool = True
    notes: str | None = None


class SavedDataHubSourcingIn(BaseModel):
    item_ids: list[int] = Field(min_length=1, max_length=200)


class OfferIn(BaseModel):
    supplier_name: str
    url: str | None = None
    spec: str | None = None
    set_pieces: int | None = None
    unit_price: float | None = None
    currency: str = "CNY"
    price_condition: str | None = None
    spec_matched: bool = False
    is_comparable: bool = True
    is_selected: bool = False
    evidence: dict | None = None
    quoted_at: str | None = None
    note: str | None = None


class ProfitIn2(BaseModel):
    mode: str | None = None
    selling_price: float | None = None
    price_currency: str = "USD"
    cost_currency: str = "CNY"
    fx_rate: float | None = None
    fx_source: str | None = None
    unit_cost: float | None = None
    first_leg: float | None = None
    last_leg: float | None = None
    fulfillment_fee: float | None = None
    storage_share: float | None = None
    ad_plan: str | None = None       # NONE | RESERVE_10PCT | UNKNOWN
    ad_reserve: float | None = None
    platform_fee_rate: float | None = None
    threshold: float | None = None
    rules: dict | None = None
    fee_rule_version: str | None = None
    logistics_rule_version: str | None = None
    contains_test_data: bool = False
    note: str | None = None


class RiskIn(BaseModel):
    check_type: str                     # TRADEMARK | PATENT
    query_terms: list[str] = []
    source: str | None = None
    searched_at: str | None = None
    matches: list[dict] = []
    images: list[dict] = []
    similarity_note: str | None = None
    similarity_level: str | None = None   # NONE|LOW|MEDIUM|HIGH|UNKNOWN
    conclusion: str | None = None         # RISK|CLEAR|UNKNOWN
    evidence_url: str | None = None
    note: str | None = None


class DecideIn(BaseModel):
    decision: str                        # TRY|ABANDON|RESTORE|HOLD
    reason: str = ""


class RecheckIn(BaseModel):
    new_price: float | None = None


class ResolveIn(BaseModel):
    answer: str
    waived: bool = False


@router.get("/workspace/overview")
def workspace_overview(run_id: int | None = None, request: Request = None,  # type: ignore[assignment]
                       db: Session = Depends(get_db),
                       user: User = Depends(require_permission("product:view"))):
    """工作台首屏：三区计数、阶段漏斗、未决问题数、门槛与测试数据标记。"""
    svc = SelectionService(db, user.org_id, user.id)
    run = svc.get_run(run_id) if run_id else next(iter(svc.list_runs()), None)
    counts = svc.bucket_counts(run.id if run else None)
    return ok(request, {
        "run": model_to_dict(run) if run else None,
        "counts": counts,
        # 用 COUNT 而不是 len(list_questions(...))：后者会把每条问题和关联商品全字段拉回内存
        "open_questions": svc.count_questions("OPEN", run.id if run else None),
        "margin_threshold": run.margin_threshold if run else 0.30,
        "contains_test_data": bool(run.contains_test_data) if run else False,
    })


@router.get("/runs")
def list_runs(request: Request, db: Session = Depends(get_db),
              user: User = Depends(require_permission("product:view"))):
    svc = SelectionService(db, user.org_id, user.id)
    runs = svc.list_runs()
    # 一次聚合拿所有任务的计数，避免逐个任务查一次（N+1）
    counts_by_run = svc.bucket_counts_by_run()
    return ok(request, [{**model_to_dict(r),
                         "counts": counts_by_run.get(r.id, {
                             "buckets": {}, "stages": {}, "total": 0,
                             "test_flagged": 0})}
                        for r in runs])


@router.post("/runs")
def create_run(payload: RunIn, request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_button_permission("button:product_selection_workbench:manage_selection", "selection:manage"))):
    svc = SelectionService(db, user.org_id, user.id)
    return ok(request, model_to_dict(svc.create_run(payload.model_dump())), "选品任务已创建")


@router.get("/runs/{run_id}")
def run_detail(run_id: int, request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_permission("product:view"))):
    svc = SelectionService(db, user.org_id, user.id)
    run = svc.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="任务不存在")
    return ok(request, {**model_to_dict(run), "counts": svc.bucket_counts(run_id)})


@router.get("/items")
def list_items(request: Request, run_id: int | None = None, bucket: str | None = None,
               stage: str | None = None, keyword: str | None = None,
               market: str | None = None, category: str | None = None,
               fulfillment: str | None = None, price_min: float | None = None,
               price_max: float | None = None, margin_min: float | None = None,
               margin_max: float | None = None, has_questions: bool | None = None,
               exclude_code: str | None = None, sort: str | None = None,
               page: int | None = Query(None, ge=1), page_size: int | None = Query(None, ge=1, le=200),
               facets: bool = False,
               db: Session = Depends(get_db),
               user: User = Depends(require_permission("product:view"))):
    """商品库：支持站点/类目/发货方式/价格/利润率/待确认/排除码筛选与排序分页。

    `facets=true` 时额外返回各维度的可选项计数（下拉直接用，不写死枚举）。
    """
    svc = SelectionService(db, user.org_id, user.id)
    result = svc.list_items(
        run_id=run_id, bucket=bucket, stage=stage, keyword=keyword, market=market,
        category=category, fulfillment=fulfillment, price_min=price_min, price_max=price_max,
        margin_min=margin_min, margin_max=margin_max, has_questions=has_questions,
        exclude_code=exclude_code, sort=sort, page=page, page_size=page_size,
        with_facets=facets)
    if isinstance(result, list):
        # 批量取派生字段，避免逐条查询（公网隧道下 N+1 会让接口直接超时）
        summaries = svc.item_summary_batch(result)
        data = []
        for it in result:
            row = model_to_dict(it)
            row.update(summaries[it.id])
            data.append(row)
        return ok(request, {"items": data, "total": len(data)})
    summaries = result.pop("summaries")
    # 批量取列表卡片派生字段（latest_cost / risk / open_questions）
    card_summaries = svc.item_summary_batch(result["items"])
    data = []
    for it in result["items"]:
        row = model_to_dict(it)
        row.update(summaries[it.id])
        row.update(card_summaries[it.id])
        data.append(row)
    result["items"] = data
    return ok(request, result)


@router.post("/datahub-sourcing")
def saved_datahub_sourcing(payload: SavedDataHubSourcingIn, request: Request,
                           db: Session = Depends(get_db),
                           user: User = Depends(require_permission("product:view"))):
    """Batch-read archived DataHub 1688 offers for visible workbench items; never crawls live."""
    from app.agents.product_selection.market_screening import MarketScreeningService
    from app.agents.product_selection.supplier_comparison import summarize_saved_datahub_1688

    item_ids = sorted(set(int(item_id) for item_id in payload.item_ids))
    try:
        matches = MarketScreeningService(db, user.org_id, user.id).supplier_match(
            item_ids, include_test_data=False)
    except Exception as exc:  # noqa: BLE001 - surface a safe read-only status to the UI
        raise HTTPException(
            status_code=503,
            detail="DataHub 存档货源读取失败；未执行实时爬取，也未写入数据。",
        ) from exc
    return ok(request, summarize_saved_datahub_1688(matches))


@router.get("/competition-analysis")
def competition_analysis(request: Request,
                         market: str = Query("US", min_length=2, max_length=40),
                         category: str | None = Query(None, max_length=200),
                         keyword: str | None = Query(None, max_length=120),
                         run_id: int | None = Query(None, ge=1),
                         max_items: int = Query(500, ge=1, le=2000),
                         include_test_data: bool = False,
                         db: Session = Depends(get_db),
                         user: User = Depends(require_permission("product:view"))):
    """Read-only competitor report from this organization's saved ASINs and snapshots.

    No live marketplace crawl is performed. Test/demo records are excluded by default.
    """
    from app.agents.product_selection.market_screening import MarketScreeningService
    from app.models.selection_pipeline import SelectionItem as _SelectionItem

    svc = MarketScreeningService(db, user.org_id, user.id)
    scan = svc.market_scan(
        market=market, category=category, keyword=keyword, run_id=run_id,
        max_items=max_items, include_test_data=include_test_data)
    item_ids = scan["item_ids"]
    # Keyword narrows the target rows, not their peer universe: comparison peers
    # remain other saved listings in the same market/category/currency sample.
    comparison_scan = (scan if not (keyword or "").strip() else svc.market_scan(
        market=market, category=category, run_id=run_id,
        max_items=max_items, include_test_data=include_test_data))
    comparison_ids = (list(dict.fromkeys(comparison_scan["item_ids"] + item_ids))
                      if item_ids else [])
    analysis = svc.competition_analysis(
        item_ids, comparison_item_ids=comparison_ids)["competition_analysis"]
    rows = (db.query(_SelectionItem)
            .filter(_SelectionItem.org_id == user.org_id,
                    _SelectionItem.id.in_(item_ids))
            .all()) if item_ids else []
    by_id = {int(row.id): row for row in rows}
    scan_flags = {int(row["item_id"]): bool(row.get("contains_test_data"))
                  for row in scan.get("items", [])}
    item_rows = []
    for item_id in item_ids:
        item = by_id.get(int(item_id))
        if item is None:
            continue
        item_rows.append({
            "item_id": int(item.id),
            "run_id": int(item.run_id) if item.run_id is not None else None,
            "market": item.market,
            "asin": item.asin,
            "parent_asin": item.parent_asin,
            "title": item.title,
            "brand": item.brand,
            "category": item.category,
            "price": float(item.price) if item.price is not None else None,
            "currency": item.currency,
            "fulfillment": item.fulfillment,
            "monthly_bought": {
                "source_text": item.monthly_bought_text,
                "low": item.monthly_bought_low,
                "high": item.monthly_bought_high,
                "is_exact_sales": False,
            },
            "rank": item.rank,
            "rank_category": item.rank_category,
            "source": item.source,
            "data_source": item.data_source,
            "collected_at": item.collected_at.isoformat() if item.collected_at else None,
            "bucket": item.bucket,
            "stage": item.stage,
            "contains_test_data": scan_flags.get(int(item.id), False),
            "competition": analysis["by_item"].get(str(item.id), {}),
        })
    return ok(request, {
        "scope": scan["market_scan"],
        "count": len(item_rows),
        "comparison_universe_count": len(comparison_ids),
        "category_summary": analysis["category_summary"],
        "method": analysis["method"],
        "limitation": analysis["limitation"],
        "items": item_rows,
    })


@router.get("/items/{item_id}")
def item_detail(item_id: int, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_permission("product:view"))):
    svc = SelectionService(db, user.org_id, user.id)
    detail = svc.detail(item_id)
    if not detail:
        raise HTTPException(status_code=404, detail="商品不存在")
    return ok(request, detail)


@router.post("/items/{item_id}/offers")
def add_offer(item_id: int, payload: OfferIn, request: Request, db: Session = Depends(get_db),
              user: User = Depends(require_button_permission("button:product_selection_workbench:manage_selection", "selection:manage"))):
    svc = SelectionService(db, user.org_id, user.id)
    try:
        offer = svc.add_offer(item_id, payload.model_dump())
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return ok(request, model_to_dict(offer),
              "货源已登记" if offer.spec_matched and offer.is_comparable
              else "货源已登记，但规格未确认，已生成待确认事项")


@router.post("/items/{item_id}/offers/{offer_id}/select")
def select_offer(item_id: int, offer_id: int, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_button_permission("button:product_selection_workbench:manage_selection", "selection:manage"))):
    svc = SelectionService(db, user.org_id, user.id)
    try:
        return ok(request, model_to_dict(svc.select_offer(item_id, offer_id)), "已设为采用货源")
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/items/{item_id}/profit")
def compute_profit(item_id: int, payload: ProfitIn2, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_button_permission("button:product_selection_workbench:manage_selection", "selection:manage"))):
    svc = SelectionService(db, user.org_id, user.id)
    try:
        model = svc.compute_profit(item_id, payload.model_dump())
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    msg = ("测算完成：净利率 {:.1%}，{}门槛".format(model.margin or 0,
                                                  "达到" if model.passes_threshold else "低于")
           if model.margin is not None else "测算未完成：存在缺项，已生成待确认事项")
    return ok(request, model_to_dict(model), msg)


@router.post("/items/{item_id}/risks")
def add_risk(item_id: int, payload: RiskIn, request: Request, db: Session = Depends(get_db),
             user: User = Depends(require_button_permission("button:product_selection_workbench:manage_selection", "selection:manage"))):
    svc = SelectionService(db, user.org_id, user.id)
    try:
        check = svc.add_risk_check(item_id, payload.model_dump())
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return ok(request, model_to_dict(check), "风险检查记录已保存（线索，不是法律结论）")


@router.post("/items/{item_id}/decision")
def decide(item_id: int, payload: DecideIn, request: Request, db: Session = Depends(get_db),
           user: User = Depends(require_button_permission("button:product_selection_workbench:review_selection", "selection:review"))):
    svc = SelectionService(db, user.org_id, user.id)
    try:
        result = svc.decide(item_id, payload.decision, payload.reason,
                            operator_name=getattr(user, "username", None))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(request, result, "决策已记录")


@router.post("/items/{item_id}/recheck")
def recheck(item_id: int, payload: RecheckIn, request: Request, db: Session = Depends(get_db),
            user: User = Depends(require_button_permission("button:product_selection_workbench:manage_selection", "selection:manage"))):
    svc = SelectionService(db, user.org_id, user.id)
    try:
        return ok(request, svc.recheck(item_id, payload.new_price), "已按新售价生成复查判断")
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/questions")
def list_questions(request: Request, status: str = "OPEN", run_id: int | None = None,
                   db: Session = Depends(get_db),
                   user: User = Depends(require_permission("product:view"))):
    svc = SelectionService(db, user.org_id, user.id)
    return ok(request, svc.list_questions(status=status, run_id=run_id))


@router.post("/questions/{qid}/resolve")
def resolve_question(qid: int, payload: ResolveIn, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_button_permission("button:product_selection_workbench:manage_selection", "selection:manage"))):
    svc = SelectionService(db, user.org_id, user.id)
    try:
        q = svc.resolve_question(qid, payload.answer, payload.waived)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(request, model_to_dict(q), "待确认事项已关闭")


class ItemIn(BaseModel):
    run_id: int | None = None
    market: str = "US"
    asin: str
    parent_asin: str | None = None
    variant_role: str = "STANDALONE"
    variant_confirmed: bool = True
    url: str | None = None
    title: str | None = None
    main_image_url: str | None = None
    brand: str | None = None
    category: str | None = None
    listing_date: str | None = None
    price: float | None = None
    currency: str = "USD"
    fulfillment: str | None = None
    monthly_bought_text: str | None = None
    monthly_bought_low: int | None = None
    monthly_bought_high: int | None = None
    rank: int | None = None
    rank_category: str | None = None
    contains_test_data: bool = False
    test_fields: list[str] = []


#: 采集必须拿到的关键字段 —— 缺了就进「待确认」，不拿 0 / 估算值冒充。
_REQUIRED_CRAWL_FIELDS = ("listing_date", "price", "fulfillment", "monthly_bought_low")
_REQUIRED_CRAWL_CODES = {
    "listing_date": "MISSING_LISTING_DATE",
    "price": "MISSING_PRICE",
    "fulfillment": "MISSING_FULFILLMENT",
    "monthly_bought_low": "VARIANT_OWNERSHIP",
}


def _missing_crawl_fields(item) -> list[str]:
    """列出这个商品还缺哪些关键采集字段。"""
    return [f for f in _REQUIRED_CRAWL_FIELDS if getattr(item, f) in (None, "")]


def _reclassify_after_update(db, item, svc) -> list[str]:
    """补采到字段后，重新判定条目状态。

    背景：条目第一次入库时因为缺字段进了「待确认（PENDING）」并自动生成问题。
    后来补采拿到了这些字段，如果不重新判定，条目会**永远**卡在待确认里 ——
    工作台看上去就像「数据永远补不齐」。

    这里只处理还在采集阶段（CRAWLED / FILTERED）的条目，
    已经进入采购/报价/风控阶段的条目不动（那是人在推进的流程）。
    已经被人工答复过的问题也不动，只关掉仍为 OPEN 的自动问题。
    """
    from datetime import datetime, timezone

    from app.models.selection_pipeline import SelectionQuestion

    if item.stage not in ("CRAWLED", "FILTERED"):
        return []
    missing = _missing_crawl_fields(item)
    closed: list[str] = []
    now = datetime.now(timezone.utc)
    for field in _REQUIRED_CRAWL_FIELDS:
        if field in missing:
            continue
        code = _REQUIRED_CRAWL_CODES[field]
        q = (db.query(SelectionQuestion)
             .filter(SelectionQuestion.item_id == item.id,
                     SelectionQuestion.code == code,
                     SelectionQuestion.status == "OPEN").first())
        if q is None:
            continue
        q.status = "RESOLVED"
        q.answer = "字段已由采集补齐"
        q.resolved_at = now
        closed.append(code)
    if not missing:
        if item.bucket == "PENDING":
            item.bucket = "CANDIDATE"
        if item.stage == "FILTERED":
            item.stage = "CRAWLED"
        item.uncertainty_reason = None
    else:
        item.bucket = "PENDING"
        item.stage = "FILTERED"
        item.uncertainty_reason = "采集字段缺失：" + "、".join(missing)
    return closed


@router.post("/items")
def ingest_item(payload: ItemIn, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_button_permission("button:product_selection_workbench:manage_selection", "selection:manage"))):
    """采集结果入库（按站点 + ASIN 去重）。缺失字段保留 None，不填空值伪装。"""
    from datetime import date as _date

    from app.models.selection_pipeline import SelectionItem as _Item
    data = payload.model_dump()
    listing_date = data.pop("listing_date", None)
    existing = (db.query(_Item)
                .filter(_Item.org_id == user.org_id, _Item.asin == payload.asin,
                        _Item.market == payload.market).first())
    if existing:
        for k, v in data.items():
            if v is not None and hasattr(existing, k):
                setattr(existing, k, v)
        existing.listing_date = _date.fromisoformat(listing_date) if listing_date else existing.listing_date
        existing.updated_by = user.id
        # 补采到关键字段后要重新判定：否则条目会永远卡在「待确认」里。
        svc = SelectionService(db, user.org_id, user.id)
        closed = _reclassify_after_update(db, existing, svc)
        db.commit()
        db.refresh(existing)
        note = "商品已存在，按 ASIN 更新采集字段"
        if closed:
            note += f"；已补齐并关闭待确认项：{'、'.join(closed)}"
        return ok(request, model_to_dict(existing), note)

    item = _Item(org_id=user.org_id, created_by=user.id,
                 listing_date=_date.fromisoformat(listing_date) if listing_date else None,
                 stage="CRAWLED", bucket="CANDIDATE", ai_advice=None, **{
                     k: v for k, v in data.items() if hasattr(_Item, k)})
    db.add(item)
    db.commit()
    db.refresh(item)
    # 关键字段缺失 → 直接进待确认，而不是当成合格候选
    missing = _missing_crawl_fields(item)
    if missing:
        svc = SelectionService(db, user.org_id, user.id)
        for f in missing:
            svc._raise_question(item.id, "FILTERED", _REQUIRED_CRAWL_CODES[f])
        item.bucket = "PENDING"
        item.stage = "FILTERED"
        item.uncertainty_reason = "采集字段缺失：" + "、".join(missing)
        db.commit()
        db.refresh(item)
    return ok(request, model_to_dict(item), "商品已入库")


@router.get("/items/{item_id}/snapshots")
def item_snapshots(item_id: int, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_permission("product:view"))):
    from app.models.selection_pipeline import SelectionSnapshot as _Snap
    rows = (db.query(_Snap).filter(_Snap.org_id == user.org_id, _Snap.item_id == item_id)
            .order_by(_Snap.snapshot_date.asc()).all())
    return ok(request, {
        "snapshots": [model_to_dict(r) for r in rows],
        "notice": "每日快照只形成对应指标的历史；相邻两天滚动购买量的差值不能推算精确当日销量（DT-02）。",
    })
