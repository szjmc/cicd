"""经营环境报告解析与事件识别 Agent（需求 §3）。

**能力边界写在最前面，避免被误读**：本仓库没有接入外部大模型，这里的「解析」是
**规则抽取 + 可信度打分 + 交叉验证**，不是语义理解。因此：

- 抽出的事件一律 `status=NEW`，必须人工确认后才可能进入参数变更流程（§8）；
- 原文没写幅度就 `change_pct=None`，不猜；抽不到就抽不到，不编；
- 判定是「事实/预测/观点/未证实」的依据会存进 `claim_evidence`，
  人能看见它为什么这么判（§9-10 保留来源证据）。

接口契约（单据 → 事件）与真实 LLM 版本一致，替换 `extract_events()` 的实现即可。
"""
from __future__ import annotations

import re
from datetime import date

# ---------------------------------------------------------------- 词典与映射

MARKET_WORDS = {
    "美国": ("US", "US"), "美西": ("US", "US"), "美东": ("US", "US"),
    "欧盟": ("EU", "DE"), "欧洲": ("EU", "DE"), "德国": ("EU", "DE"),
    "英国": ("UK", "UK"), "日本": ("JP", "JP"), "加拿大": ("CA", "CA"),
    "墨西哥": ("MX", "MX"), "澳洲": ("AU", "AU"), "澳大利亚": ("AU", "AU"),
    "东南亚": ("SEA", "SG"), "越南": ("SEA", "VN"),
}

CATEGORY_WORDS = {
    "家居": "Home & Kitchen", "厨房": "Home & Kitchen", "收纳": "Home & Kitchen",
    "宠物": "Pet Supplies", "母婴": "Baby", "户外": "Sports & Outdoors",
    "运动": "Sports & Outdoors", "美妆": "Beauty", "3C": "Electronics",
    "电子": "Electronics", "服饰": "Apparel", "玩具": "Toys & Games",
}

ROUTE_WORDS = {
    "美西": "CN→US-WEST", "美东": "CN→US-EAST", "欧洲": "CN→EU",
    "东南亚": "CN→SEA", "日本": "CN→JP",
}

# 事件类型 → 触发词
EVENT_RULES = [
    ("LOGISTICS_RATE", ("海运费", "空运费", "头程", "尾程", "运费", "运价", "物流成本",
                        "派送费", "燃油附加费", "BAF", "订舱价", "航线报价")),
    ("TARIFF", ("关税", "加征", "301", "反倾销", "税率", "清关费")),
    ("FX", ("汇率", "美元兑人民币", "USD/CNY", "人民币汇率", "结汇")),
    ("PLATFORM_FEE", ("亚马逊", "平台佣金", "佣金", "配送费", "月租", "FBA 费", "销售佣金")),
    ("TRANSIT_TIME", ("时效", "船期", "延误", "压港", "拥堵", "绕行", "停航", "航程")),
    ("RAW_MATERIAL", ("原材料", "硅料", "钢材", "塑料粒子", "纸浆", "铜价", "铝价")),
    ("SUPPLIER_PRICE", ("出厂价", "供货价", "采购价", "拿货价", "供应商价格", "元/件", "美元/件")),
    ("COMPETITION", ("竞争", "价格战", "低价倾销", "新卖家", "卖家数量")),
]

# 声明性质判定词（§3 第 3 步）
FORECAST_WORDS = ("预计", "预测", "有望", "或将", "估计", "预期", "料将", "可能")
OPINION_WORDS = ("我们认为", "分析师认为", "观点", "判断", "建议", "看法", "研报认为")
UNVERIFIED_WORDS = ("传闻", "未经证实", "消息人士", "据传", "网传", "尚未确认", "有待核实")
FACT_WORDS = ("宣布", "公布", "已生效", "自 2026", "自2026", "正式", "同比", "环比",
              "官方", "公告", "确认")

# 参数键映射：事件类型 + 关键词 → 参数键（决定它能改哪个成本项）
PARAM_KEY_RULES = [
    ("LOGISTICS_RATE", ("尾程", "派送"), "last_leg"),
    ("LOGISTICS_RATE", ("海运费", "空运费", "头程", "运价", "订舱价", "物流成本"), "first_leg"),
    ("FX", (), "fx_rate"),
    ("TARIFF", (), "tariff_rate"),
    ("PLATFORM_FEE", ("佣金", "抽点", "销售佣金"), "platform_fee_rate"),
    ("PLATFORM_FEE", ("配送费",), "fulfillment_fee"),
    ("PLATFORM_FEE", ("月租", "仓储"), "storage_share"),
    ("SUPPLIER_PRICE", (), "unit_cost"),
    ("RAW_MATERIAL", (), "unit_cost"),
]

PCT_RE = re.compile(r"([+\-−]?\s*\d+(?:\.\d+)?)\s*[%％]")
# 「由 A 上调至 B」：A/B 可能是金额（含币种）或比率（含 %）
RANGE_RE = re.compile(
    r"由\s*([\d,]+(?:\.\d+)?)\s*(美元|USD|\$|元|人民币|CNY|RMB|%)?"
    r"[^。；]{0,12}?(?:上调|下调|提高|降低|涨|降)至\s*"
    r"([\d,]+(?:\.\d+)?)\s*(美元|USD|\$|元|人民币|CNY|RMB|%)?")
