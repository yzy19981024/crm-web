"""销售明细：字段定义、计算规则、校验、模板与导入解析。

计算口径（用户 2026-12-29 需求）：
    采购价     = 市场价 × 采购折扣
    销售单价   = 市场价 × 销售折扣
    销售金额   = 销售单价 × 数量
    利润       = 销售金额 - 采购价 × 数量
    应发提成   = 利润 × 0.1
    剩余应发提成 = 应发提成 - 已发提成
    总提成     = 利润 × 0.2
收款金额与销售金额不一致时前端标红提示（不改数据）。
"""
import io
from datetime import date, datetime

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

STATUSES = ("正常", "退货")

# 必填项（客户名称按 customer_id 校验）
REQUIRED = ("customer_id", "product_no", "product_name", "market_price",
            "purchase_discount", "sale_discount", "contract_date")
REQUIRED_LABEL = {
    "customer_id": "客户名称", "product_no": "产品货号", "product_name": "产品名",
    "market_price": "市场价", "purchase_discount": "采购折扣",
    "sale_discount": "销售折扣", "contract_date": "客户合同日期",
}

TEXT_FIELDS = ("province", "customer_name", "status", "instrument_model", "product_no",
               "product_name", "lead_time", "tracking_number", "rebate_form", "engineer",
               "commission_month", "remark")
NUM_FIELDS = ("market_price", "quantity", "purchase_discount", "sale_discount",
              "receive_amount", "commission_paid", "high_invoice_amount",
              "rebate_payable", "extra_freight", "total_commission")
DATE_FIELDS = ("contract_date", "ship_date", "invoice_apply_date", "invoice_date",
               "receive_date", "rebate_apply_date")
COMPUTED_FIELDS = ("purchase_price", "sale_price", "sale_amount", "profit",
                   "commission_payable", "commission_remaining")
EDITABLE_FIELDS = TEXT_FIELDS + NUM_FIELDS + DATE_FIELDS + ("customer_id",)

DATE_LABEL = {
    "contract_date": "客户合同日期", "ship_date": "发货时间",
    "invoice_apply_date": "申请开票日期", "invoice_date": "开票日期",
    "receive_date": "收款日期", "rebate_apply_date": "返佣申请日期",
}
NUM_LABEL = {
    "market_price": "市场价", "quantity": "数量", "purchase_discount": "采购折扣",
    "sale_discount": "销售折扣", "receive_amount": "收款金额", "commission_paid": "已发提成",
    "high_invoice_amount": "高开票金额", "rebate_payable": "应返佣",
    "extra_freight": "另支付运费", "total_commission": "总提成",
}

