"""清理「冒烟测试 / 测试」遗留数据（幂等；只动带测试前缀的数据）。

背景：客户删除是软删除（status='deleted'），冒烟测试创建的客户与沟通会留在库里
（界面不可见，但会污染统计与版本签名）。本脚本把测试数据**物理清除**并重算统计。

用法：
    python tools/purge_test_data.py         # 默认 test_data 目录下的 data/crm.db
    CRM_DB=/path/to/crm.db python tools/purge_test_data.py

仅用于开发/测试库；生产库执行前请先备份。
"""
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = Path(os.environ.get("CRM_DB", ROOT / "data" / "crm.db"))
UPLOADS = DB.parent / "uploads"
PATTERN = "%冒烟测试%"

if not DB.exists():
    print(f"数据库不存在：{DB}")
    sys.exit(1)

conn = sqlite3.connect(DB)
conn.execute("PRAGMA foreign_keys=ON")
cur = conn.cursor()

cust_ids = [r[0] for r in cur.execute("SELECT customer_id FROM customers WHERE customer_name LIKE ?", (PATTERN,))]
comm_ids = [r[0] for r in cur.execute("SELECT communication_id FROM communications WHERE content LIKE ?", (PATTERN,))]
todo_ids = [r[0] for r in cur.execute("SELECT todo_id FROM todos WHERE title LIKE ?", (PATTERN,))]
order_ids = [r[0] for r in cur.execute("SELECT order_id FROM order_followups WHERE title LIKE ?", (PATTERN,))]
tag_ids = [r[0] for r in cur.execute("SELECT tag_id FROM tags WHERE name LIKE ?", (PATTERN,))]

# 附件文件先落盘清理，再删记录
att_rows = []
if cust_ids or comm_ids:
    q_cust = ",".join("?" * len(cust_ids)) or "''"
    q_comm = ",".join("?" * len(comm_ids)) or "''"
    att_rows = list(cur.execute(
        f"SELECT attachment_id, stored_path FROM communication_attachments "
        f"WHERE customer_id IN ({q_cust}) OR communication_id IN ({q_comm})",
        (*cust_ids, *comm_ids)))
removed_files = 0
for _aid, rel in att_rows:
    path = (UPLOADS / rel).resolve()
    try:
        path.relative_to(UPLOADS.resolve())
    except ValueError:
        continue  # 防御：不删 uploads 之外的路径
    if path.exists():
        path.unlink()
        removed_files += 1

def del_in(table, column, ids):
    if not ids:
        return 0
    marks = ",".join("?" * len(ids))
    cur.execute(f"DELETE FROM {table} WHERE {column} IN ({marks})", ids)
    return cur.rowcount

affected = set(cust_ids) | {r[0] for r in cur.execute(
    "SELECT DISTINCT customer_id FROM communications WHERE communication_id IN (%s)"
    % (",".join("?" * len(comm_ids)) or "''"), comm_ids)}

del_in("communication_attachments", "communication_id", comm_ids)
del_in("communication_attachments", "customer_id", cust_ids)
del_in("communications", "communication_id", comm_ids)
del_in("customer_tags", "customer_id", cust_ids)
del_in("customers", "customer_id", cust_ids)
del_in("customer_tags", "tag_id", tag_ids)
cur.execute("DELETE FROM tags WHERE name LIKE ?", (PATTERN,))
del_in("todos", "todo_id", todo_ids)
del_in("order_followups", "order_id", order_ids)

# 重算仍然存在的客户统计
recomputed = 0
for cid in affected:
    row = cur.execute(
        "SELECT COUNT(*) AS n, MAX(communication_date) AS last FROM communications WHERE customer_id=?",
        (cid,)).fetchone()
    cur.execute("UPDATE customers SET communication_count=?, last_communication_date=? WHERE customer_id=?",
                (row[0], row[1], cid))
    recomputed += 1

# 分级变更流水 / 推荐快照：清理已不存在客户的孤儿记录（测试客户删除后残留）
orphan_grade = cur.execute(
    "DELETE FROM grade_changes WHERE customer_id NOT IN (SELECT customer_id FROM customers)").rowcount
orphan_snap = cur.execute(
    "DELETE FROM recommend_snapshots WHERE customer_id NOT IN (SELECT customer_id FROM customers)").rowcount

conn.commit()
print(f"库：{DB}")
print(f"清除客户 {len(cust_ids)} 个 / 沟通 {len(comm_ids)} 条 / 待办 {len(todo_ids)} 条 / 订单跟进 {len(order_ids)} 条 / "
      f"标签 {len(tag_ids)} 个 / 附件 {len(att_rows)} 个（删除文件 {removed_files} 个），重算客户 {recomputed} 个，"
      f"清理孤儿分级流水 {orphan_grade} 条 / 孤儿推荐快照 {orphan_snap} 条")
conn.close()
