"""
滚动起点回测（阶段一 §5）。

每一折都在严格更早的窗口上重新拟合，并只要求预测 ``horizon`` 天；
缺货日 / 上线前日不参与打分，以免把被截断的下跌误当作预测能力。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Sequence

import numpy as np
import pandas as pd

from app.algorithms.forecasting.base import InsufficientDataError, ModelConfig, ForecastModel
from app.algorithms.forecasting.evaluation import compute_metrics


@dataclass
class FoldResult:
    fold: int
    train_end: str
    valid_start: str
    valid_end: str
    n_train: int
    metrics: dict
    y_true: list[float] = field(default_factory=list)
    y_pred: list[float] = field(default_factory=list)
    residuals: list[float] = field(default_factory=list)
    duration_ms: int = 0

    def as_dict(self) -> dict:
        return {"fold": self.fold, "train_end": self.train_end,
                "valid_start": self.valid_start, "valid_end": self.valid_end,
                "n_train": self.n_train, "metrics": self.metrics,
                "duration_ms": self.duration_ms}


@dataclass
class BacktestResult:
    algorithm: str
    horizon: int
    folds: list[FoldResult]
    aggregate: dict
    duration_ms: int
    residuals: np.ndarray
    params: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"algorithm": self.algorithm, "horizon": self.horizon,
                "folds": [f.as_dict() for f in self.folds], "aggregate": self.aggregate,
                "duration_ms": self.duration_ms, "params": self.params}


def rolling_origins(n_obs: int, horizon: int, folds: int, min_train: int) -> list[tuple[int, int]]:
    """
    返回 ``(train_end, valid_end)`` 切片，最新一折在前，训练窗口逐步收缩。

    ``train_end`` 为开区间端点；验证切片是 ``[train_end, valid_end)``。

    """
    origins: list[tuple[int, int]] = []
    valid_end = n_obs
    for _ in range(max(folds, 1)):
        train_end = valid_end - horizon
        if train_end < min_train:
            break
        origins.append((train_end, valid_end))
        valid_end = train_end
    return origins


def backtest_model(model: ForecastModel, values: Sequence[float], horizon: int,
                   config: ModelConfig, folds: int = 4, min_train: int = 21,
                   exclude_mask: Sequence[bool] | None = None,
                   dates: Sequence | None = None) -> BacktestResult:
    """对单个算法跑滚动起点回测。"""
    series = np.asarray(values, dtype=float).ravel()
    mask = None if exclude_mask is None else np.asarray(list(exclude_mask), dtype=bool).ravel()
    if series.size < horizon + min_train:
        raise InsufficientDataError(
            f"{model.name}: 历史 {series.size} 天 < 训练 {min_train} + 预测 {horizon}")

    origins = rolling_origins(series.size, horizon, folds, min_train)
    if not origins:
        raise InsufficientDataError(f"{model.name}: 无法构造任何回测窗口")

    started = time.perf_counter()
    results: list[FoldResult] = []
    all_residuals: list[float] = []
    for fold_index, (train_end, valid_end) in enumerate(origins):
        train_values = series[:train_end]
        truth = series[train_end:valid_end]
        fold_mask = None
        if mask is not None and mask.size == series.size:
            fold_mask = mask[train_end:valid_end]
        fold_start = time.perf_counter()
        try:
            fitted = type(model)()
            fitted.fit(train_values, None, config)
            output = fitted.predict(horizon)
        except Exception as exc:  # noqa: BLE001 —— 单折失败是数据，不是崩溃
            results.append(FoldResult(fold=fold_index, train_end=str(train_end),
                                      valid_start=str(train_end), valid_end=str(valid_end),
                                      n_train=int(train_end),
                                      metrics={"status": "FOLD_FAILED", "error": str(exc)[:200],
                                               "mae": None, "rmse": None, "wape": None,
                                               "bias": None, "mape": None, "sample_size": 0}))
            continue
        predictions = np.asarray(output.mean, dtype=float)
        metrics = compute_metrics(truth, predictions, exclude_mask=fold_mask).as_dict()
        residuals = (predictions - truth)
        if fold_mask is not None and fold_mask.size == residuals.size:
            residuals = residuals[~fold_mask]
        all_residuals.extend(float(r) for r in residuals)
        results.append(FoldResult(
            fold=fold_index,
            train_end=(str(pd.Timestamp(dates[train_end - 1]).date()) if dates is not None
                       else str(train_end)),
            valid_start=(str(pd.Timestamp(dates[train_end]).date()) if dates is not None
                         else str(train_end)),
            valid_end=(str(pd.Timestamp(dates[valid_end - 1]).date()) if dates is not None
                       else str(valid_end)),
            n_train=int(train_end), metrics=metrics,
            y_true=[round(float(v), 4) for v in truth],
            y_pred=[round(float(v), 4) for v in predictions],
            residuals=[round(float(r), 4) for r in residuals],
            duration_ms=int((time.perf_counter() - fold_start) * 1000),
        ))

    valid = [f for f in results if f.metrics.get("status") != "FOLD_FAILED"]
    if not valid:
        raise InsufficientDataError(f"{model.name}: 所有回测窗口拟合失败")

    wape_values = [f.metrics["wape"] for f in valid if f.metrics.get("wape") is not None]
    def _avg(key: str):
        vals = [f.metrics[key] for f in valid if f.metrics.get(key) is not None]
        return round(float(np.mean(vals)), 6) if vals else None

    aggregate = {
        "mae": _avg("mae"), "rmse": _avg("rmse"), "wape": _avg("wape"),
        "bias": _avg("bias"), "mape": _avg("mape"),
        "sample_size": int(sum(f.metrics.get("sample_size", 0) for f in valid)),
        "fold_count": len(valid),
        "wape_available": len(wape_values),
        "stability": round(float(np.std(wape_values)), 6) if len(wape_values) > 1 else 0.0,
        "status": "OK" if wape_values else "UNAVAILABLE_ZERO_ACTUAL",
        "excluded_rows": int(sum(f.metrics.get("excluded", 0) for f in valid)),
    }
    return BacktestResult(
        algorithm=model.name, horizon=horizon, folds=results, aggregate=aggregate,
        duration_ms=int((time.perf_counter() - started) * 1000),
        residuals=np.asarray(all_residuals, dtype=float),
        params=dict(config.params),
    )
