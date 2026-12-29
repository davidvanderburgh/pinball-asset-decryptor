"""PAD-2653: "Search by content" and "Find sounds like this one" on Audio.

The model itself (163 MB) is never downloaded here: a stand-in tells low, mid
and high tones apart, and runs behind the real helper process.
"""

import json
import os
import sys
import time
import wave

import numpy as np
import pytest

from pinball_decryptor.core import checksums, payloads, time_machine
from pinball_decryptor.core import picture_search as ps
from pinball_decryptor.core import sound_search as ss
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

HELPER = """
import sys, time
sys.path.insert(0, %r)
import numpy as np
from pinball_decryptor.core import sound_search as p, stem_split as s
how = sys.argv[1]
TONES = ["rumble", "voice", "whistle"]
class Ort:
    def __init__(self, *a):
        if how == "refuse":
            raise RuntimeError("no such model")
    def infer(self, name, x, out, shape):
        if how == "die":
            sys.stderr.write("killed by the test\\n"); sys.stderr.flush()
            s.os._exit(9)
        if how == "slow":
            time.sleep(0.4)
        v = np.random.default_rng(int(abs(x).sum()) %% 1000).normal(0, .01, shape)
        if name == b"input_features":
            assert x.shape == (1, 1, 1001, 64) and x.dtype == np.float32
            assert out == b"audio_embeds"
            band = int(x[0, 0].mean(0).argmax())
            v[0, 0 if band < 12 else 1 if band < 40 else 2] = 1
            v[0, 9] = band / 100.
        else:
            assert x.dtype == np.int64 and out == b"text_embeds"
            if x[0, 0] < 3:
                v[0, x[0, 0]] = 1
        return v.astype(np.float32)
class Words:
    def __init__(self, path):
        pass
    def ids(self, text):
        for i, w in enumerate(TONES):
            if w in text:
                return [i, 1]
        return [3 + sum(map(ord, text)), 1]
s._Ort, p.Tokenizer = Ort, Words
print("a library chatting on stdout", flush=True)
p.worker_main(sys.argv[1:])
""" % ROOT


@pytest.fixture
def model(tmp_path, monkeypatch):
    """The stand-in model, "downloaded"; the returned list picks how it
    behaves."""
    script = tmp_path / "helper.py"
    script.write_text(HELPER, encoding="utf-8")
    how = ["good"]
    monkeypatch.setenv("PAD_PAYLOAD_DIR", str(tmp_path / "payloads"))
    monkeypatch.setattr(ss, "_worker_command",
                        lambda: ([sys.executable, str(script)], None))
    monkeypatch.setattr(ss, "problem", lambda: "")
    monkeypatch.setattr(ss, "download_size", lambda: 0)
    monkeypatch.setattr(ss, "ensure", lambda *a, **k: (how[0], "a", "w", "t"))
    from pinball_decryptor.core import audio_eq

    def _decode(path, eq=None, rate=0, max_s=0):    # no ffmpeg needed
        with wave.open(path, "rb") as w:
            x = np.frombuffer(w.readframes(w.getnframes()), "<i2") / 32768.0
            return np.interp(np.arange(0, len(x), w.getframerate() / rate),
                             np.arange(len(x)), x)
    monkeypatch.setattr(audio_eq, "decode_mono", _decode)
    return how


def _tone(path, hz, seconds=0.3, amp=9000):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    t = np.arange(int(seconds * 32000)) / 32000
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(32000)
        w.writeframes((np.sin(t * hz * 6.2832) * amp).astype("<i2").tobytes())


SOUNDS = {"audio/a_one.wav": 100, "audio/b_whistle.wav": 100,
          "audio/c_two.wav": 9000, "audio/d_three.wav": 110,
          "audio/e_four.wav": 1200, "audio/f_silent.wav": 0}


def _files(root):
    return [(r, str(root / r), "audio") for r in SOUNDS]


@pytest.fixture
def sounds(tmp_path):
    root = tmp_path / "proj"
    for i, (rel, hz) in enumerate(SOUNDS.items()):
        _tone(str(root / rel), hz, 0.3 + i / 50)
    return root


