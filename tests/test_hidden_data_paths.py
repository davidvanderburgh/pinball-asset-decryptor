"""Simon (2026-12-04): "in Pad, every single image brought in - needs to be checked if it has personal EXIF data and if
it does, remove it" - the real ways a file comes into PAD, each run end to end: the Replace tabs' staging (pictures,
sounds, clips), a co-op character picture, a test card file, an ffmpeg conversion, and the Write's last check (which
cleans the project's replacements and never the game's own files)."""
import os
import subprocess

import pytest
from PIL import Image

from pinball_decryptor.core import audio, checksums, hidden_data as HD

NAME = b"Nathan Hestley"
needs_ffmpeg = pytest.mark.skipif(not (audio.find_ffmpeg() and audio.find_ffprobe()), reason="ffmpeg not installed")


@pytest.fixture(autouse=True)
def _own_memory(tmp_path, monkeypatch):
    """The "already checked" memory lives in the test's folder, never the user's settings."""
    monkeypatch.setattr(HD, "_clean_seen", None)
    monkeypatch.setattr(HD, "_seen_file", lambda: str(tmp_path / "checked.json"))
    lines = []
    HD.set_reporter(lambda text, level: lines.append(text))
    yield lines
    HD.set_reporter(None)


def _tagged_jpeg(path, size=(32, 24)):
    e = Image.Exif()
    e[0x013B] = NAME.decode()
    e[0x010F] = "Apple"
    e[0x8825] = {1: "N", 2: (51.0, 30.0, 0.0)}
    Image.new("RGB", size, (200, 40, 40)).save(path, exif=e, comment=NAME)


def _bytes_have_name(path):
    with open(path, "rb") as f:
        return NAME in f.read()


def _tagged_media(path, inputs):
    subprocess.run([audio.find_ffmpeg(), "-v", "error", "-y", *inputs, "-shortest",
                    "-metadata", "artist=" + NAME.decode(), "-metadata", "location=+51.5-000.1/", path], check=True)


def test_replace_images_staging_leaves_the_tags_behind(tmp_path, _own_memory):
    from pinball_decryptor.core import image_slots
    slot_file = tmp_path / "slot.jpg"
    Image.new("RGB", (32, 24), (0, 0, 0)).save(slot_file)
    slot = image_slots.ImageSlot(rel_path="slot.jpg", abs_path=str(slot_file), ext=".jpg",
                                 info=image_slots.detect_image_info(str(slot_file)),
                                 size=os.path.getsize(slot_file), probed=True)
    rep = tmp_path / "IMG_2041.jpg"
    _tagged_jpeg(rep)
    ok, detail = image_slots.stage_replacement(slot, str(rep))
    assert ok, detail
    assert HD.found(str(slot_file)) == [] and not _bytes_have_name(slot_file)
    assert _bytes_have_name(rep)                                   # the user's file is as it was


@needs_ffmpeg
def test_replace_audio_staging_leaves_the_tags_behind(tmp_path):
    from pinball_decryptor.core import audio_slots
    slot_file = str(tmp_path / "idx0001.wav")
    subprocess.run([audio.find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "sine=d=1", "-ar", "44100",
                    "-ac", "2", slot_file], check=True)
    slot = audio_slots.AudioSlot(rel_path="audio/idx0001.wav", abs_path=slot_file, ext=".wav",
                                 info=audio.detect_audio_info(slot_file), size=os.path.getsize(slot_file))
    rep = str(tmp_path / "song.wav")
    _tagged_media(rep, ["-f", "lavfi", "-i", "sine=d=1"])
    ok, detail = audio_slots.stage_replacement(slot, rep)
    assert ok, detail
    assert HD.found(slot_file) == [] and not _bytes_have_name(slot_file)


