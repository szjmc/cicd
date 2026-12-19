"""金额类 Float 列统一改定点数 NUMERIC(18, 2|4)。

背景：金额字段用 FLOAT/DOUBLE 存会出现尾差（0.1 + 0.2 != 0.3），对账时 1 分钱的差
就能把「业务库 vs 分析库」判成不一致。本次把 33 个金额类列（单价/成本/总额/预算/
营收/手续费）从 Float 改成 Numeric(18, 2)（总额类）或 Numeric(18, 4)（单价类）。

不动的部分：评分/比率/预测值（wape、confidence、credibility、service_level、
platform_fee_rate 等）保持 Float —— 它们参与比较排序，改定点数只会引入新的舍入争议。

对应 ORM：app/models/{commerce,supply,selection,selection_pipeline,replenishment,
customer}.py；双库 DDL 由 scripts/gen_split_ddl.py 重新生成（MySQL 侧 DECIMAL、
PG 侧 NUMERIC）。

Revision ID: a7f3c2d9e6b1
Revises: e5c9a1f2b7d8
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a7f3c2d9e6b1"
down_revision = "e5c9a1f2b7d8"
branch_labels = None
depends_on = None

#: (表, 列, 精度, 小数位, 是否可空) —— 由 ORM 元数据生成，不查库，offline 也能跑
MONEY_COLUMNS = (
    ("replenishment_rules", "budget_limit", 18, 2, True),
    ("suppliers", "logistics_cost_per_unit", 18, 4, False),
    ("product_selection_results", "estimated_cost", 18, 4, True),
    ("product_skus", "cost_price", 18, 4, True),
    ("product_skus", "sale_price", 18, 4, True),
    ("product_weekly_facts", "net_revenue", 18, 2, False),
    ("selection_items", "price", 18, 4, True),
    ("orders", "total_amount", 18, 2, False),
    ("replenishment_cost_cards", "unit_cost", 18, 4, True),
    ("replenishment_cost_cards", "logistics_cost_per_unit", 18, 4, False),
    ("replenishment_plans", "suggested_amount", 18, 2, False),
    ("selection_cost_models", "selling_price", 18, 2, False),
    ("selection_cost_models", "unit_cost", 18, 4, True),
    ("selection_cost_models", "fulfillment_fee", 18, 2, True),
    ("selection_cost_models", "total_cost", 18, 2, True),
    ("selection_offers", "unit_price", 18, 4, True),
    ("selection_snapshots", "price", 18, 4, True),
    ("sku_daily_sales", "gross_revenue", 18, 2, False),
    ("sku_daily_sales", "net_revenue", 18, 2, False),
    ("sku_daily_sales", "price", 18, 4, True),
    ("supplier_skus", "unit_cost", 18, 4, False),
    ("customer_tickets", "amount", 18, 2, True),
    ("order_items", "unit_price", 18, 4, False),
    ("order_items", "cost_price", 18, 4, True),
    ("purchase_orders", "unit_cost", 18, 4, True),
    ("purchase_orders", "total_amount", 18, 2, True),
    ("replenishment_tasks", "total_amount", 18, 2, False),
    ("replenishment_tasks", "budget_limit", 18, 2, True),
    ("replenishment_tasks", "budget_committed", 18, 2, True),
    ("product_amortization_records", "base_qty", 18, 2, True),
    ("product_amortization_records", "monthly_sales_used", 18, 2, True),
    ("purchase_order_items", "unit_cost", 18, 4, False),
    ("purchase_order_items", "amount", 18, 2, False),
    ("replenishment_items", "unit_cost", 18, 4, False),
    ("replenishment_items", "suggested_amount", 18, 2, False),
    ("product_profit_snapshots", "break_even_qty", 18, 2, True),
)


#: 兼容视图 `skus`（= SELECT * FROM product_skus，阶段三加的别名视图）。
#: PostgreSQL 不允许修改被视图依赖的列类型，所以必须先删视图再重建。
_SKUS_VIEW = "CREATE VIEW skus AS SELECT * FROM product_skus"


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name if bind is not None else "postgresql"
    if dialect != "mysql":
        op.execute("DROP VIEW IF EXISTS skus")
    dialect = bind.dialect.name if bind is not None else "postgresql"
    for table, column, precision, scale, nullable in MONEY_COLUMNS:
        if dialect == "mysql":
            # DOUBLE → DECIMAL 由 MySQL 负责按 scale 四舍五入，无需额外 USING
            op.execute("ALTER TABLE `%s` MODIFY `%s` DECIMAL(%d, %d) %s"
                       % (table, column, precision, scale, "NULL" if nullable else "NOT NULL"))
            continue
        op.alter_column(
            table, column,
            existing_type=sa.Float(),
            type_=sa.Numeric(precision, scale),
            existing_nullable=nullable,
            postgresql_using='"%s"::numeric(%d, %d)' % (column, precision, scale),
        )
    if dialect != "mysql":
        op.execute(_SKUS_VIEW)


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name if bind is not None else "postgresql"
    if dialect != "mysql":
        op.execute("DROP VIEW IF EXISTS skus")
    for table, column, precision, scale, nullable in MONEY_COLUMNS:
        if dialect == "mysql":
            op.execute("ALTER TABLE `%s` MODIFY `%s` DOUBLE %s"
                       % (table, column, "NULL" if nullable else "NOT NULL"))
            continue
        op.alter_column(
            table, column,
            existing_type=sa.Numeric(precision, scale),
            type_=sa.Float(),
            existing_nullable=nullable,
            postgresql_using='"%s"::double precision' % column,
        )
    if dialect != "mysql":
        op.execute(_SKUS_VIEW)
