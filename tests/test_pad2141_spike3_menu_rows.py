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
    assert src.count("not shared_cfg and not boot_cfg and not practice\n") == 4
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


# --- PAD-2141: BOOT MENU / BOOT MENU TIMER on Spike 3 ------------------------------------------------------------

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(*parts):
    return open(os.path.join(_ROOT, *parts), encoding="utf-8").read()


def test_boot_rows_follow_the_service_menu_ticks(monkeypatch):
    from pinball_decryptor.plugins.stern import boot_flip as BF
    monkeypatch.setattr(SvM, "on_keys", lambda project: {SvM.SHOW_KEY, SvM.TIMER_KEY})
    rows = spike3_menu.boot_rows(None)
    assert [r[0] for r in rows] == [SvM.SHOW_KEY, SvM.TIMER_KEY]
    assert rows[0][3]["onoff"] and rows[0][3]["default"] == BF.SHOW_DEFAULT
    assert rows[1][1] == BF.TIMER_VALUES and rows[1][3]["from_zero"]
    monkeypatch.setattr(SvM, "on_keys", lambda project: set())
    assert spike3_menu.boot_rows(None) == []


def test_boot_cfg_text_names_the_placed_rows():
    class St:
        def __init__(self, key, live, default):
            self.key, self.live, self.default = key, live, default
    text = spike3_menu.boot_cfg_text([St(SvM.SHOW_KEY, 0x123450, 1), St(SvM.TIMER_KEY, 0xfade1008, 15),
                                      St("other", 0x10, 0)])
    assert text == ("boot_show\t0x00123450\t%s\t1\nboot_timer\t0xfade1008\t%s\t15\n" % (SvM.SHOW_KEY, SvM.TIMER_KEY))
    assert spike3_menu.boot_cfg_text([St(SvM.SHOW_KEY, 0, 1)]) == ""      # not placed: no line


def test_the_modes_plan_carries_padmenu_cfg():
    import inspect
    src = inspect.getsource(spike3_modes.plan)
    assert "spike3_menu.boot_cfg_text(_placed)" in src and "result.flip_file" in src
    from pinball_decryptor.plugins.stern import spike3_write
    w = inspect.getsource(spike3_write.write_card)
    assert "spike3_menu.boot_cfg_text(menu.settings)" in w and "boot_cfg=boot_cfg" in w


def test_spike3_padmenu_keeps_the_rows():
    """padmenu.so on Spike 3: the game's rows rebased by its load base, polled from the game's ioctl calls (no node
    bus to watch), and a BACK hold leaves the menu note so a hidden boot menu still shows"""
    src = _src("tools", "spike2_emu", "codeselect", "padmenu.c")
    assert "dl_iterate_phdr" in src and "a += game_base();" in src
    assert "card_poll();" in src
    # a 64-bit game's own rows lie above 0xfade0000 once rebased: shared is the cfg's word, before the rebase (rig)
    assert "r->shared = a >= ROW_SHARED;" in src and "r->addr < ROW_SHARED" not in src
    # the rows' words are checked against the game's load segments: the rig's chroot has no /proc
    assert "seg_cb" in src and "PT_LOAD" in src
    s3run = _src("tools", "spike3_emu", "s3run.sh")
    assert "PAD_S3_PRELOAD_FRONT" in s3run and "PAD_S3_GAME_ENV" in s3run
    assert '": > /data/codeselect.menu 2>/dev/null; sync; exec ${CODESELECT_REBOOT:-reboot}"' in src
    assert '"/games/pad/padmode/padmenu.cfg"' in src and '"/tmp/padmenu.conf"' in src


def test_spike3_peek_screen_waits_for_select():
    src = _src("tools", "spike2_emu", "codeselect", "codeselect.c")
    assert '#define PEEK_EV   EV_SELECT' in src and "Hold SELECT on the coin door for the boot menu" in src


