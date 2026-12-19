"""
基于确定性 TF-IDF 式哈希的本地向量库适配器。

这是一个可真实工作的近似语义检索实现，用于本地/开发环境，
并明确标注 provider="local"（不是 Milvus）。Milvus 适配器另行实现。
"""
import hashlib
import json
import math
import re
import threading
from contextlib import contextmanager
from typing import Any

from app.infrastructure.vector_store.base import VectorStoreAdapter

_TOKEN = re.compile(r"[a-zA-Z0-9\u4e00-\u9fff]+")
DIM = 256


def _tokens(text: str) -> list[str]:
    out: list[str] = []
    for tok in _TOKEN.findall((text or "").lower()):
        if len(tok) <= 2 and all(ord(c) < 128 for c in tok):
            out.append(tok)
        elif all(ord(c) < 128 for c in tok):
            # 英文单词用粗糙字符三元组
            out.append(tok)
            for i in range(len(tok) - 2):
                out.append(tok[i:i + 3])
        else:
            # 中日韩文本：按二元组切分
            out.append(tok)
            for i in range(len(tok) - 1):
                out.append(tok[i:i + 2])
    return out


def embed(text: str) -> list[float]:
    vec = [0.0] * DIM
    for tok in _tokens(text):
        h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
        idx = h % DIM
        sign = 1.0 if (h >> 16) % 2 == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


class LocalVectorStore(VectorStoreAdapter):
    provider = "local"
    is_configured = True

    def __init__(self):
        self._lock = threading.Lock()
        self._session = None

    def bind_session(self, session) -> None:
        """复用调用方的事务（避免请求会话与向量会话各持连接互相阻塞）。"""
        self._session = session

    @contextmanager
    def _db(self):
        if self._session is not None:
            yield self._session, False
            return
        from app.infrastructure.database.session import new_session
        db = new_session()
        try:
            yield db, True
        finally:
            db.close()

    def upsert(self, org_id: int, collection: str, item_id: str, text: str, metadata: dict[str, Any] | None = None) -> None:
        from app.models.task import FileRecord  # noqa: F401 —— 确保模型已加载
        from app.models.customer import CustomerKnowledgeDocument
        from app.models.knowledge import VectorEmbedding
        with self._db() as (db, owns):
            if collection != "knowledge":
                # 通用集合（阶段六 RAG 切片）：任意 collection + item_id 都落在 vector_embeddings
                row = (db.query(VectorEmbedding)
                       .filter(VectorEmbedding.org_id == org_id,
                               VectorEmbedding.collection == collection,
                               VectorEmbedding.item_id == str(item_id)).first())
                vector = embed(text)
                if row is None:
                    row = VectorEmbedding(org_id=org_id, collection=collection,
                                          item_id=str(item_id), text=text, vector=vector,
                                          metadata_json=metadata or {}, dim=DIM)
                    db.add(row)
                else:
                    row.text = text
                    row.vector = vector
                    row.metadata_json = metadata or {}
                db.flush()
                if owns:
                    db.commit()
                return
            if collection == "knowledge":
                doc = db.query(CustomerKnowledgeDocument).filter(
                    CustomerKnowledgeDocument.id == int(item_id),
                    CustomerKnowledgeDocument.org_id == org_id,
                ).first()
                if doc:
                    doc.embedding = json.dumps({"provider": "local", "vector": embed(text), "meta": metadata or {}})
                    db.flush()
                    if owns:
                        db.commit()

    def _fetch(self, org_id: int, collection: str) -> list[dict]:
        from app.models.customer import CustomerKnowledgeDocument
        from app.models.knowledge import VectorEmbedding
        with self._db() as (db, owns):
            if collection != "knowledge":
                rows = (db.query(VectorEmbedding)
                        .filter(VectorEmbedding.org_id == org_id,
                                VectorEmbedding.collection == collection).all())
                return [{"id": r.item_id, "title": (r.metadata_json or {}).get("title"),
                         "text": r.text, "doc_type": (r.metadata_json or {}).get("doc_type"),
                         "product_id": (r.metadata_json or {}).get("product_id"),
                         "metadata": r.metadata_json or {}, "vector": r.vector} for r in rows]
            docs = db.query(CustomerKnowledgeDocument).filter(
                CustomerKnowledgeDocument.org_id == org_id,
                CustomerKnowledgeDocument.is_active == True,  # noqa: E712 —— 忽略与 True/False 的比较告警
            ).all()
            out = []
            for d in docs:
                vec = None
                if d.embedding:
                    try:
                        payload = json.loads(d.embedding)
                        vec = payload.get("vector")
                    except Exception:
                        vec = None
                if vec is None:
                    text = f"{d.title} {d.content}"
                    vec = embed(text)
                    d.embedding = json.dumps({"provider": "local", "vector": vec})
                    db.flush()
                    if owns:
                        db.commit()
                out.append({"id": d.id, "title": d.title, "text": d.content, "doc_type": d.doc_type,
                            "product_id": d.product_id, "metadata": {}, "vector": vec})
            return out

    def search(self, org_id: int, collection: str, query: str, top_k: int = 5) -> list[dict]:
        qv = embed(query)
        scored = []
        for item in self._fetch(org_id, collection):
            score = cosine(qv, item["vector"])
            scored.append({
                "id": item["id"], "title": item["title"], "text": item["text"],
                "doc_type": item["doc_type"], "product_id": item["product_id"],
                "metadata": item.get("metadata") or {},
                "score": round(score, 6), "provider": self.provider,
            })
        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored[:top_k]

    def delete(self, org_id: int, collection: str, item_id: str) -> None:
        from app.models.customer import CustomerKnowledgeDocument
        from app.models.knowledge import VectorEmbedding
        with self._db() as (db, owns):
            if collection != "knowledge":
                (db.query(VectorEmbedding)
                 .filter(VectorEmbedding.org_id == org_id,
                         VectorEmbedding.collection == collection,
                         VectorEmbedding.item_id == str(item_id))
                 .delete(synchronize_session=False))
                db.flush()
                if owns:
                    db.commit()
                return
            doc = db.query(CustomerKnowledgeDocument).filter(
                CustomerKnowledgeDocument.id == int(item_id),
                CustomerKnowledgeDocument.org_id == org_id,
            ).first()
            if doc:
                doc.embedding = None
                db.flush()
                if owns:
                    db.commit()
