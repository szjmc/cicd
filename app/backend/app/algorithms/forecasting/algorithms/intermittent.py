"""
间歇需求算法：Croston / SBA / TSB。

它们估计的是*需求速率*（需求规模 ÷ 需求间隔），而不是平滑原始日值，
这正是 Syntetos-Boylan 画像（ADI ≥ 1.32、CV² ≥ 0.49）所指的算法族。
"""
from __future__ import annotations

from typing import Sequence

import numpy as np

from app.algorithms.forecasting.base import ForecastModel, ForecastOutput, ModelConfig


def _non_zero_runs(y: np.ndarray) -> list[tuple[int, float]]:
    return [(int(i), float(v)) for i, v in enumerate(y) if v > 0]


class _CrostonFamily(ForecastModel):
    """共享的间隔/规模平滑；最终点估计由子类决定。"""

    alpha_default = 0.1
    beta_default = 0.1

    def fit(self, y: Sequence[float] | np.ndarray, X=None, config: ModelConfig | None = None):
        self._y = self._as_array(y)
        self.config = config or ModelConfig()
        self.alpha = float(self.config.params.get("alpha", self.alpha_default))
        self.beta = float(self.config.params.get("beta", self.beta_default))
        self._fit_internal()
        self.fitted = True
        return self

    def _fit_internal(self) -> None:
        events = _non_zero_runs(self._y)
        n = self._y.size
        if not events:
            self.size = 0.0
            self.interval = float("inf")
            self.occurrence = 0.0
            self._fitted_values = np.zeros(n)
            return
        self.occurrence = len(events) / n
        first_idx, first_demand = events[0]
        size = first_demand
        interval = float(first_idx + 1)
        last_idx = first_idx
        fitted = np.zeros(n)
        for idx, demand in events[1:]:
            size = self.alpha * demand + (1 - self.alpha) * size
            interval = self.beta * (idx - last_idx) + (1 - self.beta) * interval
            last_idx = idx
            fitted[idx] = demand
        self.size = float(size)
        self.interval = float(max(interval, 1e-9))
        self._fitted_values = fitted

    @property
    def rate(self) -> float:
        if self.interval in (0.0, float("inf")) or self.interval <= 0:
            return 0.0
        return self.size / self.interval


class CrostonModel(_CrostonFamily):
    """经典 Croston（1972）：对需求规模与需求间隔分别做一次 SES。"""

    name = "croston"
    family = "INTERMITTENT"
    cost_weight = 0.25
    correction = 1.0

    def predict(self, horizon: int) -> ForecastOutput:
        if not self.fitted:
            raise RuntimeError("croston: predict() before fit()")
        value = max(0.0, self.rate * self.correction)
        return self._output([value] * horizon,
                            extras={"method": "croston_rate", "size": self.size,
                                    "interval": (None if self.interval == float("inf")
                                                 else self.interval),
                                    "alpha": self.alpha, "beta": self.beta,
                                    "correction": self.correction})


class SBAModel(CrostonModel):
    """Syntetos-Boylan 近似：Croston 速率 × 0.95 偏差修正。"""

    name = "sba"
    family = "INTERMITTENT"
    cost_weight = 0.25
    correction = 0.95


class TSBModel(_CrostonFamily):
    """
    Teunter-Syntetos-Babai：平滑*发生概率*与需求规模。

    与 Croston 不同，TSB 在长时间零需求后会衰减预测，而不是永久保持最后一个速率 ——
    这正是"长期为零后突增"的 SKU 不会被高估的原因。

    """

    name = "tsb"
    family = "INTERMITTENT"
    cost_weight = 0.28

    def _fit_internal(self) -> None:
        n = self._y.size
        alpha = self.alpha
        beta = self.beta
        occurrence = 0.0
        size = 0.0
        fitted = np.zeros(n)
        seen = 0
        for i, value in enumerate(self._y):
            indicator = 1.0 if value > 0 else 0.0
            occurrence = (beta * indicator + (1 - beta) * occurrence) if seen else indicator
            if value > 0:
                size = (alpha * value + (1 - alpha) * size) if seen and size > 0 else value
                fitted[i] = value
            seen += 1
        self.occurrence = float(occurrence)
        self.size = float(size)
        self.interval = float("inf") if occurrence <= 0 else float(1.0 / occurrence)
        self._fitted_values = fitted

    @property
    def rate(self) -> float:
        return self.occurrence * self.size

    def predict(self, horizon: int) -> ForecastOutput:
        if not self.fitted:
            raise RuntimeError("tsb: predict() before fit()")
        value = max(0.0, self.rate)
        return self._output([value] * horizon,
                            extras={"method": "tsb_probability", "occurrence": self.occurrence,
                                    "size": self.size, "alpha": self.alpha, "beta": self.beta})
