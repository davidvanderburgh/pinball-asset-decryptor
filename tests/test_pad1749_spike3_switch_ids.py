"""PAD-1749: Spike 3 switch ids skip the records the game does not number.

A Spike 3 device-table switch record whose flag half-word has 0x0004 without 0x0040 (0x0005: jumpers, a diverter's
"reflex" switches, a motor's "stopped virtual") takes no id.  Transformers LE 0.96 lists its three jumpers before
every playfield switch, so before this every id read 3 high - its flipper buttons were 56/55 and the attract flipper
code (PAD-1746) never heard a press; on the rig 53/52 enter it and Action 26 ends it.
"""
import os

import pytest

from pinball_decryptor.plugins.stern import portswitch as PS


def _fake(monkeypatch, recs):
    from pinball_decryptor.plugins.stern import screen_time
    monkeypatch.setattr(screen_time, "_Elf64", lambda b: object())
    monkeypatch.setattr(PS, "_device_records_a64", lambda e, flags=False: recs)


def test_jumpers_before_the_playfield_take_no_id(monkeypatch):
    _fake(monkeypatch, [("JUMPER 1", 1, 0, 1, 0x0005), ("JUMPER 2", 1, 1, 1, 0x0005),
                        ("TROUGH 1", 1, 2, 1, 0x0001), ("A COIL", 2, 0, 2, 0x0001),
                        ("LEFT FLIPPER BUTTON", 1, 3, 1, 0x0001), ("MOTOR STOPPED VIRTUAL", 1, 4, 1, 0x0005),
                        ("QR SCANNER", 1, 5, 1, 0x0045), ("ACTION BUTTON", 1, 6, 1, 0x0001)])
    assert PS.switches_a64(b"x") == [{"id": 1, "name": "TROUGH 1"}, {"id": 2, "name": "LEFT FLIPPER BUTTON"},
                                     {"id": 3, "name": "QR SCANNER"}, {"id": 4, "name": "ACTION BUTTON"}]


def _program(key):
    d = os.environ.get("PAD_S3_PROGRAMS", "")
    p = os.path.join(d, key + ".game")
    if not d or not os.path.isfile(p):
        pytest.skip("no %s program here (set PAD_S3_PROGRAMS to a folder of <game>.game files)" % key)
    return open(p, "rb").read()


def test_transformers_buttons_are_the_ids_the_rig_hears():
    from pinball_decryptor.plugins.stern import cabinet_buttons as CB
    ids = CB.switch_ids(_program("transformers_mtmte_le"))
    assert (ids["left"], ids["right"], ids["action"], ids["start"]) == (53, 52, 26, 29)


def test_a_title_without_early_jumpers_keeps_its_ids():
    from pinball_decryptor.plugins.stern import cabinet_buttons as CB
    ids = CB.switch_ids(_program("star_wars_2025_le"))
    assert (ids["left"], ids["right"], ids["action"], ids["start"]) == (45, 46, 26, 28)
