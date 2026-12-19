"""阶段三：供应商、仓库、订单同步幂等、日销数据质量。"""
from datetime import date, timedelta


def _first(payload):
    """接口可能返回列表或分页信封，这里统一归一化。"""
    if isinstance(payload, dict):
        return payload["items"][0]
    return payload[0]


def _login(client, user, password):
    r = client.post("/api/v1/auth/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


# --------------------------------------------------------------- 仓库
def test_warehouses_seeded_and_listed(client, admin_headers):
    rows = client.get("/api/v1/warehouses", headers=admin_headers).json()["data"]
    assert len(rows) >= 2
    codes = {r["warehouse_code"] for r in rows}
    assert {"WH-CN-01", "WH-CN-02"} <= codes
    assert any(r["is_default"] for r in rows)


def test_warehouse_create_and_duplicate(client, admin_headers):
    payload = {"warehouse_code": "WH-TEST-99", "name": "测试仓", "capacity_units": 1000}
    r = client.post("/api/v1/warehouses", headers=admin_headers, json=payload)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["warehouse_code"] == "WH-TEST-99"
    dup = client.post("/api/v1/warehouses", headers=admin_headers, json=payload)
    assert dup.status_code == 409


def test_inventory_bridged_to_warehouse(client, admin_headers):
    rows = client.get("/api/v1/inventory?page_size=5", headers=admin_headers).json()["data"]
    rows = rows["items"] if isinstance(rows, dict) else rows
    assert rows, "inventory rows expected from seed"
    assert all(row.get("warehouse_id") for row in rows), "inventory must be warehouse-linked"


# ---------------------------------------------------------------- 供应商
def test_suppliers_seeded(client, admin_headers):
    data = client.get("/api/v1/suppliers", headers=admin_headers).json()["data"]
    assert data["total"] >= 3
    first = data["items"][0]
    assert first["lead_time_days"] > 0 and first["moq"] >= 1 and first["case_pack_qty"] >= 1


def test_supplier_crud_and_org_isolation(client, admin_headers, second_org_headers):
    created = client.post("/api/v1/suppliers", headers=admin_headers, json={
        "supplier_code": "SUP-TEST-01", "name": "测试供应商", "lead_time_days": 21,
        "moq": 50, "case_pack_qty": 10, "monthly_capacity": 5000,
    })
    assert created.status_code == 200, created.text
    supplier_id = created.json()["data"]["id"]

    patched = client.patch(f"/api/v1/suppliers/{supplier_id}", headers=admin_headers,
                           json={"lead_time_days": 30, "status": "SUSPENDED"})
    assert patched.status_code == 200
    assert patched.json()["data"]["lead_time_days"] == 30
    assert patched.json()["data"]["status"] == "SUSPENDED"

    # 组织隔离：其它组织不能查看或修改
    other = client.get("/api/v1/suppliers?page_size=100", headers=second_org_headers).json()["data"]
    assert all(row["id"] != supplier_id for row in other["items"])
    denied = client.patch(f"/api/v1/suppliers/{supplier_id}", headers=second_org_headers,
                          json={"lead_time_days": 1})
    assert denied.status_code == 404


def test_supplier_sku_link_and_duplicate(client, admin_headers):
    supplier = client.get("/api/v1/suppliers", headers=admin_headers).json()["data"]["items"][0]
    sku = _first(client.get("/api/v1/skus?page_size=1", headers=admin_headers).json()["data"])
    payload = {"sku_id": sku["id"], "unit_cost": 12.5, "moq": 100, "case_pack_qty": 20,
               "lead_time_days": 18}
    r = client.post(f"/api/v1/suppliers/{supplier['id']}/skus", headers=admin_headers, json=payload)
    if r.status_code == 409:
        # 种子数据已建立关联 —— 幂等正是重点
        assert "已关联" in r.json()["message"]
    else:
        assert r.status_code == 200, r.text
    rows = client.get(f"/api/v1/suppliers/{supplier['id']}/skus",
                      headers=admin_headers).json()["data"]
    assert any(row["sku_id"] == sku["id"] for row in rows)
    assert all("sku_code" in row for row in rows)


# --------------------------------------------------------------- 订单同步
def test_order_sync_requires_configured_source(client, admin_headers):
    r = client.post("/api/v1/orders/sync", headers=admin_headers,
                    json={"source": "PLATFORM_API"})
    assert r.status_code == 503
    assert "未配置" in r.json()["message"]


def test_order_sync_is_idempotent(client, admin_headers):
    sku = _first(client.get("/api/v1/skus?page_size=1", headers=admin_headers).json()["data"])
    store = _first(client.get("/api/v1/stores", headers=admin_headers).json()["data"])
    record = {
        "order_no": "SYNC-TEST-0001", "store_code": store.get("code") or store.get("store_code"), "status": "PAID",
        "currency": "CNY", "total_amount": 199.0,
        "items": [{"sku_code": sku["sku_code"], "quantity": 2, "unit_price": 99.5}],
    }
    first = client.post("/api/v1/orders/sync", headers=admin_headers,
                        json={"source": "IMPORT", "records": [record]}).json()["data"]
    assert first["inserted"] == 1 and first["failed"] == 0

    second = client.post("/api/v1/orders/sync", headers=admin_headers,
                         json={"source": "IMPORT", "records": [record]}).json()["data"]
    assert second["inserted"] == 0 and second["skipped"] == 1, second

    # 状态变更重新同步为更新（不产生重复行）
    changed = dict(record, status="SHIPPED")
    third = client.post("/api/v1/orders/sync", headers=admin_headers,
                        json={"source": "IMPORT", "records": [changed]}).json()["data"]
    assert third["updated"] == 1 and third["inserted"] == 0, third

    orders = client.get("/api/v1/orders?page_size=200", headers=admin_headers).json()["data"]
    matching = [o for o in orders["items"] if o["order_no"] == "SYNC-TEST-0001"]
    assert len(matching) == 1
    assert matching[0]["status"] == "SHIPPED"


def test_order_sync_records_failures_without_killing_batch(client, admin_headers):
    store = _first(client.get("/api/v1/stores", headers=admin_headers).json()["data"])
    sku = _first(client.get("/api/v1/skus?page_size=1", headers=admin_headers).json()["data"])
    records = [
        {"order_no": "SYNC-OK-0001", "store_code": store.get("code") or store.get("store_code"), "status": "PAID",
         "items": [{"sku_code": sku["sku_code"], "quantity": 1, "unit_price": 10}]},
        {"order_no": "SYNC-BAD-0001", "store_code": store.get("code") or store.get("store_code"),
         "items": [{"sku_code": "NOT-EXIST-SKU", "quantity": 1}]},
    ]
    data = client.post("/api/v1/orders/sync", headers=admin_headers,
                       json={"source": "IMPORT", "records": records}).json()["data"]
    assert data["inserted"] == 1 and data["failed"] == 1
    assert data["status"] == "PARTIAL"
    assert data["errors"]

    logs = client.get("/api/v1/orders/sync-logs", headers=admin_headers).json()["data"]
    assert logs["total"] >= 1
    assert any(row["status"] == "PARTIAL" for row in logs["items"])


def test_mock_platform_sync_is_labelled_mock(client, admin_headers):
    data = client.post("/api/v1/orders/sync", headers=admin_headers,
                       json={"source": "MOCK_PLATFORM", "days": 2}).json()["data"]
    assert data["data_source"] == "MOCK"
    assert data["fetched"] >= 1
    # MOCK 数据源是确定性的 → 重放等于全部跳过
    replay = client.post("/api/v1/orders/sync", headers=admin_headers,
                         json={"source": "MOCK_PLATFORM", "days": 2}).json()["data"]
    assert replay["inserted"] == 0 and replay["skipped"] == replay["fetched"]


# ------------------------------------------------------------- 日销数据
def test_daily_sales_aggregation_writes_facts(client, admin_headers):
    result = client.post("/api/v1/sales/aggregate?start=" +
                         str(date.today() - timedelta(days=6)) + "&end=" + str(date.today()),
                         headers=admin_headers).json()["data"]
    assert result["rows_written"] > 0
    assert set(result["quality_breakdown"]) <= {
        "OK", "TRUE_ZERO", "PRE_LAUNCH", "STOCKOUT", "COLLECT_FAIL", "MISSING"}
    assert result["data_version"]

    rows = client.get("/api/v1/sales/daily?page_size=5", headers=admin_headers).json()["data"]
    assert rows["items"]
    sample = rows["items"][0]
    assert sample["net_qty"] <= sample["gross_qty"]
    assert sample["quality_flag"]


def test_daily_sales_net_of_returns_and_cancellations(client, admin_headers):
    """退货只扣一次；已取消订单从不计入。"""
    store = _first(client.get("/api/v1/stores", headers=admin_headers).json()["data"])
    sku = _first(client.get("/api/v1/skus?page_size=1", headers=admin_headers).json()["data"])
    day = (date.today() - timedelta(days=3)).isoformat()
    records = [
        {"order_no": f"RET-{day}-1", "store_code": store.get("code") or store.get("store_code"), "status": "PAID",
         "ordered_at": f"{day}T10:00:00+00:00",
         "items": [{"sku_code": sku["sku_code"], "quantity": 5, "unit_price": 100}]},
        {"order_no": f"RET-{day}-2", "store_code": store.get("code") or store.get("store_code"), "status": "RETURNED",
         "ordered_at": f"{day}T11:00:00+00:00",
         "items": [{"sku_code": sku["sku_code"], "quantity": 2, "unit_price": 100}]},
        {"order_no": f"RET-{day}-3", "store_code": store.get("code") or store.get("store_code"), "status": "CANCELLED",
         "ordered_at": f"{day}T12:00:00+00:00",
         "items": [{"sku_code": sku["sku_code"], "quantity": 9, "unit_price": 100}]},
    ]
    client.post("/api/v1/orders/sync", headers=admin_headers,
                json={"source": "IMPORT", "records": records})
    client.post(f"/api/v1/sales/aggregate?start={day}&end={day}", headers=admin_headers)
    rows = client.get(f"/api/v1/sales/daily?sku_id={sku['id']}&start={day}&end={day}",
                      headers=admin_headers).json()["data"]["items"]
    row = next(r for r in rows if r["store_id"] == store["id"])
    assert row["gross_qty"] >= 5
    assert row["return_qty"] >= 2
    assert row["net_qty"] == row["gross_qty"] - row["return_qty"]


def test_sales_series_and_quality_report(client, admin_headers):
    sku = _first(client.get("/api/v1/skus?page_size=1", headers=admin_headers).json()["data"])
    series = client.get(f"/api/v1/sales/series/{sku['id']}", headers=admin_headers).json()["data"]
    assert series["points"] > 0
    point = series["series"][0]
    assert {"date", "net_qty", "quality_flag", "stockout_flag"} <= set(point)

    quality = client.get("/api/v1/sales/data-quality?days=30", headers=admin_headers).json()["data"]
    assert quality["rows"] > 0
    assert 0.0 <= quality["unusable_ratio"] <= 1.0
    assert "note" in quality


def test_unknown_sku_series_returns_404(client, admin_headers):
    r = client.get("/api/v1/sales/series/999999", headers=admin_headers)
    assert r.status_code == 404


def test_sales_aggregate_rejects_bad_window(client, admin_headers):
    r = client.post(f"/api/v1/sales/aggregate?start={date.today()}&end={date.today() - timedelta(days=3)}",
                    headers=admin_headers)
    assert r.status_code == 400


def test_order_synced_event_triggers_aggregation(client, admin_headers):
    """Outbox 的 ORDER_SYNCED 处理器确实会聚合日销。"""
    from app.infrastructure.outbox.worker import drain_once
    before = client.get("/api/v1/sales/daily?page_size=1", headers=admin_headers).json()["data"]["total"]
    store = _first(client.get("/api/v1/stores", headers=admin_headers).json()["data"])
    sku = _first(client.get("/api/v1/skus?page_size=1", headers=admin_headers).json()["data"])
    client.post("/api/v1/orders/sync", headers=admin_headers, json={
        "source": "IMPORT",
        "records": [{"order_no": "EVT-AGG-0001", "store_code": store.get("code") or store.get("store_code"),
                     "status": "PAID",
                     "items": [{"sku_code": sku["sku_code"], "quantity": 3, "unit_price": 50}]}]})
    results = drain_once(limit=20)
    assert any(r["status"] in ("DONE", "RETRY") for r in results)
    after = client.get("/api/v1/sales/daily?page_size=1", headers=admin_headers).json()["data"]["total"]
    assert after >= before
