# 警告：本爬虫仅用于本地技术调研学习
# 亚马逊robots.txt和用户协议禁止未经许可批量采集，禁止商用、线上对外服务
# 高频请求会触发风控、IP封禁
"""将已取得的公开页观测导入指定数据集，不执行抓取或自动更新统一商品资产。"""
from datetime import datetime, timedelta, timezone
import hashlib
import re
import uuid
from urllib.parse import urlsplit

from jose import jwt, JWTError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.datahub import (DataPool, DataSource, DataPlatform, DataCountry, Dataset,
                                ImportTask, RawDataAsset, StdRecord, DataLineage)
from app.services.datahub_service import add_version


def issue_result_token(org_id: int, user_id: int, action: str, source_url: str, items: list) -> str:
    settings = get_settings()
    if not isinstance(items, list): items = []
    # Import only needs normalized fields; large image/specification lists do not belong in the signed token.
    keys = {'asin','title','brand','price','current_price','currency','currency_source','price_raw',
            'buybox_seller_name','seller','rating','review_count','purchase_badge_last_month',
            'monthly_purchase_signal','date_first_available','is_fba','fulfillment_text','image_url','url',
            'snapshot_date','snapshot_updated_at','parse_method'}
    items = [{k: v for k, v in item.items() if k in keys} for item in items[:100] if isinstance(item, dict)]
    payload = {'type': 'amazon_observation', 'org': org_id, 'user': user_id, 'action': action,
               'source_url': source_url, 'items': items[:100],
               'collected_at': datetime.now(timezone.utc).isoformat(),
               'exp': datetime.now(timezone.utc) + timedelta(minutes=30)}
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def _eligible(db: Session, org: int, dataset_id: int | None = None, *, lock: bool = False):
    query = (db.query(Dataset, DataSource, DataPool, DataPlatform)
             .join(DataPool, DataPool.id == Dataset.data_pool_id)
             .join(DataSource, DataSource.id == Dataset.source_id)
             .join(DataPlatform, DataPlatform.id == DataSource.platform_id)
             .filter(Dataset.org_id == org, DataPool.org_id == org, DataSource.org_id == org,
                     DataPlatform.org_id == org, DataPool.pool_type == 'OUTSIDE',
                     DataPool.is_active.is_(True), Dataset.is_test_data.is_(False),
                     DataSource.status == 'ACTIVE', DataSource.access_method == 'COMPLIANT_CRAWL',
                     DataSource.license_note.isnot(None), DataPlatform.is_active.is_(True)))
    if dataset_id is not None: query = query.filter(Dataset.id == dataset_id)
    if lock: query = query.with_for_update()
    rows = query.all()
    # Explicit Amazon source association is required; don't treat a generic public web source as Amazon.
    return [row for row in rows if row[1].pool_id == row[2].id and
            row[0].platform_id == row[1].platform_id and
            (row[3].code.upper().startswith(('AMAZON', 'AMZ'))) and
            bool((row[1].license_note or '').strip())]


def list_targets(db: Session, org: int):
    return [{'id': ds.id, 'name': ds.dataset_name, 'code': ds.dataset_code,
             'source': src.name, 'license_note': src.license_note}
            for ds, src, pool, platform in _eligible(db, org)]


def _blocked_reasons(ds, src, pool, platform) -> list[str]:
    """说明某个数据集为什么不能作为正式导入目标；只陈述事实，不替用户填写许可。"""
    reasons: list[str] = []
    if ds.is_test_data:
        reasons.append('标记为测试数据，正式导入只接受正式数据集')
    if pool is None:
        reasons.append('所属数据池不存在或不属于本组织')
    else:
        if pool.pool_type != 'OUTSIDE':
            reasons.append(f'不属于国外数据池（当前：{pool.name}）')
        if not pool.is_active:
            reasons.append('所属国外数据池已停用')
    if src is None:
        reasons.append('未关联数据源')
    else:
        if src.org_id != ds.org_id:
            reasons.append('数据源不属于本组织')
        if pool is not None and src.pool_id != pool.id:
            reasons.append('数据源未绑定该国外数据池')
        if src.status != 'ACTIVE':
            reasons.append(f'数据源状态为 {src.status}，需为 ACTIVE')
        if src.access_method != 'COMPLIANT_CRAWL':
            reasons.append(f'数据源接入方式为 {src.access_method}，需为 COMPLIANT_CRAWL')
        if not (src.license_note or '').strip():
            reasons.append('数据源缺少许可说明，需填写真实合规依据')
    if platform is None:
        reasons.append('未关联平台')
    else:
        if not platform.is_active:
            reasons.append('平台已停用')
        if not platform.code.upper().startswith(('AMAZON', 'AMZ')):
            reasons.append(f'平台 {platform.code} 不是 Amazon')
        if src is not None and src.platform_id != platform.id:
            reasons.append('数据集平台与数据源平台不一致')
    if not reasons:
        reasons.append('未通过正式导入目标校验，请检查数据池、数据源与平台关联')
    return reasons


