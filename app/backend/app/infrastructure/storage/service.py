"""
StorageService —— 业务代码操作文件唯一允许的入口。

职责
----------------
* 确保桶存在 / 类型与大小校验 / sha256 哈希
* 对象上传（单次与分片）并含失败补偿
* 预签名读 URL，带 TTL 限制与访问日志
* 删除：元数据软删除 + outbox 事件
* 孤儿清理（元数据说 COMMITTED 但对象缺失，或反之）

绝不把文件字节写入 PostgreSQL：那里只有元数据。
"""
from __future__ import annotations

import hashlib
import os
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.infrastructure.storage import get_storage
from app.infrastructure.storage.base import ObjectNotFound, StorageError, StorageUnavailable
from app.models.storage import StorageAccessLog, StorageObject, StorageUploadTask


class StorageValidationError(Exception):
    """上传被拒（类型/大小/桶）—— 映射为 HTTP 400。"""


BUCKET_DOCUMENTS = "cbh-documents"
BUCKET_PRODUCTS = "cbh-products"
BUCKET_CONTENT = "cbh-content"
BUCKET_EXPORTS = "cbh-exports"
BUCKET_MODELS = "cbh-models"
BUCKET_TEMP = "cbh-temp"


class StorageService:
    def __init__(self, db: Session):
        self.db = db
        self.settings = get_settings()
        self.adapter = get_storage()

    # ------------------------------------------------------------------ 初始化
    def configured_buckets(self) -> list[str]:
        return [b.strip() for b in self.settings.MINIO_BUCKETS.split(",") if b.strip()]

    def ensure_buckets(self) -> dict:
        created, existing, errors = [], [], []
        for bucket in self.configured_buckets():
            try:
                if self.adapter.ensure_bucket(bucket):
                    created.append(bucket)
                else:
                    existing.append(bucket)
            except StorageError as exc:
                errors.append({"bucket": bucket, "error": str(exc)})
        return {"mode": self.adapter.mode, "created": created,
                "existing": existing, "errors": errors}

    # ------------------------------------------------------------ 校验
    def validate(self, filename: str, size: int, content_type: str | None) -> None:
        if not filename:
            raise StorageValidationError("文件名不能为空")
        ext = os.path.splitext(filename)[1].lower()
        allowed = {e.strip().lower() for e in self.settings.STORAGE_ALLOWED_EXTENSIONS.split(",") if e.strip()}
        if ext not in allowed:
            raise StorageValidationError(f"不允许的文件类型 {ext or '(无扩展名)'}，允许: {sorted(allowed)}")
        if size <= 0:
            raise StorageValidationError("空文件不允许上传")
        if size > self.settings.STORAGE_MAX_BYTES:
            raise StorageValidationError(
                f"文件超过上限 {self.settings.STORAGE_MAX_BYTES // (1024 * 1024)}MB")
        if content_type and content_type.startswith("image/") and ext not in {
                ".png", ".jpg", ".jpeg", ".webp", ".gif"}:
            raise StorageValidationError("图片类型与扩展名不匹配")

    def _build_key(self, org_id: int, filename: str) -> str:
        ext = os.path.splitext(filename)[1].lower()
        return f"org_{org_id}/{uuid.uuid4().hex}{ext}"

    # ----------------------------------------------------------------- 上传
    def upload(self, *, org_id: int, user_id: int | None, bucket: str, filename: str,
               data: bytes, content_type: str | None = None,
               category: str | None = None, metadata: dict | None = None) -> StorageObject:
        if bucket not in self.configured_buckets():
            raise StorageValidationError(f"未知 bucket: {bucket}")
        self.validate(filename, len(data), content_type)

        key = self._build_key(org_id, filename)
        file_hash = hashlib.sha256(data).hexdigest()
        obj = StorageObject(
            org_id=org_id, bucket_name=bucket, object_key=key, filename=filename,
            content_type=content_type or "application/octet-stream",
            file_size=len(data), file_hash=file_hash,
            owner_id=user_id, upload_status="UPLOADING", version_no=1,
            category=category, object_metadata=metadata or {},
            created_by=user_id, updated_by=user_id,
        )
        self.db.add(obj)
        self.db.commit()
        self.db.refresh(obj)

        try:
            self.adapter.ensure_bucket(bucket)
            stored = self.adapter.put_object(
                bucket, key, data, obj.content_type)
            stat = self.adapter.stat_object(bucket, key)
        except StorageError as exc:
            # 补偿：标记 FAILED 并尽力删除残留对象
            obj.upload_status = "FAILED"
            obj.last_error = str(exc)
            self.db.commit()
            try:
                self.adapter.delete_object(bucket, key)
            except StorageError:
                pass
            raise

        obj.upload_status = "COMMITTED"
        obj.etag = stored.etag or getattr(stat, "etag", "")
        obj.storage_version = stored.version_id
        obj.committed_at = datetime.now(timezone.utc)
        self.db.commit()
        self.db.refresh(obj)

        self._publish_committed(obj)
        return obj

    def _publish_committed(self, obj: StorageObject) -> None:
        from app.infrastructure.outbox.publisher import publish
        publish(
            self.db, event_type="STORAGE_OBJECT_COMMITTED",
            aggregate_type="storage_object", aggregate_id=str(obj.id),
            org_id=obj.org_id,
            payload={"object_id": obj.id, "bucket": obj.bucket_name,
                     "key": obj.object_key, "file_hash": obj.file_hash,
                     "file_size": obj.file_size},
            idempotency_key=f"storage:committed:{obj.id}",
        )
        self.db.commit()

    # ------------------------------------------------------------- 分片上传
    def init_multipart(self, *, org_id: int, user_id: int | None, bucket: str,
                       filename: str, total_parts: int):
        if bucket not in self.configured_buckets():
            raise StorageValidationError(f"未知 bucket: {bucket}")
        key = self._build_key(org_id, filename)
        upload = self.adapter.create_multipart_upload(bucket, key)
        obj = StorageObject(
            org_id=org_id, bucket_name=bucket, object_key=key, filename=filename,
            content_type="application/octet-stream", file_size=0, file_hash="",
            owner_id=user_id, upload_status="UPLOADING", version_no=1,
            created_by=user_id, updated_by=user_id,
        )
        self.db.add(obj)
        self.db.commit()
        self.db.refresh(obj)
        task = StorageUploadTask(
            org_id=org_id, object_id=obj.id, upload_id=upload.upload_id,
            total_parts=total_parts, parts=[], status="IN_PROGRESS",
        )
        self.db.add(task)
        self.db.commit()
        self.db.refresh(task)
        return obj, task, upload

    def upload_part(self, task_id: int, part_number: int, data: bytes) -> dict:
        task = self.db.get(StorageUploadTask, task_id)
        if task is None:
            raise StorageValidationError("分片上传任务不存在")
        obj = self.db.get(StorageObject, task.object_id)
        upload = _MultipartHandle(bucket=obj.bucket_name, key=obj.object_key,
                                  upload_id=task.upload_id, parts=list(task.parts or []))
        part = self.adapter.upload_part(upload, part_number, data)
        task.parts = list(upload.parts)
        self.db.commit()
        return part

    def complete_multipart(self, task_id: int) -> StorageObject:
        task = self.db.get(StorageUploadTask, task_id)
        if task is None:
            raise StorageValidationError("分片上传任务不存在")
        obj = self.db.get(StorageObject, task.object_id)
        if len(task.parts or []) < (task.total_parts or 1):
            raise StorageValidationError(
                f"分片未上传完整：{len(task.parts or [])}/{task.total_parts}")
        upload = _MultipartHandle(bucket=obj.bucket_name, key=obj.object_key,
                                  upload_id=task.upload_id, parts=list(task.parts or []))
        try:
            stored = self.adapter.complete_multipart_upload(upload)
        except StorageError as exc:
            task.status = "FAILED"
            task.last_error = str(exc)
            obj.upload_status = "FAILED"
            obj.last_error = str(exc)
            self.db.commit()
            raise
        payload = self.adapter.get_object(obj.bucket_name, obj.object_key)
        obj.file_size = len(payload)
        obj.file_hash = hashlib.sha256(payload).hexdigest()
        obj.etag = stored.etag
        obj.upload_status = "COMMITTED"
        obj.committed_at = datetime.now(timezone.utc)
        task.status = "COMPLETED"
        self.db.commit()
        self.db.refresh(obj)
        self._publish_committed(obj)
        return obj

    # --------------------------------------------------------------- 读取
    def get(self, object_id: int, org_id: int) -> StorageObject:
        obj = self.db.get(StorageObject, object_id)
        if obj is None or obj.org_id != org_id or obj.upload_status == "DELETED":
            raise ObjectNotFound(f"对象 {object_id} 不存在")
        return obj

    def presigned_url(self, obj: StorageObject, user_id: int | None,
                      ip: str | None = None, ttl: int | None = None) -> dict:
        ttl = min(ttl or self.settings.STORAGE_PRESIGN_TTL_SECONDS, 3600)
        url = self.adapter.presigned_get_url(obj.bucket_name, obj.object_key, ttl)
        self._log_access(obj, user_id, "PRESIGN_GET", ip)
        return {"object_id": obj.id, "url": url, "expires_in": ttl,
                "mode": self.adapter.mode, "bucket": obj.bucket_name,
                "key": obj.object_key}

    def read_bytes(self, obj: StorageObject, user_id: int | None = None,
                   ip: str | None = None) -> bytes:
        data = self.adapter.get_object(obj.bucket_name, obj.object_key)
        self._log_access(obj, user_id, "DOWNLOAD", ip)
        return data

    def verify_hash(self, obj: StorageObject) -> dict:
        data = self.adapter.get_object(obj.bucket_name, obj.object_key)
        actual = hashlib.sha256(data).hexdigest()
        return {"object_id": obj.id, "expected": obj.file_hash, "actual": actual,
                "match": actual == obj.file_hash, "size": len(data)}

    def _log_access(self, obj: StorageObject, user_id: int | None,
                    action: str, ip: str | None) -> None:
        self.db.add(StorageAccessLog(org_id=obj.org_id, object_id=obj.id,
                                     user_id=user_id, action=action, ip=ip))
        self.db.commit()

    # --------------------------------------------------------------- 删除
    def delete(self, obj: StorageObject, user_id: int | None) -> dict:
        try:
            self.adapter.delete_object(obj.bucket_name, obj.object_key)
            removed = True
        except StorageError as exc:
            removed = False
            obj.last_error = str(exc)
        obj.upload_status = "DELETED"
        obj.deleted_at = datetime.now(timezone.utc)
        obj.updated_by = user_id
        self.db.commit()
        from app.infrastructure.outbox.publisher import publish
        publish(self.db, event_type="STORAGE_OBJECT_DELETED",
                aggregate_type="storage_object", aggregate_id=str(obj.id),
                org_id=obj.org_id,
                payload={"object_id": obj.id, "bucket": obj.bucket_name,
                         "key": obj.object_key, "removed_from_backend": removed},
                idempotency_key=f"storage:deleted:{obj.id}")
        self.db.commit()
        return {"object_id": obj.id, "removed_from_backend": removed}

    # ------------------------------------------------------------- 清理任务
    def cleanup_orphans(self, older_than_minutes: int = 60) -> dict:
        """
        查找元数据与后端存储不一致并修复。

        * 元数据已 COMMITTED 但对象缺失 -> 标记 FAILED
        * UPLOADING 行超过阈值仍未完成 -> 标记 FAILED
        * 桶里有对象但无元数据 -> 输出待清理报告

        """
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=older_than_minutes)
        fixed, quarantined = [], []

        for obj in self.db.query(StorageObject).filter(
                StorageObject.upload_status.in_(["COMMITTED", "UPLOADING"])).all():
            if obj.upload_status == "UPLOADING":
                created = obj.created_at
                if created and created.tzinfo is None:
                    created = created.replace(tzinfo=timezone.utc)
                if created and created < cutoff:
                    obj.upload_status = "FAILED"
                    obj.last_error = "上传超时未完成（补偿任务标记）"
                    fixed.append({"object_id": obj.id, "action": "stale_uploading_failed"})
                continue
            try:
                self.adapter.stat_object(obj.bucket_name, obj.object_key)
            except ObjectNotFound:
                obj.upload_status = "FAILED"
                obj.last_error = "对象在存储后端缺失（补偿任务标记）"
                fixed.append({"object_id": obj.id, "action": "missing_object_failed"})
            except StorageUnavailable:
                continue
        self.db.commit()

        for bucket in self.configured_buckets():
            try:
                for stored in self.adapter.list_objects(bucket):
                    exists = self.db.query(StorageObject).filter(
                        StorageObject.bucket_name == bucket,
                        StorageObject.object_key == stored.key).first()
                    if exists is None and not stored.key.endswith(".part00001"):
                        quarantined.append({"bucket": bucket, "key": stored.key,
                                            "size": stored.size})
            except StorageError:
                continue
        return {"fixed": fixed, "quarantined": quarantined,
                "mode": self.adapter.mode}


