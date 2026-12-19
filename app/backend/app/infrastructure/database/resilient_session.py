"""对瞬时数据库故障自愈的 Session。

背景：生产数据库通过**公网隧道**（cpolar）暴露。实测隧道会**随机掐断**连接 ——
不是固定的空闲超时，而是任意时刻都可能在一条查询执行到一半时断开：

    sqlalchemy.exc.OperationalError: (psycopg2.OperationalError)
    server closed the connection unexpectedly

``pool_pre_ping`` 只能在**借出连接时**检查，救不了「查询执行途中断连」。
在 HTTP 层重试也不够：POST 写操作不能无条件重试。

这里在**数据库访问层**做重试，语义最准确：
- 只对**只读语句**（SELECT）自动重试 —— 重试读不会产生副作用，绝对安全；
- 写操作（INSERT/UPDATE/DELETE）**不自动重试** —— 避免重复写入；
- 重试前先 ``rollback()``，把失效连接从池里剔除。

配合 ``pool_pre_ping=True``，绝大多数「随机 500」会被彻底消除。
"""
import logging

from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError
from sqlalchemy.orm import Session

logger = logging.getLogger("crossborder")

#: 判定为「瞬时连接故障」的异常类型
_TRANSIENT_TYPES = (OperationalError, InterfaceError)

#: 错误文本特征：连接层面的问题（而不是业务层面的问题）
_TRANSIENT_TEXT = (
    "server closed the connection unexpectedly",
    "terminating connection",
    "connection not open",
    "connection already closed",
    "could not connect",
    "connection refused",
    "ssl connection has been closed unexpectedly",
    "server closed the connection",
    "the database system is",
    "consuming input failed",
    "eof detected",
    "connection was closed in the middle",
    "no connection to the server",
)


def is_transient_db_error(exc: BaseException) -> bool:
    """是不是「连接被掐断」这类可以安全重试的瞬时故障。"""
    if isinstance(exc, DBAPIError):
        text = str(exc).lower()
        if any(t in text for t in _TRANSIENT_TEXT):
            return True
        if isinstance(exc, InterfaceError):
            return True
    return False


class ResilientSession(Session):
    """只读语句遇到瞬时断连时自动重试。

    只读判定用 SQLAlchemy 的语句类型：``SELECT`` / ``EXPLAIN`` / ``SHOW`` 等
    不改变数据的语句可以安全重试；其余一律不重试。
    """

    #: 单条语句最多重试次数
    max_retries = 2
    #: 写操作是否也重试（默认否 —— 重复写可能产生重复数据）
    retry_writes = False

    def execute(self, statement, params=None, **kwargs):
        """执行语句；只读语句遇瞬时断连自动重试。"""
        read_only = self._is_read_only(statement)
        attempt = 0
        while True:
            try:
                return super().execute(statement, params, **kwargs)
            except Exception as exc:  # noqa: BLE001 —— 由下面判定是否可重试
                attempt += 1
                can_retry = read_only or (self.retry_writes and not read_only)
                if (attempt > self.max_retries
                        or not can_retry
                        or not is_transient_db_error(exc)):
                    raise
                logger.warning(
                    "数据库瞬时断连，第 %s 次重试只读语句：%s",
                    attempt, str(exc)[:140],
                )
                # 事务已失效，必须先回滚；SQLAlchemy 会把断掉的连接丢弃，
                # 下一次从池里借到的是新连接。
                self._invalidate_after_failure()

    def _invalidate_after_failure(self) -> None:
        """回滚并让连接池丢掉这条坏连接。"""
        try:
            self.rollback()
        except Exception:  # noqa: BLE001 —— 回滚失败也要继续重试
            pass

    def close(self) -> None:
        """关闭会话；连接已死时不让异常冒泡。

        关闭会话时 SQLAlchemy 会把连接还回池并执行 ``rollback``。
        如果连接在此时已被隧道掐断，``rollback`` 本身会抛
        ``OperationalError`` —— 那会让**整个请求**变成 500，
        即使查询本身早就成功返回了。这个异常必须在这里吞掉：
        连接已经死了，还回池中也没有意义，池会自动丢弃它。
        """
        try:
            super().close()
        except Exception as exc:  # noqa: BLE001 —— 关闭失败不影响请求结果
            if not is_transient_db_error(exc):
                raise
            logger.warning("关闭会话时连接已失效（忽略）：%s", str(exc)[:120])

    @staticmethod
    def _is_read_only(statement) -> bool:
        """判断语句是否只读。"""
        try:
            from sqlalchemy.sql import Select
            from sqlalchemy.sql.expression import Executable

            if isinstance(statement, Select):
                return True
            if isinstance(statement, Executable):
                # text() / exec_driver_sql() 之类：从 SQL 文本粗判
                raw = str(getattr(statement, "text", "") or "")
                head = raw.strip().lower()
                return head.startswith(("select", "explain", "show", "with"))
            return False
        except Exception:  # noqa: BLE001 —— 判定不了就当作不可重试
            return False
