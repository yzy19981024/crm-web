"""客户相关的通用业务逻辑：ID 生成、规范化、统计维护。"""
import re

_PHONE_RE = re.compile(r"\d+")


def norm(text) -> str:
    return re.sub(r"\s+", "", str(text or "")).lower()


def digits(text) -> str:
    if not text:
        return ""
    d = "".join(_PHONE_RE.findall(str(text)))
    return d if len(d) >= 6 else ""


def next_customer_id(conn) -> str:
    row = conn.execute("SELECT customer_id FROM customers ORDER BY customer_id DESC LIMIT 1").fetchone()
    n = 0
    if row:
        m = re.search(r"(\d+)", row["customer_id"])
        if m:
            n = int(m.group(1))
    return f"C{n + 1:06d}"


def next_communication_id(conn) -> str:
    row = conn.execute("SELECT communication_id FROM communications ORDER BY communication_id DESC LIMIT 1").fetchone()
    n = 0
    if row:
        m = re.search(r"(\d+)", row["communication_id"])
        if m:
            n = int(m.group(1))
    return f"COM{n + 1:07d}"


def next_round(conn, customer_id: str) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(round_number),0) AS m FROM communications WHERE customer_id=?", (customer_id,)
    ).fetchone()
    return int(row["m"]) + 1


def recalc_stats(conn, customer_id: str):
    conn.execute(
        """UPDATE customers SET
             communication_count = (SELECT COUNT(*) FROM communications WHERE customer_id=?),
             last_communication_date = (SELECT MAX(communication_date) FROM communications WHERE customer_id=?),
             updated_at = datetime('now','localtime')
           WHERE customer_id=?""",
        (customer_id, customer_id, customer_id),
    )


def query_customers(conn, user, f):
    """统一的客户查询（列表 / 导出共用）。f 为筛选字典。返回 (rows, total)。"""
    where = ["c.status='active'"]
    params = []
    if user.get("role") != "admin":
        where.append("c.owner_user_id = ?")
        params.append(user["user_id"])

    kw = (f.get("keyword") or "").strip()
    if kw:
        # 支持空格分隔的多关键词：每个词都必须在某个字段中命中（AND）
        for term in [t for t in re.split(r"\s+", kw) if t]:
            like = f"%{term}%"
            where.append(
                "(c.customer_name LIKE ? OR c.customer_id LIKE ? OR c.customer_unit LIKE ? OR c.data_source LIKE ? "
                "OR c.address LIKE ? OR c.contact_name LIKE ? OR c.phone_raw LIKE ? OR c.instrument_models LIKE ? "
                "OR c.product_families LIKE ? OR c.engineer LIKE ? "
                "OR EXISTS(SELECT 1 FROM communications m WHERE m.customer_id=c.customer_id AND m.content LIKE ?))"
            )
            params += [like] * 11
    if f.get("province"):
        where.append("c.province = ?"); params.append(f["province"])
    if f.get("city"):
        where.append("c.city = ?"); params.append(f["city"])
    if f.get("source"):
        where.append("c.customer_source_type = ?"); params.append(f["source"])
    if f.get("data_source"):
        where.append("c.data_source LIKE ?"); params.append("%" + str(f["data_source"]) + "%")
    grades = f.get("grades")
    if grades:
        if isinstance(grades, str):
            grades = [g for g in grades.split(",") if g]
        if grades:
            where.append("c.grade IN (%s)" % ",".join(["?"] * len(grades)))
            params += grades
    if f.get("comm_min") not in (None, ""):
        where.append("c.communication_count >= ?"); params.append(int(f["comm_min"]))
    if f.get("comm_max") not in (None, ""):
        where.append("c.communication_count <= ?"); params.append(int(f["comm_max"]))
    if f.get("contacted_on"):
        where.append("EXISTS(SELECT 1 FROM communications m WHERE m.customer_id=c.customer_id AND m.communication_date = ?)")
        params.append(f["contacted_on"])
    if f.get("contacted_month"):
        where.append("EXISTS(SELECT 1 FROM communications m WHERE m.customer_id=c.customer_id AND substr(m.communication_date,1,7) = ?)")
        params.append(f["contacted_month"])
    if f.get("date_from"):
        where.append("EXISTS(SELECT 1 FROM communications m WHERE m.customer_id=c.customer_id AND m.communication_date >= ?)")
        params.append(f["date_from"])
    if f.get("date_to"):
        where.append("EXISTS(SELECT 1 FROM communications m WHERE m.customer_id=c.customer_id AND m.communication_date <= ?)")
        params.append(f["date_to"])

    where_sql = " AND ".join(where)
    total = conn.execute(f"SELECT COUNT(*) c FROM customers c WHERE {where_sql}", params).fetchone()["c"]

    order = f.get("sort") or "grade"
    if order == "days":
        order_sql = "c.last_communication_date DESC"
    elif order == "comm":
        order_sql = "c.communication_count DESC"
    elif order == "name":
        order_sql = "c.customer_name ASC"
    else:
        order_sql = "CASE c.grade WHEN 'A' THEN 1 WHEN 'B' THEN 2 WHEN 'C' THEN 3 ELSE 4 END, c.communication_count DESC"

    page = max(1, int(f.get("page") or 1))
    size = min(50000, max(1, int(f.get("size") or 20)))
    rows = [dict(r) for r in conn.execute(
        f"""SELECT c.customer_id,c.customer_name,c.customer_unit,c.data_source,c.province,c.city,c.address,c.contact_name,
                   c.phone_raw,c.phone_normalized,c.grade,c.status,c.customer_source_type,c.other_info,
                   c.instrument_models,c.product_families,c.engineer,c.communication_count,
                   c.last_communication_date,c.owner_user_id,c.created_at,c.updated_at,
                   u.display_name AS owner_name,
                   (SELECT GROUP_CONCAT(t.name,'、') FROM customer_tags ct JOIN tags t ON t.tag_id=ct.tag_id WHERE ct.customer_id=c.customer_id) AS tag_names
            FROM customers c LEFT JOIN users u ON u.user_id=c.owner_user_id
            WHERE {where_sql} ORDER BY {order_sql} LIMIT ? OFFSET ?""",
        params + [size, (page - 1) * size],
    ).fetchall()]
    return rows, total
