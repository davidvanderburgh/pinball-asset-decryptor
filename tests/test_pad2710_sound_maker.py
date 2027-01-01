"""PAD-2710: "Make a sound" makes a described effect or piece of music for an
Audio slot, on this PC.  The program is swapped for a tiny stand-in; nothing is
downloaded."""

import array
import dataclasses
import hashlib
import io
import json
import os
import sys
import tarfile
import time
import wave
import zipfile

import pytest

from pinball_decryptor.core import checksums, payloads, sound_maker as maker
from tests.test_webui_audio import _open, _project, _sidecar, _svc, _wait
from tests.webui_harness import web_app

#: A stand-in for the program.  The model file's name says how it behaves.
PROGRAM = """
import array, json, os, sys, time, wave
a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
how = os.path.basename(a["--model"])
open(os.path.join(os.environ["TEMP"], "LICENSE.md"), "w").write("the licence")
if how == "die":
    os._exit(9)
if how == "refuse":
    print("error: no such family")
    sys.exit(1)
for i, one in enumerate(json.load(open(a["--request-sequence"]))):
    if how == "slow" and i == 1:
        time.sleep(60)
    n = int(float(one["options"]["duration_sec"]) * 8000)
    quiet = min(n, 4000)            # half a second of nothing first
    data = array.array("h", [3, 3] * quiet + [20000, -20000] * (n - quiet))
    path = os.path.join(a["--out-dir"], one["id"] + ".wav")
    with wave.open(path, "wb") as f:
        f.setnchannels(2); f.setsampwidth(2); f.setframerate(8000)
        f.writeframes(data.tobytes())
    print("[TIMING] request.%s.wall_ms 5" % one["id"])
    print("audio_out=" + path, flush=True)
    print("audio_out[audio_0]=" + path, flush=True)
"""


@pytest.fixture(autouse=True)
def own_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PAYLOAD_DIR", str(tmp_path / "cache"))


@pytest.fixture
def files(tmp_path, monkeypatch):
    """``f(how)`` gives the files of a program that behaves like that."""
    script = tmp_path / "program.py"
    script.write_text(PROGRAM, encoding="utf-8")
    real = maker._command

    def command(files, *a):
        return [sys.executable, str(script)] + [
            c for c in real(files, *a)[1:] if c not in ("--metrics", "--log")]
    monkeypatch.setattr(maker, "_command", command)
    (tmp_path / "cache").mkdir(exist_ok=True)
    os.makedirs(maker._folder(), exist_ok=True)
    return lambda how="ok": maker.Files("p", how)


def _length(path):
    with wave.open(str(path)) as f:
        return f.getnframes() / f.getframerate()


def _samples(path):
    with wave.open(str(path)) as f:
        return array.array("h", f.readframes(f.getnframes()))


# ------------------------------------------------------------------ the words
def test_only_the_processor_is_asked_for(monkeypatch):
    monkeypatch.setattr(maker.stem_split, "_threads", lambda: 6)
    cmd = maker._command(maker.Files("cli", "m.gguf"), "t.json", "out")
    assert cmd[cmd.index("--backend") + 1] == "cpu"
    assert cmd[cmd.index("--threads") + 1] == "6"
    assert "best" not in cmd and "vulkan" not in cmd


@pytest.mark.parametrize("text", ["sexy moaning", "an ORGASM", "porn music"])
def test_sexual_descriptions_are_refused(text):
    assert "Describe something else" in maker.refusal(text)


@pytest.mark.parametrize("text", [
    "cock a shotgun, then fire", "a zombie moaning", "a rooster at dawn",
    "Glockenspiel, fröhlich", "heavy breathing in a diving helmet"])
def test_other_descriptions_are_not(text):
    assert maker.refusal(text) == ""


