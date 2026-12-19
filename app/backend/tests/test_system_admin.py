"""系统管理写接口：用户角色分配 / 角色权限分配 / 组织维护 / 外部应用接入 / 指标数据。

每个用例结束后都恢复原始数据，避免污染同 session 的其他测试。
"""
from datetime import date, timedelta

import pytest
from app.services.menu_permission_catalog import button_permission_code, menu_permission_code


def _login(client, username, password, org_code=None):
    payload = {"username": username, "password": password}
    if org_code:
        payload["org_code"] = org_code
    r = client.post("/api/v1/auth/login", json=payload)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


@pytest.fixture(scope="module")
def orgadmin_headers(client):
    return _login(client, "orgadmin", "orgadmin123")


def _roles(client, headers):
    r = client.get("/api/v1/roles", headers=headers)
    assert r.status_code == 200
    return {x["code"]: x for x in r.json()["data"]}


def test_user_role_assignment_roundtrip(client, admin_headers):
    # 建一个临时用户
    username = "qa_role_user"
    r = client.post("/api/v1/users", headers=admin_headers, json={
        "username": username, "password": "qa12345678", "display_name": "角色分配测试",
        "role_codes": ["VIEWER"],
    })
    assert r.status_code == 200, r.text
    uid = r.json()["data"]["id"]

    roles = _roles(client, admin_headers)
    r = client.put(f"/api/v1/users/{uid}/roles", headers=admin_headers,
                   json={"role_codes": ["OPERATOR", "VIEWER"]})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["roles"] == ["OPERATOR", "VIEWER"]

    # 落库校验
    listing = client.get("/api/v1/users", headers=admin_headers, params={"page": 1, "page_size": 100}).json()["data"]
    row = [u for u in listing["items"] if u["id"] == uid][0]
    assert sorted(row["roles"]) == ["OPERATOR", "VIEWER"]

    # 不存在的角色码要报 400，而不是静默忽略
    r = client.put(f"/api/v1/users/{uid}/roles", headers=admin_headers,
                   json={"role_codes": ["NOT_A_ROLE"]})
    assert r.status_code == 400
    assert "不存在" in r.json()["message"]

    # 清理：停用该用户，避免影响列表类断言
    client.patch(f"/api/v1/users/{uid}/status", headers=admin_headers, params={"is_active": False})
    assert roles  # 用一下避免未使用告警


def test_cannot_strip_own_admin_role(client, admin_headers):
    me = client.get("/api/v1/auth/me", headers=admin_headers).json()["data"]
    r = client.put(f"/api/v1/users/{me['id']}/roles", headers=admin_headers,
                   json={"role_codes": ["VIEWER"]})
    assert r.status_code == 400
    assert "管理员角色" in r.json()["message"]


def test_role_permission_assignment_and_super_admin_guard(client, admin_headers, orgadmin_headers):
    roles = _roles(client, admin_headers)
    viewer = roles["VIEWER"]
    original = list(viewer["permissions"])

    # 超管角色的权限不可调整
    r = client.put(f"/api/v1/roles/{roles['SUPER_ADMIN']['id']}/permissions",
                   headers=admin_headers, json={"permission_codes": ["bi:query:view"]})
    assert r.status_code == 400
    assert "固定" in r.json()["message"]

    # 正常调整 + 非法权限码
    target = sorted(set(original) | {"bi:query:sql"})
    r = client.put(f"/api/v1/roles/{viewer['id']}/permissions",
                   headers=admin_headers, json={"permission_codes": target})
    assert r.status_code == 200, r.text
    assert "bi:query:sql" in r.json()["data"]["permissions"]

    r = client.put(f"/api/v1/roles/{viewer['id']}/permissions",
                   headers=admin_headers, json={"permission_codes": ["bogus:perm"]})
    assert r.status_code == 400

    # 组织管理员也有 system:role:manage，可以改
    r = client.put(f"/api/v1/roles/{viewer['id']}/permissions",
                   headers=orgadmin_headers, json={"permission_codes": original})
    assert r.status_code == 200, r.text

    # 还原
    r = client.put(f"/api/v1/roles/{viewer['id']}/permissions",
                   headers=admin_headers, json={"permission_codes": original})
    assert r.status_code == 200
    assert sorted(r.json()["data"]["permissions"]) == [c for c in r.json()["data"]["permissions"]]


def test_organization_create_requires_super_admin(client, admin_headers, orgadmin_headers):
    payload = {"name": "QA 测试组织", "code": "QA_ORG_TEST"}

    # 组织管理员无 system:admin，不能跨租户建组织
    r = client.post("/api/v1/organizations", headers=orgadmin_headers, json=payload)
    assert r.status_code == 403

    r = client.post("/api/v1/organizations", headers=admin_headers, json=payload)
    assert r.status_code in (200, 400)  # 重复执行时不报成功但也不能 500
    if r.status_code == 200:
        oid = r.json()["data"]["id"]
        # 编码重复要 400
        r2 = client.post("/api/v1/organizations", headers=admin_headers, json=payload)
        assert r2.status_code == 400
        # 超管可停用任意组织
        r3 = client.patch(f"/api/v1/organizations/{oid}", headers=admin_headers,
                          json={"is_active": False, "name": "QA 测试组织（已停用）"})
        assert r3.status_code == 200
        assert r3.json()["data"]["is_active"] is False


