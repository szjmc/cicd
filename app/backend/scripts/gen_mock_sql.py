#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生成全模块模拟数据 SQL（PostgreSQL）。

做什么
------
按**业务量**给 86 张表各生成一批模拟数据（业务表 ≥100 行，核心流水表上千行），
输出一个可直接 `psql -f` 执行的 SQL 文件：

    BEGIN;
    TRUNCATE TABLE <全部表> RESTART IDENTITY CASCADE;   -- 清空后重建，保证可重复执行
    INSERT ...;                                        -- 分批多值插入
    SELECT setval(...);                                -- 修正自增序列
    COMMIT;

设计要点
--------
* **不写死 schema**：直接读 SQLAlchemy 模型元数据（`Base.metadata`），表结构改了脚本不用改。
* **外键自洽**：按拓扑序建表数据，FK 一律从父表已生成的 id 里取，不会造出悬空引用。
* **枚举合法**：`Enum` 列只从模型定义的取值里挑，不造非法状态。
* **唯一约束**：`(org_id, order_no)`、`(org_id, sku_id, store_id)` 这类唯一键做去重处理。
* **可复现**：固定随机种子 `SEED = 20261118`，同一版本模型跑两次结果一致（除随机以外无外部输入）。
* **明确标注 MOCK**：文件头与所有编码/名称里带 MOCK 前缀；演示用户统一口令 `admin123456`。

用法
----
    cd backend
    python3 scripts/gen_mock_sql.py                       # 默认输出 seed/模拟数据.sql
    python3 scripts/gen_mock_sql.py --out /tmp/x.sql      # 指定输出
    python3 scripts/gen_mock_sql.py --scale 2             # 业务量翻倍

执行
----
    psql "postgresql://user:pwd@host:5432/db" -f seed/模拟数据.sql

