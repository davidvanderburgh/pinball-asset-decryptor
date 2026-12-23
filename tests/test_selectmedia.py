"""selectmedia.py - the boot selector's media preparation tool (item 90 v2), pure-python parts.

Everything a card or ffmpeg is NOT needed for: the PNG trim, the GIF parser and
budget planner, the WAV contract, the synthetic sounds, the manifest shape, the
size defaults, the name and output refusals, and a `prepare` run fed with loose
files only (synthetic sounds, PIL art) that must produce a valid media.json.
The ffmpeg-backed encoders get one real run each where ffmpeg exists.
"""
import json
import os
import shutil
import struct
import sys
import wave
import zlib

import pytest

RIG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "tools", "spike2_emu")

pytestmark = pytest.mark.skipif(not os.path.isfile(os.path.join(RIG, "selectmedia.py")),
                                reason="selectmedia.py not present")

HAS_FFMPEG = shutil.which("ffmpeg") is not None


@pytest.fixture()
def sm():
    if RIG not in sys.path:
        sys.path.insert(0, RIG)
    import selectmedia
    return selectmedia


def _no_src(m):
    """A manifest copy without the sound-SOURCE keys (sound_move_source /
    sound_confirm_source top-level, music_source per image), so a test can
    assert the media SHAPE against the pre-source expected dict and check
    the sources separately (item 90's changed-sound staleness)."""
    m = dict(m)
    m.pop("sound_move_source", None)
    m.pop("sound_confirm_source", None)
    m["images"] = [{k: v for k, v in im.items() if k != "music_source"}
                   for im in m["images"]]
    return m


# ---- helpers that build tiny media by hand ---------------------------------------------------
def _chunk(ctype, body):
    return struct.pack(">I", len(body)) + ctype + body + struct.pack(">I", zlib.crc32(ctype + body) & 0xFFFFFFFF)


def tiny_png(w=4, h=3, rgba=(200, 40, 60, 255)):
    """A valid RGBA PNG of one colour, written by hand (no PIL)."""
    row = b"\x00" + bytes(rgba) * w
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", zlib.compress(row * h)) + _chunk(b"IEND", b""))


def _rgba_png(w, h, rgba, block=None):
    """An RGBA PNG of one colour, optionally with a rectangle of a second
    one, written by hand.

    A REAL LOGO IS TRANSPARENT with anything at all stored under the alpha,
    and a stub without that cannot show the bug that made (the first real
    random card came out as a magenta box)."""
    bx0, by0, bx1, by1 = block[0] if block else (0, 0, 0, 0)
    fill = bytes(rgba)
    mark = bytes(block[1]) if block else b""
    rows = bytearray()
    for y in range(h):
        rows += b"\x00"
        for x in range(w):
            rows += mark if (block and bx0 <= x < bx1 and by0 <= y < by1) else fill
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", zlib.compress(bytes(rows))) + _chunk(b"IEND", b""))


def tiny_gif(frames=2, delay_cs=10, w=1, h=1, gce=True):
    """A minimal animated GIF: 1x1 frames, one global colour table, LZW bodies borrowed
    from the canonical smallest GIF."""
    out = bytearray(b"GIF89a" + struct.pack("<HHBBB", w, h, 0x80, 0, 0) + b"\x00\x00\x00\xff\xff\xff")
    for _ in range(frames):
        if gce:
            out += b"\x21\xf9\x04\x00" + struct.pack("<H", delay_cs) + b"\x00\x00"
        out += b"\x2c" + struct.pack("<HHHH", 0, 0, w, h) + b"\x00" + b"\x02\x02\x44\x01\x00"
    out += b"\x3b"
    return bytes(out)


