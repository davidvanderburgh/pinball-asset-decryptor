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
    # room for a copy beside each: nothing was removed before its new copy was in (PAD-1874)
    assert not [e for e in m.events if e[0] == "rm" and not e[1].endswith(R.TMP_TAG)]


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
    need, parts = R.root_room_parts(m, [R.Op("put", "/usr/local/codeselect/codeselect", size=280, mode=0o755),
                                        R.Op("put", "/usr/local/codeselect/modes/img2/mode.so", size=1024,
                                             mode=0o755),
                                        R.Op("put", "/usr/local/codeselect/modes/img2/torpedo.padgfx", size=3136),
                                        R.Op("put", "/usr/local/codeselect/trees.json", size=602),
                                        R.Op("put", "/usr/local/new.cfg", size=10)],
                                    {"/usr/local/codeselect/codeselect": 280,
                                     "/usr/local/codeselect/modes/img2/mode.so": 1024,
                                     "/usr/local/codeselect/modes/img2/torpedo.padgfx": 3072,
                                     "/usr/local/codeselect/trees.json": 602})
    # held 281, the biggest program replaced 1025, the new file 11, torpedo's growth 64 (PAD-1874: a data file
    # nothing holds needs only that: its old copy can go first), the margin
    assert need == 281 + 1025 + 11 + 64 + R.ROOT_SPARE
    assert [w for _p, _n, w in parts] == ["replaced", "held", "grows", "new"]


def test_a_file_with_another_name_keeps_its_old_copy_so_its_room_counts_whole():
    m = TightMachine(used(OLD_ROOT) + 1)
    m.names = {"/usr/local/codeselect/modes/img2/torpedo.padgfx": 2}
    need, parts = R.root_room_parts(m, [R.Op("put", "/usr/local/codeselect/modes/img2/torpedo.padgfx", size=3136)],
                                    {"/usr/local/codeselect/modes/img2/torpedo.padgfx": 3072})
    assert need == 3137 + R.ROOT_SPARE and parts[0][2] == "named"


def test_a_machine_that_cannot_say_how_many_names_a_file_has_never_removes_it_first():
    class Unsure(TightMachine):
        def link_counts(self, paths):
            raise R.SendError("no stat")
    m = Unsure(used(OLD_ROOT) + 1)
    need, parts = R.root_room_parts(m, [R.Op("put", "/usr/local/codeselect/modes/img2/torpedo.padgfx", size=3136)],
                                    {"/usr/local/codeselect/modes/img2/torpedo.padgfx": 3072})
    assert parts[0][2] == "replaced" and need == 3137 + 64 + R.ROOT_SPARE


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


# ------------------------------------------------------------------ PAD-1874: no room for a copy beside a file
TORPEDO = "/usr/local/codeselect/modes/img2/torpedo.padgfx"
PROGRAMS = ("/usr/local/codeselect/codeselect", "/usr/local/codeselect/modes/img2/mode.so")
#: less than a copy of the video mode beside it, enough for what it grows by and a copy of the biggest program
SHORT = 64 + 1025 + 200


def test_no_room_for_a_copy_beside_a_data_file_nothing_holds_removes_its_old_copy_first():
    """David's Godzilla: 16 MB free, img2's picture sets up to 40 MB each, every one a little bigger.  Each old
    copy goes just before its new one, so the Send needs only what they grow by."""
    m = TightMachine(used(OLD_ROOT) + SHORT)
    assert m.free(R.ROOT) < len(NEW_ROOT[TORPEDO[1:]][1])
    said = []
    R.sync(FakeTarget(STOCK_GAMES, NEW_ROOT), m, log=lambda t, l="info": said.append(t))
    assert root_view(m) == want_view(NEW_ROOT) and m.low >= 0 and m.rebooted
    assert not any(p.endswith(R.TMP_TAG) for p in m.fs)
    rm = m.events.index(("rm", TORPEDO))
    assert rm < m.events.index(("mv", TORPEDO))
    assert ("copy", TORPEDO) not in m.events
    # the programs and libraries were copied beside and renamed over as before, never removed first
    for p in PROGRAMS:
        assert ("rm", p) not in m.events and ("copy", p) in m.events
    assert any("old copy is removed first" in t for t in said)


def test_a_held_data_file_is_never_removed_first_and_what_cannot_fit_is_refused():
    m = TightMachine(used(OLD_ROOT) + SHORT)
    m.held = {TORPEDO}
    before = dict(m.fs)
    with pytest.raises(R.SendError) as e:
        R.sync(FakeTarget(STOCK_GAMES, NEW_ROOT), m)
    assert "in use" in str(e.value) and TORPEDO in str(e.value)
    assert m.fs == before and not m.rebooted


