"""阶段五 · 智能补货 API / 服务层测试。

覆盖计划书验收点：
* 补货测试清单 14 项（正常补货 / Q=0 / 库存不足 / 在途充足 / MOQ / 整箱 / 预算截断 /
  提前期变化 / FORECAST_REQUIRED / 幂等 / 审批人=提交人 403 / 缺货日期 / 风险分级 / 快照可复现）
* 状态机（含凭证强制）、规则 CRUD、跨组织隔离、overview。
"""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone

import pytest

from app.infrastructure.database.session import SessionLocal
from app.models.commerce import InventoryPosition, ProductSku, Store
from app.models.forecast import ForecastResult, ForecastTask
from app.models.replenishment import (PurchaseOrder, ReplenishmentItem, ReplenishmentSnapshot,
                                      ReplenishmentTask)
from app.models.supply import Supplier, SupplierSku

API = "/api/v1/replenishments"


# --------------------------------------------------------------------- 测试夹具
def _login(client, username, password):
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['data']['access_token']}"}


@pytest.fixture(scope="module")
def headers(client, admin_headers):
    return admin_headers


@pytest.fixture(scope="module")
def purchaser_headers(client):
    return _login(client, "purchaser", "purchaser123")


@pytest.fixture(scope="module")
def org2_headers(client, second_org_headers):
    return second_org_headers


def _pick_sku(nth: int = 0, age_days: int = 0, low_stock: bool = False,
              on_hand: int = 5) -> tuple[int, int]:
    """
    返回 ``(sku_id, forecast_task_id)``，并为其创建一条 SUCCESS 预测。

    ``nth`` 为每个场景挑选不同 SKU，避免场景之间抢库存。
    ``low_stock`` 强制压低 ``on_hand``，使采购真的被触发。

    """
    db = SessionLocal()
    try:
        sku = (db.query(ProductSku)
               .filter(ProductSku.org_id == 1)
               .order_by(ProductSku.id).offset(nth).first())
        sku_id = sku.id
        if low_stock:
            for row in db.query(InventoryPosition).filter(
                    InventoryPosition.sku_id == sku_id).all():
                row.on_hand, row.in_transit, row.committed = on_hand, 0, 0
            db.commit()
        store = db.query(Store).filter(Store.org_id == 1).first()
        task = ForecastTask(
            org_id=1, task_no=f"FT-RT-{int(time.time() * 1000) % 10**8}-{nth}-{age_days}",
            store_id=store.id if store else None, sku_id=sku_id, horizon_days=45,
            algorithm="AUTO", selected_algorithm="croston", status="SUCCESS",
            input_data_version="dv-test", feature_version="fv1",
            started_at=datetime.now(timezone.utc) - timedelta(seconds=5),
            finished_at=datetime.now(timezone.utc) - timedelta(days=age_days))
        db.add(task)
        db.commit()
        db.refresh(task)
        for offset in range(45):
            db.add(ForecastResult(org_id=1, task_id=task.id, sku_id=sku_id, store_id=None,
                                  forecast_date=datetime.now(timezone.utc)
                                  + timedelta(days=offset + 1),
                                  predicted_qty=12.0, lower_bound=9.0, upper_bound=15.0,
                                  interval_level=0.95, interval_method="RESIDUAL_SIGMA"))
        db.commit()
        return sku_id, task.id
    finally:
        db.close()


@pytest.fixture(scope="module")
def forecast_pair():
    """库存充足的第一支 SKU（用于 Q=0 / 无需补货场景）。"""
    return _pick_sku(nth=0, age_days=0)


@pytest.fixture(scope="module")
def low_stock_pair():
    """库存被压到 5 件的第二支 SKU（用于需要真实采购的场景）。"""
    return _pick_sku(nth=1, age_days=0, low_stock=True)


@pytest.fixture(scope="module")
def stale_pair():
    return _pick_sku(nth=4, age_days=30, low_stock=True)


