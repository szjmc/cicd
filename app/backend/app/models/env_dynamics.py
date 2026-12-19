"""动态经营环境分析与智能选品策略调整中心 —— 数据模型。

对应需求《选品模块调整优化》§2~§9：数据来源登记、报告解析事件、动态成本参数、
参数版本与审批、事件驱动重算、多情景模拟、策略版本化。

四条贯穿全表的硬约束（和 `selection_pipeline.py` 同一套口径）：

1. **每条数据都带来源**：`source_id` / `doc_id` / `evidence` 不是装饰字段；没有来源的
   数值不允许进入正式参数（§2「每条数据必须记录来源、采集时间、统计时间…」）。
2. **事实与预测分层**：`claim_type`（FACT / FORECAST / OPINION / UNVERIFIED）+
   `value_type`（ACTUAL / FORECAST / SIMULATED）。预测值只能落在 forecast 层，
   不会覆盖 `ACTUAL` 的正式参数（§3 末段、§8）。
3. **未审批不生效**：`approval_status` 只有 `APPROVED` 且 `is_current` 的参数参与
   「正式」测算；PENDING 的参数仅出现在建议与对比视图里。
4. **未知即未知**：所有数值字段可空；缺项时利润/评分返回 `None`，不按 0 计算（§4 末段）。
"""
from sqlalchemy import (JSON, Boolean, Column, Date, DateTime, Float, ForeignKey, Index,
                        Integer, Numeric, String, Text)

from app.models.base import OrgBase, utcnow

# 数据源类型（§2）
SOURCE_TYPES = ("REPORT", "POLICY", "LOGISTICS_QUOTE", "SUPPLIER_QUOTE", "RAW_MATERIAL",
                "FX", "PLATFORM_FEE", "INTERNAL", "MANUAL_UPLOAD")
# 事件类型（§3 第 2 步「提取变化对象」）
EVENT_TYPES = ("LOGISTICS_RATE", "SUPPLIER_PRICE", "RAW_MATERIAL", "FX", "TARIFF",
               "PLATFORM_FEE", "TRANSIT_TIME", "COMPETITION")
# 声明性质（§3 第 3 步）
CLAIM_TYPES = ("FACT", "FORECAST", "OPINION", "UNVERIFIED")
# 参数值性质（§4）
VALUE_TYPES = ("ACTUAL", "FORECAST", "SIMULATED")
# 审批状态（§8）
APPROVAL_STATUS = ("DRAFT", "PENDING", "APPROVED", "REJECTED", "SUPERSEDED")
# 情景类型（§7）
SCENARIO_TYPES = ("NORMAL", "OPTIMISTIC", "PESSIMISTIC", "EXTREME")


class EnvSource(OrgBase):
    """经营环境数据源登记（§2 数据来源）。

    `credibility` 是**数据源层面的先验可信度**（0~1），用来给事件可信度打底，
    不等于单条事件的可信度——单条事件还要看交叉验证结果。
    """

    __tablename__ = "env_sources"
    name = Column(String(300), nullable=False)
    source_type = Column(String(40), nullable=False)      # SOURCE_TYPES
    publisher = Column(String(300), nullable=True)         # 发布方：船公司/海关/平台/券商
    # 适用地区：国家列表（空 = 不限）
    regions = Column(JSON, nullable=True)
    currency = Column(String(10), nullable=True)
    unit = Column(String(50), nullable=True)
    credibility = Column(Float, nullable=True)             # 0~1，空 = 未评估
    credibility_basis = Column(String(600), nullable=True)  # 为什么给这个分数
    typical_lag_hours = Column(Integer, nullable=True)     # 采集延迟（时效性）
    url = Column(String(600), nullable=True)
    is_official = Column(Boolean, default=False, nullable=False)
    active = Column(Boolean, default=True, nullable=False)
    notes = Column(Text, nullable=True)
    data_source = Column(String(30), default="TEST", nullable=False)


