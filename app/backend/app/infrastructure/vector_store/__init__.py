"""向量库工厂。MOCK/本地 与 Milvus 严格分离。"""
from app.core.config import get_settings
from app.infrastructure.vector_store.base import VectorStoreAdapter
from app.infrastructure.vector_store.local_store import LocalVectorStore


def get_vector_store() -> VectorStoreAdapter:
    """按配置返回向量库适配器；Milvus 连不上就**降级**到本地适配器。

    降级是本项目明确支持的部署形态（``docker compose`` 默认不启动 Milvus）：
    向量检索仍然可用（本地哈希向量，精度低但确定），只是不再是生产就绪实现。
    """
    settings = get_settings()
    if settings.VECTOR_STORE_PROVIDER == "milvus":
        from app.infrastructure.vector_store.milvus_store import MilvusVectorStore
        store = MilvusVectorStore()
        if store.is_configured:
            return store
    return LocalVectorStore()


def vector_store_status() -> dict:
    settings = get_settings()
    requested = settings.VECTOR_STORE_PROVIDER
    store = get_vector_store()
    degraded = requested == "milvus" and store.provider != "milvus"
    return {
        "provider": store.provider,
        "requested_provider": requested,
        "is_configured": store.is_configured,
        "production_ready": store.provider == "milvus",
        "degraded": degraded,
        "notice": ("已按配置请求 Milvus，但连接不可用 → 已降级为本地向量适配器；"
                   "检索仍可用，但不是生产实现" if degraded else
                   ("Milvus 已连接" if store.provider == "milvus" else
                    "使用本地向量适配器（MOCK/演示口径，非生产实现）")),
    }
