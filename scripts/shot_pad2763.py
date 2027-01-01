r"""PAD-2763 proof: Save a video shows the game being filmed. Drives the real app's page and keeps what it shows.

    python scripts/shot_pad2763.py <app tree> <work dir> <spec.json>

The spec: {"maker": "stern"|"jjp"|"spooky"|"ap"|..., "logs": zip, "game": index or null, "from": "m:ss", "to": "m:ss",
"cards": [card files to look among], "kept": folder (a stand-in rig: a run's kept files, at "speed" times normal) or
"" (the real rig), "stop_at": "" | "way" | "rec" | "draw", "label": "PAD-2763", "env": {}, "theme": "light",
"width": window width, "most": seconds to wait,
"image": the disk image picked on the tab, for a maker whose card is an update over one}.

Into <work dir>: frames/<ms>.jpg (the card, about 8 a second), log.jsonl (each frame's state: the page's line and
picture, the app's clip state, the rig's own state file), result.json. None of the spec's files are in the repo.
"""
import json
import os
import shutil
import site
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

NS = {"stern": "emulate"}

RIG = r'''
import glob, json, os, shutil, sys, time
kept, out, state, a, b, start, k = sys.argv[1:4] + [int(x) for x in sys.argv[4:7]] + [float(sys.argv[7])]
ctl = os.path.join(out, "swreplay.ctl")
print("[replay 1 ms] rig 1 (x)\n[replay 2 ms] handing the game the record", flush=True)
time.sleep(3)
at, t = float(a - 12000), time.monotonic()
looks = sorted(glob.glob(os.path.join(kept, "looks", "*.jpg")))
n = 0
while at < b + 1500:
    now = time.monotonic(); at += (now - t) * 1000 * k; t = now; n += 1
    if os.path.exists(ctl) and "stop" in open(ctl).read():
        sys.exit(5)
    with open(state + ".t", "w") as f:
        json.dump(dict(phase="feeding", at=int(at), at_s=(at - start) / 1000, mono=now, speed=k, paused=False, fed=60,
                       edges=106, total=106), f)
    try:
        os.replace(state + ".t", state)
        if looks:
            shutil.copy(looks[n % len(looks)], out + "/clip_live.t")
            os.replace(out + "/clip_live.t", out + "/clip_live.jpg")
    except OSError:
        pass
    time.sleep(0.2)
for n in os.listdir(kept):
    p = os.path.join(kept, n)
    if os.path.isfile(p) and n not in ("ctl", "state", "state.json", "swreplay.state", "swreplay.ctl"):
        shutil.copy2(p, out)
print("[replay 9 ms] done (rig 1 given back)", flush=True)
'''

