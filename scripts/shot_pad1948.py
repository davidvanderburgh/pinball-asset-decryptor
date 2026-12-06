"""PAD-1948 proof shots: the Modes tab on Godfather, with the Kiss the Ring pack.

    python scripts/shot_pad1948.py <repo to run> <out dir> --prefix before|after [--extract <Godfather extract>]

Serves <repo> on scratch settings (Jersey Jack) with a stand-in Godfather card selected and shoots
<prefix>_modes_tab.png.  After, with --extract: the pack's button and its tip (after_pack_tip.png),
then the pack added from that extract and the mode open (after_pack_added.png).  Nothing is built
for a machine and nothing talks to one.
"""
import json
import os
import re
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

W, H = 1400, 900
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.core import preview
_was = preview.enabled
preview.enabled = lambda feature: feature == "modes" or _was(feature)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    extract = os.path.abspath(sys.argv[sys.argv.index("--extract") + 1]) if "--extract" in sys.argv else ""
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1948-")
    card = os.path.join(scratch, "cards", "Godfather-v02.03.iso")
    os.makedirs(os.path.dirname(card))
    open(card, "wb").close()
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp",
                   "manufacturers": {"jjp": {"extract_input": card}}}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1"})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    shot = lambda page, name: page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))  # noqa: E731
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "jjp")
            time.sleep(1)
            api("ui.select_tab", "modes")
            time.sleep(4)
            time.sleep(2)
            shot(page, "modes_tab")
            if prefix == "after":
                btn = page.get_by_role("button", name=re.compile(r"^Add Kiss the Ring"))
                btn.first.scroll_into_view_if_needed()
                btn.first.hover()
                time.sleep(1.2)
                shot(page, "pack_tip")
                if extract:
                    api("modes.jjp_set_sounds", extract)
                    api("modes.jjp_add_pack", "kiss_the_ring")
                    time.sleep(6)
                    page.mouse.move(700, 20)
                    time.sleep(1)
                    shot(page, "pack_added")
            print("page errors:", errors, flush=True)
            print(json.dumps((webui_shot.state(url).get("modes") or {}).get("jjp", {}).get("pack")), flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
