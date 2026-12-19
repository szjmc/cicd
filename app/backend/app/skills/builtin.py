"""内置技能：每个技能包装一个业务 service（Agent 不得绕过 service）。"""
from app.skills.base import Skill, SkillParameter
from app.skills.registry import register_skill


class CsMessageIngestSkill(Skill):
    skill_id = "cs.message_ingest"
    skill_name = "买家消息接入"
    description = "接入买家消息，匹配会话，识别意图，生成待确认回复草稿"
    parameters = [SkillParameter("content", "string", True, "买家消息内容")]
    required_permissions = ["cs:console:view"]

    def execute(self, ctx, params):
        from app.agents.customer_service.service import CustomerServiceAgentService
        return CustomerServiceAgentService(ctx.db, ctx.org_id, ctx.user_id).ingest_message(params)


class CsKnowledgeSearchSkill(Skill):
    skill_id = "cs.knowledge_search"
    skill_name = "商品知识检索"
    description = "向量检索商品知识库并复核 PostgreSQL 业务事实"
    parameters = [SkillParameter("query", "string", True, "检索问题"),
                  SkillParameter("top_k", "integer", False, "返回条数", 4)]
    required_permissions = ["cs:console:view"]

    def execute(self, ctx, params):
        from app.agents.customer_service.service import CustomerServiceAgentService
        svc = CustomerServiceAgentService(ctx.db, ctx.org_id, ctx.user_id)
        hits = svc.retrieve_knowledge(params["query"], int(params.get("top_k", 4)))
        return {"query": params["query"], "hits": hits, "count": len(hits)}


class CsReplyDraftSkill(Skill):
    skill_id = "cs.reply_draft"
    skill_name = "AI 回复草稿"
    description = "基于知识库与订单事实生成待人工确认的回复草稿"
    parameters = [SkillParameter("content", "string", True, "买家消息"),
                  SkillParameter("conversation_id", "integer", False, "会话 ID（缺省时自动建会话）"),
                  SkillParameter("buyer_id", "string", False, "买家标识"),
                  SkillParameter("channel", "string", False, "渠道", "EMAIL")]
    required_permissions = ["cs:console:view"]

    def execute(self, ctx, params):
        from app.agents.customer_service.service import CustomerServiceAgentService
        svc = CustomerServiceAgentService(ctx.db, ctx.org_id, ctx.user_id)
        if not params.get("conversation_id"):
            # 无会话上下文时走消息接入链路：建会话 + 落消息 + 生成草稿（同一套业务逻辑）
            res = svc.ingest_message({"content": params["content"],
                                      "buyer_id": params.get("buyer_id") or "unknown-buyer",
                                      "channel": params.get("channel", "EMAIL")})
            return {**res, "auto_conversation": True}
        conv = svc.get_conversation(int(params["conversation_id"]))
        if not conv:
            raise ValueError("Conversation not found")
        intent = svc.recognize_intent(params["content"])
        oc = svc.verify_order_facts(params["content"])
        return svc.generate_draft(conv, params["content"], intent, oc)


class CsTranslateSkill(Skill):
    skill_id = "cs.translate"
    skill_name = "多语言翻译"
    description = "将客服文本翻译为目标语言"
    parameters = [SkillParameter("text", "string", True, "原文"),
                  SkillParameter("target_language", "string", True, "目标语言")]
    required_permissions = ["cs:console:view"]

    def execute(self, ctx, params):
        from app.agents.customer_service.service import CustomerServiceAgentService
        return CustomerServiceAgentService(ctx.db, ctx.org_id, ctx.user_id).translate(
            params["text"], params["target_language"])


class CsOrderVerifySkill(Skill):
    skill_id = "cs.order_verify"
    skill_name = "订单事实核验"
    description = "从 PostgreSQL 核验订单真实性（RAG 结果必须复核）"
    parameters = [SkillParameter("content", "string", False, "包含订单号的文本")]
    required_permissions = ["order:view"]

    def execute(self, ctx, params):
        from app.agents.customer_service.service import CustomerServiceAgentService
        return CustomerServiceAgentService(ctx.db, ctx.org_id, ctx.user_id).verify_order_facts(
            params.get("content") or params.get("order_no", ""))


class DashboardDescribeCardSkill(Skill):
    skill_id = "dashboard.describe_card"
    skill_name = "卡片解读生成"
    description = "基于卡片真实查询结果生成业务解读与可核对的事实；没有数据就明说没有"
    parameters = [SkillParameter("card_type", "string", True, "卡片类型"),
                  SkillParameter("days", "integer", False, "统计天数，默认 30"),
                  SkillParameter("config", "object", False, "卡片配置")]
    required_permissions = ["dashboard:view"]

    def execute(self, ctx, params):
        from app.agents.dashboard.service import DashboardService
        return DashboardService(ctx.db, ctx.org_id).describe_card(
            params["card_type"], int(params.get("days", 30)), params.get("config"))


