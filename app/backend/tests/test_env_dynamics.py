"""动态经营环境与选品策略 —— 纯逻辑单测（不连数据库）。

覆盖三处最容易「看起来对、其实错」的地方：
1. 报告抽取：整柜价不能被当成单件成本、关税要按税率绝对值、事实/预测要分开；
2. 参数口径：可信度闸门、预测只进旁路、范围匹配（站点/类目/渠道/ASIN）；
3. 评分与模拟：分项缺失不填 0、硬性门槛优先于综合分、模拟标注 SIMULATED。
"""
from __future__ import annotations

from datetime import date

from app.agents.product_selection.env_agent import (classify_claim, credibility_for,
                                                    extract_events)
from app.agents.product_selection.pricing import CostInput
from app.agents.product_selection.strategy import (DEFAULT_WEIGHTS, monte_carlo, score_item,
                                                   simulate)
from app.services.cost_parameter_service import (_scope_matches, scope_sig)


# ---------------------------------------------------------------- 抽取
LOGISTICS_TEXT = ("马士基 2026 年 11 月太平洋航线报价公告正式发布。"
                  "自 2026 年 11 月 15 日起，中国至美西 40HQ 海运费由 1850 美元上调至 2050 美元，"
                  "涨幅 10.8%，适用于美国站头程海运。")


def test_extract_logistics_event_pct_and_no_absolute_leak():
    events = extract_events(LOGISTICS_TEXT, "LOGISTICS_QUOTE", 0.82)
    ev = next(e for e in events if e["suggested_param_key"] == "first_leg")
    assert ev["event_type"] == "LOGISTICS_RATE"
    assert ev["claim_type"] == "FACT"
    assert abs(ev["change_pct"] - 0.1081) < 0.001
    # 1850 是整柜报价，只能留痕，不能当单件头程
    assert ev["structured_payload"]["value_semantics"] == "PCT"
    assert ev["structured_payload"]["quoted_amount_info_only"] is True


def test_extract_tariff_uses_absolute_rate():
    text = ("美国贸易代表办公室公告：自 2026 年 12 月 1 日起，对原产于中国的部分家居用品加征 301 关税，"
            "税率由 7.5% 上调至 25%，提高 17.5 个百分点，适用范围为美国站 Home & Kitchen 类目。")
    ev = next(e for e in extract_events(text, "POLICY", 0.92) if e["event_type"] == "TARIFF")
    assert ev["structured_payload"]["value_semantics"] == "ABS_RATE"
    assert ev["change_value"] == 0.25          # 新税率绝对值
    assert ev["apply_markets"] == ["US"]
    assert "Home & Kitchen" in ev["apply_categories"]
    assert ev["effective_from"] == date(2026, 12, 1)


def test_claim_classification_separates_fact_forecast_unverified():
    assert classify_claim("官方公告：自 2026 年 12 月 1 日起正式执行")[0] == "FACT"
    assert classify_claim("研报预测海运费可能下降 15%")[0] == "FORECAST"
    assert classify_claim("据传部分货代将上调尾程派送费")[0] == "UNVERIFIED"
    # 没有任何判定线索时按未证实处理，不默认当事实
    assert classify_claim("海运费上调 8%")[0] == "UNVERIFIED"


def test_credibility_penalises_forecast_and_unverified():
    fact, _ = credibility_for("POLICY", None, "FACT", True)
    forecast, _ = credibility_for("POLICY", None, "FORECAST", False)
    unverified, _ = credibility_for("POLICY", None, "UNVERIFIED", False)
    assert fact > forecast > unverified
    assert 0 <= unverified <= 0.95


def test_channel_is_fulfillment_not_transport_mode():
    ev = next(e for e in extract_events(LOGISTICS_TEXT, "LOGISTICS_QUOTE", 0.82)
              if e["suggested_param_key"] == "first_leg")
    # 海运是运输方式，不能塞进 fulfillment 渠道去匹配 FBA/FBM
    assert "SEA" not in (ev["apply_channels"] or [])
    assert ev["structured_payload"]["transport_mode"] == "SEA"


# ---------------------------------------------------------------- 参数口径
class _Item:
    id = 1
    asin = "B071B822"
    title = "硅胶折叠沥水篮"
    market = "US"
    fulfillment = "FBM"
    category = "Home & Kitchen"


def test_scope_matching_rejects_other_market_and_channel():
    assert _scope_matches({"market": "US"}, _Item)
    assert _scope_matches({"category": "Home & Kitchen"}, _Item)
    assert not _scope_matches({"market": "EU"}, _Item)
    assert not _scope_matches({"channel": "SEA"}, _Item)     # SEA 不是发货模式
    assert not _scope_matches({"asin": "B000000"}, _Item)