# (key, 中文列名, 列宽, 类型) —— 表格/导出/模板共用；类型：idx/check/text/num/date/computed/select/action
COLUMNS = [
    {"key": "province", "label": "省份", "width": 74, "kind": "text"},
    {"key": "customer_name", "label": "客户名称", "width": 190, "kind": "text"},
    {"key": "status", "label": "状态", "width": 66, "kind": "select"},
    {"key": "instrument_model", "label": "仪器型号", "width": 120, "kind": "text"},
    {"key": "contract_date", "label": "客户合同日期", "width": 108, "kind": "date"},
    {"key": "product_no", "label": "产品货号", "width": 128, "kind": "text"},
    {"key": "product_name", "label": "产品名", "width": 170, "kind": "text"},
    {"key": "market_price", "label": "市场价", "width": 82, "kind": "num"},
    {"key": "quantity", "label": "数量", "width": 62, "kind": "num"},
    {"key": "purchase_discount", "label": "采购折扣", "width": 82, "kind": "num"},
    {"key": "purchase_price", "label": "采购价", "width": 82, "kind": "computed"},
    {"key": "sale_discount", "label": "销售折扣", "width": 82, "kind": "num"},
    {"key": "sale_price", "label": "销售单价", "width": 86, "kind": "computed"},
    {"key": "sale_amount", "label": "销售金额", "width": 96, "kind": "computed"},
    {"key": "lead_time", "label": "货期", "width": 66, "kind": "text"},
    {"key": "ship_date", "label": "发货时间", "width": 100, "kind": "date"},
    {"key": "tracking_number", "label": "物流单号", "width": 130, "kind": "text"},
    {"key": "invoice_apply_date", "label": "申请开票日期", "width": 112, "kind": "date"},
    {"key": "invoice_date", "label": "开票日期", "width": 100, "kind": "date"},
    {"key": "receive_date", "label": "收款日期", "width": 100, "kind": "date"},
    {"key": "receive_amount", "label": "收款金额", "width": 92, "kind": "num"},
    {"key": "profit", "label": "利润", "width": 90, "kind": "computed"},
    {"key": "commission_payable", "label": "应发提成", "width": 90, "kind": "computed"},
    {"key": "total_commission", "label": "总提成", "width": 86, "kind": "num"},
    {"key": "commission_month", "label": "提成发放月份", "width": 106, "kind": "text"},
    {"key": "commission_paid", "label": "已发提成", "width": 86, "kind": "num"},
    {"key": "commission_remaining", "label": "剩余应发提成", "width": 108, "kind": "computed"},
    {"key": "high_invoice_amount", "label": "高开票金额", "width": 98, "kind": "num"},
    {"key": "rebate_payable", "label": "应返佣", "width": 84, "kind": "num"},
    {"key": "rebate_apply_date", "label": "返佣申请日期", "width": 112, "kind": "date"},
    {"key": "rebate_form", "label": "返佣形式", "width": 90, "kind": "text"},
    {"key": "extra_freight", "label": "另支付运费", "width": 92, "kind": "num"},
    {"key": "engineer", "label": "关联工程师", "width": 98, "kind": "text"},
    {"key": "remark", "label": "备注", "width": 160, "kind": "text"},
]
COL_KEYS = [c["key"] for c in COLUMNS]
LABEL2KEY = {c["label"]: c["key"] for c in COLUMNS}


# ---------------- 订单 / 物流标签 ----------------
ITEM_SHIPPED = "已发货"
ITEM_UNSHIPPED = "未发货"
ORDER_TAG_UNINVOICED = "未开票"
ORDER_TAG_UNPAID = "未收款"
ORDER_TAG_UNSHIPPED = "未发货"
ORDER_TAG_PARTIAL = "有未发货"


def item_tags(item):
    """商品标签：按物流单号有无判断是否已发货。"""
    return [ITEM_SHIPPED] if not _blank(item.get("tracking_number")) else [ITEM_UNSHIPPED]


def order_tags(items):
    """订单标签（由订单内全部商品汇总）。

    - 未开票：存在未填开票日期的商品
    - 未收款：存在未填收款日期且收款金额<=0 的商品
    - 发货：全部商品未发货 → 未发货；部分已发 → 有未发货；全部已发 → 不显示标签
    """
    items = list(items or [])
    tags = []
    if any(_blank(i.get("invoice_date")) for i in items):
        tags.append(ORDER_TAG_UNINVOICED)
    if any(_blank(i.get("receive_date")) and (_f(i.get("receive_amount")) or 0) <= 0 for i in items):
        tags.append(ORDER_TAG_UNPAID)
    shipped = [not _blank(i.get("tracking_number")) for i in items]
    if shipped:
        if not any(shipped):
            tags.append(ORDER_TAG_UNSHIPPED)
        elif not all(shipped):
            tags.append(ORDER_TAG_PARTIAL)
    return tags


def merge_tags(*groups):
    """标签并集去重，保持稳定顺序（未开票/未收款/未发货/有未发货）。"""
    out = []
    for g in groups:
        for t in g or []:
            if t not in out:
                out.append(t)
    return out


