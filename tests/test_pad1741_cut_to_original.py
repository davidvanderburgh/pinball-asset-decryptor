"""PAD-1741: the Audio tab's "Cut to the original's length" box.

A Stern Spike 2 / 3 build plays every replacement at its own length (PAD-843).  With the box
ticked (``"audio_cut"`` in the project's ``.staged_changes.json``) a longer replacement is cut
to the length of the sound it replaces, and so is a music mode's file; a replacement of a song
the game plays in parts is cut to the whole song's length."""

import json
import os
import wave

import pytest

from pinball_decryptor.plugins.stern import engine
from tests.test_stern_audio_grow import (                           # noqa: E402
    _CardReader, _capture, _edits, _grow_card, _params, _run, _said, _wav, IMG_PATH)


def _tick(folder, on=True):
    with open(os.path.join(str(folder), ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"audio_cut": True} if on else {}, f)


def test_the_box_is_read_off_the_project(tmp_path):
    assert engine._cut_to_original(str(tmp_path)) is False
    assert engine._cut_to_original("") is False
    _tick(tmp_path)
    assert engine._cut_to_original(str(tmp_path)) is True
    _tick(tmp_path, on=False)
    assert engine._cut_to_original(str(tmp_path)) is False


@pytest.fixture
def _grow_on(monkeypatch):
    monkeypatch.setenv("PAD_STERN_AUDIO_GROW", "1")


def test_a_longer_replacement_is_cut_in_place_when_ticked(monkeypatch, tmp_path, _grow_on):
    params = _params(4)
    _reader, staged = _grow_card(monkeypatch, tmp_path, params)
    assets, _w = _edits(tmp_path, 2.0)
    _tick(assets)
    msgs, log = _capture()
    writes, counts, plan, _m, _v = _run(monkeypatch, assets, params, params[0]["body_off"], log)
    # the bank is not grown: the 2 s clip goes over its 1 s sound in place
    assert "path" not in staged, "the bank must not have been staged"
    assert plan is None or not [r for r, _s in plan["jobs"] if r == IMG_PATH.lstrip("/")]
    img_lo = _CardReader.IMG_DISK
    assert [d for d, _b in writes if img_lo <= d < img_lo + 0x40000]
    assert counts[0] == 1
    cut = _said(msgs, "are trimmed to fit")
    assert len(cut) == 1 and "Cut to the original's length" in cut[0]
    assert "idx 0 (2.00 s cut to 1.00 s)" in cut[0]
    # the user asked for it: a note, not a warning
    assert [lvl for lvl, m in msgs if m == cut[0]] == ["info"]


def test_unticked_the_replacement_still_grows(monkeypatch, tmp_path, _grow_on):
    params = _params(4)
    grown = [dict(p) for p in params]
    grown[0].update(body_off=0x40000, length=2 * 44100 + 16, grown=True, shadows=4)
    _reader, staged = _grow_card(monkeypatch, tmp_path, params, grown_rows=grown)
    assets, _w = _edits(tmp_path, 2.0)
    _tick(assets, on=False)
    msgs, log = _capture()
    _run(monkeypatch, assets, params, 0x40000, log)
    assert "path" in staged
    assert not _said(msgs, "are trimmed to fit")


def _frames(path):
    with wave.open(str(path), "rb") as r:
        return r.getnframes()


def test_a_song_in_parts_keeps_the_whole_song_and_no_more(tmp_path):
    """A replaced song that plays in place of the whole song (PAD-1542) is cut to that song's
    length, into the build's work folder: never a copy beside the project's own sound."""
    assets = tmp_path / "assets"
    work = tmp_path / "work"
    work.mkdir()
    (assets / "audio").mkdir(parents=True)
    _wav(assets / "audio" / "idx0001.wav", 5.0)
    _wav(assets / "audio" / "idx0002.wav", 2.5)
    _wav(assets / "audio" / "idx0003.wav", 1.5)
    edits = {1: "audio/idx0001.wav", 2: "audio/idx0002.wav", 3: "audio/idx0003.wav"}
    grows = {1: (44100, 5 * 44100),         # a song of 3 s in all: cut to 3 s
             2: (44100, 110250),            # a song of 3 s: 2.5 s kept whole
             3: (44100, 66150)}             # no song: cut to its own sound's 1 s
    msgs, log = _capture()
    kept = engine._cut_audio_edits(grows, {1: 3 * 44100, 2: 3 * 44100}, edits, str(assets),
                                   str(work), log)
    assert kept == {1: (44100, 3 * 44100), 2: (44100, 110250)}
    assert os.path.dirname(edits[1]) == str(work) and _frames(edits[1]) == 3 * 44100
    assert edits[2] == "audio/idx0002.wav" and edits[3] == "audio/idx0003.wav"
    assert sorted(os.listdir(assets / "audio")) == ["idx0001.wav", "idx0002.wav", "idx0003.wav"]
    assert _said(msgs, "cut to the whole song's 3.00 s")
    cut = _said(msgs, "are trimmed to fit")
    assert len(cut) == 1 and "idx 3 (1.50 s cut to 1.00 s)" in cut[0] and "idx 1 " not in cut[0]


