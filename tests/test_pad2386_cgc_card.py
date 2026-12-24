"""PAD-2386: Partition Explorer and Save card as image on Chicago Gaming.

The images are small but real: a disk with a partition table whose ext
filesystem holds ``emmc.img``, itself a disk with a filesystem of its own.
"""
import os
import struct

import pytest

from pinball_decryptor.core.partition_image import PartitionImage
from pinball_decryptor.plugins.cgc.formats import EMMC_PATHS, detect_game
from pinball_decryptor.plugins.cgc.manufacturer import CGCManufacturer
from pinball_decryptor.webui.extract_helpers import default_image_name
from tests import synthetic
from tests.webui_harness import web_app

USB = bytes(range(256)) * 20
CC = {"home/debian/pin/ccdata/usb.so": USB,
      "home/debian/pin/pin": b"\x7fELF pin"}


def disk(*parts):
    """An MBR disk image: (type, filesystem bytes) per partition."""
    head, body = bytearray(4096), b""
    for i, (kind, fs) in enumerate(parts):
        struct.pack_into("<BBBBBBBBII", head, 0x1BE + 16 * i, 0, 0, 0, 0, kind,
                         0, 0, 0, (4096 + len(body)) // 512, len(fs) // 512)
        body += fs
    head[510:512] = b"\x55\xaa"
    return bytes(head) + body


def emmc(files):
    return disk((0x0C, bytes(8192)),
                (0x83, synthetic.make_ext2_fs(files, fs_blocks=64)))


def with_holes(fs, blob):
    """*fs* with *blob*'s all-zero blocks left out of the file, and junk where
    they were (what a sparse emmc.img looks like on the real cards)."""
    fs = bytearray(fs)
    first = bytes(fs).index(blob[:1024]) // 1024
    if blob[:1024] == bytes(1024):
        raise AssertionError("pick a file that starts with data")
    n = (len(blob) + 1023) // 1024
    table = (first + n) * 1024              # the indirect block follows the data
    holes = 0
    for i in range(12, n):
        at = (first + i) * 1024
        if not any(fs[at:at + 1024]):
            struct.pack_into("<I", fs, table + 4 * (i - 12), 0)
            fs[at:at + 1024] = b"\xEE" * 1024
            holes += 1
    assert holes
    return bytes(fs)


def card(tmp_path, files=CC, where="emmc.img", name="card.img", blob=None,
         sparse=False):
    blob = emmc(files) if blob is None else blob
    data = synthetic.make_ext2_fs({where: blob, "package.dat": b"pkg"})
    if sparse:
        data = with_holes(data, blob)
    root = synthetic.make_ext2_fs({"etc/hostname": b"installer"}, fs_blocks=64)
    path = tmp_path / name
    path.write_bytes(disk((0x0C, bytes(8192)), (0x83, root), (0x83, data)))
    return str(path)


def explorer(path):
    return CGCManufacturer().open_partition_image(path)


@pytest.mark.parametrize("sparse", [False, True])
@pytest.mark.parametrize("where", [p.lstrip("/") for p in EMMC_PATHS])
def test_the_games_files_are_listed_and_extracted(tmp_path, where, sparse):
    with explorer(card(tmp_path, where=where, sparse=sparse)) as image:
        parts = image.partitions()
        assert [p.device for p in parts][-2:] == ["emmc.img p1", "emmc.img p2"]
        assert len({p.index for p in parts}) == len(parts) == 5
        game, = [p for p in parts if p.main]
        assert game.device == "emmc.img p2" and game.inside == "/" + where
        names = [e.name for e in image.list_dir(game.index, "/home/debian/pin")]
        assert sorted(names) == ["ccdata", "pin"]
        out = str(tmp_path / "usb.so")
        image.extract_file(game.index, "/home/debian/pin/ccdata/usb.so", out)
        with open(out, "rb") as f:
            assert f.read() == USB
        # the card's own partitions are still there
        assert image.list_dir(parts[1].index, "/etc")[0].name == "hostname"


def test_a_damaged_inner_image_leaves_the_card_open(tmp_path):
    with explorer(card(tmp_path, blob=b"not a disk" * 2000)) as image:
        parts = image.partitions()
        assert len(parts) == 3 and not any(p.inside or p.main for p in parts)
        assert "emmc.img" in [e.name for e in image.list_dir(parts[2].index, "/")]


def test_files_inside_the_inner_image_are_read_only(tmp_path):
    path = card(tmp_path)
    with open(path, "rb") as f:
        before = f.read()
    new = tmp_path / "new.so"
    new.write_bytes(bytes(len(USB)))
    with explorer(path) as image:
        game = next(p for p in image.partitions() if p.main)
        assert "emmc.img" in game.read_only
        with pytest.raises(Exception, match="emmc.img"):
            image.replace_file(game.index, "/home/debian/pin/ccdata/usb.so",
                               str(new))
    with open(path, "rb") as f:
        assert f.read() == before


def test_a_file_on_the_card_itself_can_be_replaced(tmp_path):
    new = tmp_path / "new.dat"
    new.write_bytes(b"PKG")
    path = card(tmp_path)
    with explorer(path) as image:
        image.replace_file(2, "/package.dat", str(new))
    with explorer(path) as image:
        assert image.preview(2, "/package.dat")[:3] == b"PKG"


def test_reopening_keeps_the_inner_image(tmp_path):
    with explorer(card(tmp_path)) as image:
        with image._reopen() as again:
            assert [p.device for p in again.partitions()] == \
                [p.device for p in image.partitions()]


def test_other_makers_images_are_not_looked_inside(tmp_path):
    with PartitionImage(card(tmp_path)) as image:
        assert len(image.partitions()) == 3


def test_a_saved_card_is_recognised_by_what_is_on_it(tmp_path):
    # the name Save card as image suggests says nothing about the game
    assert detect_game(card(tmp_path, name="Generic-16GB.img")) == \
        "cactus_canyon"
    mb = {"home/debian/emumm/mbdata/a.bmp": b"BM"}
    assert detect_game(card(tmp_path, mb, name="disk.img")) == "mb_remake"


def test_an_unrelated_image_is_not_claimed(tmp_path):
    other = {"home/debian/readme.txt": b"hello"}
    assert detect_game(card(tmp_path, other, name="debian.img")) is None
    junk = tmp_path / "junk.img"
    junk.write_bytes(b"\x01" * 5000)
    assert detect_game(str(junk)) is None


def test_a_rewritten_image_is_looked_at_again(tmp_path):
    path = card(tmp_path, {"readme.txt": b"hello"})
    assert detect_game(path) is None
    card(tmp_path)
    os.utime(path, (1, 1))
    assert detect_game(path) == "cactus_canyon"


class _Reader:
    model, size_bytes, device_path = "Generic SD Reader", 15_931_539_456, "x"
    size_gb = 15.9


def test_the_saved_file_is_one_extract_takes():
    name = default_image_name(_Reader(), "card", CGCManufacturer.card_image_ext)
    assert name.endswith(".img")
    assert default_image_name(_Reader(), "card").endswith(".raw")


@pytest.mark.parametrize("key,ext", [("cgc", ".img"), ("stern", ".raw")])
def test_the_page_offers_saving_a_card(tmp_path, key, ext):
    with web_app(tmp_path, mfr=key) as w:
        st = w.state("extract")
        assert st["read_card"] is True and st["image_ext"] == ext
        tabs = {t["ns"]: t["visible"] for t in w.state("shell")["tabs"]}
        assert tabs["partitions"] is True


def test_the_tab_opens_on_the_games_files(tmp_path):
    path = card(tmp_path)
    with web_app(tmp_path, mfr="cgc") as w:
        assert w.call("partitions.open_image", path) is True
        w.drain()
        assert w.state("partitions")["part"].startswith("emmc.img p2")
