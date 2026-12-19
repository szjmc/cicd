from datetime import date, datetime, timezone

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.agents.graph import plans
from app.agents.product_selection.market_screening import (
    MarketScreeningService,
    _risk_evidence_complete,
    _risk_group,
    _validated_compute_cost,
    infer_screening_scope,
)
from app.agents.product_selection.pricing import CostInput
from app.agents.product_selection.supplier_comparison import summarize_saved_datahub_1688
from app.models.datahub import ProductIdentity, ProductSourceMapping, UnifiedProduct
from app.models.selection_pipeline import (
    SelectionCostModel,
    SelectionItem,
    SelectionOffer,
    SelectionRiskCheck,
    SelectionRun,
    SelectionSnapshot,
)
from app.models.user import Organization
from app.skills.registry import get_skill


@pytest.fixture()
def selection_db():
    """A private in-memory DB; never uses the configured business/test database."""
    engine = create_engine("sqlite+pysqlite:///:memory:")
    models = (Organization, SelectionRun, SelectionItem, SelectionSnapshot,
              SelectionOffer, SelectionCostModel, SelectionRiskCheck,
              ProductIdentity, UnifiedProduct, ProductSourceMapping)
    for model in models:
        model.__table__.create(engine)
    db = sessionmaker(bind=engine)()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


def _add_confirmed_datahub_match(db, org_id, item, *, offer_suffix: str,
                                offer_mapping_status: str = "CONFIRMED",
                                offer_is_test: bool = False,
                                offer_mapping_evidence: dict | None = None):
    identity = ProductIdentity(
        org_id=org_id, global_product_id=f"GP-{item.asin}", identity_type="SPU",
        title=item.title, category=item.category, bundle_pieces=1,
        status="ACTIVE", canonical=True)
    db.add(identity)
    db.flush()
    amazon_listing = UnifiedProduct(
        org_id=org_id, unified_code=f"AMZ-{item.asin}", global_product_id=identity.id,
        platform_code="AMAZON_US", record_type="LISTING", external_id=item.asin,
        title=item.title, category=item.category, country_code="US", is_test_data=False)
    supplier_offer = UnifiedProduct(
        org_id=org_id, unified_code=f"1688-{offer_suffix}", global_product_id=identity.id,
        platform_code="ALIBABA_1688", record_type="SUPPLIER_OFFER",
        external_id=offer_suffix, title=f"Supplier listing for {item.asin}",
        category=item.category, spec="same-size candidate", bundle_pieces=1,
        price=6.25, currency="CNY", supplier_name=f"Supplier {offer_suffix}",
        moq=10, url=f"https://detail.1688.com/offer/{offer_suffix}.html",
        observed_at=datetime.now(timezone.utc), is_test_data=offer_is_test)
    db.add_all([amazon_listing, supplier_offer])
    db.flush()
    db.add_all([
        ProductSourceMapping(
            org_id=org_id, global_product_id=identity.global_product_id,
            identity_id=identity.id, unified_product_id=amazon_listing.id,
            country_code="US", platform_code="AMAZON_US", external_id=item.asin,
            match_method="MANUAL", match_status="CONFIRMED", confidence=1.0,
            evidence={"confirmed_for_test": True}),
        ProductSourceMapping(
            org_id=org_id, global_product_id=identity.global_product_id,
            identity_id=identity.id, unified_product_id=supplier_offer.id,
            country_code="CN", platform_code="ALIBABA_1688", external_id=offer_suffix,
            match_method="MANUAL", match_status=offer_mapping_status,
            confidence=1.0 if offer_mapping_status == "CONFIRMED" else 0.6,
            evidence=(offer_mapping_evidence if offer_mapping_evidence is not None else {
                "confirmed_for_test": offer_mapping_status == "CONFIRMED"})),
    ])


