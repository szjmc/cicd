from app.agents.base import AgentContext, BaseAgent
from app.agents.customer_service.service import CustomerServiceAgentService


class CustomerServiceAgent(BaseAgent):
    agent_id = "customer_service"
    agent_name = "智能客服 Agent"
    description = ("买家消息接入、意图识别、RAG 商品知识检索、售前商品推荐、订单事实核验、"
                   "多语言翻译、AI 回复草稿与售后审批")
    required_permission = "agent:customer_service"
    input_schema = {"type": "object", "required": ["action"],
                    "properties": {"action": {"type": "string"}, "content": {"type": "string"},
                                   "conversation_id": {"type": "integer"}}}
    output_schema = {"type": "object", "properties": {"intent": {"type": "object"}, "draft": {"type": "object"}}}

    def __init__(self):
        super().__init__()
        self.skill_ids = ["cs.message_ingest", "cs.knowledge_search", "knowledge.search",
                          "cs.reply_draft", "cs.translate", "cs.order_verify",
                          "cs.recommend_products"]

    def execute(self, ctx: AgentContext, payload: dict) -> dict:
        svc = CustomerServiceAgentService(ctx.db, ctx.org_id, ctx.user_id)
        action = payload.get("action")
        used = []
        if action == "ingest_message":
            used.append("cs.message_ingest")
            res = svc.ingest_message(payload)
        elif action == "search_knowledge":
            used.append("cs.knowledge_search")
            res = {"hits": svc.retrieve_knowledge(payload.get("query", ""), int(payload.get("top_k", 4)))}
        elif action == "draft_reply":
            used.append("cs.reply_draft")
            conv = svc.get_conversation(int(payload["conversation_id"]))
            if not conv:
                raise ValueError("Conversation not found in current organization")
            intent = svc.recognize_intent(payload.get("content", ""))
            order_check = svc.verify_order_facts(payload.get("content", ""))
            res = {"draft": svc.generate_draft(conv, payload.get("content", ""), intent, order_check)}
        elif action == "translate":
            used.append("cs.translate")
            res = {"translation": svc.translate(payload.get("text", ""), payload.get("target_language", "en"))}
        elif action == "recommend_products":
            used.append("cs.recommend_products")
            from app.agents.customer_service.recommend_service import recommend_products
            budget = payload.get("budget")
            res = recommend_products(
                ctx.db, ctx.org_id, query=payload.get("query") or payload.get("content"),
                budget=float(budget) if budget not in (None, "") else None,
                store_code=payload.get("store_code"),
                limit=int(payload.get("limit", 3)))
        elif action == "verify_order":
            used.append("cs.order_verify")
            res = {"verification": svc.verify_order_facts(payload.get("content", payload.get("order_no", "")))}
        else:
            raise ValueError(f"Unsupported action: {action}")
        res["_skills_used"] = used
        return res
