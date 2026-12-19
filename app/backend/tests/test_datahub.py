"""全球商品数据中心（M8）测试。

覆盖：标准校验函数、文件导入全链路（安全检查/解析/校验/查重/入库/报告/错误行）、
连接器授权与阻断、采集合规硬约束、异常区修正重跑、身份匹配规则、业务侧越权过滤。
"""
from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from app.services import datahub_service as svc

FIXTURES = Path(__file__).resolve().parent.parent / "seed" / "datahub"


# ------------------------------------------------------------------ 纯函数
def test_gtin_checksum():
    assert svc.gtin_valid("6945941100010")
    assert not svc.gtin_valid("6945941100019")      # 校验位错
    assert not svc.gtin_valid("12345")              # 长度不对
    assert not svc.gtin_valid(None)


def test_number_parsing_never_returns_zero_for_unknown():
    assert svc._num("") is None
    assert svc._num(None) is None
    assert svc._num("abc") is None
    assert svc._num("¥1,299.50") == 1299.5
    assert svc._num("3万") == 30000
    assert svc._num("未知") is None


def test_safety_check_blocks_unknown_extension():
    res = svc.safety_check("payload.exe", b"MZ...")
    assert res["blocked"] is True
    assert any(i["code"] == "EXT_NOT_ALLOWED" for i in res["issues"])


def test_safety_check_flags_formula_injection():
    res = svc.safety_check("prices.csv", "标题,价格\n=cmd|calc,1\n".encode("utf-8"))
    assert res["blocked"] is False
    assert any(i["code"] == "FORMULA_INJECTION" for i in res["issues"])


def test_text_similarity_is_hint_only():
    assert svc._text_similarity("折叠收纳箱 55L", "折叠收纳箱 55L") == 1.0
    assert svc._text_similarity("折叠收纳箱 55L", "硅胶厨房铲") < 0.3


# ------------------------------------------------------------------ 目录与导入
@pytest.fixture(scope="module")
def catalog_fixture(client, admin_headers):
    """建一套最小目录：国外池 + 美国 + Amazon + 数据源 + 数据集 + 企业私有数据集。"""
    from app.infrastructure.database.session import SessionLocal
    from app.models.datahub import (DataCountry, DataPlatform, DataPool, DataRegion, DataSource,
                                    Dataset)
    from app.models.user import User

    db = SessionLocal()
    org_id = db.query(User).filter(User.username == "admin").first().org_id

    def _get(model, **kw):
        row = db.query(model).filter_by(org_id=org_id, **kw).first()
        if row:
            return row
        row = model(org_id=org_id, **kw)
        db.add(row)
        db.flush()
        return row

    pool_out = _get(DataPool, code="OUTSIDE", name="国外池", pool_type="OUTSIDE")
    pool_in = _get(DataPool, code="DOMESTIC", name="国内池", pool_type="DOMESTIC")
    region = _get(DataRegion, code="NA", name="北美")
    country = _get(DataCountry, code="US", name="美国", region_id=region.id, currency="USD")
    country_cn = _get(DataCountry, code="CN", name="中国", region_id=region.id, currency="CNY")
    amz = _get(DataPlatform, code="AMAZON_US", name="Amazon US", api_capability="PARTNER_ONLY")
    wmt = _get(DataPlatform, code="WALMART_US", name="Walmart US", api_capability="NONE")
    web = _get(DataPlatform, code="PUBLIC_WEB", name="公开页", api_capability="NONE")
    erp = _get(DataPlatform, code="INTERNAL_ERP", name="内部 ERP", api_capability="OPEN")
    src_api = _get(DataSource, code="SRC-T-API", name="测试 API 源", pool_id=pool_out.id,
                   region_id=region.id, country_id=country.id, platform_id=amz.id,
                   access_method="PLATFORM_API", credibility=0.9)
    src_erp = _get(DataSource, code="SRC-T-ERP", name="测试内部源", pool_id=pool_in.id,
                   region_id=region.id, country_id=country_cn.id, platform_id=erp.id,
                   access_method="FILE_XLSX", source_kind="INTERNAL", access_scope="PRIVATE",
                   credibility=0.9)
    ds_int = _get(Dataset, dataset_code="DS-T-INT", dataset_name="企业商品主数据", data_pool_id=pool_in.id,
                  region_id=region.id, country_id=country_cn.id, platform_id=erp.id,
                  source_id=src_erp.id, data_type="INTERNAL", access_scope="PRIVATE",
                  tenant_id=svc.tenant_code(org_id), dataset_version=0, row_count=0,
                  quality_status="UNKNOWN", is_test_data=True)
    ds_api = _get(Dataset, dataset_code="DS-T-AMZ", dataset_name="Amazon 观察", data_pool_id=pool_out.id,
                  region_id=region.id, country_id=country.id, platform_id=amz.id,
                  source_id=src_api.id, data_type="PRODUCT", access_scope="ORG",
                  tenant_id=svc.tenant_code(org_id), dataset_version=0, row_count=0,
                  quality_status="UNKNOWN", is_test_data=True)
    db.commit()
    out = {"org_id": org_id, "pool_out": pool_out.id, "pool_in": pool_in.id,
           "country": country.code, "src_api": src_api.id, "src_erp": src_erp.id,
           "ds_int": ds_int.id, "ds_api": ds_api.id, "amz": amz.id, "wmt": wmt.id,
           "web": web.id, "erp": erp.id}
    db.close()
    return out


