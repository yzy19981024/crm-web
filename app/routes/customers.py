"""客户与沟通记录 CRUD、筛选、搜索。"""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException

from app.database import db, log_action
from app.deps import get_current_user
from app.routes._util import can_edit, get_owned_customer, view_user
from app.services.customer_service import (
    digits, next_communication_id, next_customer_id, next_round, query_customers, recalc_stats,
)

router = APIRouter(prefix="/api", tags=["customers"])

GRADES = {"A", "B", "C", "D"}


def _clean_grade(g, default="C"):
    g = (g or "").strip().upper()
    return g if g in GRADES else default


def _log_grade_change(conn, customer_id, old_grade, new_grade, user_id, source="手动修改"):
    new_grade = _clean_grade(new_grade)
    old_grade = _clean_grade(old_grade) if old_grade else None
    if old_grade == new_grade:
        return
    conn.execute(
        "INSERT INTO grade_changes(customer_id,old_grade,new_grade,changed_by,source) VALUES(?,?,?,?,?)",
        (customer_id, old_grade, new_grade, user_id, source))


@router.get("/customers")
def list_customers(keyword: str = "", province: str = "", city: str = "", source: str = "",
                   data_source: str = "", grades: str = "", date_from: str = "", date_to: str = "",
                   comm_min: str = "", comm_max: str = "", sort: str = "grade",
                   page: int = 1, size: int = 20, owner: str = "", user=Depends(get_current_user)):
    size = min(max(1, size), 200)
    f = dict(keyword=keyword, province=province, city=city, source=source, data_source=data_source, grades=grades,
             date_from=date_from, date_to=date_to, comm_min=comm_min, comm_max=comm_max, sort=sort,
             page=page, size=size)
    with db() as conn:
        su = view_user(conn, user, owner)
        rows, total = query_customers(conn, su, f)
    return {"items": rows, "total": total, "page": page, "size": size, "scope_user": su.get("display_name") or su.get("username")}


@router.get("/customers/meta")
def customers_meta(owner: str = "", user=Depends(get_current_user)):
    with db() as conn:
        su = view_user(conn, user, owner)
        scope = "WHERE c.owner_user_id=?"
        args = [su["user_id"]]
        provs = [r[0] for r in conn.execute(f"SELECT DISTINCT province FROM customers c {scope} AND province IS NOT NULL AND province<>'' ORDER BY province", args)]
        cities = [r[0] for r in conn.execute(f"SELECT DISTINCT city FROM customers c {scope} AND city IS NOT NULL AND city<>'' ORDER BY city", args)]
        sources = [r[0] for r in conn.execute(f"SELECT DISTINCT customer_source_type FROM customers c {scope} AND customer_source_type IS NOT NULL AND customer_source_type<>'' ORDER BY customer_source_type", args)]
        _raw_ds = [r[0] for r in conn.execute(f"SELECT data_source FROM customers c {scope} AND data_source IS NOT NULL AND data_source<>''", args)]
        _ds = set()
        for _v in _raw_ds:
            for _part in str(_v).split(" / "):
                _p = _part.strip()
                if _p:
                    _ds.add(_p)
        data_sources = sorted(_ds)
        grades = {r[0]: r[1] for r in conn.execute(f"SELECT grade,COUNT(*) FROM customers c {scope} AND status='active' GROUP BY grade", args)}
    return {"provinces": provs, "cities": cities, "sources": sources, "data_sources": data_sources, "grades": grades}


@router.get("/customers/{customer_id}")
def get_customer(customer_id: str, owner: str = "", user=Depends(get_current_user)):
    with db() as conn:
        su = view_user(conn, user, owner)
        cust = get_owned_customer(conn, su, customer_id)
        comms = [dict(r) for r in conn.execute(
            "SELECT * FROM communications WHERE customer_id=? ORDER BY round_number", (customer_id,)).fetchall()]
        atts = [dict(r) for r in conn.execute(
            "SELECT attachment_id,communication_id,filename,size,mime,created_at FROM communication_attachments WHERE customer_id=? ORDER BY attachment_id",
            (customer_id,)).fetchall()]
    by = {}
    for a in atts:
        by.setdefault(a["communication_id"], []).append(a)
    for m in comms:
        m["attachments"] = by.get(m["communication_id"], [])
    from app.routes.tags import tags_of
    with db() as conn:
        cust["tags"] = tags_of(conn, customer_id)
    return {"customer": cust, "communications": comms}


