"""PAD-2736's pictures: the Network tab on a Stern Spike 1 game and on Pedretti's Arabian Nights.

    python scripts/shot_pad2736.py <repo> <out-dir> <before|after> <spike 1 card> <Arabian Nights project>

The card's name alone is used. The server of the phone page listens on this PC only while the pictures are made."""
import json
import os
import re
import shutil
import site
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import webui_shot                                              # noqa: E402

PLAYERS = (("Ann", 2), ("Bob", -2), ("Mia", 0))


def post(port, path, doc, key=""):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), json.dumps(doc).encode(),
                                 {"Content-Type": "application/json", "X-PAD-Key": key, "X-PAD-Names": "plain", "X-PAD-Levels": "1"})
    return urllib.request.urlopen(req, timeout=10).read()


def main():
    from playwright.sync_api import sync_playwright
    from pinball_decryptor.core import extract_source
    sys.stdout.reconfigure(errors="replace")
    repo, out, prefix, card, totan = sys.argv[1:]
    repo = os.path.abspath(repo)
    for maker, title in (("stern", "Ghostbusters LE/Premium 1.17"), ("pedretti", "Tales of the Arabian Nights")):
        name = "spike1" if maker == "stern" else maker
        scratch = tempfile.mkdtemp(prefix="PAD-2736-")
        settings, proj = os.path.join(scratch, "in.json"), os.path.join(scratch, title.split(" LE")[0].replace("Tales of the ", ""))
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False, "last_manufacturer": maker}, f)
        os.makedirs(proj)
        if maker == "stern":
            extract_source.write_extract_source(proj, card)
        else:
            shutil.copytree(totan, proj, dirs_exist_ok=True)
        proc, url = webui_shot.start_server(
            settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
            extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                       "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
        ask = lambda m, *a: webui_shot.api(url, m, *a)                                                  # noqa: E731
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(channel="msedge")
                app = browser.new_page(viewport={"width": 1280, "height": 1500})
                app.on("pageerror", lambda e: print("APP ERROR", e, flush=True))
                app.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.colorbar.open', '0');"
                                    " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
                app.goto(url)
                app.wait_for_function("window.__padReady === true", timeout=60000)
                ask("ui.pick_manufacturer", maker)
                time.sleep(1)
                if maker == "stern":
                    ask("ui.set_era", "spike1")
                ask("ui.set", "extract", "output", proj)
                ask("ui.set", "write", "assets", proj)
                time.sleep(3)
                there = maker == "stern" or prefix == "after"          # Pedretti had no Network tab before
                ask("ui.select_tab", "network" if there else "modes")
                if there:
                    ask("network.open_sub", "phone")
                time.sleep(1)
                if prefix == "after":
                    ask("network.phone_set", True)
                    link = ""
                    for _ in range(100):
                        link = webui_shot.state(url)["network"]["phone"]["link"]
                        if link:
                            break
                        time.sleep(0.1)
                    port, key = int(re.search(r":(\d+)/", link).group(1)), link.split("#k=")[1]
                    ask("network.phone_scores")
                    for who, _level in PLAYERS:
                        ask("network.player_add", who)
                    for one in webui_shot.state(url)["network"]["players"]:
                        ask("network.player_level", one["id"], dict(PLAYERS)[one["name"]])
                    for event, player, scores in (("game_start", 1, (0, 0)), ("player_change", 2, (1_345_670, 84_200))):
                        post(port, "/scores", dict(source="PAD score feed", v=1, game=title, game_number=7, players=2,
                                                   player=player, ball=1, scores=list(scores), event=event))
                        post(port, "/p/names", {"names": ["Ann", "Bob"]}, key)
                time.sleep(2)
                app.screenshot(path=os.path.join(out, "%s_phone-page-%s.png" % (prefix, name)))
                if there:
                    ask("network.open_sub", "feed")
                time.sleep(2)
                app.screenshot(path=os.path.join(out, "%s_score-feed-%s.png" % (prefix, name)))
                browser.close()
        finally:
            proc.kill()
            time.sleep(0.5)
            shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
