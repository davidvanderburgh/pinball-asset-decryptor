"""PAD-1754 (David: "remote access updates need to be as quick as possible"): a Send starts sending in seconds.

PAD-1715's Send to a multi-boot Godzilla card hashed 3424 files (19.7 GB) on the machine, about 17 minutes at the
card's 20 MB/s, before a byte went: the machine had been switched off since its record of what it hashed, and a
multi-boot card's shared store was never in that record at all.  Now:

* a shared store's files are named for their bytes (``.blobs/<sha256>.<mode>.<uid>.<gid>``): one the machine has
  as its card was made (its ctime no newer than the card's build.json) and the image has by the same name holds
  the same bytes, so it is read on neither side;
* a copy-layout card's game trees (whole partitions): the card's trees.json says each file's sha256; one the
  machine has as made (ctime, size and mtime) whose sha256 there is the one the image's own record says for its
  file, as made, is read on neither side either (Godzilla Heisei multi card: 10.79 GB hashed -> 0.16 GB);
* the record of a Spike 2 system partition's files and of a store's survives a power cycle (nothing changes those
  in place off the machine); a game partition's stays of one boot (PAD's builds patch game files in place)."""

import hashlib
import time

import pytest

from pinball_decryptor.core import remote_send as R
from tests.test_pad1543_send_shared_store import StoreMachine, StoreTarget
from tests.test_remote_send import SSH_ROOT
from tests.test_remote_send_hash_cache import CachingMachine, _new, _no_sleep

BUILT = int(time.time()) - 30 * 86400          # the card was made a month ago


def key(data):
    return ".blobs/%s.0644.0.0" % hashlib.sha256(data).hexdigest()


def store(games):
    """A store-layout game partition (as mkmulticard makes it): each distinct content once under ``.blobs``, named
    for it, every game's name another name of that file."""
    spec = {".blobs": ("dir",)}
    for rel, data in sorted(games.items()):
        parts = rel.split("/")
        for i in range(1, len(parts)):
            spec["/".join(parts[:i])] = ("dir",)
        spec.setdefault(key(data), ("file", data))
        spec[rel] = ("same", key(data))
    return spec


SHARED = b"a video both games play " * 200
SONG = b"heisei's song " * 300
OLD = store({"godzilla_le/video.mp4": SHARED, "godzilla_le/game": b"ELF stern",
             "img1/godzilla_le/video.mp4": SHARED, "img1/godzilla_le/game": b"ELF heisei 2.3",
             "img1/godzilla_le/song.wav": SONG})
NEW = store({"godzilla_le/video.mp4": SHARED, "godzilla_le/game": b"ELF stern",
             "img1/godzilla_le/video.mp4": SHARED, "img1/godzilla_le/game": b"ELF heisei 2.4",
             "img1/godzilla_le/song.wav": SONG, "img1/godzilla_le/new.wav": b"new in 2.4"})


class MadeMachine(StoreMachine):
    """A machine running the store card as mkmulticard made it: every file's ctime from before the card's record
    (build.json); whatever the machine writes after gets its clock's, as the kernel does."""

    def __init__(self, games, built=BUILT, clock=None, says=True, **kw):
        self.built, self.says, self.ctimes, self._making = built, says, {}, True
        self.clock = int(time.time()) if clock is None else clock
        super().__init__(games, **kw)
        self._making = False
        self.reads = []

    def _new(self):
        n = super()._new()
        self.ctimes[n] = self.built - 100 if self._making else self.clock
        return n

    def _changed(self, path):
        if path in self.ino:
            self.ctimes[self.ino[path]] = self.clock

    def write_ranges(self, path, ranges):
        self._changed(path)
        super().write_ranges(path, ranges)

    def truncate(self, path, size):
        self._changed(path)
        super().truncate(path, size)

    def set_attrs(self, path, mode, uid, gid):
        self._changed(path)
        super().set_attrs(path, mode, uid, gid)

    def upload(self, path, fileobj, size, mode, uid, gid, callback=None):
        self._changed(path)
        super().upload(path, fileobj, size, mode, uid, gid, callback)

    def card_built(self):
        return self.built if self.says else None

    def file_ids(self, paths):
        return self.clock, {p: (len(self.fs[p][1]), 0, self.ino[p], self.ctimes[self.ino[p]]) for p in paths
                            if p in self.fs and self.fs[p][0] == "file"}

    def file_sha1s(self, paths):
        self.reads.extend(paths)
        return super().file_sha1s(paths)

    def state(self, paths):
        self.reads.extend(paths)
        return super().state(paths)