def write_wav(path, rate=44100, channels=2, seconds=0.05, sampwidth=2, amp=8000):
    n = int(rate * seconds)
    frames = bytearray()
    for i in range(n):
        v = amp if (i // 50) % 2 == 0 else -amp
        for _ in range(channels):
            frames += struct.pack("<h", v) if sampwidth == 2 else bytes([(v >> 8) & 0xFF])
    with wave.open(path, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(sampwidth)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return path


# ============================================================================ PNG trim
def test_trim_png_cuts_the_slot_replace_padding(sm):
    """The 1987 card's logo is a 71,925-byte PNG zero-padded to the stock 379,645 bytes:
    everything after IEND+8 goes, a clean PNG comes back byte-identical."""
    png = tiny_png()
    padded = png + b"\x00" * 1000
    assert sm.trim_png(padded) == png
    assert sm.trim_png(png) == png
    assert sm.png_size(png) == (4, 3)


def test_trim_png_refuses_non_png_and_truncated(sm):
    with pytest.raises(sm.Refused):
        sm.trim_png(b"GIF89a" + b"\x00" * 40)
    png = tiny_png()
    with pytest.raises(sm.Refused):
        sm.trim_png(png[:-4])            # IEND chunk cut short


# ============================================================================ GIF parser
def test_gif_info_counts_frames_and_delays(sm):
    gi = sm.gif_info(tiny_gif(frames=3, delay_cs=10))
    assert (gi["w"], gi["h"], gi["frames"]) == (1, 1, 3)
    assert gi["delays_ms"] == [100, 100, 100]
    assert gi["duration_ms"] == 300


def test_gif_info_zero_delay_reads_as_the_selectors_100ms(sm):
    gi = sm.gif_info(tiny_gif(frames=2, delay_cs=0))
    assert gi["delays_ms"] == [sm.GIF_DEFAULT_DELAY_MS] * 2
    gi = sm.gif_info(tiny_gif(frames=2, gce=False))
    assert gi["delays_ms"] == [sm.GIF_DEFAULT_DELAY_MS] * 2


def test_gif_fits_reports_every_cap(sm):
    ok = {"w": 512, "h": 288, "frames": sm.GIF_MAX_FRAMES, "bytes": sm.GIF_MAX_BYTES,
          "delays_ms": [], "duration_ms": 0}
    assert sm.gif_fits(ok) is None
    assert "frames" in sm.gif_fits(dict(ok, frames=sm.GIF_MAX_FRAMES + 1))
    assert ">" in sm.gif_fits(dict(ok, bytes=sm.GIF_MAX_BYTES + 1))
    assert "x" in sm.gif_fits(dict(ok, w=640, h=360))


# ============================================================================ GIF planner
def test_the_contract_is_five_seconds_at_thirty(sm):
    """David, 2026-09-03: 'run at original fps (minimum 30fps would be
    ideal). we can limit them to 5 second clips' - the frame cap is the
    product of the two, and the byte cap clears a busy 5 s clip at 512x288
    (measured 7.65 MB)."""
    assert sm.GIF_MAX_SECONDS == 5.0 and sm.GIF_MAX_NATIVE_FPS == 30
    assert sm.GIF_MAX_FRAMES == 150
    assert sm.GIF_MAX_BYTES >= 8 << 20
    assert sm.GIF_MAX_FPS >= sm.GIF_MAX_NATIVE_FPS


def test_gif_first_plan_keeps_the_rate_and_cuts_the_length(sm):
    """An EXPLICIT ask past the caps loses LENGTH, never rate: 13 s at 30 fps
    is 5 s at 30 fps (the old rate-first clamp made it 13 s at 2 fps, which
    is what David saw)."""
    p = sm.gif_first_plan((512, 288), 3, 10)
    assert (p.w, p.h, p.seconds, p.fps, p.frames) == (512, 288, 3.0, 10, 30)
    big = sm.gif_first_plan((1360, 768), 3, 10)
    assert big.w <= sm.GIF_MAX_W and big.h <= sm.GIF_MAX_H and big.w % 2 == 0
    assert abs(big.w / float(big.h) - 1360 / 768.0) < 0.02
    davids = sm.gif_first_plan((384, 216), 13, 30)     # 390 frames asked
    assert (davids.fps, davids.seconds, davids.frames) == (30, 5.0, 150)
    long = sm.gif_first_plan((512, 288), 5, 10)        # 50 frames: fits whole now
    assert (long.seconds, long.fps, long.frames) == (5.0, 10, 50)
    fast = sm.gif_first_plan((512, 288), 5, 50)        # 250 frames asked: 3 s at 50
    assert fast.fps == 50 and fast.frames == sm.GIF_MAX_FRAMES and abs(fast.seconds - 3.0) < 1e-6
    assert sm.gif_first_plan((512, 288), 5, 120).fps == sm.GIF_MAX_FPS
    very = sm.gif_first_plan((512, 288), 60, 10)       # 60 s asked: the 5 s cap
    assert very.frames <= sm.GIF_MAX_FRAMES and very.seconds == 5.0 and very.fps == 10
    with pytest.raises(sm.Refused):
        sm.gif_first_plan((512, 288), 0, 10)


def test_gif_native_plan_keeps_the_rate_and_cuts_the_length(sm):
    """David: '10fps sucks... make it the original fps', then 'minimum 30fps
    would be ideal... 5 second clips'.  The native plan keeps the source's
    rate (up to 30) and gives the loop the whole 5 s."""
    # a 30 fps source: the rate is kept, the loop is the whole 5 s
    p = sm.gif_native_plan((384, 216), 30)
    assert (p.fps, p.frames) == (30, 150) and abs(p.seconds - 5.0) < 1e-6
    # ...or the source's own length when that is shorter (David's 3.7 s clip)
    short = sm.gif_native_plan((384, 216), 30, 3.7)
    assert short.fps == 30 and abs(short.seconds - 3.7) < 1e-6 and short.frames == 111
    # 24 fps -> 5 s at 24 fps, 120 frames (not throttled, not cut)
    q = sm.gif_native_plan((384, 216), 24)
    assert (q.fps, q.frames) == (24, 120)
    # a slow source keeps its slow rate and the whole 5 s
    slow = sm.gif_native_plan((384, 216), 8)
    assert slow.fps == 8 and abs(slow.seconds - 5.0) < 1e-6
    # a 60 fps source halves cleanly to 30; absurd rates clamp, never below the floor
    assert sm.gif_native_plan((384, 216), 60).fps == 30
    assert sm.gif_native_plan((384, 216), 240).fps == sm.GIF_MAX_NATIVE_FPS
    assert sm.gif_native_plan((384, 216), 1).fps == sm.GIF_MIN_FPS
    # a longer ask than the cap is the cap
    assert sm.gif_native_plan((384, 216), 30, 13.0).seconds == 5.0
    # size is clamped like the other planner
    big = sm.gif_native_plan((1360, 768), 30)
    assert big.w <= sm.GIF_MAX_W and big.h <= sm.GIF_MAX_H


@pytest.mark.skipif(not HAS_FFMPEG, reason="no ffmpeg")
def test_probe_fps_reads_the_sources_rate(sm, tmp_path):
    """probe_fps reads the real frame rate; a non-video returns the default."""
    import subprocess
    ff = shutil.which("ffmpeg")
    clip = str(tmp_path / "c.mp4")
    subprocess.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc=size=64x64:rate=24:duration=1", clip],
                   check=True)
    assert abs(sm.probe_fps(clip, default=0) - 24) < 0.5
    assert sm.probe_fps(str(tmp_path / "nope.mp4"), default=7) == 7


@pytest.mark.parametrize("size", [(512, 288), (384, 216), (256, 144), (500, 200), (300, 170)])
@pytest.mark.parametrize("seconds,fps", [(5, 30), (3, 10), (1.7, 5), (5, 50), (2.5, 24)])
def test_gif_ladder_is_monotonic_bounded_and_finite(sm, size, seconds, fps):
    """Every step strictly lowers cost, never exceeds the caps, ends at the
    floor - including the 1.7 s / 5 fps corner where cutting to 1.5 s is the
    same 8 frames (that step is skipped, not re-encoded)."""
    lad = sm.gif_ladder(sm.gif_first_plan(size, seconds, fps))
    assert lad[0] == sm.gif_first_plan(size, seconds, fps)
    costs = [p.cost() for p in lad]
    assert all(a > b for a, b in zip(costs, costs[1:])), costs
    for p in lad:
        assert p.frames <= sm.GIF_MAX_FRAMES
        assert p.w <= sm.GIF_MAX_W and p.h <= sm.GIF_MAX_H
        assert p.w >= sm.GIF_MIN_W or p.w == lad[0].w
        assert p.fps >= sm.GIF_MIN_FPS
        assert p.seconds >= min(sm.GIF_MIN_SECONDS, lad[0].seconds)
        assert p.w % 2 == 0 and p.h % 2 == 0
    assert sm.gif_shrink(lad[-1]) is None
    assert 1 <= len(lad) <= 24


def test_gif_ladder_order_length_then_size_then_rate_last(sm):
    """THE RATE IS THE LAST THING TO GIVE (David: 'minimum 30fps would be
    ideal'): a 5 s / 30 fps clip that is over the byte cap loses a second
    first, then picture, and only then frame rate."""
    lad = sm.gif_ladder(sm.gif_first_plan((512, 288), 5, 30))
    assert [(p.seconds, p.w, p.fps) for p in lad[:4]] == \
        [(5.0, 512, 30), (4.0, 512, 30), (3.0, 512, 30), (2.0, 512, 30)]
    assert lad[4].w < 512 and lad[4].fps == 30, "then the picture shrinks"
    first_slower = next(i for i, p in enumerate(lad) if p.fps < 30)
    assert lad[first_slower - 1].w == 320 and lad[first_slower].fps == 24
    assert lad[-1] == sm.GifPlan(256, 144, 1.5, 5)


# ============================================================================ WAV contract + synth
def test_wav_contract(sm, tmp_path):
    good = write_wav(str(tmp_path / "g.wav"))
    assert sm.wav_contract_error(sm.wav_info(good)) is None
    mono = write_wav(str(tmp_path / "m.wav"), channels=1)
    assert sm.wav_contract_error(sm.wav_info(mono)) is None
    bad_rate = write_wav(str(tmp_path / "r.wav"), rate=48000)
    assert "48000" in sm.wav_contract_error(sm.wav_info(bad_rate))
    bad_width = write_wav(str(tmp_path / "w.wav"), sampwidth=1)
    assert "16-bit" in sm.wav_contract_error(sm.wav_info(bad_width))


def test_synth_click_and_chime_meet_the_contract(sm, tmp_path):
    for kind, secs in (("click", 0.040), ("chime", 0.400)):
        p = sm.synth_wav(kind, str(tmp_path / (kind + ".wav")))
        info = sm.wav_info(p)
        assert sm.wav_contract_error(info) is None
        assert info["channels"] == 2
        assert abs(info["seconds"] - secs) < 0.002
        peak, rms = sm.wav_stats(p)
        assert -8 < peak < -5, "the tones sit at about half scale"
        assert rms < peak
    with pytest.raises(sm.Refused):
        sm.synth_samples("buzz")


def test_apply_fade_ends_at_silence(sm):
    s = [10000] * 4410
    f = sm.apply_fade(s, 50)
    assert f[-1] == 0 and f[0] == 10000 and f[len(f) - 2205 + 1] < 10000


# ============================================================================ names, sizes, manifest
def test_panel_size_defaults(sm):
    # the selector's own card at 1360x768 (layout_compute mirrored): the
    # widest 16:9 the card allows, capped by the text block under it
    assert sm.panel_geometry(2) == (554, 294)
    assert sm.panel_geometry(3) == (341, 191)
    assert sm.panel_geometry(4) == (235, 132)
    assert sm.panel_size_for(2) == (522, 294)
    assert sm.panel_size_for(3) == (338, 190)
    assert sm.panel_size_for(4) == (234, 132)
    assert sm.panel_size_for(7) == (338, 190)
    assert sm.panel_size_for(1) == (522, 294)
    assert sm.panel_size_for(5) == (338, 190)
    for n in (1, 2, 3, 4, 5, 9):
        w, h = sm.panel_size_for(n)
        inner, art_h = sm.panel_geometry(n)
        assert w <= inner and h <= art_h and w % 2 == 0 and h % 2 == 0
        assert abs(w / float(h) - 16 / 9.0) < 0.03


def test_parse_size(sm):
    assert sm.parse_size("512x288") == (512, 288)
    assert sm.parse_size(" 384X216 ") == (384, 216)
    for bad in ("512", "512x", "axb", "4x4"):
        with pytest.raises(sm.Refused):
            sm.parse_size(bad)


@pytest.mark.parametrize("name", ["art0.png", "anim-1.gif", "My_Music.2.wav", "a"])
def test_media_names_accepted(sm, name):
    assert sm.check_media_name(name) == name


@pytest.mark.parametrize("name", ["", "sub/art.png", "sp ace.png", "..\\x", "ümlaut.png", "a;b"])
def test_media_names_refused(sm, name):
    with pytest.raises(sm.Refused):
        sm.check_media_name(name)


def test_manifest_shape_round_trips(sm):
    m = sm.build_manifest([("art0.png", None, None), ("art1.png", "anim1.gif", "music1.wav")],
                          "move.wav", "confirm.wav", 50)
    assert _no_src(m) == {
        "images": [{"art": "art0.png", "anim": None, "music": None, "confirm": None},
                   {"art": "art1.png", "anim": "anim1.gif", "music": "music1.wav", "confirm": None}],
        "sound_move": "move.wav", "sound_confirm": "confirm.wav", "volume": 50}
    # no sources were given, so the SOURCE keys are all null
    assert m["sound_move_source"] is None and m["sound_confirm_source"] is None
    assert sm.validate_manifest(json.loads(json.dumps(m))) == m
    assert sm.manifest_files(m) == ["art0.png", "art1.png", "anim1.gif", "music1.wav", "move.wav", "confirm.wav"]
    none = sm.build_manifest([(None, None, None)], None, None, 0)
    assert none["sound_move"] is None and none["images"][0]["art"] is None
    assert sm.manifest_files(none) == []


def test_manifest_carries_a_per_image_confirm(sm):
    """The image row's fourth field is that image's OWN confirm sound; a 3-field row
    (every older caller) still means 'falls back to the menu-wide one'.  The per-image
    file is a media name like any other: check_media_dir and the budget see it."""
    m = sm.build_manifest([("art0.png", None, None, "confirm0.wav"), ("art1.png", None, None)],
                          "move.wav", "confirm.wav", 50,
                          sources=[("auto", "none", "auto@350"), ("auto", "none")])
    got = {k: v for k, v in m["images"][0].items() if k != "music_source"}
    assert got == {
        "art": "art0.png", "anim": None, "music": None, "confirm": "confirm0.wav",
        "art_source": "auto", "anim_source": "none", "confirm_source": "auto@350"}
    assert m["images"][0]["music_source"] is None    # a 3-field source row
    assert m["images"][1]["confirm"] is None and m["images"][1]["confirm_source"] is None
    assert sm.validate_manifest(json.loads(json.dumps(m))) == m
    assert sm.manifest_files(m) == ["art0.png", "confirm0.wav", "art1.png", "move.wav", "confirm.wav"]
    with pytest.raises(sm.Refused):
        sm.build_manifest([("art0.png", None, None, "con firm0.wav")])
    for bad in ({"images": [{"art": None, "anim": None, "music": None, "confirm": "a/b.wav"}]},
                {"images": [{"art": None, "anim": None, "music": None, "confirm": 3}]},
                {"images": [{"art": None, "anim": None, "music": None, "confirm_source": 3}]},
                {"images": [{"art": None, "anim": None, "music": None, "confirm_wav": "x.wav"}]}):
        with pytest.raises(sm.Refused):
            sm.validate_manifest(bad)


@pytest.mark.parametrize("bad", [
    {"images": []},
    {"images": [{"art": "a/b.png", "anim": None, "music": None}]},
    {"images": [{"art": None, "anim": None, "music": None, "extra": 1}]},
    {"images": [{"art": None, "anim": None, "music": None}], "volume": 101},
    {"images": [{"art": None, "anim": None, "music": None}], "volume": "50"},
    {"images": [{"art": None, "anim": None, "music": None}], "sound_move": 3},
    {"images": "art0.png"},
])
def test_manifest_shape_refusals(sm, bad):
    with pytest.raises(sm.Refused):
        sm.validate_manifest(bad)


def test_build_manifest_refuses_bad_volume_and_names(sm):
    with pytest.raises(sm.Refused):
        sm.build_manifest([("art0.png", None, None)], volume=120)
    with pytest.raises(sm.Refused):
        sm.build_manifest([("art 0.png", None, None)])


def test_budget(sm):
    assert sm.check_budget({"a": 10, "b": 20}) == 30
    with pytest.raises(sm.Refused):
        sm.check_budget({"a": sm.MEDIA_BUDGET, "b": 1})


def test_parse_index_spec(sm):
    assert sm.parse_index_spec([], 3, "auto") == ["auto"] * 3
    assert sm.parse_index_spec(["1=x.gif"], 3, "none") == ["none", "x.gif", "none"]
    assert sm.parse_index_spec(["none", "2=auto"], 3, "auto") == ["none", "none", "auto"]
    for bad in (["3=auto"], ["-1=auto"], ["a=auto"]):
        with pytest.raises(sm.Refused):
            sm.parse_index_spec(bad, 3, "auto")


def test_split_source(sm, tmp_path):
    f = tmp_path / "card.raw"
    f.write_bytes(b"x")
    assert sm.split_source(str(f)) == (str(f), None)
    assert sm.split_source(str(f) + ":attract") == (str(f), "attract")
    with pytest.raises(sm.Refused):
        sm.split_source(str(tmp_path / "missing.raw") + ":attract")
    with pytest.raises(sm.Refused):
        sm.split_source(str(tmp_path / "missing.mov"))


def test_model_from_title(sm):
    assert sm.model_from_title("turtles_pro") == "pro"
    assert sm.model_from_title("king_kong_le") == "le"
    assert sm.model_from_title("godzilla_prem") == "prem"
    assert sm.model_from_title("jurassic_park_the_pin") == ""


# ============================================================================ output refusals
@pytest.mark.parametrize("out", ["/mnt/d/Pinball/images/x", "D:/Pinball/images/Stern/set",
                                 "D:\\Pinball\\images\\set"])
def test_refuses_output_under_the_card_library(sm, out):
    with pytest.raises(sm.Refused):
        sm.check_output_dir(out)


def test_accepts_other_outputs(sm, tmp_path):
    assert sm.check_output_dir(str(tmp_path / "set")) == str(tmp_path / "set")


# ============================================================================ check_media_dir
def _valid_set(sm, d):
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "art0.png"), "wb") as f:
        f.write(tiny_png())
    with open(os.path.join(d, "anim0.gif"), "wb") as f:
        f.write(tiny_gif(frames=3))
    sm.synth_wav("click", os.path.join(d, "move.wav"))
    m = sm.build_manifest([("art0.png", "anim0.gif", None)], "move.wav", None, 40)
    with open(os.path.join(d, "media.json"), "w") as f:
        json.dump(m, f)
    return m


def test_check_media_dir_passes_a_valid_set(sm, tmp_path):
    d = str(tmp_path / "set")
    m = _valid_set(sm, d)
    lines = []
    assert sm.check_media_dir(d, log=lines.append) == m
    assert any("media.json OK" in l for l in lines)
    assert any("art0.png" in l and "PNG 4x3" in l for l in lines)
    assert any("anim0.gif" in l and "3 frames" in l for l in lines)


def test_check_media_dir_refusals(sm, tmp_path):
    d = str(tmp_path / "set")
    _valid_set(sm, d)
    with open(os.path.join(d, "art0.png"), "ab") as f:
        f.write(b"\x00" * 8)                       # bytes after IEND
    with pytest.raises(sm.Refused):
        sm.check_media_dir(d, log=lambda s: None)
    _valid_set(sm, d)
    os.remove(os.path.join(d, "move.wav"))         # named but missing
    with pytest.raises(sm.Refused):
        sm.check_media_dir(d, log=lambda s: None)
    _valid_set(sm, d)
    with open(os.path.join(d, "anim0.gif"), "wb") as f:
        f.write(tiny_gif(frames=sm.GIF_MAX_FRAMES + 1))     # one frame too many
    with pytest.raises(sm.Refused):
        sm.check_media_dir(d, log=lambda s: None)
    _valid_set(sm, d)
    write_wav(os.path.join(d, "move.wav"), rate=48000)
    with pytest.raises(sm.Refused):
        sm.check_media_dir(d, log=lambda s: None)
    shutil.rmtree(d)
    with pytest.raises(sm.Refused):
        sm.check_media_dir(d, log=lambda s: None)


# ============================================================================ the CLI
def test_cli_synth_and_info_and_check(sm, tmp_path, capsys):
    out = str(tmp_path / "c.wav")
    assert sm.main(["synth", "click", out]) == 0
    assert sm.main(["info", out]) == 0
    assert "44100 Hz 2ch" in capsys.readouterr().out
    d = str(tmp_path / "set")
    _valid_set(sm, d)
    assert sm.main(["check", d]) == 0
    assert sm.main(["check", str(tmp_path / "nowhere")]) == 2
    assert "refused" in capsys.readouterr().out


def test_cli_sound_refuses_without_a_card(sm, tmp_path, capsys):
    assert sm.main(["sound", str(tmp_path / "no.raw"), "1717", str(tmp_path / "x.wav")]) == 2
    assert "refused" in capsys.readouterr().out


