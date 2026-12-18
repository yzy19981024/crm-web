"""管理员接口：用户、日志、系统设置。"""
from fastapi import APIRouter, Depends, HTTPException

from app.database import db, log_action
from app.deps import require_admin
from app.security import hash_password

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/users")
def list_users(user=Depends(require_admin)):
    with db() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT user_id,username,display_name,password_plain,role,status,created_at,last_login FROM users ORDER BY user_id").fetchall()]
        counts = {r[0]: r[1] for r in conn.execute("SELECT owner_user_id,COUNT(*) FROM customers WHERE status='active' GROUP BY owner_user_id").fetchall()}
    for r in rows:
        r["customer_count"] = counts.get(r["user_id"], 0)
    return {"items": rows}


@router.post("/users")
def create_user(data: dict, user=Depends(require_admin)):
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    if len(username) < 2 or len(password) < 6:
        raise HTTPException(status_code=400, detail="用户名至少2位，密码至少6位")
    with db() as conn:
        if conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            raise HTTPException(status_code=400, detail="用户名已存在")
        cur = conn.execute("INSERT INTO users(username,password_hash,password_plain,display_name,role) VALUES(?,?,?,?,?)",
                           (username, hash_password(password), password, data.get("display_name") or username,
                            data.get("role") if data.get("role") in ("admin", "sales") else "sales"))
        log_action(conn, user["user_id"], "新增用户", "users", cur.lastrowid, username)
    return {"ok": True}


@router.put("/users/{uid}")
def update_user(uid: int, data: dict, user=Depends(require_admin)):
    with db() as conn:
        row = conn.execute("SELECT * FROM users WHERE user_id=?", (uid,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="用户不存在")
        fields, vals = [], []
        if data.get("username") is not None:
            un = str(data["username"]).strip()
            if len(un) < 2:
                raise HTTPException(status_code=400, detail="用户名至少2位")
            if un != row["username"] and conn.execute("SELECT 1 FROM users WHERE username=?", (un,)).fetchone():
                raise HTTPException(status_code=400, detail="用户名已存在")
            fields.append("username=?"); vals.append(un)
        if data.get("display_name"):
            fields.append("display_name=?"); vals.append(data["display_name"])
        if data.get("role") in ("admin", "sales"):
            fields.append("role=?"); vals.append(data["role"])
        if data.get("status") in ("active", "disabled"):
            fields.append("status=?"); vals.append(data["status"])
        if data.get("password"):
            if len(data["password"]) < 6:
                raise HTTPException(status_code=400, detail="密码至少6位")
            fields.append("password_hash=?"); vals.append(hash_password(data["password"]))
            fields.append("password_plain=?"); vals.append(data["password"])
        if fields:
            conn.execute(f"UPDATE users SET {','.join(fields)} WHERE user_id=?", vals + [uid])
            log_action(conn, user["user_id"], "修改用户", "users", uid, str(list(data.keys())))
    return {"ok": True}


@router.delete("/users/{uid}")
def delete_user(uid: int, user=Depends(require_admin)):
    if uid == user["user_id"]:
        raise HTTPException(status_code=400, detail="不能删除当前登录账号")
    with db() as conn:
        row = conn.execute("SELECT username FROM users WHERE user_id=?", (uid,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="用户不存在")
        # 该用户客户迁移给管理员，避免数据丢失
        conn.execute("UPDATE customers SET owner_user_id=? WHERE owner_user_id=?", (user["user_id"], uid))
        conn.execute("DELETE FROM users WHERE user_id=?", (uid,))
        log_action(conn, user["user_id"], "删除用户", "users", uid, row["username"])
    return {"ok": True}


@router.get("/logs")
def logs(limit: int = 100, user=Depends(require_admin)):
    with db() as conn:
        rows = [dict(r) for r in conn.execute(
            """SELECT l.*,u.display_name,u.username FROM audit_logs l LEFT JOIN users u ON u.user_id=l.user_id
               ORDER BY l.log_id DESC LIMIT ?""", (min(500, limit),)).fetchall()]
    return {"items": rows}
