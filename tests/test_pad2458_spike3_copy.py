"""PAD-2458: the Spike 3 multi-boot copier and the record a finished card is checked against, without root.
The whole build, on real encrypted cards, is s3multi_selftest.py's `check_record`."""
import hashlib
import os
import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for _p in ("tools/spike3_emu", "tools/spike2_emu"):
    if str(ROOT / _p) not in sys.path:
        sys.path.insert(0, str(ROOT / _p))

import mks3multi as mk                                                # noqa: E402
import winbytes                                                        # noqa: E402

MB = 1 << 20


@pytest.fixture
def card(tmp_path):
    """A file with data, a blank piece, a gap nobody asks for, and an odd-sized end."""
    rng = random.Random(2458)
    data = rng.randbytes(3 * MB) + bytes(2 * MB) + rng.randbytes(MB) + rng.randbytes(777)
    p = tmp_path / "card.raw"
    p.write_bytes(data)
    pieces = [(0, MB), (MB, 2 * MB), (3 * MB, 2 * MB), (6 * MB, 777)]
    return str(p), data, pieces


def _copy(card, tmp_path, **kw):
    src, _data, pieces = card
    dst = str(tmp_path / "out.raw")
    return dst, mk._copy_image_file(src, dst, pieces, **kw)


def test_copy_writes_the_pieces_and_says_what_it_read(card, tmp_path):
    dst, got = _copy(card, tmp_path, sync=True)
    _src, data, pieces = card
    want = bytearray(data)
    want[5 * MB:6 * MB] = bytes(MB)              # not among the pieces: a hole
    assert Path(dst).read_bytes() == bytes(want)
    assert [(o, n) for o, n, _d in got] == pieces
    assert [d for _o, _n, d in got] == [None if o == 3 * MB else hashlib.sha256(data[o:o + n]).hexdigest()
                                       for o, n in pieces]


def test_short_reads_and_writes_are_carried_on(card, tmp_path, monkeypatch):
    real = mk._at_offsets

    def short(fi, fo=None):
        read, write, threads = real(fi, fo)
        return (lambda off, n: read(off, min(n, 300_001)), lambda off, d: write(off, d[:200_003]), threads)
    monkeypatch.setattr(mk, "_at_offsets", short)
    dst, got = _copy(card, tmp_path)
    _src, data, pieces = card
    out = Path(dst).read_bytes()
    assert all(out[o:o + n] == data[o:o + n] for o, n in pieces)
    assert got[1][2] == hashlib.sha256(data[MB:3 * MB]).hexdigest()


def test_a_card_that_ends_early_is_an_error(card, tmp_path):
    src, data, _pieces = card
    with pytest.raises(EOFError):
        mk._copy_image_file(src, str(tmp_path / "o"), [(len(data) - 10, 20)])


def test_no_room_is_refused_before_anything_is_written(card, tmp_path, monkeypatch):
    monkeypatch.setattr(mk.shutil, "disk_usage", lambda _d: type("U", (), {"free": 10})())
    with pytest.raises(mk.Refused):
        _copy(card, tmp_path)
    assert not (tmp_path / "out.raw").exists()


def test_the_record_holds_until_the_card_changes(card, tmp_path):
    dst, got = _copy(card, tmp_path)
    build = {"build_id": "b1"}
    mk.write_check(dst, "b1", got, {"p1": [(3 * MB + 5, 10)]})
    pieces = mk.good_check(dst, build)
    assert len(pieces) == 4, "a blank piece of the system is on record"
    assert mk.pieces_wrong(dst, pieces) == 0
    st = os.stat(dst)
    for off in (10, 4 * MB):                     # in data, and in the blank piece
        with open(dst, "r+b") as f:
            f.seek(off)
            was = f.read(1)
            f.seek(off)
            f.write(bytes([was[0] ^ 1]))
        assert mk.pieces_wrong(dst, pieces) == 1
        with open(dst, "r+b") as f:
            f.seek(off)
            f.write(was)
    os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert mk.good_check(dst, build)
    assert mk.good_check(dst, {"build_id": "b2"}) is None and mk.good_check(dst, {}) is None
    os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 9))
    assert mk.good_check(dst, build) is None
    mk.write_check(dst, "b1", got, {})
    assert len(mk.good_check(dst, build)) == 3, "blank pieces outside the system are not"
    mk.drop_check(dst)
    assert mk.good_check(dst, build) is None
    mk.drop_check(dst)                           # nothing there: nothing to do


