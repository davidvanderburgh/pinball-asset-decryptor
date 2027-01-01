"""PAD-2286: Split vocals and music.  A stand-in model (a quarter of the song
is "the vocals") runs through the real helper process, files and window."""
import io
import json
import os
import subprocess
import sys
import tarfile
import threading
import time
import wave
import zipfile

import pytest

from pinball_decryptor.core import checksums, payloads, stem_split
from tests.test_webui_audio import AUDIO_MFRS, _open, _project, _sidecar, _svc
from tests.test_webui_audio import _wait as _wait_audio
from tests.webui_harness import web_app

np = pytest.importorskip("numpy")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REL = "audio/idx0001 - Jackpot.wav"

#: The helper with the model (and, but for "ffmpeg", the decoder) swapped.
#: The "library" argument says how it behaves.
HELPER = """
import sys, time, wave
sys.path.insert(0, %r)
import numpy as np
from pinball_decryptor.core import stem_split as s
how = sys.argv[1]
class Ort:
    def __init__(self, *a):
        if how == "refuse":
            raise RuntimeError("no such model")
    def vocals(self, chunk):
        if how == "die":
            sys.stderr.write("killed by the test\\n"); sys.stderr.flush()
            s.os._exit(9)
        if how == "slow":
            time.sleep(60)
        return chunk * (0 if how == "silent" else 0.25)
def decode(src, dest):
    with wave.open(src) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, w.getnchannels())
    x = np.repeat(x, 2, 1)[:, :2] / 32767.0
    x.astype("<f4").tofile(dest)
s._Ort = Ort
if how != "ffmpeg":
    s._decode = decode
print("a library chatting on stdout", flush=True)
s.worker_main(sys.argv[1:])
""" % ROOT


@pytest.fixture
def helper(tmp_path, monkeypatch):
    script = tmp_path / "helper.py"
    script.write_text(HELPER, encoding="utf-8")
    monkeypatch.setattr(stem_split, "_worker_command",
                        lambda: ([sys.executable, str(script)], None))
    return [sys.executable, str(script)]


def _song(path, seconds, channels=2):
    n = int(seconds * stem_split.RATE)
    rng = np.random.default_rng(3)
    x = (rng.uniform(-0.6, 0.6, (n, channels)) * 32767).astype("<i2")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(stem_split.RATE)
        w.writeframes(x.tobytes())
    return x


def _read(path):
    with wave.open(path) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (2, 2, 44100)
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, 2)


# ------------------------------------------------------------------- the maths
@pytest.mark.parametrize("n", [1, 7, 99, 100, 101, 175, 176, 250, 1000, 1003])
def test_the_joined_segments_give_the_song_back(n):
    song = np.random.default_rng(n).uniform(-1, 1, (n, 2)).astype(np.float32)
    got, seen = np.zeros_like(song), []

    def emit(at, part):
        got[at:at + len(part)] = part
        seen.append((at, len(part)))
    stem_split.separate(lambda c: c, song, emit, size=100, overlap=25)
    assert np.allclose(got, song, atol=1e-6)
    assert seen[0][0] == 0 and sum(k for _a, k in seen) == n    # in order, each sample once
    assert all(a + k == b for (a, k), (b, _k) in zip(seen, seen[1:]))


def test_the_two_parts_add_up_to_the_song():
    song = np.random.default_rng(1).uniform(-0.9, 0.9, (5000, 2))
    voc, inst = stem_split.to_parts(song, song * 0.4 + 0.01)
    want = np.rint(song * 32767)
    assert (voc.astype(int) + inst == want).all()
    loud, _ = stem_split.to_parts(np.ones((4, 2)) * 1.5, np.ones((4, 2)) * 3)
    assert (loud == 32767).all()                                # clipped, not wrapped round


