from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select

from amazonCrawler.db import AmazonProductSnapshot, get_engine, init_db, upsert_snapshot, upsert_merged_snapshot


def test_sqlite_requires_explicit_opt_in_and_upserts(monkeypatch, tmp_path):
    path = tmp_path / 'preview.sqlite'
    monkeypatch.setenv('AMZ_DATABASE_URL', f'sqlite:///{path}')
    monkeypatch.delenv('AMZ_SQLITE_PREVIEW', raising=False)
    with pytest.raises(ValueError):
        get_engine()
    monkeypatch.setenv('AMZ_SQLITE_PREVIEW', '1')
    engine = get_engine()
    init_db(engine)
    row = {'asin': 'B09G9FPHY6', 'snapshot_date': date(2025, 1, 1),
           'url': 'https://www.amazon.com/dp/B09G9FPHY6', 'title': 'First', 'price': None}
    upsert_snapshot(engine, row)
    upsert_snapshot(engine, {**row, 'title': 'Second', 'price': Decimal('12.50')})
    with engine.connect() as conn:
        results = conn.execute(select(AmazonProductSnapshot.__table__)).mappings().all()
        assert len(results) == 1 and results[0]['title'] == 'Second'
        assert results[0]['price'] == Decimal('12.50')
    engine.dispose()