def test_prepare_refuses_the_card_library(sm, tmp_path, capsys):
    rc = sm.main(["prepare", "--primary", str(tmp_path / "a.raw"), "--out", "D:/Pinball/images/set",
                  "--art", "none", "--sound-move", "none", "--sound-confirm", "none"])
    assert rc == 2
    assert "card library" in capsys.readouterr().out


def test_prepare_from_loose_files_without_a_card(sm, tmp_path, capsys):
    """Nothing 'auto' -> no card is ever opened: synthetic sounds, no art, the manifest
    still comes out in shape, the stale-file sweep and the check run."""
    out = str(tmp_path / "set")
    os.makedirs(out)
    with open(os.path.join(out, "art5.png"), "wb") as f:
        f.write(tiny_png())                        # a leftover from a bigger set
    rc = sm.main(["prepare", "--primary", "a.raw", "--extra", "b.raw", "--out", out,
                  "--art", "none", "--sound-move", "synth", "--sound-confirm", "synth", "--volume", "35"])
    text = capsys.readouterr().out
    assert rc == 0, text
    with open(os.path.join(out, "media.json")) as f:
        m = json.load(f)
    assert _no_src(m) == {
        "images": [{"art": None, "anim": None, "music": None, "confirm": None,
                    "art_source": "none", "anim_source": "none",
                    "confirm_source": None}] * 2,
        "sound_move": "move.wav", "sound_confirm": "confirm.wav", "volume": 35}
    # the menu sounds were rendered from 'synth', recorded so a change is seen
    assert m["sound_move_source"] == "synth" and m["sound_confirm_source"] == "synth"
    assert all(im["music_source"] == "none" for im in m["images"])
    assert sm.wav_contract_error(sm.wav_info(os.path.join(out, "move.wav"))) is None
    assert not os.path.exists(os.path.join(out, "art5.png")), "stale media swept"
    assert "removed stale art5.png" in text
    assert "media.json OK" in text


def test_prepare_peak_levels_every_sound_to_one_mark(sm, tmp_path, capsys, monkeypatch):
    """--peak-dbfs (item 120, what mkjjpmulti.py passes for a JJP machine): the synthetic
    click (written at half scale, -6 dBFS), the chime and a quiet music bed all come out
    peaking at the mark by the tool's own probe, and levelling again changes nothing.
    Without the flag the click keeps its own level - the Stern card's media is untouched."""
    monkeypatch.setattr(sm, "find_ffmpeg", lambda name="ffmpeg": None)
    out = str(tmp_path / "set")
    music = write_wav(str(tmp_path / "m.wav"), seconds=0.2, amp=2000)
    rc = sm.main(["prepare", "--primary", "a.raw", "--out", out, "--art", "none",
                  "--music", "0=" + music, "--sound-move", "synth", "--sound-confirm", "synth",
                  "--peak-dbfs", "-12"])
    text = capsys.readouterr().out
    assert rc == 0, text
    for name in ("move.wav", "confirm.wav", "music0.wav"):
        peak, _rms = sm.wav_stats(os.path.join(out, name))
        assert abs(peak - (-12.0)) < 0.05, (name, peak)
    assert "level: move.wav peak -6.0 -> -12.0 dBFS" in text
    assert "already peaks at -12.0" in sm.level_wav(os.path.join(out, "move.wav"), -12.0)
    plain = str(tmp_path / "plain")
    assert sm.main(["prepare", "--primary", "a.raw", "--out", plain, "--art", "none",
                    "--sound-move", "synth", "--sound-confirm", "none"]) == 0
    assert abs(sm.wav_stats(os.path.join(plain, "move.wav"))[0] - (-6.0)) < 0.1


def test_level_wav_leaves_silence_alone(sm, tmp_path):
    quiet = write_wav(str(tmp_path / "q.wav"), amp=0)
    before = open(quiet, "rb").read()
    assert "silent" in sm.level_wav(quiet, -12.0)
    assert open(quiet, "rb").read() == before


def test_prepare_music_from_a_wav_needs_no_ffmpeg_when_already_conformant(sm, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(sm, "find_ffmpeg", lambda name="ffmpeg": None)
    out = str(tmp_path / "set")
    music = write_wav(str(tmp_path / "m.wav"), channels=1, seconds=0.2)
    rc = sm.main(["prepare", "--primary", "a.raw", "--out", out, "--art", "none",
                  "--music", "0=" + music, "--sound-move", "none", "--sound-confirm", "none"])
    assert rc == 0, capsys.readouterr().out
    info = sm.wav_info(os.path.join(out, "music0.wav"))
    assert info["channels"] == 2 and abs(info["seconds"] - 0.2) < 0.001
    bad = write_wav(str(tmp_path / "bad.wav"), rate=48000)
    rc = sm.main(["prepare", "--primary", "a.raw", "--out", out, "--art", "none",
                  "--music", "0=" + bad, "--sound-move", "none", "--sound-confirm", "none"])
    assert rc == 2 and "48000" in capsys.readouterr().out


# ============================================================================ ffmpeg-backed (real runs)
@pytest.mark.skipif(not HAS_FFMPEG, reason="no ffmpeg")
def test_scale_png_letterboxes_to_the_panel(sm, tmp_path):
    src = str(tmp_path / "src.png")
    with open(src, "wb") as f:
        f.write(tiny_png(40, 40))                  # square into a 16:9 panel
    out = str(tmp_path / "art.png")
    sm.scale_png(src, out, (64, 36))
    with open(out, "rb") as f:
        data = f.read()
    assert sm.png_size(data) == (64, 36)
    assert sm.trim_png(data) == data


@pytest.mark.skipif(not HAS_FFMPEG, reason="no ffmpeg")
def test_gif_fit_encodes_within_the_contract(sm, tmp_path):
    """A synthetic 2 s clip through the real two-pass recipe: frames = seconds*fps,
    the size is the plan's, the delay is 1/fps, and the file is a GIF the parser reads."""
    src = str(tmp_path / "src.mp4")
    ff = shutil.which("ffmpeg")
    import subprocess
    subprocess.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=2:size=128x72:rate=25",
                    "-pix_fmt", "yuv420p", src], check=True)
    out = str(tmp_path / "anim.gif")
    plan = sm.gif_first_plan((96, 54), 2, 10)
    info, used, tries = sm.gif_fit(src, out, plan, log=lambda s: None)
    assert tries == 1 and used == plan
    assert (info["w"], info["h"], info["frames"]) == (96, 54, 20)
    assert info["delays_ms"] == [100] * 20
    assert sm.gif_fits(info) is None


@pytest.mark.skipif(not HAS_FFMPEG, reason="no ffmpeg")
def test_normalise_wav_resamples_cuts_and_fades(sm, tmp_path):
    src = write_wav(str(tmp_path / "in.wav"), rate=48000, channels=1, seconds=1.0)
    out = str(tmp_path / "out.wav")
    sm.normalise_wav(src, out, max_seconds=0.5, fade_ms=100)
    info = sm.wav_info(out)
    assert sm.wav_contract_error(info) is None
    assert info["channels"] == 2 and abs(info["seconds"] - 0.5) < 0.01
    with wave.open(out, "rb") as w:
        w.setpos(w.getnframes() - 1)
        last = struct.unpack("<hh", w.readframes(1))
    assert max(abs(v) for v in last) < 200, "faded to silence"


# ============================================================================ v3: per-image specs
def test_anim_specs_parse_start_length_and_fps(sm):
    """'N=auto@START[:SECONDS[:FPS]]' and 'N=PATH@...' per image; the run's --start/
    --seconds/--fps fill what the spec leaves out; a bare value applies to every image."""
    vals = sm.parse_index_spec(["1=auto@12:2.5:8", "0=/x/clip.mp4@3"], 3, "none")
    a = [sm.parse_anim_spec(v, start=0.0, seconds=3.0, fps=10) for v in vals]
    # only start was pinned, so seconds/fps are free to follow the source
    assert a[0] == {"kind": "file", "source": "/x/clip.mp4", "start": 3.0, "seconds": 3.0, "fps": 10,
                    "seconds_explicit": False, "fps_explicit": False, "spec": "/x/clip.mp4@3"}
    # all three pinned
    assert a[1] == {"kind": "auto", "source": None, "start": 12.0, "seconds": 2.5, "fps": 8,
                    "seconds_explicit": True, "fps_explicit": True, "spec": "auto@12:2.5:8"}
    assert a[2] == {"kind": "none", "spec": "none"}
    bare = [sm.parse_anim_spec(v) for v in sm.parse_index_spec(["auto@1"], 2, "none")]
    assert [b["start"] for b in bare] == [1.0, 1.0] and [b["kind"] for b in bare] == ["auto", "auto"]
    assert all(not b["fps_explicit"] and not b["seconds_explicit"] for b in bare)
    # a bare 'auto' pins nothing: the defaults fill in, and both are free
    assert sm.parse_anim_spec("auto", 4, 2, 6) == {"kind": "auto", "source": None, "start": 4.0,
                                                   "seconds": 2.0, "fps": 6, "seconds_explicit": False,
                                                   "fps_explicit": False, "spec": "auto"}
    card = sm.parse_anim_spec("/d/card.raw:attract@20:2:8")
    assert card["kind"] == "file" and card["source"] == "/d/card.raw:attract"
    assert (card["start"], card["seconds"], card["fps"]) == (20.0, 2.0, 8)
    win = sm.parse_anim_spec("C:\\clips\\a.mp4@1.5")
    assert win["source"] == "C:\\clips\\a.mp4" and win["start"] == 1.5
    lit = sm.parse_anim_spec("/x/clip@home.mp4")           # a literal '@' in a name stays a path
    assert lit["source"] == "/x/clip@home.mp4" and lit["start"] == 0.0


@pytest.mark.parametrize("bad", ["auto@", "auto@x", "auto@-1", "auto@1:0", "auto@1:2:0", "none@3", "", "@3",
                                 "/x/clip.mp4@1:2:3:4"])
def test_anim_spec_refusals(sm, bad):
    with pytest.raises(sm.Refused):
        sm.parse_anim_spec(bad)


def test_art_specs_parse_stills_videos_and_frames(sm):
    vals = sm.parse_index_spec(["0=/x/clip.mp4@3", "2=/y/still.png"], 3, "auto")
    a = [sm.parse_art_spec(v) for v in vals]
    assert a[0] == {"kind": "video", "source": "/x/clip.mp4", "at": 3.0, "spec": "/x/clip.mp4@3"}
    assert a[1] == {"kind": "auto", "spec": "auto"}
    assert a[2] == {"kind": "file", "source": "/y/still.png", "spec": "/y/still.png"}
    assert sm.parse_art_spec("none") == {"kind": "none", "spec": "none"}
    assert sm.parse_art_spec("/x/Clip.MOV")["at"] == 0.0, "a bare video is its first frame"
    assert sm.parse_art_spec("/x/clip.mkv@0.5")["at"] == 0.5
    # the clips PAD extracts from a JJP game (item 120): GNR's are VP9 .webm, a few .flv
    assert sm.parse_art_spec("/v/Attract_Montage_1.webm@1") == {
        "kind": "video", "source": "/v/Attract_Montage_1.webm", "at": 1.0, "spec": "/v/Attract_Montage_1.webm@1"}
    assert sm.parse_art_spec("/v/intro.FLV")["kind"] == "video" and sm.is_video_path("/v/a.webm")
    assert sm.parse_art_spec("/x/logo@2x.png") == {"kind": "file", "source": "/x/logo@2x.png", "spec": "/x/logo@2x.png"}
    for bad in ("/y/still.png@3", "/x/clip.mp4@", "/x/clip.mp4@1:2", "", "@3"):
        with pytest.raises(sm.Refused):
            sm.parse_art_spec(bad)


def test_still_kind_by_signature(sm, tmp_path):
    cases = {"p.png": tiny_png(), "j.jpg": b"\xff\xd8\xff\xe0" + b"\x00" * 20, "g.gif": tiny_gif(),
             "b.bmp": b"BM" + b"\x00" * 20, "t.tif": b"II*\x00" + b"\x00" * 20,
             "w.webp": b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 8}
    want = {"p.png": "PNG", "j.jpg": "JPEG", "g.gif": "GIF", "b.bmp": "BMP", "t.tif": "TIFF", "w.webp": "WebP"}
    for fn, data in cases.items():
        p = tmp_path / fn
        p.write_bytes(data)
        assert sm.still_kind(str(p)) == want[fn]
    raw = tmp_path / "card.raw"
    raw.write_bytes(b"\x00" * 4096)                  # a disk image's MBR area
    assert sm.still_kind(str(raw)) is None
    mp4 = tmp_path / "c.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x00" * 16)
    assert sm.still_kind(str(mp4)) is None


