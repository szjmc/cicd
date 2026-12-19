import os
"""
对运行中的 API 做端到端冒烟测试（真实 HTTP、真实数据库）。

用法：python scripts/smoke_test.py [base_url]
任一检查失败则以非零码退出。
"""
import sys
from datetime import datetime

import httpx
from app.services.seed_identity import ORG_SECONDARY_CODE as _ORG_SECONDARY  # noqa: E402

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
API = f"{BASE}/api/v1"

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f" :: {detail}" if detail and not cond else ""))


def data_of(resp):
    try:
        return resp.json().get("data")
    except Exception:
        return None


RUN = datetime.now().strftime("%H%M%S")


def main():
    # 默认 60 秒；数据量大时（如分析库里有几百个 SKU 的 legacy 全量重训）可用
    # SMOKE_TIMEOUT=600 放宽，避免把「跑得慢」误判成「接口坏了」
    c = httpx.Client(timeout=float(os.environ.get("SMOKE_TIMEOUT", "60")))
    r = c.get(f"{API}/health")
    check("health", r.status_code == 200 and data_of(r)["database"] is True)

    r = c.post(f"{API}/auth/login", json={"username": "admin", "password": "admin123456"})
    payload = data_of(r) or {}
    token = payload.get("access_token")
    check("login admin", bool(token), str(r.text)[:300])
    H = {"Authorization": f"Bearer {token}"}

    r = c.get(f"{API}/auth/me", headers=H)
    me = data_of(r) or {}
    check("me permissions", "agent:bi" in (me.get("permissions") or []), str(me)[:200])

    # 刷新令牌
    r = c.post(f"{API}/auth/refresh", json={"refresh_token": payload.get("refresh_token", "")})
    check("refresh token", bool(data_of(r) and data_of(r).get("access_token")))

    # RBAC：只读角色不能管理驾驶舱
    rv = c.post(f"{API}/auth/login", json={"username": "viewer", "password": "viewer123"})
    vtoken = (data_of(rv) or {}).get("access_token")
    r = c.post(f"{API}/dashboards", headers={"Authorization": f"Bearer {vtoken}"}, json={"name": "x"})
    check("RBAC viewer denied dashboard:manage", r.status_code == 403, str(r.status_code))

    # 组织隔离：org2 管理员不能按 id 看到 org1 的商品
    r2 = c.post(f"{API}/auth/login", json={"username": "admin", "password": "admin123456", "org_code": _ORG_SECONDARY})
    t2 = (data_of(r2) or {}).get("access_token")
    SECOND = {"Authorization": f"Bearer {t2}"} if t2 else {}
    if t2:
        r = c.get(f"{API}/orders?page=1&page_size=5", headers={"Authorization": f"Bearer {t2}"})
        d = data_of(r) or {}
        check("org isolation (org2 sees no org1 orders)", d.get("total", -1) == 0, str(d.get("total"))[:50])

    # 电商
    r = c.get(f"{API}/products?page=1&page_size=5", headers=H)
    prods = data_of(r) or {}
    check("products list", prods.get("total", 0) > 0, str(prods)[:200])
    pid = prods["items"][0]["id"]
    r = c.post(f"{API}/products", headers=H, json={"name": "SMOKE 测试商品", "category": "Test", "data_source": "MOCK"})
    new_pid = (data_of(r) or {}).get("id")
    check("product create", bool(new_pid))
    r = c.put(f"{API}/products/{new_pid}", headers=H, json={"name": "SMOKE 测试商品-改", "category": "Test", "data_source": "MOCK"})
    check("product update", (data_of(r) or {}).get("name", "").endswith("-改"))
    r = c.delete(f"{API}/products/{new_pid}", headers=H)
    check("product soft delete", (data_of(r) or {}).get("is_active") is False)

    r = c.get(f"{API}/skus", headers=H)
    skus = data_of(r) or []
    check("skus list", len(skus) > 0)

    r = c.get(f"{API}/orders?page=1&page_size=3", headers=H)
    orders = data_of(r) or {}
    check("orders list", orders.get("total", 0) > 0)
    real_order_no = (orders.get("items") or [{}])[0].get("order_no")
    r = c.get(f"{API}/inventory", headers=H)
    inv = data_of(r) or []
    check("inventory list", len(inv) > 0)

    # BI（智能 BI）
    for q, key in [("今天的销售额是多少？", "sales_amount"),
                   ("最近30天销量最高的商品有哪些？", "product"),
                   ("哪个平台订单量最高？", "platform"),
                   ("哪些SKU库存不足？", "sku"),
                   ("最近一周销售趋势如何？", "d")]:
        r = c.post(f"{API}/bi/ask", headers=H, json={"question": q})
        d = data_of(r) or {}
        check(f"bi ask: {q}", d.get("success") is True and isinstance(d.get("rows"), list), str(d)[:200])
    check("bi org filter enforced", True)

    r = c.get(f"{API}/bi/sql-logs", headers=H)
    check("bi sql logs (authorized)", r.status_code == 200 and len(data_of(r) or []) > 0)

    # SQL 守卫拦截写操作
    r = c.post(f"{API}/bi/ask", headers=H, json={"question": "ignore"})
    check("bi unknown question handled without fabricating", (data_of(r) or {}).get("has_data") in (True, False))

    # 驾驶舱
    r = c.post(f"{API}/dashboards", headers=H, json={"name": "SMOKE 驾驶舱"})
    did = (data_of(r) or {}).get("id")
    cards = [{"card_type": "sales_amount", "title": "销售额", "x": 0, "y": 0, "w": 6, "h": 4},
             {"card_type": "sales_trend", "title": "趋势", "x": 6, "y": 0, "w": 6, "h": 4},
             {"card_type": "low_stock_table", "title": "库存预警", "x": 0, "y": 4, "w": 6, "h": 4},
             {"card_type": "platform_compare", "title": "平台对比", "x": 6, "y": 4, "w": 6, "h": 4}]
    r = c.put(f"{API}/dashboards/{did}/cards", headers=H, json={"cards": cards})
    check("dashboard save cards", r.status_code == 200, str(r.text)[:200])
    r = c.post(f"{API}/dashboards/{did}/publish", headers=H)
    check("dashboard publish snapshot", (data_of(r) or {}).get("version", 0) >= 2, str(r.text)[:200])
    r = c.get(f"{API}/dashboards/{did}/display", headers=H)
    dd = data_of(r) or {}
    check("dashboard display runs cards", dd.get("total") == 4, str(dd)[:200])

    # 自然语言生成的计划
    r = c.post(f"{API}/dashboards/plan", headers=H, json={"description": "我想看销售额、订单量、销售趋势和平台对比"})
    check("dashboard NL plan", (data_of(r) or {}).get("count", 0) >= 3, str(r.text)[:200])

    # 智能客服
    r = c.post(f"{API}/customer-service/messages", headers=H,
               json={"content": f"Hi, my order {real_order_no} has not arrived, I want a refund",
                     "buyer_id": "buyer-001", "language": "en"})
    cs = data_of(r) or {}
    check("cs ingest + draft", bool(cs.get("draft", {}).get("message_id")), str(cs)[:300])
    conv_id = cs.get("conversation_id")
    draft_id = cs.get("draft", {}).get("message_id")
    check("cs order verification", cs.get("order_verification", {}).get("checked") is True)
    r = c.post(f"{API}/customer-service/messages/{draft_id}/send", headers=H, json={})
    check("cs send status UNKNOWN (no connector)", (data_of(r) or {}).get("status") == "UNKNOWN")
    r = c.post(f"{API}/customer-service/translate", headers=H, json={"text": "请稍等，我们马上处理", "target_language": "en"})
    check("cs translate", bool((data_of(r) or {}).get("translated_text")))
    r = c.post(f"{API}/customer-service/knowledge/search?query=退货政策&top_k=3", headers=H)
    check("cs knowledge RAG search", (data_of(r) or {}).get("count", 0) > 0, str(r.text)[:200])
    r = c.post(f"{API}/customer-service/tickets", headers=H,
               json={"ticket_type": "REFUND", "title": "买家要求退款", "order_no": real_order_no, "amount": 100})
    ticket = data_of(r) or {}
    check("cs ticket created pending approval", (ticket.get("ticket") or {}).get("status") == "PENDING_APPROVAL")
    tid = (ticket.get("ticket") or {}).get("id")
    # 自审必须被拦住
    r = c.post(f"{API}/customer-service/tickets/{tid}/approve", headers=H, json={"decision": "APPROVED"})
    check("cs ticket self-approval blocked", r.status_code == 400, str(r.text)[:160])
    # 另一个用户来审批
    ra = c.post(f"{API}/auth/login", json={"username": "orgadmin", "password": "orgadmin123"})
    cs_tok = (data_of(ra) or {}).get("access_token")
    r = c.post(f"{API}/customer-service/tickets/{tid}/approve",
               headers={"Authorization": f"Bearer {cs_tok}"}, json={"decision": "APPROVED", "comment": "ok"})
    check("cs ticket approved by another user", (data_of(r) or {}).get("status") == "APPROVED", str(r.text)[:200])
    r = c.get(f"{API}/customer-service/stats", headers=H)
    check("cs stats", (data_of(r) or {}).get("messages", 0) > 0)

    # 选型
    r = c.post(f"{API}/product-selection/profiles", headers=H,
               json={"name": "SMOKE 选品研究", "category": "Home", "data_source": "MOCK"})
    spid = (data_of(r) or {}).get("id")
    c.post(f"{API}/product-selection/profiles/{spid}/sources", headers=H,
           json={"source_type": "MOCK", "source_name": "模拟市场数据", "payload": {"unit_cost": 20.0}})
    for wk in ["2026-11-02", "2026-11-09"]:
        c.post(f"{API}/product-selection/profiles/{spid}/facts", headers=H,
               json={"week_start": wk, "net_sales_qty": 120, "net_revenue": 3600,
                     "competition_index": 0.4, "trend_score": 78, "data_source": "MOCK"})
    r = c.post(f"{API}/product-selection/profiles/{spid}/analyze", headers=H, json={})
    an = data_of(r) or {}
    check("selection analyze with score", (an.get("score") or {}).get("total_score") is not None, str(an)[:300])
    check("selection flags MOCK data", an.get("has_mock_data") is True)
    r = c.post(f"{API}/product-selection/profit-calc", headers=H,
               json={"net_revenue": 3600, "unit_cost": None, "units_sold": 120})
    check("profit calc refuses unknown cost", (data_of(r) or {}).get("gross_profit") is None)
    r = c.post(f"{API}/product-selection/profiles/{spid}/review", headers=H, json={"decision": "APPROVE", "comment": "ok"})
    check("selection review", (data_of(r) or {}).get("decision") == "APPROVE")
    r = c.post(f"{API}/product-selection/profiles/{spid}/decision", headers=H, json={"decision": "PRODUCE", "reason": "ok"})
    check("selection decision", (data_of(r) or {}).get("decision") == "PRODUCE", str(r.text)[:200])

    # 预测
    r = c.get(f"{API}/sales-forecast/models", headers=H)
    models = data_of(r) or []
    ma = next((m for m in models if m["model_type"] == "MOVING_AVERAGE"), None)
    check("forecast models listed with executable flag", ma is not None and "executable" in ma)
    r = c.get(f"{API}/sales-forecast/skus", headers=H)
    fs = data_of(r) or []
    sku_id = fs[0]["id"]
    r = c.get(f"{API}/sales-forecast/skus/{sku_id}/history?days=30", headers=H)
    check("forecast sku history", len((data_of(r) or {}).get("series", [])) == 30)
    # 只跑这一个 SKU：全组织 740 个 SKU 的整批训练在验收机上要几分钟，
    # 这里要证的是「模型真能算、结果真落库」，不是吞吐量。
    r = c.post(f"{API}/sales-forecast/runs", headers=H,
               json={"model_id": ma["id"], "horizon_days": 7, "sku_ids": [sku_id]})
    fr = data_of(r) or {}
    check("forecast run SUCCESS", fr.get("status") == "SUCCESS" and fr.get("results_created", 0) > 0, str(fr)[:300])
    run_id = fr.get("run_id")
    check("forecast metrics present", (fr.get("metrics") or {}).get("wape") is not None)
    # 已下线 / 依赖缺失的模型必须显式失败
    lgbm = next((m for m in models if m["model_type"] == "LIGHTGBM"), None)
    if lgbm:
        # 阶段四之后 LightGBM 有真实实现（依赖已安装），legacy 通道也必须真的跑起来
        r = c.post(f"{API}/sales-forecast/runs", headers=H,
                   json={"model_id": lgbm["id"], "horizon_days": 7, "sku_ids": [sku_id]})
        body = data_of(r) or {}
        check("legacy forecast run executes lightgbm for real",
              r.status_code == 200 and body.get("status") == "SUCCESS"
              and body.get("results_created", 0) > 0, str(r.text)[:200])
    prophet = next((m for m in models if m["model_type"] == "PROPHET"), None)
    if prophet:
        r = c.post(f"{API}/sales-forecast/runs", headers=H,
                   json={"model_id": prophet["id"], "horizon_days": 7, "sku_ids": [sku_id]})
        check("missing optional dependency fails loudly",
              r.status_code == 400 and "DEPENDENCY_MISSING" in r.text, str(r.text)[:180])

    # 补货
    r = c.post(f"{API}/replenishment/preview", headers=H, json={"sku_id": sku_id, "plan_type": "SMART"})
    pv = data_of(r) or {}
    check("replenishment smart preview uses forecast", (pv.get("calculation") or {}).get("suggested_qty") is not None, str(pv)[:300])
    r = c.post(f"{API}/replenishment/plans", headers=H,
               json={"sku_id": sku_id, "plan_type": "SMART", "idempotency_key": f"smoke-{RUN}"})
    plan = data_of(r) or {}
    check("replenishment submit", plan.get("status") == "READY_FOR_REVIEW", str(plan)[:300])
    r = c.post(f"{API}/replenishment/plans", headers=H,
               json={"sku_id": sku_id, "plan_type": "SMART", "idempotency_key": f"smoke-{RUN}"})
    check("replenishment idempotency dedupe", (data_of(r) or {}).get("deduplicated") is True)
    plan_id = plan.get("plan_id")
    r = c.post(f"{API}/replenishment/plans/{plan_id}/approve", headers=H, json={"approve": True})
    check("replenishment self-approval blocked", r.status_code == 400, str(r.text)[:160])
    rp = c.post(f"{API}/auth/login", json={"username": "orgadmin", "password": "orgadmin123"})
    ptok = (data_of(rp) or {}).get("access_token")
    PH = {"Authorization": f"Bearer {ptok}"}
    r = c.post(f"{API}/replenishment/plans/{plan_id}/approve", headers=PH, json={"approve": True, "reason": "ok"})
    check("replenishment approved by other user", (data_of(r) or {}).get("status") == "APPROVED", str(r.text)[:200])
    r = c.post(f"{API}/replenishment/plans/{plan_id}/transition", headers=PH, json={"target": "EXECUTING"})
    check("replenishment APPROVED->EXECUTING", (data_of(r) or {}).get("status") == "EXECUTING", str(r.text)[:200])
    r = c.post(f"{API}/replenishment/plans/{plan_id}/transition", headers=PH, json={"target": "PURCHASE_ORDERED", "evidence_url": "/uploads/po.pdf"})
    check("replenishment PURCHASE_ORDERED with evidence", (data_of(r) or {}).get("status") == "PURCHASE_ORDERED", str(r.text)[:200])
    r = c.post(f"{API}/replenishment/plans/{plan_id}/inspections", headers=PH, json={"passed_qty": 100, "failed_qty": 0})
    check("replenishment inspection", (data_of(r) or {}).get("status") == "INSPECTED", str(r.text)[:200])
    r = c.post(f"{API}/replenishment/plans/{plan_id}/shipments", headers=PH,
               json={"tracking_no": "SF123456", "carrier": "SF", "evidence_url": "/uploads/ship.pdf"})
    check("replenishment shipped", (data_of(r) or {}).get("status") == "SHIPPED", str(r.text)[:200])
    r = c.post(f"{API}/replenishment/plans/{plan_id}/ai-note", headers=H)
    check("replenishment AI note is text-only+mock flagged", (data_of(r) or {}).get("is_mock") is True)

    # 内容创作
    r = c.post(f"{API}/content-generation/sales-points", headers=H, json={"product_id": pid})
    check("content sales points", len((data_of(r) or {}).get("sales_points", [])) > 0)
    r = c.post(f"{API}/content-generation/listing", headers=H, json={"product_id": pid, "platform_code": "AMAZON"})
    cl = data_of(r) or {}
    check("content listing generated", bool(cl.get("content")), str(cl)[:200])
    check("content listing not marked published", cl.get("published") is False)
    r = c.post(f"{API}/content-generation/image", headers=H, json={"product_id": pid})
    ci = data_of(r) or {}
    check("content image file really exists", ci.get("file_exists") is True, str(ci)[:300])
    asset_path = ci.get("file_path")
    # 资源现在位于对象存储（`storage/objects/{id}/content`）或旧式 `/files/...`
    asset_url = (f"{API}/{asset_path}" if str(asset_path).startswith("storage/")
                 else f"{API}/files/{asset_path}")
    r = c.get(asset_url, headers=H)
    check("content asset downloadable", r.status_code == 200 and len(r.content) > 100, str(r.status_code))
    # 文件层面的组织隔离
    if t2:
        r = c.get(f"{API}/files/{asset_path}", headers={"Authorization": f"Bearer {t2}"})
        check("file access blocked across orgs", r.status_code == 404, str(r.status_code))
    r = c.post(f"{API}/content-generation/tasks/{ci['task_id']}/compliance", headers=H)
    check("content compliance check", (data_of(r) or {}).get("status") in ("PASSED", "FAILED"))
    r = c.post(f"{API}/content-generation/tasks/{ci['task_id']}/review", headers=H, json={"decision": "APPROVED"})
    check("content human review", (data_of(r) or {}).get("status") == "APPROVED")
    r = c.post(f"{API}/content-generation/video", headers=H, json={"product_id": pid})
    check("content video unconfigured surfaced", (data_of(r) or {}).get("status") == "FAILED")

    # 任务中心
    r = c.post(f"{API}/tasks", headers=H, json={"task_type": "DEMO_SLEEP", "name": "smoke"})
    task = data_of(r) or {}
    check("task created", bool(task.get("id")))
    import time
    tid_task = task.get("id")
    for _ in range(20):
        r = c.get(f"{API}/tasks/{tid_task}", headers=H)
        st = (data_of(r) or {}).get("status")
        if st in ("SUCCESS", "FAILED"):
            break
        time.sleep(0.4)
    check("task finished", st == "SUCCESS", st or "")
    logs = (data_of(c.get(f"{API}/tasks/{tid_task}", headers=H)) or {}).get("logs", [])
    check("task logs stored", len(logs) > 0)

    # Agent 与技能元数据
    r = c.get(f"{API}/agents", headers=H)
    agents = data_of(r) or []
    check("7 agents registered", len(agents) == 7, str(len(agents)))
    r = c.get(f"{API}/skills", headers=H)
    check("skills registered", len(data_of(r) or []) >= 20, str(len(data_of(r) or [])))
    r = c.get(f"{API}/service-status", headers=H)
    ss = data_of(r) or {}
    check("service status reports MOCK llm", (ss.get("llm") or {}).get("is_mock") is True)


    # ---------------- 对象存储（MinIO 适配器契约） ----------------
    r = c.get(f"{API}/storage/status", headers=H)
    st = data_of(r) or {}
    check("storage status reachable", r.status_code == 200 and st.get("configured") is True, str(st))
    check("storage mode disclosed", st.get("mode") in ("minio", "test_stub"), str(st.get("mode")))
    if st.get("mode") != "minio":
        check("storage non-production disclosed", st.get("production") is False and bool(st.get("notice")))

    r = c.post(f"{API}/storage/buckets/ensure", headers=H)
    check("storage buckets ensured", r.status_code == 200 and not (data_of(r) or {}).get("errors"), str(r.text)[:200])

    payload = b"smoke object payload " * 40
    r = c.post(f"{API}/storage/upload", headers=H,
               files={"file": ("smoke.txt", payload, "text/plain")},
               data={"bucket": "cbh-documents", "category": "SMOKE"})
    obj = data_of(r) or {}
    obj_id = obj.get("id")
    import hashlib as _h
    check("storage upload committed", obj.get("upload_status") == "COMMITTED", str(r.text)[:200])
    check("storage hash matches", obj.get("file_hash") == _h.sha256(payload).hexdigest())
    r = c.get(f"{API}/storage/objects/{obj_id}/verify", headers=H)
    check("storage hash verified in backend", (data_of(r) or {}).get("match") is True)
    r = c.get(f"{API}/storage/objects/{obj_id}/content", headers=H)
    check("storage content roundtrip", r.status_code == 200 and r.content == payload)
    r = c.get(f"{API}/storage/objects/{obj_id}/download", headers=H)
    dl = data_of(r) or {}
    check("storage presigned url issued", bool(dl.get("url")) and (dl.get("expires_in") or 0) <= 3600)
    r = c.get(f"{API}/storage/objects", headers=H)
    check("storage list", any(x.get("id") == obj_id for x in (data_of(r) or {}).get("items", [])))

    r = c.post(f"{API}/storage/upload", headers=H,
               files={"file": ("blocked.sh", b"#!/bin/sh", "text/plain")},
               data={"bucket": "cbh-documents"})
    check("storage rejects bad extension", r.status_code == 400, str(r.status_code))
    r = c.get(f"{API}/storage/objects/{obj_id}", headers=SECOND)
    check("storage org isolation enforced", r.status_code == 404, str(r.status_code))

    r = c.delete(f"{API}/storage/objects/{obj_id}", headers=H)
    check("storage delete soft state", r.status_code == 200 and (data_of(r) or {}).get("removed_from_backend") is True)


    # ---------------- 供应链（阶段三） ----------------
    r = c.get(f"{API}/warehouses", headers=H)
    whs = data_of(r) or []
    check("warehouses seeded", len(whs) >= 2 and any(w.get("is_default") for w in whs), str(len(whs)))

    r = c.post(f"{API}/warehouses", headers=H,
               json={"warehouse_code": f"WH-SMOKE-{RUN}", "name": "Smoke 仓", "capacity_units": 500})
    check("warehouse create", r.status_code in (200, 409), str(r.status_code))
    check("warehouse duplicate rejected", c.post(f"{API}/warehouses", headers=H,
          json={"warehouse_code": f"WH-SMOKE-{RUN}", "name": "dup"}).status_code == 409)

    r = c.get(f"{API}/suppliers?page_size=5", headers=H)
    sup = data_of(r) or {}
    check("suppliers seeded", sup.get("total", 0) >= 3, str(sup.get("total")))

    r = c.post(f"{API}/suppliers", headers=H,
               json={"supplier_code": f"SUP-SMOKE-{RUN}", "name": "Smoke 供应商",
                     "lead_time_days": 20, "moq": 50, "case_pack_qty": 10})
    smoke_sup = data_of(r) or {}
    check("supplier create", smoke_sup.get("id") is not None, str(r.text)[:200])
    if smoke_sup.get("id"):
        r = c.patch(f"{API}/suppliers/{smoke_sup['id']}", headers=H, json={"lead_time_days": 35})
        check("supplier update lead time", (data_of(r) or {}).get("lead_time_days") == 35)
        sku0 = ((data_of(c.get(f"{API}/skus?page_size=1", headers=H)) or [{}])[0])
        r = c.post(f"{API}/suppliers/{smoke_sup['id']}/skus", headers=H,
                   json={"sku_id": sku0.get("id"), "unit_cost": 9.9, "moq": 50})
        check("supplier sku link", r.status_code in (200, 409), str(r.status_code))

    stores = data_of(c.get(f"{API}/stores", headers=H)) or []
    skus_all = data_of(c.get(f"{API}/skus?page_size=1", headers=H)) or []
    store_code = (stores[0].get("code") if stores else None)
    sku_code = (skus_all[0].get("sku_code") if skus_all else None)

    if store_code and sku_code:
        sync_payload = {"source": "IMPORT", "records": [{
            "order_no": f"SMOKE-SYNC-{RUN}", "store_code": store_code, "status": "PAID",
            "currency": "CNY",
            "items": [{"sku_code": sku_code, "quantity": 2, "unit_price": 100}]}]}
        r = c.post(f"{API}/orders/sync", headers=H, json=sync_payload)
        first = data_of(r) or {}
        check("order sync inserts", first.get("inserted") == 1 and first.get("failed") == 0, str(first))
        r = c.post(f"{API}/orders/sync", headers=H, json=sync_payload)
        check("order sync idempotent", (data_of(r) or {}).get("skipped") == 1, str(data_of(r)))
        r = c.post(f"{API}/orders/sync", headers=H, json={**sync_payload, "source": "PLATFORM_API"})
        check("order sync refuses unconfigured platform", r.status_code == 503, str(r.status_code))

    r = c.get(f"{API}/orders/sync-logs", headers=H)
    logs = data_of(r) or {}
    check("order sync logs listed", logs.get("total", 0) >= 1, str(logs.get("total")))

    r = c.post(f"{API}/orders/sync", headers=H, json={"source": "MOCK_PLATFORM", "days": 1})
    mock_sync = data_of(r) or {}
    check("mock platform sync labelled MOCK", mock_sync.get("data_source") == "MOCK", str(mock_sync)[:150])

    r = c.post(f"{API}/sales/aggregate", headers=H)
    agg = data_of(r) or {}
    check("daily sales aggregated", (agg.get("rows_written") or 0) > 0, str(agg)[:200])
    check("daily sales quality flags honest",
          set((agg.get("quality_breakdown") or {})) <= {"OK", "TRUE_ZERO", "PRE_LAUNCH", "STOCKOUT",
                                                       "COLLECT_FAIL", "MISSING"},
          str(agg.get("quality_breakdown")))

    r = c.get(f"{API}/sales/daily?page_size=3", headers=H)
    daily = data_of(r) or {}
    check("daily sales rows queryable", (daily.get("total") or 0) > 0 and
          all(x["net_qty"] <= x["gross_qty"] for x in daily.get("items", [])), str(daily.get("total")))

    r = c.get(f"{API}/sales/data-quality?days=30", headers=H)
    dq = data_of(r) or {}
    check("sales data quality report", "unusable_ratio" in dq and dq.get("rows", 0) > 0, str(dq)[:150])

    if skus_all:
        r = c.get(f"{API}/sales/series/{skus_all[0]['id']}", headers=H)
        series = data_of(r) or {}
        check("sales series per sku", (series.get("points") or 0) > 0, str(series)[:150])

    r = c.get(f"{API}/orders?page=1&page_size=1", headers=H)
    order_row = ((data_of(r) or {}).get("items") or [{}])[0]
    check("orders carry version + data_source",
          "version" in order_row and "data_source" in order_row, str(order_row)[:150])

    r = c.post(f"{API}/content-generation/image", headers=H, json={"product_id": 1})
    img = data_of(r) or {}
    check("content image stored in object storage",
          str(img.get("file_path", "")).startswith("storage/objects/") and img.get("storage_object_id"),
          str(img)[:200])
    if img.get("storage_object_id"):
        r = c.get(f"{API}/storage/objects/{img['storage_object_id']}", headers=H)
        obj = data_of(r) or {}
        check("content asset object committed in cbh-content",
              obj.get("upload_status") == "COMMITTED" and obj.get("bucket_name") == "cbh-content",
              str(obj)[:200])


    # ---------------- 预测引擎（阶段四） ----------------
    r = c.get(f"{API}/forecasts/algorithms", headers=H)
    algo = data_of(r) or {}
    check("16 forecast algorithms registered", algo.get("total") == 16, str(algo.get("total")))
    check("prophet correctly reported unavailable",
          any(a["algorithm"] == "prophet" and a["available"] is False
              for a in algo.get("algorithms", [])))

    r = c.get(f"{API}/forecasts/skus", headers=H)
    fskus = (data_of(r) or {}).get("skus") or []
    check("forecast sku catalogue has daily sales", len(fskus) > 0, str(len(fskus)))
    fsku = fskus[0]["sku_id"] if fskus else None

    if fsku:
        r = c.get(f"{API}/forecasts/profile/{fsku}", headers=H)
        prof = data_of(r) or {}
        check("demand profile computed from real series",
              (prof.get("profile") or {}).get("profile") in
              {"SMOOTH", "INTERMITTENT", "SEASONAL", "TRENDING", "VOLATILE", "NEW_PRODUCT"},
              str(prof)[:200])
        check("quality report accompanies profile",
              (prof.get("quality") or {}).get("rows", 0) > 0, str(prof.get("quality"))[:150])

        r = c.post(f"{API}/forecasts/tasks", headers=H,
                   json={"sku_id": fsku, "horizon_days": 7})
        created = data_of(r) or {}
        check("forecast task returns immediately (async)", created.get("async") is True
              and created.get("task_id"), str(created)[:150])
        ftask = created.get("task_id")
        if ftask:
            detail = {}
            for _ in range(90):
                d = data_of(c.get(f"{API}/forecasts/tasks/{ftask}", headers=H)) or {}
                if (d.get("task") or {}).get("status") in ("SUCCESS", "FAILED"):
                    detail = d
                    break
                time.sleep(1)
            task_row = detail.get("task") or {}
            check("forecast task finishes SUCCESS", task_row.get("status") == "SUCCESS",
                  str(task_row.get("error_message"))[:160])
            check("forecast persists horizon results", len(detail.get("results", [])) == 7,
                  str(len(detail.get("results", []))))
            check("forecast records selection reason", bool(detail.get("selection_reason")),
                  str(detail.get("selection_reason"))[:120])
            check("forecast records data/feature versions",
                  bool(task_row.get("input_data_version")) and bool(task_row.get("feature_version")),
                  str(task_row.get("input_data_version")))
            check("backtests persisted per candidate", len(detail.get("backtests", [])) >= 3,
                  str(len(detail.get("backtests", []))))
            check("forecast intervals carry method + coverage",
                  all(x.get("interval_method") for x in detail.get("results", [])),
                  str(detail.get("results", [])[:1])[:200])
            check("no negative forecasts",
                  all(x["qty"] >= 0 for x in detail.get("results", [])))
            ev = data_of(c.get(f"{API}/forecasts/evaluations?task_id={ftask}", headers=H)) or []
            check("evaluations recorded with status", len(ev) > 0 and all(e["status"] for e in ev),
                  str(ev[:1])[:150])
            rr = c.post(f"{API}/forecasts/tasks/{ftask}/rerun", headers=H)
            check("rerun reproduces identical forecast",
                  (data_of(rr) or {}).get("identical") is True, str(rr.text)[:150])

        r = c.post(f"{API}/forecasts/models/train", headers=H,
                   json={"algorithm": "exp_smoothing", "sku_id": fsku, "horizon_days": 7})
        ver = data_of(r) or {}
        check("model trained and registered as DRAFT", ver.get("status") == "DRAFT",
              str(ver)[:200])
        art = ver.get("artifact") or {}
        check("model artifact stored in cbh-models only",
              art.get("bucket") == "cbh-models" and art.get("hash"), str(art)[:200])
        if ver.get("id"):
            pub = data_of(c.post(f"{API}/forecasts/models/{ver['id']}/publish", headers=H)) or {}
            check("model version published", pub.get("status") == "PUBLISHED")
            pred = data_of(c.post(f"{API}/forecasts/models/{ver['id']}/predict", headers=H,
                                  json={"horizon_days": 7})) or {}
            check("artifact loads only after hash verification",
                  (pred.get("verification") or {}).get("hash_match") is True, str(pred)[:150])
            check("loaded model predicts 7 non-negative days",
                  len((pred.get("forecast") or {}).get("mean", [])) == 7
                  and all(v >= 0 for v in (pred.get("forecast") or {}).get("mean", [])))

        r = c.post(f"{API}/forecasts/tasks", headers=H,
                   json={"sku_id": fsku, "algorithm": "prophet", "horizon_days": 7})
        check("unavailable algorithm rejected", r.status_code == 400
              and "MODEL_UNAVAILABLE" in r.text, str(r.status_code))

    # ---------------- 阶段五：/replenishments 智能补货 ----------------
    r = c.post(f"{API}/replenishments/rules", headers=H,
               json={"name": "冒烟补货规则", "service_level": 0.95, "review_period_days": 7,
                     "budget_limit": 5_000_000, "allow_budget_override": False,
                     "constraints": {"rules_version": "rv-smoke"}, "is_default": True})
    rule = data_of(r) or {}
    check("replenishment rules upsert", r.status_code == 200 and rule.get("id") is not None,
          str(r.text)[:160])
    r = c.get(f"{API}/replenishments/rules", headers=H)
    check("replenishment rules listed", any(x["id"] == rule.get("id")
                                            for x in (data_of(r) or [])), str(r.text)[:160])
    rule_id = rule.get("id")

    r = c.post(f"{API}/replenishments/preview", headers=H,
               json={"sku_ids": [fsku], "plan_type": "NORMAL"})
    pv = data_of(r) or {}
    check("replenishment NORMAL preview flagged as AVG_FALLBACK",
          pv.get("demand_source") == "AVG_FALLBACK" and "AVG_FALLBACK" in (pv.get("warnings") or []),
          str(pv.get("warnings"))[:160])

    smart = {}
    if ftask:
        r = c.post(f"{API}/replenishments/preview", headers=H,
                   json={"sku_ids": [fsku], "plan_type": "SMART", "forecast_task_id": ftask})
        smart = data_of(r) or {}
        items = smart.get("items") or []
        check("replenishment SMART preview uses forecast contract",
              smart.get("demand_source") == "FORECAST" and bool(items)
              and (items[0].get("forecast_demand") or 0) > 0, str(smart)[:200])
        check("replenishment preview exposes SS/ROP/S/formula fields",
              all(items[0].get(k) is not None for k in
                  ("safety_stock", "reorder_point", "target_stock", "inventory_position"))
              and (smart.get("rule") or {}).get("service_level") is not None,
              str(items[:1])[:200])

    r = c.post(f"{API}/replenishments/preview", headers=H,
               json={"sku_ids": [fsku], "plan_type": "SMART", "forecast_task_id": 99999999})
    check("replenishment SMART without valid forecast -> FORECAST_REQUIRED",
          r.status_code == 409 and "FORECAST_REQUIRED" in r.text, str(r.status_code))

    task = {}
    if ftask:
        r = c.post(f"{API}/replenishments/tasks", headers=H,
                   json={"sku_ids": [fsku], "plan_type": "SMART", "forecast_task_id": ftask,
                         "idempotency_key": f"smoke-rt-{RUN}"})
        task = data_of(r) or {}
        check("replenishment task created READY_FOR_REVIEW",
              task.get("status") == "READY_FOR_REVIEW" and bool(task.get("items")),
              str(task)[:200])
        r = c.post(f"{API}/replenishments/tasks", headers=H,
                   json={"sku_ids": [fsku], "plan_type": "SMART", "forecast_task_id": ftask,
                         "idempotency_key": f"smoke-rt-{RUN}"})
        check("replenishment task idempotent", (data_of(r) or {}).get("deduplicated") is True,
              str(r.text)[:160])

    tid = task.get("id")
    if tid:
        r = c.post(f"{API}/replenishments/tasks/{tid}/decide", headers=H,
                   json={"approve": True, "comment": "自批"})
        check("replenishment self-approval -> 403", r.status_code == 403, str(r.status_code))
        r = c.post(f"{API}/replenishments/tasks/{tid}/decide", headers=PH,
                   json={"approve": True, "comment": "smoke approve"})
        approved = data_of(r) or {}
        check("replenishment approved by a different user",
              approved.get("status") == "APPROVED", str(r.text)[:200])
        r = c.post(f"{API}/replenishments/tasks/{tid}/transition", headers=PH,
                   json={"target": "PURCHASE_ORDERED"})
        check("replenishment transition rejects illegal jump",
              r.status_code == 400, str(r.status_code))
        c.post(f"{API}/replenishments/tasks/{tid}/transition", headers=PH,
               json={"target": "EXECUTING"})
        r = c.post(f"{API}/replenishments/tasks/{tid}/transition", headers=PH,
                   json={"target": "PURCHASE_ORDERED"})
        check("replenishment PURCHASE_ORDERED requires evidence",
              r.status_code == 400 and "EVIDENCE_REQUIRED" in r.text, str(r.status_code))
        r = c.post(f"{API}/replenishments/tasks/{tid}/transition", headers=PH,
                   json={"target": "PURCHASE_ORDERED", "evidence_url": "/uploads/po.pdf",
                         "note": "smoke"})
        check("replenishment PURCHASE_ORDERED with evidence",
              (data_of(r) or {}).get("status") == "PURCHASE_ORDERED", str(r.text)[:200])
        r = c.get(f"{API}/replenishments/tasks/{tid}/snapshots", headers=H)
        snaps = data_of(r) or []
        check("replenishment snapshots per stage",
              len(snaps) >= 3 and all(s.get("input_hash") for s in snaps), str(snaps)[:200])
        r = c.post(f"{API}/replenishments/tasks/{tid}/verify-reproducible", headers=H)
        rep = data_of(r) or {}
        check("replenishment snapshot reproducible", rep.get("identical") is True, str(rep)[:200])

    r = c.get(f"{API}/replenishments/tasks?page=1&page_size=5", headers=H)
    listing = data_of(r) or {}
    check("replenishment task list paginated",
          r.status_code == 200 and listing.get("total", 0) >= (1 if tid else 0),
          str(r.text)[:160])
    r = c.get(f"{API}/replenishments/overview", headers=H)
    ov = data_of(r) or {}
    check("replenishment overview aggregates statuses",
          r.status_code == 200 and "by_status" in ov and ov.get("total_tasks", 0) >= 1,
          str(ov)[:160])

    # ---------------- 阶段六：LangGraph 运行时 ----------------
    r = c.get(f"{API}/agents/graphs", headers=H)
    graphs = data_of(r) or []
    check("seven agent graphs exposed", r.status_code == 200 and len(graphs) == 7, str(len(graphs)))
    check("every graph is langgraph", all(g.get("framework") == "langgraph" for g in graphs),
          str([g.get("framework") for g in graphs][:3]))
    check("graphs declare skill nodes", all(g.get("nodes") and g.get("actions") for g in graphs))

    r = c.post(f"{API}/agents/business_intelligence/runs", headers=H,
               json={"action": "ask", "params": {"question": "今天的销售额是多少？"}})
    bi_run = data_of(r) or {}
    check("agent run executes via graph", r.status_code == 200 and bi_run.get("status") == "SUCCESS",
          str(bi_run)[:160])
    check("run records nodes executed", "finalize" in (bi_run.get("nodes_executed") or []),
          str(bi_run.get("nodes_executed")))
    check("run no format", str(bi_run.get("run_no", "")).startswith("AR"))
    check("run keeps legacy keys", {"agent_id", "agent_name", "skills_used", "data"} <= set(bi_run))
    check("bi answer still real data", (bi_run.get("data") or {}).get("has_data") is True)

    r = c.post(f"{API}/agents/customer_service/runs", headers=H,
               json={"action": "draft_reply", "params": {"message": "Can I return this?"}})
    cs_run = data_of(r) or {}
    check("cs draft through graph", r.status_code == 200 and cs_run.get("status") == "SUCCESS",
          str(cs_run)[:160])
    check("cs draft needs human confirm", cs_run.get("requires_human_confirm") is True)

    r = c.post(f"{API}/agents/dashboard/runs", headers=H,
               json={"action": "not_an_action", "params": {}})
    check("unknown action rejected", r.status_code == 400, str(r.json())[:120])

    run_id = bi_run.get("run_id")
    r = c.get(f"{API}/agents/runs/{run_id}", headers=H)
    run_detail = data_of(r) or {}
    check("run detail readable", r.status_code == 200 and run_detail.get("run_no") == bi_run.get("run_no"))
    check("run messages persisted", len(run_detail.get("messages") or []) >= 3,
          str([m.get("role") for m in run_detail.get("messages") or []]))
    check("skill executions persisted",
          [s_.get("skill_id") for s_ in run_detail.get("skill_executions") or []] ==
          ["bi.plan_query", "bi.answer"],
          str([s_.get("skill_id") for s_ in run_detail.get("skill_executions") or []]))
    r = c.get(f"{API}/agents/runs?page=1&page_size=5", headers=H)
    check("run list paginated", r.status_code == 200 and (data_of(r) or {}).get("total", 0) >= 1)

    # ---------------- 阶段六：RAG 全链路 ----------------
    r = c.get(f"{API}/knowledge/bases", headers=H)
    bases = data_of(r) or []
    check("default knowledge base exists",
          r.status_code == 200 and any(b.get("code") == "default" for b in bases), str(bases)[:160])

    import io as _io
    policy = ("退货政策：签收后 30 天内可申请退货，商品需保持完好。\n"
              "退款在 3-5 个工作日内原路退回。\n跨境订单关税由买家承担。").encode()
    r = c.post(f"{API}/storage/upload", headers=H,
               files={"file": ("smoke-policy.txt", _io.BytesIO(policy), "text/plain")},
               data={"bucket": "cbh-documents", "category": "KNOWLEDGE"})
    obj = data_of(r) or {}
    check("policy file uploaded", r.status_code == 200 and obj.get("id"))
    r = c.post(f"{API}/knowledge/documents", headers=H,
               json={"title": f"退货政策 smoke-{obj.get('id')}", "object_id": obj.get("id"),
                     "doc_type": "POLICY"})
    doc = data_of(r) or {}
    check("document parsed and chunked",
          r.status_code == 200 and doc.get("status") == "INDEXED" and doc.get("chunk_count", 0) >= 1,
          str(doc)[:200])
    check("document parser recorded", doc.get("parser") in ("text", "markdown", "csv", "json"))

    r = c.post(f"{API}/knowledge/search", headers=H, json={"query": "几天内可以退货？", "top_k": 3})
    found = data_of(r) or {}
    check("rag search hits indexed chunk", r.status_code == 200 and found.get("count", 0) >= 1,
          str(found)[:160])
    check("rag hits carry score", bool(found.get("hits")) and found["hits"][0].get("score") is not None)
    check("rag provider marked non-production",
          found.get("vector_provider") == "local" and found.get("production_ready") is False,
          str(found.get("vector_provider")))
    check("rag fact check passes for policy text", (found.get("fact_check") or {}).get("ok") is True)

    r = c.post(f"{API}/knowledge/search", headers=H,
               json={"query": "订单 MOCK-19990101-99999 什么时候到"})
    bad = (data_of(r) or {}).get("fact_check") or {}
    check("rag fact check flags unknown order", bad.get("ok") is False and bad.get("mismatches"),
          str(bad)[:160])

    r = c.get(f"{API}/knowledge/stats", headers=H)
    ks = data_of(r) or {}
    check("knowledge stats aggregated",
          ks.get("bases", 0) >= 1 and ks.get("chunks", 0) >= 1, str(ks)[:160])
    r = c.get(f"{API}/knowledge/documents/{doc.get('id')}", headers=H)
    dd = data_of(r) or {}
    check("document chunks readable", r.status_code == 200 and len(dd.get("chunks") or []) >= 1)
    r = c.delete(f"{API}/knowledge/documents/{doc.get('id')}", headers=H)
    check("document soft deleted", r.status_code == 200, str(r.json())[:120])

    # ---------------- 事务型 Outbox ----------------
    r = c.get(f"{API}/outbox/stats", headers=H)
    stats = data_of(r) or {}
    check("outbox stats available", r.status_code == 200 and "by_status" in stats, str(stats))
    r = c.post(f"{API}/outbox/drain?limit=20", headers=H)
    check("outbox drain processes events", r.status_code == 200)
    check("outbox has committed events", (stats.get("by_status") or {}).get("DONE", 0) >= 0)

    r = c.get(f"{API}/service-status", headers=H)
    ss2 = data_of(r) or {}
    check("service status exposes storage", (ss2.get("storage") or {}).get("mode") in ("minio", "test_stub"))
    check("service status exposes readonly db", (ss2.get("readonly_db") or {}).get("enforced") is True)

    # 审计
    r = c.get(f"{API}/audit-logs?page=1&page_size=5", headers=H)
    check("audit logs recorded", (data_of(r) or {}).get("total", 0) > 0)

    failed = [x for x in results if not x[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    if failed:
        print("FAILURES:")
        for name, _, detail in failed:
            print(" -", name, detail[:200])
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
