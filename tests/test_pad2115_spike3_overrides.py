"""PAD-2115: the Emulate tab's "Apply my replaced assets" box on a Spike 3 card - the
Write's steps run over a copy-on-write view of the stock card, and what they would
change is staged as a set the rig puts into the slot's /games overlay.

Synthetic data only: no Stern files, no keys (random volume keys).
"""
import io
import os
import re
import struct
import subprocess
import sys

import pytest

from pinball_decryptor.plugins.stern import spike3 as S3
from pinball_decryptor.plugins.stern import spike3_card as C
from pinball_decryptor.plugins.stern import spike3_write as W

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S3RUN = os.path.join(ROOT, "tools", "spike3_emu", "s3run.sh")


class _Header:
    def __init__(self, sectors, seg_off=4096):
        self._seg = {"encryption": "aes-xts-plain64", "sector_size": 512,
                     "offset": str(seg_off)}
        self._pad_part_sectors = sectors

    def segment(self, _idx):
        return self._seg


def _volume(n_sectors=64, base_lba=8, seg_off=4096):
    otp = S3._luks_otp()
    key = os.urandom(64)
    plain = bytes(range(256)) * (n_sectors * 2)
    ct = otp.aes_xts_encrypt(key, plain[:n_sectors * 512], 0, 512)
    disk = bytes(bytearray(base_lba * 512 + seg_off) + bytearray(ct))
    part = {"start_lba": base_lba, "sectors": n_sectors + seg_off // 512, "index": 6}
    return io.BytesIO(disk), part, _Header(part["sectors"], seg_off), key, plain[:n_sectors * 512], disk


def test_a_copy_on_write_volume_reads_its_writes_and_leaves_the_card_alone():
    f, part, hdr, key, plain, before = _volume()
    vol = C.GamesVolume(f, part, hdr, key, cow=True)
    assert vol.writable
    data = b"PAD-2115 in memory only " * 50                  # 1200 bytes, sectors 1..3
    vol.seek(700)
    vol.write(data)
    assert vol.sectors_written == 3
    assert f.getvalue() == before                             # the card never written
    vol.seek(700)
    assert vol.read(len(data)) == data
    # a read across many sectors (more than the writes) and one that never hit the cache
    vol.seek(0)
    whole = vol.read(vol.size)
    assert whole[:700] == plain[:700]
    assert whole[700:700 + len(data)] == data
    assert whole[700 + len(data):] == plain[700 + len(data):]
    fresh = C.GamesVolume(io.BytesIO(before), part, hdr, key, cow=True)
    fresh.seek(0)
    assert fresh.read(fresh.size) == plain


def test_the_set_stages_whole_files_and_range_records(tmp_path, monkeypatch):
    whole_src = tmp_path / "grown.pck"
    whole_src.write_bytes(b"G" * 300)

    def fake_write_card(original, assets, output, log=None, progress=None, cancel=None,
                        phase=None, key_source=None, _set=None):
        assert output is None and _set is not None
        _set["sink"]({"whole": {"t/assets/grown.pck": str(whole_src)},
                      "ranges": {"t/image.bin": [(10, b"abc"), (5000, b"\x00" * 4)],
                                 "spk/index/t.sidx": [(0, b"S")]},
                      "mplan": None, "counts": (1, 0, 2, 0)})
        return (1, 0, 2, 0)
    monkeypatch.setattr(W, "write_card", fake_write_card)
    out = tmp_path / "set"
    (out / "stale").mkdir(parents=True)                       # an earlier set is emptied first
    got = W.write_overrides("card.raw", str(tmp_path), str(out))
    assert got["counts"] == (1, 0, 2, 0) and got["mode_so"] is None and got["modes"] == []
    assert got["whole"] == ["t/assets/grown.pck"]
    assert got["ranges"] == ["spk/index/t.sidx", "t/image.bin"]
    assert not (out / "stale").exists()
    gp = out / "files" / "games.patch"
    lines = (gp / "patches").read_bytes().decode().splitlines()
    assert lines == ["t/assets/grown.pck|whole|w0|", "spk/index/t.sidx|ranges|r0|",
                     "t/image.bin|ranges|r1|"]
    assert b"\r" not in (gp / "patches").read_bytes()        # bash reads it
    assert (gp / "w0").read_bytes() == b"G" * 300
    r1 = (gp / "r1").read_bytes()
    recs, i = [], 0
    while i < len(r1):
        off, n = struct.unpack_from(W.RANGE_REC, r1, i)
        i += struct.calcsize(W.RANGE_REC)
        recs.append((off, r1[i:i + n]))
        i += n
    assert recs == [(10, b"abc"), (5000, b"\x00" * 4)]


def test_a_canceled_or_failed_set_leaves_nothing(tmp_path, monkeypatch):
    out = tmp_path / "set"

    def canceled(*a, **k):
        os.makedirs(out / "files", exist_ok=True)
        raise W._Cancelled()
    monkeypatch.setattr(W, "write_card", canceled)
    assert W.write_overrides("card.raw", str(tmp_path), str(out)) is None
    assert not out.exists()

    def broken(*a, **k):
        os.makedirs(out / "files", exist_ok=True)
        raise RuntimeError("boom")
    monkeypatch.setattr(W, "write_card", broken)
    with pytest.raises(RuntimeError):
        W.write_overrides("card.raw", str(tmp_path), str(out))
    assert not out.exists()


def _s3run_applier():
    text = open(S3RUN, encoding="utf-8").read()
    m = re.search(r'"\$GPATCH/\$head" "\$dst" <<\'PYEOF\'\n(.*?)\nPYEOF\n', text, re.S)
    assert m, "s3run.sh lost its ranges applier"
    return m.group(1)


def test_the_rig_applies_range_records_over_the_cards_file(tmp_path):
    """The records s3run.sh writes over the store's copy of the file give the bytes the
    Write would have put on the card."""
    card_file = bytes(range(256)) * 40
    runs = [(3, b"xyz"), (9000, b"END!"), (512, b"\x00" * 600)]
    dst = tmp_path / "file"
    dst.write_bytes(card_file)
    rec = tmp_path / "r0"
    rec.write_bytes(b"".join(struct.pack(W.RANGE_REC, o, len(b)) + b for o, b in runs))
    script = tmp_path / "apply.py"
    script.write_text(_s3run_applier(), encoding="utf-8")
    subprocess.run([sys.executable, "-I", str(script), str(rec), str(dst)], check=True)
    want = bytearray(card_file)
    for o, b in runs:
        want[o:o + len(b)] = b
    assert dst.read_bytes() == bytes(want)


def test_s3run_puts_a_set_in_without_a_mode_runtime():
    text = open(S3RUN, encoding="utf-8").read()
    assert 'if [ -n "$GPATCH" ] && [ -f "$GPATCH/patches" ]; then' in text
    assert '[ "$cut" = ranges ]' in text
    assert "\r" not in text


def test_the_launch_hands_over_the_set_without_a_mode(monkeypatch):
    from pinball_decryptor.webui import emulate_core
    # the arguments only: the root wrapper is None on a Linux PC without password-free sudo
    monkeypatch.setattr(emulate_core, "_s3_argv", lambda *a: [str(x) for x in a])
    cmd =emulate_core.spike3_launch_cmd(r"D:\cards\x.raw", 3, 240, mode_files=r"C:\w\files")
    assert "--mode-files" in cmd and "--mode-so" not in cmd
    assert cmd[cmd.index("--mode-files") + 1].endswith("files")


def test_the_emulate_tab_offers_the_box_on_spike3():
    js = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs",
                           "emulate.js"), encoding="utf-8").read()
    assert "build the card on the Write tab" not in js
    assert "S3_EDITS" not in js


def test_a_run_on_another_card_gets_each_changed_file_whole(tmp_path, monkeypatch):
    """A PAD-built card's files may have grown and moved, so the ranges measured on the
    original are no good over them: each changed file is staged whole instead."""
    chunks = {"N1": [(0, b"head"), (4, b"tail")]}

    class Reader:
        def read_file_chunks(self, node):
            return iter(chunks[node])

    def fake_write_card(original, assets, output, _set=None, **k):
        assert _set["full"] is True
        _set["sink"]({"whole": {}, "ranges": {"t/image.bin": "N1"}, "reader": Reader(),
                      "mplan": None, "counts": (1, 0, 0, 0)})
    monkeypatch.setattr(W, "write_card", fake_write_card)
    out = tmp_path / "set"
    got = W.write_overrides("card.raw", str(tmp_path), str(out), whole_files=True)
    gp = out / "files" / "games.patch"
    assert (gp / "patches").read_text() == "t/image.bin|whole|w0|\n"
    assert (gp / "w0").read_bytes() == b"headtail"
    assert got["whole"] == ["t/image.bin"] and got["ranges"] == []