def test_prepare_refuses_a_non_image_as_art(sm, tmp_path, capsys):
    """A card handed in as art (or any non-image) is refused by signature before any
    decoder touches it - no ffmpeg, no PIL, no card open."""
    raw = tmp_path / "turtles.raw"
    raw.write_bytes(b"\x00" * 4096)
    out = str(tmp_path / "set")
    rc = sm.main(["prepare", "--visual-only", "--primary", "a.raw", "--out", out,
                  "--art", "0=" + str(raw), "--anim", "none"])
    text = capsys.readouterr().out
    assert rc == 2 and "refused" in text and "not a still image" in text and "VIDEO@T" in text
    assert not os.path.exists(os.path.join(out, "media.json"))
    rc = sm.main(["prepare", "--visual-only", "--primary", "a.raw", "--out", out,
                  "--art", "0=" + str(tmp_path / "missing.png"), "--anim", "none"])
    assert rc == 2 and "is not a file" in capsys.readouterr().out


# ============================================================================ v3: the sidecar cache
def test_cache_matches_on_source_mtime_size_and_params(sm, tmp_path):
    src = tmp_path / "src.png"
    src.write_bytes(tiny_png())
    stamp = sm.source_stamp(str(src))
    assert stamp["source"] == os.path.abspath(str(src)) and stamp["size"] == len(tiny_png())
    params = {"kind": "file", "size": (64, 36)}
    target = str(tmp_path / "art0.png")
    assert not sm.is_cached(target, stamp, params), "no target, no sidecar"
    with open(target, "wb") as f:
        f.write(tiny_png())
    assert not sm.is_cached(target, stamp, params), "a target without a sidecar is never trusted"
    sm.write_sidecar(target, stamp, params)
    assert os.path.isfile(target + sm.SIDECAR_SUFFIX)
    assert sm.is_cached(target, stamp, params)
    side = sm.read_sidecar(target)
    assert side["params"] == {"kind": "file", "size": [64, 36]}
    assert sm.cache_matches(side, stamp, {"kind": "file", "size": [64, 36]}), "tuple vs list is no difference"
    assert not sm.cache_matches(side, dict(stamp, mtime=stamp["mtime"] + 1), params), "mtime"
    assert not sm.cache_matches(side, dict(stamp, size=stamp["size"] + 1), params), "size"
    assert not sm.cache_matches(side, dict(stamp, source=stamp["source"] + ".x"), params), "path"
    assert not sm.cache_matches(side, stamp, {"kind": "file", "size": [32, 18]}), "params"
    assert not sm.cache_matches(side, stamp, {"kind": "video", "size": [64, 36], "at": 1.0}), "params"
    assert not sm.cache_matches(None, stamp, params) and not sm.cache_matches("junk", stamp, params)
    # the source rewritten (a new mtime, same size) -> a fresh stamp misses
    os.utime(str(src), (1000000000, 1000000000))
    assert not sm.is_cached(target, sm.source_stamp(str(src)), params)
    with open(target + sm.SIDECAR_SUFFIX, "w") as f:
        f.write("{not json")
    assert sm.read_sidecar(target) is None and not sm.is_cached(target, stamp, params)
    os.remove(target)
    sm.write_sidecar(target, stamp, params)
    assert not sm.is_cached(target, stamp, params), "a sidecar without its file"
    sm.drop_sidecar(target)
    sm.drop_sidecar(target)                          # twice is fine
    assert sm.read_sidecar(target) is None


def _fake_encoders(sm, monkeypatch, counts):
    """scale_png / gif_fit stand-ins that write tiny valid media and count their calls."""
    def fake_scale(src, out, size, seek=None):
        counts["art"] += 1
        with open(out, "wb") as f:
            f.write(tiny_png(*size))
        return out

    def fake_gif(src, out, plan, start=0.0, workdir=None, log=None):
        counts["anim"] += 1
        counts["last_plan"] = (plan, start)
        with open(out, "wb") as f:
            f.write(tiny_gif(frames=plan.frames))
        return sm.gif_info(open(out, "rb").read()), plan, 1

    monkeypatch.setattr(sm, "scale_png", fake_scale)
    monkeypatch.setattr(sm, "gif_fit", fake_gif)


def test_prepare_caches_art_and_anim_by_sidecar(sm, tmp_path, capsys, monkeypatch):
    """Run 1 generates and writes sidecars; run 2 (same sources, same specs) says 'cached'
    and calls no encoder; a touched source or a changed parameter regenerates just that
    file; media.json round-trips the spec strings."""
    counts = {"art": 0, "anim": 0}
    _fake_encoders(sm, monkeypatch, counts)
    still = tmp_path / "still.png"
    still.write_bytes(tiny_png())
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x00" * 64)
    out = str(tmp_path / "set")
    anim_spec = "1=%s@12:2.5:8" % clip
    base = ["prepare", "--visual-only", "--primary", "a.raw", "--extra", "b.raw", "--out", out,
            "--art", "none", "--art", "0=" + str(still), "--anim", anim_spec, "--size", "64x36"]
    assert sm.main(base) == 0
    text = capsys.readouterr().out
    assert counts == {"art": 1, "anim": 1, "last_plan": counts["last_plan"]}
    plan, start = counts["last_plan"]
    assert (plan.w, plan.h, plan.seconds, plan.fps, start) == (64, 36, 2.5, 8, 12.0)
    assert "cached" not in text
    for fn in ("art0.png", "art0.png.src.json", "anim1.gif", "anim1.gif.src.json", "media.json"):
        assert os.path.isfile(os.path.join(out, fn)), fn
    with open(os.path.join(out, "anim1.gif.src.json")) as f:
        side = json.load(f)
    assert side["source"] == os.path.abspath(str(clip)) and side["size"] == clip.stat().st_size
    assert side["params"] == {"kind": "file", "clip": None, "size": [64, 36], "start": 12.0, "seconds": 2.5, "fps": 8}
    with open(os.path.join(out, "media.json")) as f:
        m = json.load(f)
    got = {k: v for k, v in m["images"][0].items() if k != "music_source"}
    assert got == {
        "art": "art0.png", "anim": None, "music": None, "confirm": None,
        "art_source": str(still), "anim_source": "none", "confirm_source": None}
    got = {k: v for k, v in m["images"][1].items() if k != "music_source"}
    assert got == {
        "art": None, "anim": "anim1.gif", "music": None, "confirm": None,
        "art_source": "none", "anim_source": "%s@12:2.5:8" % clip,
        "confirm_source": None}
    assert m["sound_move"] is None and m["sound_confirm"] is None
    assert sm.validate_manifest(m) == m
    # run 2: everything cached, no encoder called
    assert sm.main(base) == 0
    text = capsys.readouterr().out
    assert counts["art"] == 1 and counts["anim"] == 1
    assert "art0.png: cached" in text and "anim1.gif: cached" in text
    # the still rewritten -> only the art regenerates
    os.utime(str(still), (1000000000, 1000000000))
    assert sm.main(base) == 0
    text = capsys.readouterr().out
    assert counts["art"] == 2 and counts["anim"] == 1
    assert "art0.png: cached" not in text and "anim1.gif: cached" in text
    # a parameter change (fps) -> only the anim regenerates
    assert sm.main(base[:-4] + ["--anim", "1=%s@12:2.5:6" % clip, "--size", "64x36"]) == 0
    text = capsys.readouterr().out
    assert counts["art"] == 2 and counts["anim"] == 2
    assert "art0.png: cached" in text and "anim1.gif: cached" not in text
    # a panel size change -> both regenerate
    assert sm.main(base[:-1] + ["96x54"]) == 0
    assert counts["art"] == 3 and counts["anim"] == 3
    assert "cached" not in capsys.readouterr().out


def test_prepare_visual_only_skips_sounds_but_keeps_music(sm, tmp_path, capsys):
    out = str(tmp_path / "set")
    music = write_wav(str(tmp_path / "m.wav"), seconds=0.1)
    rc = sm.main(["prepare", "--visual-only", "--primary", "a.raw", "--extra", "b.raw", "--out", out,
                  "--art", "none", "--music", "1=" + music, "--sound-move", "synth", "--sound-confirm", "synth"])
    text = capsys.readouterr().out
    assert rc == 0, text
    assert "sounds: skipped (--visual-only)" in text and "(visual only)" in text
    with open(os.path.join(out, "media.json")) as f:
        m = json.load(f)
    assert _no_src(m) == {
        "images": [{"art": None, "anim": None, "music": None, "confirm": None,
                    "art_source": "none", "anim_source": "none", "confirm_source": None},
                   {"art": None, "anim": None, "music": "music1.wav", "confirm": None,
                    "art_source": "none", "anim_source": "none", "confirm_source": None}],
        "sound_move": None, "sound_confirm": None, "volume": 50}
    # a --visual-only run renders no menu sound, so their sources are null too;
    # image 1's music DID render, so its source is recorded
    assert m["sound_move_source"] is None and m["sound_confirm_source"] is None
    assert m["images"][0]["music_source"] == "none"
    assert m["images"][1]["music_source"] not in (None, "none")
    assert not os.path.exists(os.path.join(out, "move.wav"))
    assert not os.path.exists(os.path.join(out, "confirm.wav"))
    assert sm.wav_contract_error(sm.wav_info(os.path.join(out, "music1.wav"))) is None


def test_manifest_accepts_sources_and_refuses_bad_ones(sm):
    m = sm.build_manifest([("art0.png", None, None)], sources=[("auto", "none")])
    got = {k: v for k, v in m["images"][0].items() if k != "music_source"}
    assert got == {
        "art": "art0.png", "anim": None, "music": None, "confirm": None,
        "art_source": "auto", "anim_source": "none", "confirm_source": None}
    assert m["images"][0]["music_source"] is None
    assert sm.validate_manifest(m) == m
    assert sm.manifest_files(m) == ["art0.png"]
    with pytest.raises(sm.Refused):
        sm.build_manifest([("art0.png", None, None)], sources=[])
    with pytest.raises(sm.Refused):
        sm.validate_manifest({"images": [{"art": None, "anim": None, "music": None, "art_source": 3}]})


# ============================================================================ v3: the sweep
def test_sweep_never_removes_what_the_manifest_names(sm, tmp_path):
    d = str(tmp_path / "set")
    os.makedirs(d)
    present = ["art0.png", "art1.png", "art5.png", "anim1.gif", "anim7.gif", "music1.wav", "music3.wav",
               "move.wav", "confirm.wav", "art0.png.src.json", "art5.png.src.json", "anim1.gif.src.json",
               "anim7.gif.src.json", "notes.txt", "media.json"]
    for fn in present:
        with open(os.path.join(d, fn), "wb") as f:
            f.write(b"x")
    m = sm.build_manifest([("art0.png", None, None), ("art1.png", "anim1.gif", "music1.wav")], "move.wav", "confirm.wav")
    removed = sm.sweep_stale(d, m, log=lambda s: None)
    assert sorted(removed) == ["anim7.gif", "anim7.gif.src.json", "art5.png", "art5.png.src.json", "music3.wav"]
    assert not set(removed) & set(sm.manifest_files(m))
    left = sorted(os.listdir(d))
    assert left == sorted(set(present) - set(removed))
    assert "art0.png.src.json" in left and "anim1.gif.src.json" in left, "a kept file keeps its sidecar"
    # a visual-only run says nothing about sounds: move/confirm/music stay, only art/anim leftovers go
    m2 = sm.build_manifest([("art0.png", None, None), (None, None, None)], None, None)
    removed = sm.sweep_stale(d, m2, visual_only=True, log=lambda s: None)
    assert sorted(removed) == ["anim1.gif", "anim1.gif.src.json", "art1.png"]
    for fn in ("move.wav", "confirm.wav", "music1.wav", "art0.png", "art0.png.src.json", "notes.txt", "media.json"):
        assert os.path.exists(os.path.join(d, fn)), fn


def test_a_stale_file_that_will_not_go_is_a_warning_not_the_end(sm, tmp_path,
                                                                monkeypatch):
    """The media directory lives on a Windows drive and the preview plays what
    is in it, so a stale file can still be held open when the next prepare
    sweeps.  It used to raise straight out of `prepare`, which left the picture
    as it was - deleting an image stopped the preview from redrawing at all.

    Nothing stages an unreferenced file (`plan_media` reads media.json), so the
    leftover costs nothing and the run goes on."""
    d = str(tmp_path / "set")
    os.makedirs(d)
    for fn in ("art0.png", "anim0.gif", "anim2.gif", "art2.png", "media.json"):
        with open(os.path.join(d, fn), "wb") as f:
            f.write(b"x")
    real = os.remove

    def stubborn(path):
        if os.path.basename(path) == "anim2.gif":
            raise PermissionError(13, "Permission denied")
        return real(path)
    monkeypatch.setattr(sm.os, "remove", stubborn)
    said = []
    m = sm.build_manifest([("art0.png", "anim0.gif", None)], None, None)
    removed = sm.sweep_stale(d, m, visual_only=True, log=said.append)
    assert removed == ["art2.png"]                  # the one that could go, went
    assert os.path.exists(os.path.join(d, "anim2.gif"))
    joined = "\n".join(said)
    assert "anim2.gif could not be removed" in joined
    assert "nothing stages it" in joined
    assert "1 stale file(s) left behind: anim2.gif" in joined


