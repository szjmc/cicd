"""
供应链日销

Revision ID: 64c8e67132af
Revises: 150fda59b16b
Create Date: 2026-11-17 14:44:28.125497
"""
from alembic import context, op
import sqlalchemy as sa


revision = '64c8e67132af'
down_revision = '150fda59b16b'
branch_labels = None
depends_on = None


NC = {
    "fk": "fk_%(table_name)s_%(column_0_name)s",
    "pk": "pk_%(table_name)s",
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
}


def upgrade() -> None:
    # ### 以下由 Alembic 自动生成，请按需调整 ###
    op.create_table('suppliers',
    sa.Column('supplier_code', sa.String(length=100), nullable=False),
    sa.Column('name', sa.String(length=300), nullable=False),
    sa.Column('contact_name', sa.String(length=100), nullable=True),
    sa.Column('contact_phone', sa.String(length=100), nullable=True),
    sa.Column('contact_email', sa.String(length=200), nullable=True),
    sa.Column('lead_time_days', sa.Integer(), nullable=False),
    sa.Column('moq', sa.Integer(), nullable=False),
    sa.Column('case_pack_qty', sa.Integer(), nullable=False),
    sa.Column('monthly_capacity', sa.Integer(), nullable=False),
    sa.Column('currency', sa.String(length=10), nullable=False),
    sa.Column('payment_terms', sa.String(length=200), nullable=True),
    sa.Column('status', sa.String(length=30), nullable=False),
    sa.Column('rating', sa.Float(), nullable=True),
    sa.Column('data_source', sa.String(length=30), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('org_id', 'supplier_code', name='uq_supplier_org_code')
    )
    with op.batch_alter_table('suppliers', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_suppliers_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_suppliers_org_id'), ['org_id'], unique=False)
        batch_op.create_index('ix_suppliers_org_status', ['org_id', 'status'], unique=False)

    op.create_table('warehouses',
    sa.Column('warehouse_code', sa.String(length=100), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('region', sa.String(length=100), nullable=True),
    sa.Column('address', sa.String(length=500), nullable=True),
    sa.Column('capacity_units', sa.Integer(), nullable=False),
    sa.Column('is_default', sa.Boolean(), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('org_id', 'warehouse_code', name='uq_warehouse_org_code')
    )
    with op.batch_alter_table('warehouses', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_warehouses_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_warehouses_org_id'), ['org_id'], unique=False)

    op.create_table('order_sync_logs',
    sa.Column('source', sa.String(length=50), nullable=False),
    sa.Column('store_id', sa.Integer(), nullable=True),
    sa.Column('cursor', sa.String(length=200), nullable=True),
    sa.Column('window_start', sa.DateTime(timezone=True), nullable=True),
    sa.Column('window_end', sa.DateTime(timezone=True), nullable=True),
    sa.Column('fetched', sa.Integer(), nullable=False),
    sa.Column('inserted', sa.Integer(), nullable=False),
    sa.Column('updated', sa.Integer(), nullable=False),
    sa.Column('skipped', sa.Integer(), nullable=False),
    sa.Column('failed', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=30), nullable=False),
    sa.Column('message', sa.Text(), nullable=True),
    sa.Column('data_source', sa.String(length=30), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['store_id'], ['stores.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('order_sync_logs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_order_sync_logs_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_order_sync_logs_org_id'), ['org_id'], unique=False)
        batch_op.create_index('ix_order_sync_org_created', ['org_id', 'created_at'], unique=False)
        batch_op.create_index('ix_order_sync_org_status', ['org_id', 'status'], unique=False)

    op.create_table('sku_daily_sales',
    sa.Column('store_id', sa.Integer(), nullable=False),
    sa.Column('sku_id', sa.Integer(), nullable=False),
    sa.Column('sales_date', sa.Date(), nullable=False),
    sa.Column('gross_qty', sa.Integer(), nullable=False),
    sa.Column('return_qty', sa.Integer(), nullable=False),
    sa.Column('net_qty', sa.Integer(), nullable=False),
    sa.Column('gross_revenue', sa.Float(), nullable=False),
    sa.Column('net_revenue', sa.Float(), nullable=False),
    sa.Column('currency', sa.String(length=10), nullable=False),
    sa.Column('stockout_flag', sa.Boolean(), nullable=False),
    sa.Column('promotion_flag', sa.Boolean(), nullable=False),
    sa.Column('price', sa.Float(), nullable=True),
    sa.Column('quality_flag', sa.String(length=30), nullable=False),
    sa.Column('is_outlier', sa.Boolean(), nullable=False),
    sa.Column('data_version', sa.String(length=64), nullable=True),
    sa.Column('data_source', sa.String(length=30), nullable=False),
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
    sa.UniqueConstraint('org_id', 'store_id', 'sku_id', 'sales_date', name='uq_daily_sales_org_store_sku_date')
    )
    with op.batch_alter_table('sku_daily_sales', schema=None) as batch_op:
        batch_op.create_index('ix_daily_sales_org_date', ['org_id', 'sales_date'], unique=False)
        batch_op.create_index('ix_daily_sales_org_sku_date', ['org_id', 'sku_id', 'sales_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_sku_daily_sales_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_sku_daily_sales_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_sku_daily_sales_sales_date'), ['sales_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_sku_daily_sales_sku_id'), ['sku_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_sku_daily_sales_store_id'), ['store_id'], unique=False)

    op.create_table('supplier_skus',
    sa.Column('supplier_id', sa.Integer(), nullable=False),
    sa.Column('sku_id', sa.Integer(), nullable=False),
    sa.Column('unit_cost', sa.Float(), nullable=False),
    sa.Column('currency', sa.String(length=10), nullable=False),
    sa.Column('moq', sa.Integer(), nullable=False),
    sa.Column('case_pack_qty', sa.Integer(), nullable=False),
    sa.Column('lead_time_days', sa.Integer(), nullable=False),
    sa.Column('is_primary', sa.Boolean(), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['sku_id'], ['product_skus.id'], ),
    sa.ForeignKeyConstraint(['supplier_id'], ['suppliers.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('org_id', 'supplier_id', 'sku_id', name='uq_supplier_sku')
    )
    with op.batch_alter_table('supplier_skus', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_supplier_skus_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_supplier_skus_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_supplier_skus_sku_id'), ['sku_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_supplier_skus_supplier_id'), ['supplier_id'], unique=False)

    op.create_table('inbound_records',
    sa.Column('purchase_order_id', sa.Integer(), nullable=False),
    sa.Column('sku_id', sa.Integer(), nullable=True),
    sa.Column('received_qty', sa.Integer(), nullable=False),
    sa.Column('rejected_qty', sa.Integer(), nullable=False),
    sa.Column('inspection_object_id', sa.Integer(), nullable=True),
    sa.Column('inspection_note', sa.Text(), nullable=True),
    sa.Column('received_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['inspection_object_id'], ['storage_objects.id'], ),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['purchase_order_id'], ['purchase_orders.id'], ),
    sa.ForeignKeyConstraint(['sku_id'], ['product_skus.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('inbound_records', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_inbound_records_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_inbound_records_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_inbound_records_purchase_order_id'), ['purchase_order_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_inbound_records_sku_id'), ['sku_id'], unique=False)

    op.create_table('purchase_order_items',
    sa.Column('purchase_order_id', sa.Integer(), nullable=False),
    sa.Column('sku_id', sa.Integer(), nullable=False),
    sa.Column('quantity', sa.Integer(), nullable=False),
    sa.Column('unit_cost', sa.Float(), nullable=False),
    sa.Column('amount', sa.Float(), nullable=False),
    sa.Column('currency', sa.String(length=10), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['purchase_order_id'], ['purchase_orders.id'], ),
    sa.ForeignKeyConstraint(['sku_id'], ['product_skus.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('purchase_order_items', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_purchase_order_items_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_purchase_order_items_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_purchase_order_items_purchase_order_id'), ['purchase_order_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_purchase_order_items_sku_id'), ['sku_id'], unique=False)

    op.add_column('content_assets',
                  sa.Column('storage_object_id', sa.Integer(), nullable=True))
    op.create_index('ix_content_assets_storage_object_id', 'content_assets',
                    ['storage_object_id'], unique=False)

    op.add_column('inventory_positions',
                  sa.Column('warehouse_id', sa.Integer(), nullable=True))
    op.add_column('inventory_positions',
                  sa.Column('version', sa.Integer(), nullable=False, server_default='1'))
    op.create_index('ix_inventory_org_warehouse', 'inventory_positions',
                    ['org_id', 'warehouse_id'], unique=False)
    op.create_index('ix_inventory_positions_warehouse_id', 'inventory_positions',
                    ['warehouse_id'], unique=False)

    op.add_column('purchase_orders', sa.Column('supplier_id', sa.Integer(), nullable=True))
    op.add_column('purchase_orders', sa.Column('evidence_object_id', sa.Integer(), nullable=True))
    op.create_index('ix_purchase_orders_supplier_id', 'purchase_orders',
                    ['supplier_id'], unique=False)

    op.add_column('replenishment_cost_cards', sa.Column('supplier_id', sa.Integer(), nullable=True))
    op.add_column('replenishment_cost_cards',
                  sa.Column('evidence_object_id', sa.Integer(), nullable=True))
    op.create_index('ix_replenishment_cost_cards_supplier_id', 'replenishment_cost_cards',
                    ['supplier_id'], unique=False)


    # ---- 数据回填：为每个组织补默认仓库 -------------------
    # offline (--sql) 模式拿不到连接，跳过数据回填，但 DDL 照常渲染。
    conn = None if context.is_offline_mode() else op.get_bind()
    orgs = [] if conn is None else conn.execute(sa.text("SELECT id FROM organizations")).fetchall()
    if conn is None:
        op.execute("-- skipped default-warehouse backfill (offline mode)")
    for (org_id,) in orgs:
        existing = conn.execute(sa.text(
            "SELECT id FROM warehouses WHERE org_id = :org LIMIT 1"), {"org": org_id}).fetchone()
        if existing:
            warehouse_id = existing[0]
        else:
            conn.execute(sa.text(
                "INSERT INTO warehouses (org_id, warehouse_code, name, region, capacity_units, "
                " is_default, is_active, created_at, updated_at) "
                "VALUES (:org, 'WH-DEFAULT', '默认仓（迁移自动创建）', 'CN', 100000, :flag, 1, "
                " CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"),
                {"org": org_id, "flag": True})
            warehouse_id = conn.execute(sa.text(
                "SELECT id FROM warehouses WHERE org_id = :org ORDER BY id DESC LIMIT 1"),
                {"org": org_id}).fetchone()[0]
        conn.execute(sa.text(
            "UPDATE inventory_positions SET warehouse_id = :wh "
            "WHERE org_id = :org AND warehouse_id IS NULL"),
            {"wh": warehouse_id, "org": org_id})

    # ---- 命名规范（D-1）：把 product_skus 以 `skus` 视图对外 -----------
    op.execute("CREATE VIEW skus AS SELECT * FROM product_skus")
    # ### Alembic 自动生成结束 ###



def downgrade() -> None:
    # ### 以下由 Alembic 自动生成，请按需调整 ###
    op.execute("DROP VIEW IF EXISTS skus")
    with op.batch_alter_table('replenishment_cost_cards', schema=None) as batch_op:
        # 警告：约束名称为 None；该指令将失败，
        # 已渲染。请补一个名称，或遵循命名约定；见
        # https://alembic.sqlalchemy.org/en/latest/naming.html（命名约定文档）
        # 警告：约束名称为 None；该指令将失败，
        # 已渲染。请补一个名称，或遵循命名约定；见
        # https://alembic.sqlalchemy.org/en/latest/naming.html（命名约定文档）
        batch_op.drop_index(batch_op.f('ix_replenishment_cost_cards_supplier_id'))
        batch_op.drop_column('evidence_object_id')
        batch_op.drop_column('supplier_id')

    with op.batch_alter_table('purchase_orders', schema=None) as batch_op:
        # 警告：约束名称为 None；该指令将失败，
        # 已渲染。请补一个名称，或遵循命名约定；见
        # https://alembic.sqlalchemy.org/en/latest/naming.html（命名约定文档）
        # 警告：约束名称为 None；该指令将失败，
        # 已渲染。请补一个名称，或遵循命名约定；见
        # https://alembic.sqlalchemy.org/en/latest/naming.html（命名约定文档）
        batch_op.drop_index(batch_op.f('ix_purchase_orders_supplier_id'))
        batch_op.drop_column('evidence_object_id')
        batch_op.drop_column('supplier_id')

    with op.batch_alter_table('inventory_positions', schema=None) as batch_op:
        # 警告：约束名称为 None；该指令将失败，
        # 已渲染。请补一个名称，或遵循命名约定；见
        # https://alembic.sqlalchemy.org/en/latest/naming.html（命名约定文档）
        batch_op.drop_index(batch_op.f('ix_inventory_positions_warehouse_id'))
        batch_op.drop_index('ix_inventory_org_warehouse')
        batch_op.drop_column('version')
        batch_op.drop_column('warehouse_id')

    with op.batch_alter_table('content_assets', schema=None) as batch_op:
        # 警告：约束名称为 None；该指令将失败，
        # 已渲染。请补一个名称，或遵循命名约定；见
        # https://alembic.sqlalchemy.org/en/latest/naming.html（命名约定文档）
        batch_op.drop_index(batch_op.f('ix_content_assets_storage_object_id'))
        batch_op.drop_column('storage_object_id')

    with op.batch_alter_table('purchase_order_items', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_purchase_order_items_sku_id'))
        batch_op.drop_index(batch_op.f('ix_purchase_order_items_purchase_order_id'))
        batch_op.drop_index(batch_op.f('ix_purchase_order_items_org_id'))
        batch_op.drop_index(batch_op.f('ix_purchase_order_items_id'))

    op.drop_table('purchase_order_items')
    with op.batch_alter_table('inbound_records', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_inbound_records_sku_id'))
        batch_op.drop_index(batch_op.f('ix_inbound_records_purchase_order_id'))
        batch_op.drop_index(batch_op.f('ix_inbound_records_org_id'))
        batch_op.drop_index(batch_op.f('ix_inbound_records_id'))

    op.drop_table('inbound_records')
    with op.batch_alter_table('supplier_skus', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_supplier_skus_supplier_id'))
        batch_op.drop_index(batch_op.f('ix_supplier_skus_sku_id'))
        batch_op.drop_index(batch_op.f('ix_supplier_skus_org_id'))
        batch_op.drop_index(batch_op.f('ix_supplier_skus_id'))

    op.drop_table('supplier_skus')
    with op.batch_alter_table('sku_daily_sales', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_sku_daily_sales_store_id'))
        batch_op.drop_index(batch_op.f('ix_sku_daily_sales_sku_id'))
        batch_op.drop_index(batch_op.f('ix_sku_daily_sales_sales_date'))
        batch_op.drop_index(batch_op.f('ix_sku_daily_sales_org_id'))
        batch_op.drop_index(batch_op.f('ix_sku_daily_sales_id'))
        batch_op.drop_index('ix_daily_sales_org_sku_date')
        batch_op.drop_index('ix_daily_sales_org_date')

    op.drop_table('sku_daily_sales')
    with op.batch_alter_table('order_sync_logs', schema=None) as batch_op:
        batch_op.drop_index('ix_order_sync_org_status')
        batch_op.drop_index('ix_order_sync_org_created')
        batch_op.drop_index(batch_op.f('ix_order_sync_logs_org_id'))
        batch_op.drop_index(batch_op.f('ix_order_sync_logs_id'))

    op.drop_table('order_sync_logs')
    with op.batch_alter_table('warehouses', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_warehouses_org_id'))
        batch_op.drop_index(batch_op.f('ix_warehouses_id'))

    op.drop_table('warehouses')
    with op.batch_alter_table('suppliers', schema=None) as batch_op:
        batch_op.drop_index('ix_suppliers_org_status')
        batch_op.drop_index(batch_op.f('ix_suppliers_org_id'))
        batch_op.drop_index(batch_op.f('ix_suppliers_id'))

    op.drop_table('suppliers')
    # ### Alembic 自动生成结束 ###
