"""对象存储元数据。文件字节存在 MinIO —— 绝不进 PostgreSQL。"""
from sqlalchemy import (
    BigInteger, Boolean, Column, DateTime, ForeignKey, Index, Integer, JSON, String, Text,
)

from app.models.base import OrgBase, utcnow


class StorageObject(OrgBase):
    """MinIO（S3 兼容）存储中一个对象的元数据行。"""

    __tablename__ = "storage_objects"

    bucket_name = Column(String(100), nullable=False)
    object_key = Column(String(1000), nullable=False)
    filename = Column(String(500), nullable=False)
    content_type = Column(String(200), default="application/octet-stream", nullable=False)
    file_size = Column(BigInteger, default=0, nullable=False)
    file_hash = Column(String(128), default="", nullable=False)  # 载荷的 sha256
    etag = Column(String(128), nullable=True)
    owner_id = Column(Integer, nullable=True)
    # PENDING | UPLOADING | COMMITTED | FAILED | DELETED（待上传|上传中|已提交|失败|已删除）
    upload_status = Column(String(30), default="PENDING", nullable=False, index=True)
    version_no = Column(Integer, default=1, nullable=False)
    storage_version = Column(String(200), nullable=True)  # 启用时的 MinIO 版本号
    category = Column(String(100), nullable=True)
    object_metadata = Column(JSON, nullable=True)
    last_error = Column(Text, nullable=True)
    committed_at = Column(DateTime(timezone=True), nullable=True)
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    synced_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("uq_storage_object_bucket_key", "bucket_name", "object_key", unique=True),
        Index("ix_storage_objects_org_status", "org_id", "upload_status"),
        Index("ix_storage_objects_org_created", "org_id", "created_at"),
        Index("ix_storage_objects_org_hash", "org_id", "file_hash"),
    )


class StorageUploadTask(OrgBase):
    """分片上传的台账（可续传 / 大文件）。"""

    __tablename__ = "storage_upload_tasks"

    object_id = Column(Integer, ForeignKey("storage_objects.id"), nullable=False, index=True)
    upload_id = Column(String(200), nullable=False)
    total_parts = Column(Integer, default=1, nullable=False)
    parts = Column(JSON, nullable=True)  # [{part_number, key, size}]（分片清单）
    status = Column(String(30), default="IN_PROGRESS", nullable=False)
    retry_count = Column(Integer, default=0, nullable=False)
    last_error = Column(Text, nullable=True)


class StorageAccessLog(OrgBase):
    """谁以何种方式访问了哪个对象（预签名/下载/删除）。"""

    __tablename__ = "storage_access_logs"

    object_id = Column(Integer, ForeignKey("storage_objects.id"), nullable=False, index=True)
    user_id = Column(Integer, nullable=True)
    action = Column(String(40), nullable=False)
    ip = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)

    __table_args__ = (
        Index("ix_storage_access_org_created", "org_id", "created_at"),
    )


class StorageObjectAlias(OrgBase):
    """旧 `file_records` 桥接表：迁移期内保持 1:1 映射。"""

    __tablename__ = "storage_object_aliases"

    storage_object_id = Column(Integer, ForeignKey("storage_objects.id"), nullable=False, index=True)
    legacy_file_record_id = Column(Integer, nullable=True, index=True)
    legacy_path = Column(String(1000), nullable=True)
    is_bridged = Column(Boolean, default=False, nullable=False)