def test_scope_and_risk_evidence_are_explicit():
    assert infer_screening_scope("请筛选美国宠物用品") == {
        "market": "US", "category": "Pet Supplies", "query": "请筛选美国宠物用品"}
    assert infer_screening_scope("UK cat toys")["market"] == "UK"
    assert infer_screening_scope(None)["category"] == "ALL"
    assert infer_screening_scope("US all categories")["category"] == "ALL"
    assert infer_screening_scope("不要局限于宠物用品")["category"] == "ALL"
    assert infer_screening_scope(None, "Amazon.com", "Pet Supplies")["market"] == "US"
    assert _risk_group("TRADEMARK") == "trademark"
    assert _risk_group("PATENT") == "patent"
    assert _risk_group("CERTIFICATION") == "certification"
    assert _risk_group("OTHER") is None
    assert not _risk_evidence_complete(type("Risk", (), {
        "conclusion": "UNKNOWN", "source": "USPTO", "searched_at": datetime.now(timezone.utc),
        "query_terms": ["cat perch"], "evidence_url": None, "matches": [],
    })())
    invalid_fx = _validated_compute_cost(CostInput(
        mode="FBM", selling_price=25.0, fx_rate=0.0, unit_cost=2.0,
        first_leg=1.0, last_leg=1.0, platform_fee_rate=0.15))
    assert invalid_fx["margin"] is None
    assert "invalid_fx_rate" in invalid_fx["missing_inputs"]


