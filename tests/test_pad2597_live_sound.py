"""PAD-2597: a mode's changed sound goes into the game Try it is running, and a rebuilt set reaches the
emulator as the bytes that changed."""
import os
import struct
import subprocess
import sys
import time
import wave
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")

from pinball_decryptor.plugins.stern import live_sounds as LS
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import mode_tryit as MT
from pinball_decryptor.plugins.stern import mode_write as MW

RIG = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu"
needs_linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc and runs the rig's bash")


def _wav(path, seconds, hz=440, rate=44100):
    t = np.arange(int(seconds * rate)) / rate
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((9000 * np.sin(2 * np.pi * hz * t)).astype("<i2").tobytes())
    return str(path)


# ---- what the build keeps ------------------------------------------------------------------------
ROW = {"idx": 7, "body_off": 100, "length": 44100, "chan": 1, "scale": 4, "grown": True}


def _set_with(tmp_path, body, at=100):
    game = tmp_path / "set" / "godzilla_pro"
    game.mkdir(parents=True, exist_ok=True)
    (game / "game").write_bytes(b"ELF")
    (game / "image.bin").write_bytes(b"\1" * at + body + b"\2" * 50)
    return str(tmp_path / "set")


def _keep(set_dir, used, bodies, rows=(ROW,), refs=None):
    with LS.recording(set_dir):
        return LS.keep(list(rows), [dict(ROW, grown=False)], used, refs or {}, {}, (), bodies)


def test_the_build_keeps_a_sound_and_load_checks_it_against_the_bank(tmp_path):
    body = bytes(range(200)) * 4
    set_dir = _set_with(tmp_path, body)
    wav = _wav(tmp_path / "go.wav", 0.5)
    used = [{"slug": "m", "key": "sound_start", "name": "M", "wav": wav, "idx": 7, "ms": 500}]
    assert not LS.keep([ROW], [], used, {}, {}, (), {100: body})          # not a Try it build
    assert _keep(set_dir, used, {100: body})
    s, = LS.load(set_dir)["sounds"]
    assert (s["slug"], s["key"], s["ms"], s["stamp"]) == ("m", "sound_start", 500, LS.stamp(wav))
    r, = s["records"]
    assert (r["off"], r["size"], r["row"]["idx"]) == (100, len(body), 7)
    _set_with(tmp_path, body[:-1] + b"!")                                 # another bank: not this record's
    assert LS.load(set_dir) is None


@pytest.mark.parametrize("at", (98, 96))                 # both are met on real cards
def test_a_codec_that_starts_early_is_kept_where_it_was_written(tmp_path, at):
    body = bytes(range(200)) * 4
    set_dir = _set_with(tmp_path, body, at=at)
    wav = _wav(tmp_path / "go.wav", 0.5)
    assert _keep(set_dir, [{"slug": "m", "key": "music", "wav": wav, "idx": 7, "music": True}], {at: body})
    assert LS.load(set_dir)["sounds"][0]["records"][0]["off"] == at


def test_a_sound_in_a_bank_of_its_own_is_noticed_and_refused_in_words(tmp_path):
    set_dir = _set_with(tmp_path, b"x" * 800)
    wav = _wav(tmp_path / "go.wav", 0.5)
    assert _keep(set_dir, [{"slug": "m", "key": "music", "wav": wav, "idx": 7, "bank": 0}], {})
    rec = LS.load(set_dir)
    with pytest.raises(LS.LiveSoundError, match="bank of its own"):
        LS.encode(rec, rec["sounds"][0], wav, set_dir)


