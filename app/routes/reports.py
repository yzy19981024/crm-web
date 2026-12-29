"""统计报表：多维度聚合（按数据权限范围）。"""
from datetime import date

from fastapi import APIRouter, Depends

from app.database import db, rows
from app.deps import get_current_user
from app.routes._util import view_user

router = APIRouter(prefix="/api", tags=["reports"])


def _scope(user, alias="c"):
    if user.get("role") == "admin":
        return "", []
    return f" AND {alias}.owner_user_id = ? ", [user["user_id"]]


@router.get("/reports")
def reports(owner: str = "", user=Depends(get_current_user)):
    with db() as conn:
        user = view_user(conn, user, owner)
        sw, sa = _scope(user)
        total = conn.execute(f"SELECT COUNT(*) c FROM customers c WHERE c.status='active'{sw}", sa).fetchone()["c"]
        comm_total = conn.execute(
            f"SELECT COUNT(*) c FROM communications m JOIN customers c ON c.customer_id=m.customer_id WHERE 1=1{sw}", sa).fetchone()["c"]
        no_comm = conn.execute(
            f"""SELECT COUNT(*) c FROM customers c WHERE c.status='active'
                AND NOT EXISTS(SELECT 1 FROM communications m WHERE m.customer_id=c.customer_id){sw}""", sa).fetchone()["c"]
        grade = [dict(k=r[0], v=r[1]) for r in conn.execute(
            f"SELECT c.grade,COUNT(*) FROM customers c WHERE c.status='active'{sw} GROUP BY c.grade ORDER BY c.grade", sa).fetchall()]
        prov = [dict(k=r[0] or "未填写", v=r[1]) for r in conn.execute(
            f"""SELECT c.province,COUNT(*) FROM customers c WHERE c.status='active'{sw.replace('owner_user_id','owner_user_id')}
                GROUP BY c.province ORDER BY COUNT(*) DESC LIMIT 12""", sa).fetchall()]
        source = [dict(k=r[0] or "未知", v=r[1]) for r in conn.execute(
            f"SELECT c.customer_source_type,COUNT(*) FROM customers c WHERE c.status='active'{sw} GROUP BY c.customer_source_type ORDER BY COUNT(*) DESC", sa).fetchall()]
        trend = [dict(k=r[0], v=r[1]) for r in conn.execute(
            f"""SELECT substr(m.communication_date,1,7) k, COUNT(*) v FROM communications m
                JOIN customers c ON c.customer_id=m.customer_id
                WHERE m.communication_date IS NOT NULL AND m.communication_date<>''{sw}
                GROUP BY k ORDER BY k""", sa).fetchall()]
        # 沟通次数分布
        buckets = [("0 次", 0, 0), ("1 次", 1, 1), ("2 次", 2, 2), ("3-4 次", 3, 4), ("5 次以上", 5, 99999)]
        comm_dist = []
        for label, lo, hi in buckets:
            n = conn.execute(
                f"SELECT COUNT(*) c FROM customers c WHERE c.status='active' AND c.communication_count BETWEEN ? AND ?{sw}",
                [lo, hi] + sa).fetchone()["c"]
            comm_dist.append(dict(k=label, v=n))
        # 通话结果分布
        result = [dict(k=r[0] or "未标注", v=r[1]) for r in conn.execute(
            f"""SELECT m.contact_result,COUNT(*) FROM communications m JOIN customers c ON c.customer_id=m.customer_id
                WHERE 1=1{sw} GROUP BY m.contact_result ORDER BY COUNT(*) DESC LIMIT 8""", sa).fetchall()]
        # 距最后沟通天数分布（今天按系统日期）
        gaps = [("从未联系", "last_communication_date IS NULL"),
                ("30 天内", "julianday('now','localtime')-julianday(last_communication_date) < 30"),
                ("30-60 天", "julianday('now','localtime')-julianday(last_communication_date) BETWEEN 30 AND 60"),
                ("60-90 天", "julianday('now','localtime')-julianday(last_communication_date) BETWEEN 60 AND 90"),
                ("90 天以上", "julianday('now','localtime')-julianday(last_communication_date) > 90")]
        gap_dist = []
        for label, cond in gaps:
            n = conn.execute(f"SELECT COUNT(*) c FROM customers c WHERE c.status='active' AND {cond}{sw}", sa).fetchone()["c"]
            gap_dist.append(dict(k=label, v=n))
        top = [dict(customer_id=r[0], customer_name=r[1], grade=r[2], v=r[3]) for r in conn.execute(
            f"""SELECT c.customer_id,c.customer_name,c.grade,c.communication_count FROM customers c
                WHERE c.status='active'{sw} ORDER BY c.communication_count DESC, c.customer_name LIMIT 8""", sa).fetchall()]
        today = conn.execute(
            f"""SELECT COUNT(DISTINCT m.customer_id) c FROM communications m JOIN customers c ON c.customer_id=m.customer_id
                WHERE m.communication_date = date('now','localtime'){sw}""", sa).fetchone()["c"]
        month = conn.execute(
            f"""SELECT COUNT(DISTINCT m.customer_id) c FROM communications m JOIN customers c ON c.customer_id=m.customer_id
                WHERE substr(m.communication_date,1,7) = strftime('%Y-%m','now','localtime'){sw}""", sa).fetchone()["c"]
        def _delta(period):
            if period == "today":
                cond, args0 = "date(g.changed_at)=date('now','localtime')", []
            else:
                cond, args0 = "substr(g.changed_at,1,7)=strftime('%Y-%m','now','localtime')", []
            out = {gg: {"up": 0, "down": 0} for gg in ("A", "B", "C", "D")}
            for r in conn.execute(
                    f"""SELECT g.new_grade gg,COUNT(*) n FROM grade_changes g
                        JOIN customers c ON c.customer_id=g.customer_id
                        WHERE g.new_grade IS NOT NULL AND {cond}{sw} GROUP BY g.new_grade""", args0 + sa).fetchall():
                if r[0] in out:
                    out[r[0]]["up"] = r[1]
            for r in conn.execute(
                    f"""SELECT g.old_grade gg,COUNT(*) n FROM grade_changes g
                        JOIN customers c ON c.customer_id=g.customer_id
                        WHERE g.old_grade IS NOT NULL AND {cond}{sw} GROUP BY g.old_grade""", args0 + sa).fetchall():
                if r[0] in out:
                    out[r[0]]["down"] = r[1]
            return out
        grade_delta = {"today": _delta("today"), "month": _delta("month")}
        # 销售/回款/利润趋势（按客户合同日期归月；回款=当月合同明细已收金额，未回款=差额未收）
        sws, _ = _scope(user, "s")
        st = conn.execute(
            f"""SELECT substr(s.contract_date,1,7) k,
                    SUM(COALESCE(s.sale_amount,0)) sales,
                    SUM(COALESCE(s.receive_amount,0)) recv,
                    SUM(CASE WHEN COALESCE(s.receive_amount,0) < COALESCE(s.sale_amount,0)
                             THEN COALESCE(s.sale_amount,0)-COALESCE(s.receive_amount,0) ELSE 0 END) unpaid,
                    SUM(COALESCE(s.profit,0)) profit,
                    SUM(COALESCE(s.commission_payable,0)) commission
                FROM sales_details s
                WHERE s.contract_date IS NOT NULL AND s.contract_date <> ''{sws}
                GROUP BY k ORDER BY k""", sa).fetchall()
        sales_total = {
            "sales": round(sum(r["sales"] for r in st), 2),
            "receive": round(sum(r["recv"] for r in st), 2),
            "unpaid": round(sum(r["unpaid"] for r in st), 2),
            "profit": round(sum(r["profit"] for r in st), 2),
            "commission": round(sum(r["commission"] for r in st), 2),
        }
        sales_trend = []
        if st:
            by = {r["k"]: r for r in st}
            y, m = int(st[0]["k"][:4]), int(st[0]["k"][5:7])
            ey, em = int(st[-1]["k"][:4]), int(st[-1]["k"][5:7])
            while (y, m) <= (ey, em):
                k = f"{y:04d}-{m:02d}"
                r = by.get(k)
                sales_trend.append({
                    "k": k,
                    "sales": round(r["sales"], 2) if r else 0,
                    "receive": round(r["recv"], 2) if r else 0,
                    "unpaid": round(r["unpaid"], 2) if r else 0,
                    "profit": round(r["profit"], 2) if r else 0,
                    "commission": round(r["commission"], 2) if r else 0,
                })
                m += 1
                if m > 12:
                    y, m = y + 1, 1
    return {
        "kpis": {"total_customers": total, "total_communications": comm_total, "no_comm_customers": no_comm,
                 "avg_comm": round(comm_total / max(1, total - no_comm), 2)},
        "grade": grade, "province": prov, "source": source, "trend": trend, "comm_dist": comm_dist,
        "contact_result": result, "gap_dist": gap_dist, "top_customers": top,
        "grade_delta": grade_delta,
        "sales_trend": sales_trend,
        "sales_trend_total": sales_total,
        "today_contacted": today, "month_contacted": month,
        "today": __import__("datetime").date.today().isoformat(),
        "month": __import__("datetime").date.today().strftime("%Y-%m"),
    }


