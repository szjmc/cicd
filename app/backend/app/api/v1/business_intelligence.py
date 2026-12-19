"""M2 智能 BI 驾驶舱 + M3 智能问数 API."""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agents.business_intelligence.service import BusinessIntelligenceService
from app.agents.dashboard.service import CARD_TYPES, DashboardService
from app.core.deps import require_button_permission, require_permission
from app.infrastructure.database.session import get_db
from app.models.bi import BiConversation, BiMetricDefinition, BiQueryLog
from app.models.user import User
from app.utils.response import model_to_dict, ok

router = APIRouter(tags=["M2-dashboard", "M3-business-intelligence"])


# ---------------- M3 智能问数 ----------------
class AskIn(BaseModel):
    question: str = Field(min_length=1)
    conversation_id: int | None = None


class RememberIn(BaseModel):
    conversation_id: int
    role: str = "USER"
    content: str
    intent: str | None = None


@router.post("/bi/ask")
def ask(payload: AskIn, request: Request, db: Session = Depends(get_db),
        user: User = Depends(require_permission("bi:query:view"))):
    svc = BusinessIntelligenceService(db, user.org_id, user.id)
    result = svc.answer_query(payload.question, payload.conversation_id)
    return ok(request, result)


@router.get("/bi/conversations")
def bi_conversations(request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_permission("bi:query:view"))):
    rows = db.query(BiConversation).filter(BiConversation.org_id == user.org_id).order_by(
        BiConversation.id.desc()).limit(50).all()
    return ok(request, [model_to_dict(r) for r in rows])


@router.get("/bi/conversations/{cid}")
def bi_conversation(cid: int, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_permission("bi:query:view"))):
    svc = BusinessIntelligenceService(db, user.org_id, user.id)
    conv = db.query(BiConversation).filter(BiConversation.id == cid,
                                           BiConversation.org_id == user.org_id).first()
    if not conv:
        raise HTTPException(status_code=404, detail="会话不存在")
    return ok(request, {"conversation": model_to_dict(conv), "turns": svc.recall(cid, limit=50)})


@router.post("/bi/remember")
def bi_remember(payload: RememberIn, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_permission("bi:query:view"))):
    svc = BusinessIntelligenceService(db, user.org_id, user.id)
    try:
        return ok(request, svc.remember(payload.conversation_id, payload.role, payload.content, payload.intent))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/bi/sql-logs")
def sql_logs(request: Request, limit: int = 50, db: Session = Depends(get_db),
             user: User = Depends(require_permission("bi:query:sql"))):
    rows = db.query(BiQueryLog).filter(BiQueryLog.org_id == user.org_id).order_by(
        BiQueryLog.id.desc()).limit(limit).all()
    return ok(request, [model_to_dict(r) for r in rows])


@router.get("/bi/metrics")
def metrics(request: Request, db: Session = Depends(get_db),
            user: User = Depends(require_permission("bi:query:view"))):
    rows = db.query(BiMetricDefinition).filter(BiMetricDefinition.org_id == user.org_id).all()
    return ok(request, [model_to_dict(r) for r in rows])


# 内置指标复用已校验的 BI 查询链路（只读 + 组织隔离 + 表白名单 + SQL 审计）；
# 自定义指标没有 SQL 模板时只读取已有数据点，不另造一套查询口径。
METRIC_QUESTION_TEMPLATES = {
    "sales_amount": "最近{days}天销售趋势如何？",
    "order_count": "最近{days}天订单量是多少？",
    "units_sold": "最近{days}天销量最高的商品有哪些？",
    "gross_profit": "最近{days}天利润情况如何？",
    "inventory_on_hand": "库存汇总情况？",
    "low_stock_sku": "哪些SKU库存不足？",
}


