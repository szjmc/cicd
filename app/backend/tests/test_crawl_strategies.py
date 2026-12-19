"""
爬虫新采集策略（畅销榜 / 热门畅销词）的测试。

覆盖：
* 解析器对**真实页面样本**的正确性（样本取自实际抓取的 Amazon 页面）；
* 只读校验：robots 禁止路径、非白名单域名一律拒绝；
* 落库幂等（同日同键覆盖，不制造重复）；
* 组织隔离；
* 数据真实性：解析不到的字段为 None，**不得**填 0；不产生搜索量等编造指标。
"""
import json
from pathlib import Path

import pytest

from app.services import crawl_strategies as CS

ORG = 1
OTHER_ORG = 999

# 真实页面样本：仓库内 tests/samples/ 是权威副本（真实抓取所得）。
# /tmp/samples 仅作为本地临时覆盖，优先用仓库内版本，保证 CI 上也能跑到解析断言。
SAMPLES = Path(__file__).resolve().parent / "samples"
if not SAMPLES.is_dir():
    SAMPLES = Path("/tmp/samples")


# ---------------------------------------------------------------- 解析器
def test_parse_bestsellers_extracts_real_fields():
    """畅销榜解析：名次、ASIN、标题、价格、评分都来自页面实际内容。"""
    from amazonCrawler.strategies import parse_bestsellers
    path = SAMPLES / "bestsellers_electronics.html"
    if not path.is_file():
        pytest.skip("缺少真实页面样本")
    html = path.read_text(encoding="utf-8")
    items = parse_bestsellers(html, "https://www.amazon.com/gp/bestsellers/electronics/")
    assert len(items) >= 10
    first = items[0]
    assert first["rank"] == 1
    assert len(first["asin"]) == 10
    assert first["title"]
    assert first["source_url"].endswith("/gp/bestsellers/electronics/")
    assert first["observed_at"]
    # 名次必须连续递增（页面上的顺序）
    ranks = [i["rank"] for i in items if i["rank"] is not None]
    assert ranks == sorted(ranks)


def test_parse_bestsellers_never_fakes_zero_price():
    """价格拿不到就必须是 None，不能填 0 冒充「真的是 0」。"""
    from amazonCrawler.strategies import parse_bestsellers
    path = SAMPLES / "bestsellers_electronics.html"
    if not path.is_file():
        pytest.skip("缺少真实页面样本")
    html = path.read_text(encoding="utf-8")
    items = parse_bestsellers(html, "https://www.amazon.com/gp/bestsellers/electronics/")
    for it in items:
        assert it["price"] is None or it["price"] > 0


def test_parse_bestseller_categories():
    """类目索引解析。"""
    from amazonCrawler.strategies import parse_bestseller_categories
    path = SAMPLES / "bestsellers_root.html"
    if not path.is_file():
        pytest.skip("缺少真实页面样本")
    cats = parse_bestseller_categories(path.read_text(encoding="utf-8"),
                                       "https://www.amazon.com/gp/bestsellers/")
    assert len(cats) >= 3
    assert all(c["slug"] and c["url"].startswith("https://www.amazon.com/gp/bestsellers/")
               for c in cats)


def test_parse_related_keywords():
    """自然流量词解析：取「相关搜索」区块，每条带种子词与来源 URL。"""
    from amazonCrawler.strategies import parse_related_keywords
    path = SAMPLES / "search_full.html"
    if not path.is_file():
        pytest.skip("缺少真实页面样本")
    url = "https://www.amazon.com/s?k=wireless+earbuds"
    rows = parse_related_keywords(path.read_text(encoding="utf-8"), url, "wireless earbuds")
    assert len(rows) >= 3
    for r in rows:
        assert r["keyword"]
        assert r["seed_keyword"] == "wireless earbuds"
        assert r["source"] == "RELATED_SEARCH"
        assert r["source_url"] == url
        # 页面不提供搜索量，结果里就不能有搜索量字段
        assert "search_volume" not in r
        assert "volume" not in r


