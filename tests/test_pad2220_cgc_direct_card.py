"""PAD-2220: Cactus Canyon 1.1.7 (Lyman Sheats' code) failed to extract with a
raw "wc: emmc.img: No such file" traceback.

The card is not CGC's installer. It boots the game straight from its own
partition (sector 65537, 2 GiB), so there is no emmc.img to dump. The CGC
pipelines took the highest Linux partition as the installer's data partition
on trust. Now :func:`formats.find_card_layout` reads what each partition holds
and Extract and Write handle both kinds.

The same card also took twelve minutes to copy: an offset on an odd sector
meant 512-byte dd blocks. :func:`pipeline._dd_stream` copies it in 1 MiB
blocks through one open input and output.
"""

import os
import random
import shlex
import struct

import pytest

from pinball_decryptor.plugins.cgc import formats as F
from pinball_decryptor.plugins.cgc import pipeline as P
from pinball_decryptor.plugins.stern import ext4 as ext4mod

from tests.test_cgc_mac_portable import (_HAVE, _apply_dd, _disk, _ext4, _extract,
                                   _mbr, _run)


# --- the layout probe, on a fake ext4 reader ---------------------------------

class _TreeReader:
    """An Ext4Reader stand-in over ``{path: ...}``: inode numbers are indexes."""

    def __init__(self, paths):
        self.names = {2: "/"}
        for p in paths:
            parts = p.strip("/").split("/")
            for i in range(1, len(parts) + 1):
                sub = "/" + "/".join(parts[:i])
                if sub not in self.names.values():
                    self.names[len(self.names) + 2] = sub

    def read_inode(self, ino):
        return {"ino": ino, "size": 3 << 30, "mode": 0x8000}

    def _iter_dir(self, node):
        me = self.names[node["ino"]].rstrip("/")
        for ino, path in self.names.items():
            if path != "/" and path.rsplit("/", 1)[0] == me:
                yield path.rsplit("/", 1)[1], ino, 1


def _card(tmp_path, monkeypatch, trees, name="cactus_canyon_1.1.7.img"):
    """A card whose Linux partitions (in MBR order) hold *trees*."""
    starts = [65537 + 5000 * i for i in range(len(trees))]
    img = tmp_path / name
    img.write_bytes(_mbr([(0x0E, 1, 65536)]
                         + [(0x83, s, 4000) for s in starts]))
    by_off = {s * 512: t for s, t in zip(starts, trees)}

    def reader(f, off, size):
        tree = by_off[off]
        if tree is None:
            raise ext4mod.Ext4Error("unsupported feature")
        return _TreeReader(tree)
    monkeypatch.setattr(ext4mod, "Ext4Reader", reader)
    return img, starts


def test_a_direct_game_card_is_found_by_its_game_folder(tmp_path, monkeypatch):
    img, starts = _card(tmp_path, monkeypatch, [
        ["/boot/uEnv.txt", "/home/debian/pin/ccdata/usb.so",
         "/home/debian/pin/pin"]])
    got = F.find_card_layout(str(img), "cactus_canyon")
    assert got["kind"] == "direct"
    assert got["part"]["start_lba"] == starts[0]
    lay = P._card_layout(str(img), "cactus_canyon")
    assert lay["game_path"] == "/home/debian/pin/ccdata"


def test_an_installer_is_still_found_by_its_emmc_img(tmp_path, monkeypatch):
    img, starts = _card(tmp_path, monkeypatch, [
        ["/opt/pinstall/pinstall"], ["/emmc.img", "/lost+found"]])
    got = F.find_card_layout(str(img), "cactus_canyon")
    assert got == {"kind": "installer",
                   "part": F.find_data_partition(str(img)),
                   "emmc_path": "/emmc.img"}
    assert got["part"]["start_lba"] == starts[1]


def test_a_card_that_is_neither_says_what_its_partitions_hold(
        tmp_path, monkeypatch):
    img, _ = _card(tmp_path, monkeypatch, [["/etc/fstab", "/usr/bin/x"]])
    with pytest.raises(P.PipelineError) as ei:
        P._card_layout(str(img), "cactus_canyon")
    msg = str(ei.value)
    assert "isn't a CGC installer card or a CGC game card" in msg
    assert "Partition 2 (0.00 GiB at sector 65537) holds etc, usr." in msg
    assert "/home/debian/pin/ccdata" in msg


