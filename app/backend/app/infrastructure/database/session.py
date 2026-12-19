"""数据库引擎与会话管理。

默认为**单库模式**（全部表在一个 PostgreSQL）。配置了 ``BUSINESS_DATABASE_URL``（MySQL）与
``ANALYTICS_DATABASE_URL``（PostgreSQL）后进入**双库模式**：``get_db()`` 返回按表归属路由的
``RoutingSession``，业务代码不需要改动（详见 ``routing.py`` 与
docs/数据存储划分与数据同步.md）。
"""
import logging
import time

from sqlalchemy import create_engine
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError
from sqlalchemy.orm import declarative_base, sessionmaker

from app.core.config import get_settings
from app.infrastructure.database.json_codec import json_serializer
from app.infrastructure.database.resilient_session import ResilientSession

settings = get_settings()
logger = logging.getLogger("crossborder")

# 业务库只使用 PostgreSQL：连接池 + 断连自愈（pool_pre_ping）。
# JSON 列的序列化统一用 default=str：NUMERIC 列取回的是 Decimal，
# 直接交给驱动会抛 "Object of type Decimal is not JSON serializable"。
engine = create_engine(
    settings.DATABASE_URL,
    # pool_pre_ping 在**每次借出连接时**多发一条 SELECT 1。公网隧道上
    # 单次往返约 1 秒，这条探测会让每个请求白等 1~3 秒。
    # 这里关掉它 —— 断连由下面两道保险覆盖：
    #   1) keepalive 后台线程持续 ping 住常驻连接，不让它们空闲超时；
    #   2) ResilientSession 在查询执行途中被掐断时自动重试只读语句。
    pool_pre_ping=False,
    json_serializer=json_serializer,
    pool_size=int(getattr(settings, "DB_POOL_SIZE", 8)),
    max_overflow=int(getattr(settings, "DB_MAX_OVERFLOW", 8)),
    # 隧道上的连接会被中间设备**随机掐断**（实测空闲约 40s 必断，且可能在
    # 查询执行途中断开）。
    # pool_recycle 要**大于**隧道的空闲超时，否则连接会被频繁重建，
    # 而每次重建都要 5 秒以上的握手 —— 那比重试还慢。
    pool_recycle=int(getattr(settings, "DB_POOL_RECYCLE", 3600)),
    # sslmode=disable：服务端 ssl=off（已实测），psycopg2 默认的 prefer
    # 会先试 SSL、失败后再回退到明文 —— 每次建连多走一个来回。
    # keepalive*：TCP 层及时发现对端消失。
    connect_args={"sslmode": "disable",
                  "keepalives": 1, "keepalives_idle": 30,
                  "keepalives_interval": 10, "keepalives_count": 3},
    echo=False,
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine,
                            class_=ResilientSession)
Base = declarative_base()


#: 会话工厂：单库模式 = SessionLocal；双库模式 = RoutingSession（按表归属分流）
_db_factory = None


def _get_factory():
    global _db_factory
    if _db_factory is None:
        from app.infrastructure.database.routing import make_session_factory

        _db_factory = make_session_factory()
    return _db_factory


def new_session():
    """给后台线程 / 脚本使用的会话（双库模式下返回按表归属路由的会话）。

    后台任务（如预测任务执行器、Outbox worker）不能复用请求级会话，
    但又必须遵守双库路由，所以统一走这里，避免直接 ``SessionLocal()`` 落回单库。
    """
    return _get_factory()()


def get_db():
    """FastAPI 依赖：单库/双库自适应。

    双库模式下本函数返回 ``RoutingSession``，ORM 查询按表归属自动去 MySQL 或 PostgreSQL；
    原生 SQL（``text()``）默认落业务主库（MySQL）。
    """
    db = _get_factory()()
    try:
        yield db
    finally:
        db.close()


def init_db():
    """建表/自检。

    - 单库模式：``create_all`` 建全部表（开发 / 测试用，生产走 Alembic）；
    - 双库模式：不再 ``create_all``（业务库表由 ``sql/mysql/01_business_schema.sql`` 建、
      分析库表由 Alembic 建），这里只做两侧连通性检查，避免误建出「归属错误」的表。

    数据库在公网隧道上时，建表过程中的长查询会被中间设备掐断连接，
    导致「服务起不来」。这里对**瞬时连接错误**做有限次重试：
    表结构本身是幂等的（``create_all`` 只补缺失的表），重试是安全的。
    """
    from app.models import __all__  # noqa: F401 —— 导入但未使用（此处为注册副作用）

    from app.infrastructure.database.routing import split_enabled

    if split_enabled():

        from app.infrastructure.database.dual import ping

        for target in ("business", "analytics"):
            result = ping(target)
            if not result["ok"]:
                raise RuntimeError(f"双库模式启动失败：{target} 库不可用：{result}")
        return

    # 远端已迁移的生产库只做一次轻量表存在性查询，避免 create_all 对 156 张表
    # 逐表反射（远程隧道上会让启动卡数分钟）。仅在确认存在缺表时才补齐。
    if not _tables_present():
        _create_all_with_retry()
    _warm_pool()
    start_keepalive()


