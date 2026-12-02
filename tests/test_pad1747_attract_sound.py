"""PAD-1747: sound for the attract items (the round's and the flipper code set's): a clip's own sound or a sound file
of the owner's, played from the moment the item goes up until it ends.

The record (an item's ``sound``), its id in attract.cfg, the WAVs the Write takes out of the files, the carrier's
``aclip`` lines in sounds.cfg, the runtime that plays and stops them, and the Attract page's Sound button."""
import os
import pathlib
import shutil
import subprocess
import wave

import pytest

from pinball_decryptor.plugins.stern import attract_items as AI
from pinball_decryptor.plugins.stern import sound_modes as SM

ROOT = pathlib.Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "tools" / "spike2_emu" / "modes" / "sdk" / "pad_mode_runtime.c"
PAGE_JS = ROOT / "pinball_decryptor" / "webui" / "static" / "js" / "tabs" / "attract.js"


# ---- the record ------------------------------------------------------------------------------------------------
def test_an_items_sound_is_kept_in_the_record():
    rec = AI.clean({"items": [
        {"kind": "clip", "file": "making-of.mp4", "sound": "own"},
        {"kind": "photo", "file": "tokyo.jpg", "sound": r"C:\music\theme.mp3"},
        {"kind": "text", "text": "HI", "sound": "own"},              # a text card has no sound of its own
        {"kind": "photo", "file": "b.jpg", "sound": "notes.txt"},    # not a sound file
        {"kind": "clip", "file": "c.mp4"},                            # an old record: silent
    ], "code": {"keys": "LLRR", "items": [{"kind": "clip", "file": "bts.mp4", "sound": "own"}]}})
    assert [it.sound for it in rec.items] == ["own", r"C:\music\theme.mp3", "", "", ""]
    assert rec.code_items[0].sound == "own"
    assert AI.clean(rec.as_dict()).as_dict() == rec.as_dict()
    assert "sound" not in rec.items[4].as_dict()                    # silent items save as they always did
    assert rec.items[0].sound_source() == "making-of.mp4"
    assert rec.items[1].sound_source() == r"C:\music\theme.mp3"
    assert [it.sound_label() for it in rec.items[:3]] == ["its own sound", "theme.mp3", "silent"]


def test_sound_ids_name_the_rounds_items_then_the_sets():
    rec = AI.clean({"items": [{"kind": "text", "text": "A"}, {"kind": "text", "text": "B"}],
                    "code": {"keys": "LLRR", "items": [{"kind": "text", "text": "C"}] * 2}})
    assert [AI.sound_id(rec, it) for it in rec.items] == [1, 2]
    assert [AI.sound_id(rec, it) for it in rec.code_items] == [AI.SOUND_SET + 1, AI.SOUND_SET + 2]
    assert AI.sound_id(rec, AI.Item("text", 0)) == 0
    assert AI.SOUND_IDS <= SM.ACLIP_MAX and AI.MAX_ITEMS <= AI.SOUND_SET


def test_attract_cfg_names_an_items_sound():
    text = AI.cfg_text([(3, "after", "PadAttract1", 5000, 1), (4, "before", "PadAttract2", 6000, 0)],
                       code=(30, "LLRR", (1, 2, 3), [("PadAttract3", 9000, 65), ("PadAttract4", 4000)], True))
    lines = text.splitlines()
    assert "item 3 after PadAttract1 5000 1" in lines
    assert "item 4 before PadAttract2 6000" in lines                 # silent: no sixth field, as before
    assert "code_item PadAttract3 9000 65" in lines
    assert "code_item PadAttract4 4000" in lines


# ---- the sound build ---------------------------------------------------------------------------------------------
def test_aclip_modes_sit_in_their_own_range():
    assert not SM.is_aclip(SM.ACLIP_BASE) and SM.is_aclip(SM.aclip_mode(1)) and SM.is_aclip(SM.aclip_mode(80))
    assert not SM.is_aclip(SM.JUKE_BASE) and not SM.is_aclip(SM.SPEAK_BASE + 1)
    assert SM.aclip_of(SM.aclip_mode(66)) == 66
    assert SM.who(SM.aclip_mode(3)) == "Attract sounds"
    assert "flipper code set's item 2" in SM.what("x", SM.aclip_mode(66))
    assert SM.turn_of(SM.aclip_mode(3)) == 1
    m = SM.Modes(aclips=[(1, "a.wav"), (65, "b.wav")], aclip_rel="sound/0042")
    assert m.any
    assert [(r, mode) for r, mode, _ in m.files()] == [("sound/0042", SM.aclip_mode(1)),
                                                       ("sound/0042", SM.aclip_mode(65))]