# ------------------------------------------------------------------- the words
def test_the_tokenizer_cuts_as_the_model_does(tmp_path):
    """A slice of the real model's own list; the ids are the real ones."""
    g, e = "\u0120", "\u00c3"
    merges = [g + " a", "o n", g + " s", g + " o", "i s", "o u", g + "o f",
              "i on", g + " e", g + " is", "n d", g + "e x", "o s", "p l",
              "ou nd", "T h", g + "ex pl", "Th is", "a f", g + "s ound",
              e + " \u00a9", g + "expl os", g + "explos ion"]
    vocab = {"af": 2001, g + "of": 9, g + "sound": 2369, e + "\u00a9": 1140,
             g + "is": 16, g + "explosion": 6986, ".": 4, "c": 438,
             "This": 713, g + "a": 10}
    f = tmp_path / "t.json"
    for m in (merges, [x.split(" ") for x in merges]):      # both spellings
        f.write_text(json.dumps({"model": {"vocab": vocab, "merges": m}}),
                     encoding="utf-8")
        tok = ss.Tokenizer(str(f))
        assert tok.ids("This is a sound of explosion.") == [
            0, 713, 16, 10, 2369, 9, 6986, 4, 2]
        assert tok.ids("caf\u00e9") == [0, 438, 2001, 1140, 2]
        assert tok.ids("_") == [0, 3, 2]
        long = tok.ids("c" * 500)
        assert len(long) == 77 and long[-1] == 2


# --------------------------------------------------------- what the model hears
def test_a_tone_lands_in_its_own_band():
    t = np.arange(ss.PIECE) / ss.RATE
    at = []
    for hz in (200, 1000, 8000):
        got = ss.prepare(np.sin(t * hz * 6.2832))
        assert got.shape == (1001, 64) and got.dtype == np.float32
        at.append(int(got.mean(0).argmax()))
    # band n sits at 0.75 + 0.81 * (n + 1) mel; these are 3, 15 and 45.2 mel
    assert at == [2, 17, 54]


def test_short_sounds_repeat_and_long_ones_are_heard_in_places():
    x = np.arange(1, 1001, dtype=np.float32)
    (one,) = ss.pieces(x)
    assert len(one) == ss.PIECE
    assert (one[:1000] == x).all() and (one[1000:2000] == x).all()
    assert len(ss.pieces(np.ones(3))[0]) == ss.PIECE        # a click
    assert len(ss.pieces(np.ones(ss.PIECE))) == 1
    long = np.arange(ss.PIECE * 3 + 5, dtype=np.float32)
    got = ss.pieces(long)
    assert [len(p) for p in got] == [ss.PIECE] * 4
    assert got[0][0] == 0 and got[-1][-1] == long[-1]
    assert len(ss.pieces(np.ones(ss.PIECE * 40))) == ss.MOST_PIECES


def test_silent_and_damaged_sounds_have_nothing_to_hear(model, tmp_path):
    _tone(str(tmp_path / "s.wav"), 0)
    (tmp_path / "bad.wav").write_bytes(b"not a sound")
    for name in ("s.wav", "bad.wav", "gone.wav"):
        assert ss.look(str(tmp_path / name)) == []


# ------------------------------------------------------------------- the index
def test_the_index_is_kept_and_only_new_sounds_are_listened_to(model, sounds):
    h = ss.Helper(ss.ensure())
    try:
        ix = ss.Index(str(sounds)).load()
        assert ss.update(ix, _files(sounds), h.look) == 5   # not the silence
        again = ss.Index(str(sounds)).load()
        assert set(again.files) == set(SOUNDS)
        assert ss.update(again, _files(sounds), h.look) == 0
        _tone(str(sounds / "audio/a_one.wav"), 9500, 0.7)
        assert ss.update(again, _files(sounds), h.look) == 1
        ev = ss.everyday_vectors(h)
        assert ev.shape == (len(ss.EVERYDAY), 512)
        got = again.search(ss.word_vector(h, "whistle"), ev)
        assert set(got) == {"audio/a_one.wav", "audio/c_two.wav"}
        near = again.like("audio/b_whistle.wav")
        order = sorted(near, key=lambda r: -near[r])
        assert order[:2] == ["audio/b_whistle.wav", "audio/d_three.wav"]
        assert "audio/f_silent.wav" not in near
        assert again.like("audio/f_silent.wav") == {}
        assert again.heard("audio/f_silent.wav") and not again.heard("x.wav")
    finally:
        h.close()


