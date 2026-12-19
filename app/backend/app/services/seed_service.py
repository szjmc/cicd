"""初始数据种子。所有示例业务数据都显式标注为 MOCK。"""
import random
from decimal import Decimal
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.services import seed_identity
from app.services.menu_permission_catalog import (
    permission_specs as menu_permission_specs,
    ui_codes_for_api_permissions,
)
from app.models import (
    Organization, User, Role, Permission, UserRole, RolePermission,
    Platform, Store, Product, ProductSku, Order, OrderItem,
    InventoryPosition, CustomerKnowledgeDocument, BiMetricDefinition,
    ForecastModelDefinition, Dashboard, DashboardCard, ReplenishmentCostCard,
    ContentWorkflow, ExternalConnection,
)
from app.models.supply import (
    Warehouse, Supplier, SupplierSku, PurchaseOrderItem, InboundRecord,
    OrderSyncLog,
)

PERMISSIONS = [
    ("system:admin", "超级管理员", "system", "admin"),
    ("system:user:manage", "用户管理", "system", "manage"),
    ("system:role:manage", "角色管理", "system", "manage"),
    ("system:audit:view", "审计日志查看", "system", "view"),
    ("dashboard:view", "驾驶舱查看", "dashboard", "view"),
    ("dashboard:manage", "驾驶舱管理", "dashboard", "manage"),
    ("dashboard:publish", "驾驶舱发布", "dashboard", "publish"),
    ("bi:query:view", "智能问数", "bi", "view"),
    ("bi:query:sql", "SQL 追踪查看", "bi", "sql"),
    ("bi:query:manage", "指标与模拟应用管理", "bi", "manage"),
    ("product:view", "商品查看", "product", "view"),
    ("product:manage", "商品管理", "product", "manage"),
    ("order:view", "订单查看", "order", "view"),
    ("inventory:view", "库存查看", "inventory", "view"),
    ("cs:console:view", "客服工作台", "cs", "view"),
    ("cs:message:send", "客服消息发送", "cs", "send"),
    ("cs:knowledge:manage", "商品知识库管理", "cs", "manage"),
    ("cs:ticket:create", "售后工单创建", "cs", "create"),
    ("cs:ticket:approve", "售后审批", "cs", "approve"),
    ("agent:customer_service", "智能客服 Agent", "agent", "use"),
    ("agent:dashboard", "BI 驾驶舱 Agent", "agent", "use"),
    ("agent:bi", "智能问数 Agent", "agent", "use"),
    ("agent:selection", "选品分析 Agent", "agent", "use"),
    ("agent:forecast", "销量预测 Agent", "agent", "use"),
    ("agent:replenishment", "智能补货 Agent", "agent", "use"),
    ("agent:content", "内容创作 Agent", "agent", "use"),
    ("selection:manage", "选品管理", "selection", "manage"),
    ("selection:review", "选品评审", "selection", "review"),
    ("forecast:manage", "预测管理", "forecast", "manage"),
    ("replenishment:manage", "补货管理", "replenishment", "manage"),
    ("replenishment:approve", "补货审批", "replenishment", "approve"),
    ("replenishment:fulfill", "采购履约", "replenishment", "fulfill"),
    ("content:manage", "内容创作", "content", "manage"),
    ("content:review", "内容审核", "content", "review"),
    ("task:view", "任务中心", "task", "view"),
    ("file:upload", "文件上传", "file", "upload"),
    ("storage:manage", "对象存储管理", "storage", "manage"),
    # —— D1–D7 动态成本与风险决策（阶段 2）：之前 `product:edit` / `product:approve`
    #    这类码根本不在权限表里，导致除 SUPER_ADMIN 外无人可用，见审查报告 F2 ——
    ("risk:event:view", "风险事件查看", "risk", "view"),
    ("risk:event:submit", "风险事件提交与核实", "risk", "submit"),
    ("risk:event:approve", "风险事件审批", "risk", "approve"),
    ("risk:credibility:manage", "可信度阈值配置", "risk", "manage"),
    ("customs:duty:view", "关税规则查看", "customs", "view"),
    ("customs:duty:manage", "关税规则维护与试算", "customs", "manage"),
    ("procurement:quote:view", "供应商报价查看", "procurement", "view"),
    ("procurement:quote:review", "供应商报价偏离审核", "procurement", "review"),
    ("finance:fx:view", "汇率查看", "finance", "view"),
    ("finance:fx:manage", "汇率维护与波动重算", "finance", "manage"),
    ("finance:rd:manage", "研发成本与摊销管理", "finance", "manage"),
    ("cost:scenario:manage", "成本情景参数配置", "cost", "manage"),
    ("cost:recalc:manage", "成本重算任务管理", "cost", "manage"),
    ("cost:snapshot:view", "成本与利润快照查看", "cost", "view"),
    # —— 全球商品数据中心（§10 权限）：读写分离，采集/导入/连接器各自独立授权 ——
    ("datahub:view", "数据中心查看", "datahub", "view"),
    ("datahub:pool:manage", "数据池与来源维护", "datahub", "manage"),
    ("datahub:dataset:manage", "数据集与版本维护", "datahub", "manage"),
    ("datahub:import:run", "文件导入执行", "datahub", "run"),
    ("datahub:connector:manage", "API/库连接器维护", "datahub", "manage"),
    ("datahub:crawl:manage", "采集任务维护", "datahub", "manage"),
    ("datahub:standard:manage", "数据标准与清洗规则", "datahub", "manage"),
    ("datahub:quality:view", "数据质量查看", "datahub", "view"),
    ("datahub:quality:fix", "异常区人工修正与重跑", "datahub", "fix"),
    ("datahub:identity:confirm", "同款匹配人工确认", "datahub", "confirm"),
    ("datahub:lineage:view", "数据血缘追溯", "datahub", "view"),
    ("datahub:permission:grant", "数据授权审批", "datahub", "grant"),
]
# 页面访问与页面内操作按钮使用独立 RBAC 码；其对应的旧 API 权限由服务端一并展开。
PERMISSIONS.extend(menu_permission_specs())

