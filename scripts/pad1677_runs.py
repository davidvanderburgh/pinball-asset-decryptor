"""PAD-1677: the worked example on a maker with no mode runtime of its own, built as the app builds it, its two plays
as recordings, and the folders the runtime plays them from.

    python scripts/pad1677_runs.py <out dir> [--maker bof] [--title labyrinth]

Night Harbour with its original placeholder art (scripts/vm_demo_art.py, PAD-1660's maker) is made in <out>/src, built
for the title by the maker's own module (plugins/<maker>/video_modes.py: the files host_files writes), and from the
pack it compiled this writes:

  <out>/win.inputs, loss.inputs   one byte a step: the engine's own test bot playing to a win; nothing pressed, each
                                  clip ended 120 steps after it began
  <out>/runs.json                 each run's native END (vmrun): steps, hash, outcome, score; the chosen steps
  <out>/vm_<run>/                 the runtime's folder ($PADVM_DIR) with the recording in it as a replay
                                  (<slug>.replay / .inputs / .holds)
  <out>/vm_live/                  the same with no replay: the cabinet's buttons play it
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
import pad1660_runs as R60  # noqa: E402

SLUG = R60.SLUG
#: a maker whose module is not plugins/<maker>/video_modes.py
MODULES = {"s1": "pinball_decryptor.plugins.stern.spike1_video_modes"}


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def build(out, maker, title):
    import importlib
    from pinball_decryptor.core.video_mode import document as D
    _proj, md = R60.project(os.path.join(out, "src"))
    mod = importlib.import_module(MODULES.get(maker, "pinball_decryptor.plugins.%s.video_modes" % maker))
    base = os.path.join(out, "vm_base")
    shutil.rmtree(base, ignore_errors=True)
    r = mod.build(md, D.load(os.path.join(md, "video_mode.json")), base, SLUG, title, log=print)
    return mod, base, r


def stage(base, dst, inputs=None, holds=()):
    if os.path.isdir(dst):
        shutil.rmtree(dst)
    shutil.copytree(base, dst, ignore=shutil.ignore_patterns("build"))
    if inputs is not None:
        files = os.path.join(dst, "padvm") if os.path.isdir(os.path.join(dst, "padvm")) else dst   # Spike 1: padvm/
        with open(os.path.join(files, SLUG + ".replay"), "w", newline="\n") as f:
            f.write("seed 1 level 0 offset 0\n")
        shutil.copyfile(inputs, os.path.join(files, SLUG + ".inputs"))
        with open(os.path.join(files, SLUG + ".holds"), "w", newline="\n") as f:
            f.write(" ".join(str(h) for h in holds) + "\n")
    return dst


def main():
    out = os.path.abspath(sys.argv[1])
    maker, title = _arg("--maker", "bof"), _arg("--title", "labyrinth")
    os.makedirs(out, exist_ok=True)
    mod, base, r = build(out, maker, title)
    pp = os.path.join(base, SLUG + ".vmpack")
    if not os.path.isfile(pp):                                   # Spike 1: the pack is compiled into the program
        with open(pp, "wb") as f:
            f.write(r["pack"])
    dots_set = None
    if r.get("dots_set"):
        dots_set = os.path.join(out, "dots.set")
        with open(dots_set, "wb") as f:
            f.write(r["dots_set"])
    runs = {}
    win_path = os.path.join(out, "win.inputs")
    end, _ = R60.vmrun(pp, ["--bot", "--record", win_path])
    with open(win_path, "rb") as f:
        win = f.read()
    end2, ev = R60.vmrun(pp, ["--inputs", win_path])
    assert end2 == end, (end, end2)
    runs["win"] = {"inputs": "win.inputs", "end": end, "events": ev, "steps_chosen": R60.chosen_steps(ev, len(win))}
    loss, end, ev = R60.loss_inputs(pp, tempfile.mkdtemp(prefix="pad1677_loss_"))
    with open(os.path.join(out, "loss.inputs"), "wb") as f:
        f.write(loss)
    runs["loss"] = {"inputs": "loss.inputs", "end": end, "events": ev, "steps_chosen": R60.chosen_steps(ev, len(loss))}
    if dots_set:                                                 # the native dots at the chosen steps: the match
        for k, v in runs.items():
            from pinball_decryptor.core.video_mode import harness as Hs
            res = subprocess.run(Hs.native_runner(os.path.join(tempfile.gettempdir(), "pad1660_vmrun")) + [
                pp, "--inputs", os.path.join(out, v["inputs"]), "--seed", "1", "--max", str(R60.MAX), "--dots", dots_set,
                "--dots-at", ",".join(str(x) for x in v["steps_chosen"]), "--dots-out", os.path.join(out, "dots_" + k),
                "--mono", "--band", str(r.get("band_top", 214))]
                + [x for p, t in r.get("bands") or () for x in ("--band-phase", "%d:%d" % (p, t))],
                capture_output=True, text=True, check=True)
            v["dots"] = {ln.split()[1]: ln.split()[2] for ln in res.stdout.splitlines() if ln.startswith("DOTS ")}
    for k, v in runs.items():
        stage(base, os.path.join(out, "vm_" + k), os.path.join(out, v["inputs"]), v["steps_chosen"])
    stage(base, os.path.join(out, "vm_live"))
    with open(os.path.join(out, "runs.json"), "w", encoding="utf-8") as f:
        json.dump({"maker": maker, "title": title, "files": r["files"], "runs": runs}, f, indent=1)
    for k, v in runs.items():
        print(k, v["end"], "frames at", v["steps_chosen"])
    print("buttons", mod.buttons(title))


if __name__ == "__main__":
    main()
