#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按“客户名”去重合并，并消除重复沟通。

- 分组键：规范化客户名（仅名字，符合“同名合并”要求）。
- 存活客户：优先有沟通记录、其次沟通多、字段完整。
- 客户单位 / 仪器型号 / 产品族 / 服务工程师 / 数据源：合并去重，用 " / " 连接。
- 地址/电话/省市等空值补齐。
- 沟通记录全部迁移到存活客户；**按（内容+日期）去重**（同一条重复备注只保留一条；
  若重复记录带附件则把附件并入保留记录）。
- 按日期+原轮次重新编号 1..N；附件、原始追溯同步归属；删除多余重复客户。

用法：python tools/dedupe_merge_by_name.py --db data/crm.db [--dry-run]
"""
import argparse
import re
import sqlite3


def norm(x):
    return re.sub(r"\s+", "", str(x or "")).lower()


def content_key(x):
    # 仅当开头四位是合法 MMDD 日期时才去掉，避免误删型号(如 7200)
    t = norm(x)
    m = re.match(r"^(\d{2})(\d{2})", t)
    if m:
        mm, dd = int(m.group(1)), int(m.group(2))
        if 1 <= mm <= 12 and 1 <= dd <= 31:
            t = t[4:]
    return t


def split_multi(v):
    if v is None:
        return []
    return [p.strip() for p in re.split(r"\s*/\s*|、|，|,|；|;|\n", str(v)) if p.strip()]


def join_distinct(values):
    seen = []
    for v in values:
        t = str(v).strip() if v is not None else ""
        if t and t not in seen:
            seen.append(t)
    return " / ".join(seen) if seen else None


def uniq_join(values):
    seen = []
    for v in values:
        for p in split_multi(v):
            if p not in seen:
                seen.append(p)
    return " / ".join(seen) if seen else None


def pick_survivor(g):
    def score(r):
        full = sum(1 for k in ("address", "phone_raw", "instrument_models", "customer_unit", "province", "city") if r[k])
        return (1 if r["communication_count"] > 0 else 0, r["communication_count"], full)
    return sorted(g, key=score, reverse=True)[0]


def renumber(conn, cid):
    rows = conn.execute(
        """SELECT communication_id FROM communications WHERE customer_id=?
           ORDER BY (communication_date IS NULL), communication_date, round_number, communication_id""",
        (cid,)).fetchall()
    for i, r in enumerate(rows, start=1):
        conn.execute("UPDATE communications SET round_number=? WHERE communication_id=?", (i, r[0]))


def dedupe_all_comms(con):
    """全局去重：同一客户内（内容+日期）相同的沟通只保留一条（附件并入保留项）。"""
    removed = 0
    cids = [r[0] for r in con.execute("SELECT DISTINCT customer_id FROM communications").fetchall()]
    for cid in cids:
        comms = [dict(r) for r in con.execute(
            "SELECT communication_id, content, communication_date FROM communications WHERE customer_id=? ORDER BY communication_id", (cid,)).fetchall()]
        keep = {}
        changed = False
        for m in comms:
            key = (norm(m["content"]), m["communication_date"] or "")
            if key not in keep:
                keep[key] = m["communication_id"]
            else:
                keeper = keep[key]
                con.execute("UPDATE communication_attachments SET communication_id=? WHERE communication_id=?", (keeper, m["communication_id"]))
                con.execute("DELETE FROM communications WHERE communication_id=?", (m["communication_id"],))
                removed += 1; changed = True
        # 智能去重：同内容(去日期前缀)时，若有一条带日期、其它不带日期，则删除不带日期的
        comms2 = [dict(r) for r in con.execute(
            "SELECT communication_id, content, communication_date FROM communications WHERE customer_id=? ORDER BY communication_id", (cid,)).fetchall()]
        byk = {}
        for m in comms2:
            byk.setdefault(content_key(m["content"]), []).append(m)
        for k, lst in byk.items():
            if len(lst) > 1:
                dated = [x for x in lst if x["communication_date"]]
                undated = [x for x in lst if not x["communication_date"]]
                if dated and undated:
                    keeper = dated[0]["communication_id"]
                    for x in undated:
                        con.execute("UPDATE communication_attachments SET communication_id=? WHERE communication_id=?", (keeper, x["communication_id"]))
                        con.execute("DELETE FROM communications WHERE communication_id=?", (x["communication_id"],))
                        removed += 1; changed = True
                elif not dated and len(lst) > 1:
                    keeper = lst[0]["communication_id"]
                    for x in lst[1:]:
                        con.execute("UPDATE communication_attachments SET communication_id=? WHERE communication_id=?", (keeper, x["communication_id"]))
                        con.execute("DELETE FROM communications WHERE communication_id=?", (x["communication_id"],))
                        removed += 1; changed = True
        if changed:
            renumber(con, cid)
            cnt = con.execute("SELECT COUNT(*) FROM communications WHERE customer_id=?", (cid,)).fetchone()[0]
            last = con.execute("SELECT MAX(communication_date) FROM communications WHERE customer_id=?", (cid,)).fetchone()[0]
            con.execute("UPDATE customers SET communication_count=?, last_communication_date=? WHERE customer_id=?", (cnt, last, cid))
    return removed


def merge_undated_all(con):
    """把同一客户下“所有未标注日期的沟通”合并为一条（内容换行拼接，绝不丢字）。"""
    removed = 0
    cids = [r[0] for r in con.execute("SELECT DISTINCT customer_id FROM communications").fetchall()]
    for cid in cids:
        und = [dict(r) for r in con.execute(
            """SELECT communication_id, content, original_note_full FROM communications
               WHERE customer_id=? AND (communication_date IS NULL OR communication_date='')
               ORDER BY round_number, communication_id""", (cid,)).fetchall()]
        if len(und) <= 1:
            continue
        keeper = und[0]["communication_id"]
        merged = "\n".join([(m["content"] or "").strip() for m in und if (m["content"] or "").strip()])
        fulls = []
        for m in und:
            f = m["original_note_full"] or ""
            if f and f not in fulls:
                fulls.append(f)
        con.execute("UPDATE communications SET content=?, original_note_full=? WHERE communication_id=?",
                    (merged, "\n".join(fulls), keeper))
        for m in und[1:]:
            con.execute("UPDATE communication_attachments SET communication_id=? WHERE communication_id=?", (keeper, m["communication_id"]))
            con.execute("DELETE FROM communications WHERE communication_id=?", (m["communication_id"],))
            removed += 1
        renumber(con, cid)
        cnt = con.execute("SELECT COUNT(*) FROM communications WHERE customer_id=?", (cid,)).fetchone()[0]
        last = con.execute("SELECT MAX(communication_date) FROM communications WHERE customer_id=?", (cid,)).fetchone()[0]
        con.execute("UPDATE customers SET communication_count=?, last_communication_date=? WHERE customer_id=?", (cnt, last, cid))
    return removed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    con = sqlite3.connect(a.db); con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute("SELECT * FROM customers WHERE status='active'")]

    groups = {}
    for r in rows:
        nm = norm(r["customer_name"])
        if not nm:
            continue
        groups.setdefault(nm, []).append(r)
    dup = {k: v for k, v in groups.items() if len(v) > 1}

    total_before = len(rows)
    removed_customers = 0
    removed_comms = 0
    examples = []

    for nm, grp in dup.items():
        survivor = pick_survivor(grp)
        sid = survivor["customer_id"]
        others = [x for x in grp if x["customer_id"] != sid]
        unit = " / ".join(list(dict.fromkeys([x["customer_unit"] for x in grp if x["customer_unit"]]))) or None
        phones_raw = join_distinct([x["phone_raw"] for x in grp])
        phones_norm = join_distinct([x["phone_normalized"] for x in grp])
        instr = uniq_join([x["instrument_models"] for x in grp])
        prod = uniq_join([x["product_families"] for x in grp])
        eng = uniq_join([x["engineer"] for x in grp])
        dsrc = uniq_join([x["data_source"] for x in grp])

        def first(field):
            for x in [survivor] + others:
                if x[field]:
                    return x[field]
            return None

        if len(examples) < 8:
            examples.append((survivor["customer_name"], unit, instr))

        if a.dry_run:
            removed_customers += len(others)
            continue

        con.execute("""UPDATE customers SET customer_unit=?, instrument_models=?, product_families=?, engineer=?,
            data_source=?, province=?, city=?, address=?, phone_raw=?, phone_normalized=?,
            updated_at=datetime('now','localtime') WHERE customer_id=?""",
            (unit, instr, prod, eng, dsrc, first("province"), first("city"), first("address"),
             phones_raw, phones_norm, sid))
        ids = [x["customer_id"] for x in others]
        q = ",".join(["?"] * len(ids))
        con.execute(f"UPDATE communications SET customer_id=? WHERE customer_id IN ({q})", [sid] + ids)
        con.execute(f"UPDATE communication_attachments SET customer_id=? WHERE customer_id IN ({q})", [sid] + ids)
        con.execute(f"UPDATE source_records SET customer_id=? WHERE customer_id IN ({q})", [sid] + ids)
        con.execute(f"DELETE FROM customers WHERE customer_id IN ({q})", ids)
        removed_customers += len(ids)

        # 去重沟通（同内容+同日期）
        comms = [dict(r) for r in con.execute(
            "SELECT communication_id, content, communication_date FROM communications WHERE customer_id=? ORDER BY communication_id", (sid,)).fetchall()]
        keep = {}
        for m in comms:
            key = (norm(m["content"]), m["communication_date"] or "")
            if key not in keep:
                keep[key] = m["communication_id"]
            else:
                keeper = keep[key]
                # 附件并入保留记录
                con.execute("UPDATE communication_attachments SET communication_id=? WHERE communication_id=?", (keeper, m["communication_id"]))
                con.execute("DELETE FROM communications WHERE communication_id=?", (m["communication_id"],))
                removed_comms += 1
        renumber(con, sid)
        cnt = con.execute("SELECT COUNT(*) FROM communications WHERE customer_id=?", (sid,)).fetchone()[0]
        last = con.execute("SELECT MAX(communication_date) FROM communications WHERE customer_id=?", (sid,)).fetchone()[0]
        con.execute("UPDATE customers SET communication_count=?, last_communication_date=? WHERE customer_id=?", (cnt, last, sid))

    if not a.dry_run:
        removed_comms += dedupe_all_comms(con)
        removed_undated = merge_undated_all(con)
        removed_comms += removed_undated
        con.commit()
    else:
        removed_undated = 0

    # 特殊核对 王君
    print("重复组(按名字):", len(dup), "删除重复客户:", removed_customers, "删除重复沟通:", removed_comms)
    print("客户数: %d -> %d" % (total_before, total_before - removed_customers))
    print("合并样例:")
    for e in examples:
        print("   ", e)
    if not a.dry_run:
        wj = [dict(r) for r in con.execute("SELECT customer_id,customer_unit,communication_count FROM customers WHERE customer_name='王君'")]
        print("王君 合并后:", wj)
    con.close()


if __name__ == "__main__":
    main()
