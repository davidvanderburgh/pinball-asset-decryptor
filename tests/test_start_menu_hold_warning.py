"""Simon (2026-12-20): "For modders using different games warn them clearly that they will be to request on Discord that
this feature is enabled for the game" - a start menu hold under 1 s opens the menu from attract only where the game's
port names the start menu signal (pad_mode_runtime.c fatt_need); elsewhere the Start menu tab warns, with a request."""
import os
from unittest import mock

from pinball_decryptor.plugins.stern import coop_play as CP
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import practice_menu as PMn

HERE = os.path.dirname(os.path.abspath(__file__))
JS = os.path.join(HERE, "..", "pinball_decryptor", "webui", "static", "js", "tabs", "practice_map.js")


def _profile(port):
    return next(p for p in MP.profiles().values() if getattr(p, "port", "") == port)


def test_godzilla_le_has_the_signal(tmp_path):
    with mock.patch.object(CP, "project_title", return_value=_profile("godzilla_le-1.16.port")):
        assert PMn.attract_hold(str(tmp_path), 500) == {}


def test_a_game_without_the_signal_is_named(tmp_path):
    with mock.patch.object(CP, "project_title", return_value=_profile("godzilla_pro-1.16.port")):
        ah = PMn.attract_hold(str(tmp_path), 500)
    assert ah["game"] == "Godzilla Pro 1.16" and ah["port"] == "godzilla_pro-1.16.port"
    assert ah["discord"] == "https://discord.gg/343hTHykka"
    for words in ("Godzilla Pro 1.16", "godzilla_pro", "1.16", "godzilla_pro-1.16.port", "PAD: v"):
        assert words in ah["request"]


def test_one_second_or_more_needs_no_warning(tmp_path):
    with mock.patch.object(CP, "project_title", return_value=_profile("godzilla_pro-1.16.port")):
        assert PMn.attract_hold(str(tmp_path), 1000) == {}
        assert PMn.attract_hold(str(tmp_path), 2000) == {}


def test_no_title_no_warning(tmp_path):
    with mock.patch.object(CP, "project_title", return_value=None):
        assert PMn.attract_hold(str(tmp_path), 500) == {}


def test_the_page_shows_it():
    with open(JS, encoding="utf-8") as f:
        js = f.read()
    assert "<${HoldNotMapped} ah=${m.attract_hold}" in js
    assert 'call("shellx.open_discord")' in js and "Copy request" in js
