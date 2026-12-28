"""PAD-2601 live run and proof shots: the real app on scratch settings, with stand-in smart plugs (tests/fake_plugs.py).

    python scripts/shot_pad2601.py shots <out dir>    My machines, the plug window and the phone page, and a schedule
                                                      that switches a plug by itself
    python scripts/shot_pad2601.py game <out dir>     Off while a machine's score posts say a game is on

No address here is a real machine's: 192.0.2.x is kept for examples, and 127.0.0.2 is this computer.
"""
import http.client
import json
import os
import re
import shutil
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path[:0] = [HERE, REPO]
import webui_shot  # noqa: E402
from tests.fake_plugs import TOKEN, FakePlug  # noqa: E402


def wait(until, seconds=30, what="", page=None):
    """*page*: a page whose questions are answered meanwhile."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        got = until()
        if got:
            return got
        page.wait_for_timeout(200) if page else time.sleep(0.2)
    raise SystemExit("NOT SEEN: " + what)


def ok(text):
    print("ok  ", text, flush=True)


def run(mode, out, pw):
    webui_shot.REPO = REPO
    scratch = tempfile.mkdtemp(prefix="pad2601_")
    here = ("192.0.2.71", "192.0.2.41") if mode == "shots" else ("127.0.0.2", "127.0.0.3")
    rows = []
    for i, (name, stem, label) in enumerate((("Basement Godzilla", "godzilla_le-1_16_0", "Godzilla LE 1.16"),
                                             ("Deadpool", "deadpool_le-1_15_0", "Deadpool LE 1.15"))):
        card = os.path.join(scratch, stem + ".Release.8G.sdcard.raw")
        with open(card, "wb") as f:
            f.write(b"\0" * 4096)
        rows.append({"id": "row%d" % i, "name": name, "manufacturer": "stern", "added": "", "card": card, "size": 7861174272,
                     "print": "p%d" % i, "sidx": stem + ".sidx", "label": label, "official": True, "address": here[i], "project": ""})
    settings = os.path.join(scratch, "in.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False, "machines": rows}, f)
    shelly, ha, tasmota = FakePlug("shelly2"), FakePlug("ha", outlets=3), FakePlug("tasmota")
    shelly.on = [True]
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(HERE, "shot_pad2467_host.py")],
        extra_env={"PAD2467": json.dumps({"repo": REPO}), "PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1",
                   "PAD_UI_NO_PREREQS": "1", "PAD_SHOT_ONLINE": ",".join(here), "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})

    def ask(m, *args):
        return webui_shot.api(url, m, *args)

    def seen(key):
        return webui_shot.state(url)["shellx"]["power"]["machines"].get(key) or {}
    try:
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1500, "height": 1250})
        page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
        page.add_init_script("localStorage.setItem('pad.hint.mymachines', '1'); localStorage.setItem('pad.log.open', '0')")
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        page.wait_for_timeout(1500)
        page.locator(".sx-mach-open").first.click()
        page.wait_for_selector("[aria-label='My machines']", timeout=20000)
        page.wait_for_timeout(2500)

        def row(name):
            return page.locator(".mach-item", has_text=name).first

        def window(name):
            row(name).get_by_role("button", name="More").click()
            page.get_by_text("Smart plug and schedule…").last.click()
            page.wait_for_selector(".pw-dlg")
        # ---- a Shelly plug and a schedule, all by hand in the window
        window("Basement Godzilla")
        dlg = page.locator(".pw-dlg")
        dlg.get_by_label("Plug", exact=True).select_option("shelly")
        dlg.get_by_placeholder("192.168.1.50").fill(shelly.address)
        page.wait_for_timeout(400)
        dlg.get_by_role("button", name="Test").click()
        dlg.get_by_text("It answers. The plug is on.").wait_for()
        ok("Test in the window reads the plug")
        dlg.get_by_role("button", name="Add times").click()
        dlg.get_by_label("Thursday").click()
        page.mouse.move(5, 5)
        page.wait_for_timeout(500)
        if mode == "shots":
            page.screenshot(path=os.path.join(out, "after_plug-dialog.png"))
        dlg.get_by_role("button", name="Save").click()
        wait(lambda: seen("row0").get("on") is True, what="the saved plug's state")
        assert seen("row0")["next"]
        if mode == "game":
            return game(ask, url, page, row, seen, shelly)
        # ---- Home Assistant, with its switches found
        window("Deadpool")
        dlg.get_by_label("Plug", exact=True).select_option("ha")
        dlg.get_by_placeholder("192.168.1.10:8123").fill(ha.address)
        dlg.locator("input[type=password]").fill(TOKEN)
        page.wait_for_timeout(400)
        dlg.get_by_role("button", name="Find switches").click()
        wait(lambda: dlg.get_by_label("Switch", exact=True).locator("option").count() == 4, what="the switches")
        dlg.get_by_label("Switch", exact=True).select_option("switch.machine_2")
        dlg.get_by_role("button", name="Save").click()
        row("Deadpool").get_by_role("button", name="Switch on").click()
        wait(lambda: ha.on == [False, True, False] and seen("row1").get("on"), what="Deadpool on")
        ok("On from My machines, through Home Assistant")
        # ---- one by name, with a time two minutes ahead
        page.get_by_role("button", name="Add by name…").click()
        page.locator(".modal input, [role=dialog] input").last.fill("Addams Family")
        page.keyboard.press("Enter")
        page.wait_for_selector(".pw-dlg")
        dlg.get_by_label("Plug", exact=True).select_option("tasmota")
        dlg.get_by_placeholder("192.168.1.50").fill(tasmota.address)
        dlg.get_by_role("button", name="Add times").click()
        for day in (d for d in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday") if d != "Friday"):
            dlg.get_by_label(day).click()
        soon = time.localtime(time.time() + 100)
        dlg.get_by_label("On at").fill(time.strftime("%H:%M", soon))
        dlg.get_by_role("button", name="Save").click()
        page.wait_for_selector(".pw-dlg", state="detached")
        assert tasmota.on == [False]
        key = webui_shot.state(url)["shellx"]["power"]["own"][0]
        for _ in range(8):
            if not page.locator(".toast button").count():
                break
            page.locator(".toast button").last.click()
            page.wait_for_timeout(300)
        page.mouse.move(5, 1240)
        page.wait_for_timeout(1200)
        page.screenshot(path=os.path.join(out, "after_machines.png"))
        # ---- the phone
        ask("network.phone_set", True)
        link = wait(lambda: webui_shot.state(url)["network"]["phone"]["link"], what="the phone's link")
        port, code = int(re.search(r":(\d+)/", link).group(1)), link.split("#k=")[1]
        phone = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        phone.on("pageerror", lambda e: print("PHONE PAGE ERROR", e, flush=True))
        questions = []
        phone.on("dialog", lambda d: (questions.append(d.message), d.accept()))
        phone.goto("http://127.0.0.1:%d/p#k=%s" % (port, code))
        phone.wait_for_selector("#power:not([hidden]) .plug")
        phone.get_by_role("button", name="Deadpool: Off").click()
        wait(lambda: ha.on == [False] * 3, 60, "Deadpool off from the phone", phone)
        assert questions and "can't tell whether a game" in questions[0]
        ok("Off from the phone, after asking: " + questions[0])
        phone.wait_for_timeout(3500)
        phone.screenshot(full_page=True, path=os.path.join(out, "after_phone.png"))
        assert phone.evaluate("document.documentElement.scrollWidth") <= 390
        # ---- the schedule, by itself
        wait(lambda: tasmota.on == [True], 150, "the schedule")
        ok("the schedule switched Addams Family on by itself at %s (due %s)" % (time.strftime("%H:%M:%S"), time.strftime("%H:%M", soon)))
        wait(lambda: seen(key).get("on") is True, what="its state")
        text = json.dumps(webui_shot.state(url))
        assert TOKEN not in text
        ok("no token in anything the page is sent")
    finally:
        proc.kill()
        for plug in (shelly, ha, tasmota):
            plug.close()
        shutil.rmtree(scratch, ignore_errors=True)


def game(ask, url, page, row, seen, shelly):
    ask("network.phone_set", True)
    link = wait(lambda: webui_shot.state(url)["network"]["phone"]["link"], what="the phone's link")
    port = int(re.search(r":(\d+)/", link).group(1))

    def post(event):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10, source_address=("127.0.0.2", 0))
        c.request("POST", "/scores", json.dumps({"source": "PAD score feed", "game": "Godzilla LE", "game_number": 7, "scores": [1200],
                                                 "players": 1, "player": 1, "ball": 1, "event": event}))
        assert c.getresponse().status in (200, 204)
        c.close()
    post("game_start")
    row("Basement Godzilla").get_by_role("button", name="Switch off").click()
    page.get_by_text("A game is being played on Basement Godzilla").wait_for()
    assert shelly.on == [True]
    ok("Off refused on My machines while the score posts say a game is on")
    page.keyboard.press("Escape")
    page.wait_for_timeout(800)
    post("game_end")
    row("Basement Godzilla").get_by_role("button", name="Switch off").click()
    wait(lambda: shelly.on == [False] and seen("row0").get("on") is False, what="off after the game")
    ok("Off goes through once the game is over, with no question")


if __name__ == "__main__":
    from playwright.sync_api import sync_playwright
    os.makedirs(sys.argv[2], exist_ok=True)
    with sync_playwright() as p:
        run(sys.argv[1], sys.argv[2], p)
