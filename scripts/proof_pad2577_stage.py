"""PAD-2577 rig proof, the Windows half: proof_pad2497_stage.py's project with dates on theme 2, yesterday to tomorrow.

    python scripts/proof_pad2577_stage.py <projects dir> <out dir> <name> [...]

proof_pad2577.sh then starts the game inside those dates, after them, and with another theme picked."""
import datetime
import json
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import proof_pad2497_stage as S  # noqa: E402

os.environ["NOLOOK"] = "1"      # theme 3's color look copies every video, and the dates don't need it


def dump(what, f, **kw):
    if "scene_variants" in what:
        a, b = (datetime.date.today() + datetime.timedelta(days=n) for n in (-1, 1))
        what["scene_variants"]["dates"] = {"2": {"from": a.strftime("%m-%d"), "to": b.strftime("%m-%d")}}
    json.dump(what, f, **kw)


S.json = types.SimpleNamespace(dump=dump, load=json.load, loads=json.loads, dumps=json.dumps)
if __name__ == "__main__":
    for n in sys.argv[3:]:
        S.one(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), n)