def test_check_ignores_sidecars(sm, tmp_path):
    d = str(tmp_path / "set")
    m = _valid_set(sm, d)
    for fn in ("art0.png.src.json", "anim0.gif.src.json", "art9.png.src.json"):
        with open(os.path.join(d, fn), "w") as f:
            f.write("{\"source\": \"/x\", \"mtime\": 1, \"size\": 1, \"params\": {}}")
    lines = []
    assert sm.check_media_dir(d, log=lines.append) == m
    assert not any("src.json" in l for l in lines)
    assert any(l.startswith("3 files,") for l in lines)


# ============================================================================ v4: per-image confirm
def test_sound_specs_mix_a_menu_wide_value_with_per_image_ones(sm):
    """--sound-confirm's two forms in one list: a BARE value is the menu-wide sound every
    image falls back to, 'N=' is image N's own.  This is where the sound flags differ from
    --art/--anim/--music, whose bare value applies to every image."""
    assert sm.parse_sound_specs([], 2, "auto") == ("auto", [None, None])
    assert sm.parse_sound_specs(["synth"], 2, "auto") == ("synth", [None, None])
    assert sm.parse_sound_specs(["1=/x/a.wav"], 2, "auto") == ("auto", [None, "/x/a.wav"])
    assert sm.parse_sound_specs(["none", "0=auto@350", "1=synth"], 2, "auto") == ("none", ["auto@350", "synth"])
    assert sm.parse_sound_specs(["0=a.wav", "synth", "0=b.wav", "none"], 1, "auto") == ("none", ["b.wav"])
    for bad in (["2=synth"], ["-1=synth"], ["x=synth"]):
        with pytest.raises(sm.Refused):
            sm.parse_sound_specs(bad, 2, "auto")
    # the older flags keep their meaning exactly
    assert sm.parse_index_spec(["none", "1=x.png"], 2, "auto") == ["none", "x.png"]
    assert sm.split_index_spec("1= auto ", 2) == (1, "auto")
    assert sm.split_index_spec("auto", 2) == (None, "auto")


def test_sound_spec_grammar(sm):
    """none | synth | auto | auto@IDX | PATH, with the same '@' rule --art uses: only
    digits after the '@' are parameters, so a path holding one stays a path."""
    assert sm.parse_sound_spec("none") == {"kind": "none", "source": None, "idx": None, "spec": "none"}
    assert sm.parse_sound_spec("synth") == {"kind": "synth", "source": None, "idx": None, "spec": "synth"}
    assert sm.parse_sound_spec("auto", 350) == {"kind": "auto", "source": None, "idx": 350, "spec": "auto"}
    assert sm.parse_sound_spec(" auto@1717 ", 350) == {"kind": "auto", "source": None, "idx": 1717,
                                                       "spec": "auto@1717"}
    assert sm.parse_sound_spec("/x/a.wav") == {"kind": "file", "source": "/x/a.wav", "idx": None,
                                               "spec": "/x/a.wav"}
    assert sm.parse_sound_spec("C:\\sfx\\hit@home.wav")["kind"] == "file"
    for bad in ("", "auto@", "auto@x", "auto@1.5", "auto@1:2", "synth@3", "none@3", "/x/a@12"):
        with pytest.raises(sm.Refused):
            sm.parse_sound_spec(bad)


def test_prepare_gives_one_image_its_own_confirm_and_falls_back_for_the_rest(sm, tmp_path, capsys, monkeypatch):
    """'--sound-confirm synth --sound-confirm 1=FILE': confirm.wav is the menu-wide
    fallback, confirm1.wav is image 1's own, media.json names both, and `check` (which
    prepare runs) validates the new file and counts it in the budget."""
    monkeypatch.setattr(sm, "find_ffmpeg", lambda name="ffmpeg": None)
    out = str(tmp_path / "set")
    own = write_wav(str(tmp_path / "own.wav"), seconds=0.3)
    base = ["prepare", "--primary", "a.raw", "--extra", "b.raw", "--out", out, "--art", "none",
            "--sound-move", "none"]
    rc = sm.main(base + ["--sound-confirm", "synth", "--sound-confirm", "1=" + own])
    text = capsys.readouterr().out
    assert rc == 0, text
    with open(os.path.join(out, "media.json")) as f:
        m = json.load(f)
    assert m["sound_confirm"] == "confirm.wav"
    assert m["images"][0]["confirm"] is None and m["images"][0]["confirm_source"] is None
    assert m["images"][1]["confirm"] == "confirm1.wav" and m["images"][1]["confirm_source"] == own
    assert sm.validate_manifest(m) == m
    assert sm.wav_contract_error(sm.wav_info(os.path.join(out, "confirm1.wav"))) is None
    assert os.path.isfile(os.path.join(out, "confirm1.wav.src.json"))
    assert "confirm1.wav: %s" % own in text
    assert "confirm=y +1 own" in text, "check's summary counts the per-image confirms"
    # 'N=none' means "no sound of its own": the image falls back, and the file it used to
    # have is swept because the manifest no longer names it
    rc = sm.main(base + ["--sound-confirm", "synth", "--sound-confirm", "1=none"])
    text = capsys.readouterr().out
    assert rc == 0, text
    with open(os.path.join(out, "media.json")) as f:
        m = json.load(f)
    got = {k: v for k, v in m["images"][1].items() if k != "music_source"}
    assert got == {
        "art": None, "anim": None, "music": None, "confirm": None,
        "art_source": "none", "anim_source": "none", "confirm_source": "none"}
    assert "removed stale confirm1.wav" in text and "removed stale confirm1.wav.src.json" in text
    assert not os.path.exists(os.path.join(out, "confirm1.wav"))
    assert os.path.isfile(os.path.join(out, "confirm.wav")), "the menu-wide one is untouched"


def test_prepare_caches_a_per_image_confirm_from_a_file(sm, tmp_path, capsys, monkeypatch):
    """Run 2 with the same source and parameters says 'cached' and re-encodes nothing;
    a touched source or a different file regenerates just that confirm."""
    monkeypatch.setattr(sm, "find_ffmpeg", lambda name="ffmpeg": None)
    real = sm.normalise_wav
    done = []

    def counting(src, out, max_seconds=None, fade_ms=0):
        done.append(src)
        return real(src, out, max_seconds, fade_ms)

    monkeypatch.setattr(sm, "normalise_wav", counting)
    out = str(tmp_path / "set")
    own = write_wav(str(tmp_path / "own.wav"), seconds=0.2)
    other = write_wav(str(tmp_path / "other.wav"), seconds=0.25)
    base = ["prepare", "--primary", "a.raw", "--out", out, "--art", "none", "--sound-move", "none",
            "--sound-confirm", "none"]
    assert sm.main(base + ["--sound-confirm", "0=" + own]) == 0, capsys.readouterr().out
    assert done == [own] and "cached" not in capsys.readouterr().out
    assert sm.main(base + ["--sound-confirm", "0=" + own]) == 0
    assert done == [own], "run 2 re-encodes nothing"
    assert "confirm0.wav: cached (%s)" % own in capsys.readouterr().out
    os.utime(own, (1000000000, 1000000000))
    assert sm.main(base + ["--sound-confirm", "0=" + own]) == 0
    assert done == [own, own], "a touched source regenerates"
    assert "cached" not in capsys.readouterr().out
    assert sm.main(base + ["--sound-confirm", "0=" + other]) == 0
    assert done == [own, own, other], "a different file regenerates"
    with open(os.path.join(out, "media.json")) as f:
        m = json.load(f)
    assert m["images"][0]["confirm_source"] == other and m["images"][0]["confirm"] == "confirm0.wav"
    assert abs(sm.wav_info(os.path.join(out, "confirm0.wav"))["seconds"] - 0.25) < 0.01
    capsys.readouterr()


def _fake_sound_sources(sm, monkeypatch, warm, opened, rendered):
    """SoundSource / render_sound stand-ins: no card, no emulator, but the same calls."""
    class FakeSource(object):
        def __init__(self, card, workdir=None, params_cache=None, log=None):
            if not os.path.isfile(card):
                raise sm.Refused("card image %s does not exist" % card)
            opened.append(os.path.basename(card))
            self.card = card
            self.warm = warm.get(os.path.basename(card), True)

        def close(self):
            pass

    def fake_render(src, idx, out, max_seconds=None, fade_ms=0):
        rendered.append((os.path.basename(src.card), idx, max_seconds, fade_ms))
        sm.synth_wav("click", out)
        return sm.wav_info(out)

    monkeypatch.setattr(sm, "SoundSource", FakeSource)
    monkeypatch.setattr(sm, "render_sound", fake_render)


def test_per_image_confirm_auto_pulls_that_images_own_card_and_caches_the_boot(sm, tmp_path, capsys, monkeypatch):
    """'1=auto' is image 1's OWN card, not the primary's (that is the whole point of a
    per-entry sound), 'auto@IDX' names another index of that card's catalog, and the
    sidecar keeps it so a second prepare never re-boots the emulator."""
    warm, opened, rendered = {}, [], []
    _fake_sound_sources(sm, monkeypatch, warm, opened, rendered)
    primary = str(tmp_path / "p.raw")
    extra = str(tmp_path / "e.raw")
    for p in (primary, extra):
        with open(p, "wb") as f:
            f.write(b"\x00" * 64)
    out = str(tmp_path / "set")
    base = ["prepare", "--primary", primary, "--extra", extra, "--out", out, "--art", "none",
            "--sound-move", "none", "--sound-confirm", "auto", "--sound-confirm", "1=auto@777"]
    assert sm.main(base) == 0, capsys.readouterr().out
    text = capsys.readouterr().out
    assert rendered == [("p.raw", sm.CONFIRM_IDX, sm.CONFIRM_SECONDS, sm.CONFIRM_FADE_MS),
                        ("e.raw", 777, sm.CONFIRM_SECONDS, sm.CONFIRM_FADE_MS)]
    assert "confirm1.wav: idx0777 of e.raw" in text
    with open(os.path.join(out, "confirm1.wav.src.json")) as f:
        side = json.load(f)
    assert side["source"] == os.path.abspath(extra)
    assert side["params"] == {"kind": "auto", "idx": 777, "seconds": sm.CONFIRM_SECONDS,
                              "fade_ms": sm.CONFIRM_FADE_MS}
    with open(os.path.join(out, "media.json")) as f:
        m = json.load(f)
    assert m["images"][1]["confirm"] == "confirm1.wav" and m["images"][1]["confirm_source"] == "auto@777"
    assert m["sound_confirm"] == "confirm.wav"
    # run 2: the per-image confirm is cached (no boot); the menu-wide one is not cached
    assert sm.main(base) == 0
    text = capsys.readouterr().out
    assert "confirm1.wav: cached (idx0777 of e.raw)" in text
    assert rendered[2:] == [("p.raw", sm.CONFIRM_IDX, sm.CONFIRM_SECONDS, sm.CONFIRM_FADE_MS)]
    assert opened == ["p.raw", "e.raw", "p.raw"], "a cached per-image confirm never opens the card"
    # a cold params cache falls back to the chime and leaves NO sidecar, so the run after
    # an Extract warms it picks the card's own sound up
    warm["e.raw"] = False
    os.utime(extra, (1000000000, 1000000000))
    assert sm.main(base) == 0
    text = capsys.readouterr().out
    assert "params cache is cold for e.raw; synthetic chime instead" in text
    assert not os.path.exists(os.path.join(out, "confirm1.wav.src.json"))
    assert sm.wav_contract_error(sm.wav_info(os.path.join(out, "confirm1.wav"))) is None
    with open(os.path.join(out, "media.json")) as f:
        assert json.load(f)["images"][1]["confirm"] == "confirm1.wav"


def test_per_image_confirm_refusals(sm, tmp_path, capsys):
    out = str(tmp_path / "set")
    base = ["prepare", "--primary", "a.raw", "--extra", "b.raw", "--out", out, "--art", "none",
            "--sound-move", "none"]
    rc = sm.main(base + ["--sound-confirm", "1=" + str(tmp_path / "missing.wav")])
    assert rc == 2 and "is not a file" in capsys.readouterr().out
    for bad, why in (("5=synth", "must be 0..1"), ("1=auto@", "only auto takes a number"),
                     ("1=synth@3", "without '@3'"), ("1=", "empty")):
        rc = sm.main(base + ["--sound-confirm", bad])
        text = capsys.readouterr().out
        assert rc == 2 and why in text, (bad, text)
        assert not os.path.exists(os.path.join(out, "media.json")), bad


