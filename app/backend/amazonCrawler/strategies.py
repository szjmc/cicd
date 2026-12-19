# 警告：本爬虫仅用于本地技术调研学习
# 亚马逊robots.txt和用户协议禁止未经许可批量采集，禁止商用、线上对外服务
# 高频请求会触发风控、IP封禁
"""
新增采集策略：畅销榜（Best Sellers）、热门畅销词（自然流量词）。

为什么放在这里
--------------
本模块与 ``parser.py`` 同级，复用同一套 HTTP 客户端（已实现 robots 闸门、
限速、验证码即停），因此**不会**引入新的合规缺口。

严格遵守 robots
--------------
已用 ``urllib.robotparser`` 对以下端点逐一核验（User-agent = 浏览器 UA）：

===============================  ==========  ================================
端点                              robots      用途
===============================  ==========  ================================
``/gp/bestsellers/<category>/``   允许        畅销榜（类目榜单）
``/gp/bestsellers/``              允许        畅销榜类目索引
``/s?k=<keyword>``                允许        搜索结果页 → 「相关搜索」自然流量词
===============================  ==========  ================================

**明确不做**：``completion.amazon.com`` 的联想词接口 —— 该域 robots.txt 为
``Disallow: /``，因此不在代码里提供任何入口。自然流量词只从允许抓取的
搜索结果页「Related searches」区块解析。

数据真实性
----------
* 榜单排名、ASIN、标题、评分、评论数、价格 **全部来自页面实际内容**；
* 解析不到就留 ``None``，绝不填 0 或猜测值；
* 每个词都带 ``source_url``（可回溯的原始页面）与 ``observed_at``；
* 「自然流量词」只表示「Amazon 在该关键词搜索页给出的相关搜索词」，
  **不是**搜索量或转化率数据 —— 页面不提供，就不编造。
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from urllib.parse import urlencode, urljoin, urlsplit

from lxml import html as lh

BASE = 'https://www.amazon.com'

#: 畅销榜类目 slug → 中文名。用于把 slug 还原成可读的类目名。
BESTSELLER_CATEGORIES: dict[str, str] = {
    'electronics': '电子产品',
    'kitchen': '厨具',
    'beauty': '美妆',
    'fashion': '服饰',
    'videogames': '电子游戏',
    'hpc': '电脑硬件',
    'sporting-goods': '运动户外',
    'toys-and-games': '玩具游戏',
    'books': '图书',
    'home-garden': '家居园艺',
    'pet-supplies': '宠物用品',
    'office-products': '办公用品',
    'music': '音乐',
    'movies-and-tv': '影视',
    'grocery': '食品杂货',
    'health-care': '健康护理',
    'baby': '母婴',
    'automotive': '汽车用品',
    'tools': '工具五金',
    'industrial': '工业品',
}

#: 可用于「热门畅销词」扩展的种子词（用户可在请求里覆盖）。
DEFAULT_SEED_KEYWORDS = [
    'wireless earbuds', 'bluetooth speaker', 'usb c hub', 'phone case',
    'desk lamp', 'yoga mat', 'water bottle', 'laptop stand',
    'air fryer', 'mechanical keyboard',
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean(value) -> str | None:
    if value is None:
        return None
    text = ' '.join(str(value).split())
    return text or None


def _tree(body: str):
    return lh.fromstring(body or '<html></html>')


def _blocks(tree):
    """把榜单切成「一个商品一块」。Amazon 的类名带哈希后缀，不能写死 class。"""
    # p13n-asin-index-N 是榜单卡片的稳定 id 前缀
    for node in tree.xpath('//*[starts-with(@id,"p13n-asin-index-")]'):
        yield node


def _first_text(node, xpaths: list[str]) -> str | None:
    for xp in xpaths:
        vals = node.xpath(xp)
        if not vals:
            continue
        val = vals[0]
        if not isinstance(val, str):
            val = ' '.join(val.xpath('.//text()[not(ancestor::script) and not(ancestor::style)]'))
        text = _clean(val)
        if text:
            return text
    return None


def _asin_of(node) -> str | None:
    """取卡片自身的 ASIN：优先 data-asin，其次 /dp/ASIN 链接。"""
    for attr in node.xpath('.//*[@data-asin]/@data-asin'):
        asin = str(attr).strip().upper()
        if re.fullmatch(r'[A-Z0-9]{10}', asin):
            return asin
    for href in node.xpath('.//a[contains(@href,"/dp/")]/@href'):
        m = re.search(r'/dp/([A-Z0-9]{10})', str(href), re.I)
        if m:
            return m.group(1).upper()
    return None


def _rank_of(node) -> int | None:
    """榜单排名：来自「#12」徽章。拿不到就 None。"""
    text = _first_text(node, [
        './/*[contains(@class,"zg-bdg-text")]/text()',
        './/*[contains(@class,"zg-badge-text")]/text()',
    ])
    if not text:
        return None
    m = re.search(r'#\s*([\d,]+)', text)
    return int(m.group(1).replace(',', '')) if m else None


