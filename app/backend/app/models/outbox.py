"""
事务型 outbox：无需两阶段提交的可靠跨组件事件。

与业务变更写在同一数据库事务内，随后由 worker 消费，
保证至少一次投递 + 幂等处理器。
"""
from sqlalchemy import Column, DateTime, Index, Integer, JSON, String, Text

from app.models.base import OrgBase, utcnow


class OutboxEvent(OrgBase):
    __tablename__ = "outbox_events"

    event_type = Column(String(100), nullable=False, index=True)
    aggregate_type = Column(String(100), nullable=False)
    aggregate_id = Column(String(100), nullable=False)
    payload = Column(JSON, nullable=True)
    # PENDING | PROCESSING | DONE | FAILED | DEAD（待处理|处理中|已完成|失败|死信）
    status = Column(String(30), default="PENDING", nullable=False, index=True)
    attempt_count = Column(Integer, default=0, nullable=False)
    max_attempts = Column(Integer, default=5, nullable=False)
    next_run_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    last_error = Column(Text, nullable=True)
    idempotency_key = Column(String(200), nullable=False)
    processed_at = Column(DateTime(timezone=True), nullable=True)
    duration_ms = Column(Integer, nullable=True)

    __table_args__ = (
        Index("uq_outbox_idempotency_key", "idempotency_key", unique=True),
        Index("ix_outbox_status_next_run", "status", "next_run_at"),
        Index("ix_outbox_org_type", "org_id", "event_type"),
    )


class OutboxDeadLetter(OrgBase):
    """终态失败保留下来以便排查与人工重放。"""

    __tablename__ = "outbox_dead_letters"

    event_id = Column(Integer, nullable=False, index=True)
    event_type = Column(String(100), nullable=False)
    payload = Column(JSON, nullable=True)
    attempt_count = Column(Integer, default=0, nullable=False)
    last_error = Column(Text, nullable=True)
    replayed = Column(Integer, default=0, nullable=False)
