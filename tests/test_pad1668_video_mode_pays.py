"""PAD-1668: what a video mode pays into the pinball game - one calculator (engine/vm_pays.h) for the machine and the
app, fed by the engine's own events, its table compiled from the document's ``pays`` (core/video_mode/pays.py)."""
import copy
import json
import os
import struct

import pytest

from pinball_decryptor.core.video_mode import compiler, harness, pays

HERE = os.path.dirname(os.path.abspath(__file__))
EXAMPLE = os.path.join(HERE, "..", "pinball_decryptor", "core", "video_mode", "examples", "night_harbour.json")


def _doc():
    with open(EXAMPLE, encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def packed(tmp_path_factory):
    d = tmp_path_factory.mktemp("pays")
    c = compiler.compile_file(EXAMPLE)
    assert c.ok, c.problems
    pk = str(d / "nh.pack")
    with open(pk, "wb") as f:
        f.write(c.pack)
    return d, pk


def _pays_file(d, doc, name="p.pays"):
    p = pays.compile_pays(doc)
    assert not p.problems, p.problems
    path = str(d / name)
    with open(path, "wb") as f:
        f.write(p.blob())
    return path


def _run(runner, pk, args):
    if runner is None:
        pytest.skip("no engine runner here")
    _, _, _, end = harness.parse(harness.run_engine(runner, pk, list(args) + ["--quiet"]))
    return end


def test_table_shape():
    p = pays.compile_pays(_doc())
    w = p.words
    assert w[0] == pays.MAGIC and w[1] == pays.VERSION and w[2] == 1           # multiplier_in
    assert (w[3], w[4]) == (250000, 0) and (w[5], w[6]) == (500000, 0)          # start_score, floor
    assert w[7] == 1000 and w[8] == 2500                                        # score_scale x1000, pay_step x100
    assert w[9] == 8 and len(w) == pays.HEAD + 8 * pays.AWARD_WORDS
    assert p.names == ["night_harbour_best"]
    assert struct.unpack("<%di" % len(w), p.blob()) == tuple(w)


def test_table_refuses_what_is_not_there():
    doc = _doc()
    doc["pays"]["awards"] = [{"when": "phase_won", "phase": "nope", "award": "score", "amount": 1},
                             {"when": "collected", "of": "nothing", "award": "extra_ball"},
                             {"when": "won", "award": "score", "amount": 1, "per": "no_value"},
                             {"when": "won", "award": "saved_value"}]
    p = pays.compile_pays(doc)
    assert len(p.problems) == 4 and p.words[9] == 0


def test_no_pays_pays_nothing_but_still_reports(packed):
    d, pk = packed
    doc = _doc()
    doc.pop("pays")
    doc.pop("levels")
    end = _run(harness.native_runner(), pk, ["--bot", "--pays", _pays_file(d, doc, "none.pays")])
    assert end["pays"]["points"] == 33000 and end["pays"]["outcome"] == 1    # the video score, one to one
    assert end["pays"]["phases_won"] == 3 and end["pays"]["add_a_balls"] == 0


def test_the_bots_win_pays_every_award(packed):
    d, pk = packed
    end = _run(harness.native_runner(), pk, ["--bot", "--pays", _pays_file(d, _doc())])
    p = end["pays"]
    assert end["outcome"] == "1" and p["outcome"] == 1
    assert p["phases_won"] == 3 and p["won_mask"] == 7 and p["phases_lost"] == 0
    assert p["add_a_balls"] == 1                  # the boss phase
    assert p["jackpots"] == 1                     # the charge phase
    assert p["extra_balls"] == 2                  # the gold crate collected and 4 pickups
    assert p["saved"] == 1                        # night_harbour_best on the win
    assert p["kills"] == 11 and p["pickups"] == 4
    # 250,000 to start + the video score 33,000 + 500 a kill + 100,000 a second left on the boss's clock
    assert p["points"] == 250000 + 33000 + 11 * 500 + 100000 * 34
    # the multiplier passed in multiplies all of it; a level 2 play pays 25 % a level more
    m3 = _run(harness.native_runner(), pk, ["--bot", "--pays", str(d / "p.pays"), "--mult", "3"])["pays"]
    assert m3["points"] == 3 * p["points"]
    l2 = _run(harness.native_runner(), pk, ["--bot", "--pays", str(d / "p.pays"), "--level", "2"])["pays"]
    assert l2["points"] == p["points"] * 150 // 100


def test_a_loss_pays_the_floor_and_no_flawless(packed):
    d, pk = packed
    path = _pays_file(d, _doc())
    p = _run(harness.native_runner(), pk, ["--bot", "--pays", path, "--length", "50"])["pays"]
    assert p["outcome"] == 0 and p["flawless"] == 1      # lost with no hit taken: no flawless bonus on a loss
    assert p["points"] == 500000                         # the floor
    assert p["phases_lost"] == 1 and p["lost_mask"] == 1


def test_operator_length_scales_the_clocks(packed):
    d, pk = packed
    path = _pays_file(d, _doc())
    a = _run(harness.native_runner(), pk, ["--bot", "--pays", path])
    b = _run(harness.native_runner(), pk, ["--bot", "--pays", path, "--length", "150"])
    assert a["hash"] != b["hash"] and b["outcome"] == "1"
    assert b["pays"]["points"] > a["pays"]["points"]     # more seconds left on the boss's clock
    c = _run(harness.native_runner(), pk, ["--bot", "--pays", path, "--length", "100"])
    assert c["hash"] == a["hash"]                         # 100 % is the document as made


@pytest.mark.parametrize("args", [["--bot"], ["--bot", "--mult", "3", "--level", "2"], ["--bot", "--length", "50"],
                                  ["--bot", "--length", "150"], []])
def test_the_apps_webassembly_pays_the_same(packed, args):
    d, pk = packed
    path = _pays_file(d, _doc())
    if harness.wasm_runner() is None:
        pytest.skip("no node here")
    args = args + ["--pays", path, "--max", "6000"]
    assert _run(harness.native_runner(), pk, args) == _run(harness.wasm_runner(), pk, args)


def test_describe_words():
    words = pays.describe(_doc())
    assert words[0] == "250,000 points for starting it"
    assert "1 add-a-ball when the phase Warship is won" in words
    assert "100,000 points a second left when the phase Warship is won" in words
    assert words[-1] == "at least 500,000 points once it is played"
    doc = copy.deepcopy(_doc())
    doc["pays"] = {}
    assert pays.describe(doc) == []
