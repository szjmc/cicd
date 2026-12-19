from amazonCrawler.parser import parse_pdp

URL='https://www.amazon.com/dp/B09G9FPHY6'
def parse(html):
    return parse_pdp(html, 'B09G9FPHY6', URL, include_price_metadata=True)

def test_explicit_buybox_metrics_are_observed():
    html='''<span id="productTitle">Product</span><div id="social-proofing-faceout"><span>1K+ bought in past month</span></div>
    <table id="productDetails_detailBullets_sections1"><tr><th>Date First Available</th><td>January 2, 2020</td></tr></table>
    <div id="tabular-buybox"><div tabular-attribute-name="Ships from"><span class="tabular-buybox-text">Amazon.com</span></div><div tabular-attribute-name="Sold by"><span>Example Store</span></div></div>'''
    data=parse(html)
    assert data['purchase_badge_last_month']=='1K+ bought in past month'
    assert data['date_first_available']=='January 2, 2020'
    assert data['is_fba'] is True and data['fulfillment_text']=='Amazon.com'
    assert data['total_sales'] is None

def test_seller_fulfillment_and_date_bullet():
    data=parse('''<span id="productTitle">Product</span><div id="merchant-info">Ships from seller</div>
       <div id="detailBullets_feature_div"><li><span><span>Date First Available ‏ : </span><span>March 1, 2022</span></span></li></div>''')
    assert data['is_fba'] is False and data['date_first_available']=='March 1, 2022'
    assert data['purchase_badge_last_month'] is None

def test_no_assumptions_sold_by_amazon_or_unknown_shipper():
    for s in ['Sold by Amazon.com', 'Ships from Acme', 'Prime eligible']:
        d=parse(f'<div id="merchant-info">{s}</div>')
        assert d['is_fba'] is None and d['total_sales'] is None


def test_brand_from_observed_product_overview():
    data=parse('<table id="productOverview_feature_div"><tr><th>Brand</th><td>JBL</td></tr></table>')
    assert data['brand'] == 'JBL'

def test_new_product_layout_rank_shipping_parent_and_specs():
    body='''<span id="productTitle">Headset</span>
      <div id="productDetails_expanderTables_depthLeftSections"><table>
      <tr><th>Model Number</th><td>M100</td></tr>
      <tr><th>Best Sellers Rank</th><td><span>#5,013 in Cell Phones &amp; Accessories (See Top 100)</span></td></tr></table></div>
      <div id="staticOfferDisplayFeatures_desktop"><div data-csa-c-slot-id="odf-desktop-fulfiller-info-popover-description"><div class="odf-popover-overflow-wrap">Amazon</div></div></div>
      <script>var x = {"shouldUseDPXTwisterData":1,"currentAsin":"B09G9FPHY6","parentAsin":"B0HM6SVG3W"};</script>'''
    data=parse(body)
    assert (data['bsr_rank'],data['bsr_category']) == (5013,'Cell Phones & Accessories')
    assert data['is_fba'] is True and data['fulfillment_text']=='Amazon'
    assert data['parent_asin']=='B0HM6SVG3W' and data['specifications']['Model Number']=='M100'
    assert data['date_first_available'] is None and data['purchase_badge_last_month'] is None

def test_ambiguous_shipping_and_wrong_asin_not_inferred():
    body='''<div id="staticOfferDisplayFeatures_desktop"><div data-csa-c-slot-id="odf-desktop-fulfiller-info-popover-description"><div class="odf-popover-overflow-wrap">Amazon</div></div></div>
    <div id="offerDisplayFeatures_desktop"><div data-csa-c-slot-id="odf-desktop-fulfiller-info-popover-description"><div class="odf-popover-overflow-wrap">Other</div></div></div>
    <script>var x = {"shouldUseDPXTwisterData":1,"currentAsin":"B00OTHER12","parentAsin":"B0HM6SVG3W"};</script>'''
    d=parse(body); assert d['is_fba'] is None and d['parent_asin'] is None
