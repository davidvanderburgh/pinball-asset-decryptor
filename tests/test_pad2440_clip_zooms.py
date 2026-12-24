"""PAD-2440 (DoomWalrus666: which clips are zoomed, how much in each instance, in what part of the game): the list
that ships with the app (stern/clip_zoom_list.py, made by scripts/make_clip_zooms.py)."""
from pinball_decryptor.plugins.stern import clip_zoom_list as ZL
from tests.test_pad2440_best_size import project  # noqa: F401 - the fixture

BUILDS = ("godzilla_le 1.16.0", "godzilla_le 1.17.0", "godzilla_pro 1.16.0", "godzilla_pro 1.17.0")
CROPS = {"Normal", "ScoreFrame", "SquareCrop", "LetterboxCrop", None}


def test_the_list_that_ships():
    have = ZL.builds()
    assert sorted(have) == sorted(BUILDS)
    for key, clips in have.items():
        sure = [c for c, moments in clips.items() if all(m[1] for m in moments)]
        assert len(clips) > 400 and len(sure) / len(clips) >= 0.95, key
        for moments in clips.values():
            assert moments
            for part, crop, loops in moments:
                assert part and crop in CROPS and loops in (0, 1, None)


def test_what_a_crop_cuts():
    zoom, shown, *sides = ZL.cut([2, 0, 0, 2, -680, 0], [1, 0, 0, 1, 0, 0])
    assert (zoom, shown, sides) == (2, 0.25, [0.25, 0.25, 0.0, 0.5])
    assert ZL.cut([1, 0, 0, 1, 0, 0], [1, 0, 0, 1, 0, 0]) == (1, 1, 0, 0, 0, 0)


def test_the_nearest_version_of_the_same_game(tmp_path):
    path = str(tmp_path / "z.xz")
    ZL.save({"g 1.16.0": {"a": [["P", "Normal", 0]]}, "g 1.17.0": {"b": [["P", "Normal", 0]]}, "h 2.0.0": {}}, path)
    assert ZL.for_card("g", "1.17.0", path)[0] == "1.17.0"
    assert ZL.for_card("g", "1.18.2", path)[0] == "1.17.0"
    assert ZL.for_card("g", "0.9.0", path)[0] == "1.16.0"
    assert ZL.for_card("g", "", path)[0] == "1.17.0"
    assert ZL.for_card("x", "1.0.0", path) == ("", {})
    assert ZL.builds(str(tmp_path / "missing")) == {}


def test_the_rows(tmp_path, project):  # noqa: F811
    path = str(tmp_path / "z.xz")
    ZL.save({"g 1.0.0": {"battle_intro": [["Battles", "SquareCrop", 1], ["Main play", "Normal", 0]]}}, path)
    clips = [("battle_intro", "/c/a", "mine.mp4"), ("battle_loop", "/c/b", ""), ("tv_in_the_corner", "/c/t", ""),
             ("battle_intro_m1", "/c/m", "", "battle_intro", "Mode one")]
    got = ZL.rows(project, "g", "1.1.0", clips, ticked=["battle_loop"], path=path)
    assert got[0] == ZL.HEADER and all(len(r) == len(ZL.HEADER) for r in got)
    rows = [dict(zip(ZL.HEADER, r)) for r in got[1:]]
    a, b = [r for r in rows if r["Clip"] == "battle_intro"]
    assert (a["Part of the game"], a["Loops"], a["Your replacement"]) == ("Battles", "Yes", "mine.mp4")
    assert float(a["Zoom"]) > 1 and a["Zoom with your settings"] == a["Zoom"]
    assert b["Zoom"] == "1.00" and b["Picture shown %"] == "100.0" and "1.0.0" in b["Note"]
    (loop,) = [r for r in rows if r["Clip"] == "battle_loop"]
    assert loop["Zoom"] == ZL.UNKNOWN and loop["Note"] == ZL.NO_USE           # never guessed
    assert loop["Full frame"] == "Yes" and loop["Zoom with your settings"] == "1.00"
    (corner,) = [r for r in rows if r["Clip"] == "tv_in_the_corner"]
    assert corner["Zoom"] == "1.60" and corner["Note"] == ZL.OWN_PLAYER
    (copy,) = [r for r in rows if r["Clip"] == "battle_intro_m1"]
    assert copy["Part of the game"] == "Mode one" and copy["Zoom"] == ZL.UNKNOWN and "battle_intro" in copy["Note"]
    assert {r["Zoom with your settings"] for r in
            (dict(zip(ZL.HEADER, r)) for r in ZL.rows(project, "g", "1.0.0", clips[:2], whole=True, path=path)[1:])
            } == {"1.00"}
