"""销售明细：客户 → 订单 → 商品 三层结构（列表/筛选/增删改/模板/导入/导出，按账号隔离）。

兼容保留扁平的 GET /api/sales（接口冒烟与旧调用），界面改用 GET /api/sales/grouped。
"""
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

_JOIN = " LEFT JOIN sales_orders o ON o.order_id = s.order_id "


def _scope(user):
    """view_user() 之后一律按 owner_user_id 过滤（管理员查看其他账号时也是只读视图）。"""
    return " AND s.owner_user_id = ? ", [user["user_id"]]


def _writable(user):
    if user.get("readonly"):
        raise HTTPException(status_code=403, detail="只读视图，不能修改")


def _where(user, keyword="", receive="", ship="", invoice="", commission="", cmonth="", ids=None):
    sql = " WHERE 1=1 "
    args = []
    sw, sa = _scope(user)
    sql += sw
    args += sa
    keyword = (keyword or "").strip()
    if keyword:
        kw = f"%{keyword}%"
        sql += (" AND (s.customer_name LIKE ? OR s.product_no LIKE ? OR s.product_name LIKE ?"
                " OR s.engineer LIKE ? OR s.province LIKE ? OR s.tracking_number LIKE ?"
                " OR s.remark LIKE ? OR o.order_no LIKE ?)")
        args += [kw] * 8
    if receive in ("paid", "unpaid"):
        # 已收款：填了收款日期，或已登记收款金额（金额是钱到账的直接凭据）
        cond = "((s.receive_date IS NOT NULL AND TRIM(s.receive_date)<>'') OR COALESCE(s.receive_amount,0) > 0)"
        sql += " AND " + (cond if receive == "paid" else f"NOT ({cond})")
    if ship in ("paid", "unpaid"):
        # 发货状态以物流单号有无判定（与商品/订单标签一致）
        cond = "s.tracking_number IS NOT NULL AND TRIM(s.tracking_number)<>''"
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
    d = sv.compute(d, provided=list(sv.COMPUTED_FIELDS) + ["total_commission"])
    d["tags"] = sv.item_tags(d)
    return d


def _serialize_order(order, items):
    out = dict(order)
    out["items"] = items
    out["item_count"] = len(items)
    out["tags"] = sv.order_tags(items)
    return out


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
    total = conn.execute(f"SELECT COUNT(*) c FROM sales_details s{_JOIN}{sql}", args).fetchone()["c"]
    size = max(1, min(int(size or 50), 500))
    page = max(1, int(page or 1))
    off = (page - 1) * size
    cur = conn.execute(
        f"SELECT s.*, o.order_no AS order_no, o.remark AS order_remark FROM sales_details s{_JOIN}{sql}"
        f" ORDER BY s.sale_id DESC LIMIT ? OFFSET ?", args + [size, off])
    items = [_serialize(r) for r in cur.fetchall()]
    return {"items": items, "total": total, "page": page, "size": size}


def _owned(conn, user, sale_id):
    row = conn.execute(
        f"SELECT s.*, o.order_no AS order_no, o.remark AS order_remark FROM sales_details s{_JOIN}"
        " WHERE s.sale_id=? AND s.owner_user_id=?",
        (sale_id, user["user_id"])).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="明细不存在")
    return dict(row)


def _owned_order(conn, user, order_id):
    row = conn.execute("SELECT * FROM sales_orders WHERE order_id=? AND owner_user_id=?",
                       (order_id, user["user_id"])).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="订单不存在")
    return dict(row)


def _ensure_order(conn, user, customer_id, order_no="", remark=""):
    """按订单号复用（同一账号+客户+订单号），否则新建；返回 order_id。"""
    uid = user["user_id"]
    order_no = (order_no or "").strip()
    if order_no:
        row = conn.execute(
            """SELECT * FROM sales_orders WHERE owner_user_id=?
               AND COALESCE(customer_id,'')=COALESCE(?,'') AND order_no=? ORDER BY order_id DESC LIMIT 1""",
            (uid, customer_id, order_no)).fetchone()
        if row:
            if remark:
                conn.execute("UPDATE sales_orders SET remark=?,updated_at=datetime('now','localtime') WHERE order_id=?",
                             (remark, row["order_id"]))
            return row["order_id"]
    new_no = order_no or sv.next_order_no(conn, uid)
    cur = conn.execute(
        "INSERT INTO sales_orders(owner_user_id,customer_id,order_no,remark) VALUES(?,?,?,?)",
        (uid, customer_id, new_no, remark or ""))
    return cur.lastrowid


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
    data.setdefault("province", cust.get("province") or "")
    return cust


