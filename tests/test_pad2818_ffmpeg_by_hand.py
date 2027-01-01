"""PAD-2818: an ffmpeg installed by hand is seen.

install_prerequisites.ps1 asked ``ffplay --version``, which the ffmpeg family
answers with an error, so it could never find one: with winget failing it said
[MISSING] however well the user had installed it.  And the download unpacks to
a folder named after its version, which neither it nor the app searched.

The PowerShell tests run the script's own functions against a stand-in ffplay
that, like the real one, only accepts a single-dash ``-version``.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import pinball_decryptor.core.audio as audio

PS1 = Path(__file__).resolve().parents[1] / "installer" / "install_prerequisites.ps1"
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows installer")

FUNCTIONS = ("Get-FfmpegFolders", "Find-HostTool", "Find-AppFfmpeg",
             "Write-HostToolFailed")


def _functions():
    src = PS1.read_text(encoding="utf-8-sig")
    out = []
    for name in FUNCTIONS:
        m = re.search(r"^function %s\b.*?^\}" % re.escape(name), src, re.S | re.M)
        assert m, name
        out.append(m.group(0))
    return "\n".join(out)


@pytest.fixture(scope="session")
def fake_tool(tmp_path_factory):
    """A real .exe that exits 0 for ``-version`` and 1 for anything else."""
    exe = tmp_path_factory.mktemp("fake") / "tool.exe"
    code = ("public class P { public static int Main(string[] a) { "
            "return a.Length == 1 && a[0] == \"-version\" ? 0 : 1; } }")
    r = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "Add-Type -TypeDefinition '%s' -OutputAssembly '%s' "
         "-OutputType ConsoleApplication" % (code, exe)],
        capture_output=True, text=True, timeout=120)
    assert exe.is_file(), r.stderr
    return exe


def _run(tmp_path, body):
    """Run *body* after the script's functions, on a PC with no ffmpeg but
    what the test put under *tmp_path*."""
    script = tmp_path / "harness.ps1"
    script.write_text(
        _functions().replace('"C:\\")', '"%s")' % (tmp_path / "c"))
        + "\nfunction Write-OK($n) { \"OK=$n\" }\n"
          "function Write-FAIL($n) { \"FAIL=$n\" }\n" + body,
        encoding="utf-8-sig")
    env = dict(os.environ, LOCALAPPDATA=str(tmp_path / "local"),
               USERPROFILE=str(tmp_path / "user"),
               ChocolateyInstall=str(tmp_path / "choco"),
               ProgramFiles=str(tmp_path / "pf"),
               PATH=os.path.join(os.environ["SystemRoot"], "System32"))
    env["ProgramFiles(x86)"] = str(tmp_path / "pf86")
    ps = shutil.which("powershell")
    r = subprocess.run([ps, "-NoProfile", "-ExecutionPolicy", "Bypass",
                        "-File", str(script)],
                       capture_output=True, text=True, timeout=120, env=env)
    return r.stdout


def _put(tool, *parts):
    dst = Path(*parts)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(tool, dst)
    return dst


@windows_only
@pytest.mark.parametrize("where", [
    "ffmpeg/bin", "ffmpeg-9.1-full_build/bin",
    "ffmpeg/ffmpeg-9.1-full_build/bin",
    "ffmpeg-release-full/ffmpeg-9.1-full_build/bin"])
def test_installer_finds_a_hand_unpacked_build(tmp_path, fake_tool, where):
    exe = _put(fake_tool, tmp_path, "c", where, "ffplay.exe")
    assert "FOUND=%s" % exe in _run(tmp_path, '"FOUND=" + (Find-HostTool "ffplay")')


@windows_only
def test_installer_finds_none_when_there_is_none(tmp_path):
    out = _run(tmp_path, '"FOUND=[" + (Find-HostTool "ffplay") + "]"')
    assert "FOUND=[]" in out


FAILED = ('Write-HostToolFailed @{ command="ffmpeg"; label="ffmpeg + ffplay"; '
          'manualUrl="https://example.invalid/" }')


@windows_only
def test_failed_install_is_not_missing_when_the_app_has_its_own(tmp_path, fake_tool):
    _put(fake_tool, tmp_path, "python/Lib/site-packages/imageio_ffmpeg/binaries",
         "ffmpeg-win-x86_64-v7.1.exe")
    out = _run(tmp_path, FAILED)
    assert "OK=ffmpeg (PAD's own copy)" in out and "FAIL=" not in out


@windows_only
def test_failed_install_without_one_says_where_to_unpack(tmp_path):
    out = _run(tmp_path, FAILED)
    assert "FAIL=ffmpeg + ffplay" in out
    assert r"Unpack it into C:\ffmpeg" in out


def test_host_tools_are_only_probed_through_the_finder():
    src = PS1.read_text(encoding="utf-8-sig")
    assert "$probeCmd --version" not in src
    assert src.count("Find-HostTool $probeCmd") == 2


@windows_only
@pytest.mark.parametrize("where", [
    "ffmpeg-9.1-full_build/bin", "ffmpeg/ffmpeg-9.1-full_build/bin"])
def test_app_finds_a_hand_unpacked_build(tmp_path, monkeypatch, where):
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    exe = tmp_path / where / "ffmpeg.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"x")
    cands = [os.path.normpath(c) for c in audio._ffmpeg_candidates("ffmpeg")]
    assert str(exe) in cands