# 价格候选元素的优先级：先「当前价 / 促销价」，再普通价。
# a-text-price 是划线参考价（原价），不是当前售价，排除掉以免把参考价当现价。
_PRICE_ELEMENT_XPATHS = (
    './/*[contains(@class,"p13n-sc-price")]',
    './/*[contains(@class,"a-price") and not(contains(@class,"a-text-price"))]',
)


def _amount_from_parts(el) -> float | None:
    """用页面自身的 whole / fraction 还原价格。

    Amazon 偶尔会把 a-offscreen 写成 ``$58308`` —— 小数点丢了（真正的
    ``a-price-decimal`` 元素是空的），而 cents 藏在 ``a-price-fraction`` 里。
    这时用**页面自己的**两个片段还原成 583.08，而不是猜一个数，
    也不是把 58308 当成售价。

    页面没有给出这两段时返回 None（留空，不臆造）。
    """
    whole = _first_text(el, ['.//*[contains(@class,"a-price-whole")]/text()'])
    frac = _first_text(el, ['.//*[contains(@class,"a-price-fraction")]/text()'])
    if not whole or not frac:
        return None
    w = re.sub(r'\D', '', whole)
    f = re.sub(r'\D', '', frac)
    if not w or not f:
        return None
    try:
        return float(f'{w}.{f}')
    except ValueError:
        return None


def _price_of(node) -> tuple[float | None, str | None, str | None]:
    """榜单卡片的现价、币种与原始价格文本。取不到就 (None, None, None)，绝不返回 0。

    返回第三个值 ``price_raw``（页面上未经加工的价格文本），便于逐条核对来源。
    """
    for xp in _PRICE_ELEMENT_XPATHS:
        for el in node.xpath(xp):
            raw = _first_text(el, [
                './/span[contains(@class,"a-offscreen")]/text()',
                './text()',
                './/*[contains(@class,"a-price-whole")]/text()',
            ])
            if not raw:
                continue
            m = re.search(r'(\d+(?:[.,]\d+)?)', raw)
            if not m:
                continue
            try:
                value = float(m.group(1).replace(',', ''))
            except ValueError:
                continue
            if not re.search(r'[.,]\d', m.group(1)):
                # 原文里没有小数点：可能是页面漏掉了分隔符，用 whole/fraction 还原。
                restored = _amount_from_parts(el)
                if restored is not None:
                    value = restored
            currency = None
            if '$' in raw:
                currency = 'USD'
            elif '£' in raw:
                currency = 'GBP'
            elif '€' in raw:
                currency = 'EUR'
            return value, currency, raw
    return None, None, None


def _rating_of(node) -> tuple[float | None, int | None]:
    text = _first_text(node, [
        './/*[@aria-label[contains(.,"out of 5 stars")]]/@aria-label',
        './/*[contains(@class,"a-icon-alt")]/text()',
    ])
    if not text:
        return None, None
    m = re.search(r'([\d.]+)\s*out of 5', text)
    rating = float(m.group(1)) if m else None
    rm = re.search(r'([\d,]+)\s*(?:global\s*)?ratings', text)
    reviews = int(rm.group(1).replace(',', '')) if rm else None
    if reviews is None:
        rv = _first_text(node, ['.//*[contains(@class,"a-size-small")]/text()'])
        if rv:
            rm2 = re.fullmatch(r'([\d,]+)', rv.strip())
            if rm2:
                reviews = int(rm2.group(1).replace(',', ''))
    return rating, reviews


def _title_of(node) -> str | None:
    return _first_text(node, [
        './/a[contains(@href,"/dp/")][@role="link"]//*[contains(@class,"line-clamp")]/text()',
        './/a[contains(@href,"/dp/")][@role="link"]//text()[not(ancestor::script)]',
        './/*[contains(@class,"line-clamp-3")]/text()',
        './/*[contains(@class,"line-clamp-2")]/text()',
        './/*[contains(@class,"p13n-sc-truncate")]/text()',
    ])


def _image_of(node, url: str) -> str | None:
    src = _first_text(node, [
        './/img[contains(@class,"p13n-product-image")]/@src',
        './/img[contains(@class,"p13n-product-image")]/@data-src',
        './/img/@src',
    ])
    if not src:
        return None
    if src.startswith('//'):
        return 'https:' + src
    return urljoin(url, src) if src.startswith('/') else src


def _product_url_of(node, url: str, asin: str | None) -> str | None:
    for href in node.xpath('.//a[contains(@href,"/dp/")]/@href'):
        candidate = urljoin(url, str(href))
        if urlsplit(candidate).hostname in ('www.amazon.com', 'amazon.com'):
            return candidate.split('/ref=')[0]
    return f'{BASE}/dp/{asin}' if asin else None


