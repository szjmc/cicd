"""
MinIO / StorageService 契约测试。

测试跑在显式测试替身（`STORAGE_PROVIDER=test_stub`）上，
它与 `MinIOStorageAdapter` 实现完全相同的 `StorageAdapter` 接口。生产 MinIO
通过 docker-compose 走同一套契约；适配器绝不换成另一套 API 形态。
"""
import hashlib

from app.infrastructure.storage import get_storage, reset_storage


def _login(client, user, password):
    r = client.post("/api/v1/auth/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


def test_storage_status_is_honest(client, admin_headers):
    r = client.get("/api/v1/storage/status", headers=admin_headers)
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["mode"] == "test_stub", data
    assert data["production"] is False
    assert data["notice"], "stub mode must be disclosed"
    assert "cbh-documents" in data["buckets_expected"]


def test_bucket_auto_create(client, admin_headers):
    r = client.post("/api/v1/storage/buckets/ensure", headers=admin_headers)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert not data["errors"], data
    assert set(data["created"]) | set(data["existing"]) >= {
        "cbh-documents", "cbh-content", "cbh-models"}


def test_upload_download_hash_and_metadata(client, admin_headers):
    payload = b"crossborder object storage contract test\n" * 32
    r = client.post(
        "/api/v1/storage/upload",
        headers=admin_headers,
        files={"file": ("contract.txt", payload, "text/plain")},
        data={"bucket": "cbh-documents", "category": "TEST"},
    )
    assert r.status_code == 200, r.text
    obj = r.json()["data"]
    assert obj["upload_status"] == "COMMITTED"
    assert obj["file_size"] == len(payload)
    assert obj["file_hash"] == hashlib.sha256(payload).hexdigest()
    assert obj["bucket_name"] == "cbh-documents"

    # 元数据在 PostgreSQL + 字节在存储后端
    rv = client.get(f"/api/v1/storage/objects/{obj['id']}/verify", headers=admin_headers)
    assert rv.status_code == 200
    assert rv.json()["data"]["match"] is True

    rc = client.get(f"/api/v1/storage/objects/{obj['id']}/content", headers=admin_headers)
    assert rc.status_code == 200
    assert rc.content == payload

    dl = client.get(f"/api/v1/storage/objects/{obj['id']}/download", headers=admin_headers)
    assert dl.status_code == 200
    info = dl.json()["data"]
    assert info["expires_in"] <= 3600 and info["url"]
    assert info["mode"] == "test_stub"


def test_rejects_bad_type_and_oversize(client, admin_headers):
    r = client.post(
        "/api/v1/storage/upload", headers=admin_headers,
        files={"file": ("evil.exe", b"MZ\x90\x00", "application/octet-stream")},
        data={"bucket": "cbh-documents"})
    assert r.status_code == 400
    assert "不允许的文件类型" in r.json()["message"]

    r2 = client.post(
        "/api/v1/storage/upload", headers=admin_headers,
        files={"file": ("empty.txt", b"", "text/plain")},
        data={"bucket": "cbh-documents"})
    assert r2.status_code == 400

    r3 = client.post(
        "/api/v1/storage/upload", headers=admin_headers,
        files={"file": ("x.txt", b"hi", "text/plain")},
        data={"bucket": "cbh-unknown"})
    assert r3.status_code == 400
    assert "未知 bucket" in r3.json()["message"]


def test_org_isolation_on_objects(client, admin_headers, second_org_headers):
    r = client.post(
        "/api/v1/storage/upload", headers=admin_headers,
        files={"file": ("isolated.txt", b"org one only", "text/plain")},
        data={"bucket": "cbh-documents"})
    obj_id = r.json()["data"]["id"]

    denied = client.get(f"/api/v1/storage/objects/{obj_id}", headers=second_org_headers)
    assert denied.status_code == 404, denied.text

    denied_content = client.get(
        f"/api/v1/storage/objects/{obj_id}/content", headers=second_org_headers)
    assert denied_content.status_code == 404

    # 列表按组织隔离
    listed = client.get("/api/v1/storage/objects", headers=second_org_headers).json()["data"]
    assert all(item["id"] != obj_id for item in listed["items"])


def test_permission_required_for_upload(client):
    headers = _login(client, "viewer", "viewer123")
    r = client.post("/api/v1/storage/upload", headers=headers,
                    files={"file": ("a.txt", b"x", "text/plain")},
                    data={"bucket": "cbh-documents"})
    assert r.status_code == 403, r.text


def test_multipart_upload_roundtrip(client, admin_headers):
    init = client.post("/api/v1/storage/uploads/init", headers=admin_headers,
                       json={"bucket": "cbh-exports", "filename": "report.csv", "total_parts": 2})
    assert init.status_code == 200, init.text
    info = init.json()["data"]
    task_id, obj_id = info["upload_task_id"], info["object_id"]

    part1 = b"a,b,c\n" * 100
    part2 = b"1,2,3\n" * 100
    for idx, chunk in ((1, part1), (2, part2)):
        rp = client.post(f"/api/v1/storage/uploads/{task_id}/parts", headers=admin_headers,
                         files={"file": (f"part{idx}", chunk, "application/octet-stream")},
                         data={"part_number": idx})
        assert rp.status_code == 200, rp.text

    done = client.post(f"/api/v1/storage/uploads/{task_id}/complete", headers=admin_headers)
    assert done.status_code == 200, done.text
    obj = done.json()["data"]
    assert obj["upload_status"] == "COMMITTED"
    assert obj["file_size"] == len(part1) + len(part2)

    content = client.get(f"/api/v1/storage/objects/{obj_id}/content", headers=admin_headers)
    assert content.content == part1 + part2


def test_delete_and_soft_state(client, admin_headers):
    r = client.post("/api/v1/storage/upload", headers=admin_headers,
                    files={"file": ("tmp.txt", b"delete me", "text/plain")},
                    data={"bucket": "cbh-temp"})
    obj_id = r.json()["data"]["id"]
    d = client.delete(f"/api/v1/storage/objects/{obj_id}", headers=admin_headers)
    assert d.status_code == 200
    assert d.json()["data"]["removed_from_backend"] is True

    gone = client.get(f"/api/v1/storage/objects/{obj_id}", headers=admin_headers)
    assert gone.status_code == 404


def test_access_log_written(client, admin_headers):
    r = client.post("/api/v1/storage/upload", headers=admin_headers,
                    files={"file": ("audited.txt", b"audit", "text/plain")},
                    data={"bucket": "cbh-documents"})
    obj_id = r.json()["data"]["id"]
    client.get(f"/api/v1/storage/objects/{obj_id}/download", headers=admin_headers)

    logs = client.get("/api/v1/storage/access-logs", headers=admin_headers).json()["data"]
    actions = [row["action"] for row in logs["items"]]
    assert "PRESIGN_GET" in actions


def test_failure_compensation_marks_failed(client, admin_headers, monkeypatch):
    """后端报错时，元数据不得声称 COMMITTED。"""
    adapter = get_storage()

    def boom(*args, **kwargs):
        from app.infrastructure.storage.base import StorageUnavailable
        raise StorageUnavailable("模拟存储后端不可用")

    monkeypatch.setattr(adapter, "put_object", boom)
    r = client.post("/api/v1/storage/upload", headers=admin_headers,
                    files={"file": ("fail.txt", b"x", "text/plain")},
                    data={"bucket": "cbh-documents"})
    assert r.status_code == 503, r.text
    monkeypatch.undo()

    listing = client.get("/api/v1/storage/objects?page_size=100", headers=admin_headers)
    rows = [x for x in listing.json()["data"]["items"] if x["filename"] == "fail.txt"]
    assert rows and rows[0]["upload_status"] == "FAILED", rows


def test_orphan_cleanup_detects_missing_object(client, admin_headers):
    r = client.post("/api/v1/storage/upload", headers=admin_headers,
                    files={"file": ("orphan.txt", b"orphan", "text/plain")},
                    data={"bucket": "cbh-documents"})
    obj = r.json()["data"]
    get_storage().delete_object(obj["bucket_name"], obj["object_key"])

    res = client.post("/api/v1/storage/cleanup", headers=admin_headers)
    assert res.status_code == 200
    fixed = res.json()["data"]["fixed"]
    assert any(item["object_id"] == obj["id"] and item["action"] == "missing_object_failed"
               for item in fixed), fixed


def test_stub_presign_endpoint_only_for_stub(client, admin_headers):
    r = client.post("/api/v1/storage/upload", headers=admin_headers,
                    files={"file": ("presign.txt", b"presigned", "text/plain")},
                    data={"bucket": "cbh-documents"})
    obj = r.json()["data"]
    info = client.get(f"/api/v1/storage/objects/{obj['id']}/download",
                      headers=admin_headers).json()["data"]
    url = info["url"]
    assert url.startswith("/api/v1/storage/stub-object")
    fetched = client.get(url)
    assert fetched.status_code == 200
    assert fetched.content == b"presigned"


def test_storage_status_reports_unconfigured_minio(monkeypatch):
    """没有凭证的 MinIO provider 不得报告为 production ready。"""
    from app.core.config import get_settings
    settings = get_settings()
    monkeypatch.setattr(settings, "STORAGE_PROVIDER", "minio")
    monkeypatch.setattr(settings, "MINIO_ACCESS_KEY", "")
    reset_storage()
    try:
        from app.infrastructure.storage.service import storage_status
        status = storage_status()
        assert status["mode"] == "minio"
        assert status["configured"] is False
        assert status["production"] is False
        assert status["notice"]
    finally:
        monkeypatch.undo()
        reset_storage()