class DashboardRevertVersionSkill(Skill):
    skill_id = "dashboard.revert_version"
    skill_name = "驾驶舱版本回退"
    description = "回退到历史发布版本；生成新版本号，草稿不受影响"
    parameters = [SkillParameter("dashboard_id", "integer", True, "驾驶舱 ID"),
                  SkillParameter("version", "integer", True, "目标版本号")]
    required_permissions = ["dashboard:publish"]

    def execute(self, ctx, params):
        from app.agents.dashboard.service import DashboardService
        return DashboardService(ctx.db, ctx.org_id).revert_to_version(
            int(params["dashboard_id"]), int(params["version"]), ctx.user_id)


class BiManageMetricSkill(Skill):
    skill_id = "bi.manage_metric"
    skill_name = "指标管理"
    description = "维护指标定义（代码、平台、展示规则）、数据绑定与数据点，并可手动同步"
    parameters = [SkillParameter("action", "string", True, "list|create|update|delete|bind|points|sync"),
                  SkillParameter("metric_code", "string", False, "指标编码"),
                  SkillParameter("payload", "object", False, "指标定义或绑定参数")]
    required_permissions = ["bi:query:manage"]

    def execute(self, ctx, params):
        from app.agents.business_intelligence import metrics as M
        action = (params.get("action") or "list").lower()
        code = params.get("metric_code")
        payload = params.get("payload") or {}
        if action == "list":
            return {"metrics": [{"metric_code": m.metric_code, "metric_name": m.metric_name,
                                  "unit": m.unit, "platform_code": m.platform_code,
                                  "is_active": m.is_active} for m in M.list_metrics(ctx.db, ctx.org_id)]}
        if action == "create":
            row = M.create_metric(ctx.db, ctx.org_id, payload, ctx.user_id)
        elif action == "update":
            row = M.update_metric(ctx.db, ctx.org_id, code, payload, ctx.user_id)
        elif action == "delete":
            return M.delete_metric(ctx.db, ctx.org_id, code)
        elif action == "bind":
            row = M.upsert_binding(ctx.db, ctx.org_id, code, payload, ctx.user_id)
        elif action == "points":
            return {"points": [{"point_date": p.point_date, "value": p.value, "source": p.source}
                               for p in M.list_points(ctx.db, ctx.org_id, code)]}
        elif action == "sync":
            return M.sync_metric(ctx.db, ctx.org_id, code, ctx.user_id)
        else:
            raise ValueError(f"Unsupported metric action: {action}")
        return {"metric_code": row.metric_code, "metric_name": row.metric_name,
                "unit": row.unit, "platform_code": row.platform_code,
                "display_rule": row.display_rule, "is_active": row.is_active}


class BiTrainedSqlSkill(Skill):
    skill_id = "bi.trained_sql"
    skill_name = "训练 SQL 分支"
    description = ("用训练样例（问题 → 只读 SQL）回答确定性规则覆盖不到的问题；"
                   "命中后仍受只读校验约束")
    parameters = [SkillParameter("question", "string", True, "自然语言问题"),
                  SkillParameter("action", "string", False, "list|create|update|delete|run")]
    required_permissions = ["bi:query:manage"]

    def execute(self, ctx, params):
        from app.agents.business_intelligence import trained_sql as TS
        action = (params.get("action") or "run").lower()
        if action == "list":
            return {"examples": [{"id": e.id, "question": e.question, "chart_type": e.chart_type,
                                  "is_active": e.is_active} for e in TS.list_examples(ctx.db, ctx.org_id, False)]}
        if action == "create":
            row = TS.create_example(ctx.db, ctx.org_id,
                                    {"question": params["question"], "sql": params.get("sql"),
                                     "chart_type": params.get("chart_type"),
                                     "description": params.get("description")}, ctx.user_id)
            return {"id": row.id, "question": row.question}
        if action == "update":
            row = TS.update_example(ctx.db, ctx.org_id, int(params["id"]),
                                    {"question": params.get("question"), "sql": params.get("sql"),
                                     "chart_type": params.get("chart_type"),
                                     "is_active": params.get("is_active")}, ctx.user_id)
            return {"id": row.id, "question": row.question}
        if action == "delete":
            return TS.delete_example(ctx.db, ctx.org_id, int(params["id"]))
        if action == "run":
            return TS.run_trained_query(ctx.db, ctx.org_id, params["question"])
        raise ValueError(f"Unsupported trained sql action: {action}")


