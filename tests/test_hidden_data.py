"""Simon (2026-12-04): "in Pad, every single image brought in - needs to be checked if it has personal EXIF data and if
it does, remove it" - core/hidden_data finds and removes it from pictures, videos and sounds, keeping the picture's
orientation and colour profile, its pixels and a clip's streams exactly as they were."""
import os
import subprocess

import pytest
from PIL import Image, PngImagePlugin

from pinball_decryptor.core import audio, hidden_data as HD

NAME = "Nathan Hestley"


def _exif(orientation=6):
    e = Image.Exif()
    e[0x010F] = "Apple"                     # Make
    e[0x0110] = "iPhone 15"                 # Model
    e[0x013B] = NAME                        # Artist
    e[0x0131] = "C:\\Users\\nathan\\tool"   # Software
    e[HD.ORIENTATION] = orientation
    gps = e.get_ifd(0x8825)
    gps[1] = "N"
    gps[2] = (51.0, 30.0, 0.0)
    return e


def _picture(path, **kw):
    im = Image.new("RGB", (40, 30))
    for x in range(40):
        for y in range(30):
            im.putpixel((x, y), (x * 6, y * 8, (x * y) % 255))
    im.save(path, **kw)


def _no_name(path):
    with open(path, "rb") as f:
        data = f.read()
    return NAME.encode() not in data and b"nathan" not in data and b"iPhone" not in data


def test_a_phone_jpeg_loses_gps_camera_and_author_but_not_its_orientation(tmp_path):
    src = str(tmp_path / "IMG_2041.jpg")
    _picture(src, exif=_exif(6), quality=90, icc_profile=b"\x00" * 128 + b"acsp" + b"\x00" * 100)
    words = HD.found(src)
    assert "GPS location" in words and "camera" in words and "owner or author" in words
    before = open(src, "rb").read()
    dst = str(tmp_path / "clean.jpg")
    r = HD.clean_copy(src, dst)
    assert r and not r.problem and "Removed hidden data from IMG_2041.jpg" in r.line("IMG_2041.jpg")
    assert open(src, "rb").read() == before                     # the user's own file is never changed
    assert HD.found(dst) == [] and _no_name(dst)
    with Image.open(dst) as im, Image.open(src) as orig:
        assert im.getexif().get(HD.ORIENTATION) == 6            # still stands the way it was taken
        assert im.info.get("icc_profile") == orig.info.get("icc_profile")
        assert im.tobytes() == orig.tobytes()                   # not re-compressed


def test_png_text_notes_and_exif_go(tmp_path):
    src = str(tmp_path / "pic.png")
    info = PngImagePlugin.PngInfo()
    info.add_text("Author", NAME)
    info.add_itxt("Comment", "made in C:\\Users\\nathan")
    _picture(src, pnginfo=info, exif=_exif(1))
    assert HD.found(src)
    dst = str(tmp_path / "out.png")
    assert HD.clean_copy(src, dst)
    assert HD.found(dst) == [] and _no_name(dst)
    with Image.open(dst) as a, Image.open(src) as b:
        assert a.tobytes() == b.tobytes()


def test_gif_comment_goes_and_the_loop_stays(tmp_path):
    src = str(tmp_path / "anim.gif")
    frames = [Image.new("RGB", (10, 10), (i * 80, 0, 0)) for i in range(3)]
    frames[0].save(src, save_all=True, append_images=frames[1:], loop=0, duration=100, comment=NAME.encode())
    assert "text notes" in HD.found(src)
    dst = str(tmp_path / "anim2.gif")
    assert HD.clean_copy(src, dst)
    assert HD.found(dst) == [] and _no_name(dst)
    with Image.open(dst) as im:
        assert im.n_frames == 3 and im.info.get("loop") == 0


def test_webp_and_tiff(tmp_path):
    for ext, kw in ((".webp", {"exif": _exif(1), "lossless": True}), (".tif", {"exif": _exif(1)})):
        src = str(tmp_path / ("p" + ext))
        _picture(src, **kw)
        assert HD.found(src), ext
        dst = str(tmp_path / ("q" + ext))
        r = HD.clean_copy(src, dst)
        assert r and not r.problem, (ext, r.problem)
        assert HD.found(dst) == [] and _no_name(dst), ext


