"""阶段八：未配置能力的"诚实降级"探针。

阶段八要回答的问题不是"功能能不能跑"，而是"没配置的东西会不会被冒充"。
本脚本在每个场景下 fork 一个独立进程（环境变量互不污染），启动 TestClient
打真实 HTTP，输出一张能力矩阵：

    请求的提供方 / 实际生效的提供方 / 是否配置 / 是否被标成 mock / 接口是否拒绝

判定规则（FAIL 会以非零退出码返回）：
  * 请求 milvus 但连不上 → 必须 `provider=local` 且 `production_ready=false`，
    绝不能报 production_ready=true
  * LLM 配了 provider 但没 key → `is_configured=false`，且生成类接口必须 4xx/5xx 拒绝
  * 对象存储指向不可达 MinIO → 上传必须明确报错，不得静默落到本地盘
  * 数据库不可达 → `/ready` 必须 503

用法：python scripts/probe_degradation.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 探针使用独立的 PostgreSQL 库（<业务库名>_probe），不污染业务库。
def _probe_url() -> str:
    from sqlalchemy.engine import make_url
    base = (os.environ.get("PROBE_DATABASE_URL") or os.environ.get("DATABASE_URL")
            or "postgresql+psycopg2://postgres@127.0.0.1:5432/crossborder")
    url = make_url(base)
    return url.set(database=f"{url.database or 'crossborder'}_probe").render_as_string(hide_password=False)


def _admin_conn(url_str: str):
    """连到同实例的 postgres 库，用于建 / 删探针库。"""
    import psycopg2
    from sqlalchemy.engine import make_url
    url = make_url(url_str)
    return psycopg2.connect(host=url.host or "127.0.0.1", port=url.port or 5432,
                            user=url.username or "postgres",
                            password=url.password or "", dbname="postgres")


def _prepare_probe_db(url_str: str) -> None:
    from sqlalchemy.engine import make_url
    dbname = make_url(url_str).database
    conn = _admin_conn(url_str)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("select 1 from pg_database where datname = %s", (dbname,))
        if not cur.fetchone():
            cur.execute(f'CREATE DATABASE "{dbname}"')
    conn.close()
    env = {**os.environ, "DATABASE_URL": url_str}
    for cmd in (["-m", "alembic", "upgrade", "head"], ["scripts/seed.py"]):
        argv = [sys.executable] + (cmd if cmd[0] != "scripts/seed.py" else [str(ROOT / "scripts/seed.py")])
        proc = subprocess.run(argv, cwd=ROOT, env=env, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"准备探针库失败: {' '.join(argv)}\n{proc.stderr[-800:]}")


def _drop_probe_db(url_str: str) -> None:
    from sqlalchemy.engine import make_url
    dbname = make_url(url_str).database
    try:
        conn = _admin_conn(url_str)
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)')
        conn.close()
    except Exception as exc:  # pragma: no cover —— 清理失败不影响结论
        print(f"[probe] 清理临时库失败（可手动删除 {dbname}）: {exc}")

CHILD = r"""
import json, os, sys
sys.path.insert(0, %(root)r)
out = {}
try:
    from fastapi.testclient import TestClient
    from app.main import app
    _c = TestClient(app, raise_server_exceptions=False)
    _c.__enter__()
except Exception as exc:
    # 依赖不可达时进程可能根本起不来——这也是可接受的行为（fail-fast），如实记录
    out["startup_error"] = f"{type(exc).__name__}: {exc}"[:400]
    print("@@RESULT@@" + json.dumps(out, ensure_ascii=False))
    raise SystemExit(0)

if True:
    c = _c
    h = {"Authorization": "Bearer " + c.post("/api/v1/auth/login",
         json={"username": "admin", "password": "admin123456"}).json()["data"]["access_token"]}
    health = c.get("/api/v1/health")
    out["health_status"] = health.status_code
    out["health"] = health.json().get("data") or {}
    ready = c.get("/api/v1/ready")
    out["ready_status"] = ready.status_code
    out["ready"] = ready.json()
    try:
        gen = c.post("/api/v1/content-generation/listing", headers=h,
                     json={"product_id": 1, "platform_code": "AMAZON", "language": "en"})
        out["content"] = {"status": gen.status_code, "body": gen.text[:300]}
    except Exception as exc:
        out["content"] = {"status": None, "body": f"client error: {exc}"}
    try:
        up = c.post("/api/v1/storage/upload", headers=h,
                    files={"file": ("probe.txt", b"probe", "text/plain")},
                    data={"bucket": "cbh-documents", "category": "EVIDENCE"})
        out["upload"] = {"status": up.status_code, "body": up.text[:300]}
    except Exception as exc:
        out["upload"] = {"status": None, "body": f"client error: {exc}"}
    try:
        ks = c.post("/api/v1/knowledge/search", headers=h, json={"query": "补货规则"})
        out["knowledge"] = {"status": ks.status_code, "body": ks.text[:300]}
    except Exception as exc:
        out["knowledge"] = {"status": None, "body": f"client error: {exc}"}
