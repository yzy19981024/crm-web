"""把「订单跟进」的历史数据合并进「待办」，然后删除 order_followups 表。

背景：2026-12-25 订单跟进模块取消（需求变更），功能合并回待办；已有跟进记录不能丢，
需要按原样搬进 todos（保留客户、客户快照、时间、状态、内容、创建人、创建/更新时间）。

幂等：没有 order_followups 表时只打印提示并退出；合并与删表在同一事务里，中断不会重复插入。

用法：
    python tools/merge_orders_into_todos.py            # 默认 data/crm.db
    CRM_DB=/opt/crm_app/data/crm.db python tools/merge_orders_into_todos.py
"""
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = Path(os.environ.get("CRM_DB", ROOT / "data" / "crm.db"))

if not DB.exists():
    print(f"数据库不存在：{DB}")
    sys.exit(1)

conn = sqlite3.connect(DB)
conn.execute("PRAGMA foreign_keys=ON")
cur = conn.cursor()

exists = cur.execute(
    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='order_followups'").fetchone()
if not exists:
    print(f"库：{DB}\n没有 order_followups 表，无需合并。")
    conn.close()
    sys.exit(0)

rows = cur.execute("""
    SELECT title, customer_id, customer_name, customer_unit, customer_phone,
           due_date, status, priority, remark, owner_user_id, created_by,
           created_at, updated_at, done_at
    FROM order_followups
    ORDER BY order_id
""").fetchall()

before = cur.execute("SELECT COUNT(*) FROM todos").fetchone()[0]

try:
    cur.execute("BEGIN")
    for r in rows:
        cur.execute("""
            INSERT INTO todos (title, customer_id, customer_name, customer_unit,
                               customer_phone, due_date, status, priority, remark,
                               owner_user_id, created_by, created_at, updated_at, done_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, r)
    cur.execute("DROP TABLE order_followups")
    conn.commit()
except Exception:
    conn.rollback()
    raise

after = cur.execute("SELECT COUNT(*) FROM todos").fetchone()[0]

print(f"库：{DB}")
print(f"合并订单跟进 {len(rows)} 条 → 待办：{before} → {after} 条；order_followups 表已删除。")
conn.close()
