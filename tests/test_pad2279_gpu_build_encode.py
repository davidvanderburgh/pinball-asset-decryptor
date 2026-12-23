"""PAD-2279: replacement clips made on the graphics card, when it is turned on
and can match the slot; libx264 otherwise, and whenever the card fails."""
import os
import copy

import pytest

from pinball_decryptor.core import build_encoder as be
from pinball_decryptor.core import video, video_slots as vs

def replace(info, **changes):
    info = copy.copy(info)
    vars(info).update(changes)
    return info


SLOT = video.VideoInfo(path="", duration=4.0, width=1360, height=768, fps=30.0,
                       vcodec="h264", profile="High", level=32,
                       has_audio=False)


@pytest.fixture
def rig(monkeypatch, tmp_path):
    """A converter whose ffmpeg only records its command line.  ``rig.fail``
    names the encoders that fall over, ``rig.made`` is what a probe of the
    result says."""
    class Rig:
        cmds, fail, made, detail, probes = [], (), SLOT, None, []
        dst = str(tmp_path / "out.mov")

        def go(self, info=SLOT, dst=None, **kw):
            self.cmds.clear()
            kw.setdefault("match_bitrate", 8_000_000)
            return video.transcode_video_to("src.mp4", dst or self.dst, info,
                                            **kw)

        def encoders(self):
            return [c[c.index("-c:v") + 1] for c in self.cmds]
    r = Rig()
    r.cmds, r.probes = [], []

    def run(cmd, limit, cancel_cb=None):
        r.cmds.append(list(cmd))
        if cancel_cb and cancel_cb():
            return 1, b"", "cancelled"
        if cmd[cmd.index("-c:v") + 1] in r.fail:
            return 1, b"encoder fell over", None
        with open(cmd[-1], "wb") as f:
            f.write(b"x" * 4_000_000)
        return 0, b"", None
    works = {"now": True}
    r.works = works
    monkeypatch.setattr(video, "_run_ffmpeg_watched", run)
    monkeypatch.setattr(video, "find_ffmpeg", lambda: "ff")
    monkeypatch.setattr(video, "probe_duration", lambda p: 4.0)
    monkeypatch.setattr(video, "detect_video_info", lambda p: r.made)
    monkeypatch.setattr(be, "_works", {})
    monkeypatch.setattr(be, "_probe",
                        lambda ff: r.probes.append(ff) or works["now"])
    monkeypatch.setattr(be, "_on", False)
    monkeypatch.delenv("PAD_BUILD_ENCODER", raising=False)
    return r


def test_off_by_default_and_never_even_tested(rig):
    ok, detail = rig.go()
    assert ok and rig.encoders() == ["libx264"] and rig.probes == []
    assert be.made_by(detail) == ""


def test_off_leaves_the_command_line_as_it_always_was(rig):
    rig.go()
    cmd = rig.cmds[0]
    i = cmd.index("-c:v")
    assert cmd[i:i + 14] == [
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-profile:v", "high",
        "-level", "3.2", "-b:v", "8000000", "-maxrate", "8000000",
        "-bufsize", "16000000"]


@pytest.mark.parametrize("profile,bf,pinned", [
    ("High", "3", "high"), ("Main", "3", "main"),
    ("Constrained Baseline", "0", "baseline")])
def test_on_keeps_the_slots_profile_level_and_rate(rig, profile, bf, pinned):
    be.set_enabled(True)
    info = replace(SLOT, profile=profile)
    rig.made = info
    ok, detail = rig.go(info)
    assert ok and rig.encoders() == ["h264_nvenc"]
    cmd = rig.cmds[0]
    arg = lambda k: cmd[cmd.index(k) + 1]                   # noqa: E731
    assert (arg("-bf"), arg("-profile:v")) == (bf, pinned)
    # stamped on afterwards: NVENC refuses a clip too big for its level
    assert "-level" not in cmd
    assert arg("-bsf:v").startswith("h264_metadata=level=32:sei_user_data=")
    assert arg("-dpb_size") == ("3" if bf == "0" else "4")
    assert (arg("-b:v"), arg("-maxrate")) == ("8000000", "8000000")
    assert be.made_by(detail) == "gpu"


@pytest.mark.parametrize("profile,level,held,bf", [
    ("Constrained Baseline", 30, "1", "0"),     # every stock TMNT clip
    ("Main", 30, "1", "0"), ("Main", 41, "4", "3")])
