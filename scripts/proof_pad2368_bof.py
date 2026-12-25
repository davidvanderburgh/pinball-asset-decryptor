"""proof_pad2368_bof.py - the .stock files of the BoF games on the rig, hidden and muted.

    python scripts/proof_pad2368_bof.py <out dir> dune|labyrinth|winchester

Doubles what up to 32 of the game's own modes score, takes three switches from one of them, presses every
playfield switch once in one game and prints the runtime's STOCK lines.  Titles can run side by side.
"""
import collections
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools", "bof_emu", "modes"), os.path.join(ROOT, "tools", "spooky_emu", "modes")]
IMAGES = os.environ.get("PAD_BOF_IMAGES", "E:/D-drive backup 2026-12-23/Pinball/images/BoF")
UPDATES = {"dune": "dune.fun", "labyrinth": "lab.fun", "winchester": "winchester.fun"}
LATE = re.compile(r"scoop|vuk|lock|hole|subway|drain", re.I)


def wsl(path):
    path = os.path.abspath(path).replace("\\", "/")
    return "/mnt/%s%s" % (path[0].lower(), path[2:])


def main(out, title):
    import mkbofmodes as mk
    import mkspkmodes as spk
    from pinball_decryptor.webui.emulate_bof_core import title_keys
    ports = os.path.join(ROOT, "tools", "bof_emu", "modes", "ports")
    port = mk.load_port(max(n[:-5] for n in os.listdir(ports) if n.startswith(title + "-")))
    modes = port["stock"]["modes"]
    out = os.path.join(out, title)
    shutil.rmtree(out, ignore_errors=True)
    src = os.path.join(out, "modes")
    os.makedirs(src)
    loser = next(m for m in ("base", "ball_sw_monitor", "skillshot") if len(modes.get(m, {}).get("shots_off") or ()) > 2)
    off = [s for s in modes[loser]["shots_off"] if not LATE.search(s)][:3]
    names = [loser] + sorted((m for m in modes if modes[m].get("points") and m != loser),
                             key=lambda m: -len(modes[m].get("shots_off") or ()))
    for m in names[:spk.MAX_STOCK]:
        with open(os.path.join(src, m + ".stock"), "w") as f:
            f.write("mode = %s\n" % m + ("points_x = 2\n" if modes[m].get("points") else "")
                    + ("shots_off = %s\n" % " ".join(off) if m == loser else ""))
    problems = mk.check(src, port)[1]
    if problems:
        raise SystemExit("\n".join(problems))
    mk.stage(src, os.path.join(out, "pad"), port)
    sws = [s for s in port["switches"] if s and not spk.STOCK_NEVER.search(s)]
    sws = [s for s in sws if not LATE.search(s)] + [s for s in sws if LATE.search(s) and "drain" not in s]
    ids = port["switch_ids"]
    env = dict(os.environ, MSYS_NO_PATHCONV="1", BOF_KEYS=title_keys(), WSLENV="BOF_KEYS")
    with open(os.path.join(out, "rig.txt"), "w") as f:
        subprocess.run(["wsl", "-d", "PAD-Runtime", "-u", "root", "--", "bash",
                        wsl(os.path.join(ROOT, "scripts", "proof_pad2368_bof.sh")), title,
                        wsl(os.path.join(IMAGES, UPDATES[title])), wsl(out),
                        "%s %s %s" % tuple(ids[k] for k in ("coin_1", "start", "launch")),
                        " ".join(str(ids[s]) for s in sws)],
                       env=env, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    log = os.path.join(out, "pad_modes.log")
    text = open(log, encoding="utf-8", errors="replace").read() if os.path.isfile(log) else "NO LOG"
    theirs = set(re.findall(r"STOCK (\S+)\.stock:", text)) - set(names)
    if theirs:
        raise SystemExit("%s: this log is another run's (%s)" % (title, " ".join(sorted(theirs)[:4])))
    print("== %s, %s loses %s: %d lines" % (title, loser, " ".join(off), len(text.splitlines())))
    print("\n".join(ln for ln in text.splitlines() if "FAIL" in ln)[:1500])
    got = (re.search(r"STOCK \w+: (award .*|.* goes by.*)", ln) for ln in text.splitlines())
    for ln, n in collections.Counter(m.group(0) for m in got if m).most_common(25):
        print("%3d  %s" % (n, ln))


if __name__ == "__main__":
    main(*sys.argv[1:])
