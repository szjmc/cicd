from app.agents.base import AgentContext, BaseAgent
from app.agents.replenishment.service import ReplenishmentService


class ReplenishmentAgent(BaseAgent):
    agent_id = "replenishment"
    agent_name = "智能补货 Agent"
    description = ("读取已保存预测计算安全库存与补货量/金额，对比海运/空运/铁路/卡航/公路的多运输方案，"
                   "支持审批流转、采购履约、验收与物流跟踪")
    required_permission = "agent:replenishment"
    input_schema = {"type": "object", "required": ["action"],
                    "properties": {"action": {"type": "string"}, "sku_id": {"type": "integer"}}}
    output_schema = {"type": "object", "properties": {"calculation": {"type": "object"}}}

    def __init__(self):
        super().__init__()
        self.skill_ids = ["replenishment.calculate", "replenishment.calculate_v2",
                          "replenishment.ai_note", "replenishment.route_compare"]

    def execute(self, ctx: AgentContext, payload: dict) -> dict:
        svc = ReplenishmentService(ctx.db, ctx.org_id, ctx.user_id)
        action = payload.get("action")
        used = []
        if action == "preview":
            used.append("replenishment.calculate")
            res = svc.preview(int(payload["sku_id"]), payload.get("plan_type", "SMART"),
                              payload.get("store_id"), payload.get("forecast_run_id"),
                              int(payload.get("safety_days", 7)))
        elif action == "route_compare":
            used.append("replenishment.route_compare")
            res = svc.route_options(int(payload["sku_id"]), payload.get("qty"),
                                    payload.get("store_id"), payload.get("forecast_run_id"),
                                    int(payload.get("safety_days", 7)))
        elif action == "ai_note":
            used.append("replenishment.ai_note")
            res = svc.generate_ai_note(int(payload["plan_id"]))
        else:
            raise ValueError(f"Unsupported action: {action}")
        res["_skills_used"] = used
        return res
