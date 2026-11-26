"""Drives the real page in a real browser: triage, undo, keyboard, notes, security. Run: python tests/test_ui_browser.py"""
import asyncio, sys, threading
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobdb, ui, ui_seed

d, csv = ui_seed.seed()
db = jobdb.JobDB(d)
# hostile data: must be shown as plain text and never run
db.add_postings([{"company": "<b>Evil</b> Corp", "title": '<img src=x onerror="window.__xss=1"> Student Dev', "location": "<script>window.__xss=2</script>",
                  "url": "https://evil.example.com/job/1", "score": 5}], ui_seed.ago(minutes=1))
srv = ui.make_server(d, "127.0.0.1", 0, None, csv)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_address[1]}"

async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        # 1) with the page's security policy FULLY enforced: it must load, render, and run without a single violation
        strict = await b.new_context(viewport={"width": 1180, "height": 900}); sp = await strict.new_page()
        violations = []
        sp.on("console", lambda m: violations.append(m.text) if m.type == "error" else None); sp.on("pageerror", lambda e: violations.append(str(e)))
        await sp.goto(BASE + "/"); await sp.wait_for_selector("li.row")
        await sp.click("#tab-sites"); await sp.wait_for_selector("h2.sec"); await sp.click("#tab-jobs"); await sp.wait_for_selector("li.row")
        await sp.locator("li.row").first.locator("button[aria-label='Add a note']").click(); await sp.fill(".noteedit input", "x")
        assert violations == [], violations
        await strict.close()
        print("page runs under the strict security policy with zero violations ok")

        # 2) interaction tests (Playwright's wait_for_function itself needs eval, so the policy is bypassed ONLY here)
        ctx = await b.new_context(viewport={"width": 1180, "height": 900}, bypass_csp=True); page = await ctx.new_page()
        errors = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None); page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(BASE + "/"); await page.wait_for_selector("li.row")
        rows = lambda: page.locator("li.row").count()
        tab = lambda name: page.locator(f"#tab-{name} .n").inner_text()

        # ---- renders, nothing runs from hostile data ------------------------------------------------------------------------------
        assert await rows() == 12 and await tab("jobs") == "12" and await tab("dismissed") == "2" and await tab("unverified") == "2"
        assert await page.evaluate("window.__xss") is None                                      # no injected script ran
        assert await page.locator("li.row img, li.row script, li.row b").count() == 0           # and no injected elements exist
        first = page.locator("li.row").first
        assert "<img src=x" in await first.locator("a.title").inner_text() and "<b>Evil</b> Corp" in await first.inner_text()
        assert await page.evaluate("safeUrl('javascript:alert(1)')") == "#" and await page.evaluate("safeUrl('https://a.com/x')") == "https://a.com/x"
        assert await first.locator("a.title").get_attribute("rel") == "noopener noreferrer" and await first.locator("a.title").get_attribute("target") == "_blank"
        assert await page.locator("#keys").is_visible() and "null" not in (await page.locator("#list").inner_text()).split()
        print("renders; hostile text stays text ok")

        # ---- search, filter, sort -------------------------------------------------------------------------------------------------------
        await page.fill("#q", "marvell"); assert await rows() == 2
        await page.fill("#q", "no such thing"); assert "Nothing matches" in await page.locator("#list").inner_text()
        await page.fill("#q", ""); assert await rows() == 12
        await page.select_option("#company", "Apple"); assert await rows() == 2
        await page.select_option("#company", ""); await page.select_option("#sort", "company")
        names = await page.locator("li.row .company").all_inner_texts()
        assert names.index("Amazon") < names.index("Apple") < names.index("Google") < names.index("Marvell"), names     # A to Z
        await page.select_option("#sort", "newest")
        print("search / filter / sort ok")

        # ---- dismiss with the mouse, then undo ---------------------------------------------------------------------------------------------
        target = page.locator("li.row", has_text="Hardware Engineering Student")
        await target.locator("button[aria-label^='Dismiss']").click()
        await page.wait_for_function("document.querySelectorAll('li.row').length === 11")
        assert "Dismissed" in await page.locator("#toast-text").inner_text() and await page.locator("#toast").is_visible()
        await page.wait_for_function("document.querySelector('#tab-dismissed .n').textContent === '3'")
        assert any(p["title"] == "Hardware Engineering Student" and p["status"] == "dismissed" for p in jobdb.JobDB(d).list_postings("all"))   # written to the database
        await page.click("#toast-undo"); await page.wait_for_function("document.querySelectorAll('li.row').length === 12")
        assert jobdb.JobDB(d).list_postings("dismissed").__len__() == 2
        print("dismiss + undo ok")

        # ---- keyboard triage -------------------------------------------------------------------------------------------------------------------
        await page.mouse.click(5, 5)
        await page.keyboard.press("j"); await page.keyboard.press("j")
        assert await page.locator("li.row.focused").count() == 1
        focused_title = await page.locator("li.row.focused a.title").inner_text()
        await page.keyboard.press("x")
        await page.wait_for_function("document.querySelectorAll('li.row').length === 11")
        assert focused_title not in await page.locator("#list").inner_text() and await page.locator("li.row.focused").count() == 1   # focus moved on
        await page.keyboard.press("s"); await page.wait_for_selector("li.row.focused button[aria-pressed='true']")
        await page.click("#toast-undo") if await page.locator("#toast-undo").is_visible() else None
        print("keyboard J/X/S ok")

        # ---- save persists, notes, applied -------------------------------------------------------------------------------------------------------
        await page.reload(); await page.wait_for_selector("li.row")
        assert await page.locator("button[aria-pressed='true']").count() >= 2                    # the seeded saved posting + the one saved by key
        row = page.locator("li.row", has_text="DevOps Engineering Student")
        await row.locator("button[aria-label='Add a note']").click()
        await page.fill(".noteedit input", "Talk to Noa about this one"); await page.keyboard.press("Enter")
        await page.wait_for_selector("li.row .note")
        assert any(p["note"] == "Talk to Noa about this one" for p in jobdb.JobDB(d).list_postings("all"))
        await row.locator("button[aria-label='Mark as applied']").click()
        await page.wait_for_function("document.querySelector('#tab-applied .n').textContent === '2'")
        await page.click("#tab-applied"); await page.wait_for_selector("li.row")
        assert "Talk to Noa" in await page.locator("#list").inner_text()
        await page.locator("li.row", has_text="DevOps").locator("text=Move back").click()
        await page.wait_for_function("document.querySelector('#tab-applied .n').textContent === '1'")
        print("save / note / applied ok")

        # ---- dismissed tab + restore -----------------------------------------------------------------------------------------------------------------
        await page.click("#tab-dismissed"); await page.wait_for_selector("li.row"); n = await rows()
        assert n == 2 and await page.locator("#keys").is_visible()   # the two seeded ones (the keyboard dismissal was undone above)
        await page.locator("li.row").first.locator("text=Restore").click()
        await page.wait_for_function(f"document.querySelectorAll('li.row').length === {n - 1}")
        print("dismissed tab + restore ok")

        # ---- unverified: add one, dismiss one ----------------------------------------------------------------------------------------------------------
        await page.click("#tab-unverified"); await page.wait_for_selector("li.row")
        assert not await page.locator("#keys").is_visible()                                      # key hints only where keys work
        await page.locator("li.row").first.locator("text=It's in Israel").click()
        await page.wait_for_function("document.querySelectorAll('li.row').length === 1")
        await page.locator("li.row").first.locator("button[aria-label='Dismiss']").click()
        await page.wait_for_selector("text=Nothing to check")
        await page.click("#toast-undo"); await page.wait_for_selector("li.row")
        print("unverified add / dismiss / undo ok")

        # ---- seen markers -------------------------------------------------------------------------------------------------------------------------------
        await page.click("#tab-jobs"); await page.wait_for_selector("li.row")
        assert await page.locator(".newdot").count() >= 1 and await page.locator("#markseen").is_visible()
        await page.click("#markseen"); await page.wait_for_function("document.querySelectorAll('.newdot').length === 0")
        assert await page.locator("#markseen").is_hidden() and not (await page.title()).startswith("(")
        print("seen markers ok")

        # ---- sites tab ----------------------------------------------------------------------------------------------------------------------------------------
        await page.click("#tab-sites"); await page.wait_for_selector("h2.sec")
        txt = await page.locator("#list").inner_text()
        assert "Rafael" in txt and "Radware" in txt and "Wix" in txt and "RuntimeError" not in txt and "Off" not in txt.replace("Offer", "")
        assert await page.locator("#tools").is_hidden()
        print("sites tab ok")

        # ---- nothing leaked to the console (this also proves the page's security policy accepts the page) --------------------------------------------------
        assert errors == [], errors

        # ---- the server going away is explained, not a blank page ---------------------------------------------------------------------------------------------
        srv.shutdown(); srv.server_close()
        await page.click("#refresh"); await page.wait_for_selector("text=window seems to be closed")
        print("server-gone message ok")
        await b.close()
asyncio.run(main())
print("\nALL UI BROWSER TESTS PASSED")
