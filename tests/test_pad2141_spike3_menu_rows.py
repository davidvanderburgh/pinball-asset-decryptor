"""PAD-2141: the Spike-2-only service-menu rows a Spike 3 card now carries too (GAME HISTORY, VIDEO MODES, the co-op
style rows, CO-OP AWARDS, CHARACTER PICK TIME, PROLONGED COMPETITION), and GAME DIFFICULTY / SAVED PROGRESS on a
card without music modes."""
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
