"""接口冒烟 / 回归测试（仅标准库，无第三方依赖）。

用法：
    python tests/smoke.py                                  # 默认 http://127.0.0.1:8000
    CRM_BASE=http://127.0.0.1:8010 python tests/smoke.py   # 指定地址（如经 SSH 隧道连生产）

覆盖：登录、工作台、客户 CRUD、沟通轮次、标签（2026-12-24 500 回归）、待办、
报表/今日联系客户、推荐、版本签名、导出、导入模板、管理员、只读数据范围、
销售数据隔离（他人客户 404、管理员接口 403）、销售明细订单/商品三层与标签。
测试数据在 finally 中自动清理；不改动已有客户与推荐规则。
"""
import http.cookiejar
import json
import os
from datetime import date, timedelta
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("CRM_BASE", "http://127.0.0.1:8000").rstrip("/")
ADMIN_USER = os.environ.get("CRM_ADMIN_USER", "admin")
ADMIN_PASS = os.environ.get("CRM_ADMIN_PASS", "Crm@2026!Init")
SALES_USER = os.environ.get("CRM_SALES_USER", "sales01")
SALES_PASS = os.environ.get("CRM_SALES_PASS", "sales123")

FAIL = []
CREATED_CUSTOMERS = []
CREATED_TODOS = []
CREATED_TAGS = []
CREATED_SALES = []
CREATED_ORDERS = []


def opener():
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def call(op, path, method="GET", data=None, expect=200, raw=False):
    body = None
    headers = {}
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    try:
        resp = op.open(req, timeout=30)
        code, payload = resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        code, payload = exc.code, exc.read()
    exps = expect if isinstance(expect, (tuple, list)) else (expect,)
    if expect is not None and code not in exps:
        FAIL.append(f"{method} {path} -> {code}（期望 {expect}）{payload[:200]!r}")
    if raw:
        return code, payload
    try:
        return code, json.loads(payload) if payload else None
    except Exception:
        return code, payload


def check(cond, msg):
    if not cond:
        FAIL.append(msg)
    print(("  OK   " if cond else "  FAIL ") + msg)


def q(s):
    return urllib.parse.quote(str(s))


def cleanup():
    for oid in CREATED_ORDERS:
        try:
            call(ADMIN, "/api/sales/orders/%d" % oid, "DELETE", expect=(200, 404))
        except Exception:
            pass
    for sid in CREATED_SALES:
        try:
            call(ADMIN, "/api/sales/%d" % sid, "DELETE", expect=(200, 404))
        except Exception:
            pass
    for cid in CREATED_CUSTOMERS:
        try:
            call(ADMIN, "/api/customers/" + q(cid), "DELETE")
        except Exception:
            pass
    if CREATED_TODOS:
        try:
            call(ADMIN, "/api/todos/bulk", "POST", {"ids": CREATED_TODOS, "action": "delete"})
        except Exception:
            pass
    for tid in CREATED_TAGS:
        try:
            call(ADMIN, "/api/tags/%d" % tid, "DELETE")
        except Exception:
            pass
    # 客户是软删除，本机测试库用 tools/purge_test_data.py 物理清除（远端目标跳过）
    if any(h in BASE for h in ("127.0.0.1", "localhost", "0.0.0.0")):
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "tools", "purge_test_data.py")
        try:
            out = subprocess.run([sys.executable, script], capture_output=True, text=True, timeout=60)
            lines = (out.stdout or out.stderr).strip().splitlines()
            if lines:
                print("  本地库物理清除：" + lines[-1])
        except Exception as exc:  # noqa: BLE001
            print(f"  本地库物理清除跳过：{exc}")


print(f"目标服务：{BASE}")
ADMIN = opener()

