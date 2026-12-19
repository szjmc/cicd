"""全球商品数据中心（Global Product Data Hub）模型。

设计口径（对应需求《全球商品数据中心》§2~§9）：

- **地域 / 来源 / 平台 / 采集方式必须独立建模**：`dh_data_pool`（国内/国外）
  → `dh_region` → `dh_country` → `dh_platform` → `dh_data_source`（含采集方式），
  任何一层都不能用「字符串拼一拼」代替。
- **原始层不可被标准化层覆盖**：`dh_raw_data_asset` 只追加；标准化结果写在
  `dh_std_record`，统一资产写在 `dh_unified_product`，三层各自独立可追溯。
- **混合身份不等于合并**：`dh_product_identity`（内部 `global_product_id`）
  与 `dh_product_source_mapping`（外部 ID 映射 + 匹配状态）分开，
  只有 `match_status='CONFIRMED'` 才算同款，`SUSPECTED` 必须人工确认。
- 权限：`dh_data_permission` 控制数据集可见范围；企业内数据默认 `PRIVATE`。

表清单（需求 §9 MySQL 20 张 + 流水线必需的 2 张）：
dh_data_pool / dh_region / dh_country / dh_platform / dh_data_source /
dh_data_connector / dh_dataset / dh_dataset_version / dh_import_task /
dh_import_mapping / dh_import_error / dh_sync_task / dh_crawl_task /
dh_crawl_record / dh_raw_data_asset / dh_data_quality_report /
dh_product_identity / dh_product_source_mapping / dh_data_lineage /
dh_data_permission ／（流水线）dh_std_record / dh_unified_product
"""
from __future__ import annotations

from sqlalchemy import (JSON, Boolean, Column, Date, DateTime, Float, ForeignKey, Index,
                        Integer, Numeric, String, Text, UniqueConstraint)

from app.models.base import OrgBase


