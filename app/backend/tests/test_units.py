"""纯函数单测：SQL 守卫、计算器、预测指标。"""
import pytest

from app.agents.business_intelligence.sql_guard import validate_sql
from app.agents.product_selection.calculators import ProfitInput, calculate_profit, calculate_score
from app.agents.replenishment.calculators import ReplenishmentInputs, calculate, suggested_quantity
from app.agents.sales_forecast import models as fm


# ---------- SQL 安全校验 ----------
def test_sql_guard_blocks_dml():
    for bad in ["DELETE FROM orders", "UPDATE orders SET total_amount=0", "DROP TABLE orders",
                "INSERT INTO orders VALUES (1)", "SELECT 1; DROP TABLE orders"]:
        assert validate_sql(bad, 1).is_valid is False


def test_sql_guard_blocks_unknown_table():
    res = validate_sql("SELECT * FROM users WHERE org_id = 1", 1)
    assert res.is_valid is False and "not allowed" in res.error


def test_sql_guard_blocks_dangerous_function():
    assert validate_sql("SELECT pg_read_file('/etc/passwd') FROM orders WHERE org_id = 1", 1).is_valid is False


def test_sql_guard_injects_org_and_limit():
    res = validate_sql("SELECT id FROM orders", 7)
    assert res.is_valid
    assert "org_id = 7" in res.sql and res.sql.upper().endswith("LIMIT 200")


def test_sql_guard_keeps_explicit_filter():
    sql = "SELECT id FROM orders WHERE org_id = :org_id AND status = 'PAID' LIMIT 5"
    res = validate_sql(sql, 3)
    assert res.is_valid and res.sql.count("LIMIT") == 1


# ---------- 利润 / 打分 ----------
def test_profit_unknown_cost():
    out = calculate_profit(ProfitInput(net_revenue=1000, unit_cost=None, units_sold=10))
    assert out["cost_known"] is False and out["gross_profit"] is None and out["warning"]


def test_profit_known_cost():
    out = calculate_profit(ProfitInput(net_revenue=1000, unit_cost=20, units_sold=10,
                                       platform_fee_rate=0.1, logistics_cost=50))
    assert out["gross_profit"] == 800
    assert out["total_cost"] == pytest.approx(200 + 100 + 50)
    assert out["operating_profit"] == pytest.approx(650)


def test_score_missing_dimensions_disclosed():
    s = calculate_score(net_sales_qty=10, net_revenue=100, competition_index=None,
                        trend_score=80, gross_margin=None)
    assert s["breakdown"]["competition"]["score"] is None
    assert s["coverage"] < 1.0
    assert 0 <= s["total_score"] <= 100


def test_score_weights_configurable():
    a = calculate_score(net_sales_qty=1, net_revenue=1, competition_index=0.2, trend_score=90,
                        gross_margin=0.4)
    b = calculate_score(net_sales_qty=1, net_revenue=1, competition_index=0.2, trend_score=90,
                        gross_margin=0.4, weights={"market_trend": 1.0, "competition": 0.0, "profit": 0.0})
    assert a["total_score"] != b["total_score"]


# ---------- 补货 ----------
def test_replenishment_formula():
    inp = ReplenishmentInputs(on_hand=100, in_transit=20, committed=10, daily_demand=10,
                              lead_time_days=20, unit_cost=5, logistics_cost_per_unit=1,
                              moq=50, safety_days=7)
    out = calculate(inp)
    # target = 10*(20+0)+70 = 270 ；可用 90 ；缺口 = 270-90-20 = 160 -> 按 MOQ 50 向上取整 => 200
    assert out["safety_stock"] == 70
    assert out["target_stock"] == 270
    assert out["suggested_qty"] == 200
    assert out["suggested_amount"] == 200 * 6


def test_replenishment_no_gap():
    inp = ReplenishmentInputs(on_hand=1000, in_transit=0, committed=0, daily_demand=1,
                              lead_time_days=10, unit_cost=5, moq=10, safety_days=7)
    assert suggested_quantity(inp) == 0


def test_replenishment_zero_demand():
    inp = ReplenishmentInputs(on_hand=0, in_transit=0, committed=0, daily_demand=0,
                              lead_time_days=10, unit_cost=5, moq=10)
    assert suggested_quantity(inp) == 0


# ---------- 预测 ----------
def test_moving_average():
    preds = fm.moving_average([1, 2, 3, 4, 5], 3, window=5)
    assert preds == [3.0, 3.0, 3.0]


def test_exp_smoothing_non_negative():
    preds = fm.exp_smoothing([0, 0, 5, 0, 0], 2, alpha=0.5)
    assert all(p >= 0 for p in preds)


def test_croston_intermittent():
    preds = fm.croston([0, 0, 5, 0, 0, 0, 3, 0], 2)
    assert len(preds) == 2 and all(p >= 0 for p in preds)


def test_evaluate_metrics():
    ev = fm.evaluate([10, 20, 30], [12, 18, 33])
    assert ev["mae"] == pytest.approx(7 / 3, abs=1e-3)
    assert ev["wape"] == pytest.approx(7 / 60 * 100, abs=1e-2)
    assert ev["sample_size"] == 3


def test_lightgbm_is_now_implemented_and_prophet_still_fails_loudly():
    # 阶段四之后 LightGBM 有真实实现（依赖已安装），不再是「未实现」占位
    preds = fm.predict("LIGHTGBM", [5.0, 6.0, 4.0] * 20, 7, {})
    assert len(preds) == 7 and all(p >= 0 for p in preds)
    # 可选依赖缺失时必须显式失败，禁止静默降级
    with pytest.raises(RuntimeError):
        fm.predict("PROPHET", [1] * 30, 7, {})


# ---------- 意图识别 ----------
def test_intent_mapping():
    from app.agents.business_intelligence.service import BusinessIntelligenceService
    svc = BusinessIntelligenceService.__new__(BusinessIntelligenceService)  # 无需数据库
    cases = {
        "今天的销售额是多少？": "SALES_SUMMARY",
        "最近30天销量最高的商品有哪些？": "TOP_PRODUCTS",
        "哪个平台订单量最高？": "PLATFORM_COMPARE",
        "最近30天哪个平台销售额最高？": "PLATFORM_COMPARE",
        "哪些SKU库存不足？": "LOW_STOCK",
        "最近一周销售趋势如何？": "SALES_TREND",
        "最近30天哪些商品利润最低？": "PROFIT_ANALYSIS",
        "现在有多少库存汇总？": "INVENTORY_SUMMARY",
    }
    for question, expected in cases.items():
        parsed = svc.parse_question(question)
        got = svc.recognize_intent(parsed)["intent"]
        assert got == expected, f"{question} -> {got}, expected {expected}"


def test_time_range_parsing():
    from app.agents.business_intelligence.service import BusinessIntelligenceService
    svc = BusinessIntelligenceService.__new__(BusinessIntelligenceService)
    assert svc.parse_question("今天销售额")["time_range"]["label"] == "今天"
    assert svc.parse_question("最近7天销售额")["time_range"]["days"] == 7
    assert svc.parse_question("最近30天销售额")["time_range"]["days"] == 30
    assert svc.parse_question("最近45天销售额")["time_range"]["days"] == 45
