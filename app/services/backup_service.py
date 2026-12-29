"""自动备份快照：每次导入、每次删除批次之前自动创建。

与每日备份（crm_backup_*.tar.gz，保留 14 份）完全独立：
- 存放于 backups/auto/，按时间保留最近 AUTO_KEEP 份；
- 删除导入批次不会删除这些备份，因此误删批次后仍可从备份恢复；
- 文件名形如 crm_auto_<kind>_YYYYMMDD_HHMMSS.tar.gz。
"""
import re
import shutil
import sqlite3
import tarfile
import tempfile
import time
from pathlib import Path

from app.config import DATA_DIR, PROJECT_DIR, UPLOAD_DIR

AUTO_DIR = PROJECT_DIR / "backups" / "auto"
AUTO_KEEP = 200

LABELS = {
    "before_import": "导入前自动备份",
    "after_import": "导入后自动备份",
    "before_delete_batch": "删除批次前自动备份",
    "before_sales_import": "销售明细导入前自动备份",
    "after_sales_import": "销售明细导入后自动备份",
}
AUTO_RE = re.compile(
    r"^crm_auto_(before_import|after_import|before_delete_batch|before_sales_import|after_sales_import)_\d{8}_\d{6}(?:_\d+)?\.tar\.gz$")


def _ensure():
    AUTO_DIR.mkdir(parents=True, exist_ok=True)


def _next_path(kind: str, ts: str) -> Path:
    p = AUTO_DIR / f"crm_auto_{kind}_{ts}.tar.gz"
    n = 1
    while p.exists():
        p = AUTO_DIR / f"crm_auto_{kind}_{ts}_{n}.tar.gz"
        n += 1
    return p


def _trim():
    files = sorted(AUTO_DIR.glob("crm_auto_*.tar.gz"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[AUTO_KEEP:]:
        try:
            old.unlink()
        except Exception:
            pass


def snapshot(kind: str, note: str = "") -> dict:
    """创建一致性快照（crm.db + uploads），返回 {name,size,mtime,kind,label}。"""
    if kind not in LABELS:
        raise ValueError("未知备份类型：" + str(kind))
    _ensure()
    ts = time.strftime("%Y%m%d_%H%M%S")
    out = _next_path(kind, ts)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        src_db = DATA_DIR / "crm.db"
        if src_db.exists():
            s = sqlite3.connect(str(src_db))
            d = sqlite3.connect(str(tmp / "crm.db"))
            try:
                s.backup(d)
            finally:
                d.close()
                s.close()
        if UPLOAD_DIR.exists():
            shutil.copytree(UPLOAD_DIR, tmp / "uploads", dirs_exist_ok=True)
        (tmp / "backup_info.txt").write_text(
            f"类型：{LABELS[kind]}\n时间：{ts}\n说明：{note or ''}\n", encoding="utf-8")
        with tarfile.open(out, "w:gz") as tar:
            for item in ("crm.db", "uploads", "backup_info.txt"):
                if (tmp / item).exists():
                    tar.add(tmp / item, arcname=item)
    _trim()
    st = out.stat()
    return {"name": out.name, "size": st.st_size, "mtime": int(st.st_mtime),
            "kind": kind, "label": LABELS[kind]}


def list_auto():
    """列出所有自动备份（新的在前）。"""
    _ensure()
    items = []
    for p in sorted(AUTO_DIR.glob("crm_auto_*.tar.gz"), key=lambda p: p.stat().st_mtime, reverse=True):
        m = AUTO_RE.match(p.name)
        kind = m.group(1) if m else "unknown"
        st = p.stat()
        items.append({"name": p.name, "size": st.st_size, "mtime": int(st.st_mtime),
                      "kind": kind, "label": LABELS.get(kind, "自动备份")})
    return items