ROLES = {
    "SUPER_ADMIN": {"name": "超级管理员", "perms": [p[0] for p in PERMISSIONS]},
    "ORG_ADMIN": {"name": "组织管理员", "perms": [p[0] for p in PERMISSIONS if p[0] != "system:admin"]},
    "OPERATOR": {"name": "运营人员", "perms": [
        "dashboard:view", "dashboard:manage", "dashboard:publish", "bi:query:view", "bi:query:manage",
        "product:view", "product:manage", "order:view", "inventory:view",
        "agent:dashboard", "agent:bi", "agent:selection", "agent:forecast", "agent:replenishment",
        "selection:manage", "forecast:manage", "replenishment:manage", "task:view", "cs:console:view",
        "file:upload",
    ]},
    "CUSTOMER_SERVICE": {"name": "客服人员", "perms": [
        "cs:console:view", "cs:message:send", "cs:knowledge:manage", "cs:ticket:create",
        "product:view", "order:view", "inventory:view", "agent:customer_service", "task:view", "bi:query:view",
        "file:upload",
    ]},
    "DATA_ANALYST": {"name": "数据分析人员", "perms": [
        "dashboard:view", "bi:query:view", "bi:query:sql", "bi:query:manage", "agent:bi", "agent:dashboard",
        "agent:forecast", "forecast:manage", "order:view", "product:view", "inventory:view",
        "task:view", "system:audit:view",
    ]},
    "PURCHASER": {"name": "采购人员", "perms": [
        "inventory:view", "product:view", "replenishment:manage", "replenishment:fulfill",
        "agent:replenishment", "agent:forecast", "forecast:manage", "task:view",
        "file:upload",
    ]},
    # —— 全球数据中心三角色：治理/导入/只读分离，导入员不能改标准、不能授权 ——
    "DATA_STEWARD": {"name": "数据中心管理员", "perms": [
        "datahub:view", "datahub:pool:manage", "datahub:dataset:manage",
        "datahub:import:run", "datahub:connector:manage", "datahub:crawl:manage",
        "datahub:standard:manage", "datahub:quality:view", "datahub:quality:fix",
        "datahub:identity:confirm", "datahub:lineage:view", "datahub:permission:grant",
        "product:view", "task:view", "file:upload",
    ]},
    "IMPORT_OPERATOR": {"name": "数据导入员", "perms": [
        "datahub:view", "datahub:import:run", "datahub:quality:view",
        "datahub:lineage:view", "task:view", "file:upload",
    ]},
    "DATAHUB_VIEWER": {"name": "数据中心只读", "perms": [
        "datahub:view", "datahub:quality:view", "datahub:lineage:view", "task:view",
    ]},
    # —— D1–D7 六类角色（提示词「九、权限与审批要求」）——
    # 提交人与审批人分离：提交角色不含 `risk:event:approve`，审批角色不含 `risk:event:submit`
    "RISK_OWNER": {"name": "风控负责人", "perms": [
        "risk:event:view", "risk:event:approve", "risk:credibility:manage",
        "cost:scenario:manage", "cost:snapshot:view", "cost:recalc:manage",
        "product:view", "dashboard:view", "task:view",
    ]},
    "PROCUREMENT_OWNER": {"name": "采购负责人", "perms": [
        "procurement:quote:view", "procurement:quote:review", "risk:event:view", "risk:event:submit",
        "cost:snapshot:view", "product:view", "inventory:view", "replenishment:manage",
        "task:view", "file:upload",
    ]},
    "CUSTOMS_OWNER": {"name": "关务负责人", "perms": [
        "customs:duty:view", "customs:duty:manage", "risk:event:view", "risk:event:submit",
        "cost:snapshot:view", "product:view", "task:view", "file:upload",
    ]},
    "FINANCE_OWNER": {"name": "财务负责人", "perms": [
        "finance:fx:view", "finance:fx:manage", "finance:rd:manage",
        "cost:snapshot:view", "cost:recalc:manage", "risk:event:view",
        "product:view", "task:view", "file:upload",
    ]},
    "SELECTION_OWNER": {"name": "选品负责人", "perms": [
        "selection:manage", "selection:review", "agent:selection",
        "risk:event:view", "risk:event:submit", "cost:scenario:manage",
        "cost:snapshot:view", "procurement:quote:view", "product:view",
        "dashboard:view", "task:view",
    ]},
    "OPERATIONS": {"name": "普通运营", "perms": [
        # 只读 + 提交线索/报价，不得改全局成本规则
        "risk:event:view", "risk:event:submit", "procurement:quote:view",
        "customs:duty:view", "finance:fx:view", "cost:snapshot:view",
        "product:view", "order:view", "inventory:view", "dashboard:view", "task:view",
    ]},
    "VIEWER": {"name": "只读人员", "perms": [
        "dashboard:view", "bi:query:view", "product:view", "order:view", "inventory:view", "task:view",
    ]},
}

