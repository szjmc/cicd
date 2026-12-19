"""
指标管理 / 数据绑定 / 模拟应用系统的测试。

关键约束：
* 指标编码不能重复；
* 绑定模式只允许 REST / MCP / SIMULATION；
* 模拟应用**必须显式配置返回值**，否则拒绝保存；
* 同步失败时**一条数据点都不写**，不假装成功；
* 数据点按「指标 + 日期」唯一，同日覆盖不重复。
"""
import pytest

from app.agents.business_intelligence import metrics as M
from app.infrastructure.database.session import SessionLocal

ORG = 1


@pytest.fixture()
def db_session(client):
    """依赖 client fixture（负责建表 + 灌种子），否则单独跑本文件会缺表。"""
    with SessionLocal() as db:
        yield db


@pytest.fixture()
def metric(db_session):
    """建一个测试指标（用唯一编码避免与其它用例冲突）。"""
    code = "TEST_METRIC_MANUAL"
    existing = db_session.query(M.BiMetricDefinition).filter(
        M.BiMetricDefinition.org_id == ORG,
        M.BiMetricDefinition.metric_code == code).first()
    if existing:
        db_session.delete(existing)
        db_session.commit()
    row = M.create_metric(db_session, ORG, {
        "metric_code": code, "metric_name": "测试指标",
        "unit": "件", "platform_code": "AMAZON_US",
        "display_rule": {"format": "number", "decimals": 2},
    })
    yield row
    # 清理：用例可能已自行删除，这里要能容忍「不存在」。
    try:
        M.delete_metric(db_session, ORG, code)
    except M.MetricError:
        db_session.rollback()


def test_create_metric_stores_platform_and_display_rule(db_session, metric):
    """指标定义要保存平台与展示规则。"""
    assert metric.metric_code == "TEST_METRIC_MANUAL"
    assert metric.platform_code == "AMAZON_US"
    assert metric.display_rule == {"format": "number", "decimals": 2}


def test_duplicate_metric_code_is_rejected(db_session, metric):
    """同组织内指标编码不能重复。"""
    with pytest.raises(M.MetricError):
        M.create_metric(db_session, ORG, {"metric_code": metric.metric_code,
                                          "metric_name": "重复"})


def test_update_metric(db_session, metric):
    """更新指标定义。"""
    row = M.update_metric(db_session, ORG, metric.metric_code, {"unit": "箱"}, 1)
    assert row.unit == "箱"


def test_delete_metric_removes_bindings_and_points(db_session, metric):
    """删除指标要连带清理绑定与数据点，不留孤儿数据。"""
    M.upsert_binding(db_session, ORG, metric.metric_code, {"mode": "SIMULATION",
                                                            "endpoint": "sim-1"})
    M.record_point(db_session, ORG, metric.metric_code, "2026-01-01", 12.0)
    M.delete_metric(db_session, ORG, metric.metric_code)
    assert not M.list_bindings(db_session, ORG, metric.metric_code)
    assert not M.list_points(db_session, ORG, metric.metric_code)


def test_binding_mode_is_restricted(db_session, metric):
    """绑定模式只允许 REST / MCP / SIMULATION。"""
    with pytest.raises(M.MetricError):
        M.upsert_binding(db_session, ORG, metric.metric_code, {"mode": "FTP"})


def test_binding_to_unknown_metric_is_rejected(db_session):
    """绑定到不存在的指标必须报错。"""
    with pytest.raises(M.MetricError):
        M.upsert_binding(db_session, ORG, "NO_SUCH_METRIC", {"mode": "REST"})


def test_simulation_requires_explicit_response(db_session):
    """模拟应用必须显式给出返回值 —— 不允许留空伪造。"""
    with pytest.raises(M.MetricError):
        M.upsert_simulation(db_session, ORG, {"app_code": "sim-empty"})
    with pytest.raises(M.MetricError):
        M.upsert_simulation(db_session, ORG, {"app_code": "sim-empty",
                                              "response_payload": None})


def test_simulation_upsert_and_test(db_session):
    """模拟应用可保存并测试返回值。"""
    row = M.upsert_simulation(db_session, ORG, {
        "app_code": "sim-sales", "name": "销售模拟接口",
        "response_payload": [{"date": "2026-01-01", "value": 10},
                              {"date": "2026-01-02", "value": 20}]})
    assert row.app_code == "sim-sales"
    out = M.test_simulation(db_session, ORG, "sim-sales")
    assert out["ok"] is True
    assert len(out["points"]) == 2
    assert out["points"][0]["value"] == 10


def test_sync_via_simulation_writes_points(db_session, metric):
    """SIMULATION 绑定同步后应沉淀数据点。"""
    M.upsert_simulation(db_session, ORG, {
        "app_code": "sim-sync", "response_payload": [{"date": "2026-02-01", "value": 7}]})
    M.upsert_binding(db_session, ORG, metric.metric_code, {"mode": "SIMULATION",
                                                            "endpoint": "sim-sync"})
    out = M.sync_metric(db_session, ORG, metric.metric_code, 1)
    assert out["written"] == 1
    points = M.list_points(db_session, ORG, metric.metric_code)
    assert len(points) == 1 and points[0].value == 7


