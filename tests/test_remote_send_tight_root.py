"""PAD-1773: a Send fits a nearly full system partition.

Found on David's Godzilla LE (v1.692.6): a multi-boot card whose running image's one changed video mode (a 15 MB
.padgfx on the system partition) was refused with "22.4 MB needed, 16.2 MB free": the file plus a flat 8 MB
margin.  System files change one at a time (copied beside, patched, renamed over), so the most the partition
needs at once is the biggest of them, the new files, and the old copies of those a running program holds.

The stand-in machine here keeps a held file's old copy until the restart and refuses any write that would leave
its partition with less than nothing, so a Send that completes proves its peak fitted."""
import pytest

from pinball_decryptor.core import remote_send as R
from tests.test_remote_send import STOCK_GAMES, STOCK_ROOT, FakeTarget, FullMachine, make_plan


@pytest.fixture(autouse=True)
def _byte_sized_files(monkeypatch):
    # the stand-in's files are bytes long: count them by the byte, with a byte of bookkeeping, and a small margin
    monkeypatch.setattr(R, "FS_BLOCK", 1)
    monkeypatch.setattr(R, "ROOT_SPARE", 50)
    monkeypatch.setattr(R, "DELTA_BLOCK", 256)


MODE_GFX = bytes(range(256)) * 12                 # 3072 bytes: the image's big video mode
MODE_SO = bytes(reversed(range(256))) * 4         # 1024 bytes: its code, a library
OLD_ROOT = dict(STOCK_ROOT, **{
    "usr": ("dir",), "usr/local": ("dir",), "usr/local/codeselect": ("dir",),
    "usr/local/codeselect/modes": ("dir",), "usr/local/codeselect/modes/img2": ("dir",),
    "usr/local/codeselect/modes/img2/torpedo.padgfx": ("file", MODE_GFX),
    "usr/local/codeselect/modes/img2/mode.so": ("file", MODE_SO, {"mode": 0o755}),
    "usr/local/codeselect/trees.json": ("file", b"{" + b" " * 600 + b"}"),
    "usr/local/codeselect/codeselect": ("file", b"menu v1" * 40, {"mode": 0o755}),
})
NEW_ROOT = dict(OLD_ROOT, **{
    "usr/local/codeselect/modes/img2/torpedo.padgfx": ("file", MODE_GFX[:1000] + b"NEW" + MODE_GFX[1003:] + b"+" * 64,
                                                         {"block": 700}),
    "usr/local/codeselect/modes/img2/mode.so": ("file", MODE_SO[:500] + b"v2" + MODE_SO[502:], {"mode": 0o755, "block": 710}),
    "usr/local/codeselect/trees.json": ("file", b"{" + b"-" * 600 + b"}", {"block": 720}),
    "usr/local/codeselect/codeselect": ("file", b"menu v2" * 40, {"mode": 0o755, "block": 730}),
})
CHANGED = [p for p in NEW_ROOT if NEW_ROOT[p][0] == "file" and NEW_ROOT[p] != OLD_ROOT.get(p)]


def used(root):
    return sum(len(e[1]) for e in root.values() if e[0] == "file")


class TightMachine(FullMachine):
    """A machine whose system partition holds *size* bytes: a held file's old copy keeps its room until the
    restart, and a write past full fails as the card's would.  ``low`` is the least room it ever had."""

    def __init__(self, size, root=OLD_ROOT, cut_after=None, **k):
        super().__init__(root=root, free=1 << 30, **k)
        self.size, self.pinned, self.low, self.cut_after, self.renamed = size, 0, size, cut_after, []

    def free(self, mount):
        if mount != R.ROOT:
            return super().free(mount)
        return self.size - self.pinned - sum(len(e[1]) for p, e in self.fs.items()
                                             if e[0] == "file" and R._mount_of(p) == R.ROOT)

    def _room(self, path):
        if R._mount_of(path) == R.ROOT:
            left = self.free(R.ROOT)
            self.low = min(self.low, left)
            if left < 0:
                raise OSError("No space left on device: " + path)

    def upload(self, path, *a, **k):
        super().upload(path, *a, **k)
        self._room(path)

    def copy(self, src, dst):
        super().copy(src, dst)
        self._room(dst)

    def write_ranges(self, path, ranges):
        super().write_ranges(path, ranges)
        self._room(path)

    def commit(self, renames, links, deletes):
        for tmp, final in renames:
            if final in self.held and final in self.fs:
                self.pinned += len(self.fs[final][1])     # its old copy stays until the restart
        super().commit(renames, links, deletes)
        for _tmp, final in renames:
            if R._mount_of(final) == R.ROOT:
                self.renamed.append(final)
                if self.cut_after is not None and len(self.renamed) >= self.cut_after:
                    self.cut_after = None
                    raise R.SendError("The connection to the machine dropped.")

    def reboot(self):
        self.pinned = 0
        super().reboot()


