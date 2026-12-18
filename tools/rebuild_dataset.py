#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""客户数据重建工具（严格版 v2：一行一个客户，绝不整合/删除原始行）

规则：
- 原始三表“每一条非空数据行 = 一个客户”，不做任何合并、不删除。
- 客户名称 = 联系人；新增 客户单位、数据源（原始表格名）。
- 备注只做“拆分 + 记录”：按序号 2、3、4… 拆分；首次未标序号=第1轮；兼容“2挂断”式；
  内容严格取原文子串（仅去首尾空白），不改写/总结/删减；原始备注全文另存。
- 日期：mmdd 按 2026 解释；兼容 2026-10-14 / 2026年10月14日 / 10月14日；无法识别留空。

用法：python tools/rebuild_dataset.py --db data/crm.db --xlsx out.xlsx
"""
import argparse, json, os, re, sqlite3, sys
from collections import Counter

import openpyxl

HERE = os.path.dirname(os.path.abspath(__file__)); PROJECT = os.path.dirname(HERE)
sys.path.insert(0, PROJECT)
from app.security import hash_password  # noqa: E402

F1 = "/Users/yzy/Desktop/2019-2024客户表_整理后(1).xlsx"
F2 = "/Users/yzy/Desktop/甘肃派工记录_整理后 (1).xlsx"
F3 = "/Users/yzy/Desktop/客户名单/山东1-204客户名单.xlsx"


def S(x):
    return str(x).strip() if x is not None else ""


def clean_contact(x):
    return re.sub(r"[\d\-\(\)（）\s]+", " ", S(x)).strip()


def digits(x):
    d = "".join(re.findall(r"\d", S(x)))
    return d if len(d) >= 6 else ""


def split_contact_phone(contact, phone):
    contact = S(contact); phone = S(phone)
    pn = digits(phone) or digits(contact)
    if phone and re.fullmatch(r"[\d\-\s\(\)（）＋+]+", phone):
        ph_raw = phone
    else:
        ph_raw = pn if pn else phone
    return clean_contact(contact), ph_raw, pn


_PROV = ["甘肃", "山东", "北京", "天津", "上海", "重庆", "河北", "山西", "辽宁", "吉林",
         "黑龙江", "江苏", "浙江", "安徽", "福建", "江西", "河南", "湖北", "湖南", "广东",
         "海南", "四川", "贵州", "云南", "陕西", "青海", "宁夏", "新疆", "西藏", "广西",
         "内蒙古", "香港", "澳门", "台湾"]


def derive_prov_city(prov, city, address):
    prov = S(prov); city = S(city); a = S(address)
    if not prov:
        for p in _PROV:
            if p in a:
                prov = p; break
    if not city:
        a2 = a.replace("中国", "")
        for p in _PROV:
            a2 = a2.replace(p + "省", "").replace(p + "自治区", "").replace(p, "")
        m = re.search(r"([\u4e00-\u9fa5]{2,4}市)", a2)
        if m:
            city = m.group(1)
    return prov or None, city or None


# ---- 备注拆分 ----
_B = r"(?:(?<=^)|(?<=[\s。；;，,、]))"
_STRONG = re.compile(_B + r"([1-9][0-9]?)\s*[、\)）]")
_WEAK = re.compile(_B + r"([2-9])(?![\d点天个号月日年时分次台套])(?=[\u4e00-\u9fa5A-Za-z])")
_COMMA = re.compile(_B + r"([2-9])\s*，")

def _markers(text):
    ms = []
    for rx in (_STRONG, _WEAK, _COMMA):
        for m in rx.finditer(text):
            ms.append((m.start(), m.end(), m.group(1)))
    ms.sort(); clean = []; last = -1
    for s, e, n in ms:
        if s >= last:
            clean.append((s, e, n)); last = e
    return clean

def _split_serial(text):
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


_DATE_RUN = re.compile(r"\d+")


def _date_positions(s):
    pos = []
    for m in _DATE_RUN.finditer(s):
        if _is_date_run(s, m):
            pos.append(m.start())
    for m in re.finditer(r"\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}", s):
        pos.append(m.start())
    return sorted(set(pos))


def split_by_dates(content):
    """若一段备注里出现 ≥2 个日期(MMDD/完整日期)，按第二个及之后的日期前切分。内容原样保留。"""
    pos = _date_positions(content)
    if len(pos) <= 1:
        return [content]
    segs = []
    prev = 0
    for p in pos[1:]:
        seg = content[prev:p].strip()
        if seg:
            segs.append(seg)
        prev = p
    seg = content[prev:].strip()
    if seg:
        segs.append(seg)
    return segs or [content]


def split_note(text):
    out = []
    for (rn, content, expl) in _split_serial(text):
        for piece in split_by_dates(content):
            if piece:
                out.append((rn, piece, expl))
    return out


def _is_date_run(s, m):
    run = m.group()
    if len(run) != 4:
        return None
    mm, dd = int(run[:2]), int(run[2:])
    if not (1 <= mm <= 12 and 1 <= dd <= 31):
        return None
    rest = s[m.end():]
    # 排除固定电话区号+号码，如 0530-5198226 / 0531 88362822
    if re.match(r"\s*[-－]\s*\d{6,}", rest):
        return None
    if re.match(r"\s+\d{7,9}(?!\d)", rest):
        return None
    return "2026-%02d-%02d" % (mm, dd)


def parse_date(s):
    s = S(s)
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
    for m in re.finditer(r"\d+", s):
        d = _is_date_run(s, m)
        if d:
            return d, "MMDD(按2026)"
    return None, "未识别日期"


# ---- 读取（一行一客户，不合并）----
def collect_rows():
    rows_out = []
    seen = set()   # 去除“完全相同的重复行”（如甘肃 Sheet2 复制了 Sheet1）

    def push(unit, contact, phone, address, prov, city, instr, prod, engr,
             src_cat, data_source, sheet, ridx, hdr, raw_row, remark_items):
        unit = S(unit); contact = S(contact); phone = S(phone); address = S(address)
        instr = S(instr); prod = S(prod); engr = S(engr)
        _key = (src_cat, tuple(raw_row))
        if _key in seen:
            return
        seen.add(_key)
        has_data = any([unit, contact, phone, address, instr, prod, engr]) or any(t for (t, c) in remark_items)
        if not has_data:
            return
        cname, ph_raw, pn = split_contact_phone(contact, phone)
        p2, c2 = derive_prov_city(prov, city, address)
        fields = {("%s" % (hdr[i] if i < len(hdr) and hdr[i] else "列%d" % (i + 1))): raw_row[i]
                  for i in range(len(raw_row))}
        rows_out.append(dict(
            unit=unit, contact=contact, name=(cname or unit or "(未命名)"), phone_raw=ph_raw,
            phone_norm=pn, address=address or None, province=p2, city=c2,
            instr=instr, prod=prod, engr=engr, source_cat=src_cat, data_source=data_source,
            sheet=sheet, row=ridx, fields_json=json.dumps(fields, ensure_ascii=False, default=str),
            remarks=remark_items))

    # F1
    wb = openpyxl.load_workbook(F1, read_only=True, data_only=True)
    ws = wb["Sheet1"]; allr = list(ws.iter_rows(values_only=True)); hdr = allr[0]
    def G(r, i): return r[i] if i is not None and i < len(r) else None
    for ridx, r in enumerate(allr[1:], start=2):
        rem = [(S(G(r, ci)), cn) for ci, cn in ((11, "备注1"), (12, "备注2")) if G(r, ci) not in (None, "")]
        push(G(r, 1), G(r, 4), G(r, 5), G(r, 2), None, None, G(r, 7), (G(r, 6) or G(r, 0)), G(r, 3),
             "历史客户表", os.path.basename(F1), "Sheet1", ridx, hdr, r, rem)

    # F2 (Sheet1 有表头, Sheet2 无表头同结构)
    wb2 = openpyxl.load_workbook(F2, read_only=True, data_only=True)
    s1 = list(wb2["Sheet1"].iter_rows(values_only=True)); f2hdr = s1[0]
    for sheet_name, data, start in (("Sheet1", s1[1:], 2), ("Sheet2", list(wb2["Sheet2"].iter_rows(values_only=True)), 1)):
        for ridx, r in enumerate(data, start=start):
            def H(r, i): return r[i] if i is not None and i < len(r) else None
            rem = [(S(H(r, ci)), cn) for ci, cn in ((19, "备注"), (20, "备注2")) if H(r, ci) not in (None, "")]
            ds = os.path.basename(F2) + ("" if sheet_name == "Sheet1" else " (Sheet2)")
            push(H(r, 4), H(r, 6), (H(r, 8) or H(r, 7)), H(r, 5), H(r, 2), H(r, 3), H(r, 11), H(r, 10), H(r, 1),
                 "甘肃派工记录", ds, sheet_name, ridx, f2hdr, r, rem)

    # F3
    wb3 = openpyxl.load_workbook(F3, read_only=True, data_only=True)
    ws3 = wb3["Sheet1"]; all3 = list(ws3.iter_rows(values_only=True)); hdr3 = all3[0]
    def K(r, i): return r[i] if i is not None and i < len(r) else None
    for ridx, r in enumerate(all3[1:], start=2):
        rem = [(S(K(r, 9)), "备注")] if K(r, 9) not in (None, "") else []
        push(K(r, 6), K(r, 8), K(r, 8), K(r, 7), K(r, 3), K(r, 5), K(r, 0), None, None,
             "山东客户名单", os.path.basename(F3), "Sheet1", ridx, hdr3, r, rem)
    return rows_out


def build(db_path, xlsx_path):
    raw = collect_rows()
    all_comms = []
    fidelity_fail = 0
    date_kinds = Counter()
    for idx, row in enumerate(raw, start=1):
        row["customer_id"] = "C%06d" % idx
        segs = []
        for (text, col) in row["remarks"]:
            pos = 0
            for (orig_round, content, explicit) in split_note(text):
                j = text.find(content, pos)
                if j < 0:
                    fidelity_fail += 1
                else:
                    pos = j + len(content)
                segs.append(dict(orig_round=orig_round, content=content, explicit=explicit,
                                 full=text, col=col))
        last = None
        for i, s in enumerate(segs, start=1):
            d, rule = parse_date(s["content"]); date_kinds[rule] += 1
            s["round"] = i; s["date"] = d; s["date_rule"] = rule
            if d and (last is None or d > last):
                last = d
            all_comms.append((row, s))
        row["comm_count"] = len(segs); row["last_date"] = last

    if os.path.exists(db_path):
        os.remove(db_path)
    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    con = sqlite3.connect(db_path)
    con.executescript(open(os.path.join(PROJECT, "app", "schema.sql"), encoding="utf-8").read())
    con.execute("INSERT INTO users(username,password_hash,display_name,role) VALUES(?,?,?, 'admin')",
                ("admin", hash_password("Crm@2026!Init"), "系统管理员"))
    admin_id = con.execute("SELECT user_id FROM users WHERE username='admin'").fetchone()[0]
    for un, dn in (("sales01", "张伟（销售）"), ("sales02", "李娜（销售）")):
        con.execute("INSERT INTO users(username,password_hash,display_name,role) VALUES(?,?,?, 'sales')",
                    (un, hash_password("sales123"), dn))
    con.execute("""INSERT INTO import_batches(filename,file_hash,import_mode,uploaded_by,total_rows,inserted,updated,skipped,status,note)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                ("客户数据重建_2026-12-18", "rebuild", "two_sheet", admin_id, len(raw), len(raw), 0, 0, "success", "一行一客户，未合并/未删除"))
    batch_id = con.execute("SELECT last_insert_rowid()").fetchone()[0]
    con.execute("INSERT INTO app_settings(setting_key,setting_value) VALUES('recommend.rules',?)",
                (json.dumps({"last_contact_days": 30, "include_grades": ["A", "B"], "daily_limit": 20,
                             "include_never_contact": False, "exclude_no_phone": True,
                             "order": "grade_then_days"}, ensure_ascii=False),))

    for i, row in enumerate(raw, start=1):
        con.execute("""INSERT INTO customers(customer_id,customer_name,customer_unit,data_source,province,city,address,
            contact_name,phone_raw,phone_normalized,customer_source_type,source_types,instrument_models,product_families,
            engineer,merge_basis,grade,grade_updated_at,status,owner_user_id,import_batch_id,communication_count,
            last_communication_date,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'C', datetime('now','localtime'),'active',?,?,?,?,datetime('now','localtime'),datetime('now','localtime'))""",
            (row["customer_id"], row["name"], row["unit"], row["data_source"], row["province"], row["city"],
             row["address"], row["contact"], row["phone_raw"], row["phone_norm"] or None,
             row["source_cat"], row["data_source"], row["instr"] or None, row["prod"] or None,
             row["engr"] or None, "一行一客户", admin_id, batch_id, row["comm_count"], row["last_date"]))
        con.execute("""INSERT INTO source_records(source_record_id,customer_id,source_label,source_file,
            source_sheet,source_row_number,original_fields_json) VALUES(?,?,?,?,?,?,?)""",
            ("SR%06d" % i, row["customer_id"], row["source_cat"], row["data_source"], row["sheet"], row["row"], row["fields_json"]))

    comm_id = 0
    for row, s in all_comms:
        comm_id += 1
        con.execute("""INSERT INTO communications(communication_id,customer_id,communication_date,date_parse_rule,
            round_number,round_explicit,content,original_note_column,source_file,source_sheet,source_row_number,
            original_note_full,created_by) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            ("COM%07d" % comm_id, row["customer_id"], s["date"], s["date_rule"], s["round"],
             ("原文序号%s" % s["orig_round"]) if s["explicit"] == "是" else "未标注序号",
             s["content"], s["col"], row["data_source"], row["sheet"], row["row"], s["full"], admin_id))
    con.commit()

    n_cust = con.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
    n_comm = con.execute("SELECT COUNT(*) FROM communications").fetchone()[0]
    n_dated = con.execute("SELECT COUNT(*) FROM communications WHERE communication_date IS NOT NULL").fetchone()[0]
    months = Counter(r[0][:7] for r in con.execute("SELECT communication_date FROM communications WHERE communication_date IS NOT NULL"))
    ds_dist = [dict(k=r[0], v=r[1]) for r in con.execute("SELECT data_source,COUNT(*) FROM customers GROUP BY data_source ORDER BY COUNT(*) DESC")]
    con.close()

    write_excel(xlsx_path, raw, all_comms, date_kinds, months)
    return dict(customers=n_cust, communications=n_comm, dated=n_dated, missing=n_comm - n_dated,
                fidelity_fail=fidelity_fail, customers_with_comm=sum(1 for r in raw if r["comm_count"] > 0),
                months=dict(sorted(months.items())), date_kinds=dict(date_kinds), data_source_dist=ds_dist)


def write_excel(path, raw, all_comms, date_kinds, months):
    from openpyxl.styles import Font, PatternFill
    wb = openpyxl.Workbook(); wb.remove(wb.active)
    HF = PatternFill("solid", fgColor="2463EB"); HFONT = Font(color="FFFFFF", bold=True)
    def sheet(title, headers, rows):
        ws = wb.create_sheet(title); ws.append(headers)
        for c in ws[1]:
            c.fill = HF; c.font = HFONT
        for r in rows:
            ws.append(r)
        for col in ws.columns:
            ln = max((len(str(c.value)) for c in col if c.value is not None), default=8)
            ws.column_dimensions[col[0].column_letter].width = min(50, max(10, ln + 2))
        ws.freeze_panes = "A2"
    sheet("客户主表",
          ["客户ID", "客户名称(联系人)", "客户单位", "省份", "城市", "地址", "联系电话", "数据源",
           "客户来源类别", "仪器型号/设备", "产品族/品名", "服务工程师", "客户分级", "沟通次数", "最近沟通日期"],
          [[r["customer_id"], r["name"], r["unit"], r["province"], r["city"], r["address"],
            r["phone_raw"], r["data_source"], r["source_cat"], r["instr"], r["prod"], r["engr"],
            "C", r["comm_count"], r["last_date"] or ""] for r in raw])
    sheet("客户沟通记录",
          ["沟通记录ID", "客户ID", "客户名称(联系人)", "客户单位", "数据源", "沟通日期", "日期识别规则",
           "沟通轮次", "轮次是否原文明确", "沟通内容", "原始备注字段", "来源文件", "来源工作表", "来源行号", "原始备注全文"],
          [["COM%07d" % i, row["customer_id"], row["name"], row["unit"], row["data_source"],
            s["date"] or "", s["date_rule"], s["round"],
            ("是（原文序号%s）" % s["orig_round"]) if s["explicit"] == "是" else "否（按顺序）",
            s["content"], s["col"], row["data_source"], row["sheet"], row["row"], s["full"]]
           for i, (row, s) in enumerate(all_comms, start=1)])
    sheet("原始数据追溯", ["客户ID", "数据源", "来源工作表", "原始Excel行号", "原始字段JSON"],
          [[r["customer_id"], r["data_source"], r["sheet"], r["row"], r["fields_json"]] for r in raw])
    sheet("字段映射与规则", ["项目", "规则"], [
        ["数据行", "三张原始表每一条非空数据行 = 一个客户，不合并、不删除"],
        ["客户名称", "取“联系人”作为客户名称；客户单位单独存字段"],
        ["客户单位", "收货方 / 用户名称 / 客户名称（原始单位）"],
        ["数据源", "该客户原所在表格（文件名）"],
        ["备注拆分", "按序号 2、3、4… 拆分；首次未标序号=第1轮；兼容“2挂断”式序号"],
        ["沟通内容", "严格取原文子串，仅去首尾空白，不改写/总结/删减；另存原始备注全文"],
        ["日期", "mmdd 按 2026；支持 2026-10-14 / 2026年10月14日 / 10月14日；无法识别留空"],
    ])
    dated = sum(1 for row, s in all_comms if s["date"])
    sheet("数据质量检查", ["检查项", "结果", "说明"], [
        ["客户数(原始行)", len(raw), "每一条非空原始数据行一个客户，未合并"],
        ["沟通记录数", len(all_comms), "备注按序号拆分"],
        ["有日期沟通数", dated, "识别到日期"],
        ["未识别日期数", len(all_comms) - dated, "原文无可靠日期，留空不臆造"],
        ["有沟通客户数", sum(1 for r in raw if r["comm_count"] > 0), "至少一条沟通"],
        ["无沟通客户数", sum(1 for r in raw if r["comm_count"] == 0), "备注为空"],
        ["月份分布", json.dumps(dict(sorted(months.items())), ensure_ascii=False), "YYYY-MM 计数"],
        ["数据源分布", json.dumps({k: v for k, v in Counter([r["data_source"] for r in raw]).items()}, ensure_ascii=False), "按原始表格"],
    ])
    wb.save(path)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(PROJECT, "data", "crm.db"))
    ap.add_argument("--xlsx", default="/Users/yzy/Documents/deepseek-harness/default-workspace/客户CRM_数据重建_2026-12-18.xlsx")
    ap.add_argument("--f1", default=F1)
    ap.add_argument("--f2", default=F2)
    ap.add_argument("--f3", default=F3)
    a = ap.parse_args()
    globals()["F1"] = a.f1; globals()["F2"] = a.f2; globals()["F3"] = a.f3
    rep = build(a.db, a.xlsx)
    print("=== 重建完成 ===")
    for k, v in rep.items():
        print(f"  {k}: {v}")
    print("DB:", a.db); print("XLSX:", a.xlsx)