@router.get("/bi/metrics/{metric_code}/data")
def metric_data(metric_code: str, request: Request, days: int = Query(default=30, ge=1, le=365),
                db: Session = Depends(get_db),
                user: User = Depends(require_permission("bi:query:view"))):
    """按指标取真实数值：返回口径定义 + 实际执行的问题 + 查询结果。"""
    definition = db.query(BiMetricDefinition).filter(
        BiMetricDefinition.org_id == user.org_id,
        BiMetricDefinition.metric_code == metric_code).first()
    if not definition:
        raise HTTPException(status_code=404, detail="指标不存在")
    template = METRIC_QUESTION_TEMPLATES.get(metric_code)
    if not template:
        # 自定义指标不一定对应订单/库存 SQL 模板；如果已有沉淀的数据点，
        # 将其作为只读时间序列返回，不能为了消除 400 而伪造 BI 查询结果。
        from datetime import date, timedelta

        from app.agents.business_intelligence.metrics import list_points

        today = date.today()
        cutoff = today - timedelta(days=days - 1)
        points = list_points(db, user.org_id, metric_code, limit=1000)
        rows = []
        for point in points:
            try:
                point_day = date.fromisoformat(str(point.point_date))
            except (TypeError, ValueError):
                continue
            if cutoff <= point_day <= today:
                rows.append({"d": str(point.point_date), "value": point.value,
                             "source": point.source})
        rows.sort(key=lambda row: row["d"])
        question = f"已沉淀指标数据点（最近{days}天）"
        return ok(request, {
            "metric_code": metric_code,
            "metric_name": definition.metric_name,
            "formula": definition.formula,
            "unit": definition.unit,
            "days": days,
            "question": question,
            "result": {
                "rows": rows,
                "columns": ["d", "value", "source"],
                "row_count": len(rows),
                "answer": "展示该指标已存储的数据点，不执行额外 SQL，也不补造缺失值。",
                "sql": None,
                "intent": {"intent": "metric_points"},
                "parsed": {"time_range": {"label": f"最近{days}天"}},
                "source": "STORED_METRIC_POINTS",
            },
        })
    question = template.format(days=days)
    svc = BusinessIntelligenceService(db, user.org_id, user.id)
    result = svc.answer_query(question)
    return ok(request, {
        "metric_code": metric_code,
        "metric_name": definition.metric_name,
        "formula": definition.formula,
        "unit": definition.unit,
        "days": days,
        "question": question,
        "result": result,
    })


# ---------------- 指标管理 / 数据绑定 / 模拟应用系统 ----------------
class MetricIn(BaseModel):
    metric_code: str
    metric_name: str
    description: str | None = None
    formula: str | None = None
    unit: str | None = None
    platform_code: str | None = None
    display_rule: dict | None = None
    is_active: bool = True


class MetricUpdateIn(BaseModel):
    metric_name: str | None = None
    description: str | None = None
    formula: str | None = None
    unit: str | None = None
    platform_code: str | None = None
    display_rule: dict | None = None
    is_active: bool | None = None


class BindingIn(BaseModel):
    mode: str
    endpoint: str | None = None
    method: str = "GET"
    auth_ref: str | None = None
    params: dict | None = None
    body_template: dict | None = None
    response_path: str | None = None
    schedule: str | None = None
    enabled: bool = True


class PointIn(BaseModel):
    point_date: str
    value: float
    source: str = "MANUAL"


class CardDescribeIn(BaseModel):
    card_type: str
    days: int = 30
    config: dict | None = None


class SimulationIn(BaseModel):
    app_code: str
    name: str | None = None
    description: str | None = None
    return_mode: str = "STATIC"
    response_payload: dict | list | None = None
    enabled: bool = True


def _metric_error(exc: ValueError) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


@router.post("/bi/metrics")
def create_metric(payload: MetricIn, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_button_permission("button:bi_metrics:manage_metrics", "bi:query:manage"))):
    """新建指标定义（自定义代码、平台与展示规则）。"""
    from app.agents.business_intelligence.metrics import MetricError, create_metric as svc_create
    try:
        row = svc_create(db, user.org_id, payload.model_dump(), user.id)
    except MetricError as exc:
        raise _metric_error(exc)
    return ok(request, model_to_dict(row), "指标已创建")


@router.put("/bi/metrics/{metric_code}")
def update_metric(metric_code: str, payload: MetricUpdateIn, request: Request,
                  db: Session = Depends(get_db),
                  user: User = Depends(require_button_permission("button:bi_metrics:manage_metrics", "bi:query:manage"))):
    """修改指标定义。"""
    from app.agents.business_intelligence.metrics import MetricError, update_metric as svc_update
    try:
        row = svc_update(db, user.org_id, metric_code, payload.model_dump(exclude_none=True), user.id)
    except MetricError as exc:
        raise _metric_error(exc)
    return ok(request, model_to_dict(row), "指标已更新")