def test_sounds_cfg_carries_the_aclip_lines():
    text = SM.cfg_text(0, 0, [], False, aclips={"request": 321, "key": bytes(range(8)),
                                   "sounds": [(1, bytes([9] * 8), 4500), (65, bytes([7] * 8), 120000)]})
    lines = [ln for ln in text.splitlines() if ln.startswith("aclip")]
    assert lines == ["aclip\t1\t321\t0001020304050607\t0909090909090909\t4500",
                     "aclip\t65\t321\t0001020304050607\t0707070707070707\t120000"]


def test_aclip_lines_come_off_the_grown_records():
    from pinball_decryptor.plugins.stern import engine
    modes = SM.Modes(aclips=[(1, "a.wav")])
    modes.aclip_plan = {"request": 77, "slot": 10}
    params = [{"idx": 10, "findkey": bytes([1] * 8)}, {"idx": 500, "grown": True, "findkey": bytes([2] * 8)},
              {"idx": 501, "findkey": bytes([3] * 8)}]
    used = [{"slot": 10, "host": 500, "mode": SM.aclip_mode(1), "frames": 44100 * 3, "rel": "r"},
            {"slot": 10, "host": 501, "mode": SM.aclip_mode(2), "frames": 44100, "rel": "r"}]   # not grown
    said = []
    out = engine._aclip_lines(params, used, modes, lambda m, *a: said.append(m))
    assert out == {"request": 77, "key": bytes([1] * 8), "sounds": [(1, bytes([2] * 8), 3000)]}
    assert any("attract item 2" in m for m in said)
    assert engine._aclip_lines(params, [], modes, said.append) is None


def _ffmpeg():
    try:
        return AI._ffmpeg()
    except AI.AttractError:
        return shutil.which("ffmpeg")


def test_sound_wavs_take_each_items_sound_out(tmp_path):
    ff = _ffmpeg()
    if not ff:
        pytest.skip("no ffmpeg")
    clip, mute, song = tmp_path / "clip.mp4", tmp_path / "mute.mp4", tmp_path / "song.wav"
    run = lambda *a: subprocess.run([ff, "-y", "-loglevel", "error", *a], check=True)   # noqa: E731
    run("-f", "lavfi", "-i", "color=c=red:s=64x48:d=3", "-f", "lavfi", "-i", "sine=f=440:d=3",
        "-shortest", "-c:v", "libx264", "-c:a", "aac", str(clip))
    run("-f", "lavfi", "-i", "color=c=blue:s=64x48:d=2", "-c:v", "libx264", str(mute))
    run("-f", "lavfi", "-i", "sine=f=220:d=8", str(song))
    project = tmp_path / "proj"
    project.mkdir()
    rec = AI.clean({"items": [
        {"kind": "clip", "file": str(clip), "sound": "own", "seconds": 0},
        {"kind": "photo", "file": str(tmp_path / "p.jpg"), "sound": str(song), "seconds": 5},
        {"kind": "clip", "file": str(mute), "sound": "own"},                     # no sound track: silent
        {"kind": "photo", "file": "x.jpg", "sound": str(tmp_path / "gone.mp3")},  # not on this PC
    ], "code": {"keys": "LLRR", "items": [{"kind": "clip", "file": str(clip), "sound": "own"}]}})
    AI.save(str(project), rec)
    said = []
    got = AI.sound_wavs(str(project), lambda m, *a: said.append(m), ffmpeg=ff)
    assert [sid for sid, _ in got] == [1, 2, AI.SOUND_SET + 1]
    for _, w in got:
        with wave.open(w) as wf:
            assert wf.getframerate() == 44100 and wf.getsampwidth() == 2
    with wave.open(got[1][1]) as wf:                 # the song is cut to the photo's 5 seconds
        assert wf.getnframes() <= 44100 * 5 + 1024
    assert any("mute.mp4 has no sound" in m for m in said)
    assert any("gone.mp3 is not on this PC" in m for m in said)
    again = AI.sound_wavs(str(project), ffmpeg=ff)   # cached: the same files
    assert again == got


