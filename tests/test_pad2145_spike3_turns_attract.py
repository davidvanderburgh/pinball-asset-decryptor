"""PAD-2145: sounds in turn (and at random), the flipper buttons' sounds in attract and the jukebox's gate on Spike 3.

A Spike 3 card's sounds are records of image.bin; the 64-bit runtime swaps the record key the game's lookup asks for.
Files in turn are records appended beside their slot's (``turn`` lines), a music mode's own files in turn are keyed on
that mode's record; the attract files ride a request the game never plays (``attract`` / ``afile`` / ``aquiet``).
Rig proof: docs/plans/pad2145_spike3_sounds.md.
"""
from tests import stern_cards
import os
import re
import struct
import wave

import pytest

from pinball_decryptor.plugins.stern import jukebox as JB
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import sound_modes as SMo
from pinball_decryptor.plugins.stern import spike3_music as S3MU
from pinball_decryptor.plugins.stern import spike3_sounds as S3S
from pinball_decryptor.plugins.stern import spike3_write as W

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
LIBRARY = r"D:\Pinball\images\Stern\spike3"
SPIKE3 = sorted(k for k, p in MP.profiles().items() if getattr(p, "arch", "arm") == "a64")


def _prof(key):
    p = MP.profiles().get(key)
    if p is None:
        pytest.skip("no profile %s" % key)
    return p


# ---- the gates ------------------------------------------------------------------------------------------------
def test_every_spike3_port_is_listed():
    assert len(SPIKE3) >= 11


@pytest.mark.parametrize("key", SPIKE3)
def test_sounds_in_turn_and_attract_are_offered_on_every_spike3_port(key):
    prof = _prof(key)
    assert SMo.title_refusal(prof, turns=True) == ""
    assert SMo.attract_refusal(prof) == ""


def test_ac_dc_rides_the_stereo_sounds_its_modes_use():
    """AC/DC Remastered 0.87 (PAD-2378): every request of one sound named by no other is stereo, so its attract flipper
    sounds and spoken scores ride the five stereo ones a mode's own sounds do."""
    from pinball_decryptor.plugins.stern import accessibility as ACC
    assert ACC.carrier_calls(_prof("ac_dc_remastered_0_87_spike3")) == (324, 332, 423, 355, 385)


@pytest.mark.parametrize("key", SPIKE3)
def test_shots_are_offered_on_every_spike3_port(key):
    """PAD-2379: the port names the game's modes the runtime can tell are running and the switches behind its shots."""
    prof = _prof(key)
    assert SMo.shot_refusal(prof) == ""
    modes = SMo.game_modes(prof)
    assert len(modes) >= 7 and len({n for n, _name in modes}) == len(modes)
    assert all(name.strip() for _n, name in modes)


@pytest.mark.parametrize("key", SPIKE3)
def test_the_jukebox_says_what_it_says_on_spike2(key):
    prof = _prof(key)
    assert JB.title_refusal(prof) == JB.NOT_OFFERED % prof.label


def test_a_spike3_port_without_switch_edges_takes_no_attract_sounds(monkeypatch):
    prof = _prof("star_wars_elg_1_10_spike3")
    real = MP.read_port

    def no_edges(path):
        port = real(path)
        port = dict(port, site={k: v for k, v in port["site"].items() if k != "switch_edge"})
        return port
    monkeypatch.setattr(MP, "read_port", no_edges)
    assert "reads the switches" in SMo.attract_refusal(prof)


def test_the_left_out_lines_name_nothing_of_the_shots(tmp_path, monkeypatch):
    modes = SMo.Modes(turns={"audio/idx0001.wav": ["x.wav"]}, attract=["a.wav"],
                      shots=[{"mode": 1, "switch": 2, "file": "s.wav"}])
    monkeypatch.setattr(SMo, "load", lambda project: modes)
    monkeypatch.setattr(SMo, "project_title", lambda project, probe=True: _prof("star_wars_elg_1_10_spike3"))
    assert S3MU.left_out_lines(str(tmp_path)) == []


