"""PAD-2456: a Send reads the files back while the rest are still going, over a second connection, and big ones in
parts.  What it finds wrong is the same as when every file was read again at the end."""
import hashlib
import io
import random
import threading
import time

import pytest

from pinball_decryptor.core import remote_send as R
from pinball_decryptor.core import remote_send_jjp as J
from pinball_decryptor.core import send_arrivals as A
from pinball_decryptor.core import send_pieces as SP
from tests.test_pad1587_jjp_remote_access import PIC, Jjp, _build
from tests.test_remote_send import (BUILD_RANGES, STOCK_GAMES, FakeMachine, FakeTarget, SSH_ROOT, as_machine,
                                    build_games, make_plan)
from tests.test_send_pieces import PieceMachine

P = 64
WORDS = "These files did not arrive intact: %s."


@pytest.fixture(autouse=True)
def small(monkeypatch):
    monkeypatch.setattr(SP, "PIECE", P)
    monkeypatch.setattr(A, "CHECK_SPAN", P * 4)
    monkeypatch.setattr(A.Arrivals, "WAIT", 0.01)
    monkeypatch.setattr(R, "RAW_MIN", P * 2)
    monkeypatch.delenv("PAD_SEND_CHECK_AFTER", raising=False)


def rnd(n, seed=1):
    return random.Random(seed).randbytes(n)


def sha1(data):
    return hashlib.sha1(data).hexdigest()


class Conn:
    """A connection that reads *box*'s files: the Send's own, or the second one."""

    def __init__(self, box, name):
        self.box, self.name, self.closed = box, name, False

    def _go(self):
        if self.name == "lane":
            assert self.box.gate.wait(20)
            if self.box.drops > 0:
                self.box.drops -= 1
                raise OSError("connection reset")

    def file_sha1s(self, paths):
        self._go()
        self.box.read += [(self.name, p, None) for p in paths]
        return {p: ("file", sha1(self.box.files[p])) for p in paths if p in self.box.files}

    def check_ranges(self, ranges, helper=None):
        self._go()
        if self.box.no_ranges:
            return {}
        self.box.read += [(self.name, p, off) for off, _n, p in ranges]
        out = {}
        for off, n, p in ranges:
            data = self.box.files[p]
            part = data[off:off + n]
            out[(p, off)] = (len(data), b"".join(hashlib.sha1(part[i:i + P]).digest()
                                                 for i in range(0, len(part), P)))
        return out

    def close(self):
        self.closed = True


class Box(Conn):
    def __init__(self, lane=True, helper=True):
        super().__init__(self, "own")
        self.files, self.read, self.moved = {}, [], []
        self.lane, self.helper, self.drops, self.dials, self.no_ranges = lane, helper, 0, 0, False
        self.gate = threading.Event()
        self.gate.set()

    def pieces_ready(self):
        return self.helper

    def check_lane(self):
        self.dials += 1
        return Conn(self, "lane") if self.lane else None

    def commit(self, renames, links, deletes):
        for tmp, final in renames:
            self.files[final] = self.files.pop(tmp)
            self.moved.append(final)


def digests(data):
    return lambda: (sha1(data), b"".join(hashlib.sha1(data[i:i + P]).digest() for i in range(0, len(data), P)))


def expect(arr, name, data, **kw):
    path = kw.pop("path", "/" + name + ".tmp")
    if "final" in kw:
        arr.temps.append(path)
    return arr.expect(name, path, len(data), sha1(data), WORDS, digests=digests(data), **kw)


def until(what):
    end = time.monotonic() + 20
    while not what():
        assert time.monotonic() < end, "nothing happened"
        time.sleep(0.005)


# ------------------------------------------------------------------ the checker
def test_nothing_is_read_before_the_machine_has_it():
    box, data = Box(), rnd(P * 12)
    arr = A.Arrivals(box)
    e = expect(arr, "big", data)
    other = expect(arr, "small", b"x")
    box.files["/small.tmp"] = b"x"
    other.done()                                    # starts the second connection
    until(lambda: other.ok)
    box.files["/big.tmp"] = data[:P * 5]
    e(P * 5)
    until(lambda: ("lane", "/big.tmp", 0) in box.read)
    time.sleep(0.05)
    assert [r for r in box.read if r[1] == "/big.tmp"] == [("lane", "/big.tmp", 0)]
    box.files["/big.tmp"] = data
    e(P * 12)
    until(lambda: ("lane", "/big.tmp", P * 4) in box.read)
    assert e.ok is None                             # its last part waits for all of it
    e.done()
    arr.finish()
    assert e.ok and sorted(r[2] for r in box.read if r[1] == "/big.tmp") == [0, P * 4, P * 8]


