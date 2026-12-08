#!/usr/bin/env python3
"""jjppreview.py - try one title's mode inside ANOTHER title's game (PAD-1948).

A JJP game runs only with its own Sentinel key.  A mode written for a title whose key is not at
hand (Godfather's Kiss the Ring) can still be played on the rig inside a title whose key is: this
writes a copy of the mode folder for that other game.

    python3 jjppreview.py --modes <the mode folder> --only kiss_the_ring --map <names.map>
                          --port modes/ports/<the other title>.json --extract <the first title's extract>
                          --out <the preview folder>

  * names.map: `<the mode's name> = <the other game's name>` lines - switches, lamps, coils, fonts
    and game modes.  Every name of the mode that the other game lacks must be there.  A line
    `mode: <key> = <value>` sets that key in the preview's .mode (what the other game needs).
  * the first title's own sounds (se_*) are not in the other game, so each becomes a file from the
    extract (its `se_X` is the extract's `X.wav` or `X.ogg`), played as a sound of the mode's own:
    form keys take the file, and the code's jm_sound names go on a `sound_files` line.
  * rules, pictures, videos and screen places are copied unchanged: what plays is the same mode.

What a preview cannot show is the first title's own playfield and its own game modes around it.
"""
import argparse
import json
import os
import re
import shutil
import sys

NAME = re.compile(r"\b(?:d?switch|coil|lp|ls|se|font)_[A-Za-z0-9_]+\b")
SOUND_KEYS = ("sound_start", "sound_shot", "sound_end", "sound_complete", "music", "sound_like", "music_like")


def read_map(path):
    out, extra = {}, []
    with open(path, encoding="utf-8") as f:
        for line in f:
            s = line.split("#", 1)[0].strip()
            if s.startswith("mode:"):                  # a line of the preview's own .mode
                extra.append(s[5:].strip())
            elif "=" in s:
                k, v = (x.strip() for x in s.split("=", 1))
                out[k] = v
    return out, extra


def sound_index(extract):
    idx = {}
    for dp, _dn, fns in os.walk(os.path.join(extract, "sound")):
        for fn in fns:
            stem, ext = os.path.splitext(fn)
            if ext.lower() in (".wav", ".ogg"):
                idx.setdefault(stem, os.path.join(dp, fn))
    return idx


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--modes", required=True)
    ap.add_argument("--only", required=True, help="the mode to take: its .mode file's name without .mode")
    ap.add_argument("--map", required=True)
    ap.add_argument("--port", required=True)
    ap.add_argument("--extract", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    names, extra = read_map(a.map)
    port = json.load(open(a.port, encoding="utf-8"))
    has = set(port["switches"]) | set(port["lamps"]) | set(port["lamp_groups"]) | set(port["fonts"]) \
        | set(port["sounds"]) | {c["symbol"] for c in port["coils"]}
    modes = set((port.get("played") or {}).get("names") or ())
    sounds = sound_index(a.extract)
    os.makedirs(a.out, exist_ok=True)
    missing, files = [], {}

    def swap(text, code):
        used = []

        def one(m):
            n = m.group(0)
            n2 = names.get(n, n)
            if n2 in has:
                return n2
            if n.endswith("_") and m.string.startswith("%", m.end()) and any(h.startswith(n2) for h in has):
                return n2                          # a strip's pattern ("lp_l_rail_%02d"): this game's lamps by that start
            if n.startswith("se_") and n[3:] in sounds:
                fn = os.path.basename(sounds[n[3:]])
                files[fn] = sounds[n[3:]]
                used.append(fn)
                return fn
            missing.append(n)
            return n
        return NAME.sub(one, text), used

    mode_text = open(os.path.join(a.modes, a.only + ".mode"), encoding="utf-8").read()
    lines, code = [], ""
    for line in mode_text.splitlines():
        k = line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else ""
        if k == "code":
            code = line.split("=", 1)[1].strip()
        if k in ("start_all", "progress", "start_after", "in_place_of", "allow_game_modes"):
            head, val = line.split("=", 1)
            words = [names.get(w, w) for w in val.split()]
            bad = [w for w in words[:None if k != "progress" else 1] if w not in modes and k != "progress"]
            if k == "progress" and words[0] not in modes:
                bad = [words[0]]
            missing.extend(bad)
            line = head.rstrip() + " = " + " ".join(words)
        elif k:
            head, val = line.split("=", 1)             # the value only: a key (font_title) is no name
            line = head + "=" + swap(val, False)[0]
        lines.append(line)
    code_files = []
    if code:
        src, code_files = swap(open(os.path.join(a.modes, code + ".cpp"), encoding="utf-8").read(), True)
        open(os.path.join(a.out, code + ".cpp"), "w", encoding="utf-8", newline="\n").write(src)
    if code_files:
        lines.append("sound_files = " + " ".join(sorted(set(code_files))))
    keys = {e.split("=", 1)[0].strip() for e in extra}
    lines = [l for l in lines if l.split("=", 1)[0].strip() not in keys] + extra
    open(os.path.join(a.out, a.only + ".mode"), "w", encoding="utf-8", newline="\n").write("\n".join(lines) + "\n")
    # title.cfg: the game named, the rest (the attract menu's look) with its names swapped
    tl = ["game = " + port["game"]]
    tc = os.path.join(a.modes, "title.cfg")
    for line in open(tc, encoding="utf-8").read().splitlines() if os.path.isfile(tc) else ():
        k = line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else ""
        if k and k != "game":
            head, val = line.split("=", 1)
            tl.append(head + "=" + swap(val, False)[0])
    open(os.path.join(a.out, "title.cfg"), "w", encoding="utf-8", newline="\n").write("\n".join(tl) + "\n")
    # every picture and video the mode folder holds, and the sounds taken from the extract
    for fn in os.listdir(a.modes):
        if fn.lower().endswith((".png", ".jpg", ".jpeg", ".webm", ".mkv", ".mp4", ".wav", ".ogg")):
            shutil.copyfile(os.path.join(a.modes, fn), os.path.join(a.out, fn))
    for fn, src in files.items():
        shutil.copyfile(src, os.path.join(a.out, fn))
    if missing:
        print("jjppreview: %s has no stand-in in %s for: %s" % (os.path.basename(a.map), port["game"],
                                                              " ".join(sorted(set(missing)))), file=sys.stderr)
        return 1
    print("preview of %s for %s in %s: %d sound file(s) from the extract" % (a.only, port["game"], a.out, len(files)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
