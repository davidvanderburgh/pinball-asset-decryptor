"""PAD-1777: what an unchanged mode build still paid for after PAD-1765.

A Godzilla Heisei project (14 code modes, 159 sets of random clips) built in
5 minutes with nothing changed.  These pin the parts cut from that floor."""

import json
import hashlib
import os

from tests.test_pad599_build_speed import _counting_probe


# -- ffprobe's answers kept from one build to the next ---------------------------

def _clips(tmp_path, n=3):
    out = []
    for i in range(n):
        clip = tmp_path / ("c%d.mp4" % i)
        clip.write_bytes(b"\x00" * (64 + i))
        out.append(str(clip))
    return out


def test_a_build_in_a_fresh_session_probes_no_clip_again(tmp_path, monkeypatch):
    from pinball_decryptor.core import video
    calls = _counting_probe(monkeypatch)
    keep = str(tmp_path / ".write_cache" / "probes.json")
    clips = _clips(tmp_path)
    with video.kept_probes(keep):
        for c in clips:
            video.detect_video_info(c)
    assert len(calls) == 3
    assert os.path.isfile(keep)
    # a fresh app session: the in-process memo is empty again
    monkeypatch.setattr(video, "_PROBE_MEMO", {})
    with video.kept_probes(keep):
        got = [video.detect_video_info(c) for c in clips]
    assert len(calls) == 3                       # not one ffprobe more
    assert [(g.width, g.height, g.duration) for g in got] == [(64, 48, 1.0)] * 3
    assert [g.path for g in got] == clips        # the path as the caller named it


def test_a_changed_clip_is_probed_again_and_a_gone_one_drops_out(tmp_path, monkeypatch):
    from pinball_decryptor.core import video
    calls = _counting_probe(monkeypatch)
    keep = str(tmp_path / "probes.json")
    a, b, c = _clips(tmp_path)
    with video.kept_probes(keep):
        for x in (a, b, c):
            video.detect_video_info(x)
    monkeypatch.setattr(video, "_PROBE_MEMO", {})
    with open(a, "ab") as f:
        f.write(b"\x01")                         # a changed
    with video.kept_probes(keep):
        video.detect_video_info(a)               # c no longer in the project
        video.detect_video_info(b)
    assert calls.count(a) == 2 and calls.count(b) == 1
    rows = json.load(open(keep, encoding="utf-8"))["probes"]
    assert sorted(r[4] for r in rows) == sorted([a, b])
    assert [r[1] for r in rows if r[4] == a] == [os.path.getsize(a)]


def test_no_answer_is_kept_and_a_broken_file_costs_one_probe(tmp_path, monkeypatch):
    from pinball_decryptor.core import video
    calls = []
    monkeypatch.setattr(video, "_probe_video_info", lambda p: calls.append(p))
    monkeypatch.setattr(video, "_PROBE_MEMO", {})
    keep = tmp_path / "probes.json"
    keep.write_text("{not json", encoding="utf-8")
    (clip,) = _clips(tmp_path, 1)
    with video.kept_probes(str(keep)):
        assert video.detect_video_info(clip) is None
    assert json.loads(keep.read_text(encoding="utf-8"))["probes"] == []
    with video.kept_probes(None):                # nowhere to keep them: a plain probe
        video.detect_video_info(clip)


def test_the_stern_builds_keep_them_in_the_project(tmp_path, monkeypatch):
    from pinball_decryptor.core import video
    from pinball_decryptor.plugins.stern import engine
    calls = _counting_probe(monkeypatch)
    (clip,) = _clips(tmp_path, 1)

    @engine._build_scope
    def build(dest, assets_dir, log=None):
        return video.detect_video_info(clip).width

    assert build("out.raw", str(tmp_path)) == 64
    assert os.path.isfile(tmp_path / engine.KEPT_PROBES)
    monkeypatch.setattr(video, "_PROBE_MEMO", {})
    assert build("out.raw", assets_dir=str(tmp_path)) == 64
    assert len(calls) == 1
    assert engine.write_image.__wrapped__.__name__ == "write_image"
    assert engine.write_device.__wrapped__.__name__ == "write_device"


# -- each staged file hashed once for the manifest ---------------------------------