@pytest.mark.parametrize("at", [0, P * 6 + 3, P * 12 + 9])
def test_one_wrong_byte_in_a_big_file_ends_the_send(at):
    box, data = Box(), rnd(P * 12 + 10)
    arr = A.Arrivals(box)
    e = expect(arr, "big", data)
    box.files["/big.tmp"] = data[:at] + bytes([data[at] ^ 1]) + data[at + 1:]
    e(len(data))
    e.done()
    with pytest.raises(R.SendError, match="did not arrive intact: big"):
        arr.finish()
    arr.stop()


@pytest.mark.parametrize("got", [lambda d: d + b"more", lambda d: d[:-1], lambda d: d[:P * 8]])
def test_a_file_of_the_wrong_length_ends_the_send(got):
    box, data = Box(), rnd(P * 12)
    arr = A.Arrivals(box)
    e = expect(arr, "big", data)
    box.files["/big.tmp"] = got(data)
    e.done()
    with pytest.raises(R.SendError, match="big"):
        arr.finish()
    arr.stop()


def test_a_send_of_one_big_file_is_read_while_it_goes():
    """No file has finished yet, so nothing but the part itself can start the second connection."""
    box, data = Box(), rnd(P * 12)
    arr = A.Arrivals(box)
    e = expect(arr, "big", data)
    e(P * 3)                                        # the first part isn't all there yet
    assert box.dials == 0
    box.files["/big.tmp"] = data[:P * 5]
    e(P * 5)
    until(lambda: box.read == [("lane", "/big.tmp", 0)])
    box.files["/big.tmp"] = data
    e.done()
    arr.finish()
    assert e.ok


def test_a_wrong_part_is_told_while_the_file_still_goes():
    box, data = Box(), rnd(P * 40)
    arr = A.Arrivals(box)
    first = expect(arr, "first", b"x")
    box.files["/first.tmp"] = b"x"
    first.done()
    e = expect(arr, "big", data)
    box.files["/big.tmp"] = b"\0" * P * 5
    e(P * 5)
    until(lambda: e.ok is False)
    with pytest.raises(R.SendError, match="big"):
        arr.check()
    arr.stop()


def test_a_file_that_starts_over_forgets_what_was_read_of_it():
    box, data = Box(), rnd(P * 12)
    arr = A.Arrivals(box)
    first = expect(arr, "first", b"x")
    box.files["/first.tmp"] = b"x"
    first.done()
    e = expect(arr, "big", data)
    box.files["/big.tmp"] = b"\0" * P * 5
    e(P * 5)
    until(lambda: e.ok is False)
    e(0)                                            # the connection dropped: it is sent again
    assert e.ok is None
    box.files["/big.tmp"] = data
    e(P * 12)
    e.done()
    arr.finish()
    assert e.ok


def test_an_answer_about_an_earlier_try_does_not_count():
    box, data = Box(), rnd(P * 12)
    arr = A.Arrivals(box)
    e = expect(arr, "big", data)
    e(P * 5)
    batch = arr._take(False)
    e(0)
    arr._answer(batch, {0: False}, False)
    assert e.ok is None and not arr._queue


@pytest.mark.parametrize("drops", [1, 3, 100])
def test_a_second_connection_that_drops_is_never_a_wrong_file(drops):
    box, data = Box(), rnd(P * 40)
    box.drops = drops
    arr = A.Arrivals(box)
    e = expect(arr, "big", data)
    box.files["/big.tmp"] = data
    e(len(data))
    e.done()
    if drops == 100:
        until(lambda: arr._alone)
        assert box.dials == A.Arrivals.TRIES
    arr.finish()
    assert e.ok and not arr.busy()


