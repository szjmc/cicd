# 警告：本爬虫仅用于本地技术调研学习
# 亚马逊robots.txt和用户协议禁止未经许可批量采集，禁止商用、线上对外服务
# 高频请求会触发风控、IP封禁
"""JSON-LD 优先，lxml XPath 兜底；字段缺失返回 None。"""
from __future__ import annotations
import json
import re
import html as html_std
from datetime import date
from decimal import Decimal, InvalidOperation
from urllib.parse import urljoin, urlsplit
from lxml import html as lh


def _clean(value):
    if value is None:
        return None
    value = " ".join(str(value).split())
    return value or None


def _price(value):
    if value is None:
        return None
    m = re.search(r'\d+(?:\.\d+)?', str(value).replace(',', ''))
    try:
        return Decimal(m.group()) if m else None
    except InvalidOperation:
        return None


def _tree(body):
    return lh.fromstring(body or '<html></html>')


def _text(tree, paths):
    for path in paths:
        for v in tree.xpath(path):
            s = _clean(' '.join(v.xpath('.//text()[not(ancestor::script) and not(ancestor::style)]')) if hasattr(v, 'xpath') else v)
            if s:
                return s
    return None


def _nodes(tree):
    def walk(v):
        if isinstance(v, dict):
            yield v
            for x in v.values(): yield from walk(x)
        elif isinstance(v, list):
            for x in v: yield from walk(x)
    for raw in tree.xpath('//script[contains(translate(@type, "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"), "ld+json")]/text()'):
        try:
            yield from walk(json.loads(raw))
        except (ValueError, TypeError):
            continue


def _is_type(node, name):
    t = node.get('@type', [])
    return name in (t if isinstance(t, list) else [t])


def _integer(value):
    if value is None:
        return None
    match = re.search(r"[0-9][0-9,]*", str(value))
    return int(match.group().replace(",", "")) if match else None


def _image_url(value, base_url):
    """Accept actual HTTP(S) image URLs only, not data URLs or placeholders."""
    if isinstance(value, list):
        for item in value:
            result = _image_url(item, base_url)
            if result: return result
        return None
    if isinstance(value, dict):
        return _image_url(value.get('url') or value.get('contentUrl'), base_url)
    if not isinstance(value, str): return None
    value = urljoin(base_url, html_std.unescape(value.strip()))
    parts = urlsplit(value)
    if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password:
        return None
    if 'transparent-pixel' in value.lower() or 'grey-pixel' in value.lower(): return None
    return value


def _dom_image(tree, base_url):
    for path in ('//*[@id="landingImage"]/@data-old-hires',
                 '//*[@id="imgBlkFront"]/@data-old-hires'):
        value = _image_url(_text(tree, [path]), base_url)
        if value: return value
    for raw in tree.xpath('//*[@id="landingImage"]/@data-a-dynamic-image | //*[@id="imgBlkFront"]/@data-a-dynamic-image'):
        try:
            candidates = json.loads(raw)
            if isinstance(candidates, dict):
                ordered = sorted(candidates.items(), key=lambda item: (item[1][0] * item[1][1]) if isinstance(item[1], list) and len(item[1]) >= 2 and all(isinstance(n, (int, float)) for n in item[1][:2]) else 0, reverse=True)
                for image, _ in ordered:
                    value = _image_url(image, base_url)
                    if value: return value
        except (ValueError, TypeError):
            pass
    for path in ('//*[@id="landingImage"]/@src', '//*[@id="imgBlkFront"]/@src',
                 '//meta[@property="og:image"]/@content'):
        value = _image_url(_text(tree, [path]), base_url)
        if value: return value
    return None