@router.delete("/bi/metrics/{metric_code}")
def delete_metric(metric_code: str, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_button_permission("button:bi_metrics:manage_metrics", "bi:query:manage"))):
    """删除指标定义及其绑定与数据点。"""
    from app.agents.business_intelligence.metrics import MetricError, delete_metric as svc_delete
    try:
        result = svc_delete(db, user.org_id, metric_code)
    except MetricError as exc:
        raise _metric_error(exc)
    return ok(request, result, "指标已删除")


@router.get("/bi/metrics/{metric_code}/bindings")
def list_bindings(metric_code: str, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_permission("bi:query:view"))):
    """列出指标的数据绑定（REST / MCP / SIMULATION）。"""
    from app.agents.business_intelligence.metrics import list_bindings as svc_list
    return ok(request, [model_to_dict(b) for b in svc_list(db, user.org_id, metric_code)])


@router.put("/bi/metrics/{metric_code}/bindings")
def upsert_binding(metric_code: str, payload: BindingIn, request: Request,
                   db: Session = Depends(get_db),
                   user: User = Depends(require_button_permission("button:bi_metrics:manage_metrics", "bi:query:manage"))):
    """新增或更新指标的数据绑定。"""
    from app.agents.business_intelligence.metrics import MetricError, upsert_binding as svc_upsert
    try:
        row = svc_upsert(db, user.org_id, metric_code, payload.model_dump(), user.id)
    except MetricError as exc:
        raise _metric_error(exc)
    return ok(request, model_to_dict(row), "绑定已保存")


@router.delete("/bi/metric-bindings/{binding_id}")
def delete_binding(binding_id: int, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_button_permission("button:bi_metrics:manage_metrics", "bi:query:manage"))):
    """删除一条指标绑定。"""
    from app.agents.business_intelligence.metrics import MetricError, delete_binding as svc_delete
    try:
        result = svc_delete(db, user.org_id, binding_id)
    except MetricError as exc:
        raise _metric_error(exc)
    return ok(request, result, "绑定已删除")


@router.get("/bi/metrics/{metric_code}/points")
def list_points(metric_code: str, request: Request, limit: int = Query(default=200, ge=1, le=1000),
                db: Session = Depends(get_db),
                user: User = Depends(require_permission("bi:query:view"))):
    """列出指标沉淀的数据点。"""
    from app.agents.business_intelligence.metrics import list_points as svc_list
    return ok(request, [model_to_dict(p) for p in svc_list(db, user.org_id, metric_code, limit)])


@router.post("/bi/metrics/{metric_code}/points")
def create_point(metric_code: str, payload: PointIn, request: Request,
                 db: Session = Depends(get_db),
                 user: User = Depends(require_button_permission("button:bi_metrics:manage_metrics", "bi:query:manage"))):
    """手动写入一个指标数据点（同日覆盖，不重复）。"""
    from app.agents.business_intelligence.metrics import MetricError, record_point
    try:
        row = record_point(db, user.org_id, metric_code, payload.point_date, payload.value,
                           payload.source, user.id)
    except MetricError as exc:
        raise _metric_error(exc)
    return ok(request, model_to_dict(row), "数据点已记录")


@router.post("/bi/metrics/{metric_code}/sync")
def sync_metric(metric_code: str, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_button_permission("button:bi_metrics:manage_metrics", "bi:query:manage"))):
    """手动同步指标数据；取不到就一条都不写，不假装成功。"""
    from app.agents.business_intelligence.metrics import MetricError, sync_metric as svc_sync
    try:
        result = svc_sync(db, user.org_id, metric_code, user.id)
    except MetricError as exc:
        raise _metric_error(exc)
    return ok(request, result)


