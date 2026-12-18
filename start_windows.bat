@echo off
chcp 65001 >nul
cd /d %~dp0
if not exist .venv (
  python -m venv .venv
)
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt
if not exist data\crm.db (
  python seed.py
)
echo 启动后请访问 http://127.0.0.1:8000  （admin / admin123）
python run.py
