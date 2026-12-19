"""Milvus 适配器。Milvus 不可用时明确返回 NOT_CONFIGURED。"""
from typing import Any

from app.core.config import get_settings
from app.infrastructure.vector_store.base import VectorStoreAdapter


class MilvusVectorStore(VectorStoreAdapter):
    provider = "milvus"

    def __init__(self):
        settings = get_settings()
        self.is_configured = False
        self.error = None
        try:
            from pymilvus import MilvusClient  # type: ignore
            self.client = MilvusClient(uri=f"http://{settings.MILVUS_HOST}:{settings.MILVUS_PORT}")
            self.client.list_collections()
            self.is_configured = True
        except Exception as exc:  # pragma: no cover —— 依赖外部基础设施
            self.error = f"Milvus not configured/unreachable: {exc}"

    def _not_ready(self):
        raise RuntimeError(self.error or "Milvus not configured")

    def upsert(self, org_id: int, collection: str, item_id: str, text: str, metadata: dict[str, Any] | None = None) -> None:
        if not self.is_configured:
            self._not_ready()
        raise NotImplementedError("Milvus upsert requires embedding provider configuration")

    def search(self, org_id: int, collection: str, query: str, top_k: int = 5) -> list[dict]:
        if not self.is_configured:
            self._not_ready()
        raise NotImplementedError("Milvus search requires embedding provider configuration")

    def delete(self, org_id: int, collection: str, item_id: str) -> None:
        if not self.is_configured:
            self._not_ready()
