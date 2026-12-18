"""用 Playwright 打开真实运行中的应用，截图并检查控制台错误 / 响应式布局。"""
import os
import sys
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8000"
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "screenshots")
os.makedirs(OUT, exist_ok=True)
errors = []


def attach(page, tag):
    page.on("console", lambda m: errors.append(f"[{tag}] console.{m.type}: {m.text}") if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(f"[{tag}] pageerror: {e}"))


def login(page, user="admin", pw="Crm@2026!Init"):
    page.goto(BASE + "/login", wait_until="networkidle")
    page.fill('#loginForm input[name="username"]', user)
    page.fill('#loginForm input[name="password"]', pw)
    page.click('#loginForm button[type="submit"]')
    page.wait_for_url(BASE + "/", timeout=15000)
    page.wait_for_timeout(1200)


def shot(page, name):
    page.screenshot(path=os.path.join(OUT, name + ".png"))
    print("saved", name)


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        # 桌面端
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        page = ctx.new_page(); attach(page, "desktop")
        page.goto(BASE + "/login", wait_until="networkidle")
        shot(page, "01_login")
        login(page)
        page.wait_for_timeout(800)
        shot(page, "02_dashboard")
        for view, name in [("customers", "03_customers"), ("recommend", "06_recommend"),
                           ("import", "05_import_export"), ("reports", "08_reports"), ("admin", "07_admin")]:
            page.evaluate(f"App.nav('{view}')")
            page.wait_for_timeout(1400)
            shot(page, name)
        # 客户列表行内展开（验证展开面板）
        page.evaluate("App.nav('customers')")
        page.wait_for_timeout(1200)
        page.evaluate("var b=document.querySelector('#view-customers .cname-btn'); if(b) b.click();")
        page.wait_for_timeout(1300)
        shot(page, "03b_customers_expanded")
        # 管理员-数据备份页
        page.evaluate("App.nav('admin'); App.adminTab('backups')")
        page.wait_for_timeout(1200)
        shot(page, "07b_admin_backup")
        # 详情页（自动打开新增沟通弹窗）
        page.evaluate("App.openCustomer('C000005', true)")
        page.wait_for_timeout(1400)
        shot(page, "04_customer_detail_modal")
        page.evaluate("App.closeModal(); App.openCustomer('C000005', false)")
        page.wait_for_timeout(900)
        shot(page, "04b_customer_detail")
        ctx.close()

        # 平板 768
        ctx = browser.new_context(viewport={"width": 768, "height": 1024}, device_scale_factor=1)
        page = ctx.new_page(); attach(page, "tablet")
        login(page); page.wait_for_timeout(900); shot(page, "r1_tablet_dashboard")
        page.evaluate("document.getElementById('sidebar').classList.add('open')")
        page.wait_for_timeout(400); shot(page, "r2_tablet_sidebar")
        page.evaluate("document.getElementById('sidebar').classList.remove('open'); App.nav('customers')")
        page.wait_for_timeout(1200); shot(page, "r3_tablet_customers")
        ctx.close()

        # 手机 390
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        page = ctx.new_page(); attach(page, "mobile")
        login(page); page.wait_for_timeout(900); shot(page, "m1_mobile_dashboard")
        page.evaluate("document.getElementById('sidebar').classList.add('open')")
        page.wait_for_timeout(400); shot(page, "m2_mobile_sidebar")
        page.evaluate("document.getElementById('sidebar').classList.remove('open'); App.nav('customers')")
        page.wait_for_timeout(1200); shot(page, "m3_mobile_customers")
        page.evaluate("App.openCustomer('C000005', false)")
        page.wait_for_timeout(1100); shot(page, "m4_mobile_detail")
        ctx.close()
        browser.close()

    print("\n=== console/page errors ===")
    if errors:
        for e in errors:
            print(e)
        sys.exit(2)
    print("无前端错误 ✅")


if __name__ == "__main__":
    main()
