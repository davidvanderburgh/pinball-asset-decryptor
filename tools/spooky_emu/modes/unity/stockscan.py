"""stockscan.py - PAD-2368: which of a Unity game's own modes a .stock file can change, written into its port.

    python stockscan.py <port.json> <folder of the game's decompiled Assembly-CSharp>

Writes "stock": {"modes": {class: {"points": true, "shots_off": [switches] or "*"}}}.  Only what PadStock.cs can do:
  points     the mode's code calls the game's score (Beetlejuice, Scooby-Doo: a mode it is built on may do so for it)
  shots_off  "*": the mode has one method every switch comes to; a list: the sw_<symbol>_active methods it has itself
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mkspkmodes import STOCK_NEVER                                             # noqa: E402

CLASS = re.compile(r"^(?:public |internal |abstract |sealed )*class (\w+)\s*:\s*(\w+)", re.M)
ABSTRACT = re.compile(r"^(?:public )?abstract class (\w+)", re.M)
HANDLER = re.compile(r"\bbool (sw_\w+)_active\(\)")
KINDS = {  # framework: (the score call, one method for every switch, awards follow "this")
    "bj": (r"\bScorePoints\(", r"override void SwitchHit\(Switch \w+\)", True),
    "scooby": (r"\b(?:score|audit)_points\(", r"override int process_message\(int\[\] \w+\)", True),
    "ed": (r"\baddScore\(", None, False),
    "pc": (r"\bScore\(", None, False),
    "pc-tcm": (r"\baddScore\(", None, False),
}


def kind(port):
    t = port.get("framework") or ""
    return {"beetlejuice": "bj", "evil_dead": "ed", "pinballController": "pc",
            "pinballController-tcm": "pc-tcm"}.get(t, "scooby")


def scan(port, folder):
    score, one, inherits = KINDS[kind(port)]
    src, base, abstract = {}, {}, set()
    for name in sorted(os.listdir(folder)):
        if name.endswith(".cs"):
            with open(os.path.join(folder, name), encoding="utf-8-sig", errors="replace") as f:
                text = f.read()
            abstract.update(ABSTRACT.findall(text))
            m = CLASS.search(text)
            if m:
                src[m.group(1)], base[m.group(1)] = text, m.group(2)
    if "Mode" not in base and not os.path.isfile(os.path.join(folder, "Mode.cs")):
        raise SystemExit("%s: no Mode.cs" % folder)

    def line(c):                       # c and the modes it is built on, Mode itself left out
        out = []
        while c in base and c != "Mode":
            out.append(c)
            c = base[c]
        return out if c == "Mode" else []

    sws = {s.lower(): s for s in port["switches"] if s and not STOCK_NEVER.search(s)}
    modes = {}
    for c in sorted(src, key=str.lower):
        chain = line(c)
        if not chain or c in abstract:
            continue
        e = {}
        if any(re.search(score, src[x]) for x in (chain if inherits else [c])):
            e["points"] = True
        if one:
            if re.search(one, src[c]):
                e["shots_off"] = "*"
        elif not re.search(r"\bbool sw_any", src[c]):      # it would still hear the switch there
            mine = sorted({sws[h[3:].lower()] for h in HANDLER.findall(src[c]) if h[3:].lower() in sws})
            if mine:
                e["shots_off"] = mine
        if e:
            modes[c] = e
    return {"modes": modes}


def write(path, text, stock):
    """The port with its "stock" block last, one mode a line and its other keys a line each, the rest as it was."""
    crlf = "\r\n" in text
    text = re.sub(r',\n "stock": \{\n.*?\n \}(?=\n\})', "", text.replace("\r\n", "\n"), flags=re.S).rstrip()
    rows = ['   %s: %s' % (json.dumps(c), json.dumps(e)) for c, e in stock["modes"].items()]
    text = text[:-1].rstrip() + ',\n "stock": {\n  "modes": {\n' + ",\n".join(rows) + "\n  }" \
        + "".join(",\n  %s: %s" % (json.dumps(k), json.dumps(v)) for k, v in stock.items() if k != "modes") + "\n }\n}\n"
    if json.loads(text)["stock"] != stock:
        raise SystemExit("%s: did not write as meant" % path)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text.replace("\n", "\r\n") if crlf else text)


def main(argv):
    path, folder = argv
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    port = json.loads(text)
    port["stock"] = scan(port, folder)
    write(path, text, port["stock"])
    m = port["stock"]["modes"].values()
    print("%s: %d modes, %d take points, %d take shots_off" % (
        os.path.basename(path), len(m), sum("points" in x for x in m), sum("shots_off" in x for x in m)))


if __name__ == "__main__":
    main(sys.argv[1:])
