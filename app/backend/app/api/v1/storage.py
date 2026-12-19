"""
存储 API（基于 MinIO 的对象存储）。

所有文件流量都经 StorageService → StorageAdapter。PostgreSQL 只存元数据。
每次读取都做组织隔离并记访问日志。
"""
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.deps import (get_current_user, require_any_button_permission,
                           require_button_permission, require_permission)
from app.infrastructure.database.session import get_db
from app.infrastructure.storage.base import ObjectNotFound, StorageUnavailable
from app.infrastructure.storage.service import (
    StorageService, StorageValidationError, storage_status,
)
from app.models.storage import StorageAccessLog, StorageObject
from app.models.user import User
from app.utils.response import model_to_dict, ok, paginated

router = APIRouter(prefix="/storage", tags=["storage"])

FILE_UPLOAD_BUTTONS = [
    "button:system_storage:upload_file",
    "button:system_knowledge_bases:upload_file",
]


def _svc(db: Session) -> StorageService:
    return StorageService(db)


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("/status")
def storage_status_endpoint(request: Request,
                            user: User = Depends(get_current_user)):
    status = storage_status()
    status["buckets_expected"] = status.pop("buckets", [])
    return ok(request, status)


@router.post("/buckets/ensure")
def ensure_buckets(request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_permission("system:admin"))):
    try:
        return ok(request, _svc(db).ensure_buckets())
    except StorageUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@router.post("/upload")
async def upload(request: Request, file: UploadFile = File(...),
                 bucket: str = Form("cbh-temp"), category: str | None = Form(None),
                 db: Session = Depends(get_db),
                 user: User = Depends(require_any_button_permission(FILE_UPLOAD_BUTTONS, "file:upload"))):
    payload = await file.read()
    try:
        obj = _svc(db).upload(
            org_id=user.org_id, user_id=user.id, bucket=bucket,
            filename=file.filename or "upload.bin", data=payload,
            content_type=file.content_type, category=category,
        )
    except StorageValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except StorageUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    data = model_to_dict(obj)
    data["presigned_url"] = None
    return ok(request, data)


@router.post("/uploads/init")
def init_multipart(request: Request, payload: dict, db: Session = Depends(get_db),
                   user: User = Depends(require_any_button_permission(FILE_UPLOAD_BUTTONS, "file:upload"))):
    bucket = payload.get("bucket", "cbh-temp")
    filename = payload.get("filename") or "upload.bin"
    total_parts = int(payload.get("total_parts") or 1)
    try:
        obj, task, upload = _svc(db).init_multipart(
            org_id=user.org_id, user_id=user.id, bucket=bucket,
            filename=filename, total_parts=total_parts)
    except StorageValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except StorageUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    return ok(request, {"object_id": obj.id, "upload_task_id": task.id,
                        "upload_id": upload.upload_id, "total_parts": total_parts})


@router.post("/uploads/{task_id}/parts")
async def upload_part(task_id: int, request: Request,
                      part_number: int = Form(...), file: UploadFile = File(...),
                      db: Session = Depends(get_db),
                      user: User = Depends(require_any_button_permission(FILE_UPLOAD_BUTTONS, "file:upload"))):
    payload = await file.read()
    try:
        part = _svc(db).upload_part(task_id, part_number, payload)
    except StorageValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except StorageUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    return ok(request, part)


@router.post("/uploads/{task_id}/complete")
def complete_multipart(task_id: int, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(require_any_button_permission(FILE_UPLOAD_BUTTONS, "file:upload"))):
    try:
        obj = _svc(db).complete_multipart(task_id)
    except StorageValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except StorageUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    return ok(request, model_to_dict(obj))