# 用户清单改为「身份生成器」驱动：姓名随机但确定性，超管全库只有一个（见 seed_identity）
USERS = []          # 兼容旧引用：真正的清单在 seed_identity.PRIMARY_STAFF / SECONDARY_STAFF

MODELS = [
    ("MA_7", "7日移动平均", "MOVING_AVERAGE", "1.0.0", {"window": 7}),
    ("MA_14", "14日移动平均", "MOVING_AVERAGE", "1.0.0", {"window": 14}),
    ("ES_03", "指数平滑 α=0.3", "EXP_SMOOTHING", "1.0.0", {"alpha": 0.3}),
    ("CROSTON", "Croston 间歇需求", "CROSTON", "1.0.0", {"alpha": 0.1}),
    ("LGBM", "LightGBM（需安装依赖）", "LIGHTGBM", "1.0.0", {}),
    ("PROPHET", "Prophet（需安装依赖）", "PROPHET", "1.0.0", {}),
]

METRICS = [
    ("sales_amount", "销售额", "SUM(orders.total_amount) 按订单币种分别统计，禁止跨币种直接汇总", "CNY", "revenue"),
    ("order_count", "订单数量", "COUNT(orders.id)", "单", "volume"),
    ("units_sold", "销量", "SUM(order_items.quantity)", "件", "volume"),
    ("gross_profit", "毛利", "SUM(order_items.quantity*(unit_price-cost_price))", "CNY", "profit"),
    ("inventory_on_hand", "库存数量", "SUM(inventory_positions.on_hand)", "件", "inventory"),
    ("low_stock_sku", "库存不足 SKU", "on_hand - committed < safety_stock", "个", "inventory"),
]


