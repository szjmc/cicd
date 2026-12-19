"""通过环境变量注入应用配置。"""
import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# 把 .env 里的键值也放进 os.environ。
#
# 为什么需要：pydantic-settings 只把**模型里声明过的字段**从 .env 读进 Settings，
# 不会把 .env 的其它键导出到 os.environ。于是那些用 os.getenv() 直接读的
# 配置（例如 Amazon 采集沙箱的 AMZ_SANDBOX_UI_RUN / AMZ_SQLITE_PREVIEW_PATH）
# 在 .env 里写了也不生效 —— 表现为「配了却还是没启用」。
#
# 真实环境变量优先级更高：override=True 让 os.environ 覆盖 .env。
load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @field_validator("BUSINESS_DATABASE_URL", "ANALYTICS_DATABASE_URL")
    @classmethod
    def _check_split_urls(cls, v: str, info) -> str:
        """双库模式的连接串校验：业务库必须 MySQL，分析库必须 PostgreSQL。"""
        if not v:
            return v
        if info.field_name == "BUSINESS_DATABASE_URL" and not v.startswith("mysql"):
            raise ValueError("BUSINESS_DATABASE_URL 必须是 MySQL（mysql+pymysql://...）")
        if info.field_name == "ANALYTICS_DATABASE_URL" and not v.startswith("postgresql"):
            raise ValueError("ANALYTICS_DATABASE_URL 必须是 PostgreSQL（postgresql+psycopg2://...）")
        return v

    @field_validator("DATABASE_URL", "READONLY_DATABASE_URL")
    @classmethod
    def _require_postgres(cls, v: str) -> str:
        """连接串必须是 PostgreSQL；只读库允许留空（表示复用主库 + 会话级只读）。"""
        if v and not v.startswith("postgresql"):
            raise ValueError("连接串必须是 PostgreSQL（postgresql+psycopg2://user:pass@host:5432/db）")
        return v

    APP_NAME: str = "CrossBorder AI Hub"
    DEBUG: bool = True
    # 单库模式（默认）：全部表都在一个 PostgreSQL 里，Alembic 管理迁移。
    DATABASE_URL: str = "postgresql+psycopg2://crossborder:crossborder_pwd@localhost:5432/crossborder"
    # 双库模式（2026-11-18 起）：MySQL 业务主库（权威来源）+ PostgreSQL 分析库（副本）。
    # 两者留空表示仍走单库模式；表级归属见 app/infrastructure/database/table_ownership.py。
    BUSINESS_DATABASE_URL: str = ""
    ANALYTICS_DATABASE_URL: str = ""
    # 仅供自然语言查询 Agent（M3）使用的可选只读账号。
    READONLY_DATABASE_URL: str = ""
    SECRET_KEY: str = "dev-secret-change-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    REDIS_URL: str = "redis://localhost:6379/0"
    LLM_PROVIDER: str = "mock"
    LLM_API_KEY: str = ""
    LLM_BASE_URL: str = ""
    LLM_MODEL: str = "gpt-4o-mini"
    EMBEDDING_MODEL: str = "text-embedding-3-small"
    VECTOR_STORE_PROVIDER: str = "mock"
    MILVUS_HOST: str = "localhost"
    MILVUS_PORT: int = 19530
    MILVUS_COLLECTION: str = "knowledge"
    # 对象存储："minio" 是唯一的生产实现。
    # "test_stub" 是测试替身（绝不作为生产存储使用）。
    STORAGE_PROVIDER: str = "minio"
    STORAGE_LOCAL_PATH: str = "./uploads"
    MINIO_ENDPOINT: str = "localhost:9000"
    MINIO_ACCESS_KEY: str = ""
    MINIO_SECRET_KEY: str = ""
    MINIO_SECURE: bool = False
    MINIO_BUCKETS: str = "cbh-documents,cbh-products,cbh-content,cbh-exports,cbh-models,cbh-temp"
    STORAGE_MAX_BYTES: int = 200 * 1024 * 1024
    STORAGE_PRESIGN_TTL_SECONDS: int = 600
    STORAGE_ALLOWED_EXTENSIONS: str = (
        ".png,.jpg,.jpeg,.webp,.gif,.pdf,.txt,.md,.csv,.xlsx,.xls,.docx,.json,.zip,.pkl"
    )
    # Outbox / 异步 worker
    OUTBOX_POLL_SECONDS: float = 2.0
    # /ready 判定 worker 心跳是否过期（有积压且超过该秒数未消费 → STALE，不致命）
    WORKER_STALE_SECONDS: int = 120
    OUTBOX_BATCH_SIZE: int = 20
    OUTBOX_MAX_ATTEMPTS: int = 5
    OUTBOX_BACKOFF_SECONDS: int = 15
    WORKER_HEARTBEAT_SECONDS: int = 30
    COMFYUI_BASE_URL: str = "http://localhost:8188"
    COMFYUI_ENABLED: bool = False
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:3000"


@lru_cache
def get_settings() -> Settings:
    return Settings()
