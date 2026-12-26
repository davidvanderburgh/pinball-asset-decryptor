"""PAD-2516 beside PAD-2495: which of the titles this ticket added can have a mode written in code."""
import json
import os

import pytest

from pinball_decryptor.core import padrules
from pinball_decryptor.plugins import mode_code
from pinball_decryptor.plugins.bof import custom_modes as BM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_bon_jovi_modes_are_written_in_gdscript():
    lang = mode_code.lang(BM, "bonjovi-2026.10.01")
    assert lang is not None and lang.ext == ".gd"
    assert "code" in BM.HOWS and "bonjovi" in BM.NO_ROUTE       # it takes code, and its machine still takes no build


@pytest.mark.parametrize("rel", ["tools/cgc_emu/modes/ports/CC117.json", "tools/dp_emu/modes/ports/AAIW.json",
                                 "tools/padvm/s1/ports/transformers_pin-1_0_18.json",
                                 "tools/pedretti_emu/modes/ports/FH2.json"])
def test_rules_in_the_game_program_take_no_code(rel):
    with open(os.path.join(ROOT, *rel.split("/")), encoding="utf-8") as f:
        port = json.load(f)
    assert port["engine"] == "padrules"
    assert "code" in padrules.checked_port(port)["keys_not_here"]
