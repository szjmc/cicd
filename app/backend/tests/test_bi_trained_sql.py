"""
BI 训练 SQL 分支 + 指标同步清单的测试。

关键约束：
* 训练样例的 SQL 必须**先过只读校验**才允许保存（写操作存不进来）；
* 匹配是确定性的（词元 Jaccard），可复现；
* 低于阈值不命中，回退到确定性规则；
* 命中后执行时**仍然**过只读校验；
* 训练样例按组织隔离；
* 同步清单的状态只反映**真实发生过的事**（没同步过 ≠ 已同步）。
"""
import pytest

from app.agents.business_intelligence import trained_sql as TS
from app.infrastructure.database.session import SessionLocal

ORG = 1
OTHER_ORG = 999

READONLY_SQL = ("SELECT o.currency AS currency, ROUND(CAST(SUM(o.total_amount) AS DECIMAL(18,2)), 2) "
                "AS value FROM orders o WHERE o.org_id = :org_id AND o.status = 'PAID' "
                "GROUP BY o.currency")


@pytest.fixture()
def db_session(client):
    """依赖 client fixture（负责建表 + 灌种子），否则单独跑本文件会缺表。"""
    with SessionLocal() as db:
        yield db


@pytest.fixture()
def cleanup(db_session):
    yield
    db_session.query(TS.BiTrainedSql).filter(
        TS.BiTrainedSql.org_id == ORG).delete()
    db_session.commit()


# ---------------------------------------------------------------- 匹配算法
def test_similarity_is_deterministic():
    """相似度是确定的，可复现。"""
    a = TS.similarity("近7天虾皮销量", "近7天虾皮销量趋势")
    b = TS.similarity("近7天虾皮销量", "近7天虾皮销量趋势")
    assert a == b
    assert 0 < a <= 1


def test_similarity_of_unrelated_is_low():
    """不相关的问题相似度要低。"""
    assert TS.similarity("近7天虾皮销量", "今天天气怎么样") < 0.2


def test_similarity_ignores_stopwords():
    """疑问词不参与匹配。"""
    assert TS.similarity("请帮我查一下虾皮销量", "虾皮销量") == \
        TS.similarity("虾皮销量", "虾皮销量")


# ---------------------------------------------------------------- 只读校验
def test_create_example_rejects_write_sql(db_session, cleanup):
    """写操作 SQL 不能存进训练样例。"""
    with pytest.raises(TS.TrainedSqlError):
        TS.create_example(db_session, ORG, {
            "question": "删除所有订单",
            "sql": "DELETE FROM orders WHERE org_id = 1"})


def test_create_example_rejects_non_select(db_session, cleanup):
    """非 SELECT/WITH 的 SQL 不能存。"""
    with pytest.raises(TS.TrainedSqlError):
        TS.create_example(db_session, ORG, {
            "question": "随便什么",
            "sql": "UPDATE orders SET total_amount = 0"})


def test_create_example_rejects_disallowed_table(db_session, cleanup):
    """白名单外的表不能存。"""
    with pytest.raises(TS.TrainedSqlError):
        TS.create_example(db_session, ORG, {
            "question": "看用户表",
            "sql": "SELECT id FROM users WHERE org_id = :org_id"})


def test_create_example_accepts_readonly(db_session, cleanup):
    """合规的只读 SQL 可以保存。"""
    row = TS.create_example(db_session, ORG, {
        "question": "近7天虾皮销量", "sql": READONLY_SQL, "chart_type": "metric"})
    assert row.id
    assert row.is_active is True


def test_update_example_revalidates(db_session, cleanup):
    """改 SQL 时重新校验。"""
    row = TS.create_example(db_session, ORG, {"question": "q1", "sql": READONLY_SQL})
    with pytest.raises(TS.TrainedSqlError):
        TS.update_example(db_session, ORG, row.id, {"sql": "DROP TABLE orders"})


# ---------------------------------------------------------------- 匹配与执行
def test_match_finds_similar_example(db_session, cleanup):
    """相似问题命中训练样例。"""
    TS.create_example(db_session, ORG, {
        "question": "近7天虾皮销量是多少", "sql": READONLY_SQL})
    found = TS.match(db_session, ORG, "近7天虾皮销量")
    assert found.matched is True
    assert found.sql == READONLY_SQL


