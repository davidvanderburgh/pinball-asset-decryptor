"""PAD-1675 emulator proof: a video mode played inside a real Spooky game, frame for frame with the app.

    python scripts/proof_pad1675_rig.py app <out dir>        the app's player's frames, opened on the Spooky title
    python scripts/proof_pad1675_rig.py pairs <out dir>      app | machine pairs and their distances

The worked example, Night Harbour (original placeholder art, sounds and clips), built for Scooby-Doo 2025.12.01.09 as the
app builds it, and its two recordings, are scripts/pad1675_runs.py's (<out>/../runs). The machine half is a hidden,
muted run of the stock Scooby-Doo update with the Try it folder as the game's pad/ (C:/tmp/PAD-1675/rig/run.sh): a game
started, the ball put in the left VUK (the mode's start), each recording replayed through the Unity runtime, held at the
chosen steps for a screen grab, its END line against the native's.

`app` serves this tree headless on a scratch copy of the mode folder (PAD_SPOOKY_MODES_DIR; the Scooby-Doo update the
selected card), opens the Video modes tab on Scooby-Doo (it follows the card) and has its player replay each recording
cut at each chosen step (app_<run>_<step>.png, the 1360x768 stage) and whole (its hash must be the native's). `pairs`
puts each machine frame (the 1920x1080 screen) beside the app's: the stage cut out where the runtime put it (one
scale, centred), both at 680x384, and the mean difference.
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import webui_shot  # noqa: E402
import rig_scratch  # noqa: E402  (PAD-1706: the scratch is removed when the run ends)
from proof_pad1674_rig import LAUNCHER, stage_of  # noqa: E402

UPDATE = r"D:\Pinball\images\Spooky\v2025.12.01.09.scooby"
RIG = r"C:\tmp\PAD-1675\rig"


def app(out):
    import proof_pad1660_rig as P60
    rundir = os.path.join(os.path.dirname(out), "runs")
    with open(os.path.join(rundir, "runs.json"), encoding="utf-8") as f:
        runs = json.load(f)["runs"]
    scratch = rig_scratch.make("pad1675app-")
    modes = os.path.join(scratch, "spooky_modes")
    shutil.copytree(os.path.join(rundir, "spooky_modes"), modes)
    launcher = os.path.join(scratch, "launch1675.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % REPO)
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "spooky", "preview_codes": codes,
                   "manufacturers": {"spooky": {"extract_input": UPDATE, "extract_output": os.path.join(scratch, "o")}}}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SPOOKY_MODES_DIR": modes, "TEMP": tmp, "TMP": tmp,
           "PAD_UI_NO_PREREQS": "1", "PAD_HIDDEN": "1", "PAD_AUDIO": "0"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "spooky")
        res = P60.app_frames(url, out, runs, rundir)
    finally:
        proc.terminate()
    for run, r in res.items():
        r["native"] = runs[run]["end"]
        r["same_as_native"] = (r.get("whole") or {}).get("hash") == runs[run]["end"]["hash"]
    with open(os.path.join(out, "app.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print(json.dumps({k: (v.get("whole"), v["same_as_native"]) for k, v in res.items()}, indent=1))


def pairs(out):
    from PIL import Image, ImageChops, ImageDraw, ImageStat
    res = {}
    for run in ("win", "loss"):
        d = os.path.join(RIG, run)
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            if not (name.startswith("rig_" + run + "_") and name.endswith(".png")):
                continue
            step = int(name[:-4].rsplit("_", 1)[1])
            a = os.path.join(out, "app_%s_%05d.png" % (run, step))
            if not os.path.isfile(a):
                continue
            B0 = Image.open(os.path.join(d, name)).convert("RGB")
            A = Image.open(a).convert("RGB").resize((680, 384), Image.LANCZOS)
            B = stage_of(B0).resize((680, 384), Image.LANCZOS)
            dist = ImageStat.Stat(ImageChops.difference(A, B)).mean
            W = Image.new("RGB", (680 * 2 + 12, 384 + 28), (20, 22, 26))
            W.paste(A, (0, 28))
            W.paste(B, (692, 28))
            dr = ImageDraw.Draw(W)
            dr.text((8, 7), "app's player, step %d" % step, fill=(230, 230, 230))
            dr.text((700, 7), "Scooby-Doo 2025.12.01.09 in the emulator, %dx%d screen, step %d" % (B0.size + (step,)),
                    fill=(230, 230, 230))
            W.save(os.path.join(out, "pair_%s_%05d.png" % (run, step)))
            res["%s_%d" % (run, step)] = {"screen": "%dx%d" % B0.size, "mean_difference": round(sum(dist) / 3.0, 2)}
    with open(os.path.join(out, "pairs.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    what, out = sys.argv[1], os.path.abspath(sys.argv[2])
    os.makedirs(out, exist_ok=True)
    if what == "app":
        app(out)
    else:
        pairs(out)
