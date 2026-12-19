#!/usr/bin/env bash
# 重建/恢复预览用 PostgreSQL 集群（环境重置后用）。
# 只操作预览库 crossborder_preview，不触碰任何业务库数据。
set -euo pipefail

export PATH=/usr/lib/postgresql/17/bin:$PATH
PGDATA="${PGDATA:-/home/user/preview-db/fresh}"
PORT="${PORT:-5433}"
DB="${DB:-crossborder_preview}"

# 默认使用固定名字的预览库快照（每次保存预览库都会覆盖），可用 DUMP 环境变量覆盖。
if [ -z "${DUMP:-}" ]; then
  if [ -f /home/user/backups/preview-latest.dump ]; then
    DUMP=/home/user/backups/preview-latest.dump
  else
    DUMP=/home/user/backups/empty-preview-initial.dump
  fi
fi

# 1) 安装服务端二进制（环境重置后会被清掉）
if ! command -v pg_ctl >/dev/null 2>&1; then
  echo "[1/4] 安装 PostgreSQL 17 ..."
  sudo apt-get install -y -qq postgresql-17 postgresql-client-17 >/dev/null
  export PATH=/usr/lib/postgresql/17/bin:$PATH
fi

# 2) 判断集群可用性：pg_wal 缺失 => 快照不完整，必须重建
NEED_INIT=0
if [ ! -s "$PGDATA/PG_VERSION" ] || [ ! -d "$PGDATA/pg_wal" ]; then
  if [ ! -f "$DUMP" ]; then
    echo "缺少备份 $DUMP，拒绝重建（避免数据丢失）" >&2
    exit 1
  fi
  NEED_INIT=1
fi

# 3) 停止可能残留的实例
if [ -f "$PGDATA/postmaster.pid" ]; then
  pg_ctl -D "$PGDATA" -m fast stop >/dev/null 2>&1 || true
fi

if [ "$NEED_INIT" = "1" ]; then
  echo "[2/4] 集群不完整，重建 $PGDATA"
  rm -rf "$PGDATA"
  initdb -D "$PGDATA" -U postgres --auth=trust --encoding=UTF8 --locale=C.UTF-8 >/dev/null
else
  echo "[2/4] 复用现有集群 $PGDATA"
fi

echo "[3/4] 启动集群 127.0.0.1:$PORT"
pg_ctl -D "$PGDATA" \
  -o "-p $PORT -c listen_addresses=127.0.0.1 -c unix_socket_directories=/tmp" \
  -l "$PGDATA/server.log" start >/dev/null
for _ in $(seq 1 20); do
  pg_isready -h 127.0.0.1 -p "$PORT" -q && break
  sleep 0.5
done

# 4) 建库 + 从备份恢复
if psql -h 127.0.0.1 -p "$PORT" -U postgres -d postgres -tAc \
    "select 1 from pg_database where datname='$DB'" | grep -q 1; then
  echo "[4/4] 数据库 $DB 已存在，跳过恢复（需强制恢复请先 dropdb $DB）"
else
  createdb -h 127.0.0.1 -p "$PORT" -U postgres "$DB"
  echo "[4/4] 从备份恢复：$DUMP"
  pg_restore -h 127.0.0.1 -p "$PORT" -U postgres -d "$DB" --no-owner --no-privileges "$DUMP"
fi

# 5) 补齐「备份之后才加的」内容：schema 迁移 + 权限/角色/人员
#
# 备份是**某个时点**的快照，之后新增的迁移与账号不在里面。
# 只 restore 是不够的：会出现「列不存在」的 500（实测 bi_metric_definitions.platform_code），
# 或者超管没有 datahub:crawl:manage 等权限。
echo "[5/5] 补齐 schema 与权限"
cd "$(dirname "$0")/../backend"
# schema：按模型补齐缺失的表与列（比 alembic upgrade head 更适合「恢复旧备份」，
# 因为恢复出来的库没有 alembic_version，alembic 会从零跑迁移并在已有表上冲突）。
DATABASE_URL="postgresql+psycopg2://postgres@127.0.0.1:$PORT/$DB" python3 -m scripts.reconcile_schema | sed 's/^/  /'
# 权限/角色/人员：只补差量（幂等，可重复执行）。
DATABASE_URL="postgresql+psycopg2://postgres@127.0.0.1:$PORT/$DB" python3 -m scripts.reconcile_rbac | sed 's/^/  /'

echo "完成：127.0.0.1:$PORT/$DB"
