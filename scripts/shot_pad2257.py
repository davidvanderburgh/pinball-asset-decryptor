"""PAD-2257 screenshots: the battle's Fighters dialog, and its Simplified colors and helper text card.

    python scripts/shot_pad2257.py <repo> <out dir> [--prefix before|after] [--card <Spike 2 card image>]

Serves the app from <repo> on scratch settings with a scratch Godzilla LE project and shoots <prefix>_fighters.png and
<prefix>_battle_colors.png. After, the color words are typed through the page, as an owner would. Nothing is written
to a card.
"""
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw"


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    card = sys.argv[sys.argv.index("--card") + 1] if "--card" in sys.argv else CARD
    after = prefix == "after"
    scratch = tempfile.mkdtemp(prefix="pad2257-")
    project = os.path.join(scratch, "project")
    os.makedirs(project)
    staged_path = os.path.join(project, ".staged_changes.json")
    battle = {"on": True, "simple_on": True, "helper_on": True,
              "helper": ["SHOOT FOR {COLOR} SHOTS" if after else "SHOOT FOR BLUE SHOTS", ""]}
    for path, d in ((os.path.join(project, ".extract_source.json"),
                     {"input_path": card, "input_name": os.path.basename(card)}),
                    (staged_path, {"battle": battle})):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(d, f)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "extract_input": card}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 950})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(2)
            api("ui.select_tab", "playopts")
            for _ in range(40):                             # the title probe reads the card's index off the UI thread
                api("playopts.open_sub", "battle")
                time.sleep(0.5)
                if page.locator(".goto-battle-colors").count():
                    break
            time.sleep(1)
            hint = page.locator(".sx-hint-x")               # the "My machines" callout lies over the card
            if hint.count():
                hint.first.click()

            def type_in(box, text):
                box.fill(text)
                box.press("Tab")
                time.sleep(1.5)

            page.locator("button", has_text="Fighters").first.click()
            time.sleep(3)
            if after:
                type_in(page.locator(".bt-fighters .bt-colorword input").first, "atomic blue")
            page.screenshot(path=os.path.join(out, "%s_fighters.png" % prefix))
            page.locator("button", has_text="Close").last.click()
            time.sleep(1)
            colors = page.locator(".goto-battle-colors").first
            if after:
                type_in(colors.locator(".bt-colorword input").last, "crimson")
                box = colors.locator(".bt-helper input").last          # player 2: a message through Insert color
                type_in(box, "HIT THE")
                colors.locator(".bt-helper button").last.click()
                time.sleep(1.5)
                print("simplified on:", colors.inner_text(), flush=True)
            page.mouse.move(1300, 500)                      # no tooltip over the card
            page.evaluate("document.activeElement.blur()")
            colors.evaluate("e => e.scrollIntoView({block: 'center'})")
            time.sleep(1)
            page.screenshot(path=os.path.join(out, "%s_battle_colors.png" % prefix))
            if after:
                colors.locator("label.chk", has_text="Simplified colors").first.click()
                time.sleep(1.5)
                print("simplified off:", colors.inner_text(), flush=True)
                st = json.load(open(staged_path, encoding="utf-8"))["battle"]
                print("staged:", st["helper"], st["simple_words"], st["fighters"][0][0]["color_word"], flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
