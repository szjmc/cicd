"""RAG service (阶段六): 知识库 → 原文（MinIO）→ 解析 → 切片 → Embedding → 向量检索 → 事实回查。

Hard rules:
1. 原始文件只存 MinIO（`StorageService`），库里只留 `storage_object_id` + 哈希 + 解析状态。
2. 切片是唯一进入向量索引的单位；没有解析出正文一律 FAILED，绝不索引空文档。
3. 检索结果必须回查 PostgreSQL 业务事实（商品/SKU/订单号），不允许让向量结果直接当事实。
4. 跨组织一律 404/不可见。
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.infrastructure.vector_store import get_vector_store
from app.models.commerce import Order, Product, ProductSku
from app.models.knowledge import (KnowledgeBase, KnowledgeChunk, KnowledgeDocument,
                                  VectorEmbedding)
from app.models.storage import StorageObject
from app.services.audit_service import record_audit
from app.services.document_parsing import (UnsupportedDocument, chunk_text, estimate_tokens,
                                           parse_document)

DOC_TYPES = ("FAQ", "POLICY", "MANUAL", "PRODUCT", "OTHER")
STATUS_PENDING = "PENDING"
STATUS_INDEXED = "INDEXED"
STATUS_FAILED = "FAILED"
STATUS_DELETED = "DELETED"

# 订单号形态不唯一：旧种子 MOCK-YYYYMMDD-NNNNN，订单同步生成的
# MOCK-YYYYMMDD-org-store-seq。必须整串匹配，否则会把真实订单误判为 mismatch。
_ORDER_NO = re.compile(r"\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+){2,}\b")
_SKU_CODE = re.compile(r"\bSKU[0-9A-Za-z\-]{2,}\b")


class RagError(ValueError):
    """携带显式错误码的业务异常，供 API 层使用。"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


