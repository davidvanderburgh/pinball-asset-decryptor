"""PAD-2595: the last step of a Spike 2 build in seconds again.

The compaction (:mod:`image_compact`) lays the new image.bin out from what the build
already knows and derives the input beside it; what it knew is only ever a head start: a
wrong row or a check that fails sends it round again from the input's own derive.  A fake
program and directory stand in for the card here; the Godzilla LE 1.17 builds that came out
byte for byte as before are the ticket's proof.
"""
import random
import threading

import pytest

from pinball_decryptor.core.ext4_reader import Ext4Reader
from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import image_compact as IC
from pinball_decryptor.plugins.stern import sidx
from pinball_decryptor.plugins.stern.spike2 import emulator as EM
from pinball_decryptor.plugins.stern.spike2 import masterdir as MD
from tests.test_pad880_image_compact import _card


class _Dir:
    """A directory: the body offsets, 24 bytes a record, as image.bin's own."""

    def __init__(self, records, md_off):
        self.records, self.count, self.md_off = records, len(records) // MD.RECORD_SIZE, md_off

    def record(self, i):
        return self.records[i * MD.RECORD_SIZE:(i + 1) * MD.RECORD_SIZE]

    def body_off(self, i):
        return int.from_bytes(self.record(i)[:4], "little")

    def with_records(self, recs, count):
        return _Dir(recs, self.md_off)


class _World:
    """A card of 12 mono records whose derive reads two windows of each body."""

    def __init__(self, tmp_path, monkeypatch, workers):
        records, self.windows, _desc, self.md_off, self.size = _card(size=20_000)
        self.records = records
        rnd = random.Random(2595)
        self.src, self.dst = tmp_path / "in.bin", tmp_path / "out.bin"
        self.src.write_bytes(rnd.randbytes(self.size))
        self.recs = b"".join(o.to_bytes(4, "little") + bytes(MD.RECORD_SIZE - 4)
                             for o, _n in records.values())
        self.reads = {o + rel + k for i, (o, _n) in records.items()
                      for rel, n in self.windows[i] for k in range(n)}
        self.open, self.hooked, self.log = [], 0, []
        self.dirs = {str(self.src): _Dir(self.recs, self.md_off)}
        world = self

        class Emu:
            class mu:
                hook_del = staticmethod(lambda hh: None)

            def __init__(self, fw, img):
                self.img = img
                world.open.append(self)

            def boot(self):
                pass

            def close(self):
                world.open.remove(self)

            def derive_params(self, **_kw):
                data = open(self.img, "rb").read()
                d = world.dirs[self.img]
                return [dict(world.row(i), body_off=d.body_off(i),
                             scale=sum(sum(data[d.body_off(i) + rel:d.body_off(i) + rel + n])
                                       for rel, n in world.windows[i]))
                        for i in range(d.count)]

            def decode(self, row, max_secs=None):
                return None

        def write_directory(d, _keys):
            world.dirs[str(world.dst)] = d
            return {}

        def hook(_emu):
            world.hooked += 1
            return set(world.reads), object()

        monkeypatch.setattr(EM, "Spike2Emu", Emu)
        monkeypatch.setattr(E, "_install_consumed_hook", hook)
        monkeypatch.setattr(MD, "header_geometry", lambda head: (world.md_off, len(records)))
        monkeypatch.setattr(MD, "tail_len", lambda count: 40)
        monkeypatch.setattr(MD, "read_directory", lambda path, emu: world.dirs[path])
        monkeypatch.setattr(MD, "write_directory", write_directory)
        for name, fn in (("fragment_slots", lambda *a: ({}, 0)),
                         ("song_sequences", lambda *a: ([], {})),
                         ("moved_table", lambda *a: None), ("slot_writes", lambda *a: {}),
                         ("sequence_writes", lambda *a: {}), ("resolve_all", lambda *a: {}),
                         ("check_descriptors", lambda *a: 1),
                         ("check_sequences", lambda *a: 0),
                         ("_side_workers", lambda: workers)):
            monkeypatch.setattr(IC, name, fn)

    def row(self, i):
        return {"idx": i, "body_off": self.records[i][0], "length": self.records[i][1] // 2,
                "chan": 1, "findkey": bytes([i] * 8)}

    def run(self, known, **kw):
        return IC.compact("fw", str(self.src), str(self.dst), {2, 5}, lambda m, *a:
                          self.log.append(m), known=known, **kw)[0]


@pytest.fixture(params=[1, 3])
def world(request, tmp_path, monkeypatch):
    return _World(tmp_path, monkeypatch, request.param)


def test_what_the_build_knows_gives_the_same_file_without_the_read_hook(world):
    plain = world.run(None)
    out = world.dst.read_bytes()
    assert world.hooked == 1 and plain.gone == {2, 5}
    seen = []
    rows = {i: world.row(i) for i in world.records}
    lay = world.run((rows, world.reads), written=seen.append)
    assert world.dst.read_bytes() == out and lay == plain
    assert world.hooked == 1 and seen == [str(world.dst)] and not world.open


