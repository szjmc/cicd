"""
多运输路线方案对比（海运 / 空运 / 铁路 / 卡航 / 公路）。

海报《补货预测 Agent v1.1》承诺「多路线方案对比（海运、空运、铁路、卡航、公路），
评估成本、时效与缺货风险」。这里把它落成**确定性**的计算：

* 每个路线的 ``lead_time_days`` 与 ``cost_per_unit`` 来自**数据库里的真实成本卡**
  （``replenishment_cost_cards``），路线本身由该成本卡的运输方式字段决定；
* 没有真实成本卡的路线**不会被编造**，只作为「无数据」列出并明确标注；
* 缺货风险由确定性公式给出：提前期越长、需求波动越大、覆盖天数越短，风险越高。

所有数量与金额都由本模块计算，**LLM 不参与任何数值决策**。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

# 运输方式 → 中文名。海报里的五种路线都在这里。
TRANSPORT_MODES: dict[str, str] = {
    "SEA": "海运",
    "AIR": "空运",
    "RAIL": "铁路",
    "TRUCK": "卡航",
    "ROAD": "公路",
}

# 每种运输方式的相对时效基线（天），用于在**缺少真实成本卡**时给出参考提前期。
# 明确标注为参考值，实际下单以成本卡里的真实提前期为准。
REFERENCE_LEAD_TIME_DAYS: dict[str, int] = {
    "SEA": 30,
    "AIR": 7,
    "RAIL": 18,
    "TRUCK": 12,
    "ROAD": 10,
}

# 风险等级阈值（缺货概率的定性分级）。
RISK_HIGH = 0.5
RISK_MEDIUM = 0.2


@dataclass
class RouteOption:
    """一条运输路线及其计算结果。"""

    mode: str                       # SEA|AIR|RAIL|TRUCK|ROAD
    mode_name: str                  # 中文名
    lead_time_days: int
    cost_per_unit: float
    currency: str = "USD"
    qty: int = 0
    transport_amount: float = 0.0
    arrives_in_stock_days: int = 0  # 预计到货并可售的日期偏移
    coverage_days: float = 0.0      # 到货时剩余覆盖天数
    stockout_probability: float = 0.0
    risk_level: str = "UNKNOWN"
    has_real_cost: bool = True
    data_source: str = "IMPORT"          # 成本卡来源：MOCK=演示数据，IMPORT=人工录入
    supplier_name: str | None = None
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "mode": self.mode,
            "mode_name": self.mode_name,
            "lead_time_days": self.lead_time_days,
            "cost_per_unit": round(self.cost_per_unit, 4),
            "currency": self.currency,
            "qty": self.qty,
            "transport_amount": round(self.transport_amount, 2),
            "arrives_in_stock_days": self.arrives_in_stock_days,
            "coverage_days": round(self.coverage_days, 2),
            "stockout_probability": round(self.stockout_probability, 4),
            "risk_level": self.risk_level,
            "has_real_cost": self.has_real_cost,
            "data_source": self.data_source,
            "supplier_name": self.supplier_name,
            "notes": self.notes,
        }


def risk_level(probability: float) -> str:
    """把缺货概率映射为定性等级。"""
    if probability >= RISK_HIGH:
        return "HIGH"
    if probability >= RISK_MEDIUM:
        return "MEDIUM"
    return "LOW"


def stockout_probability(demand_mean: float, demand_sigma: float, lead_time_days: int,
                         available: float, qty: int) -> float:
    """
    缺货概率的确定性近似（正态近似下的服务水平）。

    * 提前期内需求服从 ``N(demand_mean * lead_time, demand_sigma * sqrt(lead_time))``；
    * 若到货后可售量（available + qty）低于需求期望，则必然缺货；
    * 否则用正态分位数算出「到货时库存为负」的概率。

    这里**不假设分布一定成立**：``demand_mean <= 0`` 时按 0 处理（没有需求就没有缺货风险）。
    """
    if demand_mean <= 0:
        return 0.0
    horizon_demand = demand_mean * max(0, lead_time_days)
    if horizon_demand <= 0:
        return 0.0
    supply = available + max(0, qty)
    if supply < horizon_demand:
        # 到货量不足以覆盖提前期需求：按缺口比例给出下界，恒 >= RISK_HIGH。
        shortfall = (horizon_demand - supply) / horizon_demand
        return min(1.0, max(RISK_HIGH, shortfall))
    sigma = max(0.0, demand_sigma) * math.sqrt(max(1, lead_time_days))
    if sigma <= 0:
        return 0.0
    z = (supply - horizon_demand) / sigma
    # 标准正态累积分布的近似（Acklam 精度足够，误差 < 1e-7）。
    return round(1.0 - _norm_cdf(z), 6)


def _norm_cdf(x: float) -> float:
    """标准正态累积分布函数（误差函数近似，精度约 1e-7）。"""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def build_route_options(*, qty: int, demand_mean: float, demand_sigma: float,
                        available: float, review_period_days: int = 0,
                        cost_cards: list[dict] | None = None) -> list[RouteOption]:
    """
    构造各路线的对比方案。

    ``cost_cards`` 为真实成本卡列表，每项需包含：
    ``{"transport_mode": "SEA", "lead_time_days": 30, "logistics_cost_per_unit": 2.5, "currency": "USD"}``。
    没有成本卡的路线会以 ``has_real_cost=False`` 列出（仅给参考提前期），不编造成本。
    """
    cards = cost_cards or []
    by_mode: dict[str, dict] = {}
    for card in cards:
        mode = str(card.get("transport_mode") or "").upper()
        if mode in TRANSPORT_MODES and mode not in by_mode:
            by_mode[mode] = card

    options: list[RouteOption] = []
    for mode, mode_name in TRANSPORT_MODES.items():
        card = by_mode.get(mode)
        if card:
            lead_time = int(card.get("lead_time_days") or REFERENCE_LEAD_TIME_DAYS[mode])
            cost = float(card.get("logistics_cost_per_unit") or 0.0)
            currency = card.get("currency") or "USD"
            has_real = True
            source = card.get("data_source") or "IMPORT"
            notes = ["提前期与单件物流成本来自真实成本卡"]
            if source == "MOCK":
                # 演示数据必须显式标注，否则会被当成真实报价。
                notes.append("该成本卡是演示数据（MOCK），不代表真实报价")
        else:
            lead_time = REFERENCE_LEAD_TIME_DAYS[mode]
            cost = 0.0
            currency = "USD"
            has_real = False
            notes = ["未配置该运输方式的真实成本卡：提前期为参考值，成本未知，不参与择优结论"]

        horizon = lead_time + max(0, review_period_days)
        probability = stockout_probability(demand_mean, demand_sigma, horizon, available, qty)
        coverage = ((available + qty - demand_mean * horizon) / demand_mean) if demand_mean > 0 else 0.0
        options.append(RouteOption(
            mode=mode,
            mode_name=mode_name,
            lead_time_days=lead_time,
            cost_per_unit=cost,
            currency=currency,
            qty=qty,
            transport_amount=round(cost * qty, 2),
            arrives_in_stock_days=horizon,
            coverage_days=coverage,
            stockout_probability=probability,
            risk_level=risk_level(probability),
            has_real_cost=has_real,
            data_source=(card.get("data_source") or "IMPORT") if card else "NONE",
            supplier_name=(card.get("supplier_name") if card else None),
            notes=notes,
        ))
    return options


def compare_routes(options: list[RouteOption]) -> dict:
    """
    对比各路线并给出结论。

    * 只有 ``has_real_cost=True`` 的路线参与「推荐」结论 —— 没有真实成本的路线不参与择优；
    * 推荐规则：先看缺货风险（越低越好），再比总成本（越低越好），再比时效（越短越好）。
    """
    real = [o for o in options if o.has_real_cost]
    verdict = None
    if real:
        best = sorted(real, key=lambda o: (o.risk_level == "HIGH",
                                           -o.stockout_probability,
                                           o.transport_amount,
                                           o.lead_time_days))[0]
        verdict = {
            "recommended_mode": best.mode,
            "recommended_mode_name": best.mode_name,
            "cost_per_unit": best.cost_per_unit,
            "currency": best.currency,
            "transport_amount": best.transport_amount,
            "lead_time_days": best.lead_time_days,
            "stockout_probability": best.stockout_probability,
            "risk_level": best.risk_level,
            "data_source": best.data_source,
            "reason": (f"{best.mode_name} 的缺货风险 {best.risk_level}"
                       f"（{best.stockout_probability:.1%}），"
                       f"单件物流成本 {best.currency} {best.cost_per_unit:,.2f}"
                       f"（{best.qty} 件合计 {best.currency} {best.transport_amount:,.2f}），"
                       f"提前期 {best.lead_time_days} 天"),
        }
    return {
        "options": [o.as_dict() for o in options],
        "verdict": verdict,
        "compared_count": len(options),
        "costed_count": len(real),
        "notice": "成本与提前期只来自真实成本卡；未配置成本的路线仅作参考，不参与择优。",
    }
