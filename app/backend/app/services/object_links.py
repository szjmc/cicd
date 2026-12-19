"""
对象引用辅助函数。

业务字符串（``evidence_url``、资源 ``file_url``、知识库原件）可能指向对象存储。
这些引用*从不*被盲目信任：先解析出 id，再加载 ``StorageObject`` 行，
校验组织隔离与提交状态后，才允许读取或链接字节。

可接受的形式::

    storage/objects/12/content
    /api/v1/storage/objects/12/content
    api/v1/storage/objects/12/content
    minio://cbh-content/12                （旧版短形式）
"""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.models.storage import StorageObject

_OBJECT_REF = re.compile(r"objects/(\d+)(?:/|$)")
_LEGACY_REF = re.compile(r"^minio://[^/]+/(\d+)$")


def parse_object_ref(ref: str | None) -> int | None:
    """返回存储引用中内嵌的对象 id，没有则返回 ``None``。"""
    if not ref or not isinstance(ref, str):
        return None
    text = ref.strip()
    legacy = _LEGACY_REF.match(text)
    if legacy:
        return int(legacy.group(1))
    match = _OBJECT_REF.search(text)
    return int(match.group(1)) if match else None


def is_storage_ref(ref: str | None) -> bool:
    return parse_object_ref(ref) is not None


def resolve_object(db: Session, org_id: int, ref: str | None,
                   *, require_committed: bool = True) -> StorageObject | None:
    """
    加载引用指向的对象，并强制组织隔离。

    引用不是存储引用时返回 ``None``。
    引用**是**存储引用、但对象不存在、属于其它组织或尚未提交时，抛 ``ValueError``。

    """
    object_id = parse_object_ref(ref)
    if object_id is None:
        return None
    obj = db.get(StorageObject, object_id)
    if obj is None:
        raise ValueError(f"OBJECT_NOT_FOUND: 对象 {object_id} 不存在")
    if obj.org_id != org_id:
        raise ValueError(f"OBJECT_FORBIDDEN: 对象 {object_id} 不属于当前组织")
    if require_committed and obj.upload_status != "COMMITTED":
        raise ValueError(f"OBJECT_NOT_READY: 对象 {object_id} 状态为 {obj.upload_status}")
    return obj


def canonical_url(obj: StorageObject) -> str:
    """前端获取对象字节所用的 API 路径。"""
    return f"/api/v1/storage/objects/{obj.id}/content"


def canonical_path(obj: StorageObject) -> str:
    """存于业务行的存储相对路径（绝不含桶名的完整 URL）。"""
    return f"storage/objects/{obj.id}/content"
