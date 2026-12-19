"""确定性的选品打分与利润计算（单独单测）。"""
from dataclasses import dataclass

DEFAULT_WEIGHTS = {"market_trend": 0.35, "competition": 0.35, "profit": 0.30}


def _num(value):
    """把数据库来的 Decimal 统一降成 float。

    金额列在库里是 NUMERIC（取回是 Decimal），而这一层是**分析口径**（打分/利润估算），
    全程用 float 计算。不在这里收口的话，Decimal * float 会直接抛
    ``TypeError: unsupported operand type(s)``（实测过一次线上 500）。
    """
    if value is None:
        return None
    return float(value) if not isinstance(value, (int, float)) else float(value)


@dataclass
class ProfitInput:
    net_revenue: float
    unit_cost: float | None
    units_sold: int
    platform_fee_rate: float = 0.15
    logistics_cost: float = 0.0
    currency: str = "CNY"


def calculate_profit(inp: ProfitInput) -> dict:
    """成本未知时**不得**换算成编造的利润。"""
    inp = ProfitInput(net_revenue=_num(inp.net_revenue) or 0.0,
                      unit_cost=_num(inp.unit_cost),
                      units_sold=int(inp.units_sold or 0),
                      platform_fee_rate=_num(inp.platform_fee_rate) or 0.0,
                      logistics_cost=_num(inp.logistics_cost) or 0.0,
                      currency=inp.currency)
    if inp.unit_cost is None:
        return {
            "cost_known": False,
            "net_revenue": round(inp.net_revenue, 2),
            "total_cost": None,
            "gross_profit": None,
            "operating_profit": None,
            "gross_margin": None,
            "currency": inp.currency,
            "warning": "商品成本未知，无法计算利润（不得伪造利润数据）",
        }
    goods_cost = inp.unit_cost * inp.units_sold
    platform_fee = inp.net_revenue * inp.platform_fee_rate
    total_cost = goods_cost + platform_fee + inp.logistics_cost
    gross_profit = inp.net_revenue - goods_cost
    operating_profit = inp.net_revenue - total_cost
    return {
        "cost_known": True,
        "net_revenue": round(inp.net_revenue, 2),
        "total_cost": round(total_cost, 2),
        "gross_profit": round(gross_profit, 2),
        "operating_profit": round(operating_profit, 2),
        "gross_margin": round(gross_profit / inp.net_revenue, 4) if inp.net_revenue else None,
        "currency": inp.currency,
        "breakdown": {"goods_cost": round(goods_cost, 2), "platform_fee": round(platform_fee, 2),
                      "logistics_cost": round(inp.logistics_cost, 2)},
        "warning": None,
    }


def normalize(value: float, low: float, high: float) -> float:
    if high <= low:
        return 50.0
    v = (value - low) / (high - low)
    return max(0.0, min(100.0, v * 100))


def calculate_score(*, net_sales_qty: int, net_revenue: float, competition_index: float | None,
                    trend_score: float | None, gross_margin: float | None,
                    weights: dict | None = None) -> dict:
    """0-100 分。缺失输入不参与加权平均，并被如实披露。"""
    net_revenue = _num(net_revenue) or 0.0
    competition_index = _num(competition_index)
    trend_score = _num(trend_score)
    gross_margin = _num(gross_margin)
    net_sales_qty = int(net_sales_qty or 0)
    w = dict(DEFAULT_WEIGHTS)
    if weights:
        w.update(weights)
    total_w = sum(w.values()) or 1.0
    breakdown = {}
    used = 0.0
    weighted = 0.0

    if trend_score is not None:
        s = max(0.0, min(100.0, float(trend_score)))
        breakdown["market_trend"] = {"score": round(s, 2), "weight": w["market_trend"]}
        weighted += s * w["market_trend"]
        used += w["market_trend"]
    else:
        breakdown["market_trend"] = {"score": None, "weight": w["market_trend"], "note": "缺少趋势数据"}

    if competition_index is not None:
        # 竞争指数越低越好
        s = max(0.0, min(100.0, 100.0 - float(competition_index) * 100))
        breakdown["competition"] = {"score": round(s, 2), "weight": w["competition"]}
        weighted += s * w["competition"]
        used += w["competition"]
    else:
        breakdown["competition"] = {"score": None, "weight": w["competition"], "note": "缺少竞争度数据"}

    if gross_margin is not None:
        s = normalize(float(gross_margin), 0.0, 0.6)
        breakdown["profit"] = {"score": round(s, 2), "weight": w["profit"]}
        weighted += s * w["profit"]
        used += w["profit"]
    else:
        breakdown["profit"] = {"score": None, "weight": w["profit"], "note": "缺少成本/毛利数据"}

    total = round(weighted / used, 2) if used else 0.0
    if total >= 75:
        rec = "PRODUCE"
    elif total >= 55:
        rec = "SUPPLEMENT"
    elif total >= 40:
        rec = "REVIEW"
    else:
        rec = "DELIST"
    return {
        "total_score": total,
        "breakdown": breakdown,
        "weights_used": {k: v for k, v in w.items() if breakdown.get(k, {}).get("score") is not None},
        "coverage": round(used / total_w, 2),
        "recommendation": rec,
        "note": "评分仅基于可用数据维度计算，缺失维度已在 breakdown 中标注",
    }