def _parse_pdp_legacy(body: str, asin: str, url: str) -> dict:
    """Strict JSON-compatible PDP shape; per-field DOM fallback is permitted.

    jsonld means a usable Product JSON-LD node was selected, even when missing
    fields were supplemented from XPath. Otherwise the method is xpath.
    """
    tree = _tree(body)
    products = [n for n in _nodes(tree) if _is_type(n, 'Product') or _is_type(n, 'ProductGroup')]
    ld = next((n for n in products if any(n.get(k) for k in ('name', 'brand', 'offers', 'aggregateRating', 'image'))), {})
    offer = ld.get('offers') or {}
    if isinstance(offer, list): offer = next((x for x in offer if isinstance(x, dict)), {})
    if not isinstance(offer, dict): offer = {}
    brand = ld.get('brand')
    if isinstance(brand, dict): brand = brand.get('name')
    aggregate = ld.get('aggregateRating') if isinstance(ld.get('aggregateRating'), dict) else {}
    seller = offer.get('seller')
    if isinstance(seller, dict): seller = seller.get('name')
    # AggregateOffer.lowPrice is a range bound, not necessarily the current Buy Box price.
    price_raw = _clean(offer.get('price'))
    price = _price(price_raw)
    currency = _currency(offer.get('priceCurrency')) if price is not None else None
    if price is None:
        price_raw = _text(tree, ['//*[@id="corePriceDisplay_desktop_feature_div"]//*[contains(@class,"priceToPay")]//*[contains(@class,"a-offscreen")]',
                                     '//*[@id="corePrice_feature_div"]//*[contains(@class,"priceToPay")]//*[contains(@class,"a-offscreen")]',
                                     '//*[@id="corePriceDisplay_desktop_feature_div"]//*[contains(@class,"a-price") and not(contains(@class,"a-text-price"))]//*[contains(@class,"a-offscreen")]',
                                     '//*[@id="corePrice_feature_div"]//*[contains(@class,"a-price") and not(contains(@class,"a-text-price"))]//*[contains(@class,"a-offscreen")]',
                                     '//*[@id="priceblock_ourprice"]', '//*[@id="priceblock_dealprice"]'])
        price = _price(price_raw)
        currency = _currency(price_raw) if price is not None else None
    brand = _clean(brand) or _text(tree, ['//*[@id="bylineInfo"]'])
    if brand:
        brand = re.sub(r'^(?:Visit the\s+|Brand:\s*)', '', brand, flags=re.I)
        brand = re.sub(r'\s+Store$', '', brand, flags=re.I).strip() or None
    rating = _price(aggregate.get('ratingValue'))
    if rating is None:
        rating = _price(_text(tree, ['//*[@id="acrPopover"]/@title', '//*[@id="acrPopover"]//*[contains(@class,"a-icon-alt")]']))
    count = _integer(aggregate.get('reviewCount'))
    if count is None: count = _integer(_text(tree, ['//*[@id="acrCustomerReviewText"]']))
    name = _clean(ld.get('name')) or _text(tree, ['//*[@id="productTitle"]', '//meta[@property="og:title"]/@content'])
    image = _image_url(ld.get('image'), url) or _dom_image(tree, url)
    seller = _clean(seller) or _text(tree, ['//*[@id="sellerProfileTriggerId"]', '//*[@id="tabular-buybox"]//*[@tabular-attribute-name="Sold by"]//*[contains(@class,"tabular-buybox-text")]'])
    return {'asin': asin, 'title': html_std.unescape(name) if name else None,
            'brand': html_std.unescape(brand) if brand else None,
            'current_price': float(price) if price is not None else None,
            'currency': currency, 'price_raw': price_raw if price is not None else None,
            'buybox_seller_name': html_std.unescape(seller) if seller else None,
            'rating': float(rating) if rating is not None else None,
            'review_count': count, 'snapshot_date': date.today().isoformat(),
            'parse_method': 'jsonld' if ld else 'xpath', 'image_url': image}


