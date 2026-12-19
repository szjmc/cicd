"""全球商品数据中心 API（`/api/v1/datahub`）。

前端 14 个页面各自对应一段端点：

| 页面 | 端点 |
|---|---|
| 总览 | GET /overview |
| 国外数据池 / 国内数据池 | GET /sources?pool_type=OUTSIDE / DOMESTIC |
| 数据集 | GET/POST /datasets，GET /datasets/{id}，GET /datasets/meta-fields |
| 文件导入 | POST /imports/upload → /mapping → /validate → /commit，GET /imports/{id}/errors.csv |
| API 连接器 | GET/POST /connectors，POST /{id}/authorize，POST /{id}/sync |
| 爬虫采集 | GET/POST /crawl-tasks，POST /{id}/run，GET /{id}/records |
| 企业库连接 | GET/POST /connectors?type=INTERNAL_DB |
| 数据标准 | GET /standards |
| 数据清洗 | GET /pipeline，GET /exceptions，POST /exceptions/{id}/fix |
| 商品资产 | GET /products，GET /products/{id} |
| 数据质量 | GET /quality |
| 数据血缘 | GET /lineage/{id}，GET /lineage?entity_type= |
| 数据权限 | GET/POST /permissions，GET /access/products（业务侧统一入口） |
"""
from __future__ import annotations

import csv
import io
import json

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.core.deps import (get_current_user, require_any_button_permission,
                           require_button_permission, require_permission)
from app.infrastructure.database.session import get_db
from app.models.datahub import (
    CrawlRecord, CrawlTask, DataConnector, DataCountry, DataLineage, DataPermission, DataPlatform,
    DataPool, DataQualityReport, DataRegion, DataSource, Dataset, ImportError, ImportMapping,
    ImportTask, ProductIdentity, ProductSourceMapping, RawDataAsset, StdRecord, SyncTask,
    UnifiedProduct,
)
from app.models.user import User
from app.services import datahub_service as svc
from app.utils.response import ok, paginated

router = APIRouter(prefix="/datahub", tags=["M8-datahub"])

P_VIEW = "datahub:view"


# ------------------------------------------------------------------ models
class SourceIn(BaseModel):
    code: str
    name: str
    pool_id: int
    region_id: int | None = None
    country_id: int | None = None
    platform_id: int | None = None
    access_method: str = Field(..., description="十种接入方式之一")
    source_kind: str = "EXTERNAL"
    credibility: float = 0.6
    credibility_basis: str | None = None
    access_scope: str = "ORG"
    owner: str | None = None
    license_note: str | None = None


class SourceUpdate(SourceIn):
    status: str = "ACTIVE"


class PoolIn(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=120)
    pool_type: str
    description: str | None = None
    access_scope: str = 'ORG'


class DatasetIn(BaseModel):
    code: str
    name: str
    description: str | None = None
    data_pool_id: int
    region_id: int | None = None
    country_id: int | None = None
    platform_id: int | None = None
    source_id: int | None = None
    data_type: str = "PRODUCT"
    owner: str | None = None
    tenant_id: str | None = None
    access_scope: str = "PRIVATE"
    update_strategy: str = "APPEND"
    is_test_data: bool = True
    source_note: str | None = None
    field_schema: list[dict] | None = None


class MappingItem(BaseModel):
    source_field: str
    target_field: str | None = None
    transform: str | None = "none"
    required: bool = False
    sample_value: str | None = None


class MappingIn(BaseModel):
    items: list[MappingItem]
    save_template: bool = False


class ConnectorIn(BaseModel):
    name: str
    connector_type: str = "PLATFORM_API"
    source_id: int | None = None
    platform_id: int | None = None
    auth_type: str = "API_KEY"
    credential: str | None = None
    endpoint: str | None = None
    api_scopes: list[str] | None = None
    data_scope: dict | None = None
    sync_mode: str = "INCREMENTAL"
    sync_frequency: str | None = None
    rate_limit_per_min: int | None = None
    notes: str | None = None


class CrawlIn(BaseModel):
    name: str
    target_url: str
    source_id: int | None = None
    platform_id: int | None = None
    url_pattern: str | None = None
    rule: dict | None = None
    fields: list[str] | None = None
    frequency: str = "daily"
    concurrency: int = 1
    rate_limit_per_min: int = 10
    login_state: str = "PUBLIC"
    respect_robots: bool = True
    compliance_note: str


class FixIn(BaseModel):
    patch: dict


class ConfirmIn(BaseModel):
    action: str = Field(..., description="CONFIRM | REJECT | DETACH")
    note: str | None = None


class PermissionIn(BaseModel):
    dataset_id: int | None = None
    pool_id: int | None = None
    subject_type: str
    subject_id: str | None = None
    subject_name: str | None = None
    access_level: str = "READ"
    reason: str | None = None


# ------------------------------------------------------------------ 总览 / 目录
@router.get("/overview")
def overview(request: Request, db: Session = Depends(get_db),
             user: User = Depends(require_permission(P_VIEW))):
    return ok(request, svc.overview(db, user.org_id))


@router.get("/catalog")
def catalog(request: Request, db: Session = Depends(get_db),
            user: User = Depends(require_permission(P_VIEW))):
    return ok(request, svc.catalog(db, user.org_id))


@router.get("/sources")
def list_sources(request: Request, pool_type: str | None = None, pool_id: int | None = None,
                 region_id: int | None = None, country_id: int | None = None,
                 platform_id: int | None = None, access_method: str | None = None,
                 q: str | None = None, page: int = 1, page_size: int = 20,
                 db: Session = Depends(get_db), user: User = Depends(require_permission(P_VIEW))):
    if pool_type:
        pools = db.query(DataPool).filter(DataPool.org_id == user.org_id,
                                          DataPool.pool_type == pool_type).all()
        pool_ids = [p.id for p in pools]
        if not pool_ids:
            return paginated(request, [], 0, page, page_size)
    else:
        pool_ids = None
    rows = []
    for pid in (pool_ids if pool_ids else [None]):
        rows += svc.list_sources(db, user.org_id, pool_id=pool_id or pid, region_id=region_id,
                                 country_id=country_id, platform_id=platform_id,
                                 access_method=access_method)
    if q:
        rows = [r for r in rows if q.lower() in (r["name"] + r["code"]).lower()]
    total = len(rows)
    start = (page - 1) * page_size
    return paginated(request, rows[start:start + page_size], total, page, page_size)


@router.post("/sources")
def create_source(request: Request, body: SourceIn, db: Session = Depends(get_db),
                  user: User = Depends(require_any_button_permission(['button:data_hub_pool_outside:manage_pool', 'button:data_hub_pool_domestic:manage_pool', 'button:data_hub_datasets:manage_pool'], "datahub:pool:manage"))):
    _validate_source(db, user.org_id, body)
    obj = DataSource(org_id=user.org_id, created_by=user.id, **body.model_dump())
    db.add(obj)
    try: db.commit()
    except IntegrityError:
        db.rollback(); raise HTTPException(409, "数据源编码已存在或关联信息无效")
    return ok(request, svc.source_dict(obj))


def _validate_source(db: Session, org_id: int, body: SourceIn):
    if not body.code.strip() or not body.name.strip(): raise HTTPException(400, "编码与名称不能为空")
    if body.access_method not in svc.ACCESS_METHODS: raise HTTPException(400, "未知接入方式")
    if not 0 <= body.credibility <= 1: raise HTTPException(400, "可信度必须在 0 到 1 之间")
    if body.access_scope not in ('PRIVATE', 'ORG', 'TENANT'): raise HTTPException(400, "权限范围无效")
    if isinstance(body, SourceUpdate) and body.status not in ('ACTIVE', 'PAUSED', 'RETIRED'):
        raise HTTPException(400, "数据源状态无效")
    for cls, value, label in [(DataPool, body.pool_id, '数据池'), (DataRegion, body.region_id, '地区'),
                              (DataCountry, body.country_id, '国家'), (DataPlatform, body.platform_id, '平台')]:
        if value is not None and not db.query(cls.id).filter(cls.id == value, cls.org_id == org_id).first():
            raise HTTPException(400, f"{label}不存在或不属于当前组织")


def _source_refs(db: Session, source_id: int) -> bool:
    # Check every mapped FK, including audit/lineage; no cascading deletes.
    from app.infrastructure.database.session import Base
    for mapper in Base.registry.mappers:
        cls = mapper.class_
        for column in mapper.local_table.columns:
            if any(fk.target_fullname == 'dh_data_source.id' for fk in column.foreign_keys):
                if db.query(cls.id).filter(getattr(cls, column.key) == source_id).first(): return True
    return False


