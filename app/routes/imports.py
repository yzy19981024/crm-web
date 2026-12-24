"""导入 / 导出 / 模板 / 批次。"""
import hashlib
import io
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

from app.config import MAX_UPLOAD_MB
from app.database import db, log_action
from app.deps import get_current_user
from app.routes._util import view_user
from app.security import verify_password
from app.services import backup_service, excel_service
from app.services.recommend_service import compute

router = APIRouter(prefix="/api", tags=["imports"])


@router.get("/template")
def template(mode: str = "two_sheet", user=Depends(get_current_user)):
    content = excel_service.build_template(mode)
    name = "客户导入模板_单表宽表.xlsx" if mode == "wide" else "客户导入模板_两Sheet.xlsx"
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name)})


@router.post("/import/preview")
async def import_preview(file: UploadFile = File(...), mode: str = Form("two_sheet"),
                         name_col: str = Form(""), user=Depends(get_current_user)):
    """只解析不写库：导入前预览（表头识别、可导入行数、被跳过的行与原因）。"""
    content = await file.read()
    if len(content) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(status_code=400, detail=f"文件超过 {MAX_UPLOAD_MB}MB")
    if not content:
        raise HTTPException(status_code=400, detail="空文件")
    try:
        result = excel_service.analyze_file(content, mode, name_col=name_col)
    except Exception as ex:  # 损坏的 xlsx / 非 Excel 文件
        raise HTTPException(status_code=400, detail="文件解析失败：" + str(ex)[:120])
    result["filename"] = file.filename or "导入.xlsx"
    return result


@router.post("/import")
async def import_excel(file: UploadFile = File(...), mode: str = Form("two_sheet"),
                      name_col: str = Form(""), user=Depends(get_current_user)):
    content = await file.read()
    if len(content) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(status_code=400, detail=f"文件超过 {MAX_UPLOAD_MB}MB")
    if not content:
        raise HTTPException(status_code=400, detail="空文件")
    file_hash = hashlib.sha256(content).hexdigest()
    with db() as conn:
        dup = conn.execute(
            "SELECT batch_id FROM import_batches WHERE file_hash=? AND uploaded_by=? AND status='success'",
            (file_hash, user["user_id"])).fetchone()
    # 每次导入都自动备份（备份独立保存，删除批次不影响）
    note = f"用户 {user.get('username', '')} 导入「{file.filename or '导入.xlsx'}」，模式 {mode}"
    snap_before = backup_service.snapshot("before_import", note)
    result = excel_service.import_file(user, file.filename or "导入.xlsx", content, mode, name_col=name_col)
    snap_after = backup_service.snapshot(
        "after_import", f"批次#{result.get('batch_id')} 新增{result['inserted']} 更新{result['updated']} 跳过{result['skipped']}")
    with db() as conn:
        conn.execute("UPDATE import_batches SET file_hash=? WHERE batch_id=?", (file_hash, result.get("batch_id")))
        log_action(conn, user["user_id"], "导入Excel", "import_batches", result.get("batch_id"),
                   f"新增{result['inserted']} 更新{result['updated']} 跳过{result['skipped']}")
        log_action(conn, user["user_id"], "自动备份", "backup", snap_before["name"], snap_before["label"])
        log_action(conn, user["user_id"], "自动备份", "backup", snap_after["name"], snap_after["label"])
    result["duplicate"] = bool(dup)
    result["backups"] = [snap_before, snap_after]
    return result


@router.get("/batches")
def list_batches(owner: str = "", user=Depends(get_current_user)):
    with db() as conn:
        su = view_user(conn, user, owner)
        rows = [dict(r) for r in conn.execute(
            "SELECT b.*,u.display_name owner_name FROM import_batches b LEFT JOIN users u ON u.user_id=b.uploaded_by "
            "WHERE b.uploaded_by=? ORDER BY b.batch_id DESC", (su["user_id"],)).fetchall()]
    return {"items": rows}


@router.delete("/batches/{batch_id}")
def delete_batch(batch_id: int, payload: dict | None = Body(default=None), user=Depends(get_current_user)):
    """删除批次：需当前登录账号的密码二次校验；删除前自动生成独立备份。"""
    pwd = str((payload or {}).get("password") or "")
    if not pwd:
        raise HTTPException(status_code=400, detail="请输入当前账号的登录密码以确认删除")
    with db() as conn:
        u = conn.execute("SELECT password_hash FROM users WHERE user_id=?", (user["user_id"],)).fetchone()
        if not u or not verify_password(pwd, u["password_hash"]):
            raise HTTPException(status_code=400, detail="密码不正确，未执行删除")
        b = conn.execute("SELECT * FROM import_batches WHERE batch_id=?", (batch_id,)).fetchone()
        if not b:
            raise HTTPException(status_code=404, detail="批次不存在")
        if (b["status"] or "") == "deleted":
            raise HTTPException(status_code=400, detail="该批次已删除")
        if user.get("role") != "admin" and b["uploaded_by"] != user["user_id"]:
            raise HTTPException(status_code=403, detail="无权操作")
    snap = backup_service.snapshot("before_delete_batch", f"批次#{batch_id} {b['filename']}（删除前自动备份）")
    with db() as conn:
        conn.execute("UPDATE customers SET status='archived' WHERE import_batch_id=?", (batch_id,))
        conn.execute("UPDATE import_batches SET status='deleted' WHERE batch_id=?", (batch_id,))
        log_action(conn, user["user_id"], "删除批次", "import_batches", batch_id,
                   f"{b['filename']}；删除前自动备份 {snap['name']}")
        log_action(conn, user["user_id"], "自动备份", "backup", snap["name"], snap["label"])
    return {"ok": True, "backup": snap}


@router.get("/export")
def export(scope: str = "all", fmt: str = "xlsx", include: str = "customers,communications,wide",
           keyword: str = "", province: str = "", city: str = "", source: str = "", grades: str = "",
           date_from: str = "", date_to: str = "", comm_min: str = "", comm_max: str = "",
           owner: str = "", user=Depends(get_current_user)):
    inc = [x for x in include.split(",") if x] or ["customers", "communications", "wide"]
    filters = dict(keyword=keyword, province=province, city=city, source=source, grades=grades,
                   date_from=date_from, date_to=date_to, comm_min=comm_min, comm_max=comm_max)
    with db() as conn:
        user = view_user(conn, user, owner)
    if fmt == "csv":
        content = excel_service.export_csv(user, scope, filters)
        return Response(content, media_type="text/csv",
                        headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote("客户CRM导出.csv")})
    content = excel_service.export_xlsx(user, scope, filters, inc)
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote("客户CRM导出.xlsx")})


@router.get("/export-recommend")
def export_recommend(owner: str = "", user=Depends(get_current_user)):
    """导出一份可直接用于电联的推荐名单。"""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    with db() as conn:
        user = view_user(conn, user, owner)
    data, rules, _total = compute(user)
    wb = Workbook()
    ws = wb.active
    ws.title = "今日推荐"
    cols = ["客户编号", "客户名称", "省份", "城市", "分级", "联系电话", "最近沟通", "距今天数"]
    ws.append(cols)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="2463EB")
    for r in data:
        ws.append([r["customer_id"], r["customer_name"], r["province"], r["city"], r["grade"],
                   r["phone_raw"], r["last_communication_date"], r["gap_days"]])
    buf = io.BytesIO(); wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote("今日推荐名单.xlsx")})
