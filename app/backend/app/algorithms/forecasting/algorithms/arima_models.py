"""
基于 statsmodels 的 ARIMA / SARIMA，阶数搜索有界且确定性。

阶数搜索刻意设上限：路由的成本惩罚本身已抑制重模型，无界网格会让单 SKU 全算法回测
超出 60 秒预算。收敛失败时回落到已收敛的最优阶数，并把回落写进 ``extras``
（绝不悄悄当成一次干净的拟合上报）。
"""
from __future__ import annotations

import warnings
from typing import Sequence

import numpy as np

from app.algorithms.forecasting.base import (ForecastModel, ForecastOutput, InsufficientDataError,
                                             ModelConfig, ModelUnavailable)


def _statsmodels():
    try:
        from statsmodels.tsa.statespace.sarimax import SARIMAX
        return SARIMAX
    except Exception as exc:  # pragma: no cover —— 覆盖率不统计
        raise ModelUnavailable(f"statsmodels 依赖不可用: {exc}")


class ARIMAModel(ForecastModel):
    name = "arima"
    family = "TS"
    requires = ("statsmodels",)
    cost_weight = 0.80
    serialization_format = "PICKLE"  # statsmodels 结果对象
    min_obs = 30

    max_p = 2
    max_q = 2
    max_d = 1

    def _candidates(self) -> list[tuple[int, int, int]]:
        orders = []
        for p in range(self.max_p + 1):
            for d in range(self.max_d + 1):
                for q in range(self.max_q + 1):
                    if p == 0 and q == 0 and d == 0:
                        continue
                    orders.append((p, d, q))
        return orders

    def _fit_order(self, order: tuple[int, ...]):
        raise NotImplementedError

    def fit(self, y: Sequence[float] | np.ndarray, X=None, config: ModelConfig | None = None):
        self._y = self._as_array(y)
        self.config = config or ModelConfig()
        if self._y.size < self.min_obs:
            raise InsufficientDataError(f"{self.name}: 观测 {self._y.size} < {self.min_obs}")
        fixed = self.config.params.get("order")
        candidates = [tuple(fixed)] if fixed else self._candidates()
        best = None
        failures: list[str] = []
        for order in candidates:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                try:
                    res = self._fit_order(order)
                except Exception as exc:  # 收敛 / 奇异 / 数值问题
                    failures.append(f"{order}:{type(exc).__name__}")
                    continue
            aic = float(getattr(res, "aic", np.inf))
            if best is None or aic < best[1]:
                best = (order, aic, res)
        if best is None:
            raise InsufficientDataError(
                f"{self.name}: 所有候选阶数均未收敛，拒绝返回伪造结果（{len(failures)} 次失败）")
        self.order, self.aic, self.res = best
        self.failures = failures
        fitted = np.asarray(getattr(self.res, "fittedvalues", np.zeros(self._y.size)), dtype=float)
        self._fitted_values = fitted
        self.fitted = True
        return self

    def predict(self, horizon: int) -> ForecastOutput:
        if not self.fitted:
            raise RuntimeError(f"{self.name}: predict() before fit()")
        result = self.res.get_forecast(steps=horizon)
        mean = np.asarray(result.predicted_mean, dtype=float).ravel()
        extras = {"method": type(self).__name__.lower(), "order": list(self.order),
                  "aic": round(self.aic, 4), "failed_orders": len(self.failures)}
        return self._output(mean, extras=extras)


class ARIMAModelImpl(ARIMAModel):
    def _fit_order(self, order):
        SARIMAX = _statsmodels()
        model = SARIMAX(self._y, order=order, trend="c" if order[1] == 0 else "n",
                        enforce_stationarity=False, enforce_invertibility=False)
        return model.fit(disp=False, maxiter=60)


class SARIMAModel(ARIMAModel):
    """在非季节搜索的基础上叠加有界的（P,D,Q,m=7）季节网格。"""

    name = "sarima"
    family = "TS"
    requires = ("statsmodels",)
    cost_weight = 0.95
    min_obs = 42

    max_p = 1
    max_q = 1

    def _candidates(self) -> list[tuple[int, int, int]]:
        return [(1, 0, 1), (1, 1, 0), (0, 1, 1), (2, 1, 1), (1, 1, 1)]

    def fit(self, y: Sequence[float] | np.ndarray, X=None, config: ModelConfig | None = None):
        self.period = int((config.params if config else {}).get("period", 7))
        return super().fit(y, X, config)

    def _fit_order(self, order):
        SARIMAX = _statsmodels()
        seasonal = (1, 1, 0, self.period)
        model = SARIMAX(self._y, order=order, seasonal_order=seasonal, trend="n",
                        enforce_stationarity=False, enforce_invertibility=False)
        return model.fit(disp=False, maxiter=50)

    def predict(self, horizon: int) -> ForecastOutput:
        out = super().predict(horizon)
        out.extras["seasonal_order"] = [1, 1, 0, self.period]
        return out
