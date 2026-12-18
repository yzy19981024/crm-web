"""登录 / 注册 / 会话。"""
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from app.database import db, log_action
from app.deps import get_current_user
from app.security import hash_password, new_token, session_expiry, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    username: str
    password: str


class RegisterIn(BaseModel):
    username: str
    password: str
    display_name: str = ""


def _public(u):
    return {"user_id": u["user_id"], "username": u["username"], "display_name": u["display_name"],
            "role": u["role"], "status": u["status"]}


def _issue_cookie(resp: Response, conn, user_id):
    token = new_token()
    conn.execute("INSERT INTO sessions(token,user_id,expires_at) VALUES(?,?,?)", (token, user_id, session_expiry()))
    resp.set_cookie("sid", token, httponly=True, samesite="lax", max_age=7 * 86400)


@router.post("/login")
def login(data: LoginIn, resp: Response):
    with db() as conn:
        row = conn.execute("SELECT * FROM users WHERE username=?", (data.username.strip(),)).fetchone()
        if not row or not verify_password(data.password, row["password_hash"]):
            raise HTTPException(status_code=400, detail="用户名或密码错误")
        if row["status"] != "active":
            raise HTTPException(status_code=403, detail="账号已被禁用")
        conn.execute("UPDATE users SET last_login=datetime('now','localtime') WHERE user_id=?", (row["user_id"],))
        _issue_cookie(resp, conn, row["user_id"])
        log_action(conn, row["user_id"], "登录", "users", row["user_id"], "登录成功")
        return {"ok": True, "user": _public(dict(row))}


@router.post("/register")
def register(data: RegisterIn, resp: Response):
    username = data.username.strip()
    if len(username) < 2 or len(data.password) < 6:
        raise HTTPException(status_code=400, detail="用户名至少2位，密码至少6位")
    with db() as conn:
        if conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            raise HTTPException(status_code=400, detail="用户名已存在")
        cur = conn.execute(
            "INSERT INTO users(username,password_hash,password_plain,display_name,role) VALUES(?,?,?,?, 'sales')",
            (username, hash_password(data.password), data.password, data.display_name.strip() or username),
        )
        uid = cur.lastrowid
        _issue_cookie(resp, conn, uid)
        log_action(conn, uid, "注册", "users", uid, "新用户注册")
        row = conn.execute("SELECT * FROM users WHERE user_id=?", (uid,)).fetchone()
        return {"ok": True, "user": _public(dict(row))}


@router.post("/logout")
def logout(resp: Response, user=Depends(get_current_user)):
    with db() as conn:
        conn.execute("DELETE FROM sessions WHERE user_id=?", (user["user_id"],))
    resp.delete_cookie("sid")
    return {"ok": True}


@router.get("/me")
def me(user=Depends(get_current_user)):
    return {"user": _public(user)}
