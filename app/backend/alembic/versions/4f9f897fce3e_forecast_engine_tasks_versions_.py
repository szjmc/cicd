"""
预测引擎：任务 / 模型版本 / 回测 / 特征

阶段四。新增四张表，使预测可复现、可审计，并扩展
``forecast_results`` / ``forecast_evaluations`` 以支持任务关联、区间来源与
指标可用性。模型二进制绝不进入 PostgreSQL —— 只有产物元数据
（桶 / key / 哈希 / 依赖锁）。

Revision ID: 4f9f897fce3e
Revises: 9e5b7d80f654
Create Date: 2026-11-17 15:17:36.464553
"""
from alembic import op
import sqlalchemy as sa

revision = '4f9f897fce3e'
down_revision = '9e5b7d80f654'
branch_labels = None
depends_on = None

NC = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "pk": "pk_%(table_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
}


def upgrade() -> None:
    op.create_table(
        'forecast_model_versions',
        sa.Column('model_id', sa.Integer(), nullable=True),
        sa.Column('algorithm', sa.String(length=60), nullable=False),
        sa.Column('model_version', sa.String(length=60), nullable=False),
        sa.Column('feature_version', sa.String(length=32), nullable=False),
        sa.Column('training_start_date', sa.Date(), nullable=True),
        sa.Column('training_end_date', sa.Date(), nullable=True),
        sa.Column('training_rows', sa.Integer(), nullable=True),
        sa.Column('evaluation_metrics', sa.JSON(), nullable=True),
        sa.Column('artifact_bucket', sa.String(length=100), nullable=True),
        sa.Column('artifact_key', sa.String(length=500), nullable=True),
        sa.Column('artifact_hash', sa.String(length=128), nullable=True),
        sa.Column('artifact_format', sa.String(length=30), nullable=True),
        sa.Column('artifact_size', sa.Integer(), nullable=True),
        sa.Column('storage_object_id', sa.Integer(), nullable=True),
        sa.Column('dependency_lock', sa.JSON(), nullable=True),
        sa.Column('status', sa.String(length=30), nullable=False),
        sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('offline_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('rollback_of', sa.Integer(), nullable=True),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('org_id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=True),
        sa.Column('updated_by', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['model_id'], ['forecast_model_definitions.id'],
                                name='fk_forecast_model_versions_model_id_forecast_model_definitions'),
        sa.ForeignKeyConstraint(['org_id'], ['organizations.id'],
                                name='fk_forecast_model_versions_org_id_organizations'),
        sa.ForeignKeyConstraint(['storage_object_id'], ['storage_objects.id'],
                                name='fk_forecast_model_versions_storage_object_id_storage_objects'),
        sa.PrimaryKeyConstraint('id', name='pk_forecast_model_versions'),
        sa.UniqueConstraint('org_id', 'algorithm', 'model_version',
                            name='uq_forecast_model_version_scope'),
    )
    op.create_index('ix_forecast_model_versions_algorithm', 'forecast_model_versions', ['algorithm'])
    op.create_index('ix_forecast_model_versions_model_id', 'forecast_model_versions', ['model_id'])
    op.create_index('ix_forecast_model_versions_org_id', 'forecast_model_versions', ['org_id'])
    op.create_index('ix_forecast_model_versions_status', 'forecast_model_versions', ['org_id', 'status'])

    op.create_table(
        'forecast_tasks',
        sa.Column('task_no', sa.String(length=64), nullable=False),
        sa.Column('store_id', sa.Integer(), nullable=True),
        sa.Column('sku_id', sa.Integer(), nullable=False),
        sa.Column('horizon_days', sa.Integer(), nullable=False),
        sa.Column('algorithm', sa.String(length=60), nullable=False),
        sa.Column('selected_algorithm', sa.String(length=60), nullable=True),
        sa.Column('model_version_id', sa.Integer(), nullable=True),
        sa.Column('input_data_version', sa.String(length=64), nullable=True),
        sa.Column('feature_version', sa.String(length=32), nullable=True),
        sa.Column('parameters', sa.JSON(), nullable=True),
        sa.Column('profile', sa.JSON(), nullable=True),
        sa.Column('quality_report', sa.JSON(), nullable=True),
        sa.Column('metrics', sa.JSON(), nullable=True),
        sa.Column('selection_reason', sa.String(length=600), nullable=True),
        sa.Column('status', sa.String(length=30), nullable=False),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('duration_ms', sa.Integer(), nullable=True),
        sa.Column('async_task_id', sa.Integer(), nullable=True),
        sa.Column('history_days', sa.Integer(), nullable=True),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('org_id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=True),
        sa.Column('updated_by', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['model_version_id'], ['forecast_model_versions.id'],
                                name='fk_forecast_tasks_model_version_id_forecast_model_versions'),
        sa.ForeignKeyConstraint(['org_id'], ['organizations.id'],
                                name='fk_forecast_tasks_org_id_organizations'),
        sa.ForeignKeyConstraint(['sku_id'], ['product_skus.id'],
                                name='fk_forecast_tasks_sku_id_product_skus'),
        sa.ForeignKeyConstraint(['store_id'], ['stores.id'],
                                name='fk_forecast_tasks_store_id_stores'),
        sa.PrimaryKeyConstraint('id', name='pk_forecast_tasks'),
        sa.UniqueConstraint('org_id', 'task_no', name='uq_forecast_task_no'),
    )
    op.create_index('ix_forecast_tasks_task_no', 'forecast_tasks', ['task_no'])
    op.create_index('ix_forecast_tasks_sku_id', 'forecast_tasks', ['sku_id'])
    op.create_index('ix_forecast_tasks_store_id', 'forecast_tasks', ['store_id'])
    op.create_index('ix_forecast_tasks_org_id', 'forecast_tasks', ['org_id'])
    op.create_index('ix_forecast_tasks_org_status', 'forecast_tasks', ['org_id', 'status'])

    op.create_table(
        'forecast_backtest_runs',
        sa.Column('task_id', sa.Integer(), nullable=False),
        sa.Column('algorithm', sa.String(length=60), nullable=False),
        sa.Column('family', sa.String(length=30), nullable=True),
        sa.Column('horizon_days', sa.Integer(), nullable=False),
        sa.Column('windows', sa.JSON(), nullable=True),
        sa.Column('metrics_per_window', sa.JSON(), nullable=True),
        sa.Column('aggregate_metrics', sa.JSON(), nullable=True),
        sa.Column('stability_score', sa.Float(), nullable=True),
        sa.Column('cost_score', sa.Float(), nullable=True),
        sa.Column('final_score', sa.Float(), nullable=True),
        sa.Column('rank', sa.Integer(), nullable=True),
        sa.Column('duration_ms', sa.Integer(), nullable=True),
        sa.Column('status', sa.String(length=30), nullable=False),
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('org_id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=True),
        sa.Column('updated_by', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['org_id'], ['organizations.id'],
                                name='fk_forecast_backtest_runs_org_id_organizations'),
        sa.ForeignKeyConstraint(['task_id'], ['forecast_tasks.id'],
                                name='fk_forecast_backtest_runs_task_id_forecast_tasks'),
        sa.PrimaryKeyConstraint('id', name='pk_forecast_backtest_runs'),
        sa.UniqueConstraint('org_id', 'task_id', 'algorithm', 'horizon_days',
                            name='uq_backtest_task_algorithm'),
    )
    op.create_index('ix_forecast_backtest_runs_task_id', 'forecast_backtest_runs', ['task_id'])

    op.create_table(
        'forecast_features',
        sa.Column('task_id', sa.Integer(), nullable=False),
        sa.Column('feature_version', sa.String(length=32), nullable=False),
        sa.Column('data_version', sa.String(length=64), nullable=True),
        sa.Column('schema_def', sa.JSON(), nullable=True),
        sa.Column('importance', sa.JSON(), nullable=True),
        sa.Column('exog_columns', sa.JSON(), nullable=True),
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('org_id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=True),
        sa.Column('updated_by', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['org_id'], ['organizations.id'],
                                name='fk_forecast_features_org_id_organizations'),
        sa.ForeignKeyConstraint(['task_id'], ['forecast_tasks.id'],
                                name='fk_forecast_features_task_id_forecast_tasks'),
        sa.PrimaryKeyConstraint('id', name='pk_forecast_features'),
        sa.UniqueConstraint('org_id', 'task_id', name='uq_forecast_feature_task'),
    )
    op.create_index('ix_forecast_features_task_id', 'forecast_features', ['task_id'])

    # ---- 扩展 forecast_results（关联任务 + 区间来源） ----
    with op.batch_alter_table('forecast_results', naming_convention=NC) as batch_op:
        batch_op.add_column(sa.Column('task_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('store_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('interval_level', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('interval_coverage', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('interval_method', sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column('actual_qty', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('prediction_status', sa.String(length=30),
                                      nullable=False, server_default='FORECAST'))
        batch_op.alter_column('run_id', existing_type=sa.Integer(), nullable=True)
        batch_op.create_foreign_key('fk_forecast_results_task_id_forecast_tasks',
                                    'forecast_tasks', ['task_id'], ['id'])
        batch_op.create_foreign_key('fk_forecast_results_store_id_stores',
                                    'stores', ['store_id'], ['id'])
        batch_op.create_index('ix_forecast_results_task_id', ['task_id'])
        batch_op.create_index('ix_forecast_results_store_id', ['store_id'])

    # ---- 扩展 forecast_evaluations（按任务维度的评估行） ----
    with op.batch_alter_table('forecast_evaluations', naming_convention=NC) as batch_op:
        batch_op.add_column(sa.Column('task_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('algorithm', sa.String(length=60), nullable=True))
        batch_op.add_column(sa.Column('horizon_days', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('status', sa.String(length=40), nullable=False,
                                      server_default='OK'))
        batch_op.alter_column('run_id', existing_type=sa.Integer(), nullable=True)
        batch_op.create_foreign_key('fk_forecast_evaluations_task_id_forecast_tasks',
                                    'forecast_tasks', ['task_id'], ['id'])
        batch_op.create_index('ix_forecast_evaluations_task_id', ['task_id'])


def downgrade() -> None:
    with op.batch_alter_table('forecast_evaluations', naming_convention=NC) as batch_op:
        batch_op.drop_index('ix_forecast_evaluations_task_id')
        batch_op.drop_constraint('fk_forecast_evaluations_task_id_forecast_tasks',
                                 type_='foreignkey')
        batch_op.drop_column('status')
        batch_op.drop_column('horizon_days')
        batch_op.drop_column('algorithm')
        batch_op.drop_column('task_id')
        batch_op.alter_column('run_id', existing_type=sa.Integer(), nullable=False)

    with op.batch_alter_table('forecast_results', naming_convention=NC) as batch_op:
        batch_op.drop_index('ix_forecast_results_store_id')
        batch_op.drop_index('ix_forecast_results_task_id')
        batch_op.drop_constraint('fk_forecast_results_store_id_stores', type_='foreignkey')
        batch_op.drop_constraint('fk_forecast_results_task_id_forecast_tasks', type_='foreignkey')
        batch_op.drop_column('prediction_status')
        batch_op.drop_column('actual_qty')
        batch_op.drop_column('interval_method')
        batch_op.drop_column('interval_coverage')
        batch_op.drop_column('interval_level')
        batch_op.drop_column('store_id')
        batch_op.drop_column('task_id')
        batch_op.alter_column('run_id', existing_type=sa.Integer(), nullable=False)

    op.drop_index('ix_forecast_features_task_id', table_name='forecast_features')
    op.drop_table('forecast_features')
    op.drop_index('ix_forecast_backtest_runs_task_id', table_name='forecast_backtest_runs')
    op.drop_table('forecast_backtest_runs')
    op.drop_index('ix_forecast_tasks_org_status', table_name='forecast_tasks')
    op.drop_index('ix_forecast_tasks_org_id', table_name='forecast_tasks')
    op.drop_index('ix_forecast_tasks_store_id', table_name='forecast_tasks')
    op.drop_index('ix_forecast_tasks_sku_id', table_name='forecast_tasks')
    op.drop_index('ix_forecast_tasks_task_no', table_name='forecast_tasks')
    op.drop_table('forecast_tasks')
    op.drop_index('ix_forecast_model_versions_status', table_name='forecast_model_versions')
    op.drop_index('ix_forecast_model_versions_org_id', table_name='forecast_model_versions')
    op.drop_index('ix_forecast_model_versions_model_id', table_name='forecast_model_versions')
    op.drop_index('ix_forecast_model_versions_algorithm', table_name='forecast_model_versions')
    op.drop_table('forecast_model_versions')
