"""Simon (2026-12-07): Nathan's Heisei V2.3.3 card was written with "Full" and carried no project at all.  "Nathan sets
1GB - connected?" - yes: "Make the image as small as it can be" with 1 GB kept free cut the games partition before the
project went on, the whole project (14 GB) found 1 GB free, and put_on_card put nothing on.  "Even standard ... should
be able to recreate the install - just doesn't have the original files."

Now the project is bundled before the build and the fit keeps room for it, and a whole project that still does not fit
puts the settings on instead."""
import os

import pytest

from pinball_decryptor.core import project_bundle as PB
from pinball_decryptor.plugins.stern import card_size as CS
from pinball_decryptor.plugins.stern import engine
from pinball_decryptor.plugins.stern import project_on_card as POC


def _fake_assemble(size):
    def assemble(project, out_dir, replaced=(), log=None, keep=None):
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "piece"), "wb") as f:
            f.write(b"x" * size)
        man = {"format": PB.FORMAT, "files": [], "outside": [], "undo": None}
        PB._write_json(os.path.join(out_dir, PB.MANIFEST), man)
        return man
    return assemble


def test_the_fit_keeps_the_projects_room_on_top_of_the_free_room_asked(monkeypatch, tmp_path):
    seen = {}

    class _Stop(Exception):
        pass

    def fit_layout(old, space, inodes=0, spare=CS.FIT_SPARE, **kw):
        seen["spare"] = spare
        raise _Stop()
    img = tmp_path / "card.raw"
    img.write_bytes(b"\0" * 4096)
    monkeypatch.setattr(CS, "_E2fs", lambda: None)
    monkeypatch.setattr(CS, "read_layout", lambda f, any_size=True: object())
    from pinball_decryptor.plugins.stern import ext4
    monkeypatch.setattr(ext4, "Ext4Reader", lambda *a, **k: object())
    monkeypatch.setattr(CS, "p3_space", lambda reader: object())
    monkeypatch.setattr(CS, "inodes_used", lambda reader: 0)
    monkeypatch.setattr(CS, "fit_layout", fit_layout)
    monkeypatch.setenv(CS.FIT_SPARE_ENV, "1")                # "1 GB" kept free, as Nathan had it
    with pytest.raises(_Stop):
        CS.fit_image(str(img), extra=14 * 10 ** 9)
    assert seen["spare"] == 10 ** 9 + 14 * 10 ** 9


def test_the_build_hands_the_room_to_the_fit(monkeypatch):
    got = {}
    monkeypatch.setattr(CS, "fit_image", lambda *a, **k: got.update(k))
    assert engine._shrink_card("orig", "out", None, lambda *a, **k: None, lambda: False, fit=True, extra=123)
    assert got["extra"] == 123


def test_full_is_bundled_before_the_build_with_its_room(monkeypatch, tmp_path):
    monkeypatch.setattr(PB, "assemble", _fake_assemble(10 * 4096 + 1))
    p = POC.prepare(str(tmp_path), lvl="full")
    try:
        assert p.lvl == "full" and os.path.isfile(os.path.join(p.bundle, "piece"))
        assert p.room >= 11 * 4096 + POC.CARD_SLACK
    finally:
        p.close()
    assert not os.path.exists(p.work)
    assert POC.prepare(str(tmp_path), lvl="minimum") is None


def _card(monkeypatch, free):
    monkeypatch.setattr(engine, "read_build_manifest", lambda out: {"complete": True})
    monkeypatch.setattr(engine, "_write_build_manifest", lambda out, rec: None)
    monkeypatch.setattr(engine, "_file_stamp", lambda out: {})
    monkeypatch.setattr(POC, "_free_bytes", lambda out: free)
    monkeypatch.setattr(POC, "undo_entries", lambda *a, **k: (None, 0))
    wrote = []
    monkeypatch.setattr(POC, "_write", lambda out, bundle, log: wrote.append(sorted(os.listdir(bundle))))
    return wrote


def test_a_whole_project_that_does_not_fit_puts_the_settings_on(monkeypatch, tmp_path):
    _card(monkeypatch, free=1 * 10 ** 9)
    monkeypatch.setattr(PB, "assemble", _fake_assemble(2 * 10 ** 6))
    monkeypatch.setattr(PB, "bundle_size", lambda d: 14 * 10 ** 9)          # Nathan's 14 GB
    settings = []
    monkeypatch.setattr(POC, "_put_settings",
                        lambda out, assets, bundle, rec, log, cancel: settings.append(bundle) or "its settings (80 KB)")
    said = []
    note = POC.put_on_card("card.raw", str(tmp_path), log=lambda t, lvl="info": said.append((lvl, t)), lvl="full")
    assert settings, "the settings go on instead"
    assert note.startswith("its settings (80 KB)") and "did not fit" in note
    assert any(lvl == "warning" and "carries the project's settings instead" in t for lvl, t in said)