def test_wanted_keeps_the_shots_alone(tmp_path, monkeypatch):
    modes = SMo.Modes(shots=[{"mode": 1, "switch": 2, "file": "s.wav"}])
    monkeypatch.setattr(SMo, "load", lambda project: modes)
    monkeypatch.setattr(SMo, "enabled", lambda: True)
    monkeypatch.setattr(SMo, "project_title", lambda project, probe=True: "prof")
    assert S3MU.wanted(str(tmp_path))[0] is modes


def test_wanted_keeps_turns_and_attract_without_music_modes(tmp_path, monkeypatch):
    modes = SMo.Modes(turns={"audio/idx0001.wav": ["x.wav"]})
    monkeypatch.setattr(SMo, "load", lambda project: modes)
    monkeypatch.setattr(SMo, "enabled", lambda: True)
    monkeypatch.setattr(SMo, "project_title", lambda project, probe=True: "prof")
    got, prof = S3MU.wanted(str(tmp_path))
    assert got is modes and prof == "prof" and not got.swaps


# ---- the records ----------------------------------------------------------------------------------------------
class _Rec:
    def __init__(self, flags_lo, param, param2, channels=2):
        self.flags_lo, self.param, self.param2, self.channels = flags_lo, param, param2, channels


class _Img:
    def __init__(self, n):
        self.records = [_Rec(0x44000220, 0x02002060 ^ (1 << (20 + i)), 1000 + i) for i in range(n)]
        self.count = n


def _wav(path, secs=0.2, ch=2):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b"\x01\x00" * ch * int(44100 * secs))
    return str(path)


def _key(rec):
    return struct.pack("<II", rec.flags_lo, rec.param)


@pytest.fixture
def card(monkeypatch):
    img = _Img(8)
    monkeypatch.setattr(W, "project_sound_dirs", lambda reader: [("games/x/image.bin", "node", "audio", None)])
    monkeypatch.setattr(W, "read_container", lambda reader, node: (b"", img))
    monkeypatch.setattr(SMo, "convert", lambda project, rel, m, src, log=None, eq=None: src)
    return img


def test_files_in_turn_are_records_beside_their_slot(tmp_path, card):
    a, b = _wav(tmp_path / "a.wav"), _wav(tmp_path / "b.wav")
    modes = SMo.Modes(turns={"audio/idx0003.wav": [a, b]}, random={"audio/idx0003.wav"})
    prior = W.NewRecord(a, 2, 0x44000220, 0x7, 5)
    lines, randoms, used, news = S3S.turns(str(tmp_path), modes, None, adds={"games/x/image.bin": [prior]})
    stock = _key(card.records[3])
    assert [(k, s) for k, s, _h in lines] == [(2, stock), (3, stock)]
    assert randoms == [stock]
    new = news["games/x/image.bin"]
    assert [nr.key for nr in new] == [h for _k, _s, h in lines]
    keys = {(r.flags_lo, r.param) for r in card.records} | {(prior.flags_lo, prior.param)}
    assert all((nr.flags_lo, nr.param) not in keys for nr in new)
    assert [u["host"] for u in used] == [9, 10]          # after the container's 8 and the build's other record
    assert [u["mode"] for u in used] == [SMo.turn_mode(2), SMo.turn_mode(3)]


def test_a_music_modes_own_files_in_turn_key_on_its_record(tmp_path, card):
    a = _wav(tmp_path / "a.wav")
    stock = _key(card.records[2])
    ours = struct.pack("<II", 0x44000220, 0x1234)
    modes = SMo.Modes(mode_turns={"audio/idx0002.wav": {2: [a], 3: [a]}})
    said = []
    lines, _r, used, _n = S3S.turns(str(tmp_path), modes, None, log=lambda m, k="info": said.append(m),
                                    mswaps=[(2, stock, ours)])
    assert [(k, s) for k, s, _h in lines] == [(2, ours)]
    assert used[0]["mode"] == SMo.mode_turn(2, 2)
    assert any("music mode 3 are left out" in m for m in said)