def test_scope_sig_includes_asin():
    assert scope_sig("unit_cost", None, "US", "Home & Kitchen", "FBM", None, asin="B071B822") \
        != scope_sig("unit_cost", None, "US", "Home & Kitchen", "FBM", None)


class _Event:
    def __init__(self, claim_type="FACT", cross_verified=True, credibility=0.9):
        self.claim_type = claim_type
        self.cross_verified = cross_verified
        self.credibility = credibility


def test_value_type_gate():
    from app.services.cost_parameter_service import CostParameterService as S
    assert S.decide_value_type(_Event()) == "ACTUAL"
    assert S.decide_value_type(_Event(claim_type="FORECAST")) == "FORECAST"
    assert S.decide_value_type(_Event(cross_verified=False)) == "FORECAST"
    assert S.decide_value_type(_Event(credibility=0.5)) == "FORECAST"
    reason = S.blocked_reason(_Event(claim_type="FORECAST"), "FORECAST")
    assert "不得覆盖正式成本参数" in reason


# ---------------------------------------------------------------- 评分与模拟
def _cost(margin=0.4, missing=None):
    class _M:
        pass
    m = _M()
    m.margin = margin
    m.missing_inputs = missing or []
    return m


def test_score_missing_dimension_blocks_composite():
    item = _Item()
    item.monthly_bought_low = 500
    item.monthly_bought_high = 1000
    item.rank = 12000
    item.variant_role = "STANDALONE"
    item.variant_confirmed = True
    res = score_item(item, offers=[], risks=[], cost_model=_cost(), weights=DEFAULT_WEIGHTS)
    assert res["dimensions"]["supply"]["score"] is None
    assert res["dimensions"]["compliance"]["score"] is None
    assert res["composite"] is None            # 不给结论，而不是按 0 算
    assert "缺失" in res["composite_note"]


def test_low_margin_blocks_even_with_high_scores():
    item = _Item()
    item.monthly_bought_low = 900
    item.monthly_bought_high = 1200
    item.rank = 1500
    item.variant_role = "STANDALONE"
    item.variant_confirmed = True

    class _Offer:
        spec_matched = True
        lead_time_days = 12
        moq = 100

    class _Risk:
        conclusion = "CLEAR"
        similarity_level = "NONE"

    res = score_item(item, offers=[_Offer()], risks=[_Risk()], cost_model=_cost(margin=0.22))
    assert res["composite"] is not None
    assert res["verdict"] == "BLOCKED"
    assert any("评分不得绕过利润门槛" in b for b in res["blocked_by"])


def _base_inputs(**kw):
    data = dict(mode="FBM", selling_price=24.99, price_currency="USD", cost_currency="CNY",
                fx_rate=7.15, unit_cost=37.0, first_leg=22.0, last_leg=27.8,
                ad_plan="NONE", ad_reserve=0.0, platform_fee_rate=0.15, threshold=0.30)
    data.update(kw)
    return CostInput(**data)


def test_simulate_four_scenarios_and_breakeven():
    out = simulate(_base_inputs())
    # D5：四情景规范名为 BASELINE（老名称 NORMAL 由 simulate 内部映射为 BASELINE）
    assert set(out["results"]) == {"BASELINE", "OPTIMISTIC", "PESSIMISTIC", "EXTREME"}
    assert out["value_type"] == "SIMULATED"
    assert out["results"]["OPTIMISTIC"]["margin"] > out["results"]["EXTREME"]["margin"]
    assert out["results"]["BASELINE"]["breakeven_price"] is not None
    assert "不是真实经营结果" in out["uncertainty"]


def test_simulate_reports_missing_inputs_instead_of_zero():
    out = simulate(_base_inputs(last_leg=None))
    normal = out["results"]["BASELINE"]
    assert normal["margin"] is None
    assert "last_leg" in normal["missing_inputs"]
    assert normal["passes_threshold"] is None


def test_monte_carlo_is_deterministic_and_labelled():
    a = monte_carlo(_base_inputs(), iterations=200, seed=7)
    b = monte_carlo(_base_inputs(), iterations=200, seed=7)
    assert a["margin_p50"] == b["margin_p50"]
    assert a["value_type"] == "SIMULATED"
    assert a["margin_p10"] <= a["margin_p50"] <= a["margin_p90"]
    assert 0 <= a["prob_below_threshold"] <= 1
    assert "非真实分布拟合" in a["note"] or "不代表真实经营概率" in a["note"]
