"""PAD-2330: this computer remembers what it last sent to a machine, so the next Send starts sending at once.  The
record is only a hint: whatever is taken from it is read on the machine before the Send ends."""

import os
import re
import threading

import pytest

from pinball_decryptor.core import machine_sends as MS
from pinball_decryptor.core import remote_send as R
from pinball_decryptor.core import send_pieces as SP
from tests.test_pad1543_send_shared_store import NEW as STORE_NEW
from tests.test_pad1543_send_shared_store import OLD as STORE_OLD
from tests.test_pad1543_send_shared_store import SHARED, StoreMachine, StoreTarget, as_fs, blob, names_on
from tests.test_remote_send import (BUILD_RANGES, NEW_ROOT, SSH_ROOT, STOCK_GAMES, FakeTarget, _counting, as_machine,
                                    build_games, make_plan)
from tests.test_remote_send_hash_cache import CachingMachine
from tests.test_send_pieces import P, PieceMachine, hashes, rnd

A, B, C = rnd(P * 40, 1), rnd(P * 30, 2), rnd(P * 20, 3)
KEEP, SCENE, GAME = "/games/kingkong/keep.bin", "/games/kingkong/scene.asset", "/games/kingkong/game"


def games(scene, game=b"ELF version 1", keep=B):
    return {"kingkong": ("dir",), "kingkong/game": ("file", game, {"mode": 0o755}),
            "kingkong/scene.asset": ("file", scene, {"block": 500}), "kingkong/keep.bin": ("file", keep, {"block": 900}),
            "kingkong/other.bin": ("file", C, {"block": 950}), "game": ("link", "/games/kingkong/game")}


V1 = games(A)
V2 = games(A[:P * 10] + rnd(P * 2, 4) + A[P * 12:], b"ELF version 2")


class Box(CachingMachine, PieceMachine):
    """A machine with the piece helper, a record of its own and a second connection; ``log`` is what was asked of it."""

    def __init__(self, **kw):
        self.identity = ("ssh-ed25519", "AAAAbox")
        self.log, self.wrote, self.lane = [], threading.Event(), "ok"
        super().__init__(**kw)

    def _note(self, what, *a):
        self.log.append((what,) + a)
        if what == "write":
            self.wrote.set()

    def _w(self, path):
        super()._w(path)
        self._note("write", path)

    def file_sha1s(self, paths):
        self._note("read", *paths)
        return super().file_sha1s(paths)

    def piece_hashes(self, paths):
        self._note("pieces", *paths)
        return super().piece_hashes(paths)

    def block_hashes(self, path, *a):
        self._note("blocks", path)
        return super().block_hashes(path, *a)

    def reboot(self):
        self._note("reboot")
        super().reboot()

    def copy_pieces(self, copies):
        real = self.fs
        n = super().copy_pieces(copies)
        new, self.fs = self.fs, real
        for path in {c[2] for c in copies}:
            self.fs[path] = new[path]
        return n

    def check_lane(self):
        if self.lane == "none":
            raise R.SendError("no second connection")
        return _Lane(self)

    def offline(self, path, data):
        """Patched with the card in a computer: the same size, times and inode."""
        assert len(data) == len(self.fs[path][1])
        dict.__setitem__(self.fs, path, ("file", data) + self.fs[path][2:])

    def before_the_first_write(self):
        i = next(i for i, e in enumerate(self.log) if e[0] == "write" and e[1].startswith("/games/"))
        return [p for e in self.log[:i] if e[0] in ("read", "pieces", "blocks") for p in e[1:]
                if p.startswith("/games/")]


class _Lane:
    def __init__(self, box):
        self.box, self.closed = box, False

    def file_sha1s(self, paths):
        # it answers only once the Send has written: a Send that waited for it first would find nothing here
        assert self.box.wrote.wait(5)
        if self.box.lane == "dies":
            raise R.SendError("The second connection to the machine dropped.")
        self.box._note("lane", *paths)
        return super(CachingMachine, self.box).file_sha1s(paths)

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def small(monkeypatch):
    monkeypatch.setattr(SP, "PIECE", P)
    monkeypatch.setattr(R.time, "sleep", lambda s: None)


def target(spec):
    return FakeTarget(spec, NEW_ROOT)