# ------------------------------------------------------------------ the making
def test_three_takes_one_by_one(tmp_path, files):
    got, shares = [], []
    out = tmp_path / "out"
    made = maker.make('say "--backend vulkan"', 2, str(out), files(), 40,
                      on_take=lambda n, p: got.append((n, p)),
                      progress=lambda s, left: shares.append((s, left)))
    assert [p for _n, p in got] == made and [n for n, _p in got] == [0, 1, 2]
    assert all(_length(p) == 2 for p in made)
    asked = json.loads((out / "takes.json").read_text(encoding="utf-8"))
    assert [a["options"]["seed"] for a in asked] == ["40", "41", "42"]
    assert asked[0]["text"] == 'say "--backend vulkan"'
    assert all(0 <= s < 1 and left >= 0 for s, left in shares)
    assert not (out / "temp").exists()
    # the licence the model brings stays beside it, with the notice it asks for
    kept = os.path.join(maker._folder(), "licences")
    assert sorted(os.listdir(kept)) == ["LICENSE.md", "NOTICE"]
    with open(os.path.join(kept, "NOTICE"), encoding="utf-8") as f:
        assert "Powered by Stability AI" in f.read()


def test_an_effect_starts_right_away(tmp_path, files):
    """The model puts up to a second of nothing first: a sound for a shot has
    to be there with the shot."""
    made = maker.make("bang", 1, str(tmp_path / "o"), files(), 1,
                      kind=maker.EFFECT)
    for p in made:
        a = _samples(p)
        assert _length(p) == 1 and max(a[:200]) == 20000
        assert abs(a[-1]) < 700             # and no click where it was cut
    music = maker.make("song", 1, str(tmp_path / "m"), files(), 1)
    assert max(_samples(music[0])[:200]) == 3       # music is left as it is


def test_a_silent_effect_is_only_cut(tmp_path):
    p = tmp_path / "s.wav"
    with wave.open(str(p), "wb") as f:
        f.setnchannels(1), f.setsampwidth(2), f.setframerate(8000)
        f.writeframes(bytes(2 * 16000))
    maker._at_once(str(p), 1)
    assert _length(p) == 1


@pytest.mark.parametrize("how,says", [
    ("die", "short of memory"), ("refuse", "no such family")])
def test_a_failure_is_said(tmp_path, files, how, says):
    with pytest.raises(maker.MakeError, match=says):
        maker.make("x", 1, str(tmp_path / "o"), files(how), 1)


def test_stop_ends_the_program_and_keeps_what_is_done(tmp_path, files):
    got, t = [], time.monotonic()
    with pytest.raises(maker.Cancelled):
        maker.make("x", 1, str(tmp_path / "o"), files("slow"), 1,
                   on_take=lambda n, p: got.append(p),
                   cancel=lambda: bool(got))
    assert len(got) == 1 and os.path.isfile(got[0])
    assert time.monotonic() - t < 30


def test_the_time_is_said_and_learned(tmp_path, monkeypatch):
    monkeypatch.setattr(maker.stem_split, "_threads", lambda: 8)
    fast = maker.estimate(20)
    assert 45 < fast < 80                       # 43 s measured
    monkeypatch.setattr(maker.stem_split, "_threads", lambda: 2)
    assert maker.estimate(20) > 2.5 * fast
    os.makedirs(maker._folder())
    maker._learn(2.0)
    assert maker._pace() == (2.0, True)
    maker._learn(4.0)                           # a busy PC is not a slow one
    assert maker._pace() == (2.5, True)
    maker._learn(1.0)                           # and what it can do counts at once
    assert maker._pace() == (1.0, True)
    assert maker.clamp(0.01) == 0.5 and maker.clamp(999) == 120


def test_a_picked_sound_is_kept_by_its_words(tmp_path):
    src = tmp_path / "x.wav"
    src.write_bytes(b"x")
    name = lambda s: os.path.basename(maker.keep(str(src), str(tmp_path), s))  # noqa: E731
    assert name("a coin/drop!") == "a coindrop.wav"
    assert name("a coin/drop!") == "a coindrop 2.wav"
    assert name("???") == "sound.wav" and name("nul") == "nul sound.wav"
    assert os.listdir(tmp_path / checksums.MADE_SOUNDS_DIR)


