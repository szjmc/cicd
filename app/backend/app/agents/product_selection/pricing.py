"""选品利润与费用测算（纯函数，可单测）。

对照需求：PR-01~03、LG-01~04、SO-02。

两条不能妥协的规则：

1. **缺项不许填零**：任何一项成本拿不到，`passes_threshold` 返回 ``None`` 并列出
   `missing_inputs`，绝不"按 0 算"然后宣布达标。
2. **口径不可混用**：FBM 与 FBA 各自一套成本项，不允许拿自己 FBM 成本去类比竞品 FBA 成本，
   也不允许自动换渠道凑门槛（PR-03）。
"""
from __future__ import annotations

from dataclasses import dataclass, field

# 初始利润门槛 30%，可调（PR-01）
DEFAULT_MARGIN_THRESHOLD = 0.30
# 不投广告 = 0；准备投放先按售价 10% 预留（LG 费用约定）
DEFAULT_AD_RESERVE_RATE = 0.10
# FBM 空运总周期 / FBA 海运入仓总周期（LG-02）
TRANSIT_DAYS = {"FBM": 30, "FBA": 90}

FBM_REQUIRED = ("unit_cost", "first_leg", "last_leg", "platform_fee_rate", "fx_rate")
FBA_REQUIRED = ("unit_cost", "first_leg", "fulfillment_fee", "platform_fee_rate",
                "storage_share", "fx_rate", "ad_plan")

FIELD_LABELS = {
    "unit_cost": "实际单件拿货价",
    "first_leg": "头程运费",
    "last_leg": "尾程运费",
    "fulfillment_fee": "FBA 配送费",
    "storage_share": "仓储费（按存放 2 个月分摊到单件）",
    "platform_fee_rate": "平台抽点比例",
    "fx_rate": "汇率",
    "ad_plan": "广告投放计划（不投=0，投放=按售价 10% 预留）",
}


@dataclass
class CostInput:
    mode: str                     # FBM | FBA
    selling_price: float          # 售价（售价币种，通常 USD）
    price_currency: str = "USD"
    cost_currency: str = "CNY"
    fx_rate: float | None = None  # 1 售价币种 = fx_rate 成本币种
    unit_cost: float | None = None
    first_leg: float | None = None
    last_leg: float | None = None
    fulfillment_fee: float | None = None
    storage_share: float | None = None
    ad_plan: str | None = None    # NONE | RESERVE_10PCT | UNKNOWN
    ad_reserve: float | None = None
    platform_fee_rate: float | None = None
    threshold: float = DEFAULT_MARGIN_THRESHOLD
    contains_test_data: bool = False
    test_fields: list[str] = field(default_factory=list)


def _f(v):
    return None if v is None else float(v)


def _missing(inp: CostInput) -> list[str]:
    req = FBM_REQUIRED if inp.mode == "FBM" else FBA_REQUIRED
    out = []
    for name in req:
        if name == "ad_plan":
            # 投放计划不明视为缺项；明确不投或明确投放才算拿到
            if inp.ad_plan not in ("NONE", "RESERVE_10PCT"):
                out.append(name)
            continue
        if getattr(inp, name, None) is None:
            out.append(name)
    return out


