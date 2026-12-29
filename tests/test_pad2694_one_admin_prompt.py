"""PAD-2694: the JJP install stick asks for administrator access once, at the
start.

The boot code used to be a second prompt after the whole copy.  A user had
walked away by then, Windows closed the prompt unanswered after two minutes and
the finished copy ended in an error about syslinux."""
import os
import stat
import subprocess
import sys

import pytest

from pinball_decryptor.core import admin
from pinball_decryptor.core.pipeline_base import PipelineError
from pinball_decryptor.plugins.jjp import usbstick
from pinball_decryptor.webui.tabs import vpx

DEVICE = r"\\.\PHYSICALDRIVE9"
TOOL = "utils/win64/syslinux64.exe"
C32 = "syslinux/ldlinux.c32"
SYS = "syslinux/ldlinux.sys"
FILES = {C32: b"the ISO's c32", "syslinux/syslinux.cfg": b"cfg",
         "live/vmlinuz": b"k" * 900, TOOL: b"MZ tool",
         "home/partimag/a/sda3.aa": b"A" * 5000}


def _iso(root, files):
    for rel, data in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return root


@pytest.fixture
def rig(tmp_path, monkeypatch):
    """Runs the stick maker as on Windows, with a folder as the stick and the
    administrator step played by the test."""
    stick = tmp_path / "stick"
    stick.mkdir()

    class Rig:
        steps, declined = [], False
        root = stick
        iso = _iso(tmp_path / "iso", FILES)

        def boot_code(self):
            """What syslinux64.exe leaves: its own c32, all read-only."""
            for rel, data in ((SYS, b"loader"), (C32, b"the tool's own c32")):
                path = stick / rel
                path.parent.mkdir(exist_ok=True)
                if path.exists():
                    path.chmod(stat.S_IWRITE | stat.S_IREAD)
                path.write_bytes(data)
                path.chmod(stat.S_IREAD)

        def run(self, **kw):
            self.steps, self.log, self.phases, self.done = [], [], [], None
            pipe = usbstick.UsbStickPreparePipeline(
                str(self.iso), DEVICE,
                lambda m, _l="": self.log.append(m), self.phases.append,
                lambda *_a: None, lambda ok, msg="": setattr(
                    self, "done", (ok, msg)), **kw)
            pipe.run()
            return self.done

        def on_stick(self):
            return sorted(p.relative_to(stick).as_posix()
                          for p in stick.rglob("*") if p.is_file())

    r = Rig()

    def admin_step(script, timeout=300, log=None, why=""):
        r.steps.append((why, r.on_stick()))
        if r.declined:
            return 1, usbstick._UAC_DECLINED
        if "Clear-Disk" in script:
            for p in stick.rglob("*"):
                if p.is_file():
                    p.chmod(stat.S_IWRITE | stat.S_IREAD)
                    p.unlink()
        if "syslinux64.exe" in script:
            r.boot_code()
            return 0, "LETTER=Q\nSYSLINUX_RC=0"
        return 0, "LETTER=Q"

    def fmt(self, tool=None):
        # the real one, with the drive it names standing for the folder
        real = os.path.isdir
        with monkeypatch.context() as m:
            m.setattr(usbstick.os.path, "isdir",
                      lambda p: p == "Q:\\" or real(p))
            m.setattr(usbstick, "_stick_path", lambda _root, *parts:
                      str(stick.joinpath(*parts)))
            assert usbstick.format_stick_windows(DEVICE, self._log,
                                                 tool) == "Q:\\"
        return str(stick)

    P = usbstick.UsbStickPreparePipeline
    monkeypatch.setattr(usbstick.sys, "platform", "win32")
    monkeypatch.setattr(usbstick, "is_device_path", lambda p: True)
    monkeypatch.setattr(usbstick, "_ps_admin", admin_step)
    monkeypatch.setattr(usbstick, "is_admin", lambda: False)
    monkeypatch.setattr(usbstick, "_boot_active", lambda root: True)
    monkeypatch.setattr(P, "_stick_size", lambda self: None)
    monkeypatch.setattr(P, "_find_stick", lambda self: str(stick))
    monkeypatch.setattr(P, "_format_stick", fmt)
    monkeypatch.setattr(P, "_eject_stick", lambda self, root: None)
    yield r
    for p in stick.rglob("*"):
        if p.is_file():
            p.chmod(stat.S_IWRITE | stat.S_IREAD)


