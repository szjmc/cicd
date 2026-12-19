"""表级数据存储归属（五库划分的唯一事实来源）。

设计口径（2026-11-18 与需求方确认）：

- **MySQL —— 业务主库（权威来源）**：用户/角色/权限、商品/SKU、订单、库存、供应商、采购订单、
  业务操作记录（审计、登录、Outbox、文件元数据、客服会话、补货单据、内容任务等）。
  一切写操作先落这里，保证事务性与行级一致性。
- **PostgreSQL —— 分析库（副本）**：销售历史、预测任务/结果、算法评估、模型运行记录、
  分析宽表、BI 指标定义、同步对账元数据。只从 MySQL 同步而来，不直接对外提供写服务。
- **Redis —— 会话与瞬时状态**：用户会话、热点业务缓存、Agent 短期上下文、任务状态、限流计数。
  不落关系库表；本仓库当前用内存实现 + `async_tasks`/`task_logs` 兜底（见 docs 说明）。
- **Milvus —— 向量**：商品/客服/文档/运营政策向量。本地实现以 PostgreSQL 的
  `vector_embeddings` 表模拟同一语义，切换 Milvus 只需改 `VECTOR_STORE_PROVIDER`。
- **MinIO —— 文件体**：Excel/CSV、商品图片、原始文档、知识库原文件、模型文件、导出报告。
  关系库里只保留元数据（`storage_objects` / `file_records`）。

本模块被 DDL 生成脚本、数据生成脚本、同步脚本共同引用，避免出现「文档一套、代码另一套」。
"""
from __future__ import annotations

# --------------------------------------------------------------------------- 归属常量
MYSQL = "mysql"
POSTGRES = "postgresql"
REDIS = "redis"
MILVUS = "milvus"
MINIO = "minio"

