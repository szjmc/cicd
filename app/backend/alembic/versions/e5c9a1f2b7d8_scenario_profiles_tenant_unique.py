"""scenario_profiles 唯一键补上 org_id（多租户修正）

背景：D1–D7 建的 ``uq_scenario_ver(business_line, name, version)`` 漏了 ``org_id``，
导致**第二个组织无法拥有同名的情景参数**。单库演示库只有一个组织在用，问题一直没暴露；
双库模式灌两个组织时立刻撞 1062 Duplicate entry（实测于 2026-11-19 双库验收）。

Revision ID: e5c9a1f2b7d8
Revises: d1d7a2b3c4e5
"""
from alembic import op

revision = "e5c9a1f2b7d8"
down_revision = "d1d7a2b3c4e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("uq_scenario_ver", "scenario_profiles", type_="unique")
    op.create_unique_constraint(
        "uq_scenario_ver", "scenario_profiles", ["org_id", "business_line", "name", "version"])


def downgrade() -> None:
    op.drop_constraint("uq_scenario_ver", "scenario_profiles", type_="unique")
    # 回退前必须先确认没有跨组织重名，否则会失败（数据问题应人工处理，不静默删行）
    op.create_unique_constraint(
        "uq_scenario_ver", "scenario_profiles", ["business_line", "name", "version"])
