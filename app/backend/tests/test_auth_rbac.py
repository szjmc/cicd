"""鉴权、RBAC 与组织隔离测试。"""

from app.services.seed_identity import ORG_PRIMARY_CODE as _ORG_PRIMARY, ORG_SECONDARY_CODE as _ORG_SECONDARY  # noqa: E402


def test_login_success(client):
    r = client.post("/api/v1/auth/login", json={"username": "admin", "password": "admin123456"})
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == 200 and body["request_id"]
    assert body["data"]["access_token"] and body["data"]["refresh_token"]


def test_login_wrong_password(client):
    r = client.post("/api/v1/auth/login", json={"username": "admin", "password": "wrong"})
    assert r.status_code == 401


def test_unified_error_format(client):
    r = client.post("/api/v1/auth/login", json={"username": ""})
    assert r.status_code == 422
    body = r.json()
    assert body["code"] == 422 and body["data"] is None


def test_me_and_permissions(admin_headers, client):
    r = client.get("/api/v1/auth/me", headers=admin_headers)
    assert r.status_code == 200
    data = r.json()["data"]
    assert "SUPER_ADMIN" in data["roles"]
    assert "bi:query:view" in data["permissions"]


def test_missing_token(client):
    assert client.get("/api/v1/auth/me").status_code == 401


def test_role_permission_denied(client):
    token = client.post("/api/v1/auth/login", json={"username": "viewer", "password": "viewer123"}).json()["data"]["access_token"]
    H = {"Authorization": f"Bearer {token}"}
    assert client.post("/api/v1/dashboards", headers=H, json={"name": "x"}).status_code == 403
    assert client.get("/api/v1/products", headers=H).status_code == 200  # 允许
    assert client.get("/api/v1/audit-logs", headers=H).status_code == 403


def test_org_isolation_orders(admin_headers, second_org_headers, client):
    r1 = client.get("/api/v1/orders?page=1&page_size=5", headers=admin_headers)
    r2 = client.get("/api/v1/orders?page=1&page_size=5", headers=second_org_headers)
    assert r1.json()["data"]["total"] > 0
    assert r2.json()["data"]["total"] == 0


def test_org_isolation_write(second_org_headers, client):
    r = client.post("/api/v1/products", headers=second_org_headers,
                    json={"name": "org2 product", "data_source": "MOCK"})
    assert r.status_code == 200
    pid = r.json()["data"]["id"]
    # org1 管理员不能更新 org2 的商品
    token = client.post("/api/v1/auth/login", json={"username": "admin", "password": "admin123456",
                                                    "org_code": _ORG_PRIMARY}).json()["data"]["access_token"]
    H = {"Authorization": f"Bearer {token}"}
    r = client.put(f"/api/v1/products/{pid}", headers=H, json={"name": "hack"})
    assert r.status_code == 404


def test_change_password_and_login(client):
    token = client.post("/api/v1/auth/login", json={"username": "operator", "password": "operator123"}).json()["data"]["access_token"]
    H = {"Authorization": f"Bearer {token}"}
    r = client.post("/api/v1/auth/change-password", headers=H,
                    json={"old_password": "operator123", "new_password": "newoperator123"})
    assert r.status_code == 200
    assert client.post("/api/v1/auth/login", json={"username": "operator", "password": "operator123"}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"username": "operator", "password": "newoperator123"}).status_code == 200


def test_refresh_token(client):
    d = client.post("/api/v1/auth/login", json={"username": "admin", "password": "admin123456"}).json()["data"]
    r = client.post("/api/v1/auth/refresh", json={"refresh_token": d["refresh_token"]})
    assert r.status_code == 200 and r.json()["data"]["access_token"]
    r = client.post("/api/v1/auth/refresh", json={"refresh_token": "bad.token.value"})
    assert r.status_code == 401
