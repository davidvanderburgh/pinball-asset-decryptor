"""PAD-2335 Voices on the Replace Audio tab (core/voice_groups.py, webui/voices.py): callouts grouped by who is speaking,
a name that stays with a voice, one voice's lines shown and replaced together.  No test loads the model: the prints are
made up, a direction per speaker with a little noise."""

import json
import os

import numpy as np
import pytest

from pinball_decryptor.core import audio_categories, checksums, project_carry, voice_groups, voice_tts
from pinball_decryptor.core.voice_groups import SIZE, UNSORTED, Voices
from tests.test_pad2284_voice_studio import _FakeSpeaker
from tests.test_webui_audio import AUDIO_MFRS, _open, _project, _sidecar, _svc, _wait, _wav
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _print(who, n=0, noise=0.4):
    """A line's print: speaker *who*, take *n*."""
    base = np.random.default_rng(1000 + who).normal(size=SIZE)
    return (base + noise * np.random.default_rng(who * 97 + n).normal(size=SIZE)).astype("<f4")


# ------------------------------------------------------------------- the groups
def test_each_speaker_is_a_group_and_a_stranger_is_unsorted():
    who = [1] * 6 + [2] * 9 + [3] * 2 + [1] * 2
    got = voice_groups.group([_print(w, n) for n, w in enumerate(who)])
    assert [{who[i] for i in g} for g in got] == [{2}, {1}]                 # the biggest first
    assert [len(g) for g in got] == [9, 8]                                  # two lines of a third are no voice


def test_too_few_lines_and_silence_do_not_break_it():
    assert voice_groups.group([]) == [] and voice_groups.group([_print(1)] * 3) == []
    got = voice_groups.group([_print(1, n) for n in range(5)] + [np.zeros(SIZE, "<f4")])
    assert got == [[0, 1, 2, 3, 4]]


def test_the_links_are_average_linkage():
    cluster = pytest.importorskip("scipy.cluster.hierarchy")
    rng = np.random.default_rng(3)
    e = rng.normal(size=(8, 6))[rng.integers(0, 8, 120)] + 0.6 * rng.normal(size=(120, 6))
    e /= np.linalg.norm(e, axis=1, keepdims=True)
    mine = voice_groups._linked(e, 0.45)
    theirs = cluster.fcluster(cluster.linkage(e, "average", metric="cosine"), 0.45, "distance")
    assert len(set(zip(mine, theirs))) == len(set(mine)) == len(set(theirs))


# --------------------------------------------------------------- the names that stay
def _keys(n):
    return ["audio/idx%04d" % i for i in range(n)]


def test_a_name_holds_over_a_new_run_a_rename_and_a_reopen(tmp_path):
    v = Voices(str(tmp_path))
    assert not v
    v.regroup(_keys(10), [[0, 1, 2, 3, 4], [5, 6, 7, 8]])
    assert v.voice_of("audio/idx0009.wav") == UNSORTED and v.voice_of("audio/idx0099.wav") is None
    assert v.rename(1, "  Radio   reporter ") == 1
    v.save()
    v = Voices(str(tmp_path))
    assert v.label(v.voice_of("audio/idx0002 - A name it got since.wav")) == "Radio reporter"
    v.regroup(_keys(14), [[5, 6, 7, 8, 10, 11, 12, 13], [0, 1, 2, 3, 9]])   # the other voice is the bigger one now
    assert v.label(v.lines["audio/idx0009"]) == "Radio reporter" and v.label(v.lines["audio/idx0013"]) == "Voice 2"
    assert v.lines["audio/idx0004"] == UNSORTED


