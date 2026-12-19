"""统一响应辅助函数。"""
from typing import Any, Sequence

from fastapi import Request
from fastapi.encoders import jsonable_encoder


def ok(request: Request, data: Any = None, message: str = "success") -> dict:
    return {"code": 200, "message": message,
            "data": jsonable_encoder(data), "request_id": getattr(request.state, "request_id", "")}


def paginated(request: Request, items: Sequence, total: int, page: int, page_size: int) -> dict:
    return ok(request, {
        "items": jsonable_encoder(items),
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size if page_size else 0,
    })


def model_to_dict(obj, fields: list[str] | None = None) -> dict:
    if obj is None:
        return {}
    fields = fields or [c.name for c in obj.__table__.columns]
    out = {}
    for f in fields:
        v = getattr(obj, f, None)
        if hasattr(v, "isoformat"):
            v = v.isoformat()
        out[f] = v
    return out