def _currency(value):
    if not value: return None
    text = str(value)
    match = re.search(r'\b(USD|CAD|AUD|SGD|GBP|EUR|JPY|CNY)\b', text, re.I)
    if match: return match.group(1).upper()
    # Qualified symbols explicitly identify a currency; plain $ is ambiguous.
    symbols = {'US$': 'USD', 'CA$': 'CAD', 'C$': 'CAD', 'AU$': 'AUD', 'A$': 'AUD', 'S$': 'SGD'}
    for symbol, code in symbols.items():
        if re.search(r'(?<![A-Za-z])' + re.escape(symbol), text, re.I): return code
    return None



def _price_metadata(raw, explicit_currency, url):
    """User-directed US marketplace convention; preserve whether currency was inferred."""
    explicit = _currency(explicit_currency) or _currency(raw)
    if explicit:
        return {'currency': explicit, 'currency_source': 'page_explicit', 'price_raw': raw}
    host = (urlsplit(url).hostname or '').lower()
    if host in ('amazon.com', 'www.amazon.com') and raw and re.search(r'(?<![A-Za-z$])\$\s*\d', str(raw)):
        return {'currency': 'USD', 'currency_source': 'us_marketplace_dollar_rule', 'price_raw': raw}
    return {'currency': None, 'currency_source': None, 'price_raw': raw}


def _parse_search_legacy(body: str, url: str) -> list[dict]:
    tree = _tree(body)
    results = {}

    def merge(asin, item):
        if not asin or not (item.get('title') or item.get('image_url')): return
        if asin not in results:
            results[asin] = {'asin': asin, 'title': None, 'price': None, 'currency': None,
                             'price_raw': None, 'image_url': None, 'url': None, 'brand': None,
                             'seller': None, 'rating': None, 'review_count': None,
                             'snapshot_date': date.today().isoformat(), 'source': 'search',
                             'parse_method': None}
        if results[asin].get('price') is not None and item.get('price') != results[asin]['price']:
            item = {**item, 'currency': None, 'price_raw': None}
        for key, value in item.items():
            if value is not None and results[asin].get(key) is None:
                results[asin][key] = value

    for n in _nodes(tree):
        if not (_is_type(n, 'Product') or _is_type(n, 'ProductGroup')): continue
        u = n.get('url') if isinstance(n.get('url'), str) else ''
        candidate = str(n.get('sku') or '').upper()
        m = re.search(r'/(?:dp|gp/product)/([A-Z0-9]{10})', u, re.I)
        asin = candidate if re.fullmatch(r'[A-Z0-9]{10}', candidate) else (m.group(1).upper() if m else '')
        offer = n.get('offers') or {}
        if isinstance(offer, list): offer = next((x for x in offer if isinstance(x, dict)), {})
        if not isinstance(offer, dict): offer = {}
        value = offer.get('price')
        brand = n.get('brand')
        if isinstance(brand, dict): brand = brand.get('name')
        seller = offer.get('seller')
        if isinstance(seller, dict): seller = seller.get('name')
        aggregate = n.get('aggregateRating') if isinstance(n.get('aggregateRating'), dict) else {}
        merge(asin, {'title': _clean(n.get('name')), 'price': _price(value),
                     'price_raw': _clean(value), 'currency': _currency(offer.get('priceCurrency')),
                     'brand': _clean(brand), 'seller': _clean(seller),
                     'rating': _price(aggregate.get('ratingValue')),
                     'review_count': _integer(aggregate.get('reviewCount')),
                     'parse_method': 'jsonld',
                     'image_url': _image_url(n.get('image'), url), 'url': urljoin(url, u) if u else None})

    for node in tree.xpath('//*[@data-asin and string-length(@data-asin)=10]'):
        asin = node.get('data-asin', '').upper()
        if not re.fullmatch(r'[A-Z0-9]{10}', asin): continue
        title = _text(node, ['.//h2', './/*[contains(@class,"a-truncate-full")]',
                             './/img[contains(@class,"s-image")]/@alt', './/img[@alt]/@alt'])
        image = _image_url(_text(node, ['.//img[contains(@class,"s-image")]/@src',
                                        './/img[contains(@class,"s-image")]/@data-src',
                                        './/img[@alt]/@src', './/img[@alt]/@data-src']), url)
        raw = _text(node, ['.//*[contains(@class,"a-price") and not(contains(@class,"a-text-price"))]//*[contains(@class,"a-offscreen")]',
                           './/*[contains(@class,"a-offscreen")]'])
        href = _text(node, ['.//h2//a/@href', './/a[contains(@href,"/dp/")]/@href'])
        # Do not follow advertising/tracking links; provide only an observed direct product link.
        direct = urljoin(url, href) if href else None
        if direct and urlsplit(direct).hostname not in ('www.amazon.com', 'amazon.com'): direct = None
        rating_raw = _text(node, ['.//a[contains(@aria-label,"out of 5 stars")]/@aria-label',
                                  './/i[contains(@class,"a-icon-star")]//*[contains(@class,"a-icon-alt")]'])
        reviews = _text(node, ['.//a[contains(@aria-label," ratings")]/@aria-label',
                               './/a[contains(@aria-label," reviews")]/@aria-label'])
        merge(asin, {'title': title, 'price': _price(raw), 'price_raw': raw,
                     'currency': _currency(raw), 'image_url': image, 'url': direct,
                     'rating': _price(rating_raw), 'review_count': _integer(reviews),
                     'parse_method': 'xpath'})
    return list(results.values())