@router.post("/customers")
def create_customer(data: dict, user=Depends(get_current_user)):
    name = (data.get("customer_name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="客户名称必填")
    owner = user["user_id"]
    if user.get("role") == "admin" and data.get("owner_user_id"):
        owner = int(data["owner_user_id"])
    with db() as conn:
        cid = next_customer_id(conn)
        phone = (data.get("phone_raw") or "").strip()
        conn.execute(
            """INSERT INTO customers(customer_id,customer_name,customer_unit,data_source,province,city,address,contact_name,phone_raw,
                phone_normalized,customer_source_type,source_types,instrument_models,product_families,engineer,
                grade,grade_updated_at,status,owner_user_id,note,other_info)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,datetime('now','localtime'),'active',?,?,?)""",
            (cid, name, data.get("customer_unit"), data.get("data_source"), data.get("province"), data.get("city"), data.get("address"), data.get("contact_name"),
             phone, digits(phone), data.get("customer_source_type") or "手动创建", data.get("source_types"),
             data.get("instrument_models"), data.get("product_families"), data.get("engineer"),
             _clean_grade(data.get("grade")), owner, data.get("note"), data.get("other_info")),
        )
        log_action(conn, user["user_id"], "新增客户", "customers", cid, name)
    return {"ok": True, "customer_id": cid}


@router.put("/customers/{customer_id}")
def update_customer(customer_id: str, data: dict, user=Depends(get_current_user)):
    with db() as conn:
        cust = get_owned_customer(conn, user, customer_id)
        if not can_edit(cust, user):
            raise HTTPException(status_code=403, detail="无权修改该客户")
        fields, vals = [], []
        for key in ["customer_name", "customer_unit", "data_source", "province", "city", "address", "contact_name", "phone_raw",
                    "customer_source_type", "source_types", "instrument_models", "product_families",
                    "engineer", "note", "other_info"]:
            if key in data:
                fields.append(f"{key}=?"); vals.append(data[key])
        if "grade" in data:
            newg = _clean_grade(data["grade"])
            if newg != _clean_grade(cust.get("grade")):
                _log_grade_change(conn, customer_id, cust.get("grade"), newg, user["user_id"], "手动修改")
            fields.append("grade=?"); vals.append(newg)
            fields.append("grade_updated_at=datetime('now','localtime')")
        if "phone_raw" in data:
            fields.append("phone_normalized=?"); vals.append(digits(data["phone_raw"]))
        if "status" in data and data["status"] in ("active", "archived"):
            fields.append("status=?"); vals.append(data["status"])
        if user.get("role") == "admin" and data.get("owner_user_id"):
            fields.append("owner_user_id=?"); vals.append(int(data["owner_user_id"]))
        if not fields:
            return {"ok": True}
        fields.append("updated_at=datetime('now','localtime')")
        conn.execute(f"UPDATE customers SET {','.join(fields)} WHERE customer_id=?", vals + [customer_id])
        log_action(conn, user["user_id"], "修改客户", "customers", customer_id, str(list(data.keys())))
    return {"ok": True}


@router.delete("/customers/{customer_id}")
def delete_customer(customer_id: str, user=Depends(get_current_user)):
    with db() as conn:
        cust = get_owned_customer(conn, user, customer_id)
        if not can_edit(cust, user):
            raise HTTPException(status_code=403, detail="无权删除该客户")
        conn.execute("UPDATE customers SET status='archived',updated_at=datetime('now','localtime') WHERE customer_id=?", (customer_id,))
        log_action(conn, user["user_id"], "删除客户", "customers", customer_id, cust["customer_name"])
    return {"ok": True}


@router.post("/customers/{customer_id}/restore")
def restore_customer(customer_id: str, user=Depends(get_current_user)):
    with db() as conn:
        cust = get_owned_customer(conn, user, customer_id)
        conn.execute("UPDATE customers SET status='active',updated_at=datetime('now','localtime') WHERE customer_id=?", (customer_id,))
        log_action(conn, user["user_id"], "恢复客户", "customers", customer_id, cust["customer_name"])
    return {"ok": True}


# ---------------- 沟通记录 ----------------
@router.get("/customers/{customer_id}/communications")
def list_comms(customer_id: str, user=Depends(get_current_user)):
    with db() as conn:
        get_owned_customer(conn, user, customer_id)
        comms = [dict(r) for r in conn.execute(
            "SELECT * FROM communications WHERE customer_id=? ORDER BY round_number", (customer_id,)).fetchall()]
    return {"items": comms}


@router.post("/customers/{customer_id}/communications")
def add_comm(customer_id: str, data: dict, user=Depends(get_current_user)):
    content = (data.get("content") or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="沟通内容必填")
    with db() as conn:
        cust = get_owned_customer(conn, user, customer_id)
        if not can_edit(cust, user):
            raise HTTPException(status_code=403, detail="无权新增")
        rn = data.get("round_number")
        try:
            rn = int(rn) if rn not in (None, "", "auto") else None
        except Exception:
            rn = None
        if not rn:
            rn = next_round(conn, customer_id)
        cid = next_communication_id(conn)
        conn.execute(
            """INSERT INTO communications(communication_id,customer_id,communication_date,round_number,
                round_explicit,content,contact_result,grade_after,next_follow_up_date,created_by)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (cid, customer_id, data.get("communication_date") or None, rn,
             "是" if data.get("round_number") not in (None, "", "auto") else "否（自动生成）",
             content, data.get("contact_result") or None, data.get("grade_after") or None,
             data.get("next_follow_up_date") or None, user["user_id"]),
        )
        if data.get("grade_after"):
            oldg = conn.execute("SELECT grade FROM customers WHERE customer_id=?", (customer_id,)).fetchone()
            _log_grade_change(conn, customer_id, oldg["grade"] if oldg else None, data["grade_after"], user["user_id"], "沟通后修改")
            conn.execute("UPDATE customers SET grade=?,grade_updated_at=datetime('now','localtime') WHERE customer_id=?",
                         (_clean_grade(data["grade_after"]), customer_id))
        recalc_stats(conn, customer_id)
        log_action(conn, user["user_id"], "新增沟通", "communications", cid, f"{customer_id} 第{rn}轮")
    return {"ok": True, "communication_id": cid, "round_number": rn}


@router.put("/communications/{communication_id}")
def update_comm(communication_id: str, data: dict, user=Depends(get_current_user)):
    with db() as conn:
        row = conn.execute("SELECT * FROM communications WHERE communication_id=?", (communication_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="沟通记录不存在")
        comm = dict(row)
        cust = get_owned_customer(conn, user, comm["customer_id"])
        if not can_edit(cust, user):
            raise HTTPException(status_code=403, detail="无权修改")
        fields, vals = [], []
        for key in ["communication_date", "content", "contact_result", "next_follow_up_date"]:
            if key in data:
                fields.append(f"{key}=?"); vals.append(data[key])
        if "round_number" in data and data["round_number"] not in (None, ""):
            fields.append("round_number=?"); vals.append(int(data["round_number"]))
        if "grade_after" in data:
            fields.append("grade_after=?"); vals.append(data["grade_after"] or None)
            if data["grade_after"]:
                oldg = conn.execute("SELECT grade FROM customers WHERE customer_id=?", (comm["customer_id"],)).fetchone()
                _log_grade_change(conn, comm["customer_id"], oldg["grade"] if oldg else None,
                                  data["grade_after"], user["user_id"], "沟通后修改")
                conn.execute("UPDATE customers SET grade=?,grade_updated_at=datetime('now','localtime') WHERE customer_id=?",
                             (_clean_grade(data["grade_after"]), comm["customer_id"]))
        if fields:
            conn.execute(f"UPDATE communications SET {','.join(fields)} WHERE communication_id=?", vals + [communication_id])
        recalc_stats(conn, comm["customer_id"])
        log_action(conn, user["user_id"], "修改沟通", "communications", communication_id, str(list(data.keys())))
    return {"ok": True}


@router.delete("/communications/{communication_id}")
def delete_comm(communication_id: str, user=Depends(get_current_user)):
    with db() as conn:
        row = conn.execute("SELECT * FROM communications WHERE communication_id=?", (communication_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="沟通记录不存在")
        comm = dict(row)
        cust = get_owned_customer(conn, user, comm["customer_id"])
        if not can_edit(cust, user):
            raise HTTPException(status_code=403, detail="无权删除")
        conn.execute("DELETE FROM communications WHERE communication_id=?", (communication_id,))
        recalc_stats(conn, comm["customer_id"])
        log_action(conn, user["user_id"], "删除沟通", "communications", communication_id, comm["customer_id"])
    return {"ok": True}