def test_a_slot_past_the_container_is_said(tmp_path, card):
    said = []
    modes = SMo.Modes(turns={"audio/idx0020.wav": [_wav(tmp_path / "a.wav")]})
    lines, *_ = S3S.turns(str(tmp_path), modes, None, log=lambda m, k="info": said.append(m))
    assert not lines and "only 8 sounds" in said[0]


@pytest.fixture
def carrier(monkeypatch, card):
    from pinball_decryptor.plugins.stern import accessibility as AC
    from pinball_decryptor.plugins.stern import spike3_modes as S3M
    monkeypatch.setattr(S3M, "carrier_view",
                        lambda reader, game_raw: ("games/x/image.bin", card, lambda r: card.records[r % 8]))
    monkeypatch.setattr(AC, "carrier_calls", lambda prof: (13, 14, 15))
    monkeypatch.setattr(SMo, "flipper_buttons", lambda raw: [49, 50])
    monkeypatch.setattr(SMo, "attract_refusal", lambda prof: "")
    return card


def test_attract_files_ride_a_free_carrier(tmp_path, carrier):
    _wav(tmp_path / "audio" / "idx0006.wav")
    _wav(tmp_path / "audio" / "idx0007.wav")
    a = _wav(tmp_path / "a.wav")
    modes = SMo.Modes(attract=[a, a], attract_gap=3)
    plan, used, news = S3S.attract(str(tmp_path), modes, "prof", None, b"", taken_requests=[13])
    assert plan["request"] == 14 and plan["key"] == _key(carrier.records[6])
    assert plan["switches"] == [49, 50] and plan["gap_ms"] == 3000
    assert len(plan["files"]) == 2 and all(ms >= 200 for _k, ms in plan["files"])
    assert plan["quiet"] == news["games/x/image.bin"][-1].key
    assert modes.attract_rel == "audio/idx0006.wav"
    assert [u["host"] for u in used] == [8, 9, 10]


def test_attract_skips_a_carrier_whose_slot_this_build_changes(tmp_path, carrier):
    _wav(tmp_path / "audio" / "idx0005.wav")
    _wav(tmp_path / "audio" / "idx0006.wav")
    modes = SMo.Modes(attract=[_wav(tmp_path / "a.wav")], turns={"audio/idx0005.wav": ["x"]})
    plan, _u, _n = S3S.attract(str(tmp_path), modes, "prof", None, b"")
    assert plan["request"] == 14


def test_attract_says_why_with_no_carrier(tmp_path, carrier):
    said = []
    modes = SMo.Modes(attract=[_wav(tmp_path / "a.wav")])
    plan, used, news = S3S.attract(str(tmp_path), modes, "prof", None, b"",
                                   log=lambda m, k="info": said.append(m))
    assert plan is None and not news and "has no file of sound idx" in said[0]


def _shot(mode, switch, path):
    return {"mode": mode, "switch": switch, "file": path, "mode_name": "Mode %d" % mode, "switch_name": "Orbit",
            "lit": ""}


def test_shot_sounds_ride_their_own_carrier(tmp_path, carrier, monkeypatch):
    """PAD-2379: a card with both rides two requests, and a mode the game has not got is left out with a line."""
    monkeypatch.setattr(SMo, "shot_refusal", lambda prof: "")
    monkeypatch.setattr(SMo, "game_modes", lambda prof: [(3, "Mode 3"), (4, "Mode 4")])
    for n in (5, 6, 7):
        _wav(tmp_path / "audio" / ("idx%04d.wav" % n))
    a = _wav(tmp_path / "a.wav")
    modes = SMo.Modes(shots=[_shot(3, 59, a), _shot(9, 59, a), _shot(4, 60, a)], attract=[a])
    said = []
    plan, used, news = S3S.shots(str(tmp_path), modes, "prof", None, b"", log=lambda m, k="info": said.append(m))
    assert plan["request"] == 13 and plan["key"] == _key(carrier.records[5])
    recs = news["games/x/image.bin"]
    assert [(m, s, k) for m, s, k, _ms, _lit in plan["files"]] == [(3, 59, recs[0].key), (4, 60, recs[1].key)]
    assert recs[0].key != recs[1].key and [u["host"] for u in used] == [8, 9]
    assert any("has no mode 9" in m for m in said)
    att, a_used, _n = S3S.attract(str(tmp_path), modes, "prof", None, b"", taken_requests=[plan["request"]],
                                  adds=news)
    assert att["request"] == 14 and a_used[0]["host"] == 10
    text = S3S.cfg_lines(modes, [], {}, att, used + a_used, True, shots=plan)
    assert "gshot\t13\t" in text.replace(" ", "\t") and text.count("gsfile") == 2


