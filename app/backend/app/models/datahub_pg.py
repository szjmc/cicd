"""全球商品数据中心 · PostgreSQL 分析层（§9 存储划分）。

MySQL 存 22 张 `dh_*` 事实/主数据表；PG 只放**可聚合、可回溯时间序列**的分析表：

1. `dh_pg_product_analysis`  标准化商品分析（类目/品牌/价格带/竞争度）
2. `dh_pg_price_history`     价格历史（观察价，含汇率折算与观察时间）
3. `dh_pg_sales_observation` 市场销量观察（公开数据，**不与真实经营销量混算**）
4. `dh_pg_review_insight`    评论分析（痛点/卖点/星级分布）
5. `dh_pg_trend_signal`      趋势信号（搜索/BSR/社媒热度）
6. `dh_pg_market_snapshot`   市场快照（某国某类目某时点的容量与集中度）
7. `dh_pg_rd_opportunity`    研发机会（由标准化资产推导，供自研模块调用）

跨库外键由 `gen_split_ddl.py` 主动丢弃（MySQL ↔ PG 跨库），关联列一律建索引，
一致性由同步链路保证。
"""
from __future__ import annotations

from sqlalchemy import JSON, Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer, Numeric, String, Text

from app.models.base import OrgBase


class DhProductAnalysis(OrgBase):
    __tablename__ = "dh_pg_product_analysis"

    global_product_id = Column(String(60), nullable=True, index=True)
    unified_product_id = Column(Integer, nullable=True, index=True)
    dataset_id = Column(Integer, nullable=True, index=True)
    country_code = Column(String(10), nullable=True, index=True)
    platform_code = Column(String(40), nullable=True, index=True)
    category = Column(String(120), nullable=True)
    brand = Column(String(200), nullable=True)
    price_band = Column(String(24), nullable=True)          # LOW|MID|HIGH|PREMIUM
    price_min = Column(Numeric(18, 4), nullable=True)
    price_median = Column(Numeric(18, 4), nullable=True)
    price_max = Column(Numeric(18, 4), nullable=True)
    listing_count = Column(Integer, nullable=True)
    competition_index = Column(Float, nullable=True)        # 0~1，越高越红海
    demand_index = Column(Float, nullable=True)
    opportunity_index = Column(Float, nullable=True)
    analysis_date = Column(Date, nullable=True, index=True)
    is_test_data = Column(Boolean, default=True, nullable=False)


class DhPriceHistory(OrgBase):
    __tablename__ = "dh_pg_price_history"

    unified_product_id = Column(Integer, nullable=True, index=True)
    global_product_id = Column(String(60), nullable=True, index=True)
    platform_code = Column(String(40), nullable=True)
    country_code = Column(String(10), nullable=True)
    external_id = Column(String(80), nullable=True, index=True)
    price = Column(Numeric(18, 4), nullable=True)
    currency = Column(String(10), nullable=True)
    price_cny = Column(Numeric(18, 4), nullable=True)
    fx_rate = Column(Numeric(18, 8), nullable=True)
    coupon = Column(Numeric(18, 4), nullable=True)
    is_promo = Column(Boolean, default=False, nullable=False)
    observed_at = Column(DateTime(timezone=True), nullable=True, index=True)
    source_id = Column(Integer, nullable=True)
    access_method = Column(String(30), nullable=True)
    # 缺失 / 采集失败 / 真实零值 三分（需求 §7）
    value_state = Column(String(16), default="OBSERVED", nullable=False)  # OBSERVED|MISSING|FETCH_FAILED|ZERO
    lineage_id = Column(Integer, nullable=True)
    is_test_data = Column(Boolean, default=True, nullable=False)


class DhSalesObservation(OrgBase):
    """公开市场销量观察。与 `sku_daily_sales`（自家真实经营）严格分开，禁止合并统计。"""

    __tablename__ = "dh_pg_sales_observation"

    unified_product_id = Column(Integer, nullable=True, index=True)
    global_product_id = Column(String(60), nullable=True, index=True)
    platform_code = Column(String(40), nullable=True)
    country_code = Column(String(10), nullable=True, index=True)
    category = Column(String(120), nullable=True)
    observed_date = Column(Date, nullable=True, index=True)
    bsr_rank = Column(Integer, nullable=True)
    category_rank = Column(Integer, nullable=True)
    est_monthly_qty = Column(Integer, nullable=True)      # 估算值，字段名带 est_ 前缀
    est_method = Column(String(60), nullable=True)
    review_count = Column(Integer, nullable=True)
    rating = Column(Float, nullable=True)
    value_state = Column(String(16), default="OBSERVED", nullable=False)
    source_id = Column(Integer, nullable=True)
    access_method = Column(String(30), nullable=True)
    is_test_data = Column(Boolean, default=True, nullable=False)


