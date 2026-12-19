"""Outbox 消费者：抢占 → 处理 → 标记完成 / 重试 / 进死信。"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.infrastructure.database.session import new_session
from app.infrastructure.outbox.handlers import HANDLERS, HandlerError, HandlerNotConfigured
from app.models.outbox import OutboxDeadLetter, OutboxEvent

logger = logging.getLogger("crossborder.outbox")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def claim_batch(db: Session, limit: int) -> list[OutboxEvent]:
    """抢占到期事件（PostgreSQL 用 skip-locked，其它数据库用普通更新）。"""
    query = (db.query(OutboxEvent)
             .filter(OutboxEvent.status.in_(["PENDING", "FAILED"]),
                     OutboxEvent.next_run_at <= _now())
             .order_by(OutboxEvent.id))
    if db.bind.dialect.name == "postgresql":
        query = query.with_for_update(skip_locked=True)
    events = query.limit(limit).all()
    for event in events:
        event.status = "PROCESSING"
    db.commit()
    return events


def process_event(db: Session, event: OutboxEvent) -> dict:
    handler = HANDLERS.get(event.event_type)
    started = time.perf_counter()
    try:
        if handler is None:
            raise HandlerError(f"未注册的事件处理器: {event.event_type}")
        result = handler(db, event)
        event.status = "DONE"
        event.processed_at = _now()
        event.duration_ms = int((time.perf_counter() - started) * 1000)
        event.last_error = None
        db.commit()
        return {"event_id": event.id, "status": "DONE", "result": result}
    except HandlerNotConfigured as exc:
        # 能力缺失时重试没有意义：直接入死信
        reason = f"NOT_CONFIGURED: {exc}"
        _dead_letter(db, event, reason)
        return {"event_id": event.id, "status": "DEAD", "error": reason}
    except Exception as exc:  # noqa: BLE001 —— 处理器失败相互隔离
        event.attempt_count = (event.attempt_count or 0) + 1
        event.last_error = str(exc)[:2000]
        settings = get_settings()
        if event.attempt_count >= (event.max_attempts or 5):
            _dead_letter(db, event, str(exc))
            return {"event_id": event.id, "status": "DEAD", "error": str(exc)}
        backoff = settings.OUTBOX_BACKOFF_SECONDS * (2 ** max(0, event.attempt_count - 1))
        event.status = "FAILED"
        event.next_run_at = _now() + timedelta(seconds=backoff)
        db.commit()
        logger.warning("outbox retry event=%s attempt=%s err=%s", event.id,
                       event.attempt_count, exc)
        return {"event_id": event.id, "status": "RETRY", "error": str(exc),
                "attempt": event.attempt_count, "next_run_in": backoff}


def _dead_letter(db: Session, event: OutboxEvent, error: str) -> None:
    event.status = "DEAD"
    event.last_error = error[:2000]
    event.processed_at = _now()
    db.add(OutboxDeadLetter(org_id=event.org_id, event_id=event.id,
                            event_type=event.event_type, payload=event.payload,
                            attempt_count=event.attempt_count or 0,
                            last_error=error[:2000]))
    db.commit()
    logger.error("outbox dead-letter event=%s type=%s err=%s",
                 event.id, event.event_type, error)


def drain_once(limit: int | None = None, db: Session | None = None) -> list[dict]:
    """处理一批；测试与 worker 循环都可安全调用。"""
    settings = get_settings()
    own_session = db is None
    session = db or new_session()
    try:
        events = claim_batch(session, limit or settings.OUTBOX_BATCH_SIZE)
        return [process_event(session, event) for event in events]
    finally:
        if own_session:
            session.close()


def run_forever(stop_after: float | None = None) -> dict:
    """`python -m scripts.run_worker` 使用的 worker 循环。"""
    settings = get_settings()
    started = time.time()
    processed = failed = 0
    logger.info("outbox worker started (poll=%ss, batch=%s)",
                settings.OUTBOX_POLL_SECONDS, settings.OUTBOX_BATCH_SIZE)
    try:
        while True:
            results = drain_once()
            for item in results:
                if item["status"] == "DONE":
                    processed += 1
                elif item["status"] in ("RETRY", "DEAD"):
                    failed += 1
            if stop_after and (time.time() - started) >= stop_after:
                break
            if not results:
                time.sleep(settings.OUTBOX_POLL_SECONDS)
    except KeyboardInterrupt:  # pragma: no cover —— 覆盖率不统计
        logger.info("outbox worker interrupted")
    finally:
        logger.info("outbox worker stopped (done=%s failed=%s)", processed, failed)
    return {"processed": processed, "failed": failed,
            "uptime_seconds": round(time.time() - started, 2)}


def stats(db: Session) -> dict:
    rows = db.query(OutboxEvent.status, OutboxEvent.id).all()
    counts: dict[str, int] = {}
    for status, _ in rows:
        counts[status] = counts.get(status, 0) + 1
    dead = db.query(OutboxDeadLetter).count()
    return {"total": len(rows), "by_status": counts, "dead_letters": dead}
