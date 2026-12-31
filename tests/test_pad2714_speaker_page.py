"""PAD-2714: the machine as a speaker: the Network tab's Speaker page, the project's setting, and what a card gets."""
import hashlib
import os

import pytest

from pinball_decryptor.core import speaker as SPK
from pinball_decryptor.plugins.stern import machine_speaker as MS, mode_project as MP
from tests.webui_harness import web_app


def _page(w, proj):
    from tests.test_webui_modes import _project
    _project(w, proj)
    w.call("network.open_sub", "speaker")
    w.drain()
    return w.state("network")


@pytest.fixture
def godzilla(tmp_path):
    from tests.test_webui_modes import _card_project
    proj = str(_card_project(tmp_path / "le", "godzilla_le-1_16_0.raw"))
    with web_app(tmp_path, mfr="stern") as w:
        _page(w, proj)
        yield w, proj


def _dot(w):
    return next(x for x in w.state("network")["subs"] if x["key"] == "speaker")["on"]


def test_the_tick_and_the_name_are_kept_with_the_project(godzilla):
    w, proj = godzilla
    st = w.state("network")["speaker"]
    assert st["on"] is False and st["missing"] == "" and st["shown"] == "Godzilla" and not _dot(w)
    assert w.call("network.speaker_on", True)
    assert w.state("network")["speaker"]["on"] and _dot(w) and SPK.load(proj) == (True, "")
    assert w.call("network.speaker_name", "  Game room ")
    assert SPK.load(proj) == (True, "Game room") and MS.card_name(proj, None) == "Game room"
    assert w.call("network.speaker_on", False) is True
    assert SPK.load(proj) == (False, "Game room") and not _dot(w)     # the name is there for the next time
    assert w.call("network.speaker_name", "") and SPK.load(proj) == (False, "")


def test_a_name_that_cannot_go_out_is_refused_and_said(godzilla):
    w, proj = godzilla
    w.call("network.speaker_on", True)
    assert w.call("network.speaker_name", "100% loud") is False
    st = w.state("network")["speaker"]
    assert st["note_kind"] == "err" and "%" in st["note"] and SPK.load(proj) == (True, "")
    w.call("network.speaker_name", "Loud")
    assert w.state("network")["speaker"]["note"] == ""


def test_the_write_tab_says_the_speaker_goes_on(godzilla):
    from pinball_decryptor.webui import write_settings as WS
    w, proj = godzilla
    assert WS._speaker(proj) == ""
    w.call("network.speaker_on", True)
    assert WS._speaker(proj).startswith("Speaker: ")


def test_without_a_project_the_page_says_what_to_do(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        w.call("network.open_sub", "speaker")
        w.drain()
        why = w.state("network")["speaker"]["missing"]
        assert why.startswith("The speaker is saved with a project.") and why.endswith("set it up here.")
        assert w.call("network.speaker_on", True) is False


@pytest.mark.parametrize("mfr,era", [("jjp", None), ("stern", "spike3"), ("stern", "spike1"), ("stern", "sam")])
def test_other_machines_have_no_speaker_page(tmp_path, mfr, era):
    with web_app(tmp_path, mfr=mfr, **({"era": era} if era else {})) as w:
        w.call("network.open_sub", "")
        w.drain()
        assert not w.state("network").get("speaker")
        assert "speaker" not in [x["key"] for x in w.state("network")["subs"]]


def test_every_port_of_the_app_can_tell_when_no_game_is_on():
    import glob
    ports = glob.glob(os.path.join(os.path.dirname(MP.port_path(MP.GODZILLA_PRO_1_15)), "*.port"))
    assert len(ports) > 60
    assert [p for p in ports if not MS.port_ok(MP.read_port(p))] == []


@pytest.mark.parametrize("name,ok", [("", True), ("Zoë's room", True), ("a%nb", False), ("x" * 50, True), ("x" * 51, False),
                                     ("é" * 26, False), ("a\nb", False)])
def test_name_rules(name, ok):
    assert (SPK.name_problem(name) == "") is ok


def test_shown_name_always_fits_and_is_never_empty():
    assert SPK.shown_name("", "") == "Pinball"
    assert SPK.shown_name(" My  game ", "Jaws") == "My game"
    assert len(SPK.shown_name("é" * 40).encode()) <= SPK.NAME_MAX


def test_the_files_a_card_gets(tmp_path):
    out = MS.write_files(str(tmp_path / "x"), "Godzilla", None, True)
    assert [os.path.basename(p) for p in out][0] == "speaker.cfg"
    body = {os.path.basename(p): open(p, "rb").read() for p in out}
    assert body["speaker.cfg"].decode().splitlines()[1:] == [
        "fifo /run/pad-speaker.pcm", "state /run/pad-speaker.state", "name Godzilla", "only"]
    assert hashlib.sha256(body["shairport-sync"]).hexdigest() == SPK.HASHES["armv7/shairport-sync"]
    assert body["shairport-sync"][:4] == b"\x7fELF" and b"\r" not in body["speaker.sh"] + body["speaker.cfg"]


def test_a_changed_receiver_is_refused(tmp_path, monkeypatch):
    (tmp_path / "armv7").mkdir()
    (tmp_path / "armv7" / "shairport-sync").write_bytes(b"not it")
    (tmp_path / "speaker.sh").write_bytes(b"#!/bin/sh\n")
    monkeypatch.setattr(SPK, "_resources", lambda: str(tmp_path))
    with pytest.raises(SPK.SpeakerError):
        SPK.payload()
    with pytest.raises(SPK.SpeakerError):
        SPK.payload("aarch64")
