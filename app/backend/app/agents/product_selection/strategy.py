"""动态选品策略引擎：分维度评分 + 硬性阻断（需求 §5、§7）。

两条不能被评分绕过的规则：

1. **硬性门槛先于综合评分**：利润率不达标、合规命中强制限制、关键成本缺失
   → `verdict = BLOCKED`，哪怕综合分 95 也不放过（§5 末段）。
2. **分项拿不到就给 None**：没有公开购买量、没有货源、没有风险检查，
   对应分项是「未知」而不是 0——否则综合分会把「不了解」当成「很差」。

情景模拟（§7）里的蒙特卡洛是**模拟值**：输出必须带假设、输入来源和不确定性说明，
不能当成真实经营结果（本模块所有输出都带 `value_type='SIMULATED'`）。
"""
from __future__ import annotations

import random

from app.agents.product_selection.pricing import CostInput, compute_cost

WEIGHT_LABELS = {
    "demand": "市场需求",
    "competition": "竞争力",
    "supply": "供应链稳定性",
    "compliance": "贸易与合规风险",
}

DEFAULT_WEIGHTS = {"demand": 0.30, "competition": 0.25, "supply": 0.25, "compliance": 0.20}


# ------------------------------------------------------------------ 评分
def score_demand(item) -> tuple[float | None, str]:
    low = item.monthly_bought_low
    if low is None:
        return None, "无公开购买量（原文未展示或采集失败）→ 需求分未知"
    if low >= 900:
        s = 95
    elif low >= 700:
        s = 88
    elif low >= 500:
        s = 80
    elif low >= 300:
        s = 70
    elif low >= 100:
        s = 55
    else:
        s = 40
    # 变体未确认归属时下调并说明（不能拿父体总量满足单品门槛）
    if not item.variant_confirmed and item.variant_role != "STANDALONE":
        return round(s * 0.8, 1), f"购买量归属未确认（变体），按 {s}×0.8 折减"
    return float(s), f"公开购买量下限 {low}（区间 {item.monthly_bought_low}–{item.monthly_bought_high}）"


def score_competition(item) -> tuple[float | None, str]:
    rank = item.rank
    if rank is None:
        return None, "无类目排名 → 竞争力分未知"
    if rank <= 2000:
        s, note = 92, "类目排名极靠前（竞争激烈但需求验证充分）"
    elif rank <= 10000:
        s, note = 84, "类目排名靠前"
    elif rank <= 50000:
        s, note = 72, "类目排名中等"
    elif rank <= 100000:
        s, note = 60, "类目排名偏后"
    else:
        s, note = 45, "类目排名靠后"
    return float(s), f"{note}（rank={rank}）"


def score_supply(offers: list) -> tuple[float | None, str]:
    if not offers:
        return None, "无 1688 货源记录 → 供应链分未知"
    matched = [o for o in offers if getattr(o, "spec_matched", False)]
    if not matched:
        return 40.0, f"有 {len(offers)} 条报价但规格未核对，不能直接采用"
    lead = [o.lead_time_days for o in matched if getattr(o, "lead_time_days", None)]
    moq = [o.moq for o in matched if getattr(o, "moq", None)]
    s = 60.0
    if len(matched) >= 2:
        s += 15
    if lead:
        s += 15 if max(lead) <= 15 else (5 if max(lead) <= 25 else -10)
    if moq:
        s += 10 if min(moq) <= 200 else 0
    return min(100.0, s), (f"{len(matched)} 条已核对规格货源，交期 {lead or '未知'}，MOQ {moq or '未知'}")


