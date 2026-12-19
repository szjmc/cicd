"""D2 关税：规则匹配 / 计税顺序 / 豁免 / 缺 HS / landed_cost / 留痕 —— 单测。"""
from datetime import date

import pytest

from app.infrastructure.database.session import SessionLocal
from app.models.d1d7 import DutyCalculation, DutyRule, ProductCustomsProfile
from app.models.selection_pipeline import SelectionItem
from app.services.duty_service import DutyService

ORG = 1
USER = 1


@pytest.fixture()
def svc():
    db = SessionLocal()
    item = SelectionItem(org_id=ORG, market="US", asin="D2DUTYTEST", title="关税测试商品",
                         category="Home & Kitchen", currency="USD", contains_test_data=True)
    db.add(item)
    db.commit()
    db.refresh(item)
    s = DutyService(db, ORG, USER, "关务")
    yield {"db": db, "svc": s, "item": item}
    db.rollback()
    db.query(DutyCalculation).filter(DutyCalculation.item_id == item.id).delete()
    db.query(ProductCustomsProfile).filter(ProductCustomsProfile.item_id == item.id).delete()
    for r in db.query(DutyRule).filter(DutyRule.org_id == ORG,
                                       DutyRule.policy_title.like("D2%")).all():
        db.delete(r)
    db.commit()
    db.delete(db.get(SelectionItem, item.id))
    db.commit()
    db.close()


def _rule(ctx, **kw):
    kw.setdefault("policy_title", "D2 测试规则")
    kw.setdefault("dest_country", "US")
    r = ctx["svc"].create_rule(kw)
    if kw.get("approve", True):
        ctx["svc"].approve_rule(r.id, note="测试")
    return r


# ---------------------------------------------------------------- 规则匹配
def test_draft_rule_not_used_until_approved(svc):
    r = svc["svc"].create_rule({"dest_country": "US", "hs_code": "8509.40", "rate": 0.12,
                                "policy_title": "D2 未审批"})
    res = svc["svc"].calculate(item_id=svc["item"].id, hs_code="8509.40",
                               declared_value=100, persist=False)
    assert r.status == "DRAFT"
    assert res["status"] == "MANUAL_REVIEW" and res["duty_amount"] is None


def test_hs_prefix_match_and_specificity_wins(svc):
    _rule(svc, hs_code="8509", rate=0.05)
    _rule(svc, hs_code="8509.40", rate=0.10)
    res = svc["svc"].calculate(item_id=svc["item"].id, hs_code="8509.40.90",
                               declared_value=1000, persist=False)
    assert res["status"] == "OK"
    assert res["duty_amount"] == pytest.approx(100.0)      # 取更具体的 8509.40 → 10%
    assert res["breakdown"][0]["rule_id"]


def test_no_hs_means_no_guessed_rate(svc):
    _rule(svc, hs_code="8509.40", rate=0.10)
    res = svc["svc"].calculate(item_id=svc["item"].id, hs_code=None,
                               declared_value=1000, persist=False)
    assert res["status"] == "HS_MISSING"
    assert res["duty_amount"] is None and res["landed_cost"] is None
    assert "不得猜测" in res["status_note"]


def test_missing_declared_value_not_zero(svc):
    _rule(svc, hs_code="8509.40", rate=0.10)
    res = svc["svc"].calculate(item_id=svc["item"].id, hs_code="8509.40",
                               declared_value=None, persist=False)
    assert res["status"] == "RATE_MISSING" and res["duty_amount"] is None


def test_rule_conflict_goes_manual(svc):
    # 两条同具体度、不同税率的规则同时 ACTIVE（模拟不同部门各录一条）→ 不猜，转人工
    db = svc["db"]
    for rate, note in ((0.10, "D2 冲突规则A"), (0.25, "D2 冲突规则B")):
        db.add(DutyRule(org_id=ORG, dest_country="US", hs_code="8509.40", duty_type="BASE",
                        rate=rate, basis="CUSTOMS_VALUE", calc_order=100, version=1,
                        status="ACTIVE", policy_title=note, contains_test_data=True))
    db.commit()
    res = svc["svc"].calculate(item_id=svc["item"].id, hs_code="8509.40",
                              declared_value=1000, persist=False)
    assert res["status"] == "RULE_CONFLICT" and res["conflicts"]
    assert "不做" in res["conflicts"][0]["why"]


