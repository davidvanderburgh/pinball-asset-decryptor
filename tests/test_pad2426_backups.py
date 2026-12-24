"""PAD-2426: browsing the partitions of every maker's images: the ISO walker,
the partclone view, GPT / bare filesystems, and the Clonezilla backups."""

import gzip
import io
import os
import random
import threading
import zipfile

import pytest

from tests import _backup_fake as fake
from pinball_decryptor.core import clonezilla_image, iso9660
from pinball_decryptor.core.clonezilla_image import (BackupCancelled, BackupError,
                                                 BackupImage)
from pinball_decryptor.core.partclone import (PartcloneError, PartcloneImage,
                                              PartcloneView, open_stream)
from pinball_decryptor.core.partition_image import PartitionImage

IMG = "/home/partimag/img/"


@pytest.fixture(scope="module")
def ext4():
    return fake.mini_ext4()


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PAYLOAD_DIR", str(tmp_path / "cache" / "payloads"))
    yield tmp_path / "cache" / "partitions"
    assert not clonezilla_image._cache, "an unpacked partition was left behind"


def _write(tmp_path, name, data):
    p = tmp_path / name
    p.write_bytes(data)
    return str(p)


# ---- the ISO walker -----------------------------------------------------------

def test_iso_lists_names_sizes_and_extents():
    big = bytes(range(256)) * 40
    data = fake.iso({"/a.txt": b"one", "/home/x/Mixed-Case.gz.aa": big}, extent=4096)
    f = io.BytesIO(data)
    files = {e.path: e for e in iso9660.list_files(f)}
    assert set(files) == {"/a.txt", "/home/x/Mixed-Case.gz.aa"}
    e = files["/home/x/Mixed-Case.gz.aa"]
    assert e.size == len(big) and len(e.segments) == 3
    assert io.BufferedReader(iso9660.SegmentReader(f, e.segments)).read() == big


def test_iso_name_continued_elsewhere():
    f = io.BytesIO(fake.iso({"/dir/a-rather-long-name.img": b"x"}, long_names=True))
    assert [e.path for e in iso9660.list_files(f)] == ["/dir/a-rather-long-name.img"]


def test_iso_folder_loop_ends():
    data = bytearray(fake.iso({"/d/f": b"x"}))
    # point folder "d" (its record in the root) back at the root itself
    at = data.index(b"D000") - 33
    data[at + 2:at + 6] = (20).to_bytes(4, "little")
    assert iso9660.list_files(io.BytesIO(bytes(data))) == []


def test_damaged_isos_never_hang_or_crash():
    good = fake.iso({"/home/x/file-%d.gz" % i: b"abc" * 900 for i in range(6)},
                    long_names=True)
    rnd = random.Random(2426)
    for _ in range(300):
        bad = bytearray(good)
        for _ in range(12):
            bad[rnd.randrange(16 * 2048, len(bad))] = rnd.randrange(256)
        try:
            iso9660.list_files(io.BytesIO(bytes(bad[:rnd.randrange(34000, len(bad))])))
        except iso9660.IsoError:
            pass


# ---- partclone read in place ----------------------------------------------------

@pytest.mark.parametrize("bpc,csize", [(7, 4), (1, 4), (0, 0), (256, 4), ("v1", 4)])
def test_view_equals_restore(ext4, bpc, csize):
    pc = (fake.partclone_v1(ext4) if bpc == "v1"
          else fake.partclone(ext4, bpc=bpc or 10 ** 9, csize=csize))
    if not bpc:
        pc = bytearray(pc)
        pc[100:104] = bytes(4)
        pc = bytes(pc)
    s = io.BytesIO(pc)
    out = io.BytesIO()
    PartcloneImage.from_stream(s).restore(s, out)
    want = out.getvalue().ljust(len(ext4), b"\0")   # BytesIO.truncate never grows
    assert want == ext4
    view = PartcloneView(io.BytesIO(pc))
    assert view.read() == want
    rnd = random.Random(1)
    for _ in range(400):
        off, n = rnd.randrange(len(want)), rnd.randrange(1, 20000)
        view.seek(off)
        assert view.read(n) == want[off:off + n]


