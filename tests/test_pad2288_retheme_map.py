"""PAD-2288: the Retheme map: how much of a game a project has replaced, what is left, and the marks on its assets.

The promise tested most: a number on the map and the list it opens are the same assets.
"""

import threading
import hashlib
import json
import os
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import asset_marks as AM
from pinball_decryptor.core import checksums, retheme_map as RM, staged_changes, text_manifest
from tests.test_origin_columns import _set_project, _wait, _wav
from tests.webui_harness import web_app

SCENE = "/g/aaaaaaaaaaaaaaaaaaaa/scene.radium"
LIGHTS = "/g/bbbbbbbbbbbbbbbbbbbb/scene.radium"


def _png(path, colour):
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (24, 16), colour).save(path)


def _project(root):
    """Three sounds, two clips, three pictures and three lines of text; one of each kind but clips replaced."""
    for i in range(3):
        _wav(root / "audio" / ("idx000%d - CALLOUT %d.wav" % (i, i)), seconds=0.2 + i / 10)
    for n in "ab":
        (root / "video").mkdir(parents=True, exist_ok=True)
        (root / "video" / (n + ".mp4")).write_bytes(n.encode() * 64)
    for i, c in enumerate(("red", "green", "blue")):
        _png(root / "images" / ("p%d.png" % i), c)
    checksums.generate_checksums(str(root))
    _png(root / "images" / "p1.png", "white")                                   # edited in place
    mine = root.parent / "mine.wav"
    _wav(mine)
    staged_changes.save(str(root), {"audio": {_sound(0): str(mine)}})           # picked
    text_manifest.save(str(root), [
        {"path": SCENE, "original": "GODZILLA", "replacement": "MY MONSTER"},
        {"path": SCENE, "original": "TILT", "replacement": ""},
        {"path": LIGHTS, "original": "TILT", "replacement": ""}])
    return root


def _sound(i):
    return "audio/idx000%d - CALLOUT %d.wav" % (i, i)


@pytest.fixture
def project(tmp_path):
    return _project(tmp_path / "proj")


def _mfr(key="stern"):
    from pinball_decryptor.core import registry
    m = registry.get_manufacturer(key)
    if key == "stern":
        m.set_era("spike2")                             # shared: an earlier test may have left another era
    return m


def _kinds(s):
    return {k["kind"]: (k["replaced"], k["left"], k["total"]) for k in s["kinds"]}


# ---------------------------------------------------------------------------------------------------- the marks
def test_marks_round_trip_and_to_do_is_not_stored(tmp_path):
    p = str(tmp_path)
    assert AM.load(p) == {}
    assert AM.set_marks(p, ["audio/a.wav", "audio/a.wav", "video/b.mp4"], AM.CHECKED) == 2
    assert AM.set_marks(p, ["video/b.mp4"], AM.NEEDS) == 1
    assert AM.set_marks(p, ["video/b.mp4"], AM.NEEDS) == 0
    assert AM.load(p) == {"audio/a.wav": "checked", "video/b.mp4": "needs"}
    AM.set_marks(p, ["audio/a.wav", "video/b.mp4"], AM.TODO)
    assert AM.load(p) == {} and not os.path.exists(AM.path_of(p))
    with pytest.raises(ValueError):
        AM.set_marks(p, ["audio/a.wav"], "done")


@pytest.mark.parametrize("body", ["{not json", "[]", '{"format": 1}', '{"marks": 3}'])
def test_a_damaged_marks_file_reads_as_none_and_is_kept(tmp_path, body):
    p = str(tmp_path)
    (tmp_path / AM.FILE).write_text(body, encoding="utf-8")
    assert AM.load(p) == {}
    AM.set_marks(p, ["audio/a.wav"], AM.CHECKED)
    assert AM.load(p) == {"audio/a.wav": "checked"}
    assert (tmp_path / (AM.FILE + ".bak")).read_text(encoding="utf-8") == body


def test_a_text_line_listed_twice_has_a_key_of_its_own():
    rows = [{"path": SCENE, "original": "TILT"}, {"path": LIGHTS, "original": "TILT"},
            {"path": SCENE, "original": "TILT"}]
    keys = AM.text_keys(rows)
    assert len(set(keys)) == 3 and all(k.startswith(AM.TEXT) for k in keys)


