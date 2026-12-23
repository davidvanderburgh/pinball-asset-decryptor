"""PAD-2311 screenshots: Getting started in the top bar, on the start page and over a tab.

    python scripts/shot_pad2311.py <out dir> before|after|fit|fit-worst

Shoots the start page, a Stern tab, the same tab in a small window and (after) the page the button
opens.  "fit" takes no shots: it prints whether the top bar overflows at each width, in every language;
"fit-worst" does it with a long maker name and an update waiting.
"""
import json
import os
import site
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

FIT = """() => { const b = document.querySelector('.topbar'), r = b.getBoundingClientRect();
  const k = [...b.children].filter((c) => c.offsetWidth), g = b.querySelector('.sx-gs-open');
  return { over: b.scrollWidth - b.clientWidth, last: Math.round(r.right - k[k.length - 1].getBoundingClientRect().right),
    tall: k.filter((c) => c.getBoundingClientRect().height > 40).length,
    clipped: [...b.querySelectorAll('button')].filter((c) => c.scrollWidth > c.clientWidth + 1).map((c) => c.getAttribute('aria-label')),
    gs: g ? g.innerText.trim() : null, tight: b.dataset.tight }; }"""


def main():
    out, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2311_")
    project = os.path.join(scratch, "Godzilla Pro 1.12 my music")
    os.makedirs(project)
    settings = os.path.join(scratch, "s.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    _proc, url = webui_shot.start_server(settings, scratch, extra_env={
        "PYTHONPATH": site.getusersitepackages(),
        "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})

    def api(m, *a):
        return webui_shot.api(url, m, *a)

    from playwright.sync_api import sync_playwright
    errors = []
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1400, "height": 850})
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)

            if prefix.startswith("fit"):
                worst = prefix == "fit-worst"
                api("ui.pick_manufacturer", "cgc" if worst else "stern")
                page.locator(".mfrcard").first.wait_for(state="detached")
                if worst:
                    page.evaluate("""() => { const c = document.createElement('span'); c.className = 'chip info';
                      c.textContent = 'v1.940.0 available'; document.querySelector('.topbar .sep').before(c); }""")
                for lang in ("en", "de", "es", "fr"):
                    api("ui.set_language", lang)
                    page.wait_for_function("l => (document.documentElement.lang || 'en') === l", arg=lang, timeout=20000)
                    for w in (1600, 1400, 1280, 1200, 1160, 1100, 1060, 1021, 1019, 960, 900):
                        page.set_viewport_size({"width": w, "height": 700})
                        page.wait_for_timeout(150)
                        print(lang, w, page.evaluate(FIT))
                    api("shellx.getting_started_open")
                    page.locator(".sx-gs-ticks").wait_for()
                    page.wait_for_timeout(300)
                    print("page", lang, w, page.evaluate("""() => { const s = document.querySelector('.sx-gs .sx-sheet'),
                      r = s.getBoundingClientRect(), t = [...document.querySelectorAll('.sx-gs-ticks, .sx-gs-close')].map((e) => e.getBoundingClientRect());
                      return { pageover: s.scrollWidth - s.clientWidth, inside: t.every((b) => b.left >= r.left && b.right <= r.right),
                        words: document.querySelector('.sx-gs-inbar').innerText }; }"""))
                    api("shellx.getting_started_close")
                return

            def shot(name):
                page.mouse.move(700, 600)
                page.wait_for_timeout(900)
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))

            api("ui.back_to_picker")
            page.locator(".mfrcard").first.wait_for()
            shot("start-page")
            print("start page", page.evaluate(FIT))
            api("ui.pick_manufacturer", "stern")
            page.locator(".mfrcard").first.wait_for(state="detached")
            page.wait_for_timeout(2500)
            for _ in range(3):
                got = page.get_by_role("button", name="Got it")
                if got.count():
                    got.first.click()
            shot("tab")
            page.set_viewport_size({"width": 1060, "height": 700})
            page.wait_for_timeout(1200)
            shot("small-window")
            page.set_viewport_size({"width": 1400, "height": 850})
            if prefix == "after":
                gs = page.locator(".topbar .sx-gs-open")
                gs.click()
                page.locator(".sx-gs").wait_for()
                print("opens in one click; pressed:", gs.get_attribute("aria-pressed"))
                shot("page-open")
                gs.click()
                page.locator(".sx-gs").wait_for(state="detached")
                print("same button closes it")

                def appearance(name=None):
                    page.locator(".topbar button[aria-label='Settings']").click()
                    page.get_by_text("Appearance", exact=True).hover()
                    row = page.get_by_text("Show Getting started in the top bar", exact=True)
                    row.wait_for()
                    if name:
                        page.wait_for_timeout(600)
                        page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
                    return row
                appearance("gear-menu").click()
                gs.wait_for(state="detached")
                shot("button-hidden")
                print("hidden from the gear menu", page.evaluate(FIT))
                page.reload()
                page.wait_for_function("window.__padReady === true", timeout=60000)
                page.wait_for_timeout(1500)
                print("buttons after a reload:", gs.count())
                page.locator(".topbar button[aria-label='Settings']").click()
                page.get_by_text("Getting started…", exact=True).click()
                page.locator(".sx-gs").wait_for()
                shot("page-button-hidden")
                page.locator(".sx-gs-inbar input").click()
                gs.wait_for()
                print("the page's tick brings it back")
                page.locator(".sx-gs-inbar input").click()
                gs.wait_for(state="detached")
                print("and hides it")
                page.locator(".sx-gs-close").click()
                page.locator(".sx-gs").wait_for(state="detached")
                appearance().click()
                gs.wait_for()
                print("the gear menu brings it back")
                page.locator(".topbar .sx-help").click()
                page.get_by_text("Tips", exact=False).first.wait_for()
                shot("tips")
                api("ui.back_to_picker")
                print("? on the start page:", page.locator(".topbar .sx-help").count())
                page.locator(".picker .sx-gs-start").click()
                page.locator(".sx-gs").wait_for()
                print("the start page's button opens it")
    finally:
        webui_shot.stop_all()
    print("page errors:", errors)


if __name__ == "__main__":
    main()