def test_a_longer_call_is_refused_and_music_is_cut_to_the_loop(tmp_path):
    call = {"music": False}
    wav = _wav(tmp_path / "go.wav", 1.0)
    assert LS._fitted(call, wav, 44100, str(tmp_path / "o.wav"), np) == wav
    with pytest.raises(LS.TooLong, match=r"go\.wav is longer .*1\.0 s, the game has room for 0\.9 s"):
        LS._fitted(call, wav, 39690, str(tmp_path / "o.wav"), np)
    for room in (30000, 100000):                                         # cut, and repeated
        got = LS._fitted({"music": True}, wav, room, str(tmp_path / "o.wav"), np)
        with wave.open(got, "rb") as w:
            assert w.getnframes() == room
            a = np.frombuffer(w.readframes(room), "<i2").astype(int)
        step = 9000 * 2 * np.pi * 440 / 44100
        assert abs(a[0] - a[-1]) < 1.5 * step                            # no click where it goes round


def test_a_push_names_the_swaps_and_the_beds_the_build_named():
    """The mode file pushed after an edit used to leave them out, and the mode fell back to the game's calls."""
    used = [{"slug": "m", "key": "sound_start", "request": 5, "ms": 480, "stock_key": "aa", "our_key": "bb"},
            {"slug": "m", "key": "music", "request": 6, "sid": 77, "music": True}]
    got = MW.own_sounds_by_slug(used)["m"]
    assert (got["requests"], got["ms"] or None) == MW.own_cfg_args(None, "m", None, used)
    assert got["requests"]["swaps"] == [(5, "aa", "bb")] and got["requests"]["music_sid"] == 77


def test_which_sound_changes_wait_for_the_next_try_it():
    spec = MP.ModeSpec(name="M", sound_start="a.wav")
    was = MT.sound_signature(spec)
    spec.sound_shot_every = 3
    assert not MT.sounds_waiting(was, spec, ())
    spec.sound_start = "b.wav"
    assert not MT.sounds_waiting(was, spec, {"sound_start"})
    assert MT.sounds_waiting(was, spec, ())                              # the run cannot take it
    spec.end_sound = "e.wav"
    assert MT.sounds_waiting(was, spec, {"sound_start", "sound_end"})    # added


# ---- the rig's half ------------------------------------------------------------------------------
GAME = r'''
import ctypes, mmap, sys
libc = ctypes.CDLL(None); libc.prctl(0x59616d61, ctypes.c_ulong(-1 & (2**64 - 1)), 0, 0, 0)
f = open(sys.argv[1], "rb"); m = mmap.mmap(f.fileno(), 0, prot=mmap.PROT_READ)
off, played = int(sys.argv[2]), int(sys.argv[3])
kept = []
for at in range(off, off + played, 44800):
    heap = mmap.mmap(-1, 1 << 17, flags=mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS); heap[60:64] = (44809).to_bytes(4, "little")
    n = min(44800, off + played - at); heap[64:64 + n] = m[at:at + n]; heap[64 + n:64 + n + 9] = b"NEXT DATA"
    kept.append((heap, n))
print("up", flush=True)
for line in sys.stdin:
    now = m[off:off + played]
    print(int(b"".join(h[64:64 + n] for h, n in kept) == now), int(all(h[64 + n:73 + n] == b"NEXT DATA" for h, n in kept)), flush=True)
'''


def _rig(tmp_path, sound):
    home = tmp_path / "home"
    src = tmp_path / "set"
    for d in (home, src / "gz"):
        d.mkdir(parents=True, exist_ok=True)
    (src / "overrides.json").write_text("{}")
    (src / "gz" / "image.bin").write_bytes(os.urandom(3000) + sound + os.urandom(500))
    env = dict(os.environ, HOME=str(home), PAD_HOME=str(home))
    env.pop("PAD_SLOT", None)
    return home, src, env