def test_a_weak_match_far_behind_the_clearest_is_not_a_hit():
    ix = ss.Index("nowhere")
    everyday = np.eye(512, dtype=np.float32)[10:14] \
        + np.eye(512, dtype=np.float32)[20] * .1
    for name, fit in (("clear", .9), ("half", .6), ("weak", .27), ("no", .1)):
        v = np.zeros((1, 512), np.float16)
        v[0, 0], v[0, 10], v[0, 11] = fit, .2, -.2
        ix.put(name, "1-1", name, v)
    got = ix.search(np.eye(512, dtype=np.float32)[0], everyday)
    assert list(got) == ["clear", "half"]


def test_a_damaged_or_a_picture_index_starts_again(model, sounds):
    path = sounds / ss.INDEX_NAME
    path.write_bytes(b"junk")
    assert ss.Index(str(sounds)).load().files == {}
    other = ps.Index(str(sounds))
    other.path = str(path)
    other.put("a.png", "1-1", "x", np.zeros((1, 768), np.float16))
    other.save()
    assert ss.Index(str(sounds)).load().files == {}


@pytest.mark.parametrize("how, said", [("refuse", "no such model"),
                                       ("die", "killed by the test")])
def test_the_helper_says_what_went_wrong(model, how, said):
    h = ss.Helper((how, "a", "w", "t"))
    try:
        with pytest.raises(ss.SearchError, match=said):
            h.look(np.zeros((1, 1001, 64), np.float32))
    finally:
        h.close()


def test_the_index_is_not_one_of_the_games_files():
    assert ss.INDEX_NAME in checksums.TRACKING_SIDECARS
    assert ss.INDEX_NAME in time_machine._SKIP_FILES


def test_the_model_is_pinned_and_its_licence_named():
    for key in ss.MODELS:
        p = payloads.HOST_PAYLOADS[key]
        assert len(p.sha256) == 64 and p.size > 0
        assert "/resolve/" in p.url and "/resolve/main/" not in p.url
        assert "Apache-2.0" in p.version
    with open(os.path.join(ROOT, "docs", "guide", "using-the-app.md"),
              encoding="utf-8") as f:
        assert "LAION CLAP, licensed Apache-2.0" in f.read()


def test_the_app_can_start_as_the_helper():
    with open(os.path.join(ROOT, "installer", "pyinstaller_entry.py"),
              encoding="utf-8") as f:
        assert "--sound-worker" in f.read()
    cmd, _cwd = ss._worker_command()
    assert cmd[-1] in ("--sound-worker", "pinball_decryptor.core.sound_search")


def test_every_maker_with_sounds_is_offered_it():
    from pinball_decryptor.core.registry import all_manufacturers, load_plugins
    load_plugins()
    for m in all_manufacturers():
        assert ss.offered(m) == bool(
            getattr(m.capabilities, "replace_audio", False))


# --------------------------------------------------------------------- the tab
def _wait(w, cond, timeout=90.0):
    end = time.time() + timeout
    while time.time() < end:
        w.drain()
        st = w.state("audio")
        if cond(st):
            return st
        time.sleep(0.03)
    st = w.state("audio")
    raise AssertionError((_shown(st), st["status"], st["empty"], st["content"]))


def _shown(st):
    return [os.path.basename(r["k"]) for r in st["rows"] if not r.get("g")]


def _type(w, words):
    w.run(lambda: w.window.service("audio").audio_search_var.set(words))


def _done(s):
    return s["content"]["on"] and not s["content"]["busy"]