def test_screen_market_reads_stored_records_and_waits_for_operator(selection_db):
    db = selection_db
    org = Organization(name="Testing Org", code="SCREEN-TEST")
    other_org = Organization(name="Other Org", code="SCREEN-OTHER")
    db.add_all([org, other_org])
    db.flush()
    org_id = org.id

    run = SelectionRun(org_id=org.id, name="US pet crawl", market="US", category="Pet Supplies",
                       criteria={}, status="COMPLETED", data_source="CRAWL", contains_test_data=False)
    other_run = SelectionRun(org_id=other_org.id, name="Other org run", market="US",
                             category="Pet Supplies", criteria={}, status="COMPLETED",
                             data_source="CRAWL", contains_test_data=False)
    db.add_all([run, other_run])
    db.flush()

    item = SelectionItem(
        org_id=org.id, run_id=run.id, market="US", asin="B0PET00001",
        title="Cat Window Perch for Indoor Cats", category="Pet Supplies > Cats",
        price=29.99, currency="USD", fulfillment="FBA",
        monthly_bought_text="200+ bought in past month", monthly_bought_low=200,
        rank=10000, rank_category="Pet Supplies", variant_role="STANDALONE",
        variant_confirmed=True, bucket="CANDIDATE", source="CRAWL",
        data_source="CRAWL", contains_test_data=False,
    )
    peer = SelectionItem(
        org_id=org.id, run_id=run.id, market="US", asin="B0PET00002",
        title="Cat Scratching Toy", category="Pet Supplies > Cats", price=19.99,
        currency="USD", fulfillment="FBA", monthly_bought_low=150,
        monthly_bought_high=240, rank=20000, rank_category="Pet Supplies",
        variant_role="STANDALONE", variant_confirmed=True, bucket="CANDIDATE",
        source="CRAWL", data_source="CRAWL", contains_test_data=False,
    )
    test_item = SelectionItem(
        org_id=org.id, run_id=run.id, market="US", asin="B0PETTEST1",
        title="Dog Bowl (test record)", category="Pet Supplies > Dogs", price=9.99,
        currency="USD", fulfillment="FBM", bucket="CANDIDATE", source="TEST",
        data_source="TEST", contains_test_data=True,
    )
    cross_org_item = SelectionItem(
        org_id=other_org.id, run_id=other_run.id, market="US", asin="B0OTHER001",
        title="Dog Leash", category="Pet Supplies > Dogs", price=12.99,
        currency="USD", fulfillment="FBM", bucket="CANDIDATE", source="CRAWL",
        data_source="CRAWL", contains_test_data=False,
    )
    db.add_all([item, peer, test_item, cross_org_item])
    db.flush()
    _add_confirmed_datahub_match(db, org.id, item, offer_suffix="A10001")
    _add_confirmed_datahub_match(db, org.id, peer, offer_suffix="A10002")

    db.add(SelectionSnapshot(
        org_id=org.id, item_id=item.id, snapshot_date=date(2026, 11, 16),
        price=29.99, currency="USD", monthly_bought_text="200+ bought in past month",
        monthly_bought_low=200, rank=10000, fulfillment="FBA", source_status="OK"))
    db.add(SelectionOffer(
        org_id=org.id, item_id=item.id, supplier_name="Supplier A",
        url="https://detail.1688.com/offer/example", spec="large grey", set_pieces=1,
        unit_price=5.0, currency="CNY", spec_matched=True, is_comparable=True,
        is_selected=True, evidence={"spec_check": "same size"}))
    db.add(SelectionCostModel(
        org_id=org.id, item_id=item.id, mode="FBA", selling_price=29.99,
        price_currency="USD", fx_rate=7.2, unit_cost=5.0, first_leg=2.0,
        fulfillment_fee=5.0, storage_share=0.5, ad_reserve=0,
        platform_fee_rate=0.15, threshold=0.30,
        rules={"cost_currency": "CNY"}, contains_test_data=False))
    for check_type in ("TRADEMARK", "PATENT", "CERTIFICATION"):
        db.add(SelectionRiskCheck(
            org_id=org.id, item_id=item.id, check_type=check_type,
            query_terms=["cat perch"], source="manual record",
            searched_at=datetime.now(timezone.utc), matches=[],
            conclusion="CLEAR", similarity_level="NONE"))
    db.commit()

    before_items = db.query(SelectionItem).count()
    before_costs = db.query(SelectionCostModel).count()
    before_offers = db.query(SelectionOffer).count()
    query_statements = []
    event.listen(db.get_bind(), "before_cursor_execute",
                 lambda conn, cursor, statement, params, context, executemany:
                 query_statements.append(statement))
    result = MarketScreeningService(db, org_id, 7).run_screening({
        "query": "美国宠物用品选品筛选", "market": "US", "category": "Pet Supplies",
    })

    assert len(query_statements) == 5, query_statements
    assert result["market_scan"]["source"] == "SAVED_SELECTION_ITEMS"
    assert result["market_scan"]["live_fetch_performed"] is False
    assert result["market_scan"]["candidate_count"] == 2  # excludes test data and the other org
    candidate = next(row for row in result["candidate_list"] if row["item_id"] == item.id)
    assert candidate["profit_status"] == "COMPLETE_CURRENT_PRICE"
    assert candidate["margin"] == pytest.approx(0.6485, abs=0.001)
    assert candidate["supplier_status"] == "SELECTED_VERIFIED_OFFER"
    candidate_supplier = result["supplier_matches"]["by_item"][str(item.id)]
    assert candidate_supplier["datahub_link_status"] == "CONFIRMED_LINKED_OFFERS"
    assert candidate_supplier["datahub_linked_offer_count"] == 1
    datahub_offer = next(row for row in candidate_supplier["offers"]
                         if row["source_type"] == "DATAHUB_1688_CONFIRMED_IDENTITY")
    assert datahub_offer["identity_mapping_status"] == "CONFIRMED"
    assert datahub_offer["spec_matched"] is False  # identity link does not prove exact spec
    assert datahub_offer["unit_price"] == pytest.approx(6.25)
    assert candidate["risk_statuses"] == ["RECORDED_CLEAR_REQUIRES_HUMAN_REVIEW"] * 3
    assert candidate["snapshot_history"]["recent_snapshot_count"] == 1
    assert candidate["data_completeness"]["required_fields"] == 12
    assert candidate["data_completeness"]["percent"] == 100.0
    assert candidate["preliminary_recommendation"] == "NEEDS_MORE_EVIDENCE_OR_OPERATOR_REVIEW"
    assert candidate["dimensions"]["supplier"]["status"] == "INSUFFICIENT_1688_RESULTS"
    assert candidate["dimensions"]["supplier"]["evidence"]["required_1688_result_count"] == 3
    assert candidate["dimensions"]["supplier"]["evidence"]["confirmed_1688_result_count"] == 1
    assert candidate["dimensions"]["supplier"]["evidence"]["1688_result_count"] == 1
    assert candidate["dimensions"]["supplier"]["evidence"]["named_supplier_count"] == 1
    assert candidate["dimensions"]["supplier"]["evidence"]["unknown_supplier_offer_count"] == 0

    incomplete = next(row for row in result["candidate_list"] if row["item_id"] == peer.id)
    assert incomplete["margin"] is None
    assert incomplete["profit_status"] == "PENDING_MISSING_INPUTS"
    assert incomplete["supplier_status"] == "DATABHUB_LINKED_OFFERS_NEED_SPECIFICATION_REVIEW"
    peer_supplier = result["supplier_matches"]["by_item"][str(peer.id)]
    assert [row["source_id"] for row in peer_supplier["offers"]
            if row["source_type"] == "DATAHUB_1688_CONFIRMED_IDENTITY"]
    assert "NOT_CHECKED" in incomplete["risk_statuses"]
    assert result["review_gate"]["requires_human_confirm"] is True
    assert result["review_gate"]["status"] == "WAITING_FOR_OPERATOR"
    assert result["review_gate"]["decision_written"] is False
    assert result["source_disclosure"]["external_fetch_performed"] is False
    assert result["source_disclosure"]["business_rows_written"] is False
    assert db.query(SelectionItem).count() == before_items
    assert db.query(SelectionCostModel).count() == before_costs
    assert db.query(SelectionOffer).count() == before_offers


