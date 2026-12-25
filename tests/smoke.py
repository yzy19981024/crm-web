"""接口冒烟 / 回归测试（仅标准库，无第三方依赖）。

用法：
    python tests/smoke.py                                  # 默认 http://127.0.0.1:8000
    CRM_BASE=http://127.0.0.1:8010 python tests/smoke.py   # 指定地址（如经 SSH 隧道连生产）

覆盖：登录、工作台、客户 CRUD、沟通轮次、标签（2026-12-24 500 回归）、待办、
报表/今日联系客户、推荐、版本签名、导出、导入模板、管理员、只读数据范围、
销售数据隔离（他人客户 404、管理员接口 403）。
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
CREATED_ORDERS = []
CREATED_TAGS = []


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
    if code != expect:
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
    if CREATED_ORDERS:
        try:
            call(ADMIN, "/api/order-followups/bulk", "POST", {"ids": CREATED_ORDERS, "action": "delete"})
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
    c, d = call(ADMIN, "/api/todos", "POST", {"title": "冒烟测试待办", "customer_id": cid,
                                             "due_date": "2026-12-24"})
    todo_id = d.get("todo_id") if c == 200 else None
    if todo_id:
        CREATED_TODOS.append(todo_id)
    check(bool(todo_id), f"新建待办 #{todo_id}")
    c, d = call(ADMIN, "/api/todos?scope=all")
    check(c == 200 and any(t.get("todo_id") == todo_id for t in d.get("items", [])), "待办列表包含新待办")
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

    print("== 管理员：订单跟进（与待办同一套功能、数据独立） ==")
    c, d = call(ADMIN, "/api/todos?scope=all&size=2000")
    todo_total_before = len(d.get("items", [])) if c == 200 else 0
    c, d = call(ADMIN, "/api/order-followups", "POST", {"title": "冒烟测试订单跟进", "customer_id": cid,
                                                      "due_date": "2026-12-24"})
    order_id = d.get("todo_id") if c == 200 else None
    if order_id:
        CREATED_ORDERS.append(order_id)
    check(bool(order_id), f"新建订单跟进 #{order_id}")
    c, d = call(ADMIN, "/api/order-followups?scope=all&size=2000")
    check(c == 200 and any(t.get("todo_id") == order_id for t in d.get("items", [])), "订单跟进列表包含新记录")
    c, d = call(ADMIN, "/api/todos?scope=all&size=2000")
    check(c == 200 and len(d.get("items", [])) == todo_total_before
          and not any(t.get("todo_id") == order_id for t in d.get("items", [])), "新增订单跟进不影响待办数据")
    c, d = call(ADMIN, f"/api/order-followups/{order_id}", "PUT", {"status": "doing"})
    check(c == 200, "订单跟进改办理中")
    c, d = call(ADMIN, "/api/order-followups/export?scope=all", raw=True)
    check(c == 200 and d[:2] == b"PK", "订单跟进导出 xlsx（文件名 订单跟进清单）")
    c, d = call(ADMIN, "/api/order-followups", "POST", {"title": "冒烟测试订单跟进-到期",
                                                      "due_date": (date.today() - timedelta(days=1)).isoformat()})
    od_due = d.get("todo_id") if c == 200 else None
    if od_due:
        CREATED_ORDERS.append(od_due)
    c, d = call(ADMIN, "/api/order-followups?scope=all&size=2000")
    od_item = next((t for t in d.get("items", []) if t.get("todo_id") == od_due), None) if od_due else None
    check(bool(od_item and od_item.get("due_state") == "overdue"),
          f"到期订单跟进标记 due_state={od_item and od_item.get('due_state')}")
    check(c == 200 and (d.get("due_count") or 0) >= 1, f"订单跟进到期统计 due={d.get('due_count')}")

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
        c, _ = call(ADMIN, f"/api/order-followups?owner={uid}")
        check(c == 200, "只读查看他人订单跟进")
        c, _ = call(ADMIN, f"/api/order-followups?owner={uid}", "POST", {"title": "只读写入应被拒"}, expect=403)
        check(c == 403, "只读视图写订单跟进 403")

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
        c, d = call(sales, "/api/order-followups?scope=all&size=2000")
        check(c == 200 and all(t.get("owner_user_id") == d.get("user_id") for t in d.get("items", []))
              and not any(t.get("todo_id") == order_id for t in d.get("items", [])),
              "销售只见自己的订单跟进（看不到管理员新建的）")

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
