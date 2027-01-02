"""PAD-2815 proof shots: house rules on other makers' machines, in the real app on scratch settings and its phone page.

    python scripts/shot_pad2815.py before|after <out dir>

Three machines: a Stern, a Jersey Jack Pinball and a Barrels of Fun one.  Their answers are stood in for by
shot_pad2815_host.py; the real thing on each maker's own game is scripts/prove_pad2815.py.
"""
import json
import os
import re
import site
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path[:0] = [HERE, REPO]
import webui_shot  # noqa: E402

AT = ("192.0.2.71", "192.0.2.41", "192.0.2.42")
ROWS = (("Basement Godzilla", "stern", "godzilla_le-1_17_0.Release.8G.sdcard.raw", "Godzilla LE 1.17"),
        ("Guns N' Roses", "jjp", "gnr.iso", "Guns N' Roses"), ("Labyrinth", "bof", "lab.fun", "Labyrinth"))


def rows(scratch):
    got = []
    for i, (name, maker, file, label) in enumerate(ROWS):
        card = os.path.join(scratch, file)
        with open(card, "wb") as f:
            f.write(b"\0" * 4096)
        got.append({"id": "row%d" % i, "name": name, "manufacturer": maker, "added": "", "card": card, "size": 7861174272,
                    "print": "p%d" % i, "sidx": "", "label": label, "official": True, "address": AT[i], "project": ""})
    return got


def quiet(page):
    for _ in range(8):
        if not page.locator(".toast button").count():
            break
        page.locator(".toast button").last.click()
        page.wait_for_timeout(300)


def run(mode, out, pw):
    webui_shot.REPO = REPO
    scratch = tempfile.mkdtemp(prefix="pad2815_")
    settings = os.path.join(scratch, "in.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False, "machines": rows(scratch)}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(HERE, "shot_pad2815_host.py")],
        extra_env={"PAD2467": json.dumps({"repo": REPO}), "PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1",
                   "PAD_UI_NO_PREREQS": "1", "PAD_SHOT_ONLINE": ",".join(AT), "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    try:
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1500, "height": 1000})
        page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
        page.add_init_script("localStorage.setItem('pad.hint.mymachines', '1'); localStorage.setItem('pad.log.open', '0')")
        page.set_default_timeout(12000)
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        page.wait_for_timeout(1500)
        webui_shot.api(url, "network.phone_set", True)
        page.locator(".sx-mach-open").first.click()
        page.wait_for_selector("[aria-label='My machines']", timeout=20000)
        page.wait_for_timeout(3000)
        quiet(page)
        sets = webui_shot.api(url, "shellx.rules_form", "row0")["sets"]
        webui_shot.api(url, "shellx.rules_save", sets, True, *(["2468"] if mode == "after" else []))
        link = None
        for _ in range(60):
            link = (webui_shot.state(url)["network"]["phone"] or {}).get("link")
            if link:
                break
            page.wait_for_timeout(250)
        port, code = int(re.search(r":(\d+)/", link).group(1)), link.split("#k=")[1]
        phone = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        phone.on("pageerror", lambda e: print("PHONE PAGE ERROR", e, flush=True))
        phone.goto("http://127.0.0.1:%d/p#k=%s" % (port, code))
        phone.wait_for_selector("#rules:not([hidden]) .ruled", timeout=30000)
        phone.wait_for_timeout(5000)
        quiet(page)
        row = page.locator(".mach-item", has_text="Labyrinth").first
        row.get_by_role("button", name="More").click()
        page.wait_for_timeout(500)
        if mode == "after":
            page.get_by_text("Switch house rules to").hover()
            page.wait_for_timeout(600)
        page.screenshot(path=os.path.join(out, mode + "_my-machines.png"))
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)
        if not page.locator(".mach-item").count():
            page.locator(".sx-mach-open").first.click()
            page.wait_for_selector(".mach-item")
        phone.screenshot(full_page=True, path=os.path.join(out, mode + "_phone.png"))
        who = "Labyrinth" if mode == "after" else "Basement Godzilla"
        page.locator(".mach-item", has_text=who).first.get_by_role("button", name="More").click()
        page.get_by_text("House rules…").click()
        page.wait_for_selector(".hr-grid")
        page.wait_for_timeout(600)
        page.mouse.move(5, 5)
        page.wait_for_timeout(500)
        page.screenshot(path=os.path.join(out, mode + "_house-rules-window.png"))
        if mode == "before":
            return
        page.keyboard.press("Escape")
        for name, pin, says in (("Labyrinth", "1111", "That is not the PIN."), ("Labyrinth", "2468", "plays by Family now"),
                                ("Guns N' Roses", "2468", "plays by Family now")):
            if phone.locator("#rules-pin").is_hidden():
                phone.get_by_role("button", name=name + ": Family").click()
            phone.locator("#rules-digits").fill(pin)
            phone.locator("#rules-go").click()
            phone.locator("#rules-note", has_text=says).wait_for(timeout=20000)
            print("ok  ", name, pin, "->", phone.locator("#rules-note").inner_text())
        assert "2468" not in json.dumps(webui_shot.state(url)) and "2468" not in phone.content()
        print("ok   the PIN is in nothing the app's page or the phone is sent")
    finally:
        proc.kill()


if __name__ == "__main__":
    if os.environ.get("PAD_PWLIB"):
        sys.path.append(os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        run(sys.argv[1], sys.argv[2], p)