def test_damaged_stream_says_so(ext4):
    gz = gzip.compress(ext4)
    with pytest.raises(PartcloneError):
        s = open_stream(io.BytesIO(gz[:len(gz) // 2]))
        while s.read(1 << 16):
            pass


# ---- disk images ----------------------------------------------------------------

def test_gpt_and_bare_images(tmp_path, ext4):
    disk = fake.gpt([("boot", 64, b"\0" * 4096), ("root", 128, ext4)])
    with PartitionImage(_write(tmp_path, "g.img", disk)) as img:
        a, b = img.partitions()
        assert (a.device, a.browsable) == ("sda1", False)
        assert b.label == "root, Linux (ext4)" and b.browsable
        assert {e.name for e in img.list_dir(1, "/")} >= {"game", "etc"}
    with PartitionImage(_write(tmp_path, "bare.iso", ext4)) as img:
        only, = img.partitions()
        assert only.browsable and only.size == len(ext4)
        assert {e.name for e in img.list_dir(0, "/")} >= {"game", "etc"}


def test_a_read_only_image_refuses_a_replace(tmp_path, ext4):
    path = _write(tmp_path, "g.img", fake.mbr([(0x83, 64, ext4)]))
    new = _write(tmp_path, "new", b"PINBALL\n")
    with PartitionImage(path, read_only="Not here.") as img:
        with pytest.raises(ValueError, match="Not here"):
            img.replace_file(0, "/etc/hostname", new)
    with PartitionImage(path) as img:
        assert img.replace_file(0, "/etc/hostname", new)[1] is False
    with PartitionImage(path) as img:
        out = str(tmp_path / "out")
        img.extract_file(0, "/etc/hostname", out)
        assert open(out, "rb").read() == b"PINBALL\n"


# ---- backups --------------------------------------------------------------------

def _backup_files(ext4, how):
    import zstandard
    pc = fake.partclone(ext4)
    fat = bytearray(4096)
    fat[82:87] = b"FAT32"
    files = {IMG + "sda1.vfat-ptcl-img.gz.aa": gzip.compress(bytes(fat)),
             IMG + "sda-pt.sf": b"label: dos", IMG + "sda-mbr": b"x" * 512,
             "/live/filesystem.squashfs": b"hsqs"}
    if how == "split gz":
        for ext, part in fake.split(gzip.compress(pc), 3):
            files[IMG + "sda3.ext4-ptcl-img.gz" + ext] = part
    elif how == "zst":
        files[IMG + "sda3.ext4-ptcl-img.zst"] = zstandard.compress(pc)
    elif how == "raw gz":
        files[IMG + "sda3.dd-ptcl-img.gz"] = gzip.compress(ext4)
    elif how == "raw split":
        for ext, part in fake.split(ext4, 2):
            files[IMG + "sda3.dd-img" + ext] = part
    return files


def _pack(tmp_path, files, kind):
    if kind == "iso":
        return _write(tmp_path, "b.iso", fake.iso(files))
    p = str(tmp_path / "b.zip")
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED if kind == "deflated"
                         else zipfile.ZIP_STORED) as z:
        for n, d in files.items():
            z.writestr("base" + n, d)
    return p


@pytest.mark.parametrize("kind", ["iso", "stored", "deflated"])
@pytest.mark.parametrize("how", ["split gz", "zst", "raw gz", "raw split"])
def test_browse_a_backup(tmp_path, cache, ext4, how, kind):
    files = _backup_files(ext4, how)
    path = _pack(tmp_path, files, kind)
    with BackupImage(path) as img:
        boot, root = img.partitions()
        assert (boot.device, boot.kind, boot.browsable) == ("sda1", "fat", False)
        assert (root.device, root.browsable, root.size) == ("sda3", True, len(ext4))
        assert root.read_only
        assert not cache.exists(), "listing must not unpack anything"
        assert not img.ready(root.index)
        seen = []
        img.prepare(root.index, progress=lambda a, b: seen.append((a, b)))
        assert img.ready(root.index) and seen[-1][0] == seen[-1][1]
        assert {e.name for e in img.list_dir(root.index, "/")} >= {"game", "etc"}
        out = str(tmp_path / "big")
        img.extract_file(root.index, "/game/big.bin", out)
        assert open(out, "rb").read() == fake.BIG
        with pytest.raises(ValueError):
            img.replace_file(root.index, "/game/big.bin", out)
        # a second open image (Extract's) shares the unpacked file
        with BackupImage(path) as other:
            assert other.ready(root.index)
            other.extract_tree(root.index, "/game", str(tmp_path / "tree"))
        assert (tmp_path / "tree" / "game" / "text" / "readme.txt").exists()
        assert len(list(cache.rglob("*.img"))) == 1
    assert not list(cache.rglob("*.img")), "deleted on close"


def test_backup_inside_a_disk_image(tmp_path, monkeypatch, ext4):
    """Dutch Pinball's stick: the backup sits in the stick's own ext4."""
    import zstandard
    z = zstandard.compress(fake.partclone(ext4))
    path = _write(tmp_path, "stick.img", fake.mbr([(0x0C, 64, bytes(4096)),
                                                   (0x83, 128, ext4)]))

    class Files:
        def __init__(self, *a):
            pass

        def names(self):
            return [("/pinball-image/sda2.ext4-ptcl-img.zst", len(z))]

        def session(self):
            f = io.BytesIO(z)
            return f, lambda name: io.BytesIO(z)

    monkeypatch.setattr(clonezilla_image, "_ExtFiles", Files)
    with BackupImage(path) as img:
        parts = img.partitions()
        assert [p.device for p in parts] == ["Image partition 1", "Image partition 2", "sda2"]
        assert {e.name for e in img.list_dir(1, "/")} >= {"game"}
        assert {e.name for e in img.list_dir(parts[2].index, "/")} >= {"game"}


def test_cancel_and_a_full_drive_leave_nothing(tmp_path, cache, monkeypatch, ext4):
    path = _pack(tmp_path, _backup_files(ext4, "split gz"), "stored")
    with BackupImage(path) as img:
        with pytest.raises(BackupCancelled):
            img.prepare(1, cancel=lambda: True)
        assert not list(cache.rglob("*.img")) and not img.ready(1)

        class Tight:
            free = 1000
        monkeypatch.setattr(clonezilla_image.shutil, "disk_usage", lambda p: Tight)
        with pytest.raises(BackupError, match="free"):
            img.prepare(1)
        monkeypatch.undo()


def test_a_cut_short_backup_says_so(tmp_path, cache, ext4):
    files = _backup_files(ext4, "split gz")
    del files[IMG + "sda3.ext4-ptcl-img.gz.ac"]
    with BackupImage(_pack(tmp_path, files, "stored")) as img:
        with pytest.raises(BackupError, match="cut short"):
            img.prepare(1)
        assert not list(cache.rglob("*.img"))


def test_two_threads_unpack_once(tmp_path, cache, monkeypatch, ext4):
    path = _pack(tmp_path, _backup_files(ext4, "split gz"), "stored")
    calls, real = [], clonezilla_image._unpack
    monkeypatch.setattr(clonezilla_image, "_unpack",
                        lambda *a: calls.append(1) or real(*a))
    with BackupImage(path) as a, BackupImage(path) as b:
        ts = [threading.Thread(target=i.prepare, args=(1,)) for i in (a, b, a)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert a.list_dir(1, "/") and b.list_dir(1, "/") and len(calls) == 1


def test_leftovers_of_a_dead_run_are_cleared(cache):
    dead = cache / "999999999-5"
    dead.mkdir(parents=True)
    (dead / "sda3-0.img").write_bytes(b"x")
    mine = cache / os.path.basename(clonezilla_image._own_dir())
    mine.mkdir()
    (cache / "notes").mkdir()
    assert clonezilla_image.clear_leftovers() == 1
    assert not dead.exists() and mine.exists() and (cache / "notes").exists()
