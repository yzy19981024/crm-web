"""Excel 导入 / 导出 / 模板生成。

支持两种导入模板：
  - two_sheet：两个工作表「客户主表」「客户沟通记录」（与源数据一致）
  - wide     ：单个工作表，一行 = 一个客户 + 一条沟通
"""
import csv
import io
import re
from datetime import datetime

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.services.customer_service import digits, next_communication_id, next_customer_id, norm, recalc_stats

# ---- 列定义 ----
CUSTOMER_COLS = [
    ("客户ID", "customer_id"), ("客户名称", "customer_name"), ("省份", "province"), ("城市", "city"),
    ("地址", "address"), ("联系人", "contact_name"), ("联系电话", "phone_raw"),
    ("客户来源类别", "customer_source_type"), ("涉及来源表", "source_types"),
    ("仪器型号/设备", "instrument_models"), ("产品族/品名", "product_families"),
    ("工程师/服务工程师", "engineer"), ("客户分级", "grade"),
]
COMM_COLS = [
    ("客户ID", "customer_id"), ("沟通日期", "communication_date"), ("沟通轮次", "round_number"),
    ("沟通内容", "content"), ("通话结果", "contact_result"), ("客户分级(沟通后)", "grade_after"),
    ("下次跟进", "next_follow_up_date"), ("原始备注全文", "original_note_full"),
    ("原始备注字段", "original_note_column"), ("来源文件", "source_file"),
]
WIDE_COLS = CUSTOMER_COLS + [
    ("沟通日期", "communication_date"), ("沟通轮次", "round_number"), ("沟通内容", "content"),
    ("通话结果", "contact_result"), ("客户分级(沟通后)", "grade_after"), ("下次跟进", "next_follow_up_date"),
]

_HEADER_FILL = PatternFill("solid", fgColor="2463EB")
_HEADER_FONT = Font(color="FFFFFF", bold=True)


def _sheet(wb, keywords, exclude=()):
    for ws in wb.worksheets:
        name = ws.title
        if any(k in name for k in keywords) and not any(x in name for x in exclude):
            return ws
    return None


# ---- 表头识别（容错：用户常改模板表头 / 加空格星号 / 表头不在第一行）----
HEADER_ALIASES = {
    "客户ID": ["客户id", "客户编号", "客户编码", "客户号", "编号", "ID"],
    "客户名称": ["客户名称", "客户名", "客户", "名称", "客户姓名", "单位名称", "企业名称", "公司名称"],
    "省份": ["省份", "省", "所在省份"],
    "城市": ["城市", "市", "所在城市"],
    "地址": ["地址", "客户地址", "详细地址", "单位地址", "通讯地址"],
    "联系人": ["联系人", "姓名", "联系人姓名", "联络人"],
    "联系电话": ["联系电话", "电话", "手机", "手机号", "手机号码", "联系方式", "电话号码"],
    "客户来源类别": ["客户来源类别", "客户来源", "来源", "来源类别"],
    "涉及来源表": ["涉及来源表", "来源表", "涉及来源"],
    "仪器型号/设备": ["仪器型号/设备", "仪器型号", "设备", "仪器"],
    "产品族/品名": ["产品族/品名", "产品族", "品名", "产品"],
    "工程师/服务工程师": ["工程师/服务工程师", "工程师", "服务工程师"],
    "客户分级": ["客户分级", "分级", "等级", "客户等级"],
    "沟通日期": ["沟通日期", "联系日期", "日期"],
    "沟通轮次": ["沟通轮次", "轮次", "沟通次数", "次数"],
    "沟通内容": ["沟通内容", "沟通记录", "联络内容", "联系内容", "沟通情况", "内容", "备注"],
    "通话结果": ["通话结果", "通话情况", "接通情况", "结果"],
    "客户分级(沟通后)": ["客户分级(沟通后)", "沟通后分级", "分级(沟通后)"],
    "下次跟进": ["下次跟进", "下次跟进日期", "下次联系", "跟进日期"],
    "原始备注全文": ["原始备注全文", "原始备注", "备注全文"],
    "原始备注字段": ["原始备注字段", "备注字段"],
    "来源文件": ["来源文件", "来源表文件", "文件名"],
}

HEADER_SCAN_ROWS = 12


