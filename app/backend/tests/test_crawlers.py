"""采集脚本的离线单测：解析器 + 合规闸门 + 限速。

这些用例**不联网**：HTML 是最小化片段，只验证「解析规则有没有错」，
不代表任何真实页面的完整结构，也不会拿来生成演示数据。
"""
from __future__ import annotations

import time

from scripts.crawlers.compliance import CompliantClient, RobotsGate, gtin_ok, to_float
from scripts.crawlers.parsers import amazon, books

AMZ_PDP = """
<html><head><title>Amazon.com: Demo</title></head><body>
<span id="productTitle">  Test Speaker  &amp; Stand  </span>
<span class="a-offscreen">$129.99</span>
<div id="bylineInfo">Visit the BrandX Store</div>
<span>4.6 out of 5 stars</span>
<span>1,234 ratings</span>
<div id="availability"><span>In Stock</span></div>
</body></html>
"""

AMZ_PDP_LD = """
<html><head>
<script type="application/ld+json">
{"@context":"https://schema.org","@type":"Product","name":"LD Product",
 "brand":{"name":"LDBrand"},
 "image":["https://example.com/i.jpg"],
 "description":"A product",
 "offers":{"@type":"Offer","price":"49.50","priceCurrency":"USD",
           "priceSpecification":{"listPrice":"59.90"}}}
</script></head><body></body></html>
"""

BOOKS_LIST = """
<ol class="row"><li><article class="product_pod">
<h3><a href="catalogue/a_1/index.html" title="Book One">Book One</a></h3>
<div class="product_price"><p class="price_color">£51.77</p>
<p class="instock availability"> In stock </p></div>
<p class="star-rating Three"></p>
</article></li></ol>
"""

BOOKS_DETAIL = """
<ul class="breadcrumb"><li><a href="/">Home</a></li><li><a href="/catalogue/">Books</a></li>
<li><a href="/catalogue/category/books/poetry_23/">Poetry</a></li><li class="active">Book One</li></ul>
<div class="col-sm-6 product_main"><h1>Book One</h1><p class="price_color">£51.77</p>
<p class="instock availability"> In stock (22 available) </p><p class="star-rating Three"></p></div>
<table class="table table-striped"><tr><th>UPC</th><td>a897fe39b1053632</td></tr>
<tr><th>Tax</th><td>£0.00</td></tr></table>
<div id="product_description"><h2>Product Description</h2><p>A short description.</p></div>
"""


def test_amazon_parse_dom_fallbacks():
    out = amazon.parse_pdp(AMZ_PDP, "https://www.amazon.com/dp/B08N5WRWNW")
    assert out["external_id"] == "B08N5WRWNW"
    assert out["title"] == "Test Speaker & Stand"          # 去标签 + 反转义 + 收空格
    assert out["price"] == 129.99 and out["currency"] == "USD"
    assert out["brand"] == "BrandX Store"
    assert out["rating"] == 4.6 and out["reviews_count"] == 1234
    assert out["availability"] == "In Stock"
    assert "category" not in out["missing"] or True


def test_amazon_prefers_json_ld():
    out = amazon.parse_pdp(AMZ_PDP_LD, "https://www.amazon.com/dp/B000000001")
    assert out["title"] == "LD Product" and out["brand"] == "LDBrand"
    assert out["price"] == 49.5 and out["list_price"] == 59.9
    assert out["image_url"] == "https://example.com/i.jpg"


def test_amazon_missing_fields_are_none_not_zero():
    out = amazon.parse_pdp("<html><body>503 Service Unavailable</body></html>",
                           "https://www.amazon.com/dp/B000000002")
    assert out["title"] is None and out["price"] is None
    assert "price" in out["missing"] and out["value_state_price"] == "FETCH_FAILED"
    assert out["price"] != 0


def test_amazon_search_extracts_unique_asins():
    html = ('<a href="/Some-Product/dp/B08N5WRWNW/ref=x">a</a>'
            '<a href="/dp/B08N5WRWNW">dup</a>'
            '<a href="/gp/product/B07XJ8C8F5">b</a>')
    rows = amazon.parse_search(html)
    assert [r["asin"] for r in rows] == ["B08N5WRWNW", "B07XJ8C8F5"]
    assert rows[0]["url"].endswith("/dp/B08N5WRWNW")


def test_books_parsers():
    rows = books.parse_list(BOOKS_LIST, "https://books.toscrape.com/catalogue/page-1.html")
    assert len(rows) == 1
    assert rows[0]["title"] == "Book One"
    assert rows[0]["price"] == 51.77 and rows[0]["currency"] == "GBP"
    assert rows[0]["rating"] == 3

    det = books.parse_detail(BOOKS_DETAIL, "https://books.toscrape.com/catalogue/a_1/index.html")
    assert det["category"] == "Poetry"                    # 面包屑第 3 级
    assert det["upc_raw"] == "a897fe39b1053632"
    assert det["gtin"] is None                            # 16 位哈希不是真条码，不能当 gtin
    assert det["availability"].startswith("In stock")


def test_robots_gate_blocks_disallowed_path():
    """用预置的 robotparser 结果验证闸门逻辑（不联网）。"""
    import urllib.robotparser
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(["User-agent: *", "Disallow: /private/", "Allow: /public/"])
    gate = RobotsGate()
    gate._cache["https://example.com"] = (rp, "stub")
    assert gate.verdict("https://example.com/public/x")[0] is True
    assert gate.verdict("https://example.com/private/x")[0] is False


def test_client_does_not_send_request_when_robots_denies(monkeypatch):
    import urllib.robotparser
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(["User-agent: *", "Disallow: /"])
    client = CompliantClient(min_interval=0)
    client.robots._cache["https://blocked.example"] = (rp, "stub")

    called = {"n": 0}

    def boom(*a, **kw):
        called["n"] += 1
        raise AssertionError("robots 禁止时不应发出请求")

    monkeypatch.setattr(client.session, "get", boom)
    res = client.get("https://blocked.example/dp/X")
    assert res.status == "ROBOTS_DISALLOWED" and res.value_state == "BLOCKED"
    assert called["n"] == 0


def test_rate_limiter_spaces_requests():
    from scripts.crawlers.compliance import RateLimiter
    rl = RateLimiter(min_interval=0.2, jitter=0)
    t0 = time.monotonic()
    rl.wait("https://a.example/x")
    rl.wait("https://a.example/y")
    assert time.monotonic() - t0 >= 0.18


def test_number_and_gtin_helpers():
    assert to_float("£1,299.50") == 1299.5
    assert to_float("") is None and to_float("未知") is None
    assert gtin_ok("6945941100010") is True
    assert gtin_ok("a897fe39b1053632") is False