def test_one_step_before_anything_is_copied(rig):
    ok, msg = rig.run()
    assert ok, msg
    assert len(rig.steps) == 1
    why, there = rig.steps[0]
    assert "Formatting" in why and "boot code" in why and there == []
    assert any("no more prompts" in m for m in rig.log)
    assert rig.on_stick() == sorted([*FILES, SYS, usbstick.MANIFEST])


def test_the_loaders_own_files_are_never_copied_over(rig):
    assert rig.run()[0]
    assert (rig.root / C32).read_bytes() == b"the tool's own c32"
    assert (rig.root / SYS).read_bytes() == b"loader"


def test_a_loader_file_the_tool_did_not_write_comes_from_the_iso(rig):
    real = rig.boot_code

    def without_c32():
        real()
        (rig.root / C32).chmod(stat.S_IWRITE | stat.S_IREAD)
        (rig.root / C32).unlink()
    rig.boot_code = without_c32
    ok, msg = rig.run()
    assert ok, msg
    assert (rig.root / C32).read_bytes() == b"the ISO's c32"


def test_an_unanswered_prompt_changes_nothing_and_says_why(rig):
    (rig.root / "old.txt").write_bytes(b"old")
    rig.declined = True
    ok, msg = rig.run()
    assert not ok and len(rig.steps) == 1
    assert rig.on_stick() == ["old.txt"]
    assert "2 minutes" in msg and "answer Yes" in msg
    assert "syslinux" not in msg and "Rufus" not in msg


def test_an_update_of_a_finished_stick_asks_nothing(rig):
    assert rig.run()[0]
    (rig.iso / "home/partimag/a/sda3.aa").write_bytes(b"B" * 5000)
    ok, msg = rig.run()
    assert ok, msg
    assert rig.steps == []
    assert any("Copying 1 of 5 files" in m for m in rig.log)
    assert (rig.root / "home/partimag/a/sda3.aa").read_bytes() == b"B" * 5000
    assert (rig.root / C32).read_bytes() == b"the tool's own c32"


def test_a_new_loader_or_a_lost_one_goes_on_before_the_copy(rig):
    assert rig.run()[0]
    (rig.iso / TOOL).write_bytes(b"MZ newer")
    assert rig.run()[0]
    assert len(rig.steps) == 1 and "Formatting" not in rig.steps[0][0]
    (rig.root / SYS).chmod(stat.S_IWRITE | stat.S_IREAD)
    (rig.root / SYS).unlink()
    (rig.iso / "live/vmlinuz").write_bytes(b"n" * 900)
    rig.declined = True
    ok, msg = rig.run()
    # not approved: the stick still is what its list says
    assert not ok and "2 minutes" in msg
    assert usbstick.MANIFEST in rig.on_stick()
    rig.declined = False
    assert rig.run()[0] and len(rig.steps) == 1


def test_the_same_iso_again_writes_the_whole_stick(rig):
    assert rig.run()[0]
    assert rig.run()[0]
    assert len(rig.steps) == 1 and "Formatting" in rig.steps[0][0]


def test_a_failed_boot_code_stops_before_the_copy(rig, monkeypatch):
    monkeypatch.setattr(usbstick, "_ps_admin", lambda *a, **k: (
        0, "LETTER=Q\nBOOTCODE_ERROR=Zugriff verweigert"))
    ok, msg = rig.run()
    assert not ok and rig.on_stick() == []
    assert "not on it yet" in msg and "Zugriff verweigert" in msg


def test_an_iso_without_the_tool_is_only_formatted(rig):
    (rig.iso / TOOL).unlink()
    ok, msg = rig.run()
    assert ok, msg
    assert [w for w, _ in rig.steps] == ["Formatting the stick"]
    assert (rig.root / C32).read_bytes() == b"the ISO's c32"
    assert any("carries no utils/win64" in m for m in rig.log)


def test_both_formats_put_the_boot_code_on():
    tool = r"G:\Guns N' Roses\syslinux64.exe"
    for make in (usbstick._win_format_script, usbstick._win_diskpart_script):
        s = make(3, tool)
        assert s.index("'LETTER='") < s.index("-d syslinux -mafi")
        assert "Guns N'' Roses" in s
        assert "syslinux" not in make(3)


def test_the_register_names_a_declined_prompt_in_any_language():
    assert "declined" in vpx.register_failure(admin.UAC_DECLINED_MARK, None)


# -- real Windows PowerShell; the prompt itself is always a stand-in ---------

