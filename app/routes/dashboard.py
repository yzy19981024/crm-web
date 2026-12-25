"""工作台数据接口。"""
from datetime import date

from fastapi import APIRouter, Depends

from app.database import db
from app.deps import get_current_user
from app.routes._util import view_user
from app.services.recommend_service import compute

router = APIRouter(prefix="/api", tags=["dashboard"])


def _scope(user, alias="c"):
    if user.get("role") == "admin":
        return "", []
    return f" AND {alias}.owner_user_id = ? ", [user["user_id"]]


@router.get("/dashboard")
def dashboard(owner: str = "", user=Depends(get_current_user)):
    with db() as conn:
        user = view_user(conn, user, owner)
        sw, sa = _scope(user)
        total = conn.execute(f"SELECT COUNT(*) c FROM customers c WHERE c.status='active'{sw}", sa).fetchone()["c"]
        comm_total = conn.execute(
            f"SELECT COUNT(*) c FROM communications m JOIN customers c ON c.customer_id=m.customer_id WHERE 1=1{sw}", sa).fetchone()["c"]
        no_comm = conn.execute(
            f"""SELECT COUNT(*) c FROM customers c WHERE c.status='active'
                AND NOT EXISTS(SELECT 1 FROM communications m WHERE m.customer_id=c.customer_id){sw}""", sa).fetchone()["c"]
        grade = {r[0]: r[1] for r in conn.execute(
            f"SELECT c.grade,COUNT(*) FROM customers c WHERE c.status='active'{sw} GROUP BY c.grade", sa).fetchall()}
        trend = [dict(month=r[0], count=r[1]) for r in conn.execute(
            f"""SELECT substr(m.communication_date,1,7) month, COUNT(*) count
                FROM communications m JOIN customers c ON c.customer_id=m.customer_id
                WHERE m.communication_date IS NOT NULL AND m.communication_date<>''{sw}
                GROUP BY month ORDER BY month DESC LIMIT 6""", sa).fetchall()]
        trend.reverse()
    rec, rules, rec_total = compute(user)
    return {
        "total_customers": total, "total_communications": comm_total, "no_comm_customers": no_comm,
        "recommend_count": len(rec), "recommend_total": rec_total, "grade_distribution": grade, "trend": trend,
        "recommend_top": rec[:5], "rules": rules, "today": date.today().isoformat(),
    }

@router.get("/version")
def version(owner: str = "", user=Depends(get_current_user)):
    """数据版本签名：当前账号可见范围内的增删改都会改变它，供前端轮询做无感刷新。

    管理员范围=全部客户；普通账号=仅本人客户，因此别人的数据变化不会触发本人页面刷新。
    """
    with db() as conn:
        user = view_user(conn, user, owner)
        sw, sa = _scope(user)
        row = (
            conn.execute(f"SELECT COUNT(*) FROM customers c WHERE 1=1{sw}", sa).fetchone()[0],
            conn.execute(f"SELECT COUNT(*) FROM communications m JOIN customers c ON c.customer_id=m.customer_id WHERE 1=1{sw}", sa).fetchone()[0],
            conn.execute(f"SELECT COALESCE(MAX(c.updated_at),'') FROM customers c WHERE 1=1{sw}", sa).fetchone()[0],
            conn.execute(f"SELECT COALESCE(MAX(m.created_at),'') FROM communications m JOIN customers c ON c.customer_id=m.customer_id WHERE 1=1{sw}", sa).fetchone()[0],
            conn.execute(f"SELECT COALESCE(SUM(c.status='active'),0) FROM customers c WHERE 1=1{sw}", sa).fetchone()[0],
            conn.execute(f"SELECT COALESCE(MAX(m.communication_date),'') FROM communications m JOIN customers c ON c.customer_id=m.customer_id WHERE 1=1{sw}", sa).fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM tags").fetchone()[0],
            conn.execute(f"SELECT COUNT(*) FROM customer_tags ct JOIN customers c ON c.customer_id=ct.customer_id WHERE 1=1{sw}", sa).fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM todos t WHERE t.owner_user_id=?", [user["user_id"]]).fetchone()[0],
            conn.execute("SELECT COALESCE(MAX(t.updated_at),'') FROM todos t WHERE t.owner_user_id=?", [user["user_id"]]).fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM order_followups f WHERE f.owner_user_id=?", [user["user_id"]]).fetchone()[0],
            conn.execute("SELECT COALESCE(MAX(f.updated_at),'') FROM order_followups f WHERE f.owner_user_id=?", [user["user_id"]]).fetchone()[0],
        )
    sig = "|".join(str(x) for x in row)
    return {"ok": True, "v": sig, "server_time": date.today().isoformat()}
