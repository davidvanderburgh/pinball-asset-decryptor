"""PAD-2396 — "Use my files as-is" goes by what a file is, not its name.

A King Kong mod's MP4s were refused for the card's .mov slots because of their
extension; renamed to .mov, the same bytes played.  MP4 and QuickTime are one
family of container, so they swap when the codec suits the slot.  A file of
another kind is refused whatever it is called.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from pinball_decryptor.core import checksums, video, video_slots as VS
from pinball_decryptor.webui import video_helpers as VH

H264 = ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
KINDS = {
    "h264.mp4": H264,
    "h264.mov": H264,
    "h264.mkv": H264,
    "prores.mov": ["-c:v", "prores_ks", "-pix_fmt", "yuv422p10le"],
    "vp9.webm": ["-c:v", "libvpx-vp9", "-pix_fmt", "yuv420p"],
}


@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    ffmpeg = video.find_ffmpeg()
    if not ffmpeg:
        pytest.skip("ffmpeg not available")
    d = tmp_path_factory.mktemp("clips")
    src = ["-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=0.5"]
    for name, codec in KINDS.items():
        r = subprocess.run([ffmpeg, "-y", *src, *codec, str(d / name)],
                           capture_output=True)
        if r.returncode:
            pytest.skip("this ffmpeg can't make %s" % name)
    r = subprocess.run([ffmpeg, "-y", "-f", "lavfi", "-i",
                        "sine=duration=0.5", "-c:a", "aac",
                        str(d / "sound.mp4")], capture_output=True)
    assert r.returncode == 0
    return d


def _slot(tmp_path, clips, ext, stock=None):
    p = tmp_path / "assets" / "video" / ("intro" + ext)
    p.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(clips / (stock or "h264" + ext), p)
    return VS.VideoSlot(rel_path="video/intro" + ext, abs_path=str(p),
                        ext=ext, info=video.detect_video_info(str(p)),
                        size=p.stat().st_size, probed=True)


def _mine(tmp_path, clips, made, name):
    p = tmp_path / "mine" / name
    p.parent.mkdir(exist_ok=True)
    shutil.copy2(clips / made, p)
    return str(p)


def _stage(slot, rep):
    return VS.stage_replacements({slot.rel_path: slot}, {slot.rel_path: rep},
                                 no_conversion=True)


@pytest.mark.parametrize("slot_ext, made", [
    (".mov", "h264.mp4"), (".mp4", "h264.mov"), (".mov", "h264.mov")])
def test_mp4_and_mov_swap_byte_for_byte(tmp_path, clips, slot_ext, made):
    slot = _slot(tmp_path, clips, slot_ext)
    rep = _mine(tmp_path, clips, made, made)
    assert VH.conv_mode(slot, rep, True, False) == "As-is"
    assert VH.noconv_conflict(slot, slot.rel_path, rep) is None
    assert _stage(slot, rep) == (1, [])
    assert Path(slot.abs_path).read_bytes() == Path(rep).read_bytes()


@pytest.mark.parametrize("made, name, says", [
    ("h264.mkv", "clip.mov", "MKV"),        # wrongly named
    ("h264.mkv", "clip.mkv", "MKV"),
    ("vp9.webm", "clip.mp4", "WebM"),       # wrongly named
    ("vp9.webm", "clip.webm", "WebM"),
])
def test_another_kind_is_refused_and_named(tmp_path, clips, made, name, says):
    slot = _slot(tmp_path, clips, ".mov")
    before = Path(slot.abs_path).read_bytes()
    rep = _mine(tmp_path, clips, made, name)
    assert VH.conv_mode(slot, rep, True, False) == "✗ needs .mov"
    staged, failures = _stage(slot, rep)
    assert staged == 0
    why = failures[0][1]
    assert "no conversion" in why and says in why and name in why
    assert says in VH.noconv_conflict(slot, slot.rel_path, rep)
    assert Path(slot.abs_path).read_bytes() == before


def test_the_right_container_with_the_wrong_codec_is_refused(tmp_path, clips):
    slot = _slot(tmp_path, clips, ".mov")
    rep = _mine(tmp_path, clips, "prores.mov", "clip.mp4")
    assert VH.conv_mode(slot, rep, True, False) == "✗ wrong format"
    staged, failures = _stage(slot, rep)
    assert staged == 0 and "prores" in failures[0][1].lower()


def test_a_file_with_no_picture_is_refused(tmp_path, clips):
    slot = _slot(tmp_path, clips, ".mov")
    staged, failures = _stage(slot, _mine(tmp_path, clips, "sound.mp4",
                                          "clip.mp4"))
    assert staged == 0 and len(failures) == 1


def test_a_same_named_file_stays_the_users_word(tmp_path, clips):
    """Its codec only warns in the list, as before; the build copies it."""
    slot = _slot(tmp_path, clips, ".mov")
    rep = _mine(tmp_path, clips, "prores.mov", "clip.mov")
    assert VH.conv_mode(slot, rep, True, False) == "✗ wrong format"
    assert _stage(slot, rep) == (1, [])


def test_judged_by_the_stock_clip_not_an_earlier_replacement(tmp_path, clips):
    """A ProRes file already in the slot doesn't make the slot ProRes."""
    slot = _slot(tmp_path, clips, ".mov", stock="prores.mov")
    stock = tmp_path / "stock.mov"
    shutil.copy2(clips / "h264.mov", stock)
    good = _mine(tmp_path, clips, "h264.mp4", "good.mp4")
    bad = _mine(tmp_path, clips, "prores.mov", "bad.mp4")
    pristine = VS.pristine_slot(slot, str(stock))
    assert VS.asis_conflicts([(pristine, good), (pristine, bad)])[0] is None
    assert VS.asis_conflict(pristine, bad)
    assert VH.conv_mode(slot, good, True, False, str(stock)) == "As-is"
    assert VH.conv_mode(slot, bad, True, False, str(stock)) == "✗ wrong format"


