"""为「真实公开站点采集」准备一套演示用的目录与任务（幂等，可重复执行）。

做的事：
1. 补一个国家 GB（英国）——价格用 GBP，和现有 USD/CNY 数据分开；
2. 建数据源 `SRC-BOOKS-UK`（公开页面采集，可信度 0.55，不进业务默认视图）；
3. 建数据集 `DS-BOOKS-UK`（access_scope=ORG，is_test_data=1，标注为演示源）；
4. 建采集任务「books.toscrape.com 公开页采集」（respect_robots=1 + 合规说明）。

跑完把输出的 `task_id` 交给爬虫回传：

    python -m scripts.seed_crawl_demo
    python -m scripts.crawlers.runner --target books --pages 2 --limit 10 \
        --post http://127.0.0.1:8002 --task-id <task_id>
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.infrastructure.database.session import new_session  # noqa: E402
from app.models.datahub import (  # noqa: E402
    CrawlTask, DataCountry, DataPlatform, DataPool, DataRegion, DataSource, Dataset,
)
from app.models.user import User  # noqa: E402

SOURCE_CODE = "SRC-BOOKS-UK"
DATASET_CODE = "DS-BOOKS-UK"
TASK_NAME = "books.toscrape.com 公开页采集（演示源）"
COMPLIANCE = ("公开演示站点，站点自述供爬虫练习；robots.txt 404 按 RFC 9309 视为允许；"
              "限速 ≥2s、单并发、不绕过任何校验；仅采集书名/价格/库存/类目等公开字段")


def _get_or_create(db, model, *, lookup: dict, create: dict):
    """按 lookup 查，查不到用 create（含 NOT NULL 列）建，避免「先建后补字段」触发非空约束。"""
    row = db.query(model).filter_by(**lookup).first()
    if row:
        return row, False
    row = model(**lookup, **create)
    db.add(row)
    db.flush()
    return row, True


def main() -> int:
    db = new_session()   # 双库模式下按表归属路由（dh_* 落 MySQL）
    try:
        admin = db.query(User).filter(User.username == "admin").first()
        if not admin:
            raise SystemExit("找不到 admin 用户，请先跑 scripts.seed")
        org = admin.org_id

        region = db.query(DataRegion).filter(DataRegion.org_id == org, DataRegion.code == "EU").first() \
            or db.query(DataRegion).filter(DataRegion.org_id == org).first()
        country, c_new = _get_or_create(
            db, DataCountry, lookup={"org_id": org, "code": "GB"},
            create={"name": "英国", "currency": "GBP", "region_id": region.id if region else None,
                    "market_site": "amazon.co.uk / books.toscrape.com"})
        platform = db.query(DataPlatform).filter(DataPlatform.org_id == org,
                                                 DataPlatform.code == "PUBLIC_WEB").first()
        pool = db.query(DataPool).filter(DataPool.org_id == org, DataPool.code == "OUTSIDE").first()

        source, s_new = _get_or_create(
            db, DataSource, lookup={"org_id": org, "code": SOURCE_CODE},
            create={"name": "books.toscrape.com 公开页", "pool_id": pool.id,
                    "region_id": region.id if region else None, "country_id": country.id,
                    "platform_id": platform.id if platform else None,
                    "access_method": "COMPLIANT_CRAWL", "source_kind": "PUBLIC_WEB",
                    "access_scope": "ORG", "credibility": 0.55,
                    "credibility_basis": "公开站点自身标注的公开信息，非授权数据",
                    "license_note": COMPLIANCE})

        ds = db.query(Dataset).filter(Dataset.org_id == org, Dataset.dataset_code == DATASET_CODE).first()
        ds_new = False
        if not ds:
            from app.services.datahub_service import tenant_code
            ds = Dataset(org_id=org, dataset_code=DATASET_CODE,
                         dataset_name="公开站点采集示例（GB 图书）",
                         data_pool_id=pool.id, region_id=region.id if region else None,
                         country_id=country.id, platform_id=platform.id if platform else None,
                         source_id=source.id, data_type="PRODUCT", access_scope="ORG",
                         tenant_id=tenant_code(org), dataset_version=0, row_count=0,
                         dataset_description=COMPLIANCE, quality_status="UNKNOWN",
                         is_test_data=True)
            db.add(ds)
            db.flush()
            ds_new = True

        task = db.query(CrawlTask).filter(CrawlTask.org_id == org, CrawlTask.name == TASK_NAME).first()
        t_new = False
        if not task:
            task = CrawlTask(org_id=org, name=TASK_NAME,
                             target_url="https://books.toscrape.com/catalogue/page-{page}.html",
                             platform_id=platform.id if platform else None,
                             source_id=source.id, respect_robots=True,
                             login_state="PUBLIC", frequency="DAILY",
                             compliance_note=COMPLIANCE, queue_state="IDLE",
                             rate_limit_per_min=20, concurrency=1,
                             created_by=admin.id)
            db.add(task)
            db.flush()
            t_new = True

        db.commit()
        print(f"国家 GB：{'新建' if c_new else '已存在'} (id={country.id})")
        print(f"数据源 {SOURCE_CODE}：{'新建' if s_new else '已存在'} (id={source.id})")
        print(f"数据集 {DATASET_CODE}：{'新建' if ds_new else '已存在'} (id={ds.id})")
        print(f"采集任务：{'新建' if t_new else '已存在'} (id={task.id})")
        print(f"\n下一步回传：\n  python -m scripts.crawlers.runner --target books --pages 2 --limit 10 "
              f"--post http://127.0.0.1:8002 --task-id {task.id}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