def test_whole_songs_reports_each_song_s_length(monkeypatch, tmp_path):
    """_whole_songs hands back the whole song's length each replaced record now plays for."""
    params = [{"idx": i, "length": n} for i, n in ((0, 30000), (1, 44100 * 40), (2, 44100 * 5))]
    img = tmp_path / "image.bin"
    img.write_bytes(b"\x00" * 64)
    wide = {7: (b"", [0, 1, 2])}
    monkeypatch.setattr(engine, "_desc_key_mask", lambda p, s: 0)
    monkeypatch.setattr(engine, "_wide_descriptors_once",
                        lambda *a: wide if not img.read_bytes()[0] else {7: (b"", [1])})
    monkeypatch.setattr(engine, "_whole_song_writes", lambda *a: ({0: b"\x01"}, {}))
    from pinball_decryptor.plugins.stern import bank_build as BB
    monkeypatch.setattr(BB, "never_played", lambda *a: set())
    monkeypatch.setattr(BB, "stock_slots", lambda *a: set())
    monkeypatch.setattr(BB, "request_list_slots", lambda *a: [])
    gr = tmp_path / "gr"
    gr.write_bytes(b"\x7fELF")
    rooms = {}
    msgs, log = _capture()
    writes = engine._whole_songs(str(gr), str(img), params, ["site"], {1: "audio/idx0001.wav"},
                                 log, rooms=rooms)
    assert writes == {0: b"\x01"}
    from pinball_decryptor.plugins.stern.spike2.emulator import emitted_length
    assert rooms == {1: sum(emitted_length(n) for n in (30000, 44100 * 40, 44100 * 5))}


def test_mode_files_are_cut_with_the_box_s_reason(tmp_path, monkeypatch):
    """A music mode's file: the engine hands _sound_modes_grow longer_ok=False and the box's
    reason when ticked, which cuts it to its slot's length and says why."""
    from tests.test_pad494_sound_modes import BOC, SMo, _p
    from tests.test_pad494_sound_modes import _wav as _mwav
    from pinball_decryptor.plugins.stern.spike2.emulator import BLOCK
    made = {src: _mwav(tmp_path / ("conv_" + src), secs)
            for src, secs in {"a.wav": 2.0, "b.wav": 0.5}.items()}
    monkeypatch.setattr(SMo, "convert", lambda project, rel, mode, src, log=None, eq=None: made[src])
    params = [_p(2095, 44100 + BLOCK)] + [_p(i, 3 * 44100 + BLOCK) for i in (10, 11, 12)]
    m = SMo.clean({"slots": {BOC: {"2": "a.wav", "3": "b.wav"}}})
    logs = []
    edits, grows, used = engine._sound_modes_grow(
        str(tmp_path), params, {}, {}, m, lambda t, lvl="info": logs.append(t),
        longer_ok=False, longer_why=engine._CUT_WHY)
    assert {u["mode"]: u["frames"] for u in used} == {2: 44100, 3: 22050}
    assert any("cut to its slot's" in t and "Cut to the original's length" in t for t in logs)


# ---------------------------------------------------------------- Spike 3
def test_spike3_longer_sound_is_cut_in_place_when_ticked(tmp_path):
    from tests.test_spike3_write import _Reader, _container_bytes, _project, _wav as _s3wav
    from pinball_decryptor.plugins.stern import spike3_write as W
    from pinball_decryptor.core.checksums import read_checksums
    cont = _container_bytes(tmp_path)
    r = _Reader({"/pk/image.bin": cont}, "/pk/image.bin")
    proj = _project(tmp_path, r, cont)
    _s3wav(proj / "audio" / "idx0001.wav", 80, 2, 3000)       # 50 -> 80 frames
    _tick(proj)
    msgs, log = _capture()
    p, = W.plan_sounds(r, str(proj), read_checksums(str(proj)), str(tmp_path), log)
    assert p.grown == [] and not p.staged
    assert p.n_fit == 1 and len(p.inplace) == 1
    assert len(p.inplace[0][1]) == 50 * 2 * 2                 # the record's 50 stereo frames
    cut = _said(msgs, "are cut to it")
    assert len(cut) == 1 and "Cut to the original's length" in cut[0]