def _parse_offers_legacy(body: str, asin: str, url: str) -> list[dict]:
    tree = _tree(body); out = []
    for n in _nodes(tree):
        if _is_type(n, 'Offer') and (n.get('price') is not None or n.get('seller')):
            seller = n.get('seller'); seller = seller.get('name') if isinstance(seller, dict) else seller
            out.append({'asin': asin, 'seller': _clean(seller), 'price': _price(n.get('price')),
                        'currency': _clean(n.get('priceCurrency')), 'price_raw': _clean(n.get('price')), 'availability': _clean(n.get('availability')), 'url': _clean(n.get('url')) or url})
    if out: return out
    for n in tree.xpath('//*[@id="aod-offer"] | //div[contains(concat(" ",normalize-space(@class)," ")," olpOffer ")]'):
        out.append({'asin': asin, 'seller': _text(n, ['.//*[@id="aod-offer-soldBy"]', './/*[contains(@class,"olpSellerName")]']),
                    'price': _price(_text(n, ['.//*[contains(@class,"a-offscreen")]'])), 'currency': _currency(_text(n, ['.//*[contains(@class,"a-offscreen")]'])),
                    'price_raw': _text(n, ['.//*[contains(@class,"a-offscreen")]']),
                    'availability': _text(n, ['.//*[contains(@class,"availability")]']), 'url': url})
    return out


def parse_search(body: str, url: str, include_price_metadata: bool = False) -> list[dict]:
    """搜索结果严格仅暴露种子字段；不输出币种、原始价格或快照日期。"""
    return [{'asin': x['asin'], 'title': x['title'], 'main_image': x['image_url'],
             'current_price': float(x['price']) if x['price'] is not None else None,
             'rating': float(x['rating']) if x['rating'] is not None else None,
             'review_count': x['review_count'], 'parse_method': x['parse_method'] or 'xpath',
             **(_price_metadata(x['price_raw'], x['currency'], url) if include_price_metadata else {})}
            for x in _parse_search_legacy(body, url)]


def _bool_stock(value):
    if not value: return None
    s = value.lower().replace('https://schema.org/', '').strip()
    if s in ('instock', 'in stock', 'available') or s.startswith('in stock.'): return True
    if s in ('outofstock', 'out of stock', 'currently unavailable', 'unavailable', 'sold out'): return False
    return None


def _fba(text):
    if not text: return None
    if re.search(r'fulfilled by\s*:?\s*amazon(?:\.com)?\b', text, re.I): return True
    return None