def _get_source(db: Session, org_id: int, source_id: int, lock: bool = False):
    query = db.query(DataSource).filter(DataSource.id == source_id, DataSource.org_id == org_id)
    if lock: query = query.with_for_update()
    obj = query.first()
    if not obj: raise HTTPException(404, "数据源不存在")
    return obj


@router.get("/sources/{source_id}")
def get_source(source_id: int, request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_permission(P_VIEW))):
    return ok(request, svc.source_dict(_get_source(db, user.org_id, source_id)))


@router.put("/sources/{source_id}")
def update_source(source_id: int, body: SourceUpdate, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_any_button_permission(['button:data_hub_pool_outside:manage_pool', 'button:data_hub_pool_domestic:manage_pool', 'button:data_hub_datasets:manage_pool'], "datahub:pool:manage"))):
    _validate_source(db, user.org_id, body)
    obj = _get_source(db, user.org_id, source_id, lock=True)
    if any(getattr(obj, k) != getattr(body, k) for k in ('pool_id', 'platform_id', 'access_method')) and _source_refs(db, source_id):
        raise HTTPException(409, "数据源已有引用，不能更改数据池、平台或接入方式；请新建数据源")
    for key, value in body.model_dump().items(): setattr(obj, key, value)
    obj.updated_by = user.id
    try: db.commit()
    except IntegrityError:
        db.rollback(); raise HTTPException(409, "数据源编码已存在或关联信息无效")
    return ok(request, svc.source_dict(obj))


@router.delete("/sources/{source_id}")
def delete_source(source_id: int, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_any_button_permission(['button:data_hub_pool_outside:manage_pool', 'button:data_hub_pool_domestic:manage_pool', 'button:data_hub_datasets:manage_pool'], "datahub:pool:manage"))):
    obj = _get_source(db, user.org_id, source_id, lock=True)
    if _source_refs(db, source_id): raise HTTPException(409, "数据源已被数据集、任务或血缘引用，不能删除；可停用")
    db.delete(obj)
    try: db.commit()
    except IntegrityError:
        db.rollback(); raise HTTPException(409, "数据源存在关联记录，不能删除；可停用")
    return ok(request, {"deleted": True})


@router.get("/pools")
def list_pools(request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_permission(P_VIEW))):
    rows = db.query(DataPool).filter(DataPool.org_id == user.org_id).order_by(DataPool.id).all()
    return ok(request, [svc.pool_dict(o) for o in rows])


@router.post("/pools")
def create_pool(body: PoolIn, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_any_button_permission(['button:data_hub_pool_outside:manage_pool', 'button:data_hub_pool_domestic:manage_pool', 'button:data_hub_datasets:manage_pool'], "datahub:pool:manage"))):
    if not body.code.strip() or not body.name.strip() or body.pool_type not in ('OUTSIDE', 'DOMESTIC'):
        raise HTTPException(400, '数据池编码、名称或类型无效')
    if body.access_scope not in ('PRIVATE', 'ORG', 'TENANT'):
        raise HTTPException(400, '数据池权限范围无效')
    obj = DataPool(org_id=user.org_id, created_by=user.id, **body.model_dump())
    db.add(obj)
    try: db.commit()
    except IntegrityError:
        db.rollback(); raise HTTPException(409, '数据池编码已存在')
    return ok(request, svc.pool_dict(obj))


@router.get("/regions")
def list_regions(request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_permission(P_VIEW))):
    regions = db.query(DataRegion).filter(DataRegion.org_id == user.org_id).order_by(DataRegion.id).all()
    countries = db.query(DataCountry).filter(DataCountry.org_id == user.org_id).all()
    return ok(request, {"regions": [svc.region_dict(o) for o in regions],
                        "countries": [svc.country_dict(o) for o in countries]})


@router.get("/platforms")
def list_platforms(request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_permission(P_VIEW))):
    rows = db.query(DataPlatform).filter(DataPlatform.org_id == user.org_id).order_by(DataPlatform.id).all()
    return ok(request, [svc.platform_dict(o) for o in rows])


# ------------------------------------------------------------------ 数据集
@router.get("/datasets/meta-fields")
def dataset_meta_fields(request: Request, db: Session = Depends(get_db),
                        user: User = Depends(require_permission(P_VIEW))):
    contract = [
        {"field": "dataset_id", "label": "数据集ID", "type": "int", "required": True},
        {"field": "code", "label": "编码", "type": "str", "required": True},
        {"field": "name", "label": "名称", "type": "str", "required": True},
        {"field": "description", "label": "说明", "type": "text", "required": False},
        {"field": "data_pool_id", "label": "所属数据池", "type": "ref", "required": True},
        {"field": "region_id", "label": "地区", "type": "ref", "required": False},
        {"field": "platform_id", "label": "平台", "type": "ref", "required": False},
        {"field": "source_id", "label": "数据源", "type": "ref", "required": False},
        {"field": "data_type", "label": "数据类型", "type": "str", "required": True},
        {"field": "owner", "label": "负责人", "type": "str", "required": False},
        {"field": "tenant_id", "label": "租户", "type": "str", "required": True},
        {"field": "organization_id", "label": "组织", "type": "int", "required": True},
        {"field": "access_scope", "label": "权限范围", "type": "str", "required": True},
        {"field": "schema_version", "label": "字段结构版本", "type": "str", "required": True},
        {"field": "dataset_version", "label": "数据集版本", "type": "int", "required": True},
        {"field": "update_strategy", "label": "更新策略", "type": "str", "required": True},
        {"field": "quality_status", "label": "质量状态", "type": "str", "required": True},
        {"field": "is_test_data", "label": "是否测试数据", "type": "bool", "required": True},
        {"field": "created_at", "label": "创建时间", "type": "datetime", "required": True},
        {"field": "updated_at", "label": "更新时间", "type": "datetime", "required": True},
    ]
    return ok(request, {"fields": contract, "count": len(contract),
                        "tenant_rule": f"当前部署 1 组织 = 1 租户，tenant_id={svc.tenant_code(user.org_id)}",
                        "never_overwrite_history": True})


@router.get("/datasets")
def list_datasets(request: Request, pool_id: int | None = None, data_type: str | None = None,
                  only_authorized: bool = False, page: int = 1, page_size: int = 20,
                  db: Session = Depends(get_db), user: User = Depends(require_permission(P_VIEW))):
    rows = svc.list_datasets(db, user.org_id, pool_id=pool_id, data_type=data_type,
                             only_authorized_for=user if only_authorized else None)
    items = [svc.dataset_dict(db, r) for r in rows]
    total = len(items)
    start = (page - 1) * page_size
    return paginated(request, items[start:start + page_size], total, page, page_size)


@router.post("/datasets")
def create_dataset(request: Request, body: DatasetIn, db: Session = Depends(get_db),
                   user: User = Depends(require_button_permission("button:data_hub_datasets:manage_datasets", "datahub:dataset:manage"))):
    dup = db.query(Dataset).filter(Dataset.org_id == user.org_id,
                                   Dataset.dataset_code == body.code).first()
    if dup:
        raise HTTPException(400, f"数据集编码 {body.code} 已存在")
    _validate_dataset(db, user.org_id, body)
    try:
        obj = svc.create_dataset(db, user.org_id, user, body.model_dump())
        db.commit()
    except IntegrityError:
        db.rollback(); raise HTTPException(409, "数据集编码已存在或关联信息无效")
    return ok(request, svc.dataset_dict(db, obj))


@router.get("/datasets/{dataset_id}")
def get_dataset(request: Request, dataset_id: int, db: Session = Depends(get_db),
                user: User = Depends(require_permission(P_VIEW))):
    obj = db.query(Dataset).filter(Dataset.id == dataset_id, Dataset.org_id == user.org_id).first()
    if not obj:
        raise HTTPException(404, "数据集不存在")
    data = svc.dataset_dict(db, obj)
    data["permissions"] = [{"id": p.id, "subject_type": p.subject_type, "subject_id": p.subject_id,
                            "access_level": p.access_level, "reason": p.reason}
                           for p in db.query(DataPermission).filter(DataPermission.dataset_id == obj.id).all()]
    data["authorized_for_me"] = obj.id in svc.authorized_dataset_ids(db, user)
    return ok(request, data)