def score_compliance(risks: list) -> tuple[float | None, str]:
    """风险检查字段口径：`conclusion`（CLEAR/RISK/UNKNOWN）+ `similarity_level`（NONE/LOW/MEDIUM/HIGH）。"""
    if not risks:
        return None, "未做风险检查 → 合规分未知（≠ 无风险）"
    conclusions = [getattr(r, "conclusion", None) for r in risks]
    levels = [getattr(r, "similarity_level", None) for r in risks]
    if any(c in (None, "UNKNOWN") for c in conclusions):
        return None, "风险检查结果不完整（存在未出结论的检查项）"
    if "RISK" in conclusions or "HIGH" in levels:
        hits = [r for r in risks if getattr(r, "conclusion", None) == "RISK"]
        return 20.0, f"存在 {len(hits)} 条 RISK 线索（商标/专利命中 ≠ 侵权，需人工判定）"
    if "MEDIUM" in levels:
        return 55.0, "存在 MEDIUM 级相似线索，需人工判断"
    if "LOW" in levels:
        return 75.0, "仅 LOW 级线索"
    if all(l == "NONE" for l in levels):
        return 90.0, "已检查项均未发现线索（未检索到 ≠ 保证无风险）"
    return None, "风险检查结果不完整"


def score_item(item, *, offers: list, risks: list, cost_model, weights: dict | None = None,
               margin_threshold: float = 0.30) -> dict:
    """返回分项分、综合分与结论。硬性门槛优先于综合分。"""
    weights = weights or DEFAULT_WEIGHTS
    total_w = sum(v for v in weights.values() if v)
    dims = {}
    dims["demand"] = score_demand(item)
    dims["competition"] = score_competition(item)
    dims["supply"] = score_supply(offers)
    dims["compliance"] = score_compliance(risks)

    parts, missing = [], []
    for key, (score, note) in dims.items():
        w = weights.get(key) or 0
        if score is None:
            missing.append(WEIGHT_LABELS.get(key, key))
        else:
            parts.append(score * w)
    composite = (round(sum(parts) / total_w, 1) if not missing and total_w else None)

    # ---- 硬性阻断（评分再高也不能绕过）
    blocks, checks = [], {}
    margin = cost_model.margin if cost_model else None
    checks["margin"] = margin
    checks["margin_threshold"] = margin_threshold
    if margin is None:
        blocks.append("利润无法测算（关键成本缺项），不能因评分高而放行")
    elif margin < margin_threshold:
        blocks.append(f"净利率 {margin:.1%} < 门槛 {margin_threshold:.0%}（评分不得绕过利润门槛）")
    if cost_model is not None and cost_model.missing_inputs:
        blocks.append(f"成本缺项：{', '.join(cost_model.missing_inputs)}")
    if any(getattr(r, "conclusion", None) == "RISK" for r in risks):
        blocks.append("存在 HIGH 级合规/知识产权线索，需人工与法务确认")
    if item.fulfillment in (None, "", "UNKNOWN"):
        blocks.append("发货模式未知，无法判定适用成本口径")

    verdict = "BLOCKED" if blocks else ("REVIEW" if composite is None else "PASS")
    return {
        "item_id": item.id, "asin": item.asin, "title": item.title,
        "dimensions": {k: {"score": v[0], "note": v[1], "weight": weights.get(k)}
                       for k, v in dims.items()},
        "composite": composite,
        "composite_note": ("分项齐全，按权重加权" if composite is not None
                           else f"分项缺失（{', '.join(missing)}），综合分不给结论而非填 0"),
        "checks": checks,
        "blocked_by": blocks,
        "verdict": verdict,
    }


