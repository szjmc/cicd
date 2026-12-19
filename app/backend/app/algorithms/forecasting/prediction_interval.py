"""
带明确方法与实测覆盖率的预测区间（阶段一 §7）。

三种方法，都返回含 ``method`` 的 ``IntervalResult``，并且关键是有
*实测*的 ``coverage``（来自回测残差）。覆盖率未达标的区间会标注
``CALIBRATION_WARNING``，绝不称作"95% 置信区间"。
"""
from __future__ import annotations

import math
from typing import Sequence

import numpy as np

from app.algorithms.forecasting.base import ForecastOutput, IntervalResult

METHOD_RESIDUAL_QUANTILE = "RESIDUAL_QUANTILE"
METHOD_RESIDUAL_SIGMA = "RESIDUAL_SIGMA"
METHOD_BACKTEST_ERROR = "BACKTEST_ERROR"
METHOD_NONE = "NONE"


def _quantile_bounds(residuals: np.ndarray, level: float) -> tuple[float, float]:
    alpha = (1.0 - level) / 2.0
    lower_q = float(np.quantile(residuals, alpha))
    upper_q = float(np.quantile(residuals, 1.0 - alpha))
    return lower_q, upper_q


def residual_quantile_interval(point: Sequence[float], residuals: Sequence[float],
                               level: float = 0.8) -> IntervalResult:
    """基于经验残差分布的非对称区间（对任何模型都适用）。"""
    res = np.asarray(list(residuals), dtype=float)
    res = res[np.isfinite(res)]
    if res.size < 4:
        return IntervalResult(lower=list(point), upper=list(point), method=METHOD_NONE,
                              level=level, coverage=None)
    lower_q, upper_q = _quantile_bounds(res, level)
    lower = [round(max(0.0, float(p) + lower_q), 6) for p in point]
    upper = [round(max(0.0, float(p) + upper_q), 6) for p in point]
    coverage = float(np.mean((res >= lower_q) & (res <= upper_q)))
    return IntervalResult(lower=lower, upper=upper, method=METHOD_RESIDUAL_QUANTILE,
                          level=level, coverage=round(coverage, 4))


def residual_sigma_interval(point: Sequence[float], residuals: Sequence[float],
                            level: float = 0.8, horizon_scale: Sequence[float] | None = None
                            ) -> IntervalResult:
    """对称 ±z·σ，多步预测时可选用 √step 扩宽。"""
    res = np.asarray(list(residuals), dtype=float)
    res = res[np.isfinite(res)]
    if res.size < 2:
        return IntervalResult(lower=list(point), upper=list(point), method=METHOD_NONE,
                              level=level, coverage=None)
    sigma = float(np.std(res, ddof=1))
    z = float(np.sqrt(2.0) * _erfinv(level))  # 双侧正态分位数
    scale = list(horizon_scale) if horizon_scale is not None else [1.0] * len(point)
    lower, upper = [], []
    for index, p in enumerate(point):
        widen = z * sigma * math.sqrt(max(1.0, scale[index] if index < len(scale) else 1.0))
        lower.append(round(max(0.0, float(p) - widen), 6))
        upper.append(round(max(0.0, float(p) + widen), 6))
    inside = np.mean((res >= -z * sigma) & (res <= z * sigma))
    return IntervalResult(lower=lower, upper=upper, method=METHOD_RESIDUAL_SIGMA,
                          level=level, coverage=round(float(inside), 4))


def backtest_error_interval(point: Sequence[float], fold_wapes: Sequence[float] | None,
                            level: float = 0.8) -> IntervalResult:
    """用历史的分步 WAPE 分位数缩放点预测。"""
    wapes = np.asarray([w for w in (fold_wapes or []) if w is not None], dtype=float)
    if wapes.size < 2:
        return IntervalResult(lower=list(point), upper=list(point), method=METHOD_NONE,
                              level=level, coverage=None)
    alpha = (1.0 - level) / 2.0
    low_q = float(np.quantile(wapes, 1.0 - alpha))
    high_q = float(np.quantile(wapes, 1.0 - alpha))  # 相对意义上是对称的
    lower = [round(max(0.0, float(p) * (1.0 - low_q)), 6) for p in point]
    upper = [round(max(0.0, float(p) * (1.0 + high_q)), 6) for p in point]
    return IntervalResult(lower=lower, upper=upper, method=METHOD_BACKTEST_ERROR,
                          level=level, coverage=None)


def _erfinv(x: float) -> float:
    """误差函数反函数（Abramowitz & Stegun 7.1.26 改进式）。"""
    x = max(min(float(x), 0.999999), 1e-9)
    a = 0.147
    ln = math.log(1.0 - x * x)
    first = 2.0 / (math.pi * a) + ln / 2.0
    return float(math.copysign(math.sqrt(math.sqrt(first * first - ln / a) - first), x))


def attach_interval(output: ForecastOutput, residuals: Sequence[float], level: float = 0.8,
                    fold_wapes: Sequence[float] | None = None,
                    prefer: str = METHOD_RESIDUAL_QUANTILE) -> IntervalResult:
    """挂上当前可用的最优区间，并如实标注其校准情况。"""
    point = output.mean
    if prefer == METHOD_RESIDUAL_SIGMA:
        interval = residual_sigma_interval(point, residuals, level)
    else:
        interval = residual_quantile_interval(point, residuals, level)
    if interval.method == METHOD_NONE and fold_wapes:
        interval = backtest_error_interval(point, fold_wapes, level)
    if interval.coverage is not None:
        interval.coverage = interval.coverage
    output.intervals = interval
    extras = output.extras
    extras["interval_calibrated"] = bool(
        interval.coverage is not None and interval.coverage >= level - 0.10)
    if interval.method == METHOD_NONE:
        extras["interval_note"] = "残差样本不足，未给出区间（不臆造置信区间）"
    elif not extras["interval_calibrated"]:
        extras["interval_note"] = (f"实测覆盖率 {interval.coverage:.0%} 低于目标 {level:.0%}，"
                                  f"界面须标注「未校准」")
    return interval
