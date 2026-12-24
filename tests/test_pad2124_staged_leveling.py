"""PAD-2124: loudness matched to stock, per-clip Level and audio profiles on
every maker with a Replace Audio tab, not just Stern.

The loose-file makers (JJP, Spooky, Pinball Brothers, Barrels of Fun, Dutch
Pinball, American Pinball, Chicago Gaming, Pedretti) play their sound files as
they are, so the replacement is leveled when it is staged, by the same rule a
Stern build's encoder uses (core/audio_balance).
"""

import hashlib
import math
import os
import struct
import wave
import zipfile

import pytest

from pinball_decryptor.core import audio_balance as AB
from pinball_decryptor.core.audio import find_ffmpeg
from pinball_decryptor.core.audio_slots import (AudioSlot, _audio_recipe,
                                                stage_replacements)

needs_ffmpeg = pytest.mark.skipif(not find_ffmpeg(), reason="needs ffmpeg")


def _tone(path, amp, seconds=3.0, rate=44100, channels=1, freq=440):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = bytearray()
        for i in range(int(seconds * rate)):
            v = int(amp * math.sin(2 * math.pi * freq * i / rate))
            frames += struct.pack("<h", v) * channels
        w.writeframes(bytes(frames))


def _slot(path, rel):
    from pinball_decryptor.core.audio import detect_audio_info
    return AudioSlot(rel_path=rel, abs_path=path, ext=os.path.splitext(path)[1],
                     info=detect_audio_info(path), size=os.path.getsize(path))


# -- the filter -------------------------------------------------------------

def test_gain_filter_plain_and_limited():
    assert AB.gain_filter(None, -3) == ""
    assert AB.gain_filter(0.01, -3) == ""
    assert AB.gain_filter(6, -20) == "volume=6.0000dB:precision=double"
    # a gain that pushes the peak past the ceiling gets the soft limiter
    f = AB.gain_filter(10, -3)
    assert f.startswith("volume=10.0000dB") and "aeval=" in f and "tanh" in f


@needs_ffmpeg
def test_a_loud_mono_recording_goes_into_a_stereo_slot(tmp_path):
    """PAD-2402: a spoken callout is mono, most games' sounds are stereo, and the limiter between
    the two crashed ffmpeg 8.1 four times out of five: the build stopped on it."""
    from pinball_decryptor.core.audio import detect_audio_info
    rep = str(tmp_path / "take" / "take.wav")
    _tone(rep, 28000, seconds=1.0)
    names = ["s%d.wav" % i for i in range(6)]
    for n in names:
        _tone(str(tmp_path / "game" / n), 32700, seconds=1.0, channels=2)
    slots = {n: _slot(str(tmp_path / "game" / n), n) for n in names}
    said = []
    done, failed = stage_replacements(
        slots, {n: rep for n in names}, log_cb=lambda t, lv: said.append(t),
        level_rule={"how": AB.MATCH, "project": 6})
    assert (done, failed) == (len(names), []), said
    assert detect_audio_info(slots[names[0]].abs_path).channels == 2


def test_a_crashed_ffmpeg_is_not_quoted_as_its_key_help():
    from pinball_decryptor.core.audio import _ffmpeg_reason
    assert "[q]" not in _ffmpeg_reason("ffmpeg", b"Input #0\r\nPress [q] to stop, [?] for help\r\n")


def test_level_to_none_without_measurements():
    assert AB.level_to(None, None) == (None, None, 0.0)


# -- the capability ---------------------------------------------------------

LOOSE = ["ap", "bof", "cgc", "dp", "jjp", "pb", "pedretti", "spooky"]


def test_every_loose_file_maker_levels_at_staging():
    from pinball_decryptor.core import registry
    registry.load_plugins()
    for key in LOOSE:
        caps = registry.get_manufacturer(key).capabilities
        assert caps.replace_audio, key
        assert caps.audio_level_offset and caps.audio_level_at_staging, key
    stern = registry.get_manufacturer("stern").capabilities
    # Stern levels in its own encoder: leveling at staging too would double it
    assert stern.audio_level_offset and not stern.audio_level_at_staging


# -- the profile the build takes --------------------------------------------

def test_shown_set_takes_the_shown_profile():
    from pinball_decryptor.plugins.stern import audio_profiles as P
    staged = {"audio_levels": {"a.wav": -3}, "audio_eq": {}}
    assert P.shown_set(staged)[0] == {"a.wav": -3}
    staged[P.STAGED_KEY] = {"names": ["Home", "Loud"], "shown": 2,
                            "sets": {"2": {"levels": {"a.wav": 4}, "eq": {}}}}
    assert P.shown_set(staged)[0] == {"a.wav": 4}


# -- the recipe -------------------------------------------------------------

def test_recipe_changes_with_the_level(tmp_path):
    a = str(tmp_path / "a.wav")
    _tone(a, 3000, seconds=0.2)
    slot = _slot(a, "a.wav")
    base = {"how": AB.MATCH, "project": 0, "clip": 0, "stock": a}
    r0 = _audio_recipe(slot, a, a, False)
    r1 = _audio_recipe(slot, a, a, False, level=base)
    r2 = _audio_recipe(slot, a, a, False, level=dict(base, clip=3))
    r3 = _audio_recipe(slot, a, a, False, level=dict(base, how=AB.OWN))
    assert len({r0, r1, r2, r3}) == 4


# -- staging, measured ------------------------------------------------------

