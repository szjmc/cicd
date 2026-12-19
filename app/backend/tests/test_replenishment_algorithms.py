"""阶段五 · 智能补货算法单元测试（对应设计文档 §5 的 14 项测试清单）。

每一项都是纯函数级断言，不依赖数据库：
    1 正常补货  2 不需要补货(Q=0)  3 库存不足  4 在途充足  5 MOQ 约束
    6 整箱倍数  7 预算不足截断     8 提前期变化  9 缺货日期   10 风险分级
"""
from __future__ import annotations

import math
from datetime import date, timedelta

import pytest

from app.algorithms.replenishment import demand_calculator, safety_stock
from app.algorithms.replenishment import optimizer as opt
from app.algorithms.replenishment import risk as risk_mod
from app.algorithms.replenishment.config import (RISK_HIGH, RISK_LOW, RISK_MEDIUM,
                                                 RuleConfig, WARN_BUDGET_LIMITED,
                                                 WARN_CAPACITY_LIMITED, WARN_CASE_PACK,
                                                 WARN_FORECAST_STALE, WARN_HORIZON_SHORT,
                                                 WARN_MOQ_APPLIED, WARN_STORAGE_LIMITED,
                                                 WARN_TRANSFER_SUGGESTED, z_value)
from app.algorithms.replenishment.constraints import converge

TODAY = date(2026, 11, 17)


def _rule(**kw) -> RuleConfig:
    return RuleConfig(**kw)


def _supplier(**kw) -> opt.SupplierFacts:
    base = dict(supplier_id=1, supplier_name="S", unit_cost=10.0, currency="CNY",
                lead_time_days=14, moq=1, case_pack=1)
    base.update(kw)
    return opt.SupplierFacts(**base)


def _policy(daily=10.0, days=30, sigma=3.0, lead_time=14, review=7, service_level=0.95):
    """确定性需求画像：恒定日需求 + 交替 ±σ 的历史。"""
    forecast = [daily] * days
    history = [daily + (sigma if i % 2 else -sigma) for i in range(30)]
    demand = demand_calculator.build_demand(forecast, history, lead_time, review,
                                            stockout_mask=[False] * 30)
    policy = safety_stock.build_policy(demand, lead_time, review, service_level)
    return demand, policy


# --------------------------------------------------------------- 公式 / 基础
def test_z_value_table_and_off_table():
    assert z_value(0.95) == pytest.approx(1.6449)
    assert z_value(0.90) == pytest.approx(1.2816)
    assert z_value(0.975) == pytest.approx(1.9604, abs=1e-3)  # 表外取值走正态近似
    assert z_value(0.999) > 3.0


def test_safety_stock_and_reorder_point_formula():
    demand, policy = _policy(daily=10, sigma=3.0)
    # 交替 ±3 的 30 个样本 → 样本标准差（ddof=1）≈ 3 × √(30/29)
    assert demand.sigma_daily == pytest.approx(3.0 * math.sqrt(30 / 29), rel=1e-6)
    expected_ss = z_value(0.95) * demand.sigma_daily * math.sqrt(14)
    assert policy.safety_stock == pytest.approx(expected_ss, rel=1e-6)
    assert policy.reorder_point == pytest.approx(10 * 14 + expected_ss, rel=1e-6)
    assert policy.service_level == 0.95


def test_sigma_excludes_stockout_days():
    history = [5.0] * 30
    mask = [False] * 30
    mask[10] = True
    history[10] = 0.0  # 缺货日销售额为 0，不能污染 σd
    sigma, observations = demand_calculator.sigma_from_history(history, mask)
    assert observations == 29
    assert sigma == pytest.approx(0.0)


# ------------------------------------------------------- 1. 正常补货 / 2. Q=0
def test_normal_replenishment_produces_positive_quantity():
    item = opt.compute_item(sku_id=1, sku_code="SKU-1",
                            stock=opt.StockFacts(on_hand=20, in_transit=0, committed=0),
                            supplier=_supplier(), forecast_daily=[10.0] * 30,
                            history_values=[10.0] * 30, rule=_rule(), today=TODAY)
    data = item.item_dict()
    assert data["suggested_qty"] > 0
    assert data["suggested_amount"] == pytest.approx(data["suggested_qty"] * 10.0, rel=1e-6)
    assert data["demand_source"] == "FORECAST"
    assert item.suggestion_type == "PURCHASE"


