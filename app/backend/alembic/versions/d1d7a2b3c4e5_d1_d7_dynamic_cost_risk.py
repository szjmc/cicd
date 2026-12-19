"""D1–D7 动态成本与风险决策规则：16 张新表 + env_events / recalc_tasks 加列

Revision ID: d1d7a2b3c4e5
Revises: 7b1c9a24d6f1
Create Date: 2026-11-19

设计约定（不删表、不重建、不覆盖已有业务数据）：

1. **只做增量**：`create_table` + `add_column`，不改动任何既有列的类型；
   存量数据零迁移风险，`downgrade()` 只删本迁移新增的对象。
2. **幂等守卫**：仓库历史库是用 `create_all()` 建的，某些环境里表可能已由
   SQLAlchemy 先行创建；本脚本用 inspector 判断存在性，已存在则跳过，
   保证「迁移可重复执行且不报错」。
3. **回填先行**：`env_events` 新列先加可空列，再由 `_backfill_env_events()`
   按既有 `claim_type` + `status` 推导 `event_state`，最后置 NOT NULL 的列
   （本迁移只对 `require_second_source` / `second_source_ok` 置默认值，
   其余保持可空——历史事件确实缺少这些信息，编造默认值等于造假）。
4. **金额类型**：所有新表金额 `NUMERIC(18,6)`、汇率 `NUMERIC(18,8)`，不用 FLOAT。
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "d1d7a2b3c4e5"
down_revision = "c3b8d0e1a4f6"  # 基线：环境动态中心 + 选品 17 张表
branch_labels = None
depends_on = None

AMOUNT = sa.Numeric(18, 6)
RATE = sa.Numeric(18, 8)
JSONT = sa.JSON().with_variant(JSONB(), "postgresql")

#: 本迁移新增的表（downgrade 按倒序删除）
NEW_TABLES = [
    "env_event_sources", "env_event_versions", "env_event_approvals",
    "duty_rules", "product_customs_profiles", "duty_calculations", "credibility_rules",
    "supplier_quote_history", "supplier_quote_reviews", "scenario_profiles",
    "rd_projects", "product_rd_cost_items", "product_amortization_records",
    "exchange_rate_history", "product_cost_snapshots", "product_profit_snapshots",
]

ENV_EVENT_COLUMNS = [
    ("event_state", sa.String(30)),
    ("event_approval_status", sa.String(30)),
    ("source_tier", sa.String(4)),
    ("credibility_breakdown", JSONT),
    ("verification_gaps", JSONT),
    ("require_second_source", sa.Boolean()),
    ("second_source_ok", sa.Boolean()),
    ("policy_json", JSONT),
    ("applicable_ok", sa.Boolean()),
    ("applicable_note", sa.Text()),
    ("verified_at", sa.DateTime(timezone=True)),
    ("approved_by", sa.Integer()),
    ("approved_at", sa.DateTime(timezone=True)),
    ("state_changed_at", sa.DateTime(timezone=True)),
    ("version", sa.Integer()),
]

RECALC_COLUMNS = [
    ("event_type", sa.String(60)),
    ("event_key", sa.String(200)),
    ("mode", sa.String(20)),
    ("async_task_id", sa.Integer()),
    ("affected_product_ids", JSONT),
    ("idempotency_hit", sa.Boolean()),
    ("paused_at", sa.DateTime(timezone=True)),
    ("attempts", sa.Integer()),
]


def _insp():
    """反射连接；``alembic upgrade head --sql``（离线模式）没有真连接，返回 None。

    离线模式要能生成完整 DDL（部署时会先产出 SQL 再执行），因此把「存在性判断」
    降级为「假定全新库」——全量 emit，重复执行由 online 模式的 inspector 兜住。
    """
    bind = op.get_bind()
    if bind is None or type(bind).__name__ == "MockConnection":
        return None
    return sa.inspect(bind)


def _has_table(name: str) -> bool:
    insp = _insp()
    if insp is None:
        return False
    try:
        return name in insp.get_table_names()
    except Exception:  # pragma: no cover - 极端环境兜底
        return False


def _has_column(table: str, column: str) -> bool:
    insp = _insp()
    if insp is None:
        return False
    try:
        return any(c["name"] == column for c in insp.get_columns(table))
    except Exception:  # pragma: no cover
        return False


def _base_columns():
    """所有业务表统一的审计列（org_id + 时间 + 操作人）。"""
    return [
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("org_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
    ]


def upgrade() -> None:
    # ------------------------------------------------------------------ D1
    if not _has_table("env_event_sources"):
        op.create_table(
            "env_event_sources",
            *_base_columns(),
            sa.Column("event_id", sa.Integer(), sa.ForeignKey("env_events.id"), nullable=False),
            sa.Column("source_id", sa.Integer(), sa.ForeignKey("env_sources.id")),
            sa.Column("doc_id", sa.Integer(), sa.ForeignKey("env_documents.id")),
            sa.Column("role", sa.String(20), nullable=False, server_default="PRIMARY"),
            sa.Column("source_tier", sa.String(4)),
            sa.Column("independent", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("quote", sa.Text()),
            sa.Column("url", sa.String(600)),
            sa.Column("published_at", sa.DateTime(timezone=True)),
            sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.text("now()")),
            sa.Column("note", sa.Text()),
            sa.UniqueConstraint("event_id", "source_id", "url", name="uq_event_source"),
        )
        op.create_index("ix_env_event_sources_event_id", "env_event_sources", ["event_id"])

    if not _has_table("env_event_versions"):
        op.create_table(
            "env_event_versions",
            *_base_columns(),
            sa.Column("event_id", sa.Integer(), sa.ForeignKey("env_events.id"), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("snapshot", JSONT),
            sa.Column("changed_fields", JSONT),
            sa.Column("change_reason", sa.Text()),
            sa.Column("contains_test_data", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.UniqueConstraint("event_id", "version", name="uq_event_version"),
        )

    if not _has_table("env_event_approvals"):
        op.create_table(
            "env_event_approvals",
            *_base_columns(),
            sa.Column("event_id", sa.Integer(), sa.ForeignKey("env_events.id"), nullable=False),
            sa.Column("action", sa.String(20), nullable=False),
            sa.Column("from_state", sa.String(30)),
            sa.Column("to_state", sa.String(30)),
            sa.Column("from_approval_status", sa.String(30)),
            sa.Column("to_approval_status", sa.String(30)),
            sa.Column("actor_id", sa.Integer()),
            sa.Column("actor_role", sa.String(60)),
            sa.Column("reason", sa.Text()),
            sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.text("now()")),
            sa.Column("submitted_by", sa.Integer()),
            sa.Column("is_self_approval", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
        op.create_index("ix_env_event_approvals_event_id", "env_event_approvals", ["event_id"])

    # ------------------------------------------------------------------ D2
    if not _has_table("duty_rules"):
        op.create_table(
            "duty_rules",
            *_base_columns(),
            sa.Column("hs_code", sa.String(20)),
            sa.Column("origin_country", sa.String(20)),
            sa.Column("dest_country", sa.String(20), nullable=False),
            sa.Column("dest_region", sa.String(40)),
            sa.Column("duty_type", sa.String(30), nullable=False, server_default="BASE"),
            sa.Column("rate", RATE),
            sa.Column("amount_per_unit", AMOUNT),
            sa.Column("currency", sa.String(10)),
            sa.Column("basis", sa.String(40), nullable=False, server_default="CUSTOMS_VALUE"),
            sa.Column("exemption_amount", AMOUNT),
            sa.Column("exemption_currency", sa.String(10)),
            sa.Column("is_exempt", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("calc_order", sa.Integer(), nullable=False, server_default="100"),
            sa.Column("conditions", JSONT),
            sa.Column("policy_title", sa.String(400)),
            sa.Column("policy_url", sa.String(600)),
            sa.Column("source_id", sa.Integer(), sa.ForeignKey("env_sources.id")),
            sa.Column("event_id", sa.Integer(), sa.ForeignKey("env_events.id")),
            sa.Column("effective_from", sa.Date()),
            sa.Column("effective_to", sa.Date()),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("status", sa.String(20), nullable=False, server_default="DRAFT"),
            sa.Column("superseded_by", sa.Integer()),
            sa.Column("approved_by", sa.Integer()),
            sa.Column("approved_at", sa.DateTime(timezone=True)),
            sa.Column("contains_test_data", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("data_source", sa.String(30), nullable=False, server_default="TEST"),
        )
        op.create_index("ix_duty_rules_hs", "duty_rules", ["hs_code", "dest_country", "status"])
        op.create_index("ix_duty_rules_lookup", "duty_rules",
                        ["dest_country", "origin_country", "status"])

    if not _has_table("product_customs_profiles"):
        op.create_table(
            "product_customs_profiles",
            *_base_columns(),
            sa.Column("item_id", sa.Integer(), sa.ForeignKey("selection_items.id")),
            sa.Column("asin", sa.String(30)),
            sa.Column("hs_code", sa.String(20)),
            sa.Column("hs_confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("hs_source", sa.String(200)),
            sa.Column("origin_country", sa.String(20)),
            sa.Column("dest_country", sa.String(20), nullable=False),
            sa.Column("declared_value", AMOUNT),
            sa.Column("currency", sa.String(10), nullable=False, server_default="CNY"),
            sa.Column("incoterm", sa.String(20)),
            sa.Column("weight_kg", AMOUNT),
            sa.Column("note", sa.Text()),
            sa.UniqueConstraint("item_id", "dest_country", name="uq_customs_item_dest"),
        )

    if not _has_table("duty_calculations"):
        op.create_table(
            "duty_calculations",
            *_base_columns(),
            sa.Column("item_id", sa.Integer(), sa.ForeignKey("selection_items.id")),
            sa.Column("asin", sa.String(30)),
            sa.Column("hs_code", sa.String(20)),
            sa.Column("origin_country", sa.String(20)),
            sa.Column("dest_country", sa.String(30), nullable=False),
            sa.Column("declared_value", AMOUNT),
            sa.Column("declared_currency", sa.String(10)),
            sa.Column("duty_amount", AMOUNT),
            sa.Column("other_tax_amount", AMOUNT),
            sa.Column("total_tax", AMOUNT),
            sa.Column("landed_cost", AMOUNT),
            sa.Column("landed_currency", sa.String(10)),
            sa.Column("rule_ids", JSONT),
            sa.Column("rule_versions", JSONT),
            sa.Column("breakdown", JSONT),
            sa.Column("rule_version", sa.String(60)),
            sa.Column("model_version", sa.String(60)),
            sa.Column("status", sa.String(30), nullable=False, server_default="OK"),
            sa.Column("status_note", sa.Text()),
            sa.Column("mode", sa.String(20), nullable=False, server_default="ACTUAL"),
            sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.text("now()")),
            sa.Column("computed_by", sa.Integer()),
            sa.Column("contains_test_data", sa.Boolean(), nullable=False, server_default=sa.true()),
        )
        op.create_index("ix_duty_calc_item", "duty_calculations", ["item_id", "mode"])

    # ------------------------------------------------------------------ D3
    if not _has_table("credibility_rules"):
        op.create_table(
            "credibility_rules",
            *_base_columns(),
            sa.Column("scope", sa.String(20), nullable=False, server_default="GLOBAL"),
            sa.Column("scope_key", sa.String(60)),
            sa.Column("gate", RATE, nullable=False),
            sa.Column("notice_level", RATE),
            sa.Column("second_source_required", sa.Boolean(), nullable=False,
                      server_default=sa.false()),
            sa.Column("approval_required", sa.Boolean(), nullable=False,
                      server_default=sa.true()),
            sa.Column("effective_from", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.text("now()")),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("reason", sa.Text()),
            sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
            sa.Column("superseded_by", sa.Integer()),
            sa.Column("changed_by", sa.Integer()),
            sa.Column("contains_test_data", sa.Boolean(), nullable=False, server_default=sa.true()),
        )
        op.create_index("ix_cred_scope", "credibility_rules", ["scope", "scope_key", "status"])

    # ------------------------------------------------------------------ D4
    if not _has_table("supplier_quote_history"):
        op.create_table(
            "supplier_quote_history",
            *_base_columns(),
            sa.Column("item_id", sa.Integer(), sa.ForeignKey("selection_items.id")),
            sa.Column("asin", sa.String(30)),
            sa.Column("supplier_id", sa.Integer(), sa.ForeignKey("suppliers.id")),
            sa.Column("supplier_name", sa.String(300)),
            sa.Column("offer_id", sa.Integer(), sa.ForeignKey("selection_offers.id")),
            sa.Column("product_identity", sa.String(300)),
            sa.Column("spec", sa.String(300)),
            sa.Column("material", sa.String(200)),
            sa.Column("dimensions", sa.String(200)),
            sa.Column("weight_kg", AMOUNT),
            sa.Column("set_pieces", sa.Integer()),
            sa.Column("purchase_qty", sa.Integer()),
            sa.Column("moq", sa.Integer()),
            sa.Column("price_unit", sa.String(50)),
            sa.Column("currency", sa.String(10), nullable=False, server_default="CNY"),
            sa.Column("quoted_at", sa.DateTime(timezone=True)),
            sa.Column("tax_included", sa.Boolean()),
            sa.Column("freight_included", sa.Boolean()),
            sa.Column("quote_amount", AMOUNT),
            sa.Column("fx_to_cny", RATE),
            sa.Column("normalized_unit_price", AMOUNT),
            sa.Column("normalization", JSONT),
            sa.Column("comparable", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("incomparable_reason", sa.String(200)),
            sa.Column("raw_payload", JSONT),
            sa.Column("source_id", sa.Integer(), sa.ForeignKey("env_sources.id")),
            sa.Column("captured_by", sa.Integer()),
            sa.Column("contains_test_data", sa.Boolean(), nullable=False, server_default=sa.true()),
        )
        op.create_index("ix_quote_hist_item", "supplier_quote_history",
                        ["item_id", "quoted_at"])

    if not _has_table("supplier_quote_reviews"):
        op.create_table(
            "supplier_quote_reviews",
            *_base_columns(),
            sa.Column("quote_id", sa.Integer(), sa.ForeignKey("supplier_quote_history.id"),
                      nullable=False),
            sa.Column("item_id", sa.Integer(), sa.ForeignKey("selection_items.id")),
            sa.Column("baseline_quote_id", sa.Integer(),
                      sa.ForeignKey("supplier_quote_history.id")),
            sa.Column("baseline_price", AMOUNT),
            sa.Column("new_price", AMOUNT),
            sa.Column("deviation_rate", RATE),
            sa.Column("level", sa.String(20), nullable=False, server_default="NORMAL"),
            sa.Column("threshold_used", JSONT),
            sa.Column("reason_code", sa.String(40)),
            sa.Column("reason_note", sa.Text()),
            sa.Column("review_status", sa.String(20), nullable=False, server_default="PENDING"),
            sa.Column("reviewer_id", sa.Integer()),
            sa.Column("reviewed_at", sa.DateTime(timezone=True)),
            sa.Column("review_note", sa.Text()),
            sa.Column("applied_param_id", sa.Integer(), sa.ForeignKey("cost_parameters.id")),
            sa.Column("applied_at", sa.DateTime(timezone=True)),
            sa.Column("recalc_task_id", sa.Integer(), sa.ForeignKey("recalc_tasks.id")),
            sa.Column("needs_manual_check", sa.Boolean(), nullable=False,
                      server_default=sa.false()),
            sa.Column("contains_test_data", sa.Boolean(), nullable=False, server_default=sa.true()),
        )
        op.create_index("ix_quote_review_quote", "supplier_quote_reviews", ["quote_id"])

    # ------------------------------------------------------------------ D5
    if not _has_table("scenario_profiles"):
        op.create_table(
            "scenario_profiles",
            *_base_columns(),
            sa.Column("name", sa.String(20), nullable=False),
            sa.Column("label", sa.String(60)),
            sa.Column("business_line", sa.String(20), nullable=False, server_default="SELECTION"),
            sa.Column("params", JSONT),
            sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("effective_from", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.text("now()")),
            sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
            sa.Column("reason", sa.Text()),
            sa.Column("changed_by", sa.Integer()),
            sa.Column("contains_test_data", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.UniqueConstraint("business_line", "name", "version", name="uq_scenario_ver"),
        )

    # ------------------------------------------------------------------ D6
    if not _has_table("rd_projects"):
        op.create_table(
            "rd_projects",
            *_base_columns(),
            sa.Column("project_code", sa.String(60), nullable=False),
            sa.Column("name", sa.String(300), nullable=False),
            sa.Column("business_line", sa.String(20), nullable=False, server_default="RND"),
            sa.Column("product_ref", sa.String(120)),
            sa.Column("linked_item_id", sa.Integer(), sa.ForeignKey("selection_items.id")),
            sa.Column("linked_product_id", sa.Integer(), sa.ForeignKey("products.id")),
            sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
            sa.Column("owner_id", sa.Integer()),
            sa.Column("target_launch_at", sa.Date()),
            sa.Column("expected_monthly_sales", sa.Integer()),
            sa.Column("planned_first_batch_qty", sa.Integer()),
            sa.Column("currency", sa.String(10), nullable=False, server_default="CNY"),
            sa.Column("terminated_at", sa.DateTime(timezone=True)),
            sa.Column("terminate_reason", sa.Text()),
            sa.Column("note", sa.Text()),
            sa.Column("contains_test_data", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.UniqueConstraint("org_id", "project_code", name="uq_rd_project_code"),
        )

    if not _has_table("product_rd_cost_items"):
        op.create_table(
            "product_rd_cost_items",
            *_base_columns(),
            sa.Column("project_id", sa.Integer(), sa.ForeignKey("rd_projects.id"), nullable=False),
            sa.Column("cost_type", sa.String(30), nullable=False),
            sa.Column("name", sa.String(200), nullable=False),
            sa.Column("amount", AMOUNT),
            sa.Column("currency", sa.String(10), nullable=False, server_default="CNY"),
            sa.Column("incurred_at", sa.Date()),
            sa.Column("payment_status", sa.String(20), nullable=False, server_default="UNPAID"),
            sa.Column("one_time", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("amortizable", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("amortization_mode", sa.String(20)),
            sa.Column("amortization_months", sa.Integer()),
            sa.Column("first_batch_qty", sa.Integer()),
            sa.Column("supplier_name", sa.String(300)),
            sa.Column("invoice_url", sa.String(600)),
            sa.Column("source_id", sa.Integer(), sa.ForeignKey("env_sources.id")),
            sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
            sa.Column("note", sa.Text()),
            sa.Column("contains_test_data", sa.Boolean(), nullable=False, server_default=sa.true()),
        )
        op.create_index("ix_rd_cost_project", "product_rd_cost_items", ["project_id", "cost_type"])

    if not _has_table("product_amortization_records"):
        op.create_table(
            "product_amortization_records",
            *_base_columns(),
            sa.Column("project_id", sa.Integer(), sa.ForeignKey("rd_projects.id")),
            sa.Column("cost_item_id", sa.Integer(), sa.ForeignKey("product_rd_cost_items.id"),
                      nullable=False),
            sa.Column("item_id", sa.Integer(), sa.ForeignKey("selection_items.id")),
            sa.Column("mode", sa.String(20), nullable=False),
            sa.Column("period_key", sa.String(30), nullable=False),
            sa.Column("base_qty", sa.Numeric(18, 2)),
            sa.Column("monthly_sales_used", sa.Numeric(18, 2)),
            sa.Column("months_used", sa.Integer()),
            sa.Column("amortized_amount", AMOUNT),
            sa.Column("cumulative_amount", AMOUNT),
            sa.Column("remaining_amount", AMOUNT),
            sa.Column("currency", sa.String(10), nullable=False, server_default="CNY"),
            sa.Column("unit_amortized_cost", AMOUNT),
            sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("status", sa.String(20), nullable=False, server_default="OK"),
            sa.Column("note", sa.Text()),
            sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.text("now()")),
            sa.Column("model_version", sa.String(60)),
            sa.UniqueConstraint("cost_item_id", "period_key", "mode", name="uq_amort_item_period"),
        )
        op.create_index("ix_amort_item", "product_amortization_records", ["item_id", "period_key"])

    # ------------------------------------------------------------------ D7
    if not _has_table("exchange_rate_history"):
        op.create_table(
            "exchange_rate_history",
            *_base_columns(),
            sa.Column("base_ccy", sa.String(10), nullable=False),
            sa.Column("quote_ccy", sa.String(10), nullable=False),
            sa.Column("rate", RATE, nullable=False),
            sa.Column("rate_type", sa.String(30), nullable=False, server_default="SPOT"),
            sa.Column("source", sa.String(30), nullable=False, server_default="MANUAL"),
            sa.Column("source_detail", sa.String(300)),
            sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.text("now()")),
            sa.Column("effective_at", sa.DateTime(timezone=True)),
            sa.Column("status", sa.String(20), nullable=False, server_default="VALID"),
            sa.Column("status_note", sa.Text()),
            sa.Column("prev_rate", RATE),
            sa.Column("change_rate", RATE),
            sa.Column("raw_payload", JSONT),
            sa.Column("fetch_task_id", sa.Integer()),
            sa.Column("contains_test_data", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.UniqueConstraint("base_ccy", "quote_ccy", "collected_at", "source",
                                name="uq_fx_point"),
        )
        op.create_index("ix_fx_pair", "exchange_rate_history",
                        ["base_ccy", "quote_ccy", "collected_at"])

    # ------------------------------------------------------- 快照（统一重算）
    if not _has_table("product_cost_snapshots"):
        op.create_table(
            "product_cost_snapshots",
            *_base_columns(),
            sa.Column("item_id", sa.Integer(), sa.ForeignKey("selection_items.id")),
            sa.Column("asin", sa.String(30)),
            sa.Column("mode", sa.String(20), nullable=False, server_default="ACTUAL"),
            sa.Column("currency", sa.String(10), nullable=False, server_default="CNY"),
            sa.Column("purchase_cost", AMOUNT),
            sa.Column("first_leg_cost", AMOUNT),
            sa.Column("last_leg_cost", AMOUNT),
            sa.Column("fulfillment_cost", AMOUNT),
            sa.Column("storage_cost", AMOUNT),
            sa.Column("customs_duty", AMOUNT),
            sa.Column("clearance_fee", AMOUNT),
            sa.Column("other_cost", AMOUNT),
            sa.Column("amortized_rd_cost", AMOUNT),
            sa.Column("total_cost", AMOUNT),
            sa.Column("breakdown", JSONT),
            sa.Column("param_versions", JSONT),
            sa.Column("duty_calc_id", sa.Integer(), sa.ForeignKey("duty_calculations.id")),
            sa.Column("trigger_type", sa.String(40)),
            sa.Column("trigger_id", sa.Integer()),
            sa.Column("recalc_task_id", sa.Integer(), sa.ForeignKey("recalc_tasks.id")),
            sa.Column("model_version", sa.String(60)),
            sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("snapshot_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.text("now()")),
            sa.Column("contains_test_data", sa.Boolean(), nullable=False, server_default=sa.true()),
        )
        op.create_index("ix_cost_snap_item_mode", "product_cost_snapshots",
                        ["item_id", "mode", "is_current"])

    if not _has_table("product_profit_snapshots"):
        op.create_table(
            "product_profit_snapshots",
            *_base_columns(),
            sa.Column("item_id", sa.Integer(), sa.ForeignKey("selection_items.id")),
            sa.Column("asin", sa.String(30)),
            sa.Column("mode", sa.String(20), nullable=False, server_default="ACTUAL"),
            sa.Column("scenario", sa.String(20), nullable=False, server_default="BASELINE"),
            sa.Column("currency", sa.String(10), nullable=False, server_default="CNY"),
            sa.Column("price", AMOUNT),
            sa.Column("unit_cost", AMOUNT),
            sa.Column("total_cost", AMOUNT),
            sa.Column("gross_profit", AMOUNT),
            sa.Column("net_profit", AMOUNT),
            sa.Column("net_margin", RATE),
            sa.Column("contribution_margin", RATE),
            sa.Column("break_even_price", AMOUNT),
            sa.Column("break_even_qty", sa.Numeric(18, 2)),
            sa.Column("risk_level", sa.String(20)),
            sa.Column("recommendation", sa.String(200)),
            sa.Column("cost_snapshot_id", sa.Integer(),
                      sa.ForeignKey("product_cost_snapshots.id")),
            sa.Column("trigger_type", sa.String(40)),
            sa.Column("trigger_id", sa.Integer()),
            sa.Column("recalc_task_id", sa.Integer(), sa.ForeignKey("recalc_tasks.id")),
            sa.Column("model_version", sa.String(60)),
            sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("snapshot_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.text("now()")),
            sa.Column("contains_test_data", sa.Boolean(), nullable=False, server_default=sa.true()),
        )
        op.create_index("ix_profit_snap_item", "product_profit_snapshots",
                        ["item_id", "mode", "scenario", "is_current"])

    # ------------------------------------------------- 既有表加列（env_events）
    for name, coltype in ENV_EVENT_COLUMNS:
        if not _has_column("env_events", name):
            op.add_column("env_events", sa.Column(name, coltype, nullable=True))
    # 两个布尔列带默认值，服务层空值也能安全判断
    for name in ("require_second_source", "second_source_ok"):
        op.execute(f"UPDATE env_events SET {name} = false WHERE {name} IS NULL")
        op.alter_column("env_events", name, nullable=False, server_default=sa.false())
    op.execute("UPDATE env_events SET version = 1 WHERE version IS NULL")
    op.alter_column("env_events", "version", nullable=False, server_default="1")
    _backfill_env_events()

    # ------------------------------------------------- 既有表加列（recalc_tasks）
    for name, coltype in RECALC_COLUMNS:
        if not _has_column("recalc_tasks", name):
            op.add_column("recalc_tasks", sa.Column(name, coltype, nullable=True))
    op.execute("UPDATE recalc_tasks SET mode = 'ACTUAL' WHERE mode IS NULL")
    op.execute("UPDATE recalc_tasks SET idempotency_hit = false WHERE idempotency_hit IS NULL")
    op.execute("UPDATE recalc_tasks SET attempts = 0 WHERE attempts IS NULL")
    # 幂等键唯一（含 NULL 允许重复，历史任务不回填假键）
    insp = _insp()
    idx_names = set() if insp is None else {i["name"] for i in insp.get_indexes("recalc_tasks")}
    if "uq_recalc_event_key" not in idx_names:
        op.create_index("uq_recalc_event_key", "recalc_tasks", ["event_key"], unique=True)
    if not _has_column("recalc_tasks", "mode"):
        op.alter_column("recalc_tasks", "mode", nullable=False, server_default="ACTUAL")


def _backfill_env_events() -> None:
    """按既有 claim_type + status 推导事件事实状态（不编造，推不出的置 NULL 待人工）。"""
    bind = op.get_bind()
    # 已拒绝
    bind.execute(sa.text(
        "UPDATE env_events SET event_state='REJECTED' "
        "WHERE event_state IS NULL AND status='REJECTED'"))
    # 纯预测（claim_type=FORECAST 或被标 FORECAST_ONLY）
    bind.execute(sa.text(
        "UPDATE env_events SET event_state='FORECAST' "
        "WHERE event_state IS NULL AND (claim_type='FORECAST' OR status='FORECAST_ONLY')"))
    # 未证实 → 待核实
    bind.execute(sa.text(
        "UPDATE env_events SET event_state='PENDING_VERIFICATION' "
        "WHERE event_state IS NULL AND (claim_type='UNVERIFIED' OR claim_type='OPINION')"))
    # 事实类 → ACTUAL（审批状态一律从 PENDING_APPROVAL 起，历史未审批的不假装已批）
    bind.execute(sa.text(
        "UPDATE env_events SET event_state='ACTUAL' "
        "WHERE event_state IS NULL AND claim_type='FACT'"))
    bind.execute(sa.text(
        "UPDATE env_events SET event_approval_status='PENDING_APPROVAL' "
        "WHERE event_approval_status IS NULL AND event_state='ACTUAL'"))
    # 来源等级由 is_official 推导：官方=S1，其余=S3（默认只做预测/需交叉验证）
    bind.execute(sa.text(
        "UPDATE env_events e SET source_tier = CASE WHEN s.is_official THEN 'S1' ELSE 'S3' END "
        "FROM env_sources s WHERE e.source_id = s.id AND e.source_tier IS NULL"))
    # 有生效区间已过的标记过期（仅对已 ACTUAL 且无有效期末的保持原样）
    bind.execute(sa.text(
        "UPDATE env_events SET event_state='EXPIRED' "
        "WHERE event_state='ACTUAL' AND effective_to IS NOT NULL AND effective_to < CURRENT_DATE"))
    bind.execute(sa.text(
        "UPDATE env_events SET state_changed_at = now() WHERE state_changed_at IS NULL"))


def downgrade() -> None:
    # 先去索引/列，再删表；顺序与 upgrade 相反
    op.execute("DROP INDEX IF EXISTS uq_recalc_event_key")
    for name, _ in RECALC_COLUMNS:
        if _has_column("recalc_tasks", name):
            op.drop_column("recalc_tasks", name)
    for name, _ in ENV_EVENT_COLUMNS:
        if _has_column("env_events", name):
            op.drop_column("env_events", name)
    for table in reversed(NEW_TABLES):
        if _has_table(table):
            op.drop_table(table)