def sent_to(**kw):
    """A machine this computer has sent V1 to."""
    m = Box(games=STOCK_GAMES, root=SSH_ROOT, **kw)
    R.sync(target(V1), m)
    assert m.view(R.GAMES) == as_machine(V1)
    m.log.clear()
    m.wrote.clear()
    m.rebooted = False
    return m


def again(m, spec=V2):
    said = []
    line = R.sync(target(spec), m, log=lambda t, *a: said.append(t))
    assert m.view(R.GAMES) == as_machine(spec)
    assert not any(p.endswith(R.TMP_TAG) for p in m.fs)
    return line, "\n".join(said)


def checked(m):
    """The files read whole before the restart."""
    return {p for e in m.log[:m.log.index(("reboot",))] if e[0] in ("lane", "read") for p in e[1:]}


# ------------------------------------------------------------------ the full Send
def test_after_pads_own_restart_nothing_is_read_before_the_first_write():
    m = sent_to()
    _uploads, written = _counting(m)
    again(m)
    assert m.before_the_first_write() == []
    assert sum(n for p, n in written if p.startswith(SCENE)) == P * 2         # still only what differs


def test_after_a_power_off_the_send_starts_at_once_and_reads_every_file_before_it_ends():
    m = sent_to()
    m.power_cycle()
    _line, said = again(m)
    assert m.before_the_first_write() == []
    assert {KEEP, "/games/kingkong/other.bin"} <= checked(m)
    assert "haven't been touched since this computer's last Send" in said
    # read now, they are in the machine's own record: nothing is read again next time
    m.log.clear()
    assert again(m)[0] == "The machine already has this image."
    assert not [e for e in m.log if e[0] in ("read", "lane")]


def test_the_full_compare_switch_reads_the_machine_as_before(monkeypatch):
    m = sent_to()
    m.power_cycle()
    monkeypatch.setenv("PAD_SEND_FULL_COMPARE", "1")
    again(m)
    assert {KEEP, SCENE} <= set(m.before_the_first_write())


def test_a_file_changed_on_the_machine_is_read_first():
    m = sent_to()
    m.fs[KEEP] = ("file", rnd(len(B), 9), 0o644)
    m.fs[SCENE] = ("file", rnd(len(A), 10), 0o644)
    again(m)
    assert {KEEP, SCENE} <= set(m.before_the_first_write())


@pytest.mark.parametrize("lane", ["ok", "none", "dies"])
def test_an_unchanged_file_patched_off_the_machine_is_noticed_and_put_right(lane):
    m = sent_to()
    m.offline(KEEP, B[:P * 4] + rnd(P, 11) + B[P * 5:])
    m.power_cycle()
    m.lane = lane
    _line, said = again(m)
    assert KEEP not in m.before_the_first_write() and KEEP in checked(m)
    assert "the card was changed outside the machine" in said and KEEP in said
    m.log.clear()
    assert again(m)[0] == "The machine already has this image."


def test_a_changed_file_patched_off_the_machine_still_comes_out_right():
    m = sent_to()
    bad = bytearray(A)
    bad[P * 20:P * 21] = rnd(P, 12)                     # a piece the record says needn't be sent
    m.offline(SCENE, bytes(bad))
    m.power_cycle()
    again(m)
    assert m.before_the_first_write() == [] and ("blocks", SCENE) in m.log


def test_a_program_patched_off_the_machine_still_comes_out_right():
    old = b"ELF" + rnd(P * 20, 20)
    m = Box(games=STOCK_GAMES, root=SSH_ROOT)
    R.sync(target(games(A, old)), m)
    m.offline(GAME, old[:P * 9] + rnd(P, 21) + old[P * 10:])
    m.power_cycle()
    again(m, games(A, old[:-5] + b"v2end"))


def test_nothing_to_send_is_made_sure_of_before_it_is_said():
    m = sent_to()
    m.power_cycle()
    m.wrote.set()
    assert again(m, V1)[0] == "The machine already has this image."
    assert KEEP in {p for e in m.log if e[0] == "read" for p in e[1:]}
    m.offline(KEEP, rnd(len(B), 13))
    m.power_cycle()
    assert "it is restarting" in again(m, V1)[0]


