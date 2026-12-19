"""D1 来源分级 / 六维可信度 / 六种待核实 / 状态机与审批 —— 单测。"""
import pytest

from app.agents.product_selection import policy_agent as PA
from app.infrastructure.database.session import SessionLocal
from app.models.d1d7 import EnvEventApproval, EnvEventSource, EnvEventVersion
from app.models.env_dynamics import EnvEvent, EnvSource
from app.services.risk_event_service import RiskEventError, RiskEventService

ORG = 1
SUBMITTER = 9001
APPROVER = 9002

COMPLETE = {
    "agency": "USTR", "title": "Section 301 关税调整", "source_url": "https://ustr.gov/x",
    "published_at": "2026-11-01", "effective_from": "2026-12-01",
    "scope_countries": ["US"], "policy_content": "对来自中国的商品加征 25% 关税",
    "tax_rate": 0.25, "hs_code": "8504.40",
}


# ---------------------------------------------------------------- 纯逻辑
def test_source_tier_from_official_agency():
    assert PA.source_tier("POLICY", "美国贸易代表办公室 USTR")[0] == "S1"
    assert PA.source_tier("POLICY", "某物流公众号", False, "据传将加税")[0] == "S5"
    # 政策类来源但认不出官方 → 不能默认当官方
    assert PA.source_tier("POLICY", "某行业媒体")[0] == "S3"
    tier, why = PA.source_tier("POLICY", "某某资讯站")
    assert tier == "S3" and "未认出官方" in why


def test_six_verification_gaps_detected():
    gaps = PA.verification_gaps(tier="S5", policy_fields={"title": "x"},
                                claim_type="UNVERIFIED", impact_level="HIGH",
                                source_conflict=True, item_matched=False)
    codes = {g["code"] for g in gaps}
    assert {"NO_EFFECTIVE_DATE", "NO_SCOPE", "NO_PRODUCT_MATCH", "SOURCE_CONFLICT",
            "CONTENT_INCOMPLETE", "LOW_TIER_FOR_HIGH_IMPACT"} <= codes
    assert all(g["label"] for g in gaps)


def test_complete_official_event_has_no_gap():
    gaps = PA.verification_gaps(tier="S1", policy_fields=COMPLETE, claim_type="FACT",
                                impact_level="HIGH", item_matched=True)
    assert gaps == []


def test_credibility_weights_sum_to_one_and_cap():
    score, bd = PA.credibility_6d(tier="S1", cross_verified=True, policy_fields=COMPLETE)
    assert abs(sum(PA.CRED_WEIGHTS.values()) - 1.0) < 1e-9
    # 六维里「历史偏差」无数据取中性 0.5 → 0.95；不因为有官方来源就抬到 1.0
    assert score == 0.95 and bd["cap_applied"] is None
    low, low_bd = PA.credibility_6d(tier="S5", cross_verified=False,
                                    policy_fields={"title": "x"})
    assert low <= 0.45 and low_bd["cap_applied"] in (None, 0.45)
    # 没有历史数据时中性 0.5，不抬分
    assert bd["dims"]["history"] == 0.5


def test_authenticity_and_applicability_are_independent():
    auth = PA.official_authenticity(tier="S1", policy_fields=COMPLETE, cross_verified=True)
    assert auth["is_authentic"] is True
    app = PA.applicability(event_scope_countries=["US"], item_country="DE",
                           event_categories=["Home & Kitchen"], item_category="Home & Kitchen",
                           event_hs="8504.40", item_hs="8504.40")
    assert app["applicable"] is False and "不含商品所在国" in " ".join(app["reasons"])
    assert "官方真实性无关" in app["note"]