def test_a_whole_project_that_fits_goes_on_from_the_bundle_made_before(monkeypatch, tmp_path):
    wrote = _card(monkeypatch, free=50 * 10 ** 9)
    calls = []
    real = _fake_assemble(4096)
    monkeypatch.setattr(PB, "assemble", lambda *a, **k: calls.append(1) or real(*a, **k))
    p = POC.prepare(str(tmp_path), lvl="full")
    try:
        note = POC.put_on_card("card.raw", str(tmp_path), prepared=p)
    finally:
        p.close()
    assert calls == [1], "bundled once, before the build"
    assert note.startswith("the project (") and wrote and "piece" in wrote[0]


def test_the_write_passes_the_room_and_the_bundle():
    import inspect
    from pinball_decryptor.plugins.stern import pipeline as P
    src = inspect.getsource(P.SternWritePipeline)
    assert "project_on_card.prepare(" in src
    assert "'project_room': prepared.room" in src
    assert "prepared=prepared" in src
    assert "project_room" in inspect.signature(engine.write_image).parameters


def test_a_fit_that_cannot_keep_the_room_tells_the_projects_part_apart(monkeypatch, tmp_path):
    """PR #73 review: the room kept for the project is not what the user asked to keep free."""
    import types
    img = tmp_path / "card.raw"
    img.write_bytes(b"\0" * 4096)
    monkeypatch.setattr(CS, "_E2fs", lambda: None)
    monkeypatch.setattr(CS, "read_layout", lambda f, any_size=True: types.SimpleNamespace(size=1, laid_out=1))
    from pinball_decryptor.plugins.stern import ext4
    monkeypatch.setattr(ext4, "Ext4Reader", lambda *a, **k: object())
    monkeypatch.setattr(CS, "p3_space", lambda reader: types.SimpleNamespace(block_size=4096))
    monkeypatch.setattr(CS, "inodes_used", lambda reader: 0)
    monkeypatch.setattr(CS, "fit_layout", lambda *a, **k: None)
    monkeypatch.setattr(CS, "usable_blocks", lambda space: 1000)
    monkeypatch.setenv(CS.FIT_SPARE_ENV, "1")
    said = []
    assert CS.fit_image(str(img), log=lambda m, *a: said.append(m), extra=5 * 10 ** 8) is False
    assert "1 GB asked for, plus 500 MB for the project the card carries" in said[0], said
    said.clear()
    CS.fit_image(str(img), log=lambda m, *a: said.append(m))
    assert "the 1 GB asked to be kept free" in said[0], said


# ---- PAD-1939: a project too big for the card is not bundled to find out ------------------
def test_a_project_far_too_big_is_never_bundled(monkeypatch, tmp_path):
    # DoomWalrus666's Godzilla: 19 GB bundled, 8 minutes, for a card with 971 MB free
    _card(monkeypatch, free=971 * 2 ** 20)
    monkeypatch.setattr(PB, "size_floor", lambda project, replaced=(): 19 * 2 ** 30)
    monkeypatch.setattr(PB, "assemble", lambda *a, **k: pytest.fail("bundled"))
    monkeypatch.setattr(POC, "_put_settings", lambda *a: "its settings (80 KB)")
    said = []
    note = POC.put_on_card("card.raw", str(tmp_path), log=lambda t, lvl="info": said.append((lvl, t)), lvl="full")
    assert note.startswith("its settings (80 KB)") and "at least 19456 MB" in note
    assert any(lvl == "warning" and "needs at least 19456 MB" in t for lvl, t in said)


def test_a_project_whose_floor_fits_is_bundled_and_measured(monkeypatch, tmp_path):
    wrote = _card(monkeypatch, free=50 * 10 ** 9)
    monkeypatch.setattr(PB, "size_floor", lambda project, replaced=(): 10 ** 6)
    monkeypatch.setattr(PB, "assemble", _fake_assemble(4096))
    note = POC.put_on_card("card.raw", str(tmp_path), lvl="full")
    assert note.startswith("the project (") and wrote


def test_the_floor_is_never_more_than_the_bundle(tmp_path):
    proj = tmp_path / "proj"
    (proj / "videos").mkdir(parents=True)
    (proj / "sounds").mkdir()
    (proj / "notes.txt").write_text("hello")
    (proj / "data.bin").write_bytes(os.urandom(300000))
    (proj / "copy.bin").write_bytes((proj / "data.bin").read_bytes())       # one piece in the bundle
    (proj / "videos" / "a.mp4").write_bytes(os.urandom(3 * 2 ** 20))
    (proj / "sounds" / "s.wav").write_bytes(b"RIFF" + os.urandom(5000))
    floor = PB.size_floor(str(proj))
    PB.assemble(str(proj), str(tmp_path / "bundle"))
    real = PB.bundle_size(str(tmp_path / "bundle"))
    assert 2 * 2 ** 20 + 300000 <= floor <= real


def test_only_a_fit_bundles_the_project_before_the_build():
    import inspect
    from pinball_decryptor.plugins.stern import pipeline
    src = inspect.getsource(pipeline)
    i = src.index("project_on_card.prepare(")
    assert "fit_requested()" in src[i - 600:i]