def test_only_a_system_file_to_send_still_puts_a_patched_game_file_right():
    m = sent_to()
    m.offline(KEEP, rnd(len(B), 14))
    m.power_cycle()
    m.lane = "none"
    m.fs["/etc/version"] = ("file", b"0.9", 0o644)
    again(m, V1)
    assert m.rebooted and m.rw == {R.GAMES: False, R.ROOT: False}


def test_canceling_while_the_check_goes_on_stops_it():
    m = sent_to()
    m.power_cycle()
    stop = []

    def progress(_done, _total, what=""):
        if what == R._Unread.WHAT:
            stop.append(1)
    m.lane = "none"
    with pytest.raises(R.SendError, match="canceled"):
        R.sync(target(V2), m, progress=progress, cancel=lambda: bool(stop))
    assert not m.rebooted and not [t for t in threading.enumerate() if t.name == "pad-send-check"]
    m.lane = "ok"
    again(m)                                            # and the next Send finishes it


# ------------------------------------------------------------------ the quick Send
def test_a_quick_send_after_a_power_off_reads_its_unchanged_files_while_it_sends():
    def plan(video):
        g = build_games()
        g["kingkong/video.mp4"] = ("file", video, {"block": 85 + len(video)})
        return make_plan(STOCK_GAMES, g, BUILD_RANGES)
    m = Box(games=STOCK_GAMES)
    R.send(plan(b"video one!!"), m)
    kept = "/games/pad/mode.so"
    assert kept in MS.MachineRecord(m.identity, m.mounts_info).files
    for patched in (False, True):
        m.power_cycle()
        m.stated.clear()
        m.log.clear()
        m.wrote.clear()
        want = m.fs[kept][1]
        if patched:
            m.offline(kept, bytes(reversed(want)))
        R.send(plan(b"video two!" + b"!" * (2 + patched)), m)
        first = next(i for i, e in enumerate(m.log) if e[0] == "write" and e[1].endswith(R.TMP_TAG))
        # not asked for before the new video had gone over
        assert not [e for e in m.log[:first] if e[0] in ("lane", "read") and kept in e[1:]]
        assert kept in {p for e in m.log if e[0] in ("lane", "read") for p in e[1:]}
        assert m.fs[kept][1] == want
        assert m.rebooted is patched                    # put right in place: the machine restarts


def test_a_quick_send_with_nothing_to_send_reads_the_files_first():
    m = Box(games=STOCK_GAMES)
    build = make_plan(STOCK_GAMES, build_games(), BUILD_RANGES)
    R.send(build, m)
    m.power_cycle()
    m.offline("/games/pad/mode.so", bytes(reversed(m.fs["/games/pad/mode.so"][1])))
    want = as_machine(build_games())
    m.log.clear()
    assert R.send(make_plan(STOCK_GAMES, build_games(), BUILD_RANGES), m) != "The machine already has this build."
    assert m.view(R.GAMES) == want


# ------------------------------------------------------------------ the record
def _files():
    return sorted(f for f in os.listdir(MS.folder()) if f.endswith(MS.SUFFIX))


def test_each_machine_has_its_own_record_with_nothing_of_it_in_the_name():
    m = sent_to()
    (name,) = _files()
    with open(os.path.join(MS.folder(), name), "rb") as f:
        data = f.read()
    assert b"AAAAbox" not in data and "AAAA" not in name
    assert MS.MachineRecord(m.identity, m.mounts_info).files[SCENE][2] == b"".join(
        bytes.fromhex(h) for h in hashes(A)[1])
    assert not MS.MachineRecord(("ssh-ed25519", "AAAAanother"), m.mounts_info).files
    assert not MS.MachineRecord(m.identity, dict(m.mounts_info, **{R.GAMES: "179:7 /"})).files


@pytest.mark.parametrize("spoil", [lambda d: b"", lambda d: b"not a record\n", lambda d: d[:-7],
                                   lambda d: b"[]\n", lambda d: b"\xff\xfe\n" + d])
def test_a_record_that_cant_be_read_is_no_record(spoil):
    m = sent_to()
    path = os.path.join(MS.folder(), _files()[0])
    with open(path, "rb") as f:
        data = f.read()
    with open(path, "wb") as f:
        f.write(spoil(data))
    m.power_cycle()
    again(m)
    assert {KEEP, SCENE} <= set(m.before_the_first_write())


