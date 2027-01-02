"""PAD-2720: Find voices gathering a real game's callouts, and a line moved to another voice, as looping GIFs.

    python scripts/shot_pad2720_motion.py <out-dir> <prefix> <project folder> [listening move]

The project should be a copy: its voices are found anew.  The listening is a real run of the real model; what it told the page
is kept with its times and then shown again at those times while the page's clock is stepped by hand (shot_pad2294_motion.py),
so the GIF runs at the run's own speed.  PAD_SHOT_REPO names an older checkout to film, PAD_SHOT_STILL=1 films with reduced
motion.  PAD_SHOT_MFR names the maker of the project (stern when not given), PAD_SHOT_CALLOUTS the folder
whose sounds are its callouts, for a project that was not auto-named.
"""
import json
import os
import shutil
import site
import sys
import tempfile
import time

import shot_pad2294 as S
import shot_pad2294_motion as M
import webui_shot

HOST = os.path.join(S.REPO, "scripts", "shot_pad2720_host.py")
STILL = os.environ.get("PAD_SHOT_STILL") == "1"
MAKER = os.environ.get("PAD_SHOT_MFR") or "stern"
CALLOUTS = os.environ.get("PAD_SHOT_CALLOUTS")
FRAME = 40


def serve(scratch, project):
    path = os.path.join(scratch, "settings_in.json")
    s = {"disclaimer_accepted": True, "getting_started_at_launch": False, "last_manufacturer": MAKER,
         "manufacturers": {MAKER: {"extract_output": project, "write_assets": project}}}
    if os.environ.get("PAD_SHOT_THEME"):
        s["theme"] = os.environ["PAD_SHOT_THEME"]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(s, f)
    # the voice model is in this PC's own cache; the run only reads it
    return webui_shot.start_server(path, scratch, app_cmd=[sys.executable, HOST], extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
        "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python"),
        "PAD_SHOT_REPO": os.environ.get("PAD_SHOT_REPO") or S.REPO})


def audio(url):
    return webui_shot.state(url)["audio"]


def wait(what, secs=300):
    end = time.time() + secs
    while not what():
        if time.time() > end:
            raise SystemExit("never came")
        time.sleep(0.2)


def opened(p, url):
    page = S.open_page(p, url, motion="0" if STILL else "1")
    if STILL:
        page.emulate_media(reduced_motion="reduce")
    page.evaluate("try { localStorage.setItem('pad.log.open', '0') } catch (e) {}")
    page.reload()
    page.wait_for_function("window.__padReady === true", timeout=60000)
    page.set_viewport_size({"width": 1280, "height": 1080})
    if page.get_by_text("Hide log").count():
        page.get_by_text("Hide log").click()
    webui_shot.api(url, "ui.select_tab", "audio")
    wait(lambda: not audio(url).get("scanning") and audio(url).get("rows"))
    if CALLOUTS:
        mine = [r["k"] for r in audio(url)["rows"] if r["k"].startswith(CALLOUTS)]
        webui_shot.api(url, "audio.menu_action", "settype_callouts", mine[0], mine)
    webui_shot.api(url, "audio.set_type", "Callouts")
    time.sleep(2)
    return page


def clip(page, more=400):
    b = page.locator(".aud-tools").bounding_box()
    return {"x": b["x"], "y": b["y"] - 4, "width": min(b["width"], 1280 - b["x"]), "height": min(b["height"] + more, 1080 - b["y"])}


