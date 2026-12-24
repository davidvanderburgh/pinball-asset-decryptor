r"""PAD-2348: the Emulate tab while the game boots, on a real hidden, muted rig.

    python scripts/shot_pad2348.py <app tree> <out dir> <prefix> <project> <card> --rig N
        [--runs cold,warm,restart] [--reduced] [--truth truth.sh] [--no-gif]

Serves <app tree> on scratch settings and presses its own Start button.  "cold" is a full boot (the project's clip is
changed and the saved boot moved aside), "warm" a Stop and a Start with a changed clip, "restart" the Restart game
button.  For each run it writes <prefix>_emulate-<run>.png at the middle of the boot, one GIF of the boot panel at real
speed, and <run>.txt: every change the page showed and, with --truth, every change of the rig, on one clock.
"""
import argparse
import base64
import io
import json
import os
import shutil
import site
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = "import sys\nsys.path.insert(0, %r)\nif __name__ == '__main__':\n" \
           "    from pinball_decryptor.webui import host\n" \
           "    sys.argv = ['host'] + sys.argv[1:]\n    sys.exit(host.main())\n"
CLIP = "CloudLoop.mov"


def main():
    ap = argparse.ArgumentParser()
    for n in ("tree", "out", "prefix", "project", "card"):
        ap.add_argument(n)
    ap.add_argument("--rig", required=True)
    ap.add_argument("--runs", default="cold,warm")
    ap.add_argument("--reduced", action="store_true")
    ap.add_argument("--truth", default="")
    ap.add_argument("--truth-s", default="420", help="how long the rig itself is watched")
    ap.add_argument("--no-gif", action="store_true")
    ap.add_argument("--no-edits", action="store_true", help="Apply my replacements off")
    ap.add_argument("--hold", type=float, default=7, help="seconds to film after the boot is over")
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    scratch = os.path.join(out, "scratch")
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    launcher = os.path.join(scratch, "launcher.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % os.path.abspath(a.tree))
    settings = os.path.join(scratch, "settings.json")
    project = os.path.abspath(a.project)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "emulate_card": a.card,
                   "emulate_overrides": not a.no_edits, "emulate_savestates": True, "manufacturers": {"stern": {
                       "extract_output": project, "write_assets": project, "extract_input": a.card}}}, f)
    cfg = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfg)
    with open(os.path.join(cfg, "audio_ctl.json"), "w") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PAD_UI_NO_RIG": "", "PAD_UI_CAPTURE": "", "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": a.rig, "PAD_TICKET": "",
           "PAD_LABEL": "PAD-2348", "PAD_HIDDEN": "1", "PAD_AUDIO": "0"}
    _proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    api = lambda m, *x: webui_shot.api(url, m, *x)                  # noqa: E731
    state = lambda: webui_shot.state(url)["emulate"]                # noqa: E731
    clip = os.path.join(project, "video", CLIP)

    def button(want, limit=600):
        end = time.time() + limit
        while time.time() < end:
            b = state().get("run_btn") or {}
            if b.get("mode") == want and b.get("enabled"):
                return True
            time.sleep(0.4)
        print("no %s button: %s" % (want, state().get("run_btn")), flush=True)
        return False

    def touch(n):
        """Another take of the clip: a start then has an edit to put in."""
        raw = clip + ".orig"
        if not os.path.exists(raw):
            shutil.copy(clip, raw)
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", raw, "-t", "2", "-vf", "hue=h=%d,scale=680:-2" % (n * 40),
                        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-an", clip + ".mov"], check=True)
        os.replace(clip + ".mov", clip)

    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            ctx = browser.new_context(viewport={"width": 1400, "height": 950},
                                      reduced_motion="reduce" if a.reduced else "no-preference")
            page = ctx.new_page()
            page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url + ("&" if "?" in url else "?") + "motion=1")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.select_tab", "emulate")
            button("start")
            cdp = ctx.new_cdp_session(page)
            frames = []

            def frame(ev):
                frames.append((ev["metadata"]["timestamp"], ev["data"]))
                cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]})
            cdp.on("Page.screencastFrame", frame)
            for n, run in enumerate(a.runs.split(",")):
                touch(int(time.time()) % 8 + 1)
                if run == "cold":
                    # this rig slot's saved boot of the test card, moved aside.  By stdin: wsl.exe expands a
                    # command line's $names itself, to nothing
                    subprocess.run(["wsl.exe", "-d", "PAD-Runtime", "-u", "root", "--", "bash"], check=True, input=(
                        "cd /mnt/wsl/paddata/spike2/padslots/%d/root/saves/godzilla_le 2>/dev/null || exit 0\n"
                        "[ -e .boot ] || exit 0\n"
                        "d=aside-%d; mkdir $d && mv .boot .boot.* $d/\n" % (int(a.rig), time.time())).encode())
                if run != "restart" and not button("start", 60):
                    api("emulate.toggle")
                    button("start")
                lines, truth = [], None
                del frames[:]
                t0 = time.time()
                if a.truth:
                    truth = subprocess.Popen(["wsl.exe", "-d", "PAD-Runtime", "-u", "root", "--", "bash", a.truth, a.truth_s, a.rig],
                                             stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")

                    def read(pipe=truth.stdout, start=t0):
                        for ln in pipe:
                            when, _, words = ln.strip().partition(" ")
                            lines.append((float(when) - start, "RIG   " + words))
                    threading.Thread(target=read, daemon=True).start()
                cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 85, "everyNthFrame": 2})
                t0 = time.time()
                api("emulate.restart" if run == "restart" else "emulate.toggle")
                last, up_at, shot, box = None, None, False, None
                was_up = run != "restart"
                while time.time() - t0 < 1500:
                    s = state()
                    b = s.get("boot") or {}
                    now = (b.get("key"), tuple(x["key"] for x in b.get("steps") or ()), b.get("words"), b.get("failed"),
                           (s.get("vals") or {}).get("state"), (s.get("run_btn") or {}).get("label"))
                    if now != last:
                        if last and last[0] == "edits" and now[0] != "edits":
                            del frames[:-20]                        # minutes of encoding: film the boot itself
                        lines.append((time.time() - t0, "PAGE  %s" % (now,)))
                        last = now
                    label = (s.get("vals") or {}).get("state")
                    if label != "Game running":
                        was_up = True
                    if not shot and (b.get("key") in ("nodes", "saved") or (not b and "node boards" in (label or "").lower())):
                        page.wait_for_timeout(1300)
                        page.screenshot(path=os.path.join(out, "%s_emulate-%s.png" % (a.prefix, run)))
                        shot = True
                        card = page.locator(".boot-card")           # gone once the game runs: measured now
                        box = card.first.bounding_box() if card.count() else None
                    if was_up and label == "Game running" and up_at is None:
                        up_at = time.time()
                    if up_at and time.time() - up_at > a.hold:
                        break
                    if run != "restart" and time.time() - t0 > 5 and (s.get("run_btn") or {}).get("mode") == "start" \
                            and (s.get("run_btn") or {}).get("enabled"):
                        raise SystemExit("%s: the run ended before the game was up (see the session log)" % run)
                    page.wait_for_timeout(100)
                cdp.send("Page.stopScreencast")
                page.screenshot(path=os.path.join(out, "%s_emulate-%s-ready.png" % (a.prefix, run)))
                if truth:
                    truth.kill()
                with open(os.path.join(out, "%s_%s.txt" % (a.prefix, run)), "w", encoding="utf-8") as f:
                    for when, words in sorted(lines):
                        f.write("%6.2f %s\n" % (when, words))
                print("== %s: %d frames, up after %s" % (run, len(frames), up_at and round(up_at - t0, 1)), flush=True)
                if frames and box and not a.no_gif:
                    save_gif(list(frames), box, os.path.join(out, "%s_emulate-%s-motion.gif" % (a.prefix, run)))
                time.sleep(8)                                       # a fresh boot is saved now
            api("emulate.toggle")
            button("start", 60)
            browser.close()
    finally:
        with open(os.path.join(out, "%s_session.log" % a.prefix), "w", encoding="utf-8") as f:
            f.write("\n".join(ln for ln in _session_log(cfg)))
        webui_shot.stop_all()


