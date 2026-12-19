"""
知识库源对象

知识库原件（切片所依据的 PDF/MD/TXT）现在存放在对象存储里，
PostgreSQL 只保留 ``source_object_id`` 元数据。

Revision ID: 9e5b7d80f654
Revises: 48e82813776b
Create Date: 2026-11-17 14:54:39.887480
"""
from alembic import op
import sqlalchemy as sa

revision = '9e5b7d80f654'
down_revision = '48e82813776b'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('customer_knowledge_documents',
                  sa.Column('source_object_id', sa.Integer(), nullable=True))
    op.create_index('ix_knowledge_org_source_object', 'customer_knowledge_documents',
                    ['org_id', 'source_object_id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_knowledge_org_source_object', table_name='customer_knowledge_documents')
    op.drop_column('customer_knowledge_documents', 'source_object_id')
