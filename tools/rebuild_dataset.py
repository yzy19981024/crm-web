#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""客户数据重建工具（严格版）

原则：
- 备注（备注1/备注2/备注/第21列）只做“拆分 + 记录”，绝不改写、总结、删减内容。
- 序号拆分：首次联系未标序号=第1轮；`2、`/`3、`=第2/3轮；也兼容 `2挂断` 这类紧贴文字的序号。
- 日期：识别 `mmdd`（按 2026 年）、`2026-10-14`、`2026年10月14日`、`10月14日`。
- 每条沟通保留：内容原文、原始备注全文、备注字段名、来源文件/表/行号。
- 客户去重：规范化名称+地址完全一致，或名称+电话完全一致；否则独立建档。

用法：
  python tools/rebuild_dataset.py --db /path/crm.db --xlsx /path/out.xlsx
"""
import argparse
import json
import os
import re
import sqlite3
import sys
from collections import OrderedDict, Counter

import openpyxl

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
sys.path.insert(0, PROJECT)
from app.security import hash_password  # noqa: E402

F1 = "/Users/yzy/Desktop/2019-2024客户表_整理后.xlsx"
F2 = "/Users/yzy/Desktop/甘肃派工记录_整理后 (1).xlsx"
F3 = "/Users/yzy/Desktop/客户名单/山东1-204客户名单.xlsx"

# ---------- 标准化 & 解析 ----------
def norm(x):
    return re.sub(r"\s+", "", str(x or "")).lower()

def digits(x):
    d = "".join(re.findall(r"\d", str(x or "")))
    return d if len(d) >= 6 else ""

def clean_name_from_contact(s):
    if not s:
        return ""
    t = re.sub(r"[\d\-\(\)（）\s]+", " ", str(s)).strip()
    return t

def split_contact_phone(contact, phone):
    """返回 (联系人, 电话原文, 规范化电话)。电话优先取显式手机/电话列。"""
    phone_raw = str(phone).strip() if phone not in (None, "") else ""
    contact = str(contact).strip() if contact not in (None, "") else ""
    pn = digits(phone_raw) or digits(contact)
    if not phone_raw and pn:
        phone_raw = pn
    cname = clean_name_from_contact(contact)
    return cname or contact, phone_raw, pn

_PROV = ["甘肃", "山东", "北京", "天津", "上海", "重庆", "河北", "山西", "辽宁", "吉林",
         "黑龙江", "江苏", "浙江", "安徽", "福建", "江西", "河南", "湖北", "湖南", "广东",
         "海南", "四川", "贵州", "云南", "陕西", "青海", "宁夏", "新疆", "西藏", "广西",
         "内蒙古", "香港", "澳门", "台湾"]

def derive_prov_city(prov, city, address):
    prov = (str(prov).strip() if prov not in (None, "") else "")
    city = (str(city).strip() if city not in (None, "") else "")
    a = str(address or "")
    if not prov:
        for p in _PROV:
            if p in a:
                prov = p
                break
    if not city:
        a2 = a
        if "自治区" in a2:
            a2 = a2.split("自治区", 1)[1]
        elif "省" in a2:
            a2 = a2.split("省", 1)[1]
        m = re.search(r"([\u4e00-\u9fa5]{2,4}市)", a2)
        if m:
            city = m.group(1)
    return prov or None, city or None

# ---------- 备注拆分 ----------
_B = r"(?:(?<=^)|(?<=[\s。；;，,、]))"
_STRONG = re.compile(_B + r"([1-9][0-9]?)\s*[、\)）]")
_WEAK = re.compile(_B + r"([2-9])(?![\d点天个号月日年时分次台套])(?=[\u4e00-\u9fa5A-Za-z])")
_COMMA = re.compile(_B + r"([2-9])\s*，")

def _markers(text):
    ms = []
    for rx in (_STRONG, _WEAK, _COMMA):
        for m in rx.finditer(text):
            ms.append((m.start(), m.end(), m.group(1)))
    ms.sort()
    clean, last = [], -1
    for s, e, n in ms:
        if s >= last:
            clean.append((s, e, n))
            last = e
    return clean

def split_note(text):
    """把一条备注拆成 [(原序号或'1', 内容原文, 是否原文有序号)]。内容为原文子串，仅去首尾空白。"""
    text = "" if text is None else str(text)
    ms = _markers(text)
    if not ms:
        t = text.strip()
        return [("1", t, "否")] if t else []
    out = []
    first = text[:ms[0][0]].strip()
    if first:
        out.append(("1", first, "否"))
    for i, (s, e, num) in enumerate(ms):
        end = ms[i + 1][0] if i + 1 < len(ms) else len(text)
        seg = text[e:end].strip()
        if seg:
            out.append((str(num), seg, "是"))
    return out

def parse_date(s):
    s = str(s or "")
    m = re.search(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})", s)
    if m:
        y, mm, dd = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mm <= 12 and 1 <= dd <= 31:
            return "%04d-%02d-%02d" % (y, mm, dd), "完整日期"
    m = re.search(r"(\d{1,2})月(\d{1,2})日", s)
    if m:
        mm, dd = int(m.group(1)), int(m.group(2))
        if 1 <= mm <= 12 and 1 <= dd <= 31:
            return "2026-%02d-%02d" % (mm, dd), "月日(按2026)"
    for run in re.findall(r"\d+", s):
        if len(run) == 4:
            mm, dd = int(run[:2]), int(run[2:])
            if 1 <= mm <= 12 and 1 <= dd <= 31:
                return "2026-%02d-%02d" % (mm, dd), "MMDD(按2026)"
    return None, "未识别日期"

# ---------- 读取三张源表 ----------
class Group:
    __slots__ = ("name", "address", "province", "city", "contacts", "phones", "phones_norm",
                 "instr", "prod", "engr", "sources", "records", "notes")
    def __init__(self):
        self.name = ""; self.address = ""; self.province = None; self.city = None
        self.contacts = []; self.phones = []; self.phones_norm = []
        self.instr = []; self.prod = []; self.engr = []; self.sources = []
        self.records = []      # 原始行信息
        self.notes = []        # (text, column, file, sheet, row)

def add_unique(lst, v):
    if v is None:
        return
    v = str(v).strip()
    if v and v not in lst:
        lst.append(v)

def key_for(name, address, contact, phone):
    nn = norm(name); an = norm(address); pn = digits(phone) or digits(contact)
    if nn and an:
        return ("NA", nn, an)
    if nn and pn:
        return ("NP", nn, pn)
    return None

def build_groups():
    groups = OrderedDict()
    seq = [0]
    def get_group(name, address, contact, phone, province, city, instr, prod, engr, src,
                  src_file, src_sheet, src_row, field_json):
        nonempty = any(str(x or "").strip() for x in (name, address, contact, phone))
        if not nonempty:
            return None
        k = key_for(name, address, contact, phone)
        if k is None:
            seq[0] += 1
            k = ("U", seq[0])
        grp = groups.get(k)
        if grp is None:
            grp = Group(); groups[k] = grp
        if not grp.name and name:
            grp.name = str(name).strip()
        if not grp.address and address:
            grp.address = str(address).strip()
        if not grp.province and province:
            grp.province = str(province).strip()
        if not grp.city and city:
            grp.city = str(city).strip()
        add_unique(grp.contacts, clean_name_from_contact(contact) or (contact if contact else None))
        ph, ph_raw, pn = split_contact_phone(contact, phone)
        add_unique(grp.phones, ph_raw)
        add_unique(grp.phones_norm, pn)
        add_unique(grp.instr, instr); add_unique(grp.prod, prod); add_unique(grp.engr, engr)
        if src and src not in grp.sources:
            grp.sources.append(src)
        grp.records.append(dict(source=src, file=src_file, sheet=src_sheet, row=src_row, fields=field_json))
        return grp

    # F1 历史客户表
    wb = openpyxl.load_workbook(F1, read_only=True, data_only=True)
    ws = wb["Sheet1"]; rows = list(ws.iter_rows(values_only=True)); hdr = rows[0]
    def G(r, i): return r[i] if i < len(r) else None
    for ridx, r in enumerate(rows[1:], start=2):
        name = G(r, 1); addr = G(r, 2)
        contact = G(r, 4); phone = G(r, 5)
        prod = G(r, 6) or G(r, 0)   # 品名，缺则用“日期”列（实为产品线）
        grp = get_group(name, addr, contact, phone, None, None, G(r, 7), prod, G(r, 3),
                        "历史客户表", os.path.basename(F1), "Sheet1", ridx,
                        json.dumps({hdr[i]: G(r, i) for i in range(len(hdr))}, ensure_ascii=False, default=str))
        if grp:
            for ci, cn in ((11, "备注1"), (12, "备注2")):
                v = G(r, ci)
                if v not in (None, ""):
                    grp.notes.append((str(v), cn, os.path.basename(F1), "Sheet1", ridx))

    # F2 甘肃派工记录（Sheet1 有表头；Sheet2 无表头，列结构相同）
    wb2 = openpyxl.load_workbook(F2, read_only=True, data_only=True)
    s1 = list(wb2["Sheet1"].iter_rows(values_only=True)); f2hdr = s1[0]
    for sheet_name, data_rows, start_row in (("Sheet1", s1[1:], 2), ("Sheet2", list(wb2["Sheet2"].iter_rows(values_only=True)), 1)):
        for ridx, r in enumerate(data_rows, start=start_row):
            def H(r, i): return r[i] if i < len(r) else None
            name = H(r, 4); addr = H(r, 5); contact = H(r, 6); phone = H(r, 8) or H(r, 7)
            grp = get_group(name, addr, contact, phone, H(r, 2), H(r, 3), H(r, 11), H(r, 10), H(r, 1),
                            "甘肃派工记录", os.path.basename(F2), sheet_name, ridx,
                            json.dumps({("%s" % (f2hdr[i] if i < len(f2hdr) and f2hdr[i] else "列%d" % (i + 1))): H(r, i)
                                        for i in range(len(r))}, ensure_ascii=False, default=str))
            if grp:
                for ci, cn in ((19, "备注"), (20, "备注2")):
                    v = H(r, ci)
                    if v not in (None, ""):
                        grp.notes.append((str(v), cn, os.path.basename(F2), sheet_name, ridx))

    # F3 山东客户名单
    wb3 = openpyxl.load_workbook(F3, read_only=True, data_only=True)
    ws3 = wb3["Sheet1"]; rows3 = list(ws3.iter_rows(values_only=True)); hdr3 = rows3[0]
    def K(r, i): return r[i] if i < len(r) else None
    for ridx, r in enumerate(rows3[1:], start=2):
        name = K(r, 6); addr = K(r, 7); contact = K(r, 8)
        grp = get_group(name, addr, contact, contact, K(r, 3), K(r, 5), K(r, 0), None, None,
                        "山东客户名单", os.path.basename(F3), "Sheet1", ridx,
                        json.dumps({hdr3[i]: K(r, i) for i in range(len(hdr3))}, ensure_ascii=False, default=str))
        if grp:
            v = K(r, 9)
            if v not in (None, ""):
                grp.notes.append((str(v), "备注", os.path.basename(F3), "Sheet1", ridx))
    return groups

# ---------- 主构建 ----------
def build(db_path, xlsx_path):
    groups = build_groups()
    # 分配 customer_id
    customers = []
    for idx, grp in enumerate(groups.values(), start=1):
        cid = "C%06d" % idx
        grp2 = grp
        cust = dict(customer_id=cid, **{k: getattr(grp2, k) for k in
                    ("name", "address", "province", "city", "contacts", "phones", "phones_norm",
                     "instr", "prod", "engr", "sources", "records", "notes")})
        prov, city = derive_prov_city(grp.province, grp.city, grp.address)
        cust["province"], cust["city"] = prov, city
        customers.append(cust)

    # 生成沟通记录
    all_comms = []
    fidelity_fail = 0
    date_kinds = Counter()
    for cust in customers:
        segs = []
        for (text, col, sfile, ssheet, srow) in cust["notes"]:
            parts = split_note(text)
            pos = 0
            for (orig_round, content, explicit) in parts:
                idx = text.find(content, pos)
                if idx < 0:
                    fidelity_fail += 1
                else:
                    pos = idx + len(content)
                segs.append(dict(orig_round=orig_round, content=content, explicit=explicit,
                                 full=text, col=col, sfile=sfile, ssheet=ssheet, srow=srow))
        last_date = None
        for i, s in enumerate(segs, start=1):
            d, rule = parse_date(s["content"])
            date_kinds[rule] += 1
            s["round"] = i
            s["date"] = d
            s["date_rule"] = rule
            if d and (last_date is None or d > last_date):
                last_date = d
            all_comms.append((cust, s))
        cust["comm_count"] = len(segs)
        cust["last_date"] = last_date

    # 写入 DB
    if os.path.exists(db_path):
        os.remove(db_path)
    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    con = sqlite3.connect(db_path)
    con.executescript(open(os.path.join(PROJECT, "app", "schema.sql"), encoding="utf-8").read())
    # 用户：admin（强密码）+ 销售演示账号
    con.execute("INSERT INTO users(username,password_hash,display_name,role) VALUES(?,?,?,?)",
                ("admin", hash_password("Crm@2026!Init"), "系统管理员", "admin"))
    admin_id = con.execute("SELECT user_id FROM users WHERE username='admin'").fetchone()[0]
    for uname, dn in (("sales01", "张伟（销售）"), ("sales02", "李娜（销售）")):
        con.execute("INSERT INTO users(username,password_hash,display_name,role) VALUES(?,?,?, 'sales')",
                    (uname, hash_password("sales123"), dn))
    con.execute("INSERT INTO import_batches(filename,file_hash,import_mode,uploaded_by,total_rows,inserted,updated,skipped,status,note) VALUES(?,?,?,?,?,?,?,?,?,?)",
                ("客户数据重建_2026-12-18", "rebuild", "two_sheet", admin_id,
                 sum(len(c["records"]) for c in customers), len(customers), 0, 0, "success", "严格按原文备注拆分重建"))
    batch_id = con.execute("SELECT last_insert_rowid()").fetchone()[0]
    con.execute("INSERT INTO app_settings(setting_key,setting_value) VALUES('recommend.rules',?)",
                (json.dumps({"last_contact_days": 30, "include_grades": ["A", "B"], "daily_limit": 20,
                             "include_never_contact": False, "exclude_no_phone": True,
                             "order": "grade_then_days"}, ensure_ascii=False, default=str),))

    # customers + source_records
    src_rec_id = 0
    for cust in customers:
        con.execute("""INSERT INTO customers(customer_id,customer_name,province,city,address,contact_name,
            phone_raw,phone_normalized,customer_source_type,source_types,instrument_models,product_families,
            engineer,merge_basis,grade,grade_updated_at,status,owner_user_id,import_batch_id,
            communication_count,last_communication_date,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'C', datetime('now','localtime'),'active',?,?,?,?,datetime('now','localtime'),datetime('now','localtime'))""",
            (cust["customer_id"], cust["name"], cust["province"], cust["city"], cust["address"],
             (cust["contacts"][0] if cust["contacts"] else None),
             (cust["phones"][0] if cust["phones"] else None),
             (cust["phones_norm"][0] if cust["phones_norm"] else None),
             (cust["sources"][0] if cust["sources"] else None),
             "；".join(cust["sources"]), "、".join(cust["instr"]) or None, "、".join(cust["prod"]) or None,
             "、".join(cust["engr"]) or None, "导入创建", admin_id, batch_id,
             cust["comm_count"], cust["last_date"]))
        for rec in cust["records"]:
            src_rec_id += 1
            con.execute("""INSERT INTO source_records(source_record_id,customer_id,source_label,source_file,
                source_sheet,source_row_number,original_fields_json) VALUES(?,?,?,?,?,?,?)""",
                ("SR%06d" % src_rec_id, cust["customer_id"], rec["source"], rec["file"], rec["sheet"], rec["row"], rec["fields"]))

    # communications
    comm_id = 0
    for cust, s in all_comms:
        comm_id += 1
        con.execute("""INSERT INTO communications(communication_id,customer_id,communication_date,date_parse_rule,
            round_number,round_explicit,content,original_note_column,source_file,source_sheet,source_row_number,
            original_note_full,created_by) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            ("COM%07d" % comm_id, cust["customer_id"], s["date"], s["date_rule"], s["round"],
             ("原文序号%s" % s["orig_round"]) if s["explicit"] == "是" else "未标注序号",
             s["content"], s["col"], s["sfile"], s["ssheet"], s["srow"], s["full"], admin_id))
    con.commit()

    # 校验
    n_cust = con.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
    n_comm = con.execute("SELECT COUNT(*) FROM communications").fetchone()[0]
    n_dated = con.execute("SELECT COUNT(*) FROM communications WHERE communication_date IS NOT NULL").fetchone()[0]
    months = Counter(r[0][:7] for r in con.execute("SELECT communication_date FROM communications WHERE communication_date IS NOT NULL"))
    con.close()

    # 写 Excel
    write_excel(xlsx_path, customers, all_comms, src_rec_id)

    report = dict(customers=n_cust, communications=n_comm, dated=n_dated,
                  missing=n_comm - n_dated, fidelity_fail=fidelity_fail,
                  months=dict(sorted(months.items())), date_kinds=dict(date_kinds),
                  customers_with_comm=sum(1 for c in customers if c["comm_count"] > 0))
    return report

