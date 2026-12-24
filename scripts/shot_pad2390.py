"""PAD-2390 screenshot: the Emulate tab's Help, at its Card cache section.

    python scripts/shot_pad2390.py <out dir> before|after
"""
import json
import os
import site
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402


def main():
    out, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2390_")
    settings = os.path.join(scratch, "s.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False,
                   "last_manufacturer": "stern"}, f)
    _proc, url = webui_shot.start_server(settings, scratch, extra_env={
        "PYTHONPATH": site.getusersitepackages(),
        "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    from playwright.sync_api import sync_playwright
    errors = []
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1000, "height": 760})
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            page.locator(".mfrcard").first.wait_for(state="detached")
            webui_shot.api(url, "ui.select_tab", "emulate")
            page.wait_for_timeout(2500)
            page.locator(".topbar .sx-help").click()
            line = page.get_by_text("decoded sounds").first
            line.wait_for(state="attached")
            line.evaluate("""(e) => { for (let d = e; d; d = d.parentElement) if (d.tagName === 'DETAILS') d.open = true;
                                      e.scrollIntoView({ block: 'center' }); }""")
            page.mouse.move(500, 20)
            page.wait_for_timeout(900)
            print(line.inner_text())
            page.screenshot(path=os.path.join(out, "%s_help-card-cache.png" % prefix))
    finally:
        webui_shot.stop_all()
    print("page errors:", errors)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
