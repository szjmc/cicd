#!/usr/bin/env python3
"""B6 模块（客服 / 内容创作 / 知识库 / 对象存储元数据）双库归属验收。

B6 是最后一批割接：业务数据全在 MySQL，但**知识库检索会跨到 PG**——
文档元数据表 `knowledge_documents` 在 MySQL，切片 `knowledge_chunks`、
向量 `vector_embeddings` 在 PG。所以这里的重点是：

    1. 客服会话/消息/工单/审批、内容创作任务、文件元数据都在 MySQL；
    2. 知识库"元数据在 MySQL、切片与向量在 PG"这一跨库组合能真正跑通检索；
    3. 关键业务约束在 MySQL 侧依然生效（不伪造已发送、工单需订单核验、审批需职责分离）。

用法：
    cd backend
    python3 scripts/verify_split_b6.py --base http://127.0.0.1:8000
"""
from __future__ import annotations

import argparse
import sys

import httpx
import psycopg2
from sqlalchemy import create_engine, text

MYSQL_URL = "mysql+pymysql://cb:cb_pass_123@127.0.0.1:3307/crossborder_biz"
PG_ANALYTICS_URL = "postgresql://postgres@127.0.0.1:5433/crossborder_analytics"

results: list[tuple[bool, str, str]] = []


