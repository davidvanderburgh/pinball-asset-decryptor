"""PAD-2327: a fresh Spike 2 build that no longer waits on one file at a time.

The card copy goes around Windows' file cache, new files go onto the card the
same way, the partition grows beside the edits, and the system partition's disk
tools work on a local copy.  Every one of these must leave the bytes the old
way left, and fall back to the old way where it can't work."""

import hashlib
import importlib.util
import os
import random
import sys
import threading
import time
from pathlib import Path

import pytest

from pinball_decryptor.core import ext4_grow, side_by_side, sparse_card, ssh_card, video, wifi_card
from pinball_decryptor.plugins.stern import engine, sidx
from pinball_decryptor.plugins.stern.spike2 import soundbank

BLOCK = sparse_card.BLOCK
windows = pytest.mark.skipif(sys.platform != "win32", reason="uncached Windows I/O")


def _bytes(n, seed=1):
    return random.Random(seed).randbytes(n)


@pytest.fixture
def small(monkeypatch):
    """The direct ways taken for files a test can afford."""
    monkeypatch.delenv("PAD_COPY_DIRECT", raising=False)
    monkeypatch.setattr(sparse_card, "DIRECT_MIN", 1)
    monkeypatch.setattr(sparse_card, "DIRECT_CHUNK", 4 * BLOCK)


@pytest.fixture
def card(tmp_path):
    """A sparse "card": data, a hole, data with a zero block in it, a tail that ends off any boundary."""
    path = tmp_path / "card.raw"
    parts = [(0, _bytes(5 * BLOCK + 77)), (40 * BLOCK, _bytes(BLOCK, 2) + bytes(BLOCK) + _bytes(9 * BLOCK, 3)),
             (70 * BLOCK, _bytes(1234, 4))]
    with open(path, "wb") as f:
        sparse_card._set_sparse(f)
        for off, data in parts:
            f.seek(off)
            f.write(data)
    return path


# -- the card copy ------------------------------------------------------------
def _spy(monkeypatch, name):
    real, calls = getattr(sparse_card, name), []

    def call(*a, **k):
        calls.append(a)
        return real(*a, **k)
    monkeypatch.setattr(sparse_card, name, call)
    return calls


@windows
def test_the_direct_copy_is_the_same_card_with_its_holes(small, card, tmp_path, monkeypatch):
    calls, dst, seen = _spy(monkeypatch, "_direct_copy"), tmp_path / "out.raw", []
    sparse_card.sparse_copy(str(card), str(dst), progress=lambda d, t: seen.append((d, t)))
    assert calls and dst.read_bytes() == card.read_bytes()
    assert sparse_card.on_disk_size(str(dst)) <= sparse_card.on_disk_size(str(card))
    assert seen[-1] == (card.stat().st_size,) * 2
    assert [d for d, _t in seen] == sorted(d for d, _t in seen)


@windows
def test_the_off_switch_and_a_drive_that_wont_copy_the_ordinary_way(small, card, tmp_path, monkeypatch):
    calls = _spy(monkeypatch, "_direct_copy")
    monkeypatch.setenv("PAD_COPY_DIRECT", "0")
    sparse_card.sparse_copy(str(card), str(tmp_path / "a.raw"))
    assert not calls
    monkeypatch.delenv("PAD_COPY_DIRECT")

    def no(*_a):
        raise sparse_card._NoDirect("error 87")
    monkeypatch.setattr(sparse_card._DirectFile, "write", no)
    sparse_card.sparse_copy(str(card), str(tmp_path / "b.raw"))
    assert calls
    for name in ("a.raw", "b.raw"):
        assert (tmp_path / name).read_bytes() == card.read_bytes()


@windows
def test_a_full_disk_is_an_error_and_not_a_fallback(small, card, tmp_path, monkeypatch):
    def full(*_a):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(sparse_card._DirectFile, "write", full)
    with pytest.raises(OSError, match="No space"):
        sparse_card.sparse_copy(str(card), str(tmp_path / "out.raw"))


@windows
def test_a_cancel_stops_the_direct_copy_and_its_threads(small, card, tmp_path):
    class Stop(Exception):
        pass

    def cancel():
        raise Stop()
    with pytest.raises(Stop):
        sparse_card.sparse_copy(str(card), str(tmp_path / "out.raw"), cancel=cancel)
    assert not [t for t in threading.enumerate() if t.name == "card-copy"]
    os.remove(card)                                         # nothing holds it open


