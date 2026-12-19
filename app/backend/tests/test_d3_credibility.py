"""D3 可信度闸门配置化 —— 单测（用测试库，用例自建自清）。"""
from datetime import datetime, timedelta, timezone

import pytest

from app.infrastructure.database.session import SessionLocal
from app.models.d1d7 import CredibilityRule
from app.models.env_dynamics import EnvEvent
from app.services import credibility_service as C

ORG = 1


@pytest.fixture()
def db():
    s = SessionLocal()
    # 每个用例从干净配置开始：删掉本组织的历史配置，用后恢复默认
    s.query(CredibilityRule).filter(CredibilityRule.org_id == ORG).delete()
    s.commit()
    yield s
    s.query(CredibilityRule).filter(CredibilityRule.org_id == ORG).delete()
    s.commit()
    C.ensure_defaults(s, ORG)
    s.close()


def _event(**kw):
    ev = EnvEvent(org_id=ORG, event_type=kw.get("event_type", "TARIFF"),
                  object_name="测试事件", claim_type=kw.get("claim_type", "FACT"),
                  credibility=kw.get("credibility", 0.7),
                  cross_verified=kw.get("cross_verified", True),
                  event_state=kw.get("event_state", "ACTUAL"),
                  source_tier=kw.get("source_tier", "S1"))
    return ev


def test_bootstrap_default_when_table_empty(db):
    cfg = C.resolve_gate(db, ORG, "TARIFF", "S1")
    assert cfg["gate"] == 0.60 and cfg["bootstrap"] is True
    assert cfg["applied_rules"] == []


def test_ensure_defaults_is_idempotent(db):
    assert C.ensure_defaults(db, ORG) == len(C.DEFAULT_RULES)
    assert C.ensure_defaults(db, ORG) == 0
    cfg = C.resolve_gate(db, ORG, "TARIFF", "S1")
    assert cfg["bootstrap"] is False
    # 关税 0.85 高于全局 0.60 → 取严
    assert cfg["gate"] == 0.85
    keys = {r["scope_key"] for r in cfg["applied_rules"]}
    assert keys == {None, "tariff_policy"}


def test_event_type_beats_global(db):
    C.ensure_defaults(db, ORG)
    assert C.gate_for(db, ORG, "FX") == 0.60          # exchange_rate
    assert C.gate_for(db, ORG, "RAW_MATERIAL") == 0.65
    assert C.gate_for(db, ORG, "LOGISTICS_RATE") == 0.70
    assert C.gate_for(db, ORG, "TRANSIT_TIME") == 0.70   # 同一别名归并
    assert C.gate_for(db, ORG, "TARIFF") == 0.85
    assert C.gate_for(db, ORG, "COMPETITION") == 0.60     # 无专属规则 → 全局


def test_upsert_versions_and_supersedes(db):
    C.ensure_defaults(db, ORG)
    v1 = C.upsert_rule(db, ORG, "EVENT_TYPE", "tariff_policy", 0.9,
                       reason="关税误判代价高，收紧到 0.90", user_id=1)
    assert v1.version == 2
    old = (db.query(CredibilityRule)
           .filter(CredibilityRule.org_id == ORG, CredibilityRule.scope == "EVENT_TYPE",
                   CredibilityRule.scope_key == "tariff_policy",
                   CredibilityRule.version == 1).first())
    assert old.status == "SUPERSEDED" and old.superseded_by == v1.id
    assert C.gate_for(db, ORG, "TARIFF") == 0.9
    hist = C.history(db, ORG, "EVENT_TYPE", "tariff_policy")
    assert [h.version for h in hist] == [2, 1]


def test_upsert_rejects_bad_input(db):
    with pytest.raises(ValueError):
        C.upsert_rule(db, ORG, "EVENT_TYPE", None, 0.7, reason="缺 scope_key")
    with pytest.raises(ValueError):
        C.upsert_rule(db, ORG, "GLOBAL", None, 1.5, reason="越界")
    with pytest.raises(ValueError):
        C.upsert_rule(db, ORG, "GLOBAL", None, 0.7, reason="  ")


