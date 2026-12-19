"""智能 BI 与驾驶舱域。"""
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, Boolean, Float, JSON
from app.models.base import OrgBase, utcnow


class Dashboard(OrgBase):
    __tablename__ = "dashboards"
    name = Column(String(300), nullable=False)
    description = Column(Text, nullable=True)
    status = Column(String(50), default="DRAFT", nullable=False)  # DRAFT|PUBLISHED（草稿|已发布）
    layout = Column(JSON, nullable=True)  # 草稿布局
    published_layout = Column(JSON, nullable=True)  # 快照
    version = Column(Integer, default=1, nullable=False)


class DashboardVersion(OrgBase):
    __tablename__ = "dashboard_versions"
    dashboard_id = Column(Integer, ForeignKey("dashboards.id"), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    layout_snapshot = Column(JSON, nullable=True)
    published_by = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class DashboardCard(OrgBase):
    __tablename__ = "dashboard_cards"
    dashboard_id = Column(Integer, ForeignKey("dashboards.id"), nullable=False, index=True)
    card_type = Column(String(100), nullable=False)
    title = Column(String(300), nullable=False)
    config = Column(JSON, nullable=True)
    position_x = Column(Integer, default=0, nullable=False)
    position_y = Column(Integer, default=0, nullable=False)
    width = Column(Integer, default=6, nullable=False)
    height = Column(Integer, default=4, nullable=False)


class BiConversation(OrgBase):
    __tablename__ = "bi_conversations"
    title = Column(String(500), nullable=True)
    status = Column(String(50), default="ACTIVE", nullable=False)


class BiConversationTurn(OrgBase):
    __tablename__ = "bi_conversation_turns"
    conversation_id = Column(Integer, ForeignKey("bi_conversations.id"), nullable=False, index=True)
    role = Column(String(20), nullable=False)  # USER|ASSISTANT（用户|助手）
    content = Column(Text, nullable=False)
    intent = Column(String(100), nullable=True)
    query_plan = Column(JSON, nullable=True)
    result_summary = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class BiQueryLog(OrgBase):
    __tablename__ = "bi_query_logs"
    question = Column(Text, nullable=False)
    intent = Column(String(100), nullable=True)
    sql_text = Column(Text, nullable=True)
    row_count = Column(Integer, nullable=True)
    latency_ms = Column(Integer, nullable=True)
    success = Column(Boolean, default=True, nullable=False)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class BiMetricDefinition(OrgBase):
    __tablename__ = "bi_metric_definitions"
    metric_code = Column(String(100), nullable=False)
    metric_name = Column(String(300), nullable=False)
    description = Column(Text, nullable=True)
    formula = Column(Text, nullable=True)
    unit = Column(String(50), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    # 平台与展示规则：口径与呈现分离，查询仍走统一的只读 SQL 链路。
    platform_code = Column(String(40), nullable=True)
    display_rule = Column(JSON, nullable=True)


class BiMetricBinding(OrgBase):
    """指标数据绑定：REST / MCP / SIMULATION 三类接入方式。"""
    __tablename__ = "bi_metric_bindings"
    metric_code = Column(String(100), nullable=False, index=True)
    mode = Column(String(20), nullable=False)          # REST|MCP|SIMULATION
    endpoint = Column(String(1000), nullable=True)       # REST 地址或模拟应用编码
    method = Column(String(10), default="GET", nullable=False)
    auth_ref = Column(String(200), nullable=True)        # 只存凭据引用，不存明文
    params = Column(JSON, nullable=True)
    body_template = Column(JSON, nullable=True)
    response_path = Column(String(200), nullable=True)   # a.b.c 形式取值路径
    schedule = Column(String(100), nullable=True)        # cron 表达式；空 = 只手动同步
    enabled = Column(Boolean, default=True, nullable=False)


class BiMetricPoint(OrgBase):
    """指标数据点：按指标 + 日期唯一，覆盖写不重复。"""
    __tablename__ = "bi_metric_points"
    metric_code = Column(String(100), nullable=False, index=True)
    point_date = Column(String(10), nullable=False)      # YYYY-MM-DD
    value = Column(Float, nullable=False)
    source = Column(String(40), default="MANUAL", nullable=False)


class BiTrainedSql(OrgBase):
    """训练 SQL 样例（问题 → 只读 SQL）。

    问数时确定性规则覆盖不到的问题会用它做匹配；命中的 SQL 仍要过
    ``sql_guard`` 的只读校验，所以这里存的也必须是只读 SQL。
    """
    __tablename__ = "bi_trained_sqls"
    question = Column(String(500), nullable=False)
    sql = Column(Text, nullable=False)
    description = Column(Text, nullable=True)
    chart_type = Column(String(30), default="table", nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)


class BiSimulationApp(OrgBase):
    """模拟应用系统：发布一个可测试的接口，返回显式配置的响应。"""
    __tablename__ = "bi_simulation_apps"
    app_code = Column(String(100), nullable=False, index=True)
    name = Column(String(300), nullable=True)
    description = Column(Text, nullable=True)
    return_mode = Column(String(20), default="STATIC", nullable=False)  # STATIC|TEMPLATE
    response_payload = Column(JSON, nullable=True)
    enabled = Column(Boolean, default=True, nullable=False)