class EnvDocument(OrgBase):
    """上传/登记的分析报告、公告、报价单（§2 人工上传、§9-1 上传报告后提取事件）。"""

    __tablename__ = "env_documents"
    source_id = Column(Integer, ForeignKey("env_sources.id"), nullable=True, index=True)
    title = Column(String(600), nullable=False)
    doc_type = Column(String(40), nullable=False)          # REPORT|POLICY|QUOTE|NOTICE|OTHER
    filename = Column(String(400), nullable=True)
    storage_object_id = Column(Integer, ForeignKey("storage_objects.id"), nullable=True)
    file_url = Column(String(600), nullable=True)
    # 原始正文（解析输入；真实系统里是抽取后的文本，本仓库直接存文本便于复验）
    raw_text = Column(Text, nullable=True)
    text_hash = Column(String(64), nullable=True)
    # 统计口径时间：报告覆盖期 / 报价有效期（§2「统计时间」「有效期」）
    period_start = Column(Date, nullable=True)
    period_end = Column(Date, nullable=True)
    valid_until = Column(Date, nullable=True)
    collected_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    parse_status = Column(String(20), default="PENDING", nullable=False)  # PENDING|PARSED|FAILED
    parse_note = Column(String(600), nullable=True)
    parse_result = Column(JSON, nullable=True)             # 解析出的候选事件原文片段
    parser_version = Column(String(40), nullable=True)
    event_count = Column(Integer, default=0, nullable=False)
    data_source = Column(String(30), default="TEST", nullable=False)
    contains_test_data = Column(Boolean, default=True, nullable=False)