def test_organization_patch_scope(client, admin_headers, orgadmin_headers):
    orgs = client.get("/api/v1/organizations", headers=admin_headers).json()["data"]
    me = client.get("/api/v1/auth/me", headers=admin_headers).json()["data"]
    own = [o for o in orgs if o["id"] == me["org_id"]][0]
    other = [o for o in orgs if o["id"] != me["org_id"]]

    # 组织管理员不能停用自己所在组织
    r = client.patch(f"/api/v1/organizations/{own['id']}", headers=orgadmin_headers,
                     json={"is_active": False})
    assert r.status_code == 400

    # 也不能改别人的组织
    if other:
        r = client.patch(f"/api/v1/organizations/{other[0]['id']}", headers=orgadmin_headers,
                         json={"name": "被越权改名"})
        assert r.status_code == 403

    # 改自己组织的名字是允许的（改回去）
    old_name = own["name"]
    r = client.patch(f"/api/v1/organizations/{own['id']}", headers=orgadmin_headers,
                     json={"name": old_name + "-QA"})
    assert r.status_code == 200
    client.patch(f"/api/v1/organizations/{own['id']}", headers=admin_headers, json={"name": old_name})


def test_connector_registry_crud(client, admin_headers):
    body = {"name": "QA 测试接入", "connector_type": "QA_TEST_CONNECTOR",
            "status": "NOT_CONFIGURED", "config": {"endpoint": "https://example.invalid"}}
    r = client.post("/api/v1/connectors", headers=admin_headers, json=body)
    assert r.status_code == 200, r.text
    cid = r.json()["data"]["id"]

    # 同类型不能重复登记
    r = client.post("/api/v1/connectors", headers=admin_headers, json=body)
    assert r.status_code == 400

    # 非法状态码要拦
    r = client.patch(f"/api/v1/connectors/{cid}", headers=admin_headers, json={"status": "WHATEVER"})
    assert r.status_code == 400

    r = client.patch(f"/api/v1/connectors/{cid}", headers=admin_headers,
                     json={"status": "CONFIGURED", "name": "QA 测试接入（已配置）"})
    assert r.status_code == 200
    assert r.json()["data"]["status"] == "CONFIGURED"

    r = client.delete(f"/api/v1/connectors/{cid}", headers=admin_headers)
    assert r.status_code == 200
    r = client.delete(f"/api/v1/connectors/{cid}", headers=admin_headers)
    assert r.status_code == 404


def test_metric_data_uses_real_query(client, admin_headers):
    defs = client.get("/api/v1/bi/metrics", headers=admin_headers).json()["data"]
    codes = {d["metric_code"] for d in defs}
    assert "sales_amount" in codes

    r = client.get("/api/v1/bi/metrics/sales_amount/data", headers=admin_headers,
                   params={"days": 30})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["metric_code"] == "sales_amount"
    assert data["question"] and "趋势" in data["question"]
    assert "rows" in data["result"]

    r = client.get("/api/v1/bi/metrics/not_a_metric/data", headers=admin_headers)
    assert r.status_code == 404


def test_custom_metric_data_reads_only_stored_points(client, admin_headers):
    metric_code = "qa_stored_metric_points"
    created = client.post("/api/v1/bi/metrics", headers=admin_headers, json={
        "metric_code": metric_code, "metric_name": "QA stored metric", "unit": "USD",
    })
    assert created.status_code == 200, created.text
    try:
        recent = (date.today() - timedelta(days=2)).isoformat()
        old = (date.today() - timedelta(days=60)).isoformat()
        for point_date, value in ((recent, 12.5), (old, 999.0)):
            response = client.post(f"/api/v1/bi/metrics/{metric_code}/points",
                                   headers=admin_headers,
                                   json={"point_date": point_date, "value": value,
                                         "source": "SIMULATION:SYNC"})
            assert response.status_code == 200, response.text

        response = client.get(f"/api/v1/bi/metrics/{metric_code}/data",
                              headers=admin_headers, params={"days": 30})
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data["metric_code"] == metric_code
        assert data["result"]["source"] == "STORED_METRIC_POINTS"
        assert data["result"]["row_count"] == 1
        assert data["result"]["rows"] == [{"d": recent, "value": 12.5,
                                             "source": "SIMULATION:SYNC"}]
    finally:
        deleted = client.delete(f"/api/v1/bi/metrics/{metric_code}", headers=admin_headers)
        assert deleted.status_code == 200, deleted.text


def test_write_endpoints_need_permission(client):
    viewer = _login(client, "viewer", "viewer123")
    r = client.put("/api/v1/roles/1/permissions", headers=viewer, json={"permission_codes": []})
    assert r.status_code == 403
    r = client.post("/api/v1/connectors", headers=viewer,
                    json={"name": "x", "connector_type": "X"})
    assert r.status_code == 403


