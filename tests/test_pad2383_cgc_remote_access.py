"""PAD-2383: remote access and Send on Chicago Gaming games.

What the installer PAD writes carries (core/ssh_cgc.py), how it gets there (plugins/cgc/remote_access.py) and the room
a Send asks for.  The whole thing (real Writes, boots with a power cut, a client logging in and sending) is proven in
docs/validation/2026-12-24-pad-2383-cgc-remote-access.md."""
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pinball_decryptor.core import remote_send as RS                   # noqa: E402
from pinball_decryptor.core import remote_send_jjp as RJ               # noqa: E402
from pinball_decryptor.core import ssh_cgc as C                        # noqa: E402
from pinball_decryptor.plugins.cgc import remote_access as RA          # noqa: E402

MM, PF, CC117 = "/home/debian/emumm", "/home/ubuntu/pin", "/opt/pin"
ON = {"enabled": True, "public_keys": "ssh-ed25519 AAAA test\n"}
INIT_SH = b"#!/bin/sh\nmount -a\n# /home/debian/emumm/service.sh\n/home/debian/emumm/service.sh &\nexec sleep 1000\n"
START_SH = b"#!/bin/sh\nBIN_NAME=./emumm\ncd /home/debian/emumm\n\tnice -n -20 $BIN_NAME &\n"


# ---- which games -------------------------------------------------------------------------------------------------
def test_each_system_is_told_by_its_game_folder():
    assert C.system_of(MM) == C.INIT and C.system_of("/home/debian/pin") == C.INIT
    assert C.system_of(PF) == C.UPSTART
    assert C.system_of(CC117) is None and C.system_of("") is None
    assert C.start_path(MM) == MM + "/service.sh" and C.start_path(PF) == "/home/ubuntu/startup.sh"


def test_the_other_cactus_canyon_is_refused_before_anything_is_written():
    with pytest.raises(RA.RemoteAccessError, match="1.1.7"):
        RA.check_root({"config": ON, "network": True, "feed": None}, CC117)
    RA.check_root({"config": ON, "network": True, "feed": None}, MM)
    RA.check_root(None, CC117)                                  # nothing asked for: that card builds as before


# ---- the files ---------------------------------------------------------------------------------------------------
def test_the_file_transfer_helper_is_where_the_bundled_server_looks():
    with open(os.path.join(ROOT, "pinball_decryptor", "resources", "ssh", "armv7", "dropbear"), "rb") as f:
        assert C.SERVER_FILES["sftp-server"].encode() in f.read()


def test_off_carries_nothing_and_the_feed_alone_brings_no_login():
    assert C.wanted(None, False, C.INIT) == {} and C.wanted({"enabled": False}, False, C.UPSTART) == {}
    feed = C.wanted(None, True, C.INIT)
    assert set(feed) == {"boot", "game"}
    assert set(C.wanted(ON, False, C.INIT)) == {"boot", "game"} | set(C.SERVER_FILES)
    assert C.wanted(ON, False, C.UPSTART)["stock-off"] == "/etc/ssh/sshd_not_to_be_run"
    # the Debian games' own server is off as shipped (its root password is empty): nothing of PAD's may start it
    assert "stock-off" not in C.wanted(ON, True, C.INIT)
    for text in (C.BOOT_TEXT, C.start_script().decode()):
        assert "/etc/init.d/ssh" not in text and "/usr/sbin/sshd" not in text


@pytest.mark.skipif(not shutil.which("sh"), reason="needs a shell")
def test_the_scripts_are_valid_shell(tmp_path):
    for name, body in (("boot", C.BOOT_TEXT.encode()), ("sshd", C.start_script())):
        assert body.startswith(b"#!/bin/sh") and b"\r" not in body and b"@" + b"HOLD@" not in body
        (tmp_path / name).write_bytes(body)
        assert subprocess.run(["sh", "-n", name], cwd=str(tmp_path)).returncode == 0


def test_the_boot_script_waits_out_a_send_and_starts_the_game_again():
    watch = C.BOOT_TEXT[C.BOOT_TEXT.index('start=$(sed'):]
    assert watch.count("[ -e %s ]" % C.HOLD) == 2 and 'running || "$start"' in watch
    for program in C.GAME_PROGRAMS:
        assert "(%s)" % program in watch


# ---- the two scripts of the game's that get a line ----------------------------------------------------------------
def test_init_sh_gets_one_line_before_the_game_and_loses_it_again():
    on = C.hook_init(INIT_SH, True)
    lines = on.decode().splitlines()
    assert lines[lines.index(C.HOOK_LINE) + 1] == "/home/debian/emumm/service.sh &"
    assert C.hook_init(on, True) == on and C.hook_init(on, False) == INIT_SH
    with pytest.raises(Exception, match="init.sh"):
        C.hook_init(b"#!/bin/sh\nexec sleep 1\n", True)


def test_the_start_script_gets_the_feed_and_loses_it_again():
    on = C.hook_start(START_SH, True, MM)
    lines = on.splitlines()
    at = next(i for i, ln in enumerate(lines) if C.FEED_MARK in ln)
    assert b"cgc_feed.so" in lines[at] and b"nice " in lines[at + 1]
    assert C.hook_start(on, True, MM) == on and C.hook_start(on, False, MM) == START_SH
    with pytest.raises(Exception, match="service.sh"):
        C.hook_start(b"#!/bin/sh\n./emumm\n", True, MM)


