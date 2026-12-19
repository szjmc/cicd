"""
MOCK LLM 适配器 —— 确定性模板，严格标注 is_mock=True。

仅在 LLM_PROVIDER=mock 或没有 API Key 时使用。所有响应带 mock=True，
以便 UI/API 展示"AI 服务未配置，当前为 MOCK 模式"。
"""
from typing import Any

from app.infrastructure.llm.base import LlmAdapter
from app.infrastructure.vector_store.local_store import embed


class MockLlm(LlmAdapter):
    provider = "mock"
    model = "mock-deterministic-v1"
    is_configured = False
    is_mock = True

    def chat(self, messages: list[dict], temperature: float = 0.2, max_tokens: int = 1024, **kwargs) -> dict:
        system = next((m.get("content", "") for m in messages if m.get("role") == "system"), "")
        user = "\n".join(m.get("content", "") for m in messages if m.get("role") == "user")
        task = kwargs.get("task", "")
        text = self._render(task, system, user)
        return {
            "content": text,
            "model": self.model,
            "provider": self.provider,
            "usage": {"prompt_tokens": len(user) // 4, "completion_tokens": len(text) // 4},
            "mock": True,
            "notice": "LLM provider not configured. Response produced by deterministic MOCK adapter.",
        }

    def embed(self, text: str) -> list[float]:
        return embed(text)

    def _render(self, task: str, system: str, user: str) -> str:
        if task == "ticket_note":
            return ("采购说明（MOCK 生成，仅供参考）：本次补货建议基于已保存的销量预测结果与当前库存水位计算，"
                    "数量与金额由确定性程序计算完成，AI 仅负责生成说明文本，不参与数量与金额决策。")
        if task == "buyer_reply":
            return ("Hello, thank you for reaching out. Based on our records, your order is being processed normally. "
                    "If you need further help, please share your order number and we will verify it for you. "
                    "（MOCK 草稿：需客服人工审核并确认后发送）")
        if task == "listing":
            return ("Product Listing (MOCK draft)\n"
                    "Title: Premium Quality Product for Everyday Use\n"
                    "Bullet 1: Durable materials built for daily performance.\n"
                    "Bullet 2: Easy to use and maintain.\n"
                    "Bullet 3: Suitable for both personal and professional use.\n"
                    "Description: A practical, well-made product designed with attention to detail.")
        if task == "keywords":
            return "premium, durable, everyday use, easy to maintain, gift idea"
        if task == "image_prompt":
            return "professional product photo, studio lighting, white background, high detail, 45-degree angle, e-commerce ready"
        if task == "bi_answer":
            return "（MOCK 摘要）已根据只读查询结果生成回答，具体数值以查询结果表格为准。"
        if task == "sales_points":
            return "1. 高性价比\n2. 耐用材质\n3. 易于使用\n4. 适合送礼"
        return f"[MOCK LLM] 已处理请求。task={task or 'generic'}"

    def status(self) -> dict[str, Any]:
        return {"provider": self.provider, "model": self.model, "is_configured": False, "is_mock": True}