def test_an_unreadable_partition_keeps_the_old_installer_rule(
        tmp_path, monkeypatch):
    img, starts = _card(tmp_path, monkeypatch, [["/x"], None])
    assert F.find_card_layout(str(img)) == {"kind": "unknown"}
    lay = P._card_layout(str(img), "cactus_canyon")
    assert lay["kind"] == "installer"
    assert lay["part"]["start_lba"] == max(starts)


def test_not_an_mbr_image_is_unknown(tmp_path):
    img = tmp_path / "x.img"
    img.write_bytes(b"\0" * 1024)
    assert F.find_card_layout(str(img)) == {"kind": "unknown"}


# --- the finished-output check of a direct card ------------------------------

def _verify_direct(tmp_path, monkeypatch, tree, armed=False):
    img, starts = _card(tmp_path, monkeypatch, [tree])
    if armed:
        with open(img, "r+b") as f:
            f.seek(starts[0] * 512 + 1024)
            sb = bytearray(1024)
            sb[0x38:0x3A] = b"\x53\xEF"
            sb[0x60:0x64] = struct.pack("<I", 0x0004)
            f.write(sb)
    wp = P.WritePipeline.__new__(P.WritePipeline)
    wp.output_img = str(img)
    wp.original_img = str(img)
    wp._log = lambda *a, **k: None
    wp._layout = P._card_layout(str(img), "cactus_canyon")
    wp._verify_output_payload(expect_clean_journal=True)


def test_direct_output_with_the_game_passes(tmp_path, monkeypatch):
    _verify_direct(tmp_path, monkeypatch, ["/home/debian/pin/ccdata/usb.so"])


def test_direct_output_with_an_armed_journal_is_refused(tmp_path, monkeypatch):
    with pytest.raises(P.PipelineError) as ei:
        _verify_direct(tmp_path, monkeypatch,
                       ["/home/debian/pin/ccdata/usb.so"], armed=True)
    assert "armed ext4 journal" in str(ei.value)


# --- the streamed copy at odd offsets ----------------------------------------

def _apply_stream(cmd, files):
    """Run a :func:`_dd_stream` command against in-memory files: one shared
    input and output position, each dd going on from the last."""
    inner, redir = cmd[2:].split(" ) < ", 1)
    src_name, dst_name = (shlex.split(x)[0] for x in redir.split(" 1<> "))
    src = files[src_name]
    dst = files.setdefault(dst_name, bytearray())
    ipos = opos = 0
    for one in inner.split(" && "):
        toks = shlex.split(one)
        assert toks[0] == "dd", one
        ops = dict(t.split("=", 1) for t in toks[1:])
        assert set(ops) <= {"bs", "ibs", "obs", "skip", "seek", "count",
                            "conv"}, f"non-POSIX dd operand in {one}"
        # uutils dd (Ubuntu 26.04) truncates its stdout where it stops
        # without this, cutting off the rest of the card (PAD-2236).
        assert ops.get("conv") == "notrunc", f"{one} can cut the card short"
        ib = int(ops.get("ibs", ops.get("bs")))
        ob = int(ops.get("obs", ops.get("bs")))
        ipos += int(ops.get("skip", 0)) * ib
        opos += int(ops.get("seek", 0)) * ob
        n = int(ops["count"]) * ib
        chunk = src[ipos:ipos + n]
        assert len(chunk) == n, "read past the source"
        if len(dst) < opos:
            dst.extend(b"\0" * (opos - len(dst)))
        dst[opos:opos + n] = chunk
        ipos += n
        opos += n