def test_market_scan_defaults_to_all_categories_and_returns_all_asins(selection_db):
    db = selection_db
    org = Organization(name="All Categories Org", code="ALL-CATS")
    db.add(org)
    db.flush()
    for index in range(60):
        is_pet = index % 2 == 0
        db.add(SelectionItem(
            org_id=org.id, market="US", asin=f"B0ALL{index:05d}",
            title=f"Stored listing {index}",
            category="Pet Supplies > Dogs" if is_pet else "Kitchen & Dining",
            currency="USD", bucket="CANDIDATE", source="CRAWL",
            data_source="CRAWL", contains_test_data=False))
    db.commit()

    service = MarketScreeningService(db, org.id)
    all_categories = service.market_scan(market="US")
    assert all_categories["market_scan"]["category"] == "ALL"
    assert all_categories["market_scan"]["candidate_count"] == 60
    assert all_categories["market_scan"]["returned_count"] == 60
    assert all_categories["market_scan"]["truncated"] is False
    assert all_categories["market_scan"]["max_items"] is None
    assert len(all_categories["item_ids"]) == 60

    pet_only = service.market_scan(market="US", category="Pet Supplies")
    assert pet_only["market_scan"]["candidate_count"] == 30


def test_market_scan_keyword_keeps_saved_peer_comparison_context(selection_db):
    db = selection_db
    org = Organization(name="Competitor Analysis Org", code="COMP-ANALYSIS")
    db.add(org)
    db.flush()
    db.add_all([
        SelectionItem(org_id=org.id, market="US", asin="B0ACME0001",
                      title="Acme Storage Basket", brand="Acme", category="Home Storage",
                      currency="USD", price=19.99, rank=120, rank_category="Home Storage",
                      monthly_bought_text="50+ bought", monthly_bought_low=50,
                      bucket="CANDIDATE", source="CRAWL", data_source="CRAWL"),
        SelectionItem(org_id=org.id, market="US", asin="B0PEER0001",
                      title="Comparable Storage Basket", brand="PeerCo", category="Home Storage",
                      currency="USD", price=24.99, rank=80, rank_category="Kitchen Storage",
                      monthly_bought_text="20+ bought", monthly_bought_low=20,
                      bucket="CANDIDATE", source="CRAWL", data_source="CRAWL"),
        SelectionItem(org_id=org.id, market="US", asin="B0OTHER0001",
                      title="Pet Toy", brand="Other", category="Pet Supplies",
                      currency="USD", price=8.99, rank=30, rank_category="Pet Toys",
                      bucket="CANDIDATE", source="CRAWL", data_source="CRAWL"),
    ])
    db.commit()

    service = MarketScreeningService(db, org.id)
    targets = service.market_scan(market="US", category="Home Storage", keyword="Acme")
    context = service.market_scan(market="US", category="Home Storage")
    assert targets["market_scan"]["candidate_count"] == 1
    assert targets["items"][0]["asin"] == "B0ACME0001"

    report = service.competition_analysis(
        targets["item_ids"], comparison_item_ids=context["item_ids"]
    )["competition_analysis"]
    row = report["by_item"][str(targets["item_ids"][0])]
    assert row["observed_other_listings_in_saved_sample"] == 1
    assert row["sample_competitors"][0]["asin"] == "B0PEER0001"
    assert row["sample_competitors"][0]["rank_category"] == "Kitchen Storage"
    assert row["sample_competitors"][0]["monthly_bought"]["low"] == 20


