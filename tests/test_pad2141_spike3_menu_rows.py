"""PAD-2141: the Spike-2-only service-menu rows a Spike 3 card now carries too (GAME HISTORY, VIDEO MODES, the co-op
style rows, CO-OP AWARDS, CHARACTER PICK TIME, PROLONGED COMPETITION), and GAME DIFFICULTY / SAVED PROGRESS on a
card without music modes."""
import os

import pytest

from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import spike3_menu, spike3_modes
from pinball_decryptor.plugins.stern import service_menu as SvM


def _nothing_else(monkeypatch, on=()):
    monkeypatch.setattr(SvM, "on_keys", lambda p: set(on))
    monkeypatch.setattr(spike3_menu, "video_row_asked", lambda p: False)
    monkeypatch.setattr(spike3_menu, "coop_more_rows", lambda p: [])
    monkeypatch.setattr(spike3_menu, "comp_rows", lambda p: [])


def test_game_history_rides_when_ticked(monkeypatch):
    from pinball_decryptor.plugins.stern import game_history as GH
    _nothing_else(monkeypatch, on=[SvM.HISTORY_KEY])
    rows = spike3_menu.more_rows("x")
    assert [r[0] for r in rows] == [MS.GAME_HISTORY]
    assert rows[0][1] == GH.MENU_VALUES and rows[0][3]["default"] == GH.MENU_DEFAULT
    _nothing_else(monkeypatch)
    assert spike3_menu.more_rows("x") == []


def test_video_modes_rides_with_a_video_mode(monkeypatch):
    _nothing_else(monkeypatch)
    monkeypatch.setattr(spike3_menu, "video_row_asked", lambda p: True)
    (row,) = spike3_menu.more_rows("x")
    assert row[0] == MS.VIDEO_MODES and row[3]["from_zero"]


def test_coop_rows_only_when_coop_goes_on(monkeypatch):
    from pinball_decryptor.plugins.stern import coop_play as CP
    monkeypatch.setattr(CP, "load", lambda p: {"on": True})
    monkeypatch.setattr(CP, "alt_rows", lambda p: [(MS.ALT_AVAIL, 4, "help", 4)])
    monkeypatch.setattr(CP, "extra_rows", lambda p: [(MS.COOP_AWARDS, 2, "help", 2, {"onoff": True})])
    monkeypatch.setattr(spike3_modes, "coop_wanted", lambda p: {"x": 1})
    rows = spike3_menu.coop_more_rows("x")
    assert [r[0] for r in rows] == [MS.ALT_AVAIL, MS.COOP_AWARDS]
    assert rows[0][3] == {"default": 4, "help_text": "help", "from_zero": True}
    assert rows[1][3] == {"onoff": True, "default": 2, "help_text": "help"}
    monkeypatch.setattr(spike3_modes, "coop_wanted", lambda p: None)
    assert spike3_menu.coop_more_rows("x") == []


def test_difficulty_reaches_a_card_without_music_modes(monkeypatch):
    """plan() used to drop every row but EDITION and CO-OP PLAY / HANDICAP: GAME DIFFICULTY never reached the card"""
    monkeypatch.setattr(spike3_menu, "editions_wanted", lambda p, log: [])
    monkeypatch.setattr(spike3_menu, "rows_wanted",
                        lambda p: [(MS.EDITION, 2, ["A", "B"]), (MS.DIFFICULTY, 3, ())])

    def boom(reader):
        raise OSError("no card")
    monkeypatch.setattr(spike3_modes, "card_state", boom)
    said = []
    assert spike3_menu.plan("x", None, "w", log=lambda m, l="info": said.append(m)) is None
    assert len(said) == 1 and "no card" in said[0]       # DIFFICULTY's line; EDITION left out (no names)


def test_every_new_row_says_why_and_what_it_does():
    for key in (MS.ALT_AVAIL, MS.ALT_STYLE, MS.ALT_PICK, MS.COOP_AWARDS, MS.COOP_PICK_TIME, MS.PROLONGED_COMP,
                MS.VIDEO_MODES, MS.GAME_HISTORY, MS.SAVED_PROGRESS):
        assert "%s" in spike3_menu._LEFT[key] and key in spike3_menu._DOES


def test_the_help_lines_fit_the_machine():
    from pinball_decryptor.plugins.stern import game_history as GH, video_modes_setting as VMS
    for h in (GH.MENU_HELP, VMS.MENU_HELP):
        assert len(h) <= 63


# ---- PAD-2141 (from PAD-2142): MORE SETTINGS on Spike 3 ---------------------------------------------------------------
_PROGS = os.environ.get("PAD_S3_PROGRAMS", "")


def _program(name):
    path = os.path.join(_PROGS, name)
    if not _PROGS or not os.path.isfile(path):
        pytest.skip("no Spike 3 program (PAD_S3_PROGRAMS)")
    return open(path, "rb").read()


def test_a_64_bit_program_shares_more_settings_when_its_spares_run_out():
    """Pokemon LE 0.88 has three spare settings: four rows go on MORE SETTINGS, with a settings.cfg for the runtime
    read through the 64-byte descriptor's own fields (kind at 0x38)"""
    raw = _program("pokemon_le-0.88.game")
    rows = [(k, n, (), {"default": 1, "help_text": "help", "from_zero": True})
            for k, n in ((MS.ALT_AVAIL, 4), (MS.ALT_STYLE, 3), (MS.ALT_PICK, 2))]
    rows.append((MS.GAME_HISTORY, 3, ("Off", "On", "Clear"), {"default": 2, "help_text": "help"}))
    _out, placed, refused = spike3_menu.grow(raw, rows)
    assert not refused
    by_key = {s.key: s for s in placed}
    assert MS.MORE_SELECT in by_key and MS.MORE_VALUE in by_key
    assert [by_key[k].live for k, *_r in rows] == [MS.SHARED_BASE + 4 * i for i in (1, 2, 3, 4)]
    cfg = MS.shared_cfg_text(placed)
    assert "\nfields\t8\t12\t16\t56\n" in cfg and cfg.count("\noption\t") == 4 and "\nselhelp\t" in cfg


def test_settings_cfg_goes_beside_the_spike3_runtime(monkeypatch, tmp_path):
    """the Write hands the shared rows' table to the modes plan, which carries it as settings.cfg (shared rows alone
    are a reason for a plan)"""
    import inspect
    src = inspect.getsource(spike3_modes.plan)
    assert src.count("not history_setting and not shared_cfg)") == 4
    assert "result.settings_file" in src and "MS.shared_cfg_text(_placed)" in src
    from pinball_decryptor.plugins.stern import spike3_write
    w = inspect.getsource(spike3_write.write_card)
    assert "shared_cfg = MS.shared_cfg_text(menu.settings)" in w and "shared_cfg=shared_cfg" in w


def test_the_runtime_arms_more_settings_on_spike3():
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spike2_emu",
                            "modes", "sdk", "pad_mode_runtime.c"), encoding="utf-8").read()
    assert "#define MSET_DESC_SIZE (PM_A64 ? 64u : 44u)" in src
    assert '"/games/pad/padmode/settings.cfg"' in src
    arm = src[src.index("static void mset_arm(void)"):]
    arm = arm[:arm.index("\n}\n")]
    assert "game_base" in arm and "maps_has(mset_desc, MSET_DESC_SIZE" in arm.replace("(pm_addr)", "")
