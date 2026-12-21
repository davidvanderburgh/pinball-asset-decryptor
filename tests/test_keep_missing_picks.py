"""A replacement whose file can't be found stays in the project.

Simon (2026-12-21, the save audit): a pick whose drive was unplugged, NAS off
or project folder moved was dropped when the tab opened the project, and the
tab's next save wrote the list back without it - with its keep-size, placed
pixel for pixel and colour switch.  Now the tabs keep such picks, show them
as "(file not found)", let Clear take them off, and a Write names them and
asks before it builds without them.
"""
import json
import os

from pinball_decryptor.core import staged_changes
from tests.webui_harness import web_app

# A drive that isn't there, in the running OS's own path form (os.path.basename
# only splits a Windows path on Windows, so the Linux/macOS runners need theirs).
_NAS = r"Z:\NAS" if os.name == "nt" else "/Volumes/NAS"
GONE_PIC = os.path.join(_NAS, "pics", "gone.png")
GONE_CLIP = os.path.join(_NAS, "clips", "gone.mp4")
GONE_WAV = os.path.join(_NAS, "music", "missing.wav")


# ---------------------------------------------------------------- the helpers
def test_missing_picks_and_with_missing(tmp_path):
    here = tmp_path / "a.png"
    here.write_bytes(b"x")
    slots = {"a.png": 1, "b.png": 1}
    saved = {"a.png": str(here), "b.png": GONE_PIC, "gone_slot.png": GONE_PIC}
    assert staged_changes.missing_picks(saved, slots) == {"b.png": GONE_PIC}
    live = staged_changes.live_assignments(saved, slots)
    assert staged_changes.with_missing(live, {"b.png": GONE_PIC}) == {
        "a.png": str(here), "b.png": GONE_PIC}
    # a re-pick wins over the missing one
    assert staged_changes.with_missing({"b.png": str(here)}, {"b.png": GONE_PIC}) == {
        "b.png": str(here)}


def test_missing_files_and_the_write_question(tmp_path):
    folder = str(tmp_path)
    here = tmp_path / "a.wav"
    here.write_bytes(b"x")
    staged_changes.save(folder, {"image": {"x.png": GONE_PIC},
                                 "audio": {"a.wav": str(here), "b.wav": GONE_WAV}})
    gone = staged_changes.missing_files(folder)
    assert gone == [("Images", "x.png", GONE_PIC), ("Audio", "b.wav", GONE_WAV)]
    text = staged_changes.missing_files_message(gone)
    assert text.startswith("2 replacement files can't be found")
    assert "Images: gone.png" in text and "Audio: missing.wav" in text
    assert text.endswith("Write without them?")
    one = staged_changes.missing_files_message(gone[:1])
    assert one.startswith("1 replacement file can't be found") and one.endswith("Write without it?")
    many = staged_changes.missing_files_message(gone * 6)
    assert "...and 4 more" in many


# ---------------------------------------------------------------- Audio tab
def test_audio_pick_to_unreachable_file_survives_a_save(tmp_path):
    from tests.test_webui_audio import _open, _project, _sidecar, _wav
    folder = _project(tmp_path)
    rep = str(tmp_path / "a.wav")
    _wav(rep)
    staged_changes.save(folder, {"audio": {
        "audio/idx0001 - Jackpot.wav": rep,
        "audio/idx0002.wav": GONE_WAV}})
    with web_app(tmp_path, mfr="stern") as w:
        lines = []
        w.run(lambda: setattr(w.window.service("audio"), "log",
                              lambda m, *a, **k: lines.append(m)))
        _open(w, folder)
        row = next(r for r in w.state("audio")["rows"] if r.get("k") == "audio/idx0002.wav")
        assert row["rep"] == "missing.wav (file not found)" and row["t"] == "missing"
        assert GONE_WAV in row["mt"]
        w.call("audio.set_show", "All")                   # any unrelated save
        side = _sidecar(folder)
        assert side["audio"] == {"audio/idx0001 - Jackpot.wav": rep,
                                 "audio/idx0002.wav": GONE_WAV}
        assert any("is kept, but its file can't be found" in m for m in lines), lines


