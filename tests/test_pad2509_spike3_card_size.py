"""PAD-2509: a Stern Spike 3 card built for a bigger SD card (plugins/stern/spike3_card_size.py).

The cards here are made up: Stern's partition tables at their real places on a sparse file, LUKS2
headers with no real key in them, and (for the ones that really grow) a small ext4 encrypted under
a random key.  The real grow needs e2fsprogs and a Linux bash, and is checked by decrypting the
card again; through dm-crypt it also needs root and cryptsetup."""

import base64
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import time
from types import SimpleNamespace as NS

import pytest

from pinball_decryptor.core import ext4_grow, remote_send
from pinball_decryptor.core.pipeline_base import PipelineError
from pinball_decryptor.plugins.stern import (card_size as cs, spike3 as S3, spike3_card as C,
                                             spike3_card_size as Z, spike3_room, spike3_write as W)
from tests.conftest import sparse_image

SEG = 16 << 20
STERN = dict(p3=(1359873, 49152), ext=(1409025, 119537666), p5=(1409026, 50331648),
             ebr2=51740674, p6=(51740675, 69206016))
# the same shape in 150 MB: 64 MiB of games filesystem behind its header
FS = 64 << 20
_P6 = 131073 + 2048 + 64 + 64 + 2
SMALL = dict(p2=2048, p3=(131073 + 2048, 64), ext=(131073 + 2112, 0), p5=(131073 + 2113, 64),
             ebr2=_P6 - 1, p6=(_P6, (SEG + FS) // 512))
SMALL["ext"] = (SMALL["ext"][0], _P6 + SMALL["p6"][1] - SMALL["ext"][0])


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv(cs.ENV, raising=False)
    monkeypatch.setattr(Z, "supported", lambda: True)


def _entry(ptype, start, count):
    return b"\0\0\0\0" + bytes([ptype]) + b"\0\0\0" + struct.pack("<II", start, count)


def _luks_header(key=b"\0" * 64, size="dynamic"):
    salt = b"s" * 32
    js = {"keyslots": {}, "segments": {"0": {"type": "crypt", "offset": str(SEG), "size": size,
                                             "iv_tweak": "0", "encryption": "aes-xts-plain64",
                                             "sector_size": 512}},
          "digests": {"0": {"type": "pbkdf2", "hash": "sha256", "iterations": 1000,
                            "salt": base64.b64encode(salt).decode(),
                            "digest": base64.b64encode(hashlib.pbkdf2_hmac(
                                "sha256", key, salt, 1000, 32)).decode()}}}
    raw = bytearray(16384)
    raw[0:6] = b"LUKS\xba\xbe"
    struct.pack_into(">HQ", raw, 6, 2, 16384)
    j = json.dumps(js).encode()
    raw[4096:4096 + len(j)] = j
    return bytes(raw)


def _card(path, t=STERN, key=b"\0" * 64, fs=None, seg_size="dynamic", extra=0):
    p6_start, p6_n = t["p6"]
    end = p6_start + p6_n
    sparse_image(path, end * 512 + extra)
    ext, _n = t["ext"]
    with open(path, "r+b") as f:
        def table(lba, *entries):
            f.seek(lba * 512 + 446)
            f.write(b"".join(entries).ljust(64, b"\0") + b"\x55\xaa")
        table(0, _entry(0x0c, 1, 131072), _entry(0x83, 131073, t.get("p2", 1228800)),
              _entry(0x83, *t["p3"]), _entry(0x0f, *t["ext"]))
        table(ext, _entry(0x83, t["p5"][0] - ext, t["p5"][1]),
              _entry(0x05, t["ebr2"] - ext, end - t["ebr2"]))
        table(t["ebr2"], _entry(0x83, p6_start - t["ebr2"], p6_n))
        for lba in (131073, t["p3"][0], t["p5"][0], p6_start):
            f.seek(lba * 512)
            f.write(_luks_header(key, seg_size)[:32768 if lba == p6_start else 8])
        if fs is not None:
            f.seek(p6_start * 512 + SEG)
            f.write(fs)
    return str(path)


# ---- the tables ------------------------------------------------------------------------------

def test_the_layout_of_sterns_card_is_the_64_gb_one(tmp_path):
    with open(_card(tmp_path / "c.raw"), "rb") as f:
        lay = Z.read_layout(f)
    assert lay == Z.Layout(61924705792, 61924705792, 1409025, 119537666, 51740674, 69206017,
                           51740675, 69206016)
    assert Z.size_of(lay) == "64G"


@pytest.mark.parametrize("target,times", [("128G", 2), ("256G", 4)])
def test_only_the_three_lengths_change_and_the_card_grows(tmp_path, target, times):
    path = _card(tmp_path / "c.raw")
    with open(path, "r+b") as f:
        old = Z.read_layout(f)
        before = {p["index"]: (p["start_lba"], p["sectors"]) for p in S3.parse_partitions(f)}
        new = Z.plan(old, target)
        Z.write_tables(f, new)
        assert Z.read_layout(f) == new
        after = {p["index"]: (p["start_lba"], p["sectors"]) for p in S3.parse_partitions(f)}
        assert Z.plan(new, target) is None          # as big as asked already
    assert os.path.getsize(path) == times * 61924705792
    d = (times - 1) * 61924705792 // 512
    assert after.pop(6) == (51740675, 69206016 + d)
    assert after.pop(4) == (1409025, 119537666 + d)
    before.pop(6), before.pop(4)
    assert after == before


def test_a_card_grown_once_grows_again(tmp_path):
    path = _card(tmp_path / "c.raw")
    with open(path, "r+b") as f:
        Z.write_tables(f, Z.plan(Z.read_layout(f), "128G"))
        Z.write_tables(f, Z.plan(Z.read_layout(f), "256G"))
        assert Z.size_of(Z.read_layout(f)) == "256G"
    assert Z.offered(path) == []


def test_a_dump_of_a_bigger_sd_card_is_still_the_64_gb_layout(tmp_path):
    path = _card(tmp_path / "c.raw", extra=2 << 30)
    with open(path, "rb") as f:
        lay = Z.read_layout(f)
    assert Z.size_of(lay) == "64G" and lay.size > lay.laid_out
    assert Z.plan(lay, "128G").size == 2 * 61924705792


def test_cards_that_can_not_grow_say_why(tmp_path):
    odd = dict(STERN, ebr2=STERN["ebr2"], ext=(1409025, 119537666 - 8))
    with pytest.raises(cs.CardSizeError, match="128 GB SD card: .*do not agree"):
        Z.target_for(_card(tmp_path / "odd.raw", odd), "128G")
    with pytest.raises(cs.CardSizeError, match="can't be built for a 128 GB SD card"):
        Z.target_for(_card(tmp_path / "fixed.raw", seg_size="1048576"), "128G")
    junk = tmp_path / "junk.raw"
    junk.write_bytes(b"\0" * 4096)
    with pytest.raises(cs.CardSizeError, match="not a Stern Spike 3 card"):
        Z.target_for(str(junk), "128G")
    cut = _card(tmp_path / "cut.raw")
    os.truncate(cut, 60 * 10 ** 9)
    with pytest.raises(cs.CardSizeError, match="not a whole card"):
        Z.target_for(cut, "128G")
    assert Z.probe(str(junk)) is None


# ---- the setting, which Spike 2 has too --------------------------------------------------------

def test_a_spike2_size_is_the_originals_own_here_and_the_other_way_round(tmp_path, monkeypatch):
    path = _card(tmp_path / "c.raw")
    for size, want in (("", None), ("16G", None), ("64G", None), ("128G", "128G")):
        monkeypatch.setenv(cs.ENV, size)
        assert Z.requested() == want
        assert Z.target_for(path) == want
        if want:
            assert cs.requested() is None


def test_not_where_no_card_can_be_grown(tmp_path, monkeypatch):
    path = _card(tmp_path / "c.raw")
    monkeypatch.setattr(Z, "supported", lambda: False)
    monkeypatch.setenv(cs.ENV, "128G")
    assert Z.requested() is None and Z.offered(path) == []


def test_a_computer_without_the_tools_is_refused_before_the_copy(tmp_path, monkeypatch):
    path = _card(tmp_path / "c.raw")

    def no():
        raise cs.CardSizeError("it has no tool to grow a filesystem")
    monkeypatch.setattr(Z, "tools_here", no)
    with pytest.raises(cs.CardSizeError, match="on this computer: it has no tool"):
        Z.preflight(path, "128G")
    assert Z.preflight(path, None) is None


# ---- a build that does not fit ----------------------------------------------------------------

GB = 10 ** 9


def test_the_refusal_offers_the_smallest_size_that_fits(monkeypatch):
    monkeypatch.setattr(cs, "supported", lambda: True)          # a Mac is offered no bigger card
    room = {"64G": 20 * GB, "128G": 80 * GB, "256G": 200 * GB}
    why = Z.wont_fit(30 * GB, 20 * GB, [(30 * GB, "a.mp4")], room, current="64G")
    assert why.fits == "128G" and cs.bigger_card_offer(why) == ("64G", "128G")
    assert "Build it for a 128 GB SD card" in str(why) and "a.mp4" in str(why)
    why = Z.wont_fit(90 * GB, 80 * GB, [], room, at="128G", current="64G")
    assert why.fits == "256G" and "on a 128 GB SD card" in str(why)
    why = Z.wont_fit(300 * GB, 20 * GB, [], room, current="64G")
    assert why.fits is None and cs.bigger_card_offer(why) is None
    assert "Even a 256 GB SD card has only" in str(why)


def test_the_room_check_measures_the_size_asked_for(monkeypatch):
    from tests.test_pad2380_spike3_room import _reader
    r = _reader()
    free = spike3_room.free_bytes(r)
    big = {"64G": free, "128G": free + 10 ** 6}
    monkeypatch.setattr(Z, "room", lambda *a: ("64G", big))
    monkeypatch.setattr(Z, "target_for", lambda p, t=None: t or Z.requested())
    files = [("a", free + 5000)]
    why = spike3_room.check(r, files, original="card.raw")
    assert why.refusal.fits == "128G"
    monkeypatch.setenv(cs.ENV, "128G")
    assert spike3_room.check(r, files, original="card.raw") == ""


# ---- a Send ---------------------------------------------------------------------------------------

def _layout_of(path):
    with open(path, "rb") as f:
        return {p["index"]: (p["start_lba"], p["sectors"], p["ptype"])
                for p in S3.parse_partitions(f)}


def test_a_send_takes_a_machine_whose_games_partition_is_another_length(tmp_path):
    path = _card(tmp_path / "c.raw")
    small = _layout_of(path)
    with open(path, "r+b") as f:
        Z.write_tables(f, Z.plan(Z.read_layout(f), "128G"))
    big = _layout_of(path)
    for image, machine in ((small, big), (big, small), (big, big)):
        t = NS(platform="stern-spike3", layout=image, parts={}, raw={})
        remote_send.check_layout(t, {n: v[:2] for n, v in machine.items()})
    moved = {n: v[:2] for n, v in small.items()}
    for num, val in ((6, (small[6][0] + 8, small[6][1])), (5, (small[5][0], small[5][1] - 8))):
        with pytest.raises(remote_send.SendError):
            remote_send.check_layout(NS(platform="stern-spike3", layout=small, parts={}, raw={}),
                                     {**moved, num: val})


# ---- the build --------------------------------------------------------------------------------------

def test_a_copy_that_can_not_be_grown_is_thrown_away(tmp_path, monkeypatch):
    out = tmp_path / "out.raw"
    out.write_bytes(b"x")
    monkeypatch.setattr(Z, "target_for", lambda *a: "128G")

    def bad(*a):
        raise cs.CardSizeError("resize2fs said no")
    monkeypatch.setattr(Z, "expand_image", bad)
    with pytest.raises(PipelineError, match="resize2fs said no"):
        W._grow_card(str(out), "card.raw", None, lambda *a: None, lambda: False)
    assert not out.exists()


# ---- a real grow -------------------------------------------------------------------------------------

needs_e2fs = pytest.mark.skipif(
    not sys.platform.startswith("linux")
    or not all(shutil.which(t) for t in ("mke2fs", "debugfs", "e2fsck", "resize2fs")),
    reason="needs e2fsprogs and a Linux bash")


class _Key:
    _image_id = "test"

    def __init__(self, key):
        self.key = key

    def has_any(self):
        return True

    def master_key(self, header, role=None, part=None):
        return self.key


@pytest.fixture()
def small_card(tmp_path, monkeypatch):
    fs = tmp_path / "plain.img"
    base = ["mke2fs", "-q", "-t", "ext4", "-b", "4096", "-N", "4096"]
    if subprocess.run(base + ["-O", "^orphan_file", str(fs), str(FS // 4096)],
                      capture_output=True).returncode:
        subprocess.run(base + [str(fs), str(FS // 4096)], check=True)
    data = os.urandom(3_000_000)
    (tmp_path / "f.bin").write_bytes(data)
    subprocess.run(["debugfs", "-w", "-f", "-", str(fs)], check=True, capture_output=True, text=True,
                   input="mkdir game\nwrite %s game/f.bin\n" % (tmp_path / "f.bin"))
    key = os.urandom(64)
    ct = S3._luks_otp().aes_xts_encrypt(key, fs.read_bytes(), 0, 512)
    path = _card(tmp_path / "card.raw", SMALL, key, ct)
    own = os.path.getsize(path)
    grown = own + (400 << 20)
    monkeypatch.setattr(Z, "CARD_SIZES", dict([("64G", own), ("128G", grown), ("256G", 4 * own)]))
    return NS(path=path, ks=_Key(key), data=data, own=own, grown=grown, dir=tmp_path)


def _grow_and_check(c):
    from pinball_decryptor.plugins.stern.ext4 import Ext4Reader
    with open(c.path, "rb") as f:
        head = f.read(SMALL["p6"][0] * 512 + SEG)
        lay = Z.read_layout(f)
    with C.open_games(c.path, key_source=c.ks) as vol:
        room = Z.usable_bytes(Ext4Reader(vol, 0, vol.size),
                              Z.plan(lay, "128G").p6_count * 512, SEG)
    assert Z.expand_image(c.path, "128G", c.ks) is True
    assert os.path.getsize(c.path) == c.grown
    with open(c.path, "rb") as f:
        now = f.read(len(head))
    # nothing in front of the volume changed but the three lengths
    diff = {i // 512 for i in range(len(head)) if head[i] != now[i]} if head != now else set()
    assert diff == {0, SMALL["ext"][0], SMALL["ebr2"]}
    out = c.dir / "grown.img"
    with C.open_games(c.path, key_source=c.ks) as vol:
        assert vol.size == FS + (400 << 20)
        with open(out, "wb") as o:
            for _ in range(0, vol.size, 1 << 24):
                o.write(vol.read(1 << 24))
        vol.seek(0)
        r = Ext4Reader(vol, 0, vol.size)
        have = Z.usable_bytes(r)
    chk = subprocess.run(["e2fsck", "-fn", str(out)], capture_output=True, text=True)
    assert chk.returncode == 0, chk.stdout + chk.stderr
    got = subprocess.run(["debugfs", "-R", "cat game/f.bin", str(out)], capture_output=True).stdout
    assert got == c.data
    # what the refusal promised was there, and not much more
    assert room <= have <= room + (32 << 20)
    assert Z.expand_image(c.path, "128G", c.ks) is False


@needs_e2fs
def test_a_card_grows_through_the_apps_own_encryption(small_card, monkeypatch):
    monkeypatch.setenv("PAD_LUKS_USERSPACE", "1")
    Z.tools_here()
    _grow_and_check(small_card)


@needs_e2fs
@pytest.mark.skipif(not (sys.platform.startswith("linux") and os.geteuid() == 0
                         and shutil.which("cryptsetup") and shutil.which("losetup")),
                    reason="needs root and cryptsetup")
def test_a_card_grows_through_dm_crypt(small_card, monkeypatch):
    monkeypatch.setattr(ext4_grow, "uses_debugfs", lambda platform=None: False)
    monkeypatch.setenv("PAD_LUKS_USERSPACE", "0")
    _grow_and_check(small_card)


@needs_e2fs
def test_a_grow_that_is_cancelled_says_so(small_card):
    with pytest.raises(Z.Cancelled):
        Z.expand_image(small_card.path, "128G", small_card.ks, cancel=lambda: True)


# ------------------------------------------------ a big delivery: the copy, flushed as it goes

def _copy_script(tmp_path, jobs, fails):
    """Run the copies' script over a plain folder, with a ``sync`` that fails *fails* times and
    spoils what was copied, as a refused write does."""
    from pinball_decryptor.core import ext4_grow
    card = tmp_path / "card"
    (card / "g").mkdir(parents=True)
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "sync").write_text(
        '#!/bin/bash\nn=$(cat "%s/n" 2>/dev/null || echo 0); echo $((n+1)) > "%s/n"\n'
        '[ $n -ge %d ] && exit 0\nfor f in "%s"/g/*; do echo spoilt > "$f"; done\nexit 1\n'
        % (tmp_path, tmp_path, fails, card), newline="\n")
    (bin_ / "sleep").write_text("#!/bin/bash\n", newline="\n")
    for f in bin_.iterdir():
        f.chmod(0o755)
    script = "\n".join(["set -e", "MP=%s" % card] + ext4_grow._job_lines(jobs))
    env = dict(os.environ, PATH="%s:%s" % (bin_, os.environ["PATH"]))
    r = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True)
    return r, card, int((tmp_path / "n").read_text())


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the script runs in Linux")
@pytest.mark.parametrize("fails, ok, flushes", [(0, True, 1), (1, True, 2), (2, True, 3), (3, False, 3)])
def test_a_refused_write_is_copied_again(tmp_path, fails, ok, flushes):
    jobs = []
    for n in ("a b", "cd"):
        (tmp_path / n).write_bytes(n.encode() * 1000)
        jobs.append(("g/" + n, str(tmp_path / n)))
    r, card, n = _copy_script(tmp_path, jobs, fails)
    assert (r.returncode == 0, "PAD_GROW_DONE" in r.stdout, n) == (ok, ok, flushes), r.stderr
    assert r.stdout.count("PAD_GROW_AGAIN 2") == min(fails, 2)
    if ok:
        for rel, src in jobs:
            assert (card / rel).read_bytes() == open(src, "rb").read()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the script runs in Linux")
def test_a_big_delivery_is_flushed_as_it_goes(tmp_path, monkeypatch):
    from pinball_decryptor.core import ext4_grow
    monkeypatch.setattr(ext4_grow, "LAND_BYTES", 1000)
    jobs = []
    for i in range(4):
        (tmp_path / str(i)).write_bytes(b"x" * 600)
        jobs.append(("g/%d" % i, str(tmp_path / str(i))))
    r, _card, n = _copy_script(tmp_path, jobs, 0)
    assert r.returncode == 0 and n == 3             # after two, after four, and the last word


def test_a_big_delivery_has_the_time_it_needs(monkeypatch):
    from pinball_decryptor.core import ext4_grow
    monkeypatch.setattr(ext4_grow.os.path, "getsize", lambda p: int(p))
    assert ext4_grow._copy_timeout(1800, [("g/a", "3000000")]) == 1800
    assert ext4_grow._copy_timeout(1800, [("g/a", "150000000000"), ("g/b", "45000000000")]) > 6 * 3600


@pytest.mark.skipif(not sys.platform.startswith("linux") or os.geteuid() != 0
                    or not shutil.which("dmsetup"), reason="needs root and device-mapper")
def test_a_mapping_in_use_goes_when_its_last_user_lets_go(tmp_path):
    from pinball_decryptor.core import dmcrypt
    img = tmp_path / "img"
    img.write_bytes(bytes(1 << 20))
    loop = subprocess.run(["losetup", "--find", "--show", str(img)], check=True,
                          capture_output=True, text=True).stdout.strip()
    name = "pad_t2509_%d" % os.getpid()

    def there():
        return subprocess.run(["dmsetup", "info", name], capture_output=True).returncode == 0
    try:
        node = dmcrypt.open_crypt(name, loop, 0, 2048, bytes(range(64)))
        with open(node, "rb"):
            assert dmcrypt.close_crypt(name, wait=0) is False and there()
            assert dmcrypt.close_crypt(name, wait=0, defer=True) is False and there()
        for _ in range(40):
            if not there():
                break
            time.sleep(0.05)
        assert not there()
    finally:
        subprocess.run(["dmsetup", "remove", name], capture_output=True)
        subprocess.run(["losetup", "-d", loop], capture_output=True)
