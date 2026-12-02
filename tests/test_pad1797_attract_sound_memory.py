"""PAD-1797: a Write refused a music mode's song as too long for the machine's memory the day after the same
songs wrote fine. In between, its maker had put 3 to 6 minute songs under the attract flipper code's clips. The
runtime stops an item's sound when the item ends, but the build kept each song whole (up to 20 minutes for a code
set's clip), so they took memory beside the modes' songs; and the refusal's list left them out.

Reopened: with the songs cut to their clips the same Write was refused again, as his clips are 2 to 5 minutes long:
eleven songs, 175 MB, still in image.bin, which the game holds in memory for good. Each attract item's sound now
goes into a sound bank of its own, in memory only while it plays, and its item points the carrier at its bank sid."""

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



# ---- reopened: the attract items' sounds play from sound banks --------------------------------------------------

def _acl_used(SM):
    # items 1 and 3 share one file (one record, 500); item 2 has its own (501)
    return [{"slot": 10, "host": 500, "mode": SM.aclip_mode(1), "frames": 44100 * 300, "rel": "a.wav", "name": ""},
            {"slot": 10, "host": 501, "mode": SM.aclip_mode(2), "frames": 44100 * 200, "rel": "b.wav", "name": ""},
            {"slot": 10, "host": 500, "mode": SM.aclip_mode(3), "frames": 44100 * 300, "rel": "a.wav", "name": ""}]


def test_each_attract_record_is_a_bank_entry_on_the_carrier():
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.plugins.stern import sound_modes as SM
    modes = SM.Modes(aclips=[(1, "a.wav")])
    modes.aclip_plan = {"request": 77, "slot": 10}
    got = E._aclip_bank_entries(modes, _acl_used(SM), {500: (1, 2), 501: (1, 2)})
    assert [u["idx"] for u in got] == [500, 501]
    assert all(u["request"] == 77 and u["swap"] and u["aclip"] for u in got)
    assert E._bankable_idx(got) == {500, 501}
    assert sorted(modes.aclip_banked) == [500, 501] and "attract item 1" in got[0]["what"]
    # no carrier: the items play silent anyway, and nothing goes into a bank for them
    modes.aclip_plan = {}
    assert E._aclip_bank_entries(modes, _acl_used(SM), {500: (1, 2)}) == []
    assert E._aclip_bank_entries(None, _acl_used(SM), {500: (1, 2)}) == []


def test_attract_sounds_go_into_a_bank_although_image_bin_has_room(monkeypatch, tmp_path):
    """As a music mode's files do (PAD-749): image.bin is held in memory for good, a bank only while it plays."""
    from pinball_decryptor.plugins.stern import bank_build as BB
    from pinball_decryptor.plugins.stern import engine as E
    from tests.test_pad606_game_sounds_in_banks import _Reader, _image, _rec
    img = _image(tmp_path)
    params = [{"idx": i, "chan": 1, "length": 100, "findkey": bytes([i]) * 8} for i in (1, 2, 3)]
    grows = {1: (100, 4000), 2: (100, 3000), 3: (100, 2000)}
    audio_edits = {i: "s%d.wav" % i for i in grows}
    monkeypatch.delenv(BB.BANK_CAP_ENV, raising=False)       # everything fits in image.bin
    monkeypatch.setattr(E, "_read_stock_directory",
                        lambda gr, im: MD.Directory(b"".join(_rec(i) for i in range(4)), 4, 0x9000, 0))
    acl = [{"name": "Attract sounds", "key": "aclip", "aclip": True, "swap": True, "what": "attract item %d" % i,
            "request": 77, "idx": i} for i in (2, 3)]
    plan, edits2, grows2 = E._plan_sound_banks("game", str(img), params, dict(audio_edits), dict(grows), {}, acl,
                                               _Reader(), None, None, lambda *a: None)
    assert plan is not None and sorted(plan.grows) == [2, 3]
    assert sorted(grows2) == [1] and sorted(edits2) == [1]
    # a mode's own swapped sound alone, with room: the build it was (the rule before is kept)
    own = [dict(acl[0], aclip=False, what="")]
    plan2, _e2, grows3 = E._plan_sound_banks("game", str(img), params, dict(audio_edits), dict(grows), {}, own,
                                             _Reader(), None, None, lambda *a: None)
    assert plan2 is None and sorted(grows3) == [1, 2, 3]


