"""PAD-2398: Homebrew's plain ``ffmpeg`` no longer has the Ogg Vorbis encoder.
PAD preferred it to its own bundled one, so on a Mac every .ogg replacement
was skipped with "ffmpeg failed setting the loudness" and no reason."""

import os
import shutil
import subprocess
from types import SimpleNamespace

import pytest

import pinball_decryptor.core.audio as audio
import pinball_decryptor.core.audio_slots as slots


@pytest.fixture
def mac(monkeypatch, tmp_path):
    """brew's ffmpeg and the bundled one; ``can`` holds those that write .ogg."""
    brew = tmp_path / "brew" / "ffmpeg"
    full = tmp_path / "ffmpeg-full" / "ffmpeg"
    bundled = tmp_path / "app" / "ffmpeg-macos-aarch64-v7.1"
    for f in (brew, full, bundled):
        f.parent.mkdir()
        f.write_bytes(b"x")
    m = SimpleNamespace(brew=str(brew), full=str(full), bundled=str(bundled),
                        can={str(bundled)}, asked=[])

    def _run(cmd, **_kw):
        m.asked.append(cmd[0])
        out = " A....D libvorbis   libvorbis\n" if cmd[0] in m.can else " A....D aac  AAC\n"
        return SimpleNamespace(returncode=0, stdout=out, stderr="")

    monkeypatch.setattr(audio.subprocess, "run", _run)
    monkeypatch.setattr(audio, "_ffmpeg_path", None)
    monkeypatch.setattr(audio, "_ffmpeg_shimmed", False)
    monkeypatch.setattr(audio, "_ffmpeg_shim_dir", "")
    monkeypatch.setattr(audio, "_ffmpeg_shim_src", "")
    monkeypatch.setattr(audio, "_ffmpeg_candidates", lambda _n: [m.brew])
    monkeypatch.setattr(audio, "_imageio_ffmpeg_exe", lambda: m.bundled)
    monkeypatch.setattr(shutil, "which", lambda _n: None)
    return m


@pytest.mark.parametrize("on_path", [True, False])
def test_the_bundled_one_is_used_when_brews_cannot_write_ogg(mac, monkeypatch, on_path):
    monkeypatch.setattr(shutil, "which", lambda _n: mac.brew if on_path else None)
    assert audio.find_ffmpeg() == mac.bundled


def test_brews_is_kept_when_it_can(mac):
    mac.can.add(mac.brew)
    assert audio.find_ffmpeg() == mac.brew


def test_ffmpeg_full_is_found(mac, monkeypatch):
    mac.can = {mac.full}
    monkeypatch.setattr(audio, "_ffmpeg_candidates", lambda _n: [mac.brew, mac.full])
    assert audio.find_ffmpeg() == mac.full
    monkeypatch.undo()
    monkeypatch.setattr(audio.sys, "platform", "darwin")
    assert "/opt/homebrew/opt/ffmpeg-full/bin/ffmpeg" in audio._ffmpeg_candidates("ffmpeg")


def test_the_first_one_when_none_can(mac):
    mac.can = set()
    assert audio.find_ffmpeg() == mac.brew


def test_the_only_one_is_not_asked(mac, monkeypatch):
    monkeypatch.setattr(audio, "_imageio_ffmpeg_exe", lambda: None)
    assert audio.find_ffmpeg() == mac.brew and mac.asked == []


def test_plain_ffmpeg_on_path_becomes_the_bundled_one(mac, monkeypatch):
    """The plugins with a finder of their own only see PATH."""
    monkeypatch.setattr(shutil, "which", lambda _n: mac.brew)
    monkeypatch.setenv("PATH", os.path.dirname(mac.brew))
    audio.ensure_bundled_ffmpeg_on_path()
    first = os.environ["PATH"].split(os.pathsep)[0]
    assert first == audio._ffmpeg_shim_dir and audio._ffmpeg_shim_src == mac.bundled


@pytest.mark.parametrize("stderr, says", [
    (b"[aost#0:0 @ 0x1] Unknown encoder 'libvorbis'\nError opening output files: Encoder not found\n",
     "can't write Ogg Vorbis files"),
    (b"Input #0\nsong.m4a: Invalid data found when processing input\n",
     "Invalid data found when processing input"),
])
def test_a_skipped_song_says_why(monkeypatch, tmp_path, stderr, says):
    monkeypatch.setattr(audio, "_ffmpeg_path", "/opt/homebrew/bin/ffmpeg")
    monkeypatch.setattr(slots, "find_ffmpeg", lambda: "/opt/homebrew/bin/ffmpeg")
    monkeypatch.setattr(subprocess, "run", lambda *_a, **_k: SimpleNamespace(
        returncode=8, stdout=b"", stderr=stderr))
    stock, song = tmp_path / "BG_Carnival.ogg", tmp_path / "song.m4a"
    stock.write_bytes(b"stock")
    song.write_bytes(b"song")
    slot = slots.AudioSlot("BG_Carnival.ogg", str(stock), ".ogg",
                           audio.AudioInfo(str(stock), channels=2, sample_rate=44100), 5)
    ok, err = slots.stage_replacement(slot, str(song))
    assert not ok and err.startswith("ffmpeg failed converting to .ogg: ") and says in err
    assert stock.read_bytes() == b"stock"
