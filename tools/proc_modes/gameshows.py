#!/usr/bin/env python3
"""gameshows.py - the light shows a P-ROC game ships, from its own files, into its port (PAD-2369).

    gameshows.py <port .json> <stock update (.pkg, .zip) or the unpacked game's folder>

The Blocks editor's "Run a light show of the game" picks one by name; padblocks_proc.py plays it with the game's own
player. The port gets

    game_shows   {name: what the game's player opens}

American Pinball and Alice Cooper: a file under assets/lampshows. Rick and Morty: a module of assets.lampshows. The
Big Lebowski: a sequence, seq_lightshow_<name>, of the game's Assets.
"""
import json
import os
import re
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "ap_emu"))

_FILE = re.compile(r"(?:^|/)assets/lampshows/(.+)\.(lampshow|lightshow|pyc)$")
_SEQ = re.compile(r"(?:^|/)assets/sequences/(?:seq_)?(lightshow_[^/]+)/[^/]+\.lampshow$")
#: Rick and Morty's helpers beside its shows
_NOT_SHOWS = ("__init__", "convert", "list_convert", "blank_list")


def names(path):
    """Every file's name in the update or the folder, with forward slashes."""
    if os.path.isdir(path):
        return [os.path.relpath(os.path.join(b, f), path).replace(os.sep, "/")
                for b, _d, files in os.walk(path) for f in files]
    if path.endswith(".pkg"):
        import mkapmulti
        path = mkapmulti.PkgReader(path)
    with zipfile.ZipFile(path) as z:
        return z.namelist()


def shows_in(files):
    seqs = {m.group(1): "seq_" + m.group(1) for m in map(_SEQ.search, files) if m}
    if seqs:
        return {n[len("lightshow_"):]: s for n, s in seqs.items()}
    found = [m.groups() for m in map(_FILE.search, files) if m]
    if ("blank_list", "pyc") in found:                   # Rick and Morty's: compiled from the files beside them
        return {n: n for n, ext in found if ext == "pyc" and "/" not in n and n not in _NOT_SHOWS}
    return {n: "%s.%s" % (n, ext) for n, ext in found if ext != "pyc"}


def main(argv):
    with open(argv[0], encoding="utf-8") as f:
        text = f.read()
    port, shows = json.loads(text), shows_in(names(argv[1]))
    if not shows:
        print("%s: no light shows in the game's files" % argv[0])
        return 1
    port["game_shows"] = shows
    ordered = list(json.loads(text)) == sorted(json.loads(text))
    with open(argv[0], "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(port, indent=1, sort_keys=ordered) + "\n")
    print("%s: %d light shows" % (os.path.basename(argv[0]), len(shows)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
