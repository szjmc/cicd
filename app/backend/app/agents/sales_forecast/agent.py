from app.agents.base import AgentContext, BaseAgent
from app.agents.sales_forecast.service import SalesForecastService


class SalesForecastAgent(BaseAgent):
    agent_id = "sales_forecast"
    agent_name = "销量预测 Agent"
    description = ("历史销量分析、模型注册与启停、7/14/30 天预测执行、留出窗口回测与 WAPE/MAE/RMSE 评估、"
                   "实际订单采集与人工修正、预测结果 JSON 导出留痕")
    required_permission = "agent:forecast"
    input_schema = {"type": "object", "required": ["action"],
                    "properties": {"action": {"type": "string"}, "model_id": {"type": "integer"}}}
    output_schema = {"type": "object", "properties": {"metrics": {"type": "object"}}}

    def __init__(self):
        super().__init__()
        self.skill_ids = ["forecast.sku_history", "forecast.execute",
                          "forecast.collect_actuals", "forecast.export_json"]

    def execute(self, ctx: AgentContext, payload: dict) -> dict:
        svc = SalesForecastService(ctx.db, ctx.org_id, ctx.user_id)
        action = payload.get("action")
        used = []
        if action == "sku_history":
            used.append("forecast.sku_history")
            res = svc.sku_history(int(payload["sku_id"]), int(payload.get("days", 90)))
        elif action == "execute":
            used.append("forecast.execute")
            run = svc.create_run(int(payload["model_id"]), int(payload.get("horizon_days", 7)),
                                 payload.get("sku_ids"))
            res = svc.execute_run(run.id, payload.get("sku_ids"))
        elif action == "collect_actuals":
            used.append("forecast.collect_actuals")
            res = svc.collect_actuals(int(payload["run_id"]))
        elif action == "export_json":
            used.append("forecast.export_json")
            res = svc.export_json(int(payload["run_id"]))
        else:
            raise ValueError(f"Unsupported action: {action}")
        res["_skills_used"] = used
        return res
