"""
存储工厂。

`STORAGE_PROVIDER=minio` 是唯一的生产实现。
`STORAGE_PROVIDER=test_stub`（或 `local`）选择离线测试替身，
且 `/service-status` 始终把它报告为非生产。
"""
from functools import lru_cache

from app.core.config import get_settings
from app.infrastructure.storage.base import (
    MultipartUpload, ObjectNotFound, StorageAdapter, StorageError, StorageUnavailable, StoredObject,
)


@lru_cache
def get_storage() -> StorageAdapter:
    settings = get_settings()
    provider = (settings.STORAGE_PROVIDER or "minio").lower()
    if provider == "minio":
        from app.infrastructure.storage.minio_adapter import MinIOStorageAdapter
        return MinIOStorageAdapter()
    from app.infrastructure.storage.local_stub import LocalStubAdapter
    return LocalStubAdapter()


def reset_storage() -> None:
    """清空缓存的适配器实例（测试与配置重载用）。"""
    get_storage.cache_clear()


__all__ = [
    "get_storage", "reset_storage", "StorageAdapter", "StorageError",
    "StorageUnavailable", "ObjectNotFound", "StoredObject", "MultipartUpload",
]
