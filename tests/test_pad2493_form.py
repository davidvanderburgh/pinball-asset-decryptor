"""PAD-2493 on the Modes form: the rows for the list, what ends a mode and the lit shots, on every maker with a mode file."""

import importlib
import json
import os

import pytest

from pinball_decryptor.plugins import mode_rules_form as RF, proc_modes

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROWS = ("starts_on", "select_title", "ends_on", "light_shots")


@pytest.mark.parametrize("maker", ["jjp", "spooky", "pb", "bof", "ap", "dp"])
def test_every_maker_has_the_rows_once(maker):
    M = (proc_modes.maker(maker) if maker in proc_modes.MAKERS
         else importlib.import_module("pinball_decryptor.plugins.%s.custom_modes" % maker))
    M = M if hasattr(M, "FORM_GROUPS") else M.SM            # Barrels of Fun shows Spooky's form
    keys = [k for group in M.FORM_GROUPS for k in group[1]]
    for k in ROWS:
        assert keys.count(k) == 1, (maker, k)
    assert "shot_lamp" in M.TITLE_FORM


def test_the_choices_are_what_the_checker_takes():
    for k in ("starts_on", "ends_on"):
        assert RF.CHOICES[k][0][0] == RF.DEFAULTS[k]
        for value, words in RF.CHOICES[k]:
            assert words and value
    for value, _words in RF.CHOICES["ends_on"]:
        assert value.split()[0] in ("drain", "clock", "event")
        assert value.split()[-1] not in ("ball_start", "first_ball", "last_ball")


def test_the_dot_matrix_games_get_their_own_words():
    usual, pinheck = (RF.field("light_shots", {}, pinheck=p)["help"] for p in (False, True))
    assert "you name" in pinheck and pinheck != usual
    assert RF.field("ends_on", {}, pinheck=True)["help"] == RF.HELP["ends_on"]
    assert RF.field("seconds", {"kind": "number"}) == {"kind": "number"}


@pytest.mark.parametrize("name", ["build_linux.sh", "build_macos.sh", "pinball_decryptor.iss"])
def test_the_installers_ship_the_shot_lamps(name):
    with open(os.path.join(REPO, "installer", name), encoding="utf-8") as f:
        assert "mode_ties" in f.read()


@pytest.mark.parametrize("code", ["es", "fr", "de"])
def test_the_rows_are_translated(code):
    with open(os.path.join(REPO, "pinball_decryptor", "webui", "static", "i18n", code + ".json"), encoding="utf-8") as f:
        cat = json.load(f)
    words = [RF.LABELS[k] for k in RF.LABELS] + list(RF.HELP.values()) + list(RF.HELP_PINHECK.values())
    words += [w for c in RF.CHOICES.values() for _v, w in c]
    assert [w for w in words if w not in cat] == []
