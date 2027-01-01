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
        "fifo /run/pad-speaker.pcm", "state /run/pad-speaker.state", "name Godzilla", "screen", "only"]
    for n in ("shairport-sync", "dlna-speaker"):                    # AirPlay, and Android (PAD-2802)
        assert hashlib.sha256(body[n]).hexdigest() == SPK.HASHES["armv7/" + n]
        assert body[n][:4] == b"\x7fELF"
    assert b"\r" not in body["speaker.sh"] + body["speaker.cfg"]


def test_a_changed_receiver_is_refused(tmp_path, monkeypatch):
    (tmp_path / "armv7").mkdir()
    (tmp_path / "armv7" / "shairport-sync").write_bytes(b"not it")
    (tmp_path / "speaker.sh").write_bytes(b"#!/bin/sh\n")
    monkeypatch.setattr(SPK, "_resources", lambda: str(tmp_path))
    with pytest.raises(SPK.SpeakerError):
        SPK.payload()
    with pytest.raises(SPK.SpeakerError):
        SPK.payload("aarch64")


def _mode_install():
    import importlib.util
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, "tools", "spike2_emu", "mode_install.py")
    spec = importlib.util.spec_from_file_location("mode_install", path)
    mi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mi)
    return mi, os.path.dirname(path)


def test_the_card_tools_know_the_speakers_files():
    mi, d = _mode_install()
    modes = dict(mi.EXTRA_FILES)
    assert modes["speaker.cfg"] == 0o100644 and modes["speaker.sh"] == modes["shairport-sync"] == modes["dlna-speaker"] == 0o100755
    assert "speaker.cfg" in mi.STANDALONE_FILES and "speaker.sh" not in mi.STANDALONE_FILES
    for sh in ("cardmodes.sh", "tryit.sh"):
        with open(os.path.join(d, "modes", sh), encoding="utf-8") as f:
            text = f.read()
        assert all(n in text for n in ("speaker.cfg", "speaker.sh", "shairport-sync", "dlna-speaker")), sh


def test_a_card_with_nothing_else_carries_the_runtime_and_the_speaker(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import mode_write as MW
    monkeypatch.setattr(MW, "find_port", lambda prof, elf: MP.port_path(prof))
    prof = next(p for p in MP.profiles().values() if MP.port_path(p).endswith("godzilla_le-1.16.port"))
    plan = MW.speaker_plan(str(tmp_path), b"elf", prof)
    MW.speaker_into(plan, None, str(tmp_path / "scratch"), "Godzilla", only=True)
    assert plan.port == MP.port_path(prof)
    assert [os.path.basename(p) for p in plan.speaker_files] == ["speaker.cfg", "shairport-sync", "dlna-speaker", "speaker.sh"]
    assert open(plan.speaker_files[0]).read().endswith("only\n")
    assert any(x.startswith("speaker: while no game is on") and x.endswith('"Godzilla"') for x in plan.lines)


def test_the_name_on_the_card_is_the_owners_or_the_games(tmp_path):
    proj = str(tmp_path)
    prof = next(p for p in MP.profiles().values() if MP.port_path(p).endswith("godzilla_le-1.16.port"))
    SPK.save(proj, True, "Bar")
    assert MS.card_name(proj, prof) == "Bar"
    SPK.save(proj, True, "")
    assert MS.card_name(proj, prof) == "Godzilla"


def test_the_build_gate(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import engine as E, mode_write as MW, score_feed as SF
    prof = next(p for p in MP.profiles().values() if MP.port_path(p).endswith("godzilla_le-1.16.port"))
    monkeypatch.setattr(MW, "host_refusal", lambda: "")
    monkeypatch.setattr(SF, "project_title", lambda project, probe=False: prof)
    proj, said = str(tmp_path), []
    log = lambda text, *a: said.append(text)
    yes, no = (lambda: (True, "")), (lambda: (False, "no tools"))
    assert E._speaker_for_build(proj, False, log, yes) == (None, "") and said == []         # not asked for: not a word
    SPK.save(proj, True, "Bar")
    assert E._speaker_for_build(proj, False, log, yes) == (prof, "Bar") and '"Bar"' in said.pop() and not said
    assert E._speaker_for_build(proj, True, log, yes) == (None, "") and "direct-SD" in said.pop()
    assert E._speaker_for_build(proj, False, log, no) == (None, "") and "no tools" in said.pop()
    monkeypatch.setattr(SPK, "HASHES", dict(SPK.HASHES, **{"armv7/dlna-speaker": "0" * 64}))
    assert E._speaker_for_build(proj, False, log, yes) == (None, "") and "install the app again" in said.pop()