def test_sweep_keeps_a_per_image_confirm_the_manifest_names(sm, tmp_path):
    d = str(tmp_path / "set")
    os.makedirs(d)
    present = ["art0.png", "move.wav", "confirm.wav", "confirm1.wav", "confirm1.wav.src.json",
               "confirm3.wav", "confirm3.wav.src.json", "media.json"]
    for fn in present:
        with open(os.path.join(d, fn), "wb") as f:
            f.write(b"x")
    m = sm.build_manifest([("art0.png", None, None), (None, None, None, "confirm1.wav")],
                          "move.wav", "confirm.wav")
    removed = sm.sweep_stale(d, m, log=lambda s: None)
    assert sorted(removed) == ["confirm3.wav", "confirm3.wav.src.json"]
    assert not set(removed) & set(sm.manifest_files(m))
    for fn in ("confirm.wav", "confirm1.wav", "confirm1.wav.src.json"):
        assert os.path.exists(os.path.join(d, fn)), fn
    # a visual-only run says nothing about the sounds: every confirm stays
    m2 = sm.build_manifest([("art0.png", None, None), (None, None, None)], None, None)
    assert sm.sweep_stale(d, m2, visual_only=True, log=lambda s: None) == []
    assert os.path.exists(os.path.join(d, "confirm1.wav"))


def test_check_validates_a_per_image_confirm(sm, tmp_path):
    d = str(tmp_path / "set")
    _valid_set(sm, d)
    sm.synth_wav("chime", os.path.join(d, "confirm1.wav"))
    m = sm.build_manifest([("art0.png", "anim0.gif", None, "confirm1.wav")], "move.wav", None, 40)
    with open(os.path.join(d, "media.json"), "w") as f:
        json.dump(m, f)
    lines = []
    assert sm.check_media_dir(d, log=lines.append) == m
    assert any("confirm1.wav" in l and "44100 Hz 2ch" in l for l in lines)
    assert any("confirm=n +1 own" in l for l in lines)
    write_wav(os.path.join(d, "confirm1.wav"), rate=48000)
    with pytest.raises(sm.Refused):
        sm.check_media_dir(d, log=lambda s: None)
    os.remove(os.path.join(d, "confirm1.wav"))
    with pytest.raises(sm.Refused):
        sm.check_media_dir(d, log=lambda s: None)


