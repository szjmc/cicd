"""Amazon 公开商品页解析（离线可用）。

⚠️ 现实边界（写在代码里，避免以后有人误以为「跑一下就能拿全站数据」）：

- Amazon robots.txt **允许** ``/dp/<ASIN>``、``/gp/product/<ASIN>`` 这类商品页（部分子路径禁止），
  但站点对自动访问有强反爬：常见 503 / 验证码页。本解析器**不绕过任何校验**，
  遇到验证码/503 由 ``CompliantClient`` 记成 ``BLOCKED_BOT_WALL``。
- **历史价格**：商品页只给「当前价」，没有历史曲线。要历史只有三条正路：
  1) 持续按天抓当前价，自己积累（本仓库就是这么做的：每次抓取写 `dh_pg_price_history`）；
  2) Amazon Product Advertising API（PA-API 5.0，需卖家/联盟账号与密钥）；
  3) Keepa / camelcamelcamel 等第三方历史数据服务（付费，注意其 ToS）。
- 因此这个模块的价值主要在 ``parse_pdp``：无论是现场抓的 HTML、还是浏览器里另存下来的页面
  （``--html-dir``），都能解析成同一份标准字段。

不使用 CSS 选择器库，避免引入额外依赖；Amazon 页面结构会变，解析尽量「多路兜底 + 拿不到就 None」。
"""
from __future__ import annotations

import json
import re

from ..compliance import to_float

_ASIN_RE = re.compile(r"/(?:dp|gp/product|gp/aw/d)/([A-Z0-9]{10})")
_TITLE_PATTERNS = [
    r'<span[^>]+id="productTitle"[^>]*>(.*?)</span>',
    r'<title>(.*?)</title>',
]
_PRICE_PATTERNS = [
    r'<span class="a-offscreen">\s*([^<]{1,24})\s*</span>',
    r'id="priceblock_ourprice"[^>]*>\s*([^<]{1,24})<',
    r'id="priceblock_dealprice"[^>]*>\s*([^<]{1,24})<',
    r'"priceAmount"\s*:\s*([0-9.]+)',
]
_RATING_RE = re.compile(r'([0-9.]+)\s+out of 5 stars')
_REVIEWS_RE = re.compile(r'([\d,]+)\s+(?:global )?ratings')
_BRAND_RE = re.compile(r'id="bylineInfo"[^>]*>\s*(?:Visit the |Brand: )?(.*?)</(?:a|span|div)>', re.S)
_AVAIL_RE = re.compile(r'id="availability"[^>]*>.*?<span[^>]*>\s*(.*?)\s*</span>', re.S)


def asin_of(url: str) -> str | None:
    m = _ASIN_RE.search(url or "")
    return m.group(1) if m else None


def _clean(text: str | None) -> str | None:
    if not text:
        return None
    import html as _html
    text = re.sub(r"<[^>]+>", " ", text)
    text = _html.unescape(text)          # &amp; / &#x27; 这类实体必须还原成真实字符
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


def _currency_of(symbol_text: str | None) -> str | None:
    if not symbol_text:
        return None
    table = {"$": "USD", "US$": "USD", "£": "GBP", "€": "EUR", "¥": "JPY", "￥": "CNY",
             "CDN$": "CAD", "AU$": "AUD"}
    for sym, code in table.items():
        if sym in symbol_text:
            return code
    code = re.search(r"\b(USD|GBP|EUR|JPY|CNY|CAD|AUD)\b", symbol_text.upper())
    return code.group(1) if code else None


def _ld_json(html: str) -> dict:
    """页面里的 JSON-LD 往往比 DOM 稳定，优先用它。"""
    for m in re.finditer(r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S):
        try:
            data = json.loads(m.group(1).strip())
        except Exception:
            continue
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                if node.get("@type") in ("Product", "ProductGroup"):
                    return node
                stack.extend(node.values())
            elif isinstance(node, list):
                stack.extend(node)
    return {}


def parse_pdp(html: str, url: str) -> dict:
    """解析商品详情页 → 标准字段（拿不到的字段一律 None，并记录在哪一步丢的）。"""
    ld = _ld_json(html)
    out: dict = {"external_id": asin_of(url), "url": url}
    missing: list[str] = []

    title = _clean(ld.get("name"))
    if not title:
        for pat in _TITLE_PATTERNS:
            m = re.search(pat, html, re.S)
            if m and _clean(m.group(1)):
                title = _clean(m.group(1))
                break
    out["title"] = title
    if not title:
        missing.append("title")

    brand = ld.get("brand")
    if isinstance(brand, dict):
        brand = brand.get("name")
    if not brand:
        m = _BRAND_RE.search(html)
        brand = _clean(m.group(1)) if m else None
    out["brand"] = brand

    price, currency, list_price = None, None, None
    offers = ld.get("offers")
    if isinstance(offers, list) and offers:
        offers = offers[0]
    if isinstance(offers, dict):
        price = to_float(offers.get("price") or offers.get("lowPrice"))
        currency = offers.get("priceCurrency")
        spec = offers.get("priceSpecification") or {}
        if isinstance(spec, dict):
            list_price = to_float(spec.get("listPrice")) if spec.get("listPrice") else None
    if price is None:
        for pat in _PRICE_PATTERNS:
            m = re.search(pat, html, re.S)
            if m:
                price = to_float(m.group(1))
                if price is not None:
                    currency = currency or _currency_of(m.group(1))
                    break
    out["price"] = price
    out["currency"] = (currency or None)
    out["list_price"] = list_price
    if price is None:
        missing.append("price")
        out["value_state_price"] = "MISSING" if out["title"] else "FETCH_FAILED"
    elif price == 0:
        out["value_state_price"] = "ZERO"

    m = _RATING_RE.search(html)
    out["rating"] = float(m.group(1)) if m else None
    m = _REVIEWS_RE.search(html)
    out["reviews_count"] = int(m.group(1).replace(",", "")) if m else None
    m = _AVAIL_RE.search(html)
    out["availability"] = _clean(m.group(1)) if m else None
    desc = ld.get("description")
    out["spec"] = _clean(desc)[:280] if desc else None
    img = ld.get("image")
    out["image_url"] = img[0] if isinstance(img, list) and img else (img if isinstance(img, str) else None)
    out["missing"] = missing
    return out


def parse_search(html: str, base_host: str = "https://www.amazon.com") -> list[dict]:
    """从搜索结果页提取候选 ASIN 列表（只取链接，不解析价格，价格到详情页再取）。"""
    seen, out = set(), []
    # 链接形态很多：/dp/ASIN、/dp/ASIN/ref=...、/<slug>/dp/ASIN、/gp/product/ASIN
    for m in re.finditer(r'href="([^"]*(?:/dp/|/gp/product/|/gp/aw/d/)([A-Z0-9]{10})[^"]*)"', html):
        asin = m.group(2)
        if asin in seen:
            continue
        seen.add(asin)
        out.append({"asin": asin, "url": base_host.rstrip("/") + f"/dp/{asin}"})
    return out
