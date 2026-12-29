"""销售明细：列表/筛选/增删改/模板/导入/导出（按账号隔离）。"""
from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from app.config import MAX_UPLOAD_MB
from app.database import db, log_action
from app.deps import get_current_user
from app.routes._util import view_user
from app.services import backup_service, sales_service as sv

router = APIRouter(prefix="/api", tags=["sales"])
XLSX = sv.XLSX


def _scope(user):
    """view_user() 之后一律按 owner_user_id 过滤（管理员查看其他账号时也是只读视图）。"""
    return " AND s.owner_user_id = ? ", [user["user_id"]]


def _where(user, keyword="", receive="", ship="", invoice="", commission="", cmonth="", ids=None):
    sql = " WHERE 1=1 "
    args = []
    sw, sa = _scope(user)
    sql += sw
    args += sa
    keyword = (keyword or "").strip()
    if keyword:
        kw = f"%{keyword}%"
        sql += " AND (s.customer_name LIKE ? OR s.product_no LIKE ? OR s.product_name LIKE ? OR s.engineer LIKE ? OR s.province LIKE ?)"
        args += [kw] * 5
    if receive in ("paid", "unpaid"):
        # 已收款：填了收款日期，或已登记收款金额（金额是钱到账的直接凭据）
        cond = "((s.receive_date IS NOT NULL AND TRIM(s.receive_date)<>'') OR COALESCE(s.receive_amount,0) > 0)"
        sql += " AND " + (cond if receive == "paid" else f"NOT ({cond})")
    if ship in ("paid", "unpaid"):
        cond = "s.ship_date IS NOT NULL AND TRIM(s.ship_date)<>''"
        sql += " AND " + (cond if ship == "paid" else f"NOT ({cond})")
    if invoice in ("paid", "unpaid"):
        cond = "s.invoice_date IS NOT NULL AND TRIM(s.invoice_date)<>''"
        sql += " AND " + (cond if invoice == "paid" else f"NOT ({cond})")
    if commission in ("paid", "unpaid"):
        cond = "COALESCE(s.commission_paid,0) > 0"
        sql += " AND " + (cond if commission == "paid" else f"NOT ({cond})")
    cmonth = (cmonth or "").strip()
    if cmonth:
        sql += " AND s.commission_month = ? "
        args.append(cmonth)
    if ids:
        marks = ",".join("?" for _ in ids)
        sql += f" AND s.sale_id IN ({marks}) "
        args += list(ids)
    return sql, args


def _serialize(row):
    d = dict(row)
    # 读取时按库里存的值展示（派生字段不再覆盖，手工覆盖值也按存的显示）
    return sv.compute(d, provided=list(sv.COMPUTED_FIELDS) + ["total_commission"])


def _provided(data):
    """本次请求显式给出的派生字段名（非空且可解析为数字）——保留其值，其余重算。"""
    out = set()
    for k in list(sv.COMPUTED_FIELDS) + ["total_commission"]:
        if k in data and not sv._blank(data.get(k)) and sv._f(data.get(k)) is not None:
            out.add(k)
    return out


def _merge_computed(data, target):
    """把请求里显式给出的派生字段（采购价/利润/总提成等）写进待入库字典。"""
    for k in sv.COMPUTED_FIELDS:
        if k in data and not sv._blank(data.get(k)) and sv._f(data.get(k)) is not None:
            target[k] = data.get(k)
    return target


def _list(conn, user, page=1, size=50, **kw):
    sql, args = _where(user, **kw)
    total = conn.execute(f"SELECT COUNT(*) c FROM sales_details s{sql}", args).fetchone()["c"]
    size = max(1, min(int(size or 50), 500))
    page = max(1, int(page or 1))
    off = (page - 1) * size
    cur = conn.execute(f"SELECT s.* FROM sales_details s{sql} ORDER BY s.sale_id DESC LIMIT ? OFFSET ?", args + [size, off])
    items = [_serialize(r) for r in cur.fetchall()]
    return {"items": items, "total": total, "page": page, "size": size}


def _owned(conn, user, sale_id):
    row = conn.execute("SELECT * FROM sales_details WHERE sale_id=? AND owner_user_id=?",
                       (sale_id, user["user_id"])).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="明细不存在")
    return dict(row)


def _resolve_customer(conn, user, data):
    """客户名称必须关联当前账号名下的客户；允许传 customer_id 或精确名称。"""
    cid = str(data.get("customer_id") or "").strip()
    cust = None
    if cid:
        row = conn.execute("SELECT * FROM customers WHERE customer_id=?", (cid,)).fetchone()
        if not row or row["owner_user_id"] != user["user_id"] or row["status"] != "active":
            raise HTTPException(status_code=400, detail="客户名称必须关联客户管理中的客户")
        cust = dict(row)
    else:
        name = str(data.get("customer_name") or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="客户名称必填")
        row = conn.execute(
            "SELECT * FROM customers WHERE owner_user_id=? AND status='active' AND TRIM(customer_name)=? ORDER BY customer_id LIMIT 1",
            (user["user_id"], name)).fetchone()
        if not row:
            raise HTTPException(status_code=400, detail=f"客户「{name}」不在客户管理中，请先新增该客户")
        cust = dict(row)
    data["customer_id"] = cust["customer_id"]
    data["customer_name"] = cust["customer_name"]
    return cust


