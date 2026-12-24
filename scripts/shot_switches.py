"""Make resources/shot_switches.json: each Spike title's playfield switch names, for Play statistics (PAD-2341).

    python scripts/shot_switches.py <folder of switch lists>

A switch list is what the emulator reads from a title's own table (/dump/tables/<title>/switch_list.txt): id, number,
node, bit and name a line.  Only the playfield's switches are kept.  The folder holds <title>.txt files, or
<title>/tables/game/switch_list.txt as this writes them off a Spike 3 game program, with no emulator run:

    python tools/spike3_emu/s3bridge.py --switches <folder>/<title> <game program>

Run it again when a title is added: the titles in the folder are added or replaced, the others stay as they are.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "pinball_decryptor", "resources", "shot_switches.json")
FIRST_BOARD = 8


def read(path):
    out = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            bits = line.split(None, 4)
            if line.startswith("#") or len(bits) < 5 or not bits[2].isdigit() or int(bits[2]) < FIRST_BOARD:
                continue
            if "virtual" not in bits[4].lower():
                out["%s/%s" % (bits[2], bits[3])] = bits[4].strip()
    return out


def lists(folder):
    """``{title: its switch list's path}`` of *folder*."""
    out = {}
    for n in sorted(os.listdir(folder)):
        nested = os.path.join(folder, n, "tables", "game", "switch_list.txt")
        if n.endswith(".txt"):
            out[n[:-4]] = os.path.join(folder, n)
        elif os.path.isfile(nested):
            out[n] = nested
    return out


def main(folder, out=OUT):
    titles = {}
    if os.path.isfile(out):
        with open(out, encoding="utf-8") as f:
            titles = json.load(f)["titles"]
    new = {t: read(p) for t, p in lists(folder).items()}
    titles.update((t, v) for t, v in new.items() if v)
    titles = dict(sorted(titles.items()))
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write('{"titles": {\n')
        f.write(",\n".join("%s: %s" % (json.dumps(t), json.dumps(v, ensure_ascii=False)) for t, v in titles.items() if v))
        f.write("\n}}\n")
    print("%d titles, %d switches (%d read now)" % (len(titles), sum(map(len, titles.values())), len(new)))


if __name__ == "__main__":
    main(sys.argv[1])
