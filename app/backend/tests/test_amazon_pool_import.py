from app.infrastructure.database.session import SessionLocal
from app.models.datahub import DataPool, DataPlatform, DataSource, Dataset, StdRecord, UnifiedProduct
from app.services.amazon_pool_import import issue_result_token


def test_formal_import_rights_idempotence_and_isolation(client, admin_headers, second_org_headers):
    user = client.get('/api/v1/auth/me', headers=admin_headers).json()['data']
    org, uid = user['org_id'], user['id']
    with SessionLocal() as db:
        pool = DataPool(org_id=org, code='TEST_AMZ_POOL', name='test pool', pool_type='OUTSIDE')
        platform = DataPlatform(org_id=org, code='AMAZON_TEST', name='Amazon test')
        db.add_all([pool,platform]); db.flush()
        source = DataSource(org_id=org, code='TEST_AUTH_AMAZON', name='Authorized test source',
                            pool_id=pool.id, platform_id=platform.id, access_method='COMPLIANT_CRAWL',
                            license_note='Test-only fictional permission')
        db.add(source); db.flush()
        dataset = Dataset(org_id=org, dataset_code='TEST_AUTH_DATASET', dataset_name='Authorized test',
                          data_pool_id=pool.id, source_id=source.id, platform_id=platform.id,
                          is_test_data=False, row_count=0)
        db.add(dataset); db.commit(); dsid = dataset.id
    item = {'asin':'B09G9FPHY6', 'title':'Test fixture item', 'brand':None, 'price':'5.23',
            'price_raw':'$5.23', 'currency':None, 'rating':'4.3', 'review_count':12,
            'purchase_badge_last_month':'1K+ bought in past month', 'date_first_available':'January 2, 2020',
            'is_fba':True, 'fulfillment_text':'Amazon.com',
            'image_url':'https://m.media-amazon.com/test.jpg', 'snapshot_date':'2025-01-01',
            'parse_method':'xpath', 'url':'https://www.amazon.com/dp/B09G9FPHY6'}
    token = issue_result_token(org, uid, 'search', 'https://www.amazon.com/s?k=test', [item])
    endpoint = '/api/v1/datahub/crawl-preview/amazon/import'
    body = {'dataset_id':dsid, 'token':token, 'asins':['B09G9FPHY6'], 'rights_confirmed':True}
    assert client.post(endpoint, headers=second_org_headers, json=body).status_code == 403
    assert client.post(endpoint, headers=admin_headers, json={**body, 'rights_confirmed':False}).status_code == 400
    assert client.post(endpoint, headers=admin_headers, json={**body, 'asins':['B09G9FPHY7']}).status_code == 400
    targets = client.get('/api/v1/datahub/crawl-preview/amazon/import-targets', headers=admin_headers).json()['data']
    assert any(t['id'] == dsid for t in targets['targets'])
    first = client.post(endpoint, headers=admin_headers, json=body)
    assert first.status_code == 200, first.text
    assert first.json()['data']['imported'] == 1
    obs = client.get(f'/api/v1/datahub/crawl-preview/amazon/observations/{dsid}', headers=admin_headers)
    assert obs.status_code == 200 and obs.json()['data'][0]['asin'] == 'B09G9FPHY6'
    assert client.get(f'/api/v1/datahub/crawl-preview/amazon/observations/{dsid}', headers=second_org_headers).status_code == 403
    second = client.post(endpoint, headers=admin_headers, json=body)
    assert second.status_code == 200 and second.json()['data']['duplicate'] == 1
    with SessionLocal() as db:
        records = db.query(StdRecord).filter(StdRecord.dataset_id == dsid).all()
        assert len(records) == 1 and records[0].std_fields['price'] == '5.23'
        assert records[0].std_fields['currency'] is None and records[0].is_test_data is False
        assert records[0].std_fields['purchase_badge_last_month'] == '1K+ bought in past month'
        assert records[0].std_fields['total_sales'] is None and records[0].std_fields['is_fba'] is True
        assert records[0].lineage_id and records[0].import_task_id
        assert db.query(Dataset).filter(Dataset.id == dsid).one().row_count == 1
        assert db.query(UnifiedProduct).filter(UnifiedProduct.dataset_id == dsid).count() == 0


def test_import_targets_report_blocked_reasons(client, admin_headers):
    """不可选的数据集必须给出具体原因，且不得混入可选项。"""
    user = client.get('/api/v1/auth/me', headers=admin_headers).json()['data']
    org, uid = user['org_id'], user['id']
    with SessionLocal() as db:
        pool = DataPool(org_id=org, code='TEST_BLOCK_POOL', name='blocked pool', pool_type='OUTSIDE')
        platform = DataPlatform(org_id=org, code='AMAZON_BLOCK', name='Amazon blocked')
        db.add_all([pool, platform]); db.flush()
        no_license = DataSource(org_id=org, code='TEST_BLOCK_SRC', name='no license source',
                                pool_id=pool.id, platform_id=platform.id, access_method='COMPLIANT_CRAWL',
                                license_note=None)
        db.add(no_license); db.flush()
        test_ds = Dataset(org_id=org, dataset_code='TEST_BLOCK_TESTDATA', dataset_name='test dataset',
                          data_pool_id=pool.id, source_id=no_license.id, platform_id=platform.id,
                          is_test_data=True, row_count=0)
        db.add(test_ds); db.commit(); test_id = test_ds.id
    payload = client.get('/api/v1/datahub/crawl-preview/amazon/import-targets', headers=admin_headers).json()['data']
    assert 'targets' in payload and 'blocked' in payload
    assert not any(t['id'] == test_id for t in payload['targets'])
    blocked = [b for b in payload['blocked'] if b['id'] == test_id]
    assert blocked, payload['blocked']
    reasons = ' '.join(blocked[0]['reasons'])
    assert '测试数据' in reasons and '许可说明' in reasons
