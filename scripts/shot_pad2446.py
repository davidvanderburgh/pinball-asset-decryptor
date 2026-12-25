"""PAD-2446 proof shots: My machines with newer code out for a machine of every maker that offers a file, and a real
Spike 1 card added.

    python scripts/shot_pad2446.py <repo to run> <out dir> <prefix> [spike1=<card.iso>] [motion]

Every maker's page is one stub on 127.0.0.1 (``PAD_CODE_WATCH_URL``), written with each maker's own way of linking, and
the files are made up and served slowly.  *spike1* adds that card through the app (its answer is a shot of its own);
*motion* records a Get as ``<prefix>download-motion.gif``.  Shares PAD-2443's server and recorder.
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import http.server  # noqa: E402

import shot_pad2443 as base  # noqa: E402
import webui_shot  # noqa: E402

PAGE = """
<a href="{b}sonic/Sonic-v00.970.iso">US</a>
<a href="{b}BOF_DUNE_20261117.zip?rlkey=x&amp;dl=0">Dune</a>
<a href="{b}tank-gamecode_26.07.27B.pkg">Tank</a>
<a href="{b}tbl/software/1.15/QJESxt9k/TBL-v1.15.zip">TBL</a>
<h2>{tcm}</h2><a href="{b}tcm-1_21.pkg">code</a>
<h2>End</h2>
<p>Attack from Mars</p><p>v1.0.0</p><p>.7z, 1.7 GB</p><a href="{b}coinop/attack-from-mars/update/latest">Download</a>
"""

#: id, name, maker, file, release key, words of the build, with a project
ROWS = (
    ("jjp", "Sonic", "jjp", "Sonic-v00.951.iso", "Sonic-v00.951", True),
    ("bof", "Dune", "bof", "dune.fun", "dune-2026.05.13", True),
    ("cgc", "Attack from Mars", "cgc", "AttackFromMars090Installer.img", "afm_remake-0.9.0", False),
    ("spooky", "Chainsaw", "spooky", "tcm-1_19.pkg", "texas_chainsaw-1.19", False),
    ("ap", "Tank Force", "ap", "tank-gamecode_25.08.28.pkg", "galactic_tank_force-25.8.28.0", False),
    ("dp", "The Dude", "dp", "TBL-v1.10.zip", "tbl-1.10", False),
)


TCM = "Texas Chainsaw Massacre"


def iso(vol, size):
    """An ISO 9660 image that carries the volume ID *vol* and nothing else."""
    pvd = bytearray(2048)
    pvd[0], pvd[1:6] = 1, b"CD001"
    pvd[40:72] = vol.encode().ljust(32)
    return b"\0" * 32768 + bytes(pvd) + os.urandom(1 << 20) * (size >> 20)


class Makers(base.Stern):
    def _page(self):
        b = "http://127.0.0.1:%d/file/" % self.server.server_address[1]
        if "sd-cards" in self.path:
            return ('<a data-url="%sprimus-1_04_0.iso.zip" href="#">x</a>' % b).encode()
        return PAGE.format(b=b, tcm=TCM).encode()


def main():
    repo, out_dir, prefix = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    opts = sys.argv[4:]
    spike1 = next((o.split("=", 1)[1] for o in opts if o.startswith("spike1=")), "")
    os.makedirs(out_dir, exist_ok=True)
    base.FILES["Sonic-v00.970.iso"] = iso("Sonic-v00.970", 96 << 20)
    sys.path.insert(0, repo)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Makers)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url0 = "http://127.0.0.1:%d/" % srv.server_address[1]
    scratch = tempfile.mkdtemp(prefix="pad2446-")
    proc = None
    try:
        import site
        cards = os.path.join(scratch, "Pinball files")
        os.makedirs(cards)
        rows = []
        for rid, name, mfr, fname, sidx, has in ROWS:
            card = os.path.join(cards, fname)
            with open(card, "wb") as f:
                f.write(b"\0" * 4096)
            proj = os.path.join(scratch, name + " mods") if has else ""
            if proj:
                os.makedirs(proj)
            rows.append({"id": "pad2446" + rid, "name": name, "manufacturer": mfr, "added": "", "card": card,
                         "size": 4096, "print": "p" + rid, "sidx": sidx,
                         "label": name, "official": True, "address": "", "project": proj})
        settings = os.path.join(scratch, "settings.json")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp", "machines": rows,
                       "machine_code_watch": True, "stern_download_dir": cards}, f)
        proc, url = webui_shot.start_server(
            settings, scratch,
            extra_env={"PYTHONPATH": os.pathsep.join([repo, site.getusersitepackages()]),
                       "PAD_CODE_WATCH_URL": url0 + "game-code/", "PAD_STERN_CARDS_URL": url0 + "sd-cards/"},
            app_cmd=[sys.executable, "-P", "-m", "pinball_decryptor.webui.host"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 1180})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_timeout(1500)
            page.locator(".sx-mach-open").first.click()
            page.wait_for_selector("[aria-label='My machines']", timeout=20000)
            webui_shot.api(url, "shellx.machines_set_watch", True)
            page.wait_for_timeout(5000)
            ms = webui_shot.state(url)["shellx"]["machines"]
            print([(r["name"], r["build"], r["newer"], r.get("can_get")) for r in ms["rows"]])
            page.mouse.move(5, 1170)
            page.wait_for_timeout(1000)
            base.clear_toasts(page)
            page.screenshot(path=os.path.join(out_dir, prefix + "my_machines.png"))
            if spike1:
                threading.Thread(target=webui_shot.api, args=(url, "shellx.machines_add", spike1, "Primus"),
                                 daemon=True).start()
                page.wait_for_timeout(9000)
                base.clear_toasts(page)
                row = page.locator(".mach-row", has_text="Primus")
                if row.count():
                    row.last.scroll_into_view_if_needed()
                    page.wait_for_timeout(500)
                page.screenshot(path=os.path.join(out_dir, prefix + "spike1.png"))
            if "motion" in opts:
                base.shoot_motion(page, out_dir, prefix, start=page.locator(
                    ".mach-row", has_text="Sonic").first.get_by_role("button", name="Update to"))
            browser.close()
    finally:
        if proc is not None:
            proc.terminate()
        srv.shutdown()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