def test_a_moved_line_and_joined_voices_stay(tmp_path):
    v = Voices(str(tmp_path))
    groups = [[0, 1, 2, 3], [4, 5, 6, 7], [8, 9, 10, 11]]
    v.regroup(_keys(12), groups)
    v.rename(1, "Mayor")
    assert v.rename(2, "mayor") == 1 and set(v.names) == {1, 3}             # one voice now
    v.move(["audio/idx0008.wav"], None, "Pilot")
    v.move(["audio/idx0009.wav"], UNSORTED)
    v.regroup(_keys(12), groups)
    assert {v.lines[k] for k in _keys(8)} == {1}
    assert v.label(v.lines["audio/idx0008"]) == "Pilot" and v.lines["audio/idx0009"] == UNSORTED
    with pytest.raises(KeyError):
        v.move(["audio/idx0001.wav"], 99)


def test_a_damaged_file_is_set_aside_not_lost(tmp_path):
    path = tmp_path / checksums.VOICES_FILE
    path.write_text('{"voices": {"1": "Mayor"', encoding="utf-8")
    v = Voices(str(tmp_path))
    v.regroup(_keys(4), [[0, 1, 2, 3]])
    v.save()
    assert "Mayor" in (tmp_path / (checksums.VOICES_FILE + ".bad")).read_text(encoding="utf-8")
    assert json.loads(path.read_text(encoding="utf-8"))["lines"]["audio/idx0000"] == 1


class _Ear:
    """A listener that tells a sound's speaker by its file name."""
    heard = []

    def __init__(self, who=lambda path: 1):
        self.who = who

    def each(self, paths):
        _Ear.heard += [os.path.basename(p) for p in paths]
        for n, p in reversed(list(enumerate(paths))):
            yield n, _print(self.who(p), n + len(_Ear.heard))

    def stop(self):
        pass

    close = stop


def test_only_new_or_changed_sounds_are_listened_to_again(tmp_path):
    sounds = []
    for i in range(5):
        _wav(str(tmp_path / ("%d.wav" % i)))
        sounds.append(("audio/idx%04d" % i, str(tmp_path / ("%d.wav" % i))))
    _Ear.heard = []
    first = voice_groups.listen(str(tmp_path), sounds[:4], _Ear())
    assert len(_Ear.heard) == 4
    _wav(sounds[0][1], seconds=0.5)
    _Ear.heard = []
    again = voice_groups.listen(str(tmp_path), sounds + [("gone", str(tmp_path / "gone.wav"))], _Ear())
    assert sorted(_Ear.heard) == ["0.wav", "4.wav"] and len(again) == 5
    assert np.array_equal(first["audio/idx0002"], again["audio/idx0002"])