def test_the_folder_is_never_game_files():
    from pinball_decryptor.core import original_match, staged_changes
    assert checksums.MADE_SOUNDS_DIR in checksums.NON_ASSET_DIRS
    assert checksums.MADE_SOUNDS_DIR in staged_changes.OWN_DIRS
    assert checksums.MADE_SOUNDS_DIR in original_match._EXTRACT_SKIP


# ---------------------------------------------------------------- the download
NAMES = ["audiocpp_cli", "audiocpp_cli.exe", "audiocpp_server", "LICENSE",
         "libggml.so.0", "ggml-cpu-x64.dll", "model_specs/stable_audio.json",
         "tools/x.json", "../out.dll", "model_specs/../../up.json"]


def _archive(path, tar):
    if tar:
        with tarfile.open(path, "w:gz") as t:
            for n in NAMES:
                m = tarfile.TarInfo("./" + n)
                m.size = 3
                t.addfile(m, io.BytesIO(b"abc"))
    else:
        with zipfile.ZipFile(path, "w") as z:
            for n in NAMES:
                z.writestr(n, b"abc")


@pytest.fixture
def pinned(tmp_path, monkeypatch):
    """The downloads, small and from this disk; which ones were fetched."""
    key, got, bodies = maker._system() or "win-x64", [], {}
    monkeypatch.setattr(maker, "_system", lambda: key)
    a = tmp_path / "program.bin"
    _archive(str(a), key != "win-x64")
    for name, body in (("program-" + key, a.read_bytes()),
                       ("effect", b"e" * 500), ("music", b"m" * 600)):
        k = "sound-maker-" + name
        p = dataclasses.replace(payloads.HOST_PAYLOADS[k], size=len(body),
                                sha256=hashlib.sha256(body).hexdigest())
        monkeypatch.setitem(payloads.HOST_PAYLOADS, k, p)
        bodies[p.key] = body

    def ensure(p, log=None, progress=None, cancel=None, **_kw):
        path = payloads.cache_path(p)
        if not (os.path.isfile(path) and payloads.verify(path, p)[0]):
            got.append(p.key.replace("sound-maker-", ""))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(bodies[p.key])
            progress(p.size, p.size)
        return path
    monkeypatch.setattr(payloads, "ensure_cached", ensure)
    monkeypatch.delenv("PAD_NO_TOOL_DOWNLOAD", raising=False)
    return key, got


def test_each_kind_is_fetched_when_it_is_first_made(pinned, tmp_path):
    key, got = pinned
    whole, seen = maker.download_size("effect"), []
    files = maker.ensure("effect", lambda d, t: seen.append((d, t)))
    assert got == ["program-" + key, "effect"] and seen[-1] == (whole, whole)
    assert maker.download_size("effect") == 0 < maker.download_size("music")
    there = {os.path.relpath(os.path.join(d, n), os.path.dirname(files.program)).replace(os.sep, "/")
             for d, _s, ns in os.walk(os.path.dirname(files.program)) for n in ns}
    assert there == {"audiocpp_cli", "audiocpp_cli.exe", "LICENSE",
                     "libggml.so.0", "ggml-cpu-x64.dll",
                     "model_specs/stable_audio.json"}
    maker.ensure("effect")
    assert len(got) == 2
    maker.ensure("music")
    assert got[2:] == ["music"]


def test_a_changed_model_is_noticed(pinned):
    path = maker.ensure("music").model
    with open(path, "wb") as f:
        f.write(b"x" * 600)
    os.utime(path, (1, 1))      # the same size, maybe in the same clock tick
    maker.ensure("music")
    assert pinned[1][-1] == "music" and pinned[1].count("music") == 2


