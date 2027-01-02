"""PAD-2780 The mix desk: parts of several sounds in a row, with others laid over them, as one sound."""
import json
import os
import random
import shutil
import subprocess
import time
import wave

import numpy as np
import pytest

from pinball_decryptor.core import audio, checksums, mix_desk, original_match, staged_changes
from tests.test_webui_audio import AUDIO_MFRS, _open, _project, _svc, _wait
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js")
needs_ffmpeg = pytest.mark.skipif(not audio.find_ffmpeg(), reason="needs ffmpeg")
RATE = 44100


def _write(path, data, rate=RATE):
    data = np.asarray(data, float)
    data = data[:, None] if data.ndim == 1 else data
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(data.shape[1])
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.rint(data * 32767).astype("<i2").tobytes())
    return str(path)


def _noise(path, seconds, level=.1, seed=1, rate=RATE, channels=2):
    return _write(path, np.random.default_rng(seed).uniform(-level, level, (int(seconds * rate), channels)), rate)


def _flat(path, seconds, level, rate=RATE, channels=1):
    return _write(path, np.full((int(seconds * rate), channels), level), rate)


def _got(path):
    with wave.open(path) as w:
        assert (w.getnchannels(), w.getsampwidth()) == (2, 2)
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, 2) / 32767.0, w.getframerate()


def _rms(a):
    return float(np.sqrt(np.mean(np.square(a))))


def _db(a, b):
    return 20 * np.log10(a / b)


def _p(source, start=0.0, end=1.0, **more):
    return {"source": source, "start": start, "end": end, **more}


def _about(path):
    with wave.open(path) as w:
        return {"seconds": w.getnframes() / w.getframerate(), "rate": w.getframerate(), "ver": 1, "wav": path}


def _mixed(tmp_path, parts, over=(), block=mix_desk.BLOCK, name="out.wav"):
    facts = {p["source"]: _about(p["source"]) for p in [*parts, *over]}
    recipe = mix_desk.clean({"parts": list(parts), "over": list(over)}, facts.get)
    path = str(tmp_path / name)
    assert mix_desk.render(recipe, {s: s for s in facts}, RATE, path, block=block) is True
    got, rate = _got(path)
    assert rate == RATE and len(got) == mix_desk.total(recipe, RATE)
    return got


# --------------------------------------------------------------------- the mix
def test_cuts_and_a_crossfade_to_the_sample(tmp_path):
    a, b, c = (_noise(tmp_path / n, 3, seed=i) for i, n in enumerate(("a.wav", "b.wav", "c.wav")))
    got = _mixed(tmp_path, [_p(a, .5, 2), _p(b, 0, 2), _p(c, 1, 3, join="fade", fade=.5)])
    assert len(got) == int(5 * RATE)
    at, click = lambda s: int(s * RATE), 200
    for path, start, lo, hi in ((a, .5, 0, 1.5), (b, 0, 1.5, 3.0), (c, 1, 3.5, 5)):
        src = _got(path)[0]
        n0, n1, off = at(lo) + click, at(hi) - click, at(start) - at({a: 0, b: 1.5, c: 3}[path])
        assert np.abs(got[n0:n1] - src[n0 + off:n1 + off]).max() < 1e-4


def test_a_crossfade_keeps_the_loudness(tmp_path):
    a, b = _noise(tmp_path / "a.wav", 4, seed=1), _noise(tmp_path / "b.wav", 4, seed=2)
    got = _mixed(tmp_path, [_p(a, 0, 4), _p(b, 0, 4, join="fade", fade=2)])
    alone = _rms(got[:RATE])
    for k in range(8):
        assert abs(_db(_rms(got[int((2 + k / 4) * RATE):int((2.25 + k / 4) * RATE)]), alone)) < .5


def test_loudness_and_fades_of_a_part(tmp_path):
    a = _flat(tmp_path / "a.wav", 4, .2)
    got = _mixed(tmp_path, [_p(a, 0, 4, gain=6, fade_in=1, fade_out=2)])
    at = lambda s: got[int(s * RATE)]                               # noqa: E731
    assert at(1.5) == pytest.approx(.2 * 10 ** .3, abs=.001)
    assert at(.5) == pytest.approx(.1 * 10 ** .3, abs=.001) and at(3) == pytest.approx(.1 * 10 ** .3, abs=.001)
    assert np.abs(got[:10]).max() < .001 and np.abs(got[-10:]).max() < .001


