"""
爬虫采集策略服务：畅销榜（Best Sellers）与热门畅销词（自然流量词）。

为什么单独一个模块
------------------
原先「采集任务」只能跑**本地页面快照回放**（``run_crawl_task``），不联网，
所以用户点「运行」看不到任何真实抓取。这里补上**真实抓取**的执行路径，
并把两类新策略的落库逻辑集中在一处。

真实抓取的硬约束（不可为了「抓得到」而放松）
--------------------------------------------
1. **先读 robots.txt 再抓**：命中 Disallow 直接拒绝，不发请求；
2. **限速**：同域名最小间隔 + 抖动，并发恒为 1；
3. **不绕过任何防护**：403 / 429 / 503 / 验证码页 → 如实记 ``BLOCKED_BOT_WALL``，
   不换 IP、不解验证码、不自动重试；
4. **值状态语义**：抓到但字段缺失 → ``MISSING``；抓取失败 → ``FETCH_FAILED``。
   下游据此区分「没抓到」和「真的是 0」；
5. **只记观测到的事实**：榜单名次 / 评分 / 评论数 / 价格全部来自页面；
   自然流量词**不存搜索量**（页面没有，存了就是编造）。

合规结论（已用 urllib.robotparser 逐一核验）
------------------------------------------
* ``/gp/bestsellers/<category>/`` 与 ``/gp/bestsellers/``：robots **允许**；
* ``/s?k=<keyword>``：robots **允许**；
* ``completion.amazon.com`` 联想词接口：robots 为 ``Disallow: /`` → **不提供入口**。
"""
from __future__ import annotations

import logging
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

LOG = logging.getLogger("crossborder.crawl_strategy")

#: 爬虫子包目录（backend/amazonCrawler）
CRAWLER_DIR = Path(__file__).resolve().parents[2] / "amazonCrawler"

#: 已核验的 robots 允许路径前缀（只允许这些前缀，其余拒绝）
ALLOWED_PATH_PREFIXES = (
    "/gp/bestsellers",
    "/s",
    "/dp/",
)

#: 明确禁止的路径前缀（robots 里 Disallow 的子集，额外加一层保险）
FORBIDDEN_PATH_PREFIXES = (
    "/gp/cart", "/gp/sign-in", "/gp/vote", "/gp/voting", "/gp/dmusic",
    "/gp/customer-images", "/gp/history", "/gp/product/e-mail-friend",
    "/gp/product/product-availability", "/gp/product/rate-this-item",
    "/dp/shipping", "/dp/twister-update", "/dp/manual-submit",
    "/dp/e-mail-friend", "/dp/product-availability",
    "/gp/yourstore", "/gp/gift-central", "/gp/content-form",
)


