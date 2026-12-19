"""
补货的需求输入：保护期需求与 σd。

两种需求来源，都显式标注（阶段一 §4 防重复计算规则）：

* ``FORECAST`` —— 按日预测值在保护期 ``L + R`` 内求和。安全库存随后按
  ``Z·σd·√L`` **只加一次**；不再叠加"安全天数 × 需求"。
* ``AVG_FALLBACK`` —— 单一日均值（NORMAL 计划）。``D_prot = d̄·(L+R)``，
  调用方必须把 ``AVG_FALLBACK`` 透出去，避免被误读成预测值。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Sequence

import numpy as np

DEMAND_FORECAST = "FORECAST"
DEMAND_AVG_FALLBACK = "AVG_FALLBACK"


@dataclass
class DemandProfile:
    daily_values: list[float]          # 长度 ≥ 保护期（不足时外推）
    source: str                        # FORECAST | AVG_FALLBACK（预测值 | 均值兜底）
    protection_days: int
    protection_demand: float
    mean_daily: float
    sigma_daily: float
    sigma_observations: int
    truncated: bool = False            # 预测周期短于保护期
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"source": self.source, "protection_days": self.protection_days,
                "protection_demand": round(self.protection_demand, 4),
                "mean_daily": round(self.mean_daily, 4),
                "sigma_daily": round(self.sigma_daily, 4),
                "sigma_observations": self.sigma_observations,
                "truncated": self.truncated, "warnings": self.warnings,
                "daily_values": [round(v, 4) for v in self.daily_values]}


def sigma_from_history(values: Sequence[float], stockout_mask: Sequence[bool] | None = None,
                       window: int = 30, min_observations: int = 7) -> tuple[float, int]:
    """日需求标准差，排除缺货日（样本标准差，ddof=1）。"""
    arr = np.asarray(list(values), dtype=float)[-window:]
    if stockout_mask is not None:
        mask = np.asarray(list(stockout_mask), dtype=bool)[-arr.size:]
        if mask.size == arr.size:
            arr = arr[~mask]
    arr = arr[np.isfinite(arr)]
    if arr.size < max(2, min_observations):
        return 0.0, int(arr.size)
    return float(np.std(arr, ddof=1)), int(arr.size)


def protection_demand(forecast_daily: Sequence[float], lead_time_days: int,
                      review_period_days: int) -> tuple[list[float], float, bool]:
    """把逐日预测在 ``L + R`` 天内求和；周期过短时用均值外推。"""
    need = max(1, int(lead_time_days) + int(review_period_days))
    values = [max(0.0, float(v)) for v in forecast_daily if v is not None]
    if not values:
        return [0.0] * need, 0.0, True
    truncated = len(values) < need
    if truncated:
        mean_tail = float(np.mean(values[-min(7, len(values)):]))
        values = values + [mean_tail] * (need - len(values))
    values = values[:need]
    return values, float(np.sum(values)), truncated


def build_demand(forecast_daily: Sequence[float] | None, history_values: Sequence[float] | None,
                 lead_time_days: int, review_period_days: int, sigma_window: int = 30,
                 min_sigma_observations: int = 7,
                 stockout_mask: Sequence[bool] | None = None) -> DemandProfile:
    """组装 SS / ROP / 目标库存所需的需求画像。"""
    warnings: list[str] = []
    if forecast_daily:
        daily_values, total, truncated = protection_demand(forecast_daily, lead_time_days,
                                                           review_period_days)
        mean_daily = float(np.mean(forecast_daily))
        source = DEMAND_FORECAST
        if truncated:
            warnings.append("HORIZON_SHORT")
    elif history_values:
        arr = [max(0.0, float(v)) for v in history_values]
        mean_daily = float(np.mean(arr[-sigma_window:])) if arr else 0.0
        daily_values, total, truncated = protection_demand(
            [mean_daily], lead_time_days, review_period_days)
        source = DEMAND_AVG_FALLBACK
        warnings.append("AVG_FALLBACK")
    else:
        raise ValueError("NO_DEMAND_DATA: 既无预测结果也无历史销量，无法计算保护期需求")

    sigma, observations = sigma_from_history(history_values or [], stockout_mask,
                                             sigma_window, min_sigma_observations)
    if source == DEMAND_FORECAST and observations < min_sigma_observations:
        # 回落到预测自身的离散度，并如实说明
        sigma = float(np.std([max(0.0, float(v)) for v in forecast_daily], ddof=1)) \
            if len(forecast_daily) > 1 else 0.0
        observations = len(forecast_daily)
        warnings.append("SIGMA_FROM_FORECAST")
    return DemandProfile(daily_values=daily_values, source=source,
                         protection_days=len(daily_values), protection_demand=total,
                         mean_daily=mean_daily, sigma_daily=sigma,
                         sigma_observations=observations, truncated=truncated,
                         warnings=warnings)


def days_of_cover(inventory_position: float, mean_daily: float) -> float | None:
    """按日均需求计算当前库存还能撑多少天。"""
    if mean_daily <= 0:
        return None
    return max(0.0, float(inventory_position)) / float(mean_daily)


def ceil_int(value: float) -> int:
    return int(math.ceil(max(0.0, float(value))))