# ------------------------------------------------------------- the helper, files
@pytest.mark.parametrize("seconds,channels", [(0.1, 2), (1, 1), (20, 2)])
def test_a_split_saves_both_parts(tmp_path, helper, seconds, channels):
    src = str(tmp_path / "in" / "My song.wav")
    x = _song(src, seconds, channels)
    proj, at = str(tmp_path / "proj"), []
    os.makedirs(proj)
    got = stem_split.split(src, proj, "ok", "model", at.append)
    mix = np.repeat(x, 2, 1)[:, :2].astype(int)
    voc, inst = _read(got["vocals"]), _read(got["instrumental"])
    assert len(voc) == len(inst) == len(x)
    assert np.abs(voc.astype(int) + inst - mix).max() <= 1
    assert np.abs(voc - mix * 0.25).max() <= 2
    assert at == sorted(at) and at[-1] == 1.0
    folder = os.path.join(proj, "Split songs")
    assert sorted(os.listdir(folder)) == sorted(
        [stem_split.INDEX, "My song (vocals).wav", "My song (instrumental).wav"])
    assert os.path.basename(got["vocals"]) == "My song (vocals).wav"
    assert got["quiet"] is False
    # found again, from the song and from either part; not once the song changed
    for f in (src, got["vocals"], got["instrumental"]):
        assert stem_split.find_parts(proj, f) == got
    _song(src, seconds + 0.5, channels)
    assert stem_split.find_parts(proj, src) is None
    again = stem_split.split(src, proj, "ok", "model")
    assert os.path.basename(again["vocals"]) == "My song 2 (vocals).wav"
    assert os.path.isfile(got["vocals"])


def test_a_song_without_singing_is_called_quiet(tmp_path, helper):
    src = str(tmp_path / "in" / "s.wav")
    _song(src, 0.5)
    assert stem_split.split(src, str(tmp_path), "silent", "m")["quiet"] is True


def test_any_file_ffmpeg_reads_can_be_split(tmp_path, helper):
    from pinball_decryptor.core.audio import find_ffmpeg
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        pytest.skip("no ffmpeg here")
    wav, ogg = str(tmp_path / "in" / "s.wav"), str(tmp_path / "in" / "s.flac")
    x = _song(wav, 1)
    subprocess.run([ffmpeg, "-v", "error", "-i", wav, ogg], check=True)
    got = stem_split.split(ogg, str(tmp_path), "ffmpeg", "m")
    assert np.abs(_read(got["vocals"]).astype(int) + _read(got["instrumental"]) - x).max() <= 1
    text = tmp_path / "in" / "notes.txt"
    text.write_text("no sound in here")
    with pytest.raises(stem_split.SplitError, match="no sound"):
        stem_split.split(str(text), str(tmp_path), "ffmpeg", "m")


@pytest.mark.parametrize("how,says", [("refuse", "no such model"),
                                      ("die", r"exit 9.*killed by the test")])
def test_a_failed_split_leaves_nothing(tmp_path, helper, how, says):
    src, proj = str(tmp_path / "in" / "s.wav"), str(tmp_path / "proj")
    _song(src, 0.5)
    os.makedirs(proj)
    with pytest.raises(stem_split.SplitError, match=says):
        stem_split.split(src, proj, how, "m")
    assert os.listdir(proj) == []


def test_stop_is_quick_and_leaves_nothing(tmp_path, helper):
    src, proj = str(tmp_path / "in" / "s.wav"), str(tmp_path / "proj")
    _song(src, 0.5)
    os.makedirs(proj)
    started, stop = threading.Event(), threading.Event()
    asked = []

    def _at(_f):
        started.set()

    def _stop():
        if started.is_set() and not asked:
            asked.append(time.time())
            stop.set()
        return stop.is_set()
    with pytest.raises(stem_split.Cancelled):
        stem_split.split(src, proj, "slow", "m", _at, _stop)
    assert asked and time.time() - asked[0] < 5
    assert os.listdir(proj) == []


