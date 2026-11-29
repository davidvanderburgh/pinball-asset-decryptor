"""PAD-1660: the worked example's two plays, as recordings, for the machine and the app's player.

    python scripts/pad1660_runs.py <out dir>

Makes Night Harbour with its original placeholder art, sounds and clips (scripts/vm_demo_art.py) in
<out>/proj/modes/night_harbour, builds it for the machine (plugins/stern/video_mode_build.py, the same build Write and
Try it run), and writes, from the pack that build compiled:

  <out>/win.inputs, loss.inputs   one byte a step (the engine's input word, the clip-ended bit too): the engine's own
                                  test bot playing to a win; nothing pressed, each clip ended 120 steps after it began
  <out>/runs.json                 each run's native END (vmrun, the same C built for this PC): steps, hash, outcome,
                                  score; its phases and clips by step; and the chosen steps the frames are compared at
                                  (each a step well inside a phase's play, none on a clip)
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

SLUG = "night_harbour"
CLIP_STEPS = 120
MAX = 20000


def project(out):
    import vm_demo_art
    proj = os.path.join(out, "proj")
    md = os.path.join(proj, "modes", SLUG)
    if not os.path.isfile(os.path.join(md, "video_mode.json")):
        shutil.rmtree(md, ignore_errors=True)
        os.makedirs(md)
        vm_demo_art.make_mode(md)
        vm_demo_art.make_media(md)
    return proj, md


def machine_pack(md):
    from pinball_decryptor.core.video_mode import document as D
    from pinball_decryptor.plugins.stern import video_mode_build as VMB
    comp, _ = VMB.compile_for_machine(md, D.load(os.path.join(md, "video_mode.json")))
    assert comp.ok, comp.problems
    return comp.pack


def vmrun(pack_path, args):
    from pinball_decryptor.core.video_mode import harness as Hs
    exe = Hs.native_runner(os.path.join(tempfile.gettempdir(), "pad1660_vmrun"))
    r = subprocess.run(exe + [pack_path] + args + ["--seed", "1", "--max", str(MAX)], capture_output=True, text=True,
                       check=True)
    lines = r.stdout.splitlines()
    end = [x for x in lines if x.startswith("END")][-1]
    ev = [[int(v) for v in x.split()[1:]] for x in lines if x.startswith("E ")]
    return dict(kv.split("=") for kv in end.split()[1:]), ev


def loss_inputs(pack_path, scratch):
    """Nothing pressed; each clip ended CLIP_STEPS after it began (as a clip with no file stands on the machine)."""
    data = bytearray(MAX)
    seen = set()
    path = os.path.join(scratch, "loss.inputs")
    while True:
        with open(path, "wb") as f:
            f.write(data)
        end, ev = vmrun(pack_path, ["--inputs", path])
        starts = [e for e in ev if e[1] == 1 and e[0] not in seen]
        if not starts:
            n = int(end["steps"])
            return bytes(data[:n]), end, ev
        s = starts[0][0]
        seen.add(s)
        # the event is logged at the step index that made it; the host's bit is read CLIP_STEPS steps later
        data[s + CLIP_STEPS] |= 8


def chosen_steps(ev, n):
    """Steps to compare frames at: 4 s and the middle of each phase's play (after its title card), never in a clip."""
    out, phase_at = [], None
    clip = False
    for e in ev:
        step, typ = e[0], e[1]
        if typ == 1:
            clip = True
        elif typ == 2:
            clip = False
        elif typ == 3:
            phase_at = step
        elif typ in (4, 5) and phase_at is not None and not clip:
            a, b = phase_at + 90 + 240, (phase_at + 90 + step) // 2
            out += [s for s in (a, b) if phase_at + 90 < s < step]
            phase_at = None
    return sorted(set(out))[:8]


def main():
    out = os.path.abspath(sys.argv[1])
    os.makedirs(out, exist_ok=True)
    from pinball_decryptor.plugins.stern import video_mode_build as VMB
    proj, md = project(out)
    VMB.refresh(proj, log=print)
    pack = machine_pack(md)
    pp = os.path.join(out, "night_harbour.pack")
    with open(pp, "wb") as f:
        f.write(pack)
    runs = {}
    win_path = os.path.join(out, "win.inputs")
    end, _ = vmrun(pp, ["--bot", "--record", win_path])
    with open(win_path, "rb") as f:
        win = f.read()
    end2, ev = vmrun(pp, ["--inputs", win_path])
    assert end2 == end, (end, end2)
    runs["win"] = {"inputs": "win.inputs", "end": end, "events": ev, "steps_chosen": chosen_steps(ev, len(win))}
    loss, end, ev = loss_inputs(pp, tempfile.mkdtemp(prefix="pad1660_loss_"))
    with open(os.path.join(out, "loss.inputs"), "wb") as f:
        f.write(loss)
    runs["loss"] = {"inputs": "loss.inputs", "end": end, "events": ev, "steps_chosen": chosen_steps(ev, len(loss))}
    with open(os.path.join(out, "runs.json"), "w", encoding="utf-8") as f:
        json.dump(runs, f, indent=1)
    for k, r in runs.items():
        print(k, r["end"], "frames at", r["steps_chosen"])


if __name__ == "__main__":
    main()
