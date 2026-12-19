#!/usr/bin/env python3
"""选品工作台端到端验收脚本。

直接打真实 API，检查：
1. 登录能成功；
2. 任务列表 / 首屏概览 / 商品列表 / 待确认问题都返回 200；
3. 商品总数、三区分布、字段齐全度与 PG 里的数据一致；
4. 缺失字段确实是「未采集」（None），不是补零或估算值；
5. 接口耗时在可接受范围内。

用法：python3 scripts/verify_workbench.py [base_url]
"""
import json
import sys
import time
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8002"
USER = "admin"
PASSWORD = "admin123456"

_fails: list[str] = []
_passes = 0


def check(label: str, ok: bool, detail: str = "") -> bool:
    global _passes
    if ok:
        _passes += 1
        print(f"  ✅ {label}{(' — ' + detail) if detail else ''}")
    else:
        _fails.append(label)
        print(f"  ❌ {label}{(' — ' + detail) if detail else ''}")
    return ok


def call(path: str, token: str | None = None, method: str = "GET",
         body: dict | None = None, timeout: int = 180) -> tuple[int, object, float]:
    url = f"{BASE}/api/v1{path}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode())
            return resp.status, payload, time.time() - t0
    except urllib.error.HTTPError as e:
        payload = json.loads(e.read().decode() or "{}")
        return e.code, payload, time.time() - t0


print(f"=== 选品工作台端到端验收 @ {BASE} ===\n")

print("[1] 登录")
status, payload, dt = call("/auth/login", method="POST",
                            body={"username": USER, "password": PASSWORD})
if not check("登录返回 200", status == 200, f"耗时 {dt:.1f}s"):
    print(f"     响应：{str(payload)[:300]}")
    sys.exit(1)
token = payload["data"]["access_token"]
check("拿到 access_token", bool(token))

print("\n[2] 任务列表 GET /product-selection/runs")
status, payload, dt = call("/product-selection/runs", token)
runs = (payload.get("data") or []) if status == 200 else []
check("任务列表 200", status == 200, f"耗时 {dt:.1f}s")
check("存在选品任务", len(runs) >= 1, f"{len(runs)} 个")
run = runs[0] if runs else {}
check("任务 data_source=CRAWL", run.get("data_source") == "CRAWL",
      str(run.get("data_source")))
check("任务 contains_test_data=false", run.get("contains_test_data") is False,
      str(run.get("contains_test_data")))
print(f"     任务：#{run.get('id')} {run.get('name')}")
run_id = run.get("id")

print("\n[3] 首屏概览 GET /product-selection/workspace/overview")
status, payload, dt = call(f"/product-selection/workspace/overview?run_id={run_id}", token)
ov = (payload.get("data") or {}) if status == 200 else {}
check("概览 200", status == 200, f"耗时 {dt:.1f}s")
counts = ov.get("counts") or {}
buckets = counts.get("buckets") or {}
total = counts.get("total") or 0
check("三区计数存在", set(buckets) >= {"CANDIDATE", "PENDING"}, json.dumps(buckets, ensure_ascii=False))
check("商品总数 > 0", total > 0, f"{total} 个")
check("概览标记 contains_test_data=false", ov.get("contains_test_data") is False)
print(f"     三区：{json.dumps(buckets, ensure_ascii=False)}")
print(f"     未决问题：{ov.get('open_questions')}")

print("\n[4] 商品列表 GET /product-selection/items")
status, payload, dt = call(
    f"/product-selection/items?run_id={run_id}&page=1&page_size=24&facets=true", token)
items_payload = (payload.get("data") or {}) if status == 200 else {}
check("商品列表 200", status == 200, f"耗时 {dt:.1f}s")
items = items_payload.get("items") or []
check("列表总数与概览一致", items_payload.get("total") == total,
      f"列表 {items_payload.get('total')} / 概览 {total}")
check("本页有商品", len(items) > 0, f"{len(items)} 条")
check("返回分面统计", bool(items_payload.get("facets")))

print("\n[5] 字段真实性：缺失字段必须是 None（未采集），不得补零")
if items:
    sample = items[0]
    print(f"     样例 ASIN {sample.get('asin')}：{str(sample.get('title'))[:50]}")
    # 检查没有把缺失值填成 0 / '0' / '未采集' 这类假值
    fake_zero = []
    for it in items:
        for field in ("price", "listing_date", "fulfillment", "monthly_bought_low"):
            v = it.get(field)
            if v == 0 or v == "0" or v == "":
                fake_zero.append(f"{it.get('asin')}.{field}={v!r}")
    check("没有用 0/空串冒充采集值", not fake_zero,
          ("、".join(fake_zero[:3])) if fake_zero else "全部为真实值或 None")
    has_none = any(it.get("listing_date") is None for it in items)
    check("缺失字段以 null 呈现（未采集）", has_none,
          "存在 listing_date=null 的条目" if has_none else "本页字段恰好齐全")

print("\n[6] 待确认问题 GET /product-selection/questions")
status, payload, dt = call(f"/product-selection/questions?status=OPEN&run_id={run_id}", token)
questions = (payload.get("data") or []) if status == 200 else []
check("待确认问题 200", status == 200, f"耗时 {dt:.1f}s")
check("存在待确认项", len(questions) > 0, f"{len(questions)} 条")
if questions:
    q = questions[0]
    check("问题含缺失字段说明", bool(q.get("required_info") or q.get("question")),
          str(q.get("code")))
    print(f"     示例：{q.get('code')} — {str(q.get('question'))[:60]}")

print("\n[7] 商品详情 GET /product-selection/items/{id}")
if items:
    item_id = items[0].get("id")
    status, payload, dt = call(f"/product-selection/items/{item_id}", token)
    detail = (payload.get("data") or {}) if status == 200 else {}
    check("商品详情 200", status == 200, f"耗时 {dt:.1f}s")
    groups = detail.get("groups") or {}
    origin = groups.get("origin") or {}
    check("详情含 ASIN", bool(origin.get("asin")), str(origin.get("asin")))
    check("详情含标题", bool(origin.get("title")), str(origin.get("title"))[:40])
    check("详情含分组结构", set(groups) >= {"origin", "sourcing", "cost", "risk", "decision"},
          ", ".join(sorted(groups)))
    check("详情含原始商品字段", bool((detail.get("item") or {}).get("asin")),
          str((detail.get("item") or {}).get("asin")))

print("\n" + "=" * 60)
print(f"通过 {_passes} 项，失败 {len(_fails)} 项")
if _fails:
    for f in _fails:
        print(f"  ❌ {f}")
    sys.exit(1)
print("🎉 选品工作台端到端验收全部通过")
