"""PAD-2217: START picks a card in the multi-boot menu on the Home Editions.

BernieJ (Pinside): a multi-boot card for Jurassic Park Home Edition booted, but START did nothing in the menu and
the cabinet has no Action button, so only the countdown could boot a card.  The selector read START at node 1 bit
11; the Home Editions have no node 1 board and put START on node 8 (bit 39 on JP Home, bit 35 on Star Wars Home).
The card now says where START is (start_wire=) and that there is no Action button (action=off).  The selector side
is proven by codeselect's `make check-hw` (tools/spike2_emu/codeselect/test/fakebus_test.py, cases 3 and 4).
"""
import argparse
import os
import sys

import pytest

from tests.test_mkmulticard import RIG, _two_image_plan

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CS = os.path.join(REPO, "tools", "spike2_emu", "codeselect")
DEVS = ["/dev/mmcblk0p3", "/dev/mmcblk0p7"]


@pytest.fixture()
def mk():
    if RIG not in sys.path:
        sys.path.insert(0, RIG)
    import mkmulticard
    return mkmulticard


def _keys(text):
    return [l for l in text.splitlines() if l.startswith(("start_wire=", "action="))]


def test_the_home_editions_get_their_start_and_no_action(mk):
    assert mk.cabinet_keys("jurassic_park_the_pin") == ("8.39", "off")
    assert mk.cabinet_keys("star_wars_elg") == ("8.35", "off")
    assert mk.cabinet_keys("beatles") == (None, "off")
    assert mk.cabinet_keys("iron_maiden_pro") == (None, "off")
    assert mk.cabinet_keys("godzilla_pro") == (None, None)
    assert mk.cabinet_keys(None) == (None, None)


def test_no_action_list_matches_the_app(mk):
    from pinball_decryptor.plugins.stern import cabinet_buttons
    assert mk.NO_ACTION_TITLES == cabinet_buttons.NO_ACTION
    assert set(mk.HOME_START_WIRE) <= mk.NO_ACTION_TITLES


def test_render_parse_round_trip(mk):
    plain = mk.render_images_conf(DEVS, ["A", "B"])
    assert _keys(plain) == []                                   # every other card is byte for byte what it was
    p = mk.parse_images_conf(plain)
    assert p["start_wire"] is None and p["action"] is None
    home = mk.render_images_conf(DEVS, ["A", "B"], start_wire="8.39", action="off")
    assert _keys(home) == ["start_wire=8.39", "action=off"]
    p = mk.parse_images_conf(home)
    assert (p["start_wire"], p["action"]) == ("8.39", "off")
    assert mk.render_images_conf_text(p) == home                # a card read back does not look changed
    for bad in ("2.11", "8.64", "8", "x.1", "8.-1"):
        with pytest.raises(mk.Refused, match="start_wire"):
            mk.render_images_conf(DEVS, ["A", "B"], start_wire=bad)
    with pytest.raises(mk.Refused, match="action"):
        mk.render_images_conf(DEVS, ["A", "B"], action="maybe")
    # the selector drops a start_wire it cannot read: so does the parse
    assert mk.parse_images_conf(plain + "start_wire=3.4\n")["start_wire"] is None


def test_conf_for_plan_follows_the_primary_title(mk, monkeypatch):
    plan = _two_image_plan(mk)
    args = argparse.Namespace(titles="A;B", subtitles="", timeout=None, default=0, debug_log=False)
    monkeypatch.setattr(mk, "plan_primary_title", lambda _plan: "jurassic_park_the_pin")
    assert _keys(mk.conf_for_plan(plan, args)) == ["start_wire=8.39", "action=off"]
    monkeypatch.setattr(mk, "plan_primary_title", lambda _plan: "star_wars_elg")
    assert _keys(mk.conf_for_plan(plan, args)) == ["start_wire=8.35", "action=off"]
    monkeypatch.setattr(mk, "plan_primary_title", lambda _plan: "godzilla_pro")
    assert _keys(mk.conf_for_plan(plan, args)) == []
    # a tree that cannot be read here keeps what the card carries
    monkeypatch.setattr(mk, "plan_primary_title", lambda _plan: None)
    on_card = mk.parse_images_conf(mk.render_images_conf(plan.devices(), ["A", "B"], start_wire="8.39",
                                                         action="off"))
    assert _keys(mk.conf_for_plan(plan, args, existing=on_card)) == ["start_wire=8.39", "action=off"]


def test_the_selector_reads_both_keys():
    with open(os.path.join(CS, "conf.c"), encoding="utf-8") as f:
        conf = f.read()
    assert '"start_wire"' in conf and '!strcmp(key, "action")' in conf
    with open(os.path.join(CS, "input_hw.c"), encoding="utf-8") as f:
        hw = f.read()
    assert "h->start_bit >> 3" in hw and "present[KEY_OF(EV_ACTION)] = 0" in hw
    # the emulator's menu finds a Home Edition's START by its whole name when node 1 bit 11 is missing
    with open(os.path.join(CS, "input_padsw.c"), encoding="utf-8") as f:
        assert '"START BUTTON", NULL' in f.read()
    with open(os.path.join(REPO, "tools", "spike2_emu", "padglhost.c"), encoding="utf-8") as f:
        assert '{ "Start Button",     1, 11, "START BUTTON" }' in f.read()
