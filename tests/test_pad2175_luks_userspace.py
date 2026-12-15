"""PAD-2175: files changed on an encrypted (Stern Spike 3) card without dm-crypt.

A Mac has no dm-crypt (and a Linux desktop app no root to map one), so there the app
opens the card's games volume itself: the metadata blocks are decrypted into a sparse
copy, debugfs and e2fsck change the copy with undo files, and the blocks those name are
encrypted back onto the card through the volume's own key.  These tests build a small
ext4 at an offset, encrypt it under a random key (no Stern files, no keys), and check
what comes back by decrypting the card again.  The round trips need e2fsprogs and a
Linux bash; the dm-crypt comparison also needs root and cryptsetup.  A real card's
volume is checked against cryptsetup where one is on this machine (David's rig).
"""
import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys

import pytest

from pinball_decryptor.core import ext4_grow
from pinball_decryptor.plugins.stern import mode_write as MW
from pinball_decryptor.plugins.stern import spike3 as S3
from pinball_decryptor.plugins.stern import spike3_card as C
from pinball_decryptor.plugins.stern import spike3_modes as S3M

OFF = 3 << 20                 # where the partition starts in the card
SEG = 16 << 20                # the LUKS2 data segment's offset in the partition
EPOCH = "1700000000"

needs_e2fs = pytest.mark.skipif(
    sys.platform == "win32" or not all(shutil.which(t) for t in ("mke2fs", "debugfs", "e2fsck")),
    reason="needs e2fsprogs and a Linux bash")


@pytest.fixture(autouse=True)
def _userspace(monkeypatch):
    monkeypatch.setenv("PAD_LUKS_USERSPACE", "1")


def _debugfs(ref, cmds, write=True):
    r = subprocess.run(["debugfs"] + (["-w"] if write else []) + ["-f", "-", ref],
                       input="\n".join(cmds) + "\n", capture_output=True, text=True,
                       env=dict(os.environ, E2FSPROGS_FAKE_TIME=EPOCH))
    assert r.returncode == 0, r.stderr
    return r.stdout


def _card(tmp_path, link="pokemon_le/game"):
    """A 64 MiB ext4 (4 KiB blocks), a Spike 3 games tree on it, encrypted under a random
    key at SEG of a partition at OFF.  Returns (card path, vol)."""
    fs = tmp_path / "plain.img"
    env = dict(os.environ, E2FSPROGS_FAKE_TIME=EPOCH)
    cmd = ["mke2fs", "-q", "-t", "ext4", "-b", "4096", "-N", "4096"]
    if subprocess.run(cmd + ["-O", "^orphan_file", str(fs), "16384"], env=env,
                      capture_output=True).returncode:
        subprocess.run(cmd + [str(fs), "16384"], check=True, env=env)
    src = tmp_path / "src"
    src.mkdir()
    (src / "game").write_bytes(b"\x7fELF\x02" + os.urandom(300000))
    (src / "conagent").write_bytes(b"agent")
    _debugfs(str(fs), ["mkdir pokemon_le", "write %s pokemon_le/game" % (src / "game"),
                       "write %s pokemon_le/conagent" % (src / "conagent"),
                       "symlink game %s" % link, "symlink conagent pokemon_le/conagent"])
    key = os.urandom(64)
    plain = fs.read_bytes()
    ct = S3._luks_otp().aes_xts_encrypt(key, plain, 0, 512)
    card = tmp_path / "card.raw"
    with open(card, "wb") as f:
        f.truncate(OFF + SEG)
        f.seek(OFF + SEG)
        f.write(ct)
        f.write(b"\0" * (1 << 20))
    vol = {"key": key, "offset": SEG, "sector_size": 512, "cipher": "aes-xts-plain64",
           "part_offset": OFF, "part_size": SEG + len(plain)}
    return card, vol


def _luks(vol):
    return {k: vol[k] for k in ("key", "offset", "sector_size", "cipher")}


