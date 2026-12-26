#!/usr/bin/env python3
"""lampplaces.py - where a P-ROC game's lamps are, from the game's own files, into its port (PAD-2369).

    lampplaces.py <port label> <stock update (.pkg, .zip) or the unpacked game's folder> [<folder for the decrypted copy>]

The Blocks editor's drawn light shows run over the lamps' places. American Pinball's and Dutch Pinball's games keep
them in pixels, y down: as x / y (Dutch Pinball: machine_x / machine_y) of a lamp in the machine's yaml (APLEDs,
PRLEDs, PRLamps), or in the lamp show editor's .layout file. A lamp at 0, 0 was never placed. The port gets

    lamp_xy   {lamp: [x 0-300 left to right, y 0-600 backbox to flippers]}
    lamp_gi   the general lighting's lamps (a show keeps, darkens or flashes them as one)

A game without places (Legends of Valhalla) gets neither, and its palette leaves the block out with the reason.
"""
import json
import os
import re
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mkprocmodes as MK        # noqa: E402

LAMP_SECTIONS = ("APLEDs", "PRLEDs", "PRLamps", "PRMatrixLamps")
_GI = re.compile(r"^gi(?![a-z])|(?<![A-Za-z])GI(?![A-Za-z])|(?<=[a-z])GI(?![a-z])")


def sources(path, work):
    """(name, text) of every yaml and .layout file of the game."""
    if os.path.isdir(path):
        for base, dirs, files in os.walk(path):
            dirs[:] = [d for d in dirs if d not in ("assets", "apiav", "ApiLib")]
            for f in files:
                if f.endswith((".yaml", ".layout")):
                    with open(os.path.join(base, f), encoding="utf-8", errors="replace") as fh:
                        yield os.path.relpath(os.path.join(base, f), path), fh.read()
        return
    plain = path
    if path.endswith(".pkg"):
        plain = os.path.join(work, os.path.basename(path) + ".zip")
        MK._ap_crypto().decrypt_aes_pkg(path, plain)
    try:
        with zipfile.ZipFile(plain) as z:
            for n in z.namelist():
                if n.endswith((".yaml", ".layout")) and "/assets/" not in "/" + n:
                    yield n, z.read(n).decode("utf-8", "replace")
    finally:
        if plain != path:
            os.remove(plain)


def places_in(name, text):
    """({lamp or switch: (x, y)}, the names its file tags gi)"""
    import yaml
    if not re.search(r"^\s+(machine_)?x:", text, re.M):
        return {}, set()
    try:
        doc = yaml.load(text.replace("\t", "    "), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
    except yaml.YAMLError:
        return {}, set()
    if not isinstance(doc, dict):
        return {}, set()
    got, gi = {}, set()

    def one(n, d):
        for kx, ky in (("x", "y"), ("machine_x", "machine_y")) if isinstance(d, dict) else ():
            if isinstance(d.get(kx), (int, float)) and isinstance(d.get(ky), (int, float)):
                if d[kx] or d[ky]:
                    got[str(n)] = (d[kx], d[ky])
                break
        if str(n) in got:
            if "gi" in re.split(r"[,\s]+", str(d.get("tags") or "")):
                gi.add(str(n))
    if name.endswith(".layout"):
        for part in doc.values():
            for item in part if isinstance(part, list) else ():
                for n, d in item.items() if isinstance(item, dict) else ():
                    one(n, d)
    else:
        for sec in LAMP_SECTIONS:
            for n, d in (doc.get(sec) or {}).items() if isinstance(doc.get(sec), dict) else ():
                one(n, d)
    return got, gi


def fit(got):
    """Pixels -> 0-300 by 0-600 over what the file places."""
    xs, ys = [p[0] for p in got.values()], [p[1] for p in got.values()]
    x0, y0, w, h = min(xs), min(ys), (max(xs) - min(xs)) or 1, (max(ys) - min(ys)) or 1
    return {n: [int(round((x - x0) * 300.0 / w)), int(round((y - y0) * 600.0 / h))] for n, (x, y) in got.items()}


def main(argv):
    label, path = argv[0], argv[1]
    work = argv[2] if len(argv) > 2 else os.path.dirname(os.path.abspath(path))
    dst = os.path.join(MK.PORTS, label + ".json")
    with open(dst, encoding="utf-8") as f:
        port = json.load(f)
    lamps = {n.lower(): n for n in port.get("lamps") or ()}
    best, src, tagged = {}, "", set()
    for name, text in sources(path, work):
        got, gi = places_in(name, text)
        got = {n: p for n, p in got.items() if not n.lower().startswith("unused")}
        tagged |= gi
        here = {lamps[n.lower()]: p for n, p in (fit(got) if got else {}).items() if n.lower() in lamps}
        if len(set(map(tuple, here.values()))) > len(set(map(tuple, best.values()))):
            best, src = here, name
    if len(best) < 10:
        print("%s: no lamp places in the game's files" % label)
        return 1
    port["lamp_xy"] = {n: best[n] for n in sorted(best)}
    port["lamp_gi"] = sorted(n for n in lamps.values() if n in tagged or _GI.search(n))
    with open(dst, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(port, indent=1, sort_keys=True) + "\n")
    print("%s: %d of %d lamps placed, %d general lighting (%s)" % (label, len(best), len(lamps), len(port["lamp_gi"]), src))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