def test_a_part_from_the_middle_does_not_click(tmp_path):
    a = _flat(tmp_path / "a.wav", 4, .5)
    got = _mixed(tmp_path, [_p(a, 1, 2), _p(a, 1, 2)])
    assert np.abs(np.diff(got[:, 0])).max() < .01
    whole = _mixed(tmp_path, [_p(a, 0, 4)])
    assert np.abs(whole - .5).max() < 1e-3                          # its own ends are its own


def test_the_row_goes_down_under_what_is_over_it(tmp_path):
    row, quiet = _flat(tmp_path / "row.wav", 10, .4), _flat(tmp_path / "quiet.wav", 2, 0)
    got = _mixed(tmp_path, [_p(row, 0, 10)], [_p(quiet, 0, 2, at=3, duck=12), _p(quiet, 0, 2, at=4, duck=6)])[:, 0]
    at = lambda s: got[int(s * RATE)]                               # noqa: E731
    low = .4 * 10 ** (-12 / 20)
    assert [at(1), at(2.7), at(3.01), at(4.5), at(4.99)] == pytest.approx([.4, .4, low, low, low], abs=.001)    # not both
    assert at(5.5) == pytest.approx(.4 * 10 ** (-6 / 20), abs=.001) and at(6.3) == pytest.approx(.4, abs=.001)
    assert np.abs(np.diff(got)).max() < .01


def test_over_the_row_and_past_its_end(tmp_path):
    row, line = _flat(tmp_path / "row.wav", 3, .1), _flat(tmp_path / "line.wav", 2, .2)
    got = _mixed(tmp_path, [_p(row, 0, 3)], [_p(line, 0, 2, at=2)])[:, 0]
    assert len(got) == 4 * RATE
    assert got[int(1 * RATE)] == pytest.approx(.1, abs=.001) and got[int(2.5 * RATE)] == pytest.approx(.3, abs=.001)
    assert got[int(3.5 * RATE)] == pytest.approx(.2, abs=.001)
    assert len(_mixed(tmp_path, [], [_p(line, 0, 2, at=1)])) == 3 * RATE


def test_too_loud_is_turned_down_as_a_whole(tmp_path):
    a = _noise(tmp_path / "a.wav", 3, .9)
    got = _mixed(tmp_path, [_p(a, 0, 3, gain=12)], [_p(a, 0, 1, at=0, gain=12)])
    assert .97 < np.abs(got).max() <= .9801
    clean = got[int(1.1 * RATE):int(2.9 * RATE)]
    src = _got(a)[0][int(1.1 * RATE):int(2.9 * RATE)]
    assert np.corrcoef(clean[:, 0], src[:, 0])[0, 1] > .99999      # smaller, and not cut off at the top


def test_in_blocks_it_is_the_same(tmp_path):
    a, b = _noise(tmp_path / "a.wav", 5, seed=3), _noise(tmp_path / "b.wav", 5, seed=4, channels=1)
    parts = [_p(a, .3, 4, fade_in=1), _p(b, 0, 3.3, join="fade", fade=1.7), _p(a, 2, 5, fade_out=2, join="fade", fade=.4)]
    over = [_p(b, 1, 3.123, at=1.9, duck=9, gain=-3)]
    whole, small = _mixed(tmp_path, parts, over, 100), _mixed(tmp_path, parts, over, .37)
    assert np.array_equal(whole, small)


