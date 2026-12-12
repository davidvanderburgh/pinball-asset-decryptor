"""PAD-2041: the Modes tab's Script page on a Jersey Jack blocks mode, proven in the emulator.

One blocks mode on Guns N' Roses 3.03 is turned into the Script page's text by the JJP tab's own call
(jjp_blocks_script), read back by its own call (jjp_blocks_read_script) and saved as the app saves a blocks mode
(custom_modes.save_blocks: its .blocks.json and the C++ it makes). The C++ must match what the program made before
the round trip. ``mkjjpmodes.py code`` then builds it, and the rig (watch.sh with JJP_MODS_DIR) plays it.

    python proof_pad2041.py <out dir>          -> <out>/GunsNRoses-v03.03 (the mode folder: JJP_MODS_DIR)
    python proof_pad2041.py --check <jjpmodes.log>

The mode, PROOF: switch_target_jam starts it (30 s). The left ramp scores 100,000 and counts; the left orbit, the
second time, ends it; every scoring shot logs; 25 s left logs.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)

LABEL = "GunsNRoses-v03.03"
START, RAMP, ORBIT = "switch_target_jam", "switch_ramp_left_made", "switch_orbit_left_hi"
#: what jjpmodes.log must show, in order of play
EXPECT = ["P2041 started", "P2041 ramp 1", "P2041 any shot", "P2041 25 s left", "P2041 ramp 2",
          "P2041 orbit 2: the end", "P2041 over"]


def n(v):
    return {"k": "num", "v": v}


def log(t):
    return {"op": "log", "text": t}


def program():
    hits = lambda s: {"k": "hits", "shot": s}  # noqa: E731
    return {"format": 1, "vars": [{"name": "ramps", "reset": "mode"}], "scripts": [
        {"hat": {"kind": "mode_start"}, "do": [{"op": "set", "var": "ramps", "value": n(0)}, log("P2041 started")]},
        {"hat": {"kind": "shot", "shot": RAMP, "when": "running"}, "do": [
            {"op": "change", "var": "ramps", "by": n(1)},
            {"op": "score", "points": n(100000)},
            {"op": "if", "cond": {"k": "cmp", "op": "=", "a": {"k": "var", "name": "ramps"}, "b": n(1)},
             "then": [log("P2041 ramp 1")], "else": [log("P2041 ramp 2")]}]},
        {"hat": {"kind": "shot", "shot": ORBIT, "when": "running"}, "do": [
            {"op": "if", "cond": {"k": "cmp", "op": ">=", "a": hits(ORBIT), "b": n(2)},
             "then": [log("P2041 orbit 2: the end"), {"op": "end_mode"}], "else": [log("P2041 orbit 1")]}]},
        {"hat": {"kind": "any_shot"}, "do": [log("P2041 any shot")]},
        {"hat": {"kind": "seconds_left", "seconds": 25}, "do": [log("P2041 25 s left")]},
        {"hat": {"kind": "mode_end"}, "do": [log("P2041 over")]},
    ]}


def main(out):
    os.environ["PAD_JJP_MODES_DIR"] = os.path.abspath(out)
    from pinball_decryptor.plugins.jjp import block_modes as JB
    from pinball_decryptor.plugins.jjp import custom_modes as CM
    from pinball_decryptor.webui.modes_jjp import JjpModesMixin
    d = CM.title_dir(LABEL)
    for fn in list(CM.mode_files(LABEL)):
        CM.delete_mode(LABEL, fn)
    fn = CM.new_mode(LABEL, "Proof", "blocks")
    CM.write_mode(LABEL, fn, dict(CM.read_mode(LABEL, fn), start=START, start_count="1", shots=" ".join((RAMP, ORBIT)),
                                  seconds="30"))
    tab = JjpModesMixin.__new__(JjpModesMixin)
    made = CM.BM.normalize(program())
    text = tab.jjp_blocks_script(program())["text"]
    got = tab.jjp_blocks_read_script(text)
    if "program" not in got:
        print("PROBLEM the Script page could not read its own text: %s" % got)
        return 1
    with open(os.path.join(d, fn[:-5] + ".script.py"), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    CM.save_blocks(LABEL, fn, got["program"])
    same_cpp = JB.to_cpp(got["program"], "Proof", "x") == JB.to_cpp(made, "Proof", "x")
    print("SCRIPT %d lines, read back %s, its C++ %s" % (text.count("\n") + 1,
                                                       "unchanged" if got["program"] == made else "CHANGED",
                                                       "the same" if same_cpp else "DIFFERENT"))
    print("MODES=%s" % d)
    print("FILES=%s" % " ".join(sorted(os.listdir(d))))
    return 0 if got["program"] == made and same_cpp else 1


def check(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    at, missing = 0, []
    for e in EXPECT:
        i = text.find(e, at)
        if i < 0:
            missing.append(e)
        else:
            at = i
    for e in missing:
        print("MISSING %s" % e)
    print("%d of %d expected lines there, in order" % (len(EXPECT) - len(missing), len(EXPECT)))
    return 1 if missing else 0


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--check":
        sys.exit(check(sys.argv[2]))
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
