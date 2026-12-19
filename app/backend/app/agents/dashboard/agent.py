from app.agents.base import AgentContext, BaseAgent
from app.agents.dashboard.service import DashboardService


class DashboardAgent(BaseAgent):
    agent_id = "dashboard"
    agent_name = "智能 BI 驾驶舱设计 Agent"
    description = ("拖拽/自然语言编排经营驾驶舱，卡片独立查询、单卡失败隔离、草稿与发布态分离、"
                   "最多 4 卡片并发、卡片数据解读与版本回退")
    required_permission = "agent:dashboard"
    input_schema = {"type": "object", "required": ["action"],
                    "properties": {"action": {"type": "string"}, "description": {"type": "string"}}}
    output_schema = {"type": "object", "properties": {"cards": {"type": "array"}}}

    def __init__(self):
        super().__init__()
        self.skill_ids = ["dashboard.plan_layout", "dashboard.run_cards",
                          "dashboard.describe_card", "dashboard.revert_version"]

    def execute(self, ctx: AgentContext, payload: dict) -> dict:
        svc = DashboardService(ctx.db, ctx.org_id)
        action = payload.get("action")
        used = []
        if action == "plan_layout":
            used.append("dashboard.plan_layout")
            res = svc.plan_from_description(payload.get("description", ""))
        elif action == "run_cards":
            used.append("dashboard.run_cards")
            res = svc.run_cards(payload.get("cards", []), int(payload.get("days", 30)))
        elif action == "describe_card":
            used.append("dashboard.describe_card")
            res = svc.describe_card(payload["card_type"], int(payload.get("days", 30)),
                                    payload.get("config"))
        elif action == "revert_version":
            used.append("dashboard.revert_version")
            res = svc.revert_to_version(int(payload["dashboard_id"]), int(payload["version"]),
                                        ctx.user_id)
        else:
            raise ValueError(f"Unsupported action: {action}")
        res["_skills_used"] = used
        return res
