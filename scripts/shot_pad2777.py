"""PAD-2777 proof shots: the real app on scratch settings, and its phone page.

    python scripts/shot_pad2777.py before <out dir>   My machines' menu and the phone page, without house rules
    python scripts/shot_pad2777.py after <out dir>    the same two, the House rules window and a switch

No address here is a real machine's: 192.0.2.x is kept for examples.  The machines' answers are stood in for by
shot_pad2777_host.py; the real thing on both games' own programs is scripts/prove_pad2777.py.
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

AT = ("192.0.2.71", "192.0.2.41")


def rows(scratch):
    got = []
    for i, (name, stem, label) in enumerate((("Basement Godzilla", "godzilla_le-1_17_0", "Godzilla LE 1.17"),
                                             ("Deadpool", "deadpool_le-1_15_0", "Deadpool LE 1.15"))):
        card = os.path.join(scratch, stem + ".Release.8G.sdcard.raw")
        with open(card, "wb") as f:
            f.write(b"\0" * 4096)
        got.append({"id": "row%d" % i, "name": name, "manufacturer": "stern", "added": "", "card": card, "size": 7861174272,
                    "print": "p%d" % i, "sidx": stem + ".sidx", "label": label, "official": True, "address": AT[i], "project": ""})
    return got


def after(page, phone, url, out):
    def shot(name):
        page.mouse.move(5, 5)
        page.wait_for_timeout(500)
        page.screenshot(path=os.path.join(out, name))
    row = page.locator(".mach-item", has_text="Basement Godzilla").first
    assert phone.locator("#rules").is_hidden(), "nothing on the phone before the sets are saved"
    row.get_by_role("button", name="More").click()
    page.get_by_text("House rules…").click()
    page.wait_for_selector(".hr-grid")
    shot("after_house-rules-window.png")
    page.locator(".hr-dlg").get_by_role("button", name="Save and switch to").click()
    row.get_by_text("Switching to Family").wait_for()
    row.locator(".mach-rules", has_text="Family").wait_for(timeout=20000)
    print("ok   the window saves and switches, and the row says Family")
    phone.wait_for_selector("#rules:not([hidden]) .ruled >> nth=1", timeout=30000)
    for _ in range(8):
        if not page.locator(".toast button").count():
            break
        page.locator(".toast button").last.click()
        page.wait_for_timeout(300)
    row.get_by_role("button", name="More").click()
    page.wait_for_timeout(400)
    page.get_by_text("Switch house rules to").hover()
    page.wait_for_timeout(600)
    page.screenshot(path=os.path.join(out, "after_my-machines.png"))
    page.keyboard.press("Escape")
    phone.get_by_role("button", name="Basement Godzilla: Tournament").click()
    phone.wait_for_timeout(600)
    assert "Switching" in phone.locator("#rules-note").inner_text()
    phone.locator("#rules-note", has_text="plays by Tournament now").wait_for(timeout=20000)
    phone.wait_for_selector("button.now[aria-label='Basement Godzilla: Tournament']", timeout=10000)
    print("ok   one tap on the phone:", phone.locator("#rules-note").inner_text())
    assert phone.evaluate("document.documentElement.scrollWidth") <= 390
    phone.screenshot(full_page=True, path=os.path.join(out, "after_phone.png"))
    # the PIN
    kept = webui_shot.api(url, "shellx.rules_form", "row0")
    webui_shot.api(url, "shellx.rules_save", kept["sets"], True)
    phone.wait_for_timeout(2500)
    phone.get_by_role("button", name="Deadpool: Party").click()
    phone.wait_for_timeout(300)
    phone.screenshot(full_page=True, path=os.path.join(out, "after_phone-pin.png"))
    for pin, says in (("1111", "That is not the PIN."), ("2468", "plays by Party now")):
        if phone.locator("#rules-pin").is_hidden():
            phone.get_by_role("button", name="Deadpool: Party").click()
        phone.locator("#rules-digits").fill(pin)
        phone.locator("#rules-go").click()
        phone.locator("#rules-note", has_text=says).wait_for(timeout=20000)
        print("ok   PIN", "right" if pin == "2468" else "wrong", "->", phone.locator("#rules-note").inner_text())
    assert "2468" not in json.dumps(webui_shot.state(url)) and "2468" not in phone.content()
    print("ok   the PIN is in nothing the app's page or the phone is sent")


def run(mode, out, pw):
    webui_shot.REPO = REPO
    scratch = tempfile.mkdtemp(prefix="pad2777_")
    settings = os.path.join(scratch, "in.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False, "machines": rows(scratch)}, f)
    host = "shot_pad2467_host.py" if mode == "before" else "shot_pad2777_host.py"
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(HERE, host)],
        extra_env={"PAD2467": json.dumps({"repo": REPO}), "PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1",
                   "PAD_UI_NO_PREREQS": "1", "PAD_SHOT_ONLINE": ",".join(AT), "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    try:
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1500, "height": 1000})
        page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
        page.add_init_script("localStorage.setItem('pad.hint.mymachines', '1'); localStorage.setItem('pad.log.open', '0')")
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        page.wait_for_timeout(1500)
        webui_shot.api(url, "network.phone_set", True)
        page.locator(".sx-mach-open").first.click()
        page.wait_for_selector("[aria-label='My machines']", timeout=20000)
        page.wait_for_timeout(3000)
        for _ in range(8):
            if not page.locator(".toast button").count():
                break
            page.locator(".toast button").last.click()
            page.wait_for_timeout(300)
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
        phone.wait_for_timeout(3000)
        if mode == "after":
            after(page, phone, url, out)
        else:
            page.locator(".mach-item", has_text="Basement Godzilla").first.get_by_role("button", name="More").click()
            page.wait_for_timeout(500)
            page.screenshot(path=os.path.join(out, "before_my-machines.png"))
            phone.screenshot(full_page=True, path=os.path.join(out, "before_phone.png"))
    finally:
        proc.kill()


if __name__ == "__main__":
    if os.environ.get("PAD_PWLIB"):
        sys.path.append(os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        run(sys.argv[1], sys.argv[2], p)
