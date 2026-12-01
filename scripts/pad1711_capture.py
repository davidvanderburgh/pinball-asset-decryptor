"""PAD-1711: the Godzilla showcase video modes played in the app's own player, shot and filmed.

    python scripts/pad1711_capture.py <modes dir> <out dir> [--only <folder>] [--stills] [--fps 30]

<modes dir> is what scripts/make_godzilla_video_modes.py wrote. A scratch Godzilla project gets the modes; the
engine's bot wins each on the pack the app and the machine both play (its buttons are kept as <out>/<folder>.inputs
with <folder>.run.json: the native END, events and sound cues); the app is served from this tree and each mode is
opened in the Video modes tab's player, which replays those buttons.

  --stills   two shots a phase (<folder>_<phase>_a.png, _b.png) instead of a film
  otherwise  <folder>.mp4: every frame drawn by the player with the engine stepped by this script (so the film is
             exactly the play, at 60 steps a second whatever this computer's speed), the mode's clips seeked frame
             by frame, and the play's own sounds mixed from its cues; the replay must end on the native hash.

Needs Playwright with the installed Edge, ffmpeg and numpy.
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import wave

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import shot_pad232 as S  # noqa: E402
import webui_shot  # noqa: E402

CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"
RATE = 32000
MAX = 30000
DUCK = 0.35


def project_with(modes_dir, scratch, only=""):
    project = os.path.join(scratch, "GZ 1.16 LE Extract")
    os.makedirs(os.path.join(project, "modes"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.16.0"}, f)
    names = []
    for n in sorted(os.listdir(modes_dir)):
        if os.path.isfile(os.path.join(modes_dir, n, "video_mode.json")) and (not only or only == n):
            shutil.copytree(os.path.join(modes_dir, n), os.path.join(project, "modes", n))
            names.append(n)
    return project, names


def bot_run(project, folder, out, seed=None):
    """The bot's winning buttons on the machine's pack: {"end", "events", "cues", "sounds", "phases", "inputs"}."""
    from pinball_decryptor.core.video_mode import document as D, harness as Hs
    from pinball_decryptor.plugins.stern import video_mode_build as VMB
    md = os.path.join(project, "modes", folder)
    doc = D.load(os.path.join(md, "video_mode.json"))
    comp, _ = VMB.compile_for_machine(md, doc)
    assert comp.ok, comp.problems
    pack = os.path.join(out, folder + ".pack")
    with open(pack, "wb") as f:
        f.write(comp.pack)
    runner = Hs.native_runner() or Hs.wasm_runner()
    inputs = os.path.join(out, folder + ".inputs")
    seed = doc.get("seed", 1) if seed is None else seed      # the app's player plays the document's seed
    import pad1745_play                                 # PAD-1745: modes the bot cannot play well have a planned play
    plan = pad1745_play.PLANS.get(folder)
    if plan:
        with open(inputs, "wb") as f:
            f.write(plan(runner, pack, doc, seed))
        txt = Hs.run_engine(runner, pack, ["--seed", str(seed), "--inputs", inputs, "--max", str(MAX)])
    else:
        txt = Hs.run_engine(runner, pack, ["--seed", str(seed), "--bot", "--record", inputs, "--max", str(MAX)])
    events, cues, _, end = Hs.parse(txt)
    run = {"end": end, "events": events, "cues": cues, "seed": seed,
           "sounds": [dict(s) for s in doc["assets"].get("sounds", [])], "phases": [p["id"] for p in doc["phases"]],
           "inputs": inputs, "title": doc["title"]}
    with open(os.path.join(out, folder + ".run.json"), "w", encoding="utf-8") as f:
        json.dump(run, f)
    return run


def spans(run):
    """[(phase id, first play step, last step)] and [(clip start, clip end)] from the run's events."""
    ph, clips, at, cat = [], [], None, None
    for step, typ, a, _b, _c in run["events"]:
        if typ == 1:
            cat = step
        elif typ == 2 and cat is not None:
            clips.append((cat, step))
            cat = None
        elif typ == 3:
            at = (run["phases"][a], step)
        elif typ in (4, 5) and at:
            ph.append((at[0], at[1], step))
            at = None
    return ph, clips


# ---- the play's sounds, mixed from its cues ----------------------------------------------------------------------
def _load(path):
    if path.lower().endswith(".wav"):
        with wave.open(path, "rb") as w:
            assert w.getframerate() == RATE and w.getnchannels() == 1, path
            return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768.0
    raw = subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-i", path, "-f", "s16le", "-ac", "1", "-ar", str(RATE), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0