class RagService:
    def __init__(self, db: Session, org_id: int, user_id: int | None = None):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id
        self.vs = get_vector_store()
        self.vs.bind_session(db)  # 同一事务：写入与切片一起提交，避免跨连接锁竞争

    # ------------------------------------------------------------------ 知识库
    def list_bases(self) -> list[KnowledgeBase]:
        return (self.db.query(KnowledgeBase)
                .filter(KnowledgeBase.org_id == self.org_id)
                .order_by(KnowledgeBase.is_default.desc(), KnowledgeBase.id).all())

    def default_base(self) -> KnowledgeBase:
        row = (self.db.query(KnowledgeBase)
               .filter(KnowledgeBase.org_id == self.org_id,
                       KnowledgeBase.is_default == True)  # noqa: E712 —— 忽略与 True/False 的比较告警
               .order_by(KnowledgeBase.id).first())
        if row is None:
            row = (self.db.query(KnowledgeBase)
                   .filter(KnowledgeBase.org_id == self.org_id)
                   .order_by(KnowledgeBase.id).first())
        if row is None:
            row = self.create_base(name="默认知识库", code="default", is_default=True,
                                   description="系统自动创建的默认检索域")
        return row

    def get_base(self, base_id: int) -> KnowledgeBase:
        row = (self.db.query(KnowledgeBase)
               .filter(KnowledgeBase.id == base_id, KnowledgeBase.org_id == self.org_id)
               .first())
        if row is None:
            raise RagError(f"KB_NOT_FOUND: 知识库 {base_id} 不存在或不属于当前组织")
        return row

    def create_base(self, *, name: str, code: str | None = None, description: str | None = None,
                    chunk_size: int = 600, chunk_overlap: int = 80,
                    is_default: bool = False) -> KnowledgeBase:
        code = (code or name).strip().lower().replace(" ", "-")[:100]
        existing = (self.db.query(KnowledgeBase)
                    .filter(KnowledgeBase.org_id == self.org_id,
                            KnowledgeBase.code == code).first())
        if existing is not None:
            raise RagError(f"KB_CODE_EXISTS: 知识库编码 {code} 已存在")
        if is_default:
            for row in self.list_bases():
                row.is_default = False
        base = KnowledgeBase(org_id=self.org_id, name=name, code=code, description=description,
                             chunk_size=max(120, int(chunk_size)),
                             chunk_overlap=max(0, int(chunk_overlap)),
                             is_default=is_default, created_by=self.user_id)
        self.db.add(base)
        self.db.commit()
        self.db.refresh(base)
        record_audit(self.db, self.org_id, self.user_id, "KNOWLEDGE_BASE_CREATE",
                     "knowledge_base", base.id, f"{base.code} chunk={base.chunk_size}")
        return base

    # -------------------------------------------------------------- 文档
    def list_documents(self, base_id: int | None = None, status: str | None = None,
                       limit: int = 100) -> list[KnowledgeDocument]:
        query = self.db.query(KnowledgeDocument).filter(KnowledgeDocument.org_id == self.org_id)
        if base_id:
            query = query.filter(KnowledgeDocument.knowledge_base_id == base_id)
        if status:
            query = query.filter(KnowledgeDocument.status == status)
        return query.order_by(KnowledgeDocument.id.desc()).limit(limit).all()

    def get_document(self, document_id: int) -> KnowledgeDocument:
        row = (self.db.query(KnowledgeDocument)
               .filter(KnowledgeDocument.id == document_id,
                       KnowledgeDocument.org_id == self.org_id).first())
        if row is None:
            raise RagError(f"DOCUMENT_NOT_FOUND: 文档 {document_id} 不存在或不属于当前组织")
        return row

    def chunks_of(self, document_id: int) -> list[KnowledgeChunk]:
        return (self.db.query(KnowledgeChunk)
                .filter(KnowledgeChunk.org_id == self.org_id,
                        KnowledgeChunk.document_id == document_id,
                        KnowledgeChunk.is_active == True)  # noqa: E712 —— 忽略与 True/False 的比较告警
                .order_by(KnowledgeChunk.chunk_index).all())

    def ingest(self, *, title: str, base_id: int | None = None, doc_type: str = "FAQ",
               storage_object_id: int | None = None, text: str | None = None,
               product_id: int | None = None, metadata: dict | None = None) -> dict:
        """解析 → 切片 → 向量化 → 建索引，返回文档及其切片摘要。"""
        if doc_type not in DOC_TYPES:
            raise RagError(f"DOC_TYPE_INVALID: doc_type 只能是 {list(DOC_TYPES)}")
        base = self.get_base(base_id) if base_id else self.default_base()

        obj: StorageObject | None = None
        if storage_object_id is not None:
            obj = self.db.get(StorageObject, storage_object_id)
            if obj is None or obj.org_id != self.org_id:
                raise RagError("OBJECT_NOT_FOUND: 原始文件不存在或无权访问")
            if obj.upload_status != "COMMITTED":
                raise RagError(f"OBJECT_NOT_READY: 原始文件状态为 {obj.upload_status}")

        document = KnowledgeDocument(
            org_id=self.org_id, knowledge_base_id=base.id, title=title[:500], doc_type=doc_type,
            source=("OBJECT" if obj else "TEXT"),
            storage_object_id=(obj.id if obj else None),
            filename=(obj.filename if obj else None),
            content_type=(obj.content_type if obj else "text/plain"),
            byte_size=(obj.file_size if obj else 0),
            content_hash=(obj.file_hash if obj else None),
            product_id=product_id, metadata_json=metadata or {},
            status=STATUS_PENDING, created_by=self.user_id)
        self.db.add(document)
        self.db.commit()
        self.db.refresh(document)

        try:
            data = None
            if obj is not None:
                from app.infrastructure.storage.service import StorageService
                data = StorageService(self.db).read_bytes(obj, self.user_id)
            parsed = parse_document(data, document.filename, document.content_type, text=text)
            if not document.content_hash:
                document.content_hash = hashlib.sha256(
                    (parsed.text or "").encode("utf-8")).hexdigest()
            chunks = chunk_text(parsed.text, base.chunk_size, base.chunk_overlap)
            if not chunks:
                raise UnsupportedDocument("切片结果为空")
            self._persist_chunks(base, document, chunks, parsed.parser, parsed.warnings,
                                 product_id=product_id, metadata=metadata or {})
            document.status = STATUS_INDEXED
            document.parser = parsed.parser
            document.text_length = len(parsed.text)
            document.chunk_count = len(chunks)
            document.indexed_at = _now()
            document.error_message = None
            self._refresh_base_stats(base)
            self.db.commit()
            record_audit(self.db, self.org_id, self.user_id, "KNOWLEDGE_DOCUMENT_INDEX",
                         "knowledge_document", document.id,
                         f"{document.title} chunks={document.chunk_count} parser={parsed.parser}")
        except (UnsupportedDocument, RagError, ValueError) as exc:
            document.status = STATUS_FAILED
            document.error_message = str(exc)[:2000]
            document.chunk_count = 0
            self.db.commit()
            record_audit(self.db, self.org_id, self.user_id, "KNOWLEDGE_DOCUMENT_FAILED",
                         "knowledge_document", document.id, str(exc)[:400])
            return {"document": self._document_dict(document), "chunks": [],
                    "ok": False, "error_code": _code_of(str(exc))}

        return {"document": self._document_dict(document),
                "chunks": [self._chunk_dict(c) for c in self.chunks_of(document.id)],
                "ok": True, "vector_provider": self.vs.provider}

    def ingest_if_new(self, *, title: str, text: str, doc_type: str = "FAQ",
                      base_id: int | None = None, product_id: int | None = None,
                      metadata: dict | None = None) -> dict:
        """幂等入库：同组织同正文哈希已索引时直接复用，避免知识原文重复切片。"""
        digest = hashlib.sha256((text or "").encode("utf-8")).hexdigest()
        existing = (self.db.query(KnowledgeDocument)
                    .filter(KnowledgeDocument.org_id == self.org_id,
                            KnowledgeDocument.content_hash == digest,
                            KnowledgeDocument.status == STATUS_INDEXED).first())
        if existing is not None:
            return {"document": self._document_dict(existing),
                    "chunks": [self._chunk_dict(c) for c in self.chunks_of(existing.id)],
                    "ok": True, "deduplicated": True, "vector_provider": self.vs.provider}
        return self.ingest(title=title, base_id=base_id, doc_type=doc_type, text=text,
                           product_id=product_id, metadata=metadata)

    def _persist_chunks(self, base: KnowledgeBase, document: KnowledgeDocument, chunks: list[dict],
                        parser: str, warnings: list[str], *, product_id: int | None,
                        metadata: dict) -> None:
        # 双库模式下知识切片在 PG、文档在 MySQL：MySQL 事务回滚时 PG 里的切片不会跟着回滚，
        # 于是同一个 document_id 重试就会撞 uq_knowledge_chunk_doc_index（实测过）。
        # 这里先按 (org, document) 清一遍，让「重建切片」变成幂等操作。
        stale = (self.db.query(KnowledgeChunk)
                 .filter(KnowledgeChunk.org_id == self.org_id,
                         KnowledgeChunk.document_id == document.id).all())
        for row in stale:
            self.db.delete(row)
        if stale:
            self.db.flush()

        for index, chunk in enumerate(chunks):
            meta = {"title": document.title, "doc_type": document.doc_type,
                    "document_id": document.id, "knowledge_base_id": base.id,
                    "chunk_index": index, "product_id": product_id or document.product_id,
                    "parser": parser, **metadata}
            row = KnowledgeChunk(org_id=self.org_id, knowledge_base_id=base.id,
                                 document_id=document.id, chunk_index=index,
                                 content=chunk["content"], char_start=chunk["char_start"],
                                 char_end=chunk["char_end"],
                                 token_estimate=estimate_tokens(chunk["content"]),
                                 vector_id=f"doc{document.id}-c{index}",
                                 metadata_json={**meta, "parse_warnings": warnings},
                                 created_by=self.user_id)
            self.db.add(row)
            self.db.flush()
            self.vs.upsert(self.org_id, base.collection, row.vector_id,
                           self._embed_text(document.title, chunk["content"]), meta)
        self.db.flush()

    @staticmethod
    def _embed_text(title: str, content: str) -> str:
        return f"{title}\n{content}"

    def _refresh_base_stats(self, base: KnowledgeBase) -> None:
        docs = (self.db.query(KnowledgeDocument)
                .filter(KnowledgeDocument.org_id == self.org_id,
                        KnowledgeDocument.knowledge_base_id == base.id,
                        KnowledgeDocument.status == STATUS_INDEXED).count())
        chunks = (self.db.query(KnowledgeChunk)
                  .filter(KnowledgeChunk.org_id == self.org_id,
                          KnowledgeChunk.knowledge_base_id == base.id,
                          KnowledgeChunk.is_active == True).count())  # noqa: E712 —— 忽略与 True/False 的比较告警
        base.document_count = docs
        base.chunk_count = chunks

    def delete_document(self, document_id: int) -> dict:
        document = self.get_document(document_id)
        base = self.get_base(document.knowledge_base_id)
        rows = (self.db.query(KnowledgeChunk)
                .filter(KnowledgeChunk.org_id == self.org_id,
                        KnowledgeChunk.document_id == document.id).all())
        for row in rows:
            if row.vector_id:
                try:
                    self.vs.delete(self.org_id, base.collection, row.vector_id)
                except Exception:  # pragma: no cover —— 存储侧清理是尽力而为
                    pass
            # 切片是派生索引（原文仍在 Document 里），跨库删文档时直接物理删除：
            # 只做软删会留下孤儿行，下次同 document_id 重建就撞唯一键。
            self.db.delete(row)
        document.status = STATUS_DELETED
        self._refresh_base_stats(base)
        self.db.commit()
        record_audit(self.db, self.org_id, self.user_id, "KNOWLEDGE_DOCUMENT_DELETE",
                     "knowledge_document", document.id, document.title)
        return {"document_id": document.id, "deactivated_chunks": len(rows)}

    # --------------------------------------------------------------- 检索
    def search(self, query: str, *, base_id: int | None = None, top_k: int = 5,
               min_score: float = 0.0, verify: bool = True) -> dict:
        if not (query or "").strip():
            raise RagError("QUERY_REQUIRED: 检索问题不能为空")
        bases = [self.get_base(base_id)] if base_id else [b for b in self.list_bases()
                                                          if b.is_active]
        if not bases:
            return {"query": query, "hits": [], "count": 0, "bases": [],
                    "vector_provider": self.vs.provider,
                    "note": "当前组织还没有知识库，请先创建并导入文档"}

        raw_hits: list[dict] = []
        for base in bases:
            try:
                found = self.vs.search(self.org_id, base.collection, query,
                                       top_k=max(1, int(top_k)))
            except Exception as exc:  # pragma: no cover —— 适配器故障必须可见
                raise RagError(f"VECTOR_STORE_ERROR: {exc}")
            for hit in found:
                hit["knowledge_base_id"] = base.id
                hit["knowledge_base"] = base.name
                raw_hits.append(hit)
        raw_hits.sort(key=lambda h: h.get("score", 0.0), reverse=True)

        hits: list[dict] = []
        for hit in raw_hits[:max(1, int(top_k))]:
            chunk = self._chunk_by_vector_id(hit.get("id"))
            if chunk is None:
                # 向量库与库里不一致时明确暴露，不静默丢弃
                hits.append({"chunk_id": None, "vector_id": hit.get("id"),
                             "document_id": None, "title": hit.get("title"),
                             "text": hit.get("text"), "score": hit.get("score"),
                             "stale_vector": True})
                continue
            if float(hit.get("score") or 0) < float(min_score or 0):
                continue
            doc = self.db.get(KnowledgeDocument, chunk.document_id)
            hits.append({
                "chunk_id": chunk.id, "vector_id": chunk.vector_id,
                "document_id": chunk.document_id,
                "chunk_index": chunk.chunk_index,
                "title": (doc.title if doc else hit.get("title")),
                "doc_type": (doc.doc_type if doc else hit.get("doc_type")),
                "product_id": (doc.product_id if doc else hit.get("product_id")),
                "knowledge_base_id": chunk.knowledge_base_id,
                "text": chunk.content, "score": round(float(hit.get("score") or 0), 6),
                "stale_vector": False,
            })

        payload = {"query": query, "hits": hits, "count": len(hits),
                   "bases": [{"id": b.id, "name": b.name, "code": b.code} for b in bases],
                   "vector_provider": self.vs.provider,
                   "production_ready": self.vs.provider == "milvus"}
        if verify:
            payload["fact_check"] = self.verify_facts(query, hits)
        return payload

    def _chunk_by_vector_id(self, vector_id: str | None) -> KnowledgeChunk | None:
        if not vector_id:
            return None
        return (self.db.query(KnowledgeChunk)
                .filter(KnowledgeChunk.org_id == self.org_id,
                        KnowledgeChunk.vector_id == str(vector_id),
                        KnowledgeChunk.is_active == True)  # noqa: E712 —— 忽略与 True/False 的比较告警
                .first())

    # -------------------------------------------------------------- 事实核验
    def verify_facts(self, query: str, hits: list[dict]) -> dict:
        """向量结果必须与 PostgreSQL 业务事实交叉核验（订单号 / SKU / 商品）。"""
        text = " ".join([query or ""] + [h.get("text") or "" for h in hits])
        # Current supported order-number families end in a numeric sequence. Excluding
        # tokens such as the non-order marker ARENA-DEMO-ALL-MODULES-V1 avoids treating
        # a conspicuous demo label as an order that then fails the business-fact lookup.
        sku_codes = sorted(set(_SKU_CODE.findall(text)))[:5]
        sku_code_set = set(sku_codes)
        found_nos = {n for n in _ORDER_NO.findall(text)
                     if n.rsplit("-", 1)[-1].isdigit() and n not in sku_code_set}
        # 只保留最长串，避免 "A-B-C" 同时产出前缀候选
        order_nos = sorted(n for n in found_nos
                           if not any(o != n and o.startswith(n + "-") for o in found_nos))
        orders = []
        for order_no in order_nos[:5]:
            order = (self.db.query(Order)
                     .filter(Order.org_id == self.org_id, Order.order_no == order_no).first())
            orders.append({"order_no": order_no, "found": bool(order),
                           "status": (order.status if order else None),
                           "amount": (order.total_amount if order else None),
                           "currency": (order.currency if order else None)})

        skus = []
        for code in sku_codes:
            row = (self.db.query(ProductSku)
                   .filter(ProductSku.org_id == self.org_id, ProductSku.sku_code == code).first())
            skus.append({"sku_code": code, "found": bool(row), "sku_id": (row.id if row else None)})

        products = []
        for hit in hits:
            pid = hit.get("product_id")
            if not pid:
                continue
            product = (self.db.query(Product)
                       .filter(Product.id == pid, Product.org_id == self.org_id).first())
            products.append({"product_id": pid, "found": bool(product),
                             "name": (product.name if product else None)})

        mismatches = [o["order_no"] for o in orders if not o["found"]]
        mismatches += [s["sku_code"] for s in skus if not s["found"]]
        mismatches += [f"product:{p['product_id']}" for p in products if not p["found"]]
        return {
            "checked": True,
            "orders": orders,
            "skus": skus,
            "products": products,
            "mismatches": mismatches,
            "ok": not mismatches,
            "note": ("命中内容中的订单号/SKU 已回查数据库；mismatches 非空时必须人工核实，"
                     "不得把知识库文本当作事实直接回复"),
            "source": "POSTGRES_BUSINESS_FACTS",
        }

    # ------------------------------------------------------------------- 视图
    def stats(self) -> dict:
        bases = self.list_bases()
        docs = (self.db.query(KnowledgeDocument)
                .filter(KnowledgeDocument.org_id == self.org_id).all())
        by_status: dict[str, int] = {}
        for d in docs:
            by_status[d.status] = by_status.get(d.status, 0) + 1
        chunks = (self.db.query(KnowledgeChunk)
                  .filter(KnowledgeChunk.org_id == self.org_id,
                          KnowledgeChunk.is_active == True).count())  # noqa: E712 —— 忽略与 True/False 的比较告警
        vectors = (self.db.query(VectorEmbedding)
                   .filter(VectorEmbedding.org_id == self.org_id).count())
        return {"bases": len(bases), "documents": len(docs), "documents_by_status": by_status,
                "chunks": chunks, "vectors": vectors,
                "vector_provider": self.vs.provider,
                "production_ready": self.vs.provider == "milvus"}

    @staticmethod
    def _document_dict(doc: KnowledgeDocument) -> dict:
        return {"id": doc.id, "knowledge_base_id": doc.knowledge_base_id, "title": doc.title,
                "doc_type": doc.doc_type, "source": doc.source,
                "storage_object_id": doc.storage_object_id, "filename": doc.filename,
                "content_type": doc.content_type, "byte_size": doc.byte_size,
                "content_hash": doc.content_hash, "parser": doc.parser,
                "text_length": doc.text_length, "chunk_count": doc.chunk_count,
                "status": doc.status, "error_message": doc.error_message,
                "product_id": doc.product_id,
                "indexed_at": doc.indexed_at.isoformat() if doc.indexed_at else None,
                "created_at": doc.created_at.isoformat() if doc.created_at else None}

    @staticmethod
    def _chunk_dict(chunk: KnowledgeChunk) -> dict:
        return {"id": chunk.id, "document_id": chunk.document_id,
                "chunk_index": chunk.chunk_index, "vector_id": chunk.vector_id,
                "content": chunk.content, "char_start": chunk.char_start,
                "char_end": chunk.char_end, "token_estimate": chunk.token_estimate}


def _code_of(message: str) -> str:
    return message.split(":", 1)[0] if ":" in message else "RAG_FAILED"