@pytest.fixture
def pc_hashes(monkeypatch):
    """The sha1s the computer works out of the image's files."""
    seen = []
    real = R._Tree.sha1

    def spy(self, node):
        d = real(self, node)
        seen.append(d)
        return d
    monkeypatch.setattr(R._Tree, "sha1", spy)
    return seen


def sha1(data):
    return hashlib.sha1(data).hexdigest()


def test_a_store_file_is_named_for_its_bytes_and_a_delta_is_not():
    assert R.is_store_blob("/games/" + key(SHARED))
    assert R.is_store_blob("/run/pad-send/p7/" + key(SHARED))
    assert not R.is_store_blob("/games/" + key(SHARED) + ".delta")       # a delta's bytes aren't its file's
    assert not R.is_store_blob("/games/elsewhere/" + key(SHARED).split("/")[1])
    assert not R.is_store_blob("/games/.blobs/" + "ab" * 20 + ".0644.0.0")     # not a sha256


def test_the_card_says_when_it_was_made_unless_an_update_of_it_stopped_part_way():
    build = {"tool": "mkmulticard", "written": "2026-11-20T10:00:00Z"}
    assert R.card_built_from(build, {"dirty": []}) == 1795168800
    assert R.card_built_from(build, None) == 1795168800
    assert R.card_built_from(build, {"dirty": [7]}) is None
    assert R.card_built_from(None, {"dirty": []}) is None
    assert R.card_built_from({"written": "yesterday"}, None) is None


def test_a_new_version_of_one_game_reads_none_of_the_store_the_machine_has_as_made(monkeypatch, pc_hashes):
    """PAD-1715: 3424 files hashed on the machine before a byte went.  The store files both sides have by name are
    read neither on the machine nor on the computer; only the new game's files go."""
    monkeypatch.setattr(R, "DELTA_BLOCK", 1024)
    m = MadeMachine(OLD)
    lines = []
    R.sync(StoreTarget(NEW), m, log=lambda t, *a: lines.append(t))
    assert m.view(R.GAMES) == {p: e[:2] for p, e in StoreMachine(NEW).fs.items() if p.startswith("/games/")}
    # (a new file is read once as it arrives, to check it came whole: not a compare)
    assert not [p for p in m.reads if p.startswith("/games/") and not p.endswith(R.TMP_TAG)], m.reads
    assert sha1(SHARED) not in pc_hashes and sha1(SONG) not in pc_hashes
    assert any("multi-boot card weren't read" in t for t in lines), lines
    assert m.rebooted


def test_a_store_file_an_older_send_changed_in_place_is_read_and_mended(monkeypatch):
    """Before PAD-1543 a Send changed a store file in place: its bytes no longer what its name says.  Its ctime is
    the machine's from then, newer than the card: it is compared, and put right."""
    monkeypatch.setattr(R, "DELTA_BLOCK", 1024)
    m = MadeMachine(OLD)
    bad = "/games/" + key(SHARED)
    m.rw[R.GAMES] = True
    m.write_ranges(bad, [(0, b"BAD!")])
    m.rw[R.GAMES] = False
    R.sync(StoreTarget(OLD), m)
    assert bad in m.reads
    assert "/games/" + key(SONG) not in m.reads         # its neighbour, untouched since, still isn't read
    assert m.fs[bad][1] == SHARED and m.fs["/games/godzilla_le/video.mp4"][1] == SHARED


@pytest.mark.parametrize("says, clock", [
    (False, None),                                      # no record of when the card was made
    (True, BUILT - 3600),                               # the machine's clock is before its own card was made
    (True, int(time.time()) + 3 * 86400),              # three days from the computer's
], ids=["no-record", "clock-before-card", "clock-ahead"])  # fixed ids: the clocks differ per xdist worker
def test_a_machine_that_cant_say_its_store_is_as_made_has_it_compared(says, clock):
    m = MadeMachine(OLD, clock=clock, says=says)
    R.sync(StoreTarget(OLD), m)
    assert "/games/" + key(SHARED) in m.reads and "/games/" + key(SONG) in m.reads


