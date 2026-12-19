from app.infrastructure.database.session import SessionLocal
from app.models.datahub import Dataset, DatasetVersion


def test_pool_source_dataset_inline_and_crud(client, admin_headers, second_org_headers):
    h=admin_headers
    r=client.post('/api/v1/datahub/pools',headers=h,json={'code':'TEST_NEW_POOL','name':'test pool','pool_type':'OUTSIDE'})
    assert r.status_code==200, r.text
    pool=r.json()['data']['id']
    r=client.post('/api/v1/datahub/sources',headers=h,json={'code':'TEST_NEW_SOURCE','name':'test source','pool_id':pool,'access_method':'COMPLIANT_CRAWL','access_scope':'ORG'})
    assert r.status_code==200,r.text
    source=r.json()['data']['id']
    body={'code':'TEST_NEW_DS','name':'test dataset','data_pool_id':pool,'source_id':source,'is_test_data':True,'access_scope':'ORG'}
    r=client.post('/api/v1/datahub/datasets',headers=h,json=body)
    assert r.status_code==200,r.text
    id=r.json()['data']['dataset_id']; path=f'/api/v1/datahub/datasets/{id}'
    assert client.get(path,headers=h).status_code==200
    assert client.get(path,headers=second_org_headers).status_code==404
    assert client.post('/api/v1/datahub/datasets',headers=h,json=body).status_code==400
    r=client.put(path,headers=h,json={**body,'name':'changed'})
    assert r.status_code==200,r.text
    assert r.json()['data']['name']=='changed'
    assert client.delete(path,headers=second_org_headers).status_code==404
    assert client.delete(path,headers=h).status_code==200
    assert client.get(path,headers=h).status_code==404
    body['code']='TEST_REFERENCED_DS'
    id=client.post('/api/v1/datahub/datasets',headers=h,json=body).json()['data']['dataset_id']
    with SessionLocal() as db:
        ds=db.query(Dataset).filter(Dataset.id==id).one();ds.dataset_version=1
        db.add(DatasetVersion(org_id=ds.org_id,dataset_id=id,version=1,row_count=0,is_test_data=True));db.commit()
    assert client.delete(f'/api/v1/datahub/datasets/{id}',headers=h).status_code==409
    assert client.put(f'/api/v1/datahub/datasets/{id}',headers=h,json={**body,'is_test_data':False}).status_code==409
