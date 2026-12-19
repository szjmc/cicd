#!/usr/bin/env bash
# CrossBorder AI Hub · 备份脚本（PostgreSQL + 对象/附件目录）
#
# 用法：
#   ./scripts/backup.sh                      # 正常备份到 ./backups/<时间戳>/
#   ./scripts/backup.sh --dry-run            # 只打印将要执行的命令，不落盘（无 PG 环境自检用）
#   BACKUP_DIR=/data/backups ./scripts/backup.sh
#
# 设计约定：
#   * 数据库用 pg_dump 的自定义格式（-Fc），可直接 pg_restore -j 并行恢复；
#   * 附件目录（MinIO 未启用时的本地兜底 uploads/）整体 tar.gz，校验 sha256；
#   * 保留最近 KEEP_DAYS 天，超期自动清理；退出码非 0 表示有步骤失败。
#   * 需要 docker compose 环境（默认经 `docker compose exec -T db` 执行 pg_dump），
#     也可用 PG_HOST/PG_USER/PG_PASSWORD/PG_DB 直连本机 psql 客户端。
set -uo pipefail

STAMP=$(date +%Y%m%d-%H%M%S)
BACKUP_DIR=${BACKUP_DIR:-./backups}
KEEP_DAYS=${KEEP_DAYS:-14}
PG_USER=${POSTGRES_USER:-crossborder}
PG_DB=${POSTGRES_DB:-crossborder}
SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
UPLOADS_DIR=${UPLOADS_DIR:-$SCRIPT_DIR/../uploads}
DRY_RUN=0

for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    -h|--help) sed -n '1,20p' "$0"; exit 0 ;;
    *) echo "未知参数: $arg" >&2; exit 2 ;;
  esac
done

TARGET="$BACKUP_DIR/$STAMP"
errors=0

run() {
  if [ "$DRY_RUN" = "1" ]; then
    echo "[dry-run] $*"
  else
    echo "+ $*"
    if ! "$@"; then
      echo "!! 失败: $*" >&2
      errors=$((errors + 1))
      return 1
    fi
  fi
  return 0
}

echo "== 备份开始 $STAMP → $TARGET"
[ "$DRY_RUN" = "1" ] || mkdir -p "$TARGET"

# ---- 1) 数据库 ------------------------------------------------------------
if command -v docker >/dev/null 2>&1 && docker compose ps db >/dev/null 2>&1; then
  # 说明：-Fc 自定义格式、-T 关闭伪 TTY，重定向到宿主文件
  run bash -c "docker compose exec -T db pg_dump -U '$PG_USER' -d '$PG_DB' -Fc > '$TARGET/db.dump'"
else
  run pg_dump -U "$PG_USER" -d "$PG_DB" -Fc -f "$TARGET/db.dump"
fi

# ---- 2) 附件目录 ----------------------------------------------------------
if [ -d "$UPLOADS_DIR" ]; then
  run tar -czf "$TARGET/uploads.tar.gz" -C "$(dirname "$UPLOADS_DIR")" "$(basename "$UPLOADS_DIR")"
else
  echo "-- 跳过附件目录（$UPLOADS_DIR 不存在；生产用 MinIO 时应改做 bucket 镜像/版本化）"
fi

# ---- 3) 校验和 + 清单 -----------------------------------------------------
if [ "$DRY_RUN" = "1" ]; then
  echo "[dry-run] (cd $TARGET && sha256sum ./* > SHA256SUMS)"
else
  ( cd "$TARGET" && sha256sum ./* > SHA256SUMS 2>/dev/null )
  {
    echo "stamp=$STAMP"
    echo "pg_user=$PG_USER"
    echo "pg_db=$PG_DB"
    echo "alembic_head=$(cd "$(dirname "$0")/.." && python -m alembic current 2>/dev/null | tail -1)"
  } > "$TARGET/MANIFEST.txt"
  echo "== 产物："; ls -lh "$TARGET"
fi

# ---- 4) 清理过期备份 ------------------------------------------------------
if [ -d "$BACKUP_DIR" ]; then
  run find "$BACKUP_DIR" -maxdepth 1 -type d -name '20*' -mtime "+$KEEP_DAYS" -exec rm -rf {} +
fi

if [ "$errors" -gt 0 ]; then
  echo "== 备份完成，但有 $errors 个步骤失败" >&2
  exit 1
fi
echo "== 备份完成：$TARGET"
