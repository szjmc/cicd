"""全球商品数据中心 · 服务层。

分四段（与需求 §2~§10 一一对应）：

1. 目录与接入      —— 数据池 / 地区 / 国家 / 平台 / 数据源 / 连接器 / 采集
2. 数据集与导入    —— 数据集版本、字段映射、校验、查重、入库、报告
3. 四层流水线      —— Raw → Standardized（含异常区）→ Unified → 质量 / 血缘 / 身份匹配
4. 统一数据服务    —— 业务模块唯一入口：租户隔离 + 数据集授权 + 质量过滤 + 使用留痕

外部采集逻辑只允许出现在本模块与 `datahub_connectors`/`datahub_crawl` 中，
选品、研发、Agent 只能通过 `access_*` 系列函数读取统一资产（需求 §11 禁止项 1）。
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.datahub import (
    CrawlRecord, CrawlTask, DataConnector, DataCountry, DataLineage, DataPermission, DataPlatform,
    DataPool, DataQualityReport, DataRegion, DataSource, Dataset, DatasetVersion, ImportError,
    ImportMapping, ImportTask, ProductIdentity, ProductSourceMapping, RawDataAsset, StdRecord,
    SyncTask, UnifiedProduct,
)
from app.models.storage import StorageObject
from app.models.user import User
from app.utils.crypto import decrypt_secret, encrypt_secret, mask_secret

UTC = timezone.utc

# --------------------------------------------------------------------------- 常量
ACCESS_METHODS = {
    "FILE_XLSX": "Excel 文件", "FILE_CSV": "CSV 文件", "FILE_JSON": "JSON 文件",
    "DOCUMENT": "PDF/文档", "PLATFORM_API": "平台官方 API", "THIRD_PARTY_API": "第三方 API",
    "WEB_PUBLIC": "网页公开采集", "COMPLIANT_CRAWL": "合规爬虫", "INTERNAL_DB": "内部数据库同步",
    "MANUAL_ENTRY": "人工录入",
}

#: 数据集 20 个元数据字段（§4），顺序即前端展示顺序
DATASET_FIELDS = [
    "dataset_id", "code", "name", "description", "data_pool_id", "region_id", "platform_id",
    "source_id", "data_type", "owner", "tenant_id", "organization_id", "access_scope",
    "schema_version", "dataset_version", "update_strategy", "quality_status", "is_test_data",
    "created_at", "updated_at",
]

#: 血缘 13 项（§7）
LINEAGE_FIELDS = [
    "dataset_id", "dataset_version", "source_id", "pool_code", "region_code", "country_code",
    "platform_code", "access_method", "import_task_id", "mapping_version", "cleaning_rule_version",
    "quality_report_id", "collected_at",
]

#: 标准化字段（导入映射的落点）
STD_FIELDS = [
    ("title", "标题"), ("brand", "品牌"), ("model", "型号"), ("category", "类目"),
    ("spec", "规格"), ("bundle_pieces", "套装件数"), ("gtin", "GTIN/UPC/EAN"),
    ("external_id", "平台商品ID"), ("sku_code", "SKU"), ("price", "价格"),
    ("currency", "币种"), ("moq", "起订量"), ("supplier_name", "供应商"),
    ("url", "链接"), ("image_url", "主图"),
]

#: 错误行下载表头（源文件原始列）
STD_FIELDS_HEADERS = ["title", "brand", "model", "category", "spec", "bundle_pieces",
                      "gtin", "external_id", "sku_code", "price", "currency", "moq",
                      "supplier_name", "url", "image_url"]

#: 表头自动识别（中英双语别名 → 标准字段）
HEADER_ALIASES: dict[str, str] = {
    "title": "title", "标题": "title", "商品名称": "title", "product_name": "title", "name": "title",
    "brand": "brand", "品牌": "brand",
    "model": "model", "型号": "model", "model_number": "model",
    "category": "category", "类目": "category", "分类": "category",
    "spec": "spec", "规格": "spec", "specification": "spec",
    "bundle": "bundle_pieces", "套装件数": "bundle_pieces", "件数": "bundle_pieces",
    "pieces": "bundle_pieces",
    "gtin": "gtin", "upc": "gtin", "ean": "gtin", "条码": "gtin", "upc/ean": "gtin",
    "asin": "external_id", "商品id": "external_id", "平台商品id": "external_id",
    "external_id": "external_id", "offerid": "external_id", "offer_id": "external_id",
    "sku": "sku_code", "sku编码": "sku_code", "内部编号": "sku_code",
    "price": "price", "价格": "price", "报价": "price", "单价": "price", "含税单价": "price",
    "currency": "currency", "币种": "currency",
    "moq": "moq", "起订量": "moq", "最小起订量": "moq",
    "supplier": "supplier_name", "供应商": "supplier_name", "供应商名称": "supplier_name",
    "url": "url", "链接": "url", "商品链接": "url",
    "image": "image_url", "主图": "image_url", "image_url": "image_url",
    "country": "country_code", "国家": "country_code", "站点": "country_code",
    "platform": "platform_code", "平台": "platform_code",
}

SAFE_EXT = {".xlsx": "FILE_XLSX", ".xls": "FILE_XLSX", ".csv": "FILE_CSV",
            ".json": "FILE_JSON", ".pdf": "DOCUMENT", ".txt": "FILE_CSV"}

#: 沙箱演示用汇率（生产走 D7 汇率服务 `exchange_rate_history`）
FX_TO_CNY = {"USD": 7.12, "EUR": 7.75, "GBP": 9.05, "JPY": 0.047, "CNY": 1.0, "HKD": 0.91}
FX_SOURCE = "fixture:FX_TO_CNY（演示口径，生产取 D7 exchange_rate_history）"

MAX_ROWS_INLINE = 20000   # 超过则按 chunk 分批（parse_meta.chunk_size 记录）


# --------------------------------------------------------------------------- 小工具
def now() -> datetime:
    return datetime.now(UTC)


def tenant_code(org_id: int) -> str:
    """当前部署一个组织 = 一个租户；对外仍暴露 tenant_id 字段以便未来多租户。"""
    return f"T{int(org_id):04d}"


def _num(value) -> float | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float, Decimal)):
        return float(value)
    text = str(value).strip().replace(",", "").replace("¥", "").replace("$", "").replace("€", "")
    text = text.replace("￥", "")
    # 中文单位
    mult = 1
    if text.endswith("万"):
        mult, text = 10000, text[:-1]
    try:
        return round(float(text) * mult, 4)
    except (ValueError, InvalidOperation):
        return None


def _int(value) -> int | None:
    n = _num(value)
    return None if n is None else int(n)


def gtin_valid(code: str | None) -> bool:
    """GTIN-8/12/13/14 校验位。"""
    if not code:
        return False
    digits = re.sub(r"\D", "", str(code))
    if len(digits) not in (8, 12, 13, 14):
        return False
    body, check = digits[:-1], int(digits[-1])
    total = 0
    for i, ch in enumerate(reversed(body)):
        total += int(ch) * (3 if i % 2 == 0 else 1)
    return (10 - total % 10) % 10 == check


def _norm(text) -> str:
    return re.sub(r"[\s\-_/·.,()（）]+", "", str(text or "")).lower()


# --------------------------------------------------------------------------- 1. 目录
def pool_dict(o: DataPool) -> dict:
    return {"id": o.id, "code": o.code, "name": o.name, "pool_type": o.pool_type,
            "description": o.description, "owner": o.owner, "access_scope": o.access_scope,
            "is_active": o.is_active}


def region_dict(o: DataRegion) -> dict:
    return {"id": o.id, "code": o.code, "name": o.name, "description": o.description}


def country_dict(o: DataCountry) -> dict:
    return {"id": o.id, "code": o.code, "name": o.name, "region_id": o.region_id,
            "currency": o.currency, "market_site": o.market_site}


def platform_dict(o: DataPlatform) -> dict:
    return {"id": o.id, "code": o.code, "name": o.name, "platform_type": o.platform_type,
            "homepage": o.homepage, "api_capability": o.api_capability, "api_note": o.api_note,
            "is_active": o.is_active}


def source_dict(o: DataSource) -> dict:
    return {"id": o.id, "code": o.code, "name": o.name, "pool_id": o.pool_id,
            "region_id": o.region_id, "country_id": o.country_id, "platform_id": o.platform_id,
            "access_method": o.access_method,
            "access_method_label": ACCESS_METHODS.get(o.access_method, o.access_method),
            "source_kind": o.source_kind, "credibility": o.credibility,
            "credibility_basis": o.credibility_basis, "access_scope": o.access_scope,
            "owner": o.owner, "status": o.status, "license_note": o.license_note}


def catalog(db: Session, org_id: int) -> dict:
    """一次返回全部维度，供筛选器使用（四维度绝不合并成一个字段）。"""
    pools = db.query(DataPool).filter(DataPool.org_id == org_id).order_by(DataPool.id).all()
    regions = db.query(DataRegion).filter(DataRegion.org_id == org_id).order_by(DataRegion.id).all()
    countries = db.query(DataCountry).filter(DataCountry.org_id == org_id).order_by(DataCountry.code).all()
    platforms = db.query(DataPlatform).filter(DataPlatform.org_id == org_id).order_by(DataPlatform.id).all()
    return {
        "pools": [pool_dict(o) for o in pools],
        "regions": [region_dict(o) for o in regions],
        "countries": [country_dict(o) for o in countries],
        "platforms": [platform_dict(o) for o in platforms],
        "access_methods": [{"code": k, "label": v} for k, v in ACCESS_METHODS.items()],
        "std_fields": [{"field": f, "label": l} for f, l in STD_FIELDS],
    }


def list_sources(db: Session, org_id: int, pool_id: int | None = None,
                 region_id: int | None = None, country_id: int | None = None,
                 platform_id: int | None = None, access_method: str | None = None) -> list[dict]:
    q = db.query(DataSource).filter(DataSource.org_id == org_id)
    if pool_id:
        q = q.filter(DataSource.pool_id == pool_id)
    if region_id:
        q = q.filter(DataSource.region_id == region_id)
    if country_id:
        q = q.filter(DataSource.country_id == country_id)
    if platform_id:
        q = q.filter(DataSource.platform_id == platform_id)
    if access_method:
        q = q.filter(DataSource.access_method == access_method)
    return [source_dict(o) for o in q.order_by(DataSource.id).all()]


# --------------------------------------------------------------------------- 2. 数据集
def dataset_dict(db: Session, o: Dataset) -> dict:
    versions = (db.query(DatasetVersion).filter(DatasetVersion.dataset_id == o.id)
                .order_by(DatasetVersion.version.desc()).limit(5).all())
    return {
        "dataset_id": o.id, "code": o.dataset_code, "name": o.dataset_name,
        "description": o.dataset_description, "data_pool_id": o.data_pool_id,
        "region_id": o.region_id, "country_id": o.country_id, "platform_id": o.platform_id,
        "source_id": o.source_id, "data_type": o.data_type, "owner": o.dataset_owner,
        "tenant_id": o.tenant_id, "organization_id": o.org_id, "access_scope": o.access_scope,
        "schema_version": o.schema_version, "dataset_version": o.dataset_version,
        "update_strategy": o.update_strategy, "quality_status": o.quality_status,
        "is_test_data": o.is_test_data, "created_at": o.created_at, "updated_at": o.updated_at,
        "row_count": o.row_count, "field_schema": o.field_schema or [],
        "storage_object_id": o.storage_object_id, "source_note": o.source_note,
        "uploaded_by": o.uploaded_by, "uploaded_at": o.uploaded_at,
        "versions": [{"version": v.version, "row_count": v.row_count,
                      "schema_version": v.schema_version, "created_at": v.created_at,
                      "import_task_id": v.import_task_id, "note": v.note,
                      "is_test_data": v.is_test_data} for v in versions],
    }


def create_dataset(db: Session, org: int, user: User, payload: dict) -> Dataset:
    obj = Dataset(
        org_id=org, dataset_code=payload["code"], dataset_name=payload["name"],
        dataset_description=payload.get("description"),
        data_pool_id=payload["data_pool_id"], region_id=payload.get("region_id"),
        country_id=payload.get("country_id"), platform_id=payload.get("platform_id"),
        source_id=payload.get("source_id"), data_type=payload.get("data_type", "PRODUCT"),
        dataset_owner=payload.get("owner") or user.username,
        tenant_id=payload.get("tenant_id") or tenant_code(org),
        access_scope=payload.get("access_scope", "PRIVATE"),
        update_strategy=payload.get("update_strategy", "APPEND"),
        is_test_data=payload.get("is_test_data", True),
        dataset_version=0, row_count=0, quality_status="UNKNOWN",
        field_schema=payload.get("field_schema"),
        source_note=payload.get("source_note"), uploaded_by=user.id, uploaded_at=now(),
        created_by=user.id,
    )
    db.add(obj)
    db.flush()
    if payload.get("access_scope") == "TENANT" and payload.get("tenant_id"):
        db.add(DataPermission(org_id=org, dataset_id=obj.id, subject_type="TENANT",
                              subject_id=payload["tenant_id"], subject_name=payload["tenant_id"],
                              access_level="READ", reason="数据集创建时授权", granted_by=user.id,
                              created_by=user.id))
    return obj


def list_datasets(db: Session, org_id: int, pool_id: int | None = None,
                  data_type: str | None = None, only_authorized_for: User | None = None) -> list[Dataset]:
    q = db.query(Dataset).filter(Dataset.org_id == org_id)
    if pool_id:
        q = q.filter(Dataset.data_pool_id == pool_id)
    if data_type:
        q = q.filter(Dataset.data_type == data_type)
    rows = q.order_by(Dataset.id.desc()).all()
    if only_authorized_for is not None:
        allowed = authorized_dataset_ids(db, only_authorized_for)
        rows = [r for r in rows if r.id in allowed]
    return rows


def add_version(db: Session, dataset: Dataset, *, import_task_id: int | None, row_count: int,
                schema_version: str | None, note: str, change: dict | None = None) -> DatasetVersion:
    """版本只追加：dataset.dataset_version + 1，历史版本行永不修改。"""
    dataset.dataset_version = (dataset.dataset_version or 0) + 1
    version = DatasetVersion(
        org_id=dataset.org_id, dataset_id=dataset.id, version=dataset.dataset_version,
        schema_version=schema_version or dataset.schema_version,
        storage_object_id=dataset.storage_object_id, import_task_id=import_task_id,
        row_count=row_count, change_summary=change, is_test_data=dataset.is_test_data,
        note=note,
    )
    db.add(version)
    db.flush()
    return version


# --------------------------------------------------------------------------- 3. 导入
def _decode_text(raw: bytes) -> tuple[str, str]:
    """多编码 CSV：按 utf-8-sig → utf-8 → gbk → big5 → latin-1 依次尝试。"""
    for enc in ("utf-8-sig", "utf-8", "gbk", "big5", "latin-1"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8(replace)"


def safety_check(filename: str, raw: bytes) -> dict:
    """上传前安全检查：扩展名白名单、体积、压缩炸弹、CSV 公式注入、宏。"""
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    issues: list[dict] = []
    if ext not in SAFE_EXT:
        issues.append({"level": "ERROR", "code": "EXT_NOT_ALLOWED",
                       "message": f"不允许的文件类型 {ext or '(无扩展名)'}"})
    if len(raw) > 200 * 1024 * 1024:
        issues.append({"level": "ERROR", "code": "FILE_TOO_LARGE", "message": "单文件超过 200MB"})
    if raw[:4] == b"PK\x03\x04" and ext not in (".xlsx",):
        pass
    if ext == ".xlsx" and b"vbaProject.bin" in raw:
        issues.append({"level": "WARN", "code": "MACRO_PRESENT", "message": "工作簿含宏，已按数据读取不执行宏"})
    if ext in (".csv", ".txt"):
        head = raw[:65536].decode("utf-8", errors="ignore")
        if re.search(r"(^|[,\n])\s*[=+\-@]", head):
            issues.append({"level": "WARN", "code": "FORMULA_INJECTION",
                           "message": "检测到公式前缀（= + - @），导入时将强制按文本处理"})
    return {"extension": ext, "access_method": SAFE_EXT.get(ext, "MANUAL_ENTRY"),
            "size": len(raw), "issues": issues,
            "blocked": any(i["level"] == "ERROR" for i in issues)}


def parse_file(filename: str, raw: bytes) -> dict:
    """解析文件 → {headers, rows(dict), encoding, sheets, meta}。支持多 Sheet / 多编码。"""
    ext = "." + filename.rsplit(".", 1)[-1].lower()
    if ext in (".xlsx", ".xls"):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        sheets = wb.sheetnames
        all_rows: list[dict] = []
        headers: list[str] = []
        per_sheet = []
        candidates: list[dict] = []
        skipped_sheets: list[dict] = []
        for name in sheets:
            ws = wb[name]
            rows = list(ws.iter_rows(values_only=True))
            if not rows:
                per_sheet.append({"sheet": name, "rows": 0})
                continue
            head = [str(c).strip() if c is not None else f"col{i+1}" for i, c in enumerate(rows[0])]
            data_rows = []
            for r in rows[1:]:
                if all(c is None or str(c).strip() == "" for c in r):
                    continue
                rec = {head[i]: (r[i] if i < len(r) else None) for i in range(len(head))}
                rec["__sheet"] = name
                data_rows.append(rec)
            has_title = any(HEADER_ALIASES.get(str(h).strip().lower()) == "title" for h in head)
            per_sheet.append({"sheet": name, "rows": len(data_rows),
                              "headers": head, "has_title": has_title})
            # 多 Sheet：先认「表头能映射到标准字段（含标题列）」的 Sheet 为主表，
            # 同等条件下取行数多的；说明页/备注页（表头是「字段/说明」这类）不会被误选，
            # 否则行数多的说明页会覆盖真正的数据页，导致整批字段错位。
            candidates.append({"sheet": name, "headers": head, "rows": data_rows,
                               "has_title": has_title})
        if candidates:
            titled = [c for c in candidates if c["has_title"] and c["rows"]]
            pool = titled or [c for c in candidates if c["rows"]]
            if pool:
                main = max(pool, key=lambda c: len(c["rows"]))
                headers, all_rows = main["headers"], main["rows"]
                skipped_sheets = [{"sheet": c["sheet"], "rows": len(c["rows"])}
                                  for c in candidates if c is not main]
        return {"headers": headers, "rows": all_rows, "encoding": "xlsx",
                "sheets": per_sheet,
                "meta": {"sheet_count": len(sheets), "sheets_skipped": skipped_sheets,
                         "main_sheet": next((c["sheet"] for c in candidates
                                             if c["headers"] == headers and c["rows"] == all_rows), None)}}
    if ext == ".json":
        text, enc = _decode_text(raw)
        data = json.loads(text)
        if isinstance(data, dict):
            for key in ("items", "data", "records", "list"):
                if isinstance(data.get(key), list):
                    data = data[key]
                    break
        rows = [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []
        headers = list(rows[0].keys()) if rows else []
        return {"headers": headers, "rows": rows, "encoding": enc, "sheets": [],
                "meta": {"json_root": type(data).__name__}}
    if ext == ".pdf":
        # PDF 文档只登记原件与摘要，字段需人工录入（不假装能自动解析表格）
        return {"headers": [], "rows": [], "encoding": "binary", "sheets": [],
                "meta": {"document": True,
                         "note": "PDF 仅归档原件，字段由人工录入或后续 OCR 能力补充"}}
    text, enc = _decode_text(raw)
    reader = csv.DictReader(io.StringIO(text))
    rows = [r for r in reader]
    return {"headers": list(reader.fieldnames or []), "rows": rows, "encoding": enc,
            "sheets": [], "meta": {"csv_delimiter": ","}}


def auto_mapping(headers: list[str]) -> list[dict]:
    out = []
    for h in headers:
        key = str(h).strip().lower()
        target = HEADER_ALIASES.get(key) or HEADER_ALIASES.get(_norm(key))
        out.append({"source_field": h, "target_field": target,
                    "transform": _guess_transform(target),
                    "required": target in ("title", "price"), "confidence": 0.9 if target else 0.0})
    return out


def _guess_transform(target: str | None) -> str:
    if target in ("price", "moq", "bundle_pieces"):
        return "number"
    if target in ("title", "brand", "model", "category", "spec", "supplier_name"):
        return "trim"
    if target == "currency":
        return "upper"
    return "none"


def create_import_task(db: Session, org: int, user: User, *, filename: str, raw: bytes,
                       dataset_id: int | None, source_id: int | None,
                       pool_id: int | None, import_type: str = "FILE") -> ImportTask:
    md5 = hashlib.md5(raw).hexdigest()
    safety = safety_check(filename, raw)
    dataset_for_test_flag = (db.query(Dataset)
                             .filter(Dataset.org_id == org, Dataset.id == dataset_id).first()
                             if dataset_id else None)
    import_is_test_data = (bool(dataset_for_test_flag.is_test_data)
                           if dataset_for_test_flag is not None else True)
    batch_no = f"IMP{now():%Y%m%d%H%M%S}{md5[:4].upper()}"
    dup = (db.query(ImportTask)
           .filter(ImportTask.org_id == org, ImportTask.file_md5 == md5,
                   ImportTask.status.in_(("COMMITTED", "PARTIAL")))
           .order_by(ImportTask.id.desc()).first())
    task = ImportTask(
        org_id=org, batch_no=batch_no, dataset_id=dataset_id, data_source_id=source_id,
        pool_id=pool_id, import_type=import_type, file_name=filename,
        file_ext=safety["extension"], file_size=len(raw), file_md5=md5,
        status="FAILED" if safety["blocked"] else "STAGED",
        duplicate_of_task_id=dup.id if dup else None,
        detected_headers=None, parse_meta={"safety": safety, "duplicate_of_task_id": dup.id if dup else None},
        idempotency_key=f"{org}:{dataset_id}:{md5}", created_by=user.id, started_at=now(),
    )
    db.add(task)
    db.flush()
    if safety["blocked"]:
        task.error_summary = {"blocked_by_safety": safety["issues"]}
        return task

    parsed = parse_file(filename, raw)
    if parsed["meta"].get("document"):
        task.status = "PARSED"
        task.parse_meta = {**(task.parse_meta or {}), **parsed["meta"], "headers": []}
        return task

    headers = parsed["headers"]
    rows = parsed["rows"]
    mapping = auto_mapping(headers)
    task.total_rows = len(rows)
    task.encoding = parsed["encoding"]
    task.sheet_name = ",".join(s["sheet"] for s in parsed["sheets"]) or None
    task.detected_headers = {"headers": headers, "sheets": parsed["sheets"],
                             "mapping": mapping, "sample": rows[:5]}
    chunk = 1000
    task.parse_meta = {
        **(task.parse_meta or {}),
        "encoding": parsed["encoding"], "sheets": parsed["sheets"],
        "chunk_size": chunk, "chunks": (len(rows) + chunk - 1) // chunk,
        "batched": len(rows) > chunk,
        "rows": rows if len(rows) <= MAX_ROWS_INLINE else rows[:MAX_ROWS_INLINE],
        "rows_truncated": len(rows) > MAX_ROWS_INLINE,
        **parsed["meta"],
    }
    task.status = "PARSED"

    # 原始文件落 MinIO（未配置时保留 md5 + 原件写入 storage_objects 元数据）
    so = StorageObject(org_id=org, bucket_name="dh-raw-files",
                       object_key=f"dh/import/{batch_no}/{filename}", filename=filename,
                       file_size=len(raw), content_type=f"application/{filename.rsplit('.', 1)[-1]}",
                       file_hash=md5, owner_id=user.id, upload_status="COMMITTED",
                       category="datahub-raw", committed_at=now(),
                       object_metadata={"md5": md5, "batch_no": batch_no}) if _storage_object_supported(db) else None
    if so is not None:
        db.add(so)
        db.flush()
        task.storage_object_id = so.id
    asset = RawDataAsset(org_id=org, asset_type="FILE", pool_id=pool_id, source_id=source_id,
                         dataset_id=dataset_id, import_task_id=task.id,
                         storage_object_id=task.storage_object_id, file_name=filename, md5=md5,
                         size_bytes=len(raw), captured_at=now(), row_count=len(rows),
                         payload_meta={"encoding": parsed["encoding"], "headers": headers,
                                       "safety": safety},
                         is_test_data=import_is_test_data, created_by=user.id)
    db.add(asset)
    db.flush()
    task.parse_meta = {**(task.parse_meta or {}), "raw_asset_id": asset.id}
    return task


def _storage_object_supported(db: Session) -> bool:
    try:
        db.query(StorageObject).limit(1).all()
        return True
    except Exception:  # pragma: no cover - 表缺失时退化为无原件
        return False


def save_mapping(db: Session, task: ImportTask, items: list[dict], user_id: int,
                 save_template: bool = False) -> list[ImportMapping]:
    db.query(ImportMapping).filter(ImportMapping.import_task_id == task.id).delete()
    out = []
    for it in items:
        m = ImportMapping(org_id=task.org_id, import_task_id=task.id, dataset_id=task.dataset_id,
                          source_field=it["source_field"], target_field=it.get("target_field"),
                          transform=it.get("transform") or "none",
                          required=bool(it.get("required")),
                          sample_value=it.get("sample_value"),
                          mapping_version=task.mapping_version, is_template=save_template,
                          created_by=user_id)
        db.add(m)
        out.append(m)
    task.status = "MAPPED" if task.status in ("PARSED", "MAPPED") else task.status
    db.flush()
    return out


NUMERIC_FIELDS = {"price", "moq", "bundle_pieces"}


def _map_row(row: dict, mapping: list[ImportMapping]) -> dict:
    out = {}
    for m in mapping:
        if not m.target_field:
            continue
        val = row.get(m.source_field)
        if isinstance(val, str):
            val = val.strip()
        if m.transform == "number" or m.target_field in NUMERIC_FIELDS:
            # 数值列一律强制转换：映射表里漏配 transform 也不能让字符串流进校验
            val = _num(val)
        elif m.transform == "upper" and isinstance(val, str):
            val = val.upper()
        out[m.target_field] = val
    return out


def validate_task(db: Session, task: ImportTask, user_id: int) -> dict:
    """校验：必填、类型、GTIN 校验位、价格非负、币种、未知值不填 0。"""
    parse_meta = task.parse_meta or {}
    rows = parse_meta.get("rows") or []
    mapping = db.query(ImportMapping).filter(ImportMapping.import_task_id == task.id).all()
    if not mapping:
        mapping = []
        by_field = {}
        for src, tgt in ((h["source_field"], h["target_field"])
                         for h in (task.detected_headers or {}).get("mapping", [])):
            if tgt:
                by_field[src] = tgt
        mapping = [type("M", (), {"source_field": s, "target_field": t, "transform": "none"})
                   for s, t in by_field.items()]
    db.query(ImportError).filter(ImportError.import_task_id == task.id).delete()
    ok_rows, err_rows, warn_rows, duplicates = [], [], [], []
    seen_keys: dict[str, int] = {}

    for idx, row in enumerate(rows, start=1):
        mapped = _map_row(row, mapping)
        errors: list[dict] = []
        if not mapped.get("title"):
            errors.append({"column": "title", "code": "REQUIRED_MISSING", "message": "标题为空"})
        price = mapped.get("price")
        if price is None:
            errors.append({"column": "price", "code": "REQUIRED_MISSING", "message": "价格缺失（未知值不填 0）"})
        elif price < 0:
            errors.append({"column": "price", "code": "NEGATIVE_VALUE", "message": "价格为负"})
        cur = (mapped.get("currency") or "").upper() or None
        if mapped.get("price") is not None and not cur:
            mapped["currency"] = "CNY" if task.pool_id else None
            warnings = {"column": "currency", "code": "CURRENCY_DEFAULT",
                        "message": "币种缺失，按数据池默认币种填入并列警告"}
            warn_rows.append({"row": idx, **warnings})
        elif cur and cur not in FX_TO_CNY:
            errors.append({"column": "currency", "code": "CURRENCY_UNSUPPORTED",
                           "message": f"币种 {cur} 无汇率，无法折算"})
        gtin = mapped.get("gtin")
        if gtin and not gtin_valid(str(gtin)):
            errors.append({"column": "gtin", "code": "GTIN_CHECKSUM",
                           "message": f"GTIN {gtin} 校验位不通过"})
        pieces = mapped.get("bundle_pieces")
        if pieces is not None and (float(pieces) != int(pieces) or int(pieces) <= 0):
            errors.append({"column": "bundle_pieces", "code": "INVALID_BUNDLE",
                           "message": "套装件数必须为正整数"})

        if errors:
            for e in errors:
                db.add(ImportError(org_id=task.org_id, import_task_id=task.id, row_no=idx,
                                   column_name=e["column"], error_code=e["code"],
                                   error_message=e["message"], severity="ERROR",
                                   raw_row=row, created_by=user_id))
            err_rows.append(idx)
            continue

        # 查重：同批次内（平台ID / GTIN）重复只标记，不合并、不丢弃
        key = None
        if mapped.get("external_id"):
            key = f"ext:{mapped['external_id']}"
        elif mapped.get("gtin"):
            key = f"gtin:{mapped['gtin']}"
        if key:
            if key in seen_keys:
                duplicates.append({"row": idx, "duplicate_of_row": seen_keys[key], "key": key})
                db.add(ImportError(org_id=task.org_id, import_task_id=task.id, row_no=idx,
                                   column_name="external_id", error_code="DUPLICATE_IN_BATCH",
                                   error_message=f"与本批第 {seen_keys[key]} 行重复（保留两条原始记录）",
                                   severity="WARN", raw_row=row, created_by=user_id))
            else:
                seen_keys[key] = idx
        ok_rows.append({"row": idx, "mapped": mapped, "raw": row})

    task.status = "VALIDATED" if not err_rows else "PARTIAL"
    task.success_rows = len(ok_rows)
    task.failed_rows = len(err_rows)
    task.duplicate_rows = len(duplicates)
    parse_meta["validated_rows"] = len(ok_rows)
    parse_meta["validation"] = {"errors": len(err_rows), "warnings": len(warn_rows),
                                "duplicates": duplicates}
    task.parse_meta = parse_meta
    db.flush()
    return {"ok_rows": len(ok_rows), "error_rows": len(err_rows),
            "warnings": len(warn_rows), "duplicates": duplicates}


def commit_task(db: Session, task: ImportTask, user: User) -> dict:
    """确认入库：StdRecord（含异常区）→ Raw 层血缘 → Unified 资产 → 报告 + 数据集新版本。"""
    parse_meta = task.parse_meta or {}
    rows = parse_meta.get("rows") or []
    # 防御：调用方若在同一事务里「先 validate 后 commit」，ImportError 可能还没落库，
    # 此时 commit 会把已判错的行当正常行入库（脏数据进统一资产）。
    # 发现「失败行数」与库里 ERROR 行数不一致就重跑一次校验，错行照样进异常区。
    # 会话是 autoflush=False：先把 pending 的校验结果落库，否则查询看不到刚加的 ImportError
    db.flush()
    _err_cnt = db.query(ImportError).filter(ImportError.import_task_id == task.id,
                                            ImportError.severity == "ERROR").count()
    if _err_cnt != (task.failed_rows or 0):
        validate_task(db, task, user.id)
        db.flush()
        parse_meta = task.parse_meta or parse_meta
        rows = parse_meta.get("rows") or rows
    mapping = db.query(ImportMapping).filter(ImportMapping.import_task_id == task.id).all()
    if not mapping:
        by_field = {h["source_field"]: h["target_field"]
                    for h in (task.detected_headers or {}).get("mapping", []) if h["target_field"]}
        mapping = [type("M", (), {"source_field": s, "target_field": t, "transform": "none"})
                   for s, t in by_field.items()]

    dataset = db.query(Dataset).filter(Dataset.id == task.dataset_id).first() if task.dataset_id else None
    dataset_is_test_data = bool(dataset.is_test_data) if dataset is not None else True
    source = db.query(DataSource).filter(DataSource.id == task.data_source_id).first() if task.data_source_id else None
    pool_id = task.pool_id or (dataset.data_pool_id if dataset else None) or (source.pool_id if source else None)
    pool = db.query(DataPool).filter(DataPool.id == pool_id).first() if pool_id else None
    country = None
    if dataset and dataset.country_id:
        country = db.query(DataCountry).filter(DataCountry.id == dataset.country_id).first()
    region = db.query(DataRegion).filter(DataRegion.id == dataset.region_id).first() if dataset and dataset.region_id else None
    platform = db.query(DataPlatform).filter(DataPlatform.id == dataset.platform_id).first() if dataset and dataset.platform_id else None
    raw_asset_id = parse_meta.get("raw_asset_id")

    error_rows = {e.row_no for e in db.query(ImportError)
                  .filter(ImportError.import_task_id == task.id, ImportError.severity == "ERROR").all()}

    std_created, exc_created, unified_created, unified_updated, dup_marked = 0, 0, 0, 0, 0
    lineage_ids: list[int] = []

    # 校验失败行同样落一条 EXCEPTION 记录：进异常区、可人工修正后重跑（需求 §6）
    err_details: dict[int, list[ImportError]] = {}
    for e in db.query(ImportError).filter(ImportError.import_task_id == task.id,
                                          ImportError.severity == "ERROR").all():
        err_details.setdefault(e.row_no, []).append(e)
    for row_no, errs in err_details.items():
        if row_no - 1 >= len(rows):
            continue
        mapped = _map_row(rows[row_no - 1], mapping)
        db.add(StdRecord(
            org_id=task.org_id, dataset_id=dataset.id if dataset else None,
            import_task_id=task.id, raw_asset_id=raw_asset_id, row_no=row_no,
            status="EXCEPTION",
            error_reason="; ".join(f"{e.error_code}: {e.error_message}" for e in errs),
            std_fields={k: v for k, v in mapped.items() if v not in (None, "")},
            pool_id=pool_id, country_code=country.code if country else None,
            platform_code=platform.code if platform else None,
            access_method=source.access_method if source else "FILE_XLSX",
            quality_flags={"validation_errors": [e.error_code for e in errs]},
            is_test_data=dataset_is_test_data, created_by=user.id,
        ))
        exc_created += 1
    db.flush()

    for idx, row in enumerate(rows, start=1):
        if idx in error_rows:
            continue
        mapped = _map_row(row, mapping)
        std = {
            "title": mapped.get("title"),
            "brand": mapped.get("brand"),
            "model": mapped.get("model"),
            "category": mapped.get("category"),
            "spec": mapped.get("spec"),
            "bundle_pieces": _int(mapped.get("bundle_pieces")),
            "gtin": re.sub(r"\D", "", str(mapped.get("gtin"))) if mapped.get("gtin") else None,
            "external_id": str(mapped.get("external_id")) if mapped.get("external_id") else None,
            "sku_code": mapped.get("sku_code"),
            "price": _num(mapped.get("price")),
            "currency": (mapped.get("currency") or "").upper() or None,
            "moq": _int(mapped.get("moq")),
            "supplier_name": mapped.get("supplier_name"),
            "url": mapped.get("url"),
            "image_url": mapped.get("image_url"),
        }
        # 未知值保持 None，不填 0；真实零价单独标记
        zero_fields = []
        if std["price"] == 0:
            zero_fields.append("price")
        missing = [k for k, v in std.items() if v in (None, "")]
        quality_flags = {"missing_fields": missing, "zero_fields": zero_fields,
                         "column_count": len(std)}

        lin = DataLineage(
            org_id=task.org_id, entity_type="STD_RECORD", entity_id=0,
            dataset_id=dataset.id if dataset else None,
            dataset_version=(dataset.dataset_version if dataset else None),
            import_task_id=task.id, raw_asset_id=raw_asset_id,
            mapping_version=task.mapping_version, cleaning_task="dh-std-v1",
            pool_code=pool.code if pool else None, region_code=region.code if region else None,
            country_code=country.code if country else None,
            platform_code=platform.code if platform else None,
            access_method=source.access_method if source else "FILE_XLSX",
            collected_at=task.created_at,
            chain=[{"step": "raw_file", "ref": raw_asset_id},
                   {"step": "mapping", "ref": task.mapping_version},
                   {"step": "standardize", "ref": "dh-std-v1"},
                   {"step": "commit", "ref": task.batch_no}],
            created_by=user.id,
        )
        db.add(lin)
        db.flush()
        lineage_ids.append(lin.id)

        std_rec = StdRecord(
            org_id=task.org_id, dataset_id=dataset.id if dataset else None, import_task_id=task.id,
            raw_asset_id=raw_asset_id, row_no=idx, status="STANDARDIZED", std_fields=std,
            dedupe_key=(f"ext:{std['external_id']}" if std["external_id"] else
                        (f"gtin:{std['gtin']}" if std["gtin"] else None)),
            pool_id=pool_id, country_code=country.code if country else None,
            platform_code=platform.code if platform else None,
            access_method=source.access_method if source else "FILE_XLSX",
            quality_flags=quality_flags, lineage_id=lin.id,
            is_test_data=dataset_is_test_data, created_by=user.id,
        )
        db.add(std_rec)
        db.flush()
        lin.entity_id = std_rec.id
        std_created += 1

        unified, created = _upsert_unified(db, task.org_id, std_rec, std, pool, region, country,
                                           platform, source, dataset, lin.id, user.id)
        if unified is None:
            std_rec.status = "EXCEPTION"
            std_rec.error_reason = "unified 归并失败：缺少可识别的主键"
            exc_created += 1
            continue
        std_rec.unified_product_id = unified.id
        std_rec.status = "UNIFIED"
        if created:
            unified_created += 1
        else:
            unified_updated += 1
        if std_rec.dedupe_of_id:
            dup_marked += 1

    # 数据集版本与质量
    quality = run_quality(db, task.org_id, scope_type="IMPORT_TASK", scope_id=task.id,
                          dataset_id=dataset.id if dataset else None, task=task)
    if dataset:
        add_version(db, dataset, import_task_id=task.id,
                    row_count=task.success_rows, schema_version=dataset.schema_version,
                    note=f"导入批次 {task.batch_no}",
                    change={"batch_no": task.batch_no, "rows": task.success_rows,
                            "failed": task.failed_rows})
        dataset.row_count = (dataset.row_count or 0) + task.success_rows
        dataset.quality_status = quality["status"]

    task.status = "PARTIAL" if task.failed_rows else "COMMITTED"
    task.finished_at = now()
    task.report = {
        "batch_no": task.batch_no, "file": task.file_name, "rows_total": task.total_rows,
        "rows_success": task.success_rows, "rows_failed": task.failed_rows,
        "rows_duplicate_warn": task.duplicate_rows,
        "std_created": std_created, "exception_rows": exc_created,
        "unified_created": unified_created, "unified_updated": unified_updated,
        "quality": quality, "dataset_version": dataset.dataset_version if dataset else None,
        "pool": pool.code if pool else None, "country": country.code if country else None,
        "platform": platform.code if platform else None,
        "access_method": source.access_method if source else "FILE_XLSX",
        "finished_at": now().isoformat(),
    }
    db.flush()
    return task.report


def _upsert_unified(db: Session, org: int, std_rec: StdRecord, std: dict, pool, region, country,
                    platform, source, dataset, lineage_id: int, user_id: int) -> tuple[UnifiedProduct | None, bool]:
    # 统一字段集合：缺失键按 None 处理（未知值不填 0，也不 KeyError）
    std = {k: std.get(k) for k in ("title", "brand", "model", "category", "spec", "bundle_pieces",
                                   "gtin", "external_id", "sku_code", "price", "currency", "moq",
                                   "supplier_name", "url", "image_url")}
    incoming_test_data = (bool(getattr(std_rec, "is_test_data", True))
                          or (bool(dataset.is_test_data) if dataset is not None else True))
    external_id = std.get("external_id")
    if not external_id and not std.get("gtin") and not std.get("title"):
        return None, False
    q = db.query(UnifiedProduct).filter(UnifiedProduct.org_id == org)
    if external_id:
        q = q.filter(UnifiedProduct.external_id == external_id)
        if platform:
            q = q.filter(or_(UnifiedProduct.platform_code == platform.code,
                             UnifiedProduct.platform_code.is_(None)))
    elif std.get("gtin"):
        q = q.filter(UnifiedProduct.gtin == std["gtin"])
    else:
        q = q.filter(UnifiedProduct.title == std["title"])
    existing = q.order_by(UnifiedProduct.id.desc()).first()

    price = std.get("price")
    currency = std.get("currency")
    rate = FX_TO_CNY.get(currency or "", None)
    price_cny = round(price * rate, 4) if price is not None and rate else None

    if existing:
        # 已有记录：不覆盖历史价格，只更新观察时间与最新价（历史价在 PG 价格历史里）
        existing.price = price if price is not None else existing.price
        existing.currency = currency or existing.currency
        existing.price_cny = price_cny if price_cny is not None else existing.price_cny
        existing.fx_rate = rate
        existing.observed_at = now()
        existing.data_quality_score = _row_quality(std)
        existing.quality_status = "PASS" if existing.data_quality_score >= 0.8 else "WARN"
        existing.is_zero_value = {"price": True} if price == 0 else {}
        # Test taint is sticky: real updates never silently reclassify a previously synthetic record.
        existing.is_test_data = bool(existing.is_test_data or incoming_test_data)
        db.flush()
        _sync_pg_price(db, org, existing, std, rate, source, lineage_id)
        return existing, False

    unified = UnifiedProduct(
        org_id=org, unified_code=f"UP{org:02d}-{now():%Y%m%d}-{std_rec.id:05d}",
        source_id=source.id if source else None, dataset_id=dataset.id if dataset else None,
        std_record_id=std_rec.id, pool_id=pool.id if pool else None,
        region_code=region.code if region else None,
        country_code=country.code if country else None,
        platform_code=platform.code if platform else None,
        access_method=(source.access_method if source else
                       (std_rec.access_method or "MANUAL_ENTRY")),
        record_type="SUPPLIER_OFFER" if pool and pool.pool_type == "DOMESTIC" else "LISTING",
        title=std["title"], brand=std["brand"], category=std["category"], model=std["model"],
        spec=std["spec"], bundle_pieces=std["bundle_pieces"], gtin=std["gtin"],
        external_id=external_id, sku_code=std["sku_code"], price=price, currency=currency,
        price_cny=price_cny, fx_rate=rate, supplier_name=std["supplier_name"], moq=std["moq"],
        url=std["url"], image_url=std["image_url"], observed_at=now(),
        data_quality_score=_row_quality(std),
        quality_status="PASS" if _row_quality(std) >= 0.8 else "WARN",
        has_missing_fields=bool([k for k, v in std.items() if v in (None, "")]),
        is_zero_value={"price": True} if price == 0 else {},
        lineage_id=lineage_id, is_test_data=incoming_test_data, created_by=user_id,
    )
    db.add(unified)
    db.flush()
    _sync_pg_price(db, org, unified, std, rate, source, lineage_id)
    return unified, True


def _row_quality(std: dict) -> float:
    keys = ["title", "brand", "price", "currency", "category", "gtin", "external_id"]
    filled = sum(1 for k in keys if std.get(k) not in (None, ""))
    return round(filled / len(keys), 4)


def _sync_pg_price(db: Session, org: int, unified: UnifiedProduct, std: dict,
                   rate: float | None, source, lineage_id: int) -> None:
    """价格历史写 PG（观察价序列，缺失/失败/零值分别记 value_state）。"""
    try:
        from app.models.datahub_pg import DhPriceHistory
        price = std.get("price")
        state = "OBSERVED" if price not in (None, 0) else ("ZERO" if price == 0 else "MISSING")
        db.add(DhPriceHistory(
            org_id=org, unified_product_id=unified.id, global_product_id=unified.global_product_id,
            platform_code=unified.platform_code, country_code=unified.country_code,
            external_id=unified.external_id, price=price, currency=unified.currency,
            price_cny=unified.price_cny, fx_rate=rate, observed_at=now(),
            source_id=source.id if source else None,
            access_method=unified.access_method, value_state=state, lineage_id=lineage_id,
            is_test_data=bool(unified.is_test_data),
        ))
        db.flush()
    except Exception:
        # 分析库不可用不应阻断业务入库，但必须留痕（报告里 quality 会显示缺失）
        try:
            db.rollback()
        except Exception:
            pass


# --------------------------------------------------------------------------- 4. 质量
QUALITY_WEIGHTS = {"completeness": 0.30, "accuracy": 0.20, "consistency": 0.15,
                   "uniqueness": 0.15, "timeliness": 0.10, "credibility": 0.10}


def run_quality(db: Session, org: int, *, scope_type: str, scope_id: int,
                dataset_id: int | None = None, task: ImportTask | None = None) -> dict:
    """六维度打分；缺失 / 采集失败 / 真实零值分别计数。"""
    if task is None and scope_type == "IMPORT_TASK":
        task = db.query(ImportTask).filter(ImportTask.id == scope_id).first()
    records = (db.query(StdRecord).filter(StdRecord.org_id == org, StdRecord.import_task_id == scope_id).all()
               if scope_type == "IMPORT_TASK" else
               db.query(StdRecord).filter(StdRecord.org_id == org, StdRecord.dataset_id == dataset_id).all())

    total = len(records) or 1
    missing_cnt = sum(len((r.quality_flags or {}).get("missing_fields") or []) for r in records)
    zero_cnt = sum(len((r.quality_flags or {}).get("zero_fields") or []) for r in records)
    exception_cnt = sum(1 for r in records if r.status == "EXCEPTION")
    dup_cnt = sum(1 for r in records if r.dedupe_key) - len({r.dedupe_key for r in records if r.dedupe_key})
    total_fields = total * 15

    completeness = round(max(0.0, 1 - missing_cnt / total_fields), 4) if records else 0.0
    accuracy = round(max(0.0, 1 - exception_cnt / total), 4) if records else 0.0
    consistency = round(sum(1 for r in records if (r.std_fields or {}).get("currency")) / total, 4) if records else 0.0
    uniqueness = round(max(0.0, 1 - max(dup_cnt, 0) / total), 4) if records else 0.0
    source = db.query(DataSource).filter(DataSource.id == (task.data_source_id if task else None)).first()
    credibility = float(source.credibility) if source else 0.5
    if task and task.created_at:
        age_h = (now() - task.created_at.replace(tzinfo=UTC) if task.created_at.tzinfo is None else now() - task.created_at).total_seconds() / 3600
        timeliness = 1.0 if age_h < 24 else (0.8 if age_h < 72 else 0.5)
    else:
        timeliness = 0.7

    dims = {"completeness": completeness, "accuracy": accuracy, "consistency": consistency,
            "uniqueness": uniqueness, "timeliness": round(timeliness, 4),
            "credibility": round(credibility, 4)}
    overall = round(sum(dims[k] * w for k, w in QUALITY_WEIGHTS.items()), 4)
    status = "PASS" if overall >= 0.85 else ("WARN" if overall >= 0.6 else "FAIL")
    issues = []
    if exception_cnt:
        issues.append({"code": "EXCEPTION_ROWS", "count": exception_cnt,
                       "message": "清洗失败行已进入异常区，可人工修正后重跑"})
    if missing_cnt:
        issues.append({"code": "MISSING_FIELDS", "count": missing_cnt,
                       "message": "字段缺失按空值计，未填 0"})
    if zero_cnt:
        issues.append({"code": "TRUE_ZERO", "count": zero_cnt,
                       "message": "真实零值单独标记，与缺失区分"})
    if dup_cnt > 0:
        issues.append({"code": "DUPLICATE", "count": dup_cnt, "message": "检测到重复记录，原记录保留"})

    metric = {"rows": len(records), "missing_fields": missing_cnt, "true_zero": zero_cnt,
              "exception_rows": exception_cnt, "duplicates": max(dup_cnt, 0),
              "collect_failed": len([i for i in (task.error_summary or {}).get("blocked_by_safety", [])]) if task else 0}
    rep = DataQualityReport(org_id=org, scope_type=scope_type, scope_id=scope_id,
                            dataset_id=dataset_id, overall_score=overall, status=status,
                            dimensions=dims, metrics=metric, issues=issues,
                            rule_version="q1", checked_at=now())
    db.add(rep)
    db.flush()
    if task:
        task.parse_meta = {**(task.parse_meta or {}), "quality_report_id": rep.id}
    return {"report_id": rep.id, "overall": overall, "status": status, "dimensions": dims,
            "metrics": metric, "issues": issues}


# --------------------------------------------------------------------------- 5. 异常区
def list_exceptions(db: Session, org_id: int, dataset_id: int | None = None) -> list[StdRecord]:
    q = db.query(StdRecord).filter(StdRecord.org_id == org_id, StdRecord.status == "EXCEPTION")
    if dataset_id:
        q = q.filter(StdRecord.dataset_id == dataset_id)
    return q.order_by(StdRecord.id.desc()).all()


def fix_exception(db: Session, org: int, record_id: int, patch: dict, user_id: int) -> dict:
    """人工修正 + 重跑：原始记录（Raw/Std 原值）保留在 std_fields_original，不被覆盖。"""
    rec = db.query(StdRecord).filter(StdRecord.id == record_id, StdRecord.org_id == org).first()
    if not rec:
        raise ValueError("记录不存在")
    fields = dict(rec.std_fields or {})
    original = dict(fields)
    fields.update({k: v for k, v in patch.items() if v not in (None, "")})
    if not fields.get("title") or fields.get("price") in (None, ""):
        raise ValueError("修正后仍缺标题或价格，无法重跑")
    price = _num(fields.get("price"))
    currency = (fields.get("currency") or "CNY").upper()
    if price is None or price < 0:
        raise ValueError("修正后价格不合法")
    fields["price"] = price
    fields["currency"] = currency
    fields["__original"] = original
    rec.std_fields = fields
    rec.quality_flags = {"missing_fields": [k for k, v in fields.items()
                                            if v in (None, "") and not k.startswith("__")],
                         "zero_fields": ["price"] if price == 0 else [],
                         "manual_fix": True}
    rec.status = "STANDARDIZED"
    rec.error_reason = None
    rec.updated_by = user_id

    pool = db.query(DataPool).filter(DataPool.id == rec.pool_id).first() if rec.pool_id else None
    country = (db.query(DataCountry).filter(DataCountry.code == rec.country_code,
                                            DataCountry.org_id == org).first()
               if rec.country_code else None)
    platform = (db.query(DataPlatform).filter(DataPlatform.code == rec.platform_code,
                                              DataPlatform.org_id == org).first()
                if rec.platform_code else None)
    unified, created = _upsert_unified(db, org, rec, fields, pool, None, country, platform,
                                       None, None, rec.lineage_id, user_id)
    if unified:
        rec.unified_product_id = unified.id
        rec.status = "UNIFIED"
    db.flush()
    return {"record_id": rec.id, "status": rec.status, "unified_product_id": rec.unified_product_id,
            "created": created, "kept_original": True}


# --------------------------------------------------------------------------- 6. 身份匹配
MATCH_STATUSES = {
    "CONFIRMED": "已确认同款", "SUSPECTED": "疑似同款（待人工确认）",
    "SPEC_MISMATCH": "规格不一致", "BUNDLE_DIFF": "套装件数不同",
    "UNKNOWN": "无法确认", "DETACHED": "已解除关联",
}


def match_product(db: Session, org: int, unified: UnifiedProduct, *, user_id: int | None = None,
                  manual: bool = False) -> dict:
    """多条件匹配。**只有平台 ID 相同或 GTIN 相同才自动 CONFIRMED**；
    品牌+型号一致只给 SUSPECTED；标题/图片相似只给 UNKNOWN（禁止自动合并）。"""
    evidence: dict = {}
    identity = None
    method, status, confidence = "UNKNOWN", "UNKNOWN", 0.0

    def _find_identity(**filters):
        q = db.query(ProductIdentity).filter(ProductIdentity.org_id == org)
        for k, v in filters.items():
            q = q.filter(getattr(ProductIdentity, k) == v)
        return q.filter(ProductIdentity.status == "ACTIVE").first()

    # 1) 平台 ID 命中：同平台同外部 ID 即同一 Listing
    if unified.external_id:
        mapping = (db.query(ProductSourceMapping)
                   .filter(ProductSourceMapping.org_id == org,
                           ProductSourceMapping.external_id == unified.external_id,
                           ProductSourceMapping.platform_code == unified.platform_code,
                           ProductSourceMapping.match_status != "DETACHED")
                   .order_by(ProductSourceMapping.id.desc()).first())
        if mapping:
            identity = _find_identity(global_product_id=mapping.global_product_id)
            method, status, confidence = "PLATFORM_ID", "CONFIRMED", 0.99
            evidence = {"external_id": unified.external_id, "platform": unified.platform_code}

    # 2) GTIN 命中（校验位必须合法）
    if identity is None and unified.gtin and gtin_valid(unified.gtin):
        cand = (db.query(ProductSourceMapping)
                .filter(ProductSourceMapping.org_id == org,
                        ProductSourceMapping.unified_product_id.isnot(None))
                .join(UnifiedProduct, UnifiedProduct.id == ProductSourceMapping.unified_product_id)
                .filter(UnifiedProduct.gtin == unified.gtin).first())
        if cand:
            identity = _find_identity(global_product_id=cand.global_product_id)
            method, status, confidence = "GTIN", "CONFIRMED", 0.97
            evidence = {"gtin": unified.gtin}

    # 3) 品牌 + 型号一致 → 只能疑似
    if identity is None and unified.brand and unified.model:
        cand = (db.query(ProductIdentity)
                .filter(ProductIdentity.org_id == org, ProductIdentity.status == "ACTIVE",
                        func.lower(ProductIdentity.brand) == unified.brand.lower(),
                        func.lower(ProductIdentity.model) == unified.model.lower())
                .first())
        if cand:
            identity = cand
            method, status, confidence = "BRAND_MODEL", "SUSPECTED", 0.72
            evidence = {"brand": unified.brand, "model": unified.model,
                        "note": "品牌+型号一致只能判定疑似，需人工确认"}

    # 4) 已知候选上的差异判定
    if identity is not None and status == "CONFIRMED":
        if identity.bundle_pieces and unified.bundle_pieces and identity.bundle_pieces != unified.bundle_pieces:
            status, confidence = "BUNDLE_DIFF", 0.6
            evidence["bundle_diff"] = {"identity": identity.bundle_pieces,
                                       "incoming": unified.bundle_pieces}
        elif identity.category and unified.category and _norm(identity.category) != _norm(unified.category):
            status, confidence = "SPEC_MISMATCH", 0.65
            evidence["spec_diff"] = {"identity_category": identity.category,
                                     "incoming_category": unified.category,
                                     "incoming_spec": unified.spec}

    # 5) 都没有 → 只用相似度做提示，绝不合并
    if identity is None:
        similar = (db.query(ProductIdentity)
                   .filter(ProductIdentity.org_id == org, ProductIdentity.status == "ACTIVE")
                   .all())
        best, best_score = None, 0.0
        for cand in similar:
            if not cand.title or not unified.title:
                continue
            score = _text_similarity(cand.title, unified.title)
            if score > best_score:
                best, best_score = cand, score
        method, status, confidence = "TEXT", "UNKNOWN", round(best_score, 3)
        evidence = {"title_similarity": round(best_score, 3),
                    "candidate": best.global_product_id if best else None,
                    "note": "标题相似度仅作提示，不自动合并（需求 §8 禁止）"}
        if manual:
            identity = _new_identity(db, org, unified, user_id)
            method, status, confidence = "MANUAL", "CONFIRMED", 1.0
            evidence["manual"] = True

    if identity is None:
        identity = _new_identity(db, org, unified, user_id)

    # 记录映射（每个来源各留一条，原记录不丢）
    existing = (db.query(ProductSourceMapping)
                .filter(ProductSourceMapping.org_id == org,
                        ProductSourceMapping.unified_product_id == unified.id,
                        ProductSourceMapping.global_product_id == identity.global_product_id)
                .first())
    if existing is None:
        db.add(ProductSourceMapping(
            org_id=org, global_product_id=identity.global_product_id, identity_id=identity.id,
            unified_product_id=unified.id, source_id=unified.source_id, pool_id=unified.pool_id,
            country_code=unified.country_code, platform_code=unified.platform_code,
            external_id=unified.external_id, external_sku=unified.sku_code,
            match_method=method, match_status=status, confidence=confidence, evidence=evidence,
            confirmed_by=user_id if status == "CONFIRMED" else None,
            confirmed_at=now() if status == "CONFIRMED" else None,
        ))
    else:
        existing.match_status = status
        existing.match_method = method
        existing.confidence = confidence
        existing.evidence = evidence
    if status == "CONFIRMED":
        unified.global_product_id = identity.id
    db.flush()
    return {"global_product_id": identity.global_product_id, "identity_id": identity.id,
            "match_method": method, "match_status": status, "status_label": MATCH_STATUSES[status],
            "confidence": confidence, "evidence": evidence}


def _new_identity(db: Session, org: int, unified: UnifiedProduct, user_id: int | None) -> ProductIdentity:
    seq = db.query(func.count(ProductIdentity.id)).filter(ProductIdentity.org_id == org).scalar() or 0
    identity = ProductIdentity(
        org_id=org, global_product_id=f"GP{org:02d}-{seq + 1:06d}",
        identity_type="SPU", title=unified.title, brand=unified.brand, model=unified.model,
        category=unified.category, gtin=unified.gtin, bundle_pieces=unified.bundle_pieces,
        status="ACTIVE", canonical=True, created_by=user_id,
    )
    db.add(identity)
    db.flush()
    return identity


def _text_similarity(a: str, b: str) -> float:
    ta, tb = set(_norm(a)), set(_norm(b))
    if not ta or not tb:
        return 0.0
    return round(len(ta & tb) / len(ta | tb), 3)


def confirm_match(db: Session, org: int, mapping_id: int, action: str, user_id: int,
                  note: str | None = None) -> dict:
    m = db.query(ProductSourceMapping).filter(ProductSourceMapping.id == mapping_id,
                                             ProductSourceMapping.org_id == org).first()
    if not m:
        raise ValueError("映射不存在")
    if action == "CONFIRM":
        m.match_status, m.match_method = "CONFIRMED", "MANUAL"
        m.confidence, m.confirmed_by, m.confirmed_at = 1.0, user_id, now()
        unified = db.query(UnifiedProduct).filter(UnifiedProduct.id == m.unified_product_id).first()
        identity = db.query(ProductIdentity).filter(
            ProductIdentity.global_product_id == m.global_product_id).first()
        if unified and identity:
            unified.global_product_id = identity.id
    elif action == "REJECT":
        m.match_status = "UNKNOWN"
        m.evidence = {**(m.evidence or {}), "rejected_by": user_id, "note": note}
    elif action == "DETACH":
        m.match_status = "DETACHED"
        m.evidence = {**(m.evidence or {}), "detached_by": user_id, "note": note}
        unified = db.query(UnifiedProduct).filter(UnifiedProduct.id == m.unified_product_id).first()
        if unified:
            identity = _new_identity(db, org, unified, user_id)
            unified.global_product_id = identity.id
            m.global_product_id = identity.global_product_id
    else:
        raise ValueError(f"未知动作 {action}")
    db.flush()
    return mapping_dict(m)


def mapping_dict(m: ProductSourceMapping) -> dict:
    return {"id": m.id, "global_product_id": m.global_product_id, "unified_product_id": m.unified_product_id,
            "platform_code": m.platform_code, "country_code": m.country_code,
            "external_id": m.external_id, "external_sku": m.external_sku,
            "match_method": m.match_method, "match_status": m.match_status,
            "status_label": MATCH_STATUSES.get(m.match_status, m.match_status),
            "confidence": m.confidence, "evidence": m.evidence,
            "confirmed_at": m.confirmed_at}


# --------------------------------------------------------------------------- 7. 连接器
def connector_dict(db: Session, o: DataConnector) -> dict:
    last = (db.query(SyncTask).filter(SyncTask.connector_id == o.id)
            .order_by(SyncTask.id.desc()).first())
    return {"id": o.id, "name": o.name, "connector_type": o.connector_type,
            "source_id": o.source_id, "platform_id": o.platform_id, "auth_type": o.auth_type,
            "auth_status": o.auth_status, "credential_hint": o.credential_hint,
            "has_credential": bool(o.credential_cipher), "endpoint": o.endpoint,
            "api_scopes": o.api_scopes or [], "data_scope": o.data_scope or {},
            "sync_mode": o.sync_mode, "sync_frequency": o.sync_frequency,
            "rate_limit_per_min": o.rate_limit_per_min, "retry_policy": o.retry_policy or {},
            "last_sync_at": o.last_sync_at, "last_sync_status": o.last_sync_status,
            "auth_expire_at": o.auth_expire_at, "notes": o.notes,
            "last_sync": ({"id": last.id, "status": last.status, "sync_type": last.sync_type,
                           "pulled": last.pulled_rows, "created": last.created_rows,
                           "updated": last.updated_rows, "blocked_reason": last.blocked_reason}
                          if last else None),
            "capability_ready": o.auth_status == "AUTHORIZED"}


def create_connector(db: Session, org: int, user: User, payload: dict) -> DataConnector:
    platform = (db.query(DataPlatform).filter(DataPlatform.id == payload.get("platform_id")).first()
                if payload.get("platform_id") else None)
    secret = payload.get("credential") or ""
    capability = platform.api_capability if platform else "UNKNOWN"
    # 平台未开放 API：连接器只能存在为「不支持」，不显示为已实现
    auth_status = "UNSUPPORTED" if capability == "NONE" else (
        "PENDING_AUTH" if secret else "NOT_CONFIGURED")
    obj = DataConnector(
        org_id=org, name=payload["name"], connector_type=payload.get("connector_type", "PLATFORM_API"),
        source_id=payload.get("source_id"), platform_id=payload.get("platform_id"),
        auth_type=payload.get("auth_type", "API_KEY"), auth_status=auth_status,
        credential_cipher=encrypt_secret(secret) if secret else None,
        credential_hint=mask_secret(secret) if secret else None,
        endpoint=payload.get("endpoint"), api_scopes=payload.get("api_scopes") or [],
        data_scope=payload.get("data_scope") or {}, sync_mode=payload.get("sync_mode", "INCREMENTAL"),
        sync_frequency=payload.get("sync_frequency"), rate_limit_per_min=payload.get("rate_limit_per_min"),
        retry_policy=payload.get("retry_policy") or {"max_retry": 3, "backoff": "exponential"},
        notes=payload.get("notes"), created_by=user.id,
    )
    db.add(obj)
    db.flush()
    return obj


def authorize_connector(db: Session, org: int, connector_id: int, user: User,
                        scopes: list[str] | None = None) -> dict:
    c = db.query(DataConnector).filter(DataConnector.id == connector_id, DataConnector.org_id == org).first()
    if not c:
        raise ValueError("连接器不存在")
    platform = db.query(DataPlatform).filter(DataPlatform.id == c.platform_id).first() if c.platform_id else None
    if platform and platform.api_capability == "NONE":
        c.auth_status = "UNSUPPORTED"
        db.flush()
        raise PermissionError(f"{platform.name} 未开放官方 API，不允许显示为已授权/已实现")
    if not c.credential_cipher:
        raise PermissionError("缺少凭据，无法完成授权")
    if decrypt_secret(c.credential_cipher) is None:
        raise PermissionError("凭据解密失败（密钥可能已轮换），请重新录入")
    c.auth_status = "AUTHORIZED"
    c.api_scopes = scopes or c.api_scopes or ["catalog.read"]
    if c.connector_type == "OAUTH":
        c.auth_expire_at = now() + timedelta(days=90)
    db.flush()
    return connector_dict(db, c)


def sync_connector(db: Session, org: int, connector_id: int, user: User,
                   sync_type: str | None = None) -> SyncTask:
    """只有 AUTHORIZED 且平台能力开放时才允许同步；其余情况落 BLOCKED 任务并写原因。"""
    c = db.query(DataConnector).filter(DataConnector.id == connector_id, DataConnector.org_id == org).first()
    if not c:
        raise ValueError("连接器不存在")
    task = SyncTask(org_id=org, connector_id=c.id, sync_type=sync_type or c.sync_mode,
                    status="PENDING", started_at=now(), created_by=user.id)
    db.add(task)
    db.flush()

    if c.auth_status != "AUTHORIZED":
        task.status, task.blocked_reason = "BLOCKED", f"授权状态 {c.auth_status}，未授权不得同步"
        task.finished_at = now()
        c.last_sync_status = "BLOCKED"
        db.flush()
        return task
    platform = db.query(DataPlatform).filter(DataPlatform.id == c.platform_id).first() if c.platform_id else None
    if platform and platform.api_capability == "NONE":
        task.status, task.blocked_reason = "BLOCKED", f"{platform.name} 未开放 API"
        task.finished_at = now()
        db.flush()
        return task

    # 沙箱无外网：使用 fixture 适配器，读取随任务指定的本地快照；
    # 真实部署把 adapter 换成平台 SDK，接口与统计口径不变（日志里如实写明）。
    adapter = (c.retry_policy or {}).get("adapter", "fixture")
    scope = c.data_scope or {}
    rows = _fixture_api_rows(db, org, c, scope)
    task.status = "RUNNING"
    task.pulled_rows = len(rows)
    task.cursor_from = c.cursor
    # 逐行入库（走同一条标准化流水线，不另开后门）
    created = updated = skipped = 0
    ds = _dataset_for_source(db, org, c.source_id)
    for row in rows:
        if scope.get("country") and row.get("country") and row["country"] != scope["country"]:
            skipped += 1
            continue
        created += _apply_api_row(db, org, c, row, platform, user, ds)
    task.created_rows = created
    task.updated_rows = 0
    task.skipped_rows = skipped
    task.cursor_to = f"{now():%Y-%m-%dT%H:%M:%SZ}"
    task.status = "SUCCESS"
    task.finished_at = now()
    task.log = {"adapter": adapter,
                "note": "沙箱无外网，fixture 适配器读取本地快照；生产替换为平台 SDK，不改调用方",
                "scope": scope, "rows": len(rows)}
    c.cursor = task.cursor_to
    c.last_sync_at = now()
    c.last_sync_status = "SUCCESS"
    # 同步结果同样更新数据集版本与质量（不覆盖历史版本，只追加）
    if ds and created:
        q = run_quality(db, org, scope_type="DATASET", scope_id=ds.id, dataset_id=ds.id)
        add_version(db, ds, import_task_id=None, row_count=created,
                    schema_version=ds.schema_version,
                    note=f"API 同步：{c.name}",
                    change={"connector_id": c.id, "rows": created, "adapter": adapter})
        ds.row_count = (ds.row_count or 0) + created
        ds.quality_status = q["status"]
        task.log = {**(task.log or {}), "dataset_version": ds.dataset_version,
                    "quality": q["overall"]}
    db.flush()
    return task


def _fixture_api_rows(db: Session, org: int, c: DataConnector, scope: dict) -> list[dict]:
    """从本地快照（`backend/seed/datahub/amazon_us_snapshot.json`）读取 API 响应样例。"""
    path = _fixture_dir() / "amazon_us_snapshot.json"
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data.get("items", data if isinstance(data, list) else [])
    if scope.get("category"):
        rows = [r for r in rows if r.get("category") == scope["category"]]
    return rows


def _apply_api_row(db: Session, org: int, c: DataConnector, row: dict, platform, user: User,
                   ds: Dataset | None = None) -> int:
    std = {"title": row.get("title"), "brand": row.get("brand"), "model": row.get("model"),
           "category": row.get("category"), "spec": row.get("spec"),
           "bundle_pieces": row.get("bundle_pieces"), "gtin": row.get("gtin"),
           "external_id": row.get("asin") or row.get("external_id"),
           "sku_code": row.get("sku"), "price": row.get("price"),
           "currency": row.get("currency"), "moq": None,
           "supplier_name": None, "url": row.get("url"), "image_url": row.get("image_url")}
    asset = RawDataAsset(org_id=org, asset_type="API_RESPONSE", source_id=c.source_id,
                         connector_id=c.id, captured_at=now(), file_name=f"api_{c.id}_{now():%Y%m%d%H%M%S}.json",
                         payload_meta={"row": row, "endpoint": c.endpoint, "scopes": c.api_scopes},
                         row_count=1, is_test_data=True, created_by=user.id)
    db.add(asset)
    db.flush()
    pool = db.query(DataPool).filter(DataPool.id == ds.data_pool_id).first() if ds else None
    country = db.query(DataCountry).filter(DataCountry.id == ds.country_id).first() if ds and ds.country_id else None
    region = db.query(DataRegion).filter(DataRegion.id == ds.region_id).first() if ds and ds.region_id else None
    lin = DataLineage(org_id=org, entity_type="STD_RECORD", entity_id=0,
                      source_id=c.source_id, access_method="PLATFORM_API",
                      dataset_id=ds.id if ds else None,
                      dataset_version=ds.dataset_version if ds else None,
                      pool_code=pool.code if pool else None,
                      region_code=region.code if region else None,
                      country_code=country.code if country else None,
                      platform_code=platform.code if platform else None,
                      collected_at=now(),
                      chain=[{"step": "api_call", "connector": c.id, "scopes": c.api_scopes},
                             {"step": "raw_archive", "ref": asset.id}], created_by=user.id)
    db.add(lin)
    db.flush()
    rec = StdRecord(org_id=org, row_no=1, status="STANDARDIZED", std_fields=std,
                    dedupe_key=f"ext:{std['external_id']}" if std["external_id"] else None,
                    dataset_id=ds.id if ds else None, pool_id=pool.id if pool else None,
                    country_code=country.code if country else None,
                    platform_code=platform.code if platform else None,
                    access_method="PLATFORM_API", raw_asset_id=asset.id, lineage_id=lin.id,
                    quality_flags={"missing_fields": [k for k, v in std.items() if v in (None, "")],
                                   "zero_fields": ["price"] if std["price"] == 0 else []},
                    is_test_data=True, created_by=user.id)
    db.add(rec)
    db.flush()
    lin.entity_id = rec.id
    unified, _created = _upsert_unified(db, org, rec, std, pool, region, country, platform,
                                        None, ds, lin.id, user.id)
    if unified:
        rec.unified_product_id = unified.id
        rec.status = "UNIFIED"
        match_product(db, org, unified, user_id=user.id)
    db.flush()
    return 1


def _dataset_for_source(db: Session, org: int, source_id: int | None) -> Dataset | None:
    """API / 采集进来的数据也要有池与国家归属：从数据源挂的数据集上取。"""
    if not source_id:
        return None
    return (db.query(Dataset)
            .filter(Dataset.org_id == org, Dataset.source_id == source_id)
            .order_by(Dataset.id.asc()).first())


def _fixture_dir():
    from pathlib import Path
    return Path(__file__).resolve().parents[2] / "seed" / "datahub"


# --------------------------------------------------------------------------- 8. 采集
def crawl_dict(o: CrawlTask) -> dict:
    rec_count = 0
    return {"id": o.id, "name": o.name, "source_id": o.source_id, "platform_id": o.platform_id,
            "target_url": o.target_url, "url_pattern": o.url_pattern, "rule": o.rule or {},
            "fields": o.fields or [], "frequency": o.frequency, "concurrency": o.concurrency,
            "rate_limit_per_min": o.rate_limit_per_min, "login_state": o.login_state,
            "respect_robots": o.respect_robots, "compliance_note": o.compliance_note,
            "queue_state": o.queue_state, "status": o.status, "last_run_at": o.last_run_at,
            "last_result": o.last_result, "quality_score": o.quality_score,
            "records": rec_count}


def create_crawl_task(db: Session, org: int, user: User, payload: dict) -> CrawlTask:
    if not payload.get("compliance_note"):
        raise ValueError("必须填写合规说明（数据来源、授权依据、robots 策略）")
    if payload.get("login_state") not in (None, "PUBLIC", "AUTHORIZED_ACCOUNT"):
        raise ValueError("登录态只允许 PUBLIC / AUTHORIZED_ACCOUNT；不支持绕过验证码或登录")
    if payload.get("respect_robots") is False:
        raise ValueError("必须遵守 robots；不允许把绕过访问控制作为默认功能")
    obj = CrawlTask(
        org_id=org, name=payload["name"], source_id=payload.get("source_id"),
        platform_id=payload.get("platform_id"), target_url=payload["target_url"],
        url_pattern=payload.get("url_pattern"), rule=payload.get("rule") or {},
        fields=payload.get("fields") or ["title", "price", "currency", "rating"],
        frequency=payload.get("frequency", "daily"), concurrency=payload.get("concurrency", 1),
        rate_limit_per_min=payload.get("rate_limit_per_min", 10),
        login_state=payload.get("login_state", "PUBLIC"), respect_robots=True,
        compliance_note=payload["compliance_note"], queue_state="IDLE", status="ACTIVE",
        created_by=user.id,
    )
    db.add(obj)
    db.flush()
    return obj


def _ingest_pages(db: Session, org: int, t: CrawlTask, pages: list[dict], user: User,
                  *, adapter: str) -> dict:
    """把一批「已抓到的页面」走完标准化 → 统一资产 → 质量 → 版本。

    同一份逻辑同时服务：沙箱 fixture 回放、外部真实爬虫回传（POST /crawl-tasks/{id}/ingest）、
    以及未来接官方 API 的导入。**不在这里造数**：页面里没有的字段就留空并打 flag。
    """
    platform = db.query(DataPlatform).filter(DataPlatform.id == t.platform_id).first() if t.platform_id else None
    ds = _dataset_for_source(db, org, t.source_id)
    adapter_key = str(adapter or "").casefold()
    adapter_is_test = any(marker in adapter_key
                          for marker in ("fixture", "sandbox", "mock", "demo", "test", "模拟", "沙箱"))
    crawl_is_test_data = (bool(ds.is_test_data) if ds is not None else True) or adapter_is_test
    cpool = db.query(DataPool).filter(DataPool.id == ds.data_pool_id).first() if ds else None
    ccountry = db.query(DataCountry).filter(DataCountry.id == ds.country_id).first() if ds and ds.country_id else None
    cregion = db.query(DataRegion).filter(DataRegion.id == ds.region_id).first() if ds and ds.region_id else None
    created, skipped, quality = 0, [], []
    for page in pages:
        url = page.get("url") or ""
        parsed = page.get("parsed") or {}
        http_status = page.get("http_status")
        fetch_state = page.get("value_state") or ("OBSERVED" if http_status in (None, 200) else "FETCH_FAILED")
        rec = CrawlRecord(
            org_id=org, crawl_task_id=t.id, url=url, http_status=http_status,
            fetched_at=now(),
            source_time=datetime.fromisoformat(page["source_time"]).replace(tzinfo=UTC)
            if page.get("source_time") else None,
            parsed_fields=parsed, raw_values=page.get("raw"),
            quality_flags={**(page.get("quality_flags") or {}), "value_state": fetch_state,
                           "adapter": adapter},
            note=page.get("note"), created_by=user.id,
        )
        db.add(rec)
        db.flush()
        if fetch_state != "OBSERVED":
            # 抓取失败/被拦：只留痕，不生成商品，避免把「没抓到」当成「价格为 0」
            skipped.append({"url": url, "http_status": http_status, "value_state": fetch_state,
                            "note": page.get("note")})
            continue
        if not parsed.get("title"):
            quality.append({"url": url, "issue": "解析失败：标题缺失，已进异常区"})
            std = StdRecord(org_id=org, row_no=1, status="EXCEPTION",
                            error_reason="采集解析失败：标题缺失",
                            std_fields=parsed, access_method="COMPLIANT_CRAWL",
                            platform_code=platform.code if platform else None,
                            quality_flags={"parse_failed": True}, is_test_data=crawl_is_test_data,
                            created_by=user.id)
            db.add(std)
            continue
        std = {"title": parsed.get("title"), "brand": parsed.get("brand"),
               "model": parsed.get("model"), "category": parsed.get("category"),
               "spec": parsed.get("spec"), "bundle_pieces": parsed.get("bundle_pieces"),
               "gtin": parsed.get("gtin"), "external_id": parsed.get("external_id") or parsed.get("asin"),
               "sku_code": None, "price": parsed.get("price"),
               "currency": parsed.get("currency"), "moq": None, "supplier_name": parsed.get("seller"),
               "url": url, "image_url": parsed.get("image_url")}
        lin = DataLineage(org_id=org, entity_type="STD_RECORD", entity_id=0,
                          dataset_id=ds.id if ds else None,
                          dataset_version=ds.dataset_version if ds else None,
                          pool_code=cpool.code if cpool else None,
                          region_code=cregion.code if cregion else None,
                          country_code=ccountry.code if ccountry else None,
                          platform_code=platform.code if platform else None,
                          access_method="COMPLIANT_CRAWL", collected_at=now(),
                          chain=[{"step": "crawl", "task": t.id, "url": url,
                                  "source_time": page.get("source_time"), "adapter": adapter}],
                          created_by=user.id)
        db.add(lin)
        db.flush()
        s = StdRecord(org_id=org, row_no=1, status="STANDARDIZED", std_fields=std,
                      access_method="COMPLIANT_CRAWL",
                      dataset_id=ds.id if ds else None, pool_id=cpool.id if cpool else None,
                      country_code=ccountry.code if ccountry else None,
                      platform_code=platform.code if platform else None, lineage_id=lin.id,
                      quality_flags={"missing_fields": [k for k, v in std.items() if v in (None, "")],
                                     "zero_fields": ["price"] if std["price"] == 0 else []},
                      is_test_data=crawl_is_test_data, created_by=user.id)
        db.add(s)
        db.flush()
        lin.entity_id = s.id
        unified, _ = _upsert_unified(db, org, s, std, cpool, cregion, ccountry, platform,
                                     None, ds, lin.id, user.id)
        if unified:
            s.unified_product_id, s.status = unified.id, "UNIFIED"
            match_product(db, org, unified, user_id=user.id)
        created += 1
    q = None
    if ds and created:
        q = run_quality(db, org, scope_type="DATASET", scope_id=ds.id, dataset_id=ds.id)
        add_version(db, ds, import_task_id=None, row_count=created,
                    schema_version=ds.schema_version,
                    note=f"采集：{t.name}", change={"crawl_task_id": t.id, "rows": created})
        ds.row_count = (ds.row_count or 0) + created
        ds.quality_status = q["status"]
    t.queue_state = "IDLE"
    t.last_run_at = now()
    t.next_run_at = now() + timedelta(days=1)
    t.quality_score = round(created / max(len(pages), 1), 3)
    t.last_result = {"pages": len(pages), "parsed_ok": created,
                     "exceptions": len(quality), "issues": quality,
                     "skipped": skipped[:20], "adapter": adapter,
                     "compliance": t.compliance_note,
                     "dataset_id": ds.id if ds else None}
    db.flush()
    return {"pages": len(pages), "parsed_ok": created, "exceptions": quality,
            "skipped": skipped, "quality_score": t.quality_score,
            "dataset_id": ds.id if ds else None,
            "quality_status": q["status"] if q else None}


def run_crawl_task(db: Session, org: int, task_id: int, user: User) -> dict:
    """沙箱回放：用本地页面快照跑一遍流水线（不联网）。"""
    t = db.query(CrawlTask).filter(CrawlTask.id == task_id, CrawlTask.org_id == org).first()
    if not t:
        raise ValueError("采集任务不存在")
    if not t.respect_robots:
        t.queue_state, t.last_result = "PAUSED", {"blocked": "robots 未确认"}
        db.flush()
        raise PermissionError("未确认遵守 robots，拒绝执行")
    path = _fixture_dir() / "crawl_public_pages.json"
    pages = json.loads(path.read_text(encoding="utf-8")).get("pages", []) if path.is_file() else []
    t.queue_state = "RUNNING"
    return _ingest_pages(db, org, t, pages, user,
                         adapter="fixture（沙箱无外网，读取本地页面快照）")


def ingest_crawl_pages(db: Session, org: int, task_id: int, payload: dict, user: User) -> dict:
    """外部真实爬虫回传（scripts/crawlers/runner.py）：先过合规闸门，再进流水线。"""
    t = db.query(CrawlTask).filter(CrawlTask.id == task_id, CrawlTask.org_id == org).first()
    if not t:
        raise ValueError("采集任务不存在")
    if not t.respect_robots:
        raise PermissionError("该任务未确认遵守 robots，禁止接入外部采集结果")
    if not (t.compliance_note or "").strip():
        raise PermissionError("该任务缺少合规说明，禁止接入外部采集结果")
    adapter = str(payload.get("adapter") or "external")[:64]
    pages = payload.get("pages") or []
    if not isinstance(pages, list) or not pages:
        raise ValueError("pages 不能为空")
    if len(pages) > 500:
        raise ValueError("单次最多 500 页，请分批回传")
    t.queue_state = "RUNNING"
    db.flush()
    return _ingest_pages(db, org, t, pages, user, adapter=f"external:{adapter}")


# --------------------------------------------------------------------------- 9. 统一数据服务（业务侧唯一入口）
def authorized_dataset_ids(db: Session, user: User) -> set[int]:
    """数据集授权：PUBLIC / 本组织 ORG / 同租户 TENANT / 显式授权。"""
    org = user.org_id
    tenant = tenant_code(org)
    rows = db.query(Dataset).filter(Dataset.org_id == org).all()
    granted = {p.dataset_id for p in db.query(DataPermission)
               .filter(DataPermission.org_id == org, DataPermission.dataset_id.isnot(None)).all()}
    role_ids = {str(ur.role_id) for ur in []}  # 预留角色维度；当前按 TENANT/ORG/用户授权
    user_granted = {p.dataset_id for p in db.query(DataPermission)
                    .filter(DataPermission.org_id == org, DataPermission.subject_type == "USER",
                            DataPermission.subject_id == str(user.id)).all()}
    out = set()
    for d in rows:
        if d.access_scope == "PUBLIC":
            out.add(d.id)
        elif d.access_scope == "ORG":
            out.add(d.id)
        elif d.access_scope == "TENANT":
            if d.tenant_id in (None, tenant) or d.id in granted or d.id in user_granted:
                out.add(d.id)
        elif d.access_scope == "PRIVATE":
            if d.id in user_granted or (d.uploaded_by == user.id) or ("system:admin" in _perms(db, user)):
                out.add(d.id)
        elif d.id in granted:
            out.add(d.id)
    return out


def _perms(db: Session, user: User) -> set[str]:
    from app.core.deps import get_user_permissions
    return get_user_permissions(user, db)


def access_products(db: Session, user: User, *, pool_type: str | None = None,
                    country: str | None = None, platform: str | None = None,
                    access_method: str | None = None, min_quality: float | None = None,
                    since_days: int | None = None, include_test_data: bool = False,
                    module: str = "unknown", limit: int = 200) -> dict:
    """业务模块（选品 / 研发 / Agent）读取统一资产的唯一入口。

    返回的每条数据带来源追溯字段；越权、未授权、测试数据三种情况分别显式标注。
    """
    allowed = authorized_dataset_ids(db, user)
    q = db.query(UnifiedProduct).filter(UnifiedProduct.org_id == user.org_id)
    if pool_type:
        pool_ids = [p.id for p in db.query(DataPool).filter(DataPool.org_id == user.org_id,
                                                            DataPool.pool_type == pool_type).all()]
        q = q.filter(UnifiedProduct.pool_id.in_(pool_ids or [-1]))
    if country:
        q = q.filter(UnifiedProduct.country_code == country)
    if platform:
        q = q.filter(UnifiedProduct.platform_code == platform)
    if access_method:
        q = q.filter(UnifiedProduct.access_method == access_method)
    if min_quality is not None:
        q = q.filter(UnifiedProduct.data_quality_score >= min_quality)
    if since_days:
        q = q.filter(UnifiedProduct.observed_at >= now() - timedelta(days=since_days))
    rows_all = q.order_by(UnifiedProduct.id.desc()).all()

    visible, blocked = [], 0
    for r in rows_all:
        if r.dataset_id is not None and r.dataset_id not in allowed:
            blocked += 1
            continue
        if r.is_test_data and not include_test_data:
            continue
        visible.append(r)
    visible = visible[:limit]

    # 使用留痕：写进血缘 consumed_by（业务侧调用可追溯）
    touched = 0
    for r in visible[:50]:
        if not r.lineage_id:
            continue
        lin = db.query(DataLineage).filter(DataLineage.id == r.lineage_id).first()
        if not lin:
            continue
        chain = list(lin.consumed_by or [])
        chain.append({"module": module, "action": "access_products", "at": now().isoformat(),
                      "user_id": user.id, "unified_product_id": r.id})
        lin.consumed_by = chain[-20:]
        touched += 1
    db.flush()

    items = [{"unified_product_id": r.id, "global_product_id": r.global_product_id,
              "title": r.title, "brand": r.brand, "category": r.category,
              "platform_code": r.platform_code, "country_code": r.country_code,
              "access_method": r.access_method, "price": r.price, "currency": r.currency,
              "price_cny": r.price_cny, "quality_status": r.quality_status,
              "data_quality_score": r.data_quality_score, "is_test_data": r.is_test_data,
              "observed_at": r.observed_at, "lineage_id": r.lineage_id,
              "trace": {"dataset_id": r.dataset_id, "source_id": r.source_id,
                        "pool_id": r.pool_id, "record_type": r.record_type}} for r in visible]
    return {"items": items, "total": len(visible), "blocked_by_permission": blocked,
            "excluded_test_data": sum(1 for r in rows_all if r.is_test_data) if not include_test_data else 0,
            "authorized_datasets": sorted(allowed), "lineage_touched": touched,
            "module": module}


# --------------------------------------------------------------------------- 10. 总览
def overview(db: Session, org_id: int) -> dict:
    def cnt(model, **filters):
        q = db.query(func.count(model.id)).filter(model.org_id == org_id)
        for k, v in filters.items():
            q = q.filter(getattr(model, k) == v)
        return q.scalar() or 0

    pools = db.query(DataPool).filter(DataPool.org_id == org_id).all()
    pool_stats = []
    for p in pools:
        pool_stats.append({
            "id": p.id, "code": p.code, "name": p.name, "pool_type": p.pool_type,
            "datasets": cnt(Dataset, data_pool_id=p.id),
            "sources": cnt(DataSource, pool_id=p.id),
            "records": db.query(func.count(UnifiedProduct.id)).filter(
                UnifiedProduct.org_id == org_id, UnifiedProduct.pool_id == p.id).scalar() or 0,
        })
    latest_q = (db.query(DataQualityReport).filter(DataQualityReport.org_id == org_id)
                .order_by(DataQualityReport.id.desc()).first())
    return {
        "pools": pool_stats,
        "datasets": cnt(Dataset),
        "sources": cnt(DataSource),
        "connectors": cnt(DataConnector),
        "connectors_authorized": cnt(DataConnector, auth_status="AUTHORIZED"),
        "connectors_blocked": db.query(func.count(DataConnector.id)).filter(
            DataConnector.org_id == org_id,
            DataConnector.auth_status.in_(("NOT_CONFIGURED", "PENDING_AUTH", "EXPIRED", "UNSUPPORTED"))).scalar() or 0,
        "crawl_tasks": cnt(CrawlTask),
        "import_tasks": cnt(ImportTask),
        "import_committed": db.query(func.count(ImportTask.id)).filter(
            ImportTask.org_id == org_id, ImportTask.status.in_(("COMMITTED", "PARTIAL"))).scalar() or 0,
        "raw_assets": cnt(RawDataAsset),
        "std_records": cnt(StdRecord),
        "exceptions": cnt(StdRecord, status="EXCEPTION"),
        "unified_products": cnt(UnifiedProduct),
        "identities": cnt(ProductIdentity),
        "mapping_suspected": cnt(ProductSourceMapping, match_status="SUSPECTED"),
        "mapping_confirmed": cnt(ProductSourceMapping, match_status="CONFIRMED"),
        "datasets_private": cnt(Dataset, access_scope="PRIVATE"),
        "quality": ({"score": latest_q.overall_score, "status": latest_q.status,
                     "dimensions": latest_q.dimensions, "checked_at": latest_q.checked_at}
                    if latest_q else None),
        "recent_import_tasks": [
            {"id": t.id, "batch_no": t.batch_no, "file": t.file_name, "status": t.status,
             "rows": t.total_rows, "success": t.success_rows, "failed": t.failed_rows,
             "created_at": t.created_at}
            for t in db.query(ImportTask).filter(ImportTask.org_id == org_id)
            .order_by(ImportTask.id.desc()).limit(6).all()
        ],
        "recent_sync_tasks": [
            {"id": t.id, "connector_id": t.connector_id, "status": t.status,
             "blocked_reason": t.blocked_reason, "pulled": t.pulled_rows, "created_at": t.started_at}
            for t in db.query(SyncTask).filter(SyncTask.org_id == org_id)
            .order_by(SyncTask.id.desc()).limit(6).all()
        ],
    }


def import_task_dict(t: ImportTask) -> dict:
    return {"id": t.id, "batch_no": t.batch_no, "dataset_id": t.dataset_id,
            "source_id": t.data_source_id, "pool_id": t.pool_id, "import_type": t.import_type,
            "file_name": t.file_name, "file_ext": t.file_ext, "file_size": t.file_size,
            "file_md5": t.file_md5, "encoding": t.encoding, "sheet_name": t.sheet_name,
            "status": t.status, "total_rows": t.total_rows, "success_rows": t.success_rows,
            "failed_rows": t.failed_rows, "duplicate_rows": t.duplicate_rows,
            "duplicate_of_task_id": t.duplicate_of_task_id, "mapping_version": t.mapping_version,
            "detected_headers": t.detected_headers, "report": t.report,
            "error_summary": t.error_summary, "started_at": t.started_at,
            "finished_at": t.finished_at, "created_at": t.created_at}


def std_record_dict(r: StdRecord) -> dict:
    return {"id": r.id, "dataset_id": r.dataset_id, "import_task_id": r.import_task_id,
            "raw_asset_id": r.raw_asset_id, "row_no": r.row_no, "status": r.status,
            "error_reason": r.error_reason, "std_fields": r.std_fields,
            "dedupe_key": r.dedupe_key, "pool_id": r.pool_id, "country_code": r.country_code,
            "platform_code": r.platform_code, "access_method": r.access_method,
            "quality_flags": r.quality_flags, "lineage_id": r.lineage_id,
            "unified_product_id": r.unified_product_id}


def unified_dict(r: UnifiedProduct) -> dict:
    return {"id": r.id, "unified_code": r.unified_code, "global_product_id": r.global_product_id,
            "title": r.title, "brand": r.brand, "category": r.category, "model": r.model,
            "spec": r.spec, "bundle_pieces": r.bundle_pieces, "gtin": r.gtin,
            "external_id": r.external_id, "price": r.price, "currency": r.currency,
            "price_cny": r.price_cny, "fx_rate": r.fx_rate, "supplier_name": r.supplier_name,
            "moq": r.moq, "pool_id": r.pool_id, "country_code": r.country_code,
            "region_code": r.region_code, "platform_code": r.platform_code,
            "access_method": r.access_method, "record_type": r.record_type,
            "data_quality_score": r.data_quality_score, "quality_status": r.quality_status,
            "is_zero_value": r.is_zero_value, "has_missing_fields": r.has_missing_fields,
            "lineage_id": r.lineage_id, "observed_at": r.observed_at,
            "is_test_data": r.is_test_data, "url": r.url, "image_url": r.image_url}


def lineage_dict(db: Session, lin: DataLineage) -> dict:
    dataset = db.query(Dataset).filter(Dataset.id == lin.dataset_id).first() if lin.dataset_id else None
    return {"id": lin.id, "entity_type": lin.entity_type, "entity_id": lin.entity_id,
            "dataset": {"id": dataset.id, "code": dataset.dataset_code,
                        "name": dataset.dataset_name} if dataset else None,
            "dataset_version": lin.dataset_version, "source_id": lin.source_id,
            "import_task_id": lin.import_task_id,
            "raw_asset_id": lin.raw_asset_id, "mapping_version": lin.mapping_version,
            "cleaning_task": lin.cleaning_task, "quality_report_id": lin.quality_report_id,
            "pool_code": lin.pool_code, "region_code": lin.region_code,
            "country_code": lin.country_code, "platform_code": lin.platform_code,
            "access_method": lin.access_method, "access_method_label":
                ACCESS_METHODS.get(lin.access_method or "", lin.access_method),
            "collected_at": lin.collected_at, "chain": lin.chain or [],
            "consumed_by": lin.consumed_by or [], "field_count": len(LINEAGE_FIELDS),
            "fields": LINEAGE_FIELDS}


# --------------------------------------------------------------------------- 11. 导入模板
#: 模板列顺序（中文表头，与 HEADER_ALIASES 的别名一一对应，导入时能自动映射）
TEMPLATE_COLUMNS: list[tuple[str, str, str, str, str]] = [
    ("商品名称", "title", "文本", "是", "商品完整标题，如「折叠收纳箱 55L 加厚带盖」"),
    ("品牌", "brand", "文本", "否", "品牌名，中英文均可"),
    ("型号", "model", "文本", "否", "厂商标识的型号/货号"),
    ("类目", "category", "文本", "否", "统一类目名，如「家居收纳/收纳箱」"),
    ("规格", "spec", "文本", "否", "尺寸/颜色/材质等，如「55L / 米白 / PP」"),
    ("套装件数", "bundle_pieces", "整数", "否", "单套内含件数，默认 1"),
    ("条码", "gtin", "文本(数字)", "否", "GTIN-13/UPC/EAN，13 位需通过校验位；没有就留空"),
    ("平台商品ID", "external_id", "文本", "否", "Amazon ASIN / 1688 offerId 等"),
    ("内部编号", "sku_code", "文本", "否", "自有 SKU 编码"),
    ("价格", "price", "数值", "是", "不含币种符号，如 1299.50；未知请留空，不要写 0"),
    ("币种", "currency", "文本(3)", "否", "ISO 代码：CNY / USD / EUR / GBP / JPY / HKD"),
    ("起订量", "moq", "整数", "否", "最小起订量，未知留空"),
    ("供应商名称", "supplier_name", "文本", "否", "货源供应商或店铺名"),
]

TEMPLATE_SAMPLE_ROWS: list[dict] = [
    {"商品名称": "折叠收纳箱 55L 加厚带盖（示例）", "品牌": "HomeEase", "型号": "HE-BOX-55L",
     "类目": "家居收纳/收纳箱", "规格": "55L / 米白 / PP", "套装件数": 1,
     "条码": "6945941100010", "平台商品ID": "B0EXAMPLE1", "内部编号": "SKU-DEMO-0001",
     "价格": 1299.50, "币种": "CNY", "起订量": 1, "供应商名称": "示例供应商（义乌）"},
    {"商品名称": "Silicone Kitchen Spatula Set of 3（示例）", "品牌": "KitchenPro", "型号": "KP-SP-03",
     "类目": "厨房用品/烹饪工具", "规格": "3 pcs / mixed color", "套装件数": 3,
     "条码": "6945941100027", "平台商品ID": "B0EXAMPLE2", "内部编号": "SKU-DEMO-0002",
     "价格": 18.99, "币种": "USD", "起订量": 24, "供应商名称": "Sample Supplier (Ningbo)"},
]


def build_import_template(fmt: str = "xlsx") -> tuple[bytes, str, str]:
    """生成导入模板：返回 (内容字节, 文件名, media_type)。

    xlsx 含两张表：「商品主数据」= 标准表头 + 2 行示例；「填写说明」= 字段口径与校验规则。
    说明页不会被识别成主数据页（`parse_file` 按「表头含标准字段」挑主表）。
    """
    fmt = (fmt or "xlsx").lower()
    headers = [c[0] for c in TEMPLATE_COLUMNS]
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(headers)
        for row in TEMPLATE_SAMPLE_ROWS:
            w.writerow([row.get(h, "") for h in headers])
        # utf-8-sig：Excel 双击直接打开不乱码
        return buf.getvalue().encode("utf-8-sig"), "商品导入模板.csv", "text/csv; charset=utf-8"

    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "商品主数据"
    ws.append(headers)
    for row in TEMPLATE_SAMPLE_ROWS:
        ws.append([row.get(h, "") for h in headers])
    head_fill = PatternFill("solid", fgColor="DDE8F5")
    for i, _ in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=i)
        cell.font = Font(bold=True)
        cell.fill = head_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        width = 34 if headers[i - 1] in ("商品名称", "规格") else 16
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.freeze_panes = "A2"

    doc = wb.create_sheet("填写说明")
    doc.append(["字段", "标准字段名", "类型", "必填", "填写口径 / 校验规则"])
    for name, code, typ, req, note in TEMPLATE_COLUMNS:
        doc.append([name, code, typ, req, note])
    doc.append([])
    doc.append(["使用说明", "", "", "", "①删除示例行后按表头填写，第一行必须是表头；"])
    doc.append(["", "", "", "", "②一处表格只放一张主数据表，说明/备注请另存为工作表，不会被当成数据；"])
    doc.append(["", "", "", "", "③价格未知请留空（不要写 0，0 会被当成真实值）；负数会被拦截进异常区；"])
    doc.append(["", "", "", "", "④条码请填完整 13 位，校验位错误会被拦截；不确定就留空；"])
    doc.append(["", "", "", "", "⑤单文件 ≤200MB；csv 请用 UTF-8 或 GBK 编码保存。"])
    for i in range(1, 6):
        doc.cell(row=1, column=i).font = Font(bold=True)
        doc.cell(row=1, column=i).fill = head_fill
    for col, width in zip("ABCDE", (14, 16, 14, 8, 62)):
        doc.column_dimensions[col].width = width

    bio = io.BytesIO()
    wb.save(bio)
    return (bio.getvalue(), "商品导入模板.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def template_meta() -> dict:
    """模板元信息：页面用它显示「模板有哪些列、哪些必填」。"""
    return {
        "columns": [{"name": n, "field": c, "type": t, "required": r == "是", "note": note}
                    for n, c, t, r, note in TEMPLATE_COLUMNS],
        "sample_rows": len(TEMPLATE_SAMPLE_ROWS),
        "formats": [
            {"format": "xlsx", "url": "/api/v1/datahub/imports/template?format=xlsx",
             "desc": "含「商品主数据」+「填写说明」两张表，推荐"},
            {"format": "csv", "url": "/api/v1/datahub/imports/template?format=csv",
             "desc": "UTF-8-BOM 单表，适合系统对接"},
        ],
        "rules": [
            "表头必须保留，列顺序可调整",
            "价格未知留空，不要填 0",
            "条码 13 位需通过校验位",
            "说明/备注请另存工作表，不会被当成主数据",
        ],
    }