def _fulfillment_info(tree):
    """Only use explicit shipping/fulfilment evidence for the current Buy Box."""
    ships = _text(tree, [
        '//*[@id="tabular-buybox"]//*[@tabular-attribute-name="Ships from"]//*[contains(@class,"tabular-buybox-text")]',
        '//*[@id="tabular-buybox"]//*[@tabular-attribute-name="Ships from"]',
        '//*[@id="merchant-info"]',
    ])
    if not ships:
        # New offer-display layout: take explicit Buy Box fulfiller popover values only.
        values = [_clean(' '.join(n.xpath('.//text()'))) for n in tree.xpath(
            '//*[@id="staticOfferDisplayFeatures_desktop" or @id="offerDisplayFeatures_desktop"]'
            '//*[@data-csa-c-slot-id="odf-desktop-fulfiller-info-popover-description"]'
            '//*[contains(@class,"odf-popover-overflow-wrap")]')]
        values = list(dict.fromkeys(x for x in values if x))
        # Different offer renderings must agree; otherwise evidence is ambiguous.
        if len(values) == 1: ships = values[0]
    if not ships: return None, None
    if re.search(r'(?:ships? from|fulfilled by)\s*:?\s*amazon(?:\.com)?\b', ships, re.I) or re.fullmatch(r'amazon(?:\.com)?', ships, re.I):
        return True, ships
    if re.search(r'(?:ships? from|fulfilled by)\s*:?\s*(?:the\s+)?(?:seller|merchant)\b', ships, re.I):
        return False, ships
    return None, ships


def _observed_pdp_metrics(tree, specs):
    # This badge is an approximate purchase signal, never exact monthly sales.
    badge = _text(tree, ['//*[@id="social-proofing-faceout-title-tk_bought"]',
                         '//*[@id="social-proofing-faceout"]',
                         '//*[contains(@class,"social-proofing") and contains(translate(.,"ABCDEFGHIJKLMNOPQRSTUVWXYZ","abcdefghijklmnopqrstuvwxyz"),"bought")]'])
    if not badge or not re.search(r'\bbought\b.*\b(?:past|last)\s+month\b', badge, re.I): badge = None
    date_text = next((v for k,v in specs.items() if re.sub(r'[^a-z]', '', k.lower()) == 'datefirstavailable'), None)
    if not date_text:
        for li in tree.xpath('//*[@id="detailBullets_feature_div"]//li | //*[@id="detailBulletsWrapper_feature_div"]//li'):
            parts = [_clean(' '.join(x.xpath('.//text()'))) for x in li.xpath('./span/span')]
            parts = [x for x in parts if x]
            if len(parts) >= 2 and re.sub(r'[^a-z]', '', parts[0].lower()) == 'datefirstavailable':
                date_text = parts[1]; break
    return {'purchase_badge_last_month': badge, 'date_first_available': date_text,
            'monthly_purchase_signal': parse_monthly_purchase_signal(badge),
            'total_sales': None}


# 页面上的「近月购买提示」文案，例如 “1K+ bought in past month” / “Over 100 bought in past month”。
_MONTHLY_PURCHASE_RE = re.compile(
    r'(?:over\s+)?([0-9][0-9,._]*)\s*([kK])?\s*\+?\s*bought\s+in\s+(?:the\s+)?(?:past|last)\s+month', re.I)


def parse_monthly_purchase_signal(text):
    """把页面的“近月购买提示”解析成结构化的月度观测点。

    这是 Amazon 页面给出的近似提示（下限信号），**不是精确销量**，也不等于卖家后台订单数；
    这里只保留可证据化的下限数值、原始文案与口径，缺失时返回 None，绝不猜测。
    """
    if not text or not isinstance(text, str):
        return None
    match = _MONTHLY_PURCHASE_RE.search(text)
    if not match:
        return None
    raw = match.group(1).replace(',', '').replace('_', '')
    try:
        value = float(raw)
    except ValueError:
        return None
    if (match.group(2) or '').lower() == 'k':
        value *= 1000
    return {'label': ' '.join(text.split()), 'lower_bound': int(round(value)),
            'window': 'past_month', 'exact': False, 'metric': 'page_purchase_badge'}