# ---------------------------------------------------------------- 状态机（DB）
@pytest.fixture()
def svc():
    db = SessionLocal()
    src = EnvSource(org_id=ORG, name="USTR 官方公告", source_type="POLICY",
                    publisher="USTR", is_official=True, credibility=0.95)
    db.add(src)
    db.commit()
    db.refresh(src)
    service = RiskEventService(db, ORG, SUBMITTER, "提交人")
    yield {"db": db, "src": src, "svc": service}
    db.rollback()
    ids = [e.id for e in db.query(EnvEvent).filter(EnvEvent.created_by == SUBMITTER).all()]
    for eid in ids:
        db.query(EnvEventVersion).filter(EnvEventVersion.event_id == eid).delete()
        db.query(EnvEventApproval).filter(EnvEventApproval.event_id == eid).delete()
        db.query(EnvEventSource).filter(EnvEventSource.event_id == eid).delete()
        db.query(EnvEvent).filter(EnvEvent.id == eid).delete()
    db.delete(db.get(EnvSource, src.id))
    db.commit()
    db.close()


def _mk(ctx, **kw):
    ev = EnvEvent(org_id=ORG, source_id=ctx["src"].id,
                  event_type=kw.pop("event_type", "TARIFF"),
                  object_name=kw.pop("object_name", "美国 301 关税"),
                  claim_type=kw.pop("claim_type", "FACT"), credibility=0.0,
                  cross_verified=False, status="NEW", created_by=SUBMITTER,
                  data_source="TEST", contains_test_data=True, **kw)
    ctx["db"].add(ev)
    ctx["db"].commit()
    ctx["db"].refresh(ev)
    return ev


def test_complete_official_event_goes_actual_pending_approval(svc):
    ev = _mk(svc)
    out = svc["svc"].submit(ev.id, policy_fields=COMPLETE)
    assert out["state"] == "ACTUAL"
    assert out["approval_status"] == "PENDING_APPROVAL"       # ACTUAL ≠ APPROVED
    assert out["tier"] == "S1"
    svc["db"].refresh(ev)
    assert ev.version == 1 and ev.event_state == "ACTUAL"
    assert ev.policy_json["authenticity"]["is_authentic"] is True


def test_incomplete_event_forced_to_pending_verification(svc):
    ev = _mk(svc)
    out = svc["svc"].submit(ev.id, policy_fields={"title": "某关税消息"})
    assert out["state"] == "PENDING_VERIFICATION"
    assert out["approval_status"] is None
    assert {g["code"] for g in out["gaps"]} >= {"NO_EFFECTIVE_DATE", "NO_SCOPE"}


def test_forecast_claim_cannot_become_actual(svc):
    ev = _mk(svc, claim_type="FORECAST")
    out = svc["svc"].submit(ev.id, policy_fields=COMPLETE)
    assert out["state"] == "FORECAST"


def test_s3_source_capped_to_forecast(svc):
    db = svc["db"]
    media = EnvSource(org_id=ORG, name="行业媒体", source_type="REPORT",
                      publisher="某物流周报", is_official=False, credibility=0.7)
    db.add(media)
    db.commit()
    ev = _mk(svc)
    ev.source_id = media.id
    db.commit()
    try:
        out = svc["svc"].submit(ev.id, policy_fields=COMPLETE)
        assert out["tier"] == "S3" and out["state"] == "FORECAST"
    finally:
        # 先解除事件对该来源的引用，再删来源（外键约束）
        ev.source_id = svc["src"].id
        db.commit()
        db.delete(db.get(EnvSource, media.id))
        db.commit()


def test_second_independent_source_updates_cross_verification(svc):
    ev = _mk(svc)
    svc["svc"].submit(ev.id, policy_fields=COMPLETE)
    assert ev.cross_verified is False
    svc["svc"].add_source(ev.id, url="https://cbp.gov/y", role="CORROBORATING")
    svc["db"].refresh(ev)
    assert ev.cross_verified is True and ev.second_source_ok is True
    # 同一来源重复登记不算第二个独立来源
    svc["svc"].add_source(ev.id, url="https://cbp.gov/y", role="CORROBORATING")
    svc["db"].refresh(ev)
    assert ev.cross_verified is True


