"""PAD-2273 (David: "too many things on one page ... Split into sub-menus like this"): the Network tab's features are
pages listed under it in the left menu, as Play options' are."""
import os

import pytest

from pinball_decryptor.webui.tabs import network as NW
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "pinball_decryptor", "webui", "static")


def _read(*parts):
    with open(os.path.join(STATIC, *parts), encoding="utf-8") as f:
        return f.read()


def _keys(w):
    return [x["key"] for x in w.state("network")["subs"]]


def _row(w, key):
    return next(x for x in w.state("network")["subs"] if x["key"] == key)


@pytest.fixture
def godzilla(tmp_path):
    from tests.test_webui_modes import _card_project, _project
    proj = _card_project(tmp_path / "le", "godzilla_le-1_16_0.raw")
    with web_app(tmp_path, mfr="stern") as w:
        _project(w, proj)
        w.call("network.open_sub", "")
        w.drain()
        yield w


@pytest.mark.parametrize("mfr,pages", [
    ("stern", ["feed", "lights", "wifi", "remote", "screen", "phone", "league", "live", "trophies", "twitch", "care"]),
    ("jjp", ["lights", "remote", "screen", "phone", "league", "live", "trophies", "twitch", "care"]), ("spooky", ["lights", "remote", "screen", "phone", "league", "live", "trophies", "twitch", "care"]), ("bof", ["lights", "remote", "screen", "phone", "league", "live", "trophies", "twitch", "care"]),
    ("pb", ["lights", "remote", "screen", "phone", "league", "live", "trophies", "twitch", "care"]), ("ap", ["lights", "remote", "screen", "phone", "league", "live", "trophies", "twitch", "care"]), ("dp", ["lights", "remote", "screen", "phone", "league", "live", "trophies", "twitch", "care"]),
    ("cgc", ["lights", "remote", "screen", "phone", "league", "live", "trophies", "twitch", "care"]), ("williams", [])])
def test_each_maker_lists_the_pages_it_has(tmp_path, mfr, pages):
    with web_app(tmp_path, mfr=mfr) as w:
        w.call("network.open_sub", "")
        w.drain()
        assert _keys(w) == pages
        assert (w.state("network")["offered"] is not False) == ("remote" in pages)
        for key in ("feed", "lights", "wifi", "remote", "screen", "phone", "league", "live", "trophies", "twitch", "care", "nothing"):
            w.call("network.open_sub", key)             # one that is not there opens the tab's own page
            assert w.state("network")["sub"] == (key if key in pages else "")


def test_a_spike_3_card_has_no_card_settings(tmp_path):
    with web_app(tmp_path, mfr="stern", era="spike3") as w:
        w.call("network.open_sub", "")
        w.drain()
        assert [k for k in _keys(w) if k not in ("feed", "lights")] == ["remote", "screen", "phone", "league", "live", "trophies", "twitch", "care"]


def test_a_dot_follows_its_option(godzilla):
    w = godzilla
    assert _keys(w) == ["feed", "lights", "wifi", "remote", "screen", "phone", "league", "live", "trophies", "twitch", "care"]
    assert [x.get("on") for x in w.state("network")["subs"]] == [False, False, False, False, False, False, False, False, False, False, None]
    assert _row(w, "screen")["what"] == "Remote buttons"        # "Off" alone would read as the screen's
    w.call("modes.set_score_feed", True, "http://192.168.1.20:8080/scores")
    assert _row(w, "feed")["on"] is True and _row(w, "feed")["note"] == "Write puts it on the card"
    w.call("modes.set_score_feed", False, "")
    assert _row(w, "feed")["on"] is False
    assert w.call("network.online_on", True) is False and _row(w, "feed")["on"] is False    # not set up yet
    w.call("network.online_example", "kaiju_war")
    w.call("network.online_set", {"url": "http://203.0.113.10:8090/", "machine": "Dave", "team": "Team Godzilla"})
    assert w.call("network.online_on", True) is True
    assert _row(w, "feed")["on"] is True                        # online co-op is on that page
    w.call("network.online_on", False)
    assert _row(w, "feed")["on"] is False


def test_leaving_a_page_closes_what_was_open_on_it(godzilla):
    w, net = godzilla, godzilla.window.service("network")
    w.call("network.open_sub", "screen")
    live = net._live = {"stop": False}
    w.run(lambda: net.set(health_open=True, check_open=True, tl={"open": True}))
    w.call("network.open_sub", "screen")                        # the page it is on: nothing stops
    assert live["stop"] is False and w.state("network")["health_open"]
    w.call("network.open_sub", "care")
    n = w.state("network")
    assert live["stop"] is True and not n["health_open"] and not n["check_open"] and n["tl"] is None


def test_the_open_page_goes_when_the_next_card_has_none(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        w.call("network.open_sub", "wifi")
        w.call("ui.select_tab", "extract")
        w.call("ui.pick_manufacturer", "jjp")
        w.call("ui.select_tab", "network")
        w.drain()
        assert w.state("network")["sub"] == "" and "wifi" not in _keys(w)


def test_jumps_land_on_the_right_page(godzilla, monkeypatch):
    w, net = godzilla, godzilla.window.service("network")
    for method, page in (("machines_go_network", "remote"), ("machines_go_health", "care"),
                         ("machines_go_check", "care")):
        w.call("network.open_sub", "")
        w.call("ui.select_tab", "extract")
        monkeypatch.setattr(net, "open_health", lambda *a: True)
        monkeypatch.setattr(net, "open_check", lambda *a: True)
        assert w.call("shellx." + method, "192.168.1.50") is True
        assert (w.state("shell")["tab"], w.state("network")["sub"]) == ("network", page), method
    for path in (("tabs", "modes.py"), ("tabs", "vmodes.py")):
        with open(os.path.join(ROOT, "pinball_decryptor", "webui", *path), encoding="utf-8") as f:
            src = f.read()
        assert 'net.open_sub("care")' in src and 'select_tab("network")' not in src
    assert 'goTo({ tab: "network", sub: "feed", sel: ".goto-online-coop" })' in _read("js", "tabs", "playopts.js")
    assert "goto-online-coop" in _read("js", "tabs", "network.js")


def test_the_page_draws_every_page_the_tab_lists():
    js = _read("js", "tabs", "network.js")
    does, head = js[js.index("const SUB_DOES"):], js[js.index("const SUB_HEAD"):]
    for key, _label, icon in NW.SUBS:
        assert "\n  %s: " % key in does[:does.index("};")] and "\n  %s: [" % key in head[:head.index("\n};")]
        assert "\n  %s: " % icon in _read("js", "core", "ui.js"), icon
    line = next(x for x in js.splitlines() if x.startswith("const byInstall"))
    assert all('"%s"' % m in line for m in NW.BY_INSTALL) and line.count('"') == 2 * len(NW.BY_INSTALL)


def test_the_menu_lists_a_tabs_pages_only_while_it_is_open():
    shell = _read("js", "shell.js")
    assert 'isPaged(t.ns) ? html`<div class=${cx("rail-subs", subs.length && shell.tab === t.ns && "open")}>' in shell
    paged = 'export const PAGED = ["playopts", "network"];'
    assert paged in _read("js", "core", "subpages.js")