def test_parse_related_keywords_ignores_non_related_links():
    """非「相关搜索」区块的链接（如翻页）不得被当成关键词。"""
    from amazonCrawler.strategies import parse_related_keywords
    html = ('<html><body><a href="/s?k=foo&page=2&ref=sr_pg_2">next</a>'
            '<a href="/s?k=bar&ref=rsl_sug_0_1">bar</a></body></html>')
    rows = parse_related_keywords(html, "https://www.amazon.com/s?k=seed", "seed")
    assert [r["keyword"] for r in rows] == ["bar"]


def test_bestsellers_url_validation():
    """类目 slug 必须是安全字符。"""
    from amazonCrawler.strategies import bestsellers_url
    assert bestsellers_url("electronics").endswith("/gp/bestsellers/electronics/")
    assert bestsellers_url("") == "https://www.amazon.com/gp/bestsellers/"
    for bad in ["../etc", "a/b", "a b", "x" * 100]:
        with pytest.raises(ValueError):
            bestsellers_url(bad)


def test_keyword_search_url():
    from amazonCrawler.strategies import keyword_search_url
    assert "k=wireless+earbuds" in keyword_search_url("wireless earbuds")
    with pytest.raises(ValueError):
        keyword_search_url("")
    with pytest.raises(ValueError):
        keyword_search_url("bad\x00kw")


# ---------------------------------------------------------------- 只读 / 白名单
def test_allowed_paths_are_allowed():
    CS._assert_allowed("https://www.amazon.com/gp/bestsellers/electronics/")
    CS._assert_allowed("https://www.amazon.com/s?k=test")


def test_robots_forbidden_paths_are_denied():
    for url in ["https://www.amazon.com/gp/cart",
                "https://www.amazon.com/gp/sign-in",
                "https://www.amazon.com/dp/product-availability/B08JHCVHTY",
                "https://www.amazon.com/dp/e-mail-friend/B08JHCVHTY"]:
        with pytest.raises(CS.CrawlStrategyError):
            CS._assert_allowed(url)


def test_other_domains_are_denied():
    """联想词接口所在域 robots 为 Disallow: / —— 必须拒绝。"""
    for url in ["https://completion.amazon.com/api/2017/suggestions?prefix=a",
                "https://evil.com/gp/bestsellers/",
                "http://www.amazon.com/gp/bestsellers/"]:
        with pytest.raises(CS.CrawlStrategyError):
            CS._assert_allowed(url)


# ---------------------------------------------------------------- 落库
@pytest.fixture()
def db_session(client):
    """
    测试用会话。

    依赖 ``client`` fixture：它负责 drop_all + create_all + 灌种子数据。
    不依赖的话，单独跑本文件时表还没建，DB 相关的用例会因「表不存在」失败。
    """
    from app.infrastructure.database.session import SessionLocal
    with SessionLocal() as db:
        yield db


def _cleanup(db):
    from app.models.datahub import CrawlKeywordObservation, CrawlRankingObservation
    db.query(CrawlKeywordObservation).filter(
        CrawlKeywordObservation.org_id == ORG).delete()
    db.query(CrawlRankingObservation).filter(
        CrawlRankingObservation.org_id == ORG).delete()
    db.commit()


def test_store_keywords_is_idempotent(db_session):
    """同日同词覆盖，不制造重复行。"""
    from app.models.datahub import CrawlKeywordObservation
    _cleanup(db_session)
    items = [{"keyword": "airpods", "seed_keyword": "wireless earbuds", "position": 3,
              "source": "RELATED_SEARCH", "source_url": "https://www.amazon.com/s?k=x"}]
    CS._store_keywords(db_session, ORG, items, None)
    CS._store_keywords(db_session, ORG, items, None)
    n = db_session.query(CrawlKeywordObservation).filter(
        CrawlKeywordObservation.org_id == ORG).count()
    assert n == 1
    _cleanup(db_session)