def test_a_data_file_with_another_name_is_never_removed_first():
    m = TightMachine(used(OLD_ROOT) + SHORT)
    m.names = {TORPEDO: 2}
    with pytest.raises(R.SendError, match="another name"):
        R.sync(FakeTarget(STOCK_GAMES, NEW_ROOT), m)


def test_no_room_for_a_copy_of_a_program_is_still_refused():
    m = TightMachine(used(OLD_ROOT) + 64 + 600)                 # the data fits; mode.so's copy beside doesn't
    before = dict(m.fs)
    with pytest.raises(R.SendError) as e:
        R.sync(FakeTarget(STOCK_GAMES, NEW_ROOT), m)
    assert "mode.so" in str(e.value) and m.fs == before


class CutUpload(TightMachine):
    """The connection drops while the new copy of *cut* goes on, once."""

    def __init__(self, *a, cut=TORPEDO, **k):
        super().__init__(*a, **k)
        self.cut = cut

    def upload(self, path, *a, **k):
        if self.cut and path.endswith(R.posixpath.basename(self.cut) + R.TMP_TAG):
            self.cut = None
            raise R.SendError("The connection to the machine dropped.")
        super().upload(path, *a, **k)


def test_a_send_cut_off_after_a_removal_says_so_and_the_next_send_puts_the_file_back():
    m = CutUpload(used(OLD_ROOT) + SHORT)
    said = []
    with pytest.raises(R.SendError, match="dropped"):
        R.sync(FakeTarget(STOCK_GAMES, NEW_ROOT), m, log=lambda t, l="info": said.append(t))
    assert TORPEDO not in m.fs                                  # the machine lacks it until the next Send
    for p in PROGRAMS:
        assert m.fs[p][1] == OLD_ROOT[p[1:]][1]                 # every program as it was: the machine starts
    assert not any(p.endswith(R.TMP_TAG) for p in m.fs)
    assert any(TORPEDO + " isn't on the machine until a Send puts it there" in t for t in said)
    R.sync(FakeTarget(STOCK_GAMES, NEW_ROOT), m)
    assert root_view(m) == want_view(NEW_ROOT) and m.low >= 0 and m.rebooted


def test_a_build_send_short_of_room_for_a_copy_removes_a_data_files_old_copy_first():
    m = TightMachine(used(OLD_ROOT) + SHORT)
    said = []
    R.send(make_plan(STOCK_GAMES, STOCK_GAMES, src_root=OLD_ROOT, out_root=NEW_ROOT), m,
           log=lambda t, l="info": said.append(t))
    assert root_view(m) == want_view(NEW_ROOT) and m.low >= 0
    assert m.events.index(("rm", TORPEDO)) < m.events.index(("mv", TORPEDO))
    assert any("old copy is removed first" in t for t in said)


def test_a_build_send_cut_off_after_a_removal_is_finished_by_the_next_one():
    m = CutUpload(used(OLD_ROOT) + SHORT)
    plan = make_plan(STOCK_GAMES, STOCK_GAMES, src_root=OLD_ROOT, out_root=NEW_ROOT)
    with pytest.raises(R.SendError, match="dropped"):
        R.send(plan, m)
    assert TORPEDO not in m.fs and m.ledger["pending"]
    R.send(make_plan(STOCK_GAMES, STOCK_GAMES, src_root=OLD_ROOT, out_root=NEW_ROOT), m)
    assert root_view(m) == want_view(NEW_ROOT) and m.low >= 0 and not m.ledger["pending"]


def test_a_build_send_clears_a_copy_an_earlier_send_left_and_counts_its_room():
    left = "/usr/local/codeselect/modes/img2/.torpedo.padgfx" + R.TMP_TAG
    m = TightMachine(used(OLD_ROOT) + SHORT + 2000)
    m.fs[left] = ("file", b"x" * 2000, 0o644)                   # no room for the Send until it is gone
    R.send(make_plan(STOCK_GAMES, STOCK_GAMES, src_root=OLD_ROOT, out_root=NEW_ROOT), m)
    assert left not in m.fs and root_view(m) == want_view(NEW_ROOT) and m.low >= 0


def test_the_machine_says_how_many_names_each_file_has():
    class Stub(R.SshMachine):
        def __init__(self):
            self.asked = []

        def sh(self, script, stdin=b"", timeout=600, check=True):
            self.asked.append(script)
            return 0, ("81a4 1 /usr/a.padgfx\n81a4 2 /usr/b padgfx\n41ed 3 /usr/dir\nnoise\n"
                       "81a4 1 /not/asked\n")
    s = Stub()
    assert s.link_counts(["/usr/a.padgfx", "/usr/b padgfx", "/usr/dir"]) == {"/usr/a.padgfx": 1,
                                                                             "/usr/b padgfx": 2}
    assert "stat -c '%f %h %n'" in s.asked[0]
