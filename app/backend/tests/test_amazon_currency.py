from datetime import date
from sqlalchemy import create_engine,select
from amazonCrawler.parser import parse_pdp,parse_search,parse_offers
from amazonCrawler.db import init_db,upsert_merged_snapshot,AmazonProductSnapshot

def test_currency_full_path(tmp_path):
    body='''<script type="application/ld+json">{"@type":"Product","sku":"B09G9FPHY6","name":"Example","offers":{"price":"12.50","priceCurrency":"USD"}}</script>'''
    p=parse_pdp(body,'B09G9FPHY6','https://www.amazon.com/dp/B09G9FPHY6',True)
    s=parse_search(body,'https://www.amazon.com/s',True)[0]
    assert p['currency']==s['currency']=='USD' and p['price_raw']=='12.50'
    assert 'currency' not in parse_pdp(body,'B09G9FPHY6','https://www.amazon.com/dp/B09G9FPHY6')
    e=create_engine(f'sqlite:///{tmp_path}/a.sqlite');init_db(e)
    day=date(2025,1,1)
    upsert_merged_snapshot(e,p['asin'],day,[('search',s),('pdp',p)])
    with e.connect() as c:
        r=c.execute(select(AmazonProductSnapshot)).mappings().one(); assert r['currency']=='USD'
    x=upsert_merged_snapshot(e,p['asin'],day,[('offers',{'current_price':20})])
    assert 'currency' not in x['data'] and 'price_raw' not in x['data'] and 'currency_source' not in x['data']
    with e.connect() as c: assert c.execute(select(AmazonProductSnapshot.currency)).scalar_one() is None
    x=upsert_merged_snapshot(e,p['asin'],day,[('search',s)])
    assert 'currency' not in x['data']

def test_ambiguous_and_explicit_dom_currency():
    def page(price): return f'<div data-asin="B09G9FPHY6"><h2>Example</h2><span class="a-price"><span class="a-offscreen">{price}</span></span></div>'
    us = parse_search(page('$12.00'),'https://www.amazon.com/s',True)[0]
    assert us['currency'] == 'USD' and us['currency_source'] == 'us_marketplace_dollar_rule'
    assert parse_search(page('$12.00'),'https://www.amazon.ca/s',True)[0]['currency'] is None
    cad = parse_search(page('CA$12.00'),'https://www.amazon.com/s',True)[0]
    assert cad['currency'] == 'CAD' and cad['currency_source'] == 'page_explicit'
    assert parse_search(page('NZ$12.00'),'https://www.amazon.com/s',True)[0]['currency'] is None
    row=parse_search(page('USD 12.00'),'https://www.amazon.com/s',True)[0]
    assert row['currency']=='USD' and row['price_raw']=='USD 12.00'
    pdp='<span id="productTitle">Test</span><div id="corePrice_feature_div"><span class="a-price"><span class="a-offscreen">CAD 15.00</span></span></div>'
    assert parse_pdp(pdp,'B09G9FPHY6','https://www.amazon.com/dp/B09G9FPHY6',True)['currency']=='CAD'
