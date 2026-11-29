"""PAD-1675: the worked example on a Spooky title, built as the app builds it, its two plays as recordings, and the
Try it folder the rig plays them from.

    python scripts/pad1675_runs.py <out dir> [--label scooby_doo-2025.12.01.09]

Night Harbour with its original placeholder art, sounds and clips (scripts/vm_demo_art.py, PAD-1660's maker) goes in a
scratch Spooky mode folder (<out>/spooky_modes/<label>/night_harbour, PAD_SPOOKY_MODES_DIR) with the .mode New video
mode writes (started by the title's first VUK); plugins/spooky/video_modes.py builds it for the machine (the same build
the Modes tab runs), and from the pack it compiled (the title's own button words) this writes:

  <out>/win.inputs, loss.inputs   one byte a step: the engine's own test bot playing to a win; nothing pressed, each
                                  clip ended 120 steps after it began
  <out>/runs.json                 each run's native END (vmrun): steps, hash, outcome, score; the chosen steps
  <out>/pad_<run>/                the Try it folder (mkspkmodes.stage, as the Modes tab's Try it stages it) with the
                                  recording in it as a replay (night_harbour.replay / .inputs / .holds): the rig's
                                  SPK_PAD_OVERLAY
  <out>/pad_live/                 the same with no replay: the cabinet's buttons play it
"""
import collections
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
    os.environ["PAD_SPOOKY_MODES_DIR"] = os.path.join(out, "spooky_modes")
    from pinball_decryptor.plugins.spooky import custom_modes as SM
    from pinball_decryptor.plugins.spooky import video_modes as SV
    td = SM.title_dir(label, seed=False)
    os.makedirs(td, exist_ok=True)
    md = SV.doc_dir(label, SLUG)
    if not os.path.isfile(os.path.join(md, "video_mode.json")):
        _proj, smd = R60.project(os.path.join(out, "src"))
        shutil.copytree(smd, md, ignore=shutil.ignore_patterns("machine", "assets.json", SLUG + ".c"))
    if not SV.mode_file_of(label, SLUG):
        v = collections.OrderedDict([("name", "Night Harbour"), ("title", "NIGHT HARBOUR"), ("video_mode", SLUG),
                                     ("start", (SV.holder_switches(label) or [""])[0]), ("points", "0"),
                                     ("seconds", "300"), ("complete", "0"), ("panel", "none")])
        SM.write_mode(label, "1_night_harbour.mode", v)
    SV.refresh(label, log=print)
    return SM, SV, td, os.path.join(td, SLUG + ".vmpack")


def stage(SM, label, td, dst, inputs=None, holds=()):
    port = SM.load_port(label)
    if os.path.isdir(dst):
        shutil.rmtree(dst)
    SM.mk().stage(td, dst, port)
    if inputs is not None:
        md = os.path.join(dst, "modes")
        with open(os.path.join(md, SLUG + ".replay"), "w", newline="\n") as f:
            f.write("seed 1 level 0 offset 0\n")
        shutil.copyfile(inputs, os.path.join(md, SLUG + ".inputs"))
        with open(os.path.join(md, SLUG + ".holds"), "w", newline="\n") as f:
            f.write(" ".join(str(h) for h in holds) + "\n")
    return dst


def main():
    out = os.path.abspath(sys.argv[1])
    label = sys.argv[sys.argv.index("--label") + 1] if "--label" in sys.argv else "scooby_doo-2025.12.01.09"
    os.makedirs(out, exist_ok=True)
    SM, SV, td, pp = setup(out, label)
    runs = {}
    win_path = os.path.join(out, "win.inputs")
    end, _ = R60.vmrun(pp, ["--bot", "--record", win_path])
    with open(win_path, "rb") as f:
        win = f.read()
    end2, ev = R60.vmrun(pp, ["--inputs", win_path])
    assert end2 == end, (end, end2)
    runs["win"] = {"inputs": "win.inputs", "end": end, "events": ev, "steps_chosen": R60.chosen_steps(ev, len(win))}
    loss, end, ev = R60.loss_inputs(pp, tempfile.mkdtemp(prefix="pad1675_loss_"))
    with open(os.path.join(out, "loss.inputs"), "wb") as f:
        f.write(loss)
    runs["loss"] = {"inputs": "loss.inputs", "end": end, "events": ev, "steps_chosen": R60.chosen_steps(ev, len(loss))}
    for k, r in runs.items():
        stage(SM, label, td, os.path.join(out, "pad_" + k), os.path.join(out, r["inputs"]), r["steps_chosen"])
    stage(SM, label, td, os.path.join(out, "pad_live"))
    with open(os.path.join(out, "runs.json"), "w", encoding="utf-8") as f:
        json.dump({"label": label, "folder": td, "place": SV.place(label), "runs": runs}, f, indent=1)
    for k, r in runs.items():
        print(k, r["end"], "frames at", r["steps_chosen"])
    print("buttons", SV.buttons(label))


if __name__ == "__main__":
    main()
