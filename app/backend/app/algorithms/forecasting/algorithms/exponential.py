"""
指数平滑家族：SES / Holt / Holt-Winters。

三者都按递推公式自行实现（不用黑盒库），因此拟合值、进而基于残差的预测区间
都是可检查的。平滑参数用确定性网格搜索、以一步 SSE 最小为准则选取。
"""
from __future__ import annotations

from typing import Sequence

import numpy as np

from app.algorithms.forecasting.base import ForecastModel, ForecastOutput, ModelConfig

_ALPHAS = tuple(round(a, 2) for a in np.arange(0.05, 1.0, 0.05))


class SimpleExpSmoothing(ForecastModel):
    """SES：只有水平项，多步预测为平值。"""

    name = "exp_smoothing"
    family = "TS"
    cost_weight = 0.35

    def fit(self, y: Sequence[float] | np.ndarray, X=None, config: ModelConfig | None = None):
        self._y = self._as_array(y)
        self.config = config or ModelConfig()
        fixed = self.config.params.get("alpha")
        if fixed is not None:
            self.alpha = float(fixed)
            level, fitted, sse = self._run(self.alpha)
        else:
            best = None
            for alpha in _ALPHAS:
                level, fitted, sse = self._run(alpha)
                if best is None or sse < best[3]:
                    best = (alpha, level, fitted, sse)
            self.alpha, level, fitted, sse = best
        self.level = float(level)
        self._fitted_values = np.asarray(fitted, dtype=float)
        self.fitted = True
        self.sse = float(sse)
        return self

    def _run(self, alpha: float) -> tuple[float, list[float], float]:
        level = float(self._y[0])
        fitted: list[float] = [level]
        sse = 0.0
        for value in self._y[1:]:
            error = float(value) - level
            sse += error * error
            level = alpha * float(value) + (1 - alpha) * level
            fitted.append(level)
        return level, fitted, sse

    def predict(self, horizon: int) -> ForecastOutput:
        if not self.fitted:
            raise RuntimeError("exp_smoothing: predict() before fit()")
        return self._output([self.level] * horizon,
                            extras={"method": "ses_level", "alpha": self.alpha,
                                    "level": self.level, "sse": self.sse})


class HoltModel(ForecastModel):
    """Holt 线性趋势（可选阻尼）—— 水平 + 趋势递推。"""

    name = "holt"
    family = "TS"
    cost_weight = 0.45

    def fit(self, y: Sequence[float] | np.ndarray, X=None, config: ModelConfig | None = None):
        self._y = self._as_array(y)
        self.config = config or ModelConfig()
        if self._y.size < 3:
            raise ValueError("holt: 至少需要 3 个观测")
        self.damped = bool(self.config.params.get("damped", False))
        self.phi = float(self.config.params.get("phi", 0.9)) if self.damped else 1.0
        fixed_a = self.config.params.get("alpha")
        fixed_b = self.config.params.get("beta")
        alphas = (float(fixed_a),) if fixed_a is not None else _ALPHAS
        betas = (float(fixed_b),) if fixed_b is not None else _ALPHAS
        best = None
        for alpha in alphas:
            for beta in betas:
                level, trend, fitted, sse = self._run(alpha, beta)
                if best is None or sse < best[4]:
                    best = (alpha, beta, level, trend, sse, fitted)
        self.alpha, self.beta, self.level, self.trend, self.sse, fitted = best
        self._fitted_values = np.asarray(fitted, dtype=float)
        self.fitted = True
        return self

    def _run(self, alpha: float, beta: float):
        level = float(self._y[0])
        trend = float(self._y[1] - self._y[0])
        fitted = [level, level + trend]
        sse = (float(self._y[1]) - fitted[1]) ** 2
        for value in self._y[1:]:
            forecast = level + self.phi * trend
            error = float(value) - forecast
            sse += error * error
            new_level = alpha * float(value) + (1 - alpha) * forecast
            new_trend = beta * (new_level - level) + (1 - beta) * self.phi * trend
            level, trend = new_level, new_trend
            fitted.append(level + self.phi * trend)
        return level, trend, fitted, sse

    def predict(self, horizon: int) -> ForecastOutput:
        if not self.fitted:
            raise RuntimeError("holt: predict() before fit()")
        values = []
        trend_component = 0.0
        for step in range(1, horizon + 1):
            trend_component += self.phi ** step * self.trend
            values.append(self.level + trend_component)
        return self._output(values, extras={"method": "holt_damped" if self.damped else "holt",
                                            "alpha": self.alpha, "beta": self.beta,
                                            "phi": self.phi, "level": self.level,
                                            "trend": self.trend, "sse": self.sse})