# ---------------------------------------------------------------- Images tab
def test_image_pick_keeps_its_keep_size_place_and_colour(tmp_path):
    from tests import test_webui_images as T
    from pinball_decryptor.plugins.stern.scene_edit import PLACE_KEY
    assets, reps = T._project(tmp_path)
    rep = os.path.join(reps, "SpaceGodzilla.png")
    staged_changes.save(assets, {
        "image": {T.BANNER: rep, T.PLAIN: GONE_PIC},
        "image_keep_size": [T.BANNER, T.PLAIN],
        PLACE_KEY: [T.PLAIN],
        "image_color_slots": {T.PLAIN: True}})
    with web_app(tmp_path, mfr="stern") as w:
        T._set_folder(w, assets)
        w.call("images.scan")
        T._wait(w, T._settled)
        svc = w.window.service("images")
        row = w.run(lambda: svc._row(svc._by_rel[T.PLAIN]))
        assert row["p"] == "gone.png (file not found)" and row["t"] == "missing"
        w.run(svc._save_staged_changes)                   # what any change on the tab does
        side = staged_changes.load(assets)
        assert side["image"] == {T.BANNER: rep, T.PLAIN: GONE_PIC}
        assert side["image_keep_size"] == sorted([T.BANNER, T.PLAIN])
        assert side[PLACE_KEY] == [T.PLAIN]
        assert side["image_color_slots"].get(T.PLAIN) is True
        # Clear takes it off for good
        assert w.call("images.clear_one", T.PLAIN) == 1
        side = staged_changes.load(assets)
        assert T.PLAIN not in side["image"]
        assert T.PLAIN not in side.get("image_keep_size", [])


def test_image_repick_replaces_the_missing_one(tmp_path):
    from tests import test_webui_images as T
    assets, reps = T._project(tmp_path)
    rep = os.path.join(reps, "SpaceGodzilla.png")
    staged_changes.save(assets, {"image": {T.PLAIN: GONE_PIC}})
    with web_app(tmp_path, mfr="stern") as w:
        T._set_folder(w, assets)
        w.call("images.scan")
        T._wait(w, T._settled)
        svc = w.window.service("images")

        def _pick():
            svc._assignments[T.PLAIN] = rep
            svc._save_staged_changes()
        w.run(_pick)
        assert staged_changes.load(assets)["image"] == {T.PLAIN: rep}
        assert svc._missing == {}


# ---------------------------------------------------------------- Video tab
def test_video_pick_survives_and_clear_and_undo(tmp_path):
    from tests.test_webui_video import _mine, _project, _row, _scan
    proj = _project(tmp_path)
    mine = _mine(tmp_path)
    staged_changes.save(str(proj), {"video": {
        "video/intro.mp4": str(mine), "video/attract.mp4": GONE_CLIP}})
    with web_app(tmp_path, mfr="pb") as w:
        st = _scan(w, proj)
        row = _row(st, "video/attract.mp4")
        assert row["rep"] == "gone.mp4 (file not found)" and row["rep_cls"] == "missing"
        assert GONE_CLIP in row["rep_tip"]
        w.run(w.window.service("video")._save_staged)
        side = json.loads((proj / ".staged_changes.json").read_text(encoding="utf-8"))
        assert side["video"] == {"video/intro.mp4": str(mine),
                                 "video/attract.mp4": GONE_CLIP}
        assert w.call("video.clear", ["video/attract.mp4"]) == 1
        side = json.loads((proj / ".staged_changes.json").read_text(encoding="utf-8"))
        assert side["video"] == {"video/intro.mp4": str(mine)}
        # Undo brings the kept pick back
        assert w.call("video.undo")
        side = json.loads((proj / ".staged_changes.json").read_text(encoding="utf-8"))
        assert side["video"].get("video/attract.mp4") == GONE_CLIP


def test_image_pick_comes_back_on_a_rescan_once_its_file_is_there(tmp_path):
    from tests import test_webui_images as T
    assets, reps = T._project(tmp_path)
    later = tmp_path / "usb" / "later.png"
    staged_changes.save(assets, {"image": {T.PLAIN: str(later)}})
    with web_app(tmp_path, mfr="stern") as w:
        T._set_folder(w, assets)
        w.call("images.scan")
        T._wait(w, T._settled)
        svc = w.window.service("images")
        assert svc._missing == {T.PLAIN: str(later)}
        later.parent.mkdir()
        with open(os.path.join(reps, "SpaceGodzilla.png"), "rb") as f:
            later.write_bytes(f.read())                   # the drive is back
        w.call("images.scan")
        T._wait(w, T._settled)
        assert svc._missing == {}
        assert w.window.pending_image_assignments(assets)[1] == {T.PLAIN: str(later)}


