#!/usr/bin/env bash
# 一键启动（macOS / Linux）
set -e
cd "$(dirname "$0")"
if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi
source .venv/bin/activate
pip install -q -r requirements.txt
if [ ! -f "data/crm.db" ]; then
  python seed.py
fi
echo "启动后请访问 http://127.0.0.1:8000  （admin / admin123）"
python run.py
