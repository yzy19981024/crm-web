"""路由公共工具。"""
from fastapi import HTTPException


def get_owned_customer(conn, user, customer_id):
    row = conn.execute("SELECT * FROM customers WHERE customer_id=?", (customer_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="客户不存在")
    cust = dict(row)
    if user.get("role") != "admin" and cust.get("owner_user_id") != user["user_id"]:
        # 不属于当前账号的客户统一按「不存在」处理，避免泄露其他账户的数据
        raise HTTPException(status_code=404, detail="客户不存在")
    return cust


def can_edit(cust, user):
    return user.get("role") == "admin" or cust.get("owner_user_id") == user["user_id"]
