"""PAD-1955: the JJP emulator lets the game draw on the graphics card.

The proof that a game draws there is a rig run (the ticket's record).  These
pin the parts that must not drift: the launch asks jjpgpu.sh and only passes on
what it prints, the teardown takes the bind out, and with the card switched off
or absent nothing at all is set, so the game runs in software as before.
"""
import os
import py_compile
import shutil
import subprocess
import sys

import pytest

EMU = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "jjp_emu")


def _read(name):
    with open(os.path.join(EMU, name), encoding="utf-8") as f:
        return f.read()


def test_the_launch_passes_on_only_what_the_check_prints():
    run = _read("run_game.sh")
    assert 'bash "$HERE/jjpgpu.sh"' in run
    # the check's export line reaches the game's own shell, after the image's setenv.sh
    body = run[run.index("RUN='"):]
    assert body.index(". $JJPEDIR/setenv.sh") < body.index("\"$GPU_ENV\"") < body.index("./game")
    # run_game.sh itself never names the driver: no card, no setting
    assert "GALLIUM_DRIVER" not in run


def test_the_check_sets_the_driver_and_the_library_path_and_nothing_else():
    gpu = _read("jjpgpu.sh")
    line = [ln for ln in gpu.splitlines() if ln.startswith("ENV_LINE=")][0]
    assert "GALLIUM_DRIVER=d3d12" in line
    assert "/usr/lib/wsl/lib" in line
    assert "${LD_LIBRARY_PATH:+$LD_LIBRARY_PATH:}" in line      # added to the image's own, never replacing it
    assert line.count("export ") == 2
    # yes only on a D3D12 renderer from the check inside the jail
    assert "D3D12*)" in gpu and "jjpglprobe.py" in gpu and "chroot" in gpu


def test_the_teardown_takes_the_bind_out_before_the_jail_goes():
    un = _read("unjail.sh")
    assert un.index('jjpgpu.sh" --unbind') < un.index('umount -l "$JJP_JAIL" ')


def test_the_check_inside_the_jail_is_plain_python():
    # the images have Python 3.9: no syntax newer than that, nothing imported but the standard library
    py_compile.compile(os.path.join(EMU, "jjpglprobe.py"), doraise=True)
    src = _read("jjpglprobe.py")
    imports = [ln.split()[1] for ln in src.splitlines() if ln.startswith("import ")]
    assert imports == ["ctypes", "sys"]
    assert "match " not in src and ":=" not in src
    assert "XMapWindow" not in src              # its window never shows on the game's screen


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="the rig's scripts run in Linux")
@pytest.mark.parametrize("env,why", [({"PAD_JJP_GPU": "0"}, "PAD_JJP_GPU=0"),
                                     ({}, "")])
def test_switched_off_or_with_no_card_it_sets_nothing(tmp_path, env, why):
    # an empty jail: no d3d12 driver in it, so even on a PC with a card the answer is software
    jail = tmp_path / "jail"
    jail.mkdir()
    e = dict(os.environ, JJP_JAIL=str(jail), JJP_BASE=str(tmp_path / "base"), HOME=str(tmp_path))
    e.pop("PAD_JJP_GPU", None)
    e.update(env)
    r = subprocess.run(["bash", os.path.join(EMU, "jjpgpu.sh")], env=e, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0
    assert r.stdout.strip() == ""
    assert "drawing: software" in r.stderr
    assert why in r.stderr
    assert not (jail / "usr").exists() or not os.path.ismount(str(jail / "usr" / "lib" / "wsl"))