@needs_ffmpeg
def test_mono_and_stereo_at_any_rate(tmp_path):
    hz = lambda rate, f: np.sin(2 * np.pi * f * np.arange(2 * rate) / rate) * .3        # noqa: E731
    files = [_write(tmp_path / "a.wav", hz(22050, 300), 22050), _write(tmp_path / "b.wav", np.stack([hz(44100, 500), hz(44100, 500) / 2], 1)),
             _write(tmp_path / "c.wav", hz(48000, 700), 48000)]
    (tmp_path / "scratch").mkdir()
    sounds = mix_desk.Sounds(str(tmp_path / "scratch"))
    facts = {f: sounds.read(f) for f in files}
    recipe = mix_desk.clean({"parts": [_p(f, 0, 2) for f in files]}, facts.get)
    assert mix_desk.mix_rate(recipe, facts.get) == 48000
    assert mix_desk.mix_rate({"parts": [_p(files[0])], "over": []}, facts.get) == 44100
    assert mix_desk.make(recipe, facts.get, sounds, str(tmp_path / "o.wav"))
    got, rate = _got(str(tmp_path / "o.wav"))
    assert rate == 48000 and len(got) == 6 * 48000
    for k, f in enumerate((300, 500, 700)):
        part = got[int((2 * k + .5) * rate):int((2 * k + 1.5) * rate)]
        assert np.argmax(np.abs(np.fft.rfft(part[:, 0]))) == f
        assert _db(_rms(part[:, 1]), _rms(part[:, 0])) == pytest.approx(-6 if k == 1 else 0, abs=.1)


def test_stopped_or_gone_leaves_no_file(tmp_path):
    a = _noise(tmp_path / "a.wav", 3)
    facts = {a: _about(a)}
    recipe = mix_desk.clean({"parts": [_p(a, 0, 3)]}, facts.get)
    proj = tmp_path / "proj"
    sounds = mix_desk.Sounds(str(tmp_path))
    assert mix_desk.save(recipe, facts.get, sounds, str(proj), "x", cancelled=lambda: True) is None
    assert [n for n in os.listdir(proj / checksums.MIX_DESK_DIR) if n.endswith((".wav", ".part"))] == []
    with pytest.raises(mix_desk.MixError, match="Add a sound"):
        mix_desk.save({"parts": [], "over": []}, {}.get, sounds, str(proj), "x")
    with pytest.raises(mix_desk.MixError, match="hour"):
        _mixed(tmp_path, [], [_p(a, 0, 3, at=3599)])


# --------------------------------------------------------------------- the recipe
def test_anything_becomes_a_recipe_that_works():
    about = {"a": {"seconds": 5.0, "rate": 44100}}.get
    for bad in (None, [], {"parts": 3}, {"parts": [1, {}, {"source": 4}]}):
        assert mix_desk.clean(bad, about) == {"v": 1, "parts": [], "over": []}
    got = mix_desk.clean({"parts": [{"source": "a", "id": 1, "start": 9, "end": -1, "gain": 99, "join": "x", "fade": 99, "fade_in": 99},
                                    {"source": "a", "id": 1, "gain": "no"}],
                          "over": [{"source": "a", "at": -5, "duck": 99}]}, about)
    one, two, top = *got["parts"], got["over"][0]
    assert one["start"] == pytest.approx(5 - mix_desk.SHORTEST) and one["end"] == 5
    assert (one["gain"], one["join"], one["fade"]) == (12, "cut", 10) and one["fade_in"] <= one["end"] - one["start"] + 1e-6
    assert (two["start"], two["end"], two["gain"]) == (0, 5, 0) and (top["at"], top["duck"]) == (0, 24)
    assert len({one["id"], two["id"], top["id"]}) == 3
    assert mix_desk.clean(got, about) == got
    gone = {"source": "b", "start": 2, "end": 90}                  # a file that is gone keeps its part as it was
    assert [mix_desk.clean({"parts": [gone]}, about)["parts"][0][k] for k in ("start", "end")] == [2, 90]
    assert len(mix_desk.clean({"parts": [{"source": "a"}] * 50}, about)["parts"]) == mix_desk.MOST


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_page_lays_it_out_as_the_app_does(tmp_path):
    rnd, cases = random.Random(5), []
    u = lambda a, b: round(rnd.uniform(a, b), 3)                    # noqa: E731
    for _ in range(300):
        parts = [{"start": u(0, 2), "end": u(2.1, 9), "join": rnd.choice(["cut", "fade"]), "fade": u(.1, 9)} for _ in range(rnd.randint(0, 6))]
        over = [{"start": 0, "end": u(.1, 9), "at": u(0, 30)} for _ in range(rnd.randint(0, 5))]
        rate = rnd.choice([44100, 48000])
        cases.append({"mix": {"parts": parts, "over": over}, "rate": rate, "total": mix_desk.total({"parts": parts, "over": over}, rate)})
    (tmp_path / "cutroom.mjs").write_text(open(os.path.join(JS, "core", "cutroom.js"), encoding="utf-8").read(), encoding="utf-8")
    (tmp_path / "mixdesk.mjs").write_text(open(os.path.join(JS, "core", "mixdesk.js"), encoding="utf-8").read()
                                          .replace("./cutroom.js", "./cutroom.mjs"), encoding="utf-8")
    (tmp_path / "cases.json").write_text(json.dumps(cases))
    (tmp_path / "t.mjs").write_text("""
import assert from "node:assert"; import fs from "node:fs";
import { layout, markStep, stretch } from "./mixdesk.mjs";
for (const c of JSON.parse(fs.readFileSync(new URL("./cases.json", import.meta.url)))) {
  const got = layout(c.mix, c.rate);
  assert.equal(Math.round(got.total * c.rate), c.total);
  for (const a of got.over) for (const b of got.over) if (a !== b && a.track === b.track) assert(a.to <= b.from + 1e-5 || b.to <= a.from + 1e-5);
  for (let i = 1; i < got.row.length; i++) assert(Math.abs(got.row[i].from + got.row[i].into - got.row[i - 1].to) < 1e-6);
}
assert.equal(markStep(45, 10), 5); assert.equal(markStep(99999, 2), 1800);
assert.deepEqual(stretch({ peaks: [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], seconds: 10 }, 2, 5).peaks, [2, 3, 4]);
""", encoding="utf-8")
    subprocess.run(["node", str(tmp_path / "t.mjs")], check=True)


