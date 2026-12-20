"""PAD-2131: Prolonged Competition (Stern's COMPETITION / UNTIL POWERED OFF) for JJP, Spooky and Pinball Brothers.

title.cfg `competition = on` adds a "Prolonged Competition" row (Off, On; Off by default). On, every game is a
competition game until the machine is switched off: no handicap, no co-op, the score feed's type "competition", and
the game's own competition rules where it has them (JJP's competition_player_select_flag, Pinball Brothers' tournament
flag found by its code shape) or the same random draws each ball (Spooky). Power on puts the row back to Off.
"""
import importlib.util
import os
import random
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HELP = "Fair games for all until it is switched off."


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _src(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


@pytest.fixture(scope="module")
def mj():
    return _load("mkjjpmodes_2131", "tools", "jjp_emu", "mkjjpmodes.py")


@pytest.fixture()
def proc():
    return _load("pad_proc_t2131", "tools", "spooky_emu", "modes", "proc", "padmodes_proc.py")


# ---- the row ----------------------------------------------------------------------------------------------------
def test_the_row(mj):
    assert mj.comp_rows({}) == [] and mj.comp_rows({"competition": "off"}) == []
    (row,) = mj.comp_rows({"competition": "on"})
    assert row["key"] == "comp" and row["label"] == "Prolonged Competition"
    assert row["values"] == ["Off", "On"] and row["default"] == "Off"
    assert row["help"] == HELP + " Off by default." and len(row["help"]) <= 63
    assert len(row["label"]) <= 32
    assert mj.comp_on({"competition": "Yes"}) and not mj.comp_on({"competition": "no"})


def test_the_checker(mj):
    for v in ("on", "off", "yes", "no", ""):
        assert mj.check_value("competition", v) is None, v
    assert mj.check_value("competition", "sometimes")


def test_every_runtime_carries_the_help_word_for_word(mj):
    full = mj.stock_help(mj.COMP_ROW[2], "Off")
    assert '#define CP_HELP "%s"' % mj.COMP_ROW[2] in _src("tools", "jjp_emu", "jjpmodes.c")
    assert 'CP_HELP = "%s"' % full in _src("tools", "spooky_emu", "modes", "proc", "padmodes_proc.py")
    assert 'CpHelp = "%s"' % full in _src("tools", "spooky_emu", "modes", "unity", "PadModes.cs")
    assert 'CP_HELP := "%s"' % full in _src("tools", "spooky_emu", "modes", "godot", "pad_modes.gd")


# ---- JJP -------------------------------------------------------------------------------------------------------
def test_jjp_runtime():
    c = _src("tools", "jjp_emu", "jjpmodes.c")
    assert '"competition_player_select_flag"' in c and '"_Z21competition_is_activev"' in c
    # a competition game has no handicap, plays at Normal and is each player for themselves
    for fn in ("static int hc_level(int p)", "static int df_level(void)"):
        body = c[c.index(fn):c.index(fn) + 200]
        assert "cp_row()" in body, fn
    co = c[c.index("static int co_style(void)"):]
    assert "cp_row()" in co[:200]
    assert "competition: power on - row was On, now %s" in c and "competition: power on - the row is Off" in c
    assert 'snprintf(type, tcap, "competition")' in c
    assert "cp_install();" in c


def test_jjp_service_menu_page(monkeypatch):
    sm = importlib.import_module("pinball_decryptor.plugins.jjp.service_menu")
    monkeypatch.setattr(sm.CM, "read_title", lambda label: {"game": "GunsNRoses", "competition": "on"})
    monkeypatch.setattr(sm.CM, "mode_files", lambda label: [])
    monkeypatch.setattr(sm, "music_rows", lambda label: [])
    monkeypatch.setattr(sm, "uses_saved", lambda label: False)
    got = sm.page("Guns N' Roses")
    (sec,) = [s for s in got["sections"] if s["heading"] == "COMPETITION"]
    assert [r["label"] for r in sec["rows"]] == ["Prolonged Competition"]


# ---- Spooky ----------------------------------------------------------------------------------------------------
def test_spooky_engines():
    sp = _load("mkspkmodes_2131", "tools", "spooky_emu", "modes", "mkspkmodes.py")
    for eng in ("unity", "godot", "proc", "freewpc"):
        assert "competition" not in sp.keys_not_here({"engine": eng}), eng
    assert "competition" in sp.keys_not_here({"engine": "pinheck", "title": "The Jetsons"})
    assert sp._not_here("competition", {"engine": "pinheck"}, "off") is None


def test_proc_power_on_turns_it_off(proc, tmp_path, monkeypatch):
    cfg = tmp_path / "pad_settings.cfg"
    cfg.write_text("competition = on\n")
    proc.LEVELS["path"] = str(cfg)
    saved, said = [], []
    monkeypatch.setattr(proc, "save_levels", lambda *a, **k: saved.append(1))
    monkeypatch.setattr(proc, "log", said.append)
    proc.load_comp({"competition": "on"})
    assert proc.COMP["on"] and proc.COMP["row"] == 0 and saved == [1]
    assert said == ["competition: power on - row was On, now Off"]
    said.clear(); cfg.write_text("competition = off\n")
    proc.load_comp({"competition": "on"})
    assert said == ["competition: power on - the row is Off"]
    said.clear()
    proc.load_comp({})
    assert not proc.COMP["on"] and said == []


def test_proc_power_on_reset_comes_after_saved_progress():
    s = _src("tools", "spooky_emu", "modes", "proc", "padmodes_proc.py")
    assert s.index("    load_saved(title, modes)") < s.index("    load_comp(title)")


def test_proc_reseed(proc):
    proc.COMP["game"] = 0
    assert proc.comp_reseed(2) is None
    proc.COMP["game"] = 1
    assert proc.comp_reseed(2) == 2131002
    a = random.random()
    proc.comp_reseed(2)
    assert random.random() == a


def test_unity_and_godot():
    cs = _src("tools", "spooky_emu", "modes", "unity", "PadModes.cs")
    assert "CpSeed = 2131000" in cs and "Random.InitState(seed)" in cs.replace("UnityEngine.", "")
    assert cs.index("CompBoot") and "\"competition\"" in cs
    gd = _src("tools", "spooky_emu", "modes", "godot", "pad_modes.gd")
    assert "func cp_ball" in gd and "seed(" in gd and '"competition"' in gd


# ---- Pinball Brothers ------------------------------------------------------------------------------------------
def test_pb_lines():
    pb = _load("mkpbmodes_2131", "tools", "pb_modes", "mkpbmodes.py")
    assert pb.comp_lines([{}]) == [] and pb.comp_lines([{"competition": "on"}]) == ["competition 1"]
    assert pb.comp_lines([{}], {"competition": "on"}) == ["competition 1"]
    port = {"switch_ids": {"left_button": 77, "right_button": 78}}
    # the row alone still gives the page its flipper buttons
    assert pb.level_lines([{"competition": "on"}], port) == ["pbuttons 77 78"]


def test_pb_runtime():
    h = _src("tools", "padvm", "pbmodes.h")
    assert "pl_cp_find" in h and "pl_cp_tick" in h
    assert '"competition = %s' in h or "competition = %s" in h
    assert "PROLONGED COMPETITION" in h
    # the flag's code shape: movzx eax, byte [rip+d32]; or [rip+d32], al; ret
    assert re.search(r"0x0f.*0xb6.*0x05", h, re.S)
    assert "PL.cp_game ? \"competition\"" in _src("tools", "padvm", "pb_feed.h")


# ---- the editor ------------------------------------------------------------------------------------------------
def test_editor_key():
    js = _src("pinball_decryptor", "webui", "static", "js", "tabs", "modes_jjp.js")
    assert 'm.kind === "competition"' in js
    for mk in ("jjp", "spooky", "pb"):
        assert '"competition"' in _src("pinball_decryptor", "plugins", mk, "custom_modes.py"), mk


def test_proc_feed_game_type(proc):
    fd = type("F", (), {})()
    fd.challenge, fd.coop, fd.players, fd.comp = None, 1, 2, 1
    assert proc.Feed.game_type(fd) == "competition"
    fd.comp = 0
    assert proc.Feed.game_type(fd) != "competition"
