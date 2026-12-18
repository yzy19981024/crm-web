#!/usr/bin/env bash
# 每日自动备份：SQLite 一致性快照 + 附件，保留最近 14 份。
# 由 cron 调用：0 2 * * * /opt/crm_app/scripts/backup.sh >> /opt/crm_app/backups/backup.log 2>&1
set -e
APP_DIR="${CRON_APP_DIR:-/opt/crm_app}"
BK="$APP_DIR/backups"
V="${CRON_PY:-/opt/bj261211-web/.venv/bin/python3.11}"
mkdir -p "$BK"
TS=$(date +%Y%m%d_%H%M%S)
TAR="$BK/crm_backup_$TS.tar.gz"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

# 1) 一致性拷贝 SQLite
if [ -f "$APP_DIR/data/crm.db" ]; then
  "$V" - "$APP_DIR/data/crm.db" "$TMP/crm.db" <<'PY'
import sqlite3, sys
s = sqlite3.connect(sys.argv[1]); d = sqlite3.connect(sys.argv[2]); s.backup(d); d.close(); s.close()
PY
fi
# 2) 附件
[ -d "$APP_DIR/data/uploads" ] && cp -a "$APP_DIR/data/uploads" "$TMP/uploads"

# 3) 打包
tar czf "$TAR" -C "$TMP" crm.db uploads 2>/dev/null || tar czf "$TAR" -C "$TMP" crm.db

# 4) 保留最近 14 份
ls -1t "$BK"/crm_backup_*.tar.gz 2>/dev/null | tail -n +15 | xargs -r rm -f

echo "[$(date '+%F %T')] backup -> $TAR ($(du -h "$TAR" | cut -f1))"
