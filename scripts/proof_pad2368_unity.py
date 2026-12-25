"""proof_pad2368_unity.py - the .stock files of Spooky's Unity games on the rig, hidden and muted.

    python scripts/proof_pad2368_unity.py <out dir> <title> all                 doubles what 32 of its modes score
    python scripts/proof_pad2368_unity.py <out dir> <title> <mode>:<switch>     that mode loses that switch too

Presses every playfield switch once in one game and prints the runtime's STOCK lines.
"""
import collections
import importlib.util
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMAGES = os.environ.get("PAD_SPOOKY_IMAGES",
                        "E:/D-drive backup 2026-12-23/Pinball/images/Spooky")
UPDATES = {"scooby_doo": "v2025.12.01.09.scooby", "beetlejuice": "v2026.09.15.11.beetlejuice",
           "halloween_78": "code_H78.pkg", "ultraman": "code_UM.pkg", "texas_chainsaw": "tcm-1_00.pkg",
           "evil_dead": "2026.07.15.ed", "legends_of_tera": "2025.10.08.looney"}
SKIP = re.compile(r"trough|coin|flipper|eos|start|tilt|slam|door|shooter|enter|escape|service|volume|topper|switch_|"
                  r"^(up|down|exit|menu|sd\d|plus|minus|left_?button|right_?button)$|subway|scoop|vuk|lock|hole|drain|"
                  r"motor|home|interlock|lane_eject", re.I)
LATE = re.compile(r"scoop|vuk|lock|hole", re.I)


def wsl(path):
    path = os.path.abspath(path).replace("\\", "/")
    return "/mnt/%s%s" % (path[0].lower(), path[2:])


def main(out, title, what):
    p = os.path.join(ROOT, "tools", "spooky_emu", "modes", "mkspkmodes.py")
    spec = importlib.util.spec_from_file_location("mk", p)
    mk = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mk)
    label = max(n[:-5] for n in os.listdir(mk.PORTS) if n.startswith(title + "-"))      # the newest
    port = mk.load_port(label)
    modes = port["stock"]["modes"]
    out = os.path.join(out, "%s_%s" % (title, re.sub(r"\W", "_", what)))
    shutil.rmtree(out, ignore_errors=True)
    src = os.path.join(out, "modes")
    os.makedirs(src)
    off = {}
    for w in ([] if what == "all" else what.split(",")):
        m, s = w.split(":")
        off.setdefault(m, []).append(s)
    takes = [m for m in modes if modes[m].get("points")]
    names = list(off) + sorted((m for m in takes if m not in off), key=lambda m: -len(modes[m].get("shots_off") or ()))
    for m in names[:mk.MAX_STOCK]:
        with open(os.path.join(src, m + ".stock"), "w") as f:
            f.write("mode = %s\n" % m + ("points_x = 2\n" if m in takes else "")
                    + ("shots_off = %s\n" % " ".join(off[m]) if m in off else ""))
    problems = mk.check_modes(src, port)[1]
    if problems:
        raise SystemExit("\n".join(problems))
    mk.stage(src, os.path.join(out, "pad"), port)
    sws = [s for s in port["switches"] if s and not SKIP.search(s)]
    sws += [s for s in port["switches"] if s and LATE.search(s) and not re.search("trough|eos", s, re.I)]
    env = "PAD_LABEL=PAD-2368-%s PAD_HIDDEN=1" % title       # its own holder: one holder can share a slot
    cmd = "%s bash %s %s %s --pad %s --hold 4 --switches '%s'" % (
        env, wsl(os.path.join(ROOT, "tools", "spooky_emu", "modes", "unity", "rigrun.sh")),
        "'%s'" % wsl(os.path.join(IMAGES, UPDATES[title])), wsl(out), wsl(os.path.join(out, "pad")), " ".join(sws))
    with open(os.path.join(out, "rig.txt"), "w") as f:
        subprocess.run(["wsl", "-d", "PAD-Runtime", "-u", "root", "--", "bash", "-c", cmd], stdout=f,
                       stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    log = os.path.join(out, "pad_modes.log" if mk.engine(port) == "godot" else "padunity.log")
    text = open(log, encoding="utf-8", errors="replace").read() if os.path.isfile(log) else "NO LOG"
    theirs = set(re.findall(r"STOCK (\S+)\.stock:", text)) - set(names)
    if theirs:
        raise SystemExit("%s: this log is another run's (%s)" % (title, " ".join(sorted(theirs)[:4])))
    lines = [ln.split("[managed] ")[-1] for ln in text.splitlines()]
    print("== %s %s: %d lines" % (title, what, len(lines)))
    print("\n".join(ln for ln in lines if "FAIL" in ln)[:1500])
    for ln, n in collections.Counter(ln for ln in lines if re.match(r"STOCK \w+: (award|.* goes by)", ln)).most_common(25):
        print("%3d  %s" % (n, ln))


if __name__ == "__main__":
    main(*sys.argv[1:])