class _MultipartHandle:
    """依据数据库状态重建的最小 MultipartUpload 兼容句柄。"""

    def __init__(self, bucket: str, key: str, upload_id: str, parts: list[dict]):
        self.bucket = bucket
        self.key = key
        self.upload_id = upload_id
        self.parts = parts


def storage_status() -> dict:
    """由 /service-status 暴露的状态 —— 用替身时绝不声称生产可用。"""
    settings = get_settings()
    adapter = get_storage()
    reachable = None
    error = None
    try:
        adapter.ping()
        reachable = True
    except StorageError as exc:
        reachable = False
        error = str(exc)
    return {
        "provider": "minio" if adapter.mode == "minio" else adapter.mode,
        "mode": adapter.mode,
        "configured": adapter.configured,
        "production": adapter.mode == "minio" and adapter.configured,
        "reachable": reachable,
        "error": error,
        "endpoint": settings.MINIO_ENDPOINT if adapter.mode == "minio" else None,
        "buckets": [b.strip() for b in settings.MINIO_BUCKETS.split(",") if b.strip()],
        "max_bytes": settings.STORAGE_MAX_BYTES,
        "presign_ttl_seconds": settings.STORAGE_PRESIGN_TTL_SECONDS,
        "notice": None if (adapter.mode == "minio" and adapter.configured)
        else "对象存储未连接真实 MinIO：当前为测试替身（test_stub），文件落本地目录，非生产实现",
    }
