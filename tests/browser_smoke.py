"""Optional browser-level smoke test. Requires Playwright and a browser.

Run offline: uv run --with playwright python -m tests.browser_smoke
Add --live for real API requests (charges may apply).
"""
import argparse
import json
from pathlib import Path
import threading

from dotenv import load_dotenv
from playwright.sync_api import expect, sync_playwright
from ticket_triage.dashboard import make_server

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--browser-executable")
    parser.add_argument("--screenshot", type=Path)
    args = parser.parse_args()
    if args.live:
        load_dotenv(ROOT / ".env")
    server = make_server(0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as p:
            launch = {"executable_path": args.browser_executable} if args.browser_executable else {}
            browser = p.chromium.launch(**launch)
            page = browser.new_page(viewport={"width":1440,"height":1000}, accept_downloads=True)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(f"http://127.0.0.1:{server.server_port}")
            expect(page.locator("#run")).to_be_enabled()
            expect(page.get_by_text("No results yet")).to_be_visible()
            page.get_by_role("button",name="Security",exact=True).click()
            assert "phishing" in page.locator("#ticket").input_value()
            page.locator("#run").click()
            expect(page.locator("#result-grid").get_by_text("security",exact=True)).to_be_visible()
            expect(page.locator("#result-grid").get_by_text("urgent",exact=True)).to_be_visible()
            with page.expect_download() as item:
                page.locator("#export").click()
            data = json.loads(Path(item.value.path()).read_text())
            assert data["results"][0]["result"]["category"] == "security"
            page.get_by_text("View structured JSON",exact=True).click()
            expect(page.locator("pre")).to_be_visible()
            page.locator("#reset").click()
            expect(page.locator("#run")).to_be_disabled()
            expect(page.get_by_text("No results yet")).to_be_visible()
            print("Offline UI, JSON export, details and reset passed.",flush=True)
            page.get_by_role("button",name="Billing",exact=True).click()
            if args.live:
                expect(page.locator("#select-live")).to_be_enabled()
                page.locator("#select-live").click()
                expect(page.get_by_text("Compare 2 models",exact=True)).to_be_visible()
                assert "API charges" in page.locator("#call-note").text_content()
                page.locator("#run").click()
                expect(page.locator(".result-card")).to_have_count(2,timeout=60000)
                expect(page.get_by_text("2/2",exact=True)).to_be_visible()
                expect(page.get_by_text("Match",exact=True)).to_be_visible()
                print("Live UI comparison passed: 2 schema-valid results, matching category and priority.",flush=True)
            else:
                page.locator("#run").click()
                expect(page.locator(".result-card")).to_have_count(1)
            if args.screenshot:
                args.screenshot.parent.mkdir(parents=True,exist_ok=True)
                page.screenshot(path=str(args.screenshot),full_page=True)
            page.set_viewport_size({"width":390,"height":844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"),"Horizontal overflow on mobile"
            assert not errors,errors
            browser.close()
            print("Responsive layout and browser error checks passed.",flush=True)
    finally:
        server.shutdown()
        worker.join()
        server.server_close()


if __name__=="__main__":
    main()
