"""PAD-2716 proof shots: the service log of My machines, its reminder on the row and the phone alert's tick.

    python scripts/shot_pad2716.py <repo to run> <out dir> <prefix> <Godzilla Pro card image> [motion]

The machines and the ten weeks of readings are made up (scripts/shot_pad2603.py's).  On a repo without the service log
it takes the two screens the change touches.  *motion* only records a job being logged, as
``<prefix>service-log-motion.gif``.
"""
import base64
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2603  # noqa: E402
import webui_shot  # noqa: E402

GZ, KEY = shot_pad2603.GZ, shot_pad2603.KEY


def main():
    repo, out_dir, prefix, card = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
    motion = "motion" in sys.argv[5:]
    sys.path.insert(0, repo)
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2716-")
    proc = None
    try:
        import site
        settings = os.path.join(scratch, "settings.json")
        row = {"manufacturer": "stern", "added": "", "card": card, "size": os.path.getsize(card), "print": "p0",
               "sidx": "godzilla_pro-1_17_0.sidx", "label": "Godzilla Pro 1.17", "official": True, "project": ""}
        cfg = os.path.join(scratch, "cfg", "pinball_decryptor")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "machine_code_watch": False,
                       "machine_backup_auto": False, "machines": [
                           dict(row, id="pad2716row", name="Arcade Godzilla", address=GZ)]}, f)
        remote = os.path.join(cfg, "remote_access")
        os.makedirs(remote)
        with open(os.path.join(remote, "machines.json"), "w", encoding="utf-8") as f:
            json.dump({"current": GZ, "machines": [{"address": GZ, "game": "godzilla_pro", "host_key": KEY,
                                                    "build": "godzilla_pro-1_17_0.sidx", "announces": True}]}, f)
        with open(os.path.join(cfg, "power.json"), "w", encoding="utf-8") as f:
            json.dump({"machines": {"own:pad2716twilight": {"name": "Twilight Zone", "plug": None, "rules": [], "done": 0,
                                                            "who": None}}}, f)
        with open(os.path.join(cfg, "phone_alerts.json"), "w", encoding="utf-8") as f:
            json.dump({"on": True, "topic": "pad-pr2f-pr3f-pr4f-pr5f"}, f)
        shot_pad2603.seed(cfg, time.time())
        proc, url = webui_shot.start_server(
            settings, scratch, extra_env={"PYTHONPATH": os.pathsep.join([repo, site.getusersitepackages()]),
                                          "PAD_SHOT_ONLINE": GZ, "PAD_NO_NOTICES": "1"},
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
            page.wait_for_timeout(1000)

            def shot(name):
                page.mouse.move(5, 990)
                page.wait_for_timeout(500)
                page.screenshot(path=os.path.join(out_dir, prefix + name + ".png"))

            def machines():
                page.locator(".sx-mach-open").first.click()
                page.wait_for_selector("[aria-label='My machines']", timeout=20000)
                page.wait_for_selector("[data-addr='%s'] .mach-row" % GZ, timeout=20000)
                page.wait_for_timeout(2500)

            def more():
                page.locator("[data-addr='%s'] .mach-row button" % GZ).last.click()
                page.wait_for_timeout(600)
            machines()
            if motion:
                more()
                record(page, os.path.join(out_dir, prefix + "service-log-motion.gif"))
                return
            if os.path.exists(os.path.join(repo, "pinball_decryptor", "core", "service_log.py")):
                walk(page, shot, more)
            more()
            shot("my-machines")
            page.keyboard.press("Escape")
            page.wait_for_timeout(400)
            webui_shot.api(url, "shellx.machines_close")
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            webui_shot.api(url, "ui.select_tab", "network")
            webui_shot.api(url, "network.open_sub", "phone")
            page.locator(".goto-net-alerts").first.scroll_into_view_if_needed(timeout=15000)
            page.wait_for_timeout(800)
            shot("phone-alerts")
            print("page errors:", errors)
            browser.close()
    finally:
        if proc is not None:
            proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


def record(page, path):
    """A due clean is logged at real speed: its line slides into the log and the reminder starts again."""
    page.get_by_text("Service log", exact=True).first.click()
    clean = page.locator(".msrv-job[data-job='clean']")
    clean.wait_for(timeout=20000)
    clean.locator("input").nth(0).fill("300")
    clean.locator("input").nth(0).press("Enter")
    for back, note in ((90, ""), (60, "")):
        clean.get_by_text("Done…").click()
        clean.locator("input[type=date]").fill(time.strftime("%Y-%m-%d", time.localtime(time.time() - back * 86400)))
        clean.get_by_text("Save").click()
        page.wait_for_timeout(1200)
    frames, cdp = [], page.context.new_cdp_session(page)

    def got(e):
        frames.append((e["metadata"]["timestamp"], base64.b64decode(e["data"])))
        cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})
    cdp.on("Page.screencastFrame", got)
    cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92})
    page.wait_for_timeout(700)
    clean.get_by_text("Done…").click()
    page.wait_for_timeout(900)
    clean.locator(".msrv-form input[type=text]").type("New pads", delay=60)
    page.wait_for_timeout(400)
    clean.get_by_text("Save").click()
    page.wait_for_timeout(1800)
    cdp.send("Page.stopScreencast")
    shot_pad2603.gif(frames, path)
    print("frames:", len(frames))