class EnvEvent(OrgBase):
    """结构化经营环境事件（§3 第 6 步）。

    `claim_type` 决定这个事件**能不能**改正式参数：
    FACT + 交叉验证 + 可信度达标 → 可提交审批改 ACTUAL；
    FORECAST / OPINION / UNVERIFIED → 只能进 forecast 层（§3 末段、§8）。
    """

    __tablename__ = "env_events"
    doc_id = Column(Integer, ForeignKey("env_documents.id"), nullable=True, index=True)
    source_id = Column(Integer, ForeignKey("env_sources.id"), nullable=True, index=True)
    event_type = Column(String(40), nullable=False)        # EVENT_TYPES
    # 变化对象：如「中国→美西 40HQ 海运价」「美国 301 关税」「USD/CNY」
    object_name = Column(String(400), nullable=False)
    change_text = Column(Text, nullable=True)              # 原文摘录（可回溯）
    direction = Column(String(10), nullable=True)          # UP|DOWN|FLAT|UNKNOWN
    change_pct = Column(Float, nullable=True)              # 空 = 原文没给幅度，不猜
    change_value = Column(Numeric(18, 6), nullable=True)
    currency = Column(String(10), nullable=True)
    unit = Column(String(50), nullable=True)
    # 适用范围（§3「适用范围」）：空列表 = 原文未限定，按「不限」处理但会记录为宽范围
    apply_countries = Column(JSON, nullable=True)
    apply_markets = Column(JSON, nullable=True)
    apply_categories = Column(JSON, nullable=True)
    apply_channels = Column(JSON, nullable=True)           # FBA|FBM
    apply_routes = Column(JSON, nullable=True)             # 航线
    effective_from = Column(Date, nullable=True)
    effective_to = Column(Date, nullable=True)
    claim_type = Column(String(20), default="UNVERIFIED", nullable=False)
    claim_evidence = Column(String(600), nullable=True)    # 判定依据（命中的词/句式）
    credibility = Column(Float, nullable=True)             # 0~1
    credibility_basis = Column(String(600), nullable=True)
    cross_verified = Column(Boolean, default=False, nullable=False)
    cross_check_note = Column(Text, nullable=True)         # 与哪些独立来源/历史值比对过
    impact_level = Column(String(20), nullable=True)       # LOW|MEDIUM|HIGH
    impact_note = Column(Text, nullable=True)
    affected_item_estimate = Column(Integer, nullable=True)  # 影响范围预筛条数
    # NEW → CONFIRMED（人工确认事实）→ 转参数变更；或 REJECTED
    status = Column(String(20), default="NEW", nullable=False)
    structured_payload = Column(JSON, nullable=True)       # 归一化后的结构化字段
    suggested_param_key = Column(String(120), nullable=True)
    suggested_param_value = Column(Numeric(18, 6), nullable=True)
    data_source = Column(String(30), default="TEST", nullable=False)
    contains_test_data = Column(Boolean, default=True, nullable=False)

    # —— D1（阶段 2 新增列，走 alembic 迁移；上面 status 先保留做双写过渡）——
    # 「事实状态」与「审批状态」两套独立：ACTUAL 不等于 APPROVED
    event_state = Column(String(30), nullable=True)        # ACTUAL|FORECAST|PENDING_VERIFICATION|REJECTED|EXPIRED
    event_approval_status = Column(String(30), nullable=True)  # PENDING_APPROVAL|APPROVED|REJECTED|REVOKED
    source_tier = Column(String(4), nullable=True)         # S1~S5
    credibility_breakdown = Column(JSON, nullable=True)    # 六维打分明细
    verification_gaps = Column(JSON, nullable=True)        # 六种「必须待核实」情形
    require_second_source = Column(Boolean, default=False, nullable=False)
    second_source_ok = Column(Boolean, default=False, nullable=False)
    policy_json = Column(JSON, nullable=True)              # 官方公告 20 项结构化字段
    applicable_ok = Column(Boolean, nullable=True)         # 商品适用性单独判定（与官方真实性分开）
    applicable_note = Column(Text, nullable=True)
    verified_at = Column(DateTime(timezone=True), nullable=True)
    approved_by = Column(Integer, nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    state_changed_at = Column(DateTime(timezone=True), nullable=True)
    version = Column(Integer, default=1, nullable=False)


class CostParameter(OrgBase):
    """动态成本参数（§4）。

    一条记录 = 一个参数的一个版本。同一 `param_key + scope_sig` 只有一条
    `is_current and approval_status == 'APPROVED' and value_type == 'ACTUAL'`。
    """

    __tablename__ = "cost_parameters"
    param_key = Column(String(120), nullable=False, index=True)   # fx_rate|first_leg|...
    scope_sig = Column(String(200), nullable=False, index=True)   # 归一化 scope 签名，便于唯一判定
    country = Column(String(20), nullable=True)
    market = Column(String(20), nullable=True)
    category = Column(String(120), nullable=True)
    channel = Column(String(20), nullable=True)                   # FBA|FBM|AIR|SEA
    route = Column(String(120), nullable=True)
    # 单品级参数（如拿货价）必须按 ASIN 限定，否则会顶掉同类所有商品的成本
    asin = Column(String(30), nullable=True, index=True)
    value = Column(Numeric(18, 6), nullable=True)
    value_text = Column(String(200), nullable=True)               # 非数值参数（如 ad_plan=NONE）
    currency = Column(String(10), nullable=True)
    unit = Column(String(50), nullable=True)
    value_type = Column(String(20), default="ACTUAL", nullable=False)
    source_id = Column(Integer, ForeignKey("env_sources.id"), nullable=True)
    event_id = Column(Integer, ForeignKey("env_events.id"), nullable=True)
    evidence = Column(Text, nullable=True)
    credibility = Column(Float, nullable=True)
    effective_from = Column(Date, nullable=True)
    effective_to = Column(Date, nullable=True)
    version = Column(Integer, default=1, nullable=False)
    approval_status = Column(String(20), default="DRAFT", nullable=False)
    approved_by = Column(Integer, nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    is_current = Column(Boolean, default=False, nullable=False)
    superseded_by = Column(Integer, nullable=True)
    data_source = Column(String(30), default="TEST", nullable=False)
    contains_test_data = Column(Boolean, default=True, nullable=False)


class CostParameterVersion(OrgBase):
    """参数版本历史（§4「当前版本和历史版本」、§8「保存操作人、审批人、时间、理由和证据」）。"""

    __tablename__ = "cost_parameter_versions"
    param_id = Column(Integer, ForeignKey("cost_parameters.id"), nullable=False, index=True)
    param_key = Column(String(120), nullable=False, index=True)
    scope_sig = Column(String(200), nullable=False)
    version = Column(Integer, nullable=False)
    old_value = Column(Numeric(18, 6), nullable=True)
    new_value = Column(Numeric(18, 6), nullable=True)
    old_value_type = Column(String(20), nullable=True)
    new_value_type = Column(String(20), nullable=True)
    change_pct = Column(Float, nullable=True)
    reason = Column(Text, nullable=True)
    evidence = Column(Text, nullable=True)
    source_event_id = Column(Integer, ForeignKey("env_events.id"), nullable=True)
    request_id = Column(Integer, nullable=True)
    operator_id = Column(Integer, nullable=True)
    operator_name = Column(String(120), nullable=True)
    approver_id = Column(Integer, nullable=True)
    approver_name = Column(String(120), nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    data_source = Column(String(30), default="TEST", nullable=False)


class ParamChangeRequest(OrgBase):
    """参数变更申请与审批单（§8）。

    `requested_by_type = AI` 的记录必须带 `evidence` / `credibility` / `impact`；
    人工审批决定与理由不可为空，否则审计链断掉。
    """

    __tablename__ = "param_change_requests"
    event_id = Column(Integer, ForeignKey("env_events.id"), nullable=True, index=True)
    param_key = Column(String(120), nullable=False, index=True)
    scope_sig = Column(String(200), nullable=False)
    scope = Column(JSON, nullable=True)
    old_value = Column(Numeric(18, 6), nullable=True)
    old_param_id = Column(Integer, ForeignKey("cost_parameters.id"), nullable=True)
    proposed_value = Column(Numeric(18, 6), nullable=True)
    proposed_value_type = Column(String(20), default="ACTUAL", nullable=False)
    currency = Column(String(10), nullable=True)
    unit = Column(String(50), nullable=True)
    effective_from = Column(Date, nullable=True)
    requested_by_type = Column(String(10), default="AI", nullable=False)   # AI|HUMAN
    requested_by = Column(Integer, nullable=True)
    requested_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    reason = Column(Text, nullable=True)
    evidence = Column(Text, nullable=True)
    credibility = Column(Float, nullable=True)
    impact = Column(JSON, nullable=True)      # {affected_items, markets, categories, margin_drop_est}
    status = Column(String(20), default="PENDING", nullable=False)
    blocked_reason = Column(String(600), nullable=True)   # 为什么不能直接改正式参数
    decided_by = Column(Integer, nullable=True)
    decided_by_name = Column(String(120), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    decision_note = Column(Text, nullable=True)
    result_param_id = Column(Integer, ForeignKey("cost_parameters.id"), nullable=True)
    data_source = Column(String(30), default="TEST", nullable=False)


class RecalcTask(OrgBase):
    """事件驱动的商品重新计算任务（§6、§9-3/4/7）。

    `scope` 记录命中的国家/站点/类目/渠道，`items` 记录每条商品的重算前后对比，
    `param_versions` 记录本次用的是哪些参数版本——缺它就无法回答「这次重算用的什么参数」。
    """

    __tablename__ = "recalc_tasks"
    trigger_type = Column(String(40), nullable=False)      # EVENT|PARAM_APPROVED|MANUAL|STRATEGY
    trigger_event_id = Column(Integer, ForeignKey("env_events.id"), nullable=True)
    trigger_request_id = Column(Integer, ForeignKey("param_change_requests.id"), nullable=True)
    reason = Column(Text, nullable=True)
    scope = Column(JSON, nullable=True)
    param_versions = Column(JSON, nullable=True)           # [{param_key, version, value, value_type}]
    affected_item_count = Column(Integer, default=0, nullable=False)
    status = Column(String(20), default="RUNNING", nullable=False)  # RUNNING|DONE|FAILED
    items = Column(JSON, nullable=True)      # [{item_id, asin, old_margin, new_margin, ...}]
    below_threshold_count = Column(Integer, default=0, nullable=False)
    started_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    contains_test_data = Column(Boolean, default=True, nullable=False)
    data_source = Column(String(30), default="TEST", nullable=False)

    # —— D1–D7 统一重算（阶段 2 新增列）——
    event_type = Column(String(60), nullable=True)   # RECALC_EVENT_TYPES（8 类）
    event_key = Column(String(200), nullable=True)   # event_type:event_id:mode，幂等键
    mode = Column(String(20), default="ACTUAL", nullable=False)   # ACTUAL|FORECAST
    async_task_id = Column(Integer, ForeignKey("async_tasks.id"), nullable=True)
    affected_product_ids = Column(JSON, nullable=True)
    idempotency_hit = Column(Boolean, default=False, nullable=False)
    paused_at = Column(DateTime(timezone=True), nullable=True)
    attempts = Column(Integer, default=0, nullable=False)

    # 幂等键唯一：同一 (事件类型, 事件, 模式) 只允许一条任务（强制重算复用该行）
    __table_args__ = (Index("uq_recalc_event_key", "event_key", unique=True),)


class ScenarioRun(OrgBase):
    """多情景模拟（§7）。

    `results` 里每个情景都带 `assumptions` / `inputs_source` / `uncertainty`，
    并在整体上标 `SIMULATED`：模拟不是真实经营结果。
    """

    __tablename__ = "scenario_runs"
    item_id = Column(Integer, ForeignKey("selection_items.id"), nullable=True, index=True)
    asin = Column(String(30), nullable=True)
    title = Column(String(600), nullable=True)
    method = Column(String(20), default="BASE", nullable=False)   # BASE|SENSITIVITY|MONTE_CARLO
    base_param_versions = Column(JSON, nullable=True)
    assumptions = Column(JSON, nullable=True)
    results = Column(JSON, nullable=True)
    conclusion = Column(String(600), nullable=True)
    uncertainty = Column(Text, nullable=True)
    inputs_source = Column(Text, nullable=True)
    iterations = Column(Integer, nullable=True)
    seed = Column(Integer, nullable=True)
    value_type = Column(String(20), default="SIMULATED", nullable=False)
    contains_test_data = Column(Boolean, default=True, nullable=False)
    data_source = Column(String(30), default="TEST", nullable=False)


class StrategyProfile(OrgBase):
    """选品/研发策略版本（§5）。

    `business_line` = SELECTION（现有商品选品）| RND（自研商品研发）：
    两条业务线**共享同一套动态经营参数**（都是 cost_parameters），
    但各自保留独立的门槛、权重与硬性阻断规则（§9-9）。
    """

    __tablename__ = "strategy_profiles"
    name = Column(String(300), nullable=False)
    business_line = Column(String(20), default="SELECTION", nullable=False)
    country = Column(String(20), nullable=True)
    market = Column(String(20), nullable=True)
    category = Column(String(120), nullable=True)
    channel = Column(String(20), nullable=True)
    version = Column(Integer, default=1, nullable=False)
    margin_threshold = Column(Float, default=0.30, nullable=False)
    # 评分权重：需求/竞争力/供应链稳定性/贸易合规（§5）
    weights = Column(JSON, nullable=False)
    hard_gates = Column(JSON, nullable=False)      # 利润门槛|合规|成本完整性，评分不可绕过
    rules = Column(JSON, nullable=True)            # 基础业务规则
    status = Column(String(20), default="DRAFT", nullable=False)  # DRAFT|PENDING|ACTIVE|RETIRED
    approved_by = Column(Integer, nullable=True)
    approved_by_name = Column(String(120), nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    change_note = Column(Text, nullable=True)
    data_source = Column(String(30), default="TEST", nullable=False)