@pytest.fixture
def tab(tmp_path, sounds, model):
    checksums.generate_checksums(str(sounds))
    with web_app(tmp_path, mfr="jjp") as w:
        w.run(lambda: w.window.write_assets_var.set(str(sounds)))
        w.call("ui.select_tab", "audio")
        _wait(w, lambda s: len(_shown(s)) == 6 and not s["scanning"]
              and "still checking" not in (s["status"] or ""))
        yield w


def test_the_search_finds_sounds_by_what_they_are(tab, sounds):
    w = tab
    c = w.state("audio")["content"]
    assert c["offered"] and not c["on"] and not c["busy"]
    _type(w, "whistle")
    st = _wait(w, lambda s: "shown" in s["status"])
    assert _shown(st) == ["b_whistle.wav"]              # off: names only
    assert "(1 shown)" in st["status"]
    assert not (sounds / ss.INDEX_NAME).exists()

    w.call("audio.set_content", True)
    st = _wait(w, lambda s: _done(s) and "by content" in s["status"])
    assert (sounds / ss.INDEX_NAME).exists()
    assert _shown(st) == ["b_whistle.wav", "c_two.wav"]     # names first
    assert "2 shown: 1 by name, 1 by content" in st["status"]

    _type(w, "rumble")
    st = _wait(w, lambda s: len(_shown(s)) == 3
               and "by content" in s["status"])
    assert set(_shown(st)) == {"a_one.wav", "b_whistle.wav", "d_three.wav"}
    w.call("audio.sort", "len")                         # a column decides
    st = _wait(w, lambda s: s["sort"]["key"] == "len")
    by = sorted(_shown(st), key=list(map(os.path.basename, SOUNDS)).index)
    assert _shown(st) in (by, by[::-1])

    w.call("audio.set_show", "Changed")                 # the filters hold
    _wait(w, lambda s: _shown(s) == [])
    w.call("audio.set_show", "All")
    _wait(w, lambda s: len(_shown(s)) == 3)

    w.call("audio.set_content", False)
    _wait(w, lambda s: _shown(s) == [])
    _type(w, "")
    _wait(w, lambda s: len(_shown(s)) == 6)


def test_a_comment_still_finds_a_sound(tab):
    w = tab
    w.run(lambda: setattr(w.window.service("audio"), "_load_comments",
                          lambda *a: {"audio/e_four.wav": "the whistle at end"}))
    w.call("audio.set_content", True)
    _type(w, "whistle")
    st = _wait(w, lambda s: _done(s) and "by content" in s["status"])
    assert _shown(st) == ["b_whistle.wav", "e_four.wav", "c_two.wav"]


def test_find_sounds_like_this_one(tab):
    w = tab
    items = w.call("audio.menu", "audio/a_one.wav", ["audio/a_one.wav"])
    (it,) = [i for i in items if i.get("action") == "like"]
    assert it["label"] == "Find sounds like this one" and not it["disabled"]
    _type(w, "two")
    w.call("audio.sort", "len")
    w.call("audio.menu_action", "like", "audio/a_one.wav")
    st = _wait(w, lambda s: _done(s) and _shown(s))     # the tick came on
    assert st["search"] == "" and st["like"]["name"] == "a_one.wav"
    assert _shown(st)[0] == "a_one.wav"                 # itself, then nearest
    assert set(_shown(st)[1:3]) == {"b_whistle.wav", "d_three.wav"}
    assert "f_silent.wav" not in _shown(st)
    w.call("audio.sort", "#0")                          # a click: by name
    st = _wait(w, lambda s: _shown(s) == sorted(_shown(s)))
    assert st["like"]

    w.call("audio.menu_action", "like", "audio/f_silent.wav")
    st = _wait(w, lambda s: _shown(s) == [])
    assert "nothing to compare" in st["empty"]
    w.call("audio.clear_like")
    st = _wait(w, lambda s: len(_shown(s)) == 6)
    assert not st["like"]

    w.call("audio.menu_action", "like", "audio/c_two.wav")
    _wait(w, lambda s: _shown(s)[:1] == ["c_two.wav"])
    _type(w, "four")                                    # typed words take over
    st = _wait(w, lambda s: _shown(s) == ["e_four.wav"])
    assert not st["like"]


