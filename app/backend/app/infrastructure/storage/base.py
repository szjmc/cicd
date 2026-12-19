"""
存储适配器抽象。

只有 `MinIOStorageAdapter` 是生产实现。`LocalStubAdapter`
仅作为测试替身 / 离线沙箱存在，且始终报告 ``mode = "test_stub"``，
因此不会有任何东西悄悄冒充真实存储。

业务模块不得直接 import MinIO SDK：必须经 ``StorageService``。
"""
from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import BinaryIO


class StorageError(Exception):
    """存储相关异常的基类。"""


class StorageUnavailable(StorageError):
    """存储后端已配置但不可达（映射为 HTTP 503）。"""


class ObjectNotFound(StorageError):
    """桶中对象不存在（映射为 HTTP 404）。"""


@dataclass
class StoredObject:
    bucket: str
    key: str
    size: int
    etag: str = ""
    version_id: str | None = None
    content_type: str = "application/octet-stream"
    last_modified: str | None = None


@dataclass
class MultipartUpload:
    bucket: str
    key: str
    upload_id: str
    parts: list[dict] = field(default_factory=list)


class StorageAdapter(abc.ABC):
    """由 MinIO（生产）与本地测试替身共同实现的统一接口。"""

    mode: str = "unknown"

    # ---- 能力 / 健康检查 ----
    @property
    @abc.abstractmethod
    def configured(self) -> bool:
        """后端配置足以使用时返回 True。"""

    @abc.abstractmethod
    def ping(self) -> None:
        """后端不可达时抛 StorageUnavailable。"""

    @abc.abstractmethod
    def ensure_bucket(self, bucket: str) -> bool:
        """桶不存在时创建。创建成功返回 True。"""

    # ---- 对象操作 ----
    @abc.abstractmethod
    def put_object(self, bucket: str, key: str, data: bytes | BinaryIO,
                   content_type: str = "application/octet-stream") -> StoredObject: ...

    @abc.abstractmethod
    def get_object(self, bucket: str, key: str) -> bytes: ...

    @abc.abstractmethod
    def stat_object(self, bucket: str, key: str) -> StoredObject: ...

    @abc.abstractmethod
    def delete_object(self, bucket: str, key: str) -> bool: ...

    @abc.abstractmethod
    def list_objects(self, bucket: str, prefix: str = "") -> list[StoredObject]: ...

    # ---- 预签名访问 ----
    @abc.abstractmethod
    def presigned_get_url(self, bucket: str, key: str, expires_seconds: int) -> str: ...

    @abc.abstractmethod
    def presigned_put_url(self, bucket: str, key: str, expires_seconds: int,
                          content_type: str = "application/octet-stream") -> str: ...

    # ---- 分片上传（大文件） ----
    @abc.abstractmethod
    def create_multipart_upload(self, bucket: str, key: str) -> MultipartUpload: ...

    @abc.abstractmethod
    def upload_part(self, upload: MultipartUpload, part_number: int, data: bytes) -> dict: ...

    @abc.abstractmethod
    def complete_multipart_upload(self, upload: MultipartUpload) -> StoredObject: ...

    @abc.abstractmethod
    def abort_multipart_upload(self, upload: MultipartUpload) -> bool: ...

    # ---- 状态 ----
    def status(self) -> dict:
        return {
            "provider": "minio" if self.mode == "minio" else self.mode,
            "mode": self.mode,
            "configured": self.configured,
            "production": self.mode == "minio",
        }
