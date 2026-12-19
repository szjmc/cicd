"""
驾驶舱 v1.1：卡片解读生成 + 版本回退的测试。

关键约束：
* 解读必须来自**卡片真实查询到的数据**，没数据就明说没有，不编造；
* 单点数据不给环比结论（没有可比的上期值）；
* 回退只影响**已发布快照**，草稿不被改动；
* 回退生成新版本号，历史版本仍可再回退；
* 跨组织不可见 / 不可回退。
"""
import pytest

from app.algorithms.dashboard.summary import summarize_card

ORG = 1


# ---------------------------------------------------------------- 确定性解读
def test_trend_card_summary_uses_real_numbers():
    """趋势卡解读必须引用真实数值。"""
    result = {"card_type": "sales_trend", "columns": ["d", "value"],
              "rows": [{"d": "2026-01-01", "value": 100},
                       {"d": "2026-01-02", "value": 130},
                       {"d": "2026-01-03", "value": 125}]}
    out = summarize_card(result)
    assert "上升" in out["text"]
    assert "+25.0%" in out["text"]
    facts = {f["label"]: f["value"] for f in out["facts"]}
    assert facts["区间峰值"] == 130
    assert facts["区间谷值"] == 100
    assert facts["区间起点值"] == 100


def test_ranking_card_summary_reports_concentration():
    """榜单卡解读给出头部占比。"""
    result = {"card_type": "product_sales", "columns": ["name", "value"],
              "rows": [{"name": "A", "value": 80}, {"name": "B", "value": 20}]}
    out = summarize_card(result)
    assert "A" in out["text"]
    assert "80.0%" in out["text"]
    assert "集中度较高" in out["text"]


def test_single_point_card_has_no_comparison_claim():
    """单点数据没有可比上期值，解读不得给出环比结论。"""
    result = {"card_type": "sales_amount", "columns": ["currency", "value"],
              "rows": [{"currency": "USD", "value": 42}]}
    out = summarize_card(result)
    assert "42" in out["text"]
    assert "没有可比的上期值" in out["text"]
    assert "环比" not in out["text"].replace("不给出环比结论", "")


def test_empty_card_says_no_data():
    """没有数据就明说没有，不编造解读。"""
    out = summarize_card({"card_type": "x", "columns": [], "rows": []})
    assert out["text"] == "该卡片在当前时间范围内没有数据，无法生成解读。"
    assert out["facts"] == []


def test_summary_is_deterministic():
    """同一份数据两次解读必须一致（可复核）。"""
    result = {"card_type": "t", "columns": ["d", "value"],
              "rows": [{"d": "a", "value": 1}, {"d": "b", "value": 2}]}
    assert summarize_card(result) == summarize_card(result)


# ---------------------------------------------------------------- 服务层
@pytest.fixture()
def db_session(client):
    """依赖 client fixture（负责建表 + 灌种子），否则单独跑本文件会缺表。"""
    from app.infrastructure.database.session import SessionLocal
    with SessionLocal() as db:
        yield db


def _dashboard(db, org_id=ORG):
    from app.models.bi import Dashboard
    d = (db.query(Dashboard).filter(Dashboard.org_id == org_id).first())
    if d is None:
        d = Dashboard(org_id=org_id, name="回退测试驾驶舱", status="DRAFT")
        db.add(d)
        db.commit()
        db.refresh(d)
    return d


def test_publish_creates_version_and_revert_restores(db_session):
    """发布 → 改布局 → 再发布 → 回退，布局应回到旧版本。"""
    from app.agents.dashboard.service import DashboardService
    svc = DashboardService(db_session, ORG)
    d = _dashboard(db_session)

    svc.save_cards(d.id, [{"card_type": "order_count", "title": "订单数", "x": 0, "y": 0,
                            "w": 6, "h": 4, "config": {}}])
    v1 = svc.publish(d.id)
    assert v1["version"] == d.version

    svc.save_cards(d.id, [{"card_type": "sales_amount", "title": "销售额", "x": 0, "y": 0,
                            "w": 12, "h": 4, "config": {}}])
    v2 = svc.publish(d.id)
    assert v2["version"] > v1["version"]
    assert v2["cards"][0]["card_type"] == "sales_amount"

    out = svc.revert_to_version(d.id, v1["version"])
    assert out["reverted_from"] == v1["version"]
    assert out["version"] > v2["version"]
    db_session.refresh(d)
    assert d.published_layout["cards"][0]["card_type"] == "order_count"


def test_revert_does_not_touch_draft(db_session):
    """回退只改已发布快照，草稿内容不受影响。"""
    from app.agents.dashboard.service import DashboardService
    svc = DashboardService(db_session, ORG)
    d = _dashboard(db_session)

    svc.save_cards(d.id, [{"card_type": "order_count", "x": 0, "y": 0, "w": 6, "h": 4}])
    v1 = svc.publish(d.id)
    svc.save_cards(d.id, [{"card_type": "sales_amount", "x": 0, "y": 0, "w": 12, "h": 4}])
    draft_before = (d.layout or {}).get("cards")
    svc.revert_to_version(d.id, v1["version"])
    db_session.refresh(d)
    assert (d.layout or {}).get("cards") == draft_before


def test_revert_unknown_version_raises(db_session):
    """回退到不存在的版本必须报错。"""
    from app.agents.dashboard.service import DashboardService
    svc = DashboardService(db_session, ORG)
    d = _dashboard(db_session)
    with pytest.raises(ValueError):
        svc.revert_to_version(d.id, 99999)


def test_revert_is_org_scoped(db_session):
    """其他组织不能回退本组织的驾驶舱。"""
    from app.agents.dashboard.service import DashboardService
    svc_other = DashboardService(db_session, 999)
    d = _dashboard(db_session)
    with pytest.raises(ValueError):
        svc_other.revert_to_version(d.id, 1)


def test_versions_listing_marks_current(db_session):
    """版本列表要标出当前版本。"""
    from app.agents.dashboard.service import DashboardService
    svc = DashboardService(db_session, ORG)
    d = _dashboard(db_session)
    svc.save_cards(d.id, [{"card_type": "order_count", "x": 0, "y": 0, "w": 6, "h": 4}])
    svc.publish(d.id)
    versions = svc.list_versions(d.id)
    assert versions
    assert any(v["is_current"] for v in versions)


def test_describe_card_reports_query_failure(db_session):
    """卡片查询失败时不给解读。"""
    from app.agents.dashboard.service import DashboardService
    svc = DashboardService(db_session, ORG)
    out = svc.describe_card("not_a_real_card_type")
    assert out["success"] is False
    assert out["description"] == ""
    assert "不会凭空描述" in out["notice"]


# ---------------------------------------------------------------- API
def test_describe_card_api_requires_login(client):
    """未登录不得生成解读。"""
    r = client.post("/api/v1/dashboards/cards/describe", json={"card_type": "order_count"})
    assert r.status_code in (401, 403)


def test_versions_api_requires_login(client):
    """未登录不得查看版本。"""
    r = client.get("/api/v1/dashboards/1/versions")
    assert r.status_code in (401, 403)


def test_revert_api_requires_publish_permission(client, admin_headers):
    """回退需要发布权限。"""
    r = client.post("/api/v1/dashboards/1/versions/1/revert", headers=admin_headers)
    # 管理员有发布权限；驾驶舱不存在时是 404，而不是 403
    assert r.status_code in (200, 404)