def test_two_writers_never_share_a_block():
    pieces = sparse_card._direct_pieces([(10, 100), (BLOCK - 5, 20), (9 * BLOCK, 300 * BLOCK)], 200 * BLOCK)
    at = 0
    for off, n in pieces:
        assert off >= at and off % BLOCK == 0 and 0 < n <= sparse_card.DIRECT_CHUNK
        at = off + n
    assert at == 200 * BLOCK


# -- new files put on the card -------------------------------------------------
@windows
def test_direct_put_writes_each_place_and_zeros_past_a_files_end(small, tmp_path):
    src, dst = tmp_path / "clip", tmp_path / "card"
    data, was = _bytes(3 * 4096 + 100), _bytes(200 * 4096, 9)
    src.write_bytes(data)
    dst.write_bytes(was)
    assert sparse_card.direct_put(str(dst), [(str(src), 0, 8 * 4096, 2 * 4096),
                                             (str(src), 2 * 4096, 100 * 4096, 2 * 4096)])
    want = bytearray(was)
    want[8 * 4096:10 * 4096] = data[:2 * 4096]
    want[100 * 4096:102 * 4096] = data[2 * 4096:] + bytes(4096 - 100)
    assert dst.read_bytes() == bytes(want)


def test_direct_put_says_no_and_touches_nothing(tmp_path, monkeypatch):
    src, dst = tmp_path / "clip", tmp_path / "card"
    src.write_bytes(_bytes(8192))
    dst.write_bytes(bytes(16384))
    assert not sparse_card.direct_put(str(dst), [(str(src), 0, 0, 8192)])           # too little to gain
    monkeypatch.setattr(sparse_card, "DIRECT_MIN", 1)
    assert not sparse_card.direct_put(str(dst), [(str(src), 0, 1024, 4096)])        # not on a page
    monkeypatch.setenv("PAD_COPY_DIRECT", "0")
    assert not sparse_card.direct_put(str(dst), [(str(src), 0, 0, 8192)])
    assert dst.read_bytes() == bytes(16384)


@pytest.mark.parametrize("direct", [True, False])
def test_the_grown_files_are_the_same_either_way(tmp_path, monkeypatch, direct):
    if direct and sys.platform != "win32":
        pytest.skip("uncached Windows I/O")
    monkeypatch.setattr(sparse_card, "DIRECT_MIN", 1 if direct else 1 << 60)
    img, a, b = tmp_path / "img", tmp_path / "a", tmp_path / "b"
    img.write_bytes(b"\xee" * (64 * 4096))
    a.write_bytes(_bytes(5 * 4096 - 9))
    b.write_bytes(_bytes(4096, 5))
    took, real = [], sparse_card.direct_put
    monkeypatch.setattr(sparse_card, "direct_put", lambda *x: took.append(real(*x)) or took[-1])
    out = "PAD_GROW_BS 4096\nPAD_GROW_EXT 0 3 2 30\nPAD_GROW_EXT 0 0 3 10\nPAD_GROW_EXT 1 0 1 20\n"
    ext4_grow._write_native(str(img), 8 * 4096, [("a", str(a)), ("b", str(b))], [0, 1], out)
    assert took == [direct]
    want = bytearray(b"\xee" * (64 * 4096))
    body = a.read_bytes() + bytes(9)
    want[18 * 4096:21 * 4096], want[38 * 4096:40 * 4096] = body[:3 * 4096], body[3 * 4096:]
    want[28 * 4096:29 * 4096] = b.read_bytes()
    assert img.read_bytes() == bytes(want)


def test_blocks_that_dont_cover_the_file_are_refused(tmp_path):
    a = tmp_path / "a"
    a.write_bytes(bytes(3 * 4096))
    for exts in ([(0, 2, 5)], [(0, 1, 5), (2, 2, 9)], [(0, 4, 5)]):
        with pytest.raises(ext4_grow.Ext4GrowError, match="cover"):
            ext4_grow._covered([("a", str(a))], 0, 4096, {0: exts})


