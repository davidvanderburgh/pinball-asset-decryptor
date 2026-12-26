r"""PAD-2528: a picture of every maker's Emulate tab with a game controller plugged in.

    python scripts/shot_pad2528.py <out dir> <before|after> [--dll xinput.dll] [--only emulate_ap,...]

Nothing is launched: the tabs are shown on scratch settings with no rig behind them.  The controller is the stand-in of
scripts/shot_pad2464_xinput.c (no DLL: whatever this PC has).
"""
import argparse
import json
import os
import shutil
import site
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import webui_shot  # noqa: E402
from pinball_decryptor.webui.emulate_tabs import TABS  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("prefix")
    ap.add_argument("--dll", default="")
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    scratch = os.path.join(os.environ.get("TEMP", "."), "PAD-2528-shots")
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    settings, padfile = os.path.join(scratch, "settings.json"), os.path.join(scratch, "pad.txt")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern"}, f)
    with open(padfile, "w") as f:
        f.write("1     0   0   0 ")
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_FAKE_PAD": padfile, "PAD_FAKE_RUMBLE": padfile + ".rumble"}
    if a.dll:
        env["PAD_XINPUT_DLL"] = os.path.abspath(a.dll)
        env.update(PAD_UI_CAPTURE="", PAD_UI_NO_RIG="", PAD_HIDDEN="1", PAD_AUDIO="0")      # it reads no pad otherwise
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env)
    errors = []
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1400, "height": 1300})
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            for (mkey, era), (ns, _var, _takes) in TABS.items():
                name = ns if era != "spike3" else "emulate_spike3"
                if a.only and name not in a.only.split(","):
                    continue
                webui_shot.api(url, "ui.pick_manufacturer", mkey)
                if era:
                    webui_shot.api(url, "ui.set_era", era)
                webui_shot.api(url, "ui.select_tab", ns)
                page.wait_for_timeout(3500)
                card = page.locator(".card", has_text="Game controller")
                if card.count():
                    card.first.scroll_into_view_if_needed()
                pad = (webui_shot.state(url).get(ns) or {}).get("pad") or {}
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (a.prefix, name)))
                print(name, "card" if card.count() else "NO CARD", pad.get("name"), "|", pad.get("text"), flush=True)
    finally:
        proc.kill()
    print("page errors:", errors)
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