def test_a_clean_file_is_copied_as_it_is(tmp_path):
    src = str(tmp_path / "plain.png")
    _picture(src)
    dst = str(tmp_path / "copy.png")
    r = HD.clean_copy(src, dst)
    assert not r and r.line("plain.png") == ""
    assert open(src, "rb").read() == open(dst, "rb").read()


def test_a_broken_picture_is_left_alone_and_reported(tmp_path):
    src = str(tmp_path / "bad.jpg")
    _picture(src, exif=_exif(1))
    data = open(src, "rb").read()
    open(src, "wb").write(data[:200])                           # cut short: EXIF readable, picture not
    dst = str(tmp_path / "bad2.jpg")
    r = HD.clean_copy(src, dst)
    if r:
        assert r.problem and "Could not remove hidden data" in r.line("bad.jpg")
        assert open(dst, "rb").read() == open(src, "rb").read()


needs_ffmpeg = pytest.mark.skipif(not (audio.find_ffmpeg() and audio.find_ffprobe()), reason="ffmpeg not installed")


def _tagged(path, inputs):
    subprocess.run([audio.find_ffmpeg(), "-v", "error", "-y", *inputs, "-shortest", "-metadata", "artist=" + NAME,
                    "-metadata", "location=+51.5074-000.1278/", "-metadata", "comment=home video",
                    "-metadata", "creation_time=2026-01-01T10:00:00Z", path], check=True)


@needs_ffmpeg
def test_a_video_loses_its_tags_and_keeps_its_streams(tmp_path):
    src = str(tmp_path / "clip.mp4")
    _tagged(src, ["-f", "lavfi", "-i", "testsrc=d=1:s=64x48", "-f", "lavfi", "-i", "sine=d=1"])
    words = HD.found(src)
    assert "GPS location" in words and "owner or author" in words
    dst = str(tmp_path / "clip_clean.mp4")
    r = HD.clean_copy(src, dst)
    assert r and not r.problem, r.problem
    assert HD.found(dst) == [] and _no_name(dst)
    assert HD._streams(src) == HD._streams(dst)


@needs_ffmpeg
@pytest.mark.parametrize("ext", [".wav", ".mp3", ".flac", ".ogg", ".m4a"])
def test_sounds_lose_their_tags(tmp_path, ext):
    src = str(tmp_path / ("s" + ext))
    _tagged(src, ["-f", "lavfi", "-i", "sine=d=1"])
    assert HD.found(src), ext
    dst = str(tmp_path / ("t" + ext))
    r = HD.clean_copy(src, dst)
    assert r and not r.problem, (ext, r.problem)
    assert HD.found(dst) == [] and _no_name(dst), ext


def test_clean_in_place_cleans_pads_own_copy(tmp_path):
    p = str(tmp_path / "own.jpg")
    _picture(p, exif=_exif(3))
    assert HD.clean_in_place(p)
    assert HD.found(p) == []
    with Image.open(p) as im:
        assert im.getexif().get(HD.ORIENTATION) == 3


@needs_ffmpeg
def test_a_clip_with_a_timecode_track_is_cleaned(tmp_path):
    """Found 2026-12-04: a DaVinci Resolve export carries a timecode (tmcd) data track an mp4 cannot take back once
    its labels are gone - the clean copy keeps the picture and sound tracks only."""
    src = str(tmp_path / "resolve.mp4")
    subprocess.run([audio.find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=d=1:s=64x48",
                    "-timecode", "01:00:00:00", "-pix_fmt", "yuv420p",
                    "-metadata", "creation_time=2026-01-01T10:00:00Z", src], check=True)
    assert HD.found(src)
    dst = str(tmp_path / "clean.mp4")
    r = HD.clean_copy(src, dst)
    assert r and not r.problem, r.problem
    assert HD.found(dst) == []
    assert HD._streams(src) == HD._streams(dst)