def test_a_clip_too_big_for_its_level_asks_for_no_more_frames(
        rig, profile, level, held, bf):
    """Stern's clips are 1360x768 at level 3.0, which NVENC won't encode to."""
    be.set_enabled(True)
    rig.made = info = replace(SLOT, profile=profile, level=level)
    assert rig.go(info)[0] and rig.encoders() == ["h264_nvenc"]
    cmd = rig.cmds[0]
    assert cmd[cmd.index("-dpb_size") + 1] == held
    assert cmd[cmd.index("-bf") + 1] == bf
    assert cmd[cmd.index("-bsf:v") + 1].startswith(
        "h264_metadata=level=%d:" % level)


def test_best_quality_uses_the_cards_own_scale_then_the_held_rate(rig):
    be.set_enabled(True)
    ok, _ = rig.go(best_quality=True, match_bitrate=30_000_000)
    assert ok and rig.encoders() == ["h264_nvenc"] * 2
    first, second = rig.cmds
    assert first[first.index("-cq") + 1] == str(be.BEST_CQ)
    assert "-crf" not in first and "-cq" not in second
    assert second[second.index("-b:v") + 1] == "30000000"


@pytest.mark.parametrize("info,dst,kw", [
    (replace(SLOT, keyint=4), "o.mov", {}),
    (SLOT, "o.mov", {"max_bytes": 5_000_000}),
    (SLOT, "o.mov", {"match_bitrate": None}),
    (replace(SLOT, profile="High 10"), "o.mov", {}),
    (replace(SLOT, width=128, height=64), "o.mov", {}),
    (None, "o.mov", {}),
    (replace(SLOT, vcodec="prores", profile="HQ"), "o.mov", {}),
    (replace(SLOT, vcodec="prores", has_alpha=True), "o.mov", {}),
    (replace(SLOT, vcodec="vp9", profile="Profile 0"), "o.webm", {}),
    (replace(SLOT, vcodec="theora", profile=""), "o.ogv", {}),
])
def test_clips_the_card_cannot_match_stay_on_the_processor(
        rig, tmp_path, info, dst, kw):
    be.set_enabled(True)
    ok, detail = rig.go(info, str(tmp_path / dst), **kw)
    assert ok and "h264_nvenc" not in rig.encoders()
    assert be.made_by(detail) == ""


def test_a_clip_the_card_fails_on_is_made_by_the_processor(rig):
    be.set_enabled(True)
    rig.fail = ("h264_nvenc",)
    ok, detail = rig.go()
    assert ok and rig.encoders() == ["h264_nvenc", "libx264"]
    assert be.made_by(detail) == ""
    # The card still passes its test, so the next clip tries it again ...
    rig.go()
    assert rig.encoders() == ["h264_nvenc", "libx264"]
    # ... until it no longer does.
    rig.works["now"] = False
    rig.go()
    rig.go()
    assert rig.encoders() == ["libx264"]


def test_a_busy_card_is_not_written_off(rig):
    """A driver takes only so many clips at once: a refusal while others are
    on the card says nothing about the card."""
    be.set_enabled(True)
    assert be.available("ff")
    rig.works["now"] = False
    with be.encoding():
        be.failed("ff")
    assert be.available("ff")
    be.failed("ff")
    assert not be.available("ff")


def test_no_working_card_means_the_processor(rig):
    be.set_enabled(True)
    rig.works["now"] = False
    ok, _ = rig.go()
    assert ok and rig.encoders() == ["libx264"]


def test_cancel_does_not_start_the_clip_again(rig):
    be.set_enabled(True)
    assert rig.go(cancel_cb=lambda: True) == (False, "cancelled")
    assert rig.encoders() == ["h264_nvenc"]


@pytest.mark.parametrize("made", [
    replace(SLOT, level=40), None, replace(SLOT, profile="High 4:4:4")])
def test_a_clip_above_the_slot_is_made_again(rig, made):
    be.set_enabled(True)
    rig.made = made
    ok, detail = rig.go()
    assert ok and rig.encoders() == ["h264_nvenc", "libx264"]
    assert be.made_by(detail) == ""


def test_the_environment_wins(rig, monkeypatch):
    be.set_enabled(True)
    monkeypatch.setenv("PAD_BUILD_ENCODER", "x264")
    assert not be.enabled()
    be.set_enabled(False)
    monkeypatch.setenv("PAD_BUILD_ENCODER", "nvenc")
    assert be.enabled()


def _slot(tmp_path, enc=""):
    """A slot whose clip carries the graphics card's mark, or none."""
    path = tmp_path / "video" / "a.mov"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(b"clip" + (bytes.fromhex(be._MARK) if enc else b""))
    return vs.VideoSlot(rel_path="video/a.mov", abs_path=str(path), ext=".mov",
                        info=SLOT, size=4, probed=True)


