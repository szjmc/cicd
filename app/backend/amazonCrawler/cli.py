# 警告：本爬虫仅用于本地技术调研学习
# 亚马逊robots.txt和用户协议禁止未经许可批量采集，禁止商用、线上对外服务
# 高频请求会触发风控、IP封禁
"""命令行入口；对错误输出 JSON，非零退出，不进行自动重试。"""
from __future__ import annotations
import argparse
import json
import logging
import re
from datetime import date
from urllib.parse import urlencode

if __package__:
    from .http_client import HttpClient
    from .parser import parse_pdp, parse_search, parse_offers
    from .db import get_engine, init_db, migrate_snapshot_schema, upsert_merged_snapshot
else:
    from http_client import HttpClient
    from parser import parse_pdp, parse_search, parse_offers
    from db import get_engine, init_db, migrate_snapshot_schema, upsert_merged_snapshot

LOG = logging.getLogger('amazonCrawler')
BASE = 'https://www.amazon.com'


def valid_asin(value):
    value = value.upper()
    if not re.fullmatch(r'[A-Z0-9]{10}', value):
        raise argparse.ArgumentTypeError('ASIN 必须是 10 位字母数字')
    return value


def positive_page(value):
    v = int(value)
    if v < 1: raise argparse.ArgumentTypeError('page 必须 >= 1')
    return v