# ------------------------------------------------------------------ 情景模拟
# ⚠️ D5 起：四情景默认参数的**唯一来源是 `scenario_profiles` 表**
# （`app/services/scenario_service.py`）。下面这份只作为「库表为空」时的引导默认值，
# 由 `ScenarioService.ensure_defaults()` 写入数据库；运行期不再从代码里取默认值。
# 保留它只是为了兼容老的直接调用（如单测）与首次初始化，不要在这里调参。
SCENARIO_DEFAULTS = {
    "NORMAL": {"logistics_pct": 0.0, "purchase_pct": 0.0, "fx_pct": 0.0, "tariff_pct": 0.0,
               "platform_fee_pct": 0.0, "price_pct": 0.0, "ad_pct": 0.0},
    "OPTIMISTIC": {"logistics_pct": -0.08, "purchase_pct": -0.05, "fx_pct": -0.02,
                   "tariff_pct": 0.0, "platform_fee_pct": 0.0, "price_pct": 0.05, "ad_pct": 0.0},
    "PESSIMISTIC": {"logistics_pct": 0.15, "purchase_pct": 0.10, "fx_pct": 0.04,
                    "tariff_pct": 0.10, "platform_fee_pct": 0.02, "price_pct": -0.05,
                    "ad_pct": 0.03},
    "EXTREME": {"logistics_pct": 0.40, "purchase_pct": 0.25, "fx_pct": 0.10,
                "tariff_pct": 0.30, "platform_fee_pct": 0.05, "price_pct": -0.10,
                "ad_pct": 0.08},
}
ASSUMPTION_LABELS = {
    "logistics_pct": "物流费用变化", "purchase_pct": "采购价格变化",
    "raw_material_pct": "原材料价格变化", "fx_pct": "汇率变化",
    "tariff_pct": "关税变化", "platform_fee_pct": "平台费用变化", "price_pct": "售价变化",
    "ad_pct": "广告成本变化（占售价）",
}

# 老名称兼容：NORMAL 即 BASELINE（只映射名称，不改数值）
SCENARIO_ALIASES = {"NORMAL": "BASELINE"}


def _apply(base: CostInput, a: dict) -> CostInput:
    """把情景扰动叠加到成本输入上。

    入参可能来自 MySQL Numeric 列（Decimal），先统一转 float 再参与乘法，
    否则 Decimal * float 会 TypeError（双库模式下必现）。
    """
    import copy
    x = copy.copy(base)

    def f(v):
        return None if v is None else float(v)

    if x.unit_cost is not None:
        x.unit_cost = (f(x.unit_cost) * (1 + a.get("purchase_pct", 0))
                       * (1 + a.get("raw_material_pct", 0)) * (1 + a.get("tariff_pct", 0)))
    for field in ("first_leg", "last_leg", "fulfillment_fee", "storage_share"):
        cur = getattr(x, field)
        if cur is not None:
            setattr(x, field, f(cur) * (1 + a.get("logistics_pct", 0)))
    if x.fx_rate is not None:
        x.fx_rate = f(x.fx_rate) * (1 + a.get("fx_pct", 0))
    if x.platform_fee_rate is not None:
        x.platform_fee_rate = f(x.platform_fee_rate) + a.get("platform_fee_pct", 0)
    x.selling_price = f(x.selling_price) * (1 + a.get("price_pct", 0))
    base_ad = f(x.ad_reserve) if x.ad_reserve is not None else 0.0
    x.ad_reserve = base_ad + x.selling_price * a.get("ad_pct", 0)
    if x.ad_plan in (None, "UNKNOWN"):
        x.ad_plan = "NONE" if base_ad == 0 else "RESERVE_10PCT"
    return x


def _breakeven_price(base: CostInput, threshold: float) -> float | None:
    """盈亏平衡售价（净利率恰好等于 threshold 时的售价）。缺项返回 None。"""
    if any(getattr(base, f) is None for f in ("unit_cost", "fx_rate", "platform_fee_rate")):
        return None
    fx = base.fx_rate or 1.0
    fixed_cost = 0.0
    for f in ("unit_cost", "first_leg", "last_leg", "fulfillment_fee", "storage_share"):
        v = getattr(base, f)
        if v is not None:
            fixed_cost += v / fx
    ad_ratio = 0.10 if base.ad_plan == "RESERVE_10PCT" else 0.0
    fee = base.platform_fee_rate or 0.0
    denom = 1 - fee - ad_ratio - threshold
    if denom <= 0:
        return None
    return round(fixed_cost / denom, 2)