def _overrides(src, env):
    p = subprocess.run(["bash", str(RIG / "overrides.sh"), str(src)], env=env, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return Path(p.stdout.strip().splitlines()[-1]), p.stderr


def _silence(n):
    """Packed silence as the rig has it: the same 35,280 bytes over and over."""
    one = np.random.default_rng(1).integers(0, 256, 35280, np.uint8).tobytes()
    return (one * (n // 35280 + 1))[:n]


@needs_linux
def test_a_running_game_plays_the_new_sound_and_the_next_start_the_sets_own(tmp_path):
    played = 3 * 44800 + 9000
    old = os.urandom(50000) + _silence(played - 50000) + b"tail" * 200    # its last blocks are silent
    new = os.urandom(played) + b"TAIL" * 200
    home, src, env = _rig(tmp_path, old)
    stage, _err = _overrides(src, env)
    bank = stage / "gz" / "image.bin"
    inode = bank.stat().st_ino
    (tmp_path / "new.body").write_bytes(new)
    game = subprocess.Popen([sys.executable, "-c", GAME, str(bank), "3000", str(played)],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert game.stdout.readline() == "up\n"
        cmd = ["bash", str(RIG / "livesound.sh"), "/gz/image.bin", "3000", "0", str(played), str(tmp_path / "new.body")]
        p = subprocess.run(cmd, env=env, capture_output=True, text=True)
        if p.returncode == 5 and "ermi" in p.stderr:
            pytest.skip("this machine lets no process write another's memory")
        assert p.returncode == 0, p.stderr
        assert "(4 of 4 block(s) were in its memory" in p.stdout
        game.stdin.write("?\n")
        game.stdin.flush()
        assert game.stdout.readline() == "1 1\n"                         # every kept block, nothing past them
    finally:
        game.kill()
        game.wait()
    assert bank.stat().st_ino == inode and bank.read_bytes()[3000:3000 + len(new)] == new
    assert (home / "override.live").read_text() == "range 3000 %d gz/image.bin\n" % len(new)
    _overrides(src, env)
    assert bank.read_bytes() == (src / "gz" / "image.bin").read_bytes()
    assert not (home / "override.live").exists()


@needs_linux
def test_nothing_is_written_when_no_game_has_the_bank(tmp_path):
    home, src, env = _rig(tmp_path, b"s" * 2000)
    body = tmp_path / "b"
    body.write_bytes(b"n" * 2000)
    cmd = ["bash", str(RIG / "livesound.sh"), "gz/image.bin", "3000", "0", "1200", str(body)]
    out = subprocess.run(cmd, env=env, capture_output=True, text=True)            # nothing staged
    assert out.returncode == 3 and "no running game has" in out.stderr            # what the app waits on
    stage, _err = _overrides(src, env)
    out = subprocess.run(cmd, env=env, capture_output=True, text=True)            # staged, not running
    assert out.returncode == 3 and "no running game has" in out.stderr
    assert (stage / "gz" / "image.bin").read_bytes() == (src / "gz" / "image.bin").read_bytes()
    assert subprocess.run(cmd[:-1], env=env, capture_output=True).returncode == 2


@needs_linux
def test_a_bank_that_changed_length_is_staged_as_its_changes(tmp_path):
    home, src, env = _rig(tmp_path, b"s" * 9000)
    delta = src / "overrides.delta"
    delta.write_text("generation one\nparent -\n")
    stage, _err = _overrides(src, env)
    bank = src / "gz" / "image.bin"
    data = bytearray(bank.read_bytes())
    for size in (len(data) + 700, len(data) - 900):
        was = delta.read_text().split()[1]
        data = (data + b"L" * 700)[:size]
        data[10:14] = struct.pack("<I", size)
        bank.write_bytes(bytes(data))
        delta.write_text("generation g%d\nparent %s\nsize %d gz/image.bin\nrange 10 4 gz/image.bin\n"
                         "range %d %d gz/image.bin\n" % (size, was, size, max(0, size - 700), 700))
        _s, err = _overrides(src, env)
        assert "changes only" in err
        assert (stage / "gz" / "image.bin").read_bytes() == bytes(data)


# ---- the Modes tab: a WAV that changed goes into the running game --------------------------------
@pytest.fixture
def live_tab(tmp_path, monkeypatch, preview_modes_on):
    """A run of one mode with a start sound of its own, 480 ms long in the game."""
    from pinball_decryptor.webui import modes_tryit as TI
    from tests import test_app_run_logic_modes as T
    from tests.test_stern_mode_tryit import _writes_builder
    from tests.webui_harness import web_app

    project = tmp_path / "proj"
    project.mkdir()
    slug, spec = MP.new_mode(str(project), "QUIET", MP.ModeSpec(name="QUIET", screen=False, clip="none"))
    wav = Path(MP.mode_folder(str(project), slug)) / "go.wav"
    _wav(wav, 0.48)
    spec.sound_start = "go.wav"
    MP.save(str(project), slug, spec)
    sound = {"slug": slug, "key": "sound_start", "name": "QUIET", "music": False, "wav": str(wav), "ms": 480,
             "stamp": LS.stamp(wav), "records": [{}]}
    encoded = []

    def encode(rec, s, path, set_dir, log=None, most_ms=0):
        encoded.append((path, most_ms))
        if _ms(path) > 480:
            raise LS.TooLong("go.wav is longer than the sound in the running game "
                             "(1.0 s, the game has room for 0.5 s)")
        return "/godzilla_pro/image.bin", [(4096, 4, 800, b"packed")]

    monkeypatch.setattr(LS, "load", lambda set_dir: {"sounds": [sound], "warm": []})
    monkeypatch.setattr(LS, "encode", encode)
    monkeypatch.setattr(TI, "SOUND_RETRY_S", 0.01)
    with web_app(tmp_path, mfr="stern") as w:
        T._project(w, project)
        T._no_wsl(monkeypatch)
        svc = T._svc(w)
        ran, handed, running = [], [], [False]
        T._fake_rig(svc, ran)
        T._tryit_ready(svc, tmp_path, handed)
        svc._running_fn = lambda: running[0]
        monkeypatch.setattr(MT, "card_title", lambda card: ("godzilla_pro", "1.15.0", 2))
        _writes_builder(monkeypatch, [], own_sounds={slug: {"requests": {"sound_start": 1251},
                                                            "ms": {"sound_start": 480}}})
        card = tmp_path / "card.raw"
        card.write_bytes(b"\0" * 32)
        assert w.run(svc.on_try) is True
        assert handed[0](str(card)) == svc.tryit_env()
        w.drain()
        running[0] = True
        try:
            yield type("Tab", (), dict(w=w, svc=svc, ran=ran, wav=wav, encoded=encoded, T=T, handed=handed,
                                       stage=MT.stage_dir(svc._tryit_base), project=str(project), slug=slug))
        finally:
            running[0] = False


def _ms(path):
    from pinball_decryptor.plugins.stern import mode_sounds as MS
    return MS.sound_ms(path)


def _ticks(tab, cond):
    def tick():
        tab.w.run(tab.svc._tryit_tick)
        return cond()
    return tab.T._wait(tab.w, tick)


def _pushes(tab):
    return [c for c in tab.ran if c[1] == "livesound.sh"]


def test_a_replaced_wav_goes_into_the_running_game(live_tab):
    tab = live_tab
    for _ in range(4):
        tab.w.run(tab.svc._tryit_tick)
    os.utime(tab.wav)                                     # another date, the same sound
    for _ in range(4):
        tab.w.run(tab.svc._tryit_tick)
    assert not tab.encoded and not _pushes(tab)
    _wav(tab.wav, 0.3, hz=900)
    assert _ticks(tab, lambda: "QUIET: the new start sound is in the running game." in tab.T._line(tab.w)), \
        tab.T._line(tab.w)
    c, = _pushes(tab)
    assert c[:6] == ["RIG", "livesound.sh", "/godzilla_pro/image.bin", "4096", "4", "800"]
    assert Path(tab.stage, "push", "sound0.bin").read_bytes() == b"packed"
    # the mode file says when the call ends: the game is told the new length
    assert "sound_start    1251 300" in Path(tab.stage, "push", "mode.cfg").read_text(encoding="utf-8")
    for _ in range(4):
        tab.w.run(tab.svc._tryit_tick)
    assert len(_pushes(tab)) == 1                         # once


def test_a_wav_longer_than_the_games_says_to_press_try_it(live_tab):
    tab = live_tab
    _wav(tab.wav, 1.0)
    assert _ticks(tab, lambda: "Stop the run and press Try it to hear it." in tab.T._line(tab.w))
    assert "the game has room for 0.5 s" in tab.T._line(tab.w) and not _pushes(tab)


def test_a_sound_saved_while_the_game_starts_waits_for_it(live_tab):
    tab, tries = live_tab, []

    def run(cmd, **kw):
        tab.ran.append(cmd)
        if cmd[1] == "livesound.sh":
            tries.append(cmd)
            if len(tries) < 3:
                return subprocess.CompletedProcess(cmd, 3, "", "[live] no running game has /x open")
        return tab.T._ok()

    tab.svc._run_fn = run
    _wav(tab.wav, 0.3)
    assert _ticks(tab, lambda: "is in the running game." in tab.T._line(tab.w)), tab.T._line(tab.w)
    assert len(tries) == 3


def test_a_push_the_game_refuses_is_said(live_tab):
    tab = live_tab
    tab.svc._run_fn = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 4, "", "[live] no space")
    _wav(tab.wav, 0.3)
    assert _ticks(tab, lambda: "could not be put in the running game ([live] no space)" in tab.T._line(tab.w))


def test_another_file_picked_for_the_sound_goes_in_too(live_tab):
    tab = live_tab
    _wav(tab.wav.with_name("other.wav"), 0.4, hz=700)
    spec = tab.w.run(tab.svc.collect)
    spec.sound_start = "other.wav"
    MP.save(tab.project, tab.slug, spec)
    tab.w.run(tab.svc._tryit_saved, tab.project, tab.slug, spec)
    assert _ticks(tab, lambda: "the new start sound is in the running game." in tab.T._line(tab.w))
    assert tab.encoded[0][0].endswith("other.wav")


def test_try_it_pressed_while_the_game_runs_puts_the_changed_sound_in(live_tab):
    tab = live_tab
    tab.svc._emulate_state = lambda: {"up": True}
    assert _ticks(tab, lambda: tab.svc._tryit["state"] == "live")
    assert tab.w.run(tab.svc.on_try) is False
    assert _ticks(tab, lambda: "the emulator is already running" in tab.T._line(tab.w))
    _wav(tab.wav, 0.3)
    assert tab.w.run(tab.svc.on_try) is False and len(tab.handed) == 1
    assert _ticks(tab, lambda: "the new start sound is in the running game." in tab.T._line(tab.w))


# ---- the set and the rig take only the part of a bank that changed --------------------------------
def test_only_the_changed_part_of_a_grown_bank_is_written(tmp_path):
    from pinball_decryptor.plugins.stern import engine as E
    src, dst = tmp_path / "src", tmp_path / "dst"
    old = bytearray(os.urandom(6 << 20))
    dst.write_bytes(old)
    assert E._bytes_moved(str(src), str(dst)) is None                     # nothing to read
    src.write_bytes(old)
    assert E._bytes_moved(str(src), str(dst)) == []
    new = bytearray(old)
    new[70000:70004] = b"abcd"
    new += b"tail" * 5000
    src.write_bytes(new)
    moved = E._bytes_moved(str(src), str(dst))
    assert moved == [(65536, 65536), (6 << 20, 20000)]
    E._write_moved(str(src), str(dst), moved)
    assert dst.read_bytes() == new
    src.write_bytes(new[:-30000])                                         # shorter, else the same
    moved = E._bytes_moved(str(src), str(dst))
    assert moved == [(len(new) - 30000, 0)]
    E._write_moved(str(src), str(dst), moved)
    assert dst.read_bytes() == new[:-30000]
    lines = E._write_override_delta(str(tmp_path), "g2", "g1", [("/t/image.bin", moved), ("/t/game", None)],
                                    [], {"/t/image.bin": len(new) - 30000})
    assert lines[-2:] == ["size %d t/image.bin" % (len(new) - 30000), "whole t/game"]
    src.write_bytes(os.urandom(6 << 20))                                  # another bank
    assert E._bytes_moved(str(src), str(dst)) is None
