"""PAD-2553 proof shots: My machines with newer Stern code out for a Godzilla row (with a project) and a Deadpool row.

    python scripts/shot_pad2553.py <repo to run> <out dir> <prefix> [ready] [more]

*ready* seeds what a night leaves behind (Overnight updates on, the Godzilla card built, two things left out, last
night's note) as the runner itself writes it; *more* also shoots the row's More menu and the list of what was left
out.  Stern's pages are PAD-2443's stub on 127.0.0.1.
"""
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2443 as base  # noqa: E402
import webui_shot  # noqa: E402

LEFT = ["2 of your 14 sounds: 1.17 has no sound with that name (idx0412, idx0977)",
        "The custom mode \"Meltdown\": it was made for 1.16 and has to be added again on 1.17"]


def main():
    repo, out_dir, prefix = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    opts = sys.argv[4:]
    os.makedirs(out_dir, exist_ok=True)
    base._build()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), base.Stern)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url0 = "http://127.0.0.1:%d/" % srv.server_address[1]
    scratch = tempfile.mkdtemp(prefix="pad2553-")
    proc = None
    try:
        import site
        cards = os.path.join(scratch, "Pinball cards")
        os.makedirs(cards)
        rows = []
        for i, (name, stem, label, proj) in enumerate((
                ("Basement Godzilla", "godzilla_le-1_16_0", "Godzilla LE 1.16", "Godzilla Heisei"),
                ("Deadpool", "deadpool_le-1_15_0", "Deadpool LE 1.15", "Deadpool mods"))):
            card = os.path.join(cards, stem + ".Release.8G.sdcard.raw")
            folder = os.path.join(scratch, proj)
            os.makedirs(folder)
            with open(card, "wb") as f:
                f.write(b"\0" * 4096)
            rows.append({"id": "pad2553row%d" % i, "name": name, "manufacturer": "stern", "added": "", "card": card,
                         "size": 7861174272, "print": "p%d" % i, "sidx": stem + ".sidx", "label": label,
                         "official": True, "address": "", "project": folder})
        conf = {"disclaimer_accepted": True, "last_manufacturer": "stern", "machines": rows,
                "machine_code_watch": True, "stern_download_dir": cards}
        if "ready" in opts:
            built = os.path.join(scratch, "Godzilla Heisei (Godzilla LE 1.17).raw")
            with open(built, "wb") as f:
                f.write(b"\0" * 4096)
            raw = os.path.join(cards, "godzilla_le-1_17_0.Release.8G.sdcard.raw")
            new = os.path.join(scratch, "Godzilla Heisei (Godzilla LE 1.17)")
            os.makedirs(new)
            conf["overnight_updates"] = True
            when = time.time() - 5 * 3600
            rows[0]["ready"] = {"build": built, "workspaces": [new], "raw": raw, "words": "1.17", "when": when,
                                "left": LEFT, "multi": False}
            night_file = os.path.join(scratch, "cfg", "pinball_decryptor", "overnight.json")
            os.makedirs(os.path.dirname(night_file))
            with open(night_file, "w", encoding="utf-8") as f:
                json.dump({"tried": {rows[1]["id"]: {
                    "words": "1.16", "state": "failed", "tries": 1, "when": when, "night": "", "made": [],
                    "partial": [], "name": "Deadpool", "note": "Stern's site didn't answer."}}}, f)
        settings = os.path.join(scratch, "settings.json")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump(conf, f)
        proc, url = webui_shot.start_server(
            settings, scratch,
            extra_env={"PYTHONPATH": os.pathsep.join([repo, site.getusersitepackages()]), "PAD_NO_NOTICES": "1",
                       "PAD_CODE_WATCH_URL": url0 + "game-code/", "PAD_STERN_CARDS_URL": url0 + "sd-cards/"},
            app_cmd=[sys.executable, "-P", "-m", "pinball_decryptor.webui.host"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 1040})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_timeout(1500)
            page.locator(".sx-mach-open").first.click()
            page.wait_for_selector("[aria-label='My machines']", timeout=20000)
            webui_shot.api(url, "shellx.machines_set_watch", True)
            page.wait_for_timeout(5000)
            ms = webui_shot.state(url)["shellx"]["machines"]
            print([(r["name"], r["build"], r["newer"], r.get("ready")) for r in ms["rows"]])
            page.mouse.move(5, 1030)
            page.wait_for_timeout(1000)
            base.clear_toasts(page)
            page.screenshot(path=os.path.join(out_dir, prefix + "my_machines.png"))
            if "more" in opts:
                page.locator(".mach-row", has_text="Basement").first.get_by_role("button", name="More").click()
                page.wait_for_timeout(700)
                page.screenshot(path=os.path.join(out_dir, prefix + "row_menu.png"))
                left = page.get_by_text("What was left out")
                if left.count():
                    left.first.click()
                    page.wait_for_timeout(900)
                    page.screenshot(path=os.path.join(out_dir, prefix + "left_out.png"))
            browser.close()
    finally:
        if proc is not None:
            proc.terminate()
        srv.shutdown()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
