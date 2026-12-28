"""PAD-2603 proof shots: My machines' More menu on a Godzilla row, and its Plays and coins report.

    python scripts/shot_pad2603.py <repo to run> <out dir> <prefix> <Godzilla Pro card image> [motion]

The machine and its ten weeks of readings are made up; the names come from the card image.  *motion* also records the
report opening and changing its chart as ``<prefix>report-motion.gif``.
"""
import base64
import io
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

GZ = "192.168.1.71"
KEY = ["ssh-rsa", "AAAA0"]


def seed(cfg, now):
    """Ten weeks of a machine on location, read about once a day; the coin audits were reset once."""
    from pinball_decryptor.core import machine_audits as MA, machine_backups as MB
    from pinball_decryptor.plugins.stern import machine_audits as SA
    MB.config.SETTINGS_FILE = os.path.join(cfg, "settings.json")
    rnd = random.Random(2603)
    v = dict.fromkeys(["TOTAL BALLS PLAYED", "COINS THROUGH LEFT SLOT"], 0)

    def up(name, n):
        v[name] = v.get(name, 0) + n
    for day in range(70, -1, -1):
        stamp = now - day * MA.DAY
        weekend = time.localtime(stamp).tm_wday in (4, 5, 6)
        if day == 20:
            v["COINS THROUGH LEFT SLOT"] = v["COINS THROUGH RIGHT SLOT"] = 0
        for _ in range(rnd.randint(9, 16) if weekend else rnd.randint(1, 6)):
            balls, secs = rnd.choice((3, 3, 3, 4)), 0
            for _b in range(balls):
                t = rnd.randint(18, 110) + (70 - day) // 3
                secs += t
                up(rnd.choice(("LEFT DRAINS", "RIGHT DRAINS", "X", "X")), 1)
            up(SA._REGULAR, 1)
            up("TOTAL BALLS PLAYED", balls)
            up(SA._BALL_TIME, secs)
            up(SA._GAME_TIME, secs + 6 * balls)
            up(rnd.choice(("COINS THROUGH LEFT SLOT", "COINS THROUGH LEFT SLOT", "COINS THROUGH RIGHT SLOT")), 4)
            up("METER CLICKS", 4)
            up("TOTAL PAID CREDITS", 1)
            up("%d PLAYER GAMES" % rnd.choice((1, 1, 2, 2, 3, 4)), 1)
            up("LEFT FLIPPER USED", rnd.randint(60, 200))
            up("RIGHT FLIPPER USED", rnd.randint(60, 200))
            if rnd.random() < .12:
                up("REPLAY 1 AWARDS", 1)
            if rnd.random() < .3:
                up("TILTS WARNINGS", 1)
        MA.add(MB.machine_id(KEY, GZ), "godzilla_pro", {SA.key(k): n for k, n in v.items() if k != "X"}, stamp)


def gif(frames, path):
    from PIL import Image
    ims, waits = [], []
    for i, (t, raw) in enumerate(frames):
        im = Image.open(io.BytesIO(raw)).convert("RGB").crop((130, 15, 1270, 985))
        im = im.resize((im.width * 3 // 4, im.height * 3 // 4), Image.LANCZOS)
        ims.append(im.quantize(96, dither=Image.Dither.NONE))
        waits.append(max(20, int(1000 * ((frames[i + 1][0] if i + 1 < len(frames) else t + 1.5) - t))))
    ims[0].save(path, save_all=True, append_images=ims[1:], duration=waits, loop=0, optimize=True)


def main():
    repo, out_dir, prefix, card = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
    motion = "motion" in sys.argv[5:]
    sys.path.insert(0, repo)
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2603-")
    proc = None
    try:
        import site
        settings = os.path.join(scratch, "settings.json")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "machine_code_watch": False,
                       "machine_backup_auto": False, "machines": [
                           {"id": "pad2603row", "name": "Arcade Godzilla", "manufacturer": "stern", "added": "",
                            "card": card, "size": os.path.getsize(card), "print": "p0",
                            "sidx": "godzilla_pro-1_17_0.sidx", "label": "Godzilla Pro 1.17", "official": True,
                            "address": GZ, "project": ""}]}, f)
        remote = os.path.join(scratch, "cfg", "pinball_decryptor", "remote_access")
        os.makedirs(remote)
        with open(os.path.join(remote, "machines.json"), "w", encoding="utf-8") as f:
            json.dump({"current": GZ, "machines": [{"address": GZ, "game": "godzilla_pro", "host_key": KEY,
                                                    "build": "godzilla_pro-1_17_0.sidx", "announces": True}]}, f)
        if os.path.exists(os.path.join(repo, "pinball_decryptor", "core", "machine_audits.py")):
            seed(os.path.join(scratch, "cfg", "pinball_decryptor"), time.time())
        proc, url = webui_shot.start_server(
            settings, scratch, extra_env={"PYTHONPATH": os.pathsep.join([repo, site.getusersitepackages()]),
                                          "PAD_SHOT_ONLINE": GZ},
            app_cmd=[sys.executable, "-P", "-m", "pinball_decryptor.webui.host"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1400, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url + (("&" if "?" in url else "?") + "motion=1" if motion else ""))
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_timeout(1500)
            page.locator(".sx-mach-open").first.click()
            page.wait_for_selector("[aria-label='My machines']", timeout=20000)
            page.wait_for_timeout(4000)
            page.locator("[data-addr='%s'] .mach-row button" % GZ).last.click()
            page.wait_for_timeout(800)
            page.screenshot(path=os.path.join(out_dir, prefix + "my-machines.png"))
            item = page.get_by_text("Plays and coins report")
            if item.count():
                frames, cdp = [], page.context.new_cdp_session(page)

                def got(e):
                    frames.append((e["metadata"]["timestamp"], base64.b64decode(e["data"])))
                    cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})
                cdp.on("Page.screencastFrame", got)

                def record(secs):
                    if motion:
                        page.wait_for_timeout(int(secs * 1000))
                if motion:
                    cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92})
                    page.wait_for_timeout(300)
                item.first.click()
                record(3)
                page.wait_for_selector(".mrep-tile", timeout=20000)
                page.wait_for_timeout(200 if motion else 2500)
                if motion:
                    page.locator(".mrep-tile").nth(2).click()
                    record(2.5)
                    page.locator(".mrep-tile").nth(1).click()
                    record(2.5)
                    cdp.send("Page.stopScreencast")
                    gif(frames, os.path.join(out_dir, prefix + "report-motion.gif"))
                    page.locator(".mrep-tile").nth(0).click()
                    page.wait_for_timeout(1500)
                page.mouse.move(5, 990)
                page.wait_for_timeout(500)
                page.screenshot(path=os.path.join(out_dir, prefix + "report.png"))
                page.locator(".mrep .bd").evaluate("e => e.scrollTop = 560")
                page.wait_for_timeout(500)
                page.screenshot(path=os.path.join(out_dir, prefix + "report-counts.png"))
            print("page errors:", errors)
            browser.close()
    finally:
        if proc is not None:
            proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
