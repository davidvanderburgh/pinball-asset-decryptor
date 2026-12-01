"""PAD-1674 emulator proof: a video mode played inside a real JJP game, frame for frame with the app.

    python scripts/proof_pad1674_rig.py app <out dir> [--masher] the app's player's frames (Edge, Playwright)
    python scripts/proof_pad1674_rig.py pairs <out dir> <WxH>   app | machine pairs and their distances

The worked example, Night Harbour (original placeholder art, sounds and clips), built for Wonka 03.03 as the app builds
it, and its two recordings, are scripts/pad1674_runs.py's (<out>/../runs). The machine half is a hidden, muted run of
the stock Wonka ISO with the runtime and the mode folder preloaded (C:/tmp/PAD-1674/rig1/run.sh + steps.txt on the
rig: jjpdrive.py's ballin / copy / touch / waitnew steps): each recording replayed through the runtime, held at the
chosen steps for a frame grab, its END line against the native's.

`app` serves this tree headless on a scratch copy of the mode folder (PAD_JJP_MODES_DIR; Wonka's ISO the selected
card), opens the Video modes tab on Wonka and has its player replay each recording cut at each chosen step
(app_<run>_<step>.png, the 1360x768 stage) and whole (the verdict: its hash must be the native's). `pairs` puts each
machine frame (the display, any size) beside the app's: the machine's stage cut out of the display where the runtime
put it (one scale, centred), both at 680x384, and the mean difference.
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

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''
ISO = r"D:\Pinball\images\JJP\Wonka-v03.03.iso"


def app(out, masher=False):
    import proof_pad1660_rig as P60
    rundir = os.path.join(os.path.dirname(out), "runs")
    if masher:       # Masher (one mash phase): its prompt names the cabinet's third button (MASH START! on Wonka)
        P60.SLUG = "masher"
        with open(os.path.join(rundir, "masher.json"), encoding="utf-8") as f:
            m = json.load(f)
        runs = {"masher": {"inputs": "masher_win.inputs", "end": m["end"], "steps_chosen": [160]}}
    else:
        with open(os.path.join(rundir, "runs.json"), encoding="utf-8") as f:
            runs = json.load(f)["runs"]
    scratch = rig_scratch.make("pad1674app-")
    modes = os.path.join(scratch, "jjp_modes")
    shutil.copytree(os.path.join(rundir, "jjp_modes"), modes)
    launcher = os.path.join(scratch, "launch1674.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % REPO)
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp", "preview_codes": codes,
                   "manufacturers": {"jjp": {"extract_input": ISO, "extract_output": os.path.join(scratch, "o")}}}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_JJP_MODES_DIR": modes, "TEMP": tmp, "TMP": tmp,
           "PAD_UI_NO_PREREQS": "1", "PAD_HIDDEN": "1", "PAD_AUDIO": "0"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "jjp")
        res = P60.app_frames(url, out, runs, rundir)
    finally:
        proc.terminate()
    for run, r in res.items():
        r["native"] = runs[run]["end"]
        r["same_as_native"] = (r.get("whole") or {}).get("hash") == runs[run]["end"]["hash"]
    with open(os.path.join(out, "app_masher.json" if masher else "app.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print(json.dumps({k: (v.get("whole"), v["same_as_native"]) for k, v in res.items()}, indent=1))


def stage_of(img, sw=1360, sh=768):
    """The stage where the runtime drew it on a display of any size: one scale, centred (jjp_vmode.c vm_frame)."""
    W, H = img.size
    k = min(W / float(sw), H / float(sh))
    x0, y0 = (W - sw * k) / 2.0, (H - sh * k) / 2.0
    return img.crop((int(round(x0)), int(round(y0)), int(round(x0 + sw * k)), int(round(y0 + sh * k))))


def pairs(out, size):
    from PIL import Image, ImageChops, ImageDraw, ImageStat
    rig = os.path.join(r"C:\tmp\PAD-1674\rig1", size)
    res = {}
    for name in sorted(os.listdir(rig)):
        if not (name.startswith("rig_") and name.endswith(".png") and name[4:8] in ("loss", "win_", "mash")):
            continue
        run, step = name[4:-4].split("_")
        a = os.path.join(out, "app_%s_%05d.png" % (run, int(step)))
        if not os.path.isfile(a):
            continue
        B0 = Image.open(os.path.join(rig, name)).convert("RGB")
        A = Image.open(a).convert("RGB").resize((680, 384), Image.LANCZOS)
        B = stage_of(B0).resize((680, 384), Image.LANCZOS)
        d = ImageStat.Stat(ImageChops.difference(A, B)).mean
        # the rig's display leaves its right 1% black for the game's own frames too (not the video mode's drawing):
        # the same distance without that edge
        cut = (0, 0, int(680 * 0.985), 384)
        d2 = ImageStat.Stat(ImageChops.difference(A.crop(cut), B.crop(cut))).mean
        W = Image.new("RGB", (680 * 2 + 12, 384 + 28), (20, 22, 26))
        W.paste(A, (0, 28))
        W.paste(B, (692, 28))
        dr = ImageDraw.Draw(W)
        dr.text((8, 7), "app's player, step %d" % int(step), fill=(230, 230, 230))
        dr.text((700, 7), "Wonka 03.03 in the emulator, %s display, step %d" % (size, int(step)), fill=(230, 230, 230))
        p = os.path.join(out, "pair_%s_%s_%05d.png" % (size, run, int(step)))
        W.save(p)
        res["%s_%s" % (run, step)] = {"display": "%dx%d" % B0.size, "mean_difference": round(sum(d) / 3.0, 2),
                                      "without_the_rigs_black_edge": round(sum(d2) / 3.0, 2)}
    with open(os.path.join(out, "pairs_%s.json" % size), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    what, out = sys.argv[1], os.path.abspath(sys.argv[2])
    os.makedirs(out, exist_ok=True)
    if what == "app":
        app(out, "--masher" in sys.argv)
    else:
        pairs(out, sys.argv[3])
