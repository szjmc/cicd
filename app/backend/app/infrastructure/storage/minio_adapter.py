"""
MinIO 对象存储适配器（唯一的生产实现）。

依赖官方 SDK ``minio``，全部配置来自环境变量。
缺少凭证/端点时，适配器报告 ``configured=False`` 并抛出
:class:`StorageUnavailable`（附明确原因），而不是假装能用。
"""
from __future__ import annotations

import io
import json
from typing import BinaryIO

from app.core.config import get_settings
from app.infrastructure.storage.base import (
    MultipartUpload,
    ObjectNotFound,
    StorageAdapter,
    StorageUnavailable,
    StoredObject,
)


class MinIOStorageAdapter(StorageAdapter):
    mode = "minio"

    def __init__(self) -> None:
        settings = get_settings()
        self._endpoint = settings.MINIO_ENDPOINT
        self._access_key = settings.MINIO_ACCESS_KEY
        self._secret_key = settings.MINIO_SECRET_KEY
        self._secure = settings.MINIO_SECURE
        self._client = None

    # ------------------------------------------------------------------ 初始化
    @property
    def configured(self) -> bool:
        return bool(self._endpoint and self._access_key and self._secret_key)

    def _get_client(self):
        if not self.configured:
            raise StorageUnavailable(
                "MinIO 未配置：请设置 MINIO_ENDPOINT / MINIO_ACCESS_KEY / MINIO_SECRET_KEY"
            )
        if self._client is None:
            try:
                from minio import Minio  # 惰性导入，测试环境不强制安装
            except ImportError as exc:  # pragma: no cover —— 依赖守卫
                raise StorageUnavailable(f"minio SDK 未安装: {exc}") from exc
            self._client = Minio(
                self._endpoint,
                access_key=self._access_key,
                secret_key=self._secret_key,
                secure=self._secure,
            )
        return self._client

    def ping(self) -> None:
        try:
            self._get_client().list_buckets()
        except StorageUnavailable:
            raise
        except Exception as exc:  # 网络 / 鉴权错误
            raise StorageUnavailable(f"MinIO 不可达: {exc}") from exc

    def ensure_bucket(self, bucket: str) -> bool:
        client = self._get_client()
        try:
            if client.bucket_exists(bucket):
                return False
            client.make_bucket(bucket)
            return True
        except StorageUnavailable:
            raise
        except Exception as exc:
            raise StorageUnavailable(f"初始化 bucket {bucket} 失败: {exc}") from exc

    # ------------------------------------------------------------ 对象
    def put_object(self, bucket: str, key: str, data: bytes | BinaryIO,
                   content_type: str = "application/octet-stream") -> StoredObject:
        client = self._get_client()
        if isinstance(data, (bytes, bytearray)):
            stream: BinaryIO = io.BytesIO(bytes(data))
            length = len(data)
        else:
            stream = data
            stream.seek(0, io.SEEK_END)
            length = stream.tell()
            stream.seek(0)
        try:
            result = client.put_object(bucket, key, stream, length,
                                       content_type=content_type)
        except Exception as exc:
            raise StorageUnavailable(f"上传失败 {bucket}/{key}: {exc}") from exc
        return StoredObject(
            bucket=bucket, key=key, size=length,
            etag=(result.etag or "").strip('"'),
            version_id=getattr(result, "version_id", None),
            content_type=content_type,
        )

    def get_object(self, bucket: str, key: str) -> bytes:
        client = self._get_client()
        try:
            resp = client.get_object(bucket, key)
            try:
                return resp.read()
            finally:
                resp.close()
                resp.release_conn()
        except Exception as exc:
            if "NoSuchKey" in str(exc) or "not exist" in str(exc).lower():
                raise ObjectNotFound(f"{bucket}/{key} 不存在") from exc
            raise StorageUnavailable(f"下载失败 {bucket}/{key}: {exc}") from exc

    def stat_object(self, bucket: str, key: str) -> StoredObject:
        client = self._get_client()
        try:
            st = client.stat_object(bucket, key)
        except Exception as exc:
            if "NoSuchKey" in str(exc) or "not exist" in str(exc).lower():
                raise ObjectNotFound(f"{bucket}/{key} 不存在") from exc
            raise StorageUnavailable(f"读取元数据失败 {bucket}/{key}: {exc}") from exc
        return StoredObject(
            bucket=bucket, key=key, size=st.size,
            etag=(st.etag or "").strip('"'),
            content_type=st.content_type or "application/octet-stream",
            last_modified=str(st.last_modified) if st.last_modified else None,
        )

    def delete_object(self, bucket: str, key: str) -> bool:
        client = self._get_client()
        try:
            client.remove_object(bucket, key)
            return True
        except Exception as exc:
            raise StorageUnavailable(f"删除失败 {bucket}/{key}: {exc}") from exc

    def list_objects(self, bucket: str, prefix: str = "") -> list[StoredObject]:
        client = self._get_client()
        try:
            return [
                StoredObject(bucket=bucket, key=o.object_name, size=o.size or 0,
                             etag=(getattr(o, "etag", "") or "").strip('"'),
                             last_modified=str(o.last_modified) if o.last_modified else None)
                for o in client.list_objects(bucket, prefix=prefix, recursive=True)
            ]
        except Exception as exc:
            raise StorageUnavailable(f"列举对象失败 {bucket}: {exc}") from exc

    # ------------------------------------------------------------ 预签名
    def presigned_get_url(self, bucket: str, key: str, expires_seconds: int) -> str:
        from datetime import timedelta
        try:
            return self._get_client().presigned_get_object(
                bucket, key, expires=timedelta(seconds=expires_seconds))
        except Exception as exc:
            raise StorageUnavailable(f"生成预签名下载地址失败: {exc}") from exc

    def presigned_put_url(self, bucket: str, key: str, expires_seconds: int,
                          content_type: str = "application/octet-stream") -> str:
        from datetime import timedelta
        try:
            return self._get_client().presigned_put_object(
                bucket, key, expires=timedelta(seconds=expires_seconds))
        except Exception as exc:
            raise StorageUnavailable(f"生成预签名上传地址失败: {exc}") from exc

    # ---------------------------------------------------------- 分片上传
    def create_multipart_upload(self, bucket: str, key: str) -> MultipartUpload:
        # MinIO Python SDK 用 put_object 流式实现分片；对于
        # 对于显式分片上传，我们在该 key 的 .parts 元数据里保留清单。
        self._get_client()
        return MultipartUpload(bucket=bucket, key=key, upload_id=f"{key}.mpu")

    def upload_part(self, upload: MultipartUpload, part_number: int, data: bytes) -> dict:
        part_key = f"{upload.key}.part{part_number:05d}"
        self.put_object(upload.bucket, part_key, data, "application/octet-stream")
        part = {"part_number": part_number, "key": part_key, "size": len(data)}
        upload.parts.append(part)
        return part

    def complete_multipart_upload(self, upload: MultipartUpload) -> StoredObject:
        parts = sorted(upload.parts, key=lambda p: p["part_number"])
        if not parts:
            raise StorageUnavailable("分片上传失败：没有已上传分片")
        buffer = bytearray()
        for part in parts:
            buffer.extend(self.get_object(upload.bucket, part["key"]))
        stored = self.put_object(upload.bucket, upload.key, bytes(buffer),
                                 "application/octet-stream")
        for part in parts:
            try:
                self.delete_object(upload.bucket, part["key"])
            except StorageUnavailable:
                pass  # 清理是尽力而为；孤儿清理器会重试
        self.put_object(upload.bucket, f"{upload.key}.manifest",
                        json.dumps({"parts": len(parts), "size": stored.size}).encode(),
                        "application/json")
        return stored

    def abort_multipart_upload(self, upload: MultipartUpload) -> bool:
        for part in upload.parts:
            try:
                self.delete_object(upload.bucket, part["key"])
            except StorageUnavailable:
                pass
        return True