def _normh(v):
    s = str(v or "").strip().lower()
    for ch in (" ", "\u3000", "*", "＊", "：", ":", "\n"):
        s = s.replace(ch, "")
    return s.replace("（", "(").replace("）", ")")


_ALIAS_CANON = {}
for _canon, _aliases in HEADER_ALIASES.items():
    for _a in [_canon] + _aliases:
        _ALIAS_CANON.setdefault(_normh(_a), _canon)


def _row_values(ws, r):
    return next(ws.iter_rows(min_row=r, max_row=r, values_only=True), None) or ()


def _map_header_row(row):
    hidx = {}
    for i, h in enumerate(row):
        canon = _ALIAS_CANON.get(_normh(h))
        if canon and canon not in hidx:
            hidx[canon] = i
    return hidx


def _find_header(ws, required=("客户名称",)):
    """在前若干行里找最像表头的一行，返回 (行号, {标准列名: 列下标})。"""
    best_r, best = 1, _map_header_row(_row_values(ws, 1))
    for r in range(1, HEADER_SCAN_ROWS + 1):
        hidx = _map_header_row(_row_values(ws, r))
        if len(hidx) > len(best):
            best_r, best = r, hidx
        if any(k in hidx for k in required) and len(hidx) >= 2:
            return r, hidx
    return best_r, best


def _headers(ws):
    """兼容旧调用：返回第 1 行（或自动识别行）的标准列名映射。"""
    _r, hidx = _find_header(ws)
    return hidx


def _detail_new(ws, head_row, hidx):
    header_row = _row_values(ws, head_row)
    cols = []
    for i, raw in enumerate(header_row):
        if raw is None:
            continue
        cols.append({"col": get_column_letter(i + 1), "header": str(raw).strip(),
                     "mapped": _ALIAS_CANON.get(_normh(raw))})
    colmap = {}
    for i, raw in enumerate(header_row):
        colmap[i] = {"col": get_column_letter(i + 1),
                     "header": (str(raw).strip() if raw is not None else ""),
                     "mapped": _ALIAS_CANON.get(_normh(raw)) or "",
                     "filled": 0, "samples": []}
    return {
        "sheet": ws.title, "header_row": head_row, "header": cols,
        "rows": 0, "importable": 0, "skipped_missing_name": 0, "skipped_missing_content": 0,
        "name_filled": 0, "samples": [],
        "name_column": get_column_letter(hidx["客户名称"] + 1) if "客户名称" in hidx else None,
        "missing_required": [] if "客户名称" in hidx else ["客户名称"],
        "hint": "", "_colmap": colmap,
    }


def _detail_hint(d):
    if d["rows"] and d["skipped_missing_name"] >= d["rows"]:
        return ("「客户名称」列（%s 列）全部为空：数据很可能整体错列（粘贴时没有从「客户名称」列开始），"
                "这些行已全部跳过，请检查列位置。" % (d["name_column"] or "?"))
    if d["rows"] and d["skipped_missing_name"] > d["rows"] * 0.5:
        return "超过一半的数据行「客户名称」为空，已被跳过；请确认粘贴的数据是否与模板列对齐。"
    if d["missing_required"]:
        return "未识别到「客户名称」列，请使用模板表头或手动核对列名。"
    return ""


def _brief_row(row, hidx, limit=6):
    out = {}
    for canon, i in hidx.items():
        v = _cell(row, hidx, canon)
        if v:
            out[canon] = v[:24]
        if len(out) >= limit:
            break
    return out


def _detail_feed(d, row, row_no):
    hidx = d.get("_hidx", {})
    d["rows"] += 1
    colmap = d.setdefault("_colmap", {})
    for i, v in enumerate(row):
        if i not in colmap:
            colmap[i] = {"col": get_column_letter(i + 1), "header": "", "mapped": "",
                         "filled": 0, "samples": []}
        if v is None or (isinstance(v, str) and not v.strip()):
            continue
        cm = colmap[i]
        cm["filled"] += 1
        if len(cm["samples"]) < 3:
            cm["samples"].append(str(v).strip()[:24])
    explicit = _cell(row, hidx, "客户ID")
    name = _cell(row, hidx, "客户名称")
    if name:
        d["name_filled"] += 1
    if not name and not explicit:
        d["skipped_missing_name"] += 1
        if len(d["samples"]) < 10:
            d["samples"].append({"row": row_no, "missing": ["客户名称"], "values": _brief_row(row, hidx)})
        return
    d["importable"] += 1
    if not (_cell(row, hidx, "沟通内容") or "").strip():
        d["skipped_missing_content"] += 1