FIELDS = list(sv.EDITABLE_FIELDS) + list(sv.COMPUTED_FIELDS) + ["customer_name", "order_id"]


# ---------------- 扁平列表（兼容） ----------------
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


# ---------------- 三层结构：客户 → 订单 → 商品 ----------------
@router.get("/sales/grouped")
def grouped_sales(keyword: str = "", receive: str = "", ship: str = "", invoice: str = "",
                  commission: str = "", cmonth: str = "", page: int = 1, size: int = 20,
                  owner: str = "", user=Depends(get_current_user)):
    with db() as conn:
        user = view_user(conn, user, owner)
        uid = user["user_id"]
        kw = dict(keyword=keyword, receive=receive, ship=ship, invoice=invoice,
                  commission=commission, cmonth=cmonth)
        sql, args = _where(user, **kw)
        base = (f"SELECT s.customer_id AS cid, s.customer_name AS cname FROM sales_details s{_JOIN}{sql}"
                " GROUP BY s.customer_id, s.customer_name")
        total = conn.execute(f"SELECT COUNT(*) FROM ({base})", args).fetchone()[0]
        size = max(1, min(int(size or 20), 200))
        page = max(1, int(page or 1))
        off = (page - 1) * size
        cust_rows = conn.execute(
            base + " ORDER BY cname, cid LIMIT ? OFFSET ?", args + [size, off]).fetchall()
        cids = [r["cid"] for r in cust_rows if r["cid"]]
        cust_info = {}
        if cids:
            marks = ",".join("?" for _ in cids)
            for r in conn.execute(
                    f"SELECT customer_id,customer_unit,province FROM customers"
                    f" WHERE owner_user_id=? AND customer_id IN ({marks})", [uid] + cids).fetchall():
                cust_info[r["customer_id"]] = dict(r)
        items_out = []
        for cr in cust_rows:
            cid = cr["cid"] or ""
            # 该客户下「命中筛选」的商品
            s2, a2 = _where(user, **kw)
            hit = conn.execute(
                f"SELECT s.*, o.order_no AS order_no, o.remark AS order_remark FROM sales_details s{_JOIN}"
                f"{s2} AND COALESCE(s.customer_id,'')=? ORDER BY s.sale_id", a2 + [cid]).fetchall()
            order_ids = []
            for r in hit:
                if r["order_id"] and r["order_id"] not in order_ids:
                    order_ids.append(r["order_id"])
            orders = []
            all_items = []
            if order_ids:
                marks = ",".join("?" for _ in order_ids)
                orows = conn.execute(
                    f"SELECT o.* FROM sales_orders o WHERE o.order_id IN ({marks}) AND o.owner_user_id=?"
                    f" ORDER BY o.order_id DESC", list(order_ids) + [uid]).fetchall()
                for o in orows:
                    irows = conn.execute(
                        f"SELECT s.* FROM sales_details s WHERE s.order_id=? AND s.owner_user_id=?"
                        " ORDER BY s.sale_id", (o["order_id"], uid)).fetchall()
                    its = [_serialize(r) for r in irows]
                    all_items.extend(its)
                    orders.append(_serialize_order(dict(o), its))
            info = cust_info.get(cid, {})
            cust_tags = sv.merge_tags(*[o["tags"] for o in orders])
            amounts = [it.get("sale_amount") for it in all_items if it.get("sale_amount") is not None]
            recvs = [it.get("receive_amount") for it in all_items if it.get("receive_amount") is not None]
            contracts = [str(it.get("contract_date")) for it in all_items if it.get("contract_date")]
            items_out.append({
                "customer_id": cid,
                "customer_name": cr["cname"] or "",
                "customer_unit": info.get("customer_unit") or "",
                "province": info.get("province") or (all_items[0].get("province") if all_items else "") or "",
                "tags": cust_tags,
                "order_count": len(orders),
                "item_count": len(all_items),
                "sale_amount": round(sum(amounts), 2) if amounts else None,
                "receive_amount": round(sum(recvs), 2) if recvs else None,
                "last_contract_date": max(contracts) if contracts else "",
                "orders": orders,
            })
    return {"items": items_out, "total": total, "page": page, "size": size,
            "readonly": bool(user.get("readonly")),
            "scope_user": {"user_id": user["user_id"], "display_name": user.get("display_name")}}


