"""统计报表：多维度聚合（按数据权限范围）。"""
from fastapi import APIRouter, Depends

from app.database import db
from app.deps import get_current_user

router = APIRouter(prefix="/api", tags=["reports"])


def _scope(user, alias="c"):
    if user.get("role") == "admin":
        return "", []
    return f" AND {alias}.owner_user_id = ? ", [user["user_id"]]


@router.get("/reports")
def reports(user=Depends(get_current_user)):
    with db() as conn:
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
        owners = [dict(k=r[0] or "未分配", v=r[1]) for r in conn.execute(
            "SELECT u.display_name,COUNT(c.customer_id) FROM customers c LEFT JOIN users u ON u.user_id=c.owner_user_id "
            "WHERE c.status='active' GROUP BY c.owner_user_id ORDER BY COUNT(c.customer_id) DESC").fetchall()]
    return {
        "kpis": {"total_customers": total, "total_communications": comm_total, "no_comm_customers": no_comm,
                 "avg_comm": round(comm_total / max(1, total - no_comm), 2)},
        "grade": grade, "province": prov, "source": source, "trend": trend, "comm_dist": comm_dist,
        "contact_result": result, "gap_dist": gap_dist, "top_customers": top,
        "owners": owners if user.get("role") == "admin" else [],
        "today_contacted": today, "month_contacted": month,
        "today": __import__("datetime").date.today().isoformat(),
        "month": __import__("datetime").date.today().strftime("%Y-%m"),
    }
