"""导出：单客户沟通记录、批量沟通记录。"""
import io
from urllib.parse import quote

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from openpyxl import Workbook

from app.database import db
from app.deps import get_current_user
from app.routes._util import get_owned_customer, view_user
from app.services.customer_service import query_customers
from app.services.excel_service import _autosize, _write_header

router = APIRouter(prefix="/api", tags=["exports"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _xlsx_resp(wb, filename):
    buf = io.BytesIO(); wb.save(buf)
    return Response(buf.getvalue(), media_type=XLSX,
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename)})


def _daily_export_name(label: str) -> str:
    """标准表文件名：yyyy-mm-dd客户沟通记录（n）.xlsx。

    文件名不允许出现 "/"（macOS/Windows 会当作路径分隔符），故日期用 "-" 连接；
    n 为当天该类导出的流水号（所有用户共享，避免同名覆盖）。
    """
    key = f"{label}|客户沟通记录"
    with db() as conn:
        row = conn.execute("SELECT seq FROM export_counters WHERE key=?", (key,)).fetchone()
        seq = (row["seq"] if row else 0) + 1
        conn.execute(
            "INSERT INTO export_counters(key,seq) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET seq=excluded.seq",
            (key, seq),
        )
    return f"{label}客户沟通记录（{seq}）.xlsx"


@router.get("/customers/{cid}/communications/export")
def export_customer_comms(cid: str, owner: str = "", user=Depends(get_current_user)):
    with db() as conn:
        su = view_user(conn, user, owner)
        cust = get_owned_customer(conn, su, cid)
        comms = [dict(r) for r in conn.execute(
            "SELECT * FROM communications WHERE customer_id=? ORDER BY round_number", (cid,)).fetchall()]
        atts = [dict(r) for r in conn.execute(
            "SELECT communication_id,filename FROM communication_attachments WHERE customer_id=? ORDER BY attachment_id", (cid,)).fetchall()]
    by_comm = {}
    for a in atts:
        by_comm.setdefault(a["communication_id"], []).append(a["filename"])
    wb = Workbook(); ws = wb.active; ws.title = "沟通记录"
    cols = ["客户编号", "客户名称", "轮次", "沟通日期", "沟通内容", "通话结果", "分级(沟通后)", "下次跟进", "附件数", "附件清单"]
    _write_header(ws, cols)
    for m in comms:
        files = by_comm.get(m["communication_id"], [])
        ws.append([cust["customer_id"], cust["customer_name"], m["round_number"], m["communication_date"],
                   m["content"], m["contact_result"], m["grade_after"], m["next_follow_up_date"],
                   len(files), "；".join(files)])
    _autosize(ws)
    name = f"沟通记录_{cust['customer_name'][:20]}_{cid}.xlsx"
    return _xlsx_resp(wb, name)


@router.get("/export-communications")
def export_communications(scope: str = "all", keyword: str = "", province: str = "", city: str = "",
                          source: str = "", grades: str = "", date_from: str = "", date_to: str = "",
                          comm_min: str = "", comm_max: str = "", owner: str = "",
                          user=Depends(get_current_user)):
    filters = dict(keyword=keyword, province=province, city=city, source=source, grades=grades,
                   date_from=date_from, date_to=date_to, comm_min=comm_min, comm_max=comm_max,
                   page=1, size=100000)
    with db() as conn:
        su = view_user(conn, user, owner)
        cust_rows, _ = query_customers(conn, su, filters)
        ids = [r["customer_id"] for r in cust_rows]
        cust_map = {r["customer_id"]: r for r in cust_rows}
        comms = []
        if ids:
            q = ",".join(["?"] * len(ids))
            comms = [dict(r) for r in conn.execute(
                f"SELECT * FROM communications WHERE customer_id IN ({q}) ORDER BY customer_id, round_number", ids).fetchall()]
            atts = [dict(r) for r in conn.execute(
                f"SELECT communication_id,filename FROM communication_attachments WHERE customer_id IN ({q}) ORDER BY attachment_id", ids).fetchall()]
        else:
            atts = []
    by_comm = {}
    for a in atts:
        by_comm.setdefault(a["communication_id"], []).append(a["filename"])
    wb = Workbook(); ws = wb.active; ws.title = "客户沟通记录"
    cols = ["客户编号", "客户名称", "省份", "城市", "分级", "负责人", "轮次", "沟通日期", "沟通内容",
            "通话结果", "分级(沟通后)", "下次跟进", "附件数", "附件清单"]
    _write_header(ws, cols)
    for m in comms:
        c = cust_map.get(m["customer_id"], {})
        files = by_comm.get(m["communication_id"], [])
        ws.append([m["customer_id"], c.get("customer_name"), c.get("province"), c.get("city"), c.get("grade"),
                   c.get("owner_name"), m["round_number"], m["communication_date"], m["content"],
                   m["contact_result"], m["grade_after"], m["next_follow_up_date"], len(files), "；".join(files)])
    _autosize(ws)
    return _xlsx_resp(wb, "客户沟通记录导出.xlsx")


