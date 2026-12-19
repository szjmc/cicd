"""数据中心演示数据 + 验收场景种子（幂等）。

用法：
    cd backend
    PYTHONPATH=. python -m scripts.seed_datahub            # 幂等，已存在则跳过
    PYTHONPATH=. python -m scripts.seed_datahub --force    # 先清空 dh_* 再重建

内容严格对应需求 §3~§10 的十个验收场景：
1. 企业内部 Excel 导入 → 出导入报告（含 1 行脏数据进异常区）
2. Amazon US 数据进「国外池」并带国家/站点归属
3. 1688 报价进「国内池」
4. Amazon 连接器授权检查 → 授权后才同步
5. 网页采集保留原值/来源/采集时间
6. 同一商品从 API + Excel + 采集三路进入 → 识别重复、各留原始记录
7. 只有平台 ID / GTIN 充分匹配才自动建立同款；标题相似只给提示
8. 清洗失败进异常区，人工修正后重跑
9. 企业数据集默认 PRIVATE，仅授权租户可见
10. 选品/研发通过统一数据服务调用并留痕

所有数据 `is_test_data=True`，并在名称里标注「演示」。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.infrastructure.database.session import new_session
from app.models.datahub import (
    CrawlRecord, CrawlTask, DataConnector, DataCountry, DataLineage, DataPermission, DataPlatform,
    DataPool, DataQualityReport, DataRegion, DataSource, Dataset, DatasetVersion, ImportError,
    ImportMapping, ImportTask, ProductIdentity, ProductSourceMapping, RawDataAsset, StdRecord,
    SyncTask, UnifiedProduct,
)
from app.models.user import Organization, User
from app.services import datahub_service as svc

FIXTURES = Path(__file__).resolve().parent.parent / "seed" / "datahub"

POOLS = [
    {"code": "OUTSIDE", "name": "国外数据池（演示）", "pool_type": "OUTSIDE",
     "description": "北美/欧洲/亚太/其他，按国家、站点、平台、类目、来源筛选", "access_scope": "ORG"},
    {"code": "DOMESTIC", "name": "国内数据池（演示）", "pool_type": "DOMESTIC",
     "description": "国内电商、1688 供应链、国内供应商报价、企业内部商品与采购数据", "access_scope": "ORG"},
]

REGIONS = [
    {"code": "NA", "name": "北美"}, {"code": "EU", "name": "欧洲"},
    {"code": "APAC", "name": "亚太"}, {"code": "OTHER", "name": "其他"},
]

COUNTRIES = [
    {"code": "US", "name": "美国", "region": "NA", "currency": "USD", "market_site": "amazon.com"},
    {"code": "DE", "name": "德国", "region": "EU", "currency": "EUR", "market_site": "amazon.de"},
    {"code": "JP", "name": "日本", "region": "APAC", "currency": "JPY", "market_site": "amazon.co.jp"},
    {"code": "CN", "name": "中国", "region": "APAC", "currency": "CNY", "market_site": "1688.com"},
]

PLATFORMS = [
    {"code": "AMAZON_US", "name": "Amazon US", "platform_type": "MARKETPLACE",
     "homepage": "https://www.amazon.com", "api_capability": "PARTNER_ONLY",
     "api_note": "SP-API 需卖家授权（LWA + 角色范围），未授权不可同步"},
    {"code": "AMAZON_DE", "name": "Amazon DE", "platform_type": "MARKETPLACE",
     "homepage": "https://www.amazon.de", "api_capability": "PARTNER_ONLY",
     "api_note": "同 SP-API，欧洲站另需 VAT 关联"},
    {"code": "ALIBABA_1688", "name": "1688", "platform_type": "SUPPLY",
     "homepage": "https://www.1688.com", "api_capability": "PARTNER_ONLY",
     "api_note": "开放平台需企业资质；报价单以文件导入为主"},
    {"code": "WALMART_US", "name": "Walmart US", "platform_type": "MARKETPLACE",
     "homepage": "https://www.walmart.com", "api_capability": "NONE",
     "api_note": "本组织未取得开放能力：页面必须显示「未开放」，不得显示为已实现"},
    {"code": "PUBLIC_WEB", "name": "公开商品页", "platform_type": "SOCIAL",
     "homepage": None, "api_capability": "NONE",
     "api_note": "仅按 robots 与访问条款做公开页采集，不提供 API"},
    {"code": "INTERNAL_ERP", "name": "企业内部 ERP", "platform_type": "INTERNAL",
     "homepage": None, "api_capability": "OPEN",
     "api_note": "内部库只读连接，默认禁写"},
]


def _get_or_create(db, model, org_id: int, defaults: dict | None = None, **filters):
    obj = db.query(model).filter(model.org_id == org_id, *[getattr(model, k) == v for k, v in filters.items()]).first()
    if obj:
        return obj, False
    obj = model(org_id=org_id, **{**filters, **(defaults or {})})
    db.add(obj)
    db.flush()
    return obj, True


def purge(db, org_id: int) -> None:
    # 严格按「子表 → 父表」删除（MySQL 会因 1451 拒绝删父行）
    for model in (CrawlRecord, SyncTask, ProductSourceMapping, UnifiedProduct, StdRecord,
                  DataQualityReport, DataLineage, RawDataAsset, CrawlTask,
                  ImportError, ImportMapping, ImportTask, DataPermission, DatasetVersion,
                  Dataset, DataConnector, ProductIdentity, DataSource,
                  DataPlatform, DataCountry, DataRegion, DataPool):
        db.query(model).filter(model.org_id == org_id).delete(synchronize_session=False)
    db.flush()


def build(db, org_id: int, user: User, force: bool = False) -> dict:
    if force:
        purge(db, org_id)

    pools = {}
    for p in POOLS:
        obj, _ = _get_or_create(db, DataPool, org_id,
                                defaults={"name": p["name"], "pool_type": p["pool_type"],
                                          "description": p["description"],
                                          "access_scope": p["access_scope"],
                                          "owner": user.username},
                                code=p["code"])
        pools[p["code"]] = obj

    regions = {}
    for r in REGIONS:
        obj, _ = _get_or_create(db, DataRegion, org_id, defaults={"name": r["name"]}, code=r["code"])
        regions[r["code"]] = obj

    countries = {}
    for c in COUNTRIES:
        obj, _ = _get_or_create(db, DataCountry, org_id,
                                defaults={"name": c["name"], "region_id": regions[c["region"]].id,
                                          "currency": c["currency"], "market_site": c["market_site"]},
                                code=c["code"])
        countries[c["code"]] = obj

    platforms = {}
    for p in PLATFORMS:
        obj, _ = _get_or_create(db, DataPlatform, org_id,
                                defaults={"name": p["name"], "platform_type": p["platform_type"],
                                          "homepage": p["homepage"],
                                          "api_capability": p["api_capability"],
                                          "api_note": p["api_note"]},
                                code=p["code"])
        platforms[p["code"]] = obj

    # 数据源：池 + 地区 + 国家 + 平台 + 接入方式（五者独立）
    source_specs = [
        {"code": "SRC-AMZ-US-API", "name": "Amazon US SP-API（演示）", "pool": "OUTSIDE",
         "region": "NA", "country": "US", "platform": "AMAZON_US", "method": "PLATFORM_API",
         "credibility": 0.9, "basis": "官方接口，卖家授权范围内", "scope": "ORG"},
        {"code": "SRC-AMZ-US-WEB", "name": "Amazon US 公开商品页（演示）", "pool": "OUTSIDE",
         "region": "NA", "country": "US", "platform": "PUBLIC_WEB", "method": "COMPLIANT_CRAWL",
         "credibility": 0.6, "basis": "公开页面，遵守 robots 与访问条款", "scope": "ORG"},
        {"code": "SRC-1688-QUOTE", "name": "1688 供应商报价单（演示）", "pool": "DOMESTIC",
         "region": "APAC", "country": "CN", "platform": "ALIBABA_1688", "method": "FILE_XLSX",
         "credibility": 0.75, "basis": "供应商书面报价，需复核", "scope": "ORG"},
        {"code": "SRC-ERP-DB", "name": "企业内部 ERP 只读库（演示）", "pool": "DOMESTIC",
         "region": "APAC", "country": "CN", "platform": "INTERNAL_ERP", "method": "INTERNAL_DB",
         "credibility": 0.95, "basis": "企业内部系统权威数据", "scope": "PRIVATE",
         "kind": "INTERNAL"},
        {"code": "SRC-ERP-EXCEL", "name": "企业商品主数据 Excel（演示）", "pool": "DOMESTIC",
         "region": "APAC", "country": "CN", "platform": "INTERNAL_ERP", "method": "FILE_XLSX",
         "credibility": 0.9, "basis": "ERP 导出，含负责人与时间", "scope": "PRIVATE",
         "kind": "INTERNAL"},
        {"code": "SRC-MANUAL", "name": "人工录入补充（演示）", "pool": "DOMESTIC",
         "region": "APAC", "country": "CN", "platform": "INTERNAL_ERP", "method": "MANUAL_ENTRY",
         "credibility": 0.7, "basis": "运营人工补录，需二次核对", "scope": "ORG"},
    ]
    sources = {}
    for s in source_specs:
        obj, _ = _get_or_create(
            db, DataSource, org_id,
            defaults={"name": s["name"], "pool_id": pools[s["pool"]].id,
                      "region_id": regions[s["region"]].id,
                      "country_id": countries[s["country"]].id,
                      "platform_id": platforms[s["platform"]].id,
                      "access_method": s["method"], "source_kind": s.get("kind", "EXTERNAL"),
                      "credibility": s["credibility"], "credibility_basis": s["basis"],
                      "access_scope": s["scope"], "owner": user.username,
                      "license_note": "演示数据，不代表真实商业授权"},
            code=s["code"])
        sources[s["code"]] = obj

    # 数据集
    dataset_specs = [
        {"code": "DS-INT-CORE", "name": "企业内部商品主数据（演示）",
         "desc": "ERP 导出的商品主数据，含内部编号、UPC、报价", "pool": "DOMESTIC",
         "region": "APAC", "country": "CN", "platform": "INTERNAL_ERP", "source": "SRC-ERP-EXCEL",
         "type": "INTERNAL", "scope": "PRIVATE", "strategy": "APPEND",
         "note": "企业内部数据，默认不跨租户开放"},
        {"code": "DS-AMZ-US-HOME", "name": "Amazon US 家居与厨房类目（演示）",
         "desc": "SP-API 同步的商品与价格观察", "pool": "OUTSIDE", "region": "NA",
         "country": "US", "platform": "AMAZON_US", "source": "SRC-AMZ-US-API",
         "type": "PRODUCT", "scope": "ORG", "strategy": "UPSERT",
         "note": "第三方平台公开数据"},
        {"code": "DS-1688-SUPPLY", "name": "1688 供应商报价（演示）",
         "desc": "供应商书面报价单，GBK 编码 CSV", "pool": "DOMESTIC", "region": "APAC",
         "country": "CN", "platform": "ALIBABA_1688", "source": "SRC-1688-QUOTE",
         "type": "SUPPLIER", "scope": "ORG", "strategy": "APPEND",
         "note": "报价按批次追加，不覆盖历史报价"},
        {"code": "DS-WEB-COMPETITOR", "name": "竞品公开页观察价（演示）",
         "desc": "公开商品页采集的价格与评分观察值", "pool": "OUTSIDE", "region": "NA",
         "country": "US", "platform": "PUBLIC_WEB", "source": "SRC-AMZ-US-WEB",
         "type": "PRICE", "scope": "ORG", "strategy": "SNAPSHOT",
         "note": "观察数据，不是真实成交销量"},
    ]
    datasets = {}
    for d in dataset_specs:
        obj = db.query(Dataset).filter(Dataset.org_id == org_id, Dataset.dataset_code == d["code"]).first()
        if not obj:
            obj = svc.create_dataset(db, org_id, user, {
                "code": d["code"], "name": d["name"], "description": d["desc"],
                "data_pool_id": pools[d["pool"]].id, "region_id": regions[d["region"]].id,
                "country_id": countries[d["country"]].id,
                "platform_id": platforms[d["platform"]].id,
                "source_id": sources[d["source"]].id, "data_type": d["type"],
                "access_scope": d["scope"], "update_strategy": d["strategy"],
                "source_note": d["note"], "is_test_data": True,
            })
        datasets[d["code"]] = obj

    # 连接器：Amazon（可授权）、Walmart（未开放能力）、内部库（只读）
    connectors = {}
    spec_c = [
        {"name": "Amazon US SP-API 连接器（演示）", "type": "PLATFORM_API",
         "platform": "AMAZON_US", "source": "SRC-AMZ-US-API", "auth": "OAUTH",
         "cred": "Atzr|demo-refresh-token-amz-us", "endpoint": "https://sellingpartnerapi-na.amazon.com",
         "scopes": ["catalog.items.read", "pricing.read"],
         "scope": {"country": "US", "category": "Home & Kitchen"}, "freq": "daily",
         "rate": 60, "adapter": "fixture"},
        {"name": "Walmart US API 连接器（演示·未开放）", "type": "PLATFORM_API",
         "platform": "WALMART_US", "source": None, "auth": "API_KEY",
         "cred": "walmart-demo-key-0001", "endpoint": "https://marketplace.walmartapis.com",
         "scopes": ["items.read"], "scope": {"country": "US"}, "freq": "daily", "rate": 30,
         "adapter": "fixture"},
        {"name": "内部 ERP MySQL 只读连接器（演示）", "type": "INTERNAL_DB",
         "platform": "INTERNAL_ERP", "source": "SRC-ERP-DB", "auth": "DB_PASSWORD",
         "cred": "erp_readonly_demo_pwd", "endpoint": "mysql://erp-readonly.internal:3306/erp",
         "scopes": ["SELECT"], "scope": {"tables": ["products", "supplier_offers"]},
         "freq": "hourly", "rate": 10, "adapter": "fixture"},
    ]
    for c in spec_c:
        obj = db.query(DataConnector).filter(DataConnector.org_id == org_id,
                                             DataConnector.name == c["name"]).first()
        if not obj:
            obj = svc.create_connector(db, org_id, user, {
                "name": c["name"], "connector_type": c["type"],
                "source_id": sources[c["source"]].id if c["source"] else None,
                "platform_id": platforms[c["platform"]].id, "auth_type": c["auth"],
                "credential": c["cred"], "endpoint": c["endpoint"], "api_scopes": c["scopes"],
                "data_scope": c["scope"], "sync_frequency": c["freq"],
                "rate_limit_per_min": c["rate"], "retry_policy": {"max_retry": 3, "adapter": c["adapter"]},
                "notes": "演示连接器；真实凭据不落库明文",
            })
        connectors[c["platform"]] = obj

    # 采集任务
    crawl = db.query(CrawlTask).filter(CrawlTask.org_id == org_id,
                                       CrawlTask.name == "公开商品页价格观察（演示）").first()
    if not crawl:
        crawl = svc.create_crawl_task(db, org_id, user, {
            "name": "公开商品页价格观察（演示）",
            "target_url": "https://shop.example.com/item/{id}",
            "url_pattern": "https://shop.example.com/item/*",
            "platform_id": platforms["PUBLIC_WEB"].id,
            "source_id": sources["SRC-AMZ-US-WEB"].id,
            "rule": {"parser": "css", "title": "h1.product-title", "price": "span.price"},
            "fields": ["title", "price", "currency", "rating"],
            "frequency": "daily", "concurrency": 1, "rate_limit_per_min": 10,
            "login_state": "PUBLIC", "respect_robots": True,
            "compliance_note": "仅采集公开页面，遵守 robots 与站点条款；不绕过验证码/登录；"
                               "保留页面原文、来源 URL 与采集时间",
        })

    db.flush()
    return {"pools": pools, "regions": regions, "countries": countries,
            "platforms": platforms, "sources": sources, "datasets": datasets,
            "connectors": connectors, "crawl": crawl}


def run_scenarios(db, org_id: int, user: User, ctx: dict) -> dict:
    """跑完十个验收场景，返回可核对的结果。"""
    out: dict = {}

    # 4) 连接器授权检查：先试同步（未授权 → BLOCKED），再授权，再同步
    amz = ctx["connectors"]["AMAZON_US"]
    pre = svc.sync_connector(db, org_id, amz.id, user)
    out["amazon_sync_before_auth"] = {"status": pre.status, "reason": pre.blocked_reason}
    svc.authorize_connector(db, org_id, amz.id, user)
    post = svc.sync_connector(db, org_id, amz.id, user)
    out["amazon_sync_after_auth"] = {"status": post.status, "pulled": post.pulled_rows,
                                     "created": post.created_rows, "skipped": post.skipped_rows,
                                     "log": post.log}

    # Walmart 未开放能力：授权必须被拒
    wm = ctx["connectors"]["WALMART_US"]
    try:
        svc.authorize_connector(db, org_id, wm.id, user)
        out["walmart_authorize"] = {"blocked": False}
    except PermissionError as exc:
        out["walmart_authorize"] = {"blocked": True, "reason": str(exc)}
    wsync = svc.sync_connector(db, org_id, wm.id, user)
    out["walmart_sync"] = {"status": wsync.status, "reason": wsync.blocked_reason}

    # 内置库只读：连接器存在但不产生写入路径
    internal = ctx["connectors"]["INTERNAL_ERP"]
    if internal.auth_status != "AUTHORIZED":
        svc.authorize_connector(db, org_id, internal.id, user)
    out["internal_db"] = {"connector": internal.name, "auth_type": internal.auth_type,
                          "endpoint": internal.endpoint, "mode": "只读（默认禁写）"}

    # 1) 企业内部 Excel 导入
    ds_int = ctx["datasets"]["DS-INT-CORE"]
    t1 = svc.create_import_task(db, org_id, user, filename="internal_products.xlsx",
                                raw=(FIXTURES / "internal_products.xlsx").read_bytes(),
                                dataset_id=ds_int.id, source_id=ds_int.source_id,
                                pool_id=ds_int.data_pool_id)
    svc.save_mapping(db, t1, [{"source_field": m["source_field"], "target_field": m["target_field"],
                               "transform": m["transform"], "required": m.get("required", False)}
                              for m in (t1.detected_headers or {}).get("mapping", [])], user.id, True)
    v1 = svc.validate_task(db, t1, user.id)
    r1 = svc.commit_task(db, t1, user)
    out["excel_import"] = {"task_id": t1.id, "batch": t1.batch_no, "status": t1.status,
                           "total": t1.total_rows, "ok": t1.success_rows, "failed": t1.failed_rows,
                           "validation": v1, "report": r1}

    # 3) 1688 报价（GBK CSV）
    ds_1688 = ctx["datasets"]["DS-1688-SUPPLY"]
    t2 = svc.create_import_task(db, org_id, user, filename="supplier_quotes_1688.csv",
                                raw=(FIXTURES / "supplier_quotes_1688.csv").read_bytes(),
                                dataset_id=ds_1688.id, source_id=ds_1688.source_id,
                                pool_id=ds_1688.data_pool_id)
    svc.save_mapping(db, t2, [{"source_field": m["source_field"], "target_field": m["target_field"],
                               "transform": m["transform"], "required": m.get("required", False)}
                              for m in (t2.detected_headers or {}).get("mapping", [])], user.id, True)
    svc.validate_task(db, t2, user.id)
    r2 = svc.commit_task(db, t2, user)
    out["csv_1688_import"] = {"task_id": t2.id, "encoding": t2.encoding, "status": t2.status,
                              "ok": t2.success_rows, "failed": t2.failed_rows, "report": r2}

    # 5) 网页采集
    crawl_result = svc.run_crawl_task(db, org_id, ctx["crawl"].id, user)
    out["crawl"] = crawl_result

    # 6/7) 三路进入同一商品 → 身份匹配
    products = db.query(UnifiedProduct).filter(UnifiedProduct.org_id == org_id).all()
    match_stats: dict[str, int] = {}
    for p in products:
        res = svc.match_product(db, org_id, p, user_id=user.id)
        match_stats[res["match_status"]] = match_stats.get(res["match_status"], 0) + 1
    out["identity"] = {"products": len(products), "by_status": match_stats,
                       "identities": db.query(ProductIdentity).filter(
                           ProductIdentity.org_id == org_id).count()}

    # 8) 保留异常行供用户在异常区查看和手动修正，不在种子脚本中自动消除。
    exc = svc.list_exceptions(db, org_id)
    out["exceptions_pending"] = len(exc)

    # 9) 数据授权：企业数据集显式授权给分析员 + 租户级只读
    ds_int = ctx["datasets"]["DS-INT-CORE"]
    analyst = db.query(User).filter(User.org_id == org_id, User.username == "analyst").first()
    if analyst and not db.query(DataPermission).filter(
            DataPermission.dataset_id == ds_int.id,
            DataPermission.subject_id == str(analyst.id)).first():
        db.add(DataPermission(org_id=org_id, dataset_id=ds_int.id, subject_type="USER",
                             subject_id=str(analyst.id), subject_name=analyst.username,
                             access_level="READ", reason="数据分析需要，仅只读",
                             granted_by=user.id, created_by=user.id))
        db.add(DataPermission(org_id=org_id, dataset_id=ds_int.id, subject_type="TENANT",
                             subject_id=svc.tenant_code(org_id),
                             subject_name="本租户（默认不外租）", access_level="READ",
                             reason="企业内数据默认不跨租户，此处仅登记本租户",
                             granted_by=user.id, created_by=user.id))
        db.flush()

    # 9) 租户隔离
    admin = db.query(User).filter(User.id == user.id).first()
    allowed = svc.authorized_dataset_ids(db, admin)
    datasets = db.query(Dataset).filter(Dataset.org_id == org_id).all()
    out["tenant_isolation"] = {
        "tenant_id": svc.tenant_code(org_id),
        "datasets": [{"code": d.dataset_code, "scope": d.access_scope, "visible": d.id in allowed}
                     for d in datasets],
    }

    # 10) 业务侧调用（选品 / 研发）
    for module in ("product_selection", "rd"):
        res = svc.access_products(db, admin, module=module, include_test_data=True, limit=100)
        out[f"access_{module}"] = {"total": res["total"],
                                   "blocked_by_permission": res["blocked_by_permission"],
                                   "lineage_touched": res["lineage_touched"]}

    db.flush()
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="seed data hub demo data")
    parser.add_argument("--force", action="store_true", help="清空 dh_* 后重建")
    parser.add_argument("--no-scenarios", action="store_true", help="只建目录，不跑导入/采集场景")
    args = parser.parse_args()

    db = new_session()
    try:
        org = db.query(Organization).first()
        user = (db.query(User).filter(User.username == "admin").first()
                or db.query(User).filter(User.org_id == org.id).first())
        if not org or not user:
            raise SystemExit("请先运行 python -m scripts.seed 初始化组织与用户")
        ctx = build(db, org.id, user, force=args.force)
        db.commit()
        summary = {"org_id": org.id, "user": user.username,
                   "pools": db.query(DataPool).filter(DataPool.org_id == org.id).count(),
                   "sources": db.query(DataSource).filter(DataSource.org_id == org.id).count(),
                   "datasets": db.query(Dataset).filter(Dataset.org_id == org.id).count(),
                   "connectors": db.query(DataConnector).filter(DataConnector.org_id == org.id).count()}
        if not args.no_scenarios:
            scen = run_scenarios(db, org.id, user, ctx)
            db.commit()
            summary["scenarios"] = scen
        print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
