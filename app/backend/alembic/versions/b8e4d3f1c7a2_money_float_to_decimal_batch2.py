"""补齐遗漏的金额类 Float → 定点数（第二批 14 列）。

背景：`a7f3c2d9e6b1` 把 33 个「金额」列改成了 NUMERIC，但漏了四组语义也是金额的列：

- 选品利润测算的分项成本：`selection_cost_models.{fx_rate, first_leg, last_leg, storage_share, ad_reserve}`
  （头程/尾程/仓储分摊/广告预留都是钱，`fx_rate` 是汇率）；
- 选品结果的利润：`product_weekly_facts.gross_profit`、`product_selection_results.estimated_profit`；
- 成本参数与变更留痕：`cost_parameters.value`、`cost_parameter_versions.{old_value,new_value}`、
  `param_change_requests.{old_value,proposed_value}`、`env_events.{change_value,suggested_param_value}`
  （参数值本身可以是「每公斤运费」这类金额，也可以是比率，统一 6 位小数定点）。

为什么不改剩下的 41 个 Float：它们是**评分/比率/比率型指标/数量/时长**
（`total_score`、`profit_score`、`wape`、`service_level`、`predicted_qty`、`duration_ms` 等），
参与排序与阈值比较，改定点只会引入新的舍入争议。

Revision ID: b8e4d3f1c7a2
Revises: a7f3c2d9e6b1
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b8e4d3f1c7a2"
down_revision = "a7f3c2d9e6b1"
branch_labels = None
depends_on = None

#: (表, 列, 精度, 小数位) —— 全部可空，转换不涉及 NOT NULL 变更
MONEY_COLUMNS = (
    ("product_weekly_facts", "gross_profit", 18, 2),
    ("product_selection_results", "estimated_profit", 18, 2),
    ("selection_cost_models", "fx_rate", 18, 8),
    ("selection_cost_models", "first_leg", 18, 4),
    ("selection_cost_models", "last_leg", 18, 4),
    ("selection_cost_models", "storage_share", 18, 4),
    ("selection_cost_models", "ad_reserve", 18, 4),
    ("cost_parameters", "value", 18, 6),
    ("cost_parameter_versions", "old_value", 18, 6),
    ("cost_parameter_versions", "new_value", 18, 6),
    ("param_change_requests", "old_value", 18, 6),
    ("param_change_requests", "proposed_value", 18, 6),
    ("env_events", "change_value", 18, 6),
    ("env_events", "suggested_param_value", 18, 6),
)


def _has_table(bind, name: str) -> bool:
    try:
        return sa.inspect(bind).has_table(name)
    except Exception:  # pragma: no cover —— offline 模式没有连接
        return True


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name if bind is not None else "postgresql"
    for table, column, precision, scale in MONEY_COLUMNS:
        if not _has_table(bind, table):
            continue  # 该表不在这套库的归属里（业务表只在 MySQL）
        op.alter_column(
            table, column,
            type_=sa.Numeric(precision, scale),
            existing_type=sa.Float(),
            existing_nullable=True,
            postgresql_using='"%s"::numeric(%d, %d)' % (column, precision, scale),
        )


def downgrade() -> None:
    bind = op.get_bind()
    for table, column, _precision, _scale in MONEY_COLUMNS:
        if not _has_table(bind, table):
            continue
        op.alter_column(
            table, column,
            type_=sa.Float(),
            existing_type=sa.Numeric(),
            existing_nullable=True,
            postgresql_using='"%s"::double precision' % column,
        )
