"""PAD-2410: how the captions look (size, place, color, background), picked in the app and in the operator menu.

One table (core.accessibility CAPTION_LOOK) feeds the tab, the menu's rows and the card; the runtime's own copy of it is
held to it here. Proven in the emulator on Godzilla LE 1.17 (the ticket's artifacts)."""
import json
import os
import re

import pytest

from pinball_decryptor.core import accessibility as CORE
from pinball_decryptor.core import project_bundle, project_carry
from pinball_decryptor.plugins.stern import accessibility as AC
from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import service_menu as SM
from tests.test_pad1589_accessibility import ROOT, RUNTIME, _read
from tests.test_pad2337_captions import project  # noqa: F401 - a fixture
from tests.webui_harness import web_app

STOCK = {"words": 1, "size": 1, "place": 0, "color": 0, "back": 1}


def _staged(p):
    try:
        with open(os.path.join(str(p), ".staged_changes.json"), encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        return {}


# ---- the table ------------------------------------------------------------------------------------------------------
def test_the_rows_fit_the_machines_lines():
    for look, v in AC.CAPTION_LOOK.items():
        assert len(v["help"]) <= 63 and len(v["caption"]) <= 24, look
        if v.get("onoff"):
            assert [n for n, _d in v["choices"]] == ["Off", "On"] and v["help"].startswith("Off: ") and " On: " in v["help"]
        else:
            assert v["help"].startswith("0 ") and v["help"].count(",") == len(v["choices"]) - 1
        assert MS.SETTINGS[v["key"]][1] == v["caption"]
    assert AC.CAPTION_LOOK_KEYS == MS.CAPTION_LOOKS and set(MS.YIELD_ORDER) == set(MS.CAPTION_LOOKS)


def test_the_runtime_draws_what_the_tab_shows():
    src = _read(RUNTIME)
    look = AC.CAPTION_LOOK

    def table(name):
        return re.search(r"\b%s\[[^=]*=\s*\{(.*?)\};" % name, src, re.S).group(1)
    assert re.findall(r'"(\w+)"', table("cap_look_name")) == list(look)
    assert [int(n) for n in re.findall(r"\d+", table("cap_look_n"))] == [len(v["choices"]) for v in look.values()]
    assert [int(n) for n in re.findall(r"\d+", table("cap_look_def"))] == [v["default"] for v in look.values()]
    sizes = [(int(float(a)), int(float(b))) for a, b in re.findall(r"\{\s*([\d.]+)f?,\s*([\d.]+)f?", table("cap_size"))]
    assert sizes == [d for _n, d in look["size"]["choices"]]
    tints = [tuple(bytes.fromhex(h)) for h in re.findall(r"0x([0-9a-fA-F]{6})", table("cap_tint"))]
    assert tints == [d for _n, d in look["color"]["choices"]]
    assert "back == 2 ? 1.0f : 0.72f" in src and [d for _n, d in look["back"]["choices"]] == [0.0, 0.72, 1.0]


# ---- the project's own ----------------------------------------------------------------------------------------------
def test_a_project_that_picks_nothing_keeps_todays_look(tmp_path):
    p = str(tmp_path)
    assert AC.caption_look(p) == STOCK and AC.caption_look(None) == STOCK
    AC.save_caption_look(p, STOCK)
    assert "caption_look" not in _staged(p)


def test_only_what_differs_is_kept_and_captions_off_keeps_it(tmp_path):
    p = str(tmp_path)
    assert AC.save_caption_look(p, {"size": 3}) == STOCK
    assert AC.save_caption_look(p, {"back": 0}) == dict(STOCK, size=3)
    assert _staged(p)["caption_look"] == {"size": 3, "back": 0}
    AC.save_captions(p, True)
    AC.save_captions(p, False)
    assert AC.caption_look(p) == dict(STOCK, size=3, back=0)


@pytest.mark.parametrize("raw", [None, 7, [], {"size": 9}, {"size": -1}, {"size": "x"}, {"size": None}, {"wide": 1}])
def test_a_look_that_cannot_be_is_the_stock_one(raw):
    assert CORE.clean_caption_look(raw) == STOCK


def test_the_menu_tabs_start_value_and_the_tabs_pick_never_disagree(tmp_path):
    p = str(tmp_path)
    AC.save_caption_look(p, {"size": 2})
    data = SM.load(p)
    data["values"] = {"caption_size": 4, "caption_color": 2, "music_mode": 2}     # counted from 1
    SM.save(p, data)
    assert AC.caption_look(p) == dict(STOCK, size=3, color=1)
    AC.save_caption_look(p, {"size": 0})
    assert AC.caption_look(p) == dict(STOCK, size=0, color=1)
    assert SM.load(p)["values"] == {"music_mode": 2}


def test_the_look_goes_along_with_the_project():
    assert "caption_look" in project_bundle.SETTINGS_CARRY
    assert project_carry.NAMES["caption_look"] == "captions"


# ---- the card -------------------------------------------------------------------------------------------------------
def test_the_card_names_each_part_its_value_and_its_row():
    text = AC.cfg_text(captions=True, captions_setting=0x10, look={"size": 2}, look_settings={"size": 0x20, "back": 0x30})
    assert [ln for ln in text.splitlines() if ln.startswith("caplook")] == [
        "caplook\twords\t1\t0x0", "caplook\tsize\t2\t0x20", "caplook\tplace\t0\t0x0", "caplook\tcolor\t0\t0x0", "caplook\tback\t1\t0x30"]
    assert "caplook" not in AC.cfg_text(spoken=True, look={"size": 2})


def test_the_rows_start_on_the_projects_choice_and_come_only_with_captions(project):  # noqa: F811
    AC.save_caption_look(project, {"color": 3})
    assert not [w for w in SM.wanted(project) if w[0] in MS.CAPTION_LOOKS]
    AC.save_captions(project, True)
    rows = {w[0]: w for w in SM.wanted(project)}
    assert [rows[k][1] for k in MS.CAPTION_LOOKS] == [2, 4, 2, 4, 3]
    assert [rows[k][3]["default"] for k in MS.CAPTION_LOOKS] == [2, 2, 1, 4, 2]
    assert all(rows[k][3]["onoff" if k == "caption_words" else "from_zero"] and rows[k][3]["yields"] for k in MS.CAPTION_LOOKS)


class _Row:
    def __init__(self, key):
        self.key = key


def _menu(room, monkeypatch):
    """A game's menu with room for *room* rows, the first asked for served first."""
    def plan(_t, wanted, share=True):
        assert not any("yields" in w[3] for w in wanted)
        return [_Row(w[0]) for w in wanted[:room]], {}, None, {w[0]: "full" for w in wanted[room:]}
    monkeypatch.setattr(MS, "_plan_all", plan)


LOOK_ROWS = [(k, 3, (), {"yields": True}) for k in MS.CAPTION_LOOKS]


@pytest.mark.parametrize("room, kept", [(9, 5), (7, 5), (6, 4), (5, 3), (4, 2), (3, 1), (2, 0), (1, 0)])
def test_the_look_rows_give_way_to_every_other_setting(room, kept, monkeypatch):
    _menu(room, monkeypatch)
    rows, _w, _c, refused = MS.plan_many(None, LOOK_ROWS + [("captions", 2, ()), ("themes", 2, (), {})])
    got = [r.key for r in rows]
    assert [k for k in got if k in MS.CAPTION_LOOKS] == list(MS.CAPTION_LOOKS[:kept])
    assert [k for k in got if k not in MS.CAPTION_LOOKS] == ["captions", "themes"][:room]
    assert {k for k in refused if refused[k] == MS.YIELDED} == set(MS.CAPTION_LOOKS[kept:])


# ---- the app --------------------------------------------------------------------------------------------------------
def test_play_options_picks_the_look_and_puts_it_back(project, tmp_path, monkeypatch):  # noqa: F811
    from pinball_decryptor.plugins.stern import handicap as HC
    monkeypatch.setattr(AC, "title_refusal", lambda prof, what: "")
    monkeypatch.setattr(HC, "project_title", lambda p: None)
    with web_app(tmp_path, "stern", "spike2") as app:
        m, menu = app.window.service("modes"), app.window.service("svcmenu")
        monkeypatch.setattr(m, "project", lambda: project)
        monkeypatch.setattr(menu, "_project", lambda: project)
        monkeypatch.setattr(menu, "publish", lambda *a, **k: None)
        m.set_captions(True)
        state = app.state("modes")
        assert state["cap_look"] == STOCK and not state["cap_look_own"]
        assert [x["key"] for x in state["cap_looks"]] == list(STOCK)
        assert m.set_caption_look("size", 3) and m.set_caption_look("place", 1)
        state = app.state("modes")
        assert state["cap_look"] == dict(STOCK, size=3, place=1) and state["cap_look_own"]
        assert m.set_caption_look("size", 4) is False and m.set_caption_look("font", 0) is False

        def row(key):
            return {r["key"]: r for r in menu._settings(project)}[key]
        size = row("caption_size")
        assert size["on"] and size["values"][size["value"] - 1] == "3 Extra large"
        assert menu.set_value("caption_size", 1)                    # picked there, shown here
        assert app.state("modes")["cap_look"] == dict(STOCK, size=0, place=1)
        m.set_captions(False)
        assert not row("caption_size")["on"] and "Captions is off" in row("caption_size")["note"]
        assert m.reset_caption_look() and app.state("modes")["cap_look"] == STOCK
        assert "caption_look" not in _staged(project)


def test_the_menu_tab_leads_to_the_look():
    src = _read(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "svcmenu.js"))
    from pinball_decryptor.webui.tabs import svcmenu
    for k in MS.CAPTION_LOOKS:
        assert '%s: { tab: "playopts", sub: "", sel: ".goto-captions" }' % k in src
        assert '("%s", ' % k in _read(svcmenu.__file__) and k in SM.ENGINE_ORDER
    assert E._CaptionLookMenu("size", 1, None).wanted()[0] == "caption_size"


