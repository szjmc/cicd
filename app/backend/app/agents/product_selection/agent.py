from app.agents.base import AgentContext, BaseAgent
from app.agents.product_selection.service import ProductSelectionService


class ProductSelectionAgent(BaseAgent):
    agent_id = "product_selection"
    agent_name = "商品选品分析 Agent"
    description = ("服务已有商品选品与自研立项两类决策，围绕市场需求、竞争格局、供应商、动态成本和商品风险五维分析；"
                   "基于组织内已存档事实、明确输入及可追溯来源，缺项保持未知，测试数据默认排除。"
                   "仅读取组织内已存档证据，不发起外部实时搜索/采集，不自动作出选品、采购、立项或上架决定；结论必须经过人工复核。")
    required_permission = "agent:selection"
    input_schema = {"type": "object", "required": [],
                    "properties": {"action": {"type": "string"},
                                   "query": {"type": "string"},
                                   "market": {"type": "string"},
                                   "category": {"type": "string", "description": "留空默认全类目"},
                                   "run_id": {"type": "integer", "description": "可选；默认全组织已存商品"},
                                   "max_items": {"type": "integer", "minimum": 0,
                                                  "description": "0 或留空表示全部"},
                                   "include_test_data": {"type": "boolean", "description": "默认 false；仅在明确要求时包含模拟/测试数据"},
                                   "profile_id": {"type": "integer"},
                                   "weights": {"type": "object", "description": "仅影响研究档案的辅助评分；不改变五维证据"}}}
    output_schema = {"type": "object", "properties": {
        "candidate_list": {"type": "array"},
        "opportunity_assessment": {"type": "object", "description": "需求/竞争/供应商/动态成本/商品风险五维证据评估"},
        "data_completeness": {"type": "object"},
        "review_gate": {"type": "object"}}}

    def __init__(self):
        super().__init__()
        self.skill_ids = [
            "selection.analyze", "selection.profit_calc", "selection.import",
            "selection.screen_market", "selection.market_scan", "selection.competition_analysis",
            "selection.supplier_match", "selection.profit_analysis",
            "selection.risk_report", "selection.score_candidates",
            "selection.review_package",
        ]

    def execute(self, ctx: AgentContext, payload: dict) -> dict:
        payload = payload or {}
        svc = ProductSelectionService(ctx.db, ctx.org_id, ctx.user_id)
        action = payload.get("action") or "screen_market"
        used = []
        if action == "screen_market":
            from app.agents.product_selection.market_screening import MarketScreeningService
            used.append("selection.screen_market")
            res = MarketScreeningService(ctx.db, ctx.org_id, ctx.user_id).run_screening(payload)
        elif action == "analyze":
            used.append("selection.analyze")
            res = svc.analyze(int(payload["profile_id"]), payload.get("weights"),
                              include_test_data=payload.get("include_test_data", False))
        elif action == "import":
            used.append("selection.import")
            import base64
            from app.agents.product_selection.import_service import execute_import
            res = execute_import(ctx.db, ctx.org_id, int(payload["profile_id"]),
                                 payload["file_name"], base64.b64decode(payload["content_base64"]),
                                 ctx.user_id, payload.get("source_type") or "INTERNAL")
        elif action == "profit_calc":
            used.append("selection.profit_calc")
            from app.agents.product_selection.calculators import ProfitInput, calculate_profit
            res = calculate_profit(ProfitInput(
                net_revenue=float(payload.get("net_revenue", 0)),
                unit_cost=payload.get("unit_cost"),
                units_sold=int(payload.get("units_sold", 0)),
                platform_fee_rate=float(payload.get("platform_fee_rate", 0.15)),
                logistics_cost=float(payload.get("logistics_cost", 0.0)),
                currency=payload.get("currency", "CNY")))
        else:
            raise ValueError(f"Unsupported action: {action}")
        res["_skills_used"] = used
        return res
