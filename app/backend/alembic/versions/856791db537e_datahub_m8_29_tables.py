"""datahub M8 29 tables

Revision ID: 856791db537e
Revises: b8e4d3f1c7a2
Create Date: 2026-11-20 06:57:42.524261
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '856791db537e'
down_revision = 'b8e4d3f1c7a2'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # M8 全球商品数据中心：29 张表（MySQL dh_* 业务/目录表 + PG dh_pg_* 分析表）
    op.create_table('dh_data_platform',
    sa.Column('code', sa.String(length=40), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('platform_type', sa.String(length=30), nullable=False),
    sa.Column('homepage', sa.String(length=300), nullable=True),
    sa.Column('api_capability', sa.String(length=20), nullable=False),
    sa.Column('api_note', sa.Text(), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('org_id', 'code', name='uq_dh_platform_org_code')
    )
    with op.batch_alter_table('dh_data_platform', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_data_platform_code'), ['code'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_platform_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_platform_org_id'), ['org_id'], unique=False)

    op.create_table('dh_data_pool',
    sa.Column('code', sa.String(length=40), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('pool_type', sa.String(length=20), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('owner', sa.String(length=120), nullable=True),
    sa.Column('access_scope', sa.String(length=20), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('org_id', 'code', name='uq_dh_pool_org_code')
    )
    with op.batch_alter_table('dh_data_pool', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_data_pool_code'), ['code'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_pool_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_pool_org_id'), ['org_id'], unique=False)

    op.create_table('dh_pg_market_snapshot',
    sa.Column('snapshot_date', sa.Date(), nullable=True),
    sa.Column('country_code', sa.String(length=10), nullable=True),
    sa.Column('platform_code', sa.String(length=40), nullable=True),
    sa.Column('category', sa.String(length=120), nullable=True),
    sa.Column('listing_count', sa.Integer(), nullable=True),
    sa.Column('brand_count', sa.Integer(), nullable=True),
    sa.Column('avg_price', sa.Numeric(precision=18, scale=4), nullable=True),
    sa.Column('median_price', sa.Numeric(precision=18, scale=4), nullable=True),
    sa.Column('top10_share', sa.Float(), nullable=True),
    sa.Column('new_listing_ratio', sa.Float(), nullable=True),
    sa.Column('est_market_qty', sa.Integer(), nullable=True),
    sa.Column('est_market_value', sa.Numeric(precision=20, scale=4), nullable=True),
    sa.Column('metrics', sa.JSON(), nullable=True),
    sa.Column('is_test_data', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dh_pg_market_snapshot', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_pg_market_snapshot_category'), ['category'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_market_snapshot_country_code'), ['country_code'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_market_snapshot_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_market_snapshot_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_market_snapshot_snapshot_date'), ['snapshot_date'], unique=False)

    op.create_table('dh_pg_price_history',
    sa.Column('unified_product_id', sa.Integer(), nullable=True),
    sa.Column('global_product_id', sa.String(length=60), nullable=True),
    sa.Column('platform_code', sa.String(length=40), nullable=True),
    sa.Column('country_code', sa.String(length=10), nullable=True),
    sa.Column('external_id', sa.String(length=80), nullable=True),
    sa.Column('price', sa.Numeric(precision=18, scale=4), nullable=True),
    sa.Column('currency', sa.String(length=10), nullable=True),
    sa.Column('price_cny', sa.Numeric(precision=18, scale=4), nullable=True),
    sa.Column('fx_rate', sa.Numeric(precision=18, scale=8), nullable=True),
    sa.Column('coupon', sa.Numeric(precision=18, scale=4), nullable=True),
    sa.Column('is_promo', sa.Boolean(), nullable=False),
    sa.Column('observed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('source_id', sa.Integer(), nullable=True),
    sa.Column('access_method', sa.String(length=30), nullable=True),
    sa.Column('value_state', sa.String(length=16), nullable=False),
    sa.Column('lineage_id', sa.Integer(), nullable=True),
    sa.Column('is_test_data', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dh_pg_price_history', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_pg_price_history_external_id'), ['external_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_price_history_global_product_id'), ['global_product_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_price_history_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_price_history_observed_at'), ['observed_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_price_history_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_price_history_unified_product_id'), ['unified_product_id'], unique=False)

    op.create_table('dh_pg_product_analysis',
    sa.Column('global_product_id', sa.String(length=60), nullable=True),
    sa.Column('unified_product_id', sa.Integer(), nullable=True),
    sa.Column('dataset_id', sa.Integer(), nullable=True),
    sa.Column('country_code', sa.String(length=10), nullable=True),
    sa.Column('platform_code', sa.String(length=40), nullable=True),
    sa.Column('category', sa.String(length=120), nullable=True),
    sa.Column('brand', sa.String(length=200), nullable=True),
    sa.Column('price_band', sa.String(length=24), nullable=True),
    sa.Column('price_min', sa.Numeric(precision=18, scale=4), nullable=True),
    sa.Column('price_median', sa.Numeric(precision=18, scale=4), nullable=True),
    sa.Column('price_max', sa.Numeric(precision=18, scale=4), nullable=True),
    sa.Column('listing_count', sa.Integer(), nullable=True),
    sa.Column('competition_index', sa.Float(), nullable=True),
    sa.Column('demand_index', sa.Float(), nullable=True),
    sa.Column('opportunity_index', sa.Float(), nullable=True),
    sa.Column('analysis_date', sa.Date(), nullable=True),
    sa.Column('is_test_data', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dh_pg_product_analysis', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_pg_product_analysis_analysis_date'), ['analysis_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_product_analysis_country_code'), ['country_code'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_product_analysis_dataset_id'), ['dataset_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_product_analysis_global_product_id'), ['global_product_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_product_analysis_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_product_analysis_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_product_analysis_platform_code'), ['platform_code'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_product_analysis_unified_product_id'), ['unified_product_id'], unique=False)

    op.create_table('dh_pg_rd_opportunity',
    sa.Column('opportunity_code', sa.String(length=60), nullable=False),
    sa.Column('source_global_product_id', sa.String(length=60), nullable=True),
    sa.Column('category', sa.String(length=120), nullable=True),
    sa.Column('country_code', sa.String(length=10), nullable=True),
    sa.Column('platform_code', sa.String(length=40), nullable=True),
    sa.Column('title', sa.String(length=400), nullable=True),
    sa.Column('pain_point', sa.Text(), nullable=True),
    sa.Column('spec_gap', sa.Text(), nullable=True),
    sa.Column('price_target', sa.Numeric(precision=18, scale=4), nullable=True),
    sa.Column('est_margin', sa.Float(), nullable=True),
    sa.Column('demand_score', sa.Float(), nullable=True),
    sa.Column('competition_score', sa.Float(), nullable=True),
    sa.Column('composite_score', sa.Float(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('evidence', sa.JSON(), nullable=True),
    sa.Column('lineage_id', sa.Integer(), nullable=True),
    sa.Column('is_test_data', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dh_pg_rd_opportunity', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_pg_rd_opportunity_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_rd_opportunity_opportunity_code'), ['opportunity_code'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_rd_opportunity_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_rd_opportunity_source_global_product_id'), ['source_global_product_id'], unique=False)

    op.create_table('dh_pg_review_insight',
    sa.Column('global_product_id', sa.String(length=60), nullable=True),
    sa.Column('unified_product_id', sa.Integer(), nullable=True),
    sa.Column('platform_code', sa.String(length=40), nullable=True),
    sa.Column('country_code', sa.String(length=10), nullable=True),
    sa.Column('review_total', sa.Integer(), nullable=True),
    sa.Column('rating_avg', sa.Float(), nullable=True),
    sa.Column('star_distribution', sa.JSON(), nullable=True),
    sa.Column('pain_points', sa.JSON(), nullable=True),
    sa.Column('selling_points', sa.JSON(), nullable=True),
    sa.Column('sentiment', sa.Float(), nullable=True),
    sa.Column('analyzed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('is_test_data', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dh_pg_review_insight', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_pg_review_insight_global_product_id'), ['global_product_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_review_insight_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_review_insight_org_id'), ['org_id'], unique=False)

    op.create_table('dh_pg_sales_observation',
    sa.Column('unified_product_id', sa.Integer(), nullable=True),
    sa.Column('global_product_id', sa.String(length=60), nullable=True),
    sa.Column('platform_code', sa.String(length=40), nullable=True),
    sa.Column('country_code', sa.String(length=10), nullable=True),
    sa.Column('category', sa.String(length=120), nullable=True),
    sa.Column('observed_date', sa.Date(), nullable=True),
    sa.Column('bsr_rank', sa.Integer(), nullable=True),
    sa.Column('category_rank', sa.Integer(), nullable=True),
    sa.Column('est_monthly_qty', sa.Integer(), nullable=True),
    sa.Column('est_method', sa.String(length=60), nullable=True),
    sa.Column('review_count', sa.Integer(), nullable=True),
    sa.Column('rating', sa.Float(), nullable=True),
    sa.Column('value_state', sa.String(length=16), nullable=False),
    sa.Column('source_id', sa.Integer(), nullable=True),
    sa.Column('access_method', sa.String(length=30), nullable=True),
    sa.Column('is_test_data', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dh_pg_sales_observation', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_pg_sales_observation_country_code'), ['country_code'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_sales_observation_global_product_id'), ['global_product_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_sales_observation_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_sales_observation_observed_date'), ['observed_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_sales_observation_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_sales_observation_unified_product_id'), ['unified_product_id'], unique=False)

    op.create_table('dh_pg_trend_signal',
    sa.Column('signal_type', sa.String(length=30), nullable=False),
    sa.Column('keyword', sa.String(length=200), nullable=True),
    sa.Column('category', sa.String(length=120), nullable=True),
    sa.Column('country_code', sa.String(length=10), nullable=True),
    sa.Column('platform_code', sa.String(length=40), nullable=True),
    sa.Column('observed_date', sa.Date(), nullable=True),
    sa.Column('signal_score', sa.Float(), nullable=True),
    sa.Column('change_pct', sa.Float(), nullable=True),
    sa.Column('momentum', sa.String(length=20), nullable=True),
    sa.Column('source_id', sa.Integer(), nullable=True),
    sa.Column('is_test_data', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dh_pg_trend_signal', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_pg_trend_signal_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_trend_signal_keyword'), ['keyword'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_trend_signal_observed_date'), ['observed_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_pg_trend_signal_org_id'), ['org_id'], unique=False)

    op.create_table('dh_product_identity',
    sa.Column('global_product_id', sa.String(length=60), nullable=False),
    sa.Column('identity_type', sa.String(length=20), nullable=False),
    sa.Column('spu_code', sa.String(length=80), nullable=True),
    sa.Column('sku_code', sa.String(length=80), nullable=True),
    sa.Column('title', sa.String(length=600), nullable=True),
    sa.Column('brand', sa.String(length=200), nullable=True),
    sa.Column('model', sa.String(length=120), nullable=True),
    sa.Column('category', sa.String(length=120), nullable=True),
    sa.Column('gtin', sa.String(length=40), nullable=True),
    sa.Column('bundle_pieces', sa.Integer(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('canonical', sa.Boolean(), nullable=False),
    sa.Column('merged_into', sa.String(length=60), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('org_id', 'global_product_id', name='uq_dh_identity_gid')
    )
    with op.batch_alter_table('dh_product_identity', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_product_identity_global_product_id'), ['global_product_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_product_identity_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_product_identity_org_id'), ['org_id'], unique=False)

    op.create_table('dh_region',
    sa.Column('code', sa.String(length=20), nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('org_id', 'code', name='uq_dh_region_org_code')
    )
    with op.batch_alter_table('dh_region', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_region_code'), ['code'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_region_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_region_org_id'), ['org_id'], unique=False)

    op.create_table('dh_data_country',
    sa.Column('code', sa.String(length=10), nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('region_id', sa.Integer(), nullable=True),
    sa.Column('currency', sa.String(length=10), nullable=True),
    sa.Column('market_site', sa.String(length=60), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['region_id'], ['dh_region.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('org_id', 'code', name='uq_dh_country_org_code')
    )
    with op.batch_alter_table('dh_data_country', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_data_country_code'), ['code'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_country_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_country_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_country_region_id'), ['region_id'], unique=False)

    op.create_table('dh_data_source',
    sa.Column('code', sa.String(length=60), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('pool_id', sa.Integer(), nullable=False),
    sa.Column('region_id', sa.Integer(), nullable=True),
    sa.Column('country_id', sa.Integer(), nullable=True),
    sa.Column('platform_id', sa.Integer(), nullable=True),
    sa.Column('access_method', sa.String(length=30), nullable=False),
    sa.Column('source_kind', sa.String(length=20), nullable=False),
    sa.Column('credibility', sa.Float(), nullable=False),
    sa.Column('credibility_basis', sa.String(length=300), nullable=True),
    sa.Column('access_scope', sa.String(length=20), nullable=False),
    sa.Column('owner', sa.String(length=120), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('license_note', sa.Text(), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['country_id'], ['dh_data_country.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['platform_id'], ['dh_data_platform.id'], ),
    sa.ForeignKeyConstraint(['pool_id'], ['dh_data_pool.id'], ),
    sa.ForeignKeyConstraint(['region_id'], ['dh_region.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('org_id', 'code', name='uq_dh_source_org_code')
    )
    with op.batch_alter_table('dh_data_source', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_data_source_access_method'), ['access_method'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_source_code'), ['code'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_source_country_id'), ['country_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_source_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_source_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_source_platform_id'), ['platform_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_source_pool_id'), ['pool_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_source_region_id'), ['region_id'], unique=False)

    op.create_table('dh_crawl_task',
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('source_id', sa.Integer(), nullable=True),
    sa.Column('platform_id', sa.Integer(), nullable=True),
    sa.Column('target_url', sa.String(length=500), nullable=False),
    sa.Column('url_pattern', sa.String(length=300), nullable=True),
    sa.Column('rule', sa.JSON(), nullable=True),
    sa.Column('fields', sa.JSON(), nullable=True),
    sa.Column('frequency', sa.String(length=40), nullable=False),
    sa.Column('concurrency', sa.Integer(), nullable=False),
    sa.Column('rate_limit_per_min', sa.Integer(), nullable=False),
    sa.Column('login_state', sa.String(length=24), nullable=False),
    sa.Column('respect_robots', sa.Boolean(), nullable=False),
    sa.Column('compliance_note', sa.Text(), nullable=True),
    sa.Column('queue_state', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('last_run_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('next_run_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_result', sa.JSON(), nullable=True),
    sa.Column('quality_score', sa.Float(), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['platform_id'], ['dh_data_platform.id'], ),
    sa.ForeignKeyConstraint(['source_id'], ['dh_data_source.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dh_crawl_task', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_crawl_task_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_crawl_task_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_crawl_task_platform_id'), ['platform_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_crawl_task_source_id'), ['source_id'], unique=False)

    op.create_table('dh_data_connector',
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('connector_type', sa.String(length=20), nullable=False),
    sa.Column('source_id', sa.Integer(), nullable=True),
    sa.Column('platform_id', sa.Integer(), nullable=True),
    sa.Column('auth_type', sa.String(length=20), nullable=False),
    sa.Column('auth_status', sa.String(length=24), nullable=False),
    sa.Column('credential_cipher', sa.Text(), nullable=True),
    sa.Column('credential_hint', sa.String(length=120), nullable=True),
    sa.Column('endpoint', sa.String(length=400), nullable=True),
    sa.Column('api_scopes', sa.JSON(), nullable=True),
    sa.Column('data_scope', sa.JSON(), nullable=True),
    sa.Column('sync_mode', sa.String(length=20), nullable=False),
    sa.Column('sync_frequency', sa.String(length=40), nullable=True),
    sa.Column('rate_limit_per_min', sa.Integer(), nullable=True),
    sa.Column('retry_policy', sa.JSON(), nullable=True),
    sa.Column('cursor', sa.String(length=200), nullable=True),
    sa.Column('last_sync_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_sync_status', sa.String(length=20), nullable=True),
    sa.Column('auth_expire_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['platform_id'], ['dh_data_platform.id'], ),
    sa.ForeignKeyConstraint(['source_id'], ['dh_data_source.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('org_id', 'name', name='uq_dh_connector_org_name')
    )
    with op.batch_alter_table('dh_data_connector', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_data_connector_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_connector_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_connector_platform_id'), ['platform_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_connector_source_id'), ['source_id'], unique=False)

    op.create_table('dh_dataset',
    sa.Column('dataset_code', sa.String(length=80), nullable=False),
    sa.Column('dataset_name', sa.String(length=200), nullable=False),
    sa.Column('dataset_description', sa.Text(), nullable=True),
    sa.Column('data_pool_id', sa.Integer(), nullable=False),
    sa.Column('region_id', sa.Integer(), nullable=True),
    sa.Column('country_id', sa.Integer(), nullable=True),
    sa.Column('platform_id', sa.Integer(), nullable=True),
    sa.Column('source_id', sa.Integer(), nullable=True),
    sa.Column('data_type', sa.String(length=40), nullable=False),
    sa.Column('dataset_owner', sa.String(length=120), nullable=True),
    sa.Column('tenant_id', sa.String(length=60), nullable=True),
    sa.Column('access_scope', sa.String(length=20), nullable=False),
    sa.Column('schema_version', sa.String(length=20), nullable=False),
    sa.Column('dataset_version', sa.Integer(), nullable=False),
    sa.Column('update_strategy', sa.String(length=20), nullable=False),
    sa.Column('quality_status', sa.String(length=20), nullable=False),
    sa.Column('is_test_data', sa.Boolean(), nullable=False),
    sa.Column('field_schema', sa.JSON(), nullable=True),
    sa.Column('storage_object_id', sa.Integer(), nullable=True),
    sa.Column('source_note', sa.Text(), nullable=True),
    sa.Column('uploaded_by', sa.Integer(), nullable=True),
    sa.Column('uploaded_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('row_count', sa.Integer(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['country_id'], ['dh_data_country.id'], ),
    sa.ForeignKeyConstraint(['data_pool_id'], ['dh_data_pool.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['platform_id'], ['dh_data_platform.id'], ),
    sa.ForeignKeyConstraint(['region_id'], ['dh_region.id'], ),
    sa.ForeignKeyConstraint(['source_id'], ['dh_data_source.id'], ),
    sa.ForeignKeyConstraint(['storage_object_id'], ['storage_objects.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('org_id', 'dataset_code', name='uq_dh_dataset_code')
    )
    with op.batch_alter_table('dh_dataset', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_dataset_data_pool_id'), ['data_pool_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_dataset_dataset_code'), ['dataset_code'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_dataset_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_dataset_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_dataset_source_id'), ['source_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_dataset_tenant_id'), ['tenant_id'], unique=False)

    op.create_table('dh_crawl_record',
    sa.Column('crawl_task_id', sa.Integer(), nullable=False),
    sa.Column('url', sa.String(length=500), nullable=False),
    sa.Column('http_status', sa.Integer(), nullable=True),
    sa.Column('fetched_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('raw_html_object_id', sa.Integer(), nullable=True),
    sa.Column('parsed_fields', sa.JSON(), nullable=True),
    sa.Column('raw_values', sa.JSON(), nullable=True),
    sa.Column('quality_flags', sa.JSON(), nullable=True),
    sa.Column('source_time', sa.DateTime(timezone=True), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['crawl_task_id'], ['dh_crawl_task.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['raw_html_object_id'], ['storage_objects.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dh_crawl_record', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_crawl_record_crawl_task_id'), ['crawl_task_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_crawl_record_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_crawl_record_org_id'), ['org_id'], unique=False)

    op.create_table('dh_data_permission',
    sa.Column('dataset_id', sa.Integer(), nullable=True),
    sa.Column('pool_id', sa.Integer(), nullable=True),
    sa.Column('subject_type', sa.String(length=20), nullable=False),
    sa.Column('subject_id', sa.String(length=80), nullable=True),
    sa.Column('subject_name', sa.String(length=200), nullable=True),
    sa.Column('access_level', sa.String(length=20), nullable=False),
    sa.Column('reason', sa.String(length=300), nullable=True),
    sa.Column('granted_by', sa.Integer(), nullable=True),
    sa.Column('expire_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['dataset_id'], ['dh_dataset.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['pool_id'], ['dh_data_pool.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dh_data_permission', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_data_permission_dataset_id'), ['dataset_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_permission_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_permission_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_permission_pool_id'), ['pool_id'], unique=False)

    op.create_table('dh_data_quality_report',
    sa.Column('scope_type', sa.String(length=20), nullable=False),
    sa.Column('scope_id', sa.Integer(), nullable=False),
    sa.Column('dataset_id', sa.Integer(), nullable=True),
    sa.Column('overall_score', sa.Float(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('dimensions', sa.JSON(), nullable=True),
    sa.Column('metrics', sa.JSON(), nullable=True),
    sa.Column('issues', sa.JSON(), nullable=True),
    sa.Column('rule_version', sa.String(length=20), nullable=False),
    sa.Column('checked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['dataset_id'], ['dh_dataset.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dh_data_quality_report', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_data_quality_report_dataset_id'), ['dataset_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_quality_report_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_quality_report_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_quality_report_scope_id'), ['scope_id'], unique=False)

    op.create_table('dh_dataset_version',
    sa.Column('dataset_id', sa.Integer(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('schema_version', sa.String(length=20), nullable=True),
    sa.Column('storage_object_id', sa.Integer(), nullable=True),
    sa.Column('import_task_id', sa.Integer(), nullable=True),
    sa.Column('row_count', sa.Integer(), nullable=False),
    sa.Column('change_summary', sa.JSON(), nullable=True),
    sa.Column('is_test_data', sa.Boolean(), nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['dataset_id'], ['dh_dataset.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['storage_object_id'], ['storage_objects.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('dataset_id', 'version', name='uq_dh_dataset_version')
    )
    with op.batch_alter_table('dh_dataset_version', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_dataset_version_dataset_id'), ['dataset_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_dataset_version_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_dataset_version_org_id'), ['org_id'], unique=False)

    op.create_table('dh_import_task',
    sa.Column('batch_no', sa.String(length=60), nullable=False),
    sa.Column('dataset_id', sa.Integer(), nullable=True),
    sa.Column('data_source_id', sa.Integer(), nullable=True),
    sa.Column('pool_id', sa.Integer(), nullable=True),
    sa.Column('import_type', sa.String(length=20), nullable=False),
    sa.Column('file_name', sa.String(length=300), nullable=True),
    sa.Column('file_ext', sa.String(length=20), nullable=True),
    sa.Column('file_size', sa.Integer(), nullable=True),
    sa.Column('file_md5', sa.String(length=64), nullable=True),
    sa.Column('storage_object_id', sa.Integer(), nullable=True),
    sa.Column('encoding', sa.String(length=30), nullable=True),
    sa.Column('sheet_name', sa.String(length=120), nullable=True),
    sa.Column('status', sa.String(length=24), nullable=False),
    sa.Column('total_rows', sa.Integer(), nullable=False),
    sa.Column('success_rows', sa.Integer(), nullable=False),
    sa.Column('failed_rows', sa.Integer(), nullable=False),
    sa.Column('duplicate_rows', sa.Integer(), nullable=False),
    sa.Column('mapping_version', sa.String(length=20), nullable=False),
    sa.Column('idempotency_key', sa.String(length=120), nullable=True),
    sa.Column('detected_headers', sa.JSON(), nullable=True),
    sa.Column('parse_meta', sa.JSON(), nullable=True),
    sa.Column('report', sa.JSON(), nullable=True),
    sa.Column('error_summary', sa.JSON(), nullable=True),
    sa.Column('duplicate_of_task_id', sa.Integer(), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['data_source_id'], ['dh_data_source.id'], ),
    sa.ForeignKeyConstraint(['dataset_id'], ['dh_dataset.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['pool_id'], ['dh_data_pool.id'], ),
    sa.ForeignKeyConstraint(['storage_object_id'], ['storage_objects.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dh_import_task', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_import_task_batch_no'), ['batch_no'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_import_task_dataset_id'), ['dataset_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_import_task_file_md5'), ['file_md5'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_import_task_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_import_task_idempotency_key'), ['idempotency_key'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_import_task_org_id'), ['org_id'], unique=False)

    op.create_table('dh_sync_task',
    sa.Column('connector_id', sa.Integer(), nullable=False),
    sa.Column('sync_type', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('pulled_rows', sa.Integer(), nullable=False),
    sa.Column('created_rows', sa.Integer(), nullable=False),
    sa.Column('updated_rows', sa.Integer(), nullable=False),
    sa.Column('skipped_rows', sa.Integer(), nullable=False),
    sa.Column('cursor_from', sa.String(length=200), nullable=True),
    sa.Column('cursor_to', sa.String(length=200), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('log', sa.JSON(), nullable=True),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('blocked_reason', sa.Text(), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['connector_id'], ['dh_data_connector.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dh_sync_task', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_sync_task_connector_id'), ['connector_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_sync_task_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_sync_task_org_id'), ['org_id'], unique=False)

    op.create_table('dh_import_error',
    sa.Column('import_task_id', sa.Integer(), nullable=False),
    sa.Column('row_no', sa.Integer(), nullable=False),
    sa.Column('column_name', sa.String(length=120), nullable=True),
    sa.Column('error_code', sa.String(length=60), nullable=False),
    sa.Column('error_message', sa.Text(), nullable=True),
    sa.Column('severity', sa.String(length=20), nullable=False),
    sa.Column('raw_row', sa.JSON(), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['import_task_id'], ['dh_import_task.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dh_import_error', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_import_error_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_import_error_import_task_id'), ['import_task_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_import_error_org_id'), ['org_id'], unique=False)

    op.create_table('dh_import_mapping',
    sa.Column('import_task_id', sa.Integer(), nullable=True),
    sa.Column('dataset_id', sa.Integer(), nullable=True),
    sa.Column('source_field', sa.String(length=200), nullable=False),
    sa.Column('target_field', sa.String(length=120), nullable=True),
    sa.Column('transform', sa.String(length=60), nullable=True),
    sa.Column('required', sa.Boolean(), nullable=False),
    sa.Column('sample_value', sa.String(length=300), nullable=True),
    sa.Column('mapping_version', sa.String(length=20), nullable=False),
    sa.Column('is_template', sa.Boolean(), nullable=False),
    sa.Column('target_type', sa.String(length=20), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['dataset_id'], ['dh_dataset.id'], ),
    sa.ForeignKeyConstraint(['import_task_id'], ['dh_import_task.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dh_import_mapping', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_import_mapping_dataset_id'), ['dataset_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_import_mapping_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_import_mapping_import_task_id'), ['import_task_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_import_mapping_org_id'), ['org_id'], unique=False)

    op.create_table('dh_raw_data_asset',
    sa.Column('asset_type', sa.String(length=24), nullable=False),
    sa.Column('pool_id', sa.Integer(), nullable=True),
    sa.Column('source_id', sa.Integer(), nullable=True),
    sa.Column('dataset_id', sa.Integer(), nullable=True),
    sa.Column('import_task_id', sa.Integer(), nullable=True),
    sa.Column('connector_id', sa.Integer(), nullable=True),
    sa.Column('crawl_task_id', sa.Integer(), nullable=True),
    sa.Column('storage_object_id', sa.Integer(), nullable=True),
    sa.Column('file_name', sa.String(length=300), nullable=True),
    sa.Column('md5', sa.String(length=64), nullable=True),
    sa.Column('size_bytes', sa.Integer(), nullable=True),
    sa.Column('captured_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('source_url', sa.String(length=500), nullable=True),
    sa.Column('payload_meta', sa.JSON(), nullable=True),
    sa.Column('row_count', sa.Integer(), nullable=True),
    sa.Column('is_test_data', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['connector_id'], ['dh_data_connector.id'], ),
    sa.ForeignKeyConstraint(['crawl_task_id'], ['dh_crawl_task.id'], ),
    sa.ForeignKeyConstraint(['dataset_id'], ['dh_dataset.id'], ),
    sa.ForeignKeyConstraint(['import_task_id'], ['dh_import_task.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['pool_id'], ['dh_data_pool.id'], ),
    sa.ForeignKeyConstraint(['source_id'], ['dh_data_source.id'], ),
    sa.ForeignKeyConstraint(['storage_object_id'], ['storage_objects.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dh_raw_data_asset', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_raw_data_asset_dataset_id'), ['dataset_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_raw_data_asset_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_raw_data_asset_import_task_id'), ['import_task_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_raw_data_asset_md5'), ['md5'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_raw_data_asset_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_raw_data_asset_pool_id'), ['pool_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_raw_data_asset_source_id'), ['source_id'], unique=False)

    op.create_table('dh_data_lineage',
    sa.Column('entity_type', sa.String(length=30), nullable=False),
    sa.Column('entity_id', sa.Integer(), nullable=False),
    sa.Column('dataset_id', sa.Integer(), nullable=True),
    sa.Column('dataset_version', sa.Integer(), nullable=True),
    sa.Column('source_id', sa.Integer(), nullable=True),
    sa.Column('import_task_id', sa.Integer(), nullable=True),
    sa.Column('raw_asset_id', sa.Integer(), nullable=True),
    sa.Column('mapping_version', sa.String(length=20), nullable=True),
    sa.Column('cleaning_task', sa.String(length=80), nullable=True),
    sa.Column('quality_report_id', sa.Integer(), nullable=True),
    sa.Column('pool_code', sa.String(length=40), nullable=True),
    sa.Column('region_code', sa.String(length=20), nullable=True),
    sa.Column('country_code', sa.String(length=10), nullable=True),
    sa.Column('platform_code', sa.String(length=40), nullable=True),
    sa.Column('access_method', sa.String(length=30), nullable=True),
    sa.Column('collected_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('chain', sa.JSON(), nullable=True),
    sa.Column('consumed_by', sa.JSON(), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['dataset_id'], ['dh_dataset.id'], ),
    sa.ForeignKeyConstraint(['import_task_id'], ['dh_import_task.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['raw_asset_id'], ['dh_raw_data_asset.id'], ),
    sa.ForeignKeyConstraint(['source_id'], ['dh_data_source.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dh_data_lineage', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_data_lineage_dataset_id'), ['dataset_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_lineage_entity_id'), ['entity_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_lineage_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_lineage_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_data_lineage_source_id'), ['source_id'], unique=False)

    op.create_table('dh_std_record',
    sa.Column('dataset_id', sa.Integer(), nullable=True),
    sa.Column('import_task_id', sa.Integer(), nullable=True),
    sa.Column('raw_asset_id', sa.Integer(), nullable=True),
    sa.Column('row_no', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('error_reason', sa.Text(), nullable=True),
    sa.Column('std_fields', sa.JSON(), nullable=True),
    sa.Column('dedupe_key', sa.String(length=200), nullable=True),
    sa.Column('dedupe_of_id', sa.Integer(), nullable=True),
    sa.Column('pool_id', sa.Integer(), nullable=True),
    sa.Column('country_code', sa.String(length=10), nullable=True),
    sa.Column('platform_code', sa.String(length=40), nullable=True),
    sa.Column('access_method', sa.String(length=30), nullable=True),
    sa.Column('quality_flags', sa.JSON(), nullable=True),
    sa.Column('lineage_id', sa.Integer(), nullable=True),
    sa.Column('unified_product_id', sa.Integer(), nullable=True),
    sa.Column('is_test_data', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['dataset_id'], ['dh_dataset.id'], ),
    sa.ForeignKeyConstraint(['import_task_id'], ['dh_import_task.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['pool_id'], ['dh_data_pool.id'], ),
    sa.ForeignKeyConstraint(['raw_asset_id'], ['dh_raw_data_asset.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dh_std_record', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_std_record_dataset_id'), ['dataset_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_std_record_dedupe_key'), ['dedupe_key'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_std_record_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_std_record_import_task_id'), ['import_task_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_std_record_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_std_record_pool_id'), ['pool_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_std_record_raw_asset_id'), ['raw_asset_id'], unique=False)

    op.create_table('dh_unified_product',
    sa.Column('unified_code', sa.String(length=80), nullable=False),
    sa.Column('global_product_id', sa.Integer(), nullable=True),
    sa.Column('source_id', sa.Integer(), nullable=True),
    sa.Column('dataset_id', sa.Integer(), nullable=True),
    sa.Column('std_record_id', sa.Integer(), nullable=True),
    sa.Column('pool_id', sa.Integer(), nullable=True),
    sa.Column('region_code', sa.String(length=20), nullable=True),
    sa.Column('country_code', sa.String(length=10), nullable=True),
    sa.Column('platform_code', sa.String(length=40), nullable=True),
    sa.Column('access_method', sa.String(length=30), nullable=True),
    sa.Column('record_type', sa.String(length=20), nullable=False),
    sa.Column('title', sa.String(length=600), nullable=True),
    sa.Column('brand', sa.String(length=200), nullable=True),
    sa.Column('category', sa.String(length=120), nullable=True),
    sa.Column('model', sa.String(length=120), nullable=True),
    sa.Column('spec', sa.String(length=300), nullable=True),
    sa.Column('bundle_pieces', sa.Integer(), nullable=True),
    sa.Column('gtin', sa.String(length=40), nullable=True),
    sa.Column('external_id', sa.String(length=80), nullable=True),
    sa.Column('sku_code', sa.String(length=80), nullable=True),
    sa.Column('price', sa.Numeric(precision=18, scale=4), nullable=True),
    sa.Column('currency', sa.String(length=10), nullable=True),
    sa.Column('price_cny', sa.Numeric(precision=18, scale=4), nullable=True),
    sa.Column('fx_rate', sa.Numeric(precision=18, scale=8), nullable=True),
    sa.Column('supplier_name', sa.String(length=200), nullable=True),
    sa.Column('moq', sa.Integer(), nullable=True),
    sa.Column('url', sa.String(length=500), nullable=True),
    sa.Column('image_url', sa.String(length=500), nullable=True),
    sa.Column('observed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('data_quality_score', sa.Float(), nullable=True),
    sa.Column('quality_status', sa.String(length=20), nullable=False),
    sa.Column('has_missing_fields', sa.Boolean(), nullable=False),
    sa.Column('is_zero_value', sa.JSON(), nullable=True),
    sa.Column('lineage_id', sa.Integer(), nullable=True),
    sa.Column('is_test_data', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['dataset_id'], ['dh_dataset.id'], ),
    sa.ForeignKeyConstraint(['global_product_id'], ['dh_product_identity.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['pool_id'], ['dh_data_pool.id'], ),
    sa.ForeignKeyConstraint(['source_id'], ['dh_data_source.id'], ),
    sa.ForeignKeyConstraint(['std_record_id'], ['dh_std_record.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dh_unified_product', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dh_unified_product_country_code'), ['country_code'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_unified_product_external_id'), ['external_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_unified_product_global_product_id'), ['global_product_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_unified_product_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_unified_product_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_unified_product_platform_code'), ['platform_code'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_unified_product_pool_id'), ['pool_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_unified_product_source_id'), ['source_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_unified_product_unified_code'), ['unified_code'], unique=False)

    op.create_table('dh_product_source_mapping',
    sa.Column('global_product_id', sa.String(length=60), nullable=False),
    sa.Column('identity_id', sa.Integer(), nullable=True),
    sa.Column('unified_product_id', sa.Integer(), nullable=True),
    sa.Column('source_id', sa.Integer(), nullable=True),
    sa.Column('pool_id', sa.Integer(), nullable=True),
    sa.Column('country_code', sa.String(length=10), nullable=True),
    sa.Column('platform_code', sa.String(length=40), nullable=True),
    sa.Column('external_id', sa.String(length=80), nullable=True),
    sa.Column('external_sku', sa.String(length=80), nullable=True),
    sa.Column('match_method', sa.String(length=30), nullable=False),
    sa.Column('match_status', sa.String(length=24), nullable=False),
    sa.Column('confidence', sa.Float(), nullable=True),
    sa.Column('evidence', sa.JSON(), nullable=True),
    sa.Column('confirmed_by', sa.Integer(), nullable=True),
    sa.Column('confirmed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['identity_id'], ['dh_product_identity.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['pool_id'], ['dh_data_pool.id'], ),
    sa.ForeignKeyConstraint(['source_id'], ['dh_data_source.id'], ),
    sa.ForeignKeyConstraint(['unified_product_id'], ['dh_unified_product.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dh_product_source_mapping', schema=None) as batch_op:
        batch_op.create_index('ix_dh_mapping_gid_status', ['global_product_id', 'match_status'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_product_source_mapping_external_id'), ['external_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_product_source_mapping_global_product_id'), ['global_product_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_product_source_mapping_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_product_source_mapping_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dh_product_source_mapping_unified_product_id'), ['unified_product_id'], unique=False)



def downgrade() -> None:
    # 按依赖反序删表（先删子表，避免外键约束报错）
    op.drop_table('dh_product_source_mapping')
    op.drop_table('dh_unified_product')
    op.drop_table('dh_std_record')
    op.drop_table('dh_data_lineage')
    op.drop_table('dh_raw_data_asset')
    op.drop_table('dh_import_mapping')
    op.drop_table('dh_import_error')
    op.drop_table('dh_sync_task')
    op.drop_table('dh_import_task')
    op.drop_table('dh_dataset_version')
    op.drop_table('dh_data_quality_report')
    op.drop_table('dh_data_permission')
    op.drop_table('dh_crawl_record')
    op.drop_table('dh_dataset')
    op.drop_table('dh_data_connector')
    op.drop_table('dh_crawl_task')
    op.drop_table('dh_data_source')
    op.drop_table('dh_data_country')
    op.drop_table('dh_region')
    op.drop_table('dh_product_identity')
    op.drop_table('dh_pg_trend_signal')
    op.drop_table('dh_pg_sales_observation')
    op.drop_table('dh_pg_review_insight')
    op.drop_table('dh_pg_rd_opportunity')
    op.drop_table('dh_pg_product_analysis')
    op.drop_table('dh_pg_price_history')
    op.drop_table('dh_pg_market_snapshot')
    op.drop_table('dh_data_pool')
    op.drop_table('dh_data_platform')
