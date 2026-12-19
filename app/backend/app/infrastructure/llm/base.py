"""LLM 适配器接口。"""
from abc import ABC, abstractmethod
from typing import Any


class LlmMessage(dict):
    pass


class LlmAdapter(ABC):
    provider: str = "unknown"
    model: str = ""
    is_configured: bool = False
    is_mock: bool = True

    @abstractmethod
    def chat(self, messages: list[dict], temperature: float = 0.2, max_tokens: int = 1024, **kwargs) -> dict: ...

    @abstractmethod
    def embed(self, text: str) -> list[float]: ...

    def status(self) -> dict[str, Any]:
        return {"provider": self.provider, "model": self.model, "is_configured": self.is_configured, "is_mock": self.is_mock}