def test_no_download_when_they_are_off(pinned, monkeypatch):
    monkeypatch.setenv("PAD_NO_TOOL_DOWNLOAD", "1")
    with pytest.raises(maker.MakeError, match="switched off"):
        maker.ensure("music")


def test_a_full_drive_is_said_first(pinned, monkeypatch):
    monkeypatch.setattr(maker.shutil, "disk_usage",
                        lambda _p: type("U", (), {"free": 1000}))
    with pytest.raises(maker.MakeError, match="free space"):
        maker.ensure("music")
    assert not pinned[1]


def test_a_computer_that_cannot_is_told(monkeypatch):
    monkeypatch.setattr(maker, "_memory", lambda: (2 * 1024 ** 3, None))
    monkeypatch.setattr(maker, "_system", lambda: "win-x64")
    assert "4 GB" in maker.problem()
    monkeypatch.setattr(maker, "_memory", lambda: (None, None))
    assert maker.problem() == ""
    monkeypatch.setattr(maker, "_system", lambda: "mac-arm64")
    monkeypatch.setattr(maker.platform, "mac_ver", lambda: ("13.2", (), ""))
    assert "macOS 13.3" in maker.problem()
    monkeypatch.setattr(maker, "_system", lambda: "linux-arm64")
    monkeypatch.setattr(maker.platform, "libc_ver", lambda: ("glibc", "2.35"))
    assert "newer Linux" in maker.problem()
    monkeypatch.setattr(maker.platform, "libc_ver", lambda: ("glibc", "2.38"))

    def no(_name):
        raise OSError
    monkeypatch.setattr(maker.ctypes, "CDLL", no)
    assert "libgomp1" in maker.problem()
    monkeypatch.setattr(maker, "_system", lambda: None)
    assert maker.problem()


def test_the_pins_are_whole():
    rows = [p for k, p in payloads.HOST_PAYLOADS.items()
            if k.startswith("sound-maker-")]
    assert len(rows) == 6 == len({p.filename for p in rows})
    for p in rows:
        assert p.resume and len(p.sha256) == 64 and p.size > 1e7
        assert "/resolve/main" not in p.url and "/latest" not in p.url


# ------------------------------------------------------------------ the window
SOUND, OTHER = "audio/idx0002.wav", "audio/idx0001 - Jackpot.wav"


@pytest.fixture
def ready(files, monkeypatch):
    """The window on a PC that has everything; ``ready.how`` is the program's
    behaviour."""
    class Now:
        how = "ok"
    monkeypatch.setattr(maker, "problem", lambda: "")
    monkeypatch.setattr(maker, "download_size", lambda _k: 0)
    monkeypatch.setattr(maker, "ensure", lambda *_a, **_k: files(Now.how))
    return Now


def _snd(w):
    return w.state("audio")["mksnd"]


def test_offered_with_every_maker_that_replaces_sounds():
    from pinball_decryptor.core import sound_search
    from pinball_decryptor.core.registry import all_manufacturers
    makers = all_manufacturers()
    assert [m.key for m in makers if maker.offered(m)] == \
        [m.key for m in makers if sound_search.offered(m)] != []


def test_its_own_length_before_the_list_is_measured(tmp_path, ready, monkeypatch):
    """PAD-2795: on a PC with no ffprobe, a row the list had not measured yet
    opened at 3 seconds."""
    from pinball_decryptor.core import audio
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, _project(tmp_path))
        monkeypatch.setattr(audio, "probe_duration", lambda _p: 0.0)
        _svc(w)._by_rel[SOUND].info = None
        assert w.call("audio.menu_action", "make_sound", SOUND)
        assert _snd(w)["own"] == 0.3 and _snd(w)["seconds"] == 0.5