def test_competitor_analysis_route_returns_saved_peer_context(selection_db):
    from types import SimpleNamespace

    from app.api.v1.product_selection import competition_analysis as route

    db = selection_db
    org = Organization(name="Competitor API Org", code="COMP-API")
    db.add(org)
    db.flush()
    db.add_all([
        SelectionItem(org_id=org.id, market="US", asin="B0TARGET001",
                      title="Target Storage Rack", brand="TargetCo", category="Home Storage",
                      currency="USD", price=31.0, rank=100, rank_category="Home Storage",
                      bucket="CANDIDATE", source="CRAWL", data_source="CRAWL"),
        SelectionItem(org_id=org.id, market="US", asin="B0PEER0001",
                      title="Peer Storage Rack", brand="PeerCo", category="Home Storage",
                      currency="USD", price=28.0, rank=90, rank_category="Closet Storage",
                      bucket="CANDIDATE", source="CRAWL", data_source="CRAWL"),
    ])
    db.commit()

    result = route(
        SimpleNamespace(state=SimpleNamespace(request_id="test")),
        market="US", category="Home Storage", keyword="TargetCo",
        run_id=None, max_items=50, include_test_data=False,
        db=db, user=SimpleNamespace(org_id=org.id, id=1),
    )["data"]
    assert result["scope"]["live_fetch_performed"] is False
    assert result["count"] == 1
    target = result["items"][0]
    assert target["asin"] == "B0TARGET001"
    assert target["competition"]["sample_competitors"][0]["asin"] == "B0PEER0001"
    assert target["competition"]["sample_competitors"][0]["rank_category"] == "Closet Storage"


def test_market_scan_excludes_test_source_tokens_and_test_fields_by_default(selection_db):
    db = selection_db
    org = Organization(name="Test Marker Org", code="TEST-MARKERS")
    db.add(org)
    db.flush()
    db.add_all([
        SelectionItem(org_id=org.id, market="US", asin="B0DEMO0001", title="Demo source",
                      category="Home", bucket="CANDIDATE", source="CRAWL",
                      data_source="ARENA-DEMO-ALL-MODULES-V1", contains_test_data=False),
        SelectionItem(org_id=org.id, market="US", asin="B0FLAG0001", title="Marked fields",
                      category="Home", bucket="CANDIDATE", source="CRAWL",
                      data_source="CRAWL", contains_test_data=False, test_fields=["rank"]),
        SelectionItem(org_id=org.id, market="US", asin="B0REAL0001", title="Real source",
                      category="Home", bucket="CANDIDATE", source="CRAWL",
                      data_source="CRAWL", contains_test_data=False),
    ])
    db.commit()

    service = MarketScreeningService(db, org.id)
    safe = service.market_scan(market="US")
    assert safe["market_scan"]["candidate_count"] == 1
    assert safe["market_scan"]["excluded_test_records_seen"] == 2
    assert [row["asin"] for row in safe["items"]] == ["B0REAL0001"]

    opt_in = service.market_scan(market="US", include_test_data=True)
    assert opt_in["market_scan"]["candidate_count"] == 3
    assert opt_in["market_scan"]["test_data_included_count"] == 2
    assert opt_in["market_scan"]["development_only"] is True
    included_rows = {row["asin"]: row for row in opt_in["items"]}
    assert included_rows["B0DEMO0001"]["contains_test_data"] is True
    assert included_rows["B0FLAG0001"]["contains_test_data"] is True

    report = service.run_screening({"market": "US", "include_test_data": True})
    assert report["development_only"] is True
    assert report["review_gate"]["status"] == "TEST_DATA_INCLUDED_HUMAN_REVIEW_ONLY"
    test_candidates = [row for row in report["candidate_list"] if row["asin"] in {"B0DEMO0001", "B0FLAG0001"}]
    assert len(test_candidates) == 2
    assert all(row["contains_test_data"] is True for row in test_candidates)
    assert all(row["preliminary_recommendation"] == "TEST_DATA_ONLY_NOT_PRODUCTION_READY"
               for row in test_candidates)