def test_store_rankings_is_idempotent(db_session):
    from app.models.datahub import CrawlRankingObservation
    _cleanup(db_session)
    items = [{"asin": "B08JHCVHTY", "rank": 1, "title": "t", "price": 11.99,
              "currency": "USD", "rating": 4.4, "review_count": 282413,
              "image_url": None, "url": "https://www.amazon.com/dp/B08JHCVHTY",
              "source_url": "https://www.amazon.com/gp/bestsellers/electronics/"}]
    CS._store_rankings(db_session, ORG, "electronics", items, None,
                        "https://www.amazon.com/gp/bestsellers/electronics/")
    CS._store_rankings(db_session, ORG, "electronics", items, None,
                        "https://www.amazon.com/gp/bestsellers/electronics/")
    n = db_session.query(CrawlRankingObservation).filter(
        CrawlRankingObservation.org_id == ORG).count()
    assert n == 1
    _cleanup(db_session)


def test_observations_are_org_scoped(db_session):
    """其他组织看不到本组织的观测。"""
    _cleanup(db_session)
    CS._store_keywords(db_session, ORG, [{"keyword": "scopedkw", "seed_keyword": "s",
                                           "position": 1, "source": "RELATED_SEARCH",
                                           "source_url": "https://www.amazon.com/s?k=s"}], None)
    assert CS.list_keywords(db_session, OTHER_ORG) == []
    assert len(CS.list_keywords(db_session, ORG)) == 1
    _cleanup(db_session)


def test_list_rankings_returns_real_values(db_session):
    _cleanup(db_session)
    CS._store_rankings(db_session, ORG, "electronics",
                        [{"asin": "B08JHCVHTY", "rank": 1, "title": "t", "price": 11.99,
                          "currency": "USD", "rating": 4.4, "review_count": 282413,
                          "image_url": None, "url": "u", "source_url": "s"}],
                        None, "https://www.amazon.com/gp/bestsellers/electronics/")
    rows = CS.list_rankings(db_session, ORG, category="electronics")
    assert rows and rows[0]["asin"] == "B08JHCVHTY"
    assert rows[0]["price"] == 11.99
    assert rows[0]["currency"] == "USD"
    _cleanup(db_session)


def test_keyword_summary_counts_real_observations(db_session):
    _cleanup(db_session)
    for kw, seed in [("alpha", "s1"), ("beta", "s1"), ("alpha", "s2")]:
        CS._store_keywords(db_session, ORG, [{"keyword": kw, "seed_keyword": seed,
                                              "position": 1, "source": "RELATED_SEARCH",
                                              "source_url": "u"}], None)
    summary = CS.keyword_summary(db_session, ORG)
    assert summary["total_observations"] == 3
    assert summary["unique_keywords"] == 2
    assert summary["by_seed"] == {"s1": 2, "s2": 1}
    top = {t["keyword"]: t["observations"] for t in summary["top_keywords"]}
    assert top["alpha"] == 2
    _cleanup(db_session)


# ---------------------------------------------------------------- 软限流识别
def test_degraded_page_is_detected():
    """
    站点软限流时返回 HTTP 200 + 截断壳页，必须识别出来，
    否则会把「没真拿到数据」误报成「页面上没有数据」。
    """
    assert CS._looks_degraded("", ("rsl_sug",)) is True
    assert CS._looks_degraded("<html>" + "x" * 1000 + "</html>", ("rsl_sug",)) is True
    assert CS._looks_degraded("y" * 60000, ("rsl_sug",)) is True
    assert CS._looks_degraded("y" * 60000 + "rsl_sug", ("rsl_sug",)) is False


def test_throttled_keywords_do_not_report_empty_success(db_session):
    """软限流时必须报失败原因，不能当成「没有相关搜索词」。"""
    from unittest.mock import patch
    shell = "<html>" + "x" * 1000 + "</html>"
    with patch.object(CS, "_fetch", return_value={
            "ok": True, "status": "OK", "html": shell, "http_status": 200,
            "note": "", "url": "https://www.amazon.com/s?k=x", "value_state": "OBSERVED"}):
        out = CS.run_keywords(db_session, ORG, seeds=["anything"])
    assert out["ok"] is False
    assert out["count"] == 0
    assert out["failures"][0]["status"] == "THROTTLED"
    assert "限流" in out["failures"][0]["note"]


