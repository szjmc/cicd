#!/usr/bin/env bash
# 保存当前预览库快照到固定文件名（preview-latest.dump），供环境重置后恢复。
set -euo pipefail
export PATH=/usr/lib/postgresql/17/bin:$PATH
PORT="${PORT:-5433}"
DB="${DB:-crossborder_preview}"
OUT="${OUT:-/home/user/backups/preview-latest.dump}"
pg_dump -h 127.0.0.1 -p "$PORT" -U postgres -Fc "$DB" -f "$OUT.tmp"
mv "$OUT.tmp" "$OUT"
echo "已保存预览库快照：$OUT"
