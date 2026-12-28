"""每日推荐规则与候选计算。

规则按账号独立保存（app_settings 键 recommend.rules.user.<user_id>）：
每个账号都可以修改自己的推荐规则，且只对自己生效；
系统级 recommend.rules 仅作为新账号的默认基线。

当日推荐名单会写入 recommend_snapshots 固定下来：
名单当天不递补新客户，只有重新保存推荐规则（或进入新的一天）才会重新生成；
但客户资料被修改后（改分级、改电话、删除归档等）已不符合当前规则的，
会即时从名单中移除显示（不补位）；当天联系过的客户仍保留。
"""
import hashlib
import json
from datetime import date

from app.config import DEFAULT_RECOMMEND_RULES
from app.database import db, rows


def rules_hash(rules) -> str:
    raw = json.dumps(rules, sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


GLOBAL_KEY = "recommend.rules"
USER_KEY_PREFIX = "recommend.rules.user."


def _uid(user):
    """支持传 user dict / user_id / None。"""
    if isinstance(user, dict):
        return user.get("user_id")
    return user


def _user_key(user_id):
    return "%s%s" % (USER_KEY_PREFIX, user_id)


def _load_key(conn, key):
    row = conn.execute("SELECT setting_value FROM app_settings WHERE setting_key=?", (key,)).fetchone()
    if not row or not row["setting_value"]:
        return None
    try:
        rules = dict(DEFAULT_RECOMMEND_RULES)
        rules.update(json.loads(row["setting_value"]))
        return rules
    except Exception:
        return None


def clear_snapshots(day=None, user_id=None):
    """规则变更后清空快照，使名单按新规则重新生成（可按账号清）。"""
    with db() as conn:
        sql = "DELETE FROM recommend_snapshots WHERE 1=1"
        args = []
        if day:
            sql += " AND snapshot_date=?"
            args.append(day)
        else:
            sql += " AND snapshot_date>=date('now','localtime')"
        if user_id is not None:
            sql += " AND user_id=?"
            args.append(_uid(user_id))
        conn.execute(sql, args)


def load_rules(user=None) -> dict:
    """读取账号自己的规则；没有则回退到系统默认基线。"""
    uid = _uid(user)
    with db() as conn:
        if uid is not None:
            rules = _load_key(conn, _user_key(uid))
            if rules:
                return rules
        rules = _load_key(conn, GLOBAL_KEY)
    return rules or dict(DEFAULT_RECOMMEND_RULES)


def save_rules(rules: dict, user=None) -> dict:
    """保存规则：传 user 时只写该账号自己的键（仅该账号生效）。"""
    merged = dict(DEFAULT_RECOMMEND_RULES)
    merged.update({k: v for k, v in rules.items() if v is not None})
    uid = _uid(user)
    key = _user_key(uid) if uid is not None else GLOBAL_KEY
    with db() as conn:
        conn.execute(
            """INSERT INTO app_settings(setting_key,setting_value,updated_at)
               VALUES(?,?,datetime('now','localtime'))
               ON CONFLICT(setting_key) DO UPDATE SET setting_value=excluded.setting_value,
               updated_at=datetime('now','localtime')""",
            (key, json.dumps(merged, ensure_ascii=False)),
        )
    return merged


def reset_rules(user=None) -> dict:
    """恢复默认：删除该账号自己的规则覆盖，回退到系统默认基线。"""
    uid = _uid(user)
    if uid is not None:
        with db() as conn:
            conn.execute("DELETE FROM app_settings WHERE setting_key=?", (_user_key(uid),))
    return load_rules(user)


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


def _prune(conn, ids, base, params, rules, today):
    """复核今日快照名单，客户资料被修改后不再符合条件的移出显示（不递补新客户）。

    只做显示层过滤，不删除快照行：
    - 保留快照行可避免“名单被清空后触发重新生成 → 新客户递补进来”；
    - 当天联系过的客户仍保留（名单固定、联系后不减），只有资料/状态被改到
      不符合规则（改分级、改电话、删除归档等）才会被移出；改回符合条件会重新出现。
    """
    if not ids:
        return ids
    ph = ",".join(["?"] * len(ids))
    still = set()
    for r in rows(conn.execute(
            f"SELECT customer_id FROM ({base}) WHERE customer_id IN ({ph})", params + ids)):
        still.add(r["customer_id"])
    drop = [i for i in ids if i not in still]
    if not drop:
        return ids
    # 当天联系过的客户：距今天数为 0，属于“今天已联系”的正常状态，不从名单里消失
    grades = rules.get("include_grades") or ["A", "B"]
    gph = ",".join(["?"] * len(grades))
    cond = f"status='active' AND grade IN ({gph}) AND last_communication_date=?"
    args = list(grades) + [today]
    if rules.get("exclude_no_phone", True):
        cond += " AND phone_normalized<>'' "
    dph = ",".join(["?"] * len(drop))
    keep = set()
    for r in rows(conn.execute(
            f"SELECT customer_id FROM customers WHERE customer_id IN ({dph}) AND {cond}", drop + args)):
        keep.add(r["customer_id"])
    return [i for i in ids if i in still or i in keep]


def compute(user, today=None, limit=None):
    """返回 (今日列表, 规则, 候选总数)。

    当日名单首次生成后写入快照：不递补新客户，重新保存推荐规则或跨天才重新生成；
    读取时按当前规则复核：资料被改到不再符合条件（分级/电话/状态等）的移出显示；
    当天联系过的客户保留（联系后名单不减），都不补位。
    """
    rules = load_rules(user)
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
            # 名单固定不递补，但要复核：客户资料被修改后（改分级/改电话/删除归档等）
            # 已不符合当前规则条件的，从今日名单中剔除，且不补新客户；当天联系过的保留。
            ids = _prune(conn, ids, base, params, rules, today)
            data = _items_by_ids(conn, ids, today)
            return data, rules, total
        if rules.get("order") == "days_then_grade":
            order_sql = " ORDER BY gap_days DESC, grade"
        else:
            order_sql = " ORDER BY CASE grade WHEN 'A' THEN 1 WHEN 'B' THEN 2 WHEN 'C' THEN 3 ELSE 4 END, gap_days DESC"
        data = rows(conn.execute(base + order_sql + " LIMIT ?", params + [cap]))
        if limit is None:
            # 过期快照定期清理，避免表无限增长（只保留最近 60 天）
            conn.execute("DELETE FROM recommend_snapshots WHERE snapshot_date < date(?, '-60 day')", (today,))
            conn.execute("DELETE FROM recommend_snapshots WHERE snapshot_date=? AND user_id=?", (today, uid))
            for i, r in enumerate(data, start=1):
                conn.execute(
                    "INSERT OR REPLACE INTO recommend_snapshots(snapshot_date,user_id,customer_id,rank,rules_hash) VALUES(?,?,?,?,?)",
                    (today, uid, r["customer_id"], i, rh))
    return data, rules, total
