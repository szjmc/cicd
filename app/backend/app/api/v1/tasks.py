"""任务中心与文件接口。"""
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, require_permission
from app.infrastructure.database.session import get_db
from app.infrastructure.storage.local import get_storage  # 仅旧式本地文件
from app.infrastructure.storage.service import StorageService, StorageValidationError
from app.models.task import AsyncTask, FileRecord, TaskLog
from app.models.user import User
from app.services import task_center
from app.utils.response import model_to_dict, ok, paginated

router = APIRouter(tags=["tasks"])


class TaskCreate(BaseModel):
    task_type: str
    name: str | None = None
    payload: dict = {}


@router.get("/tasks")
def list_tasks(request: Request, page: int = 1, page_size: int = 20, status: str | None = None,
               db: Session = Depends(get_db),
               user: User = Depends(require_permission("task:view"))):
    q = db.query(AsyncTask).filter(AsyncTask.org_id == user.org_id)
    if status:
        q = q.filter(AsyncTask.status == status)
    total = q.count()
    rows = q.order_by(AsyncTask.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return paginated(request, [model_to_dict(r) for r in rows], total, page, page_size)


@router.get("/tasks/{task_id}")
def task_detail(task_id: int, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_permission("task:view"))):
    t = db.query(AsyncTask).filter(AsyncTask.id == task_id, AsyncTask.org_id == user.org_id).first()
    if not t:
        raise HTTPException(status_code=404, detail="任务不存在")
    logs = db.query(TaskLog).filter(TaskLog.task_id == t.id).order_by(TaskLog.id).limit(200).all()
    d = model_to_dict(t)
    d["logs"] = [model_to_dict(l) for l in logs]
    return ok(request, d)


@router.post("/tasks")
def create_task(payload: TaskCreate, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_permission("task:view"))):
    t = task_center.create_task(db, user.org_id, user.id, payload.task_type, payload.name or "", payload.payload)
    task_center.run_task_async(t.id)
    return ok(request, model_to_dict(t), "任务已创建并进入执行队列")


@router.post("/tasks/{task_id}/retry")
def retry(task_id: int, request: Request, db: Session = Depends(get_db),
          user: User = Depends(require_permission("task:view"))):
    t = db.query(AsyncTask).filter(AsyncTask.id == task_id, AsyncTask.org_id == user.org_id).first()
    if not t:
        raise HTTPException(status_code=404, detail="任务不存在")
    try:
        task_center.retry_task(db, t)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(request, model_to_dict(t), "任务已重试")


@router.post("/tasks/{task_id}/cancel")
def cancel(task_id: int, request: Request, db: Session = Depends(get_db),
           user: User = Depends(require_permission("task:view"))):
    t = db.query(AsyncTask).filter(AsyncTask.id == task_id, AsyncTask.org_id == user.org_id).first()
    if not t:
        raise HTTPException(status_code=404, detail="任务不存在")
    try:
        task_center.cancel_task(db, t)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(request, model_to_dict(t), "任务已取消")


# ---------- 事件处理器 ----------
@task_center.register_handler("DEMO_SLEEP")
def _demo_task(db, task):
    import time
    for i in range(1, 4):
        time.sleep(0.2)
        task.progress = i * 30
        db.commit()
        task_center.add_log(db, task, f"step {i}/3 done")
    return {"steps": 3}


@task_center.register_handler("FORECAST_RUN")
def _forecast_task(db, task):
    from app.agents.sales_forecast.service import SalesForecastService
    svc = SalesForecastService(db, task.org_id, task.created_by)
    payload = task.payload or {}
    run = svc.create_run(int(payload["model_id"]), int(payload.get("horizon_days", 7)))
    task.progress = 50
    db.commit()
    result = svc.execute_run(run.id, payload.get("sku_ids"))
    run.task_id = task.id
    db.commit()
    return result


@task_center.register_handler("FORECAST_TASK")
def _forecast_engine_task(db, task):
    """阶段四预测引擎：完整路由 + 滚动回测，不占用请求线程。"""
    from app.services.forecast_service import ForecastService
    payload = task.payload or {}
    svc = ForecastService(db, task.org_id, task.created_by)
    outcome = svc.execute_task(int(payload["forecast_task_id"]))
    task.progress = 100
    db.commit()
    return outcome


