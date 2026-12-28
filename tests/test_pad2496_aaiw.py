"""PAD-2496: co-op's awards and the handicap's own ball save on Alice's Adventures in Wonderland (padrules_aaiw.c)."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in ("tools/dp_emu/modes", "tools/spooky_emu/modes"):
    sys.path.insert(0, os.path.join(ROOT, *p.split("/")))
import mkaaiwmodes as AW  # noqa: E402

TITLE = ("game = Alice's Adventures in Wonderland\ncoop = on\nhandicap = 2 -2\nhandicap_levels = 60 75 90 110 150 175\n"
         "handicap_ball_save = -12 -8 -4 4 10 15\nawards = points, modes_won: TEA CHAMPION\n")


def _folder(tmp_path, title):
    d = tmp_path / "modes"
    d.mkdir(exist_ok=True)
    (d / "tea.mode").write_text("name = Tea Party\nstart = inlane_left_rollover\nstart_count = 1\n"
                                "shots = pop_bumper_top\npoints = 10000\nseconds = 20\n", encoding="utf-8")
    (d / "title.cfg").write_text(title, encoding="utf-8")
    return str(d)


def _data(library):
    stock, lib_at, lib_len, at, size, mark = AW.TAIL.unpack(library[-AW.TAIL.size:])
    assert mark == AW.MARK
    return library[at:at + size]


def test_the_awards_and_the_changes_follow_the_modes_data(tmp_path):
    lib = AW.library(_folder(tmp_path, TITLE), AW.load_port())
    data = _data(lib)
    head = data.index(b"PRC1")
    assert data[head + 4:].rstrip(b"\0").decode() == (
        "awards points: MOST POINTS, modes_won: TEA CHAMPION\nsaves 10 -8 0 0")
    # a library from before them reads (at, len) of the data's own header and stops there: nothing of it moved
    assert int.from_bytes(data[24:28], "little") + int.from_bytes(data[28:32], "little") == head


def test_nothing_is_added_when_nothing_is_asked_for(tmp_path):
    for title in ("game = x\n", "game = x\ncoop = on\n", "game = x\nawards = on\n",            # awards need co-op
                  "game = x\nhandicap = 2\nhandicap_ball_save = 0 0 0 0 0 0\n",
                  "game = x\nhandicap = 0\nhandicap_ball_save = -12 -8 -4 4 10 15\n"):
        assert AW.card_lines(dict(ln.split(" = ", 1) for ln in title.splitlines())) == b""


def test_a_character_is_refused_with_the_reason(tmp_path):
    modes, problems = AW.check_modes(_folder(tmp_path, TITLE + "characters = on\n"), AW.load_port())
    assert any("no list on the screen" in p for p in problems), problems
    assert not AW.check_modes(_folder(tmp_path, TITLE), AW.load_port())[1]


def test_the_shared_cards_are_one_of_the_prebuilt_librarys_sources():
    with open(os.path.join(AW.PREBUILT, "aaiw_sources.json"), encoding="utf-8") as f:
        assert json.load(f) == AW.source_sums()
    assert "padcards.h" in AW.source_sums()
    with open(os.path.join(AW.PREBUILT, AW.LIB), "rb") as f:
        lib = f.read()
    for words in (b"co-op: award card %d of %d on the screen", b"ball save: player %d's is %d s"):
        assert words in lib