def mix(md, run, path, music_on=True):
    """The sound of the play: each music bed from its cue to the next (looped, faded), ducked under the sounds that
    ask for it, every effect at its cue's step. A plain mix of what the app's player would play.
    music_on=False leaves every bed out: the effects alone, for a cut that lays one tune of its own under them."""
    steps = int(run["end"]["steps"])
    n = int(steps / 60.0 * RATE) + RATE
    music, fx, duck = np.zeros(n, np.float32), np.zeros(n, np.float32), np.ones(n, np.float32)
    snd = run["sounds"]
    buf = {i: _load(os.path.join(md, *s["file"].split("/"))) for i, s in enumerate(snd)}
    beds = [(s, i, fade) for s, i, op, _d, fade in run["cues"] if op == 1] + \
           [(s, -1, fade) for s, i, op, _d, fade in run["cues"] if op == 2]
    if not music_on:
        beds = []
    beds.sort()
    beds.append((steps, -1, 30))
    for (s0, i, fade), (s1, _i, fade1) in zip(beds, beds[1:]):
        if i < 0:
            continue
        a, b = int(s0 / 60.0 * RATE), min(n, int(s1 / 60.0 * RATE) + int(max(1, fade1) / 60.0 * RATE))
        x, sd = buf[i], snd[i]
        ln = b - a
        if sd.get("loop"):
            ls = int(float(sd.get("loop_start_s", 0)) * RATE)
            body = x[ls:] if ls < len(x) else x
            reps = int(np.ceil(max(0, ln - len(x)) / max(1, len(body)))) + 1
            x = np.concatenate([x] + [body] * reps)
        seg = np.zeros(ln, np.float32)
        m = min(ln, len(x))
        seg[:m] = x[:m]
        fi, fo = int(max(1, fade) / 60.0 * RATE), int(max(1, fade1) / 60.0 * RATE)
        seg[:min(fi, ln)] *= np.linspace(0, 1, min(fi, ln))
        seg[max(0, ln - fo):] *= np.linspace(1, 0, min(fo, ln))
        music[a:b] += seg * float(sd.get("volume", 1.0))
    until = {}
    for s, i, op, dk, _fade in run["cues"]:
        if op in (1, 2) or (not music_on and snd[i].get("role") == "music"):
            continue
        sd, x = snd[i], buf[i]
        now = s / 60.0
        if sd.get("role") != "callout" and until.get(i, -1) > now:      # the player's rule: not over itself
            continue
        until[i] = now + len(x) / RATE
        a = int(now * RATE)
        m = min(len(x), n - a)
        if m <= 0:
            continue
        fx[a:a + m] += x[:m] * float(sd.get("volume", 1.0))
        if dk:
            duck[a:a + m] = DUCK
    k = int(0.08 * RATE)                                               # the duck eases in and out
    duck = np.convolve(duck, np.ones(k) / k, mode="same")
    outp = np.tanh((music * duck * 0.8 + fx * 0.9) * 1.1)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(outp, -1, 1) * 30000).astype("<i2").tobytes())
    return path


# ---- the app ---------------------------------------------------------------------------------------------------
TAKE_OVER = """() => { const r = window.__vmPlayer.run; r.frame = function () {}; r.sounds.setOn && r.sounds.setOn(false); return r.e.stepNo(); }"""
ADVANCE = """async ([n, scale]) => {
  const r = window.__vmPlayer.run;
  for (let k = 0; k < n && r.alive; k++) r.step();
  r.draw(performance.now());
  const v = document.querySelector('.vmp-clip video');
  if (r.clip && v && !v.hidden) {
    v.pause();
    if (v.readyState < 1) await new Promise((res) => { v.addEventListener('loadedmetadata', res, { once: true }); setTimeout(res, 1500); });
    const t = Math.max(0, Math.min((v.duration || 2.6) - 0.04, (r.e.stepNo() - r.clip.at) / 60 * scale));
    if (Math.abs(v.currentTime - t) > 0.001) {
      await new Promise((res) => { v.addEventListener('seeked', res, { once: true }); v.currentTime = t; setTimeout(res, 400); });
    }
  }
  await new Promise((res) => requestAnimationFrame(() => requestAnimationFrame(res)));
  return { alive: r.alive, step: r.e.stepNo(), clip: !!r.clip, verdict: r.verdict };
}"""


def _wait(url, ok, what, seconds=90):
    t0 = time.time()
    while time.time() - t0 < seconds:
        s = webui_shot.state(url).get("vmodes") or {}
        if ok(s):
            return s
        time.sleep(0.5)
    raise SystemExit("timed out waiting for " + what)


def open_player(pg, url, folder, run):
    webui_shot.api(url, "ui.select_tab", "vmodes")
    webui_shot.api(url, "vmodes.select", folder)
    _wait(url, lambda s: s.get("slug") == folder and s.get("pictures"), "mode " + folder)
    time.sleep(1.5)
    hide = pg.get_by_text("Hide log")
    if hide.count():
        hide.first.click()
        time.sleep(0.5)
    pg.click(".vm-page .pagehead button:has-text('Play')")
    pg.wait_for_function("window.__vmPlayer && window.__vmPlayer.ready", timeout=60000)
    time.sleep(1.0)
    pg.evaluate(TAKE_OVER)
    with open(run["inputs"], "rb") as f:
        rec = {"seed": run["seed"], "level": 0, "card": None, "data": base64.b64encode(f.read()).decode("ascii"),
               "hash": run["end"]["hash"], "steps": int(run["end"]["steps"])}
    pg.evaluate("rec => window.__vmPlayer.replay(rec)", rec)
    pg.evaluate(TAKE_OVER)


