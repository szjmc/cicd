"""Pytest 夹具：每会话一个隔离的 PostgreSQL 测试库 + FastAPI TestClient。

测试库连接串取 ``TEST_DATABASE_URL``（缺省时用 ``DATABASE_URL``），
会话开始时重建全部表，确保用例彼此隔离且不污染业务库。
"""
import os
import tempfile

import pytest

TEST_DB_URL = (
    os.environ.get("TEST_DATABASE_URL")
    or os.environ.get("DATABASE_URL")
    or "postgresql+psycopg2://postgres@127.0.0.1:5432/crossborder_test"
)

# 安全闸门：本套用例会 drop_all + 重建 + 灌种子数据。
# 如果 TEST_DATABASE_URL 没设、DATABASE_URL 又指向开发/演示库（库名里没有 test），
# 直接跑会把演示数据洗掉——本项目就踩过一次（数据中心页面突然全空）。
_db_name = TEST_DB_URL.rsplit("/", 1)[-1].split("?")[0]
if "test" not in _db_name.lower() and os.environ.get("TEST_ALLOW_NON_TEST_DB") != "1":
    raise RuntimeError(
        f"拒绝在非测试库上跑 pytest：{TEST_DB_URL}\n"
        "本套用例会 DROP + 重建全部表并灌种子数据。请设置 TEST_DATABASE_URL 指向独立测试库，"
        "例如：TEST_DATABASE_URL=postgresql+psycopg2://postgres@127.0.0.1:5433/crossborder_test pytest -q\n"
        "如确认要在这库上跑（数据可丢），设 TEST_ALLOW_NON_TEST_DB=1。"
    )
os.environ["DATABASE_URL"] = TEST_DB_URL
# 单库测试：显式关掉双库开关，否则 .env 里配了 MySQL/PG 分析库时会把测试路由到别的库
os.environ["BUSINESS_DATABASE_URL"] = ""
os.environ["ANALYTICS_DATABASE_URL"] = ""
os.environ["SECRET_KEY"] = "test-secret-key"
# 测试环境显式关闭 Amazon 采集沙箱：绝不能让用例写到真实的预览 SQLite。
# 需要沙箱的用例自己用 monkeypatch 打开并指向 tmp_path。
os.environ["AMZ_SANDBOX_UI_RUN"] = "0"
os.environ["AMZ_SQLITE_PREVIEW_PATH"] = ""
os.environ["AMZ_SQLITE_PREVIEW_ORG_ID"] = ""
os.environ["LLM_PROVIDER"] = "mock"
os.environ["STORAGE_LOCAL_PATH"] = os.path.join(tempfile.gettempdir(), "crossborder_test_uploads")
# 测试中的对象存储使用显式测试替身，绝不用 MinIO。
os.environ["STORAGE_PROVIDER"] = "test_stub"
os.environ["MINIO_ACCESS_KEY"] = ""
os.environ["MINIO_SECRET_KEY"] = ""

from app.core.config import get_settings  # noqa: E402 —— 忽略"导入不在文件顶部"检查
get_settings.cache_clear()

from fastapi.testclient import TestClient  # noqa: E402 —— 忽略"导入不在文件顶部"检查

import app.models  # noqa: E402 —— 把所有表注册到 Base.metadata
from app.infrastructure.database.session import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402 —— 忽略"导入不在文件顶部"检查
from app.services.seed_service import seed_all  # noqa: E402 —— 忽略"导入不在文件顶部"检查
from app.services.seed_identity import (  # noqa: E402 —— 忽略"导入不在文件顶部"检查
    ORG_PRIMARY_CODE as _ORG_PRIMARY, ORG_SECONDARY_CODE as _ORG_SECONDARY,
)


@pytest.fixture(scope="session")
def client():
    from sqlalchemy import text
    with engine.begin() as conn:  # 先删视图（skus 依赖 product_skus），再删表
        conn.execute(text("DROP VIEW IF EXISTS skus CASCADE"))
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    seed_all(db)
    db.close()
    with TestClient(app) as c:
        yield c


def _login(client, username, password, org_code=None):
    payload = {"username": username, "password": password}
    if org_code:
        payload["org_code"] = org_code
    r = client.post("/api/v1/auth/login", json=payload)
    assert r.status_code == 200, r.text
    return r.json()["data"]["access_token"]


@pytest.fixture(scope="session")
def admin_token(client):
    return _login(client, "admin", "admin123456")


@pytest.fixture(scope="session")
def admin_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


@pytest.fixture(scope="session")
def second_org_headers(client):
    token = _login(client, "admin", "admin123456", org_code=_ORG_SECONDARY)
    return {"Authorization": f"Bearer {token}"}
