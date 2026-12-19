from app.agents.base import AgentContext, BaseAgent
from app.agents.content_generation.service import ContentGenerationService


class ContentGenerationAgent(BaseAgent):
    agent_id = "content_generation"
    agent_name = "商品内容创作 Agent"
    description = ("卖点提取、Listing/标题/关键词生成、多语言批量文案与翻译、图片提示词与 ComfyUI 图像工作流、"
                   "短视频生成、合规初筛与人工审核")
    required_permission = "agent:content"
    input_schema = {"type": "object", "required": ["action"],
                    "properties": {"action": {"type": "string"}, "product_id": {"type": "integer"}}}
    output_schema = {"type": "object", "properties": {"task_id": {"type": "integer"}}}

    def __init__(self):
        super().__init__()
        self.skill_ids = ["content.sales_points", "content.generate_listing",
                          "content.generate_image_prompt", "content.generate_image", "content.compliance",
                          "content.generate_multi_language", "content.translate", "content.generate_video"]

    def execute(self, ctx: AgentContext, payload: dict) -> dict:
        svc = ContentGenerationService(ctx.db, ctx.org_id, ctx.user_id)
        action = payload.get("action")
        used = []
        if action == "sales_points":
            used.append("content.sales_points")
            res = svc.extract_sales_points(int(payload["product_id"]))
        elif action == "listing":
            used.append("content.generate_listing")
            res = svc.generate_listing(payload)
        elif action == "image_prompt":
            used.append("content.generate_image_prompt")
            res = svc.generate_image_prompt(payload)
        elif action == "image":
            used.append("content.generate_image")
            res = svc.generate_image(payload)
        elif action == "multi_language":
            used.append("content.generate_multi_language")
            from app.agents.content_generation.multilang import generate_multi_language_listing
            res = generate_multi_language_listing(ctx.db, ctx.org_id, ctx.user_id, payload)
        elif action == "translate":
            used.append("content.translate")
            from app.agents.content_generation.multilang import translate_content
            res = translate_content(ctx.db, ctx.org_id, ctx.user_id, payload)
        elif action == "video":
            used.append("content.generate_video")
            res = svc.generate_video(payload)
        elif action == "compliance":
            used.append("content.compliance")
            res = svc.check_compliance(int(payload["task_id"]))
        else:
            raise ValueError(f"Unsupported action: {action}")
        res["_skills_used"] = used
        return res