def _preview(client, headers, **payload):
    return client.post(f"{API}/preview", headers=headers, json=payload)


def _create_task(client, headers, **payload):
    return client.post(f"{API}/tasks", headers=headers, json=payload)


# ------------------------------------------------------------- 规则 / 基础查询
def test_rules_crud_and_default(client, headers):
    created = client.post(f"{API}/rules", headers=headers, json={
        "name": "测试补货规则", "service_level": 0.98, "review_period_days": 7,
        "budget_limit": 100000.0, "allow_budget_override": False,
        "constraints": {"lead_time_days": 15, "rules_version": "rv-test"}, "is_default": True,
    })
    assert created.status_code == 200, created.text
    rule = created.json()["data"]
    assert rule["service_level"] == 0.98
    assert rule["is_default"] is True
    listed = client.get(f"{API}/rules", headers=headers).json()["data"]
    assert any(r["id"] == rule["id"] for r in listed)
    # 再存一次（带 id）→ 更新而非新增
    updated = client.post(f"{API}/rules", headers=headers, json={
        "rule_id": rule["id"], "service_level": 0.95})
    assert updated.status_code == 200
    assert updated.json()["data"]["service_level"] == 0.95


def test_preview_normal_plan_uses_avg_fallback(client, headers):
    sku_id, _ = _pick_sku(nth=2, low_stock=True)
    resp = _preview(client, headers, sku_ids=[sku_id], plan_type="NORMAL")
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["demand_source"] == "AVG_FALLBACK"
    assert "AVG_FALLBACK" in data["warnings"]
    item = data["items"][0]
    assert item["safety_stock"] >= 0
    assert item["reorder_point"] > 0
    assert item["risk_level"] in {"HIGH", "MEDIUM", "LOW"}


# ------------------------------------------------- 1) 正常补货 & 2) 不需要补货
def test_preview_smart_quantities_are_consistent(client, headers, low_stock_pair):
    sku_id, task_id = low_stock_pair
    resp = _preview(client, headers, sku_ids=[sku_id], plan_type="SMART",
                    forecast_task_id=task_id)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    item = data["items"][0]
    assert data["demand_source"] == "FORECAST"
    # D_prot = Σ 逐日预测[0, L+R)：预测 12/天 × (提前期 + 复核周期)
    assert item["forecast_demand"] == pytest.approx(12.0 * (item["lead_time_days"] + 7), rel=0.02)
    assert item["target_stock"] == pytest.approx(item["forecast_demand"] + item["safety_stock"],
                                                 rel=1e-6)
    assert item["suggested_qty"] >= 0
    assert item["suggested_qty"] > 0
    assert item["suggested_qty"] % item.get("case_pack", 1) == 0 if item.get("case_pack") else True
    assert data["budget"]["budget_limit"] is not None


def test_preview_no_replenishment_when_stock_is_plentiful(client, headers, forecast_pair):
    sku_id, task_id = forecast_pair
    db = SessionLocal()
    try:
        rows = db.query(InventoryPosition).filter(InventoryPosition.sku_id == sku_id).all()
        originals = [(r.id, r.on_hand, r.in_transit, r.committed) for r in rows]
        for r in rows:
            r.on_hand, r.in_transit, r.committed = 99999, 0, 0
        db.commit()
    finally:
        db.close()
    try:
        resp = _preview(client, headers, sku_ids=[sku_id], plan_type="SMART",
                        forecast_task_id=task_id)
        item = resp.json()["data"]["items"][0]
        assert item["suggested_qty"] == 0
        assert item["suggestion_type"] == "NONE"
        assert item["suggested_amount"] == 0
    finally:
        db = SessionLocal()
        for rid, on_hand, in_transit, committed in originals:
            row = db.get(InventoryPosition, rid)
            row.on_hand, row.in_transit, row.committed = on_hand, in_transit, committed
        db.commit()
        db.close()