# ---------------------------------------------------------------- the Audio tab
def test_the_audio_tab_box(tmp_path):
    from tests.test_webui_audio import _open, _project, _sidecar
    from tests.webui_harness import web_app
    folder = _project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)
        s = w.state("audio")
        assert s["cut_visible"] is True and s["cut"] is False
        svc = w.window.service("audio")
        rel = sorted(svc._by_rel)[0]
        from tests.test_webui_audio import _wait
        assert _wait(w, lambda: (svc._by_rel[rel].duration or 0) > 0)
        slot = svc._by_rel[rel].duration
        # unticked: the preview shows the bank growing, no cut
        assert svc._compute_preview_limit(rel, slot + 5) is None
        assert svc._preview_grow_from(rel, slot + 5) == slot
        assert "audio_cut" not in _sidecar(folder)
        assert w.call("audio.set_cut", True) is True
        assert w.state("audio")["cut"] is True
        assert _sidecar(folder)["audio_cut"] is True
        assert svc._compute_preview_limit(rel, slot + 5) == slot
        assert svc._preview_grow_from(rel, slot + 5) is None
        assert svc._compute_preview_limit(rel, slot) is None      # not longer: nothing to cut
        assert w.call("audio.set_cut", False) is True
        assert "audio_cut" not in _sidecar(folder)
        w.call("audio.set_cut", True)
    # the box comes back ticked with the project
    with web_app(tmp_path / "again", mfr="stern", era="spike2") as w:
        _open(w, folder)
        assert w.state("audio")["cut"] is True
    # PAD-2161: JJP grows too, so it offers the box; SAM's fixed-size image
    # can't, so there every longer sound is fitted and there is no box
    with web_app(tmp_path / "jjp", mfr="jjp") as w:
        _open(w, folder)
        assert w.state("audio")["cut_visible"] is True
    with web_app(tmp_path / "sam", mfr="stern", era="sam") as w:
        _open(w, folder)
        assert w.state("audio")["cut_visible"] is False
        assert w.call("audio.set_cut", True) is False


# ---------------------------------------------------------------- one replacement at a time
def _tick_rels(folder, rels):
    with open(os.path.join(str(folder), ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"audio_cut_rels": list(rels)}, f)


def test_the_one_at_a_time_list_is_read_off_the_project(tmp_path):
    assert engine._cut_rels(str(tmp_path)) == set()
    _tick_rels(tmp_path, ["audio/idx0001.wav", "audio\\idx0002.wav"])
    assert engine._cut_rels(str(tmp_path)) == {"audio/idx0001.wav", "audio/idx0002.wav"}
    edits = {1: "audio/idx0001.wav", 2: os.path.join(str(tmp_path), "audio", "idx0002.wav"),
             3: "audio/idx0003.wav"}
    assert engine._cut_idxs(str(tmp_path), edits) == {1, 2}
    assert engine._cut_to_original(str(tmp_path)) is False


def test_a_replacement_ticked_on_its_own_is_cut_in_place(monkeypatch, tmp_path, _grow_on):
    params = _params(4)
    _reader, staged = _grow_card(monkeypatch, tmp_path, params)
    assets, _w = _edits(tmp_path, 2.0)
    _tick_rels(assets, ["audio/idx0000.wav"])
    msgs, log = _capture()
    _writes, counts, _plan, _m, _v = _run(monkeypatch, assets, params, params[0]["body_off"], log)
    assert "path" not in staged and counts[0] == 1
    cut = _said(msgs, "are trimmed to fit")
    assert len(cut) == 1 and "is ticked for it on the Audio tab" in cut[0]
    assert "idx 0 (2.00 s cut to 1.00 s)" in cut[0]


def test_a_replacement_not_on_the_list_still_grows(monkeypatch, tmp_path, _grow_on):
    params = _params(4)
    grown = [dict(p) for p in params]
    grown[0].update(body_off=0x40000, length=2 * 44100 + 16, grown=True, shadows=4)
    _reader, staged = _grow_card(monkeypatch, tmp_path, params, grown_rows=grown)
    assets, _w = _edits(tmp_path, 2.0)
    _tick_rels(assets, ["audio/idx0001.wav"])
    msgs, log = _capture()
    _run(monkeypatch, assets, params, 0x40000, log)
    assert "path" in staged
    assert not _said(msgs, "are trimmed to fit")


