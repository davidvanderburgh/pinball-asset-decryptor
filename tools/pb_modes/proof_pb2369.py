"""proof_pb2369.py <port label> <out dir> - PAD-2369's rig proof: one Blocks mode, VAR, that uses each block PAD-2369
gave the PB palette. proof_pb2369.sh plays it.

  Every 2 s of it adds 1 to the variable "g". "When g changes" logs its value; "when g becomes 3" adds 3 to the online
  count VUKS and, on Predator, switches the flippers off; "when g becomes 5" switches them on again.
  Queen: the mode carries a video mode (won when its 8 s are up) that plays as it starts at the left VUK. Its When-over
  script logs whether it was won, its score and what it paid.
  Predator: switch A starts it; it runs 14 s with no video mode.

<out dir>/vm padmodes.cfg (PADVM_DIR). Prints the start switch.
"""
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
label, out = sys.argv[1], os.path.abspath(sys.argv[2])
shutil.rmtree(os.path.join(out, "home"), ignore_errors=True)
os.environ["PAD_PB_MODES_DIR"] = os.path.join(out, "home")
sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), HERE]
from pinball_decryptor.core.video_mode import document as D  # noqa: E402
from pinball_decryptor.plugins.pb import custom_modes as PM, score_feed as PF, video_modes as PV  # noqa: E402


def n(v):
    return {"k": "num", "v": v}


def log(t):
    return {"op": "log", "text": t}


def data(name, v):
    return {"op": "log", "what": "data", "name": name, "value": v}


G = {"k": "var", "name": "g"}


def program(start, fast):
    flip = lambda to: [{"op": "flippers", "to": to}] if fast else []     # noqa: E731
    ch = lambda **k: dict({"kind": "var_changed", "var": "g", "when": "running"}, **k)     # noqa: E731
    scripts = [
        {"hat": {"kind": "shot", "shot": start, "when": "idle"}, "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "mode_start"}, "do": [log("VAR started")]},
        {"hat": {"kind": "every", "seconds": 2}, "do": [{"op": "change", "var": "g", "by": n(1)}]},
        {"hat": ch(test="any", value=0), "do": [data("g is", G)]},
        {"hat": ch(test="is", value=3), "do": [log("g became 3"), {"op": "online_add", "count": "VUKS", "by": G}] + flip("off")},
        {"hat": ch(test="is", value=5), "do": [log("g became 5")] + flip("on")},
        {"hat": {"kind": "mode_end"}, "do": [log("VAR ended")]}]
    if not fast:
        scripts[3]["do"].append(data("on the screen", {"k": "video_playing"}))
        scripts.append({"hat": {"kind": "video_done"}, "do": [data(w, {"k": "video_result", "what": w})
                                                              for w in ("won", "score", "paid")]})
    return {"vars": [{"name": "g", "reset": "mode"}], "scripts": scripts}


port = PM.load_port(label)
fast = port["proto"] == "fast"
if fast:
    from proof_pbmodes_keys import picks
    start = picks(port)[0][0]
    fn = "1_var.mode"
    d = PM.title_dir(label)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, fn), "w", encoding="utf-8", newline="\n") as f:
        f.write("name = var\ntitle = VAR\nshots = %s\nseconds = 14\npoints = 0\n" % picks(port)[0][1])
else:
    start = "left_vuk"
    slug, fn = PV.new_video_mode(label, "VAR", kind="mash")
    p = PV.doc_path(label, slug)
    doc = D.load(p)
    doc["phases"][0].update(length_s=8, win=[{"when": "time_up"}], lose=[])
    D.save(p, doc)
    m = PM.read_mode(label, fn)
    m.update(start=start, points="1000", complete_points="50000")
    PM.write_mode(label, fn, m)
with open(PM.blocks_path(label, fn), "w", encoding="utf-8", newline="\n") as f:
    json.dump(program(start, fast), f, indent=1)
modes, problems = PM.check(label)
if problems:
    sys.exit("\n".join(problems))
vm = os.path.join(out, "vm")
shutil.rmtree(vm, ignore_errors=True)
os.makedirs(vm)
PF.save(label, True, "http://127.0.0.1:9/")    # an online count is only kept while a feed is on (nothing listens)
cfg, _ = PM.mk().build_cfg(PM.title_dir(label), port, vm)
PM.stage(label, vm)
print("\n".join(ln for ln in open(cfg, encoding="utf-8").read().splitlines() if ln.startswith(("b", "vmode"))))
print("SW=%d" % port["switch_ids"][start])
