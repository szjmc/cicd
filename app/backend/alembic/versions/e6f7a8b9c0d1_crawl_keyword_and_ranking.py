"""爬虫采集观测表：热门畅销词 + 畅销榜

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
Create Date: 2026-11-17 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = 'e6f7a8b9c0d1'
down_revision = 'd5e6f7a8b9c0'
branch_labels = None
depends_on = None


def _has_table(table):
    conn = op.get_bind()
    return table in sa.inspect(conn).get_table_names()


def upgrade() -> None:
    if not _has_table('dh_crawl_keyword_observation'):
        op.create_table(
            'dh_crawl_keyword_observation',
            sa.Column('keyword', sa.String(length=200), nullable=False),
            sa.Column('seed_keyword', sa.String(length=200), nullable=True),
            sa.Column('position', sa.Integer(), nullable=True),
            sa.Column('source_type', sa.String(length=30), nullable=False, server_default='RELATED_SEARCH'),
            sa.Column('source_url', sa.String(length=500), nullable=True),
            sa.Column('snapshot_date', sa.String(length=10), nullable=False),
            sa.Column('observed_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('crawl_task_id', sa.Integer(), nullable=True),
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('org_id', sa.Integer(), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('created_by', sa.Integer(), nullable=True),
            sa.Column('updated_by', sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(['org_id'], ['organizations.id']),
            sa.ForeignKeyConstraint(['crawl_task_id'], ['dh_crawl_task.id']),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('org_id', 'keyword', 'seed_keyword', 'snapshot_date',
                                name='uq_dh_kw_org_keyword_seed_day'),
        )
        op.create_index('ix_dh_crawl_keyword_observation_keyword', 'dh_crawl_keyword_observation', ['keyword'])
        op.create_index('ix_dh_crawl_keyword_observation_seed_keyword', 'dh_crawl_keyword_observation', ['seed_keyword'])
        op.create_index('ix_dh_crawl_keyword_observation_snapshot_date', 'dh_crawl_keyword_observation', ['snapshot_date'])
        op.create_index('ix_dh_crawl_keyword_observation_org_id', 'dh_crawl_keyword_observation', ['org_id'])
        op.create_index('ix_dh_crawl_keyword_observation_crawl_task_id', 'dh_crawl_keyword_observation', ['crawl_task_id'])

    if not _has_table('dh_crawl_ranking_observation'):
        op.create_table(
            'dh_crawl_ranking_observation',
            sa.Column('category', sa.String(length=80), nullable=False),
            sa.Column('asin', sa.String(length=10), nullable=False),
            sa.Column('rank', sa.Integer(), nullable=True),
            sa.Column('title', sa.String(length=1000), nullable=True),
            sa.Column('price', sa.Numeric(precision=18, scale=2), nullable=True),
            sa.Column('currency', sa.String(length=10), nullable=True),
            sa.Column('rating', sa.Numeric(precision=4, scale=2), nullable=True),
            sa.Column('review_count', sa.Integer(), nullable=True),
            sa.Column('image_url', sa.String(length=1000), nullable=True),
            sa.Column('product_url', sa.String(length=1000), nullable=True),
            sa.Column('source_url', sa.String(length=500), nullable=True),
            sa.Column('snapshot_date', sa.String(length=10), nullable=False),
            sa.Column('observed_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('crawl_task_id', sa.Integer(), nullable=True),
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('org_id', sa.Integer(), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('created_by', sa.Integer(), nullable=True),
            sa.Column('updated_by', sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(['org_id'], ['organizations.id']),
            sa.ForeignKeyConstraint(['crawl_task_id'], ['dh_crawl_task.id']),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('org_id', 'category', 'asin', 'snapshot_date',
                                name='uq_dh_rank_org_cat_asin_day'),
        )
        op.create_index('ix_dh_crawl_ranking_observation_category', 'dh_crawl_ranking_observation', ['category'])
        op.create_index('ix_dh_crawl_ranking_observation_asin', 'dh_crawl_ranking_observation', ['asin'])
        op.create_index('ix_dh_crawl_ranking_observation_snapshot_date', 'dh_crawl_ranking_observation', ['snapshot_date'])
        op.create_index('ix_dh_crawl_ranking_observation_org_id', 'dh_crawl_ranking_observation', ['org_id'])
        op.create_index('ix_dh_crawl_ranking_observation_crawl_task_id', 'dh_crawl_ranking_observation', ['crawl_task_id'])


def downgrade() -> None:
    if _has_table('dh_crawl_ranking_observation'):
        op.drop_table('dh_crawl_ranking_observation')
    if _has_table('dh_crawl_keyword_observation'):
        op.drop_table('dh_crawl_keyword_observation')