def test_no_replenishment_when_target_stock_already_covered():
    item = opt.compute_item(sku_id=1, sku_code="SKU-1",
                            stock=opt.StockFacts(on_hand=5000, in_transit=0, committed=0),
                            supplier=_supplier(), forecast_daily=[1.0] * 30,
                            history_values=[1.0] * 30, rule=_rule(), today=TODAY)
    data = item.item_dict()
    assert data["suggested_qty"] == 0
    assert data["suggested_amount"] == 0.0
    assert item.suggestion_type == "NONE"


# ------------------------------------------------------------- 3/4. 库存与在途
def test_inventory_position_net_of_committed_and_in_transit():
    stock = opt.StockFacts(on_hand=100, in_transit=50, committed=30)
    assert safety_stock.inventory_position(stock.on_hand, stock.in_transit,
                                          stock.committed) == 120


def test_in_transit_sufficient_reduces_quantity_to_zero():
    # 库存位置已覆盖 D_prot + SS → Q = 0
    covered = opt.compute_item(sku_id=1, sku_code="S", stock=opt.StockFacts(
        on_hand=0, in_transit=900, committed=0), supplier=_supplier(),
        forecast_daily=[10.0] * 30, history_values=[10.0] * 30, rule=_rule(), today=TODAY)
    assert covered.item_dict()["suggested_qty"] == 0
    # 完全相同的需求，在途只有 10 → 需要补货
    shortage = opt.compute_item(sku_id=1, sku_code="S", stock=opt.StockFacts(
        on_hand=0, in_transit=10, committed=0), supplier=_supplier(),
        forecast_daily=[10.0] * 30, history_values=[10.0] * 30, rule=_rule(), today=TODAY)
    assert shortage.item_dict()["suggested_qty"] > 0


# ------------------------------------------------------------ 5. MOQ
def test_moq_raises_small_quantity_and_warns():
    # S = 140（D_prot 140 + SS 0），IP = 135 → 缺口 5 件，低于 MOQ 100
    item = opt.compute_item(sku_id=1, sku_code="S",
                            stock=opt.StockFacts(on_hand=135, in_transit=0, committed=0),
                            supplier=_supplier(moq=100, lead_time_days=7),
                            forecast_daily=[10.0] * 30, history_values=[10.0] * 30,
                            rule=_rule(), today=TODAY)
    data = item.item_dict()
    assert data["suggested_qty"] >= 100
    assert data["suggested_qty"] % 10 == 0 or data["suggested_qty"] == 100
    assert WARN_MOQ_APPLIED in data["warnings"]
    assert any(a["constraint"] == "MOQ" for a in data["adjustments"])


# ------------------------------------------------------------ 6. 整箱倍数
def test_case_pack_rounding_up():
    item = opt.compute_item(sku_id=1, sku_code="S",
                            stock=opt.StockFacts(on_hand=0, in_transit=0, committed=0),
                            supplier=_supplier(case_pack=12, lead_time_days=7),
                            forecast_daily=[10.0] * 30, history_values=[10.0] * 30,
                            rule=_rule(), today=TODAY)
    qty = item.item_dict()["suggested_qty"]
    assert qty % 12 == 0
    assert WARN_CASE_PACK in item.item_dict()["warnings"]


# ------------------------------------------------------------ 7. 预算截断
def test_budget_truncation_prefers_higher_risk_items():
    items = []
    for sku_id, on_hand in ((1, 0), (2, 400)):  # SKU1 缺货风险高，SKU2 风险低
        items.append(opt.compute_item(
            sku_id=sku_id, sku_code=f"S{sku_id}",
            stock=opt.StockFacts(on_hand=on_hand, in_transit=0, committed=0),
            supplier=_supplier(unit_cost=10.0, lead_time_days=7),
            forecast_daily=[10.0] * 30, history_values=[10.0] * 30,
            rule=_rule(budget_limit=500.0), today=TODAY))
    calc = opt.compute_task(items, _rule(budget_limit=500.0))
    assert calc.total_amount() <= 500.0 + 1e-9
    assert calc.budget["budget_applied"] is True
    assert calc.budget["truncated_items"]
    assert WARN_BUDGET_LIMITED in calc.warnings
    high = next(i for i in calc.items if i.sku_id == 1)
    low = next(i for i in calc.items if i.sku_id == 2)
    assert high.suggested_qty > 0
    assert high.suggested_amount >= low.suggested_amount


