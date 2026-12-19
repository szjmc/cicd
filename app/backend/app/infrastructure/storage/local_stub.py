"""
对象存储的本地文件系统替身 —— 仅供测试。

它存在的意义是让整套栈在没有 MinIO 服务器时也能跑通
（离线沙箱 / 单元测试），**绝不**作为生产存储对外呈现：
``mode`` 为 ``test_stub``、``production`` 为 False，
并且 ``/api/v1/service-status`` 会如实暴露这一点。
"""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import time
from pathlib import Path
from typing import BinaryIO

from app.core.config import get_settings
from app.infrastructure.storage.base import (
    MultipartUpload,
    ObjectNotFound,
    StorageAdapter,
    StorageUnavailable,
    StoredObject,
)


class LocalStubAdapter(StorageAdapter):
    mode = "test_stub"

    def __init__(self, root: str | None = None) -> None:
        settings = get_settings()
        base = root or os.path.join(settings.STORAGE_LOCAL_PATH, "_stub")
        self._root = Path(base).resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    @property
    def configured(self) -> bool:
        return True  # 始终可用，但标注为非生产

    def _path(self, bucket: str, key: str) -> Path:
        safe_key = key.replace("..", "_").lstrip("/")
        path = (self._root / bucket / safe_key).resolve()
        if not str(path).startswith(str(self._root)):
            raise StorageUnavailable("非法对象路径")
        return path

    def ping(self) -> None:
        if not self._root.exists():
            raise StorageUnavailable(f"本地替身目录不可用: {self._root}")

    def ensure_bucket(self, bucket: str) -> bool:
        path = self._root / bucket
        if path.exists():
            return False
        path.mkdir(parents=True, exist_ok=True)
        return True

    def put_object(self, bucket: str, key: str, data: bytes | BinaryIO,
                   content_type: str = "application/octet-stream") -> StoredObject:
        self.ensure_bucket(bucket)
        target = self._path(bucket, key)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = bytes(data) if isinstance(data, (bytes, bytearray)) else data.read()
        target.write_bytes(payload)
        etag = hashlib.md5(payload).hexdigest()
        (target.parent / f".{target.name}.meta").write_text(
            f"{content_type}\n{len(payload)}\n{etag}", encoding="utf-8")
        return StoredObject(bucket=bucket, key=key, size=len(payload), etag=etag,
                            content_type=content_type)

    def get_object(self, bucket: str, key: str) -> bytes:
        target = self._path(bucket, key)
        if not target.exists():
            raise ObjectNotFound(f"{bucket}/{key} 不存在")
        return target.read_bytes()

    def stat_object(self, bucket: str, key: str) -> StoredObject:
        target = self._path(bucket, key)
        if not target.exists():
            raise ObjectNotFound(f"{bucket}/{key} 不存在")
        data = target.read_bytes()
        return StoredObject(bucket=bucket, key=key, size=len(data),
                            etag=hashlib.md5(data).hexdigest(),
                            last_modified=time.strftime(
                                "%Y-%m-%dT%H:%M:%SZ", time.gmtime(target.stat().st_mtime)))

    def delete_object(self, bucket: str, key: str) -> bool:
        target = self._path(bucket, key)
        meta = target.parent / f".{target.name}.meta"
        if meta.exists():
            meta.unlink()
        if target.exists():
            target.unlink()
            return True
        return False

    def list_objects(self, bucket: str, prefix: str = "") -> list[StoredObject]:
        root = self._root / bucket
        if not root.exists():
            return []
        out: list[StoredObject] = []
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.name.startswith("."):
                continue
            key = path.relative_to(root).as_posix()
            if not key.startswith(prefix):
                continue
            out.append(StoredObject(bucket=bucket, key=key, size=path.stat().st_size))
        return out

    def presigned_get_url(self, bucket: str, key: str, expires_seconds: int) -> str:
        expires_at = int(time.time()) + max(1, expires_seconds)
        return f"/api/v1/storage/stub-object?bucket={bucket}&key={key}&expires={expires_at}"

    def presigned_put_url(self, bucket: str, key: str, expires_seconds: int,
                          content_type: str = "application/octet-stream") -> str:
        expires_at = int(time.time()) + max(1, expires_seconds)
        return (f"/api/v1/storage/stub-object?bucket={bucket}&key={key}"
                f"&expires={expires_at}&method=PUT")

    def create_multipart_upload(self, bucket: str, key: str) -> MultipartUpload:
        self.ensure_bucket(bucket)
        return MultipartUpload(bucket=bucket, key=key, upload_id=f"stub-{int(time.time()*1000)}")

    def upload_part(self, upload: MultipartUpload, part_number: int, data: bytes) -> dict:
        part_key = f"{upload.key}.part{part_number:05d}"
        self.put_object(upload.bucket, part_key, data)
        part = {"part_number": part_number, "key": part_key, "size": len(data)}
        upload.parts.append(part)
        return part

    def complete_multipart_upload(self, upload: MultipartUpload) -> StoredObject:
        parts = sorted(upload.parts, key=lambda p: p["part_number"])
        if not parts:
            raise StorageUnavailable("分片上传失败：没有已上传分片")
        buffer = io.BytesIO()
        for part in parts:
            buffer.write(self.get_object(upload.bucket, part["key"]))
        stored = self.put_object(upload.bucket, upload.key, buffer.getvalue())
        self.abort_multipart_upload(upload)
        return stored

    def abort_multipart_upload(self, upload: MultipartUpload) -> bool:
        for part in upload.parts:
            self.delete_object(upload.bucket, part["key"])
        return True

    def purge(self) -> None:  # 测试辅助
        if self._root.exists():
            shutil.rmtree(self._root, ignore_errors=True)
