"""PAD-2347: while a card is built or written, one quiet line offers the right-click menu and icons for card images, only to
someone who hasn't turned them on."""
import json
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

from tests.test_webui_write import wait_for
from tests.webui_harness import web_app

STATIC = pathlib.Path(__file__).parents[1] / "pinball_decryptor" / "webui" / "static"


@pytest.fixture
def windows(monkeypatch):
    """An installed app on Windows, whose registration only notes what it was asked."""
    from pinball_decryptor.webui import open_image as oi
    calls = []
    if sys.platform != "win32":
        pytest.skip("Explorer's menu")
    monkeypatch.setattr(oi, "install_dir", lambda: r"C:\PAD")
    monkeypatch.setattr(oi, "register_association", lambda *a, **k: calls.append("on") or True)
    monkeypatch.setattr(oi, "unregister_association", lambda *a, **k: calls.append("off") or True)
    monkeypatch.setattr(oi, "ask_windows", lambda *a, **k: calls.append("ask") or True)
    monkeypatch.setattr(oi, "raw_is_pads", lambda *a, **k: True)
    monkeypatch.setattr(oi, "raw_chosen_elsewhere", lambda *a, **k: "")
    return calls


def _run(w, on, mode="write"):
    w.app.window.set_running(on, mode=mode)


def _tip(w):
    return w.state("shell").get("card_tip")


def test_offered_for_the_run_then_turned_on(tmp_path, windows):
    with web_app(tmp_path, mfr="stern") as w:
        assert not _tip(w)
        _run(w, True)
        assert _tip(w) == "offer"
        w.call("ui.settings_action", "card_tip_on")
        wait_for(w, lambda: _tip(w) == "on")
        assert windows == ["on"]
        assert json.loads((tmp_path / "cfg" / "settings.json").read_text(encoding="utf-8"))["card_images"] is True
        w.call("ui.settings_action", "card_tip_on")             # a second click never turns it off again
        assert windows == ["on"]
        _run(w, False)
        assert _tip(w) == ""
        _run(w, True)
        assert _tip(w) == "", "already on: nothing to offer"


def test_closed_once_it_stays_away(tmp_path, windows):
    with web_app(tmp_path, mfr="stern") as w:
        _run(w, True)
        w.call("ui.settings_action", "card_tip_off")
        assert _tip(w) == "" and windows == []
        _run(w, False)
        _run(w, True)
        assert _tip(w) == ""
        assert json.loads((tmp_path / "cfg" / "settings.json").read_text(encoding="utf-8"))["card_tip_hidden"] is True


def test_the_gear_switch_brings_no_tip_up(tmp_path, windows):
    with web_app(tmp_path, mfr="stern") as w:
        w.call("ui.settings_action", "toggle_card_images")
        wait_for(w, lambda: windows == ["on"])
        assert not _tip(w)
        w.call("ui.settings_action", "toggle_card_images")
        assert windows == ["on", "off"]


def test_windows_question_is_explained_while_it_is_open(tmp_path, windows, monkeypatch):
    from pinball_decryptor.webui import open_image as oi
    seen = []
    monkeypatch.setattr(oi, "raw_is_pads", lambda *a, **k: False)
    with web_app(tmp_path, mfr="stern") as w:
        def ask(*a, **k):
            wait_for(w, lambda: _tip(w) == "asking")
            seen.append(_tip(w))
        monkeypatch.setattr(oi, "ask_windows", ask)
        _run(w, True)
        w.call("ui.settings_action", "card_tip_on")
        wait_for(w, lambda: _tip(w) == "on")
        assert seen == ["asking"]


def test_nothing_where_the_switch_does_not_work(tmp_path, monkeypatch):
    from pinball_decryptor.webui import open_image as oi
    monkeypatch.setattr(oi, "install_dir", lambda: None)
    with web_app(tmp_path, mfr="stern") as w:
        _run(w, True)
        assert not _tip(w)


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_shown_for_builds_and_cards_only():
    src = (STATIC / "js" / "core" / "cardtip.js").read_text(encoding="utf-8")
    body = src[src.index("const WORDS"):src.index("export function CardTip(")].replace("export ", "")
    script = body + """
      const s = (running, run_mode, card, card_tip) => showsTip({ running, run_mode, card_tip, footer: { card } });
      console.log(JSON.stringify([s(true, "write", null, "offer"), s(true, "extract", {}, "offer"), s(true, "extract", null, "offer"),
        s(false, "write", {}, "offer"), s(true, "write", {}, "")]));"""
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == [True, True, False, False, False]


def test_its_room_is_kept_so_nothing_moves():
    """It fades in by opacity in a line of fixed height; it never pushes the strip about when it comes in."""
    css = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
    assert "height: 18px" in re.search(r"\.cardtip \{[^}]*\}", css)[0]
    assert set(re.findall(r"([a-z-]+):", re.search(r"@keyframes cardtip-in \{(.*)\}", css)[1])) == {"opacity", "visibility"}
