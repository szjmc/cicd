"""
补货引擎：任务 明细 审批 快照

Revision ID: 33707272b1c9
Revises: 4f9f897fce3e
Create Date: 2026-11-18 01:31:42.004581
"""
from alembic import op
import sqlalchemy as sa


revision = '33707272b1c9'
down_revision = '4f9f897fce3e'
branch_labels = None
depends_on = None



def upgrade() -> None:
    op.create_table('replenishment_rules',
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('is_default', sa.Boolean(), nullable=False),
    sa.Column('service_level', sa.Float(), nullable=False),
    sa.Column('review_period_days', sa.Integer(), nullable=False),
    sa.Column('budget_limit', sa.Float(), nullable=True),
    sa.Column('allow_budget_override', sa.Boolean(), nullable=False),
    sa.Column('constraints', sa.JSON(), nullable=True),
    sa.Column('version', sa.String(length=32), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('replenishment_rules', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_replenishment_rules_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_replenishment_rules_org_id'), ['org_id'], unique=False)
    op.create_table('replenishment_tasks',
    sa.Column('task_no', sa.String(length=100), nullable=False),
    sa.Column('plan_type', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=30), nullable=False),
    sa.Column('rule_id', sa.Integer(), nullable=True),
    sa.Column('forecast_task_id', sa.Integer(), nullable=True),
    sa.Column('store_id', sa.Integer(), nullable=True),
    sa.Column('warehouse_id', sa.Integer(), nullable=True),
    sa.Column('demand_source', sa.String(length=30), nullable=True),
    sa.Column('idempotency_key', sa.String(length=200), nullable=True),
    sa.Column('submitted_by', sa.Integer(), nullable=True),
    sa.Column('approved_by', sa.Integer(), nullable=True),
    sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('rejection_reason', sa.Text(), nullable=True),
    sa.Column('total_qty', sa.Integer(), nullable=False),
    sa.Column('total_amount', sa.Float(), nullable=False),
    sa.Column('currency', sa.String(length=10), nullable=False),
    sa.Column('budget_limit', sa.Float(), nullable=True),
    sa.Column('budget_committed', sa.Float(), nullable=True),
    sa.Column('risk_summary', sa.JSON(), nullable=True),
    sa.Column('warnings', sa.JSON(), nullable=True),
    sa.Column('dependency_snapshot', sa.JSON(), nullable=True),
    sa.Column('rules_version', sa.String(length=32), nullable=True),
    sa.Column('ai_note', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['forecast_task_id'], ['forecast_tasks.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['rule_id'], ['replenishment_rules.id'], ),
    sa.ForeignKeyConstraint(['store_id'], ['stores.id'], ),
    sa.ForeignKeyConstraint(['warehouse_id'], ['warehouses.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('replenishment_tasks', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_replenishment_tasks_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_replenishment_tasks_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_replenishment_tasks_idempotency_key'), ['idempotency_key'], unique=False)
        batch_op.create_index(batch_op.f('ix_replenishment_tasks_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_replenishment_tasks_task_no'), ['task_no'], unique=False)
    op.create_table('replenishment_approvals',
    sa.Column('task_id', sa.Integer(), nullable=False),
    sa.Column('approver_id', sa.Integer(), nullable=False),
    sa.Column('decision', sa.String(length=20), nullable=False),
    sa.Column('comment', sa.Text(), nullable=True),
    sa.Column('from_status', sa.String(length=30), nullable=True),
    sa.Column('to_status', sa.String(length=30), nullable=True),
    sa.Column('decided_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['task_id'], ['replenishment_tasks.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('replenishment_approvals', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_replenishment_approvals_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_replenishment_approvals_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_replenishment_approvals_task_id'), ['task_id'], unique=False)
    op.create_table('replenishment_items',
    sa.Column('task_id', sa.Integer(), nullable=False),
    sa.Column('sku_id', sa.Integer(), nullable=False),
    sa.Column('supplier_id', sa.Integer(), nullable=True),
    sa.Column('warehouse_id', sa.Integer(), nullable=True),
    sa.Column('on_hand', sa.Integer(), nullable=False),
    sa.Column('in_transit', sa.Integer(), nullable=False),
    sa.Column('committed', sa.Integer(), nullable=False),
    sa.Column('inventory_position', sa.Float(), nullable=False),
    sa.Column('forecast_demand', sa.Float(), nullable=False),
    sa.Column('safety_stock', sa.Float(), nullable=False),
    sa.Column('reorder_point', sa.Float(), nullable=False),
    sa.Column('target_stock', sa.Float(), nullable=False),
    sa.Column('raw_quantity', sa.Integer(), nullable=False),
    sa.Column('suggested_qty', sa.Integer(), nullable=False),
    sa.Column('unit_cost', sa.Float(), nullable=False),
    sa.Column('suggested_amount', sa.Float(), nullable=False),
    sa.Column('currency', sa.String(length=10), nullable=False),
    sa.Column('expected_stockout_date', sa.Date(), nullable=True),
    sa.Column('expected_arrival_date', sa.Date(), nullable=True),
    sa.Column('risk_level', sa.String(length=20), nullable=False),
    sa.Column('suggestion_type', sa.String(length=20), nullable=False),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('warnings', sa.JSON(), nullable=True),
    sa.Column('calculation', sa.JSON(), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['sku_id'], ['product_skus.id'], ),
    sa.ForeignKeyConstraint(['supplier_id'], ['suppliers.id'], ),
    sa.ForeignKeyConstraint(['task_id'], ['replenishment_tasks.id'], ),
    sa.ForeignKeyConstraint(['warehouse_id'], ['warehouses.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('replenishment_items', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_replenishment_items_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_replenishment_items_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_replenishment_items_sku_id'), ['sku_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_replenishment_items_task_id'), ['task_id'], unique=False)
    op.create_table('replenishment_snapshots',
    sa.Column('task_id', sa.Integer(), nullable=False),
    sa.Column('stage', sa.String(length=30), nullable=False),
    sa.Column('inputs', sa.JSON(), nullable=True),
    sa.Column('calculation', sa.JSON(), nullable=True),
    sa.Column('rules_version', sa.String(length=32), nullable=True),
    sa.Column('service_level', sa.Float(), nullable=True),
    sa.Column('data_version', sa.JSON(), nullable=True),
    sa.Column('input_hash', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['task_id'], ['replenishment_tasks.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('replenishment_snapshots', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_replenishment_snapshots_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_replenishment_snapshots_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_replenishment_snapshots_task_id'), ['task_id'], unique=False)

    # 阶段五：供应商有效期 / 单件物流成本（补货有效期与调拨成本约束所需，可空，向后兼容）
    with op.batch_alter_table('suppliers', schema=None) as batch_op:
        batch_op.add_column(sa.Column('shelf_life_days', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('logistics_cost_per_unit', sa.Float(), nullable=False,
                                      server_default='0'))


def downgrade() -> None:
    with op.batch_alter_table('suppliers', schema=None) as batch_op:
        batch_op.drop_column('logistics_cost_per_unit')
        batch_op.drop_column('shelf_life_days')

    op.drop_table('replenishment_snapshots')
    op.drop_table('replenishment_items')
    op.drop_table('replenishment_approvals')
    op.drop_table('replenishment_tasks')
    op.drop_table('replenishment_rules')
