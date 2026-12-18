#!/usr/bin/env sh
set -e
if [ ! -f data/crm.db ]; then
  if [ -n "$SEED_XLSX" ] && [ -f "$SEED_XLSX" ]; then
    echo "首次启动：从 $SEED_XLSX 导入示例数据"
    python seed.py "$SEED_XLSX" || true
  else
    echo "首次启动：初始化空数据库（管理员 admin/admin123，可登录后手动/导入数据）"
    python -c "from app.database import init_db; init_db()"
  fi
fi
exec "$@"
