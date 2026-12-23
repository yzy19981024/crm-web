"""导入 / 导出 / 模板 / 批次。"""
import hashlib
import io
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

from app.config import MAX_UPLOAD_MB
from app.database import db, log_action
from app.deps import get_current_user
from app.services import excel_service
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
    result = excel_service.import_file(user, file.filename or "导入.xlsx", content, mode, name_col=name_col)
    with db() as conn:
        conn.execute("UPDATE import_batches SET file_hash=? WHERE batch_id=?", (file_hash, result.get("batch_id")))
        log_action(conn, user["user_id"], "导入Excel", "import_batches", result.get("batch_id"),
                   f"新增{result['inserted']} 更新{result['updated']} 跳过{result['skipped']}")
    result["duplicate"] = bool(dup)
    return result


@router.get("/batches")
def list_batches(user=Depends(get_current_user)):
    with db() as conn:
        if user.get("role") == "admin":
            rows = [dict(r) for r in conn.execute(
                "SELECT b.*,u.display_name owner_name FROM import_batches b LEFT JOIN users u ON u.user_id=b.uploaded_by ORDER BY b.batch_id DESC").fetchall()]
        else:
            rows = [dict(r) for r in conn.execute(
                "SELECT b.*,u.display_name owner_name FROM import_batches b LEFT JOIN users u ON u.user_id=b.uploaded_by WHERE b.uploaded_by=? ORDER BY b.batch_id DESC", (user["user_id"],)).fetchall()]
    return {"items": rows}


@router.delete("/batches/{batch_id}")
def delete_batch(batch_id: int, user=Depends(get_current_user)):
    with db() as conn:
        b = conn.execute("SELECT * FROM import_batches WHERE batch_id=?", (batch_id,)).fetchone()
        if not b:
            raise HTTPException(status_code=404, detail="批次不存在")
        if user.get("role") != "admin" and b["uploaded_by"] != user["user_id"]:
            raise HTTPException(status_code=403, detail="无权操作")
        conn.execute("UPDATE customers SET status='archived' WHERE import_batch_id=?", (batch_id,))
        conn.execute("UPDATE import_batches SET status='deleted' WHERE batch_id=?", (batch_id,))
        log_action(conn, user["user_id"], "删除批次", "import_batches", batch_id, b["filename"])
    return {"ok": True}


@router.get("/export")
def export(scope: str = "all", fmt: str = "xlsx", include: str = "customers,communications,wide",
           keyword: str = "", province: str = "", city: str = "", source: str = "", grades: str = "",
           date_from: str = "", date_to: str = "", comm_min: str = "", comm_max: str = "",
           user=Depends(get_current_user)):
    inc = [x for x in include.split(",") if x] or ["customers", "communications", "wide"]
    filters = dict(keyword=keyword, province=province, city=city, source=source, grades=grades,
                   date_from=date_from, date_to=date_to, comm_min=comm_min, comm_max=comm_max)
    if fmt == "csv":
        content = excel_service.export_csv(user, scope, filters)
        return Response(content, media_type="text/csv",
                        headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote("客户CRM导出.csv")})
    content = excel_service.export_xlsx(user, scope, filters, inc)
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote("客户CRM导出.xlsx")})


@router.get("/export-recommend")
def export_recommend(user=Depends(get_current_user)):
    """导出一份可直接用于电联的推荐名单。"""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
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
