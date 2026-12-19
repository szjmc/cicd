"""D1–D7 动态成本与风险决策规则 —— 数据模型（阶段 2）。

与上一轮 `env_dynamics.py`（来源/文档/事件/参数/变更/重算/情景/策略）**并存不重叠**：

- 上一轮解决「事件 → 可信度 → 参数变更 → 重算」的**流程骨架**；
- 本模块补齐提示词 D1–D7 要求、但骨架里没有的**证据链、规则、快照与摊销**：
  D1 多来源/版本/审批、D2 HS 关税规则与计算留痕、D3 阈值配置、D4 报价历史与异常审核、
  D5 情景配置（BASELINE 命名）、D6 研发一次性成本与摊销、D7 汇率历史与波动。

四条硬约束（与 `env_dynamics.py` 同一套口径，另加金额口径）：

1. **金额一律 `Numeric(18,6)` + 必带币种**，禁止 Float（提示词「数据库设计原则」）。
   汇率单独用 `Numeric(18,8)`。
2. **事实与预测分层**：快照表带 `mode`（ACTUAL / FORECAST），FORECAST 永不覆盖 ACTUAL。
3. **未审批不生效**：事件 `approval_status` 只有 APPROVED 且 `event_state = ACTUAL`
   才允许进入正式成本；两者分开存，不互相顶替。
4. **留痕不可改**：规则表带 `version` + `effective_from/to` + `source_id`；
   计算表保留 `rule_version` / `model_version`，原始报价 `raw_payload` 只写不改。
"""
from sqlalchemy import (JSON, Boolean, Column, Date, DateTime, ForeignKey, Integer,
                        Numeric, String, Text, UniqueConstraint, Index)

from app.models.base import OrgBase, utcnow

AMOUNT = Numeric(18, 6)
RATE = Numeric(18, 8)

# ---------------------------------------------------------------- D1 事件状态枚举
# 「官方真实性」与「商品适用性」两个判断分开：前者看 source_tier / 交叉验证，
# 后者看 policy_json 里的适用国家/类目/HS 是否覆盖到具体商品。
EVENT_STATES = ("ACTUAL", "FORECAST", "PENDING_VERIFICATION", "REJECTED", "EXPIRED")
EVENT_APPROVAL_STATES = ("PENDING_APPROVAL", "APPROVED", "REJECTED", "REVOKED")
SOURCE_TIERS = ("S1", "S2", "S3", "S4", "S5")   # S1 官方；S3 默认 FORECAST；S5 仅风险线索
# 六种「必须进入待核实」的情形（提示词 D1-2）
VERIFICATION_GAPS = ("NO_EFFECTIVE_DATE", "NO_SCOPE", "NO_PRODUCT_MATCH", "SOURCE_CONFLICT",
                     "CONTENT_INCOMPLETE", "LOW_TIER_FOR_HIGH_IMPACT")

# ---------------------------------------------------------------- D2 关税枚举
DUTY_TYPES = ("BASE", "ADDITIONAL", "ANTIDUMPING", "COUNTERVAILING", "EXCISE", "VAT")
DUTY_BASES = ("CUSTOMS_VALUE", "CUSTOMS_VALUE_PLUS_FREIGHT", "CUSTOMS_VALUE_PLUS_DUTY",
              "QUANTITY", "WEIGHT")
DUTY_RULE_STATUS = ("DRAFT", "ACTIVE", "EXPIRED", "REVOKED")
CALC_STATUS = ("OK", "HS_MISSING", "RATE_MISSING", "RULE_CONFLICT", "EXEMPT", "MANUAL_REVIEW")

# ---------------------------------------------------------------- D4 报价枚举
QUOTE_LEVELS = ("NORMAL", "NOTICE", "WATCH", "BLOCK")   # 10% / 20% / 40%
QUOTE_REASON_CODES = ("MATERIAL_UP", "RAW_MATERIAL_UP", "FX_MOVE", "MOQ_CHANGE", "SPEC_CHANGE",
                      "PACKAGING_CHANGE", "SUPPLIER_COST_STRUCTURE", "OTHER")
