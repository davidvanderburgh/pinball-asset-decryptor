"""PAD-1688: on Dustin's Mac (Apple silicon) every multi-boot menu preview
still failed at frame 0, exit 126.  The x86-64 qemu-arm could not reserve the
32-bit guest under Rosetta (PAD-1630), and the fallback PAD-1630 added - the
VM's binfmt ARM handler - is not there on every Mac: the menu program came
back "Exec format error".

The Mac image now carries Debian's arm64 qemu-arm-static, which the arm64
kernel under the container runs natively, and the preview tries it first.
Proven in WSL: the image step run in a debian:bookworm-slim root, and that
binary run as an arm64 process drew a frame byte-identical to x86-64 qemu's.
"""
import os
import shutil
import stat
import subprocess
import sys

import pytest

from pinball_decryptor.webui import multiboot_core as core
from pinball_decryptor.webui import multiboot_docker as mbd


def test_the_mac_image_carries_an_arm64_qemu_arm_where_the_preview_looks():
    run = mbd.DOCKERFILE.split("dpkg --add-architecture arm64", 1)
    assert len(run) == 2, "the arm64 qemu step left the Mac image"
    step = run[1].split("WORKDIR", 1)[0]
    assert "apt-get download qemu-user-static:arm64" in step
    assert "./usr/bin/qemu-arm-static > %s" % core.ARM64_QEMU in step
    assert "test -s %s" % core.ARM64_QEMU in step  # a miss fails the build
    assert "dpkg --remove-architecture arm64" in step
    assert core.ARM64_QEMU in core.QEMU_ARM[2]


def test_the_image_tag_moved_with_the_new_step():
    # the tag is the cache key: a Mac that built :6 would keep the old image
    assert mbd.IMAGE not in ("pad-multiboot:5", "pad-multiboot:6")


def _exe(path, body):
    with open(path, "w", newline="\n") as f:
        f.write("#!/bin/sh\n" + body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


ROSETTA = ('echo "qemu-arm-static: Unable to reserve 0xfffff000 bytes of virtual '
           'address space at 0x8000 (Success) for use as guest address space" >&2\n'
           'exit 1\n')


def _run(tmp_path, arm64=None, prog='echo "ran prefix=$QEMU_LD_PREFIX args=$*"\n'):
    sh = shutil.which("sh")
    if not sh or sys.platform == "win32":
        pytest.skip("needs a POSIX sh with this process's own filesystem")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    _exe(str(bindir / "qemu-arm-static"), ROSETTA)
    a64 = tmp_path / "qemu-arm-static.arm64"
    if arm64 is not None:
        _exe(str(a64), arm64)
    # the ARM menu program: what the kernel's binfmt handler would run
    p = tmp_path / "codeselect"
    _exe(str(p), prog)
    argv = [sh if a == "sh" else a for a in core.QEMU_ARM] + [
        "-L", "/root/spike2root", str(p), "--snapshot", "f.ppm"]
    env = dict(os.environ, PATH=str(bindir) + os.pathsep + os.environ["PATH"],
               PAD_ARM64_QEMU=str(a64))
    return subprocess.run(argv, capture_output=True, text=True, env=env, timeout=30), p


def test_the_arm64_qemu_draws_the_menu_when_rosetta_stops_the_x86_one(tmp_path):
    r, p = _run(tmp_path, arm64='echo "arm64 qemu ran $*"\n')
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "arm64 qemu ran -L /root/spike2root %s --snapshot f.ppm" % p
    assert "ran prefix" not in r.stdout  # binfmt never asked
    assert "Unable to reserve" in r.stderr and "runs natively" in r.stderr
    assert "ARM handler" not in r.stderr


def test_an_arm64_qemu_that_draws_and_fails_is_reported_as_itself(tmp_path):
    r, _ = _run(tmp_path, arm64='echo "codeselect: no conf" >&2\nexit 2\n')
    assert r.returncode == 2
    assert "ran prefix" not in r.stdout
    assert "codeselect: no conf" in r.stderr and "ARM handler" not in r.stderr


def test_an_image_without_it_still_tries_the_arm_handler(tmp_path):
    r, _ = _run(tmp_path, arm64=None)
    assert r.returncode == 0, r.stderr
    assert "ran prefix=/root/spike2root args=--snapshot f.ppm" in r.stdout
    assert "ARM handler" in r.stderr and "runs natively" not in r.stderr


def test_an_arm64_qemu_that_cannot_run_here_hands_over_to_the_arm_handler(tmp_path):
    r, _ = _run(tmp_path, arm64='exit 126\n')
    assert r.returncode == 0, r.stderr
    assert "ran prefix=/root/spike2root" in r.stdout


def test_with_no_way_to_run_it_the_output_says_so_in_words(tmp_path):
    # Dustin's Mac before the image had the arm64 qemu
    r, _ = _run(tmp_path, arm64=None,
                prog='echo "codeselect: Exec format error" >&2\nexit 126\n')
    assert r.returncode == 126
    assert "no ARM handler either" in r.stderr
    assert "Exec format error" in r.stderr