def test_marks_follow_a_rename_and_a_reset(tmp_path):
    p = str(tmp_path)
    AM.set_marks(p, ["audio/old.wav", "images/p.png", AM.TEXT + "x\tTILT"], AM.CHECKED)
    AM.rekey(p, {"audio/old.wav": "audio/new.wav", "audio/other.wav": "audio/more.wav"})
    assert set(AM.load(p)) == {"audio/new.wav", "images/p.png", AM.TEXT + "x\tTILT"}
    from pinball_decryptor.core import project_reset
    project_reset.drop_records(p, {"sounds"})
    assert set(AM.load(p)) == {"images/p.png", AM.TEXT + "x\tTILT"}
    project_reset.drop_records(p, set(project_reset.KEYS))
    assert AM.load(p) == {}


def test_marks_carry_to_a_new_extract_by_the_sound(tmp_path):
    from pinball_decryptor.core import project_carry
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    (new / "images").mkdir(parents=True)
    (new / "images" / "p.png").write_bytes(b"x")
    AM.set_marks(str(old), ["audio/idx0001.wav", "audio/idx0002.wav", "images/p.png", "images/gone.png",
                            AM.TEXT + "x\tTILT"], AM.CHECKED)
    AM.set_marks(str(new), ["images/p.png"], AM.NEEDS)
    n = project_carry.carry_marks(str(old), str(new), {"audio/idx0001.wav": ["audio/idx0007.wav"]})
    assert n == 2
    assert AM.load(str(new)) == {"audio/idx0007.wav": "checked", AM.TEXT + "x\tTILT": "checked",
                                 "images/p.png": "needs"}


def test_a_mark_is_no_change_a_build_would_make(project):
    before = checksums.find_changed_files(str(project)) if hasattr(checksums, "find_changed_files") else None
    AM.set_marks(str(project), ["video/a.mp4"], AM.CHECKED)
    checksums.generate_checksums(str(project))
    assert AM.FILE not in (project / ".checksums.md5").read_text(encoding="utf-8")
    if before is not None:
        assert AM.FILE not in str(checksums.find_changed_files(str(project)))


# ---------------------------------------------------------------------------------------------------- origin
def test_a_sound_named_otherwise_in_the_official_extract_is_still_the_original(tmp_path, monkeypatch):
    from pinball_decryptor.core import asset_origin, lineage
    mine, official = tmp_path / "mine", tmp_path / "official"

    def write(folder, files):
        folder.mkdir()
        (folder / ".checksums.md5").write_text("".join(
            "%s\t%s\n" % (rel, hashlib.md5(body).hexdigest()) for rel, body in files.items()), encoding="utf-8")

    write(mine, {"audio/idx0001 - ROAR.wav": b"1", "audio/idx0002 - HIT.wav": b"mine", "audio/idx0009.wav": b"9"})
    write(official, {"audio/idx0001.wav": b"1", "audio/idx0002.wav": b"2"})
    monkeypatch.setattr(lineage, "_release_of", lambda d: ("godzilla", False))
    monkeypatch.setattr(lineage, "find_official_extract", lambda *a: str(official))
    got = asset_origin.origins(str(mine))
    assert got["custom"] == {"audio/idx0002 - HIT.wav", "audio/idx0009.wav"}


# ---------------------------------------------------------------------------------------------------- the counting
def _asset(key, kind=RM.CLIPS, replaced=False, mark=AM.TODO, modes=(), unused=False):
    return {"key": key, "rel": key, "kind": kind, "replaced": replaced, "mark": mark, "modes": list(modes),
            "unused": unused}


def test_left_is_what_is_neither_replaced_nor_checked_and_all_that_needs_work():
    a = [_asset("new", replaced=True), _asset("old"), _asset("kept", mark=AM.CHECKED),
         _asset("rough", replaced=True, mark=AM.NEEDS), _asset("idle", unused=True, replaced=True)]
    assert RM.pick(a, RM.LEFT) == ["old", "rough"]
    assert RM.pick(a, RM.REPLACED) == ["new", "rough"]
    assert RM.pick(a, RM.UNUSED) == ["idle"]
    assert RM.counts(a) == {"total": 4, "replaced": 2, "left": 2, "checked": 1, "needs": 1, "unused": 1}


def test_an_asset_two_modes_use_counts_in_both_and_once_in_the_whole():
    a = [_asset("one", modes=["gigan", "ebirah"], replaced=True), _asset("two", modes=["gigan"]),
         _asset("song", kind=RM.MUSIC)]
    s = RM.summary(a, {"gigan": "Battle vs Gigan", "ebirah": "Battle vs Ebirah"})
    assert s["all"]["total"] == 3
    assert [(m["label"], m["replaced"], m["total"]) for m in s["modes"]] == [
        ("Battle vs Ebirah", 1, 1), ("Battle vs Gigan", 1, 2), ("Mode not known", 0, 1)]
    for m in s["modes"]:
        for kind, c in m["kinds"].items():
            for what in RM.WHATS:
                assert len(RM.pick(a, what, kind, m["mode"])) == c[what]


