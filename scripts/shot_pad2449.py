"""PAD-2449 proof shots: My machines with newer code out for a machine of each Pinball Brothers game.

    python scripts/shot_pad2449.py <repo to run> <out dir> <prefix> [get]

Pinball Brothers' help desk is a stub on 127.0.0.1 (``PAD_CODE_WATCH_URL``) laid out like the real one, and the update
files are made up.  *get* also gets Alien's update and shoots the finished download.  Shares PAD-2443's server.
"""
import http.server
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import shot_pad2443 as base  # noqa: E402
import webui_shot  # noqa: E402

LIST = ('<a href="/support/solutions/articles/1-alien" class="c-link">Alien - Delta Game UPDATE  4.1.4</a>\n'
        '<a href="/support/solutions/articles/2-abba" class="c-link">ABBA - Game Update 1.4.5</a>\n'
        '<a href="/support/solutions/articles/3-queen" class="c-link">Queen - Delta Game Update 2.1G (Hotfix)</a>\n'
        '<span>PREDATOR - Game update 1.0.2</span>'
        '<a href="{b}pbpp_predator_game_1_0_2.upd">file</a>\n')
ARTICLES = {
    "1-alien": '<p>BEFORE INSTALLING 4.1.4 GAME UPDATE BE SURE YOU HAVE 4.1.2 GAME CODE INSTALLED</p>'
               '<p>Note: topper/flashers require firmware version 0.72 or greater</p>'
               '<a href="{b}pbap414.upd">pbap414.upd</a>',
    "2-abba": '<p>Update requires Version 1.4.1</p><a href="{b}pbap145.upd">pbap145.upd</a>',
    "3-queen": '<p>SOFTWARE 2.04 MUST BE INSTALLED PRIOR</p><a href="{b}pbq0210G.upd">pbq0210G.upd</a>',
}
#: id, name, file, release key as PAD kept it before it read these names, with a project
ROWS = (("alien", "Alien", "pbap412.upd", "alien-", True),
        ("abba", "ABBA", "pbap141.upd", "abba-", False),
        ("queen", "Queen", "pbq0204.upd", "queen-", False),
        ("predator", "Predator", "pbpp_predator_game_1_0.upd", "predator-1.0", True))


def upd(game, size):
    """A made-up update that holds only what changed."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=1) as tar:
        for name, data in (("./game/%s/code/readme.txt" % game, b"made up\n"),
                           ("./game/%s/assets/clip.bin" % game, os.urandom(size))):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class HelpDesk(base.Stern):
    def _page(self):
        b = "http://127.0.0.1:%d/file/" % self.server.server_address[1]
        return ARTICLES.get(self.path.rsplit("/", 1)[-1], LIST).replace("{b}", b).encode()


def main():
    repo, out_dir, prefix = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    sys.path.insert(0, repo)
    base.FILES["pbap414.upd"] = upd("alien", 24 << 20)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), HelpDesk)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url0 = "http://127.0.0.1:%d/" % srv.server_address[1]
    scratch = tempfile.mkdtemp(prefix="pad2449-")
    proc = None
    try:
        import site
        cards = os.path.join(scratch, "Pinball files")
        os.makedirs(cards)
        rows = []
        for rid, name, fname, sidx, has in ROWS:
            card = os.path.join(cards, fname)
            with open(card, "wb") as f:
                f.write(b"\0" * 4096)
            proj = os.path.join(scratch, name + " mods") if has else ""
            if proj:
                os.makedirs(proj)
            rows.append({"id": "pad2449" + rid, "name": name, "manufacturer": "pb", "added": "", "card": card,
                         "size": 4096, "print": "p" + rid, "sidx": sidx, "label": name, "official": False,
                         "address": "", "project": proj})
        settings = os.path.join(scratch, "settings.json")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"disclaimer_accepted": True, "last_manufacturer": "pb", "machines": rows,
                       "machine_code_watch": True, "stern_download_dir": cards}, f)
        proc, url = webui_shot.start_server(
            settings, scratch,
            extra_env={"PYTHONPATH": os.pathsep.join([repo, site.getusersitepackages()]),
                       "PAD_CODE_WATCH_URL": url0 + "help-desk/"},
            app_cmd=[sys.executable, "-P", "-m", "pinball_decryptor.webui.host"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1400, "height": 1180})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_timeout(1500)
            page.locator(".sx-mach-open").first.click()
            page.wait_for_selector("[aria-label='My machines']", timeout=20000)
            webui_shot.api(url, "shellx.machines_set_watch", True)
            page.wait_for_timeout(4000)
            ms = webui_shot.state(url)["shellx"]["machines"]
            print([(r["name"], r["build"], r["newer"], r.get("can_get")) for r in ms["rows"]])
            page.mouse.move(5, 1170)
            page.wait_for_timeout(1000)
            base.clear_toasts(page)
            page.screenshot(path=os.path.join(out_dir, prefix + "my_machines.png"))
            if "get" in sys.argv[4:]:
                page.locator(".mach-row", has_text="Alien").first.locator(".mach-get").click()
                ok = page.get_by_role("button", name="Choose this folder")
                ok.wait_for(timeout=10000)
                ok.click()
                page.wait_for_selector(".mach-getting.done, .mach-getting.failed", timeout=60000)
                page.wait_for_timeout(800)
                base.clear_toasts(page)
                page.mouse.move(5, 1170)
                page.wait_for_timeout(600)
                page.screenshot(path=os.path.join(out_dir, prefix + "download.png"))
            browser.close()
    finally:
        if proc is not None:
            proc.terminate()
        srv.shutdown()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
