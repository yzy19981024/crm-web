"""数据备份：创建 / 列表 / 下载 / 删除（管理员）。"""
import os
import re
import shutil
import sqlite3
import tarfile
import tempfile
import time
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from app.config import PROJECT_DIR
from app.database import db, log_action
from app.deps import require_admin
from app.services.backup_service import AUTO_DIR, AUTO_KEEP, AUTO_RE, list_auto

router = APIRouter(prefix="/api/admin", tags=["backup"])

BACKUP_DIR = PROJECT_DIR / "backups"
NAME_RE = re.compile(r"^crm_backup_\d{8}_\d{6}\.tar\.gz$")
KEEP = 14


def _ensure():
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)


def _create_backup():
    """用 SQLite 在线备份 API 生成一致性快照，再连同 uploads 打包。"""
    _ensure()
    ts = time.strftime("%Y%m%d_%H%M%S")
    name = f"crm_backup_{ts}.tar.gz"
    out = BACKUP_DIR / name
    with tempfile.TemporaryDirectory() as tmp:
        tmp = __import__("pathlib").Path(tmp)
        src_db = PROJECT_DIR / "data" / "crm.db"
        if src_db.exists():
            s = sqlite3.connect(str(src_db)); d = sqlite3.connect(str(tmp / "crm.db"))
            s.backup(d); d.close(); s.close()
        up = PROJECT_DIR / "data" / "uploads"
        if up.exists():
            shutil.copytree(up, tmp / "uploads", dirs_exist_ok=True)
        with tarfile.open(out, "w:gz") as tar:
            for item in ("crm.db", "uploads"):
                if (tmp / item).exists():
                    tar.add(tmp / item, arcname=item)
    # 保留最近 KEEP 份
    files = sorted([p for p in BACKUP_DIR.glob("crm_backup_*.tar.gz")], key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[KEEP:]:
        try:
            old.unlink()
        except Exception:
            pass
    return name


def _list():
    _ensure()
    items = []
    for p in sorted(BACKUP_DIR.glob("crm_backup_*.tar.gz"), key=lambda p: p.stat().st_mtime, reverse=True):
        st = p.stat()
        items.append({"name": p.name, "size": st.st_size, "mtime": int(st.st_mtime)})
    return items


@router.get("/backups")
def list_backups(user=Depends(require_admin)):
    items = _list()
    return {"items": items, "dir": str(BACKUP_DIR), "keep": KEEP,
            "latest": items[0] if items else None}


@router.post("/backups")
def create_backup(user=Depends(require_admin)):
    name = _create_backup()
    with db() as conn:
        log_action(conn, user["user_id"], "创建备份", "backup", name, "")
    st = (BACKUP_DIR / name).stat()
    return {"ok": True, "name": name, "size": st.st_size, "mtime": int(st.st_mtime)}


@router.get("/backups/auto")
def list_auto_backups(user=Depends(require_admin)):
    """导入 / 删除批次时自动生成的备份（独立保存，不受批次删除影响）。"""
    items = list_auto()
    return {"items": items, "dir": str(AUTO_DIR), "keep": AUTO_KEEP,
            "latest": items[0] if items else None}


@router.get("/backups/auto/{name}")
def download_auto_backup(name: str, user=Depends(require_admin)):
    if not AUTO_RE.match(name):
        raise HTTPException(status_code=400, detail="非法文件名")
    path = AUTO_DIR / name
    if not path.exists():
        raise HTTPException(status_code=404, detail="备份不存在")
    return FileResponse(str(path), media_type="application/gzip",
                        headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name)})


@router.get("/backups/{name}")
def download_backup(name: str, user=Depends(require_admin)):
    if not NAME_RE.match(name):
        raise HTTPException(status_code=400, detail="非法文件名")
    path = BACKUP_DIR / name
    if not path.exists():
        raise HTTPException(status_code=404, detail="备份不存在")
    return FileResponse(str(path), media_type="application/gzip",
                        headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name)})


@router.delete("/backups/{name}")
def delete_backup(name: str, user=Depends(require_admin)):
    if not NAME_RE.match(name):
        raise HTTPException(status_code=400, detail="非法文件名")
    path = BACKUP_DIR / name
    if not path.exists():
        raise HTTPException(status_code=404, detail="备份不存在")
    path.unlink()
    with db() as conn:
        log_action(conn, user["user_id"], "删除备份", "backup", name, "")
    return {"ok": True}
