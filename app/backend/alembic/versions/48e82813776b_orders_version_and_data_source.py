"""
订单版本与数据来源

新增乐观锁 ``version`` 与 ``data_source``（MOCK vs INTERNAL）标记，
这是订单状态变更与数据来源如实标注所必需的。

Revision ID: 48e82813776b
Revises: 64c8e67132af
Create Date: 2026-11-17 14:48:42.479530
"""
from alembic import op
import sqlalchemy as sa

revision = '48e82813776b'
down_revision = '64c8e67132af'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 用普通 ADD COLUMN 以避免重建表（指向 warehouses/storage_objects 的外键
    # 已在 64c8e67132af 中创建；ORM 里仍声明这些外键）。
    op.add_column('orders', sa.Column('version', sa.Integer(), nullable=False, server_default='1'))
    op.add_column('orders',
                  sa.Column('data_source', sa.String(length=30), nullable=False,
                            server_default='INTERNAL'))
    op.create_index('ix_orders_org_status_ordered', 'orders',
                    ['org_id', 'status', 'ordered_at'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_orders_org_status_ordered', table_name='orders')
    op.drop_column('orders', 'data_source')
    op.drop_column('orders', 'version')
