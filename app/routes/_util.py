"""路由公共工具。"""
from fastapi import HTTPException


def view_user(conn, user, owner=""):
    """数据范围解析：管理员默认「仅自己」，显式传 owner=<user_id> 时切换到该账号（只读视图）。

    - 普通账号：忽略 owner，始终只看自己；
    - 管理员不带 owner（或 owner=self/0）：按普通账号返回，只统计自己名下数据；
    - 管理员带 owner=<user_id>：返回该账号的合成用户字典（role=sales + readonly），
      下游 query_customers / _scope / compute / 导出全部自动按该账号过滤。
    """
    if user.get("role") != "admin":
        return user
    owner = str(owner or "").strip()
    if owner in ("", "0", "self"):
        return {"user_id": user["user_id"], "role": "sales", "username": user.get("username"),
                "display_name": user.get("display_name"), "self_scope": True}
    try:
        uid = int(owner)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="数据范围参数不正确")
    if uid == user["user_id"]:
        return {"user_id": user["user_id"], "role": "sales", "username": user.get("username"),
                "display_name": user.get("display_name"), "self_scope": True}
    row = conn.execute("SELECT user_id,username,display_name FROM users WHERE user_id=?", (uid,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="账号不存在")
    return {"user_id": row["user_id"], "role": "sales", "username": row["username"],
            "display_name": row["display_name"], "readonly": True}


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
