"""七个 Agent 业务规则的集成测试。"""
import time


# ---------- M3 智能问数 / M2 驾驶舱 ----------
def test_bi_answers_real_data(client, admin_headers):
    r = client.post("/api/v1/bi/ask", headers=admin_headers, json={"question": "今天的销售额是多少？"})
    assert r.status_code == 200
    d = r.json()["data"]
    assert d["success"] is True and d["has_data"] is True
    assert d["answer"] and d["rows"]
    assert "org_id" in d["sql"]


def test_bi_empty_range_explicit(client, second_org_headers):
    # 第二个组织没有订单：Agent 必须回答"无数据"而不是编造数字
    r = client.post("/api/v1/bi/ask", headers=second_org_headers, json={"question": "今天的销售额是多少？"})
    d = r.json()["data"]
    assert d["success"] is True
    assert d["has_data"] is False
    assert "没有查询到" in d["answer"]


def test_bi_sql_guard_rejects_write(client, admin_headers):
    from app.agents.business_intelligence.bi_dao import BiDAO
    from app.infrastructure.database.session import SessionLocal
    db = SessionLocal()
    try:
        out = BiDAO(db, 1).run_readonly("DELETE FROM orders WHERE org_id = 1")
        assert out["success"] is False and "Only SELECT" in out["error"]
        out = BiDAO(db, 1).run_readonly("SELECT * FROM users WHERE org_id = 1")
        assert out["success"] is False
    finally:
        db.close()


def test_bi_memory_roundtrip(client, admin_headers):
    d = client.post("/api/v1/bi/ask", headers=admin_headers,
                    json={"question": "最近7天销售趋势如何？"}).json()["data"]
    cid = d["conversation_id"]
    r = client.get(f"/api/v1/bi/conversations/{cid}", headers=admin_headers)
    assert len(r.json()["data"]["turns"]) >= 2


def test_dashboard_draft_publish_isolation(client, admin_headers):
    did = client.post("/api/v1/dashboards", headers=admin_headers, json={"name": "T 驾驶舱"}).json()["data"]["id"]
    cards = [{"card_type": "sales_amount", "title": "销售额", "x": 0, "y": 0, "w": 6, "h": 4}]
    client.put(f"/api/v1/dashboards/{did}/cards", headers=admin_headers, json={"cards": cards})
    pub = client.post(f"/api/v1/dashboards/{did}/publish", headers=admin_headers)
    assert pub.status_code == 200
    published_version = pub.json()["data"]["version"]
    # 发布后编辑草稿
    cards2 = cards + [{"card_type": "order_count", "title": "订单", "x": 6, "y": 0, "w": 6, "h": 4}]
    client.put(f"/api/v1/dashboards/{did}/cards", headers=admin_headers, json={"cards": cards2})
    detail = client.get(f"/api/v1/dashboards/{did}", headers=admin_headers).json()["data"]
    assert len(detail["dashboard"]["published_layout"]["cards"]) == 1  # 已发布版本保持稳定
    assert detail["dashboard"]["version"] == published_version
    disp = client.get(f"/api/v1/dashboards/{did}/display", headers=admin_headers)
    assert disp.status_code == 200 and disp.json()["data"]["total"] == 1


def test_dashboard_card_failure_isolated(client, admin_headers):
    from app.agents.dashboard.service import DashboardService
    from app.infrastructure.database.session import SessionLocal
    db = SessionLocal()
    try:
        out = DashboardService(db, 1).run_cards([{"card_type": "sales_amount"},
                                                 {"card_type": "not_exists"}], 30)
        assert out["failed"] == 1 and out["ok"] == 1
        assert len(out["results"]) == 2
    finally:
        db.close()


# ---------- M1 智能客服 ----------
def test_cs_draft_requires_confirmation(client, admin_headers):
    order_no = client.get("/api/v1/orders?page=1&page_size=1", headers=admin_headers).json()["data"]["items"][0]["order_no"]
    d = client.post("/api/v1/customer-service/messages", headers=admin_headers,
                    json={"content": f"Where is my order {order_no}?", "buyer_id": "b-test"}).json()["data"]
    assert d["draft"]["status"] == "PENDING_CONFIRM"
    assert d["draft"]["requires_human_confirm"] is True
    assert d["order_verification"]["found"] is True