@pytest.mark.parametrize("wrong", ["length", "reads", "count"])
def test_a_wrong_head_start_goes_round_again_from_the_derive(world, wrong):
    plain = world.run(None)
    out = world.dst.read_bytes()
    rows, reads = {i: world.row(i) for i in world.records}, world.reads
    if wrong == "length":
        rows[5]["length"] -= 900
    elif wrong == "reads":              # one window of record 2 is not known
        lo = world.records[2][0]
        reads = {o for o in reads if not lo <= o < lo + 8000}
    else:
        del rows[11]
    assert world.run((rows, reads)) == plain
    assert world.dst.read_bytes() == out and world.hooked == 2 and not world.open
    assert any("laid out again" in m for m in world.log) == (wrong != "count")


def test_a_failed_check_is_raised_and_leaves_no_emulator_open(world, monkeypatch):
    def refuse(*_a):
        raise IC.CompactError("another descriptor")
    monkeypatch.setattr(IC, "check_descriptors", refuse)
    before = threading.active_count()
    with pytest.raises(IC.CompactError, match="another descriptor"):
        world.run(({i: world.row(i) for i in world.records}, world.reads))
    assert not world.open and threading.active_count() == before


def test_known_rows_names_both_records_of_a_grown_sound():
    grown = {"idx": 1, "shadows": 3, "length": 500, "chan": 2, "findkey": b"new",
             "stock_findkey": b"old", "stock_length": 400}
    rows = IC.known_rows([{"idx": 0, "length": 9, "findkey": b"a"}, grown,
                          {"idx": 2, "length": 8, "findkey": b"b"}])
    assert sorted(rows) == [0, 1, 2, 3]
    assert (rows[3]["length"], rows[3]["findkey"]) == (500, b"new")
    assert (rows[1]["length"], rows[1]["findkey"], rows[1]["chan"]) == (400, b"old", 2)


@pytest.mark.parametrize("narrow", [True, False])
def test_narrow_calls_puts_the_hooks_back(narrow):
    emu, did = EM.Spike2Emu.__new__(EM.Spike2Emu), []
    emu.narrow_boot = lambda: narrow
    emu._narrow_derive_begin = lambda pcs: did.append("begin") or "state"
    emu._narrow_derive_end = did.append
    with pytest.raises(KeyError):
        with emu.narrow_calls():
            raise KeyError
    assert did == (["begin", "state"] if narrow else [])


class _Card:
    """An ext4 reader over ``{folder: [names]}``, counting the file records it reads."""

    def __init__(self, folders):
        self.folders, self.walks = folders, []

    def folder_inode(self, path):
        return path if path in self.folders else None

    def iter_regular_files(self, root_ino="", max_depth=9, min_size=1):
        self.walks.append(root_ino)
        for folder, names in self.folders.items():
            if folder.startswith(root_ino):
                for n in names:
                    yield folder[len(root_ino):] + "/" + n, 1, {"name": n}


@pytest.mark.parametrize("folders, want, walks", [
    ({"/games": ["image.bin"], "/spk/index": ["g-1_9_0.sidx", "g-1_10_0.sidx", "note.txt"]},
     "/spk/index/g-1_10_0.sidx", ["/spk/index"]),
    ({"/spk/index": ["note.txt"], "/img1/spk/index": ["o-1_0_0.sidx"],
      "/lower/spk/index": ["g-1_0_0.sidx"]}, "/lower/spk/index/g-1_0_0.sidx", ["/spk/index", ""]),
    ({"/games": ["image.bin"]}, None, [""]),
])
def test_the_manifest_is_looked_for_in_its_folder_before_the_whole_card(folders, want, walks):
    card = _Card(folders)
    path, node = sidx.find_sidx(card)
    assert path == want and card.walks == walks
    assert node is None if want is None else node["name"] == want.rsplit("/", 1)[-1]


def test_folder_inode_reads_down_the_path():
    r = Ext4Reader.__new__(Ext4Reader)
    tree = {2: {"spk": 11, "file": 12}, 11: {"index": 13}, 13: {}}
    r.read_inode = lambda ino: {"mode": 0o040755 if ino in tree else 0o100644, "ino": ino}
    r._iter_dir = lambda node: ((n, c, 0) for n, c in tree[node["ino"]].items())
    assert r.folder_inode("/spk/index") == 13
    assert r.folder_inode("/spk/none") is None and r.folder_inode("/file") is None


def test_a_build_lists_the_card_once():
    card = _Card({"/games": ["image.bin"], "/spk/index": ["g-1_0_0.sidx"]})
    walk = card.iter_regular_files
    card.iter_regular_files = lambda **kw: (
        (p, i, {"i_block": p.encode()}) for p, i, _n in walk(**kw))
    first = E._card_paths(card)
    assert first == {b"/games/image.bin": "games/image.bin",
                     b"/spk/index/g-1_0_0.sidx": "spk/index/g-1_0_0.sidx"}
    assert E._card_paths(card) is first and len(card.walks) == 1
