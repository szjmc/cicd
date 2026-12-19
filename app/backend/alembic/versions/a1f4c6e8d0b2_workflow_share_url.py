"""Add a share URL to each ComfyUI workflow registration.

Revision ID: a1f4c6e8d0b2
Revises: f7a8b9c0d1e2
Create Date: 2026-12-08
"""
from alembic import op
import sqlalchemy as sa

revision = "a1f4c6e8d0b2"
down_revision = "f7a8b9c0d1e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("content_workflows")}
    if "workflow_url" not in columns:
        op.add_column("content_workflows", sa.Column("workflow_url", sa.String(length=2048), nullable=True))


def downgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("content_workflows")}
    if "workflow_url" in columns:
        op.drop_column("content_workflows", "workflow_url")