def test_match_below_threshold_is_not_used(db_session, cleanup):
    """不相关问题不命中。"""
    TS.create_example(db_session, ORG, {
        "question": "近7天虾皮销量是多少", "sql": READONLY_SQL})
    found = TS.match(db_session, ORG, "仓库里哪些SKU库存不足")
    assert found.matched is False
    assert found.sql is None
    assert "低于阈值" in found.reason


def test_run_trained_query_executes(db_session, cleanup):
    """命中后能真实执行（走只读 DAO）。"""
    TS.create_example(db_session, ORG, {
        "question": "近7天虾皮销量是多少", "sql": READONLY_SQL, "chart_type": "metric"})
    out = TS.run_trained_query(db_session, ORG, "近7天虾皮销量")
    assert out["matched"] is True
    assert out["success"] is True
    assert out["example_id"] is not None
    assert "只读校验" in out["notice"]


def test_run_trained_query_without_match_is_explicit(db_session, cleanup):
    """没命中要明说，并回退确定性规则。"""
    TS.create_example(db_session, ORG, {
        "question": "近7天虾皮销量是多少", "sql": READONLY_SQL})
    out = TS.run_trained_query(db_session, ORG, "完全无关的另一个问题")
    assert out["success"] is False
    assert out["matched"] is False
    assert "回退" in out["notice"]


def test_examples_are_org_scoped(db_session, cleanup):
    """其他组织看不到本组织的训练样例。"""
    TS.create_example(db_session, ORG, {"question": "组织隔离测试问题", "sql": READONLY_SQL})
    found = TS.match(db_session, OTHER_ORG, "组织隔离测试问题")
    assert found.matched is False
    assert TS.list_examples(db_session, OTHER_ORG) == []


def test_delete_example(db_session, cleanup):
    """删除训练样例。"""
    row = TS.create_example(db_session, ORG, {"question": "待删除的问题", "sql": READONLY_SQL})
    TS.delete_example(db_session, ORG, row.id)
    assert TS.list_examples(db_session, ORG, only_active=False) == []


def test_inactive_example_is_not_matched(db_session, cleanup):
    """停用的训练样例不参与匹配。"""
    row = TS.create_example(db_session, ORG, {"question": "停用的问题", "sql": READONLY_SQL})
    TS.update_example(db_session, ORG, row.id, {"is_active": False})
    found = TS.match(db_session, ORG, "停用的问题")
    assert found.matched is False


# ---------------------------------------------------------------- 同步清单
def test_sync_list_status_reflects_reality(db_session):
    """同步清单的状态只反映真实同步记录。"""
    from app.agents.business_intelligence.metrics import (
        create_metric, delete_metric, list_bindings, record_point,
    )
    from app.models.bi import BiMetricDefinition

    code = "TEST_SYNC_LIST"
    existing = db_session.query(BiMetricDefinition).filter(
        BiMetricDefinition.org_id == ORG, BiMetricDefinition.metric_code == code).first()
    if existing:
        delete_metric(db_session, ORG, code)
    create_metric(db_session, ORG, {"metric_code": code, "metric_name": "同步清单测试",
                                    "platform_code": "AMAZON_US"})

    from app.api.v1.business_intelligence import metric_sync_list
    from app.models.user import User
    user = db_session.query(User).filter(User.org_id == ORG).first()
    request = type("R", (), {"state": type("S", (), {"request_id": "x"})()})()
    rows = metric_sync_list(request, db_session, user)["data"]
    row = next(r for r in rows if r["metric_code"] == code)
    assert row["status"] == "NOT_BOUND"       # 没绑定 → 不是已同步
    assert row["latest_value"] is None

    record_point(db_session, ORG, code, "2026-07-01", 12.0)
    rows = metric_sync_list(request, db_session, user)["data"]
    row = next(r for r in rows if r["metric_code"] == code)
    # 有数据点但没有绑定 → 仍然不能叫「已同步」
    assert row["status"] == "NOT_BOUND"
    assert row["latest_value"] == 12.0
    assert row["latest_date"] == "2026-07-01"
    delete_metric(db_session, ORG, code)