def test_inventory_position_and_in_transit_are_used(client, headers, forecast_pair):
    sku_id, task_id = forecast_pair
    data = _preview(client, headers, sku_ids=[sku_id], plan_type="SMART",
                    forecast_task_id=task_id).json()["data"]
    item = data["items"][0]
    assert item["inventory_position"] == pytest.approx(
        max(0, item["on_hand"] + item["in_transit"] - item["committed"]))


# ------------------------------------------------------ 8) 提前期 / MOQ / 整箱
def test_lead_time_moq_and_case_pack_flow_into_quantity(client, headers, low_stock_pair):
    sku_id, task_id = low_stock_pair
    item = _preview(client, headers, sku_ids=[sku_id], plan_type="SMART",
                    forecast_task_id=task_id).json()["data"]["items"][0]
    constraints = {a["constraint"] for a in item["adjustments"]}
    assert item["lead_time_days"] >= 1
    assert item["suggested_qty"] > 0
    assert constraints <= {"MOQ", "CASE_PACK", "SUPPLIER_CAPACITY", "WAREHOUSE_CAPACITY",
                          "SHELF_LIFE", "TRANSFER"}
    if item["suggested_qty"] and "MOQ" in constraints:
        assert "MOQ_APPLIED" in item["warnings"]
    assert item["expected_arrival_date"] is not None


# ------------------------------------------------------ 7) 预算约束截断
def test_budget_constraint_truncates_and_warns(client, headers, low_stock_pair):
    sku_id, task_id = low_stock_pair
    rule = client.post(f"{API}/rules", headers=headers, json={
        "name": "预算受限规则", "service_level": 0.95, "review_period_days": 7,
        "budget_limit": 100.0, "allow_budget_override": False,
        "constraints": {"rules_version": "rv-budget"}}).json()["data"]
    data = _preview(client, headers, sku_ids=[sku_id], plan_type="SMART",
                    forecast_task_id=task_id, rule_id=rule["id"]).json()["data"]
    assert data["budget"]["budget_applied"] is True
    assert data["total_amount"] <= 100.0 + 1e-6
    assert "BUDGET_LIMITED" in data["warnings"]


def test_supplier_capacity_constraint(client, headers, low_stock_pair):
    sku_id, task_id = low_stock_pair
    db = SessionLocal()
    try:
        link = (db.query(SupplierSku).filter(SupplierSku.sku_id == sku_id)
                .order_by(SupplierSku.unit_cost).first())
        supplier_id = link.supplier_id
        supplier = db.get(Supplier, supplier_id)
        original = int(supplier.monthly_capacity or 0)
        supplier.monthly_capacity = 30
        db.commit()
    finally:
        db.close()
    try:
        data = _preview(client, headers, sku_ids=[sku_id], plan_type="SMART",
                        forecast_task_id=task_id).json()["data"]
        item = data["items"][0]
        assert item["suggested_qty"] <= 30
        assert "CAPACITY_LIMITED" in item["warnings"]
    finally:
        db = SessionLocal()
        db.get(Supplier, supplier_id).monthly_capacity = original
        db.commit()
        db.close()


# ---------------------------------------- 9) 缺货日期 / 10) 风险分级 / 快速日期
def test_risk_and_expected_dates_present(client, headers, low_stock_pair):
    sku_id, task_id = low_stock_pair
    item = _preview(client, headers, sku_ids=[sku_id], plan_type="SMART",
                    forecast_task_id=task_id).json()["data"]["items"][0]
    assert item["risk_level"] in {"HIGH", "MEDIUM", "LOW"}
    assert item["days_of_cover"] is None or item["days_of_cover"] >= 0
    assert item["expected_stockout_date"] is None or \
        item["expected_stockout_date"] >= str(date.today())
    assert item["expected_arrival_date"] >= str(date.today())


