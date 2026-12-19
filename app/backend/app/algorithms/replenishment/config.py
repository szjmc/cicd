"""
补货配置：服务水平、默认值、风险阈值。

补货引擎用到的每个数字都在这里（或 ``replenishment_rules`` 行里）声明，
计算器内部不内联任何魔法常量。
"""
from __future__ import annotations

from dataclasses import dataclass, field

# 服务水平 → z（双侧正态分位数）
Z_TABLE: dict[float, float] = {
    0.50: 0.0000,
    0.80: 0.8416,
    0.85: 1.0364,
    0.90: 1.2816,
    0.95: 1.6449,
    0.97: 1.8808,
    0.98: 2.0537,
    0.99: 2.3263,
}


def z_value(service_level: float) -> float:
    """就近查表的 z 值，非表内水平用有理近似。"""
    level = min(max(float(service_level), 0.5), 0.9999)
    nearest = min(Z_TABLE, key=lambda k: abs(k - level))
    if abs(nearest - level) < 1e-9:
        return Z_TABLE[nearest]
    # 适用于任意置信水平的 Beasley-Springer-Moro 近似
    import math
    p = 1.0 - level
    t = math.sqrt(-2.0 * math.log(p)) if p > 0 else 3.0
    return round(t - (2.515517 + 0.802853 * t + 0.010328 * t * t) /
                 (1.0 + 1.432788 * t + 0.189269 * t * t + 0.001308 * t ** 3), 4)


RISK_HIGH = "HIGH"
RISK_MEDIUM = "MEDIUM"
RISK_LOW = "LOW"

WARN_FORECAST_STALE = "STALE_FORECAST"
WARN_HORIZON_SHORT = "HORIZON_SHORT"
WARN_AVG_FALLBACK = "AVG_FALLBACK"
WARN_MOQ_APPLIED = "MOQ_APPLIED"
WARN_CASE_PACK = "CASE_PACK_ROUNDED"
WARN_CAPACITY_LIMITED = "CAPACITY_LIMITED"
WARN_BUDGET_LIMITED = "BUDGET_LIMITED"
WARN_STORAGE_LIMITED = "STORAGE_LIMITED"
WARN_SHELF_LIFE_RISK = "SHELF_LIFE_RISK"
WARN_TRANSFER_SUGGESTED = "TRANSFER_SUGGESTED"
WARN_NO_SUPPLIER = "NO_SUPPLIER_MATCHED"

SUGGESTION_PURCHASE = "PURCHASE"
SUGGESTION_TRANSFER = "TRANSFER"
SUGGESTION_NONE = "NONE"


@dataclass
class ReplenishmentConfig:
    service_level: float = 0.95
    review_period_days: int = 7
    # σd 窗口；标准差计算排除缺货日
    sigma_window_days: int = 30
    min_sigma_observations: int = 7
    forecast_max_age_days: int = 7
    allow_budget_override: bool = False
    budget_override_ratio: float = 0.0  # 例如 0.1 → 允许超出预算 10%
    transfer_cost_ratio: float = 0.6  # 调拨成本低于采购的 60% 时算"更便宜"
    default_lead_time_days: int = 30
    default_moq: int = 1
    default_case_pack: int = 1
    shelf_life_safety_factor: float = 0.85  # 最多占用 85% 保质期作为覆盖

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


@dataclass
class RuleConfig:
    """按组织的规则行（``replenishment_rules``）—— 带默认值解析。"""

    name: str = "默认补货规则"
    service_level: float = 0.95
    review_period_days: int = 7
    safety_days: int | None = None  # 旧式"覆盖天数"模式；为 None → 使用 σd 公式
    allow_budget_override: bool = False
    budget_limit: float | None = None
    budget_override_ratio: float = 0.0
    constraints: dict = field(default_factory=dict)
    rules_version: str = "rv1"

    @classmethod
    def from_row(cls, row) -> "RuleConfig":
        if row is None:
            return cls()
        constraints = dict(row.constraints or {})
        return cls(
            name=row.name,
            service_level=float(row.service_level or 0.95),
            review_period_days=int(row.review_period_days or 7),
            safety_days=(None if constraints.get("safety_days") in (None, "")
                         else int(constraints["safety_days"])),
            allow_budget_override=bool(row.allow_budget_override),
            budget_limit=(None if row.budget_limit is None else float(row.budget_limit)),
            budget_override_ratio=float(constraints.get("budget_override_ratio", 0.0)),
            constraints=constraints,
            rules_version=str(constraints.get("rules_version", "rv1")),
        )