# ---------------------------------------------------------------- 问数接入
def test_ask_prefers_deterministic_rule(db_session, cleanup):
    """规则能回答时，**不**走训练分支。"""
    from app.agents.business_intelligence.service import BusinessIntelligenceService
    TS.create_example(db_session, ORG, {
        "question": "近7天虾皮销量是多少", "sql": READONLY_SQL})
    svc = BusinessIntelligenceService(db_session, ORG)
    out = svc.answer_query("近30天销售额")
    assert out["query_plan"]["tool"] == "bi.readonly_sql"
    assert out["trained_sql"] is None
    assert out["row_count"] >= 0


def test_ask_falls_back_to_trained_branch(db_session, cleanup):
    """规则覆盖不到时，落到训练分支并真实取数。"""
    from app.agents.business_intelligence.service import BusinessIntelligenceService
    TS.create_example(db_session, ORG, {
        "question": "按店铺拆分的订单量",
        "sql": ("SELECT st.name AS store, COUNT(o.id) AS value FROM orders o "
                "JOIN stores st ON st.id = o.store_id WHERE o.org_id = :org_id "
                "AND o.status = 'PAID' GROUP BY st.name ORDER BY value DESC"),
        "chart_type": "bar"})
    svc = BusinessIntelligenceService(db_session, ORG)
    out = svc.answer_query("按店铺拆分的订单量")
    assert out["query_plan"]["tool"] == "bi.trained_sql"
    assert out["trained_sql"]["matched"] is True
    assert out["row_count"] >= 0


def test_trained_branch_answer_matches_real_columns(db_session, cleanup):
    """训练分支的答复要按**实际列名**描述，不能出现「平台是 None」。"""
    from app.agents.business_intelligence.service import BusinessIntelligenceService
    TS.create_example(db_session, ORG, {
        "question": "按店铺拆分的订单量",
        "sql": ("SELECT st.name AS store, COUNT(o.id) AS value FROM orders o "
                "JOIN stores st ON st.id = o.store_id WHERE o.org_id = :org_id "
                "AND o.status = 'PAID' GROUP BY st.name ORDER BY value DESC"),
        "chart_type": "bar"})
    svc = BusinessIntelligenceService(db_session, ORG)
    out = svc.answer_query("按店铺拆分的订单量")
    answer = out["answer"]
    assert "None" not in answer
    assert "store" in answer
    assert "value" in answer


def test_ask_without_any_coverage_says_so(db_session, cleanup):
    """规则和训练分支都覆盖不到 → 明确说不支持，不编造数据。"""
    from app.agents.business_intelligence.service import BusinessIntelligenceService
    svc = BusinessIntelligenceService(db_session, ORG)
    out = svc.answer_query("zzz完全无法覆盖的问题qqq")
    assert out["success"] is False
    assert out["row_count"] == 0
    assert "不支持" in out["error"]
    assert out["intent"]["intent"] == "UNSUPPORTED"
    assert out["metric_definition"] is None


def test_unsupported_intent_does_not_fake_sales_answer(db_session, cleanup):
    """没有关键词命中时，不能把问题当成销售额问题来答。"""
    from app.agents.business_intelligence.service import BusinessIntelligenceService
    svc = BusinessIntelligenceService(db_session, ORG)
    out = svc.answer_query("今天星期几")
    assert out["intent"]["intent"] == "UNSUPPORTED"
    assert out["query_plan"]["sql"] is None


# ---------------------------------------------------------------- API
def test_trained_sql_api_requires_login(client):
    """未登录不得管理训练样例。"""
    r = client.get("/api/v1/bi/trained-sqls")
    assert r.status_code in (401, 403)


def test_trained_sql_api_rejects_write_sql(client, admin_headers):
    """写操作 SQL 经 API 也要被拒绝。"""
    r = client.post("/api/v1/bi/trained-sqls", headers=admin_headers, json={
        "question": "危险问题", "sql": "DELETE FROM orders"})
    assert r.status_code == 400


def test_sync_list_api_requires_login(client):
    """未登录不得看同步清单。"""
    r = client.get("/api/v1/bi/metrics/sync-list")
    assert r.status_code in (401, 403)
