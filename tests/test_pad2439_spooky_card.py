"""PAD-2439: Save card as image on Spooky.

The pinHeck games run from a FAT SD card.  A saved copy of one opens in the
Partition Explorer and extracts as the game's update ZIP does.  The FAT
filesystems here are built by the test: small, with long names and files in
pieces.
"""
import os
import struct
import zipfile

import pytest

from pinball_decryptor.core.clonezilla_image import BackupImage
from pinball_decryptor.core.fat_fs import FatError, FatReader, is_fat, is_system_file
from pinball_decryptor.core.partition_image import FAT_READ_ONLY, PartitionImage
from pinball_decryptor.core.registry import Manufacturer
from pinball_decryptor.plugins.spooky import pipeline
from pinball_decryptor.plugins.spooky.formats import detect_game
from pinball_decryptor.plugins.spooky.manufacturer import SpookyManufacturer
from pinball_decryptor.webui.extract_helpers import default_image_name
from tests.webui_harness import web_app

LONG = "A rather long picture name (final) é.bmp"
WAV = bytes(range(256)) * 13 + b"end"
GAMES = {
    "rob_zombie": {"RZO_V026.PRG": b"prg", "DMD/_DA/A00.VID": WAV, "VERSION.TXT": b""},
    "dominos": {"DOM_V006.PRG": b"prg", "SFX/_FA/A00.WAV": WAV},
    "jetsons": {"Jetsons/JET_V004.PRG": b"prg", "Jetsons/PRP_V002.BIN": WAV},
    "americas_most_haunted": {"DMD/PROP_023.BIN": WAV, "VERSION.TXT": b"23"},
}
JUNK = {"System Volume Information/WPSettings.dat": b"windows",
        "._RZO_V026.PRG": b"mac", ".Trashes/x": b"mac"}


def _names(name, short):
    """The directory entries before *name*'s own 32 bytes: its long name."""
    if name == short:
        return b""
    raw = (name + "\0").encode("utf-16-le")
    raw += b"\xff" * (-len(raw) % 26)
    total = 0
    for b in _packed(short):
        total = (((total & 1) << 7) + (total >> 1) + b) & 0xFF
    out, n = [], len(raw) // 26
    for i in range(n):
        p = raw[i * 26:i * 26 + 26]
        out.append(bytes([i + 1 | (0x40 if i == n - 1 else 0)]) + p[:10]
                   + b"\x0f\0" + bytes([total]) + p[10:22] + b"\0\0" + p[22:])
    return b"".join(reversed(out))


def _packed(short):
    stem, _dot, ext = short.partition(".")
    return (stem.ljust(8) + ext.ljust(3)).encode("ascii")


