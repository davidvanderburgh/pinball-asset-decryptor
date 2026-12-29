"""PAD-2685: stock sounds a project leaves out of the game.

The saved mark and every list that carries it, what a build may take out and why it keeps the
rest, the audio two records share, the space the Audio tab promises against what the layout
frees, the silence one short record gives every sound left out, and a project with nothing
marked.  No card: the real D&D LE 1.11 builds and rig runs are the ticket's proof."""

import collections
import json
import os
import random
import sys
import types

import pytest

from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import image_compact as IC
from pinball_decryptor.plugins.stern import unused_sounds as US
from tests.test_pad880_image_compact import _card

Site = collections.namedtuple("Site", "sid payload")


def _mark(folder, rels, **more):
    os.makedirs(str(folder), exist_ok=True)
    with open(os.path.join(str(folder), ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump(dict(more, audio_unused=list(rels)), f)
    return str(folder)


def _key(i):
    return bytes([i + 1]) * 16


def _params(n=6, length=50_000, chan=1):
    return [{"idx": i, "findkey": _key(i), "length": length + i, "chan": chan, "scale": 0,
             "body_off": 4096 + i * 200_000, "shadows": None} for i in range(n)]


def _plan(monkeypatch, params, marks, sites=None, **kw):
    monkeypatch.setattr(E, "_play_key", lambda payload, sid, mask: bytes(payload))
    from pinball_decryptor.plugins.stern.spike2 import emulator
    monkeypatch.setattr(emulator, "bands_of", lambda p: 1)
    if sites is None:
        sites = [Site(100 + p["idx"], p["findkey"]) for p in params]
    return US.plan(params, sites, None, marks, **kw)


# ---------------------------------------------------------------- the mark
def test_the_mark_is_for_image_bin_s_own_sounds_only(tmp_path):
    folder = _mark(tmp_path, ["audio/idx0007.wav", "audio/idx0009 - ROAR.wav", "audio/00m01s200 - idx0012.wav",
                              "audio/music_cat01_0003.wav", "audio/notes.wav"])
    assert US.marked(folder) == {7: "audio/idx0007.wav", 9: "audio/idx0009 - ROAR.wav",
                                 12: "audio/00m01s200 - idx0012.wav"}
    assert not US.can_mark("audio/music_cat01_0003.wav")
    assert US.marked(str(tmp_path / "none")) == {}


def test_every_list_that_carries_a_project_s_sound_settings_has_the_mark():
    from pinball_decryptor.core import (folder_compare, project_bundle, project_carry, project_parts,
                                        project_reset, slot_rename, tab_settings)
    import inspect
    assert US.KEY in slot_rename.LIST_KEYS and US.KEY in project_carry.AUDIO_SLOT_KEYS
    assert US.KEY in project_parts._AUDIO_SET and US.KEY in dict(project_parts._AUDIO_TICKS)
    for mod in (folder_compare, project_bundle, project_reset, tab_settings):
        assert '"%s"' % US.KEY in inspect.getsource(mod), mod.__name__


def test_a_transfer_to_a_new_version_looks_for_the_marked_sounds_too():
    from pinball_decryptor.core import mod_transfer
    assert mod_transfer._loose_sound_settings({"audio_unused": ["audio/idx0007.wav"]}, None) == [
        "audio/idx0007.wav"]


# ---------------------------------------------------------------- what a build takes out
def test_a_marked_sound_comes_out_and_plays_the_silence(monkeypatch):
    p = _plan(monkeypatch, _params(), {1, 3})
    assert p.drop == [1, 3] and p.silent == [1, 3] and p.kept == {} and p.donors == {1: 1}


def test_a_sound_a_mode_plays_stays_and_the_mode_is_named(monkeypatch):
    p = _plan(monkeypatch, _params(), {1, 3}, used={3: "Dragon Hoard"})
    assert p.drop == [1] and p.kept == {3: "Dragon Hoard plays it"}


def test_a_replacement_wins_over_the_mark(monkeypatch):
    p = _plan(monkeypatch, _params(), {1, 3}, replaced={1})
    assert p.drop == [3] and p.kept == {1: US.REPLACED}


def test_a_sound_the_build_cannot_silence_safely_stays(monkeypatch):
    params = _params()
    params[2]["findkey"] = params[4]["findkey"]             # the game cannot tell 2 from 4
    params[3]["shadows"] = 1                                # an earlier build's longer copy
    wide = {101: (b"", [1, None])}                          # 1 named where no build can re-point it
    sites = [Site(100 + p["idx"], p["findkey"]) for p in params if p["idx"] != 1]
    p = _plan(monkeypatch, params, {1, 2, 3, 99}, sites=sites, wide=wide)
    assert p.drop == [] and sorted(p.kept) == [1, 2, 3, 99]


# ---------------------------------------------------------------- the space
def test_audio_shared_with_a_sound_still_in_the_game_stays():
    records, windows, desc_at, md_off, size = _card()
    records[5] = records[3]                                 # 5 is unmarked and plays 3's audio
    windows[5] = windows[3]
    lay = IC.plan_layout(size, md_off, 40, records, {2}, {2: windows[2]}, pinned=[desc_at])
    for i in (3, 5):
        assert IC.translate(lay, records[i][0]) == lay.offsets[i]
        assert IC.translate(lay, sum(records[i]) - 1) == lay.offsets[i] + records[i][1] - 1


@pytest.mark.parametrize("count", [1, 40, 300])
def test_the_space_the_page_promises_is_what_the_layout_frees(count):
    rnd = random.Random(count)
    records, windows, at = {}, {}, 4096
    for i in range(500):
        n = 2 * rnd.randrange(20_000, 400_000)
        records[i] = (at, n)
        windows[i] = [(n // 4, 41), (n // 2, 41)]
        at += n
    dead = set(rnd.sample(range(500), count))
    lay = IC.plan_layout(at + 3040, at + 3000, 40, records, dead, {i: windows[i] for i in dead}, pinned=[at])
    said = US.freed_bytes([records[i][1] for i in dead])
    assert said <= lay.saved                                # never a promise the build cannot keep
    assert lay.saved - said < 0.1 * lay.saved + 400_000


def test_nothing_left_out_frees_nothing():
    assert US.freed_bytes([]) == 0 and US.freed_bytes([100]) == 0


def test_an_emptied_sound_is_told_by_its_table(monkeypatch):
    params = _params()
    assert US.overlaid(params) == set()                     # a stock card
    params[4]["body_off"] = params[1]["body_off"]           # the very same audio is no overlap
    params[4]["length"] = params[1]["length"]
    assert US.overlaid(params) == set()
    params[2]["body_off"] = params[3]["body_off"] + 700
    assert US.overlaid(params) == {2, 3}


# ---------------------------------------------------------------- nothing marked
def test_a_project_with_no_mark_does_nothing_and_says_nothing(tmp_path):
    said = []
    assert E._unused_marks(_mark(tmp_path, []), False, False, {}, lambda *a: said.append(a)) == {}
    assert E._unused_marks(str(tmp_path / "bare"), False, False, {}, lambda *a: said.append(a)) == {}
    assert said == []


def test_a_spike_3_build_says_why_it_keeps_them(tmp_path):
    said = []
    assert E._unused_marks(_mark(tmp_path, ["audio/idx0007.wav"]), True, False, {},
                           lambda m, *a: said.append(m)) == {}
    assert len(said) == 1 and "Spike 3 game has no limit" in said[0]


# ---------------------------------------------------------------- the warning before a build
def test_a_mode_that_plays_a_left_out_sound_is_named(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import mode_write as MW
    folder = _mark(tmp_path, ["audio/idx0007.wav", "audio/idx0009.wav", "audio/idx0011.wav"])
    with open(os.path.join(folder, "sound_requests.tsv"), "w", encoding="utf-8") as f:
        f.write("request\tidx\tsids\tname\talso\n40\t7\t140\tROAR\t\n41\t8\t141\tSLAM\t9\n42\t11\t142\tDING\t\n")
    monkeypatch.setattr(MW, "project_modes", lambda p: [])
    monkeypatch.setattr(MW, "code_mode_list", lambda p: [("hoard", types.SimpleNamespace(name="Dragon Hoard", extra={}))])
    monkeypatch.setattr(US, "modes_ask", lambda *a, **k: US.Asked({41: ["Dragon Hoard"]}, {140: ["Dragon Hoard"]}, []))
    notes = US.conflict_notes(folder)
    assert len(notes) == 1 and notes[0].startswith("Dragon Hoard plays idx0007, idx0009, which you set to leave out")
    monkeypatch.setattr(US, "modes_ask", lambda *a, **k: US.Asked({42: ["the mode runtime"]}, {}, ["Hoard"]))
    notes = US.conflict_notes(folder)
    assert notes[0].startswith("The mode runtime plays idx0011") and notes[1].startswith("Hoard picks sounds")
    assert US.conflict_notes(_mark(tmp_path / "x", [])) == []


def test_the_sounds_a_mode_s_code_asks_for_are_read():
    reqs, sids, roles, odd = US.source_requests(
        "void f(void){ pm_sound(412); /* pm_sound(9); */ pm_callout(0x20); pm_callout_id(\"time_up\"); }")
    assert set(reqs) == {412, 0x20} and "time_up" in roles and not odd
    assert US.source_requests("void f(int i){ pm_sound(tbl[i]); }")[3]


# ---------------------------------------------------------------- the Audio tab
def _menu_item(w, rel, sel=None):
    return next((m for m in w.call("audio.menu", rel, sel) if m.get("action") == "leave_out"), None)


def test_the_audio_tab_leaves_sounds_out(tmp_path):
    from tests.test_webui_audio import _open, _project, _sidecar, _wait
    from tests.webui_harness import web_app
    folder = _project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)
        svc = w.window.service("audio")
        rels = [r for r in sorted(svc._by_rel) if US.can_mark(r)]
        assert len(rels) >= 2 and w.state("audio")["leave_out"] is True and w.state("audio")["left_out"] is None
        assert _wait(w, lambda: all((svc._by_rel[r].duration or 0) > 0 for r in rels))
        assert _menu_item(w, rels[0])["checked"] is False
        w.call("audio.menu_action", "leave_out", rels[0], rels[:2])
        assert _sidecar(folder)["audio_unused"] == rels[:2]
        rows = {r["k"]: r for r in w.state("audio")["rows"]}
        assert rows[rels[0]]["t"] == "out" and rows[rels[0]]["rep"] == "Left out of the game"
        assert w.state("audio")["left_out"]["text"].startswith("2 sounds left out")
        assert _menu_item(w, rels[0], rels[:2])["checked"] is True
        w.call("audio.set_show", "Left out")
        assert [r["k"] for r in w.state("audio")["rows"]] == rels[:2] or \
            {r["k"] for r in w.state("audio")["rows"]} == set(rels[:2])
        w.call("audio.set_show", "All")
        w.call("audio.undo")
        assert "audio_unused" not in _sidecar(folder) and w.state("audio")["left_out"] is None
        w.call("audio.undo", True)
        assert _sidecar(folder)["audio_unused"] == rels[:2]
        w.call("audio.menu_action", "leave_out", rels[0], [rels[0]])
        assert _sidecar(folder)["audio_unused"] == [rels[1]]
        from pinball_decryptor.webui import write_scan
        assert write_scan.left_out_rows(w.window.current_mfr, folder)[0][0] == "1 sound left out of the game"
    # it comes back with the project, and is not offered where no build can do it
    with web_app(tmp_path / "again", mfr="stern", era="spike2") as w:
        _open(w, folder)
        assert w.state("audio")["left_out"]["text"].startswith("1 sound left out")
    with web_app(tmp_path / "s3", mfr="stern", era="spike3") as w:
        _open(w, folder)
        assert w.state("audio")["leave_out"] is False and _menu_item(w, rels[0]) is None
        assert w.state("audio")["left_out"] is None


@pytest.mark.parametrize("channels", (1, 2))
def test_the_silence_gets_no_audible_tone_from_the_encoder(channels):
    """The encoder mixes a 150 Hz hum into a sound it finds too quiet to store: the silent
    recording is just over that level, at a pitch nobody hears, and starts and ends at zero."""
    np = pytest.importorskip("numpy")
    a = np.frombuffer(US.silence_pcm(channels), "<i2").reshape(-1, channels)
    assert len(a) == int(44100 * US.SILENCE_SECONDS)
    peak = int(np.abs(a).max())
    assert E._pathA_seed_peak() <= peak < 2 * E._pathA_seed_peak()
    assert not a[0].any() and not a[-1].any() and (a == a[:, :1]).all()
    s = np.abs(np.fft.rfft(a[:, 0].astype(float)))
    assert np.argmax(s) * 44100 / len(a) == pytest.approx(20, abs=2)


def test_the_silence_is_stored_as_it_is(tmp_path):
    """Matched to a sound's loudness, as any replacement is, its faint tone played as loud as a
    callout on the machine: the build hands it over as the card's own sounds are."""
    import inspect
    import wave
    np = pytest.importorskip("numpy")
    path = str(tmp_path / "s.wav")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(US.silence_pcm(1))

    class Heard(Exception):
        pass

    class Codec:
        def encode_sound(self, p, target, blocks=None):
            raise Heard(int(np.abs(target).max()))
    with pytest.raises(Heard) as got:
        E._encode_mono(None, Codec(), {"idx": 1, "length": 22464, "chan": 1}, path, np, orig=E._AS_IS)
    assert got.value.args[0] == US.SILENCE_PEAK
    assert "_carried[_i] = _card_own[_i] = _w" in inspect.getsource(sys.modules[E.__name__])
