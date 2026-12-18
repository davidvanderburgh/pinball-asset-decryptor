"""PAD-1909 (DoomWalrus666): a MODE n LOUDNESS row in the operator menu per music mode the author ticks.

Each row runs -12..+12 dB; the author picks the value it starts at on the Service menu tab. The build adds that default
to the mode's files on top of each file's own loudness offset, and the runtime moves the mode's voices live by what
the operator picks against it (``mgain`` lines in sounds.cfg). Mode 1's row (the reporter's follow-up) covers the Audio
tab's own replacements on the slots the other modes change: the runtime knows them by ``mroom 1`` / ``mreq 1`` lines."""

from tests import stern_cards
import os

import numpy as np
import pytest

from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import music_gain as MG
from pinball_decryptor.plugins.stern import sound_modes as SMo

CARDS = os.environ.get("PAD494_CARDS", r"D:\Pinball\images\Stern\spike2")
LE116 = stern_cards.in_library(CARDS, "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")


# ---- the settings ---------------------------------------------------------------------------
def test_one_row_per_music_mode_mode_1_too():
    assert MS.MUSIC_GAINS == tuple("music_gain_%d" % m for m in range(1, SMo.MAX_MODES + 1))
    assert [MS.gain_mode(k) for k in MS.MUSIC_GAINS] == list(range(1, 9))
    assert MS.gain_mode("music_mode") == 0
    for k in MS.MUSIC_GAINS:
        assert MS.ceiling_of(k, {"signed": True}) == 25
        assert MS.SETTINGS[k][1] == "MODE %d LOUDNESS" % MS.gain_mode(k)


def test_a_signed_row_runs_minus_12_to_plus_12():
    assert MS.low_of({"signed": True}, 25) == -12
    assert MS.low_of({"onoff": True}, 2) == 0
    assert MS.low_of({}, 3) == 1
    assert MG.default_db(13) == 0 and MG.default_db(1) == -12 and MG.default_db(25) == 12


def test_the_help_line_fits_the_machine():
    long_name = "Orchestral With Extra Long Rap Remixes Mode Name"
    for line in (MG.help_line(8), MG.help_line(3, "Stoner Rock"), MG.help_line(2, long_name[:22])):
        assert len(line) <= 63, line
    assert MG.help_line(6, "Stoner  Rock") == "Makes Stoner Rock louder (+) or quieter (-), in dB"
    assert MG.help_line(4) == "Makes music mode 4 louder (+) or quieter (-), in dB"


