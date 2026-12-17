"""PAD-2113: a JJP multi-boot build on a Mac died half way ("split: ...: Read-only
file system", then "partclone.ext4 ... failed") because the work files filled the drive
Docker keeps its disk on.  The run now adds up what it writes and refuses first, in plain
words, and a disk that fills anyway is named as such."""
import os
import sys

import pytest

JJP_EMU = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "jjp_emu")

from pinball_decryptor.webui import multiboot_core as mt
from pinball_decryptor.webui import multiboot_docker as mac_docker
from pinball_decryptor.webui.multiboot_core import ImageRow, MultibootForm

GB = 1_000_000_000
MAC_TOTAL = 494 * GB


@pytest.fixture()
def mj(monkeypatch):
    if JJP_EMU not in sys.path:
        sys.path.insert(0, JJP_EMU)
    import mkjjpmulti
    monkeypatch.setattr(mkjjpmulti, "HOST_DISK", None)
    return mkjjpmulti


def fake_drives(mj, monkeypatch, table):
    """table: path prefix -> (dev, free, total); _drive answers from it."""
    def drive(path):
        for prefix, (dev, free, total) in sorted(table.items(), key=lambda kv: -len(kv[0])):
            if path.startswith(prefix):
                return {"dev": dev, "dir": path, "free": free, "total": total,
                        "linux": not mj._on_host_share(path), "need": 0, "work": False}
        raise AssertionError(path)
    monkeypatch.setattr(mj, "_drive", drive)
    monkeypatch.setattr(mj, "_allocated", lambda p: 0)


def reporter_needs(mj):
    # the log: Sonic-v00.970.iso restored (8.24 GB of pieces), the modified one cached
    # (11.36 GB used, copied), 17.2 GB ISO onto /Volumes/Mac SSD
    c0, c1 = int(8.26 * GB), int(8.24 * GB)
    return [("/var/tmp/jjp_Sonic-v00.970", int(c1 * mj.ROOT_USED_RATIO), True),
            ("/var/tmp/pad_jjpmulti_work", int(11.36 * GB) + int(c0 * 1.02) + mj.ROOM_SLACK, True),
            ("/host/Volumes/Mac SSD/sonichedgehogcode/multi", int(17.23 * GB), False)]


def test_reporters_build_is_refused_up_front_on_a_full_mac_drive(mj, monkeypatch):
    # the VM disk itself has room (60 GB free); the Mac's drive under it has 8.7 GB
    fake_drives(mj, monkeypatch, {"/var/tmp": (1, 60 * GB, 64 * GB), "/host/": (2, int(8.7 * GB), MAC_TOTAL)})
    host = mj.parse_host_disk("%d:%d:Docker:this Mac's startup disk" % (int(8.7 * GB), MAC_TOTAL))
    short = mj.room_shortfalls(reporter_needs(mj), host=host)
    assert [s[0] for s in short] == ["host"]          # one sentence, not an extra "out" row too
    kind, need, free, drive = short[0]
    msg = mj.room_message(kind, need, free, drive, host)
    assert msg.startswith("There isn't enough free space to build this multi-boot ISO.")
    assert "Docker keeps its work files on this Mac's startup disk" in msg
    # Linux's 31.6 GB of work files count at ENGINE_DISK_GROWTH on a Mac, + the 17.2 GB ISO
    assert "together with the new ISO they need about 59.9 GB there" in msg
    assert "That drive has 8.7 GB free. Free up at least 51.3 GB on it" in msg


def test_build_that_fits_goes_ahead(mj, monkeypatch):
    fake_drives(mj, monkeypatch, {"/var/tmp": (1, 60 * GB, 64 * GB), "/host/": (2, 300 * GB, MAC_TOTAL)})
    host = mj.parse_host_disk("%d:%d:Docker:this Mac's startup disk" % (300 * GB, MAC_TOTAL))
    assert mj.room_shortfalls(reporter_needs(mj), host=host) == []
    mj.HOST_DISK = host
    mj.ensure_room(reporter_needs(mj))                 # no Refused