class BiManageSimulationSkill(Skill):
    skill_id = "bi.manage_simulation"
    skill_name = "模拟应用管理"
    description = "发布/测试模拟应用的返回值；返回值必须显式配置，不伪造真实数据"
    parameters = [SkillParameter("action", "string", True, "list|upsert|delete|test"),
                  SkillParameter("app_code", "string", False, "模拟应用编码"),
                  SkillParameter("payload", "object", False, "模拟应用参数")]
    required_permissions = ["bi:query:manage"]

    def execute(self, ctx, params):
        from app.agents.business_intelligence import metrics as M
        action = (params.get("action") or "list").lower()
        code = params.get("app_code")
        payload = params.get("payload") or {}
        if action == "list":
            return {"simulations": [{"app_code": a.app_code, "name": a.name,
                                     "enabled": a.enabled, "return_mode": a.return_mode}
                                    for a in M.list_simulations(ctx.db, ctx.org_id)]}
        if action == "upsert":
            row = M.upsert_simulation(ctx.db, ctx.org_id, payload, ctx.user_id)
        elif action == "delete":
            return M.delete_simulation(ctx.db, ctx.org_id, code)
        elif action == "test":
            return M.test_simulation(ctx.db, ctx.org_id, code)
        else:
            raise ValueError(f"Unsupported simulation action: {action}")
        return {"app_code": row.app_code, "name": row.name, "enabled": row.enabled,
                "return_mode": row.return_mode}


class CsRecommendProductsSkill(Skill):
    skill_id = "cs.recommend_products"
    skill_name = "售前商品推荐"
    description = "按买家描述、预算与店铺，从真实商品/库存/订单事实中召回并排序前 3 个商品"
    parameters = [SkillParameter("query", "string", False, "买家需求描述（用于匹配与解析预算）"),
                  SkillParameter("budget", "number", False, "预算上限（不给则从描述里解析）"),
                  SkillParameter("store_code", "string", False, "店铺代码（不给则从描述里解析）"),
                  SkillParameter("limit", "integer", False, "推荐条数", 3)]
    required_permissions = ["cs:console:view"]

    def execute(self, ctx, params):
        from app.agents.customer_service.recommend_service import recommend_products
        budget = params.get("budget")
        return recommend_products(
            ctx.db, ctx.org_id, query=params.get("query"),
            budget=float(budget) if budget not in (None, "") else None,
            store_code=params.get("store_code"),
            limit=int(params.get("limit", 3)))


class BiPlanQuerySkill(Skill):
    skill_id = "bi.plan_query"
    skill_name = "查询计划生成"
    description = "将自然语言问题转为确定性查询计划"
    parameters = [SkillParameter("question", "string", True, "问题")]
    required_permissions = ["bi:query:view"]

    def execute(self, ctx, params):
        from app.agents.business_intelligence.service import BusinessIntelligenceService
        svc = BusinessIntelligenceService(ctx.db, ctx.org_id, ctx.user_id)
        parsed = svc.parse_question(params["question"])
        intent = svc.recognize_intent(parsed)
        return {"parsed": parsed, "intent": intent, "plan": svc.plan_query(parsed, intent)}


class BiReadonlySqlSkill(Skill):
    skill_id = "bi.readonly_sql"
    skill_name = "只读数据查询"
    description = "执行经 SQL Guard 校验的只读组织隔离查询"
    parameters = [SkillParameter("sql", "string", True, "SELECT 语句")]
    required_permissions = ["bi:query:view"]

    def execute(self, ctx, params):
        from app.agents.business_intelligence.bi_dao import BiDAO
        return BiDAO(ctx.db, ctx.org_id).run_readonly(params["sql"])


class BiRecallSkill(Skill):
    skill_id = "bi.recall"
    skill_name = "会话记忆读取"
    parameters = [SkillParameter("conversation_id", "integer", True, "会话 ID")]
    required_permissions = ["bi:query:view"]

    def execute(self, ctx, params):
        from app.agents.business_intelligence.service import BusinessIntelligenceService
        return {"turns": BusinessIntelligenceService(ctx.db, ctx.org_id, ctx.user_id).recall(
            int(params["conversation_id"]))}


class BiRememberSkill(Skill):
    skill_id = "bi.remember"
    skill_name = "会话记忆写入"
    parameters = [SkillParameter("conversation_id", "integer", True, "会话 ID"),
                  SkillParameter("role", "string", True, "USER/ASSISTANT"),
                  SkillParameter("content", "string", True, "内容")]
    required_permissions = ["bi:query:view"]

    def execute(self, ctx, params):
        from app.agents.business_intelligence.service import BusinessIntelligenceService
        return BusinessIntelligenceService(ctx.db, ctx.org_id, ctx.user_id).remember(
            int(params["conversation_id"]), params["role"], params["content"], params.get("intent"))


class DashboardPlanLayoutSkill(Skill):
    skill_id = "dashboard.plan_layout"
    skill_name = "自然语言编排驾驶舱"
    description = "根据自然语言描述生成卡片布局方案"
    parameters = [SkillParameter("description", "string", True, "描述")]
    required_permissions = ["dashboard:manage"]

    def execute(self, ctx, params):
        from app.agents.dashboard.service import DashboardService
        return DashboardService(ctx.db, ctx.org_id).plan_from_description(params["description"])