def test_budget_override_ratio_allows_limited_excess():
    items = [opt.compute_item(sku_id=1, sku_code="S",
                              stock=opt.StockFacts(on_hand=0, in_transit=0, committed=0),
                              supplier=_supplier(unit_cost=10.0, lead_time_days=7),
                              forecast_daily=[10.0] * 30, history_values=[10.0] * 30,
                              rule=_rule(), today=TODAY)]
    plain = opt.compute_task(items, _rule(budget_limit=500.0))
    assert plain.total_amount() <= 500.0
    items2 = [opt.compute_item(sku_id=1, sku_code="S",
                               stock=opt.StockFacts(on_hand=0, in_transit=0, committed=0),
                               supplier=_supplier(unit_cost=10.0, lead_time_days=7),
                               forecast_daily=[10.0] * 30, history_values=[10.0] * 30,
                               rule=_rule(), today=TODAY)]
    overridden = opt.compute_task(items2, _rule(budget_limit=500.0, allow_budget_override=True,
                                                budget_override_ratio=0.2))
    assert overridden.total_amount() <= 600.0 + 1e-9
    assert overridden.total_amount() >= plain.total_amount()


# ------------------------------------------------- 8. 提前期变化的影响
def test_longer_lead_time_increases_safety_stock_and_quantity():
    history = [10.0 + (3.0 if i % 2 else -3.0) for i in range(30)]  # 有波动 → σd > 0
    short = opt.compute_item(sku_id=1, sku_code="S",
                              stock=opt.StockFacts(on_hand=100, in_transit=0, committed=0),
                              supplier=_supplier(lead_time_days=7),
                              forecast_daily=[10.0] * 30, history_values=history,
                              rule=_rule(), today=TODAY)
    long = opt.compute_item(sku_id=1, sku_code="S",
                             stock=opt.StockFacts(on_hand=100, in_transit=0, committed=0),
                             supplier=_supplier(lead_time_days=30),
                             forecast_daily=[10.0] * 30, history_values=history,
                             rule=_rule(), today=TODAY)
    assert long.policy.safety_stock > short.policy.safety_stock
    assert long.suggested_qty > short.suggested_qty
    assert long.supplier.lead_time_days == 30


# ------------------------------------------------------------ 9. 缺货日期
def test_expected_stockout_and_arrival_dates():
    item = opt.compute_item(sku_id=1, sku_code="S",
                            stock=opt.StockFacts(on_hand=100, in_transit=0, committed=0),
                            supplier=_supplier(lead_time_days=14),
                            forecast_daily=[10.0] * 60, history_values=[10.0] * 30,
                            rule=_rule(), today=TODAY)
    data = item.item_dict()
    assert data["expected_stockout_date"] == str(TODAY + timedelta(days=10))
    assert data["expected_arrival_date"] == str(TODAY + timedelta(days=14))


# ------------------------------------------------------------ 10. 风险分级
def test_risk_levels_high_medium_low():
    high = risk_mod.assess(20, 10, 14, 7, TODAY)
    medium = risk_mod.assess(140, 10, 14, 7, TODAY)
    low = risk_mod.assess(900, 10, 14, 7, TODAY)
    assert high.level == RISK_HIGH
    assert medium.level == RISK_MEDIUM
    assert low.level == RISK_LOW
    assert high.days_of_cover == pytest.approx(2.0)


def test_zero_demand_does_not_divide_by_zero():
    result = risk_mod.assess(0, 0.0, 14, 7, TODAY)
    assert result.level in {RISK_HIGH, RISK_MEDIUM, RISK_LOW}
    assert result.days_of_cover is None


