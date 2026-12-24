"""标签：列表 / 新增 / 删除 / 客户标签设置。"""
from fastapi import APIRouter, Depends, HTTPException

from app.database import db, log_action
from app.deps import get_current_user, require_admin
from app.routes._util import get_owned_customer, view_user

router = APIRouter(prefix="/api", tags=["tags"])


def tags_of(conn, customer_id):
    return [dict(r) for r in conn.execute(
        """SELECT t.tag_id,t.name FROM customer_tags ct JOIN tags t ON t.tag_id=ct.tag_id
           WHERE ct.customer_id=? ORDER BY t.sort_order,t.tag_id""", (customer_id,)).fetchall()]


@router.get("/tags")
def list_tags(owner: str = "", user=Depends(get_current_user)):
    """标签定义是全局共享的；「使用次数」只统计当前数据范围内可见的客户。"""
    with db() as conn:
        su = view_user(conn, user, owner)
        sw, sa = " AND c.owner_user_id = ? ", [su["user_id"]]
        items = [dict(r) for r in conn.execute(
            f"""SELECT t.tag_id,t.name,t.sort_order,
                       (SELECT COUNT(*) FROM customer_tags ct JOIN customers c ON c.customer_id=ct.customer_id
                         WHERE ct.tag_id=t.tag_id{sw}) AS usage
                FROM tags t ORDER BY t.sort_order,t.tag_id""", sa).fetchall()]
    return {"items": items}


@router.post("/tags")
def create_tag(data: dict, user=Depends(require_admin)):
    name = (data.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="标签名不能为空")
    with db() as conn:
        if conn.execute("SELECT 1 FROM tags WHERE name=?", (name,)).fetchone():
            raise HTTPException(status_code=400, detail="标签已存在")
        mx = conn.execute("SELECT COALESCE(MAX(sort_order),0) m FROM tags").fetchone()["m"]
        cur = conn.execute("INSERT INTO tags(name,sort_order) VALUES(?,?)", (name, mx + 1))
        log_action(conn, user["user_id"], "新增标签", "tags", cur.lastrowid, name)
    return {"ok": True, "tag_id": cur.lastrowid}


@router.delete("/tags/{tag_id}")
def delete_tag(tag_id: int, user=Depends(require_admin)):
    with db() as conn:
        row = conn.execute("SELECT * FROM tags WHERE tag_id=?", (tag_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="标签不存在")
        conn.execute("DELETE FROM customer_tags WHERE tag_id=?", (tag_id,))
        conn.execute("DELETE FROM tags WHERE tag_id=?", (tag_id,))
        log_action(conn, user["user_id"], "删除标签", "tags", tag_id, row["name"])
    return {"ok": True}


@router.put("/customers/{cid}/tags")
def set_customer_tags(cid: str, data: dict, user=Depends(get_current_user)):
    ids = data.get("tag_ids") or []
    with db() as conn:
        get_owned_customer(conn, user, cid)
        conn.execute("DELETE FROM customer_tags WHERE customer_id=?", (cid,))
        for t in ids:
            try:
                conn.execute("INSERT OR IGNORE INTO customer_tags(customer_id,tag_id) VALUES(?,?)", (cid, int(t)))
            except Exception:
                pass
        log_action(conn, user["user_id"], "设置标签", "customers", cid, str(ids))
        return {"ok": True, "tags": tags_of(conn, cid)}