def test_throttled_bestsellers_report_blocked(db_session):
    from unittest.mock import patch
    shell = "<html>" + "x" * 1000 + "</html>"
    with patch.object(CS, "_fetch", return_value={
            "ok": True, "status": "OK", "html": shell, "http_status": 200,
            "note": "", "url": "https://www.amazon.com/gp/bestsellers/electronics/",
            "value_state": "OBSERVED"}):
        out = CS.run_bestsellers(db_session, ORG, category="electronics")
    assert out["ok"] is False
    assert out["status"] == "THROTTLED"
    assert out["items"] == []
    assert out["value_state"] == "BLOCKED"


def test_run_keywords_requires_seeds(db_session):
    with pytest.raises(CS.CrawlStrategyError):
        CS.run_keywords(db_session, ORG, seeds=[])


def test_run_keywords_rejects_too_many_seeds(db_session):
    with pytest.raises(CS.CrawlStrategyError):
        CS.run_keywords(db_session, ORG, seeds=["k"] * 21)


# ---------------------------------------------------------------- API
def test_strategies_api_requires_login(client):
    r = client.get("/api/v1/datahub/crawl-strategies")
    assert r.status_code in (401, 403)


def test_keywords_api_requires_login(client):
    r = client.get("/api/v1/datahub/crawl-strategies/keywords")
    assert r.status_code in (401, 403)


def test_bestsellers_run_rejects_bad_category(client, admin_headers):
    r = client.post("/api/v1/datahub/crawl-strategies/bestsellers/run",
                    headers=admin_headers, json={"category": "../etc/passwd"})
    assert r.status_code == 400


def test_keywords_run_rejects_empty_seeds(client, admin_headers):
    r = client.post("/api/v1/datahub/crawl-strategies/keywords/run",
                    headers=admin_headers, json={"seeds": []})
    assert r.status_code == 400


def test_strategies_list_api(client, admin_headers):
    r = client.get("/api/v1/datahub/crawl-strategies", headers=admin_headers)
    assert r.status_code == 200
    data = r.json()["data"]
    keys = {s["strategy"] for s in data}
    assert "BESTSELLERS" in keys and "KEYWORDS" in keys


def test_http_client_detects_soft_throttle_shell_page():
    """HTTP 200 的截断壳页必须判为软限流，不能当成「页面上没有数据」。

    这条判据放在共享 HTTP 客户端里，CLI、沙箱接口与策略服务用同一套逻辑。
    """
    from amazonCrawler.http_client import looks_degraded

    assert looks_degraded(None) is True
    assert looks_degraded('') is True
    # 约 2.2KB 的壳页：状态码正常但没有真实内容
    assert looks_degraded('<html>' + 'x' * 2200 + '</html>') is True
    # 正文够长却一个内容标记都没有 —— 仍是壳页
    assert looks_degraded('y' * 60_000) is True
    # 正文够长且有真实内容标记 —— 正常页
    assert looks_degraded('y' * 60_000 + 'rsl_sug') is False


def test_http_client_returns_throttled_not_ok_for_shell_page(monkeypatch):
    """客户端层面：壳页要返回 ok=False + THROTTLED 错误，而不是 ok=True。"""
    from amazonCrawler import http_client as HC

    class _Resp:
        status_code = 200
        text = '<html>' + 'x' * 2200 + '</html>'

    class _Session:
        def get(self, url, **kwargs):
            return _Resp()

    client = HC.HttpClient(session=_Session())

    class _Robots:
        def can_fetch(self, ua, url):
            return True

    monkeypatch.setattr(client, 'robots', _Robots())
    monkeypatch.setattr(client, '_request', lambda url: _Resp())

    result = client.get('https://www.amazon.com/dp/B0FHLPS8ZF', 'B0FHLPS8ZF')
    assert result.ok is False
    assert result.status_code == 200
    assert result.error.startswith('THROTTLED')


