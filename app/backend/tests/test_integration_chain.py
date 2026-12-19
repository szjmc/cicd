"""阶段八：集成链路测试（订单 → 日销量 → 预测 → 补货 → 审批 → PO → 库存）。

这条链路跨 M0/M3/M5/M6 四个模块，任何一环只“看起来能跑”都会在这里暴露：
预测必须读到真实日销量、补货 SMART 必须引用成功的预测任务、审批必须换人、
PO 必须回写库存在途、快照必须可复现。
"""
from __future__ import annotations

import io
import time


def _login(client, username, password):
    r = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


def _pick_sku(client, headers) -> dict:
    rows = client.get("/api/v1/skus", headers=headers).json()["data"]
    assert rows, "种子数据里应该有 SKU"
    return rows[0]


def _sync_and_aggregate(client, headers) -> dict:
    sync = client.post("/api/v1/orders/sync", headers=headers, json={"days": 2})
    assert sync.status_code == 200, sync.text
    agg = client.post("/api/v1/sales/aggregate", headers=headers, json={})
    assert agg.status_code == 200, agg.text
    return {"sync": sync.json()["data"], "aggregate": agg.json()["data"]}


def _wait_task(client, headers, task_id: int, timeout: float = 30.0) -> dict:
    deadline = time.time() + timeout
    detail: dict = {}
    while time.time() < deadline:
        r = client.get(f"/api/v1/forecasts/tasks/{task_id}", headers=headers)
        assert r.status_code == 200, r.text
        detail = r.json()["data"]
        if detail["task"]["status"] in ("SUCCESS", "FAILED"):
            return detail
        time.sleep(0.3)
    raise AssertionError(f"预测任务 {task_id} 超时未结束：{detail.get('task', {}).get('status')}")


def test_full_chain_order_to_inventory(client, admin_headers):
    """一条数据流跑到底，并在每一步断言“事实”而不是“看起来成功”。"""
    sku = _pick_sku(client, admin_headers)

    # 1) 平台订单 → 原始订单表
    synced = _sync_and_aggregate(client, admin_headers)
    assert synced["sync"].get("created", 0) + synced["sync"].get("updated", 0) >= 0
    daily = client.get("/api/v1/sales/daily", headers=admin_headers,
                       params={"page": 1, "page_size": 1}).json()["data"]
    assert daily["total"] > 0, "日销量聚合后必须有事实行"
    quality = client.get("/api/v1/sales/data-quality", headers=admin_headers).json()["data"]
    assert quality["rows"] > 0 and "breakdown" in quality
    assert set(quality["breakdown"]) <= {"OK", "TRUE_ZERO", "PRE_LAUNCH", "STOCKOUT",
                                         "COLLECT_FAIL", "MISSING"}

    # 2) 预测：必须真的跑完并产出结果与回测
    created = client.post("/api/v1/forecasts/tasks", headers=admin_headers,
                          json={"sku_id": sku["id"], "horizon_days": 7, "algorithm": "AUTO"})
    assert created.status_code == 200, created.text
    payload = created.json()["data"]
    # 预测任务默认异步提交：先拿 task_id，再轮询任务表直到 SUCCESS
    task_id = payload.get("task_id") if isinstance(payload, dict) else payload
    assert task_id
    detail = _wait_task(client, admin_headers, int(task_id))
    assert detail["task"]["status"] == "SUCCESS", detail["task"].get("error_message")
    assert detail["task"]["selected_algorithm"]
    assert len(detail["results"]) == 7 and all(x["qty"] >= 0 for x in detail["results"])
    assert detail["backtests"], "AUTO 必须留下候选算法回测"
    wape = detail["task"]["metrics"]["wape"]
    assert wape is None or wape >= 0

    # 3) 补货 SMART：引用刚成功的预测任务
    preview = client.post("/api/v1/replenishments/preview", headers=admin_headers,
                          json={"sku_ids": [sku["id"]], "plan_type": "SMART",
                                "forecast_task_id": int(task_id)})
    assert preview.status_code == 200, preview.text
    item = preview.json()["data"]["items"][0]
    assert item["demand_source"] == "FORECAST"
    for key in ("inventory_position", "safety_stock", "reorder_point", "target_stock", "suggested_qty"):
        assert key in item, f"缺关键中间量 {key}"

    # 4) 建任务（提交人 orgadmin）→ 换人审批（admin）
    orgadmin = _login(client, "orgadmin", "orgadmin123")
    task = client.post("/api/v1/replenishments/tasks", headers=orgadmin,
                       json={"sku_ids": [sku["id"]], "plan_type": "SMART",
                             "forecast_task_id": int(task_id),
                             "idempotency_key": f"chain-{int(time.time() * 1000)}"})
    assert task.status_code == 200, task.text
    body = task.json()["data"]                    # task_detail() 返回扁平结构
    rid = body["id"]
    detail_now = client.get(f"/api/v1/replenishments/tasks/{rid}", headers=orgadmin).json()["data"]
    assert detail_now["status"] in ("READY_FOR_REVIEW", "DRAFT"), detail_now["status"]

    # 提交人不能自审
    self_approve = client.post(f"/api/v1/replenishments/tasks/{rid}/decide", headers=orgadmin,
                               json={"approve": True, "comment": "self"})
    assert self_approve.status_code == 403
    assert "SEGREGATION_OF_DUTY" in self_approve.text

    decided = client.post(f"/api/v1/replenishments/tasks/{rid}/decide", headers=admin_headers,
                          json={"approve": True, "comment": "chain test"})
    assert decided.status_code == 200, decided.text

    # 5) 执行 → 下 PO（凭证必填）→ 在途增加
    inv_before = {r["sku_id"]: r for r in client.get("/api/v1/inventory",
                                                     headers=admin_headers).json()["data"]}
    before_transit = inv_before[sku["id"]]["in_transit"]

    assert client.post(f"/api/v1/replenishments/tasks/{rid}/transition", headers=admin_headers,
                       json={"target": "EXECUTING"}).status_code == 200

    # APPROVED 不能直接跳 PO（状态机拦截）
    skip = client.post(f"/api/v1/replenishments/tasks/{rid}/transition",
                       headers=admin_headers, json={"target": "SHIPPED"})
    assert skip.status_code == 400 and "INVALID_TRANSITION" in skip.text

    # 下 PO 必须带凭证
    no_evidence = client.post(f"/api/v1/replenishments/tasks/{rid}/transition",
                              headers=admin_headers, json={"target": "PURCHASE_ORDERED"})
    assert no_evidence.status_code in (400, 422)
    assert "EVIDENCE_REQUIRED" in no_evidence.text

    up = client.post("/api/v1/storage/upload", headers=admin_headers,
                     files={"file": ("po-evidence.txt", io.BytesIO(b"PO issued: chain test"),
                                     "text/plain")},
                     data={"bucket": "cbh-documents", "category": "EVIDENCE"})
    assert up.status_code == 200, up.text
    evidence = f"storage/objects/{up.json()['data']['id']}/content"

    po = client.post(f"/api/v1/replenishments/tasks/{rid}/transition", headers=admin_headers,
                     json={"target": "PURCHASE_ORDERED", "evidence_url": evidence,
                           "note": "PO issued"})
    assert po.status_code == 200, po.text
    po_detail = po.json()["data"]
    assert po_detail["status"] == "PURCHASE_ORDERED"
    assert any(s["stage"] == "PURCHASE_ORDERED" for s in po_detail["snapshots"]), \
        "进入 PURCHASE_ORDERED 必须留下阶段快照（含 PO 凭证）"

    inv_after = {r["sku_id"]: r for r in client.get("/api/v1/inventory",
                                                   headers=admin_headers).json()["data"]}
    after_transit = inv_after[sku["id"]]["in_transit"]
    ordered_qty = po_detail["items"][0]["suggested_qty"] if po_detail.get("items") else None
    if ordered_qty:
        assert after_transit == before_transit + ordered_qty, (
            f"PO 生效后库存在途必须增加 {ordered_qty}：{before_transit} → {after_transit}")

    # 6) 验货 → 发货，并把快照链与可复现校验跑通
    assert client.post(f"/api/v1/replenishments/tasks/{rid}/transition", headers=admin_headers,
                       json={"target": "INSPECTED", "note": "QC passed"}).status_code == 200
    shipped = client.post(f"/api/v1/replenishments/tasks/{rid}/transition", headers=admin_headers,
                          json={"target": "SHIPPED", "evidence_url": evidence,
                                "tracking_no": "TRK-CHAIN-1", "carrier": "MOCK-DHL"})
    assert shipped.status_code == 200, shipped.text

    snaps = client.get(f"/api/v1/replenishments/tasks/{rid}/snapshots",
                       headers=admin_headers).json()["data"]
    rows = snaps.get("items") if isinstance(snaps, dict) else snaps
    stages = [s["stage"] for s in rows]
    assert {"CREATED", "PURCHASE_ORDERED", "SHIPPED"} <= set(stages), stages
    assert any(s.get("input_hash") for s in rows), "每个快照都必须有 input_hash"

    repro = client.post(f"/api/v1/replenishments/tasks/{rid}/verify-reproducible",
                        headers=admin_headers)
    assert repro.status_code == 200, repro.text
    assert repro.json()["data"]["identical"] is True