class HoltWintersModel(ForecastModel):
    """带周季节性（m=7）的 Holt-Winters，加法或乘法。"""

    name = "holt_winters"
    family = "TS"
    cost_weight = 0.60

    def fit(self, y: Sequence[float] | np.ndarray, X=None, config: ModelConfig | None = None):
        self._y = self._as_array(y)
        self.config = config or ModelConfig()
        self.period = int(self.config.params.get("period", 7))
        self.seasonal = str(self.config.params.get("seasonal", "add")).lower()
        if self._y.size < 2 * self.period:
            raise ValueError(f"holt_winters: 需要至少 {2 * self.period} 天历史")
        if self.seasonal == "mul" and np.any(self._y[: self.period * 2] <= 0):
            self.seasonal = "add"  # 乘法模式在零值上无定义，此处记录降级
        best = None
        for alpha in (0.2, 0.3, 0.4, 0.5, 0.7):
            for beta in (0.05, 0.1, 0.2):
                for gamma in (0.1, 0.2, 0.3, 0.5):
                    result = self._run(alpha, beta, gamma)
                    if result is None:
                        continue
                    level, trend, season, fitted, sse = result
                    if best is None or sse < best[5]:
                        best = (alpha, beta, gamma, level, trend, sse, season, fitted)
        if best is None:
            raise ValueError("holt_winters: 拟合失败（序列过短或全零）")
        (self.alpha, self.beta, self.gamma, self.level, self.trend,
         self.sse, self.season, fitted) = best
        self._fitted_values = np.asarray(fitted, dtype=float)
        self.fitted = True
        return self

    def _initial_season(self) -> np.ndarray:
        m = self.period
        if self._y.size < 2 * m:
            raise ValueError("holt_winters: 季节初始化需要 2 个周期")
        first = self._y[:m]
        overall = float(np.mean(first))
        if self.seasonal == "mul":
            base = np.where(first <= 0, 1.0, first / overall if overall else 1.0)
            return base
        return first - overall

    def _run(self, alpha: float, beta: float, gamma: float):
        m = self.period
        season = self._initial_season()
        base = float(np.mean(self._y[:m]))
        level = base
        trend = float((np.mean(self._y[m: 2 * m]) - base) / m)
        fitted = [float("nan")] * (2 * m)
        sse = 0.0
        start = 2 * m
        for i in range(start, self._y.size):
            seasonal = season[i % m]
            forecast = (level + trend) * (seasonal if self.seasonal == "mul" else 1.0) \
                if self.seasonal == "mul" else level + trend + seasonal
            value = float(self._y[i])
            error = value - forecast
            sse += error * error
            new_level = alpha * (value - seasonal) + (1 - alpha) * (level + trend)
            new_trend = beta * (new_level - level) + (1 - beta) * trend
            season[i % m] = gamma * (value - new_level) + (1 - gamma) * seasonal
            level, trend = new_level, new_trend
            fitted.append(forecast)
        return level, trend, season, fitted, sse

    def predict(self, horizon: int) -> ForecastOutput:
        if not self.fitted:
            raise RuntimeError("holt_winters: predict() before fit()")
        m = self.period
        n = self._y.size
        values = []
        for step in range(1, horizon + 1):
            seasonal = self.season[(n + step - 1) % m]
            base = self.level + step * self.trend
            values.append(base * seasonal if self.seasonal == "mul" else base + seasonal)
        return self._output(values, extras={"method": f"holt_winters_{self.seasonal}",
                                            "alpha": self.alpha, "beta": self.beta,
                                            "gamma": self.gamma, "period": m,
                                            "sse": self.sse})