# ---------------------------------------------------------------- 计税顺序
def test_multi_duty_uses_correct_basis_and_order(svc):
    _rule(svc, hs_code="8509.40", rate=0.10, duty_type="BASE", calc_order=100)
    _rule(svc, hs_code="8509.40", rate=0.25, duty_type="ADDITIONAL", calc_order=200)
    res = svc["svc"].calculate(item_id=svc["item"].id, hs_code="8509.40",
                               declared_value=1000, freight=200, persist=False)
    # BASE 10% × 1000 = 100；ADDITIONAL 25% × 1000 = 250（基数仍是申报货值）
    assert res["duty_amount"] == pytest.approx(350.0)
    assert [b["duty_type"] for b in res["breakdown"]] == ["BASE", "ADDITIONAL"]


def test_vat_base_includes_duty_and_excluded_from_landed(svc):
    _rule(svc, hs_code="8509.40", rate=0.10, duty_type="BASE", calc_order=100)
    _rule(svc, hs_code="8509.40", rate=0.20, duty_type="VAT", calc_order=600,
          basis="CUSTOMS_VALUE_PLUS_DUTY")
    res = svc["svc"].calculate(item_id=svc["item"].id, hs_code="8509.40",
                               declared_value=1000, purchase_cost=600, freight=100,
                               clearance_fee=20, other_cost=10, persist=False)
    # 关税 100；VAT = (1000 + 100) × 20% = 220
    assert res["duty_amount"] == pytest.approx(100.0)
    assert res["other_tax_amount"] == pytest.approx(220.0)
    # landed = 采购600 + 运费100 + 关税100 + 清关20 + 其他10（VAT 不计入）
    assert res["landed_cost"] == pytest.approx(830.0)


def test_antidumping_basis_is_cif(svc):
    _rule(svc, hs_code="8509.40", rate=0.10, duty_type="BASE", calc_order=100)
    _rule(svc, hs_code="8509.40", rate=0.30, duty_type="ANTIDUMPING", calc_order=300,
          basis="CUSTOMS_VALUE_PLUS_FREIGHT")
    res = svc["svc"].calculate(item_id=svc["item"].id, hs_code="8509.40",
                               declared_value=1000, freight=500, persist=False)
    # 反倾销 = (1000+500) × 30% = 450；关税 100
    assert res["duty_amount"] == pytest.approx(550.0)
    ad = next(b for b in res["breakdown"] if b["duty_type"] == "ANTIDUMPING")
    assert ad["base_amount"] == pytest.approx(1500.0)


def test_exemption_amount_and_exempt_flag(svc):
    _rule(svc, hs_code="8509.40", rate=0.10, exemption_amount=800)
    res = svc["svc"].calculate(item_id=svc["item"].id, hs_code="8509.40",
                               declared_value=500, persist=False)
    assert res["duty_amount"] == 0.0
    assert res["breakdown"][0]["exempted"] is True
    res2 = svc["svc"].calculate(item_id=svc["item"].id, hs_code="8509.40",
                                declared_value=1000, persist=False)
    assert res2["duty_amount"] == pytest.approx(100.0)


def test_quantity_based_duty_without_quantity_is_blank(svc):
    _rule(svc, hs_code="8509.40", amount_per_unit=2.0, basis="QUANTITY")
    res = svc["svc"].calculate(item_id=svc["item"].id, hs_code="8509.40",
                               declared_value=1000, persist=False)
    assert res["duty_amount"] == 0.0
    assert any("未提供" in (b.get("note") or "") for b in res["breakdown"])
    res2 = svc["svc"].calculate(item_id=svc["item"].id, hs_code="8509.40",
                                declared_value=1000, quantity=30, persist=False)
    assert res2["duty_amount"] == pytest.approx(60.0)