@router.get("/reports/contacted-today")
def contacted_today(owner: str = "", user=Depends(get_current_user)):
    """今日联系过的客户清单（每日推荐页「今日联系客户」标签页用）。

    返回每位客户 + 其当天全部沟通记录；下载走 /api/export-standard?contacted_on=今日，
    与统计报表「今日联系客户」下载完全一致。
    """
    d = date.today().isoformat()
    with db() as conn:
        user = view_user(conn, user, owner)
        sw, sa = _scope(user)
        items = rows(conn.execute(
            f"""SELECT c.customer_id, c.customer_name, c.customer_unit, c.phone_raw, c.province, c.city,
                       c.grade, c.communication_count, c.last_communication_date,
                       (SELECT GROUP_CONCAT(t.name,'、') FROM customer_tags ct JOIN tags t ON t.tag_id=ct.tag_id
                         WHERE ct.customer_id=c.customer_id) AS tag_names,
                       (SELECT COUNT(*) FROM communications m2
                         WHERE m2.customer_id=c.customer_id AND m2.communication_date=?) AS today_count
                FROM customers c
                WHERE c.status='active' AND EXISTS(
                    SELECT 1 FROM communications m WHERE m.customer_id=c.customer_id AND m.communication_date=?)
                  {sw}
                ORDER BY today_count DESC, c.customer_name""", [d, d] + sa))
        comms = rows(conn.execute(
            f"""SELECT m.customer_id, m.round_number, m.communication_date, m.content, m.contact_result,
                       m.grade_after, m.next_follow_up_date
                FROM communications m JOIN customers c ON c.customer_id=m.customer_id
                WHERE m.communication_date=?{sw}
                ORDER BY m.customer_id, m.round_number""", [d] + sa))
    by = {}
    for m in comms:
        by.setdefault(m["customer_id"], []).append(m)
    for it in items:
        it["today_comms"] = by.get(it["customer_id"], [])
    return {"date": d, "count": len(items), "items": items}
