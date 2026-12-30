"""PAD-2739 rig proof, the Windows half: one mode made of blocks, compiled for each build, that logs every drop target
condition that is true as it starts ("DS left:0 some", "DS left:2 down").

    python scripts/proof_pad2739_stage.py <out dir> <card folder> [--only regex] [--spike3]

One folder a build: mode0.c, game.port, banks.txt (`<bank> <target names>`) and a line in list.txt for rigbatch.
proof_pad2739_job.sh (Spike 2) and proof_pad2739_s3.py (Spike 3) play them; proof_pad2739_check.py says if it is right."""
import argparse
import os
import re
import shutil
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from pinball_decryptor.plugins.stern import block_modes as BM, dropbanks as DB, mode_project as MP   # noqa: E402

PORTS = os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk", "ports")


def conditions(banks):
    out = [("*", 0, s) for s in ("down", "some", "up")] if len(banks) > 1 else []
    for bank, names in banks:
        if len(names) > 1:
            out += [(bank, 0, s) for s in ("down", "some", "up")]
        out += [(bank, i + 1, s) for i in range(len(names)) for s in ("down", "up")]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out"), ap.add_argument("cards")
    ap.add_argument("--only", default=""), ap.add_argument("--spike3", action="store_true")
    a = ap.parse_args()
    ports = os.path.join(PORTS, "spike3") if a.spike3 else PORTS
    best = {}
    for name in sorted(os.listdir(a.cards)):
        m = re.match(r"([a-z0-9_]+?)-(\d+(?:_\d+)+?)(?:_0)?(?:_spike[23])?\.Release\..*\.raw$", name)
        if not m or m[1] not in DB.BANKS or not re.search(a.only, name):
            continue
        ver = m[2].replace("_", ".")
        if os.path.exists(os.path.join(ports, "%s-%s.port" % (m[1], ver))):
            best[m[1]] = (m[1], ver, os.path.join(a.cards, name))
        else:
            print("no port:", name)
    os.makedirs(a.out, exist_ok=True)
    rows = []
    for game, ver, card in best.values():
        key = "%s-%s" % (game, ver)
        p = MP.profiles()["%s_%s%s" % (game, ver.replace(".", "_"), "_spike3" if a.spike3 else "")]
        if not p.drop_names:
            print("no target names:", key)
            continue
        d = os.path.join(a.out, key)
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        prog = BM.normalize({"name": "DROPST", "seconds": 1, "scripts": [{"hat": {"kind": "mode_start"}, "do": [
            {"op": "if", "cond": {"k": "drops", "what": w, "target": n, "state": s},
             "then": [{"op": "log", "text": "DS %s:%d %s" % (w, n, s)}]} for w, n, s in conditions(p.drop_names)]
            + [{"op": "log", "text": "DS end"}]}]})
        bad = [x for x in BM.problems(prog, **BM.card_checks(p)) if "drop target" in x]
        assert not bad, bad
        with open(os.path.join(d, "mode0.c"), "w", encoding="utf-8", newline="\n") as f:
            f.write(BM.to_c(prog, "dropst"))
        shutil.copy(os.path.join(ports, key + ".port"), os.path.join(d, "game.port"))
        with open(os.path.join(d, "banks.txt"), "w", newline="\n") as f:
            f.writelines("%s %s\n" % (n, ",".join(names)) for n, names in p.drop_names)
        c = os.path.abspath(card).replace("\\", "/")
        rows.append("%s|/mnt/%s%s|" % (key, c[0].lower(), c[2:]))
        print(key, p.drop_names)
    with open(os.path.join(a.out, "list.txt"), "w", newline="\n") as f:
        f.write("\n".join(rows) + "\n")


if __name__ == "__main__":
    main()