# ---- debugfs -----------------------------------------------------------------------------------------------------
def test_on_twice_and_off_end_the_same_way():
    gone = C.every_file(C.INIT)
    files = dict(C.wanted(ON, True, C.INIT), **C.feed_files(MM))
    cmds = C.debugfs_commands(files, {n: "/tmp/x/" + n for n in files}, gone)
    assert cmds[:len(gone)] == ["rm %s" % p for p in gone.values()]
    assert "mkdir %s/pad_mods" % MM in cmds
    for name, dest in files.items():
        write = cmds.index('write "/tmp/x/%s" %s' % (name, dest))
        assert "set_inode_field %s uid 0" % dest in cmds[write:]
    assert "set_inode_field %s mode 040700" % C.SSH_DIR in cmds
    assert C.debugfs_commands({}, {}, gone) == ["rm %s" % p for p in gone.values()]


# ---- room on the card --------------------------------------------------------------------------------------------
class FakeFs:
    def __init__(self, free, caches=True, gives=30 << 20):
        self.free, self.caches, self.gives, self.removed = free, caches, gives, []

    def run(self, lines, write=False):
        if lines == ["stats -h"]:
            return "Free blocks:              %d\nBlock size:               4096\n" % (self.free // 4096)
        assert write
        self.removed += [ln.split()[1] for ln in lines]
        self.free += self.gives
        return ""

    def stats(self, paths):
        text = "Inode: 12   Type: regular    Mode:  0644   Flags: 0x80000\nUser:     0   Group:     0   Size: 9\n"
        return {p: text if self.caches else "" for p in paths}


class FakePipeline:
    def __init__(self):
        self.lines = []

    def _log(self, text, _level):
        self.lines.append(text)


def test_a_roomy_card_keeps_its_caches_and_a_tight_one_gives_them_up():
    fs, pipe = FakeFs(200 << 20), FakePipeline()
    RA._make_room(pipe, fs, 2 << 20)
    assert not fs.removed and not pipe.lines
    fs = FakeFs(1 << 20)
    RA._make_room(pipe, fs, 2 << 20)
    assert sorted(fs.removed) == sorted(RA.CACHES) and "30 MB" in pipe.lines[0]
    assert all(p.startswith("/var/") for p in RA.CACHES)


@pytest.mark.parametrize("caches", [True, False])
def test_a_card_still_too_full_is_refused(caches):
    with pytest.raises(RA.RemoteAccessError, match="enough room"):
        RA._make_room(FakePipeline(), FakeFs(1 << 20, caches, gives=0), 2 << 20)


def test_a_send_counts_the_room_held_back_for_root():
    class Machine(RS.Machine):
        def __init__(self, line):
            self.line = line

        def sh(self, cmd, **_k):
            assert cmd.startswith("df -k ")
            return 0, self.line

    m = Machine.__new__(Machine)
    m.line = "/dev/mmcblk1p2 1700000 1650000 0 100% /\n"
    fn = next(c.__dict__["free_for_root"] for c in vars(RS).values()
              if isinstance(c, type) and "free_for_root" in c.__dict__ and "sh" in c.__dict__)
    assert fn(m, "/") == 50000 * 1024
    m.line = "df: no\n"
    with pytest.raises(RS.SendError):
        fn(m, "/")
    assert RJ.CGC_SPARE < RJ.SPARE


# ---- what a Send is given ----------------------------------------------------------------------------------------
def _record(monkeypatch, tmp_path, own_script, want_on=True):
    """collect_record over a small edit, whose staged partition has no data for the files it didn't change."""
    stat = "Inode: 12   Type: regular    Mode:  0755   Flags: 0x80000\nUser:  1000   Group:  1000   Size: 9\n"

    class Fs:
        def __init__(self, *_a):
            pass

        def read(self, path):
            return b"\0" * 212 if path.endswith("service.sh") else b"written " + path.encode()

        def host(self, name):
            return str(tmp_path / name)

        def close(self):
            pass

    class Pipe:
        output_img, original_img = str(tmp_path / "out.img"), str(tmp_path / "in.img")

        def _inner_stat(self, _ex, path):
            return "" if path.endswith("/pin") else stat

        def _card_file(self, _ex, _path, host):
            with open(host, "wb") as f:
                f.write(b"the program")

    monkeypatch.setattr(RA, "_Fs", Fs)
    monkeypatch.setattr(RA, "_script_text", lambda *_a: own_script)
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF")
    man = RA.collect_record(Pipe(), None, {"config": ON if want_on else None, "network": want_on, "feed": None}, "mm_remake",
                            {"appdata/a.wav": str(wav)}, MM, [C.BOOT])
    return man, RJ.set_dir(Pipe.output_img)


def test_an_untouched_start_script_is_sent_as_the_card_has_it(monkeypatch, tmp_path):
    """It came out as 212 zero bytes: a Send that took a feed off would have left the game unable to start."""
    man, folder = _record(monkeypatch, tmp_path, START_SH)
    bodies = {}
    for f in man["files"]:
        name = next(v for v in f.values() if isinstance(v, str) and v.startswith("f0000"))
        path = next(v for v in f.values() if isinstance(v, str) and v.startswith("/"))
        with open(os.path.join(folder, name), "rb") as fh:
            bodies[path] = fh.read()
    assert bodies == {MM + "/service.sh": START_SH, MM + "/appdata/a.wav": b"RIFF",
                      C.BOOT: b"written " + C.BOOT.encode()}
    assert list(man["identity"]) == [MM + "/emumm"]


def test_a_start_script_that_reads_as_nothing_stops_the_build(monkeypatch, tmp_path):
    with pytest.raises(RA.RemoteAccessError, match="service.sh"):
        _record(monkeypatch, tmp_path, b"\0" * 212)


def test_a_build_with_remote_access_off_says_so_to_send(monkeypatch, tmp_path):
    man, _folder = _record(monkeypatch, tmp_path, START_SH, want_on=False)
    assert man["files"] == [] and man["remote"] == {"enabled": False, "public_keys": ""}