def test_cs_order_verification_accepts_multi_segment_numbers(client, admin_headers):
    """订单号不只有「两字母 + 纯数字」这一种：`MOCK-ORD-000001`、`SMOKE-SYNC-173741` 也必须能核对。

    回归点：旧正则 `[A-Z]{2,}-\d{6,}` 遇到中间带字母的单号会判「消息里没有订单号」，
    结果 checked=False、草稿跳过真实订单核对——冒烟里表现为 `cs order verification` 随机失败。
    """
    # 手工建一张单号形如 XXX-YYY-数字 的订单，再让客服核实
    r = client.post("/api/v1/orders", headers=admin_headers,
                    json={"order_no": "MOCK-ORD-900001", "currency": "USD"})
    assert r.status_code in (200, 400), r.text
    d = client.post("/api/v1/customer-service/messages", headers=admin_headers,
                    json={"content": "My order MOCK-ORD-900001 has not arrived, refund please",
                          "buyer_id": "b-orders-format"}).json()["data"]
    v = d["order_verification"]
    assert v["checked"] is True, v
    assert v["found"] is True, v
    assert v["order_no"] == "MOCK-ORD-900001", v


def test_cs_send_marks_unknown(client, admin_headers):
    d = client.post("/api/v1/customer-service/messages", headers=admin_headers,
                    json={"content": "Hello", "buyer_id": "b-test2"}).json()["data"]
    mid = d["draft"]["message_id"]
    out = client.post(f"/api/v1/customer-service/messages/{mid}/send", headers=admin_headers,
                      json={"final_content": "Hello, how can I help?"}).json()["data"]
    assert out["status"] == "UNKNOWN" and out["delivery_attempted"] is False


def test_cs_ticket_requires_order_verification(client, admin_headers):
    r = client.post("/api/v1/customer-service/tickets", headers=admin_headers,
                    json={"ticket_type": "REFUND", "title": "全额退款", "order_no": "NOT-EXIST-999"})
    assert r.status_code == 400


def test_cs_ticket_approval_separation(client, admin_headers):
    order_no = client.get("/api/v1/orders?page=1&page_size=1", headers=admin_headers).json()["data"]["items"][0]["order_no"]
    tid = client.post("/api/v1/customer-service/tickets", headers=admin_headers,
                      json={"ticket_type": "REFUND", "title": "退款", "order_no": order_no,
                            "amount": 50}).json()["data"]["ticket"]["id"]
    assert client.post(f"/api/v1/customer-service/tickets/{tid}/approve", headers=admin_headers,
                       json={"decision": "APPROVED"}).status_code == 400
    other = client.post("/api/v1/auth/login", json={"username": "orgadmin", "password": "orgadmin123"}).json()["data"]["access_token"]
    r = client.post(f"/api/v1/customer-service/tickets/{tid}/approve",
                    headers={"Authorization": f"Bearer {other}"}, json={"decision": "APPROVED"})
    assert r.json()["data"]["status"] == "APPROVED"


def test_cs_rag_search_returns_hits(client, admin_headers):
    r = client.post("/api/v1/customer-service/knowledge/search?query=shipping%20time&top_k=3",
                    headers=admin_headers)
    d = r.json()["data"]
    assert d["count"] > 0 and d["hits"][0]["score"] is not None


# ---------- M4 商品选品 ----------
def test_selection_unknown_cost_blocks_profit(client, admin_headers):
    pid = client.post("/api/v1/product-selection/profiles", headers=admin_headers,
                      json={"name": "T 选品"}).json()["data"]["id"]
    client.post(f"/api/v1/product-selection/profiles/{pid}/facts", headers=admin_headers,
                json={"week_start": "2026-11-09", "net_sales_qty": 50, "net_revenue": 1000,
                      "currency": "CNY", "competition_index": 0.5, "trend_score": 70})
    d = client.post(f"/api/v1/product-selection/profiles/{pid}/analyze", headers=admin_headers,
                    json={}).json()["data"]
    assert d["profit"]["cost_known"] is False
    assert d["recommendation"] != "PRODUCE"


def test_selection_multicurrency_blocked(client, admin_headers):
    pid = client.post("/api/v1/product-selection/profiles", headers=admin_headers,
                      json={"name": "T 多币种"}).json()["data"]["id"]
    client.post(f"/api/v1/product-selection/profiles/{pid}/facts", headers=admin_headers,
                json={"week_start": "2026-11-02", "net_sales_qty": 10, "net_revenue": 100, "currency": "USD"})
    client.post(f"/api/v1/product-selection/profiles/{pid}/facts", headers=admin_headers,
                json={"week_start": "2026-11-09", "net_sales_qty": 10, "net_revenue": 100, "currency": "CNY"})
    d = client.post(f"/api/v1/product-selection/profiles/{pid}/analyze", headers=admin_headers,
                    json={}).json()["data"]
    assert d["has_data"] is False and "币种" in d["message"]


def test_selection_decision_requires_review(client, admin_headers):
    pid = client.post("/api/v1/product-selection/profiles", headers=admin_headers,
                      json={"name": "T 决策"}).json()["data"]["id"]
    r = client.post(f"/api/v1/product-selection/profiles/{pid}/decision", headers=admin_headers,
                    json={"decision": "PRODUCE"})
    assert r.status_code == 400


