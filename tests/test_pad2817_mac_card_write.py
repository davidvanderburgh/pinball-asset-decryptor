"""PAD-2817: a Mac puts its files on a card by starting the app's own debugfs itself.

A Mac's Write of a card with menu rows ended at the first debugfs of the bash script
(``exit 1`` and not a word why).  A Mac now runs the same debugfs sessions from the app
(``ext4_grow._pinned_direct``), with two other ways to hand debugfs its commands when it
will not read them from a file, and every route says what debugfs said.

These run wherever there is an e2fsprogs: on PATH, or the folder PAD_E2FSPROGS_DIR names,
which is how the macOS CI run tests the copy the Mac app ships.  The comparisons with the
bash script are for Linux, which still runs it.
"""
import os
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import ext4_grow
from pinball_decryptor.core.executor import MacExecutor
from tests import test_ext4_grow_pinned as P
from tests import test_pad2175_luks_userspace as L
from tests import test_spike2_mode_install as M

OFF, EPOCH = P.OFF, P.EPOCH
NAMES = ("mke2fs", "debugfs", "e2fsck")
OWN = os.environ.get("PAD_E2FSPROGS_DIR") or ""
TOOLS = {n: (os.path.join(OWN, n) if OWN and os.path.isfile(os.path.join(OWN, n)) else shutil.which(n))
         for n in NAMES}

needs_e2fs = pytest.mark.skipif(sys.platform == "win32" or not all(TOOLS.values()),
                                reason="needs e2fsprogs (mke2fs, debugfs, e2fsck)")
needs_script = pytest.mark.skipif(sys.platform != "linux" or not all(TOOLS.values()),
                                  reason="the bash script is not a Mac's route")


@pytest.fixture(autouse=True)
def _direct(tmp_path, monkeypatch):
    """The direct route, with the tools in a folder of their own the app is led to."""
    d = tmp_path / "tools"
    d.mkdir()
    if sys.platform != "win32" and all(TOOLS.values()):
        for n, p in TOOLS.items():
            _wrapper(d / n, 'exec "%s" "$@"' % p)
        monkeypatch.setenv("PATH", "%s%s%s" % (d, os.pathsep, os.environ["PATH"]))
    monkeypatch.setenv("PAD_E2FSPROGS_DIR", str(d))
    monkeypatch.setenv("PAD_PINNED_DIRECT", "1")
    monkeypatch.setenv("PAD_LUKS_USERSPACE", "1")
    return d


def _wrapper(path, body):
    path.write_text("#!/bin/sh\n%s\n" % body)
    path.chmod(0o755)


def _broken(tools, ways):
    """Put in *tools* a debugfs that ends with 1, as the reporter's did, when its commands come
    the *ways* named: from a file, from standard input."""
    tests = {"file": '[ "$prev" = "-f" ] && [ "$a" != "-" ] && { echo "$a: Operation not permitted" >&2; exit 1; }',
             "stdin": '[ "$prev" = "-f" ] && [ "$a" = "-" ] && { echo "no standard input" >&2; exit 1; }'}
    _wrapper(tools / "debugfs", 'prev=\nfor a in "$@"; do\n%s\nprev="$a"\ndone\nexec "%s" "$@"'
             % ("\n".join(tests[w] for w in ways), TOOLS["debugfs"]))


def _ref(card):
    return "%s?offset=%d" % (card, OFF)


def _cat(card, rel):
    return subprocess.run([TOOLS["debugfs"], "-R", 'cat "/%s"' % rel, _ref(card)],
                          capture_output=True).stdout


