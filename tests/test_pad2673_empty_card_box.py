"""PAD-2673: an empty card box on an Emulate tab takes the card the project already has."""
import json
import time

import pytest

from tests.webui_harness import web_app

CARD = "beatles-1_29_0.Release.8G.sdcard.raw"


@pytest.fixture(autouse=True)
def rig_on(monkeypatch):
    from pinball_decryptor.webui import emulate_rig
    monkeypatch.setattr(emulate_rig, "rig_available", lambda: True)
    monkeypatch.setattr("pinball_decryptor.core.rigslot.claim_for_run", lambda *a, **k: 0)


def _wait(pred, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


def _file(folder, name):
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_bytes(bytes(64))
    return str(path)


def _project(tmp_path, name, card):
    folder = tmp_path / name
    folder.mkdir()
    (folder / ".extract_source.json").write_text(json.dumps({"input_path": card}), encoding="utf-8")
    return str(folder)


def _card(w):
    return w.window.emulate_card_var.get()


def _default(w, assets=""):
    return w.run(w.window.service("emulate")._default_card, assets)


@pytest.mark.parametrize("tab", ["modes", "emulate"])
def test_opening_the_tab_fills_an_empty_box(tmp_path, tab):
    card = _file(tmp_path / "cards", CARD)
    project = _project(tmp_path, "proj", card)
    with web_app(tmp_path, mfr="stern") as w:
        w.run(w.window.write_assets_var.set, project)
        assert _card(w) == ""
        w.call("ui.select_tab", tab)
        assert _wait(lambda: _card(w) == card)


def test_a_card_already_picked_is_kept(tmp_path):
    card, other = _file(tmp_path / "cards", CARD), _file(tmp_path / "cards", "other.raw")
    with web_app(tmp_path, mfr="stern") as w:
        w.run(w.window.write_assets_var.set, _project(tmp_path, "proj", card))
        w.run(w.window.emulate_card_var.set, other)
        w.run(w.window.service("emulate").fill_card)
        w.run(w.window.service("emulate")._fill_card_now)
        assert _card(w) == other


def test_try_it_starts_on_the_projects_card(tmp_path, monkeypatch):
    """Ben's case: Start answered "Pick a card image first" with the card on the Extract tab."""
    card = _file(tmp_path / "cards", CARD)
    with web_app(tmp_path, mfr="stern") as w:
        svc = w.window.service("emulate")
        w.run(w.window.write_assets_var.set, _project(tmp_path, "proj", card))
        asked = []
        monkeypatch.setattr(svc, "_card_env", lambda path: asked.append(path))      # the start goes no further
        w.run(svc.launch_with, lambda c: [])
        assert asked == [card]
        assert "Pick a card image first" not in svc.last_refusal


def test_nothing_to_take_is_still_refused(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        svc = w.window.service("emulate")
        assert w.run(svc.launch_with, lambda c: []) is False
        assert svc.last_refusal.startswith("Pick a card image first")


def test_which_card_an_empty_box_takes(tmp_path):
    source, picked = _file(tmp_path / "cards", CARD), _file(tmp_path / "cards", "picked.raw")
    package = _file(tmp_path / "cards", "beatles-1_29_0.spk.zip")
    gone = _project(tmp_path, "gone", str(tmp_path / "moved.raw"))
    with web_app(tmp_path, mfr="stern") as w:
        extract = w.window.extract_input_var
        w.run(extract.set, picked)
        assert _default(w, _project(tmp_path, "proj", source)) == source    # the project's own comes first
        assert _default(w, gone) == picked                                  # its file has moved: Extract's
        w.run(extract.set, package)
        assert _default(w, gone) == ""                                      # a game code download runs nowhere
        w.run(extract.set, "")
        assert _default(w, gone) == ""


def test_a_spike3_card_starts_on_its_own_rig(tmp_path, monkeypatch):
    card = _file(tmp_path / "cards", "game.raw")
    monkeypatch.setattr("pinball_decryptor.plugins.stern.spike3.is_spike3_card", lambda path: True)
    with web_app(tmp_path, mfr="stern") as w:
        svc = w.window.service("emulate")
        w.run(w.window.write_assets_var.set, _project(tmp_path, "proj", card))
        w.run(svc._fill_card_now)
        assert _card(w) == card and svc._spike3 is True


def test_another_era_leaves_the_box_empty(tmp_path):
    card = _file(tmp_path / "cards", "game.raw")
    with web_app(tmp_path, mfr="stern", era="spike1") as w:
        assert _default(w, _project(tmp_path, "proj", card)) == ""


@pytest.mark.parametrize("mfr,era,ns,var,name", [
    ("stern", "spike1", "emulate_spike1", "spike1_emulate_card_var", "game.img"),
    ("jjp", None, "emulate_jjp", "jjp_emulate_iso_var", "game.iso")])
def test_spike1_and_jjp_take_the_card_on_extract(tmp_path, monkeypatch, mfr, era, ns, var, name):
    card = _file(tmp_path / "cards", name)
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        svc = w.window.service(ns)
        w.run(w.window.extract_input_var.set, card)
        monkeypatch.setattr(svc, "_refuse_off", lambda *a: True)            # stop right after the card check
        w.run(svc._start_async)
        assert getattr(w.window, var).get() == card