# ---------------- 订单 ----------------
@router.post("/sales/orders")
def create_order(payload: dict, user=Depends(get_current_user)):
    with db() as conn:
        _writable(user)
        data = dict(payload or {})
        cust = _resolve_customer(conn, user, data)
        order_no = str(data.get("order_no") or "").strip()
        if order_no:
            exist = conn.execute(
                """SELECT order_id FROM sales_orders WHERE owner_user_id=? AND COALESCE(customer_id,'')=COALESCE(?,'')
                   AND order_no=?""", (user["user_id"], cust["customer_id"], order_no)).fetchone()
            if exist:
                raise HTTPException(status_code=400, detail=f"订单号「{order_no}」已存在")
        order_id = _ensure_order(conn, user, cust["customer_id"], order_no,
                                 str(data.get("remark") or "").strip())
        log_action(conn, user["user_id"], "新增销售订单", "sales_orders", order_id, cust["customer_name"])
        row = conn.execute("SELECT * FROM sales_orders WHERE order_id=?", (order_id,)).fetchone()
    return {"ok": True, "item": _serialize_order(dict(row), [])}


@router.put("/sales/orders/{order_id}")
def update_order(order_id: int, payload: dict, user=Depends(get_current_user)):
    with db() as conn:
        _writable(user)
        old = _owned_order(conn, user, order_id)
        data = dict(payload or {})
        sets, args = [], []
        if "order_no" in data:
            no = str(data.get("order_no") or "").strip()
            if not no:
                raise HTTPException(status_code=400, detail="订单号不能为空")
            dup = conn.execute(
                """SELECT 1 FROM sales_orders WHERE owner_user_id=? AND order_no=? AND order_id<>?
                   AND COALESCE(customer_id,'')=COALESCE(?,'')""",
                (user["user_id"], no, order_id, old["customer_id"])).fetchone()
            if dup:
                raise HTTPException(status_code=400, detail=f"订单号「{no}」已存在")
            sets.append("order_no=?"); args.append(no)
        if "remark" in data:
            sets.append("remark=?"); args.append(str(data.get("remark") or "").strip())
        if sets:
            sets.append("updated_at=datetime('now','localtime')")
            conn.execute(f"UPDATE sales_orders SET {','.join(sets)} WHERE order_id=?", args + [order_id])
            log_action(conn, user["user_id"], "修改销售订单", "sales_orders", order_id, old.get("order_no"))
        row = conn.execute("SELECT * FROM sales_orders WHERE order_id=?", (order_id,)).fetchone()
        items = [_serialize(r) for r in conn.execute(
            "SELECT * FROM sales_details WHERE order_id=? AND owner_user_id=? ORDER BY sale_id",
            (order_id, user["user_id"])).fetchall()]
    return {"ok": True, "item": _serialize_order(dict(row), items)}


@router.delete("/sales/orders/{order_id}")
def delete_order(order_id: int, user=Depends(get_current_user)):
    with db() as conn:
        _writable(user)
        old = _owned_order(conn, user, order_id)
        cnt = conn.execute("SELECT COUNT(*) c FROM sales_details WHERE order_id=? AND owner_user_id=?",
                           (order_id, user["user_id"])).fetchone()["c"]
        conn.execute("DELETE FROM sales_details WHERE order_id=? AND owner_user_id=?",
                     (order_id, user["user_id"]))
        conn.execute("DELETE FROM sales_orders WHERE order_id=? AND owner_user_id=?",
                     (order_id, user["user_id"]))
        log_action(conn, user["user_id"], "删除销售订单", "sales_orders", order_id,
                   f"{old.get('order_no')}（含 {cnt} 个商品）")
    return {"ok": True, "deleted_items": cnt}


