"""补基线：动态经营环境中心（9 张）+ 选品工作台（8 张，含快照）此前只由 create_all() 建，从未进迁移链

问题（2026-11-19 实测）：在一台空 PostgreSQL 上跑 ``alembic upgrade head`` 会失败——
``d1d7a2b3c4e5`` 要 ALTER ``env_events`` / ``recalc_tasks``，但这两张表（以及
``cost_parameters`` / ``selection_*`` 等 15 张）在迁移链里根本没有 CREATE。
表现：``scripts/validate_deploy.py`` 的「DDL 表集合 == ORM 表集合」「DDL 无悬空 ALTER」
「空库 upgrade head 可达」三项 FAIL。

处理：把缺的 17 张表作为基线补进链上（位置在 ``d1d7a2b3c4e5`` 之前），
DDL 直接由 ORM 元数据编译，保证与模型一致；已有库所在版本已越过本 revision，不会重复建表。

Revision ID: c3b8d0e1a4f6
Revises: 7b1c9a24d6f1
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

revision = "c3b8d0e1a4f6"
down_revision = "7b1c9a24d6f1"
branch_labels = None
depends_on = None

#: 这些表在 2026-11 之前的两轮需求里由 ``Base.metadata.create_all()`` 直接建出，
#: 迁移链没有覆盖；按归属它们都在主库（PostgreSQL 单库形态）。
BASELINE_TABLES = (
    # 动态经营环境分析中心
    "env_sources", "env_documents", "env_events", "cost_parameters",
    "cost_parameter_versions", "param_change_requests", "recalc_tasks",
    "scenario_runs", "strategy_profiles",
    # 选品工作台 v2
    "selection_runs", "selection_items", "selection_snapshots", "selection_offers",
    "selection_cost_models", "selection_risk_checks", "selection_decisions",
    "selection_questions",
)


def _metadata():
    import app.models  # noqa: F401 —— 注册全部模型
    from app.infrastructure.database.session import Base
    return Base.metadata


def _offline(bind) -> bool:
    return bind is None or type(bind).__name__ == "MockConnection"


def upgrade() -> None:
    md = _metadata()
    bind = op.get_bind()
    insp = None if _offline(bind) else sa.inspect(bind)
    existing = set() if insp is None else set(insp.get_table_names())
    dialect = postgresql.dialect()

    wanted = [t for t in md.sorted_tables if t.name in BASELINE_TABLES]
    for table in wanted:
        if table.name in existing:
            continue          # 老库已有这张表（create_all 建的），跳过
        op.execute(sa.text(str(CreateTable(table).compile(dialect=dialect))))
        for idx in sorted(table.indexes, key=lambda i: i.name or ""):
            op.execute(sa.text(str(CreateIndex(idx).compile(dialect=dialect))))


def downgrade() -> None:
    for name in reversed(BASELINE_TABLES):
        op.execute(sa.text(f'DROP TABLE IF EXISTS "{name}" CASCADE'))