@needs_ffmpeg
def test_replace_video_staging_leaves_the_tags_behind(tmp_path):
    from pinball_decryptor.core import video_slots
    slot_file = str(tmp_path / "clip.mp4")
    subprocess.run([audio.find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=d=1:s=64x48",
                    "-pix_fmt", "yuv420p", slot_file], check=True)
    slot = video_slots.VideoSlot(rel_path="video/clip.mp4", abs_path=slot_file, ext=".mp4", info=None,
                                 size=os.path.getsize(slot_file), probed=False)
    rep = str(tmp_path / "mine.mp4")
    _tagged_media(rep, ["-f", "lavfi", "-i", "testsrc=d=1:s=64x48", "-pix_fmt", "yuv420p"])
    ok, detail = video_slots.stage_replacement(slot, rep)
    assert ok, detail
    assert HD.found(slot_file) == [] and not _bytes_have_name(slot_file)


@needs_ffmpeg
def test_a_conversion_never_carries_tags(tmp_path):
    from pinball_decryptor.core import video
    src = str(tmp_path / "in.mp4")
    _tagged_media(src, ["-f", "lavfi", "-i", "testsrc=d=1:s=64x48", "-pix_fmt", "yuv420p"])
    dst = str(tmp_path / "out.mov")
    ok, _actions = video.remux_video_to(src, dst, None)
    assert ok
    assert HD.found(dst) == [] and not _bytes_have_name(dst)


def test_a_coop_character_picture_is_brought_in_clean(tmp_path, _own_memory):
    from pinball_decryptor.plugins.stern import coop_play as CP
    project = tmp_path / "proj"
    project.mkdir()
    CP.save_characters(str(project), {"pick": True, "time": CP.PICK_TIME,
                                      "list": [{"name": "ME", "sub": "", "ability": "", "picture": ""}]})
    rep = tmp_path / "me.jpg"
    _tagged_jpeg(rep, (64, 64))
    chars = CP.save_picture(str(project), 0, str(rep))
    copy = os.path.join(str(project), chars["list"][0]["picture"])
    assert HD.found(copy) == [] and not _bytes_have_name(copy)
    assert _bytes_have_name(rep)
    assert any("Removed hidden data from me.jpg" in t for t in _own_memory)


def test_a_test_card_file_goes_clean(tmp_path):
    from pinball_decryptor.webui import testcard_core as TC
    rep = tmp_path / "photo.jpg"
    _tagged_jpeg(rep)
    work = tmp_path / "work"
    work.mkdir()
    out = TC.clean_for_card(str(rep), str(work), "file01")
    assert out != str(rep) and HD.found(out) == [] and not _bytes_have_name(out)
    plain = tmp_path / "plain.png"
    Image.new("RGB", (8, 8)).save(plain)
    assert TC.clean_for_card(str(plain), str(work), "file02") == str(plain)


def test_the_writes_last_check_cleans_replacements_and_never_the_games_files(tmp_path):
    from pinball_decryptor.plugins.stern import pipeline
    project = tmp_path / "proj"
    (project / "images").mkdir(parents=True)
    stock = project / "images" / "stock.jpg"
    _tagged_jpeg(stock)                                         # the game's own file, tags and all
    mine = project / "images" / "mine.jpg"
    Image.new("RGB", (32, 24)).save(mine)
    checksums.generate_checksums(str(project))
    _tagged_jpeg(mine)                                          # a replacement staged before the check came in
    later = os.path.getmtime(project / checksums.CHECKSUMS_FILE) + 5
    os.utime(mine, (later, later))
    stock_before = stock.read_bytes()
    logs = []
    pipeline._without_hidden_data(str(project), lambda t, lvl="info": logs.append(t))
    assert HD.found(str(mine)) == [] and not _bytes_have_name(mine)
    assert stock.read_bytes() == stock_before                   # never the game's own
    assert any("removed from 1 replaced file" in t for t in logs)
    # the next Write does not look again
    logs.clear()
    pipeline._without_hidden_data(str(project), lambda t, lvl="info": logs.append(t))
    assert not logs
