-- ============================================================================
-- CrossBorder AI Hub · PostgreSQL 分析库（MySQL 的只读副本）
-- 生成脚本：backend/scripts/gen_split_ddl.py（表归属见 backend/app/infrastructure/database/table_ownership.py）
-- 生成时间：2026-11-18
-- 目标引擎：PostgreSQL 16+
-- 表数量：19
--
-- 分析库与业务库跨库部署，故不建跨库外键；关联列保留并建索引，一致性由同步链路 + 对账任务保证
-- ============================================================================

BEGIN;

-- ---------------------------------------------------------------- 销售历史
-- sku_daily_sales
CREATE TABLE "sku_daily_sales" (
  "store_id" INTEGER NOT NULL,
  "sku_id" INTEGER NOT NULL,
  "sales_date" DATE NOT NULL,
  "gross_qty" INTEGER NOT NULL,
  "return_qty" INTEGER NOT NULL,
  "net_qty" INTEGER NOT NULL,
  "gross_revenue" NUMERIC(18,2) NOT NULL,
  "net_revenue" NUMERIC(18,2) NOT NULL,
  "currency" VARCHAR(10) NOT NULL,
  "stockout_flag" BOOLEAN NOT NULL,
  "promotion_flag" BOOLEAN NOT NULL,
  "price" NUMERIC(18,4),
  "quality_flag" VARCHAR(30) NOT NULL,
  "is_outlier" BOOLEAN NOT NULL,
  "data_version" VARCHAR(64),
  "data_source" VARCHAR(30) NOT NULL,
  "id" SERIAL NOT NULL,
  "org_id" INTEGER NOT NULL,
  "created_at" TIMESTAMPTZ NOT NULL,
  "updated_at" TIMESTAMPTZ NOT NULL,
  "created_by" INTEGER,
  "updated_by" INTEGER,
  PRIMARY KEY ("id"),
  CONSTRAINT "uq_daily_sales_org_store_sku_date" UNIQUE ("org_id", "store_id", "sku_id", "sales_date")
);
CREATE INDEX "ix_daily_sales_org_date" ON "sku_daily_sales" ("org_id", "sales_date");
CREATE INDEX "ix_daily_sales_org_sku_date" ON "sku_daily_sales" ("org_id", "sku_id", "sales_date");
CREATE INDEX "ix_sku_daily_sales_sales_date" ON "sku_daily_sales" ("sales_date");
CREATE INDEX "ix_sku_daily_sales_sku_id" ON "sku_daily_sales" ("sku_id");
CREATE INDEX "ix_sku_daily_sales_store_id" ON "sku_daily_sales" ("store_id");


-- ---------------------------------------------------------------- 预测模型与运行记录
-- forecast_model_definitions
CREATE TABLE "forecast_model_definitions" (
  "code" VARCHAR(100) NOT NULL,
  "name" VARCHAR(200) NOT NULL,
  "model_type" VARCHAR(50) NOT NULL,
  "version" VARCHAR(50) NOT NULL,
  "is_enabled" BOOLEAN NOT NULL,
  "config" JSONB,
  "description" TEXT,
  "id" SERIAL NOT NULL,
  "org_id" INTEGER NOT NULL,
  "created_at" TIMESTAMPTZ NOT NULL,
  "updated_at" TIMESTAMPTZ NOT NULL,
  "created_by" INTEGER,
  "updated_by" INTEGER,
  PRIMARY KEY ("id")
);
CREATE INDEX "ix_forecast_model_definitions_org_id" ON "forecast_model_definitions" ("org_id");