class DashboardRunCardsSkill(Skill):
    skill_id = "dashboard.run_cards"
    skill_name = "驾驶舱卡片数据刷新"
    description = "并发执行卡片查询（最多 4 并发，单卡失败隔离）"
    parameters = [SkillParameter("cards", "array", True, "卡片列表"),
                  SkillParameter("days", "integer", False, "时间范围天数", 30)]
    required_permissions = ["dashboard:view"]

    def execute(self, ctx, params):
        from app.agents.dashboard.service import DashboardService
        return DashboardService(ctx.db, ctx.org_id).run_cards(params["cards"], int(params.get("days", 30)))


class SelectionAnalyzeSkill(Skill):
    skill_id = "selection.analyze"
    skill_name = "研究档案/自研立项五维分析"
    description = "综合需求、竞争、供应商、动态成本、商品风险；缺失证据保持未知并等待人工复核"
    parameters = [SkillParameter("profile_id", "integer", True, "研究/自研立项档案 ID"),
                  SkillParameter("weights", "object", False, "评分权重"),
                  SkillParameter("include_test_data", "boolean", False, "是否显式包含模拟/测试事实", False)]
    required_permissions = ["selection:manage"]

    def execute(self, ctx, params):
        from app.agents.product_selection.service import ProductSelectionService
        svc = ProductSelectionService(ctx.db, ctx.org_id, ctx.user_id)
        kwargs = {}
        if "include_test_data" in params:
            from app.agents.product_selection.research_assessment import parse_include_test_data
            kwargs["include_test_data"] = parse_include_test_data(params.get("include_test_data"))
        return svc.analyze(int(params["profile_id"]), params.get("weights"), **kwargs)


class SelectionProfitCalcSkill(Skill):
    skill_id = "selection.profit_calc"
    skill_name = "利润测算"
    description = "确定性利润测算；成本未知时返回 warning，不伪造利润"
    parameters = [SkillParameter("net_revenue", "number", True, "净收入"),
                  SkillParameter("units_sold", "integer", True, "销量")]
    required_permissions = ["selection:manage"]

    def execute(self, ctx, params):
        from app.agents.product_selection.calculators import ProfitInput, calculate_profit
        return calculate_profit(ProfitInput(net_revenue=float(params["net_revenue"]),
                                            unit_cost=params.get("unit_cost"),
                                            units_sold=int(params["units_sold"]),
                                            platform_fee_rate=float(params.get("platform_fee_rate", 0.15)),
                                            logistics_cost=float(params.get("logistics_cost", 0)),
                                            currency=params.get("currency", "CNY")))


class SelectionMarketScanSkill(Skill):
    skill_id = "selection.market_scan"
    skill_name = "已存档市场商品筛选"
    description = "默认全类目筛选当前组织已保存商品；可选限定任务，不启动外部采集"
    parameters = [SkillParameter("query", "string", False, "用户筛选请求"),
                  SkillParameter("market", "string", False, "目标市场，如 US"),
                  SkillParameter("category", "string", False, "目标类目；留空默认全类目"),
                  SkillParameter("run_id", "integer", False, "可选：限定选品任务 ID"),
                  SkillParameter("max_items", "integer", False, "候选返回上限；留空或 0 表示全部"),
                  SkillParameter("include_test_data", "boolean", False, "是否包含模拟数据", False)]
    required_permissions = ["product:view"]

    def execute(self, ctx, params):
        from app.agents.product_selection.market_screening import MarketScreeningService
        return MarketScreeningService(ctx.db, ctx.org_id, ctx.user_id).market_scan(
            query=params.get("query"), market=params.get("market"),
            category=params.get("category"), run_id=params.get("run_id"),
            max_items=params.get("max_items"),
            include_test_data=bool(params.get("include_test_data", False)))


class SelectionScreenMarketSkill(Skill):
    skill_id = "selection.screen_market"
    skill_name = "候选市场综合分析"
    description = "按 ASIN 批量匹配已存 DataHub 1688 货源并生成待运营审核清单；默认全类目，不触发实时搜索"
    parameters = [SkillParameter("query", "string", False, "用户筛选请求"),
                  SkillParameter("market", "string", False, "目标市场，如 US"),
                  SkillParameter("category", "string", False, "目标类目；留空默认全类目"),
                  SkillParameter("run_id", "integer", False, "可选：限定选品任务 ID；默认组织全量"),
                  SkillParameter("max_items", "integer", False, "候选返回上限；留空或 0 表示全部"),
                  SkillParameter("include_test_data", "boolean", False, "是否包含模拟数据", False)]
    required_permissions = ["product:view"]

    def execute(self, ctx, params):
        from app.agents.product_selection.market_screening import MarketScreeningService
        return MarketScreeningService(ctx.db, ctx.org_id, ctx.user_id).run_screening(params)


class SelectionCompetitionAnalysisSkill(Skill):
    skill_id = "selection.competition_analysis"
    skill_name = "销量与竞品样本分析"
    description = "分析已存档购买量区间、价格、类目排名与样本内竞品；不把样本计数冒充市场总量"
    parameters = [SkillParameter("item_ids", "array", True, "候选商品 ID 列表")]
    required_permissions = ["product:view"]

    def execute(self, ctx, params):
        from app.agents.product_selection.market_screening import MarketScreeningService
        return MarketScreeningService(ctx.db, ctx.org_id, ctx.user_id).competition_analysis(
            params.get("item_ids") or [])


