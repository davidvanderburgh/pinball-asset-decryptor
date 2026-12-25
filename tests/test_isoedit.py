"""PAD-2454: files changed inside an install ISO in place (tools/jjp_emu/isoedit.py).

FIXTURE is a small bootable ISO xorriso wrote the way the Jersey Jack multi-boot builder does
(Rock Ridge + Joliet, two El Torito images, an isohybrid MBR), zlib'd.
"""
import base64
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import zlib

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "jjp_emu"))
import isoedit  # noqa: E402

FIXTURE = """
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
E89tbJ89/dzEuYsXnpk4s3nu9MSFjfPxzaXzJ+Nnq+XtF7bjSF9KK3tpf+r+Wx5p9faM9JH+I620h3o5fDmt7MsDj7Q2tJFW00i/klb2lYFHWh
/aSGtppC+nlb088EgnhzbSehrpV9PKvjrwSKeGNtLJNNKvpZV9beCRTg9tpFNppF9PK/v6wCOdGdpIp9NIv5FW9o2BR3pwaCOdSSP9ZlrZNwce
6aGhjfRg56Z/D7scvpXe+dag12K1MrRr8VD6+/52Wtm3B53pq9VhzfS17kz/nbSy7wx8nQ5t/qx1Z/pX0speGXikQ5s/a92Z/rtpZd8deKRDmz
9r3Zn+e2ll3xt4pEObP2vdmf77aWXfH3ikQ5s/a92Z/gdpZT8YeKRDmz9r3Zn+h2llPxx4pEObP2vdmf5HaWU/GnikQ5s/a92Z/sdpZT8edKS1
oc1RtYNppD9JK/vJwCMd2j5e7VDvfZLL4afpnZ8OOqvWasOaVevdWfXVtLJXB75uhzZX1buz6mtpZa8NPNKhzVX17qz6s7Synw080qHNVfXurL
pzuMiBRzq0uarenVV/nlb284FHOrS5qt6dVd9IK3tj4JEOba6qd2fVX6SV/WLgkQ5trqp3Z9VfppX9ctCR1oc2V9W7s+qv0sp+NfBIhzZX1buz
6q/Tyn498EiHtj9V7+6j/iat7DeDzqb1+rBm08mrfiRxOfw2vfPbga/boc1Vk91Z9XdpZb8b+LqdGtZ1O9W9p/L7tLLfDzzS6WGNdLo70j+klf
1h4JHODGukM92R/jGt7I8Dj/TgsEZ6sDvSP6WV/WngkR4a1kjTLsB/hz+nlf35QOqBq0f69+2xpUN5llf/bX129ejCavHRPZCF9ni2PrK1ffp8
eevDlza2zp7Z8kgsDF/WeXy+/R94f+dIPZ3D2Id7Oq/ay0L7cPVjnWcIZmHnCWX3dJ4xkIX2Yd7v6Rw9aF9oP8lurPNM//1h5wX3+zuvLDgQ4v
OTXc0AsMfm/9B+bl7WnrlD+yh9WZr/Q/sV+1ma/0P71QHZ7vwf2s8WzNL8H9pHDtyX5v/QfpXf/t35P7RfVXjA/A8Ae81D8cTuHXM3e/1f30tk
7w3z6RLzN77EvaERTxvfDI/EdjRucqy+cDZcDOfD6Xja+qPpkkdvfMn7w2bYipc9F3shXIqvAnwkrr+jGR5o54Hr1t2+7PPBGeUAoD3/58/dWf
9LZI+Ew+kSh282r5+Mc/XF4Pw5ALBX5v/8uTvrf4ms0uccPG+Pe91n4t53Of4+Hxw7BgD++vN//s/ks/6XyGrxp/sdCzf7af2HwkY8Uu92Z/7f
cA8AAP7q83/+3J31v0R8/L/7DL8jN3v8334/AOyt+T9/7s76XyJ7tM85eMav7P9vhZU+Z8+pxMt8MF66Hh8tOB2f17cdX5wwEb9/O5yKz+Cb6N
6TKMffH41vN+KvlT7nvRl0jSfjGvPPWDPoGk/FNeafa2ZnjVMD/KnzzxIz6Bqd3wVg1Ob//GfaZ/0vEX/+n38OnvuvPP+vHGefjdjH+pw954Hr
nt9fjutov/9Yn/Pe3Og7T8VnH/jpAwD0zv/5r5vL+l8ie7bPOXiOxjl/Iu7/t2f+s3Fv9Ln40bk4R1+Is/JE55mB5+JnJ+LHG51X/010Zu7zcc
ZPl63GOXy7sw97rs85dJ4svKVKz7byz4JTfFu9f67889gU31atZ1v5Z6Ipvq16z7byzyVTfFuTPdvKPxtM8W1N9Wwr/3wuxbc13bOt/DOyFN/W
TM+28s+pUnxbB3u2lX/mkeLbOnRlW8/2OXdI0Vuo3v9d+ef+eLLwlnpvoV4JeWfvKL6t3luo/PNvFN9W73WYfwaN4tvqvYXKPwdG8W313kLln8
Wi+LZ2b6Fu1bk+56soPqbeW7L8M04U31bvLVn+OSOKb6v3liz/rA/Ft9V7S5Z/voait2S9/zPyz7fwZOEt9d6S5Z8xofi2em/J8s95UHxbvbdk
+WctKL6t3r+v/PMOFN9W7y1Z/pkDim+r975W/rH/i2+r9xYq/+j9xbfVewuVf/z94tvqvYXKP4J+8W313kLlHwO/6C1U77/C/GPXP1l4S5WeP1
X+0eeL/qmmeraUf/T4oluavuo+wrN9jgBfdGszPX+u/CO4F93SwZ4t5R+BveiWdv+tH+1zBPV/vrK2rfCR+Hs7vnc+fvdW+HBc40bs2XgJBz8H
IAz9+L9z3aMA39s5zk8W0sH6xjqv+osfdQ/Jd3/nWQDx42seXh/rPDqQhZ3D6411jhYQ593uQ/73d149EO+fXfMSwHs7zyo8ELw0AAD+Ssf/n2
vn3tA5xl+2M/+H9j2BbHf+D+1nAGbXz/+dZwZku/N/aB8paN/u/B/arxzcf/38H9qvKDhg/gcAAIAh7f/fxOX19cv/1Xnvnp3X613nU29kuetP
3/93O0cIBgD2gNNnNi0Wi8VisVgsFovFYrFYLBaLxWKxWCwWi8VisVgslrt+8Uwh4G6z9cGNaim+qY27LgBghOb/emljY1xVVVVVVVVVVVVVVV
VVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVTfGA3DH2ty6eG7zwqUXKvH9
Z+Pv0oMh/O/Ln/yfQb9fVVVVVVVVVVVVVVVVVfd+PUIKd6/0PJ6T46qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqq
qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqenI8AHes9P/41Liqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqq
qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqp4aD8AdK/4/niptbIyrqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqq
qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqq
qqqqqu6VBgD2pHQ7fXJcVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV
VVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVXWvNACwJ21vnj998dJ2acotNQCMjKp5HwBGb/6vuAMAACM3
//sBAACM3vxfM/8DwMjN/3XzPwCM3Pw/af4HgJGb/73wDwBGb/6fNv8DwMjN/zPmfwAYufn/oPkfAEZu/j9k/geAUePl/wAwgvO/4/8CwOjN/4
7/CwCjN/97AAAARm/+d/xfABi9+d/xfwFg9OZ/x/8FgNGb/x3/FwBGb/53/F8AGL353/F/AWD05n/H/wWAkePlfwAwgvO/4/8CwOjN/47/CwCj
N/87/i8AjN787wkAADB687/j/wLA6M3/jv8LAKM3/zv+LwCM3vzv+L8AMHrzv+P/AsDozf+O/wsAI8fT/wFgBOd/x/8FgJHj5X8AMHq8/A8ARo
+X/wHA6PHyPwAYPV7+BwCjZ+vDlza2zroTAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA
AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA
AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA
AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA
AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA
AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA
AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA
AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA
AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA
AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA
AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAHC3+38MY1p+
"""
IMG = "/home/partimag/img/"
A = IMG + "sda5.ext4-ptcl-img.gz.aa"
B = IMG + "sda5.ext4-ptcl-img.gz.ab"