def test_future_rule_not_applied_until_effective(db):
    C.ensure_defaults(db, ORG)
    future = datetime.now(timezone.utc) + timedelta(days=3)
    C.upsert_rule(db, ORG, "EVENT_TYPE", "exchange_rate", 0.95,
                  reason="下月生效的收紧", effective_from=future)
    # 现行仍是 0.60；到期后才会是 0.95
    assert C.gate_for(db, ORG, "FX") == 0.60
    later = C.resolve_gate(db, ORG, "FX", at=future + timedelta(seconds=1))
    assert later["gate"] == 0.95


def test_source_tier_rule_participates(db):
    C.ensure_defaults(db, ORG)
    C.upsert_rule(db, ORG, "SOURCE_TIER", "S5", 0.95, reason="S5 只能当风险线索")
    assert C.gate_for(db, ORG, "FX", "S5") == 0.95
    assert C.gate_for(db, ORG, "FX", "S1") == 0.60


def test_evaluate_never_skips_approval(db):
    C.ensure_defaults(db, ORG)
    ev = _event(credibility=0.99)
    res = C.evaluate(db, ORG, ev)
    assert res["value_type"] == "ACTUAL"
    assert res["approval_required"] is True          # 可信度再高也要人工审批
    assert res["gate"] == 0.85
    assert "人工审批" in res["note"]


def test_evaluate_blocks_below_gate_with_rule_evidence(db):
    C.ensure_defaults(db, ORG)
    res = C.evaluate(db, ORG, _event(credibility=0.80))     # 过了全局 0.60，未过关税 0.85
    assert res["value_type"] == "FORECAST"
    joined = " ".join(res["blocked_reasons"])
    assert "0.80" in joined and "0.85" in joined and "tariff_policy" in joined


def test_evaluate_requires_second_source_when_configured(db):
    C.ensure_defaults(db, ORG)
    C.upsert_rule(db, ORG, "EVENT_TYPE", "tariff_policy", 0.85,
                  reason="高影响事件需第二来源", second_source_required=True)
    res = C.evaluate(db, ORG, _event(credibility=0.95))
    assert res["value_type"] == "FORECAST"
    assert any("第二独立来源" in r for r in res["blocked_reasons"])


def test_missing_credibility_is_not_treated_as_zero_or_pass(db):
    C.ensure_defaults(db, ORG)
    res = C.evaluate(db, ORG, _event(credibility=None))
    assert res["value_type"] == "FORECAST"
    assert any("可信度缺失" in r for r in res["blocked_reasons"])


def test_changing_gate_does_not_rewrite_history(db):
    C.ensure_defaults(db, ORG)
    ev = _event(credibility=0.88, event_state="ACTUAL")
    ev.event_approval_status = "APPROVED"
    db.add(ev)
    db.commit()
    db.refresh(ev)
    snapshot = {"credibility": 0.88, "event_state": "ACTUAL",
                "event_approval_status": "APPROVED"}
    # 把关税闸门从 0.85 提到 0.99
    C.upsert_rule(db, ORG, "EVENT_TYPE", "tariff_policy", 0.99, reason="测试不回溯")
    C.assert_no_retroactive_change(db, ev.id, snapshot)     # 历史分数与审批不变
    assert C.evaluate(db, ORG, ev)["value_type"] == "FORECAST"   # 新判定按新阈值
    db.delete(ev)
    db.commit()


def test_cost_parameter_service_reads_gate_from_config(db):
    """CostParameterService 用的是配置里的阈值，不是模块常量。"""
    from app.services.cost_parameter_service import CostParameterService
    C.ensure_defaults(db, ORG)
    svc = CostParameterService(db, ORG, user_id=1, user_name="tester")
    assert svc._gate_for(_event(event_type="TARIFF")) == 0.85
    assert svc._gate_for(_event(event_type="FX")) == 0.60
