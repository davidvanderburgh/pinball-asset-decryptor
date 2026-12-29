"""PAD-2663 - a Spike 3 card's first copy into the emulator's store, on several cores (tools/spike3_emu/s3read.py).

A real ext4 (mke2fs), encrypted as a card's is, goes through the whole `s3store.py build`. The store must hold what
the one-file-at-a-time copy put there, and a build that is cut short must leave nothing half done.
"""
import base64
import hashlib
import json
import os
import shutil
import signal
import stat
import struct
import subprocess
import sys
import threading
import time
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG3 = os.path.join(ROOT, "tools", "spike3_emu")
if RIG3 not in sys.path:
    sys.path.insert(0, RIG3)

import s3read                                                      # noqa: E402
import s3store                                                     # noqa: E402
import winbytes                                                    # noqa: E402

real = pytest.mark.skipif(sys.platform != "linux" or not shutil.which("mke2fs"),
                          reason="mke2fs, fork and hard links: runs under WSL")
MB = 1 << 20
SEG, FS = MB, 48 * MB                       # the encrypted data starts 1 MB into its partition
P2 = 2048                                   # the encrypted partition's first sector
P3 = P2 + (SEG + FS) // 512                 # a plain one after it
KEY = bytes(range(64))


# ------------------------------------------------------------------------------------------- no card needed
def _file(ident, *pieces):
    return s3read.File(ident, sum(p[1] for p in pieces), 0o100644, 0, 0, 0, 0, list(pieces))


def test_files_are_taken_in_the_order_they_lie_on_the_card_neighbours_together():
    far = 100 * MB
    files = [_file("last", (far, 10, 0)), _file("b", (5000, 1000, 0)), _file("a", (0, 4096, 0)), _file("empty"),
             _file("big", (8 * MB, 50 * MB, 0)), _file("after big", (58 * MB, 10, 0)),
             _file("two places", (6000, 100, 0), (far - MB, 100, 100))]
    got = [[f.ident for f in b] for b in s3read.batches(files)]
    assert got == [["empty"], ["a", "b"], ["two places"], ["big"], ["after big"], ["last"]]


def test_blocks_never_written_and_holes_are_in_no_piece():
    fs = types.SimpleNamespace(block_size=1000, _runs_flagged=lambda _i: [
        (0, 7, 2, False), (2, 9, 1, False), (3, 50, 2, True), (8, 60, 4, False), (12, 90, 9, False)])
    # the first two runs touch: one read; blocks 3-4 were never written, 5-7 are a hole, the last run is past the end
    assert s3read.pieces(fs, {"size": 9500}) == [(7000, 3000, 0), (60000, 1500, 8000)]


def test_the_reader_over_the_card_reads_across_its_blocks(tmp_path):
    p = tmp_path / "card"
    data = os.urandom(3 * MB + 77)
    p.write_bytes(data)
    f = s3read.Blocks(types.SimpleNamespace(path=str(p), read=lambda o, n: data[o:o + n]))
    f.KEEP = 2
    for off, n in ((0, 10), (MB - 3, 6), (5, 3 * MB), (3 * MB, 500), (4 * MB, 9)):
        f.seek(off)
        assert f.read(n) == data[off:off + n] and f.tell() == min(off + n, max(off, len(data)))
        assert len(f.kept) <= 2
    assert f.seek(-7, 2) == len(data) - 7 and f.read(99) == data[-7:]


# ------------------------------------------------------------------------------------------- a small card
def _luks_header():
    salt = b"s" * 32
    digest = hashlib.pbkdf2_hmac("sha256", KEY, salt, 1000, 32)
    js = {"keyslots": {}, "segments": {"0": {"type": "crypt", "offset": str(SEG), "size": "dynamic", "iv_tweak": "0",
                                             "encryption": "aes-xts-plain64", "sector_size": 512}},
          "digests": {"0": {"type": "pbkdf2", "hash": "sha256", "iterations": 1000,
                            "salt": base64.b64encode(salt).decode(), "digest": base64.b64encode(digest).decode()}}}
    raw = bytearray(16384)
    raw[:6] = b"LUKS\xba\xbe"
    struct.pack_into(">HQ", raw, 6, 2, 16384)
    body = json.dumps(js).encode()
    raw[4096:4096 + len(body)] = body
    return bytes(raw)