class SelectionSupplierMatchSkill(Skill):
    skill_id = "selection.supplier_match"
    skill_name = "已存档供应商匹配"
    description = "读取现有 1688 报价并核对同款/同规格标记；不自动搜索或选择供应商"
    parameters = [SkillParameter("item_ids", "array", True, "候选商品 ID 列表")]
    required_permissions = ["product:view"]

    def execute(self, ctx, params):
        from app.agents.product_selection.market_screening import MarketScreeningService
        return MarketScreeningService(ctx.db, ctx.org_id, ctx.user_id).supplier_match(
            params.get("item_ids") or [])


class SelectionProfitAnalysisSkill(Skill):
    skill_id = "selection.profit_analysis"
    skill_name = "候选商品成本与利润分析"
    description = "用已保存成本模型和明确输入运行成本算法；未知项保持未知，不写入测算记录"
    parameters = [SkillParameter("item_ids", "array", True, "候选商品 ID 列表"),
                  SkillParameter("supplier_matches", "object", False, "已存档供应商匹配结果")]
    required_permissions = ["product:view"]

    def execute(self, ctx, params):
        from app.agents.product_selection.market_screening import MarketScreeningService
        return MarketScreeningService(ctx.db, ctx.org_id, ctx.user_id).profit_analysis(
            params.get("item_ids") or [], params.get("supplier_matches"))


class SelectionRiskReportSkill(Skill):
    skill_id = "selection.risk_report"
    skill_name = "商标专利与认证风险汇总"
    description = "汇总已有风险检查记录；未检查不等于无风险，不输出法律结论"
    parameters = [SkillParameter("item_ids", "array", True, "候选商品 ID 列表")]
    required_permissions = ["product:view"]

    def execute(self, ctx, params):
        from app.agents.product_selection.market_screening import MarketScreeningService
        return MarketScreeningService(ctx.db, ctx.org_id, ctx.user_id).risk_report(
            params.get("item_ids") or [])


class SelectionScoringSkill(Skill):
    skill_id = "selection.score_candidates"
    skill_name = "候选商品初筛评分"
    description = "复用选品评分算法并应用成本/证据硬门槛；只输出初筛建议"
    parameters = [SkillParameter("item_ids", "array", True, "候选商品 ID 列表"),
                  SkillParameter("supplier_matches", "object", False, "供应商匹配结果"),
                  SkillParameter("profit_analysis", "object", False, "成本利润结果"),
                  SkillParameter("risk_report", "object", False, "风险检查结果"),
                  SkillParameter("competition_analysis", "object", False, "竞争分析结果")]
    required_permissions = ["product:view"]

    def execute(self, ctx, params):
        from app.agents.product_selection.market_screening import MarketScreeningService
        return MarketScreeningService(ctx.db, ctx.org_id, ctx.user_id).score_candidates(
            params.get("item_ids") or [], params.get("supplier_matches"),
            params.get("profit_analysis"), params.get("risk_report"),
            params.get("competition_analysis"))


class SelectionReviewPackageSkill(Skill):
    skill_id = "selection.review_package"
    skill_name = "人工审核候选清单"
    description = "交付候选、利润、风险、供应商、推荐理由与数据完整度；最终决策留给运营人员"
    parameters = [SkillParameter("item_ids", "array", True, "候选商品 ID 列表"),
                  SkillParameter("market_scan", "object", False, "市场筛选结果"),
                  SkillParameter("competition_analysis", "object", False, "竞争分析结果"),
                  SkillParameter("supplier_matches", "object", False, "供应商匹配结果"),
                  SkillParameter("profit_analysis", "object", False, "利润分析结果"),
                  SkillParameter("risk_report", "object", False, "风险汇总结果"),
                  SkillParameter("scoring", "object", False, "初筛评分结果")]
    required_permissions = ["product:view"]

    def execute(self, ctx, params):
        from app.agents.product_selection.market_screening import MarketScreeningService
        return MarketScreeningService(ctx.db, ctx.org_id, ctx.user_id).review_package(
            item_ids=params.get("item_ids") or [], market_scan=params.get("market_scan"),
            competition_analysis=params.get("competition_analysis"),
            supplier_matches=params.get("supplier_matches"),
            profit_analysis=params.get("profit_analysis"),
            risk_report=params.get("risk_report"), scoring=params.get("scoring"))


class ForecastSkuHistorySkill(Skill):
    skill_id = "forecast.sku_history"
    skill_name = "SKU 历史销量查询"
    parameters = [SkillParameter("sku_id", "integer", True, "SKU ID"),
                  SkillParameter("days", "integer", False, "天数", 90)]
    required_permissions = ["forecast:manage"]

    def execute(self, ctx, params):
        from app.agents.sales_forecast.service import SalesForecastService
        return SalesForecastService(ctx.db, ctx.org_id, ctx.user_id).sku_history(
            int(params["sku_id"]), int(params.get("days", 90)))


