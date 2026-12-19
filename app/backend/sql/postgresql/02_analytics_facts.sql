-- ============================================================================
-- CrossBorder AI Hub · PostgreSQL 分析库：分析宽表 + 同步元数据
-- 生成脚本：backend/scripts/gen_split_ddl.py
-- 说明：宽表由同步链路（Outbox → 异步任务 → 定时 ETL）从 MySQL 业务表聚合而来，
--       幂等键为 (org_id, stat_date, ...) 唯一约束；对账任务据此核对业务库与副本。
-- ============================================================================
BEGIN;

-- SKU × 门店 × 日 销量宽表（幂等键：org_id + stat_date + store_id + sku_id）
CREATE TABLE fact_sku_daily_sales (
  org_id        INTEGER NOT NULL,
  stat_date     DATE NOT NULL,
  store_id      INTEGER NOT NULL,
  sku_id        INTEGER NOT NULL,
  order_count   INTEGER NOT NULL DEFAULT 0,
  gross_qty     INTEGER NOT NULL DEFAULT 0,
  net_qty       INTEGER NOT NULL DEFAULT 0,
  gross_amount  NUMERIC(16, 2) NOT NULL DEFAULT 0,
  refund_qty    INTEGER NOT NULL DEFAULT 0,
  refund_amount NUMERIC(16, 2) NOT NULL DEFAULT 0,
  source_batch  VARCHAR(64),
  synced_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (org_id, stat_date, store_id, sku_id)
);
CREATE INDEX idx_fact_sku_daily_sku ON fact_sku_daily_sales (sku_id, stat_date);

-- 平台 × 日 销量宽表（幂等键：org_id + stat_date + platform_id）
CREATE TABLE fact_platform_daily_sales (
  org_id        INTEGER NOT NULL,
  stat_date     DATE NOT NULL,
  platform_id   INTEGER NOT NULL,
  currency      VARCHAR(8) NOT NULL DEFAULT 'USD',
  order_count   INTEGER NOT NULL DEFAULT 0,
  gross_amount  NUMERIC(16, 2) NOT NULL DEFAULT 0,
  refund_amount NUMERIC(16, 2) NOT NULL DEFAULT 0,
  synced_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (org_id, stat_date, platform_id)
);

-- 预测准确度宽表（预测批次 × SKU 的预测 vs 实际，供算法评估看板）
CREATE TABLE fact_forecast_accuracy (
  org_id        INTEGER NOT NULL,
  run_id        INTEGER NOT NULL,
  sku_id        INTEGER NOT NULL,
  horizon_days  INTEGER NOT NULL DEFAULT 7,
  forecast_qty  NUMERIC(16, 2) NOT NULL DEFAULT 0,
  actual_qty    NUMERIC(16, 2),
  wape          NUMERIC(8, 4),
  bias          NUMERIC(8, 4),
  synced_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (org_id, run_id, sku_id)
);

-- 同步位点：记录每类事件已消费到的源端 id（断点续传 / 可追溯）
CREATE TABLE sync_source_offset (
  source_name     VARCHAR(64) PRIMARY KEY,
  last_source_id  BIGINT NOT NULL DEFAULT 0,
  last_event_time TIMESTAMPTZ,
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 已消费事件登记：幂等去重的第二道保险（唯一键 = 源端事件 id + 源端库名）
CREATE TABLE sync_consumed_event (
  source_name  VARCHAR(64) NOT NULL,
  source_pk    BIGINT NOT NULL,
  event_type   VARCHAR(64) NOT NULL,
  batch_id     VARCHAR(64),
  consumed_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (source_name, source_pk)
);

-- 同步批次日志：可监控（耗时 / 成功失败 / 重试次数）
CREATE TABLE sync_batch_log (
  batch_id       VARCHAR(64) PRIMARY KEY,
  pipeline       VARCHAR(32) NOT NULL,
  source_name    VARCHAR(64) NOT NULL,
  started_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at    TIMESTAMPTZ,
  status         VARCHAR(16) NOT NULL DEFAULT 'RUNNING',
  event_count    INTEGER NOT NULL DEFAULT 0,
  row_count      INTEGER NOT NULL DEFAULT 0,
  retry_count    INTEGER NOT NULL DEFAULT 0,
  error_message  TEXT
);

-- 对账报告：可对账（业务库聚合值 vs 分析库副本值）
CREATE TABLE sync_reconcile_report (
  id            SERIAL PRIMARY KEY,
  pipeline      VARCHAR(32) NOT NULL,
  window_start  DATE NOT NULL,
  window_end    DATE NOT NULL,
  source_rows   INTEGER NOT NULL,
  target_rows   INTEGER NOT NULL,
  diff_rows     INTEGER NOT NULL,
  source_amount NUMERIC(18, 2) NOT NULL DEFAULT 0,
  target_amount NUMERIC(18, 2) NOT NULL DEFAULT 0,
  status        VARCHAR(16) NOT NULL,
  detail        JSONB,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

COMMIT;
