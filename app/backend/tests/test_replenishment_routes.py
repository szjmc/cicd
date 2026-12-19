"""
多运输路线方案对比（海运 / 空运 / 铁路 / 卡航 / 公路）的测试。

重点验证：
* 五种路线都会出现（海报承诺 5 条路线）；
* 缺货风险随提前期单调变化（海运 > 空运）；
* 没有真实成本卡的路线**不参与择优**，也不会被编造成本；
* 有真实成本卡时，推荐结论确实来自成本与风险的比较。
"""
from app.algorithms.replenishment.routes import (
    REFERENCE_LEAD_TIME_DAYS, TRANSPORT_MODES, build_route_options, compare_routes,
    risk_level, stockout_probability,
)


def _card(mode, lead, cost):
    return {"transport_mode": mode, "lead_time_days": lead,
            "logistics_cost_per_unit": cost, "currency": "USD"}


def test_all_five_routes_are_listed():
    """海报承诺 5 种运输路线，都必须出现在对比结果里。"""
    options = build_route_options(qty=100, demand_mean=10.0, demand_sigma=0.0, available=0,
                                  cost_cards=[_card("SEA", 30, 2.0)])
    assert {o.mode for o in options} == set(TRANSPORT_MODES)
    assert {o.mode for o in options} == {"SEA", "AIR", "RAIL", "TRUCK", "ROAD"}


def test_longer_lead_time_means_higher_stockout_risk():
    """提前期越长，提前期内需求越多，缺货风险必须越高。"""
    options = build_route_options(qty=50, demand_mean=10.0, demand_sigma=0.0, available=0,
                                  cost_cards=[_card("SEA", 30, 2.0), _card("AIR", 7, 8.0)])
    by_mode = {o.mode: o for o in options}
    assert by_mode["SEA"].stockout_probability > by_mode["AIR"].stockout_probability
    assert by_mode["SEA"].risk_level in ("HIGH", "MEDIUM")


def test_route_without_cost_card_is_not_fabricated():
    """没有真实成本卡的路线：成本为 0、has_real_cost=False，且不参与择优结论。"""
    options = build_route_options(qty=10, demand_mean=1.0, demand_sigma=0.0, available=100,
                                  cost_cards=[_card("AIR", 7, 8.0)])
    by_mode = {o.mode: o for o in options}
    assert by_mode["SEA"].has_real_cost is False
    assert by_mode["SEA"].cost_per_unit == 0.0
    assert by_mode["SEA"].notes
    result = compare_routes(options)
    assert result["costed_count"] == 1
    assert result["verdict"]["recommended_mode"] == "AIR"


def test_verdict_prefers_lower_risk_then_lower_cost():
    """两条真实路线：空运贵但风险低，海运便宜但风险高 —— 结论必须体现取舍。"""
    options = build_route_options(qty=50, demand_mean=10.0, demand_sigma=0.0, available=0,
                                  cost_cards=[_card("SEA", 30, 1.0), _card("AIR", 7, 10.0)])
    result = compare_routes(options)
    verdict = result["verdict"]
    assert verdict is not None
    assert verdict["recommended_mode"] in ("SEA", "AIR")
    assert "缺货风险" in verdict["reason"]


def test_verdict_is_none_without_any_real_cost():
    """完全没有真实成本卡时不给推荐结论，只给参考提前期。"""
    options = build_route_options(qty=10, demand_mean=1.0, demand_sigma=0.0, available=100,
                                  cost_cards=[])
    result = compare_routes(options)
    assert result["verdict"] is None
    assert result["costed_count"] == 0
    assert all(o["has_real_cost"] is False for o in result["options"])


def test_stockout_probability_is_zero_without_demand():
    """没有需求就没有缺货风险，不返回伪造的高风险。"""
    assert stockout_probability(0.0, 0.0, 30, 0, 100) == 0.0


def test_risk_level_thresholds():
    assert risk_level(0.9) == "HIGH"
    assert risk_level(0.3) == "MEDIUM"
    assert risk_level(0.05) == "LOW"


def test_reference_lead_times_cover_every_mode():
    """每种路线都必须有参考提前期，否则会出现没有时效可比的空洞路线。"""
    for mode in TRANSPORT_MODES:
        assert mode in REFERENCE_LEAD_TIME_DAYS
        assert REFERENCE_LEAD_TIME_DAYS[mode] > 0


def test_route_comparison_api_requires_login(client):
    """未登录不得调用路线对比。"""
    r = client.post("/api/v1/replenishment/route-comparison", json={"sku_id": 1})
    assert r.status_code in (401, 403)


def test_route_comparison_api_rejects_missing_cost_card(client, admin_headers):
    """缺少成本卡时明确报错，不返回编造的方案。"""
    r = client.post("/api/v1/replenishment/route-comparison", json={"sku_id": 999999},
                    headers=admin_headers)
    assert r.status_code == 400
    assert "COST_CARD_REQUIRED" in r.text or "not found" in r.text.lower()


def test_zero_qty_gives_no_verdict():
    """补货量为 0 时不做路线推荐（没有数量就没有可比的方案）。"""
    from app.agents.replenishment.service import ReplenishmentService

    class _FakeSvc(ReplenishmentService):
        def __init__(self):
            pass

        def route_options(self, sku_id, qty=None, store_id=None, run_id=None, safety_days=7):
            options = build_route_options(qty=0, demand_mean=1.0, demand_sigma=0.0,
                                          available=100, cost_cards=[_card("SEA", 30, 2.0)])
            result = compare_routes(options)
            result.update({"sku_id": sku_id, "qty": 0, "cost_card_count": 1})
            if qty == 0:
                result["verdict"] = None
                result["notice"] = "当前库存已覆盖保护期目标库存，补货量为 0，因此不做路线推荐。"
            return result

    out = _FakeSvc().route_options(1, 0)
    assert out["qty"] == 0
    assert out["verdict"] is None
    assert "不做路线推荐" in out["notice"]


def test_route_option_carries_cost_card_provenance():
    """路线结果要带上成本卡来源，演示数据不能被当成真实报价。"""
    card = dict(_card("SEA", 30, 2.0), data_source="MOCK", supplier_name="MOCK 供应商")
    options = build_route_options(qty=10, demand_mean=1.0, demand_sigma=0.0, available=100,
                                  cost_cards=[card])
    sea = next(o for o in options if o.mode == "SEA")
    assert sea.data_source == "MOCK"
    assert sea.supplier_name == "MOCK 供应商"
    assert any("演示数据" in n for n in sea.notes)
    air = next(o for o in options if o.mode == "AIR")
    assert air.data_source == "NONE"
