"""The macOS app carries its own DCSExplorer, so DCS-era Williams games and
Cactus Canyon give their sounds on a Mac (PAD-2648)."""

import os
import re
import subprocess
import sys
import wave
import zipfile

import pytest

from pinball_decryptor.core import executor as EX
from pinball_decryptor.core import payloads
from pinball_decryptor.plugins.cgc import cc_dcs
from pinball_decryptor.plugins.williams import dcs_decode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "installer", "build_mac_dcsexplorer.sh")
SHIM = os.path.join(ROOT, "tools", "dcsexplorer_macos", "shim")


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def mac(monkeypatch, tmp_path):
    """The frozen macOS app with no DCS tool on PATH; any download fails."""
    monkeypatch.delenv("PAD_DCSEXPLORER_DIR", raising=False)
    monkeypatch.delenv("PAD_NO_TOOL_DOWNLOAD", raising=False)
    monkeypatch.setattr(sys, "platform", "darwin")
    contents = tmp_path / "Pinball Asset Decryptor.app" / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    exe = contents / "MacOS" / "Pinball Asset Decryptor"
    exe.write_text("")
    monkeypatch.setattr(EX.sys, "frozen", True, raising=False)
    monkeypatch.setattr(EX.sys, "executable", str(exe))
    monkeypatch.setattr(EX.sys, "_MEIPASS", str(contents / "Frameworks"),
                        raising=False)
    for name, value in (("_dcs_explorer_path", None),
                        ("_dcs_encoder_path", None),
                        ("_tool_problem", None), ("_is_dcs_cache", {})):
        monkeypatch.setattr(dcs_decode, name, value)
    monkeypatch.setattr(dcs_decode.shutil, "which", lambda name: None)

    def no_net(*a, **k):
        raise AssertionError("a Mac must not download a Windows program")
    monkeypatch.setattr(payloads, "ensure_cached", no_net)
    return contents


def _ship(contents):
    d = contents / "Frameworks" / "dcsexplorer"
    d.mkdir(parents=True)
    (d / "DCSExplorer").write_text("")
    return str(d / "DCSExplorer")


def test_the_app_uses_the_copy_inside_it(mac, monkeypatch):
    want = _ship(mac)
    # ... ahead of one on PATH, which may be any version
    monkeypatch.setattr(dcs_decode.shutil, "which", lambda name: "/other")
    assert dcs_decode.find_dcs_explorer() == want
    assert dcs_decode.tool_problem() is None


def test_path_still_works_without_the_apps_copy(mac, monkeypatch):
    monkeypatch.setattr(dcs_decode.shutil, "which",
                        lambda name: "/opt/x/DCSExplorer")
    assert dcs_decode.find_dcs_explorer() == "/opt/x/DCSExplorer"


def test_missing_from_the_app_says_install_again(mac, monkeypatch):
    assert dcs_decode.find_dcs_explorer() is None
    assert "Install PAD again" in dcs_decode.tool_problem()
    monkeypatch.setattr(EX.sys, "frozen", False)
    assert "build_mac_dcsexplorer.sh" in dcs_decode.missing_tool_message(
        "DCSExplorer")


def test_the_mac_has_no_encoder_and_says_so(mac):
    _ship(mac)
    assert dcs_decode.find_dcs_encoder() is None
    assert "no DCSEncoder for the Mac" in dcs_decode.missing_tool_message(
        "DCSEncoder")


def _wav(path, value):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(31250)
        w.writeframes(bytes([value, 0]) * 64)


def test_mac_write_only_complains_about_a_sound_that_changed(
        mac, monkeypatch, tmp_path):
    """Extract now leaves dcs_audio/ WAVs on a Mac.  Writing the card with
    none of them touched must not ask for the encoder a Mac does not have."""
    _ship(mac)
    rom = tmp_path / "rom"
    streams = tmp_path / "dcs_audio"
    rom.mkdir()
    streams.mkdir()
    for n in ("s2.rom", "s3.rom"):
        (rom / n).write_bytes(b"\0" * 16)
    name = "st__0001_01_00001234.wav"
    _wav(streams / name, 1)

    def decode(cmd, timeout):
        out = next(a for a in cmd if a.startswith("--extract-streams="))
        _wav(os.path.join(os.path.dirname(out.split("=", 1)[1]), name), 1)
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(cc_dcs, "_run", decode)
    assert cc_dcs.repack(str(rom), str(streams), str(rom)) == {
        "modified_count": 0, "total": 1}
    _wav(streams / name, 2)
    with pytest.raises(cc_dcs.DcsRepackError, match="no DCSEncoder for the Mac"):
        cc_dcs.repack(str(rom), str(streams), str(rom))


def test_the_dmg_build_makes_and_carries_it():
    sh = _read("installer", "build_macos.sh")
    built = sh.index('build_mac_dcsexplorer.sh" "$DCSX_DIR"')
    for row in ('--add-binary "$DCSX_DIR/DCSExplorer:dcsexplorer"',
                '--add-data "$DCSX_DIR/LICENSE:dcsexplorer"',
                '--add-data "$DCSX_DIR/SOURCE:dcsexplorer"'):
        assert sh.index(row) > built
    # The finished app's copy is run before the DMG is made.
    assert "Contents/Frameworks/dcsexplorer/DCSExplorer" in sh


def test_built_from_the_source_of_the_version_windows_downloads():
    sh = _read("installer", "build_mac_dcsexplorer.sh")
    ver = re.search(r"^VER=(\S+)$", sh, re.M).group(1)
    assert "/download/%s/" % ver in payloads.HOST_PAYLOADS["DCSExplorer"].url
    # github.com/mjrgh/DCSExplorer's tag v1.1
    assert "\nCOMMIT=96d6b1329a11d52f8876cab0505e2d666984dacf\n" in sh
    assert "DCSEncoder" not in sh
    with open(SCRIPT, "rb") as f:
        assert b"\r" not in f.read()


def test_the_mac_port_is_credited():
    for text in (_read("README.md"), _read("installer",
                                           "build_mac_dcsexplorer.sh")):
        assert "Kyle" in text and "github.com/sowoky" in text
    assert sorted(os.listdir(SHIM)) == [
        "HiResTimer.h", "SimpleWindowsAudio.h", "Windows.h", "conio.h"]
    for n in os.listdir(SHIM):
        assert "Kyle (github.com/sowoky)" in _read(
            "tools", "dcsexplorer_macos", "shim", n)


@pytest.mark.skipif(not os.environ.get("PAD_DCSEXPLORER_DIR"),
                    reason="the macOS CI run sets PAD_DCSEXPLORER_DIR to the "
                           "tool build_mac_dcsexplorer.sh built")
def test_ci_the_built_tool_runs_and_reads_a_rom_zip(tmp_path):
    """On a real Mac: PAD finds the tool the DMG build makes, it starts, and
    it opens a zip and turns down what is not a sound ROM set."""
    exe = dcs_decode._locate("DCSExplorer", False, None)
    assert exe == os.path.join(os.environ["PAD_DCSEXPLORER_DIR"],
                               "DCSExplorer")
    z = tmp_path / "junk.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
        f.writestr("u2.rom", bytes(range(256)) * 2048)
    p = subprocess.run([exe, "--info", str(z)], capture_output=True,
                       text=True, stdin=subprocess.DEVNULL, timeout=60)
    assert "could be identified as ROM U2" in p.stdout + p.stderr
    assert "U2 Signature:" not in p.stdout + p.stderr
