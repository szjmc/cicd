"""LLM factory: real provider strictly separated from MOCK.

约定（阶段八收紧）：配置了真实 provider 却没有凭证时 **不允许** 静默退回 mock。
否则 /health 会显示 is_mock=true 的"绿色健康"，而业务侧其实在跑假数据。
这种情况直接抛 LlmNotConfigured，由 main.py 的统一处理器转成 503 + 明确文案。
"""
from app.core.config import get_settings
from app.infrastructure.llm.base import LlmAdapter
from app.infrastructure.llm.mock_llm import MockLlm

REAL_PROVIDERS = ("openai", "openai_compatible", "deepseek", "qwen", "moonshot")


class LlmNotConfigured(RuntimeError):
    """请求了真实 LLM provider，但缺少 LLM_API_KEY。"""


def requested_llm_provider() -> str:
    return (get_settings().LLM_PROVIDER or "mock").strip().lower()


def get_llm() -> LlmAdapter:
    settings = get_settings()
    provider = requested_llm_provider()
    if provider in REAL_PROVIDERS:
        if not settings.LLM_API_KEY:
            raise LlmNotConfigured(
                f"LLM_NOT_CONFIGURED: LLM_PROVIDER={provider} 但未提供 LLM_API_KEY；"
                "请配置凭证，或显式设置 LLM_PROVIDER=mock 使用演示模式")
        from app.infrastructure.llm.openai_compat import OpenAICompatibleLlm
        return OpenAICompatibleLlm(settings.LLM_API_KEY, settings.LLM_BASE_URL, settings.LLM_MODEL)
    return MockLlm()


def llm_status() -> dict:
    """如实报告"请求的是谁 / 实际能用的是谁"，绝不用 mock 冒充实盘 provider。"""
    settings = get_settings()
    provider = requested_llm_provider()
    if provider in REAL_PROVIDERS:
        configured = bool(settings.LLM_API_KEY)
        return {"provider": provider, "model": settings.LLM_MODEL or f"{provider}-default",
                "is_configured": configured, "is_mock": False,
                "available": configured, "effective_provider": provider if configured else None}
    status = MockLlm().status()
    status.update({"available": True, "effective_provider": "mock"})
    return status
