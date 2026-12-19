"""阶段六集成测试：LangGraph 运行时 + RAG 全链路 + 运行记录可查。"""
import io

import pytest


# ------------------------------------------------------------------ 图定义
def test_all_seven_agents_expose_langgraph(client, admin_headers):
    r = client.get("/api/v1/agents/graphs", headers=admin_headers)
    assert r.status_code == 200
    graphs = r.json()["data"]
    assert len(graphs) == 7
    for g in graphs:
        assert g["framework"] == "langgraph" and g["graph_version"] == "lg1"
        assert g["nodes"] and g["edges"] and g["actions"]
        for action in g["actions"]:
            assert action["steps"], f"{g['agent_id']}/{action['action']} 没有 skill 节点"


def test_every_plan_skill_is_registered():
    from app.agents.graph.plans import PLANS
    from app.skills.registry import get_skill
    missing = []
    for agent_id, actions in PLANS.items():
        for action, steps in actions.items():
            for step in steps:
                if get_skill(step["skill"]) is None:
                    missing.append(f"{agent_id}/{action}:{step['skill']}")
    assert missing == []


def test_agent_skill_ids_cover_plans():
    from app.agents.graph.plans import PLANS
    from app.agents.registry import get_agent
    for agent_id, actions in PLANS.items():
        agent = get_agent(agent_id)
        used = {step["skill"] for steps in actions.values() for step in steps}
        assert used.issubset(set(agent.skill_ids)), f"{agent_id} 缺少 {used - set(agent.skill_ids)}"


# ------------------------------------------------------------------ 运行时
def test_bi_run_goes_through_graph_and_persists(client, admin_headers):
    r = client.post("/api/v1/agents/business_intelligence/runs", headers=admin_headers,
                    json={"action": "ask", "params": {"question": "今天的销售额是多少？"}})
    assert r.status_code == 200
    d = r.json()["data"]
    assert d["status"] == "SUCCESS" and d["success"] is True
    assert d["run_no"].startswith("AR")
    # guard → plan → route → skill… → finalize（执行链）
    assert d["nodes_executed"][0] == "guard" and "plan" in d["nodes_executed"]
    assert d["nodes_executed"][-1] == "finalize"
    assert any(n.startswith("step_0_") for n in d["nodes_executed"])
    assert d["data"]["answer"] and d["data"]["rows"]
    assert [s["status"] for s in d["steps"]] == ["SUCCESS", "SUCCESS"]

    detail = client.get(f"/api/v1/agents/runs/{d['run_id']}", headers=admin_headers)
    assert detail.status_code == 200
    body = detail.json()["data"]
    assert body["run_no"] == d["run_no"]
    assert {m["role"] for m in body["messages"]} >= {"user", "system", "tool", "assistant"}
    assert [s["skill_id"] for s in body["skill_executions"]] == ["bi.plan_query", "bi.answer"]
    assert all(s["params"] is not None for s in body["skill_executions"])


def test_run_list_filterable(client, admin_headers):
    client.post("/api/v1/agents/dashboard/runs", headers=admin_headers,
                json={"action": "plan_layout", "params": {"description": "订单量、销售额"}})
    r = client.get("/api/v1/agents/runs?agent_id=dashboard&status=SUCCESS", headers=admin_headers)
    assert r.status_code == 200
    items = r.json()["data"]["items"]
    assert items and all(i["agent_id"] == "dashboard" and i["status"] == "SUCCESS" for i in items)
    r2 = client.get("/api/v1/agents/dashboard/runs", headers=admin_headers)
    assert r2.status_code == 200 and r2.json()["data"]["total"] >= 1


def test_unsupported_action_is_rejected(client, admin_headers):
    r = client.post("/api/v1/agents/dashboard/runs", headers=admin_headers,
                    json={"action": "drop_table", "params": {}})
    assert r.status_code == 400
    assert "UNSUPPORTED_ACTION" in r.json()["message"]
    # 失败也要留痕
    runs = client.get("/api/v1/agents/runs?agent_id=dashboard&status=FAILED",
                      headers=admin_headers).json()["data"]["items"]
    assert runs and runs[0]["error_code"] == "UNSUPPORTED_ACTION"


