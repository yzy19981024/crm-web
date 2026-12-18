"""沟通附件：上传 / 下载 / 删除。"""
import os
import uuid
from typing import List
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.config import ATTACHMENT_DIR, UPLOAD_DIR
from app.database import db, log_action
from app.deps import get_current_user
from app.routes._util import get_owned_customer

router = APIRouter(prefix="/api", tags=["attachments"])

MAX_ATTACH_MB = 25


def _get_comm(conn, user, comm_id):
    row = conn.execute("SELECT * FROM communications WHERE communication_id=?", (comm_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="沟通记录不存在")
    get_owned_customer(conn, user, row["customer_id"])
    return dict(row)


def _att_list(conn, comm_id):
    return [dict(r) for r in conn.execute(
        "SELECT attachment_id,filename,size,mime,created_at FROM communication_attachments WHERE communication_id=? ORDER BY attachment_id",
        (comm_id,)).fetchall()]


@router.post("/communications/{comm_id}/attachments")
async def upload(comm_id: str, files: List[UploadFile] = File(...), user=Depends(get_current_user)):
    with db() as conn:
        comm = _get_comm(conn, user, comm_id)
    saved = []
    for f in files:
        content = await f.read()
        if not content:
            continue
        if len(content) > MAX_ATTACH_MB * 1024 * 1024:
            raise HTTPException(status_code=400, detail=f"单个附件不能超过 {MAX_ATTACH_MB}MB")
        ext = os.path.splitext(f.filename or "")[1][:16]
        stored = uuid.uuid4().hex + ext
        d = ATTACHMENT_DIR / comm_id
        d.mkdir(parents=True, exist_ok=True)
        (d / stored).write_bytes(content)
        rel = f"attachments/{comm_id}/{stored}"
        with db() as conn:
            cur = conn.execute(
                """INSERT INTO communication_attachments(communication_id,customer_id,filename,stored_path,size,mime,uploaded_by)
                   VALUES(?,?,?,?,?,?,?)""",
                (comm_id, comm["customer_id"], f.filename or stored, rel, len(content), f.content_type, user["user_id"]))
            saved.append(cur.lastrowid)
            log_action(conn, user["user_id"], "上传附件", "communications", comm_id, f.filename)
    with db() as conn:
        return {"ok": True, "attachments": _att_list(conn, comm_id), "added": saved}


@router.get("/attachments/{attachment_id}")
def download(attachment_id: int, user=Depends(get_current_user)):
    with db() as conn:
        row = conn.execute("SELECT * FROM communication_attachments WHERE attachment_id=?", (attachment_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="附件不存在")
        get_owned_customer(conn, user, row["customer_id"])
        att = dict(row)
    path = UPLOAD_DIR / att["stored_path"]
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="文件已丢失")
    headers = {"Content-Disposition": "attachment; filename*=UTF-8''" + quote(att["filename"])}
    return FileResponse(str(path), media_type=att["mime"] or "application/octet-stream", headers=headers)


@router.delete("/attachments/{attachment_id}")
def delete(attachment_id: int, user=Depends(get_current_user)):
    with db() as conn:
        row = conn.execute("SELECT * FROM communication_attachments WHERE attachment_id=?", (attachment_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="附件不存在")
        att = dict(row)
        get_owned_customer(conn, user, att["customer_id"])
        conn.execute("DELETE FROM communication_attachments WHERE attachment_id=?", (attachment_id,))
        log_action(conn, user["user_id"], "删除附件", "attachments", attachment_id, att["filename"])
    path = UPLOAD_DIR / att["stored_path"]
    try:
        if os.path.exists(path):
            os.remove(path)
    except Exception:
        pass
    return {"ok": True}
