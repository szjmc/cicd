"""
准确度指标，缺失状态必须显式表达。

契约（阶段一 §5）：算不出来的指标返回 ``None`` **并**附带状态字符串，
绝不把 0、inf 或 NaN 包装成结果返回。
"""
from __future__ import annotations

import math
from typing import Sequence

import numpy as np

from app.algorithms.forecasting.base import Metrics

UNAVAILABLE_ZERO_ACTUAL = "UNAVAILABLE_ZERO_ACTUAL"
UNAVAILABLE_EMPTY = "UNAVAILABLE_EMPTY"


def _clean(y: Sequence[float], yhat: Sequence[float]) -> tuple[np.ndarray, np.ndarray]:
    a = np.asarray(list(y), dtype=float).ravel()
    p = np.asarray(list(yhat), dtype=float).ravel()
    n = min(a.size, p.size)
    return a[:n], p[:n]


def compute_metrics(y_true: Sequence[float], y_pred: Sequence[float],
                    exclude_mask: Sequence[bool] | None = None) -> Metrics:
    """
    MAE / RMSE / WAPE / Bias / MAPE。

    ``exclude_mask`` 标记不得参与打分的行（缺货日、上线前日）——
    把它们算进去等于奖励模型"预测出缺货导致的下跌"。

    """
    a, p = _clean(y_true, y_pred)
    excluded = 0
    if exclude_mask is not None:
        mask = np.asarray(list(exclude_mask), dtype=bool).ravel()[: a.size]
        if mask.size == a.size and mask.any():
            excluded = int(mask.sum())
            a, p = a[~mask], p[~mask]
    if a.size == 0:
        return Metrics(mae=None, rmse=None, wape=None, bias=None, mape=None, sample_size=0,
                       status=UNAVAILABLE_EMPTY, excluded=excluded)

    diff = p - a
    mae = float(np.mean(np.abs(diff)))
    rmse = float(math.sqrt(float(np.mean(diff ** 2))))
    mean_actual = float(np.mean(a))
    sum_actual = float(np.sum(np.abs(a)))
    bias = float(np.mean(diff) / mean_actual) if mean_actual else None
    if sum_actual == 0:
        # Σ实际 = 0：WAPE 无定义（0/0）。报告显式的不可用状态。
        wape = None
        status = UNAVAILABLE_ZERO_ACTUAL
    else:
        wape = float(np.sum(np.abs(diff)) / sum_actual)
        status = "OK"
    # MAPE 要求实际值严格为正，否则报告为不可用。
    mape = float(np.mean(np.abs(diff) / a)) if np.all(a > 0) else None
    return Metrics(mae=round(mae, 6), rmse=round(rmse, 6),
                   wape=None if wape is None else round(wape, 6),
                   bias=None if bias is None else round(bias, 6),
                   mape=None if mape is None else round(mape, 6),
                   sample_size=int(a.size), status=status, excluded=excluded)


def aggregate_metrics(items: Sequence[Metrics]) -> dict:
    """按折/按 SKU 求均值，跳过不可用值，并给出各自的可用率。"""
    rows = [m for m in items if m is not None]
    if not rows:
        return {"mae": None, "rmse": None, "wape": None, "bias": None, "mape": None,
                "sample_size": 0, "status": UNAVAILABLE_EMPTY, "wape_available": 0}
    def _avg(attr: str):
        values = [getattr(m, attr) for m in rows if getattr(m, attr) is not None]
        return round(float(np.mean(values)), 6) if values else None
    wape_values = [m.wape for m in rows if m.wape is not None]
    return {
        "mae": _avg("mae"), "rmse": _avg("rmse"), "wape": _avg("wape"),
        "bias": _avg("bias"), "mape": _avg("mape"),
        "sample_size": int(sum(m.sample_size for m in rows)),
        "fold_count": len(rows), "wape_available": len(wape_values),
        "stability": (round(float(np.std(wape_values)), 6) if len(wape_values) > 1 else 0.0),
        "status": "OK" if wape_values else UNAVAILABLE_ZERO_ACTUAL,
    }


def skill_score(model_wape: float | None, baseline_wape: float | None) -> float | None:
    """相对基线的 WAPE 提升（正数 = 优于基线）。"""
    if model_wape is None or baseline_wape in (None, 0):
        return None
    return round(1.0 - model_wape / baseline_wape, 6)