class ForecastExecuteSkill(Skill):
    skill_id = "forecast.execute"
    skill_name = "执行销量预测"
    parameters = [SkillParameter("model_id", "integer", True, "模型 ID"),
                  SkillParameter("horizon_days", "integer", True, "预测周期 7/14/30")]
    required_permissions = ["forecast:manage"]

    def execute(self, ctx, params):
        from app.agents.sales_forecast.service import SalesForecastService
        svc = SalesForecastService(ctx.db, ctx.org_id, ctx.user_id)
        run = svc.create_run(int(params["model_id"]), int(params["horizon_days"]), params.get("sku_ids"))
        return svc.execute_run(run.id, params.get("sku_ids"))


class ReplenishmentCalculateSkill(Skill):
    skill_id = "replenishment.calculate"
    skill_name = "补货数量与金额计算"
    description = "确定性公式计算补货量与金额，智能补货必须读取已保存预测"
    parameters = [SkillParameter("sku_id", "integer", True, "SKU ID"),
                  SkillParameter("plan_type", "string", True, "NORMAL/SMART")]
    required_permissions = ["replenishment:manage"]

    def execute(self, ctx, params):
        from app.agents.replenishment.service import ReplenishmentService
        return ReplenishmentService(ctx.db, ctx.org_id, ctx.user_id).preview(
            int(params["sku_id"]), params["plan_type"], params.get("store_id"),
            params.get("forecast_run_id"), int(params.get("safety_days", 7)))


class ReplenishmentAiNoteSkill(Skill):
    skill_id = "replenishment.ai_note"
    skill_name = "采购说明生成"
    description = "AI 仅生成采购说明文本，不参与数量与金额计算"
    parameters = [SkillParameter("plan_id", "integer", True, "补货计划 ID")]
    required_permissions = ["replenishment:manage"]

    def execute(self, ctx, params):
        from app.agents.replenishment.service import ReplenishmentService
        return ReplenishmentService(ctx.db, ctx.org_id, ctx.user_id).generate_ai_note(int(params["plan_id"]))


class ForecastCollectActualsSkill(Skill):
    skill_id = "forecast.collect_actuals"
    skill_name = "实际订单采集"
    description = "从真实订单采集实际销量回填预测结果；采集不到的日期保持空值不补零"
    parameters = [SkillParameter("run_id", "integer", True, "预测运行 ID")]
    required_permissions = ["forecast:manage"]

    def execute(self, ctx, params):
        from app.agents.sales_forecast.service import SalesForecastService
        return SalesForecastService(ctx.db, ctx.org_id, ctx.user_id).collect_actuals(int(params["run_id"]))


class ForecastExportJsonSkill(Skill):
    skill_id = "forecast.export_json"
    skill_name = "预测结果 JSON 导出"
    description = "导出一次预测运行的完整 JSON 留痕（模型、指标、逐条预测与实际值）"
    parameters = [SkillParameter("run_id", "integer", True, "预测运行 ID")]
    required_permissions = ["forecast:manage"]

    def execute(self, ctx, params):
        from app.agents.sales_forecast.service import SalesForecastService
        return SalesForecastService(ctx.db, ctx.org_id, ctx.user_id).export_json(int(params["run_id"]))


class ReplenishmentRouteCompareSkill(Skill):
    skill_id = "replenishment.route_compare"
    skill_name = "多运输路线方案对比"
    description = "对比海运/空运/铁路/卡航/公路的成本、时效与缺货风险；成本只来自真实成本卡"
    parameters = [SkillParameter("sku_id", "integer", True, "SKU ID"),
                  SkillParameter("qty", "integer", False, "补货数量（不给则按公式试算）"),
                  SkillParameter("store_id", "integer", False, "店铺 ID"),
                  SkillParameter("forecast_run_id", "integer", False, "预测任务 ID"),
                  SkillParameter("safety_days", "integer", False, "安全库存天数", 7)]
    required_permissions = ["replenishment:manage"]

    def execute(self, ctx, params):
        from app.agents.replenishment.service import ReplenishmentService
        return ReplenishmentService(ctx.db, ctx.org_id, ctx.user_id).route_options(
            int(params["sku_id"]), params.get("qty"), params.get("store_id"),
            params.get("forecast_run_id"), int(params.get("safety_days", 7)))


class ContentSalesPointsSkill(Skill):
    skill_id = "content.sales_points"
    skill_name = "商品卖点提取"
    parameters = [SkillParameter("product_id", "integer", True, "商品 ID")]
    required_permissions = ["content:manage"]

    def execute(self, ctx, params):
        from app.agents.content_generation.service import ContentGenerationService
        return ContentGenerationService(ctx.db, ctx.org_id, ctx.user_id).extract_sales_points(int(params["product_id"]))