def _validate_dataset(db: Session, org_id: int, body: DatasetIn):
    if not body.code.strip() or not body.name.strip(): raise HTTPException(400, '编码和名称不能为空')
    if body.access_scope not in ('PRIVATE','ORG','TENANT','PUBLIC'): raise HTTPException(400, '权限范围无效')
    if body.update_strategy not in ('APPEND','UPSERT','SNAPSHOT'): raise HTTPException(400, '更新策略无效')
    for cls, value, label in [(DataPool,body.data_pool_id,'数据池'), (DataSource,body.source_id,'数据源'),
                               (DataRegion,body.region_id,'地区'),(DataCountry,body.country_id,'国家'),
                               (DataPlatform,body.platform_id,'平台')]:
        if value is not None and not db.query(cls.id).filter(cls.id == value, cls.org_id == org_id).first():
            raise HTTPException(400, f'{label}不存在或不属于当前组织')
    if body.source_id:
        source = db.query(DataSource).filter(DataSource.id == body.source_id, DataSource.org_id == org_id).first()
        if source.pool_id != body.data_pool_id: raise HTTPException(400, '数据源不属于所选数据池')
        if source.platform_id != body.platform_id: raise HTTPException(400, '数据集平台必须与关联数据源一致')


def _dataset_refs(db: Session, dataset_id: int):
    from app.infrastructure.database.session import Base
    for mapper in Base.registry.mappers:
        cls = mapper.class_
        for column in mapper.local_table.columns:
            if any(fk.target_fullname == 'dh_dataset.id' for fk in column.foreign_keys):
                if db.query(cls.id).filter(getattr(cls, column.key) == dataset_id).first(): return True
    return False


def _managed_dataset(db: Session, user: User, dataset_id: int):
    obj = db.query(Dataset).filter(Dataset.id == dataset_id, Dataset.org_id == user.org_id).with_for_update().first()
    if not obj: raise HTTPException(404, '数据集不存在')
    if obj.id not in svc.authorized_dataset_ids(db, user): raise HTTPException(403, '无权管理此数据集')
    return obj


@router.put("/datasets/{dataset_id}")
def update_dataset(dataset_id: int, body: DatasetIn, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_button_permission("button:data_hub_datasets:manage_datasets", "datahub:dataset:manage"))):
    _validate_dataset(db, user.org_id, body)
    obj = _managed_dataset(db, user, dataset_id)
    if any(getattr(obj, k) != getattr(body, v) for k,v in [('data_pool_id','data_pool_id'),('source_id','source_id'),('platform_id','platform_id'),('is_test_data','is_test_data')]) and _dataset_refs(db, dataset_id):
        raise HTTPException(409, '数据集已有版本、记录或其他引用，不能更改数据池、来源、平台或数据性质')
    mapping={'code':'dataset_code','name':'dataset_name','description':'dataset_description','owner':'dataset_owner'}
    for key, value in body.model_dump(exclude_unset=True).items():
        if key == 'tenant_id': continue  # tenant identity is immutable
        setattr(obj, mapping.get(key,key), value)
    obj.updated_by=user.id
    try: db.commit()
    except IntegrityError:
        db.rollback(); raise HTTPException(409, '数据集编码已存在或关联信息无效')
    return ok(request, svc.dataset_dict(db,obj))


@router.delete("/datasets/{dataset_id}")
def delete_dataset(dataset_id: int, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_button_permission("button:data_hub_datasets:manage_datasets", "datahub:dataset:manage"))):
    obj = _managed_dataset(db, user, dataset_id)
    if obj.row_count or obj.dataset_version or _dataset_refs(db, dataset_id):
        raise HTTPException(409, '数据集已有数据、版本、任务或权限引用，不能删除')
    db.delete(obj)
    try: db.commit()
    except IntegrityError:
        db.rollback(); raise HTTPException(409, '数据集已被引用，不能删除')
    return ok(request, {'deleted': True})


# ------------------------------------------------------------------ 文件导入
@router.get("/imports")
def list_imports(request: Request, status: str | None = None, dataset_id: int | None = None,
                 page: int = 1, page_size: int = 20, db: Session = Depends(get_db),
                 user: User = Depends(require_permission(P_VIEW))):
    q = db.query(ImportTask).filter(ImportTask.org_id == user.org_id)
    if status:
        q = q.filter(ImportTask.status == status)
    if dataset_id:
        q = q.filter(ImportTask.dataset_id == dataset_id)
    total = q.count()
    rows = q.order_by(ImportTask.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return paginated(request, [svc.import_task_dict(t) for t in rows], total, page, page_size)


@router.post("/imports/upload")
async def upload_import(request: Request, file: UploadFile = File(...),
                        dataset_id: int | None = None, source_id: int | None = None,
                        pool_id: int | None = None, db: Session = Depends(get_db),
                        user: User = Depends(require_button_permission("button:data_hub_import:run_import", "datahub:import:run")),
                        _file_user: User = Depends(require_button_permission(
                            "button:data_hub_import:upload_file", "file:upload"))):
    raw = await file.read()
    task = svc.create_import_task(db, user.org_id, user, filename=file.filename, raw=raw,
                                  dataset_id=dataset_id, source_id=source_id, pool_id=pool_id)
    db.commit()
    data = svc.import_task_dict(task)
    data["steps"] = ["UPLOAD", "SAFETY_CHECK", "PARSE", "FIELD_DETECT", "MAPPING", "PREVIEW"]
    data["safety"] = (task.parse_meta or {}).get("safety")
    return ok(request, data)


@router.get("/imports/template/meta")
def import_template_meta(request: Request,
                         user: User = Depends(require_permission(P_VIEW))):
    """模板元信息：列定义、必填项、校验规则（页面用来渲染「模板说明」）。"""
    return ok(request, svc.template_meta())


@router.get("/imports/template")
def download_import_template(request: Request, format: str = Query("xlsx", pattern="^(xlsx|csv)$"),
                             user: User = Depends(require_permission(P_VIEW))):
    """下载导入模板（xlsx 含「商品主数据」+「填写说明」；csv 为 UTF-8-BOM 单表）。"""
    content, filename, media = svc.build_import_template(format)
    from urllib.parse import quote
    return StreamingResponse(io.BytesIO(content), media_type=media, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
        "X-Template-Filename": quote(filename),
        "Cache-Control": "no-store",
    })


@router.get("/imports/{task_id}")
def get_import(request: Request, task_id: int, db: Session = Depends(get_db),
               user: User = Depends(require_permission(P_VIEW))):
    t = db.query(ImportTask).filter(ImportTask.id == task_id, ImportTask.org_id == user.org_id).first()
    if not t:
        raise HTTPException(404, "导入批次不存在")
    errors = db.query(ImportError).filter(ImportError.import_task_id == t.id).order_by(ImportError.row_no).all()
    mapping = db.query(ImportMapping).filter(ImportMapping.import_task_id == t.id).all()
    data = svc.import_task_dict(t)
    data["mapping"] = [{"source_field": m.source_field, "target_field": m.target_field,
                        "transform": m.transform, "required": m.required} for m in mapping]
    data["errors"] = [{"row_no": e.row_no, "column": e.column_name, "code": e.error_code,
                       "message": e.error_message, "severity": e.severity,
                       "raw_row": e.raw_row} for e in errors[:200]]
    data["error_summary"] = {
        "by_code": {c: sum(1 for e in errors if e.error_code == c)
                    for c in {e.error_code for e in errors}},
        "errors": sum(1 for e in errors if e.severity == "ERROR"),
        "warnings": sum(1 for e in errors if e.severity == "WARN"),
    }
    return ok(request, data)


@router.put("/imports/{task_id}/mapping")
def save_mapping(request: Request, task_id: int, body: MappingIn, db: Session = Depends(get_db),
                 user: User = Depends(require_button_permission("button:data_hub_import:map_import", "datahub:import:run"))):
    t = db.query(ImportTask).filter(ImportTask.id == task_id, ImportTask.org_id == user.org_id).first()
    if not t:
        raise HTTPException(404, "导入批次不存在")
    svc.save_mapping(db, t, [i.model_dump() for i in body.items], user.id, body.save_template)
    db.commit()
    return ok(request, {"task_id": t.id, "mapping_count": len(body.items),
                        "saved_as_template": body.save_template})


@router.post("/imports/{task_id}/validate")
def validate_import(request: Request, task_id: int, db: Session = Depends(get_db),
                    user: User = Depends(require_button_permission("button:data_hub_import:run_import", "datahub:import:run"))):
    t = db.query(ImportTask).filter(ImportTask.id == task_id, ImportTask.org_id == user.org_id).first()
    if not t:
        raise HTTPException(404, "导入批次不存在")
    result = svc.validate_task(db, t, user.id)
    db.commit()
    return ok(request, {"task_id": t.id, "status": t.status, **result})