@router.get("/export-standard")
def export_standard(scope: str = "all", keyword: str = "", province: str = "", city: str = "",
                    source: str = "", data_source: str = "", grades: str = "", date_from: str = "",
                    date_to: str = "", comm_min: str = "", comm_max: str = "",
                    contacted_on: str = "", contacted_month: str = "",
                    owner: str = "", user=Depends(get_current_user)):
    """标准导出：按客户合并沟通记录。

    列：客户名称、客户单位、联系电话、省份、城市、地址、客户分级、标签、
        沟通次数、最新沟通时间、沟通汇总
    沟通汇总格式：`a沟通日期：a沟通内容   b沟通日期：b沟通内容   c沟通日期：c沟通内容`
    """
    from openpyxl import Workbook
    from app.services.customer_service import query_customers
    from app.services.excel_service import _autosize, _write_header

    filters = dict(keyword=keyword, province=province, city=city, source=source, data_source=data_source,
                   grades=grades, date_from=date_from, date_to=date_to, comm_min=comm_min,
                   comm_max=comm_max, page=1, size=100000)
    if contacted_on:
        filters["contacted_on"] = contacted_on
    if contacted_month:
        filters["contacted_month"] = contacted_month
    with db() as conn:
        su = view_user(conn, user, owner)
        cust_rows, _ = query_customers(conn, su, filters)
        ids = [r["customer_id"] for r in cust_rows]
        comms = {}
        if ids:
            q = ",".join(["?"] * len(ids))
            for r in conn.execute(
                    f"""SELECT customer_id,communication_date,content FROM communications
                        WHERE customer_id IN ({q}) ORDER BY (communication_date IS NULL), communication_date, round_number""",
                    ids).fetchall():
                comms.setdefault(r["customer_id"], []).append(dict(r))
    wb = Workbook(); ws = wb.active; ws.title = "标准导出"
    cols = ["客户名称", "客户单位", "联系电话", "省份", "城市", "地址", "客户分级", "标签",
            "沟通次数", "最新沟通时间", "沟通汇总"]
    _write_header(ws, cols)
    for c in cust_rows:
        items = comms.get(c["customer_id"], [])
        parts = []
        for m in items:
            d = (m["communication_date"] or "").strip()
            txt = (m["content"] or "").strip().replace("\n", " ")
            parts.append((d + "：" if d else "") + txt)
        summary = "   ".join(parts)          # 三个空格分隔
        latest = max([m["communication_date"] for m in items if m["communication_date"]], default="")
        ws.append([c["customer_name"], c["customer_unit"], c["phone_raw"], c["province"], c["city"],
                   c["address"], c["grade"], c.get("tag_names") or "",
                   len(items), latest or "", summary])
    _autosize(ws)
    if contacted_on:
        return _xlsx_resp(wb, _daily_export_name(contacted_on.strip().replace("/", "-")))
    if contacted_month:
        return _xlsx_resp(wb, _daily_export_name(contacted_month.strip().replace("/", "-")))
    return _xlsx_resp(wb, "标准导出_客户沟通合并.xlsx")
