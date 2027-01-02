"""PAD-2799: the machine as a speaker on Stern Spike 3 and Jersey Jack: the receivers for their processors, the Jersey Jack
title's speaker.cfg, and the Speaker page on both."""
import hashlib
import importlib.util
import os
import struct

import pytest

from pinball_decryptor.core import speaker as SPK, staged_modes as SM
from pinball_decryptor.plugins.jjp import custom_modes as CM, machine_speaker as JS
from pinball_decryptor.plugins.stern import machine_speaker as MS
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, "pinball_decryptor", "resources", "speaker")
GNR = "GunsNRoses-v03.03"


def _tool():
    spec = importlib.util.spec_from_file_location("mkjjpmodes", os.path.join(ROOT, "tools", "jjp_emu", "mkjjpmodes.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def jjp(tmp_path, monkeypatch):
    monkeypatch.setattr(CM, "modes_root", lambda: str(tmp_path / "modes"))
    proj = tmp_path / "project"
    proj.mkdir()
    return str(proj)


def _cfg():
    with open(os.path.join(CM.title_dir(GNR), "speaker.cfg"), encoding="utf-8") as f:
        return f.read()


@pytest.mark.parametrize("cpu, machine", [("armv7", 40), ("aarch64", 183), ("x86_64", 62)])
def test_every_receiver_is_the_pinned_static_program_of_its_processor(cpu, machine):
    for n in ("shairport-sync", "dlna-speaker", "bt-speaker"):
        with open(os.path.join(RES, cpu, n), "rb") as f:
            d = f.read()
        assert d[:4] == b"\x7fELF" and struct.unpack_from("<H", d, 18)[0] == machine, n
        assert hashlib.sha256(d).hexdigest() == SPK.HASHES["%s/%s" % (cpu, n)], n


def test_a_spike_3_card_gets_the_64_bit_receivers_and_the_games_own_bluetooth(tmp_path):
    elf = b"\x7fELF\x02\x01\x01" + bytes(9) + struct.pack("<HH", 2, 183) + bytes(64)
    assert MS.cpu_of(elf) == "aarch64"
    opts = {"bluetooth": True, "screen": True}
    assert "\nbluetooth game\n" in MS.cfg_text("Den", elf, False, opts)
    arm = b"\x7fELF\x01\x01\x01" + bytes(9) + struct.pack("<HH", 2, 40) + bytes(64)
    assert "\nbluetooth\n" in MS.cfg_text("Den", arm, False, opts)


def test_the_jersey_jack_folder_follows_the_project(jjp):
    SPK.save(jjp, True, "Game room")
    said = []
    assert JS.sync(GNR, jjp, lambda t, k=None: said.append((t, k))) is True
    assert said and said[0][1] == "success" and '"Game room"' in said[0][0]
    words = _cfg().splitlines()
    assert "fifo /run/pad-speaker.pcm" in words and "name Game room" in words
    SPK.save(jjp, False, "Game room")
    assert JS.sync(GNR, jjp) is False and _cfg() == JS.OFF_TEXT


def test_a_project_that_never_had_a_speaker_makes_no_folder(jjp):
    assert JS.sync(GNR, jjp) is False
    assert not os.path.exists(os.path.join(CM.modes_root(), GNR, "speaker.cfg"))


def test_an_unknown_build_is_said_and_gets_nothing(jjp):
    SPK.save(jjp, True, "")
    said = []
    assert JS.sync("", jjp, lambda t, k=None: said.append((t, k))) is False
    assert said == [(JS.NOT_KNOWN, "warning")]


@pytest.mark.parametrize("bluetooth", [False, True])
def test_the_receivers_go_with_the_folder_only_while_it_is_on(jjp, bluetooth):
    mk = _tool()
    folder = CM.title_dir(GNR, seed=True)
    cfg = os.path.join(folder, "speaker.cfg")
    assert mk.speaker_files(folder) == []
    with open(cfg, "w", encoding="utf-8", newline="\n") as f:
        f.write(JS.cfg_text("Den", {"bluetooth": bluetooth, "screen": True}))
    got = dict(mk.speaker_files(folder))
    assert set(got) == {"speaker.cfg", "speaker.sh", "shairport-sync", "dlna-speaker"} | ({"bt-speaker"} if bluetooth else set())
    assert all(os.path.isfile(p) for p in got.values()) and "x86_64" in got["dlna-speaker"]
    with open(cfg, "w", encoding="utf-8", newline="\n") as f:
        f.write(JS.OFF_TEXT)
    assert [n for n, _p in mk.speaker_files(folder)] == ["speaker.cfg"]


def test_a_write_says_the_speaker_goes_on_and_an_off_one_is_not_named(tmp_path):
    (tmp_path / "speaker.cfg").write_bytes(JS.cfg_text("Den", {"bluetooth": False, "screen": True}).encode())
    assert SM._speaker_on(str(tmp_path / "speaker.cfg"))
    (tmp_path / "speaker.cfg").write_bytes(JS.OFF_TEXT.encode())
    assert not SM._speaker_on(str(tmp_path / "speaker.cfg"))


def test_only_titles_whose_games_it_cannot_see_end_are_refused():
    labels = [n[:-5] for n in os.listdir(CM.ports_dir()) if not n.endswith(".live.json") and CM.load_port(n[:-5])]
    assert len(labels) > 8
    refused = {n for n in labels if JS.title_refusal(n)}
    assert {n.split("-")[0] for n in refused} == {"Avatar", "HarryPotter", "Sonic"}
    assert all("cannot see when its games end" in JS.title_refusal(n) for n in refused)
    assert not JS.title_refusal(GNR) and JS.title_name(GNR) == "Guns N' Roses"


def test_the_page_on_a_jersey_jack_project(tmp_path, monkeypatch):
    monkeypatch.setattr(CM, "modes_root", lambda: str(tmp_path / "modes"))
    with web_app(tmp_path, mfr="jjp") as w:
        w.call("network.open_sub", "speaker")
        w.drain()
        st = w.state("network")["speaker"]
        assert st and st["missing"] and st["on"] is False
        assert "own" in st["bt_needs"]
        assert "speaker" in [x["key"] for x in w.state("network")["subs"]]


def test_spike_3_has_the_page_and_says_its_own_bluetooth_does(tmp_path):
    with web_app(tmp_path, mfr="stern", era="spike3") as w:
        w.call("network.open_sub", "speaker")
        w.drain()
        st = w.state("network")["speaker"]
        assert st and "own" in st["bt_needs"] and "speaker" in [x["key"] for x in w.state("network")["subs"]]


def test_the_script_marks_phones_as_trusted_only_where_start_up_forgets_the_others():
    with open(os.path.join(RES, "speaker.sh"), encoding="utf-8") as f:
        sh = f.read()
    assert "grep -q Trusted=true /etc/init.d/S40bluetoothd" in sh and '"$bt" $trust -a "$name"' in sh
