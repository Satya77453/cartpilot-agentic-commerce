"""Exercise the featured live search, decision board and recommendations locally."""
import os
import threading
from playwright.sync_api import sync_playwright, expect
from cartpilot.server import build_server
from cartpilot.config import Settings

def run():
    server,p=build_server(Settings(db_path=":memory:",port=0,catalog="showcase"))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
            for width in [1440,390]:
                page=browser.new_page(viewport={"width":width,"height":940})
                page.set_default_timeout(13000)
                errors=[]
                page.on("pageerror",lambda e:errors.append(str(e)))
                page.route("**/*",lambda r:r.continue_() if r.request.url.startswith("http://127.0.0.1:") else r.abort())
                page.goto(f"http://127.0.0.1:{server.server_port}")
                page.locator(".persona").filter(has_text="Priya").first.click()
                page.locator(".discovery .pcard").first.wait_for()
                page.wait_for_timeout(800)
                page.screenshot(path=f"reports/shop-{width}.png")
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                page.locator(".spot-live").click()
                try:
                    page.locator(".decision-item").first.wait_for(state="attached",timeout=23000)
                    page.wait_for_timeout(1350)
                    page.screenshot(path=f"reports/agent-{width}.png")
                    if page.get_by_label("Minimise assistant").is_visible():
                        page.get_by_label("Minimise assistant").click()
                    expect(page.locator(".decision-tools .btn:not(.ai)")).to_have_css("color","rgb(41, 32, 85)")
                    page.locator(".decision-tools select").select_option(label="Lowest price")
                    prices=[int(x.replace("₹","").replace(",","")) for x in page.locator(".decision-cta strong").all_text_contents()]
                    assert prices==sorted(prices) and len(prices)>=2
                    page.locator(".decision-name").first.click()
                    page.locator("#product-drawer .pd-buy").wait_for()
                    page.keyboard.press("Escape")
                    page.locator(".decision-tools .ai").click()
                    page.locator(".cmp-verdict").wait_for()
                    page.locator("a.logo").click()
                    expect(page.locator(".discovery .rec-why").first).to_contain_text("viewed")
                    page.get_by_text("Clear views",exact=True).click()
                    page.locator(".rec-tabs button").nth(1).click()
                    page.locator(".discovery .pcard").first.wait_for()
                    assert not errors,errors
                    assert all(int(x.replace("₹","").replace(",",""))<=999 for x in page.locator(".discovery .pcard .price").all_text_contents())
                    page.locator(".spot-nav button").first.click()
                    page.locator(".spot-live").click()
                    page.locator(".decision-item").first.wait_for(state="attached",timeout=23000)
                    page.locator(".decision-cta .buy").first.click()
                    page.locator(".ts-foot .buy").wait_for(timeout=23000)
                    assert p.store.count("orders")==12
                    page.locator(".ts-foot .btn:not(.buy)").click()
                    page.locator(".ts-foot").wait_for(state="hidden")
                    assert p.store.count("orders")==12 and not errors
                    p.commerce.clear_cart("cust_priya")
                    print("PASS",width,prices,"comparison, recommendations, budget filter, live rejection",flush=True)
                except Exception:
                    print(page.locator("body").inner_text()[-650:],errors,flush=True)
                    page.screenshot(path=f"../failure-{width}.png")
                    raise
                finally:
                    page.close()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        p.close()

if __name__=="__main__":
    run()