class DhReviewInsight(OrgBase):
    __tablename__ = "dh_pg_review_insight"

    global_product_id = Column(String(60), nullable=True, index=True)
    unified_product_id = Column(Integer, nullable=True)
    platform_code = Column(String(40), nullable=True)
    country_code = Column(String(10), nullable=True)
    review_total = Column(Integer, nullable=True)
    rating_avg = Column(Float, nullable=True)
    star_distribution = Column(JSON, nullable=True)     # {"1": n, ...}
    pain_points = Column(JSON, nullable=True)           # [{topic, count, sample}]
    selling_points = Column(JSON, nullable=True)
    sentiment = Column(Float, nullable=True)            # -1~1
    analyzed_at = Column(DateTime(timezone=True), nullable=True)
    is_test_data = Column(Boolean, default=True, nullable=False)


class DhTrendSignal(OrgBase):
    __tablename__ = "dh_pg_trend_signal"

    signal_type = Column(String(30), nullable=False)     # SEARCH|BSR|SOCIAL|GOOGLE_TRENDS
    keyword = Column(String(200), nullable=True, index=True)
    category = Column(String(120), nullable=True)
    country_code = Column(String(10), nullable=True)
    platform_code = Column(String(40), nullable=True)
    observed_date = Column(Date, nullable=True, index=True)
    signal_score = Column(Float, nullable=True)
    change_pct = Column(Float, nullable=True)
    momentum = Column(String(20), nullable=True)         # RISING|STABLE|DECLINING
    source_id = Column(Integer, nullable=True)
    is_test_data = Column(Boolean, default=True, nullable=False)


class DhMarketSnapshot(OrgBase):
    __tablename__ = "dh_pg_market_snapshot"

    snapshot_date = Column(Date, nullable=True, index=True)
    country_code = Column(String(10), nullable=True, index=True)
    platform_code = Column(String(40), nullable=True)
    category = Column(String(120), nullable=True, index=True)
    listing_count = Column(Integer, nullable=True)
    brand_count = Column(Integer, nullable=True)
    avg_price = Column(Numeric(18, 4), nullable=True)
    median_price = Column(Numeric(18, 4), nullable=True)
    top10_share = Column(Float, nullable=True)           # 集中度
    new_listing_ratio = Column(Float, nullable=True)
    est_market_qty = Column(Integer, nullable=True)
    est_market_value = Column(Numeric(20, 4), nullable=True)
    metrics = Column(JSON, nullable=True)
    is_test_data = Column(Boolean, default=True, nullable=False)


class DhRdOpportunity(OrgBase):
    """研发机会：只由标准化后的统一资产推导，供研发模块经统一数据服务调用。"""

    __tablename__ = "dh_pg_rd_opportunity"

    opportunity_code = Column(String(60), nullable=False, index=True)
    source_global_product_id = Column(String(60), nullable=True, index=True)
    category = Column(String(120), nullable=True)
    country_code = Column(String(10), nullable=True)
    platform_code = Column(String(40), nullable=True)
    title = Column(String(400), nullable=True)
    pain_point = Column(Text, nullable=True)
    spec_gap = Column(Text, nullable=True)
    price_target = Column(Numeric(18, 4), nullable=True)
    est_margin = Column(Float, nullable=True)
    demand_score = Column(Float, nullable=True)
    competition_score = Column(Float, nullable=True)
    composite_score = Column(Float, nullable=True)
    status = Column(String(20), default="NEW", nullable=False)   # NEW|EVALUATING|ADOPTED|REJECTED
    evidence = Column(JSON, nullable=True)
    lineage_id = Column(Integer, nullable=True)
    is_test_data = Column(Boolean, default=True, nullable=False)