def test_without_a_second_connection_everything_is_checked_at_the_end():
    box = Box(lane=False)
    arr = A.Arrivals(box)
    for i in range(5):
        data = rnd(P * 9, i)
        e = expect(arr, "f%d" % i, data)
        box.files[e.path] = data
        e.done()
    arr.finish()
    assert box.dials == 1 and {r[0] for r in box.read} == {"own"}
    e = expect(arr, "bad", b"right")
    box.files[e.path] = b"wrong"
    e.done()
    with pytest.raises(R.SendError, match="bad"):
        arr.finish()


def test_without_the_helper_files_are_read_whole():
    box, data = Box(helper=False), rnd(P * 40)
    arr = A.Arrivals(box)
    e = expect(arr, "big", data)
    box.files[e.path] = data
    e(len(data))
    assert not arr._queue
    e.done()
    arr.finish()
    assert [r[2] for r in box.read] == [None]


def test_a_helper_that_stops_answering_leaves_the_file_to_be_read_whole():
    box, data = Box(), rnd(P * 40)
    box.no_ranges = True
    arr = A.Arrivals(box)
    e = expect(arr, "big", data)
    box.files[e.path] = data
    e.done()
    arr.finish()
    assert e.ok and set(box.read) == {("own", e.path, None)}


def test_a_file_that_is_not_there_is_a_wrong_file():
    box = Box(lane=False)
    arr = A.Arrivals(box)
    expect(arr, "gone", b"x").done()
    with pytest.raises(R.SendError, match="gone"):
        arr.finish()


def test_a_file_goes_into_place_only_once_checked():
    box = Box()
    box.gate.clear()
    temps = []
    arr = A.Arrivals(box, temps)
    for name in "ab":
        e = expect(arr, name, name.encode(), final="/" + name)
        box.files[e.path] = name.encode()
        e.done()
    arr.settle()
    assert not box.moved and temps == ["/a.tmp", "/b.tmp"]
    box.gate.set()
    arr.finish()
    assert sorted(box.moved) == ["/a", "/b"] and not temps


def test_a_wrong_file_that_can_be_put_right_is():
    box, data = Box(), rnd(P * 12)
    arr = A.Arrivals(box, [])
    e = expect(arr, "big", data, final="/big", repair=lambda: box.files.__setitem__("/big.tmp", data))
    box.files["/big.tmp"] = data[:-1] + b"?" if data[-1:] != b"?" else data[:-1] + b"!"
    e.done()
    arr.finish()
    assert box.files["/big"] == data and box.moved == ["/big"]


def test_cancel_ends_the_wait_and_the_second_connection():
    box, stop = Box(), []
    box.gate.clear()
    arr = A.Arrivals(box, cancel=lambda: bool(stop))
    e = expect(arr, "a", b"x")
    box.files[e.path] = b"x"
    e.done()
    until(lambda: arr._out)
    stop.append(1)
    with pytest.raises(R.SendError, match="canceled"):
        arr.finish()
    box.gate.set()
    arr.stop()
    assert not arr._thread.is_alive() and arr._lane is None


def test_pad_send_check_after_reads_nothing_until_the_end(monkeypatch):
    monkeypatch.setenv("PAD_SEND_CHECK_AFTER", "1")
    box, data = Box(), rnd(P * 40)
    arr = A.Arrivals(box)
    e = expect(arr, "big", data)
    box.files[e.path] = data
    e(len(data))
    e.done()
    assert not box.read and box.dials == 0
    arr.finish()
    assert box.read == [("own", e.path, None)]


def test_the_bar_moves_to_the_end_over_many_files():
    box, said = Box(), []
    arr = A.Arrivals(box)
    for i in range(900):
        data = rnd(20, i)
        e = expect(arr, "f%d" % i, data)
        box.files[e.path] = data
        e.done()
    arr.finish(lambda done, total, what: said.append((done, total, what)))
    assert said[-1] == (18000, 18000, A.Arrivals.WHAT)
    assert [s[0] for s in said] == sorted(s[0] for s in said)
    assert sorted(r[1] for r in box.read) == sorted("/f%d.tmp" % i for i in range(900))     # each once