def _clean(ref):
    r = subprocess.run([TOOLS["e2fsck"], "-fn", str(ref)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def _copy(base, name):
    c = base.parent / name
    shutil.copyfile(base, c)
    return c


def _write(card, jobs, **kw):
    said = []
    n = ext4_grow.grow_files_pinned(str(card), OFF, jobs, EPOCH,
                                    log=lambda m, *a: said.append(m), **kw)
    return n, "\n".join(said)


def _all_jobs(tmp_path):
    """Grown, new, shrunk, in a new folder, empty, under a path with a space."""
    jobs = P._jobs(tmp_path)
    d = tmp_path / "with a space"
    d.mkdir()
    (d / "s.asset").write_bytes(b"s" * 70000)
    (d / "empty").write_bytes(b"")
    return jobs + [("g/bank/scene.assets/7.asset", str(d / "s.asset")), ("g/empty", str(d / "empty"))]


# ---- which route ---------------------------------------------------------------------------

def test_a_mac_goes_direct_and_the_others_do_not(monkeypatch):
    monkeypatch.delenv("PAD_PINNED_DIRECT")
    assert ext4_grow.pinned_direct("darwin")
    assert not ext4_grow.pinned_direct("linux") and not ext4_grow.pinned_direct("win32")
    monkeypatch.setenv("PAD_PINNED_DIRECT", "0")
    assert not ext4_grow.pinned_direct("darwin")


def test_a_macs_own_tools_are_named_to_what_it_runs(_direct):
    (_direct / "debugfs").write_text("")
    assert MacExecutor()._env()["PAD_E2FSPROGS_DIR"] == str(_direct)
    import mkmulticard as mk
    assert mk.e2tool("debugfs") == os.path.join(str(_direct), "debugfs")
    assert mk.e2tool("sfdisk") == "sfdisk"


def test_debugfs_answers_are_read():
    assert ext4_grow._stat_answer(
        "Inode: 12   Type: regular    Mode:  0664   Flags: 0x80000\n"
        "Generation: 0    Version: 0x00000000:00000000\n"
        "User:  1000   Group:   100   Project:     0   Size: 4096\n") == (4096, 0o664, 1000, 100)
    assert ext4_grow._stat_answer("/x: File not found by ext2_lookup") is None


# ---- the card ------------------------------------------------------------------------------

@needs_e2fs
def test_the_direct_route_lands_every_file_and_the_same_card_twice(tmp_path):
    base = P._card(tmp_path)
    jobs = _all_jobs(tmp_path)
    a, b = _copy(base, "a.raw"), _copy(base, "b.raw")
    n, said = _write(a, jobs)
    assert n == len(jobs) and "with the clock fixed at" in said
    _write(b, jobs)
    assert a.read_bytes() == b.read_bytes()
    _clean(_ref(a))
    for rel, src in jobs:
        assert _cat(a, rel) == open(src, "rb").read(), rel
    st = P._stat(_ref(a), "/g/game")
    assert "Mode:  0775" in st and "User:     0   Group:     0" in st
    assert "Mode:  0664" in P._stat(_ref(a), "/g/bank/598.asset")


@needs_script
@pytest.mark.parametrize("native", [(), (0, 2)])
def test_the_direct_route_gives_the_scripts_card(tmp_path, native):
    """Byte for byte, and the same lines said."""
    base = P._card(tmp_path)
    jobs = _all_jobs(tmp_path)
    first, _said = _write(base, [("g/scene.assets/1.asset", jobs[2][1])])
    off = {"remove": ["g/scene.assets/1.asset", "g/never.asset"], "rmdirs": ["g/scene.assets"]}
    a, b = _copy(base, "a.raw"), _copy(base, "b.raw")
    r = subprocess.run(["bash", "-c", ext4_grow._pinned_script(OFF, jobs, str(a), EPOCH,
                                                               native=native, **off)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = ext4_grow._pinned_direct(_ref(b), jobs, EPOCH, native=native, **off)
    assert sorted(out.split("\n")) == sorted(r.stdout.split("\n"))
    assert out.count("PAD_GROW_GONE") == 3
    if native:
        assert ext4_grow._native_extents(out) == ext4_grow._native_extents(r.stdout)
        ext4_grow._write_native(str(a), OFF, jobs, native, out)
        ext4_grow._write_native(str(b), OFF, jobs, native, out)
        assert _cat(b, jobs[2][0]) == open(jobs[2][1], "rb").read()
    assert a.read_bytes() == b.read_bytes()


@needs_e2fs
@pytest.mark.parametrize("ways,each", [(("file",), False), (("file", "stdin"), True)])
def test_a_debugfs_that_will_not_start_on_its_file_still_finishes_the_card(tmp_path, _direct, ways, each):
    base = P._card(tmp_path)
    jobs = _all_jobs(tmp_path)
    good, a, b = (_copy(base, n) for n in ("good.raw", "a.raw", "b.raw"))
    _write(good, jobs)
    _broken(_direct, ways)
    n, said = _write(a, jobs)
    assert n == len(jobs)
    assert "Operation not permitted" in said and "exit code 1" in said
    assert ("no standard input" in said) == each
    _write(b, jobs)
    assert a.read_bytes() == b.read_bytes()
    _clean(_ref(a))
    for rel, src in jobs:
        assert _cat(a, rel) == open(src, "rb").read(), rel
    if not each:
        assert a.read_bytes() == good.read_bytes()


@needs_script
def test_the_script_says_why_debugfs_would_not_start(tmp_path, _direct):
    """The reporter's case: under ``set -e`` the script ended without a word."""
    base = P._card(tmp_path)
    before = base.read_bytes()
    _broken(_direct, ("file",))
    r = subprocess.run(["bash", "-c", ext4_grow._pinned_script(OFF, P._jobs(tmp_path), str(base), EPOCH)],
                       capture_output=True, text=True)
    assert r.returncode == 6
    assert "PAD_GROW_DEBUGFS: reading the card, exit 1: " in r.stderr
    assert "Operation not permitted" in r.stderr
    assert base.read_bytes() == before


@needs_e2fs
def test_another_debugfs_first_on_path_is_not_used(tmp_path, monkeypatch):
    base = P._card(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    for n in NAMES:
        _wrapper(other / n, "exit 1")
    monkeypatch.setenv("PATH", "%s%s%s" % (other, os.pathsep, os.environ["PATH"]))
    jobs = P._jobs(tmp_path)
    assert _write(base, jobs)[0] == len(jobs)
    import mkmulticard as mk
    assert mk.debugfs_exists(_ref(base), "/g/bank/598.asset")


@needs_e2fs
def test_what_goes_wrong_is_said_and_raised(tmp_path, monkeypatch):
    base = P._card(tmp_path)
    before = base.read_bytes()
    small = tmp_path / "small"
    small.write_bytes(b"x" * 10)
    big = tmp_path / "big"
    with open(big, "wb") as f:
        f.truncate(80 << 20)
    with pytest.raises(ext4_grow.Ext4GrowNoSpace) as e:
        _write(base, [("g/big", str(big))])
    assert e.value.need == 80 << 20
    with pytest.raises(ext4_grow.Ext4GrowError, match="PAD_GROW_NODIR nope/x"):
        _write(base, [("nope/x", str(small))])
    with pytest.raises(ext4_grow.Ext4GrowError, match=r"contains a '\?'"):
        ext4_grow.grow_files_pinned(str(tmp_path / "a?b.raw"), OFF, [("g/x", str(small))], EPOCH)
    assert base.read_bytes() == before
    junk = tmp_path / "junk.raw"
    junk.write_bytes(bytes(OFF + (1 << 20)))
    with pytest.raises(ext4_grow.Ext4GrowError, match="Couldn't write files"):
        _write(junk, [("g/x", str(small))])
    monkeypatch.setattr(ext4_grow, "_find_e2fsprogs", lambda: None)
    with pytest.raises(ext4_grow.Ext4GrowUnavailable, match="e2fsprogs isn't installed"):
        _write(base, [("g/x", str(small))])


@needs_e2fs
@pytest.mark.parametrize("ways", [(), ("file",), ("file", "stdin")])
def test_files_and_folders_come_off(tmp_path, _direct, ways):
    base = P._card(tmp_path)
    jobs = P._jobs(tmp_path)
    _write(base, [("g/bank/scene.assets/1.asset", jobs[2][1]), ("g/extra", jobs[3][1])])
    _broken(_direct, ways)
    # g/bank is not empty: it stays, as it did with the script
    ext4_grow.remove_paths(str(base), OFF, ["g/bank/scene.assets/1.asset", "g/extra", "g/never",
                                            "g/bank/", "g/bank/scene.assets/"], EPOCH)
    _clean(_ref(base))
    for gone in ("/g/bank/scene.assets", "/g/extra"):
        assert "Inode:" not in P._stat(_ref(base), gone)
    assert "Inode:" in P._stat(_ref(base), "/g/bank/scene.radium")


# ---- an encrypted card ---------------------------------------------------------------------

@needs_e2fs
@pytest.mark.parametrize("ways", [(), ("file",), ("file", "stdin")])
def test_an_encrypted_card_takes_its_files(tmp_path, _direct, ways):
    card, vol = L._card(tmp_path)
    new = tmp_path / "new"
    new.mkdir()
    (new / "game").write_bytes(b"\x7fELF\x02" + os.urandom(900001))
    (new / "small").write_bytes(b"s" * 1000)
    _broken(_direct, ways)
    jobs = [("pokemon_le/game", str(new / "game")), ("pokemon_le/small", str(new / "small"))]
    assert ext4_grow.grow_files(str(card), L.OFF, jobs, luks=L._luks(vol), part_size=vol["part_size"]) == 2
    files = L._mode_files(tmp_path, big=True)
    assert L.S3M.install(str(card), vol, L._Plan(files)) == 2
    _broken(_direct, ())
    img = L._plain(tmp_path, card, vol)
    assert L._cat(img, "pokemon_le/game") == (new / "game").read_bytes()
    assert L._cat(img, "pokemon_le/small") == b"s" * 1000
    assert L._cat(img, "pad/padmode/mode.so") == open(files[0][1], "rb").read()


@needs_e2fs
def test_a_full_encrypted_card_says_so_untouched(tmp_path):
    L.test_a_card_too_full_says_so_untouched(tmp_path)


# ---- the system partition (the same Write's next step) ---------------------------------------

@needs_e2fs
@pytest.mark.parametrize("ways", [(), ("file",), ("file", "stdin")])
def test_the_modes_program_goes_on_and_comes_off(tmp_path, _direct, ways):
    import mkmulticard as mk
    import mode_install as mi
    _broken(_direct, ways)
    card = M._mkcard(tmp_path)
    so, cfg = M._payload(tmp_path)
    ref, _off = mi._ref(card)
    before = mk.debugfs_cat(ref, mi.GAME_MONITOR)
    mi.install(card, so, cfg)
    assert mk.debugfs_cat(ref, mi.GAME_MONITOR) != before
    assert mk.debugfs_cat(ref, mi.MODE_DIR + "/mode.so") == open(so, "rb").read()
    mi.remove(card)
    assert mk.debugfs_cat(ref, mi.GAME_MONITOR) == before
    assert mk.e2fsck(ref)[0] == 0


@needs_e2fs
def test_a_system_partition_write_that_fails_says_why(tmp_path, _direct):
    import mkmulticard as mk
    card = P._card(tmp_path)
    for ways in ((), ("file", "stdin")):
        _broken(_direct, ways)
        with pytest.raises(mk.Refused, match="already exists"):
            mk.debugfs_write_script(_ref(card), ["mkdir /g"])
