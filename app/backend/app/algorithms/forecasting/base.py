"""
预测算法框架 —— 纯 Python/NumPy/Pandas，不依赖 FastAPI 与 SQLAlchemy。

``app.algorithms.forecasting.algorithms`` 里的每个算法都实现 :class:`ForecastModel`。
调用方（service 层）传入 NumPy 数组、取回 :class:`ForecastOutput` 数据类，
因此算法可独立单测，且不产生任何 ORM 副作用。
"""
from __future__ import annotations

import abc
import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np
import pandas as pd

FEATURE_VERSION = "fv1"  # 当 feature_engineering 输出变化时递增


# --------------------------------------------------------------------------- 错误
class ForecastError(Exception):
    """预测引擎领域异常的基类。"""


class InsufficientDataError(ForecastError):
    """可用于建模/评估的历史不足。"""


class DataLeakageError(ForecastError):
    """时间戳不早于目标值的特征 —— 训练必须严格因果。"""


class ModelUnavailable(ForecastError):
    """可选依赖缺失（例如 prophet）。绝不悄悄降级。"""


class ModelNotBetterThanBaseline(ForecastError):
    """保留给希望按兜底分支逻辑判断、而不是读标志位的调用方。"""


# --------------------------------------------------------------------------- 配置
@dataclass
class ModelConfig:
    """单个模型的配置。``params`` 与算法相关，且始终可 JSON 序列化。"""

    horizon: int = 7
    params: dict[str, Any] = field(default_factory=dict)
    random_seed: int = 7
    horizon_step: int = 7  # 供 ML 直接多步/多输出模型使用

    def merged(self, **overrides: Any) -> "ModelConfig":
        params = {**self.params, **{k: v for k, v in overrides.items() if v is not None}}
        return ModelConfig(horizon=self.horizon, params=params,
                           random_seed=self.random_seed, horizon_step=self.horizon_step)


# --------------------------------------------------------------------------- 输出
@dataclass
class IntervalResult:
    lower: list[float]
    upper: list[float]
    method: str  # RESIDUAL_QUANTILE | RESIDUAL_SIGMA | BACKTEST_ERROR | NONE（残差分位|残差标准差|回测误差|无区间）
    level: float = 0.8
    coverage: float | None = None  # 实测值，而非假设值

    def as_dict(self) -> dict[str, Any]:
        return {"lower": self.lower, "upper": self.upper, "method": self.method,
                "level": self.level, "coverage": self.coverage}


@dataclass
class ForecastOutput:
    """点预测 + 可选区间 + 来源信息。"""

    mean: list[float]
    intervals: IntervalResult | None = None
    clipped_negative: int = 0
    extras: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {"mean": self.mean, "clipped_negative": self.clipped_negative,
                "intervals": self.intervals.as_dict() if self.intervals else None,
                "extras": self.extras}


@dataclass
class Metrics:
    """指标包。``None`` 永远表示*不可用*，绝不是零。"""

    mae: float | None
    rmse: float | None
    wape: float | None
    bias: float | None
    mape: float | None
    sample_size: int
    status: str = "OK"  # OK | UNAVAILABLE_ZERO_ACTUAL | UNAVAILABLE_EMPTY（正常 | 实际值全零不可算 | 数据为空）
    excluded: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {"mae": self.mae, "rmse": self.rmse, "wape": self.wape, "bias": self.bias,
                "mape": self.mape, "sample_size": self.sample_size, "status": self.status,
                "excluded": self.excluded}


# --------------------------------------------------------------------------- 编码器
def _encode(value: Any) -> Any:
    """JSON 安全编码，保证 numpy 数组 / 标量 / 元组可往返还原。"""
    if isinstance(value, np.ndarray):
        return {"__ndarray__": [_encode(v) for v in value.tolist()]}
    if isinstance(value, (np.floating, np.integer)):
        return float(value) if isinstance(value, np.floating) else int(value)
    if isinstance(value, tuple):
        return {"__tuple__": [_encode(v) for v in value]}
    if isinstance(value, dict):
        return {str(k): _encode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_encode(v) for v in value]
    if isinstance(value, (int, float, str, bool)) or value is None:
        return value
    return repr(value)


def _decode(value: Any) -> Any:
    if isinstance(value, dict):
        if "__ndarray__" in value:
            return np.asarray([_decode(v) for v in value["__ndarray__"]], dtype=float)
        if "__tuple__" in value:
            return tuple(_decode(v) for v in value["__tuple__"])
        return {k: _decode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_decode(v) for v in value]
    return value