@needs_ffmpeg
@pytest.mark.parametrize("clip", [0, 3, -4])
def test_staged_replacement_lands_on_stock_plus_clip(tmp_path, clip):
    assets = tmp_path / "assets"
    stock = str(assets / "sound" / "jackpot.wav")
    _tone(stock, 2000)                       # quiet stock
    rep = str(tmp_path / "rep.wav")
    _tone(rep, 20000, channels=2, freq=660)  # loud replacement
    want = AB.measure(stock)["lufs"] + clip
    slots = {"sound/jackpot.wav": _slot(stock, "sound/jackpot.wav")}
    staged, fails = stage_replacements(
        slots, {"sound/jackpot.wav": rep}, assets_dir=str(assets),
        level_by_rel={"sound/jackpot.wav": clip},
        level_rule={"how": AB.MATCH, "project": 0})
    assert (staged, fails) == (1, [])
    got = AB.measure(stock)["lufs"]
    assert abs(got - want) <= 0.3, (got, want)


@needs_ffmpeg
def test_own_level_with_no_offset_keeps_the_sound(tmp_path):
    assets = tmp_path / "assets"
    stock = str(assets / "s.wav")
    _tone(stock, 2000)
    rep = str(tmp_path / "rep.wav")
    _tone(rep, 20000, freq=660)
    slots = {"s.wav": _slot(stock, "s.wav")}
    staged, fails = stage_replacements(
        slots, {"s.wav": rep}, assets_dir=str(assets),
        level_rule={"how": AB.OWN, "project": 0})
    assert (staged, fails) == (1, [])

    def pcm(p):
        with wave.open(p) as w:
            return hashlib.sha1(w.readframes(w.getnframes())).hexdigest()
    assert pcm(stock) == pcm(rep)


@needs_ffmpeg
def test_a_lossy_slot_is_never_left_over_full_scale(tmp_path):
    """A near-silent stock sound falls back to the peak fit (the replacement
    raised to the ceiling); Ogg Vorbis then overshoots it, which clips on the
    machine, so the gain comes down by the overshoot."""
    import subprocess
    ff = find_ffmpeg()
    assets = tmp_path / "assets"
    os.makedirs(assets)
    stock = str(assets / "quiet.ogg")
    subprocess.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i",
                    "sine=f=440:d=3", "-af", "volume=-30dB", "-c:a",
                    "libvorbis", stock], check=True)
    rep = str(tmp_path / "rep.wav")
    subprocess.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i",
                    "anoisesrc=c=pink:a=0.4:d=3", "-ac", "2", rep], check=True)
    slots = {"quiet.ogg": _slot(stock, "quiet.ogg")}
    staged, fails = stage_replacements(
        slots, {"quiet.ogg": rep}, assets_dir=str(assets),
        level_rule={"how": AB.MATCH, "project": 0})
    assert (staged, fails) == (1, [])
    assert AB.measure(stock)["peak"] <= 0.0


# -- what ships: PAD's own folders stay out of the build ---------------------

def _project(tmp_path):
    """A project folder after a replaced sound: the game's files, its baseline (listing a
    game's own root dotfile), and what the app keeps beside them."""
    from pinball_decryptor.core.checksums import CHECKSUMS_FILE
    root = tmp_path / "proj"
    (root / "assets" / "sound").mkdir(parents=True)
    (root / "assets" / "sound" / "a.wav").write_bytes(b"new")
    (root / ".gamerc").write_text("game's own")
    (root / ".orig" / "assets" / "sound").mkdir(parents=True)
    (root / ".orig" / "assets" / "sound" / "a.wav").write_bytes(b"stock")
    (root / ".staged_changes.json").write_text("{}")
    (root / CHECKSUMS_FILE).write_text(
        "%s  assets/sound/a.wav\n%s  .gamerc\n" % ("0" * 32, "1" * 32))
    return root


def test_pad_entries_at_root_keeps_the_games_own_dotfile(tmp_path):
    from pinball_decryptor.core.checksums import pad_entries_at_root
    skip = pad_entries_at_root(str(_project(tmp_path)), ("extra",))
    assert {".orig", ".staged_changes.json", "extra", "build"} <= skip
    assert ".gamerc" not in skip and "assets" not in skip


def test_ap_zip_leaves_out_the_stock_snapshots(tmp_path):
    from pinball_decryptor.plugins.ap.formats import create_zip
    out = tmp_path / "out.zip"
    create_zip(str(_project(tmp_path)), str(out))
    names = set(zipfile.ZipFile(out).namelist())
    assert "assets/sound/a.wav" in names and ".gamerc" in names
    assert not any(n.startswith((".orig", ".staged", ".checksums")) for n in names)


def test_bof_staging_paths_are_a_runs_own():
    from pinball_decryptor.plugins.bof.pipeline import _wsl_tmp
    from pinball_decryptor.core.wsl_disk import _bof_detail
    a, b = _wsl_tmp("winchester", ".tar.gz"), _wsl_tmp("winchester", ".tar.gz")
    assert a != b and a.startswith("/var/tmp/bof_winchester_") and a.endswith(".tar.gz")
    # the WSL disk view still names the game, not the run's tag
    assert _bof_detail(_wsl_tmp("winchester", "_extracted").rsplit("/", 1)[-1]) \
        == _bof_detail("bof_winchester_extracted")


def test_cgc_partition_copy_time_grows_with_its_size():
    from pinball_decryptor.plugins.cgc.pipeline import _dd_timeout
    assert _dd_timeout(100 << 20) == 900                 # small: the old floor
    assert _dd_timeout(3 << 30) == 3072                  # 3 GiB: a second per MiB
    assert _dd_timeout(100 << 20, 1800) == 1800
