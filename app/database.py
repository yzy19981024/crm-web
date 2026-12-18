"""数据库连接与初始化。"""
import sqlite3
from contextlib import contextmanager

from app.config import DATA_DIR, UPLOAD_DIR, DB_PATH, SCHEMA_PATH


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


def rows(cur):
    return [dict(r) for r in cur.fetchall()]


def log_action(conn, user_id, action, target_table=None, target_id=None, detail=None):
    conn.execute(
        "INSERT INTO audit_logs(user_id,action,target_table,target_id,detail) VALUES(?,?,?,?,?)",
        (user_id, action, target_table, None if target_id is None else str(target_id), detail),
    )