@router.post("/imports/{task_id}/commit")
def commit_import(request: Request, task_id: int, db: Session = Depends(get_db),
                  user: User = Depends(require_button_permission("button:data_hub_import:run_import", "datahub:import:run"))):
    t = db.query(ImportTask).filter(ImportTask.id == task_id, ImportTask.org_id == user.org_id).first()
    if not t:
        raise HTTPException(404, "导入批次不存在")
    if t.status not in ("VALIDATED", "PARTIAL", "PARSED", "MAPPED"):
        raise HTTPException(400, f"批次状态 {t.status} 不允许入库")
    report = svc.commit_task(db, t, user)
    db.commit()
    return ok(request, {"task_id": t.id, "status": t.status, "report": report})


@router.get("/imports/{task_id}/errors.csv")
def download_errors(request: Request, task_id: int, db: Session = Depends(get_db),
                    user: User = Depends(require_permission(P_VIEW))):
    t = db.query(ImportTask).filter(ImportTask.id == task_id, ImportTask.org_id == user.org_id).first()
    if not t:
        raise HTTPException(404, "导入批次不存在")
    errors = db.query(ImportError).filter(ImportError.import_task_id == t.id).all()
    mapping = {m.source_field: m.target_field
               for m in db.query(ImportMapping).filter(ImportMapping.import_task_id == t.id).all()
               if m.target_field}
    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.writer(buf)
    writer.writerow(["行号", "列", "错误码", "级别", "说明", *svc.STD_FIELDS_HEADERS, "原始行(JSON)"])
    for e in errors:
        raw = e.raw_row or {}
        # 源列 → 标准字段（按批次保存的映射还原），保留原始行 JSON 一并下载
        std = {}
        for src, tgt in mapping.items():
            if src in raw and raw[src] not in (None, ""):
                std[tgt] = raw[src]
        writer.writerow([e.row_no, e.column_name or "", e.error_code, e.severity,
                         e.error_message or "", *[std.get(h, "") for h in svc.STD_FIELDS_HEADERS],
                         json.dumps(raw, ensure_ascii=False)])
    buf.seek(0)
    return StreamingResponse(io.BytesIO(buf.getvalue().encode("utf-8-sig")), media_type="text/csv",
                             headers={"Content-Disposition": f"attachment; filename=errors_{t.batch_no}.csv"})


@router.post("/imports/{task_id}/retry")
def retry_import(request: Request, task_id: int, db: Session = Depends(get_db),
                 user: User = Depends(require_button_permission("button:data_hub_import:run_import", "datahub:import:run"))):
    """失败重试：重新校验后仅对通过行入库，已有成功行不重复写。"""
    t = db.query(ImportTask).filter(ImportTask.id == task_id, ImportTask.org_id == user.org_id).first()
    if not t:
        raise HTTPException(404, "导入批次不存在")
    result = svc.validate_task(db, t, user.id)
    report = svc.commit_task(db, t, user)
    db.commit()
    return ok(request, {"task_id": t.id, "status": t.status, "retry": result, "report": report})


# ------------------------------------------------------------------ 连接器
@router.get("/connectors")
def list_connectors(request: Request, connector_type: str | None = None,
                    db: Session = Depends(get_db), user: User = Depends(require_permission(P_VIEW))):
    q = db.query(DataConnector).filter(DataConnector.org_id == user.org_id)
    if connector_type:
        q = q.filter(DataConnector.connector_type == connector_type)
    rows = q.order_by(DataConnector.id).all()
    out = []
    for c in rows:
        d = svc.connector_dict(db, c)
        platform = db.query(DataPlatform).filter(DataPlatform.id == c.platform_id).first() if c.platform_id else None
        d["platform"] = {"code": platform.code, "name": platform.name,
                         "api_capability": platform.api_capability} if platform else None
        d["credential_masked"] = c.credential_hint
        out.append(d)
    return ok(request, out)


@router.post("/connectors")
def create_connector(request: Request, body: ConnectorIn, db: Session = Depends(get_db),
                     user: User = Depends(require_button_permission("button:data_hub_connectors:manage_connectors", "datahub:connector:manage"))):
    obj = svc.create_connector(db, user.org_id, user, body.model_dump())
    db.commit()
    return ok(request, svc.connector_dict(db, obj))


@router.post("/connectors/{connector_id}/authorize")
def authorize_connector(request: Request, connector_id: int, db: Session = Depends(get_db),
                        user: User = Depends(require_button_permission("button:data_hub_connectors:manage_connectors", "datahub:connector:manage"))):
    try:
        data = svc.authorize_connector(db, user.org_id, connector_id, user)
    except PermissionError as exc:
        db.rollback()
        raise HTTPException(403, str(exc))
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    db.commit()
    return ok(request, data)


@router.post("/connectors/{connector_id}/sync")
def sync_connector(request: Request, connector_id: int, sync_type: str | None = None,
                   db: Session = Depends(get_db),
                   user: User = Depends(require_button_permission("button:data_hub_connectors:manage_connectors", "datahub:connector:manage"))):
    try:
        task = svc.sync_connector(db, user.org_id, connector_id, user, sync_type)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    db.commit()
    return ok(request, {"id": task.id, "status": task.status, "pulled": task.pulled_rows,
                        "created": task.created_rows, "skipped": task.skipped_rows,
                        "blocked_reason": task.blocked_reason, "log": task.log})


@router.get("/connectors/{connector_id}/sync-tasks")
def connector_sync_tasks(request: Request, connector_id: int, db: Session = Depends(get_db),
                         user: User = Depends(require_permission(P_VIEW))):
    rows = (db.query(SyncTask).filter(SyncTask.org_id == user.org_id,
                                      SyncTask.connector_id == connector_id)
            .order_by(SyncTask.id.desc()).limit(50).all())
    return ok(request, [{"id": t.id, "sync_type": t.sync_type, "status": t.status,
                         "pulled": t.pulled_rows, "created": t.created_rows, "skipped": t.skipped_rows,
                         "blocked_reason": t.blocked_reason, "log": t.log,
                         "started_at": t.started_at, "finished_at": t.finished_at} for t in rows])


# ------------------------------------------------------------------ 采集
@router.get("/crawl-preview/amazon")
def amazon_sqlite_preview(request: Request, user: User = Depends(require_permission(P_VIEW))):
    """沙箱专用只读视图；必须显式配置路径及所属组织，不跨租户共享。"""
    import os
    import sqlite3
    from pathlib import Path

    path = os.getenv("AMZ_SQLITE_PREVIEW_PATH", "")
    capability = _sandbox_capability(user)
    if not capability["enabled"]:
        # 说明**为什么**不可用，避免前端把「未启用」误报成「无权限」。
        return ok(request, {"enabled": False, "items": [], **capability})
    try:
        # mode=ro 不会在配置错误时创建空数据库；路径来自服务端环境，绝不由请求提供。
        uri = Path(path).resolve().as_uri() + "?mode=ro"
        with sqlite3.connect(uri, uri=True, timeout=3) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT asin, snapshot_date, title, price, currency, availability, image_url, url, source, updated_at, snapshot_data, field_sources "
                "FROM amazon_product_snapshot ORDER BY snapshot_date DESC, asin LIMIT 100"
            ).fetchall()
            # 月度购买提示观测点（每个商品每月一条），用于按月销量走势曲线。
            monthly: dict[str, list] = {}
            try:
                for r in conn.execute(
                    "SELECT asin, month, lower_bound, label FROM amazon_monthly_purchase_signal ORDER BY asin, month"
                ).fetchall():
                    monthly.setdefault(r['asin'], []).append(
                        {'month': r['month'], 'lower_bound': r['lower_bound'], 'label': r['label']})
            except sqlite3.Error:
                monthly = {}   # 旧沙箱库还没有该表时按无走势处理，不影响快照展示
        items = [{**dict(row),
                  "monthly_sales": monthly.get(row["asin"], []),
                  "snapshot_data": json.loads(row["snapshot_data"]) if row["snapshot_data"] else None,
                  "field_sources": json.loads(row["field_sources"]) if row["field_sources"] else None} for row in rows]
        # Sign only data read from the organisation-scoped sandbox; newest observation per ASIN.
        from app.services.amazon_pool_import import issue_result_token
        latest = {}
        for row in items:
            if not row.get('title') or row['asin'] in latest: continue
            data = row['snapshot_data'] if isinstance(row['snapshot_data'], dict) else {}
            from amazonCrawler.parser import _price_metadata
            meta = _price_metadata(data.get('price_raw'), data.get('currency') or row['currency'], row['url'])
            latest[row['asin']] = {**data, 'asin': row['asin'], 'title': row['title'],
                'snapshot_date': row['snapshot_date'], 'image_url': row['image_url'], 'url': row['url'],
                'currency': meta['currency'],
                'currency_source': data.get('currency_source') or meta['currency_source'],
                'current_price': data.get('current_price') if data.get('current_price') is not None else row['price'],
                'snapshot_updated_at': row['updated_at']}
        token = issue_result_token(user.org_id, user.id, 'snapshot', 'https://www.amazon.com/', list(latest.values())) if latest else None
        return ok(request, {"enabled": True, "source": "sqlite_sandbox_preview", "items": items,
                            "import_token": token, "import_asins": list(latest), **capability})
    except (OSError, sqlite3.Error, ValueError, TypeError):
        raise HTTPException(status_code=503, detail="沙箱预览数据库暂不可用")


