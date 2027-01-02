"""PAD-2782: changing the display's pictures and words of WPC games.  The ROM here is made up: boxes and made-up lines at
made-up places, no byte of a real one."""

import os
import struct
import zipfile
import zlib

import numpy as np
import pytest
from PIL import Image

from pinball_decryptor.core import registry, text_manifest
from pinball_decryptor.core.checksums import generate_checksums
from pinball_decryptor.plugins.cgc import wpc_pictures, wpc_text
from pinball_decryptor.plugins.williams import dcs_pipeline, pipeline, wpc_art, wpc_images, wpc_shades, wpc_words

SIZE, PAGE, BASE = 0x40000, 0x4000, 0x30
FIXED = SIZE - 0x8000
TABLE = 2 * PAGE                # the picture table starts page 2
LINES = ("PRESS START", "TEN THOUSAND", "GAME OVER")


def _boxes(n, x=None):
    """Picture *n*: a bright box with a darker frame, in shades 0 to 3."""
    px = np.zeros((32, 128), np.uint8)
    x = 4 + 7 * n if x is None else x
    px[4:28, x:x + 30] = 1
    px[6:26, x + 2:x + 28] = 2
    px[10:22, x + 8:x + 20] = 3
    return px


def _pointer(at):
    return struct.pack(">HB", 0x4000 + at % PAGE, BASE + at // PAGE)


def _rom(pictures=10, full=False, bare=False, layer=False, size=SIZE):
    """*full*: no free byte outside the pictures' page.  *bare*: planes without a packing byte.  *layer*: one more
    picture, drawn over the last."""
    raw = bytearray(b"\xff" * size)
    fixed = size - 0x8000
    raw[0] = BASE
    raw[fixed:] = b"\x12" * 0x8000
    # the code that loads the font table's pointer; the picture table's comes next, and no animation table
    raw[fixed + 0x100:fixed + 0x110] = bytes.fromhex("be82003a583ad6003404f60000bd0000")
    raw[fixed + 0x200:fixed + 0x209] = _pointer(PAGE) + _pointer(TABLE) + bytes(3)
    planes = []
    for n in range(pictures):
        planes += [(h.tobytes(), None) for h in wpc_art.halves(_boxes(n), (1, 0))]
    if layer:
        for h, (under, _k) in zip(wpc_art.halves(_boxes(0), (1, 0)), planes[-2:]):
            new = h.tobytes()
            planes.append((new, bytes(wpc_art.SKIP if a == b else wpc_art.LITERAL for a, b in zip(new, under))))
    at = TABLE + 3 * len(planes)
    for n, (bits, kind) in enumerate(planes):
        ways = (wpc_art.BARE,) if bare else (8,) if kind else (1,)
        data = min((wpc_art.pack(bits, kind, w) for w in ways), key=len)
        raw[TABLE + 3 * n:TABLE + 3 * n + 3] = _pointer(at)
        raw[at:at + len(data)] = data
        at += len(data)
    assert at < TABLE + PAGE
    at = PAGE + 0x200
    for n, line in enumerate(LINES):
        raw[PAGE + 0x100 + 2 * n:PAGE + 0x102 + 2 * n] = struct.pack(">H", 0x4000 + at % PAGE)
        raw[at - 1:at + len(line) + 1] = b"\0" + line.encode() + b"\0"
        at += len(line) + 1
    if full:
        raw[:fixed] = raw[:fixed].replace(b"\xff" * 64, b"\x12" * 64)
        raw[fixed - 1] = 0x12
        for page in range(fixed // PAGE):
            raw[(page + 1) * PAGE - 1] = 0x12
    raw[fixed + 0x7FEE:fixed + 0x7FF0] = b"\0\x06"
    assert wpc_words.balance(raw) and wpc_words.is_wpc_rom(bytes(raw))
    return bytes(raw)


def _plain():
    """A picture that packs smaller than any of the others."""
    px = np.zeros((32, 128), np.uint8)
    px[:, 40:80] = 3
    return px


def _noise(seed=1):
    return np.random.default_rng(seed).integers(0, 4, (32, 128)).astype(np.uint8)


def test_every_picture_is_read_as_it_was_drawn():
    art = wpc_art.read_art(_rom())
    assert list(art.pictures) == ["pic%04d-%04d" % (2 * n, 2 * n + 1) for n in range(10)]
    for n, pic in enumerate(art.pictures.values()):
        assert np.array_equal(art.pixels(pic), _boxes(n))


def test_planes_without_a_packing_byte_are_read_too():
    """Terminator 2 and part of Party Zone; each plane is a picture of two shades."""
    art = wpc_art.read_art(_rom(bare=True))
    assert art.packings == {wpc_art.BARE} and len(art.pictures) == 20
    pic = art.pictures["pic0000"]
    assert np.array_equal(art.pixels(pic), _boxes(0) >> 1)
    new = 1 - art.pixels(pic)
    done = wpc_art.write(art, {"pic0000": new})
    assert np.array_equal(wpc_art.reread(art, done.raw).pixels(pic), new)


@pytest.mark.parametrize("packing", [0, 1, 2, 4, 5, wpc_art.BARE])
def test_every_packing_comes_back_the_same(packing):
    for px in (_boxes(3), _noise() // 3):
        bits = wpc_art.halves(px, (0,))[0].tobytes()
        data = wpc_art.pack(bits, None, packing)
        if data is None:
            continue                    # no byte left for the mark
        got = wpc_art._bare(data, 0) if packing == wpc_art.BARE else (wpc_art.unpack(data)[0], len(data))
        assert got == (bits, len(data))


@pytest.mark.parametrize("packing", [6, 7, 8, 9, 10, 11])
def test_every_layer_packing_comes_back_the_same(packing):
    under = wpc_art.halves(_boxes(2), (0,))[0].tobytes()
    new = wpc_art.halves(_boxes(4), (0,))[0].tobytes()
    for first in (False, True):         # one that starts with a skip, and one that does not
        kind = bytearray(wpc_art.SKIP if a == b else wpc_art.LITERAL for a, b in zip(new, under))
        kind[0] = wpc_art.LITERAL if first else kind[0]
        bits, kinds, size = wpc_art.unpack(wpc_art.pack(new, bytes(kind), packing))
        assert wpc_art._over(bits, kinds, under) == new


def test_a_changed_picture_goes_back_and_the_others_stay():
    raw = _rom()
    art = wpc_art.read_art(raw)
    edits = {"pic0004-0005": _plain(), "pic0006-0007": _noise()}
    done = wpc_art.write(art, edits)
    assert done.written == list(edits) and not done.over
    assert done.moved == ["pic0006-0007"]           # noise is larger than what it replaces
    again = wpc_art.reread(art, done.raw)
    for n, (name, pic) in enumerate(art.pictures.items()):
        assert np.array_equal(again.pixels(pic), edits.get(name, _boxes(n)))


def test_a_picture_with_no_room_is_named_and_the_rest_is_written():
    art = wpc_art.read_art(_rom(full=True))
    assert wpc_art.room(art) == 0
    done = wpc_art.write(art, {"pic0004-0005": _noise(), "pic0008-0009": _plain()})
    assert list(done.over) == ["pic0004-0005"] and done.over["pic0004-0005"] > 0
    assert done.written == ["pic0008-0009"]
    again = wpc_art.reread(art, done.raw)
    assert np.array_equal(again.pixels(art.pictures["pic0004-0005"]), _boxes(2))
    assert np.array_equal(again.pixels(art.pictures["pic0008-0009"]), _plain())


def test_a_picture_drawn_over_a_changed_one_keeps_its_look():
    art = wpc_art.read_art(_rom(layer=True))
    assert art.planes[20].kind is not None
    last, over = art.pictures["pic0018-0019"], art.pictures["pic0020-0021"]
    assert np.array_equal(art.pixels(over), _boxes(0))
    done = wpc_art.write(art, {last.name: _noise()})
    again = wpc_art.reread(art, done.raw)
    assert np.array_equal(again.pixels(last), _noise())
    assert np.array_equal(again.pixels(over), _boxes(0)) and not done.carried


def test_the_few_pictures_with_the_dark_half_first(monkeypatch):
    """Nothing in the ROM tells them apart, so they are listed by the checksum of their two halves."""
    art = wpc_art.read_art(_rom())
    both = b"".join(art.planes[n].shown for n in (0, 1))
    monkeypatch.setattr(wpc_art, "DARK_FIRST", {zlib.crc32(both)})
    wpc_art._read_art.cache_clear()
    try:
        art = wpc_art.read_art(_rom())
        assert art.dark_first == {"pic0000-0001"}
        pic, swapped = art.pictures["pic0000-0001"], np.array([0, 2, 1, 3], np.uint8)
        assert np.array_equal(art.pixels(pic), swapped[_boxes(0)])
        done = wpc_art.write(art, {pic.name: _boxes(5)})
        assert np.array_equal(wpc_art.reread(art, done.raw).pixels(pic), _boxes(5))
    finally:
        wpc_art._read_art.cache_clear()
    assert all(isinstance(c, int) for c in wpc_shades.DARK_FIRST)


@pytest.mark.parametrize("known, dark", [(3, 4), (2, 2)])
def test_an_animation_mostly_known_to_be_dark_first_is_so_throughout(monkeypatch, known, dark):
    """Watching a game can't tell a frame with hardly a middle shade; Dracula's 458 to 495 ended with three of them."""
    names = ["pic%04d-%04d" % (n, n + 1) for n in range(0, 8, 2)]
    planes = {n: wpc_art.Plane(n, 0, 0, 0, bytes([n + 1]) * wpc_art.PLANE, None, bytes([n + 1]) * wpc_art.PLANE, True)
              for n in range(8)}
    pictures = {name: wpc_art.Picture(name, 128, 32, (n, n + 1), ()) for name, n in zip(names, range(0, 8, 2))}
    monkeypatch.setattr(wpc_art, "DARK_FIRST", {
        zlib.crc32(planes[n].shown + planes[n + 1].shown) for n in range(0, known * 2, 2)})
    art = wpc_art.Art(b"", b"", 0, planes, pictures, [("screen0000", names)], {})
    assert art.dark_first == set(names[:dark])


def test_animation_frame_bits_leave_the_dots_past_their_width():
    raw = bytearray(b"\xff" * 64)
    plane = wpc_art.Bitmap(4, 10, 3, 2)
    wpc_art._into(raw, plane, np.packbits(np.zeros((3, 10), np.uint8), axis=1, bitorder="little"))
    assert bytes(raw[4:10]) == b"\x00\xfc" * 3 and raw[3] == raw[10] == 0xFF


# -- a whole project ----------------------------------------------------------

def _run(cls, *args):
    ends, said = [], []
    cls(*args, lambda m, level="info": said.append((level, m)), lambda *a: None, lambda *a: None,
        lambda ok, text="", *a: ends.append((ok, text))).run()
    return ends, said


def _shade(px):
    return Image.fromarray((px * 85).astype(np.uint8))


@pytest.fixture
def game(tmp_path):
    zipped = str(tmp_path / "mm_109c.zip")
    with zipfile.ZipFile(zipped, "w") as z:
        z.writestr("mm_109c.rom", _rom())
        z.writestr("mm_s2.rom", b"\x11" * 0x1000)
    out = str(tmp_path / "project")
    os.makedirs(out)
    ends, said = _run(pipeline.ExtractPipeline, zipped, out)
    assert ends[0][0], said
    return zipped, out


def test_extract_change_write_and_back(game, tmp_path):
    zipped, out = game
    first = os.path.join(out, "medieval_madness", "pictures", "pic0000-0001.png")
    assert np.array_equal(np.array(Image.open(first).convert("L")), _boxes(0) * 85)
    rows = text_manifest.load(out)
    assert [r["original"] for r in rows] == list(LINES)
    kept = open(first, "rb").read()
    _shade(_noise()).save(first)
    rows[0]["replacement"], rows[1]["replacement"] = "PUSH IT", "FAR TOO LONG A LINE"
    text_manifest.save(out, rows)
    new = str(tmp_path / "new.zip")
    ends, said = _run(dcs_pipeline.WritePipeline, zipped, out, new)
    assert ends[0][0], said
    assert any("FAR TOO LONG" in m for level, m in said if level == "warning")
    with zipfile.ZipFile(new) as z:
        raw = z.read("mm_109c.rom")
        assert z.read("mm_s2.rom") == b"\x11" * 0x1000
    assert wpc_words.is_wpc_rom(raw)
    assert b"\0PUSH IT\0\0\0\0\0TEN THOUSAND\0" in raw
    art = wpc_art.read_art(raw)
    assert np.array_equal(art.pixels(art.pictures["pic0000-0001"]), _noise())
    assert np.array_equal(art.pixels(art.pictures["pic0002-0003"]), _boxes(1))
    ends, said = _run(dcs_pipeline.RevertPipeline, zipped, out, ["medieval_madness/pictures/pic0000-0001.png"])
    assert ends[0][0], said
    assert open(first, "rb").read() == kept


def test_both_makers_offer_pictures_words_and_the_dot_editor(game):
    for key in ("williams", "cgc"):
        maker = registry.get_manufacturer(key)
        assert maker.capabilities.replace_image and maker.capabilities.replace_text
    williams = registry.get_manufacturer("williams")
    assert len(williams.animation_frames(game[1])) == 10    # a box that steps to the right: one animation


# -- Chicago Gaming's remakes ---------------------------------------------------

@pytest.fixture
def remake(tmp_path):
    p = tmp_path / "remake"
    (p / "appdata" / "rom").mkdir(parents=True)
    (p / "appdata" / "rom" / "mm_10.rom").write_bytes(_rom())
    (p / "emumm").write_bytes(b"\x7fELF...\0./appdata/rom/%s.rom\0")
    assert wpc_pictures.extract(str(p), lambda *a: None) == 10
    wpc_text.extract_text(str(p))
    generate_checksums(str(p))
    return p


def test_a_remake_takes_pictures_and_words_and_gives_its_rom_back(remake):
    rom, png = remake / "appdata" / "rom" / "mm_10.rom", remake / "dmd_pictures" / "pic0000-0001.png"
    stock, kept, said = rom.read_bytes(), png.read_bytes(), []

    def write():
        said.clear()
        n, rebuilt = wpc_pictures.apply(str(remake), lambda m, level="info": said.append(m))
        return n, wpc_text.apply_text_edits(str(remake), lambda m, level="info": said.append(m), rebuilt)
    assert write() == (0, 0) and rom.read_bytes() == stock

    _shade(_noise()).save(str(png))
    rows = text_manifest.load(str(remake))
    rows[0]["replacement"] = "PUSH IT"
    text_manifest.save(str(remake), rows)
    assert write() == (1, 1)
    new = rom.read_bytes()
    assert wpc_words.is_wpc_rom(new) and b"\0PUSH IT\0" in new
    art = wpc_art.read_art(new)
    assert np.array_equal(art.pixels(art.pictures["pic0000-0001"]), _noise())
    assert write() == (1, 1) and rom.read_bytes() == new        # always made from the card's own ROM

    png.write_bytes(kept)
    rows[0]["replacement"] = ""
    text_manifest.save(str(remake), rows)
    write()
    assert rom.read_bytes() == stock


def test_custom_modes_know_a_remake_whose_rom_was_changed(remake, tmp_path):
    """The check is for the ROM the card came with: words and pictures in it are no other version of the game."""
    import hashlib
    from pinball_decryptor.plugins import padrules_modes
    mk = padrules_modes.maker("cgm").mk()
    rom = remake / "appdata" / "rom" / "mm_10.rom"
    port = {"title": "Medieval Madness", "rom": "mm_10.rom", "rom_sha256": hashlib.sha256(rom.read_bytes()).hexdigest()}
    card = tmp_path / "card.rom"
    card.write_bytes(rom.read_bytes())
    rom.write_bytes(rom.read_bytes().replace(b"PRESS", b"SHOVE"))
    modes = tmp_path / "modes"
    modes.mkdir()
    (modes / "a.mode").write_text("")
    with pytest.raises(mk.Refused, match="not the Medieval Madness one"):
        mk.refresh(str(remake), str(modes), port)
    try:
        mk.refresh(str(remake), str(modes), port, card_rom=lambda path: str(card))
    except mk.Refused as e:
        assert "not the Medieval Madness one" not in str(e)
    except (KeyError, OSError):
        pass                            # past the check; this made-up port has no more to build from


def test_pictures_of_another_version_are_cleared(tmp_path):
    wpc_images.extract(_rom(), str(tmp_path), "pictures")
    assert wpc_images.extract(_rom(pictures=8), str(tmp_path), "pictures") == (8, 0)
    assert len(os.listdir(tmp_path / "pictures")) == 8


@pytest.mark.parametrize("seed", range(4))
def test_black_rose_packing_comes_back_the_same(seed):
    plane = {0: bytes(512), 1: b"\xff" * 512, 2: _noise().tobytes()[:512]}.get(seed) \
        or wpc_art.halves(_boxes(3), (1, 0))[0].tobytes()
    packed = wpc_art.pack(plane, None, 3)
    raw = b"\0" * 64 + packed + b"\xff" * 64
    rom = wpc_art._wd.WpcRom(b"\xff" * SIZE)
    rom.data = wpc_art._Reach(raw + b"\xff" * (SIZE - len(raw)))
    assert wpc_art._packed(rom, 64) == (3, plane, None, len(packed))


def _scrambled_rom(key=0x85):
    """The ROM of a game that scrambles the first byte of each plane, and the code that undoes it."""
    plain = _rom()
    raw = bytearray(plain)
    raw[FIXED + 0x300:FIXED + 0x30A] = bytes((0xE6, 0x80, 0xC8, key, 0xE0, 2, 0xC1, 0x0C, 0, 0))
    for p in wpc_art.read_art(plain).planes.values():
        raw[p.at] = ((plain[p.at] + plain[p.at + 3]) & 0xFF) ^ key
    assert wpc_words.balance(raw)
    return plain, bytes(raw)


def test_a_game_that_scrambles_its_pictures_reads_and_writes():
    plain, raw = _scrambled_rom()
    art = wpc_art.read_art(raw)
    assert [np.array_equal(art.pixels(p), _boxes(n)) for n, p in enumerate(art.pictures.values())] == [True] * 10
    assert wpc_art.write(art, {}).raw == raw
    assert wpc_art.plain_rom(plain) is plain
    name = list(art.pictures)[4]
    got = wpc_art.write(art, {name: _noise()})
    assert got.written == [name] and not got.over
    again = wpc_art.read_art(got.raw)
    assert np.array_equal(again.pixels(again.pictures[name]), _noise())
    for n, p in enumerate(again.pictures.values()):
        assert n == 4 or np.array_equal(again.pixels(p), _boxes(n))
    # every plane is stored scrambled: read as another game's, it is not the packing it has
    for p in again.planes.values():
        assert got.raw[p.at] == ((p.packing + got.raw[p.at + 3]) & 0xFF) ^ 0x85


def test_a_picture_table_nothing_points_at_is_found_by_what_it_holds():
    """Gilligan's Island: the pointer after the font table's leads to code, the table is further on in the fixed part."""
    raw = bytearray(_rom(pictures=30, bare=True))
    table = raw[TABLE:TABLE + 180]
    assert len(wpc_art.read_art(bytes(raw)).planes) == 60
    raw[TABLE:TABLE + 180] = b"\xff" * 180
    raw[FIXED + 0x203:FIXED + 0x206] = struct.pack(">HB", 0x8600, 0xFF)
    assert not wpc_art._search(wpc_art._wd.WpcRom(bytes(raw)))[1]
    raw[FIXED + 0x500:FIXED + 0x5B4] = table
    assert wpc_words.balance(raw)
    art = wpc_art.read_art(bytes(raw))
    assert art.table == FIXED + 0x500 and len(art.planes) == 60
    name = list(art.pictures)[3]
    got = wpc_art.write(art, {name: _plain()})
    again = wpc_art.read_art(got.raw)
    assert got.written == [name] and np.array_equal(again.pixels(again.pictures[name]), _plain() // 3)


def test_a_list_of_characters_is_not_taken_for_a_pointer():
    """``41 43 00`` is a font of A to C, and the lists after it are read too; ``40 07`` is a pointer to one."""
    wd = wpc_art._wd
    raw = bytearray(b"\xff" * SIZE)
    raw[0] = BASE
    raw[:3] = bytes((BASE, 0, 0))
    raw[PAGE:PAGE + 6] = _pointer(PAGE + 0x100) + _pointer(PAGE + 0x200)
    raw[PAGE + 0x100:PAGE + 0x10B] = bytes.fromhex("4143000701") + bytes.fromhex("410c410d410e")
    raw[PAGE + 0x200:PAGE + 0x202] = bytes.fromhex("4203")
    raw[PAGE + 0x203:PAGE + 0x20A] = bytes.fromhex("0102000000") + bytes.fromhex("4300")
    subs = wd.enumerate_sub_tables(wd.WpcRom(bytes(raw)), PAGE, max_tables=2)
    assert [(s.frame_indices, s.table_height) for s in subs] == [([0x41, 0x42, 0x43], 7), ([1, 2], 0)]
