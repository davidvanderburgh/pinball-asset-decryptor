"""PAD-1382 rounds 3 and 5: the Service menu tab's controls - the owner's order of the app's rows (round 5: only the
app's own settings, ticked; no settings of one's own - David: "making a new one here doesn't make sense") and the real
menu read from the game in the emulator (menushot.sh)."""
import json
import os

import pytest

from pinball_decryptor.plugins.stern import service_menu as SM

from tests.test_pad1382_more_settings import ROOT

RUNTIME = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")


def _project(tmp_path, side):
    p = str(tmp_path)
    with open(os.path.join(p, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump(side, f)
    return p


def test_the_order_lives_in_the_sidecar(tmp_path):
    p = _project(tmp_path, {})
    assert SM.load(p) == {"order": [], "on": [], "coop": False}
    SM.save(p, {"order": ["handicap", "coop_play"]})
    assert SM.load(p) == {"order": ["handicap", "coop_play"], "on": [], "coop": False}
    SM.save(p, {"order": []})
    assert "service_menu" not in json.load(open(os.path.join(p, ".staged_changes.json"), encoding="utf-8"))


def test_the_owners_order_comes_first_then_the_engines(tmp_path):
    p = _project(tmp_path, {"coop_play": {"on": True, "row": True}, "handicap": {"on": True},
                            "service_menu": {"order": ["handicap"],
                                             "custom": [{"name": "Old", "values": ["x", "y"]}]}})
    assert [r[0] for r in SM.wanted(p)] == ["handicap", "alt_modes", "alt_avail", "alt_style", "alt_pick"]
    # a round 3 project's own settings are gone; co-op play's row is back (Simon) - ALTERNATIVE MODES and its three
    # rows (Nathan Hestley, 2026-12-01) - after the owner's order


def test_there_are_no_settings_of_ones_own():
    assert not hasattr(SM, "CustomMenu") and not hasattr(SM, "custom_clean")
    assert "pm_setting" not in open(RUNTIME, encoding="utf-8").read()


def test_the_walk_reaches_each_machine_settings_page_by_its_place():
    w = SM.walk(7, 1)
    assert w[:14] == ["25", "w2", "25", "w2", "26", "26", "26", "26", "25", "w1.5", "26", "26", "25", "w1.5"]
    assert w[14:] == ["26"] * 7 + ["25", "w2", "26", "w1"]


def test_the_real_menu_is_read_by_a_rig_script_of_the_emulates():
    sh = open(os.path.join(ROOT, "tools", "spike2_emu", "menushot.sh"), encoding="utf-8").read()
    assert '. "$RIG/rigjob.sh"' in sh and "glshot.sh" in sh and "job_wait_attract" in sh
    from pinball_decryptor.webui.tabs import emulate
    assert hasattr(emulate.EmulateTab, "menu_shot")


def test_the_tab_orders_and_switches(tmp_path):
    from tests.webui_harness import web_app
    p = _project(tmp_path, {"handicap": {"on": True}, "coop_play": {"on": True, "row": True}})
    with web_app(tmp_path / "app") as w:
        modes = w.window.service("modes")
        var = modes._project_var() if modes is not None else None
        if var is None:
            pytest.skip("no project folder variable in this window")
        w.run(lambda: var.set(p))
        w.drain()
        w.call("ui.select_tab", "svcmenu")
        w.drain()
        keys = [r["key"] for r in w.state("svcmenu")["settings"]]
        assert "handicap" in keys and "coop_play" in keys                     # Simon: the co-op row is back
        row = next(r for r in w.state("svcmenu")["settings"] if r["key"] == "coop_play")
        assert row["can"] and row["on"]
        w.call("svcmenu.set_row", "coop_play", False)                          # off the card; co-op play stays on
        w.drain()
        from pinball_decryptor.plugins.stern import coop_play as CP
        assert CP.load(p) and not CP.menu_asked(p)
        row = next(r for r in w.state("svcmenu")["settings"] if r["key"] == "coop_play")
        assert not row["on"] and row["note"].startswith("Not on the card: co-op play is always on.")
        w.call("svcmenu.set_row", "coop_play", True)
        w.drain()
        assert CP.load(p) and CP.menu_asked(p)
        assert keys[keys.index("coop_play") + 1:keys.index("coop_play") + 4] == list(SM.ALT_SUB_KEYS)   # Nathan:
        tops = [k for k in keys if k not in SM.ALT_SUB_KEYS]                  # its rows hang under it, moved with it
        w.call("svcmenu.move", "handicap", -1)
        w.drain()
        keys2 = [r["key"] for r in w.state("svcmenu")["settings"]]
        tops2 = [k for k in keys2 if k not in SM.ALT_SUB_KEYS]
        assert tops2.index("handicap") == tops.index("handicap") - 1 and SM.load(p)["order"] == tops2
        w.call("svcmenu.set_row", "handicap", False)
        w.drain()
        assert not next(r for r in w.state("svcmenu")["settings"] if r["key"] == "handicap")["on"]
        with pytest.raises(Exception):
            w.call("svcmenu.add_custom", "X", "a,b", 1)
        assert w.call("svcmenu.set_real", True) and w.state("svcmenu")["real_on"]