def _sandbox_capability(user) -> dict:
    """
    说明 Amazon 沙箱当前**为什么**可用或不可用。

    这里必须区分三类完全不同的原因，界面不能再笼统地说「无权限」：

    1. **部署配置缺失**（``AMZ_*`` 环境变量没配）→ 503，提示缺哪些变量；
    2. **组织不允许**（本组织不在沙箱白名单）→ 403，这才是授权问题；
    3. **已启用** → 200。

    另外把「查看已有快照」与「在页面触发真实抓取」分成两级：
    ``enabled`` 只表示只读预览可用，``run_enabled`` 才表示允许发起抓取
    （由 ``AMZ_SANDBOX_UI_RUN=1`` 单独控制）。这样只读功能不会因为抓取开关
    关闭而整体显示成「不可用」。
    """
    import os

    path = os.getenv("AMZ_SQLITE_PREVIEW_PATH", "")
    owner = os.getenv("AMZ_SQLITE_PREVIEW_ORG_ID", "")
    run_flag = os.getenv("AMZ_SANDBOX_UI_RUN", "")

    missing = []
    if not path:
        missing.append("AMZ_SQLITE_PREVIEW_PATH")
    if not owner or not owner.isdigit():
        missing.append("AMZ_SQLITE_PREVIEW_ORG_ID")
    run_missing = [] if run_flag == "1" else ["AMZ_SANDBOX_UI_RUN=1"]

    if missing:
        return {"enabled": False, "run_enabled": False, "status": 503,
                "reason": "沙箱页面采集未在本环境启用（属部署配置，不是账号权限问题）",
                "missing_config": missing + run_missing,
                "hint": "如需启用，请配置上述环境变量后重启后端；下方「采集策略」不依赖该配置，可直接使用。"}
    if user.org_id != int(owner):
        return {"enabled": False, "run_enabled": False, "status": 403,
                "reason": f"沙箱页面采集仅对组织 {owner} 开放，当前组织无权使用",
                "missing_config": [], "hint": "如需为本组织开放，请调整 AMZ_SQLITE_PREVIEW_ORG_ID。"}
    if run_missing:
        return {"enabled": True, "run_enabled": False, "status": 503,
                "reason": "沙箱快照查看已启用；在页面触发真实抓取未开启（属部署配置，不是账号权限问题）",
                "missing_config": run_missing,
                "hint": "如需开启抓取，请设置 AMZ_SANDBOX_UI_RUN=1 后重启后端。"}
    return {"enabled": True, "run_enabled": True, "status": 200,
            "reason": "沙箱页面采集已启用", "missing_config": [],
            "hint": "详情会写入预览 SQLite；搜索与报价仅当次显示。"}


class AmazonSandboxRunIn(BaseModel):
    action: str = Field(pattern=r"^(pdp|search|offers|chain)$")
    asin: str | None = Field(default=None, max_length=10)
    keyword: str | None = Field(default=None, max_length=100)
    page: int = Field(default=1, ge=1, le=10)
    max_asins: int = Field(default=10, ge=1, le=20)
    with_offers: bool = False


@router.post("/crawl-preview/amazon/run")
def run_amazon_sandbox(body: AmazonSandboxRunIn, request: Request,
                       user: User = Depends(require_button_permission("button:data_hub_crawl:run_crawl_task", "datahub:crawl:manage"))):
    """显式启用的单用户沙箱操作，不创建正式采集任务或回传业务资产。"""
    import fcntl
    import logging
    import os
    import random
    import re
    import subprocess
    import sys
    import time
    from pathlib import Path

    path = os.getenv("AMZ_SQLITE_PREVIEW_PATH", "")
    owner = os.getenv("AMZ_SQLITE_PREVIEW_ORG_ID", "")
    capability = _sandbox_capability(user)
    if not capability["run_enabled"]:
        # 「未启用」是部署配置问题 → 503；「组织不匹配」才是权限问题 → 403。
        # 两者混为一谈会让管理员误以为自己缺权限（用户已实际踩到）。
        missing = capability["missing_config"]
        detail = capability["reason"]
        if missing:
            detail = f"{detail}（缺少：{', '.join(missing)}）"
        raise HTTPException(capability["status"], detail)
    db_path = Path(path).resolve()
    if not db_path.is_file():
        raise HTTPException(503, "沙箱预览数据库不存在")
    if body.action in ("pdp", "offers"):
        asin = (body.asin or "").strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{10}", asin):
            raise HTTPException(400, "ASIN 必须是 10 位字母数字")
        args = [body.action, "--asin", asin]
    else:
        keyword = (body.keyword or "").strip()
        if not keyword or any(ord(c) < 32 for c in keyword):
            raise HTTPException(400, "请输入有效搜索关键词")
        args = ["run" if body.action == 'chain' else 'search', "--keyword", keyword, "--page", str(body.page)]
        if body.action == 'chain':
            args += ['--limit', str(body.max_asins)]
            if body.with_offers: args.append('--with-offers')
    crawler_dir = Path(__file__).resolve().parents[3] / "amazonCrawler"
    env = os.environ.copy()
    env.update({"AMZ_SQLITE_PREVIEW": "1", "AMZ_DATABASE_URL": f"sqlite:///{db_path}"})
    try:
        # 文件锁在多进程服务中也保证同一预览库只有一个采集进程。
        with open(str(db_path) + ".lock", "a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise HTTPException(409, "已有采集正在进行，请稍后再试")
            time.sleep(random.uniform(2, 5))
            completed = subprocess.run([sys.executable, str(crawler_dir / "main.py"), *args],
                                       cwd=str(crawler_dir), env=env, capture_output=True,
                                       text=True, timeout=1500 if body.action == 'chain' else 70, check=False)
        # CLI 的日志包含 ASIN、来源 URL 和 HTTP 状态；不记录数据库或代理凭据。
        if completed.stderr:
            logging.getLogger("crossborder.amazon_sandbox").info("%s", completed.stderr[-8000:])
        try:
            result = json.loads(completed.stdout)
        except (ValueError, TypeError):
            raise HTTPException(502, "采集程序未返回有效结果")
        if not isinstance(result, dict):
            raise HTTPException(502, "采集程序返回格式异常")
        if body.action == 'pdp' and completed.returncode == 0 and result.get('parse_method') in ('jsonld', 'xpath'):
            result = {'ok': True, 'action': 'pdp', 'stored': bool(result.get('title')), 'data': result}
        elif 'ok' not in result:
            raise HTTPException(502, "采集程序返回格式异常")
        if result.get('ok') and body.action in ('pdp', 'search'):
            from app.services.amazon_pool_import import issue_result_token
            from urllib.parse import urlencode
            from datetime import date
            source_url = (f'https://www.amazon.com/dp/{asin}' if body.action == 'pdp' else
                          'https://www.amazon.com/s?' + urlencode({'k': keyword, 'page': body.page}))
            # 展示/导入适配层：解析器本身严格输出请求的字段。
            if body.action == 'pdp': result['parsed'] = result['data']
            parsed = [result['data']] if body.action == 'pdp' else result.get('data', [])
            items = [{**item, 'image_url':item.get('main_image'), 'snapshot_date':date.today().isoformat(),
                      'source':body.action} for item in parsed]
            result['data'] = items[0] if body.action == 'pdp' else items
            result['import_token'] = issue_result_token(user.org_id, user.id, body.action, source_url, items)
        elif body.action == 'chain':
            from app.services.amazon_pool_import import issue_result_token
            from urllib.parse import urlencode
            rows = [{**item.get('data', {}), 'asin':item['asin'], 'snapshot_date':item.get('snapshot_date'),
                     'source':item.get('source'), 'image_url':item.get('data', {}).get('main_image'),
                     'failures':item.get('failures', [])} for item in result.get('results', []) if item.get('stored')]
            result['data'] = rows
            source_url = 'https://www.amazon.com/s?' + urlencode({'k':keyword, 'page':body.page})
            if result.get('ok'):
                result['import_token'] = issue_result_token(user.org_id, user.id, 'chain', source_url, rows)
        elif result.get('ok') and body.action == 'offers':
            offers = result.get('data') or {}
            result['data'] = [{'asin':asin, 'seller':x.get('seller_name'), 'price':x.get('price'),
                               'shipping_text':x.get('shipping_text'), 'currency':x.get('currency'), 'currency_source':x.get('currency_source'), 'price_raw':x.get('price_raw')} for x in (offers.get('offer_list') or [])]
        return ok(request, result)
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "采集超时，已停止；不会自动重试")
    except OSError:
        raise HTTPException(503, "沙箱采集服务不可用")