def test_a_build_hashes_each_staged_file_once(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import sidx
    reads = []
    real = sidx._hash_file
    monkeypatch.setattr(sidx, "_hash_file", lambda p, c: reads.append(p) or real(p, c))
    f = tmp_path / "staged.bin"
    f.write_bytes(b"abc" * 1000)
    want = sidx.digests(f.read_bytes())
    with sidx.one_build():
        assert sidx.digests_file(str(f)) == want
        assert sidx.digests_file(str(f)) == want
        assert len(reads) == 1
        f.write_bytes(b"xyz" * 1001)                 # rewritten: hashed again
        assert sidx.digests_file(str(f)) == sidx.digests(f.read_bytes())
        assert len(reads) == 2
    sidx.digests_file(str(f))                        # outside a build: always read
    sidx.digests_file(str(f))
    assert len(reads) == 4
    assert sidx._BUILD_MEMOS == []


# -- the card copy's script asks no tool per file ----------------------------------

def test_the_copy_script_looks_up_each_file_without_a_tool_of_its_own():
    from pinball_decryptor.core import ext4_grow
    jobs = [("g/a/x%d.asset" % i, "/src/x%d" % i) for i in range(50)]
    s = ext4_grow._pinned_script(1 << 20, jobs, "/x/card.raw", 1700000000,
                                 native=range(0, 50, 2), sizes=[1000 + i for i in range(50)])
    assert "$(fst" not in s and "stat -c%s" not in s and "| cut" not in s
    assert "new=1049" in s and "want=1049" in s and "size=1048" in s
    assert s.count("fstload\n") == 2               # the table, read after each stat session
    # without the sizes it asks the file itself, with a size any shell's tools give (PAD-2173: a
    # Mac's BSD stat has no -c)
    s = ext4_grow._pinned_script(1 << 20, jobs[:1], "/x/card.raw", 1700000000)
    assert "new=$(wc -c < /src/x0 | tr -d ' ')" in s


# -- one look at the game's resolver for every bank of a build ----------------------

def test_every_bank_of_a_build_shares_one_resolver_probe(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import bank_build as BB
    from pinball_decryptor.plugins.stern.spike2 import emulator, sfx_names
    boots = []

    class Emu:
        VF2_VA = 0
        mu = type("mu", (), {"mem_read": staticmethod(lambda va, n: b"\x07" * n)})

        def __init__(self, gr, img):
            boots.append(gr)

        def boot(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(emulator, "Spike2Emu", Emu)
    monkeypatch.setattr(sfx_names, "_find_resolver", lambda emu: (0x1000, 0x2000))
    monkeypatch.setattr(BB, "resolver_rule", lambda emu, r, o, img: (0x2a6, 0))
    monkeypatch.setattr(BB, "_TABLE_PROBES", {})
    gr, img = tmp_path / "game", tmp_path / "image.bin"
    gr.write_bytes(b"g")
    img.write_bytes(b"i")
    for _bank in range(31):
        got = BB._table_probe(str(gr), str(img), 16)
    assert len(boots) == 1 and got == (0x1000, 0x2000, 0x2a6, 0, b"\x07" * 16)
    img.write_bytes(b"i2")                           # a new image.bin: looked at again
    BB._table_probe(str(gr), str(img), 16)
    assert len(boots) == 2
    BB._table_probe(str(tmp_path / "gone"), str(img), 16)   # never kept unstamped
    BB._table_probe(str(tmp_path / "gone"), str(img), 16)
    assert len(boots) == 4


# -- an emulator closes by ending its engine, not by unmapping image.bin -----------

def test_closing_the_engine_ends_it_and_closes_every_view(tmp_path):
    """Unmapping image.bin's 1.7 GB window page by page took a third of a
    second an emulator, 18 s of a Godzilla build; ending the engine is one
    call.  Every view is closed with it, and the engine can't be used after."""
    import mmap

    import pytest
    from unicorn import UC_ARCH_ARM, UC_MODE_ARM, UC_PROT_READ

    from pinball_decryptor.plugins.stern.spike2.window import WindowUc
    card = tmp_path / "card.bin"
    card.write_bytes(bytes(range(256)) * (mmap.ALLOCATIONGRANULARITY // 256) * 4)
    with open(card, "rb") as f:
        mu = WindowUc(UC_ARCH_ARM, UC_MODE_ARM)
        size = os.path.getsize(card)
        mu.map_window(0x70000000, size, f, UC_PROT_READ)
        mu.map_window(0x40000000, size, f, UC_PROT_READ, copy=True)
        assert bytes(mu.mem_read(0x70000010, 4)) == bytes([16, 17, 18, 19])
        views = [w.view for w in mu._windows]
        mu.close()
        assert all(v.mm.closed for v in views)
        assert mu._windows == []
        with pytest.raises(AttributeError):
            mu.mem_read(0x70000010, 4)          # kept bound method dropped too
        with pytest.raises(AttributeError):
            mu.reg_read(0)
        mu.close()                              # a second close is a no-op
    card.unlink()                               # nothing holds the file open


# -- the game's sound-request table is found once for each program -----------------

def test_the_request_table_is_scanned_once_for_each_program(monkeypatch):
    from pinball_decryptor.plugins.stern.spike2 import sound_requests as SR
    scans = []

    def scan(fw, fragments):
        scans.append((bytes(fw[:4]), fragments))
        return (len(fw), fragments)
    monkeypatch.setattr(SR, "_locate_sound_requests", scan)
    monkeypatch.setattr(SR, "_FOUND", {})
    a, b = b"ELF-a" * 10, b"ELF-b" * 10
    assert SR.locate_sound_requests(a, 7) == (50, 7)
    assert SR.locate_sound_requests(bytearray(a), 7) == (50, 7)   # same bytes, any buffer
    assert len(scans) == 1
    assert SR.locate_sound_requests(b, 7) == (50, 7)              # another program
    assert SR.locate_sound_requests(a, 8) == (50, 8)              # another fragment count
    assert len(scans) == 3
    assert SR.locate_sound_requests(b"", 7) == (None, None)
    assert SR.locate_sound_requests(a, 0) == (None, None)
    assert len(scans) == 3


# -- the chain cache reads each file once for each version of it ------------------

def test_the_chain_cache_reads_a_file_once_until_it_changes(tmp_path, monkeypatch):
    """image.bin, the game program and every kept bank's wavs were hashed
    again for each bank of a build (12 s on Godzilla); now once, and again
    only when the file changes."""
    import builtins

    from pinball_decryptor.plugins.stern import engine
    f = tmp_path / "a.wav"
    f.write_bytes(b"one")
    opened = []
    real_open = builtins.open

    def counting_open(p, *a, **k):
        if os.fspath(p).endswith("a.wav"):
            opened.append(p)
        return real_open(p, *a, **k)

    monkeypatch.setattr(builtins, "open", counting_open)
    md5 = engine._ChainBodyCache._file_md5
    first = md5(str(f))
    assert md5(str(f)) == first and len(opened) == 1
    f.write_bytes(b"two!")                      # another size: read again
    second = md5(str(f))
    assert second != first and len(opened) == 2
    assert second == hashlib.md5(b"two!").hexdigest()


# -- the screens' pictures are encoded side by side --------------------------------

def test_screens_encoded_side_by_side_match_one_by_one():
    """The co-op screens' BC3 encodes run in a few threads; the bytes are
    the same as one after another, and a picture that isn't whole blocks is
    left to screen() to refuse."""
    import numpy as np

    from pinball_decryptor.plugins.stern import dds, scene_write
    rng = np.random.default_rng(7)
    arts = [rng.integers(0, 255, (32, 48, 4), dtype=np.uint8) for _ in range(5)]
    arts.append(np.zeros((30, 48, 4), np.uint8))
    got = scene_write._encode_arts(arts)
    assert got[:5] == [dds.encode_bc3(a) for a in arts[:5]]
    assert got[5] is None
    assert scene_write._encode_arts([arts[0]]) == [dds.encode_bc3(arts[0])]


# -- the build's record takes the staged files' MD5s the manifest already took ------

def test_a_staged_file_is_read_once_for_the_manifest_and_the_record(tmp_path, monkeypatch):
    from pinball_decryptor.core import checksums
    from pinball_decryptor.core import hashcache  # noqa: F401 - imported first, it would keep the patched md5_file
    from pinball_decryptor.plugins.stern import engine, sidx
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    f = scratch / "image.bin"
    f.write_bytes(b"staged bytes" * 1000)
    want = hashlib.md5(f.read_bytes()).hexdigest()
    assert sidx.known_md5(str(f)) is None            # outside a build: nothing known
    with sidx.one_build():
        assert sidx.known_md5(str(f)) is None
        sidx.digests_file(str(f))
        monkeypatch.setattr(checksums, "md5_file", lambda p: (_ for _ in ()).throw(AssertionError("read again")))
        assert engine._source_digest(str(tmp_path), str(f), str(scratch)) == want
        f.write_bytes(b"changed")                    # another version: not known
        assert sidx.known_md5(str(f)) is None
