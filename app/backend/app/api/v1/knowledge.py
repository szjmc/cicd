"""RAG 知识库 API（阶段六）：/knowledge/bases、/documents、/search、/stats。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.deps import require_any_permission, require_button_permission, require_permission
from app.infrastructure.database.session import get_db
from app.models.user import User
from app.services.rag_service import RagError, RagService
from app.utils.response import ok

router = APIRouter(prefix="/knowledge", tags=["RAG knowledge"])

VIEW = require_any_permission(["cs:console:view", "cs:knowledge:manage", "agent:customer_service"])
MANAGE = require_permission("cs:knowledge:manage")


class BaseIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    code: str | None = None
    description: str | None = None
    chunk_size: int = Field(default=600, ge=120, le=4000)
    chunk_overlap: int = Field(default=80, ge=0, le=400)
    is_default: bool = False


class IngestIn(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    knowledge_base_id: int | None = None
    doc_type: str = "FAQ"
    object_id: int | None = None
    text: str | None = None
    product_id: int | None = None
    metadata: dict | None = None


class SearchIn(BaseModel):
    query: str = Field(min_length=1)
    knowledge_base_id: int | None = None
    top_k: int = Field(default=5, ge=1, le=20)
    min_score: float = 0.0
    verify_facts: bool = True


def _handle(exc: Exception) -> HTTPException:
    text = str(exc)
    if text.startswith("KB_NOT_FOUND") or text.startswith("DOCUMENT_NOT_FOUND") \
            or text.startswith("OBJECT_NOT_FOUND"):
        return HTTPException(status_code=404, detail=text)
    return HTTPException(status_code=400, detail=text)


@router.get("/stats")
def stats(request: Request, db: Session = Depends(get_db), user: User = Depends(VIEW)):
    return ok(request, RagService(db, user.org_id, user.id).stats())


# ------------------------------------------------------------------- 知识库
@router.get("/bases")
def list_bases(request: Request, db: Session = Depends(get_db), user: User = Depends(VIEW)):
    svc = RagService(db, user.org_id, user.id)
    svc.default_base()  # 首次访问自动创建默认知识库（幂等）
    return ok(request, [{"id": b.id, "name": b.name, "code": b.code,
                         "description": b.description, "chunk_size": b.chunk_size,
                         "chunk_overlap": b.chunk_overlap, "is_default": b.is_default,
                         "is_active": b.is_active, "document_count": b.document_count,
                         "chunk_count": b.chunk_count, "collection": b.collection,
                         "embedding_model": b.embedding_model,
                         "embedding_dim": b.embedding_dim,
                         "created_at": b.created_at.isoformat() if b.created_at else None}
                        for b in svc.list_bases()])


@router.post("/bases")
def create_base(payload: BaseIn, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_button_permission("button:system_knowledge_bases:manage_knowledge_documents", "cs:knowledge:manage"))):
    svc = RagService(db, user.org_id, user.id)
    try:
        base = svc.create_base(name=payload.name, code=payload.code,
                               description=payload.description, chunk_size=payload.chunk_size,
                               chunk_overlap=payload.chunk_overlap, is_default=payload.is_default)
    except RagError as exc:
        raise _handle(exc)
    return ok(request, {"id": base.id, "code": base.code, "collection": base.collection},
              "知识库已创建")


# --------------------------------------------------------------- 文档
@router.get("/documents")
def list_documents(request: Request, knowledge_base_id: int | None = None,
                   status: str | None = None, db: Session = Depends(get_db),
                   user: User = Depends(VIEW)):
    svc = RagService(db, user.org_id, user.id)
    rows = svc.list_documents(knowledge_base_id, status)
    return ok(request, [{**RagService._document_dict(d),
                         "knowledge_base": next((b.name for b in svc.list_bases()
                                                 if b.id == d.knowledge_base_id), None)}
                        for d in rows])


@router.post("/documents")
def ingest_document(payload: IngestIn, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_button_permission("button:system_knowledge_bases:manage_knowledge_documents", "cs:knowledge:manage"))):
    svc = RagService(db, user.org_id, user.id)
    try:
        result = svc.ingest(title=payload.title, base_id=payload.knowledge_base_id,
                            doc_type=payload.doc_type, storage_object_id=payload.object_id,
                            text=payload.text, product_id=payload.product_id,
                            metadata=payload.metadata)
    except RagError as exc:
        raise _handle(exc)
    if not result.get("ok"):
        # 解析失败必须显式报错，而不是返回一个空文档
        raise HTTPException(status_code=422,
                            detail=f"{result.get('error_code', 'PARSE_FAILED')}: "
                                   f"{result['document']['error_message']}")
    return ok(request, {**result["document"], "chunks": result["chunks"][:5],
                        "vector_provider": result.get("vector_provider")},
              f"文档已切片入库（{result['document']['chunk_count']} 个切片）")


@router.get("/documents/{document_id}")
def document_detail(document_id: int, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(VIEW)):
    svc = RagService(db, user.org_id, user.id)
    try:
        doc = svc.get_document(document_id)
    except RagError as exc:
        raise _handle(exc)
    chunks = svc.chunks_of(document_id)
    return ok(request, {**RagService._document_dict(doc),
                        "chunks": [RagService._chunk_dict(c) for c in chunks]})


@router.delete("/documents/{document_id}")
def delete_document(document_id: int, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_button_permission("button:system_knowledge_bases:manage_knowledge_documents", "cs:knowledge:manage"))):
    svc = RagService(db, user.org_id, user.id)
    try:
        return ok(request, svc.delete_document(document_id), "文档已下线")
    except RagError as exc:
        raise _handle(exc)


# ------------------------------------------------------------------ 检索
@router.post("/search")
def search(payload: SearchIn, request: Request, db: Session = Depends(get_db),
           user: User = Depends(VIEW)):
    svc = RagService(db, user.org_id, user.id)
    try:
        return ok(request, svc.search(payload.query, base_id=payload.knowledge_base_id,
                                      top_k=payload.top_k, min_score=payload.min_score,
                                      verify=payload.verify_facts))
    except RagError as exc:
        raise _handle(exc)