# ---------------- 指标同步清单（指标 / 平台 / 最新值 / 状态 / 更新时间） ----------------
@router.get("/bi/metrics/sync-list")
def metric_sync_list(request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_permission("bi:query:view"))):
    """
    指标同步清单。

    每个指标一行：平台、最新值、状态（已同步 / 未同步 / 同步失败）、更新时间。
    「状态」只反映**真实发生过什么**，不会把没同步过的指标标成已同步。
    """
    from app.agents.business_intelligence.metrics import list_bindings, list_metrics, list_points
    rows = []
    for metric in list_metrics(db, user.org_id):
        bindings = list_bindings(db, user.org_id, metric.metric_code)
        enabled = [b for b in bindings if b.enabled]
        points = list_points(db, user.org_id, metric.metric_code, limit=1)
        latest = points[0] if points else None
        if not enabled:
            status = "NOT_BOUND"
        elif latest is None:
            status = "NOT_SYNCED"
        else:
            status = "SYNCED"
        # 平台来自绑定参数（绑定才是「这个指标从哪个平台取数」的真实来源）
        platforms = sorted({str((b.params or {}).get("platform"))
                            for b in enabled if (b.params or {}).get("platform")})
        rows.append({
            "metric_code": metric.metric_code,
            "metric_name": metric.metric_name,
            "platform_code": metric.platform_code or (", ".join(platforms) or None),
            "platforms": platforms,
            "unit": metric.unit,
            "latest_value": latest.value if latest else None,
            "latest_date": latest.point_date if latest else None,
            "status": status,
            "updated_at": (latest.created_at.isoformat() if latest and latest.created_at else None),
            "binding_count": len(bindings),
            "enabled_binding_count": len(enabled),
            "modes": sorted({b.mode for b in enabled}),
        })
    return ok(request, rows, "状态只反映真实同步记录；未绑定或未同步的指标不会被标成已同步。")


# ---------------- 训练 SQL 分支（Vanna 式，仍受只读校验约束） ----------------
class TrainedSqlIn(BaseModel):
    question: str
    sql: str
    description: str | None = None
    chart_type: str = "table"
    is_active: bool = True


class TrainedSqlUpdateIn(BaseModel):
    question: str | None = None
    sql: str | None = None
    description: str | None = None
    chart_type: str | None = None
    is_active: bool | None = None


@router.get("/bi/trained-sqls")
def list_trained_sqls(request: Request, db: Session = Depends(get_db),
                      user: User = Depends(require_permission("bi:query:view"))):
    """列出训练 SQL 样例。"""
    from app.agents.business_intelligence.trained_sql import list_examples
    return ok(request, [model_to_dict(e) for e in list_examples(db, user.org_id, only_active=False)])


@router.post("/bi/trained-sqls")
def create_trained_sql(payload: TrainedSqlIn, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(require_button_permission("button:bi_metrics:manage_metrics", "bi:query:manage"))):
    """新增训练 SQL 样例；SQL 必须先通过只读校验。"""
    from app.agents.business_intelligence.trained_sql import (
        TrainedSqlError, create_example,
    )
    try:
        row = create_example(db, user.org_id, payload.model_dump(), user.id)
    except TrainedSqlError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(request, model_to_dict(row), "训练样例已保存")


@router.put("/bi/trained-sqls/{example_id}")
def update_trained_sql(example_id: int, payload: TrainedSqlUpdateIn, request: Request,
                       db: Session = Depends(get_db),
                       user: User = Depends(require_button_permission("button:bi_metrics:manage_metrics", "bi:query:manage"))):
    """修改训练 SQL 样例。"""
    from app.agents.business_intelligence.trained_sql import (
        TrainedSqlError, update_example,
    )
    try:
        row = update_example(db, user.org_id, example_id,
                             payload.model_dump(exclude_none=True), user.id)
    except TrainedSqlError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(request, model_to_dict(row), "训练样例已更新")


@router.delete("/bi/trained-sqls/{example_id}")
def delete_trained_sql(example_id: int, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(require_button_permission("button:bi_metrics:manage_metrics", "bi:query:manage"))):
    """删除训练 SQL 样例。"""
    from app.agents.business_intelligence.trained_sql import (
        TrainedSqlError, delete_example,
    )
    try:
        result = delete_example(db, user.org_id, example_id)
    except TrainedSqlError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(request, result, "训练样例已删除")


