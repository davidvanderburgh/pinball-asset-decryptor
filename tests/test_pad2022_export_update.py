"""PAD-2022: exporting a project again updates its earlier export, and nothing is encoded again.

"Making a new export forces me to re-encode all the audio and video from scratch, which can take
nearly 3 hours": the Write's caches named each source file by its path, and the export points the
project at copies under new paths.  The copies are now known as the files they were made from
(core/source_alias), and the export window starts at the folder of the last export, which an
export into updates: only new and changed files are copied.
"""
import os
import shutil
import time
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import replacement_export as rx, source_alias, staged_changes
from pinball_decryptor.core import audio_slots
from pinball_decryptor.core.image_slots import PictureCache
from pinball_decryptor.core.video_slots import StagedCache, VideoSlot


@pytest.fixture(autouse=True)
def _own_alias_file(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_SOURCE_ALIASES", str(tmp_path / "aliases" / "source_aliases.json"))


def _file(path, data):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with open(str(path), "wb") as f:
        f.write(data)
    return str(path)


def _project(tmp_path):
    lib = tmp_path / "Retheme work"
    project = str(tmp_path / "project")
    os.makedirs(project)
    staged = {"video": {"video/attract/GZ_Intro.mp4": _file(lib / "intro.mp4", b"i" * 900),
                        "video/modes/GZ_Mecha.mp4": _file(lib / "mecha.mp4", b"m" * 700)},
              "audio": {"audio/GZ_Music1.wav": _file(lib / "doom.wav", b"RIFF" + b"d" * 500)},
              "image": {"images/bg.png": _file(lib / "bg.png", b"PNG" + b"b" * 300)}}
    staged_changes.save(project, staged)
    return project, staged


def _export(staged, dest, project):
    res = rx.plan(staged, dest, project)
    out = rx.export(staged, res, move_there=True)
    rx.write_record(dest, rx.make_record(staged, out["mapping"], dest))
    return res, out, rx.repoint(staged, out["mapping"])[0]


def _video_recipe(rep, orig):
    slot = VideoSlot(rel_path="video/attract/GZ_Intro.mp4", abs_path=orig, ext=".mp4", info=None, size=1)
    return StagedCache.recipe(slot, rep, orig, trim=False)


def _audio_recipe(rep, orig):
    return audio_slots._audio_recipe(SimpleNamespace(ext=".wav"), rep, orig, False)


def test_an_exported_copy_keeps_every_cached_encode(tmp_path):
    project, staged = _project(tmp_path)
    stock = _file(tmp_path / "stock" / "x.mp4", b"stock")
    before = {src: (_video_recipe(src, stock), _audio_recipe(src, stock), PictureCache.recipe(src, stock))
              for src in rx.recorded_files(staged)}
    _res, out, staged2 = _export(staged, str(tmp_path / "GZ export"), project)
    assert out["copied"] == 4
    for src, to in out["mapping"].items():
        assert to != src and os.path.isfile(to)
        assert source_alias.origin(to) == os.path.abspath(src)
        assert (_video_recipe(to, stock), _audio_recipe(to, stock), PictureCache.recipe(to, stock)) == before[src]
    # a copy of a copy (a second export somewhere else) leads back to the first file too
    _res, out2, _s = _export(staged2, str(tmp_path / "second export"), project)
    for src, to in out2["mapping"].items():
        assert source_alias.origin(to) == source_alias.origin(src)


def test_a_copy_changed_later_is_encoded_again(tmp_path):
    project, staged = _project(tmp_path)
    stock = _file(tmp_path / "stock" / "x.mp4", b"stock")
    src = staged["video"]["video/attract/GZ_Intro.mp4"]
    was = _video_recipe(src, stock)
    _res, out, _s = _export(staged, str(tmp_path / "GZ export"), project)
    to = out["mapping"][src]
    with open(to, "ab") as f:
        f.write(b"an edit")
    assert source_alias.origin(to) == os.path.abspath(to)
    assert _video_recipe(to, stock) != was
    # a plain copy the app never made is its own file as before
    other = str(tmp_path / "elsewhere.mp4")
    shutil.copy2(src, other)
    assert source_alias.origin(other) == os.path.abspath(other)


def test_a_moved_file_relinked_keeps_its_encode(tmp_path):
    src = _file(tmp_path / "old place" / "intro.mp4", b"clip" * 50)
    stock = _file(tmp_path / "stock" / "x.mp4", b"stock")
    was = _video_recipe(src, stock)
    new = str(tmp_path / "new place" / "intro.mp4")
    os.makedirs(os.path.dirname(new))
    os.replace(src, new)
    assert source_alias.remember({src: new}) == 1
    assert _video_recipe(new, stock) == was


def test_exporting_again_updates_the_folder(tmp_path):
    project, staged = _project(tmp_path)
    dest = str(tmp_path / "GZ export")
    first, _out, staged = _export(staged, dest, project)
    assert not first["update"]
    assert rx.last_export_folder(staged) == dest
    # since then: a new clip, and the music swapped for another file
    lib = tmp_path / "Retheme work"
    staged["video"]["video/modes/GZ_Tokyo.mp4"] = _file(lib / "tokyo.mp4", b"t" * 600)
    old_music = staged["audio"]["audio/GZ_Music1.wav"]
    staged["audio"]["audio/GZ_Music1.wav"] = _file(lib / "doom v2.wav", b"RIFF" + b"e" * 520)
    res = rx.plan(staged, dest, project)
    assert res["update"]
    states = {os.path.basename(f["to"]): f["state"] for f in res["files"]}
    assert states == {"GZ_Intro - intro.mp4": "there", "GZ_Mecha - mecha.mp4": "there",
                      "bg.png": "there", "GZ_Tokyo - tokyo.mp4": "copy",
                      "GZ_Music1 - doom v2.wav": "copy"}
    assert res["unused"] == [os.path.normcase(os.path.abspath(old_music))]
    out = rx.export(staged, res, move_there=True)
    assert out["copied"] == 2 and out["reused"] == 3
    assert os.path.isfile(old_music)                       # never deleted
    rx.write_record(dest, rx.make_record(staged, out["mapping"], dest))
    _rec, records, missing = rx.read_record(os.path.join(dest, rx.RECORD_NAME))
    assert not missing
    assert records["video"]["video/modes/GZ_Tokyo.mp4"] == os.path.join(dest, "Video", "GZ_Tokyo - tokyo.mp4")
    assert records["audio"]["audio/GZ_Music1.wav"] == os.path.join(dest, "Audio", "GZ_Music1 - doom v2.wav")


def test_last_export_folder_needs_the_record(tmp_path):
    files = str(tmp_path / "loose" / "Video" / "a.mp4")
    _file(files, b"a")
    assert rx.last_export_folder({"video": {"video/a.mp4": files}}) == ""
    _file(tmp_path / "loose" / rx.RECORD_NAME, b"{}")
    assert rx.last_export_folder({"video": {"video/a.mp4": files}}) == str(tmp_path / "loose")


def _until(w, pred, timeout=15.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


def test_export_window_starts_at_the_last_export(tmp_path):
    from tests.webui_harness import web_app
    with web_app(tmp_path, mfr="stern") as w:
        r = w.call("shellx.project_new_create", str(tmp_path), "p1", "stern", "")
        assert r["ok"], r
        folder = str(tmp_path / "p1")
        clip = _file(tmp_path / "lib" / "intro.mp4", b"clip")
        staged_changes.save(folder, {"video": {"video/intro.mp4": clip}})
        st = w.call("shellx.export_open")
        assert st["dest"] == str(tmp_path / "p1 files")
        dest = str(tmp_path / "my export")
        w.call("shellx.export_set_dest", dest)
        w.answers.append("ok")
        assert w.call("shellx.export_run")
        assert _until(w, lambda: w.state("shellx")["job"] is None
                      and staged_changes.load(folder)["video"]["video/intro.mp4"]
                      == os.path.join(dest, "Video", "intro.mp4"))
        w.call("shellx.export_close")
        data = staged_changes.load(folder)
        data["video"]["video/new.mp4"] = _file(tmp_path / "lib" / "new.mp4", b"new clip")
        staged_changes.save(folder, data)
        st = w.call("shellx.export_open")
        assert st["dest"] == dest
        assert "earlier export" in st["status"] and "1 file(s) to copy" in st["status"]
        assert "1 already there" in st["status"]
        assert {r["to"]: r["state"] for r in st["rows"]} == {"Video/intro.mp4": "already there",
                                                             "Video/new.mp4": "to copy"}
        w.call("shellx.export_close")