-- forecast_model_versions
CREATE TABLE "forecast_model_versions" (
  "model_id" INTEGER,
  "algorithm" VARCHAR(60) NOT NULL,
  "model_version" VARCHAR(60) NOT NULL,
  "feature_version" VARCHAR(32) NOT NULL,
  "training_start_date" DATE,
  "training_end_date" DATE,
  "training_rows" INTEGER,
  "evaluation_metrics" JSONB,
  "artifact_bucket" VARCHAR(100),
  "artifact_key" VARCHAR(500),
  "artifact_hash" VARCHAR(128),
  "artifact_format" VARCHAR(30),
  "artifact_size" INTEGER,
  "storage_object_id" INTEGER,
  "dependency_lock" JSONB,
  "status" VARCHAR(30) NOT NULL,
  "published_at" TIMESTAMPTZ,
  "offline_at" TIMESTAMPTZ,
  "rollback_of" INTEGER,
  "note" TEXT,
  "id" SERIAL NOT NULL,
  "org_id" INTEGER NOT NULL,
  "created_at" TIMESTAMPTZ NOT NULL,
  "updated_at" TIMESTAMPTZ NOT NULL,
  "created_by" INTEGER,
  "updated_by" INTEGER,
  PRIMARY KEY ("id")
);
CREATE INDEX "ix_forecast_model_versions_algorithm" ON "forecast_model_versions" ("algorithm");
CREATE INDEX "ix_forecast_model_versions_model_id" ON "forecast_model_versions" ("model_id");
CREATE INDEX "ix_forecast_model_versions_org_id" ON "forecast_model_versions" ("org_id");

-- forecast_features
CREATE TABLE "forecast_features" (
  "task_id" INTEGER NOT NULL,
  "feature_version" VARCHAR(32) NOT NULL,
  "data_version" VARCHAR(64),
  "schema_def" JSONB,
  "importance" JSONB,
  "exog_columns" JSONB,
  "id" SERIAL NOT NULL,
  "org_id" INTEGER NOT NULL,
  "created_at" TIMESTAMPTZ NOT NULL,
  "updated_at" TIMESTAMPTZ NOT NULL,
  "created_by" INTEGER,
  "updated_by" INTEGER,
  PRIMARY KEY ("id")
);
CREATE INDEX "ix_forecast_features_org_id" ON "forecast_features" ("org_id");
CREATE INDEX "ix_forecast_features_task_id" ON "forecast_features" ("task_id");

-- forecast_tasks
CREATE TABLE "forecast_tasks" (
  "task_no" VARCHAR(64) NOT NULL,
  "store_id" INTEGER,
  "sku_id" INTEGER NOT NULL,
  "horizon_days" INTEGER NOT NULL,
  "algorithm" VARCHAR(60) NOT NULL,
  "selected_algorithm" VARCHAR(60),
  "model_version_id" INTEGER,
  "input_data_version" VARCHAR(64),
  "feature_version" VARCHAR(32),
  "parameters" JSONB,
  "profile" JSONB,
  "quality_report" JSONB,
  "metrics" JSONB,
  "selection_reason" VARCHAR(600),
  "status" VARCHAR(30) NOT NULL,
  "error_message" TEXT,
  "duration_ms" INTEGER,
  "async_task_id" INTEGER,
  "history_days" INTEGER,
  "started_at" TIMESTAMPTZ,
  "finished_at" TIMESTAMPTZ,
  "id" SERIAL NOT NULL,
  "org_id" INTEGER NOT NULL,
  "created_at" TIMESTAMPTZ NOT NULL,
  "updated_at" TIMESTAMPTZ NOT NULL,
  "created_by" INTEGER,
  "updated_by" INTEGER,
  PRIMARY KEY ("id")
);
CREATE INDEX "ix_forecast_tasks_org_id" ON "forecast_tasks" ("org_id");
CREATE INDEX "ix_forecast_tasks_sku_id" ON "forecast_tasks" ("sku_id");
CREATE INDEX "ix_forecast_tasks_store_id" ON "forecast_tasks" ("store_id");
CREATE INDEX "ix_forecast_tasks_task_no" ON "forecast_tasks" ("task_no");