class ContentListingSkill(Skill):
    skill_id = "content.generate_listing"
    skill_name = "Listing 生成"
    parameters = [SkillParameter("product_id", "integer", True, "商品 ID")]
    required_permissions = ["content:manage"]

    def execute(self, ctx, params):
        from app.agents.content_generation.service import ContentGenerationService
        return ContentGenerationService(ctx.db, ctx.org_id, ctx.user_id).generate_listing(params)


class ContentMultiLanguageSkill(Skill):
    skill_id = "content.generate_multi_language"
    skill_name = "多语言文案批量生成"
    description = "一次生成多语言 Listing；每种语言独立生成、独立合规检查、独立留痕"
    parameters = [SkillParameter("product_id", "integer", True, "商品 ID"),
                  SkillParameter("languages", "array", False, "语言码列表，如 [\"en\",\"de\"]"),
                  SkillParameter("markets", "array", False, "市场码列表，如 [\"US\",\"DE\"]"),
                  SkillParameter("platform_code", "string", False, "平台代码")]
    required_permissions = ["content:manage"]

    def execute(self, ctx, params):
        from app.agents.content_generation.multilang import generate_multi_language_listing
        return generate_multi_language_listing(ctx.db, ctx.org_id, ctx.user_id, params)


class ContentTranslateSkill(Skill):
    skill_id = "content.translate"
    skill_name = "多语言翻译"
    description = "把既有文案翻译成多语言，保留原文用于追溯"
    parameters = [SkillParameter("text", "string", True, "原文"),
                  SkillParameter("languages", "array", False, "语言码列表"),
                  SkillParameter("markets", "array", False, "市场码列表")]
    required_permissions = ["content:manage"]

    def execute(self, ctx, params):
        from app.agents.content_generation.multilang import translate_content
        return translate_content(ctx.db, ctx.org_id, ctx.user_id, params)


class ContentVideoSkill(Skill):
    skill_id = "content.generate_video"
    skill_name = "商品短视频生成"
    description = "走 ComfyUI 视频工作流生成短视频素材；未配置时明确失败，不产出占位视频"
    parameters = [SkillParameter("product_id", "integer", True, "商品 ID"),
                  SkillParameter("prompt", "string", False, "视频提示词")]
    required_permissions = ["content:manage"]

    def execute(self, ctx, params):
        from app.agents.content_generation.service import ContentGenerationService
        return ContentGenerationService(ctx.db, ctx.org_id, ctx.user_id).generate_video(params)


class SelectionImportSkill(Skill):
    skill_id = "selection.import"
    skill_name = "选品数据导入"
    description = "CSV / XLSX 导入周维度商品事实，按档案+周去重覆盖，并登记来源"
    parameters = [SkillParameter("profile_id", "integer", True, "选品档案 ID"),
                  SkillParameter("file_name", "string", True, "文件名"),
                  SkillParameter("content_base64", "string", True, "文件内容（base64）"),
                  SkillParameter("source_type", "string", False, "INTERNAL|PAID_EXTERNAL|OPEN_PUBLIC|MOCK")]
    required_permissions = ["selection:manage"]

    def execute(self, ctx, params):
        import base64
        from app.agents.product_selection.import_service import execute_import
        raw = base64.b64decode(params["content_base64"])
        return execute_import(ctx.db, ctx.org_id, int(params["profile_id"]),
                              params["file_name"], raw, ctx.user_id,
                              params.get("source_type") or "INTERNAL")


class ContentImagePromptSkill(Skill):
    skill_id = "content.generate_image_prompt"
    skill_name = "图片提示词生成"
    parameters = [SkillParameter("product_id", "integer", True, "商品 ID")]
    required_permissions = ["content:manage"]

    def execute(self, ctx, params):
        from app.agents.content_generation.service import ContentGenerationService
        return ContentGenerationService(ctx.db, ctx.org_id, ctx.user_id).generate_image_prompt(params)


class ContentImageSkill(Skill):
    skill_id = "content.generate_image"
    skill_name = "商品图片生成"
    parameters = [SkillParameter("product_id", "integer", True, "商品 ID")]
    required_permissions = ["content:manage"]

    def execute(self, ctx, params):
        from app.agents.content_generation.service import ContentGenerationService
        return ContentGenerationService(ctx.db, ctx.org_id, ctx.user_id).generate_image(params)


class ContentComplianceSkill(Skill):
    skill_id = "content.compliance"
    skill_name = "内容合规初筛"
    parameters = [SkillParameter("task_id", "integer", True, "内容任务 ID")]
    required_permissions = ["content:manage"]

    def execute(self, ctx, params):
        from app.agents.content_generation.service import ContentGenerationService
        return ContentGenerationService(ctx.db, ctx.org_id, ctx.user_id).check_compliance(int(params["task_id"]))



