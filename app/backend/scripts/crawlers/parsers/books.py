"""公开可抓的示例站点解析：books.toscrape.com（站点自述「供爬虫练习」，robots.txt 404=允许）。

它给的是**真实线上数据**（价格、评分、库存），适合用来验证
「抓取 → 回传 → 标准化 → 统一资产 → 价格历史」这条链路真的通，
而不是拿假数据糊一层。
"""
from __future__ import annotations

import re

from ..compliance import to_float

_ITEM_RE = re.compile(
    r'<h3><a href="([^"]+)"\s+title="([^"]+)"[^>]*>.*?</h3>\s*'
    r'<div class="product_price">.*?<p class="price_color">([^<]+)</p>.*?'
    r'<p class="instock availability">(.*?)</p>',
    re.S,
)
_RATING_RE = re.compile(r'<p class="star-rating ([A-Za-z]+)">')
_RATINGS = {"One": 1, "Two": 2, "Three": 3, "Four": 4, "Five": 5}
_CATEGORY_RE = re.compile(r'<ul class="breadcrumb">.*?<li>\s*<a[^>]*>([^<]+)</a>\s*</li>\s*<li>\s*<a[^>]*>([^<]+)</a>', re.S)
_DESC_RE = re.compile(r'<div id="product_description"[^>]*>\s*<h2>.*?</h2>\s*<p>(.*?)</p>', re.S)


def _text(html: str) -> str:
    """去标签 + 反转义（`&#39;` `&amp;` 这类实体要还原，否则标题会带乱码）。"""
    import html as _html
    plain = re.sub(r"<[^>]+>", " ", html or "")
    return re.sub(r"\s+", " ", _html.unescape(plain)).strip()


def parse_list(html: str, page_url: str) -> list[dict]:
    """列表页：返回每本书的 url / title / price / currency / availability / rating。"""
    rows = []
    base = page_url.rsplit("/", 1)[0] + "/"
    for m in _ITEM_RE.finditer(html):
        href, title, price_text, stock = m.group(1), m.group(2), m.group(3), m.group(4)
        rows.append({
            "url": base + href if not href.startswith("http") else href,
            "title": _text(title),
            "price": to_float(price_text),
            "currency": "GBP" if "£" in price_text else None,
            "availability": "In stock" if "In stock" in stock else _text(stock),
            "rating": _RATINGS.get((_RATING_RE.search(html[m.start():m.start() + 400]) or [None, ""])[1])
            if _RATING_RE.search(html[m.start():m.start() + 400]) else None,
        })
    return rows


def parse_detail(html: str, url: str) -> dict:
    """详情页：补齐类目、UPC（做同款匹配的强信号）、描述、库存。"""
    out: dict = {"url": url}
    # 面包屑：Home > Books > <类目> > <书名>
    m = re.search(r'<ul class="breadcrumb">(.*?)</ul>', html, re.S)
    crumbs = re.findall(r'<a[^>]*>([^<]+)</a>', m.group(1)) if m else []
    out["category"] = _text(crumbs[-1]) if len(crumbs) >= 3 else None
    title = re.search(r'<h1>\s*([^<]+?)\s*</h1>', html)
    out["title"] = _text(title.group(1)) if title else None
    price = re.search(r'<p class="price_color">([^<]+)</p>', html)
    out["price"] = to_float(price.group(1)) if price else None
    out["currency"] = "GBP" if price and "£" in price.group(1) else None
    upc = re.search(r"<th>UPC</th>\s*<td>\s*([0-9A-Za-z]+)\s*</td>", html)
    raw_upc = upc.group(1) if upc else None
    # 该站的 UPC 是内部哈希（16 位十六进制），不是真正的条码；
    # 只有 8/12/13/14 位且校验位正确时才当 gtin 用，否则只留在 raw 里，避免产生假条码。
    from ..compliance import gtin_ok
    out["gtin"] = raw_upc if raw_upc and gtin_ok(raw_upc) else None
    out["upc_raw"] = raw_upc
    tax = re.search(r"<th>Tax</th>\s*<td>\s*([^<]+)</td>", html)
    out["tax"] = _text(tax.group(1)) if tax else None
    stock = re.search(r'<p class="instock availability">(.*?)</p>', html, re.S)
    out["availability"] = _text(stock.group(1)) if stock else None
    desc = _DESC_RE.search(html)
    out["spec"] = _text(desc.group(1))[:280] if desc else None
    stars = re.search(r'<p class="star-rating ([A-Za-z]+)">', html)
    out["rating"] = _RATINGS.get(stars.group(1)) if stars else None
    return out