def test_a_moved_project_finds_its_parts(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    a, b = _noise(tmp_path / "a.wav", 2), _noise(old / "Voice studio" / "b.wav", 2)
    facts = {p: _about(p) for p in (a, b)}
    recipe = mix_desk.clean({"parts": [_p(a, 0, 2)], "over": [_p(b, 0, 1, at=.5, duck=6)]}, facts.get)
    sounds = mix_desk.Sounds(str(tmp_path))
    made = [mix_desk.save(recipe, facts.get, sounds, str(old), "idx0001 - Main: theme") for _ in range(2)]
    assert [os.path.basename(p) for p in made] == ["idx0001 - Main_ theme (mix).wav", "idx0001 - Main_ theme (mix) 2.wav"]
    mix_desk.save_draft(str(old), "audio/a.wav", recipe)
    shutil.move(str(old), str(new))
    want = dict(recipe, over=[dict(recipe["over"][0], source=str(new / "Voice studio" / "b.wav"))])
    got = mix_desk.find(str(new), str(new / checksums.MIX_DESK_DIR / os.path.basename(made[0])))
    assert {k: got[k] for k in ("parts", "over")} == {k: want[k] for k in ("parts", "over")}
    assert mix_desk.draft(str(new), "audio/a.wav")["over"] == want["over"]
    mix_desk.save_draft(str(new), "audio/a.wav", None)
    assert mix_desk.draft(str(new), "audio/a.wav") is None and mix_desk.find(str(new), a) is None
    (new / checksums.MIX_DESK_DIR / mix_desk.INDEX).write_text("[]")
    assert mix_desk.find(str(new), str(new / checksums.MIX_DESK_DIR / os.path.basename(made[0]))) is None


def test_the_folder_is_not_the_games():
    name = checksums.MIX_DESK_DIR
    assert name in checksums.NON_ASSET_DIRS and name in staged_changes.OWN_DIRS and name in original_match._EXTRACT_SKIP


# --------------------------------------------------------------------- the window
def _still(w, more=lambda d: True):
    """The open window, once it has read its files and made its mix."""
    ok = lambda d: d and not d["busy"] and not d["saving"] and not d["play"]["busy"] and d["seq"] and more(d)     # noqa: E731
    assert _wait(w, lambda: ok(w.state("audio").get("mix_desk")), 40), w.state("audio").get("mix_desk")
    return w.state("audio")["mix_desk"]


def _asks(monkeypatch, tab, *paths):
    monkeypatch.setattr(tab, "_ask_path", lambda kind, *a, **k: list(paths) if kind == "open_many" else (paths[0] if paths else ""))


@pytest.fixture(scope="module")
def songs(tmp_path_factory):
    d = tmp_path_factory.mktemp("songs")
    return [_noise(d / ("Song %d.wav" % i), 3, .05 * i, i) for i in (1, 2, 3)] + [_noise(d / "Line.wav", 1, .3, 9, channels=1)]


@needs_ffmpeg
@pytest.mark.parametrize("mfr,era", AUDIO_MFRS + [("pedretti", None)])
def test_a_medley_goes_in_the_slot_on_every_maker(tmp_path, monkeypatch, songs, mfr, era):
    names = ()
    if mfr == "pedretti":                               # its tab lists one folder of decoded sounds
        from pinball_decryptor.plugins.pedretti.manufacturer import SOUNDS_DIR
        names = ([SOUNDS_DIR + "/a.wav", SOUNDS_DIR + "/b.wav"],)
    folder = _project(tmp_path, *names)
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        _open(w, folder)
        tab = _svc(w)
        rel = next(iter(tab._by_rel))
        assert w.call("audio.mix_open", rel) is True
        d = _still(w)
        assert (d["rel"], d["parts"], d["over"], d["error"]) == (rel, [], [], "") and d["stock"] >= .2 - .01
        assert w.call("audio.mix_use") == "Add a sound first."
        _asks(monkeypatch, tab, *songs[:3])
        assert w.call("audio.mix_add", "parts", 0, 0) is True
        d = _still(w, lambda d: len(d["parts"]) == 3 and d["play"]["path"])
        assert [p["source"] for p in d["parts"]] == [os.path.normpath(s) for s in songs[:3]] and d["pick"] == d["parts"][0]["id"]
        _asks(monkeypatch, tab, songs[3])
        assert w.call("audio.mix_add", "over", 0, 2.0) is True
        d = _still(w, lambda d: d["over"])
        assert (d["over"][0]["at"], d["over"][0]["duck"]) == (2, mix_desk.DUCK)
        for p in d["parts"]:
            p.update(start=.5, end=2.5, join="fade", fade=.5)
        was = d["play"]["path"]
        assert w.call("audio.mix_change", {"parts": d["parts"], "over": d["over"]}) is True
        d = _still(w, lambda d: d["play"]["path"] != was)
        heard = _got(d["play"]["path"])[0]
        assert len(heard) == 5 * RATE
        src = next(iter(d["sources"].values()))
        assert w.call("audio.mix_levels", src["wav"])["peaks"] and w.call("audio.mix_levels", songs[0]) is None
        assert w.call("audio.mix_use") is True
        assert _wait(w, lambda: not w.state("audio").get("mix_desk") and tab._assign.get(rel), 30)
        path = tab._assign[rel]
        assert os.path.dirname(path) == os.path.join(folder, checksums.MIX_DESK_DIR)
        assert np.array_equal(_got(path)[0], heard)                 # what was heard is what is saved
        assert staged_changes.load(folder)["audio"][rel]
        # opened again: the same parts, and nothing kept beside them
        assert w.call("audio.mix_open", rel) is True
        again = _still(w, lambda d: d["play"]["path"])
        assert (again["parts"], again["over"]) == (d["parts"], d["over"])
        assert mix_desk.draft(folder, rel) is None
        scratch = tab._mx["dir"]
        assert w.call("audio.mix_close") is True
        assert _wait(w, lambda: not os.path.exists(scratch)) and "mix_desk" in w.state("audio") and not w.state("audio")["mix_desk"]


@needs_ffmpeg
def test_kept_until_used_and_a_lost_file_is_found(tmp_path, monkeypatch, songs):
    folder = _project(tmp_path)
    mine = str(shutil.copy(songs[0], tmp_path / "mine.wav"))
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)
        tab, rel = _svc(w), next(iter(_svc(w)._by_rel))
        _asks(monkeypatch, tab, mine)
        w.call("audio.mix_open", rel)
        _still(w)
        w.call("audio.mix_add", "parts", 0, 0)
        d = _still(w, lambda d: d["parts"])
        w.call("audio.mix_change", {"parts": [dict(d["parts"][0], start=.5, end=1.5, gain=-3)], "over": []})
        part = _still(w, lambda d: d["parts"][0]["gain"] == -3)["parts"][0]
        w.call("audio.mix_change", {"parts": [dict(part, source=songs[2])], "over": []})       # a file nobody picked
        assert w.state("audio")["mix_desk"]["parts"] == []
        w.call("audio.mix_change", {"parts": [part], "over": []})
        w.call("audio.mix_close")
        os.remove(mine)
        w.call("audio.mix_open", rel)
        d = _still(w)
        assert d["parts"] == [part] and d["sources"][mine]["missing"] and d["play"]["path"] == ""
        assert w.call("audio.mix_use") == "mine.wav is missing. Find it, or take its part out."
        _asks(monkeypatch, tab, songs[1])
        assert w.call("audio.mix_find", part["id"]) is True
        d = _still(w, lambda d: d["play"]["path"])
        assert d["parts"] == [dict(part, source=os.path.normpath(songs[1]))]
        bad = tmp_path / "notes.mp3"
        bad.write_text("not a song")
        _asks(monkeypatch, tab, str(bad))
        w.call("audio.mix_add", "parts", 0, 0)
        d = _still(w, lambda d: d["error"])
        assert "notes.mp3" in d["error"] and len(d["parts"]) == 1