def test_a_slot_ticked_on_its_own_has_its_mode_files_cut(tmp_path, monkeypatch):
    from tests.test_pad494_sound_modes import BOC, SMo, _p
    from tests.test_pad494_sound_modes import _wav as _mwav
    from pinball_decryptor.plugins.stern.spike2.emulator import BLOCK
    made = {src: _mwav(tmp_path / ("conv_" + src), secs)
            for src, secs in {"a.wav": 2.0, "b.wav": 0.5}.items()}
    monkeypatch.setattr(SMo, "convert", lambda project, rel, mode, src, log=None, **k: made[src])
    params = [_p(2095, 44100 + BLOCK)] + [_p(i, 3 * 44100 + BLOCK) for i in (10, 11, 12)]
    for cut_rels, want in (((), 88200), ({BOC}, 44100)):
        m = SMo.clean({"slots": {BOC: {"2": "a.wav", "3": "b.wav"}}})
        logs = []
        _e, _g, used = engine._sound_modes_grow(
            str(tmp_path), params, {}, {}, m, lambda t, lvl="info": logs.append(t),
            longer_ok=True, cut_rels=cut_rels)
        assert {u["mode"]: u["frames"] for u in used}[2] == want
        assert any("is ticked for it on the Audio tab" in t for t in logs) == bool(cut_rels)


def test_spike3_sound_ticked_on_its_own_is_cut_in_place(tmp_path):
    from tests.test_spike3_write import _Reader, _container_bytes, _project, _wav as _s3wav
    from pinball_decryptor.plugins.stern import spike3_write as W
    from pinball_decryptor.core.checksums import read_checksums
    cont = _container_bytes(tmp_path)
    r = _Reader({"/pk/image.bin": cont}, "/pk/image.bin")
    proj = _project(tmp_path, r, cont)
    _s3wav(proj / "audio" / "idx0001.wav", 80, 2, 3000)       # 50 -> 80 frames
    _tick_rels(proj, ["audio/idx0001.wav"])
    msgs, log = _capture()
    p, = W.plan_sounds(r, str(proj), read_checksums(str(proj)), str(tmp_path), log)
    assert p.grown == [] and len(p.inplace) == 1 and len(p.inplace[0][1]) == 50 * 2 * 2
    cut = _said(msgs, "are cut to it")
    assert len(cut) == 1 and "is ticked for it on the Audio tab" in cut[0]


def test_the_audio_tab_right_click_tick(tmp_path):
    from tests.test_webui_audio import _open, _project, _sidecar, _wait
    from tests.webui_harness import web_app
    folder = _project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)
        svc = w.window.service("audio")
        a, b = sorted(svc._by_rel)[:2]
        assert _wait(w, lambda: (svc._by_rel[a].duration or 0) > 0)
        slot = svc._by_rel[a].duration

        def item(rel, sel=None):
            got = [i for i in w.call("audio.menu", rel, sel) if i.get("action") == "cut_one"]
            return got[0] if got else None

        assert item(a)["checked"] is False and not item(a)["disabled"]
        assert svc._compute_preview_limit(a, slot + 5) is None
        assert w.call("audio.menu_action", "cut_one", a) is True
        assert _sidecar(folder)["audio_cut_rels"] == [a]
        assert item(a)["checked"] is True and item(b)["checked"] is False
        rows = {r["k"]: r for r in w.state("audio")["rows"]}
        assert rows[a].get("cut") is True and not rows[b].get("cut")
        assert svc._compute_preview_limit(a, slot + 5) == slot
        assert svc._preview_grow_from(a, slot + 5) is None
        assert svc._compute_preview_limit(b, slot + 5) is None
        # a selection follows the row clicked: b unticked, so both are ticked
        assert item(b, [a, b])["checked"] is False
        assert w.call("audio.menu_action", "cut_one", b, [a, b]) is True
        assert sorted(_sidecar(folder)["audio_cut_rels"]) == sorted([a, b])
        # the tab's box cuts every one: the tick is shown ticked and greyed
        w.call("audio.set_cut", True)
        assert item(b)["checked"] is True and item(b)["disabled"] is True
        assert w.call("audio.menu_action", "cut_one", b) is False
        w.call("audio.set_cut", False)
        assert w.call("audio.menu_action", "cut_one", a, [a, b]) is True
        assert "audio_cut_rels" not in _sidecar(folder)
        w.call("audio.menu_action", "cut_one", a)
    with web_app(tmp_path / "again", mfr="stern", era="spike2") as w:
        _open(w, folder)
        assert w.window.service("audio")._cut_rels == [a]
