"""
旧版预测辅助函数 —— 现在只是阶段四引擎的薄适配层。

历史上本模块自带 MA / SES / Croston 实现。阶段四之后这些算法已迁到
``app.algorithms.forecasting``（16 个算法，带回测与版本管理），
因此下面的辅助函数改为**委托**调用，不再复制公式：一套实现、一套测试、一种行为。

为兼容既有 ``/sales-forecast/*`` 接口与 ``forecast_runs`` 表而保留；新代码请调用 ``ForecastService``。
"""
from __future__ import annotations

from app.algorithms.forecasting.base import (ModelConfig, ModelUnavailable,  # noqa: F401 —— 导入但未使用（此处为注册副作用）
                                             InsufficientDataError)
from app.algorithms.forecasting.evaluation import compute_metrics
from app.algorithms.forecasting.model_registry import (LEGACY_MODEL_TYPES, algorithm_available,
                                                       build_model)


def _run(algorithm: str, history: list[float], horizon: int, params: dict | None = None,
         horizon_step: int | None = None) -> list[float]:
    config = ModelConfig(horizon=horizon, params={**(params or {}),
                                                  "train_horizon": horizon_step or horizon})
    model = build_model(algorithm, config)
    model.fit(history, None, config)
    return model.predict(horizon).mean


def moving_average(history: list[float], horizon: int, window: int = 7) -> list[float]:
    return _run("moving_average", history, horizon, {"window": window})


def exp_smoothing(history: list[float], horizon: int, alpha: float = 0.3) -> list[float]:
    return _run("exp_smoothing", history, horizon, {"alpha": alpha})


def croston(history: list[float], horizon: int, alpha: float = 0.1) -> list[float]:
    return _run("croston", history, horizon, {"alpha": alpha})


def require_optional_model(model_type: str) -> bool:
    """所映射算法的依赖确实已安装时返回 True。"""
    algorithm = LEGACY_MODEL_TYPES.get(model_type.upper(), model_type.lower())
    available, _reason = algorithm_available(algorithm)
    return available


def predict(model_type: str, history: list[float], horizon: int,
            config: dict | None = None) -> list[float]:
    """旧入口：``MOVING_AVERAGE`` / ``LIGHTGBM`` / ... → 真实算法。"""
    cfg = config or {}
    algorithm = LEGACY_MODEL_TYPES.get(str(model_type).upper(), str(model_type).lower())
    available, reason = algorithm_available(algorithm)
    if not available:
        raise RuntimeError(f"DEPENDENCY_MISSING: 模型 {model_type} 不可执行 — {reason}")
    params = {}
    for key in ("window", "alpha", "beta", "period", "seasonal", "n_estimators", "learning_rate"):
        if key in cfg:
            params[key] = cfg[key]
    return _run(algorithm, history, horizon, params)


def evaluate(actual: list[float], predicted: list[float]) -> dict:
    """
    旧版指标契约：WAPE/MAPE 以**百分数**返回（为老调用方保留）。

    可用性绝不伪造：当 Σ实际 = 0 时，WAPE 为 ``None`` 并附带显式的 ``status`` 字符串，
    而不是返回 0 或 inf。

    """
    metrics = compute_metrics(actual, predicted)
    payload = metrics.as_dict()
    for key in ("wape", "mape"):
        if payload.get(key) is not None:
            payload[key] = round(payload[key] * 100, 4)
    return payload
