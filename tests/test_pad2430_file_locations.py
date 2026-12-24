"""PAD-2430: where is each file of a project stored?

The File locations window (Project menu) lists every file the user added, with
what it is used for and its folder; the Replace tabs show one row's files."""

import json
import os
import time

import pytest

from pinball_decryptor.core import file_locations as FL
from pinball_decryptor.core import staged_changes
from tests.webui_harness import web_app

VID = "video/attract/GZ_Intro.mp4"
SONG = "audio/music/main.wav"


def _file(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\1" * 32)
    return str(path)


def _by_file(rows):
    out = {}
    for r in rows:
        out.setdefault(r["file"], []).append(r)
    return out


@pytest.fixture
def lib(tmp_path):
    return tmp_path / "My media"


@pytest.fixture
def proj(tmp_path):
    p = tmp_path / "proj"
    p.mkdir()
    return p


def _picks(lib):
    f = {n: _file(lib / d / n) for d, n in (
        ("v", "intro.mp4"), ("v/city", "tokyo.mp4"), ("m", "surf.wav"), ("m", "heavy.wav"),
        ("m", "turn.wav"), ("m", "opening.wav"), ("i", "logo.png"))}
    return f, {
        "video": {VID: f["intro.mp4"]},
        "video_variants": {VID: [f["tokyo.mp4"]]},
        "audio": {SONG: f["surf.wav"]},
        "sound_modes": {"names": ["Stock", "Metal"], "slots": {SONG: {"2": f["heavy.wav"]}},
                        "turns": {SONG: [f["turn.wav"]]}, "random": [SONG]},
        "attract_items": [{"name": "Hello", "path": f["opening.wav"]}],
        "image": {"images/logo.png": f["logo.png"]},
    }


def test_every_pick_is_listed_with_its_use_and_folder(proj, lib):
    f, staged = _picks(lib)
    rows = _by_file(FL.locations(str(proj), staged))
    assert set(rows) == set(f)
    for name, path in f.items():
        r, = rows[name]
        assert os.path.normcase(r["path"]) == os.path.normcase(os.path.normpath(path))
        assert r["folder"] == os.path.dirname(r["path"]) and not r["missing"]
    assert rows["intro.mp4"][0]["use"] == "Replacement" and rows["intro.mp4"][0]["slot"] == VID
    assert rows["tokyo.mp4"][0]["use"] == "Random clip" and rows["tokyo.mp4"][0]["slot"] == VID
    assert rows["heavy.wav"][0]["use"] == "Music mode: Metal" and rows["heavy.wav"][0]["slot"] == SONG
    assert rows["turn.wav"][0]["use"] == "At random" and rows["turn.wav"][0]["slot"] == SONG
    assert [rows[n][0]["kind"] for n in ("intro.mp4", "surf.wav", "logo.png")] == ["video", "audio", "image"]


def test_a_section_from_a_newer_app_is_still_listed(proj, lib):
    path = _file(lib / "new.wav")
    r, = FL.locations(str(proj), {"brand_new_thing": {"x": [{"file": path}]}})
    assert (r["file"], r["use"]) == ("new.wav", "Other")


def test_one_file_in_two_places_is_two_rows(proj, lib):
    path = _file(lib / "same.wav")
    rows = FL.locations(str(proj), {"audio": {SONG: path, "audio/sfx/roar.wav": path}})
    assert {r["slot"] for r in rows} == {SONG, "audio/sfx/roar.wav"}


def test_a_deleted_file_says_missing(proj, lib):
    path = _file(lib / "gone.wav")
    os.remove(path)
    r, = FL.locations(str(proj), {"audio": {SONG: path}})
    assert r["missing"]
    assert os.path.normcase(FL.nearest_folder(path)) == os.path.normcase(str(lib))


def test_custom_modes_scenes_and_split_songs(proj):
    _file(proj / "modes" / "tail" / "music.wav")
    (proj / "modes" / "tail" / "mode.json").write_text(json.dumps(
        {"name": "Tail Attack", "music": "music.wav", "shot": "not_there.wav"}), encoding="utf-8")
    broken = proj / "modes" / "broken"
    broken.mkdir()
    (broken / "mode.json").write_text("{nope", encoding="utf-8")
    rows = _by_file(FL.locations(str(proj), {}))
    assert rows["music.wav"][0]["use"] == "Custom mode: Tail Attack"
    assert "not_there.wav" not in rows


def test_modes_kept_beside_the_settings(proj, tmp_path):
    d = tmp_path / "jjp"
    _file(d / "boom.ogg")
    _file(d / "spare.ogg")
    (d / "a.mode").write_text("name = Big Boom\nsound = boom.ogg\n", encoding="utf-8")
    rows = _by_file(FL.locations(str(proj), {}, mode_dirs=[str(d)]))
    assert rows["boom.ogg"][0]["use"] == "Custom mode: Big Boom"
    assert rows["spare.ogg"][0]["use"] == "Kept with the custom modes"


def test_multi_boot_menu_media(proj, lib):
    art, song = _file(lib / "art.png"), _file(lib / "menu.wav")
    card = _file(lib / "game.raw")
    rows = _by_file(FL.locations(str(proj), {}, multiboot={
        "card": card, "images": [{"path": card, "art": art}], "menu": {"move": song}}))
    assert set(rows) == {"art.png", "menu.wav"}
    assert rows["art.png"][0]["use"] == "Multi-boot start menu"


# ------------------------------------------------------------------ the window
def _until(w, pred, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        w.drain()
        if pred():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def shown(monkeypatch):
    from pinball_decryptor.webui import shellx_common
    seen = []
    monkeypatch.setattr(shellx_common, "reveal_in_file_manager", lambda p, *a, **k: seen.append(p))
    monkeypatch.setattr(shellx_common, "reveal", lambda p, *a, **k: seen.append(("folder", p)))
    return seen


def test_the_window_lists_and_shows_files(tmp_path, lib, shown):
    with web_app(tmp_path, mfr="stern") as w:
        assert w.call("shellx.files_open") is None          # no project, no window
        r = w.call("shellx.project_new_create", str(tmp_path), "p1", "stern", "")
        assert r["ok"], r
        f, staged = _picks(lib)
        staged_changes.save(str(tmp_path / "p1"), staged)
        os.remove(f["heavy.wav"])
        assert w.call("shellx.files_open", VID) is True
        assert _until(w, lambda: (w.state("shellx")["files"] or {}).get("busy") is False)
        st = w.state("shellx")["files"]
        assert st["slot"] == VID and len(st["rows"]) == len(f)
        rows = {r["file"]: r for r in st["rows"]}
        assert w.call("shellx.files_reveal", rows["tokyo.mp4"]["path"]) is True
        assert shown == [rows["tokyo.mp4"]["path"]]
        # a file that is gone is said to be, and its folder opens
        assert rows["heavy.wav"]["missing"]
        assert w.call("shellx.files_reveal", rows["heavy.wav"]["path"]) is False
        assert w.asked[-1]["title"] == "File not found"
        assert shown[-1] == ("folder", rows["heavy.wav"]["folder"])
        # only a listed file is ever shown
        n = len(shown)
        assert w.call("shellx.files_reveal", str(tmp_path / "cfg" / "settings.json")) is False
        assert len(shown) == n
        w.call("shellx.files_all")
        assert w.state("shellx")["files"]["slot"] == ""
        w.call("shellx.files_close")
        assert w.state("shellx")["files"] is None
        assert w.call("shellx.files_reveal", rows["tokyo.mp4"]["path"]) is False


def test_a_video_row_shows_its_random_clips(tmp_path, monkeypatch, shown):
    from pinball_decryptor.plugins.stern import clip_variants as CV
    from tests.test_webui_video import _mine, _project, _scan
    monkeypatch.setattr(CV, "offer", lambda project, rels, probe=True: ("", {r: "" for r in rels}))
    root = _project(tmp_path)
    one = _mine(tmp_path, "one.mp4")
    rel = "video/intro.mp4"
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _scan(w, root)
        svc = w.window.service("video")
        svc._variants[rel] = [str(one)]
        info = w.call("video.row_menu", [rel])["variants"]
        assert "one.mp4" in info["files"][0]["show"]
        assert w.call("video.reveal_pick", rel, 0) is True
        assert shown == [str(one)]
        assert not w.call("video.reveal_pick", rel, 7)


def test_an_audio_row_shows_its_music_mode_sound(tmp_path, monkeypatch, shown):
    from tests.test_pad494_audio_tab import REL, _labels, _modes_entry, _offer
    from tests.test_webui_audio import _open, _project, _wav
    _offer(monkeypatch)
    root = _project(tmp_path)
    mine = str(tmp_path / "mine" / "Heavy.wav")
    _wav(mine)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, root)
        w.answers.append(mine)
        assert w.call("audio.menu_action", "mode_pick:2", REL) is True
        assert any("Heavy.wav" in x and "in F" in x for x in _labels(_modes_entry(w, REL)))
        assert w.call("audio.menu_action", "mode_show:2", REL) is True
        assert [os.path.normcase(p) for p in shown] == [os.path.normcase(os.path.normpath(mine))]


def test_an_image_row_shows_its_replacement(tmp_path, shown):
    from tests.test_webui_images import PLAIN, _project, _set_folder, _settled, _wait
    assets, _reps = _project(tmp_path)
    mine = _file(tmp_path / "pics" / "new.png")
    with web_app(tmp_path, mfr="stern") as w:
        _set_folder(w, assets)
        w.call("images.scan")
        _wait(w, _settled)
        acts = [i.get("act") for i in w.call("images.menu", PLAIN, [PLAIN])]
        assert "show_rep" not in acts               # nothing picked, nothing to show
        w.window.service("images")._assignments[PLAIN] = mine
        acts = [i.get("act") for i in w.call("images.menu", PLAIN, [PLAIN])]
        assert "show_rep" in acts and "locations" in acts
        assert w.call("images.act", "show_rep", PLAIN) is True
        assert shown == [mine]


@pytest.mark.parametrize("on, env", [
    ("jjp", "JJP"), ("spk", "SPOOKY"), ("pb", "PB"), ("bof", "BOF"),
    ("apm", "AP"), ("dpm", "DP"), ("s1m", "S1M"), ("cgm", "CGM"), ("pgm", "PGM")])
def test_every_maker_with_modes_has_its_folder_listed(tmp_path, monkeypatch, on, env):
    """The modes of these makers are kept beside the app's settings, a folder per title."""
    from pinball_decryptor.plugins import padrules_modes, proc_modes
    root = tmp_path / "modes"
    monkeypatch.setenv("PAD_%s_MODES_DIR" % env, str(root))
    with web_app(tmp_path, mfr="stern") as w:
        svc = w.window.service("modes")
        for ns in ("jjp", "spk", "pb", "bof", "apm", "dpm", "s1m", "cgm", "pgm"):
            monkeypatch.setattr(type(svc), "_%s_on" % ns, lambda self, ns=ns: ns == on)
        if on in ("jjp", "spk", "pb", "bof"):
            import importlib
            sm = importlib.import_module("pinball_decryptor.plugins.%s.custom_modes" % (
                "spooky" if on == "spk" else on))
        else:
            key = {"apm": "ap", "dpm": "dp"}.get(on, on)
            sm = (padrules_modes if key in padrules_modes.MAKERS else proc_modes).maker(key)
        label = sm.titles()[0]["label"]
        card = _file(tmp_path / (label + ".iso"))
        monkeypatch.setattr(type(svc), "_%s_card" % on, lambda self: card)
        monkeypatch.setattr(sm, "label_for_card", lambda path: label if path == card else "")
        assert svc.mode_folders() == []             # none made yet, and looking makes none
        assert not root.exists()
        (root / label).mkdir(parents=True)
        assert svc.mode_folders() == [str(root / label)]