class AmazonPoolImportIn(BaseModel):
    dataset_id: int = Field(gt=0)
    token: str = Field(min_length=1, max_length=500000)
    asins: list[str] = Field(min_length=1, max_length=100)
    rights_confirmed: bool


@router.get('/crawl-preview/amazon/import-targets')
def amazon_import_targets(request: Request, db: Session = Depends(get_db),
                          user: User = Depends(require_permission('datahub:crawl:manage')),
                          _dataset_user: User = Depends(require_permission('datahub:dataset:manage'))):
    """返回可导入的正式目标，以及当前账号可见但暂不可选的数据集及其原因。"""
    from app.services.amazon_pool_import import evaluate_targets
    allowed = svc.authorized_dataset_ids(db, user)
    payload = evaluate_targets(db, user.org_id)
    # 不向无权限账号泄露其它数据集的存在与配置。
    payload['targets'] = [t for t in payload['targets'] if t['id'] in allowed]
    payload['blocked'] = [b for b in payload['blocked'] if b['id'] in allowed]
    return ok(request, payload)


@router.post('/crawl-preview/amazon/import')
def amazon_import(body: AmazonPoolImportIn, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_button_permission("button:data_hub_crawl:run_crawl_task", "datahub:crawl:manage")),
                  _dataset_user: User = Depends(require_button_permission("button:data_hub_crawl:import_crawl_results", "datahub:dataset:manage"))):
    from app.services.amazon_pool_import import import_observations
    if not body.rights_confirmed:
        raise HTTPException(400, '请确认数据来源和用途符合所选数据集的许可说明')
    if body.dataset_id not in svc.authorized_dataset_ids(db, user):
        raise HTTPException(403, '当前账号无权访问该数据集')
    try:
        result = import_observations(db, user, body.dataset_id, body.token, body.asins)
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(400, str(exc))
    except Exception:
        db.rollback()
        raise
    return ok(request, result)


@router.get('/crawl-preview/amazon/observations/{dataset_id}')
def amazon_observations(dataset_id: int, request: Request, db: Session = Depends(get_db),
                        user: User = Depends(require_permission(P_VIEW))):
    if dataset_id not in svc.authorized_dataset_ids(db, user):
        raise HTTPException(403, '当前账号无权查看该数据集')
    rows = (db.query(StdRecord).filter(StdRecord.org_id == user.org_id,
            StdRecord.dataset_id == dataset_id, StdRecord.dedupe_key.like('AMZOBS:%'))
            .order_by(StdRecord.id.desc()).limit(200).all())
    return ok(request, [{'id': row.id, **(row.std_fields or {}), 'lineage_id': row.lineage_id,
                         'import_task_id': row.import_task_id} for row in rows])


# ---------------------------------------------------- 新采集策略：畅销榜 / 热门畅销词
class BestsellerRunIn(BaseModel):
    category: str | None = Field(default=None, max_length=60,
                                 description="类目 slug，如 electronics；留空取类目索引")
    limit: int = Field(default=50, ge=1, le=100)
    # 默认 8~12 秒：实测站点在请求过密时会返回 HTTP 200 的截断壳页（软限流）。
    min_delay: float = Field(default=8.0, ge=2.0, le=60.0)
    max_delay: float = Field(default=12.0, ge=2.0, le=120.0)
    timeout: float = Field(default=25.0, gt=0, le=120.0)
    crawl_task_id: int | None = Field(default=None, ge=1)


class KeywordRunIn(BaseModel):
    seeds: list[str] = Field(default_factory=list, max_length=20)
    page: int = Field(default=1, ge=1, le=10)
    min_delay: float = Field(default=8.0, ge=2.0, le=60.0)
    max_delay: float = Field(default=12.0, ge=2.0, le=120.0)
    timeout: float = Field(default=25.0, gt=0, le=120.0)
    crawl_task_id: int | None = Field(default=None, ge=1)


@router.get("/crawl-strategies")
def list_crawl_strategies(request: Request, user: User = Depends(require_permission(P_VIEW))):
    """可用的采集策略清单（前端据此渲染选项，不写死在前端）。"""
    return ok(request, [
        {"strategy": "BESTSELLERS", "label": "畅销榜（Best Sellers）",
         "description": "抓类目畅销榜，返回名次、ASIN、标题、评分、评论数与价格；数据取自榜单页实际内容。",
         "params": ["category", "limit"],
         "compliance": "Amazon robots.txt 允许 /gp/bestsellers 路径。"},
        {"strategy": "KEYWORDS", "label": "热门畅销词（自然流量词）",
         "description": "对种子词抓搜索结果页，解析页面「相关搜索」区块，得到平台给出的自然流量词。",
         "params": ["seeds", "page"],
         "compliance": ("Amazon robots.txt 允许 /s 搜索页；页面不提供搜索量，"
                        "因此结果不含搜索量，也不做任何估算。")},
    ])


@router.post("/crawl-strategies/bestsellers/run")
def run_bestsellers_strategy(body: BestsellerRunIn, request: Request,
                             db: Session = Depends(get_db),
                             user: User = Depends(require_button_permission("button:data_hub_crawl:run_crawl_task", "datahub:crawl:manage"))):
    """真实抓取畅销榜。失败时如实返回失败原因，不返回任何占位数据。"""
    from app.services import crawl_strategies as cs
    try:
        result = cs.run_bestsellers(
            db, user.org_id, category=body.category, limit=body.limit,
            min_delay=body.min_delay, max_delay=body.max_delay,
            timeout=body.timeout, crawl_task_id=body.crawl_task_id)
    except cs.CrawlStrategyError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not result.get("ok"):
        return ok(request, result, result.get("note") or "抓取失败")
    # 两种返回形态要给不同的提示：类目索引不是榜单条目，别让用户以为「抓到了空数据」。
    if result.get("mode") == "CATEGORY_INDEX":
        return ok(request, result, result.get("note") or
                  f"已获取 {result['count']} 个可抓类目（类目索引）；填写类目 slug 后再执行可抓榜单条目")
    return ok(request, result, f"已抓取 {result['count']} 条，写入观测 {result.get('stored', 0)} 条")


@router.post("/crawl-strategies/keywords/run")
def run_keywords_strategy(body: KeywordRunIn, request: Request,
                           db: Session = Depends(get_db),
                           user: User = Depends(require_button_permission("button:data_hub_crawl:run_crawl_task", "datahub:crawl:manage"))):
    """真实抓取热门畅销词（自然流量词）。"""
    from app.services import crawl_strategies as cs
    try:
        result = cs.run_keywords(
            db, user.org_id, seeds=body.seeds, page=body.page,
            min_delay=body.min_delay, max_delay=body.max_delay,
            timeout=body.timeout, crawl_task_id=body.crawl_task_id)
    except cs.CrawlStrategyError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not result.get("ok"):
        return ok(request, result, result.get("note") or "未取到关键词")
    return ok(request, result, f"已抓取 {result['count']} 个自然流量词，写入观测 {result.get('stored', 0)} 条")


@router.get("/crawl-strategies/keywords")
def list_observed_keywords(request: Request, db: Session = Depends(get_db),
                            user: User = Depends(require_permission(P_VIEW)),
                            seed: str | None = None, limit: int = 200):
    """已观测到的热门畅销词。"""
    from app.services import crawl_strategies as cs
    return ok(request, cs.list_keywords(db, user.org_id, seed=seed, limit=limit))


@router.get("/crawl-strategies/keywords/summary")
def keyword_summary(request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_permission(P_VIEW))):
    """热门畅销词概览：按种子词统计，并列出被多个种子词共同带出的高频词。"""
    from app.services import crawl_strategies as cs
    return ok(request, cs.keyword_summary(db, user.org_id))


