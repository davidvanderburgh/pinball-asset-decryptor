"""PAD-2215 proof shots of a Godzilla row on My machines with Stern's 1.17 waiting on the machine (the PAD-2208 rig:
the machine's card attached READ-ONLY in WSL behind a stand-in machine on 127.0.0.1).

    python scripts/shot_pad2215.py <repo to run> <out dir> <prefix> <machine's card (WSL path)> <row's card (Windows path)> read|restart

``read``: the row's card file is another one than the machine runs (eyeamred2u: a single Godzilla image on the row,
a multi-boot card on the machine), with no project.  The card is read from Onboard Image Information and the row
shot with the pointer on its Update to, if there is one: ``<prefix>my_machines_row.png``.
``restart``: the row's card is the machine's multi-boot card and the update it was seen holding is saved on the row,
as after a card read and a restart; nothing is read: ``<prefix>my_machines_restart.png``.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2208  # noqa: E402,F401 - the stand-in's file transfer and script uploads

P = shot_pad2208.P
webui_shot = P.webui_shot


def main():
    repo, out_dir, prefix, img, card, mode = sys.argv[1:7]
    repo = os.path.abspath(repo)
    os.makedirs(out_dir, exist_ok=True)
    loop = P.attach(img)
    st = P.StandIn(loop)
    scratch = tempfile.mkdtemp(prefix="pad2215-")
    proc = None
    try:
        import site
        pypath = os.pathsep.join([repo, site.getusersitepackages()])
        cfg = os.path.join(scratch, "cfg")
        os.makedirs(os.path.join(cfg, "pinball_decryptor"), exist_ok=True)
        env = dict(os.environ, APPDATA=cfg, XDG_CONFIG_HOME=cfg, PYTHONPATH=pypath)
        seed = subprocess.run([sys.executable, "-c", P.SEED, "127.0.0.1", str(st.port), P.NAME], env=env, cwd=repo,
                              capture_output=True, text=True, timeout=120)
        assert "SEED" in seed.stdout, seed.stdout + seed.stderr[-2000:]
        addr = seed.stdout.split("SEED", 1)[1].strip()
        row = {"id": "pad2215row01", "name": P.NAME, "manufacturer": "stern", "added": "",
               "card": card, "size": os.path.getsize(card), "print": "",
               "sidx": "godzilla_le-1_16_0.sidx", "label": "Godzilla LE 1.16", "official": False,
               "address": addr}
        if mode == "restart":
            row["waiting"] = {"build": [1, 17, 0], "game": "godzilla_le", "multi": True, "seen": "2026-12-18"}
        settings = os.path.join(scratch, "settings.json")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "machines": [row]}, f)
        proc, url = webui_shot.start_server(settings, scratch, extra_env={"PYTHONPATH": pypath, "PAD_SHOT_ONLINE": addr},
                                             # -P: the repo named runs, not the one the server starts in
                                             app_cmd=[sys.executable, "-P", "-m", "pinball_decryptor.webui.host"])
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 900})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_timeout(1500)
            page.locator(".sx-mach-open").first.click()
            page.wait_for_selector("[aria-label='My machines']", timeout=20000)
            page.wait_for_timeout(2500)
            if mode == "read":
                page.locator(".mach-boot-btn").first.click()
                sv = {}
                t0 = time.time()
                while time.time() - t0 < 180:
                    page.wait_for_timeout(1000)
                    sv = webui_shot.state(url)["shellx"].get("msurvey") or {}
                    if addr in (sv.get("views") or {}) or (sv.get("notes") or {}).get(addr):
                        break
                v = (sv.get("views") or {}).get(addr) or {}
                print("card read:", v.get("summary"), "| kind", v.get("kind"), "| update", v.get("stern_update"),
                      "| note", (sv.get("notes") or {}).get(addr), flush=True)
                webui_shot.api(url, "shellx.machines_remote", addr, False)
            page.mouse.move(5, 590)         # off the buttons: no tooltip over the row
            page.wait_for_timeout(2500)
            rows = webui_shot.state(url)["shellx"]["machines"]["rows"]
            print("rows:", [(r.get("name"), r.get("newer"), r.get("multi"), r.get("card_mismatch"),
                             r.get("update_why"), r.get("waiting")) for r in rows], flush=True)
            upd = page.locator("button:has-text('Update to')")
            if upd.count():
                upd.first.hover(force=True)
                page.wait_for_timeout(1500)
            page.screenshot(path=os.path.join(out_dir, prefix + "my_machines_%s.png" % (
                "row" if mode == "read" else "restart")))
            if mode == "read":
                with open(settings, encoding="utf-8") as f:
                    print("saved waiting:", [m.get("waiting") for m in json.load(f).get("machines", [])], flush=True)
            browser.close()
    finally:
        if proc is not None:
            proc.terminate()
        st.stop()
        P.detach(loop)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
