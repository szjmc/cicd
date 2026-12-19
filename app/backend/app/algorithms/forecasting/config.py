"""
可配置阈值与路由权重（依据 阶段一 §2 / §6）。

数值集中在这里，可按组织通过 ``forecast_tasks.parameters`` /
``forecast_model_versions.evaluation_metrics`` 覆盖；算法内部不内联任何魔法数字。
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class DemandThresholds:
    """Syntetos-Boylan 式分界，加上趋势/季节性强度闸门。"""

    adi_intermittent: float = 1.32
    cv2_intermittent: float = 0.49
    trend_strength_min: float = 0.30
    seasonality_strength_min: float = 0.30
    cv_stable_max: float = 0.30
    new_product_min_days: int = 28
    min_history_days: int = 28  # 低于该值 → 走 NEW_PRODUCT 策略
    season_period: int = 7

    def as_dict(self) -> dict[str, float]:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


@dataclass(frozen=True)
class DataQualityThresholds:
    """硬性闸门：一旦触发，任务直接拒绝建模，而不是产出噪声。"""

    new_product_min_observations: int = 7  # 借用需求路径只需要一周数据
    max_missing_ratio: float = 0.40
    max_stockout_ratio: float = 0.50
    min_effective_observations: int = 14
    outlier_mad_z: float = 3.5  # 用稳健 z 分数（MAD）标记 is_outlier
    winsorize_quantile: float = 0.99

    def as_dict(self) -> dict[str, float]:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


@dataclass(frozen=True)
class RouterWeights:
    """score = Σ w·(rank) − stability − cost + business_fit（分数越低越好）。"""

    wape: float = 0.40
    mae: float = 0.15
    rmse: float = 0.15
    bias: float = 0.10
    stability: float = 0.10
    cost: float = 0.05
    business_fit: float = 0.05
    min_improvement: float = 0.02  # 相对 seasonal naive 至少提升 2% WAPE 才认为模型有效


@dataclass(frozen=True)
class ForecastConfig:
    thresholds: DemandThresholds = field(default_factory=DemandThresholds)
    quality: DataQualityThresholds = field(default_factory=DataQualityThresholds)
    weights: RouterWeights = field(default_factory=RouterWeights)
    default_history_days: int = 180
    backtest_folds: int = 4
    allowed_horizons: tuple[int, ...] = (7, 14, 30)
    interval_level: float = 0.8
    random_seed: int = 7
    stockout_mode: str = "CENSORED_UPPER_BOUND"  # CENSORED_UPPER_BOUND | DROP（按上界截断 | 直接丢弃）
    new_product_conservative_factor: float = 0.85  # NEW_PRODUCT（新品）：借用相似品需求并收缩
    min_train_observations: int = 21
    candidates: dict[str, tuple[str, ...]] = field(default_factory=lambda: {
        "SMOOTH": ("moving_average", "weighted_ma", "exp_smoothing", "arima",
                   "lightgbm", "seasonal_naive"),
        "INTERMITTENT": ("croston", "sba", "tsb", "seasonal_naive"),
        "SEASONAL": ("seasonal_naive", "holt_winters", "sarima", "lightgbm", "arima"),
        "TRENDING": ("holt", "arima", "lightgbm", "xgboost", "moving_average"),
        "VOLATILE": ("exp_smoothing", "random_forest", "lightgbm", "xgboost",
                     "moving_average"),
        "NEW_PRODUCT": ("moving_average", "exp_smoothing", "weighted_ma"),
        "MANUAL": (),
    })

    def candidates_for(self, profile: str) -> tuple[str, ...]:
        return self.candidates.get(profile, self.candidates["SMOOTH"])


DEFAULT_CONFIG = ForecastConfig()

# 按家族的成本权重（相对值，供路由惩罚使用）
FAMILY_COST = {"BASELINE": 0.15, "INTERMITTENT": 0.20, "TS": 0.65, "ML": 1.0, "OPTIONAL": 1.2}

# 算法 →（家族, 依赖, 是否支持区间, 成本权重, 描述）
ALGORITHM_CATALOG: dict[str, dict] = {
    "naive": {"family": "BASELINE", "requires": (), "interval": True, "cost": 0.10,
              "label": "Naive（最后观测值外推）", "supports_exog": False},
    "seasonal_naive": {"family": "BASELINE", "requires": (), "interval": True, "cost": 0.12,
                       "label": "Seasonal Naive（lag=7 周期复用）", "supports_exog": False},
    "moving_average": {"family": "BASELINE", "requires": (), "interval": True, "cost": 0.15,
                       "label": "Moving Average（窗口可配）", "supports_exog": False},
    "weighted_ma": {"family": "BASELINE", "requires": (), "interval": True, "cost": 0.18,
                    "label": "Weighted MA（线性递减权重）", "supports_exog": False},
    "exp_smoothing": {"family": "TS", "requires": (), "interval": True, "cost": 0.35,
                      "label": "SES（α 网格最小化 SSE）", "supports_exog": False},
    "holt": {"family": "TS", "requires": (), "interval": True, "cost": 0.45,
             "label": "Holt（水平+趋势，可阻尼）", "supports_exog": False},
    "holt_winters": {"family": "TS", "requires": (), "interval": True, "cost": 0.60,
                     "label": "Holt-Winters（加法/乘法季节，m=7）", "supports_exog": False},
    "arima": {"family": "TS", "requires": ("statsmodels",), "interval": True, "cost": 0.80,
              "label": "ARIMA（AIC 定阶，收敛失败回退）", "supports_exog": False},
    "sarima": {"family": "TS", "requires": ("statsmodels",), "interval": True, "cost": 0.95,
               "label": "SARIMA（含季节项 m=7）", "supports_exog": False},
    "random_forest": {"family": "ML", "requires": ("sklearn",), "interval": True, "cost": 0.90,
                      "label": "RandomForest（多输出直接多步）", "supports_exog": True},
    "lightgbm": {"family": "ML", "requires": ("lightgbm",), "interval": True, "cost": 1.00,
                 "label": "LightGBM（直接多步 + 单调约束可选）", "supports_exog": True},
    "xgboost": {"family": "ML", "requires": ("xgboost",), "interval": True, "cost": 1.05,
                "label": "XGBoost（同特征横向对照）", "supports_exog": True},
    "croston": {"family": "INTERMITTENT", "requires": (), "interval": True, "cost": 0.25,
                "label": "Croston（间隔+需求量分别平滑）", "supports_exog": False},
    "sba": {"family": "INTERMITTENT", "requires": (), "interval": True, "cost": 0.25,
            "label": "SBA（Croston × 0.95 无偏修正）", "supports_exog": False},
    "tsb": {"family": "INTERMITTENT", "requires": (), "interval": True, "cost": 0.28,
            "label": "TSB（含零需求发生概率）", "supports_exog": False},
    "prophet": {"family": "OPTIONAL", "requires": ("prophet",), "interval": True, "cost": 1.20,
                "label": "Prophet（可选依赖，未安装则显式不可用）", "supports_exog": True},
}

ALGORITHM_NAMES: tuple[str, ...] = tuple(ALGORITHM_CATALOG)