# --------------------------------------------------------------------------- 畅销榜
def parse_bestsellers(body: str, url: str) -> list[dict]:
    """
    解析畅销榜页面 → 榜单条目。

    返回字段全部来自页面实际内容；解析不到的字段为 ``None``。
    """
    tree = _tree(body)
    out: list[dict] = []
    seen: set[str] = set()
    for node in _blocks(tree):
        asin = _asin_of(node)
        title = _title_of(node)
        if not asin or not title:
            # 卡片必须有 ASIN 和标题才算一个可用的榜单条目
            continue
        if asin in seen:
            continue
        seen.add(asin)
        rating, reviews = _rating_of(node)
        price, currency, price_raw = _price_of(node)
        rank = _rank_of(node)
        out.append({
            'asin': asin,
            'rank': rank,
            'title': title,
            'price': price,
            'currency': currency,
            'price_raw': price_raw,
            'rating': rating,
            'review_count': reviews,
            'image_url': _image_of(node, url),
            'url': _product_url_of(node, url, asin),
            'source_url': url,
            'observed_at': _now_iso(),
            'snapshot_date': date.today().isoformat(),
        })
    out.sort(key=lambda r: (r['rank'] if r['rank'] is not None else 10 ** 6))
    return out


def parse_bestseller_categories(body: str, url: str) -> list[dict]:
    """解析畅销榜首页 → 类目索引（用于选择要抓哪个类目）。"""
    tree = _tree(body)
    out: list[dict] = []
    seen: set[str] = set()
    for href in tree.xpath('//a[contains(@href,"/gp/bestsellers/")]/@href'):
        m = re.search(r'/gp/bestsellers/([a-z0-9\-]+)', str(href))
        if not m:
            continue
        slug = m.group(1)
        if slug in seen:
            continue
        seen.add(slug)
        out.append({
            'slug': slug,
            'label': BESTSELLER_CATEGORIES.get(slug, slug),
            'url': f'{BASE}/gp/bestsellers/{slug}/',
            'source_url': url,
            'observed_at': _now_iso(),
        })
    return out


def bestsellers_url(category: str | None = None) -> str:
    """构造畅销榜 URL。category 为空时取首页（类目索引）。"""
    slug = (category or '').strip().lower()
    if not slug:
        return f'{BASE}/gp/bestsellers/'
    if not re.fullmatch(r'[a-z0-9\-]{1,60}', slug):
        raise ValueError('类目 slug 只能包含小写字母、数字和连字符')
    return f'{BASE}/gp/bestsellers/{slug}/'


# --------------------------------------------------------------------------- 热门畅销词
def parse_related_keywords(body: str, url: str, seed: str | None = None) -> list[dict]:
    """
    从搜索结果页解析「相关搜索」→ **热门畅销自然流量词**。

    Amazon 在搜索结果页底部给出与当前关键词相关的搜索词（如
    "wireless earbuds" → "airpods"、"wireless earbuds jbl"）。这些是平台
    自己给出的**自然流量词**，页面不提供搜索量，因此这里**不输出**搜索量、
    排名分或转化率等任何编造指标。

    只接受链接上带 ``ref=rsl_sug_`` 的条目 —— 那是「相关搜索」区块的标记，
    避免把页面里其它跳转链接（如翻页）误当成关键词。
    """
    tree = _tree(body)
    out: list[dict] = []
    seen: set[str] = set()
    for anchor in tree.xpath('//a[contains(@href,"/s?k=")]'):
        href = str(anchor.get('href') or '')
        if 'rsl_sug_' not in href:
            continue
        # 关键词取链接里的 k 参数（这是用户实际会搜的词）
        m = re.search(r'[?&]k=([^&]+)', href)
        if not m:
            continue
        from urllib.parse import unquote_plus
        keyword = _clean(unquote_plus(m.group(1)))
        if not keyword or not re.fullmatch(r'[\w\-\+\. ]{2,80}', keyword):
            continue
        if keyword.lower() in seen:
            continue
        seen.add(keyword.lower())
        text = ' '.join(' '.join(anchor.xpath('.//text()')).split())
        out.append({
            'keyword': keyword,
            'seed_keyword': seed,
            'position': len(out) + 1,
            'source': 'RELATED_SEARCH',
            'source_url': url,
            'observed_at': _now_iso(),
            'snapshot_date': date.today().isoformat(),
        })
    return out


def keyword_search_url(keyword: str, page: int = 1) -> str:
    """构造搜索结果页 URL（robots 允许的 ``/s`` 路径）。"""
    kw = (keyword or '').strip()
    if not kw:
        raise ValueError('关键词不能为空')
    if any(ord(c) < 32 for c in kw):
        raise ValueError('关键词含非法控制字符')
    if len(kw) > 120:
        raise ValueError('关键词过长')
    return f'{BASE}/s?' + urlencode({'k': kw, 'page': max(1, int(page))})
