#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""整理数据库：合并“同名 + 同单位”的重复客户。

规则：
- 分组键：规范化客户名 + 规范化客户单位（去掉 *Block* / Block) 等前缀）。
  （仅按名字合并会把“同名不同单位”的不同客户错误合并，故不采用纯名称。）
- 存活客户：优先保留“有沟通记录”的；同等则保留字段更完整者。
- 仪器型号：合并去重，用 " / " 连接。
- 产品族 / 服务工程师 / 数据源：合并去重，用 " / " 连接；地址/电话/省市等空值补齐。
- 沟通记录：全部迁移到存活客户，并按日期+原轮次重新编号 1..N；附件、原始追溯同步归属。
- 删除多余重复客户（硬删除）。

用法：python tools/merge_duplicates.py --db data/crm.db [--dry-run]
"""
import argparse
import re
import sqlite3
import sys

def norm(x):
    return re.sub(r"\s+", "", str(x or "")).lower()

def clean_unit(u):
    s = str(u or "")
    s = re.sub(r"^\s*[\*\(（]?\s*block\s*[\*\)）]?\s*", "", s, flags=re.I)
    return norm(s)

def split_models(v):
    if v is None:
        return []
    s = str(v)
    if not s.strip():
        return []
    parts = re.split(r"\s*/\s*|、|，|,|；|;|\n", s)
    return [p.strip() for p in parts if p.strip()]

def uniq_join(values):
    seen = []
    for v in values:
        for p in split_models(v):
            if p not in seen:
                seen.append(p)
    return " / ".join(seen) if seen else None

def pick_survivor(group):
    # 有沟通优先；再按字段完整度
    def score(r):
        full = sum(1 for k in ("address", "phone_raw", "instrument_models", "product_families", "engineer", "province", "city", "data_source") if r[k])
        return (1 if r["communication_count"] > 0 else 0, r["communication_count"], full)
    return sorted(group, key=score, reverse=True)[0]

def renumber(conn, cid):
    rows = conn.execute(
        """SELECT communication_id FROM communications WHERE customer_id=?
           ORDER BY (communication_date IS NULL), communication_date, round_number, communication_id""",
        (cid,)).fetchall()
    for i, r in enumerate(rows, start=1):
        conn.execute("UPDATE communications SET round_number=? WHERE communication_id=?", (i, r[0]))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    con = sqlite3.connect(a.db); con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(
        "SELECT * FROM customers WHERE status='active'")]

    groups = {}
    for r in rows:
        key = (norm(r["customer_name"]), clean_unit(r["customer_unit"]))
        groups.setdefault(key, []).append(r)
    dup = {k: v for k, v in groups.items() if len(v) > 1}

    total_before = len(rows)
    removed = 0
    merged_instr_examples = []

    for key, grp in dup.items():
        survivor = pick_survivor(grp)
        others = [x for x in grp if x["customer_id"] != survivor["customer_id"]]
        sid = survivor["customer_id"]

        # 合并字段
        instr = uniq_join([x["instrument_models"] for x in grp])
        prod = uniq_join([x["product_families"] for x in grp])
        eng = uniq_join([x["engineer"] for x in grp])
        dsrc = uniq_join([x["data_source"] for x in grp])
        # 省份/城市/地址/电话 取第一个非空
        def first(field):
            for x in [survivor] + others:
                if x[field]:
                    return x[field]
            return None
        if len(merged_instr_examples) < 8 and instr:
            merged_instr_examples.append((survivor["customer_name"], survivor["customer_unit"], instr))

        if not a.dry_run:
            con.execute("""UPDATE customers SET instrument_models=?, product_families=?, engineer=?, data_source=?,
                province=?, city=?, address=?, phone_raw=?, phone_normalized=?, updated_at=datetime('now','localtime')
                WHERE customer_id=?""",
                (instr, prod, eng, dsrc, first("province"), first("city"), first("address"),
                 first("phone_raw"), first("phone_normalized"), sid))
            # 迁移沟通 / 附件 / 原始追溯
            ids = [x["customer_id"] for x in others]
            q = ",".join(["?"] * len(ids))
            con.execute(f"UPDATE communications SET customer_id=? WHERE customer_id IN ({q})", [sid] + ids)
            con.execute(f"UPDATE communication_attachments SET customer_id=? WHERE customer_id IN ({q})", [sid] + ids)
            con.execute(f"UPDATE source_records SET customer_id=? WHERE customer_id IN ({q})", [sid] + ids)
            con.execute(f"DELETE FROM customers WHERE customer_id IN ({q})", ids)
            renumber(con, sid)
            cnt = con.execute("SELECT COUNT(*) FROM communications WHERE customer_id=?", (sid,)).fetchone()[0]
            last = con.execute("SELECT MAX(communication_date) FROM communications WHERE customer_id=?", (sid,)).fetchone()[0]
            con.execute("UPDATE customers SET communication_count=?, last_communication_date=? WHERE customer_id=?", (cnt, last, sid))
        removed += len(others)

    if not a.dry_run:
        con.commit()
    total_after = total_before - removed
    print("分组键=客户名+客户单位（前缀归一）")
    print("重复组数:", len(dup), "涉及客户:", sum(len(v) for v in dup.values()), "将删除重复:", removed)
    print("客户数: %d -> %d" % (total_before, total_after))
    print("合并仪器示例:")
    for e in merged_instr_examples:
        print("   ", e[0], "|", e[1], "=>", e[2])
    if a.dry_run:
        print("[DRY RUN] 未写入")
    con.close()

if __name__ == "__main__":
    main()
