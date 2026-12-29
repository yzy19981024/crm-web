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
        tcols = [r[1] for r in conn.execute("PRAGMA table_info(todos)")]
        if "todo_title" not in tcols:
            conn.execute("ALTER TABLE todos ADD COLUMN todo_title TEXT")
        ccols = [r[1] for r in conn.execute("PRAGMA table_info(customers)")]
        if "other_info" not in ccols:
            conn.execute("ALTER TABLE customers ADD COLUMN other_info TEXT")
        # 销售明细新增：订单归属 + 物流单号；老数据按「账号+客户」自动补建订单，避免明细无订单可用
        scols = [r[1] for r in conn.execute("PRAGMA table_info(sales_details)")]
        if "order_id" not in scols:
            conn.execute("ALTER TABLE sales_details ADD COLUMN order_id INTEGER")
        if "tracking_number" not in scols:
            conn.execute("ALTER TABLE sales_details ADD COLUMN tracking_number TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sales_order ON sales_details(order_id)")
        orphans = conn.execute(
            """SELECT owner_user_id, customer_id, customer_name FROM sales_details
               WHERE order_id IS NULL
               GROUP BY owner_user_id, customer_id, customer_name""").fetchall()
        if orphans:
            from app.services.sales_service import next_order_no
            for r in orphans:
                cur = conn.execute(
                    "INSERT INTO sales_orders(owner_user_id,customer_id,order_no) VALUES(?,?,?)",
                    (r["owner_user_id"], r["customer_id"], next_order_no(conn, r["owner_user_id"])))
                conn.execute(
                    """UPDATE sales_details SET order_id=?
                       WHERE order_id IS NULL AND owner_user_id=? AND COALESCE(customer_id,'')=COALESCE(?,'')""",
                    (cur.lastrowid, r["owner_user_id"], r["customer_id"]))
        if conn.execute("SELECT COUNT(*) FROM tags").fetchone()[0] == 0:
            for i, nm in enumerate(DEFAULT_TAGS, start=1):
                conn.execute("INSERT OR IGNORE INTO tags(name,sort_order) VALUES(?,?)", (nm, i))
        # 分级变更流水一次性回填：历史数据只有 customers.grade_updated_at，没有旧值记录，
        # 这里按「默认 C 级 → 当前分级」补一条流水，让报表当日/当月「+n」能看到最近的变化。
        if not conn.execute("SELECT 1 FROM app_settings WHERE setting_key='grade_changes_backfilled'").fetchone():
            conn.execute(
                """INSERT INTO grade_changes(customer_id,old_grade,new_grade,changed_by,source,changed_at)
                   SELECT c.customer_id,'C',c.grade,c.owner_user_id,'历史回填',c.grade_updated_at
                   FROM customers c WHERE c.status='active' AND c.grade_updated_at IS NOT NULL AND c.grade<>'C'
                     AND NOT EXISTS(SELECT 1 FROM grade_changes g WHERE g.customer_id=c.customer_id)""")
            conn.execute(
                "INSERT OR REPLACE INTO app_settings(setting_key,setting_value) VALUES('grade_changes_backfilled','1')")


def rows(cur):
    return [dict(r) for r in cur.fetchall()]


def log_action(conn, user_id, action, target_table=None, target_id=None, detail=None):
    conn.execute(
        "INSERT INTO audit_logs(user_id,action,target_table,target_id,detail) VALUES(?,?,?,?,?)",
        (user_id, action, target_table, None if target_id is None else str(target_id), detail),
    )
