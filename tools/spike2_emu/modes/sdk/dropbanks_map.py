#!/usr/bin/env python3
"""dropbanks_map.py - the `text drop_*` lines of the ports (PAD-2681).

    dropbanks_map.py <elf dir> [<elf dir> ...]    rewrite each port's drop target lines from its own program

A program is found by its name: <port name>*.elf, or <game>-<v>_<v>_*spike3*.elf for a Spike 3 port. A port whose program is
not there takes its title's newest port's lines: they hold no address, and the runtime checks each method's fingerprint
on the machine before it calls it. With no program of the title at all it keeps its own. What the lines are: pinball_decryptor/plugins/stern/dropbanks.py.
"""
import glob
import os
import re
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
if os.path.isdir(os.path.join(_ROOT, "pinball_decryptor")) and _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from pinball_decryptor.plugins.stern import dropbanks  # noqa: E402

PORTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ports")
OURS = re.compile(r"text drop_|# the drop targets a mode can reset")


def program(dirs, name, spike3):
    pat = name.replace(".", "_") + "_*spike3*.elf" if spike3 else name + "*.elf"
    return next((p for d in dirs for p in sorted(glob.glob(os.path.join(d, pat))) if ("spike3" in p) == spike3), None)


def rewrite(text, block):
    """The port with its drop target lines replaced where they stand (at its end when it has none)."""
    lines = text.split("\n")
    at = next((i for i, x in enumerate(lines) if OURS.match(x)), None)
    rest = [x for x in lines if not OURS.match(x)]
    if at is None:
        while rest and not rest[-1].strip():
            rest.pop()
        return "\n".join(rest + ([""] + block if block else [])) + "\n"
    return "\n".join(rest[:at] + block + rest[at:])


def kept(text, game, spike3):
    """The block a port already has, each bank's line followed by its switches' (no program here to read them from)."""
    where, out = (dropbanks.SWITCHES3 if spike3 else dropbanks.SWITCHES).get(game, {}), []
    for x in text.split("\n"):
        if OURS.match(x) and "_sw " not in x:
            out.append(x)
            ident = x.split()[1][len("drop_"):] if x.startswith("text ") else ""
            if ident in where:
                out.append("text drop_%s_sw %s %s" % ((ident,) + where[ident]))
    return out


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    for sub in ("", "spike3"):
        folder, newest = os.path.join(PORTS, sub), {}
        names = [f[:-5] for f in os.listdir(folder) if f.endswith(".port")]
        for name in sorted(names, key=lambda n: (n.split("-")[0], [-int(x) for x in n.split("-")[1].split(".")])):
            game, elf = name.split("-")[0], program(argv, name, bool(sub))
            if game not in dropbanks.BANKS:
                continue
            if elf:
                with open(elf, "rb") as f:
                    newest.setdefault(game, dropbanks.lines(f.read(), game))
            block = newest.get(game, [])
            path = os.path.join(folder, name + ".port")
            with open(path, encoding="utf-8", newline="") as f:
                text = f.read()
            block = block or kept(text, game, bool(sub))
            new = rewrite(text, block)
            if new != text:
                with open(path, "w", encoding="utf-8", newline="") as f:
                    f.write(new)
            print("%-32s %-8s %s" % (name, "read" if elf else "carried", " ".join(block[1].split()[2:]) if block else "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
