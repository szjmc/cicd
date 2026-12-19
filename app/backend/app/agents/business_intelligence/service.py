"""
智能问数（自然语言查数据）Agent 服务。

确定性流水线：
  parse_question -> recognize_intent -> plan_query -> 选择工具
  -> 只读查询（BiDAO）-> answer_query -> remember()
不让 LLM 自由决定 SQL：查询计划是代码里的模板，且每条生成的 SQL 仍要过只读、组织隔离的 SQL 守卫。
"""
import json
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.agents.business_intelligence.bi_dao import BiDAO
from app.models.bi import BiConversation, BiConversationTurn, BiQueryLog

# 意图关键词表。更长的关键词优先（更具体），因此
# "哪个平台销售额最高" 必须解析为 PLATFORM_COMPARE，而不是 SALES_SUMMARY。
INTENTS = {
    "SALES_SUMMARY": ["销售额", "营收", "营业额", "卖了多少钱", "revenue", "gmv", "销售金额"],
    "ORDER_COUNT": ["订单量", "订单数", "多少单", "orders", "订单数量"],
    "TOP_PRODUCTS": ["销量最高", "卖得最好", "热销商品", "商品排名", "top 商品", "top products",
                     "热销", "排名", "销量排行"],
    "PLATFORM_COMPARE": ["哪个平台", "各平台", "平台对比", "平台销售额", "平台订单", "平台销售",
                         "platform"],
    "LOW_STOCK": ["库存不足", "缺货", "库存预警", "补货提醒", "low stock", "库存低于"],
    "SALES_TREND": ["趋势", "走势", "trend", "每天", "每周", "按天"],
    "PROFIT_ANALYSIS": ["利润率", "利润", "毛利", "profit", "margin"],
    "INVENTORY_SUMMARY": ["库存汇总", "库存数量", "库存情况", "inventory", "库存"],
}

# 用户明确要求的**分组维度**。确定性规则生成的 SQL 如果没有按这个维度分组，
# 就说明它**没有真正回答这个问题** —— 例如用户问「按店铺拆分」，而默认的
# ORDER_COUNT 是按平台分组。这时宁可走训练分支，也不能拿平台数据冒充店铺数据。
REQUESTED_DIMENSIONS = {
    "store": ["店铺", "门店", "仓", "store", "warehouse"],
    "sku": ["sku", "货号", "规格"],
    "category": ["品类", "类目", "分类", "category"],
    "channel": ["渠道", "channel"],
    "country": ["国家", "国别", "country", "region", "地区"],
    "product": ["商品", "产品", "product"],
    "platform": ["平台", "platform"],
}

# 每条确定性 SQL 实际覆盖的维度。
INTENT_DIMENSIONS = {
    "SALES_SUMMARY": {"currency"},
    "ORDER_COUNT": {"platform"},
    "TOP_PRODUCTS": {"product"},
    "PLATFORM_COMPARE": {"platform"},
    "LOW_STOCK": {"sku", "store", "product"},
    "SALES_TREND": {"date"},
    "PROFIT_ANALYSIS": {"product"},
    "INVENTORY_SUMMARY": {"sku", "product"},
}


METRIC_MAP = {
    "SALES_SUMMARY": "sales_amount",
    "ORDER_COUNT": "order_count",
    "TOP_PRODUCTS": "units_sold",
    "PLATFORM_COMPARE": "order_count",
    "LOW_STOCK": "low_stock_sku",
    "SALES_TREND": "sales_amount",
    "PROFIT_ANALYSIS": "gross_profit",
    "INVENTORY_SUMMARY": "inventory_on_hand",
}


def requested_dimensions(question: str) -> set[str]:
    """解析问题里用户点名的分组维度。"""
    q = (question or "").lower()
    found = set()
    for dim, words in REQUESTED_DIMENSIONS.items():
        if any(w in q for w in words):
            found.add(dim)
    return found


def now_utc():
    return datetime.now(timezone.utc)