@task_center.register_handler("KNOWLEDGE_INGEST")
def _knowledge_ingest(db, task):
    from app.infrastructure.vector_store import get_vector_store
    vs = get_vector_store()
    doc_ids = (task.payload or {}).get("doc_ids") or []
    for i, doc_id in enumerate(doc_ids):
        vs.upsert(task.org_id, "knowledge", str(doc_id), f"doc {doc_id}", {"ingested_by": "task"})
        task.progress = int((i + 1) / max(1, len(doc_ids)) * 100)
        db.commit()
    return {"ingested": len(doc_ids), "provider": vs.provider}


@task_center.register_handler("CONTENT_GENERATION")
def _content_task(db, task):
    from app.agents.content_generation.service import ContentGenerationService
    p = task.payload or {}
    svc = ContentGenerationService(db, task.org_id, task.created_by)
    if p.get("kind") == "IMAGE":
        return svc.generate_image(p)
    if p.get("kind") == "LISTING":
        return svc.generate_listing(p)
    raise ValueError("Unsupported content generation kind")


# ---------- 文件 ----------
@router.post("/files/upload")
async def upload_file(request: Request, file: UploadFile = File(...), db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)):
    """
    为兼容保留的旧上传路径，底层已换成对象存储。

    字节经 ``StorageService`` 写入 MinIO 的 ``cbh-documents`` 桶；``file_records``
    只保留元数据并指向该对象（``storage/objects/{id}/content``）。

    """
    content = await file.read()
    if len(content) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="文件不能超过 20MB")
    svc = StorageService(db)
    try:
        obj = svc.upload(org_id=user.org_id, user_id=user.id, bucket="cbh-documents",
                         filename=file.filename or "upload.bin", data=content,
                         content_type=file.content_type, category="UPLOAD")
    except StorageValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    rec = FileRecord(org_id=user.org_id, filename=obj.filename,
                     file_path=f"storage/objects/{obj.id}/content",
                     mime_type=obj.content_type, file_size=obj.file_size, category="UPLOAD",
                     checksum=obj.file_hash, created_by=user.id)
    db.add(rec)
    db.commit()
    db.refresh(rec)
    data = model_to_dict(rec)
    data.update({"storage_object_id": obj.id, "bucket": obj.bucket_name,
                 "file_url": f"/api/v1/storage/objects/{obj.id}/content"})
    return ok(request, data, "上传成功")


@router.get("/files")
def list_files(request: Request, db: Session = Depends(get_db),
               user: User = Depends(get_current_user)):
    rows = db.query(FileRecord).filter(FileRecord.org_id == user.org_id).order_by(FileRecord.id.desc()).limit(200).all()
    return ok(request, [model_to_dict(r) for r in rows])


@router.get("/files/{file_path:path}")
def download_file(file_path: str, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    """
    带权限控制、组织隔离与路径穿越防护的文件读取。

    兼容三代引用方式：
    ``storage/objects/{id}/content``（对象存储）、登记在 ``file_records`` /
    ``content_assets`` 里的旧本地路径，以及同一路径的 ``/files`` 形式。

    """
    from app.models.content import ContentAsset
    from app.services.object_links import resolve_object

    obj = None
    try:
        obj = resolve_object(db, user.org_id, file_path)
    except ValueError as exc:
        # 绝不透露某对象是否存在于其它组织
        raise HTTPException(status_code=404, detail=str(exc))
    if obj is not None:
        try:
            data = StorageService(db).read_bytes(obj, user.id, ip=None)
        except Exception as exc:  # 适配器不可用 / 对象缺失
            raise HTTPException(status_code=503, detail=f"对象存储不可用: {exc}")
        return Response(content=data, media_type=obj.content_type or "application/octet-stream",
                        headers={"Content-Disposition": f'inline; filename="{obj.filename}"'})

    rec = db.query(FileRecord).filter(FileRecord.file_path == file_path,
                                      FileRecord.org_id == user.org_id).first()
    asset = db.query(ContentAsset).filter(ContentAsset.file_path == file_path,
                                          ContentAsset.org_id == user.org_id).first()
    if not rec and not asset:
        raise HTTPException(status_code=404, detail="文件不存在或无权访问（组织隔离）")
    try:
        path = get_storage().resolve(file_path)
    except ValueError:
        raise HTTPException(status_code=400, detail="非法路径")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="文件在存储中不存在")
    return FileResponse(path, media_type=(rec.mime_type if rec else (asset.mime_type or "application/octet-stream")),
                        filename=Path(file_path).name)