FIELDS = list(sv.EDITABLE_FIELDS) + list(sv.COMPUTED_FIELDS) + ["customer_name"]


@router.get("/sales")
def list_sales(keyword: str = "", receive: str = "", ship: str = "", invoice: str = "",
               commission: str = "", cmonth: str = "", page: int = 1, size: int = 50,
               owner: str = "", user=Depends(get_current_user)):
    with db() as conn:
        user = view_user(conn, user, owner)
        data = _list(conn, user, page=page, size=size, keyword=keyword, receive=receive,
                     ship=ship, invoice=invoice, commission=commission, cmonth=cmonth)
    data["readonly"] = bool(user.get("readonly"))
    data["scope_user"] = {"user_id": user["user_id"], "display_name": user.get("display_name")}
    return data


@router.get("/sales/meta")
def sales_meta(owner: str = "", user=Depends(get_current_user)):
    with db() as conn:
        user = view_user(conn, user, owner)
        uid = user["user_id"]
        custs = [dict(r) for r in conn.execute(
            "SELECT customer_id,customer_name,customer_unit,province FROM customers WHERE owner_user_id=? AND status='active' ORDER BY customer_name",
            (uid,)).fetchall()]
        months = [r[0] for r in conn.execute(
            "SELECT DISTINCT commission_month FROM sales_details WHERE owner_user_id=? AND TRIM(COALESCE(commission_month,''))<>'' ORDER BY commission_month DESC",
            (uid,)).fetchall()]
        provinces = [r[0] for r in conn.execute(
            "SELECT DISTINCT province FROM sales_details WHERE owner_user_id=? AND TRIM(COALESCE(province,''))<>'' ORDER BY province",
            (uid,)).fetchall()]
    return {"customers": custs, "months": months, "provinces": provinces,
            "readonly": bool(user.get("readonly"))}


@router.post("/sales")
def create_sale(payload: dict, user=Depends(get_current_user)):
    with db() as conn:
        data = dict(payload or {})
        _resolve_customer(conn, user, data)
        cleaned = sv.clean(data)
        merged = dict(sv.clean(data))
        merged["customer_id"] = data["customer_id"]
        merged["customer_name"] = data["customer_name"]
        merged.setdefault("status", "正常")
        _merge_computed(data, merged)
        errs = sv.validate(merged)
        if errs:
            raise HTTPException(status_code=400, detail="；".join(errs))
        sv.compute(merged, provided=_provided(data))
        cols = [k for k in FIELDS if k in merged]
        vals = [user["user_id"]] + [merged.get(c) for c in cols]
        sql = f"INSERT INTO sales_details({','.join(['owner_user_id'] + cols)}) VALUES({','.join('?' for _ in vals)})"
        cur = conn.execute(sql, vals)
        sale_id = cur.lastrowid
        log_action(conn, user["user_id"], "新增销售明细", "sales_details", sale_id, merged.get("product_name"))
        row = conn.execute("SELECT * FROM sales_details WHERE sale_id=?", (sale_id,)).fetchone()
    return {"ok": True, "item": _serialize(row)}


@router.put("/sales/{sale_id}")
def update_sale(sale_id: int, payload: dict, user=Depends(get_current_user)):
    with db() as conn:
        old = _owned(conn, user, sale_id)
        data = dict(payload or {})
        if "customer_id" in data or "customer_name" in data:
            _resolve_customer(conn, user, data)
        editable = {k: v for k, v in data.items() if k in sv.EDITABLE_FIELDS}
        merged = dict(old)
        merged.update(sv.clean(editable))
        _merge_computed(data, merged)
        merged["customer_id"] = data.get("customer_id") or old["customer_id"]
        merged["customer_name"] = data.get("customer_name") or old["customer_name"]
        errs = sv.validate(merged)
        if errs:
            raise HTTPException(status_code=400, detail="；".join(errs))
        sv.compute(merged, provided=_provided(data))
        cols = [k for k in FIELDS if k in merged]
        conn.execute(
            "UPDATE sales_details SET " + ",".join(f"{c}=?" for c in cols) +
            ",updated_at=datetime('now','localtime') WHERE sale_id=?",
            [merged.get(c) for c in cols] + [sale_id])
        log_action(conn, user["user_id"], "修改销售明细", "sales_details", sale_id, merged.get("product_name"))
        row = conn.execute("SELECT * FROM sales_details WHERE sale_id=?", (sale_id,)).fetchone()
    return {"ok": True, "item": _serialize(row)}


