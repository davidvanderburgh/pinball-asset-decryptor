"""PAD-1909 (DoomWalrus666): a MODE n LOUDNESS row in the operator menu per music mode the author ticks.

Each row runs -12..+12 dB; the author picks the value it starts at on the Service menu tab. The build adds that default
to the mode's files on top of each file's own loudness offset, and the runtime moves the mode's voices live by what
the operator picks against it (``mgain`` lines in sounds.cfg). Mode 1, the card's own sound, has no row."""

import os

import pytest

from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import music_gain as MG
from pinball_decryptor.plugins.stern import sound_modes as SMo

CARDS = os.environ.get("PAD494_CARDS", r"D:\Pinball\images\Stern\spike2")
LE116 = os.path.join(CARDS, "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")


# ---- the settings ---------------------------------------------------------------------------
def test_one_row_per_music_mode_but_the_first():
    assert MS.MUSIC_GAINS == tuple("music_gain_%d" % m for m in range(2, SMo.MAX_MODES + 1))
    assert [MS.gain_mode(k) for k in MS.MUSIC_GAINS] == list(range(2, 9))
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
    assert [m for m, _db in MG.rows(project, 4, every=True)] == [2, 3, 4]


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
    assert SMo.gain_mode_of(1) == 0 and SMo.gain_mode_of(5) == 5 and SMo.gain_mode_of(SMo.MAX_MODES + 1) == 0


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
