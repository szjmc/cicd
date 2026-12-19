"""
初始库结构

Revision ID: 79970dda66c7
Revises:
Create Date: 2026-11-17 12:26:18.625941
"""
from alembic import op
import sqlalchemy as sa


revision = '79970dda66c7'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ### 以下由 Alembic 自动生成，请按需调整 ###
    op.create_table('organizations',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('code', sa.String(length=100), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('organizations', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_organizations_code'), ['code'], unique=True)

    op.create_table('permissions',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('code', sa.String(length=200), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('resource', sa.String(length=100), nullable=True),
    sa.Column('action', sa.String(length=50), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('permissions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_permissions_code'), ['code'], unique=True)

    op.create_table('async_tasks',
    sa.Column('task_type', sa.String(length=100), nullable=False),
    sa.Column('name', sa.String(length=500), nullable=True),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('progress', sa.Integer(), nullable=False),
    sa.Column('payload', sa.JSON(), nullable=True),
    sa.Column('result', sa.JSON(), nullable=True),
    sa.Column('error_message', sa.Text(), nullable=True),
    sa.Column('retry_count', sa.Integer(), nullable=False),
    sa.Column('max_retries', sa.Integer(), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('async_tasks', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_async_tasks_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_async_tasks_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_async_tasks_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_async_tasks_task_type'), ['task_type'], unique=False)

    op.create_table('audit_logs',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=True),
    sa.Column('user_id', sa.Integer(), nullable=True),
    sa.Column('action', sa.String(length=100), nullable=False),
    sa.Column('resource', sa.String(length=200), nullable=True),
    sa.Column('resource_id', sa.String(length=100), nullable=True),
    sa.Column('detail', sa.String(length=2000), nullable=True),
    sa.Column('ip_address', sa.String(length=50), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('audit_logs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_audit_logs_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_audit_logs_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_audit_logs_user_id'), ['user_id'], unique=False)

    op.create_table('bi_conversations',
    sa.Column('title', sa.String(length=500), nullable=True),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('bi_conversations', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_bi_conversations_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_bi_conversations_org_id'), ['org_id'], unique=False)

    op.create_table('bi_metric_definitions',
    sa.Column('metric_code', sa.String(length=100), nullable=False),
    sa.Column('metric_name', sa.String(length=300), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('formula', sa.Text(), nullable=True),
    sa.Column('unit', sa.String(length=50), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('bi_metric_definitions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_bi_metric_definitions_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_bi_metric_definitions_org_id'), ['org_id'], unique=False)

    op.create_table('bi_query_logs',
    sa.Column('question', sa.Text(), nullable=False),
    sa.Column('intent', sa.String(length=100), nullable=True),
    sa.Column('sql_text', sa.Text(), nullable=True),
    sa.Column('row_count', sa.Integer(), nullable=True),
    sa.Column('latency_ms', sa.Integer(), nullable=True),
    sa.Column('success', sa.Boolean(), nullable=False),
    sa.Column('error_message', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('bi_query_logs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_bi_query_logs_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_bi_query_logs_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_bi_query_logs_org_id'), ['org_id'], unique=False)

    op.create_table('content_workflows',
    sa.Column('name', sa.String(length=300), nullable=False),
    sa.Column('workflow_type', sa.String(length=50), nullable=False),
    sa.Column('comfyui_workflow_id', sa.String(length=200), nullable=True),
    sa.Column('config', sa.JSON(), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('content_workflows', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_content_workflows_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_content_workflows_org_id'), ['org_id'], unique=False)

    op.create_table('dashboards',
    sa.Column('name', sa.String(length=300), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('layout', sa.JSON(), nullable=True),
    sa.Column('published_layout', sa.JSON(), nullable=True),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dashboards', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dashboards_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dashboards_org_id'), ['org_id'], unique=False)

    op.create_table('external_connections',
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('connector_type', sa.String(length=100), nullable=False),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('config', sa.JSON(), nullable=True),
    sa.Column('last_sync_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('external_connections', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_external_connections_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_external_connections_org_id'), ['org_id'], unique=False)

    op.create_table('file_records',
    sa.Column('filename', sa.String(length=500), nullable=False),
    sa.Column('file_path', sa.String(length=1000), nullable=False),
    sa.Column('mime_type', sa.String(length=200), nullable=True),
    sa.Column('file_size', sa.Integer(), nullable=True),
    sa.Column('category', sa.String(length=100), nullable=False),
    sa.Column('is_public', sa.Boolean(), nullable=False),
    sa.Column('checksum', sa.String(length=200), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('file_records', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_file_records_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_file_records_org_id'), ['org_id'], unique=False)

    op.create_table('forecast_model_definitions',
    sa.Column('code', sa.String(length=100), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('model_type', sa.String(length=50), nullable=False),
    sa.Column('version', sa.String(length=50), nullable=False),
    sa.Column('is_enabled', sa.Boolean(), nullable=False),
    sa.Column('config', sa.JSON(), nullable=True),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('forecast_model_definitions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_forecast_model_definitions_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_forecast_model_definitions_org_id'), ['org_id'], unique=False)

    op.create_table('login_logs',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=True),
    sa.Column('user_id', sa.Integer(), nullable=True),
    sa.Column('username', sa.String(length=100), nullable=True),
    sa.Column('success', sa.Boolean(), nullable=False),
    sa.Column('ip_address', sa.String(length=50), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('login_logs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_login_logs_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_login_logs_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_login_logs_user_id'), ['user_id'], unique=False)

    op.create_table('platforms',
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('code', sa.String(length=50), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('org_id', 'code', name='uq_platform_org_code')
    )
    with op.batch_alter_table('platforms', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_platforms_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_platforms_org_id'), ['org_id'], unique=False)

    op.create_table('product_research_profiles',
    sa.Column('name', sa.String(length=500), nullable=False),
    sa.Column('category', sa.String(length=200), nullable=True),
    sa.Column('target_platform', sa.String(length=100), nullable=True),
    sa.Column('target_market', sa.String(length=100), nullable=True),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('data_source', sa.String(length=50), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('product_research_profiles', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_product_research_profiles_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_research_profiles_org_id'), ['org_id'], unique=False)

    op.create_table('products',
    sa.Column('name', sa.String(length=500), nullable=False),
    sa.Column('brand', sa.String(length=200), nullable=True),
    sa.Column('category', sa.String(length=200), nullable=True),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('data_source', sa.String(length=50), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('products', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_products_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_products_org_id'), ['org_id'], unique=False)

    op.create_table('roles',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=True),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('code', sa.String(length=100), nullable=False),
    sa.Column('description', sa.String(length=500), nullable=True),
    sa.Column('is_system', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('roles', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_roles_code'), ['code'], unique=False)
        batch_op.create_index(batch_op.f('ix_roles_org_id'), ['org_id'], unique=False)

    op.create_table('users',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('username', sa.String(length=100), nullable=False),
    sa.Column('email', sa.String(length=200), nullable=True),
    sa.Column('password_hash', sa.String(length=500), nullable=False),
    sa.Column('display_name', sa.String(length=200), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('last_login_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('org_id', 'username', name='uq_users_org_username')
    )
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_users_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_users_username'), ['username'], unique=False)

    op.create_table('bi_conversation_turns',
    sa.Column('conversation_id', sa.Integer(), nullable=False),
    sa.Column('role', sa.String(length=20), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('intent', sa.String(length=100), nullable=True),
    sa.Column('query_plan', sa.JSON(), nullable=True),
    sa.Column('result_summary', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['conversation_id'], ['bi_conversations.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('bi_conversation_turns', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_bi_conversation_turns_conversation_id'), ['conversation_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_bi_conversation_turns_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_bi_conversation_turns_org_id'), ['org_id'], unique=False)

    op.create_table('customer_knowledge_documents',
    sa.Column('title', sa.String(length=500), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('doc_type', sa.String(length=50), nullable=False),
    sa.Column('product_id', sa.Integer(), nullable=True),
    sa.Column('embedding', sa.Text(), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['product_id'], ['products.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('customer_knowledge_documents', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_customer_knowledge_documents_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_customer_knowledge_documents_org_id'), ['org_id'], unique=False)

    op.create_table('dashboard_cards',
    sa.Column('dashboard_id', sa.Integer(), nullable=False),
    sa.Column('card_type', sa.String(length=100), nullable=False),
    sa.Column('title', sa.String(length=300), nullable=False),
    sa.Column('config', sa.JSON(), nullable=True),
    sa.Column('position_x', sa.Integer(), nullable=False),
    sa.Column('position_y', sa.Integer(), nullable=False),
    sa.Column('width', sa.Integer(), nullable=False),
    sa.Column('height', sa.Integer(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['dashboard_id'], ['dashboards.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dashboard_cards', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dashboard_cards_dashboard_id'), ['dashboard_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dashboard_cards_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dashboard_cards_org_id'), ['org_id'], unique=False)

    op.create_table('dashboard_versions',
    sa.Column('dashboard_id', sa.Integer(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('layout_snapshot', sa.JSON(), nullable=True),
    sa.Column('published_by', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['dashboard_id'], ['dashboards.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('dashboard_versions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dashboard_versions_dashboard_id'), ['dashboard_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dashboard_versions_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_dashboard_versions_org_id'), ['org_id'], unique=False)

    op.create_table('external_sync_logs',
    sa.Column('connection_id', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('records_fetched', sa.Integer(), nullable=False),
    sa.Column('message', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['connection_id'], ['external_connections.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('external_sync_logs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_external_sync_logs_connection_id'), ['connection_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_external_sync_logs_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_external_sync_logs_org_id'), ['org_id'], unique=False)

    op.create_table('forecast_runs',
    sa.Column('model_id', sa.Integer(), nullable=False),
    sa.Column('horizon_days', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('input_start', sa.DateTime(timezone=True), nullable=True),
    sa.Column('input_end', sa.DateTime(timezone=True), nullable=True),
    sa.Column('task_id', sa.Integer(), nullable=True),
    sa.Column('error_message', sa.Text(), nullable=True),
    sa.Column('metrics', sa.JSON(), nullable=True),
    sa.Column('model_version', sa.String(length=50), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['model_id'], ['forecast_model_definitions.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('forecast_runs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_forecast_runs_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_forecast_runs_model_id'), ['model_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_forecast_runs_org_id'), ['org_id'], unique=False)

    op.create_table('product_research_sources',
    sa.Column('profile_id', sa.Integer(), nullable=False),
    sa.Column('source_type', sa.String(length=50), nullable=False),
    sa.Column('source_name', sa.String(length=300), nullable=False),
    sa.Column('reference', sa.String(length=500), nullable=True),
    sa.Column('fetched_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('confidence', sa.Float(), nullable=True),
    sa.Column('payload', sa.JSON(), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['profile_id'], ['product_research_profiles.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('product_research_sources', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_product_research_sources_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_research_sources_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_research_sources_profile_id'), ['profile_id'], unique=False)

    op.create_table('product_reviews',
    sa.Column('profile_id', sa.Integer(), nullable=False),
    sa.Column('reviewer_id', sa.Integer(), nullable=True),
    sa.Column('decision', sa.String(length=50), nullable=False),
    sa.Column('comment', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['profile_id'], ['product_research_profiles.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('product_reviews', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_product_reviews_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_reviews_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_reviews_profile_id'), ['profile_id'], unique=False)

    op.create_table('product_selection_results',
    sa.Column('profile_id', sa.Integer(), nullable=False),
    sa.Column('total_score', sa.Float(), nullable=False),
    sa.Column('score_breakdown', sa.JSON(), nullable=True),
    sa.Column('competition_score', sa.Float(), nullable=True),
    sa.Column('profit_score', sa.Float(), nullable=True),
    sa.Column('trend_score', sa.Float(), nullable=True),
    sa.Column('estimated_cost', sa.Float(), nullable=True),
    sa.Column('estimated_profit', sa.Float(), nullable=True),
    sa.Column('currency', sa.String(length=10), nullable=False),
    sa.Column('recommendation', sa.String(length=50), nullable=True),
    sa.Column('has_unknown_cost', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['profile_id'], ['product_research_profiles.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('product_selection_results', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_product_selection_results_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_selection_results_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_selection_results_profile_id'), ['profile_id'], unique=False)

    op.create_table('product_skus',
    sa.Column('product_id', sa.Integer(), nullable=False),
    sa.Column('sku_code', sa.String(length=200), nullable=False),
    sa.Column('title', sa.String(length=500), nullable=True),
    sa.Column('cost_price', sa.Float(), nullable=True),
    sa.Column('sale_price', sa.Float(), nullable=True),
    sa.Column('currency', sa.String(length=10), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['product_id'], ['products.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('org_id', 'sku_code', name='uq_sku_org_code')
    )
    with op.batch_alter_table('product_skus', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_product_skus_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_skus_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_skus_product_id'), ['product_id'], unique=False)

    op.create_table('product_test_decisions',
    sa.Column('profile_id', sa.Integer(), nullable=False),
    sa.Column('decision', sa.String(length=50), nullable=False),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('decided_by', sa.Integer(), nullable=True),
    sa.Column('decided_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['profile_id'], ['product_research_profiles.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('product_test_decisions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_product_test_decisions_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_test_decisions_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_test_decisions_profile_id'), ['profile_id'], unique=False)

    op.create_table('product_weekly_facts',
    sa.Column('profile_id', sa.Integer(), nullable=False),
    sa.Column('week_start', sa.DateTime(timezone=True), nullable=False),
    sa.Column('net_sales_qty', sa.Integer(), nullable=False),
    sa.Column('net_revenue', sa.Float(), nullable=False),
    sa.Column('gross_profit', sa.Float(), nullable=True),
    sa.Column('competition_index', sa.Float(), nullable=True),
    sa.Column('trend_score', sa.Float(), nullable=True),
    sa.Column('currency', sa.String(length=10), nullable=False),
    sa.Column('data_source', sa.String(length=50), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['profile_id'], ['product_research_profiles.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('product_weekly_facts', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_product_weekly_facts_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_weekly_facts_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_weekly_facts_profile_id'), ['profile_id'], unique=False)

    op.create_table('role_permissions',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('role_id', sa.Integer(), nullable=False),
    sa.Column('permission_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['permission_id'], ['permissions.id'], ),
    sa.ForeignKeyConstraint(['role_id'], ['roles.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('role_id', 'permission_id', name='uq_role_permission')
    )
    with op.batch_alter_table('role_permissions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_role_permissions_permission_id'), ['permission_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_role_permissions_role_id'), ['role_id'], unique=False)

    op.create_table('stores',
    sa.Column('platform_id', sa.Integer(), nullable=True),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('code', sa.String(length=100), nullable=False),
    sa.Column('region', sa.String(length=100), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['platform_id'], ['platforms.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('org_id', 'code', name='uq_store_org_code')
    )
    with op.batch_alter_table('stores', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_stores_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_stores_org_id'), ['org_id'], unique=False)

    op.create_table('task_logs',
    sa.Column('task_id', sa.Integer(), nullable=False),
    sa.Column('level', sa.String(length=20), nullable=False),
    sa.Column('message', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['task_id'], ['async_tasks.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('task_logs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_task_logs_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_task_logs_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_task_logs_task_id'), ['task_id'], unique=False)

    op.create_table('user_roles',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('role_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['role_id'], ['roles.id'], ),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'role_id', name='uq_user_role')
    )
    with op.batch_alter_table('user_roles', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_user_roles_role_id'), ['role_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_user_roles_user_id'), ['user_id'], unique=False)

    op.create_table('content_generation_tasks',
    sa.Column('product_id', sa.Integer(), nullable=True),
    sa.Column('sku_id', sa.Integer(), nullable=True),
    sa.Column('task_type', sa.String(length=50), nullable=False),
    sa.Column('platform_code', sa.String(length=50), nullable=True),
    sa.Column('language', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('input_params', sa.JSON(), nullable=True),
    sa.Column('model_name', sa.String(length=200), nullable=True),
    sa.Column('prompt_template', sa.Text(), nullable=True),
    sa.Column('workflow_id', sa.Integer(), nullable=True),
    sa.Column('async_task_id', sa.Integer(), nullable=True),
    sa.Column('error_message', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['product_id'], ['products.id'], ),
    sa.ForeignKeyConstraint(['sku_id'], ['product_skus.id'], ),
    sa.ForeignKeyConstraint(['workflow_id'], ['content_workflows.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('content_generation_tasks', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_content_generation_tasks_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_content_generation_tasks_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_content_generation_tasks_org_id'), ['org_id'], unique=False)

    op.create_table('customer_conversations',
    sa.Column('buyer_id', sa.String(length=200), nullable=True),
    sa.Column('buyer_name', sa.String(length=200), nullable=True),
    sa.Column('platform_id', sa.Integer(), nullable=True),
    sa.Column('store_id', sa.Integer(), nullable=True),
    sa.Column('channel', sa.String(length=50), nullable=False),
    sa.Column('language', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('subject', sa.String(length=500), nullable=True),
    sa.Column('last_message_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['platform_id'], ['platforms.id'], ),
    sa.ForeignKeyConstraint(['store_id'], ['stores.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('customer_conversations', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_customer_conversations_buyer_id'), ['buyer_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_customer_conversations_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_customer_conversations_last_message_at'), ['last_message_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_customer_conversations_org_id'), ['org_id'], unique=False)

    op.create_table('demand_profiles',
    sa.Column('sku_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=300), nullable=True),
    sa.Column('min_history_days', sa.Integer(), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['sku_id'], ['product_skus.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('demand_profiles', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_demand_profiles_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_demand_profiles_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_demand_profiles_sku_id'), ['sku_id'], unique=False)

    op.create_table('forecast_evaluations',
    sa.Column('run_id', sa.Integer(), nullable=False),
    sa.Column('sku_id', sa.Integer(), nullable=True),
    sa.Column('wape', sa.Float(), nullable=True),
    sa.Column('mae', sa.Float(), nullable=True),
    sa.Column('rmse', sa.Float(), nullable=True),
    sa.Column('mape', sa.Float(), nullable=True),
    sa.Column('bias', sa.Float(), nullable=True),
    sa.Column('holdout_start', sa.DateTime(timezone=True), nullable=True),
    sa.Column('holdout_end', sa.DateTime(timezone=True), nullable=True),
    sa.Column('sample_size', sa.Integer(), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['run_id'], ['forecast_runs.id'], ),
    sa.ForeignKeyConstraint(['sku_id'], ['product_skus.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('forecast_evaluations', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_forecast_evaluations_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_forecast_evaluations_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_forecast_evaluations_run_id'), ['run_id'], unique=False)

    op.create_table('forecast_results',
    sa.Column('run_id', sa.Integer(), nullable=False),
    sa.Column('sku_id', sa.Integer(), nullable=False),
    sa.Column('forecast_date', sa.DateTime(timezone=True), nullable=False),
    sa.Column('predicted_qty', sa.Float(), nullable=False),
    sa.Column('lower_bound', sa.Float(), nullable=True),
    sa.Column('upper_bound', sa.Float(), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['run_id'], ['forecast_runs.id'], ),
    sa.ForeignKeyConstraint(['sku_id'], ['product_skus.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('forecast_results', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_forecast_results_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_forecast_results_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_forecast_results_run_id'), ['run_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_forecast_results_sku_id'), ['sku_id'], unique=False)

    op.create_table('inventory_positions',
    sa.Column('sku_id', sa.Integer(), nullable=False),
    sa.Column('store_id', sa.Integer(), nullable=True),
    sa.Column('on_hand', sa.Integer(), nullable=False),
    sa.Column('in_transit', sa.Integer(), nullable=False),
    sa.Column('committed', sa.Integer(), nullable=False),
    sa.Column('safety_stock', sa.Integer(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['sku_id'], ['product_skus.id'], ),
    sa.ForeignKeyConstraint(['store_id'], ['stores.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('org_id', 'sku_id', 'store_id', name='uq_inventory_sku_store')
    )
    with op.batch_alter_table('inventory_positions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_inventory_positions_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_inventory_positions_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_inventory_positions_sku_id'), ['sku_id'], unique=False)

    op.create_table('inventory_transactions',
    sa.Column('sku_id', sa.Integer(), nullable=False),
    sa.Column('store_id', sa.Integer(), nullable=True),
    sa.Column('tx_type', sa.String(length=50), nullable=False),
    sa.Column('quantity', sa.Integer(), nullable=False),
    sa.Column('ref_no', sa.String(length=200), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['sku_id'], ['product_skus.id'], ),
    sa.ForeignKeyConstraint(['store_id'], ['stores.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('inventory_transactions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_inventory_transactions_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_inventory_transactions_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_inventory_transactions_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_inventory_transactions_sku_id'), ['sku_id'], unique=False)

    op.create_table('orders',
    sa.Column('order_no', sa.String(length=200), nullable=False),
    sa.Column('platform_id', sa.Integer(), nullable=True),
    sa.Column('store_id', sa.Integer(), nullable=True),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('total_amount', sa.Float(), nullable=False),
    sa.Column('currency', sa.String(length=10), nullable=False),
    sa.Column('ordered_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['platform_id'], ['platforms.id'], ),
    sa.ForeignKeyConstraint(['store_id'], ['stores.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('org_id', 'order_no', name='uq_order_org_no')
    )
    with op.batch_alter_table('orders', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_orders_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_orders_order_no'), ['order_no'], unique=False)
        batch_op.create_index(batch_op.f('ix_orders_ordered_at'), ['ordered_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_orders_org_id'), ['org_id'], unique=False)

    op.create_table('replenishment_cost_cards',
    sa.Column('sku_id', sa.Integer(), nullable=False),
    sa.Column('supplier_name', sa.String(length=300), nullable=True),
    sa.Column('unit_cost', sa.Float(), nullable=True),
    sa.Column('currency', sa.String(length=10), nullable=False),
    sa.Column('lead_time_days', sa.Integer(), nullable=False),
    sa.Column('moq', sa.Integer(), nullable=False),
    sa.Column('logistics_cost_per_unit', sa.Float(), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['sku_id'], ['product_skus.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('replenishment_cost_cards', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_replenishment_cost_cards_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_replenishment_cost_cards_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_replenishment_cost_cards_sku_id'), ['sku_id'], unique=False)

    op.create_table('replenishment_plans',
    sa.Column('plan_no', sa.String(length=100), nullable=False),
    sa.Column('plan_type', sa.String(length=50), nullable=False),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('sku_id', sa.Integer(), nullable=False),
    sa.Column('store_id', sa.Integer(), nullable=True),
    sa.Column('forecast_run_id', sa.Integer(), nullable=True),
    sa.Column('suggested_qty', sa.Integer(), nullable=False),
    sa.Column('suggested_amount', sa.Float(), nullable=False),
    sa.Column('currency', sa.String(length=10), nullable=False),
    sa.Column('calculation_snapshot', sa.JSON(), nullable=True),
    sa.Column('warnings', sa.JSON(), nullable=True),
    sa.Column('idempotency_key', sa.String(length=200), nullable=True),
    sa.Column('submitted_by', sa.Integer(), nullable=True),
    sa.Column('approved_by', sa.Integer(), nullable=True),
    sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('rejection_reason', sa.Text(), nullable=True),
    sa.Column('ai_note', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['forecast_run_id'], ['forecast_runs.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['sku_id'], ['product_skus.id'], ),
    sa.ForeignKeyConstraint(['store_id'], ['stores.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('replenishment_plans', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_replenishment_plans_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_replenishment_plans_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_replenishment_plans_idempotency_key'), ['idempotency_key'], unique=False)
        batch_op.create_index(batch_op.f('ix_replenishment_plans_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_replenishment_plans_plan_no'), ['plan_no'], unique=False)
        batch_op.create_index(batch_op.f('ix_replenishment_plans_sku_id'), ['sku_id'], unique=False)

    op.create_table('content_assets',
    sa.Column('task_id', sa.Integer(), nullable=True),
    sa.Column('asset_type', sa.String(length=50), nullable=False),
    sa.Column('file_path', sa.String(length=1000), nullable=False),
    sa.Column('file_url', sa.String(length=1000), nullable=True),
    sa.Column('mime_type', sa.String(length=200), nullable=True),
    sa.Column('file_size', sa.Integer(), nullable=True),
    sa.Column('checksum', sa.String(length=200), nullable=True),
    sa.Column('generation_params', sa.JSON(), nullable=True),
    sa.Column('is_real_file', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['task_id'], ['content_generation_tasks.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('content_assets', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_content_assets_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_content_assets_org_id'), ['org_id'], unique=False)

    op.create_table('content_generation_results',
    sa.Column('task_id', sa.Integer(), nullable=False),
    sa.Column('result_type', sa.String(length=50), nullable=False),
    sa.Column('content', sa.Text(), nullable=True),
    sa.Column('structured', sa.JSON(), nullable=True),
    sa.Column('model_name', sa.String(length=200), nullable=True),
    sa.Column('tokens_used', sa.Integer(), nullable=True),
    sa.Column('provider', sa.String(length=100), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['task_id'], ['content_generation_tasks.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('content_generation_results', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_content_generation_results_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_content_generation_results_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_content_generation_results_task_id'), ['task_id'], unique=False)

    op.create_table('content_reviews',
    sa.Column('task_id', sa.Integer(), nullable=False),
    sa.Column('review_type', sa.String(length=50), nullable=False),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('issues', sa.JSON(), nullable=True),
    sa.Column('reviewer_id', sa.Integer(), nullable=True),
    sa.Column('comment', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['task_id'], ['content_generation_tasks.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('content_reviews', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_content_reviews_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_content_reviews_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_content_reviews_task_id'), ['task_id'], unique=False)

    op.create_table('customer_messages',
    sa.Column('conversation_id', sa.Integer(), nullable=False),
    sa.Column('sender_type', sa.String(length=20), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('translated_content', sa.Text(), nullable=True),
    sa.Column('language', sa.String(length=20), nullable=True),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('is_ai_draft', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['conversation_id'], ['customer_conversations.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('customer_messages', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_customer_messages_conversation_id'), ['conversation_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_customer_messages_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_customer_messages_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_customer_messages_org_id'), ['org_id'], unique=False)

    op.create_table('customer_products',
    sa.Column('conversation_id', sa.Integer(), nullable=False),
    sa.Column('product_id', sa.Integer(), nullable=True),
    sa.Column('sku_id', sa.Integer(), nullable=True),
    sa.Column('order_id', sa.Integer(), nullable=True),
    sa.Column('relation_type', sa.String(length=50), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['conversation_id'], ['customer_conversations.id'], ),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['product_id'], ['products.id'], ),
    sa.ForeignKeyConstraint(['sku_id'], ['product_skus.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('customer_products', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_customer_products_conversation_id'), ['conversation_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_customer_products_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_customer_products_org_id'), ['org_id'], unique=False)

    op.create_table('customer_tickets',
    sa.Column('conversation_id', sa.Integer(), nullable=True),
    sa.Column('order_id', sa.Integer(), nullable=True),
    sa.Column('ticket_type', sa.String(length=50), nullable=False),
    sa.Column('title', sa.String(length=500), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('amount', sa.Float(), nullable=True),
    sa.Column('currency', sa.String(length=10), nullable=False),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('verified', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['conversation_id'], ['customer_conversations.id'], ),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('customer_tickets', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_customer_tickets_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_customer_tickets_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_customer_tickets_org_id'), ['org_id'], unique=False)

    op.create_table('order_items',
    sa.Column('order_id', sa.Integer(), nullable=False),
    sa.Column('sku_id', sa.Integer(), nullable=True),
    sa.Column('product_id', sa.Integer(), nullable=True),
    sa.Column('quantity', sa.Integer(), nullable=False),
    sa.Column('unit_price', sa.Float(), nullable=False),
    sa.Column('cost_price', sa.Float(), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['product_id'], ['products.id'], ),
    sa.ForeignKeyConstraint(['sku_id'], ['product_skus.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('order_items', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_order_items_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_order_items_order_id'), ['order_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_order_items_org_id'), ['org_id'], unique=False)

    op.create_table('purchase_orders',
    sa.Column('po_no', sa.String(length=100), nullable=False),
    sa.Column('plan_id', sa.Integer(), nullable=True),
    sa.Column('supplier_name', sa.String(length=300), nullable=True),
    sa.Column('sku_id', sa.Integer(), nullable=True),
    sa.Column('quantity', sa.Integer(), nullable=False),
    sa.Column('unit_cost', sa.Float(), nullable=True),
    sa.Column('total_amount', sa.Float(), nullable=True),
    sa.Column('currency', sa.String(length=10), nullable=False),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('evidence_url', sa.String(length=500), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['plan_id'], ['replenishment_plans.id'], ),
    sa.ForeignKeyConstraint(['sku_id'], ['product_skus.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('purchase_orders', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_purchase_orders_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_purchase_orders_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_purchase_orders_po_no'), ['po_no'], unique=False)

    op.create_table('replenishment_events',
    sa.Column('plan_id', sa.Integer(), nullable=False),
    sa.Column('event_type', sa.String(length=50), nullable=False),
    sa.Column('from_status', sa.String(length=50), nullable=True),
    sa.Column('to_status', sa.String(length=50), nullable=True),
    sa.Column('operator_id', sa.Integer(), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['plan_id'], ['replenishment_plans.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('replenishment_events', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_replenishment_events_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_replenishment_events_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_replenishment_events_plan_id'), ['plan_id'], unique=False)

    op.create_table('customer_approvals',
    sa.Column('ticket_id', sa.Integer(), nullable=False),
    sa.Column('approver_id', sa.Integer(), nullable=True),
    sa.Column('decision', sa.String(length=20), nullable=False),
    sa.Column('comment', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['ticket_id'], ['customer_tickets.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('customer_approvals', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_customer_approvals_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_customer_approvals_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_customer_approvals_ticket_id'), ['ticket_id'], unique=False)

    op.create_table('customer_ticket_events',
    sa.Column('ticket_id', sa.Integer(), nullable=False),
    sa.Column('event_type', sa.String(length=50), nullable=False),
    sa.Column('from_status', sa.String(length=50), nullable=True),
    sa.Column('to_status', sa.String(length=50), nullable=True),
    sa.Column('operator_id', sa.Integer(), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['ticket_id'], ['customer_tickets.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('customer_ticket_events', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_customer_ticket_events_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_customer_ticket_events_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_customer_ticket_events_ticket_id'), ['ticket_id'], unique=False)

    op.create_table('inbound_inspections',
    sa.Column('po_id', sa.Integer(), nullable=False),
    sa.Column('inspected_qty', sa.Integer(), nullable=False),
    sa.Column('passed_qty', sa.Integer(), nullable=False),
    sa.Column('failed_qty', sa.Integer(), nullable=False),
    sa.Column('result', sa.String(length=50), nullable=False),
    sa.Column('evidence_url', sa.String(length=500), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['po_id'], ['purchase_orders.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('inbound_inspections', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_inbound_inspections_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_inbound_inspections_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_inbound_inspections_po_id'), ['po_id'], unique=False)

    op.create_table('shipment_records',
    sa.Column('po_id', sa.Integer(), nullable=False),
    sa.Column('tracking_no', sa.String(length=200), nullable=True),
    sa.Column('carrier', sa.String(length=200), nullable=True),
    sa.Column('shipped_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('eta', sa.DateTime(timezone=True), nullable=True),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('evidence_url', sa.String(length=500), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['po_id'], ['purchase_orders.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('shipment_records', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_shipment_records_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_shipment_records_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_shipment_records_po_id'), ['po_id'], unique=False)

    # ### Alembic 自动生成结束 ###


def downgrade() -> None:
    # ### 以下由 Alembic 自动生成，请按需调整 ###
    with op.batch_alter_table('shipment_records', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_shipment_records_po_id'))
        batch_op.drop_index(batch_op.f('ix_shipment_records_org_id'))
        batch_op.drop_index(batch_op.f('ix_shipment_records_id'))

    op.drop_table('shipment_records')
    with op.batch_alter_table('inbound_inspections', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_inbound_inspections_po_id'))
        batch_op.drop_index(batch_op.f('ix_inbound_inspections_org_id'))
        batch_op.drop_index(batch_op.f('ix_inbound_inspections_id'))

    op.drop_table('inbound_inspections')
    with op.batch_alter_table('customer_ticket_events', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_customer_ticket_events_ticket_id'))
        batch_op.drop_index(batch_op.f('ix_customer_ticket_events_org_id'))
        batch_op.drop_index(batch_op.f('ix_customer_ticket_events_id'))

    op.drop_table('customer_ticket_events')
    with op.batch_alter_table('customer_approvals', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_customer_approvals_ticket_id'))
        batch_op.drop_index(batch_op.f('ix_customer_approvals_org_id'))
        batch_op.drop_index(batch_op.f('ix_customer_approvals_id'))

    op.drop_table('customer_approvals')
    with op.batch_alter_table('replenishment_events', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_replenishment_events_plan_id'))
        batch_op.drop_index(batch_op.f('ix_replenishment_events_org_id'))
        batch_op.drop_index(batch_op.f('ix_replenishment_events_id'))

    op.drop_table('replenishment_events')
    with op.batch_alter_table('purchase_orders', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_purchase_orders_po_no'))
        batch_op.drop_index(batch_op.f('ix_purchase_orders_org_id'))
        batch_op.drop_index(batch_op.f('ix_purchase_orders_id'))

    op.drop_table('purchase_orders')
    with op.batch_alter_table('order_items', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_order_items_org_id'))
        batch_op.drop_index(batch_op.f('ix_order_items_order_id'))
        batch_op.drop_index(batch_op.f('ix_order_items_id'))

    op.drop_table('order_items')
    with op.batch_alter_table('customer_tickets', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_customer_tickets_org_id'))
        batch_op.drop_index(batch_op.f('ix_customer_tickets_id'))
        batch_op.drop_index(batch_op.f('ix_customer_tickets_created_at'))

    op.drop_table('customer_tickets')
    with op.batch_alter_table('customer_products', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_customer_products_org_id'))
        batch_op.drop_index(batch_op.f('ix_customer_products_id'))
        batch_op.drop_index(batch_op.f('ix_customer_products_conversation_id'))

    op.drop_table('customer_products')
    with op.batch_alter_table('customer_messages', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_customer_messages_org_id'))
        batch_op.drop_index(batch_op.f('ix_customer_messages_id'))
        batch_op.drop_index(batch_op.f('ix_customer_messages_created_at'))
        batch_op.drop_index(batch_op.f('ix_customer_messages_conversation_id'))

    op.drop_table('customer_messages')
    with op.batch_alter_table('content_reviews', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_content_reviews_task_id'))
        batch_op.drop_index(batch_op.f('ix_content_reviews_org_id'))
        batch_op.drop_index(batch_op.f('ix_content_reviews_id'))

    op.drop_table('content_reviews')
    with op.batch_alter_table('content_generation_results', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_content_generation_results_task_id'))
        batch_op.drop_index(batch_op.f('ix_content_generation_results_org_id'))
        batch_op.drop_index(batch_op.f('ix_content_generation_results_id'))

    op.drop_table('content_generation_results')
    with op.batch_alter_table('content_assets', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_content_assets_org_id'))
        batch_op.drop_index(batch_op.f('ix_content_assets_id'))

    op.drop_table('content_assets')
    with op.batch_alter_table('replenishment_plans', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_replenishment_plans_sku_id'))
        batch_op.drop_index(batch_op.f('ix_replenishment_plans_plan_no'))
        batch_op.drop_index(batch_op.f('ix_replenishment_plans_org_id'))
        batch_op.drop_index(batch_op.f('ix_replenishment_plans_idempotency_key'))
        batch_op.drop_index(batch_op.f('ix_replenishment_plans_id'))
        batch_op.drop_index(batch_op.f('ix_replenishment_plans_created_at'))

    op.drop_table('replenishment_plans')
    with op.batch_alter_table('replenishment_cost_cards', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_replenishment_cost_cards_sku_id'))
        batch_op.drop_index(batch_op.f('ix_replenishment_cost_cards_org_id'))
        batch_op.drop_index(batch_op.f('ix_replenishment_cost_cards_id'))

    op.drop_table('replenishment_cost_cards')
    with op.batch_alter_table('orders', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_orders_org_id'))
        batch_op.drop_index(batch_op.f('ix_orders_ordered_at'))
        batch_op.drop_index(batch_op.f('ix_orders_order_no'))
        batch_op.drop_index(batch_op.f('ix_orders_id'))

    op.drop_table('orders')
    with op.batch_alter_table('inventory_transactions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_inventory_transactions_sku_id'))
        batch_op.drop_index(batch_op.f('ix_inventory_transactions_org_id'))
        batch_op.drop_index(batch_op.f('ix_inventory_transactions_id'))
        batch_op.drop_index(batch_op.f('ix_inventory_transactions_created_at'))

    op.drop_table('inventory_transactions')
    with op.batch_alter_table('inventory_positions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_inventory_positions_sku_id'))
        batch_op.drop_index(batch_op.f('ix_inventory_positions_org_id'))
        batch_op.drop_index(batch_op.f('ix_inventory_positions_id'))

    op.drop_table('inventory_positions')
    with op.batch_alter_table('forecast_results', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_forecast_results_sku_id'))
        batch_op.drop_index(batch_op.f('ix_forecast_results_run_id'))
        batch_op.drop_index(batch_op.f('ix_forecast_results_org_id'))
        batch_op.drop_index(batch_op.f('ix_forecast_results_id'))

    op.drop_table('forecast_results')
    with op.batch_alter_table('forecast_evaluations', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_forecast_evaluations_run_id'))
        batch_op.drop_index(batch_op.f('ix_forecast_evaluations_org_id'))
        batch_op.drop_index(batch_op.f('ix_forecast_evaluations_id'))

    op.drop_table('forecast_evaluations')
    with op.batch_alter_table('demand_profiles', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_demand_profiles_sku_id'))
        batch_op.drop_index(batch_op.f('ix_demand_profiles_org_id'))
        batch_op.drop_index(batch_op.f('ix_demand_profiles_id'))

    op.drop_table('demand_profiles')
    with op.batch_alter_table('customer_conversations', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_customer_conversations_org_id'))
        batch_op.drop_index(batch_op.f('ix_customer_conversations_last_message_at'))
        batch_op.drop_index(batch_op.f('ix_customer_conversations_id'))
        batch_op.drop_index(batch_op.f('ix_customer_conversations_buyer_id'))

    op.drop_table('customer_conversations')
    with op.batch_alter_table('content_generation_tasks', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_content_generation_tasks_org_id'))
        batch_op.drop_index(batch_op.f('ix_content_generation_tasks_id'))
        batch_op.drop_index(batch_op.f('ix_content_generation_tasks_created_at'))

    op.drop_table('content_generation_tasks')
    with op.batch_alter_table('user_roles', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_user_roles_user_id'))
        batch_op.drop_index(batch_op.f('ix_user_roles_role_id'))

    op.drop_table('user_roles')
    with op.batch_alter_table('task_logs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_task_logs_task_id'))
        batch_op.drop_index(batch_op.f('ix_task_logs_org_id'))
        batch_op.drop_index(batch_op.f('ix_task_logs_id'))

    op.drop_table('task_logs')
    with op.batch_alter_table('stores', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_stores_org_id'))
        batch_op.drop_index(batch_op.f('ix_stores_id'))

    op.drop_table('stores')
    with op.batch_alter_table('role_permissions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_role_permissions_role_id'))
        batch_op.drop_index(batch_op.f('ix_role_permissions_permission_id'))

    op.drop_table('role_permissions')
    with op.batch_alter_table('product_weekly_facts', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_product_weekly_facts_profile_id'))
        batch_op.drop_index(batch_op.f('ix_product_weekly_facts_org_id'))
        batch_op.drop_index(batch_op.f('ix_product_weekly_facts_id'))

    op.drop_table('product_weekly_facts')
    with op.batch_alter_table('product_test_decisions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_product_test_decisions_profile_id'))
        batch_op.drop_index(batch_op.f('ix_product_test_decisions_org_id'))
        batch_op.drop_index(batch_op.f('ix_product_test_decisions_id'))

    op.drop_table('product_test_decisions')
    with op.batch_alter_table('product_skus', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_product_skus_product_id'))
        batch_op.drop_index(batch_op.f('ix_product_skus_org_id'))
        batch_op.drop_index(batch_op.f('ix_product_skus_id'))

    op.drop_table('product_skus')
    with op.batch_alter_table('product_selection_results', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_product_selection_results_profile_id'))
        batch_op.drop_index(batch_op.f('ix_product_selection_results_org_id'))
        batch_op.drop_index(batch_op.f('ix_product_selection_results_id'))

    op.drop_table('product_selection_results')
    with op.batch_alter_table('product_reviews', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_product_reviews_profile_id'))
        batch_op.drop_index(batch_op.f('ix_product_reviews_org_id'))
        batch_op.drop_index(batch_op.f('ix_product_reviews_id'))

    op.drop_table('product_reviews')
    with op.batch_alter_table('product_research_sources', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_product_research_sources_profile_id'))
        batch_op.drop_index(batch_op.f('ix_product_research_sources_org_id'))
        batch_op.drop_index(batch_op.f('ix_product_research_sources_id'))

    op.drop_table('product_research_sources')
    with op.batch_alter_table('forecast_runs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_forecast_runs_org_id'))
        batch_op.drop_index(batch_op.f('ix_forecast_runs_model_id'))
        batch_op.drop_index(batch_op.f('ix_forecast_runs_id'))

    op.drop_table('forecast_runs')
    with op.batch_alter_table('external_sync_logs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_external_sync_logs_org_id'))
        batch_op.drop_index(batch_op.f('ix_external_sync_logs_id'))
        batch_op.drop_index(batch_op.f('ix_external_sync_logs_connection_id'))

    op.drop_table('external_sync_logs')
    with op.batch_alter_table('dashboard_versions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_dashboard_versions_org_id'))
        batch_op.drop_index(batch_op.f('ix_dashboard_versions_id'))
        batch_op.drop_index(batch_op.f('ix_dashboard_versions_dashboard_id'))

    op.drop_table('dashboard_versions')
    with op.batch_alter_table('dashboard_cards', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_dashboard_cards_org_id'))
        batch_op.drop_index(batch_op.f('ix_dashboard_cards_id'))
        batch_op.drop_index(batch_op.f('ix_dashboard_cards_dashboard_id'))

    op.drop_table('dashboard_cards')
    with op.batch_alter_table('customer_knowledge_documents', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_customer_knowledge_documents_org_id'))
        batch_op.drop_index(batch_op.f('ix_customer_knowledge_documents_id'))

    op.drop_table('customer_knowledge_documents')
    with op.batch_alter_table('bi_conversation_turns', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_bi_conversation_turns_org_id'))
        batch_op.drop_index(batch_op.f('ix_bi_conversation_turns_id'))
        batch_op.drop_index(batch_op.f('ix_bi_conversation_turns_conversation_id'))

    op.drop_table('bi_conversation_turns')
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_users_username'))
        batch_op.drop_index(batch_op.f('ix_users_org_id'))

    op.drop_table('users')
    with op.batch_alter_table('roles', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_roles_org_id'))
        batch_op.drop_index(batch_op.f('ix_roles_code'))

    op.drop_table('roles')
    with op.batch_alter_table('products', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_products_org_id'))
        batch_op.drop_index(batch_op.f('ix_products_id'))

    op.drop_table('products')
    with op.batch_alter_table('product_research_profiles', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_product_research_profiles_org_id'))
        batch_op.drop_index(batch_op.f('ix_product_research_profiles_id'))

    op.drop_table('product_research_profiles')
    with op.batch_alter_table('platforms', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_platforms_org_id'))
        batch_op.drop_index(batch_op.f('ix_platforms_id'))

    op.drop_table('platforms')
    with op.batch_alter_table('login_logs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_login_logs_user_id'))
        batch_op.drop_index(batch_op.f('ix_login_logs_org_id'))
        batch_op.drop_index(batch_op.f('ix_login_logs_created_at'))

    op.drop_table('login_logs')
    with op.batch_alter_table('forecast_model_definitions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_forecast_model_definitions_org_id'))
        batch_op.drop_index(batch_op.f('ix_forecast_model_definitions_id'))

    op.drop_table('forecast_model_definitions')
    with op.batch_alter_table('file_records', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_file_records_org_id'))
        batch_op.drop_index(batch_op.f('ix_file_records_id'))

    op.drop_table('file_records')
    with op.batch_alter_table('external_connections', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_external_connections_org_id'))
        batch_op.drop_index(batch_op.f('ix_external_connections_id'))

    op.drop_table('external_connections')
    with op.batch_alter_table('dashboards', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_dashboards_org_id'))
        batch_op.drop_index(batch_op.f('ix_dashboards_id'))

    op.drop_table('dashboards')
    with op.batch_alter_table('content_workflows', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_content_workflows_org_id'))
        batch_op.drop_index(batch_op.f('ix_content_workflows_id'))

    op.drop_table('content_workflows')
    with op.batch_alter_table('bi_query_logs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_bi_query_logs_org_id'))
        batch_op.drop_index(batch_op.f('ix_bi_query_logs_id'))
        batch_op.drop_index(batch_op.f('ix_bi_query_logs_created_at'))

    op.drop_table('bi_query_logs')
    with op.batch_alter_table('bi_metric_definitions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_bi_metric_definitions_org_id'))
        batch_op.drop_index(batch_op.f('ix_bi_metric_definitions_id'))

    op.drop_table('bi_metric_definitions')
    with op.batch_alter_table('bi_conversations', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_bi_conversations_org_id'))
        batch_op.drop_index(batch_op.f('ix_bi_conversations_id'))

    op.drop_table('bi_conversations')
    with op.batch_alter_table('audit_logs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_audit_logs_user_id'))
        batch_op.drop_index(batch_op.f('ix_audit_logs_org_id'))
        batch_op.drop_index(batch_op.f('ix_audit_logs_created_at'))

    op.drop_table('audit_logs')
    with op.batch_alter_table('async_tasks', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_async_tasks_task_type'))
        batch_op.drop_index(batch_op.f('ix_async_tasks_org_id'))
        batch_op.drop_index(batch_op.f('ix_async_tasks_id'))
        batch_op.drop_index(batch_op.f('ix_async_tasks_created_at'))

    op.drop_table('async_tasks')
    with op.batch_alter_table('permissions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_permissions_code'))

    op.drop_table('permissions')
    with op.batch_alter_table('organizations', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_organizations_code'))

    op.drop_table('organizations')
    # ### Alembic 自动生成结束 ###
