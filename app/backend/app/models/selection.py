"""商品选品域。"""
from sqlalchemy import (Boolean, Column, DateTime, Float, ForeignKey, Integer, JSON, Numeric,
                        String, Text)
from app.models.base import OrgBase, utcnow


class ProductResearchProfile(OrgBase):
    __tablename__ = "product_research_profiles"
    name = Column(String(500), nullable=False)
    category = Column(String(200), nullable=True)
    target_platform = Column(String(100), nullable=True)
    target_market = Column(String(100), nullable=True)
    # 选品看板卡片元数据：可选关联候选 SKU 与审核使用的商品媒体。
    # 它们是研究档案字段，不自动创建/修改正式 commerce ProductSku。
    sku = Column(String(200), nullable=True)
    main_image_url = Column(String(1000), nullable=True)
    image_urls = Column(JSON, nullable=True)
    video_urls = Column(JSON, nullable=True)
    status = Column(String(50), default="RESEARCH", nullable=False)  # RESEARCH|SCREENED|REVIEWED|DECIDED（调研|初筛|已复核|已决策）
    notes = Column(Text, nullable=True)
    data_source = Column(String(50), default="MOCK", nullable=False)


class ProductResearchSource(OrgBase):
    __tablename__ = "product_research_sources"
    profile_id = Column(Integer, ForeignKey("product_research_profiles.id"), nullable=False, index=True)
    source_type = Column(String(50), nullable=False)  # INTERNAL|PAID_EXTERNAL|OPEN_PUBLIC|MOCK（内部|付费外部|公开|模拟）
    source_name = Column(String(300), nullable=False)
    reference = Column(String(500), nullable=True)
    fetched_at = Column(DateTime(timezone=True), nullable=True)
    confidence = Column(Float, nullable=True)
    payload = Column(JSON, nullable=True)


class ProductWeeklyFact(OrgBase):
    __tablename__ = "product_weekly_facts"
    profile_id = Column(Integer, ForeignKey("product_research_profiles.id"), nullable=False, index=True)
    week_start = Column(DateTime(timezone=True), nullable=False)
    net_sales_qty = Column(Integer, default=0, nullable=False)
    net_revenue = Column(Numeric(18, 2), default=0.0, nullable=False)
    gross_profit = Column(Numeric(18, 2), nullable=True)
    competition_index = Column(Float, nullable=True)
    trend_score = Column(Float, nullable=True)
    currency = Column(String(10), default="USD", nullable=False)
    data_source = Column(String(50), default="MOCK", nullable=False)


class ProductSelectionResult(OrgBase):
    __tablename__ = "product_selection_results"
    profile_id = Column(Integer, ForeignKey("product_research_profiles.id"), nullable=False, index=True)
    total_score = Column(Float, nullable=False)
    score_breakdown = Column(JSON, nullable=True)
    competition_score = Column(Float, nullable=True)
    profit_score = Column(Float, nullable=True)
    trend_score = Column(Float, nullable=True)
    estimated_cost = Column(Numeric(18, 4), nullable=True)
    estimated_profit = Column(Numeric(18, 2), nullable=True)
    currency = Column(String(10), default="USD", nullable=False)
    recommendation = Column(String(50), nullable=True)  # PRODUCE|SUPPLEMENT|DELIST|REVIEW（生产|补货|下架|待观察）
    has_unknown_cost = Column(Boolean, default=False, nullable=False)


class ProductReview(OrgBase):
    __tablename__ = "product_reviews"
    profile_id = Column(Integer, ForeignKey("product_research_profiles.id"), nullable=False, index=True)
    reviewer_id = Column(Integer, nullable=True)
    decision = Column(String(50), nullable=False)  # APPROVE|REJECT|REVISE（通过|驳回|要求修改）
    comment = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class ProductTestDecision(OrgBase):
    __tablename__ = "product_test_decisions"
    profile_id = Column(Integer, ForeignKey("product_research_profiles.id"), nullable=False, index=True)
    decision = Column(String(50), nullable=False)  # PRODUCE|SUPPLEMENT|DELIST（生产|补货|下架）
    reason = Column(Text, nullable=True)
    decided_by = Column(Integer, nullable=True)
    decided_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
