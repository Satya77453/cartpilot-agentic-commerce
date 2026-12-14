"""Run with python -m eval.browser_smoke after installing Playwright and Chromium."""
import os
import json
from playwright.sync_api import expect
import threading
from playwright.sync_api import sync_playwright
from cartpilot.config import Settings
from cartpilot.server import build_server


def run():
    server, platform = build_server(Settings(host="127.0.0.1", port=0, db_path=":memory:", catalog=os.getenv("SMOKE_CATALOG","benchmark")))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
            errors = []
            for width in (1366,390):
                page = browser.new_page(accept_downloads=True, viewport={"width":width,"height":844})
                page.set_default_timeout(5500)
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.route("**/*",lambda r: r.continue_() if r.request.url.startswith(("http://127.0.0.1:", "blob:", "data:")) else r.abort())
                page.goto(f"http://127.0.0.1:{server.server_port}/")
                page.locator(".persona").filter(has_text="Priya").first.click()
                page.locator(".agent-hero").wait_for()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                if os.getenv("CAPTURE"):
                    page.screenshot(path=f"reports/home-{width}.png")
                if platform.settings.catalog == "benchmark":
                    page.locator(".brief select").first.select_option(label="Running Shoes")
                    page.locator(".brief select").nth(1).select_option("4")
                    page.locator(".brief select").last.select_option("3")
                else:
                    page.locator(".brief select").first.select_option(label="Fresh & Pantry")
                page.locator(".brief button").click()
                card = page.locator(".pilot .pcard").first
                card.wait_for()
                print(width,card.inner_text()[:220])
                if platform.settings.catalog == "benchmark":
                    expect(page.locator(".pilot .understood").first).to_contain_text("4★")
                    expect(page.locator(".pilot .understood").first).to_contain_text("3 days")
                card.locator(".add-btn").click()
                expect(page.locator("#cart-count")).to_have_text("1")
                page.get_by_label("Minimise assistant").click()
                page.locator("#cart-btn").click()
                page.locator(".price-advisor summary").click()
                page.locator(".path-row").first.wait_for()
                if page.locator(".price-advisor button").count():
                    page.locator(".price-advisor button").click()
                    expect(page.locator(".price-advisor button")).to_have_count(0)
                if os.getenv("CAPTURE") and width == 1366:
                    page.locator("#toasts .toast").first.wait_for(state="hidden")
                    if not page.locator(".price-advisor details[open]").count():
                        page.locator(".price-advisor summary").click()
                    page.screenshot(path="reports/cart.png")
                before = platform.store.count("orders")
                page.get_by_text("Proceed to checkout",exact=True).click()
                pay = page.locator(".ts-foot .buy")
                pay.wait_for()
                assert platform.store.count("orders") == before
                pay.click()
                page.locator("#modal .success").wait_for()
                assert platform.store.count("orders") == before+1 and platform.audit.verify()["ok"]
                page.get_by_text("View demo receipt").click()
                receipt = json.loads(page.locator(".receipt-details pre").inner_text())
                from urllib.parse import unquote
                href = page.locator(".receipt-details a").get_attribute("href")
                assert json.loads(unquote(href.split(",",1)[1])) == receipt
                stored = platform.store.get("orders", receipt["order"])
                assert receipt["total"] == stored["totals"]["total"]
                assert receipt["checkout_hash"] == stored["mandates"]["checkout_hash"]
                assert "shipping" not in receipt
                page.get_by_text("View your orders",exact=True).click()
                page.wait_for_url("**/#/orders")
                expect(page.locator("#cart-count")).to_have_text("0")
                print("PASS",width,platform.settings.catalog)
                page.close()
            browser.close()
            assert not errors, errors
    finally:
        server.shutdown()
        server.server_close()
        platform.close()


if __name__ == "__main__":
    run()
