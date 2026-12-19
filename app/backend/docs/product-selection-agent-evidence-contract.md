# Product Selection Agent: evidence contract

Version: `PRODUCT_OPPORTUNITY_5D_V1`

## Workflow separation

| Use case | Entry point | Evidence store | Behavior |
| --- | --- | --- | --- |
| Existing Amazon product / ASIN screening | `product_selection` action `screen_market` | `selection_items`, snapshots, selection offers, saved cost models, saved risk checks, confirmed DataHub identity mappings | Read-only. Defaults to the selected marketplace's saved items across all categories; category is an optional filter. No live Amazon/1688 or registry lookup. |
| Research profile / self-developed product project | `product_selection` action `analyze`, `profile_id` | `product_research_profiles`, `product_weekly_facts`, `product_research_sources` | Builds the same five-dimension evidence package. With non-test weekly facts, it also writes the legacy score result and moves the profile to `SCREENED`; without facts it returns the five-dimension gaps without writing a score. |

Neither path commits the operator's final selection, purchase, development, or listing decision. `decision_gate.final_decision` / `final_business_decision` remains `NOT_MADE`; a separate human review/decision step is required.

## Shared dimensions

1. `market_demand`
2. `competition`
3. `supplier`
4. `dynamic_cost`
5. `product_risk`

Each dimension returns a status, human-readable summary, source/evidence payload, `missing_fields`, and (where available) source timestamps. Missing evidence remains unknown; a missing value is never converted to zero.

### Existing-ASIN evidence

- Demand uses the saved public monthly-purchase interval and snapshot history. The interval is not an exact sales count; snapshots are not differenced into daily sales.
- Competition uses saved rank, price, and the report's saved candidate sample. Its sample count is not the marketplace-wide competitor count.
- Supplier evidence includes every currently stored DataHub result linked through confirmed Amazon ASIN → product identity → 1688 offer mappings. A minimum of **3 1688 result rows per candidate** is measured by result rows, not distinct supplier names. The response exposes required/confirmed row counts, the named-supplier count (descriptive only), and `sample_shortfall`. When fewer than three exist, the actual eligible rows are shown; no missing row is generated. Test-marked item, offer, or mapping-evidence rows are excluded by default and disclosed as excluded.
- Confirmed identity mapping is not a verified same-spec match. DataHub prices remain evidence only and are not eligible for the margin calculation. A separately saved, operator-selected comparable `SelectionOffer` and a complete saved cost model are needed for the existing deterministic margin path.
- Cost evidence carries the saved model timestamp, FX timestamp/source, age, and any validity policy present in `rules`. If validity/refresh rules are absent, the result is marked as freshness unconfirmed and cannot be called current decision-ready. An explicit expired/future-dated model is not treated as a current margin.
- Risk reads existing `SelectionRiskCheck` rows only. Missing trademark, patent, certification/safety/regulatory checks are unknown, not clear. A recorded `CLEAR` is still subject to human/legal review.

### Research-profile / self-development evidence

`ProductResearchSource.payload` is JSON. All fields below are optional, but structured data is needed for a dimension to move beyond unknown/unstructured. Set `dimension` explicitly; the analyzer does not infer a dimension from a title or category.

#### Demand and competition facts

`ProductWeeklyFact` rows provide demand and (when populated) competition observations. Relevant fields include `week_start`, `net_sales_qty`, `net_revenue`, `currency`, `trend_score`, `competition_index`, and `data_source`. The output includes fact IDs/date ranges and the last observation's age. Net quantity, net revenue, and currency must be explicitly supplied when recording a weekly fact; zero is reserved for a confirmed zero, while optional gross profit, trend, and competition inputs may remain absent. Optional source evidence can use:

```json
{
  "dimension": "market_demand",
  "demand_observations": [
    {
      "metric": "monthly_search_volume",
      "value": 12500,
      "unit": "searches/month",
      "period": "2026-10",
      "geography": "US",
      "category_scope": "explicitly defined product/category",
      "observed_at": "2026-11-01T00:00:00Z",
      "method": "Source's published method",
      "note": "Coverage and limitations"
    }
  ]
}
```

Each metric remains a separate observation; different units, periods, geographies, or scopes are not silently aggregated. There is no implicit market-size/TAM estimate. Competition index meaning must be defined by its source.

#### Supplier quotes