def test_padselect_s3_hands_the_conf_to_the_game():
    src = _src("tools", "spike2_emu", "codeselect", "padselect_s3.sh")
    assert 'MENU_CONF=${PADSELECT_MENU_CONF:-/tmp/padmenu.conf}' in src and 'cp -f "$CONF" "$MENU_CONF"' in src
    rt = _src("tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
    assert 'MSET_BOOT_S3[] = "/tmp/padmenu.conf"' in rt


def test_mks3multi_writes_menu_rows(tmp_path):
    import sys
    sys.path[:0] = [os.path.join(_ROOT, "tools", "bof_emu")]
    try:
        import mkbofmulti
    finally:
        del sys.path[0]
    on = mkbofmulti.render_conf(["a", "b"], ["A", "B"], ["", ""], 0, 15, [], None, None, 80, {}, menu_rows=True)
    off = mkbofmulti.render_conf(["a", "b"], ["A", "B"], ["", ""], 0, 15, [], None, None, 80, {})
    assert "menu_rows=on" in on.splitlines() and "menu_rows" not in off
    assert mkbofmulti.parse_conf(on)["menu_rows"] == "on"
    s3 = _src("tools", "spike3_emu", "mks3multi.py")
    assert '"--menu-rows"' in s3 and '"--no-menu-rows"' in s3 and 'menu_rows=getattr(a, "menu_rows", None)' in s3


def test_the_tab_passes_menu_rows_for_spike3():
    from types import SimpleNamespace
    from pinball_decryptor.webui import multiboot_core as mc
    s3 = SimpleNamespace(key="s3")
    stern = SimpleNamespace(key="stern")
    orig = mc.backend_for
    try:
        mc.backend_for = lambda be: be
        assert mc.s3_menu_rows_args(SimpleNamespace(menu_rows=True), s3) == ["--menu-rows"]
        assert mc.s3_menu_rows_args(SimpleNamespace(menu_rows=False), s3) == ["--no-menu-rows"]
        assert mc.s3_menu_rows_args(SimpleNamespace(menu_rows=True), stern) == []
    finally:
        mc.backend_for = orig


# --- PAD-2141: PRACTICE MODE on Spike 3 (the game's own modes started through its rule table) ------------------------

def _practice(monkeypatch, on, mosts=None):
    _nothing_else(monkeypatch, on=on)
    monkeypatch.setattr(spike3_menu, "history_row_asked", lambda p: False)
    monkeypatch.setattr(spike3_menu, "boot_rows", lambda p: [])
    monkeypatch.setattr(spike3_menu, "practice_refusal", lambda p, raw: "")
    monkeypatch.setattr(SvM, "most_of", lambda p, k: (mosts or {}).get(k))


def test_practice_rows_follow_the_service_menu_ticks(monkeypatch):
    from pinball_decryptor.plugins.stern import mode_select as MSel
    _practice(monkeypatch, [SvM.PSAVE_KEY, SvM.PIDLE_KEY])          # the two rows go only beside PRACTICE MODE
    assert spike3_menu.more_rows("x") == []
    _practice(monkeypatch, [SvM.MSEL_KEY, SvM.PSAVE_KEY, SvM.PIDLE_KEY], {SvM.PSAVE_KEY: 30, SvM.PIDLE_KEY: 60})
    rows = spike3_menu.more_rows("x")
    assert [r[0] for r in rows] == [MS.MODE_SELECT, MS.PRACTICE_SAVE, MS.PRACTICE_IDLE]
    assert rows[0][1] == 2 and rows[0][3]["onoff"] and rows[0][3]["default"] == MSel.MENU_DEFAULT
    assert rows[1][2] == MSel.save_names(30) and rows[1][3]["default"] == MSel.SAVE_DEFAULT
    assert rows[2][1] == MSel.idle_values(60) and rows[2][3]["default"] == MSel.IDLE_DEFAULT


def test_practice_rows_stay_off_a_card_that_cannot_run_them(monkeypatch):
    _practice(monkeypatch, [SvM.MSEL_KEY])
    monkeypatch.setattr(spike3_menu, "practice_refusal", lambda p, raw: "no modes")
    assert spike3_menu.more_rows("x", b"prog") == []
    assert [r[0] for r in spike3_menu.more_rows("x")] == [MS.MODE_SELECT]   # no program: the tab's preview


def test_spike3_rows_start_where_the_owner_set_them(monkeypatch):
    monkeypatch.setattr(SvM, "load", lambda p: {"values": {MS.GAME_HISTORY: 1, MS.PRACTICE_IDLE: 99}})
    rows = [(MS.GAME_HISTORY, 3, ("Off", "On", "Clear"), {"default": 2}), (MS.PRACTICE_IDLE, 13, (), {"default": 4}),
            (MS.VIDEO_MODES, 4, ())]
    out = spike3_menu.owner_defaults("x", rows)
    assert out[0][3]["default"] == 1 and out[1][3]["default"] == 13 and out[2] == rows[2]


def test_practice_rows_say_why_and_what_they_do():
    from pinball_decryptor.plugins.stern import mode_select as MSel
    for key in (MS.MODE_SELECT, MS.PRACTICE_SAVE, MS.PRACTICE_IDLE):
        assert "%s" in spike3_menu._LEFT[key] and key in spike3_menu._DOES
    for h in (MSel.MENU_HELP, MSel.SAVE_HELP, MSel.IDLE_HELP):
        assert len(h) <= 63


def test_the_tab_offers_practice_on_spike3():
    src = _src("pinball_decryptor", "webui", "tabs", "svcmenu.py")
    assert "key in (SM.MSEL_KEY, SM.PSAVE_KEY, SM.PIDLE_KEY) and spike3" not in src
    assert "S3.rows_wanted(project, elf)" in src


_POKEMON = os.path.join(_ROOT, "tools", "spike2_emu", "modes", "sdk", "ports", "spike3", "pokemon_le-0.88.port")


def test_the_pokemon_port_lists_its_modes_by_rule():
    from pinball_decryptor.plugins.stern import game_mode_start as GMS
    modes = GMS.modes(_src(_POKEMON))
    assert len(modes) >= 25 and all(m["route"] == "rule" for m in modes)
    names = {m["label"] for m in modes}
    assert {"Team Rocket Multiball 1", "Battle Coast", "Pokemon Master"} <= names and "Generic" not in names


def test_modeselect_cfg_for_spike3(monkeypatch, tmp_path):
    from pinball_decryptor.plugins.stern import mode_select as MSel, sound_modes as SMo, coop_play as CP
    monkeypatch.setattr(SMo, "flipper_buttons", lambda raw: [23, 24])
    monkeypatch.setattr(CP, "action_button", lambda raw: 77)
    monkeypatch.setattr(MSel, "reset_of", lambda raw: None)
    monkeypatch.setattr(MSel, "save_adj_of", lambda raw: 92)
    said = []
    path, start = spike3_modes._start_menu_files(
        str(tmp_path), str(tmp_path / "w"), {MS.MODE_SELECT: 0x100, MS.PRACTICE_SAVE: 0x200, MS.PRACTICE_IDLE: 0x300},
        {}, _POKEMON, b"\x7fELF", False, False, lambda m, l="info": said.append(m))
    assert start == ""
    text = open(path, encoding="utf-8").read()
    assert text.startswith("row\t0x00000100\n") and "\nleft 23\nright 24\naction 77\n" in text
    assert "\nsave_row 0x00000200\nsave_adj 92\nidle_row 0x00000300\n" in text
    assert "\nmode\trule 10\tTeam Rocket Multiball 1\n" in text and "\nonly\n" not in text
    assert any("are under PRACTICE on the start menu" in m for m in said)
    other = str(tmp_path / "nomodes.port")            # every title's port lists its modes (PAD-2379): one with none
    with open(_POKEMON, encoding="utf-8") as f, open(other, "w", encoding="utf-8") as out:
        out.writelines(ln for ln in f if not ln.startswith("rule "))
    assert spike3_modes._start_menu_files(str(tmp_path), str(tmp_path / "f"), {MS.MODE_SELECT: 1}, {}, other, b"",
                                          True, False, lambda *a: None) == ("", "")


def test_the_spike3_write_carries_practice():
    import inspect
    from pinball_decryptor.plugins.stern import spike3_write
    w = inspect.getsource(spike3_write.write_card)
    assert "menu.live(MS.MODE_SELECT)" in w and "practice=practice" in w
    src = inspect.getsource(spike3_modes.plan)
    assert "result.startmenu_file = _start_menu_files(" in src and "rows_wanted(project, game_raw)" in src


def test_the_runtime_runs_practice_on_64_bit():
    src = _src("tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
    body = src[src.index("static int s3rule_running(unsigned id)\n{"):]
    assert "stock_slot_running" in body[:body.index("\n}\n")]
    call = src[src.index("static int startm_call(const char *route, unsigned n, const char **why)\n{"):]
    call = call[:call.index("\n}\n")]
    assert "s3rule_obj(" in call and "stock_slot_start" in call
    assert "hook_veto_refused_set(" in src and "hook_veto_refused_set" in _src("tools", "spike2_emu", "modes",
                                                                               "sdk", "hook_a64.h")
    assert '"stock_rule_table"' in src


def test_rule_tables_read_off_the_real_programs():
    """spike3_rules finds the rule table, the Start / running slots and the modes the shipped Pokemon ports carry"""
    from pinball_decryptor.plugins.stern import spike3_rules as R
    for name in ("pokemon_le-0.88.game", "pokemon_le-0.88.0.elf"):
        if _PROGS and os.path.isfile(os.path.join(_PROGS, name)):
            raw = open(os.path.join(_PROGS, name), "rb").read()
            break
    else:
        pytest.skip("no Spike 3 program (PAD_S3_PROGRAMS)")
    found = R.read(raw)
    assert (found["table"], found["count"], found["start_slot"], found["running_slot"]) == (0x3222db0, 52, 50, 54)
    port = _src(_POKEMON)
    for line in R.port_lines(found):
        if line.startswith(("rule ", "data ", "value ")):
            assert " ".join(line.split()) in " ".join(port.split()), line
