"""数据库连接与初始化。"""
import sqlite3
from contextlib import contextmanager

from app.config import DATA_DIR, UPLOAD_DIR, DB_PATH, SCHEMA_PATH


DEFAULT_TAGS = ["已加微信", "有故障", "已成交"]


def connect():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with db() as conn:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        cols = [r[1] for r in conn.execute("PRAGMA table_info(users)")]
        if "password_plain" not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN password_plain TEXT")
        # 回填已知初始账号的明文（仅在为空时）
        conn.execute("UPDATE users SET password_plain='Crm@2026!Init' WHERE username='admin' AND (password_plain IS NULL OR password_plain='')")
        conn.execute("UPDATE users SET password_plain='sales123' WHERE username LIKE 'sales%' AND (password_plain IS NULL OR password_plain='')")
        ccols = [r[1] for r in conn.execute("PRAGMA table_info(customers)")]
        if "other_info" not in ccols:
            conn.execute("ALTER TABLE customers ADD COLUMN other_info TEXT")
        if conn.execute("SELECT COUNT(*) FROM tags").fetchone()[0] == 0:
            for i, nm in enumerate(DEFAULT_TAGS, start=1):
                conn.execute("INSERT OR IGNORE INTO tags(name,sort_order) VALUES(?,?)", (nm, i))


def rows(cur):
    return [dict(r) for r in cur.fetchall()]


def log_action(conn, user_id, action, target_table=None, target_id=None, detail=None):
    conn.execute(
        "INSERT INTO audit_logs(user_id,action,target_table,target_id,detail) VALUES(?,?,?,?,?)",
        (user_id, action, target_table, None if target_id is None else str(target_id), detail),
    )
