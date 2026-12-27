"""PAD-2548: the year recap, as stills, as a looping GIF of its page, and as the video it saves.

    python scripts/shot_pad2548.py <out-dir> before|after [stills open video check]

"stills" writes <prefix>_play_stats.png and, after, after_year_recap.png and after_year_recap_more.png; "open" films the
recap opening; "video" turns the saved MP4 into after_year_video-motion.gif and two stills; "check" plays that MP4 in the
browser.  The games are made up (always the same ones) and written as real recordings of three machines, a Spike 2, a
Spike 3 and a Jersey Jack, so the page reads, counts and draws them the way it does an owner's.  No real history is
touched.  How long the first and the second opening took is printed.
"""
import json
import os
import random
import shutil
import site
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(REPO, "scripts"), os.path.join(REPO, "tests"), REPO]

YEAR = 2026
PEOPLE = [("DAV", 1.3), ("MIA", 1.0), ("BOB", .7), ("ZOE", .85)]
MACHINES = [{"id": "id-godzilla", "address": "192.0.2.77", "label": "Godzilla LE at 192.0.2.77"},
            {"id": "id-fallout", "address": "192.0.2.78", "label": "Fallout LE at 192.0.2.78"},
            {"id": "id-godfather", "address": "192.0.2.79", "label": "The Godfather at 192.0.2.79"}]


# ---- a year of recordings ----------------------------------------------------------------------------------------------
def stern_game(T, F, P, title, start, rnd, loved):
    """One game of *title* as the machine's recorder writes it."""
    up = lambda ms, p: T.rec(ms, F.MARK, F.MARK_PLAYER_UP, p, 0, ms)                  # noqa: E731
    who = rnd.sample(PEOPLE, rnd.choice((1, 1, 2, 2, 3)))
    shots = P.shot_map(P.switch_names(title))
    out, ms = T.head(title=title, start=start) + T.mark(1000, F.MARK_GAME_START, start + 1), 1000
    scores = [0] * len(who)
    for ball in range(1, 4):
        for p, (_, good) in enumerate(who, 1):
            out += up(ms + 10, p) + T.mark(ms + 20, F.MARK_BALL_START, ball)
            ms += 2500
            for _ in range(int(good * rnd.uniform(25, 90))):
                s = rnd.choices(shots, [loved[x["name"]] for x in shots])[0]
                if s["enter"] and s["made"]:
                    out += T.hit(s["enter"], ms)
                    if rnd.random() < .35 + .25 * good:
                        out += T.hit(s["made"], ms + 700)
                else:
                    out += T.hit(s["made"] or s["enter"], ms)
                scores[p - 1] += int(rnd.lognormvariate(14.5, 1.1)) * 10
                ms += rnd.randint(1200, 4200)
            out += T.mark(ms, F.MARK_BALL_END, p)
    for p, v in enumerate(scores, 1):
        out += T.rec(ms + 500, F.SCORE, p, 0, v & 0xffffffff, v >> 32)
    if rnd.random() > .04:                                                            # now and then one is cut short
        out += T.mark(ms + 500, F.MARK_GAME_OVER)
    for p, (name, _) in enumerate(who, 1):
        out += T.who(ms + 900 + p, p, F.PLAYER_INITIALS, name)
    return out, ms // 1000