def film_listening(page, url, out, prefix):
    start = audio(url)["voices"]
    webui_shot.api(url, "ui.shot_tape")
    webui_shot.api(url, "audio.voices_find")
    wait(lambda: audio(url)["voices"]["have"] and not audio(url)["voices"]["busy"])
    time.sleep(1)
    end = audio(url)
    tape = webui_shot.api(url, "ui.shot_tape")
    print("the run:", len(tape), "states over", round(tape[-1][0], 1), "s;", len(end["voices"]["options"]), "groups", flush=True)
    with open(os.path.join(os.path.dirname(out), "tape_%s.json" % prefix), "w", encoding="utf-8") as f:
        json.dump(tape, f)
    webui_shot.api(url, "ui.shot_put", True, {"voices": start})
    time.sleep(1.5)
    f = M.Film(page, clip(page), 0.8)
    f.start()
    f.still(500)
    f.at = 0
    mid = None

    def play(until):
        while f.at < until:
            page.evaluate("(ms) => __step(ms)", FRAME)
            page.clock.run_for(FRAME)
            f.at += FRAME
            f.grab(FRAME, True)
    n = 0
    for t, v in tape:
        play(t * 1000)
        n += 1
        webui_shot.api(url, "ui.shot_put", True, {"voices": v, "shot_n": n})
        f.until("window.__shotN() === %d" % n)
        if v["busy"] and v["total"] and v["done"] >= v["total"] * 0.6 and mid is None:
            play(f.at + 200)
            mid = page.screenshot(animations="allow")
    play(f.at + 2600)
    f.still(900)
    if mid:
        with open(os.path.join(out, "%s_audio-voices-listening.png" % prefix), "wb") as g:
            g.write(mid)
    return f


def film_move(page, url, out, prefix):
    """Two lines of the biggest voice go to a voice of their own, then one more."""
    page.locator(".aud-tblwrap .scroller").first.evaluate("(e) => { e.scrollTop = 0; }")
    webui_shot.api(url, "audio.sort", "voice")
    time.sleep(1.5)
    a = audio(url)
    label = a["voices"]["options"][0]["label"].rsplit(" (", 1)[0]
    mine = [r["k"] for r in a["rows"] if r.get("vo") == label]
    to = a["voices"]["options"][1]["value"]
    f = M.Film(page, clip(page), 0.8)
    f.start()
    f.still(700)
    shot = None
    for picks in (mine[1:4], mine[5:6]):
        webui_shot.api(url, "audio.select", picks)
        f.run(80)
        f.still(500)
        was = audio(url)["voices"]["options"]
        webui_shot.api(url, "audio.menu_action", "voice_to_" + to, picks[0], picks)
        wait(lambda: audio(url)["voices"]["options"] != was)
        time.sleep(0.4)
        page.clock.run_for(1)
        for i in range(2800 // FRAME):
            page.evaluate("(ms) => __step(ms)", FRAME)
            page.clock.run_for(FRAME)
            f.grab(FRAME, True)
            if i == 9 and shot is None:
                shot = page.screenshot(animations="allow")
        f.still(500)
    with open(os.path.join(out, "%s_audio-voices-move.png" % prefix), "wb") as g:
        g.write(shot)
    return f


def main():
    out, prefix, project = os.path.abspath(sys.argv[1]), sys.argv[2], os.path.abspath(sys.argv[3])
    names = sys.argv[4:] or ["listening", "move"]
    os.makedirs(out, exist_ok=True)
    if "listening" in names:
        from pinball_decryptor.core.checksums import VOICE_PRINTS, VOICES_FILE
        for n in (VOICE_PRINTS, VOICES_FILE):
            if os.path.exists(os.path.join(project, n)):
                os.remove(os.path.join(project, n))
    scratch = tempfile.mkdtemp(prefix="PAD-2720-")
    proc, url = serve(scratch, project)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            webui_shot.api(url, "ui.pick_manufacturer", MAKER)
            for name in names:
                page = opened(p, url)
                page.evaluate("""async () => { const m = await import('/static/js/core/store.js');
                  window.__shotN = () => (m.state.audio || {}).shot_n; }""")
                film = globals()["film_" + name](page, url, out, prefix)
                film.save(os.path.join(out, "%s_audio-voices-%s-motion.gif" % (prefix, name)), False)
                webui_shot.api(url, "ui.shot_put", False, {})
                page.context.browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.path.insert(0, S.REPO)
    main()
