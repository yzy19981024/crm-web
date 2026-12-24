#!/usr/bin/env bash
# 从本地源码同步到生产服务器并重启（幂等，可重复执行）。
# 用法：
#   scripts/deploy.sh              # 先备份生产库，再同步并重启
#   SKIP_BACKUP=1 scripts/deploy.sh  # 跳过备份（仅改文档/前端资源时）
# 依赖：本机 ssh 私钥 ~/.ssh/crm_deploy（服务器只授权该 key）。
set -uo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
KEY="${CRM_SSH_KEY:-$HOME/.ssh/crm_deploy}"
HOST="${CRM_HOST:-cheap-host1.cheapyun.com}"
PORT="${CRM_PORT:-17048}"
REMOTE="${CRM_REMOTE:-/opt/crm_app}"
V="${CRM_VENV_PY:-/opt/bj261211-web/.venv/bin/python3.11}"
SSH="ssh -o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=accept-new -i $KEY -p $PORT"

r() { for i in 1 2 3; do $SSH root@"$HOST" "$@" && return 0; echo "[ssh 限流重试 $i]" >&2; sleep 12; done; return 1; }

if [ "${SKIP_BACKUP:-0}" != "1" ]; then
  echo "== 1/3 备份生产库 =="
  r "mkdir -p $REMOTE/backups && $V -c \"
import sqlite3, datetime
s = sqlite3.connect('$REMOTE/data/crm.db')
d = sqlite3.connect(f'$REMOTE/backups/crm_{datetime.datetime.now():%Y-%m-%d_%H%M}.db')
s.backup(d); d.close(); s.close(); print('backup ok')\"" || { echo "备份失败，已中止"; exit 1; }
fi

echo "== 2/3 同步代码 =="
for d in app static templates tools tests docs screenshots; do
  [ -d "$SRC/$d" ] || continue
  rsync -az --delete --exclude '__pycache__' --exclude '.git' -e "$SSH" "$SRC/$d/" root@"$HOST":"$REMOTE/$d/" || exit 1
done
for f in run.py requirements.txt README.md AGENTS.md; do
  [ -f "$SRC/$f" ] && rsync -az -e "$SSH" "$SRC/$f" root@"$HOST":"$REMOTE/" || true
done
[ -d "$SRC/scripts" ] && rsync -az --exclude '__pycache__' -e "$SSH" "$SRC/scripts/" root@"$HOST":"$REMOTE/scripts/" || true

echo "== 3/3 重启并验证 =="
r "systemctl restart crm-web && sleep 2 && systemctl is-active crm-web && \
   curl -s -o /dev/null -w 'login=%{http_code} ' http://127.0.0.1:8010/login && \
   grep -o 'v=2026[0-9]*' $REMOTE/templates/app.html | sort -u | tr '\n' ' '"
echo
echo "部署完成。验证清单：curl /login=200、页面版本号、关键接口、journalctl -u crm-web -n 50"