@pytest.mark.parametrize("start,size,seek", [
    (65537 * 512, 5 * 2 ** 20 + 3 * 512, 0),     # the 1.1.7 game partition
    (0, 5 * 2 ** 20 + 512, 65537 * 512),         # and written back
    (2055 * 512, 3 * 2 ** 20, 77 * 512),         # odd at both ends
    (2 ** 20, 4 * 2 ** 20, 513 * 512),           # aligned in, odd out
    (512, 2 * 2 ** 20, 0),                       # just 2 MiB
])
def test_odd_sector_copies_are_exact_and_in_big_blocks(start, size, seek):
    cmd = P._dd_range("a", "b", start, size, seek)
    assert cmd.startswith("( "), cmd
    assert f"bs={1 << 20} " in cmd
    rnd = random.Random(start ^ size ^ seek)
    src = bytearray(rnd.getrandbits(8) for _ in range(start + size + 4096))
    dst = bytearray(rnd.getrandbits(8) for _ in range(seek + size + 4096))
    files = {"a": src, "b": bytearray(dst)}
    _apply_stream(cmd, files)
    want = bytearray(dst)
    want[seek:seek + size] = src[start:start + size]
    assert files["b"] == want


def test_the_real_card_size_moves_in_whole_mib():
    cmd = P._dd_range("/mnt/d/cc 117.img", "/var/tmp/s/inner.img",
                      65537 * 512, 4194304 * 512)
    parts = cmd[2:].split(" ) < ")[0].split(" && ")
    assert len(parts) == 3
    assert parts[1] == f"dd bs={1 << 20} count=2047 conv=notrunc"
    assert "< '/mnt/d/cc 117.img' 1<> /var/tmp/s/inner.img" in cmd


def test_aligned_and_small_copies_keep_the_plain_form():
    assert not P._dd_range("a", "b", 2048 * 512, 9437180 * 512).startswith("(")
    assert not P._dd_range("a", "b", 2055 * 512, 1000 * 512).startswith("(")


# --- a real direct card, through Extract, Write and Extract again ------------

def _build_direct_card(tmp, assets):
    """A miniature card that boots the game from P2 (odd sector, odd size),
    with no installer and no emmc.img. Attack From Mars, as the remake's
    extract has no decoders to feed; the layout code is the same for all."""
    root = tmp / "game_root" / "home" / "debian" / "emumm"
    for rel, data in assets.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    (tmp / "game_root" / "boot").mkdir()
    (tmp / "game_root" / "boot" / "uEnv.txt").write_bytes(b"x=1\n")
    sectors = 16387
    _ext4(tmp / "game.raw", sectors * 512, tmp / "game_root")
    img = tmp / "in put" / "AttackFromMars direct card.img"
    img.parent.mkdir()
    _disk(img, [(0x0E, 1, None, 4000), (0x83, 4001, tmp / "game.raw",
                                         sectors)])
    return img


@pytest.mark.skipif(not _HAVE, reason="needs e2fsprogs (mke2fs, debugfs) and "
                                      "xxd on a Linux or Mac host")
def test_direct_card_round_trip(tmp_path, monkeypatch):
    rnd = random.Random(2220)
    assets = {
        "afmdata/one.bin": bytes(rnd.getrandbits(8) for _ in range(70001)),
        "afmdata/two.bin": bytes(rnd.getrandbits(8) for _ in range(5000)),
    }
    img = _build_direct_card(tmp_path, assets)
    assert F.find_card_layout(str(img), "afm_remake")["kind"] == "direct"
    out = tmp_path / "out dir"
    _extract(img, out)
    for rel, data in assets.items():
        assert (out / rel).read_bytes() == data, rel

    new = bytes(rnd.getrandbits(8) for _ in range(91234))
    (out / "afmdata" / "two.bin").write_bytes(new)
    built = tmp_path / "built" / "AttackFromMars direct card.img"
    _run(P.WritePipeline(str(img), str(out), str(built), lambda *a, **k: None,
                         lambda *a, **k: None, lambda *a, **k: None, None))
    again = tmp_path / "again"
    _extract(built, again)
    assert (again / "afmdata" / "two.bin").read_bytes() == new
    assert (again / "afmdata" / "one.bin").read_bytes() == assets["afmdata/one.bin"]
    a, b = img.read_bytes(), built.read_bytes()
    assert len(a) == len(b) and a[:4001 * 512] == b[:4001 * 512]
