"""接口冒烟测试（urllib，无第三方依赖）。用法：python tests/smoke.py"""
import json
import sys
import urllib.request
import urllib.error
import http.cookiejar

BASE = "http://127.0.0.1:8000"
FAIL = []


def opener():
    cj = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))


def call(op, path, method="GET", data=None, expect=200):
    url = BASE + path
    body = None
    headers = {}
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        r = op.open(req, timeout=30)
        code = r.status
        raw = r.read()
    except urllib.error.HTTPError as e:
        code = e.code
        raw = e.read()
    if code != expect:
        FAIL.append(f"{method} {path} -> {code} (expected {expect}) {raw[:200]}")
    try:
        return code, json.loads(raw) if raw else None
    except Exception:
        return code, raw


def check(cond, msg):
    if not cond:
        FAIL.append(msg)
    print(("  OK " if cond else "  FAIL ") + msg)


print("== 管理员 ==")
admin = opener()
c, d = call(admin, "/api/auth/login", "POST", {"username": "admin", "password": "Crm@2026!Init"})
check(c == 200 and d["user"]["role"] == "admin", "admin 登录")
c, d = call(admin, "/api/dashboard")
check(c == 200 and d["total_customers"] >= 1000, f"工作台总数={d.get('total_customers')}")
c, d = call(admin, "/api/customers?page=1&size=5")
check(c == 200 and len(d["items"]) == 5 and d["total"] >= 1000, f"客户列表 total={d.get('total')}")
c, d = call(admin, "/api/customers/meta")
check(c == 200 and d["provinces"], f"筛选项省份={d.get('provinces')}")
c, d = call(admin, "/api/customers/C000001")
check(c == 200 and d["customer"]["customer_id"] == "C000001", "客户详情")
comms = d["communications"]
check(isinstance(comms, list), f"沟通记录 {len(comms)} 条")

# 新增客户
c, d = call(admin, "/api/customers", "POST", {"customer_name": "冒烟测试客户", "province": "山东", "city": "济南市", "grade": "B", "phone_raw": "13800001111"})
check(c == 200 and d.get("customer_id"), f"新增客户 {d.get('customer_id')}")
newid = d["customer_id"]
# 新增沟通（自动轮次）
c, d = call(admin, f"/api/customers/{newid}/communications", "POST", {"communication_date": "2026-12-18", "content": "冒烟测试沟通内容", "contact_result": "接通"})
check(c == 200 and d["round_number"] == 1, f"新增沟通轮次={d.get('round_number')}")
c, d = call(admin, f"/api/customers/{newid}/communications", "POST", {"content": "第二次沟通"})
check(c == 200 and d["round_number"] == 2, f"自动轮次+1={d.get('round_number')}")
# 修改分级
c, d = call(admin, f"/api/customers/{newid}", "PUT", {"grade": "A"})
check(c == 200, "修改客户分级")
c, d = call(admin, f"/api/customers/{newid}")
check(d["customer"]["grade"] == "A" and d["customer"]["communication_count"] == 2, "核对分级与沟通次数")
# 搜索
c, d = call(admin, "/api/customers?keyword=" + urllib.request.quote("冒烟测试"))
check(c == 200 and d["total"] >= 1, f"关键词搜索 total={d.get('total')}")
# 推荐
c, d = call(admin, "/api/recommend")
check(c == 200 and "items" in d, f"每日推荐 {d.get('count')} 条")
c, d = call(admin, "/api/settings/recommend", "PUT", {"last_contact_days": 30, "include_grades": ["A", "B"], "daily_limit": 20, "exclude_no_phone": True, "include_never_contact": False, "order": "grade_then_days"})
check(c == 200, "保存推荐规则")
# 管理
c, d = call(admin, "/api/admin/users")
check(c == 200 and len(d["items"]) >= 3, f"用户列表 {len(d.get('items',[]))}")
c, d = call(admin, "/api/admin/logs")
check(c == 200, "操作日志")
c, d = call(admin, "/api/batches")
check(c == 200 and len(d["items"]) >= 1, f"批次 {len(d.get('items',[]))}")

print("== 销售数据隔离 ==")
sales = opener()
c, d = call(sales, "/api/auth/login", "POST", {"username": "sales01", "password": "sales123"})
check(c == 200 and d["user"]["role"] == "sales", "sales01 登录")
c, sd = call(sales, "/api/customers?page=1&size=100")
check(c == 200 and sd["total"] < 1000, f"销售仅见自己客户 total={sd.get('total')}")
# 找一个不属于 sales01 的客户
c, al = call(admin, "/api/customers?page=1&size=100")
foreign = None
for it in al["items"]:
    if it.get("owner_name") and it["owner_user_id"] != 2:
        foreign = it["customer_id"]; break
if foreign:
    c, _ = call(sales, "/api/customers/" + foreign, expect=403)
    check(c == 403, f"销售访问他人客户被拒绝({foreign})")
c, _ = call(sales, "/api/admin/users", expect=403)
check(c == 403, "销售访问管理员接口被拒绝")
c, _ = call(sales, "/api/recommend")
check(c == 200, "销售调用推荐(仅自己)")

print()
if FAIL:
    print("存在失败：")
    for f in FAIL:
        print(" -", f)
    sys.exit(1)
print("全部通过 ✅")
