"""
需求画像（ADI / CV² / 趋势 / 季节性）→ 候选算法家族。

实现阶段一 §2 的决策树，**所有**阈值都来自 ``DemandThresholds``，
组织可以在不改代码的前提下重新调参。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from app.algorithms.forecasting.config import DemandThresholds, ForecastConfig

PROFILE_SMOOTH = "SMOOTH"
PROFILE_INTERMITTENT = "INTERMITTENT"
PROFILE_SEASONAL = "SEASONAL"
PROFILE_TRENDING = "TRENDING"
PROFILE_VOLATILE = "VOLATILE"
PROFILE_NEW = "NEW_PRODUCT"


def _safe_div(num: float, den: float) -> float:
    return float(num / den) if den else 0.0


def average_demand_interval(values: np.ndarray) -> float:
    """ADI = 非零周期数 / 总周期数（1.0 表示每天都有需求）。"""
    nonzero = int(np.count_nonzero(values > 0))
    return _safe_div(values.size, nonzero) if nonzero else float("inf")


def squared_coefficient_of_variation(values: np.ndarray) -> float:
    """CV² 只在**非零**需求规模上计算（Syntetos-Boylan 惯例）。"""
    nonzero = values[values > 0]
    if nonzero.size < 2:
        return 0.0
    mean = float(nonzero.mean())
    return _safe_div(float(nonzero.std(ddof=1)) ** 2, mean ** 2) if mean else 0.0


def trend_strength(values: np.ndarray) -> float:
    """线性趋势拟合的 1 − Var(残差)/Var(y)（0 = 无趋势，1 = 纯趋势）。"""
    if values.size < 4:
        return 0.0
    n = values.size
    x = np.arange(n, dtype=float)
    var_y = float(np.var(values))
    if var_y <= 0:
        return 0.0
    slope, intercept = np.polyfit(x, values, 1)
    residual = values - (slope * x + intercept)
    return float(max(0.0, 1.0 - np.var(residual) / var_y))


def seasonality_strength(values: np.ndarray, period: int = 7) -> float:
    """由星期均值解释的方差占比（周季节性）。"""
    if values.size < 2 * period:
        return 0.0
    var_y = float(np.var(values))
    if var_y <= 0:
        return 0.0
    index = np.arange(values.size) % period
    means = {k: float(values[index == k].mean()) for k in range(period) if np.any(index == k)}
    grand = float(values.mean())
    explained = sum(float(np.sum((values[index == k] - grand) ** 2)) * 0
                    for k in means)  # 保持显式：组间方差低于
    counts = {k: int(np.sum(index == k)) for k in means}
    explained = sum(counts[k] * (means[k] - grand) ** 2 for k in means)
    total = float(np.sum((values - grand) ** 2))
    return float(max(0.0, min(1.0, explained / total))) if total else 0.0


def coefficient_of_variation(values: np.ndarray) -> float:
    mean = float(values.mean()) if values.size else 0.0
    if not mean:
        return 0.0
    return float(values.std(ddof=1) / mean) if values.size > 1 else 0.0


@dataclass
class DemandProfileResult:
    profile: str
    adi: float
    cv2: float
    cv: float
    zero_ratio: float
    trend_strength: float
    seasonality_strength: float
    n_obs: int
    n_eff: int
    mean: float
    reason: str
    candidates: tuple[str, ...] = ()
    metrics: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "profile": self.profile, "adi": round(self.adi, 4) if np.isfinite(self.adi) else None,
            "cv2": round(self.cv2, 4), "cv": round(self.cv, 4),
            "zero_ratio": round(self.zero_ratio, 4),
            "trend_strength": round(self.trend_strength, 4),
            "seasonality_strength": round(self.seasonality_strength, 4),
            "n_obs": self.n_obs, "n_eff": self.n_eff, "mean": round(self.mean, 4),
            "reason": self.reason, "candidates": list(self.candidates),
            "metrics": self.metrics,
        }


def classify(values, thresholds: DemandThresholds | None = None,
             config: ForecastConfig | None = None,
             usable_mask: np.ndarray | None = None) -> DemandProfileResult:
    cfg = config or ForecastConfig()
    th = thresholds or cfg.thresholds
    arr = np.asarray(values, dtype=float).ravel()
    if usable_mask is not None and usable_mask.size == arr.size:
        arr_for_class = arr[usable_mask]
    else:
        arr_for_class = arr
    if arr_for_class.size == 0:
        arr_for_class = arr

    n_obs = int(arr.size)
    n_eff = int(arr_for_class.size)
    adi = average_demand_interval(arr_for_class)
    cv2 = squared_coefficient_of_variation(arr_for_class)
    cv = coefficient_of_variation(arr_for_class)
    zero_ratio = float(np.mean(arr_for_class <= 0)) if arr_for_class.size else 1.0
    trend = trend_strength(arr_for_class)
    season = seasonality_strength(arr_for_class, th.season_period)
    mean = float(arr_for_class.mean()) if arr_for_class.size else 0.0

    metrics = {"adi": adi, "cv2": cv2, "cv": cv, "zero_ratio": zero_ratio,
               "trend_strength": trend, "seasonality_strength": season,
               "thresholds": th.as_dict()}

    if n_eff < th.new_product_min_days:
        profile = PROFILE_NEW
        reason = (f"有效历史 {n_eff} 天 < {th.new_product_min_days}，按新品策略处理"
                  f"（相似 SKU 转移 + 保守系数，标注低置信）")
    elif adi >= th.adi_intermittent:
        # Syntetos-Boylan：ADI ≥ 1.32 表示需求会跳过若干天 → 归入间歇需求家族。
        # 再用 CV² 把"间歇"（规模稳定）与"块状"（规模波动）区分开；
        # 两者都路由到间歇需求候选，标签保留在理由里。
        profile = PROFILE_INTERMITTENT
        kind = "块状(lumpy)" if cv2 >= th.cv2_intermittent else "间歇(intermittent)"
        reason = (f"ADI={adi:.2f} ≥ {th.adi_intermittent}，判为{kind}需求"
                  f"（CV²={cv2:.2f}，阈值 {th.cv2_intermittent} 用于区分块状/间歇）")
    elif season >= th.seasonality_strength_min:
        profile = PROFILE_SEASONAL
        reason = f"季节强度 {season:.2f} ≥ {th.seasonality_strength_min}，判为季节性需求"
    elif trend >= th.trend_strength_min:
        profile = PROFILE_TRENDING
        reason = f"趋势强度 {trend:.2f} ≥ {th.trend_strength_min}，判为趋势型需求"
    elif cv <= th.cv_stable_max:
        profile = PROFILE_SMOOTH
        reason = f"CV={cv:.2f} ≤ {th.cv_stable_max}，判为平稳型需求"
    else:
        profile = PROFILE_VOLATILE
        reason = (f"CV={cv:.2f} > {th.cv_stable_max} 且无显著趋势/季节，判为高波动需求")

    return DemandProfileResult(profile=profile, adi=float(adi), cv2=float(cv2), cv=float(cv),
                               zero_ratio=zero_ratio, trend_strength=trend,
                               seasonality_strength=season, n_obs=n_obs, n_eff=n_eff,
                               mean=mean, reason=reason,
                               candidates=cfg.candidates_for(profile), metrics=metrics)