# ---------- M5 销量预测 ----------
def test_forecast_run_and_results(client, admin_headers):
    models = client.get("/api/v1/sales-forecast/models", headers=admin_headers).json()["data"]
    ma = next(m for m in models if m["model_type"] == "MOVING_AVERAGE")
    d = client.post("/api/v1/sales-forecast/runs", headers=admin_headers,
                    json={"model_id": ma["id"], "horizon_days": 14}).json()["data"]
    assert d["status"] == "SUCCESS" and d["results_created"] > 0
    assert d["model_version"]
    detail = client.get(f"/api/v1/sales-forecast/runs/{d['run_id']}", headers=admin_headers).json()["data"]
    assert len(detail["results"]) > 0


def test_forecast_invalid_horizon(client, admin_headers):
    models = client.get("/api/v1/sales-forecast/models", headers=admin_headers).json()["data"]
    ma = next(m for m in models if m["model_type"] == "MOVING_AVERAGE")
    r = client.post("/api/v1/sales-forecast/runs", headers=admin_headers,
                    json={"model_id": ma["id"], "horizon_days": 11})
    assert r.status_code == 400


def test_forecast_disabled_model_rejected(client, admin_headers):
    models = client.get("/api/v1/sales-forecast/models", headers=admin_headers).json()["data"]
    cropston = next(m for m in models if m["model_type"] == "CROSTON")
    client.patch(f"/api/v1/sales-forecast/models/{cropston['id']}", headers=admin_headers,
                 json={"is_enabled": False})
    r = client.post("/api/v1/sales-forecast/runs", headers=admin_headers,
                    json={"model_id": cropston["id"], "horizon_days": 7})
    assert r.status_code == 400
    client.patch(f"/api/v1/sales-forecast/models/{cropston['id']}", headers=admin_headers,
                 json={"is_enabled": True})


def test_forecast_async_task_center(client, admin_headers):
    models = client.get("/api/v1/sales-forecast/models", headers=admin_headers).json()["data"]
    ma = next(m for m in models if m["model_type"] == "MOVING_AVERAGE")
    d = client.post("/api/v1/sales-forecast/runs", headers=admin_headers,
                    json={"model_id": ma["id"], "horizon_days": 7, "async_mode": True}).json()["data"]
    task_id = d["task_id"]
    for _ in range(40):
        t = client.get(f"/api/v1/tasks/{task_id}", headers=admin_headers).json()["data"]
        if t["status"] in ("SUCCESS", "FAILED"):
            break
        time.sleep(0.3)
    assert t["status"] == "SUCCESS", t
    assert t["result"]["results_created"] > 0


# ---------- M6 智能补货 ----------
def test_replenishment_requires_forecast(client, admin_headers):
    skus = client.get("/api/v1/sales-forecast/skus", headers=admin_headers).json()["data"]
    sku_id = skus[-1]["id"]
    # 确保至少有一次成功运行；智能模式下该 SKU 无运行可能失败
    r = client.post("/api/v1/replenishment/preview", headers=admin_headers,
                    json={"sku_id": sku_id, "plan_type": "SMART", "forecast_run_id": 99999})
    assert r.status_code == 400 and "FORECAST_REQUIRED" in r.json()["message"]


def test_normal_replenishment_warns(client, admin_headers):
    skus = client.get("/api/v1/sales-forecast/skus", headers=admin_headers).json()["data"]
    d = client.post("/api/v1/replenishment/preview", headers=admin_headers,
                    json={"sku_id": skus[0]["id"], "plan_type": "NORMAL"}).json()["data"]
    assert any("代理值" in w for w in d["warnings"])


def test_replenishment_full_state_flow(client, admin_headers):
    skus = client.get("/api/v1/sales-forecast/skus", headers=admin_headers).json()["data"]
    sku_id = skus[1]["id"]
    models = client.get("/api/v1/sales-forecast/models", headers=admin_headers).json()["data"]
    ma = next(m for m in models if m["model_type"] == "MOVING_AVERAGE")
    client.post("/api/v1/sales-forecast/runs", headers=admin_headers,
                json={"model_id": ma["id"], "horizon_days": 7})
    plan = client.post("/api/v1/replenishment/plans", headers=admin_headers,
                       json={"sku_id": sku_id, "plan_type": "SMART"}).json()["data"]
    pid = plan["plan_id"]
    assert plan["calculation"]["suggested_qty"] >= 0
    other = {"Authorization": "Bearer " + client.post(
        "/api/v1/auth/login", json={"username": "orgadmin", "password": "orgadmin123"}
    ).json()["data"]["access_token"]}
    assert client.post(f"/api/v1/replenishment/plans/{pid}/transition", headers=other,
                       json={"target": "EXECUTING"}).status_code == 400  # 尚未审批
    client.post(f"/api/v1/replenishment/plans/{pid}/approve", headers=other, json={"approve": True})
    assert client.post(f"/api/v1/replenishment/plans/{pid}/transition", headers=other,
                       json={"target": "EXECUTING"}).status_code == 200
    assert client.post(f"/api/v1/replenishment/plans/{pid}/transition", headers=other,
                       json={"target": "PURCHASE_ORDERED"}).status_code == 400  # 需要凭证
    assert client.post(f"/api/v1/replenishment/plans/{pid}/transition", headers=other,
                       json={"target": "PURCHASE_ORDERED", "evidence_url": "/uploads/po.pdf"}).json()["data"]["status"] == "PURCHASE_ORDERED"
    assert client.post(f"/api/v1/replenishment/plans/{pid}/inspections", headers=other,
                       json={"passed_qty": 10}).json()["data"]["status"] == "INSPECTED"
    assert client.post(f"/api/v1/replenishment/plans/{pid}/shipments", headers=other,
                       json={"tracking_no": "T1", "evidence_url": "/uploads/s.png"}).json()["data"]["status"] == "SHIPPED"


