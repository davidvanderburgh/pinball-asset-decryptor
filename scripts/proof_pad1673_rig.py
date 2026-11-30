"""PAD-1673 emulator proof: the worked example (Night Harbour) played inside a real game on Spike 3, frame for frame
with the app, on Star Wars ELG 1.10.

    python scripts/proof_pad1673_rig.py <out dir> stage [--sharp] the recordings and the card's files, as Try it stages them
                                                                 (--sharp: the boat given sharper art, drawn twice as large)
    python scripts/proof_pad1673_rig.py <out dir> app            the app's player, served headless: its frames
    python scripts/proof_pad1673_rig.py <out dir> pairs          app | machine at each chosen step, and the verdict

`stage` makes Night Harbour (original placeholder art, sounds and clips) and its two recordings with PAD-1660's maker
(scripts/pad1660_runs.py: the engine's bot to a win, nothing pressed to a loss, each with the native END), in
<out>/runs; then a scratch project of the Spike 3 card holding it, and the files Try it puts on the rig for that card
(the Modes tab's _tryit_prepare_s3, step for step: spike3_modes.plan from the card's own game program, the modes'
sounds and scenes staged, every planned file but mode.so in <out>/files, the 64-bit runtime with the video mode
compiled in as <out>/mode.so). The rig side is tools/spike3_emu/proofs/vmrun3.sh (as root in WSL): it boots the card
with those, starts a game, and plays each recording through the runtime (`<slug>.replay`, `.inputs`, `.holds`, Start
mode now), the frame shot at each chosen step, then a live play on the cabinet's buttons. `pairs` puts each machine
frame (the 1920x1080 glass: the stage at 1.40625, 3.75 px bars) beside the app's and says how far apart they are.
"""

import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import pad1660_runs as RUNS  # noqa: E402

SLUG = RUNS.SLUG
CARD = r"D:\Pinball\images\Stern\spike3\star_wars_elg-1_10_0_spike3.Release.64G.sdcard-secure.raw"
LABEL = "Star Wars ELG 1.10 (Spike 3)"


