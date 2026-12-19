"""M1 智能客服 Agent API。"""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agents.customer_service.service import CustomerServiceAgentService
from app.core.deps import require_button_permission, require_permission
from app.infrastructure.database.session import get_db
from app.models.customer import CustomerKnowledgeDocument
from app.models.user import User
from app.utils.response import model_to_dict, ok

router = APIRouter(prefix="/customer-service", tags=["M1-customer-service"])


class MessageIn(BaseModel):
    content: str = Field(min_length=1)
    buyer_id: str | None = None
    buyer_name: str | None = None
    channel: str = "EMAIL"
    language: str = "en"
    conversation_id: int | None = None


class DraftIn(BaseModel):
    conversation_id: int
    content: str


class SendIn(BaseModel):
    final_content: str | None = None


class TranslateIn(BaseModel):
    text: str
    target_language: str = "en"


class TicketIn(BaseModel):
    ticket_type: str = "REFUND"
    title: str
    description: str | None = None
    order_no: str | None = None
    amount: float | None = None
    currency: str = "CNY"
    conversation_id: int | None = None


class ApprovalIn(BaseModel):
    decision: str
    comment: str = ""


class KnowledgeIn(BaseModel):
    title: str
    content: str = ""
    doc_type: str = "FAQ"
    product_id: int | None = None
    # 通过 /api/v1/storage/upload 上传的原件（PDF/MD/TXT）；文本在此抽取
    object_id: int | None = None


@router.get("/conversations")
def conversations(request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_permission("cs:console:view"))):
    svc = CustomerServiceAgentService(db, user.org_id, user.id)
    return ok(request, [model_to_dict(c) for c in svc.list_conversations()])


@router.get("/conversations/{cid}/messages")
def messages(cid: int, request: Request, db: Session = Depends(get_db),
             user: User = Depends(require_permission("cs:console:view"))):
    svc = CustomerServiceAgentService(db, user.org_id, user.id)
    if not svc.get_conversation(cid):
        raise HTTPException(status_code=404, detail="会话不存在")
    return ok(request, [model_to_dict(m) for m in svc.list_messages(cid)])


@router.post("/messages")
def ingest(payload: MessageIn, request: Request, db: Session = Depends(get_db),
           user: User = Depends(require_permission("cs:console:view")),
           _agent_user: User = Depends(require_button_permission(
               "button:customer_service_console:use_customer_agent", "agent:customer_service"))):
    svc = CustomerServiceAgentService(db, user.org_id, user.id)
    return ok(request, svc.ingest_message(payload.model_dump()), "消息已接入并生成待确认草稿")


@router.post("/drafts")
def create_draft(payload: DraftIn, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_permission("cs:console:view")),
                 _agent_user: User = Depends(require_button_permission(
                     "button:customer_service_console:use_customer_agent", "agent:customer_service"))):
    svc = CustomerServiceAgentService(db, user.org_id, user.id)
    conv = svc.get_conversation(payload.conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="会话不存在")
    intent = svc.recognize_intent(payload.content)
    oc = svc.verify_order_facts(payload.content)
    return ok(request, svc.generate_draft(conv, payload.content, intent, oc), "草稿已生成（待人工确认）")


@router.post("/messages/{message_id}/send")
def send(message_id: int, payload: SendIn, request: Request, db: Session = Depends(get_db),
         user: User = Depends(require_button_permission("button:customer_service_console:send_message", "cs:message:send"))):
    svc = CustomerServiceAgentService(db, user.org_id, user.id)
    try:
        return ok(request, svc.confirm_and_send(message_id, payload.final_content), "已人工确认")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/translate")
def translate(payload: TranslateIn, request: Request, db: Session = Depends(get_db),
              user: User = Depends(require_button_permission("button:customer_service_console:use_customer_agent", "agent:customer_service"))):
    svc = CustomerServiceAgentService(db, user.org_id, user.id)
    try:
        return ok(request, svc.translate(payload.text, payload.target_language))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class RecommendIn(BaseModel):
    query: str | None = None
    budget: float | None = None
    store_code: str | None = None
    limit: int = 3


@router.post("/recommend-products")
def recommend_products(payload: RecommendIn, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(require_button_permission("button:customer_service_console:use_customer_agent", "agent:customer_service"))):
    """售前商品推荐：按预算与店铺过滤真实商品事实，返回前 N 个推荐。"""
    svc = CustomerServiceAgentService(db, user.org_id, user.id)
    return ok(request, svc.recommend_products(payload.query, payload.budget,
                                               payload.store_code, max(1, min(payload.limit, 10))))


@router.get("/knowledge")
def knowledge(request: Request, db: Session = Depends(get_db),
              user: User = Depends(require_permission("cs:console:view"))):
    rows = db.query(CustomerKnowledgeDocument).filter(
        CustomerKnowledgeDocument.org_id == user.org_id).order_by(CustomerKnowledgeDocument.id.desc()).all()
    return ok(request, [model_to_dict(d, ["id", "title", "content", "doc_type", "product_id",
                                          "source_object_id", "is_active", "created_at"])
                        for d in rows])