def write_excel(path, customers, all_comms, n_src):
    wb = openpyxl.Workbook(); wb.remove(wb.active)
    from openpyxl.styles import Font, PatternFill
    HFILL = PatternFill("solid", fgColor="2463EB"); HFONT = Font(color="FFFFFF", bold=True)
    def sheet(title, headers, rows):
        ws = wb.create_sheet(title); ws.append(headers)
        for c in ws[1]:
            c.fill = HFILL; c.font = HFONT
        for r in rows:
            ws.append(r)
        for col in ws.columns:
            ln = max((len(str(c.value)) for c in col if c.value is not None), default=8)
            ws.column_dimensions[col[0].column_letter].width = min(48, max(10, ln + 2))
        ws.freeze_panes = "A2"
        return ws
    # 客户主表
    sheet("客户主表",
          ["客户ID", "客户名称", "省份", "城市", "地址", "联系人", "联系电话", "客户来源类别",
           "涉及来源表", "仪器型号/设备", "产品族/品名", "服务工程师", "客户分级", "沟通次数", "最近沟通日期", "原始记录数量"],
          [[c["customer_id"], c["name"], c["province"], c["city"], c["address"],
            (c["contacts"][0] if c["contacts"] else ""), (c["phones"][0] if c["phones"] else ""),
            (c["sources"][0] if c["sources"] else ""), "；".join(c["sources"]),
            "、".join(c["instr"]), "、".join(c["prod"]), "、".join(c["engr"]), "C",
            c["comm_count"], c["last_date"] or "", len(c["records"])] for c in customers])
    # 沟通记录
    sheet("客户沟通记录",
          ["沟通记录ID", "客户ID", "客户名称", "沟通日期", "日期识别规则", "沟通轮次", "轮次是否原文明确",
           "沟通内容", "原始备注字段", "来源文件", "来源工作表", "来源行号", "原始备注全文"],
          [["COM%07d" % i, cust["customer_id"], cust["name"], s["date"] or "", s["date_rule"], s["round"],
            ("是（原文序号%s）" % s["orig_round"]) if s["explicit"] == "是" else "否（按顺序）",
            s["content"], s["col"], s["sfile"], s["ssheet"], s["srow"], s["full"]]
           for i, (cust, s) in enumerate(all_comms, start=1)])
    # 原始数据追溯
    rows = []
    for cust in customers:
        for rec in cust["records"]:
            rows.append([cust["customer_id"], rec["source"], rec["file"], rec["sheet"], rec["row"], rec["fields"]])
    sheet("原始数据追溯", ["客户ID", "来源表", "来源文件", "来源工作表", "原始Excel行号", "原始字段JSON"], rows)
    # 规则说明
    rules = [
        ["客户合并", "规范化名称+地址完全一致，或名称+电话完全一致才合并；否则独立建档"],
        ["备注拆分", "按序号 2、3、4…拆分；首次联系未标序号记为第1轮；兼容“2挂断”这类紧贴文字的序号"],
        ["沟通内容", "严格取原备注子串，只去首尾空白，不改写/总结/删减；原始备注全文另存"],
        ["日期-四位", "如 1014、1217 → 按 2026 年解释为 2026-10-14、2026-12-17"],
        ["日期-其它", "支持 2026-10-14、2026年10月14日、10月14日；无法识别则留空"],
        ["来源追溯", "每条沟通保留来源文件/工作表/行号与原始备注字段名"],
    ]
    sheet("字段映射与规则", ["项目", "规则"], rules)
    # 质量检查
    n_cust = len(customers)
    dated = sum(1 for c, s in all_comms if s["date"])
    months = Counter(s["date"][:7] for c, s in all_comms if s["date"])
    sheet("数据质量检查", ["检查项", "结果", "说明"], [
        ["客户数", n_cust, "三表合并去重后的客户主表记录数"],
        ["沟通记录数", len(all_comms), "备注按序号拆分出的独立沟通片段数"],
        ["有日期沟通数", dated, "成功识别日期的沟通记录数"],
        ["未识别日期数", len(all_comms) - dated, "原文无可靠日期的沟通记录（留空，不臆造）"],
        ["原始来源行数", n_src, "三表非空数据行总数"],
        ["有沟通客户数", sum(1 for c in customers if c["comm_count"] > 0), "至少一条沟通记录的客户"],
        ["无沟通客户数", sum(1 for c in customers if c["comm_count"] == 0), "备注为空的客户"],
        ["月份分布", json.dumps(dict(sorted(months.items())), ensure_ascii=False, default=str), "沟通日期(YYYY-MM)计数"],
    ])
    wb.save(path)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(PROJECT, "data", "crm.db"))
    ap.add_argument("--xlsx", default="/Users/yzy/Documents/deepseek-harness/default-workspace/客户CRM_数据重建_2026-12-18.xlsx")
    args = ap.parse_args()
    rep = build(args.db, args.xlsx)
    print("=== 重建完成 ===")
    for k, v in rep.items():
        print(f"  {k}: {v}")
    print("DB:", args.db)
    print("XLSX:", args.xlsx)