def _texts(tree, path):
    values = [_clean(' '.join(x.xpath('.//text()[not(ancestor::script) and not(ancestor::style)]'))) for x in tree.xpath(path)]
    return list(dict.fromkeys(x for x in values if x)) or None


def parse_pdp(body: str, asin: str, url: str, include_price_metadata: bool = False) -> dict:
    legacy = _parse_pdp_legacy(body, asin, url)
    tree = _tree(body)
    ld = next((n for n in _nodes(tree) if (_is_type(n, 'Product') or _is_type(n, 'ProductGroup'))
               and any(n.get(k) for k in ('name', 'brand', 'offers', 'aggregateRating', 'image'))), {})
    offer = ld.get('offers') or {}
    if isinstance(offer, list): offer = next((x for x in offer if isinstance(x, dict)), {})
    if not isinstance(offer, dict): offer = {}
    avail = _clean(offer.get('availability')) or _text(tree, ['//*[@id="availability"]'])
    details = _texts(tree, '//*[@id="feature-bullets"]//li')
    description = _clean(ld.get('description')) or _text(tree, ['//*[@id="productDescription"]'])
    images = []
    source_images = ld.get('image')
    if source_images is not None:
        for v in source_images if isinstance(source_images, list) else [source_images]:
            x = _image_url(v, url)
            if x and x not in images: images.append(x)
    for node in tree.xpath('//*[@id="altImages"]//img/@src | //*[@id="landingImage"]/@data-old-hires | //*[@id="landingImage"]/@src'):
        x = _image_url(node, url)
        if x and x not in images: images.append(x)
    if legacy['image_url'] and legacy['image_url'] not in images: images.insert(0, legacy['image_url'])
    original = _price(_text(tree, ['//*[@id="corePriceDisplay_desktop_feature_div"]//*[contains(@class,"a-text-price")]//*[contains(@class,"a-offscreen")]',
                                   '//*[@id="priceblock_listprice"]']))
    current = legacy['current_price']
    discount = round((float(original) - current) / float(original), 4) if original and current is not None and 0 <= current <= float(original) else None
    specs = {}
    for row in tree.xpath('//*[@id="productDetails_techSpec_section_1"]//tr | //*[@id="productDetails_detailBullets_sections1"]//tr | //*[@id="productOverview_feature_div"]//tr | //*[@id="productDetails_expanderTables_depthLeftSections"]//tr | //*[@id="productDetails_expanderTables_depthRightSections"]//tr'):
        k = _text(row, ['./th', './td[1]']); v = _text(row, ['./td[last()]'])
        if k and v and k != v: specs[k.rstrip(' :')] = v
    category = _texts(tree, '//*[@id="wayfinding-breadcrumbs_feature_div"]//li//a')
    bsr_text = _text(tree, ['//*[@id="SalesRank"]', '//*[@id="detailBulletsWrapper_feature_div"]//li[contains(.,"Best Sellers Rank")]',
                           '//*[@id="productDetails_detailBullets_sections1"]//tr[contains(.,"Best Sellers Rank")]',
                           '//*[starts-with(@id,"productDetails_expanderTables_")]//tr[th[contains(.,"Best Sellers Rank")]]'])
    bsr = re.search(r'#\s*([\d,]+)\s+in\s+([^#(]+)', bsr_text or '', re.I)
    is_fba, fulfillment_text = _fulfillment_info(tree)
    parent = _clean(ld.get('inProductGroupWithID') or ld.get('productGroupID')) or _text(tree, ['//input[@name="parentASIN"]/@value', '//*[@id="parentASIN"]/@value'])
    if not parent:
        # DPX twister state identifies its current ASIN and parent; ignore unrelated script values.
        candidates = set()
        for script in tree.xpath('//script[contains(text(),"shouldUseDPXTwisterData")]/text()'):
            for section in re.finditer(r'"currentAsin"\s*:\s*"([A-Z0-9]{10})".{0,300}?"parentAsin"\s*:\s*"([A-Z0-9]{10})"', script, re.I | re.S):
                if section.group(1).upper() == asin.upper(): candidates.add(section.group(2).upper())
        if len(candidates) == 1: parent = candidates.pop()
    if not parent or not re.fullmatch(r'[A-Z0-9]{10}', parent, re.I): parent = None
    variants = ld.get('hasVariant')
    if isinstance(variants, dict): variants = [variants]
    if not isinstance(variants, list): variants = []
    variation_rows = []
    for variant in variants:
        if not isinstance(variant, dict): continue
        variant_asin = _clean(variant.get('sku'))
        if not variant_asin or not re.fullmatch(r'[A-Z0-9]{10}', variant_asin, re.I): continue
        variation_rows.append({'asin':variant_asin.upper(), 'title':_clean(variant.get('name'))})
    return {'asin': asin, 'parent_asin': parent.upper() if parent else None, 'title': legacy['title'], 'brand': legacy['brand'] or next((v for k, v in specs.items() if k.strip().lower() == 'brand'), None),
            'bullet_points': details, 'description': description, 'main_image': legacy['image_url'],
            'images': images or None, 'current_price': current,
            'original_price': float(original) if original is not None else None,
            'discount_rate': discount, 'rating': legacy['rating'], 'review_count': legacy['review_count'],
            'bsr_rank': int(bsr.group(1).replace(',', '')) if bsr else None,
            'bsr_category': _clean(bsr.group(2)) if bsr else None,
            'is_in_stock': _bool_stock(avail), 'availability_text': avail, 'is_fba': is_fba,
            'buybox_seller_name': legacy['buybox_seller_name'], 'category_path': category,
            'specifications': specs or None, 'variations': variation_rows or None, 'parse_method': legacy['parse_method'],
            **({**_price_metadata(legacy['price_raw'], legacy['currency'], url),
                'fulfillment_text': fulfillment_text, **_observed_pdp_metrics(tree, specs)} if include_price_metadata else {})}