def say(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def runs_of(out):
    rundir = os.path.join(out, "runs")
    if not os.path.isfile(os.path.join(rundir, "runs.json")):
        argv, sys.argv = sys.argv, [sys.argv[0], rundir]
        try:
            RUNS.main()
        finally:
            sys.argv = argv
    with open(os.path.join(rundir, "runs.json"), encoding="utf-8") as f:
        return rundir, json.load(f)


def stage(out):
    """The recordings, and the card's files as Try it stages them for this Spike 3 card."""
    rundir, runs = runs_of(out)
    project = os.path.join(out, "%s Extract" % LABEL)
    shutil.rmtree(project, ignore_errors=True)
    os.makedirs(os.path.join(project, "modes"))
    shutil.copytree(os.path.join(rundir, "proj", "modes", SLUG), os.path.join(project, "modes", SLUG),
                    ignore=shutil.ignore_patterns("machine", "assets.json", SLUG + ".c"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.10.0"}, f)
    if "--sharp" in sys.argv:                 # the boat's sharper art: the same shapes drawn twice as large
        import vm_demo_art
        from pinball_decryptor.core.video_mode import art as ART
        from pinball_decryptor.core.video_mode import document as D
        md = os.path.join(project, "modes", SLUG)
        src = os.path.join(out, "boat_2x.png")
        vm_demo_art.sheet(vm_demo_art.boat_frames(2)).save(src)
        doc = D.load(os.path.join(md, D.FILE_NAME))
        say("sharper art: boat at %.2fx" % ART.set_sharp(md, doc, "boat", src))
        D.save(os.path.join(md, D.FILE_NAME), doc)
    from pinball_decryptor.plugins.stern import video_mode_build as VMB
    from pinball_decryptor.plugins.stern import spike3_card, spike3_modes as S3M
    from pinball_decryptor.plugins.stern.ext4 import Ext4Reader
    from pinball_decryptor.plugins.stern.spike3_music import PROGRAM_NAME
    VMB.refresh(project, log=say)
    work = os.path.join(out, "work")
    shutil.rmtree(work, ignore_errors=True)
    files = os.path.join(out, "files")
    shutil.rmtree(files, ignore_errors=True)
    vol = spike3_card.open_games(CARD)
    try:
        reader = Ext4Reader(vol, 0, vol.size)
        mplan = S3M.plan(project, reader, work, log=say, real_card=False, sound_ok=(True, ""))
        if mplan is None:
            raise SystemExit("the plan carried nothing")
        own = S3M.stage_try_it_sounds(reader, mplan, files)
        shown = S3M.stage_try_it_scenes(mplan, files)
    finally:
        vol.close()
    os.makedirs(files, exist_ok=True)
    names = []
    for name, src, _mode in mplan.files():
        if name not in ("mode.so", PROGRAM_NAME):
            shutil.copyfile(src, os.path.join(files, name))
            names.append(name)
    shutil.copyfile(mplan.payload["so"], os.path.join(out, "mode.so"))
    for line in mplan.lines:
        say("plan:", line)
    say("files:", ", ".join(sorted(names)), "| own sounds", own, "| scenes", shown)
    with open(os.path.join(out, "holds.json"), "w", encoding="utf-8") as f:
        json.dump({k: v["steps_chosen"] for k, v in runs.items()}, f)
    for k, v in runs.items():
        shutil.copyfile(os.path.join(rundir, v["inputs"]), os.path.join(out, "%s.inputs" % k))
        say("run", k, "native END", v["end"], "chosen steps", v["steps_chosen"])
    return 0


def app(out):
    """The app's player on the same recordings (PAD-1660's app_frames), served headless on a scratch copy."""
    import proof_pad1660_rig as P60
    import webui_shot
    import rig_scratch
    rundir, runs = runs_of(out)
    scratch = rig_scratch.make("pad1673app-")
    project = os.path.join(scratch, "%s Extract" % LABEL)
    shutil.copytree(os.path.join(out, "%s Extract" % LABEL), project)
    launcher = os.path.join(scratch, "launch1673.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P60.LAUNCHER % REPO)
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "1",
           "PAD_UI_NO_PREREQS": "1", "PAD_LABEL": "PAD-1673", "PAD_HIDDEN": "1", "PAD_AUDIO": "0",
           "PAD_PWLIB": r"C:\tmp\pwlib"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        res = P60.app_frames(url, out, runs, rundir)
    finally:
        webui_shot.stop_server(proc) if hasattr(webui_shot, "stop_server") else proc.terminate()
    with open(os.path.join(out, "app.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    say("app:", json.dumps({k: v.get("whole") for k, v in res.items()}))
    return 0


def stage_box(img):
    """The stage's part of a machine frame: 1360x768 at s = min(W / 1360, H / 768), centred."""
    W, H = img.size
    s = min(W / 1360.0, H / 768.0)
    x0, y0 = (W - 1360 * s) / 2, (H - 768 * s) / 2
    return img.crop((int(round(x0)), int(round(y0)), int(round(x0 + 1360 * s)), int(round(y0 + 768 * s))))


def pairs(out):
    from PIL import Image, ImageChops, ImageDraw, ImageStat
    _rundir, runs = runs_of(out)
    with open(os.path.join(out, "rig.json"), encoding="utf-8") as f:
        rig = json.load(f)
    res = {"card": LABEL, "runs": {}}
    for run, r in runs.items():
        got = rig.get(run) or {}
        row = {"native": r["end"], "machine": got.get("end"), "frames": {}}
        row["end_matches"] = bool(got.get("end")) and all(
            str(got["end"].get(k)) == str(r["end"].get(k)) for k in ("steps", "hash", "outcome", "score"))
        for n in r["steps_chosen"]:
            a = os.path.join(out, "app_%s_%05d.png" % (run, n))
            b = os.path.join(out, "rig_%s_%05d.png" % (run, n))
            if not (os.path.isfile(a) and os.path.isfile(b)):
                row["frames"][str(n)] = None
                continue
            A = Image.open(a).convert("RGB").resize((680, 384), Image.LANCZOS)
            B = stage_box(Image.open(b).convert("RGB")).resize((680, 384), Image.LANCZOS)
            diff = ImageStat.Stat(ImageChops.difference(A, B)).mean
            Wd = Image.new("RGB", (680 * 2 + 12, 384 + 28), (20, 22, 26))
            Wd.paste(A, (0, 28))
            Wd.paste(B, (692, 28))
            d = ImageDraw.Draw(Wd)
            d.text((8, 7), "app's player, step %d" % n, fill=(230, 230, 230))
            d.text((700, 7), "Spike 3 machine (emulator, 1920x1080), step %d" % n, fill=(230, 230, 230))
            Wd.save(os.path.join(out, "pair_%s_%05d.png" % (run, n)))
            row["frames"][str(n)] = round(sum(diff) / 3.0, 2)
        res["runs"][run] = row
        say(run, "END machine", got.get("end"), "native", r["end"], "match", row["end_matches"],
            "frames", row["frames"])
    with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    ok = all(r["end_matches"] and r["frames"] and all(v is not None and v < 6 for v in r["frames"].values())
             for r in res["runs"].values())
    say("VERDICT", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main():
    out = os.path.abspath(sys.argv[1])
    os.makedirs(out, exist_ok=True)
    what = sys.argv[2] if len(sys.argv) > 2 else "stage"
    return {"stage": stage, "app": app, "pairs": pairs}[what](out)


if __name__ == "__main__":
    sys.exit(main())
