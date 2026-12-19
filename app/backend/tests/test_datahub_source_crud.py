from app.infrastructure.database.session import SessionLocal
from app.models.datahub import DataPool, DataPlatform, Dataset


def test_source_crud_scoping_and_reference_guard(client, admin_headers, second_org_headers):
    me=client.get('/api/v1/auth/me',headers=admin_headers).json()['data']
    with SessionLocal() as db:
        pool=DataPool(org_id=me['org_id'],code='TEST_CRUD_POOL',name='Test',pool_type='OUTSIDE')
        platform=DataPlatform(org_id=me['org_id'],code='AMAZON_CRUD',name='Amazon')
        db.add_all([pool,platform]);db.commit();pid,platform_id=pool.id,platform.id
    body={'code':'TEST_CRUD_SRC','name':'Before','pool_id':pid,'platform_id':platform_id,
          'access_method':'COMPLIANT_CRAWL','access_scope':'ORG','credibility':0.7}
    created=client.post('/api/v1/datahub/sources',headers=admin_headers,json=body)
    assert created.status_code==200, created.text
    id=created.json()['data']['id'];path=f'/api/v1/datahub/sources/{id}'
    assert client.get(path,headers=admin_headers).json()['data']['name']=='Before'
    assert client.get(path,headers=second_org_headers).status_code==404
    assert client.put(path,headers=second_org_headers,json={**body,'name':'Other'}).status_code in (400,404)
    updated=client.put(path,headers=admin_headers,json={**body,'name':'After','license_note':'Test permission','status':'ACTIVE'})
    assert updated.status_code==200,updated.text
    assert updated.json()['data']['name']=='After' and updated.json()['data']['license_note']=='Test permission'
    with SessionLocal() as db:
        ds=Dataset(org_id=me['org_id'], dataset_code='TEST_CRUD_DATASET', dataset_name='test', data_pool_id=pid,
                   source_id=id,platform_id=platform_id,is_test_data=False)
        db.add(ds);db.commit()
    targets=client.get('/api/v1/datahub/crawl-preview/amazon/import-targets',headers=admin_headers).json()['data']
    assert any(x['code']=='TEST_CRUD_DATASET' for x in targets['targets'])
    assert client.put(path,headers=admin_headers,json={**body,'access_method':'FILE_CSV'}).status_code==409
    assert client.delete(path,headers=admin_headers).status_code==409
    another=client.post('/api/v1/datahub/sources',headers=admin_headers,json={**body,'code':'TEST_DELETE_SRC'}).json()['data']['id']
    r=client.delete(f'/api/v1/datahub/sources/{another}',headers=admin_headers)
    assert r.status_code==200,r.text
    assert client.get(f'/api/v1/datahub/sources/{another}',headers=admin_headers).status_code==404