@router.post("/bi/trained-sqls/run")
def run_trained_sql(payload: dict, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_button_permission("button:bi_metrics:manage_metrics", "bi:query:view"))):
    """用训练 SQL 分支执行一次查询（未命中就明确说未命中）。"""
    from app.agents.business_intelligence.trained_sql import run_trained_query
    question = str(payload.get("question") or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="question 必填")
    return ok(request, run_trained_query(db, user.org_id, question))


@router.get("/bi/simulations")
def list_simulations(request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_permission("bi:query:view"))):
    """列出模拟应用。"""
    from app.agents.business_intelligence.metrics import list_simulations as svc_list
    return ok(request, [model_to_dict(a) for a in svc_list(db, user.org_id)])


@router.put("/bi/simulations")
def upsert_simulation(payload: SimulationIn, request: Request, db: Session = Depends(get_db),
                      user: User = Depends(require_button_permission("button:bi_metrics:manage_metrics", "bi:query:manage"))):
    """新增或更新模拟应用（必须显式给出返回值）。"""
    from app.agents.business_intelligence.metrics import MetricError, upsert_simulation as svc_upsert
    try:
        row = svc_upsert(db, user.org_id, payload.model_dump(), user.id)
    except MetricError as exc:
        raise _metric_error(exc)
    return ok(request, model_to_dict(row), "模拟应用已保存")


@router.delete("/bi/simulations/{app_code}")
def delete_simulation(app_code: str, request: Request, db: Session = Depends(get_db),
                      user: User = Depends(require_button_permission("button:bi_metrics:manage_metrics", "bi:query:manage"))):
    """删除模拟应用。"""
    from app.agents.business_intelligence.metrics import MetricError, delete_simulation as svc_delete
    try:
        result = svc_delete(db, user.org_id, app_code)
    except MetricError as exc:
        raise _metric_error(exc)
    return ok(request, result, "模拟应用已删除")


@router.post("/bi/simulations/{app_code}/test")
def test_simulation(app_code: str, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_button_permission("button:bi_metrics:manage_metrics", "bi:query:manage"))):
    """测试模拟应用的返回值（只回显已配置的响应，不做真实调用）。"""
    from app.agents.business_intelligence.metrics import MetricError, test_simulation as svc_test
    try:
        result = svc_test(db, user.org_id, app_code)
    except MetricError as exc:
        raise _metric_error(exc)
    return ok(request, result)


@router.get("/bi/quick-questions")
def quick_questions(request: Request, user: User = Depends(require_permission("bi:query:view"))):
    return ok(request, [
        "今天的销售额是多少？", "最近30天销量最高的商品有哪些？", "哪个平台订单量最高？",
        "哪些SKU库存不足？", "最近一周销售趋势如何？", "最近30天哪些商品利润最低？",
    ])


# ---------------- M2 驾驶舱 ----------------
class DashCreate(BaseModel):
    name: str
    description: str | None = None


class CardItem(BaseModel):
    card_type: str
    title: str | None = None
    x: int = 0
    y: int = 0
    w: int = 6
    h: int = 4
    config: dict = {}


class CardsIn(BaseModel):
    cards: list[CardItem]


class PlanIn(BaseModel):
    description: str


class RunIn(BaseModel):
    days: int = 30


@router.get("/dashboards/card-types")
def card_types(request: Request, user: User = Depends(require_permission("dashboard:view"))):
    return ok(request, [{"type": k, "name": v} for k, v in CARD_TYPES.items()])


@router.get("/dashboards")
def dashboards(request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_permission("dashboard:view"))):
    svc = DashboardService(db, user.org_id)
    return ok(request, [model_to_dict(d) for d in svc.list_dashboards()])


@router.post("/dashboards")
def create_dashboard(payload: DashCreate, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_button_permission("button:dashboards:manage_dashboard", "dashboard:manage"))):
    svc = DashboardService(db, user.org_id)
    d = svc.create(payload.name, payload.description or "", user.id)
    return ok(request, model_to_dict(d), "驾驶舱草稿已创建")


@router.get("/dashboards/{dashboard_id}")
def dashboard_detail(dashboard_id: int, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_permission("dashboard:view"))):
    from app.models.bi import DashboardCard
    svc = DashboardService(db, user.org_id)
    d = svc.get(dashboard_id)
    if not d:
        raise HTTPException(status_code=404, detail="驾驶舱不存在")
    cards = db.query(DashboardCard).filter(DashboardCard.dashboard_id == d.id).all()
    return ok(request, {"dashboard": model_to_dict(d), "cards": [model_to_dict(c) for c in cards]})


