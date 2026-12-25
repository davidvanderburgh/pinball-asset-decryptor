"""PAD-2328: a second build of the same Jersey Jack game skips the unpack.

tools/jjp_emu/jjpstore.py keeps one unpacked copy per game with a note of which
ISO it came from.  What matters most is what it REFUSES: a copy of another game,
one that changed since, one a killed run left half written.
"""
import importlib.util
import os
import struct
import subprocess
import sys
import time

import pytest

from pinball_decryptor.core import space_keeper as sk, wsl_disk
from pinball_decryptor.plugins.jjp import pipeline as P
from pinball_decryptor.plugins.jjp.executor import (CommandError,
                                                    DockerExecutor)

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(os.path.dirname(HERE), "tools", "jjp_emu")
GB = 1024 ** 3
DAY = 86400
NOW = 1_900_000_000

needs_holes = pytest.mark.skipif(
    not hasattr(os, "SEEK_DATA"), reason="the store runs in Linux only")


@pytest.fixture(scope="module")
def store():
    spec = importlib.util.spec_from_file_location(
        "jjpstore", os.path.join(TOOLS, "jjpstore.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ------------------------------------------------------------- a tiny ISO9660
def _rec(name, lba, size, folder):
    n = len(name)
    b = bytearray(33 + n + (1 - n % 2))
    b[0] = len(b)
    struct.pack_into("<I", b, 2, lba)
    struct.pack_into(">I", b, 6, lba)
    struct.pack_into("<I", b, 10, size)
    struct.pack_into(">I", b, 14, size)
    b[25] = 2 if folder else 0
    b[32] = n
    b[33:33 + n] = name
    return bytes(b)


def make_iso(path, data, piece=b"SDA3.EXT4-PTCL-IMG.GZ.AA;1", joliet=True):
    """home/partimag/img/<piece> holding *data*, named the Joliet way."""
    def j(s):
        return s.encode("utf-16-be")
    names = [j("home"), j("partimag"), j("img"),
             j("sda3.ext4-ptcl-img.gz.aa")]
    out = bytearray(2048 * 24)
    out[16 * 2048:16 * 2048 + 7] = b"\x01CD001\x01"
    out[17 * 2048:17 * 2048 + 7] = b"\x02CD001\x01"
    out[17 * 2048 + 88:17 * 2048 + 91] = b"%/E"
    out[18 * 2048:18 * 2048 + 7] = b"\xffCD001\x01"
    for vd in (16, 17):
        r = _rec(b"\0", 19, 2048, True)
        out[vd * 2048 + 156:vd * 2048 + 156 + len(r)] = r
    for i, name in enumerate(names):
        last = i == 3
        r = _rec(name, 23 if last else 20 + i, len(data) if last else 2048,
                 not last)
        at = (19 + i) * 2048
        out[at:at + len(r)] = r
    out[23 * 2048:] = data
    out += b"\0" * (-len(out) % 2048)
    with open(path, "wb") as f:
        f.write(out)
    return str(path)


@pytest.fixture
def game(tmp_path, store):
    iso = make_iso(tmp_path / "Game v1.iso", b"first game" * 300)
    raw = tmp_path / "work.img"
    raw.write_bytes(b"\x11" * 70000 + b"\0" * 9000 + b"end")
    return iso, str(raw), store.base_for(iso, str(tmp_path))


def test_the_iso_is_told_apart_by_what_is_in_it(tmp_path, store):
    a = make_iso(tmp_path / "a.iso", b"one" * 900)
    b = make_iso(tmp_path / "b.iso", b"two" * 900)
    again = make_iso(tmp_path / "renamed.iso", b"one" * 900)
    assert store.identity(a) and store.identity(a) == store.identity(again)
    assert store.identity(a) != store.identity(b)


def test_a_file_that_is_no_iso_has_no_identity(tmp_path, store):
    p = tmp_path / "x.iso"
    p.write_bytes(b"not an iso" * 9000)
    assert store.identity(str(p)) is None


@needs_holes
def test_a_kept_game_comes_back_the_same(game, tmp_path, store):
    iso, raw, base = game
    assert store.state(iso, base) == "none"
    assert store.keep(iso, raw, base)
    assert store.state(iso, base) == "same"
    out = tmp_path / "out.img"
    assert store.take(iso, str(out), base)
    assert out.read_bytes() == open(raw, "rb").read()
    assert store.state(iso, base) == "same"         # a copy: it is still kept


@needs_holes
def test_another_game_under_the_same_name_is_refused(game, tmp_path, store):
    iso, raw, base = game
    store.keep(iso, raw, base)
    make_iso(iso, b"second game" * 300)
    assert store.state(iso, base) == "other"
    assert not store.take(iso, str(tmp_path / "out.img"), base)
    assert not (tmp_path / "out.img").exists()


@needs_holes
def test_a_copy_that_changed_or_says_nothing_is_refused(game, tmp_path, store):
    iso, raw, base = game
    store.keep(iso, raw, base)
    kept = os.path.join(base, "sda3.raw")
    with open(kept, "r+b") as f:
        f.write(b"changed")
    os.utime(kept, ns=(1, 1))
    assert store.state(iso, base) == "other"
    assert not store.take(iso, str(tmp_path / "out.img"), base)
    os.unlink(os.path.join(base, "sda3.id"))
    assert store.state(iso, base) == "unknown"
    assert not store.take(iso, str(tmp_path / "out.img"), base)


@needs_holes
def test_too_little_room_keeps_nothing(game, store):
    iso, raw, base = game
    assert not store.keep(iso, raw, base, spare=10, room=20)
    assert not os.path.exists(base)


@needs_holes
def test_a_copy_of_another_game_makes_room_for_this_one(game, tmp_path, store):
    iso, raw, base = game
    store.keep(iso, raw, base)
    make_iso(iso, b"second game" * 300)
    takes = os.stat(raw).st_blocks * 512
    dead = os.path.join(base, "sda3.raw.part.999999999")
    open(dead, "wb").close()
    # room for one copy only: the wrong one goes, and a dead run's part with it
    assert store.keep(iso, raw, base, spare=10, room=takes)
    assert store.state(iso, base) == "same" and not os.path.exists(dead)
    # this game's own copy never goes to make room for itself
    assert not store.keep(iso, raw, base, spare=10, room=takes)
    assert store.state(iso, base) == "same"


@needs_holes
def test_too_little_room_hands_over_the_kept_game(game, tmp_path, store,
                                                 monkeypatch):
    iso, raw, base = game
    store.keep(iso, raw, base)
    out = tmp_path / "out.img"
    monkeypatch.setattr(store, "_in_use", lambda p: False)
    assert store.take(iso, str(out), base, spare=GB, room=1000)
    assert out.read_bytes() == open(raw, "rb").read()
    assert store.state(iso, base) == "none"


@needs_holes
def test_a_kept_game_in_use_is_never_handed_over(game, tmp_path, store,
                                                monkeypatch):
    iso, raw, base = game
    store.keep(iso, raw, base)
    monkeypatch.setattr(store, "_in_use", lambda p: True)
    assert store.take(iso, str(tmp_path / "out.img"), base, spare=GB, room=1)
    assert store.state(iso, base) == "same"


@needs_holes
def test_a_killed_copy_is_not_a_kept_game(game, store, monkeypatch):
    iso, raw, base = game

    def die(*a, **k):
        raise KeyboardInterrupt
    monkeypatch.setattr(store, "copy_sparse", die)
    with pytest.raises(KeyboardInterrupt):
        store.keep(iso, raw, base)
    assert store.state(iso, base) == "none"
    # and what a kill -9 leaves carries the name the clean-up knows
    assert wsl_disk._is_safe_staging_path(
        "/var/tmp/jjp_raw_jjp_Wonka.part.123")


@needs_holes
def test_trim_drops_the_oldest_and_never_a_recent_one(tmp_path, store):
    for n, age in (("old", 9 * DAY), ("mid", 5 * DAY), ("new", 60)):
        d = tmp_path / ("jjp_" + n)
        d.mkdir()
        (d / "sda3.raw").write_bytes(b"x" * 40960)
        (d / ".used").write_bytes(b"")
        for p in (d / ".used", d):
            os.utime(p, (NOW - age, NOW - age))
    gone = store.trim(90000, str(tmp_path), now=NOW)
    assert [os.path.basename(g) for g in gone] == ["jjp_old"]
    gone = store.trim(0, str(tmp_path), now=NOW)
    assert [os.path.basename(g) for g in gone] == ["jjp_mid"]


def test_the_cap_is_the_apps_own(store):
    assert store.CAP_GB * GB == sk.CACHE_CAP_BYTES
    assert store.RECENT_SECS == sk.RECENT_SECS


# ------------------------------------------------------------ the app's cap
def _scan(cache):
    return {"free": 100 * GB, "used": 0, "staging": [], "live": set(),
            "held": set(), "deps": {},
            "cache": [{"root": "jjp", "path": p, "size": s, "last": NOW - a}
                      for p, s, a in cache]}


def test_right_after_a_build_only_the_cap_drops_games():
    s = _scan([("/var/tmp/jjp_A", 9 * GB, 60 * DAY),
               ("/var/tmp/jjp_B", 9 * GB, 40 * DAY),
               ("/var/tmp/jjp_C", 9 * GB, 60)])
    assert sk.plan_wsl(s, NOW, cap=40 * GB, aged=False) == []
    plan = sk.plan_wsl(s, NOW, cap=20 * GB, aged=False)
    assert [(p["path"], p["why"]) for p in plan] == [("/var/tmp/jjp_A", "cap")]


def test_trim_games_removes_only_what_is_over_the_cap(monkeypatch, tmp_path):
    monkeypatch.setenv("PAD_SPACE_STATE", str(tmp_path / "s.json"))
    monkeypatch.setenv("PAD_EMU_CACHE_CAP_GB", "20")
    monkeypatch.setattr(sk.time, "time", lambda: NOW)
    text = "\n".join(
        ["D\t%d\t0" % (100 * GB),
         "S\t%d\t%d\t/var/tmp/jjp_raw_X.img" % (GB, NOW - 9 * DAY)]
        + ["C\tjjp\t%d\t%d\t/var/tmp/jjp_%s" % (9 * GB, NOW - a, n)
           for n, a in (("A", 3 * DAY), ("B", 2 * DAY), ("C", 5))])
    monkeypatch.setattr(wsl_disk, "_wsl_script", lambda *a, **k: text)
    gone = []
    monkeypatch.setattr(wsl_disk, "delete", gone.extend)
    monkeypatch.setenv("PAD_SPACE_KEEPER", "0")
    assert sk.trim_games() == [] and gone == []
    monkeypatch.delenv("PAD_SPACE_KEEPER")
    monkeypatch.delenv("PAD_UI_NO_RIG", raising=False)
    monkeypatch.delenv("PAD_UI_CAPTURE", raising=False)
    sk.trim_games()
    assert gone == ["/var/tmp/jjp_A"]


def test_a_sparse_game_counts_what_it_really_takes():
    assert "--apparent" not in sk._SCAN and "du -sxb" not in sk._SCAN
    assert "du -sx -B1" in sk._SCAN


# ------------------------------------------------------- the app's own Write
class Exec:
    """An executor whose jjpstore.py answers what the test says."""

    def __init__(self, kept=True, room=True):
        self.ran, self.kept, self.room = [], kept, room

    def to_exec_path(self, p):
        return "/x/" + os.path.basename(p)

    def run(self, cmd, timeout=0):
        self.ran.append(cmd)
        if cmd.startswith("ls -1"):
            return "/iso/sda3.ext4-ptcl-img.gz.aa"
        if cmd.startswith("stat"):
            return str(5 * GB)
        if "dumpe2fs" in cmd:
            return ""
        return ""

    def stream(self, cmd, timeout=0):
        self.ran.append(cmd)
        if " take " in cmd and not self.kept:
            raise CommandError(cmd, 1, "")
        if " keep " in cmd and not self.room:
            raise CommandError(cmd, 1, "")
        yield "Completed: 100%"

    def kill(self):
        pass

    def did(self, word):
        return [c for c in self.ran if word in c]


def _write(monkeypatch, ex, cls=P.StandaloneModPipeline):
    monkeypatch.setattr(sk, "wsl_room", lambda: 90 * GB)
    monkeypatch.setattr(sk, "trim_games_soon", lambda: True)
    p = cls.__new__(cls)
    p.image_path, p.executor, p.cancelled = "C:/i/Wonka.iso", ex, False
    p.said = []
    p.log = lambda t, lvl="info": p.said.append(t)
    p.on_progress = p.on_phase = lambda *a: None
    p._iso_mount, p._iso_mounted, p._raw_img_path = None, False, None
    return p


def test_a_write_copies_the_kept_game(monkeypatch):
    ex = Exec(kept=True)
    p = _write(monkeypatch, ex)
    p._phase_extract()
    assert ex.did(" take ") and not ex.did("partclone.restore -C")
    assert not ex.did(" keep ")
    assert any("kept from an earlier run" in t for t in p.said)


def test_a_first_write_unpacks_and_keeps(monkeypatch):
    ex = Exec(kept=False)
    p = _write(monkeypatch, ex)
    p._phase_extract()
    order = [next(i for i, c in enumerate(ex.ran) if w in c)
             for w in (" take ", "partclone.restore -C", " keep ")]
    assert order == sorted(order)
    assert "--spare %d" % sk.FLOOR_BYTES in ex.did(" keep ")[0]


def test_no_room_to_keep_it_never_fails_a_write(monkeypatch):
    p = _write(monkeypatch, Exec(kept=False, room=False))
    p._phase_extract()
    assert any("Not enough free space to keep" in t for t in p.said)


def test_a_cancel_while_copying_stops_the_run(monkeypatch):
    p = _write(monkeypatch, Exec(kept=True))
    p.cancelled = True
    p._check_cancel = lambda: None
    with pytest.raises(P.PipelineError):
        p._run_kept_game("take", "")


def test_a_kept_game_that_will_not_mount_is_not_used_twice(monkeypatch):
    ex = Exec(kept=True)
    p = _write(monkeypatch, ex)
    p._raw_img_path = "/var/tmp/jjp_raw_Wonka.img"
    assert p._take_kept_game()
    p._drop_kept_game()
    assert ex.did(" drop ") and not p._take_kept_game()


def test_the_mac_toolbox_keeps_the_game(monkeypatch, tmp_path):
    """PAD-2452: the tool goes through the shared folder (the app's own is
    not in the container), and the Mac's own drive is the limit."""
    ex = DockerExecutor.__new__(DockerExecutor)
    monkeypatch.setattr(ex, "_cache_dir", lambda: str(tmp_path), raising=False)
    monkeypatch.setattr(ex, "to_exec_path", lambda f: "/x/" + os.path.basename(f), raising=False)
    monkeypatch.setattr(P, "_engine_disk_free", lambda: 33 * GB)
    p = _write(monkeypatch, ex)
    iso = tmp_path / "Wonka.iso"
    iso.write_bytes(b"x" * 1000)
    p.image_path = str(iso)
    cmd = p._kept_game_cmd("take", *p._kept_game_room())
    assert cmd.startswith("python3 /x/jjpstore.py take --iso /x/Wonka.iso")
    assert (tmp_path / "jjpstore.py").is_file()
    assert cmd.endswith("--spare %d --room %d" % (sk.FLOOR_BYTES + 1010, 33 * GB))


def test_the_changed_working_copy_goes_after_a_write(monkeypatch):
    ex = Exec()
    p = _write(monkeypatch, ex)
    p._raw_img_path = "/var/tmp/jjp_raw_Wonka.img"
    p._delete_working_image()
    assert ex.did("rm -f '/var/tmp/jjp_raw_Wonka.img'")
    ex.ran.clear()
    p.image_path = "C:/i/raw.img"           # the user's own image: untouched
    p._delete_working_image()
    assert not ex.ran


@pytest.mark.skipif(sys.platform == "win32", reason="the script runs in Linux only")
def test_a_killed_restores_part_goes_with_the_next_one(tmp_path):
    text = open(os.path.join(TOOLS, "mount.sh")).read()
    loop = text[text.index('    for old in "$dest".part.*'):]
    loop = loop[:loop.index("    done") + 8]
    dest = tmp_path / "sda3.raw"
    dead, live = tmp_path / "sda3.raw.part.999999999", tmp_path / (
        "sda3.raw.part.%d" % os.getpid())
    for f in (dest, dead, live):
        f.write_bytes(b"x")
    subprocess.run(["bash", "-c", "dest=$1\n" + loop, "_", str(dest)])
    assert dest.exists() and live.exists() and not dead.exists()


def test_a_kept_game_is_listed_with_the_unpacked_games(tmp_path, monkeypatch):
    """It is there on purpose: not among what crashed runs left behind."""
    from pinball_decryptor.core import host_temp
    from tests.webui_harness import web_app
    monkeypatch.setattr(host_temp, "usage", lambda: None)
    monkeypatch.setattr(host_temp, "scan", lambda: [])
    monkeypatch.setattr(
        wsl_disk, "_wsl_bash", lambda *a, **k:
        "%d\t/var/tmp/jjp_wonka\n%d\t/var/tmp/jjp_raw_Wonka.img\n"
        % (9 * GB, 5 * GB))
    found = wsl_disk.scan_staging()
    assert [(e["detail"], e.get("kind")) for e in found] == [
        ("Unpacked game: wonka", "game"), ("Wonka", None)]
    with web_app(tmp_path, mfr="jjp") as w:
        svc = w.window.service("shellx")
        w.call("shellx.disk_open")
        end = time.time() + 10
        while w.state("shellx")["disk"]["busy"] and time.time() < end:
            w.drain(0.05)
        svc._disk_scan_id += 1
        svc._disk_apply_scan(svc._disk_scan_id, {
            "wsl_ok": True, "wsl_entries": found, "rig_entries": [],
            "host_entries": [], "emu_entries": []})
        assert {(e["location"], e["path"]) for e in svc._disk["entries"]} == {
            ("rig", "/var/tmp/jjp_wonka"),
            ("wsl", "/var/tmp/jjp_raw_Wonka.img")}