@pytest.mark.parametrize("mfr,era", [("stern", "spike2"), ("jjp", None)])
def test_describe_pick_use(tmp_path, ready, mfr, era):
    folder = _project(tmp_path)
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        _open(w, folder)
        assert w.call("audio.menu_action", "make_sound", SOUND)
        d = _snd(w)
        assert d["open"] and d["state"] == "ask" and d["kind"] == "effect"
        assert d["seconds"] == 0.5 and d["at"] > 0 and d["each"] > 0
        assert not w.call("audio.ms_start", "  ", "effect", 1)
        assert "Describe" in _snd(w)["error"]
        assert not w.call("audio.ms_start", "a bell", "effect", "abc")
        assert "length" in _snd(w)["error"]
        assert not w.call("audio.ms_start", "porn", "music", 1)
        assert w.call("audio.ms_start", "a  bell", "effect", 1)
        w.call("audio.ms_close")                    # it carries on
        assert _wait(w, lambda: _snd(w)["state"] == "ask")
        assert w.chips() == {"mksnd": "done"}
        assert w.call("dock.open", "mksnd") is True and _snd(w)["open"]
        assert w.call("audio.ms_open", OTHER) and _snd(w)["name"] == \
            os.path.basename(OTHER) and not _snd(w)["takes"]
        assert w.call("audio.ms_start", "a  bell", "effect", 1)
        assert _wait(w, lambda: _snd(w)["state"] == "ask"), _snd(w)
        takes = _snd(w)["takes"]
        assert len(takes) == 3 and _snd(w)["coming"] == 0
        assert {t["text"] for t in takes} == {"a bell"}
        assert not w.call("audio.ms_use", 7)
        assert w.call("audio.ms_use", 1)
        assert not _snd(w)["open"]
        kept = os.path.join(folder, checksums.MADE_SOUNDS_DIR, "a bell.wav")
        assert os.path.isfile(kept)
        assert os.path.samefile(_svc(w)._assign[OTHER], kept)
        assert "a bell.wav" in json.dumps(_sidecar(folder))
        made = os.path.dirname(takes[0]["path"])
    assert not os.path.exists(made)                 # the others go with PAD


def test_stop_and_error(tmp_path, ready):
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, _project(tmp_path))
        w.call("audio.ms_open", SOUND)
        ready.how = "refuse"
        w.call("audio.ms_start", "a bell", "effect", 1)
        assert _wait(w, lambda: _snd(w)["state"] == "error")
        assert "no such family" in _snd(w)["error"]
        ready.how = "slow"
        assert w.call("audio.ms_start", "a bell", "music", 1)
        assert not w.call("audio.ms_start", "a gong", "music", 1)
        assert _wait(w, lambda: len(_snd(w)["takes"]) == 1)
        assert w.call("audio.ms_open", OTHER)       # the one at work
        assert _snd(w)["name"] == os.path.basename(SOUND)
        assert w.call("audio.ms_cancel")
        assert _wait(w, lambda: _snd(w)["state"] == "ask")
        assert len(_snd(w)["takes"]) == 1 and w.call("audio.ms_use", 0)


def test_a_sound_still_being_extracted_is_not_offered(tmp_path, ready, monkeypatch):
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, _project(tmp_path))
        svc = _svc(w)
        monkeypatch.setattr(svc, "_is_waiting", lambda rel: rel == SOUND)
        assert not w.call("audio.ms_open", SOUND)
        assert w.call("audio.ms_open", OTHER)


def test_closing_the_app_ends_it(tmp_path, ready):
    ready.how = "slow"
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, _project(tmp_path))
        w.call("audio.ms_open", SOUND)
        w.call("audio.ms_start", "a bell", "effect", 1)
        assert _wait(w, lambda: len(_snd(w)["takes"]) == 1)
        thread, folder = _svc(w)._ms_job["thread"], _svc(w)._ms_dir
        w.run(_svc(w).on_close)
        assert not thread.is_alive() and not os.path.exists(folder)