# -- side by side ---------------------------------------------------------------
def test_each_keeps_the_order_and_raises():
    assert side_by_side.each(lambda n: (time.sleep(0.01 * (5 - n)), n)[1], range(5)) == list(range(5))
    with pytest.raises(ZeroDivisionError):
        side_by_side.each(lambda n: 1 // n, [1, 0, 2])


def test_ahead_takes_each_path_once_biggest_first_and_swallows_errors(tmp_path):
    for name, n in (("s", 1), ("b", 9), ("m", 5)):
        (tmp_path / name).write_bytes(bytes(n))
    seen = []

    def fn(p):
        seen.append(os.path.basename(p))
        raise OSError("no")
    paths = [str(tmp_path / n) for n in ("s", "b", "m", "s", "gone")] + [None]
    side_by_side.ahead(fn, paths, workers=1)
    assert seen == ["b", "m", "s"]


def test_behind_finishes_holds_few_and_raises():
    live, most, done, lock = [0], [0], [], threading.Lock()

    def job(n):
        with lock:
            live[0] += 1
        time.sleep(0.01)
        with lock:
            most[0] = max(most[0], live[0])
            live[0] -= 1
            done.append(n)
    with side_by_side.Behind(workers=2) as behind:
        for n in range(12):
            behind.run(job, n)
    assert sorted(done) == list(range(12)) and most[0] <= 2
    with pytest.raises(ZeroDivisionError):
        with side_by_side.Behind() as behind:
            behind.run(lambda: 1 // 0)
    with pytest.raises(KeyError):                           # the block's own error is the one heard
        with side_by_side.Behind() as behind:
            behind.run(lambda: 1 // 0)
            raise KeyError("x")


def test_the_clips_are_probed_ahead(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(video, "detect_video_info", seen.append)
    paths = []
    for n in range(3):
        paths.append(str(tmp_path / ("%d.mp4" % n)))
        Path(paths[-1]).write_bytes(bytes(n + 1))
    video.probe_ahead(paths + paths)
    assert sorted(seen) == paths


def test_digests_ahead_fills_the_builds_memo_only(tmp_path, monkeypatch):
    paths = []
    for n in range(3):
        paths.append(str(tmp_path / str(n)))
        Path(paths[-1]).write_bytes(_bytes(1000, n))
    calls, real = [], sidx.digests_file
    monkeypatch.setattr(sidx, "digests_file", lambda p, *a: calls.append(p) or real(p, *a))
    sidx.digests_ahead(paths)
    assert not calls
    with sidx.one_build():
        sidx.digests_ahead(paths)
        assert sorted(calls) == paths
        assert [real(p) for p in paths] == [real(p) for p in paths]


def test_a_build_still_opens_its_memos():
    """A class put between the decorator and write_image once took the decorator."""
    assert hasattr(engine.write_image, "__wrapped__")
    assert isinstance(engine._CopyStopped, type) and not hasattr(engine._CopyStopped, "__wrapped__")


# -- the sound banks --------------------------------------------------------------
def test_a_bank_written_behind_is_the_same_file(tmp_path, monkeypatch):
    class Dir:
        md_off, count = 9000, 2

    class Place:
        def __init__(self, new_idx, body_off, body_bytes):
            self.new_idx, self.body_off, self.body_bytes = new_idx, body_off, body_bytes
    places = [Place(0, 1000, 3000), Place(1, 5000, 2500)]
    monkeypatch.setattr(soundbank.MD, "write_directory", lambda d, _emu: {d.md_off: b"tail" * 9})
    monkeypatch.setattr(soundbank, "records", lambda p: p)
    scaffold = {0: _bytes(700), 1: _bytes(4000, 2)}
    a, b = tmp_path / "a", tmp_path / "b"
    size = soundbank.write_bank(str(a), Dir, places, scaffold, None)
    with side_by_side.Behind() as behind:
        assert soundbank.write_bank(str(b), Dir, places, scaffold, None, behind=behind) == size
    assert a.read_bytes() == b.read_bytes() and a.stat().st_size == size


# -- the system partition -----------------------------------------------------------
@pytest.fixture
def mkmulticard():
    path = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "mkmulticard.py"
    spec = importlib.util.spec_from_file_location("mkmulticard_pad2327", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_read_range_is_in_order_and_stops_at_the_files_end(mkmulticard, tmp_path, monkeypatch):
    monkeypatch.setattr(mkmulticard, "RANGE_READ", 1000)
    path, data = tmp_path / "f", _bytes(25_500)
    path.write_bytes(data)
    for off, n in ((0, 25_500), (123, 9_999), (0, 0), (20_000, 50_000), (30_000, 10)):
        assert b"".join(mkmulticard.read_range(str(path), off, n)) == data[off:off + n]
        assert mkmulticard.md5_range(str(path), off, n) == hashlib.md5(data[off:off + n]).hexdigest()


class _Linux(ssh_card.WslExecutor):
    """The Linux side as the local copy sees it: a second copy of the file, scripts told apart by their first word."""

    def __init__(self, root, copies=True):
        self.root, self.copies, self.made, self.spoil, self.ran = root, copies, 0, False, []

    def to_exec_path(self, p):
        return "/mnt/" + os.path.basename(str(p))

    def _host(self, p):
        return self.root / os.path.basename(p) if p.startswith("/mnt/") else self.root / ("wsl" + p.replace("/", "_"))

    def run(self, cmd, timeout=None):
        import base64
        if cmd.startswith("echo "):
            cmd = base64.b64decode(cmd.split()[1]).decode()
        if cmd.startswith("d=$(mktemp"):
            if not self.copies:
                raise RuntimeError("no room")
            self.made += 1
            d = "/tmp/pad-part.%06d" % self.made
            self._host(d + "/part").write_bytes((self.root / "part.ext4").read_bytes())
            return d + "\n"
        if cmd.startswith("cd "):
            data = self._host(cmd.split()[1] + "/part").read_bytes()
            if not self.spoil:
                (self.root / "part.ext4").write_bytes(data)
            return hashlib.sha256(data).hexdigest() + "  part\n"
        if cmd.startswith("rm -rf"):
            self._host(cmd.split()[2] + "/part").unlink()
            return ""
        self.ran.append(cmd)
        path = self._host(cmd.split()[-1])
        if " -w " in cmd:
            path.write_bytes(path.read_bytes()[:-1] + b"W")
        return "ok"


@pytest.fixture
def linux(tmp_path, monkeypatch):
    part = tmp_path / "part.ext4"
    part.write_bytes(_bytes(5000))

    def make(**k):
        ex = _Linux(tmp_path, **k)
        monkeypatch.setattr(ssh_card, "create_executor", lambda *a, **kw: ex)
        return part, ex
    return make


def test_the_disk_tools_run_on_a_local_copy_that_goes_back(linux, tmp_path):
    part, ex = linux()
    with ssh_card._tools_on_a_local_copy(part):
        ssh_card._command(ex, "e2fsck", "-fn", "/mnt/part.ext4")
        ssh_card._command(ex, "debugfs", "-w", "-R", "x", "/mnt/part.ext4")
        assert part.read_bytes().endswith(b"W")
        ssh_card._command(ex, "e2fsck", "-fn", "/mnt/part.ext4")
        assert ex.made == 1 and all("/tmp/pad-part." in c for c in ex.ran)
        part.write_bytes(_bytes(6000, 3))                       # a step wrote it from this side
        ssh_card._command(ex, "e2fsck", "-fn", "/mnt/part.ext4")
        assert ex.made == 2
    assert not ssh_card._LOCAL_PARTS and not list(tmp_path.glob("wsl*"))


def test_a_copy_that_does_not_come_back_whole_is_refused(linux, tmp_path):
    part, ex = linux()
    ex.spoil = True
    with pytest.raises(ssh_card.ExtrasError, match="read back"):
        with ssh_card._tools_on_a_local_copy(part):
            ssh_card._command(ex, "debugfs", "-w", "-R", "x", "/mnt/part.ext4")
    assert not list(tmp_path.glob("wsl*"))


def test_without_room_for_a_copy_the_tools_run_on_the_file_itself(linux):
    part, ex = linux(copies=False)
    with ssh_card._tools_on_a_local_copy(part):
        ssh_card._command(ex, "debugfs", "-w", "-R", "x", "/mnt/part.ext4")
    assert part.read_bytes().endswith(b"W") and ex.ran[0].endswith(" /mnt/part.ext4")


# -- Wi-Fi --------------------------------------------------------------------------
@pytest.mark.parametrize("band5,module,wanted5,refused", [
    (True, False, False, True), (True, True, False, False), (False, False, False, False), (True, False, True, False)])
def test_a_missing_stern_driver_is_found_before_the_build(monkeypatch, band5, module, wanted5, refused):
    monkeypatch.setattr(wifi_card, "_request", lambda *_a: {"any": 1})
    monkeypatch.setattr(wifi_card, "_wanted", lambda _c: (None, wanted5))
    monkeypatch.setattr(wifi_card, "inspect_image", lambda _o: {"band5": band5, "stern_module": module})

    def gone(_o):
        raise ssh_card.ExtrasError("no driver")
    monkeypatch.setattr(wifi_card, "_stern_module", gone)
    if refused:
        with pytest.raises(ssh_card.ExtrasError, match="no driver"):
            wifi_card.validate_request("card", "project")
    else:
        assert wifi_card.validate_request("card", "project") == {"any": 1}