def test_sources_are_staged_only_with_room(monkeypatch):
    c = type("C", (), {"path": "/mnt/c/a.raw", "part_offset": 100, "part_bytes": 1000})()
    here = type("C", (), {"path": "/home/b.raw", "part_offset": 100, "part_bytes": 1000})()
    monkeypatch.setattr(mk, "_key_source", lambda *a: None)
    monkeypatch.setattr(mk, "used_pieces", lambda *a: [(0, 150), (500, 100), (1050, 500), (1600, 10)])
    free = [0]
    monkeypatch.setattr(mk.shutil, "disk_usage", lambda _d: type("U", (), {"free": free[0]})())
    want = {"/mnt/c/a.raw": [(100, 50), (500, 100), (1050, 50)]}
    free[0] = 7000 + (1 << 30) + 200
    assert mk.staging([c, here], None, "/x", 7000) == want
    free[0] -= 1
    assert mk.staging([c, here], None, "/x", 7000) == {}
    assert mk.staging([here], None, "/x", 7000) == {}


def test_a_busy_loop_device_is_asked_for_again(tmp_path, monkeypatch):
    image = tmp_path / "card.raw"
    image.write_bytes(b"x")
    monkeypatch.setattr(mk.time, "sleep", lambda _s: None)
    monkeypatch.setattr(mk, "_loop_node", lambda: None)
    busy = "losetup -f failed: losetup: card.raw: failed to set up loop device: No such file or directory"
    says = [busy, busy, None]
    asked = []

    def run(cmd):
        asked.append(cmd)
        if says and says.pop(0):
            raise mk.Refused(busy)
        return "/dev/loop9"
    monkeypatch.setattr(mk, "_run", run)
    assert mk._free_loop(["-r", str(image)], str(image)) == "/dev/loop9" and len(asked) == 3
    says[:] = [busy] * 3
    with pytest.raises(mk.Refused):              # the image itself is gone: said at once
        mk._free_loop([], str(tmp_path / "gone.raw"))
    assert len(asked) == 4
    says[:] = [busy] * 3
    with pytest.raises(mk.Refused):
        mk._free_loop([], str(image), wait=-1)


def test_a_discarded_card_takes_its_records_along(tmp_path):
    from pinball_decryptor.core import build_record
    from pinball_decryptor.plugins.stern import engine
    assert build_record.CHECK_RECORD_SUFFIX == mk.CHECK_SUFFIX
    card = tmp_path / "card.raw"
    for end in ("", build_record.BUILD_MANIFEST_SUFFIX, mk.CHECK_SUFFIX):
        Path(str(card) + end).write_text("{}")
    engine._discard_output(str(card))
    assert list(tmp_path.iterdir()) == []


def test_a_stopped_copy_ends_and_leaves_nothing(card, tmp_path):
    src, _data, pieces = card
    out = str(tmp_path / "out.raw")
    with pytest.raises(mk.Refused, match="does not read back"):
        with mk.copied_out(src, out, pieces):
            raise mk.Refused("does not read back")
    assert not os.path.exists(out) and os.path.exists(src)
    with mk.copied_out(src, out, pieces) as job:
        pass
    assert len(job.result()) == len(pieces) and os.path.exists(out)
    stop = mk.threading.Event()
    stop.set()
    with pytest.raises(mk.Stopped):
        mk._copy_image_file(src, out, pieces, None, False, stop)


def test_the_next_cards_are_fetched_ahead(card, tmp_path, monkeypatch):
    src, data, pieces = card
    free = [10 ** 12]
    monkeypatch.setattr(mk.shutil, "disk_usage", lambda _d: type("U", (), {"free": free[0]})())
    monkeypatch.setattr(mk, "release_leftovers", lambda *a, **k: None)
    c = type("C", (), {"path": src})()
    here = type("C", (), {"path": str(tmp_path / "linux.raw")})()
    part = str(tmp_path / "m.raw.part")
    Path(part + ".src7").write_bytes(b"left by a killed run")
    left = lambda: sorted(p.name for p in tmp_path.glob("*.src*"))                      # noqa: E731
    with mk.Fetch([(1, c), (2, here), (3, c), (4, c)], {src: pieces}, part, 1000) as f:
        assert f.path(1, c) == part + ".src1" and list(f.jobs) == [1, 3], "the next one is on its way"
        got = Path(part + ".src1").read_bytes()
        assert all(got[o:o + n] == data[o:o + n] for o, n in pieces)
        f.drop(1)
        assert f.path(2, here) == here.path, "a card on this side is read where it is"
        free[0] = mk._bytes_of(pieces) + 999
        assert f.path(3, c) == part + ".src3" and 4 not in f.jobs, "no room for a second copy"
        f.drop(3)
        free[0] = 10
        assert f.path(4, c) == src, "no room at all: the card itself is read"
    assert left() == []
    free[0] = 10 ** 12
    with pytest.raises(KeyboardInterrupt):
        with mk.Fetch([(1, c)], {src: pieces}, part, 0):
            raise KeyboardInterrupt
    assert left() == []