⚠️ 本文件会 **TRUNCATE 目标库全部业务表**，只用于演示/测试库，不要对生产库执行。
"""
from __future__ import annotations

import argparse
import sys
import datetime as dt
import json
import random
from collections import OrderedDict

import app.models  # noqa: F401  触发全部模型注册
from app.core.security import hash_password
from app.services.seed_service import METRICS, PERMISSIONS, ROLES
from app.algorithms.forecasting.config import ALGORITHM_CATALOG
from app.infrastructure.database.session import Base
from sqlalchemy import Boolean, Date, DateTime, Enum as SAEnum, Float, Integer, JSON, LargeBinary, Numeric, String, Text

SEED = 20261118
rng = random.Random(SEED)

# 演示口令：所有用户统一 admin123456（MOCK）
PASSWORD_HASH = hash_password("admin123456")
BASE_DATE = dt.datetime(2026, 6, 1, 8, 0, 0, tzinfo=dt.timezone.utc)

# ----------------------------------------------------------------------------- 业务量
VOLUME = {
    # 组织与账号
    # 组织 / 账号 / 角色这几张表由 _rbac_plan() 统一生成（数量见计划），这里的数字仅作占位
    "organizations": 12, "users": 23, "roles": 145, "permissions": 50,
    "user_roles": 23, "role_permissions": 2018,
    "audit_logs": 600, "login_logs": 300,
    # 商品与交易
    "platforms": 100, "stores": 120, "products": 300, "product_skus": 800,
    "orders": 2400, "order_items": 7200,
    "inventory_positions": 1200, "inventory_transactions": 3600, "order_sync_logs": 200,
    # 客服
    "customer_conversations": 400, "customer_messages": 2000,
    "customer_products": 300, "customer_knowledge_documents": 200,
    "customer_tickets": 400, "customer_ticket_events": 1200, "customer_approvals": 150,
    # BI
    "dashboards": 120, "dashboard_versions": 120, "dashboard_cards": 300,
    "bi_conversations": 200, "bi_conversation_turns": 800, "bi_query_logs": 600,
    "bi_metric_definitions": 6,
    # 选品
    "product_research_profiles": 300, "product_research_sources": 600,
    "product_weekly_facts": 1200, "product_selection_results": 300,
    "product_reviews": 200, "product_test_decisions": 150,
    # 销量预测（预测模块①）
    "forecast_model_definitions": 16, "demand_profiles": 800,
    "forecast_runs": 300, "forecast_results": 3000, "forecast_evaluations": 800,
    "forecast_tasks": 300, "forecast_model_versions": 120,
    "forecast_backtest_runs": 200, "forecast_features": 800,
    # 补货预测与智能补货（预测模块②）
    "replenishment_cost_cards": 150, "replenishment_plans": 300,
    "replenishment_events": 900, "purchase_orders": 200,
    "inbound_inspections": 150, "shipment_records": 150,
    "replenishment_rules": 120, "replenishment_tasks": 300,
    "replenishment_items": 1500, "replenishment_approvals": 300,
    "replenishment_snapshots": 600,
    # 内容创作
    "content_workflows": 100, "content_generation_tasks": 300,
    "content_generation_results": 600, "content_assets": 300, "content_reviews": 300,
    # 平台与治理
    "async_tasks": 500, "task_logs": 1500, "file_records": 200,
    "external_connections": 100, "external_sync_logs": 300,
    "storage_objects": 300, "storage_upload_tasks": 150, "storage_access_logs": 400,
    "storage_object_aliases": 150,
    "outbox_events": 800, "outbox_dead_letters": 120,
    "knowledge_bases": 100, "knowledge_documents": 200, "knowledge_chunks": 1200,
    "vector_embeddings": 1200,
    "agent_runs": 400, "agent_messages": 1600, "skill_executions": 1600,
    # 供应链
    "warehouses": 100, "suppliers": 120, "supplier_skus": 800,
    "purchase_order_items": 800, "inbound_records": 300,
    "sku_daily_sales": 24000,
}
DEFAULT_ROWS = 120

# 中文词池
GOODS = ["折叠收纳箱", "硅胶厨房铲", "户外露营灯", "宠物自动喂食器", "无线蓝牙耳机", "便携榨汁杯",
         "瑜伽弹力带", "汽车头枕", "LED 化妆镜", "儿童积木套装", "保温随行杯", "桌面显示器支架",
         "筋膜按摩枪", "旅行收纳袋", "智能插座", "防晒冰袖", "电热暖手宝", "不锈钢量勺套装"]
CATEGORY = ["家居收纳", "厨房用品", "户外运动", "宠物用品", "数码配件", "美妆个护", "母婴玩具", "汽车用品"]
SUPPLIER = ["义乌恒达日用品", "深圳智造电子", "东莞优品塑胶", "宁波海曙工贸", "广州南沙家居",
            "杭州云栖智能", "泉州鸿盛服饰", "青岛凯瑞机电"]
CITY = ["深圳", "广州", "义乌", "宁波", "上海", "杭州", "青岛", "泉州", "东莞", "苏州"]
WAREHOUSE = ["深圳宝安仓", "广州南沙仓", "义乌北苑仓", "宁波保税仓", "美国洛杉矶海外仓", "英国伦敦海外仓"]
PERSON = ["张伟", "李娜", "王强", "刘洋", "陈静", "杨帆", "赵敏", "黄磊", "周婷", "吴鹏",
          "徐晶", "孙浩", "马丽", "朱峰", "胡晓", "郭涛", "何芸", "高翔", "林菁", "罗成"]
SENTENCES = [
    "基于近 30 天数据生成，供演示使用。",
    "该结论来自演示数据，不代表生产环境指标。",
    "系统按默认策略自动生成，可人工调整后重跑。",
    "数据质量存在轻微缺失，已在结果中标注。",
    "此记录为 MOCK 演示数据，用于界面与流程联调。",
    "跨仓调拨建议已按约束顺序收敛。",
    "预测区间已按 P90 校准，覆盖不足时另有告警。",
    "审批链路完整，凭证已归档到对象存储。",
]
REASON = ["库存偏低", "临近旺季备货", "供应商交期延长", "上月缺货两次", "预算充足",
          "新品试销", "促销活动预热", "海外仓补货"]
RISK = ["LOW", "MEDIUM", "HIGH"]
CHANNEL = ["AMAZON", "SHOPEE", "TIKTOK", "SHOPIFY", "EBAY", "WALMART"]



# 业务状态字典：这些列在库里是普通字符串，必须给"业务上说得通"的取值
COLP: dict[tuple[str, str], list[str]] = {
    ("orders", "status"): ["PENDING", "PAID", "SHIPPED", "DELIVERED", "CANCELLED", "REFUNDED"],
    ("replenishment_plans", "plan_type"): ["SMART", "NORMAL"],
    ("replenishment_plans", "status"): ["DRAFT", "SUBMITTED", "APPROVED", "EXECUTING", "SHIPPED",
                                        "RECEIVED", "CLOSED", "REJECTED"],
    ("purchase_orders", "status"): ["CREATED", "ISSUED", "PARTIAL", "RECEIVED", "CLOSED"],
    ("forecast_runs", "status"): ["PENDING", "RUNNING", "SUCCESS", "FAILED"],
    ("forecast_runs", "model_version"): ["v1.0.0", "v1.0.1", "v1.1.0"],
    ("forecast_tasks", "status"): ["PENDING", "RUNNING", "SUCCESS", "FAILED"],
    ("replenishment_tasks", "plan_type"): ["SMART", "NORMAL"],
    ("replenishment_tasks", "status"): ["DRAFT", "SUBMITTED", "APPROVED", "EXECUTING", "CLOSED"],
    ("replenishment_tasks", "demand_source"): ["FORECAST", "AVG_FALLBACK"],
    ("replenishment_items", "risk_level"): ["LOW", "MEDIUM", "HIGH", "CRITICAL"],
    ("replenishment_items", "suggestion_type"): ["REPLENISH", "TRANSFER", "HOLD"],
    ("replenishment_approvals", "from_status"): ["SUBMITTED", "APPROVED"],
    ("replenishment_approvals", "to_status"): ["APPROVED", "EXECUTING"],
    ("async_tasks", "task_type"): ["FORECAST", "REPLENISHMENT", "CONTENT", "ORDER_SYNC", "KNOWLEDGE_INDEX"],
    ("async_tasks", "status"): ["PENDING", "RUNNING", "SUCCESS", "FAILED", "CANCELLED"],
    ("content_generation_tasks", "task_type"): ["LISTING", "IMAGE", "KEYWORDS"],
    ("content_generation_tasks", "status"): ["PENDING", "RUNNING", "SUCCESS", "FAILED"],
    ("content_generation_tasks", "model_name"): ["mock-llm-v1"],
    ("content_reviews", "review_type"): ["COMPLIANCE", "BRAND", "LEGAL"],
    ("content_reviews", "status"): ["PENDING", "APPROVED", "REJECTED"],
    ("agent_runs", "status"): ["RUNNING", "SUCCESS", "FAILED"],
    ("customer_tickets", "ticket_type"): ["REFUND", "RETURN", "EXCHANGE", "COMPLAINT", "LOGISTICS"],
    ("customer_tickets", "status"): ["OPEN", "PROCESSING", "PENDING_APPROVAL", "RESOLVED", "CLOSED"],
    ("customer_conversations", "channel"): ["AMAZON", "SHOPEE", "TIKTOK", "EMAIL"],
    ("customer_conversations", "status"): ["OPEN", "PENDING", "CLOSED"],
    ("storage_objects", "content_type"): ["image/png", "application/pdf", "text/csv", "application/json"],
    ("storage_objects", "upload_status"): ["UPLOADED", "PENDING", "FAILED"],
    ("outbox_events", "event_type"): ["order.created", "forecast.finished", "replenishment.approved"],
    ("outbox_events", "aggregate_type"): ["order", "forecast_run", "replenishment_plan"],
    ("outbox_events", "status"): ["PENDING", "PROCESSING", "DONE", "FAILED"],
    ("inventory_transactions", "tx_type"): ["INBOUND", "OUTBOUND", "ADJUST", "TRANSFER"],
    ("sku_daily_sales", "data_source"): ["MOCK"],
}


# ----------------------------------------------------------------------------- 元数据
# ---------------------------------------------------------------------------
# 交给专门脚本生成的表（语义强约束：枚举/金额/状态机必须真实）
#
# 这些表如果走通用填充，会得到 selection_items.bucket='MOCK-bucket-1'、
# selection_runs.margin_threshold=771.88、env_events.event_state='mock' 这类值，
# 前端按枚举过滤永远为 0（表现为「页面没有数据」）。所以这里整体排除，
# 由 scripts/gen_selection_demo_sql.py 单独生成。
# ---------------------------------------------------------------------------
SEMANTIC_TABLES = {
    # 选品工作台（M4）
    "selection_runs", "selection_items", "selection_snapshots", "selection_offers",
    "selection_cost_models", "selection_risk_checks", "selection_questions", "selection_decisions",
    # 选品分析（M4 研究档案 → 打分）
    "product_research_profiles", "product_research_sources",
    "product_weekly_facts", "product_selection_results",
    # 动态经营环境（M8）
    "env_sources", "env_documents", "env_events", "cost_parameters",
    "cost_parameter_versions", "param_change_requests", "recalc_tasks",
    "strategy_profiles", "env_event_sources", "env_event_versions", "env_event_approvals",
}


def db_unique_keys(url: str | None = None) -> dict[str, list[tuple[str, ...]]]:
    """从数据库读取唯一约束/唯一索引（模型里没声明、只在迁移里建的也能覆盖）。

    连不上数据库时返回空字典，退化为只用模型元数据做去重。
    """
    try:
        import psycopg2
        from app.core.config import get_settings
        url = url or DB_URL or get_settings().DATABASE_URL
        kw = {"host": "127.0.0.1", "port": 5432, "user": "postgres", "dbname": "postgres"}
        m = __import__("re").match(r"postgresql\+psycopg2://(?P<u>[^:@/]+)(?::(?P<p>[^@]*))?@(?P<h>[^:/]+)(?::(?P<port>\d+))?/(?P<db>[^?]+)", url)
        if m:
            kw = {"host": m["h"], "port": int(m["port"] or 5432), "user": m["u"], "dbname": m["db"]}
        conn = psycopg2.connect(**kw)
        cur = conn.cursor()
        cur.execute("""
            SELECT t.relname, array_agg(a.attname ORDER BY k.ord)
            FROM pg_index i
            JOIN pg_class t ON t.oid = i.indrelid
            JOIN pg_namespace n ON n.oid = t.relnamespace
            JOIN unnest(i.indkey) WITH ORDINALITY AS k(attnum, ord) ON TRUE
            JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = k.attnum
            WHERE i.indisunique AND n.nspname = 'public' AND NOT i.indisprimary
            GROUP BY t.relname, i.indexrelid
        """)
        out: dict[str, list[tuple[str, ...]]] = {}
        for relname, cols in cur.fetchall():
            out.setdefault(relname, []).append(tuple(cols))
        conn.close()
        return out
    except Exception:
        return {}



def table_order(metadata) -> list:
    """按外键依赖做拓扑排序（父表在前）。"""
    tables = list(metadata.tables.values())
    names = {t.name: t for t in tables}
    deps = {}
    for t in tables:
        d = set()
        for col in t.columns:
            for fk in col.foreign_keys:
                target = fk.column.table.name
                if target != t.name and target in names:
                    d.add(target)
        deps[t.name] = d
    order, done = [], set()
    while len(order) < len(tables):
        progressed = False
        for name in names:
            if name in done:
                continue
            if deps[name] <= done:
                order.append(names[name])
                done.add(name)
                progressed = True
        if not progressed:  # 存在循环依赖，剩余表按名字补上
            for name in names:
                if name not in done:
                    order.append(names[name])
                    done.add(name)
    return order


# ----------------------------------------------------------------------------- 取值
def _is(col, kind) -> bool:
    return isinstance(col.type, kind)


def enum_values(col) -> list[str]:
    enums = getattr(col.type, "enums", None) or []
    return list(enums)


def pick(values: list, i: int):
    """按索引确定性取一个值，避免过多重复。"""
    return values[i % len(values)]


def unique_suffix(table: str, col_name: str) -> str:
    return f"{table}-{col_name}"


def string_value(table: str, col, i: int) -> str:
    n = col.name.lower()
    length = getattr(col.type, "length", None) or 200

    def clip(s: str) -> str:
        return s[:length]

    if n == "business_line":      # 领域取值只有两种，不要造 MOCK-xxx 占位
        return pick(["SELECTION", "RND"], i)
    if n in ("code",) or n.endswith("_code") or n.endswith("_no") or n.endswith("_number"):
        return clip(f"MOCK-{n.replace('_', '').upper()[:6]}-{i:06d}")
    if "username" in n:
        return clip(f"mock_user_{i:04d}")
    if "email" in n:
        return clip(f"mock_user_{i:04d}@example.com")
    if "phone" in n or "mobile" in n:
        return clip(f"138{i:08d}")
    if "password" in n:
        return PASSWORD_HASH
    if n in ("name", "title", "display_name", "product_name", "sku_name", "brand"):
        if "name" == n or n in ("name", "title"):
            return clip(pick(GOODS, i))
        return clip(pick(GOODS, i))
    if "supplier" in n and "name" in n:
        return clip(pick(SUPPLIER, i))
    if "warehouse" in n and "name" in n:
        return clip(pick(WAREHOUSE, i))
    if "category" in n or "categ" in n:
        return clip(pick(CATEGORY, i))
    if "country" in n or n.endswith("_country"):
        # 国家/地区用真实 ISO 码：占位串（MOCK-dest_country-11）既不像真的，
        # 还会在 (profile_id, dest_country) 这类唯一键上撞车（实测 1062）。
        return pick(["US", "DE", "JP", "GB", "FR", "SG", "AU", "CA", "MX", "NL"], i)
    if n in ("city", "region", "location", "address"):
        return clip(f"{pick(CITY, i)}市 MOCK 路 {i} 号")
    if "channel" in n or "platform" in n:
        return clip(pick(CHANNEL, i))
    if n in ("currency",):
        return "USD" if i % 3 else "CNY"
    if n in ("locale", "lang", "language"):
        return pick(["zh-CN", "en-US", "ja-JP", "de-DE"], i)
    if n in ("unit", "uom"):
        return pick(["件", "箱", "套", "个"], i)
    if "status" in n or n in ("state",):
        return "SUCCESS" if i % 3 else "PENDING"
    if "url" in n or "uri" in n:
        return clip(f"https://mock.local/{table}/{i}")
    if "path" in n or "key" in n or "prefix" in n:
        return clip(f"mock/{table}/{i:06d}/object.bin")
    if "hash" in n or "sha" in n or "checksum" in n or "etag" in n or "md5" in n:
        return clip(f"{SEED:08x}" * 8)
    if "idempot" in n:
        return clip(f"mock-idem-{i:06d}")
    if "request_id" in n or "trace" in n or "correlation" in n:
        return clip(f"req-{i:08x}")
    if "intent" in n or "topic" in n:
        return clip(pick(["物流咨询", "售后换货", "尺码咨询", "发票问题", "库存询问", "价格咨询"], i))
    if "role" in n and "name" not in n:
        return clip(pick(["SUPER_ADMIN", "ORG_ADMIN", "OPERATOR", "VIEWER"], i))
    if "risk" in n or "level" in n:
        return clip(pick(RISK, i))
    if "reason" in n:
        return clip(pick(REASON, i))
    if "model" in n or "algorithm" in n:
        return clip(pick(["MA_7", "MA_14", "ES_03", "CROSTON", "LGBM", "PROPHET"], i))
    if "metric" in n or "indicator" in n:
        return clip(pick(["WMAPE", "MAE", "RMSE", "BIAS", "GMV", "TURNOVER_DAYS"], i))
    if "collection" in n or "namespace" in n:
        return clip(f"mock_collection_{i % 5}")
    if "platform_code" in n:
        return clip(pick(CHANNEL, i))
    if "action" in n:
        return clip(pick(["CREATE", "UPDATE", "APPROVE", "LOGIN", "DELETE", "EXPORT"], i))
    if "resource" in n:
        return clip(pick(["order", "sku", "replenishment_plan", "forecast_run", "user"], i))
    if "node" in n:
        return clip(pick(["plan", "intake", "analyze", "draft", "review", "finish"], i))
    if "agent" in n:
        return clip(pick(["customer_service", "dashboard", "bi", "selection", "forecast", "replenishment", "content"], i))
    if "skill" in n:
        return clip(f"mock_skill_{(i % 26) + 1:02d}")
    if "type" in n or "kind" in n or "category_type" in n:
        return clip(pick(["normal", "mock", "async", "batch", "image", "text"], i))
    if "tag" in n or "label" in n:
        return clip(pick(["mock", "hot", "new", "clearance"], i))
    if _is(col, Text) or "content" in n or "text" in n or "summary" in n or "description" in n \
            or "remark" in n or "note" in n or "message" in n or "detail" in n or "error" in n \
            or "prompt" in n or "answer" in n or "query" in n or "question" in n:
        return clip(pick(SENTENCES, i))
    return clip(f"MOCK-{n[:20]}-{i}")


def numeric_value(table: str, col, i: int):
    n = col.name.lower()
    if _is(col, Numeric) or _is(col, Float):
        if any(k in n for k in ("price", "cost", "amount", "total", "revenue", "fee", "budget", "gmv", "salary")):
            return round(rng.uniform(5, 5000), 2)
        if any(k in n for k in ("rate", "ratio", "pct", "percent", "confidence", "wmape", "accuracy")):
            return round(rng.uniform(0, 1), 4)
        if any(k in n for k in ("qty", "quantity", "weight", "volume")):
            return round(rng.uniform(1, 500), 2)
        return round(rng.uniform(0, 1000), 2)
    # Integer
    if "year" in n:
        return 2026
    if any(k in n for k in ("attempt", "retry", "step", "index", "version", "level", "seq")):
        return rng.randint(1, 12)
    if "days" in n or "lead_time" in n or "interval" in n or "window" in n:
        return rng.choice([3, 5, 7, 10, 14, 21, 30, 45])
    if "horizon" in n:
        return rng.choice([7, 14, 30, 60])
    if any(k in n for k in ("stock", "on_hand", "in_transit", "locked", "available", "safety", "reorder",
                            "target", "capacity", "demand")):
        return rng.randint(0, 3000)
    if any(k in n for k in ("qty", "quantity", "moq", "box", "units", "pcs", "count", "num", "items")):
        return rng.randint(1, 500)
    if any(k in n for k in ("amount", "price", "cost", "fee", "budget", "value", "gmv", "salary")):
        return rng.randint(100, 50000)
    if any(k in n for k in ("percent", "pct", "ratio", "score")):
        return rng.randint(0, 100)
    if any(k in n for k in ("tokens", "token", "chars", "length", "size", "bytes", "duration", "ms")):
        return rng.randint(50, 5000)
    return rng.randint(1, 1000)


def datetime_value(col, i: int):
    offset = dt.timedelta(hours=rng.randint(0, 24 * 150), minutes=rng.randint(0, 59))
    when = BASE_DATE + offset
    n = col.name.lower()
    if "expire" in n or "expires" in n or "due" in n or "eta" in n:
        when = when + dt.timedelta(days=rng.randint(10, 180))
    if _is(col, Date) and not _is(col, DateTime):
        return when.date()
    return when


ORG1_SKUS = 600   # 主组织独占前 600 个 SKU，其余按业务量权重分摊


def sku_org(sku_id: int) -> int:
    """SKU 所属组织：与 build_product_skus 的分配口径保持一致。"""
    return 1 if sku_id <= ORG1_SKUS else weighted_org(sku_id)


def weighted_org(i: int) -> int:
    """业务量的租户分布：70% 主组织、15% 第二组织、剩下 15% 分摊到 3–12 号组织。"""
    r = (i * 37) % 100
    if r < 70:
        return 1
    if r < 85:
        return 2
    return 3 + (i % 10)


def value_for(table: str, col, i: int, parents: dict, org=None):
    """生成单列取值。"""
    # 业务状态/类型字典优先
    pool = COLP.get((table, col.name))
    if pool:
        return pool[i % len(pool)]
    if col.name == "data_source":
        return "MOCK"
    if col.name == "currency":
        return "USD" if i % 3 else "CNY"
    # 主键
    if col.primary_key and col.name == "id":
        return i
    # 租户：主组织集中 70% 业务量（贴近真实大客户），第二组织 15%，其余组织分摊 15%
    if col.name == "org_id":
        return weighted_org(i)
    # 外键：从父表已生成的 id 里取
    if col.foreign_keys:
        fk = list(col.foreign_keys)[0]
        target = fk.column.table.name
        ids = parent_ids(parents, target, org)
        if ids:
            return ids[(i * 7 + len(table)) % len(ids)]
        return None if col.nullable else 1
    if col.name in ("created_by", "updated_by"):
        ids = parents.get("users") or [1]
        return ids[i % len(ids)] if i % 5 else None
    # 枚举
    if isinstance(col.type, SAEnum) and getattr(col.type, "enums", None):
        vals = enum_values(col)
        # 偏向第一个（通常是正常态），少量制造其他状态
        return vals[0] if i % 4 else vals[i % len(vals)]
    if _is(col, Boolean):
        return i % 7 != 0
    if _is(col, DateTime) or _is(col, Date):
        return datetime_value(col, i)
    if _is(col, JSON):
        return {"mock": True, "seq": i, "note": "演示数据"}
    if _is(col, LargeBinary):
        return None if col.nullable else b""
    if _is(col, (Integer, Numeric, Float)):
        return numeric_value(table, col, i)
    if _is(col, (String, Text)):
        return string_value(table, col, i)
    return string_value(table, col, i)


# ----------------------------------------------------------------------------- 唯一约束
def enforce_unique(table, rows: list[dict], uniq: list[tuple[str, ...]], parents: dict) -> None:
    """对唯一约束做去重。

    * 键里有「非外键」列 → 改写它（字符串加序号、整数加偏移、日期加天数）；
    * 键里全是外键（如 user_roles(user_id, role_id)）→ 按笛卡尔积重新分配，
      既保证唯一，又不会把外键改成不存在的 id。
    """
    for cols in uniq:
        fk_cols = set()
        for c in cols:
            col = table.columns.get(c)
            if col is not None and col.foreign_keys:
                fk_cols.add(c)
        mutable = [c for c in cols if c not in fk_cols]

        if not mutable:
            # 全部是外键：用父表 id 做笛卡尔积（i % n1, (i // n1) % n2 ...）
            lists = []
            for c in cols:
                target = list(table.columns[c].foreign_keys)[0].column.table.name
                lists.append(parents.get(target) or [1])
            for idx, row in enumerate(rows):
                div = 1
                for c, ids in zip(cols, lists):
                    row[c] = ids[(idx // div) % len(ids)]
                    div *= len(ids)
            continue

        seen = set()
        for idx, row in enumerate(rows):
            key = tuple(row.get(c) for c in cols)
            if key in seen:
                # 反复改写直到不撞车（字符串加唯一后缀 / 整数加偏移 / 日期加天数）
                base = {c: row.get(c) for c in mutable}
                for attempt in range(1, 500):
                    for c in reversed(mutable):
                        v = base[c]
                        if isinstance(v, str):
                            # 加后缀后必须重新按列长截断，否则 VARCHAR(20) 会报 1406
                            limit = getattr(table.columns[c].type, "length", None)
                            cand = f"{v}-{attempt}"
                            row[c] = cand[:limit] if limit else cand
                        elif isinstance(v, int):
                            row[c] = (v or 0) + attempt
                        elif isinstance(v, dt.date):
                            row[c] = v + dt.timedelta(days=attempt)
                    key = tuple(row.get(c) for c in cols)
                    if key not in seen:
                        break
            seen.add(key)


# ----------------------------------------------------------------------------- 特殊表
def build_inventory_positions(n: int, parents: dict) -> list[dict]:
    """库存快照：主组织 SKU 按「缺货/正常/偏高」三档铺开，保证补货页有真实的建议量而不是全是 0。"""
    from app.models import InventoryPosition
    rows = generic_rows(InventoryPosition.__table__, n, parents)
    skus = org1_skus(parents) or [1]
    stores = parents.get("stores") or [1]
    warehouses = parents.get("warehouses") or [1]
    users = parents.get("users") or [1]
    for idx, row in enumerate(rows):
        sku = skus[idx % len(skus)]
        store = stores[(idx // len(skus)) % len(stores)]
        bucket = idx % 10
        if bucket < 3:                      # 30% 偏低 / 断货风险
            on_hand = rng.randint(0, 180)
        elif bucket < 6:                    # 30% 正常
            on_hand = rng.randint(180, 700)
        else:                               # 40% 偏高
            on_hand = rng.randint(700, 3000)
        row.update({
            "org_id": 1,
            "sku_id": sku,
            "store_id": store,
            "warehouse_id": warehouses[idx % len(warehouses)],
            "on_hand": on_hand,
            "in_transit": rng.choice([0, 0, 0, 50, 100, 200]),
            "committed": rng.randint(0, 60),
            "safety_stock": rng.randint(50, 400),
            "version": 1,
            "created_by": users[idx % len(users)],
        })
    return rows


def build_product_skus(n: int, parents: dict) -> list[dict]:
    """SKU：前 ORG1_SKUS 个归主组织（订单/预测/补货演示都以主组织为中心），其余按权重分摊。"""
    from app.models import ProductSku
    rows = generic_rows(ProductSku.__table__, n, parents)
    for i, row in enumerate(rows, start=1):
        row["org_id"] = sku_org(i)
    return rows


def org1_skus(parents: dict, limit: int | None = None) -> list[int]:
    """主组织 SKU 编号列表（按 id 升序），供订单、预测、成本卡等构造器复用。"""
    ids = [i for i in (parents.get("product_skus") or []) if sku_org(i) == 1]
    return ids[:limit] if limit else ids



def build_sku_daily_sales(n: int, parents: dict) -> list[dict]:
    """日销流水：每个 SKU 连续 30 天、固定门店，保证 (store, sku, date) 唯一且预测有足够观测。"""
    skus = parents.get("product_skus") or [1]
    stores = parents.get("stores") or [1]
    users = parents.get("users") or [1]
    days = 30
    per_day = max(1, n // days)
    sku_pool = skus[:max(1, min(len(skus), per_day))]
    base_day = dt.date(2026, 10, 19)   # 30 天窗口：2026-10-19 → 2026-11-17
    rows = []
    i = 0
    for d in range(days):
        for sku in sku_pool:
            if len(rows) >= n:
                return rows
            i += 1
            store = stores[sku % len(stores)]
            org = sku_org(sku)
            gross = rng.randint(3, 90)
            ret = rng.randint(0, 3)
            price = round(rng.uniform(8, 60), 2)
            rows.append({
                "id": i,
                "org_id": org,
                "sku_id": sku,
                "store_id": store,
                "sales_date": base_day + dt.timedelta(days=d),
                "gross_qty": gross,
                "return_qty": ret,
                "net_qty": max(0, gross - ret),
                "gross_revenue": round(gross * price, 2),
                "net_revenue": round(max(0, gross - ret) * price, 2),
                "currency": "USD",
                "stockout_flag": gross == 0,
                "promotion_flag": (i % 17 == 0),
                "price": price,
                "quality_flag": "OK",
                "is_outlier": (i % 53 == 0),
                "data_version": f"mock-v1-{org}",
                "data_source": "MOCK",
                "created_at": BASE_DATE,
                "updated_at": BASE_DATE,
                "created_by": users[i % len(users)],
                "updated_by": None,
            })
    return rows


# --------------------------------------------------------------------------- RBAC 计划
#: 组织数量（前两个与 seed_identity 完全一致，其余按同一生成器续排）
ORG_COUNT = 12
#: 每个非主组织配一个组织管理员账号（其余角色不铺满，避免「人多且假」）
ORG_ADMINS_PER_ORG = 1


def _rbac_plan() -> dict:
    """一次算出 organizations / users / roles / role_permissions / user_roles 五张表。

    口径与 ``seed_service.seed_all`` 严格一致，否则「种子建库」与「SQL 灌库」两套数据
    在权限用例上会对不上：

    - **超管全库只有一个**：``admin``（主组织），角色 ``SUPER_ADMIN`` 也只存在于主组织；
    - 主组织另有 8 个岗位账号（组织管理员、风控、采购、关务、财务、选品、运营、分析、只读）；
    - 其余 11 个组织各 1 个 ``ORG_ADMIN``——组织侧最高权限到此为止，没有第二个超管；
    - 姓名全部来自 ``seed_identity.team_names()``（确定性随机，像真的中文姓名）。
    """
    from app.services.seed_identity import DEFAULT_SEED, companies, staff_plan

    orgs = companies(DEFAULT_SEED, ORG_COUNT)
    others = len(orgs) - 2                      # 除主组织、第二组织之外的其余组织
    plan = staff_plan(DEFAULT_SEED, extra_org_admins=others * ORG_ADMINS_PER_ORG)
    extra_names = iter(plan["extra_org_admins"])
    primary = orgs[0]

    org_rows = [{"id": i, "name": o["name"], "code": o["code"], "is_active": True,
                 "created_at": BASE_DATE, "updated_at": BASE_DATE}
                for i, o in enumerate(orgs, start=1)]

    role_rows, role_perm_rows, user_rows, user_role_rows = [], [], [], []
    role_id: dict[tuple[int, str], int] = {}
    perm_by_code = {p[0]: i for i, p in enumerate(PERMISSIONS, start=1)}

    def add_roles(org_id: int, include_super: bool) -> None:
        for code, cfg in ROLES.items():
            if code == "SUPER_ADMIN" and not include_super:
                continue
            rid = len(role_rows) + 1
            role_id[(org_id, code)] = rid
            role_rows.append({"id": rid, "org_id": org_id, "name": cfg["name"], "code": code,
                              "description": cfg["name"], "is_system": True,
                              "created_at": BASE_DATE, "updated_at": BASE_DATE})
            for pcode in cfg["perms"]:
                role_perm_rows.append({"id": len(role_perm_rows) + 1, "role_id": rid,
                                       "permission_id": perm_by_code[pcode],
                                       "created_at": BASE_DATE})

    def add_user(org_id: int, username: str, pwd: str, display: str,
                 role_code: str, org_code: str) -> None:
        uid = len(user_rows) + 1
        user_rows.append({"id": uid, "org_id": org_id, "username": username,
                          "email": f"{username}@{org_code.lower()}.example",
                          "password_hash": hash_password(pwd), "display_name": display,
                          "is_active": True,
                          "last_login_at": BASE_DATE + dt.timedelta(days=uid % 30),
                          "created_at": BASE_DATE, "updated_at": BASE_DATE})
        user_role_rows.append({"id": len(user_role_rows) + 1, "user_id": uid,
                               "role_id": role_id[(org_id, role_code)],
                               "created_at": BASE_DATE})

    add_roles(1, include_super=True)
    sa = plan["super_admin"]
    add_user(1, sa["username"], sa["password"], sa["display_name"], sa["role"], primary["code"])
    for person in plan["primary"]:
        add_user(1, person["username"], person["password"], person["display_name"],
                 person["role"], primary["code"])

    # 第二组织：与 seed_service 完全一致的固定人员（只到 ORG_ADMIN）
    add_roles(2, include_super=False)
    for person in plan["secondary"]:
        add_user(2, person["username"], person["password"], person["display_name"],
                 person["role"], orgs[1]["code"])

    # 其余组织：各 1 个组织管理员，姓名按同一生成器续排
    for org_id, org in enumerate(orgs[2:], start=3):
        add_roles(org_id, include_super=False)
        for _ in range(ORG_ADMINS_PER_ORG):
            add_user(org_id, "admin", "admin123456", next(extra_names), "ORG_ADMIN", org["code"])

    return {
        "organizations": org_rows,
        "users": user_rows,
        "roles": role_rows,
        "role_permissions": role_perm_rows,
        "user_roles": user_role_rows,
    }


_PLAN: dict | None = None


def _plan() -> dict:
    global _PLAN
    if _PLAN is None:
        _PLAN = _rbac_plan()
    return _PLAN


def _orgs(n: int) -> list[dict]:
    return _plan()["organizations"]


def _users(n: int, parents: dict) -> list[dict]:
    return _plan()["users"]


def _roles(n: int) -> list[dict]:
    return _plan()["roles"]


def _role_permissions(n: int) -> list[dict]:
    return _plan()["role_permissions"]


def _user_roles(n: int, parents: dict) -> list[dict]:
    return _plan()["user_roles"]


def _permissions(n: int) -> list[dict]:
    return [{"id": i, "code": code, "name": name, "resource": resource, "action": action,
             "created_at": BASE_DATE}
            for i, (code, name, resource, action) in enumerate(PERMISSIONS, start=1)]


def _metrics(n: int) -> list[dict]:
    return [{"id": i, "org_id": 1, "metric_code": code, "metric_name": name,
             "description": f"{name}（MOCK 演示指标口径）", "formula": formula, "unit": unit,
             "is_active": True, "created_at": BASE_DATE, "updated_at": BASE_DATE,
             "created_by": 1, "updated_by": None}
            for i, (code, name, formula, unit, _group) in enumerate(METRICS, start=1)]


def _model_definitions(n: int) -> list[dict]:
    return [{"id": i, "org_id": 1, "code": code, "name": meta.get("label") or code,
             # 全部注册项都启用：能不能跑由「依赖是否安装」在运行期如实回答
             # （prophet 未装 → 400 DEPENDENCY_MISSING），不要用「未启用」掩盖依赖缺失。
             "model_type": code.upper(), "version": "1.0.0", "is_enabled": True,
             "config": {"mock": True, "family": meta.get("family")},
             "description": f"{meta.get('label') or code}（MOCK 演示注册项）",
             "created_at": BASE_DATE, "updated_at": BASE_DATE, "created_by": 1, "updated_by": None}
            for i, (code, meta) in enumerate(ALGORITHM_CATALOG.items(), start=1)]


def _knowledge_bases(n: int, parents: dict) -> list[dict]:
    """知识库：主组织必须有一个 ``code='default'`` 的默认库（RAG 全链路的入口）。"""
    from app.models import KnowledgeBase
    rows = generic_rows(KnowledgeBase.__table__, n, parents)
    presets = [("默认知识库", "default"), ("产品说明书库", "product-manual"),
               ("客服话术库", "cs-script"), ("售后政策库", "after-sales-policy"),
               ("合规与关税库", "compliance-duty")]
    for i, row in enumerate(rows, start=1):
        name, code = presets[(i - 1) % len(presets)] if i <= len(presets) else (f"知识库 {i:03d}", f"kb-{i:03d}")
        org = 1 if i <= len(presets) else 1 + (i % 3)
        row.update({"org_id": org, "name": name, "code": code if org == 1 else f"{code}-{org}",
                    "description": "演示用知识库（含测试数据），切片仅供 RAG 检索演示",
                    "embedding_model": "local-hash-256", "embedding_dim": 256,
                    "chunk_size": 600, "chunk_overlap": 80,
                    "is_default": code == "default", "is_active": True})
    return rows


def _connectors(n: int, parents: dict) -> list[dict]:
    from app.models import ExternalConnection
    names = [("Amazon 卖家中心", "AMAZON"), ("Shopee 开放平台", "SHOPEE"),
             ("TikTok Shop", "TIKTOK"), ("Shopify", "SHOPIFY"), ("eBay", "EBAY"),
             ("Walmart", "WALMART"), ("金蝶 ERP", "ERP"), ("旺店通 WMS", "WMS"),
             ("顺丰物流", "LOGISTICS"), ("Stripe 支付(模拟)", "PAYMENT"),
             ("Google Analytics", "ANALYTICS"), ("飞书通知", "NOTIFY")]
    rows = generic_rows(ExternalConnection.__table__, n, parents)
    for i, row in enumerate(rows, start=1):
        if i <= len(names):
            row["name"], row["connector_type"] = names[i - 1]
            row["status"] = "CONNECTED" if i % 3 else "MOCK"
        else:
            row["name"] = f"MOCK 店铺授权 {i:03d}"
            row["connector_type"] = pick(["AMAZON", "SHOPEE", "TIKTOK", "SHOPIFY", "ERP", "WMS"], i)
            row["status"] = pick(["CONNECTED", "DISCONNECTED", "MOCK"], i)
        row["org_id"] = 1 + (i % 3)
    return rows


def build_orders(n: int, parents: dict) -> list[dict]:
    """订单：全部属主组织（第一租户），下单时间铺在最近 29 天（29 与 300 互质，保证每个 SKU 都有
    ≥14 个非零销量日），供销量预测取数。"""
    from app.models import Order
    rows = generic_rows(Order.__table__, n, parents)
    today = dt.datetime(2026, 11, 17, 20, 0, 0, tzinfo=dt.timezone.utc)
    platforms = parents.get("platforms") or [1]
    stores = parents.get("stores") or [1]
    users = parents.get("users") or [1]
    for i, row in enumerate(rows, start=1):
        row["org_id"] = 1
        row["order_no"] = f"MOCK-ORD-{i:06d}"
        row["platform_id"] = platforms[i % len(platforms)]
        row["store_id"] = store_for_org(parents, 1, i)
        row["ordered_at"] = today - dt.timedelta(days=i % 29, hours=i % 12)
        row["status"] = COLP[("orders", "status")][i % 6]
        row["total_amount"] = round(rng.uniform(20, 3000), 2)
        row["currency"] = "USD" if i % 3 else "CNY"
        row["version"] = 1
        row["data_source"] = "MOCK"
        row["created_by"] = users[i % len(users)]
    return rows


def build_order_items(n: int, parents: dict) -> list[dict]:
    """订单明细：每条订单 3 行，SKU 只取主组织前 300 个，保证预测有 ≥14 天非零销量。"""
    from app.models import OrderItem
    rows = generic_rows(OrderItem.__table__, n, parents)
    orders = parents.get("orders") or [1]
    skus = org1_skus(parents, 300)
    users = parents.get("users") or [1]
    for i, row in enumerate(rows, start=1):
        order_id = orders[((i - 1) // 3) % len(orders)]
        sku = skus[(i * 7) % len(skus)]
        row["order_id"] = order_id
        row["sku_id"] = sku
        row["product_id"] = None
        row["quantity"] = rng.randint(1, 5)
        row["unit_price"] = round(rng.uniform(8, 120), 2)
        row["cost_price"] = round(row["unit_price"] * rng.uniform(0.45, 0.75), 2)
        row["org_id"] = 1
        row["created_by"] = users[i % len(users)]
    return rows


def build_cost_cards(n: int, parents: dict) -> list[dict]:
    """采购成本卡：**主组织每个 SKU 一张**（含 MOQ / 交期 / 物流成本），SMART 补货试算必需。

    以前只铺前 150 张，于是「页面随手点一个 SKU 就报 COST_CARD_REQUIRED」——
    验收时看到的是数据缺口，不是功能缺陷。这里改成按 SKU 全覆盖。
    """
    from app.models import ReplenishmentCostCard
    skus = org1_skus(parents) or [1]
    rows = generic_rows(ReplenishmentCostCard.__table__, max(n, len(skus)), parents)
    suppliers = parents.get("suppliers") or [1]
    for i, row in enumerate(rows, start=1):
        sku = skus[(i - 1) % len(skus)]
        row.update({
            "org_id": 1,
            "sku_id": sku,
            "supplier_id": suppliers[i % len(suppliers)],
            "supplier_name": pick(SUPPLIER, i),
            "unit_cost": round(rng.uniform(3, 60), 2),
            "currency": "USD",
            "lead_time_days": rng.choice([7, 10, 15, 21, 30]),
            "moq": rng.choice([1, 10, 20, 50, 100]),
            "logistics_cost_per_unit": round(rng.uniform(0.3, 4), 2),
            "is_active": True,
        })
    return rows


def build_replenishment_rules(n: int, parents: dict) -> list[dict]:
    """补货规则：主组织 SKU 粒度（同样按 SKU 全覆盖），产能 / 预算 / 保质期等约束参数。"""
    from app.models import ReplenishmentRule
    skus = org1_skus(parents) or [1]
    rows = generic_rows(ReplenishmentRule.__table__, max(n, len(skus)), parents)
    for i, row in enumerate(rows, start=1):
        row["org_id"] = 1
        if "sku_id" in row:
            row["sku_id"] = skus[(i - 1) % len(skus)]
    return rows


def build_forecast_tasks(n: int, parents: dict) -> list[dict]:
    """预测任务：主组织每个 SKU 一条 SUCCESS 任务，供补货 SMART 模式与结果页使用。"""
    from app.models import ForecastTask
    skus = org1_skus(parents)
    rows = generic_rows(ForecastTask.__table__, len(skus), parents)
    stores = parents.get("stores") or [1]
    versions = parents.get("forecast_model_versions") or [1]
    today = dt.datetime(2026, 11, 17, 12, 0, 0, tzinfo=dt.timezone.utc)
    algos = list(ALGORITHM_CATALOG.keys())
    for idx, row in enumerate(rows):
        sku = skus[idx]
        algo = algos[idx % len(algos)]
        horizon = [7, 14, 30][idx % 3]
        row.update({
            "org_id": 1,
            "task_no": f"MOCK-FT-{idx + 1:06d}",
            "sku_id": sku,
            "store_id": store_for_org(parents, 1, sku),
            "horizon_days": horizon,
            "algorithm": algo,
            "selected_algorithm": algo,
            "model_version_id": versions[idx % len(versions)],
            "input_data_version": "mock-input-v1",
            "feature_version": "mock-feat-v1",
            "parameters": {"mock": True, "horizon_days": horizon},
            "profile": {"mock": True, "pattern": "SMOOTH"},
            "quality_report": {"mock": True, "valid_days": 30},
            "metrics": {"wmape": round(rng.uniform(0.08, 0.35), 4),
                        "mae": round(rng.uniform(1, 12), 2)},
            "selection_reason": "演示数据：按需求画像选择算法，样本不足时回落到基线方法",
            "status": "SUCCESS",
            "duration_ms": rng.randint(200, 4000),
            "history_days": 90,
            "started_at": today - dt.timedelta(hours=idx % 48),
            "finished_at": today - dt.timedelta(hours=idx % 48) + dt.timedelta(seconds=30),
        })
    return rows


def build_forecast_runs(n: int, parents: dict) -> list[dict]:
    """预测批次：每个 SUCCESS 任务对应一个已保存批次，补货智能模式据此取预测值。"""
    from app.models import ForecastRun
    # 注意：forecast_runs 在依赖排序中可能早于 forecast_tasks（无外键约束），
    # 因此这里用「主组织 SKU 数」定行数，并按序号与任务一一对应（任务 id 连续 1..N）。
    skus = org1_skus(parents)
    rows = generic_rows(ForecastRun.__table__, len(skus), parents)
    models = parents.get("forecast_model_definitions") or [1]
    today = dt.datetime(2026, 11, 17, 12, 0, 0, tzinfo=dt.timezone.utc)
    for idx, row in enumerate(rows):
        row.update({
            "org_id": 1,
            "model_id": models[idx % len(models)],
            "task_id": idx + 1,
            "horizon_days": [7, 14, 30][idx % 3],
            "status": "SUCCESS",
            "input_start": today - dt.timedelta(days=90),
            "input_end": today,
            "metrics": {"wmape": round(rng.uniform(0.08, 0.35), 4),
                        "bias": round(rng.uniform(-0.08, 0.08), 4)},
            "model_version": ["v1.0.0", "v1.0.1", "v1.1.0"][idx % 3],
            "started_at": today - dt.timedelta(hours=idx % 48),
            "finished_at": today - dt.timedelta(hours=idx % 48) + dt.timedelta(seconds=45),
        })
    return rows


def build_forecast_results(n: int, parents: dict) -> list[dict]:
    """预测结果：每个已保存批次逐日给 5 天预测值与区间，保证按 SKU 取得到日均需求。"""
    from app.models import ForecastResult
    skus = org1_skus(parents)
    stores = parents.get("stores") or [1]
    # 批次与任务均按 1..N 连续编号生成，这里直接按序号回填，避免依赖建表顺序。
    days = 5
    total = len(skus) * days
    rows = generic_rows(ForecastResult.__table__, total, parents)
    base = dt.datetime(2026, 11, 18, 0, 0, 0, tzinfo=dt.timezone.utc)
    for idx, row in enumerate(rows):
        pos = idx // days
        day = idx % days
        sku = skus[pos] if pos < len(skus) else skus[0]
        qty = round(rng.uniform(5, 80), 2)
        row.update({
            "org_id": 1,
            "run_id": pos + 1,
            "task_id": pos + 1,
            "sku_id": sku,
            "store_id": store_for_org(parents, 1, sku),
            "forecast_date": base + dt.timedelta(days=day),
            "predicted_qty": qty,
            "lower_bound": round(qty * 0.8, 2),
            "upper_bound": round(qty * 1.25, 2),
            "interval_level": 0.9,
            "interval_coverage": 0.88,
            "interval_method": "RESIDUAL_QUANTILE",
            "actual_qty": None,
            "prediction_status": "FORECASTED",
        })
    return rows


SPECIAL_BUILDERS = {
    "product_skus": lambda n, parents: build_product_skus(n, parents),
    "forecast_tasks": lambda n, parents: build_forecast_tasks(n, parents),
    "forecast_runs": lambda n, parents: build_forecast_runs(n, parents),
    "forecast_results": lambda n, parents: build_forecast_results(n, parents),
    "replenishment_cost_cards": lambda n, parents: build_cost_cards(n, parents),
    "replenishment_rules": lambda n, parents: build_replenishment_rules(n, parents),
    "orders": lambda n, parents: build_orders(n, parents),
    "order_items": lambda n, parents: build_order_items(n, parents),
    "sku_daily_sales": lambda n, parents: build_sku_daily_sales(n, parents),
    "inventory_positions": lambda n, parents: build_inventory_positions(n, parents),
    "organizations": lambda n, parents: _orgs(VOLUME["organizations"]),
    "users": lambda n, parents: _users(n, parents),
    "roles": lambda n, parents: _roles(VOLUME["roles"]),
    "permissions": lambda n, parents: _permissions(n),
    "role_permissions": lambda n, parents: _role_permissions(VOLUME["role_permissions"]),
    "user_roles": lambda n, parents: _user_roles(VOLUME["user_roles"], parents),
    "bi_metric_definitions": lambda n, parents: _metrics(n),
    "forecast_model_definitions": lambda n, parents: _model_definitions(n),
    "knowledge_bases": lambda n, parents: _knowledge_bases(n, parents),
    "external_connections": lambda n, parents: _connectors(VOLUME["external_connections"], parents),
}


# ----------------------------------------------------------------------------- 建数据
def validate_lengths(data: "OrderedDict[str, list[dict]]", order) -> list[str]:
    """生成后自检：任何字符串值超出列定义长度都直接报出来。

    以前灌库时才会在 MySQL 报 1406「Data too long」，一次只报第一处、还看不出是哪张表，
    排查成本高；这里在生成阶段一次性全列出来。
    """
    problems = []
    for table in order:
        rows = data.get(table.name) or []
        for col in table.columns:
            limit = getattr(col.type, "length", None)
            if limit is None:
                continue
            for idx, row in enumerate(rows, start=1):
                v = row.get(col.name)
                if isinstance(v, str) and len(v) > limit:
                    problems.append(f"{table.name}.{col.name} 第 {idx} 行 {len(v)}>{limit}：{v}")
                    break
    return problems


def build_rows(metadata, order, scale: float) -> OrderedDict:
    parents: dict[str, list[int]] = {}
    data: OrderedDict[str, list[dict]] = OrderedDict()
    for table in order:
        n = max(1, int(VOLUME.get(table.name, DEFAULT_ROWS) * scale))
        if table.name in SPECIAL_BUILDERS:
            rows = SPECIAL_BUILDERS[table.name](n, parents)
            data[table.name] = rows
            parents[table.name] = [r["id"] for r in rows]
            if "org_id" in table.columns:
                ORG_OF[table.name] = {r["id"]: r.get("org_id") for r in rows if r.get("org_id")}
            continue
        rows = generic_rows(table, n, parents)
        uniq = [tuple(c.name for c in con.columns) for con in table.constraints
                if con.__class__.__name__ == "UniqueConstraint"]
        for cols in DB_UNIQUES.get(table.name, []):
            if all(c in table.columns for c in cols) and cols not in uniq:
                uniq.append(cols)
        if uniq:
            enforce_unique(table, rows, uniq, parents)
        data[table.name] = rows
        parents[table.name] = [r["id"] for r in rows]
        if "org_id" in table.columns:
            ORG_OF[table.name] = {r["id"]: r.get("org_id") for r in rows if r.get("org_id")}
    return data


#: 表名 → {行 id: 该行的 org_id}。用于给外键挑选「同一组织」的父行，
#: 否则订单会挂到别的组织的门店上，接口按 org 过滤后就对不上库里的总数（实测过 1119 vs 2403）。
ORG_OF: dict[str, dict[int, int]] = {}


def parent_ids(parents: dict, target: str, org) -> list[int]:
    """父表 id 列表，优先返回与当前行同组织的那些。"""
    ids = list(parents.get(target) or [])
    if org is None or not ids:
        return ids
    owner = ORG_OF.get(target) or {}
    same = [i for i in ids if owner.get(i) == org]
    return same or ids


def store_for_org(parents: dict, org, i: int) -> int:
    """同组织的门店；找不到就退回任意门店（保底，不抛错）。"""
    ids = parent_ids(parents, "stores", org) or parents.get("stores") or [1]
    return ids[i % len(ids)]


def generic_rows(table, n: int, parents: dict) -> list[dict]:
    rows = []
    has_org = "org_id" in table.columns
    for i in range(1, n + 1):
        org = weighted_org(i) if has_org else None
        row = {}
        for col in table.columns:
            if col.name == "org_id":
                row[col.name] = org
                continue
            row[col.name] = value_or_none(table, col, i, parents, org)
        rows.append(row)
    return rows


def value_or_none(table, col, i, parents, org=None):
    try:
        v = value_for(table.name, col, i, parents, org)
    except Exception:  # 兜底：任何生成失败都给一个安全值
        v = None
    if v is None and not col.nullable and not col.primary_key:
        v = 0 if _is(col, (Integer, Numeric, Float)) else ""
    return v


# ----------------------------------------------------------------------------- 输出 SQL
def sql_literal(v, col) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        return repr(v) if isinstance(v, float) else str(v)
    if isinstance(v, dt.datetime):
        return "'" + v.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S+00") + "'"
    if isinstance(v, dt.date):
        return "'" + v.isoformat() + "'"
    if isinstance(v, (dict, list)):
        return "'" + json.dumps(v, ensure_ascii=False).replace("'", "''") + "'::json"
    if isinstance(v, bytes):
        return "'\\x00'::bytea"
    s = str(v).replace("'", "''")
    return "'" + s + "'"



def sql_literal_mysql(v, col) -> str:
    """MySQL 方言字面量：反斜杠需要转义，时间不带 +00 后缀，JSON 直接写字符串。"""
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, (int, float)):
        return repr(v) if isinstance(v, float) else str(v)
    if isinstance(v, dt.datetime):
        return "'" + v.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f") + "'"
    if isinstance(v, dt.date):
        return "'" + v.isoformat() + "'"
    if isinstance(v, (dict, list)):
        v = json.dumps(v, ensure_ascii=False)
    s = str(v).replace("\\", "\\\\").replace("'", "''")
    return "'" + s + "'"


def emit_mysql(data: OrderedDict, metadata, out_path: str) -> tuple[int, int]:
    """输出 MySQL 业务主库的模拟数据（含 REPLACE 语义的 TRUNCATE + 自增修正）。"""
    total_rows = 0
    tables = list(data.keys())
    lines: list[str] = [ ]
    header = [
        "-- ============================================================================",
        "-- CrossBorder AI Hub · MySQL 业务主库模拟数据（权威来源侧）",
        "-- 生成脚本：backend/scripts/gen_mock_sql.py --split mysql（seed=%d）" % SEED,
        "-- 生成时间：2026-11-18",
        "--",
        "-- ⚠️ 本文件会 TRUNCATE 目标库中的这些业务表，只对演示/测试库执行。",
        "-- 说明：全部数据为 MOCK 演示数据，不代表生产业务结论；演示账号口令统一为 admin123456。",
        "--",
        "-- 行数概览：",
    ]
    for name, rows in data.items():
        header.append(f"--   {name:32s} {len(rows):>6d} 行")
        total_rows += len(rows)
    header.append(f"--   {'合计':32s} {total_rows:>6d} 行 / {len(tables)} 张表")
    header.append("-- ============================================================================")
    header.append("")
    lines.extend(header)

    lines.append("SET NAMES utf8mb4;")
    lines.append("SET FOREIGN_KEY_CHECKS = 0;")
    lines.append("")
    lines.append("-- 1) 清空业务表（MySQL 不支持 RESTART IDENTITY，用 TRUNCATE 自带自增重置）")
    for name in tables:
        lines.append(f"TRUNCATE TABLE `{name}`;")
    lines.append("")
    lines.append("-- 2) 写入模拟数据")
    for name, rows in data.items():
        table = metadata.tables[name]
        cols = list(table.columns)
        col_list = ", ".join(f"`{c.name}`" for c in cols)
        lines.append("")
        lines.append(f"-- {name}：{len(rows)} 行")
        for start in range(0, len(rows), 200):
            batch = rows[start:start + 200]
            values = []
            for row in batch:
                vals = ", ".join(sql_literal_mysql(row[c.name], c) for c in cols)
                values.append(f"({vals})")
            lines.append(f"INSERT INTO `{name}` ({col_list}) VALUES")
            lines.append(",\n".join(values) + ";")
    lines.append("")
    lines.append("-- 3) 显式写入过 id，这里把 AUTO_INCREMENT 推到 max(id)+1")
    for name, rows in data.items():
        if not rows:
            continue
        try:
            max_id = max(int(r["id"]) for r in rows if r.get("id") is not None)
        except (KeyError, TypeError, ValueError):
            continue
        lines.append(f"ALTER TABLE `{name}` AUTO_INCREMENT = {max_id + 1};")
    lines.append("")
    lines.append("SET FOREIGN_KEY_CHECKS = 1;")
    lines.append("")
    lines.append("-- 4) 行数核对")
    lines.append("SELECT '模拟数据写入完成' AS note;")
    for name in tables:
        lines.append(f"SELECT '{name}' AS table_name, COUNT(*) AS rows_count FROM `{name}`;")

    text = "\n".join(lines) + "\n"
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return total_rows, len(tables)


def link_outbox_to_orders(data: OrderedDict) -> None:
    """把 Outbox 事件改成「订单创建」事件，让同步链路有真实的增量可消费。"""
    orders = data.get("orders") or []
    if not orders or "outbox_events" not in data:
        return
    rows = []
    for i, order in enumerate(orders, start=1):
        ordered_at = order.get("ordered_at") or dt.datetime(2026, 11, 17, tzinfo=dt.timezone.utc)
        rows.append({
            "id": i,
            "org_id": 1,
            "event_type": "order.created",
            "aggregate_type": "order",
            "aggregate_id": str(order["id"]),
            "payload": {"order_id": order["id"], "org_id": 1,
                        "ordered_at": ordered_at.isoformat()},
            "status": "PENDING",
            "attempt_count": 0,
            "max_attempts": 5,
            "next_run_at": ordered_at,
            "last_error": None,
            "idempotency_key": f"order.created:{order['id']}",
            "processed_at": None,
            "duration_ms": None,
            "created_at": ordered_at,
            "updated_at": ordered_at,
            "created_by": order.get("created_by"),
            "updated_by": None,
        })
    data["outbox_events"] = rows


def emit(data: OrderedDict, metadata, out_path: str) -> tuple[int, int]:
    total_rows = 0
    tables = list(data.keys())
    lines: list[str] = []
    header = [
        "-- ============================================================================",
        "-- CrossBorder AI Hub · 全模块模拟数据（PostgreSQL）",
        "-- 生成脚本：backend/scripts/gen_mock_sql.py（seed=%d）" % SEED,
        "-- 生成时间：2026-11-18",
        "--",
        "-- ⚠️ 本文件包含 TRUNCATE TABLE ... RESTART IDENTITY CASCADE，会清空目标库全部业务表。",
        "--    仅用于演示/测试库；生产库请勿执行。",
        "-- 说明：全部数据为 MOCK 演示数据，不代表生产业务结论；演示账号口令统一为 admin123456。",
        "--",
        "-- 行数概览：",
    ]
    for name, rows in data.items():
        header.append(f"--   {name:32s} {len(rows):>6d} 行")
        total_rows += len(rows)
    header.append(f"--   {'合计':32s} {total_rows:>6d} 行 / {len(tables)} 张表")
    header.append("-- ============================================================================")
    header.append("")
    lines.extend(header)

    lines.append("BEGIN;")
    lines.append("")
    lines.append("-- 1) 清空全部业务表（含依赖），并重置自增序列")
    for name in tables:
        lines.append(f'TRUNCATE TABLE "{name}" RESTART IDENTITY CASCADE;')
    lines.append("")
    lines.append("-- 2) 写入模拟数据")
    for name, rows in data.items():
        table = metadata.tables[name]
        cols = [c for c in table.columns]
        col_list = ", ".join(f'"{c.name}"' for c in cols)
        lines.append("")
        lines.append(f"-- {name}：{len(rows)} 行")
        chunk = 200
        for start in range(0, len(rows), chunk):
            batch = rows[start:start + chunk]
            values = []
            for row in batch:
                vals = ", ".join(sql_literal(row[c.name], c) for c in cols)
                values.append(f"({vals})")
            lines.append(f'INSERT INTO "{name}" ({col_list}) VALUES')
            lines.append(",\n".join(values) + ";")
    lines.append("")
    lines.append("-- 3) 修正自增序列，避免后续 INSERT 主键冲突")
    for name in tables:
        lines.append(
            f"SELECT setval(pg_get_serial_sequence('\"{name}\"', 'id'), "
            f"COALESCE((SELECT MAX(id) FROM \"{name}\"), 1), true);")
    lines.append("")
    lines.append("COMMIT;")
    lines.append("")
    lines.append("-- 4) 行数核对")
    lines.append("SELECT '模拟数据写入完成' AS note;")
    for name in tables:
        lines.append(f'SELECT \'{name}\' AS table_name, COUNT(*) AS rows FROM "{name}" '
                     f"UNION ALL")
    lines[-1] = lines[-1].rsplit("UNION ALL", 1)[0] + "ORDER BY table_name;"

    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return total_rows, len(tables)


DB_UNIQUES: dict[str, list[tuple[str, ...]]] = {}
DB_URL: str | None = None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="seed/模拟数据.sql")
    ap.add_argument("--scale", type=float, default=1.0, help="业务量倍数")
    ap.add_argument("--db-url", default=None,
                    help="读取唯一约束用的数据库（应与将要执行 SQL 的库一致）")
    ap.add_argument("--split", choices=("all", "mysql", "postgres"), default="all",
                    help="all=单库全量（历史口径）；mysql=只出业务主库表；postgres=只出分析库表")
    args = ap.parse_args()

    metadata = Base.metadata
    global DB_UNIQUES, DB_URL
    DB_URL = args.db_url
    DB_UNIQUES = db_unique_keys(DB_URL)
    order = table_order(metadata)
    data = build_rows(metadata, order, args.scale)

    if args.split != "all":
        from collections import OrderedDict as _OD

        from app.infrastructure.database.table_ownership import MYSQL, owner_of
        want = MYSQL if args.split == "mysql" else "postgresql"
        data = _OD((k, v) for k, v in data.items() if owner_of(k) == want)

    dropped = [k for k in data if k in SEMANTIC_TABLES]
    data = {k: v for k, v in data.items() if k not in SEMANTIC_TABLES}
    if dropped:
        print(f"已跳过 {len(dropped)} 张语义表（由 gen_selection_demo_sql.py 负责）："
              f"{', '.join(sorted(dropped)[:6])} …")

    problems = validate_lengths(data, [t for t in order if t.name in data])
    if problems:
        print(f"生成自检失败：{len(problems)} 处字符串超列长（前 20 条）", file=sys.stderr)
        for p in problems[:20]:
            print("  " + p, file=sys.stderr)
        return 2

    if args.split == "mysql":
        link_outbox_to_orders(data)
        rows, tables = emit_mysql(data, metadata, args.out)
    else:
        rows, tables = emit(data, metadata, args.out)
    print(f"已生成 {args.out}：{tables} 张表 / {rows} 行")
    small = {k: len(v) for k, v in data.items() if len(v) < 100}
    if small:
        print("行数不足 100 的表（配置类/唯一键受限）：", small)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
