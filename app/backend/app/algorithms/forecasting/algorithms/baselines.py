"""
基线算法：naive / seasonal_naive / moving_average / weighted_ma。

基线不是摆设：路由器始终把 ``seasonal_naive`` 留在候选集里，只有当复杂模型的 WAPE
提升超过 ``min_improvement`` 时才会改用复杂模型，否则回落到基线。
"""
from __future__ import annotations

from typing import Sequence

import numpy as np

from app.algorithms.forecasting.base import ForecastModel, ForecastOutput, ModelConfig


class NaiveModel(ForecastModel):
    """把最后观测值重复用于每个预测步。"""

    name = "naive"
    family = "BASELINE"
    cost_weight = 0.10

    def fit(self, y: Sequence[float] | np.ndarray, X=None, config: ModelConfig | None = None):
        self._y = self._as_array(y)
        self.config = config or ModelConfig()
        self.fitted = True
        self._fitted_values = np.concatenate([[self._y[0]], self._y[:-1]])
        return self

    def predict(self, horizon: int) -> ForecastOutput:
        if not self.fitted:
            raise RuntimeError("naive: predict() before fit()")
        return self._output([float(self._y[-1])] * horizon,
                            extras={"method": "last_value", "last_value": float(self._y[-1])})


class SeasonalNaiveModel(ForecastModel):
    """取 ``period`` 天前的值（默认按周季节性）。"""

    name = "seasonal_naive"
    family = "BASELINE"
    cost_weight = 0.12

    def fit(self, y: Sequence[float] | np.ndarray, X=None, config: ModelConfig | None = None):
        self._y = self._as_array(y)
        self.config = config or ModelConfig()
        self.period = int(self.config.params.get("period", 7))
        if self._y.size < self.period:
            raise ValueError(f"seasonal_naive: 历史 {self._y.size} 天不足一个周期 {self.period}")
        self._fitted_values = np.concatenate([np.repeat(np.nan, self.period),
                                              self._y[:-self.period]])
        self.fitted = True
        return self

    def predict(self, horizon: int) -> ForecastOutput:
        if not self.fitted:
            raise RuntimeError("seasonal_naive: predict() before fit()")
        n = self._y.size
        values = [float(self._y[n - self.period + (i % self.period)]) for i in range(horizon)]
        return self._output(values, extras={"method": "seasonal_lag", "period": self.period})


class MovingAverageModel(ForecastModel):
    """扁平预测 = 最近 ``window`` 个观测的均值（窗口可配置）。"""

    name = "moving_average"
    family = "BASELINE"
    cost_weight = 0.15

    def fit(self, y: Sequence[float] | np.ndarray, X=None, config: ModelConfig | None = None):
        self._y = self._as_array(y)
        self.config = config or ModelConfig()
        self.window = int(self.config.params.get("window", 7))
        if self.window <= 0:
            raise ValueError("moving_average: window 必须为正整数")
        self.fitted = True
        w = self.window
        fitted = np.full(self._y.size, np.nan)
        if self._y.size >= w:
            cum = np.convolve(self._y, np.ones(w) / w, mode="valid")
            fitted[w - 1:] = cum
        self._fitted_values = fitted
        return self

    def predict(self, horizon: int) -> ForecastOutput:
        if not self.fitted:
            raise RuntimeError("moving_average: predict() before fit()")
        window_values = self._y[-self.window:] if self._y.size >= self.window else self._y
        base = float(np.mean(window_values))
        return self._output([base] * horizon,
                            extras={"method": "mean_window", "window": int(self.window),
                                    "base": base})


class WeightedMovingAverageModel(ForecastModel):
    """权重线性递减的扁平预测（近期占主导）。"""

    name = "weighted_ma"
    family = "BASELINE"
    cost_weight = 0.18

    def fit(self, y: Sequence[float] | np.ndarray, X=None, config: ModelConfig | None = None):
        self._y = self._as_array(y)
        self.config = config or ModelConfig()
        self.window = int(self.config.params.get("window", 7))
        if self.window <= 0:
            raise ValueError("weighted_ma: window 必须为正整数")
        self.fitted = True
        w = self.window
        weights = np.arange(1, w + 1, dtype=float)
        weights /= weights.sum()
        fitted = np.full(self._y.size, np.nan)
        if self._y.size >= w:
            fitted[w - 1:] = np.convolve(self._y, weights[::-1], mode="valid")
        self._fitted_values = fitted
        return self

    def _weighted_mean(self, values: np.ndarray) -> float:
        weights = np.arange(1, values.size + 1, dtype=float)
        return float(np.dot(values, weights / weights.sum()))

    def predict(self, horizon: int) -> ForecastOutput:
        if not self.fitted:
            raise RuntimeError("weighted_ma: predict() before fit()")
        window_values = self._y[-self.window:] if self._y.size >= self.window else self._y
        base = self._weighted_mean(window_values)
        return self._output([base] * horizon,
                            extras={"method": "weighted_mean_window", "window": int(self.window),
                                    "base": base})
