"""选品工作台（M4 v2）—— 采集 / 初筛 / 核价 / 测算 / 风险 / 审核的数据模型。

设计对应需求：DQ-01~05、DT-01~04、SE-01~08、SO-01~03、PR-01~03、LG-01~04、IP-01~04。

三条硬约束贯穿全表结构：

1. **证据可追溯**：每条判断都带来源、检索/采集时间与版本，`*_at` / `*_source` / `rule_version`
   不是装饰字段，缺了就不允许算出结论。
2. **未知即未知**：所有数值字段可空，空表示「拿不到」而不是 0；`selection_open_questions`
   记录缺什么、要补什么。
3. **测试数据隔离**：`data_source` + `contains_test_data` + `test_fields`，
   任一层含测试数据，上层结论必须打同一标记（DT-04）。
"""
from sqlalchemy import (JSON, Boolean, Column, Date, DateTime, Float, ForeignKey, Integer,
                        Numeric, String, Text)

from app.models.base import OrgBase, utcnow


class SelectionRun(OrgBase):
    """一次选品扫描任务：条件快照 + 漏斗进度。"""

    __tablename__ = "selection_runs"
    name = Column(String(300), nullable=False)
    market = Column(String(50), default="US", nullable=False)
    category = Column(String(200), default="ALL", nullable=False)
    # 查询条件快照：近 N 个月上架 / 售价区间 / 发货模式 / 月销门槛 / 排序 / 采集频率
    criteria = Column(JSON, nullable=False)
    margin_threshold = Column(Float, default=0.30, nullable=False)
    status = Column(String(30), default="RUNNING", nullable=False)   # RUNNING|COMPLETED|FAILED
    # 漏斗计数（采集→参数筛选→AI 初筛→核价→利润→风险→结论）
    funnel = Column(JSON, nullable=True)
    total_scanned = Column(Integer, default=0, nullable=False)
    collected_at = Column(DateTime(timezone=True), default=utcnow, nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    data_source = Column(String(30), default="TEST", nullable=False)  # TEST|CRAWL|MIXED
    contains_test_data = Column(Boolean, default=True, nullable=False)
    notes = Column(Text, nullable=True)


class SelectionItem(OrgBase):
    """商品库条目：按站点 + ASIN 去重，长期保留（DT-01）。"""

    __tablename__ = "selection_items"
    run_id = Column(Integer, ForeignKey("selection_runs.id"), nullable=True, index=True)
    market = Column(String(50), default="US", nullable=False)
    asin = Column(String(30), nullable=False, index=True)
    parent_asin = Column(String(30), nullable=True)
    variant_role = Column(String(20), default="STANDALONE", nullable=False)  # PARENT|CHILD|STANDALONE
    # ASIN 归属是否确认：变体商品公开购买量可能属于父体（DQ-04）
    variant_confirmed = Column(Boolean, default=False, nullable=False)
    url = Column(String(600), nullable=True)
    title = Column(String(600), nullable=True)
    main_image_url = Column(String(600), nullable=True)
    brand = Column(String(200), nullable=True)
    category = Column(String(300), nullable=True)
    listing_date = Column(Date, nullable=True)
    price = Column(Numeric(18, 4), nullable=True)
    currency = Column(String(10), default="USD", nullable=False)
    fulfillment = Column(String(20), nullable=True)          # FBA|FBM|UNKNOWN
    # 公开购买量：保留原文与区间，不把下限包装成精确销量（DQ-03）
    monthly_bought_text = Column(String(120), nullable=True)
    monthly_bought_low = Column(Integer, nullable=True)
    monthly_bought_high = Column(Integer, nullable=True)
    rank = Column(Integer, nullable=True)
    rank_category = Column(String(200), nullable=True)
    source = Column(String(50), default="CRAWL", nullable=False)
    collected_at = Column(DateTime(timezone=True), nullable=True)

    # 流水线位置与三区归属
    stage = Column(String(30), default="CRAWLED", nullable=False)
    # CRAWLED|FILTERED|AI_SCREENED|SOURCING|PROFIT|RISK|REVIEW|DECIDED
    bucket = Column(String(20), default="CANDIDATE", nullable=False)  # CANDIDATE|PENDING|EXCLUDED
    ai_advice = Column(String(20), nullable=True)                      # KEEP|DROP|UNSURE
    ai_reason = Column(Text, nullable=True)
    exclude_code = Column(String(60), nullable=True)   # APPAREL|BAG|JERSEY|BRAND_RISK|FURNITURE|BULKY|PROHIBITED_SUSPECT|LOW_MARGIN|IP_RISK|MANUAL
    exclude_reason = Column(Text, nullable=True)
    uncertainty_reason = Column(Text, nullable=True)
    last_decision = Column(String(20), nullable=True)  # TRY|ABANDON|RESTORE
    last_decision_at = Column(DateTime(timezone=True), nullable=True)

    data_source = Column(String(30), default="CRAWL", nullable=False)
    contains_test_data = Column(Boolean, default=False, nullable=False)
    test_fields = Column(JSON, nullable=True)


class SelectionSnapshot(OrgBase):
    """每日采集快照：只形成对应指标的历史，不做差分成"日销量"（DT-02）。"""

    __tablename__ = "selection_snapshots"
    item_id = Column(Integer, ForeignKey("selection_items.id"), nullable=False, index=True)
    snapshot_date = Column(Date, nullable=False)
    price = Column(Numeric(18, 4), nullable=True)
    currency = Column(String(10), default="USD", nullable=False)
    monthly_bought_text = Column(String(120), nullable=True)
    monthly_bought_low = Column(Integer, nullable=True)
    monthly_bought_high = Column(Integer, nullable=True)
    rank = Column(Integer, nullable=True)
    fulfillment = Column(String(20), nullable=True)
    # OK|LOGIN_REQUIRED|NOT_VISIBLE|REQUEST_FAILED|ZERO_SALES
    source_status = Column(String(30), default="OK", nullable=False)
    note = Column(Text, nullable=True)
    collected_at = Column(DateTime(timezone=True), nullable=True)


class SelectionOffer(OrgBase):
    """1688 货源核价记录（SO-01~03）：同款同规格、实际单件价、可比性。"""

    __tablename__ = "selection_offers"
    item_id = Column(Integer, ForeignKey("selection_items.id"), nullable=False, index=True)
    supplier_name = Column(String(300), nullable=False)
    url = Column(String(600), nullable=True)
    spec = Column(String(300), nullable=True)
    set_pieces = Column(Integer, nullable=True)          # 套装件数
    unit_price = Column(Numeric(18, 4), nullable=True)            # 实际能取得的单件拿货价
    currency = Column(String(10), default="CNY", nullable=False)
    price_condition = Column(String(200), nullable=True)  # 一件代发/含税/不含运费等
    spec_matched = Column(Boolean, default=False, nullable=False)
    is_comparable = Column(Boolean, default=True, nullable=False)   # 配件价/不同套装 → False
    is_selected = Column(Boolean, default=False, nullable=False)
    evidence = Column(JSON, nullable=True)               # 图对照说明、尺寸表等
    quoted_at = Column(DateTime(timezone=True), nullable=True)
    operator_id = Column(Integer, nullable=True)
    note = Column(Text, nullable=True)


class SelectionCostModel(OrgBase):
    """一次利润测算记录（PR-01~03 / LG-01~04）：明细 + 汇率 + 规则版本。"""

    __tablename__ = "selection_cost_models"
    item_id = Column(Integer, ForeignKey("selection_items.id"), nullable=False, index=True)
    mode = Column(String(10), nullable=False)            # FBM|FBA
    selling_price = Column(Numeric(18, 2), nullable=False)
    price_currency = Column(String(10), default="USD", nullable=False)
    fx_rate = Column(Numeric(18, 8), nullable=True)      # 成本币种 → 售价币种（汇率 8 位小数）
    fx_source = Column(String(200), nullable=True)
    fx_at = Column(DateTime(timezone=True), nullable=True)

    unit_cost = Column(Numeric(18, 4), nullable=True)             # 拿货价（成本币种）
    first_leg = Column(Numeric(18, 4), nullable=True)    # 头程（FBM 空运 / FBA 海运）
    last_leg = Column(Numeric(18, 4), nullable=True)     # 尾程（FBM）
    fulfillment_fee = Column(Numeric(18, 2), nullable=True)       # FBA 配送费
    storage_share = Column(Numeric(18, 4), nullable=True)  # 仓储费分摊到单件
    ad_reserve = Column(Numeric(18, 4), nullable=True)   # 广告预留（不投广告=0）
    platform_fee_rate = Column(Float, nullable=True)     # 平台抽点

    total_cost = Column(Numeric(18, 2), nullable=True)            # 统一到售价币种
    margin = Column(Float, nullable=True)
    threshold = Column(Float, default=0.30, nullable=False)
    passes_threshold = Column(Boolean, nullable=True)    # 缺项时为 None，绝不默认 True
    missing_inputs = Column(JSON, nullable=True)
    rules = Column(JSON, nullable=True)                  # 采用的物流/费用规则与版本
    transit_days_max = Column(Integer, nullable=True)    # FBM 30 / FBA 90
    contains_test_data = Column(Boolean, default=False, nullable=False)
    test_fields = Column(JSON, nullable=True)
    computed_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    operator_id = Column(Integer, nullable=True)
    note = Column(Text, nullable=True)


class SelectionRiskCheck(OrgBase):
    """商标 / 外观专利检查记录（IP-01~04）：检索词、来源、附图、相似点。"""

    __tablename__ = "selection_risk_checks"
    item_id = Column(Integer, ForeignKey("selection_items.id"), nullable=False, index=True)
    check_type = Column(String(20), nullable=False)      # TRADEMARK|PATENT
    query_terms = Column(JSON, nullable=True)
    source = Column(String(200), nullable=True)          # USPTO/TESS/Google Patents…
    searched_at = Column(DateTime(timezone=True), nullable=True)
    matches = Column(JSON, nullable=True)                # [{title, serial, owner, url}]
    images = Column(JSON, nullable=True)                 # 专利附图 vs 1688 商品图
    similarity_note = Column(Text, nullable=True)
    similarity_level = Column(String(20), nullable=True)  # NONE|LOW|MEDIUM|HIGH|UNKNOWN
    conclusion = Column(String(20), nullable=True)       # RISK|CLEAR|UNKNOWN（线索，不是法律结论）
    evidence_url = Column(String(600), nullable=True)
    operator_id = Column(Integer, nullable=True)
    note = Column(Text, nullable=True)


class SelectionDecision(OrgBase):
    """尝试 / 放弃 / 恢复复查 —— 每次人工决定留痕（SE-08）。"""

    __tablename__ = "selection_decisions"
    item_id = Column(Integer, ForeignKey("selection_items.id"), nullable=False, index=True)
    decision = Column(String(20), nullable=False)        # TRY|ABANDON|RESTORE|HOLD
    reason = Column(Text, nullable=True)
    operator_id = Column(Integer, nullable=True)
    operator_name = Column(String(100), nullable=True)
    decided_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    context = Column(JSON, nullable=True)                # 当时的利润率/成本版本/风险结论快照


class SelectionQuestion(OrgBase):
    """待确认问题：明确「缺什么、要补什么」，补充后从对应环节继续（SE-04/SE-08）。"""

    __tablename__ = "selection_questions"
    item_id = Column(Integer, ForeignKey("selection_items.id"), nullable=False, index=True)
    stage = Column(String(30), nullable=False)
    code = Column(String(60), nullable=False)   # MISSING_LISTING_DATE|VARIANT_OWNERSHIP|SPEC_MISMATCH|
    #                                              PRICE_UNSTABLE|COST_UNVERIFIED|RULE_AMBIGUOUS|
    #                                              BRAND_RISK|IP_UNKNOWN|BULKY_UNCLEAR|AD_PLAN_UNKNOWN
    question = Column(Text, nullable=False)
    required_info = Column(Text, nullable=True)
    status = Column(String(20), default="OPEN", nullable=False)   # OPEN|RESOLVED|WAIVED
    answer = Column(Text, nullable=True)
    resolved_by = Column(Integer, nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)