# --------------------------------------------------------------------------- 基础模型
class ForecastModel(abc.ABC):
    """16 个算法的统一接口。"""

    name: str = "base"
    family: str = "BASE"  # BASELINE | TS | ML | INTERMITTENT | OPTIONAL（基线|时序|机器学习|间歇需求|可选）
    requires: tuple[str, ...] = ()  # 例如 ("lightgbm",)
    supports_interval: bool = True
    uses_exog: bool = False
    cost_weight: float = 1.0  # 路由器使用的相对训练/预测成本

    def __init__(self) -> None:
        self.config: ModelConfig = ModelConfig()
        self.fitted: bool = False
        self._y: np.ndarray = np.empty(0)
        self._fitted_values: np.ndarray | None = None

    # -- 生命周期 -----------------------------------------------------------
    @abc.abstractmethod
    def fit(self, y: Sequence[float] | np.ndarray, X: pd.DataFrame | None = None,
            config: ModelConfig | None = None) -> "ForecastModel":
        """在严格历史序列上拟合（索引截止到最后一个已知日）。"""

    @abc.abstractmethod
    def predict(self, horizon: int) -> ForecastOutput:
        """预测未来 ``horizon`` 步。点值不得为负。"""

    # -- 辅助函数 -----------------------------------------------------------
    def innovations(self) -> np.ndarray:
        """样本内残差（y − 拟合值）。模型没有拟合值时为空。"""
        if self._fitted_values is None or self._y.size == 0:
            return np.empty(0)
        n = min(self._y.size, self._fitted_values.size)
        return self._y[-n:] - self._fitted_values[-n:]

    def _as_array(self, y: Sequence[float] | np.ndarray) -> np.ndarray:
        arr = np.asarray(list(y) if not isinstance(y, np.ndarray) else y, dtype=float).ravel()
        if arr.size == 0:
            raise InsufficientDataError(f"{self.name}: 序列为空，无法拟合")
        if not np.all(np.isfinite(arr)):
            arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
        return np.clip(arr, 0.0, None)

    @staticmethod
    def _clip(values: Sequence[float] | np.ndarray) -> tuple[list[float], int]:
        arr = np.asarray(values, dtype=float)
        negatives = int((arr < 0).sum())
        arr = np.clip(arr, 0.0, None)
        arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
        return [round(float(v), 6) for v in arr], negatives

    def _output(self, values: Sequence[float], extras: dict[str, Any] | None = None,
                intervals: IntervalResult | None = None) -> ForecastOutput:
        clipped, negatives = self._clip(values)
        return ForecastOutput(mean=clipped, intervals=intervals,
                              clipped_negative=negatives, extras=extras or {})

    # -- 序列化（只处理字节；MinIO 上传在 service 层完成） --
    serialization_format: str = "JSON_TREE"  # statsmodels / sklearn 估计器使用 PICKLE

    def state(self) -> dict[str, Any]:
        """所有实例属性，JSON 编码（数组转 Python 列表）。"""
        payload: dict[str, Any] = {}
        for key, value in self.__dict__.items():
            if key == "config":
                continue
            payload[key] = _encode(value)
        payload["_config_params"] = self.config.params
        payload["_config_seed"] = self.config.random_seed
        payload["_config_horizon_step"] = self.config.horizon_step
        return payload

    def restore_state(self, state: dict[str, Any]) -> "ForecastModel":
        for key, value in state.items():
            if key.startswith("_config_"):
                continue
            setattr(self, key, _decode(value))
        self.config.params = dict(state.get("_config_params") or {})
        self.config.random_seed = int(state.get("_config_seed", 7))
        self.config.horizon_step = int(state.get("_config_horizon_step", 7))
        self.fitted = True
        return self

    def serialize(self) -> bytes:
        """确定性 JSON 载荷（sort_keys → 重新序列化后字节完全一致）。"""
        payload = {"state": self.state(), "class": type(self).__name__}
        return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")

    @staticmethod
    def payload_hash(blob: bytes) -> str:
        return hashlib.sha256(blob).hexdigest()

    def __repr__(self) -> str:  # pragma: no cover —— 调试用
        return f"<{type(self).__name__} name={self.name} fitted={self.fitted}>"
