"""在调用方的事务内发布 outbox 事件。"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.outbox import OutboxEvent


def publish(db: Session, *, event_type: str, aggregate_type: str, aggregate_id: str,
            payload: dict | None = None, idempotency_key: str,
            org_id: int | None = None, max_attempts: int | None = None) -> OutboxEvent | None:
    """
    写入一条事件；何时提交由调用方决定。

    若 ``idempotency_key`` 已存在，则直接返回既有事件
    （至少一次投递且不产生重复）。
    """
    settings = get_settings()
    existing = db.query(OutboxEvent).filter(
        OutboxEvent.idempotency_key == idempotency_key).first()
    if existing is not None:
        return existing

    event = OutboxEvent(
        org_id=org_id if org_id is not None else 1,
        event_type=event_type,
        aggregate_type=aggregate_type,
        aggregate_id=str(aggregate_id),
        payload=payload or {},
        status="PENDING",
        attempt_count=0,
        max_attempts=max_attempts or settings.OUTBOX_MAX_ATTEMPTS,
        next_run_at=datetime.now(timezone.utc),
        idempotency_key=idempotency_key,
    )
    db.add(event)
    try:
        db.flush()
    except IntegrityError:
        # 并发发布者抢到了先手 —— 复用那一行
        db.rollback()
        return db.query(OutboxEvent).filter(
            OutboxEvent.idempotency_key == idempotency_key).first()
    return event