# ---- which modes get rows, and what the build bakes ------------------------------------------
@pytest.fixture
def project(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import service_menu as SM
    p = str(tmp_path)
    d = SM.load(p)
    d["on"] = ["music_mode", "music_gain_3", "music_gain_5", "music_gain_8"]
    d["values"] = {"music_gain_3": 7, "music_gain_5": 13}
    SM.save(p, d)
    return p


def test_only_ticked_rows_of_modes_the_card_has(project):
    assert MG.rows(project, 6) == [(3, -6), (5, 0)]             # mode 8 is past the card's 6 modes
    assert MG.bake_db(project, 6) == {3: -6}                     # a 0 dB default changes nothing
    assert MG.rows(project, 1) == []
    assert [m for m, _db in MG.rows(project, 4, every=True)] == [1, 2, 3, 4]


def test_cfg_lines_name_the_live_word_and_the_default():
    assert MG.cfg_lines([(3, 0xFADE0004, -6), (5, 0x1234, 0)]) == \
        "mgain\t3\t0xfade0004\t-6\nmgain\t5\t0x00001234\t0\n"


def test_the_mode_default_adds_to_each_files_own_offset():
    from pinball_decryptor.plugins.stern import engine as E
    used = [{"host": 900, "slot": 10, "mode": 3, "db": 2.0},
            {"host": 901, "slot": 11, "mode": 2, "db": 0},
            {"host": 902, "slot": 12, "mode": 3, "db": 11.0}]
    out = E._sm_gains({}, used, {3: -6})
    assert out[900] == E._slot_gain_db(-4.0)                     # +2 file, -6 mode
    assert 901 not in out                                        # mode 2 has no row: as before
    assert out[902] == E._slot_gain_db(5.0)
    assert E._sm_gains({}, used) == E._sm_gains({}, used, {})    # no rows: as before PAD-1909
    clamp = E._sm_gains({}, [{"host": 1, "slot": 1, "mode": 4, "db": 10.0}], {4: 12})
    assert clamp[1] == E._slot_gain_db(min(22.0, E._MATCH_GAIN_DB_MAX))


def test_coop_sounds_follow_no_row():
    assert SMo.gain_mode_of(1) == 1 and SMo.gain_mode_of(5) == 5 and SMo.gain_mode_of(SMo.MAX_MODES + 1) == 0


# ---- the Service menu tab ---------------------------------------------------------------------
def test_the_tab_shows_signed_values():
    from pinball_decryptor.webui.tabs import svcmenu
    labels, default = svcmenu._values_of("music_gain_3", ("music_gain_3", 25, (), {"signed": True, "default": 7}))
    assert labels[0] == "-12" and labels[12] == "0" and labels[-1] == "+12" and len(labels) == 25
    assert labels[default - 1] == "-6"


# ---- the real game program (David's machine) --------------------------------------------------
def test_godzilla_116_shows_the_rows_as_plain_numbers():
    if not os.path.isfile(LE116):
        pytest.skip("no Godzilla LE 1.16 card on this machine")
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    from pinball_decryptor.plugins.stern.explorer import CardImage
    from pinball_decryptor.plugins.stern.mode_tryit import card_title
    game, _version, part = card_title(LE116)
    with CardImage(LE116) as img:
        raw = img.preview(part, "/%s/game" % game, cap=256 << 20)
    t = AdjustmentTable(raw)
    kind = MS.number_kind(t)
    assert kind == 2                                             # GAME ID's: -6 shows as -6 (BUILDING STEPPER STALL's)
    rows = [("music_mode", 6, ["Std", "Orch", "A", "B", "C", "Rock"], {})]
    rows += [(MS.gain_key(m), 25, (), {"signed": True, "default": 7 if m == 3 else 13,
                                        "help_text": MG.help_line(m)}) for m in range(2, 7)]
    settings, _writes, _cat, refused = MS.plan_many(t, rows, share=True)
    assert not refused
    gains = {s.key: s for s in settings if s.key in MS.MUSIC_GAINS}
    assert sorted(gains) == ["music_gain_%d" % m for m in range(2, 7)]
    for s in gains.values():
        assert (s.low, s.values, s.kind) == (-12, 25, kind)
    assert gains["music_gain_3"].default == -6 and gains["music_gain_2"].default == 0


# ---- room to turn up: each file built louder by its clean headroom, taken back off at the default ----------------
def test_room_steps_stop_short_of_the_ceiling_and_the_rows_top():
    assert MG.room_steps(4.23, -12.0, -12) == 11                 # the Godzilla song at -12: 3.73 dB, 11 steps
    assert MG.room_steps(0.0, -6.0, -6) == 0                     # its peaks already at the ceiling: none
    assert MG.room_steps(30.0, 9.0, 0) == 9                      # never past +12 dB in all
    assert MG.room_steps(30.0, -12.0, 10) == 6                   # never more than the row can turn it up
    assert MG.room_steps(30.0, -12.0, -12) == MG.ROOM_MAX_STEPS
    assert MG.room_lines({(6, 2494): 11, (6, 2563): 0, (3, 7): 2}) == "mroom\t3\t7\t2\nmroom\t6\t2494\t11\n"


def test_the_room_adds_to_what_the_file_is_built_at():
    from pinball_decryptor.plugins.stern import engine as E
    used = [{"host": 900, "slot": 10, "mode": 3, "db": 2.0}, {"host": 901, "slot": 11, "mode": 3, "db": 0}]
    out = E._sm_gains({}, used, {3: -6}, {900: 9, 901: 3})
    assert out[900] == pytest.approx(E._slot_gain_db(-4.0) + 3.0)
    assert out[901] == pytest.approx(E._slot_gain_db(-6.0) + 1.0)
    assert E._sm_gains({}, used, {3: -6}, {}) == E._sm_gains({}, used, {3: -6})
    assert E._sm_gains({}, [{"host": 1, "slot": 1, "mode": 4, "db": 11.0}], {}, {1: 9})[1] == E._MATCH_GAIN_DB_MAX


def test_room_goes_by_sound_id_the_smaller_where_two_files_share_one():
    from pinball_decryptor.plugins.stern import engine as E
    used = [{"host": 900, "mode": 6, "mode_sids": [2494, 2563]},
            {"host": 901, "mode": 6, "mode_sids": [2563]},
            {"host": 902, "mode": SMo.INTRO_MODE, "mode_sids": [5]}]  # the co-op intro follows no row
    assert E._room_by_sid(used, {900: 11, 901: 4}) == {(6, 2494): 11, (6, 2563): 4}
    assert E._room_by_sid(used, {900: 11}) == {(6, 2494): 11, (6, 2563): 0}


def test_clean_room_is_the_peak_room_the_level_fit_leaves():
    import numpy as np
    from pinball_decryptor.plugins.stern import engine as E
    rng = E._MONO_RANGE
    t = np.arange(44100 * 4)
    orig = (np.sin(t * 0.05) * rng * 0.5).astype(np.int64)        # the stock sound: a sine at half range
    a = (np.sin(t * 0.05 + 1.0) * rng * 0.25).astype(np.int64)          # the file: same shape, 6 dB down
    # matched to the stock loudness its peak lands at half range: 20*log10(0.97 / 0.5) of room
    assert E._clean_room_db(a, orig, rng, np, 0.0) == pytest.approx(20 * np.log10(E._MATCH_CEILING / 0.5), abs=0.15)
    assert E._clean_room_db(a, orig, rng, np, -6.0) == pytest.approx(20 * np.log10(E._MATCH_CEILING / 0.5) + 6, abs=0.15)
    assert E._clean_room_db(a, orig, rng, np, 8.0) == 0.0         # driven past the ceiling: the limiter's
    assert E._clean_room_db(a, None, rng, np, 0.0) == 0.0         # no reference: peak-normalized, no room


def test_room_only_where_the_port_moves_voices(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.plugins.stern import mode_write as MW
    port = tmp_path / "x.port"
    port.write_text("value sound_channel_request    272\nvalue sound_channel_voices  276\n"
                    "value sound_channel_voice_ptrs  92\nvalue sound_voice_volume        48\n")
    monkeypatch.setattr(MW, "find_port", lambda prof, elf: str(port))
    assert E._port_moves_voices(object(), b"elf")
    port.write_text("value sound_channel_request    272\nvalue sound_channel_voices  276\n")
    assert not E._port_moves_voices(object(), b"elf")
    assert not E._port_moves_voices(None, b"elf")


# ---- Spike 3: the same rows, the default and the room built into the files, the requests named outright ----------
def _wav(path, peak):
    import wave
    import numpy as np
    a = (np.sin(np.arange(44100) * 0.05) * peak).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(a.tobytes())
    return str(path)


def test_spike3_rows_start_at_the_picked_value(monkeypatch):
    from pinball_decryptor.plugins.stern import spike3_music as S3MU, menu_settings as MS
    monkeypatch.setattr(MG, "rows", lambda project, count, every=False: [(3, -6)])

    class _M:
        count = 4

        def menu_names(self):
            return ["Stock", "Rock", "Metal", "Jazz"]
    (key, values, names, opts), = S3MU.gain_rows("p", _M())
    assert key == MS.gain_key(3) and values == MS.GAIN_VALUES and opts["signed"]
    assert opts["default"] == 7 and opts["help_text"] == "Makes Metal louder (+) or quieter (-), in dB"


def test_spike3_room_is_the_files_own_peak_headroom(tmp_path):
    from pinball_decryptor.plugins.stern import spike3_music as S3MU
    w = _wav(tmp_path / "a.wav", 32768 * 0.25)                     # peaks 12 dB down
    assert S3MU.room_of(w, 0.0, 0) == MG.room_steps(20 * np.log10(0.97 / 0.25), 0.0, 0)
    assert S3MU.room_of(w, -6.0, -6) == MG.room_steps(20 * np.log10(0.97 / 0.25) + 6, -6.0, -6)
    assert S3MU.room_of(w, 12.0, 0) == 0                           # already past the ceiling


def test_spike3_cfg_gets_the_rows_and_the_requests(monkeypatch):
    from pinball_decryptor.plugins.stern import spike3_music as S3MU
    monkeypatch.setattr(SMo, "card_record", lambda modes, used: [])

    class _S:
        live = 0x1234

    class _M:
        count = 3
    text = S3MU.cfg_text(_S(), _M(), [(2, b"\x01" * 8, b"\x02" * 8)], [], False,
                         [(2, 0x5678, -6)], {(2, 85): 11, (2, 90): 0})
    assert "mgain\t2\t0x00005678\t-6\n" in text
    assert "mreq\t2\t85\t11\n" in text and "mreq\t2\t90\t0\n" in text
    assert "mgain" not in S3MU.cfg_text(_S(), _M(), [(2, b"\x01" * 8, b"\x02" * 8)], [], False)


def test_spike3_requests_are_those_whose_ids_start_the_mode_file(monkeypatch):
    from pinball_decryptor.plugins.stern import spike3_music as S3MU, spike3_requests as S3R, mode_write as MW
    from pinball_decryptor.plugins.stern import info
    monkeypatch.setattr(MW, "lookup", lambda reader, path: {"size": 0x100, "path": path})
    monkeypatch.setattr(S3R, "song_plays", lambda img, banks: {700: [12, 13], 701: [13], 702: [40],
                                                               (1 << 16) | 5: [SMo_bank(1, 5)]})
    monkeypatch.setattr(S3R, "request_table", lambda prog, frag: [[], [700], [701, 9], [702, 700], [65541]])
    monkeypatch.setattr(S3R, "Program", lambda raw: raw)
    monkeypatch.setattr(info, "container_counts", lambda head: (10, 0))
    import pinball_decryptor.plugins.stern.spike3_modes as S3M

    class _NF:
        def __init__(self, reader, node):
            pass

        def read(self, n):
            return b"\0" * n
    monkeypatch.setattr(S3M, "_NodeFile", _NF)
    used = [{"slot": 12, "mode": 2, "room": 9}, {"slot": 40, "mode": 2, "room": 3},
            {"slot": 13, "mode": 3, "room": 5}, {"slot": 5, "bank": 1, "mode": 2, "room": 6},
            {"slot": 12, "mode": 2, "room": 1, "game": False}]       # a menu sound: no request plays it
    got = S3MU.mode_requests(object(), "games/x", b"elf", used, {2: -6})
    assert got == {(2, 1): 9, (2, 3): 3, (2, 4): 6}                 # request 3 starts both: the smaller room


def SMo_bank(nn, r):
    from pinball_decryptor.plugins.stern import sound_modes
    return sound_modes.bank_slot_key(nn, r)


# ---- MODE 1 LOUDNESS (DoomWalrus666: "Users may choose to populate Mode 1 with replacment audio") --------------
def test_mode_1_row_is_ticked_like_the_others(project):
    from pinball_decryptor.plugins.stern import service_menu as SM
    d = SM.load(project)
    d["on"].append("music_gain_1")
    d["values"]["music_gain_1"] = 17
    SM.save(project, d)
    assert MG.rows(project, 6) == [(1, 4), (3, -6), (5, 0)]
    assert MG.bake_db(project, 6) == {1: 4, 3: -6}
    assert MS.SETTINGS["music_gain_1"][1] == "MODE 1 LOUDNESS" and "music_gain_1" in SM.GAIN_KEYS
    assert SMo.gain_mode_of(1) == 1 and SMo.gain_mode_of(SMo.turn_mode(2)) == 0


def test_mode_1_slots_are_the_replaced_ones_other_modes_change():
    from pinball_decryptor.plugins.stern import engine as E
    used = [{"host": 900, "slot": 10, "mode": 2}, {"host": 901, "slot": 10, "mode": 3},
            {"host": 902, "slot": 11, "mode": 2},                     # its own sound is the game's: not mode 1's
            {"host": 903, "slot": 10, "mode": SMo.turn_mode(2)},      # slot 10's file 2 in turn
            {"host": 904, "slot": 12, "mode": SMo.INTRO_MODE}]        # the co-op intro's carrier: no mode's
    own = E._own_mode_slots(used, {10: "a.wav", 12: "b.wav", 99: "c.wav"})
    assert own == {10}
    got = E._own_mode_entries(used, own)
    assert [(u["host"], u["slot"], u["mode"]) for u in got] == [(10, 10, 1), (903, 10, 1)]


def test_mode_1_files_take_the_rows_default_and_room():
    from pinball_decryptor.plugins.stern import engine as E
    used = [{"host": 900, "slot": 10, "mode": 2, "db": 0.0},
            {"host": 903, "slot": 10, "mode": SMo.turn_mode(2), "db": 1.0}]
    base = E._slot_gain_db(0)
    out = E._sm_gains({10: base + 2.0, 20: base - 1.0}, used, {1: 4}, {10: 6, 903: 3}, own={10})
    assert out[10] == pytest.approx(base + 2.0 + 4 + 2.0)            # its own boost, the default, its room
    assert out[903] == pytest.approx(E._slot_gain_db(1.0 + 4) + 1.0)  # its file in turn: the same row
    assert out[20] == base - 1.0                                      # not a music slot: as it was
    assert 900 not in out                                             # mode 2's file: no row of its own
    plain = E._sm_gains({10: base + 2.0}, used, {1: 4}, {10: 6, 903: 3})
    assert plain[10] == base + 2.0                                    # without *own*: as before
    assert E._sm_gains({}, used, {}, {}, own={10}).get(10) is None    # no default, no room: left alone


def test_mode_1_lines_name_the_slots_sound_ids_even_at_no_room():
    from pinball_decryptor.plugins.stern import engine as E
    used = [{"host": 900, "slot": 10, "mode": 2, "mode_sids": [70, 71], "slot_sids": [70]},
            {"host": 901, "slot": 10, "mode": 3, "mode_sids": [70], "slot_sids": [70]},
            {"host": 903, "slot": 10, "mode": SMo.turn_mode(2)},
            {"host": 902, "slot": 11, "mode": 2, "mode_sids": [80], "slot_sids": [80]}]
    got = E._room_by_sid(used, {10: 9, 903: 4}, {10})
    assert got[(1, 70)] == 4                                          # the slot's files' smaller room
    assert (1, 80) not in got and (1, 71) not in got                  # slot 11 is the game's own; 71 a song body
    assert E._room_by_sid(used, {}, {10})[(1, 70)] == 0
    assert MG.room_lines({(1, 70): 0, (2, 70): 0}) == "mroom\t1\t70\t0\n"


def test_spike3_mode_1_files_are_the_replaced_slots(tmp_path):
    from pinball_decryptor.plugins.stern import spike3_music as S3MU
    from pinball_decryptor.core import staged_originals as SO
    proj = tmp_path / "p"
    (proj / "audio").mkdir(parents=True)
    a = _wav(proj / "audio" / "idx0012 - song.wav", 32768 * 0.25)
    _wav(proj / "audio" / "idx0040 - song.wav", 32768 * 0.25)        # never replaced: no snapshot
    orig = SO._orig_abs(str(proj), "audio/idx0012 - song.wav")
    os.makedirs(os.path.dirname(orig))
    _wav(orig, 32768 * 0.5)
    used = [{"rel": "audio/idx0012 - song.wav", "slot": 12, "mode": 2, "room": 0},
            {"rel": "audio/idx0012 - song.wav", "slot": 12, "mode": 3, "room": 0},
            {"rel": "audio/idx0040 - song.wav", "slot": 40, "mode": 2, "room": 0}]
    got = S3MU.own_entries(str(proj), None, used, {1: -6, 2: 0}, True)
    assert [(u["slot"], u["mode"]) for u in got] == [(12, 1)]
    assert got[0]["room"] == S3MU.room_of(a, -6.0, -6) > 0
    assert S3MU.own_entries(str(proj), None, used, {2: 0}, True) == []
    assert S3MU.own_entries(str(proj), None, used, {1: -6}, False)[0]["room"] == 0
    assert S3MU.own_key(got[0]) == ("audio", None, 12)
    assert S3MU.own_key({"rel": "audio/music_cat02_0003.wav", "slot": 3, "bank": 2}) == ("audio", "music_cat02", 3)


def test_spike3_mode_1_requests_come_from_its_slots(monkeypatch):
    from pinball_decryptor.plugins.stern import spike3_music as S3MU, spike3_requests as S3R, mode_write as MW
    from pinball_decryptor.plugins.stern import info
    import pinball_decryptor.plugins.stern.spike3_modes as S3M
    monkeypatch.setattr(MW, "lookup", lambda reader, path: {"size": 0x100, "path": path})
    monkeypatch.setattr(S3R, "song_plays", lambda img, banks: {700: [12, 13], 702: [40]})
    monkeypatch.setattr(S3R, "request_table", lambda prog, frag: [[], [700], [702]])
    monkeypatch.setattr(S3R, "Program", lambda raw: raw)
    monkeypatch.setattr(info, "container_counts", lambda head: (10, 0))

    class _NF:
        def __init__(self, reader, node):
            pass

        def read(self, n):
            return b"\0" * n
    monkeypatch.setattr(S3M, "_NodeFile", _NF)
    used = [{"slot": 12, "mode": 2, "room": 2}, {"slot": 40, "mode": 2, "room": 0},
            {"slot": 12, "mode": 1, "room": 0}]                       # mode 1's file on slot 12
    assert S3MU.mode_requests(object(), "", b"elf", used, {1: 3, 2: 0}) == {(1, 1): 0, (2, 1): 2, (2, 2): 0}


def test_spike3_write_builds_mode_1_files_at_their_db():
    import inspect
    from pinball_decryptor.plugins.stern import spike3_write as W
    assert "own_db" in inspect.signature(W.plan_sounds).parameters
    src = inspect.getsource(W.write_card) if hasattr(W, "write_card") else inspect.getsource(W)
    assert 'own_db=getattr(mplan, "own_db", None)' in src


def test_runtime_reads_mode_1_lines():
    src = open(os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk",
                            "pad_mode_runtime.c"), encoding="utf-8").read()
    assert "(!n && m != 1)" in src                                    # mroom 1 ... 0 is a line, not a bad one
    assert "m < 1 || m > SNDM_MODES || !a" in src                     # mgain 1 is read
    assert "mode 1's file in a mode with none of its own" in src
