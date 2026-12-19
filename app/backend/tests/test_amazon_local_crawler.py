"""离线解析与拦截测试；数据库测试只允许隔离测试库。"""
import os
import pytest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from amazonCrawler.http_client import HttpClient
from amazonCrawler.parser import parse_pdp, parse_search, parse_offers
from amazonCrawler.db import init_db, upsert_snapshot, AmazonProductSnapshot
from sqlalchemy import create_engine, select, delete


class FakeSession:
    def __init__(self, *responses):
        self.responses = list(responses); self.calls = []
    def get(self, url, **kw):
        self.calls.append(url)
        return self.responses.pop(0)


def response(status, text):
    return SimpleNamespace(status_code=status, text=text)


def client_for(*r):
    client = HttpClient(session=FakeSession(*r))
    client._request = lambda url: client.session.get(url)
    return client


def test_robots_disallow_never_fetches_target():
    c = client_for(response(200, 'User-agent: *\nDisallow: /s\n'))
    r = c.get('https://www.amazon.com/s?k=test')
    assert not r.ok and 'ROBOTS_DISALLOWED' in r.error
    assert len(c.session.calls) == 1


def test_captcha_or_block_stops_without_retry():
    for status, body in [(403,''), (503,''), (200, 'Robot Check')]:
        c = client_for(response(200, 'User-agent: *\nAllow: /\n'), response(status, body))
        r = c.get('https://www.amazon.com/dp/B09G9FPHY6', 'B09G9FPHY6')
        assert not r.ok and 'BLOCKED' in r.error
        assert len(c.session.calls) == 2


def test_robots_failure_and_external_url_fail_closed():
    c = client_for(response(503, 'unavailable'))
    assert not c.get('https://www.amazon.com/dp/B09G9FPHY6').ok
    assert len(c.session.calls) == 1
    assert not c.get('https://evil.example/a').ok


def test_pdp_prefers_json_ld_and_uses_xpath_for_missing_fields():
    body = '''<html><script type="application/ld+json">{"@type":"Product","name":"LD &amp; title", "brand":{"name":"Brand"},"offers":{"price":"12.50", "seller":{"name":"Seller"}},"image":[{"url":"https://m.media-amazon.com/example.jpg"}]}</script><span id="productTitle">DOM title</span><span id="acrCustomerReviewText">1,245 ratings</span></html>'''
    d = parse_pdp(body, 'B09G9FPHY6', 'https://www.amazon.com/dp/B09G9FPHY6')
    assert set(d) == {'asin','parent_asin','title','brand','bullet_points','description','main_image','images','current_price','original_price','discount_rate','rating','review_count','bsr_rank','bsr_category','is_in_stock','availability_text','is_fba','buybox_seller_name','category_path','specifications','variations','parse_method'}
    assert d['title'] == 'LD & title' and d['current_price'] == 12.5
    assert d['buybox_seller_name'] == 'Seller' and d['parse_method'] == 'jsonld'
    assert d['review_count'] == 1245 and d['main_image'] == 'https://m.media-amazon.com/example.jpg'
    import json
    json.dumps(d, allow_nan=False)


def test_pdp_xpath_dynamic_image_and_missing_fields():
    body = '''<span id="productTitle">One &amp; Two</span><a id="bylineInfo">Visit the Apple Store</a>
      <img id="landingImage" data-a-dynamic-image='{"https://images.example/small.jpg":[20,20],"https://images.example/large.jpg":[900,900]}' src="data:image/gif;base64,AA">
      <span id="acrPopover" title="4.5 out of 5 stars"></span><a id="sellerProfileTriggerId">Example Seller</a>'''
    d = parse_pdp(body, 'B09G9FPHY6', 'https://www.amazon.com/dp/B09G9FPHY6')
    assert d['title'] == 'One & Two' and d['brand'] == 'Apple'
    assert d['current_price'] is None and d['review_count'] is None
    assert d['rating'] == 4.5 and d['buybox_seller_name'] == 'Example Seller'
    assert d['main_image'] == 'https://images.example/large.jpg' and d['parse_method'] == 'xpath'
    missing = parse_pdp('<html><script type="application/ld+json">invalid</script></html>', 'B09G9FPHY6', 'https://www.amazon.com/')
    assert missing['title'] is None and missing['main_image'] is None and missing['parse_method'] == 'xpath'


