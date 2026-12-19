"""选品利润测算单测：口径、缺项、门槛判定（PR-01~03 / LG-01~04）。"""
import pytest

from app.agents.product_selection.pricing import CostInput, compute_cost


def fbm(**kw):
    base = dict(mode="FBM", selling_price=100.0, price_currency="USD", cost_currency="CNY",
                fx_rate=7.15, unit_cost=300.0, first_leg=40.0, last_leg=120.0,
                platform_fee_rate=0.15, ad_plan="NONE")
    base.update(kw)
    return CostInput(**base)


def test_fbm_total_and_margin():
    """需求示例：售价 100，扣完成本剩 30 → 净利率 30%。"""
    # 成本合计 300+40+120=460 CNY ÷ 7.15 = 64.34 USD；抽点 15 USD → 总成本 79.34
    r = compute_cost(fbm())
    assert r["total_cost"] == pytest.approx(79.34, abs=0.01)
    assert r["margin"] == pytest.approx(0.2066, abs=0.001)
    assert r["passes_threshold"] is False


def test_fbm_meets_threshold():
    r = compute_cost(fbm(selling_price=120.0, unit_cost=280.0, first_leg=30.0, last_leg=90.0))
    assert r["passes_threshold"] is True
    assert r["margin"] >= 0.30


def test_missing_input_gives_no_conclusion():
    """缺尾程运费：不允许按 0 计算后宣布达标。"""
    r = compute_cost(fbm(last_leg=None))
    assert r["status"] == "PENDING"
    assert r["passes_threshold"] is None
    assert r["margin"] is None
    assert "last_leg" in r["missing_inputs"]
    assert r["disclaimer"]


def test_missing_fx_blocks_conversion():
    r = compute_cost(fbm(fx_rate=None))
    assert "fx_rate" in r["missing_inputs"]
    assert r["passes_threshold"] is None


def test_fba_requires_ad_plan():
    base = dict(mode="FBA", selling_price=100.0, fx_rate=7.15, unit_cost=300.0, first_leg=40.0,
                fulfillment_fee=5.0, storage_share=14.0, platform_fee_rate=0.15)
    r = compute_cost(CostInput(ad_plan=None, **base))
    assert "ad_plan" in r["missing_inputs"]
    assert r["passes_threshold"] is None

    r2 = compute_cost(CostInput(ad_plan="NONE", **base))
    assert r2["passes_threshold"] is not None
    ad = next(p for p in r2["parts"] if p["key"] == "ad_reserve")
    assert ad["converted"] == 0.0


def test_fba_ad_reserve_is_ten_percent_of_price():
    r = compute_cost(CostInput(mode="FBA", selling_price=100.0, fx_rate=7.15, unit_cost=300.0,
                               first_leg=40.0, fulfillment_fee=5.0, storage_share=14.0,
                               platform_fee_rate=0.15, ad_plan="RESERVE_10PCT"))
    ad = next(p for p in r["parts"] if p["key"] == "ad_reserve")
    assert ad["converted"] == pytest.approx(10.0)


def test_fba_has_no_last_leg_item():
    r = compute_cost(CostInput(mode="FBA", selling_price=100.0, fx_rate=7.15, unit_cost=300.0,
                               first_leg=40.0, fulfillment_fee=5.0, storage_share=14.0,
                               platform_fee_rate=0.15, ad_plan="NONE"))
    keys = [p["key"] for p in r["parts"]]
    assert "last_leg" not in keys
    assert {"fulfillment_fee", "storage_share", "ad_reserve"} <= set(keys)
    assert r["transit_days_max"] == 90


def test_transit_days_by_mode():
    assert compute_cost(fbm())["transit_days_max"] == 30


def test_unknown_mode_rejected():
    with pytest.raises(ValueError):
        compute_cost(fbm(mode="SELF_SHIP"))


def test_test_data_flag_propagates():
    r = compute_cost(fbm(contains_test_data=True, test_fields=["unit_cost"]))
    assert r["contains_test_data"] is True
    assert r["test_fields"] == ["unit_cost"]


def test_threshold_is_configurable():
    r = compute_cost(fbm(threshold=0.15))
    assert r["threshold"] == 0.15
    assert r["passes_threshold"] is True