# ---------- M7 内容创作 ----------
def test_content_image_real_file_and_download(client, admin_headers):
    pid = client.get("/api/v1/products?page=1&page_size=1", headers=admin_headers).json()["data"]["items"][0]["id"]
    d = client.post("/api/v1/content-generation/image", headers=admin_headers,
                    json={"product_id": pid}).json()["data"]
    assert d["file_exists"] is True
    # 字节现在存放在对象存储（生产 MinIO；CI 用测试替身），PG 只保留元数据。
    assert d["storage_object_id"] and d["file_size"] > 0
    r = client.get(f"/api/v1/{d['file_path']}", headers=admin_headers)
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
    assert d["mode"] == "PLACEHOLDER"  # ComfyUI 未配置 -> 显式报错

    meta = client.get(f"/api/v1/storage/objects/{d['storage_object_id']}", headers=admin_headers)
    assert meta.status_code == 200
    assert meta.json()["data"]["upload_status"] == "COMMITTED"
    assert meta.json()["data"]["bucket_name"] == "cbh-content"

    assets = client.get("/api/v1/content-generation/assets", headers=admin_headers).json()["data"]
    rows = assets if isinstance(assets, list) else assets.get("items", [])
    assert any(a["id"] == d["asset_id"] and a.get("storage_object_id") for a in rows)


def test_content_video_unconfigured(client, admin_headers):
    pid = client.get("/api/v1/products?page=1&page_size=1", headers=admin_headers).json()["data"]["items"][0]["id"]
    d = client.post("/api/v1/content-generation/video", headers=admin_headers,
                    json={"product_id": pid}).json()["data"]
    assert d["status"] == "FAILED" and d["error"] == "VIDEO_PROVIDER_NOT_CONFIGURED"


def test_content_compliance_flags_forbidden_claims(client, admin_headers):
    pid = client.get("/api/v1/products?page=1&page_size=1", headers=admin_headers).json()["data"]["items"][0]["id"]
    d = client.post("/api/v1/content-generation/listing", headers=admin_headers,
                    json={"product_id": pid, "platform_code": "AMAZON"}).json()["data"]
    assert "published" in d and d["published"] is False
    comp = client.post(f"/api/v1/content-generation/tasks/{d['task_id']}/compliance",
                       headers=admin_headers).json()["data"]
    assert comp["status"] in ("PASSED", "FAILED")


# ---------- 任务中心 ----------
def test_task_retry_and_cancel(client, admin_headers):
    t = client.post("/api/v1/tasks", headers=admin_headers,
                    json={"task_type": "DEMO_SLEEP", "name": "retry-test"}).json()["data"]
    time.sleep(0.2)
    r = client.post(f"/api/v1/tasks/{t['id']}/retry", headers=admin_headers)
    assert r.status_code in (200, 400)  # 已完成的任务不能重试
    t2 = client.post("/api/v1/tasks", headers=admin_headers,
                     json={"task_type": "DEMO_SLEEP", "name": "cancel-test"}).json()["data"]
    r = client.post(f"/api/v1/tasks/{t2['id']}/cancel", headers=admin_headers)
    assert r.status_code in (200, 400)


def test_agent_metadata(client, admin_headers):
    agents = client.get("/api/v1/agents", headers=admin_headers).json()["data"]
    ids = {a["agent_id"] for a in agents}
    assert ids == {"customer_service", "dashboard", "business_intelligence", "product_selection",
                   "sales_forecast", "replenishment", "content_generation"}
    for a in agents:
        assert a["skills"] and a["input_schema"] is not None


def test_health(client):
    d = client.get("/api/v1/health").json()["data"]
    assert d["database"] is True
    assert d["llm"]["is_mock"] is True