def test_a_store_file_whose_mode_changed_on_the_machine_is_still_set_right(monkeypatch):
    m = MadeMachine(OLD)
    real = m.walk

    def walk(root, skip=()):
        out = real(root, skip)
        p = "/games/" + key(SONG)
        if p in out:
            e = out[p]
            out[p] = e[:3] + (0o600,) + e[4:]
        return out
    m.walk = walk
    ops = R.sync_ops(StoreTarget(OLD).trees[R.GAMES], m.walk(R.GAMES), R.GAMES, set(), [],
                     m.file_sha1s, named=lambda sizes: R.untouched_store_files(m, sizes, BUILT, sizes))
    assert [op.path for op in ops if op.kind == "put"] == ["/games/" + key(SONG)]


# ---- the record across a power cycle
class RecordMachine(R.Machine):
    def __init__(self, data, boot="boot-2"):
        self._hash_cache = data
        self._boot = boot

    def boot_info(self):
        return {"boot": self._boot, "btime": 5000, "now": 6000, "mounts": {R.ROOT: "179:2 /", R.GAMES: "179:3 /"}}


def _record():
    e = [10, 1, 2, 3, "ab" * 20]
    return {"v": 1, "boot": "boot-1", "written": 100, "rebooting": False,
            "mounts": {R.ROOT: "179:2 /", R.GAMES: "179:3 /"},
            "files": {"/usr/lib/libc.so": e, "/games/godzilla_le/song.wav": e, "/games/" + key(SONG): e,
                      "/run/pad-send/p7/" + key(SHARED): e}}


def test_a_spike2_system_partition_and_store_record_survives_a_power_cycle_its_game_files_dont():
    lines = []
    c = R.HashCache(RecordMachine(_record()), lambda t, *a: lines.append(t), keep_root=True)
    assert set(c.files) == {"/usr/lib/libc.so", "/games/" + key(SONG), "/run/pad-send/p7/" + key(SHARED)}
    assert c.dirty
    assert any("game partition's files are compared again" in t for t in lines), lines


def test_a_spike3_keeps_only_its_store_record_across_a_power_cycle():
    c = R.HashCache(RecordMachine(_record()), keep_root=False)
    assert set(c.files) == {"/games/" + key(SONG), "/run/pad-send/p7/" + key(SHARED)}


def test_the_same_boot_keeps_the_whole_record():
    c = R.HashCache(RecordMachine(_record(), boot="boot-1"), keep_root=False)
    assert len(c.files) == 4 and not c.dirty


def test_after_a_power_cycle_a_full_send_hashes_only_the_game_files_again(monkeypatch):
    """The whole Send: system files the machine hashed before it was switched off aren't read again."""
    _no_sleep(monkeypatch)
    m = CachingMachine(root=SSH_ROOT)
    R.sync(_new(), m)
    m.power_cycle()
    m.hashed.clear()
    R.sync(_new(), m)
    assert any(p.startswith("/games/") for p in m.hashed)
    assert not [p for p in m.hashed if not p.startswith("/games/")], m.hashed


def test_a_store_file_a_send_wrote_on_a_partition_it_mounts_is_recorded():
    assert R.HashCache._recordable("/run/pad-send/p7/" + key(SHARED))
    assert not R.HashCache._recordable("/run/pad-send/p7/img1/godzilla_le/song.wav")


# ---- a copy-layout multi-boot card: its record (trees.json) says the sha256 of each game file
def _sha256(data):
    return hashlib.sha256(data).hexdigest()


GAME = b"ELF heisei 2.4"
WAV = b"orchestral " * 50
MADE = 1795168800                                      # 2026-11-20T10:00:00Z


def _trees(files0, files7, bypass=None, deltas=None, layout="parts"):
    def rec(files, mtime=MADE - 500):
        return {rel: {"sha256": _sha256(d), "size": len(d), "mtime": mtime, "mode": "0644", "uid": 0, "gid": 0}
                for rel, d in files.items()}
    return {"format": 1, "layout": layout, "dirty": [], "written": "2026-11-20T09:55:00Z",
            "images": [{"index": 0, "device": "/dev/mmcblk0p3", "tree": "", "bypass": None, "files": rec(files0)},
                       {"index": 1, "device": "/dev/mmcblk0p7", "tree": "", "bypass": bypass, "deltas": deltas or {},
                        "files": rec(files7)}]}