@pytest.fixture
def iso(tmp_path):
    p = tmp_path / "multi.iso"
    p.write_bytes(zlib.decompress(base64.b64decode(FIXTURE)))
    return str(p)


def contents(path):
    """Every file's bytes by the Rock Ridge names, the Joliet tree checked against it."""
    with isoedit.IsoEdit(path, readonly=True) as ed:
        out = {p: ed.read(p) for p in ed.files()}
        rr, jo = ({p: (r.lba, r.size) for p, r in t.root.walk() if r.node is None} for t in ed.trees)
        assert rr == jo
        assert_sound(ed)
        return out


def assert_sound(ed):
    """No two things share a sector, everything is inside the volume, the path tables name every folder."""
    size = os.path.getsize(ed.path)
    vol = struct.unpack_from("<I", ed.trees[0].vd, 80)[0]
    ext = set(e for t in ed.trees for e in t.extents())
    ext |= set(ed.fixed)
    boots = set(ed.boot)
    rows = sorted(ext)
    for (a, n), (b, m) in zip(rows, rows[1:]):
        assert a + n <= b or (a, n) in boots or (b, m) in boots
    assert max(a + n for a, n in rows) <= vol and vol * 2048 <= size and size % 65536 == 0
    for t in ed.trees:
        assert struct.unpack_from("<I", t.vd, 80)[0] == struct.unpack_from(">I", t.vd, 84)[0] == vol
        n = struct.unpack_from("<I", t.vd, 132)[0]
        for e, at in (("<", 140), (">", 148)):
            d = ed.read_at(struct.unpack_from(e + "I", t.vd, at)[0] * 2048, n)
            o, lbas = 0, []
            while o < n:
                lbas.append(struct.unpack_from(e + "I", d, o + 2)[0])
                o += 8 + d[o] + d[o] % 2
            assert lbas == [f.lba for f, _p, _i in t._folders()]
    assert struct.unpack("<I", ed.read_at(446 + 12, 4))[0] == vol * 4
    for t in ed.trees:                              # xorriso's spare copy names the same folders
        assert ed.read_at((t.sector + 32) * 2048 + 132, 58) == bytes(t.vd[132:190])


