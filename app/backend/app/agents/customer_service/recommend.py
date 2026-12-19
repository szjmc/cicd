"""
售前商品推荐的**确定性**选品逻辑。

海报（智能客服 Agent v1.1）承诺「按店铺、预算、状态召回商品，支持前 3 优选推荐」。
这里把它落成可测试的纯函数：只用数据库里的真实商品 / SKU / 库存事实打分，
**不让 LLM 编造商品、价格或库存**。LLM 只负责把已选中的商品写成自然语言话术。

打分维度（全部来自真实字段，权重固定且可解释）：

* ``fit``       —— 与买家描述的品类 / 关键词匹配度
* ``afford``    —— 是否落在买家预算内（超预算直接淘汰）
* ``stock``     —— 可售库存是否充足（按店铺 + 仓库）
* ``rating``    —— 真实评分（无评分视为中性，不奖不惩）
* ``popularity``—— 真实订单销量（无销量视为中性）

同分时按 ``sku_id`` 升序，保证结果稳定可复现。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# 各维度权重（总和不必为 1，公式里会归一化）。
WEIGHTS = {
    "fit": 0.35,
    "afford": 0.25,
    "stock": 0.20,
    "rating": 0.10,
    "popularity": 0.10,
}

MAX_RECOMMENDATIONS = 3
# 库存低于该值视为不可售，直接淘汰。
MIN_STOCK = 1


@dataclass
class Candidate:
    """一条候选商品及其召回证据。"""

    sku_id: int
    product_id: int
    name: str
    sku_code: str
    price: float
    currency: str
    brand: str | None = None
    category: str | None = None
    rating: float | None = None
    rating_count: int = 0
    sold_units: int = 0
    on_hand: int = 0
    store_code: str | None = None
    description: str | None = None
    matched_terms: list[str] = field(default_factory=list)


def _tokens(text: str | None) -> set[str]:
    """把一段描述切成可比较的小写词元（中英文都按字符/空白切）。"""
    if not text:
        return set()
    out: set[str] = set()
    buf = ""
    for ch in text.lower():
        if ch.isalnum():
            buf += ch
        else:
            if buf:
                out.add(buf)
                buf = ""
    if buf:
        out.add(buf)
    # 中文没有空格，额外加入所有 2 字滑窗，让「蓝牙耳机」这类词也能命中。
    compact = "".join(ch for ch in text.lower() if ch.isalnum())
    for i in range(len(compact) - 1):
        out.add(compact[i:i + 2])
    return out


def fit_score(candidate: Candidate, query_tokens: set[str]) -> float:
    """品类 / 名称 / 品牌与买家描述的匹配度（0~1）。"""
    if not query_tokens:
        return 0.5   # 没有描述时给中性分，不偏袒任何商品
    haystack = _tokens(f"{candidate.name} {candidate.brand or ''} {candidate.category or ''} "
                       f"{candidate.description or ''}")
    if not haystack:
        return 0.0
    hits = query_tokens & haystack
    if not hits:
        return 0.0
    # 归一化：命中 3 个及以上视为满分覆盖。
    return min(1.0, len(hits) / 3.0)


def afford_score(candidate: Candidate, budget: float | None) -> float | None:
    """预算适配度。超预算返回 ``None`` 表示直接淘汰。"""
    if budget is None or budget <= 0:
        return 0.5   # 未给预算不淘汰
    if candidate.price <= 0:
        return 0.0
    if candidate.price > budget:
        return None
    # 越贴近预算上限越好，但用满预算不加分（避免诱导超买）。
    return min(1.0, candidate.price / budget)


def stock_score(candidate: Candidate) -> float | None:
    """库存充足度。库存为 0 直接淘汰。"""
    if candidate.on_hand < MIN_STOCK:
        return None
    return min(1.0, candidate.on_hand / 20.0)


def rating_score(candidate: Candidate) -> float:
    """真实评分归一到 0~1；无评分视为中性 0.5。"""
    if candidate.rating is None:
        return 0.5
    return max(0.0, min(1.0, candidate.rating / 5.0))


def popularity_score(candidate: Candidate) -> float:
    """真实销量归一到 0~1；无销量视为中性 0.5。"""
    if candidate.sold_units <= 0:
        return 0.5
    return min(1.0, candidate.sold_units / 100.0)


def score_candidate(candidate: Candidate, query_tokens: set[str], budget: float | None) -> dict | None:
    """给单个候选打分；被淘汰（超预算 / 无库存）返回 ``None``。"""
    fit = fit_score(candidate, query_tokens)
    afford = afford_score(candidate, budget)
    if afford is None:
        return None
    stock = stock_score(candidate)
    if stock is None:
        return None
    rating = rating_score(candidate)
    popularity = popularity_score(candidate)
    parts = {"fit": fit, "afford": afford, "stock": stock, "rating": rating, "popularity": popularity}
    total = sum(WEIGHTS[k] * v for k, v in parts.items())
    reasons: list[str] = []
    if fit >= 0.6:
        reasons.append("匹配买家描述的品类/关键词")
    if budget and candidate.price > 0 and candidate.price <= budget:
        reasons.append(f"价格在预算 {budget:g} {candidate.currency} 以内")
    if candidate.on_hand >= MIN_STOCK:
        reasons.append(f"可售库存 {candidate.on_hand}")
    if candidate.rating is not None:
        reasons.append(f"评分 {candidate.rating}")
    if candidate.sold_units > 0:
        reasons.append(f"累计销量 {candidate.sold_units}")
    return {
        "sku_id": candidate.sku_id,
        "product_id": candidate.product_id,
        "name": candidate.name,
        "sku_code": candidate.sku_code,
        "price": candidate.price,
        "currency": candidate.currency,
        "brand": candidate.brand,
        "category": candidate.category,
        "rating": candidate.rating,
        "rating_count": candidate.rating_count,
        "sold_units": candidate.sold_units,
        "on_hand": candidate.on_hand,
        "store_code": candidate.store_code,
        "score": round(total, 4),
        "score_breakdown": {k: round(v, 4) for k, v in parts.items()},
        "reasons": reasons,
        "matched_terms": sorted(candidate.matched_terms)[:8],
    }


def rank_candidates(candidates: list[Candidate], query: str | None, budget: float | None,
                    limit: int = MAX_RECOMMENDATIONS) -> list[dict]:
    """对候选集打分排序，返回最多 ``limit`` 条推荐（默认 3 条）。"""
    query_tokens = _tokens(query)
    scored: list[dict] = []
    for cand in candidates:
        haystack = _tokens(f"{cand.name} {cand.brand or ''} {cand.category or ''}")
        cand.matched_terms = sorted(query_tokens & haystack) if query_tokens else []
        result = score_candidate(cand, query_tokens, budget)
        if result is not None:
            scored.append(result)
    scored.sort(key=lambda r: (-r["score"], r["sku_id"]))
    return scored[:max(0, limit)]


def build_selling_points(items: list[dict]) -> str:
    """把已选中的商品写成事实性话术（不夸大、不编造）。"""
    if not items:
        return "当前没有满足预算与库存条件的可推荐商品。"
    lines = []
    for i, item in enumerate(items, start=1):
        bits = [f"{item['name']}（{item['currency']} {item['price']:g}）"]
        if item.get("rating") is not None:
            bits.append(f"评分 {item['rating']}")
        if item.get("sold_units"):
            bits.append(f"累计销量 {item['sold_units']}")
        if item.get("on_hand"):
            bits.append(f"现货 {item['on_hand']}")
        lines.append(f"{i}. " + "，".join(bits))
    return "\n".join(lines)


def to_public_dict(item: dict) -> dict[str, Any]:
    """输出给前端的推荐项结构（字段命名与前端表格对齐）。"""
    return {
        "sku_id": item["sku_id"],
        "product_id": item["product_id"],
        "name": item["name"],
        "sku_code": item["sku_code"],
        "price": item["price"],
        "currency": item["currency"],
        "brand": item.get("brand"),
        "category": item.get("category"),
        "rating": item.get("rating"),
        "rating_count": item.get("rating_count", 0),
        "sold_units": item.get("sold_units", 0),
        "on_hand": item.get("on_hand", 0),
        "store_code": item.get("store_code"),
        "match_score": item["score"],
        "reasons": item.get("reasons", []),
    }