# ---------------- 明细（商品） ----------------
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
        _writable(user)
        data = dict(payload or {})
        order_id = None
        order = None
        if data.get("order_id") not in (None, "", 0):
            try:
                order_id = int(data["order_id"])
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="订单号不合法")
            order = _owned_order(conn, user, order_id)
            # 在已有订单内加商品时可以只传 order_id，客户自动取订单的客户
            if not data.get("customer_id") and not data.get("customer_name"):
                data["customer_id"] = order.get("customer_id")
        cust = _resolve_customer(conn, user, data)
        if order is not None:
            if (order.get("customer_id") or "") != (cust["customer_id"] or ""):
                raise HTTPException(status_code=400, detail="订单与客户不一致")
        else:
            order_id = _ensure_order(conn, user, cust["customer_id"],
                                     str(data.get("order_no") or "").strip(),
                                     str(data.get("order_remark") or "").strip())
        merged = dict(sv.clean(data))
        merged["customer_id"] = data["customer_id"]
        merged["customer_name"] = data["customer_name"]
        merged["order_id"] = order_id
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
    return {"ok": True, "item": _serialize(row), "order_id": order_id}


@router.put("/sales/{sale_id}")
def update_sale(sale_id: int, payload: dict, user=Depends(get_current_user)):
    with db() as conn:
        _writable(user)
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
        if data.get("order_id") not in (None, "", 0):
            try:
                new_oid = int(data["order_id"])
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="订单号不合法")
            order = _owned_order(conn, user, new_oid)
            if (order.get("customer_id") or "") != (merged["customer_id"] or ""):
                raise HTTPException(status_code=400, detail="订单与客户不一致")
            merged["order_id"] = new_oid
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
        _writable(user)
        row = _owned(conn, user, sale_id)
        conn.execute("DELETE FROM sales_details WHERE sale_id=?", (sale_id,))
        # 订单下没有商品了则一并删除，避免留下空订单
        oid = row.get("order_id")
        if oid:
            left = conn.execute("SELECT COUNT(*) c FROM sales_details WHERE order_id=? AND owner_user_id=?",
                                (oid, user["user_id"])).fetchone()["c"]
            if left == 0:
                conn.execute("DELETE FROM sales_orders WHERE order_id=? AND owner_user_id=?",
                             (oid, user["user_id"]))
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
                f"SELECT s.*, o.order_no AS order_no FROM sales_details s{_JOIN}"
                f" WHERE s.owner_user_id=? AND s.sale_id IN ({marks}) ORDER BY s.sale_id",
                [user["user_id"]] + id_list).fetchall()
        else:
            sql, args = _where(user, keyword=keyword, receive=receive, ship=ship,
                               invoice=invoice, commission=commission, cmonth=cmonth)
            rows = conn.execute(
                f"SELECT s.*, o.order_no AS order_no FROM sales_details s{_JOIN}{sql} ORDER BY s.sale_id",
                args).fetchall()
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
    _writable(user)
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
    _writable(user)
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
    # 按「客户 + 订单号」分组；没有订单号时按「客户 + 客户合同日期」分组，一个分组一个订单
    groups = {}
    for rec in records:
        no = str(rec.get("order_no") or "").strip()
        key = (rec.get("customer_id"), no or ("date:" + str(rec.get("contract_date") or "")))
        groups.setdefault(key, []).append(rec)
    cols = ["order_id"] + list(sv.EDITABLE_FIELDS) + list(sv.COMPUTED_FIELDS) + ["customer_name"]
    with db() as conn:
        for (cid, key), recs in groups.items():
            order_no = "" if key.startswith("date:") else key
            order_id = _ensure_order(conn, user, cid, order_no)
            for rec in recs:
                rec["order_id"] = order_id
                values = [user["user_id"]] + [rec.get(c) for c in cols]
                conn.execute(
                    "INSERT INTO sales_details(" + ",".join(["owner_user_id"] + cols) + ") VALUES(" + ",".join("?" for _ in values) + ")",
                    values)
        log_action(conn, user["user_id"], "导入销售明细", "sales_details", None,
                   note + f"（{len(groups)} 个订单）")
    hard = [e for e in errors if not e.get("warning")]
    return {"ok": True, "imported": len(records), "failed": len(hard), "orders": len(groups),
            "errors": (hard + [e for e in errors if e.get("warning")])[:30]}