-- forecast_runs
CREATE TABLE "forecast_runs" (
  "model_id" INTEGER NOT NULL,
  "horizon_days" INTEGER NOT NULL,
  "status" VARCHAR(50) NOT NULL,
  "input_start" TIMESTAMPTZ,
  "input_end" TIMESTAMPTZ,
  "task_id" INTEGER,
  "error_message" TEXT,
  "metrics" JSONB,
  "model_version" VARCHAR(50),
  "started_at" TIMESTAMPTZ,
  "finished_at" TIMESTAMPTZ,
  "created_at" TIMESTAMPTZ NOT NULL,
  "id" SERIAL NOT NULL,
  "org_id" INTEGER NOT NULL,
  "updated_at" TIMESTAMPTZ NOT NULL,
  "created_by" INTEGER,
  "updated_by" INTEGER,
  PRIMARY KEY ("id")
);
CREATE INDEX "ix_forecast_runs_model_id" ON "forecast_runs" ("model_id");
CREATE INDEX "ix_forecast_runs_org_id" ON "forecast_runs" ("org_id");

-- forecast_results
CREATE TABLE "forecast_results" (
  "run_id" INTEGER,
  "task_id" INTEGER,
  "sku_id" INTEGER NOT NULL,
  "store_id" INTEGER,
  "forecast_date" TIMESTAMPTZ NOT NULL,
  "predicted_qty" DOUBLE PRECISION NOT NULL,
  "lower_bound" DOUBLE PRECISION,
  "upper_bound" DOUBLE PRECISION,
  "interval_level" DOUBLE PRECISION,
  "interval_coverage" DOUBLE PRECISION,
  "interval_method" VARCHAR(40),
  "actual_qty" DOUBLE PRECISION,
  "prediction_status" VARCHAR(30) NOT NULL,
  "id" SERIAL NOT NULL,
  "org_id" INTEGER NOT NULL,
  "created_at" TIMESTAMPTZ NOT NULL,
  "updated_at" TIMESTAMPTZ NOT NULL,
  "created_by" INTEGER,
  "updated_by" INTEGER,
  PRIMARY KEY ("id")
);
CREATE INDEX "ix_forecast_results_org_id" ON "forecast_results" ("org_id");
CREATE INDEX "ix_forecast_results_run_id" ON "forecast_results" ("run_id");
CREATE INDEX "ix_forecast_results_sku_id" ON "forecast_results" ("sku_id");
CREATE INDEX "ix_forecast_results_store_id" ON "forecast_results" ("store_id");
CREATE INDEX "ix_forecast_results_task_id" ON "forecast_results" ("task_id");

-- forecast_evaluations
CREATE TABLE "forecast_evaluations" (
  "run_id" INTEGER,
  "task_id" INTEGER,
  "algorithm" VARCHAR(60),
  "horizon_days" INTEGER,
  "status" VARCHAR(40) NOT NULL,
  "sku_id" INTEGER,
  "wape" DOUBLE PRECISION,
  "mae" DOUBLE PRECISION,
  "rmse" DOUBLE PRECISION,
  "mape" DOUBLE PRECISION,
  "bias" DOUBLE PRECISION,
  "holdout_start" TIMESTAMPTZ,
  "holdout_end" TIMESTAMPTZ,
  "sample_size" INTEGER,
  "id" SERIAL NOT NULL,
  "org_id" INTEGER NOT NULL,
  "created_at" TIMESTAMPTZ NOT NULL,
  "updated_at" TIMESTAMPTZ NOT NULL,
  "created_by" INTEGER,
  "updated_by" INTEGER,
  PRIMARY KEY ("id")
);
CREATE INDEX "ix_forecast_evaluations_org_id" ON "forecast_evaluations" ("org_id");
CREATE INDEX "ix_forecast_evaluations_run_id" ON "forecast_evaluations" ("run_id");
CREATE INDEX "ix_forecast_evaluations_task_id" ON "forecast_evaluations" ("task_id");