@router.delete("/sales/{sale_id}")
def delete_sale(sale_id: int, user=Depends(get_current_user)):
    with db() as conn:
        row = _owned(conn, user, sale_id)
        conn.execute("DELETE FROM sales_details WHERE sale_id=?", (sale_id,))
        log_action(conn, user["user_id"], "删除销售明细", "sales_details", sale_id, row.get("product_name"))
    return {"ok": True}


@router.get("/sales/template")
def sales_template(user=Depends(get_current_user)):
    content = sv.template_bytes()
    name = "销售明细导入模板.xlsx"
    return Response(content, media_type=XLSX,
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name)})


@router.get("/sales/export")
def export_sales(keyword: str = "", receive: str = "", ship: str = "", invoice: str = "",
                 commission: str = "", cmonth: str = "", ids: str = "",
                 owner: str = "", user=Depends(get_current_user)):
    id_list = []
    if (ids or "").strip():
        for part in ids.split(","):
            part = part.strip()
            if part.isdigit():
                id_list.append(int(part))
    with db() as conn:
        user = view_user(conn, user, owner)
        if id_list:
            marks = ",".join("?" for _ in id_list)
            rows = conn.execute(
                f"SELECT s.* FROM sales_details s WHERE s.owner_user_id=? AND s.sale_id IN ({marks}) ORDER BY s.sale_id",
                [user["user_id"]] + id_list).fetchall()
        else:
            sql, args = _where(user, keyword=keyword, receive=receive, ship=ship,
                               invoice=invoice, commission=commission, cmonth=cmonth)
            rows = conn.execute(f"SELECT s.* FROM sales_details s{sql} ORDER BY s.sale_id", args).fetchall()
    content = sv.export_rows([_serialize(r) for r in rows])
    name = f"销售明细_{date.today().isoformat()}.xlsx"
    return Response(content, media_type=XLSX,
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name)})


def _lookup_map(conn, user):
    custs = [dict(r) for r in conn.execute(
        "SELECT customer_id,customer_name,customer_unit FROM customers WHERE owner_user_id=? AND status='active'",
        (user["user_id"],)).fetchall()]
    by_name = {}
    for c in custs:
        key = (c["customer_name"] or "").strip()
        by_name.setdefault(key, []).append(c)

    def lookup(name):
        key = str(name or "").strip()
        hit = by_name.get(key)
        if not hit:
            return None, None, ""
        c = hit[0]
        note = f"客户「{key}」有 {len(hit)} 个同名客户，已关联 {c['customer_id']}" if len(hit) > 1 else ""
        return c["customer_id"], c["customer_name"], note

    return lookup


async def _read_upload(file: UploadFile):
    content = await file.read()
    if len(content) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(status_code=400, detail=f"文件超过 {MAX_UPLOAD_MB}MB")
    if not content:
        raise HTTPException(status_code=400, detail="空文件")
    return content


@router.post("/sales/import/preview")
async def preview_import(file: UploadFile = File(...), user=Depends(get_current_user)):
    content = await _read_upload(file)
    with db() as conn:
        lookup = _lookup_map(conn, user)
    try:
        records, errors = sv.parse_import(content, user["user_id"], lookup)
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex))
    hard = [e for e in errors if not e.get("warning")]
    warn = [e for e in errors if e.get("warning")]
    return {"ok": True, "filename": file.filename or "导入.xlsx", "total": len(records) + len(hard),
            "valid": len(records), "error_count": len(hard), "warning_count": len(warn),
            "errors": (hard + warn)[:30]}


@router.post("/sales/import")
async def import_sales(file: UploadFile = File(...), user=Depends(get_current_user)):
    content = await _read_upload(file)
    with db() as conn:
        lookup = _lookup_map(conn, user)
    try:
        records, errors = sv.parse_import(content, user["user_id"], lookup)
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex))
    if not records:
        hard = [e for e in errors if not e.get("warning")]
        raise HTTPException(status_code=400, detail=("没有可导入的行：" + (hard[0]["message"] if hard else "请检查模板"))[:200])
    note = f"用户 {user.get('username', '')} 导入销售明细「{file.filename or '导入.xlsx'}」{len(records)} 行"
    backup_service.snapshot("before_sales_import", note)
    cols = list(sv.EDITABLE_FIELDS) + list(sv.COMPUTED_FIELDS) + ["customer_name"]
    with db() as conn:
        for rec in records:
            values = [user["user_id"]] + [rec.get(c) for c in cols]
            conn.execute(
                "INSERT INTO sales_details(" + ",".join(["owner_user_id"] + cols) + ") VALUES(" + ",".join("?" for _ in values) + ")",
                values)
        log_action(conn, user["user_id"], "导入销售明细", "sales_details", None, note)
    hard = [e for e in errors if not e.get("warning")]
    return {"ok": True, "imported": len(records), "failed": len(hard),
            "errors": (hard + [e for e in errors if e.get("warning")])[:30]}