# ------------------------------------------- 其余约束：产能 / 仓位 / 保质期 / 调拨
def test_supplier_capacity_caps_quantity():
    item = opt.compute_item(sku_id=1, sku_code="S",
                            stock=opt.StockFacts(on_hand=0, in_transit=0, committed=0),
                            supplier=_supplier(monthly_capacity=50, lead_time_days=7),
                            forecast_daily=[10.0] * 30, history_values=[10.0] * 30,
                            rule=_rule(), today=TODAY)
    data = item.item_dict()
    assert data["suggested_qty"] <= 50
    assert WARN_CAPACITY_LIMITED in data["warnings"]


def test_warehouse_capacity_limits_inbound():
    item = opt.compute_item(sku_id=1, sku_code="S",
                            stock=opt.StockFacts(on_hand=90, in_transit=0, committed=0,
                                                 warehouse_capacity=100),
                            supplier=_supplier(lead_time_days=7),
                            forecast_daily=[10.0] * 30, history_values=[10.0] * 30,
                            rule=_rule(), today=TODAY)
    data = item.item_dict()
    assert data["suggested_qty"] <= 10
    assert WARN_STORAGE_LIMITED in data["warnings"]


def test_shelf_life_limits_quantity():
    item = opt.compute_item(sku_id=1, sku_code="S",
                            stock=opt.StockFacts(on_hand=0, in_transit=0, committed=0),
                            supplier=_supplier(shelf_life_days=10, lead_time_days=3),
                            forecast_daily=[10.0] * 30, history_values=[10.0] * 30,
                            rule=_rule(), today=TODAY)
    data = item.item_dict()
    assert data["suggested_qty"] <= int(10 * 10 * 0.85)
    assert any("SHELF" in w for w in data["warnings"])


def test_transfer_suggested_when_other_warehouse_has_stock():
    item = opt.compute_item(sku_id=1, sku_code="S",
                            stock=opt.StockFacts(on_hand=0, in_transit=0, committed=0,
                                                 other_warehouse_stock=500),
                            supplier=_supplier(lead_time_days=30),
                            forecast_daily=[10.0] * 30, history_values=[10.0] * 30,
                            rule=_rule(), today=TODAY)
    data = item.item_dict()
    assert data["suggestion_type"] == "TRANSFER"
    assert WARN_TRANSFER_SUGGESTED in data["warnings"]


# ---------------------------------------------- 预测契约：短周期外推 + 告警
def test_short_horizon_extrapolates_with_tail_average():
    profile = demand_calculator.build_demand([10.0] * 3, [10.0] * 30, 14, 7)
    assert profile.truncated is True
    assert profile.protection_demand == pytest.approx(10.0 * (14 + 7))
    assert WARN_HORIZON_SHORT in profile.warnings


def test_short_horizon_item_carries_warning_without_duplicates():
    item = opt.compute_item(sku_id=1, sku_code="S", stock=opt.StockFacts(on_hand=0),
                            supplier=_supplier(lead_time_days=14),
                            forecast_daily=[10.0] * 3, history_values=[10.0] * 30,
                            rule=_rule(), today=TODAY)
    warnings = item.item_dict()["warnings"]
    assert warnings.count(WARN_HORIZON_SHORT) == 1


# ------------------------------------------------------------ 快照可复现
def test_same_inputs_produce_identical_outputs():
    def build():
        return opt.compute_item(sku_id=1, sku_code="S",
                                stock=opt.StockFacts(on_hand=120, in_transit=30, committed=10),
                                supplier=_supplier(moq=24, case_pack=6, lead_time_days=14),
                                forecast_daily=[12.0] * 30, history_values=[12.0] * 30,
                                rule=_rule(), today=TODAY)

    first, second = build(), build()
    assert first.calculation_dict() == second.calculation_dict()
    assert first.item_dict() == second.item_dict()


def test_avg_fallback_source_when_no_forecast():
    item = opt.compute_item(sku_id=1, sku_code="S", stock=opt.StockFacts(on_hand=0),
                            supplier=_supplier(lead_time_days=7),
                            forecast_daily=None, history_values=[8.0] * 30,
                            rule=_rule(), today=TODAY)
    data = item.item_dict()
    assert data["demand_source"] == "AVG_FALLBACK"
    assert data["suggested_qty"] > 0
