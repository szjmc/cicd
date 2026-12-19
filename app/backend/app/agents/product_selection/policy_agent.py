"""D1 官方公告解析与可信度六维打分（规则版，可替换为 LLM）。

三件事，严格分开（提示词 D1 的核心要求）：

1. **来源分级 S1–S5**：只看「谁发布的」，不看内容说得对不对。
2. **可信度六维加权**：来源等级 30 / 交叉验证 20 / 内容完整性 15 /
   生效时间明确 10 / 数据口径 15 / 历史偏差 10。
3. **官方真实性 ≠ 商品适用性**：
   - `official_authenticity()` 判断「这份公告是不是真的官方发布」；
   - `applicability()` 判断「这条规则管不管我这个商品（国家/类目/HS）」。
   两者分别落在 `event_state` 与 `applicable_ok` 上，互不顶替。

「必须进入待核实」的六种情形由 `verification_gaps()` 给出，不满足即
`event_state = PENDING_VERIFICATION`，不允许直接进 ACTUAL。
"""
from __future__ import annotations

import re
from datetime import date

# ---------------------------------------------------------------- 来源分级
TIER_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("S1", ("海关总署", "商务部", "财政部", "国务院", "USTR", "CBP", "Federal Register",
            "EUR-Lex", "Official Journal", "Ministry of", "税务总局", "统计局",
            "customs.gov", ".gov", "gov.cn", "europa.eu")),
    ("S2", ("行业协会", "商会", "Amazon Seller Central", "官方公告", "官方旗舰",
            "Walmart Marketplace", "platform notice", "官方政策")),
    ("S3", ("研报", "证券", "行业媒体", "物流周报", "freightos", "drewry", "Reuters",
            "Bloomberg", "路透", "彭博")),
    ("S4", ("自媒体", "公众号", "论坛", "blog", "Blog", "medium", "卖家群")),
    ("S5", ("据传", "网传", "听说", "匿名", "爆料", "截图", "未经证实", "rumor")),
]

TIER_LABEL = {"S1": "官方一手", "S2": "官方授权/平台官方", "S3": "行业媒体/研报",
              "S4": "一般媒体/自媒体", "S5": "匿名线索/传闻"}
#: 各等级默认允许进入的事实状态
TIER_MAX_STATE = {"S1": "ACTUAL", "S2": "ACTUAL", "S3": "FORECAST",
                  "S4": "FORECAST", "S5": "PENDING_VERIFICATION"}

# ---------------------------------------------------------------- 六维权重
CRED_WEIGHTS = {
    "source_tier": 0.30,      # 来源等级
    "cross_verified": 0.20,   # 交叉验证
    "completeness": 0.15,     # 内容完整性
    "effective_date": 0.10,   # 生效时间明确
    "data_basis": 0.15,       # 数据口径明确
    "history": 0.10,          # 历史偏差
}
TIER_SCORE = {"S1": 1.0, "S2": 0.85, "S3": 0.65, "S4": 0.45, "S5": 0.25}

#: 官方公告必备字段（20 项里的「完整性」判定项）
REQUIRED_POLICY_FIELDS = ("agency", "title", "source_url", "published_at",
                          "effective_from", "scope_countries", "policy_content")
OPTIONAL_POLICY_FIELDS = ("effective_to", "scope_regions", "scope_categories", "hs_code",
                          "origin_country", "dest_country", "tax_rate", "change_amount",
                          "exemptions", "scope_note")

VERIFICATION_GAPS = ("NO_EFFECTIVE_DATE", "NO_SCOPE", "NO_PRODUCT_MATCH", "SOURCE_CONFLICT",
                     "CONTENT_INCOMPLETE", "LOW_TIER_FOR_HIGH_IMPACT")

GAP_LABEL = {
    "NO_EFFECTIVE_DATE": "原文未给出明确生效时间",
    "NO_SCOPE": "未说明适用国家/地区/类目",
    "NO_PRODUCT_MATCH": "无法对应到具体商品或 HS 编码",
    "SOURCE_CONFLICT": "与其他官方来源存在冲突",
    "CONTENT_INCOMPLETE": "公告要素不完整（机构/标题/链接/正文等缺失）",
    "LOW_TIER_FOR_HIGH_IMPACT": "低等级来源声称高影响，需人工核实",
}

_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
_RATE_RE = re.compile(r"(?:税率|关税|加征)\D{0,10}(\d+(?:\.\d+)?)\s*%")
_DATE_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