#: MySQL 业务主库：按业务域分组，便于逐模块割接与排期
MYSQL_TABLES: dict[str, tuple[str, ...]] = {
    "用户与权限": (
        "organizations", "users", "roles", "permissions", "user_roles", "role_permissions",
    ),
    "业务操作记录": (
        "audit_logs", "login_logs", "outbox_events", "outbox_dead_letters",
        "external_connections", "external_sync_logs", "order_sync_logs",
    ),
    "商品与主数据": (
        "platforms", "stores", "warehouses", "suppliers",
        "products", "product_skus", "supplier_skus",
    ),
    "订单": ("orders", "order_items"),
    "库存": ("inventory_positions", "inventory_transactions"),
    "采购与履约": (
        "purchase_orders", "purchase_order_items",
        "inbound_records", "inbound_inspections", "shipment_records",
    ),
    "选品（M4）": (
        "demand_profiles", "product_research_profiles", "product_research_sources",
        "product_weekly_facts", "product_selection_results", "product_reviews",
        "product_test_decisions",
        # 选品工作台 v2（需求 §3~§8）：任务、商品库、每日快照、1688 核价、测算、风险、决策、待确认
        "selection_runs", "selection_items", "selection_snapshots", "selection_offers",
        "selection_cost_models", "selection_risk_checks", "selection_decisions",
        "selection_questions",
        # 动态经营环境分析与智能选品策略调整中心（需求 §2~§8）
        "env_sources", "env_documents", "env_events", "cost_parameters",
        "cost_parameter_versions", "param_change_requests", "recalc_tasks",
        "scenario_runs", "strategy_profiles",
        # D1–D7 动态成本与风险决策规则（16 表）
        "env_event_sources", "env_event_versions", "env_event_approvals",
        "duty_rules", "product_customs_profiles", "duty_calculations", "credibility_rules",
        "supplier_quote_history", "supplier_quote_reviews", "scenario_profiles",
        "rd_projects", "product_rd_cost_items", "product_amortization_records",
        "exchange_rate_history", "product_cost_snapshots", "product_profit_snapshots",
    ),
    "补货单据（M6）": (
        "replenishment_cost_cards", "replenishment_rules", "replenishment_plans",
        "replenishment_items", "replenishment_tasks", "replenishment_approvals",
        "replenishment_snapshots", "replenishment_events",
    ),
    "客服（M1）": (
        "customer_conversations", "customer_messages", "customer_products",
        "customer_tickets", "customer_ticket_events", "customer_approvals",
        "customer_knowledge_documents",
    ),
    "BI 配置（M2/M3）": (
        "dashboards", "dashboard_versions", "dashboard_cards",
        "bi_conversations", "bi_conversation_turns", "bi_query_logs",
    ),
    "内容创作（M7）": (
        "content_generation_tasks", "content_generation_results", "content_assets",
        "content_reviews", "content_workflows",
    ),
    "文件元数据（文件体在 MinIO）": (
        "storage_objects", "storage_upload_tasks", "storage_access_logs",
        "storage_object_aliases", "file_records",
    ),
    "知识库文档元数据": ("knowledge_bases", "knowledge_documents"),
    "Agent 运行记录": ("agent_runs", "agent_messages", "skill_executions"),
    "任务状态（Redis 缓存 + 库内兜底）": ("task_logs", "async_tasks"),
    "全球数据中心（M8）": (
        # 目录：数据池 / 地区 / 国家 / 平台 / 数据源（采集方式独立成列，绝不合并）
        "dh_data_pool", "dh_region", "dh_data_country", "dh_data_platform", "dh_data_source",
        # 接入：连接器、同步任务、采集任务与采集结果
        "dh_data_connector", "dh_sync_task", "dh_crawl_task", "dh_crawl_record",
        # 数据集与版本（只追加，不覆盖历史）
        "dh_dataset", "dh_dataset_version",
        # 导入全链路：批次 / 字段映射 / 失败行
        "dh_import_task", "dh_import_mapping", "dh_import_error",
        # Raw 层原始资产 + Standardized 层 + Unified 层
        "dh_raw_data_asset", "dh_std_record", "dh_unified_product",
        # 治理：质量 / 身份 / 映射 / 血缘 / 权限
        "dh_data_quality_report", "dh_product_identity", "dh_product_source_mapping",
        "dh_data_lineage", "dh_data_permission",
    ),
}

#: PostgreSQL 分析库
POSTGRES_TABLES: dict[str, tuple[str, ...]] = {
    "销售历史": ("sku_daily_sales",),
    "预测模型与运行记录": (
        "forecast_model_definitions", "forecast_model_versions", "forecast_features",
        "forecast_tasks", "forecast_runs", "forecast_results",
        "forecast_evaluations", "forecast_backtest_runs",
    ),
    "指标定义": ("bi_metric_definitions",),
    "知识库分片与向量（向量副本，正式版落 Milvus）": (
        "knowledge_chunks", "vector_embeddings",
    ),
    "全球数据中心分析（M8）": (
        "dh_pg_product_analysis", "dh_pg_price_history", "dh_pg_sales_observation",
        "dh_pg_review_insight", "dh_pg_trend_signal", "dh_pg_market_snapshot",
        "dh_pg_rd_opportunity",
    ),
}

#: 分析侧新增宽表与同步元数据（不属于 ORM 模型，由 DDL 脚本创建）
POSTGRES_EXTRA_TABLES: dict[str, tuple[str, ...]] = {
    "分析宽表": (
        "fact_sku_daily_sales", "fact_platform_daily_sales", "fact_forecast_accuracy",
    ),
    "同步元数据": (
        "sync_source_offset", "sync_consumed_event", "sync_batch_log", "sync_reconcile_report",
    ),
}