def test_missing_required_param_is_400(client, admin_headers):
    r = client.post("/api/v1/agents/sales_forecast/runs", headers=admin_headers,
                    json={"action": "sku_history", "params": {}})
    assert r.status_code == 400


def test_customer_service_draft_requires_human_confirm(client, admin_headers):
    r = client.post("/api/v1/agents/customer_service/runs", headers=admin_headers,
                    json={"action": "draft_reply",
                          "params": {"message": "Where is my order? 我买的东西还没到"}})
    assert r.status_code == 200
    d = r.json()["data"]
    assert d["status"] == "SUCCESS"
    assert d["requires_human_confirm"] is True
    assert d["skills_used"] == ["knowledge.search", "cs.order_verify", "cs.reply_draft"]
    assert d["data"]["draft"]["content"]
    # 草稿状态必须是待人工确认，绝不自动发送
    assert d["data"]["draft"]["status"] in ("PENDING_CONFIRM", "DRAFT", "PENDING")


def test_content_generation_run_records_approval(client, admin_headers):
    # 文案生成类动作必须人工确认；纯只读的卖点提炼不需要
    r = client.post("/api/v1/agents/content_generation/runs", headers=admin_headers,
                    json={"action": "listing", "params": {"product_id": 1, "platform_code": "AMAZON"}})
    assert r.status_code == 200
    assert r.json()["data"]["requires_human_confirm"] is True
    ok = client.post("/api/v1/agents/content_generation/runs", headers=admin_headers,
                     json={"action": "sales_points", "params": {"product_id": 1}})
    assert ok.status_code == 200
    assert ok.json()["data"]["requires_human_confirm"] is False


def test_replenishment_preview_v2_via_graph(client, admin_headers):
    r = client.post("/api/v1/agents/replenishment/runs", headers=admin_headers,
                    json={"action": "preview_v2", "params": {"sku_ids": [1, 2], "plan_type": "NORMAL"}})
    assert r.status_code == 200
    d = r.json()["data"]
    assert d["status"] == "SUCCESS" and d["requires_human_confirm"] is True
    assert d["skills_used"] == ["replenishment.calculate_v2"]


def test_run_permission_denied_for_viewer(client):
    token = client.post("/api/v1/auth/login",
                        json={"username": "viewer", "password": "viewer123"}).json()["data"]["access_token"]
    viewer_headers = {"Authorization": f"Bearer {token}"}
    r = client.post("/api/v1/agents/content_generation/runs", headers=viewer_headers,
                    json={"action": "listing", "params": {"product_id": 1}})
    assert r.status_code == 403
    assert "PERMISSION" in r.json()["message"]


# --------------------------------------------------------------------- RAG
def _upload(client, headers, name="policy-30d.txt", text=None):
    body = (text or "退货政策：签收后 30 天内可申请退货，需保持商品完好。\n"
            "关税由买家承担。退款时效 3-5 个工作日。").encode()
    r = client.post("/api/v1/storage/upload", headers=headers,
                    files={"file": (name, io.BytesIO(body), "text/plain")},
                    data={"bucket": "cbh-documents", "category": "KNOWLEDGE"})
    assert r.status_code == 200
    return r.json()["data"]["id"]


def test_knowledge_base_default_and_crud(client, admin_headers):
    r = client.get("/api/v1/knowledge/bases", headers=admin_headers)
    assert r.status_code == 200
    bases = r.json()["data"]
    assert bases and bases[0]["code"] == "default" and bases[0]["collection"].startswith("kb_")
    created = client.post("/api/v1/knowledge/bases", headers=admin_headers,
                          json={"name": "售后 FAQ", "code": "faq", "chunk_size": 400,
                                "chunk_overlap": 40})
    assert created.status_code == 200
    assert created.json()["data"]["code"] == "faq"