# --------------------------------------------------------------- a card on a Windows drive (winbytes.py)
@pytest.fixture
def by_windows(monkeypatch):
    """Every file is served by programs of this Python, as Windows' own serves one under /mnt/c."""
    opened = []

    def open_file(path, write=False):
        opened.append(winbytes.WinFile(sys.executable, winbytes.__file__, path, write, helpers=2))
        return opened[-1]
    monkeypatch.setattr(winbytes, "open_file", open_file)
    return opened


def test_windows_reads_writes_and_hashes_the_pieces(tmp_path):
    p = tmp_path / "a card é.raw"
    data = random.Random(1).randbytes(3 * MB + 5)
    p.write_bytes(data)
    with winbytes.WinFile(sys.executable, winbytes.__file__, str(p), write=True, helpers=2) as w:
        assert bytes(w.read(MB, 2 * MB)) == data[MB:3 * MB]
        assert len(w.read(3 * MB, 100)) == 5, "what there is, at the end of the file"
        assert w.sha256(7, MB) == hashlib.sha256(data[7:7 + MB]).hexdigest()
        assert w.sha256(3 * MB, 100) is None, "a card that ends early is not as it was written"
        assert w.write(MB, b"new") == 3
        w.sync()
    assert p.read_bytes() == data[:MB] + b"new" + data[MB + 3:]
    assert all(h.proc.returncode == 0 for h in w.all)
    with pytest.raises(OSError):
        winbytes.WinFile(sys.executable, winbytes.__file__, str(tmp_path / "none"))


def test_a_card_copied_and_checked_by_windows(card, tmp_path, by_windows):
    dst, got = _copy(card, tmp_path, sync=True)
    _src, data, pieces = card
    out = Path(dst).read_bytes()
    assert len(by_windows) == 2 and all(out[o:o + n] == data[o:o + n] for o, n in pieces)
    want = [(o, n, d or hashlib.sha256(bytes(n)).hexdigest()) for o, n, d in got]
    assert mk.pieces_wrong(dst, want) == 0
    with open(dst, "r+b") as f:
        f.seek(MB + 12345)
        f.write(bytes([data[MB + 12345] ^ 1]))
    assert mk.pieces_wrong(dst, want) == 1, "one bit"
    os.truncate(dst, 6 * MB + 10)
    assert mk.pieces_wrong(dst, want) == 2, "and a card cut short"


def test_the_share_takes_over_when_windows_goes(card, tmp_path, by_windows, monkeypatch):
    serving = winbytes.open_file

    def dying(path, write=False):
        w = serving(path, write)
        for h in w.all:
            h.proc.kill()
            h.proc.wait()
        return w
    monkeypatch.setattr(winbytes, "open_file", dying)
    dst, got = _copy(card, tmp_path, sync=True)
    _src, data, pieces = card
    out = Path(dst).read_bytes()
    assert all(out[o:o + n] == data[o:o + n] for o, n in pieces)
    assert mk.pieces_wrong(dst, [(o, n, d) for o, n, d in got if d]) == 0


def test_which_windows_python(monkeypatch, tmp_path):
    assert winbytes.windows_path("/home/x/card.raw") is None or sys.platform == "win32"
    if sys.platform != "win32":
        assert winbytes.windows_path("/mnt/c/a b/card.raw") == "C:\\a b\\card.raw"
        assert winbytes.windows_path("/mnt/wsl/cards/card.raw") is None
    monkeypatch.setenv(winbytes.ENV, "off")
    assert winbytes.pythons() == []
    monkeypatch.delenv(winbytes.ENV)
    app = tmp_path / "app"
    own = app / "python" / "python.exe"
    store = tmp_path / "WindowsApps" / "python.exe"
    for p in (own, store):
        p.parent.mkdir(parents=True)
        p.write_bytes(b"")
    monkeypatch.setattr(winbytes, "__file__", str(app / "tools" / "spike3_emu" / "winbytes.py"))
    monkeypatch.setattr(winbytes.shutil, "which", lambda _n: str(store))
    got = winbytes.pythons()
    assert got[0] == str(own), "PAD's own first"
    assert str(store) not in got, "the Store's stand-in never"


def test_a_program_that_is_no_helper_is_passed_over(monkeypatch, tmp_path):
    p = tmp_path / "x"
    p.write_bytes(b"abc")
    monkeypatch.setattr(winbytes, "windows_path", lambda q: q)
    quits = tmp_path / "quits.py"
    quits.write_text("raise SystemExit(3)\n")
    monkeypatch.setattr(winbytes, "pythons", lambda: [str(tmp_path / "gone.exe"), sys.executable])
    with winbytes.open_file(str(p)) as w:
        assert bytes(w.read(0, 3)) == b"abc"
    with pytest.raises(winbytes.Gone):
        winbytes.WinFile(sys.executable, str(quits), str(p))
    assert winbytes.open_file(str(tmp_path / "none")) is None
