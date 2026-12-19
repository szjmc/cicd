"""
统一的异步任务中心。

耗时工作（AI 生成、预测、向量入库）跑在后台线程池，
不会阻塞 HTTP 请求线程。任务状态落 PostgreSQL；Redis 只作快速状态缓存。
"""
import logging
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Callable

from app.infrastructure.database.session import new_session
from app.models.task import AsyncTask, TaskLog

logger = logging.getLogger(__name__)

_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="taskcenter")
_registry: dict[str, Callable[..., Any]] = {}


def utcnow():
    return datetime.now(timezone.utc)


def register_handler(task_type: str):
    def deco(fn):
        _registry[task_type] = fn
        return fn
    return deco


def create_task(db, org_id: int, user_id: int | None, task_type: str, name: str = "",
                payload: dict | None = None, max_retries: int = 3) -> AsyncTask:
    task = AsyncTask(org_id=org_id, created_by=user_id, task_type=task_type, name=name or task_type,
                     payload=payload or {}, max_retries=max_retries, status="PENDING", progress=0)
    db.add(task)
    db.commit()
    db.refresh(task)
    add_log(db, task, "Task created")
    return task


def add_log(db, task: AsyncTask, message: str, level: str = "INFO"):
    db.add(TaskLog(org_id=task.org_id, task_id=task.id, level=level, message=message[:4000]))
    db.commit()


def _set_status(db, task: AsyncTask, status: str, progress: int | None = None,
                result: dict | None = None, error: str | None = None):
    task.status = status
    if progress is not None:
        task.progress = progress
    if result is not None:
        task.result = result
    if error is not None:
        task.error_message = error[:4000]
    if status in ("RUNNING",) and not task.started_at:
        task.started_at = utcnow()
    if status in ("SUCCESS", "FAILED", "CANCELLED"):
        task.finished_at = utcnow()
        if status == "SUCCESS":
            task.progress = 100
    db.commit()


def run_task_async(task_id: int):
    """在线程中后台调度处理器执行。"""
    _executor.submit(_run_task, task_id)


def _run_task(task_id: int):
    db = new_session()
    try:
        task = db.query(AsyncTask).filter(AsyncTask.id == task_id).first()
        if not task:
            return
        if task.status == "CANCELLED":
            return
        handler = _registry.get(task.task_type)
        if not handler:
            _set_status(db, task, "FAILED", error=f"No handler registered for task type {task.task_type}")
            return
        _set_status(db, task, "RUNNING", progress=5)
        add_log(db, task, "Handler started")
        try:
            result = handler(db, task)
            _set_status(db, task, "SUCCESS", result=result if isinstance(result, dict) else {"result": result})
            add_log(db, task, "Task completed successfully")
        except Exception as exc:
            logger.exception("Task %s failed", task_id)
            add_log(db, task, f"Error: {exc}\n{traceback.format_exc()[:2000]}", level="ERROR")
            if task.retry_count < task.max_retries:
                task.retry_count += 1
                _set_status(db, task, "PENDING", error=str(exc))
                add_log(db, task, f"Scheduled retry {task.retry_count}/{task.max_retries}")
                _executor.submit(_run_task, task_id)
            else:
                _set_status(db, task, "FAILED", error=str(exc))
    finally:
        db.close()


def retry_task(db, task: AsyncTask) -> AsyncTask:
    if task.status not in ("FAILED", "CANCELLED"):
        raise ValueError("Only FAILED or CANCELLED tasks can be retried")
    task.status = "PENDING"
    task.error_message = None
    task.progress = 0
    task.retry_count = 0
    db.commit()
    add_log(db, task, "Manual retry requested")
    run_task_async(task.id)
    return task


def cancel_task(db, task: AsyncTask) -> AsyncTask:
    if task.status in ("SUCCESS", "FAILED"):
        raise ValueError("Finished tasks cannot be cancelled")
    task.status = "CANCELLED"
    task.finished_at = utcnow()
    db.commit()
    add_log(db, task, "Task cancelled by user")
    return task