def _finalize_detail(d):
    colmap = d.pop("_colmap", {})
    d["columns"] = [colmap[i] for i in sorted(colmap)]
    low = (not d.get("name_column")) or (d["rows"] and d["name_filled"] < d["rows"] * 0.5)
    cands = []
    if low:
        for c in d["columns"]:
            if not c["filled"] or c["col"] == d.get("name_column"):
                continue
            score = sum(1 for x in c["samples"] if _looks_like_name(x))
            uniq = len(set(c["samples"]))
            if score:
                cands.append(dict(c, score=score, uniq=uniq))
        cands.sort(key=lambda c: (-(c["score"] * 2 + c["uniq"]), -c["filled"]))
    d["name_candidates"] = cands[:6]
    return d


def _looks_like_name(v):
    v = str(v or "").strip()
    if len(v) < 2 or len(v) > 40:
        return False
    if re.match(r"^[0-9.:\-/年月日\s]+$", v):
        return False
    if digits(v) and len(digits(v)) >= 7:
        return False
    return True


def analyze_file(content: bytes, mode: str = "wide", name_col: str = "") -> dict:
    """只解析不写库：返回表头识别结果、可导入/跳过行数及原因，供前端导入前预览。"""
    wb = load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    try:
        names = [ws.title for ws in wb.worksheets]
        if mode == "wide":
            sh = _sheet(wb, ["宽表", "沟通"]) or wb.worksheets[0]
            head_row, hidx = _find_header(sh)
            _ni = _col_index(name_col)
            if _ni is not None:
                hidx["客户名称"] = _ni
            d = _detail_new(sh, head_row, hidx)
            d["_hidx"] = hidx
            for row_no, row in enumerate(sh.iter_rows(min_row=head_row + 1, values_only=True), start=head_row + 1):
                if not row or not any(row):
                    continue
                _detail_feed(d, row, row_no)
            d.pop("_hidx", None)
            d["hint"] = _detail_hint(d)
            d["mode"] = "wide"
            d["sheet_names"] = names
            return _finalize_detail(d)
        # 两 Sheet：客户主表 + 沟通表
        csh = _sheet(wb, ["客户主表", "客户", "名单"], exclude=["沟通"])
        msh = _sheet(wb, ["沟通", "记录"], exclude=[])
        if csh is None:
            wsh = _sheet(wb, ["宽表", "沟通"])
            if wsh is not None:
                # 与 import_file 行为一致：没有客户主表时按单表宽表解析
                head_row, hidx = _find_header(wsh)
                _ni = _col_index(name_col)
                if _ni is not None:
                    hidx["客户名称"] = _ni
                d = _detail_new(wsh, head_row, hidx)
                d["_hidx"] = hidx
                for row_no, row in enumerate(wsh.iter_rows(min_row=head_row + 1, values_only=True), start=head_row + 1):
                    if not row or not any(row):
                        continue
                    _detail_feed(d, row, row_no)
                d.pop("_hidx", None)
                d["hint"] = _detail_hint(d)
                d["mode"] = "wide" if mode == "wide" else "two_sheet"
                d["mode_suggest"] = "wide"
                d["note"] = "未找到「客户主表」，已按单表宽表解析（导入时会自动按宽表处理）。"
                d["sheet_names"] = names
                return _finalize_detail(d)
            d = _detail_new(wb.worksheets[0], 1, {})
            d["hint"] = "未找到「客户主表」工作表，请按两 Sheet 模板整理，或改用单表宽表模板导入。"
            d["mode"] = "two_sheet"
            d["sheet_names"] = names
            return _finalize_detail(d)
        head_row, hidx = _find_header(csh)
        _ni = _col_index(name_col)
        if _ni is not None:
            hidx["客户名称"] = _ni
        d = _detail_new(csh, head_row, hidx)
        d["_hidx"] = hidx
        for row_no, row in enumerate(csh.iter_rows(min_row=head_row + 1, values_only=True), start=head_row + 1):
            if not row or not any(row):
                continue
            _detail_feed(d, row, row_no)
        d.pop("_hidx", None)
        d["hint"] = _detail_hint(d)
        if msh is not None:
            mrow, mhidx = _find_header(msh, required=("客户ID",))
            d["comm_sheet"] = msh.title
            d["comm_rows"] = sum(1 for row in msh.iter_rows(min_row=mrow + 1, values_only=True) if row and any(row))
        d["mode"] = "two_sheet"
        d["sheet_names"] = names
        return _finalize_detail(d)
    finally:
        wb.close()