def test_the_cfg_lines_are_the_runtimes_and_the_extracts(tmp_path, card, carrier):
    _wav(tmp_path / "audio" / "idx0005.wav")
    a = _wav(tmp_path / "a.wav")
    modes = SMo.Modes(names=["Std", "Loud"], turns={"audio/idx0001.wav": [a]}, random={"audio/idx0001.wav"},
                      attract=[a])
    lines, rnd, used, news = S3S.turns(str(tmp_path), modes, None)
    att, a_used, _n = S3S.attract(str(tmp_path), modes, "prof", None, b"", adds=news)
    text = S3S.cfg_lines(modes, lines, rnd, att, used + a_used, True)
    kinds = [l.split("\t")[0] for l in text.splitlines()]
    for k in ("only", "turn", "random", "attract", "afile", "aquiet", "#turn", "#random", "#attract"):
        assert k in kinds, k
    assert "#mode" not in kinds and "setting" not in kinds
    rec = SMo.read_card_record(text)
    assert rec["turns"][0]["host"] == 8 and rec["attract"][0]["host"] == 9


# ---- the runtime ----------------------------------------------------------------------------------------------
def test_a_music_modes_record_goes_on_to_the_sounds_in_turn():
    src = open(RUNTIME, encoding="utf-8").read()
    m = re.search(r"if \(msw_live && r\[1\] && msw_lookup\(r\)\) \{[^\n]*\n\s*if \(sndt_live && r\[1\]\) sndt_lookup\(r\);"
                  r"[^\n]*\n\s*return;", src)
    assert m, "msw_lookup's swap is not handed on to sndt_lookup"


# ---- a real program -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["star_wars_elg-1_10_0_spike3.Release.64G.sdcard-secure.raw",
                                  "fallout_le-0_82_0_spike3.Release.64G.sdcard-secure.raw"])
def test_the_flipper_buttons_are_read_off_a_spike3_program(name):
    path = stern_cards.in_library(LIBRARY, name)
    if not os.path.isfile(path):
        pytest.skip("no Spike 3 library card %s" % name)
    from pinball_decryptor.plugins.stern import title_reader as TR
    assert len(SMo.flipper_buttons(TR.game_program(path)[2])) == 2


def test_profile_report_keeps_one_idx_per_folder_apart(tmp_path):
    """Spike 3 cards hold one idx numbering per sound container, so the
    same idx sits in several folders: Profile vs stock lists each one."""
    import csv
    import wave
    import numpy as np
    from pinball_decryptor.core.checksums import md5_file
    from pinball_decryptor.plugins.stern.engine import audio_profile_report

    def write_wav(path, amp):
        t = np.arange(22050) / 44100.0
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(44100)
            w.writeframes(np.asarray(amp * np.sin(2 * np.pi * 500 * t),
                                     np.int16).tobytes())

    lines = []
    for folder, amp in (("sfx", 4000), ("music", 6000)):
        d = tmp_path / "audio" / folder
        d.mkdir(parents=True)
        write_wav(d / "idx0001.wav", amp)
        lines.append("audio/%s/idx0001.wav\t%s"
                     % (folder, md5_file(str(d / "idx0001.wav"))))
    (tmp_path / ".checksums.md5").write_text("\n".join(lines) + "\n",
                                             encoding="utf-8")
    csv_path, n_sounds, n_rep, _ = audio_profile_report(
        str(tmp_path), lambda m, lv="info": None)
    assert n_sounds == 2 and n_rep == 0
    files = sorted(r["file"] for r in
                   csv.DictReader(open(csv_path, encoding="utf-8")))
    assert files == ["audio/music/idx0001.wav", "audio/sfx/idx0001.wav"]