@router.get("/crawl-strategies/rankings")
def list_observed_rankings(request: Request, db: Session = Depends(get_db),
                           user: User = Depends(require_permission(P_VIEW)),
                           category: str | None = None, limit: int = 200):
    """已观测到的畅销榜条目。"""
    from app.services import crawl_strategies as cs
    return ok(request, cs.list_rankings(db, user.org_id, category=category, limit=limit))


@router.get("/crawl-tasks")
def list_crawl_tasks(request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_permission(P_VIEW))):
    rows = db.query(CrawlTask).filter(CrawlTask.org_id == user.org_id).order_by(CrawlTask.id).all()
    return ok(request, [svc.crawl_dict(t) for t in rows])


@router.post("/crawl-tasks")
def create_crawl_task(request: Request, body: CrawlIn, db: Session = Depends(get_db),
                      user: User = Depends(require_button_permission("button:data_hub_crawl:create_crawl_task", "datahub:crawl:manage"))):
    try:
        obj = svc.create_crawl_task(db, user.org_id, user, body.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    db.commit()
    return ok(request, svc.crawl_dict(obj))


class CrawlPageIn(BaseModel):
    """一页采集结果。抓取失败也要回传（带 value_state），让系统能区分「没抓到」和「价格为 0」。"""
    url: str
    http_status: int | None = None
    source_time: str | None = None
    value_state: str | None = Field(None, pattern="^(OBSERVED|MISSING|FETCH_FAILED|ZERO|BLOCKED)$")
    parsed: dict = Field(default_factory=dict)
    raw: dict | None = None
    quality_flags: dict | None = None
    note: str | None = None


class CrawlIngestIn(BaseModel):
    adapter: str = "external"
    pages: list[CrawlPageIn]


@router.post("/crawl-tasks/{task_id}/ingest")
def ingest_crawl(request: Request, task_id: int, body: CrawlIngestIn,
                 db: Session = Depends(get_db),
                 user: User = Depends(require_button_permission("button:data_hub_crawl:run_crawl_task", "datahub:crawl:manage"))):
    """外部爬虫回传入口（scripts/crawlers）：合规闸门 + 标准化 + 统一资产 + 质量 + 版本。

    只接受真实抓到的页面；`value_state != OBSERVED` 的页面只留痕不生成商品。
    """
    try:
        result = svc.ingest_crawl_pages(db, user.org_id, task_id,
                                        body.model_dump(), user)
    except PermissionError as exc:
        db.rollback()
        raise HTTPException(403, str(exc))
    except ValueError as exc:
        db.rollback()
        raise HTTPException(400, str(exc))
    db.commit()
    return ok(request, result)


@router.post("/crawl-tasks/{task_id}/run")
def run_crawl(request: Request, task_id: int, db: Session = Depends(get_db),
              user: User = Depends(require_button_permission("button:data_hub_crawl:run_crawl_task", "datahub:crawl:manage"))):
    try:
        result = svc.run_crawl_task(db, user.org_id, task_id, user)
    except PermissionError as exc:
        db.rollback()
        raise HTTPException(403, str(exc))
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    db.commit()
    return ok(request, result)


@router.get("/crawl-tasks/{task_id}/records")
def crawl_records(request: Request, task_id: int, db: Session = Depends(get_db),
                  user: User = Depends(require_permission(P_VIEW))):
    rows = (db.query(CrawlRecord).filter(CrawlRecord.org_id == user.org_id,
                                         CrawlRecord.crawl_task_id == task_id)
            .order_by(CrawlRecord.id.desc()).all())
    return ok(request, [{"id": r.id, "url": r.url, "http_status": r.http_status,
                         "fetched_at": r.fetched_at, "source_time": r.source_time,
                         "raw_values": r.raw_values, "parsed_fields": r.parsed_fields,
                         "quality_flags": r.quality_flags, "note": r.note} for r in rows])


# ------------------------------------------------------------------ 标准 / 清洗
@router.get("/standards")
def standards(request: Request, db: Session = Depends(get_db),
              user: User = Depends(require_permission(P_VIEW))):
    return ok(request, {
        "std_fields": [{"field": f, "label": l} for f, l in svc.STD_FIELDS],
        "rules": [
            {"code": "title_required", "desc": "标题必填", "level": "ERROR"},
            {"code": "price_numeric", "desc": "价格必须为数字且非负", "level": "ERROR"},
            {"code": "gtin_checksum", "desc": "GTIN/UPC/EAN 校验位", "level": "ERROR"},
            {"code": "currency_supported", "desc": "币种必须在汇率表内", "level": "ERROR"},
            {"code": "bundle_integer", "desc": "套装件数为正整数", "level": "ERROR"},
            {"code": "unknown_not_zero", "desc": "未知值留空，禁止填 0", "level": "ERROR"},
            {"code": "zero_value_flag", "desc": "真实零值单独标记", "level": "WARN"},
            {"code": "dedupe_keep_both", "desc": "重复只标记不合并，保留原始记录", "level": "WARN"},
        ],
        "mapping_version": "m1", "cleaning_rule_version": "dh-std-v1",
        "fx": {"table": svc.FX_TO_CNY, "source": svc.FX_SOURCE},
    })


@router.get("/pipeline")
def pipeline(request: Request, db: Session = Depends(get_db),
             user: User = Depends(require_permission(P_VIEW))):
    org = user.org_id
    raw = db.query(RawDataAsset).filter(RawDataAsset.org_id == org).count()
    std = db.query(StdRecord).filter(StdRecord.org_id == org).count()
    exc = db.query(StdRecord).filter(StdRecord.org_id == org, StdRecord.status == "EXCEPTION").count()
    uni = db.query(UnifiedProduct).filter(UnifiedProduct.org_id == org).count()
    layers = [
        {"layer": "RAW", "label": "原始数据层", "count": raw,
         "note": "原始文件/API 响应/页面原件，只追加不覆盖"},
        {"layer": "STANDARDIZED", "label": "标准化层", "count": std - exc,
         "note": "字段统一、单位换算、校验通过"},
        {"layer": "EXCEPTION", "label": "异常区", "count": exc,
         "note": "清洗失败，可人工修正后重跑"},
        {"layer": "UNIFIED", "label": "统一资产层", "count": uni,
         "note": "跨来源归并，挂 global_product_id"},
        {"layer": "APPLICATION", "label": "业务应用层", "count":
            db.query(DataLineage).filter(DataLineage.org_id == org,
                                         DataLineage.consumed_by.isnot(None)).count(),
         "note": "选品/研发/Agent 经统一数据服务调用，留有 consumed_by 痕迹"},
    ]
    return ok(request, {"layers": layers,
                        "rule_version": "dh-std-v1",
                        "exceptions": [svc.std_record_dict(r) for r in svc.list_exceptions(db, org)[:50]]})


@router.get("/exceptions")
def list_exceptions(request: Request, dataset_id: int | None = None, db: Session = Depends(get_db),
                    user: User = Depends(require_permission(P_VIEW))):
    rows = svc.list_exceptions(db, user.org_id, dataset_id)
    return ok(request, [svc.std_record_dict(r) for r in rows])


@router.post("/exceptions/{record_id}/fix")
def fix_exception(request: Request, record_id: int, body: FixIn, db: Session = Depends(get_db),
                  user: User = Depends(require_button_permission("button:data_hub_cleaning:fix_quality", "datahub:quality:fix"))):
    try:
        result = svc.fix_exception(db, user.org_id, record_id, body.patch, user.id)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    db.commit()
    return ok(request, result)


# ------------------------------------------------------------------ 商品资产 / 身份
@router.get("/products")
def list_products(request: Request, pool_id: int | None = None, country: str | None = None,
                  platform: str | None = None, access_method: str | None = None,
                  q: str | None = None, page: int = 1, page_size: int = 20,
                  db: Session = Depends(get_db), user: User = Depends(require_permission(P_VIEW))):
    query = db.query(UnifiedProduct).filter(UnifiedProduct.org_id == user.org_id)
    if pool_id:
        query = query.filter(UnifiedProduct.pool_id == pool_id)
    if country:
        query = query.filter(UnifiedProduct.country_code == country)
    if platform:
        query = query.filter(UnifiedProduct.platform_code == platform)
    if access_method:
        query = query.filter(UnifiedProduct.access_method == access_method)
    if q:
        query = query.filter(UnifiedProduct.title.like(f"%{q}%"))
    total = query.count()
    rows = query.order_by(UnifiedProduct.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return paginated(request, [svc.unified_dict(r) for r in rows], total, page, page_size)


@router.get("/products/{product_id}")
def get_product(request: Request, product_id: int, db: Session = Depends(get_db),
                user: User = Depends(require_permission(P_VIEW))):
    r = db.query(UnifiedProduct).filter(UnifiedProduct.id == product_id,
                                        UnifiedProduct.org_id == user.org_id).first()
    if not r:
        raise HTTPException(404, "商品不存在")
    data = svc.unified_dict(r)
    identity = db.query(ProductIdentity).filter(ProductIdentity.id == r.global_product_id).first()
    data["identity"] = ({"global_product_id": identity.global_product_id,
                         "identity_type": identity.identity_type, "status": identity.status,
                         "title": identity.title, "brand": identity.brand,
                         "model": identity.model, "gtin": identity.gtin} if identity else None)
    mappings = db.query(ProductSourceMapping).filter(
        ProductSourceMapping.org_id == user.org_id,
        ProductSourceMapping.unified_product_id == r.id).all()
    data["mappings"] = [svc.mapping_dict(m) for m in mappings]
    lin = db.query(DataLineage).filter(DataLineage.id == r.lineage_id).first()
    data["lineage"] = svc.lineage_dict(db, lin) if lin else None
    return ok(request, data)


@router.get("/identity/mappings")
def identity_mappings(request: Request, status: str | None = None, page: int = 1, page_size: int = 20,
                      db: Session = Depends(get_db), user: User = Depends(require_permission(P_VIEW))):
    q = db.query(ProductSourceMapping).filter(ProductSourceMapping.org_id == user.org_id)
    if status:
        q = q.filter(ProductSourceMapping.match_status == status)
    total = q.count()
    rows = q.order_by(ProductSourceMapping.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return paginated(request, [svc.mapping_dict(m) for m in rows], total, page, page_size)


@router.get("/identity/identities")
def identities(request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_permission(P_VIEW))):
    rows = (db.query(ProductIdentity).filter(ProductIdentity.org_id == user.org_id)
            .order_by(ProductIdentity.id.desc()).limit(200).all())
    return ok(request, [{"global_product_id": r.global_product_id, "id": r.id,
                         "identity_type": r.identity_type, "title": r.title, "brand": r.brand,
                         "model": r.model, "gtin": r.gtin, "bundle_pieces": r.bundle_pieces,
                         "status": r.status, "mappings": db.query(ProductSourceMapping).filter(
                             ProductSourceMapping.org_id == user.org_id,
                             ProductSourceMapping.global_product_id == r.global_product_id).count()}
                        for r in rows])


@router.post("/identity/mappings/{mapping_id}/confirm")
def confirm_mapping(request: Request, mapping_id: int, body: ConfirmIn,
                    db: Session = Depends(get_db),
                    user: User = Depends(require_button_permission("button:data_hub_products:confirm_identity", "datahub:identity:confirm"))):
    try:
        data = svc.confirm_match(db, user.org_id, mapping_id, body.action, user.id, body.note)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    db.commit()
    return ok(request, data)


# ------------------------------------------------------------------ 质量 / 血缘
@router.get("/quality")
def quality(request: Request, dataset_id: int | None = None, db: Session = Depends(get_db),
            user: User = Depends(require_permission("datahub:quality:view"))):
    q = db.query(DataQualityReport).filter(DataQualityReport.org_id == user.org_id)
    if dataset_id:
        q = q.filter(DataQualityReport.dataset_id == dataset_id)
    rows = q.order_by(DataQualityReport.id.desc()).limit(30).all()
    latest = rows[0] if rows else None
    return ok(request, {
        "latest": ({"id": latest.id, "scope_type": latest.scope_type, "scope_id": latest.scope_id,
                    "overall": latest.overall_score, "status": latest.status,
                    "dimensions": latest.dimensions, "metrics": latest.metrics,
                    "issues": latest.issues, "checked_at": latest.checked_at} if latest else None),
        "weights": svc.QUALITY_WEIGHTS,
        "dimension_labels": {"completeness": "完整性", "accuracy": "准确性",
                             "consistency": "一致性", "uniqueness": "唯一性",
                             "timeliness": "时效性", "credibility": "可信度"},
        "history": [{"id": r.id, "overall": r.overall_score, "status": r.status,
                     "scope_type": r.scope_type, "scope_id": r.scope_id,
                     "checked_at": r.checked_at} for r in rows],
    })


@router.get("/lineage/{lineage_id}")
def get_lineage(request: Request, lineage_id: int, db: Session = Depends(get_db),
                user: User = Depends(require_permission("datahub:lineage:view"))):
    lin = db.query(DataLineage).filter(DataLineage.id == lineage_id,
                                      DataLineage.org_id == user.org_id).first()
    if not lin:
        raise HTTPException(404, "血缘记录不存在")
    return ok(request, svc.lineage_dict(db, lin))


@router.get("/lineage")
def list_lineage(request: Request, entity_type: str | None = None, page: int = 1, page_size: int = 20,
                 db: Session = Depends(get_db),
                 user: User = Depends(require_permission("datahub:lineage:view"))):
    q = db.query(DataLineage).filter(DataLineage.org_id == user.org_id)
    if entity_type:
        q = q.filter(DataLineage.entity_type == entity_type)
    total = q.count()
    rows = q.order_by(DataLineage.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return paginated(request, [svc.lineage_dict(db, r) for r in rows], total, page, page_size)


# ------------------------------------------------------------------ 权限
@router.get("/permissions")
def list_permissions(request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_permission("datahub:permission:grant"))):
    rows = db.query(DataPermission).filter(DataPermission.org_id == user.org_id).all()
    datasets = {d.id: d for d in db.query(Dataset).filter(Dataset.org_id == user.org_id).all()}
    return ok(request, [{"id": p.id, "dataset_id": p.dataset_id,
                         "dataset": datasets[p.dataset_id].dataset_code if p.dataset_id in datasets else None,
                         "dataset_scope": datasets[p.dataset_id].access_scope if p.dataset_id in datasets else None,
                         "subject_type": p.subject_type, "subject_id": p.subject_id,
                         "subject_name": p.subject_name, "access_level": p.access_level,
                         "reason": p.reason, "created_at": p.created_at} for p in rows])


@router.post("/permissions")
def grant_permission(request: Request, body: PermissionIn, db: Session = Depends(get_db),
                     user: User = Depends(require_button_permission("button:data_hub_permission:grant_data_permission", "datahub:permission:grant"))):
    obj = DataPermission(org_id=user.org_id, granted_by=user.id, created_by=user.id,
                         **body.model_dump())
    db.add(obj)
    db.commit()
    return ok(request, {"id": obj.id, "dataset_id": obj.dataset_id,
                        "subject_type": obj.subject_type, "subject_id": obj.subject_id,
                        "access_level": obj.access_level})


@router.get("/access/products")
def access_products(request: Request, pool_type: str | None = None, country: str | None = None,
                    platform: str | None = None, access_method: str | None = None,
                    min_quality: float | None = None, since_days: int | None = None,
                    include_test_data: bool = False, module: str = "unknown",
                    db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """业务模块（选品 / 研发 / Agent）唯一读入口：租户隔离 + 数据集授权 + 质量过滤 + 留痕。"""
    data = svc.access_products(db, user, pool_type=pool_type, country=country,
                               platform=platform, access_method=access_method,
                               min_quality=min_quality, since_days=since_days,
                               include_test_data=include_test_data, module=module)
    db.commit()
    return ok(request, data)


@router.get("/access/test-tenant-isolation")
def tenant_isolation_demo(request: Request, db: Session = Depends(get_db),
                          user: User = Depends(require_permission(P_VIEW))):
    """验收 §10.9：企业数据集默认不跨租户 —— 返回本组织可见/不可见数据集明细。"""
    org = user.org_id
    datasets = db.query(Dataset).filter(Dataset.org_id == org).all()
    allowed = svc.authorized_dataset_ids(db, user)
    return ok(request, {
        "tenant_id": svc.tenant_code(org),
        "datasets": [{"id": d.id, "code": d.dataset_code, "access_scope": d.access_scope,
                      "tenant_id": d.tenant_id, "visible": d.id in allowed} for d in datasets],
        "visible": sum(1 for d in datasets if d.id in allowed),
        "hidden": sum(1 for d in datasets if d.id not in allowed),
        "rule": "PRIVATE 仅上传者/被授权者可见；TENANT 仅同租户；ORG 本组织；PUBLIC 全组织可见",
    })