def test_sync_without_binding_writes_nothing(db_session, metric):
    """没有绑定时同步必须报错，且不写任何数据点。"""
    with pytest.raises(M.MetricError):
        M.sync_metric(db_session, ORG, metric.metric_code, 1)
    assert M.list_points(db_session, ORG, metric.metric_code) == []


def test_sync_rest_failure_writes_nothing(db_session, metric):
    """REST 同步失败时一条数据点都不能写（不伪造成功）。"""
    M.upsert_binding(db_session, ORG, metric.metric_code, {
        "mode": "REST", "endpoint": "http://127.0.0.1:9/never", "method": "GET"})
    with pytest.raises(M.MetricError):
        M.sync_metric(db_session, ORG, metric.metric_code, 1)
    assert M.list_points(db_session, ORG, metric.metric_code) == []


def test_points_are_unique_per_day(db_session, metric):
    """同一天重复写入应覆盖，不产生重复数据点。"""
    M.record_point(db_session, ORG, metric.metric_code, "2026-03-01", 1.0)
    M.record_point(db_session, ORG, metric.metric_code, "2026-03-01", 2.0)
    points = M.list_points(db_session, ORG, metric.metric_code)
    assert len(points) == 1
    assert points[0].value == 2.0


def test_normalize_points_rejects_unknown_shape():
    """认不出来的数据结构必须报错，不能瞎猜。"""
    with pytest.raises(M.MetricError):
        M._normalize_points({"unexpected": "shape"}, None)


def test_normalize_points_supports_plain_numbers():
    """纯数字数组按今天倒序补日期。"""
    rows = M._normalize_points([1, 2, 3], None)
    assert len(rows) == 3
    assert rows[-1]["value"] == 3


def test_cron_field_matching():
    """极简 cron 字段匹配：通配、单值、列表、区间、步长。"""
    assert M._cron_field_match("*", 5)
    assert M._cron_field_match("5", 5)
    assert not M._cron_field_match("5", 6)
    assert M._cron_field_match("1,5,9", 5)
    assert M._cron_field_match("1-9", 5)
    assert M._cron_field_match("*/15", 30)
    assert not M._cron_field_match("*/15", 31)


def test_cron_due_only_for_matching_minute():
    """非 cron 表达式一律不触发（宁可不同步，也不乱同步）。"""
    import datetime
    now = datetime.datetime(2026, 1, 1, 10, 30, tzinfo=datetime.timezone.utc)
    assert M._cron_due("*/5 * * * *", None, now) is True
    assert M._cron_due("31 * * * *", None, now) is False
    assert M._cron_due("not-a-cron", None, now) is False


def test_metric_api_requires_manage_permission(client):
    """未登录不得管理指标。"""
    r = client.post("/api/v1/bi/metrics", json={"metric_code": "X", "metric_name": "Y"})
    assert r.status_code in (401, 403)


def test_metric_api_crud_flow(client, admin_headers):
    """指标 CRUD 接口闭环。"""
    code = "TEST_API_METRIC"
    r = client.post("/api/v1/bi/metrics", json={
        "metric_code": code, "metric_name": "接口测试指标", "unit": "件",
        "platform_code": "AMAZON_US", "display_rule": {"format": "number"}},
        headers=admin_headers)
    assert r.status_code == 200, r.text

    r = client.put(f"/api/v1/bi/metrics/{code}", json={"unit": "台"}, headers=admin_headers)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["unit"] == "台"

    r = client.post(f"/api/v1/bi/metrics/{code}/points",
                    json={"point_date": "2026-05-01", "value": 42}, headers=admin_headers)
    assert r.status_code == 200, r.text

    r = client.get(f"/api/v1/bi/metrics/{code}/points", headers=admin_headers)
    assert r.status_code == 200, r.text
    assert len(r.json()["data"]) == 1

    r = client.delete(f"/api/v1/bi/metrics/{code}", headers=admin_headers)
    assert r.status_code == 200, r.text


def test_simulation_api_requires_response(client, admin_headers):
    """模拟应用接口缺返回值时必须 400。"""
    r = client.put("/api/v1/bi/simulations", json={"app_code": "sim-bad"},
                   headers=admin_headers)
    assert r.status_code == 400


def test_simulation_api_test_endpoint(client, admin_headers):
    """模拟应用测试接口回显已配置的响应。"""
    r = client.put("/api/v1/bi/simulations", json={
        "app_code": "sim-api", "response_payload": [{"date": "2026-06-01", "value": 3}]},
        headers=admin_headers)
    assert r.status_code == 200, r.text
    r = client.post("/api/v1/bi/simulations/sim-api/test", headers=admin_headers)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["points"][0]["value"] == 3
    client.delete("/api/v1/bi/simulations/sim-api", headers=admin_headers)