def fat(files, bits=16, pieces=False, clusters=None):
    """A FAT filesystem holding *files*; *pieces* scatters every chain."""
    clusters = clusters or (400 if bits == 12 else 5000)
    fat_len = ((clusters + 2) * bits // 8 + 512) // 512
    reserved, roots = (32, 0) if bits == 32 else (1, 64)
    data_at = reserved + 2 * fat_len + roots * 32 // 512
    order = list(range(3, clusters + 2))
    if pieces:
        order = order[::2][::-1] + order[1::2]
    table, content = {}, {}

    def store(data, first=None):
        n = max(1, -(-len(data) // 512))
        chain = ([first] if first else []) + [order.pop(0) for _ in range(n - bool(first))]
        for i, c in enumerate(chain):
            table[c] = chain[i + 1] if i + 1 < n else (1 << min(bits, 28)) - 1
            content[c] = data[i * 512:i * 512 + 512].ljust(512, b"\0")
        return chain[0]

    tree = {}
    for path, blob in files.items():
        node = tree
        *folders, name = path.split("/")
        for f in folders:
            node = node.setdefault(f, {})
        node[name] = blob

    def folder(node, root=False):
        out = b"CARD       \x08".ljust(32, b"\0") if root else b""
        out += b"\xe5GONE   TXT\x20".ljust(32, b"\0")
        for i, (name, v) in enumerate(node.items()):
            plain = name.upper() == name and len(name.partition(".")[0]) <= 8 \
                and " " not in name and name[0] != "."
            short = name if plain else "F%d~1" % i
            isdir = isinstance(v, dict)
            data = folder(v) if isdir else v
            c = store(data) if data else 0
            out += _names(name, short) + struct.pack(
                "<11sBBB6xH4xHI", _packed(short), 0x10 if isdir else 0x20, 0, 0,
                c >> 16, c & 0xFFFF, 0 if isdir else len(v))
        return out + bytes(32)

    root = folder(tree, True)
    if bits == 32:
        store(root, first=2)
    fats = bytearray(fat_len * 512)
    for c, n in table.items():
        if bits == 12:
            at = c * 3 // 2
            old, = struct.unpack_from("<H", fats, at)
            struct.pack_into("<H", fats, at, old | (n << 4 if c & 1 else n))
        else:
            struct.pack_into("<H" if bits == 16 else "<I", fats, c * bits // 8, n)
    boot = bytearray(reserved * 512)
    total = data_at + clusters
    struct.pack_into("<3s8sHBHBHHBH", boot, 0, b"\xeb\x58\x90", b"MSDOS5.0", 512, 1,
                     reserved, 2, roots, 0, 0xF8, 0 if bits == 32 else fat_len)
    struct.pack_into("<I", boot, 32, total)
    if bits == 32:
        struct.pack_into("<I", boot, 36, fat_len)
        struct.pack_into("<I", boot, 44, 2)
    boot[510:512] = b"\x55\xaa"
    area = bytearray(clusters * 512)
    for c, d in content.items():
        area[(c - 2) * 512:(c - 1) * 512] = d
    return bytes(boot + fats * 2 + (b"" if bits == 32 else root.ljust(roots * 32, b"\0")) + area)


def disk(fs, kind=0x0C):
    head = bytearray(4096)
    struct.pack_into("<BBBBBBBBII", head, 0x1BE, 0, 0, 0, 0, kind, 0, 0, 0, 8, len(fs) // 512)
    head[510:512] = b"\x55\xaa"
    return bytes(head) + fs


def gpt(fs):
    head = bytearray(4096)
    struct.pack_into("<8s64xQII", head, 512, b"EFI PART", 2, 4, 128)
    struct.pack_into("<16s16sQQ", head, 1024, b"\x01" * 16, b"\x02" * 16, 8, 8 + len(fs) // 512 - 1)
    return bytes(head) + fs


def save(tmp_path, data, name="card.img"):
    p = tmp_path / name
    p.write_bytes(data)
    return str(p)


def files_in(folder):
    out = {}
    for r, _d, fs in os.walk(folder):
        for f in fs:
            p = os.path.join(r, f)
            rel = os.path.relpath(p, folder).replace(os.sep, "/")
            with open(p, "rb") as fh:
                out[rel] = fh.read()
    return {k: v for k, v in out.items() if k not in (".checksums.md5", ".spooky_meta", ".hashcache.json")}


def extract(path, out, **kw):
    said, res, logs = [], [], []
    p = pipeline.ExtractPipeline(path, str(out), lambda s, lv="": logs.append(s), lambda *a: 0,
                                 lambda *a: said.append(a), lambda ok, m: res.append((ok, m)), **kw)
    p.run()
    return res[-1], logs, said


# ---- the filesystem -----------------------------------------------------------
@pytest.mark.parametrize("pieces", [False, True])
@pytest.mark.parametrize("bits", [12, 16, 32])
def test_every_file_comes_back_as_it_was(tmp_path, bits, pieces):
    files = {"DMD/_DA/" + LONG: WAV, "SFX/A00.WAV": WAV[:512], "EMPTY.TXT": b"", "lower.txt": b"x"}
    many = {"MANY/F%03d.BIN" % i: bytes([i]) for i in range(60)}      # a folder over 1 cluster
    path = save(tmp_path, disk(fat({**files, **many}, bits, pieces)))
    with PartitionImage(path, fat=True) as im:
        part, = im.partitions()
        assert (part.kind, part.browsable, part.label) == ("fat", True, "FAT")
        assert im.reader(0).bits == bits
        im.extract_tree(0, "/", str(tmp_path / "out"), top_name="card")
        assert im.dir_stats(0, "/")[0] == 64
        assert LONG in [e.name for e in im.list_dir(0, "/DMD/_DA")]
    assert files_in(tmp_path / "out" / "card") == {**files, **many}


def test_a_lower_case_short_name_keeps_its_case():
    e = bytearray(32)
    e[:11] = b"VERSION TXT"
    e[12] = 0x18
    assert FatReader._short_name(e) == "version.txt"


def test_a_long_name_left_by_another_file_is_ignored(tmp_path):
    fs = bytearray(fat({"lower name.txt": b"x"}))
    at = fs.index(b"F0~1")
    fs[at:at + 4] = b"NEW1"
    with PartitionImage(save(tmp_path, disk(bytes(fs))), fat=True) as im:
        assert [e.name for e in im.list_dir(0, "/")] == ["NEW1"]


def test_a_chain_that_loops_is_an_error_and_not_a_hang():
    import io
    fs = bytearray(fat({"A.BIN": WAV}))
    r = FatReader(io.BytesIO(bytes(fs)), 0, len(fs))
    _path, _ino, node = next(iter(r.iter_regular_files()))
    c = node["cluster"]
    struct.pack_into("<H", fs, 512 + (c + 1) * 2, c)
    r = FatReader(io.BytesIO(bytes(fs)), 0, len(fs))
    with pytest.raises(FatError, match="damaged"):
        r.read_file_bytes(node)


def test_exfat_is_refused_by_name():
    import io
    boot = b"\xeb\x76\x90EXFAT   ".ljust(510, b"\0") + b"\x55\xaa"
    assert not is_fat(io.BytesIO(boot), 0)
    with pytest.raises(FatError, match="exFAT"):
        FatReader(io.BytesIO(boot), 0, 512)


def test_a_card_without_a_partition_table_opens(tmp_path):
    """Its boot code reads as partitions; the filesystem is what counts."""
    fs = bytearray(fat(GAMES["dominos"], 32))
    struct.pack_into("<BBBBBBBBII", fs, 0x1BE, 0x41, 0, 0, 0, 0x0C, 0, 0, 0, 99, 99)
    path = save(tmp_path, bytes(fs))
    with PartitionImage(path, fat=True) as im:
        part, = im.partitions()
        assert part.device == "Whole file" and part.browsable
    assert detect_game(path).game_key == "dominos"


def test_a_gpt_card_opens(tmp_path):
    assert detect_game(save(tmp_path, gpt(fat(GAMES["dominos"])))).game_key == "dominos"


def test_other_makers_fat_partitions_stay_as_they_were(tmp_path):
    path = save(tmp_path, disk(fat(GAMES["dominos"])))
    for im in (PartitionImage(path), BackupImage(path)):
        with im:
            part, = im.partitions()
            assert (part.browsable, part.label) == (False, "FAT (boot)")


def test_the_explorer_opens_the_card_and_replaces_nothing(tmp_path):
    path = save(tmp_path, disk(fat(GAMES["rob_zombie"])))
    new = save(tmp_path, b"new", "new.prg")
    with SpookyManufacturer().open_partition_image(path) as im:
        part, = im.partitions()
        assert part.browsable and part.read_only == FAT_READ_ONLY
        assert im.file_size(0, "/RZO_V026.PRG") == 3
        with pytest.raises(ValueError):
            im.replace_file(0, "/RZO_V026.PRG", new)
        with im._reopen() as again:
            assert again.partitions()[0].browsable


# ---- the games ------------------------------------------------------------------
@pytest.mark.parametrize("key", sorted(GAMES))
def test_a_saved_card_extracts_as_the_games_zip_does(tmp_path, key):
    img = save(tmp_path, disk(fat({**GAMES[key], **JUNK}, 32)))
    assert SpookyManufacturer().detect(img).key == key
    (ok, msg), logs, said = extract(img, tmp_path / "out")
    assert ok, msg
    assert files_in(tmp_path / "out") == GAMES[key]
    assert any("SD card image" in s for s in logs) and not any("ZIP" in s for s in logs)
    assert said


@pytest.mark.parametrize("files", [
    {"kernel.img": b"k", "config.txt": b"c"}, {"XYZ_V001.PRG": b"p", "DMD/PROP_1.BIN": b"p"},
    {"RZO_NOTES.TXT": b"n"}])
def test_another_card_is_not_claimed(tmp_path, files):
    img = save(tmp_path, disk(fat(files)))
    assert detect_game(img) is None
    (ok, msg), _logs, _said = extract(img, tmp_path / "out")
    assert not ok and "Rob Zombie" in msg


def test_a_file_that_is_no_disk_image_is_not_claimed(tmp_path):
    assert detect_game(save(tmp_path, b"")) is None
    assert detect_game(save(tmp_path, b"junk" * 500)) is None
    assert detect_game(str(tmp_path / "missing.img")) is None


def test_an_image_cut_short_says_so(tmp_path):
    data = disk(fat({"DOM_V006.PRG": b"prg", "Z.WAV": WAV * 9}))
    end = data.rindex(b"end")
    (ok, msg), _logs, _said = extract(save(tmp_path, data[:end - 4000]), tmp_path / "out")
    assert not ok and "cut short" in msg


def test_cancel_stops_the_copy(tmp_path):
    img = save(tmp_path, disk(fat(GAMES["rob_zombie"])))
    res = []
    p = pipeline.ExtractPipeline(img, str(tmp_path / "out"), lambda *a: 0, lambda *a: 0,
                                 lambda *a: p.cancel() if list((tmp_path / "out").rglob("*.*")) else None,
                                 lambda ok, m: res.append((ok, m)))
    p.run()
    assert res[-1][0] is False
    assert len(files_in(tmp_path / "out")) == 1


def test_write_makes_the_update_zip(tmp_path):
    m = SpookyManufacturer()
    img = save(tmp_path, disk(fat(GAMES["dominos"])), "my card.img")
    out = tmp_path / "out"
    assert extract(img, out)[0][0]
    (out / "SFX" / "_FA" / "A00.WAV").write_bytes(b"mine")
    name = m.write_name_for(img, m.force_write_ext("my card.img"))
    assert name == "my card.zip"
    res = []
    m.make_write_pipeline(img, str(out), str(tmp_path / name), lambda *a: 0, lambda *a: 0,
                          lambda *a: 0, lambda ok, msg: res.append((ok, msg))).run()
    assert res[-1][0], res
    with zipfile.ZipFile(tmp_path / name) as zf:
        assert zf.read("SFX/_FA/A00.WAV") == b"mine" and zf.read("DOM_V006.PRG") == b"prg"
    assert "SD card" in m.usb_update(str(tmp_path / name), img).why


def test_other_updates_keep_their_name():
    m = SpookyManufacturer()
    for name in ("rzupdate.zip", "2026.07.15.ed", "tcm-1.pkg"):
        assert m.write_name_for(name, name) == name


def test_what_a_computer_leaves_on_a_card():
    for rel in JUNK:
        assert is_system_file(rel)
    assert not is_system_file("SFX/_FA/A00.WAV")


# ---- the page --------------------------------------------------------------------
def test_the_saved_file_is_one_extract_takes():
    m = SpookyManufacturer
    assert m.card_image_ext in m.input_spec.extensions
    assert m.input_spec.extensions[0] == ".pkg"

    class Reader:
        def label(self):
            return ""
    assert default_image_name(Reader(), "card", m.card_image_ext).endswith(".img")


@pytest.mark.parametrize("key, offered, own", [
    ("spooky", True, True), ("cgc", True, False), ("bof", False, False), ("pb", False, False)])
def test_the_page_offers_saving_a_card(tmp_path, key, offered, own):
    with web_app(tmp_path, mfr=key) as w:
        st = w.state("extract")
        assert st["read_card"] is offered
        assert bool(st["read_card_help"]) is own
        assert st["compare_cap"] is False


def test_the_tooltip_names_the_games_with_a_card():
    text = SpookyManufacturer.read_card_help
    for game in ("Rob Zombie", "America's Most Haunted", "Domino's", "Jetsons"):
        assert game in text
    assert "Compare" not in text and "flash" not in text
    assert Manufacturer.read_card_help == ""
