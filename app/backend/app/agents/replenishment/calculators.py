"""
确定性的补货公式，集中实现并有单测。

所有数量与金额都由代码计算，绝不交给 LLM。
"""
import math
from dataclasses import dataclass


@dataclass
class ReplenishmentInputs:
    on_hand: int
    in_transit: int
    committed: int
    daily_demand: float
    lead_time_days: int
    unit_cost: float
    logistics_cost_per_unit: float = 0.0
    moq: int = 1
    safety_days: int = 7
    review_period_days: int = 0


def safety_stock(daily_demand: float, safety_days: int) -> float:
    return max(0.0, daily_demand) * max(0, safety_days)


def target_stock(daily_demand: float, lead_time_days: int, review_period_days: int, safety_days: int) -> float:
    return max(0.0, daily_demand) * (max(0, lead_time_days) + max(0, review_period_days)) + safety_stock(daily_demand, safety_days)


def available_stock(on_hand: int, committed: int) -> int:
    return max(0, on_hand - committed)


def suggested_quantity(inp: ReplenishmentInputs) -> int:
    target = target_stock(inp.daily_demand, inp.lead_time_days, inp.review_period_days, inp.safety_days)
    gap = target - available_stock(inp.on_hand, inp.committed) - max(0, inp.in_transit)
    if gap <= 0:
        return 0
    qty = math.ceil(gap)
    moq = max(1, inp.moq)
    if qty < moq:
        qty = moq
    else:
        qty = int(math.ceil(qty / moq) * moq)
    return qty


def suggested_amount(qty: int, unit_cost: float, logistics_cost_per_unit: float) -> float:
    return round(qty * (max(0.0, unit_cost) + max(0.0, logistics_cost_per_unit)), 2)


def calculate(inp: ReplenishmentInputs) -> dict:
    avail = available_stock(inp.on_hand, inp.committed)
    target = target_stock(inp.daily_demand, inp.lead_time_days, inp.review_period_days, inp.safety_days)
    ss = safety_stock(inp.daily_demand, inp.safety_days)
    qty = suggested_quantity(inp)
    amount = suggested_amount(qty, inp.unit_cost, inp.logistics_cost_per_unit)
    days_of_cover = (avail / inp.daily_demand) if inp.daily_demand > 0 else None
    return {
        "on_hand": inp.on_hand,
        "in_transit": inp.in_transit,
        "committed": inp.committed,
        "available": avail,
        "daily_demand": round(inp.daily_demand, 4),
        "safety_days": inp.safety_days,
        "safety_stock": round(ss, 2),
        "lead_time_days": inp.lead_time_days,
        "review_period_days": inp.review_period_days,
        "target_stock": round(target, 2),
        "suggested_qty": qty,
        "unit_cost": inp.unit_cost,
        "logistics_cost_per_unit": inp.logistics_cost_per_unit,
        "suggested_amount": amount,
        "days_of_cover": round(days_of_cover, 2) if days_of_cover is not None else None,
        "formula": "qty = ceil(daily_demand*(lead_time+review_period)+safety_stock - (on_hand-committed) - in_transit), 向上取整到 MOQ",
    }
