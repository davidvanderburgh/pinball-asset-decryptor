"""PAD-2169: the Split Flipper Battle's operator-menu rows: on the start menu, rounds, combo phase and abilities."""
import os
import types

from pinball_decryptor.plugins.stern import battle_build as bb
from pinball_decryptor.plugins.stern import engine as en
from pinball_decryptor.plugins.stern import menu_settings as ms
from pinball_decryptor.plugins.stern import mode_write as mw
from pinball_decryptor.plugins.stern import service_menu as sm
from pinball_decryptor.plugins.stern import split_battle as sb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _fn(src, name):
    import re
    m = re.search(r"static void %s\([^;{]*\)\s*\{" % name, src) or re.search(r" %s\([^;{]*\)\s*\{" % name, src)
    i = m.start()                                               # the definition, not a forward declaration
    return src[i:src.index("\n}\n", i)]


def test_rows_fit_the_machine_and_the_menu_tables():
    assert sb.ROW_KEYS == ("battle_menu", "battle_rounds", "battle_trounds", "battle_combo", "battle_power", "battle_allies",
                          "battle_tourney", "battle_simple", "battle_helper")
    for key, (caption, label, cfg, values, default, opts, help_line, tip) in sb.ROWS.items():
        assert len(help_line) <= 63 and caption.isupper() and cfg.endswith(".cfg") and tip
        assert 1 <= default <= values
        assert caption in [v[1] for v in ms.SETTINGS.values()]
    assert all(sb.ROWS[k][5].get("onoff") and sb.ROWS[k][4] == 2 for k in ("battle_menu", "battle_combo", "battle_power",
                                                                              "battle_allies", "battle_tourney", "battle_simple",
                                                                              "battle_helper"))
    assert list(sm.ENGINE_ORDER).index("battle_idle") + 1 == list(sm.ENGINE_ORDER).index("battle_menu")


def test_engine_rows_ask_for_their_values_and_help(tmp_path):
    proj = str(tmp_path)
    d = sb.set_path(dict(sb.defaults("godzilla_le"), on=True, tournament=True), "min_rounds", 1)
    d = sb.set_path(sb.set_path(d, "tour.n_rounds", 6), "tour.min_rounds", 2)
    sb.save(proj, d)
    for key in sb.ROW_KEYS:
        menu = en._BattleRowMenu(key, lambda *a, **k: None, proj)
        k, n, names, extra = menu.wanted()
        spec = sb.row_spec(key, proj)
        assert (k, n, names) == (key, spec[3], ())
        assert extra["default"] == spec[4] and extra["help_text"] == spec[6]
        assert extra.get("onoff", False) == bool(spec[5].get("onoff"))
        assert extra.get("low", 1) == spec[5].get("low", 1)
    # round 23 (DoomWalrus666): "the lowest value should be equal to the Minimum Number of Rounds", up to all of them
    assert sb.row_spec("battle_rounds", proj)[3:5] == (3, 3) and sb.row_spec("battle_rounds", proj)[5]["low"] == 1
    assert sb.row_spec("battle_trounds", proj)[3:5] == (5, 5) and sb.row_spec("battle_trounds", proj)[5]["low"] == 2


def test_rows_follow_the_battle_and_drop_combo_without_combos(tmp_path, monkeypatch):
    proj = str(tmp_path)
    assert en._battle_row_jobs(proj, None) == []                         # no battle: no rows
    sb.save(proj, dict(sb.defaults("godzilla_le"), on=True))
    assert "battle_rounds" not in sb.row_keys_of(proj)      # round 23: nothing to choose while the fewest is all of them
    sb.save(proj, sb.set_path(sb.load(proj, "godzilla_le"), "min_rounds", 1))
    monkeypatch.setattr(bb, "game_and_port", lambda _p: ("godzilla_le", "x.port"))
    rows = ["battle_menu", "battle_rounds", "battle_combo", "battle_power"]
    assert [j.KEY for j in en._battle_row_jobs(proj, None)] == rows       # PAD-2078 round 18: allies, tournament off
    from pinball_decryptor.core import staged_changes
    data = staged_changes.load(proj)
    data[sb.STAGED_KEY]["combo"] = dict(data[sb.STAGED_KEY].get("combo") or {}, on=False)
    staged_changes.save(proj, data)
    assert [j.KEY for j in en._battle_row_jobs(proj, None)] == ["battle_menu", "battle_rounds", "battle_power"]
    data = staged_changes.load(proj)
    data[sb.STAGED_KEY].update(allies_on=True, tournament=True)
    staged_changes.save(proj, data)
    assert [j.KEY for j in en._battle_row_jobs(proj, None)] == ["battle_menu", "battle_rounds", "battle_trounds",
                                                                "battle_power", "battle_allies", "battle_tourney"]
    sb.save(proj, sb.set_path(sb.load(proj, "godzilla_le"), "tour.min_rounds", 2))
    assert [j.KEY for j in en._battle_row_jobs(proj, None)][1:3] == ["battle_rounds", "battle_trounds"]
    data = staged_changes.load(proj)
    data[sb.STAGED_KEY].update(simple_on=True, helper_on=True, helper=["", ""])
    staged_changes.save(proj, data)                       # PAD-2078 round 20: the helper's row needs a message
    assert [j.KEY for j in en._battle_row_jobs(proj, None)][-2:] == ["battle_tourney", "battle_simple"]
    data[sb.STAGED_KEY]["helper"] = ["SHOOT FOR GREEN SHOTS", ""]
    staged_changes.save(proj, data)
    assert [j.KEY for j in en._battle_row_jobs(proj, None)][-2:] == ["battle_simple", "battle_helper"]