def test_bestsellers_price_restores_missing_decimal_point():
    """Amazon 偶尔漏掉小数点（a-offscreen 写成 "$58308"）。

    真实价格是 $583.08 —— 小数点藏在**空的** a-price-decimal 里，
    cents 在 a-price-fraction="08"。必须用页面自己的片段还原，
    既不能当成 58308，也不能臆造；同时保留 price_raw 供核对。
    """
    from amazonCrawler.strategies import parse_bestsellers

    card = '''
    <div id="p13n-asin-index-15" class="zg-grid-general-faceout">
      <a class="a-link-normal" role="link" href="/dp/B0DZ77D5HL">
        <div class="_cDEzb_p13n-sc-css-line-clamp-3_g3dy1">Apple iPad 11-inch</div></a>
      <div class="_cDEzb_p13n-sc-price_3mJ9Z">
        <span class="a-offscreen">$58308</span>
        <span aria-hidden="true"><span class="a-price-symbol">$</span>
          <span class="a-price-whole">583<span class="a-price-decimal">.</span></span>
          <span class="a-price-fraction">08</span></span></span>
      </div>
      <span class="a-icon-alt">4.7 out of 5 stars</span>
      <span class="a-size-small">30,903</span>
      <span class="zg-bdg-text">#15</span>
    </div>'''
    html = f'<html><body><div class="p13n-desktop-grid">{card}</div></body></html>'
    items = parse_bestsellers(html, 'https://www.amazon.com/gp/bestsellers/electronics/')
    assert len(items) == 1
    item = items[0]
    assert item['asin'] == 'B0DZ77D5HL'
    assert item['price'] == 583.08          # 由 whole=583 + fraction=08 还原
    assert item['currency'] == 'USD'
    assert item['price_raw'] == '$58308'    # 原文保留，便于核对
    assert item['rank'] == 15
    assert item['rating'] == 4.7
    assert item['review_count'] == 30903


def test_bestsellers_price_leaves_blank_when_absent():
    """页面没给价格就留空（None），绝不返回 0，也不猜。"""
    from amazonCrawler.strategies import parse_bestsellers

    card = '''
    <div id="p13n-asin-index-3" class="zg-grid-general-faceout">
      <a class="a-link-normal" role="link" href="/dp/B0AAAAAAAAA">
        <div class="_cDEzb_p13n-sc-css-line-clamp-3_g3dy1">No Price Item</div></a>
      <span class="a-icon-alt">4.1 out of 5 stars</span>
      <span class="a-size-small">100</span>
      <span class="zg-bdg-text">#3</span>
    </div>'''
    html = f'<html><body><div class="p13n-desktop-grid">{card}</div></body></html>'
    items = parse_bestsellers(html, 'https://www.amazon.com/gp/bestsellers/electronics/')
    assert len(items) == 1
    assert items[0]['price'] is None
    assert items[0]['currency'] is None
    assert items[0]['price_raw'] is None


def _stub_fetch(html: str, url: str):
    """把 _fetch 打桩成「返回给定页面」，测试不联网。"""
    from unittest.mock import patch
    return patch.object(CS, "_fetch", return_value={
        "ok": True, "status": "OK", "html": html, "http_status": 200,
        "note": "", "url": url, "value_state": "OBSERVED"})


def test_bestsellers_category_index_is_not_bestseller_rows(db_session):
    """空 slug → 返回**类目索引**；必须自报形态，且不写入观测。

    回归背景：接口曾把 6 个类目（slug/label/url）直接返回给前端，
    前端把它们塞进「畅销榜结果」表（要 rank/asin/title/price/rating），
    整张表显示成「— / 未采集」，用户看到的是「抓取一直是空的」。
    """
    sample = SAMPLES / "bestsellers_root.html"
    if not sample.is_file():
        pytest.skip("缺少真实页面样本")
    html = sample.read_text(encoding="utf-8")

    with _stub_fetch(html, "https://www.amazon.com/gp/bestsellers/"):
        out = CS.run_bestsellers(db_session, ORG, category=None)
    assert out["ok"] is True
    assert out["mode"] == "CATEGORY_INDEX"
    assert out["count"] == len(out["items"]) and out["count"] > 0
    assert out["stored"] == 0                        # 类目索引不是观测
    first = out["items"][0]
    assert "slug" in first and "label" in first
    assert "rank" not in first and "asin" not in first  # 不是榜单条目
    # 文案必须说清楚「这不是榜单条目」，不能让人误以为抓到了空数据
    assert "类目索引" in out["note"] and "不写入观测" in out["note"]


