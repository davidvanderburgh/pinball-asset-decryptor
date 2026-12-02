"""PAD-1831 emulator proof: David's Godzilla stood still about 3 s when the ball reached the scoop for a lit video mode,
and the play a mode asked for ended with the scoop kicking the ball out AND a second ball launched.

PAD-1801's proof runs as it is (scripts/proof_pad1801_rig.py: a mode asks with the ball rolling, the video mode is only
lit, the asker hears "lit" and ends, the scoop holds the ball and the play begins there, the same steps and hash as the
native run of its recording). Its mode.log is then read for this ticket:

- while it is lit the picture set is read ahead ("being read ahead", "was read ahead", "read while it is lit");
- the play begins on the pictures it already holds ("loaded while it was lit"), and how many ms the play starts after
  the ball was held ("the play starts N ms after it began") - it was over 3000 on the machine;
- at its end no multiball of its own ("played on its own" / its "MULTIBALL") - the add-a-balls were the asker's.

Run: proof_pad1831_rig.py <out> --slot N (a slot taken for PAD-1831). Saved in <out>: rig shots, mode.log, result.json,
pad1831.json."""

import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad1801_rig as Q  # noqa: E402

P = Q.P
P.RIG_HELPER = P.RIG_HELPER.replace("PAD-1801", "PAD-1831").replace("PAD-1668", "PAD-1831")
_start = P.webui_shot.start_server


def _start_labelled(*a, **kw):
    env = dict(kw.get("extra_env") or {})
    env["PAD_LABEL"] = "PAD-1831"
    kw["extra_env"] = env
    return _start(*a, **kw)


P.webui_shot.start_server = _start_labelled
VIDEO = Q.VIDEO


def check(log):
    """What mode.log says of each play: read ahead, how soon it started, and what it paid at its end."""
    lines = log.splitlines()
    plays, cur = [], None
    for ln in lines:
        if re.search(r"pictures: .*%s\.padgfx is being read ahead" % VIDEO, ln):
            cur = {"read_ahead_begun": ln[-160:], "lines": []}
            plays.append(cur)
        if cur is None:
            continue
        if re.search(r"vm %s|pictures: .*%s|MULTIBALL|multiball" % (VIDEO, VIDEO), ln):
            cur["lines"].append(ln[-220:])
        m = re.search(r"pictures: .*was read ahead \(begun (\d+) ms ago, (\d+) ms waited", ln)
        if m:
            cur["read_ahead_ms"], cur["waited_ms"] = int(m.group(1)), int(m.group(2))
        if "its pictures were read while it is lit" in ln:
            cur["loaded_while_lit"] = True
        if "its pictures were loaded while it was lit" in ln:
            cur["begun_on_them"] = True
        m = re.search(r"pictures on the GPU after (\d+) ms", ln)
        if m and "gpu_ms" not in cur:
            cur["gpu_ms"] = int(m.group(1))
        m = re.search(r"vm %s: the play starts (\d+) ms after it began" % VIDEO, ln)
        if m:
            cur["starts_ms"] = int(m.group(1))
        if re.search(r"vm %s: .*played on its own" % VIDEO, ln):
            cur["own_multiball"] = ln[-200:]
        if re.search(r"vm %s: its \d+ add-a-ball\(s\) were for the mode that asked" % VIDEO, ln):
            cur["add_a_balls_to_the_asker"] = ln[-200:]
    for p in plays:
        p["ok"] = bool(p.get("read_ahead_ms") is not None and p.get("loaded_while_lit") and p.get("begun_on_them")
                       and p.get("starts_ms") is not None and p["starts_ms"] < 1000 and not p.get("own_multiball"))
        p["lines"] = p["lines"][:30]
    return plays


def main():
    out = os.path.abspath(sys.argv[1])
    rc = Q.main()
    with open(os.path.join(out, "mode.log"), encoding="utf-8", errors="replace") as f:
        plays = check(f.read())
    ok = len(plays) >= 2 and all(p["ok"] for p in plays)
    with open(os.path.join(out, "pad1831.json"), "w", encoding="utf-8") as f:
        json.dump({"pad1801_rc": rc, "plays": plays, "ok": ok}, f, indent=1)
    for p in plays:
        Q.say("PAD-1831 play: read ahead %s ms (waited %s), starts %s ms, GPU %s ms, own multiball %s, ok %s" % (
            p.get("read_ahead_ms"), p.get("waited_ms"), p.get("starts_ms"), p.get("gpu_ms"),
            bool(p.get("own_multiball")), p["ok"]))
    Q.say("PAD-1831 DONE ok=%s (PAD-1801 rc=%s)" % (ok, rc))
    return 0 if ok and rc == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