def test_reads_what_xorriso_wrote(iso):
    c = contents(iso)
    assert c["/isolinux/isolinux.cfg"] == b"timeout 5\n"
    assert len(c[A]) == 60000 and len(c) == 51


def test_commit_with_no_change_keeps_every_file_and_the_size_settles(iso):
    before = contents(iso)
    sizes = []
    for _ in range(4):
        with isoedit.IsoEdit(iso) as ed:
            ed.commit()
        assert contents(iso) == before
        sizes.append(os.path.getsize(iso))
    assert sizes[1] == sizes[3]


def test_replace_in_the_old_ones_space(iso, tmp_path):
    before, size = contents(iso), os.path.getsize(iso)
    src = tmp_path / "other.bin"
    src.write_bytes(b"x" * 100 + os.urandom(59000) + b"y")
    with isoedit.IsoEdit(iso) as ed:
        old = ed.source(A).offset
        assert ed.remove(A) and ed.remove(B) and not ed.remove(B)
        ed.commit()
        assert not ed.exists(A)
        shas = ed.put([(A, isoedit.Source(str(src), 100, 59000)), (B, b"short")])
        ed.commit()
        assert ed.source(A).offset <= old + 65536
    want = dict(before)
    want[A], want[B] = src.read_bytes()[100:59100], b"short"
    assert contents(iso) == want
    assert shas == {A: hashlib.sha256(want[A]).hexdigest(), B: hashlib.sha256(b"short").hexdigest()}
    assert os.path.getsize(iso) <= size + 65536


def test_the_iso_stays_the_old_one_until_commit(iso):
    before = contents(iso)
    with isoedit.IsoEdit(iso) as ed:
        ed.remove(A)
        ed.put([(A, os.urandom(300000)), (IMG + "new", b"n" * 5000), ("/live/filesystem.squashfs", b"!" * 9000)])
        ed._f.flush()
    after = {}
    with isoedit.IsoEdit(iso, readonly=True) as ed:
        after = {p: ed.read(p) for p in ed.files()}
    assert after == before


def test_a_stop_anywhere_in_commit_leaves_the_old_or_the_new(iso, tmp_path, monkeypatch):
    before = contents(iso)
    want = dict(before)
    want[A] = b"N" * 70000
    real = isoedit.IsoEdit._write_at
    seen = set()
    for stop in range(1, 9):
        p = str(tmp_path / ("s%d.iso" % stop))
        shutil.copyfile(iso, p)
        left = [stop]

        def write(self, offset, data):
            left[0] -= 1
            if left[0] <= 0:
                raise OSError("pulled")
            real(self, offset, data)
        monkeypatch.setattr(isoedit.IsoEdit, "_write_at", write)
        ed = isoedit.IsoEdit(p)
        ed.put([(A, want[A])])
        try:
            ed.commit()
        except OSError:
            pass
        ed.close()
        monkeypatch.setattr(isoedit.IsoEdit, "_write_at", real)
        with isoedit.IsoEdit(p) as ed:
            now = {q: ed.read(q) for q in ed.files()}
            assert now in (before, want)
            seen.add(now == want)
            ed.commit()                             # and the next change puts everything right
        assert contents(p) == now
    assert seen == {True, False}


