"""PAD-2490 proof shots: the Game history of another maker's machine (Network, Machine care and My machines) and its
Play statistics tab.

    python scripts/shot_pad2490.py <app tree> <out dir> <prefix> <maker> <game> <history folder or ->

<history folder>: a machine_history/<machine> folder a collect wrote; it is copied into scratch settings as the games of a
made-up machine. Writes <prefix>_history_<maker>.png, <prefix>_mymachines_<maker>.png and <prefix>_playstats_<maker>.png
(+ _rest, _timeline when there are games).
"""
import json
import os
import shutil
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

AT = "192.0.2.77"           # an address set aside for examples: no machine answers there
KEY = ["ssh-ed25519", "AAAAC3NzaC1lZDI1NTE5AAAAIPADshotPADshotPADshotPADshotPADshotPADshotPADs"]
MID = ("import sys; from pinball_decryptor.core import machine_backups as B, pad_ssh_key as K;"
       "K._save_machines(sys.argv[1], [K._entry({'address': sys.argv[1], 'host_key': sys.argv[2:4], "
       "'game': sys.argv[4]})]); print('MID', B.known()[0]['id'])")


def main():
    import subprocess
    tree, out, prefix, maker, game, hist = sys.argv[1:7]
    tree, out = os.path.abspath(tree), os.path.abspath(out)
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2490-")
    cfg = os.path.join(scratch, "cfg")
    os.makedirs(os.path.join(cfg, "pinball_decryptor"))
    env = {"PYTHONPATH": os.pathsep.join([tree, site.getusersitepackages()]), "PAD_SHOT_ONLINE": AT,
           "PAD_UI_CAPTURE": "1", "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1", "PAD_SPACE_KEEPER": "0",
           "PAD_DISK_GIVEBACK": "0"}
    got = subprocess.run([sys.executable, "-P", "-c", MID, AT, KEY[0], KEY[1], game], cwd=scratch,
                         env=dict(os.environ, APPDATA=cfg, XDG_CONFIG_HOME=cfg, **env), capture_output=True, text=True)
    assert "MID " in got.stdout, got.stdout + got.stderr[-1500:]
    mid = got.stdout.split("MID ")[1].strip()
    if hist != "-":
        store = os.path.join(cfg, "pinball_decryptor", "machine_history", mid)
        shutil.copytree(hist, store, ignore=shutil.ignore_patterns("play_stats.json", "index.json"))
    card = os.path.join(scratch, "card.img")
    open(card, "wb").close()
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False, "last_manufacturer": maker,
                   "machines": [{"id": "pad2490row01", "name": " ".join(game.split("_")).title(), "manufacturer": maker,
                                 "added": "", "card": card, "size": 0, "print": "", "sidx": "", "label": "",
                                 "official": False, "address": AT}]}, f)
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[
        sys.executable, "-P", "-m", "pinball_decryptor.webui.host"])
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    name = lambda n: os.path.join(out, "%s_%s_%s.png" % (prefix, n, maker))      # noqa: E731
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1400, "height": 980})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.hint.mymachines', '1');"
                                 " localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            api("ui.pick_manufacturer", maker)
            api("network.open_sub", "care")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_selector(".net-page", timeout=30000)
            api("network.set_address", AT)
            time.sleep(2.5)
            tip = page.get_by_role("button", name="Got it")
            if tip.count():
                tip.first.click()
            last = page.locator(".net-page .lbl", has_text="Settings, audits and high scores").first
            last.scroll_into_view_if_needed()
            time.sleep(.5)
            page.screenshot(path=name("history"))
            stats = page.locator(".net-page").get_by_role("button", name="Play statistics")
            if stats.count():
                stats.first.click()
                page.wait_for_selector(".ps-page", timeout=40000)
                deadline = time.time() + 40
                time.sleep(2)
                while (webui_shot.state(url).get("playstats") or {}).get("busy") and time.time() < deadline:
                    time.sleep(.3)
                time.sleep(1)
                page.screenshot(path=name("playstats"))
                page.evaluate("""() => { for (const e of document.querySelectorAll('*'))
                                       if (e.scrollHeight > e.clientHeight + 40 &&
                                           /auto|scroll/.test(getComputedStyle(e).overflowY)) e.scrollTop = 1e6 }""")
                time.sleep(.5)
                page.screenshot(path=name("playstats_rest"))
            if hist != "-":
                files = sorted(n for n in os.listdir(hist) if n.endswith(".rec"))
                api("playstats.open_game", files[-1])
                time.sleep(3)
                page.screenshot(path=name("timeline"))
                api("network.timeline_close")
            page.locator(".sx-mach-open").first.click()
            page.wait_for_selector("[aria-label='My machines']", timeout=20000)
            time.sleep(1)
            api("shellx.machines_remote", AT, True, "details")
            time.sleep(3)
            h = page.locator(".mach-h", has_text="Settings and scores")
            if h.count():
                h.first.scroll_into_view_if_needed()
                time.sleep(.5)
            page.screenshot(path=name("mymachines"))
            print("tabs:", "Play statistics" in page.content(), "page errors:", errors, rows)
            browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
