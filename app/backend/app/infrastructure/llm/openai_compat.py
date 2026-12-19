"""OpenAI 兼容的 LLM 适配器（可用于 OpenAI、DeepSeek、Qwen、Moonshot 等）。"""
from typing import Any

import httpx

from app.infrastructure.llm.base import LlmAdapter


class OpenAICompatibleLlm(LlmAdapter):
    provider = "openai_compatible"
    is_mock = False

    def __init__(self, api_key: str, base_url: str, model: str):
        self.api_key = api_key
        self.base_url = (base_url or "https://api.openai.com/v1").rstrip("/")
        self.model = model
        self.is_configured = bool(api_key)

    def chat(self, messages: list[dict], temperature: float = 0.2, max_tokens: int = 1024, **kwargs) -> dict:
        resp = httpx.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            json={"model": self.model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens},
            timeout=60.0,
        )
        resp.raise_for_status()
        data = resp.json()
        return {
            "content": data["choices"][0]["message"]["content"],
            "model": self.model,
            "provider": self.provider,
            "usage": data.get("usage", {}),
            "mock": False,
        }

    def embed(self, text: str) -> list[float]:
        resp = httpx.post(
            f"{self.base_url}/embeddings",
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            json={"model": self.model, "input": text},
            timeout=60.0,
        )
        resp.raise_for_status()
        return resp.json()["data"][0]["embedding"]

    def status(self) -> dict[str, Any]:
        return {"provider": self.provider, "model": self.model, "is_configured": self.is_configured, "is_mock": False}
