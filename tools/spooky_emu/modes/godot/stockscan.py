"""stockscan.py - PAD-2368: which of a Godot game's own modes a .stock file can change, written into its port.

    python stockscan.py <port.json> <folder of the game's decompiled scripts>

Writes "stock": {"modes": {key in Modes.all_modes: {"points": [declarations], "shots_off": [switches]}}}.  A
Godot script says neither who called it nor what its functions take, so pad_stock.gd needs both from here:
  points     the declarations of the mode's functions that call the game's score; each one is wrapped
  shots_off  the playfield switches the mode has an sw_<name>_active for
"""
import glob
import importlib.util
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from mkspkmodes import STOCK_NEVER                                             # noqa: E402

SCORE = re.compile(r"(?<![\w.])(?:Game\.)?(?:score|score_mode_points)\(")
FUNC = re.compile(r"^func (\w+)\((.*)\)\s*(?:->\s*([\w.\[\]]+)\s*)?:")
KEYS = re.compile(r'"(\w+)"\s*:\s*(\w+)\.new\(')


def functions(text):
    """{name: (declaration, body)} of a script's own functions."""
    out, name = {}, None
    for ln in text.splitlines():
        m = FUNC.match(ln)
        if m:
            name = m.group(1)
            out[name] = ["%s(%s)%s" % (name, m.group(2).strip(), " -> " + m.group(3) if m.group(3) else ""), ""]
        elif re.match(r"\S", ln):
            if name and not ln.startswith("#"):
                name = None
        elif name and not ln.lstrip().startswith("#"):
            out[name][1] += ln + "\n"
    return out


def scan(port, folder):
    src = {}
    for f in glob.glob(os.path.join(folder, "**", "*.gd"), recursive=True):
        with open(f, encoding="utf-8") as h:
            src[os.path.relpath(f, folder).replace("\\", "/")] = h.read()
    classes = {m.group(1): f for f, s in src.items() for m in [re.search(r"^class_name\s+(\w+)", s, re.M)] if m}
    keys = dict(KEYS.findall("\n".join(ln for ln in src["autoloads/mode_controller.gd"].splitlines()
                                       if not ln.lstrip().startswith("#"))))
    sws = {s for s in port["switches"] if s and not STOCK_NEVER.search(s)}
    modes, odd = {}, []
    for key in port["game_modes"]:
        f = classes.get(keys.get(key))
        have = {}                      # the mode's functions and those it is built on, the nearest first
        seen = set()
        while f and f not in seen and "/modes/" in "/" + f:
            seen.add(f)
            for n, d in functions(src[f]).items():
                have.setdefault(n, d)
            m = re.search(r"^extends\s+(\S+)", src[f], re.M)
            b = m.group(1).strip('"').replace("res://", "") if m else ""
            f = classes.get(b) or (b if b in src else None)
        e, wrap = {}, []
        for n, (decl, body) in sorted(have.items()):
            if SCORE.search(body):
                if "await " in body or n == "_init":
                    odd.append("%s.%s: await or _init, left alone" % (key, n))
                else:
                    wrap.append(decl)
        if wrap:
            e["points"] = wrap
        # the menu and test pages are modes too: a page that lost a switch would only be a broken page
        off = sorted(s for s in sws if "sw_%s_active" % s in have
                     and have["sw_%s_active" % s][0].count(",") == 0 and "()" not in have["sw_%s_active" % s][0])
        if off and port["game_mode_types"].get(key, [0])[0] != 0:      # 0 SYSTEM: the machine's own
            e["shots_off"] = off
        if e:
            modes[key] = e
    return {"modes": modes}, odd


def main(argv):
    path, folder = argv
    spec = importlib.util.spec_from_file_location("unity_stockscan",
                                                  os.path.join(os.path.dirname(HERE), "unity", "stockscan.py"))
    un = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(un)
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    stock, odd = scan(json.loads(text), folder)
    un.write(path, text, stock)
    m = stock["modes"].values()
    print("%s: %d modes, %d take points (%d functions), %d take shots_off" % (
        os.path.basename(path), len(m), sum("points" in x for x in m), sum(len(x.get("points", ())) for x in m),
        sum("shots_off" in x for x in m)))
    for o in odd:
        print("  " + o)


if __name__ == "__main__":
    main(sys.argv[1:])
