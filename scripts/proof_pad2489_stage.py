"""PAD-2489 rig proof, the Windows half: a title folder with captions on and no custom mode, and the overlay the app's own
stage makes of it.

    python scripts/proof_pad2489_stage.py <out dir> [<name>[:<captions value>] ...]

The names are proof_pad2488_stage.py's, and Alice Cooper. proof_pad2489.sh writes the words (captions.cfg) from the
game's own files and boots the overlay."""
import json
import os
import re
import shutil
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [REPO, os.path.join(REPO, "scripts")]
from proof_pad2488_stage import GAMES  # noqa: E402

GAMES = dict(GAMES, spooky_ac=("spooky", "alice_cooper", "", "", "", ""))
#: switches that are not a shot: buttons, the coin door, the trough and what ends a ball
NOT_PLAY = re.compile(r"flip|button|coin|^enter$|^exit$|^up$|^down$|tilt|door|trough|shooter|plunge|launch|start|^sd\d|eos|jam|"
                      r"drain|outlane|outhole|service|slam|credit|menu|volume|interlock|bill|memory|power|topper|mpfexit", re.I)


def one(out, name, value):
    from pinball_decryptor.plugins import title_store as TS
    key, start = GAMES[name][:2]
    d = os.path.join(out, name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    os.environ["PAD_%s_MODES_DIR" % key.upper()] = os.path.join(d, "titles")
    SM = TS.store(key)
    label = max(fn[:-5] for fn in os.listdir(SM.ports_dir()) if fn.startswith(start))
    os.makedirs(SM.title_dir(label), exist_ok=True)
    for fn in os.listdir(SM.title_dir(label)):          # a new folder starts with the maker's example modes
        if fn.endswith((".mode", ".rule", ".blocks")):
            os.remove(os.path.join(SM.title_dir(label), fn))
    SM.write_title(label, dict(SM.read_title(label), captions=value))
    got = SM.stage_try(label, os.path.join(d, "try"))
    got = got if os.path.isdir(got) else os.path.dirname(got)
    want = "padmodes.cfg" if key == "pb" else "title.cfg"
    cfg = [os.path.join(r, want) for r, _d, fs in os.walk(got) if want in fs]
    port = json.load(open(os.path.join(SM.ports_dir(), label + ".json"), encoding="utf-8"))
    ids = port.get("switch_ids") or {}
    by_id = key in ("bof", "pb") or start == "legends_of_tera"
    play = [s for s in port.get("switches") or ids if not NOT_PLAY.search(s)]
    more = 'SWS="%s"\n' % " ".join(str(ids[s]) if by_id else s for s in play if not by_id or s in ids)
    if by_id:      # the Godot games' rigs press a switch by its number
        more += "FLIP_L=%s\nFLIP_R=%s\n" % ((ids["left_button"], ids["right_button"]) if key == "pb"
                                          else (ids["flipper_button_ll"], ids["flipper_button_lr"]))
        if key == "pb":
            more += "COIN=%s\nSTART=%s\n" % (ids["coin_2"], ids["start_button"])
        if key == "bof":
            more += "COIN=%s\nSTART=%s\nLAUNCH=%s\n" % (ids["coin_1"], ids["start"], ids.get("launch", ids["start"]))
    with open(os.path.join(d, "env.sh"), "w", encoding="utf-8", newline="\n") as f:
        f.write("LABEL=%s\nPAD_REL=%s\nCFG_REL=%s\n%s" % (
            label, os.path.relpath(got, d).replace("\\", "/"), os.path.relpath(cfg[0], d).replace("\\", "/"), more))
    print(name, label, [x for x in open(cfg[0]).read().split("\n") if "caption" in x], sorted(os.listdir(got))[:14])


if __name__ == "__main__":
    for n in sys.argv[2:] or GAMES:
        n, _c, v = n.partition(":")
        one(os.path.abspath(sys.argv[1]), n, v or "on")