BUILD = {"tool": "mkmulticard", "written": "2026-11-20T10:00:00Z"}
FILES = {"godzilla_le/game": GAME, "godzilla_le/sound/a.wav": WAV}


def test_a_copy_layout_cards_record_says_its_game_trees_where_the_send_mounts_them():
    by = {"game": "ab" * 32, "game_path": "godzilla_le/game", "sidx": "cd" * 32, "sidx_path": "spk/x.sidx"}
    got = R.recorded_files(_trees(FILES, dict(FILES, **{"d.wav": b"d"}), bypass=by, deltas={"d.wav": {}}))
    assert got == {"/games/godzilla_le/game": (len(GAME), MADE - 500, _sha256(GAME)),
                   "/games/godzilla_le/sound/a.wav": (len(WAV), MADE - 500, _sha256(WAV)),
                   "/run/pad-send/p7/godzilla_le/sound/a.wav": (len(WAV), MADE - 500, _sha256(WAV))}
    # (the bypassed game and a delta'd file are left out: the record holds their source's digests)
    assert R.recorded_files(_trees(FILES, FILES, layout="store")) == {}


def test_a_build_json_a_send_put_there_isnt_trusted():
    """mkmulticard writes build.json with its mtime and ctime the same; a Send gives it the image's mtime and the
    machine's ctime then, and may have stopped before the game files the record speaks of."""
    t = _trees(FILES, FILES)
    assert R.card_record_from(BUILD, t, (MADE, MADE)).built == MADE
    assert R.card_record_from(BUILD, t, (MADE, MADE + 600)) is None
    assert R.card_record_from(BUILD, t, None) is None


class IdsMachine(R.Machine):
    def __init__(self, ids, clock=None):
        self.ids, self.clock = ids, int(time.time()) if clock is None else clock

    def file_ids(self, paths):
        return self.clock, {p: self.ids[p] for p in paths if p in self.ids}


@pytest.mark.parametrize("change, read", [
    ({}, False),                                                    # as the card was made: not read
    ({"mtime": MADE - 1}, True),                                    # not the mtime the record says
    ({"ctime": MADE + 60}, True),                                   # changed on the machine since
    ({"image": b"orchestral 2 " * 50}, True),  # the image has other bytes
])
def test_a_copy_layout_file_is_read_unless_card_image_and_record_agree(change, read):
    path = "/run/pad-send/p7/godzilla_le/sound/a.wav"
    rec = R.card_record_from(BUILD, _trees(FILES, FILES), (MADE, MADE))
    image = change.get("image", WAV)
    ids = {path: (len(WAV), change.get("mtime", MADE - 500), 7, change.get("ctime", MADE - 400))}
    got = R.untouched_files(IdsMachine(ids), {path: len(image)}, rec, {path: _sha256(image)})
    assert (path not in got) == read


class _Tree:
    def __init__(self, entries):
        self.entries = entries
        self.reader = self

    def read_file_bytes(self, node):
        return node["data"]


def test_the_image_speaks_only_for_its_files_as_it_was_made():
    import json
    t = _trees(FILES, FILES)
    node = lambda data, mtime=MADE - 500, ctime=MADE - 400: {"size": len(data), "mtime": mtime, "ctime": ctime}
    root = _Tree({R.CARD_BUILD: ("file", {"data": json.dumps(BUILD).encode(), "mtime": MADE, "ctime": MADE}, None),
                  R.CARD_TREES: ("file", {"data": json.dumps(t).encode(), "mtime": MADE, "ctime": MADE}, None)})
    games = _Tree({"/games/godzilla_le/game": ("file", node(GAME), None),
                   "/games/godzilla_le/sound/a.wav": ("file", node(WAV, ctime=MADE + 5), None)})    # patched since
    p7 = _Tree({"/run/pad-send/p7/godzilla_le/game": ("file", node(GAME, mtime=1), None)})        # not the record's

    class Target:
        trees = {R.ROOT: root, R.GAMES: games, "/run/pad-send/p7": p7}
    assert R.image_recorded_shas(Target()) == {"/games/godzilla_le/game": _sha256(GAME)}