def _cell(row, hidx, name):
    i = hidx.get(name)
    if i is None or i >= len(row):
        return ""
    v = row[i]
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d")
    return str(v).strip()


def _grade(v):
    v = (str(v or "").strip().upper()[:1])
    return v if v in ("A", "B", "C", "D") else "C"


def _prov_city(prov, city, address):
    prov = (prov or "").strip() or None
    city = (city or "").strip() or None
    a = address or ""
    if not prov:
        if "甘肃" in a:
            prov = "甘肃"
        elif "山东" in a:
            prov = "山东"
    if not city:
        m = re.search(r"([\u4e00-\u9fa5]{2,5}市)", a)
        if m:
            city = m.group(1)
    return prov, city


# ---------------- 模板 ----------------
def build_template(mode: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "说明"
    _guide(ws, mode)

    if mode == "wide":
        sh = wb.create_sheet("客户沟通记录(宽表)")
        _write_header(sh, [c[0] for c in WIDE_COLS])
        _example_wide(sh)
    else:
        sh1 = wb.create_sheet("客户主表")
        _write_header(sh1, [c[0] for c in CUSTOMER_COLS])
        sh1.append(["", "示例客户有限公司", "山东", "济南市", "济南市历下区××路1号", "张经理",
                    "13800000000", "历史客户表", "历史客户表", "iCAP RQ", "ICP-MS", "李工", "B"])
        sh2 = wb.create_sheet("客户沟通记录")
        _write_header(sh2, [c[0] for c in COMM_COLS])
        sh2.append(["", "2026-12-01", "1", "首次沟通，客户有采购意向，已发送资料。", "接通", "B", "2026-12-10", "", "", "示例.xlsx"])
    for s in wb.worksheets:
        _autosize(s)
    buf = io.BytesIO(); wb.save(buf); return buf.getvalue()


def _guide(ws, mode):
    ws.append(["客户电联辅助系统 · 导入模板说明"])
    ws.append([])
    if mode == "wide":
        rows = [
            ("模板模式", "单表宽表：一行 = 一个客户 + 一条沟通记录"),
            ("工作表", "「客户沟通记录(宽表)」"),
            ("必填列", "客户名称"),
            ("客户分级", "A/B/C/D，留空默认 C"),
            ("沟通日期", "YYYY-MM-DD，可留空（导入后可在前台补录）"),
            ("沟通轮次", "留空则自动按该客户现有轮次 +1 生成"),
            ("多行同客户", "同一客户多条沟通时，重复填写客户名称/地址即可，系统按名称+地址去重合并"),
            ("日期规则", "四位 MMDD 会按规则解释为 2026 年"),
        ]
    else:
        rows = [
            ("模板模式", "两表：客户主表 + 客户沟通记录，用客户ID关联"),
            ("工作表", "「客户主表」「客户沟通记录」"),
            ("客户ID", "可留空，系统自动生成 C000001…；两表靠客户ID关联"),
            ("必填列", "客户主表：客户名称；沟通记录：客户ID、沟通内容"),
            ("客户分级", "A/B/C/D，留空默认 C"),
            ("沟通日期", "YYYY-MM-DD，可留空（导入后可在前台补录）"),
            ("多沟通", "一个客户可有多条沟通，客户ID相同即可"),
            ("日期规则", "四位 MMDD 会按规则解释为 2026 年"),
        ]
    ws.append(["项目", "说明"])
    for k, v in rows:
        ws.append([k, v])
    ws["A1"].font = Font(bold=True, size=14)
    ws["A3"].font = Font(bold=True)
    ws["B3"].font = Font(bold=True)


def _write_header(ws, headers):
    ws.append(headers)
    for i, _ in enumerate(headers, 1):
        c = ws.cell(row=1, column=i)
        c.fill = _HEADER_FILL; c.font = _HEADER_FONT
        c.alignment = Alignment(horizontal="center", vertical="center")
    ws.freeze_panes = "A2"


def _example_wide(sh):
    sh.append(["", "示例客户有限公司", "山东", "济南市", "济南市历下区××路1号", "张经理", "13800000000",
               "历史客户表", "历史客户表", "iCAP RQ", "ICP-MS", "李工", "B",
               "2026-12-01", "", "首次沟通，客户有采购意向。", "接通", "B", "2026-12-10"])


def _autosize(ws):
    for col in ws.columns:
        length = max((len(str(c.value)) for c in col if c.value is not None), default=8)
        ws.column_dimensions[get_column_letter(col[0].column)].width = min(40, max(10, length + 2))


# ---------------- 导入 ----------------
def _col_index(letter: str):
    """把列字母（A/B/C…）或 1 开始序号转成 0 开始的下标。"""
    letter = (letter or "").strip()
    if not letter:
        return None
    if letter.isdigit():
        return int(letter) - 1
    try:
        from openpyxl.utils import column_index_from_string
        return column_index_from_string(letter.upper()) - 1
    except Exception:
        return None


def import_file(user, filename: str, content: bytes, mode: str = "two_sheet", name_col: str = "") -> dict:
    from app.database import db
    wb = load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    result = {"inserted": 0, "updated": 0, "skipped": 0, "communications": 0, "errors": []}

    with db() as conn:
        cur = conn.execute(
            "INSERT INTO import_batches(filename,import_mode,uploaded_by,total_rows,status,note) VALUES(?,?,?,?,?,?)",
            (filename, mode, user["user_id"], 0, "success", ""),
        )
        batch_id = cur.lastrowid

        # 该用户名下已有客户索引（去重）
        existing = conn.execute(
            "SELECT customer_id,customer_name,address,phone_normalized FROM customers WHERE owner_user_id=?",
            (user["user_id"],),
        ).fetchall()
        by_na, by_np = {}, {}
        for r in existing:
            n = norm(r["customer_name"])
            if n and r["address"]:
                by_na[(n, norm(r["address"]))] = r["customer_id"]
            if n and r["phone_normalized"]:
                by_np[(n, r["phone_normalized"])] = r["customer_id"]

        # 轮次游标
        round_cursor = {}

        def _insert_customer(cid, cd):
            conn.execute(
                """INSERT INTO customers(customer_id,customer_name,province,city,address,contact_name,phone_raw,
                    phone_normalized,customer_source_type,source_types,instrument_models,product_families,engineer,
                    merge_basis,grade,grade_updated_at,status,owner_user_id,import_batch_id)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,datetime('now','localtime'),'active',?,?)""",
                (cid, cd["customer_name"], cd["province"], cd["city"], cd["address"], cd["contact_name"],
                 cd["phone_raw"], cd["_phone_norm"], cd["customer_source_type"], cd["source_types"],
                 cd["instrument_models"], cd["product_families"], cd["engineer"], "导入创建", cd["grade"],
                 user["user_id"], batch_id),
            )

        def get_or_create(cd, allow_dedup=True):
            explicit = cd.get("customer_id")
            # 源数据带明确客户ID：按原ID保留，不做合并（保持一客户一档）
            if explicit:
                ex = conn.execute("SELECT customer_id FROM customers WHERE customer_id=?", (explicit,)).fetchone()
                if ex:
                    result["updated"] += 1
                    return explicit, False
                _insert_customer(explicit, cd)
                result["inserted"] += 1
                return explicit, True
            n = norm(cd["customer_name"])
            key_na = (n, norm(cd["address"]))
            key_np = (n, cd["_phone_norm"])
            cid = None
            if allow_dedup:
                if cd["address"] and key_na in by_na:
                    cid = by_na[key_na]
                elif cd["_phone_norm"] and key_np in by_np:
                    cid = by_np[key_np]
            if cid:
                conn.execute(
                    """UPDATE customers SET
                        province=COALESCE(NULLIF(province,''),?), city=COALESCE(NULLIF(city,''),?),
                        contact_name=COALESCE(NULLIF(contact_name,''),?), phone_raw=COALESCE(NULLIF(phone_raw,''),?),
                        phone_normalized=COALESCE(NULLIF(phone_normalized,''),?), instrument_models=COALESCE(NULLIF(instrument_models,''),?),
                        updated_at=datetime('now','localtime') WHERE customer_id=?""",
                    (cd["province"], cd["city"], cd["contact_name"], cd["phone_raw"], cd["_phone_norm"],
                     cd["instrument_models"], cid),
                )
                result["updated"] += 1
                return cid, False
            cid = next_customer_id(conn)
            _insert_customer(cid, cd)
            if cd["address"]:
                by_na[key_na] = cid
            if cd["_phone_norm"]:
                by_np[key_np] = cid
            result["inserted"] += 1
            return cid, True

        def add_comm(cid, cd, cm):
            content = (cm.get("content") or "").strip()
            if not content:
                result["skipped"] += 1
                return
            rn = cm.get("round_number")
            try:
                rn = int(rn) if rn not in ("", None) else None
            except Exception:
                rn = None
            if not rn:
                if cid not in round_cursor:
                    row = conn.execute("SELECT COALESCE(MAX(round_number),0) m FROM communications WHERE customer_id=?", (cid,)).fetchone()
                    round_cursor[cid] = int(row["m"])
                round_cursor[cid] += 1
                rn = round_cursor[cid]
            conn.execute(
                """INSERT INTO communications(communication_id,customer_id,communication_date,round_number,
                    round_explicit,content,contact_result,grade_after,next_follow_up_date,original_note_full,
                    original_note_column,source_file,created_by)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (next_communication_id(conn), cid, cm.get("communication_date") or None, rn,
                 "否", content, cm.get("contact_result") or None,
                 (cm.get("grade_after") or None), cm.get("next_follow_up_date") or None,
                 cm.get("original_note_full") or None, cm.get("original_note_column") or None,
                 cm.get("source_file") or filename, user["user_id"]),
            )
            if cm.get("grade_after"):
                conn.execute("UPDATE customers SET grade=?,grade_updated_at=datetime('now','localtime') WHERE customer_id=?",
                             (_grade(cm["grade_after"]), cid))
            result["communications"] += 1

        def cd_from(row, hidx, base=None):
            b = base or {}
            name = _cell(row, hidx, "客户名称")
            addr = _cell(row, hidx, "地址")
            prov, city = _prov_city(_cell(row, hidx, "省份"), _cell(row, hidx, "城市"), addr)
            phone = _cell(row, hidx, "联系电话")
            contact = _cell(row, hidx, "联系人")
            pnorm = digits(phone) or digits(contact)
            return {
                "customer_id": _cell(row, hidx, "客户ID") or b.get("customer_id"),
                "customer_name": name, "province": prov, "city": city, "address": addr or None,
                "contact_name": contact or None, "phone_raw": phone or contact or None, "_phone_norm": pnorm or None,
                "customer_source_type": _cell(row, hidx, "客户来源类别") or "导入",
                "source_types": _cell(row, hidx, "涉及来源表") or "", "instrument_models": _cell(row, hidx, "仪器型号/设备"),
                "product_families": _cell(row, hidx, "产品族/品名"), "engineer": _cell(row, hidx, "工程师/服务工程师"),
                "grade": _grade(_cell(row, hidx, "客户分级")),
            }

        def cm_from(row, hidx):
            return {
                "communication_date": _cell(row, hidx, "沟通日期"),
                "round_number": _cell(row, hidx, "沟通轮次"),
                "content": _cell(row, hidx, "沟通内容"),
                "contact_result": _cell(row, hidx, "通话结果"),
                "grade_after": _cell(row, hidx, "客户分级(沟通后)"),
                "next_follow_up_date": _cell(row, hidx, "下次跟进"),
                "original_note_full": _cell(row, hidx, "原始备注全文"),
                "original_note_column": _cell(row, hidx, "原始备注字段"),
                "source_file": _cell(row, hidx, "来源文件"),
            }

        if mode == "wide":
            sh = _sheet(wb, ["宽表", "沟通"]) or wb.worksheets[0]
            head_row, hidx = _find_header(sh)
            _ni = _col_index(name_col)
            if _ni is not None:
                hidx["客户名称"] = _ni
            detail = _detail_new(sh, head_row, hidx)
            total = 0
            for row_no, row in enumerate(sh.iter_rows(min_row=head_row + 1, values_only=True), start=head_row + 1):
                if not row or not any(row):
                    continue
                total += 1
                detail["rows"] += 1
                explicit = _cell(row, hidx, "客户ID")
                name = _cell(row, hidx, "客户名称")
                if name:
                    detail["name_filled"] += 1
                if not name and not explicit:
                    result["skipped"] += 1
                    detail["skipped_missing_name"] += 1
                    if len(detail["samples"]) < 10:
                        detail["samples"].append({"row": row_no, "missing": ["客户名称"],
                                                  "values": _brief_row(row, hidx)})
                    continue
                cm = cm_from(row, hidx)
                if not (cm.get("content") or "").strip():
                    detail["skipped_missing_content"] += 1
                try:
                    cd = cd_from(row, hidx)
                    if not cd["customer_name"]:
                        cd["customer_name"] = "(未命名客户 %s)" % explicit
                    cid, _ = get_or_create(cd, allow_dedup=not bool(explicit))
                    add_comm(cid, cd, cm)
                except Exception as ex:
                    result["skipped"] += 1; result["errors"].append(str(ex)[:120])
            detail["hint"] = _detail_hint(detail)
            result["detail"] = detail
            conn.execute("UPDATE import_batches SET total_rows=? WHERE batch_id=?", (total, batch_id))
        else:
            csh = _sheet(wb, ["客户主表", "客户", "名单"], exclude=["沟通"])
            msh = _sheet(wb, ["沟通", "记录"], exclude=[])
            if csh is None:
                # 单表回退为宽表
                return import_file(user, filename, content, "wide")
            chrow, chidx = _find_header(csh)
            _ni = _col_index(name_col)
            if _ni is not None:
                chidx["客户名称"] = _ni
            detail = _detail_new(csh, chrow, chidx)
            if msh is not None:
                mrow, mhidx = _find_header(msh, required=("客户ID",))
                detail["comm_sheet"] = msh.title
            else:
                mhidx = {}
            old_to_new = {}
            total = 0
            for row_no, row in enumerate(csh.iter_rows(min_row=chrow + 1, values_only=True), start=chrow + 1):
                if not row or not any(row):
                    continue
                total += 1
                detail["rows"] += 1
                old = _cell(row, chidx, "客户ID")
                name = _cell(row, chidx, "客户名称")
                if name:
                    detail["name_filled"] += 1
                if not name and not old:
                    result["skipped"] += 1
                    detail["skipped_missing_name"] += 1
                    if len(detail["samples"]) < 10:
                        detail["samples"].append({"row": row_no, "missing": ["客户名称"],
                                                  "values": _brief_row(row, chidx)})
                    continue
                try:
                    cd = cd_from(row, chidx)
                    if not cd["customer_name"]:
                        cd["customer_name"] = "(未命名客户 %s)" % old
                    cid, _ = get_or_create(cd, allow_dedup=not bool(old))
                    if old:
                        old_to_new[old] = cid
                except Exception as ex:
                    result["skipped"] += 1; result["errors"].append(str(ex)[:120])
            detail["hint"] = _detail_hint(detail)
            result["detail"] = detail
            if msh is not None:
                for row in msh.iter_rows(min_row=mrow + 1, values_only=True):
                    if not row or not any(row):
                        continue
                    old = _cell(row, mhidx, "客户ID")
                    cid = old_to_new.get(old) or (old if old and conn.execute(
                        "SELECT 1 FROM customers WHERE customer_id=? AND owner_user_id=?",
                        (old, user["user_id"])).fetchone() else None)
                    if not cid:
                        result["skipped"] += 1; continue
                    try:
                        add_comm(cid, {}, cm_from(row, mhidx))
                    except Exception as ex:
                        result["skipped"] += 1; result["errors"].append(str(ex)[:120])
            conn.execute("UPDATE import_batches SET total_rows=? WHERE batch_id=?", (total, batch_id))

        _d = result.get("detail") or {}
        _note = f"沟通记录 {result['communications']} 条"
        if _d.get("skipped_missing_name"):
            _note += f"; 跳过 {_d['skipped_missing_name']} 行（缺客户名称" + (f"，{_d['name_column']} 列为空" if _d.get("name_column") else "") + "）"
        if result["errors"]:
            _note += "; 错误:" + "|".join(result["errors"][:5])
        conn.execute(
            "UPDATE import_batches SET inserted=?,updated=?,skipped=?,note=? WHERE batch_id=?",
            (result["inserted"], result["updated"], result["skipped"], _note, batch_id),
        )
        # 重算相关客户统计
        for cid in conn.execute("SELECT DISTINCT customer_id FROM communications").fetchall():
            recalc_stats(conn, cid["customer_id"])
        conn.execute("UPDATE customers SET communication_count=(SELECT COUNT(*) FROM communications m WHERE m.customer_id=customers.customer_id), last_communication_date=(SELECT MAX(communication_date) FROM communications m WHERE m.customer_id=customers.customer_id)")
        result["batch_id"] = batch_id
    return result


# ---------------- 导出 ----------------
def export_xlsx(user, scope="all", filters=None, include=None) -> bytes:
    from app.database import db
    from app.services.customer_service import query_customers
    include = include or ["customers", "communications", "wide"]
    filters = dict(filters or {})
    with db() as conn:
        if scope == "filtered":
            cust_rows, _ = query_customers(conn, user, {**filters, "page": 1, "size": 100000})
        else:
            cust_rows, _ = query_customers(conn, user, {"page": 1, "size": 100000})
        ids = [r["customer_id"] for r in cust_rows]
        comm_rows = []
        if ids:
            qmarks = ",".join(["?"] * len(ids))
            comm_rows = [dict(r) for r in conn.execute(
                f"SELECT * FROM communications WHERE customer_id IN ({qmarks}) ORDER BY customer_id, round_number", ids).fetchall()]
        wide_rows = [dict(r) for r in conn.execute(
            "SELECT * FROM v_customer_communication WHERE customer_id IN (%s) ORDER BY customer_id, round_number" % ",".join(["?"]*len(ids)), ids).fetchall()] if ids else []

    wb = Workbook()
    wb.remove(wb.active)
    cust_by_id = {r["customer_id"]: r for r in cust_rows}

    if "customers" in include:
        ws = wb.create_sheet("客户主表")
        cols = [("客户ID","customer_id"),("客户名称","customer_name"),("省份","province"),("城市","city"),
                ("地址","address"),("联系人","contact_name"),("联系电话","phone_raw"),("客户分级","grade"),
                ("客户来源类别","customer_source_type"),("仪器型号/设备","instrument_models"),
                ("产品族/品名","product_families"),("沟通次数","communication_count"),
                ("最近沟通","last_communication_date"),("负责人","owner_name")]
        _write_header(ws, [c[0] for c in cols])
        for r in cust_rows:
            ws.append([r.get(k) for _, k in cols])
        _autosize(ws)
    if "communications" in include:
        ws = wb.create_sheet("客户沟通记录")
        cols = [("沟通记录ID","communication_id"),("客户ID","customer_id"),("客户名称",None),("沟通日期","communication_date"),
                ("沟通轮次","round_number"),("沟通内容","content"),("通话结果","contact_result"),
                ("客户分级(沟通后)","grade_after"),("下次跟进","next_follow_up_date"),("原始备注全文","original_note_full")]
        _write_header(ws, [c[0] for c in cols])
        for r in comm_rows:
            vals = []
            for _, k in cols:
                if k is None:
                    vals.append(cust_by_id.get(r["customer_id"], {}).get("customer_name"))
                else:
                    vals.append(r.get(k))
            ws.append(vals)
        _autosize(ws)
    if "wide" in include:
        ws = wb.create_sheet("合并宽表")
        cols = ["customer_id","customer_name","province","city","address","contact_name","phone_raw",
                "customer_grade","instrument_models","communication_id","communication_date","round_number",
                "content","contact_result","grade_after"]
        _write_header(ws, cols)
        for r in wide_rows:
            ws.append([r.get(k) for k in cols])
        _autosize(ws)
    if not wb.worksheets:
        wb.create_sheet("空")
    buf = io.BytesIO(); wb.save(buf); return buf.getvalue()


def export_csv(user, scope="all", filters=None) -> bytes:
    from app.database import db
    from app.services.customer_service import query_customers
    with db() as conn:
        cust_rows, _ = query_customers(conn, user, {**(filters or {}), "page": 1, "size": 100000})
        ids = [r["customer_id"] for r in cust_rows]
        if ids:
            q = ",".join(["?"] * len(ids))
            wide = [dict(r) for r in conn.execute(
                f"SELECT * FROM v_customer_communication WHERE customer_id IN ({q}) ORDER BY customer_id, round_number", ids).fetchall()]
        else:
            wide = []
    cols = ["customer_id","customer_name","province","city","address","contact_name","phone_raw",
            "customer_grade","instrument_models","communication_date","round_number","content","contact_result","grade_after"]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for r in wide:
        w.writerow([r.get(c) for c in cols])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")
