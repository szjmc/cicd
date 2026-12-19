"""销量预测域。"""
from sqlalchemy import (Boolean, Column, Date, DateTime, Float, ForeignKey, Integer,
                        JSON, String, Text)
from app.models.base import OrgBase, utcnow


class ForecastModelDefinition(OrgBase):
    __tablename__ = "forecast_model_definitions"
    code = Column(String(100), nullable=False)
    name = Column(String(200), nullable=False)
    model_type = Column(String(50), nullable=False)  # MOVING_AVERAGE|EXP_SMOOTHING|CROSTON|PROPHET|LIGHTGBM|XGBOOST（算法名枚举）
    version = Column(String(50), default="1.0.0", nullable=False)
    is_enabled = Column(Boolean, default=True, nullable=False)
    config = Column(JSON, nullable=True)
    description = Column(Text, nullable=True)


class DemandProfile(OrgBase):
    __tablename__ = "demand_profiles"
    sku_id = Column(Integer, ForeignKey("product_skus.id"), nullable=False, index=True)
    name = Column(String(300), nullable=True)
    min_history_days = Column(Integer, default=14, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)


class ForecastRun(OrgBase):
    __tablename__ = "forecast_runs"
    model_id = Column(Integer, ForeignKey("forecast_model_definitions.id"), nullable=False, index=True)
    horizon_days = Column(Integer, nullable=False)
    status = Column(String(50), default="PENDING", nullable=False)  # PENDING|RUNNING|SUCCESS|FAILED（待执行|执行中|成功|失败）
    input_start = Column(DateTime(timezone=True), nullable=True)
    input_end = Column(DateTime(timezone=True), nullable=True)
    task_id = Column(Integer, nullable=True)
    error_message = Column(Text, nullable=True)
    metrics = Column(JSON, nullable=True)
    model_version = Column(String(50), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class ForecastResult(OrgBase):
    __tablename__ = "forecast_results"
    run_id = Column(Integer, ForeignKey("forecast_runs.id"), nullable=True, index=True)
    task_id = Column(Integer, ForeignKey("forecast_tasks.id"), nullable=True, index=True)
    sku_id = Column(Integer, ForeignKey("product_skus.id"), nullable=False, index=True)
    store_id = Column(Integer, ForeignKey("stores.id"), nullable=True, index=True)
    forecast_date = Column(DateTime(timezone=True), nullable=False)
    predicted_qty = Column(Float, nullable=False)
    lower_bound = Column(Float, nullable=True)
    upper_bound = Column(Float, nullable=True)
    interval_level = Column(Float, nullable=True)
    interval_coverage = Column(Float, nullable=True)
    interval_method = Column(String(40), nullable=True)
    actual_qty = Column(Float, nullable=True)
    prediction_status = Column(String(30), default="FORECAST", nullable=False)


class ForecastEvaluation(OrgBase):
    __tablename__ = "forecast_evaluations"
    run_id = Column(Integer, ForeignKey("forecast_runs.id"), nullable=True, index=True)
    task_id = Column(Integer, ForeignKey("forecast_tasks.id"), nullable=True, index=True)
    algorithm = Column(String(60), nullable=True)
    horizon_days = Column(Integer, nullable=True)
    status = Column(String(40), default="OK", nullable=False)
    sku_id = Column(Integer, ForeignKey("product_skus.id"), nullable=True)
    wape = Column(Float, nullable=True)
    mae = Column(Float, nullable=True)
    rmse = Column(Float, nullable=True)
    mape = Column(Float, nullable=True)
    bias = Column(Float, nullable=True)
    holdout_start = Column(DateTime(timezone=True), nullable=True)
    holdout_end = Column(DateTime(timezone=True), nullable=True)
    sample_size = Column(Integer, nullable=True)


# =====================================================================================
# 阶段四：预测引擎（任务 / 版本 / 回测 / 特征）
# 只追加，不改动既有表结构（除 forecast_results 的追加列）
# =====================================================================================


class ForecastTask(OrgBase):
    """单个 SKU 的一次可复现预测运行（整个引擎的评分依据）。"""

    __tablename__ = "forecast_tasks"

    task_no = Column(String(64), nullable=False, index=True)
    store_id = Column(Integer, ForeignKey("stores.id"), nullable=True, index=True)
    sku_id = Column(Integer, ForeignKey("product_skus.id"), nullable=False, index=True)
    horizon_days = Column(Integer, nullable=False)
    algorithm = Column(String(60), default="AUTO", nullable=False)  # AUTO | <算法名>（自动选型 | 指定算法）
    selected_algorithm = Column(String(60), nullable=True)
    model_version_id = Column(Integer, ForeignKey("forecast_model_versions.id"), nullable=True)
    input_data_version = Column(String(64), nullable=True)   # 输入序列的 sha256[0:32]
    feature_version = Column(String(32), nullable=True)
    parameters = Column(JSON, nullable=True)
    profile = Column(JSON, nullable=True)                    # 需求画像 + 指标
    quality_report = Column(JSON, nullable=True)
    metrics = Column(JSON, nullable=True)                    # 选中模型的聚合指标
    selection_reason = Column(String(600), nullable=True)
    status = Column(String(30), default="PENDING", nullable=False)  # PENDING|RUNNING|SUCCESS|FAILED|CANCELLED（待执行|执行中|成功|失败|已取消）
    error_message = Column(Text, nullable=True)
    duration_ms = Column(Integer, nullable=True)
    async_task_id = Column(Integer, nullable=True)
    history_days = Column(Integer, nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)


class ForecastModelVersion(OrgBase):
    """训练产物：元数据存 PG，字节只存 MinIO（桶 ``cbh-models``）。"""

    __tablename__ = "forecast_model_versions"

    model_id = Column(Integer, ForeignKey("forecast_model_definitions.id"), nullable=True, index=True)
    algorithm = Column(String(60), nullable=False, index=True)
    model_version = Column(String(60), nullable=False)
    feature_version = Column(String(32), nullable=False)
    training_start_date = Column(Date, nullable=True)
    training_end_date = Column(Date, nullable=True)
    training_rows = Column(Integer, nullable=True)
    evaluation_metrics = Column(JSON, nullable=True)
    artifact_bucket = Column(String(100), nullable=True)
    artifact_key = Column(String(500), nullable=True)
    artifact_hash = Column(String(128), nullable=True)
    artifact_format = Column(String(30), nullable=True)
    artifact_size = Column(Integer, nullable=True)
    storage_object_id = Column(Integer, ForeignKey("storage_objects.id"), nullable=True)
    dependency_lock = Column(JSON, nullable=True)
    status = Column(String(30), default="DRAFT", nullable=False)  # DRAFT|PUBLISHED|OFFLINE（草稿|已发布|已下线）
    published_at = Column(DateTime(timezone=True), nullable=True)
    offline_at = Column(DateTime(timezone=True), nullable=True)
    rollback_of = Column(Integer, nullable=True)
    note = Column(Text, nullable=True)


class ForecastBacktestRun(OrgBase):
    """按算法的滚动起点回测结果（每个任务每个候选项一行）。"""

    __tablename__ = "forecast_backtest_runs"

    task_id = Column(Integer, ForeignKey("forecast_tasks.id"), nullable=False, index=True)
    algorithm = Column(String(60), nullable=False)
    family = Column(String(30), nullable=True)
    horizon_days = Column(Integer, nullable=False)
    windows = Column(JSON, nullable=True)             # 折边界
    metrics_per_window = Column(JSON, nullable=True)
    aggregate_metrics = Column(JSON, nullable=True)
    stability_score = Column(Float, nullable=True)
    cost_score = Column(Float, nullable=True)
    final_score = Column(Float, nullable=True)
    rank = Column(Integer, nullable=True)
    duration_ms = Column(Integer, nullable=True)
    status = Column(String(30), default="OK", nullable=False)  # OK|SKIPPED|ERROR（成功|跳过|出错）


class ForecastFeature(OrgBase):
    """用于复现的特征快照（结构 + 重要性，绝不含原始数值）。"""

    __tablename__ = "forecast_features"

    task_id = Column(Integer, ForeignKey("forecast_tasks.id"), nullable=False, index=True)
    feature_version = Column(String(32), nullable=False)
    data_version = Column(String(64), nullable=True)
    schema_def = Column(JSON, nullable=True)
    importance = Column(JSON, nullable=True)
    exog_columns = Column(JSON, nullable=True)