# --------------------------------------------------------------------- 目录（§2）
class DataPool(OrgBase):
    """一级数据池：OUTSIDE（国外）/ DOMESTIC（国内）。"""

    __tablename__ = "dh_data_pool"
    code = Column(String(40), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    pool_type = Column(String(20), nullable=False)      # OUTSIDE | DOMESTIC
    description = Column(Text, nullable=True)
    owner = Column(String(120), nullable=True)
    access_scope = Column(String(20), default="ORG", nullable=False)   # ORG | TENANT | PRIVATE
    is_active = Column(Boolean, default=True, nullable=False)
    __table_args__ = (UniqueConstraint("org_id", "code", name="uq_dh_pool_org_code"),)


class DataRegion(OrgBase):
    """地区：北美 / 欧洲 / 亚太 / 其他。"""

    __tablename__ = "dh_region"
    code = Column(String(20), nullable=False, index=True)     # NA | EU | APAC | OTHER
    name = Column(String(80), nullable=False)
    description = Column(Text, nullable=True)
    __table_args__ = (UniqueConstraint("org_id", "code", name="uq_dh_region_org_code"),)


class DataCountry(OrgBase):
    """国家/市场：ISO 码 + 站点 + 币种。"""

    __tablename__ = "dh_data_country"
    code = Column(String(10), nullable=False, index=True)      # US / DE / JP / CN
    name = Column(String(80), nullable=False)
    region_id = Column(Integer, ForeignKey("dh_region.id"), nullable=True, index=True)
    currency = Column(String(10), nullable=True)
    market_site = Column(String(60), nullable=True)            # amazon.com / amazon.de
    __table_args__ = (UniqueConstraint("org_id", "code", name="uq_dh_country_org_code"),)


class DataPlatform(OrgBase):
    """平台：Amazon / 1688 / 内部 ERP …

    `api_capability` 明确写「本平台是否开放官方 API」，未开放时页面不得显示为已实现。
    """

    __tablename__ = "dh_data_platform"
    code = Column(String(40), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    platform_type = Column(String(30), default="MARKETPLACE", nullable=False)  # MARKETPLACE|SUPPLY|INTERNAL|SOCIAL
    homepage = Column(String(300), nullable=True)
    api_capability = Column(String(20), default="UNKNOWN", nullable=False)     # OPEN|PARTNER_ONLY|NONE|UNKNOWN
    api_note = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    __table_args__ = (UniqueConstraint("org_id", "code", name="uq_dh_platform_org_code"),)


class DataSource(OrgBase):
    """数据源：池 + 地区 + 国家 + 平台 + **接入方式**（§2.3 关键原则）。"""

    __tablename__ = "dh_data_source"
    code = Column(String(60), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    pool_id = Column(Integer, ForeignKey("dh_data_pool.id"), nullable=False, index=True)
    region_id = Column(Integer, ForeignKey("dh_region.id"), nullable=True, index=True)
    country_id = Column(Integer, ForeignKey("dh_data_country.id"), nullable=True, index=True)
    platform_id = Column(Integer, ForeignKey("dh_data_platform.id"), nullable=True, index=True)
    # 接入方式（§3 十种）：FILE_XLSX/FILE_CSV/FILE_JSON/DOCUMENT/PLATFORM_API/
    # THIRD_PARTY_API/WEB_PUBLIC/COMPLIANT_CRAWL/INTERNAL_DB/MANUAL_ENTRY
    access_method = Column(String(30), nullable=False, index=True)
    source_kind = Column(String(20), default="EXTERNAL", nullable=False)   # EXTERNAL | INTERNAL
    credibility = Column(Float, default=0.6, nullable=False)               # 0~1 来源可信度
    credibility_basis = Column(String(300), nullable=True)
    access_scope = Column(String(20), default="ORG", nullable=False)
    owner = Column(String(120), nullable=True)
    status = Column(String(20), default="ACTIVE", nullable=False)          # ACTIVE|PAUSED|RETIRED
    license_note = Column(Text, nullable=True)                             # 合规/授权说明
    __table_args__ = (UniqueConstraint("org_id", "code", name="uq_dh_source_org_code"),)


# --------------------------------------------------------------------- 接入（§5）
class DataConnector(OrgBase):
    """API / 数据库连接器。凭据只存密文，接口返回掩码。"""

    __tablename__ = "dh_data_connector"
    name = Column(String(200), nullable=False)
    connector_type = Column(String(20), nullable=False)     # PLATFORM_API|THIRD_PARTY_API|INTERNAL_DB|OAUTH
    source_id = Column(Integer, ForeignKey("dh_data_source.id"), nullable=True, index=True)
    platform_id = Column(Integer, ForeignKey("dh_data_platform.id"), nullable=True, index=True)
    auth_type = Column(String(20), default="API_KEY", nullable=False)   # OAUTH|API_KEY|DB_PASSWORD
    auth_status = Column(String(24), default="NOT_CONFIGURED", nullable=False)
    # NOT_CONFIGURED | PENDING_AUTH | AUTHORIZED | EXPIRED | REVOKED | UNSUPPORTED
    credential_cipher = Column(Text, nullable=True)          # Fernet 密文，不含明文
    credential_hint = Column(String(120), nullable=True)     # 例如 结尾 4 位
    endpoint = Column(String(400), nullable=True)
    api_scopes = Column(JSON, nullable=True)
    data_scope = Column(JSON, nullable=True)                 # 站点/类目/字段范围
    sync_mode = Column(String(20), default="INCREMENTAL", nullable=False)  # FULL|INCREMENTAL
    sync_frequency = Column(String(40), nullable=True)       # hourly|daily|cron
    rate_limit_per_min = Column(Integer, nullable=True)
    retry_policy = Column(JSON, nullable=True)
    cursor = Column(String(200), nullable=True)
    last_sync_at = Column(DateTime(timezone=True), nullable=True)
    last_sync_status = Column(String(20), nullable=True)
    auth_expire_at = Column(DateTime(timezone=True), nullable=True)
    notes = Column(Text, nullable=True)
    __table_args__ = (UniqueConstraint("org_id", "name", name="uq_dh_connector_org_name"),)


class SyncTask(OrgBase):
    """连接器同步任务（全量/增量）。"""

    __tablename__ = "dh_sync_task"
    connector_id = Column(Integer, ForeignKey("dh_data_connector.id"), nullable=False, index=True)
    sync_type = Column(String(20), default="INCREMENTAL", nullable=False)
    status = Column(String(20), default="PENDING", nullable=False)   # PENDING|RUNNING|SUCCESS|PARTIAL|FAILED|BLOCKED
    pulled_rows = Column(Integer, default=0, nullable=False)
    created_rows = Column(Integer, default=0, nullable=False)
    updated_rows = Column(Integer, default=0, nullable=False)
    skipped_rows = Column(Integer, default=0, nullable=False)
    cursor_from = Column(String(200), nullable=True)
    cursor_to = Column(String(200), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    log = Column(JSON, nullable=True)
    error = Column(Text, nullable=True)
    blocked_reason = Column(Text, nullable=True)


class CrawlTask(OrgBase):
    """网页采集任务。

    合规约束写在表里而不是文档里：`respect_robots`、`compliance_note` 必填，
    `login_state` 只允许 PUBLIC / AUTHORIZED_ACCOUNT，**不支持绕过验证码/登录**。
    """

    __tablename__ = "dh_crawl_task"
    name = Column(String(200), nullable=False)
    source_id = Column(Integer, ForeignKey("dh_data_source.id"), nullable=True, index=True)
    platform_id = Column(Integer, ForeignKey("dh_data_platform.id"), nullable=True, index=True)
    target_url = Column(String(500), nullable=False)
    url_pattern = Column(String(300), nullable=True)
    rule = Column(JSON, nullable=True)                 # 采集规则（选择器/字段/XPath）
    fields = Column(JSON, nullable=True)
    frequency = Column(String(40), default="daily", nullable=False)
    concurrency = Column(Integer, default=1, nullable=False)
    rate_limit_per_min = Column(Integer, default=10, nullable=False)
    login_state = Column(String(24), default="PUBLIC", nullable=False)  # PUBLIC|AUTHORIZED_ACCOUNT
    respect_robots = Column(Boolean, default=True, nullable=False)
    compliance_note = Column(Text, nullable=True)
    queue_state = Column(String(20), default="IDLE", nullable=False)   # IDLE|QUEUED|RUNNING|PAUSED
    status = Column(String(20), default="ACTIVE", nullable=False)
    last_run_at = Column(DateTime(timezone=True), nullable=True)
    next_run_at = Column(DateTime(timezone=True), nullable=True)
    last_result = Column(JSON, nullable=True)
    quality_score = Column(Float, nullable=True)


class CrawlRecord(OrgBase):
    """单次采集结果：保留原始页面引用 + 原始值 + 采集时间。"""

    __tablename__ = "dh_crawl_record"
    crawl_task_id = Column(Integer, ForeignKey("dh_crawl_task.id"), nullable=False, index=True)
    url = Column(String(500), nullable=False)
    http_status = Column(Integer, nullable=True)
    fetched_at = Column(DateTime(timezone=True), nullable=True)
    raw_html_object_id = Column(Integer, ForeignKey("storage_objects.id"), nullable=True)
    parsed_fields = Column(JSON, nullable=True)     # 解析后字段
    raw_values = Column(JSON, nullable=True)        # 原文值（未清洗）
    quality_flags = Column(JSON, nullable=True)     # 缺失/解析失败/可疑
    source_time = Column(DateTime(timezone=True), nullable=True)
    note = Column(Text, nullable=True)


class CrawlKeywordObservation(OrgBase):
    """热门畅销词（自然流量词）观测点。

    每行 = 一次公开页面观测：某个搜索页给出的「相关搜索」词。
    **刻意不存搜索量 / 排名分 / 转化率** —— 页面不提供这些指标，
    存下来就等于编造。只存可回溯的事实：词、它由哪个种子词带出、
    在页面上的出现位置、来源 URL 与观测时间。
    """

    __tablename__ = "dh_crawl_keyword_observation"
    keyword = Column(String(200), nullable=False, index=True)
    seed_keyword = Column(String(200), nullable=True, index=True)
    position = Column(Integer, nullable=True)
    source_type = Column(String(30), default="RELATED_SEARCH", nullable=False)
    source_url = Column(String(500), nullable=True)
    snapshot_date = Column(String(10), nullable=False, index=True)
    observed_at = Column(DateTime(timezone=True), nullable=True)
    crawl_task_id = Column(Integer, ForeignKey("dh_crawl_task.id"), nullable=True, index=True)
    __table_args__ = (UniqueConstraint("org_id", "keyword", "seed_keyword", "snapshot_date",
                                       name="uq_dh_kw_org_keyword_seed_day"),)


class CrawlRankingObservation(OrgBase):
    """畅销榜（Best Sellers）观测点。

    每行 = 某个类目榜单上某天某名次的一个商品。
    ``rank`` 是页面上的名次（#1、#2 …）；``category`` 是榜单类目 slug。
    同样只存页面实际给出的字段，不推测销量。
    """

    __tablename__ = "dh_crawl_ranking_observation"
    category = Column(String(80), nullable=False, index=True)
    asin = Column(String(10), nullable=False, index=True)
    rank = Column(Integer, nullable=True)
    title = Column(String(1000), nullable=True)
    price = Column(Numeric(18, 2), nullable=True)
    # 页面上未经加工的价格文本：Amazon 有时会把小数点漏掉（"$58308"），
    # 留原文才能逐条核对 price 是怎么来的。
    price_raw = Column(String(60), nullable=True)
    currency = Column(String(10), nullable=True)
    rating = Column(Numeric(4, 2), nullable=True)
    review_count = Column(Integer, nullable=True)
    image_url = Column(String(1000), nullable=True)
    product_url = Column(String(1000), nullable=True)
    source_url = Column(String(500), nullable=True)
    snapshot_date = Column(String(10), nullable=False, index=True)
    observed_at = Column(DateTime(timezone=True), nullable=True)
    crawl_task_id = Column(Integer, ForeignKey("dh_crawl_task.id"), nullable=True, index=True)
    __table_args__ = (UniqueConstraint("org_id", "category", "asin", "snapshot_date",
                                       name="uq_dh_rank_org_cat_asin_day"),)


# --------------------------------------------------------------------- 数据集（§4）
class Dataset(OrgBase):
    """数据集：企业内部与外部数据统一管理，保留上传人/原件/版本/字段结构/权限。"""

    __tablename__ = "dh_dataset"
    dataset_code = Column(String(80), nullable=False, index=True)
    dataset_name = Column(String(200), nullable=False)
    dataset_description = Column(Text, nullable=True)
    data_pool_id = Column(Integer, ForeignKey("dh_data_pool.id"), nullable=False, index=True)
    region_id = Column(Integer, ForeignKey("dh_region.id"), nullable=True)
    country_id = Column(Integer, ForeignKey("dh_data_country.id"), nullable=True)
    platform_id = Column(Integer, ForeignKey("dh_data_platform.id"), nullable=True)
    source_id = Column(Integer, ForeignKey("dh_data_source.id"), nullable=True, index=True)
    data_type = Column(String(40), default="PRODUCT", nullable=False)   # PRODUCT|PRICE|SUPPLIER|SUPPLY|MARKET|REVIEW|INTERNAL
    dataset_owner = Column(String(120), nullable=True)
    tenant_id = Column(String(60), nullable=True, index=True)
    access_scope = Column(String(20), default="PRIVATE", nullable=False)  # PRIVATE|ORG|TENANT|PUBLIC
    schema_version = Column(String(20), default="v1", nullable=False)
    dataset_version = Column(Integer, default=1, nullable=False)
    update_strategy = Column(String(20), default="APPEND", nullable=False)  # APPEND|SNAPSHOT|UPSERT
    quality_status = Column(String(20), default="UNKNOWN", nullable=False)  # PASS|WARN|FAIL|UNKNOWN
    is_test_data = Column(Boolean, default=True, nullable=False)
    field_schema = Column(JSON, nullable=True)      # [{field,label,type,required,unit}]
    storage_object_id = Column(Integer, ForeignKey("storage_objects.id"), nullable=True)
    source_note = Column(Text, nullable=True)
    uploaded_by = Column(Integer, nullable=True)
    uploaded_at = Column(DateTime(timezone=True), nullable=True)
    row_count = Column(Integer, default=0, nullable=False)
    __table_args__ = (UniqueConstraint("org_id", "dataset_code", name="uq_dh_dataset_code"),)


class DatasetVersion(OrgBase):
    """数据集版本：只追加，导入新版本不得覆盖历史。"""

    __tablename__ = "dh_dataset_version"
    dataset_id = Column(Integer, ForeignKey("dh_dataset.id"), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    schema_version = Column(String(20), nullable=True)
    storage_object_id = Column(Integer, ForeignKey("storage_objects.id"), nullable=True)
    import_task_id = Column(Integer, nullable=True)
    row_count = Column(Integer, default=0, nullable=False)
    change_summary = Column(JSON, nullable=True)
    is_test_data = Column(Boolean, default=True, nullable=False)
    note = Column(Text, nullable=True)
    __table_args__ = (UniqueConstraint("dataset_id", "version", name="uq_dh_dataset_version"),)


# --------------------------------------------------------------------- 导入（§5.1）
class ImportTask(OrgBase):
    """导入批次：上传→安检→解析→映射→预览→校验→查重→确认→入库→报告。"""

    __tablename__ = "dh_import_task"
    batch_no = Column(String(60), nullable=False, index=True)
    dataset_id = Column(Integer, ForeignKey("dh_dataset.id"), nullable=True, index=True)
    data_source_id = Column(Integer, ForeignKey("dh_data_source.id"), nullable=True)
    pool_id = Column(Integer, ForeignKey("dh_data_pool.id"), nullable=True)
    import_type = Column(String(20), default="FILE", nullable=False)   # FILE|API|CRAWL|DB|MANUAL
    file_name = Column(String(300), nullable=True)
    file_ext = Column(String(20), nullable=True)
    file_size = Column(Integer, nullable=True)
    file_md5 = Column(String(64), nullable=True, index=True)
    storage_object_id = Column(Integer, ForeignKey("storage_objects.id"), nullable=True)
    encoding = Column(String(30), nullable=True)
    sheet_name = Column(String(120), nullable=True)
    status = Column(String(24), default="STAGED", nullable=False)
    # STAGED|PARSED|MAPPED|VALIDATED|COMMITTED|PARTIAL|FAILED|ROLLED_BACK
    total_rows = Column(Integer, default=0, nullable=False)
    success_rows = Column(Integer, default=0, nullable=False)
    failed_rows = Column(Integer, default=0, nullable=False)
    duplicate_rows = Column(Integer, default=0, nullable=False)
    mapping_version = Column(String(20), default="m1", nullable=False)
    idempotency_key = Column(String(120), nullable=True, index=True)
    detected_headers = Column(JSON, nullable=True)
    parse_meta = Column(JSON, nullable=True)
    report = Column(JSON, nullable=True)          # 导入报告
    error_summary = Column(JSON, nullable=True)
    duplicate_of_task_id = Column(Integer, nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)


class ImportMapping(OrgBase):
    """字段映射（可保存为模板，跨批次复用）。"""

    __tablename__ = "dh_import_mapping"
    import_task_id = Column(Integer, ForeignKey("dh_import_task.id"), nullable=True, index=True)
    dataset_id = Column(Integer, ForeignKey("dh_dataset.id"), nullable=True, index=True)
    source_field = Column(String(200), nullable=False)
    target_field = Column(String(120), nullable=True)
    transform = Column(String(60), nullable=True)     # trim|number|date|currency|lower|none
    required = Column(Boolean, default=False, nullable=False)
    sample_value = Column(String(300), nullable=True)
    mapping_version = Column(String(20), default="m1", nullable=False)
    is_template = Column(Boolean, default=False, nullable=False)
    target_type = Column(String(20), nullable=True)


class ImportError(OrgBase):
    """校验/入库失败行：保留原始行，支持错误行下载与人工修正后重试。"""

    __tablename__ = "dh_import_error"
    import_task_id = Column(Integer, ForeignKey("dh_import_task.id"), nullable=False, index=True)
    row_no = Column(Integer, nullable=False)
    column_name = Column(String(120), nullable=True)
    error_code = Column(String(60), nullable=False)
    error_message = Column(Text, nullable=True)
    severity = Column(String(20), default="ERROR", nullable=False)   # ERROR|WARN
    raw_row = Column(JSON, nullable=True)


# --------------------------------------------------------------------- 原始资产（§6）
class RawDataAsset(OrgBase):
    """Raw 层：原始文件 / API 响应 / 页面 / 库表抽取，只追加，不覆盖。"""

    __tablename__ = "dh_raw_data_asset"
    asset_type = Column(String(24), nullable=False)      # FILE|API_RESPONSE|PAGE|DB_EXTRACT|DOCUMENT
    pool_id = Column(Integer, ForeignKey("dh_data_pool.id"), nullable=True, index=True)
    source_id = Column(Integer, ForeignKey("dh_data_source.id"), nullable=True, index=True)
    dataset_id = Column(Integer, ForeignKey("dh_dataset.id"), nullable=True, index=True)
    import_task_id = Column(Integer, ForeignKey("dh_import_task.id"), nullable=True, index=True)
    connector_id = Column(Integer, ForeignKey("dh_data_connector.id"), nullable=True)
    crawl_task_id = Column(Integer, ForeignKey("dh_crawl_task.id"), nullable=True)
    storage_object_id = Column(Integer, ForeignKey("storage_objects.id"), nullable=True)
    file_name = Column(String(300), nullable=True)
    md5 = Column(String(64), nullable=True, index=True)
    size_bytes = Column(Integer, nullable=True)
    captured_at = Column(DateTime(timezone=True), nullable=True)
    source_url = Column(String(500), nullable=True)
    payload_meta = Column(JSON, nullable=True)
    row_count = Column(Integer, nullable=True)
    is_test_data = Column(Boolean, default=True, nullable=False)


# --------------------------------------------------------------------- 流水线（§6/§7）
class StdRecord(OrgBase):
    """Standardized 层：逐行标准化结果；失败行进 `status='EXCEPTION'` + `error_reason`。"""

    __tablename__ = "dh_std_record"
    dataset_id = Column(Integer, ForeignKey("dh_dataset.id"), nullable=True, index=True)
    import_task_id = Column(Integer, ForeignKey("dh_import_task.id"), nullable=True, index=True)
    raw_asset_id = Column(Integer, ForeignKey("dh_raw_data_asset.id"), nullable=True, index=True)
    row_no = Column(Integer, nullable=False)
    status = Column(String(20), default="STANDARDIZED", nullable=False)  # STANDARDIZED|EXCEPTION|UNIFIED
    error_reason = Column(Text, nullable=True)
    std_fields = Column(JSON, nullable=True)
    dedupe_key = Column(String(200), nullable=True, index=True)
    dedupe_of_id = Column(Integer, nullable=True)     # 同批/历史重复指向原记录，原记录保留
    pool_id = Column(Integer, ForeignKey("dh_data_pool.id"), nullable=True, index=True)
    country_code = Column(String(10), nullable=True)
    platform_code = Column(String(40), nullable=True)
    access_method = Column(String(30), nullable=True)
    quality_flags = Column(JSON, nullable=True)
    lineage_id = Column(Integer, nullable=True)
    unified_product_id = Column(Integer, nullable=True)
    is_test_data = Column(Boolean, default=True, nullable=False)


class UnifiedProduct(OrgBase):
    """Unified 层：统一商品资产（SPU/SKU/Listing/供应商报价都落到这里再挂身份）。"""

    __tablename__ = "dh_unified_product"
    unified_code = Column(String(80), nullable=False, index=True)
    global_product_id = Column(Integer, ForeignKey("dh_product_identity.id"), nullable=True, index=True)
    source_id = Column(Integer, ForeignKey("dh_data_source.id"), nullable=True, index=True)
    dataset_id = Column(Integer, ForeignKey("dh_dataset.id"), nullable=True)
    std_record_id = Column(Integer, ForeignKey("dh_std_record.id"), nullable=True)
    pool_id = Column(Integer, ForeignKey("dh_data_pool.id"), nullable=True, index=True)
    region_code = Column(String(20), nullable=True)
    country_code = Column(String(10), nullable=True, index=True)
    platform_code = Column(String(40), nullable=True, index=True)
    access_method = Column(String(30), nullable=True)
    record_type = Column(String(20), default="LISTING", nullable=False)  # LISTING|SUPPLIER_OFFER|INTERNAL
    title = Column(String(600), nullable=True)
    brand = Column(String(200), nullable=True)
    category = Column(String(120), nullable=True)
    model = Column(String(120), nullable=True)
    spec = Column(String(300), nullable=True)
    bundle_pieces = Column(Integer, nullable=True)
    gtin = Column(String(40), nullable=True)
    external_id = Column(String(80), nullable=True, index=True)   # ASIN / 1688 offerId / 内部编码
    sku_code = Column(String(80), nullable=True)
    price = Column(Numeric(18, 4), nullable=True)
    currency = Column(String(10), nullable=True)
    price_cny = Column(Numeric(18, 4), nullable=True)
    fx_rate = Column(Numeric(18, 8), nullable=True)
    supplier_name = Column(String(200), nullable=True)
    moq = Column(Integer, nullable=True)
    url = Column(String(500), nullable=True)
    image_url = Column(String(500), nullable=True)
    observed_at = Column(DateTime(timezone=True), nullable=True)
    data_quality_score = Column(Float, nullable=True)
    quality_status = Column(String(20), default="UNKNOWN", nullable=False)
    has_missing_fields = Column(Boolean, default=False, nullable=False)
    is_zero_value = Column(JSON, nullable=True)     # 真实零值字段（与缺失区分）
    lineage_id = Column(Integer, nullable=True)
    is_test_data = Column(Boolean, default=True, nullable=False)


# --------------------------------------------------------------------- 质量 / 身份 / 血缘 / 权限（§7/§8）
class DataQualityReport(OrgBase):
    """质量报告：六个维度分开打分，缺失/失败/零值分别计数。"""

    __tablename__ = "dh_data_quality_report"
    scope_type = Column(String(20), nullable=False)      # DATASET|IMPORT_TASK|RAW_ASSET|UNIFIED_PRODUCT
    scope_id = Column(Integer, nullable=False, index=True)
    dataset_id = Column(Integer, ForeignKey("dh_dataset.id"), nullable=True, index=True)
    overall_score = Column(Float, nullable=True)
    status = Column(String(20), default="UNKNOWN", nullable=False)   # PASS|WARN|FAIL
    dimensions = Column(JSON, nullable=True)      # {completeness, accuracy, consistency, uniqueness, timeliness, credibility}
    metrics = Column(JSON, nullable=True)         # 明细计数
    issues = Column(JSON, nullable=True)
    rule_version = Column(String(20), default="q1", nullable=False)
    checked_at = Column(DateTime(timezone=True), nullable=True)


class ProductIdentity(OrgBase):
    """内部商品身份：global_product_id + 类型（SPU/SKU/LISTING/VARIANT/INTERNAL/SUPPLIER/BUNDLE）。"""

    __tablename__ = "dh_product_identity"
    global_product_id = Column(String(60), nullable=False, index=True)
    identity_type = Column(String(20), default="SPU", nullable=False)
    spu_code = Column(String(80), nullable=True)
    sku_code = Column(String(80), nullable=True)
    title = Column(String(600), nullable=True)
    brand = Column(String(200), nullable=True)
    model = Column(String(120), nullable=True)
    category = Column(String(120), nullable=True)
    gtin = Column(String(40), nullable=True)
    bundle_pieces = Column(Integer, nullable=True)
    status = Column(String(20), default="ACTIVE", nullable=False)   # ACTIVE|MERGED|SPLIT|RETIRED
    canonical = Column(Boolean, default=True, nullable=False)
    merged_into = Column(String(60), nullable=True)
    note = Column(Text, nullable=True)
    __table_args__ = (UniqueConstraint("org_id", "global_product_id", name="uq_dh_identity_gid"),)


class ProductSourceMapping(OrgBase):
    """外部商品 ID ↔ 内部身份；`match_status` 决定是否算同款。"""

    __tablename__ = "dh_product_source_mapping"
    global_product_id = Column(String(60), nullable=False, index=True)
    identity_id = Column(Integer, ForeignKey("dh_product_identity.id"), nullable=True)
    unified_product_id = Column(Integer, ForeignKey("dh_unified_product.id"), nullable=True, index=True)
    source_id = Column(Integer, ForeignKey("dh_data_source.id"), nullable=True)
    pool_id = Column(Integer, ForeignKey("dh_data_pool.id"), nullable=True)
    country_code = Column(String(10), nullable=True)
    platform_code = Column(String(40), nullable=True)
    external_id = Column(String(80), nullable=True, index=True)
    external_sku = Column(String(80), nullable=True)
    match_method = Column(String(30), nullable=False)   # PLATFORM_ID|GTIN|BRAND_MODEL|SPEC|IMAGE|TEXT|MANUAL
    match_status = Column(String(24), nullable=False)   # CONFIRMED|SUSPECTED|SPEC_MISMATCH|BUNDLE_DIFF|UNKNOWN|DETACHED
    confidence = Column(Float, nullable=True)
    evidence = Column(JSON, nullable=True)
    confirmed_by = Column(Integer, nullable=True)
    confirmed_at = Column(DateTime(timezone=True), nullable=True)
    __table_args__ = (Index("ix_dh_mapping_gid_status", "global_product_id", "match_status"),)


class DataLineage(OrgBase):
    """血缘：一条数据从哪来、经过哪些批次/版本/清洗/质量检查、被谁用过。"""

    __tablename__ = "dh_data_lineage"
    entity_type = Column(String(30), nullable=False)     # RAW_ASSET|STD_RECORD|UNIFIED_PRODUCT
    entity_id = Column(Integer, nullable=False, index=True)
    dataset_id = Column(Integer, ForeignKey("dh_dataset.id"), nullable=True, index=True)
    dataset_version = Column(Integer, nullable=True)
    source_id = Column(Integer, ForeignKey("dh_data_source.id"), nullable=True, index=True)
    import_task_id = Column(Integer, ForeignKey("dh_import_task.id"), nullable=True)
    raw_asset_id = Column(Integer, ForeignKey("dh_raw_data_asset.id"), nullable=True)
    mapping_version = Column(String(20), nullable=True)
    cleaning_task = Column(String(80), nullable=True)
    quality_report_id = Column(Integer, nullable=True)
    pool_code = Column(String(40), nullable=True)
    region_code = Column(String(20), nullable=True)
    country_code = Column(String(10), nullable=True)
    platform_code = Column(String(40), nullable=True)
    access_method = Column(String(30), nullable=True)
    collected_at = Column(DateTime(timezone=True), nullable=True)
    chain = Column(JSON, nullable=True)                  # 完整链路快照（用于前端时间线）
    consumed_by = Column(JSON, nullable=True)            # [{module, endpoint/action, at, user_id}]


class DataPermission(OrgBase):
    """数据集权限：企业内数据默认 PRIVATE，只有被授权的主体可访问。"""

    __tablename__ = "dh_data_permission"
    dataset_id = Column(Integer, ForeignKey("dh_dataset.id"), nullable=True, index=True)
    pool_id = Column(Integer, ForeignKey("dh_data_pool.id"), nullable=True, index=True)
    subject_type = Column(String(20), nullable=False)    # TENANT|ORG|ROLE|USER
    subject_id = Column(String(80), nullable=True)
    subject_name = Column(String(200), nullable=True)
    access_level = Column(String(20), default="READ", nullable=False)   # READ|READ_WRITE
    reason = Column(String(300), nullable=True)
    granted_by = Column(Integer, nullable=True)
    expire_at = Column(DateTime(timezone=True), nullable=True)
