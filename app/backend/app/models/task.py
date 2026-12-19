"""公开的任务中心与文件记录。"""
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, JSON, Boolean
from app.models.base import OrgBase, utcnow


class AsyncTask(OrgBase):
    __tablename__ = "async_tasks"
    task_type = Column(String(100), nullable=False, index=True)
    name = Column(String(500), nullable=True)
    status = Column(String(50), default="PENDING", nullable=False)  # PENDING|RUNNING|SUCCESS|FAILED|CANCELLED（待执行|执行中|成功|失败|已取消）
    progress = Column(Integer, default=0, nullable=False)
    payload = Column(JSON, nullable=True)
    result = Column(JSON, nullable=True)
    error_message = Column(Text, nullable=True)
    retry_count = Column(Integer, default=0, nullable=False)
    max_retries = Column(Integer, default=3, nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class TaskLog(OrgBase):
    __tablename__ = "task_logs"
    task_id = Column(Integer, ForeignKey("async_tasks.id"), nullable=False, index=True)
    level = Column(String(20), default="INFO", nullable=False)
    message = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class FileRecord(OrgBase):
    __tablename__ = "file_records"
    filename = Column(String(500), nullable=False)
    file_path = Column(String(1000), nullable=False)
    mime_type = Column(String(200), nullable=True)
    file_size = Column(Integer, nullable=True)
    category = Column(String(100), default="GENERAL", nullable=False)
    is_public = Column(Boolean, default=False, nullable=False)
    checksum = Column(String(200), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class ExternalConnection(OrgBase):
    __tablename__ = "external_connections"
    name = Column(String(200), nullable=False)
    connector_type = Column(String(100), nullable=False)
    status = Column(String(50), default="NOT_CONFIGURED", nullable=False)
    config = Column(JSON, nullable=True)
    last_sync_at = Column(DateTime(timezone=True), nullable=True)


class ExternalSyncLog(OrgBase):
    __tablename__ = "external_sync_logs"
    connection_id = Column(Integer, ForeignKey("external_connections.id"), nullable=False, index=True)
    status = Column(String(50), nullable=False)
    records_fetched = Column(Integer, default=0, nullable=False)
    message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