# ---------------------------------------------------------------- the Write
def _write_asks(tmp_path, monkeypatch, answer, again=False):
    """Start a Write of a project whose sidecar records a picture that can't be
    found; the pipeline is stubbed, so a build only records that it started."""
    from pinball_decryptor.webui import compat
    with web_app(tmp_path, mfr="stern") as w:
        project = tmp_path / "project"
        project.mkdir()
        staged_changes.save(str(project), {"image": {"x.png": GONE_PIC}})
        original = tmp_path / "original.raw"
        original.write_bytes(b"card")
        out = tmp_path / "out"
        out.mkdir()
        w.run(w.window.write_upd_var.set, str(original))
        w.run(w.window.write_assets_var.set, str(project))
        w.run(w.window.write_output_var.set, str(out))
        asked, built = [], []
        monkeypatch.setattr(compat.messagebox, "askyesno", lambda title, text, **k: (
            asked.append((title, text)) or (answer if title == "Replacement files not found" else True)))
        monkeypatch.setattr(w.app._current_mfr, "make_write_pipeline",
                            lambda *a, **k: built.append(True) or object())
        for name in ("_hand_default_settings", "_wire_pipeline", "_run_pipeline_with_audio"):
            monkeypatch.setattr(w.app, name, lambda *a, **k: None)
        w.run(lambda: w.app._start_write(again=again))
        return [t for t, _ in asked], dict(asked), built


def test_a_write_asks_before_building_without_a_missing_pick(tmp_path, monkeypatch):
    titles, texts, built = _write_asks(tmp_path, monkeypatch, answer=False)
    assert "Replacement files not found" in titles
    assert "Images: gone.png" in texts["Replacement files not found"]
    assert built == []                                  # No stops the Write


def test_a_write_told_yes_builds_without_it(tmp_path, monkeypatch):
    titles, _texts, built = _write_asks(tmp_path, monkeypatch, answer=True)
    assert "Replacement files not found" in titles and built == [True]


def test_a_write_started_again_does_not_ask_twice(tmp_path, monkeypatch):
    titles, _texts, built = _write_asks(tmp_path, monkeypatch, answer=False, again=True)
    assert "Replacement files not found" not in titles and built == [True]


# ---------------------------------------------------------------- a rescan on the other tabs
def test_video_pick_comes_back_on_a_rescan_once_its_file_is_there(tmp_path):
    from tests.test_webui_video import _mine, _project, _row, _scan
    proj = _project(tmp_path)
    mine = _mine(tmp_path)
    later = tmp_path / "usb" / "later.mp4"
    staged_changes.save(str(proj), {"video": {"video/attract.mp4": str(later)}})
    with web_app(tmp_path, mfr="pb") as w:
        svc = w.window.service("video")
        _scan(w, proj)
        assert svc._missing == {"video/attract.mp4": str(later)}
        later.parent.mkdir()
        later.write_bytes(mine.read_bytes())               # the drive is back
        st = _scan(w, proj)
        assert svc._missing == {} and svc._assign == {"video/attract.mp4": str(later)}
        assert _row(st, "video/attract.mp4")["rep"] == "later.mp4"


def test_audio_pick_comes_back_on_a_rescan_once_its_file_is_there(tmp_path):
    from tests.test_webui_audio import _open, _project, _wait, _wav
    folder = _project(tmp_path)
    later = tmp_path / "usb" / "later.wav"
    staged_changes.save(folder, {"audio": {"audio/idx0002.wav": str(later)}})
    with web_app(tmp_path, mfr="stern") as w:
        svc = w.window.service("audio")
        _open(w, folder)
        assert svc._missing == {"audio/idx0002.wav": str(later)}
        _wav(str(later))                                   # the drive is back
        w.call("audio.scan")
        assert _wait(w, lambda: not svc._missing), svc._missing
        assert svc._assign == {"audio/idx0002.wav": str(later)}
