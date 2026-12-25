"""客户电联辅助系统 - 应用入口。"""
import logging

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.config import APP_NAME, APP_VERSION, DEFAULT_RECOMMEND_RULES, PROJECT_DIR
from app.database import db, init_db
from app.routes import admin, attachments, auth, backup, customers, dashboard, exports, imports, recommend, reports, tags, todos
from app.selfcheck import check_package, check_routes, format_issues

logger = logging.getLogger("uvicorn.error")  # 与 uvicorn 同一条日志通道，startup 日志可见

app = FastAPI(title=APP_NAME, version=APP_VERSION)
app.mount("/static", StaticFiles(directory=str(PROJECT_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(PROJECT_DIR / "templates"))

for r in (auth, customers, dashboard, recommend, imports, admin, attachments, exports, reports, backup, tags, todos):
    app.include_router(r.router)
app.include_router(todos.orders_router)


def _session_user(request: Request):
    token = request.cookies.get("sid")
    if not token:
        return None
    with db() as conn:
        row = conn.execute(
            """SELECT u.* FROM sessions s JOIN users u ON u.user_id=s.user_id
               WHERE s.token=? AND s.expires_at > datetime('now','localtime')""", (token,)).fetchone()
    if not row or row["status"] != "active":
        return None
    return {k: row[k] for k in ("user_id", "username", "display_name", "role")}


@app.middleware("http")
async def _readonly_guard(request: Request, call_next):
    """管理员「查看其他账号」= 只读视图：写接口一律不允许带 owner 参数。"""
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        owner = (request.query_params.get("owner") or "").strip()
        if owner not in ("", "0", "self"):
            return JSONResponse({"detail": "只读视图：不能修改其他账号的数据"}, status_code=403)
    return await call_next(request)


@app.on_event("startup")
def _startup():
    # 启动自检（详见 docs/ENGINEERING.md）：漏 import / 未定义名 / 路由重复等问题在此拦截，
    # 不让「能启动、一请求就 500」的代码上线。
    issues = check_package() + check_routes(app)
    if issues:
        logger.error("启动自检失败：\n%s", format_issues(issues))
        raise RuntimeError("启动自检失败：" + format_issues(issues))
    logger.info("启动自检通过：未定义全局名 0 / 路由完整（app/selfcheck.py）")
    init_db()
    with db() as conn:
        if not conn.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
            from app.security import hash_password
            conn.execute("INSERT INTO users(username,password_hash,display_name,role) VALUES('admin',?,?, 'admin')",
                         (hash_password("admin123"), "系统管理员"))
        if not conn.execute("SELECT 1 FROM app_settings WHERE setting_key='recommend.rules'").fetchone():
            import json
            conn.execute("INSERT INTO app_settings(setting_key,setting_value) VALUES('recommend.rules',?)",
                         (json.dumps(DEFAULT_RECOMMEND_RULES, ensure_ascii=False),))


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if _session_user(request):
        return RedirectResponse("/", status_code=302)
    return templates.TemplateResponse(request, "login.html", {"app_name": APP_NAME})


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    user = _session_user(request)
    if not user:
        return RedirectResponse("/login", status_code=302)
    return templates.TemplateResponse(request, "app.html", {"user": user, "app_name": APP_NAME})


@app.get("/api/health")
def health():
    return {"ok": True, "app": APP_NAME, "version": APP_VERSION}