QUOTE_REVIEW_RESULTS = ("PENDING", "APPROVED", "REJECTED", "NEED_MORE_INFO")

# ---------------------------------------------------------------- D5 情景枚举
SCENARIO_NAMES = ("OPTIMISTIC", "BASELINE", "PESSIMISTIC", "EXTREME", "CUSTOM")
RISK_LEVELS = ("LOW", "MEDIUM", "HIGH", "EXTREME")

# ---------------------------------------------------------------- D6 研发成本枚举
# D6：9 类一次性研发成本（PACKAGING 包装开发为阶段 3 增补；列是 String(30)，不需迁移）
RD_COST_TYPES = ("BOM", "MOLD", "PROTOTYPE", "CERTIFICATION", "DESIGN",
                 "STRUCTURE", "TEST", "PACKAGING", "OTHER")
AMORTIZATION_MODES = ("FIRST_BATCH", "LIFECYCLE")
RD_PROJECT_STATUS = ("DRAFT", "ACTIVE", "ON_HOLD", "TERMINATED", "CLOSED")

# ---------------------------------------------------------------- D7 汇率枚举
FX_RATE_TYPES = ("SPOT", "CENTRAL_PARITY", "MONTHLY_AVERAGE", "CONTRACT")
FX_STATUS = ("VALID", "STALE", "SUSPECT", "REJECTED")
FX_SOURCES = ("MANUAL", "SCRIPT_IMPORT", "API_PROVIDER")

# ---------------------------------------------------------------- 重算枚举
RECALC_EVENT_TYPES = ("TARIFF_CHANGED", "SUPPLIER_PRICE_CHANGED", "LOGISTICS_PRICE_CHANGED",
                      "FX_CHANGED", "RAW_MATERIAL_CHANGED", "SCENARIO_UPDATED",
                      "STRATEGY_UPDATED", "RISK_EVENT_APPROVED")
RECALC_STATUS = ("PENDING", "RUNNING", "SUCCESS", "FAILED", "CANCELLED", "PAUSED", "SKIPPED")


class EnvEventSource(OrgBase):
    """事件的多来源关联（D1「重要事件可配置第二独立来源」）。

    一条事件可以有 1 个 PRIMARY + N 个 CORROBORATING，`independent` 由人工或
    规则判定（同集团/转载不算独立），交叉验证只看 independent=True 的来源数量。
    """

    __tablename__ = "env_event_sources"
    event_id = Column(Integer, ForeignKey("env_events.id"), nullable=False, index=True)
    source_id = Column(Integer, ForeignKey("env_sources.id"), nullable=True, index=True)
    doc_id = Column(Integer, ForeignKey("env_documents.id"), nullable=True)
    role = Column(String(20), default="PRIMARY", nullable=False)   # PRIMARY|CORROBORATING
    source_tier = Column(String(4), nullable=True)                 # S1~S5
    independent = Column(Boolean, default=True, nullable=False)
    quote = Column(Text, nullable=True)
    url = Column(String(600), nullable=True)
    published_at = Column(DateTime(timezone=True), nullable=True)
    fetched_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    note = Column(Text, nullable=True)

    __table_args__ = (UniqueConstraint("event_id", "source_id", "url", name="uq_event_source"),)


