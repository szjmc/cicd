"""Evidence-first assessment for research profiles and self-development projects.

Expected structured ProductResearchSource.payload shapes (all optional):

- supplier: {"dimension": "supplier", "supplier_quotes": [{...}]}
- dynamic cost: {"dimension": "dynamic_cost", "cost_model": {...}, "cost_as_of": "..."}
- risk: {"dimension": "product_risk", "risk_checks": [{...}]}
- competition: {"dimension": "competition", "competitors": [{...}]}

This module only evaluates evidence already attached to the profile. It performs no
external lookup, does not persist anything, and keeps missing/invalid evidence unknown.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime, timezone
from statistics import mean, median
from typing import Any
from urllib.parse import urlparse

from app.agents.product_selection.pricing import CostInput, DEFAULT_MARGIN_THRESHOLD

TEST_LABELS = {"TEST", "MOCK", "DEMO", "SIMULATED"}
DIMENSION_LABELS = {
    "market_demand": "市场需求",
    "competition": "竞争格局",
    "supplier": "供应商",
    "dynamic_cost": "动态成本",
    "product_risk": "商品风险",
}
_DIMENSION_ALIASES = {
    "demand": "market_demand", "market": "market_demand", "market_demand": "market_demand",
    "competition": "competition", "competitor": "competition",
    "supplier": "supplier", "supply": "supplier", "suppliers": "supplier",
    "cost": "dynamic_cost", "dynamic_cost": "dynamic_cost", "pricing": "dynamic_cost",
    "risk": "product_risk", "product_risk": "product_risk", "compliance": "product_risk",
}
_RISK_GROUPS = {
    "trademark": "trademark", "brand": "trademark", "trade_mark": "trademark",
    "patent": "patent", "design_patent": "patent", "appearance_patent": "patent",
    "certification": "certification", "safety": "certification", "regulatory": "certification",
    "compliance": "certification",
}
_RISK_LABELS = {"trademark": "商标", "patent": "专利/外观专利", "certification": "认证/安全/法规"}


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list:
    return value if isinstance(value, list) else []


def _is_test_value(value: Any) -> bool:
    normalized = str(value or "").strip().upper()
    if normalized in TEST_LABELS:
        return True
    tokens = {token for token in re.split(r"[^A-Z0-9]+", normalized) if token}
    return bool(tokens & TEST_LABELS)


def is_test_fact(fact: Any) -> bool:
    return (_is_test_value(getattr(fact, "data_source", None))
            or parse_include_test_data(getattr(fact, "contains_test_data", False))
            or parse_include_test_data(getattr(fact, "is_test_data", False))
            or bool(getattr(fact, "test_fields", None)))


def is_test_source(source: Any) -> bool:
    payload = _dict(getattr(source, "payload", None))
    return (_is_test_value(getattr(source, "source_type", None))
            or _is_test_evidence(payload)
            or _is_test_evidence(payload.get("cost_model")))


def parse_include_test_data(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value == 1
    return str(value or "").strip().lower() in {"1", "true", "yes", "y", "on"}


def _is_test_evidence(value: Any) -> bool:
    row = _dict(value)
    return (parse_include_test_data(row.get("contains_test_data", False))
            or parse_include_test_data(row.get("is_test_data", False))
            or bool(row.get("test_fields"))
            or _is_test_value(row.get("test_marker"))
            or _is_test_value(row.get("source_type"))
            or _is_test_value(row.get("data_source")))


def _nested_test_evidence_count(sources: list[Any]) -> int:
    """Count explicitly marked evidence rows embedded in otherwise usable sources."""
    groups = (
        ("demand_observations", "demand_metrics"),
        ("competition_index_observations", "competition_indices"),
        ("competitors", "competition_samples"),
        ("supplier_quotes", "quotes"),
        ("risk_checks", "checks"),
    )
    count = 0
    for source in sources:
        if is_test_source(source):
            continue
        payload = _dict(getattr(source, "payload", None))
        for aliases in groups:
            rows = next((payload.get(key) for key in aliases if payload.get(key)), [])
            count += sum(1 for row in _list(rows) if _is_test_evidence(row))
    return count


def _has_meaningful_values(value: Any) -> bool:
    row = _dict(value)
    ignored = {"contains_test_data", "test_fields", "test_marker", "data_source", "source_type",
               "source_id", "source_name", "source_reference", "reference", "url", "source_url",
               "evidence_url", "observed_at", "note", "summary"}
    return any(
        entry is not None and entry != "" and entry != [] and entry != {}
        for key, entry in row.items() if key not in ignored
    )


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out and abs(out) != float("inf") else None


def _iso(value: Any) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else (str(value) if value is not None else None)


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _age_days(value: Any) -> int | None:
    parsed = _parse_datetime(value)
    if parsed is None:
        return None
    return int((datetime.now(timezone.utc) - parsed.astimezone(timezone.utc)).total_seconds() // 86400)


def _dimension(source: Any) -> str | None:
    payload = _dict(getattr(source, "payload", None))
    raw = str(payload.get("dimension") or payload.get("evidence_dimension") or "").strip().lower()
    return _DIMENSION_ALIASES.get(raw)


def _source_view(source: Any) -> dict:
    payload = _dict(getattr(source, "payload", None))
    return {
        "source_id": getattr(source, "id", None),
        "source_name": getattr(source, "source_name", None) or "来源名称未知",
        "source_type": str(getattr(source, "source_type", None) or "UNKNOWN").upper(),
        "reference": getattr(source, "reference", None),
        "fetched_at": _iso(getattr(source, "fetched_at", None)),
        "confidence": _number(getattr(source, "confidence", None)),
        "dimension": _dimension(source),
        "summary": payload.get("summary") or payload.get("evidence_note") or payload.get("note"),
    }


def _trend(values: list[float], week_dates: list[Any] | None = None) -> dict:
    if len(values) < 2:
        return {"status": "INSUFFICIENT_HISTORY", "periods": len(values),
                "change_percent": None, "direction": "UNKNOWN"}
    if len(values) >= 8:
        previous = mean(values[-8:-4])
        current = mean(values[-4:])
        recent_dates = [_parse_datetime(value) for value in (week_dates or [])[-8:]]
        consecutive = (len(recent_dates) == 8 and all(recent_dates[i] and recent_dates[i + 1]
                      and (recent_dates[i + 1] - recent_dates[i]).days == 7 for i in range(7)))
        window = ("最近 4 周均值对比前 4 周均值" if consecutive else
                  "最近 4 条周度记录均值对比前 4 条；记录有缺周或日期不连续")
    else:
        previous, current = values[-2], values[-1]
        window = "最近两条周度记录对比；样本较短，间隔未假设为一周"
    if previous == 0:
        direction = "FROM_ZERO" if current > 0 else "UNCHANGED_ZERO"
        change = None
    else:
        change = round((current - previous) / abs(previous) * 100, 2)
        direction = "UP" if current > previous else "DOWN" if current < previous else "FLAT"
    return {"status": "OBSERVED", "periods": len(values), "previous_value": round(previous, 2),
            "current_value": round(current, 2), "change_percent": change,
            "direction": direction, "window": window,
            "note": "仅比较本档案记录的周度事实；不代表全市场需求变化。"}


def _demand_dimension(facts: list[Any], sources: list[Any], *,
                      include_test_data: bool = False) -> dict:
    ordered = sorted(facts, key=lambda f: _parse_datetime(getattr(f, "week_start", None))
                     or datetime.min.replace(tzinfo=timezone.utc))
    source_observations = []
    for source in sources:
        payload = _dict(getattr(source, "payload", None))
        rows = payload.get("demand_observations") or payload.get("demand_metrics") or []
        for row in _list(rows):
            if not isinstance(row, dict) or (_is_test_evidence(row) and not include_test_data):
                continue
            source_observations.append({
                "source_id": getattr(source, "id", None),
                "source_name": getattr(source, "source_name", None),
                "reference": getattr(source, "reference", None),
                "metric": row.get("metric"), "value": _number(row.get("value")),
                "unit": row.get("unit"), "period": row.get("period"),
                "geography": row.get("geography"), "category_scope": row.get("category_scope"),
                "observed_at": _iso(row.get("observed_at") or getattr(source, "fetched_at", None)),
                "method": row.get("method"), "note": row.get("note"),
                "contains_test_data": _is_test_evidence(row),
            })
    if not ordered:
        has_structured = any(row.get("metric") and row.get("value") is not None
                             for row in source_observations)
        has_sources = bool(sources)
        observed_ages = [_age_days(row.get("observed_at")) for row in source_observations]
        observed_ages = [age for age in observed_ages if age is not None]
        status = "OBSERVED" if has_structured else "SOURCE_RECORDED_UNSTRUCTURED" if has_sources else "NO_EVIDENCE"
        return {
            "status": status, "has_evidence": has_structured or has_sources,
            "summary": (f"有 {len(source_observations)} 条结构化需求指标来源，但没有周度商品事实；不同指标不跨口径汇总。"
                        if has_structured else "有需求来源记录，但缺少结构化观测。" if has_sources else
                        "没有可用的非测试周度需求事实或结构化需求指标。"),
            "evidence": {"weekly_fact_count": 0, "source_observation_count": len(source_observations),
                         "source_observations": source_observations,
                         "latest_source_observation_age_days": min(observed_ages) if observed_ages else None,
                         "seasonality": {"status": "UNKNOWN"}, "data_freshness": "SOURCE_DATE_ONLY" if observed_ages else "UNKNOWN",
                         "scope_note": "不同指标、时间段、地理范围和单位不自动合并；不据此推算 TAM。"},
            "missing_fields": ["连续周度需求事实/趋势"],
            "sources": [_source_view(s) for s in sources],
        }
    qty = [float(getattr(f, "net_sales_qty", 0) or 0) for f in ordered]
    revenue_by_currency: dict[str, float] = defaultdict(float)
    for fact in ordered:
        currency = str(getattr(fact, "currency", None) or "UNKNOWN").upper()
        revenue_by_currency[currency] += float(getattr(fact, "net_revenue", 0) or 0)
    trend_values = [_number(getattr(f, "trend_score", None)) for f in ordered]
    trend_values = [v for v in trend_values if v is not None]
    months: dict[int, list[float]] = defaultdict(list)
    for fact in ordered:
        week = getattr(fact, "week_start", None)
        if week is not None and hasattr(week, "month"):
            months[week.month].append(float(getattr(fact, "net_sales_qty", 0) or 0))
    start = getattr(ordered[0], "week_start", None)
    end = getattr(ordered[-1], "week_start", None)
    start_dt, end_dt = _parse_datetime(start), _parse_datetime(end)
    coverage_days = (end_dt - start_dt).days if start_dt and end_dt else None
    seasonality = {"status": "INSUFFICIENT_HISTORY", "months_covered": len(months),
                   "coverage_days": coverage_days,
                   "note": "至少需要覆盖完整年度（≥365 天）且包含全部 12 个日历月后才评估季节性。"}
    if len(ordered) >= 52 and len(months) == 12 and coverage_days is not None and coverage_days >= 365:
        monthly_avg = {str(month): round(mean(values), 2) for month, values in sorted(months.items())}
        peak = max(monthly_avg, key=lambda month: monthly_avg[month])
        low = min(monthly_avg, key=lambda month: monthly_avg[month])
        seasonality = {"status": "OBSERVED_ONE_OR_MORE_CYCLES", "months_covered": 12,
                       "monthly_average_qty": monthly_avg, "highest_month": peak,
                       "lowest_month": low,
                       "note": "按已录入周度数量的日历月均值描述；历史样本不保证未来重复。"}
    sources_list = [_source_view(s) for s in sources]
    source_types = sorted({str(getattr(f, "data_source", None) or "UNKNOWN").upper() for f in ordered})
    summary = (f"{len(ordered)} 条周度记录，覆盖 {_iso(start) or '日期未知'} 至 {_iso(end) or '日期未知'}；"
               f"记录销量合计 {sum(qty):.0f}，收入按币种分列。")
    return {
        "status": "OBSERVED", "has_evidence": True, "summary": summary,
        "evidence": {
            "weekly_fact_count": len(ordered), "date_range": {"from": _iso(start), "to": _iso(end)},
            "recorded_units_total": round(sum(qty), 2), "recorded_revenue_by_currency": {
                currency: round(value, 2) for currency, value in sorted(revenue_by_currency.items())},
            "recorded_trend_score_average": round(mean(trend_values), 2) if trend_values else None,
            "weekly_units_trend": _trend(qty, [getattr(f, "week_start", None) for f in ordered]),
            "seasonality": seasonality,
            "data_sources": source_types,
            "source_observation_count": len(source_observations),
            "source_observations": source_observations,
            "latest_source_observation_age_days": min(
                (age for age in (_age_days(row.get("observed_at")) for row in source_observations) if age is not None),
                default=None),
            "latest_fact_age_days": _age_days(end),
            "freshness_policy": "展示最后一条事实的日期与当前相差天数；档案未配置过期阈值，不自动宣称数据仍新鲜。",
            "fact_evidence": [{
                "fact_id": getattr(f, "id", None), "week_start": _iso(getattr(f, "week_start", None)),
                "net_sales_qty": getattr(f, "net_sales_qty", None),
                "net_revenue": _number(getattr(f, "net_revenue", None)),
                "gross_profit": _number(getattr(f, "gross_profit", None)),
                "currency": getattr(f, "currency", None),
                "competition_index": _number(getattr(f, "competition_index", None)),
                "trend_score": _number(getattr(f, "trend_score", None)),
                "data_source": getattr(f, "data_source", None),
            } for f in ordered],
            "scope_note": "本档案的商品/项目记录，不是全市场 TAM 或总需求估算。",
        },
        "missing_fields": (["趋势评分来源/口径"] if not trend_values else []) +
                          (["足够的完整年度周度数据"] if seasonality["status"] != "OBSERVED_ONE_OR_MORE_CYCLES" else []),
        "sources": sources_list,
    }


def _competition_dimension(facts: list[Any], sources: list[Any], *,
                           include_test_data: bool = False) -> dict:
    ordered_facts = sorted(facts, key=lambda f: _parse_datetime(getattr(f, "week_start", None))
                           or datetime.min.replace(tzinfo=timezone.utc))
    fact_index_rows = [{"fact_id": getattr(f, "id", None),
                        "week_start": _iso(getattr(f, "week_start", None)),
                        "value": _number(getattr(f, "competition_index", None)),
                        "data_source": getattr(f, "data_source", None)}
                       for f in ordered_facts if _number(getattr(f, "competition_index", None)) is not None]
    indices = [row["value"] for row in fact_index_rows]
    source_index_rows = []
    competitor_rows: list[dict] = []
    price_values: dict[str, list[float]] = defaultdict(list)
    for source in sources:
        payload = _dict(getattr(source, "payload", None))
        source_indices = payload.get("competition_index_observations") or payload.get("competition_indices") or []
        if payload.get("competition_index") is not None:
            source_indices = list(source_indices) + [{
                "value": payload.get("competition_index"), "observed_at": payload.get("observed_at")
            }]
        for row in _list(source_indices):
            if not isinstance(row, dict) or (_is_test_evidence(row) and not include_test_data):
                continue
            value = _number(row.get("value", row.get("index_value")))
            if value is None:
                continue
            source_index_rows.append({
                "source_id": getattr(source, "id", None),
                "source_name": getattr(source, "source_name", None),
                "reference": getattr(source, "reference", None),
                "value": value, "unit": row.get("unit"), "definition": row.get("definition"),
                "observed_at": _iso(row.get("observed_at") or getattr(source, "fetched_at", None)),
                "contains_test_data": _is_test_evidence(row),
            })
        rows = payload.get("competitors") or payload.get("competition_samples") or []
        for row in _list(rows):
            if not isinstance(row, dict) or (_is_test_evidence(row) and not include_test_data):
                continue
            competitor_rows.append({
                **row,
                "source_id": getattr(source, "id", None),
                "source_name": getattr(source, "source_name", None),
                "source_reference": getattr(source, "reference", None),
                "observed_at": _iso(row.get("observed_at") or getattr(source, "fetched_at", None)),
                "contains_test_data": _is_test_evidence(row),
            })
            price = _number(row.get("price"))
            if price is not None:
                price_values[str(row.get("currency") or "UNKNOWN").upper()].append(price)
    structured_competitors = [row for row in competitor_rows if _has_meaningful_values(row)]
    has_structured_evidence = bool(indices or source_index_rows or structured_competitors)
    if not has_structured_evidence:
        has_source = bool(sources)
        return {"status": "SOURCE_RECORDED_UNSTRUCTURED" if has_source else "NO_EVIDENCE",
                "has_evidence": has_source,
                "summary": ("有竞争分析来源记录，但缺少可核验的结构化指标/竞品样本。" if has_source else
                            "没有可用的竞争度指标或竞品样本证据。"),
                "evidence": {"competition_index_count": 0, "competitor_sample_count": 0,
                             "unstructured_competitor_rows": competitor_rows},
                "missing_fields": ["有来源且口径明确的竞争指标", "竞品样本与范围说明"],
                "sources": [_source_view(s) for s in sources]}
    latest = indices[-1] if indices else None
    price_ranges = {currency: {"min": min(values), "median": float(median(values)),
                               "max": max(values), "observations": len(values)}
                    for currency, values in price_values.items()}
    missing_fields = []
    if (indices or source_index_rows) and not any(row.get("definition") for row in source_index_rows):
        missing_fields.append("竞争度指数定义/计算口径")
    if not structured_competitors:
        missing_fields.append("竞品样本与范围说明")
    else:
        if not any(_number(row.get("price")) is not None for row in structured_competitors):
            missing_fields.append("竞品价格与币种")
        if not any(row.get("rank") is not None or row.get("category_rank") is not None
                   for row in structured_competitors):
            missing_fields.append("竞品排名及类目口径")
        if not any(row.get("rating") is not None or row.get("review_count") is not None
                   for row in structured_competitors):
            missing_fields.append("竞品评分/评价数量")
    return {
        "status": "OBSERVED", "has_evidence": True,
        "summary": (f"记录到 {len(indices) + len(source_index_rows)} 个竞争度观测、"
                    f"{len(structured_competitors)} 条结构化竞品样本；指数含义以来源定义为准，不跨来源自动合并。"),
        "evidence": {
            "competition_index_count": len(indices) + len(source_index_rows),
            "competition_index_latest_weekly_fact": latest,
            "competition_index_average_weekly_facts": round(mean(indices), 4) if indices else None,
            "competition_index_range_weekly_facts": {"min": min(indices), "max": max(indices)} if indices else None,
            "fact_index_observations": fact_index_rows,
            "source_index_observations": source_index_rows,
            "competitor_sample_count": len(structured_competitors),
            "unstructured_competitor_row_count": len(competitor_rows) - len(structured_competitors),
            "price_ranges_by_currency": price_ranges,
            "sample_competitors": competitor_rows,
            "scope_note": "来源样本/指数不自动代表全市场份额、竞争者总量或市场集中度。",
        },
        "missing_fields": missing_fields,
        "sources": [_source_view(s) for s in sources],
    }


def _supplier_dimension(sources: list[Any], *, include_test_data: bool = False) -> dict:
    quotes: list[dict] = []
    for source in sources:
        payload = _dict(getattr(source, "payload", None))
        rows = payload.get("supplier_quotes") or payload.get("quotes")
        if rows is None and (payload.get("supplier_name") or payload.get("unit_price") is not None):
            rows = [payload]
        source_type = str(getattr(source, "source_type", None) or "").upper()
        for quote in _list(rows):
            if not isinstance(quote, dict) or (_is_test_evidence(quote) and not include_test_data):
                continue
            reference_raw = quote.get("url") or quote.get("reference") or getattr(source, "reference", None)
            reference = str(reference_raw).strip() if reference_raw is not None else ""
            reference = reference or None
            supplier_name = " ".join(str(quote.get("supplier_name") or "").split()) or "供应商未知"
            spec = str(quote.get("spec") or "").strip() or None
            price_condition = str(quote.get("price_condition") or "").strip() or None
            platform = str(quote.get("platform") or payload.get("platform") or "").upper()
            host = ""
            try:
                host = urlparse(str(reference or "")).hostname or ""
            except ValueError:
                pass
            is_1688 = (platform in {"1688", "ALIBABA_1688"}
                       or source_type == "DATAHUB_1688_CONFIRMED_IDENTITY"
                       or host == "1688.com" or host.endswith(".1688.com"))
            verification = _dict(quote.get("operator_verification") or quote.get("verification"))
            verification_fields = {
                "source_verified": parse_include_test_data(verification.get("source_verified", False)),
                "specification_verified": parse_include_test_data(verification.get("specification_verified", False)),
                "piece_count_verified": parse_include_test_data(verification.get("piece_count_verified", False)),
                "transaction_terms_verified": parse_include_test_data(verification.get("transaction_terms_verified", False)),
            }
            unit_price = _number(quote.get("unit_price"))
            set_pieces = _number(quote.get("set_pieces"))
            moq = _number(quote.get("moq"))
            lead_time_days = _number(quote.get("lead_time_days"))
            currency = str(quote.get("currency") or "UNKNOWN").upper()
            structured_requirements_present = all((
                bool(reference), supplier_name != "供应商未知", verification_fields["source_verified"],
                verification_fields["specification_verified"], verification_fields["piece_count_verified"],
                verification_fields["transaction_terms_verified"],
                bool(spec), set_pieces is not None and set_pieces > 0 and set_pieces.is_integer(),
                bool(price_condition), unit_price is not None and unit_price > 0,
                bool(re.fullmatch(r"[A-Z]{3}", currency)), moq is not None and moq >= 0,
                lead_time_days is not None and lead_time_days >= 0,
            ))
            quotes.append({
                "source_id": getattr(source, "id", None),
                "source_name": getattr(source, "source_name", None),
                "source_reference": getattr(source, "reference", None),
                "contains_test_data": _is_test_evidence(quote),
                "supplier_name": supplier_name,
                "unit_price": unit_price,
                "currency": currency,
                "platform": "1688" if is_1688 else platform or "UNKNOWN",
                "is_1688_result": is_1688,
                "spec": spec, "set_pieces": set_pieces,
                "price_condition": price_condition,
                "moq": moq, "lead_time_days": lead_time_days,
                "quoted_at": quote.get("quoted_at") or _iso(getattr(source, "fetched_at", None)),
                "reference": reference,
                "operator_verification": verification_fields,
                "legacy_spec_matched": parse_include_test_data(quote.get("spec_matched", False)),
                "legacy_operator_verified": parse_include_test_data(quote.get("operator_verified", False)),
                "verification_status": ("VERIFIED_EVIDENCE_FIELDS" if structured_requirements_present
                                        else "OPERATOR_REVIEW_REQUIRED"),
                "cost_eligible": False,
            })
    results_1688 = [q for q in quotes if q["is_1688_result"]]
    named = {str(q["supplier_name"]).strip().casefold() for q in results_1688
             if q["supplier_name"] != "供应商未知"}
    verified_1688 = [q for q in results_1688 if q["verification_status"] == "VERIFIED_EVIDENCE_FIELDS"]
    if len(verified_1688) >= 3:
        status = "VERIFIED_1688_SAMPLE_READY"
        summary = f"已记录 {len(results_1688)} 条 1688 结果，其中 {len(verified_1688)} 条来源、规格、件数、成交条件及供货字段已明确核验。"
        missing = []
    elif len(results_1688) >= 3:
        status = "THREE_OR_MORE_1688_RESULTS_NEED_VERIFICATION"
        summary = f"已记录 {len(results_1688)} 条 1688 结果；逐条来源、规格、件数、成交条件、MOQ/交期仍待核验。"
        missing = ["逐条核实同款规格、件数、价格/成交条件、MOQ 与交期"]
    elif results_1688:
        status = "INSUFFICIENT_1688_RESULTS"
        summary = f"目前仅有 {len(results_1688)} 条 1688 结果；至少 3 条，样本仍不足。"
        missing = [f"至少 3 条 1688 结果（当前 {len(results_1688)} 条）",
                   "逐条核实规格、件数、成交条件、MOQ 与交期"]
    elif quotes:
        status = "NON_1688_QUOTES_RECORDED"
        summary = f"记录 {len(quotes)} 条其他来源报价；不能代替 1688 结果样本。"
        missing = ["至少 3 条 1688 结果"]
    elif sources:
        status = "SOURCE_RECORDED_NO_STRUCTURED_QUOTES"
        summary = "有供应商来源记录，但尚无结构化报价可比较。"
        missing = ["供应商名称、报价、规格、MOQ、交期与成交条件"]
    else:
        status = "NO_EVIDENCE"
        summary = "没有可用的供应商或报价证据。"
        missing = ["至少 3 条 1688 结果及供货能力证据"]
    return {
        "status": status, "has_evidence": bool(quotes or sources), "summary": summary,
        "evidence": {"quote_count": len(quotes), "1688_result_count": len(results_1688),
                     "named_supplier_count": len(named), "verified_1688_result_count": len(verified_1688),
                     "1688_results": results_1688, "other_quotes": [q for q in quotes if not q["is_1688_result"]],
                     "cost_eligible": False,
                     "note": "门槛按 1688 结果条数统计，不等同于供应商家数；DataHub 报价只作来源证据，不自动进入利润模型。"},
        "missing_fields": missing, "sources": [_source_view(s) for s in sources],
    }


def _cost_assessment(sources: list[Any]) -> dict:
    cost_sources = []
    for source in sources:
        payload = _dict(getattr(source, "payload", None))
        model = payload.get("cost_model")
        if isinstance(model, dict) or payload.get("unit_cost") is not None:
            cost_sources.append((source, model if isinstance(model, dict) else payload))
    if not cost_sources:
        return {"status": "SOURCE_RECORDED_NO_STRUCTURED_COST_MODEL" if sources else "NOT_PROVIDED",
                "has_evidence": bool(sources),
                "summary": ("有成本来源记录，但没有结构化成本模型；不推算利润率。" if sources else
                            "没有可用的结构化动态成本模型；不推算利润率。"),
                "evidence": {"calculation": None, "freshness": "UNKNOWN",
                             "current_decision_usable": False,
                             "scenario_analysis": {"status": "NOT_PROVIDED"}},
                "missing_fields": ["成本模型的 mode、售价与币种", "拿货价与汇率", "物流/履约成本",
                                   "平台费与广告假设", "成本/汇率的时点与有效期"],
                "sources": [_source_view(s) for s in sources]}
    source_times = [_parse_datetime(getattr(source, "fetched_at", None)) for source, _ in cost_sources]
    if len(cost_sources) > 1 and any(value is None for value in source_times):
        return {"status": "AMBIGUOUS_COST_SOURCE_ORDER", "has_evidence": True,
                "summary": "存在多份成本来源但至少一份缺少入档时间；无法安全判断哪份是最新模型。",
                "evidence": {"calculation": None, "freshness": "UNKNOWN",
                             "candidate_source_count": len(cost_sources),
                             "scenario_analysis": {"status": "NOT_COMPUTED"}},
                "missing_fields": ["明确当前有效成本来源/补充来源时间"],
                "sources": [_source_view(source) for source, _ in cost_sources]}
    selected_index = max(range(len(cost_sources)), key=lambda index: source_times[index]
                         or datetime.min.replace(tzinfo=timezone.utc))
    source, model = cost_sources[selected_index]
    model = _dict(model)
    mode = str(model.get("mode") or "").upper()
    price_currency = str(model.get("price_currency") or "").upper()
    cost_currency = str(model.get("cost_currency") or "").upper()
    missing_context = []
    if mode not in {"FBM", "FBA"}:
        missing_context.append("mode")
    if not re.fullmatch(r"[A-Z]{3}", price_currency):
        missing_context.append("price_currency (需明确三位货币代码)")
    if not re.fullmatch(r"[A-Z]{3}", cost_currency):
        missing_context.append("cost_currency (需明确三位货币代码)")
    if missing_context:
        return {"status": "INCOMPLETE", "has_evidence": True,
                "summary": "已记录部分成本资料，但模式或币种口径缺失。",
                "evidence": {"calculation": None, "freshness": "UNKNOWN",
                             "missing_inputs": missing_context,
                             "scenario_analysis": {"status": "NOT_COMPUTED"}},
                "missing_fields": missing_context,
                "sources": [_source_view(row) for row, _ in cost_sources]}
    def num(key):
        return _number(model.get(key))
    inp = CostInput(
        mode=mode, selling_price=num("selling_price"),
        price_currency=price_currency, cost_currency=cost_currency,
        fx_rate=num("fx_rate"), unit_cost=num("unit_cost"), first_leg=num("first_leg"),
        last_leg=num("last_leg"), fulfillment_fee=num("fulfillment_fee"),
        storage_share=num("storage_share"), ad_plan=model.get("ad_plan"),
        ad_reserve=num("ad_reserve"), platform_fee_rate=num("platform_fee_rate"),
        threshold=(num("threshold") if num("threshold") is not None else DEFAULT_MARGIN_THRESHOLD),
    )
    # Use the exact same strict, fail-closed validator as the saved selection pipeline.
    from app.agents.product_selection.market_screening import _validated_compute_cost
    safe_input = inp
    if ((inp.selling_price is not None and inp.selling_price <= 0)
            or (inp.fx_rate is not None and inp.fx_rate <= 0)):
        safe_input = CostInput(**{**vars(inp), "selling_price": max(inp.selling_price or 0.0, 0.0),
                                  "fx_rate": inp.fx_rate if inp.fx_rate is None or inp.fx_rate > 0 else 0.0})
    calculation = _validated_compute_cost(safe_input)
    if inp.selling_price is not None and inp.selling_price <= 0:
        calculation = {**calculation, "margin": None,
                       "missing_inputs": list(calculation.get("missing_inputs") or []) + ["selling_price"]}
    missing = list(calculation.get("missing_inputs") or [])
    if not price_currency:
        missing.append("price_currency")
    if not cost_currency:
        missing.append("cost_currency")
    calc_complete = not missing and calculation.get("margin") is not None

    payload = _dict(getattr(source, "payload", None))
    cost_as_of = model.get("cost_as_of") or model.get("as_of") or payload.get("cost_as_of")
    fx_as_of = model.get("fx_as_of") or model.get("fx_at") or payload.get("fx_as_of")
    fetched_at = getattr(source, "fetched_at", None)
    validity_raw = model.get("validity_days")
    if validity_raw is None:
        validity_raw = payload.get("validity_days")
    validity_days = _number(validity_raw)
    fx_validity_raw = model.get("fx_validity_days")
    if fx_validity_raw is None:
        fx_validity_raw = payload.get("fx_validity_days")
    fx_validity_days = _number(fx_validity_raw)
    age_days = _age_days(cost_as_of)
    fx_age_days = _age_days(fx_as_of)
    if age_days is None:
        cost_freshness = "AS_OF_UNKNOWN"
    elif age_days < 0:
        cost_freshness = "FUTURE_DATED"
    elif validity_days is None or validity_days < 0:
        cost_freshness = "VALIDITY_UNKNOWN"
    else:
        cost_freshness = "STALE" if age_days > validity_days else "WITHIN_VALIDITY"
    if fx_as_of is None:
        fx_freshness = "AS_OF_UNKNOWN"
    elif fx_age_days is not None and fx_age_days < 0:
        fx_freshness = "FUTURE_DATED"
    elif fx_validity_days is None or fx_validity_days < 0:
        fx_freshness = "VALIDITY_UNKNOWN"
    else:
        fx_freshness = "STALE" if fx_age_days > fx_validity_days else "WITHIN_VALIDITY"
    if "STALE" in {cost_freshness, fx_freshness}:
        freshness = "STALE"
    elif "FUTURE_DATED" in {cost_freshness, fx_freshness}:
        freshness = "FUTURE_DATED"
    elif cost_freshness == "WITHIN_VALIDITY" and fx_freshness == "WITHIN_VALIDITY":
        freshness = "WITHIN_VALIDITY"
    else:
        freshness = "UNKNOWN_OR_UNBOUNDED"
    scenario_rows = model.get("scenarios") or payload.get("scenarios")
    scenario_results = []
    for entry in _list(scenario_rows):
        if not isinstance(entry, dict):
            continue
        overrides = entry.get("overrides") if isinstance(entry.get("overrides"), dict) else entry
        merged = {**model, **overrides}
        scenario_inp = CostInput(
            mode=str(merged.get("mode") or "").upper(),
            selling_price=_number(merged.get("selling_price")),
            price_currency=str(merged.get("price_currency") or "").upper(),
            cost_currency=str(merged.get("cost_currency") or "").upper(),
            fx_rate=_number(merged.get("fx_rate")), unit_cost=_number(merged.get("unit_cost")),
            first_leg=_number(merged.get("first_leg")), last_leg=_number(merged.get("last_leg")),
            fulfillment_fee=_number(merged.get("fulfillment_fee")),
            storage_share=_number(merged.get("storage_share")), ad_plan=merged.get("ad_plan"),
            ad_reserve=_number(merged.get("ad_reserve")),
            platform_fee_rate=_number(merged.get("platform_fee_rate")),
            threshold=(_number(merged.get("threshold")) if _number(merged.get("threshold")) is not None
                      else DEFAULT_MARGIN_THRESHOLD),
        )
        scenario_calc = _validated_compute_cost(scenario_inp) if scenario_inp.mode in {"FBM", "FBA"} else None
        scenario_results.append({
            "name": entry.get("name") or f"scenario_{len(scenario_results) + 1}",
            "value_type": "SIMULATED", "calculation": scenario_calc,
            "assumptions": entry.get("assumptions") or overrides,
        })
    freshness_missing = []
    if cost_freshness != "WITHIN_VALIDITY":
        freshness_missing.append("成本时点与有效期/刷新规则")
    if fx_freshness != "WITHIN_VALIDITY":
        freshness_missing.append("汇率时点与有效期/刷新规则")
    if freshness == "STALE":
        status = "STALE"
    elif calc_complete and freshness == "WITHIN_VALIDITY":
        status = "COMPLETE"
    elif calc_complete:
        status = "COMPLETE_FRESHNESS_UNKNOWN"
    else:
        status = "INCOMPLETE"
    return {
        "status": status, "has_evidence": True,
        "summary": (f"成本模型{'数值可计算' if calc_complete else '仍有缺项'}；"
                    f"币种 {cost_currency or '未知'}→{price_currency or '未知'}，成本时效 {cost_freshness}，"
                    f"汇率时效 {fx_freshness}。"),
        "evidence": {
            "calculation": calculation, "cost_model": model,
            "cost_as_of": _iso(cost_as_of), "source_recorded_at": _iso(fetched_at),
            "fx_as_of": _iso(fx_as_of), "fx_source": model.get("fx_source") or payload.get("fx_source"),
            "age_days": age_days, "validity_days": validity_days,
            "cost_freshness": cost_freshness, "fx_age_days": fx_age_days,
            "fx_validity_days": fx_validity_days, "fx_freshness": fx_freshness,
            "freshness": freshness,
            "current_decision_usable": status == "COMPLETE",
            "scenario_analysis": {
                "status": "SIMULATED_FROM_EXPLICIT_ASSUMPTIONS" if scenario_results else "NOT_PROVIDED",
                "value_type": "SIMULATED", "scenarios": scenario_results,
                "note": "未提供情景时不自行编造涨跌幅；情景结果不是经营预测。",
            },
            "source": _source_view(source),
            "candidate_source_count": len(cost_sources),
            "selection_rule": "按 source.fetched_at 选择可确认的最新记录；未用数据录入顺序猜测成本日期。",
            "other_cost_sources": [_source_view(row) for row, _ in cost_sources if row is not source],
        },
        "missing_fields": missing + freshness_missing,
        "sources": [_source_view(row) for row, _ in cost_sources],
    }


def _risk_dimension(sources: list[Any], *, include_test_data: bool = False) -> dict:
    checks_by_group: dict[str, list[dict]] = defaultdict(list)
    for source in sources:
        payload = _dict(getattr(source, "payload", None))
        checks = payload.get("risk_checks") or payload.get("checks") or []
        if not checks and (payload.get("check_type") or payload.get("conclusion")):
            checks = [payload]
        for check in _list(checks):
            if not isinstance(check, dict) or (_is_test_evidence(check) and not include_test_data):
                continue
            raw_group = str(check.get("type") or check.get("check_type") or "").strip().lower()
            group = _RISK_GROUPS.get(raw_group)
            if not group:
                continue
            conclusion = str(check.get("conclusion") or "UNKNOWN").upper()
            checked_at = check.get("searched_at") or check.get("checked_at") or _iso(
                getattr(source, "fetched_at", None))
            terms = check.get("query_terms")
            if isinstance(terms, str):
                terms = [term.strip() for term in terms.split(",") if term.strip()]
            elif isinstance(terms, list):
                terms = [str(term).strip() for term in terms if str(term).strip()]
            else:
                terms = []
            source_label = check.get("source") or getattr(source, "source_name", None)
            evidence_url = check.get("evidence_url") or getattr(source, "reference", None)
            complete = (conclusion in {"CLEAR", "RISK"}
                        and bool(str(source_label or "").strip())
                        and _parse_datetime(checked_at) is not None
                        and bool(terms or evidence_url or check.get("matches")))
            checks_by_group[group].append({
                "check_type": group, "label": _RISK_LABELS[group], "conclusion": conclusion,
                "source_id": getattr(source, "id", None),
                "source_name": getattr(source, "source_name", None),
                "source_reference": getattr(source, "reference", None),
                "contains_test_data": _is_test_evidence(check),
                "source": source_label,
                "searched_at": _iso(checked_at), "query_terms": terms,
                "evidence_url": evidence_url,
                "similarity_level": str(check.get("similarity_level") or "UNKNOWN").upper(),
                "note": check.get("note") or check.get("similarity_note"),
                "evidence_complete": complete,
            })
    groups: dict[str, dict] = {}
    for key, label in _RISK_LABELS.items():
        checks = checks_by_group.get(key, [])
        if not checks:
            status = "NOT_CHECKED"
        elif any(check["conclusion"] == "RISK" for check in checks):
            status = "RISK_FLAG"
        elif all(check["evidence_complete"] and check["conclusion"] == "CLEAR" for check in checks):
            status = "RECORDED_CLEAR_REQUIRES_HUMAN_REVIEW"
        else:
            status = "INCOMPLETE_OR_UNKNOWN"
        groups[key] = {"label": label, "status": status, "checks": checks,
                       "evidence_complete": bool(checks) and all(c["evidence_complete"] for c in checks),
                       "manual_review_required": True}
    missing = [groups[k]["label"] for k in _RISK_LABELS
               if groups[k]["status"] in {"NOT_CHECKED", "INCOMPLETE_OR_UNKNOWN"}]
    risk_flags = [groups[k]["label"] for k in _RISK_LABELS if groups[k]["status"] == "RISK_FLAG"]
    has_evidence = any(checks_by_group.values()) or bool(sources)
    if any(groups[k]["status"] == "RISK_FLAG" for k in groups):
        status = "RISK_FLAG"
    elif all(groups[k]["status"] == "RECORDED_CLEAR_REQUIRES_HUMAN_REVIEW" for k in groups):
        status = "RECORDED_CLEAR_REQUIRES_HUMAN_REVIEW"
    elif has_evidence:
        status = "INCOMPLETE_OR_UNKNOWN"
    else:
        status = "NOT_CHECKED"
    return {
        "status": status, "has_evidence": bool(has_evidence),
        "summary": ("存在风险线索，须人工/法务/合规复核。" if status == "RISK_FLAG" else
                    "三类检查均有记录；仍须人工确认适用性与法律结论。" if status == "RECORDED_CLEAR_REQUIRES_HUMAN_REVIEW" else
                    "风险证据不完整；未检查或未发现记录不等于无风险。"),
        "evidence": {"required_checks": groups, "manual_review_required": True,
                     "risk_flags": risk_flags,
                     "disclaimer": "检索记录只提供线索；未检索到不等于无风险，命中不自动等于侵权。"},
        "missing_fields": missing, "sources": [_source_view(s) for s in sources],
    }


def assess_profile(profile: Any, facts: list[Any], sources: list[Any], *,
                   include_test_data: bool = False) -> dict:
    """Build a five-dimension, evidence-backed profile/project assessment."""
    include_test_data = parse_include_test_data(include_test_data)
    test_fact_count = sum(1 for fact in facts if is_test_fact(fact))
    excluded_facts = 0
    usable_facts = []
    for fact in facts:
        if not include_test_data and is_test_fact(fact):
            excluded_facts += 1
            continue
        usable_facts.append(fact)
    test_source_count = sum(1 for source in sources if is_test_source(source))
    nested_test_count = _nested_test_evidence_count(sources)
    excluded_sources = 0
    usable_sources = []
    for source in sources:
        if not include_test_data and is_test_source(source):
            excluded_sources += 1
            continue
        usable_sources.append(source)
    by_dimension = {key: [source for source in usable_sources if _dimension(source) == key]
                    for key in DIMENSION_LABELS}
    demand = _demand_dimension(usable_facts, by_dimension["market_demand"],
                               include_test_data=include_test_data)
    competition = _competition_dimension(usable_facts, by_dimension["competition"],
                                         include_test_data=include_test_data)
    supplier = _supplier_dimension(by_dimension["supplier"], include_test_data=include_test_data)
    cost = _cost_assessment(by_dimension["dynamic_cost"] + [s for s in usable_sources
                                    if _dimension(s) is None and (
                                        _dict(getattr(s, "payload", None)).get("unit_cost") is not None
                                        or isinstance(_dict(getattr(s, "payload", None)).get("cost_model"), dict))])
    risk = _risk_dimension(by_dimension["product_risk"], include_test_data=include_test_data)
    dimensions = {
        "market_demand": demand,
        "competition": competition,
        "supplier": supplier,
        "dynamic_cost": cost,
        "product_risk": risk,
    }
    complete_statuses = {
        "market_demand": {"OBSERVED"},
        "competition": {"OBSERVED"},
        "supplier": {"VERIFIED_1688_SAMPLE_READY"},
        "dynamic_cost": {"COMPLETE"},
        "product_risk": {"RECORDED_CLEAR_REQUIRES_HUMAN_REVIEW"},
    }
    complete_dimensions = [key for key, value in dimensions.items()
                           if value["status"] in complete_statuses[key] and not value.get("missing_fields")]
    missing_dimensions = [DIMENSION_LABELS[key] for key in dimensions if key not in complete_dimensions]
    any_risk = risk["status"] == "RISK_FLAG"
    all_required_risk_checks = risk["status"] == "RECORDED_CLEAR_REQUIRES_HUMAN_REVIEW"
    test_data_total_count = test_fact_count + test_source_count + nested_test_count
    test_data_included = bool(include_test_data and test_data_total_count)
    all_ready = (len(complete_dimensions) == len(DIMENSION_LABELS) and all_required_risk_checks
                 and cost["status"] == "COMPLETE" and not test_data_included)
    decision_status = ("TEST_DATA_INCLUDED_HUMAN_REVIEW_ONLY" if test_data_included else
                       "HUMAN_RISK_REVIEW_REQUIRED" if any_risk else
                       "READY_FOR_HUMAN_REVIEW" if all_ready else "EVIDENCE_GAPS")
    return {
        "framework": "PRODUCT_OPPORTUNITY_5D_V1",
        "mode": "SELF_DEVELOPMENT_PROJECT",
        "purpose": "RESEARCH_PROFILE_EVIDENCE_ASSESSMENT",
        "profile": {"profile_id": getattr(profile, "id", None),
                    "name": getattr(profile, "name", None),
                    "category": getattr(profile, "category", None),
                    "target_platform": getattr(profile, "target_platform", None),
                    "target_market": getattr(profile, "target_market", None)},
        "dimensions": dimensions,
        "coverage": {"dimension_count": len(DIMENSION_LABELS),
                     "complete_dimension_count": len(complete_dimensions),
                     "complete_dimensions": complete_dimensions,
                     "missing_dimensions": missing_dimensions,
                     "percent": round(len(complete_dimensions) / len(DIMENSION_LABELS) * 100, 1)},
        "decision_gate": {
            "status": decision_status, "human_review_required": True,
            "final_decision": "NOT_MADE",
            "note": ("这是立项/选品证据评估，不是最终批准；成本与风险需人工复核。"),
        },
        "data_quality": {"include_test_data": bool(include_test_data),
                         "test_data_included_count": test_data_total_count if test_data_included else 0,
                         "excluded_test_fact_count": excluded_facts,
                         "excluded_test_source_count": excluded_sources,
                         "excluded_test_evidence_row_count": nested_test_count if not include_test_data else 0,
                         "included_test_evidence_row_count": nested_test_count if include_test_data else 0,
                         "warning": ("本次明确包含模拟/测试数据，任何评分仅供开发验证，不可用于业务决策。"
                                     if test_data_included else None),
                         "unknown_values_policy": "缺失值保持未知；测试数据默认排除；报价不自动进入成本。"},
    }