def test_approval_rules(svc):
    ev = _mk(svc)
    svc["svc"].submit(ev.id, policy_fields=COMPLETE)
    # 1) 必须填理由
    with pytest.raises(RiskEventError):
        svc["svc"].approve(ev.id, reason="  ")
    # 2) 提交人自审被拒
    with pytest.raises(RiskEventError):
        svc["svc"].approve(ev.id, reason="我觉得可以", actor_id=SUBMITTER)
    # 3) 换人审批通过
    out = svc["svc"].approve(ev.id, reason="已核对官网原文", actor_id=APPROVER,
                             actor_role="RISK_OWNER")
    assert out["approval_status"] == "APPROVED"
    # 4) 不能重复审批
    with pytest.raises(RiskEventError):
        svc["svc"].approve(ev.id, reason="再批一次", actor_id=APPROVER)
    logs = svc["svc"].approvals_of(ev.id)
    actions = [l.action for l in logs]
    assert actions[0] == "SUBMIT" and actions[-1] == "APPROVE"
    # 自审被拒也留痕，且标记 is_self_approval
    assert any(l.is_self_approval for l in logs)
    assert logs[-1].submitted_by == SUBMITTER and logs[-1].actor_id == APPROVER


def test_resubmitted_by_someone_else_blocks_that_person(svc):
    """A 提交、B 重新提交后，B 不能自己审批（提交人以最近一次提交为准）。"""
    ev = _mk(svc)
    svc["svc"].submit(ev.id, policy_fields=COMPLETE)          # A 提交
    other = RiskEventService(svc["db"], ORG, APPROVER, "审批人")
    other.submit(ev.id, policy_fields=COMPLETE)               # B 重新提交
    with pytest.raises(RiskEventError):
        other.approve(ev.id, reason="自己批自己", actor_id=APPROVER)


def test_forecast_event_cannot_be_approved(svc):
    ev = _mk(svc, claim_type="FORECAST")
    svc["svc"].submit(ev.id, policy_fields=COMPLETE)
    with pytest.raises(RiskEventError):
        svc["svc"].approve(ev.id, reason="批一下", actor_id=APPROVER)


def test_revoke_returns_to_pending_verification(svc):
    ev = _mk(svc)
    svc["svc"].submit(ev.id, policy_fields=COMPLETE)
    svc["svc"].approve(ev.id, reason="先批", actor_id=APPROVER)
    out = svc["svc"].revoke(ev.id, reason="原文被更正，撤销", actor_id=APPROVER)
    assert out["event_state"] == "PENDING_VERIFICATION"
    assert out["approval_status"] == "REVOKED"
    assert "重算" in out["follow_up"]
    assert len(svc["svc"].versions_of(ev.id)) >= 3


def test_expire_and_sweep(svc):
    ev = _mk(svc, effective_to=None)
    svc["svc"].submit(ev.id, policy_fields=COMPLETE)
    svc["svc"].approve(ev.id, reason="批", actor_id=APPROVER)
    from datetime import date
    ev.effective_to = date(2026, 1, 1)
    svc["db"].commit()
    swept = svc["svc"].sweep_expired(date(2026, 11, 19))
    assert ev.id in swept
    svc["db"].refresh(ev)
    assert ev.event_state == "EXPIRED"


def test_applicability_check_writes_separate_verdict(svc):
    from app.models.selection_pipeline import SelectionItem
    db = svc["db"]
    item = SelectionItem(org_id=ORG, market="US", asin="D1APPLIC", title="测试商品",
                         category="Home & Kitchen", currency="USD", contains_test_data=True)
    db.add(item)
    db.commit()
    db.refresh(item)
    try:
        ev = _mk(svc)
        svc["svc"].submit(ev.id, policy_fields=COMPLETE)
        res = svc["svc"].check_applicability(ev.id, item)
        assert res["applicable"] is True        # 国家与类目都命中
        db.refresh(ev)
        assert ev.applicable_ok is True
        assert ev.event_state == "ACTUAL"       # 适用性判定不改变官方真实性结论
    finally:
        db.delete(db.get(SelectionItem, item.id))
        db.commit()