def _tree(d):
    """The files of the encrypted partition: what a card has, small."""
    (d / "game" / "sub").mkdir(parents=True)
    for i in range(300):
        (d / "game" / "sub" / ("s%03d" % i)).write_bytes(b"%d " % i * (i * 7 + 1))
    (d / "game" / "movie").write_bytes(os.urandom(9 * MB + 123))
    (d / "game" / "run").write_bytes(b"\x7fELF" + b"x" * 70000)
    os.chmod(d / "game" / "run", 0o4755)
    (d / "game" / "none").write_bytes(b"")
    (d / "game" / "zeros").write_bytes(bytes(3 * MB))
    with open(d / "game" / "holes", "wb") as f:
        f.seek(2 * MB + 5000)
        f.write(b"in the middle")
        f.truncate(5 * MB + 1)
    os.link(d / "game" / "run", d / "game" / "run2")
    for n, t in (("same1", 1000), ("same2", 2000), ("same3", 3000)):
        (d / n).write_bytes(b"three names, three dates" * 99)
        os.utime(d / n, (t, t))
    os.symlink("game/run", d / "start")
    os.symlink("x" * 200, d / "long")
    os.utime(d / "game" / "sub", (5000, 6000))


@pytest.fixture(scope="module")
def card(tmp_path_factory):
    """``(image, the folder its encrypted partition was made of)``."""
    if sys.platform != "linux" or not shutil.which("mke2fs"):
        pytest.skip("runs under WSL")
    top = tmp_path_factory.mktemp("s3card")
    one, two = top / "one", top / "two"
    _tree(one)
    two.mkdir()
    (two / "plain").write_bytes(b"not encrypted")
    parts = []
    for src, size in ((one, FS), (two, 4 * MB)):
        fs = top / (src.name + ".img")
        fs.write_bytes(b"")
        os.truncate(fs, size)
        subprocess.run(["mke2fs", "-q", "-t", "ext4", "-b", "1024", "-O", "^has_journal",
                        "-E", "root_owner=%d:%d" % (os.getuid(), os.getgid()), "-d", str(src), str(fs)],
                       check=True)
        parts.append(fs.read_bytes())
    img = bytearray(P3 * 512) + parts[1]
    for i, (typ, lba, n) in enumerate(((0x0C, 1, 100), (0x83, P2, (SEG + FS) // 512), (0x83, P3, 4 * MB // 512))):
        img[446 + i * 16 + 4] = typ
        struct.pack_into("<II", img, 446 + i * 16 + 8, lba, n)
    img[510:512] = b"\x55\xaa"
    img[P2 * 512:P2 * 512 + 16384] = _luks_header()
    otp = s3store._app_stern()._luks_otp()
    img[P2 * 512 + SEG:P3 * 512] = otp.aes_xts_encrypt(KEY, parts[0], 0, 512)
    path = top / "small_le-1_00_0.raw"
    path.write_bytes(img)
    return str(path), str(one)


@pytest.fixture
def build(card, tmp_path, monkeypatch):
    """``build(**arguments)`` runs `s3store.py build` on the card; ``build.store`` is where to."""
    monkeypatch.setattr(os, "geteuid", lambda: 0)               # the test's files are its own, so no root needed
    monkeypatch.setattr(s3store, "resolve_key", lambda *_a: (b"k" * 32, "the test"))
    monkeypatch.setattr(s3store, "sp_keys_source",
                        lambda _k: types.SimpleNamespace(master_key=lambda _h, **_kw: KEY))
    monkeypatch.delenv("PAD_S3_STORE_MODE", raising=False)
    monkeypatch.delenv("PAD_TICKET", raising=False)
    store = str(tmp_path / "store")

    def run(**kw):
        a = dict(card=card[0], key=None, force=False, roles=None, tag=None, store=store)
        return s3store.cmd_build(types.SimpleNamespace(**dict(a, **kw)))
    run.store = store
    return run


def _manifest(store):
    trees = os.listdir(os.path.join(store, "cards"))
    assert len(trees) == 1 and not trees[0].endswith(".partial")
    t = os.path.join(store, "cards", trees[0])
    with open(os.path.join(t, "manifest.json")) as f:
        return t, json.load(f)["roles"]


def _nothing_left(store):
    assert os.listdir(os.path.join(store, "objects", "tmp")) == []
    kids = subprocess.run(["ps", "--no-headers", "-o", "stat,args", "--ppid", str(os.getpid())],
                          stdout=subprocess.PIPE, text=True).stdout.splitlines()
    assert not [k for k in kids if "ps --no-headers" not in k and not k.startswith("Z")
                and "resource_tracker" not in k]


def _check(card, store):
    """The store's tree of the encrypted partition is the folder it was made of; every file is its object."""
    tree, roles = _manifest(store)
    top, src = os.path.join(tree, "rootfs"), card[1]
    names = {}
    for r, dirs, files in os.walk(os.path.join(store, "objects")):
        names.update((os.lstat(os.path.join(r, f)).st_ino, f) for f in files)
    want = [os.path.relpath(os.path.join(r, n), src) for r, ds, fs in os.walk(src) for n in ds + fs]
    have = [os.path.relpath(os.path.join(r, n), top) for r, ds, fs in os.walk(top) for n in ds + fs]
    assert sorted(want) == sorted(have)
    dates = {}
    for rel in want:
        a, b = os.lstat(os.path.join(src, rel)), os.lstat(os.path.join(top, rel))
        assert (a.st_mode, a.st_uid, a.st_gid) == (b.st_mode, b.st_uid, b.st_gid), rel
        if stat.S_ISLNK(a.st_mode):
            assert os.readlink(os.path.join(src, rel)) == os.readlink(os.path.join(top, rel))
            continue
        if stat.S_ISDIR(a.st_mode):
            assert int(a.st_mtime) == int(b.st_mtime), rel
            continue
        with open(os.path.join(src, rel), "rb") as f:
            data = f.read()
        with open(os.path.join(top, rel), "rb") as f:
            assert f.read() == data, rel
        assert names[b.st_ino] == "%s-%o-%d-%d" % (hashlib.sha256(data).hexdigest(), stat.S_IMODE(a.st_mode),
                                                   a.st_uid, a.st_gid)
        dates.setdefault(b.st_ino, (int(b.st_mtime), {}))[1][rel] = int(a.st_mtime)
    return tree, roles, dates


# ------------------------------------------------------------------------------------------- the build
@real
def test_the_store_holds_the_cards_files_each_once(card, build, capsys):
    assert build() == 0
    out = capsys.readouterr().out
    tree, roles, dates = _check(card, build.store)
    with open(os.path.join(tree, "data", "plain"), "rb") as f:          # the partition that is not encrypted
        assert f.read() == b"not encrypted"
    # one object for bytes with three dates: it has the date of the name the card lists first, as before
    with open(card[0], "rb") as f:
        fs = s3store.open_partition(f, P2, (SEG + FS) // 512, None)
        order = [rel for rel, kind, _i, _n in fs.iter_tree() if kind == "file"]
    shared = [d for d in dates.values() if "same1" in d[1]]
    assert len(shared) == 1 and set(shared[0][1]) == {"same1", "same2", "same3"}
    assert shared[0][0] == shared[0][1][min(shared[0][1], key=order.index)]
    r = roles["rootfs"]
    assert r["files"] == 309 and r["files"] - r["new_files"] == 3       # run2, and two of the three
    assert r["bytes"] > r["new_bytes"] > 17 * MB
    assert roles["data"]["files"] == roles["data"]["new_files"] == 1
    for name in ("zeros", "holes"):                                     # nothing is written for zeros
        assert os.stat(os.path.join(tree, "rootfs", "game", name)).st_blocks * 512 <= MB + 4096
    done, total = [ln.split() for ln in out.splitlines() if "] progress" in ln][-1][3:5]
    assert done == total and "] progress 100 " in out
    _nothing_left(build.store)
    # again: every object is there already
    assert build(force=True) == 0
    _check(card, build.store)
    assert _manifest(build.store)[1]["rootfs"]["new_files"] == 0


def _python_as_windows(monkeypatch):
    """This Python in the part of the Windows one. Returns the files opened."""
    opened = []

    def open_file(path, write=False, helpers=None):
        opened.append(path)
        return winbytes.WinFile(sys.executable, winbytes.__file__, path, write, helpers)
    monkeypatch.setattr(winbytes, "open_file", open_file)
    return opened


@real
def test_windows_reads_a_card_on_its_drive(card, build, monkeypatch, capsys):
    opened = _python_as_windows(monkeypatch)
    assert build() == 0
    assert opened == [card[0]] and "with Windows" in capsys.readouterr().out     # the workers' are in their own process
    _check(card, build.store)
    _nothing_left(build.store)


@real
def test_a_windows_reader_that_dies_is_done_without(card, build, monkeypatch):
    _python_as_windows(monkeypatch)
    parent, whole = os.getpid(), winbytes.WinFile.read

    def read(self, off, n):
        if os.getpid() != parent:
            self.all[0].proc.kill()
        return whole(self, off, n)
    monkeypatch.setattr(winbytes.WinFile, "read", read)
    assert build() == 0
    _check(card, build.store)
    _nothing_left(build.store)


@real
@pytest.mark.parametrize("how", ["killed", "unreadable"])
def test_a_build_that_fails_leaves_no_half_card(card, build, monkeypatch, capsys, how):
    whole = s3read._copy_file

    def copy(f, *a):
        if f.size > 9 * MB:
            if how == "killed":
                open(os.path.join(s3read._work.objects, "tmp", "half"), "w").close()
                os.kill(os.getpid(), signal.SIGKILL)
            raise OSError("the drive went away")
        return whole(f, *a)
    monkeypatch.setattr(s3read, "_copy_file", copy)
    with pytest.raises(SystemExit if how == "killed" else OSError) as e:
        build()
    if how == "killed":
        assert e.value.code == s3store.EXIT_NO_MEMORY and "out of memory" in capsys.readouterr().err
    assert all(n.endswith(".partial") for n in os.listdir(os.path.join(build.store, "cards")))
    _nothing_left(build.store)
    monkeypatch.setattr(s3read, "_copy_file", whole)
    left = [f for _r, _d, fs in os.walk(os.path.join(build.store, "objects")) for f in fs]
    assert left                                                         # some files were in already
    for r, _d, fs in os.walk(os.path.join(build.store, "objects")):
        for f in fs:
            os.utime(os.path.join(r, f), (77, 77))
    assert build() == 0                                                 # and the next start gets there
    _tree, roles, dates = _check(card, build.store)
    assert roles["rootfs"]["files"] - roles["rootfs"]["new_files"] == 3 # as if the first had never been
    assert not [d for d in dates.values() if d[0] not in d[1].values()]


@real
@pytest.mark.skipif(threading.current_thread() is not threading.main_thread(), reason="signals: main thread only")
def test_stop_ends_a_build_at_once(build, monkeypatch):
    def slow(*_a):
        while True:
            time.sleep(0.05)
            s3read._tell(1)
    monkeypatch.setattr(s3read, "_copy_file", slow)
    before = signal.getsignal(signal.SIGTERM)
    t = threading.Timer(1.0, os.kill, (os.getpid(), signal.SIGTERM))
    t.start()
    t0 = time.monotonic()
    with pytest.raises(SystemExit) as e:
        build()
    assert e.value.code == 143 and time.monotonic() - t0 < 10           # s3launch.sh knows a Stop by it
    assert signal.getsignal(signal.SIGTERM) == before
    _nothing_left(build.store)


def test_stop_knows_the_unlock_of_its_slot():
    """`s3launch.sh --stop` finds the unlock by the words `s3launch.sh` starts it with, and no other slot's."""
    with open(os.path.join(RIG3, "s3launch.sh"), encoding="utf-8") as f:
        text = f.read()
    assert '"$S/s3store.py" build --tag "pad-s3-unlock-$SLOT" "$CARD"' in text
    assert 'pkill -TERM -f "s3store.py build --tag pad-s3-unlock-$SLOT "' in text
    assert "        5) " in text and s3store.EXIT_NO_MEMORY == 5