windows = pytest.mark.skipif(sys.platform != "win32",
                             reason="Windows PowerShell")


def _stand_in(monkeypatch, body):
    """Everything _ps runs sees this Start-Process, so no prompt can show."""
    real = usbstick._run_cmd

    def run(args, **kw):
        fake = ("function Start-Process { [CmdletBinding()] param($FilePath, "
                "$Verb, [switch]$Wait, $WindowStyle, $ArgumentList) %s }\n"
                % body)
        return real([*args[:-1], fake + args[-1]], **kw)
    monkeypatch.setattr(usbstick, "_run_cmd", run)


@windows
def test_a_closed_prompt_is_known_by_windows_own_words(monkeypatch):
    _stand_in(monkeypatch, "throw ('Zu ausgef\u00fchrt: ' + (New-Object "
              "ComponentModel.Win32Exception 1223).Message)")
    assert usbstick._ps_elevated("'x'") == (1, usbstick._UAC_DECLINED)


@windows
def test_another_error_is_shown_with_its_umlauts(monkeypatch):
    _stand_in(monkeypatch, "throw 'nicht ausgef\u00fchrt'")
    rc, out = usbstick._ps_elevated("'x'")
    assert rc == 1 and "nicht ausgef\u00fchrt" in out


@windows
def test_the_scripts_parse():
    tool = r"G:\utils\win64\syslinux64.exe"
    for s in (usbstick._win_format_script(3, tool),
              usbstick._win_diskpart_script(3, tool),
              usbstick._win_boot_script(tool, "Q")):
        rc, out = usbstick._ps(
            "$e = $null; $null = [Management.Automation.PSParser]::Tokenize("
            "'%s', [ref]$e); 'ERRORS=' + $e.Count" % usbstick._ps_quote(s))
        assert (rc, out) == (0, "ERRORS=0")


@windows
def test_the_boot_step_runs_the_tool_on_an_empty_drive(tmp_path, monkeypatch):
    """The whole elevated job, run here without elevation: a stand-in tool,
    marked as downloaded, on a folder that has a drive letter."""
    tool = tmp_path / "Guns N' Roses" / "syslinux64.exe"
    tool.parent.mkdir()
    code = ("using System.IO; class P { static int Main(string[] a) { "
            "string d = a[3] + \"\\\\\" + a[1] + \"\\\\\"; "
            "File.WriteAllText(d + \"ldlinux.sys\", string.Join(\" \", a)); "
            "File.SetAttributes(d + \"ldlinux.sys\", FileAttributes.ReadOnly "
            "| FileAttributes.Hidden | FileAttributes.System); return 0; } }")
    # syslinux takes: -d syslinux -mafi X:
    rc, out = usbstick._ps(
        "Add-Type -TypeDefinition '%s' -OutputAssembly '%s' "
        "-OutputType ConsoleApplication"
        % (code, usbstick._ps_quote(str(tool))))
    assert rc == 0, out
    with open(str(tool) + ":Zone.Identifier", "w") as f:
        f.write("[ZoneTransfer]\nZoneId=3\n")
    drive = tmp_path / "drive"
    drive.mkdir()
    letter = next(c for c in "QRSTUVW" if not os.path.exists(c + ":\\"))
    subprocess.run(["subst", letter + ":", str(drive)], check=True)
    try:
        _stand_in(monkeypatch,
                  "& $FilePath -NoProfile -ExecutionPolicy Bypass "
                  "-File $ArgumentList[-1]")
        rc, out = usbstick._ps_elevated(
            "$letter = '%s'\n'LETTER=' + $letter\n" % letter
            + usbstick._win_boot_script(str(tool)))
        assert (rc, out.split()) == (0, ["LETTER=" + letter, "SYSLINUX_RC=0"])
        loader = drive / "syslinux" / "ldlinux.sys"
        assert loader.read_text() == "-d syslinux -mafi %s:" % letter
        subprocess.run(["attrib", "-r", "-h", "-s", str(loader)], check=True)
    finally:
        subprocess.run(["subst", letter + ":", "/d"], check=True)


def test_a_failed_check_is_a_pipeline_error(tmp_path, monkeypatch):
    monkeypatch.setattr(usbstick, "_boot_active", lambda root: False)
    with pytest.raises(PipelineError, match="partition not active"):
        usbstick._check_boot_code(str(tmp_path), 0, "SYSLINUX_RC=0",
                                  lambda *a: None, "")
