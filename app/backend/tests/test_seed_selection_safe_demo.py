from app.infrastructure.database.session import SessionLocal
from app.models.selection import ProductResearchProfile, ProductWeeklyFact
from app.models.selection_pipeline import SelectionItem, SelectionRun
from app.models.user import Organization
from scripts.seed_selection_safe_demo import seed


def test_safe_demo_seed_is_marked_and_idempotent(client):
    db = SessionLocal()
    try:
        org = Organization(name="安全演示测试", code="SAFE_SELECTION_DEMO")
        db.add(org); db.commit(); db.refresh(org)
        first = seed(db, org.id, 1)
        assert first["profiles_created"] == 3
        assert first["items_created"] == 5
        assert db.query(ProductWeeklyFact).filter_by(org_id=org.id, data_source="MOCK").count() == 9
        assert db.query(SelectionItem).filter_by(org_id=org.id, contains_test_data=True).count() == 5
        assert db.query(SelectionItem).filter_by(org_id=org.id, bucket="CANDIDATE").count() == 2
        second = seed(db, org.id, 1)
        assert second["profiles_created"] == second["items_created"] == 0
        assert db.query(SelectionItem).filter_by(org_id=org.id).count() == 5
    finally:
        db.close()


def test_safe_demo_does_not_replace_existing_org_data(client):
    db = SessionLocal()
    try:
        org = Organization(name="已有业务数据测试", code="SAFE_SELECTION_EXISTING")
        db.add(org); db.flush()
        db.add(ProductResearchProfile(org_id=org.id, name="真实研究档案", data_source="INTERNAL"))
        db.add(SelectionRun(org_id=org.id, name="已有任务", market="US", category="ALL", criteria={}, data_source="CRAWL", contains_test_data=False))
        db.commit()
        outcome = seed(db, org.id, 1)
        assert outcome["profiles_created"] == outcome["items_created"] == 0
        assert db.query(ProductResearchProfile).filter_by(org_id=org.id, name="真实研究档案").count() == 1
        assert db.query(SelectionRun).filter_by(org_id=org.id, name="已有任务").count() == 1
    finally:
        db.close()
