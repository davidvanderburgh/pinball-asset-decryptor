"""PAD-2019: the JJP Service menu tab - the CUSTOM CODE page as the machine shows it, its rows edited.

David: "Should we have a visual editor for the settings menu as a tab in JJP games like we do for spike2 games?"
plugins/jjp/service_menu.py lays the page out the way jjpmodes.c builds it; webui/tabs/jjpmenu.py edits the stock rows
(title.cfg stock_setting) and each mode's setting lines. The page itself was proven on Godfather 02.03 in the emulator
(artifacts/PAD-2019); here every rule the tab relies on is pinned to the runtime's source.
"""
import glob
import os
import re
import shutil

import pytest

from pinball_decryptor.plugins.jjp import custom_modes as CM
from pinball_decryptor.plugins.jjp import service_menu as SM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(ROOT, "tools", "jjp_emu", "modes", "settings_examples", "Godfather-v02.03")
GF = "Godfather-v02.03"
mm = CM.mk()


def _src(name):
    with open(os.path.join(ROOT, "tools", "jjp_emu", name), encoding="utf-8", errors="replace") as f:
        return f.read()


@pytest.fixture
def gf(tmp_path, monkeypatch):
    """Godfather's mode folder in scratch, with the settings demo in it."""
    monkeypatch.setenv("PAD_JJP_MODES_DIR", str(tmp_path / "jjp_modes"))
    d = CM.title_dir(GF)
    for f in glob.glob(os.path.join(EXAMPLE, "*")):
        shutil.copy(f, d)
    return d


# ---------------------------------------------------------------- the title.cfg key
@pytest.mark.parametrize("line, want", [
    ("lanepause | On", ("lanepause", "On")),
    ("lanepause | on", ("lanepause", "On")),
    ("lanepause | off the card", ("lanepause", None)),
])
def test_stock_setting_lines_read(line, want):
    problem, got = mm.parse_stock_setting(line)
    assert problem is None and got == want


@pytest.mark.parametrize("line, words", [
    ("lanepause", "must be"), ("nosuch | On", "not a stock row"), ("lanepause | Maybe", "not one of"),
])
def test_bad_stock_setting_lines_are_refused(line, words):
    problem, got = mm.parse_stock_setting(line)
    assert got is None and words in problem


def test_the_runtime_reads_stock_setting_from_title_cfg_only():
    src = _src("jjpmodes.c")
    kv = src[src.index("static void apply_kv("):src.index("static int load_file(")]
    branch = kv[kv.index('!strcmp(k, "stock_setting")'):][:300]
    assert 'strcmp(m->file, "title.cfg")' in branch and "cc_stock_cfg(v)" in branch
    assert '!strcasecmp(d, "off the card")' in src and mm.STOCK_OFF == "off the card"
    assert "stock_setting" in mm.TITLE_KEYS and "stock_setting" in mm.TITLE_REPEATABLE


def test_check_modes_takes_stock_setting_and_flags_a_bad_one(gf):
    with open(os.path.join(gf, "title.cfg"), "a", encoding="utf-8") as f:
        f.write("stock_setting = lanepause | On\n")
    _modes, problems = mm.check_modes(gf)
    assert not [p for p in problems if "title.cfg" in p], problems
    with open(os.path.join(gf, "title.cfg"), "a", encoding="utf-8") as f:
        f.write("stock_setting = lanepause | Maybe\n")
    _modes, problems = mm.check_modes(gf)
    assert any("title.cfg" in p and "Maybe" in p for p in problems), problems
    assert not any("screen_move" in p for p in problems)


# ---------------------------------------------------------------- the logic
def test_set_stock_writes_only_what_differs_from_the_shipped_row():
    t = SM.set_stock({}, "lanepause", True, "on")
    assert t["stock_setting"] == "lanepause | On"
    row = SM.stock_rows(t)[0]
    assert row["on"] and row["default"] == "On" and row["help"].endswith("On by default.")
    t = SM.set_stock(t, "lanepause", False)
    assert t["stock_setting"] == "lanepause | off the card" and not SM.stock_rows(t)[0]["on"]
    t = SM.set_stock(t, "lanepause", True, "Off")
    assert t["stock_setting"] == ""                     # back to the row as shipped: no line
    with pytest.raises(ValueError):
        SM.set_stock({}, "lanepause", True, "Maybe")


def test_the_page_is_laid_out_as_the_runtime_builds_it(gf):
    page = SM.page(GF)
    heads = [s["heading"] for s in page["sections"]]
    assert heads == ["STOCK GAME", "SETTINGS DEMO"]            # as on the emulator (after_custom_code.png)
    demo = page["sections"][1]["rows"]
    assert [(r["key"], r["default"], r["source"]) for r in demo] == \
        [("shots", "5", "mode"), ("bonus", "Small", "mode"), ("secs", "20", "code")]
    assert page["rows"] == 4 and page["max_rows"] == int(re.search(r"#define CC_MAX\s+(\d+)", _src("jjpmodes.c")).group(1))
    assert page["help_max"] == 63 and page["label_max"] == 32
    src = _src("jjpmodes.c")
    assert '"STOCK GAME"' in src and SM.STOCK_HEADING == "STOCK GAME" and '"CUSTOM CODE"' in src