def test_dockers_own_disk_limit_names_the_setting(mj, monkeypatch):
    fake_drives(mj, monkeypatch, {"/var/tmp": (1, 20 * GB, 64 * GB), "/host/": (2, 300 * GB, MAC_TOTAL)})
    host = mj.parse_host_disk("%d:%d:Docker:this Mac's startup disk" % (300 * GB, MAC_TOTAL))
    (kind, need, free, drive), = mj.room_shortfalls(reporter_needs(mj), host=host)
    assert kind == "linux"
    msg = mj.room_message(kind, need, free, drive, host)
    assert "Docker's own disk has 20.0 GB free" in msg
    assert "Raise Docker's disk limit (Docker Desktop: Settings, Resources)" in msg


def test_output_on_another_drive_is_checked_on_its_own(mj, monkeypatch):
    # the ISO goes to an external drive (another size): only that drive is short
    fake_drives(mj, monkeypatch, {"/var/tmp": (1, 60 * GB, 64 * GB), "/host/": (2, 5 * GB, 128 * GB)})
    host = mj.parse_host_disk("%d:%d:Docker:this Mac's startup disk" % (200 * GB, MAC_TOTAL))
    (kind, need, free, drive), = mj.room_shortfalls(reporter_needs(mj), host=host)
    assert kind == "out"
    msg = mj.room_message(kind, need, free, drive, host)
    assert "It needs about 17.2 GB in /Volumes/Mac SSD/sonichedgehogcode/multi" in msg
    assert "/host/" not in msg


def test_wsl_paths_and_words(mj, monkeypatch):
    assert mj.shown_path("/mnt/d/Pinball/multi") == "D:\\Pinball\\multi"
    fake_drives(mj, monkeypatch, {"/var/tmp": (1, 900 * GB, 1000 * GB), "/mnt/": (2, 10 * GB, 500 * GB)})
    host = mj.parse_host_disk("%d:%d:WSL:drive C:" % (10 * GB, 500 * GB))
    needs = [("/var/tmp/pad_jjpmulti_work", 30 * GB, True), ("/mnt/c/multi", 17 * GB, False)]
    (kind, need, free, drive), = mj.room_shortfalls(needs, host=host)
    msg = mj.room_message(kind, need, free, drive, host)
    assert kind == "host" and "WSL keeps its work files on drive C:" in msg


def test_other_isos_cached_roots_make_room_before_a_refusal(mj, monkeypatch, tmp_path):
    for n, t in (("jjp_Old", 100), ("jjp_Older", 50), ("jjp_Keep", 10)):
        os.makedirs(tmp_path / n)
        (tmp_path / n / "sda3.raw").write_bytes(b"x")
        os.utime(tmp_path / n / "sda3.raw", (t, t))
    monkeypatch.setattr(mj, "_allocated", lambda p: 12 * GB if "jjp_" in str(p) else 0)
    # the caches' real disk, not a stubbed os.stat: on Linux os.path.isfile and rmtree stat too
    dev = os.stat(tmp_path).st_dev
    monkeypatch.setattr(mj, "_drive", lambda p: {"dev": dev, "dir": p, "free": 0, "total": 1, "linux": True,
                                                  "need": 0, "work": True})
    calls = []

    def shortfalls(needs, replaced=(), host=None):
        calls.append(1)
        return [("linux", 30 * GB, 20 * GB, {"dev": dev, "dir": "/var/tmp"})] if len(calls) == 1 else []
    monkeypatch.setattr(mj, "room_shortfalls", shortfalls)
    said = []
    monkeypatch.setattr(mj, "say", said.append)
    mj.ensure_room([("/var/tmp/w", 30 * GB, True)], cache_dir=str(tmp_path), keep=[str(tmp_path / "jjp_Keep")])
    assert not (tmp_path / "jjp_Older").exists()       # oldest first, and one was enough
    assert (tmp_path / "jjp_Old").exists() and (tmp_path / "jjp_Keep").exists()
    assert len(said) == 1 and "jjp_Older" in said[0]