def source_tier(source_type: str | None, publisher: str | None = None,
                is_official: bool = False, text: str | None = None) -> tuple[str, str]:
    """判定来源等级。返回 (tier, 依据)。"""
    hay = " ".join(x for x in (publisher or "", text or "") if x)
    # 优先级：官方机构 > 传闻/匿名（一旦出现即降级）> 平台官方 > 行业媒体 > 自媒体
    order = {"S1": 0, "S5": 1, "S2": 2, "S3": 3, "S4": 4}
    hits = []
    for tier, words in TIER_RULES:
        hit = next((w for w in words if w and w in hay), None)
        if hit:
            hits.append((order[tier], tier, hit))
    if hits:
        _, tier, hit = sorted(hits)[0]
        return tier, f"命中「{hit}」特征词 → {tier}"
    if is_official:
        return "S1", "来源登记为官方（is_official=True）"
    if source_type == "POLICY":
        # 政策类来源但没有任何官方特征词：只能是 S3，不允许默认当官方
        return "S3", "政策类来源但未认出官方机构特征词 → 按行业来源处理(S3)"
    if source_type in ("FX", "PLATFORM_FEE"):
        return "S2", f"{source_type} 类数据源按平台/机构官方处理(S2)"
    if source_type in ("LOGISTICS_QUOTE", "SUPPLIER_QUOTE", "RAW_MATERIAL"):
        return "S3", f"{source_type} 为商业报价，通常由行业渠道转述(S3)"
    return "S4", f"{source_type or '未知来源'} 无官方特征(S4)"


# ---------------------------------------------------------------- 公告字段抽取
def extract_policy_fields(text: str, *, agency: str | None = None,
                          title: str | None = None, url: str | None = None,
                          published_at=None, effective_from: date | None = None,
                          effective_to: date | None = None,
                          countries: list[str] | None = None,
                          regions: list[str] | None = None,
                          categories: list[str] | None = None,
                          hs_code: str | None = None,
                          origin_country: str | None = None,
                          dest_country: str | None = None,
                          exemptions: str | None = None) -> dict:
    """把一段公告整理成 20 项结构化字段；抽不到的留 None，不猜。"""
    body = text or ""
    rate = _RATE_RE.search(body) or _PCT_RE.search(body)
    return {
        "agency": agency,
        "title": title,
        "source_url": url,
        "published_at": published_at.isoformat() if hasattr(published_at, "isoformat") else published_at,
        "effective_from": effective_from.isoformat() if effective_from else None,
        "effective_to": effective_to.isoformat() if effective_to else None,
        "scope_countries": countries or [],
        "scope_regions": regions or [],
        "scope_categories": categories or [],
        "hs_code": hs_code,
        "origin_country": origin_country,
        "dest_country": dest_country,
        "policy_content": (body[:1000] or None),
        "tax_rate": (float(rate.group(1)) / 100 if rate else None),
        "change_amount": None,
        "exemptions": exemptions,
        "scope_note": None,
        "extracted_by": "policy_agent/1.0.0",
        "completeness": {k: (v is not None and v != []) for k, v in {
            "agency": agency, "title": title, "source_url": url,
            "published_at": published_at, "effective_from": effective_from,
            "scope_countries": countries, "policy_content": body or None,
        }.items()},
    }


# ---------------------------------------------------------------- 六维可信度
def credibility_6d(*, tier: str, cross_verified: bool, policy_fields: dict | None,
                   history_bias: float | None = None,
                   source_history_score: float | None = None) -> tuple[float, dict]:
    """六维加权打分。任一维缺数据就按该维的保守值处理，并写进 breakdown。"""
    fields = policy_fields or {}
    # 1) 来源等级
    s_tier = TIER_SCORE.get(tier, 0.3)
    # 2) 交叉验证
    s_cross = 1.0 if cross_verified else 0.0
    # 3) 内容完整性：必备字段命中率
    present = [k for k in REQUIRED_POLICY_FIELDS
               if fields.get(k) not in (None, "", [], {})]
    s_comp = round(len(present) / len(REQUIRED_POLICY_FIELDS), 4) if fields else 0.0
    # 4) 生效时间明确
    s_date = 1.0 if fields.get("effective_from") else 0.0
    # 5) 数据口径明确（有税率/幅度或明确的政策内容）
    s_basis = 1.0 if (fields.get("tax_rate") is not None
                      or (fields.get("policy_content") or "").strip()) else 0.5
    # 6) 历史偏差：有历史就按历史，没有就给中性 0.5 并标注
    if history_bias is not None:
        s_hist = max(0.0, min(1.0, 1.0 - abs(float(history_bias))))
        hist_note = f"按历史偏差 {float(history_bias):.2f} 折算"
    elif source_history_score is not None:
        s_hist = max(0.0, min(1.0, float(source_history_score)))
        hist_note = "按来源历史准确率"
    else:
        s_hist = 0.5
        hist_note = "无历史偏差数据，取中性 0.5（不抬分也不压分）"

    dims = {"source_tier": s_tier, "cross_verified": s_cross, "completeness": s_comp,
            "effective_date": s_date, "data_basis": s_basis, "history": s_hist}
    score = sum(dims[k] * CRED_WEIGHTS[k] for k in CRED_WEIGHTS)
    # 低等级来源封顶：S4/S5 不允许算成高可信
    cap = {"S5": 0.45, "S4": 0.6}.get(tier)
    capped = False
    if cap is not None and score > cap:
        score, capped = cap, True
    breakdown = {
        "weights": CRED_WEIGHTS,
        "dims": dims,
        "raw_score": round(sum(dims[k] * CRED_WEIGHTS[k] for k in CRED_WEIGHTS), 4),
        "cap_applied": cap if capped else None,
        "history_note": hist_note,
        "missing_required_fields": [k for k in REQUIRED_POLICY_FIELDS if k not in present],
        "tier": tier,
        "formula": "Σ(维度分 × 权重)，S4≤0.60 / S5≤0.45 封顶",
    }
    return round(score, 4), breakdown


