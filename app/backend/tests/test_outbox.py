"""Outbox：事务内发布、至少一次消费、重试、死信。"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.infrastructure.database.session import SessionLocal  # noqa: E402 —— 忽略"导入不在文件顶部"检查
from app.infrastructure.outbox import publisher  # noqa: E402 —— 忽略"导入不在文件顶部"检查
from app.infrastructure.outbox import worker as outbox_worker  # noqa: E402 —— 忽略"导入不在文件顶部"检查
from app.infrastructure.outbox.handlers import HandlerError  # noqa: E402 —— 忽略"导入不在文件顶部"检查
from app.infrastructure.outbox.worker import drain_once, stats  # noqa: E402 —— 忽略"导入不在文件顶部"检查
from app.models.outbox import OutboxDeadLetter, OutboxEvent  # noqa: E402 —— 忽略"导入不在文件顶部"检查


@pytest.fixture()
def db():
    from app.infrastructure.database.session import init_db
    init_db()  # 使本文件可独立运行
    session = SessionLocal()
    yield session
    session.close()


def test_publish_is_idempotent_by_key(db):
    e1 = publisher.publish(db, event_type="STORAGE_OBJECT_COMMITTED",
                           aggregate_type="storage_object", aggregate_id="1",
                           payload={"a": 1}, idempotency_key="test:dup:1", org_id=1)
    db.commit()
    e2 = publisher.publish(db, event_type="STORAGE_OBJECT_COMMITTED",
                           aggregate_type="storage_object", aggregate_id="1",
                           payload={"a": 1}, idempotency_key="test:dup:1", org_id=1)
    db.commit()
    assert e1.id == e2.id
    count = db.query(OutboxEvent).filter(
        OutboxEvent.idempotency_key == "test:dup:1").count()
    assert count == 1


def test_worker_processes_event_and_marks_done(db):
    event = publisher.publish(db, event_type="STORAGE_OBJECT_DELETED",
                              aggregate_type="storage_object", aggregate_id="42",
                              payload={"object_id": 42, "removed_from_backend": True},
                              idempotency_key="test:done:1", org_id=1)
    db.commit()
    # 其它测试套件可能先排了事件；一直排空到我们这条被处理
    results = []
    for _ in range(50):
        batch = drain_once(limit=50)
        results.extend(batch)
        if any(r["event_id"] == event.id for r in batch):
            break
    assert any(r["event_id"] == event.id and r["status"] == "DONE" for r in results), results[-5:]
    db.expire_all()
    refreshed = db.get(OutboxEvent, event.id)
    assert refreshed.status == "DONE"
    assert refreshed.processed_at is not None


def test_retry_then_dead_letter(db, monkeypatch):
    calls = {"n": 0}

    def always_fails(_db, _event):
        calls["n"] += 1
        raise HandlerError("模拟下游失败")

    monkeypatch.setitem(outbox_worker.HANDLERS, "TEST_ALWAYS_FAIL", always_fails)
    event = publisher.publish(db, event_type="TEST_ALWAYS_FAIL", aggregate_type="test",
                             aggregate_id="1", payload={}, idempotency_key="test:fail:1",
                             org_id=1, max_attempts=2)
    db.commit()

    first = outbox_worker.process_event(db, db.get(OutboxEvent, event.id))
    assert first["status"] == "RETRY"
    db.expire_all()
    row = db.get(OutboxEvent, event.id)
    assert row.attempt_count == 1 and row.status == "FAILED"
    assert row.next_run_at is not None

    # 强制立即到期，然后再次失败 -> 进死信
    from datetime import datetime, timezone
    row.next_run_at = datetime.now(timezone.utc)
    row.status = "PENDING"
    db.commit()
    second = outbox_worker.process_event(db, db.get(OutboxEvent, event.id))
    assert second["status"] == "DEAD", second
    db.expire_all()
    assert db.get(OutboxEvent, event.id).status == "DEAD"
    dead = db.query(OutboxDeadLetter).filter(OutboxDeadLetter.event_id == event.id).first()
    assert dead is not None and "模拟下游失败" in (dead.last_error or "")
    monkeypatch.undo()


def test_unconfigured_capability_is_dead_lettered_not_faked(db):
    event = publisher.publish(db, event_type="KNOWLEDGE_INDEX_REQUESTED",
                              aggregate_type="knowledge_document", aggregate_id="7",
                              payload={"document_id": 7}, idempotency_key="test:kb:1", org_id=1)
    db.commit()
    result = outbox_worker.process_event(db, db.get(OutboxEvent, event.id))
    assert result["status"] == "DEAD"
    assert "NOT_CONFIGURED" in (result.get("error") or "")
    db.expire_all()
    dead = db.query(OutboxDeadLetter).filter(OutboxDeadLetter.event_id == event.id).first()
    assert dead is not None


def test_unknown_event_type_goes_dead(db):
    event = publisher.publish(db, event_type="NOT_REGISTERED_EVENT", aggregate_type="x",
                              aggregate_id="1", payload={}, idempotency_key="test:unknown:1",
                              org_id=1, max_attempts=1)
    db.commit()
    result = outbox_worker.process_event(db, db.get(OutboxEvent, event.id))
    assert result["status"] == "DEAD"


def test_stats_shape(db):
    data = stats(db)
    assert set(data) == {"total", "by_status", "dead_letters"}
    assert data["total"] >= 1


def test_api_outbox_stats_requires_admin_permission(client):
    viewer = client.post("/api/v1/auth/login",
                         json={"username": "viewer", "password": "viewer123"}).json()["data"]
    headers = {"Authorization": f"Bearer {viewer['access_token']}"}
    assert client.get("/api/v1/outbox/stats", headers=headers).status_code == 403

    admin = client.post("/api/v1/auth/login",
                        json={"username": "admin", "password": "admin123456"}).json()["data"]
    admin_headers = {"Authorization": f"Bearer {admin['access_token']}"}
    r = client.get("/api/v1/outbox/stats", headers=admin_headers)
    assert r.status_code == 200
    assert "by_status" in r.json()["data"]


def test_storage_upload_emits_outbox_event(client, admin_headers, db):
    r = client.post("/api/v1/storage/upload", headers=admin_headers,
                    files={"file": ("event.txt", b"emit", "text/plain")},
                    data={"bucket": "cbh-documents"})
    obj_id = r.json()["data"]["id"]
    event = db.query(OutboxEvent).filter(
        OutboxEvent.idempotency_key == f"storage:committed:{obj_id}").first()
    assert event is not None
    assert event.event_type == "STORAGE_OBJECT_COMMITTED"
    assert event.payload["object_id"] == obj_id


# ---------- 只读数据库保护（供自然语言查询 Agent 使用） ----------
def test_readonly_session_blocks_writes():
    from sqlalchemy import text
    from app.infrastructure.database.readonly import readonly_session, readonly_status

    with readonly_session() as session:
        assert session.execute(text("SELECT 1")).scalar() == 1
        with pytest.raises(Exception):
            session.execute(text("CREATE TABLE should_not_exist(id INTEGER)"))

    status = readonly_status()
    assert status["enforced"] is True
    assert status["mode"] in ("dedicated_account", "same_account_session_readonly")


def test_service_status_exposes_storage_and_outbox(client, admin_headers):
    data = client.get("/api/v1/service-status", headers=admin_headers).json()["data"]
    assert data["storage"]["mode"] == "test_stub"
    assert data["storage"]["production"] is False
    # 数据库拓扑与对象存储是两个键，不能被重名覆盖（单库模式下 mode=single）
    assert data["storage_topology"]["mode"] in ("single", "split")
    assert "dialect" in data["storage_topology"]["business"]
    assert data["readonly_db"]["enforced"] is True
    assert "is_postgres" in data["database"]
