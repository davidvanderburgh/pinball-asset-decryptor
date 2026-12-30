"""PAD-2731 proof shots: a light show grows out of its song.

    python scripts/shot_pad2731.py <repo> <out_dir> before|after [fallout|gnr|spooky|bof|pb] [made|checks|ai]

Serves <repo> on a scratch project (Fallout LE 0.83 by default, else a maker's title; each card read in place) with a
made-up song that has quiet and loud parts and a drop. Presses Make it from the song, then gives Write with AI an
answer. Before: a spinner, then the finished show. After: stills on the way and a GIF of each at real speed, and the
checks: the grown show is the one the app makes, it is down within 3 s of the listening, a click ends it, a computer set
to reduced motion never moves, and coming back to the page does not play it again.
The parts after the game run apart, so they can run side by side (all three without one).
Needs Playwright (the user site-packages one) and the installed Edge.
"""
import io
import json
import math
import os
import random
import shutil
import site
import struct
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad2639 import BOF_SONG, IMAGES  # noqa: E402
from shot_pad2688 import G  # noqa: E402

FALLOUT = ("stern", r"Stern\spike3\fallout_le-0_83_0_spike3.Release.64G.sdcard-secure.raw", "audio/music_cat09_0000.wav")
SECS = 64
# (start, end, loudness): the song's parts
PARTS = [(0, 16, .14), (16, 32, .95), (32, 46, .16), (46, 60, 1.0), (60, 64, .25)]
# the app itself, its listening held for as long as a file named "hold" is there (to take a still of it)
LAUNCHER = """
import os, sys, time
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
from pinball_decryptor.plugins.stern import cab_auto as CA
was = CA.analyse
def analyse(*a, **k):
    while os.path.exists(%r):
        time.sleep(0.05)
    return was(*a, **k)
CA.analyse = analyse
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""
ANSWER = {
    "name": "Pink chorus", "loop": False,
    "blades": [("fade_in", 6000, "#4000a0", "#000000"), ("pulse", 6000, "#a040ff", "#200030"),
               ("sweep_up", 4000, "#ff40a0", "#200010"), ("strobe", 2000, "#ffffff", "#ff40a0"),
               ("solid", 6000, "#ff40a0", "#000000"), ("sweep_down", 8000, "#ff3000", "#400010"),
               ("fade_out", 10000, "#0050ff", "#000000"), ("sweep_up", 6000, "#00c0ff", "#000030"),
               ("pulse", 6000, "#ff0000", "#400000"), ("solid", 6000, "#ffd000", "#000000"),
               ("fade_out", 4000, "#ff7800", "#000000")],
    "speakers": [("solid", 12000, "#4000a0", "#000000"), ("chase_up", 4000, "#ff40a0", "#200010"),
                 ("chase_down", 16000, "#ff3000", "#400010"), ("pulse", 10000, "#0050ff", "#000018"),
                 ("chase_up", 6000, "#00c0ff", "#000030"), ("chase_up", 12000, "#ffb000", "#201000"),
                 ("fade_out", 4000, "#ffb000", "#000000")]}


def _song(path):
    rnd, rate = random.Random(3), 22050
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        out = bytearray()
        for i in range(SECS * rate):
            t = i / rate
            amp = next(a for s, e, a in PARTS if s <= t < e)
            beat = t % 0.5
            kick = math.exp(-14 * beat) * math.sin(2 * math.pi * 70 * beat)
            hat = math.exp(-60 * (t % 0.25)) * (rnd.random() * 2 - 1) * .5
            tune = .35 * math.sin(2 * math.pi * (220, 262, 330, 294)[int(t / 2) % 4] * t)
            out += struct.pack("<h", int(24000 * amp * max(-1, min(1, kick + hat + tune))))
        w.writeframes(bytes(out))


def _gif(page, path, act, secs, width=900):
    """*act*, then the cabinet and the show at real speed (each frame held as long as it took)."""
    from PIL import Image
    a, b = page.locator(".xl-stage").first.bounding_box(), page.locator(".xl-tl").first.bounding_box()
    # .xl-stage is the cabinet's card, and the timeline is in the card beside it
    x0, y0 = min(a["x"], b["x"]) - 6, a["y"]
    clip = {"x": x0, "y": y0, "width": b["x"] + b["width"] + 16 - x0, "height": max(a["y"] + a["height"], b["y"] + b["height"] + 60) - y0}
    act()
    shots, t0 = [], time.time()
    while time.time() - t0 < secs:
        shots.append((time.time(), page.screenshot(clip=clip)))
    ends = [at for at, _im in shots[1:]] + [time.time() + 0.9]
    ims = [Image.open(io.BytesIO(im)).convert("RGB") for _at, im in shots]
    ims = [im.resize((width, int(im.height * width / im.width)), Image.LANCZOS) for im in ims]
    ims[0].save(path, save_all=True, append_images=ims[1:], loop=0,
                duration=[max(20, int(1000 * (e - at))) for (at, _im), e in zip(shots, ends)])
    print("gif", os.path.basename(path), len(ims), "frames", os.path.getsize(path) // 1024, "KB", flush=True)


# In the page: when the listening ended, when each step had landed, and whether anything ever grew
WATCH = """() => {
  const w = window.__grow = { grew: false, spinner: false, heard: 0, down: 0, max: 0 };
  const look = () => {
    const now = performance.now(), on = !!document.querySelector(".xl-growing");
    if (document.querySelector(".xl-edit .spin, .xl-edit .spinner")) w.spinner = true;
    if (/Listening/.test((document.querySelector(".xl-edit .xl-grid") || {}).textContent || "")) w.heard = now;
    if (on) { w.grew = true; w.down = now; w.max = Math.max(w.max, document.querySelectorAll(".xl-dropping").length); }
    w.raf = requestAnimationFrame(look);
  };
  look();
}"""


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out, when = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    game = sys.argv[4] if len(sys.argv) > 4 else "fallout"
    parts = sys.argv[5:] or ["made", "checks", "ai"]
    mk, card, rel = FALLOUT if game == "fallout" else G[game]
    card, tag = os.path.join(IMAGES, card), "" if game == "fallout" else "_" + game
    base = r"C:\tmp\PAD-2731"
    os.makedirs(base, exist_ok=True)
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="shot-", dir=base)
    project, hold = os.path.join(scratch, game), os.path.join(scratch, "hold")
    song = os.path.join(project, *rel.split("/"))
    os.makedirs(os.path.dirname(song))
    _song(song)
    if mk == "bof":
        side = os.path.join(project, "pck", *(BOF_SONG + ".import").split("/"))
        os.makedirs(os.path.dirname(side))
        with open(side, "w", encoding="utf-8") as f:
            f.write('[remap]\nimporter="wav"\n\n[deps]\nsource_file="res://%s"\n' % BOF_SONG)
    sys.path.insert(0, repo)
    from pinball_decryptor.core.extract_source import write_extract_source
    from pinball_decryptor.plugins.stern import cab_auto as CA, cab_shows as CS
    write_extract_source(project, card)
    info = CA.analyse(song)
    print("song", CA.describe(info), [(s["kind"], s["start"], s["end"], s.get("drop")) for s in info["sections"]], flush=True)
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % (repo, hold))
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": mk, "manufacturers": {mk: {
            "extract_input": card, "extract_output": project, "write_assets": project}}}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python"),
           "PAD_%s_MODES_DIR" % mk.upper(): os.path.join(scratch, "modes")}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    lights = lambda: webui_shot.state(url).get("lights") or {}      # noqa: E731
    shot = lambda n: os.path.join(out, n)                           # noqa: E731
    moving = url + ("&" if "?" in url else "?") + "motion=1"
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            errors = []

            def open_page(**kw):
                page = browser.new_context(viewport={"width": 1600, "height": 1000}, **kw).new_page()
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
                page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                     " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
                page.goto(moving)
                page.wait_for_function("window.__padReady === true", timeout=60000)
                time.sleep(1.2)
                for b in page.get_by_role("button", name="Got it").all():
                    b.click()
                return page

            api("ui.pick_manufacturer", mk)
            time.sleep(1)
            api("ui.select_tab", "lights")
            x, end = {}, time.time() + 240
            while time.time() < end and not (x.get("lights") and x.get("songs") and not x.get("reading")
                                             and (mk != "stern" or x.get("stock") or x.get("stock_why"))):
                time.sleep(1)
                x = lights()
            stem = os.path.splitext(os.path.basename(BOF_SONG if mk == "bof" else rel))[0]
            own = next((str(s.get("id", s.get("slot"))) for s in x.get("songs") or []
                        if stem in str(s.get("label") or s.get("name")) or stem in str(s.get("path"))), None)
            print(game, "lights", len(x.get("lights") or []), "song", own, "why", x.get("why"), flush=True)
            api("lights.new_show", "rainbow", own)
            page = open_page()

            def make(style=0, pg=None):
                pg = pg or page
                pg.locator(".xl-edit button", has_text="Make it from the song").click()
                time.sleep(0.4)
                pg.locator(".menu button, [role=menuitem]").nth(style).click()

            def settled(pg=None):
                end = time.time() + 30
                while time.time() < end:
                    if not lights().get("making") and not (pg or page).locator(".xl-growing").count():
                        return
                    time.sleep(0.05)
                raise SystemExit("never settled")

            def steps(i=0):
                s = lights()["shows"][i]
                return {k: s[k] for k in CS.STEP_KEYS if k in s}

            def paste(how="Replace this show"):
                from pinball_decryptor.plugins.stern import cab_words as CW
                show = CS.norm_show(dict(ANSWER, blades=[CS.step(*s) for s in ANSWER["blades"]],
                                         speakers=[CS.step(*s) for s in ANSWER["speakers"]]))
                text = CW.show_json(show)
                page.locator(".xl-edit button", has_text="Write with AI").click()
                page.wait_for_selector(".xl-ai")
                time.sleep(1.2)
                page.locator(".xl-ai textarea").last.fill(text)
                time.sleep(0.3)
                return lambda: page.locator(".xl-ai button", has_text=how).click()

            if "made" in parts:
                open(hold, "w").close()
                make()
                time.sleep(1.4)
                page.screenshot(path=shot("%s_light-show-made%s.png" % (when, tag)))
                os.remove(hold)
            else:
                make()
            settled()
            time.sleep(0.5)
            if when == "before":
                paste()()
                time.sleep(0.25)
                page.screenshot(path=shot("before_light-show-ai.png"))
                browser.close()
                return

            if "made" in parts:
                # made from the button, watched and timed; the same steps as the app makes
                want = steps()
                api("lights.new_show", "blank", own)
                api("lights.delete", 0)
                time.sleep(0.6)
                page.evaluate(WATCH)
                make()
                settled()
                w = page.evaluate("window.__grow")
                assert w["grew"] and w["max"] > 5 and not w["spinner"], w
                assert w["down"] - w["heard"] < 3000, w
                assert steps() == want, "the grown show is another one"
                again, _i = CA.make(song, sorted(CA.STYLES, key=lambda k: k != lights()["styles"][0]["key"])[0], info=None)
                same = lambda a, b: [(s["fx"], s["ms"], s["a"], s["b"]) for s in a] == [(s["fx"], s["ms"], s["a"], s["b"]) for s in b]  # noqa: E731,E501
                assert mk != "stern" or all(same(again[k], want[k]) for k in ("blades", "speakers"))
                print("made: %d steps, down %.2f s after the listening" % (sum(map(len, want.values())), (w["down"] - w["heard"]) / 1000),
                      flush=True)

                # stills on the way: the heard parts, and steps half down
                make()
                time.sleep(0.9)
                page.screenshot(path=shot("scratch_beats%s.png" % tag))
                time.sleep(0.75)
                page.screenshot(path=shot("scratch_landing%s.png" % tag))
                settled()
                _gif(page, shot("after_light-show-made%s-motion.gif" % tag), lambda: make(2), 4.6)
                settled()
                page.screenshot(path=shot("scratch_done%s.png" % tag))

            if "checks" in parts:
                make()                                              # no tooltip over the motion, the mouse left where the menu was
                page.wait_for_selector(".xl-dropping")
                b = page.locator(".xl-back button").bounding_box()
                page.mouse.move(b["x"] + 20, b["y"] + 10)
                time.sleep(0.8)
                assert page.locator(".xl-growing").count() and not page.get_by_text("Puts back the steps").count(), "a tooltip"
                settled()
                # a click half way: the finished show at once
                make()
                page.wait_for_selector(".xl-dropping")
                page.locator(".xl-stage button").first.click()          # Play: it plays
                page.wait_for_function("!document.querySelector('.xl-growing')", timeout=200)
                assert page.locator(".xl-stage button", has_text="Pause").count(), "the click did not play"
                page.locator(".xl-stage button", has_text="Pause").click()
                print("a click ends it, and plays", flush=True)

                # another tab and back, and a page opened again: not played twice
                make()
                page.wait_for_selector(".xl-dropping")
                api("ui.select_tab", "extract")
                time.sleep(1)
                api("ui.select_tab", "lights")
                page.wait_for_selector(".xl-tl")
                page.evaluate(WATCH)
                time.sleep(1)
                assert not page.evaluate("window.__grow.grew"), "played again on coming back"
                page.reload()
                page.wait_for_selector(".xl-tl")
                page.evaluate(WATCH)
                time.sleep(1.5)
                assert not page.evaluate("window.__grow.grew"), "played again on a reload"
                print("not played again", flush=True)

                # reduced motion: at once
                calm = open_page(reduced_motion="reduce")
                calm.evaluate(WATCH)
                make(pg=calm)
                time.sleep(1.5)
                w = calm.evaluate("window.__grow")
                assert not w["grew"] and not w["spinner"], w
                print("reduced motion: at once", flush=True)
                calm.close()
                settled()

            if mk == "stern" and "ai" in parts:
                press = paste()
                press()
                time.sleep(1.75)
                page.screenshot(path=shot("after_light-show-ai.png"))
                settled()
                assert len(steps()["blades"]) == len(ANSWER["blades"])
                make()                                              # something else in its place first
                settled()
                press = paste()
                _gif(page, shot("after_light-show-ai-motion.gif"), press, 4.2)
                settled()
                press = paste("Add as a new show")
                page.evaluate(WATCH)
                press()
                time.sleep(0.6)
                settled()
                w = page.evaluate("window.__grow")
                assert w["grew"] and w["max"] == len(ANSWER["blades"]) + len(ANSWER["speakers"]), w
                assert len(lights()["shows"]) == 2
                print("AI: replaced and added, both grew", flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:                                           # noqa: BLE001
            proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