# ----------------------------------------------------------------- a newer game version
def test_the_voices_go_over_to_a_newer_extract_by_the_sound_itself(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    for i in range(5):
        _wav(str(old / "audio" / ("idx%04d.wav" % i)), seconds=0.2 + i / 10)
        _wav(str(new / "audio" / ("idx%04d - Named.wav" % (i + 7))), seconds=0.2 + i / 10)     # numbered anew
    for d in (old, new):
        checksums.generate_checksums(str(d))
    v = Voices(str(old))
    v.regroup(_keys(5), [[0, 1, 2, 3]])
    v.rename(1, "Mayor")
    v.move(["audio/idx0004.wav"], None, "Pilot")
    v.save()
    assert project_carry.carry_voices(str(old), str(new), {}) == 5
    now = Voices(str(new))
    assert now.label(now.voice_of("audio/idx0008 - Named.wav")) == "Mayor"
    assert now.label(now.lines["audio/idx0011"]) == "Pilot" and now.moved == {"audio/idx0011"}
    assert project_carry.carry_voices(str(old), str(new), {}) == 0          # it has its own now


# ------------------------------------------------------------------------- the words
def test_the_words_of_a_code_name_start_after_the_speaker():
    got = voice_groups.spoken_words(["SE GZ VO BRIDGE RP THE BRIDGE IS DOWN 2", "SE GZ VO GAMESTART RP HERE HE COMES 1",
                                     "SE GZ VO CITYSELECT RP RUN 1", "SE GZ VO SKILL SHOT", "Look out", ""])
    assert got == [("The bridge is down", True), ("Here he comes", True), ("Run", True), ("Skill shot", False),
                   ("Look out", True), ("", False)]


@pytest.mark.parametrize("name,kind", [("SE GZ FX TAIL SWIPE", "sfx"), ("SE FX TAIL SWIPE", "sfx"),
                                       ("SE GZ MX MAIN PLAY", "music"), ("SE GZ VO RUN", "callouts")])
def test_a_sound_test_name_with_the_games_letters_tells_the_type(tmp_path, name, kind):
    rel = "audio/idx0007 - %s.wav" % name
    assert audio_categories.classify(str(tmp_path), [rel]) == {rel: kind}


# --------------------------------------------------------------------------- the tab
NAMES = ["audio/idx%04d - Line %d.wav" % (i, i) for i in range(1, 11)]


@pytest.fixture
def ears(monkeypatch):
    """Sounds 1-5 are one speaker, 6-9 another and 10 a third."""
    def who(path):
        n = int(os.path.basename(path)[3:7])
        return 1 if n <= 5 else 2 if n <= 9 else 3
    monkeypatch.setattr(voice_groups, "Listener", lambda log=None: _Ear(who))
    monkeypatch.setattr(voice_groups, "missing", lambda: [])
    monkeypatch.setattr(voice_groups, "why_not", lambda: "")
    monkeypatch.setattr(voice_groups, "fetch", lambda *a, **k: None)
    monkeypatch.setattr(voice_tts, "Speaker", _FakeSpeaker)
    monkeypatch.setattr(voice_tts, "missing", lambda: [])
    monkeypatch.setattr(voice_tts, "why_not", lambda: "")


def _rows(w):
    return {r["k"]: r for r in w.state("audio")["rows"] if r["k"] in _svc(w)._by_rel}


def _find(w):
    w.answers.append("yes")
    assert w.call("audio.voices_find") is True
    assert "No sound is sent anywhere" in w.asked[-1]["message"]
    assert _wait(w, lambda: not w.state("audio")["voices"]["busy"] and w.state("audio")["voices"]["have"])


@pytest.mark.parametrize("mfr,era", AUDIO_MFRS)
def test_find_name_and_filter(tmp_path, ears, mfr, era):
    folder = _project(tmp_path, NAMES)
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        _open(w, folder)
        v = w.state("audio")["voices"]
        assert v["offered"] == voice_groups.offered(_svc(w).mfr) and not v["have"]
        if not v["offered"]:
            assert w.call("audio.voices_find") is False
            return
        w.call("audio.menu_action", "settype_callouts", NAMES[0], NAMES)       # whatever this maker calls them
        _find(w)
        v = w.state("audio")["voices"]
        assert [o["label"] for o in v["options"]] == ["Voice 1 (5)", "Voice 2 (4)", "Unsorted (1)"]
        assert w.call("audio.voices_pick", "2") is True
        assert set(_rows(w)) == set(NAMES[5:9])
        w.answers.append("Radio reporter")
        assert w.call("audio.voices_name") is True
        assert _rows(w)[NAMES[5]]["vo"] == "Radio reporter" and "vn" not in _rows(w)[NAMES[5]]
        assert w.call("audio.voices_pick", "") is True and set(_rows(w)) == set(NAMES)
    with web_app(tmp_path, mfr=mfr, era=era) as w:              # the name is kept with the project
        _open(w, folder)
        assert _rows(w)[NAMES[8]]["vo"] == "Radio reporter" and _rows(w)[NAMES[0]]["vo"] == "Voice 1"


def test_the_menu_moves_a_line_and_a_same_name_joins(tmp_path, ears):
    folder = _project(tmp_path, NAMES)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)
        _find(w)
        assert w.call("audio.menu_action", "voice_to_1", NAMES[9], [NAMES[9]])
        assert _rows(w)[NAMES[9]]["vo"] == "Voice 1"
        w.answers.append("Pilot")
        assert w.call("audio.menu_action", "voice_to_new", NAMES[0], NAMES[:2])
        assert [_rows(w)[n]["vo"] for n in NAMES[:3]] == ["Pilot", "Pilot", "Voice 1"]
        w.answers += ["pilot", "no"]
        assert w.call("audio.menu_action", "voice_name", NAMES[2], [NAMES[2]]) is False
        w.answers += ["pilot", "yes"]
        assert w.call("audio.menu_action", "voice_name", NAMES[2], [NAMES[2]]) is True
        assert _rows(w)[NAMES[3]]["vo"] == "Pilot"
        _find(w)                                                # what the user decided outlives a new run
        assert [_rows(w)[n]["vo"] for n in (NAMES[0], NAMES[3], NAMES[9])] == ["Pilot"] * 3