# ---- the runtime -------------------------------------------------------------------------------------------------
def test_the_runtime_plays_an_items_sound_with_it():
    rt = RUNTIME.read_text(encoding="utf-8")
    assert 'if (n >= 6 && str_eq(f[0], "aclip")) {' in rt
    assert "if (acl_live && r[1] && acl_lookup(r)) return;" in rt
    assert "    acl_sound_arm();" in rt
    assert "unsigned char after, anchor, code, snd;" in rt
    assert "if (ok) acl_start(&ait_items[want], want + 1);" in rt
    assert 'acl_stop(pm_in_game() ? "a game began" : "its item ended");' in rt
    assert 'acl_stop("its length is out");' in rt
    # the attract flipper sounds stay quiet under it
    assert "while an attract item's sound plays - no sound" in rt
    # it is read before the items are armed, and the lookup comes after the definitions it uses
    assert rt.index("static void acl_sound_line(const char *ks, const char *rs, const char *cks, const char *hs, "
                    "const char *mss,\n                           const char *sids)\n{") > rt.index("static int key_hex(")


# ---- the page ----------------------------------------------------------------------------------------------------
def test_the_page_offers_a_sound_for_each_item():
    js = PAGE_JS.read_text(encoding="utf-8")
    assert 'rpc="attract.set_sound"' in js and 'rpc="attract.code_sound"' in js
    assert '"Its own sound"' in js and '"A sound file…"' in js
    from pinball_decryptor.webui.tabs import attract as tab
    it = AI.Item("clip", 0, file="nowhere.mp4", sound="own")
    assert tab._sound_of(it) == {"sound": "own", "sound_label": "its own sound", "sound_missing": False}
    it = AI.Item("photo", 0, file="p.jpg", sound=r"C:\nope\song.mp3")
    assert tab._sound_of(it)["sound_missing"] is True


class _Window:
    def last_browse_dir(self, key):
        return ""

    def remember_browse_dir(self, key, d):
        self.dir = d


def _tab(monkeypatch, rec, picked=""):
    from pinball_decryptor.webui.tabs import attract as tab
    t = tab.AttractTab.__new__(tab.AttractTab) if hasattr(tab, "AttractTab") else None
    if t is None:
        cls = [c for c in vars(tab).values() if isinstance(c, type) and hasattr(c, "_pick_sound")][0]
        t = cls.__new__(cls)
    t._rec, t.window, saved = rec, _Window(), []
    monkeypatch.setattr(t, "_save", lambda what: saved.append(what) or True, raising=False)
    monkeypatch.setattr(t, "get", lambda k: False, raising=False)
    monkeypatch.setattr(t, "_code_ok", lambda: True, raising=False)
    monkeypatch.setattr(tab.compat.filedialog, "askopenfilename", lambda **k: picked)
    return t, saved


def test_the_sound_button_sets_an_items_sound(monkeypatch):
    rec = AI.clean({"items": [{"kind": "clip", "file": "a.mp4"}, {"kind": "text", "text": "T"}],
                    "code": {"keys": "LLRR", "items": [{"kind": "clip", "file": "b.mp4", "sound": "own"}]}})
    t, saved = _tab(monkeypatch, rec, picked=r"C:\music\theme.mp3")
    assert t.set_sound(0, "own") and rec.items[0].sound == "own"
    assert not t.set_sound(1, "own") and rec.items[1].sound == ""          # a text card has no own sound
    assert t.set_sound(1, "file") and rec.items[1].sound == os.path.normpath(r"C:\music\theme.mp3")
    assert t.code_sound(0, "off") and rec.code_items[0].sound == ""
    assert not t.set_sound(9, "own")
    assert "plays theme.mp3" in saved[-2]
