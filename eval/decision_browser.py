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
                page.locator(".persona").filter(has_text="Arjun").first.click()
                page.locator(".discovery .pcard").first.wait_for()
                page.evaluate("local.set('live_speed', 10)")
                def instruction(msg):
                    page.evaluate("msg => Live.instruct(msg)",msg)
                    page.evaluate("async () => {for(let i=0;i<160 && Live.busy;i++) await new Promise(r=>setTimeout(r,100))}")
                    page.wait_for_timeout(850)
                try:
                    instruction("buy me a best mobile phone under 5000")
                    expect(page.locator("#main .budget-plan")).to_contain_text("8,999")
                    assert not page.locator("#main .buy").count()
                    page.locator("#main .market .ai").click()
                    expect(page.locator("#main .market-status")).to_contain_text("not connected")
                    page.screenshot(path=f"reports/budget-{width}.png")
                    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                    page.locator("#main .budget-plan").get_by_text("Change limit",exact=False).click()
                    page.locator(".decision-item").first.wait_for()
                    page.evaluate("async () => {for(let i=0;i<160 && Live.busy;i++) await new Promise(r=>setTimeout(r,100))}")
                    instruction("Find Tablets under ₹4000")
                    expect(page.locator("#main .budget-plan")).to_contain_text("7,999")
                    instruction("Which one is best as per ur suggestion (comparing HDP-846, HDP-829)")
                    expect(page.locator("#main .choice-panel .ai")).to_contain_text("HDP-829")
                    page.screenshot(path=f"reports/choice-{width}.png")
                    if page.get_by_label("Minimise assistant").is_visible():
                        page.get_by_label("Minimise assistant").click()
                    page.locator(".cmp-ask input").fill("Which one is best for battery?")
                    page.locator(".cmp-ask input").press("Enter")
                    expect(page.locator("#main .choice-panel .ai")).to_contain_text("HDP-846",timeout=15000)
                    expect(page.locator(".cmp-table .win")).to_have_attribute("data-choice","HDP-846")
                    page.wait_for_timeout(600)
                    page.screenshot(path=f"reports/battery-{width}.png")
                    assert not errors,errors
                    print("PASS",width,"phone cap, offline fallback, retry, tablet cap, comparison and battery follow-up",flush=True)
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