def simulate(base: CostInput, *, scenarios: dict | None = None, threshold: float = 0.30,
             overrides: dict | None = None) -> dict:
    scenarios = scenarios or {k: dict(v) for k, v in SCENARIO_DEFAULTS.items()}
    # NORMAL → BASELINE：老页面/老脚本传 NORMAL 时不报错，按基准情景处理
    scenarios = {SCENARIO_ALIASES.get(k, k): dict(v) for k, v in scenarios.items()}
    if overrides:
        for name, vals in overrides.items():
            name = SCENARIO_ALIASES.get(name, name)
            if name in scenarios:
                scenarios[name] = {**scenarios[name], **vals}
    results = {}
    for name, a in scenarios.items():
        res = compute_cost(_apply(base, a))
        results[name] = {
            "assumptions": {ASSUMPTION_LABELS.get(k, k): f"{v:+.1%}" for k, v in a.items()},
            "selling_price": res["selling_price"],
            "total_cost": res["total_cost"],
            "gross_profit": (None if res["total_cost"] is None
                             else round(res["selling_price"] - res["total_cost"], 2)),
            "operating_profit": (None if res["total_cost"] is None
                                 else round(res["selling_price"] - res["total_cost"], 2)),
            "margin": res["margin"],
            "passes_threshold": res["passes_threshold"],
            "missing_inputs": res["missing_inputs"],
            "risk_score": _risk_score(res["margin"], threshold, name),
            "breakeven_price": _breakeven_price(_apply(base, a), threshold),
            "conclusion": _conclusion(res["margin"], res["passes_threshold"], threshold, name),
        }
    return {
        "value_type": "SIMULATED",
        "results": results,
        "uncertainty": ("以上为假设情景下的模拟值，不是真实经营结果；假设由用户设定或采用系统默认，"
                        "不含概率分布时不得用于承诺利润。"),
    }


def _risk_score(margin: float | None, threshold: float, scenario: str) -> int | None:
    if margin is None:
        return None
    base = {"BASELINE": 20, "NORMAL": 20, "OPTIMISTIC": 12,
            "PESSIMISTIC": 45, "EXTREME": 70}.get(scenario, 30)
    gap = margin - threshold
    return max(0, min(100, int(base + (10 if gap < 0 else -min(10, gap * 60)))))


def _conclusion(margin: float | None, passes, threshold: float, scenario: str) -> str:
    if margin is None:
        return "关键成本缺项，本情景无法给出结论（不按 0 计算）"
    if passes:
        return f"{scenario} 情景下净利率 {margin:.1%} 仍达门槛 {threshold:.0%}"
    return f"{scenario} 情景下净利率 {margin:.1%} 跌破门槛 {threshold:.0%}，需重新核价或放弃"


def monte_carlo(base: CostInput, *, iterations: int = 400, seed: int = 42,
                threshold: float = 0.30, sigma: dict | None = None) -> dict:
    """蒙特卡洛：对物流/采购/汇率/关税做正态扰动，输出净利率分位数与达标概率。"""
    sigma = sigma or {"logistics_pct": 0.10, "purchase_pct": 0.08, "fx_pct": 0.03,
                      "tariff_pct": 0.05}
    rng = random.Random(seed)
    samples, missing = [], False
    for _ in range(iterations):
        a = {k: rng.gauss(0, s) for k, s in sigma.items()}
        res = compute_cost(_apply(base, a))
        if res["margin"] is None:
            missing = True
            continue
        samples.append(res["margin"])
    if not samples:
        return {"value_type": "SIMULATED", "iterations": iterations, "seed": seed,
                "samples": 0, "margin_p10": None, "margin_p50": None, "margin_p90": None,
                "prob_below_threshold": None,
                "note": "全部抽样路径都有关键成本缺项，无法给出分布（不填零）",
                "sigma": sigma}
    samples.sort()
    n = len(samples)

    def q(p):
        return samples[min(n - 1, max(0, int(round(p * (n - 1)))))]

    below = sum(1 for s in samples if s < threshold) / n
    return {
        "value_type": "SIMULATED", "iterations": iterations, "seed": seed, "samples": n,
        "margin_p10": round(q(0.10), 4), "margin_p50": round(q(0.50), 4),
        "margin_p90": round(q(0.90), 4),
        "prob_below_threshold": round(below, 4),
        "sigma": sigma,
        "note": ("正态扰动假设（σ 可调），非真实分布拟合；含缺项路径 "
                 f"{iterations - n} 条被排除，结果不代表真实经营概率。"),
    }