-- forecast_backtest_runs
CREATE TABLE "forecast_backtest_runs" (
  "task_id" INTEGER NOT NULL,
  "algorithm" VARCHAR(60) NOT NULL,
  "family" VARCHAR(30),
  "horizon_days" INTEGER NOT NULL,
  "windows" JSONB,
  "metrics_per_window" JSONB,
  "aggregate_metrics" JSONB,
  "stability_score" DOUBLE PRECISION,
  "cost_score" DOUBLE PRECISION,
  "final_score" DOUBLE PRECISION,
  "rank" INTEGER,
  "duration_ms" INTEGER,
  "status" VARCHAR(30) NOT NULL,
  "id" SERIAL NOT NULL,
  "org_id" INTEGER NOT NULL,
  "created_at" TIMESTAMPTZ NOT NULL,
  "updated_at" TIMESTAMPTZ NOT NULL,
  "created_by" INTEGER,
  "updated_by" INTEGER,
  PRIMARY KEY ("id")
);
CREATE INDEX "ix_forecast_backtest_runs_org_id" ON "forecast_backtest_runs" ("org_id");
CREATE INDEX "ix_forecast_backtest_runs_task_id" ON "forecast_backtest_runs" ("task_id");


-- ---------------------------------------------------------------- 指标定义
-- bi_metric_definitions
CREATE TABLE "bi_metric_definitions" (
  "metric_code" VARCHAR(100) NOT NULL,
  "metric_name" VARCHAR(300) NOT NULL,
  "description" TEXT,
  "formula" TEXT,
  "unit" VARCHAR(50),
  "is_active" BOOLEAN NOT NULL,
  "id" SERIAL NOT NULL,
  "org_id" INTEGER NOT NULL,
  "created_at" TIMESTAMPTZ NOT NULL,
  "updated_at" TIMESTAMPTZ NOT NULL,
  "created_by" INTEGER,
  "updated_by" INTEGER,
  PRIMARY KEY ("id")
);
CREATE INDEX "ix_bi_metric_definitions_org_id" ON "bi_metric_definitions" ("org_id");


-- ---------------------------------------------------------------- 知识库分片与向量（向量副本，正式版落 Milvus）
-- knowledge_chunks
CREATE TABLE "knowledge_chunks" (
  "knowledge_base_id" INTEGER NOT NULL,
  "document_id" INTEGER NOT NULL,
  "chunk_index" INTEGER NOT NULL,
  "content" TEXT NOT NULL,
  "char_start" INTEGER NOT NULL,
  "char_end" INTEGER NOT NULL,
  "token_estimate" INTEGER NOT NULL,
  "vector_id" VARCHAR(100),
  "embedding" JSONB,
  "metadata_json" JSONB,
  "is_active" BOOLEAN NOT NULL,
  "id" SERIAL NOT NULL,
  "org_id" INTEGER NOT NULL,
  "created_at" TIMESTAMPTZ NOT NULL,
  "updated_at" TIMESTAMPTZ NOT NULL,
  "created_by" INTEGER,
  "updated_by" INTEGER,
  PRIMARY KEY ("id"),
  CONSTRAINT "uq_knowledge_chunk_doc_index" UNIQUE ("org_id", "document_id", "chunk_index")
);
CREATE INDEX "ix_knowledge_chunks_document_id" ON "knowledge_chunks" ("document_id");
CREATE INDEX "ix_knowledge_chunks_knowledge_base_id" ON "knowledge_chunks" ("knowledge_base_id");
CREATE INDEX "ix_knowledge_chunks_org_doc" ON "knowledge_chunks" ("org_id", "document_id");

-- vector_embeddings
CREATE TABLE "vector_embeddings" (
  "collection" VARCHAR(100) NOT NULL,
  "item_id" VARCHAR(100) NOT NULL,
  "text" TEXT NOT NULL,
  "vector" JSONB NOT NULL,
  "metadata_json" JSONB,
  "dim" INTEGER NOT NULL,
  "updated_ts" TIMESTAMPTZ NOT NULL,
  "id" SERIAL NOT NULL,
  "org_id" INTEGER NOT NULL,
  "created_at" TIMESTAMPTZ NOT NULL,
  "updated_at" TIMESTAMPTZ NOT NULL,
  "created_by" INTEGER,
  "updated_by" INTEGER,
  PRIMARY KEY ("id"),
  CONSTRAINT "uq_vector_embedding_item" UNIQUE ("org_id", "collection", "item_id")
);
CREATE INDEX "ix_vector_embeddings_collection" ON "vector_embeddings" ("collection");
CREATE INDEX "ix_vector_embeddings_org_id" ON "vector_embeddings" ("org_id");


