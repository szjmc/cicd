"""榜单观测增加 price_raw（页面上未经加工的价格文本）

Amazon 的 a-offscreen 偶尔会漏掉小数点（"$58308" 实际是 $583.08）。
把原文一并存下来，才能逐条核对 price 是怎么来的，而不是只能相信一个数字。

Revision ID: f7a8b9c0d1e2
Revises: e6f7a8b9c0d1
Create Date: 2026-12-04
"""
from alembic import op
import sqlalchemy as sa

revision = 'f7a8b9c0d1e2'
down_revision = 'e6f7a8b9c0d1'
branch_labels = None
depends_on = None


def _columns(table):
    """返回该表当前已存在的列名（迁移要能重复执行）。"""
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return set()
    return {c["name"] for c in inspector.get_columns(table)}


def upgrade():
    # 幂等：表可能已由 create_all 建好（带 price_raw），此时不要重复加列。
    if "price_raw" not in _columns("dh_crawl_ranking_observation"):
        op.add_column("dh_crawl_ranking_observation",
                      sa.Column("price_raw", sa.String(length=60), nullable=True))


def downgrade():
    if "price_raw" in _columns("dh_crawl_ranking_observation"):
        op.drop_column("dh_crawl_ranking_observation", "price_raw")
