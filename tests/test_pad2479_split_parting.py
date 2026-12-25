"""PAD-2479: a split song's waveform parts into its two parts, once per split."""
import os
import re

import pytest

from tests.test_pad2286_split_song import REL, _split, _start, helper, ready, small  # noqa: F401 - fixtures
from tests.test_webui_audio import _open, _project, _wait
from tests.webui_harness import web_app

pytest.importorskip("numpy")
STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "pinball_decryptor", "webui", "static")


def _read(*parts):
    with open(os.path.join(STATIC, *parts), encoding="utf-8") as f:
        return f.read()


def _again(w):
    w.call("audio.split_close")
    w.call("audio.menu_action", "split", REL, [REL])
    assert _split(w)["open"] and _split(w)["state"] == "done"


def test_a_new_split_is_fresh_until_it_was_seen(tmp_path, ready):       # noqa: F811
    folder = _project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        _open(w, folder)
        _start(w)
        song = _split(w)["source"]
        assert os.path.samefile(song, os.path.join(folder, REL)) and not _split(w)["fresh"]
        assert _wait(w, lambda: _split(w)["state"] == "done")
        assert _split(w)["fresh"] is True and _split(w)["source"] == song
        # both parts' waveforms are there to draw
        for f in [song, *_split(w)["parts"].values()]:
            assert w.call("audio.levels", f)["peaks"]
        assert w.call("audio.split_seen") is True
        assert _split(w)["fresh"] is False and _split(w)["state"] == "done"
        w.call("audio.split_use", "vocals")
        assert _split(w)["fresh"] is False
        _again(w)
        assert _split(w)["fresh"] is False


def test_a_split_that_ended_behind_a_closed_window_still_parts_once(tmp_path, ready):       # noqa: F811
    folder = _project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        _open(w, folder)
        _start(w)
        w.call("audio.split_close")
        assert _wait(w, lambda: _split(w)["state"] == "done")
        assert _split(w)["open"] is False
        w.call("audio.menu_action", "split", REL, [REL])
        assert _split(w)["open"] and _split(w)["fresh"] is True
        w.call("audio.split_seen")
        _again(w)
        assert _split(w)["fresh"] is False


def test_parts_from_an_earlier_run_of_the_app_do_not_part(tmp_path, ready):       # noqa: F811
    folder = _project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        _open(w, folder)
        _start(w)
        assert _wait(w, lambda: _split(w)["state"] == "done")
    with web_app(tmp_path, mfr="stern") as w:
        _open(w, folder)
        w.call("audio.menu_action", "split", REL, [REL])
        assert _split(w)["state"] == "done" and _split(w)["fresh"] is False


def test_the_parting_moves_only_what_is_cheap_and_not_when_motion_is_reduced():
    css, js = _read("css", "tabs", "audio.css"), _read("js", "tabs", "audio.js")
    moves = re.findall(r"@keyframes aud-part[\w-]* \{(.*?)\} \}", css, re.S)
    assert len(moves) == 4
    props = set(re.findall(r"([\w-]+):", " ".join(moves)))
    assert props <= {"opacity", "transform", "border-color", "background-color"}, props
    assert 'd.fresh && song && !still() ? "wait" : ""' in js
    part = js[js.index("function SplitPart("):js.index("function SplitParts(")]
    assert "calm = still()" in part and "if (!moving || calm) return undefined;" in part
