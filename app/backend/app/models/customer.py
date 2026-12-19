"""智能客服域。"""
from sqlalchemy import (Boolean, Column, DateTime, ForeignKey, Integer, Numeric, String,
                        Text)
from app.models.base import OrgBase, utcnow


class CustomerConversation(OrgBase):
    __tablename__ = "customer_conversations"
    buyer_id = Column(String(200), nullable=True, index=True)
    buyer_name = Column(String(200), nullable=True)
    platform_id = Column(Integer, ForeignKey("platforms.id"), nullable=True)
    store_id = Column(Integer, ForeignKey("stores.id"), nullable=True)
    channel = Column(String(50), default="EMAIL", nullable=False)
    language = Column(String(20), default="en", nullable=False)
    status = Column(String(50), default="OPEN", nullable=False)  # OPEN|PENDING|CLOSED（待处理|处理中|已关闭）
    subject = Column(String(500), nullable=True)
    last_message_at = Column(DateTime(timezone=True), nullable=True, index=True)


class CustomerMessage(OrgBase):
    __tablename__ = "customer_messages"
    conversation_id = Column(Integer, ForeignKey("customer_conversations.id"), nullable=False, index=True)
    sender_type = Column(String(20), nullable=False)  # BUYER|AGENT|SYSTEM|AI_DRAFT（买家|Agent|系统|AI 草稿）
    content = Column(Text, nullable=False)
    translated_content = Column(Text, nullable=True)
    language = Column(String(20), nullable=True)
    status = Column(String(50), default="RECEIVED", nullable=False)  # RECEIVED|DRAFT|PENDING_CONFIRM|CONFIRMED|SENT|UNKNOWN|FAILED（已接收|草稿|待确认|已确认|已发送|未知|失败）
    is_ai_draft = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class CustomerProduct(OrgBase):
    __tablename__ = "customer_products"
    conversation_id = Column(Integer, ForeignKey("customer_conversations.id"), nullable=False, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=True)
    sku_id = Column(Integer, ForeignKey("product_skus.id"), nullable=True)
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=True)
    relation_type = Column(String(50), default="MENTIONED", nullable=False)


class CustomerKnowledgeDocument(OrgBase):
    __tablename__ = "customer_knowledge_documents"
    title = Column(String(500), nullable=False)
    content = Column(Text, nullable=False)
    doc_type = Column(String(50), default="FAQ", nullable=False)  # FAQ|PRODUCT|POLICY|MANUAL（问答|产品|政策|手册）
    product_id = Column(Integer, ForeignKey("products.id"), nullable=True)
    source_object_id = Column(Integer, ForeignKey("storage_objects.id"), nullable=True)
    embedding = Column(Text, nullable=True)  # 浮点数 JSON 列表，模拟向量存储
    is_active = Column(Boolean, default=True, nullable=False)


class CustomerTicket(OrgBase):
    __tablename__ = "customer_tickets"
    conversation_id = Column(Integer, ForeignKey("customer_conversations.id"), nullable=True)
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=True)
    ticket_type = Column(String(50), nullable=False)  # REFUND|COMPENSATION|REPLACEMENT|OTHER（退款|补偿|换货|其他）
    title = Column(String(500), nullable=False)
    description = Column(Text, nullable=True)
    amount = Column(Numeric(18, 2), nullable=True)
    currency = Column(String(10), default="USD", nullable=False)
    status = Column(String(50), default="PENDING_APPROVAL", nullable=False)
    verified = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class CustomerTicketEvent(OrgBase):
    __tablename__ = "customer_ticket_events"
    ticket_id = Column(Integer, ForeignKey("customer_tickets.id"), nullable=False, index=True)
    event_type = Column(String(50), nullable=False)
    from_status = Column(String(50), nullable=True)
    to_status = Column(String(50), nullable=True)
    operator_id = Column(Integer, nullable=True)
    note = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class CustomerApproval(OrgBase):
    __tablename__ = "customer_approvals"
    ticket_id = Column(Integer, ForeignKey("customer_tickets.id"), nullable=False, index=True)
    approver_id = Column(Integer, nullable=True)
    decision = Column(String(20), nullable=False)  # APPROVED|REJECTED（已通过|已驳回）
    comment = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
