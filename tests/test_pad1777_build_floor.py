"""PAD-1777: what an unchanged mode build still paid for after PAD-1765.

A Godzilla Heisei project (14 code modes, 159 sets of random clips) built in
5 minutes with nothing changed.  These pin the parts cut from that floor."""

import json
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
    # without the sizes it still asks stat, as before
    s = ext4_grow._pinned_script(1 << 20, jobs[:1], "/x/card.raw", 1700000000)
    assert "new=$(stat -c%s /src/x0)" in s

