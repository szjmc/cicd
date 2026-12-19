"""向量库适配器接口。业务事实仍留在 PostgreSQL。"""
from abc import ABC, abstractmethod
from typing import Any


class VectorStoreAdapter(ABC):
    provider: str = "unknown"
    is_configured: bool = False

    @abstractmethod
    def upsert(self, org_id: int, collection: str, item_id: str, text: str, metadata: dict[str, Any] | None = None) -> None: ...

    @abstractmethod
    def search(self, org_id: int, collection: str, query: str, top_k: int = 5) -> list[dict]: ...

    def bind_session(self, session) -> None:
        """可选：把向量写入并入调用方数据库事务（本地向量实现会用到）。"""
        return None

    @abstractmethod
    def delete(self, org_id: int, collection: str, item_id: str) -> None: ...
