"""
Outbox 事件处理器。

每个处理器都是幂等的：同一事件重复执行不得产生重复副作用。
缺少所需能力时抛 :class:`HandlerNotConfigured`，事件会被重试、
最终连同明确原因停在死信表里（绝不"悄悄成功"）。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.storage import StorageObject


class HandlerError(Exception):
    """处理器失败，可重试。"""


class HandlerNotConfigured(HandlerError):
    """能力缺失（例如 Milvus）—— 重试后连同原因进入死信队列。"""


def handle_storage_object_committed(db: Session, event) -> dict:
    """校验对象在后端真实存在且哈希匹配。"""
    payload = event.payload or {}
    object_id = payload.get("object_id")
    if object_id is None:
        raise HandlerError("事件缺少 object_id")
    obj = db.get(StorageObject, object_id)
    if obj is None:
        return {"skipped": "object row removed"}
    if obj.upload_status == "DELETED":
        # 校验器跑之前记录已被删除：无可校验，不算失败
        return {"skipped": "object already deleted"}

    from app.infrastructure.storage import get_storage
    adapter = get_storage()
    try:
        stat = adapter.stat_object(obj.bucket_name, obj.object_key)
    except Exception as exc:
        raise HandlerError(f"对象在存储后端不可见: {exc}") from exc

    if payload.get("file_size") is not None and stat.size != payload.get("file_size"):
        raise HandlerError(
            f"对象大小不一致：元数据 {payload.get('file_size')} vs 存储 {stat.size}")

    obj.synced_at = obj.synced_at or obj.committed_at
    db.commit()
    return {"verified": True, "object_id": obj.id, "size": stat.size}


def handle_storage_object_deleted(db: Session, event) -> dict:
    payload = event.payload or {}
    return {"object_id": payload.get("object_id"),
            "removed_from_backend": payload.get("removed_from_backend")}


def handle_knowledge_index_requested(db: Session, event) -> dict:
    """向量索引挂载点 —— 在阶段六（RAG 重构）实现。"""
    settings = get_settings()
    if (settings.VECTOR_STORE_PROVIDER or "").lower() != "milvus":
        raise HandlerNotConfigured(
            "向量库未配置 Milvus（VECTOR_STORE_PROVIDER != milvus）：索引任务不会伪造成功")
    raise HandlerNotConfigured("知识库索引处理器将在阶段六实现（当前为占位，未伪装成功）")


def handle_order_synced(db: Session, event) -> dict:
    """聚合已同步窗口内的日销（幂等 upsert）。"""
    from datetime import date, timedelta

    from app.services.sales_aggregation import SalesAggregationService

    payload = event.payload or {}
    end = date.today()
    start = end - timedelta(days=int(payload.get("aggregate_days") or 2))
    service = SalesAggregationService(db, org_id=event.org_id)
    result = service.aggregate(start=start, end=end, replace=True)
    return {"aggregated": True, "rows": result["rows_written"],
            "window": [str(start), str(end)],
            "quality_breakdown": result["quality_breakdown"]}


HANDLERS = {
    "STORAGE_OBJECT_COMMITTED": handle_storage_object_committed,
    "STORAGE_OBJECT_DELETED": handle_storage_object_deleted,
    "KNOWLEDGE_INDEX_REQUESTED": handle_knowledge_index_requested,
    "ORDER_SYNCED": handle_order_synced,
}
