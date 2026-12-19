#!/usr/bin/env python3
"""B2 模块（商品 / SKU / 供应商 / 仓库 / 供货关系）双库归属验收。

B 阶段割接是按模块推进的，每个模块单独验证「切完之后这个模块的读写是否真的落在 MySQL」。
本脚本只做一件事：**逐条把接口行为和两库真实行对齐**，不做覆盖面测试（那是 ``smoke_test.py`` 的活）。

覆盖点：
    - 商品：列表计数、新建、修改、删除 → 全部落在 MySQL
    - SKU：列表计数、新建 → MySQL；``GET /skus`` 会批量取商品名（同库 JOIN）
    - 供应商：列表计数、新建、唯一编码冲突 409、PATCH 改状态 → MySQL
    - 供货关系：建关系、重复建 409、``GET /suppliers/{id}/skus`` 三表 JOIN 不被拆散
    - 仓库：列表计数 → MySQL
    - **无泄漏断言**：分析库里不存在任何业务表（否则说明有双写/误建）

用法：
    cd backend
    python3 scripts/verify_split_b2.py --base http://127.0.0.1:8000
"""
from __future__ import annotations

import argparse
import sys
import time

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
    ap.add_argument("--timeout", type=float, default=120.0)
    args = ap.parse_args()
    api = args.base.rstrip("/") + "/api/v1"

    biz = create_engine(MYSQL_URL)
    pg = psycopg2.connect(PG_ANALYTICS_URL)
    pg.autocommit = True
    pgc = pg.cursor()
    c = httpx.Client(timeout=args.timeout)
    stamp = int(time.time())

    # ---------------------------------------------------------------- 登录
    r = c.post(f"{api}/auth/login", json={"username": "admin", "password": "admin123456"})
    token = (r.json().get("data") or {}).get("access_token") if r.status_code == 200 else None
    check(r.status_code == 200 and bool(token), "登录（用户来自 MySQL）", r.text[:160])
    if not token:
        return 1
    h = {"Authorization": f"Bearer {token}"}

    # ------------------------------------------------- 并发前提：分析库不该有业务表
    pgc.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")
    pg_tables = {row[0] for row in pgc.fetchall()}
    leaked = pg_tables & {"products", "product_skus", "suppliers", "supplier_skus",
                          "warehouses", "inventory_positions"}
    check(not leaked, f"分析库无业务表泄漏（分析库共 {len(pg_tables)} 张表）", str(sorted(leaked)))

    # ------------------------------------------------------------- 1) 商品
    with biz.connect() as conn:
        my_products = conn.execute(text("SELECT COUNT(*) FROM products WHERE org_id = 1")).scalar()
    r = c.get(f"{api}/products?page=1&page_size=5", headers=h)
    total = ((r.json().get("data") or {}).get("total") if r.status_code == 200 else None)
    check(r.status_code == 200 and total == my_products,
          f"GET /products 命中 MySQL（接口 {total} vs 库 {my_products}）", r.text[:160])

    name = f"B2验收商品-{stamp}"
    r = c.post(f"{api}/products", headers=h, json={"name": name, "category": "验收", "brand": "验收品牌"})
    pid = (r.json().get("data") or {}).get("id") if r.status_code == 200 else None
    with biz.connect() as conn:
        in_mysql = conn.execute(text("SELECT COUNT(*) FROM products WHERE name = :n"), {"n": name}).scalar()
    check(r.status_code == 200 and in_mysql == 1, f"POST /products 落 MySQL（product id={pid}）", r.text[:200])

    name2 = name + "-改"
    r = c.put(f"{api}/products/{pid}", headers=h, json={"name": name2})
    with biz.connect() as conn:
        renamed = conn.execute(text("SELECT name FROM products WHERE id = :i"), {"i": pid}).scalar()
    check(r.status_code == 200 and renamed == name2, "PUT /products 更新落 MySQL", r.text[:200])

    # ------------------------------------------------------------- 2) SKU
    sku_code = f"B2-SKU-{stamp}"
    r = c.post(f"{api}/skus", headers=h,
               json={"product_id": pid, "sku_code": sku_code, "title": "B2 验收 SKU",
                     "cost_price": 12.5, "sale_price": 29.9})
    sku_id = (r.json().get("data") or {}).get("id") if r.status_code == 200 else None
    with biz.connect() as conn:
        sku_row = conn.execute(text(
            "SELECT sale_price, product_id FROM product_skus WHERE sku_code = :c"), {"c": sku_code}).first()
        my_skus = conn.execute(text("SELECT COUNT(*) FROM product_skus WHERE org_id = 1")).scalar()
    check(r.status_code == 200 and sku_row is not None and int(sku_row[1]) == pid,
          f"POST /skus 落 MySQL（sku id={sku_id}）", r.text[:200])

    r = c.get(f"{api}/skus", headers=h)
    listed = r.json().get("data") if r.status_code == 200 else None
    check(r.status_code == 200 and isinstance(listed, list) and len(listed) == my_skus,
          f"GET /skus 命中 MySQL（接口 {len(listed) if isinstance(listed, list) else '—'} vs 库 {my_skus}）",
          r.text[:160])

    # --------------------------------------------------------- 3) 供应商
    with biz.connect() as conn:
        my_suppliers = conn.execute(text("SELECT COUNT(*) FROM suppliers WHERE org_id = 1")).scalar()
    r = c.get(f"{api}/suppliers?page=1&page_size=5", headers=h)
    sup_total = ((r.json().get("data") or {}).get("total") if r.status_code == 200 else None)
    check(r.status_code == 200 and sup_total == my_suppliers,
          f"GET /suppliers 命中 MySQL（接口 {sup_total} vs 库 {my_suppliers}）", r.text[:160])

    sup_code = f"B2-SUP-{stamp}"
    payload = {"supplier_code": sup_code, "name": f"B2验收供应商-{stamp}",
               "lead_time_days": 12, "moq": 100, "case_pack_qty": 12, "monthly_capacity": 5000}
    r = c.post(f"{api}/suppliers", headers=h, json=payload)
    sup_id = (r.json().get("data") or {}).get("id") if r.status_code == 200 else None
    with biz.connect() as conn:
        sup_row = conn.execute(text(
            "SELECT lead_time_days, moq FROM suppliers WHERE supplier_code = :c"), {"c": sup_code}).first()
    check(r.status_code == 200 and sup_row is not None and int(sup_row[0]) == 12,
          f"POST /suppliers 落 MySQL（supplier id={sup_id}）", r.text[:200])

    # 唯一编码由 MySQL 约束兜底：重复创建必须 409，不能悄悄在另一个库建一条
    r = c.post(f"{api}/suppliers", headers=h, json=payload)
    check(r.status_code == 409, "供应商编码唯一性在 MySQL 生效（重复创建 409）", r.text[:200])

    r = c.patch(f"{api}/suppliers/{sup_id}", headers=h, json={"status": "SUSPENDED", "lead_time_days": 20})
    with biz.connect() as conn:
        sup_status = conn.execute(text("SELECT status, lead_time_days FROM suppliers WHERE id = :i"),
                                  {"i": sup_id}).first()
    check(r.status_code == 200 and sup_status is not None and sup_status[0] == "SUSPENDED",
          "PATCH /suppliers 改状态落 MySQL", r.text[:200])

    # ------------------------------------------------------- 4) 供货关系
    r = c.post(f"{api}/suppliers/{sup_id}/skus", headers=h,
               json={"sku_id": sku_id, "unit_cost": 12.5, "moq": 100,
                     "case_pack_qty": 12, "lead_time_days": 20, "is_primary": True})
    with biz.connect() as conn:
        link = conn.execute(text(
            "SELECT COUNT(*) FROM supplier_skus WHERE supplier_id = :s AND sku_id = :k"),
            {"s": sup_id, "k": sku_id}).scalar()
    check(r.status_code == 200 and link == 1, "POST /suppliers/{id}/skus 落 MySQL", r.text[:200])

    r = c.post(f"{api}/suppliers/{sup_id}/skus", headers=h, json={"sku_id": sku_id})
    check(r.status_code == 409, "重复供货关系被 MySQL 侧查重拦截（409）", r.text[:200])

    # 三表 JOIN（supplier_skus × product_skus）必须在同一个库内完成
    r = c.get(f"{api}/suppliers/{sup_id}/skus", headers=h)
    rows = r.json().get("data") if r.status_code == 200 else None
    ok_join = (r.status_code == 200 and isinstance(rows, list) and len(rows) == 1
               and rows[0].get("sku_code") == sku_code)
    check(ok_join, "GET /suppliers/{id}/skus 三表 JOIN 未被拆库（MySQL 内完成）", r.text[:200])

    # ------------------------------------------------------------- 5) 仓库
    with biz.connect() as conn:
        my_wh = conn.execute(text("SELECT COUNT(*) FROM warehouses WHERE org_id = 1")).scalar()
    r = c.get(f"{api}/warehouses", headers=h)
    wh = r.json().get("data") if r.status_code == 200 else None
    wh_len = len(wh) if isinstance(wh, list) else ((wh or {}).get("total") if isinstance(wh, dict) else None)
    check(r.status_code == 200 and wh_len == my_wh,
          f"GET /warehouses 命中 MySQL（接口 {wh_len} vs 库 {my_wh}）", r.text[:160])

    # --------------------------------------------------- 6) 收尾：删掉造的数据
    # 注意：SQLAlchemy 2.0 的 Connection 上下文管理器退出时是 close（回滚未提交事务），
    # 写操作必须显式 begin()/commit()，否则清理会「看起来执行了但没生效」
    with biz.begin() as conn:
        conn.execute(text("DELETE FROM supplier_skus WHERE supplier_id = :s"), {"s": sup_id})
        conn.execute(text("DELETE FROM product_skus WHERE sku_code = :c"), {"c": sku_code})
        conn.execute(text("DELETE FROM suppliers WHERE supplier_code = :c"), {"c": sup_code})
        left = conn.execute(text("SELECT COUNT(*) FROM products WHERE id = :i"), {"i": pid}).scalar()
    r = c.delete(f"{api}/products/{pid}", headers=h)
    with biz.connect() as conn:
        # 商品是软删除：DELETE 只会把 is_active 置 0，行仍在 MySQL
        active = conn.execute(text("SELECT is_active FROM products WHERE id = :i"), {"i": pid}).scalar()
    check(r.status_code == 200 and active in (0, False),
          "DELETE /products 软删除落 MySQL（is_active=0）", f"before={left} active={active}")
    with biz.begin() as conn:
        conn.execute(text("DELETE FROM products WHERE id = :i"), {"i": pid})

    ok_count = sum(1 for ok, _, _ in results if ok)
    print(f"\n{ok_count}/{len(results)} checks passed")
    return 0 if ok_count == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
