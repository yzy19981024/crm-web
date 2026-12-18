"""客户电联辅助系统 - 应用配置。

集中管理路径与可调参数，方便后续维护与修改。
"""
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
DATA_DIR = PROJECT_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
ATTACHMENT_DIR = UPLOAD_DIR / "attachments"
DB_PATH = DATA_DIR / "crm.db"
SCHEMA_PATH = BASE_DIR / "schema.sql"

APP_NAME = "客户电联辅助系统"
APP_VERSION = "1.0.0"

# 会话有效期（天）
SESSION_DAYS = 7
# 上传大小上限（MB）
MAX_UPLOAD_MB = 30

# 每日推荐默认规则（可在管理员界面修改，存入 app_settings）
DEFAULT_RECOMMEND_RULES = {
    "last_contact_days": 30,
    "include_grades": ["A", "B"],
    "daily_limit": 20,
    "include_never_contact": False,
    "exclude_no_phone": True,
    "order": "grade_then_days",  # grade_then_days | days_then_grade
}

GRADE_LABELS = {"A": "高价值", "B": "意向", "C": "普通", "D": "无效/暂停"}
GRADE_ORDER = {"A": 1, "B": 2, "C": 3, "D": 4}