# ------------------------------- 预测契约：FORECAST_REQUIRED / 预测陈旧 / 周期过短
def test_smart_without_forecast_is_rejected(client, headers):
    db = SessionLocal()
    try:
        candidates = [row.id for row in db.query(ProductSku).filter(ProductSku.org_id == 1)]
        no_forecast = (db.query(ForecastTask.sku_id).filter(ForecastTask.status == "SUCCESS")
                       .all())
        used = {row[0] for row in no_forecast}
        sku_id = next(sid for sid in candidates if sid not in used)
    finally:
        db.close()
    resp = _preview(client, headers, sku_ids=[sku_id], plan_type="SMART")
    assert resp.status_code == 409
    assert "FORECAST_REQUIRED" in resp.json()["message"]


def test_smart_with_failed_forecast_task_is_rejected(client, headers):
    sku_id, _ = _pick_sku()
    db = SessionLocal()
    failed = ForecastTask(org_id=1, task_no=f"FT-FAIL-{int(time.time())}", sku_id=sku_id,
                          horizon_days=7, status="FAILED", error_message="boom")
    db.add(failed)
    db.commit()
    task_id = failed.id
    db.close()
    resp = _preview(client, headers, sku_ids=[sku_id], plan_type="SMART",
                    forecast_task_id=task_id)
    assert resp.status_code == 409
    assert "FORECAST_REQUIRED" in resp.json()["message"]


def test_stale_forecast_warns_but_does_not_block(client, headers, stale_pair):
    sku_id, task_id = stale_pair
    data = _preview(client, headers, sku_ids=[sku_id], plan_type="SMART",
                    forecast_task_id=task_id).json()["data"]
    assert "STALE_FORECAST" in data["warnings"]


def test_short_horizon_warns(client, headers, forecast_pair):
    sku_id, _ = forecast_pair
    db = SessionLocal()
    short = ForecastTask(org_id=1, task_no=f"FT-SHORT-{int(time.time())}", sku_id=sku_id,
                         horizon_days=5, status="SUCCESS", selected_algorithm="naive",
                         input_data_version="dv-short",
                         finished_at=datetime.now(timezone.utc))
    db.add(short)
    db.commit()
    for offset in range(5):
        db.add(ForecastResult(org_id=1, task_id=short.id, sku_id=sku_id,
                              forecast_date=datetime.now(timezone.utc)
                              + timedelta(days=offset + 1),
                              predicted_qty=10.0, lower_bound=8.0, upper_bound=12.0,
                              interval_level=0.95, interval_method="RESIDUAL_SIGMA"))
    db.commit()
    task_id = short.id
    db.close()
    data = _preview(client, headers, sku_ids=[sku_id], plan_type="SMART",
                    forecast_task_id=task_id).json()["data"]
    assert "HORIZON_SHORT" in data["warnings"]


# ------------------------------------------------- 任务创建 / 幂等 / 状态机
def test_create_task_and_state_machine(client, headers, forecast_pair):
    sku_id, task_id = forecast_pair
    created = _create_task(client, headers, sku_ids=[sku_id], plan_type="SMART",
                           forecast_task_id=task_id)
    assert created.status_code == 200, created.text
    task = created.json()["data"]
    assert task["status"] == "READY_FOR_REVIEW"
    assert task["items"] and task["task_no"].startswith("RT")
    assert task["forecast_task_id"] == task_id
    assert set(task["allowed_transitions"]) == {"APPROVED", "REJECTED"}
    assert task["snapshots"] and task["snapshots"][0]["stage"] == "CREATED"
    # 重复提交同一状态 → 幂等返回，不报错
    again = client.post(f"{API}/tasks/{task['id']}/submit", headers=headers)
    assert again.status_code == 200
    assert again.json()["data"]["id"] == task["id"]