def root_view(m):
    return {p: e[1] for p, e in m.fs.items() if e[0] == "file" and R._mount_of(p) == R.ROOT
            and not p.startswith("/data/")}


def want_view(spec):
    return {"/" + p: e[1] for p, e in spec.items() if e[0] == "file"}


def test_the_real_case_fits_one_file_at_a_time_not_beside_every_one():
    """Room for the biggest changed file (and a little), not for all of them at once: the Send goes through,
    and never with less than nothing free."""
    total = sum(len(NEW_ROOT[p][1]) for p in CHANGED)
    biggest = max(len(NEW_ROOT[p][1]) for p in CHANGED)
    spare = biggest + 300                     # less than a second copy of every changed file
    assert spare < total
    m = TightMachine(used(OLD_ROOT) + spare)
    R.sync(FakeTarget(STOCK_GAMES, NEW_ROOT), m)
    assert root_view(m) == want_view(NEW_ROOT)
    assert m.low >= 0 and m.rebooted
    assert not any(p.endswith(R.TMP_TAG) for p in m.fs)


def test_data_changes_before_programs_and_libraries():
    m = TightMachine(used(OLD_ROOT) + 5000)
    R.sync(FakeTarget(STOCK_GAMES, NEW_ROOT), m)
    programs = {"/usr/local/codeselect/codeselect", "/usr/local/codeselect/modes/img2/mode.so"}
    order = [p for p in m.renamed if p in set("/" + c for c in CHANGED)]
    assert set(order[-2:]) == programs and not programs & set(order[:-2])


def test_a_send_cut_off_part_way_leaves_the_programs_alone_and_the_next_send_finishes_it():
    m = TightMachine(used(OLD_ROOT) + max(len(NEW_ROOT[p][1]) for p in CHANGED) + 300, cut_after=1)
    with pytest.raises(R.SendError, match="dropped"):
        R.sync(FakeTarget(STOCK_GAMES, NEW_ROOT), m)
    half = root_view(m)
    # one data file is new, every program and library as it was: the machine starts as before
    assert half != want_view(OLD_ROOT) and half != want_view(NEW_ROOT)
    for p in ("/usr/local/codeselect/codeselect", "/usr/local/codeselect/modes/img2/mode.so"):
        assert half[p] == OLD_ROOT[p[1:]][1]
    assert not any(p.endswith(R.TMP_TAG) for p in m.fs)        # its copy in progress was cleared
    m.rebooted = False
    R.sync(FakeTarget(STOCK_GAMES, NEW_ROOT), m)
    assert root_view(m) == want_view(NEW_ROOT) and m.low >= 0 and m.rebooted


class LeftoverMachine(TightMachine):
    """Its walk shows the copies an earlier Send left (the card's own does; FullMachine's hides them)."""

    def walk(self, root, skip=()):
        out = super().walk(root, skip)
        for p, e in self.fs.items():
            if p.endswith(R.TMP_TAG) and (root == "/" or p.startswith(root + "/")):
                out[p] = ("file", len(e[1]), 0, e[2], None, None, None)
        return out


def test_a_cut_off_sends_leftover_copy_is_cleared_first_and_its_room_counted():
    biggest = max(len(NEW_ROOT[p][1]) for p in CHANGED)
    left = "/usr/local/codeselect/modes/img2/.torpedo.padgfx" + R.TMP_TAG
    m = LeftoverMachine(used(OLD_ROOT) + biggest + 300 + 2000)
    m.fs[left] = ("file", b"x" * 2000, 0o644)                   # no room for the Send until it is gone
    said = []
    R.sync(FakeTarget(STOCK_GAMES, NEW_ROOT), m, log=lambda t, l="info": said.append(t))
    assert left not in m.fs and root_view(m) == want_view(NEW_ROOT) and m.low >= 0
    assert m.events.index(("rm", left)) < min(i for i, e in enumerate(m.events) if e[0] in ("copy", "mv"))
    assert any("an earlier Send left" in t for t in said)