def test_preview_disabled_by_default_and_org_isolated(client, admin_headers, second_org_headers, monkeypatch, tmp_path):
    monkeypatch.delenv('AMZ_SQLITE_PREVIEW_PATH', raising=False)
    assert client.get('/api/v1/datahub/crawl-preview/amazon', headers=admin_headers).json()['data']['enabled'] is False
    path = tmp_path / 'preview.sqlite'
    engine = create_engine(f'sqlite:///{path}')
    init_db(engine)
    upsert_snapshot(engine, {'asin':'B09G9FPHY6','snapshot_date':date(2025,1,1),
                             'url':'https://www.amazon.com/dp/B09G9FPHY6','title':'Observed','price':None})
    upsert_merged_snapshot(engine, 'B09G9FPHY6', date(2025,1,1), [('pdp', {'title':'Observed','bullet_points':['First point'], 'specifications':{'Size':'Large'}, 'parse_method':'xpath'})])
    engine.dispose()
    org_id = client.get('/api/v1/auth/me', headers=admin_headers).json()['data']['org_id']
    monkeypatch.setenv('AMZ_SQLITE_PREVIEW_PATH', str(path))
    monkeypatch.setenv('AMZ_SQLITE_PREVIEW_ORG_ID', str(org_id))
    data = client.get('/api/v1/datahub/crawl-preview/amazon', headers=admin_headers).json()['data']
    assert data['enabled'] is True and data['items'][0]['price'] is None
    assert data['items'][0]['snapshot_data']['bullet_points'] == ['First point']
    assert data['items'][0]['field_sources']['bullet_points'] == 'pdp'
    assert data['import_asins'] == ['B09G9FPHY6'] and data['import_token']
    from jose import jwt
    from app.core.config import get_settings
    settings=get_settings()
    claims=jwt.decode(data['import_token'], settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    assert claims['action']=='snapshot' and claims['items'][0]['snapshot_date']=='2025-01-01'
    assert 'bullet_points' not in claims['items'][0]
    assert client.get('/api/v1/datahub/crawl-preview/amazon', headers=second_org_headers).json()['data']['enabled'] is False
    assert client.get('/api/v1/datahub/crawl-preview/amazon').status_code == 401
    monkeypatch.setenv('AMZ_SQLITE_PREVIEW_PATH', str(tmp_path / 'absent.sqlite'))
    assert client.get('/api/v1/datahub/crawl-preview/amazon', headers=admin_headers).status_code == 503
    assert not (tmp_path / 'absent.sqlite').exists()


def test_sandbox_ui_run_gating_validation_and_result(client, admin_headers, second_org_headers, monkeypatch, tmp_path):
    import json
    import subprocess
    from types import SimpleNamespace
    path = tmp_path / 'preview.sqlite'
    init_db(create_engine(f'sqlite:///{path}'))
    org = client.get('/api/v1/auth/me', headers=admin_headers).json()['data']['org_id']
    monkeypatch.setenv('AMZ_SQLITE_PREVIEW_PATH', str(path))
    monkeypatch.setenv('AMZ_SQLITE_PREVIEW_ORG_ID', str(org))
    monkeypatch.delenv('AMZ_SANDBOX_UI_RUN', raising=False)
    endpoint = '/api/v1/datahub/crawl-preview/amazon/run'
    data = {'action': 'pdp', 'asin': 'B09G9FPHY6'}
    # 未启用是**部署配置**问题 → 503；不能再报 403，那会被误读成「账号没权限」。
    assert client.post(endpoint, headers=admin_headers, json=data).status_code == 503
    monkeypatch.setenv('AMZ_SANDBOX_UI_RUN', '1')
    assert client.post(endpoint, headers=second_org_headers, json=data).status_code == 403
    assert client.post(endpoint, json=data).status_code == 401
    assert client.post(endpoint, headers=admin_headers, json={'action':'pdp','asin':'../../etc'}).status_code == 400
    assert client.post(endpoint, headers=admin_headers, json={'action':'search','keyword':'abc','page':99}).status_code == 422
    monkeypatch.setattr('time.sleep', lambda _: None)
    def fake_run(cmd, **kwargs):
        assert cmd[-2:] == ['--asin', 'B09G9FPHY6']
        assert kwargs['env']['AMZ_DATABASE_URL'] == f'sqlite:///{path}'
        return SimpleNamespace(returncode=1, stderr='', stdout=json.dumps({'ok':False,'error':'ROBOTS_DISALLOWED'}))
    monkeypatch.setattr(subprocess, 'run', fake_run)
    result = client.post(endpoint, headers=admin_headers, json=data)
    assert result.status_code == 200 and result.json()['data']['error'] == 'ROBOTS_DISALLOWED'
    def timeout(*a, **kw): raise subprocess.TimeoutExpired(a[0], 70)
    monkeypatch.setattr(subprocess, 'run', timeout)
    assert client.post(endpoint, headers=admin_headers, json=data).status_code == 504


def test_chain_batch_20_is_passed_to_subprocess(client, admin_headers, monkeypatch, tmp_path):
    import json
    from types import SimpleNamespace
    path = tmp_path / 'preview.sqlite'
    init_db(create_engine(f'sqlite:///{path}'))
    org = client.get('/api/v1/auth/me', headers=admin_headers).json()['data']['org_id']
    monkeypatch.setenv('AMZ_SQLITE_PREVIEW_PATH', str(path))
    monkeypatch.setenv('AMZ_SQLITE_PREVIEW_ORG_ID', str(org))
    monkeypatch.setenv('AMZ_SANDBOX_UI_RUN', '1')
    monkeypatch.setattr('time.sleep', lambda _: None)
    def fake_run(cmd, **kwargs):
        assert cmd[cmd.index('--limit')+1] == '20' and kwargs['timeout'] == 1500
        results=[{'asin':f'B0{i:08d}', 'stored':True, 'source':'pdp', 'snapshot_date':'2025-01-01',
                  'data': {'title':f'Product {i}', 'bullet_points':['x'*10000]}, 'failures':[]} for i in range(20)]
        return SimpleNamespace(returncode=0, stderr='', stdout=json.dumps({'ok':True,'action':'run','results':results}))
    monkeypatch.setattr('subprocess.run', fake_run)
    endpoint='/api/v1/datahub/crawl-preview/amazon/run'
    res=client.post(endpoint, headers=admin_headers, json={'action':'chain','keyword':'test','max_asins':20})
    assert res.status_code == 200 and len(res.json()['data']['data']) == 20
    assert len(res.json()['data']['import_token']) < 10000
    assert client.post(endpoint, headers=admin_headers, json={'action':'chain','keyword':'test','max_asins':21}).status_code == 422


def test_sandbox_capability_distinguishes_config_org_and_permission(client, admin_headers,
                                                                 second_org_headers, monkeypatch):
    """专项：能力探测必须区分「部署配置缺失」「组织不允许」「已启用」。

    用户反馈「超管也提示无采集权限」——根因是三种原因被混成一条 403。
    这里锁定语义：
      * 缺配置        → enabled=False + missing_config 非空 + reason 指明是部署配置
      * 组织不匹配    → enabled=False + missing_config 为空 + reason 指明组织
      * 配置齐全      → enabled=True
    并且非管理员（无 datahub:crawl:manage）仍然拿不到数据。
    """
    from app.api.v1.datahub import _sandbox_capability

    class _U:
        def __init__(self, org_id):
            self.org_id = org_id
            self.id = 1

    # --- 1) 三项配置全缺 → 部署配置问题，不是权限问题 ---
    monkeypatch.delenv('AMZ_SANDBOX_UI_RUN', raising=False)
    monkeypatch.delenv('AMZ_SQLITE_PREVIEW_PATH', raising=False)
    monkeypatch.delenv('AMZ_SQLITE_PREVIEW_ORG_ID', raising=False)
    cap = _sandbox_capability(_U(1))
    assert cap['enabled'] is False and cap['run_enabled'] is False
    assert cap['status'] == 503
    assert 'AMZ_SANDBOX_UI_RUN=1' in cap['missing_config']
    assert 'AMZ_SQLITE_PREVIEW_PATH' in cap['missing_config']
    assert 'AMZ_SQLITE_PREVIEW_ORG_ID' in cap['missing_config']
    assert '部署配置' in cap['reason'] and '权限' in cap['reason']

    # --- 2) 配置齐全但组织不匹配 → 真正的权限/授权问题 ---
    monkeypatch.setenv('AMZ_SANDBOX_UI_RUN', '1')
    monkeypatch.setenv('AMZ_SQLITE_PREVIEW_PATH', '/tmp/does-not-matter.sqlite3')
    monkeypatch.setenv('AMZ_SQLITE_PREVIEW_ORG_ID', '1')
    cap = _sandbox_capability(_U(2))
    assert cap['enabled'] is False and cap['run_enabled'] is False
    assert cap['status'] == 403
    assert cap['missing_config'] == []
    assert '组织' in cap['reason']

    # --- 3) 配置齐全且组织匹配 → 已启用 ---
    cap = _sandbox_capability(_U(1))
    assert cap['enabled'] is True and cap['run_enabled'] is True
    assert cap['status'] == 200 and cap['missing_config'] == []
    assert '已启用' in cap['reason']

    # --- 4) 只读预览可用但抓取开关未开 → 分级提示，不说「无权限」 ---
    monkeypatch.delenv('AMZ_SANDBOX_UI_RUN', raising=False)
    cap = _sandbox_capability(_U(1))
    assert cap['enabled'] is True and cap['run_enabled'] is False
    assert cap['status'] == 503
    assert cap['missing_config'] == ['AMZ_SANDBOX_UI_RUN=1']

    # --- 5) 组织 ID 非法（非数字）算配置缺失，不应抛异常 ---
    monkeypatch.setenv('AMZ_SQLITE_PREVIEW_ORG_ID', 'not-a-number')
    cap = _sandbox_capability(_U(1))
    assert cap['enabled'] is False
    assert 'AMZ_SQLITE_PREVIEW_ORG_ID' in cap['missing_config']


def test_sandbox_capability_http_semantics(client, admin_headers, second_org_headers,
                                            monkeypatch, tmp_path):
    """HTTP 层面：缺配置 → 503；组织不匹配 → 403；配置正确 → 200 且 enabled=True。

    绝不能再出现「部署配置问题返回 403」——那正是用户看到「无采集权限」的原因。
    """
    endpoint = '/api/v1/datahub/crawl-preview/amazon/run'
    payload = {'action': 'pdp', 'asin': 'B09G9FPHY6'}

    monkeypatch.delenv('AMZ_SANDBOX_UI_RUN', raising=False)
    monkeypatch.setenv('AMZ_SQLITE_PREVIEW_PATH', '/tmp/x.sqlite3')
    monkeypatch.setenv('AMZ_SQLITE_PREVIEW_ORG_ID', '1')
    resp = client.post(endpoint, headers=admin_headers, json=payload)
    assert resp.status_code == 503
    assert 'AMZ_SANDBOX_UI_RUN' in resp.json()['message']

    monkeypatch.setenv('AMZ_SANDBOX_UI_RUN', '1')
    resp = client.post(endpoint, headers=second_org_headers, json=payload)
    assert resp.status_code == 403
    assert '组织' in resp.json()['message']

    # 预览 GET 端点：缺路径配置时 enabled=False 且带上可读原因
    real_db = tmp_path / 'preview.sqlite'
    init_db(create_engine(f'sqlite:///{real_db}'))
    monkeypatch.setenv('AMZ_SQLITE_PREVIEW_PATH', str(real_db))
    monkeypatch.setenv('AMZ_SQLITE_PREVIEW_ORG_ID', '1')
    monkeypatch.delenv('AMZ_SANDBOX_UI_RUN', raising=False)
    data = client.get('/api/v1/datahub/crawl-preview/amazon', headers=admin_headers).json()['data']
    assert data['enabled'] is True          # 只读预览可用
    assert data['run_enabled'] is False     # 但抓取开关未开
    assert data['missing_config'] == ['AMZ_SANDBOX_UI_RUN=1']
    assert '权限' in data['reason']

    # 三项配置齐全 → enabled=True 且 run_enabled=True
    monkeypatch.setenv('AMZ_SANDBOX_UI_RUN', '1')
    data = client.get('/api/v1/datahub/crawl-preview/amazon', headers=admin_headers).json()['data']
    assert data['enabled'] is True and data['run_enabled'] is True
    assert data['missing_config'] == []