LAUNCHER = r'''
import json, os, subprocess, sys
SPEC = json.load(open(%(spec)r, encoding="utf-8"))
sys.path.insert(0, SPEC["tree"])
from pinball_decryptor.core import machine_replay as MRP
from pinball_decryptor.webui import emulate_clip, emulate_jjp_replay as JR, emulate_replay as ER, host, window
import importlib
T = importlib.import_module("pinball_decryptor.webui.tabs.emulate" + ("" if SPEC["maker"] == "stern" else "_" + SPEC["maker"]))

ER.replay_dir = JR.replay_dir = lambda: SPEC["replays"]
classes = [c for c in vars(T).values() if isinstance(c, type) and hasattr(c, "mreplay_pick")
           and hasattr(c, "_popen")]
for cls in classes:
    cls._mr_ask = lambda self: SPEC["logs"]
    if SPEC["cards"]:
        was = getattr(cls, "_mr_also", None)
        cls._mr_also = lambda self, g: list(SPEC["cards"])
    if SPEC.get("image"):
        cls.img_path = lambda self: SPEC["image"]
    pop0 = cls._popen
    cls._popen = lambda self, cmd, _p=pop0, **kw: _p(self, [str(x).replace("PAD-replay", SPEC["label"]) for x in cmd], **kw)
if SPEC.get("kept"):
    def rig(self, paths):
        g, cut = self._mr_game(), self._clip_cut
        os.makedirs(paths["out"], exist_ok=True)
        return subprocess.Popen([sys.executable, SPEC["rig"], SPEC["kept"], paths["out"], paths["state"],
                                 str(cut.start_ms), str(cut.end_ms), str(g.start_ms), str(SPEC.get("speed", 1))],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    MRP.card_candidates = lambda *a, **k: [SPEC["logs"]]
    for cls in classes:
        cls._mr_stage = lambda self, g, dest: (None, [])
        cls._popen = lambda self, cmd, **kw: rig(self, self._mr_paths)
window.WebWindow.ask_open = lambda self, *a, **k: SPEC["logs"]
window.WebWindow.ask_save = lambda self, key, title, initialfile="", **k: os.path.join(SPEC["out"], initialfile)
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''

PAGE = """() => { const q = (s) => document.querySelector(s); const l = q('.mrf-line');
  const pic = q('canvas.mrf-pic'); return { line: l ? l.style.left : '', says: l ? l.textContent : '',
  rec: !!q('.mrf-rec'), leader: !!q('.mrf-leader'), pic: pic && pic.style.visibility !== 'hidden' ? [pic.width, pic.height] : null,
  lit: document.querySelectorAll('.mrf-ball.lit, .mrf-big.lit').length, video: !!q('video.mrf-pic'),
  note: [...document.querySelectorAll('.mr-clip .note')].map((e) => e.textContent).join(' | ') }; }"""


def run(tree, work, spec):
    maker = spec["maker"]
    ns = NS.get(maker, "emulate_" + maker)
    shutil.rmtree(work, ignore_errors=True)
    for d in ("videos", "frames", "state"):
        os.makedirs(os.path.join(work, d))
    p = {n: os.path.join(work, n) for n in ("rig.py", "launch.py", "spec.json", "settings.json")}
    spec = dict(spec, tree=tree, rig=p["rig.py"], replays=os.path.join(work, "replays"),
                out=os.path.join(work, "videos"))
    for name, text in (("rig.py", RIG), ("launch.py", LAUNCHER % dict(spec=p["spec.json"])),
                       ("spec.json", json.dumps(spec)),
                       ("settings.json", json.dumps({"disclaimer_accepted": True, "last_manufacturer": maker}))):
        with open(p[name], "w", encoding="utf-8") as f:
            f.write(text)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_PREREQS": "1", "PAD_SPACE_KEEPER": "0",
           "PAD_DISK_GIVEBACK": "0", "PAD_LABEL": spec["label"], **spec.get("env", {})}
    env["PAD_UI_NO_RIG"] = "1" if spec.get("kept") else ""
    _proc, url = webui_shot.start_server(p["settings.json"], os.path.join(work, "state"), extra_env=env,
                                         app_cmd=[sys.executable, p["launch.py"]])
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    log = open(os.path.join(work, "log.jsonl"), "w", encoding="utf-8")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"])
        page = browser.new_page(viewport={"width": spec.get("width", 1400), "height": 1000})
        page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
        page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                             " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        api("ui.pick_manufacturer", maker)
        api("ui.select_tab", ns)
        time.sleep(3)
        tip = page.get_by_role("button", name="Got it")
        if tip.count():
            tip.first.click()
        if spec.get("theme"):
            api("ui.set_theme", spec["theme"])
        api(ns + ".mreplay_pick")
        page.get_by_text("Save a video", exact=True).first.wait_for(timeout=40000)
        if spec.get("game") is not None:
            api(ns + ".mreplay_select", spec["game"])
        time.sleep(2)
        card = page.locator(".mr-clip")
        card.locator("select, [role=combobox]").first.evaluate("e => e.scrollIntoView({block: 'start'})")
        sel = card.locator("select")
        if sel.count():
            sel.first.select_option("part")
            boxes = card.locator("input")
            boxes.nth(0).fill(spec["from"]); boxes.nth(1).fill(spec["to"])
        time.sleep(1)
        page.screenshot(path=os.path.join(work, "idle.png"))
        t0, last, done_at, stopped, n = time.time(), "", None, None, 0
        card.get_by_role("button", name="Save a video").click()
        page.mouse.move(3, 3)                       # off the card: no tooltip in the pictures
        print("saving", flush=True)
        replays = os.path.join(work, "replays")
        while time.time() - t0 < spec.get("most", 900):
            ms = int((time.time() - t0) * 1000)
            row = dict(ms=ms, page=page.evaluate(PAGE), mono=time.monotonic())
            runs = sorted(os.listdir(replays)) if os.path.isdir(replays) else []
            for name in ("swreplay.state", "state.json"):
                try:
                    with open(os.path.join(replays, runs[-1], "out", name), encoding="utf-8") as f:
                        row["rig"] = json.load(f)
                except (OSError, ValueError, IndexError):
                    pass
            log.write(json.dumps(row) + "\n"); log.flush()
            note = row["page"]["note"]
            if note != last:
                print("%6.1f s  %s" % (ms / 1000, note), flush=True)
                last = note
            try:
                card.screenshot(path=os.path.join(work, "frames", "%07d.jpg" % ms), type="jpeg", quality=88)
            except Exception as e:                                  # noqa: BLE001
                print("no frame", str(e)[:80])
            when = spec.get("stop_at")
            if when and stopped is None and (
                    (when == "way" and row["page"]["line"] and not row["page"]["rec"]) or
                    (when == "rec" and row["page"]["rec"]) or (when == "draw" and "Making" in note)):
                time.sleep(2)
                card.get_by_role("button", name="Stop").click()
                stopped = time.time()
                print("pressed Stop", flush=True)
            saved = "Saved" in note and "Saving" not in note
            if (row["page"]["video"] or saved) and done_at is None:
                done_at = time.time()
                page.screenshot(path=os.path.join(work, "done.png"))
            if done_at and n == 0 and row["page"]["video"] and time.time() - done_at > 1.5:
                n = 1
                card.locator(".mrf-play").click()
            if (done_at and time.time() - done_at > 8) or "Stopped." in note or "could not be made" in note or "ended early" in note or "did not" in note:
                if row["page"]["video"]:
                    print("video:", page.evaluate("() => { const v = document.querySelector('video.mrf-pic'); return "
                                                  "[v.currentTime, v.duration, v.videoWidth, v.paused]; }"), flush=True)
                break
            time.sleep(0.03)
        page.screenshot(path=os.path.join(work, "end.png"))
        browser.close()
    print("videos:", os.listdir(os.path.join(work, "videos")), flush=True)


if __name__ == "__main__":
    with open(sys.argv[3], encoding="utf-8") as fh:
        run(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), json.load(fh))
