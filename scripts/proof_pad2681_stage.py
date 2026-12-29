"""PAD-2681 rig proof, the Windows half: modes made of the Reset / Knock down blocks, compiled for each build.

    python scripts/proof_pad2681_stage.py <out dir> <card folder> [--only regex] [--old]

One folder a build: mode0.c .. (each one block, run as its mode starts), port, moves.txt (`<mode number> <bank> up|down`
in the order they are compiled) and a line in list.txt for rigbatch. proof_pad2681_job.sh plays them."""
import argparse
import os
import re
import shutil
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from pinball_decryptor.plugins.stern import block_modes as BM, dropbanks as DB, mode_project as MP   # noqa: E402

PORTS = os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk", "ports")


def moves(profile):
    out = [("*", "up")] + [(n, "up") for n, _l, _t, _k in profile.drop_targets]
    out += [(n, "down") for n, _l, _t, k in profile.drop_targets if k]
    return out + [(profile.drop_targets[-1][0], "twice"), ("*", "tilt")]     # two resets at once; one as a tilt ends it


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out"), ap.add_argument("cards")
    ap.add_argument("--only", default=""), ap.add_argument("--old", action="store_true", help="every build, not the newest")
    ap.add_argument("--spike3", action="store_true", help="the Spike 3 cards: proof_pad2681_s3.py plays them")
    a = ap.parse_args()
    ports = os.path.join(PORTS, "spike3") if a.spike3 else PORTS
    best = {}
    for name in sorted(os.listdir(a.cards)):
        m = re.match(r"([a-z0-9_]+?)-(\d+(?:_\d+)+?)(?:_0)?(?:_spike[23])?\.Release\..*\.raw$", name)
        if not m or m[1] not in DB.BANKS or not re.search(a.only, name):
            continue
        ver = m[2].replace("_", ".")
        if os.path.exists(os.path.join(ports, "%s-%s.port" % (m[1], ver))):
            best[(m[1], ver) if a.old else m[1]] = (m[1], ver, os.path.join(a.cards, name))
        else:
            print("no port:", name)
    os.makedirs(a.out, exist_ok=True)
    rows = []
    for game, ver, card in best.values():
        key = "%s-%s" % (game, ver)
        p = MP.profiles()["%s_%s%s" % (game, ver.replace(".", "_"), "_spike3" if a.spike3 else "")]
        d = os.path.join(a.out, key)
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        lines = []
        for i, (what, to) in enumerate(moves(p)):
            prog = BM.normalize({"name": "DROP%d" % i, "seconds": 40 if to == "tilt" else 2, "scripts": [
                {"hat": {"kind": "mode_end" if to == "tilt" else "mode_start"},
                 "do": [{"op": "drop", "what": what, "to": "down" if to == "down" else "up"}] * (1 + (to == "twice"))}]})
            bad = [x for x in BM.problems(prog, **BM.card_checks(p)) if "drop target" in x or "knock" in x]
            assert not bad, bad
            with open(os.path.join(d, "mode%d.c" % i), "w", encoding="utf-8", newline="\n") as f:
                f.write(BM.to_c(prog, "drop%d" % i))
            lines.append("%d %s %s" % (i, what, to))
        shutil.copy(os.path.join(ports, key + ".port"), os.path.join(d, "game.port"))
        with open(os.path.join(d, "moves.txt"), "w", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
        c = os.path.abspath(card).replace("\\", "/")
        rows.append("%s|/mnt/%s%s|PAD_COIL_PROBE=1" % (key, c[0].lower(), c[2:]))
        print(key, len(lines), "moves")
    with open(os.path.join(a.out, "list.txt"), "w", newline="\n") as f:
        f.write("\n".join(rows) + "\n")


if __name__ == "__main__":
    main()
