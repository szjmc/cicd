"""智能客服 Agent 服务。"""
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.infrastructure.llm import get_llm
from app.infrastructure.vector_store import get_vector_store
from app.models.commerce import Order, OrderItem, Product
from app.models.customer import (
    CustomerConversation, CustomerMessage, CustomerTicket, CustomerTicketEvent, CustomerApproval,
)
from app.services.audit_service import record_audit

LANGUAGE_NAMES = {"en": "English", "zh": "中文", "ja": "日本語", "ko": "한국어", "es": "Español", "de": "Deutsch"}


class CustomerServiceAgentService:
    def __init__(self, db: Session, org_id: int, user_id: int | None = None):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id
        self.llm = get_llm()
        self.vs = get_vector_store()

    # ---- 会话 ----
    def list_conversations(self):
        return self.db.query(CustomerConversation).filter(
            CustomerConversation.org_id == self.org_id).order_by(
            CustomerConversation.last_message_at.desc().nullslast(), CustomerConversation.id.desc()).all()

    def get_conversation(self, cid: int) -> CustomerConversation | None:
        return self.db.query(CustomerConversation).filter(
            CustomerConversation.id == cid, CustomerConversation.org_id == self.org_id).first()

    def list_messages(self, conversation_id: int):
        return self.db.query(CustomerMessage).filter(
            CustomerMessage.conversation_id == conversation_id,
            CustomerMessage.org_id == self.org_id).order_by(CustomerMessage.id).all()

    def ingest_message(self, payload: dict) -> dict:
        """买家消息接入 → 会话匹配 → 意图识别 → 草稿生成的流水线。"""
        channel = payload.get("channel", "EMAIL")
        buyer_id = payload.get("buyer_id") or "unknown-buyer"
        content = (payload.get("content") or "").strip()
        if not content:
            raise ValueError("Message content is required")
        conv = None
        if payload.get("conversation_id"):
            conv = self.get_conversation(int(payload["conversation_id"]))
        if not conv:
            conv = (self.db.query(CustomerConversation)
                    .filter(CustomerConversation.org_id == self.org_id,
                            CustomerConversation.buyer_id == buyer_id,
                            CustomerConversation.status != "CLOSED").first())
        if not conv:
            conv = CustomerConversation(org_id=self.org_id, buyer_id=buyer_id,
                                        buyer_name=payload.get("buyer_name") or buyer_id,
                                        channel=channel, language=payload.get("language", "en"),
                                        subject=content[:60], status="OPEN", created_by=self.user_id)
            self.db.add(conv)
            self.db.commit()
            self.db.refresh(conv)
        msg = CustomerMessage(org_id=self.org_id, conversation_id=conv.id, sender_type="BUYER",
                              content=content, language=payload.get("language", "en"),
                              status="RECEIVED", created_by=self.user_id)
        self.db.add(msg)
        conv.last_message_at = datetime.now(timezone.utc)
        conv.status = "PENDING"
        self.db.commit()
        self.db.refresh(msg)

        intent = self.recognize_intent(content)
        order_check = self.verify_order_facts(content)
        draft = self.generate_draft(conv, content, intent, order_check)
        return {"conversation_id": conv.id, "message_id": msg.id, "intent": intent,
                "order_verification": order_check, "draft": draft}

    def recognize_intent(self, text: str) -> dict:
        t = text.lower()
        rules = [
            ("REFUND", ["refund", "退款", "money back", "return my money"]),
            ("RETURN", ["return", "退货", "exchange", "换货"]),
            ("SHIPPING", ["ship", "delivery", "物流", "发货", "tracking", "when will"]),
            ("PRODUCT_QUESTION", ["material", "size", "spec", "材质", "尺寸", "参数", "how to use", "怎么用"]),
            ("COMPLAINT", ["broken", "damaged", "坏", "破损", "angry", "complaint", "投诉"]),
            ("ORDER_STATUS", ["order", "订单", "where is my"]),
        ]
        for intent, kws in rules:
            if any(k in t for k in kws):
                return {"intent": intent, "confidence": 0.8, "method": "rule_based"}
        return {"intent": "GENERAL", "confidence": 0.4, "method": "rule_based"}

    def verify_order_facts(self, text: str) -> dict:
        """RAG 结果必须再与 PostgreSQL 中的业务事实核对。"""
        import re
        # 订单号格式不止一种（种子 `MOCK-ORD-000001`、验收造数 `B3-1795102356`、同步单 `SMOKE-SYNC-173741`）。
        # 以前的正则只认 "两段大写 + 纯数字"，遇到 `MOCK-ORD-…` / `SMOKE-SYNC-…` 直接判"消息里没有订单号"，
        # 于是核对结果 checked=False，草稿就不会去查真实订单。这里改成：抓所有"含数字的多段大写串"逐个查库。
        candidates = [c for c in re.findall(r"\b([A-Z][A-Z0-9]*(?:-[A-Z0-9]+){1,5})\b", text or "")
                      if any(ch.isdigit() for ch in c) and len(c) >= 6]
        if not candidates:
            return {"checked": False, "reason": "no order number found in message"}
        order_no = None
        for cand in candidates:
            exists = (self.db.query(Order.id)
                      .filter(Order.org_id == self.org_id, Order.order_no == cand).first())
            if exists:
                order_no = cand
                break
        order_no = order_no or candidates[0]
        order = self.db.query(Order).filter(Order.org_id == self.org_id,
                                            Order.order_no == order_no).first()
        if not order:
            return {"checked": True, "found": False, "order_no": order_no,
                    "note": "消息中出现的订单号在当前组织不存在，必须人工核实后再回复"}
        items = self.db.query(OrderItem).filter(OrderItem.order_id == order.id,
                                                OrderItem.org_id == self.org_id).all()
        return {
            "checked": True, "found": True, "order_no": order.order_no, "status": order.status,
            "amount": order.total_amount, "currency": order.currency,
            "ordered_at": order.ordered_at.isoformat() if order.ordered_at else None,
            "items": [{"sku_id": i.sku_id, "quantity": i.quantity, "unit_price": i.unit_price} for i in items],
            "source": "POSTGRES_BUSINESS_FACTS",
        }

    def retrieve_knowledge(self, query: str, top_k: int = 4) -> list[dict]:
        """先查阶段六 RAG 切片索引，再回退到 legacy 知识文档集合（两者都做事实核验）。"""
        verified: list[dict] = []
        try:
            from app.services.rag_service import RagService
            rag = RagService(self.db, self.org_id, self.user_id).search(
                query, top_k=top_k, verify=True)
            for hit in rag.get("hits") or []:
                verified.append({
                    "id": hit.get("chunk_id") or hit.get("vector_id"),
                    "title": hit.get("title"), "text": hit.get("text"),
                    "doc_type": hit.get("doc_type"), "product_id": hit.get("product_id"),
                    "score": hit.get("score"), "provider": rag.get("vector_provider"),
                    "source": "RAG_CHUNK", "document_id": hit.get("document_id"),
                })
            if verified:
                return verified
        except Exception as exc:  # RAG 未就绪时绝不阻断客服主链路
            self._rag_error = str(exc)

        hits = self.vs.search(self.org_id, "knowledge", query, top_k=top_k)
        for h in hits:
            if h.get("product_id"):
                prod = self.db.query(Product).filter(Product.id == h["product_id"],
                                                     Product.org_id == self.org_id).first()
                h["product_verified"] = bool(prod)
            h["source"] = "LEGACY_KNOWLEDGE"
            verified.append(h)
        return verified

    def recommend_products(self, query: str | None = None, budget: float | None = None,
                           store_code: str | None = None, limit: int = 3) -> dict:
        """售前商品推荐：只按真实商品 / 库存 / 订单事实召回并排序。"""
        from app.agents.customer_service.recommend_service import recommend_products
        return recommend_products(self.db, self.org_id, query=query, budget=budget,
                                  store_code=store_code, limit=limit)

    def generate_draft(self, conv, buyer_text: str, intent: dict, order_check: dict) -> dict:
        kb = self.retrieve_knowledge(buyer_text)
        kb_text = "\n".join(f"- [{k['title']}] {k['text'][:200]}" for k in kb) or "（无命中的知识库内容）"
        facts = ""
        if order_check.get("found"):
            facts = (f"订单 {order_check['order_no']} 状态 {order_check['status']}，"
                     f"金额 {order_check['amount']} {order_check['currency']}")
        elif order_check.get("checked"):
            facts = "消息中的订单号未能在系统中核实，请人工确认后再回复买家，不要承诺任何赔付。"
        system = ("你是跨境电商客服助手。只能基于提供的知识库与订单事实回答，不得编造订单信息或承诺赔付。"
                  "输出一段待人工确认的回复草稿。")
        user = f"买家消息：{buyer_text}\n意图：{intent['intent']}\n知识库：\n{kb_text}\n订单事实：{facts or '无'}"
        resp = self.llm.chat([{"role": "system", "content": system}, {"role": "user", "content": user}],
                             task="buyer_reply")
        draft = CustomerMessage(org_id=self.org_id, conversation_id=conv.id, sender_type="AI_DRAFT",
                                content=resp["content"], language=conv.language,
                                status="PENDING_CONFIRM", is_ai_draft=True, created_by=self.user_id)
        self.db.add(draft)
        self.db.commit()
        self.db.refresh(draft)
        return {
            "message_id": draft.id, "content": resp["content"], "status": draft.status,
            "model": resp.get("model"), "provider": resp.get("provider"), "is_mock": resp.get("mock", False),
            "notice": resp.get("notice"),
            "knowledge_hits": kb,
            "order_facts": order_check,
            "requires_human_confirm": True,
        }

    def translate(self, text: str, target_language: str) -> dict:
        if target_language not in LANGUAGE_NAMES:
            raise ValueError(f"Unsupported target language: {target_language}")
        resp = self.llm.chat([{"role": "system", "content": f"Translate into {LANGUAGE_NAMES[target_language]}."},
                              {"role": "user", "content": text}], task="translate")
        return {"source_text": text, "target_language": target_language,
                "translated_text": resp["content"], "provider": resp.get("provider"),
                "model": resp.get("model"), "is_mock": resp.get("mock", False)}

    def confirm_and_send(self, message_id: int, final_content: str | None = None) -> dict:
        msg = self.db.query(CustomerMessage).filter(
            CustomerMessage.id == message_id, CustomerMessage.org_id == self.org_id).first()
        if not msg:
            raise ValueError("Message not found in current organization")
        if msg.sender_type not in ("AI_DRAFT", "AGENT"):
            raise ValueError("Only agent/AI draft messages can be sent")
        if msg.status in ("SENT", "CONFIRMED"):
            raise ValueError("Message already confirmed/sent")
        if final_content:
            msg.content = final_content
        msg.status = "CONFIRMED"
        msg.updated_by = self.user_id
        self.db.commit()
        # 本部署未配置任何外部连接器：发送状态为 UNKNOWN，
        # 绝不伪造为成功。
        msg.status = "UNKNOWN"
        self.db.commit()
        record_audit(self.db, self.org_id, self.user_id, "CS_MESSAGE_SEND_ATTEMPT", "customer_message", msg.id,
                     "External connector not configured; status recorded as UNKNOWN")
        return {
            "message_id": msg.id, "status": "UNKNOWN",
            "detail": "外部消息通道未配置（无 Amazon/Shopee 发信授权），发送状态记为 UNKNOWN，未伪造发送成功。",
            "delivery_attempted": False,
        }

    # ---- 工单 ----
    def create_ticket(self, payload: dict) -> dict:
        order = None
        if payload.get("order_no"):
            order = self.db.query(Order).filter(Order.org_id == self.org_id,
                                                Order.order_no == payload["order_no"]).first()
            if not order:
                raise ValueError("ORDER_VERIFICATION_FAILED: 订单号在当前组织不存在")
        ticket = CustomerTicket(
            org_id=self.org_id, conversation_id=payload.get("conversation_id"),
            order_id=order.id if order else None, ticket_type=payload.get("ticket_type", "REFUND"),
            title=payload.get("title") or "售后工单", description=payload.get("description"),
            amount=payload.get("amount"), currency=payload.get("currency", "CNY"),
            status="PENDING_APPROVAL", verified=bool(order), created_by=self.user_id,
        )
        self.db.add(ticket)
        self.db.commit()
        self.db.refresh(ticket)
        self._ticket_event(ticket, "CREATED", None, "PENDING_APPROVAL", "工单创建，等待审批")
        return {"ticket": ticket, "order_verified": bool(order)}

    def approve_ticket(self, ticket_id: int, decision: str, comment: str = "") -> dict:
        ticket = self.db.query(CustomerTicket).filter(
            CustomerTicket.id == ticket_id, CustomerTicket.org_id == self.org_id).first()
        if not ticket:
            raise ValueError("Ticket not found in current organization")
        if ticket.status != "PENDING_APPROVAL":
            raise ValueError(f"Ticket status {ticket.status} cannot be approved")
        if ticket.created_by == self.user_id:
            raise ValueError("SEGREGATION_OF_DUTY: 审批人与提交人必须分离")
        if decision not in ("APPROVED", "REJECTED"):
            raise ValueError("decision must be APPROVED or REJECTED")
        if ticket.ticket_type in ("REFUND", "COMPENSATION") and not ticket.verified:
            raise ValueError("高风险售后必须先完成订单核验")
        prev = ticket.status
        ticket.status = decision
        self.db.add(CustomerApproval(org_id=self.org_id, ticket_id=ticket.id, approver_id=self.user_id,
                                     decision=decision, comment=comment))
        self._ticket_event(ticket, "APPROVAL", prev, decision, comment)
        self.db.commit()
        record_audit(self.db, self.org_id, self.user_id, f"CS_TICKET_{decision}", "customer_ticket", ticket.id, comment)
        return {"ticket_id": ticket.id, "status": ticket.status}

    def _ticket_event(self, ticket, etype, frm, to, note):
        self.db.add(CustomerTicketEvent(org_id=self.org_id, ticket_id=ticket.id, event_type=etype,
                                        from_status=frm, to_status=to, operator_id=self.user_id, note=note))
        self.db.commit()

    def list_tickets(self):
        return self.db.query(CustomerTicket).filter(CustomerTicket.org_id == self.org_id).order_by(
            CustomerTicket.id.desc()).all()

    def stats(self) -> dict:
        from sqlalchemy import func
        convs = self.db.query(func.count(CustomerConversation.id)).filter(
            CustomerConversation.org_id == self.org_id).scalar() or 0
        msgs = self.db.query(func.count(CustomerMessage.id)).filter(
            CustomerMessage.org_id == self.org_id).scalar() or 0
        drafts = self.db.query(func.count(CustomerMessage.id)).filter(
            CustomerMessage.org_id == self.org_id, CustomerMessage.is_ai_draft == True).scalar() or 0  # noqa: E712 —— 忽略与 True/False 的比较告警
        tickets = self.db.query(CustomerTicket.status, func.count(CustomerTicket.id)).filter(
            CustomerTicket.org_id == self.org_id).group_by(CustomerTicket.status).all()
        return {"conversations": convs, "messages": msgs, "ai_drafts": drafts,
                "tickets_by_status": {s: c for s, c in tickets}}