class CrawlStrategyError(ValueError):
    """策略参数或合规校验失败（对外返回 400）。"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _assert_allowed(url: str) -> None:
    """
    URL 白名单校验：必须在 www.amazon.com，且路径属于已核验允许的集合。

    这层是**独立于 robots 的第二道闸门**：即使 robots 以后变了，
    允许抓的路径范围也只由这里的常量决定，不会被悄悄放大。
    """
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname != "www.amazon.com":
        raise CrawlStrategyError(f"目标域名不在允许列表：{parts.hostname}")
    if parts.port not in (None, 443):
        raise CrawlStrategyError("只允许标准 HTTPS 端口")
    path = parts.path
    for bad in FORBIDDEN_PATH_PREFIXES:
        if path.startswith(bad):
            raise CrawlStrategyError(f"该路径被 robots 明确禁止：{path}")
    if not any(path.startswith(prefix) for prefix in ALLOWED_PATH_PREFIXES):
        raise CrawlStrategyError(f"该路径不在已核验的允许列表内：{path}")


def _import_crawler():
    """把 amazonCrawler 加进 sys.path 后导入（它是独立子包，不是 pip 依赖）。"""
    if str(CRAWLER_DIR) not in sys.path:
        sys.path.insert(0, str(CRAWLER_DIR))
    import importlib

    strategies = importlib.import_module("strategies")
    http_client = importlib.import_module("http_client")
    return strategies, http_client


# --------------------------------------------------------------------------- 抓取执行
def _fetch(url: str, *, client=None, min_delay: float = 8.0, max_delay: float = 12.0,
           timeout: float = 25.0) -> dict:
    """
    执行一次**合规**抓取。

    返回 ``{"ok": bool, "status": str, "html": str|None, "http_status": int|None,
    "note": str, "url": str}``。失败时 ``html`` 为 None，绝不返回半截页面。

    ``client`` 可复用：同一批采集共用一个客户端，既避免重复拉 robots.txt，
    也让限速在整个批次内一致生效。
    """
    _assert_allowed(url)
    _, http_client = _import_crawler()
    if client is None:
        try:
            client = http_client.HttpClient(min_delay, max_delay, timeout)
        except ValueError as exc:
            raise CrawlStrategyError(str(exc)) from exc
    result = client.get(url)
    if not result.ok:
        error = result.error or "抓取失败"
        # 软限流（HTTP 200 但只有壳页）与验证码风控都算「被拦住」，必须与普通抓取失败区分开，
        # 否则界面会把限流说成「页面上没有数据」。
        blocked = error.startswith("THROTTLED") or error.startswith("BLOCKED")
        return {"ok": False, "status": "THROTTLED" if error.startswith("THROTTLED") else "FETCH_FAILED",
                "html": None, "http_status": result.status_code, "note": error,
                "url": url, "value_state": "BLOCKED" if blocked else "FETCH_FAILED"}
    return {"ok": True, "status": "OK", "html": result.html,
            "http_status": result.status_code, "note": "", "url": url,
            "value_state": "OBSERVED"}


def _looks_degraded(html: str | None, markers: tuple[str, ...]) -> bool:
    """
    判断页面是否被**软限流**（截断壳页）。

    Amazon 在请求过密时会返回 **HTTP 200**，但正文只有 2KB 左右的页面骨架，
    不含任何商品 / 榜单 / 相关搜索内容。这种响应**不是**「页面上没有数据」，
    而是「没真正拿到数据」—— 两者必须区分，否则会把限流误报成「没有结果」。

    判据统一由 ``amazonCrawler.http_client.looks_degraded`` 实现，
    保证 CLI、策略服务与沙箱接口对「限流」的判断完全一致。
    """
    _, http_client = _import_crawler()
    return http_client.looks_degraded(html, markers)


# --------------------------------------------------------------------------- 畅销榜
def run_bestsellers(db: Session, org: int, *, category: str | None = None,
                    limit: int = 50, min_delay: float = 8.0, max_delay: float = 12.0,
                    timeout: float = 25.0, crawl_task_id: int | None = None,
                    client=None) -> dict:
    """
    抓取畅销榜。

    * ``category`` 为空 → 抓类目索引（有哪些榜单可抓）；
    * ``category`` 有值 → 抓该类目的榜单条目（名次 / ASIN / 标题 / 评分 / 价格）。
    """
    strategies, _ = _import_crawler()
    try:
        url = strategies.bestsellers_url(category)
    except ValueError as exc:
        raise CrawlStrategyError(str(exc)) from exc

    fetched = _fetch(url, client=client, min_delay=min_delay,
                     max_delay=max_delay, timeout=timeout)
    if not fetched["ok"]:
        return {"ok": False, "strategy": "BESTSELLERS", "category": category,
                "url": url, "status": fetched["status"], "http_status": fetched["http_status"],
                "note": fetched["note"], "count": 0, "items": [],
                "value_state": fetched["value_state"],
                "compliance": "Amazon robots.txt 允许 /gp/bestsellers 路径；本工具不绕过任何校验。"}
    if _looks_degraded(fetched["html"], ("p13n-asin-index", "zg-bdg-text")):
        return {"ok": False, "strategy": "BESTSELLERS", "category": category,
                "url": url, "status": "THROTTLED", "http_status": fetched["http_status"],
                "note": ("页面返回的是截断的壳页（HTTP 200 但无榜单内容），"
                         "属于站点软限流；请降低频率后重试。本工具不绕过限流。"),
                "count": 0, "items": [], "value_state": "BLOCKED",
                "compliance": "Amazon robots.txt 允许 /gp/bestsellers 路径；本工具不绕过任何校验。"}

    if category:
        items = strategies.parse_bestsellers(fetched["html"], url)
        stored = _store_rankings(db, org, category, items, crawl_task_id, url)
        mode = "BESTSELLERS"
        note = ""
    else:
        # 未给类目 slug → 返回**类目索引**（有哪些榜单可抓），不是榜单条目。
        # 两种形态字段完全不同，接口必须自报形态，否则前端会把类目当成榜单条目
        # 渲染，列全是空的，看起来像「抓不到数据」。
        items = strategies.parse_bestseller_categories(fetched["html"], url)
        stored = 0
        mode = "CATEGORY_INDEX"
        note = (f"已获取 {len(items)} 个可抓类目（类目索引）。"
                "类目索引不是榜单条目，因此不写入观测；"
                "在上方「类目 slug」填入其中一个类目后再执行采集，才能抓到榜单条目。")

    return {
        "ok": True, "strategy": "BESTSELLERS", "mode": mode,
        "category": category, "url": url,
        "status": "OK", "http_status": fetched["http_status"], "note": note,
        "count": len(items), "items": items, "stored": stored,
        "value_state": "OBSERVED",
        "compliance": "Amazon robots.txt 允许 /gp/bestsellers 路径；榜单名次与商品字段均取自页面实际内容。",
        "observed_at": _now().isoformat(),
    }


def _store_rankings(db: Session, org: int, category: str, items: list[dict],
                    crawl_task_id: int | None, url: str) -> int:
    """榜单观测落库（同日同 ASIN 覆盖，不制造重复）。"""
    from app.models.datahub import CrawlRankingObservation

    today = date.today().isoformat()
    stored = 0
    for item in items:
        row = db.query(CrawlRankingObservation).filter(
            CrawlRankingObservation.org_id == org,
            CrawlRankingObservation.category == category,
            CrawlRankingObservation.asin == item["asin"],
            CrawlRankingObservation.snapshot_date == today,
        ).first()
        if row is None:
            row = CrawlRankingObservation(org_id=org, category=category,
                                          asin=item["asin"], snapshot_date=today)
            db.add(row)
        row.rank = item.get("rank")
        row.title = (item.get("title") or None)
        row.price = item.get("price")
        row.price_raw = item.get("price_raw")
        row.currency = item.get("currency")
        row.rating = item.get("rating")
        row.review_count = item.get("review_count")
        row.image_url = item.get("image_url")
        row.product_url = item.get("url")
        row.source_url = item.get("source_url") or url
        row.observed_at = _now()
        if crawl_task_id:
            row.crawl_task_id = crawl_task_id
        stored += 1
    db.commit()
    return stored


# --------------------------------------------------------------------------- 热门畅销词
def run_keywords(db: Session, org: int, *, seeds: list[str], page: int = 1,
                 min_delay: float = 8.0, max_delay: float = 12.0, timeout: float = 25.0,
                 crawl_task_id: int | None = None, client=None) -> dict:
    """
    抓取热门畅销词（自然流量词）。

    做法：对每个种子词抓一次**允许**的搜索结果页，解析页面自己给出的
    「相关搜索」区块。这些词是平台的自然流量词。

    **不输出搜索量/排名分/转化率** —— 页面不提供，编造出来会误导选品决策。
    """
    strategies, _ = _import_crawler()
    seed_list = [s.strip() for s in (seeds or []) if s and s.strip()]
    if not seed_list:
        raise CrawlStrategyError("至少需要一个种子关键词")
    if len(seed_list) > 20:
        raise CrawlStrategyError("单次最多 20 个种子关键词")

    collected: list[dict] = []
    failures: list[dict] = []
    for seed in seed_list:
        try:
            url = strategies.keyword_search_url(seed, page)
        except ValueError as exc:
            raise CrawlStrategyError(str(exc)) from exc
        fetched = _fetch(url, client=client, min_delay=min_delay,
                         max_delay=max_delay, timeout=timeout)
        if not fetched["ok"]:
            failures.append({"seed": seed, "url": url, "status": fetched["status"],
                             "http_status": fetched["http_status"], "note": fetched["note"]})
            continue
        if _looks_degraded(fetched["html"], ("rsl_sug", "s-search-result", "data-asin")):
            # 软限流 ≠ 页面没数据：明确区分，避免把限流误报成「没有相关搜索词」。
            failures.append({"seed": seed, "url": url, "status": "THROTTLED",
                             "http_status": fetched["http_status"],
                             "note": ("页面返回的是截断的壳页（HTTP 200 但无搜索结果内容），"
                                      "属于站点软限流；请降低频率后重试。本工具不绕过限流。")})
            continue
        rows = strategies.parse_related_keywords(fetched["html"], url, seed)
        if not rows:
            failures.append({"seed": seed, "url": url, "status": "NO_RELATED_SEARCHES",
                             "http_status": fetched["http_status"],
                             "note": "页面未给出相关搜索词（可能被限流或页面结构变化）"})
            continue
        collected.extend(rows)

    stored = _store_keywords(db, org, collected, crawl_task_id)
    return {
        "ok": bool(collected),
        "strategy": "KEYWORDS",
        "seeds": seed_list,
        "count": len(collected),
        "items": collected,
        "stored": stored,
        "failures": failures,
        "value_state": "OBSERVED" if collected else "FETCH_FAILED",
        "note": "" if collected else "未取到任何相关搜索词；不编造词条",
        "compliance": ("Amazon robots.txt 允许 /s 搜索页；相关搜索词取自页面「Related searches」区块，"
                       "每条都带可回溯的来源 URL。页面不提供搜索量，因此本结果不含搜索量。"),
        "observed_at": _now().isoformat(),
    }


def _store_keywords(db: Session, org: int, items: list[dict],
                    crawl_task_id: int | None) -> int:
    """关键词观测落库（同日同词覆盖）。"""
    from app.models.datahub import CrawlKeywordObservation

    today = date.today().isoformat()
    stored = 0
    for item in items:
        row = db.query(CrawlKeywordObservation).filter(
            CrawlKeywordObservation.org_id == org,
            CrawlKeywordObservation.keyword == item["keyword"],
            CrawlKeywordObservation.seed_keyword == item.get("seed_keyword"),
            CrawlKeywordObservation.snapshot_date == today,
        ).first()
        if row is None:
            row = CrawlKeywordObservation(org_id=org, keyword=item["keyword"],
                                          seed_keyword=item.get("seed_keyword"),
                                          snapshot_date=today)
            db.add(row)
        row.position = item.get("position")
        row.source_type = item.get("source") or "RELATED_SEARCH"
        row.source_url = item.get("source_url")
        row.observed_at = _now()
        if crawl_task_id:
            row.crawl_task_id = crawl_task_id
        stored += 1
    db.commit()
    return stored


# --------------------------------------------------------------------------- 查询
def list_keywords(db: Session, org: int, *, seed: str | None = None,
                  limit: int = 200) -> list[dict]:
    """列出已观测到的热门畅销词（按观测时间倒序）。"""
    from app.models.datahub import CrawlKeywordObservation

    q = db.query(CrawlKeywordObservation).filter(CrawlKeywordObservation.org_id == org)
    if seed:
        q = q.filter(CrawlKeywordObservation.seed_keyword == seed)
    rows = q.order_by(CrawlKeywordObservation.observed_at.desc(),
                      CrawlKeywordObservation.keyword).limit(min(limit, 1000)).all()
    # ``source`` 与「本次采集结果」里的字段名保持一致（那边叫 source），
    # 免得同一份数据在两个接口里名字不同，前端绑定错列显示成空。
    return [{"id": r.id, "keyword": r.keyword, "seed_keyword": r.seed_keyword,
             "position": r.position, "source_type": r.source_type, "source": r.source_type,
             "source_url": r.source_url, "snapshot_date": r.snapshot_date,
             "observed_at": r.observed_at.isoformat() if r.observed_at else None,
             "crawl_task_id": r.crawl_task_id} for r in rows]


def list_rankings(db: Session, org: int, *, category: str | None = None,
                  limit: int = 200) -> list[dict]:
    """列出已观测到的畅销榜条目。"""
    from app.models.datahub import CrawlRankingObservation

    q = db.query(CrawlRankingObservation).filter(CrawlRankingObservation.org_id == org)
    if category:
        q = q.filter(CrawlRankingObservation.category == category)
    rows = (q.order_by(CrawlRankingObservation.snapshot_date.desc(),
                       CrawlRankingObservation.category,
                       CrawlRankingObservation.rank)
            .limit(min(limit, 1000)).all())
    return [{"id": r.id, "category": r.category, "asin": r.asin, "rank": r.rank,
             "title": r.title, "price": float(r.price) if r.price is not None else None,
             "price_raw": r.price_raw,
             "currency": r.currency,
             "rating": float(r.rating) if r.rating is not None else None,
             "review_count": r.review_count, "image_url": r.image_url,
             "product_url": r.product_url, "source_url": r.source_url,
             "snapshot_date": r.snapshot_date,
             "observed_at": r.observed_at.isoformat() if r.observed_at else None,
             "crawl_task_id": r.crawl_task_id} for r in rows]


def keyword_summary(db: Session, org: int) -> dict:
    """热门畅销词概览：按种子词统计观测到的词数，并列出高频词。"""
    from app.models.datahub import CrawlKeywordObservation

    rows = db.query(CrawlKeywordObservation).filter(
        CrawlKeywordObservation.org_id == org).all()
    by_seed: dict[str, int] = {}
    counts: dict[str, int] = {}
    for r in rows:
        seed = r.seed_keyword or "(未标注种子)"
        by_seed[seed] = by_seed.get(seed, 0) + 1
        counts[r.keyword] = counts.get(r.keyword, 0) + 1
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:20]
    return {"total_observations": len(rows), "unique_keywords": len(counts),
            "by_seed": by_seed, "top_keywords": [{"keyword": k, "observations": v} for k, v in top]}
