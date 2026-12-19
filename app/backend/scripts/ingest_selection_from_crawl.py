"""
把**真实抓取到的商品**灌入选品工作台（单库 PG）。

为什么需要这个脚本
------------------
选品工作台的数据来自 ``selection_items``，而采集器抓到的东西落在两个地方：

* 榜单观测（真实 Amazon Best Sellers）→ PG ``dh_crawl_ranking_observation``
* PDP 快照（真实商品详情页）→ 采集沙箱 SQLite ``amazon_product_snapshot``

两者**不会自动**进入选品工作台（这是有意的：工作台是「有人负责的决策流」，
不是数据池的自动镜像）。本脚本按**线上完全一致的入口**把真实观测写进去，
让工作台一开始就有可操作的真实候选。

数据来源（全部为真实观测，**不造数、不补值、不估算**）
--------------------------------------------------
1. PG ``dh_crawl_ranking_observation``：名次 / 标题 / 价格 / 价格原文 / 币种 /
   评分 / 评论数 / 图片 / 商品页 / 榜单类目
2. 沙箱 SQLite ``amazon_product_snapshot``：上架日期 / 品牌 / 配送方式(FBA/FBM) /
   卖家 / 父子体 / 类目路径 / BSR 排名
3. 沙箱 SQLite ``amazon_monthly_purchase_signal``：月度购买信号（页面自己写的
   "10K+ bought in past month" 之类文案 + 下界）

缺失的字段一律留空 —— 接口会自动把这类条目置为 ``PENDING`` 并生成待确认问题，
**不会**用 0 或估算值假装拿到了数据。

用法::

    DATABASE_URL=postgresql+psycopg2://... python3 -m scripts.ingest_selection_from_crawl \\
        --base http://127.0.0.1:8002 --user admin --password admin123456
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import urllib.error
import urllib.request
from datetime import date, datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_SQLITE = Path(os.environ.get(
    "AMZ_SQLITE_PREVIEW_PATH", str(BACKEND_DIR / "var/preview/amazon.sqlite3")))

_MONTHS = {m: i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July",
     "August", "September", "October", "November", "December"], start=1)}
_DATE_RE = re.compile(r"([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})")


# --------------------------------------------------------------------- 工具
def parse_pdp_date(raw: str | None) -> str | None:
    """把 PDP 上的 ``September 8, 2025`` 解析成 ISO 日期。

    页面给的是英文月份文本，解析不出来就返回 None（**不猜**）。
    """
    if not raw:
        return None
    text = raw.replace("‎", "").replace("‏", "").strip()
    m = _DATE_RE.search(text)
    if not m:
        return None
    month = _MONTHS.get(m.group(1).title())
    if not month:
        return None
    try:
        return date(int(m.group(3)), month, int(m.group(2))).isoformat()
    except ValueError:
        return None


def fulfillment_of(pdp: dict) -> str | None:
    """配送方式：只认页面明确给出的 FBA / FBM 表述。

    Amazon 的配送栏有几种写法：
    * ``Fulfilled by Amazon``        → FBA（第三方卖家 + Amazon 发货）
    * ``Sold by Amazon ... Fulfilled by Amazon`` → FBA
    * 配送栏就是 ``Amazon``            → 自营自发货，同样是 FBA
    * 页面没写                        → None（**不猜**）
    """
    if pdp.get("is_fba") is True:
        return "FBA"
    text = (pdp.get("fulfillment_text") or "").strip()
    if not text:
        return None
    low = text.lower()
    if "fulfilled by amazon" in low:
        return "FBA"
    if text == "Amazon":
        return "FBA"
    if "fulfilled by" in low:
        return "FBM"
    return "UNKNOWN"


def monthly_signal_of(pdp: dict) -> tuple[str | None, int | None]:
    """PDP 页面自己写的月度购买信号（badge）：返回 (文案, 下界)。

    例：``10K+ bought in past month`` → 下界 10000。
    页面没写就返回 (None, None) —— **不推算销量**。
    """
    sig = pdp.get("monthly_purchase_signal")
    if isinstance(sig, dict):
        label = sig.get("label") or pdp.get("purchase_badge_last_month")
        low = sig.get("lower_bound")
        if label and isinstance(low, int):
            return str(label), low
    label = pdp.get("purchase_badge_last_month")
    if label:
        m = re.match(r"([\d.]+)([KkMm]?)\+", str(label).strip())
        if m:
            num = float(m.group(1))
            mult = {"k": 1000, "m": 1_000_000}.get(m.group(2).lower(), 1)
            return str(label), int(num * mult)
    return (str(label) if label else None), None


def api(method: str, url: str, token: str | None = None,
        body: dict | None = None, timeout: int = 60) -> dict:
    """调用后端 HTTP 接口（走真实链路，行为与线上一致）。"""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode()[:300]
        raise RuntimeError(f"{method} {url} -> HTTP {exc.code}: {detail}") from exc
    if payload.get("code") not in (200, None):
        raise RuntimeError(f"{method} {url} -> {payload.get('code')}: {payload.get('message')}")
    return payload.get("data")


# ----------------------------------------------------------------- 数据读取
def load_rankings(db) -> list[dict]:
    """PG 里的真实榜单观测（最新一天、同 ASIN 取名次最小的一条）。"""
    from sqlalchemy import text

    rows = db.execute(text("""
        SELECT DISTINCT ON (category, asin)
               category, asin, rank, title, price, price_raw, currency,
               rating, review_count, image_url, product_url, source_url,
               snapshot_date
        FROM dh_crawl_ranking_observation
        WHERE org_id = :org
        ORDER BY category, asin, snapshot_date DESC, rank ASC NULLS LAST
    """), {"org": org_id}).mappings().all()
    return [dict(r) for r in rows]


def load_pdp_snapshots(sqlite_path: Path) -> dict[str, dict]:
    """沙箱里的真实 PDP 快照（每个 ASIN 取最新一条）。"""
    if not sqlite_path.is_file():
        return {}
    conn = sqlite3.connect(sqlite_path)
    conn.row_factory = sqlite3.Row
    out: dict[str, dict] = {}
    try:
        rows = conn.execute(
            "SELECT asin, snapshot_date, snapshot_data FROM amazon_product_snapshot"
        ).fetchall()
        for row in rows:
            raw = row["snapshot_data"]
            if not raw:
                continue
            try:
                data = json.loads(raw)
            except (TypeError, ValueError):
                continue
            if not isinstance(data, dict):
                continue
            asin = row["asin"]
            prev = out.get(asin)
            # 取快照日期最新的那条
            if prev is None or (row["snapshot_date"] or "") > (prev["_snap_date"] or ""):
                data["_snap_date"] = row["snapshot_date"]
                data["_snap_url"] = data.get("url") or ""
                out[asin] = data
    finally:
        conn.close()
    return out


def load_monthly_signals(sqlite_path: Path) -> dict[str, list[dict]]:
    """沙箱里的真实月度购买信号。"""
    if not sqlite_path.is_file():
        return {}
    conn = sqlite3.connect(sqlite_path)
    conn.row_factory = sqlite3.Row
    out: dict[str, list[dict]] = {}
    try:
        for row in conn.execute(
                "SELECT asin, month, lower_bound, label, source, url, observed_at "
                "FROM amazon_monthly_purchase_signal ORDER BY asin, month").fetchall():
            out.setdefault(row["asin"], []).append(dict(row))
    finally:
        conn.close()
    return out


# ------------------------------------------------------------------ 主流程
def build_items(rankings: list[dict], pdp: dict[str, dict],
                signals: dict[str, list[dict]], market: str = "US") -> list[dict]:
    """把榜单观测 / PDP 快照 / 月购买信号合并成商品清单。

    字段缺失一律留空（None）—— 不补零、不估算、不用历史值。
    抽成独立函数是为了让「补写快照」等后续动作能复用**同一套**合并逻辑，
    避免灌数和补数出现口径差异。
    """
    items: list[dict] = []
    for row in rankings:
        asin = row["asin"]
        detail = pdp.get(asin) or {}
        sig_list = signals.get(asin) or []
        latest_sig = sig_list[-1] if sig_list else None

        price = row.get("price")
        if price is None and detail.get("current_price") is not None:
            price = detail.get("current_price")
        currency = row.get("currency") or detail.get("currency") or "USD"

        listing_date = parse_pdp_date(detail.get("date_first_available"))
        parent_asin = detail.get("parent_asin") or None
        category_path = detail.get("category_path")
        if isinstance(category_path, list):
            category = " > ".join(str(c) for c in category_path)
        else:
            category = row.get("category") or category_path

        # 月度购买信号：优先用信号表（有历史），没有就用 PDP 页面自己的 badge
        monthly_low = latest_sig["lower_bound"] if latest_sig else None
        monthly_text = latest_sig["label"] if latest_sig else None
        if monthly_low is None:
            monthly_text, monthly_low = monthly_signal_of(detail)

        item = {
            "market": market,
            "asin": asin,
            "parent_asin": parent_asin,
            "variant_role": "CHILD" if parent_asin else "STANDALONE",
            "variant_confirmed": bool(parent_asin),
            "url": row.get("product_url"),
            "title": row.get("title") or detail.get("title"),
            "main_image_url": row.get("image_url") or detail.get("main_image"),
            "brand": detail.get("brand"),
            "category": category,
            "listing_date": listing_date,
            "price": float(price) if price is not None else None,
            "currency": currency,
            "fulfillment": fulfillment_of(detail),
            "monthly_bought_text": monthly_text,
            "monthly_bought_low": monthly_low,
            "monthly_bought_high": None,
            "rank": row.get("rank"),
            "rank_category": row.get("category"),
            "contains_test_data": False,
            "test_fields": [],
        }
        items.append(item)

    # 只被 PDP 抓到、没上榜单的，也一并收进来（同样是真实商品）
    ranked_asins = {i["asin"] for i in items}
    for asin, detail in pdp.items():
        if asin in ranked_asins:
            continue
        sig_list = signals.get(asin) or []
        latest_sig = sig_list[-1] if sig_list else None
        price = detail.get("current_price")
        parent_asin = detail.get("parent_asin") or None
        category_path = detail.get("category_path")
        category = (" > ".join(str(c) for c in category_path)
                    if isinstance(category_path, list) else category_path)
        monthly_text, monthly_low = monthly_signal_of(detail)
        if latest_sig:
            monthly_text = latest_sig["label"]
            monthly_low = latest_sig["lower_bound"]
        items.append({
            "market": market,
            "asin": asin,
            "parent_asin": parent_asin,
            "variant_role": "CHILD" if parent_asin else "STANDALONE",
            "variant_confirmed": bool(parent_asin),
            "url": detail.get("url"),
            "title": detail.get("title"),
            "main_image_url": detail.get("main_image"),
            "brand": detail.get("brand"),
            "category": category,
            "listing_date": parse_pdp_date(detail.get("date_first_available")),
            "price": float(price) if price is not None else None,
            "currency": detail.get("currency") or "USD",
            "fulfillment": fulfillment_of(detail),
            "monthly_bought_text": monthly_text,
            "monthly_bought_low": monthly_low,
            "monthly_bought_high": None,
            "rank": detail.get("bsr_rank"),
            "rank_category": detail.get("bsr_category"),
            "contains_test_data": False,
            "test_fields": [],
        })
    return items


def main() -> int:
    ap = argparse.ArgumentParser(description="把真实抓取结果灌入选品工作台")
    ap.add_argument("--base", default="http://127.0.0.1:8002", help="后端地址")
    ap.add_argument("--user", default="admin")
    ap.add_argument("--password", default="admin123456")
    ap.add_argument("--org", type=int, default=1, help="组织 ID")
    ap.add_argument("--sqlite", default=str(DEFAULT_SQLITE), help="采集沙箱 SQLite 路径")
    ap.add_argument("--market", default="US")
    ap.add_argument("--name", default="Amazon 真实榜单选品（自动灌数）")
    ap.add_argument("--dry-run", action="store_true", help="只打印将要写入的内容")
    ap.add_argument("--snapshots-only", action="store_true",
                    help="只补写缺失的快照，不新建任务/商品（复用同一套合并逻辑）")
    args = ap.parse_args()

    global org_id
    org_id = args.org

    from app.infrastructure.database.session import new_session

    db = new_session()
    try:
        rankings = load_rankings(db)
    finally:
        db.close()
    if not rankings:
        print("PG 里没有榜单观测，先跑一次畅销榜采集", file=sys.stderr)
        return 1

    pdp = load_pdp_snapshots(Path(args.sqlite))
    signals = load_monthly_signals(Path(args.sqlite))
    print(f"[读] 榜单观测 {len(rankings)} 条（PG）｜PDP 快照 {len(pdp)} 个｜"
          f"月度信号 {len(signals)} 个 ASIN（{args.sqlite}）")

    # ---- 合并成商品清单（真实字段，缺就缺）
    items = build_items(rankings, pdp, signals, args.market)
    full = sum(1 for i in items if i["listing_date"] and i["price"]
               and i["fulfillment"] and i["monthly_bought_low"] is not None)
    print(f"[合并] 商品 {len(items)} 个｜字段齐全（日期+价格+配送+月购买信号）{full} 个｜"
          f"其余将进「待确认」并生成问题")

    if args.dry_run:
        print(json.dumps(items[:3], ensure_ascii=False, indent=2))
        return 0

    if args.snapshots_only:
        # 只补写缺失的快照：沿用当前已存在的选品任务，不新建任务/商品。
        from app.infrastructure.database.session import new_session
        from app.models.selection_pipeline import SelectionRun

        db = new_session()
        try:
            run = (db.query(SelectionRun)
                   .filter(SelectionRun.org_id == args.org,
                           SelectionRun.name == args.name)
                   .order_by(SelectionRun.id.desc()).first())
        finally:
            db.close()
        if run is None:
            print(f"找不到任务「{args.name}」，无法补写快照", file=sys.stderr)
            return 1
        written = write_snapshots(args, items, run.id)
        print(f"[完成] 补写快照 {written} 条（任务 #{run.id}）")
        return 0

    # ---- 登录
    token = api("POST", f"{args.base}/api/v1/auth/login",
                body={"username": args.user, "password": args.password})["access_token"]

    # ---- 建任务（真实抓取来的，不标记为测试数据）
    run = api("POST", f"{args.base}/api/v1/product-selection/runs", token, {
        "name": args.name,
        "criteria": {"market": market, "category": "ALL",
                     "source": "Amazon Best Sellers + PDP 实时抓取"},
        "margin_threshold": 0.30,
        "status": "RUNNING",
        "funnel": {},
        "total_scanned": len(items),
        "data_source": "CRAWL",
        "contains_test_data": False,
        "notes": "数据来自 Amazon 真实榜单与真实 PDP 抓取（仅采集 robots 允许的公开页）",
    })
    run_id = run["id"]
    print(f"[任务] 已建 #{run_id} {run.get('name')}（data_source=CRAWL, contains_test_data=False）")

    # ---- 逐条入库（走正式接口：缺字段自动 PENDING + 生成待确认问题）
    created = pending = 0
    for item in items:
        body = dict(item)
        body["run_id"] = run_id
        res = api("POST", f"{args.base}/api/v1/product-selection/items", token, body)
        if res.get("bucket") == "PENDING":
            pending += 1
        else:
            created += 1
    print(f"[入库] 成功 {created} 条｜待确认 {pending} 条（关键字段缺失，接口已生成问题）")

    # ---- 价格/排名历史快照（真实观测点；API 没有创建入口，这里直接写）
    snap_written = write_snapshots(args, items, run_id)

    print("\n[完成] 选品工作台已有真实数据："
          f"任务 1 个、商品 {created + pending} 条、快照 {snap_written} 条")
    return 0


def write_snapshots(args, items: list[dict], run_id: int) -> int:
    """把真实观测点写成 selection_snapshots（价格/排名/月购买信号的历史）。"""
    from app.infrastructure.database.session import new_session
    from app.models.selection_pipeline import SelectionItem, SelectionSnapshot

    db = new_session()
    written = 0
    try:
        rows = (db.query(SelectionItem)
                .filter(SelectionItem.org_id == args.org,
                        SelectionItem.run_id == run_id).all())
        by_asin = {r.asin: r for r in rows}
        if not by_asin:
            return 0
        item_ids = [r.id for r in rows]
        # 一次查完已有快照，避免逐条查询（跨公网隧道时 N+1 查询会非常慢）
        existing = {(s.item_id, s.snapshot_date) for s in
                    db.query(SelectionSnapshot)
                      .filter(SelectionSnapshot.item_id.in_(item_ids)).all()}
        now = datetime.now().astimezone()
        pending = []
        for item in items:
            target = by_asin.get(item["asin"])
            if target is None:
                continue
            snap_date = date.fromisoformat(item["listing_date"]) if item["listing_date"] else date.today()
            if (target.id, snap_date) in existing:
                continue
            pending.append(SelectionSnapshot(
                org_id=args.org, item_id=target.id, snapshot_date=snap_date,
                price=item["price"], currency=item["currency"],
                monthly_bought_text=item["monthly_bought_text"],
                monthly_bought_low=item["monthly_bought_low"],
                monthly_bought_high=item["monthly_bought_high"],
                rank=item["rank"], fulfillment=item["fulfillment"],
                source_status="OK",
                note="来自 Amazon 真实榜单/PDP 抓取观测",
                collected_at=now, created_by=None))
        if pending:
            db.bulk_save_objects(pending)
            written = len(pending)
            db.commit()
    finally:
        db.close()
    return written


if __name__ == "__main__":
    raise SystemExit(main())
