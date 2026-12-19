"""Read-only market screening workflow for the Product Selection Agent.

The workflow consumes only records already stored for the current organization.
It never starts a crawler, searches 1688, calls a patent/trademark database, writes
supplier/risk/cost records, or makes the final TRY/ABANDON decision. Missing evidence
stays missing and is surfaced for an operator to review.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from datetime import date, datetime, timezone
from statistics import median
from types import SimpleNamespace
from typing import Any

from sqlalchemy import (Boolean, Float, Integer, String, and_, func, literal, or_, select,
                        union_all)
from sqlalchemy.orm import Session, aliased

from app.agents.product_selection.pricing import (
    FBA_REQUIRED,
    FBM_REQUIRED,
    FIELD_LABELS,
    TRANSIT_DAYS,
    CostInput,
    compute_cost,
)
from app.agents.product_selection.strategy import score_item
from app.models.datahub import ProductIdentity, ProductSourceMapping, UnifiedProduct
from app.models.selection_pipeline import (
    SelectionCostModel,
    SelectionItem,
    SelectionOffer,
    SelectionRiskCheck,
    SelectionRun,
    SelectionSnapshot,
)

# All stored Amazon ASINs are analyzed by default. An explicit positive limit is optional.
DEFAULT_MAX_ITEMS: int | None = None
MAX_ITEMS = 5000
DEFAULT_MARGIN_THRESHOLD = 0.30
TEST_SOURCE_LABELS = {"TEST", "MOCK", "DEMO", "SIMULATED"}
PET_WORDS = ("pet", "pets", "dog", "dogs", "cat", "cats", "bird", "birds", "fish",
             "aquarium", "hamster", "guinea pig", "small animal")
PET_RE = re.compile(r"\b(?:pet|pets|dog|dogs|cat|cats|bird|birds|fish|aquarium|hamster|guinea\s+pig|small\s+animal)\b", re.I)
REQUIRED_RISK_GROUPS = ("trademark", "patent", "certification")
RISK_GROUP_LABELS = {
    "trademark": "商标检索",
    "patent": "专利/外观专利检索",
    "certification": "认证/安全/法规适用性检查",
}


def infer_screening_scope(query: str | None = None, market: str | None = None,
                          category: str | None = None) -> dict[str, str]:
    """Resolve a small, deterministic set of scope defaults from a user request."""
    text = str(query or "").strip()
    lower = text.lower()
    market_value = str(market or "").strip()
    if not market_value:
        if "美国" in text or re.search(r"\b(?:us|usa|united states|amazon\.com)\b", lower):
            market_value = "US"
        elif "英国" in text or re.search(r"\b(?:uk|united kingdom|amazon\.co\.uk)\b", lower):
            market_value = "UK"
        elif "加拿大" in text or re.search(r"\b(?:ca|canada|amazon\.ca)\b", lower):
            market_value = "CA"
        elif "德国" in text or re.search(r"\b(?:de|germany|amazon\.de)\b", lower):
            market_value = "DE"
        else:
            market_value = "US"
    else:
        market_aliases = {
            "美国": "US", "UNITED STATES": "US", "USA": "US", "AMAZON.COM": "US",
            "英国": "UK", "UNITED KINGDOM": "UK", "AMAZON.CO.UK": "UK",
            "加拿大": "CA", "CANADA": "CA", "AMAZON.CA": "CA",
            "德国": "DE", "GERMANY": "DE", "AMAZON.DE": "DE",
        }
        market_value = market_aliases.get(market_value.upper(), market_aliases.get(market_value, market_value.upper()))

    category_value = str(category or "").strip()
    if not category_value:
        # Default to every category. Honor broad-scope wording even when one category is mentioned.
        all_categories_requested = (
            any(token in text for token in ("全类目", "全部类目", "所有类目", "全品类", "全部品类",
                                            "不局限", "不要局限", "不限定", "不限于", "不要只看"))
            or re.search(r"\b(?:all|every|any)\s+(?:product\s+)?categories?\b|\bacross\s+all\s+categories\b|\bnot limited to\b", lower)
        )
        explicit_pet_category = ("宠物用品" in text or re.search(r"\bpet supplies\b", lower))
        category_value = "ALL" if all_categories_requested or not explicit_pet_category else "Pet Supplies"
    if category_value.upper() in {"ALL", "ALL CATEGORIES", "*", "全部", "全部类目", "全类目", "不限"}:
        category_value = "ALL"
    elif "宠物" in category_value or any(re.search(rf"\b{re.escape(w)}\b", category_value, re.I)
                                       for w in PET_WORDS):
        category_value = "Pet Supplies"
    return {"market": market_value.upper(), "category": category_value, "query": text}


def _num(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value == 1
    return str(value or "").strip().lower() in {"1", "true", "yes", "y", "on"}


def _is_test_label(value: Any) -> bool:
    normalized = str(value or "").strip().upper()
    tokens = {token for token in re.split(r"[^A-Z0-9]+", normalized) if token}
    return bool(tokens & TEST_SOURCE_LABELS)


def _is_test_evidence(value: Any) -> bool:
    if not isinstance(value, dict):
        return _is_test_label(value)
    return (
        _as_bool(value.get("contains_test_data"))
        or _as_bool(value.get("is_test_data"))
        or bool(value.get("test_fields"))
        or _is_test_label(value.get("test_marker"))
        or _is_test_label(value.get("source_type"))
        or _is_test_label(value.get("data_source"))
    )


def _is_test_item(item: Any) -> bool:
    return (
        bool(getattr(item, "contains_test_data", False))
        or bool(getattr(item, "test_fields", None))
        or _is_test_label(getattr(item, "data_source", None))
        or _is_test_label(getattr(item, "source", None))
    )


def _iso(value: Any) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else (str(value) if value is not None else None)


def _age_days(value: Any) -> int | None:
    if isinstance(value, datetime):
        parsed = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    elif isinstance(value, date):
        parsed = datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    elif value:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            parsed = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            return None
    else:
        return None
    return int((datetime.now(timezone.utc) - parsed.astimezone(timezone.utc)).total_seconds() // 86400)


def _item_payload(item: SelectionItem) -> dict:
    return {
        "item_id": int(item.id),
        "run_id": int(item.run_id) if item.run_id is not None else None,
        "market": item.market,
        "asin": item.asin,
        "parent_asin": item.parent_asin,
        "variant_role": item.variant_role,
        "variant_confirmed": bool(item.variant_confirmed),
        "url": item.url,
        "main_image_url": item.main_image_url,
        "title": item.title,
        "brand": item.brand,
        "category": item.category,
        "listing_date": _iso(item.listing_date),
        "price": _num(item.price),
        "currency": item.currency,
        "fulfillment": item.fulfillment,
        "monthly_bought": {
            "source_text": item.monthly_bought_text,
            "low": item.monthly_bought_low,
            "high": item.monthly_bought_high,
            "is_exact_daily_sales": False,
        },
        "rank": item.rank,
        "rank_category": item.rank_category,
        "source": item.source,
        "data_source": item.data_source,
        "collected_at": _iso(item.collected_at),
        "bucket": item.bucket,
        "stage": item.stage,
        "contains_test_data": bool(item.contains_test_data),
        "test_fields": list(item.test_fields or []),
    }


def _pet_category(category: str) -> bool:
    return category.upper() == "PET SUPPLIES" or "宠物" in category or bool(PET_RE.search(category))


def _matches_category(item: SelectionItem, category: str) -> bool:
    if category == "ALL":
        return True
    haystack = " ".join((item.category or "", item.title or "")).strip()
    if _pet_category(category):
        return bool(PET_RE.search(haystack))
    return category.casefold() in haystack.casefold()


def _offer_payload(offer: SelectionOffer) -> dict:
    return {
        "offer_id": int(offer.id),
        "item_id": int(offer.item_id),
        "supplier_name": offer.supplier_name,
        "url": offer.url,
        "spec": offer.spec,
        "set_pieces": offer.set_pieces,
        "unit_price": _num(offer.unit_price),
        "currency": offer.currency,
        "price_condition": offer.price_condition,
        "spec_matched": bool(offer.spec_matched),
        "is_comparable": bool(offer.is_comparable),
        "is_selected": bool(offer.is_selected),
        "evidence": offer.evidence or {},
        "quoted_at": _iso(offer.quoted_at),
        "note": offer.note,
    }


def _risk_group(check_type: str | None) -> str | None:
    value = str(check_type or "").upper()
    if "TRADE" in value or "BRAND" in value or value in {"TESS", "USPTO_TRADEMARK"}:
        return "trademark"
    if "PATENT" in value or value in {"DESIGN", "IP"}:
        return "patent"
    if any(key in value for key in ("CERT", "REGULATORY", "SAFETY", "COMPLIANCE", "FDA", "CPSC")):
        return "certification"
    return None


def _risk_evidence_complete(check: SelectionRiskCheck) -> bool:
    return (
        str(check.conclusion or "").upper() in {"CLEAR", "RISK"}
        and bool(check.source)
        and check.searched_at is not None
        and bool(check.query_terms or check.evidence_url or check.matches)
    )


def _risk_payload(check: SelectionRiskCheck) -> dict:
    matches = check.matches if isinstance(check.matches, list) else []
    images = check.images if isinstance(check.images, list) else []
    query_terms = check.query_terms if isinstance(check.query_terms, list) else []
    return {
        "check_id": int(check.id),
        "check_type": check.check_type,
        "query_terms": query_terms,
        "source": check.source,
        "searched_at": _iso(check.searched_at),
        "matches": matches[:10],
        "images": images[:5],
        "similarity_note": check.similarity_note,
        "similarity_level": check.similarity_level,
        "conclusion": check.conclusion,
        "evidence_url": check.evidence_url,
        "note": check.note,
        "evidence_complete": _risk_evidence_complete(check),
    }


def _validated_compute_cost(inp: CostInput) -> dict:
    """Run the existing formula only when numeric inputs are sane; fail closed otherwise."""
    mode = str(inp.mode or "").upper()
    if mode not in {"FBM", "FBA"}:
        return compute_cost(inp)  # preserve the pricing module's explicit invalid-mode error

    invalid: dict[str, str] = {}
    mode_cost_fields = (("unit_cost", "first_leg", "last_leg", "ad_reserve") if mode == "FBM"
                        else ("unit_cost", "first_leg", "fulfillment_fee", "storage_share", "ad_reserve"))
    numeric_fields = ("selling_price", "fx_rate", "platform_fee_rate", "threshold", *mode_cost_fields)
    parsed: dict[str, float | None] = {}
    for field in numeric_fields:
        raw = getattr(inp, field, None)
        value = _num(raw)
        parsed[field] = value
        if raw is not None and value is None:
            invalid[field] = "not numeric"
        elif value is not None and not math.isfinite(value):
            invalid[field] = "must be finite"
    price = parsed["selling_price"]
    if price is None or price <= 0:
        invalid.setdefault("selling_price", "must be greater than zero")
    fx = parsed["fx_rate"]
    if fx is not None and fx <= 0:
        invalid.setdefault("fx_rate", "must be greater than zero")
    fee_rate = parsed["platform_fee_rate"]
    if fee_rate is not None and not 0 <= fee_rate <= 1:
        invalid.setdefault("platform_fee_rate", "must be between zero and one")
    threshold = parsed["threshold"]
    if threshold is not None and not 0 <= threshold < 1:
        invalid.setdefault("threshold", "must be in [0, 1)")
    for field in mode_cost_fields:
        value = parsed[field]
        if value is not None and field != "ad_reserve" and value < 0:
            invalid.setdefault(field, "cost cannot be negative")
        if field == "ad_reserve" and value is not None and value < 0:
            invalid.setdefault(field, "advertising reserve cannot be negative")

    if not invalid:
        return compute_cost(inp)

    required = FBM_REQUIRED if mode == "FBM" else FBA_REQUIRED
    missing = []
    for field in required:
        if field == "ad_plan":
            if inp.ad_plan not in ("NONE", "RESERVE_10PCT"):
                missing.append(field)
        elif getattr(inp, field, None) is None:
            missing.append(field)
    invalid_codes = [f"invalid_{field}" for field in invalid]
    missing.extend(code for code in invalid_codes if code not in missing)
    return {
        "mode": mode,
        "selling_price": price if price is not None and math.isfinite(price) else None,
        "price_currency": inp.price_currency or "UNKNOWN",
        "cost_currency": inp.cost_currency or "UNKNOWN",
        "fx_rate": fx if fx is not None and math.isfinite(fx) else None,
        "parts": [],
        "total_cost": None,
        "margin": None,
        "threshold": threshold if threshold is not None and math.isfinite(threshold) else None,
        "passes_threshold": None,
        "status": "PENDING",
        "missing_inputs": missing,
        "missing_labels": [FIELD_LABELS.get(code.removeprefix("invalid_"), code)
                            for code in missing],
        "invalid_inputs": invalid,
        "transit_days_max": TRANSIT_DAYS[mode],
        "contains_test_data": bool(inp.contains_test_data),
        "test_fields": list(inp.test_fields or []),
        "formula": "未运行利润公式：检测到无效数值输入。",
        "disclaimer": "输入无效或非有限，未给出利润率结论。",
    }


class MarketScreeningService:
    """Read-only, organization-scoped screening over existing selection records."""

    def __init__(self, db: Session, org_id: int, user_id: int | None = None):
        self.db = db
        self.org_id = int(org_id)
        self.user_id = user_id
        self._items_cache: dict[int, SelectionItem] | None = None
        self._offers_cache: list[Any] | None = None
        self._risks_cache: list[SelectionRiskCheck] | None = None
        self._test_data_item_ids: set[int] = set()

    def _items(self, item_ids: list[int] | None) -> list[SelectionItem]:
        ids = sorted({int(x) for x in (item_ids or []) if x is not None})
        if not ids:
            return []
        if self._items_cache is None:
            self._items_cache = {}
        missing = [item_id for item_id in ids if item_id not in self._items_cache]
        if missing:
            rows = (self.db.query(SelectionItem)
                    .filter(SelectionItem.org_id == self.org_id, SelectionItem.id.in_(missing))
                    .order_by(SelectionItem.id.asc()).all())
            self._items_cache.update({int(row.id): row for row in rows})
        return [self._items_cache[item_id] for item_id in ids if item_id in self._items_cache]

    def market_scan(self, *, query: str | None = None, market: str | None = None,
                    category: str | None = None, run_id: int | None = None,
                    max_items: int | None = DEFAULT_MAX_ITEMS,
                    include_test_data: bool = False,
                    keyword: str | None = None) -> dict:
        include_test_data = _as_bool(include_test_data)
        scope = infer_screening_scope(query, market, category)
        search_value = str(keyword or "").strip().casefold()
        try:
            requested_limit = int(max_items) if max_items not in (None, "") else 0
        except (TypeError, ValueError):
            requested_limit = 0
        max_items = min(requested_limit, MAX_ITEMS) if requested_limit > 0 else None
        query_rows = self.db.query(SelectionItem, SelectionRun)
        if run_id is None:
            query_rows = query_rows.outerjoin(SelectionRun, and_(
                SelectionRun.id == SelectionItem.run_id,
                SelectionRun.org_id == self.org_id))
        else:
            # 直接 inner join 并限制当前组织：一次查询同时校验 run 权限和读取商品。
            query_rows = query_rows.join(SelectionRun, and_(
                SelectionRun.id == SelectionItem.run_id,
                SelectionRun.org_id == self.org_id))
            query_rows = query_rows.filter(SelectionRun.id == int(run_id))
        query_rows = query_rows.filter(
            SelectionItem.org_id == self.org_id,
            func.upper(SelectionItem.market) == scope["market"])
        rows = query_rows.order_by(SelectionItem.id.desc()).all()
        requested_run = next((run for _, run in rows if run is not None), None)

        unique: list[SelectionItem] = []
        seen_asins: set[str] = set()
        excluded_test = 0
        self._test_data_item_ids = set()
        for item, run in rows:
            if str(item.bucket or "").upper() == "EXCLUDED":
                continue
            is_test_record = (_is_test_item(item) or (run is not None and (
                bool(run.contains_test_data) or _is_test_label(run.data_source))))
            if not include_test_data and is_test_record:
                excluded_test += 1
                continue
            if not _matches_category(item, scope["category"]):
                continue
            if search_value:
                searchable = " ".join(str(value or "") for value in (
                    item.asin, item.parent_asin, item.title, item.brand, item.category,
                )).casefold()
                if search_value not in searchable:
                    continue
            identity = (str(item.market or "").upper(), str(item.asin or "").upper())
            if identity in seen_asins:
                continue
            seen_asins.add(identity)
            unique.append(item)
            if is_test_record:
                self._test_data_item_ids.add(int(item.id))

        selected = unique if max_items is None else unique[:max_items]
        ids = [int(item.id) for item in selected]
        self._test_data_item_ids.intersection_update(ids)
        test_data_included_count = len(self._test_data_item_ids)
        self._items_cache = {int(item.id): item for item in selected}
        source_counts: dict[str, int] = defaultdict(int)
        for item in selected:
            source_counts[str(item.data_source or item.source or "UNKNOWN").upper()] += 1
        notes = ["默认扫描当前组织该站点所有类目的已存档 selection_items，并按站点+ASIN去重；可显式传类目缩小范围。",
                 "本次不启动 Amazon/1688 外部实时爬取；逐条 ASIN 查找已确认商品身份映射，未确认时保持未关联、不猜配。",
                 "公开月购买量按来源区间展示，不解释为精确销量或日销量；未查询到记录不代表市场不存在商品。"]
        if run_id is not None and requested_run is None:
            notes.append("指定任务没有匹配商品，或任务不存在/不属于当前组织；未访问其他组织数据。")
        if not include_test_data:
            notes.append(f"已排除模拟/测试记录（扫描时识别到 {excluded_test} 条）。")
        elif test_data_included_count:
            notes.append(f"本次显式包含 {test_data_included_count} 条模拟/测试商品；结果仅供开发验证，不得作为生产选品依据。")
        if requested_run is not None:
            notes.append(f"数据任务：{requested_run.name}；状态={requested_run.status}；来源={requested_run.data_source}。")
        result = {
            "status": "MATCHED" if unique else "NO_MATCHING_STORED_DATA",
            "market": scope["market"],
            "category": scope["category"],
            "query": scope["query"],
            "keyword": str(keyword or "").strip() or None,
            "run_id": int(run_id) if run_id is not None else None,
            "source": "SAVED_SELECTION_ITEMS",
            "live_fetch_performed": False,
            "include_test_data": bool(include_test_data),
            "excluded_test_records_seen": excluded_test,
            "test_data_included_count": test_data_included_count,
            "development_only": bool(test_data_included_count),
            "candidate_count": len(unique),
            "returned_count": len(selected),
            "truncated": len(unique) > len(selected),
            "max_items": max_items,
            "source_counts": dict(source_counts),
            "external_sources_not_called": ["Amazon/marketplace live crawl", "1688 live search",
                                            "trademark/patent/certification registries"],
            "notes": notes,
        }
        item_payloads = []
        for item in selected:
            payload = _item_payload(item)
            payload["contains_test_data"] = int(item.id) in self._test_data_item_ids or _is_test_item(item)
            item_payloads.append(payload)
        return {"market_scan": result, "item_ids": ids, "items": item_payloads}

    @staticmethod
    def _snapshot_summary(snapshots: list[SelectionSnapshot]) -> dict:
        ordered = sorted(snapshots, key=lambda row: (row.snapshot_date or "", row.id or 0))
        valid = [row for row in ordered
                 if str(row.source_status or "OK").upper() == "OK"]
        prices_by_currency: dict[str, list[float]] = defaultdict(list)
        for snapshot in valid:
            price = _num(snapshot.price)
            if price is not None:
                prices_by_currency[str(snapshot.currency or "UNKNOWN").upper()].append(price)
        price_ranges = {
            currency: {"min": min(values), "max": max(values), "observations": len(values)}
            for currency, values in prices_by_currency.items()
        }
        bought_rows = [row for row in valid
                       if row.monthly_bought_low is not None or row.monthly_bought_high is not None
                       or row.monthly_bought_text]
        return {
            "recent_snapshot_count": len(ordered),
            "window_limit_per_item": 20,
            "snapshot_dates": {"from": _iso(ordered[0].snapshot_date) if ordered else None,
                               "to": _iso(ordered[-1].snapshot_date) if ordered else None},
            "source_status_counts": dict((status, sum(1 for row in ordered
                                                       if str(row.source_status or "OK").upper() == status))
                                         for status in sorted({str(row.source_status or "OK").upper()
                                                               for row in ordered})),
            "price_ranges_by_currency": price_ranges,
            "monthly_bought_observations": [{
                "snapshot_date": _iso(row.snapshot_date),
                "source_text": row.monthly_bought_text,
                "low": row.monthly_bought_low,
                "high": row.monthly_bought_high,
            } for row in bought_rows[-10:]],
            "rank_observation_count": sum(1 for row in valid if row.rank is not None),
            "is_complete_history": False,
            "note": "最多展示最近 20 个已保存快照；月购买量是各次页面展示区间，不能由差值推算日销量。",
        }

    def competition_analysis(self, item_ids: list[int] | None,
                             comparison_item_ids: list[int] | None = None) -> dict:
        """Compare target items against a saved comparison universe.

        When ``comparison_item_ids`` is omitted, targets also form the comparison
        universe (the historical behavior used by the screening agent).
        """
        items = self._items(item_ids)
        comparison_items = (self._items(comparison_item_ids)
                            if comparison_item_ids is not None else items)
        ids = [int(item.id) for item in items]
        snapshots_by_item: dict[int, list[SelectionSnapshot]] = defaultdict(list)
        if ids:
            ranked_snapshots = (self.db.query(
                SelectionSnapshot.id.label("snapshot_id"),
                func.row_number().over(
                    partition_by=SelectionSnapshot.item_id,
                    order_by=(SelectionSnapshot.snapshot_date.desc(), SelectionSnapshot.id.desc()),
                ).label("row_num"))
                .filter(SelectionSnapshot.org_id == self.org_id,
                        SelectionSnapshot.item_id.in_(ids)).subquery())
            snapshots = (self.db.query(SelectionSnapshot)
                         .join(ranked_snapshots,
                               SelectionSnapshot.id == ranked_snapshots.c.snapshot_id)
                         .filter(ranked_snapshots.c.row_num <= 20)
                         .order_by(SelectionSnapshot.item_id.asc(),
                                   SelectionSnapshot.snapshot_date.asc(),
                                   SelectionSnapshot.id.asc()).all())
            for snapshot in snapshots:
                snapshots_by_item[int(snapshot.item_id)].append(snapshot)

        groups: dict[tuple[str, str], list[SelectionItem]] = defaultdict(list)
        for item in comparison_items:
            key = ((item.category or "未知类目").strip().casefold(),
                   (item.currency or "UNKNOWN").upper())
            groups[key].append(item)

        category_summary: dict[str, dict] = {}
        asin_groups: dict[tuple[str, str], dict[str, SelectionItem]] = {}
        for key, rows in groups.items():
            category_key, currency = key
            asin_rows = {str(row.asin or "").upper(): row for row in rows}
            asin_groups[key] = asin_rows
            prices = [_num(row.price) for row in asin_rows.values() if _num(row.price) is not None]
            category_name = next((row.category for row in rows if row.category), "未知类目")
            group_key = f"{category_name}::{currency}"
            category_summary[group_key] = {
                "category": category_name,
                "currency": currency,
                "observed_listings_in_report_sample": len(asin_rows),
                "price_range": {"min": min(prices) if prices else None,
                                "median": float(median(prices)) if prices else None,
                                "max": max(prices) if prices else None},
                "ranked_listing_count": sum(1 for row in asin_rows.values() if row.rank is not None),
                "monthly_bought_range_coverage": sum(1 for row in asin_rows.values()
                                                      if row.monthly_bought_low is not None),
                "scope_note": "仅为本次已存档候选样本，不能视为该站点/类目的全量竞品数。",
            }

        by_item: dict[str, dict] = {}
        for item in items:
            key = ((item.category or "未知类目").strip().casefold(),
                   (item.currency or "UNKNOWN").upper())
            asin_rows = asin_groups.get(key, {})
            peers = [row for row in asin_rows.values()
                     if str(row.asin or "").upper() != str(item.asin or "").upper()]
            peers.sort(key=lambda row: (row.rank is None, row.rank or 10**12, row.id))
            by_item[str(item.id)] = {
                "item_id": int(item.id),
                "monthly_bought": {"raw": item.monthly_bought_text,
                                   "low": item.monthly_bought_low,
                                   "high": item.monthly_bought_high,
                                   "exact_sales_claimed": False},
                "price": _num(item.price),
                "currency": item.currency,
                "rank": item.rank,
                "rank_category": item.rank_category,
                "snapshot_history": self._snapshot_summary(snapshots_by_item[int(item.id)]),
                "observed_other_listings_in_saved_sample": len(peers),
                "competitor_count_is_marketwide": False,
                "sample_competitors": [{"asin": row.asin, "title": row.title,
                                         "brand": row.brand, "rank": row.rank,
                                         "rank_category": row.rank_category,
                                         "price": _num(row.price), "currency": row.currency,
                                         "monthly_bought": {"source_text": row.monthly_bought_text,
                                                             "low": row.monthly_bought_low,
                                                             "high": row.monthly_bought_high,
                                                             "is_exact_sales": False}}
                                        for row in peers[:5]],
                "missing_metrics": [name for name, value in (
                    ("monthly_bought_range", item.monthly_bought_low),
                    ("price", item.price), ("category_rank", item.rank)) if value is None],
                "source": item.source or item.data_source,
                "collected_at": _iso(item.collected_at),
            }
        return {
            "competition_analysis": {
                "by_item": by_item,
                "category_summary": category_summary,
                "method": "按当前报告中的已存档候选，统计购买量区间、售价、类目排名及样本内其他 listing 数。",
                "limitation": "样本内 listing 数不是全市场竞品数量；没有销量区间时保持未知，不以 0 代替。",
            }
        }

    def supplier_match(self, item_ids: list[int] | None,
                       include_test_data: bool = False) -> dict:
        """Link stored 1688 DataHub offers to each Amazon ASIN through confirmed identities.

        Both the Amazon ASIN mapping and the 1688 offer mapping must be CONFIRMED and share
        one global product identity. The UNION keeps this as one batched SQL round-trip while
        preserving explicit selection-workbench quotes as the only cost-eligible offers.
        """
        include_test_data = _as_bool(include_test_data)
        requested_ids = sorted({int(x) for x in (item_ids or []) if x is not None})
        items = self._items(requested_ids)
        item_by_id = {int(item.id): item for item in items}
        ids = sorted(item_by_id)
        if not ids:
            self._offers_cache = []
            return {"supplier_matches": {
                "by_item": {}, "live_1688_search_performed": False,
                "source": "SAVED_SELECTION_OFFERS_AND_DATABHUB_CONFIRMED_MAPPINGS",
                "note": "没有当前组织内有效的 Amazon 商品 ID。",
            }}

        selection_stmt = (
            select(
                literal("SELECTION_OFFER", type_=String(40)).label("source_type"),
                SelectionOffer.id.label("source_id"),
                SelectionOffer.item_id.label("item_id"),
                SelectionOffer.supplier_name.label("supplier_name"),
                SelectionOffer.url.label("url"),
                SelectionOffer.spec.label("spec"),
                SelectionOffer.set_pieces.label("set_pieces"),
                SelectionOffer.unit_price.label("unit_price"),
                SelectionOffer.currency.label("currency"),
                SelectionOffer.price_condition.label("price_condition"),
                SelectionOffer.spec_matched.label("spec_matched"),
                SelectionOffer.is_comparable.label("is_comparable"),
                SelectionOffer.is_selected.label("is_selected"),
                SelectionOffer.evidence.label("evidence"),
                SelectionOffer.quoted_at.label("quoted_at"),
                SelectionOffer.note.label("note"),
                SelectionItem.contains_test_data.label("contains_test_data"),
                literal(None, type_=Integer).label("moq"),
                literal(None, type_=String(24)).label("mapping_status"),
                literal(None, type_=String(30)).label("match_method"),
                literal(None, type_=Float).label("match_confidence"),
            )
            .select_from(SelectionOffer)
            .join(SelectionItem, and_(
                SelectionItem.id == SelectionOffer.item_id,
                SelectionItem.org_id == self.org_id))
            .where(SelectionOffer.org_id == self.org_id,
                   SelectionOffer.item_id.in_(ids))
        )

        # Map each workbench ASIN to the right Amazon marketplace identity, then join only
        # confirmed 1688 offers attached to that same identity. No title/category fuzzy match.
        amazon_mapping = aliased(ProductSourceMapping)
        datahub_identity = aliased(ProductIdentity)
        offer_mapping = aliased(ProductSourceMapping)
        datahub_offer = aliased(UnifiedProduct)
        market_clauses = []
        items_by_market: dict[str, list[int]] = defaultdict(list)
        for item in items:
            market_value = str(item.market or "").strip().upper()
            if market_value:
                items_by_market[market_value].append(int(item.id))
        for market_value, market_item_ids in items_by_market.items():
            platform_code = f"AMAZON_{market_value}"
            platform_match = or_(
                amazon_mapping.platform_code == platform_code,
                and_(amazon_mapping.platform_code == "AMAZON",
                     amazon_mapping.country_code == market_value),
            )
            market_clauses.append(and_(SelectionItem.id.in_(market_item_ids), platform_match))
        market_match = or_(*market_clauses) if market_clauses else literal(False, type_=Boolean)

        datahub_stmt = (
            select(
                literal("DATAHUB_1688_CONFIRMED_IDENTITY", type_=String(40)).label("source_type"),
                datahub_offer.id.label("source_id"),
                SelectionItem.id.label("item_id"),
                datahub_offer.supplier_name.label("supplier_name"),
                datahub_offer.url.label("url"),
                datahub_offer.spec.label("spec"),
                datahub_offer.bundle_pieces.label("set_pieces"),
                datahub_offer.price.label("unit_price"),
                datahub_offer.currency.label("currency"),
                literal(None, type_=String(200)).label("price_condition"),
                literal(False, type_=Boolean).label("spec_matched"),
                literal(False, type_=Boolean).label("is_comparable"),
                literal(False, type_=Boolean).label("is_selected"),
                offer_mapping.evidence.label("evidence"),
                datahub_offer.observed_at.label("quoted_at"),
                literal("DataHub 页面记录价；身份映射已确认，但规格/件数/成交条件仍需人工核对。",
                        type_=String(300)).label("note"),
                or_(datahub_offer.is_test_data, SelectionItem.contains_test_data).label("contains_test_data"),
                datahub_offer.moq.label("moq"),
                offer_mapping.match_status.label("mapping_status"),
                offer_mapping.match_method.label("match_method"),
                offer_mapping.confidence.label("match_confidence"),
            )
            .select_from(SelectionItem)
            .join(amazon_mapping, and_(
                amazon_mapping.org_id == self.org_id,
                amazon_mapping.external_id == SelectionItem.asin,
                market_match))
            .join(datahub_identity, and_(
                datahub_identity.org_id == self.org_id,
                datahub_identity.global_product_id == amazon_mapping.global_product_id,
                datahub_identity.status == "ACTIVE"))
            .join(offer_mapping, and_(
                offer_mapping.org_id == self.org_id,
                offer_mapping.global_product_id == datahub_identity.global_product_id,
                offer_mapping.match_status == "CONFIRMED",
                offer_mapping.unified_product_id.isnot(None)))
            .join(datahub_offer, and_(
                datahub_offer.org_id == self.org_id,
                datahub_offer.id == offer_mapping.unified_product_id,
                datahub_offer.record_type == "SUPPLIER_OFFER",
                datahub_offer.platform_code.in_({"ALIBABA_1688", "1688"})))
            .where(SelectionItem.org_id == self.org_id,
                   SelectionItem.id.in_(ids),
                   amazon_mapping.match_status == "CONFIRMED")
        )

        rows = self.db.execute(union_all(selection_stmt, datahub_stmt)).mappings().all()
        offers_by_item: dict[int, list[dict]] = defaultdict(list)
        datahub_by_item: dict[int, list[dict]] = defaultdict(list)
        selection_by_item: dict[int, list[dict]] = defaultdict(list)
        direct_offer_cache: list[Any] = []
        excluded_test_by_item: dict[int, int] = defaultdict(int)
        excluded_test_total = 0
        seen_source_rows: set[tuple[int, str, int]] = set()
        for row in rows:
            item_id = int(row["item_id"])
            source_type = str(row["source_type"])
            source_id = int(row["source_id"])
            row_key = (item_id, source_type, source_id)
            if row_key in seen_source_rows:
                continue
            seen_source_rows.add(row_key)
            source_evidence = row["evidence"]
            contains_test_data = (
                _as_bool(row["contains_test_data"])
                or _is_test_item(item_by_id.get(item_id))
                or _is_test_evidence(source_evidence)
            )
            if contains_test_data and not include_test_data:
                if source_type == "DATAHUB_1688_CONFIRMED_IDENTITY":
                    excluded_test_by_item[item_id] += 1
                    excluded_test_total += 1
                continue

            is_datahub = source_type == "DATAHUB_1688_CONFIRMED_IDENTITY"
            payload = {
                "offer_id": f"DH:{source_id}" if is_datahub else source_id,
                "source_id": source_id,
                "source_type": source_type,
                "source_label": "DataHub 1688（已确认商品身份映射）" if is_datahub else "选品工作台核价记录",
                "supplier_name": row["supplier_name"],
                "url": row["url"],
                "spec": row["spec"],
                "set_pieces": row["set_pieces"],
                "unit_price": _num(row["unit_price"]),
                "currency": row["currency"],
                "price_condition": row["price_condition"],
                "moq": row["moq"],
                "spec_matched": bool(row["spec_matched"]),
                "is_comparable": bool(row["is_comparable"]),
                "is_selected": bool(row["is_selected"]),
                "evidence": row["evidence"] or {},
                "quoted_at": _iso(row["quoted_at"]),
                "note": row["note"],
                "contains_test_data": contains_test_data,
                "identity_mapping_status": row["mapping_status"],
                "identity_match_method": row["match_method"],
                "identity_match_confidence": _num(row["match_confidence"]),
            }
            offers_by_item[item_id].append(payload)
            if is_datahub:
                datahub_by_item[item_id].append(payload)
            else:
                selection_by_item[item_id].append(payload)
                direct_offer_cache.append(SimpleNamespace(
                    id=source_id, item_id=item_id,
                    spec_matched=bool(row["spec_matched"]),
                    is_comparable=bool(row["is_comparable"]),
                    unit_price=row["unit_price"], is_selected=bool(row["is_selected"]),
                ))
        self._offers_cache = direct_offer_cache

        result: dict[str, dict] = {}
        for item_id in ids:
            rows_for_item = offers_by_item.get(item_id, [])
            rows_for_item.sort(key=lambda row: (row.get("quoted_at") or "", str(row["offer_id"])),
                               reverse=True)
            selection_rows = selection_by_item.get(item_id, [])
            datahub_rows = datahub_by_item.get(item_id, [])
            verified = [row for row in selection_rows
                        if row["spec_matched"] and row["is_comparable"]
                        and row["unit_price"] is not None]
            selected = next((row for row in selection_rows if row["is_selected"]), None)
            selected_verified = bool(selected and selected["spec_matched"]
                                      and selected["is_comparable"]
                                      and selected["unit_price"] is not None)
            if selected_verified:
                status = "SELECTED_VERIFIED_OFFER"
            elif verified:
                status = "VERIFIED_OFFERS_NEED_OPERATOR_SELECTION"
            elif selection_rows:
                status = "OFFERS_NEED_SPECIFICATION_REVIEW"
            elif datahub_rows:
                status = "DATABHUB_LINKED_OFFERS_NEED_SPECIFICATION_REVIEW"
            elif excluded_test_by_item.get(item_id):
                status = "DATABHUB_TEST_DATA_EXCLUDED"
            else:
                status = "NO_STORED_OFFER"
            if datahub_rows:
                datahub_link_status = "CONFIRMED_LINKED_OFFERS"
            elif excluded_test_by_item.get(item_id):
                datahub_link_status = "TEST_DATA_ONLY_EXCLUDED"
            else:
                datahub_link_status = "NO_CONFIRMED_LINKED_1688_OFFER"
            if selected_verified:
                human_action = None
            elif datahub_rows:
                human_action = ("已通过确认的 Amazon ASIN→商品身份→1688 映射找到 DataHub 记录；"
                                "请人工核对同款规格、件数、实际成交价、MOQ 与交期，再登记核价；"
                                "该页面记录价不会自动进入利润模型。")
            elif excluded_test_by_item.get(item_id):
                human_action = "对应的 DataHub 1688 记录含测试标记，已从生产分析中排除。"
            else:
                human_action = ("没有找到已确认映射的 DataHub 1688 货源或已核价报价；"
                                "未执行 1688 实时搜索，也不会按类目/标题猜配。")
            result[str(item_id)] = {
                "item_id": item_id,
                "status": status,
                "offers": rows_for_item,
                "offer_count": len(rows_for_item),
                "offers_truncated": False,
                "selection_offer_count": len(selection_rows),
                "datahub_linked_offer_count": len(datahub_rows),
                "datahub_link_status": datahub_link_status,
                "datahub_test_records_excluded": excluded_test_by_item.get(item_id, 0),
                "verified_match_count": len(verified),
                "selected_offer": selected,
                "selected_offer_verified": selected_verified,
                "human_action": human_action,
            }
        return {"supplier_matches": {
            "by_item": result,
            "live_1688_search_performed": False,
            "source": "SAVED_SELECTION_OFFERS_AND_DATABHUB_CONFIRMED_IDENTITY_MAPPINGS",
            "linkage_policy": ("按每条 Amazon ASIN 和站点查找已确认的平台映射，再关联同一 global_product_id "
                               "下已确认的 ALIBABA_1688 SUPPLIER_OFFER；不做标题/类目模糊自动配对。"),
            "datahub_test_records_excluded": excluded_test_total,
            "note": ("覆盖本次所选范围内的每个 Amazon ASIN；默认读取所有类目、全组织已存商品并按站点+ASIN去重。"
                     "DataHub 1688 记录只作对应货源证据展示，规格/可比性待人工核对，不自动用于成本或最终评分；"
                     "测试标记记录默认排除，旧数据不会因本次关联自动改标。"),
        }}

    def _cost_input_from_model(self, item: SelectionItem, model: SelectionCostModel,
                               selling_price: float | None = None) -> tuple[CostInput, str]:
        rules = model.rules if isinstance(model.rules, dict) else {}
        cost_currency = str(rules.get("cost_currency") or "CNY").upper()
        ad_reserve = _num(model.ad_reserve)
        if ad_reserve is None:
            ad_plan = None
        elif abs(ad_reserve) < 1e-12:
            ad_plan = "NONE"
        else:
            ad_plan = "RESERVE_10PCT"
        price = selling_price if selling_price is not None else _num(model.selling_price)
        inp = CostInput(
            mode=str(model.mode or "").upper(),
            selling_price=float(price or 0),
            price_currency=model.price_currency or item.currency or "USD",
            cost_currency=cost_currency,
            fx_rate=_num(model.fx_rate),
            unit_cost=_num(model.unit_cost),
            first_leg=_num(model.first_leg),
            last_leg=_num(model.last_leg),
            fulfillment_fee=_num(model.fulfillment_fee),
            storage_share=_num(model.storage_share),
            ad_plan=ad_plan,
            ad_reserve=ad_reserve,
            platform_fee_rate=_num(model.platform_fee_rate),
            threshold=_num(model.threshold) or DEFAULT_MARGIN_THRESHOLD,
            contains_test_data=bool(model.contains_test_data or _is_test_item(item)
                                    or int(item.id) in self._test_data_item_ids),
            test_fields=list(model.test_fields or item.test_fields or []),
        )
        basis = "cost_currency from saved rules" if rules.get("cost_currency") else "schema default CNY"
        return inp, basis

    def profit_analysis(self, item_ids: list[int] | None,
                        supplier_matches: dict | None = None) -> dict:
        items = self._items(item_ids)
        ids = [item.id for item in items]
        models = []
        if ids:
            models = (self.db.query(SelectionCostModel)
                      .filter(SelectionCostModel.org_id == self.org_id,
                              SelectionCostModel.item_id.in_(ids))
                      .order_by(SelectionCostModel.id.desc()).all())
        latest: dict[int, SelectionCostModel] = {}
        for model in models:
            latest.setdefault(model.item_id, model)
        supplier_by_item = (supplier_matches or {}).get("by_item", {})
        by_item: dict[str, dict] = {}
        for item in items:
            item_id = int(item.id)
            current_price = _num(item.price)
            model = latest.get(item_id)
            if model is not None:
                try:
                    stored_input, currency_basis = self._cost_input_from_model(item, model)
                    stored = _validated_compute_cost(stored_input)
                    stored_price = _num(model.selling_price)
                    currency_matches = (not item.currency or
                                        str(item.currency).upper() == str(model.price_currency or "USD").upper())
                    mode_matches = (str(item.fulfillment or "").upper()
                                    == str(model.mode or "").upper())
                    price_matches = (current_price is not None and stored_price is not None
                                     and abs(current_price - stored_price) <= 0.01
                                     and currency_matches and mode_matches)
                    test_only = bool(model.contains_test_data or _is_test_item(item)
                                     or item_id in self._test_data_item_ids)
                    preview = None
                    if current_price is not None and stored_price is not None and not price_matches:
                        preview_input, _ = self._cost_input_from_model(item, model, current_price)
                        try:
                            preview = _validated_compute_cost(preview_input)
                        except ValueError:
                            preview = None
                    rules = model.rules if isinstance(model.rules, dict) else {}
                    cost_validity = _num(rules.get("validity_days"))
                    fx_validity = _num(rules.get("fx_validity_days"))
                    if cost_validity is None or not math.isfinite(cost_validity) or cost_validity < 0:
                        cost_validity = None
                    if fx_validity is None or not math.isfinite(fx_validity) or fx_validity < 0:
                        fx_validity = None
                    cost_input_as_of = (rules.get("cost_as_of") or rules.get("unit_cost_as_of")
                                        or rules.get("supplier_quote_as_of"))
                    cost_age = _age_days(cost_input_as_of)
                    model_age = _age_days(model.computed_at)
                    fx_age = _age_days(model.fx_at)
                    cost_freshness = ("AS_OF_UNKNOWN" if cost_age is None else
                                      "FUTURE_DATED" if cost_age < 0 else
                                      "VALIDITY_UNKNOWN" if cost_validity is None else
                                      "STALE" if cost_age > cost_validity else "WITHIN_VALIDITY")
                    fx_freshness = ("AS_OF_UNKNOWN" if fx_age is None else
                                    "FUTURE_DATED" if fx_age < 0 else
                                    "VALIDITY_UNKNOWN" if fx_validity is None else
                                    "STALE" if fx_age > fx_validity else "WITHIN_VALIDITY")
                    freshness_status = ("STALE" if "STALE" in {cost_freshness, fx_freshness} else
                                        "FUTURE_DATED" if "FUTURE_DATED" in {cost_freshness, fx_freshness} else
                                        "WITHIN_VALIDITY" if cost_freshness == fx_freshness == "WITHIN_VALIDITY" else
                                        "UNKNOWN_OR_UNBOUNDED")
                    freshness_current = freshness_status == "WITHIN_VALIDITY"
                    complete = (not stored["missing_inputs"] and price_matches and not test_only
                                and stored.get("margin") is not None
                                and freshness_status not in {"STALE", "FUTURE_DATED"})
                    status = ("TEST_DATA_NOT_ELIGIBLE" if test_only else
                              "STALE_COST_CONTEXT" if freshness_status == "STALE" else
                              "FUTURE_DATED_COST_CONTEXT" if freshness_status == "FUTURE_DATED" else
                              "COMPLETE_CURRENT_PRICE" if complete else
                              "STALE_MARKET_OR_COST_CONTEXT" if not price_matches else "PENDING_MISSING_INPUTS")
                    by_item[str(item_id)] = {
                        "item_id": item_id,
                        "status": status,
                        "calculation_source": "SAVED_COST_MODEL_RECOMPUTED_READ_ONLY",
                        "cost_model_id": int(model.id),
                        "computed_at": _iso(model.computed_at),
                        "cost_model_age_days": model_age,
                        "cost_input_as_of": _iso(cost_input_as_of),
                        "cost_input_age_days": cost_age,
                        "cost_validity_days": cost_validity,
                        "cost_freshness": cost_freshness,
                        "fx_age_days": fx_age,
                        "fx_validity_days": fx_validity,
                        "fx_freshness": fx_freshness,
                        "freshness_status": freshness_status,
                        "current_decision_usable": bool(complete and freshness_current),
                        "stored_selling_price": stored_price,
                        "current_market_price": current_price,
                        "price_matches_cost_snapshot": price_matches,
                        "fulfillment_mode_matches_cost_snapshot": mode_matches,
                        "stored_result": stored,
                        "current_price_preview": preview,
                        "current_price_preview_is_final": False,
                        "margin": stored["margin"] if complete else None,
                        "missing_inputs": list(stored["missing_inputs"] or []),
                        "contains_test_data": bool(model.contains_test_data or item.contains_test_data),
                        "currency_basis": currency_basis,
                        "fx_source": model.fx_source,
                        "fx_at": _iso(model.fx_at),
                        "rules": model.rules or {},
                        "note": ("使用已保存模型的输入重算，不写库。成本币种未记录在独立列时按系统默认 CNY 说明；"
                                 "售价变化预览不作为最终利润结论。成本模型与汇率的时点/有效期单独披露，"
                                 "有效期未配置时不能自动视为仍新鲜。"),
                    }
                    continue
                except (TypeError, ValueError) as exc:
                    model_error = str(exc)
            else:
                model_error = None

            offers_for_item = supplier_by_item.get(str(item_id), {})
            selected = offers_for_item.get("selected_offer")
            selected_verified = bool(offers_for_item.get("selected_offer_verified"))
            mode = str(item.fulfillment or "").upper()
            missing_context = []
            if mode not in {"FBA", "FBM"}:
                missing_context.append("fulfillment")
            if current_price is None:
                missing_context.append("selling_price")
            if missing_context:
                by_item[str(item_id)] = {
                    "item_id": item_id,
                    "status": "NOT_COMPUTABLE",
                    "calculation_source": "NO_COMPLETE_SAVED_COST_MODEL",
                    "margin": None,
                    "freshness_status": "UNKNOWN",
                    "current_decision_usable": False,
                    "missing_inputs": missing_context,
                    "contains_test_data": bool(item.contains_test_data),
                    "note": "发货模式或当前售价缺失；没有用默认值替代。",
                    "model_error": model_error,
                }
                continue
            unit_cost = (selected.get("unit_price") if selected_verified and selected else None)
            cost_currency = (selected.get("currency") if selected_verified and selected
                             else "UNKNOWN")
            inp = CostInput(
                mode=mode,
                selling_price=current_price,
                price_currency=item.currency or "USD",
                cost_currency=cost_currency,
                fx_rate=None,
                unit_cost=unit_cost,
                first_leg=None,
                last_leg=None,
                fulfillment_fee=None,
                storage_share=None,
                ad_plan=None,
                platform_fee_rate=None,
                threshold=DEFAULT_MARGIN_THRESHOLD,
                contains_test_data=bool(item.contains_test_data),
                test_fields=list(item.test_fields or []),
            )
            calc = _validated_compute_cost(inp)
            by_item[str(item_id)] = {
                "item_id": item_id,
                "status": "PENDING_MISSING_INPUTS",
                "calculation_source": "CURRENT_MARKET_PRICE_PLUS_ONLY_SELECTED_VERIFIED_OFFER",
                "cost_model_id": None,
                "stored_result": calc,
                "current_price_preview": None,
                "current_price_preview_is_final": False,
                "margin": None,
                "freshness_status": "UNKNOWN",
                "current_decision_usable": False,
                "missing_inputs": list(calc["missing_inputs"]),
                "contains_test_data": bool(item.contains_test_data),
                "note": "仅对明确输入运行纯函数；缺少汇率/物流/平台费用/广告规则等时不输出净利率，未写入测算记录。",
            }
        return {"profit_analysis": {
            "by_item": by_item,
            "formula_engine": "app.agents.product_selection.pricing.compute_cost",
            "missing_values_policy": "未知保持 null；不把缺项当作 0；部分成本不等于可用利润。",
        }}

    def risk_report(self, item_ids: list[int] | None) -> dict:
        ids = sorted({int(x) for x in (item_ids or []) if x is not None})
        checks = []
        if ids:
            checks = (self.db.query(SelectionRiskCheck)
                      .filter(SelectionRiskCheck.org_id == self.org_id,
                              SelectionRiskCheck.item_id.in_(ids))
                      .order_by(SelectionRiskCheck.id.desc()).all())
        self._risks_cache = checks
        grouped: dict[int, dict[str, list[SelectionRiskCheck]]] = defaultdict(
            lambda: defaultdict(list))
        other: dict[int, list[SelectionRiskCheck]] = defaultdict(list)
        for check in checks:
            group = _risk_group(check.check_type)
            if group:
                grouped[int(check.item_id)][group].append(check)
            else:
                other[int(check.item_id)].append(check)
        by_item: dict[str, dict] = {}
        for item_id in ids:
            group_data: dict[str, dict] = {}
            for group in REQUIRED_RISK_GROUPS:
                rows = grouped[item_id].get(group, [])
                evidence = [_risk_payload(row) for row in rows]
                conclusive = bool(rows) and all(_risk_evidence_complete(row) for row in rows)
                conclusions = {str(row.conclusion or "UNKNOWN").upper() for row in rows}
                if not rows:
                    status = "NOT_CHECKED"
                elif "RISK" in conclusions:
                    status = "RISK_FLAG"
                elif conclusive and conclusions == {"CLEAR"}:
                    status = "RECORDED_CLEAR_REQUIRES_HUMAN_REVIEW"
                else:
                    status = "INCOMPLETE_OR_UNKNOWN"
                group_data[group] = {
                    "label": RISK_GROUP_LABELS[group],
                    "status": status,
                    "record_count": len(rows),
                    "evidence_complete": conclusive,
                    "checks": evidence,
                    "manual_review_required": True,
                }
            complete = all(group_data[group]["evidence_complete"] for group in REQUIRED_RISK_GROUPS)
            by_item[str(item_id)] = {
                "item_id": item_id,
                "required_checks": group_data,
                "required_checks_complete": complete,
                "other_checks": [_risk_payload(row) for row in other[item_id][:10]],
                "manual_legal_and_safety_review_required": True,
                "disclaimer": "检索记录只提供线索；未检索到不等于无风险，命中不自动等于侵权，也不是法律/认证结论。",
            }
        return {"risk_report": {
            "by_item": by_item,
            "live_registry_search_performed": False,
            "source": "SAVED_SELECTION_RISK_CHECKS",
            "required_groups": list(REQUIRED_RISK_GROUPS),
            "note": "只读取已有风险检查；当前 Agent 流程不自动查询 USPTO、专利、认证或法规数据库。",
        }}

    def score_candidates(self, item_ids: list[int] | None,
                         supplier_matches: dict | None = None,
                         profit_analysis: dict | None = None,
                         risk_report: dict | None = None,
                         competition_analysis: dict | None = None) -> dict:
        items = self._items(item_ids)
        ids = [int(item.id) for item in items]
        id_set = set(ids)
        if self._offers_cache is not None:
            offers = [row for row in self._offers_cache if int(row.item_id) in id_set]
        elif ids:
            offers = (self.db.query(SelectionOffer)
                      .filter(SelectionOffer.org_id == self.org_id,
                              SelectionOffer.item_id.in_(ids))
                      .order_by(SelectionOffer.id.desc()).all())
            self._offers_cache = offers
        else:
            offers = []
            self._offers_cache = []
        if self._risks_cache is not None:
            risks = [row for row in self._risks_cache if int(row.item_id) in id_set]
        elif ids:
            risks = (self.db.query(SelectionRiskCheck)
                     .filter(SelectionRiskCheck.org_id == self.org_id,
                             SelectionRiskCheck.item_id.in_(ids)).all())
            self._risks_cache = risks
        else:
            risks = []
            self._risks_cache = []
        supplier_by_item = (supplier_matches or {}).get("by_item", {})
        profit_by_item = (profit_analysis or {}).get("by_item", {})
        risk_by_item = (risk_report or {}).get("by_item", {})
        competition_by_item = (competition_analysis or {}).get("by_item", {})
        offers_by_item: dict[int, list[Any]] = defaultdict(list)
        risks_by_item: dict[int, list[SelectionRiskCheck]] = defaultdict(list)
        for offer in offers:
            offers_by_item[int(offer.item_id)].append(offer)
        for risk in risks:
            risks_by_item[int(risk.item_id)].append(risk)

        by_item: dict[str, dict] = {}
        for item in items:
            item_id = int(item.id)
            item_is_test_data = _is_test_item(item) or item_id in self._test_data_item_ids
            supply = supplier_by_item.get(str(item_id), {})
            profit = profit_by_item.get(str(item_id), {})
            risk = risk_by_item.get(str(item_id), {})
            comp = competition_by_item.get(str(item_id), {})
            verified_offers = [offer for offer in offers_by_item[item_id]
                               if offer.spec_matched and offer.is_comparable
                               and offer.unit_price is not None]
            missing_cost = list(profit.get("missing_inputs") or [])
            if profit.get("status") != "COMPLETE_CURRENT_PRICE":
                if profit.get("status") == "STALE_MARKET_OR_COST_CONTEXT":
                    missing_cost.append("CURRENT_PRICE_CURRENCY_OR_FULFILLMENT_DOES_NOT_MATCH_COST_SNAPSHOT")
                elif profit.get("status") == "TEST_DATA_NOT_ELIGIBLE":
                    missing_cost.append("TEST_COST_MODEL_NOT_ELIGIBLE_FOR_PRODUCTION_SCORING")
                elif not missing_cost:
                    missing_cost.append("CURRENT_COST_MODEL_NOT_COMPLETE")
            cost_obj = SimpleNamespace(margin=profit.get("margin"),
                                       missing_inputs=missing_cost)
            normalized_risks = [SimpleNamespace(
                conclusion=(str(r.conclusion).upper() if getattr(r, "conclusion", None) is not None else None),
                similarity_level=(str(r.similarity_level).upper()
                                  if getattr(r, "similarity_level", None) is not None else None))
                for r in risks_by_item[item_id]]
            try:
                calculated = score_item(
                    item, offers=verified_offers, risks=normalized_risks,
                    cost_model=cost_obj, margin_threshold=DEFAULT_MARGIN_THRESHOLD)
            except Exception as exc:  # fail closed: never fabricate a score
                calculated = {"item_id": item_id, "composite": None,
                              "verdict": "REVIEW", "blocked_by": [f"评分计算失败：{type(exc).__name__}"],
                              "dimensions": {}, "checks": {},
                              "composite_note": "算法异常，未给出结论"}
            human_gates = []
            if not supply.get("selected_offer_verified"):
                human_gates.append("尚无人工选定的同款同规格可比供应商报价")
            datahub_result_count = int(supply.get("datahub_linked_offer_count") or 0)
            if datahub_result_count < 3:
                human_gates.append(f"已确认映射的 1688 结果仅 {datahub_result_count} 条；至少 3 条，当前样本不足")
            if not risk.get("required_checks_complete"):
                human_gates.append("商标、专利、认证/安全检查证据不完整")
            if comp.get("rank") is None:
                human_gates.append("类目排名缺失，竞争分析不完整")
            if comp.get("monthly_bought", {}).get("low") is None:
                human_gates.append("公开购买量区间缺失，需求判断不完整")
            if not item.variant_confirmed and str(item.variant_role or "").upper() != "STANDALONE":
                human_gates.append("变体归属未确认，购买量可能属于父体")
            if profit.get("status") != "COMPLETE_CURRENT_PRICE":
                human_gates.append("当前可用净利率尚未完成或与现价/发货模式不一致")
            elif not profit.get("current_decision_usable", False):
                human_gates.append("成本模型/汇率时效未能按有效期规则确认；请人工核实最新报价与汇率")
            if item_is_test_data:
                human_gates.append("该商品为模拟/测试数据，不能作为生产选品依据")
            algorithm_verdict = calculated.get("verdict", "REVIEW")
            if algorithm_verdict != "PASS":
                human_gates.append("现有评分规则未给出通过结论；查看评分分项与阻断原因后再审核")
            recorded_risk = any(str(getattr(row, "conclusion", "")).upper() == "RISK"
                                for row in risks_by_item[item_id])
            below_margin = (profit.get("margin") is not None
                            and float(profit["margin"]) < DEFAULT_MARGIN_THRESHOLD)
            if recorded_risk or below_margin:
                preliminary = "HARD_BLOCKED_BY_CURRENT_EVIDENCE"
            elif item_is_test_data:
                preliminary = "TEST_DATA_ONLY_NOT_PRODUCTION_READY"
            elif algorithm_verdict == "PASS" and not human_gates:
                preliminary = "PROMISING_PENDING_OPERATOR_REVIEW"
            else:
                preliminary = "NEEDS_MORE_EVIDENCE_OR_OPERATOR_REVIEW"
            by_item[str(item_id)] = {
                **calculated,
                "algorithm_verdict": algorithm_verdict,
                "preliminary_recommendation": preliminary,
                "human_review_gates": human_gates,
                "final_business_decision": "NOT_MADE",
                "operator_review_status": "WAITING_FOR_OPERATOR",
                "contains_test_data": item_is_test_data,
                "competitor_sample_note": ("竞争样本数仅指已存档候选集，不是全市场竞品数。"
                                           if comp else "暂无可用的竞品样本分析。"),
            }
        return {"scoring": {
            "by_item": by_item,
            "engine": "app.agents.product_selection.strategy.score_item",
            "weights": {"demand": 0.30, "competition": 0.25,
                        "supply": 0.25, "compliance": 0.20},
            "decision_policy": "算法只给初筛结论；不会自动 TRY/ABANDON、采购、上架或替代运营审核。",
        }}

    @staticmethod
    def _coverage(item: dict, comp: dict, supplier: dict,
                  profit: dict, risk: dict) -> dict:
        checks = {
            "商品标题": bool(item.get("title")),
            "当前售价与币种": item.get("price") is not None and bool(item.get("currency")),
            "公开月购买量区间": item.get("monthly_bought", {}).get("low") is not None,
            "类目排名": item.get("rank") is not None,
            "样本内竞品对照": comp.get("observed_other_listings_in_saved_sample", 0) > 0,
            "变体归属已确认": (bool(item.get("variant_confirmed"))
                               or str(item.get("variant_role") or "").upper() == "STANDALONE"),
            "已有同款可比供应商报价": supplier.get("verified_match_count", 0) > 0,
            "人工已选定供应商报价": bool(supplier.get("selected_offer_verified")),
            "售价一致且完整的利润模型": profit.get("status") == "COMPLETE_CURRENT_PRICE",
            "商标检查有证据": risk.get("required_checks", {}).get("trademark", {}).get("evidence_complete", False),
            "专利检查有证据": risk.get("required_checks", {}).get("patent", {}).get("evidence_complete", False),
            "认证/安全检查有证据": risk.get("required_checks", {}).get("certification", {}).get("evidence_complete", False),
        }
        present = sum(1 for value in checks.values() if value)
        total = len(checks)
        missing = [label for label, value in checks.items() if not value]
        return {"complete_fields": present, "required_fields": total,
                "percent": round(present / total * 100, 1) if total else 0.0,
                "checks": checks, "missing_fields": missing,
                "formula": "已提供的证据项 / 12 项必需证据项；完整度不是商品质量或法律安全评分。"}

    @staticmethod
    def _five_dimension_assessment(item: dict, comp: dict, supplier: dict,
                                   profit: dict, risk: dict) -> dict:
        bought = item.get("monthly_bought") or {}
        history = comp.get("snapshot_history") or {}
        bought_observations = history.get("monthly_bought_observations") or []
        has_demand = bought.get("low") is not None or bought.get("high") is not None or bool(bought.get("raw"))
        demand = {
            "status": "OBSERVED" if has_demand else "UNKNOWN",
            "summary": (f"来源展示的月购买量区间 {bought.get('low') if bought.get('low') is not None else '未知'}–"
                        f"{bought.get('high') if bought.get('high') is not None else '未知'}；不是精确销量。"
                        if has_demand else "没有可用的购买量区间，需求强度未知。"),
            "evidence": {"source_text": bought.get("raw"), "low": bought.get("low"),
                         "high": bought.get("high"), "observations": len(bought_observations),
                         "snapshot_dates": history.get("snapshot_dates"),
                         "trend_note": "不同快照的区间变化不是单品日销量差值。"},
            "missing_fields": [] if has_demand else ["公开购买量/需求观测"],
            "source": item.get("source") or item.get("data_source"),
            "observed_at": item.get("collected_at"),
        }
        has_competition = (comp.get("rank") is not None or comp.get("price") is not None
                           or bool(comp.get("sample_competitors")))
        competition = {
            "status": "OBSERVED" if has_competition else "UNKNOWN",
            "summary": (f"类目排名 {comp.get('rank') if comp.get('rank') is not None else '未知'}；"
                        f"本次存档样本中观察到 {comp.get('observed_other_listings_in_saved_sample', 0)} 个其他 listing。"
                        if has_competition else "缺少排名、价格或可用竞品样本。"),
            "evidence": {"rank": comp.get("rank"), "rank_category": comp.get("rank_category"),
                         "price": comp.get("price"), "currency": comp.get("currency"),
                         "sample_count": comp.get("observed_other_listings_in_saved_sample", 0),
                         "sample_competitors": comp.get("sample_competitors") or [],
                         "sample_is_marketwide": False},
            "missing_fields": [] if has_competition else ["竞品价格/排名/样本"],
            "source": comp.get("source"), "observed_at": comp.get("collected_at"),
        }
        offer_rows = supplier.get("offers") or []
        datahub_offers = [offer for offer in offer_rows
                          if offer.get("source_type") == "DATAHUB_1688_CONFIRMED_IDENTITY"]
        offer_count = int(supplier.get("offer_count") or len(offer_rows))
        datahub_count = max(int(supplier.get("datahub_linked_offer_count") or 0), len(datahub_offers))
        named_datahub_suppliers = set()
        unknown_datahub_supplier_count = 0
        for offer in datahub_offers:
            supplier_name = " ".join(str(offer.get("supplier_name") or "").split())
            if supplier_name:
                named_datahub_suppliers.add(supplier_name.casefold())
            else:
                unknown_datahub_supplier_count += 1
        selected_verified = bool(supplier.get("selected_offer_verified"))
        supplier_status = supplier.get("status", "NO_STORED_OFFER")
        selection_offer_count = int(supplier.get("selection_offer_count") or 0)
        if datahub_count >= 3:
            supplier_dimension_status = "THREE_OR_MORE_1688_RESULTS_NEED_VERIFICATION"
            supplier_summary = (f"已找到 {datahub_count} 条 DataHub 1688 结果（达到至少 3 条样本门槛）；"
                                "每条来源的规格、件数及成交条件仍须人工核对。")
        elif datahub_count:
            supplier_dimension_status = "INSUFFICIENT_1688_RESULTS"
            supplier_summary = f"目前仅有 {datahub_count} 条 DataHub 1688 结果；至少 3 条，样本不足。"
        elif selection_offer_count:
            supplier_dimension_status = "NO_1688_RESULTS_WORKBENCH_QUOTES_ONLY"
            supplier_summary = (f"有 {selection_offer_count} 条工作台核价记录，但没有已确认映射的 DataHub 1688 结果；"
                                "两类来源不能互相替代。")
        elif offer_count:
            supplier_dimension_status = "NO_1688_RESULTS_OTHER_OFFERS_ONLY"
            supplier_summary = "有其他已存报价，但没有确认身份映射的 DataHub 1688 结果。"
        else:
            supplier_dimension_status = "UNKNOWN"
            supplier_summary = "没有已存档供应商报价或确认映射。"
        supplier_missing = []
        if datahub_count < 3:
            supplier_missing.append(f"至少 3 条 1688 结果（当前 {datahub_count} 条）")
        if datahub_count:
            supplier_missing.append("逐条人工核实来源、同款规格、件数、价格条件、MOQ 与交期")
        else:
            supplier_missing.append("已确认身份映射的 1688 结果及供货能力证据")
        supplier_dimension = {
            "status": supplier_dimension_status,
            "summary": supplier_summary,
            "evidence": {"selection_status": supplier_status,
                         "offer_count": offer_count,
                         "selection_offer_count": selection_offer_count,
                         "datahub_linked_offer_count": datahub_count,
                         "required_1688_result_count": 3,
                         "confirmed_1688_result_count": datahub_count,
                         "1688_result_count": datahub_count,
                         "sample_shortfall": max(0, 3 - datahub_count),
                         "named_supplier_count": len(named_datahub_suppliers),
                         "unknown_supplier_offer_count": unknown_datahub_supplier_count,
                         "verified_match_count": supplier.get("verified_match_count", 0),
                         "selected_workbench_offer_verified": selected_verified,
                         "1688_results": datahub_offers,
                         "offers_truncated": bool(supplier.get("offers_truncated", False)),
                         "datahub_quote_cost_eligible": False,
                         "note": "门槛按已确认映射的 1688 结果行数计算；具名供应商数仅作描述，不参与门槛。身份映射不等于同规格核实；已存页面报价只作货源证据，不能自动进入利润模型。"},
            "missing_fields": supplier_missing,
            "source": supplier.get("source"),
            "live_search_performed": False,
        }
        cost_status = str(profit.get("status") or "NOT_COMPUTABLE")
        cost_complete = cost_status == "COMPLETE_CURRENT_PRICE" and profit.get("margin") is not None
        freshness_status = str(profit.get("freshness_status") or "UNKNOWN")
        current_decision_usable = bool(profit.get("current_decision_usable", False))
        if cost_complete and current_decision_usable:
            dimension_cost_status = "CURRENT_PRICE_MODEL_WITHIN_VALIDITY"
            cost_summary = f"现价一致的成本模型净利率 {profit.get('margin'):.1%}，模型与汇率均在声明有效期内。"
        elif cost_complete:
            dimension_cost_status = "CURRENT_PRICE_MODEL_FRESHNESS_UNCONFIRMED"
            cost_summary = (f"现价一致的存档模型计算值 {profit.get('margin'):.1%}；"
                            "成本/汇率的有效期未能确认，不作为当前利润结论。")
        else:
            dimension_cost_status = cost_status
            cost_summary = "现价/发货模式不匹配、成本时效过期或成本缺项；当前利润结论未知。"
        cost_missing = [] if current_decision_usable else list(
            profit.get("missing_inputs") or ["成本模型与汇率的时点/有效期复核"])
        dynamic_cost = {
            "status": dimension_cost_status,
            "summary": cost_summary,
            "evidence": {"cost_model_id": profit.get("cost_model_id"),
                         "computed_at": profit.get("computed_at"),
                         "cost_model_age_days": profit.get("cost_model_age_days"),
                         "cost_input_as_of": profit.get("cost_input_as_of"),
                         "cost_input_age_days": profit.get("cost_input_age_days"),
                         "cost_validity_days": profit.get("cost_validity_days"),
                         "cost_freshness": profit.get("cost_freshness"),
                         "current_market_price": profit.get("current_market_price"),
                         "stored_selling_price": profit.get("stored_selling_price"),
                         "fx_source": profit.get("fx_source"), "fx_at": profit.get("fx_at"),
                         "fx_age_days": profit.get("fx_age_days"),
                         "fx_validity_days": profit.get("fx_validity_days"),
                         "fx_freshness": profit.get("fx_freshness"),
                         "freshness_status": freshness_status,
                         "margin": profit.get("margin") if cost_complete else None,
                         "current_decision_usable": current_decision_usable,
                         "current_price_preview": profit.get("current_price_preview"),
                         "preview_is_final": False,
                         "scenario_analysis": {
                             "status": "SIMULATED_CURRENT_PRICE_REPRICING" if profit.get("current_price_preview") else "NOT_PROVIDED",
                             "value_type": "SIMULATED",
                             "calculation": profit.get("current_price_preview"),
                             "note": "仅将存档模型售价替换为当前观察售价的测算预览；不代表未来价格/成本预测。",
                         }},
            "missing_fields": cost_missing,
            "source": profit.get("calculation_source"),
        }
        risk_groups = risk.get("required_checks") or {}
        risk_states = [entry.get("status") for entry in risk_groups.values()]
        risk_has_flag = "RISK_FLAG" in risk_states
        risk_clear = len(risk_groups) == len(REQUIRED_RISK_GROUPS) and all(
            state == "RECORDED_CLEAR_REQUIRES_HUMAN_REVIEW" for state in risk_states)
        product_risk = {
            "status": ("RISK_FLAG" if risk_has_flag else
                       "RECORDED_CLEAR_REQUIRES_HUMAN_REVIEW" if risk_clear else "INCOMPLETE_OR_UNKNOWN"),
            "summary": ("存在已存风险线索，须人工/法务/合规复核。" if risk_has_flag else
                        "商标、专利、认证/安全记录齐全；仍须人工确认适用性。" if risk_clear else
                        "风险检查不完整；缺记录不等于无风险。"),
            "evidence": {"required_checks": risk_groups,
                         "manual_review_required": True,
                         "live_registry_search_performed": False},
            "missing_fields": ([] if risk_clear else [
                RISK_GROUP_LABELS[group] for group in REQUIRED_RISK_GROUPS
                if (risk_groups.get(group) or {}).get("status") != "RECORDED_CLEAR_REQUIRES_HUMAN_REVIEW"]),
            "disclaimer": "线索不是法律/认证结论；未检索到不代表无风险。",
        }
        return {
            "framework": "PRODUCT_OPPORTUNITY_5D_V1",
            "market_demand": demand,
            "competition": competition,
            "supplier": supplier_dimension,
            "dynamic_cost": dynamic_cost,
            "product_risk": product_risk,
            "final_decision": "NOT_MADE",
            "human_review_required": True,
        }

    def review_package(self, *, item_ids: list[int] | None,
                       market_scan: dict | None, competition_analysis: dict | None,
                       supplier_matches: dict | None, profit_analysis: dict | None,
                       risk_report: dict | None, scoring: dict | None) -> dict:
        scan = market_scan or {}
        scan_meta = scan.get("market_scan", {})
        raw_items = {str(row.get("item_id")): row for row in (scan.get("items") or [])}
        competition_by_item = (competition_analysis or {}).get("by_item", {})
        supplier_by_item = (supplier_matches or {}).get("by_item", {})
        profit_by_item = (profit_analysis or {}).get("by_item", {})
        risk_by_item = (risk_report or {}).get("by_item", {})
        score_by_item = (scoring or {}).get("by_item", {})
        candidates = []
        completeness_by_item = {}
        reasons_by_item = {}
        for item_id in item_ids or []:
            key = str(item_id)
            item = raw_items.get(key)
            if not item:
                continue
            comp = competition_by_item.get(key, {})
            supplier = supplier_by_item.get(key, {})
            profit = profit_by_item.get(key, {})
            risk = risk_by_item.get(key, {})
            score = score_by_item.get(key, {})
            coverage = self._coverage(item, comp, supplier, profit, risk)
            completeness_by_item[key] = coverage
            reasons = []
            bought = item.get("monthly_bought") or {}
            if bought.get("low") is not None:
                high = bought.get("high")
                volume = (f"{bought['low']}–{high}" if high is not None else f"≥{bought['low']}")
                reasons.append(f"来源记录的公开月购买量区间为 {volume}（不是精确销量）。")
            else:
                reasons.append("未取得可用的公开购买量区间；需求强度暂不能确认。")
            if item.get("rank") is not None:
                reasons.append(f"存档类目排名为 {item['rank']}，类目={item.get('rank_category') or item.get('category') or '未知'}。")
            else:
                reasons.append("未取得类目排名，无法对竞争位置作结论。")
            history = comp.get("snapshot_history") or {}
            if history.get("recent_snapshot_count", 0):
                reasons.append(f"另有 {history['recent_snapshot_count']} 条近期历史快照可供价格/排名复核；"
                               "月购买量区间变化不代表该 ASIN 的日销量。")
            else:
                reasons.append("没有可用的历史商品快照；当前只有商品记录中的单次观测值。")
            if supplier.get("verified_match_count", 0):
                reasons.append(f"已存档 {supplier['verified_match_count']} 条规格已核对的选品工作台报价；是否采用仍需人工选择。")
            if supplier.get("datahub_linked_offer_count", 0):
                reasons.append(
                    f"另有 {supplier['datahub_linked_offer_count']} 条 DataHub 1688 报价通过该 ASIN 的已确认商品身份映射关联；"
                    "规格、件数与实际成交条件仍需人工核对，未自动用于成本模型。")
            elif not supplier.get("verified_match_count", 0):
                if supplier.get("datahub_test_records_excluded", 0):
                    reasons.append("发现的 DataHub 1688 关联记录含测试标记，已排除，不作为生产货源证据。")
                else:
                    reasons.append("未找到规格已核对的报价或已确认映射的 DataHub 1688 货源；未执行实时搜索。")
            datahub_result_count = int(supplier.get("datahub_linked_offer_count") or 0)
            if datahub_result_count < 3:
                reasons.append(f"已确认映射的 1688 结果 {datahub_result_count} 条，未达到至少 3 条样本门槛；当前只读存档中已有的记录已全部披露，不会补造或实时采集。")
            else:
                reasons.append(f"已确认映射的 1688 结果 {datahub_result_count} 条，达到样本数量门槛；规格、件数、成交条件仍需人工核对。")
            if profit.get("margin") is not None:
                reasons.append(f"当前售价一致的已保存成本模型净利率为 {profit['margin']:.1%}；请复核输入来源与时效。")
            else:
                reasons.append("完整、售价一致的净利率尚不可用：" + ("、".join(profit.get("missing_inputs") or [])
                                                                or profit.get("status", "未知")) + "。")
            risk_states = [entry.get("status") for entry in (risk.get("required_checks") or {}).values()]
            if any(state == "RISK_FLAG" for state in risk_states):
                reasons.append("至少一项存档风险检查包含风险线索，须由运营/法务/合规人员复核。")
            elif risk.get("required_checks_complete"):
                reasons.append("商标、专利及认证/安全检查均有存档证据，但仍需人工确认适用性和法律结论。")
            else:
                reasons.append("商标、专利或认证/安全检查不完整；缺少记录不等于无风险。")
            reasons.extend(score.get("human_review_gates") or [])
            classification = score.get("preliminary_recommendation", "NEEDS_MORE_EVIDENCE_OR_OPERATOR_REVIEW")
            dimensions = self._five_dimension_assessment(item, comp, supplier, profit, risk)
            candidates.append({
                "item_id": int(item_id),
                "asin": item.get("asin"),
                "title": item.get("title"),
                "market": item.get("market"),
                "category": item.get("category"),
                "price": item.get("price"),
                "currency": item.get("currency"),
                "monthly_bought": bought,
                "rank": item.get("rank"),
                "snapshot_history": history,
                "score": score.get("composite"),
                "algorithm_verdict": score.get("algorithm_verdict"),
                "preliminary_recommendation": classification,
                "supplier_status": supplier.get("status", "NO_STORED_OFFER"),
                "profit_status": profit.get("status", "NOT_COMPUTABLE"),
                "margin": profit.get("margin"),
                "risk_statuses": risk_states,
                "data_completeness": coverage,
                "dimensions": dimensions,
                "recommendation_reasons": reasons,
                "operator_review_status": "WAITING_FOR_OPERATOR",
                "final_business_decision": "NOT_MADE",
                "contains_test_data": bool(item.get("contains_test_data")),
            })
            reasons_by_item[key] = reasons

        priority = {"PROMISING_PENDING_OPERATOR_REVIEW": 0,
                    "NEEDS_MORE_EVIDENCE_OR_OPERATOR_REVIEW": 1,
                    "TEST_DATA_ONLY_NOT_PRODUCTION_READY": 2,
                    "HARD_BLOCKED_BY_CURRENT_EVIDENCE": 3}
        candidates.sort(key=lambda row: (priority.get(row["preliminary_recommendation"], 9),
                                         -(row["score"] if row["score"] is not None else -1)))
        completeness_values = [row["data_completeness"]["percent"] for row in candidates]
        average = round(sum(completeness_values) / len(completeness_values), 1) if candidates else 0.0
        positive = sum(1 for row in candidates
                       if row["preliminary_recommendation"] == "PROMISING_PENDING_OPERATOR_REVIEW")
        blocked = sum(1 for row in candidates
                      if row["preliminary_recommendation"] == "HARD_BLOCKED_BY_CURRENT_EVIDENCE")
        if candidates:
            total_matches = int(scan_meta.get("candidate_count") or len(candidates))
            truncation_note = (f"符合条件的存档商品共 {total_matches} 条，本次返回前 {len(candidates)} 条。"
                               if scan_meta.get("truncated") else "")
            summary = (f"已基于当前组织已保存的数据完成 {len(candidates)} 个候选的只读初筛；"
                       f"{positive} 个可优先进入人工评审，{blocked} 个被当前证据/硬门槛阻断。"
                       f"{truncation_note}这不是最终选品/上架/采购决定。")
        elif scan_meta.get("status") == "RUN_NOT_FOUND":
            summary = "指定选品任务不存在或不属于当前组织；未读取其他组织数据，也未启动外部采集。"
        else:
            summary = (f"当前没有找到匹配的非测试 {scan_meta.get('market', 'US')} / "
                       f"{scan_meta.get('category', '目标类目')} 已存档商品；Agent 未启动外部采集，也未编造候选。")
        test_data_included_count = int(scan_meta.get("test_data_included_count") or 0)
        if test_data_included_count:
            summary += (f" 本次显式包含 {test_data_included_count} 条模拟/测试商品，"
                        "结果仅供开发验证，不得作为生产选品依据。")
        return {
            "candidate_list": candidates,
            "opportunity_assessment": {
                "framework": "PRODUCT_OPPORTUNITY_5D_V1",
                "mode": "EXISTING_PRODUCT_SELECTION",
                "dimension_order": ["market_demand", "competition", "supplier", "dynamic_cost", "product_risk"],
                "per_candidate": {str(row["item_id"]): row["dimensions"] for row in candidates},
                "note": "已有商品的五维分析基于本组织已存档记录；供应商映射、成本时效与风险结论仍需人工核验。",
            },
            "recommendation_reasons": reasons_by_item,
            "data_completeness": {
                "average_percent": average,
                "candidate_count": len(candidates),
                "per_candidate": completeness_by_item,
                "formula": "每个候选按 12 项市场、供应商、成本、风险证据字段计算覆盖率；不代表适销度。",
            },
            "review_gate": {
                "requires_human_confirm": True,
                "status": ("TEST_DATA_INCLUDED_HUMAN_REVIEW_ONLY" if test_data_included_count
                           else "WAITING_FOR_OPERATOR"),
                "test_data_included_count": test_data_included_count,
                "development_only": bool(test_data_included_count),
                "final_business_decision": "NOT_MADE",
                "human_checklist": [
                    "显式包含的模拟/测试数据仅供开发验证，不得作为生产选品依据。",
                    "复核需求、竞品样本代表性及变体购买量归属。",
                    "人工确认 1688 同款同规格、实际单件价、MOQ、交期和供货能力。",
                    "核实汇率、平台费、物流、仓储与广告假设，并确认成本模型时效。",
                    "人工/法务核查商标、专利、认证、安全与美国市场法规适用性。",
                    "由运营人员最终记录尝试、放弃或暂缓；Agent 不会代为决策。",
                ],
                "decision_written": False,
            },
            "summary": summary,
            "answer": summary,
            "source_disclosure": {
                "market_data": "当前组织已保存的 selection_items；默认所有类目、按站点+ASIN去重",
                "supplier_data": ("selection_offers + DataHub 已确认的 Amazon ASIN↔商品身份↔1688 SUPPLIER_OFFER 映射；"
                                  "DataHub 记录只作货源证据展示，待人工核对规格和成交条件"),
                "cost_data": "仅已保存成本模型/人工选定的可比报价及显式输入；DataHub页面记录价不自动进入成本模型",
                "risk_data": "仅已保存的 selection_risk_checks；没有自动查询外部登记库",
                "test_data_included_count": test_data_included_count,
                "development_only": bool(test_data_included_count),
                "external_fetch_performed": False,
                "business_rows_written": False,
            },
        }

    def run_screening(self, payload: dict) -> dict:
        """Compatibility path for direct execute(); graph runs the same steps as Skills."""
        include_test_data = _as_bool(payload.get("include_test_data", False))
        scan = self.market_scan(
            query=(payload.get("query") or payload.get("question")
                   or payload.get("message") or payload.get("content")),
            market=payload.get("market"), category=payload.get("category"),
            run_id=payload.get("run_id"), max_items=payload.get("max_items", DEFAULT_MAX_ITEMS),
            include_test_data=include_test_data)
        ids = scan["item_ids"]
        competition = self.competition_analysis(ids)
        suppliers = self.supplier_match(ids, include_test_data=include_test_data)
        profit = self.profit_analysis(ids, suppliers["supplier_matches"])
        risks = self.risk_report(ids)
        scoring = self.score_candidates(ids, suppliers["supplier_matches"],
                                        profit["profit_analysis"], risks["risk_report"],
                                        competition["competition_analysis"])
        report = self.review_package(
            item_ids=ids, market_scan=scan,
            competition_analysis=competition["competition_analysis"],
            supplier_matches=suppliers["supplier_matches"],
            profit_analysis=profit["profit_analysis"],
            risk_report=risks["risk_report"], scoring=scoring["scoring"])
        return {**scan, **competition, **suppliers, **profit, **risks, **scoring, **report,
                "test_data_included_count": int(scan["market_scan"].get("test_data_included_count") or 0),
                "development_only": bool(scan["market_scan"].get("development_only")),
                "analysis_batches": ["selection_items + selection_runs",
                                     "selection_snapshots",
                                     "selection_offers + DataHub confirmed 1688 identity mappings",
                                     "selection_cost_models", "selection_risk_checks"],
                "requires_human_confirm": True}
