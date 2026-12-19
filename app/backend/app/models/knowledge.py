"""
RAG 知识库域（阶段六）：knowledge_bases / knowledge_documents / knowledge_chunks。

旧表 `customer_knowledge_documents` 继续服务客服 FAQ 流程（D-1 渐进迁移）；
这里的 RAG 流水线承载 原件 → 解析 → 切片 → 向量化 → 检索。
"""
from sqlalchemy import (Boolean, Column, DateTime, ForeignKey, Index, Integer, JSON,
                        String, Text, UniqueConstraint)

from app.models.base import OrgBase, utcnow


class KnowledgeBase(OrgBase):
    """检索范围。每个知识库在向量库中独立隔离（集合名 `kb_<id>`）。"""

    __tablename__ = "knowledge_bases"

    name = Column(String(200), nullable=False)
    code = Column(String(100), nullable=False)
    description = Column(Text, nullable=True)
    embedding_model = Column(String(100), default="local-hash-256", nullable=False)
    embedding_dim = Column(Integer, default=256, nullable=False)
    chunk_size = Column(Integer, default=600, nullable=False)
    chunk_overlap = Column(Integer, default=80, nullable=False)
    is_default = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    document_count = Column(Integer, default=0, nullable=False)
    chunk_count = Column(Integer, default=0, nullable=False)
    created_by = Column(Integer, nullable=True)

    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_knowledge_base_org_code"),
        Index("ix_knowledge_bases_org_default", "org_id", "is_default"),
    )

    @property
    def collection(self) -> str:
        return f"kb_{self.id}"


class KnowledgeDocument(OrgBase):
    """一份已入库的原件（MinIO 对象或内联文本）及其解析结果。"""

    __tablename__ = "knowledge_documents"

    knowledge_base_id = Column(Integer, ForeignKey("knowledge_bases.id"), nullable=False, index=True)
    title = Column(String(500), nullable=False)
    doc_type = Column(String(50), default="FAQ", nullable=False)  # FAQ|POLICY|MANUAL|PRODUCT|OTHER（问答|政策|手册|产品|其他）
    source = Column(String(30), default="TEXT", nullable=False)   # TEXT|OBJECT（文本|对象存储）
    storage_object_id = Column(Integer, ForeignKey("storage_objects.id"), nullable=True)
    filename = Column(String(500), nullable=True)
    content_type = Column(String(200), nullable=True)
    byte_size = Column(Integer, default=0, nullable=False)
    content_hash = Column(String(128), nullable=True)
    parser = Column(String(40), nullable=True)      # text|markdown|csv|json|pdf|docx|html（支持格式）
    text_length = Column(Integer, default=0, nullable=False)
    chunk_count = Column(Integer, default=0, nullable=False)
    # PENDING|PARSING|INDEXED|FAILED|DELETED（待处理|解析中|已索引|失败|已删除）
    status = Column(String(30), default="PENDING", nullable=False, index=True)
    error_message = Column(Text, nullable=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=True)
    metadata_json = Column(JSON, nullable=True)
    indexed_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_knowledge_documents_org_status", "org_id", "status"),
    )


class KnowledgeChunk(OrgBase):
    """被检索的最小单元：只有它会进入向量索引。"""

    __tablename__ = "knowledge_chunks"

    knowledge_base_id = Column(Integer, ForeignKey("knowledge_bases.id"), nullable=False, index=True)
    document_id = Column(Integer, ForeignKey("knowledge_documents.id"), nullable=False, index=True)
    chunk_index = Column(Integer, nullable=False)
    content = Column(Text, nullable=False)
    char_start = Column(Integer, default=0, nullable=False)
    char_end = Column(Integer, default=0, nullable=False)
    token_estimate = Column(Integer, default=0, nullable=False)
    vector_id = Column(String(100), nullable=True)   # 向量库中使用的 id
    embedding = Column(JSON, nullable=True)          # 本地兜底向量（provider=local）
    metadata_json = Column(JSON, nullable=True)      # product_id / doc_type / title ...（字段示例）
    is_active = Column(Boolean, default=True, nullable=False)

    __table_args__ = (
        UniqueConstraint("org_id", "document_id", "chunk_index", name="uq_knowledge_chunk_doc_index"),
        Index("ix_knowledge_chunks_org_doc", "org_id", "document_id"),
    )


class VectorEmbedding(OrgBase):
    """通用本地向量存储（任意集合）。Milvus 适配器不使用此表。"""

    __tablename__ = "vector_embeddings"

    collection = Column(String(100), nullable=False, index=True)
    item_id = Column(String(100), nullable=False)
    text = Column(Text, nullable=False)
    vector = Column(JSON, nullable=False)
    metadata_json = Column(JSON, nullable=True)
    dim = Column(Integer, default=256, nullable=False)
    updated_ts = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("org_id", "collection", "item_id", name="uq_vector_embedding_item"),
    )