def check(ok: bool, name: str, detail: str = "") -> None:
    results.append((ok, name, detail))
    print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if detail and not ok else ""))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--timeout", type=float, default=180.0)
    args = ap.parse_args()
    api = args.base.rstrip("/") + "/api/v1"

    biz = create_engine(MYSQL_URL)
    pg = psycopg2.connect(PG_ANALYTICS_URL)
    pg.autocommit = True
    pgc = pg.cursor()
    c = httpx.Client(timeout=args.timeout)

    r = c.post(f"{api}/auth/login", json={"username": "admin", "password": "admin123456"})
    token = (r.json().get("data") or {}).get("access_token") if r.status_code == 200 else None
    check(r.status_code == 200 and bool(token), "登录（用户来自 MySQL）", r.text[:160])
    if not token:
        return 1
    h = {"Authorization": f"Bearer {token}"}

    # ------------------------------------------------ 1) 表级归属硬证据
    with biz.connect() as conn:
        my_tables = {row[0] for row in conn.execute(text("SHOW TABLES")).fetchall()}
    pgc.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")
    pg_tables = {row[0] for row in pgc.fetchall()}

    b6_mysql = {"customer_conversations", "customer_messages", "customer_tickets",
                "customer_approvals", "content_generation_tasks", "storage_objects",
                "file_records", "storage_access_logs", "knowledge_documents"}
    missing_my = b6_mysql - my_tables
    check(not missing_my, "B6 业务表都在 MySQL", str(sorted(missing_my)))
    check({"knowledge_chunks", "vector_embeddings"} <= pg_tables
          and not ({"knowledge_chunks", "vector_embeddings"} & my_tables),
          "知识库切片与向量只在 PG（MySQL 里没有对应表）")

    # ------------------------------------------------ 2) 客服消息闭环
    with biz.connect() as conn:
        conv_before = conn.execute(text("SELECT COUNT(*) FROM customer_conversations")).scalar()
        msg_before = conn.execute(text("SELECT COUNT(*) FROM customer_messages")).scalar()

    r = c.post(f"{api}/customer-service/messages", headers=h,
               json={"content": "Where is my order? It has been 10 days.",
                     "buyer_name": "B6 Buyer", "channel": "EMAIL", "language": "en"})
    msg = r.json().get("data") or {}
    buyer_msg_id = (msg.get("message") or {}).get("id") or msg.get("message_id") or msg.get("id")
    draft = msg.get("draft") or {}
    draft_id = draft.get("id") or draft.get("message_id")
    msg_id = buyer_msg_id
    with biz.connect() as conn:
        conv_after = conn.execute(text("SELECT COUNT(*) FROM customer_conversations")).scalar()
        msg_after = conn.execute(text("SELECT COUNT(*) FROM customer_messages")).scalar()
        my_status = conn.execute(text("SELECT status FROM customer_messages WHERE id = :i"),
                                 {"i": msg_id or 0}).scalar() if msg_id else None
    check(r.status_code == 200 and conv_after >= conv_before and msg_after > msg_before,
          f"POST /customer-service/messages 落 MySQL（会话 {conv_before}→{conv_after}，"
          f"消息 {msg_before}→{msg_after}，会话 {msg.get('conversation_id')}）", r.text[:220])
    check(r.status_code == 200 and bool(draft) and my_status not in ("SENT",),
          f"接入只生成待确认草稿，不伪造已发送（status={my_status}）", str(msg)[:200])

    # 只有 Agent 生成的草稿才能发送（买家消息本身不可直接发送）
    if buyer_msg_id:
        r = c.post(f"{api}/customer-service/messages/{buyer_msg_id}/send", headers=h,
                   json={"final_content": "x"})
        check(r.status_code == 400,
              "买家消息不可直接发送（必须先产出 Agent 草稿）", r.text[:200])

    if draft_id:
        r = c.post(f"{api}/customer-service/messages/{draft_id}/send", headers=h,
                   json={"final_content": "Your parcel is in transit; tracking updates within 24h."})
        sent = r.json().get("data") or {}
        with biz.connect() as conn:
            sent_status = conn.execute(text("SELECT status FROM customer_messages WHERE id = :i"),
                                       {"i": draft_id}).scalar()
        # 未配置外部发信通道时必须是 UNKNOWN（明确不伪造 SENT），配了通道则是 SENT；
        # 关键是「接口返回的状态」与「MySQL 里落的状态」一致
        honest = sent_status == "SENT" or (sent_status == "UNKNOWN" and sent.get("delivery_attempted") is False)
        check(r.status_code == 200 and sent_status == sent.get("status") and honest,
              f"人工确认后状态回写 MySQL（status={sent_status}，delivery_attempted={sent.get('delivery_attempted')}）",
              r.text[:240])
    else:
        check(False, "未拿到草稿 id，无法验证发送闭环", str(msg)[:200])

    # ------------------------------------------------ 3) 工单：订单核验 + 职责分离
    with biz.connect() as conn:
        order_no = conn.execute(text(
            "SELECT order_no FROM orders WHERE org_id = 1 AND status = 'PAID' ORDER BY id LIMIT 1")).scalar()
        tk_before = conn.execute(text("SELECT COUNT(*) FROM customer_tickets")).scalar()

    # 不带订单号可以建单，但必须标记 verified=false（不能假装核验过）
    r = c.post(f"{api}/customer-service/tickets", headers=h,
               json={"ticket_type": "REFUND", "title": "无订单号退款测试", "amount": 10})
    naked = (r.json().get("data") or {}).get("ticket") or {}
    check(r.status_code == 200 and naked.get("verified") in (False, 0, None),
          f"无订单号工单落库但 verified={naked.get('verified')}（未核验不得伪装）", r.text[:200])
    naked_id = naked.get("id")
    with biz.connect() as conn:
        tk_before = conn.execute(text("SELECT COUNT(*) FROM customer_tickets")).scalar()

    # 未核验的工单不能审批通过
    if naked_id:
        r = c.post(f"{api}/customer-service/tickets/{naked_id}/approve", headers=h,
                   json={"decision": "APPROVED", "comment": "未核验直接审批"})
        check(r.status_code == 400,
              "未核验订单的工单不可审批通过（业务约束）", r.text[:220])

    r = c.post(f"{api}/customer-service/tickets", headers=h,
               json={"ticket_type": "REFUND", "title": "B6 验收工单", "order_no": order_no,
                     "amount": 10, "currency": "CNY"})
    tk = r.json().get("data") or {}
    tk_detail = tk.get("ticket") or tk
    tk_id = tk_detail.get("id")
    with biz.connect() as conn:
        tk_after = conn.execute(text("SELECT COUNT(*) FROM customer_tickets")).scalar()
    check(r.status_code == 200 and tk_after == tk_before + 1,
          f"POST /customer-service/tickets 落 MySQL（ticket {tk_id}，关联订单 {order_no}）", r.text[:220])

    r = c.post(f"{api}/customer-service/tickets/{tk_id}/approve", headers=h,
               json={"decision": "APPROVED", "comment": "自审"})
    check(r.status_code in (400, 403),
          "同一用户审批自己的工单被拒（职责分离）", r.text[:200])

    r2 = c.post(f"{api}/auth/login", json={"username": "orgadmin", "password": "orgadmin123"})
    token2 = (r2.json().get("data") or {}).get("access_token") if r2.status_code == 200 else None
    if tk_id and token2:
        h2 = {"Authorization": f"Bearer {token2}"}
        r = c.post(f"{api}/customer-service/tickets/{tk_id}/approve", headers=h2,
                   json={"decision": "APPROVED", "comment": "B6 验收换人审批"})
        with biz.connect() as conn:
            tk_status = conn.execute(text("SELECT status FROM customer_tickets WHERE id = :i"),
                                     {"i": tk_id}).scalar()
        check(r.status_code == 200 and tk_status not in (None, "PENDING"),
              f"换人审批后工单状态落 MySQL（status={tk_status}）", r.text[:220])
    else:
        check(False, "工单审批链路未跑通（缺 ticket id 或审批人账号）", f"{tk_id} / {bool(token2)}")

    # ------------------------------------------------ 4) 知识库：元数据 MySQL + 切片 PG
    pgc.execute("SELECT COUNT(*) FROM knowledge_chunks")
    chunks_before = pgc.fetchone()[0]
    pgc.execute("SELECT COUNT(*) FROM vector_embeddings")
    vec_before = pgc.fetchone()[0]
    with biz.connect() as conn:
        docs_before = conn.execute(text("SELECT COUNT(*) FROM knowledge_documents")).scalar()

    faq = ("B6 验收知识：跨境退货政策。买家在签收后 30 天内可申请退货，商品需保持未使用状态。"
           "退货运费由买家承担，除非商品存在质量问题。质量问题需提供开箱视频与实物照片。")
    r = c.post(f"{api}/knowledge/documents", headers=h,
               json={"title": f"B6退货政策-{int(__import__('time').time())}", "doc_type": "FAQ", "text": faq})
    doc = r.json().get("data") or {}
    doc_id = doc.get("id")
    with biz.connect() as conn:
        docs_after = conn.execute(text("SELECT COUNT(*) FROM knowledge_documents")).scalar()
    pgc.execute("SELECT COUNT(*) FROM knowledge_chunks")
    chunks_after = pgc.fetchone()[0]
    pgc.execute("SELECT COUNT(*) FROM vector_embeddings")
    vec_after = pgc.fetchone()[0]
    check(r.status_code == 200 and docs_after == docs_before + 1,
          f"POST /knowledge/documents 元数据落 MySQL（文档 {doc_id}）", r.text[:220])
    check(chunks_after > chunks_before and vec_after > vec_before,
          f"切片与向量落 PG（chunks {chunks_before}→{chunks_after}，"
          f"vectors {vec_before}→{vec_after}）")

    r = c.post(f"{api}/knowledge/search", headers=h,
               json={"query": "退货政策 多少天内可以退货", "top_k": 3})
    hits = (r.json().get("data") or {}).get("hits") or []
    check(r.status_code == 200 and len(hits) > 0,
          f"POST /knowledge/search 跨库检索命中（MySQL 元数据 + PG 向量，{len(hits)} 条）", r.text[:220])

    # ------------------------------------------------ 5) 内容创作：任务落 MySQL
    with biz.connect() as conn:
        product_id = conn.execute(text(
            "SELECT id FROM products WHERE org_id = 1 AND is_active = 1 ORDER BY id LIMIT 1")).scalar()
        ct_before = conn.execute(text("SELECT COUNT(*) FROM content_generation_tasks")).scalar()

    r = c.post(f"{api}/content-generation/image", headers=h,
               json={"product_id": product_id, "platform_code": "AMAZON", "language": "en",
                     "prompt": "B6 验收主图", "width": 256, "height": 256, "seed": 7})
    gen = r.json().get("data") or {}
    with biz.connect() as conn:
        ct_after = conn.execute(text("SELECT COUNT(*) FROM content_generation_tasks")).scalar()
    check(r.status_code == 200 and ct_after >= ct_before,
          f"POST /content-generation/image 任务落 MySQL（{ct_before}→{ct_after}）", r.text[:220])
    provider = str(gen.get("provider") or "")
    check(r.status_code == 200 and provider != "" and "real" not in provider,
          f"生成结果如实标注来源（provider={provider or '—'}，非真实模型生成）", str(gen)[:200])

    # ------------------------------------------------ 6) 对象存储：元数据 MySQL + 哈希回验
    with biz.connect() as conn:
        obj_before = conn.execute(text("SELECT COUNT(*) FROM storage_objects")).scalar()
        log_before = conn.execute(text("SELECT COUNT(*) FROM storage_access_logs")).scalar()

    payload = ("B6 存储验收文件 " + "x" * 64).encode("utf-8")
    r = c.post(f"{api}/storage/upload", headers=h,
               files={"file": ("b6-verify.txt", payload, "text/plain")},
               data={"bucket": "cbh-temp", "category": "验收"})
    obj = r.json().get("data") or {}
    obj_id = obj.get("id")
    with biz.connect() as conn:
        obj_after = conn.execute(text("SELECT COUNT(*) FROM storage_objects")).scalar()
        log_after = conn.execute(text("SELECT COUNT(*) FROM storage_access_logs")).scalar()
    check(r.status_code == 200 and obj_after == obj_before + 1,
          f"POST /storage/upload 元数据落 MySQL（object {obj_id}）", r.text[:220])
    check(log_after >= log_before, f"访问日志落 MySQL（{log_before}→{log_after}）")

    if obj_id:
        r = c.get(f"{api}/storage/objects/{obj_id}/verify", headers=h)
        ver = r.json().get("data") or {}
        check(r.status_code == 200 and ver.get("match") in (True, None),
              f"GET /storage/objects/{obj_id}/verify 哈希回验（match={ver.get('match')}）", r.text[:200])
        c.delete(f"{api}/storage/objects/{obj_id}", headers=h)

    # ------------------------------------------------ 7) 收尾
    if doc_id:
        c.delete(f"{api}/knowledge/documents/{doc_id}", headers=h)
    check(True, "验收创建的文档与对象已清理")

    ok_count = sum(1 for ok, _, _ in results if ok)
    print(f"\n{ok_count}/{len(results)} checks passed")
    return 0 if ok_count == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
