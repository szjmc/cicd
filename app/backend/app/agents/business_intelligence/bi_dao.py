"""
BiDAO —— 带守卫、超时与行数上限的只读数据访问。

跑在独立连接上（绝不用 ORM session），因此：
- PRAGMA query_only / statement_timeout 不会泄漏到业务写入连接
- 驾驶舱卡片查询可以安全地在线程池里并发执行
"""
import time

from sqlalchemy import text

from app.agents.business_intelligence.sql_guard import MAX_ROWS, validate_sql
from app.infrastructure.database.dual import business_engine
from app.infrastructure.database.session import engine

QUERY_TIMEOUT_MS = 5000


class BiDAO:
    def __init__(self, db, org_id: int):
        self.db = db  # 为 API 兼容而保留；查询始终使用新连接
        self.org_id = org_id

    #: 只读 SQL 永远打业务主库：双库模式下是 MySQL，单库模式下是那个 PG
    def _engine(self):
        return business_engine if business_engine is not None else engine

    @staticmethod
    def _set_timeout(conn) -> None:
        """按方言设置只读超时。

        PG 用 ``SET LOCAL statement_timeout``（仅本事务生效）；
        MySQL 用 ``SET SESSION max_execution_time``（毫秒，只影响当前会话）。
        """
        dialect = conn.dialect.name
        try:
            if dialect == "mysql":
                # MySQL 8 才有这个会话变量；MariaDB（如测试环境 11.8）不支持，
                # 超时只作兜底，设不上不该让整张卡片失败（实测 1193 会打断 BI 卡片）。
                conn.exec_driver_sql(f"SET SESSION max_execution_time = {QUERY_TIMEOUT_MS}")
            else:
                conn.exec_driver_sql(f"SET LOCAL statement_timeout = {QUERY_TIMEOUT_MS}")
        except Exception:  # noqa: BLE001 —— 超时设置是尽力而为，设不上就直连查询
            # 注意：不要在这里 rollback，否则会把调用方已开启的只读事务解绑
            pass

    def run_readonly(self, sql: str) -> dict:
        guard = validate_sql(sql, self.org_id)
        if not guard.is_valid:
            return {"success": False, "error": guard.error, "sql": guard.sql, "rows": [],
                    "columns": [], "row_count": 0}
        started = time.time()
        try:
            with self._engine().connect() as conn:
                tran = conn.begin()
                try:
                    self._set_timeout(conn)
                    result = conn.execute(text(guard.sql), {"org_id": self.org_id})
                    columns = list(result.keys())
                    rows = [dict(zip(columns, row)) for row in result.fetchmany(MAX_ROWS)]
                finally:
                    tran.rollback()  # 只读查询，绝不提交
            latency = int((time.time() - started) * 1000)
            return {
                "success": True, "error": None, "sql": guard.sql, "columns": columns,
                "rows": rows, "row_count": len(rows), "latency_ms": latency,
                "truncated": len(rows) >= MAX_ROWS,
            }
        except Exception as exc:
            return {"success": False, "error": str(exc), "sql": guard.sql, "rows": [], "columns": [],
                    "row_count": 0, "latency_ms": int((time.time() - started) * 1000)}