@router.post("/knowledge")
def add_knowledge(payload: KnowledgeIn, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_permission("cs:knowledge:manage"))):
    content = payload.content or ""
    obj = None
    if payload.object_id is not None:
        from app.infrastructure.storage.service import StorageService
        from app.models.storage import StorageObject
        obj = db.get(StorageObject, payload.object_id)
        if obj is None or obj.org_id != user.org_id:
            raise HTTPException(status_code=404, detail="原始文档不存在或无权访问")
        if obj.upload_status != "COMMITTED":
            raise HTTPException(status_code=409, detail=f"原始文档状态为 {obj.upload_status}")
        if not content:
            # 纯文本类原件会被抽取到可检索的 content 字段
            if (obj.content_type or "").startswith("text/") or obj.filename.lower().endswith(
                    (".txt", ".md", ".csv", ".json")):
                raw = StorageService(db).read_bytes(obj, user.id)
                content = raw.decode("utf-8", errors="ignore")[:20000]
            else:
                raise HTTPException(
                    status_code=400,
                    detail=f"无法从 {obj.content_type} 自动抽取正文，请同时提供 content 文本")
    if not content.strip():
        raise HTTPException(status_code=400, detail="知识正文不能为空")
    doc = CustomerKnowledgeDocument(org_id=user.org_id, title=payload.title, content=content,
                                    doc_type=payload.doc_type, product_id=payload.product_id,
                                    source_object_id=(obj.id if obj else None),
                                    created_by=user.id)
    db.add(doc)
    db.commit()
    db.refresh(doc)
    from app.infrastructure.vector_store import get_vector_store
    vs = get_vector_store()
    vs.upsert(user.org_id, "knowledge", str(doc.id), f"{doc.title} {doc.content}", {"doc_type": doc.doc_type})
    # 阶段六：同一份知识同时进入 RAG 切片索引（解析 → 切片 → Embedding），失败不阻断 legacy 入库
    rag_info = None
    try:
        from app.services.rag_service import RagService
        rag = RagService(db, user.org_id, user.id).ingest_if_new(
            title=doc.title, text=doc.content, doc_type=doc.doc_type, product_id=doc.product_id,
            metadata={"legacy_document_id": doc.id, "source_object_id": doc.source_object_id})
        rag_info = {"document_id": rag["document"]["id"],
                    "chunks": rag["document"]["chunk_count"],
                    "deduplicated": bool(rag.get("deduplicated")),
                    "status": rag["document"]["status"]}
    except Exception as exc:
        rag_info = {"error": str(exc)[:200]}
    return ok(request, {"id": doc.id, "vector_provider": vs.provider,
                        "source_object_id": doc.source_object_id,
                        "original_sha256": (obj.file_hash if obj else None),
                        "rag": rag_info},
              "知识已入库并建立向量（含 RAG 切片）")


@router.post("/knowledge/search")
def search_knowledge(query: str, request: Request, top_k: int = 4, db: Session = Depends(get_db),
                     user: User = Depends(require_permission("cs:console:view"))):
    svc = CustomerServiceAgentService(db, user.org_id, user.id)
    hits = svc.retrieve_knowledge(query, top_k)
    return ok(request, {"query": query, "hits": hits, "count": len(hits),
                        "note": "向量召回结果必须与 PostgreSQL 业务事实交叉核验"})


@router.get("/tickets")
def tickets(request: Request, db: Session = Depends(get_db),
            user: User = Depends(require_permission("cs:console:view"))):
    svc = CustomerServiceAgentService(db, user.org_id, user.id)
    return ok(request, [model_to_dict(t) for t in svc.list_tickets()])


@router.post("/tickets")
def create_ticket(payload: TicketIn, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_permission("cs:ticket:create"))):
    svc = CustomerServiceAgentService(db, user.org_id, user.id)
    try:
        res = svc.create_ticket(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(request, {"ticket": model_to_dict(res["ticket"]), "order_verified": res["order_verified"]},
              "工单已创建，等待审批")


@router.post("/tickets/{ticket_id}/approve")
def approve_ticket(ticket_id: int, payload: ApprovalIn, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_permission("cs:ticket:approve"))):
    svc = CustomerServiceAgentService(db, user.org_id, user.id)
    try:
        return ok(request, svc.approve_ticket(ticket_id, payload.decision, payload.comment), "审批已记录")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/stats")
def stats(request: Request, db: Session = Depends(get_db),
          user: User = Depends(require_permission("cs:console:view"))):
    svc = CustomerServiceAgentService(db, user.org_id, user.id)
    return ok(request, svc.stats())
