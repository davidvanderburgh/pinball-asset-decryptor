"""PAD-2624 proof: the song a light show plays with is picked from a list with a search box.

    python scripts/shot_pad2624.py <out_dir> <before|after|step>

Serves this repo on a scratch project: the songs of a Godzilla extract (PAD2624_PROJECT, copied, never written) and
the card in PAD2624_CARD. Adds a blank show, opens its "Plays with" list and, after the ticket, types in the search
box, walks the list with the keys and picks a song. Writes <prefix>_song-search.png (and -open.png after). "step"
(PAD2624_CARD a game with light shows of its own, Led Zeppelin) searches the song list of a step instead.
Needs Playwright and the installed Edge.
"""
import json
import os
import shutil
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

PROJECT = os.environ.get("PAD2624_PROJECT") or os.path.expanduser(
    r"~\OneDrive\Desktop\HEISEI v1.99D + daveyvandy modes")
CARD = os.environ.get("PAD2624_CARD") or (
    r"D:\Pinball\images\Stern\spike2\godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw")

#: names for the scratch copies, as a project with its songs named has them
NAMES = ["Main Theme", "City Under Attack", "Battle Theme 1", "Battle Theme 2", "Shooter Lane", "Harbour at Night",
         "Battle Theme 3 (long)", "Multiball", "Final Battle Theme", "Train Rescue", "Bridge Attack", "Tesla Strike",
         "Ending Theme", "High Score", "Attract Loop", "Café Interlude", "Planet X", "Destruction Jackpot",
         "Victory March", "Tank Column", "Saucer Attack", "Rodan Theme", "Ghidorah Theme", "Gigan Theme"]


def _project(scratch):
    dst = os.path.join(scratch, "godzilla")
    os.makedirs(os.path.join(dst, "audio"))
    src = os.path.join(PROJECT, "audio")
    wavs = [n for n in sorted(os.listdir(src)) if n.endswith(".wav")]
    big = [n for n in wavs if os.path.getsize(os.path.join(src, n)) > 2 << 20]
    for n, name in zip(big, NAMES):
        shutil.copy2(os.path.join(src, n), os.path.join(dst, "audio", "%s - %s.wav" % (n[:7], name)))
    sys.path.insert(0, webui_shot.REPO)
    from pinball_decryptor.core.extract_source import write_extract_source
    write_extract_source(dst, CARD)
    return dst


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    out, prefix = sys.argv[1:3]
    from playwright.sync_api import sync_playwright
    scratch = tempfile.mkdtemp(prefix="PAD-2624-")
    proc = None
    try:
        project = _project(scratch)
        settings = os.path.join(scratch, "in.json")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False, "last_manufacturer": "stern",
                       "manufacturers": {"stern": {"extract_input": CARD, "extract_output": project,
                                                     "write_assets": project}}}, f)
        proc, url = webui_shot.start_server(settings, scratch, extra_env={
            "PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
        api = lambda m, *a: webui_shot.api(url, m, *a)                      # noqa: E731
        lights = lambda: webui_shot.state(url).get("lights") or {}          # noqa: E731
        shot = lambda what: page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, what)))  # noqa: E731
        with sync_playwright() as p:
            edge = p.chromium.launch(channel="msedge")
            page = edge.new_page(viewport={"width": 1500, "height": 900})
            page.set_default_timeout(8000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.select_tab", "lights")
            end = time.time() + 300
            while time.time() < end and not (lights().get("stock") if prefix == "step" else lights().get("songs") and lights().get("lights") and not lights().get("reading")):
                time.sleep(1)
            s = lights()
            print("songs", len(s.get("songs") or []), "stock", len(s.get("stock") or []), "why", s.get("why"), flush=True)
            if prefix == "step":
                i = api("lights.from_stock", s["stock"][0]["req"])
            else:
                i = api("lights.new_show", "blank")
            time.sleep(1)
            if page.get_by_role("button", name="Got it").count():
                page.get_by_role("button", name="Got it").first.click()
            page.locator(".xl-list .xl-li").nth(max(0, i)).click()
            time.sleep(1)
            if prefix == "step":
                page.locator(".xl-tl-row .xl-bar").first.click()
                page.locator(".pick").nth(1).click()
                page.wait_for_selector(".pick-pop")
                rows = page.locator(".pick-pop [role=option]")
                print("the game's songs:", rows.count(), rows.all_inner_texts()[:3])
                page.locator(".pick-pop input").press_sequentially("029")
                time.sleep(.3)
                print("'029':", rows.all_inner_texts())
                shot("song-search")
                rows.last.click()
                time.sleep(1)
                print("picked:", page.locator(".pick").nth(1).inner_text())
            elif prefix == "before":
                print("options", page.locator(".xl-edit select").first.locator("option").count())
                shot("song-search")
            else:
                slot = lambda: lights()["shows"][i].get("slot")             # noqa: E731
                field = page.locator(".xl-edit .pick").first
                field.click()
                page.wait_for_selector(".menu.pick-pop")
                time.sleep(.5)
                box = page.locator(".pick-pop input")
                rows = lambda: page.locator(".pick-pop [role=option]").all_inner_texts()  # noqa: E731
                print("open:", len(rows()), "focus in box:", box.evaluate("e => e === document.activeElement"))
                shot("song-search-open")
                box.press_sequentially("theme battle")
                time.sleep(.3)
                print("'theme battle':", rows())
                box.press("ArrowDown")
                time.sleep(.2)
                shot("song-search")
                want = rows()[1]
                box.press("Enter")
                time.sleep(1.5)
                print("picked", repr(field.inner_text()), "want", repr(want), "slot", slot(), "popup left:", page.locator(".pick-pop").count(),
                      "focus back:", field.evaluate("e => e === document.activeElement"))
                field.click()
                box.fill("cafe")                                            # with no accent
                time.sleep(.2)
                print("'cafe':", rows())
                box.press("Escape")
                was = slot()
                field.press("z")                                            # typing on the field starts a search
                time.sleep(.3)
                box.press_sequentially("zzz")
                time.sleep(.2)
                print("typed:", box.input_value(), rows(), page.locator(".pick-pop .pick-none").all_inner_texts())
                box.press("Enter")
                box.press("Escape")
                time.sleep(.5)
                print("escape keeps it:", slot() == was, page.locator(".pick-pop").count())
                field.press("ArrowDown")
                time.sleep(.3)
                print("opens on:", page.locator(".pick-pop [aria-selected=true]").all_inner_texts())
                page.locator(".pick-pop [role=option]").first.click()
                time.sleep(1.5)
                print("no song:", slot(), repr(field.inner_text()))
                field.click()
                time.sleep(.3)
                field.click()
                time.sleep(.5)
                print("second click closes:", page.locator(".pick-pop").count())
            print("page errors:", errors, flush=True)
            edge.close()
    finally:
        if proc:
            proc.terminate()
            try:
                proc.wait(10)
            except Exception:                                               # noqa: BLE001
                proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
