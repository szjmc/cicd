"""算法注册表：名称 → 实现类 + 依赖可用性 + 序列化辅助。"""
from __future__ import annotations

import importlib

from app.algorithms.forecasting.algorithms import (
    ARIMAModelImpl, CrostonModel, HoltModel, HoltWintersModel, LightGBMModel, MovingAverageModel,
    NaiveModel, ProphetModel, RandomForestModel, SARIMAModel, SBAModel, SeasonalNaiveModel,
    SimpleExpSmoothing, TSBModel, WeightedMovingAverageModel, XGBoostModel,
)
from app.algorithms.forecasting.base import ForecastModel, ModelConfig, ModelUnavailable
from app.algorithms.forecasting.config import ALGORITHM_CATALOG, ALGORITHM_NAMES

REGISTRY: dict[str, type[ForecastModel]] = {
    "naive": NaiveModel,
    "seasonal_naive": SeasonalNaiveModel,
    "moving_average": MovingAverageModel,
    "weighted_ma": WeightedMovingAverageModel,
    "exp_smoothing": SimpleExpSmoothing,
    "holt": HoltModel,
    "holt_winters": HoltWintersModel,
    "arima": ARIMAModelImpl,
    "sarima": SARIMAModel,
    "random_forest": RandomForestModel,
    "lightgbm": LightGBMModel,
    "xgboost": XGBoostModel,
    "croston": CrostonModel,
    "sba": SBAModel,
    "tsb": TSBModel,
    "prophet": ProphetModel,
}

# 旧 model_type（forecast_model_definitions）→ 算法名，保证旧运行仍可用
LEGACY_MODEL_TYPES = {
    "MOVING_AVERAGE": "moving_average",
    "EXP_SMOOTHING": "exp_smoothing",
    "CROSTON": "croston",
    "LIGHTGBM": "lightgbm",
    "XGBOOST": "xgboost",
    "PROPHET": "prophet",
    "NAIVE": "naive",
    "SEASONAL_NAIVE": "seasonal_naive",
    "HOLT": "holt",
    "HOLT_WINTERS": "holt_winters",
    "ARIMA": "arima",
    "SARIMA": "sarima",
    "RANDOM_FOREST": "random_forest",
    "WEIGHTED_MA": "weighted_ma",
    "SBA": "sba",
    "TSB": "tsb",
}


def algorithm_available(name: str) -> tuple[bool, str | None]:
    """检查清单里声明的可选依赖是否可用。"""
    meta = ALGORITHM_CATALOG.get(name)
    if meta is None:
        return False, f"未知算法 {name}"
    for module in meta["requires"]:
        try:
            importlib.import_module(module)
        except Exception as exc:  # noqa: BLE001 —— 任何导入错误都视为不可用
            return False, f"依赖未安装: {module} ({type(exc).__name__})"
    if name == "prophet":
        return False, "prophet 为可选扩展，当前构建未集成训练路径"
    return True, None


def build_model(name: str, config: ModelConfig | None = None) -> ForecastModel:
    cls = REGISTRY.get(name)
    if cls is None:
        raise ValueError(f"UNKNOWN_ALGORITHM: {name}（可选: {', '.join(ALGORITHM_NAMES)}）")
    available, reason = algorithm_available(name)
    if not available:
        raise ModelUnavailable(f"MODEL_UNAVAILABLE: {name} — {reason}")
    model = cls()
    if config is not None:
        model.config = config
    return model


def catalog() -> list[dict]:
    """供 API/UI 使用的注册表清单：有什么、哪些真能跑、为什么不能跑。"""
    rows = []
    for name in ALGORITHM_NAMES:
        meta = ALGORITHM_CATALOG[name]
        available, reason = algorithm_available(name)
        rows.append({
            "algorithm": name, "label": meta["label"], "family": meta["family"],
            "requires": list(meta["requires"]), "supports_interval": meta["interval"],
            "supports_exog": meta["supports_exog"], "cost_weight": meta["cost"],
            "available": available, "unavailable_reason": reason,
        })
    return rows


def dependency_lock() -> dict[str, str]:
    """每个产物都记录版本，以便日后加载时能拒绝版本漂移。"""
    lock: dict[str, str] = {"python": __import__("sys").version.split()[0]}
    for module in ("numpy", "pandas", "sklearn", "statsmodels", "lightgbm", "xgboost"):
        try:
            mod = importlib.import_module(module)
            lock[module] = getattr(mod, "__version__", "unknown")
        except Exception:
            lock[module] = "absent"
    return lock
