"""PAD-1677 emulator proof: the worked example played inside a game of a maker with no mode runtime of its own, frame
for frame with the app (the match check, as PAD-1660's on Spike 2).

    python scripts/proof_pad1677_rig.py <runs dir> --slot N [--maker bof] [--no-rig] [--no-app]

<runs dir> is scripts/pad1677_runs.py's (made first when it is missing). For each recording (win, loss) the maker's
proof script (tools/padvm/proof_bof.sh for Barrels of Fun) boots the game hidden and muted on rig slot N with the
recording's runtime folder, starts a game, asks for the play, shoots the game's window at each chosen step
(rig/<run>_<step>.png) and waits for its END line, which must be the native runner's. The app's player is then served
headless and replays each recording to the same steps (rig/app_<run>_<step>.png, PAD-1660's app_frames); each pair is
cut to the stage and scored (mean absolute difference over RGB at 680x384, of 255): rig/pair_<run>_<step>.png and
rig/result.json.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import pad1677_runs as RUNS  # noqa: E402
import proof_pad1660_rig as P60  # noqa: E402
import webui_shot  # noqa: E402
import rig_scratch  # noqa: E402  (PAD-1706: the scratch is removed when the run ends)

SLUG = RUNS.SLUG
#: where the stage is in a machine's window shot, per maker and title: the main display's box in the window, then
#: the stage fitted in it at one scale, centred (vm_host.c)
SCREENS = {("bof", "labyrinth"): (0, 0, 1280, 720), ("pb", "alien"): (0, 0, 1366, 768),
           ("dp", "tbl"): (0, 0, 1366, 512),
           ("ap", "houdini"): (0, 0, 1366, 768)}
SCRIPTS = {"bof": "proof_bof.sh", "pb": "proof_pbio.sh", "dp": "proof_dp.sh", "ap": "proof_ap.sh"}
#: makers whose shots are the whole display, the game's window somewhere in it (the others shoot the screen itself)
WINDOWED = {"bof"}


def say(*a):
    print(*a, flush=True)


def wsl_path(p):
    p = os.path.abspath(p).replace("\\", "/")
    return "/mnt/%s%s" % (p[0].lower(), p[2:])


def rig_run(maker, slot, vmdir, out, prefix):
    script = wsl_path(os.path.join(REPO, "tools", "padvm", SCRIPTS[maker]))
    cmd = ["wsl", "-d", "PAD-Runtime", "-u", "root", "-e", "bash", "-c",
           "export PAD_SLOT=%s PAD_LABEL=PAD-1677; bash %s %s %s %s" % (slot, script, wsl_path(vmdir), wsl_path(out),
                                                                        prefix)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, env=dict(os.environ, MSYS_NO_PATHCONV="1"))
    end = [ln for ln in r.stdout.splitlines() if "END steps=" in ln]
    if not end:
        say(r.stdout[-3000:], r.stderr[-2000:])
        raise SystemExit("the %s run gave no END line" % prefix)
    words = end[-1].split("END ")[1].split()
    return dict(w.split("=") for w in words), r.stdout


def window_box(full):
    """The game's window in an untrimmed display grab made in a game (bright everywhere): its bounding box."""
    from PIL import Image
    return Image.open(full).convert("L").point(lambda v: 255 if v > 8 else 0).getbbox()


def stage_crop(path, box, win=None):
    """The stage out of a display grab: the game's window (``win``), its main display's box, then the 1360x768 stage
    fitted in it, centred."""
    from PIL import Image
    im = Image.open(path).convert("RGB")
    if win:
        im = im.crop(win)
    x, y, w, h = box
    s = min(w / 1360.0, h / 768.0)
    sw, sh = round(1360 * s), round(768 * s)
    x0, y0 = x + (w - sw) // 2, y + (h - sh) // 2
    return im.crop((x0, y0, x0 + sw, y0 + sh))


def app_server(rundir):
    scratch = rig_scratch.make("pad1677app-")
    project = os.path.join(scratch, "VM Extract")
    os.makedirs(os.path.join(project, "modes"))
    shutil.copytree(os.path.join(rundir, "src", "proj", "modes", SLUG), os.path.join(project, "modes", SLUG),
                    ignore=shutil.ignore_patterns("machine", "assets.json", SLUG + ".c", "bof"))
    launcher = os.path.join(scratch, "launch1677.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P60.LAUNCHER % REPO)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PAD_AUDIO": "0", "PAD_LABEL": "PAD-1677"}
    return webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)


def main():
    rundir = os.path.abspath(sys.argv[1])
    slot = sys.argv[sys.argv.index("--slot") + 1] if "--slot" in sys.argv else ""
    maker = sys.argv[sys.argv.index("--maker") + 1] if "--maker" in sys.argv else "bof"
    if not os.path.isfile(os.path.join(rundir, "runs.json")):
        sys.argv = [sys.argv[0], rundir, "--maker", maker]
        RUNS.main()
    with open(os.path.join(rundir, "runs.json"), encoding="utf-8") as f:
        meta = json.load(f)
    runs, title = meta["runs"], meta["title"]
    out = os.path.join(rundir, "rig")
    os.makedirs(out, exist_ok=True)
    res_path = os.path.join(out, "result.json")
    result = json.load(open(res_path, encoding="utf-8")) if os.path.isfile(res_path) else {}
    result.update({"maker": maker, "title": title})
    result.setdefault("runs", {})
    if "--no-rig" not in sys.argv:
        if slot not in ("1", "2", "3", "4", "5"):
            print("refused: --slot must be a rig slot of 1 to 5 taken for PAD-1677, not %r" % slot)
            return 2
        for k, r in runs.items():
            say("rig:", k)
            end, text = rig_run(maker, slot, os.path.join(rundir, "vm_" + k), out, k)
            result["runs"].setdefault(k, {})
            result["runs"][k].update({"native": r["end"], "machine": end, "same": end == r["end"],
                                      "steps_chosen": r["steps_chosen"]})
            say(k, "native", r["end"], "machine", end, "SAME" if end == r["end"] else "DIFFERENT")
    if "--no-app" not in sys.argv:
        proc, url = app_server(rundir)
        try:
            app = P60.app_frames(url, out, runs, rundir)
        finally:
            proc.terminate()
        for k, v in app.items():
            result["runs"].setdefault(k, {})["app_whole"] = v.get("whole")
    box = SCREENS[(maker, title)]
    for k, r in runs.items():
        diffs = {}
        win = window_box(os.path.join(out, "%s_before_full.png" % k)) if maker in WINDOWED else None
        result["runs"].setdefault(k, {})["window"] = list(win) if win else None
        for n in r["steps_chosen"]:
            rig = os.path.join(out, "%s_%05d_full.png" % (k, n))
            if not os.path.isfile(rig):
                continue
            stage_crop(rig, box, win).save(os.path.join(out, "rig_%s_%05d.png" % (k, n)))
            d = P60.pair(out, k, n)
            if d is not None:
                diffs[str(n)] = d
        result["runs"].setdefault(k, {})["frame_diff"] = diffs
        say(k, "frames vs the app's player:", diffs)
    with open(res_path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