def test_no_mode_rows_when_no_mode_is_known():
    assert RM.summary([_asset("one")])["modes"] == []


def test_a_project_is_counted_by_kind(project):
    AM.set_marks(str(project), ["images/p0.png"], AM.CHECKED)
    got = RM.gather(str(project), _mfr())
    s = RM.summary(got["assets"], got["labels"])
    k = _kinds(s)
    sounds = [sum(k.get(x, (0, 0, 0))[i] for x in (RM.CALLOUTS, RM.MUSIC, RM.SOUNDS)) for i in range(3)]
    assert sounds == [1, 2, 3]
    assert k[RM.CLIPS] == (0, 2, 2)
    assert k[RM.PICTURES] == (1, 1, 3)                  # one edited, one checked as it is
    assert k[RM.TEXT] == (1, 2, 3)
    assert s["modes"] == [] and got["mode_note"]        # the card isn't on this PC, and the map says so


def test_every_maker_with_a_replace_tab_can_be_counted(project):
    from pinball_decryptor.core import registry
    seen = 0
    for m in registry.all_manufacturers():
        c = m.capabilities
        if not (c.replace_audio or c.replace_video or c.replace_image or c.replace_text):
            continue
        got = RM.gather(str(project), m)
        s = RM.summary(got["assets"], got["labels"])
        offered = {k for k, on in ((RM.CLIPS, c.replace_video), (RM.PICTURES, c.replace_image),
                                   (RM.TEXT, c.replace_text)) if on}
        assert {k["kind"] for k in s["kinds"]} <= offered | {RM.CALLOUTS, RM.MUSIC, RM.SOUNDS}, m.key
        # what the page lists before the count is done (PAD-2582)
        assert {k["kind"] for k in s["kinds"]} <= set(RM.kinds_of(m)), m.key
        assert (RM.CLIPS in RM.kinds_of(m)) == bool(c.replace_video), m.key
        assert s["all"]["total"] == sum(k["total"] for k in s["kinds"]), m.key
        seen += 1
    assert seen >= 5


def test_a_reading_can_be_stopped(project):
    with pytest.raises(RM.Cancelled):
        RM.gather(str(project), _mfr(), cancel=lambda: True)