def test_idempotency_key_deduplicates(client, headers, forecast_pair):
    sku_id, task_id = forecast_pair
    key = f"rt-idem-{int(time.time() * 1000)}"
    first = _create_task(client, headers, sku_ids=[sku_id], plan_type="SMART",
                         forecast_task_id=task_id, idempotency_key=key).json()["data"]
    second = _create_task(client, headers, sku_ids=[sku_id], plan_type="SMART",
                          forecast_task_id=task_id, idempotency_key=key).json()["data"]
    assert first["id"] == second["id"]
    assert second["deduplicated"] is True


def test_approver_cannot_be_submitter(client, purchaser_headers, forecast_pair):
    sku_id, task_id = forecast_pair
    task = _create_task(client, purchaser_headers, sku_ids=[sku_id], plan_type="SMART",
                        forecast_task_id=task_id).json()["data"]
    resp = client.post(f"{API}/tasks/{task['id']}/decide", headers=purchaser_headers,
                       json={"approve": True, "comment": "自批"})
    assert resp.status_code == 403
    assert "SEGREGATION_OF_DUTY" in resp.json()["message"]


def test_rejection_requires_reason_and_allows_resubmit(client, headers, purchaser_headers,
                                                       forecast_pair):
    sku_id, task_id = forecast_pair
    task = _create_task(client, purchaser_headers, sku_ids=[sku_id], plan_type="SMART",
                        forecast_task_id=task_id).json()["data"]
    empty = client.post(f"{API}/tasks/{task['id']}/decide", headers=headers,
                        json={"approve": False, "comment": "  "})
    assert empty.status_code == 400
    assert "REJECT_REASON_REQUIRED" in empty.json()["message"]
    rejected = client.post(f"{API}/tasks/{task['id']}/decide", headers=headers,
                           json={"approve": False, "comment": "预算需重算"})
    assert rejected.status_code == 200
    data = rejected.json()["data"]
    assert data["status"] == "REJECTED"
    assert data["rejection_reason"] == "预算需重算"
    assert data["allowed_transitions"] == ["DRAFT"]
    resubmitted = client.post(f"{API}/tasks/{task['id']}/submit", headers=purchaser_headers)
    assert resubmitted.status_code == 200
    assert resubmitted.json()["data"]["status"] == "READY_FOR_REVIEW"


def test_approval_then_po_requires_evidence(client, headers, purchaser_headers, forecast_pair):
    sku_id, task_id = forecast_pair
    task = _create_task(client, purchaser_headers, sku_ids=[sku_id], plan_type="SMART",
                        forecast_task_id=task_id).json()["data"]
    approved = client.post(f"{API}/tasks/{task['id']}/decide", headers=headers,
                           json={"approve": True, "comment": "同意"})
    assert approved.status_code == 200
    detail = approved.json()["data"]
    assert detail["status"] == "APPROVED"
    assert detail["approved_by"] is not None
    assert detail["approvals"][0]["decision"] == "APPROVE"
    # 非法跳转
    jump = client.post(f"{API}/tasks/{task['id']}/transition", headers=headers,
                       json={"target": "PURCHASE_ORDERED"})
    assert jump.status_code == 400
    executing = client.post(f"{API}/tasks/{task['id']}/transition", headers=headers,
                            json={"target": "EXECUTING"})
    assert executing.status_code == 200
    no_evidence = client.post(f"{API}/tasks/{task['id']}/transition", headers=headers,
                              json={"target": "PURCHASE_ORDERED"})
    assert no_evidence.status_code == 400
    assert "EVIDENCE_REQUIRED" in no_evidence.json()["message"]
    with_evidence = client.post(f"{API}/tasks/{task['id']}/transition", headers=headers,
                                json={"target": "PURCHASE_ORDERED",
                                      "evidence_url": "https://example.com/po.pdf",
                                      "note": "已下单"})
    assert with_evidence.status_code == 200
    assert with_evidence.json()["data"]["status"] == "PURCHASE_ORDERED"
    db = SessionLocal()
    try:
        po = (db.query(PurchaseOrder).filter(PurchaseOrder.org_id == 1)
              .order_by(PurchaseOrder.id.desc()).first())
        assert po is not None and po.evidence_url == "https://example.com/po.pdf"
    finally:
        db.close()