@needs_ffmpeg
def test_the_original_stays_the_games_after_a_build(tmp_path, monkeypatch, songs):
    """A build writes the mix over the game's file in the project, and keeps that aside: the mix is made from that one."""
    from pinball_decryptor.core import staged_originals
    folder = _project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)
        tab, rel = _svc(w), next(iter(_svc(w)._by_rel))
        stock = _got_any(os.path.join(folder, rel))
        w.call("audio.mix_open", rel)
        _still(w)
        assert w.call("audio.mix_original", "parts", 0, 0) is True
        d = _still(w, lambda d: d["play"]["path"])
        assert d["parts"][0]["end"] == pytest.approx(d["stock"], abs=.001)
        assert w.call("audio.mix_use") is True
        assert _wait(w, lambda: tab._assign.get(rel), 30)
        aside = os.path.join(folder, staged_originals.ORIG_DIR, *rel.split("/"))
        os.makedirs(os.path.dirname(aside), exist_ok=True)
        shutil.copy(os.path.join(folder, rel), aside)
        shutil.copy(songs[2], os.path.join(folder, rel))            # the build
        w.call("audio.mix_open", rel)
        d = _still(w, lambda d: d["play"]["path"])
        assert len(d["parts"]) == 1 and _got_any(d["parts"][0]["source"]) == stock