def test_datahub_mapping_test_markers_are_excluded_by_default(selection_db):
    db = selection_db
    org = Organization(name="Mapping Test Marker Org", code="MAP-TEST-MARKER")
    db.add(org)
    db.flush()
    item = SelectionItem(
        org_id=org.id, market="US", asin="B0MAPTEST1", title="Stored listing",
        category="Home", currency="USD", bucket="CANDIDATE", source="CRAWL",
        data_source="CRAWL", contains_test_data=False)
    db.add(item)
    db.flush()
    _add_confirmed_datahub_match(
        db, org.id, item, offer_suffix="MAPTEST",
        offer_mapping_evidence={"test_marker": "DEMO"})
    db.add(SelectionOffer(
        org_id=org.id, item_id=item.id, supplier_name="Test Factory",
        unit_price=0.01, currency="CNY", evidence={"is_test_data": "yes"}))
    db.commit()

    safe = MarketScreeningService(db, org.id).supplier_match([item.id])["supplier_matches"]["by_item"][str(item.id)]
    assert safe["datahub_linked_offer_count"] == 0
    assert safe["selection_offer_count"] == 0
    assert safe["datahub_test_records_excluded"] == 1
    assert safe["offers"] == []

    opt_in = MarketScreeningService(db, org.id).supplier_match(
        [item.id], include_test_data=True)["supplier_matches"]["by_item"][str(item.id)]
    assert opt_in["datahub_linked_offer_count"] == 1
    assert opt_in["selection_offer_count"] == 1
    assert all(row["contains_test_data"] is True for row in opt_in["offers"])


def test_datahub_match_requires_confirmed_links_and_excludes_test_offers(selection_db):
    db = selection_db
    org = Organization(name="DataHub Link Org", code="DH-LINK")
    db.add(org)
    db.flush()
    suspected_item = SelectionItem(
        org_id=org.id, market="US", asin="B0SUSPECT1", title="Product with suspected mapping",
        category="Home", currency="USD", bucket="CANDIDATE", source="CRAWL",
        data_source="CRAWL", contains_test_data=False)
    test_item = SelectionItem(
        org_id=org.id, market="US", asin="B0TESTMAP1", title="Product with test offer",
        category="Office", currency="USD", bucket="CANDIDATE", source="CRAWL",
        data_source="CRAWL", contains_test_data=False)
    broad_item = SelectionItem(
        org_id=org.id, market="US", asin="B0KITCHEN1", title="Product from another category",
        category="Kitchen & Dining", currency="USD", bucket="CANDIDATE", source="CRAWL",
        data_source="CRAWL", contains_test_data=False)
    db.add_all([suspected_item, test_item, broad_item])
    db.flush()
    _add_confirmed_datahub_match(db, org.id, suspected_item, offer_suffix="SUSPECT",
                                 offer_mapping_status="SUSPECTED")
    _add_confirmed_datahub_match(db, org.id, test_item, offer_suffix="TESTMAP",
                                 offer_is_test=True)
    _add_confirmed_datahub_match(db, org.id, broad_item, offer_suffix="KITCHEN")
    db.commit()

    safe_result = MarketScreeningService(db, org.id).supplier_match(
        [suspected_item.id, test_item.id, broad_item.id])["supplier_matches"]["by_item"]
    assert safe_result[str(suspected_item.id)]["datahub_linked_offer_count"] == 0
    assert safe_result[str(suspected_item.id)]["datahub_link_status"] == "NO_CONFIRMED_LINKED_1688_OFFER"
    assert safe_result[str(test_item.id)]["status"] == "DATABHUB_TEST_DATA_EXCLUDED"
    assert safe_result[str(test_item.id)]["datahub_test_records_excluded"] == 1
    assert safe_result[str(broad_item.id)]["datahub_linked_offer_count"] == 1
    assert safe_result[str(broad_item.id)]["offers"][0]["source_type"] == "DATAHUB_1688_CONFIRMED_IDENTITY"

    with_test_data = MarketScreeningService(db, org.id).supplier_match(
        [test_item.id], include_test_data=True)["supplier_matches"]["by_item"][str(test_item.id)]
    assert with_test_data["datahub_linked_offer_count"] == 1
    assert with_test_data["offers"][0]["contains_test_data"] is True