def parse_offers(body: str, asin: str, url: str, include_price_metadata: bool = False) -> dict:
    tree = _tree(body)
    nodes = [n for n in _nodes(tree) if _is_type(n, 'Offer') and (n.get('price') is not None or n.get('seller'))]
    raw = _parse_offers_legacy(body, asin, url)
    cards = tree.xpath('//*[@id="aod-offer"] | //div[contains(concat(" ",normalize-space(@class)," ")," olpOffer ")]')
    offers = []
    for i, row in enumerate(raw):
        card = cards[i] if not nodes and i < len(cards) else None
        shipping = _text(card, ['.//*[@id="aod-offer-shipsFrom"]', './/*[contains(@class,"olpShippingInfo")]']) if card is not None else None
        offers.append({'seller_name': row.get('seller'),
                       'price': float(row['price']) if row.get('price') is not None else None,
                       'is_fba': _fba(shipping), 'shipping_text': shipping,
                       **(_price_metadata(row.get('price_raw'), row.get('currency'), url) if include_price_metadata else {})})
    buybox = _text(tree, ['//*[@id="sellerProfileTriggerId"]'])
    shipping = _text(tree, ['//*[@id="aod-offer-shipsFrom"]', '//*[@id="merchant-info"]'])
    availability = _text(tree, ['//*[@id="availability"]'])
    total_text = _text(tree, ['//*[@id="aod-total-offer-count"]', '//*[@id="olpOfferListColumn"]//h1'])
    return {'asin': asin, 'offer_list': offers or None, 'buybox_seller_name': buybox,
            'is_fba': _fba(shipping), 'shipping_info': shipping,
            'availability_text': availability, 'total_offers': _integer(total_text),
            'parse_method': 'jsonld' if nodes else 'xpath'}