def _plain(tmp_path, card, vol, name="out.img"):
    """The card's games volume decrypted to a file (and e2fsck -fn clean)."""
    v = C.GamesVolume.from_luks(open(card, "rb"), vol["part_offset"], _luks(vol), vol["part_size"])
    out = tmp_path / name
    with v:
        v.seek(0)
        out.write_bytes(v.read(v.size))
    r = subprocess.run(["e2fsck", "-fn", str(out)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    return str(out)


def _stat(img, path):
    return _debugfs(img, ['stat "%s"' % path], write=False)


def _cat(img, path):
    r = subprocess.run(["debugfs", "-R", 'cat "%s"' % path, img], capture_output=True)
    return r.stdout


class _Plan:
    names = ["BLAST"]

    def __init__(self, files):
        self._files = files

    def files(self):
        return self._files


def _mode_files(tmp_path, big=False):
    d = tmp_path / "modes"
    d.mkdir(exist_ok=True)
    (d / "mode.so").write_bytes(b"\x7fELF" + os.urandom(150000 if big else 3000))
    (d / "game.port").write_text("port")
    return [("mode.so", str(d / "mode.so"), 0o755), ("game.port", str(d / "game.port"), 0o644)]


# ---- with no tools behind them -------------------------------------------------------------

def test_the_app_route_is_where_dm_crypt_is_not(monkeypatch):
    monkeypatch.delenv("PAD_LUKS_USERSPACE")
    assert ext4_grow.luks_userspace("darwin") and ext4_grow.luks_userspace("linux")
    assert not ext4_grow.luks_userspace("win32")
    monkeypatch.setenv("PAD_LUKS_USERSPACE", "1")
    assert ext4_grow.luks_userspace("win32")
    monkeypatch.setenv("PAD_LUKS_USERSPACE", "0")
    assert not ext4_grow.luks_userspace("darwin")


def test_a_view_over_the_key_alone_reads_and_writes_the_volume():
    key = os.urandom(64)
    plain = os.urandom(64 * 512)
    otp = S3._luks_otp()
    disk = bytearray(OFF + 8192) + bytearray(otp.aes_xts_encrypt(key, plain, 0, 512))
    f = io.BytesIO(bytes(disk))
    v = C.GamesVolume.from_luks(f, OFF, {"key": key, "offset": 8192}, 8192 + len(plain),
                                writable=True)
    assert v.size == len(plain)
    v.seek(0)
    assert v.read(v.size) == plain
    v.seek(1000)
    v.write(b"PAD-2175" * 100)
    want = plain[:1000] + b"PAD-2175" * 100 + plain[1800:]
    assert otp.aes_xts_decrypt(key, f.getvalue()[OFF + 8192:], 0, 512) == want
    assert f.getvalue()[:OFF + 8192] == bytes(disk[:OFF + 8192])


def test_another_cipher_is_refused():
    with pytest.raises(NotImplementedError):
        C.GamesVolume.from_luks(io.BytesIO(), 0, {"key": b"k" * 64, "cipher": "aes-cbc"}, 1)


def test_a_mode_file_name_debugfs_cannot_quote_is_refused():
    with pytest.raises(MW.ModeWriteError):
        S3M._dq('a"b')


def test_the_mode_steps_reach_the_app_route_off_dm_crypt(monkeypatch):
    got = {}

    def run(card, off, plan, luks, size, log=None, timeout=900):
        got["plan"] = plan
        return "PAD_MODE_FILE mode.so\nPAD_MODE_OK pokemon_le/game\n"
    monkeypatch.setattr(ext4_grow, "run_on_luks_debugfs", run)
    monkeypatch.setattr(ext4_grow, "run_on_luks", lambda *a, **k: pytest.fail("dm-crypt"))
    vol = {"key": b"k" * 64, "offset": SEG, "sector_size": 512, "cipher": "aes-xts-plain64",
           "part_offset": OFF, "part_size": 1 << 30}
    assert S3M.install("card.raw", vol, _Plan([("mode.so", "/so", 0o755)])) == 1
    S3M.remove("card.raw", vol)
    assert got["plan"] is S3M.remove_plan


# ---- the round trips -----------------------------------------------------------------------

@needs_e2fs
def test_install_reinstall_and_remove_on_an_encrypted_card(tmp_path):
    card, vol = _card(tmp_path)
    before = _plain(tmp_path, card, vol, "before.img")
    files = _mode_files(tmp_path)
    assert S3M.install(str(card), vol, _Plan(files)) == 2
    img = _plain(tmp_path, card, vol)
    assert "Type: symlink" in _stat(img, "game") and 'Fast link dest: "pad/padmode/padmode.sh"' in _stat(img, "game")
    assert _cat(img, "pad/padmode/game.target") == b"pokemon_le/game\n"
    assert _cat(img, "pad/padmode/padmode.sh") == S3M.HOOK_SCRIPT.encode()
    assert _cat(img, "pad/padmode/mode.so") == open(files[0][1], "rb").read()
    st = _stat(img, "pad/padmode/mode.so")
    assert "Mode:  0755" in st and "User:     0   Group:     0" in st
    assert "Mode:  0644" in _stat(img, "pad/padmode/game.target")
    assert "Mode:  0755" in _stat(img, "pad/padmode/padmode.sh")
    assert "Type: directory" in _stat(img, "pad/padmode")
    # a second build keeps the STOCK target and only its own files
    assert S3M.install(str(card), vol, _Plan(files[:1])) == 1
    img = _plain(tmp_path, card, vol, "again.img")
    assert _cat(img, "pad/padmode/game.target") == b"pokemon_le/game\n"
    assert "not found" in _debugfs(img, ['stat "pad/padmode/game.port"'], write=False) or \
        not _cat(img, "pad/padmode/game.port")
    S3M.remove(str(card), vol)
    img = _plain(tmp_path, card, vol, "after.img")
    assert 'Fast link dest: "pokemon_le/game"' in _stat(img, "game")
    ls = _debugfs(img, ["ls -l /"], write=False)
    assert " pad" not in ls
    assert _cat(img, "pokemon_le/game") == _cat(before, "pokemon_le/game")


@needs_e2fs
def test_a_multiboot_card_is_refused_untouched(tmp_path):
    card, vol = _card(tmp_path, link=S3M.MULTIBOOT_LINK)
    raw = card.read_bytes()
    with pytest.raises(MW.ModeWriteError, match="multi-boot card"):
        S3M.install(str(card), vol, _Plan(_mode_files(tmp_path)))
    assert card.read_bytes() == raw


@needs_e2fs
def test_remove_on_a_card_with_no_modes_is_refused_untouched(tmp_path):
    card, vol = _card(tmp_path)
    raw = card.read_bytes()
    with pytest.raises(MW.ModeWriteError, match="no stock game link kept"):
        S3M.remove(str(card), vol)
    assert card.read_bytes() == raw


@needs_e2fs
def test_grown_files_go_through_the_encryption(tmp_path):
    card, vol = _card(tmp_path)
    new = tmp_path / "new"
    new.mkdir()
    (new / "game").write_bytes(b"\x7fELF\x02" + os.urandom(900000))      # natively written
    (new / "small").write_bytes(b"s" * 1000)                              # by debugfs
    jobs = [("pokemon_le/game", str(new / "game")), ("pokemon_le/small", str(new / "small"))]
    n = ext4_grow.grow_files(str(card), OFF, jobs, luks=_luks(vol), part_size=vol["part_size"])
    assert n == 2
    img = _plain(tmp_path, card, vol)
    assert _cat(img, "pokemon_le/game") == (new / "game").read_bytes()
    assert _cat(img, "pokemon_le/small") == b"s" * 1000


@needs_e2fs
def test_a_card_too_full_says_so_untouched(tmp_path):
    card, vol = _card(tmp_path)
    raw = card.read_bytes()
    big = tmp_path / "big"
    with open(big, "wb") as f:
        f.truncate(80 << 20)
    with pytest.raises(ext4_grow.Ext4GrowNoSpace):
        ext4_grow.grow_files(str(card), OFF, [("pokemon_le/big", str(big))], luks=_luks(vol),
                             part_size=vol["part_size"])
    assert card.read_bytes() == raw


# ---- against dm-crypt ------------------------------------------------------------------------

def _root_dmcrypt():
    return (sys.platform.startswith("linux") and os.geteuid() == 0
            and shutil.which("cryptsetup") and shutil.which("losetup"))


def _tree(img):
    """{path: (type, mode, uid, gid, link or sha1)} of the ext4 *img*, read with debugfs."""
    out = {}

    def walk(d):
        for line in _debugfs(img, ['ls -p "%s"' % (d or "/")], write=False).splitlines():
            parts = line.strip().split("/")[1:]     # /ino/mode/uid/gid/name/size/ (a dir: no size)
            if len(parts) < 5 or parts[4] in ("", ".", "..", "lost+found"):
                continue
            ino, mode, uid, gid, name = parts[0], int(parts[1], 8), parts[2], parts[3], parts[4]
            p = (d + "/" + name) if d else name
            kind = mode & 0o170000
            if kind == 0o040000:
                out[p] = ("d", mode, uid, gid, "")
                walk(p)
            elif kind == 0o120000:
                link = _debugfs(img, ['stat "%s"' % p], write=False)
                out[p] = ("l", mode, uid, gid, link.split('Fast link dest: "', 1)[-1].split('"')[0])
            else:
                out[p] = ("f", mode, uid, gid, hashlib.sha1(_cat(img, p)).hexdigest())
    walk("")
    return out


@needs_e2fs
@pytest.mark.skipif(not _root_dmcrypt(), reason="needs root and cryptsetup")
def test_the_app_route_leaves_the_tree_dm_crypt_leaves(tmp_path, monkeypatch):
    (tmp_path / "a").mkdir()
    card_a, vol = _card(tmp_path / "a")
    card_b = tmp_path / "b.raw"
    shutil.copyfile(card_a, card_b)
    files = _mode_files(tmp_path, big=True)
    # dm-crypt, as on Windows (WSL2): here this Linux's own, as root
    monkeypatch.setattr(ext4_grow, "uses_debugfs", lambda platform=None: False)
    monkeypatch.setenv("PAD_LUKS_USERSPACE", "0")
    S3M.install(str(card_a), vol, _Plan(files))
    monkeypatch.setenv("PAD_LUKS_USERSPACE", "1")
    S3M.install(str(card_b), vol, _Plan(files))
    ta = _tree(_plain(tmp_path, card_a, vol, "a.img"))
    tb = _tree(_plain(tmp_path, card_b, vol, "b.img"))
    assert ta == tb and "pad/padmode/mode.so" in ta
    monkeypatch.setenv("PAD_LUKS_USERSPACE", "0")
    S3M.remove(str(card_a), vol)
    monkeypatch.setenv("PAD_LUKS_USERSPACE", "1")
    S3M.remove(str(card_b), vol)
    assert _tree(_plain(tmp_path, card_a, vol, "a2.img")) == _tree(_plain(tmp_path, card_b, vol, "b2.img"))


# ---- a real card's volume against cryptsetup -----------------------------------------------

REAL = os.environ.get("PAD_SPIKE3_REAL_CARD", "")
SPAN = 8 << 20                # how much of the real volume is compared


def _sh(*cmd, **kw):
    r = subprocess.run(list(cmd), capture_output=True, **kw)
    assert r.returncode == 0, (cmd, r.stdout, r.stderr)
    return r.stdout


@pytest.mark.skipif(not (REAL and os.path.isfile(REAL) and _root_dmcrypt()),
                    reason="needs a real Spike 3 card image (PAD_SPIKE3_REAL_CARD) with its "
                           "padkeys.json beside it (or PAD_SPIKE3_REAL_KEY), root and "
                           "cryptsetup")
def test_a_real_cards_volume_matches_cryptsetup_both_ways(tmp_path):
    """The card's LUKS2 header and the first SPAN of its volume, copied out (the card is
    only read): cryptsetup opens the copy with the key the app found (the header's own
    digest checks it), reads what the app decrypts, and each reads what the other wrote."""
    keyfile = os.environ.get("PAD_SPIKE3_REAL_KEY", "")    # the volume key, where the
    if keyfile:                                            # card's keys don't open here
        f = S3.open_card_file(REAL)
        try:
            games = S3.partition_for_role(S3.parse_partitions(f), "games")
            header = S3.read_luks_header(f, games["start_lba"])
        finally:
            f.close()
        key, part = open(keyfile, "rb").read(), games["start_lba"] * 512
        seg = int(header.segment("0")["offset"])
        sector = int(header.segment("0").get("sector_size") or 512)
        assert header.segment("0")["encryption"] == "aes-xts-plain64"
    else:
        real = C.open_games(REAL)
        try:
            key, seg, part = real.master_key, real.segment_offset, real.part_offset
            assert real.header.segment("0")["encryption"] == "aes-xts-plain64"
            sector = real._sector
        finally:
            real.close()
    copy = tmp_path / "head.raw"
    with open(REAL, "rb") as f, open(copy, "wb") as o:
        f.seek(part)
        o.write(f.read(seg + SPAN))
    (tmp_path / "vk").write_bytes(key)
    luks = {"key": key, "offset": seg, "sector_size": sector, "cipher": "aes-xts-plain64"}

    def app(writable=False):
        return C.GamesVolume.from_luks(open(copy, "r+b" if writable else "rb"), 0, luks,
                                       seg + SPAN, writable=writable)
    name = "pad2175t%d" % os.getpid()
    loop = _sh("losetup", "--show", "-f", str(copy), text=True).strip()
    try:
        def dm_open():
            r = subprocess.run(["cryptsetup", "open", "--type", "luks2", "--volume-key-file",
                                str(tmp_path / "vk"), loop, name], capture_output=True)
            if r.returncode:
                _sh("cryptsetup", "open", "--type", "luks2", "--master-key-file",
                    str(tmp_path / "vk"), loop, name)

        def dm_read(off, n):
            with open("/dev/mapper/" + name, "rb", buffering=0) as d:
                d.seek(off)
                return d.read(n)
        dm_open()
        try:
            with app() as v:
                v.seek(0)
                mine = v.read(SPAN)
            assert mine[1024 + 0x38:1024 + 0x3A] == b"\x53\xef"      # an ext4, decrypted
            assert dm_read(0, SPAN) == mine
            with open("/dev/mapper/" + name, "r+b", buffering=0) as d:  # dm-crypt writes...
                d.seek(5 << 20)
                d.write(b"D" * 8192)
        finally:
            _sh("cryptsetup", "close", name)
        with app(writable=True) as v:                                 # ...the app reads it
            v.seek(5 << 20)
            assert v.read(8192) == b"D" * 8192
            v.seek((6 << 20) + 700)                                   # and writes across sectors
            v.write(b"A" * 5000)
        dm_open()
        try:
            want = mine[:5 << 20] + b"D" * 8192 + mine[(5 << 20) + 8192:]
            want = want[:(6 << 20) + 700] + b"A" * 5000 + want[(6 << 20) + 5700:]
            assert dm_read(0, SPAN) == want
        finally:
            _sh("cryptsetup", "close", name)
    finally:
        subprocess.run(["losetup", "-d", loop], capture_output=True)
