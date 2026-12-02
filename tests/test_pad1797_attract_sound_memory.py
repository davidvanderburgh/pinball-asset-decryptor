"""PAD-1797: a Write refused a music mode's song as too long for the machine's memory the day after the same
songs wrote fine. In between, its maker had put 3 to 6 minute songs under the attract flipper code's clips. The
runtime stops an item's sound when the item ends, but the build kept each song whole (up to 20 minutes for a code
set's clip), so they took memory beside the modes' songs; and the refusal's list left them out."""

import shutil
import subprocess
import wave

import pytest

from pinball_decryptor.plugins.stern import attract_items as AI
from pinball_decryptor.plugins.stern.spike2 import masterdir as MD
from pinball_decryptor.plugins.stern.spike2 import soundbank as SB
from tests.test_spike2_soundbank import _image_header, _record


def _ffmpeg():
    try:
        return AI._ffmpeg()
    except AI.AttractError:
        return shutil.which("ffmpeg")


def test_clip_ms_is_the_clips_own_length_or_its_shorter_seconds():
    assert AI.clip_ms(30.0, 0, False) == 30000
    assert AI.clip_ms(30.0, 10, False) == 10000
    assert AI.clip_ms(30.0, AI.CODE_SECONDS, True) == 30000          # a code set's item: its clip decides
    assert AI.clip_ms(600.0, 0, False) == AI.MAX_SECONDS * 1000
    assert AI.clip_ms(0.0, 0, False) == 5000                          # unreadable: as the build has always done


def test_a_clips_song_is_cut_to_the_time_the_clip_is_up(tmp_path):
    ff = _ffmpeg()
    if not ff:
        pytest.skip("no ffmpeg")
    clip, song = tmp_path / "clip.mp4", tmp_path / "song.wav"
    run = lambda *a: subprocess.run([ff, "-y", "-loglevel", "error", *a], check=True)   # noqa: E731
    run("-f", "lavfi", "-i", "color=c=red:s=64x48:d=3", "-c:v", "libx264", str(clip))
    run("-f", "lavfi", "-i", "sine=f=220:d=12", str(song))
    project = tmp_path / "proj"
    project.mkdir()
    rec = AI.clean({"items": [{"kind": "clip", "file": str(clip), "sound": str(song), "seconds": 0},
                              {"kind": "clip", "file": str(clip), "sound": str(song), "seconds": 2}],
                    "code": {"keys": "LLRR", "items": [{"kind": "clip", "file": str(clip), "sound": str(song),
                                                                "seconds": AI.CODE_SECONDS}]}})
    AI.save(str(project), rec)
    got = dict(AI.sound_wavs(str(project), ffmpeg=ff))
    secs = {}
    for sid, w in got.items():
        with wave.open(w) as wf:
            secs[sid] = wf.getnframes() / float(wf.getframerate())
    # the round's clip (3 s), the same clip held 2 s, and the code set's clip: 3 s, never the 12 s song
    assert abs(secs[1] - 3.0) < 0.2 and abs(secs[2] - 2.0) < 0.2 and abs(secs[AI.SOUND_SET + 1] - 3.0) < 0.2


def test_the_refusal_names_every_longer_sound_its_sum_counts(monkeypatch, tmp_path):
    """Two songs too long for the room: the refusal for the longest names the other one too, as a sound the
    machine's memory has to hold beside it."""
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.plugins.stern import bank_build as BB
    img = tmp_path / "image.bin"
    img.write_bytes(_image_header(md_off=1000, count=10))
    sizes = {1: 16_000_000, 2: 100_000_000, 3: 16_000_000, 4: 16_000_000, 5: 90_000_000}
    params = [{"idx": i, "chan": 2, "length": 100, "findkey": bytes([i]) * 8} for i in sizes]
    grows = {i: (100, n // 4) for i, n in sizes.items()}
    audio_edits = {i: "s%d.wav" % i for i in grows}
    used = [{"idx": i, "swap": i not in (2, 5), "music": i in (2, 5), "sid": 0x90 + i if i in (2, 5) else None,
             "key": "music" if i in (2, 5) else "call:%d" % i, "name": "M%d" % i} for i in grows]
    monkeypatch.setenv(BB.BANK_CAP_ENV, "1000000")
    recs = b"".join(_record(0x100 ^ 0xDEADBEEF, body_off=0x1000 * i) for i in range(6))
    monkeypatch.setattr(E, "_read_stock_directory", lambda gr, im: MD.Directory(recs, 6, 0x9000, 0))

    class Reader(object):
        def iter_regular_files(self, **kw):
            return iter([("/godzilla_le/image.bin", 5, {})])

    monkeypatch.setattr(SB, "MAPPED_MAX", 140_000_000)
    with pytest.raises(RuntimeError) as got:
        E._plan_sound_banks("game", str(img), params, audio_edits, grows, {}, used,
                            Reader(), None, None, lambda *a: None)
    why = str(got.value)
    assert "M2's" in why and "(this one)" in why
    listed = why.split("best taken from the longest of them:")[1].split("\n\n")[0]
    assert "M5's" in listed, listed
    # the longest first: this one, then the other song
    assert listed.index("M2's") < listed.index("M5's")