#: Redis 承载的内容（不建关系表，列出以便与实现对照）
REDIS_KEYS = {
    "用户会话": "session:{user_id}:{jti}",
    "热点业务缓存": "cache:product:{sku_id} / cache:dashboard:{id}",
    "Agent 短期上下文": "agent:ctx:{run_id}",
    "任务状态": "task:{task_id}:status",
    "限流信息": "rate:{scope}:{key}",
    "数据中心任务状态与进度": "dh:task:{task_id}:status / dh:task:{task_id}:progress",
    "数据中心队列": "dh:queue:{queue_name}（导入 / 采集 / 标准化 / 同步）",
    "连接器限流": "dh:ratelimit:{connector_id}:{window}",
    "数据集短期缓存": "dh:cache:dataset:{dataset_id}:v{version}",
}

#: Milvus 集合
MILVUS_COLLECTIONS = (
    "product_knowledge", "customer_service_kb", "product_documents", "ops_policy",
    # 数据中心（需求 §9）：商品描述 / 评论痛点 / 需求画像 / 商品知识 / 供应链 / 研发知识
    "dh_product_description", "dh_review_insight", "dh_demand_profile",
    "dh_product_knowledge", "dh_supply_chain_knowledge", "dh_rd_knowledge",
)

#: MinIO bucket
MINIO_BUCKETS = (
    "product-images", "raw-documents", "knowledge-raw", "model-files",
    "excel-csv", "export-reports",
    # 数据中心：原始文件原件 / API 响应归档 / 采集页面原件 / 附件 / 导入报告
    "dh-raw-files", "dh-api-archive", "dh-crawl-pages", "dh-attachments", "dh-reports",
)


# --------------------------------------------------------------------------- 查询工具
def all_tables() -> dict[str, tuple[str, ...]]:
    """返回 {库: (表名, ...)}，只含 MySQL / PostgreSQL 两侧的实体表。"""
    mysql = tuple(t for group in MYSQL_TABLES.values() for t in group)
    pg = tuple(t for group in POSTGRES_TABLES.values() for t in group)
    pg_extra = tuple(t for group in POSTGRES_EXTRA_TABLES.values() for t in group)
    return {MYSQL: mysql, POSTGRES: pg + pg_extra}


def owner_of(table: str) -> str:
    """单表归属库；未知表抛错，避免新表悄悄落到错误的一侧。"""
    for group in MYSQL_TABLES.values():
        if table in group:
            return MYSQL
    for group in POSTGRES_TABLES.values():
        if table in group:
            return POSTGRES
    for group in POSTGRES_EXTRA_TABLES.values():
        if table in group:
            return POSTGRES
    raise KeyError(f"表 {table} 未在 table_ownership 中登记归属")


def mysql_tables() -> tuple[str, ...]:
    return all_tables()[MYSQL]


def postgres_tables() -> tuple[str, ...]:
    return all_tables()[POSTGRES]


def group_of(table: str) -> str:
    """返回该表所属的业务分组名（文档与排期用）。"""
    for lib in (MYSQL_TABLES, POSTGRES_TABLES, POSTGRES_EXTRA_TABLES):
        for group, tables in lib.items():
            if table in tables:
                return group
    raise KeyError(f"表 {table} 未登记业务分组")


def coverage_report(all_model_tables: list[str]) -> tuple[list[str], list[str]]:
    """校验 ORM 里的每张表都已被登记，返回 (未登记, 多余登记)。"""
    registered = set(mysql_tables()) | set(postgres_tables())
    model = set(all_model_tables)
    extra = sorted(registered - model - {t for g in POSTGRES_EXTRA_TABLES.values() for t in g})
    return sorted(model - registered), extra


if __name__ == "__main__":  # pragma: no cover —— 人工核对用
    import app.models  # noqa: F401  确保模型全部注册
    from app.infrastructure.database.session import Base

    missing, extra = coverage_report(list(Base.metadata.tables))
    m, p = mysql_tables(), [t for t in postgres_tables() if t in Base.metadata.tables]
    print(f"MySQL 业务表 {len(m)} 张，PostgreSQL 分析表 {len(p)} 张（另含宽表/同步元数据 "
          f"{len(postgres_tables()) - len(p)} 张）")
    print("未登记归属：", missing or "无")
    print("登记但模型中不存在：", extra or "无")