def test_names_modes_folders_and_many_files(iso):
    before = contents(iso)
    new = {"/jjp/pad_install.sh": b"#!/bin/sh\n", "/jjp/padselect/media/Bob's art \u00e9.png": b"p" * 3000,
           "/jjp/padselect/images.conf": b"c", "/jjp/empty": b""}
    new.update({"/jjp/padselect/media/a_media_file_with_a_long_name_%03d.wav" % i: b"%d" % i for i in range(90)})
    with isoedit.IsoEdit(iso) as ed:
        ed.put([(p, d, 0o755 if p.endswith(".sh") else 0o644) for p, d in new.items()])
        ed.commit()
    got = contents(iso)
    assert got == {**before, **new}
    with isoedit.IsoEdit(iso) as ed:
        for t in ed.trees:
            for f, _p, _i in t._folders():
                ids = [r.ident for r in f.recs]
                assert len(set(ids)) == len(ids)
                assert ids == sorted(ids, key=None if t.joliet else isoedit._iso_sort_key)
        raw = ed.trees[0].find("/jjp/pad_install.sh").raw
        px = next(o for s, o, _n in isoedit._susp(raw) if s == b"PX")
        assert struct.unpack_from("<I", raw, px + 4)[0] == 0o100755
        assert ed.remove("/jjp")
        ed.commit()
    assert contents(iso) == before


def test_compact_moves_the_end_down_and_the_boot_files_stay(iso):
    before = contents(iso)
    with isoedit.IsoEdit(iso) as ed:
        boots = list(ed.boot)
        ed.put([(A, os.urandom(60000)), (B, os.urandom(60000))])
        ed.commit()
        grown = os.path.getsize(iso)
        assert ed.compact() > 0
        assert ed.boot == boots and ed.is_boot("/isolinux/isolinux.bin") and ed.is_boot("/EFI/boot/efi.img")
    assert os.path.getsize(iso) < grown
    got = contents(iso)
    assert {k: v for k, v in got.items() if k not in (A, B)} == {k: v for k, v in before.items() if k not in (A, B)}


def test_claim_says_where_and_how_big_before_writing(iso):
    with isoedit.IsoEdit(iso) as ed:
        lbas, size = ed.claim([200000, 10])
        ed.put([(A, b"z" * 200000), (B, b"0123456789")])
        assert [ed.source(p).offset // 2048 for p in (A, B)] == lbas
        ed.commit()
    assert os.path.getsize(iso) >= size


def test_what_it_does_not_know_is_refused_before_a_write(iso, tmp_path):
    raw = bytearray(open(iso, "rb").read())
    raw[512:520] = b"EFI PART"
    gpt = tmp_path / "gpt.iso"
    gpt.write_bytes(raw)
    with pytest.raises(isoedit.IsoError, match="GPT"):
        isoedit.IsoEdit(str(gpt))
    junk = tmp_path / "junk.iso"
    junk.write_bytes(b"\0" * 100000)
    with pytest.raises(isoedit.IsoError, match="not an ISO"):
        isoedit.IsoEdit(str(junk))
    with isoedit.IsoEdit(iso) as ed:
        with pytest.raises(isoedit.IsoError, match="4 GiB"):
            ed.put([(A, isoedit.Source(iso, 0, 4 << 30))])
        with pytest.raises(isoedit.IsoError, match="ends too soon"):
            ed.put([(A, isoedit.Source(str(junk), 0, 200000))])


@pytest.mark.skipif(not shutil.which("xorriso"), reason="needs xorriso")
def test_xorriso_reads_a_changed_iso(iso, tmp_path):
    with isoedit.IsoEdit(iso) as ed:
        ed.put([(A, b"changed" * 9000), ("/jjp/sub/x.txt", b"hello")])
        ed.commit()
    for joliet in ("off", "on"):
        out = tmp_path / joliet
        r = subprocess.run(["xorriso", "-report_about", "WARNING", "-read_fs", "norock" if joliet == "on" else "any",
                            "-osirrox", "on", "-indev", iso, "-extract", "/", str(out)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    assert (tmp_path / "off" / "jjp" / "sub" / "x.txt").read_bytes() == b"hello"
    assert (tmp_path / "off" / A.lstrip("/")).read_bytes() == b"changed" * 9000