def test_disk_that_fills_mid_run_says_so(mj, monkeypatch):
    def build(a):
        raise mj.Refused("partclone.ext4 of /var/tmp/pad_jjpmulti_work/sda3.raw failed (rc=1)\n"
                         "split: /var/tmp/pad_jjpmulti_work/chunks/sda3.ext4-ptcl-img.gz.ae: Read-only file system")
    monkeypatch.setattr(mj, "build_iso", build)
    said = []
    monkeypatch.setattr(mj, "say", said.append)
    rc = mj.main(["build", "--primary", "a.iso", "--extra", "b.iso", "--out", "o.iso", "--selector-dir", "s",
                  "--host-disk", "%d:%d:Docker:this Mac's startup disk" % (GB, MAC_TOTAL)])
    assert rc == 2
    first = said[-1].splitlines()[0]
    assert first == ("error: The work disk turned read-only during the run, which happens when it fills up. "
                     "Free up space on this Mac's startup disk, restart Docker, then try again.")
    assert "partclone.ext4" in said[-1]                # the tool's own words stay for the log
    assert mj.disk_full_words("partclone failed (rc=1)") == ""


def test_bad_host_disk_values_are_ignored(mj):
    assert mj.parse_host_disk("") is None
    assert mj.parse_host_disk("x:1:Docker:d") is None
    assert mj.parse_host_disk("1:2:Docker:the drive /Volumes/A:B")["where"] == "the drive /Volumes/A:B"


# ----------------------------------------------------------------------------- the app's side
def jjp_form():
    rows = [ImageRow(path="/Volumes/Mac SSD/Sonic-v00.970-modified.iso", title="Sonic Retro Code"),
            ImageRow(path="/Volumes/Mac SSD/Sonichedge/Sonic-v00.970.iso", title="Stock JJP Code")]
    return MultibootForm(images=rows, out="/Volumes/Mac SSD/multi/s.multi.iso", platform="jjp",
                         timeout=15, default=0, volume=10, heading="SELECT GAME CODE")


def test_jjp_build_check_and_update_carry_the_host_disk(monkeypatch):
    monkeypatch.setattr(mt, "host_disk_args", lambda: ["--host-disk", "1:2:Docker:x"])
    for args in (mt._jjp_build_args(jjp_form()), mt.verify_args(jjp_form())):
        i = args.index("--host-disk")
        assert args[i + 1] == "1:2:Docker:x"


def test_host_disk_args_empty_when_unreadable(monkeypatch):
    monkeypatch.setattr(mt.sys, "platform", "linux")
    monkeypatch.setattr(mt._mac, "enabled", lambda: True)
    monkeypatch.setattr(mt._mac, "host_disk", lambda: "")
    assert mt.host_disk_args() == []


def test_mac_host_disk_reads_the_engine_disk_drive(monkeypatch):
    monkeypatch.setattr(mac_docker, "_cli", lambda: "/usr/local/bin/docker")
    monkeypatch.setattr(mac_docker, "engine_disk_dir", lambda: "/Users/x/Library/Containers/com.docker.docker/Data")
    monkeypatch.setattr(mac_docker, "_mount_point", lambda p: "/System/Volumes/Data")
    monkeypatch.setattr(mac_docker.shutil, "disk_usage",
                        lambda p: type("U", (), {"free": 8_700_000_000, "total": MAC_TOTAL})())
    assert mac_docker.host_disk() == "8700000000:%d:Docker:this Mac's startup disk" % MAC_TOTAL
    monkeypatch.setattr(mac_docker, "_mount_point", lambda p: "/Volumes/Big")
    assert mac_docker.host_disk().endswith(":Docker:the drive /Volumes/Big")


# ---- reopened: the 2026-12-15 run passed the check with 49.1 GB free (48.9 GB estimated) and
# xorriso then found 7.2 GB left on /Volumes/Mac SSD (the startup disk) for the 17.2 GB ISO:
# the Mac's drive lost ~41.9 GB to ~31.7 GB of Linux writes.