def test_a_banked_attract_sound_is_named_by_its_bank_sid():
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.plugins.stern import sound_modes as SM
    modes = SM.Modes(aclips=[(1, "a.wav")])
    modes.aclip_plan = {"request": 77, "slot": 10}
    modes.aclip_banked = {500: {"bank_sid": 0x2a0003}}
    # 500 left image.bin for its bank (no grown record); 501 stayed there and swaps as before
    params = [{"idx": 10, "findkey": bytes([1] * 8)}, {"idx": 500, "findkey": bytes([2] * 8)},
              {"idx": 501, "grown": True, "findkey": bytes([3] * 8)}]
    out = E._aclip_lines(params, _acl_used(SM), modes, lambda *a: None)
    assert out["request"] == 77 and out["key"] == bytes([1] * 8)
    assert out["sounds"] == [(1, bytes(8), 300000, 0x2a0003), (2, bytes([3] * 8), 200000),
                             (3, bytes(8), 300000, 0x2a0003)]
    text = SM.cfg_text(0, 0, [], False, aclips=out)
    lines = [ln for ln in text.splitlines() if ln.startswith("aclip")]
    assert lines == ["aclip\t1\t77\t0101010101010101\t0000000000000000\t300000\t%d" % 0x2a0003,
                     "aclip\t2\t77\t0101010101010101\t0303030303030303\t200000",
                     "aclip\t3\t77\t0101010101010101\t0000000000000000\t300000\t%d" % 0x2a0003]


def test_the_runtime_points_the_carrier_at_a_banked_sounds_sid():
    import pathlib
    rt = (pathlib.Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "modes" / "sdk"
          / "pad_mode_runtime.c").read_text(encoding="utf-8")
    assert 'acl_sound_line(f[1], f[2], f[3], f[4], f[5], n >= 7 ? f[6] : 0);' in rt
    start = rt[rt.index("static void acl_start("):rt.index("static void acl_stop(")]
    # the bank sid (0: the request's own list back, for a sound in image.bin) before the request plays
    assert start.index("pm_sound_sid(acl.request, acl.sid[k])") < start.index("pm_sound(acl.request);")
    assert "acl.swap_until = acl.sid[k] ? 0 :" in start
    stop = rt[rt.index("static void acl_stop("):rt.index("static void acl_stop(") + 600]
    assert "if (acl.sid[k]) pm_sound_sid(acl.request, 0);" in stop
    look = rt[rt.index("static int acl_lookup(pm_reg *r)\n{"):rt.index("static void acl_sound_arm(void)\n{")]
    assert "acl.sid[w]" in look            # a banked sound's record is never swapped in


def test_the_memory_meter_counts_the_attract_sounds_as_the_write_builds_them(tmp_path):
    """The owner's meter read 2,040 of 2,182 MB while the Write refused: it left the attract items' songs out."""
    import wave
    from pinball_decryptor.core.audio import AudioInfo
    from pinball_decryptor.plugins.stern import attract_items as AI
    from pinball_decryptor.plugins.stern import memory_budget as MB
    from pinball_decryptor.webui.tabs.audio import _memory_estimate
    songs = []
    for n in ("a", "b"):
        p = tmp_path / ("%s.wav" % n)
        with wave.open(str(p), "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(44100)
            w.writeframes(bytes(4 * 44100 * 10))         # 10 s of stereo
        songs.append(str(p))
    rec = AI.Record()
    rec.code = "LLRR"
    for text, secs, song in (("ONE", 3, songs[0]), ("TWO", 5, songs[1]), ("THREE", 3, songs[0])):
        rec.code_items.append(AI.Item("text", AI.CODE_ENTRY, "after", text=text, seconds=secs, sound=song))
    AI.save(str(tmp_path), rec)
    slots = [("audio/idx0001.wav", "x", AudioInfo("x", "pcm", 2, 44100, 16, 10.0))]
    est = _memory_estimate(str(tmp_path), slots, {}, {}, {}, {}, [])
    # each cut to its card's time, mono as the carrier plays it; ONE and THREE share one record
    assert sum(est["banks"]) == MB.pcm_bytes(3, 1) + MB.pcm_bytes(5, 1)
    assert est["image"] == MB.pcm_bytes(10, 2)
