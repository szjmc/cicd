"""BI 训练 SQL 样例 + 补货成本卡数据来源

Revision ID: d5e6f7a8b9c0
Revises: c1f2a3b4d5e6
Create Date: 2026-11-17 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = 'd5e6f7a8b9c0'
down_revision = 'c1f2a3b4d5e6'
branch_labels = None
depends_on = None


def _columns(table):
    """返回表的列名集合；表不存在时返回空集合。"""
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
    # 训练 SQL 样例：问题 → 只读 SQL（命中后仍要过 sql_guard 的只读校验）
    if not _has_table('bi_trained_sqls'):
        op.create_table(
            'bi_trained_sqls',
            sa.Column('question', sa.String(length=500), nullable=False),
            sa.Column('sql', sa.Text(), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('chart_type', sa.String(length=30), nullable=False, server_default='table'),
            sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('org_id', sa.Integer(), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('created_by', sa.Integer(), nullable=True),
            sa.Column('updated_by', sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(['org_id'], ['organizations.id']),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index('ix_bi_trained_sqls_org_id', 'bi_trained_sqls', ['org_id'])

    # 补货成本卡：数据来源（演示数据必须能被识别出来）
    cols = _columns('replenishment_cost_cards')
    if 'data_source' not in cols:
        op.add_column('replenishment_cost_cards',
                      sa.Column('data_source', sa.String(length=30), nullable=False,
                                server_default='IMPORT'))


def downgrade() -> None:
    cols = _columns('replenishment_cost_cards')
    if 'data_source' in cols:
        op.drop_column('replenishment_cost_cards', 'data_source')
    if _has_table('bi_trained_sqls'):
        op.drop_table('bi_trained_sqls')
