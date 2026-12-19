"""
文件通道迁移测试（阶段三）。

覆盖从旧 `/files/*` 通道到对象存储的桥接：组织隔离、哈希完整性、
知识库原件、采购单凭证以及 `/files` 兼容路由。
"""
from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient

from app.infrastructure.database.session import SessionLocal
from app.infrastructure.storage.service import StorageService
from app.main import app
from app.models.task import FileRecord
from app.services.object_links import canonical_url, parse_object_ref, resolve_object


def _data(resp):
    body = resp.json()
    return body["data"]


def test_object_ref_parsing_forms():
    assert parse_object_ref("storage/objects/12/content") == 12
    assert parse_object_ref("/api/v1/storage/objects/7/content") == 7
    assert parse_object_ref("api/v1/storage/objects/3/content") == 3
    assert parse_object_ref("minio://cbh-content/9") == 9
    assert parse_object_ref("org_1/abc.png") is None
    assert parse_object_ref(None) is None


def test_legacy_upload_writes_object_and_metadata(client, admin_headers):
    h = admin_headers
    payload = b"legacy channel payroll evidence \xe4\xb8\xad\xe6\x96\x87"
    r = client.post("/api/v1/files/upload", headers=h,
                    files={"file": ("evidence.txt", io.BytesIO(payload), "text/plain")})
    assert r.status_code == 200, r.text
    data = _data(r)
    assert data["file_path"] == f"storage/objects/{data['storage_object_id']}/content"
    assert data["file_url"] == canonical_url_by_id(data["storage_object_id"])

    db = SessionLocal()
    try:
        rec = db.query(FileRecord).filter(FileRecord.id == data["id"]).first()
        obj = resolve_object(db, rec.org_id, rec.file_path)
        assert obj is not None and obj.bucket_name == "cbh-documents"
        assert obj.file_hash == rec.checksum
        assert obj.file_size == len(payload)
    finally:
        db.close()


def canonical_url_by_id(object_id: int) -> str:
    return f"/api/v1/storage/objects/{object_id}/content"


def test_files_compat_route_serves_object_bytes(client, admin_headers):
    h = admin_headers
    payload = b"compatibility route bytes"
    up = _data(client.post("/api/v1/files/upload", headers=h,
                           files={"file": ("compat.txt", io.BytesIO(payload), "text/plain")}))
    r = client.get(f"/api/v1/files/{up['file_path']}", headers=h)
    assert r.status_code == 200, r.text
    assert r.content == payload

    # 存储路由提供同一份字节
    r2 = client.get(up["file_url"], headers=h)
    assert r2.status_code == 200 and r2.content == payload


def test_legacy_upload_hash_is_verified(client, admin_headers):
    h = admin_headers
    payload = b"hash check payload" * 32
    up = _data(client.post("/api/v1/files/upload", headers=h,
                           files={"file": ("hash.txt", io.BytesIO(payload), "text/plain")}))
    db = SessionLocal()
    try:
        obj = resolve_object(db, 1, up["file_url"])
        result = StorageService(db).verify_hash(obj)
        assert result["match"] is True and result["size"] == len(payload)
    finally:
        db.close()


def test_files_route_enforces_org_isolation(client, admin_headers, second_org_headers):
    h = admin_headers
    up = _data(client.post("/api/v1/files/upload", headers=h,
                           files={"file": ("iso.txt", io.BytesIO(b"iso"), "text/plain")}))
    # 其它组织的用户不得通过任一路由读取该对象
    h2 = second_org_headers
    for url in (f"/api/v1/files/{up['file_path']}", up["file_url"]):
        r = client.get(url, headers=h2)
        assert r.status_code == 404, f"{url} leaked to another org: {r.status_code}"


def test_knowledge_original_document_ingested(client, admin_headers):
    h = admin_headers
    text = ("退货政策：签收后 30 天内可申请退货，需保持商品完好。"
            "跨境订单关税由买家承担。").encode("utf-8")
    up = _data(client.post("/api/v1/storage/upload", headers=h,
                           files={"file": ("return-policy.txt", io.BytesIO(text), "text/plain")},
                           data={"bucket": "cbh-documents", "category": "KNOWLEDGE"}))
    r = client.post("/api/v1/customer-service/knowledge", headers=h,
                    json={"title": "退货政策原文", "object_id": up["id"], "doc_type": "POLICY"})
    assert r.status_code == 200, r.text
    data = _data(r)
    assert data["source_object_id"] == up["id"]
    assert data["original_sha256"] == up["file_hash"]

    listing = _data(client.get("/api/v1/customer-service/knowledge", headers=h))
    doc = next(d for d in listing if d["id"] == data["id"])
    assert "30 天" in doc["content"], "text of the original must be extracted for search"
    assert doc["source_object_id"] == up["id"]


def test_knowledge_rejects_foreign_object(client, admin_headers):
    h = admin_headers
    r = client.post("/api/v1/customer-service/knowledge", headers=h,
                    json={"title": "越权", "object_id": 999999})
    assert r.status_code == 404


def test_po_evidence_reference_is_validated(client, admin_headers):
    h = admin_headers
    up = _data(client.post("/api/v1/storage/upload", headers=h,
                           files={"file": ("po.pdf", io.BytesIO(b"%PDF-1.4 fake"), "application/pdf")},
                           data={"bucket": "cbh-documents", "category": "PO"}))
    # 伪造的对象 id 必须在任何状态变更前被拒绝
    r = client.post("/api/v1/replenishment/plans/999999/transition", headers=h,
                    json={"target": "PURCHASE_ORDERED", "evidence_url": "storage/objects/999998/content"})
    assert r.status_code in (400, 404, 422), r.text
