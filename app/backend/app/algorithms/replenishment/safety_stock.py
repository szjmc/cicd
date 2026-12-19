"""
安全库存与再订货点公式。

``SS = Z(服务水平) × σd × √L``   —— 安全库存**唯一**的加法处。
``ROP = d̄ × L + SS``                  —— 连续复核的触发点。
``S   = D_prot + SS``                 —— 定期复核的目标库存。
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from app.algorithms.replenishment.config import z_value
from app.algorithms.replenishment.demand_calculator import DemandProfile


@dataclass
class StockPolicy:
    service_level: float
    z: float
    safety_stock: float
    reorder_point: float
    target_stock: float
    lead_time_days: int
    review_period_days: int
    formula: str

    def as_dict(self) -> dict:
        return {"service_level": self.service_level, "z": self.z,
                "safety_stock": round(self.safety_stock, 4),
                "reorder_point": round(self.reorder_point, 4),
                "target_stock": round(self.target_stock, 4),
                "lead_time_days": self.lead_time_days,
                "review_period_days": self.review_period_days,
                "formula": self.formula}


def safety_stock(sigma_daily: float, lead_time_days: int, service_level: float = 0.95,
                 safety_days: int | None = None, mean_daily: float = 0.0) -> float:
    """
    默认 ``Z·σd·√L``；仅在显式配置时使用旧式 ``安全天数 × d̄``。

    两种模式故意互斥：混用会重复计算保护量。

    """
    lead = max(1, int(lead_time_days))
    if safety_days is not None:
        return max(0.0, float(mean_daily)) * max(0, int(safety_days))
    z = z_value(service_level)
    return max(0.0, float(z) * max(0.0, float(sigma_daily)) * math.sqrt(lead))


def reorder_point(mean_daily: float, lead_time_days: int, safety: float) -> float:
    return max(0.0, float(mean_daily)) * max(1, int(lead_time_days)) + max(0.0, float(safety))


def target_stock(protection_demand_value: float, safety: float) -> float:
    """定期复核目标：保护期需求 + 安全库存（只加一次）。"""
    return max(0.0, float(protection_demand_value)) + max(0.0, float(safety))


def build_policy(demand: DemandProfile, lead_time_days: int, review_period_days: int,
                 service_level: float = 0.95, safety_days: int | None = None) -> StockPolicy:
    safety = safety_stock(demand.sigma_daily, lead_time_days, service_level,
                          safety_days=safety_days, mean_daily=demand.mean_daily)
    rop = reorder_point(demand.mean_daily, lead_time_days, safety)
    target = target_stock(demand.protection_demand, safety)
    formula = ("SS=Z×σd×√L, ROP=d̄×L+SS, S=D_prot+SS"
               if safety_days is None else
               "SS=d̄×safety_days（规则显式配置的安全天数模式）, ROP=d̄×L+SS, S=D_prot+SS")
    return StockPolicy(service_level=service_level, z=z_value(service_level),
                       safety_stock=safety, reorder_point=rop, target_stock=target,
                       lead_time_days=int(lead_time_days),
                       review_period_days=int(review_period_days), formula=formula)


def inventory_position(on_hand: float, in_transit: float, committed: float) -> float:
    """``IP = on_hand + in_transit − committed``（不为负）。"""
    return max(0.0, float(on_hand) + float(in_transit) - float(committed))


def suggested_quantity(target: float, position: float) -> int:
    """``Q = max(0, S − IP)`` —— 施加约束之前。"""
    gap = float(target) - float(position)
    return int(math.ceil(gap)) if gap > 0 else 0