# ---------------------------------------------------------------- 留痕与隔离
def test_calculation_persisted_with_versions(svc):
    r = _rule(svc, hs_code="8509.40", rate=0.10)
    res = svc["svc"].calculate(item_id=svc["item"].id, hs_code="8509.40",
                               declared_value=1000, purchase_cost=500)
    assert res["calculation_id"]
    row = svc["db"].get(DutyCalculation, res["calculation_id"])
    assert row.status == "OK" and row.mode == "ACTUAL"
    assert row.rule_ids == [r.id]
    assert row.rule_version == f"{r.id}@v1"
    assert row.model_version == "duty-calc/1.0.0"
    assert row.landed_cost is not None


def test_forecast_mode_does_not_touch_actual(svc):
    _rule(svc, hs_code="8509.40", rate=0.10)
    a = svc["svc"].calculate(item_id=svc["item"].id, hs_code="8509.40",
                             declared_value=1000, mode="ACTUAL")
    f = svc["svc"].simulate(item_id=svc["item"].id, as_of=date(2027, 1, 1))
    assert a["calculation_id"] != f["calculation_id"]
    assert svc["svc"].latest(svc["item"].id, "ACTUAL").id == a["calculation_id"]
    assert svc["svc"].latest(svc["item"].id, "FORECAST").id == f["calculation_id"]
    assert "不写正式成本" in f["note"] or "不写正式成本快照" in f["note"]


def test_future_rule_not_applied_before_effective_date(svc):
    _rule(svc, hs_code="8509.40", rate=0.10)
    _rule(svc, hs_code="8509.40", rate=0.40, policy_title="D2 未来规则",
          effective_from=date(2027, 1, 1))
    now = svc["svc"].calculate(item_id=svc["item"].id, hs_code="8509.40",
                               declared_value=1000, as_of=date(2026, 11, 19), persist=False)
    future = svc["svc"].calculate(item_id=svc["item"].id, hs_code="8509.40",
                                  declared_value=1000, as_of=date(2027, 3, 1), persist=False)
    assert now["duty_amount"] == pytest.approx(100.0)
    # 未来生效后：旧规则被 approve_rule 置 EXPIRED，只剩 40%
    assert future["duty_amount"] == pytest.approx(400.0)


def test_customs_profile_fills_missing_fields(svc):
    _rule(svc, hs_code="8509.40", rate=0.10)
    svc["svc"].upsert_customs_profile({"item_id": svc["item"].id, "hs_code": "8509.40",
                                       "hs_source": "关务核定", "hs_confirmed": True,
                                       "origin_country": "CN", "dest_country": "US",
                                       "declared_value": 1200})
    res = svc["svc"].calculate(item_id=svc["item"].id, purchase_cost=700)
    assert res["hs_code"] == "8509.40" and res["origin_country"] == "CN"
    assert res["declared_value"] == pytest.approx(1200.0)
    assert res["duty_amount"] == pytest.approx(120.0)


def test_origin_country_mismatch_excludes_rule(svc):
    _rule(svc, hs_code="8509.40", rate=0.30, origin_country="VN")
    res = svc["svc"].calculate(item_id=svc["item"].id, hs_code="8509.40",
                               origin_country="CN", declared_value=1000, persist=False)
    assert res["status"] == "MANUAL_REVIEW"      # 中国原产不适用越南专属规则


def test_revoke_rule_removes_it_from_calculation(svc):
    r = _rule(svc, hs_code="8509.40", rate=0.10)
    with pytest.raises(ValueError):
        svc["svc"].revoke_rule(r.id, note="")     # 必须填原因
    svc["svc"].revoke_rule(r.id, note="政策被更正")
    res = svc["svc"].calculate(item_id=svc["item"].id, hs_code="8509.40",
                               declared_value=1000, persist=False)
    assert res["status"] == "MANUAL_REVIEW" and res["duty_amount"] is None
