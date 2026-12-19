"""按月销量走势：购买提示的结构化解析、月度观测点落库与只读视图输出。

口径说明：这里保存的是公开页面的“近月购买提示”下限（如 1K+ bought in past month → 1000），
不是精确销量，也不是卖家后台订单数；缺失时必须为 None，不得推测。
"""
from datetime import date

from sqlalchemy import create_engine, select

from amazonCrawler.db import (AmazonMonthlyPurchaseSignal, init_db, upsert_merged_snapshot)
from amazonCrawler.parser import parse_monthly_purchase_signal


def test_badge_parsing_keeps_lower_bound_and_original_text():
    assert parse_monthly_purchase_signal('1K+ bought in past month')['lower_bound'] == 1000
    assert parse_monthly_purchase_signal('Over 100 bought in past month')['lower_bound'] == 100
    assert parse_monthly_purchase_signal('50+ bought in past month')['lower_bound'] == 50
    assert parse_monthly_purchase_signal('2,000+ bought in past month')['lower_bound'] == 2000
    parsed = parse_monthly_purchase_signal('10K+ bought in past month')
    assert parsed['label'] == '10K+ bought in past month'
    assert parsed['exact'] is False and parsed['window'] == 'past_month'
    # 无法结构化或没有该提示时返回 None，不得猜测数值。
    assert parse_monthly_purchase_signal(None) is None
    assert parse_monthly_purchase_signal('Only 3 left in stock') is None


def test_snapshot_writes_one_monthly_point_per_month(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path / "m.sqlite"}')
    init_db(engine)
    badge = {'purchase_badge_last_month': '1K+ bought in past month'}
    upsert_merged_snapshot(engine, 'B09G9FPHY6', date(2025, 1, 10), [('pdp', {'title': 'T', **badge})])
    upsert_merged_snapshot(engine, 'B09G9FPHY6', date(2025, 2, 11), [('pdp', {'title': 'T', **badge})])
    # 同月再采一次：同月只保留一条观测点，不制造重复。
    upsert_merged_snapshot(engine, 'B09G9FPHY6', date(2025, 1, 20), [('pdp', {'title': 'T', **badge})])
    with engine.connect() as conn:
        rows = conn.execute(select(AmazonMonthlyPurchaseSignal.__table__).order_by(
            AmazonMonthlyPurchaseSignal.__table__.c.month)).mappings().all()
    assert [r['month'] for r in rows] == ['2025-01', '2025-02']
    assert all(r['lower_bound'] == 1000 and r['exact' if 'exact' in r else 'label'] for r in rows)
    assert rows[0]['label'] == '1K+ bought in past month'
    engine.dispose()


def test_preview_endpoint_exposes_monthly_series(client, admin_headers, monkeypatch, tmp_path):
    path = tmp_path / 'preview.sqlite'
    engine = create_engine(f'sqlite:///{path}')
    init_db(engine)
    for month, bound in [(date(2025, 1, 10), '1K+ bought in past month'),
                         (date(2025, 2, 10), '2K+ bought in past month')]:
        upsert_merged_snapshot(engine, 'B09G9FPHY6', month,
                               [('pdp', {'title': 'Observed', 'purchase_badge_last_month': bound})])
    # 没有购买提示的商品不应被补值。
    upsert_merged_snapshot(engine, 'B0FHLPS8ZF', date(2025, 1, 10), [('pdp', {'title': 'No badge'})])
    engine.dispose()
    org_id = client.get('/api/v1/auth/me', headers=admin_headers).json()['data']['org_id']
    monkeypatch.setenv('AMZ_SQLITE_PREVIEW_PATH', str(path))
    monkeypatch.setenv('AMZ_SQLITE_PREVIEW_ORG_ID', str(org_id))
    data = client.get('/api/v1/datahub/crawl-preview/amazon', headers=admin_headers).json()['data']
    items = {item['asin']: item for item in data['items']}
    series = items['B09G9FPHY6']['monthly_sales']
    assert [p['month'] for p in series] == ['2025-01', '2025-02']
    assert [p['lower_bound'] for p in series] == [1000, 2000]
    assert items['B0FHLPS8ZF']['monthly_sales'] == []
    # 沙箱预览本身不可写：观测点只能由采集写入。
    assert series[0]['label'] == '1K+ bought in past month'
