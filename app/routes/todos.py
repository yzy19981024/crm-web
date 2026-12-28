"""待办事项：新建 / 编辑 / 筛选 / 搜索 / 多选导出。

数据范围：
- 普通账号只能看/改自己名下待办；
- 管理员默认只看自己名下；显式 owner=<user_id> 时只读查看该账号的待办。
"""
import io
from datetime import date, timedelta
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from openpyxl import Workbook

from app.database import db, log_action
from app.deps import get_current_user
from app.routes._util import get_owned_customer, view_user
from app.services.excel_service import _autosize, _write_header

router = APIRouter(prefix="/api", tags=["todos"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

STATUSES = ("waiting", "doing", "done")
STATUS_LABEL = {"waiting": "等待", "doing": "办理中", "done": "已完结"}
# 列表/导出统一排序：未完结（等待/办理中）在前，已完结沉底；同组内按待办时间升序、编号升序
DONE_LAST_SQL = " ORDER BY CASE t.status WHEN 'done' THEN 1 ELSE 0 END, t.due_date, t.todo_id"


def _week_range(today: date):
    monday = today - timedelta(days=today.weekday())
    return monday, monday + timedelta(days=6)


def _scope(today: date, scope: str):
    """按日 / 周 / 月 / 全部 生成 due_date 过滤条件。"""
    if scope == "day":
        return " AND t.due_date = ? ", [today.isoformat()]
    if scope == "week":
        mon, sun = _week_range(today)
        return " AND t.due_date BETWEEN ? AND ? ", [mon.isoformat(), sun.isoformat()]
    if scope == "month":
        return " AND substr(t.due_date,1,7) = ? ", [today.strftime("%Y-%m")]
    return "", []


def _where(user, scope, status, q):
    today = date.today()
    sql = " AND t.owner_user_id = ? "
    args = [user["user_id"]]
    ds, da = _scope(today, scope)
    sql += ds
    args += da
    if status in STATUSES:
        sql += " AND t.status = ? "
        args.append(status)
    q = (q or "").strip()
    if q:
        like = f"%{q}%"
        sql += (" AND (t.title LIKE ? OR t.customer_name LIKE ? OR t.customer_unit LIKE ? OR t.customer_phone LIKE ?)")
        args += [like] * 4
    return sql, args


@router.get("/todos")
def list_todos(scope: str = "all", status: str = "", q: str = "", owner: str = "",
               size: int = 500, user=Depends(get_current_user)):
    size = min(max(1, size), 2000)
    with db() as conn:
        su = view_user(conn, user, owner)
        sql, args = _where(su, scope, status, q)
        items = [dict(r) for r in conn.execute(
            f"""SELECT t.*, c.customer_unit AS live_unit, c.phone_raw AS live_phone, c.communication_count,
                       c.last_communication_date, c.grade
                FROM todos t LEFT JOIN customers c ON c.customer_id=t.customer_id
                WHERE 1=1{sql}
                {DONE_LAST_SQL}
                LIMIT ?""", args + [size]).fetchall()]
        today_iso = date.today().isoformat()
        for it in items:
            it["customer_unit"] = it.get("live_unit") or it.get("customer_unit") or ""
            it["customer_phone"] = it.get("live_phone") or it.get("customer_phone") or ""
            it["status_label"] = STATUS_LABEL.get(it["status"], it["status"])
            due, status = it.get("due_date") or "", it.get("status")
            if status != "done" and due:
                if due < today_iso:
                    it["due_state"] = "overdue"
                elif due == today_iso:
                    it["due_state"] = "today"
                else:
                    it["due_state"] = ""
            else:
                it["due_state"] = ""
            it["overdue"] = it["due_state"] == "overdue"
        counts = {"waiting": 0, "doing": 0, "done": 0, "total": 0}
        for r in conn.execute(
                f"SELECT t.status,COUNT(*) n FROM todos t WHERE 1=1{sql} GROUP BY t.status", args).fetchall():
            counts[r[0]] = r[1]
            counts["total"] += r[1]
        today_scope_sql, today_args = _where(su, "day", "", "")
        today_n = conn.execute(f"SELECT COUNT(*) c FROM todos t WHERE 1=1{today_scope_sql}", today_args).fetchone()["c"]
        # 到期提醒：待办时间已到（今天或更早）且尚未完结，主菜单红点用这个数
        due_sql = (" AND t.owner_user_id = ? AND t.status <> 'done' "
                   "AND t.due_date IS NOT NULL AND t.due_date <> '' AND t.due_date <= ? ")
        due_n = conn.execute(f"SELECT COUNT(*) c FROM todos t WHERE 1=1{due_sql}",
                             [su["user_id"], today_iso]).fetchone()["c"]
        overdue_sql = due_sql.replace("<= ?", "< ?")
        overdue_n = conn.execute(f"SELECT COUNT(*) c FROM todos t WHERE 1=1{overdue_sql}",
                                 [su["user_id"], today_iso]).fetchone()["c"]
    return {"items": items, "counts": counts, "today_count": today_n,
            "due_count": due_n, "overdue_count": overdue_n,
            "scope_user": su.get("display_name") or su.get("username"),
            "readonly": bool(su.get("readonly")), "today": date.today().isoformat()}


def _validate(data):
    todo_title = (data.get("todo_title") or "").strip()[:60] or None
    title = (data.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="待办事项内容必填")
    due = (data.get("due_date") or "").strip() or date.today().isoformat()
    status = data.get("status") if data.get("status") in STATUSES else "waiting"
    prio = 0
    try:
        prio = int(data.get("priority") or 0)
    except Exception:
        prio = 0
    return todo_title, title, due, status, prio


@router.post("/todos")
def create_todo(data: dict, owner: str = "", user=Depends(get_current_user)):
    todo_title, title, due, status, prio = _validate(data)
    with db() as conn:
        su = view_user(conn, user, owner)
        cid = (data.get("customer_id") or "").strip() or None
        cname, cunit, cphone = (data.get("customer_name") or "").strip() or None, "", ""
        if cid:
            cust = get_owned_customer(conn, su, cid)
            cname = cust.get("customer_name") or cname
            cunit = cust.get("customer_unit") or ""
            cphone = cust.get("phone_raw") or ""
        cur = conn.execute(
            """INSERT INTO todos(todo_title,title,customer_id,customer_name,customer_unit,customer_phone,due_date,status,
                                 priority,remark,owner_user_id,created_by)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (todo_title, title, cid, cname, cunit, cphone, due, status, prio, (data.get("remark") or "").strip() or None,
             su["user_id"], user["user_id"]))
        log_action(conn, user["user_id"], "新增待办", "todos", cur.lastrowid, title)
    return {"ok": True, "todo_id": cur.lastrowid}


@router.put("/todos/{todo_id}")
def update_todo(todo_id: int, data: dict, owner: str = "", user=Depends(get_current_user)):
    with db() as conn:
        su = view_user(conn, user, owner)
        row = conn.execute("SELECT * FROM todos WHERE todo_id=? AND owner_user_id=?",
                           (todo_id, su["user_id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="待办不存在")
        todo = dict(row)
        fields, vals = [], []
        if "todo_title" in data:
            fields.append("todo_title=?"); vals.append((data.get("todo_title") or "").strip()[:60] or None)
        if "title" in data:
            title = (data.get("title") or "").strip()
            if not title:
                raise HTTPException(status_code=400, detail="待办事项内容必填")
            fields.append("title=?"); vals.append(title)
        if "due_date" in data and (data.get("due_date") or "").strip():
            fields.append("due_date=?"); vals.append(data["due_date"].strip())
        if "status" in data and data["status"] in STATUSES:
            fields.append("status=?"); vals.append(data["status"])
            fields.append("done_at=?"); vals.append(
                __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M:%S") if data["status"] == "done" else None)
        if "priority" in data:
            try:
                fields.append("priority=?"); vals.append(int(data.get("priority") or 0))
            except Exception:
                pass
        if "remark" in data:
            fields.append("remark=?"); vals.append((data.get("remark") or "").strip() or None)
        if "customer_id" in data:
            cid = (data.get("customer_id") or "").strip() or None
            cname, cunit, cphone = None, "", ""
            if cid:
                cust = get_owned_customer(conn, su, cid)
                cname = cust.get("customer_name")
                cunit = cust.get("customer_unit") or ""
                cphone = cust.get("phone_raw") or ""
            fields += ["customer_id=?", "customer_name=?", "customer_unit=?", "customer_phone=?"]
            vals += [cid, cname, cunit, cphone]
        if not fields:
            return {"ok": True}
        fields.append("updated_at=datetime('now','localtime')")
        conn.execute(f"UPDATE todos SET {','.join(fields)} WHERE todo_id=?", vals + [todo_id])
        log_action(conn, user["user_id"], "修改待办", "todos", todo_id, str(list(data.keys())))
    return {"ok": True}


@router.delete("/todos/{todo_id}")
def delete_todo(todo_id: int, owner: str = "", user=Depends(get_current_user)):
    with db() as conn:
        su = view_user(conn, user, owner)
        row = conn.execute("SELECT * FROM todos WHERE todo_id=? AND owner_user_id=?",
                           (todo_id, su["user_id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="待办不存在")
        conn.execute("DELETE FROM todos WHERE todo_id=?", (todo_id,))
        log_action(conn, user["user_id"], "删除待办", "todos", todo_id, row["title"])
    return {"ok": True}


@router.post("/todos/bulk")
def bulk_todos(data: dict, owner: str = "", user=Depends(get_current_user)):
    """多选批量操作：设状态 / 删除。"""
    ids = [int(x) for x in (data.get("ids") or []) if str(x).strip().isdigit()]
    if not ids:
        raise HTTPException(status_code=400, detail="请先选择待办")
    action = data.get("action") or ""
    with db() as conn:
        su = view_user(conn, user, owner)
        q = ",".join(["?"] * len(ids))
        owned = [r[0] for r in conn.execute(
            f"SELECT todo_id FROM todos WHERE todo_id IN ({q}) AND owner_user_id=?", ids + [su["user_id"]]).fetchall()]
        if not owned:
            raise HTTPException(status_code=404, detail="待办不存在")
        q2 = ",".join(["?"] * len(owned))
        if action == "delete":
            conn.execute(f"DELETE FROM todos WHERE todo_id IN ({q2})", owned)
        elif action in STATUSES:
            import datetime as _dt
            conn.execute(f"UPDATE todos SET status=?,updated_at=datetime('now','localtime'),done_at=? WHERE todo_id IN ({q2})",
                         [action, _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S") if action == "done" else None] + owned)
        else:
            raise HTTPException(status_code=400, detail="不支持的批量操作")
        log_action(conn, user["user_id"], f"批量{action}", "todos", f"{len(owned)}条", ",".join(map(str, owned)))
    return {"ok": True, "count": len(owned)}


@router.get("/todos/export")
def export_todos(scope: str = "all", status: str = "", q: str = "", ids: str = "", owner: str = "",
                 user=Depends(get_current_user)):
    """导出待办表格：支持按筛选条件导出，或只导出勾选的多条（ids 逗号分隔）。"""
    with db() as conn:
        su = view_user(conn, user, owner)
        if ids.strip():
            id_list = [x.strip() for x in ids.split(",") if x.strip().isdigit()]
            id_list = [int(x) for x in id_list]
            if not id_list:
                raise HTTPException(status_code=400, detail="没有可导出的已选待办")
            iq = ",".join(["?"] * len(id_list))
            items = [dict(r) for r in conn.execute(
                f"""SELECT t.*, c.customer_unit live_unit, c.phone_raw live_phone FROM todos t
                    LEFT JOIN customers c ON c.customer_id=t.customer_id
                    WHERE t.todo_id IN ({iq}) AND t.owner_user_id=?{DONE_LAST_SQL}""",
                id_list + [su["user_id"]]).fetchall()]
        else:
            sql, args = _where(su, scope, status, q)
            items = [dict(r) for r in conn.execute(
                f"""SELECT t.*, c.customer_unit live_unit, c.phone_raw live_phone FROM todos t
                    LEFT JOIN customers c ON c.customer_id=t.customer_id
                    WHERE 1=1{sql}{DONE_LAST_SQL}""", args).fetchall()]
    wb = Workbook(); ws = wb.active; ws.title = "待办清单"
    today_iso = date.today().isoformat()
    cols = ["序号", "客户名称", "客户单位", "客户联系方式", "待办标题", "新建时间", "待办时间",
            "到期提示", "办理状态", "待办事项内容"]
    _write_header(ws, cols)
    for i, t in enumerate(items, start=1):
        due = t.get("due_date") or ""
        if t.get("status") != "done" and due:
            if due < today_iso:
                due_tip = "逾期"
            elif due == today_iso:
                due_tip = "今天到期"
            else:
                due_tip = ""
        else:
            due_tip = ""
        ws.append([i, t.get("customer_name") or "", t.get("live_unit") or t.get("customer_unit") or "",
                   t.get("live_phone") or t.get("customer_phone") or "", t.get("todo_title") or "",
                   t.get("created_at") or "", due, due_tip,
                   STATUS_LABEL.get(t.get("status"), t.get("status")), t.get("title") or ""])
    _autosize(ws)
    buf = io.BytesIO(); wb.save(buf)
    name = f"待办清单_{date.today().isoformat()}.xlsx"
    return Response(buf.getvalue(), media_type=XLSX,
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name)})
