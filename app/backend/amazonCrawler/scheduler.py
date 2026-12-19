# 警告：本爬虫仅用于本地技术调研学习
# 亚马逊robots.txt和用户协议禁止未经许可批量采集，禁止商用、线上对外服务
# 高频请求会触发风控、IP封禁
"""同步 LangGraph 调度：单线程、单客户端、无验证码破解和自动重试。"""
from datetime import date
from typing import TypedDict, Any
from urllib.parse import urlencode
from langgraph.graph import StateGraph, START, END

if __package__:
    from .parser import parse_search, parse_pdp, parse_offers
    from .db import upsert_merged_snapshot
else:
    from parser import parse_search, parse_pdp, parse_offers
    from db import upsert_merged_snapshot


class CrawlState(TypedDict, total=False):
    seeds: list
    index: int
    results: list
    search_error: dict | None
    current: dict
    pdp: dict | None
    offer: dict | None
    failures: list


def run_pipeline(client, engine, keyword: str, page: int = 1, limit: int = 5, with_offers: bool = False):
    if not keyword.strip() or not 1 <= limit <= 20 or page < 1:
        raise ValueError('关键词、页码或数量无效')
    today = date.today()
    def search(state: CrawlState):
        url = 'https://www.amazon.com/s?' + urlencode({'k': keyword, 'page': page})
        response = client.get(url)
        if not response.ok:
            return {'seeds': [], 'index': 0, 'results': [], 'search_error': response.public_error()}
        return {'seeds': parse_search(response.html, url, include_price_metadata=True)[:limit], 'index': 0, 'results': [], 'search_error': None}
    def pdp(state: CrawlState):
        seed = state['seeds'][state['index']]
        asin = seed['asin']; url = f'https://www.amazon.com/dp/{asin}'
        page_result = client.get(url, asin)
        failures = []
        parsed = None
        if not page_result.ok:
            failures.append({'stage': 'pdp', **page_result.public_error()})
        else:
            parsed = parse_pdp(page_result.html, asin, url, include_price_metadata=True)
            if not parsed.get('title'):
                failures.append({'stage':'pdp', 'ok':False, 'error':'PARSE_NO_TITLE', 'url':url, 'status_code':page_result.status_code})
                parsed = None
        return {'current': seed, 'pdp': parsed, 'offer': None, 'failures': failures}
    def offers(state: CrawlState):
        asin = state['current']['asin']; url = f'https://www.amazon.com/gp/offer-listing/{asin}'
        response = client.get(url, asin)
        if not response.ok: return {'failures': state['failures'] + [{'stage':'offers', **response.public_error()}]}
        return {'offer': parse_offers(response.html, asin, url, include_price_metadata=True)}
    def save(state: CrawlState):
        seed = state['current']; contributions = [('search', seed)]
        if state.get('pdp') is not None: contributions.append(('pdp', state['pdp']))
        offer = state.get('offer')
        if offer and any(offer.get(k) is not None for k in ('offer_list','buybox_seller_name','is_fba','shipping_info','availability_text','total_offers')):
            contributions.append(('offers', offer))
        try:
            snapshot = upsert_merged_snapshot(engine, seed['asin'], today, contributions)
            outcome = {'asin':seed['asin'], 'stored':True, 'source':snapshot['source'],
                       'snapshot_date':snapshot['snapshot_date'], 'data':snapshot['data'], 'failures':state['failures']}
        except Exception as exc:
            outcome = {'asin':seed['asin'], 'stored':False, 'failures':state['failures'] + [{'stage':'db', 'error':type(exc).__name__}]}
        return {'results':state['results'] + [outcome], 'index':state['index'] + 1}
    builder = StateGraph(CrawlState)
    for name, node in [('search',search), ('pdp',pdp), ('offers',offers), ('save',save)]: builder.add_node(name, node)
    builder.add_edge(START, 'search')
    builder.add_conditional_edges('search', lambda s: 'pdp' if s['seeds'] else END)
    builder.add_conditional_edges('pdp', lambda s: 'offers' if with_offers and s.get('pdp') is not None else 'save')
    builder.add_edge('offers','save')
    builder.add_conditional_edges('save', lambda s: 'pdp' if s['index'] < len(s['seeds']) else END)
    result = builder.compile().invoke({}, config={'recursion_limit': 100})
    error = result.get('search_error')
    return {'ok': error is None, 'action':'run', 'seed_count':len(result['seeds']),
            'snapshot_date':today.isoformat(), 'results':result['results'], 'search_error':error}