def test_rag_full_chain_upload_chunk_index_search_verify(client, admin_headers):
    obj_id = _upload(client, admin_headers)
    ing = client.post("/api/v1/knowledge/documents", headers=admin_headers,
                      json={"title": "退货政策 RAG 全链路", "object_id": obj_id, "doc_type": "POLICY"})
    assert ing.status_code == 200
    doc = ing.json()["data"]
    assert doc["status"] == "INDEXED" and doc["chunk_count"] >= 1
    assert doc["parser"] == "text" and doc["text_length"] > 0

    detail = client.get(f"/api/v1/knowledge/documents/{doc['id']}", headers=admin_headers).json()["data"]
    assert len(detail["chunks"]) == doc["chunk_count"]
    assert detail["chunks"][0]["char_end"] > detail["chunks"][0]["char_start"]

    hit = client.post("/api/v1/knowledge/search", headers=admin_headers,
                      json={"query": "几天内可以退货？", "top_k": 3})
    assert hit.status_code == 200
    body = hit.json()["data"]
    assert body["count"] >= 1
    assert "30" in (body["hits"][0]["text"] or "")
    assert body["vector_provider"] == "local" and body["production_ready"] is False
    assert body["fact_check"]["ok"] is True


def test_fact_check_flags_unknown_order(client, admin_headers):
    body = client.post("/api/v1/knowledge/search", headers=admin_headers,
                       json={"query": "订单 MOCK-19990101-99999 什么时候发货"}).json()["data"]
    fc = body["fact_check"]
    assert fc["ok"] is False
    assert "MOCK-19990101-99999" in fc["mismatches"]
    assert fc["source"] == "POSTGRES_BUSINESS_FACTS"


def test_fact_check_accepts_real_order(client, admin_headers):
    order_no = client.get("/api/v1/orders?page=1&page_size=1",
                          headers=admin_headers).json()["data"]["items"][0]["order_no"]
    body = client.post("/api/v1/knowledge/search", headers=admin_headers,
                       json={"query": f"订单 {order_no} 的状态"}).json()["data"]
    assert body["fact_check"]["orders"][0]["found"] is True


def test_document_ingest_is_idempotent(client, admin_headers):
    text = "会员积分规则：每消费 1 元累计 1 分，积分可在下次下单抵扣。"
    first = client.post("/api/v1/customer-service/knowledge", headers=admin_headers,
                        json={"title": "积分规则", "content": text}).json()["data"]
    assert first["rag"]["status"] == "INDEXED"
    second = client.post("/api/v1/customer-service/knowledge", headers=admin_headers,
                         json={"title": "积分规则", "content": text}).json()["data"]
    assert second["rag"]["deduplicated"] is True
    assert second["rag"]["document_id"] == first["rag"]["document_id"]


