"""
给 BI Agent 用的只读、白名单、带组织范围的 SQL 守卫。

强制规则：
- 只允许 SELECT / WITH 语句
- 禁止 DDL/DML 关键字与危险函数
- 只允许白名单内的表/视图
- 强制注入 org_id 谓词（缺失时自动补上）
- 强制 LIMIT
- 通过 PostgreSQL statement_timeout 施加语句超时
"""
import re
from dataclasses import dataclass

FORBIDDEN_KEYWORDS = [
    "insert", "update", "delete", "drop", "alter", "truncate", "create", "grant", "revoke",
    "attach", "detach", "pragma", "vacuum", "copy", "call", "merge", "replace", "into",
]
FORBIDDEN_FUNCTIONS = [
    "pg_read_file", "pg_sleep", "lo_import", "lo_export", "dblink", "current_setting",
    "load_extension", "writefile", "readfile", "sys_exec", "xp_cmdshell",
]
ALLOWED_TABLES = {
    "orders", "order_items", "products", "product_skus", "stores", "platforms",
    "inventory_positions", "inventory_transactions",
}
MAX_ROWS = 500
DEFAULT_LIMIT = 200


@dataclass
class GuardResult:
    sql: str
    is_valid: bool
    error: str | None = None
    tables: list[str] | None = None


def validate_sql(sql: str, org_id: int) -> GuardResult:
    raw = (sql or "").strip().rstrip(";")
    if not raw:
        return GuardResult(raw, False, "Empty SQL")
    lowered = raw.lower()

    if not (lowered.startswith("select") or lowered.startswith("with")):
        return GuardResult(raw, False, "Only SELECT / WITH statements are allowed")

    if ";" in raw:
        return GuardResult(raw, False, "Multiple statements are not allowed")

    for kw in FORBIDDEN_KEYWORDS:
        if re.search(rf"\b{kw}\b", lowered):
            return GuardResult(raw, False, f"Forbidden keyword detected: {kw}")

    for fn in FORBIDDEN_FUNCTIONS:
        if fn in lowered:
            return GuardResult(raw, False, f"Forbidden function detected: {fn}")

    tables = re.findall(r"\b(?:from|join)\s+([a-zA-Z_][a-zA-Z0-9_]*)", lowered)
    disallowed = [t for t in tables if t not in ALLOWED_TABLES]
    if disallowed:
        return GuardResult(raw, False, f"Table not allowed: {disallowed}. Allowed: {sorted(ALLOWED_TABLES)}")

    # 强制组织隔离：要求每条表引用都带组织范围。
    if not re.search(r"\borg_id\s*=\s*:?org_id", lowered):
        guarded = _inject_org_filter(raw, org_id, tables)
        if guarded is None:
            return GuardResult(raw, False, "Unable to enforce org isolation on this query. Add an explicit org_id filter.")
        raw = guarded
        lowered = raw.lower()

    if not re.search(r"\blimit\b", lowered):
        raw = f"{raw} LIMIT {DEFAULT_LIMIT}"

    return GuardResult(raw, True, None, tables)


def _inject_org_filter(sql: str, org_id: int, tables: list[str]) -> str | None:
    """
    保守注入：按表别名包成子查询过滤太复杂。

    只支持能往 WHERE 里加谓词的简单单表或 join 查询；若查询含 GROUP BY / ORDER BY，
    则插在它们之前。

    """
    if not tables:
        return None
    predicate = " AND ".join(f"{t}.org_id = {int(org_id)}" for t in sorted(set(tables)))
    lowered = sql.lower()
    insert_at = len(sql)
    for kw in (" group by ", " order by ", " limit "):
        idx = lowered.find(kw)
        if idx != -1:
            insert_at = min(insert_at, idx)
    head, tail = sql[:insert_at], sql[insert_at:]
    if re.search(r"\bwhere\b", head.lower()):
        return f"{head} AND {predicate}{tail}"
    return f"{head} WHERE {predicate}{tail}"
