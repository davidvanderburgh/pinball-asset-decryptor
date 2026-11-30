"""PAD-1725: the card store and the app's disks are MADE with 1 MB blocks.

PAD-1708 rebuilt 32 MB-block disks at a reclaim, but cardstore.ps1 still made
a new store (create, migrate) with diskpart's 32 MB blocks, and rigdata made
its disks with diskpart and then a copy that needs 10 GB free.  Both now call
virtdisk.dll's CreateVirtualDisk with 1 MB blocks."""

import os
import pathlib
import re
import subprocess
import sys

import pytest

from pinball_decryptor.core import rigdata, vhdx_file

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "cardstore.ps1"
win = pytest.mark.skipif(sys.platform != "win32", reason="virtdisk is Windows")


def _newvhdx_block():
    src = SCRIPT.read_text(encoding="utf-8")
    m = re.search(r"^# --- NewVhdx .*?^# --- end NewVhdx ---$", src, re.S | re.M)
    assert m, "the NewVhdx block markers are gone"
    return m.group(0)


def test_cardstore_never_creates_a_disk_with_diskpart():
    src = SCRIPT.read_text(encoding="utf-8")
    assert "create vdisk file=" not in src
    assert not re.search(r"^\s*\$out = diskpart", src, re.M)
    # both places that make a disk use the helper
    assert len(re.findall(r"^\s+NewVhdx \$(Path|NewPath) \(\$SizeGB \* 1024\)$", src, re.M)) == 2


@win
def test_cardstore_newvhdx_makes_1mb_blocks(tmp_path):
    p = tmp_path / "pad-cards.vhdx"
    ps = tmp_path / "t.ps1"
    ps.write_text("$ErrorActionPreference = 'Stop'\n" + _newvhdx_block()
                  + "\nNewVhdx '%s' 400\nNewVhdx '%s' 400\n" % (p, tmp_path / "second.vhdx"),
                  encoding="utf-8")
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    with vhdx_file.Vhdx(str(p)) as v:
        assert v.block == 1024 * 1024
        assert v.size == 400 * 1024 * 1024
        assert v.allocated() == 0 and not v.dirty
    assert not vhdx_file.needs_rebuild(str(p))
    assert vhdx_file.block_size(str(tmp_path / "second.vhdx")) == 1024 * 1024


@win
def test_cardstore_newvhdx_reports_a_refusal(tmp_path):
    p = tmp_path / "x.vhdx"
    p.write_bytes(b"not a disk")                   # CreateVirtualDisk will not overwrite a file
    ps = tmp_path / "t.ps1"
    ps.write_text("$ErrorActionPreference = 'Stop'\n" + _newvhdx_block() + "\nNewVhdx '%s' 64\n" % p,
                  encoding="utf-8")
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode != 0
    assert "could not make the virtual disk" in r.stdout + r.stderr


def _no_runner(args, timeout=None, distro=None):
    raise AssertionError("diskpart ran: %r" % (args,))


@win
def test_rigdata_makes_its_disks_with_1mb_blocks_without_diskpart(tmp_path):
    p = str(tmp_path / "data" / "pad-data.vhdx")
    rigdata._create_vhdx(p, 512, _no_runner)
    assert vhdx_file.block_size(p) == 1024 * 1024
    with vhdx_file.Vhdx(p) as v:
        assert v.size == 512 * 1024 * 1024


def test_rigdata_falls_back_to_diskpart_when_virtdisk_refuses(monkeypatch, tmp_path):
    p = str(tmp_path / "pad-data.vhdx")

    def refuse(path, max_mb):
        open(path, "wb").close()                   # a half-made file is cleared for diskpart
        raise OSError("virtdisk refused")
    monkeypatch.setattr(rigdata, "_virtdisk_create", refuse)
    seen = []

    def run(args, timeout=None, distro=None):
        seen.append(args)
        assert not os.path.exists(p)
        assert "maximum=512" in open(args[-1], encoding="ascii").read()
        open(p, "wb").close()
        return subprocess.CompletedProcess(args, 0, b"", b"")
    rigdata._create_vhdx(p, 512, run)
    assert seen and seen[0][:3] == ["cmd", "/c", "diskpart"]
    assert os.path.isfile(p)