def test_screen_market_is_an_approval_marked_graph_action():
    assert plans.resolve_action("product_selection", {}) == "screen_market"
    assert plans.requires_approval("product_selection", "screen_market") is True
    steps = plans.plan_for("product_selection", "screen_market")
    assert len(steps) == 1
    assert steps[0]["skill"] == "selection.screen_market"
    assert get_skill(steps[0]["skill"]) is not None
    scan_params = steps[0]["params"]({
        "query": "US pet", "market": "US", "category": "Pet Supplies",
        "max_items": 4, "include_test_data": "false",
    }, [])
    assert scan_params["query"] == "US pet"
    assert scan_params["max_items"] == 4
    assert scan_params["include_test_data"] is False


def test_saved_datahub_comparison_requires_three_result_rows_not_distinct_suppliers():
    datahub_type = "DATAHUB_1688_CONFIRMED_IDENTITY"
    confirmed = {"source_type": datahub_type, "identity_mapping_status": "CONFIRMED",
                 "contains_test_data": False}
    result = summarize_saved_datahub_1688({"supplier_matches": {"by_item": {
        "101": {
            "datahub_link_status": "CONFIRMED_LINKED_OFFERS",
            "datahub_test_records_excluded": 1,
            "offers": [
                {**confirmed, "offer_id": "DH:1", "supplier_name": "Alpha Factory",
                 "unit_price": 6.25, "currency": "CNY"},
                {**confirmed, "offer_id": "DH:2", "supplier_name": " alpha   factory ",
                 "unit_price": 5.80, "currency": "CNY"},
                {**confirmed, "offer_id": "DH:3", "supplier_name": "Alpha Factory",
                 "unit_price": 7.00, "currency": "CNY"},
                {**confirmed, "offer_id": "DH:4", "supplier_name": "Alpha Factory",
                 "unit_price": 9.00, "currency": "CNY"},
                {**confirmed, "offer_id": "DH:5", "supplier_name": None,
                 "unit_price": 4.00, "currency": "CNY"},
                {"source_type": "SELECTION_OFFER", "supplier_name": "Not DataHub",
                 "unit_price": 1.00, "currency": "CNY"},
                {**confirmed, "offer_id": "DH:6", "supplier_name": "Test Factory",
                 "unit_price": 0.01, "currency": "CNY", "contains_test_data": True},
            ],
        },
        "102": {
            "datahub_test_records_excluded": 1,
            "offers": [],
        },
        "103": {
            "datahub_link_status": "CONFIRMED_LINKED_OFFERS",
            "offers": [
                {**confirmed, "offer_id": "DH:7", "supplier_name": "One Factory"},
                {**confirmed, "offer_id": "DH:8", "supplier_name": "One Factory"},
            ],
        },
    }}})

    enough = result["by_item"]["101"]
    assert enough["status"] == "READY_FOR_COMPARISON"
    assert enough["required_1688_result_count"] == 3
    assert enough["confirmed_1688_result_count"] == 5
    assert enough["sample_shortfall"] == 0
    assert enough["named_supplier_count"] == 1
    assert enough["unknown_supplier_offer_count"] == 1
    assert len(enough["suppliers"]) == 1
    assert enough["suppliers"][0]["offer_count"] == 4
    assert enough["price_ranges_by_currency"]["CNY"] == {
        "min": 4.0, "median": 6.25, "max": 9.0, "offer_count": 5}
    assert enough["live_fetch_performed"] is False
    assert enough["cost_eligible"] is False
    assert enough["offers_truncated"] is False

    excluded = result["by_item"]["102"]
    assert excluded["status"] == "TEST_DATA_ONLY_EXCLUDED"
    assert excluded["confirmed_1688_result_count"] == 0

    insufficient = result["by_item"]["103"]
    assert insufficient["status"] == "INSUFFICIENT_1688_RESULTS"
    assert insufficient["confirmed_1688_result_count"] == 2
    assert insufficient["sample_shortfall"] == 1