MONEY_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(美元|USD|\$|元|人民币|CNY|RMB)")
DATE_RE = re.compile(r"(20\d{2})\s*[年\-/]\s*(\d{1,2})\s*[月\-/]\s*(\d{1,2})")


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[。；;\n])", text or "")
    return [p.strip(" 。；;\n\t") for p in parts if p and len(p.strip()) > 4]


def _pct(sentence: str) -> float | None:
    m = PCT_RE.search(sentence)
    if not m:
        return None
    raw = m.group(1).replace("−", "-").replace(" ", "")
    try:
        return round(float(raw) / 100.0, 4)
    except ValueError:
        return None


def _range_pcts(sentence: str) -> tuple[float | None, float | None, bool] | None:
    """解析「由 A 上调至 B」。返回 (旧值, 新值, 是否为比率)。金额按原数，比率转成小数。"""
    m = RANGE_RE.search(sentence)
    if not m:
        return None
    old_raw, old_unit, new_raw, new_unit = m.groups()
    is_rate = "%" in (old_unit or new_unit or "") or "%" in sentence[m.start():m.end() + 4]
    try:
        old_v = float(old_raw.replace(",", ""))
        new_v = float(new_raw.replace(",", ""))
    except ValueError:
        return None
    if is_rate:
        return round(old_v / 100, 6), round(new_v / 100, 6), True
    return old_v, new_v, False


def _direction(sentence: str, pct: float | None) -> str:
    if pct is not None:
        if pct > 0:
            return "UP"
        if pct < 0:
            return "DOWN"
        return "FLAT"
    if any(w in sentence for w in ("上涨", "上调", "涨价", "走高", "增加", "攀升", "加征")):
        return "UP"
    if any(w in sentence for w in ("下跌", "下调", "回落", "走低", "减少", "下降", "减免")):
        return "DOWN"
    return "UNKNOWN"


def _markets(sentence: str) -> tuple[list[str], list[str]]:
    countries, markets = [], []
    for word, (mkt, ctry) in MARKET_WORDS.items():
        if word in sentence:
            if ctry not in countries:
                countries.append(ctry)
            if mkt not in markets:
                markets.append(mkt)
    return countries, markets


def _categories(sentence: str) -> list[str]:
    out = []
    for word, cat in CATEGORY_WORDS.items():
        if word in sentence and cat not in out:
            out.append(cat)
    return out


def _routes(sentence: str) -> list[str]:
    return [route for word, route in ROUTE_WORDS.items() if word in sentence]


def _channels(sentence: str) -> list[str]:
    """渠道只指**发货模式**（FBA/FBM）。海运/空运是运输方式，放进 transport_mode，
    否则会拿「海运」去匹配商品的 FBA/FBM 属性，范围判断直接错位。"""
    out = []
    if "FBA" in sentence.upper():
        out.append("FBA")
    if "FBM" in sentence.upper():
        out.append("FBM")
    return out


def _transport_mode(sentence: str) -> str | None:
    if "海运" in sentence or "海运费" in sentence:
        return "SEA"
    if "空运" in sentence:
        return "AIR"
    return None


def classify_claim(sentence: str) -> tuple[str, str]:
    """判定「事实 / 预测 / 观点 / 未证实」，返回 (类型, 依据)。"""
    for words, label in ((UNVERIFIED_WORDS, "UNVERIFIED"), (FORECAST_WORDS, "FORECAST"),
                         (OPINION_WORDS, "OPINION")):
        hit = [w for w in words if w in sentence]
        if hit:
            return label, f"命中判定词：{'、'.join(hit)}"
    hit = [w for w in FACT_WORDS if w in sentence]
    if hit:
        return "FACT", f"命中事实词：{'、'.join(hit)}"
    # 没有任何判定线索 → 按「未证实」处理，宁可进人工也不默认当事实
    return "UNVERIFIED", "无明确事实线索，按未证实处理（不默认当事实）"


def _param_key(event_type: str, sentence: str) -> str | None:
    for et, words, key in PARAM_KEY_RULES:
        if et != event_type:
            continue
        if not words or any(w in sentence for w in words):
            return key
    return None


def _effective_date(sentence: str) -> date | None:
    m = DATE_RE.search(sentence)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


# 数据源类型先验可信度（缺少登记信息时用；登记了就取登记的分数）
SOURCE_PRIOR = {
    "POLICY": 0.90, "FX": 0.90, "PLATFORM_FEE": 0.88,
    "LOGISTICS_QUOTE": 0.82, "SUPPLIER_QUOTE": 0.80,
    "REPORT": 0.60, "RAW_MATERIAL": 0.65, "INTERNAL": 0.70, "MANUAL_UPLOAD": 0.50,
}
CLAIM_PENALTY = {"FACT": 0.0, "FORECAST": -0.15, "OPINION": -0.25, "UNVERIFIED": -0.35}