```json
{
  "dimension": "supplier",
  "platform": "1688",
  "supplier_quotes": [
    {
      "platform": "1688",
      "supplier_name": "Supplier name",
      "url": "https://detail.1688.com/offer/example.html",
      "quoted_at": "2026-11-01T00:00:00Z",
      "unit_price": 12.5,
      "currency": "CNY",
      "spec": "Color / size / material",
      "set_pieces": 1,
      "price_condition": "MOQ price; tax/freight terms stated here",
      "moq": 100,
      "lead_time_days": 14,
      "operator_verification": {
        "source_verified": false,
        "specification_verified": false,
        "piece_count_verified": false,
        "transaction_terms_verified": false
      }
    }
  ]
}
```

The 3-result threshold is a count of 1688 results, not distinct supplier names. `VERIFIED_1688_SAMPLE_READY` requires at least three rows and explicit operator verification of source, specification, piece count, transaction terms, price/currency, MOQ, and lead time on each row. Regardless of verification, a supplier quote has `cost_eligible: false`; it never enters the profit model automatically.

#### Dynamic cost model

```json
{
  "dimension": "dynamic_cost",
  "cost_as_of": "2026-11-01T00:00:00Z",
  "validity_days": 7,
  "fx_as_of": "2026-11-01T00:00:00Z",
  "fx_validity_days": 1,
  "fx_source": "Named FX source",
  "cost_model": {
    "mode": "FBA",
    "selling_price": 29.99,
    "price_currency": "USD",
    "cost_currency": "CNY",
    "fx_rate": 7.1,
    "unit_cost": 35.0,
    "first_leg": 8.0,
    "fulfillment_fee": 5.1,
    "storage_share": 0.4,
    "platform_fee_rate": 0.15,
    "ad_plan": "NONE",
    "threshold": 0.3,
    "scenarios": [
      {
        "name": "Operator-defined downside",
        "overrides": {"selling_price": 27.99, "unit_cost": 38.0},
        "assumptions": "Explicit operator assumption; not a forecast"
      }
    ]
  }
}
```

`FBM` also requires `last_leg`; `FBA` requires `fulfillment_fee`, `storage_share`, and an explicit `ad_plan` (`NONE` or `RESERVE_10PCT`). Missing required inputs, invalid values, currencies, or freshness remain visible and suppress a decision-ready margin. Scenarios are computed only from explicit assumptions; no default upside/downside is invented. All scenario outputs are labeled simulated.

#### Product-risk checks

```json
{
  "dimension": "product_risk",
  "risk_checks": [
    {
      "type": "trademark",
      "conclusion": "UNKNOWN",
      "source": "Registry/source name",
      "searched_at": "2026-11-01T00:00:00Z",
      "query_terms": ["brand / product terms"],
      "evidence_url": "https://example.invalid/record",
      "matches": [],
      "similarity_level": "UNKNOWN",
      "note": "Search coverage and limitations"
    }
  ]
}
```

Recognized check groups are `trademark`, `patent` / `design_patent`, and `certification` / `safety` / `regulatory`. A complete recorded check requires a conclusion (`CLEAR` or `RISK`), source, timestamp, and query/evidence. `CLEAR` is not a legal, regulatory, or certification opinion; no external registry is queried by the Agent.

## Provenance and test-data policy

- Every research source is identified by its `ProductResearchSource.id`, `source_type`, `source_name`, `reference`, `fetched_at`, and optional `confidence`.
- Facts carry their row ID, week, data source, and values in the evidence package. The model does not infer missing citations or measurements.
- Test/mock/demo/simulated sources and facts are excluded by default, including explicit payload flags/markers and row-level markers on demand, competition, supplier, and risk evidence. `include_test_data` is opt-in and the response is marked `TEST_DATA_INCLUDED_HUMAN_REVIEW_ONLY`; such analysis is development-only.
- Existing-ASIN screening is organization-scoped and defaults to excluding item/run `contains_test_data`, test/mock/demo/simulated source labels, non-empty item `test_fields`, and row-level test markers on stored supplier/mapping evidence. `include_test_data` is an explicit development-only opt-in; it does not start collection or make excluded test evidence production-eligible.

## API / Skill input

For the research path, pass `profile_id`; `weights` is optional and applies only to the legacy three-part auxiliary score; `include_test_data` defaults to `false`. The five-dimension assessment is not silently reweighted by that legacy score. The Agent does not issue external requests or start collection jobs.
