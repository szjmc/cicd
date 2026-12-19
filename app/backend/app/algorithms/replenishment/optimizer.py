"""
补货优化器：先对每个 SKU 跑一条确定性流水线，再做任务级预算调整。

优化器是纯函数：库存、需求、供应商、仓库等事实全部由外部传入，
因此 service 层可以快照精确输入，结果可复现。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.algorithms.replenishment import demand_calculator, risk as risk_mod, safety_stock
from app.algorithms.replenishment.config import (RISK_HIGH, SUGGESTION_NONE, SUGGESTION_PURCHASE,
                                                 RuleConfig)
from app.algorithms.replenishment.constraints import apply_budget, converge


@dataclass
class SupplierFacts:
    supplier_id: int | None = None
    supplier_name: str | None = None
    unit_cost: float = 0.0
    currency: str = "CNY"
    lead_time_days: int = 30
    moq: int = 1
    case_pack: int = 1
    monthly_capacity: int | None = None
    already_ordered: int = 0
    shelf_life_days: int | None = None
    logistics_cost_per_unit: float = 0.0

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


@dataclass
class StockFacts:
    on_hand: float = 0.0
    in_transit: float = 0.0
    committed: float = 0.0
    warehouse_id: int | None = None
    warehouse_capacity: int | None = None
    other_warehouse_stock: int = 0

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


@dataclass
class ItemCalculation:
    sku_id: int
    sku_code: str | None
    stock: StockFacts
    supplier: SupplierFacts
    demand: demand_calculator.DemandProfile
    policy: safety_stock.StockPolicy
    risk: risk_mod.RiskAssessment
    raw_quantity: int
    suggested_qty: int
    unit_cost_total: float
    suggested_amount: float
    currency: str
    warnings: list[str] = field(default_factory=list)
    adjustments: list[dict] = field(default_factory=list)
    suggestion_type: str = SUGGESTION_PURCHASE
    reason: str = ""

    # ---- 输出视图 -----------------------------------------------------
    def item_dict(self) -> dict[str, Any]:
        """落库于 ``replenishment_items`` 并由 API 返回的行结构。"""
        return {
            "sku_id": self.sku_id, "sku_code": self.sku_code,
            "supplier_id": self.supplier.supplier_id,
            "warehouse_id": self.stock.warehouse_id,
            "supplier_name": self.supplier.supplier_name,
            "on_hand": int(self.stock.on_hand), "in_transit": int(self.stock.in_transit),
            "committed": int(self.stock.committed),
            "inventory_position": round(self.position, 4),
            "forecast_demand": round(self.demand.protection_demand, 4),
            "safety_stock": round(self.policy.safety_stock, 4),
            "reorder_point": round(self.policy.reorder_point, 4),
            "target_stock": round(self.policy.target_stock, 4),
            "raw_quantity": self.raw_quantity,
            "suggested_qty": self.suggested_qty,
            "unit_cost": self.supplier.unit_cost,
            "unit_cost_total": round(self.unit_cost_total, 4),
            "suggested_amount": round(self.suggested_amount, 2),
            "currency": self.currency,
            "expected_stockout_date": self.risk.expected_stockout_date,
            "expected_arrival_date": self.risk.expected_arrival_date,
            "days_of_cover": (None if self.risk.days_of_cover is None
                              else round(self.risk.days_of_cover, 2)),
            "risk_level": self.risk.level,
            "reason": self.reason,
            "warnings": list(dict.fromkeys(self.warnings)),
            "suggestion_type": self.suggestion_type,
            "lead_time_days": self.supplier.lead_time_days,
            "demand_source": self.demand.source,
            "service_level": self.policy.service_level,
            "z": self.policy.z,
            "adjustments": self.adjustments,
        }

    def calculation_dict(self) -> dict[str, Any]:
        """完整中间值 —— 用于复现的快照主体。"""
        return {
            "sku_id": self.sku_id, "sku_code": self.sku_code,
            "formulas": {"inventory_position": "IP = on_hand + in_transit − committed",
                         "safety_stock": "SS = Z × σd × √L",
                         "reorder_point": "ROP = d̄ × L + SS",
                         "protection_demand": "D_prot = Σ 逐日预测[0, L+R)",
                         "target_stock": "S = D_prot + SS",
                         "suggested": "Q = max(0, S − IP) → 约束收敛"},
            "stock": self.stock.as_dict(), "supplier": self.supplier.as_dict(),
            "demand": self.demand.as_dict(), "policy": self.policy.as_dict(),
            "risk": self.risk.as_dict(),
            "position": round(self.position, 4),
            "raw_quantity": self.raw_quantity,
            "suggested_qty": self.suggested_qty,
            "suggested_amount": round(self.suggested_amount, 2),
            "adjustments": self.adjustments, "warnings": list(dict.fromkeys(self.warnings)),
            "suggestion_type": self.suggestion_type, "reason": self.reason,
        }

    @property
    def position(self) -> float:
        return safety_stock.inventory_position(self.stock.on_hand, self.stock.in_transit,
                                               self.stock.committed)


def compute_item(*, sku_id: int, sku_code: str | None, stock: StockFacts,
                 supplier: SupplierFacts, forecast_daily: list[float] | None,
                 history_values: list[float] | None, rule: RuleConfig,
                 stockout_mask: list[bool] | None = None, today: date | None = None,
                 transfer_cost_ratio: float = 0.6, shelf_life_safety_factor: float = 0.85
                 ) -> ItemCalculation:
    """单 SKU 端到端计算：需求 → 策略 → Q → 约束 → 风险。"""
    demand = demand_calculator.build_demand(
        forecast_daily, history_values, supplier.lead_time_days, rule.review_period_days,
        stockout_mask=stockout_mask)
    policy = safety_stock.build_policy(demand, supplier.lead_time_days,
                                       rule.review_period_days, rule.service_level,
                                       safety_days=rule.safety_days)
    position = safety_stock.inventory_position(stock.on_hand, stock.in_transit, stock.committed)
    raw_qty = safety_stock.suggested_quantity(policy.target_stock, position)

    outcome = converge(
        raw_qty, moq=supplier.moq, case_pack=supplier.case_pack,
        supplier_capacity=supplier.monthly_capacity, already_ordered=supplier.already_ordered,
        position=position, warehouse_capacity=stock.warehouse_capacity,
        mean_daily=demand.mean_daily, shelf_life_days=supplier.shelf_life_days,
        shelf_life_safety_factor=shelf_life_safety_factor,
        other_warehouse_stock=stock.other_warehouse_stock,
        unit_cost=supplier.unit_cost, logistics_cost=supplier.logistics_cost_per_unit,
        transfer_cost_ratio=transfer_cost_ratio)

    assessment = risk_mod.assess(position, demand.mean_daily, supplier.lead_time_days,
                                 rule.review_period_days, today)
    unit_cost_total = supplier.unit_cost + supplier.logistics_cost_per_unit
    warnings = list(dict.fromkeys(demand.warnings + outcome.warnings))
    if supplier.lead_time_days > 30 and assessment.level != RISK_HIGH:
        warnings.append("LONG_LEAD_TIME")
    reason = _reason(policy, position, demand, supplier, outcome.quantity, assessment)

    return ItemCalculation(
        sku_id=sku_id, sku_code=sku_code, stock=stock, supplier=supplier, demand=demand,
        policy=policy, risk=assessment, raw_quantity=raw_qty,
        suggested_qty=outcome.quantity, unit_cost_total=unit_cost_total,
        suggested_amount=round(outcome.quantity * unit_cost_total, 2),
        currency=supplier.currency,
        warnings=warnings, adjustments=outcome.adjustments,
        suggestion_type=(outcome.suggestion_type if outcome.quantity > 0 or outcome.blocked
                         else SUGGESTION_NONE),
        reason=reason)


def _reason(policy: safety_stock.StockPolicy, position: float,
            demand: demand_calculator.DemandProfile, supplier: SupplierFacts,
            qty: int, assessment: risk_mod.RiskAssessment) -> str:
    """说明"为什么是这个数量"的可读文案，存在每条明细上。"""
    if qty <= 0:
        return (f"库存位置 {position:.0f} ≥ 目标库存 {policy.target_stock:.0f}，无需补货")
    return (f"目标库存 S={policy.target_stock:.0f}（保护期需求 {demand.protection_demand:.0f} + "
            f"安全库存 {policy.safety_stock:.0f}，服务水平 {policy.service_level:.0%}），"
            f"库存位置 IP={position:.0f}，缺口 {qty} 件；"
            f"提前期 {supplier.lead_time_days} 天，风险 {assessment.level}")


@dataclass
class TaskCalculation:
    rule_version: str
    service_level: float
    items: list[ItemCalculation]
    budget: dict
    risk_summary: dict
    warnings: list[str]
    inputs: dict

    def items_dict(self) -> list[dict]:
        return [item.item_dict() for item in self.items]

    def total_amount(self) -> float:
        return round(sum(item.suggested_amount for item in self.items), 2)

    def total_qty(self) -> int:
        return int(sum(item.suggested_qty for item in self.items))


def compute_task(items: list[ItemCalculation], rule: RuleConfig,
                 inputs: dict | None = None) -> TaskCalculation:
    """任务级处理：跨条目做预算截断 + 汇总风险。"""
    rows = [item.item_dict() for item in items]
    budget = apply_budget(rows, rule.budget_limit, rule.allow_budget_override,
                          rule.budget_override_ratio)
    by_sku = {row["sku_id"]: row for row in rows}
    for item in items:  # 把预算决策回写到条目对象上
        row = by_sku.get(item.sku_id)
        if row is not None:
            item.suggested_qty = int(row["suggested_qty"])
            item.suggested_amount = float(row["suggested_amount"])
            for warning in budget.warnings:
                if warning not in item.warnings:
                    item.warnings.append(warning)
    warnings = list(budget.warnings)
    for item in items:
        if item.risk.level == RISK_HIGH:
            warnings.append("HIGH_RISK_ITEM")
            break
    return TaskCalculation(
        rule_version=rule.rules_version, service_level=rule.service_level, items=items,
        budget=budget.as_dict(), risk_summary=risk_mod.risk_summary([i.item_dict() for i in items]),
        warnings=list(dict.fromkeys(warnings)), inputs=inputs or {})
