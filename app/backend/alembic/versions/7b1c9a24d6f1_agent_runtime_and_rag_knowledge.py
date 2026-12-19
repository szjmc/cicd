"""
Agent 运行时与 RAG 知识库（阶段六：agent_runs / agent_messages / skill_executions +
knowledge_bases / knowledge_documents / knowledge_chunks / vector_embeddings）

Revision ID: 7b1c9a24d6f1
Revises: 33707272b1c9
Create Date: 2026-11-18
"""
from alembic import op
import sqlalchemy as sa


revision = "7b1c9a24d6f1"
down_revision = "33707272b1c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ---------------------------------------------------------------- RAG (知识库域)
    op.create_table(
        "knowledge_bases",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("code", sa.String(length=100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("embedding_model", sa.String(length=100), nullable=False),
        sa.Column("embedding_dim", sa.Integer(), nullable=False),
        sa.Column("chunk_size", sa.Integer(), nullable=False),
        sa.Column("chunk_overlap", sa.Integer(), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("document_count", sa.Integer(), nullable=False),
        sa.Column("chunk_count", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("org_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "code", name="uq_knowledge_base_org_code"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"]),
    )
    with op.batch_alter_table("knowledge_bases", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_knowledge_bases_id"), ["id"], unique=False)
        batch_op.create_index(batch_op.f("ix_knowledge_bases_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_knowledge_bases_org_default"), ["org_id", "is_default"],
                              unique=False)

    op.create_table(
        "knowledge_documents",
        sa.Column("knowledge_base_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("doc_type", sa.String(length=50), nullable=False),
        sa.Column("source", sa.String(length=30), nullable=False),
        sa.Column("storage_object_id", sa.Integer(), nullable=True),
        sa.Column("filename", sa.String(length=500), nullable=True),
        sa.Column("content_type", sa.String(length=200), nullable=True),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(length=128), nullable=True),
        sa.Column("parser", sa.String(length=40), nullable=True),
        sa.Column("text_length", sa.Integer(), nullable=False),
        sa.Column("chunk_count", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("product_id", sa.Integer(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=True),
        sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("org_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["knowledge_base_id"], ["knowledge_bases.id"]),
        sa.ForeignKeyConstraint(["storage_object_id"], ["storage_objects.id"]),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"]),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"]),
    )
    with op.batch_alter_table("knowledge_documents", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_knowledge_documents_id"), ["id"], unique=False)
        batch_op.create_index(batch_op.f("ix_knowledge_documents_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_knowledge_documents_knowledge_base_id"),
                              ["knowledge_base_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_knowledge_documents_status"), ["status"], unique=False)
        batch_op.create_index(batch_op.f("ix_knowledge_documents_org_status"), ["org_id", "status"],
                              unique=False)

    op.create_table(
        "knowledge_chunks",
        sa.Column("knowledge_base_id", sa.Integer(), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("char_start", sa.Integer(), nullable=False),
        sa.Column("char_end", sa.Integer(), nullable=False),
        sa.Column("token_estimate", sa.Integer(), nullable=False),
        sa.Column("vector_id", sa.String(length=100), nullable=True),
        sa.Column("embedding", sa.JSON(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("org_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "document_id", "chunk_index", name="uq_knowledge_chunk_doc_index"),
        sa.ForeignKeyConstraint(["knowledge_base_id"], ["knowledge_bases.id"]),
        sa.ForeignKeyConstraint(["document_id"], ["knowledge_documents.id"]),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"]),
    )
    with op.batch_alter_table("knowledge_chunks", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_knowledge_chunks_id"), ["id"], unique=False)
        batch_op.create_index(batch_op.f("ix_knowledge_chunks_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_knowledge_chunks_knowledge_base_id"),
                              ["knowledge_base_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_knowledge_chunks_document_id"), ["document_id"],
                              unique=False)
        batch_op.create_index(batch_op.f("ix_knowledge_chunks_org_doc"), ["org_id", "document_id"],
                              unique=False)

    op.create_table(
        "vector_embeddings",
        sa.Column("collection", sa.String(length=100), nullable=False),
        sa.Column("item_id", sa.String(length=100), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("vector", sa.JSON(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=True),
        sa.Column("dim", sa.Integer(), nullable=False),
        sa.Column("updated_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("org_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "collection", "item_id", name="uq_vector_embedding_item"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"]),
    )
    with op.batch_alter_table("vector_embeddings", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_vector_embeddings_id"), ["id"], unique=False)
        batch_op.create_index(batch_op.f("ix_vector_embeddings_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_vector_embeddings_collection"), ["collection"],
                              unique=False)

    # ------------------------------------------------------- Agent 运行时（LangGraph）
    op.create_table(
        "agent_runs",
        sa.Column("run_no", sa.String(length=64), nullable=False),
        sa.Column("agent_id", sa.String(length=60), nullable=False),
        sa.Column("agent_name", sa.String(length=200), nullable=True),
        sa.Column("action", sa.String(length=60), nullable=True),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("graph_version", sa.String(length=32), nullable=False),
        sa.Column("thread_id", sa.String(length=64), nullable=True),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("input_payload", sa.JSON(), nullable=True),
        sa.Column("output", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.String(length=60), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("nodes_executed", sa.JSON(), nullable=True),
        sa.Column("path_taken", sa.JSON(), nullable=True),
        sa.Column("requires_approval", sa.Integer(), nullable=False),
        sa.Column("approval_ref", sa.String(length=120), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("org_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"]),
    )
    with op.batch_alter_table("agent_runs", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_agent_runs_id"), ["id"], unique=False)
        batch_op.create_index(batch_op.f("ix_agent_runs_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_agent_runs_run_no"), ["run_no"], unique=False)
        batch_op.create_index(batch_op.f("ix_agent_runs_agent_id"), ["agent_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_agent_runs_status"), ["status"], unique=False)
        batch_op.create_index(batch_op.f("ix_agent_runs_thread_id"), ["thread_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_agent_runs_org_agent_status"),
                              ["org_id", "agent_id", "status"], unique=False)

    op.create_table(
        "agent_messages",
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("node", sa.String(length=120), nullable=True),
        sa.Column("step", sa.Integer(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("token_estimate", sa.Integer(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("org_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["run_id"], ["agent_runs.id"]),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"]),
    )
    with op.batch_alter_table("agent_messages", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_agent_messages_id"), ["id"], unique=False)
        batch_op.create_index(batch_op.f("ix_agent_messages_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_agent_messages_run_id"), ["run_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_agent_messages_run_step"), ["run_id", "step"],
                              unique=False)

    op.create_table(
        "skill_executions",
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("skill_id", sa.String(length=100), nullable=False),
        sa.Column("skill_name", sa.String(length=200), nullable=True),
        sa.Column("node_name", sa.String(length=120), nullable=True),
        sa.Column("step", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("params", sa.JSON(), nullable=True),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("result_summary", sa.String(length=600), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("duration_ms", sa.Float(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("org_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["run_id"], ["agent_runs.id"]),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"]),
    )
    with op.batch_alter_table("skill_executions", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_skill_executions_id"), ["id"], unique=False)
        batch_op.create_index(batch_op.f("ix_skill_executions_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_skill_executions_run_id"), ["run_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_skill_executions_skill_id"), ["skill_id"],
                              unique=False)
        batch_op.create_index(batch_op.f("ix_skill_executions_org_skill"), ["org_id", "skill_id"],
                              unique=False)


def downgrade() -> None:
    op.drop_table("skill_executions")
    op.drop_table("agent_messages")
    op.drop_table("agent_runs")
    op.drop_table("vector_embeddings")
    op.drop_table("knowledge_chunks")
    op.drop_table("knowledge_documents")
    op.drop_table("knowledge_bases")
