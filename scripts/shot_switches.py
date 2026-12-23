"""Make resources/shot_switches.json: each Spike title's playfield switch names, for Play statistics (PAD-2341).

    python scripts/shot_switches.py <folder of <title>.txt switch lists>

A switch list is what the emulator reads from a title's own table (/dump/tables/<title>/switch_list.txt): id, number,
node, bit and name a line.  Only the playfield's switches are kept.  Run it again when a title is added.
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


def main(folder):
    titles = {n[:-4]: read(os.path.join(folder, n)) for n in sorted(os.listdir(folder)) if n.endswith(".txt")}
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write('{"titles": {\n')
        f.write(",\n".join("%s: %s" % (json.dumps(t), json.dumps(v, ensure_ascii=False)) for t, v in titles.items() if v))
        f.write("\n}}\n")
    print("%d titles, %d switches" % (len(titles), sum(map(len, titles.values()))))


if __name__ == "__main__":
    main(sys.argv[1])