-- ---------------------------------------------------------------- 全球数据中心分析（M8）
-- dh_pg_product_analysis
CREATE TABLE "dh_pg_product_analysis" (
  "global_product_id" VARCHAR(60),
  "unified_product_id" INTEGER,
  "dataset_id" INTEGER,
  "country_code" VARCHAR(10),
  "platform_code" VARCHAR(40),
  "category" VARCHAR(120),
  "brand" VARCHAR(200),
  "price_band" VARCHAR(24),
  "price_min" NUMERIC(18,4),
  "price_median" NUMERIC(18,4),
  "price_max" NUMERIC(18,4),
  "listing_count" INTEGER,
  "competition_index" DOUBLE PRECISION,
  "demand_index" DOUBLE PRECISION,
  "opportunity_index" DOUBLE PRECISION,
  "analysis_date" DATE,
  "is_test_data" BOOLEAN NOT NULL,
  "id" SERIAL NOT NULL,
  "org_id" INTEGER NOT NULL,
  "created_at" TIMESTAMPTZ NOT NULL,
  "updated_at" TIMESTAMPTZ NOT NULL,
  "created_by" INTEGER,
  "updated_by" INTEGER,
  PRIMARY KEY ("id")
);
CREATE INDEX "ix_dh_pg_product_analysis_analysis_date" ON "dh_pg_product_analysis" ("analysis_date");
CREATE INDEX "ix_dh_pg_product_analysis_country_code" ON "dh_pg_product_analysis" ("country_code");
CREATE INDEX "ix_dh_pg_product_analysis_dataset_id" ON "dh_pg_product_analysis" ("dataset_id");
CREATE INDEX "ix_dh_pg_product_analysis_global_product_id" ON "dh_pg_product_analysis" ("global_product_id");
CREATE INDEX "ix_dh_pg_product_analysis_org_id" ON "dh_pg_product_analysis" ("org_id");
CREATE INDEX "ix_dh_pg_product_analysis_platform_code" ON "dh_pg_product_analysis" ("platform_code");
CREATE INDEX "ix_dh_pg_product_analysis_unified_product_id" ON "dh_pg_product_analysis" ("unified_product_id");

-- dh_pg_price_history
CREATE TABLE "dh_pg_price_history" (
  "unified_product_id" INTEGER,
  "global_product_id" VARCHAR(60),
  "platform_code" VARCHAR(40),
  "country_code" VARCHAR(10),
  "external_id" VARCHAR(80),
  "price" NUMERIC(18,4),
  "currency" VARCHAR(10),
  "price_cny" NUMERIC(18,4),
  "fx_rate" NUMERIC(18,8),
  "coupon" NUMERIC(18,4),
  "is_promo" BOOLEAN NOT NULL,
  "observed_at" TIMESTAMPTZ,
  "source_id" INTEGER,
  "access_method" VARCHAR(30),
  "value_state" VARCHAR(16) NOT NULL,
  "lineage_id" INTEGER,
  "is_test_data" BOOLEAN NOT NULL,
  "id" SERIAL NOT NULL,
  "org_id" INTEGER NOT NULL,
  "created_at" TIMESTAMPTZ NOT NULL,
  "updated_at" TIMESTAMPTZ NOT NULL,
  "created_by" INTEGER,
  "updated_by" INTEGER,
  PRIMARY KEY ("id")
);
CREATE INDEX "ix_dh_pg_price_history_external_id" ON "dh_pg_price_history" ("external_id");
CREATE INDEX "ix_dh_pg_price_history_global_product_id" ON "dh_pg_price_history" ("global_product_id");
CREATE INDEX "ix_dh_pg_price_history_observed_at" ON "dh_pg_price_history" ("observed_at");
CREATE INDEX "ix_dh_pg_price_history_org_id" ON "dh_pg_price_history" ("org_id");
CREATE INDEX "ix_dh_pg_price_history_unified_product_id" ON "dh_pg_price_history" ("unified_product_id");