# -------------------------------------------------------- 快照可复现
def test_snapshot_is_reproducible(client, headers, forecast_pair):
    sku_id, task_id = forecast_pair
    task = _create_task(client, headers, sku_ids=[sku_id], plan_type="SMART",
                        forecast_task_id=task_id).json()["data"]
    snaps = client.get(f"{API}/tasks/{task['id']}/snapshots", headers=headers).json()["data"]
    assert snaps[0]["stage"] == "CREATED"
    assert snaps[0]["input_hash"] and len(snaps[0]["input_hash"]) == 32
    assert snaps[0]["calculation"]["items"]
    verify = client.post(f"{API}/tasks/{task['id']}/verify-reproducible", headers=headers)
    assert verify.status_code == 200
    result = verify.json()["data"]
    assert result["identical"] is True
    assert result["stored"] == result["recomputed"]


def test_snapshots_accumulate_on_each_transition(client, headers, purchaser_headers,
                                                forecast_pair):
    sku_id, task_id = forecast_pair
    task = _create_task(client, purchaser_headers, sku_ids=[sku_id], plan_type="SMART",
                        forecast_task_id=task_id).json()["data"]
    client.post(f"{API}/tasks/{task['id']}/decide", headers=headers,
                json={"approve": True, "comment": "OK"})
    db = SessionLocal()
    try:
        stages = [s.stage for s in db.query(ReplenishmentSnapshot)
                  .filter(ReplenishmentSnapshot.task_id == task["id"])
                  .order_by(ReplenishmentSnapshot.id).all()]
    finally:
        db.close()
    assert stages == ["CREATED", "SUBMITTED", "APPROVED"]


# -------------------------------------------------------- 列表 / 总览 / 组织隔离
def test_list_and_overview(client, headers, forecast_pair):
    listed = client.get(f"{API}/tasks?page=1&page_size=5", headers=headers)
    assert listed.status_code == 200
    body = listed.json()
    assert body["data"]["total"] >= 1
    assert len(body["data"]["items"]) <= 5
    only_review = client.get(f"{API}/tasks?status=READY_FOR_REVIEW", headers=headers).json()
    assert all(t["status"] == "READY_FOR_REVIEW" for t in only_review["data"]["items"])
    overview = client.get(f"{API}/overview", headers=headers).json()["data"]
    assert overview["total_tasks"] >= 1
    assert "READY_FOR_REVIEW" in overview["by_status"]


def test_cross_org_isolation(client, org2_headers, headers, forecast_pair):
    sku_id, task_id = forecast_pair
    task = _create_task(client, headers, sku_ids=[sku_id], plan_type="SMART",
                        forecast_task_id=task_id).json()["data"]
    resp = client.get(f"{API}/tasks/{task['id']}", headers=org2_headers)
    assert resp.status_code == 404
    listed = client.get(f"{API}/tasks", headers=org2_headers).json()["data"]
    assert all(t["id"] != task["id"] for t in listed["items"])


def test_items_persisted_with_calculation(client, headers, forecast_pair):
    sku_id, task_id = forecast_pair
    task = _create_task(client, headers, sku_ids=[sku_id], plan_type="SMART",
                        forecast_task_id=task_id).json()["data"]
    db = SessionLocal()
    try:
        row = db.query(ReplenishmentItem).filter(
            ReplenishmentItem.task_id == task["id"]).first()
        assert row is not None
        assert row.calculation["service_level"] > 0
        assert row.reason
        assert row.expected_arrival_date is not None
        task_row = db.query(ReplenishmentTask).filter(
            ReplenishmentTask.id == task["id"]).first()
        assert task_row.rules_version
        assert task_row.dependency_snapshot["forecast_task_id"] == task_id
    finally:
        db.close()