def test_import_excel_full_chain(client, admin_headers, catalog_fixture):
    raw = (FIXTURES / "internal_products.xlsx").read_bytes()
    r = client.post(f"/api/v1/datahub/imports/upload?dataset_id={catalog_fixture['ds_int']}",
                    headers=admin_headers,
                    files={"file": ("internal_products.xlsx", raw,
                                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert r.status_code == 200, r.text
    task = r.json()["data"]
    assert task["total_rows"] == 5
    assert task["encoding"] == "xlsx"
    # 多 Sheet：主表 5 行、备注表被识别但不混入
    sheets = task["detected_headers"]["sheets"]
    assert len(sheets) == 2
    assert sum(1 for s in sheets if s["has_title"]) == 1
    # 自动映射：中文表头 → 标准字段
    mapping = {m["source_field"]: m["target_field"] for m in task["detected_headers"]["mapping"]}
    assert mapping["商品名称"] == "title" and mapping["含税单价" if "含税单价" in mapping else "价格"] == "price"

    tid = task["id"]
    r = client.put(f"/api/v1/datahub/imports/{tid}/mapping", headers=admin_headers,
                   json={"items": [{"source_field": k, "target_field": v} for k, v in mapping.items() if v],
                         "save_template": True})
    assert r.status_code == 200

    r = client.post(f"/api/v1/datahub/imports/{tid}/validate", headers=admin_headers)
    v = r.json()["data"]
    assert v["ok_rows"] == 4 and v["error_rows"] == 1     # 负价行必须被拦下

    r = client.post(f"/api/v1/datahub/imports/{tid}/commit", headers=admin_headers)
    rep = r.json()["data"]["report"]
    assert rep["rows_success"] == 4
    assert rep["exception_rows"] == 1
    assert rep["pool"] == "DOMESTIC" and rep["country"] == "CN"
    assert rep["quality"]["overall"] > 0.5

    # 错误行可下载，且带原始值
    r = client.get(f"/api/v1/datahub/imports/{tid}/errors.csv", headers=admin_headers)
    assert r.status_code == 200 and "NEGATIVE_VALUE" in r.text


def test_duplicate_import_is_flagged_but_kept(client, admin_headers, catalog_fixture):
    raw = (FIXTURES / "internal_products.xlsx").read_bytes()
    r = client.post(f"/api/v1/datahub/imports/upload?dataset_id={catalog_fixture['ds_int']}",
                    headers=admin_headers, files={"file": ("dup.xlsx", raw, "application/octet-stream")})
    assert r.status_code == 200
    assert r.json()["data"]["duplicate_of_task_id"], "同内容文件应被标记为重复批次"


def test_gbk_csv_import(client, admin_headers, catalog_fixture):
    raw = (FIXTURES / "supplier_quotes_1688.csv").read_bytes()
    r = client.post(f"/api/v1/datahub/imports/upload?dataset_id={catalog_fixture['ds_int']}",
                    headers=admin_headers, files={"file": ("q.csv", raw, "text/csv")})
    task = r.json()["data"]
    assert task["encoding"] == "gbk" and task["total_rows"] == 4
    tid = task["id"]
    client.post(f"/api/v1/datahub/imports/{tid}/validate", headers=admin_headers)
    rep = client.post(f"/api/v1/datahub/imports/{tid}/commit", headers=admin_headers).json()["data"]["report"]
    assert rep["rows_success"] == 4


def test_connector_authorize_and_sync(client, admin_headers, catalog_fixture):
    r = client.post("/api/v1/datahub/connectors", headers=admin_headers, json={
        "name": "测试 Amazon 连接器", "connector_type": "PLATFORM_API",
        "platform_id": catalog_fixture["amz"], "source_id": catalog_fixture["src_api"],
        "auth_type": "OAUTH", "credential": "demo-token-1234",
        "api_scopes": ["catalog.items.read"], "data_scope": {"country": "US"}})
    cid = r.json()["data"]["id"]
    assert r.json()["data"]["has_credential"] is True
    # 未授权先同步 → BLOCKED（不得静默返回成功）
    blocked = client.post(f"/api/v1/datahub/connectors/{cid}/sync", headers=admin_headers).json()["data"]
    assert blocked["status"] == "BLOCKED" and "未授权" in blocked["blocked_reason"]
    # 授权后同步成功
    assert client.post(f"/api/v1/datahub/connectors/{cid}/authorize", headers=admin_headers).status_code == 200
    ok = client.post(f"/api/v1/datahub/connectors/{cid}/sync", headers=admin_headers).json()["data"]
    assert ok["status"] == "SUCCESS" and ok["pulled"] >= 1
    # 凭据不出现在任何响应里
    body = json.dumps(client.get("/api/v1/datahub/connectors", headers=admin_headers).json(), ensure_ascii=False)
    assert "demo-token-1234" not in body


def test_connector_without_platform_capability_is_blocked(client, admin_headers, catalog_fixture):
    r = client.post("/api/v1/datahub/connectors", headers=admin_headers, json={
        "name": "测试 Walmart 连接器", "connector_type": "PLATFORM_API",
        "platform_id": catalog_fixture["wmt"], "auth_type": "API_KEY", "credential": "wm-key-9999"})
    cid = r.json()["data"]["id"]
    assert r.json()["data"]["auth_status"] == "UNSUPPORTED"
    assert client.post(f"/api/v1/datahub/connectors/{cid}/authorize", headers=admin_headers).status_code == 403


def test_crawl_compliance_is_enforced(client, admin_headers, catalog_fixture):
    base = {"name": "测试采集", "target_url": "https://example.com/item/{id}",
            "platform_id": catalog_fixture["web"], "compliance_note": "公开页，遵守 robots"}
    # 缺合规说明
    r = client.post("/api/v1/datahub/crawl-tasks", headers=admin_headers,
                    json={**base, "compliance_note": ""})
    assert r.status_code == 400
    # 想绕过验证码
    r = client.post("/api/v1/datahub/crawl-tasks", headers=admin_headers,
                    json={**base, "login_state": "BYPASS_CAPTCHA"})
    assert r.status_code == 400
    # 不遵守 robots
    r = client.post("/api/v1/datahub/crawl-tasks", headers=admin_headers,
                    json={**base, "respect_robots": False})
    assert r.status_code == 400
    # 合规任务可建、可跑，结果保留原始值与来源时间
    r = client.post("/api/v1/datahub/crawl-tasks", headers=admin_headers, json=base)
    tid = r.json()["data"]["id"]
    run = client.post(f"/api/v1/datahub/crawl-tasks/{tid}/run", headers=admin_headers).json()["data"]
    assert run["pages"] >= 1
    recs = client.get(f"/api/v1/datahub/crawl-tasks/{tid}/records", headers=admin_headers).json()["data"]
    assert recs and recs[0]["raw_values"] and recs[0]["url"]


def test_exception_fix_keeps_original(client, admin_headers, catalog_fixture):
    exc = client.get("/api/v1/datahub/exceptions", headers=admin_headers).json()["data"]
    target = next(e for e in exc if (e["std_fields"] or {}).get("title"))
    r = client.post(f"/api/v1/datahub/exceptions/{target['id']}/fix", headers=admin_headers,
                    json={"patch": {"price": 15.5, "gtin": "6945941100058"}})
    assert r.status_code == 200
    assert r.json()["data"]["kept_original"] is True
    assert r.json()["data"]["status"] in ("STANDARDIZED", "UNIFIED")


def test_identity_only_strong_match_is_confirmed(client, admin_headers, catalog_fixture):
    identities = client.get("/api/v1/datahub/identity/identities", headers=admin_headers).json()["data"]
    mappings = client.get("/api/v1/datahub/identity/mappings?page_size=100",
                          headers=admin_headers).json()["data"]["items"]
    assert identities
    for m in mappings:
        if m["match_method"] in ("TEXT", "BRAND_MODEL"):
            assert m["match_status"] != "CONFIRMED", "标题/型号相似不得自动确认同款"


def test_quality_and_lineage_exposed(client, admin_headers, catalog_fixture):
    q = client.get("/api/v1/datahub/quality", headers=admin_headers).json()["data"]
    assert q["latest"] is not None
    assert set(q["latest"]["dimensions"]) == {"completeness", "accuracy", "consistency",
                                              "uniqueness", "timeliness", "credibility"}
    lin = client.get("/api/v1/datahub/lineage?page_size=5", headers=admin_headers).json()["data"]
    assert lin["total"] >= 1
    detail = client.get(f"/api/v1/datahub/lineage/{lin['items'][0]['id']}", headers=admin_headers).json()["data"]
    assert detail["field_count"] == 13


def test_business_access_filters_and_traces(client, admin_headers, catalog_fixture):
    r = client.get("/api/v1/datahub/access/products?module=rd_test&include_test_data=true",
                   headers=admin_headers)
    data = r.json()["data"]
    assert data["module"] == "rd_test"
    assert data["lineage_touched"] >= 0
    # 默认不含测试数据
    r2 = client.get("/api/v1/datahub/access/products?module=rd_test", headers=admin_headers)
    assert r2.json()["data"]["total"] <= data["total"]


def test_import_requires_permission(client, catalog_fixture):
    """没有 datahub:import:run 的账号不得导入（RBAC 生效）。"""
    from app.infrastructure.database.session import SessionLocal
    from app.models.user import User
    db = SessionLocal()
    viewer = db.query(User).filter(User.username != "admin").first()
    db.close()
    if viewer is None:  # 组织只有一个用户时跳过（不伪造用户）
        pytest.skip("缺少可用于越权校验的非管理员账号")
    tok = client.post("/api/v1/auth/login",
                      json={"username": viewer.username, "password": "admin123456"})
    if tok.status_code != 200:
        pytest.skip("测试账号口令未知，跳过越权用例")
    headers = {"Authorization": f"Bearer {tok.json()['data']['access_token']}"}
    r = client.post(f"/api/v1/datahub/imports/upload?dataset_id={catalog_fixture['ds_int']}",
                    headers=headers, files={"file": ("x.csv", b"a,b\n1,2\n", "text/csv")})
    assert r.status_code in (403, 400)


# ------------------------------------------------------------------ 导入模板
def test_import_template_download_and_meta(client, admin_headers):
    r = client.get("/api/v1/datahub/imports/template?format=xlsx", headers=admin_headers)
    assert r.status_code == 200
    assert "spreadsheetml" in r.headers["content-type"]
    assert "filename*=UTF-8''" in r.headers["content-disposition"]
    raw = r.content
    assert len(raw) > 3000

    # 模板能被自己的解析器认出来：主表是「商品主数据」，说明页不混入
    from app.services import datahub_service as s
    parsed = s.parse_file("商品导入模板.xlsx", raw)
    assert parsed["meta"]["main_sheet"] == "商品主数据"
    assert len(parsed["rows"]) == 2
    assert {m["target_field"] for m in s.auto_mapping(parsed["headers"])} >= {
        "title", "price", "currency", "gtin", "bundle_pieces"}

    meta = client.get("/api/v1/datahub/imports/template/meta", headers=admin_headers).json()["data"]
    assert len(meta["columns"]) == 13
    assert [c["name"] for c in meta["columns"] if c["required"]] == ["商品名称", "价格"]
    assert {f["format"] for f in meta["formats"]} == {"xlsx", "csv"}


def test_csv_template_is_utf8_bom(client, admin_headers):
    r = client.get("/api/v1/datahub/imports/template?format=csv", headers=admin_headers)
    assert r.status_code == 200
    assert r.content.startswith(b"\xef\xbb\xbf")      # Excel 双击不乱码
    text = r.content.decode("utf-8-sig")
    assert text.splitlines()[0].startswith("商品名称,品牌,型号")


def test_template_roundtrip_import(client, admin_headers, catalog_fixture):
    """下载模板 → 原样上传 → 校验 → 入库：示例行必须能跑通整条链路。"""
    raw = client.get("/api/v1/datahub/imports/template?format=xlsx", headers=admin_headers).content
    up = client.post(f"/api/v1/datahub/imports/upload?dataset_id={catalog_fixture['ds_int']}",
                     headers=admin_headers,
                     files={"file": ("商品导入模板.xlsx", raw,
                                     "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    task = up.json()["data"]
    assert task["total_rows"] == 2
    tid = task["id"]
    items = [{"source_field": m["source_field"], "target_field": m["target_field"],
              "transform": m["transform"]}
             for m in task["detected_headers"]["mapping"] if m["target_field"]]
    client.put(f"/api/v1/datahub/imports/{tid}/mapping", headers=admin_headers,
               json={"items": items, "save_template": True})
    v = client.post(f"/api/v1/datahub/imports/{tid}/validate", headers=admin_headers).json()["data"]
    assert v["ok_rows"] == 2 and v["error_rows"] == 0
    rep = client.post(f"/api/v1/datahub/imports/{tid}/commit", headers=admin_headers).json()["data"]["report"]
    assert rep["rows_success"] == 2


def test_explanation_sheet_never_overrides_data_sheet():
    """说明页行数更多时也不能被当成主数据表（否则整批字段错位）。"""
    import io as _io
    from openpyxl import Workbook
    from app.services import datahub_service as s

    wb = Workbook()
    ws = wb.active
    ws.title = "数据"
    ws.append(["商品名称", "价格", "币种"])
    ws.append(["测试商品 A", 10.5, "USD"])
    note = wb.create_sheet("说明")
    note.append(["字段", "说明"])
    for i in range(20):
        note.append([f"字段{i}", f"说明{i}"])
    bio = _io.BytesIO()
    wb.save(bio)
    parsed = s.parse_file("x.xlsx", bio.getvalue())
    assert parsed["meta"]["main_sheet"] == "数据"
    assert len(parsed["rows"]) == 1
    assert parsed["rows"][0]["商品名称"] == "测试商品 A"


# ------------------------------------------------------------------ 外部采集回传
def test_crawl_ingest_requires_compliance(client, admin_headers, catalog_fixture):
    """没确认 robots / 没写合规说明的任务，禁止接入外部采集结果。"""
    r = client.post("/api/v1/datahub/crawl-tasks", headers=admin_headers, json={
        "name": "未合规任务", "target_url": "https://example.com/a",
        "platform_id": catalog_fixture["web"], "compliance_note": "临时"})
    tid = r.json()["data"]["id"]
    payload = {"adapter": "external:test", "pages": [
        {"url": "https://example.com/a", "http_status": 200, "value_state": "OBSERVED",
         "parsed": {"title": "T", "price": 1.0, "currency": "USD"}}]}
    # 站点允许（robots 未确认时后端直接拒）
    from app.infrastructure.database.session import new_session
    from app.models.datahub import CrawlTask
    db = new_session()
    task = db.query(CrawlTask).filter(CrawlTask.id == tid).first()
    task.respect_robots = False
    db.commit(); db.close()
    assert client.post(f"/api/v1/datahub/crawl-tasks/{tid}/ingest", headers=admin_headers,
                       json=payload).status_code == 403


def test_crawl_ingest_pipeline_and_value_state(client, admin_headers, catalog_fixture):
    r = client.post("/api/v1/datahub/crawl-tasks", headers=admin_headers, json={
        "name": "外部回传任务", "target_url": "https://example.com/p/{id}",
        "platform_id": catalog_fixture["web"],
        "compliance_note": "公开页，遵守 robots，限速 2s"})
    tid = r.json()["data"]["id"]
    payload = {"adapter": "external:unit-test", "pages": [
        {"url": "https://example.com/p/1", "http_status": 200, "value_state": "OBSERVED",
         "parsed": {"title": "回传商品 A", "price": 12.5, "currency": "USD",
                    "brand": "BrandA", "external_id": "X1", "category": "家居"},
         "raw": {"html_sha256": "abc"}},
        {"url": "https://example.com/p/2", "http_status": 503, "value_state": "BLOCKED",
         "note": "站点返回机器人校验页，未绕过", "parsed": {}},
        {"url": "https://example.com/p/3", "http_status": 200, "value_state": "OBSERVED",
         "parsed": {"title": None, "price": None}, "note": "标题缺失"},
    ]}
    r = client.post(f"/api/v1/datahub/crawl-tasks/{tid}/ingest", headers=admin_headers, json=payload)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["parsed_ok"] == 1
    assert len(data["skipped"]) == 1 and data["skipped"][0]["value_state"] == "BLOCKED"
    assert len(data["exceptions"]) == 1               # 标题缺失进异常区

    recs = client.get(f"/api/v1/datahub/crawl-tasks/{tid}/records", headers=admin_headers).json()["data"]
    assert len(recs) == 3                              # 失败页面也留痕
    states = {r["quality_flags"]["value_state"] for r in recs}
    assert states == {"OBSERVED", "BLOCKED"}
    assert all(r["quality_flags"]["adapter"] == "external:external:unit-test" or
               "unit-test" in r["quality_flags"]["adapter"] for r in recs)
    # 被拦页面不许生成商品
    products = client.get("/api/v1/datahub/products?page_size=100", headers=admin_headers).json()["data"]["items"]
    assert not any("example.com/p/2" == (p.get("url") or "") for p in products)


def test_crawl_ingest_rejects_empty_and_oversized(client, admin_headers, catalog_fixture):
    r = client.post("/api/v1/datahub/crawl-tasks", headers=admin_headers, json={
        "name": "回传校验任务", "target_url": "https://example.com/q",
        "platform_id": catalog_fixture["web"], "compliance_note": "公开页"})
    tid = r.json()["data"]["id"]
    assert client.post(f"/api/v1/datahub/crawl-tasks/{tid}/ingest", headers=admin_headers,
                       json={"adapter": "x", "pages": []}).status_code == 400
    big = {"adapter": "x", "pages": [{"url": f"https://example.com/{i}",
                                      "parsed": {"title": "t"}} for i in range(501)]}
    assert client.post(f"/api/v1/datahub/crawl-tasks/{tid}/ingest", headers=admin_headers,
                       json=big).status_code == 400


def test_commit_reruns_validation_when_error_rows_missing(client, admin_headers, catalog_fixture):
    """同一事务里先 validate 再 commit、ImportError 未落库时，错行仍必须进异常区、不得入库。

    真实事故：种子脚本这样调用，负价行被当成正常行写进了统一资产（脏数据），
    而页面「数据清洗·异常区」显示 0 条，看起来像「没数据」。
    """
    from openpyxl import Workbook
    import io as _io
    from app.infrastructure.database.session import SessionLocal
    from app.models.datahub import ImportError, StdRecord, UnifiedProduct

    wb = Workbook()
    ws = wb.active
    ws.title = "商品主数据"
    ws.append(["商品名称", "价格", "币种"])
    ws.append(["正常商品", 10.5, "CNY"])
    ws.append(["负价脏行", -3, "CNY"])
    buf = _io.BytesIO()
    wb.save(buf)

    up = client.post(f"/api/v1/datahub/imports/upload?dataset_id={catalog_fixture['ds_int']}",
                     headers=admin_headers,
                     files={"file": ("dirty.xlsx", buf.getvalue(),
                                     "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    task = up.json()["data"]
    tid = task["id"]
    items = [{"source_field": m["source_field"], "target_field": m["target_field"],
              "transform": m["transform"]}
             for m in task["detected_headers"]["mapping"] if m["target_field"]]
    client.put(f"/api/v1/datahub/imports/{tid}/mapping", headers=admin_headers,
               json={"items": items})
    v = client.post(f"/api/v1/datahub/imports/{tid}/validate", headers=admin_headers).json()["data"]
    assert v["error_rows"] == 1 and v["ok_rows"] == 1

    # 模拟「ERROR 行没落库」：删掉错误明细但保留 failed_rows
    db = SessionLocal()
    try:
        db.query(ImportError).filter(ImportError.import_task_id == tid).delete()
        db.commit()
    finally:
        db.close()

    rep = client.post(f"/api/v1/datahub/imports/{tid}/commit", headers=admin_headers).json()["data"]["report"]
    assert rep["rows_success"] == 1
    assert rep["exception_rows"] == 1

    db = SessionLocal()
    try:
        exc = db.query(StdRecord).filter(StdRecord.import_task_id == tid,
                                         StdRecord.status == "EXCEPTION").all()
        assert len(exc) == 1 and "NEGATIVE_VALUE" in (exc[0].error_reason or "")
        # 脏行没有变成统一资产
        assert db.query(UnifiedProduct).filter(
            UnifiedProduct.title == "负价脏行",
            UnifiedProduct.org_id == exc[0].org_id).count() == 0
    finally:
        db.close()