def test_bestsellers_with_category_reports_ranking_mode(db_session):
    """带 slug → 榜单条目形态，字段是 rank/asin/title/price，写入观测。"""
    sample = SAMPLES / "bestsellers_electronics.html"
    if not sample.is_file():
        pytest.skip("缺少真实页面样本")
    html = sample.read_text(encoding="utf-8")

    with _stub_fetch(html, "https://www.amazon.com/gp/bestsellers/electronics/"):
        out = CS.run_bestsellers(db_session, ORG, category="electronics", limit=30)
    assert out["ok"] is True
    assert out["mode"] == "BESTSELLERS"
    assert out["count"] > 0 and out["stored"] == out["count"]
    first = out["items"][0]
    assert first["rank"] == 1
    assert len(first["asin"]) == 10
    assert first["title"]
    assert first["price_raw"]            # 原始价格文本必须留档，便于核对


def test_bestsellers_api_message_distinguishes_index_from_rows(client, admin_headers,
                                                                monkeypatch):
    """接口层：两种形态给两种提示文案。"""
    from unittest.mock import patch
    sample = SAMPLES / "bestsellers_root.html"
    if not sample.is_file():
        pytest.skip("缺少真实页面样本")
    html = sample.read_text(encoding="utf-8")

    with patch.object(CS, "_fetch", return_value={
            "ok": True, "status": "OK", "html": html, "http_status": 200,
            "note": "", "url": "https://www.amazon.com/gp/bestsellers/",
            "value_state": "OBSERVED"}):
        resp = client.post('/api/v1/datahub/crawl-strategies/bestsellers/run',
                            headers=admin_headers, json={'category': None, 'limit': 50})
    assert resp.status_code == 200
    payload = resp.json()
    assert payload['data']['mode'] == 'CATEGORY_INDEX'
    assert '类目索引' in payload['message']
    assert '不写入观测' in payload['message']


# ---------------------------------------------------------------- 字段完整性
def test_list_rankings_exposes_every_crawled_field(db_session):
    """
    榜单观测接口必须把**抓到的字段全部**返回，前端才能全部展示。

    背景：用户反馈「榜单结果表只展示了部分字段，实际抓取到的字段没有全部呈现」。
    这里锁定字段契约：少任何一个键，前端那一列就会变成空。
    """
    _cleanup(db_session)
    CS._store_rankings(
        db_session, ORG, "electronics",
        [{"asin": "B08JHCVHTY", "rank": 1, "title": "t", "price": 11.99,
          "price_raw": "$11.99", "currency": "USD", "rating": 4.4,
          "review_count": 282413,
          "image_url": "https://images-na.ssl-images-amazon.com/x.jpg",
          "url": "https://www.amazon.com/dp/B08JHCVHTY",
          "source_url": "https://www.amazon.com/gp/bestsellers/electronics/"}],
        None, "https://www.amazon.com/gp/bestsellers/electronics/")
    rows = CS.list_rankings(db_session, ORG, category="electronics")
    assert rows, "榜单观测不应为空"

    expected = {"id", "category", "asin", "rank", "title", "price", "price_raw",
                "currency", "rating", "review_count", "image_url", "product_url",
                "source_url", "snapshot_date", "observed_at", "crawl_task_id"}
    missing = expected - set(rows[0])
    assert not missing, f"榜单观测缺少字段：{sorted(missing)}"

    # 值必须原样带出，不能被吞掉
    row = rows[0]
    assert row["price"] == 11.99
    assert row["price_raw"] == "$11.99"
    assert row["currency"] == "USD"
    assert row["rating"] == 4.4
    assert row["review_count"] == 282413
    assert row["image_url"].endswith(".jpg")
    assert row["product_url"] == "https://www.amazon.com/dp/B08JHCVHTY"
    assert row["source_url"] == "https://www.amazon.com/gp/bestsellers/electronics/"
    _cleanup(db_session)


