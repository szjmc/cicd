"""Read-only summaries for already archived DataHub 1688 supplier offers.

This module never searches or crawls 1688. It only summarizes rows returned by the
confirmed-identity lookup, excluding every source other than a confirmed DataHub offer.
"""
from __future__ import annotations

import math
from collections import defaultdict
from statistics import median
from typing import Any

DATAHUB_OFFER_SOURCE = "DATAHUB_1688_CONFIRMED_IDENTITY"
DEFAULT_REQUIRED_1688_RESULTS = 3


def _is_flagged(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value == 1
    return str(value or "").strip().lower() in {"1", "true", "yes", "y", "on"}


def summarize_saved_datahub_1688(
    match_result: dict[str, Any], *, required_results: int = DEFAULT_REQUIRED_1688_RESULTS,
) -> dict[str, Any]:
    """Build per-Amazon-item counts from confirmed, saved DataHub result rows.

    The minimum is interpreted as at least three distinct result rows. Multiple results
    from one supplier still count as results, while named-supplier diversity is reported
    separately and never used to satisfy the threshold.
    """
    required = max(1, int(required_results))
    root = match_result.get("supplier_matches", match_result)
    raw_by_item = root.get("by_item") or {}
    by_item: dict[str, dict[str, Any]] = {}

    for raw_item_id, raw_match in raw_by_item.items():
        try:
            item_id = int(raw_item_id)
        except (TypeError, ValueError):
            continue

        # Keep every real matching row in the response. Do not hide unknown supplier names,
        # non-priced rows, or rows whose specs still need operator review.
        offers = [
            dict(row) for row in (raw_match.get("offers") or [])
            if isinstance(row, dict)
            and row.get("source_type") == DATAHUB_OFFER_SOURCE
            and not _is_flagged(row.get("contains_test_data"))
            and not _is_flagged(row.get("is_test_data"))
            and str(row.get("identity_mapping_status") or "").upper() == "CONFIRMED"
        ]

        def _sort_price(row: dict[str, Any]) -> tuple[bool, str, float, str, str]:
            raw_price = row.get("unit_price")
            try:
                price_value = float(raw_price) if raw_price is not None else 0.0
            except (TypeError, ValueError):
                price_value = 0.0
            if not math.isfinite(price_value):
                price_value = 0.0
            return (
                raw_price is None,
                str(row.get("currency") or "UNKNOWN").upper(),
                price_value,
                str(row.get("supplier_name") or "").casefold(),
                str(row.get("offer_id") or ""),
            )

        offers.sort(key=_sort_price)

        supplier_rows: dict[str, dict[str, Any]] = {}
        prices_by_currency: dict[str, list[float]] = defaultdict(list)
        unknown_supplier_offers = 0
        for offer in offers:
            supplier_name = " ".join(str(offer.get("supplier_name") or "").split())
            if supplier_name:
                supplier_key = supplier_name.casefold()
                supplier = supplier_rows.setdefault(supplier_key, {
                    "supplier_name": supplier_name,
                    "offer_count": 0,
                })
                supplier["offer_count"] += 1
            else:
                unknown_supplier_offers += 1

            price = offer.get("unit_price")
            try:
                numeric_price = float(price) if price is not None else None
            except (TypeError, ValueError):
                numeric_price = None
            if numeric_price is not None and math.isfinite(numeric_price) and numeric_price > 0:
                currency = str(offer.get("currency") or "UNKNOWN").upper()
                prices_by_currency[currency].append(numeric_price)

        result_count = len(offers)
        supplier_count = len(supplier_rows)
        excluded_test_count = int(raw_match.get("datahub_test_records_excluded") or 0)
        if result_count >= required:
            status = "READY_FOR_COMPARISON"
        elif offers:
            status = "INSUFFICIENT_1688_RESULTS"
        elif excluded_test_count:
            status = "TEST_DATA_ONLY_EXCLUDED"
        else:
            status = "NO_CONFIRMED_LINKED_1688_OFFER"

        price_ranges = {
            currency: {
                "min": min(values),
                "median": float(median(values)),
                "max": max(values),
                "offer_count": len(values),
            }
            for currency, values in sorted(prices_by_currency.items())
        }
        by_item[str(item_id)] = {
            "item_id": item_id,
            "status": status,
            "required_1688_result_count": required,
            "confirmed_1688_result_count": result_count,
            "sample_shortfall": max(0, required - result_count),
            "named_supplier_count": supplier_count,
            "unknown_supplier_offer_count": unknown_supplier_offers,
            "suppliers": sorted(
                supplier_rows.values(),
                key=lambda row: (row["supplier_name"].casefold(), row["supplier_name"]),
            ),
            "price_ranges_by_currency": price_ranges,
            "datahub_test_records_excluded": excluded_test_count,
            "datahub_link_status": raw_match.get("datahub_link_status") or
                                   "NO_CONFIRMED_LINKED_1688_OFFER",
            "offers": offers,
            "offers_truncated": False,
            "live_fetch_performed": False,
            "cost_eligible": False,
            "note": (
                "门槛按已确认映射的 1688 结果行数计算，不按供应商家数；多个结果可来自同一供应商。"
                "所有符合范围的已存结果均保留。规格、套装件数、页面展示价与实际成交条件仍需人工核对，"
                "报价不自动进入利润模型。"
            ),
        }

    return {
        "source": "DATAHUB_SAVED_CONFIRMED_IDENTITY_MAPPINGS",
        "live_fetch_performed": False,
        "required_1688_result_count": required,
        "by_item": by_item,
        "note": (
            "仅读取当前组织已存 DataHub 1688 SUPPLIER_OFFER；不启动实时搜索、不按标题或类目猜配；"
            "测试记录默认排除。三条门槛按结果行数计算，不要求三家不同供应商。"
        ),
    }