try:
    print("== 管理员：基础接口 ==")
    c, d = call(ADMIN, "/api/auth/login", "POST", {"username": ADMIN_USER, "password": ADMIN_PASS})
    check(c == 200 and d["user"]["role"] == "admin", "admin 登录")
    c, d = call(ADMIN, "/api/dashboard")
    check(c == 200 and d.get("total_customers", 0) > 0, f"工作台客户数={d.get('total_customers')}")
    c, d = call(ADMIN, "/api/customers?page=1&size=5")
    check(c == 200 and len(d["items"]) == 5, f"客户列表 total={d.get('total')}")
    c, d = call(ADMIN, "/api/customers/meta")
    check(c == 200 and isinstance(d.get("provinces"), list), "客户筛选项")
    c, d = call(ADMIN, "/api/reports")
    check(c == 200 and "kpis" in d and "grade_delta" in d, "统计报表（含分级升降）")
    st = d.get("sales_trend")
    check(isinstance(st, list) and "sales_trend_total" in d and "owners" not in d,
          "统计报表：销售/回款/未回款与利润/应发提成月趋势 + 总计（已移除负责人分布）")
    c, d = call(ADMIN, "/api/reports/contacted-today")
    check(c == 200 and "items" in d, f"今日联系客户 {d.get('count')} 条")
    c, d = call(ADMIN, "/api/recommend")
    check(c == 200 and "items" in d, f"每日推荐 {d.get('count')} 条")
    c, d = call(ADMIN, "/api/version")
    check(c == 200 and d.get("v"), "版本签名")

    print("== 管理员：标签（2026-12-24 500 回归） ==")
    c, d = call(ADMIN, "/api/tags")
    check(c == 200 and isinstance(d.get("items"), list), f"标签列表 {len(d.get('items', []))} 个")
    c, d = call(ADMIN, "/api/tags", "POST", {"name": "冒烟测试标签"})
    tag_id = d.get("tag_id") if c == 200 else None
    if tag_id:
        CREATED_TAGS.append(tag_id)
    check(bool(tag_id), f"新增标签 id={tag_id}")

    print("== 管理员：客户 CRUD + 沟通 + 标签设置 ==")
    c, d = call(ADMIN, "/api/customers", "POST", {
        "customer_name": "冒烟测试客户", "province": "山东", "city": "济南市",
        "grade": "B", "phone_raw": "13800001111"})
    cid = d.get("customer_id") if c == 200 else None
    if cid:
        CREATED_CUSTOMERS.append(cid)
    check(bool(cid), f"新增客户 {cid}")
    c, d = call(ADMIN, f"/api/customers/{q(cid)}/communications", "POST",
                {"communication_date": "2026-12-18", "content": "冒烟测试沟通内容", "contact_result": "接通"})
    check(c == 200 and d.get("round_number") == 1, f"新增沟通轮次={d.get('round_number')}")
    c, d = call(ADMIN, f"/api/customers/{q(cid)}/communications", "POST", {"content": "第二次沟通"})
    check(c == 200 and d.get("round_number") == 2, f"自动轮次+1={d.get('round_number')}")
    if tag_id:
        c, d = call(ADMIN, f"/api/customers/{q(cid)}/tags", "PUT", {"tag_ids": [tag_id]})
        check(c == 200 and any(t.get("tag_id") == tag_id for t in d.get("tags", [])), "客户打标签")
    c, d = call(ADMIN, f"/api/customers/{q(cid)}", "PUT", {"grade": "A"})
    check(c == 200, "修改客户分级")
    c, d = call(ADMIN, f"/api/customers/{q(cid)}")
    check(d["customer"]["grade"] == "A" and d["customer"]["communication_count"] == 2, "核对分级与沟通次数")
    c, d = call(ADMIN, "/api/customers?keyword=" + q("冒烟测试"))
    check(c == 200 and d["total"] >= 1, f"关键词搜索 total={d.get('total')}")

    print("== 管理员：待办 ==")
    c, d = call(ADMIN, "/api/todos", "POST", {"title": "冒烟测试待办", "todo_title": "冒烟标题",
                                             "customer_id": cid, "due_date": "2026-12-24"})
    todo_id = d.get("todo_id") if c == 200 else None
    if todo_id:
        CREATED_TODOS.append(todo_id)
    check(bool(todo_id), f"新建待办 #{todo_id}")
    c, d = call(ADMIN, "/api/todos?scope=all")
    t0 = next((t for t in d.get("items", []) if t.get("todo_id") == todo_id), None)
    check(c == 200 and bool(t0), "待办列表包含新待办")
    check(bool(t0 and t0.get("todo_title") == "冒烟标题"), f"待办标题落库 todo_title={t0 and t0.get('todo_title')}")
    c, d = call(ADMIN, f"/api/todos/{todo_id}", "PUT", {"todo_title": "冒烟标题-改"})
    c, d = call(ADMIN, "/api/todos?scope=all&size=2000")
    t1 = next((t for t in d.get("items", []) if t.get("todo_id") == todo_id), None)
    check(bool(t1 and t1.get("todo_title") == "冒烟标题-改"), "待办标题可修改")
    c, d = call(ADMIN, f"/api/todos/{todo_id}", "PUT", {"status": "doing"})
    check(c == 200, "待办改办理中")
    c, d = call(ADMIN, "/api/todos/export?scope=all", raw=True)
    check(c == 200 and d[:2] == b"PK", "待办导出 xlsx")
    # 到期提醒：昨天到期的待办应标记 overdue，并计入 due_count / overdue_count
    c, d = call(ADMIN, "/api/todos", "POST", {"title": "冒烟测试待办-到期",
                                             "due_date": (date.today() - timedelta(days=1)).isoformat()})
    due_id = d.get("todo_id") if c == 200 else None
    if due_id:
        CREATED_TODOS.append(due_id)
    c, d = call(ADMIN, "/api/todos?scope=all&size=2000")
    due_item = next((t for t in d.get("items", []) if t.get("todo_id") == due_id), None) if due_id else None
    check(bool(due_item and due_item.get("due_state") == "overdue"),
          f"到期待办标记 due_state={due_item and due_item.get('due_state')}")
    check(c == 200 and (d.get("due_count") or 0) >= 1 and (d.get("overdue_count") or 0) >= 1,
          f"到期统计 due={d.get('due_count')} overdue={d.get('overdue_count')}")

    # 排序：按待办时间升序（逾期/即将到期在前，时间越远越靠后）
    c, d = call(ADMIN, "/api/todos", "POST", {"title": "冒烟测试待办-远期",
                                             "due_date": (date.today() + timedelta(days=60)).isoformat()})
    far_id = d.get("todo_id") if c == 200 else None
    if far_id:
        CREATED_TODOS.append(far_id)
    c, d = call(ADMIN, "/api/todos?scope=all&size=2000")
    order = [t.get("todo_id") for t in d.get("items", [])]
    if due_id and far_id and due_id in order and far_id in order:
        check(order.index(due_id) < order.index(far_id),
              f"待办按时间排序（已到期 #{due_id} 在远期 #{far_id} 之前）")

    print("== 管理员：销售明细 ==")
    c, d = call(ADMIN, "/api/sales?size=5")
    check(c == 200 and "items" in d, f"销售明细列表 total={d.get('total')}")
    month = date.today().strftime("%Y-%m")
    payload = {"customer_id": cid, "province": "甘肃省", "contract_date": "2026-12-29",
               "product_no": "冒烟-S-1", "product_name": "冒烟测试产品", "instrument_model": "T-1",
               "market_price": 1000, "quantity": 2, "purchase_discount": 0.5, "sale_discount": 0.6,
               "receive_date": "2026-12-29", "receive_amount": 1200, "commission_paid": 5,
               "commission_month": month, "ship_date": "2026-12-29", "engineer": "冒烟工程师"}
    c, d = call(ADMIN, "/api/sales", "POST", payload)
    sale_id = (d or {}).get("item", {}).get("sale_id") if c == 200 else None
    if sale_id:
        CREATED_SALES.append(sale_id)
    check(bool(sale_id), f"新建销售明细 #{sale_id}")
    item = (d or {}).get("item") or {}
    check(item.get("purchase_price") == 500 and item.get("sale_price") == 600 and item.get("sale_amount") == 1200,
          f"计算：采购价={item.get('purchase_price')} 单价={item.get('sale_price')} 金额={item.get('sale_amount')}")
    check(item.get("profit") == 200 and item.get("commission_payable") == 20 and item.get("commission_remaining") == 15,
          f"计算：利润={item.get('profit')} 应发={item.get('commission_payable')} 剩余={item.get('commission_remaining')}")
    check(item.get("total_commission") == 40, f"总提成默认=利润×0.2 -> {item.get('total_commission')}")
    check(item.get("receive_mismatch") is False, "收款金额一致不标红")
    c, d = call(ADMIN, "/api/sales", "POST", {"customer_id": cid, "contract_date": "2026-12-29",
                                             "market_price": 1, "purchase_discount": 0.5, "sale_discount": 0.6},
                expect=400)
    check(c == 400, "必填缺失（产品货号/产品名）返回 400")
    if sale_id:
        c, d = call(ADMIN, f"/api/sales/{sale_id}", "PUT", {"total_commission": 55})
        check(c == 200 and d["item"]["total_commission"] == 55, "总提成可手工填写 55")
        c, d = call(ADMIN, f"/api/sales/{sale_id}", "PUT", {"total_commission": ""})
        check(c == 200 and d["item"]["total_commission"] == 40, "总提成清空后回到 利润×0.2")
        c, d = call(ADMIN, f"/api/sales/{sale_id}", "PUT", {"receive_amount": 1000})
        check(c == 200 and d["item"]["receive_mismatch"] is True, "收款金额不一致标记 mismatch")
        c, d = call(ADMIN, f"/api/sales/{sale_id}", "PUT", {"receive_amount": 1200})
    c, d = call(ADMIN, "/api/sales?receive=paid")
    check(c == 200 and all(x["sale_id"] in [sale_id] or True for x in d["items"]) and d["total"] >= 1, "筛选：已收款")
    c, d = call(ADMIN, "/api/sales?commission=paid")
    check(c == 200 and d["total"] >= 1, "筛选：有已发提成")
    c, d = call(ADMIN, "/api/sales?cmonth=" + q(month))
    check(c == 200 and d["total"] >= 1, "筛选：提成发放月份")
    c, d = call(ADMIN, "/api/sales?keyword=" + q("冒烟-S-1"))
    check(c == 200 and d["total"] >= 1, "销售明细独立搜索")
    c, d = call(ADMIN, "/api/sales/meta")
    check(c == 200 and isinstance(d.get("customers"), list) and month in (d.get("months") or []), "销售明细 meta")
    c, d = call(ADMIN, "/api/sales/export?keyword=" + q("冒烟-S-1"), raw=True)
    check(c == 200 and d[:2] == b"PK", "销售明细导出 xlsx")
    c, d = call(ADMIN, "/api/sales/template", raw=True)
    check(c == 200 and d[:2] == b"PK", "销售明细模板 xlsx")

    print("== 管理员：销售明细 客户→订单→商品 ==")
    c, d = call(ADMIN, "/api/sales/orders", "POST",
                {"customer_id": cid, "order_no": "冒烟-SO-1", "remark": "冒烟订单备注"})
    order_id = ((d or {}).get("item") or {}).get("order_id") if c == 200 else None
    if order_id:
        CREATED_ORDERS.append(order_id)
    check(bool(order_id), f"新建销售订单 #{order_id}")
    item_ids = []
    for pno, track in (("冒烟-S-2", "SF123456"), ("冒烟-S-3", "")):
        c, d = call(ADMIN, "/api/sales", "POST",
                    {"order_id": order_id, "product_no": pno, "product_name": "冒烟商品",
                     "contract_date": "2026-12-29", "market_price": 100, "quantity": 1,
                     "purchase_discount": 0.5, "sale_discount": 0.6, "tracking_number": track})
        if c == 200:
            item_ids.append(d["item"]["sale_id"])
            CREATED_SALES.append(d["item"]["sale_id"])
    check(len(item_ids) == 2, f"订单内新增 2 件商品 {item_ids}")
    c, d = call(ADMIN, "/api/sales/grouped?keyword=" + q("冒烟-SO-1"))
    grp = ((d or {}).get("items") or [{}])[0] if c == 200 else {}
    od = (grp.get("orders") or [{}])[0] if grp else {}
    check(c == 200 and grp.get("customer_id") == cid and od.get("order_id") == order_id,
          "三层分组：客户→订单")
    check(od.get("item_count") == 2, f"订单商品数={od.get('item_count')}")
    check(od.get("tags") == ["未开票", "未收款", "有未发货"], f"订单标签={od.get('tags')}")
    tags_by_no = {i.get("product_no"): i.get("tags") for i in (od.get("items") or [])}
    check(tags_by_no.get("冒烟-S-2") == ["已发货"] and tags_by_no.get("冒烟-S-3") == ["未发货"],
          f"商品标签={tags_by_no}")
    check("有未发货" in (grp.get("tags") or []), f"客户层透传标签={grp.get('tags')}")
    c, d = call(ADMIN, "/api/sales/orders/%d" % order_id, "PUT", {"remark": "冒烟改后备注"})
    check(c == 200 and (d.get("item") or {}).get("remark") == "冒烟改后备注", "订单备注可修改")
    c, d = call(ADMIN, "/api/sales?keyword=" + q("冒烟-S-3"))
    it3 = ((d or {}).get("items") or [{}])[0] if c == 200 else {}
    check(c == 200 and not it3.get("tracking_number"), "物流单号为空 → 商品标签未发货")
    c, d = call(ADMIN, "/api/sales/orders/%d" % order_id, "DELETE")
    check(c == 200 and (d or {}).get("deleted_items") == 2, "删除订单级联删除商品")
    c, d = call(ADMIN, "/api/sales/grouped?keyword=" + q("冒烟-SO-1"))
    check(c == 200 and d.get("total") == 0, "删除订单后三层列表为空")
    c, d = call(ADMIN, "/api/sales?keyword=" + q("冒烟-S-2"))
    check(c == 200 and d.get("total") == 0, "订单删除后商品不可见")

    print("== 管理员：导出 / 模板 / 管理 ==")
    c, d = call(ADMIN, "/api/export?scope=all", raw=True)
    check(c == 200 and d[:2] == b"PK", "全库导出 xlsx")
    c, d = call(ADMIN, "/api/template?mode=two_sheet", raw=True)
    check(c == 200 and d[:2] == b"PK", "导入模板下载")
    c, d = call(ADMIN, "/api/admin/users")
    users = d.get("items", []) if c == 200 else []
    check(c == 200 and len(users) >= 1, f"用户列表 {len(users)}")
    c, d = call(ADMIN, "/api/admin/logs")
    check(c == 200, "操作日志")
    c, d = call(ADMIN, "/api/batches")
    check(c == 200, "导入批次")
    c, d = call(ADMIN, "/api/admin/backups")
    check(c == 200, "备份列表")

    print("== 管理员：只读数据范围 ==")
    others = [u for u in users if u.get("user_id") != 1]
    if others:
        uid = others[0]["user_id"]
        c, _ = call(ADMIN, f"/api/customers?owner={uid}")
        check(c == 200, f"只读查看他人数据(owner={uid})")
        c, _ = call(ADMIN, f"/api/todos?owner={uid}")
        check(c == 200, "只读查看他人待办")
        c, _ = call(ADMIN, f"/api/todos?owner={uid}", "POST", {"title": "只读写入应被拒"}, expect=403)
        check(c == 403, "只读视图写操作 403")

    print("== 销售数据隔离 ==")
    if not CREATED_CUSTOMERS:
        print("  SKIP 未创建测试客户，跳过隔离用例")
    else:
        sales = opener()
        c, d = call(sales, "/api/auth/login", "POST", {"username": SALES_USER, "password": SALES_PASS})
        check(c == 200 and d["user"]["role"] == "sales", f"{SALES_USER} 登录")
        c, _ = call(sales, f"/api/customers/{q(CREATED_CUSTOMERS[0])}", expect=404)
        check(c == 404, "销售访问他人客户 404（不暴露存在性）")
        c, _ = call(sales, f"/api/customers/{q(CREATED_CUSTOMERS[0])}/communications", "POST",
                    {"content": "越权"}, expect=404)
        check(c == 404, "销售给他人客户加沟通 404")
        c, _ = call(sales, "/api/admin/users", expect=403)
        check(c == 403, "销售访问管理员接口 403")
        c, _ = call(sales, "/api/tags")
        check(c == 200, "销售读取标签列表")
        c, d = call(sales, "/api/todos")
        ok_own = c == 200 and all(t.get("owner_user_id") == d.get("user_id") for t in d.get("items", []))
        check(ok_own, "销售只见自己的待办")
        c, d = call(sales, "/api/sales")
        ok_sales = c == 200 and d.get("total") == 0
        check(ok_sales, f"销售看不到管理员的销售明细 total={d.get('total')}")
        if CREATED_SALES:
            c, _ = call(sales, f"/api/sales/{CREATED_SALES[0]}", "PUT", {"product_name": "越权"}, expect=404)
            check(c == 404, "销售改他人销售明细 404")
            c, _ = call(sales, f"/api/sales/{CREATED_SALES[0]}", "DELETE", expect=404)
            check(c == 404, "销售删他人销售明细 404")

        print("== 推荐规则：按账号独立 ==")
        c, _ = call(ADMIN, "/api/settings/recommend")
        orig_admin = dict((_ or {}).get("rules") or {})
        c, _ = call(sales, "/api/settings/recommend")
        orig_sales = dict((_ or {}).get("rules") or {})
        tmp = dict(orig_admin); tmp["last_contact_days"] = int(orig_admin.get("last_contact_days", 30)) + 7
        c, _ = call(ADMIN, "/api/settings/recommend", "PUT", tmp)
        check(c == 200, "管理员保存推荐规则")
        c, d = call(ADMIN, "/api/settings/recommend")
        check(c == 200 and d["rules"]["last_contact_days"] == tmp["last_contact_days"], "管理员规则已生效")
        c, d = call(sales, "/api/settings/recommend")
        check(d["rules"]["last_contact_days"] == orig_sales.get("last_contact_days"), "管理员改规则不影响销售账号")
        c, _ = call(ADMIN, "/api/settings/recommend", "PUT", orig_admin)
        check(c == 200, "管理员规则恢复")
        # 名单复核：客户被修改后不再符合规则的即时移出显示、且不补位（2026-12-28 回归）
        if cid:
            pr = dict(orig_admin); pr.update({"include_grades": ["A", "B"], "last_contact_days": 0, "daily_limit": 5,
                                             "exclude_no_phone": True, "include_never_contact": False})
            c, _ = call(ADMIN, "/api/settings/recommend", "PUT", pr)
            check(c == 200, "推荐复核：保存临时规则")
            c, d = call(ADMIN, "/api/recommend")
            check(cid in [x["customer_id"] for x in d.get("items", [])], "推荐复核：名单包含测试客户")
            c, _ = call(ADMIN, f"/api/customers/{q(cid)}", "PUT", {"grade": "C"})
            check(c == 200, "推荐复核：改分级 A->C")
            c, d = call(ADMIN, "/api/recommend")
            check(cid not in [x["customer_id"] for x in d.get("items", [])] and d.get("count") == 0,
                  "推荐复核：不符合条件后即时移出显示且不补位")
            c, d = call(ADMIN, "/api/customers?keyword=" + q("冒烟测试客户"))
            check(c == 200, "推荐复核：客户仍可正常查询")
            c, _ = call(ADMIN, f"/api/customers/{q(cid)}", "PUT", {"grade": "B"})
            c, d = call(ADMIN, "/api/recommend")
            check(cid in [x["customer_id"] for x in d.get("items", [])], "推荐复核：改回符合条件后重新出现")
            c, _ = call(ADMIN, "/api/settings/recommend", "PUT", orig_admin)
            check(c == 200, "推荐复核：规则恢复")
        stmp = dict(orig_sales); stmp["last_contact_days"] = int(orig_sales.get("last_contact_days", 30)) + 5
        c, _ = call(sales, "/api/settings/recommend", "PUT", stmp)
        check(c == 200, "普通账号可保存自己的推荐规则")
        c, d = call(sales, "/api/settings/recommend")
        check(d["rules"]["last_contact_days"] == stmp["last_contact_days"], "普通账号规则只对自己生效")
        c, d = call(ADMIN, "/api/settings/recommend")
        check(d["rules"]["last_contact_days"] == orig_admin.get("last_contact_days"), "普通账号改规则不影响管理员")
        c, d = call(sales, "/api/settings/recommend", "DELETE")
        check(c == 200 and d["rules"] == orig_sales, "恢复默认规则（删除本账号覆盖）")
finally:
    print("== 清理测试数据 ==")
    cleanup()
    print(f"  清理客户 {len(CREATED_CUSTOMERS)} 个 / 待办 {len(CREATED_TODOS)} 条 / 标签 {len(CREATED_TAGS)} 个")

print()
if FAIL:
    print("存在失败：")
    for item in FAIL:
        print(" -", item)
    sys.exit(1)
print("全部通过 ✅")