class BiAnswerSkill(Skill):
    skill_id = "bi.answer"
    skill_name = "问答编排执行"
    description = "解析 → 意图 → 查询计划 → 只读 SQL → 结论（整条链路保留原有业务逻辑）"
    parameters = [SkillParameter("question", "string", True, "问题"),
                  SkillParameter("conversation_id", "integer", False, "会话 ID")]
    required_permissions = ["bi:query:view"]

    def execute(self, ctx, params):
        from app.agents.business_intelligence.service import BusinessIntelligenceService
        return BusinessIntelligenceService(ctx.db, ctx.org_id, ctx.user_id).answer_query(
            params["question"], params.get("conversation_id"))


class KnowledgeSearchSkill(Skill):
    skill_id = "knowledge.search"
    skill_name = "RAG 知识检索"
    description = "FAQ/政策/手册切片向量检索 + PostgreSQL 业务事实回查（订单号/SKU/商品）"
    parameters = [SkillParameter("query", "string", True, "检索问题"),
                  SkillParameter("top_k", "integer", False, "返回条数", 4),
                  SkillParameter("knowledge_base_id", "integer", False, "知识库 ID")]
    required_permissions = ["cs:console:view", "replenishment:manage", "agent:customer_service"]

    def execute(self, ctx, params):
        from app.services.rag_service import RagService
        return RagService(ctx.db, ctx.org_id, ctx.user_id).search(
            params["query"], base_id=params.get("knowledge_base_id"),
            top_k=int(params.get("top_k", 4)))


class KnowledgeIngestSkill(Skill):
    skill_id = "knowledge.ingest"
    skill_name = "知识文档入库"
    description = "MinIO 原文 → 解析 → 切片 → Embedding → 索引（失败必须显式报错）"
    parameters = [SkillParameter("title", "string", True, "标题"),
                  SkillParameter("object_id", "integer", False, "MinIO 对象 ID"),
                  SkillParameter("text", "string", False, "正文（无原文时）"),
                  SkillParameter("doc_type", "string", False, "FAQ/POLICY/MANUAL/PRODUCT/OTHER")]
    required_permissions = ["cs:knowledge:manage"]

    def execute(self, ctx, params):
        from app.services.rag_service import RagService
        return RagService(ctx.db, ctx.org_id, ctx.user_id).ingest(
            title=params["title"], storage_object_id=params.get("object_id"),
            text=params.get("text"), doc_type=params.get("doc_type", "FAQ"),
            base_id=params.get("knowledge_base_id"))


# ------------------------------- 阶段六：补货引擎（公式化版本）统一入口 -------------------------------
class ReplenishmentCalculateV2Skill(Skill):
    skill_id = "replenishment.calculate_v2"
    skill_name = "补货引擎试算（阶段五公式）"
    description = "IP/SS/ROP/S/Q + 7 类约束收敛；SMART 必须引用成功预测"
    parameters = [SkillParameter("sku_ids", "array", True, "SKU 列表"),
                  SkillParameter("plan_type", "string", False, "SMART/NORMAL", "SMART"),
                  SkillParameter("forecast_task_id", "integer", False, "预测任务 ID"),
                  SkillParameter("rule_id", "integer", False, "补货规则 ID")]
    required_permissions = ["replenishment:manage"]

    def execute(self, ctx, params):
        from app.services.replenishment_service import ReplenishmentTaskService
        return ReplenishmentTaskService(ctx.db, ctx.org_id, ctx.user_id).preview(
            [int(s) for s in params["sku_ids"]], params.get("plan_type", "SMART"),
            None, None, params.get("forecast_task_id"), params.get("rule_id"))


for _skill_cls in [
    CsMessageIngestSkill, CsKnowledgeSearchSkill, CsReplyDraftSkill, CsTranslateSkill, CsOrderVerifySkill,
    CsRecommendProductsSkill,
    BiPlanQuerySkill, BiReadonlySqlSkill, BiRecallSkill, BiRememberSkill,
    BiManageMetricSkill, BiManageSimulationSkill, BiTrainedSqlSkill,
    DashboardPlanLayoutSkill, DashboardRunCardsSkill,
    DashboardDescribeCardSkill, DashboardRevertVersionSkill,
    SelectionAnalyzeSkill, SelectionProfitCalcSkill,
    SelectionMarketScanSkill, SelectionScreenMarketSkill,
    SelectionCompetitionAnalysisSkill, SelectionSupplierMatchSkill,
    SelectionProfitAnalysisSkill, SelectionRiskReportSkill, SelectionScoringSkill,
    SelectionReviewPackageSkill,
    ForecastSkuHistorySkill, ForecastExecuteSkill,
    ForecastCollectActualsSkill, ForecastExportJsonSkill,
    ReplenishmentCalculateSkill, ReplenishmentAiNoteSkill, ReplenishmentRouteCompareSkill,
    ContentSalesPointsSkill, ContentListingSkill, ContentImagePromptSkill, ContentImageSkill, ContentComplianceSkill,
    ContentMultiLanguageSkill, ContentTranslateSkill, ContentVideoSkill,
    SelectionImportSkill,
    BiAnswerSkill, KnowledgeSearchSkill, KnowledgeIngestSkill, ReplenishmentCalculateV2Skill,
]:
    register_skill(_skill_cls())