def compute_cost(inp: CostInput) -> dict:
    """返回明细、总额、利润率与达标判定。缺项时不给结论。"""
    mode = (inp.mode or "").upper()
    if mode not in ("FBM", "FBA"):
        raise ValueError(f"未知发货模式：{inp.mode}，仅支持 FBM / FBA")

    missing = _missing(inp)
    fx = _f(inp.fx_rate) or 0.0
    to_sale = (lambda v: v / fx) if fx else (lambda v: None)

    unit = _f(inp.unit_cost)
    first = _f(inp.first_leg)
    last = _f(inp.last_leg) if mode == "FBM" else 0.0
    fulfill = _f(inp.fulfillment_fee) if mode == "FBA" else 0.0
    storage = _f(inp.storage_share) if mode == "FBA" else 0.0
    fee_rate = _f(inp.platform_fee_rate)

    # 广告预留：明确不投=0；投放按售价比例；金额可由调用方覆盖
    # 入参可能来自 MySQL Numeric 列（Decimal），一律先转 float，
    # 否则 sum() 里 float + Decimal 会直接 TypeError（双库模式下必现）
    price = float(inp.selling_price)
    ad = None
    if inp.ad_plan == "NONE":
        ad = 0.0
    elif inp.ad_plan == "RESERVE_10PCT":
        ad = _f(inp.ad_reserve) if inp.ad_reserve is not None else round(price * DEFAULT_AD_RESERVE_RATE, 6)

    platform_fee = price * fee_rate if fee_rate is not None else None

    # 成本币种项统一换算到售价币种
    converted = {}
    for name, val in (("unit_cost", unit), ("first_leg", first), ("last_leg", last),
                      ("storage_share", storage)):
        if val is None:
            converted[name] = None
        elif fx:
            converted[name] = to_sale(val)
        else:
            converted[name] = None

    # FBA 配送费与广告预留已是售价币种
    parts = {
        "unit_cost": converted["unit_cost"],
        "first_leg": converted["first_leg"],
        "last_leg": converted["last_leg"],
        "fulfillment_fee": fulfill,
        "storage_share": converted["storage_share"],
        "ad_reserve": ad,
        "platform_fee": platform_fee,
    }

    known = [v for v in parts.values() if v is not None]
    complete = not missing
    total = round(sum(known), 2) if complete else (round(sum(known), 2) if known else None)
    margin = round((price - total) / price, 4) if (complete and total is not None and price) else None
    passes = None if margin is None else bool(margin >= inp.threshold)

    outline = [
        {"key": "unit_cost", "label": "实际单件拿货价", "raw": unit, "currency": inp.cost_currency,
         "converted": converted["unit_cost"], "mode": mode},
        {"key": "first_leg", "label": "海运头程" if mode == "FBA" else "头程运费",
         "raw": first, "currency": inp.cost_currency, "converted": converted["first_leg"], "mode": mode},
    ]
    if mode == "FBM":
        outline.append({"key": "last_leg", "label": "尾程运费", "raw": last,
                        "currency": inp.cost_currency, "converted": converted["last_leg"], "mode": mode})
    else:
        outline.append({"key": "fulfillment_fee", "label": "亚马逊配送费", "raw": fulfill,
                        "currency": inp.price_currency, "converted": fulfill, "mode": mode})
        outline.append({"key": "storage_share", "label": "仓储费分摊（2 个月）", "raw": storage,
                        "currency": inp.cost_currency, "converted": converted["storage_share"], "mode": mode})
    # 广告预留两种口径都要出现在明细里：FBM 投广告同样占用净利率，明细漏行会导致"分项加起来 ≠ 总成本"
    outline.append({"key": "ad_reserve", "label": "广告预留", "raw": ad,
                    "currency": inp.price_currency, "converted": ad, "mode": mode})
    outline.append({"key": "platform_fee", "label": f"平台抽点（{fee_rate:.0%}）" if fee_rate is not None
                    else "平台抽点", "raw": platform_fee, "currency": inp.price_currency,
                    "converted": platform_fee, "mode": mode})

    return {
        "mode": mode,
        "selling_price": round(price, 2),
        "price_currency": inp.price_currency,
        "cost_currency": inp.cost_currency,
        "fx_rate": fx or None,
        "parts": outline,
        "total_cost": total,
        "margin": margin,
        "threshold": inp.threshold,
        "passes_threshold": passes,
        "status": "OK" if complete else "PENDING",
        "missing_inputs": missing,
        "missing_labels": [FIELD_LABELS.get(m, m) for m in missing],
        "transit_days_max": TRANSIT_DAYS[mode],
        "formula": ("FBM 总成本 = 拿货价 + 头程 + 尾程 + 平台抽点"
                    if mode == "FBM" else
                    "FBA 总成本 = 拿货价 + 海运头程 + 配送费 + 平台抽点 + 仓储分摊 + 广告预留"),
        "contains_test_data": inp.contains_test_data,
        "test_fields": list(inp.test_fields),
        "disclaimer": ("缺项未补齐，未给出利润率结论——不以 0 代替未知" if not complete else None),
    }