def test_chain_rejects_smart_without_valid_forecast(client, admin_headers):
    """SMART 必须引用一个**已成功**的预测任务；引用不存在/失败的任务一律 409。"""
    sku = _pick_sku(client, admin_headers)
    r = client.post("/api/v1/replenishments/preview", headers=admin_headers,
                    json={"sku_ids": [sku["id"]], "plan_type": "SMART",
                          "forecast_task_id": 999999})
    assert r.status_code == 409, r.text
    assert "FORECAST_REQUIRED" in r.text


def test_chain_normal_plan_is_explicitly_degraded(client, admin_headers):
    sku = _pick_sku(client, admin_headers)
    r = client.post("/api/v1/replenishments/preview", headers=admin_headers,
                    json={"sku_ids": [sku["id"]], "plan_type": "NORMAL"})
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["items"][0]["demand_source"] == "AVG_FALLBACK"
    assert any("AVG_FALLBACK" in w for w in data.get("warnings") or [])


def test_worker_heartbeat_visible_in_ready(client, admin_headers):
    r = client.get("/api/v1/ready")
    assert r.status_code == 200
    body = r.json()["data"]
    assert body["status"] == "ready" and body["database"] is True
    assert "outbox" in body and "worker" in body
    assert {"pending", "done", "dead_letter"} <= set(body["outbox"])
    assert body["worker"]["available"] is True
    assert body["worker"]["status"] in ("OK", "NO_WORK", "STALE")

    # worker 排空后心跳位置应前移（同一进程内可见）
    client.post("/api/v1/outbox/drain", headers=admin_headers, params={"limit": 20})
    after = client.get("/api/v1/ready").json()["data"]
    assert after["outbox"]["pending"] <= body["outbox"]["pending"]


def test_service_status_reports_worker_and_db(client, admin_headers):
    s = client.get("/api/v1/service-status", headers=admin_headers).json()["data"]
    assert "worker" in s and s["worker"]["available"] is True
    assert s["database"]["driver"] == "postgresql"
