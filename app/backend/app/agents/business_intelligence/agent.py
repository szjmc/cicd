from app.agents.base import AgentContext, BaseAgent
from app.agents.business_intelligence.service import BusinessIntelligenceService


class BusinessIntelligenceAgent(BaseAgent):
    agent_id = "business_intelligence"
    agent_name = "智能问数 Agent"
    description = ("自然语言经营数据查询：意图识别、时间解析、查询计划、只读 SQL 执行、结果分析与图表；"
                   "指标管理、数据绑定（REST/MCP/SIMULATION）、手动同步、模拟应用系统与训练 SQL 分支")
    required_permission = "agent:bi"
    input_schema = {"type": "object", "required": ["question"],
                    "properties": {"question": {"type": "string"}, "conversation_id": {"type": "integer"}}}
    output_schema = {"type": "object", "properties": {"answer": {"type": "string"}, "rows": {"type": "array"}}}

    def __init__(self):
        super().__init__()
        self.skill_ids = ["bi.plan_query", "bi.answer", "bi.readonly_sql", "bi.recall",
                          "bi.remember", "bi.manage_metric", "bi.manage_simulation",
                          "bi.trained_sql"]

    def execute(self, ctx: AgentContext, payload: dict) -> dict:
        svc = BusinessIntelligenceService(ctx.db, ctx.org_id, ctx.user_id)
        parsed = svc.parse_question(payload["question"])
        intent = svc.recognize_intent(parsed)
        plan = svc.plan_query(parsed, intent)
        result = svc.answer_query(payload["question"], payload.get("conversation_id"))
        result["_skills_used"] = ["bi.plan_query", "bi.readonly_sql"]
        return result
