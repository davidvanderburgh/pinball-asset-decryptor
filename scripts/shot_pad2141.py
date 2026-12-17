"""PAD-2141 screenshots: the Service menu tab on a Spike 3 (Fallout LE 0.82) project, before and after.

    python scripts/shot_pad2141.py <repo> <out dir> [--prefix before|after]

Serves the app from <repo> on scratch settings (Stern, the Spike 3 era) with a scratch project that names the card,
has co-op play on and Practice Mode, Game History and the boot menu rows ticked, and shoots the Service menu tab's
list of settings: <prefix>_svcmenu.png (its top) and <prefix>_svcmenu_lower.png (scrolled to its last rows). Nothing is written to a card.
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
CARD = r"D:\Pinball\images\Stern\spike3\fallout_le-0_82_0_spike3.Release.64G.sdcard-secure.raw"
TICKED = ["game_history", "mode_select", "practice_save", "practice_idle", "boot_show", "boot_timer", "boot_flip",
          "alt_avail", "alt_style", "alt_pick"]


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2141-")
    project = os.path.join(scratch, "project")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD)}, f)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"coop_play": {"on": True}, "service_menu": {"on": TICKED}}, f)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "extract_input": CARD}}}, f)
    userbase = os.path.join(os.environ.get("APPDATA", ""), "Python")
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PYTHONUSERBASE": userbase,
                   "PAD_SPIKE3_KEYFILE": os.path.expanduser(r"~\.pad\spike3_padkeys.json")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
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
            api("ui.select_tab", "svcmenu")
            time.sleep(25)                                  # the card's program is read off its games volume
            got = page.locator("button", has_text="Got it")
            if got.count():
                got.first.click()
                time.sleep(1)
            page.screenshot(path=os.path.join(out, "%s_svcmenu.png" % prefix))
            page.locator("text=Prolonged Competition").first.scroll_into_view_if_needed()
            page.evaluate("""() => { const el = [...document.querySelectorAll('*')].find(e => e.childElementCount === 0
                && e.textContent.trim() === 'Boot Menu Via Flipper'); if (el) el.scrollIntoView({block: 'end'}); }""")
            time.sleep(1)
            page.screenshot(path=os.path.join(out, "%s_svcmenu_lower.png" % prefix))
            for line in page.locator("body").inner_text().splitlines():
                low = line.lower()
                if any(w in low for w in ("practice", "history", "boot", "style", "modes available", "video modes",
                                          "battle", "spike 3", "not on")):
                    print("svc:", line[:220], flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