def next_order_no(conn, owner_user_id):
    """生成订单号：SO+YYYYMMDD+-+3 位当天流水（按账号、按天）。"""
    prefix = f"SO{date.today():%Y%m%d}-"
    mx = 0
    for r in conn.execute(
            "SELECT order_no FROM sales_orders WHERE owner_user_id=? AND order_no LIKE ?",
            (owner_user_id, prefix + "%")).fetchall():
        try:
            mx = max(mx, int(str(r[0]).rsplit("-", 1)[1]))
        except (ValueError, IndexError):
            pass
    return f"{prefix}{mx + 1:03d}"


def _f(v):
    """转 float；空/非法返回 None。"""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "").replace("，", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _blank(v):
    if v is None:
        return True
    if isinstance(v, str):
        return not v.strip()
    return False


def _r2(v):
    return None if v is None else round(v + 1e-9, 2)


def compute(row, provided=()):
    """就地补全派生字段，并标记必填缺失 / 收款金额不一致。

    provided: 本次请求显式给出的字段名集合。其中的派生字段（采购价/销售单价/销售金额/
    利润/应发提成/剩余应发/总提成）按给定值保留、不覆盖——用于支持「右侧自动计算可编辑，
    改完反向推算源字段」；未给出的派生字段按公式重算。读取（序列化）时传入全部派生字段，
    即按库里存的值展示。
    """
    keep = set(provided or ())

    def kept(key):
        return key in keep and not _blank(row.get(key)) and _f(row.get(key)) is not None

    mp = _f(row.get("market_price"))
    qty = _f(row.get("quantity"))
    pd = _f(row.get("purchase_discount"))
    sd = _f(row.get("sale_discount"))
    paid = _f(row.get("commission_paid"))

    pp = _r2(_f(row.get("purchase_price"))) if kept("purchase_price") else (
        _r2(mp * pd) if mp is not None and pd is not None else None)
    sp = _r2(_f(row.get("sale_price"))) if kept("sale_price") else (
        _r2(mp * sd) if mp is not None and sd is not None else None)
    sa = _r2(_f(row.get("sale_amount"))) if kept("sale_amount") else (
        _r2(sp * qty) if sp is not None and qty is not None else None)
    profit = _r2(_f(row.get("profit"))) if kept("profit") else (
        _r2(sa - pp * qty) if sa is not None and pp is not None and qty is not None else None)
    payable = _r2(_f(row.get("commission_payable"))) if kept("commission_payable") else (
        _r2(profit * 0.1) if profit is not None else None)
    remaining = _r2(_f(row.get("commission_remaining"))) if kept("commission_remaining") else (
        _r2(payable - (paid or 0)) if payable is not None else None)
    # 总提成：本次显式给出则用手工值，否则默认 = 利润×0.2
    total = _r2(_f(row.get("total_commission"))) if kept("total_commission") else (
        _r2(profit * 0.2) if profit is not None else None)

    row["purchase_price"] = pp
    row["sale_price"] = sp
    row["sale_amount"] = sa
    row["profit"] = profit
    row["commission_payable"] = payable
    row["commission_remaining"] = remaining
    row["total_commission"] = total

    row["missing_required"] = [REQUIRED_LABEL[k] for k in REQUIRED if _blank(row.get(k))]
    recv = _f(row.get("receive_amount"))
    row["receive_mismatch"] = bool(sa is not None and recv is not None and abs(recv - sa) > 0.009)
    return row


def validate(data):
    """校验必填与枚举，返回错误列表（中文）。"""
    errs = []
    for k in REQUIRED:
        if _blank(data.get(k)):
            errs.append(f"{REQUIRED_LABEL[k]}必填")
    st = (data.get("status") or "正常").strip()
    if st not in STATUSES:
        errs.append("状态只能是「正常」或「退货」")
    for k in DATE_FIELDS:
        v = data.get(k)
        if not _blank(v) and not _valid_date(v):
            errs.append(f"{DATE_LABEL[k]}格式应为 YYYY-MM-DD")
    for k in ("market_price", "quantity", "purchase_discount", "sale_discount",
              "receive_amount", "commission_paid", "high_invoice_amount",
              "rebate_payable", "extra_freight", "total_commission") + COMPUTED_FIELDS:
        v = data.get(k)
        if not _blank(v) and _f(v) is None:
            errs.append(f"{NUM_LABEL.get(k, k)}应为数字")
    return errs


def _valid_date(v):
    s = str(v).strip()[:10]
    try:
        datetime.strptime(s, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def norm_date(v):
    """各种日期写法 → YYYY-MM-DD；无法识别返回原字符串。"""
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, date):
        return v.isoformat()
    s = str(v).strip()
    if not s:
        return ""
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return s


def clean(data):
    """把提交字段归一化（去空格、数字转 float、日期规范、状态默认）。"""
    out = {}
    for k in EDITABLE_FIELDS:
        if k not in data:
            continue
        v = data.get(k)
        if k in NUM_FIELDS:
            out[k] = _f(v)
        elif k in DATE_FIELDS:
            out[k] = norm_date(v)
        else:
            out[k] = "" if v is None else str(v).strip()
    if "status" in out and not out["status"]:
        out["status"] = "正常"
    return out


# ---------------- 导出 / 模板 ----------------
_HEADER_FILL = PatternFill("solid", fgColor="2463EB")
_HEADER_FONT = Font(color="FFFFFF", bold=True, size=10)
_COMPUTED_FILL = PatternFill("solid", fgColor="F1F4F9")
_TEXT_FONT = Font(size=10)


def _write_header(ws, labels):
    ws.append(labels)
    for i, cell in enumerate(ws[ws.max_row], start=1):
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = max(9, min(26, len(str(labels[i - 1])) * 2.1 + 4))


def _autosize(ws, min_w=8, max_w=30):
    for i, col in enumerate(ws.columns, start=1):
        width = min_w
        for cell in col:
            v = cell.value
            if v is None:
                continue
            ln = sum(2 if ord(ch) > 127 else 1 for ch in str(v))
            width = max(width, min(max_w, ln + 2))
        ws.column_dimensions[get_column_letter(i)].width = width


def export_rows(rows, seq_start=1):
    """生成销售明细 xlsx（序号 + 订单号 + 列；计算列按库里存的值输出）。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "销售明细"
    labels = ["序号", "订单号"] + [c["label"] for c in COLUMNS]
    _write_header(ws, labels)
    for i, r in enumerate(rows):
        vals = [seq_start + i, r.get("order_no") or ""]
        for c in COLUMNS:
            v = r.get(c["key"])
            if c["kind"] == "num" or c["kind"] == "computed":
                v = "" if v is None else v
            vals.append("" if v is None else v)
        ws.append(vals)
        for ci, c in enumerate(COLUMNS, start=3):
            cell = ws.cell(row=ws.max_row, column=ci)
            cell.font = _TEXT_FONT
            if c["kind"] == "computed":
                cell.fill = _COMPUTED_FILL
            if c["kind"] in ("num", "computed"):
                cell.number_format = "0.00"
    ws.freeze_panes = "A2"
    _autosize(ws)
    ws.column_dimensions["B"].width = 20
    ws.column_dimensions["C"].width = 12
    ws.column_dimensions["D"].width = 26
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def template_bytes():
    """导入模板：表头 + 填写说明 + 一行示例（导入时忽略示例行）。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "销售明细"
    labels = ["序号", "订单号"] + [c["label"] for c in COLUMNS]
    _write_header(ws, labels)
    example = {
        "order_no": "SO20261201-001",
        "province": "河北省", "customer_name": "示例客户（导入前请替换）", "status": "正常",
        "instrument_model": "ICE3500", "contract_date": "2026-12-01",
        "product_no": "842312051511", "product_name": "进样泵管", "market_price": 460,
        "quantity": 2, "purchase_discount": 0.52, "sale_discount": 0.62,
        "lead_time": "现货", "ship_date": "2026-12-02", "tracking_number": "SF1234567890",
        "invoice_apply_date": "2026-12-03",
        "invoice_date": "2026-12-05", "receive_date": "2026-12-10", "receive_amount": 570.4,
        "commission_month": "2026-12", "commission_paid": 0, "high_invoice_amount": 0,
        "rebate_payable": 0, "rebate_apply_date": "", "rebate_form": "", "extra_freight": 0,
        "engineer": "张三", "remark": "示例备注",
    }
    compute(example)
    vals = ["", example.get("order_no") or ""]
    for c in COLUMNS:
        v = example.get(c["key"])
        vals.append("" if v is None else v)
    ws.append(vals)
    for ci, c in enumerate(COLUMNS, start=3):
        cell = ws.cell(row=2, column=ci)
        cell.font = Font(size=10, italic=True, color="8994A8")
        if c["kind"] == "computed":
            cell.fill = _COMPUTED_FILL
    ws.freeze_panes = "A2"
    _autosize(ws)
    ws.column_dimensions["D"].width = 26

    gd = wb.create_sheet("填写说明")
    gd.append(["列名", "说明"])
    for cell in gd[1]:
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
    notes = [
        ("序号", "仅用于显示/导出，导入时忽略"),
        ("订单号", "同一客户下相同订单号的商品会归入同一订单；留空时按「客户 + 客户合同日期」自动归组"),
        ("客户名称", "必填。必须与「客户管理」中已有客户名称一致，导入时按名称自动关联"),
        ("状态", "正常 / 退货，留空按「正常」"),
        ("客户合同日期", "必填，格式 YYYY-MM-DD 或 YYYY/MM/DD"),
        ("产品货号", "必填"),
        ("产品名", "必填"),
        ("市场价", "必填，数字"),
        ("数量", "数字，留空按 1 计算"),
        ("采购折扣 / 销售折扣", "必填，小数格式：0.52 表示 52 折"),
        ("采购价", "自动计算 = 市场价 × 采购折扣，导入时忽略填写值"),
        ("销售单价 / 销售金额 / 利润 / 应发提成 / 剩余应发提成 / 总提成", "自动计算，导入时忽略填写值"),
        ("物流单号", "填写即为「已发货」，留空为「未发货」；订单标签据此汇总（未发货 / 有未发货）"),
        ("提成发放月份", "如 2026-12"),
        ("已发提成", "数字，用于计算剩余应发提成"),
        ("日期类字段", "发货时间/申请开票日期/开票日期/收款日期/返佣申请日期，格式 YYYY-MM-DD"),
        ("另支付运费 / 高开票金额 / 应返佣", "数字"),
        ("备注", "商品/订单备注，自由填写"),
    ]
    for a, b in notes:
        gd.append([a, b])
    gd.column_dimensions["A"].width = 46
    gd.column_dimensions["B"].width = 86
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------- 导入解析 ----------------
def _normh(v):
    return "".join(str(v or "").split()).replace("（", "(").replace("）", ")").lower()


ALIASES = {
    "序号": "seq", "序列号": "seq",
    "省份": "province", "客户名称": "customer_name", "客户": "customer_name",
    "状态": "status", "正常/退货": "status",
    "仪器型号": "instrument_model", "客户合同日期": "contract_date", "合同日期": "contract_date",
    "产品货号": "product_no", "货号": "product_no",
    "产品名": "product_name", "产品名称": "product_name", "产品": "product_name",
    "市场价": "market_price", "数量": "quantity",
    "采购折扣": "purchase_discount", "销售折扣": "sale_discount",
    "采购价": "purchase_price", "销售单价": "sale_price", "销售金额": "sale_amount",
    "货期": "lead_time", "发货时间": "ship_date", "发货日期": "ship_date",
    "申请开票日期": "invoice_apply_date", "申请开票": "invoice_apply_date",
    "开票日期": "invoice_date", "收款日期": "receive_date", "收款金额": "receive_amount",
    "利润": "profit", "应发提成": "commission_payable",
    "提成发放月份": "commission_month", "提成应发月份": "commission_month", "提成月份": "commission_month",
    "已发提成": "commission_paid", "剩余应发提成": "commission_remaining", "剩余应发": "commission_remaining",
    "总提成": "total_commission", "高开票金额": "high_invoice_amount",
    "应返佣": "rebate_payable", "应返佣金额": "rebate_payable",
    "返佣申请日期": "rebate_apply_date", "返佣形式": "rebate_form",
    "另支付运费": "extra_freight", "关联工程师": "engineer", "工程师": "engineer",
    "物流单号": "tracking_number", "快递单号": "tracking_number", "运单号": "tracking_number",
    "物流编号": "tracking_number",
    "订单号": "order_no", "订单编号": "order_no", "订单": "order_no",
    "备注": "remark", "订单备注": "remark",
}


def _find_header(ws, max_scan=8):
    best = None
    for r in range(1, min(max_scan, ws.max_row or 0) + 1):
        idx = {}
        for c in range(1, (ws.max_column or 0) + 1):
            key = ALIASES.get(_normh(ws.cell(row=r, column=c).value))
            if key and key not in idx:
                idx[key] = c
        score = len([k for k in idx if k not in ("seq", "purchase_price", "sale_price", "sale_amount",
                                                 "profit", "commission_payable", "commission_remaining",
                                                 "total_commission")])
        if best is None or score > best[0]:
            best = (score, r, idx)
    if not best or not best[2]:
        raise ValueError("未找到表头行（需包含「客户名称」等列名）")
    return best[1], best[2]


def _row_dict(ws, row_no, hidx):
    d = {}
    for key, c in hidx.items():
        v = ws.cell(row=row_no, column=c).value
        if isinstance(v, str):
            v = v.strip()
        d[key] = v
    d.pop("seq", None)
    return d


def parse_import(content: bytes, owner_user_id: int, customer_lookup):
    """解析导入文件 → (records, errors)。

    customer_lookup: callable(name) -> (customer_id|None, customer_name|None, extra_note)
    """
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as ex:
        raise ValueError("文件解析失败：" + str(ex)[:100])
    ws = None
    for sheet in wb.worksheets:
        try:
            head_row, hidx = _find_header(sheet)
        except ValueError:
            continue
        if hidx.get("customer_name") and hidx.get("product_no"):
            ws, head, hidx = sheet, head_row, hidx
            break
    if ws is None:
        raise ValueError("未识别到销售明细表头：至少需要「客户名称」「产品货号」列")

    records, errors = [], []
    for r in range(head + 1, (ws.max_row or 0) + 1):
        d = _row_dict(ws, r, hidx)
        if all(_blank(v) for v in d.values()):
            continue
        # 跳过模板示例行
        nm = str(d.get("customer_name") or "")
        if "示例客户" in nm:
            continue
        cid, cname, note = customer_lookup(d.get("customer_name"))
        row = dict(d)
        row["customer_id"] = cid
        if cname:
            row["customer_name"] = cname
        if _blank(d.get("quantity")):
            row["quantity"] = 1
        cleaned = clean(row)
        row.update(cleaned)
        fill = [k for k in COMPUTED_FIELDS + ("total_commission",)
                if not _blank(row.get(k)) and _f(row.get(k)) is not None]
        compute(row, provided=fill)
        miss = row["missing_required"]
        if _blank(row.get("customer_id")):
            miss = list(miss) + [f"客户名称「{d.get('customer_name') or ''}」未找到对应客户"]
        if miss:
            errors.append({"row": r, "message": "；".join(dict.fromkeys(miss))})
            continue
        if note:
            errors.append({"row": r, "message": note, "warning": True})
        records.append(row)
    wb.close()
    return records, errors
