"""PAD-1676: Night Harbour in dots style on the desk, from the recordings PAD-1660's script makes.

    python scripts/pad1676_runs.py <out dir>

Runs scripts/pad1660_runs.py into <out> (the worked example with its placeholder art, the win and loss recordings),
then makes the dots picture set from the pictures the machine builds get (core/video_mode/dots.py) and plays each
recording natively (vmrun with the dots renderer), writing the 128 x 32 dots at every chosen step:

  <out>/dots.set                 the picture set (what the CGC build puts in its library, and the app's preview loads)
  <out>/desk/<run>_<step>.rgb    the native dots, RGB, rows top down
  <out>/desk/<run>_<step>.png    the same as a panel of round dots (for the eye)
  <out>/dots.json                each run's END and each chosen step's dots hash
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)

SLUG = "night_harbour"


def dot_steps(runs, run):
    """The chosen steps of PAD-1660 plus the play's start and its last step."""
    r = runs[run]
    return sorted(set([60, 200] + list(r["steps_chosen"]) + [int(r["end"]["steps"])]))


def make_set(md):
    from pinball_decryptor.core.video_mode import document as D
    from pinball_decryptor.core.video_mode import dots as DT
    from pinball_decryptor.plugins.stern import video_mode_build as VMB
    doc = D.load(os.path.join(md, "video_mode.json"))
    comp, font_files = VMB.compile_for_machine(md, doc)
    pset = DT.picture_set(VMB.pictures(md, doc, comp, font_files))
    return doc, DT.set_blob(pset), DT.band_top(doc), DT.phase_bands(doc, comp.names.get("phases"))


def panel_png(rgb, path, dot=8):
    """128 x 32 RGB as a dot panel: round dots on black, `dot` px a dot."""
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (128 * dot, 32 * dot), (0, 0, 0))
    d = ImageDraw.Draw(img)
    for y in range(32):
        for x in range(128):
            o = (y * 128 + x) * 3
            c = (rgb[o], rgb[o + 1], rgb[o + 2])
            d.ellipse((x * dot + 1, y * dot + 1, x * dot + dot - 2, y * dot + dot - 2), fill=c)
    img.save(path)


def main():
    out = os.path.abspath(sys.argv[1])
    subprocess.run([sys.executable, os.path.join(HERE, "pad1660_runs.py"), out], check=True)
    with open(os.path.join(out, "runs.json"), encoding="utf-8") as f:
        runs = json.load(f)
    md = os.path.join(out, "proj", "modes", SLUG)
    doc, blob, band, bands = make_set(md)
    with open(os.path.join(out, "dots.set"), "wb") as f:
        f.write(blob)
    from pinball_decryptor.core.video_mode import harness as Hs
    exe = Hs.native_runner(os.path.join(tempfile.gettempdir(), "pad1676_vmrun"))
    desk = os.path.join(out, "desk")
    os.makedirs(desk, exist_ok=True)
    res = {"band_top": band, "phase_bands": bands, "set_bytes": len(blob)}
    from pinball_decryptor.core.video_mode import document as D
    from pinball_decryptor.core.video_mode import pays as PAYS
    with open(os.path.join(out, "pays.bin"), "wb") as f:          # PAD-1668's table: what the card pays
        f.write(PAYS.compile_pays(D.load(os.path.join(md, "video_mode.json"))).blob())
    for run in ("win", "loss"):
        steps = dot_steps(runs, run)
        r = subprocess.run(exe + [os.path.join(out, SLUG + ".pack"), "--inputs", os.path.join(out, run + ".inputs"),
                                  "--seed", "1", "--quiet", "--pays", os.path.join(out, "pays.bin"),
                                  "--dots", os.path.join(out, "dots.set"),
                                  "--dots-at", ",".join(str(s) for s in steps), "--dots-out", os.path.join(desk, run),
                                  "--band", str(band)] + [a for i, top in bands for a in ("--band-phase", "%d:%d" % (i, top))],
                           capture_output=True, text=True, check=True)
        lines = r.stdout.splitlines()
        end = dict(kv.split("=") for kv in [x for x in lines if x.startswith("END")][-1].split()[1:])
        dots = {int(x.split()[1]): x.split()[2] for x in lines if x.startswith("DOTS")}
        for s in steps:
            with open(os.path.join(desk, "%s_%d.rgb" % (run, s)), "rb") as f:
                panel_png(f.read(), os.path.join(desk, "%s_%d.png" % (run, s)))
        pays = dict(kv.split("=") for kv in [x for x in lines if x.startswith("PAYS")][-1].split()[1:])
        res[run] = {"end": end, "dots": dots, "pays": pays}
        print(run, end, "pays", pays.get("points"), "dots at", steps)
    with open(os.path.join(out, "dots.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)


if __name__ == "__main__":
    main()