-- dh_pg_sales_observation
CREATE TABLE "dh_pg_sales_observation" (
  "unified_product_id" INTEGER,
  "global_product_id" VARCHAR(60),
  "platform_code" VARCHAR(40),
  "country_code" VARCHAR(10),
  "category" VARCHAR(120),
  "observed_date" DATE,
  "bsr_rank" INTEGER,
  "category_rank" INTEGER,
  "est_monthly_qty" INTEGER,
  "est_method" VARCHAR(60),
  "review_count" INTEGER,
  "rating" DOUBLE PRECISION,
  "value_state" VARCHAR(16) NOT NULL,
  "source_id" INTEGER,
  "access_method" VARCHAR(30),
  "is_test_data" BOOLEAN NOT NULL,
  "id" SERIAL NOT NULL,
  "org_id" INTEGER NOT NULL,
  "created_at" TIMESTAMPTZ NOT NULL,
  "updated_at" TIMESTAMPTZ NOT NULL,
  "created_by" INTEGER,
  "updated_by" INTEGER,
  PRIMARY KEY ("id")
);
CREATE INDEX "ix_dh_pg_sales_observation_country_code" ON "dh_pg_sales_observation" ("country_code");
CREATE INDEX "ix_dh_pg_sales_observation_global_product_id" ON "dh_pg_sales_observation" ("global_product_id");
CREATE INDEX "ix_dh_pg_sales_observation_observed_date" ON "dh_pg_sales_observation" ("observed_date");
CREATE INDEX "ix_dh_pg_sales_observation_org_id" ON "dh_pg_sales_observation" ("org_id");
CREATE INDEX "ix_dh_pg_sales_observation_unified_product_id" ON "dh_pg_sales_observation" ("unified_product_id");

-- dh_pg_review_insight
CREATE TABLE "dh_pg_review_insight" (
  "global_product_id" VARCHAR(60),
  "unified_product_id" INTEGER,
  "platform_code" VARCHAR(40),
  "country_code" VARCHAR(10),
  "review_total" INTEGER,
  "rating_avg" DOUBLE PRECISION,
  "star_distribution" JSONB,
  "pain_points" JSONB,
  "selling_points" JSONB,
  "sentiment" DOUBLE PRECISION,
  "analyzed_at" TIMESTAMPTZ,
  "is_test_data" BOOLEAN NOT NULL,
  "id" SERIAL NOT NULL,
  "org_id" INTEGER NOT NULL,
  "created_at" TIMESTAMPTZ NOT NULL,
  "updated_at" TIMESTAMPTZ NOT NULL,
  "created_by" INTEGER,
  "updated_by" INTEGER,
  PRIMARY KEY ("id")
);
CREATE INDEX "ix_dh_pg_review_insight_global_product_id" ON "dh_pg_review_insight" ("global_product_id");
CREATE INDEX "ix_dh_pg_review_insight_org_id" ON "dh_pg_review_insight" ("org_id");