# ------------------------------------------------------------------ the Sends
class Reader:
    """The second connection to a stand-in machine."""

    def __init__(self, m):
        self.m = m

    def file_sha1s(self, paths):
        return self.m._sums(paths, "lane")

    def check_ranges(self, ranges, helper=None):
        return self.m._parts(ranges, "lane")

    def close(self):
        pass


class Checked:
    """A stand-in machine whose files are read back as they arrive."""
    flip = None                                     # the end of the name of a file the card gets wrong

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.asked = []

    def pieces_ready(self):
        return True

    def check_lane(self):
        return Reader(self)

    def _data(self, p):
        e = self.fs.get(p)
        return e[1] if e and e[0] == "file" else None

    def _sums(self, paths, who):
        self.asked += [(who, p, None) for p in paths]
        return {p: ("file", sha1(self._data(p))) for p in paths if self._data(p) is not None}

    def _parts(self, ranges, who):
        self.asked += [(who, p, off) for off, _n, p in ranges]
        out = {}
        for off, n, p in ranges:
            data = self._data(p)
            if data is not None:
                part = data[off:off + n]
                out[(p, off)] = (len(data), b"".join(hashlib.sha1(part[i:i + P]).digest()
                                                     for i in range(0, len(part), P)))
        return out

    def file_sha1s(self, paths):
        return self._sums(paths, "own")

    def check_ranges(self, ranges, helper=None):
        return self._parts(ranges, "own")

    def upload(self, path, fileobj, size, *a, **kw):
        super().upload(path, fileobj, size, *a, **kw)
        if self.flip and path.endswith(self.flip + R.TMP_TAG):
            kind, data, mode = self.fs[path]
            at = len(data) // 2
            self.fs[path] = (kind, data[:at] + bytes([data[at] ^ 1]) + data[at + 1:], mode)
        if getattr(fileobj, "arrived", None) is not None:
            fileobj.arrived(size)


class Quick(Checked, FakeMachine):
    pass


class Full(Checked, PieceMachine):
    def commit(self, renames, links, deletes):
        super().commit(renames, links, deletes)
        self.events += [("ln", e[0]) for e in links]

    def write_ranges(self, path, ranges):
        if self.flip and self.flip in path:
            ranges = [(off, data[:-1] + bytes([data[-1] ^ 1])) for off, data in ranges]
        super().write_ranges(path, ranges)


def _big_build():
    games = build_games()
    games["kingkong/video.mp4"] = ("file", rnd(P * 30, 5), {"block": 300, "mtime": 9})
    return games


def test_a_quick_send_reads_a_big_file_in_parts_and_puts_it_in_place():
    m = Quick()
    games = _big_build()
    R.send(make_plan(STOCK_GAMES, games, BUILD_RANGES), m)
    assert m.fs["/games/kingkong/video.mp4"][1] == games["kingkong/video.mp4"][1]
    offs = sorted(o for _w, p, o in m.asked if "video.mp4" in p and p.endswith(R.TMP_TAG) and o is not None)
    assert offs == list(range(0, P * 30, P * 4))
    assert not any(p.endswith(R.TMP_TAG) for p in m.fs)


@pytest.mark.parametrize("name", ["video.mp4", "mode.so"])
@pytest.mark.parametrize("after", ["0", "1"])
def test_a_quick_send_with_a_wrong_file_changes_nothing(monkeypatch, name, after):
    monkeypatch.setenv("PAD_SEND_CHECK_AFTER", after)
    m = Quick()
    m.flip = name
    before = dict(m.fs)
    with pytest.raises(R.SendError, match="arrive"):
        R.send(make_plan(STOCK_GAMES, _big_build(), BUILD_RANGES), m)
    left = {p: e for p, e in m.fs.items() if before.get(p) != e and e[0] == "file"}
    assert not any(p.endswith(R.TMP_TAG) for p in m.fs)
    assert "/games/kingkong/video.mp4" not in left and "/games/pad/mode.so" not in m.fs


def test_a_full_send_puts_files_in_place_before_the_links_to_them():
    m = Full(root=SSH_ROOT)
    games = _big_build()
    R.sync(FakeTarget(games, SSH_ROOT), m)
    assert m.view(R.GAMES) == as_machine(games)
    assert any(w == "lane" for w, _p, _o in m.asked)
    names = [e[1] for e in m.events if e[0] in ("mv", "ln")]
    assert names.index("/games/pad/mode.so") < names.index("/games/game")