def test_without_ffmpeg_the_container_decides(tmp_path, clips, monkeypatch):
    slot = _slot(tmp_path, clips, ".mov")
    rep = _mine(tmp_path, clips, "h264.mp4", "clip.mp4")
    mkv = _mine(tmp_path, clips, "h264.mkv", "clip.mov")
    monkeypatch.setattr(VS, "find_ffmpeg", lambda: None)
    for noconv in (True, False):
        ok, why = VS.stage_replacement(slot, rep, no_conversion=noconv)
        assert ok, why
        assert Path(slot.abs_path).read_bytes() == Path(rep).read_bytes()
        assert VS.stage_replacement(slot, mkv, no_conversion=noconv)[0] is False


def test_a_custom_format_is_still_refused(tmp_path, clips, monkeypatch):
    slot = _slot(tmp_path, clips, ".mov")
    monkeypatch.setattr(VS, "backend_for", lambda _p: object())
    ok, why = VS.stage_replacement(
        slot, _mine(tmp_path, clips, "h264.mov", "clip.mov"),
        no_conversion=True)
    assert ok is False and "re-encode" in why


def test_replace_from_folder_keeps_suiting_files_as_they_are(tmp_path, clips):
    from tests.test_gui_pad163 import _boxes, _scan_video
    from tests.webui_harness import web_app
    assets = tmp_path / "project"
    (assets / "video").mkdir(parents=True)
    mine = tmp_path / "bw"
    mine.mkdir()
    for name, made in (("Good", "h264.mp4"), ("Bad", "h264.mkv")):
        shutil.copy2(clips / "h264.mov", assets / "video" / (name + ".mov"))
        shutil.copy2(clips / made, mine / (name + os.path.splitext(made)[1]))
    checksums.generate_checksums(str(assets))
    with web_app(tmp_path, mfr="stern") as w:
        svc = _scan_video(w, str(assets))
        w.run(svc.video_no_conversion_var.set, True)
        w.drain()
        w.answers += [str(mine), "yes"]
        w.call("video.replace_from_folder")
        assert svc._asis == {"video/Bad.mov": False}
        assert w.run(svc._asis_for, "video/Good.mov") is True
        said = " ".join(str(b[2]) for b in _boxes(w))
        assert "the ones that suit their slot go on as they are (1)" in said