REPORTER_FREE_1215 = 49144246272
REPORTER_TOTAL = 245107195904


def test_reporters_second_run_is_now_refused_up_front(mj, monkeypatch):
    fake_drives(mj, monkeypatch, {"/var/tmp": (1, 200 * GB, 250 * GB),
                                  "/host/": (2, REPORTER_FREE_1215, REPORTER_TOTAL)})
    host = mj.parse_host_disk("%d:%d:Docker:this Mac's startup disk" % (REPORTER_FREE_1215, REPORTER_TOTAL))
    (kind, need, free, drive), = mj.room_shortfalls(reporter_needs(mj), host=host)
    assert kind == "host" and need > 17.23 * GB + 41.9 * GB - 1 * GB   # what the run really took
    msg = mj.room_message(kind, need, free, drive, host)
    assert "That drive has 49.1 GB free. Free up at least 10.8 GB on it" in msg


def test_overwritten_leftovers_earn_no_room_on_a_mac_but_do_on_wsl(mj, monkeypatch, tmp_path):
    left = tmp_path / "sda3.raw"
    left.write_bytes(b"x")
    dev = os.stat(tmp_path).st_dev
    monkeypatch.setattr(mj, "_drive", lambda path: {"dev": dev, "dir": path, "free": 900 * GB, "total": 1000 * GB,
                                                     "linux": True, "need": 0, "work": False})
    monkeypatch.setattr(mj, "_allocated", lambda p: 20 * GB)
    needs = [(str(tmp_path), 30 * GB, True)]
    wsl = mj.parse_host_disk("%d:%d:WSL:drive C:" % (15 * GB, 500 * GB))
    assert mj.room_shortfalls(needs, replaced=[str(left)], host=wsl) == []     # 15 + 20 reused >= 30
    mac = mj.parse_host_disk("%d:%d:Docker:this Mac's startup disk" % (35 * GB, 500 * GB))
    (kind, need, free, _d), = mj.room_shortfalls(needs, replaced=[str(left)], host=mac)
    assert kind == "host" and free == 35 * GB and need == int(30 * GB * mj.ENGINE_DISK_GROWTH)


XORRISO_TAIL = ("xorriso : FAILURE : Image size 8384000s exceeds free space on media 3502616s\n"
                "libisofs: MISHAP : Image write cancelled")
OUT = "/host/Volumes/Mac SSD/sonichedgehogcode/multi/sonichedgehogcode.multi.iso"


def test_xorriso_out_of_room_reads_plainly_on_the_startup_disk(mj, monkeypatch):
    fake_drives(mj, monkeypatch, {"/host/": (2, 7 * GB, REPORTER_TOTAL)})
    mj.HOST_DISK = mj.parse_host_disk("%d:%d:Docker:this Mac's startup disk" % (REPORTER_FREE_1215, REPORTER_TOTAL))
    msg = mj.iso_short_words(XORRISO_TAIL, OUT)
    assert msg.startswith("There wasn't enough free space left to save the multi-boot ISO in "
                          "/Volumes/Mac SSD/sonichedgehogcode/multi. It needs about 17.2 GB, and that drive had 7.2 GB left.")
    assert "Docker keeps the build's work files on that same drive" in msg
    assert msg.endswith("Free up at least 10.0 GB more there, then try again.")


def test_xorriso_out_of_room_on_another_drive_leaves_docker_out(mj, monkeypatch):
    fake_drives(mj, monkeypatch, {"/host/": (2, 7 * GB, 128 * GB)})
    mj.HOST_DISK = mj.parse_host_disk("%d:%d:Docker:this Mac's startup disk" % (REPORTER_FREE_1215, REPORTER_TOTAL))
    msg = mj.iso_short_words(XORRISO_TAIL, OUT)
    assert msg and "Docker" not in msg
    assert mj.iso_short_words("xorriso : FAILURE : something else", OUT) == ""
