"""PAD-2628 proof shots: the Plays and coins report of a machine of each maker, from My machines.

    python scripts/shot_pad2628.py <repo to run> <out dir> <prefix> <Fallout LE card image> <folder of backup tars>

The folder has ``<maker>-<game>.tar`` per maker: a settings backup's tar, for the names.  The machines and their ten weeks of
readings are made up.  A repo without the report for a maker only gets the More menu shot.
"""
import json
import os
import random
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

#: maker, the game as the machine says it, its row's release name, the row's name
ROWS = [("stern", "fallout_le", "fallout_le-0_83_0.sidx", "Arcade Fallout", "spike3"),
        ("jjp", "GunsNRoses", "GunsNRoses-v01.24", "Arcade Guns N' Roses", "jjp"),
        ("pb", "queen", "queen-1.0", "Arcade Queen", "pb"), ("bof", "dune", "dune-2025.06.01", "Arcade Dune", "bof"),
        ("spooky", "legends_of_tera", "legends_of_tera-1.0", "Arcade Looney Tunes", "spooky"),
        ("ap", "houdini", "houdini-1.0", "Arcade Houdini", "ap"),
        ("dp", "tbl", "tbl-1.0", "Arcade Lebowski", "dp")]


def address(i):
    return "192.168.1.%d" % (71 + i)


def key(i):
    return ["ssh-rsa", "AAAA%d" % i]


def seed(cfg, now, card, tars):
    from pinball_decryptor.core import machine_audits as MA, machine_backups as MB
    MB.config.SETTINGS_FILE = os.path.join(cfg, "settings.json")
    for i, (mfr, game, _sidx, _name, shot) in enumerate(ROWS):
        read = MA.maker(mfr)
        if shot == "spike3":
            MA._learned(read.card_tables(card))
        with open(os.path.join(tars, "%s-%s.tar" % (mfr, game)), "rb") as f:
            raw = f.read()
        if hasattr(read, "tar_tables"):
            MA._learned(read.tar_tables(raw, game))
        (title, end), = read.read_tar(raw, game).items()
        plays = max(1, read.report(end, None if shot != "spike3" else MA.names(title))["plays"])
        rnd, v, games = random.Random(2628 + i), {}, 0
        for day in range(70, -1, -1):
            stamp = now - day * MA.DAY
            weekend = time.localtime(stamp).tm_wday in (4, 5, 6)
            n = rnd.randint(9, 16) if weekend else rnd.randint(1, 6)
            games += n
            for k, total in end.items():
                v[k] = v.get(k, 0) + max(0, round(total / plays * n * rnd.uniform(.8, 1.25)))
            MA.add(MB.machine_id(key(i), address(i)), title, v, stamp)


def main():
    repo, out_dir, prefix, card, tars = os.path.abspath(sys.argv[1]), *sys.argv[2:6]
    only = sys.argv[6:]
    sys.path.insert(0, repo)
    os.makedirs(out_dir, exist_ok=True)
    scratch, proc = tempfile.mkdtemp(prefix="pad2628-"), None
    try:
        import site

        def image(mfr, game):                           # a stand-in file, so no row says its file is gone
            if mfr == "stern":
                return card
            path = os.path.join(scratch, game + {"jjp": ".iso", "bof": ".fun", "dp": ".img"}.get(mfr, ".pkg"))
            with open(path, "wb") as f:
                f.write(b"x" * 4096)
            return path
        settings = os.path.join(scratch, "settings.json")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "machine_code_watch": False,
                       "machine_backup_auto": False, "machines": [
                           {"id": "row%d" % i, "name": name, "manufacturer": mfr, "added": "", "card": image(mfr, game),
                            "size": os.path.getsize(card) if mfr == "stern" else 4096,
                            "print": "p%d" % i, "sidx": sidx, "label": name[7:], "official": True,
                            "address": address(i), "project": ""}
                           for i, (mfr, game, sidx, name, _shot) in enumerate(ROWS)]}, f)
        cfg = os.path.join(scratch, "cfg", "pinball_decryptor")
        os.makedirs(os.path.join(cfg, "remote_access"))
        with open(os.path.join(cfg, "remote_access", "machines.json"), "w", encoding="utf-8") as f:
            json.dump({"current": address(0), "machines": [
                {"address": address(i), "game": r[1], "host_key": key(i), "build": "", "announces": True}
                for i, r in enumerate(ROWS)]}, f)
        if os.path.exists(os.path.join(repo, "pinball_decryptor", "core", "audit_files.py")):
            seed(cfg, time.time(), card, tars)
        proc, url = webui_shot.start_server(
            settings, scratch, extra_env={"PYTHONPATH": os.pathsep.join([repo, site.getusersitepackages()]),
                                          "PAD_SHOT_ONLINE": address(0)},
            app_cmd=[sys.executable, "-P", "-m", "pinball_decryptor.webui.host"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1400, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_timeout(1500)
            page.locator(".sx-mach-open").first.click()
            page.wait_for_selector("[aria-label='My machines']", timeout=20000)
            page.wait_for_timeout(3000)
            for i, (_mfr, _game, _sidx, name, shot) in enumerate(ROWS):
                if only and shot not in only:
                    continue
                page.locator("[data-addr='%s'] .mach-row button" % address(i)).last.click(timeout=8000)
                page.wait_for_timeout(600)
                if shot == "jjp":
                    page.screenshot(path=os.path.join(out_dir, prefix + "my-machines.png"))
                item = page.get_by_text("Plays and coins report")
                print(name, "offered" if item.count() else "not offered")
                if not item.count():
                    page.keyboard.press("Escape")
                    continue
                item.first.click()
                page.wait_for_selector(".mrep-tile", timeout=8000)
                page.wait_for_timeout(1500)
                page.mouse.move(5, 990)
                page.wait_for_timeout(300)
                page.screenshot(path=os.path.join(out_dir, "%sreport-%s.png" % (prefix, shot)))
                page.locator(".mrep").get_by_role("button", name="Close").last.click()
                page.wait_for_timeout(600)
            print("page errors:", errors)
            browser.close()
    finally:
        if proc is not None:
            proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