def test_a_repeated_key_takes_the_earlier_rows_place_and_bad_rows_are_flagged(gf):
    SM.set_mode_rows(GF, "4_settings.mode", ["a | First | Off, On", "b | Bee | 1-3", "a | Second | Off, On", "oops"])
    rows, shown = SM.mode_rows(GF, "4_settings.mode")
    assert [r["label"] for r in shown] == ["Second", "Bee", "Mode Time"]
    assert "used again" in rows[0]["warn"]
    assert rows[3]["problem"] and rows[3]["source"] == "mode"


def test_help_that_does_not_say_the_default_is_warned(gf):
    SM.set_mode_rows(GF, "4_settings.mode", ["a | A | Off, On | On | Turns it on."])
    rows, _ = SM.mode_rows(GF, "4_settings.mode")
    assert "On by default" in rows[0]["warn"]


# ---------------------------------------------------------------- the tab
@pytest.fixture
def preview_on(monkeypatch):
    from pinball_decryptor.core import preview
    monkeypatch.setattr(preview, "enabled", lambda feature: feature == "modes")
    return True


def _pick_card(w, name):
    d = os.path.join(os.path.dirname(CM.modes_root()), "cards")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, name + ".iso")
    open(path, "wb").close()
    w.run(lambda: w.window.extract_input_var.set(path))
    w.drain()


def test_the_tab_edits_the_page_on_a_jjp_card(tmp_path, preview_on):
    from tests.webui_harness import web_app
    with web_app(tmp_path, mfr="jjp") as w:
        tabs = {t["ns"]: t for t in w.state("shell")["tabs"]}
        assert tabs["jjpmenu"]["visible"] and tabs["jjpmenu"]["label"] == "Service menu"
        assert not tabs["svcmenu"]["visible"]
        svc = w.window.service("jjpmenu")
        assert svc.rail_needs() == "none"
        w.run(svc.publish)
        assert not w.state("jjpmenu")["page"]                 # no card: nothing to show
        _pick_card(w, GF)
        d = CM.title_dir(GF)
        for f in glob.glob(os.path.join(EXAMPLE, "*")):
            shutil.copy(f, d)
        w.run(svc.publish)
        page = w.state("jjpmenu")["page"]
        assert [s["heading"] for s in page["sections"]] == ["STOCK GAME", "SETTINGS DEMO"]

        w.call("jjpmenu.set_stock", "lanepause", False, None)
        page = w.state("jjpmenu")["page"]
        assert [s["heading"] for s in page["sections"]] == ["SETTINGS DEMO"]
        assert "lanepause | off the card" in CM.read_title(GF)["stock_setting"]
        w.call("jjpmenu.set_stock", "lanepause", True, "On")
        assert w.state("jjpmenu")["page"]["stock"][0]["default"] == "On"

        fn = "4_settings.mode"
        w.call("jjpmenu.add_row", fn)
        lines = CM.read_mode(GF, fn)["setting"].splitlines()
        assert len(lines) == 3 and lines[2].startswith("row1 | New Setting | Off, On | Off |")
        w.call("jjpmenu.set_field", fn, 2, "label", "Extra Ball")
        w.call("jjpmenu.set_field", fn, 2, "key", "Extra Ball")
        w.call("jjpmenu.set_field", fn, 2, "default", "On")
        w.call("jjpmenu.set_field", fn, 2, "help", "Gives an extra ball. On by default.")
        assert CM.read_mode(GF, fn)["setting"].splitlines()[2] == \
            "extra_ball | Extra Ball | Off, On | On | Gives an extra ball. On by default."
        w.call("jjpmenu.move_row", fn, 2, -1)
        assert CM.read_mode(GF, fn)["setting"].splitlines()[1].startswith("extra_ball |")
        w.call("jjpmenu.delete_row", fn, 1)
        assert len(CM.read_mode(GF, fn)["setting"].splitlines()) == 2
        _modes, problems = mm.check_modes(d)
        assert not [p for p in problems if "not built yet" not in p], problems


def test_the_tab_is_off_on_stern(tmp_path):
    from tests.webui_harness import web_app
    with web_app(tmp_path, mfr="stern") as w:
        tabs = {t["ns"]: t for t in w.state("shell")["tabs"]}
        assert not tabs["jjpmenu"]["visible"]


def test_the_tab_words_fit_the_house_rules():
    from pinball_decryptor.webui.tabs import jjpmenu as T
    assert len(T.NEW_ROW["help"]) <= 63 and "by default" in T.NEW_ROW["help"]
    for tip in T.TIPS.values():
        assert "see the" not in tip.lower() and "as the" not in tip.lower()
