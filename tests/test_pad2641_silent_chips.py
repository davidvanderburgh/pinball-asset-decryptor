"""PAD-2641: a Pinball 2000 chip set without the sound board's flash plays in
silence, and the Emulate tab says so."""

import os
import subprocess
import sys
import zipfile

import pytest

from pinball_decryptor.plugins.pinball2000 import machine
from pinball_decryptor.webui import emulate_pinball2000_core as core
from tests.test_pad2571_pinball2000 import made, one_process  # noqa: F401 - fixtures
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NS = "emulate_pinball2000"


@pytest.fixture
def chipset(tmp_path, made, monkeypatch):  # noqa: F811
    monkeypatch.setattr(machine, "GAME_CHIP", 64)

    def write(name, leave_out=(), numbers=("u100", "u101"), **more):
        path = tmp_path / name
        with zipfile.ZipFile(path, "w") as z:
            for kind, data in made.items():
                if kind not in leave_out:
                    z.writestr("snd_%s.bin" % kind, bytes(data))
            for n in numbers:
                z.writestr("rfm_%s.rom" % n, n.encode() * 16)
            for n, data in more.items():
                z.writestr(n + ".rom", data)
        return str(path)
    return write


def test_only_a_whole_machine_without_its_flash_is_silent(chipset, made):  # noqa: F811
    assert not machine.no_flash(chipset("whole.zip"))
    assert machine.no_flash(chipset("silent.zip", ["flash"]))
    # the flash a game update brings plays too
    assert not machine.no_flash(chipset(
        "update.zip", ["flash"], pin2000_50070_0160_sf=bytes(made["flash"])))
    # a file of the right size that is no flash does not
    assert machine.no_flash(chipset("blank.zip", ["flash"], u100_28f800=b"\xff" * 0x100000))
    # sound chips alone can't be played, so there is nothing to say
    assert not machine.no_flash(chipset("chips.zip", ["flash"], numbers=()))


def test_the_tab_says_it_for_the_picked_file_and_the_running_game(tmp_path, chipset, monkeypatch):
    monkeypatch.setattr(core, "can_run", lambda: True)
    silent, whole = chipset("silent.zip", ["flash"]), chipset("whole.zip")
    with web_app(tmp_path, mfr="pinball2000") as w:
        svc, var = w.window.service(NS), w.window.pinball2000_emulate_file_var

        def note(path, **info):
            var.set(path)
            svc._apply(dict({"wsl": "1", "running": "0"}, **info))
            return w.state(NS)["title_note"]
        assert "28F800" in note(silent)
        assert note(whole) == "" and note("") == ""
        # while a game runs the note is about that one, not the picked file
        assert note(silent, running="1", flash="1") == ""
        assert note(whole, running="1", flash="0") == core.NO_FLASH


def test_a_zip_mended_in_place_is_read_again(chipset):
    path = chipset("mine.zip", ["flash"])
    assert core.flash_note(path) == core.NO_FLASH
    chipset("mine.zip")
    assert core.flash_note(path) == ""


@pytest.mark.skipif(sys.platform == "win32", reason="the rig's shell scripts run in Linux")
@pytest.mark.parametrize("flash,log,said", [
    (True, "x pulse: playing on unix:/p", "flash=1 speakers=playing"),
    (False, "x pulse: playing on unix:/p\nx pulse: gone - the sound is dropped, retrying",
     "flash=0 speakers=dropped"),
    (True, None, "flash=1 speakers=off")])
def test_the_status_tells_the_silences_apart(tmp_path, flash, log, said):
    rig, build = tmp_path / "rig0", tmp_path / "cache" / "b"
    (build / "swe1").mkdir(parents=True)
    rig.mkdir()
    if flash:
        (build / "swe1" / "28f800.rom").write_bytes(b"x")
    if log is not None:
        (rig / "audio.log").write_text(log + "\n")
    (rig / "build").write_text(str(build) + "\n")
    (rig / "game.pid").write_text("%d\n" % os.getpid())
    out = subprocess.run(["bash", os.path.join(ROOT, "tools", "p2k_emu", "status.sh")],
                         env=dict(os.environ, P2K_ROOT=str(tmp_path), PAD_SLOT="0"),
                         capture_output=True, text=True).stdout.split()
    assert " ".join(x for x in out if x.startswith(("flash=", "speakers="))) == said
