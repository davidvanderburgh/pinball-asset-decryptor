"""PAD-1784 proof shots: set the Type of many sounds at once from the Audio tab's right-click menu.

    python scripts/shot_pad1784.py <repo> <out_dir> [--after]

The PAD-1000 rig (shot_pad1000: a scratch Stern project of 12 sounds), with a callouts.csv that
makes two of them callouts so the Type column and filter show. Writes, under the same names
before and after:

- <pre>audio_menu.png   five rows selected and right-clicked (after: the Type submenu open)
- <pre>audio_types.png  the list after picking Music for them (before: no way to, so unchanged)

Needs Playwright (the user site-packages one) and the installed Edge.
"""
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad1000 as J  # noqa: E402
import webui_shot  # noqa: E402


def main():
    repo, out_dir = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    after = "--after" in sys.argv
    pre = "after_" if after else "before_"
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1784-")
    project = J._project(scratch)
    with open(os.path.join(project, "callouts.csv"), "w", encoding="utf-8") as f:
        f.write("folder,file,seconds,classification,text\n"
                "audio,idx0000.wav,0.3,speech,\naudio,idx0001.wav,0.3,speech,\n")
    proc, url = J._serve(repo, scratch, project)
    state = lambda: webui_shot.state(url)                    # noqa: E731
    api = lambda m, *a: webui_shot.api(url, m, *a)          # noqa: E731
    shot = lambda name: page.screenshot(path=os.path.join(out_dir, pre + name + ".png"))  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            page = browser.new_page(viewport={"width": 1500, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.select_tab", "audio")
            time.sleep(2)
            J.S._wait_scan(state)
            time.sleep(2)
            rows = page.locator(".aud-tbl .tr:not(.th)")
            rows.nth(3).click()
            rows.nth(7).click(modifiers=["Shift"])
            time.sleep(0.5)
            rows.nth(5).click(button="right")
            page.wait_for_selector(".menu .mi", timeout=10000)
            time.sleep(0.5)
            print("menu:", page.locator(".menu .mi").all_inner_texts(), flush=True)
            typ = page.locator(".menu .mi:has-text('Type')")
            if typ.count():
                typ.first.hover()
                time.sleep(1)
                print("all menu items:", page.locator(".menu .mi").all_inner_texts(), flush=True)
            shot("audio_menu")
            if typ.count():
                page.locator(".menu .mi:has-text('Music')").last.click()
                time.sleep(2)
            else:
                page.keyboard.press("Escape")
                time.sleep(1)
            shot("audio_types")
            print("types:", [(r["k"], r.get("type")) for r in (state().get("audio") or {}).get("rows", [])],
                  flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:                                   # noqa: BLE001
            proc.kill()


if __name__ == "__main__":
    main()