class BusinessIntelligenceService:
    def __init__(self, db: Session, org_id: int, user_id: int | None = None):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id
        self.dao = BiDAO(db, org_id)

    # ---------- 必需方法 ----------
    def parse_question(self, question: str) -> dict:
        q = (question or "").strip()
        lowered = q.lower()
        time_range = self._parse_time_range(lowered)
        dimensions = self._parse_dimensions(lowered)
        entities = self._parse_entities(q)
        return {"question": q, "time_range": time_range, "dimensions": dimensions, "entities": entities}

    def recognize_intent(self, parsed: dict) -> dict:
        q = parsed["question"].lower()
        best, best_score, matched = "SALES_SUMMARY", 0, []
        for intent, keywords in INTENTS.items():
            hits = [kw for kw in keywords if kw in q]
            # 关键词越长 => 越具体 => 权重越高
            score = sum(len(kw) for kw in hits)
            if score > best_score:
                best, best_score, matched = intent, score, hits
        if not matched:
            # 一个关键词都没命中：**不代表**它就是销售额问题。
            # 诚实做法是标记成「确定性规则覆盖不到」，交给训练 SQL 分支，
            # 分支也没命中就明确说支持不了，而不是硬凑一个销售额答案。
            return {"intent": "UNSUPPORTED", "confidence": 0.0, "matched": [],
                    "metric": None}
        # 显式维度提示：提到 平台 的问题必须限定平台维度
        if ("平台" in q or "platform" in q) and best == "SALES_SUMMARY":
            best = "PLATFORM_COMPARE"
        return {
            "intent": best,
            "confidence": round(min(0.95, 0.55 + 0.05 * best_score), 2),
            "matched": matched,
            "metric": METRIC_MAP.get(best, "sales_amount"),
        }

    def plan_query(self, parsed: dict, intent: dict) -> dict:
        tr = parsed["time_range"]
        start, end = tr["start"], tr["end"]
        name = intent["intent"]
        sql = None
        chart = "table"

        if name == "UNSUPPORTED":
            # 规则没有覆盖这个问题 → 不生成 SQL，交给训练分支（或明确报不支持）
            return {"intent": name, "metric": intent.get("metric"),
                    "time_range": tr, "tool": None, "sql": None,
                    "chart_type": chart,
                    "notes": ["确定性规则未覆盖该问题，将尝试训练 SQL 分支"]}

        # 维度校验：用户点名了某个分组维度，而这条规则并不按它分组 → 规则没回答这个问题。
        asked = requested_dimensions(parsed.get("question", ""))
        covered = INTENT_DIMENSIONS.get(name, set())
        missing = [d for d in asked if d not in covered]
        if missing:
            return {"intent": "UNSUPPORTED", "metric": intent.get("metric"),
                    "time_range": tr, "tool": None, "sql": None,
                    "chart_type": chart,
                    "notes": [f"确定性规则不支持按 {', '.join(missing)} 分组，将尝试训练 SQL 分支"]}

        if name == "SALES_SUMMARY":
            sql = ("SELECT o.currency AS currency, ROUND(CAST(SUM(o.total_amount) AS DECIMAL(18,2)), 2) AS sales_amount, "
                   "COUNT(*) AS order_count FROM orders o WHERE o.org_id = :org_id "
                   f"AND o.ordered_at >= '{start}' AND o.ordered_at < '{end}' "
                   "AND o.status = 'PAID' GROUP BY o.currency")
            chart = "metric"
        elif name == "ORDER_COUNT":
            sql = ("SELECT p.name AS platform, COUNT(o.id) AS order_count FROM orders o "
                   "JOIN platforms p ON p.id = o.platform_id WHERE o.org_id = :org_id "
                   f"AND o.ordered_at >= '{start}' AND o.ordered_at < '{end}' "
                   "GROUP BY p.name ORDER BY order_count DESC")
            chart = "bar"
        elif name == "TOP_PRODUCTS":
            sql = ("SELECT pr.name AS product, SUM(oi.quantity) AS units_sold, "
                   "ROUND(CAST(SUM(oi.quantity * oi.unit_price) AS DECIMAL(18,2)), 2) AS revenue, o.currency AS currency "
                   "FROM order_items oi JOIN orders o ON o.id = oi.order_id "
                   "JOIN products pr ON pr.id = oi.product_id "
                   "WHERE oi.org_id = :org_id "
                   f"AND o.ordered_at >= '{start}' AND o.ordered_at < '{end}' "
                   "AND o.status = 'PAID' GROUP BY pr.name, o.currency ORDER BY units_sold DESC LIMIT 10")
            chart = "bar"
        elif name == "PLATFORM_COMPARE":
            sql = ("SELECT p.name AS platform, COUNT(o.id) AS order_count, "
                   "ROUND(CAST(SUM(o.total_amount) AS DECIMAL(18,2)), 2) AS sales_amount, o.currency AS currency "
                   "FROM orders o JOIN platforms p ON p.id = o.platform_id WHERE o.org_id = :org_id "
                   f"AND o.ordered_at >= '{start}' AND o.ordered_at < '{end}' "
                   "GROUP BY p.name, o.currency ORDER BY sales_amount DESC")
            chart = "bar"
        elif name == "LOW_STOCK":
            sql = ("SELECT s.sku_code AS sku, pr.name AS product, st.name AS store, "
                   "ip.on_hand AS on_hand, ip.committed AS committed, ip.safety_stock AS safety_stock, "
                   "(ip.on_hand - ip.committed) AS available "
                   "FROM inventory_positions ip JOIN product_skus s ON s.id = ip.sku_id "
                   "JOIN products pr ON pr.id = s.product_id LEFT JOIN stores st ON st.id = ip.store_id "
                   "WHERE ip.org_id = :org_id AND (ip.on_hand - ip.committed) < ip.safety_stock "
                   "ORDER BY available ASC LIMIT 100")
            chart = "table"
        elif name == "SALES_TREND":
            sql = ("SELECT DATE(o.ordered_at) AS d, ROUND(CAST(SUM(o.total_amount) AS DECIMAL(18,2)), 2) AS sales_amount, "
                   "COUNT(*) AS order_count FROM orders o WHERE o.org_id = :org_id "
                   f"AND o.ordered_at >= '{start}' AND o.ordered_at < '{end}' "
                   "AND o.status = 'PAID' GROUP BY DATE(o.ordered_at) ORDER BY d")
            chart = "line"
        elif name == "PROFIT_ANALYSIS":
            sql = ("SELECT pr.name AS product, o.currency AS currency, "
                   "ROUND(CAST(SUM(oi.quantity * (oi.unit_price - COALESCE(oi.cost_price, 0))) AS DECIMAL(18,2)), 2) AS gross_profit, "
                   "ROUND(CAST(SUM(oi.quantity * oi.unit_price) AS DECIMAL(18,2)), 2) AS revenue "
                   "FROM order_items oi JOIN orders o ON o.id = oi.order_id "
                   "JOIN products pr ON pr.id = oi.product_id WHERE oi.org_id = :org_id "
                   f"AND o.ordered_at >= '{start}' AND o.ordered_at < '{end}' "
                   "GROUP BY pr.name, o.currency ORDER BY gross_profit ASC")
            chart = "bar"
        elif name == "INVENTORY_SUMMARY":
            sql = ("SELECT s.sku_code AS sku, pr.name AS product, SUM(ip.on_hand) AS on_hand, "
                   "SUM(ip.in_transit) AS in_transit, SUM(ip.committed) AS committed "
                   "FROM inventory_positions ip JOIN product_skus s ON s.id = ip.sku_id "
                   "JOIN products pr ON pr.id = s.product_id WHERE ip.org_id = :org_id "
                   "GROUP BY s.sku_code, pr.name ORDER BY on_hand ASC LIMIT 100")
            chart = "table"

        return {
            "intent": name,
            "metric": intent.get("metric"),
            "time_range": parsed["time_range"],
            "tool": "bi.readonly_sql",
            "sql": sql,
            "chart_type": chart,
            "notes": ["金额按币种分组统计，禁止跨币种直接汇总"] if "amount" in (sql or "") or "profit" in (sql or "") else [],
        }

    def answer_query(self, question: str, conversation_id: int | None = None,
                     use_trained_sql: bool = True) -> dict:
        """
        问数主流程。

        顺序刻意如此：**确定性规则优先**。只有当规则**生成不出 SQL**（问题超出
        内置意图覆盖）时，才尝试训练 SQL 分支；命中不了就明确告诉用户不支持，
        而不是让模型临时编一条 SQL。
        """
        parsed = self.parse_question(question)
        intent = self.recognize_intent(parsed)
        plan = self.plan_query(parsed, intent)

        conv = None
        if conversation_id:
            conv = self.db.query(BiConversation).filter(
                BiConversation.id == conversation_id, BiConversation.org_id == self.org_id).first()
        if not conv:
            conv = BiConversation(org_id=self.org_id, title=question[:40], created_by=self.user_id)
            self.db.add(conv)
            self.db.commit()
            self.db.refresh(conv)

        self.db.add(BiConversationTurn(org_id=self.org_id, conversation_id=conv.id, role="USER",
                                       content=question, intent=intent["intent"], query_plan=plan))
        self.db.commit()

        trained = None
        if not plan["sql"] and use_trained_sql:
            # 规则覆盖不到 → 尝试训练 SQL 分支（仍受只读校验约束）。
            from app.agents.business_intelligence.trained_sql import run_trained_query
            trained = run_trained_query(self.db, self.org_id, question)
            if trained.get("success"):
                plan = {**plan, "sql": trained["sql"], "chart_type": trained.get("chart_type", "table"),
                        "tool": "bi.trained_sql",
                        "notes": [*plan.get("notes", []),
                                  f"由训练样例 #{trained['example_id']} 生成（相似度 {trained['score']:.2f}），"
                                  "仍受只读校验约束"],
                        "trained_match": {"example_id": trained["example_id"],
                                          "score": trained["score"],
                                          "example_question": trained["example_question"]}}

        if plan["sql"]:
            result = self.dao.run_readonly(plan["sql"])
        else:
            reason = ("该问题暂不支持自动查询：确定性规则与训练 SQL 分支都没覆盖它。"
                      "请尝试销售额/订单量/热销商品/平台对比/库存不足/趋势/利润类问题，"
                      "或先添加对应的训练样例")
            if trained and not trained.get("matched"):
                reason = f"{reason}（训练分支未命中：{trained.get('reason')}）"
            result = {"success": False, "error": reason,
                      "rows": [], "columns": [], "row_count": 0, "sql": ""}

        self.db.add(BiQueryLog(org_id=self.org_id, question=question, intent=intent["intent"],
                               sql_text=result.get("sql"), row_count=result.get("row_count", 0),
                               latency_ms=result.get("latency_ms", 0), success=result["success"],
                               error_message=result.get("error"), created_by=self.user_id))
        self.db.commit()

        if plan.get("tool") == "bi.trained_sql":
            answer_text = self._compose_trained_answer(parsed, result)
        else:
            answer_text = self._compose_answer(parsed, intent, result)
        self.db.add(BiConversationTurn(org_id=self.org_id, conversation_id=conv.id, role="ASSISTANT",
                                       content=answer_text, intent=intent["intent"],
                                       result_summary=json.dumps(result["rows"][:20], ensure_ascii=False, default=str)))
        self.db.commit()

        return {
            "conversation_id": conv.id,
            "question": question,
            "parsed": parsed,
            "intent": intent,
            "query_plan": plan,
            "sql": result.get("sql"),
            "success": result["success"],
            "error": result.get("error"),
            "columns": result.get("columns", []),
            "rows": result.get("rows", []),
            "row_count": result.get("row_count", 0),
            "chart_type": plan["chart_type"],
            "answer": answer_text,
            "has_data": result["success"] and result.get("row_count", 0) > 0,
            "metric_definition": (self._metric_definition(intent["metric"])
                                  if intent.get("metric") else None),
            "trained_sql": ({"matched": trained.get("matched"), "score": trained.get("score"),
                             "example_id": trained.get("example_id"),
                             "reason": trained.get("reason")}
                            if trained else None),
        }

    # ---------- 记忆 ----------
    def recall(self, conversation_id: int, limit: int = 6) -> list[dict]:
        turns = (self.db.query(BiConversationTurn)
                 .filter(BiConversationTurn.conversation_id == conversation_id,
                         BiConversationTurn.org_id == self.org_id)
                 .order_by(BiConversationTurn.id.desc()).limit(limit).all())
        return [{"role": t.role, "content": t.content, "intent": t.intent} for t in reversed(turns)]

    def remember(self, conversation_id: int, role: str, content: str, intent: str | None = None) -> dict:
        conv = self.db.query(BiConversation).filter(
            BiConversation.id == conversation_id, BiConversation.org_id == self.org_id).first()
        if not conv:
            raise ValueError("Conversation not found in current organization")
        turn = BiConversationTurn(org_id=self.org_id, conversation_id=conversation_id, role=role,
                                  content=content, intent=intent, created_by=self.user_id)
        self.db.add(turn)
        self.db.commit()
        self.db.refresh(turn)
        return {"id": turn.id, "conversation_id": conversation_id, "role": role}

    # ---------- 辅助函数 ----------
    def _parse_time_range(self, q: str) -> dict:
        today = now_utc().replace(hour=0, minute=0, second=0, microsecond=0)
        days = 1
        label = "今天"
        if "昨天" in q:
            start, end = today - timedelta(days=1), today
            label = "昨天"
        elif "最近7天" in q or "近7天" in q or "一周" in q or "本周" in q or "last week" in q or "7 days" in q:
            days = 7
            start, end = today - timedelta(days=6), today + timedelta(days=1)
            label = "最近7天"
        elif "最近30天" in q or "近30天" in q or "30天" in q or "一个月" in q or "本月" in q:
            days = 30
            start, end = today - timedelta(days=29), today + timedelta(days=1)
            label = "最近30天"
        elif "最近90天" in q or "90天" in q or "季度" in q:
            days = 90
            start, end = today - timedelta(days=89), today + timedelta(days=1)
            label = "最近90天"
        elif "最近" in q or "近" in q:
            m = re.search(r"最近\s*(\d+)\s*天", q)
            days = int(m.group(1)) if m else 7
            start, end = today - timedelta(days=days - 1), today + timedelta(days=1)
            label = f"最近{days}天"
        elif "全部" in q or "累计" in q or "总" in q:
            start, end = today - timedelta(days=365), today + timedelta(days=1)
            label = "近一年（累计）"
        else:
            start, end = today, today + timedelta(days=1)
        return {"label": label, "days": days,
                "start": start.strftime("%Y-%m-%d %H:%M:%S"),
                "end": end.strftime("%Y-%m-%d %H:%M:%S")}

    def _parse_dimensions(self, q: str) -> list[str]:
        dims = []
        for kw, dim in [("平台", "platform"), ("商品", "product"), ("sku", "sku"), ("店铺", "store"),
                        ("币种", "currency"), ("每天", "date"), ("每日", "date")]:
            if kw in q:
                dims.append(dim)
        return dims or ["aggregate"]

    def _parse_entities(self, q: str) -> dict:
        m = re.search(r"(sku\s*\d+|SKU\d+)", q, re.IGNORECASE)
        return {"sku_code": m.group(1).upper() if m else None}

    def _compose_answer(self, parsed, intent, result) -> str:
        if intent.get("intent") == "UNSUPPORTED":
            return result.get("error") or "该问题暂不支持自动查询。"
        if not result["success"]:
            return f"查询未成功：{result.get('error')}。未返回任何虚构数据。"
        rows = result["rows"]
        if not rows:
            return f"在{parsed['time_range']['label']}范围内没有查询到符合条件的数据（已查询真实数据库，结果为空）。"
        tr = parsed["time_range"]["label"]
        if intent["intent"] == "SALES_SUMMARY":
            parts = [f"{r.get('currency')} {r.get('sales_amount')}（{r.get('order_count')} 单）" for r in rows]
            return f"{tr}销售额：" + "；".join(parts) + "。金额按币种分列，未做跨币种汇总。"
        if intent["intent"] == "ORDER_COUNT":
            top = rows[0]
            return f"{tr}订单量最高的平台是 {top.get('platform')}，共 {top.get('order_count')} 单；共 {len(rows)} 个平台有数据。"
        if intent["intent"] == "TOP_PRODUCTS":
            top3 = rows[:3]
            desc = "、".join(f"{r.get('product')}（{r.get('units_sold')} 件）" for r in top3)
            return f"{tr}销量最高的商品：{desc}。"
        if intent["intent"] == "LOW_STOCK":
            return f"{tr}共有 {len(rows)} 个 SKU/店铺组合库存低于安全库存，最紧缺的是 {rows[0].get('sku')}（可用 {rows[0].get('available')}）。"
        if intent["intent"] == "SALES_TREND":
            return f"{tr}共 {len(rows)} 天有销售数据，首日销售额 {rows[0].get('sales_amount')}，末日销售额 {rows[-1].get('sales_amount')}。"
        if intent["intent"] == "PROFIT_ANALYSIS":
            return f"{tr}毛利最低的商品是 {rows[0].get('product')}，毛利 {rows[0].get('gross_profit')}（{rows[0].get('currency')}）。"
        if intent["intent"] == "PLATFORM_COMPARE":
            return f"{tr}平台对比：共 {len(rows)} 个平台维度组合，销售额最高为 {rows[0].get('platform')} {rows[0].get('sales_amount')}。"
        return f"已返回 {len(rows)} 行数据，详见结果表格。"

    def _compose_trained_answer(self, parsed, result: dict) -> str:
        """
        训练 SQL 分支的答复文案。

        训练样例的列名是**用户自定义**的，不能套用固定模板（否则会出现
        「平台是 None」这种对不上字段的话）。这里按**实际返回的列**来描述：
        第一列当作分组名，其余列当作数值列。
        """
        rows = result.get("rows") or []
        tr = parsed["time_range"]["label"]
        if not rows:
            return f"在{tr}范围内没有查询到符合条件的数据（已查询真实数据库，结果为空）。"
        columns = result.get("columns") or list(rows[0].keys())
        label_col = columns[0] if columns else None
        value_cols = [c for c in columns[1:] if c != label_col]
        if not label_col or not value_cols:
            return f"{tr}查询返回 {len(rows)} 行数据，详见结果表格。"
        value_col = value_cols[0]
        top = rows[0]
        desc = "、".join(f"{r.get(label_col)}（{r.get(value_col)}）" for r in rows[:3])
        tail = "…" if len(rows) > 3 else ""
        return (f"{tr}共 {len(rows)} 行结果，按 {label_col} 维度：{desc}{tail}。"
                f"数值列：{value_col}。数据来自训练样例 SQL 的真实执行结果。")

    def _metric_definition(self, metric_code: str) -> dict | None:
        from app.models.bi import BiMetricDefinition
        m = self.db.query(BiMetricDefinition).filter(
            BiMetricDefinition.org_id == self.org_id,
            BiMetricDefinition.metric_code == metric_code).first()
        if not m:
            return None
        return {"code": m.metric_code, "name": m.metric_name, "formula": m.formula, "unit": m.unit}