def credibility_for(source_type: str, source_credibility: float | None, claim_type: str,
                    cross_verified: bool) -> tuple[float, str]:
    base = source_credibility if source_credibility is not None else SOURCE_PRIOR.get(source_type, 0.5)
    score = base + CLAIM_PENALTY.get(claim_type, -0.3) + (0.08 if cross_verified else 0.0)
    score = max(0.0, min(0.95, round(score, 2)))
    basis = (f"数据源先验 {base:.2f}（{source_type}）"
             f"{'+交叉验证 0.08' if cross_verified else '+无交叉验证 0.00'}"
             f"{'，声明性质扣分 ' + format(CLAIM_PENALTY.get(claim_type, -0.3), '.2f') if CLAIM_PENALTY.get(claim_type) else ''}")
    return score, basis


def extract_events(text: str, source_type: str, source_credibility: float | None = None,
                   doc_type: str = "REPORT") -> list[dict]:
    """从正文抽候选事件。返回结构直接落 `env_events`（不含 org/db 字段）。"""
    events: list[dict] = []
    seen: set[tuple] = set()
    for sentence in _sentences(text):
        event_type = None
        matched_words: list[str] = []
        for et, words in EVENT_RULES:
            hit = [w for w in words if w in sentence]
            if hit:
                event_type, matched_words = et, hit
                break
        if not event_type:
            continue
        rng = _range_pcts(sentence)
        pct = _pct(sentence)
        # 区间式原文优先用区间算幅度（「由 1850 上调至 2050」比孤立的「涨幅 10.8%」更可复核）
        abs_old = abs_new = None
        semantics = "PCT"
        if rng:
            abs_old, abs_new, is_rate = rng
            if abs_old:
                pct = round((abs_new - abs_old) / abs_old, 4)
            if event_type == "TARIFF" and is_rate:
                # 关税这类费率参数：新值本身就是「绝对税率」，必须按绝对值写入，不能按涨幅乘
                semantics = "ABS_RATE"
        claim_type, claim_evidence = classify_claim(sentence)
        countries, markets = _markets(sentence)
        categories = _categories(sentence)
        param_key = _param_key(event_type, sentence)
        direction = _direction(sentence, pct)
        money = MONEY_RE.search(sentence)
        key = (event_type, param_key, tuple(countries), tuple(categories), pct, direction)
        if key in seen:
            continue
        seen.add(key)

        obj = _object_name(event_type, matched_words, countries, sentence)
        events.append({
            "event_type": event_type,
            "object_name": obj,
            "change_text": sentence[:500],
            "direction": direction,
            "change_pct": pct,
            # 引用金额仅作留痕，**不**当作单件成本值（整柜价/整机价会被误用）
            "change_value": (abs_new if semantics == "ABS_RATE"
                             else (float(money.group(1).replace(",", "")) if money else None)),
            "currency": ("USD" if money and money.group(2) in ("美元", "USD", "$")
                         else ("CNY" if money else None)),
            "unit": money.group(2) if money else None,
            "apply_countries": countries,
            "apply_markets": markets,
            "apply_categories": categories,
            "apply_channels": _channels(sentence),
            "apply_routes": _routes(sentence),
            "effective_from": _effective_date(sentence),
            "claim_type": claim_type,
            "claim_evidence": claim_evidence,
            "suggested_param_key": param_key,
            "structured_payload": {
                "value_semantics": semantics,
                "transport_mode": _transport_mode(sentence),
                "abs_old": abs_old, "abs_new": abs_new,
                "quoted_amount_info_only": bool(money and semantics != "ABS_RATE"),
                "matched_keywords": matched_words,
                "sentence_span": sentence[:200],
                "doc_type": doc_type,
                "parser": "rule-based/v1",
            },
        })
    return events


def _object_name(event_type: str, words: list[str], countries: list[str], sentence: str) -> str:
    label = {
        "LOGISTICS_RATE": "物流报价", "SUPPLIER_PRICE": "供应商报价", "RAW_MATERIAL": "原材料价格",
        "FX": "汇率", "TARIFF": "关税/贸易政策", "PLATFORM_FEE": "亚马逊平台费用",
        "TRANSIT_TIME": "航线时效", "COMPETITION": "市场竞争",
    }.get(event_type, event_type)
    scope = "/".join(countries) if countries else "适用范围未见限定"
    return f"{label}｜{scope}｜{words[0] if words else ''}"[:380]


def impact_estimate(event: dict, affected_items: int) -> tuple[str, str]:
    """影响程度（粗略、可解释）：范围 × 幅度。"""
    pct = abs(event.get("change_pct") or 0)
    broad = not (event.get("apply_markets") or event.get("apply_categories"))
    if pct >= 0.10 or (broad and pct >= 0.05):
        level = "HIGH"
    elif pct >= 0.03:
        level = "MEDIUM"
    else:
        level = "LOW"
    note = (f"幅度 {pct:.1%}，范围 {'全站全类目（原文未限定）' if broad else '限定站点/类目'}，"
            f"预筛命中 {affected_items} 条商品")
    return level, note