class EnvEventVersion(OrgBase):
    """事件版本快照（D1「事件必须版本化，历史版本可追溯」）。"""

    __tablename__ = "env_event_versions"
    event_id = Column(Integer, ForeignKey("env_events.id"), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    snapshot = Column(JSON, nullable=True)          # 变更后的完整字段快照
    changed_fields = Column(JSON, nullable=True)
    change_reason = Column(Text, nullable=True)
    contains_test_data = Column(Boolean, default=True, nullable=False)

    __table_args__ = (UniqueConstraint("event_id", "version", name="uq_event_version"),)


class EnvEventApproval(OrgBase):
    """事件审批流水（D1「审批状态独立于事实状态」）。

    只追加，不修改：撤销也是新增一条 action=REVOKE。
    """

    __tablename__ = "env_event_approvals"
    event_id = Column(Integer, ForeignKey("env_events.id"), nullable=False, index=True)
    action = Column(String(20), nullable=False)      # SUBMIT|APPROVE|REJECT|REVOKE|EXPIRE
    from_state = Column(String(30), nullable=True)
    to_state = Column(String(30), nullable=True)
    from_approval_status = Column(String(30), nullable=True)
    to_approval_status = Column(String(30), nullable=True)
    actor_id = Column(Integer, nullable=True)
    actor_role = Column(String(60), nullable=True)
    reason = Column(Text, nullable=True)
    decided_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    # 提交人与审批人分离（提示词权限要求）
    submitted_by = Column(Integer, nullable=True)
    is_self_approval = Column(Boolean, default=False, nullable=False)


class DutyRule(OrgBase):
    """关税 / 税费规则（D2）。

    `hs_code` 支持前缀匹配：`8504` 覆盖 `8504.40`。匹配优先级按
    `_specificity()`（HS 位数 + 原产国 + 目的国 + 目的地区域）排序，
    同优先级冲突则整笔计算置 `RULE_CONFLICT` 转人工，不做「取第一个」。
    """

    __tablename__ = "duty_rules"
    hs_code = Column(String(20), nullable=True, index=True)
    origin_country = Column(String(20), nullable=True)
    dest_country = Column(String(20), nullable=False, index=True)
    dest_region = Column(String(40), nullable=True)
    duty_type = Column(String(30), default="BASE", nullable=False)
    rate = Column(RATE, nullable=True)                  # 0.075 = 7.5%
    amount_per_unit = Column(AMOUNT, nullable=True)      # 从量税
    currency = Column(String(10), nullable=True)
    basis = Column(String(40), default="CUSTOMS_VALUE", nullable=False)
    exemption_amount = Column(AMOUNT, nullable=True)     # 免税额（de minimis）
    exemption_currency = Column(String(10), nullable=True)
    is_exempt = Column(Boolean, default=False, nullable=False)
    calc_order = Column(Integer, default=100, nullable=False)   # 多税种计税顺序
    conditions = Column(JSON, nullable=True)             # 附加条件（申报价值区间等）
    policy_title = Column(String(400), nullable=True)
    policy_url = Column(String(600), nullable=True)
    source_id = Column(Integer, ForeignKey("env_sources.id"), nullable=True)
    event_id = Column(Integer, ForeignKey("env_events.id"), nullable=True)
    effective_from = Column(Date, nullable=True)
    effective_to = Column(Date, nullable=True)
    version = Column(Integer, default=1, nullable=False)
    status = Column(String(20), default="DRAFT", nullable=False)
    superseded_by = Column(Integer, nullable=True)
    approved_by = Column(Integer, nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    contains_test_data = Column(Boolean, default=True, nullable=False)
    data_source = Column(String(30), default="TEST", nullable=False)


class ProductCustomsProfile(OrgBase):
    """商品级报关信息（D2「HS 缺失不得套用猜测税率」）。"""

    __tablename__ = "product_customs_profiles"
    item_id = Column(Integer, ForeignKey("selection_items.id"), nullable=True, index=True)
    asin = Column(String(30), nullable=True, index=True)
    hs_code = Column(String(20), nullable=True)
    hs_confirmed = Column(Boolean, default=False, nullable=False)
    hs_source = Column(String(200), nullable=True)        # 谁/哪份文件确认的
    origin_country = Column(String(20), nullable=True)
    dest_country = Column(String(20), nullable=False, index=True)
    declared_value = Column(AMOUNT, nullable=True)
    currency = Column(String(10), default="CNY", nullable=False)
    incoterm = Column(String(20), nullable=True)
    weight_kg = Column(AMOUNT, nullable=True)
    note = Column(Text, nullable=True)

    __table_args__ = (UniqueConstraint("item_id", "dest_country", name="uq_customs_item_dest"),)


class DutyCalculation(OrgBase):
    """单次关税计算的完整留痕（D2「每次计算必须保存全部字段」）。

    不覆盖、只追加：同一商品不同时间点的计算各一条，便于「政策被推翻后重算并对比」。
    """

    __tablename__ = "duty_calculations"
    item_id = Column(Integer, ForeignKey("selection_items.id"), nullable=True, index=True)
    asin = Column(String(30), nullable=True, index=True)
    hs_code = Column(String(20), nullable=True)
    origin_country = Column(String(20), nullable=True)
    dest_country = Column(String(30), nullable=False)
    declared_value = Column(AMOUNT, nullable=True)
    declared_currency = Column(String(10), nullable=True)
    duty_amount = Column(AMOUNT, nullable=True)
    other_tax_amount = Column(AMOUNT, nullable=True)
    total_tax = Column(AMOUNT, nullable=True)
    landed_cost = Column(AMOUNT, nullable=True)
    landed_currency = Column(String(10), nullable=True)
    rule_ids = Column(JSON, nullable=True)               # 命中的 duty_rules.id 列表（按 calc_order）
    rule_versions = Column(JSON, nullable=True)          # [{rule_id, version, rate, basis}]
    breakdown = Column(JSON, nullable=True)              # 逐税种明细
    rule_version = Column(String(60), nullable=True)     # 规则集版本指纹
    model_version = Column(String(60), nullable=True)     # 计算算法版本
    status = Column(String(30), default="OK", nullable=False)
    status_note = Column(Text, nullable=True)
    mode = Column(String(20), default="ACTUAL", nullable=False)   # ACTUAL|FORECAST
    computed_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    computed_by = Column(Integer, nullable=True)
    contains_test_data = Column(Boolean, default=True, nullable=False)


class CredibilityRule(OrgBase):
    """可信度闸门配置（D3「阈值必须可在策略配置中心修改」）。

    `scope` 决定优先级：ITEM/EVENT_TYPE > SOURCE_TIER > GLOBAL；
    同维度取 `effective_from` 最晚的一条 ACTIVE 规则。
    """

    __tablename__ = "credibility_rules"
    scope = Column(String(20), default="GLOBAL", nullable=False)   # GLOBAL|EVENT_TYPE|SOURCE_TIER
    scope_key = Column(String(60), nullable=True)                  # tariff_policy / S1 ...
    gate = Column(RATE, nullable=False)                            # 0.60
    notice_level = Column(RATE, nullable=True)                     # 提示线（可选）
    second_source_required = Column(Boolean, default=False, nullable=False)
    approval_required = Column(Boolean, default=True, nullable=False)   # 恒为 True，仅作显式声明
    effective_from = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    version = Column(Integer, default=1, nullable=False)
    reason = Column(Text, nullable=True)
    status = Column(String(20), default="ACTIVE", nullable=False)   # ACTIVE|SUPERSEDED
    superseded_by = Column(Integer, nullable=True)
    changed_by = Column(Integer, nullable=True)
    contains_test_data = Column(Boolean, default=True, nullable=False)

    __table_args__ = (Index("ix_cred_scope", "scope", "scope_key", "status"),)


class SupplierQuoteHistory(OrgBase):
    """供应商报价历史（D4「原始报价永不被覆盖」）。

    `normalized_unit_price` 是把「含税/含运费/不同 MOQ/不同套装数」折算到
    **同一口径（不含税、不含运费、单件、CNY）** 后的可比单价；
    折算过程写进 `normalization`，基准价缺失时置 None 并标 `comparable=False`。
    """

    __tablename__ = "supplier_quote_history"
    item_id = Column(Integer, ForeignKey("selection_items.id"), nullable=True, index=True)
    asin = Column(String(30), nullable=True, index=True)
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=True, index=True)
    supplier_name = Column(String(300), nullable=True)
    offer_id = Column(Integer, ForeignKey("selection_offers.id"), nullable=True)
    # —— 13 项标准化字段（D4-1）
    product_identity = Column(String(300), nullable=True)   # ASIN / 商品标题
    spec = Column(String(300), nullable=True)
    material = Column(String(200), nullable=True)
    dimensions = Column(String(200), nullable=True)
    weight_kg = Column(AMOUNT, nullable=True)
    set_pieces = Column(Integer, nullable=True)
    purchase_qty = Column(Integer, nullable=True)
    moq = Column(Integer, nullable=True)
    price_unit = Column(String(50), nullable=True)          # 件 / 套 / kg
    currency = Column(String(10), default="CNY", nullable=False)
    quoted_at = Column(DateTime(timezone=True), nullable=True)
    tax_included = Column(Boolean, nullable=True)           # 未知就留 None，不默认 False
    freight_included = Column(Boolean, nullable=True)
    # —— 金额与折算
    quote_amount = Column(AMOUNT, nullable=True)            # 原始报价金额（照录）
    fx_to_cny = Column(RATE, nullable=True)
    normalized_unit_price = Column(AMOUNT, nullable=True)
    normalization = Column(JSON, nullable=True)             # 折算公式与假设
    comparable = Column(Boolean, default=False, nullable=False)
    incomparable_reason = Column(String(200), nullable=True)
    raw_payload = Column(JSON, nullable=True)               # 原始抓取内容，只写不改
    source_id = Column(Integer, ForeignKey("env_sources.id"), nullable=True)
    captured_by = Column(Integer, nullable=True)
    contains_test_data = Column(Boolean, default=True, nullable=False)


class SupplierQuoteReview(OrgBase):
    """报价偏离审核（D4「超 40% 禁止直接确认」）。"""

    __tablename__ = "supplier_quote_reviews"
    quote_id = Column(Integer, ForeignKey("supplier_quote_history.id"), nullable=False, index=True)
    item_id = Column(Integer, ForeignKey("selection_items.id"), nullable=True, index=True)
    baseline_quote_id = Column(Integer, ForeignKey("supplier_quote_history.id"), nullable=True)
    baseline_price = Column(AMOUNT, nullable=True)
    new_price = Column(AMOUNT, nullable=True)
    deviation_rate = Column(RATE, nullable=True)          # 0.42 = +42%
    level = Column(String(20), default="NORMAL", nullable=False)  # NOTICE|WATCH|BLOCK
    threshold_used = Column(JSON, nullable=True)          # 本次用的 10/20/40 阈值与来源
    reason_code = Column(String(40), nullable=True)       # QUOTE_REASON_CODES（8 类）
    reason_note = Column(Text, nullable=True)
    review_status = Column(String(20), default="PENDING", nullable=False)
    reviewer_id = Column(Integer, nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    review_note = Column(Text, nullable=True)
    # 审核通过才允许更新正式采购成本（不能跳过）
    applied_param_id = Column(Integer, ForeignKey("cost_parameters.id"), nullable=True)
    applied_at = Column(DateTime(timezone=True), nullable=True)
    recalc_task_id = Column(Integer, ForeignKey("recalc_tasks.id"), nullable=True)
    needs_manual_check = Column(Boolean, default=False, nullable=False)  # 基准价为 0/不可比
    contains_test_data = Column(Boolean, default=True, nullable=False)


class ScenarioProfile(OrgBase):
    """情景参数配置（D5「默认值不得写死在成本服务」）。

    `params` 的键与 `cost_parameter_service.PARAM_KEYS` 对齐（logistics_pct /
    purchase_pct / fx_pct / tariff_pct / raw_material_pct / supplier_pct /
    transit_days_pct / storage_pct / other_pct）。
    """

    __tablename__ = "scenario_profiles"
    name = Column(String(20), nullable=False)             # OPTIMISTIC|BASELINE|PESSIMISTIC|EXTREME|CUSTOM
    label = Column(String(60), nullable=True)
    business_line = Column(String(20), default="SELECTION", nullable=False)  # SELECTION|RND
    params = Column(JSON, nullable=True)
    is_default = Column(Boolean, default=False, nullable=False)
    version = Column(Integer, default=1, nullable=False)
    effective_from = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    status = Column(String(20), default="ACTIVE", nullable=False)
    reason = Column(Text, nullable=True)
    changed_by = Column(Integer, nullable=True)
    contains_test_data = Column(Boolean, default=True, nullable=False)

    # 唯一键必须带 org_id：否则第二个组织无法拥有同名情景参数（多租户实测撞 1062）
    __table_args__ = (UniqueConstraint("org_id", "business_line", "name", "version",
                                       name="uq_scenario_ver"),)


class RdProject(OrgBase):
    """研发项目（D6 挂载主体）。

    与量产 `products` 解耦：立项即可记 BOM/模具/打样，未量产也能摊销；
    量产后用 `product_ref` 关联商品，`linked_item_id` 指向选品条目。
    """

    __tablename__ = "rd_projects"
    project_code = Column(String(60), nullable=False, index=True)
    name = Column(String(300), nullable=False)
    business_line = Column(String(20), default="RND", nullable=False)
    product_ref = Column(String(120), nullable=True)      # 商品名/型号（可空）
    linked_item_id = Column(Integer, ForeignKey("selection_items.id"), nullable=True)
    linked_product_id = Column(Integer, ForeignKey("products.id"), nullable=True)
    status = Column(String(20), default="ACTIVE", nullable=False)
    owner_id = Column(Integer, nullable=True)
    target_launch_at = Column(Date, nullable=True)
    expected_monthly_sales = Column(Integer, nullable=True)    # 空 = 未知，摊销时要求补齐
    planned_first_batch_qty = Column(Integer, nullable=True)
    currency = Column(String(10), default="CNY", nullable=False)
    terminated_at = Column(DateTime(timezone=True), nullable=True)
    terminate_reason = Column(Text, nullable=True)
    note = Column(Text, nullable=True)
    contains_test_data = Column(Boolean, default=True, nullable=False)

    __table_args__ = (UniqueConstraint("org_id", "project_code", name="uq_rd_project_code"),)


class ProductRdCostItem(OrgBase):
    """研发一次性成本明细（D6 成本项：BOM/模具/打样/认证/设计/结构/测试/其他）。"""

    __tablename__ = "product_rd_cost_items"
    project_id = Column(Integer, ForeignKey("rd_projects.id"), nullable=False, index=True)
    cost_type = Column(String(30), nullable=False)         # RD_COST_TYPES
    name = Column(String(200), nullable=False)
    amount = Column(AMOUNT, nullable=True)
    currency = Column(String(10), default="CNY", nullable=False)
    incurred_at = Column(Date, nullable=True)
    payment_status = Column(String(20), default="UNPAID", nullable=False)  # UNPAID|PARTIAL|PAID
    one_time = Column(Boolean, default=True, nullable=False)
    amortizable = Column(Boolean, default=True, nullable=False)
    amortization_mode = Column(String(20), nullable=True)  # FIRST_BATCH|LIFECYCLE（空=用项目默认）
    amortization_months = Column(Integer, nullable=True)    # LIFECYCLE 用，默认取策略 12
    first_batch_qty = Column(Integer, nullable=True)        # FIRST_BATCH 用
    supplier_name = Column(String(300), nullable=True)
    invoice_url = Column(String(600), nullable=True)
    source_id = Column(Integer, ForeignKey("env_sources.id"), nullable=True)
    status = Column(String(20), default="ACTIVE", nullable=False)   # ACTIVE|VOID
    note = Column(Text, nullable=True)
    contains_test_data = Column(Boolean, default=True, nullable=False)


class ProductAmortizationRecord(OrgBase):
    """摊销计算结果（D6「避免重复摊销」）。

    `(cost_item_id, period_key)` 唯一：同一成本项同一期只能有一条有效记录，
    重复计算只更新同一条（`recomputed_at` + `revision` 递增），不会叠加金额。
    """

    __tablename__ = "product_amortization_records"
    project_id = Column(Integer, ForeignKey("rd_projects.id"), nullable=True, index=True)
    cost_item_id = Column(Integer, ForeignKey("product_rd_cost_items.id"), nullable=False, index=True)
    item_id = Column(Integer, ForeignKey("selection_items.id"), nullable=True, index=True)
    mode = Column(String(20), nullable=False)             # FIRST_BATCH|LIFECYCLE
    period_key = Column(String(30), nullable=False)       # BATCH-1 / 2026-11
    base_qty = Column(Numeric(18, 2), nullable=True)      # 摊销基数（首批数量或当期销量）
    monthly_sales_used = Column(Numeric(18, 2), nullable=True)
    months_used = Column(Integer, nullable=True)
    amortized_amount = Column(AMOUNT, nullable=True)      # 本期摊销
    cumulative_amount = Column(AMOUNT, nullable=True)     # 至本期累计已摊
    remaining_amount = Column(AMOUNT, nullable=True)      # 未摊余额
    currency = Column(String(10), default="CNY", nullable=False)
    unit_amortized_cost = Column(AMOUNT, nullable=True)   # 单件摊销
    revision = Column(Integer, default=1, nullable=False)
    status = Column(String(20), default="OK", nullable=False)   # OK|NO_SALES|UNKNOWN_BASE|FROZEN
    note = Column(Text, nullable=True)
    computed_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    model_version = Column(String(60), nullable=True)

    __table_args__ = (UniqueConstraint("cost_item_id", "period_key", "mode",
                                       name="uq_amort_item_period"),)


class ExchangeRateHistory(OrgBase):
    """汇率历史（D7）。

    方向语义固定：`base_ccy="USD", quote_ccy="CNY", rate=7.20` 表示 **1 USD = 7.20 CNY**。
    写入时若检测到方向颠倒（rate 与上一笔比值 > 100 或 < 0.01）判 `SUSPECT`。
    """

    __tablename__ = "exchange_rate_history"
    base_ccy = Column(String(10), nullable=False, index=True)
    quote_ccy = Column(String(10), nullable=False, index=True)
    rate = Column(RATE, nullable=False)
    rate_type = Column(String(30), default="SPOT", nullable=False)
    source = Column(String(30), default="MANUAL", nullable=False)   # FX_SOURCES
    source_detail = Column(String(300), nullable=True)
    collected_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    effective_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(String(20), default="VALID", nullable=False)
    status_note = Column(Text, nullable=True)
    prev_rate = Column(RATE, nullable=True)
    change_rate = Column(RATE, nullable=True)             # (new-prev)/prev，带符号
    raw_payload = Column(JSON, nullable=True)
    fetch_task_id = Column(Integer, nullable=True)         # async_tasks.id
    contains_test_data = Column(Boolean, default=False, nullable=False)  # 真实行情不标测试

    __table_args__ = (UniqueConstraint("base_ccy", "quote_ccy", "collected_at", "source",
                                       name="uq_fx_point"),)


class ProductCostSnapshot(OrgBase):
    """商品成本快照（统一重算落库，D2/统一重算）。

    分项存列而不是 JSON，方便「按费用项查历史」；`breakdown` 保留完整口径与假设。
    """

    __tablename__ = "product_cost_snapshots"
    item_id = Column(Integer, ForeignKey("selection_items.id"), nullable=True, index=True)
    asin = Column(String(30), nullable=True, index=True)
    mode = Column(String(20), default="ACTUAL", nullable=False)     # ACTUAL|FORECAST
    currency = Column(String(10), default="CNY", nullable=False)
    purchase_cost = Column(AMOUNT, nullable=True)
    first_leg_cost = Column(AMOUNT, nullable=True)
    last_leg_cost = Column(AMOUNT, nullable=True)
    fulfillment_cost = Column(AMOUNT, nullable=True)
    storage_cost = Column(AMOUNT, nullable=True)
    customs_duty = Column(AMOUNT, nullable=True)
    clearance_fee = Column(AMOUNT, nullable=True)
    other_cost = Column(AMOUNT, nullable=True)
    amortized_rd_cost = Column(AMOUNT, nullable=True)
    total_cost = Column(AMOUNT, nullable=True)
    breakdown = Column(JSON, nullable=True)
    param_versions = Column(JSON, nullable=True)
    duty_calc_id = Column(Integer, ForeignKey("duty_calculations.id"), nullable=True)
    trigger_type = Column(String(40), nullable=True)
    trigger_id = Column(Integer, nullable=True)
    recalc_task_id = Column(Integer, ForeignKey("recalc_tasks.id"), nullable=True)
    model_version = Column(String(60), nullable=True)
    is_current = Column(Boolean, default=True, nullable=False)
    snapshot_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    contains_test_data = Column(Boolean, default=True, nullable=False)

    __table_args__ = (Index("ix_cost_snap_item_mode", "item_id", "mode", "is_current"),)


class ProductProfitSnapshot(OrgBase):
    """商品利润快照（统一重算落库，四情景/选品评分共用）。"""

    __tablename__ = "product_profit_snapshots"
    item_id = Column(Integer, ForeignKey("selection_items.id"), nullable=True, index=True)
    asin = Column(String(30), nullable=True, index=True)
    mode = Column(String(20), default="ACTUAL", nullable=False)
    scenario = Column(String(20), default="BASELINE", nullable=False)
    currency = Column(String(10), default="CNY", nullable=False)
    price = Column(AMOUNT, nullable=True)
    unit_cost = Column(AMOUNT, nullable=True)
    total_cost = Column(AMOUNT, nullable=True)
    gross_profit = Column(AMOUNT, nullable=True)
    net_profit = Column(AMOUNT, nullable=True)
    net_margin = Column(RATE, nullable=True)
    contribution_margin = Column(RATE, nullable=True)
    break_even_price = Column(AMOUNT, nullable=True)
    break_even_qty = Column(Numeric(18, 2), nullable=True)
    risk_level = Column(String(20), nullable=True)
    recommendation = Column(String(200), nullable=True)
    cost_snapshot_id = Column(Integer, ForeignKey("product_cost_snapshots.id"), nullable=True)
    trigger_type = Column(String(40), nullable=True)
    trigger_id = Column(Integer, nullable=True)
    recalc_task_id = Column(Integer, ForeignKey("recalc_tasks.id"), nullable=True)
    model_version = Column(String(60), nullable=True)
    is_current = Column(Boolean, default=True, nullable=False)
    snapshot_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    contains_test_data = Column(Boolean, default=True, nullable=False)

    __table_args__ = (Index("ix_profit_snap_item", "item_id", "mode", "scenario", "is_current"),)


__all__ = [
    "EnvEventSource", "EnvEventVersion", "EnvEventApproval",
    "DutyRule", "ProductCustomsProfile", "DutyCalculation",
    "CredibilityRule", "SupplierQuoteHistory", "SupplierQuoteReview",
    "ScenarioProfile", "RdProject", "ProductRdCostItem", "ProductAmortizationRecord",
    "ExchangeRateHistory", "ProductCostSnapshot", "ProductProfitSnapshot",
    "EVENT_STATES", "EVENT_APPROVAL_STATES", "SOURCE_TIERS", "VERIFICATION_GAPS",
    "DUTY_TYPES", "DUTY_BASES", "DUTY_RULE_STATUS", "CALC_STATUS",
    "QUOTE_LEVELS", "QUOTE_REASON_CODES", "QUOTE_REVIEW_RESULTS",
    "SCENARIO_NAMES", "RISK_LEVELS", "RD_COST_TYPES", "AMORTIZATION_MODES", "RD_PROJECT_STATUS",
    "FX_RATE_TYPES", "FX_STATUS", "FX_SOURCES",
    "RECALC_EVENT_TYPES", "RECALC_STATUS", "AMOUNT", "RATE",
]
