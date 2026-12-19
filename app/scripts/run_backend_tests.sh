#!/usr/bin/env bash
# 运行后端测试：先确保隔离测试库存在（conftest 只重建表，不会建库），
# 再执行 pytest。绝不允许指向预览库或业务库。
set -euo pipefail
export PATH=/usr/lib/postgresql/17/bin:$PATH

PORT="${PGPORT_FOR_TESTS:-5433}"
TEST_DB="${TEST_DB_NAME:-crossborder_test}"
TEST_URL="postgresql+psycopg2://postgres@127.0.0.1:${PORT}/${TEST_DB}"

if ! psql -h 127.0.0.1 -p "$PORT" -U postgres -d postgres -tAc \
      "select 1 from pg_database where datname='${TEST_DB}'" | grep -q 1; then
  echo "创建隔离测试库 ${TEST_DB}"
  createdb -h 127.0.0.1 -p "$PORT" -U postgres "$TEST_DB"
fi

cd "$(dirname "$0")/../backend"
TEST_DATABASE_URL="$TEST_URL" python3 -m pytest tests -q "$@"