def test_unsupported_document_type_fails_without_chunks(client, admin_headers):
    body = ("PK\x03\x04 not really a docx").encode()
    r = client.post("/api/v1/storage/upload", headers=admin_headers,
                    files={"file": ("x.docx", io.BytesIO(body),
                                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
                    data={"bucket": "cbh-documents", "category": "KNOWLEDGE"})
    obj = r.json()["data"]["id"]
    res = client.post("/api/v1/knowledge/documents", headers=admin_headers,
                      json={"title": "坏文件", "object_id": obj})
    assert res.status_code == 422
    docs = client.get("/api/v1/knowledge/documents?status=FAILED", headers=admin_headers).json()["data"]
    assert docs and docs[0]["chunk_count"] == 0


def test_delete_document_deactivates_chunks(client, admin_headers):
    obj = _upload(client, admin_headers, name="warranty.txt", text="保修：电子产品保修 12 个月。")
    doc = client.post("/api/v1/knowledge/documents", headers=admin_headers,
                      json={"title": "保修政策", "object_id": obj}).json()["data"]
    before = client.post("/api/v1/knowledge/search", headers=admin_headers,
                         json={"query": "保修多久"}).json()["data"]["count"]
    assert client.delete(f"/api/v1/knowledge/documents/{doc['id']}",
                         headers=admin_headers).status_code == 200
    after = client.post("/api/v1/knowledge/search", headers=admin_headers,
                        json={"query": "保修多久"}).json()["data"]
    assert after["count"] < before
    assert doc["id"] not in {h["document_id"] for h in after["hits"]}


def test_knowledge_stats(client, admin_headers):
    s = client.get("/api/v1/knowledge/stats", headers=admin_headers).json()["data"]
    assert s["bases"] >= 1 and s["chunks"] >= 1
    assert s["vector_provider"] == "local" and s["production_ready"] is False


# ------------------------------------------------------------- 向后兼容（M1–M4/M7）
def test_legacy_cs_endpoints_still_work(client, admin_headers):
    r = client.post("/api/v1/customer-service/messages", headers=admin_headers,
                    json={"content": "Can I return this item?", "buyer_id": "compat-buyer"})
    assert r.status_code == 200
    d = r.json()["data"]
    assert d["conversation_id"] and d["draft"]["message_id"]


def test_run_response_keeps_legacy_keys(client, admin_headers):
    """向后兼容：run 返回仍带 agent_id/agent_name/skills_used/data 四个老字段。"""
    d = client.post("/api/v1/agents/business_intelligence/runs", headers=admin_headers,
                    json={"action": "ask", "params": {"question": "今天有多少订单？"}}).json()["data"]
    assert {"agent_id", "agent_name", "skills_used", "data"} <= set(d)
    assert d["skills_used"] == [s["skill"] for s in d["steps"]]


# ------------------------------------------------------------ 解析与切片（单元）
def test_chunk_text_windows_and_overlap():
    from app.services.document_parsing import chunk_text
    text = "第一段：退货政策说明。" * 60  # ~600 字符，句界充足
    chunks = chunk_text(text, chunk_size=200, overlap=40)
    assert len(chunks) >= 3
    for i, c in enumerate(chunks):
        assert c["char_end"] > c["char_start"]
        assert c["content"].strip()
        assert len(c["content"]) <= 200 + 40        # 允许在句界上做少量回退
        if i:
            assert c["char_start"] < chunks[i - 1]["char_end"]   # 重叠部分生效


def test_chunk_text_clamps_bad_params():
    """overlap 超过 size/2 时被收敛，size 小于 120 时抬到 120 —— 绝不产生失控切片。"""
    from app.services.document_parsing import chunk_text
    chunks = chunk_text("退货政策。" * 80, chunk_size=60, overlap=999)
    assert chunks and all(len(c["content"]) <= 120 + 80 for c in chunks)
    assert chunks[0]["char_start"] == 0


def test_parse_markdown_csv_html_json():
    from app.services.document_parsing import parse_document
    md = parse_document(b"# Title\n\n- a\n- b\n", "faq.md", "text/markdown")
    assert "Title" in md.text and md.parser == "markdown"
    csv = parse_document(b"sku,stock\nSKU1001,20\n", "s.csv", "text/csv")
    assert "SKU1001" in csv.text and csv.parser == "csv"
    html = parse_document(b"<html><body><h1>Policy</h1><script>x=1</script><p>30 days</p></body></html>",
                          "p.html", "text/html")
    assert "Policy" in html.text and "30 days" in html.text and "x=1" not in html.text
    js = parse_document(b'{"return_days": 30}', "d.json", "application/json")
    assert "return_days" in js.text


def test_parse_document_rejects_legacy_doc_and_scanned_pdf():
    from app.services.document_parsing import UnsupportedDocument, parse_document
    for content, name, ctype in [(b"\xd0\xcf\x11\xe0legacy", "old.doc", "application/msword"),
                                 (b"%PDF-1.4\n%empty", "scan.pdf", "application/pdf")]:
        try:
            parse_document(content, name, ctype)
        except UnsupportedDocument:
            continue
        raise AssertionError(f"{name} 必须显式报 UnsupportedDocument")