@pytest.mark.parametrize("stale, kept, says", [
    ([(1, 7)], 9, "Operator menu: Caption Size moved to a new place in the menu and starts at the default again. Set it "
                  "once more at the machine if you had changed it."),
    ([(1, 9)], 9, None),        # the same adjustment on another page keeps its value
    ([(1, 8)], 9, None),        # a setting this card no longer has
])
def test_the_log_says_when_a_setting_lost_its_stored_value(stale, kept, says, monkeypatch):
    from types import SimpleNamespace as NS
    from pinball_decryptor.plugins.stern import adjustments as AD
    row, log = NS(key="caption_size", id=kept, caption="Caption Size"), []
    monkeypatch.setattr(AD, "AdjustmentTable", lambda raw: None)
    monkeypatch.setattr(AD, "menu_label", lambda t, i: {7: "Caption Size", 9: "Caption Size", 8: "Edition"}[i])
    monkeypatch.setattr(MS, "plan_many", lambda t, w: ([row], {}, None, {}))
    monkeypatch.setattr(MS, "shared_cfg_text", lambda s: "")
    monkeypatch.setattr(MS, "menu_table", lambda t: None)
    monkeypatch.setattr(MS, "stale_rows", lambda t, m, s: stale)
    monkeypatch.setattr(MS, "page_grow_of", lambda s: None)
    job = NS(KEY="caption_size", wanted=lambda: None, log=lambda text, level: log.append(text), ok=True)
    E._MenuJobs(job).plan(b"", 0)
    assert [m for m in log if "moved" in m] == ([says] if says else [])
