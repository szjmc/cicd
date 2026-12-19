"""
存储对象与 outbox

Revision ID: 150fda59b16b
Revises: 79970dda66c7
Create Date: 2026-11-17 13:33:39.751980
"""
from alembic import context, op
import sqlalchemy as sa


revision = '150fda59b16b'
down_revision = '79970dda66c7'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ### 以下由 Alembic 自动生成，请按需调整 ###
    op.create_table('outbox_dead_letters',
    sa.Column('event_id', sa.Integer(), nullable=False),
    sa.Column('event_type', sa.String(length=100), nullable=False),
    sa.Column('payload', sa.JSON(), nullable=True),
    sa.Column('attempt_count', sa.Integer(), nullable=False),
    sa.Column('last_error', sa.Text(), nullable=True),
    sa.Column('replayed', sa.Integer(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('outbox_dead_letters', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_outbox_dead_letters_event_id'), ['event_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_outbox_dead_letters_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_outbox_dead_letters_org_id'), ['org_id'], unique=False)

    op.create_table('outbox_events',
    sa.Column('event_type', sa.String(length=100), nullable=False),
    sa.Column('aggregate_type', sa.String(length=100), nullable=False),
    sa.Column('aggregate_id', sa.String(length=100), nullable=False),
    sa.Column('payload', sa.JSON(), nullable=True),
    sa.Column('status', sa.String(length=30), nullable=False),
    sa.Column('attempt_count', sa.Integer(), nullable=False),
    sa.Column('max_attempts', sa.Integer(), nullable=False),
    sa.Column('next_run_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_error', sa.Text(), nullable=True),
    sa.Column('idempotency_key', sa.String(length=200), nullable=False),
    sa.Column('processed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('duration_ms', sa.Integer(), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('outbox_events', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_outbox_events_event_type'), ['event_type'], unique=False)
        batch_op.create_index(batch_op.f('ix_outbox_events_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_outbox_events_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_outbox_events_status'), ['status'], unique=False)
        batch_op.create_index('ix_outbox_org_type', ['org_id', 'event_type'], unique=False)
        batch_op.create_index('ix_outbox_status_next_run', ['status', 'next_run_at'], unique=False)
        batch_op.create_index('uq_outbox_idempotency_key', ['idempotency_key'], unique=True)

    op.create_table('storage_objects',
    sa.Column('bucket_name', sa.String(length=100), nullable=False),
    sa.Column('object_key', sa.String(length=1000), nullable=False),
    sa.Column('filename', sa.String(length=500), nullable=False),
    sa.Column('content_type', sa.String(length=200), nullable=False),
    sa.Column('file_size', sa.BigInteger(), nullable=False),
    sa.Column('file_hash', sa.String(length=128), nullable=False),
    sa.Column('etag', sa.String(length=128), nullable=True),
    sa.Column('owner_id', sa.Integer(), nullable=True),
    sa.Column('upload_status', sa.String(length=30), nullable=False),
    sa.Column('version_no', sa.Integer(), nullable=False),
    sa.Column('storage_version', sa.String(length=200), nullable=True),
    sa.Column('category', sa.String(length=100), nullable=True),
    sa.Column('object_metadata', sa.JSON(), nullable=True),
    sa.Column('last_error', sa.Text(), nullable=True),
    sa.Column('committed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('synced_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('storage_objects', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_storage_objects_id'), ['id'], unique=False)
        batch_op.create_index('ix_storage_objects_org_created', ['org_id', 'created_at'], unique=False)
        batch_op.create_index('ix_storage_objects_org_hash', ['org_id', 'file_hash'], unique=False)
        batch_op.create_index(batch_op.f('ix_storage_objects_org_id'), ['org_id'], unique=False)
        batch_op.create_index('ix_storage_objects_org_status', ['org_id', 'upload_status'], unique=False)
        batch_op.create_index(batch_op.f('ix_storage_objects_upload_status'), ['upload_status'], unique=False)
        batch_op.create_index('uq_storage_object_bucket_key', ['bucket_name', 'object_key'], unique=True)

    op.create_table('storage_access_logs',
    sa.Column('object_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=True),
    sa.Column('action', sa.String(length=40), nullable=False),
    sa.Column('ip', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['object_id'], ['storage_objects.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('storage_access_logs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_storage_access_logs_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_storage_access_logs_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_storage_access_logs_object_id'), ['object_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_storage_access_logs_org_id'), ['org_id'], unique=False)
        batch_op.create_index('ix_storage_access_org_created', ['org_id', 'created_at'], unique=False)

    op.create_table('storage_object_aliases',
    sa.Column('storage_object_id', sa.Integer(), nullable=False),
    sa.Column('legacy_file_record_id', sa.Integer(), nullable=True),
    sa.Column('legacy_path', sa.String(length=1000), nullable=True),
    sa.Column('is_bridged', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['storage_object_id'], ['storage_objects.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('storage_object_aliases', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_storage_object_aliases_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_storage_object_aliases_legacy_file_record_id'), ['legacy_file_record_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_storage_object_aliases_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_storage_object_aliases_storage_object_id'), ['storage_object_id'], unique=False)

    op.create_table('storage_upload_tasks',
    sa.Column('object_id', sa.Integer(), nullable=False),
    sa.Column('upload_id', sa.String(length=200), nullable=False),
    sa.Column('total_parts', sa.Integer(), nullable=False),
    sa.Column('parts', sa.JSON(), nullable=True),
    sa.Column('status', sa.String(length=30), nullable=False),
    sa.Column('retry_count', sa.Integer(), nullable=False),
    sa.Column('last_error', sa.Text(), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['object_id'], ['storage_objects.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('storage_upload_tasks', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_storage_upload_tasks_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_storage_upload_tasks_object_id'), ['object_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_storage_upload_tasks_org_id'), ['org_id'], unique=False)


    # ---- 数据回填：把旧 file_records 迁到 storage_objects --------------
    # 既有行保持原位；这里新增的是一层元数据桥接，使得
    # 新的 StorageService 无需复制任何字节即可提供它们。
    if context.is_offline_mode():
        # --sql 模式下没有连接可用：跳过数据搬运，仅提示需在真实库上执行。
        op.execute("-- skipped legacy file_records -> storage_objects backfill "
                   "(offline mode)")
        legacy = []
        conn = None
    else:
        conn = op.get_bind()
        legacy = conn.execute(sa.text(
            "SELECT id, org_id, filename, file_path, mime_type, file_size, checksum, is_public "
            "FROM file_records")).fetchall()
    for row in legacy:
        conn.execute(sa.text(
            "INSERT INTO storage_objects "
            "(org_id, bucket_name, object_key, filename, content_type, file_size, file_hash, "
            " upload_status, version_no, category, created_at, updated_at, object_metadata) "
            "VALUES (:org_id, :bucket, :key, :filename, :ctype, :size, :hash, "
            " 'COMMITTED', 1, 'LEGACY_BRIDGE', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, :meta)"),
            {"org_id": row[1], "bucket": "cbh-legacy", "key": row[3],
             "filename": row[2], "ctype": row[4] or "application/octet-stream",
             "size": row[5] or 0, "hash": row[6] or "",
             "meta": '{"legacy_file_record_id": %s, "bridged": true}' % row[0]})
    # ### Alembic 自动生成结束 ###


def downgrade() -> None:
    # ### 以下由 Alembic 自动生成，请按需调整 ###
    with op.batch_alter_table('storage_upload_tasks', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_storage_upload_tasks_org_id'))
        batch_op.drop_index(batch_op.f('ix_storage_upload_tasks_object_id'))
        batch_op.drop_index(batch_op.f('ix_storage_upload_tasks_id'))

    op.drop_table('storage_upload_tasks')
    with op.batch_alter_table('storage_object_aliases', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_storage_object_aliases_storage_object_id'))
        batch_op.drop_index(batch_op.f('ix_storage_object_aliases_org_id'))
        batch_op.drop_index(batch_op.f('ix_storage_object_aliases_legacy_file_record_id'))
        batch_op.drop_index(batch_op.f('ix_storage_object_aliases_id'))

    op.drop_table('storage_object_aliases')
    with op.batch_alter_table('storage_access_logs', schema=None) as batch_op:
        batch_op.drop_index('ix_storage_access_org_created')
        batch_op.drop_index(batch_op.f('ix_storage_access_logs_org_id'))
        batch_op.drop_index(batch_op.f('ix_storage_access_logs_object_id'))
        batch_op.drop_index(batch_op.f('ix_storage_access_logs_id'))
        batch_op.drop_index(batch_op.f('ix_storage_access_logs_created_at'))

    op.drop_table('storage_access_logs')
    with op.batch_alter_table('storage_objects', schema=None) as batch_op:
        batch_op.drop_index('uq_storage_object_bucket_key')
        batch_op.drop_index(batch_op.f('ix_storage_objects_upload_status'))
        batch_op.drop_index('ix_storage_objects_org_status')
        batch_op.drop_index(batch_op.f('ix_storage_objects_org_id'))
        batch_op.drop_index('ix_storage_objects_org_hash')
        batch_op.drop_index('ix_storage_objects_org_created')
        batch_op.drop_index(batch_op.f('ix_storage_objects_id'))

    op.drop_table('storage_objects')
    with op.batch_alter_table('outbox_events', schema=None) as batch_op:
        batch_op.drop_index('uq_outbox_idempotency_key')
        batch_op.drop_index('ix_outbox_status_next_run')
        batch_op.drop_index('ix_outbox_org_type')
        batch_op.drop_index(batch_op.f('ix_outbox_events_status'))
        batch_op.drop_index(batch_op.f('ix_outbox_events_org_id'))
        batch_op.drop_index(batch_op.f('ix_outbox_events_id'))
        batch_op.drop_index(batch_op.f('ix_outbox_events_event_type'))

    op.drop_table('outbox_events')
    with op.batch_alter_table('outbox_dead_letters', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_outbox_dead_letters_org_id'))
        batch_op.drop_index(batch_op.f('ix_outbox_dead_letters_id'))
        batch_op.drop_index(batch_op.f('ix_outbox_dead_letters_event_id'))

    op.drop_table('outbox_dead_letters')
    # ### Alembic 自动生成结束 ###