# ---------------------------------------------------------------- 六种必须待核实
def verification_gaps(*, tier: str, policy_fields: dict | None, claim_type: str,
                      impact_level: str | None, source_conflict: bool = False,
                      item_matched: bool | None = None) -> list[dict]:
    """返回缺失项列表 [{code, label}]。空列表 = 不需要强制待核实。"""
    f = policy_fields or {}
    gaps: list[dict] = []

    def add(code):
        gaps.append({"code": code, "label": GAP_LABEL[code]})

    if not f.get("effective_from"):
        add("NO_EFFECTIVE_DATE")
    if not (f.get("scope_countries") or f.get("scope_regions") or f.get("scope_categories")):
        add("NO_SCOPE")
    if item_matched is False and not f.get("hs_code"):
        add("NO_PRODUCT_MATCH")
    if source_conflict:
        add("SOURCE_CONFLICT")
    missing = [k for k in REQUIRED_POLICY_FIELDS if not f.get(k)]
    if f and missing:
        add("CONTENT_INCOMPLETE")
    if tier in ("S4", "S5") and (impact_level or "").upper() == "HIGH":
        add("LOW_TIER_FOR_HIGH_IMPACT")
    return gaps


# ---------------------------------------------------------------- 两个独立判断
def official_authenticity(*, tier: str, policy_fields: dict | None,
                          cross_verified: bool) -> dict:
    """判断「是不是真的官方发布」——只看来源与公告自身，不看商品。"""
    f = policy_fields or {}
    ok = tier in ("S1", "S2") and bool(f.get("source_url")) and bool(f.get("agency"))
    return {"is_authentic": ok,
            "basis": (f"来源等级 {tier}；机构={f.get('agency') or '缺'}；"
                      f"原文链接={'有' if f.get('source_url') else '缺'}；"
                      f"交叉验证={'通过' if cross_verified else '未通过'}"),
            "tier": tier}


def applicability(*, event_scope_countries: list[str] | None, item_country: str | None,
                  event_categories: list[str] | None, item_category: str | None,
                  event_hs: str | None = None, item_hs: str | None = None) -> dict:
    """判断「这条规则管不管这个商品」——与官方真实性完全独立的第二个判断。"""
    reasons: list[str] = []
    ok = True
    countries = [c for c in (event_scope_countries or []) if c]
    if countries and item_country and item_country not in countries:
        ok = False
        reasons.append(f"适用国家 {countries} 不含商品所在国 {item_country}")
    elif not countries:
        reasons.append("公告未限定国家，按不加限制处理但记录为宽范围")
    cats = [c.lower() for c in (event_categories or []) if c]
    if cats and item_category and not any(c in item_category.lower() for c in cats):
        ok = False
        reasons.append(f"适用类目 {cats} 与商品类目 {item_category} 不匹配")
    if event_hs and item_hs:
        if not (item_hs.replace(".", "").startswith(event_hs.replace(".", ""))
                or event_hs.replace(".", "").startswith(item_hs.replace(".", ""))):
            ok = False
            reasons.append(f"HS 编码不匹配：公告 {event_hs} vs 商品 {item_hs}")
    elif not event_hs:
        reasons.append("公告未给 HS 编码，无法按编码精确判定适用范围")
    return {"applicable": ok, "reasons": reasons,
            "note": "商品适用性判断与官方真实性无关：公告真实 ≠ 适用于本商品"}


__all__ = ["TIER_RULES", "TIER_LABEL", "TIER_MAX_STATE", "TIER_SCORE", "CRED_WEIGHTS",
           "REQUIRED_POLICY_FIELDS", "OPTIONAL_POLICY_FIELDS", "VERIFICATION_GAPS", "GAP_LABEL",
           "source_tier", "extract_policy_fields", "credibility_6d", "verification_gaps",
           "official_authenticity", "applicability"]