def test_the_newest_machines_are_kept():
    for i in range(MS.KEEP + 3):
        rec = MS.MachineRecord(("k", "m%d" % i), {})
        rec.save()
        os.utime(rec.path, (i + 1, i + 1))
    assert len(_files()) == MS.KEEP
    assert os.path.exists(rec.path)


def test_a_file_no_longer_on_the_image_leaves_the_record():
    m = sent_to()
    spec = {k: v for k, v in V2.items() if k != "kingkong/other.bin"}
    again(m, spec)
    assert set(MS.MachineRecord(m.identity, m.mounts_info).files) == {KEEP, SCENE, GAME}


def test_a_machine_that_cant_say_who_it_is_is_compared_as_before():
    m = Box(games=STOCK_GAMES, root=SSH_ROOT)
    m.identity = None
    R.sync(target(V1), m)
    assert not os.path.isdir(MS.folder()) or not _files()
    m.power_cycle()
    m.log.clear()
    again(m)
    assert KEEP in m.before_the_first_write()


# ------------------------------------------------------------------ the parts
def test_a_files_sha1_and_pieces_come_from_one_read():
    data = rnd(P * 7 + 13, 30)
    for step in (1, 50, P, P * 3 + 1, len(data)):
        whole, pieces = SP.digests((i, data[i:i + step]) for i in range(0, len(data), step))
        assert (len(data), SP.hexes(pieces)) == hashes(data)
        assert whole == R._sha1_chunks([(0, data)])
    assert SP.digests([]) == (R._sha1_chunks([]), b"")


def test_a_game_partition_mounted_elsewhere_isnt_vouched_for_across_a_power_off():
    m = CachingMachine()
    path = R.MULTI_MOUNTS[0] + "/p3/kingkong/video.mp4"
    m.write_hash_cache({"boot": "boot-0", "btime": 1, "mounts": m.mounts_info, "rebooting": False, "v": 1,
                        "files": {path: [5, 0, 7, 1, "ab"], "/etc/version": [5, 0, 8, 1, "cd"]}})
    c = R.HashCache(m, keep_root=True)
    assert path not in c.files
    assert not c._lasting(path) and c._lasting("/etc/version")


def test_the_checking_connection_never_dials_again_and_reads_after_the_send(monkeypatch):
    lane = R.SshMachine.__new__(R.SshMachine)
    lane.sh = lambda script, **kw: (scripts.append(script), (0, ""))[1]
    scripts = []
    monkeypatch.setattr(R, "_connect_lane", lambda host, port, identity: lane)
    m = R.SshMachine.__new__(R.SshMachine)
    m.host, m.port, m.identity = "machine", 22, ("k", "x")
    assert m.check_lane() is lane
    with pytest.raises(R.SendError):
        lane.reconnect()
    lane.file_sha1s(["/games/a"])
    m.sh = lane.sh
    m.file_sha1s(["/games/a"])
    assert "nice" in scripts[0] and "nice" not in scripts[1]


# ------------------------------------------------------------------ a multi-boot card whose games share one store
class StoreBox(Box, StoreMachine):
    """A :class:`Box` that keeps inodes: one file under several names."""


def test_a_shared_store_starts_at_once_after_a_power_off(monkeypatch):
    """Its files are named for their bytes, so the machine's own record of them already lasts (PAD-1754)."""
    monkeypatch.setattr(R, "DELTA_BLOCK", 1024)
    monkeypatch.setattr(R, "_BLOB_NAME", re.compile(r"[0-9a-f]{40}$"))      # the stand-in store's shorter names
    m = StoreBox(games=STORE_OLD)
    R.sync(StoreTarget(STORE_OLD), m)
    m.log.clear()
    m.wrote.clear()
    m.power_cycle()
    R.sync(StoreTarget(STORE_NEW), m)
    assert m.before_the_first_write() == []
    assert m.view(R.GAMES) == as_fs(STORE_NEW)
    assert m.names() == names_on(STORE_NEW)
    assert m.fs["/games/" + blob(SHARED)][1] == SHARED
