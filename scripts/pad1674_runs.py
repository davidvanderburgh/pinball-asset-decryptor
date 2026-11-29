"""PAD-1674: the worked example on a JJP title, built as the app builds it, and its two plays as recordings.

    python scripts/pad1674_runs.py <out dir> [--label Wonka-v03.03]

Night Harbour with its original placeholder art, sounds and clips (scripts/vm_demo_art.py, PAD-1660's maker) goes in a
scratch JJP mode folder (<out>/jjp_modes/<label>/night_harbour, PAD_JJP_MODES_DIR) with the .mode New video mode
writes; plugins/jjp/video_modes.py builds it for the machine (the same build the Modes tab runs), and from the pack it
compiled (the title's own button words: START on Wonka) this writes:

  <out>/win.inputs, loss.inputs   one byte a step: the engine's own test bot playing to a win; nothing pressed, each
                                  clip ended 120 steps after it began
  <out>/runs.json                 each run's native END (vmrun): steps, hash, outcome, score; its events; the chosen
                                  steps the frames are compared at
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
import pad1660_runs as R60  # noqa: E402

SLUG = R60.SLUG


def setup(out, label):
    """The scratch mode folder with the worked example in it, built. Returns (title folder, pack path)."""
    os.environ["PAD_JJP_MODES_DIR"] = os.path.join(out, "jjp_modes")
    from pinball_decryptor.plugins.jjp import custom_modes as CM
    from pinball_decryptor.plugins.jjp import video_modes as JV
    td = CM.title_dir(label)
    md = JV.doc_dir(label, SLUG)
    if not os.path.isfile(os.path.join(md, "video_mode.json")):
        src = os.path.join(out, "src")
        _proj, smd = R60.project(src)
        shutil.copytree(smd, md, ignore=shutil.ignore_patterns("machine", "assets.json", SLUG + ".c"))
    if not JV.mode_file_of(label, SLUG):
        import collections
        v = collections.OrderedDict([("name", "Night Harbour"), ("title", "NIGHT HARBOUR"), ("video_mode", SLUG),
                                     ("start", (JV.holder_switches(label) or [""])[0]), ("points", "0"),
                                     ("seconds", "300"), ("complete", "0"), ("game_modes", "hold")])
        CM.write_mode(label, "9_night_harbour.mode", v)
    JV.refresh(label, log=print)
    return td, os.path.join(td, SLUG + ".vmpack")


def main():
    out = os.path.abspath(sys.argv[1])
    label = sys.argv[sys.argv.index("--label") + 1] if "--label" in sys.argv else "Wonka-v03.03"
    os.makedirs(out, exist_ok=True)
    td, pp = setup(out, label)
    runs = {}
    win_path = os.path.join(out, "win.inputs")
    end, _ = R60.vmrun(pp, ["--bot", "--record", win_path])
    with open(win_path, "rb") as f:
        win = f.read()
    end2, ev = R60.vmrun(pp, ["--inputs", win_path])
    assert end2 == end, (end, end2)
    runs["win"] = {"inputs": "win.inputs", "end": end, "events": ev, "steps_chosen": R60.chosen_steps(ev, len(win))}
    loss, end, ev = R60.loss_inputs(pp, tempfile.mkdtemp(prefix="pad1674_loss_"))
    with open(os.path.join(out, "loss.inputs"), "wb") as f:
        f.write(loss)
    runs["loss"] = {"inputs": "loss.inputs", "end": end, "events": ev, "steps_chosen": R60.chosen_steps(ev, len(loss))}
    with open(os.path.join(out, "runs.json"), "w", encoding="utf-8") as f:
        json.dump({"label": label, "folder": td, "runs": runs}, f, indent=1)
    for k, r in runs.items():
        print(k, r["end"], "frames at", r["steps_chosen"])


if __name__ == "__main__":
    main()