def test_menu_and_button_permission_codes_expand_and_reject_platform_admin(client, admin_headers):
    roles = _roles(client, admin_headers)
    viewer = roles["VIEWER"]
    original = list(viewer["permissions"])
    page_code = menu_permission_code("/data-hub/import")
    button_code = button_permission_code("/data-hub/import", "run-import")
    try:
        response = client.put(
            f"/api/v1/roles/{viewer['id']}/permissions", headers=admin_headers,
            json={"permission_codes": [page_code, button_code]},
        )
        assert response.status_code == 200, response.text
        granted = set(response.json()["data"]["permissions"])
        assert {page_code, button_code, "datahub:view", "datahub:import:run"} <= granted
        assert menu_permission_code("/system/users") not in granted

        response = client.put(
            f"/api/v1/roles/{viewer['id']}/permissions", headers=admin_headers,
            json={"permission_codes": ["system:admin"]},
        )
        assert response.status_code == 400
    finally:
        restored = client.put(
            f"/api/v1/roles/{viewer['id']}/permissions", headers=admin_headers,
            json={"permission_codes": original},
        )
        assert restored.status_code == 200, restored.text


def test_write_endpoint_requires_the_specific_third_level_button(client, admin_headers):
    roles = _roles(client, admin_headers)
    viewer = roles["VIEWER"]
    original = list(viewer["permissions"])
    create_code = button_permission_code("/system/users", "create-user")
    username = "qa_button_guard_user"
    user_id = None
    try:
        # 旧 API 权限仍可读用户列表，但不能替代具体的“新增用户”按钮权限。
        response = client.put(
            f"/api/v1/roles/{viewer['id']}/permissions", headers=admin_headers,
            json={"permission_codes": ["system:user:manage"]},
        )
        assert response.status_code == 200, response.text
        viewer_headers = _login(client, "viewer", "viewer123")
        payload = {"username": username, "password": "qa12345678", "role_codes": ["VIEWER"]}
        denied = client.post("/api/v1/users", headers=viewer_headers, json=payload)
        assert denied.status_code == 403

        # 勾选三级按钮后，服务端展开 API 权限并允许该操作；另一按钮仍独立拒绝。
        response = client.put(
            f"/api/v1/roles/{viewer['id']}/permissions", headers=admin_headers,
            json={"permission_codes": [create_code]},
        )
        assert response.status_code == 200, response.text
        assert {create_code, "system:user:manage"} <= set(response.json()["data"]["permissions"])
        created = client.post("/api/v1/users", headers=viewer_headers, json=payload)
        assert created.status_code == 200, created.text
        user_id = created.json()["data"]["id"]
        denied_toggle = client.patch(
            f"/api/v1/users/{user_id}/status", headers=viewer_headers,
            params={"is_active": False},
        )
        assert denied_toggle.status_code == 403
    finally:
        if user_id is not None:
            client.patch(f"/api/v1/users/{user_id}/status", headers=admin_headers,
                         params={"is_active": False})
        restored = client.put(
            f"/api/v1/roles/{viewer['id']}/permissions", headers=admin_headers,
            json={"permission_codes": original},
        )
        assert restored.status_code == 200, restored.text


def test_customer_service_agent_endpoint_requires_button_grant(client, admin_headers):
    roles = _roles(client, admin_headers)
    viewer = roles["VIEWER"]
    original = list(viewer["permissions"])
    try:
        # 页面/API 的只读权限不应单独允许生成 AI 草稿。
        response = client.put(
            f"/api/v1/roles/{viewer['id']}/permissions", headers=admin_headers,
            json={"permission_codes": ["cs:console:view"]},
        )
        assert response.status_code == 200, response.text
        viewer_headers = _login(client, "viewer", "viewer123")
        denied = client.post("/api/v1/customer-service/messages", headers=viewer_headers,
                             json={"content": "What is the return policy?"})
        assert denied.status_code == 403
    finally:
        restored = client.put(
            f"/api/v1/roles/{viewer['id']}/permissions", headers=admin_headers,
            json={"permission_codes": original},
        )
        assert restored.status_code == 200, restored.text


def test_datahub_upload_requires_upload_button_and_file_api_permission(client, admin_headers):
    roles = _roles(client, admin_headers)
    viewer = roles["VIEWER"]
    original = list(viewer["permissions"])
    try:
        # 只有导入 API 能力，不等于获准上传原始文件。
        response = client.put(
            f"/api/v1/roles/{viewer['id']}/permissions", headers=admin_headers,
            json={"permission_codes": ["datahub:import:run"]},
        )
        assert response.status_code == 200, response.text
        viewer_headers = _login(client, "viewer", "viewer123")
        denied = client.post(
            "/api/v1/datahub/imports/upload", headers=viewer_headers,
            files={"file": ("permission-check.csv", b"sku,title\\nSKU-1,Test\\n", "text/csv")},
        )
        assert denied.status_code == 403
    finally:
        restored = client.put(
            f"/api/v1/roles/{viewer['id']}/permissions", headers=admin_headers,
            json={"permission_codes": original},
        )
        assert restored.status_code == 200, restored.text