def _tables_present() -> bool:
    """一次查询判断核心表是否已存在。

    为什么需要这一步：``create_all`` 会对**每张表**做一次反射查询
    （``has_table``），156 张表就是 156 次数据库往返。数据库在公网隧道上时
    每次往返约 1 秒 —— 整个建表检查要两分多钟，隧道必然在中途掐断连接，
    结果是**服务起不来**。

    而线上库（已跑过 Alembic）的表本来就在，不需要每次启动都全量反射一遍。
    所以先用一个聚合查询确认表都在，在的话直接跳过反射。
    """
    from sqlalchemy import text

    expected = set(Base.metadata.tables)
    if not expected:
        return True
    try:
        with engine.connect() as conn:
            rows = conn.execute(text(
                "SELECT relname FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relkind IN ('r','p')"
            )).fetchall()
        present = {r[0] for r in rows}
        missing = expected - present
        if missing:
            logger.warning(
                "远端库缺少 %s 张表，将执行 create_all 补齐", len(missing))
            return False
        return True
    except Exception as exc:  # noqa: BLE001 —— 检查失败就按「需要建表」处理
        logger.warning("检查表是否存在时出错（将尝试 create_all）：%s", str(exc)[:120])
        return False


def _create_all_with_retry(attempts: int = 3) -> None:
    """建表时遇到瞬时断连就重试。

    隧道会在长事务中途掐断连接，表现为 ``OperationalError`` /
    ``InterfaceError``（"server closed the connection unexpectedly"）。
    ``create_all`` 本身幂等，重试不会产生副作用。
    """
    last: Exception | None = None
    for i in range(attempts):
        try:
            Base.metadata.create_all(bind=engine)
            return
        except (OperationalError, InterfaceError, DBAPIError) as exc:
            last = exc
            if i < attempts - 1:
                # 换一条新连接再试：被掐断的连接不能复用
                engine.dispose()
                time.sleep(2 * (i + 1))
    raise last if last else RuntimeError("create_all 失败")


def _warm_pool(n: int = 3) -> None:
    """启动时预热连接池。

    数据库在**公网隧道**上时，新建一个连接要 5 秒以上（TCP + TLS 握手往返）。
    如果不预热，第一个请求要等连接建好才发 SQL，用户会看到接口「卡住」。
    预热几条常驻连接后，池里随时有可用连接，请求就不用等握手。
    """
    try:
        from sqlalchemy import text

        conns = []
        for _ in range(n):
            try:
                conns.append(engine.connect())
            except Exception:  # noqa: BLE001 —— 预热失败不影响启动
                break
        for c in conns:
            try:
                c.execute(text("SELECT 1"))
            except Exception:  # noqa: BLE001
                pass
            finally:
                c.close()   # 归还池中，保持常驻
    except Exception:  # noqa: BLE001 —— 预热是优化，不该让服务起不来
        pass


#: 保活线程句柄（模块级，供 stop 用）
_keepalive_thread = None


def start_keepalive(interval: float = 8.0) -> None:
    """启动后台保活线程：定期 ping 连接池里的空闲连接，让它们保持「热」。

    为什么需要它：公网隧道（cpolar）会在连接**空闲约 40 秒**后静默掐断。
    被掐断的连接在池里看起来还活着，下次借出来一执行就报
    「server closed the connection unexpectedly」——用户看到的是随机 500。

    实测：每 8~15 秒发一次 ``SELECT 1``，连接可以一直存活。
    这是**唯一**能根治空闲断连的办法 —— ``pool_pre_ping`` 只能在借出时
    检查，而且每次借出要多付一个往返（公网隧道上约 1 秒）；
    更救不了「借出后、执行途中被掐断」的情况（那种由 ResilientSession 兜底）。

    实现要点：保活线程**不独占**连接，而是把池里所有空闲连接各 ping 一次
    （用完立即归还）。如果像之前那样把连接「抓住不放」，请求就借不到连接了
    —— 池被保活线程占满，请求只能排队等，反而更慢。
    """
    import threading

    global _keepalive_thread
    if _keepalive_thread is not None and _keepalive_thread.is_alive():
        return

    def _loop() -> None:
        from sqlalchemy import text

        while True:
            try:
                # 借出池里所有空闲连接各 ping 一次，再全部归还
                conns = []
                for _ in range(int(getattr(settings, "DB_POOL_SIZE", 6))):
                    try:
                        conns.append(engine.connect())
                    except Exception:  # noqa: BLE001 —— 没有空闲连接就下轮再来
                        break
                for c in conns:
                    try:
                        c.execute(text("SELECT 1"))
                    except Exception:  # noqa: BLE001 —— 连接已死，交给池丢弃
                        pass
                    finally:
                        try:
                            c.close()
                        except Exception:  # noqa: BLE001
                            pass
            except Exception:  # noqa: BLE001 —— 保活失败不影响主流程
                pass
            time.sleep(interval)

    _keepalive_thread = threading.Thread(target=_loop, name="db-keepalive", daemon=True)
    _keepalive_thread.start()


def stop_keepalive() -> None:
    """停止保活线程（测试与优雅退出用）。"""
    global _keepalive_thread
    t = _keepalive_thread
    _keepalive_thread = None
    # 守护线程会在进程退出时自动结束，这里只解除引用