def test_a_clip_with_no_known_level_is_signed_too():
    assert be.level_args(["-profile:v", "main"], SLOT)[-2:] == [
        "-bsf:v", "h264_metadata=sei_user_data=%s+h264_nvenc" % be._MARK]


def test_an_empty_or_missing_clip_has_no_mark(tmp_path):
    (tmp_path / "e.mov").write_bytes(b"")
    assert be.made_by_file(str(tmp_path / "e.mov")) == ""
    assert be.made_by_file(str(tmp_path / "gone.mov")) == ""


@pytest.mark.parametrize("enc,on,kept", [
    ("", True, True), ("", False, True), ("gpu", True, True),
    ("gpu", False, False)])
def test_only_turning_it_off_remakes_clips(rig, tmp_path, enc, on, kept):
    slot = _slot(tmp_path, enc)
    cache = vs.StagedCache(str(tmp_path))
    cache.record(slot, "r")         # told nothing: the clip says who made it
    cache.save()
    be.set_enabled(on)
    assert vs.StagedCache(str(tmp_path)).fresh(slot, "r") is kept


def test_the_stern_caches_follow_the_same_rule(rig, tmp_path):
    from pinball_decryptor.plugins.stern import attract_items, clip_variants
    out = _slot(tmp_path).abs_path
    cache = clip_variants._Cache(str(tmp_path))
    cache.record("k", "r", out, "gpu")
    assert not cache.fresh("k", "r", out)
    assert not attract_items._staged_fresh(cache.entries["k"], "r", out)
    be.set_enabled(True)
    assert cache.fresh("k", "r", out)
    assert attract_items._staged_fresh(cache.entries["k"], "r", out)


def test_staging_marks_what_the_card_made(rig, tmp_path, monkeypatch):
    slot = _slot(tmp_path)
    src = tmp_path / "mine.mp4"
    src.write_bytes(b"mine")

    def stage(slot, *a, **k):
        with open(slot.abs_path, "wb") as f:
            f.write(b"new" + bytes.fromhex(be._MARK))
        return True, "encoded at 8 Mbps, " + be.NOTE
    monkeypatch.setattr(vs, "stage_replacement", stage)
    monkeypatch.setattr(vs, "detect_video_info", lambda p: SLOT)
    vs.stage_replacements({slot.rel_path: slot}, {slot.rel_path: str(src)},
                          assets_dir=str(tmp_path))
    entry = vs.StagedCache(str(tmp_path)).entries[slot.rel_path]
    assert entry["enc"] == "gpu"


@pytest.mark.parametrize("card", ["stand-in", "real"])
def test_a_clip_made_ahead_of_the_build_follows_the_option(
        tmp_path, monkeypatch, card):
    """PAD-2278's early conversions: the build keeps one the card made while
    the option is on, and makes it again once it is off."""
    import shutil
    from tests import test_pad2278_convert_ahead as ahead
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("needs ffmpeg")
    monkeypatch.delenv("PAD_BUILD_ENCODER", raising=False)
    if card == "stand-in":
        monkeypatch.setattr(be, "available", lambda _ffmpeg: True)
        monkeypatch.setattr(be, "encoder_args", lambda info: [
            "-c:v", "libx264", "-pix_fmt", "yuv420p"])
        monkeypatch.setattr(be, "level_args", lambda args, info: list(args) + [
            "-bsf:v", "h264_metadata=sei_user_data=%s+h264_nvenc" % be._MARK])
    elif not be.available(ffmpeg):
        pytest.skip("needs an NVIDIA graphics card")
    real_clip = ahead._clip
    monkeypatch.setattr(ahead, "_clip", lambda path, secs, size, color:
                        real_clip(path, secs, "320x180" if color == "red"
                                  else "640x360", color))
    before = be._on
    try:
        be.set_enabled(True)
        assets, staging = ahead._project(tmp_path, "video")
        ahead._ahead("video", assets, staging)
        assert ahead._build("video", assets, staging) == (2, 0, [])
        clips = [s.abs_path for s in staging["slots_by_rel"].values()]
        assert [be.made_by_file(c) for c in clips] == ["gpu", "gpu"]
        assert ahead._build("video", assets, staging) == (0, 0, [])
        be.set_enabled(False)
        assert ahead._build("video", assets, staging) == (0, 2, [])
        assert [be.made_by_file(c) for c in clips] == ["", ""]
    finally:
        be.set_enabled(before)