def clip_scale(md, run):
    """How much faster a clip's file is shown than it runs: its length over the steps the play gave it."""
    _ph, clips = spans(run)
    if not clips:
        return 1.0
    return 2.6 / max(0.5, (clips[0][1] - clips[0][0]) / 60.0)


def stills(pg, folder, run, out, scale):
    ph, _ = spans(run)
    stage = pg.locator(".vmp-stage")
    marks = []
    for pid, a, b in ph:
        marks += [(a + int((b - a) * 0.45), pid + "_a"), (a + int((b - a) * 0.8), pid + "_b")]
    marks.insert(0, (45, "intro"))
    at = pg.evaluate("window.__vmPlayer.run.e.stepNo()")
    for step, name in sorted(marks):
        while at < step:
            n = min(120, step - at)
            at = pg.evaluate(ADVANCE, [n, scale])["step"]
        p = os.path.join(out, "%s_%s.png" % (folder, name))
        stage.screenshot(path=p)
        print("shot", p, "step", at, flush=True)


def film(pg, folder, run, md, out, scale, fps):
    per = 60 // fps
    stage = pg.locator(".vmp-stage")
    silent = os.path.join(out, folder + ".silent.mp4")
    ff = subprocess.Popen([shutil.which("ffmpeg"), "-v", "error", "-y", "-f", "image2pipe", "-c:v", "png", "-r", str(fps), "-i", "-",
                           "-vf", "crop=in_w:in_h-4:0:4,scale=1360:768:flags=lanczos", "-c:v", "libx264", "-preset", "slow", "-crf", "17",
                           "-pix_fmt", "yuv420p", silent], stdin=subprocess.PIPE)
    t0, frames, st = time.time(), 0, {"alive": True}
    ff.stdin.write(stage.screenshot(type="png"))
    frames += 1
    while st["alive"]:
        st = pg.evaluate(ADVANCE, [per, scale])
        ff.stdin.write(stage.screenshot(type="png"))
        frames += 1
        if frames % 300 == 0:
            print("  %s frame %d step %d (%.0f s)" % (folder, frames, st["step"], time.time() - t0), flush=True)
    for _ in range(fps):                                 # hold the last frame a second
        ff.stdin.write(stage.screenshot(type="png"))
    ff.stdin.close()
    if ff.wait():
        raise SystemExit("ffmpeg failed on " + silent)
    v = st.get("verdict") or {}
    print("replay", folder, json.dumps(v), "native", run["end"]["hash"], flush=True)
    wav = mix(md, run, os.path.join(out, folder + ".wav"))
    final = os.path.join(out, folder + ".mp4")
    subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-y", "-i", silent, "-i", wav, "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                    "-shortest", "-movflags", "+faststart", final], check=True)
    os.remove(silent)
    print("film", final, "%.1f MB" % (os.path.getsize(final) / 1e6), "same as native" if v.get("same") else "DIFFERS", flush=True)
    return bool(v.get("same"))


def main():
    modes_dir, out = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
    fps = int(sys.argv[sys.argv.index("--fps") + 1]) if "--fps" in sys.argv else 30
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1711-")
    project, names = project_with(modes_dir, scratch, only)
    runs = {}
    for n in names:
        runs[n] = bot_run(project, n, out)
        print(n, "native", runs[n]["end"], flush=True)
        assert runs[n]["end"].get("outcome") == "1", (n, runs[n]["end"])
    proc, url = S._serve(REPO, scratch, project)
    ok = True
    try:
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            pg = b.new_page(viewport={"width": 2300, "height": 1300})
            pg.on("pageerror", lambda e: print("PAGE ERROR:", e, flush=True))
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=90000)
            pg.evaluate("localStorage.setItem('pad.vmode.tour_seen', '1')")
            for n in names:
                md = os.path.join(project, "modes", n)
                open_player(pg, url, n, runs[n])
                box = pg.locator(".vmp-stage").bounding_box()
                print(n, "stage box", box, flush=True)
                scale = clip_scale(md, runs[n])
                if "--stills" in sys.argv:
                    stills(pg, n, runs[n], out, scale)
                else:
                    ok = film(pg, n, runs[n], md, out, scale, fps) and ok
                pg.keyboard.press("Escape")
                time.sleep(1.0)
            b.close()
    finally:
        proc.terminate()
        shutil.rmtree(scratch, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