def test_a_folder_replaces_only_the_voice_shown(tmp_path, ears):
    folder = _project(tmp_path, NAMES)
    mine = tmp_path / "mine"
    for name in NAMES:
        _wav(str(mine / os.path.basename(name)))
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)
        assert w.call("audio.voices_from_folder") is False      # no voice is shown
        _find(w)
        w.call("audio.voices_pick", "2")
        w.answers += [str(mine), "yes"]
        assert w.call("audio.voices_from_folder") is True
        assert set(_sidecar(folder)["audio"]) == set(NAMES[5:9])


def test_a_stock_voice_speaks_the_lines_of_the_voice_shown(tmp_path, ears):
    folder = _project(tmp_path, NAMES)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)
        assert w.call("audio.voices_say_open") is None
        _find(w)
        w.call("audio.voices_pick", "2")
        got = w.call("audio.voices_say_open")
        assert [x["rel"] for x in got["lines"]] == NAMES[5:9] and all(x["on"] for x in got["lines"])
        assert got["lines"][0]["text"] == "Line 6"
        scratch = _svc(w)._sy["dir"]
        lines = [{"rel": x["rel"], "text": "Run for it"} for x in got["lines"][:3]]
        lines += [{"rel": NAMES[0], "text": "not this voice's"}, {"rel": NAMES[8], "text": " "}]
        assert w.call("audio.voices_say_start", lines, got["voice"], 1.0)
        assert _wait(w, lambda: not w.state("audio")["vsay"]["busy"])
        assert w.state("audio")["vsay"]["made"] == 3 and not w.state("audio")["vsay"]["error"]
        assert _wait(w, lambda: set(_sidecar(folder)["audio"]) == set(NAMES[5:8]))
        w.call("audio.voices_say_close")
        assert w.state("audio")["vsay"] is None and _wait(w, lambda: not os.path.exists(scratch))
        again = w.call("audio.voices_say_open")                 # a line that has a replacement starts unticked
        assert [x["on"] for x in again["lines"]] == [False] * 3 + [True]
        w.call("audio.voices_say_close")


def test_stopping_and_an_error_leave_the_tab_usable(tmp_path, ears, monkeypatch):
    folder = _project(tmp_path, NAMES)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)

        def broken(*a, **k):
            raise voice_groups.VoicesError("The listener stopped.")
        with monkeypatch.context() as m:
            m.setattr(voice_groups, "listen", broken)
            w.answers += ["yes", "ok"]
            assert w.call("audio.voices_find") is True
            assert _wait(w, lambda: not w.state("audio")["voices"]["busy"])
        assert w.asked[-1]["message"] == "The listener stopped." and not w.state("audio")["voices"]["have"]
        _find(w)


# --------------------------------------------------------------------- the packed apps
def test_the_packed_apps_carry_it():
    with open(os.path.join(ROOT, "installer", "pyinstaller_entry.py"), encoding="utf-8") as f:
        assert "--voice-groups-worker" in f.read()
