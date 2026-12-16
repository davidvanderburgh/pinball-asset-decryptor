"""PAD-2149 screenshots: colour on a Spike 3 card, before and after.

    python scripts/shot_pad2149.py <repo> <out dir> --prefix before|after --project DIR

Serves the app from <repo> on scratch settings (Stern, the Spike 3 era) with the Spike 3
extract DIR as the project (pass a scratch copy: a capture server rewrites a real project's
caches), stages the Black and white color profile on the Color profile tab, and shoots the
Color profile, Video, Images and Emulate tabs. The Color profile tab's "See it in the
emulator" is NOT pressed: on the after code it starts a game.
"""
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

W, H = 1500, 950
TABS = (("color", "color"), ("video", "video"), ("images", "images"), ("emulate", "emulate"))


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1]
    project = sys.argv[sys.argv.index("--project") + 1]
    print("repo", repo, flush=True)
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2149-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}},
                   "emulate": {"overrides": True}}, f)
    userbase = os.path.join(os.environ.get("APPDATA", ""), "Python")
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PYTHONUSERBASE": userbase})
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
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike3")
            time.sleep(2)
            api("ui.select_tab", "color")
            time.sleep(3)
            print("preset bw:", api("color.preset", "bw"), flush=True)
            time.sleep(2)
            for ns, name in TABS:
                try:
                    api("ui.select_tab", ns)
                except Exception as e:                              # noqa: BLE001
                    print("no tab", ns, e, flush=True)
                    continue
                time.sleep(6)
                for _ in range(3):
                    got = page.get_by_role("button", name="Got it")
                    if got.count() and got.first.is_visible():
                        got.first.click()
                        time.sleep(0.5)
                if ns == "emulate":
                    box = page.get_by_label("Apply my replaced assets on top, without rebuilding the card")
                    try:
                        if not box.is_checked():
                            box.check()
                    except Exception as e:                          # noqa: BLE001
                        print("overrides tick:", e, flush=True)
                    time.sleep(3)
                shot(page, name)
            st = webui_shot.state(url)
            print("color state:", {k: st.get("color", {}).get(k) for k in ("on_display", "per_file", "mode")},
                  flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
        # the project is a scratch copy, but take the staged profile back off anyway
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