def evaluate_targets(db: Session, org: int) -> dict:
    """可导入目标 + 每个不可选数据集的具体原因。

    可选集合严格来自 `_eligible`（与真正写入时的校验完全一致），这里只补充说明信息。
    """
    eligible = {t['id']: t for t in list_targets(db, org)}
    targets, blocked = [], []
    for ds in db.query(Dataset).filter(Dataset.org_id == org).order_by(Dataset.id).all():
        if ds.id in eligible:
            targets.append(eligible[ds.id])
            continue
        pool = db.query(DataPool).filter(DataPool.id == ds.data_pool_id).first()
        src = db.query(DataSource).filter(DataSource.id == ds.source_id).first() if ds.source_id else None
        platform = db.query(DataPlatform).filter(DataPlatform.id == ds.platform_id).first() if ds.platform_id else None
        blocked.append({'id': ds.id, 'name': ds.dataset_name, 'code': ds.dataset_code,
                        'reasons': _blocked_reasons(ds, src, pool, platform)})
    return {'targets': targets, 'blocked': blocked}


def import_observations(db: Session, user, dataset_id: int, token: str, asins: list[str]):
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except JWTError:
        raise ValueError('采集结果已过期或无效，请重新获取')
    if payload.get('type') != 'amazon_observation' or payload.get('org') != user.org_id or payload.get('user') != user.id:
        raise ValueError('采集结果不属于当前账号')
    targets = _eligible(db, user.org_id, dataset_id, lock=True)
    if not targets: raise ValueError('目标数据集不是本组织已配置许可的正式 Amazon 国外采集数据集')
    dataset, source, pool, platform = targets[0]
    chosen = set(asins)
    if not chosen or len(chosen) > 100 or any(not re.fullmatch(r'[A-Z0-9]{10}', x) for x in chosen):
        raise ValueError('请选择 1 至 100 条有效 ASIN')
    items = payload.get('items')
    if not isinstance(items, list): raise ValueError('采集结果格式无效')
    by_asin = {x.get('asin'): x for x in items if isinstance(x, dict) and x.get('asin') in chosen}
    if set(by_asin) != chosen: raise ValueError('所选 ASIN 不在本次采集结果中')
    collected = datetime.fromisoformat(payload['collected_at'])
    batch_no = 'AMZ-' + uuid.uuid4().hex[:20]
    task = ImportTask(org_id=user.org_id, batch_no=batch_no, dataset_id=dataset.id,
                      data_source_id=source.id, pool_id=pool.id, import_type='CRAWL',
                      status='COMMITTED', total_rows=len(chosen), started_at=collected,
                      finished_at=datetime.now(timezone.utc), created_by=user.id)
    db.add(task); db.flush()
    raw = RawDataAsset(org_id=user.org_id, asset_type='API_RESPONSE', pool_id=pool.id,
                       source_id=source.id, dataset_id=dataset.id, import_task_id=task.id,
                       captured_at=collected, source_url=payload['source_url'][:500],
                       payload_meta={'adapter':'amazon_sandbox_curl_cffi','action':payload['action'],
                                     'note':'仅保存解析观测，不包含原始 HTML'},
                       row_count=len(chosen), is_test_data=False, created_by=user.id)
    db.add(raw); db.flush()
    country = db.query(DataCountry).filter(DataCountry.id == source.country_id,
                                            DataCountry.org_id == user.org_id).first() if source.country_id else None
    added, duplicate, missing = 0, 0, 0
    for asin in sorted(chosen):
        item = by_asin[asin]
        if not item.get('title'):
            missing += 1; continue
        day = item.get('snapshot_date') or collected.date().isoformat()
        key = 'AMZOBS:' + hashlib.sha256(f'{dataset.id}:{asin}:{day}'.encode()).hexdigest()
        if db.query(StdRecord.id).filter(StdRecord.org_id == user.org_id,
                                         StdRecord.dataset_id == dataset.id,
                                         StdRecord.dedupe_key == key).first():
            duplicate += 1; continue
        observed_url = item.get('url')
        parsed_url = urlsplit(observed_url or '')
        if parsed_url.scheme != 'https' or parsed_url.hostname not in ('www.amazon.com', 'amazon.com'):
            observed_url = payload['source_url']
        values = {'asin': asin, 'external_id': asin, 'title': item.get('title'),
                  'brand': item.get('brand'), 'price': item.get('current_price', item.get('price')),
                  'currency': item.get('currency'), 'currency_source': item.get('currency_source'), 'price_raw': item.get('price_raw'),
                  'seller': item.get('buybox_seller_name', item.get('seller')),
                  'rating': item.get('rating'), 'review_count': item.get('review_count'),
                  'purchase_badge_last_month': item.get('purchase_badge_last_month'),
                  'monthly_purchase_lower_bound': (item.get('monthly_purchase_signal') or {}).get('lower_bound'),
                  'monthly_purchase_window': (item.get('monthly_purchase_signal') or {}).get('window'),
                  'total_sales': None, 'date_first_available': item.get('date_first_available'),
                  'is_fba': item.get('is_fba'), 'fulfillment_text': item.get('fulfillment_text'),
                  'image_url': item.get('image_url'), 'url': observed_url,
                  'snapshot_date': day, 'snapshot_updated_at': item.get('snapshot_updated_at'), 'source': payload['action'], 'parse_method': item.get('parse_method')}
        rec = StdRecord(org_id=user.org_id, dataset_id=dataset.id, import_task_id=task.id,
                        raw_asset_id=raw.id, row_no=added + 1, status='STANDARDIZED',
                        std_fields=values, dedupe_key=key, pool_id=pool.id,
                        country_code=country.code if country else None, platform_code=platform.code,
                        access_method='COMPLIANT_CRAWL', is_test_data=False,
                        quality_flags={'missing_fields':[k for k, v in values.items() if v is None],
                                       'currency_unconfirmed':values['currency'] is None}, created_by=user.id)
        db.add(rec); db.flush()
        lineage = DataLineage(org_id=user.org_id, entity_type='STD_RECORD', entity_id=rec.id,
                              dataset_id=dataset.id, dataset_version=(dataset.dataset_version or 0) + 1,
                              source_id=source.id, import_task_id=task.id, raw_asset_id=raw.id,
                              pool_code=pool.code, country_code=country.code if country else None,
                              platform_code=platform.code, access_method='COMPLIANT_CRAWL',
                              collected_at=collected,
                              chain=[{'step':'crawl','url':observed_url,'action':payload['action'],
                                      'parse_method':values['parse_method']}], created_by=user.id)
        db.add(lineage); db.flush(); rec.lineage_id = lineage.id; added += 1
    task.success_rows = added; task.duplicate_rows = duplicate; task.failed_rows = missing
    task.status = 'COMMITTED' if not missing else 'PARTIAL'
    task.report = {'imported':added, 'duplicate':duplicate, 'missing_title':missing,
                   'unified_assets_updated':False}
    if added:
        dataset.row_count = (dataset.row_count or 0) + added
        add_version(db, dataset, import_task_id=task.id, row_count=added,
                    schema_version=dataset.schema_version, note='Amazon 公开页观测导入',
                    change={'import_task_id':task.id,'rows':added})
    db.flush()
    return {'imported':added, 'duplicate':duplicate, 'missing_title':missing,
            'batch_no':batch_no, 'dataset_id':dataset.id, 'unified_assets_updated':False}