def seed_all(db: Session, force: bool = False, identity_seed: int | None = None) -> dict:
    if db.query(Organization).count() > 0 and not force:
        return {"seeded": False, "reason": "already seeded"}

    # ---- 组织：用身份生成器产出「像真的」公司名 + 稳定编码（确定性随机）----
    identity = seed_identity.companies(identity_seed or seed_identity.DEFAULT_SEED, 2)
    primary_org, secondary_org = identity[0], identity[1]
    org = Organization(name=primary_org["name"], code=primary_org["code"])
    db.add(org)
    db.commit()
    db.refresh(org)
    org2 = Organization(name=secondary_org["name"], code=secondary_org["code"])
    db.add(org2)
    db.commit()
    db.refresh(org2)
    plan = seed_identity.staff_plan(identity_seed or seed_identity.DEFAULT_SEED)

    perms = {}
    for code, name, resource, action in PERMISSIONS:
        p = db.query(Permission).filter(Permission.code == code).first()
        if p is None:
            p = Permission(code=code, name=name, resource=resource, action=action)
            db.add(p)
        else:
            p.name, p.resource, p.action = name, resource, action
        perms[code] = p
    db.commit()

    # ---- 角色：每个组织各一套；SUPER_ADMIN 只在主组织存在（全库唯一超管）----
    def _build_roles(target_org, include_super: bool = True) -> dict:
        made = {}
        for code, cfg in ROLES.items():
            if code == "SUPER_ADMIN" and not include_super:
                continue
            r = (db.query(Role)
                 .filter(Role.org_id == target_org.id, Role.code == code).first())
            if r is None:
                r = Role(name=cfg["name"], code=code, is_system=True, org_id=target_org.id,
                         description=cfg["name"])
                db.add(r)
                db.commit()
                db.refresh(r)
            made[code] = r
            # 角色-权限绑定同样幂等：已有绑定不重复插入。
            existing = {rp.permission_id for rp in db.query(RolePermission)
                        .filter(RolePermission.role_id == r.id).all()}
            role_codes = set(cfg["perms"])
            if code == "SUPER_ADMIN":
                role_codes.update(menu_permission_specs_row[0]
                                  for menu_permission_specs_row in menu_permission_specs())
            else:
                role_codes.update(ui_codes_for_api_permissions(role_codes))
            for pcode in role_codes:
                pid = perms[pcode].id
                if pid not in existing:
                    db.add(RolePermission(role_id=r.id, permission_id=pid))
            db.commit()
        return made

    roles = _build_roles(org)
    roles2 = _build_roles(org2, include_super=False)

    # ---- 用户：主组织 1 超管 + 1 组织管理员 + 7 个岗位；第二组织只有 1 个组织管理员 ----
    sa = plan["super_admin"]
    u = User(org_id=org.id, username=sa["username"],
             password_hash=hash_password(sa["password"]),
             display_name=sa["display_name"],
             email=f"{sa['username']}@{primary_org['code'].lower()}.example")
    db.add(u)
    db.commit()
    db.refresh(u)
    db.add(UserRole(user_id=u.id, role_id=roles[sa["role"]].id))
    db.commit()

    for person in plan["primary"]:
        staff = User(org_id=org.id, username=person["username"],
                     password_hash=hash_password(person["password"]),
                     display_name=person["display_name"],
                     email=f"{person['username']}@{primary_org['code'].lower()}.example")
        db.add(staff)
        db.commit()
        db.refresh(staff)
        db.add(UserRole(user_id=staff.id, role_id=roles[person["role"]].id))
        db.commit()

    # 第二个组织：唯一账号是组织管理员（**不是**超管，超管全库只有上面那一个）
    for person in plan["secondary"]:
        other = User(org_id=org2.id, username=person["username"],
                     password_hash=hash_password(person["password"]),
                     display_name=person["display_name"],
                     email=f"{person['username']}@{secondary_org['code'].lower()}.example")
        db.add(other)
        db.commit()
        db.refresh(other)
        db.add(UserRole(user_id=other.id, role_id=roles2[person["role"]].id))
        db.commit()

    # ---- 电商基础数据（标注 MOCK） ----
    rng = random.Random(42)
    p_amazon = Platform(org_id=org.id, name="Amazon", code="AMAZON")
    p_shopee = Platform(org_id=org.id, name="Shopee", code="SHOPEE")
    p_tiktok = Platform(org_id=org.id, name="TikTok Shop", code="TIKTOK")
    db.add_all([p_amazon, p_shopee, p_tiktok])
    db.commit()

    st1 = Store(org_id=org.id, platform_id=p_amazon.id, name="Amazon US 旗舰店", code="AMZ-US", region="US")
    st2 = Store(org_id=org.id, platform_id=p_shopee.id, name="Shopee SG 店", code="SP-SG", region="SG")
    st3 = Store(org_id=org.id, platform_id=p_tiktok.id, name="TikTok US 店", code="TT-US", region="US")
    db.add_all([st1, st2, st3])
    db.commit()
    stores = [st1, st2, st3]

    product_specs = [
        ("便携榨汁杯", "Home", 320, 899, "Amazon", "MOCK"),
        ("无线降噪耳机", "Electronics", 1200, 2999, "Amazon", "MOCK"),
        ("智能睡眠眼罩", "Health", 180, 599, "Shopee", "MOCK"),
        ("可折叠收纳箱", "Home", 90, 259, "Shopee", "MOCK"),
        ("宠物自动喂食器", "Pet", 760, 1899, "TikTok", "MOCK"),
        ("户外速干毛巾", "Sports", 60, 199, "Amazon", "MOCK"),
        ("多功能厨房剪刀", "Kitchen", 45, 159, "Shopee", "MOCK"),
        ("儿童益智积木", "Toys", 240, 699, "TikTok", "MOCK"),
    ]
    products = []
    skus = []
    for idx, (name, cat, cost, price, platform, source) in enumerate(product_specs):
        prod = Product(org_id=org.id, name=f"{name} Pro 版", brand="DemoBrand", category=cat,
                       description=f"{name}，适用于日常场景的演示商品。数据来源：{source}",
                       data_source="MOCK")
        db.add(prod)
        db.commit()
        products.append(prod)
        for v in range(1, 3):
            sku = ProductSku(org_id=org.id, product_id=prod.id, sku_code=f"SKU{1000+idx*10+v}",
                             title=f"{name} 规格{v}", cost_price=float(cost), sale_price=float(price),
                             currency="CNY")
            db.add(sku)
            skus.append(sku)
    db.commit()

    now = datetime.now(timezone.utc)
    # 最近 90 天订单
    order_seq = 0
    for day in range(90, -1, -1):
        d = now - timedelta(days=day)
        n_orders = rng.randint(6, 18)
        for _ in range(n_orders):
            order_seq += 1
            store = rng.choice(stores)
            order = Order(org_id=org.id, order_no=f"MOCK-{d.strftime('%Y%m%d')}-{order_seq:05d}",
                          platform_id=store.platform_id, store_id=store.id, status="PAID",
                          currency="CNY", ordered_at=d)
            db.add(order)
            db.flush()
            total = Decimal("0")
            for _ in range(rng.randint(1, 3)):
                sku = rng.choice(skus)
                qty = rng.randint(1, 3)
                price = Decimal(str(sku.sale_price or 0))
                total += qty * price
                db.add(OrderItem(org_id=org.id, order_id=order.id, sku_id=sku.id,
                                 product_id=sku.product_id, quantity=qty, unit_price=price,
                                 cost_price=sku.cost_price))
            order.total_amount = round(total, 2)
        if day % 20 == 0:
            db.commit()
    db.commit()

    # 库存
    for sku in skus:
        for store in stores:
            on_hand = rng.randint(0, 400)
            db.add(InventoryPosition(org_id=org.id, sku_id=sku.id, store_id=store.id,
                                     on_hand=on_hand, in_transit=rng.randint(0, 120),
                                     committed=rng.randint(0, 60), safety_stock=60))
    db.commit()

    # 仓库（规格：库存按仓库管理；store_id 为兼容而桥接）
    warehouses = []
    for code, name, region, cap, is_default in [
        ("WH-CN-01", "华南中心仓", "CN-Shenzhen", 120000, True),
        ("WH-CN-02", "华东前置仓", "CN-Ningbo", 45000, False),
    ]:
        wh = Warehouse(org_id=org.id, warehouse_code=code, name=name, region=region,
                       capacity_units=cap, is_default=is_default)
        db.add(wh)
        warehouses.append(wh)
    db.commit()
    for wh in warehouses:
        db.refresh(wh)
    default_wh = warehouses[0]
    db.query(InventoryPosition).filter(InventoryPosition.org_id == org.id,
                                       InventoryPosition.warehouse_id.is_(None)).update(
        {"warehouse_id": default_wh.id}, synchronize_session=False)
    db.commit()

    # 供应商 + 供货关系（真实业务行；成本为可配置默认值）
    suppliers = []
    for code, name, lead, moq, case_pack, capacity, cost in [
        ("SUP-SZ-001", "深圳智造电子有限公司", 15, 100, 20, 50000, 1.00),
        ("SUP-NB-002", "宁波家居用品制造厂", 25, 200, 50, 30000, 0.92),
        ("SUP-GZ-003", "广州潮流饰品供应链", 30, 150, 30, 20000, 1.08),
    ]:
        sup = Supplier(org_id=org.id, supplier_code=code, name=name, contact_name="供应商联系人",
                       contact_phone="+86-000-0000", lead_time_days=lead, moq=moq,
                       case_pack_qty=case_pack, monthly_capacity=capacity,
                       currency="CNY", status="ACTIVE", rating=4.5, data_source="INTERNAL")
        db.add(sup)
        suppliers.append(sup)
    db.commit()
    for sup in suppliers:
        db.refresh(sup)
    for index, sku in enumerate(skus):
        sup = suppliers[index % len(suppliers)]
        db.add(SupplierSku(org_id=org.id, supplier_id=sup.id, sku_id=sku.id,
                           unit_cost=round(float(sku.cost_price or 0) * 1.0, 2),
                           currency=sku.currency or "CNY", moq=sup.moq,
                           case_pack_qty=sup.case_pack_qty, lead_time_days=sup.lead_time_days,
                           is_primary=index < len(suppliers)))
    db.commit()

    # 初始订单同步账本条目 —— 每个店铺一条，MOCK 数据源显式标注
    for store in stores:
        db.add(OrderSyncLog(org_id=org.id, source="MOCK_PLATFORM", store_id=store.id,
                            cursor=f"seed-{store.id}", fetched=order_seq // len(stores),
                            inserted=order_seq // len(stores), updated=0, skipped=0, failed=0,
                            status="SUCCESS", data_source="MOCK",
                            message="初始化种子数据（MOCK 订单），非真实平台同步"))
    db.commit()

    # 知识库文档（RAG）
    kb = [
        ("退货政策说明", "我们支持收到商品后 30 天内无理由退货。商品需保持完好并附带原包装。买家需先在订单页发起退货申请，审核通过后寄回。", "POLICY"),
        ("发货时效说明", "现货商品在付款后 48 小时内发出，预售商品发货时间以商品页说明为准。物流单号会在发货后同步至订单详情。", "POLICY"),
        ("便携榨汁杯产品资料", "便携榨汁杯 Pro 版采用 USB-C 充电，容量 400ml，支持一键清洗。质保期 12 个月。使用前请确认杯盖锁紧，禁止放入超过 60 度的液体。", "PRODUCT"),
        ("无线降噪耳机产品资料", "无线降噪耳机 Pro 版支持主动降噪与通透模式，蓝牙 5.3，续航 30 小时。提供 S/M/L 三种耳塞。", "PRODUCT"),
        ("退款时效说明", "退款审核通过后，款项将在 3-5 个工作日原路退回，具体到账时间以支付渠道为准。", "POLICY"),
        ("宠物自动喂食器 FAQ", "喂食器支持 4 档定时投喂与远程控制，粮仓容量 4L，断电后保留设置。", "FAQ"),
    ]
    for title, content, doc_type in kb:
        db.add(CustomerKnowledgeDocument(org_id=org.id, title=title, content=content, doc_type=doc_type))
    db.commit()

    for code, name, formula, unit, group in METRICS:
        db.add(BiMetricDefinition(org_id=org.id, metric_code=code, metric_name=name,
                                  description=formula, formula=formula, unit=unit))
    db.commit()

    # 训练 SQL 样例：覆盖确定性规则**没有**的分组维度。
    # 问数时确定性规则优先；只有规则覆盖不到的问题才会命中这些样例，
    # 且命中的 SQL 仍然要过只读校验。
    from app.agents.business_intelligence.trained_sql import TrainedSqlError, create_example
    trained_examples = [
        ("按店铺拆分的订单量",
         "SELECT st.name AS store, COUNT(o.id) AS value FROM orders o "
         "JOIN stores st ON st.id = o.store_id WHERE o.org_id = :org_id "
         "AND o.status = 'PAID' GROUP BY st.name ORDER BY value DESC",
         "bar", "按店铺维度统计订单量（确定性规则只支持平台维度）"),
        ("按国家拆分的销售额",
         "SELECT o.currency AS currency, COUNT(o.id) AS order_count, "
         "ROUND(CAST(SUM(o.total_amount) AS DECIMAL(18,2)), 2) AS value FROM orders o "
         "WHERE o.org_id = :org_id AND o.status = 'PAID' GROUP BY o.currency "
         "ORDER BY value DESC",
         "bar", "按币种拆分销售额（不跨币种汇总）"),
        ("各商品毛利排行",
         "SELECT pr.name AS product, o.currency AS currency, "
         "ROUND(CAST(SUM(oi.quantity * (oi.unit_price - COALESCE(oi.cost_price, 0))) "
         "AS DECIMAL(18,2)), 2) AS value FROM order_items oi "
         "JOIN orders o ON o.id = oi.order_id JOIN products pr ON pr.id = oi.product_id "
         "WHERE oi.org_id = :org_id AND o.status = 'PAID' "
         "GROUP BY pr.name, o.currency ORDER BY value DESC LIMIT 20",
         "bar", "商品毛利排行（含币种维度）"),
    ]
    for question, sql, chart_type, description in trained_examples:
        try:
            create_example(db, org.id, {"question": question, "sql": sql,
                                       "chart_type": chart_type, "description": description})
        except TrainedSqlError:
            db.rollback()

    # 指标数据绑定 + 已同步的数据点。
    # 同步清单页展示「指标 / 平台 / 最新值 / 状态 / 更新时间」，所以每个指标要绑定到
    # 具体平台，并沉淀真实写入过的数据点 —— 状态栏据此显示「已同步」。
    # 这里写的是**演示数据**，来源标注为 MOCK，避免被当成真实平台回传。
    from app.agents.business_intelligence.metrics import record_point, upsert_binding
    from app.models.bi import BiMetricPoint
    base_day = datetime.now(timezone.utc).date()
    for code, name, formula, unit, group in METRICS:
        for platform, mode in (("SHOPIFY_US", "SIMULATION"), ("AMAZON_US", "REST")):
            try:
                upsert_binding(db, org.id, code, {
                    "mode": mode,
                    "endpoint": f"internal://metrics/{platform.lower()}/{code}",
                    "method": "GET",
                    "params": {"platform": platform, "metric": code},
                    "response_path": "value",
                    "schedule": "0 3 * * *",
                    "enabled": True,
                })
            except Exception:
                db.rollback()
        # 每个指标写 7 天演示数据点（幂等：同日覆盖）
        for back in range(6, -1, -1):
            day = (base_day - timedelta(days=back)).isoformat()
            existing = db.query(BiMetricPoint).filter(
                BiMetricPoint.org_id == org.id,
                BiMetricPoint.metric_code == code,
                BiMetricPoint.point_date == day).first()
            if existing:
                continue
            base = {"sales_amount": 58000.0, "order_count": 18000.0, "units_sold": 42000.0,
                    "gross_profit": 19000.0, "inventory_on_hand": 8600.0,
                    "low_stock_sku": 42.0}.get(code, 100.0)
            value = round(base * (1 + 0.012 * back), 2)
            record_point(db, org.id, code, day, value, source="MOCK")

    for code, name, mtype, ver, cfg in MODELS:
        db.add(ForecastModelDefinition(org_id=org.id, code=code, name=name, model_type=mtype,
                                       version=ver, config=cfg, is_enabled=True,
                                       description=name))
    db.commit()

    # 成本卡：给每个 SKU 建**多运输方式**的成本卡，海报承诺的五种路线都能对比。
    # 这些卡是演示数据（data_source=MOCK），路线对比会显式标注，避免当成真实报价。
    route_templates = [
        ("SEA", "海运", 30, 1.2), ("AIR", "空运", 7, 9.5), ("RAIL", "铁路", 18, 3.2),
        ("TRUCK", "卡航", 12, 5.0), ("ROAD", "公路", 10, 6.4),
    ]
    for sku in skus:
        for mode, mode_name, base_lead, base_logistics in route_templates:
            db.add(ReplenishmentCostCard(
                org_id=org.id, sku_id=sku.id,
                supplier_name=f"MOCK 供应商（{mode_name}）",
                unit_cost=sku.cost_price, currency="CNY",
                lead_time_days=max(3, base_lead + rng.randint(-2, 3)),
                moq=100,
                logistics_cost_per_unit=round(base_logistics + rng.uniform(-0.4, 0.4), 2),
                transport_mode=mode, data_source="MOCK"))
    db.commit()

    db.add(ContentWorkflow(org_id=org.id, name="商品主图工作流（MOCK）", workflow_type="IMAGE",
                           comfyui_workflow_id="mock_basic_image", is_active=True,
                           config={"steps": ["prompt", "sampler", "upscale"], "mock": True}))
    db.add(ContentWorkflow(org_id=org.id, name="商品短视频工作流（MOCK）", workflow_type="VIDEO",
                           comfyui_workflow_id="mock_basic_video", is_active=False,
                           config={"mock": True}))
    db.commit()

    db.add(ExternalConnection(org_id=org.id, name="Amazon 邮件中继", connector_type="AMAZON_EMAIL_RELAY",
                              status="NOT_CONFIGURED", config={"note": "Amazon 不提供完整收件箱读取 API"}))
    db.add(ExternalConnection(org_id=org.id, name="Shopee OpenAPI", connector_type="SHOPEE_OPENAPI",
                              status="NOT_CONFIGURED", config={}))
    db.add(ExternalConnection(org_id=org.id, name="ComfyUI 图像服务", connector_type="COMFYUI",
                              status="NOT_CONFIGURED", config={}))
    db.commit()

    # 演示驾驶舱
    dash = Dashboard(org_id=org.id, name="经营总览驾驶舱", description="示例驾驶舱（数据来自真实订单表）",
                     status="DRAFT", version=1, created_by=1)
    db.add(dash)
    db.commit()
    db.refresh(dash)
    for i, (ctype, title) in enumerate([
        ("sales_amount", "销售额"), ("order_count", "订单数量"),
        ("sales_trend", "销售趋势"), ("platform_compare", "平台销售对比"),
        ("low_stock_table", "库存预警"),
    ]):
        db.add(DashboardCard(org_id=org.id, dashboard_id=dash.id, card_type=ctype, title=title,
                             config={}, position_x=(i % 2) * 6, position_y=(i // 2) * 4, width=6, height=4))
    db.commit()

    # 为任何既有采购单补明细行（保持采购单/入库表一致）
    from app.models.replenishment import PurchaseOrder
    po_rows = db.query(PurchaseOrder).filter(PurchaseOrder.org_id == org.id).all()
    for po in po_rows:
        if po.sku_id and not db.query(PurchaseOrderItem).filter(
                PurchaseOrderItem.purchase_order_id == po.id).first():
            db.add(PurchaseOrderItem(
                org_id=org.id, purchase_order_id=po.id, sku_id=po.sku_id,
                quantity=po.quantity or 0, unit_cost=po.unit_cost or 0,
                amount=po.total_amount or 0, currency=po.currency or "CNY"))
            db.add(InboundRecord(org_id=org.id, purchase_order_id=po.id, sku_id=po.sku_id,
                                 received_qty=po.quantity or 0, rejected_qty=0,
                                 inspection_note="种子数据：默认全部验收通过（MOCK）"))
    db.commit()

    # 日销事实（M5 的唯一数据源）。聚合是确定性的。
    from app.services.sales_aggregation import SalesAggregationService
    aggregation = SalesAggregationService(db, org_id=org.id).aggregate(
        start=(datetime.now(timezone.utc).date() - timedelta(days=89)),
        end=datetime.now(timezone.utc).date())
    db.commit()

    return {"seeded": True, "org_id": org.id, "products": len(products), "skus": len(skus),
            "orders": order_seq, "users": len(USERS),
            "warehouses": len(warehouses) if 'warehouses' in dir() else 0,
            "suppliers": len(suppliers) if 'suppliers' in dir() else 0,
            "daily_sales_rows": aggregation.get("rows_written"),
            "daily_sales_quality": aggregation.get("quality_breakdown"),
            "data_source": "MOCK"}
