"""PAD-1781 proof shots: an EQ of their own for the attract flipper sounds, jukebox songs and shot sounds.

    python scripts/shot_pad1781.py <repo> <out_dir> [--after]

The PAD-1000 rig (shot_pad1000: a scratch Stern project whose jukebox has 20 songs), with three sounds
on shots and three attract flipper sounds in its sidecar too. Shot 2 and flipper sound 2 carry an EQ in
the sidecar (main ignores it). Writes, under the same names before and after:

- <pre>audio_jukebox.png   the Jukebox window (after: song 1 was given a preset in its EQ window first)
- <pre>eq_song.png         before: song 1's More menu (no EQ); after: song 1's EQ window with a preset
- <pre>shots_window.png    the Sounds on shots window
- <pre>attract_flipper.png the Attract tab's flipper sounds

Needs Playwright (the user site-packages one) and the installed Edge.
"""
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad1000 as J  # noqa: E402
import webui_shot  # noqa: E402

EQ = {"hp": 120, "hs_f": 6000, "hs_g": 3.0, "comp": 1}


def _serve(repo, scratch, project):
    J.LAUNCHER = J.LAUNCHER.replace("_A.AudioTab._jukebox_why = lambda self: None",
                                    "_A.AudioTab._jukebox_why = lambda self: None\n"
                                    "_A.AudioTab._shots_why = lambda self: ''\n"
                                    # the Attract page opens on this title too, so its Flipper sounds card shows
                                    "from pinball_decryptor.webui.tabs import attract as _AT\n"
                                    "_rd = _AT.AttractTab._read_done\n"
                                    "_AT.AttractTab._read_done = lambda self, rid, prof, pages, why: "
                                    "_rd(self, rid, prof, pages, '')")
    return J._serve(repo, scratch, project)


def _extras(scratch, project):
    side = os.path.join(project, ".staged_changes.json")
    with open(side, encoding="utf-8") as f:
        d = json.load(f)
    shot = lambda m, mn, s, sn, n: {"mode": m, "mode_name": mn, "switch": s, "switch_name": sn,  # noqa: E731
                                    "file": os.path.join(project, "audio", "idx%04d.wav" % n)}
    shots = [shot(16, "Mode 16", 98, "Left ramp made", 3), shot(16, "Mode 16", 99, "Left orbit", 5),
             shot(17, "Mode 17", 98, "Left ramp made", 7)]
    shots[1]["eq"] = dict(EQ)
    mine = os.path.join(scratch, "Flipper callouts")
    os.makedirs(mine)
    attract = []
    for name, n in (("Chimichangas.wav", 2), ("Maximum effort.wav", 4), ("Fourth wall.wav", 6)):
        attract.append(os.path.join(mine, name))
        shutil.copy2(os.path.join(project, "audio", "idx%04d.wav" % n), attract[-1])
    d["sound_modes"] = {"names": [], "slots": {}, "shots": shots, "attract": attract, "attract_eqs": {"2": dict(EQ)}}
    with open(side, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)


def _close_top(page):
    page.locator(".modal").last.locator("button:has-text('Close')").last.click()
    time.sleep(1)


def main():
    repo, out_dir = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    after = "--after" in sys.argv
    pre = "after_" if after else "before_"
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1781-")
    project = J._project(scratch)
    _extras(scratch, project)
    proc, url = _serve(repo, scratch, project)
    api = lambda m, *a: webui_shot.api(url, m, *a)          # noqa: E731
    state = lambda: webui_shot.state(url)                    # noqa: E731
    shot = lambda name: page.screenshot(path=os.path.join(out_dir, pre + name + ".png"))  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); "
                                 "localStorage.removeItem('pad.modal.jukebox'); "
                                 "localStorage.removeItem('pad.modal.shots'); } catch (e) {}")
            page.add_init_script("window.__plays = []; const _p = HTMLMediaElement.prototype.play; "
                                 "HTMLMediaElement.prototype.play = function () { "
                                 "window.__plays.push(decodeURIComponent(this.currentSrc || this.src)); "
                                 "return _p.apply(this, arguments); };")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.select_tab", "audio")
            time.sleep(2)
            J._open(page, state)
            row = page.locator(".modal .aud-juke tbody tr").first
            eqb = row.locator("button:has-text('EQ')")
            if eqb.count():
                eqb.first.click()
                page.wait_for_selector(".modal >> text=EQ: ", timeout=10000)
                time.sleep(1)
                eqm = page.locator(".modal").last
                eqm.locator("select").first.select_option(index=2)       # a preset
                time.sleep(2)
                shot("eq_song")
                print("eq window:", eqm.inner_text()[:300].replace("\n", " | "), flush=True)
                _close_top(page)
                time.sleep(1)
            else:
                row.locator("button[aria-label='More for this song'], button[title='More for this song']").first.click()
                time.sleep(1)
                print("menu:", page.locator(".menu .mi").all_inner_texts(), flush=True)
                shot("eq_song")
                page.keyboard.press("Escape")
                time.sleep(1)
            shot("audio_jukebox")
            print("jukebox row 1:", row.inner_text().replace("\n", " | "), flush=True)
            _close_top(page)
            page.wait_for_selector(".modal", state="detached", timeout=10000)
            page.locator("button:has-text('Sounds on shots')").first.click()
            page.wait_for_selector(".modal .aud-juke", timeout=20000)
            time.sleep(1)
            shot("shots_window")
            print("shots rows:", page.locator(".modal .aud-juke tbody tr").all_inner_texts(), flush=True)
            _close_top(page)
            side = json.load(open(os.path.join(project, ".staged_changes.json"), encoding="utf-8"))
            print("saved song 1 eq:", (side.get("jukebox") or {}).get("songs", [{}])[0].get("eq"), flush=True)
            api("ui.select_tab", "attract")
            time.sleep(3)
            card = page.locator("button:has-text('Add a sound')").first
            if card.count():
                card.scroll_into_view_if_needed()
                time.sleep(1)
            shot("attract_flipper")
            eqb = page.locator(".at-item").nth(1).locator("button:has-text('EQ')")
            if after and eqb.count():
                # the EQ window's Play away from the Audio tab: the page plays the EQ'd copy
                eqb.first.click()
                page.wait_for_selector(".modal >> text=EQ: ", timeout=10000)
                page.locator(".modal").last.locator("button:has-text('Play')").last.click()
                page.wait_for_function("window.__plays.some((s) => s.includes('eq-'))", timeout=30000)
                print("attract EQ play:", page.evaluate("window.__plays"), flush=True)
                _close_top(page)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:                                   # noqa: BLE001
            proc.kill()


if __name__ == "__main__":
    main()
