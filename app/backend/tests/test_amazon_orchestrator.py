from datetime import date
from sqlalchemy import create_engine, select
from amazonCrawler.db import init_db, migrate_snapshot_schema, upsert_merged_snapshot, AmazonProductSnapshot
from amazonCrawler.http_client import FetchResult
from amazonCrawler.scheduler import run_pipeline
from amazonCrawler.parser import parse_pdp, parse_offers, parse_search


def test_merge_priority_null_and_source(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path / "x.sqlite"}')
    init_db(engine)
    key = 'B09G9FPHY6'; day = date(2025, 1, 1)
    upsert_merged_snapshot(engine, key, day, [('pdp', {'title':'PDP', 'brand':'Test', 'current_price':10, 'parse_method':'xpath'})])
    x = upsert_merged_snapshot(engine, key, day, [('search', {'title':'SEARCH', 'current_price':5, 'main_image':'https://img.test/a'})])
    assert x['data']['title'] == 'PDP' and x['data']['current_price'] == 10
    assert x['field_sources']['main_image'] == 'search'
    x = upsert_merged_snapshot(engine, key, day, [('offers', {'current_price':12, 'title':None, 'buybox_seller_name':'Seller', 'parse_method':'xpath'})])
    assert x['source'] == 'offers' and x['data']['current_price'] == 12 and x['data']['title'] == 'PDP'
    upsert_merged_snapshot(engine, key, day, [('pdp', {'current_price':9, 'brand':None})])
    with engine.connect() as c:
        rows = c.execute(select(AmazonProductSnapshot.__table__)).mappings().all()
        assert len(rows) == 1 and float(rows[0]['price']) == 12 and rows[0]['brand'] == 'Test'
        assert rows[0]['field_sources']['current_price'] == 'offers'


def test_migration_legacy_no_data_loss(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path / "legacy.sqlite"}')
    with engine.begin() as c:
        c.exec_driver_sql('CREATE TABLE amazon_product_snapshot (asin VARCHAR(10), snapshot_date DATE, url VARCHAR(1000) NOT NULL, title VARCHAR(1000), price NUMERIC, currency VARCHAR(10), brand VARCHAR(300), availability VARCHAR(500), rating NUMERIC, review_count INTEGER, image_url VARCHAR(1000), updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(asin,snapshot_date))')
        c.exec_driver_sql("INSERT INTO amazon_product_snapshot(asin,snapshot_date,url,title,price) VALUES ('B09G9FPHY6','2025-01-01','https://www.amazon.com/dp/B09G9FPHY6','Existing',15)")
    migrate_snapshot_schema(engine); migrate_snapshot_schema(engine)
    row = upsert_merged_snapshot(engine,'B09G9FPHY6',date(2025,1,1),[('search',{'title':'Lower priority','current_price':1})])
    assert row['data']['title'] == 'Existing' and row['data']['current_price'] == 15


def test_scheduler_skips_captcha_and_continues_in_order(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path / "run.sqlite"}'); init_db(engine)
    class Client:
        def __init__(self): self.calls = []
        def get(self, url, asin=None):
            self.calls.append((url,asin))
            if '/s?' in url:
                return FetchResult(True,url,200,'<div data-asin="B09G9FPHY6"><h2>One</h2></div><div data-asin="B09G9FPHY7"><h2>Two</h2></div>')
            if asin == 'B09G9FPHY6': return FetchResult(False,url,403,error='BLOCKED: CAPTCHA')
            if '/dp/' in url: return FetchResult(True,url,200,'<span id="productTitle">Second PDP</span>')
            return FetchResult(False,url,error='ROBOTS_DISALLOWED')
    c=Client(); result=run_pipeline(c,engine,'headphones',1,2,True)
    assert result['ok'] and [x[1] for x in c.calls] == [None,'B09G9FPHY6','B09G9FPHY7','B09G9FPHY7']
    assert result['results'][0]['failures'][0]['stage'] == 'pdp'
    assert result['results'][0]['source'] == 'search' and result['results'][1]['source'] == 'pdp'
    assert result['results'][1]['failures'][0]['stage'] == 'offers'


def test_pdp_and_offers_missing_null_and_schema():
    pdp = parse_pdp('<html></html>','B09G9FPHY6','https://www.amazon.com/')
    assert pdp['variations'] is None and pdp['is_fba'] is None and pdp['parent_asin'] is None
    offer = parse_offers('<html></html>','B09G9FPHY6','https://www.amazon.com/')
    assert offer == {'asin':'B09G9FPHY6','offer_list':None,'buybox_seller_name':None,'is_fba':None,'shipping_info':None,'availability_text':None,'total_offers':None,'parse_method':'xpath'}


def test_postgres_merge_priority_in_isolated_test_database():
    import os, pytest
    url = os.environ.get('TEST_AMZ_DATABASE_URL')
    if not url: pytest.skip('independent test database not configured')
    assert 'test' in url.rsplit('/',1)[-1].split('?')[0].lower()
    e = create_engine(url); init_db(e); migrate_snapshot_schema(e)
    asin, day = 'B00TEST001', date(2025, 2, 3)
    try:
        upsert_merged_snapshot(e, asin, day, [('search', {'title':'Search','current_price':1})])
        upsert_merged_snapshot(e, asin, day, [('pdp', {'title':'PDP','current_price':3})])
        upsert_merged_snapshot(e, asin, day, [('search', {'title':'Old','current_price':2})])
        with e.connect() as c:
            row = c.execute(select(AmazonProductSnapshot.__table__).where(AmazonProductSnapshot.asin == asin)).mappings().one()
            assert row['title'] == 'PDP' and float(row['price']) == 3 and row['source'] == 'pdp'
    finally:
        with e.begin() as c: c.execute(AmazonProductSnapshot.__table__.delete().where(AmazonProductSnapshot.asin == asin))
        e.dispose()
