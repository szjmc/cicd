"""采集执行器：抓页面 → 解析成标准字段 → 写 JSONL / 回传数据中心。

用法（在 backend 目录、激活 .venv 后）：

    # 1) 只抓不落库，看看能拿到什么（推荐先跑这个）
    python -m scripts.crawlers.runner --target books --pages 1 --limit 10 --dry-run

    # 2) 抓完直接回传到「爬虫采集」任务（会自动标准化 → 统一资产 → 价格历史）
    python -m scripts.crawlers.runner --target books --pages 2 --limit 20 \
        --post http://127.0.0.1:8002 --task-id 1 --username admin --password admin123456

    # 3) Amazon：解析浏览器里另存的商品页（不联网，不触发反爬）
    python -m scripts.crawlers.runner --target amazon --html-dir ./saved_html --dry-run

    # 4) Amazon 实时抓（robots 允许的 /dp/ 路径；被站点拦截会如实记 BLOCKED，不绕过）
    python -m scripts.crawlers.runner --target amazon --asins B08N5WRWNW --min-interval 5

输出 JSONL 每行一页：
    {"url":..., "http_status":200, "value_state":"OBSERVED",
     "parsed":{...}, "raw":{"html_sha256":...}, "quality_flags":{...}, "note":"..."}
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from .compliance import CompliantClient, sha256
from .targets import get as get_target

OUT_DIR = Path(os.environ.get("CRAWL_OUT_DIR", "var/crawl"))


def _page_payload(url: str, res, parsed: dict, note: str = "") -> dict:
    """统一回传结构：抓取状态与解析结果分开，失败页面也回传（只留痕不生成商品）。"""
    flags = {"missing_fields": parsed.get("missing", [])}
    if parsed.get("value_state_price"):
        flags["price_state"] = parsed["value_state_price"]
    return {
        "url": url,
        "http_status": res.http_status if res else None,
        "source_time": None,
        "value_state": res.value_state if res else "FETCH_FAILED",
        "parsed": parsed,
        "raw": {"html_sha256": sha256(res.html) if res and res.html else None,
                "fetched_at": res.fetched_at if res else None,
                "adapter": "crawlers.runner"},
        "quality_flags": flags,
        "note": note or (res.note if res else ""),
    }


def crawl_books(t, client: CompliantClient, pages: int, limit: int | None) -> list[dict]:
    out: list[dict] = []
    for list_url in t.list_urls[:pages]:
        res = client.get(list_url)
        if not res.ok:
            out.append(_page_payload(list_url, res, {}, note=f"列表页抓取失败：{res.note}"))
            print(f"  ✗ 列表页 {list_url} → {res.status} {res.note}", file=sys.stderr)
            continue
        rows = t.parse_list(res.html, list_url)
        print(f"  ✓ 列表页 {list_url} → {len(rows)} 条")
        for row in rows[: (limit or len(rows))]:
            det_url = row["url"]
            det = client.get(det_url)
            if det.ok:
                parsed = t.parse_detail(det.html, det_url)
            else:
                parsed = {}
            merged = {
                "title": parsed.get("title") or row.get("title"),
                "price": parsed.get("price") if parsed.get("price") is not None else row.get("price"),
                "currency": parsed.get("currency") or row.get("currency") or t.currency,
                "category": parsed.get("category"),
                "spec": parsed.get("spec"),
                "gtin": parsed.get("gtin") or None,
                "external_id": None,
                "rating": parsed.get("rating") or row.get("rating"),
                "availability": parsed.get("availability") or row.get("availability"),
                "seller": "books.toscrape.com",
                "upc_raw": parsed.get("upc_raw"),
                "url": det_url,
            }
            merged["missing"] = [k for k, v in merged.items() if v in (None, "", [])]
            out.append(_page_payload(det_url, det if det.ok else res, merged,
                                     note="" if det.ok else f"详情页失败：{det.note}"))
    return out


def crawl_amazon(t, client: CompliantClient, asins: list[str], html_dir: Path | None,
                 limit: int | None) -> list[dict]:
    out: list[dict] = []
    if html_dir:
        files = sorted(p for p in html_dir.glob("*.htm*"))
        print(f"  离线解析目录 {html_dir}：{len(files)} 个 HTML 文件")
        for f in files[:limit or len(files)]:
            html = f.read_text(encoding="utf-8", errors="ignore")
            url = t.base + "/dp/" + (f.stem.upper() if len(f.stem) == 10 else f.stem)
            parsed = t.parse_detail(html, url)
            parsed["missing"] = [k for k, v in parsed.items() if v in (None, "", [])]
            out.append({"url": url, "http_status": None, "source_time": None,
                        "value_state": "OBSERVED", "parsed": parsed,
                        "raw": {"html_sha256": sha256(html), "file": f.name,
                                "adapter": "crawlers.runner:html-dir"},
                        "quality_flags": {"missing_fields": parsed["missing"]},
                        "note": "离线解析（不联网）"})
        return out

    urls = [t.base + f"/dp/{a.strip()}" for a in asins] if asins else t.detail_urls
    for url in urls[:limit or len(urls)]:
        res = client.get(url)
        if not res.ok:
            print(f"  ✗ {url} → {res.status}：{res.note}", file=sys.stderr)
            out.append(_page_payload(url, res, {},
                                     note=f"{res.status}：{res.note}｜替代方案：{t.recommended}"))
            continue
        parsed = t.parse_detail(res.html, url)
        parsed["missing"] = [k for k, v in parsed.items() if v in (None, "", [])]
        print(f"  ✓ {url} → {parsed.get('title') or '(无标题)'} / {parsed.get('price')} "
              f"{parsed.get('currency') or ''}")
        out.append(_page_payload(url, res, parsed))
    return out


def post_to_api(base: str, task_id: int, adapter: str, pages: list[dict],
                username: str, password: str) -> dict:
    import requests
    tok = requests.post(f"{base.rstrip('/')}/api/v1/auth/login",
                        json={"username": username, "password": password}, timeout=30)
    tok.raise_for_status()
    token = tok.json()["data"]["access_token"]
    resp = requests.post(f"{base.rstrip('/')}/api/v1/datahub/crawl-tasks/{task_id}/ingest",
                         json={"adapter": adapter, "pages": pages},
                         headers={"Authorization": f"Bearer {token}"}, timeout=120)
    if resp.status_code >= 400:
        raise SystemExit(f"回传失败 HTTP {resp.status_code}：{resp.text[:400]}")
    return resp.json()["data"]


def main() -> int:
    ap = argparse.ArgumentParser(description="合规公开数据采集器（不绕过任何反爬）")
    ap.add_argument("--target", required=True, help="books / amazon")
    ap.add_argument("--pages", type=int, default=1, help="列表页页数（books 用）")
    ap.add_argument("--limit", type=int, default=10, help="最多处理多少条/页")
    ap.add_argument("--asins", nargs="*", default=[], help="Amazon ASIN 列表（可选）")
    ap.add_argument("--html-dir", type=Path, default=None, help="离线解析：已保存的商品页目录")
    ap.add_argument("--min-interval", type=float, default=2.0, help="同域最小间隔秒数")
    ap.add_argument("--timeout", type=int, default=25)
    ap.add_argument("--dry-run", action="store_true", help="只抓取解析并写 JSONL，不回传")
    ap.add_argument("--post", default=None, help="API 根地址，如 http://127.0.0.1:8002")
    ap.add_argument("--task-id", type=int, default=None, help="回传目标采集任务 id")
    ap.add_argument("--username", default=os.environ.get("CRAWL_USER", "admin"))
    ap.add_argument("--password", default=os.environ.get("CRAWL_PASSWORD", "admin123456"))
    ap.add_argument("--out", type=Path, default=None, help="JSONL 输出路径")
    args = ap.parse_args()

    if not args.dry_run and (not args.post or not args.task_id):
        ap.error("非 --dry-run 时必须同时给 --post 与 --task-id")

    t = get_target(args.target)
    print(f"目标：{t.label}\n合规：{t.compliance}\n建议：{t.recommended}\n"
          f"限速：同域 ≥{args.min_interval}s，不并发、不重试换身份\n")
    client = CompliantClient(min_interval=args.min_interval, timeout=args.timeout)

    started = time.time()
    if args.target == "books":
        pages = crawl_books(t, client, args.pages, args.limit)
    else:
        pages = crawl_amazon(t, client, args.asins, args.html_dir, args.limit)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = args.out or OUT_DIR / f"{args.target}-{int(started)}.jsonl"
    with out_path.open("w", encoding="utf-8") as fh:
        for p in pages:
            fh.write(json.dumps(p, ensure_ascii=False) + "\n")

    ok = [p for p in pages if p["value_state"] == "OBSERVED"]
    blocked = [p for p in pages if p["value_state"] == "BLOCKED"]
    failed = [p for p in pages if p["value_state"] == "FETCH_FAILED"]
    print(f"\n抓取完成：{len(pages)} 页（观测成功 {len(ok)} / 被拦 {len(blocked)} / "
          f"失败 {len(failed)}），耗时 {time.time() - started:.1f}s")
    print(f"JSONL：{out_path}")
    if blocked or failed:
        print("未成功的页面已按 value_state 标注，不会生成商品，也不会被当成 0 价。")

    if not args.dry_run:
        summary = post_to_api(args.post, args.task_id, args.target, pages,
                              args.username, args.password)
        print(f"已回传任务 #{args.task_id}：{json.dumps(summary, ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
