"""初始化演示数据：创建账号 + 导入源 Excel + 按销售分配部分客户用于演示数据隔离。

用法：python seed.py [源Excel路径]
"""
import os
import sys

from app.config import DEFAULT_RECOMMEND_RULES
from app.database import db, init_db
from app.security import hash_password

DEFAULT_SRC = os.environ.get("SEED_XLSX", "/Users/yzy/Downloads/客户CRM_三表合并与数据整理.xlsx")


def ensure_users():
    users = [
        ("admin", "admin123", "系统管理员", "admin"),
        ("sales01", "sales123", "张伟（销售）", "sales"),
        ("sales02", "sales123", "李娜（销售）", "sales"),
    ]
    with db() as conn:
        for username, pw, name, role in users:
            if not conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
                conn.execute("INSERT INTO users(username,password_hash,display_name,role) VALUES(?,?,?,?)",
                             (username, hash_password(pw), name, role))


POS_KW = ["加微信", "采购", "报价", "感兴趣", "考虑", "挺好", "需要", "需求", "已发", "回访", "熟悉"]
NEG_KW = ["挂断", "无人接听", "空号", "停机", "借调", "没有需要", "不需要", "暂不需要"]


def _assign_demo_grades(conn):
    """源表无分级字段；为演示按沟通内容做启发式分级（真实系统由人工设置）。"""
    def grade_of(contents):
        text = " ".join(contents)
        pos = sum(1 for k in POS_KW if k in text)
        neg = sum(1 for k in NEG_KW if k in text)
        n = len(contents)
        if pos >= 1 and n >= 3:
            return "A"
        if pos >= 1:
            return "B"
        if n >= 2 and neg >= 1 and pos == 0:
            return "D"
        return "C"

    custs = conn.execute("SELECT customer_id FROM customers").fetchall()
    for r in custs:
        cs = [x[0] or "" for x in conn.execute(
            "SELECT content FROM communications WHERE customer_id=?", (r["customer_id"],)).fetchall()]
        g = grade_of(cs)
        conn.execute("UPDATE customers SET grade=?, grade_updated_at=datetime('now','localtime') WHERE customer_id=?",
                     (g, r["customer_id"]))
    conn.execute("UPDATE communications SET grade_after=(SELECT grade FROM customers c WHERE c.customer_id=communications.customer_id)")
    dist = conn.execute("SELECT grade,COUNT(*) FROM customers GROUP BY grade ORDER BY grade").fetchall()
    print("演示分级分布:", [(x[0], x[1]) for x in dist])


def main():
    init_db()
    ensure_users()
    with db() as conn:
        if conn.execute("SELECT COUNT(*) c FROM customers").fetchone()["c"] > 0:
            print("数据库已有客户数据，跳过导入。")
            return
        admin = conn.execute("SELECT * FROM users WHERE username='admin'").fetchone()
        admin = dict(admin)
    src = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SRC
    if not os.path.exists(src):
        print("源文件不存在：", src); return
    from app.services import excel_service
    print("正在导入", src)
    res = excel_service.import_file(admin, os.path.basename(src), open(src, "rb").read(), "two_sheet")
    print("导入完成:", res)

    # 演示用：把部分客户分配给销售，体现“仅见自己客户”
    with db() as conn:
        _assign_demo_grades(conn)
        s1 = conn.execute("SELECT user_id FROM users WHERE username='sales01'").fetchone()["user_id"]
        s2 = conn.execute("SELECT user_id FROM users WHERE username='sales02'").fetchone()["user_id"]
        conn.execute("UPDATE customers SET owner_user_id=? WHERE province='山东'", (s1,))
        rows = conn.execute("SELECT customer_id FROM customers WHERE province<>'山东' OR province IS NULL ORDER BY customer_id LIMIT 150").fetchall()
        for r in rows:
            conn.execute("UPDATE customers SET owner_user_id=? WHERE customer_id=?", (s2, r["customer_id"]))
        conn.execute("UPDATE communications SET created_by=(SELECT owner_user_id FROM customers c WHERE c.customer_id=communications.customer_id)")
        counts = conn.execute("SELECT owner_user_id,COUNT(*) FROM customers GROUP BY owner_user_id").fetchall()
        print("客户归属分布:", [(r[0], r[1]) for r in counts])
    print("完成。管理员 admin/admin123，销售 sales01/sales123、sales02/sales123")


if __name__ == "__main__":
    main()