# ---------------------------------------------------------------------------------------------------- Stern's modes
def test_sterns_modes_come_from_the_games_code_not_from_names(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import clip_modes as CM, clip_sounds as CS, retheme_modes
    audio = {1: "audio/idx0001 - ROAR.wav", 2: "audio/idx0002 - GIGAN NEAR.wav", 3: "audio/idx0003 - HIT.wav"}
    rels = ["video/gigan.mp4", "video/idle.mp4"] + list(audio.values())
    of = {"video/gigan.mp4": ["gigan"], "video/idle.mp4": []}
    reading = SimpleNamespace(
        names={}, modes={"gigan": [(101, 0)]}, pairs={"gigan": 1},
        sounds_of=lambda clip: [{"request": 102, "how": "next"}, {"request": 103, "how": "same"}])
    clips = SimpleNamespace(
        name_of={"video/gigan.mp4": "gigan", "video/idle.mp4": "idle"}, modes_of_rel=lambda r: of[r],
        unplayed={"idle"}, sounds=True, sound_reading=reading, note="",
        reading=SimpleNamespace(label=lambda m: "Battle vs " + m.title()))
    monkeypatch.setattr(CM, "records", lambda p: [])
    monkeypatch.setattr(CM, "is_moment", lambda m: False)
    monkeypatch.setattr(CS, "read_requests", lambda p: {r: {"idx": [r - 100]} for r in (101, 102, 103)})
    monkeypatch.setattr(CS, "audio_files", lambda p: audio)
    got = retheme_modes.from_clips(str(tmp_path), rels, clips)
    assert got["modes"] == {"video/gigan.mp4": ["gigan"], audio[1]: ["gigan"], audio[3]: ["gigan"]}
    assert got["labels"] == {"gigan": "Battle vs Gigan"} and got["unused"] == {"video/idle.mp4"}


# ---------------------------------------------------------------------------------------------------- in the app
def _shown(w, ns):
    """How many rows the tab lists."""
    st = w.state(ns)
    view = st.get("view")
    return len(view if view is not None else st.get("rows") or ())


def _open_map(w, folder):
    _set_project(w, folder)
    w.call("ui.select_tab", "retheme")
    assert _wait(w, lambda: w.state("retheme").get("all") and not w.state("retheme")["busy"])
    return w.state("retheme")


def _settled(w, ns, n):
    return _wait(w, lambda: not w.state(ns).get("scanning") and w.state(ns).get("pick") and _shown(w, ns) == n)


def test_the_page_knows_what_it_counts_before_the_numbers_are_there(tmp_path, project, monkeypatch):
    go, gather = threading.Event(), RM.gather
    monkeypatch.setattr(RM, "gather", lambda *a, **k: (go.wait(20), gather(*a, **k))[1])
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _set_project(w, project)
        w.call("ui.select_tab", "retheme")
        try:
            assert _wait(w, lambda: w.state("retheme")["busy"])
            st = w.state("retheme")
            assert st["all"] is None
            assert st["counting"] == {"kinds": [RM.LABELS[k] for k in RM.KINDS], "modes": True, "reel": True}
        finally:
            go.set()
        assert _wait(w, lambda: w.state("retheme").get("all") and not w.state("retheme")["busy"])


def test_every_number_opens_a_list_of_that_many_rows(tmp_path, project):
    """Each tab for the first time (its scan is still to come) and again."""
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        st = _open_map(w, project)
        tried = set()
        for _again in range(2):
            for k in st["kinds"]:
                for what in RM.WHATS:
                    if not k[what]:
                        assert w.call("retheme.open", k["kind"], what) is False
                        continue
                    assert w.call("retheme.open", k["kind"], what) is True
                    ns = RM.TAB_OF[k["kind"]]
                    assert w.state("shell")["tab"] == ns
                    assert _settled(w, ns, k[what]), (k["kind"], what, k[what], _shown(w, ns))
                    assert w.state(ns)["pick"]["n"] == k[what]
                    tried.add(ns)
        assert tried == {"audio", "video", "images", "text"}


def test_the_list_puts_the_filters_to_all_and_gives_them_back(tmp_path, project):
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open_map(w, project)
        w.call("ui.select_tab", "images")
        assert _wait(w, lambda: not w.state("images").get("scanning") and _shown(w, "images") == 3)
        var = w.window.service("images").image_search_var
        w.run(lambda: var.set("p1"))
        assert _wait(w, lambda: _shown(w, "images") == 1)
        w.call("retheme.open", RM.PICTURES, RM.TOTAL)
        assert _settled(w, "images", 3) and var.get() == ""
        assert w.call("images.clear_pick") is True
        assert _wait(w, lambda: _shown(w, "images") == 1) and var.get() == "p1"
        assert w.state("images")["pick"] is None


def test_a_mark_counts_at_once_and_its_row_stays_in_the_list(tmp_path, project):
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open_map(w, project)
        w.call("retheme.open", RM.CLIPS, RM.LEFT)
        assert _settled(w, "video", 2)
        assert w.call("video.set_mark", ["video/a.mp4"], "checked") is True
        w.drain()
        assert w.state("video")["marks_on"] and _shown(w, "video") == 2
        clips = next(k for k in w.state("retheme")["kinds"] if k["kind"] == RM.CLIPS)
        assert (clips["left"], clips["checked"]) == (1, 1)
        assert json.loads((project / AM.FILE).read_text(encoding="utf-8"))["marks"] == {"video/a.mp4": "checked"}
        assert w.call("video.set_mark", ["video/a.mp4"], "nonsense") is False
        assert w.call("video.set_mark", ["video/other.mp4"], "checked") is False


def test_another_project_closes_the_list(tmp_path, project):
    other = _project(tmp_path / "two" / "proj2")
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open_map(w, project)
        w.call("retheme.open", RM.PICTURES, RM.REPLACED)
        assert _settled(w, "images", 1)
        _set_project(w, other)
        w.call("ui.select_tab", "audio")                # a tab reads the new project as it is next shown
        w.call("ui.select_tab", "images")
        assert _wait(w, lambda: not w.state("images").get("scanning") and not w.state("images").get("pick")
                     and _shown(w, "images") == 3)


def test_no_project_says_so_and_a_new_one_is_read(tmp_path, project):
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        w.call("ui.select_tab", "retheme")
        w.drain()
        assert w.state("retheme")["all"] is None and not w.state("retheme")["busy"]
        _set_project(w, project)
        assert _wait(w, lambda: (w.state("retheme").get("all") or {}).get("total") == 11)


def test_every_row_menu_can_mark():
    """Video's menu of one clip had no Mark as, only the menu of several."""
    base = os.path.join(os.path.dirname(__file__), "..", "pinball_decryptor", "webui", "static", "js", "tabs")
    want = {"audio.js": 1, "images.js": 1, "text.js": 1, "video.js": 2}
    for name, menus in want.items():
        with open(os.path.join(base, name), encoding="utf-8") as f:
            src = f.read()
        assert src.count("marked(") + src.count("markMenu(") - src.count("=> markMenu(") == menus, name