@router.get("/objects")
def list_objects(request: Request, bucket: str | None = None,
                 q: str | None = None, page: int = 1, page_size: int = 20,
                 db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    query = db.query(StorageObject).filter(StorageObject.org_id == user.org_id,
                                           StorageObject.upload_status != "DELETED")
    if bucket:
        query = query.filter(StorageObject.bucket_name == bucket)
    if q:
        query = query.filter(StorageObject.filename.ilike(f"%{q}%"))
    total = query.count()
    rows = (query.order_by(StorageObject.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    return paginated(request, [model_to_dict(r) for r in rows], total, page, page_size)


@router.get("/objects/{object_id}")
def get_object(object_id: int, request: Request, db: Session = Depends(get_db),
               user: User = Depends(get_current_user)):
    try:
        obj = _svc(db).get(object_id, user.org_id)
    except ObjectNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    data = model_to_dict(obj)
    data["presigned_url"] = _svc(db).presigned_url(obj, user.id, _client_ip(request))["url"]
    return ok(request, data)


@router.get("/objects/{object_id}/download")
def download_object(object_id: int, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    """权限校验 + 短时效预签名 URL（TTL ≤ 1 小时）。"""
    try:
        obj = _svc(db).get(object_id, user.org_id)
        info = _svc(db).presigned_url(obj, user.id, _client_ip(request))
    except ObjectNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except StorageUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    return ok(request, info)


@router.get("/objects/{object_id}/content")
def object_content(object_id: int, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    """经 API 流式返回字节（不走预签名）—— 同样记访问日志。"""
    try:
        obj = _svc(db).get(object_id, user.org_id)
        data = _svc(db).read_bytes(obj, user.id, _client_ip(request))
    except ObjectNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except StorageUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    return Response(content=data, media_type=obj.content_type or "application/octet-stream",
                    headers={"Content-Disposition": f'inline; filename="{obj.filename}"'})


@router.get("/objects/{object_id}/verify")
def verify_object(object_id: int, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    try:
        obj = _svc(db).get(object_id, user.org_id)
        return ok(request, _svc(db).verify_hash(obj))
    except ObjectNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.delete("/objects/{object_id}")
def delete_object(object_id: int, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_button_permission("button:system_storage:delete_file", "file:upload"))):
    try:
        obj = _svc(db).get(object_id, user.org_id)
    except ObjectNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return ok(request, _svc(db).delete(obj, user.id))


@router.get("/access-logs")
def access_logs(request: Request, page: int = 1, page_size: int = 20,
                db: Session = Depends(get_db),
                user: User = Depends(require_permission("system:admin"))):
    query = db.query(StorageAccessLog).filter(StorageAccessLog.org_id == user.org_id)
    total = query.count()
    rows = (query.order_by(StorageAccessLog.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    return paginated(request, [model_to_dict(r) for r in rows], total, page, page_size)


@router.post("/cleanup")
def cleanup(request: Request, older_than_minutes: int = Query(60, ge=1, le=10080),
            db: Session = Depends(get_db),
            user: User = Depends(require_permission("system:admin"))):
    return ok(request, _svc(db).cleanup_orphans(older_than_minutes))


@router.get("/stub-object")
def stub_object(bucket: str, key: str, expires: int, request: Request,
                db: Session = Depends(get_db)):
    """
    仅用于下发*测试替身*产生的预签名 URL。

    生产 MinIO 适配器返回的是直连 MinIO 的真实预签名 URL，
    因此真实部署下本接口不可达。

    """
    from datetime import datetime, timezone
    from app.infrastructure.storage import get_storage
    adapter = get_storage()
    if adapter.mode != "test_stub":
        raise HTTPException(status_code=404, detail="not found")
    if expires < int(datetime.now(timezone.utc).timestamp()):
        raise HTTPException(status_code=410, detail="预签名地址已过期")
    obj = db.query(StorageObject).filter(StorageObject.bucket_name == bucket,
                                         StorageObject.object_key == key).first()
    if obj is None:
        raise HTTPException(status_code=404, detail="对象不存在")
    data = adapter.get_object(bucket, key)
    return Response(content=data, media_type=obj.content_type or "application/octet-stream")