@router.put("/dashboards/{dashboard_id}/cards")
def save_cards(dashboard_id: int, payload: CardsIn, request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_button_permission("button:dashboards:manage_dashboard", "dashboard:manage"))):
    svc = DashboardService(db, user.org_id)
    try:
        d = svc.save_cards(dashboard_id, [c.model_dump() for c in payload.cards], user.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(request, model_to_dict(d), "草稿布局已保存（不影响已发布版本）")


@router.post("/dashboards/plan")
def plan(payload: PlanIn, request: Request, db: Session = Depends(get_db),
         user: User = Depends(require_button_permission("button:dashboards:manage_dashboard", "dashboard:manage"))):
    svc = DashboardService(db, user.org_id)
    return ok(request, svc.plan_from_description(payload.description))


@router.post("/dashboards/{dashboard_id}/publish")
def publish(dashboard_id: int, request: Request, db: Session = Depends(get_db),
            user: User = Depends(require_button_permission("button:dashboards:publish_dashboard", "dashboard:publish"))):
    svc = DashboardService(db, user.org_id)
    try:
        snapshot = svc.publish(dashboard_id, user.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(request, snapshot, "已发布并保存布局快照")


@router.post("/dashboards/cards/describe")
def describe_card(payload: CardDescribeIn, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_permission("dashboard:view"))):
    """
    为一张卡片生成业务解读与分析说明。

    解读基于该卡片**真实查询到的数据**做确定性统计；没有数据就明说没有，
    不会编造一段听起来像模像样的分析。
    """
    svc = DashboardService(db, user.org_id)
    return ok(request, svc.describe_card(payload.card_type, payload.days, payload.config))


@router.get("/dashboards/{dashboard_id}/versions")
def list_versions(dashboard_id: int, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_permission("dashboard:view"))):
    """列出该驾驶舱的历史发布版本。"""
    svc = DashboardService(db, user.org_id)
    try:
        return ok(request, svc.list_versions(dashboard_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/dashboards/{dashboard_id}/versions/{version}/revert")
def revert_version(dashboard_id: int, version: int, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_button_permission("button:dashboards:publish_dashboard", "dashboard:publish"))):
    """回退到历史发布版本（生成新版本号，草稿不受影响）。"""
    svc = DashboardService(db, user.org_id)
    try:
        result = svc.revert_to_version(dashboard_id, version, user.id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return ok(request, result, "已回退到历史版本")


@router.get("/dashboards/{dashboard_id}/run")
def run(dashboard_id: int, request: Request, days: int = 30, db: Session = Depends(get_db),
        user: User = Depends(require_permission("dashboard:view"))):
    from app.models.bi import DashboardCard
    svc = DashboardService(db, user.org_id)
    d = svc.get(dashboard_id)
    if not d:
        raise HTTPException(status_code=404, detail="驾驶舱不存在")
    cards = db.query(DashboardCard).filter(DashboardCard.dashboard_id == d.id).all()
    if not cards:
        return ok(request, {"results": [], "total": 0, "failed": 0, "ok": 0})
    return ok(request, svc.run_cards([{"card_type": c.card_type, "config": c.config} for c in cards], days))


@router.get("/dashboards/{dashboard_id}/display")
def display(dashboard_id: int, request: Request, days: int = 30, db: Session = Depends(get_db),
            user: User = Depends(require_permission("dashboard:view"))):
    """已发布的布局 + 实时数据（数值一律取自最新业务事实）。"""
    svc = DashboardService(db, user.org_id)
    d = svc.get(dashboard_id)
    if not d:
        raise HTTPException(status_code=404, detail="驾驶舱不存在")
    if d.status != "PUBLISHED" or not d.published_layout:
        raise HTTPException(status_code=400, detail="驾驶舱尚未发布，无法进入大屏展示")
    cards = d.published_layout.get("cards", [])
    data = svc.run_cards([{"card_type": c["card_type"], "config": c.get("config")} for c in cards], days)
    return ok(request, {"dashboard": {"id": d.id, "name": d.name, "version": d.version},
                        "layout": cards, **data})