def walk(page, shot, more):
    """The owner's own path: a reminder set, the day it was last done, due, done again."""
    def job(name):
        return page.locator(".msrv-job[data-job='%s']" % name)

    def done(name, day="", note=""):
        job(name).get_by_text("Done…").click()
        form = job(name).locator(".msrv-form")
        if day:
            form.locator("input[type=date]").fill(day)
        if note:
            form.locator("input[type=text]").fill(note)
        form.get_by_text("Save").click()
        page.wait_for_timeout(900)

    def ago(days):
        return time.strftime("%Y-%m-%d", time.localtime(time.time() - days * 86400))
    more()
    page.get_by_text("Service log", exact=True).first.click()
    page.wait_for_selector(".msrv-job", timeout=20000)
    page.wait_for_timeout(600)
    print("opened:", page.locator(".msrv-count").inner_text())
    job("clean").locator("input").nth(0).fill("300")
    job("clean").locator("input").nth(0).press("Enter")
    page.wait_for_timeout(700)
    job("wax").locator("input").nth(0).fill("1000")
    job("wax").locator("input").nth(1).fill("6")
    job("wax").locator("input").nth(1).press("Tab")
    page.wait_for_timeout(700)
    done("clean", ago(60))
    done("wax", ago(30), "Carnauba, two coats")
    print("clean:", job("clean").inner_text().replace("\n", " | "))
    print("wax:", job("wax").inner_text().replace("\n", " | "))
    page.get_by_text("Add a repair").click()
    page.locator(".msrv > .bd > .msrv-form input[type=text], .msrv .bd > .msrv-form input[type=text]").first.fill("New coil sleeve, left flipper")
    page.locator(".msrv .bd > .msrv-form").get_by_text("Save").click()
    page.wait_for_timeout(900)
    shot("service-log")
    page.keyboard.press("Escape")
    page.wait_for_timeout(700)
    print("row:", page.locator("[data-addr='%s'] .chip.warn" % GZ).all_inner_texts())
    shot("machine-due")
    page.locator("[data-addr='%s'] .chip.warn" % GZ, has_text="due").click()
    page.wait_for_selector(".msrv-job", timeout=20000)
    page.wait_for_timeout(600)
    done("clean", note="Novus 1, new pads")
    print("clean after:", job("clean").inner_text().replace("\n", " | "))
    shot("service-log-done")
    page.keyboard.press("Escape")
    page.wait_for_timeout(700)
    print("row after:", page.locator("[data-addr='%s'] .chip.warn" % GZ).all_inner_texts())
    page.locator("[data-power] .btn").last.click()
    page.get_by_text("Service log", exact=True).first.click()
    page.wait_for_selector(".msrv-job", timeout=20000)
    page.locator(".msrv-count input").fill("8200")
    page.locator(".msrv-count input").press("Enter")
    page.wait_for_timeout(700)
    job("clean").locator("input").nth(0).fill("500")
    job("clean").locator("input").nth(0).press("Enter")
    page.wait_for_timeout(700)
    print("typed 8200:", job("clean").inner_text().replace("\n", " | "))
    page.locator(".msrv-count input").fill("8730")
    page.locator(".msrv-count input").press("Enter")
    page.wait_for_timeout(900)
    print("typed 8730:", job("clean").inner_text().replace("\n", " | "))
    shot("typed-plays")
    page.keyboard.press("Escape")
    page.wait_for_timeout(700)
    print("own row:", page.locator("[data-power] .chip.warn").all_inner_texts())


if __name__ == "__main__":
    main()