@pytest.mark.parametrize("name", ["video.mp4", "mode.so"])
def test_a_full_send_with_a_wrong_file_ends_with_the_game_stopped(name):
    m = Full(root=SSH_ROOT)
    m.flip = name
    games = _big_build()
    with pytest.raises(R.SendError, match="arrive|check out"):
        R.sync(FakeTarget(games, SSH_ROOT), m)
    # a changed file is written where it is, as before, and the game stays stopped; a new one never gets its name
    assert m._data("/games/pad/mode.so") is None or name != "mode.so"
    assert ("stop",) in m.events and not [e for e in m.events if e[0] in ("boot", "reboot")]
    assert not any(p.endswith(R.TMP_TAG) for p in m.fs)


class JjpChecked(Jjp):
    flip = False

    def pieces_ready(self):
        return True

    def check_lane(self):
        m = self

        class Lane:
            def file_sha1s(self, paths):
                return m.file_sha1s(paths)

            def check_ranges(self, ranges, helper=None):
                return m.check_ranges(ranges)

            def close(self):
                pass
        return Lane()

    def check_ranges(self, ranges, helper=None):
        self.parts = getattr(self, "parts", 0) + len(ranges)
        return {(p, off): (len(self.fs[p]), digests(self.fs[p][off:off + n])()[1]) for off, n, p in ranges}

    def upload(self, path, fileobj, size, mode, uid, gid, callback=None):
        super().upload(path, fileobj, size, mode, uid, gid, callback)
        if self.flip and path.endswith(J.TMP_TAG):
            self.fs[path] = self.fs[path][:-1] + bytes([self.fs[path][-1] ^ 1])
        if getattr(fileobj, "arrived", None) is not None:
            fileobj.arrived(size)


def test_a_jjp_send_reads_its_files_in_parts(tmp_path):
    data = rnd(P * 30, 8)
    m = JjpChecked()
    J.send_build(_build(tmp_path, {PIC: data}), m)
    assert m.fs[PIC] == data and m.parts == 8 and m.restarts == 1


@pytest.mark.parametrize("size", [40, P * 30])
def test_a_jjp_send_with_a_wrong_file_changes_nothing(tmp_path, size):
    m = JjpChecked()
    m.flip = True
    with pytest.raises(J.SendError):
        J.send_build(_build(tmp_path, {PIC: rnd(size, 8)}), m)
    assert m.fs[PIC] == b"stock picture" and m.restarts == 0
    assert not any(p.endswith(J.TMP_TAG) for p in m.fs)


def test_what_the_helper_says_is_read_part_by_part():
    class Stub(R.SshMachine):
        def __init__(self):
            self._pieces, self.background = "/run/pp", False

        def sh(self, script, stdin=b"", timeout=600, check=True):
            self.asked = script, stdin
            return 0, ("= 200 0 /games/a b\n" + "0a" * 20 + "\n" + "0b" * 20 + "\n.\n"
                       "= 200 128 /games/a b\n" + "0c" * 20 + "\n"          # cut off: no answer
                       "! 0 /games/gone\n")
    m = Stub()
    got = m.check_ranges([(0, 128, "/games/a b"), (128, 72, "/games/a b"), (0, 5, "/games/gone")])
    assert got == {("/games/a b", 0): (200, b"\x0a" * 20 + b"\x0b" * 20)}
    assert m.asked == ("/run/pp check %d" % P, b"0\t128\t/games/a b\n128\t72\t/games/a b\n0\t5\t/games/gone\n")


def test_an_upload_over_ssh_says_it_starts_over():
    class F(io.BytesIO):
        said = []

        def arrived(self, upto):
            self.said.append(upto)

    class S:
        def putfo(self, f, path, file_size=0, callback=None, confirm=True):
            f.read()

        def stat(self, path):
            return type("St", (), {"st_size": 3})()
    m = object.__new__(R.SshMachine)
    m.sftp, m._raw_off = S(), True
    m._lanes, m._pieces, m.host = [], None, "127.0.0.1"
    m._put("/x", F(b"abc"), 3)
    assert F.said[0] == 0