def test_list_rankings_keeps_missing_fields_null(db_session):
    """页面没给的字段保持 None（前端显示「未采集」），不得补 0 或估算值。"""
    _cleanup(db_session)
    CS._store_rankings(
        db_session, ORG, "fashion",
        [{"asin": "B01L8JJY08", "rank": 1, "title": "hoodie", "price": None,
          "price_raw": None, "currency": None, "rating": 4.5,
          "review_count": 173525, "image_url": None, "url": None,
          "source_url": "https://www.amazon.com/gp/bestsellers/fashion/"}],
        None, "https://www.amazon.com/gp/bestsellers/fashion/")
    row = CS.list_rankings(db_session, ORG, category="fashion")[0]
    assert row["price"] is None
    assert row["price_raw"] is None
    assert row["currency"] is None
    assert row["image_url"] is None
    assert row["product_url"] is None
    # 真实拿到的字段仍然要有
    assert row["rating"] == 4.5
    assert row["review_count"] == 173525
    _cleanup(db_session)


def test_list_keywords_exposes_source_alias(db_session):
    """
    关键词观测同时给出 ``source_type`` 与 ``source``。

    背景：采集结果里字段叫 ``source``，观测接口原本只有 ``source_type``，
    前端绑定 ``source`` 时整列为空。两条路径必须用同一个名字。
    """
    _cleanup(db_session)
    CS._store_keywords(db_session, ORG,
                       [{"keyword": "alpha", "seed_keyword": "s1", "position": 1,
                         "source": "RELATED_SEARCH", "source_url": "u"}], None)
    row = CS.list_keywords(db_session, ORG)[0]
    assert row["source_type"] == "RELATED_SEARCH"
    assert row["source"] == "RELATED_SEARCH"
    expected = {"id", "keyword", "seed_keyword", "position", "source_type", "source",
                "source_url", "snapshot_date", "observed_at", "crawl_task_id"}
    assert not (expected - set(row)), f"关键词观测缺少字段：{sorted(expected - set(row))}"
    _cleanup(db_session)


def test_observed_rankings_api_returns_full_field_set(client, admin_headers, db_session):
    """接口层同样要给出完整字段集。"""
    _cleanup(db_session)
    CS._store_rankings(
        db_session, ORG, "electronics",
        [{"asin": "B08JHCVHTY", "rank": 1, "title": "t", "price": 11.99,
          "price_raw": "$11.99", "currency": "USD", "rating": 4.4,
          "review_count": 282413, "image_url": None,
          "url": "https://www.amazon.com/dp/B08JHCVHTY",
          "source_url": "https://www.amazon.com/gp/bestsellers/electronics/"}],
        None, "https://www.amazon.com/gp/bestsellers/electronics/")
    resp = client.get('/api/v1/datahub/crawl-strategies/rankings',
                       headers=admin_headers)
    assert resp.status_code == 200
    rows = resp.json()['data']
    assert rows
    expected = {"id", "category", "asin", "rank", "title", "price", "price_raw",
                "currency", "rating", "review_count", "image_url", "product_url",
                "source_url", "snapshot_date", "observed_at", "crawl_task_id"}
    assert not (expected - set(rows[0])), f"缺少字段：{sorted(expected - set(rows[0]))}"
    _cleanup(db_session)


def test_observed_keywords_api_returns_source_alias(client, admin_headers, db_session):
    """接口层的关键词观测也要带 ``source`` 别名。"""
    _cleanup(db_session)
    CS._store_keywords(db_session, ORG,
                       [{"keyword": "alpha", "seed_keyword": "s1", "position": 1,
                         "source": "RELATED_SEARCH", "source_url": "u"}], None)
    resp = client.get('/api/v1/datahub/crawl-strategies/keywords',
                       headers=admin_headers)
    assert resp.status_code == 200
    rows = resp.json()['data']
    assert rows
    assert rows[0]['source'] == 'RELATED_SEARCH'
    assert rows[0]['source_type'] == 'RELATED_SEARCH'
    _cleanup(db_session)