def test_pdp_image_fallback_and_reject_data_url():
    d = parse_pdp('<img id="landingImage" data-old-hires="https://images.example/high.jpg" src="https://images.example/low.jpg">', 'B09G9FPHY6', 'https://www.amazon.com/')
    assert d['main_image'] == 'https://images.example/high.jpg'
    assert parse_pdp('<img id="landingImage" src="data:image/gif;base64,AA">', 'B09G9FPHY6', 'https://www.amazon.com/')['main_image'] is None


def test_search_and_offers():
    search = '<div data-asin="B09G9FPHY6"><h2><a href="/dp/B09G9FPHY6">Widget</a></h2><span class="a-price"><span class="a-offscreen">$9.99</span></span></div>'
    assert parse_search(search, 'https://www.amazon.com/s')[0]['current_price'] == 9.99
    offers = '<script type="application/ld+json">{"@type":"Offer","price":"10.25","priceCurrency":"USD","seller":{"name":"Example"}}</script>'
    assert parse_offers(offers, 'B09G9FPHY6', 'https://www.amazon.com/')['offer_list'][0]['seller_name'] == 'Example'


def test_postgres_same_day_upsert():
    url = os.environ.get('TEST_AMZ_DATABASE_URL')
    if not url: pytest.skip('未设置独立 TEST_AMZ_DATABASE_URL')
    assert 'test' in url.rsplit('/', 1)[-1].split('?')[0].lower()
    e = create_engine(url)
    init_db(e)
    data = {'asin':'B09G9FPHY6','snapshot_date':date(2025,1,1),'url':'https://www.amazon.com/dp/B09G9FPHY6','title':'first','price':Decimal('9.99')}
    try:
        upsert_snapshot(e, data)
        upsert_snapshot(e, {**data, 'title':'second', 'price':Decimal('12.34')})
        with e.begin() as c:
            rows = c.execute(select(AmazonProductSnapshot.__table__).where(AmazonProductSnapshot.asin == data['asin'], AmazonProductSnapshot.snapshot_date == data['snapshot_date'])).mappings().all()
            assert len(rows) == 1 and rows[0]['title'] == 'second' and rows[0]['price'] == Decimal('12.34')
            c.execute(delete(AmazonProductSnapshot).where(AmazonProductSnapshot.asin == data['asin'], AmazonProductSnapshot.snapshot_date == data['snapshot_date']))
    finally:
        e.dispose()


def test_search_image_title_price_currency_and_duplicate_fragment():
    body = '''<div data-asin="B09DT48V16" data-avar="deal">
      <img src="https://m.media-amazon.com/a.jpg" alt="Headphones name">
      <span class="a-truncate-full">Headphones full name</span>
      <span class="a-price"><span class="a-offscreen">$24.68</span></span>
    </div><div data-asin="B09DT48V16">Add to cart</div>
    <div data-asin="B09LD2D1TV"><img src="data:image/gif;base64,AA" alt="Second">
      <span class="a-price"><span class="a-offscreen">USD 12.50</span></span></div>
    <div data-asin="B09LD44NW6"><span class="a-price"><span class="a-offscreen">$3.00</span></span></div>'''
    rows = parse_search(body, 'https://www.amazon.com/s?k=test')
    assert len(rows) == 2
    assert rows[0]['title'] == 'Headphones full name' and rows[0]['main_image'] == 'https://m.media-amazon.com/a.jpg'
    assert rows[0]['current_price'] == 24.68 and set(rows[0]) == {'asin','title','main_image','current_price','rating','review_count','parse_method'}
    assert rows[1]['current_price'] == 12.5 and rows[1]['main_image'] is None


def test_search_jsonld_price_currency_and_xpath_fill_image():
    body = '''<script type="application/ld+json">{"@type":"Product", "sku":"B09DT48V16", "name":"Test product", "offers":{"price":"9.25", "priceCurrency":"USD"}}</script>
    <div data-asin="B09DT48V16"><img alt="test" src="https://m.media-amazon.com/test.jpg"></div>'''
    row = parse_search(body, 'https://www.amazon.com/s')[0]
    assert row['title'] == 'Test product' and row['current_price'] == 9.25
    assert row['main_image'] == 'https://m.media-amazon.com/test.jpg'


def test_search_ratings_review_count_are_observed():
    body = '''<div data-asin="B09G9FPHY6"><h2>Product</h2>
      <a aria-label="4.3 out of 5 stars, rating details"></a>
      <a aria-label="1,234 ratings">(1,234)</a></div>'''
    row = parse_search(body, 'https://www.amazon.com/s')[0]
    assert row['rating'] == 4.3 and row['review_count'] == 1234
    assert row['parse_method'] == 'xpath'
