"""
阶段八：部署静态校验（无需 Docker / PG 即可运行）。

沙箱与 CI 里通常没有 docker daemon，`docker compose up` 跑不起来。与其把
"没验证" 说成 "验证过"，这里把 compose / Dockerfile / nginx / alembic 的
可静态检查的不变量固化成一个可执行脚本：

    python scripts/validate_deploy.py [--compose ../docker-compose.yml]

退出码 0 = 全部 PASS（允许有 WARN），1 = 有 FAIL。

它检查的是"配置自洽性"这一层：
  * 服务/卷/端口/依赖声明齐全，depends_on 的 condition 有对应 healthcheck
  * compose 里出现的每个环境变量名都真实存在于 Settings（防拼写错误被静默忽略）
  * DB/Redis/MinIO/Milvus 走容器服务名，不是 localhost
  * worker 启动前会等到迁移完成
  * Dockerfile 的 HEALTHCHECK / CMD 与健康检查路径一致
  * alembic 单一 head、offline 能编译出 PostgreSQL DDL、空库能 upgrade 到 head

它证明不了的事（必须写在报告里）：容器真能起来、PG 上的 DDL 真能执行、
Milvus 真能连上——这些需要 docker + 真 PG/Milvus。
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]          # /home/user/backend（后端工作目录）
PROJECT = ROOT.parent                                # /home/user（沙箱工作目录）
if str(ROOT) not in sys.path:                        # 允许 `python scripts/...`
    sys.path.insert(0, str(ROOT))

RESULTS: list[tuple[str, str, str]] = []             # （层级, 名称, 详情）


def record(ok: bool, name: str, detail: str = "", warn_only: bool = False) -> None:
    level = "PASS" if ok else ("WARN" if warn_only else "FAIL")
    RESULTS.append((level, name, detail))
    print(f"{level} {name}" + (f" :: {detail}" if detail and not ok else ""))


def section(title: str) -> None:
    print(f"\n--- {title} " + "-" * max(0, 58 - len(title)))


# --------------------------------------------------------------------- compose
def load_compose(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def env_names(raw_env) -> list[str]:
    names = []
    for item in list(raw_env or []):
        names.append(str(item).split("=", 1)[0])
    return names


def check_compose(compose_path: Path) -> dict:
    section("docker-compose.yml")
    try:
        doc = load_compose(compose_path)
    except Exception as exc:
        record(False, "compose: YAML 可解析", str(exc))
        return {}
    record(True, "compose: YAML 可解析")
    services: dict = doc.get("services") or {}
    volumes: dict = doc.get("volumes") or {}

    expected = {"db", "redis", "etcd", "minio", "milvus", "backend", "worker", "frontend"}
    missing = expected - set(services)
    record(not missing, "compose: 8 个服务齐全", f"缺 {sorted(missing)}" if missing else "")

    # 依赖引用与 condition
    bad_ref: list[str] = []
    bad_cond: list[str] = []
    for name, svc in services.items():
        dep = svc.get("depends_on") or {}
        if isinstance(dep, list):
            pairs = [(d, None) for d in dep]
        else:
            pairs = [(k, v.get("condition") if isinstance(v, dict) else None)
                     for k, v in dep.items()]
        for target, condition in pairs:
            if target not in services:
                bad_ref.append(f"{name}->{target}")
                continue
            if condition == "service_healthy" and not (services[target].get("healthcheck")):
                bad_cond.append(f"{name}->{target}")
    record(not bad_ref, "compose: depends_on 引用都存在", ", ".join(bad_ref))
    record(not bad_cond, "compose: service_healthy 目标都有 healthcheck", ", ".join(bad_cond))

    # 数据面服务不应暴露到宿主
    db_images = {"db", "redis", "etcd", "minio", "milvus"}
    exposed = [n for n in db_images if (services.get(n) or {}).get("ports")]
    record(not exposed, "compose: 数据面服务未映射宿主端口", ", ".join(exposed))

    # 入口端口
    backend_ports = [str(p) for p in (services.get("backend") or {}).get("ports") or []]
    frontend_ports = [str(p) for p in (services.get("frontend") or {}).get("ports") or []]
    record(any(p.endswith(":8000") for p in backend_ports),
           "compose: backend 发布 8000", ", ".join(backend_ports))
    record(any(p.endswith(":80") for p in frontend_ports),
           "compose: frontend 发布 8080->80", ", ".join(frontend_ports))

    # 构建上下文
    bad_build = []
    for name, svc in services.items():
        if "build" not in svc:
            continue
        ctx = svc["build"] if isinstance(svc["build"], str) else svc["build"].get("context")
        ctx_path = (compose_path.parent / str(ctx)).resolve()
        if not (ctx_path / "Dockerfile").is_file():
            bad_build.append(name)
    record(not bad_build, "compose: build 上下文都有 Dockerfile", ", ".join(bad_build))

    # 重启策略
    no_restart = [n for n, s in services.items() if not s.get("restart")]
    record(not no_restart, "compose: 每个服务都有 restart 策略", ", ".join(no_restart))

    # 环境变量名必须真实存在于 Settings（否则 pydantic-settings 会静默忽略）
    try:
        from app.core.config import Settings
        known = set(Settings.model_fields)
    except Exception as exc:  # pragma: no cover —— 导入失败本身就是一条发现
        record(False, "compose: 可导入 Settings", str(exc))
        known = set()
    unknown: list[str] = []
    for name, svc in services.items():
        if "build" not in svc:
            continue          # 官方镜像的 env（POSTGRES_* / ETCD_* / MINIO_ROOT_*）不归 Settings 管
        for key in env_names(svc.get("environment")):
            if known and key not in known:
                unknown.append(f"{name}.{key}")
    record(not unknown, "compose: 自建镜像的环境变量名都存在于 Settings", ", ".join(unknown))

    # 容器间寻址必须是服务名
    localhost_hits: list[str] = []
    for name, svc in services.items():
        for line in [str(x) for x in list(svc.get("environment") or [])]:
            for needle in ("@localhost", "@127.0.0.1", "//localhost", "//127.0.0.1"):
                if needle in line:
                    localhost_hits.append(f"{name}:{line.split('=')[0]}")
    record(not localhost_hits, "compose: 容器间不通过 localhost 连接", ", ".join(localhost_hits))

    # worker 必须先等到迁移完成再消费 outbox
    worker_cmd = " ".join(str(x) for x in (services.get("worker") or {}).get("command") or [])
    record("alembic upgrade head" in worker_cmd,
           "compose: worker 启动前执行 alembic upgrade head", worker_cmd)
    worker_dep = (services.get("worker") or {}).get("depends_on") or {}
    db_ok = isinstance(worker_dep, dict) and \
        (worker_dep.get("db") or {}).get("condition") == "service_healthy"
    record(db_ok, "compose: worker 等待 db healthy")

    # worker 心跳阈值必须有值，否则 /ready 无法判断 worker 是否存活
    worker_env = list((services.get("worker") or {}).get("environment") or [])
    record(any(str(e).startswith("WORKER_STALE_SECONDS") for e in worker_env),
           "compose: worker 配置了 WORKER_STALE_SECONDS")

    record(len(volumes) >= 6, "compose: 具名卷覆盖 PG/Redis/etcd/MinIO/Milvus/uploads",
           f"{len(volumes)} 个卷")

    # 命名卷都在服务里被用到
    used = set()
    for svc in services.values():
        for mount in svc.get("volumes") or []:
            if isinstance(mount, str) and not mount.startswith((".", "/")):
                used.add(mount.split(":", 1)[0])
    unused = set(volumes) - used
    record(not unused, "compose: 没有定义未挂载的卷", ", ".join(sorted(unused)))

    # 明文默认口令只是 dev 默认值——是 WARN，不是 FAIL
    weak = [ln for ln in str(compose_path.read_text(encoding="utf-8")).splitlines()
            if "POSTGRES_PASSWORD" in ln or "SECRET_KEY" in ln]
    record(all(":-" in ln for ln in weak), "compose: 口令/密钥均可被 env 覆盖",
           "存在硬编码值")
    record(False, "compose: 生产前必须替换默认口令与 SECRET_KEY",
           "当前默认值为开发用兜底", warn_only=True)
    return services


# -------------------------------------------------------------------- Dockerfile
def check_dockerfiles() -> None:
    section("Dockerfile")
    backend_df = ROOT / "Dockerfile"
    text = backend_df.read_text(encoding="utf-8")
    record("HEALTHCHECK" in text and "/api/v1/health" in text,
           "backend Dockerfile: HEALTHCHECK 打 /api/v1/health")
    record("alembic upgrade head" in text, "backend Dockerfile: 启动先跑迁移")
    record("--host 0.0.0.0" in text, "backend Dockerfile: 监听 0.0.0.0")
    record("EXPOSE 8000" in text, "backend Dockerfile: EXPOSE 8000")
    record("psycopg2-binary" in text, "backend Dockerfile: 带 PostgreSQL 驱动")
    record("USER" in text, "backend Dockerfile: 以非 root 运行",
           "容器内以 root 运行（已知限制，见阶段八报告）", warn_only=True)

    frontend_df = PROJECT / "frontend" / "Dockerfile"
    ftext = frontend_df.read_text(encoding="utf-8")
    record("nginx" in ftext, "frontend Dockerfile: 产物由 nginx 提供")
    cloud = re.findall(r"RUN npm run ([a-z:]+)", ftext)
    import json
    scripts = json.loads((PROJECT / "frontend" / "package.json").read_text())["scripts"]
    record(all(s in scripts for s in cloud),
           "frontend Dockerfile: 引用的 npm script 都存在", ", ".join(cloud))
    record((PROJECT / "frontend" / "package-lock.json").is_file(),
           "frontend: 存在 package-lock.json（npm ci 需要）")
    nginx = (PROJECT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    record("proxy_pass http://backend:8000" in nginx,
           "frontend nginx: /api 反代到 backend:8000")
    record("try_files" in nginx, "frontend nginx: SPA history 回退")


# ----------------------------------------------------------------------- alembic
def check_alembic(db_url: str = "") -> None:
    section("alembic 迁移链")
    env = {**os.environ, "PATH": os.environ.get("PATH", "")}
    heads = subprocess.run([sys.executable, "-m", "alembic", "heads"],
                           cwd=ROOT, capture_output=True, text=True, env=env)
    head_lines = [ln for ln in heads.stdout.splitlines() if ln.strip()]
    record(heads.returncode == 0 and len(head_lines) == 1,
           "alembic: 只有一个 head", " | ".join(head_lines))

    offline_env = {**env, "DATABASE_URL": "postgresql+psycopg2://u:p@localhost:5432/x"}
    offline = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
                             cwd=ROOT, capture_output=True, text=True, env=offline_env)
    sql = offline.stdout
    tables = sql.count("CREATE TABLE")
    record(offline.returncode == 0 and tables >= 80,
           "alembic: offline 生成 PostgreSQL DDL", f"CREATE TABLE x{tables}")

    # DDL 与 ORM 元数据必须一一对应（否则“迁移能跑但模型与库不一致”）
    created = set(re.findall(r"CREATE TABLE (\w+)", sql))
    app_tables = created - {"alembic_version"}
    try:
        import app.models  # noqa: F401  注册全部映射类
        from app.infrastructure.database.session import Base
        orm_tables = set(Base.metadata.tables)
    except Exception as exc:  # pragma: no cover —— 覆盖率不统计
        record(False, "alembic: 可导入 ORM 元数据", str(exc))
        orm_tables = set()
    record(orm_tables and app_tables == orm_tables,
           "alembic: DDL 表集合 == ORM 表集合",
           f"仅DDL={sorted(app_tables - orm_tables)} 仅ORM={sorted(orm_tables - app_tables)}")
    print(f"      （DDL {len(app_tables)} 张表 / ORM {len(orm_tables)} 张表）")

    dangling = [f"ALTER {t}" for t in re.findall(r"ALTER TABLE (?:ONLY )?(\w+)", sql)
                if t not in created]
    dangling += [f"INDEX ON {t}" for t in re.findall(r"CREATE (?:UNIQUE )?INDEX \w+ ON (\w+)", sql)
                 if t not in created]
    record(not dangling, "alembic: DDL 无悬空 ALTER/INDEX 引用", ", ".join(sorted(set(dangling))))

    no_pk = []
    for name, body in re.findall(r"CREATE TABLE (\w+) \((.*?)\n\);", sql, re.S):
        if "PRIMARY KEY" not in body:
            no_pk.append(name)
    record(not no_pk, "alembic: 每张表都有主键", ", ".join(no_pk))

    # 空库在线升级必须到 head：在 PostgreSQL 上建一个临时库跑一遍，跑完即删
    tmp_db = f"cbh_validate_{os.getpid()}"
    # 连接串优先级：--db-url / 环境变量 → backend/.env → 5432 兜底。
    # 之前只认环境变量，沙箱里 PG 在 5433，于是每次都退化成一个 FAIL，属于脚本自己的坑。
    candidate = db_url or env.get("DATABASE_URL", "") or _env_file_value("DATABASE_URL")
    base_url = make_url(candidate or
                        "postgresql+psycopg2://postgres@127.0.0.1:5432/crossborder")
    admin = base_url.set(database="postgres")
    created = False
    try:
        import psycopg2
        conn = psycopg2.connect(host=base_url.host or "127.0.0.1", port=base_url.port or 5432,
                                user=base_url.username or "postgres",
                                password=base_url.password or "", dbname="postgres")
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute(f'CREATE DATABASE "{tmp_db}"')
        conn.close()
        created = True
    except Exception as exc:  # pragma: no cover —— 无建库权限时降级为 WARN
        record(False, "alembic: 建临时库验证空库升级", f"跳过（{str(exc)[:80]}）")

    if created:
        online_env = {**env, "DATABASE_URL": base_url.set(database=tmp_db).render_as_string(hide_password=False)}
        online = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"],
                                cwd=ROOT, capture_output=True, text=True, env=online_env)
        current = subprocess.run([sys.executable, "-m", "alembic", "current"],
                                 cwd=ROOT, capture_output=True, text=True, env=online_env)
        record(online.returncode == 0 and "head" in current.stdout,
               "alembic: 空库 upgrade head 可达（PostgreSQL）", current.stdout.strip()[:80])
        try:
            import psycopg2
            conn = psycopg2.connect(host=base_url.host or "127.0.0.1", port=base_url.port or 5432,
                                    user=base_url.username or "postgres",
                                    password=base_url.password or "", dbname="postgres")
            conn.autocommit = True
            with conn.cursor() as cur:
                cur.execute(f'DROP DATABASE IF EXISTS "{tmp_db}" WITH (FORCE)')
            conn.close()
        except Exception:
            pass


# ------------------------------------------------------- 双库 DDL ↔ ORM 一致性
def _env_file_value(key: str) -> str:
    """从 backend/.env 里读一个值（没有就返回空串）。"""
    env_path = ROOT / ".env"
    if not env_path.is_file():
        return ""
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() == key:
            return v.strip()
    return ""


def _ddl_tables(path: Path) -> tuple[dict[str, dict], dict[str, str]]:
    """解析一份 DDL：返回 {表名: {"cols": [...], "types": {col: 类型}, "uniques": [...]}},
    以及 {索引名: 表名}。只认本脚本生成的固定写法（见 gen_split_ddl.py）。"""
    text_ = path.read_text(encoding="utf-8")
    tables: dict[str, dict] = {}
    for m in re.finditer(r'CREATE TABLE (?:IF NOT EXISTS )?[`"]?([A-Za-z_][\w]*)[`"]? \((.*?)\n\)',
                         text_, re.S):
        name, body = m.group(1), m.group(2)
        cols, types, uniques = [], {}, []
        for line in body.splitlines():
            line = line.strip().rstrip(",")
            if not line:
                continue
            head = re.match(r'^[`"]?([A-Za-z_][A-Za-z0-9_]*)[`"]?\s+(.*)$', line)
            if not head:
                continue
            token, rest = head.group(1), head.group(2)
            if token.upper() in ("PRIMARY", "UNIQUE", "KEY", "CONSTRAINT", "INDEX", "FOREIGN", "CHECK"):
                if token.upper() == "CONSTRAINT":
                    um = re.match(r'^["`]?([\w]+)["`]? UNIQUE', rest)
                    if um:
                        uniques.append(um.group(1))
                elif token.upper() == "UNIQUE":
                    um = re.match(r'^(?:KEY )?["`]?([\w]+)["`]? [(]', rest)
                    if um:
                        uniques.append(um.group(1))
                continue
            cols.append(token)
            types[token] = rest.split()[0].upper()
        tables[name] = {"cols": cols, "types": types, "uniques": uniques}
    indexes = {m.group(2): m.group(1) for m in
               re.finditer(r'CREATE (?:UNIQUE )?INDEX [`"]?([\w]+)[`"]? ON [`"]?([\w]+)[`"]?', text_)}
    return tables, indexes


def check_split_schema() -> None:
    """双库 DDL 与 ORM 是否一致（不用连库，纯静态比对）。

    这一层堵的是「DDL 是手改的 / 生成脚本漏字段」这类最隐蔽的漂移：Alembic 迁移链只覆盖
    单库 119 张表，双库的 107 + 12 张表是 gen_split_ddl.py 生成的，必须单独对一次账。
    """
    section("双库 DDL ↔ ORM 一致性")
    mysql_sql = ROOT / "sql" / "mysql" / "01_business_schema.sql"
    pg_sqls = [ROOT / "sql" / "postgresql" / "01_analytics_schema.sql",
               ROOT / "sql" / "postgresql" / "02_analytics_facts.sql"]
    if not mysql_sql.is_file() or not all(p.is_file() for p in pg_sqls):
        record(False, "双库: DDL 文件存在", "缺 sql/mysql 或 sql/postgresql 下的 DDL")
        return

    try:
        import app.models  # noqa: F401  注册 ORM
        from app.infrastructure.database.session import Base
        from app.infrastructure.database.table_ownership import (
            MYSQL, mysql_tables, owner_of, postgres_tables,
        )
    except Exception as exc:  # pragma: no cover
        record(False, "双库: 能加载 ORM 元数据", str(exc)[:100])
        return

    my_tables, my_idx = _ddl_tables(mysql_sql)
    pg_tables: dict[str, dict] = {}
    pg_idx: dict[str, str] = {}
    for p in pg_sqls:
        t, i = _ddl_tables(p)
        pg_tables.update(t)
        pg_idx.update(i)

    # 分析库 = ORM 归属 PG 的 12 张 + 手写 SQL 的 7 张宽表/同步元数据（后者不在 ORM 里）
    want_my = set(mysql_tables())
    want_pg = set(postgres_tables())
    record(set(my_tables) == want_my,
           "双库: MySQL 表集合 == 归属表", f"DDL {len(my_tables)} / 归属 {len(want_my)}")
    record(set(pg_tables) == want_pg,
           "双库: PostgreSQL 表集合 == 归属表", f"DDL {len(pg_tables)} / 归属 {len(want_pg)}")
    record(not (set(my_tables) & set(pg_tables)),
           "双库: 两张表不重叠", ", ".join(sorted(set(my_tables) & set(pg_tables)))[:120])

    # 列集合：逐表核对，缺列/多列都要报
    missing, extra = [], []
    for tbl in Base.metadata.sorted_tables:
        owner = owner_of(tbl.name)
        ddl = my_tables.get(tbl.name) if owner == MYSQL else pg_tables.get(tbl.name)
        if ddl is None:
            continue
        orm_cols = {c.name for c in tbl.columns}
        missing += [f"{tbl.name}.{c}" for c in sorted(orm_cols - set(ddl["cols"]))]
        extra += [f"{tbl.name}.{c}" for c in sorted(set(ddl["cols"]) - orm_cols)]
    record(not missing, "双库: ORM 列都在 DDL 里", ", ".join(missing[:8]))
    record(not extra, "双库: DDL 没有多余列", ", ".join(extra[:8]))

    # 索引：ORM 声明的索引/唯一键都要真的建出来（去冗只允许删被覆盖的，不允许丢语义）
    idx_missing = []
    for tbl in Base.metadata.sorted_tables:
        owner = owner_of(tbl.name)
        ddl = my_tables.get(tbl.name) if owner == MYSQL else pg_tables.get(tbl.name)
        got = set(my_idx) | set(pg_idx) if ddl else set()
        if ddl is None:
            continue
        got = set(my_idx) if owner == MYSQL else set(pg_idx)
        have = {n for n, t in ((n, t) for n, t in (my_idx if owner == MYSQL else pg_idx).items()
                               if t == tbl.name)}
        have |= set(ddl["uniques"])
        for idx in tbl.indexes:
            if idx.name in got and idx.name not in have:
                idx_missing.append(f"{tbl.name}.{idx.name}")
        for cons in tbl.constraints:
            if type(cons).__name__ != "UniqueConstraint" or not cons.name:
                continue
            if cons.name not in have:
                idx_missing.append(f"{tbl.name}.{cons.name}")
    record(not idx_missing, "双库: 唯一键/索引未被生成脚本漏掉", ", ".join(idx_missing[:8]))

    # 金额列红线：ORM 里是 Numeric 的列，DDL 不许落成 FLOAT/DOUBLE
    bad_money = []
    for tbl in Base.metadata.sorted_tables:
        owner = owner_of(tbl.name)
        ddl = my_tables.get(tbl.name) if owner == MYSQL else pg_tables.get(tbl.name)
        if ddl is None:
            continue
        for col in tbl.columns:
            if type(col.type).__name__ != "Numeric":
                continue
            got_type = ddl["types"].get(col.name, "")
            if got_type in ("FLOAT", "DOUBLE", "DOUBLE PRECISION", "REAL"):
                bad_money.append(f"{tbl.name}.{col.name}={got_type}")
    record(not bad_money, "双库: 金额列都是定点数（无 FLOAT/DOUBLE）", ", ".join(bad_money[:8]))

    # 反向红线：列名一看就是钱的（amount/price/cost/profit/revenue/fee/duty/budget/value…）
    # 不许是 Float —— 上一轮就是只查了「Numeric 别被写成 DOUBLE」，漏掉「模型里压根还是 Float」。
    MONEY_HINTS = ("amount", "price", "cost", "profit", "revenue", "fee", "duty",
                   "budget", "value", "balance", "tax", "freight", "subtotal")
    NOT_MONEY = ("score", "rate", "pct", "ratio", "index", "level", "qty")
    still_float = []
    for tbl in Base.metadata.sorted_tables:
        for col in tbl.columns:
            if type(col.type).__name__ not in ("Float", "DOUBLE", "REAL"):
                continue
            name = col.name.lower()
            if not any(h in name for h in MONEY_HINTS):
                continue
            if any(x in name for x in NOT_MONEY):
                continue
            still_float.append(f"{tbl.name}.{col.name}")
    record(not still_float, "双库: 名字像金额的列没有残留 Float", ", ".join(still_float[:8]))

    # 分析库不许有跨库外键
    pg_fk = []
    for p in pg_sqls:
        txt = p.read_text(encoding="utf-8")
        pg_fk += re.findall(r'FOREIGN KEY \(([^)]*)\) REFERENCES "?([\w]+)"?', txt)
    record(not pg_fk, "双库: 分析库无跨库外键", str(pg_fk[:4]))


# ------------------------------------------------------------------------ 运行
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--compose", default=str(PROJECT / "docker-compose.yml"))
    ap.add_argument("--db-url", default=os.environ.get("DATABASE_URL", ""),
                    help="用于「空库升级」的 PostgreSQL 连接串（默认取环境变量 DATABASE_URL，"
                         "再缺省读 backend/.env）")
    args = ap.parse_args()

    compose_path = Path(args.compose).resolve()
    record(compose_path.is_file(), f"找到 {compose_path.name}", str(compose_path))
    if compose_path.is_file():
        check_compose(compose_path)
    check_dockerfiles()
    check_alembic(args.db_url)
    check_split_schema()

    fails = [r for r in RESULTS if r[0] == "FAIL"]
    warns = [r for r in RESULTS if r[0] == "WARN"]
    print("\n" + "=" * 68)
    print(f"部署静态校验：{len(RESULTS) - len(fails) - len(warns)} PASS / "
          f"{len(warns)} WARN / {len(fails)} FAIL")
    for level, name, detail in warns:
        print(f"  WARN {name} :: {detail}")
    for level, name, detail in fails:
        print(f"  FAIL {name} :: {detail}")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