def _got_any(path):
    with wave.open(path) as w:
        return w.readframes(w.getnframes())


@needs_ffmpeg
def test_cut_to_the_originals_length_is_shown_and_closing_stops(tmp_path, monkeypatch, songs):
    folder = _project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)
        tab, rel = _svc(w), next(iter(_svc(w)._by_rel))
        for on, want in ((False, lambda x: not x), (True, lambda x: x == pytest.approx(.2, abs=.02))):
            monkeypatch.setattr(tab, "_compute_preview_limit", lambda r, s, on=on: .2 if on else None)
            w.call("audio.mix_open", rel)
            assert want(_still(w)["limit"])
        assert w.call("audio.mix_open", "audio/none.wav") is False
        slow = mix_desk.Sounds.read

        def read(self, source, cancelled=lambda: False):
            end = time.time() + 20
            while time.time() < end and not cancelled():
                time.sleep(.01)
            return slow(self, source, cancelled)
        monkeypatch.setattr(mix_desk.Sounds, "read", read)
        _asks(monkeypatch, tab, songs[0])
        assert w.call("audio.mix_add", "parts", 0, 0) is True and w.state("audio")["mix_desk"]["busy"]
        scratch = tab._mx["dir"]
        w.call("audio.mix_close")
        assert _wait(w, lambda: not os.path.exists(scratch), 8)
        assert not w.state("audio")["mix_desk"] and w.call("audio.mix_change", {"parts": []}) is False


def test_the_menu_offers_it_for_one_sound(tmp_path):
    from pinball_decryptor.webui import help_content
    folder = _project(tmp_path)
    with web_app(tmp_path, mfr="jjp") as w:
        _open(w, folder)
        assert "Mix desk…" in [i.get("label") for i in w.call("audio.menu", next(iter(_svc(w)._by_rel)))]
    assert "Mix desk" in open(help_content.__file__, encoding="utf-8").read()