def test_the_helper_goes_when_the_app_does(tmp_path, helper):
    src = str(tmp_path / "in" / "s.wav")
    _song(src, 0.5)
    proc = subprocess.Popen(helper + ["slow", "m", src, str(tmp_path)],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        assert b"chatting" in proc.stdout.readline()
        assert json.loads(proc.stdout.readline()) == {"at": 0}
        proc.stdin.close()                      # what the app's end does
        assert proc.wait(timeout=10) == 3
    finally:
        proc.kill()
        proc.stdout.close()


# ---------------------------------------------------------------- the download
def test_every_platform_has_its_pinned_library():
    model = payloads.HOST_PAYLOADS[stem_split.MODEL_KEY]
    assert model.size > 100e6
    for key, (member, size, sha) in stem_split.LIBRARIES.items():
        p = payloads.HOST_PAYLOADS["onnxruntime-" + key]
        assert p.url.startswith("https://") and p.url.endswith(p.filename)
        assert len(p.sha256) == len(sha) == 64 and size > p.size
        assert member.endswith((".dll", ".dylib")) or ".so" in member


@pytest.mark.parametrize("plat,machine,key", [
    ("win32", "AMD64", "win-x64"), ("win32", "ARM64", "win-x64"),
    ("linux", "x86_64", "linux-x64"), ("linux", "aarch64", "linux-arm64"),
    ("darwin", "arm64", "mac-arm64"), ("darwin", "x86_64", "mac-x64"),
    ("linux", "riscv64", None)])
def test_the_library_for_this_computer(monkeypatch, plat, machine, key):
    monkeypatch.setattr(stem_split.sys, "platform", plat)
    monkeypatch.setattr(stem_split.platform, "machine", lambda: machine)
    assert stem_split.platform_key() == key
    if key is None:
        assert "kind of computer" in stem_split.problem()


def test_an_old_mac_is_told(monkeypatch):
    monkeypatch.setattr(stem_split, "platform_key", lambda: "mac-arm64")
    monkeypatch.setattr(stem_split.platform, "mac_ver", lambda: ("12.7", ("", "", ""), ""))
    assert "macOS 13.4" in stem_split.problem()


@pytest.fixture
def small(tmp_path, monkeypatch):
    """Tiny stand-ins for both downloads, one archive of each kind."""
    import dataclasses
    import hashlib
    monkeypatch.setenv("PAD_PAYLOAD_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("PAD_NO_TOOL_DOWNLOAD", raising=False)
    lib, model = b"library" * 999, b"model" * 99999
    sha = lambda b: hashlib.sha256(b).hexdigest()       # noqa: E731
    whl, tgz = io.BytesIO(), io.BytesIO()
    with zipfile.ZipFile(whl, "w") as z:
        z.writestr("a/lib.dll", lib)
    with tarfile.open(fileobj=tgz, mode="w:gz") as t:
        info = tarfile.TarInfo("./a/lib.so.1")
        info.size = len(lib)
        t.addfile(info, io.BytesIO(lib))
    served = {}

    def _pin(key, filename, body):
        p = dataclasses.replace(payloads.HOST_PAYLOADS[key], filename=filename, size=len(body),
                                sha256=sha(body), url="https://example.invalid/" + filename)
        monkeypatch.setitem(payloads.HOST_PAYLOADS, key, p)
        served[p.url] = body
    _pin(stem_split.MODEL_KEY, "model.onnx", model)
    _pin("onnxruntime-win-x64", "x.whl", whl.getvalue())
    _pin("onnxruntime-linux-x64", "x.tgz", tgz.getvalue())
    monkeypatch.setitem(stem_split.LIBRARIES, "win-x64", ("a/lib.dll", len(lib), sha(lib)))
    monkeypatch.setitem(stem_split.LIBRARIES, "linux-x64", ("./a/lib.so.1", len(lib), sha(lib)))
    asked = []
    real = payloads.ensure_cached

    def _open_url(req, *_a, **_k):
        url = getattr(req, "full_url", req)
        asked.append(url)
        r = io.BytesIO(served[url])
        r.headers = {"Content-Length": str(len(served[url]))}
        r.status = 200
        return r
    monkeypatch.setattr(payloads, "ensure_cached",
                        lambda p, **kw: real(p, opener=_open_url, **kw))
    return asked


@pytest.mark.parametrize("key", ["win-x64", "linux-x64"])
def test_the_first_use_downloads_once(small, monkeypatch, key):
    monkeypatch.setattr(stem_split, "platform_key", lambda: key)
    want = stem_split.download_size()
    assert want == sum(payloads.HOST_PAYLOADS[k].size
                       for k in (stem_split.MODEL_KEY, "onnxruntime-" + key))
    seen = []
    lib, model = stem_split.ensure(lambda d, t: seen.append((d, t)))
    assert open(lib, "rb").read() == b"library" * 999
    assert open(model, "rb").read() == b"model" * 99999
    assert seen[-1] == (want, want) and seen == sorted(seen)
    assert len(small) == 2 and stem_split.download_size() == 0
    assert stem_split.ensure() == (lib, model) and len(small) == 2
    with open(lib, "r+b") as f:                 # damaged on disk: fetched again
        f.write(b"X")
    assert stem_split.ensure()[0] == lib and len(small) == 3
    assert open(lib, "rb").read() == b"library" * 999


def test_a_stopped_download_leaves_nothing(small, monkeypatch):
    monkeypatch.setattr(stem_split, "platform_key", lambda: "win-x64")
    with pytest.raises(stem_split.Cancelled):
        stem_split.ensure(cancel=lambda: True)
    left = [f for _r, _d, fs in os.walk(payloads.cache_root()) for f in fs]
    assert not [f for f in left if "model" in f or "whl" in f]


def test_downloads_switched_off_is_said(small, monkeypatch):
    monkeypatch.setattr(stem_split, "platform_key", lambda: "win-x64")
    monkeypatch.setenv("PAD_NO_TOOL_DOWNLOAD", "1")
    with pytest.raises(stem_split.SplitError, match="switched off"):
        stem_split.ensure()
    assert small == []


# ------------------------------------------------- the folder is the user's own
def test_the_parts_are_never_game_files(tmp_path):
    from pinball_decryptor.plugins.bof import pipeline as bof
    from pinball_decryptor.plugins.stern import engine
    folder = _project(tmp_path)
    keep = checksums.read_checksums(folder)
    parts = os.path.join(folder, stem_split.SPLIT_SONGS_DIR)
    # a part keeps its song's name, and a stock music bank's name means something
    _song(os.path.join(parts, "music_cat05_0001 (vocals).wav"), 0.1)
    assert engine._changed_music_banks(
        folder, {"audio/music_cat05_0001.wav": "0" * 32}) == []
    bof._generate_checksums(folder, None, None)
    assert set(checksums.read_checksums(folder)) == set(keep)
    checksums.generate_checksums(folder)
    assert set(checksums.read_checksums(folder)) == set(keep)


# ------------------------------------------------------------------ the window
@pytest.fixture
def ready(helper, monkeypatch):
    """Nothing to download, and this PC can do it."""
    how = {"lib": "ok"}
    monkeypatch.setattr(stem_split, "problem", lambda: "")
    monkeypatch.setattr(stem_split, "download_size", lambda: 0)
    monkeypatch.setattr(stem_split, "ensure", lambda *a, **k: (how["lib"], "model"))
    return how


def _wait(w, pred, timeout=90.0):
    """Long enough for a helper to start on a busy machine; ends as soon as it is done."""
    return _wait_audio(w, pred, timeout)


def _split(w):
    return w.state("audio").get("split") or {}


def _start(w, rel=REL):
    w.call("audio.menu_action", "split", rel, [rel])
    assert _split(w)["open"] and _split(w)["state"] == "ask"
    assert w.call("audio.split_start") is True


@pytest.mark.parametrize("mfr,era", AUDIO_MFRS)
def test_split_and_use_on_every_maker(tmp_path, ready, mfr, era):
    folder = _project(tmp_path)
    mine = str(tmp_path / "in" / "My song.wav")
    _song(mine, 1)
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        _open(w, folder)
        rels = {r["rel"] for r in w.state("audio")["rows"]} if "rel" in w.state("audio")["rows"][0] else None
        n = len(w.state("audio")["rows"])
        w.run(lambda: _svc(w)._assign_file(REL, mine))
        items = {i.get("label"): i for i in w.call("audio.menu", REL, [REL])}
        assert not items["Split vocals and music…"].get("disabled")
        _start(w)
        assert _wait(w, lambda: _split(w)["state"] == "done"), _split(w)
        s = _split(w)
        assert s["name"] == "My song.wav" and s["used"] == ""
        assert os.path.samefile(_sidecar(folder)["audio"][REL], mine)       # not until asked
        assert w.call("audio.split_use", "instrumental") is True
        assert _split(w)["used"] == "instrumental"
        assert _sidecar(folder)["audio"][REL] == s["parts"]["instrumental"]
        assert w.call("audio.split_use", "drums") is False
        # the row's replacement is now a part: the window offers its other half at once
        w.call("audio.split_close")
        assert _split(w)["open"] is False
        w.call("audio.menu_action", "split", REL, [REL])
        assert _split(w)["state"] == "done" and _split(w)["used"] == "instrumental"
        w.call("audio.split_use", "vocals")
        assert _sidecar(folder)["audio"][REL] == s["parts"]["vocals"]
        w.call("audio.split_close")
        # the parts are not sounds of the game
        w.call("audio.scan")
        assert _wait(w, lambda: not w.state("audio")["scanning"] and w.state("audio")["rows"])
        rows = w.state("audio")["rows"]
        assert len(rows) == n and "Split songs" not in json.dumps(rows).replace(
            "Split songs" + os.sep, "").replace(json.dumps(os.sep)[1:-1], os.sep)
        assert rels is None or {r["rel"] for r in rows} == rels


def test_the_build_gets_the_instrumental(tmp_path, ready):
    """What Write stages for the row is the part's audio."""
    from pinball_decryptor.core import audio_slots
    folder = _project(tmp_path)
    mine = str(tmp_path / "in" / "My song.wav")
    _song(mine, 1)
    got = stem_split.split(mine, folder, "ok", "m")
    slots = {s.rel_path: s for s in audio_slots.scan_audio_slots(folder)}
    assert not [r for r in slots if "Split songs" in r]
    from pinball_decryptor.core.audio import find_ffmpeg
    if not find_ffmpeg():
        pytest.skip("no ffmpeg here")
    done, bad = audio_slots.stage_replacements(
        slots, {REL: got["instrumental"]}, assets_dir=folder)
    assert not bad and done
    with wave.open(os.path.join(folder, REL)) as w:
        assert abs(w.getnframes() / w.getframerate() - 1.0) < 0.05          # the stock one is 0.2 s


def test_stop_close_and_error(tmp_path, ready):
    folder = _project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        _open(w, folder)
        assert w.call("audio.split_start") is False                 # no sound picked
        assert w.call("audio.split_cancel") is False
        ready["lib"] = "slow"
        _start(w)
        assert w.call("audio.split_start") is False                 # one at a time
        w.call("audio.split_close")
        assert _split(w)["open"] is False and _split(w)["state"] == "work"
        assert w.chips() == {"split": "work"}
        assert w.call("dock.open", "split") is True and _split(w)["open"]       # its chip in the status bar
        w.call("audio.split_close")
        other = "audio/idx0002.wav"
        w.call("audio.menu_action", "split", other, [other])        # shows the one at work
        assert _split(w)["open"] and _split(w)["name"] == os.path.basename(REL)
        assert w.call("audio.split_cancel") is True
        assert _wait(w, lambda: not _split(w)["open"])
        assert w.chips() == {}                                      # stopped by the user: nothing to tell
        assert not os.path.isdir(os.path.join(folder, "Split songs"))
        ready["lib"] = "refuse"
        _start(w)
        assert _wait(w, lambda: _split(w)["state"] == "error")
        assert "no such model" in _split(w)["error"] and _split(w)["retry"]
        assert w.chips() == {"split": "failed"}
        ready["lib"] = "ok"
        assert w.call("audio.split_start") is True                  # Try again
        assert _wait(w, lambda: _split(w)["state"] == "done")
        assert w.chips() == {"split": "done"}


def test_another_project_open_when_it_ends(tmp_path, ready):
    first = _project(tmp_path)
    second = _project(tmp_path / "b")
    with web_app(tmp_path, mfr="stern") as w:
        _open(w, first)
        _start(w)
        _open(w, second)
        assert _wait(w, lambda: _split(w)["state"] == "done")
        assert _split(w)["parts"]["vocals"].startswith(first)       # saved where it began
        assert w.call("audio.split_use", "vocals") is False
        assert "no longer open" in json.dumps(w.asked[-1])
        assert not (_sidecar(second) or {}).get("audio")


def test_a_computer_that_cannot(tmp_path, monkeypatch):
    monkeypatch.setattr(stem_split, "problem", lambda: "Not on this one.")
    folder = _project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        _open(w, folder)
        w.call("audio.menu_action", "split", REL, [REL])
        assert _split(w)["state"] == "error" and _split(w)["error"] == "Not on this one."
        assert not _split(w)["retry"]


def test_closing_the_app_ends_the_split(tmp_path, ready):
    folder = _project(tmp_path)
    ready["lib"] = "slow"
    with web_app(tmp_path, mfr="stern") as w:
        _open(w, folder)
        _start(w)
        time.sleep(1)
    end = time.time() + 30                              # a busy machine clears up a little later
    while os.path.isdir(os.path.join(folder, "Split songs")) and time.time() < end:
        time.sleep(0.05)
    assert not os.path.isdir(os.path.join(folder, "Split songs"))


def test_a_moved_project_still_finds_its_split_parts(tmp_path):
    from pinball_decryptor.core import staged_changes

    old, new = tmp_path / "old", tmp_path / "new"
    part = os.path.join(stem_split.SPLIT_SONGS_DIR, "song (music).wav")
    for d in (old, new):
        d.mkdir()
    here = new / part
    here.parent.mkdir()
    here.write_bytes(b"x")
    staged_changes.save(str(new), {"audio": {REL: str(old / part)}})
    assert staged_changes.load(str(new))["audio"][REL] == str(here)