def test_the_runtime_keeps_room_for_every_battle_row():
    """pm_cfg_setting remembers a fixed number of files: every battle row beside the others a battle card reads."""
    import re
    c = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"), encoding="utf-8").read()
    assert int(re.search(r"\} cfgset\[(\d+)\]", c).group(1)) >= 2 * len(sb.ROW_KEYS)


def test_write_puts_a_cfg_per_row_and_the_installer_takes_them(tmp_path):
    result = types.SimpleNamespace(lines=[])
    mw.battle_rows_into(result, str(tmp_path), {"battle_menu": 0x1234, "battle_rounds": 0x1238, "battle_power": 0})
    names = sorted(os.path.basename(p) for p in result.battlerow_files)
    assert names == ["battlemenu.cfg", "battlerounds.cfg"]               # no place, no file
    assert "setting 0x1238" in open(os.path.join(str(tmp_path), "battlerounds.cfg")).read()
    inst = open(os.path.join(ROOT, "tools", "spike2_emu", "mode_install.py"), encoding="utf-8").read()
    for cfg in ("battlemenu.cfg", "battlerounds.cfg", "battletrounds.cfg", "battlecombo.cfg", "battlepower.cfg", "battleallies.cfg",
                "battletourney.cfg", "battlesimple.cfg", "battlehelper.cfg"):
        assert '"%s"' % cfg in inst
    for sh in ("cardmodes.sh", "tryit.sh"):
        assert '"$DUMP"/battle[amrcpths]*.cfg' in open(os.path.join(ROOT, "tools", "spike2_emu", "modes", sh),
                                                   encoding="utf-8").read()


def test_runtime_reads_the_rows():
    src = open(bb.source_file(), encoding="utf-8").read()
    fight = _fn(src, "begin_fight")
    assert 'pm_cfg_setting(b.tourney ? "battletrounds.cfg" : "battlerounds.cfg", (int)cfg.n_rounds)' in src and 'pm_cfg_setting("battlepower.cfg", 1)' in fight
    assert 'pm_cfg_setting("battlecombo.cfg", 1)' in fight
    end = _fn(src, "round_end")
    assert "b.round + 1u >= b.nrounds" in end and "b.round + 1u == b.nrounds && b.combo" in _fn(src, "round_next")
    assert "if (!b.powers" in _fn(src, "power_up")
    menu = _fn(src, "menu_sync")
    assert 'pm_cfg_setting("battlemenu.cfg", 1)' in menu
    assert "pm_challenge_release(" in menu and "battle_add()" in menu and "pm_challenge_add(" in src[src.index("static int battle_add("):][:400] and "pm_challenge_hold_serve(" in menu
    assert "menu_sync()" in _fn(src, "on_tick")


def test_service_menu_tab_lists_the_rows():
    from pinball_decryptor.webui.tabs import svcmenu
    keys = [s[0] for s in svcmenu.SETTINGS]
    assert keys.index("battle_idle") < keys.index("battle_menu") < keys.index("battle_power")
    flat = repr(sm.DEFAULT_FOLDERS)
    assert "Split Flipper Battle" in flat and "battle_rounds" in flat


def test_drawn_cards_carry_no_ability_and_the_battle_writes_it_only_with_abilities_on():
    from PIL import ImageChops
    f = {"name": "KINGOJI", "sub": "King Kong vs. Godzilla", "color": "#22aa55",
         "ability": {"name": "TAIL SWEEP", "kind": "freeze", "value": 5}}
    g = dict(f, ability=dict(f["ability"], name="SOMETHING ELSE"))
    face = bb._font(bb.FONT_PX)[0]
    assert ImageChops.difference(bb.placeholder(f, face), bb.placeholder(g, face)).getbbox() is None
    port = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "ports", "godzilla_le-1.16.port"),
                encoding="utf-8").read()
    cfg = sb.defaults("godzilla_le", port)
    cfg["fighters"][0][1]["picture"] = "assets/own.png"
    text = sb.cfg_text(cfg, bb.shot_masks(port))
    drawn = [x for x in text.splitlines() if x.startswith("drawn ")]
    assert "drawn 1 1" in drawn and "drawn 1 2" not in drawn and "drawn 2 1" in drawn
    src = open(bb.source_file(), encoding="utf-8").read()
    ca = _fn(src, "card_ability")
    assert "!b.powers" in ca and "drawn_f[side][i]" in ca
    assert "card_ability(side, i," in _fn(src, "portrait") and "card_ability(s, i," in _fn(src, "body")