def test_undo_shows_a_sound_the_like_list_leaves_out(tab, tmp_path):
    """Undo (PAD-2618) names a row; a "Sounds like" list without it gives way."""
    w = tab
    _tone(str(tmp_path / "new.wav"), 500)
    w.answers.append(str(tmp_path / "new.wav"))
    w.call("audio.choose", "audio/f_silent.wav")
    w.call("audio.menu_action", "like", "audio/a_one.wav")
    st = _wait(w, lambda s: _done(s) and _shown(s)[:1] == ["a_one.wav"])
    assert "f_silent.wav" not in _shown(st)
    assert w.call("audio.undo", False) is True
    st = _wait(w, lambda s: "f_silent.wav" in _shown(s))
    assert not st["like"] and st["undo_mark"]["keys"] == ["audio/f_silent.wav"]


def test_copies_are_not_grouped_while_the_best_come_first(tab, sounds):
    w = tab

    def _group():
        a = w.window.service("audio")
        a._dup_groups = [("x", "0:00", ["audio/a_one.wav", "audio/e_four.wav",
                                        "audio/c_two.wav"])]
        a._dup_scan_dir = a._scan_dir
        a.audio_group_dups_var.set(True)
    w.run(_group)
    _wait(w, lambda s: any(r.get("g") for r in s["rows"]))
    w.call("audio.set_content", True)
    _type(w, "whistle")
    st = _wait(w, lambda s: _done(s) and "by content" in s["status"])
    assert not any(r.get("g") for r in st["rows"])
    w.call("audio.sort", "len")
    st = _wait(w, lambda s: any(r.get("g") for r in s["rows"]))
    assert "2 shown" in st["status"]


def test_the_original_is_searched_once_a_write_replaced_it(tab, sounds):
    from pinball_decryptor.core import staged_originals
    rel = "audio/c_two.wav"
    keep = os.path.join(str(sounds), staged_originals.ORIG_DIR,
                        *rel.split("/"))
    os.makedirs(os.path.dirname(keep), exist_ok=True)
    os.replace(sounds / rel, keep)
    _tone(str(sounds / rel), 100, 0.9)
    got = tab.run(lambda: dict(
        (r, p) for r, p, _k in tab.window.service("audio")._ci_files()))
    assert os.path.normcase(got[rel]) == os.path.normcase(keep)
    tab.call("audio.set_content", True)
    _type(tab, "whistle")
    st = _wait(tab, lambda s: _done(s) and "by content" in s["status"])
    assert "c_two.wav" in _shown(st)


def test_stop_continue_and_a_running_build(tab, model):
    w = tab
    model[0] = "slow"
    w.call("audio.set_content", True)
    _wait(w, lambda s: s["content"]["busy"])
    w.call("audio.content_stop")
    _wait(w, lambda s: s["content"]["stopped"] and not s["content"]["busy"])
    model[0] = "good"
    a = w.window.service("audio")
    w.run(lambda: a.on_running(True, "write"))
    w.call("audio.content_go")
    _wait(w, lambda s: not s["content"]["busy"])
    w.run(lambda: a.on_running(False, "write"))
    _type(w, "whistle")
    _wait(w, lambda s: _done(s) and "by content" in s["status"])


def test_the_tick_is_its_own_and_everything_ends_with_the_app(tab):
    w = tab
    w.call("audio.set_content", True)
    _type(w, "whistle")
    _wait(w, lambda s: _done(s) and "by content" in s["status"])
    assert not w.state("images")["content"]["on"]
    index = w.window._sound_index
    w.run(index.close)
    assert index.job is None or not index.job["thread"].is_alive()
    assert index._reader is None


def test_what_went_wrong_is_shown(tab, model):
    model[0] = "refuse"
    tab.call("audio.menu_action", "like", "audio/a_one.wav")
    st = _wait(tab, lambda s: s["content"]["error"])
    assert "no such model" in st["content"]["error"]
    assert "no such model" in st["empty"]
