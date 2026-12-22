"""每日推荐规则与候选计算。

当日推荐名单会写入 recommend_snapshots 固定下来：
今日联系过的客户不会从名单里消失，也不会递补新客户；
只有重新保存推荐规则（或进入新的一天）才会重新生成。
"""
import hashlib
import json
from datetime import date

from app.config import DEFAULT_RECOMMEND_RULES
from app.database import db, rows


def rules_hash(rules) -> str:
    raw = json.dumps(rules, sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def clear_snapshots(day=None):
    """规则变更后清空快照，使名单按新规则重新生成。"""
    with db() as conn:
        if day:
            conn.execute("DELETE FROM recommend_snapshots WHERE snapshot_date=?", (day,))
        else:
            conn.execute("DELETE FROM recommend_snapshots WHERE snapshot_date>=date('now','localtime')")


def load_rules() -> dict:
    with db() as conn:
        row = conn.execute("SELECT setting_value FROM app_settings WHERE setting_key='recommend.rules'").fetchone()
    if row and row["setting_value"]:
        try:
            rules = dict(DEFAULT_RECOMMEND_RULES)
            rules.update(json.loads(row["setting_value"]))
            return rules
        except Exception:
            pass
    return dict(DEFAULT_RECOMMEND_RULES)


def save_rules(rules: dict) -> dict:
    merged = dict(DEFAULT_RECOMMEND_RULES)
    merged.update({k: v for k, v in rules.items() if v is not None})
    with db() as conn:
        conn.execute(
            """INSERT INTO app_settings(setting_key,setting_value,updated_at)
               VALUES('recommend.rules',?,datetime('now','localtime'))
               ON CONFLICT(setting_key) DO UPDATE SET setting_value=excluded.setting_value,
               updated_at=datetime('now','localtime')""",
            (json.dumps(merged, ensure_ascii=False),),
        )
    return merged


def _build(user, rules, today):
    """构造候选 SQL（不含 LIMIT），返回 (sql, params)。"""
    grades = rules.get("include_grades") or ["A", "B"]
    days = int(rules.get("last_contact_days", 30))
    placeholders = ",".join(["?"] * len(grades))
    params = [today] + list(grades)
    sql = f"""
        SELECT customer_id, customer_name, customer_unit, data_source, communication_count, province, city, address, other_info, grade, phone_raw, phone_normalized,
               (SELECT GROUP_CONCAT(t.name,'、') FROM customer_tags ct JOIN tags t ON t.tag_id=ct.tag_id WHERE ct.customer_id=customers.customer_id) AS tag_names,
               last_communication_date,
               CAST(julianday(?) - julianday(last_communication_date) AS INTEGER) AS gap_days
        FROM customers
        WHERE status='active' AND grade IN ({placeholders})
    """
    if rules.get("exclude_no_phone", True):
        sql += " AND phone_normalized<>'' "
    if user.get("role") != "admin":
        sql += " AND owner_user_id = ? "
        params.append(user["user_id"])
    if rules.get("include_never_contact", False):
        sql += " AND (last_communication_date IS NULL OR julianday(?)-julianday(last_communication_date) >= ?) "
        params += [today, days]
    else:
        sql += " AND last_communication_date IS NOT NULL AND julianday(?)-julianday(last_communication_date) >= ? "
        params += [today, days]
    return sql, params


_ITEM_FIELDS = """customer_id, customer_name, customer_unit, data_source, communication_count, province, city,
        address, other_info, grade, phone_raw, phone_normalized, last_communication_date,
        (SELECT GROUP_CONCAT(t.name,'、') FROM customer_tags ct JOIN tags t ON t.tag_id=ct.tag_id
         WHERE ct.customer_id=customers.customer_id) AS tag_names,
        CAST(julianday(?) - julianday(last_communication_date) AS INTEGER) AS gap_days"""


def _items_by_ids(conn, ids, today):
    if not ids:
        return []
    ph = ",".join(["?"] * len(ids))
    cur = conn.execute(
        f"SELECT {_ITEM_FIELDS} FROM customers WHERE customer_id IN ({ph})", [today] + ids)
    found = {r["customer_id"]: r for r in rows(cur)}
    return [found[i] for i in ids if i in found]


def compute(user, today=None, limit=None):
    """返回 (今日列表, 规则, 候选总数)。

    当日名单首次生成后写入快照：不因客户被联系而减少，也不递补新客户；
    重新保存推荐规则或跨天后按新规则重新生成。
    """
    rules = load_rules()
    rh = rules_hash(rules)
    today = today or date.today().isoformat()
    uid = user["user_id"]
    cap = int(limit if limit is not None else rules.get("daily_limit", 20))
    base, params = _build(user, rules, today)
    with db() as conn:
        total = conn.execute(f"SELECT COUNT(*) c FROM ({base})", params).fetchone()["c"]
        snap = conn.execute(
            "SELECT customer_id FROM recommend_snapshots WHERE snapshot_date=? AND user_id=? AND rules_hash=? ORDER BY rank",
            (today, uid, rh)).fetchall()
        ids = [r["customer_id"] for r in snap]
        if ids and limit is None:
            data = _items_by_ids(conn, ids, today)
            return data, rules, total
        if rules.get("order") == "days_then_grade":
            order_sql = " ORDER BY gap_days DESC, grade"
        else:
            order_sql = " ORDER BY CASE grade WHEN 'A' THEN 1 WHEN 'B' THEN 2 WHEN 'C' THEN 3 ELSE 4 END, gap_days DESC"
        data = rows(conn.execute(base + order_sql + " LIMIT ?", params + [cap]))
        if limit is None:
            conn.execute("DELETE FROM recommend_snapshots WHERE snapshot_date=? AND user_id=?", (today, uid))
            for i, r in enumerate(data, start=1):
                conn.execute(
                    "INSERT OR REPLACE INTO recommend_snapshots(snapshot_date,user_id,customer_id,rank,rules_hash) VALUES(?,?,?,?,?)",
                    (today, uid, r["customer_id"], i, rh))
    return data, rules, total
