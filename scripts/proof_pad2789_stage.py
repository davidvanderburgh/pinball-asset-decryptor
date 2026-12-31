"""PAD-2789 rig proof, the Windows half: one mode of When a drop target is hit blocks, compiled for each Spike 2 build.

    python scripts/proof_pad2789_stage.py <out dir> <card folder> [--only regex] [--spike3]

A target hit while it does not run starts it ("DH idle", "DH runs"); while it runs each bank's hat logs "DH <bank>", and
the any-target hat logs "DH any" at any time. A game with a knock-down coil gets a second folder, <build>-knock: another mode
there knocks the bank down and stands it up, and no hit may be logged. scripts/proof_pad2789_job.sh plays them."""
import argparse
import os
import re
import shutil
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from pinball_decryptor.plugins.stern import block_modes as BM, dropbanks as DB, mode_project as MP   # noqa: E402

PORTS = os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk", "ports")


def program(banks):
    def hit(what, when, *do):
        return {"hat": {"kind": "drop_hit", "what": what, "when": when}, "do": list(do)}

    def log(t):
        return {"op": "log", "text": "DH " + t}
    return BM.normalize({"name": "DROPHT", "seconds": 900, "game_modes": "stack", "scripts": [
        {"hat": {"kind": "mode_start"}, "do": [log("runs")]}, hit("*", "idle", log("idle"), {"op": "start_mode"}), hit("*", "any", log("any"))]
        + [hit(b, "running", log(b)) for b, _names in banks]})


def knocker(bank):
    """Knocks the bank down as it starts, says so when it is down, and stands it up as it ends."""
    def drop(to):
        return {"op": "drop", "what": bank, "to": to}
    return BM.normalize({"name": "DROPKN", "seconds": 4, "scripts": [
        {"hat": {"kind": "mode_start"}, "do": [drop("down")]},
        {"hat": {"kind": "every", "seconds": 2}, "do": [{"op": "if", "cond": {"k": "drops", "what": bank, "target": 0, "state": "down"},
                                                        "then": [{"op": "log", "text": "DK down"}]}]},
        {"hat": {"kind": "mode_end"}, "do": [drop("up")]}]})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out"), ap.add_argument("cards")
    ap.add_argument("--only", default=""), ap.add_argument("--spike3", action="store_true")
    a = ap.parse_args()
    ports = os.path.join(PORTS, "spike3") if a.spike3 else PORTS
    rows, os_done = [], set()
    os.makedirs(a.out, exist_ok=True)
    for name in sorted(os.listdir(a.cards)):
        m = re.match(r"([a-z0-9_]+?)-(\d+(?:_\d+)+?)(?:_0)?(?:_spike[23])?\.Release\..*\.raw$", name)
        if not m or m[1] not in DB.BANKS or not re.search(a.only, name):
            continue
        ver = m[2].replace("_", ".")
        key = "%s-%s" % (m[1], ver)
        p = MP.profiles().get("%s_%s%s" % (m[1], ver.replace(".", "_"), "_spike3" if a.spike3 else ""))
        if key in os_done or not p or not p.drop_names or not os.path.exists(os.path.join(ports, key + ".port")):
            continue
        os_done.add(key)
        c = os.path.abspath(os.path.join(a.cards, name)).replace("\\", "/")
        knocks = [t[0] for t in p.drop_targets if t[3]]
        for tag in ("", "-knock") if knocks else ("",):
            d = os.path.join(a.out, key + tag)
            shutil.rmtree(d, ignore_errors=True)
            os.makedirs(d)
            for i, (slug, prog) in enumerate([("dropht", program(p.drop_names))] + ([("dropkn", knocker(knocks[0]))] if tag else [])):
                bad = [x for x in BM.problems(prog, **BM.card_checks(p)) if "drop target" in x]
                assert not bad, bad
                with open(os.path.join(d, "mode%d.c" % i), "w", encoding="utf-8", newline="\n") as f:
                    f.write(BM.to_c(prog, slug))
            shutil.copy(os.path.join(ports, key + ".port"), os.path.join(d, "game.port"))
            with open(os.path.join(d, "banks.txt"), "w", newline="\n") as f:
                f.writelines("%s %s\n" % (n, ",".join(names)) for n, names in p.drop_names)
            rows.append("%s|/mnt/%s%s|%s" % (key + tag, c[0].lower(), c[2:], "PAD_DROP_TARGET=1" if tag else ""))
        print(key, p.drop_names)
    with open(os.path.join(a.out, "list.txt"), "w", newline="\n") as f:
        f.write("\n".join(rows) + "\n")


if __name__ == "__main__":
    main()
