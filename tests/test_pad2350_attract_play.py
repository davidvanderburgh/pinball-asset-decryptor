"""PAD-2350: the Attract tab and the Start menu preview play through, in the game's own order and times.

The timeline (core/attract_play), what was measured per build (data/attract_times.json), a project's round (its
screens left on, the owner's items, the films and backgrounds that change from round to round), the page's calls and
the page's clock."""
import json
import os
import re
import shutil
import struct
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import attract_play as AP
from pinball_decryptor.plugins.stern import attract_items as AI
from pinball_decryptor.plugins.stern import attract_preview as PV
from pinball_decryptor.plugins.stern import clip_variants as CV
from tests.webui_harness import web_app

STATIC = Path(__file__).resolve().parents[1] / "pinball_decryptor" / "webui" / "static"
PAGES = [AI.Page(0, 0x100, 0x200, 3.0, "Player Id"),
         AI.Page(1, 0x110, 0, 5.0, "Credits Press Start"),
         AI.Page(2, 0x120, 0, 0.0, "Film"),
         AI.Page(3, 0x130, 0x210, 3.0, "Champion"),
         AI.Page(4, 0x140, 0, 5.0, "Game Title")]
FACTS = {"order": [1, 2, 3, 4], "seconds": {"3": 4.5}, "words": {}, "back_turns": 3, "backs": ["A", "B", "C"],
         "films": {"2": [["l1", "l2"], ["t1"]]}}


def _preview(tmp_path, facts=FACTS):
    pv = PV.Preview(str(tmp_path), SimpleNamespace(game_dir="nogame"), PAGES, str(tmp_path / "out"))
    pv.facts, pv.guess = facts, facts is None
    return pv


# ---- the timeline ---------------------------------------------------------------------------------------------------
def test_film_lists_take_turns_and_go_on_where_they_were():
    lists = [["l1", "l2", "l3"], ["t1", "t2"]]
    assert [AP.film_of(lists, r) for r in range(8)] == ["l1", "t1", "l2", "t2", "l3", "t1", "l1", "t2"]
    assert AP.film_of([], 3) == "" and AP.film_of(None, 0) == ""


def test_a_round_starts_each_screen_when_the_one_before_ends():
    steps = [{"key": "g1", "kind": "slide", "seconds": 5.0},
             {"key": "g2", "kind": "film", "seconds": 1, "films": [["a", "b"]]},
             {"key": "g3", "kind": "slide", "seconds": 0, "turns": True}]
    got = AP.rounds(steps, ["A", "B", "C"], {"a": 25.47})
    assert len(got) == AP.period(steps, "ABC") == 6
    assert [(s["at"], s["seconds"]) for s in got[0]] == [(0, 5.0), (5.0, 25.67), (30.67, AP.SLIDE_SECONDS)]
    assert got[1][1]["film"] == "b" and got[1][1]["seconds"] == 1       # a length nobody could read: the table's time
    assert AP.length(got[0]) == 33.67
    # the background changes at the marked screen, and the next round goes on with it; a film has none
    assert [[s["back"] for s in r] for r in got[:3]] == [["A", "", "B"], ["B", "", "C"], ["C", "", "A"]]


def test_no_more_rounds_than_the_most():
    steps = [{"key": "g", "kind": "film", "seconds": 1, "films": [list("abcde"), list("fgh")]}]
    assert AP.period(steps) == 30 and len(AP.rounds(steps)) == AP.MAX_ROUNDS
    assert AP.rounds([]) == []


# ---- what was measured ----------------------------------------------------------------------------------------------
def test_every_measured_build_is_whole():
    games = json.loads(Path(PV.TIMES).read_text(encoding="utf-8"))["games"]
    assert len({g["sig"] for g in games}) == len(games) >= 3
    for g in games:
        assert g["order"] and len(set(g["order"])) == len(g["order"])
        assert g["back_turns"] in g["order"] and g["backs"]
        for part in ("seconds", "films", "words"):
            assert {int(k) for k in g[part]} <= set(g["order"]), (g["game"], part)
        assert all(0 < s < 60 for s in g["seconds"].values())


def test_a_build_is_found_by_its_table_and_a_newer_one_by_its_shape(monkeypatch):
    row = {"game": "g", "sig": PV.signature(PAGES), "shape": PV.shape(PAGES)}
    monkeypatch.setattr(PV, "_times", [row])
    moved = [p._replace(page=p.page + 0x40) if hasattr(p, "_replace")
             else AI.Page(p.entry, p.page + 0x40, p.test, p.seconds, p.name) for p in PAGES]
    assert PV.measured("other", PAGES) is row
    assert PV.measured("g", moved) is row
    assert PV.measured("other", moved) is None
    assert PV.measured("g", moved[:-1]) is None


def test_a_clips_length():
    v0 = b"\0\0\0\x6cmvhd" + struct.pack(">IIIII", 0, 0, 0, 600, 15282)
    v1 = b"\0\0\0\x78mvhd" + b"\1\0\0\0" + struct.pack(">QQIQ", 0, 0, 1000, 2500)
    assert PV.clip_length(b"xx" + v0) == pytest.approx(25.47)
    assert PV.clip_length(v1) == 2.5
    assert PV.clip_length(b"no film") == PV.clip_length(b"mvhd\0\0") == 0


