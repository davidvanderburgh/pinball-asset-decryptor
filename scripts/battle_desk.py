"""PAD-2738: play Split Flipper Battles at the desk with the machine's own rules (examples/battle_desk.c).

    from battle_desk import build, cfg_of, play

The balls and the two players are a model, not a machine: see battle_desk.c's head.
"""
import collections
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
EX = os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk", "examples")
FLOATS = ("pm_gfx_text", "pm_gfx_text_width")
#: what a gcc run needs to say it can't: a script piped to sh, on Windows through WSL
SH = ["wsl", "-e", "sh"] if sys.platform == "win32" else ["sh"]


def wsl_path(p):
    p = os.path.abspath(p).replace("\\", "/")
    return "/mnt/%s%s" % (p[0].lower(), p[2:]) if sys.platform == "win32" else p


def build(out="/tmp/PAD-2738/battle_desk", extra=""):
    """Compile the desk to *out* (a Linux path). Every pm_ call it does not answer itself is a stub giving 0."""
    script = """set -e
d=$(mktemp -d); trap 'rm -rf "$d"' EXIT; mkdir -p "$(dirname '{out}')"
gcc -std=gnu17 -O2 {extra} -w -c -o $d/b.o '{src}'
{{ for f in $(nm -u $d/b.o | awk '{{print $2}}' | grep '^p[am]_'); do
  case $f in pm_gfx_text|pm_gfx_text_width) echo "float $f(void) {{ return 0; }}";; *) echo "long $f(void) {{ return 0; }}";; esac
done; }} > $d/s.c
gcc -w {extra} -o '{out}' $d/b.o $d/s.c -lm
""".format(out=out, extra=extra, src=wsl_path(os.path.join(EX, "battle_desk.c")))
    r = subprocess.run(SH, input=script.encode(), capture_output=True)
    if r.returncode:
        raise RuntimeError(r.stderr.decode(errors="replace")[-3000:])
    return out


def shot_masks(port_name="godzilla_pro-1.17.port"):
    from pinball_decryptor.plugins.stern import split_battle as sb
    port = open(os.path.join(os.path.dirname(EX), "ports", port_name), encoding="utf-8").read()
    out = {}
    for ln in port.splitlines():
        p = ln.split(None, 2)
        if len(p) == 3 and p[0] == "shot":
            out[p[2].strip()] = int(p[1], 16)
    return sb, port, out


def cfg_of(cfg, sb, masks):
    """The text the desk reads: the card's own battle.cfg and which shots spin, bounce or can be hit at all."""
    def m(word):
        return sum(v for k, v in masks.items() if word(k.lower()))
    sides = cfg["sides"][0]["shots"] + cfg["sides"][1]["shots"] + [
        x for n in (cfg, sb.tour_of(cfg)) for r in n["rounds"][:n["n_rounds"]] for x in r["swap"]]
    reach = [k for k in masks if k in sides or "spinner" in k.lower() or "pop" in k.lower()]
    return sb.cfg_text(cfg, masks) + "desk %x %x %x %x\n" % (
        m(lambda k: "spinner" in k), m(lambda k: "pop" in k), m(lambda k: "target" in k), sum(masks[k] for k in reach))


#: the bot's own skills (core/mode_bot.SKILLS): the share of aimed shots that land, the share of misses that drain
SKILLS = {"beginner": (0.40, 0.22), "average": (0.62, 0.18), "good": (0.85, 0.12)}
R = collections.namedtuple("R", "match round h1 h2 full played secs a1 a2 n1 n2 f1 f2 off")


def play(exe, text, matches=500, tour=False, rounds=3, seed=1, skill=("average", "average"), cycle=2.0, verbose=False):
    a = [x for s in skill for x in SKILLS[s]]
    cmd = [exe, matches, int(tour), rounds, seed] + a + [cycle] + (["-v"] if verbose else [])
    r = subprocess.run((["wsl", "-e"] if sys.platform == "win32" else []) + [str(x) for x in cmd],
                       input=text.encode(), capture_output=True, timeout=300)
    if r.returncode:
        raise RuntimeError(r.stderr.decode(errors="replace")[-2000:] or "exit %d" % r.returncode)
    rs, ms = [], []
    lines = r.stdout.decode().splitlines()
    for ln in lines:
        p = ln.split()
        if p[0] == "R":
            v = [float(x) for x in p[1:]]
            rs.append(R(int(v[0]), int(v[1]), *v[2:]))
        elif p[0] == "M":
            ms.append([int(x) for x in p[1:]])
    return (rs, ms, lines) if verbose else (rs, ms)
