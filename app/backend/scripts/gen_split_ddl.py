#!/usr/bin/env python3
"""按「表级存储归属」生成双库 DDL。

产出：
    backend/sql/mysql/01_business_schema.sql        —— MySQL 8.0 业务主库（按归属表数生成，当前 107 张）
    backend/sql/postgresql/01_analytics_schema.sql  —— PostgreSQL 分析库（12 张表）
    backend/sql/postgresql/02_analytics_facts.sql   —— 分析宽表 + 同步元数据（7 张表）

约定：
1. MySQL 侧保留完整外键（业务主库需要事务一致性）；
2. PostgreSQL 侧**不建跨库外键**（订单在 MySQL、预测在 PG，跨库外键做不到），
   关联列保留并建索引，引用完整性由同步链路 + 对账任务保证；
3. 时间统一按 UTC 存：MySQL 用 DATETIME(6)、PostgreSQL 用 TIMESTAMPTZ；
4. 本脚本只读 ORM 模型，不碰任何数据库连接，可进 CI。

用法：
    cd backend && PYTHONPATH=. python3 scripts/gen_split_ddl.py
"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import app.models  # noqa: F401  导入即注册全部模型
from app.infrastructure.database.session import Base
from app.infrastructure.database.table_ownership import (
    MYSQL, POSTGRES, POSTGRES_EXTRA_TABLES, POSTGRES_TABLES, MYSQL_TABLES,
    mysql_tables, owner_of, postgres_tables,
)

ROOT = Path(__file__).resolve().parents[1]
OUT_MYSQL = ROOT / "sql" / "mysql" / "01_business_schema.sql"
OUT_PG = ROOT / "sql" / "postgresql" / "01_analytics_schema.sql"
OUT_PG_FACT = ROOT / "sql" / "postgresql" / "02_analytics_facts.sql"


# --------------------------------------------------------------------------- 类型映射
def mysql_type(col) -> str:
    t = col.type
    name = type(t).__name__
    if name == "Integer":
        return "INT"
    if name == "BigInteger":
        return "BIGINT"
    if name == "Numeric":
        # 金额/汇率必须是定点数：ORM 的 Numeric(18,6) 若落成 DOUBLE 会引入浮点尾差，
        # 违反「正式财务计算不得用 FLOAT」的红线（D1–D7 有 49 个这样的列）。
        precision = getattr(t, "precision", None) or 18
        scale = getattr(t, "scale", None)
        return f"DECIMAL({precision},{scale})" if scale is not None else f"DECIMAL({precision},6)"
    if name == "Float":
        # 存量 Float 列（历史遗留）保持 DOUBLE：全量迁 Numeric 是另一批工作，见 Q2 决策。
        return "DOUBLE"
    if name == "Boolean":
        return "TINYINT(1)"
    if name == "Date":
        return "DATE"
    if name == "DateTime":
        return "DATETIME(6)"
    if name == "JSON":
        return "JSON"
    if name == "Text":
        return "TEXT"
    if name == "String":
        length = getattr(t, "length", None) or 255
        return f"VARCHAR({length})"
    raise TypeError(f"未支持的列类型 {name}（表 {col.table.name}.{col.name}）")


def pg_type(col) -> str:
    t = col.type
    name = type(t).__name__
    if name == "Integer":
        return "INTEGER"
    if name == "BigInteger":
        return "BIGINT"
    if name == "Numeric":
        precision = getattr(t, "precision", None) or 18
        scale = getattr(t, "scale", None)
        return f"NUMERIC({precision},{scale})" if scale is not None else f"NUMERIC({precision},6)"
    if name == "Float":
        return "DOUBLE PRECISION"
    if name == "Boolean":
        return "BOOLEAN"
    if name == "Date":
        return "DATE"
    if name == "DateTime":
        return "TIMESTAMPTZ"
    if name == "JSON":
        return "JSONB"
    if name == "Text":
        return "TEXT"
    if name == "String":
        length = getattr(t, "length", None)
        return f"VARCHAR({length})" if length else "VARCHAR(255)"
    raise TypeError(f"未支持的列类型 {name}（表 {col.table.name}.{col.name}）")



MAX_INDEX_BYTES = 3072   # InnoDB 单索引上限（utf8mb4 每字符 4 字节）


def _col_bytes(col) -> int:
    t = type(col.type).__name__
    if t == "String":
        return (getattr(col.type, "length", None) or 255) * 4
    if t in ("Integer", "Boolean"):
        return 4
    if t == "BigInteger":
        return 8
    if t == "Date":
        return 3
    if t in ("DateTime", "Float", "Numeric"):
        return 8
    return 8


def index_columns_sql(columns, lib: str) -> str:
    """生成索引列清单；MySQL 超过 3072 字节时自动降级为前缀索引。

    MySQL 单索引键长上限 3072 字节（utf8mb4 ×4），像 storage_objects 的
    (bucket_name, object_key) 这种长文本唯一键会超限，这里按等比分配前缀长度。
    """
    cols = list(columns)
    if lib == MYSQL:
        total = sum(_col_bytes(c) for c in cols)
        if total > MAX_INDEX_BYTES:
            budget = MAX_INDEX_BYTES - 200          # 留一点余量
            parts = []
            for col in cols:
                need = _col_bytes(col)
                if need <= budget:
                    budget -= need
                    parts.append(quote(col.name, MYSQL))
                else:
                    prefix = max(16, min(budget // 4, getattr(col.type, "length", 255) or 255))
                    budget = max(0, budget - prefix * 4)
                    parts.append(f"{quote(col.name, MYSQL)}({prefix})")
            return ", ".join(parts)
    return ", ".join(quote(c.name, lib) for c in cols)


# --------------------------------------------------------------------------- DDL 生成
def quote(name: str, lib: str) -> str:
    return f"`{name}`" if lib == MYSQL else f'"{name}"'


def column_ddl(table, col, lib: str) -> str:
    is_int_pk = col.primary_key and type(col.type).__name__ == "Integer"
    if is_int_pk and lib == POSTGRES:
        # 分析库的主键也要能自增，否则 ORM INSERT 会因 id 为空报 NOT NULL
        return f"{quote(col.name, lib)} SERIAL NOT NULL"
    parts = [quote(col.name, lib), mysql_type(col) if lib == MYSQL else pg_type(col)]
    if not col.nullable:
        parts.append("NOT NULL")
    if is_int_pk and lib == MYSQL:
        parts.append("AUTO_INCREMENT")
    return " ".join(parts)


def useful_indexes(table) -> list:
    """过滤掉没有任何作用的索引，只留真正能加速查询的。

    两类冗余（2026-11-19 排查：356 个索引里有 113 个属于这两类）：
    1. 索引列 == 主键列（如 `ix_orders_id` 之于 `PRIMARY KEY (id)`）—— 主键本身就是索引；
    2. 单列索引是某个多列索引的最左前缀（如 `(org_id)` 之于 `(org_id, sku_id, sales_date)`）——
       复合索引的左前缀可直接用于该单列查询。
    """
    pk_cols = [c.name for c in table.primary_key.columns]
    candidates = []
    for idx_name, cols in [(i.name, [c.name for c in i.columns]) for i in table.indexes]:
        if cols == pk_cols:
            continue
        candidates.append((idx_name, cols))
    kept = []
    for name, cols in candidates:
        if len(cols) == 1 and any(len(other) > 1 and other[0] == cols[0] for _, other in candidates):
            continue
        kept.append((name, cols))
    return kept


def emit_table(table, lib: str, mysql_pk_autoincrement: bool = True) -> str:
    lines: list[str] = []
    cols = [column_ddl(table, c, lib) for c in table.columns]
    cols.append(f"PRIMARY KEY ({', '.join(quote(c.name, lib) for c in table.primary_key.columns)})")

    for cons in sorted(table.constraints, key=lambda c: type(c).__name__):
        cname = type(cons).__name__
        if cname == "UniqueConstraint" and cons.columns:
            # 名字要显式写出来：MySQL 若不写会自己起名 k1/k2，两边库的约束名就对不上，
            # 「DDL 与 ORM 归属一致」检查也就没法按名字比对。
            uname = cons.name or "uq_" + table.name + "_" + "_".join(c.name for c in cons.columns)
            if lib == MYSQL:
                cols.append(f"UNIQUE KEY {quote(uname, lib)} ("
                            + index_columns_sql(cons.columns, lib) + ")")
            else:
                cols.append(f"CONSTRAINT {quote(uname, lib)} UNIQUE ("
                            + index_columns_sql(cons.columns, lib) + ")")

    body = ",\n  ".join(cols)

    if lib == MYSQL:
        for fk in table.foreign_key_constraints:
            # 跨库外键必须丢掉：比如 replenishment_plans.forecast_run_id 指向 forecast_runs，
            # 而 forecast_runs 在 PG 分析库。MySQL 关掉 foreign_key_checks 也能建出来，
            # 但运行期一旦插入就报 1452（真实踩过），所以生成阶段就不该产出。
            remote_tbl = fk.elements[0].column.table
            if owner_of(remote_tbl.name) != MYSQL:
                continue
            local = ", ".join(quote(c.name, MYSQL) for c in fk.columns)
            remote = ", ".join(quote(e.column.name, MYSQL) for e in fk.elements)
            ondelete = fk.ondelete.upper() if fk.ondelete else ""
            tail = f" ON DELETE {ondelete}" if ondelete else ""
            body += (f",\n  FOREIGN KEY ({local}) REFERENCES {quote(remote_tbl.name, MYSQL)}"
                     f" ({remote}){tail}")

    tail = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci" if lib == MYSQL else ""

    ddl = f"CREATE TABLE {quote(table.name, lib)} (\n  {body}\n){tail};"
    idx_lines = []
    by_name = {i.name: i for i in table.indexes}
    for name, _cols in sorted(useful_indexes(table), key=lambda x: x[0] or ""):
        idx = by_name[name]
        cols_txt = index_columns_sql(idx.columns, lib)
        uniq = "UNIQUE " if getattr(idx, "unique", False) else ""
        idx_lines.append(f"CREATE {uniq}INDEX {quote(idx.name, lib)} ON "
                         f"{quote(table.name, lib)} ({cols_txt});")
    return ddl + ("\n" + "\n".join(idx_lines) if idx_lines else "")


def header(title: str, lib: str, groups: dict[str, tuple[str, ...]], note: str) -> str:
    total = sum(1 for group in groups.values() for _ in group)
    lines = [
        "-- ============================================================================",
        f"-- {title}",
        f"-- 生成脚本：backend/scripts/gen_split_ddl.py（表归属见 "
        f"backend/app/infrastructure/database/table_ownership.py）",
        f"-- 生成时间：{dt.date(2026, 11, 18).isoformat()}",
        f"-- 目标引擎：{'MySQL 8.0（InnoDB / utf8mb4）' if lib == MYSQL else 'PostgreSQL 16+'}",
        f"-- 表数量：{total}",
        "--",
        f"-- {note}",
        "-- ============================================================================",
        "",
    ]
    return "\n".join(lines)


def dependency_order(names: tuple[str, ...], lib: str) -> list:
    """按外键依赖排序（同库内），保证 CREATE TABLE 时父表已存在。"""
    meta = Base.metadata
    tables = {n: meta.tables[n] for n in names}
    ordered, seen = [], set()

    def visit(t):
        if t.name in seen:
            return
        seen.add(t.name)
        for fk in t.foreign_key_constraints:
            parent = fk.elements[0].column.table.name
            if parent in tables and parent != t.name:
                visit(tables[parent])
        ordered.append(t)

    for t in tables.values():
        visit(t)
    return ordered


def build_mysql() -> str:
    names = mysql_tables()
    parts = [header("CrossBorder AI Hub · MySQL 业务主库（权威来源）", MYSQL, MYSQL_TABLES,
                    "业务写入先落 MySQL；分析库通过 Outbox/ETL 同步，不在此处出现")]
    parts.append("SET NAMES utf8mb4;\nSET FOREIGN_KEY_CHECKS = 0;\n")
    for group, tables in MYSQL_TABLES.items():
        parts.append(f"\n-- ---------------------------------------------------------------- {group}")
        for name in tables:
            parts.append("-- " + name)
            parts.append(emit_table(Base.metadata.tables[name], MYSQL))
            parts.append("")
    parts.append("SET FOREIGN_KEY_CHECKS = 1;")
    return "\n".join(parts)


def build_pg() -> str:
    parts = [header("CrossBorder AI Hub · PostgreSQL 分析库（MySQL 的只读副本）", POSTGRES,
                    POSTGRES_TABLES,
                    "分析库与业务库跨库部署，故不建跨库外键；关联列保留并建索引，"
                    "一致性由同步链路 + 对账任务保证")]
    parts.append("BEGIN;")
    for group, tables in POSTGRES_TABLES.items():
        parts.append(f"\n-- ---------------------------------------------------------------- {group}")
        for name in tables:
            parts.append("-- " + name)
            parts.append(emit_table(Base.metadata.tables[name], POSTGRES))
            parts.append("")
    parts.append("COMMIT;")
    return "\n".join(parts)


FACT_SQL = """-- ============================================================================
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
"""


def main() -> int:
    for path in (OUT_MYSQL, OUT_PG, OUT_PG_FACT):
        path.parent.mkdir(parents=True, exist_ok=True)
    OUT_MYSQL.write_text(build_mysql(), encoding="utf-8")
    OUT_PG.write_text(build_pg(), encoding="utf-8")
    OUT_PG_FACT.write_text(FACT_SQL, encoding="utf-8")
    for path in (OUT_MYSQL, OUT_PG, OUT_PG_FACT):
        lines = len(path.read_text(encoding="utf-8").splitlines())
        print(f"已生成 {path.relative_to(ROOT)}（{lines} 行）")
    print(f"MySQL 业务表 {len(mysql_tables())} 张；"
          f"PostgreSQL 分析表 {len(postgres_tables())} 张 + 宽表/同步元数据 "
          f"{sum(len(v) for v in POSTGRES_EXTRA_TABLES.values())} 张")
    return 0


if __name__ == "__main__":
    sys.exit(main())
