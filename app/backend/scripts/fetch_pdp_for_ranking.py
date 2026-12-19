"""
给**榜单上的真实商品**补抓 PDP（商品详情页）真实字段。

为什么需要
----------
选品工作台的候选商品需要上架日期、配送方式、月购买信号等字段，
这些**只在商品详情页上**，榜单卡片上没有。而采集沙箱里现成的 PDP 快照
只覆盖 16 个 ASIN，和榜单里的 60 个几乎不重叠。

本脚本走**应用自己的**沙箱采集接口（``/datahub/crawl-preview/amazon/run``），
由它负责 robots 校验、限速（2~5s 随机间隔）、风控识别与落库 ——
不自己造请求、不绕过任何限制。

用法::

    python3 -m scripts.fetch_pdp_for_ranking --base http://127.0.0.1:8002 \\
        --user admin --password admin123456 --limit 60
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, __file__.rsplit("/", 1)[0])


def call(url: str, token: str | None = None, body: dict | None = None,
         method: str = "POST", timeout: int = 120) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code}: {exc.read().decode()[:200]}") from exc
    return payload


def main() -> int:
    ap = argparse.ArgumentParser(description="给榜单商品补抓真实 PDP 字段")
    ap.add_argument("--base", default="http://127.0.0.1:8002")
    ap.add_argument("--user", default="admin")
    ap.add_argument("--password", default="admin123456")
    ap.add_argument("--limit", type=int, default=60, help="最多补抓多少个 ASIN")
    ap.add_argument("--only-missing", action="store_true", default=True,
                    help="只抓沙箱里还没有的 ASIN")
    ap.add_argument("--gap", type=float, default=1.5, help="两次请求之间的额外间隔（秒）")
    args = ap.parse_args()

    from app.infrastructure.database.session import new_session

    db = new_session()
    try:
        rows = db.execute(__import__("sqlalchemy").text("""
            SELECT DISTINCT ON (category, asin) asin, category
            FROM dh_crawl_ranking_observation
            WHERE org_id = 1
            ORDER BY category, asin, snapshot_date DESC
        """)).mappings().all()
        ranked = [dict(r) for r in rows]
    finally:
        db.close()

    # 沙箱里已有的 PDP 快照 → 不重复抓
    have: set[str] = set()
    try:
        import sqlite3
        from pathlib import Path

        db_path = Path("/home/user/backend/var/preview/amazon.sqlite3")
        if db_path.is_file():
            conn = sqlite3.connect(db_path)
            have = {r[0] for r in conn.execute("SELECT DISTINCT asin FROM amazon_product_snapshot")}
            conn.close()
    except Exception:
        pass

    todo = [r for r in ranked if r["asin"] not in have][: args.limit]
    print(f"[计划] 榜单 {len(ranked)} 个 ASIN｜沙箱已有 PDP {len(have)}｜待补抓 {len(todo)}")

    if not todo:
        print("没有需要补抓的 ASIN")
        return 0

    token = call(f"{args.base}/api/v1/auth/login", body={
        "username": args.user, "password": args.password})["data"]["access_token"]

    ok = fail = 0
    for i, row in enumerate(todo, 1):
        asin = row["asin"]
        try:
            payload = call(f"{args.base}/api/v1/datahub/crawl-preview/amazon/run", token,
                           {"action": "pdp", "asin": asin})
            data = payload.get("data") or {}
            stored = bool(data.get("stored"))
            ok += 1 if stored else 0
            fail += 0 if stored else 1
            print(f"  [{i}/{len(todo)}] {asin} {row.get('category') or ''} "
                  f"{'✓' if stored else '·未取到'} "
                  f"title={str(data.get('title') or '')[:40]}")
        except Exception as exc:  # noqa: BLE001 —— 单个失败不能中断整批
            fail += 1
            print(f"  [{i}/{len(todo)}] {asin} ✗ {str(exc)[:110]}")
        time.sleep(args.gap)

    print(f"\n[完成] 抓取成功 {ok}｜未取到/失败 {fail}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
