"""BI 指标管理/绑定/模拟应用 + 补货运输方式

Revision ID: c1f2a3b4d5e6
Revises: 856791db537e
Create Date: 2026-11-17 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = 'c1f2a3b4d5e6'
down_revision = '856791db537e'
branch_labels = None
depends_on = None


def _columns(table):
    """返回该表当前已存在的列名。"""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    if table not in inspector.get_table_names():
        return set()
    return {c['name'] for c in inspector.get_columns(table)}


def _has_table(table):
    """表是否存在。"""
    conn = op.get_bind()
    return table in sa.inspect(conn).get_table_names()


def upgrade() -> None:
    # ---------------- 指标定义：平台与展示规则 ----------------
    cols = _columns('bi_metric_definitions')
    if 'platform_code' not in cols:
        op.add_column('bi_metric_definitions',
                      sa.Column('platform_code', sa.String(length=40), nullable=True))
    if 'display_rule' not in cols:
        op.add_column('bi_metric_definitions',
                      sa.Column('display_rule', sa.JSON(), nullable=True))

    # ---------------- 指标绑定 ----------------
    if not _has_table('bi_metric_bindings'):
        op.create_table(
            'bi_metric_bindings',
            sa.Column('metric_code', sa.String(length=100), nullable=False),
            sa.Column('mode', sa.String(length=20), nullable=False),
            sa.Column('endpoint', sa.String(length=1000), nullable=True),
            sa.Column('method', sa.String(length=10), nullable=False, server_default='GET'),
            sa.Column('auth_ref', sa.String(length=200), nullable=True),
            sa.Column('params', sa.JSON(), nullable=True),
            sa.Column('body_template', sa.JSON(), nullable=True),
            sa.Column('response_path', sa.String(length=200), nullable=True),
            sa.Column('schedule', sa.String(length=100), nullable=True),
            sa.Column('enabled', sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('org_id', sa.Integer(), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('created_by', sa.Integer(), nullable=True),
            sa.Column('updated_by', sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(['org_id'], ['organizations.id']),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index('ix_bi_metric_bindings_metric_code', 'bi_metric_bindings', ['metric_code'])
        op.create_index('ix_bi_metric_bindings_org_id', 'bi_metric_bindings', ['org_id'])

    # ---------------- 指标数据点 ----------------
    if not _has_table('bi_metric_points'):
        op.create_table(
            'bi_metric_points',
            sa.Column('metric_code', sa.String(length=100), nullable=False),
            sa.Column('point_date', sa.String(length=10), nullable=False),
            sa.Column('value', sa.Float(), nullable=False),
            sa.Column('source', sa.String(length=40), nullable=False, server_default='MANUAL'),
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('org_id', sa.Integer(), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('created_by', sa.Integer(), nullable=True),
            sa.Column('updated_by', sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(['org_id'], ['organizations.id']),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index('ix_bi_metric_points_metric_code', 'bi_metric_points', ['metric_code'])
        op.create_index('ix_bi_metric_points_org_id', 'bi_metric_points', ['org_id'])

    # ---------------- 模拟应用系统 ----------------
    if not _has_table('bi_simulation_apps'):
        op.create_table(
            'bi_simulation_apps',
            sa.Column('app_code', sa.String(length=100), nullable=False),
            sa.Column('name', sa.String(length=300), nullable=True),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('return_mode', sa.String(length=20), nullable=False, server_default='STATIC'),
            sa.Column('response_payload', sa.JSON(), nullable=True),
            sa.Column('enabled', sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('org_id', sa.Integer(), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('created_by', sa.Integer(), nullable=True),
            sa.Column('updated_by', sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(['org_id'], ['organizations.id']),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index('ix_bi_simulation_apps_app_code', 'bi_simulation_apps', ['app_code'])
        op.create_index('ix_bi_simulation_apps_org_id', 'bi_simulation_apps', ['org_id'])

    # ---------------- 补货成本卡：运输方式 + 数据来源 ----------------
    cols = _columns('replenishment_cost_cards')
    if 'transport_mode' not in cols:
        op.add_column('replenishment_cost_cards',
                      sa.Column('transport_mode', sa.String(length=40), nullable=True))
    if 'data_source' not in cols:
        op.add_column('replenishment_cost_cards',
                      sa.Column('data_source', sa.String(length=30), nullable=False,
                                server_default='IMPORT'))


def downgrade() -> None:
    cols = _columns('replenishment_cost_cards')
    if 'data_source' in cols:
        op.drop_column('replenishment_cost_cards', 'data_source')
    if 'transport_mode' in cols:
        op.drop_column('replenishment_cost_cards', 'transport_mode')

    for table in ('bi_simulation_apps', 'bi_metric_points', 'bi_metric_bindings'):
        if _has_table(table):
            op.drop_table(table)

    cols = _columns('bi_metric_definitions')
    if 'display_rule' in cols:
        op.drop_column('bi_metric_definitions', 'display_rule')
    if 'platform_code' in cols:
        op.drop_column('bi_metric_definitions', 'platform_code')