# ---- a project's round ----------------------------------------------------------------------------------------------
def test_a_round_of_a_measured_build(tmp_path):
    pv = _preview(tmp_path)
    steps = pv.steps(AI.Record())
    assert [(s["key"], s["kind"]) for s in steps] == [("g1", "slide"), ("g2", "film"), ("g3", "slide"),
                                                      ("g4", "slide")]
    assert [s["seconds"] for s in steps] == [5.067, 0, 4.5, 5.067]
    assert [s["turns"] for s in steps] == [False, False, True, False]


def test_screens_taken_off_and_the_owners_items(tmp_path):
    pv = _preview(tmp_path)
    rec = AI.Record(items=[AI.Item("text", 3, "after", text="Hi", seconds=7),
                           AI.Item("photo", 1, "before", file="p.jpg", seconds=4)], hidden=[3])
    steps = pv.steps(rec)
    assert [s["key"] for s in steps] == ["i1", "g1", "g2", "i0", "g4"]
    assert [s["seconds"] for s in steps if s["kind"] == "own"] == [4, 7]
    # the background still changes, with the next of the game's screens
    assert [s["key"] for s in steps if s.get("turns")] == ["g4"]
    # everything off and nothing added: the game shows its own again
    assert len(pv.steps(AI.Record(hidden=[1, 2, 3, 4]))) == 4


def test_a_build_nobody_measured_shows_what_the_game_shows_unasked(tmp_path):
    pv = _preview(tmp_path, None)
    assert pv.guess
    assert [(s["key"], s["seconds"]) for s in pv.steps(AI.Record())] == [("g1", 5.067), ("g2", 0), ("g4", 5.067)]


def test_the_owners_card_is_drawn_and_redrawn_when_its_words_change(tmp_path):
    pv = _preview(tmp_path)
    os.makedirs(pv.folder)
    one, two = (pv.card(AI.Item("text", 1, "after", text=t, seconds=5)) for t in ("Hello", "Goodbye"))
    assert one != two and os.path.getsize(one) and os.path.getsize(two)
    from PIL import Image
    with Image.open(one) as im:
        assert im.size == PV.SHOWN


# ---- the page's calls -----------------------------------------------------------------------------------------------
def test_the_page_asks_for_the_plan_and_the_pictures(tmp_path, monkeypatch):
    monkeypatch.setattr(CV, "project_title", lambda project, probe=False: SimpleNamespace(game_dir="nogame"))
    monkeypatch.setattr(AI, "title_refusal", lambda prof: "")
    monkeypatch.setattr(AI, "project_pages", lambda project, prof=None: list(PAGES))
    monkeypatch.setattr(PV.Preview, "prepare", lambda self: None)
    monkeypatch.setattr(PV.Preview, "slide", lambda self, key: "pic-" + key)
    monkeypatch.setattr(PV.Preview, "clip", lambda self, name: "clip-" + name)
    proj = str(tmp_path / "proj")
    os.makedirs(proj)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        assert w.call("attract.play_plan") is None          # no project: nothing to play
        w.run(lambda: w.window.write_assets_var.set(proj))
        w.call("ui.select_tab", "attract")
        for _ in range(200):
            w.drain(0.05)
            if w.state("attract")["project"] == proj and not w.state("attract")["reading"]:
                break
        plan = w.call("attract.play_plan")
        assert plan["guess"] is True
        assert [s["key"] for s in plan["rounds"][0]] == ["g1", "g2", "g4"]
        assert w.call("attract.play_picture", "g1") == "pic-g1"
        assert w.call("attract.play_clip", "x") == "clip-x"
        for bad in ("", "i9", "g", "../x", "gx"):
            assert w.call("attract.play_picture", bad) == ""


# ---- the page's clock -----------------------------------------------------------------------------------------------
def _js(script):
    src = (STATIC / "js" / "core" / "playline.js").read_text(encoding="utf-8")
    src = re.sub(r"^import .*$", "", src, flags=re.M)
    r = subprocess.run(["node", "--input-type=module"], input=src + "\n" + script, capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_clock_never_drifts_and_wraps_round():
    got = _js("""
const rounds = [[{seconds: 3.067}, {seconds: 5.067}], [{seconds: 1}]];
let at = {r: 0, n: 0}, due = 3067, seen = [], last = "0,0";
for (let now = 0; now <= 20000; now += 17) {              // every frame a little late
  ({at, due} = advance(rounds, at, due, now));
  const k = at.r + "," + at.n;
  if (k !== last) { seen.push([k, now]); last = k; }
}
console.log(JSON.stringify({seen, back: beside(rounds, {r: 0, n: 0}, -1), on: beside(rounds, {r: 1, n: 0}, 1),
  slept: advance(rounds, {r: 0, n: 0}, 1000, 900000)}));""")
    want = [("0,1", 3067), ("1,0", 8134), ("0,0", 9134), ("0,1", 12201), ("1,0", 17268), ("0,0", 18268)]
    assert [k for k, _t in got["seen"]] == [k for k, _t in want]
    assert all(0 <= t - w[1] <= 17 for (_k, t), w in zip(got["seen"], want))
    assert got["back"] == {"r": 1, "n": 0} and got["on"] == {"r": 0, "n": 0}
    assert got["slept"] == {"at": {"r": 0, "n": 0}, "due": 903067}      # a sleep: goes on where it was


def test_both_previews_stop_with_reduced_motion():
    for name in ("attract.js", "practice_map.js"):
        src = (STATIC / "js" / "tabs" / name).read_text(encoding="utf-8")
        assert "useStill()" in src and "STILL_WORDS" in src, name
