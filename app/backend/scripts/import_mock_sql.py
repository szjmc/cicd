#!/usr/bin/env python3
"""把 seed/模拟数据.sql 导入 PostgreSQL。

为什么需要这个脚本（而不是直接 psql -f）：
1. 仓库运行环境不保证装了 psql 客户端，统一用 psycopg2；
2. 整份 SQL 是一个大事务，在内存较小的机器上容易把库打崩。这里按语句逐条提交，
   峰值内存更低，导入中途出错也能定位到具体是哪张表。

用法：
    cd backend
    DB_URL=postgresql://postgres@127.0.0.1:5433/crossborder_demo \
        python3 scripts/import_mock_sql.py
    # 可选：--file 指定其它 SQL 文件，--keep-transaction 保持单事务（大内存机器更快）
"""
from __future__ import annotations

import argparse
import os
import sys
import time

import psycopg2

DEFAULT_SQL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "seed", "模拟数据.sql")


def split_statements(sql: str) -> list[str]:
    """按分号切分 SQL 语句，跳过字符串字面量内的分号。"""
    stmts, buf, i, n = [], [], 0, len(sql)
    in_quote = False
    while i < n:
        ch = sql[i]
        if in_quote:
            buf.append(ch)
            if ch == "'":
                if i + 1 < n and sql[i + 1] == "'":     # '' 转义
                    buf.append("'")
                    i += 2
                    continue
                in_quote = False
            i += 1
            continue
        if ch == "'":
            in_quote = True
            buf.append(ch)
            i += 1
            continue
        if ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                stmts.append(stmt)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        stmts.append(tail)
    return stmts


def is_txn_control(stmt: str) -> bool:
    """判断是否为事务控制语句（容忍前面带 -- 注释行的写法）。"""
    body = "\n".join(ln for ln in stmt.splitlines() if not ln.strip().startswith("--")).strip()
    return body.upper() in ("BEGIN", "COMMIT", "BEGIN TRANSACTION", "END")


def main() -> int:
    ap = argparse.ArgumentParser(description="导入模拟数据 SQL 到 PostgreSQL")
    ap.add_argument("--file", default=DEFAULT_SQL, help="SQL 文件路径")
    ap.add_argument("--db-url", default=os.environ.get("DB_URL",
                    "postgresql://postgres@127.0.0.1:5433/crossborder_demo"))
    ap.add_argument("--keep-transaction", action="store_true",
                    help="保持脚本内的单个大事务（内存充足时更快）")
    args = ap.parse_args()

    sql = open(args.file, encoding="utf-8").read()
    stmts = split_statements(sql)
    if not args.keep_transaction:
        stmts = [s for s in stmts if not is_txn_control(s)]

    print(f"文件：{args.file}")
    print(f"语句数：{len(stmts)}（{'单事务' if args.keep_transaction else '逐条提交'}）")
    conn = psycopg2.connect(args.db_url, connect_timeout=15)
    conn.autocommit = True
    cur = conn.cursor()
    # 故意不关 synchronous_commit：数据量只有几万行，默认的持久化保证更值得
    # （关掉后一旦数据库进程被系统回收，刚提交的事务可能回滚，出现「导入成功但表是空的」）
    t0 = time.time()
    done = 0
    try:
        for stmt in stmts:
            cur.execute(stmt)
            done += 1
            if done % 10 == 0:
                head = stmt[:60].replace("\n", " ")
                print(f"  [{done}/{len(stmts)}] {time.time() - t0:6.1f}s  {head}…")
        cur.execute("ANALYZE")
        # 脚本末尾自带一段逐表行数核对 SELECT，把结果打出来方便确认导入完整性
        if stmts and stmts[-1].lstrip().upper().startswith("SELECT"):
            cur.execute(stmts[-1])
            rows = cur.fetchall()
            cols = [d[0] for d in cur.description]
            if rows:
                print(f"\n逐表行数核对（{len(rows)} 张表）：")
                for r in rows[:8]:
                    print("  " + "  ".join(f"{c}={v}" for c, v in zip(cols, r)))
                print("  …（详见文件末尾 SQL）")
    except Exception as exc:  # noqa: BLE001 —— 需要把失败语句原样打出来
        conn.rollback()
        print(f"\n导入失败（第 {done + 1} 条语句）：{exc}")
        print("语句片段：" + stmts[done][:400])
        return 1
    finally:
        conn.close()

    print(f"\n导入完成：{len(stmts)} 条语句，耗时 {time.time() - t0:.1f}s")
    print("提醒：这份数据全部是 MOCK 演示数据，不能当作生产结论使用。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