def write_year(root, year=YEAR, evenings=92, until=None):
    """Three machines' recordings of a year under *root*.  How many games."""
    import test_pad2490_trace_history as J
    import test_play_stats as T
    from pinball_decryptor.core import flight_record as F, play_stats as P, trace_record as TR
    rnd = random.Random(2548)
    loved = {t: {s["name"]: rnd.random() ** 2 * 6 + .2 + 3 * bool(s["made"] and s["enter"])
                 for s in P.shot_map(P.switch_names(t))} for t in ("godzilla_le", "fallout_le")}
    first = time.mktime((year, 1, 1, 20, 0, 0, 0, 0, -1))
    days = sorted(rnd.sample(range(3, 355), evenings))
    big, n = days[len(days) * 2 // 3], 0
    for m in MACHINES:
        os.makedirs(os.path.join(root, m["id"]))
    for day in days:
        at = int(first + day * 86400 + rnd.randint(-5400, 5400))
        for _ in range(13 if day == big else rnd.choice((1, 2, 3, 4, 5, 6, 8))):
            if until and at > until:
                break
            which = rnd.choices(("id-godzilla", "id-fallout", "id-godfather"), (6, 3, 2))[0]
            if which == "id-godfather":
                scores = [rnd.randint(90, 900) * 1000 for _ in range(rnd.choice((1, 2)))]
                text = J.a_game("jjp", n, at, scores=scores, length=rnd.randint(150, 700) * 1000,
                                shots=((20, 21),) * rnd.randint(2, 11) + ((20,),) * rnd.randint(1, 6))
                blob, took = TR.split(text.encode(), live=False)[0][0][1], 500
            else:
                blob, took = stern_game(T, F, P, {"id-godzilla": "godzilla_le"}.get(which, "fallout_le"), at, rnd,
                                        loved[{"id-godzilla": "godzilla_le"}.get(which, "fallout_le")])
            with open(os.path.join(root, which, "%d-000.rec" % at), "wb") as f:
                f.write(blob)
            n, at = n + 1, at + took + rnd.randint(60, 500)
    return n


# ---- the app -----------------------------------------------------------------------------------------------------------
def app():
    from pinball_decryptor.core import machine_history as MH, play_stats as P
    from pinball_decryptor.webui import compat, host
    from pinball_decryptor.webui.tabs import play_stats as tab
    with open(os.environ["PAD_SHOT_PICTURE"], encoding="utf-8") as f:
        gz = json.load(f)
    MH.root = lambda: os.environ["PAD_SHOT_HISTORY"]
    P.picture = lambda title: gz if title == "godzilla_le" else None
    tab.machines = lambda extra=(): MACHINES
    compat.filedialog.asksaveasfilename = lambda **kw: os.environ["PAD_SHOT_MP4"]
    compat.messagebox.askyesno = lambda *a, **kw: False
    return host.main(["--serve"])


# ---- the pictures ------------------------------------------------------------------------------------------------------
def video_gif(mp4, out, seconds=None, fps=15, size=(640, 360)):
    """The video at its real speed, small enough for the ticket."""
    import subprocess
    from pinball_decryptor.core.audio import find_ffmpeg
    cut = ["-t", str(seconds)] if seconds else []
    subprocess.run([find_ffmpeg(), "-y", "-loglevel", "error", "-i", mp4, *cut, "-vf",
                    "fps=%d,scale=%d:%d:flags=area,split[a][b];[a]palettegen=max_colors=24[p];[b][p]paletteuse=dither=none"
                    % (fps, *size), "-loop", "0", out], check=True)


def main():
    import webui_shot
    import shot_pad2294_motion as M
    out_dir, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    held = "a.effect.target.classList.contains('held')"
    assert held in M.DRIVE
    M.DRIVE = M.DRIVE.replace(held, "(%s || a.effect.target.closest('.ps-wait'))" % held)
    # an animation that keeps its last frame is still listed when it is over: without this the recorder plays it again
    for old, new in (("if (!born.has(a))", "if (!born.has(a) && !over.has(a))"), ("let now = 0;", "const over = new WeakSet(); let now = 0;"),
                     ("a.finish();", "a.finish(); over.add(a);")):
        assert old in M.DRIVE
        M.DRIVE = M.DRIVE.replace(old, new)
    names = sys.argv[3:] or (["stills"] if prefix == "before" else ["stills", "open", "video", "check"])
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2548-")
    mp4, history = os.path.join(scratch, "My year in pinball.mp4"), os.path.join(scratch, "history")
    os.makedirs(history)
    print("games written:", write_year(history), flush=True)
    settings = os.path.join(scratch, "settings_in.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False, "theme": "dark"}, f)
    proc, url = webui_shot.start_server(settings, scratch, extra_env={
        "PYTHONPATH": os.pathsep.join([REPO, site.getusersitepackages()]), "PAD_SHOT_HISTORY": history,
        "PAD_SHOT_PICTURE": os.path.join(os.environ["APPDATA"], "pinball_decryptor", "machine_names",
                                         "godzilla_le.playfield.json"),
        "PAD_SHOT_MP4": mp4, "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
        "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")},
        app_cmd=[sys.executable, os.path.abspath(__file__), "--app"])

    def state():
        return webui_shot.state(url)["playstats"]

    def wait(what, most=120):
        t = time.time()
        while not what(state()):
            if time.time() - t > most:
                raise SystemExit("never came")
            time.sleep(.05)
        return time.time() - t

    def shoot(page, name):
        page.screenshot(path=os.path.join(out_dir, "%s_%s.png" % (prefix, name)))
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            browser = p.chromium.launch(channel="msedge")

            def new_page(motion=False):
                page = browser.new_page(viewport={"width": 1440, "height": 1000})
                page.set_default_timeout(20000)
                page.errors = []
                page.on("pageerror", lambda e: page.errors.append(str(e)))
                page.add_init_script("localStorage.setItem('pad.hint.mymachines', '1')")
                if motion:
                    page.clock.install()
                page.goto(url + ("&" if "?" in url else "?") + ("motion=1" if motion else ""))
                page.wait_for_function("window.__padReady === true", timeout=60000)
                if page.get_by_text("Hide log").count():
                    page.get_by_text("Hide log").first.click()
                return page
            if prefix == "after":                             # the recap first of all: nothing is counted yet
                webui_shot.api(url, "playstats.recap_open")
                early = wait(lambda s: s["recap"] and s["recap"]["games"])
                print("recap, never counted: first numbers %.1f s, all of it %.1f s" % (
                    early, early + wait(lambda s: not s["recap"]["left"] and not s["recap_busy"])), flush=True)
                webui_shot.api(url, "playstats.recap_close")
                t = time.time()
                webui_shot.api(url, "playstats.recap_open")
                wait(lambda s: s["recap"] and not s["recap"]["left"])
                print("recap, counted before: %.1f s" % (time.time() - t), flush=True)
                webui_shot.api(url, "playstats.recap_close")
            webui_shot.api(url, "ui.select_tab", "playstats")
            webui_shot.api(url, "playstats.pick_machine", "id-godzilla")
            wait(lambda s: s["page"] and s["page"]["games"] and not s["busy"])
            if "stills" in names:
                page = new_page()
                page.wait_for_selector(".ps-tiles")
                time.sleep(2)
                shoot(page, "play_stats")
                if prefix == "after":
                    page.get_by_text("Show my year").click()
                    page.wait_for_selector(".yr-tiles")
                    time.sleep(3)
                    shoot(page, "year_recap")
                    page.evaluate("document.querySelector('.page').scrollTo(0, 99999)")
                    time.sleep(2)
                    shoot(page, "year_recap_more")
                    webui_shot.api(url, "playstats.recap_close")
                print("page errors:", page.errors)
                page.close()
            if "open" in names:
                page = new_page(motion=True)
                page.wait_for_selector(".ps-tiles")
                b = page.locator(".ps-page").bounding_box()
                f = M.Film(page, {"x": b["x"], "y": b["y"], "width": b["width"], "height": min(b["height"], 1000 - b["y"])}, .62)
                f.many = False
                f.start()
                f.still(900)
                webui_shot.api(url, "playstats.recap_open")
                f.until("!!document.querySelector('.yr-tiles')")
                f.run(2200)
                f.still(1500)
                f.save(os.path.join(out_dir, "after_year_recap-motion.gif"), False)
                print("page errors:", page.errors)
                page.close()
                webui_shot.api(url, "playstats.recap_close")
            if "video" in names or "check" in names:
                webui_shot.api(url, "playstats.recap_open")
                wait(lambda s: s["recap"] and not s["recap"]["left"] and not s["recap_busy"])
                t = time.time()
                webui_shot.api(url, "playstats.recap_save")
                while not os.path.isfile(mp4) and time.time() - t < 300:
                    time.sleep(.2)
                print("video written in %.1f s, %d bytes" % (time.time() - t, os.path.getsize(mp4)), flush=True)
                time.sleep(1)
                shutil.copy(mp4, os.path.join(out_dir, "year_video.mp4"))
            if "video" in names:
                gif = os.path.join(out_dir, "after_year_video-motion.gif")
                video_gif(mp4, gif)
                print("gif", os.path.getsize(gif))
            if "check" in names:                              # the browser plays it, sound and all
                page = browser.new_page()
                page.goto("about:blank")
                page.set_content("<video muted></video><input type=file>")
                page.set_input_files("input", mp4)
                print("played:", page.evaluate("""async () => { const v = document.querySelector('video');
                  v.src = URL.createObjectURL(document.querySelector('input').files[0]); await v.play();
                  await new Promise((r) => setTimeout(r, 2500));
                  return { at: v.currentTime, long: v.duration, w: v.videoWidth, h: v.videoHeight, error: v.error }; }"""))
            browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(app() if "--app" in sys.argv else main())