# ============================================================================ v3: ffmpeg-backed
@pytest.mark.skipif(not HAS_FFMPEG, reason="no ffmpeg")
def test_art_from_a_video_frame(sm, tmp_path):
    """'VIDEO@T' -> the frame T seconds in, letterboxed to the panel; past the end refuses."""
    import subprocess
    src = str(tmp_path / "src.mp4")
    subprocess.run([shutil.which("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc=duration=2:size=128x72:rate=25", "-pix_fmt", "yuv420p", src], check=True)
    out = str(tmp_path / "art.png")
    sm.scale_png(src, out, (64, 36), seek=1.0)
    with open(out, "rb") as f:
        data = f.read()
    assert sm.png_size(data) == (64, 36) and sm.trim_png(data) == data
    with pytest.raises(sm.Refused):
        sm.scale_png(src, str(tmp_path / "late.png"), (64, 36), seek=10.0)
    assert not os.path.exists(str(tmp_path / "late.png"))


def _clip_with_an_unreadable_track(tmp_path, name, second_track=False):
    """An .mp4 whose FIRST video track is stored under a four-character code
    no ffmpeg knows - the file is a real, valid MP4 and the track's bytes are
    real H.264; only the name of the format is nonsense, which is exactly what
    a clip ffmpeg has no decoder for looks like from the outside.  With
    *second_track*, a smaller readable MPEG-4 track rides behind it."""
    import subprocess
    src = str(tmp_path / name)
    cmd = [shutil.which("ffmpeg"), "-y", "-v", "error",
           "-f", "lavfi", "-i", "testsrc=duration=1:size=128x72:rate=10"]
    if second_track:
        cmd += ["-f", "lavfi", "-i", "testsrc=duration=1:size=64x36:rate=10",
                "-map", "0:v", "-map", "1:v", "-c:v:0", "libx264",
                "-c:v:1", "mpeg4"]
    cmd += ["-pix_fmt", "yuv420p", src]
    subprocess.run(cmd, check=True)
    with open(src, "rb") as f:
        data = f.read()
    with open(src, "wb") as f:          # 'avc1' is the H.264 track's, only
        f.write(data.replace(b"avc1", b"zzq1"))
    return src


@pytest.mark.skipif(not HAS_FFMPEG, reason="no ffmpeg")
def test_a_clip_no_decoder_can_read_is_refused_by_name(sm, tmp_path):
    """A clip whose format this ffmpeg has no decoder for is refused with the
    FILE and the FORMAT in the sentence.

    What it used to say was ffmpeg's own line - 'Decoding requested, but no
    decoder found for: none' - which names neither, so a menu of several
    images gave no clue WHICH clip to replace (DoomWalrus666, 2026-09-11)."""
    src = _clip_with_an_unreadable_track(tmp_path, "victory.mp4")
    out = str(tmp_path / "art.png")
    with pytest.raises(sm.Refused) as e:
        sm.scale_png(src, out, (64, 36), seek=0.0)
    said = str(e.value)
    assert "victory.mp4" in said and "zzq1" in said
    assert "no decoder found for" not in said, "ffmpeg's own words, not ours"
    assert ".mp4" in said.split("Re-export")[1], "and how to fix it"
    assert not os.path.exists(out)
    # the same file, the same sentence, from the animation's encoder
    with pytest.raises(sm.Refused) as e2:
        sm.make_gif(src, str(tmp_path / "anim.gif"),
                    sm.gif_first_plan((64, 36), 1.0, 10), 0.0, str(tmp_path))
    assert "victory.mp4" in str(e2.value) and "zzq1" in str(e2.value)


@pytest.mark.skipif(not HAS_FFMPEG, reason="no ffmpeg")
def test_the_picture_is_taken_off_the_track_that_holds_one(sm, tmp_path, monkeypatch):
    """ffmpeg picks the BIGGEST video track, decodable or not, so a junk track
    in front of the picture killed a run that had a perfectly good picture in
    it.  Both encoders take the first track that can actually be decoded."""
    src = _clip_with_an_unreadable_track(tmp_path, "two.mp4", second_track=True)
    assert [t["codec"] for t in sm.video_tracks(src)][0] in sm.UNDECODABLE
    assert sm.video_stream(src) == 1, "the readable one, not the first"

    art = str(tmp_path / "art.png")
    sm.scale_png(src, art, (64, 36), seek=0.0)
    with open(art, "rb") as f:
        assert sm.png_size(f.read()) == (64, 36)
    gif = str(tmp_path / "anim.gif")
    sm.make_gif(src, gif, sm.gif_first_plan((64, 36), 1.0, 10), 0.0, str(tmp_path))
    assert sm.gif_info(open(gif, "rb").read())["frames"] > 0

    # ...and ffmpeg's own pick really is the broken one: with the choice
    # taken away (no ffprobe to ask), the very same call fails.
    os.remove(art)
    monkeypatch.setattr(sm, "video_stream", lambda _src: None)
    with pytest.raises(sm.Refused):
        sm.scale_png(src, art, (64, 36), seek=0.0)


def test_a_file_with_no_video_in_it_says_so(sm):
    """The other half of the refusal: nothing to decode at all.  An audio file
    under a video file's name is the common way there, so it is named."""
    said = sm.undecodable_video("D:/clips/theme.mp4", [])
    assert "theme.mp4" in said and "no video" in said
    assert "audio" in said


def test_a_music_bed_is_a_loop_not_a_whole_track(sm, tmp_path):
    """A game's music track is minutes long and 176 KB a second, so ONE of
    them is over the whole media budget with nothing left for the pictures.
    David picked two off a card and the set came to 46.38 MB; the tool
    refused it and the preview simply stopped drawing, which is the wrong
    way round - the length is what should give, not the feature."""
    assert sm.MUSIC_MAX_SECONDS <= 30, "a menu bed is a phrase, not a song"
    # 176400 bytes a second, so the default cap has to leave room for the
    # pictures of a full 16-image card inside MEDIA_BUDGET
    per_bed = sm.MUSIC_MAX_SECONDS * sm.WAV_RATE * 2 * 2
    assert per_bed * 4 < sm.MEDIA_BUDGET


def test_the_music_spec_takes_an_optional_length(sm, tmp_path):
    """``PATH`` is the default cap and ``PATH@SECONDS`` asks for another -
    and a path that really does contain an '@' still names itself."""
    track = tmp_path / "track.wav"
    track.write_bytes(b"RIFF")
    assert sm.split_music_spec(str(track)) == (str(track),
                                               sm.MUSIC_MAX_SECONDS)
    assert sm.split_music_spec(str(track) + "@30") == (str(track), 30.0)
    odd = tmp_path / "gz@home - music.wav"
    odd.write_bytes(b"RIFF")
    assert sm.split_music_spec(str(odd)) == (str(odd), sm.MUSIC_MAX_SECONDS)
    # ...and nonsense after the '@' is part of the name, not a length
    assert sm.split_music_spec(str(track) + "@later")[1] ==         sm.MUSIC_MAX_SECONDS


def test_a_long_bed_is_cut_and_faded(sm, tmp_path, monkeypatch):
    """The cut is what keeps the set inside the budget, and the fade is what
    keeps the loop from clicking at the seam."""
    seen = {}

    def fake(src, out, max_seconds=None, fade_ms=0):
        seen["args"] = (src, max_seconds, fade_ms)
        with open(out, "wb") as f:
            f.write(b"RIFF")
        return out
    monkeypatch.setattr(sm, "normalise_wav", fake)
    monkeypatch.setattr(sm, "_duration_of", lambda p: 204.9)
    track = tmp_path / "long.wav"
    track.write_bytes(b"RIFF")
    out = tmp_path / "out"
    out.mkdir()
    sm.normalise_wav(str(track), str(out / "music0.wav"),
                     sm.MUSIC_MAX_SECONDS, sm.MUSIC_FADE_MS)
    src, secs, fade = seen["args"]
    assert src == str(track)
    assert secs == sm.MUSIC_MAX_SECONDS and fade == sm.MUSIC_FADE_MS


def test_a_move_sound_from_a_file_is_cut_to_a_few_seconds(sm, tmp_path, monkeypatch):
    """PAD-141: "maybe put in a physical cap on the audio so people don't
    shoot themselves in the foot by putting in a 30 second sample".  A file
    picked as the move sound is cut and faded; a short one goes through whole
    and unfaded; and the confirm sound, which the menu already holds for up
    to 8 s, is not touched by this cap."""
    seen = []

    def fake(src, out, max_seconds=None, fade_ms=0):
        seen.append((os.path.basename(out), max_seconds, fade_ms))
        with open(out, "wb") as f:
            f.write(b"RIFF")
        return out
    lengths = {"long.wav": 30.0, "short.wav": 2.2}
    monkeypatch.setattr(sm, "normalise_wav", fake)
    monkeypatch.setattr(sm, "_duration_of", lambda p: lengths[os.path.basename(p)])
    for name in lengths:
        (tmp_path / name).write_bytes(b"RIFF")
    logs = []
    move = str(tmp_path / "move.wav")
    for name in ("long.wav", "short.wav"):
        sm._sound_default(str(tmp_path / name), {}, "a.raw", sm.MOVE_IDX, sm.MOVE_MAX_SECONDS, 0,
                          "click", move, logs.append, sm.MOVE_FILE_MAX_SECONDS, sm.MOVE_FILE_FADE_MS)
    sm._sound_default(str(tmp_path / "long.wav"), {}, "a.raw", sm.CONFIRM_IDX, sm.CONFIRM_SECONDS,
                      sm.CONFIRM_FADE_MS, "chime", str(tmp_path / "confirm.wav"), logs.append)
    assert seen == [("move.wav", sm.MOVE_FILE_MAX_SECONDS, sm.MOVE_FILE_FADE_MS),
                    ("move.wav", sm.MOVE_FILE_MAX_SECONDS, 0),
                    ("confirm.wav", None, 0)]
    assert "(the first 3 s of 30 s, faded out)" in logs[0]
    assert "first" not in logs[1] and "first" not in logs[2]


def test_prepare_hands_the_move_sound_its_file_cap(sm):
    """...and the one caller that matters passes it: the cap is an argument,
    so a call site that forgets it quietly ships the old no-limit behaviour."""
    src = open(sm.__file__, encoding="utf-8").read()
    call = src[src.index("move = _sound_default("):]
    call = call[:call.index(")\n") + 1]
    assert "MOVE_FILE_MAX_SECONDS" in call and "MOVE_FILE_FADE_MS" in call
    assert sm.MOVE_FILE_MAX_SECONDS == 3.0, "the Menu settings note says 3 s"
# ---- item 106: a RANDOM card's own picture ---------------------------------

def _member_logos(sm, n, size=(400, 225)):
    """n distinct member logos, each a flat colour so a renderer that drops or
    repeats one is visible rather than plausible.

    NO PIL ANYWHERE IN HERE, because there is none in the renderers: the app's
    own runtime has no PIL, no pip and no apt lists, and a picture that needs a
    library the user installs is a picture nobody sees."""
    hues = [(200, 40, 40), (40, 90, 200), (40, 170, 80), (200, 150, 30),
            (150, 60, 200), (220, 110, 40)]
    return [sm.Panel(size[0], size[1], hues[i % len(hues)]) for i in range(n)]


def test_a_random_cards_picture_needs_no_pil(sm, monkeypatch):
    """The app's own runtime has no PIL, no pip and no apt lists, and "no user
    ever builds or resolves a dependency" is this repo's rule - so a picture
    that imports it is a picture nobody sees (David, 2026-09-11, from the app:
    "i can't get the app to show me the random group preview", with `refused: a
    random card's picture needs PIL`). Hide it and draw all eight anyway."""
    import builtins
    real_import = builtins.__import__

    def no_pil(name, *a, **kw):
        if name == "PIL" or name.startswith("PIL."):
            raise ImportError("PIL is not installed in the app's runtime")
        return real_import(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", no_pil)
    logos = _member_logos(sm, 2, (32, 18))
    for style in sm.group_style_names():
        im = sm.render_group_still(style, logos, (64, 36))
        assert (im.w, im.h) == (64, 36), style
    for style in sm.group_style_names(animated=True):
        frames, _delay = sm.render_group_frames(style, logos, (64, 36))
        assert frames, style


def test_every_still_style_fills_the_panel(sm):
    """A RANDOM card has no single game, so its picture is drawn from the
    members' own logos. Whatever the style, it must come out exactly panel
    sized - the menu blits it into a fixed box."""
    size = (512, 288)
    logos = _member_logos(sm, 4)
    for style in sm.group_style_names():
        im = sm.render_group_still(style, logos, size)
        assert (im.w, im.h) == size, style
        # and it is not a blank card: something was drawn
        assert len(im.colours()) > 1, style


def test_a_mosaic_shows_every_member_not_the_first_one_over_and_over(sm):
    """"Every member at once" is the whole claim of this style, and nothing was
    checking it: the panel is full of colour either way. The logos are distinct
    flat colours for exactly this - a repeat is visible, not plausible."""
    logos = _member_logos(sm, 4, (32, 18))
    im = sm.render_group_still("mosaic", logos, (96, 54))
    seen = set(c[:3] for c in im.colours())
    for k, l in enumerate(logos):
        assert l.at(0, 0)[:3] in seen, "member %d is missing from the mosaic" % k


def test_a_still_style_survives_one_member_and_forty(sm):
    """One member is a degenerate group the selector still accepts, and forty is
    the jukebox this item was filed for. Neither may raise."""
    for n in (1, 2, 40):
        for style in sm.group_style_names():
            im = sm.render_group_still(style, _member_logos(sm, n, (64, 36)), (128, 72))
            assert (im.w, im.h) == (128, 72), (style, n)


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg writes the GIF")
def test_the_animated_styles_make_a_gif_the_selector_can_read(sm, tmp_path):
    size = (128, 72)
    for style in sm.group_style_names(animated=True):
        frames, delay = sm.render_group_frames(style, _member_logos(sm, 4, (64, 36)), size)
        assert frames and all((f.w, f.h) == size for f in frames), style
        assert 0 < delay <= 1000, style
        out = str(tmp_path / ("g_%s.gif" % style))
        sm.write_group_gif(frames, delay, out)
        info = sm.gif_info(open(out, "rb").read())
        assert info, "%s did not come out as a GIF this tool can read" % style
        # the selector's own caps, which a card has to stay inside
        assert info["frames"] <= sm.GIF_MAX_FRAMES, (style, info["frames"])
        assert (info["w"], info["h"]) == size, style
        assert os.path.getsize(out) <= sm.GIF_MAX_BYTES, style


def test_cycling_shows_each_member_once(sm):
    """It is a slideshow of the very things the card can boot, so a member
    missing from it is the whole point missed."""
    logos = _member_logos(sm, 5, (64, 36))
    frames, delay = sm.render_group_frames("cycling", logos, (128, 72))
    assert len(frames) == 5
    assert delay == sm.GROUP_CYCLE_MS
    # each frame carries its own member's colour, so none was repeated
    seen = [max(f.colours().items(), key=lambda kv: kv[1])[0] for f in frames]
    assert len(set(seen)) == 5, seen


def test_a_bad_style_is_refused_by_name(sm):
    with pytest.raises(sm.Refused) as e:
        sm.render_group_still("sparkles", _member_logos(sm, 2), (64, 36))
    assert "sparkles" in str(e.value) and "mosaic" in str(e.value)
    with pytest.raises(sm.Refused) as e:
        sm.render_group_frames("sparkles", _member_logos(sm, 2), (64, 36))
    assert "cycling" in str(e.value)
    # ...and no members at all is refused rather than drawn as an empty card
    with pytest.raises(sm.Refused):
        sm.render_group_still("mosaic", [], (64, 36))


def test_the_group_specs_are_read_by_group_index_not_image_index(sm):
    """A RANDOM card's picture belongs to the CARD; the whole point of it is
    that it is not any one game's."""
    assert sm.parse_group_specs(["0=mosaic", "2=question"], "group-art")         == {0: "mosaic", 2: "question"}
    assert sm.parse_group_members(["0=1,2,3"]) == {0: [1, 2, 3]}
    assert sm.parse_group_members(["0= 4 , 5 "]) == {0: [4, 5]}
    for bad, what in ((["mosaic"], "group-art"), (["x=mosaic"], "group-art"),
                      (["0=a"], "group-art")):
        if what == "group-art" and bad == ["0=a"]:
            continue                     # a bare value is a style or a file, checked later
        with pytest.raises(sm.Refused):
            sm.parse_group_specs(bad, what)
    with pytest.raises(sm.Refused):
        sm.parse_group_specs(["0=a", "0=b"], "group-art")     # the same group twice
    with pytest.raises(sm.Refused):
        sm.parse_group_members(["0=1,x"])
    with pytest.raises(sm.Refused):
        sm.parse_group_members(["0="])


def test_media_json_carries_a_random_cards_own_picture(sm, tmp_path):
    """A RANDOM card's picture belongs to no image, so nothing in the images
    list references it - and the manifest is what decides which files are
    staged onto the card and which are swept as stale. Without a place for it,
    a picture that was rendered would then be deleted and never copied."""
    plain = sm.build_manifest([("art0.png", None, None, None)])
    assert "groups" not in plain, "a card with no group is what it always was"
    m = sm.build_manifest([("art0.png", None, None, None),
                           ("art1.png", None, None, None)],
                          groups=[{"members": [0, 1], "art": "gart0.png",
                                   "anim": "ganim0.gif",
                                   "art_source": "stack",
                                   "anim_source": "cycling"}])
    assert sm.validate_manifest(m) is m
    assert m["groups"] == [{"members": [0, 1], "art": "gart0.png",
                            "anim": "ganim0.gif",
                            # a random card is a card: it has sounds of its own
                            "music": None, "confirm": None,
                            "art_source": "stack", "anim_source": "cycling",
                            "music_source": None, "confirm_source": None}]
    assert sm.manifest_files(m) == ["art0.png", "art1.png",
                                    "gart0.png", "ganim0.gif"]


@pytest.mark.parametrize("bad", [
    {"members": [], "art": "gart0.png"},                      # no members
    {"members": ["1"], "art": "gart0.png"},                   # not indexes
    {"members": [0, 1], "art": "../gart0.png"},               # not a flat name
    {"members": [0, 1], "art": "gart0.png", "style": "fan"},  # a key nobody writes
])
def test_a_malformed_group_row_is_refused(sm, bad):
    m = sm.build_manifest([("art0.png", None, None, None)])
    m["groups"] = [bad]
    with pytest.raises(sm.Refused):
        sm.validate_manifest(m)


def test_the_stale_sweep_keeps_the_picture_it_just_drew(sm, tmp_path):
    """...and takes away the one a deleted random card left behind, which is
    the whole reason the sweep exists: an orphan rides along in the budget."""
    d = str(tmp_path)
    for name in ("gart0.png", "ganim0.gif", "gart1.png", "ganim1.gif"):
        with open(os.path.join(d, name), "wb") as f:
            f.write(b"x")
    m = sm.build_manifest([("art0.png", None, None, None)],
                          groups=[{"members": [0, 1], "art": "gart0.png",
                                   "anim": "ganim0.gif"}])
    removed = sm.sweep_stale(d, m, log=lambda *a: None)
    assert sorted(removed) == ["ganim1.gif", "gart1.png"]
    assert os.path.isfile(os.path.join(d, "gart0.png"))
    assert not os.path.isfile(os.path.join(d, "gart1.png"))


def test_the_groups_must_be_numbered_without_a_gap(sm):
    """media.json lists them in order and mkmulticard matches its own group
    flags to that list BY POSITION, so a gap would hand group 2's picture to
    group 1 - silently, and only on the machine."""
    assert sm.parse_group_members(["0=0,1", "1=2,3"]) == {0: [0, 1], 1: [2, 3]}
    with pytest.raises(sm.Refused, match="numbered 0"):
        sm.parse_group_members(["0=0,1", "2=2,3"])
    with pytest.raises(sm.Refused, match="numbered 0"):
        sm.parse_group_members(["1=0,1"])


#: what a transparent logo hides under its alpha, and must never paint
HIDDEN = (255, 0, 255)


def _stub_group_card(sm, tmp_path, monkeypatch, n=2):
    """Two 'card images' whose logo is a hand-written PNG, so _prepare_group can
    be driven without a 4 GB .raw.

    A REAL LOGO IS TRANSPARENT, with anything at all stored under the alpha -
    magenta, on the 1987 card - so the stub has some. An opaque stub cannot show
    the bug that made."""
    paths = []
    for i in range(n):
        raw = tmp_path / ("card%d.raw" % i)
        raw.write_bytes(bytes(8 + i))
        paths.append(str(raw))
    data = _rgba_png(64, 36, HIDDEN + (0,), block=((20, 10, 44, 26), (20, 200, 20, 255)))
    monkeypatch.setattr(sm, "logo_bytes", lambda ci, part, title: (data, "/x/GameLogo.png"))
    return paths, (lambda p: (None, None, "title"))


@pytest.mark.skipif(not HAS_FFMPEG, reason="no ffmpeg")
def test_a_random_cards_picture_is_rendered_cached_and_checked(sm, tmp_path, monkeypatch):
    """_prepare_group end to end. TWO BUGS LIVED HERE and neither unit test saw
    them, because both were in the plumbing around the renderers: the cache
    stamp joined source_stamp DICTS as if they were strings (TypeError on the
    first real card), and the animation check was inverted - gif_fits answers
    with the REASON and None when it fits, so every animation that fitted was
    refused and every one that did not was written."""
    images, card = _stub_group_card(sm, tmp_path, monkeypatch)
    out = str(tmp_path / "out")
    work = str(tmp_path / "work")
    os.makedirs(out)
    os.makedirs(work)
    said = []
    bed = str(tmp_path / "bed.wav")
    write_wav(bed, seconds=0.2)
    names = sm._prepare_group(0, [0, 1], "stack", "cycling", images, (128, 72),
                              out, work, card, log=said.append,
                              music=bed, confirm="synth")
    # A RANDOM CARD IS A CARD: the bed that plays while it is highlighted and
    # the sound it makes when it is chosen are ITS OWN, not its first member's
    # (David, 2026-09-11: "i'm not hearing music that i selected when hovering
    # over the random card").
    assert names == {"art": "gart0.png", "anim": "ganim0.gif",
                     "music": "gmusic0.wav", "confirm": "gconfirm0.wav"}
    for n in names.values():
        assert os.path.getsize(os.path.join(out, n)) > 0, n
    # ...and the logo reached the renderers WITH its alpha
    back = sm.panel_from_file(os.path.join(out, "gart0.png"), (128, 72))
    assert not [c for c in back.colours() if c[:3] == HIDDEN and c[3] > 200], \
        "the hidden background was painted onto the card"
    assert sm.gif_fits(sm.gif_info(open(os.path.join(out, "ganim0.gif"), "rb").read())) is None
    # the second run costs nothing...
    said[:] = []
    sm._prepare_group(0, [0, 1], "stack", "cycling", images, (128, 72),
                      out, work, card, log=said.append)
    assert all("cached" in line for line in said), said
    # ...until a member changes, which is the whole reason the members are in
    # the sidecar's params: it can record only ONE source
    open(images[1], "wb").write(bytes(99))
    said[:] = []
    sm._prepare_group(0, [0, 1], "stack", "cycling", images, (128, 72),
                      out, work, card, log=said.append)
    assert not any("cached" in line for line in said), said


@pytest.mark.skipif(not HAS_FFMPEG, reason="no ffmpeg")
def test_a_random_card_over_builds_that_are_not_stern_cards_draws_the_logos_given(sm, tmp_path, capsys):
    """--logo (PAD-342): a Barrels of Fun .fun is no card to read a logo off, so its
    builder hands each build's own still over; the style is drawn from those and no
    card is ever opened.  A new logo misses the cache."""
    images = []
    for i in range(2):
        p = tmp_path / ("b%d" % i) / "lab.fun"
        p.parent.mkdir()
        p.write_bytes(bytes(8 + i))
        images.append(str(p))
    logos = {}
    for i, rgb in enumerate(((200, 150, 20), (20, 150, 200))):
        logos[i] = str(tmp_path / ("still%d.png" % i))
        with open(logos[i], "wb") as f:
            f.write(_rgba_png(64, 36, rgb + (255,)))
    out, work = str(tmp_path / "out"), str(tmp_path / "work")
    os.makedirs(out)
    os.makedirs(work)

    def no_card(path):
        raise AssertionError("a card was opened: %s" % path)
    said = []
    names = sm._prepare_group(0, [0, 1], "stack", "cycling", images, (128, 72), out, work,
                              no_card, log=said.append, logo_files=logos)
    assert names == {"art": "gart0.png", "anim": "ganim0.gif"}
    back = sm.panel_from_file(os.path.join(out, "gart0.png"), (128, 72))
    assert any(c[:3] == (200, 150, 20) and c[3] > 200 for c in back.colours())
    said[:] = []
    sm._prepare_group(0, [0, 1], "stack", "cycling", images, (128, 72), out, work,
                      no_card, log=said.append, logo_files=logos)
    assert all("cached" in line for line in said), said
    with open(logos[1], "wb") as f:
        f.write(_rgba_png(64, 36, (250, 250, 250, 255)))
    os.utime(logos[1], (1, 1))
    said[:] = []
    sm._prepare_group(0, [0, 1], "stack", "cycling", images, (128, 72), out, work,
                      no_card, log=said.append, logo_files=logos)
    assert not any("cached" in line for line in said), said
    # and through the command line: --logo names a picture for one of the images
    capsys.readouterr()
    assert sm.main(["prepare", "--primary", images[0], "--extra", images[1], "--out", out,
                    "--logo", "2=" + logos[0], "--art", "0=none", "--art", "1=none"]) == 2
    said = capsys.readouterr()
    assert "--logo" in said.out + said.err


@pytest.mark.skipif(not HAS_FFMPEG, reason="no ffmpeg")
def test_an_oversized_random_card_animation_is_refused_with_the_reason(sm, tmp_path,
                                                                      monkeypatch):
    images, card = _stub_group_card(sm, tmp_path, monkeypatch)
    out, work = str(tmp_path / "out"), str(tmp_path / "work")
    os.makedirs(out)
    os.makedirs(work)
    monkeypatch.setattr(sm, "GIF_MAX_BYTES", 8)
    with pytest.raises(sm.Refused) as e:
        sm._prepare_group(0, [0, 1], None, "cycling", images, (128, 72),
                          out, work, card, log=lambda *a: None)
    assert "does not fit" in str(e.value) and ">" in str(e.value)


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg scales the art")
def test_the_panel_is_sized_by_the_cards_not_the_images(sm, tmp_path, capsys):
    """A jukebox of forty song sets is a TWO card menu. Sizing its pictures for
    forty images hands the selector a thumbnail to blow up."""
    src = tmp_path / "own.png"
    src.write_bytes(_rgba_png(60, 40, (30, 30, 30, 255)))

    def run(out, *extra):
        os.makedirs(out)
        rc = sm.main(["prepare", "--primary", "a.raw", "--extra", "b.raw",
                      "--out", out, "--art", str(src), "--sound-move", "none",
                      "--sound-confirm", "none"] + list(extra))
        assert rc == 0, capsys.readouterr().out
        with open(os.path.join(out, "art0.png"), "rb") as f:
            return sm.png_size(f.read())

    assert run(str(tmp_path / "two")) == sm.panel_size_for(2)
    assert run(str(tmp_path / "four"), "--cards", "4") == sm.panel_size_for(4)
    assert sm.panel_size_for(2) != sm.panel_size_for(4), "the sizes really differ"


def test_a_logos_transparent_background_is_never_painted(sm):
    """A logo pulled off a card is a PNG with a transparent background, and the
    RGB stored under that alpha is anything at all - on the 1987 card it is a
    flat magenta. The first real random card came out as a magenta box, and
    every test here passed, because a test logo is a flat opaque colour with no
    alpha to lose. This one has some."""
    hidden = HIDDEN
    logo = sm.Panel(80, 45, hidden + (0,))                  # every pixel hidden
    logo.rect(30, 15, 50, 30, (20, 200, 20, 255))           # ...but one block
    size = (128, 72)
    panels = [sm.render_group_still(st, [logo, logo], size)
              for st in sm.group_style_names()]
    for st in sm.group_style_names(animated=True):
        panels += sm.render_group_frames(st, [logo, logo], size)[0]
    for im in panels:
        n = sum(c for col, c in im.colours().items() if col[:3] == hidden)
        assert n == 0, "%d pixels of the hidden background were painted" % n


# ============================================================================ PAD-305: the game's color profile
def _game_with(preset):
    """A game program built with a starting point's color profile.  What the menu reads is
    the pad_cp() its patched shaders carry, so one shader patched the way the build patches
    them stands in for the 8 MB program; None = a stock game."""
    from pinball_decryptor.core import colour_profile as cp
    from pinball_decryptor.plugins.stern import shader_profile as S
    shader = "precision mediump float;\nvoid main(){gl_FragColor = vec4(1.0);}"
    if preset is not None:
        shader = S.patch_source(shader, dict(cp.PRESETS)[preset])
    return b"\x7fELF" + b"\x00" * 60 + shader.encode("ascii") + b"\x00"


class _GameCard(object):
    """A card image whose games partition holds /title/game."""

    def __init__(self, game):
        self.game, self.reads = game, 0

    def preview(self, part, path, cap=None):
        assert path == "/title/game"
        self.reads += 1
        return self.game


def _cards(sm, tmp_path, monkeypatch, presets):
    """One card file per preset (a starting point's key, None = stock), each with the same
    green logo on a transparent background, and the card() the prepare loop hands round."""
    paths, games = [], {}
    for i, preset in enumerate(presets):
        p = tmp_path / ("card%d.raw" % i)
        p.write_bytes(bytes(8 + i))
        paths.append(str(p))
        games[str(p)] = _GameCard(_game_with(preset))
    logo = _rgba_png(64, 36, HIDDEN + (0,), block=((20, 10, 44, 26), (20, 200, 20, 255)))
    monkeypatch.setattr(sm, "logo_bytes", lambda ci, part, title: (logo, "/x/GameLogo.png"))
    monkeypatch.setattr(sm, "_profiles", {})
    return paths, games, (lambda path: (games[path], 3, "title"))


def _opaque(png_path, sm, size=(64, 36)):
    return [c for c in sm.panel_from_file(png_path, size).colours() if c[3] > 200]


def test_a_cards_color_profile_is_read_off_its_game_once(sm, tmp_path, monkeypatch):
    """card_profile reads the profile the GAME draws with (a Spike 2 profile lives in its
    shaders, not its pictures), once per card; a stock game has none; a card it cannot read
    keeps its own colours and says so rather than failing the menu."""
    paths, games, card = _cards(sm, tmp_path, monkeypatch, ["bw", None, "recommended"])
    said = []
    assert sm.card_profile(paths[0], card, said.append).name == "Black and white"
    assert sm.card_profile(paths[0], card, said.append).saturation == 0.0
    assert games[paths[0]].reads == 1, "read once, then remembered"
    assert sm.card_profile(paths[1], card, said.append) is None
    assert sm.card_profile(paths[2], card, said.append).name == "Recommended"
    assert said == []

    def broken(path):
        raise OSError("no games partition")
    assert sm.card_profile(str(tmp_path / "odd.raw"), broken, said.append) is None
    assert len(said) == 1 and "keep the card's own colours" in said[0]
    assert sm.profile_words(None) == ""
    assert sm.profile_words(sm.card_profile(paths[0], card)) == \
        " with its Black and white color profile"


@pytest.mark.skipif(not HAS_FFMPEG, reason="no ffmpeg")
def test_a_black_and_white_editions_menu_picture_is_black_and_white(sm, tmp_path, monkeypatch):
    """The menu card of an edition built with Black and white shows its logo the way its
    game does - grey - and the colour edition's beside it stays green.  The logo keeps its
    transparency.  A picture cached before this was cut in the card's own colours, so the
    cache key changed: it is rendered again, once."""
    paths, _g, card = _cards(sm, tmp_path, monkeypatch, ["bw", None])
    out, work = str(tmp_path / "out"), str(tmp_path / "work")
    os.makedirs(out)
    os.makedirs(work)
    said = []
    for i in (0, 1):
        assert sm._prepare_art(i, paths[i], sm.parse_art_spec("auto"), (64, 36), out, work,
                               card, log=said.append) == "art%d.png" % i
    grey = _opaque(os.path.join(out, "art0.png"), sm)
    green = _opaque(os.path.join(out, "art1.png"), sm)
    assert grey and all(max(c[:3]) - min(c[:3]) <= 2 for c in grey), grey[:5]
    assert all(abs(c[0] - 126) <= 3 for c in grey)          # luma of (20, 200, 20)
    assert green and all(c[1] - c[0] > 150 for c in green)
    assert "with its Black and white color profile" in said[0]
    assert "color profile" not in said[1]
    # transparent around the logo, as it was
    back = sm.panel_from_file(os.path.join(out, "art0.png"), (64, 36)).colours()
    assert sum(n for c, n in back.items() if c[3] == 0) > 64 * 36 // 2
    # a sidecar from before (no colour key) misses; a second run is cached
    side = sm.read_sidecar(os.path.join(out, "art0.png"))
    assert side["params"]["colour"] == sm.COLOUR_KEY
    said[:] = []
    sm._prepare_art(0, paths[0], sm.parse_art_spec("auto"), (64, 36), out, work, card,
                    log=said.append)
    assert "cached" in said[0]


@pytest.mark.skipif(not HAS_FFMPEG, reason="no ffmpeg")
def test_the_attract_clip_and_a_random_card_carry_each_games_profile(sm, tmp_path, monkeypatch):
    """The clip goes through ffmpeg with the profile in BOTH passes, so even the GIF's
    palette is grey; a random card over a colour and a black-and-white edition shows each
    member's logo in its own game's colours."""
    from pinball_decryptor.core import colour_profile as cp
    import subprocess
    src = str(tmp_path / "attract.mp4")
    subprocess.run([shutil.which("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc=duration=1:size=128x72:rate=10", "-pix_fmt", "yuv420p", src],
                   check=True)
    plan = sm.gif_first_plan((96, 54), 1, 10)
    for colour, want_grey in ((dict(cp.PRESETS)["bw"], True), (None, False)):
        gif = str(tmp_path / ("a%s.gif" % want_grey))
        sm.gif_fit(src, gif, plan, log=lambda s: None, **sm._with_colour(colour))
        spread = max(max(c[:3]) - min(c[:3]) for c in _opaque(gif, sm, (96, 54)))
        assert (spread <= 2) == want_grey, spread

    paths, _g, card = _cards(sm, tmp_path, monkeypatch, ["bw", None])
    out, work = str(tmp_path / "gout"), str(tmp_path / "gwork")
    os.makedirs(out)
    os.makedirs(work)
    sm._prepare_group(0, [0, 1], "mosaic", None, paths, (128, 72), out, work, card,
                      log=lambda s: None)
    px = _opaque(os.path.join(out, "gart0.png"), sm, (128, 72))
    assert any(max(c[:3]) - min(c[:3]) <= 2 and c[0] > 60 for c in px), "the B&W member"
    assert any(c[1] - c[0] > 150 for c in px), "the colour member"