def build_parser():
    p = argparse.ArgumentParser(description='Amazon 公开页面本地调研工具（禁止绕过验证码）')
    sub = p.add_subparsers(dest='command', required=True)
    sub.add_parser('init-db', help='只创建缺失表；数据库本身必须已存在')
    sub.add_parser('migrate-db', help='备份后显式新增快照来源和合并字段')
    run = sub.add_parser('run', help='串行 search → PDP → 可选 offers')
    run.add_argument('--keyword', required=True, nargs='+')
    run.add_argument('--page', type=positive_page, default=1)
    run.add_argument('--limit', type=int, default=5, choices=range(1, 21))
    run.add_argument('--with-offers', action='store_true')
    run.add_argument('--min-delay', type=float, default=2.0)
    run.add_argument('--max-delay', type=float, default=5.0)
    run.add_argument('--timeout', type=float, default=25.0)
    # ---- 新增采集策略：畅销榜 / 热门畅销词 ----
    bs = sub.add_parser('bestsellers', help='抓畅销榜（类目榜单，robots 允许）')
    bs.add_argument('--category', default='', help='类目 slug，如 electronics；留空取类目索引')
    bs.add_argument('--min-delay', type=float, default=2.0)
    bs.add_argument('--max-delay', type=float, default=5.0)
    bs.add_argument('--timeout', type=float, default=25.0)
    bs.add_argument('--limit', type=int, default=50, choices=range(1, 101))

    kw = sub.add_parser('keywords', help='抓热门畅销自然流量词（搜索页「相关搜索」）')
    kw.add_argument('--seed', required=True, nargs='+', help='种子关键词，可多个')
    kw.add_argument('--page', type=positive_page, default=1)
    kw.add_argument('--min-delay', type=float, default=2.0)
    kw.add_argument('--max-delay', type=float, default=5.0)
    kw.add_argument('--timeout', type=float, default=25.0)

    for command in ('pdp', 'search', 'offers'):
        cmd = sub.add_parser(command)
        if command in ('pdp', 'offers'): cmd.add_argument('--asin', required=True, type=valid_asin)
        else:
            cmd.add_argument('--keyword', required=True, nargs='+')
            cmd.add_argument('--page', type=positive_page, default=1)
        cmd.add_argument('--min-delay', type=float, default=2.0)
        cmd.add_argument('--max-delay', type=float, default=5.0)
        cmd.add_argument('--timeout', type=float, default=25.0)
    return p


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s %(message)s')
    args = build_parser().parse_args(argv)
    try:
        if args.command in ('init-db', 'migrate-db'):
            engine = get_engine()
            try:
                if args.command == 'init-db': init_db(engine)
                else: migrate_snapshot_schema(engine)
            finally: engine.dispose()
            result = {'ok': True, 'action': args.command, 'message': '操作完成；未删除数据'}
        elif args.command == 'run':
            if __package__: from .scheduler import run_pipeline
            else: from scheduler import run_pipeline
            engine = get_engine()
            try: result = run_pipeline(HttpClient(args.min_delay, args.max_delay, args.timeout), engine,
                                       ' '.join(args.keyword), args.page, args.limit, args.with_offers)
            finally: engine.dispose()
        elif args.command == 'bestsellers':
            if __package__: from .strategies import (bestsellers_url, parse_bestseller_categories,
                                                    parse_bestsellers)
            else: from strategies import (bestsellers_url, parse_bestseller_categories,
                                          parse_bestsellers)
            client = HttpClient(args.min_delay, args.max_delay, args.timeout)
            url = bestsellers_url(args.category)
            page = client.get(url)
            if not page.ok:
                result = page.public_error()
            else:
                items = parse_bestsellers(page.html, url)
                if args.category:
                    result = {'ok': True, 'action': 'bestsellers', 'stored': False,
                              'url': url, 'category': args.category,
                              'count': len(items), 'data': items[:args.limit]}
                else:
                    categories = parse_bestseller_categories(page.html, url)
                    result = {'ok': True, 'action': 'bestsellers', 'stored': False,
                              'url': url, 'count': len(categories), 'data': categories}
        elif args.command == 'keywords':
            if __package__: from .strategies import keyword_search_url, parse_related_keywords
            else: from strategies import keyword_search_url, parse_related_keywords
            client = HttpClient(args.min_delay, args.max_delay, args.timeout)
            collected, failures = [], []
            for seed in args.seed:
                url = keyword_search_url(seed, args.page)
                page = client.get(url)
                if not page.ok:
                    failures.append({'seed': seed, **page.public_error()})
                    continue
                rows = parse_related_keywords(page.html, url, seed)
                if not rows:
                    failures.append({'seed': seed, 'url': url, 'http_status': page.status_code,
                                     'error': 'NO_RELATED_SEARCHES',
                                     'note': '页面未给出相关搜索词（可能被限流或结构变化）'})
                collected.extend(rows)
            result = {'ok': bool(collected), 'action': 'keywords', 'stored': False,
                      'count': len(collected), 'data': collected, 'failures': failures}
            if not collected:
                result['ok'] = False
                result['error'] = 'NO_KEYWORDS'
                result['message'] = '未取到任何相关搜索词；不编造词条'
        else:
            client = HttpClient(args.min_delay, args.max_delay, args.timeout)
            asin = getattr(args, 'asin', None)
            if args.command == 'pdp': url = f'{BASE}/dp/{asin}'
            elif args.command == 'offers': url = f'{BASE}/gp/offer-listing/{asin}'
            else: url = f'{BASE}/s?' + urlencode({'k': ' '.join(args.keyword), 'page': args.page})
            page = client.get(url, asin)
            if not page.ok:
                result = page.public_error()
            elif args.command == 'pdp':
                row = parse_pdp(page.html, asin, url, include_price_metadata=True)
                if not row['title']:
                    # A 200 response without a product title may be a changed or incomplete page.
                    # Return the requested nulls, but never overwrite an existing snapshot.
                    LOG.warning('asin=%s url=%s status=%s error=PARSE_NO_TITLE_NOT_STORED', asin, url, page.status_code)
                else:
                    # Keep the public parser JSON strict; adapt separately to the existing snapshot schema.
                    engine = get_engine()
                    try: upsert_merged_snapshot(engine, asin, date.today(), [('pdp', row)])
                    finally: engine.dispose()
                print(json.dumps(row, ensure_ascii=False, allow_nan=False))
                return 0
            else:
                data = parse_search(page.html, url, include_price_metadata=True) if args.command == 'search' else parse_offers(page.html, asin, url, include_price_metadata=True)
                count = len(data) if isinstance(data, list) else len(data.get('offer_list') or [])
                if not count: LOG.warning('asin=%s url=%s status=%s 没有解析到结果；可能是页面结构变化', asin or '-', url, page.status_code)
                result = {'ok': True, 'action': args.command, 'stored': False, 'count': count, 'data': data}
        print(json.dumps(result, ensure_ascii=False, default=str))
        return 0 if result.get('ok') else 1
    except Exception as exc:
        # 不打印异常详情：数据库连接串和代理 URL 可能包含凭据。
        LOG.error('asin=%s url=- status=- error=%s', getattr(args, 'asin', None) or '-', type(exc).__name__)
        print(json.dumps({'ok': False, 'error': type(exc).__name__,
                          'message': '配置、解析或数据库错误；检查配置、权限与表结构'}, ensure_ascii=False))
        return 1


# 支持 `python -m amazonCrawler.cli ...`；被 main.py 导入时不会触发。
if __name__ == '__main__':
    raise SystemExit(main())
