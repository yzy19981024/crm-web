"""请求级依赖：从 Cookie 会话解析当前登录用户。"""
from fastapi import Depends, HTTPException, Request

from app.database import db, rows


def get_current_user(request: Request):
    token = request.cookies.get("sid")
    if not token:
        raise HTTPException(status_code=401, detail="未登录")
    with db() as conn:
        cur = conn.execute(
            """SELECT u.* FROM sessions s JOIN users u ON u.user_id = s.user_id
               WHERE s.token = ? AND s.expires_at > datetime('now','localtime')""",
            (token,),
        )
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="登录已过期")
    user = dict(row)
    if user.get("status") != "active":
        raise HTTPException(status_code=403, detail="账号已被禁用")
    return user


def require_admin(user=Depends(get_current_user)):
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user


def owner_scope_sql(user, alias="c"):
    """返回 (sql片段, 参数列表)；销售只能看自己的客户，管理员看全部。"""
    if user.get("role") == "admin":
        return "", []
    return f" AND {alias}.owner_user_id = ? ", [user["user_id"]]