-- dh_pg_trend_signal
CREATE TABLE "dh_pg_trend_signal" (
  "signal_type" VARCHAR(30) NOT NULL,
  "keyword" VARCHAR(200),
  "category" VARCHAR(120),
  "country_code" VARCHAR(10),
  "platform_code" VARCHAR(40),
  "observed_date" DATE,
  "signal_score" DOUBLE PRECISION,
  "change_pct" DOUBLE PRECISION,
  "momentum" VARCHAR(20),
  "source_id" INTEGER,
  "is_test_data" BOOLEAN NOT NULL,
  "id" SERIAL NOT NULL,
  "org_id" INTEGER NOT NULL,
  "created_at" TIMESTAMPTZ NOT NULL,
  "updated_at" TIMESTAMPTZ NOT NULL,
  "created_by" INTEGER,
  "updated_by" INTEGER,
  PRIMARY KEY ("id")
);
CREATE INDEX "ix_dh_pg_trend_signal_keyword" ON "dh_pg_trend_signal" ("keyword");
CREATE INDEX "ix_dh_pg_trend_signal_observed_date" ON "dh_pg_trend_signal" ("observed_date");
CREATE INDEX "ix_dh_pg_trend_signal_org_id" ON "dh_pg_trend_signal" ("org_id");

-- dh_pg_market_snapshot
CREATE TABLE "dh_pg_market_snapshot" (
  "snapshot_date" DATE,
  "country_code" VARCHAR(10),
  "platform_code" VARCHAR(40),
  "category" VARCHAR(120),
  "listing_count" INTEGER,
  "brand_count" INTEGER,
  "avg_price" NUMERIC(18,4),
  "median_price" NUMERIC(18,4),
  "top10_share" DOUBLE PRECISION,
  "new_listing_ratio" DOUBLE PRECISION,
  "est_market_qty" INTEGER,
  "est_market_value" NUMERIC(20,4),
  "metrics" JSONB,
  "is_test_data" BOOLEAN NOT NULL,
  "id" SERIAL NOT NULL,
  "org_id" INTEGER NOT NULL,
  "created_at" TIMESTAMPTZ NOT NULL,
  "updated_at" TIMESTAMPTZ NOT NULL,
  "created_by" INTEGER,
  "updated_by" INTEGER,
  PRIMARY KEY ("id")
);
CREATE INDEX "ix_dh_pg_market_snapshot_category" ON "dh_pg_market_snapshot" ("category");
CREATE INDEX "ix_dh_pg_market_snapshot_country_code" ON "dh_pg_market_snapshot" ("country_code");
CREATE INDEX "ix_dh_pg_market_snapshot_org_id" ON "dh_pg_market_snapshot" ("org_id");
CREATE INDEX "ix_dh_pg_market_snapshot_snapshot_date" ON "dh_pg_market_snapshot" ("snapshot_date");

-- dh_pg_rd_opportunity
CREATE TABLE "dh_pg_rd_opportunity" (
  "opportunity_code" VARCHAR(60) NOT NULL,
  "source_global_product_id" VARCHAR(60),
  "category" VARCHAR(120),
  "country_code" VARCHAR(10),
  "platform_code" VARCHAR(40),
  "title" VARCHAR(400),
  "pain_point" TEXT,
  "spec_gap" TEXT,
  "price_target" NUMERIC(18,4),
  "est_margin" DOUBLE PRECISION,
  "demand_score" DOUBLE PRECISION,
  "competition_score" DOUBLE PRECISION,
  "composite_score" DOUBLE PRECISION,
  "status" VARCHAR(20) NOT NULL,
  "evidence" JSONB,
  "lineage_id" INTEGER,
  "is_test_data" BOOLEAN NOT NULL,
  "id" SERIAL NOT NULL,
  "org_id" INTEGER NOT NULL,
  "created_at" TIMESTAMPTZ NOT NULL,
  "updated_at" TIMESTAMPTZ NOT NULL,
  "created_by" INTEGER,
  "updated_by" INTEGER,
  PRIMARY KEY ("id")
);
CREATE INDEX "ix_dh_pg_rd_opportunity_opportunity_code" ON "dh_pg_rd_opportunity" ("opportunity_code");
CREATE INDEX "ix_dh_pg_rd_opportunity_org_id" ON "dh_pg_rd_opportunity" ("org_id");
CREATE INDEX "ix_dh_pg_rd_opportunity_source_global_product_id" ON "dh_pg_rd_opportunity" ("source_global_product_id");

COMMIT;