def test_a_held_file_keeps_its_old_copy_so_its_room_counts_whole():
    m = TightMachine(used(OLD_ROOT) + 1)
    m.held = {"/usr/local/codeselect/codeselect"}
    need, parts = R.root_room_parts(m, [R.Op("put", "/usr/local/codeselect/codeselect", size=280),
                                        R.Op("put", "/usr/local/codeselect/modes/img2/torpedo.padgfx", size=3136),
                                        R.Op("put", "/usr/local/codeselect/trees.json", size=602),
                                        R.Op("put", "/usr/local/new.cfg", size=10)],
                                    {"/usr/local/codeselect/codeselect": 280,
                                     "/usr/local/codeselect/modes/img2/torpedo.padgfx": 3072,
                                     "/usr/local/codeselect/trees.json": 602})
    # held 281, the biggest other 3137, the new file 11, torpedo's growth 64, the margin
    assert need == 281 + 3137 + 11 + 64 + R.ROOT_SPARE
    assert [w for _p, _n, w in parts] == ["replaced", "held", "new"]


def test_what_still_cannot_fit_is_refused_before_anything_changes_naming_the_files():
    m = TightMachine(used(OLD_ROOT) + 1000)                    # less than the video mode alone
    before = dict(m.fs)
    with pytest.raises(R.SendError) as e:
        R.sync(FakeTarget(STOCK_GAMES, NEW_ROOT), m)
    text = str(e.value)
    assert "isn't room on the machine's system partition" in text and "short" in text
    assert "/usr/local/codeselect/modes/img2/torpedo.padgfx" in text and "Nothing was changed" in text
    assert m.fs == before and not m.rebooted


def test_a_file_held_through_a_bound_folder_is_held_under_its_own_name():
    """A multi-boot card binds the running image's modes folder over /usr/local/padmode: a program has
    /usr/local/padmode/x open, the Send changes /usr/local/codeselect/modes/img2/x."""
    out = ("/bin/busybox\n/usr/local/padmode/mode.so\n/lib/libc.so.6 (deleted)\n"
           "@BIND /usr/local/padmode /usr/local/codeselect/modes/img2\n")
    assert R.held_paths(out) == {"/bin/busybox", "/lib/libc.so.6", "/usr/local/padmode/mode.so",
                                 "/usr/local/codeselect/modes/img2/mode.so"}


# ------------------------------------------------------------------ the Send of a build of the card the machine runs
def test_a_build_send_without_room_for_every_system_copy_at_once_changes_them_one_at_a_time():
    total = sum(len(NEW_ROOT[p][1]) for p in CHANGED)
    biggest = max(len(NEW_ROOT[p][1]) for p in CHANGED)
    m = TightMachine(used(OLD_ROOT) + biggest + 300)
    assert m.free(R.ROOT) < total
    said = []
    R.send(make_plan(STOCK_GAMES, STOCK_GAMES, src_root=OLD_ROOT, out_root=NEW_ROOT), m,
           log=lambda t, l="info": said.append(t))
    assert root_view(m) == want_view(NEW_ROOT) and m.low >= 0
    assert any("one at a time" in t for t in said)
    assert not any(p.endswith(R.TMP_TAG) for p in m.fs)


def test_a_build_send_with_room_for_every_copy_still_puts_them_in_place_together():
    m = TightMachine(used(OLD_ROOT) + 20000)
    said = []
    R.send(make_plan(STOCK_GAMES, STOCK_GAMES, src_root=OLD_ROOT, out_root=NEW_ROOT), m,
           log=lambda t, l="info": said.append(t))
    assert root_view(m) == want_view(NEW_ROOT)
    assert not any("one at a time" in t for t in said)


def test_a_build_send_that_cannot_fit_even_one_at_a_time_is_refused_before_anything_changes():
    m = TightMachine(used(OLD_ROOT) + 1000)
    before = dict(m.fs)
    with pytest.raises(R.SendError, match="short"):
        R.send(make_plan(STOCK_GAMES, STOCK_GAMES, src_root=OLD_ROOT, out_root=NEW_ROOT), m)
    assert m.fs == before