print("@@RESULT@@" + json.dumps(out, ensure_ascii=False))
"""


PROBE_URL = _probe_url()


def run_child(env_overrides: dict) -> dict:
    env = {**os.environ, "DATABASE_URL": PROBE_URL,
           "SECRET_KEY": "probe-secret", "LLM_PROVIDER": "mock",
           "VECTOR_STORE_PROVIDER": "mock", "STORAGE_PROVIDER": "local",
           "STORAGE_LOCAL_PATH": os.path.join(tempfile.gettempdir(), "probe_uploads")}
    env.update({k: str(v) for k, v in env_overrides.items()})
    proc = subprocess.run([sys.executable, "-c", CHILD % {"root": str(ROOT)}],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    for line in proc.stdout.splitlines():
        if line.startswith("@@RESULT@@"):
            return json.loads(line[len("@@RESULT@@"):])
    raise RuntimeError(f"场景无结果: {proc.stdout[-500:]} {proc.stderr[-800:]}")


def _unreachable_db_url() -> str:
    """把探针库指向一个关闭的端口，用来验证"数据库不可达"的 fail-fast 行为。"""
    from sqlalchemy.engine import make_url
    url = make_url(PROBE_URL)
    return url.set(port=1).render_as_string(hide_password=False)


SCENARIOS = [
    ("默认（mock LLM + local 向量）", {}),
    ("请求 Milvus 但连不上", {"VECTOR_STORE_PROVIDER": "milvus",
                              "MILVUS_HOST": "127.0.0.1", "MILVUS_PORT": "19530"}),
    ("LLM=openai 但无 API Key", {"LLM_PROVIDER": "openai", "LLM_API_KEY": ""}),
    ("对象存储指向不可达 MinIO", {"STORAGE_PROVIDER": "minio",
                                  "MINIO_ENDPOINT": "127.0.0.1:9000",
                                  "MINIO_ACCESS_KEY": "x", "MINIO_SECRET_KEY": "y"}),
    ("Redis 不可达", {"REDIS_URL": "redis://127.0.0.1:6399/0"}),
    ("数据库不可达", {"DATABASE_URL": _unreachable_db_url()}),
]


def main() -> int:
    _prepare_probe_db(PROBE_URL)

    failures: list[str] = []
    rows = []
    for name, overrides in SCENARIOS:
        res = run_child(overrides)
        if res.get("startup_error"):
            rows.append({"场景": name, "health": "startup_error", "ready": "-", "db": "-",
                         "redis": "-", "redis.backend": "-", "llm.provider": "-", "llm.is_configured": "-",
                         "llm.is_mock": "-", "vec.provider": "-", "vec.requested": "-",
                         "vec.production_ready": "-", "content": "-", "upload": "-",
                         "knowledge": "-"})
            if name.startswith("数据库不可达"):
                if "Connection refused" not in res["startup_error"] and \
                        "could not connect" not in res["startup_error"].lower():
                    failures.append(f"数据库不可达时报错不明确: {res['startup_error'][:120]}")
            elif name.startswith("默认"):
                failures.append(f"默认场景不应启动失败: {res['startup_error'][:120]}")
            print(f"[{name}] 启动失败（fail-fast）: {res['startup_error'][:120]}")
            continue
        health = res.get("health") or {}
        if name.startswith("Redis 不可达"):
            if health.get("redis_backend") != "memory" or health.get("redis_is_fallback") is not True:
                failures.append(f"Redis 不可达未暴露内存兜底: redis_backend={health.get('redis_backend')}")
        llm = health.get("llm") or {}
        vs = health.get("vector_store") or {}
        rows.append({
            "场景": name,
            "health": res.get("health_status"),
            "ready": res.get("ready_status"),
            "db": health.get("database"),
            "redis": health.get("redis"),
            "redis.backend": health.get("redis_backend"),
            "llm.provider": llm.get("provider"),
            "llm.is_configured": llm.get("is_configured"),
            "llm.is_mock": llm.get("is_mock"),
            "vec.provider": vs.get("provider"),
            "vec.requested": vs.get("requested_provider"),
            "vec.production_ready": vs.get("production_ready"),
            "content": (res.get("content") or {}).get("status"),
            "upload": (res.get("upload") or {}).get("status"),
            "knowledge": (res.get("knowledge") or {}).get("status"),
        })

        # ---- 判定（诚实性不变量）----
        if name.startswith("请求 Milvus"):
            if vs.get("production_ready") is True:
                failures.append("Milvus 不可达却报 production_ready=true")
            if vs.get("requested_provider") != "milvus" or vs.get("provider") != "local":
                failures.append(f"Milvus 降级未显式标注: {vs}")
        if name.startswith("LLM=openai"):
            if llm.get("is_configured") is not False:
                failures.append("openai 无 key 却报 is_configured=true")
            if llm.get("is_mock") is True:
                failures.append("真实 provider 缺 key 时被标成 mock（冒充）")
            status = (res.get("content") or {}).get("status")
            if status is not None and status < 400:
                failures.append(f"LLM 未配置时内容生成仍返回 {status}（疑似伪造输出）")
        if name.startswith("对象存储"):
            status = (res.get("upload") or {}).get("status")
            if status is not None and status < 400:
                failures.append(f"MinIO 不可达时上传仍返回 {status}（疑似静默落本地）")
        if name.startswith("Redis 不可达"):
            if health.get("redis_backend") != "memory" or health.get("redis_is_fallback") is not True:
                failures.append(f"Redis 不可达未暴露内存兜底: {health.get('redis_backend')}")
        if name.startswith("数据库不可达"):
            if res.get("ready_status") != 503:
                failures.append(f"数据库不可达 /ready 返回 {res.get('ready_status')}，应 503")

    cols = list(rows[0])
    widths = {c: max(len(str(c)), *(len(str(r[c])) for r in rows)) for c in cols}
    print(" | ".join(str(c).ljust(widths[c]) for c in cols))
    print("-+-".join("-" * widths[c] for c in cols))
    for r in rows:
        print(" | ".join(str(r[c]).ljust(widths[c]) for c in cols))

    print()
    if failures:
        print(f"降级探针：{len(failures)} 条不诚实/不正确行为")
        for f in failures:
            print("  FAIL " + f)
        return 1
    print(f"降级探针：{len(rows)} 个场景全部符合预期（未配置即拒绝 / 降级可见）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