def _session_log(cfg):
    try:
        with open(os.path.join(cfg, "logs", "session.log"), encoding="utf-8", errors="replace") as f:
            return f.read().splitlines()
    except OSError:
        return []


def save_gif(frames, box, path, width=500):
    """The page's own frames with their own times: the GIF runs as long as the boot did."""
    from PIL import Image
    pics, times = [], []
    # a strip of the lamp's own shades under each frame, cut off again: a few lit dots alone win no palette entry
    lamp = Image.new("RGB", (width, 48))
    for x in range(width):
        lamp.paste(tuple(int(v * (0.25 + 0.75 * (x // 50) / 9)) for v in (232, 163, 61)), (x, 0, x + 1, 48))
    for when, data in frames:
        if times and when - times[-1] < 0.08:
            continue
        im = Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")
        k = im.width / 1400
        im = im.crop([int(v * k) for v in (box["x"] - 6, box["y"] - 6, box["x"] + box["width"] + 6,
                                           box["y"] + box["height"] + 6)])
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
        wide = Image.new("RGB", (width, im.height + lamp.height))
        wide.paste(im, (0, 0))
        wide.paste(lamp, (0, im.height))
        pics.append(wide.quantize(96, dither=Image.Dither.NONE).crop((0, 0, width, im.height)))
        times.append(when)
    ms = [max(20, round((b - a) * 100) * 10) for a, b in zip(times, times[1:])] + [1500]
    pics[0].save(path, save_all=True, append_images=pics[1:], duration=ms, loop=0, optimize=True)
    print("gif", path, len(pics), "frames", round(sum(ms) / 1000, 1), "s", os.path.getsize(path) // 1024, "KB", flush=True)


if __name__ == "__main__":
    main()
