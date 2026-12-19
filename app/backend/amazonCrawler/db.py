# 警告：本爬虫仅用于本地技术调研学习
# 亚马逊robots.txt和用户协议禁止未经许可批量采集，禁止商用、线上对外服务
# 高频请求会触发风控、IP封禁
"""独立 PostgreSQL 每日商品快照；只在显式 init-db 时建缺失表。"""
from __future__ import annotations
import logging
import os
from sqlalchemy import Column, Date, DateTime, Integer, Numeric, String, JSON, create_engine, func, inspect, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import declarative_base
from sqlalchemy.engine import make_url

Base = declarative_base()


class AmazonProductSnapshot(Base):
    __tablename__ = 'amazon_product_snapshot'
    asin = Column(String(10), primary_key=True)
    snapshot_date = Column(Date, primary_key=True)
    url = Column(String(1000), nullable=False)
    title = Column(String(1000), nullable=True)
    price = Column(Numeric(18, 2), nullable=True)
    currency = Column(String(10), nullable=True)
    brand = Column(String(300), nullable=True)
    availability = Column(String(500), nullable=True)
    rating = Column(Numeric(4, 2), nullable=True)
    review_count = Column(Integer, nullable=True)
    image_url = Column(String(1000), nullable=True)
    source = Column(String(16), nullable=True)
    snapshot_data = Column(JSON, nullable=True)
    field_sources = Column(JSON, nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class AmazonMonthlyPurchaseSignal(Base):
    """每个商品每个月的“近月购买提示”观测点。

    每行 = 一次公开页面观测（按月份归档），用于按月生成销量走势曲线。
    ``lower_bound`` 是页面提示给出的下限（如 “1K+ bought in past month” → 1000），
    不是精确销量，也不是卖家后台订单数。
    """
    __tablename__ = 'amazon_monthly_purchase_signal'
    asin = Column(String(10), primary_key=True)
    month = Column(String(7), primary_key=True)
    lower_bound = Column(Integer, nullable=True)
    label = Column(String(200), nullable=True)
    source = Column(String(16), nullable=True)
    url = Column(String(1000), nullable=True)
    observed_at = Column(Date, nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


def get_engine():
    url = os.getenv('AMZ_DATABASE_URL')
    if not url:
        raise ValueError('请设置 AMZ_DATABASE_URL，指向独立 PostgreSQL amz_crawler 数据库')
    parsed = make_url(url)
    if parsed.drivername.startswith('sqlite'):
        if os.getenv('AMZ_SQLITE_PREVIEW') != '1' or not parsed.database or parsed.database == ':memory:':
            raise ValueError('SQLite 仅在 AMZ_SQLITE_PREVIEW=1 且使用本地文件时允许')
    elif not parsed.drivername.startswith('postgresql'):
        raise ValueError('AMZ_DATABASE_URL 必须是 PostgreSQL；SQLite 仅供显式启用的沙箱预览')
    return create_engine(url, pool_pre_ping=True)


def init_db(engine):
    # 只创建缺失表，不修改、删除或迁移已有表。
    Base.metadata.create_all(engine)


def upsert_snapshot(engine, data: dict):
    values = {c.name: data.get(c.name) for c in AmazonProductSnapshot.__table__.columns
              if c.name not in ('updated_at', 'source', 'snapshot_data', 'field_sources')}
    if engine.dialect.name == 'postgresql':
        insert = pg_insert
    elif engine.dialect.name == 'sqlite':
        insert = sqlite_insert
    else:
        raise ValueError('不支持的数据库类型')
    stmt = insert(AmazonProductSnapshot).values(**values)
    update = {k: getattr(stmt.excluded, k) for k in values if k not in ('asin', 'snapshot_date')}
    update['updated_at'] = func.now()
    stmt = stmt.on_conflict_do_update(index_elements=['asin', 'snapshot_date'], set_=update)
    with engine.begin() as conn:
        conn.execute(stmt)


def upsert_monthly_signal(engine, asin: str, month: str, lower_bound, label, source, url, observed_at):
    """写入/更新某商品某个月的购买提示观测点（同月取最新一次观测）。"""
    table = AmazonMonthlyPurchaseSignal.__table__
    # 表可能尚未创建（例如旧沙箱库），只补建缺失表，不动已有数据。
    table.create(engine, checkfirst=True)
    values = {'asin': asin, 'month': month, 'lower_bound': lower_bound, 'label': label,
              'source': source, 'url': url, 'observed_at': observed_at, 'updated_at': func.now()}
    if engine.dialect.name == 'postgresql':
        insert = pg_insert
    elif engine.dialect.name == 'sqlite':
        insert = sqlite_insert
    else:
        raise ValueError('不支持的数据库类型')
    stmt = insert(table).values(**values)
    update = {k: getattr(stmt.excluded, k) for k in ('lower_bound', 'label', 'source', 'url', 'observed_at')}
    update['updated_at'] = func.now()
    stmt = stmt.on_conflict_do_update(index_elements=['asin', 'month'], set_=update)
    with engine.begin() as conn:
        conn.execute(stmt)


def migrate_snapshot_schema(engine):
    """显式、增量迁移；不删除旧列和数据。迁移前应备份数据库。"""
    if engine.dialect.name not in ('sqlite', 'postgresql'):
        raise ValueError('只支持 SQLite 和 PostgreSQL')
    if not inspect(engine).has_table('amazon_product_snapshot'):
        init_db(engine)
        return
    columns = {c['name'] for c in inspect(engine).get_columns('amazon_product_snapshot')}
    additions = {'source': 'VARCHAR(16)', 'snapshot_data': 'JSON', 'field_sources': 'JSON'}
    with engine.begin() as conn:
        for name, datatype in additions.items():
            if name not in columns:
                conn.execute(text(f'ALTER TABLE amazon_product_snapshot ADD COLUMN {name} {datatype}'))
    # 月度购买提示观测表：只补建缺失表，不动已有数据。
    AmazonMonthlyPurchaseSignal.__table__.create(engine, checkfirst=True)


def upsert_merged_snapshot(engine, asin, snapshot_date, contributions):
    """同日逐字段合并；None 不覆盖，offers > pdp > search，来源单独留痕。"""
    import hashlib
    rank = {'search': 1, 'pdp': 2, 'offers': 3}
    required = {'source', 'snapshot_data', 'field_sources'}
    if not required.issubset({c['name'] for c in inspect(engine).get_columns('amazon_product_snapshot')}):
        raise ValueError('快照表尚未迁移；请先备份并显式执行 migrate-db')
    table = AmazonProductSnapshot.__table__
    with engine.connect() as conn:
        if engine.dialect.name == 'sqlite': conn.exec_driver_sql('BEGIN IMMEDIATE')
        else:
            conn.begin()
            key = int.from_bytes(hashlib.sha256(f'{asin}:{snapshot_date}'.encode()).digest()[:8], 'big', signed=True)
            conn.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': key})
        try:
            existing = conn.execute(select(table).where(table.c.asin == asin, table.c.snapshot_date == snapshot_date)).mappings().first()
            values = dict(existing['snapshot_data'] or {}) if existing else {}
            origins = dict(existing['field_sources'] or {}) if existing else {}
            if existing and not existing['snapshot_data']:
                for new, old in [('title','title'), ('brand','brand'), ('current_price','price'),
                                 ('main_image','image_url'), ('rating','rating'), ('review_count','review_count'),
                                 ('availability_text','availability'), ('currency','currency')]:
                    v = existing[old]
                    if v is not None:
                        values[new] = float(v) if old in ('price','rating') else v
                        origins[new] = 'pdp'
            # Preserve an existing explicitly stored currency on legacy snapshots.
            if existing and existing['currency'] and values.get('current_price') is not None and 'currency' not in values:
                values['currency'] = existing['currency']
                origins['currency'] = origins.get('current_price', 'pdp')
            for source, data in contributions:
                if source not in rank: raise ValueError('非法来源')
                # A newer price must not inherit currency/raw text from a different observation.
                if data.get('current_price') is not None and rank[source] >= rank.get(origins.get('current_price'), 0):
                    if (values.get('current_price') != data['current_price'] or origins.get('current_price') != source):
                        for metadata in ('currency', 'currency_source', 'price_raw'):
                            values.pop(metadata, None); origins.pop(metadata, None)
                for key, value in data.items():
                    if key in ('currency', 'currency_source', 'price_raw') and (data.get('current_price') is None or rank[source] < rank.get(origins.get('current_price'), 0)):
                        continue
                    if key in ('asin', 'parse_method') or value is None: continue
                    if rank[source] >= rank.get(origins.get(key), 0):
                        values[key] = value; origins[key] = source
                if data.get('parse_method') in ('jsonld', 'xpath') and rank[source] >= rank.get(origins.get('parse_method'), 0):
                    values['parse_method'] = data['parse_method']; origins['parse_method'] = source
            best = max(origins.values(), key=lambda x: rank.get(x, 0), default=None)
            update = {'snapshot_data': values, 'field_sources': origins, 'source': best,
                      'updated_at': func.now()}
            for new, old in [('title','title'), ('brand','brand'), ('current_price','price'),
                             ('main_image','image_url'), ('rating','rating'), ('review_count','review_count'),
                             ('availability_text','availability'), ('currency','currency')]:
                if new in values: update[old] = values[new]
            update['currency'] = values.get('currency')
            if existing:
                conn.execute(table.update().where(table.c.asin == asin, table.c.snapshot_date == snapshot_date).values(**update))
            else:
                conn.execute(table.insert().values(asin=asin, snapshot_date=snapshot_date,
                    url=f'https://www.amazon.com/dp/{asin}', **update))
            conn.commit()
            # 月度购买提示单独归档：每个商品每月一个观测点，用于按月销量走势曲线。
            # 快照已落库，这里失败只影响走势图，不得让整次采集失败。
            badge = values.get('purchase_badge_last_month')
            if badge:
                try:
                    try:
                        from .parser import parse_monthly_purchase_signal
                    except ImportError:
                        from parser import parse_monthly_purchase_signal
                    signal = parse_monthly_purchase_signal(badge)
                    if signal and signal.get('lower_bound') is not None:
                        upsert_monthly_signal(engine, asin, snapshot_date.strftime('%Y-%m'),
                                              signal['lower_bound'], signal['label'],
                                              origins.get('purchase_badge_last_month') or best,
                                              f'https://www.amazon.com/dp/{asin}', snapshot_date)
                    else:
                        logging.getLogger('amazonCrawler').warning(
                            'asin=%s 月度购买提示无法结构化，仅保留原文', asin)
                except Exception as exc:
                    logging.getLogger('amazonCrawler').warning(
                        'asin=%s 月度销量观测写入失败（快照已保存）: %s', asin, type(exc).__name__)
            return {'asin': asin, 'snapshot_date': snapshot_date.isoformat(), 'source': best,
                    'data': values, 'field_sources': origins}
        except Exception:
            conn.rollback()
            raise
