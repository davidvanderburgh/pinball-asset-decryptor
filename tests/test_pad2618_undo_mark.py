"""PAD-2618: undo you can see. An undo or a redo names what it changed ({seq, keys}), on every tab, and the page scrolls to
it and marks it through one helper (core/undomark.js). Images, Text and Audio got their Undo and Redo here too. The page
itself is driven in a browser by scripts/shot_pad2618.py."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.webui_harness import web_app

PIL = pytest.importorskip("PIL.Image")
REPO = Path(__file__).resolve().parents[1]
JS = REPO / "pinball_decryptor" / "webui" / "static" / "js"


# ------------------------------------------------------------------ the page's helper
def node(script):
    if not shutil.which("node"):
        pytest.skip("needs node")
    src = (JS / "core" / "undomark.js").read_text(encoding="utf-8")
    src = re.sub(r"^import .*$", "", src, flags=re.M).replace("export ", "")
    r = subprocess.run(["node", "--input-type=module"], input=src + "\n" + script, capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-1500:]
    return json.loads(r.stdout)


def test_each_undo_is_shown_once_and_an_old_one_not_at_all():
    assert node("""const f = freshSeq();
      console.log(JSON.stringify([undefined, { seq: 4 }, { seq: 4 }, { seq: 5 }, { seq: 5 }, { seq: 6 }].map((t) => f(t))));""") \
        == [False, False, False, True, False, True]


def test_a_row_in_view_is_not_scrolled_and_one_out_of_view_goes_to_the_middle():
    assert node("""console.log(JSON.stringify([scrollFor(100, 30, 0, 400), scrollFor(3000, 30, 0, 400), scrollFor(0, 30, 900, 400),
      scrollFor(385, 30, 0, 400, 24)]));""") == [None, 2815, 0, 212]


@pytest.mark.parametrize("before,after,want", [
    ({"scripts": [{"do": [{"op": "a", "n": 1}, {"op": "b"}]}]}, {"scripts": [{"do": [{"op": "a", "n": 2}, {"op": "b"}]}]},
     [["scripts", 0, "do", 0]]),                                                                             # a setting
    ({"scripts": [{"do": [{"op": "a"}, {"op": "b"}]}]}, {"scripts": [{"do": [{"op": "a"}, {"op": "x"}, {"op": "b"}]}]},
     [["scripts", 0, "do", 1]]),                                                                             # put in
    ({"scripts": [{"do": [{"op": "a"}, {"op": "x"}, {"op": "b"}]}]}, {"scripts": [{"do": [{"op": "a"}, {"op": "b"}]}]},
     [["scripts", 0, "do", 1]]),                                                                             # taken out
    ({"scripts": [{"do": [{"op": "if", "then": [{"op": "a", "n": 1}]}]}]}, {"scripts": [{"do": [{"op": "if", "then": [{"op": "a", "n": 3}]}]}]},
     [["scripts", 0, "do", 0, "then", 0]]),                                                                  # inside an If
    ({"name": "A", "scripts": []}, {"name": "B", "scripts": []}, [["name"]]),
    ({"scripts": [{"do": [{"op": "a"}]}]}, {"scripts": [{"do": [{"op": "a"}]}]}, []),
])
def test_what_an_undo_of_a_document_changed(before, after, want):
    assert node("console.log(JSON.stringify(changedPaths(%s, %s)));" % (json.dumps(before), json.dumps(after))) == want


def test_every_tab_uses_the_one_helper():
    for name in ("audio", "video", "images", "text"):
        src = (JS / "tabs" / (name + ".js")).read_text(encoding="utf-8")
        assert "mark=${s.undo_mark}" in src and '<${UndoButtons} ns="%s"' % name in src, name
    for name in ("color", "modes_blocks", "text_scenes", "godot_scenes", "ap_screens", "svcmenu", "practice_map", "vmodes_edit"):
        assert "core/undomark.js" in (JS / "tabs" / (name + ".js")).read_text(encoding="utf-8"), name
    css = (REPO / "pinball_decryptor/webui/static/css/app.css").read_text(encoding="utf-8")
    assert re.search(r"html\.still \[data-undone\] \{ animation: none", css)
    assert re.search(r"prefers-reduced-motion: reduce\) \{ \[data-undone\] \{ animation: none", css)


# ------------------------------------------------------------------ the tabs
class Tab:
    """One tab of the app, with what its last undo or redo named."""

    def __init__(self, w, ns):
        self.w, self.ns = w, ns
        self.svc = w.window.service(ns)

    def st(self):
        self.w.drain()
        return self.w.state(self.ns)

    def go(self, redo=False):
        """Undo or redo; the rows it named."""
        seq = self.st()["undo_mark"]["seq"]
        assert self.w.call(self.ns + ".undo", redo) is True
        m = self.st()["undo_mark"]
        assert m["seq"] == seq + 1 and m["redo"] is redo
        return m["keys"]

    def words(self):
        u = self.st()["undo"]
        return u["undo"], u["redo"]


def _staged(folder, part):
    from pinball_decryptor.core import staged_changes
    return staged_changes.load(folder).get(part) or {}


A1, A2, A3 = "audio/idx0001 - Jackpot.wav", "audio/idx0002.wav", "audio/idx0003 - music loop.wav"


@pytest.fixture
def audio(tmp_path):
    from tests import test_webui_audio as T
    folder = T._project(tmp_path)
    for n in ("a", "b"):
        T._wav(str(tmp_path / (n + ".wav")), seconds=0.3)
    with web_app(tmp_path, mfr="ap") as w:
        T._open(w, folder)
        t = Tab(w, "audio")
        t.folder, t.rep, t.rep2 = folder, str(tmp_path / "a.wav"), str(tmp_path / "b.wav")

        def pick(rel, path):
            w.answers.append(path)
            w.call("audio.choose", rel)
            t.st()
        t.pick = pick
        yield t


def test_audio_picks_and_clears_undo_and_redo(audio):
    t = audio
    assert t.words() == ("", "") and t.w.call("audio.undo") is False
    t.pick(A2, t.rep)
    assert t.words() == ("the pick for idx0002.wav", "")
    t.pick(A2, t.rep2)
    t.pick(A3, t.rep)
    assert t.go() == [A3] and _staged(t.folder, "audio") == {A2: t.rep2}
    assert t.go() == [A2] and _staged(t.folder, "audio") == {A2: t.rep}
    assert t.go(True) == [A2] and _staged(t.folder, "audio") == {A2: t.rep2}
    t.w.answers.append("yes")
    t.w.call("audio.clear_all")
    assert not _staged(t.folder, "audio") and t.words()[1] == ""         # a new change ends the redo
    assert t.go() == [A2] and _staged(t.folder, "audio") == {A2: t.rep2}


def test_audio_a_volume_drag_is_one_step(audio):
    t = audio
    t.pick(A1, t.rep)
    for v in (1, 2, 3):
        t.w.call("audio.set_level", A1, v)
    before = dict(t.svc._level)
    assert before
    assert t.go() == [A1] and not t.svc._level and _staged(t.folder, "audio") == {A1: t.rep}
    assert t.go(True) == [A1] and dict(t.svc._level) == before


def test_audio_a_row_the_filter_hides_is_shown_again(audio):
    t = audio
    t.pick(A2, t.rep)
    t.w.run(lambda: t.svc.audio_search_var.set("jackpot") if hasattr(t.svc, "audio_search_var") else t.svc.set(search="jackpot"))
    t.w.call("ui.set", "audio", "search", "jackpot")
    assert A2 not in [r["k"] for r in t.st()["rows"]]
    assert t.go() == [A2]
    assert A2 in [r["k"] for r in t.st()["rows"]]


def test_audio_boxes_undo(audio):
    t = audio
    was = t.st()["trim"]
    t.w.call("audio.set_trim", not was)
    assert t.go() == ["box:trim"] and t.st()["trim"] is was
    assert t.go(True) == ["box:trim"] and t.st()["trim"] is (not was)


def test_another_project_has_its_own_steps(audio, tmp_path):
    t = audio
    t.pick(A2, t.rep)
    other = tmp_path / "two"
    shutil.copytree(t.folder, str(other))
    os.remove(str(other / ".pad_changes.json")) if (other / ".pad_changes.json").exists() else None
    from tests.test_webui_audio import _open
    _open(t.w, str(other))
    assert t.words() == ("", "")


@pytest.fixture
def images(tmp_path):
    from tests import test_webui_images as T
    folder = str(T._project(tmp_path)[0])
    for n, c in (("a", (1, 2, 3)), ("b", (9, 8, 7))):
        PIL.new("RGB", (64, 32), c).save(str(tmp_path / (n + ".png")))
    with web_app(tmp_path, mfr="stern") as w:
        T._set_folder(w, folder)
        w.call("ui.select_tab", "images")
        w.call("images.scan")
        T._wait(w, T._settled)
        t = Tab(w, "images")
        t.folder, t.rep, t.rep2, t.T = folder, str(tmp_path / "a.png"), str(tmp_path / "b.png"), T

        def pick(rel, path):
            w.answers.append(path)
            w.call("images.choose", rel)
            t.st()
        t.pick = pick
        yield t


def test_images_picks_and_clears_undo_and_redo(images):
    t, one, two = images, images.T.PLAIN, images.T.BANNER
    t.pick(one, t.rep)
    t.pick(two, t.rep2)
    assert set(_staged(t.folder, "image")) == {one, two}
    assert t.go() == [two] and set(_staged(t.folder, "image")) == {one}
    assert t.go() == [one] and not _staged(t.folder, "image")
    assert t.words()[0] == "" and t.words()[1]
    assert t.go(True) == [one] and _staged(t.folder, "image")[one] == t.rep
    t.w.call("images.clear_one", one)
    assert not _staged(t.folder, "image")
    assert t.go() == [one] and _staged(t.folder, "image")[one] == t.rep


@pytest.fixture
def text(tmp_path):
    from pinball_decryptor.core import text_manifest
    from tests import test_webui_text as T
    folder = str(tmp_path / "proj")
    os.makedirs(folder)
    text_manifest.save(folder, [{"path": "/g/%s/scene.radium" % ("a" * 20), "original": "LINE NUMBER %d" % i,
                                 "replacement": ""} for i in range(60)])
    with web_app(tmp_path, mfr="stern") as w:
        T._open(w, folder)
        t = Tab(w, "text")
        t.T, t.folder = T, folder
        t.new = lambda: [r["replacement"] for r in text_manifest.load(folder) if r["replacement"]]
        yield t


def test_text_edits_undo_and_redo(text):
    t = text
    t.w.call("text.select", t.T._row_index(t.w, "LINE NUMBER 50"))
    t.w.call("text.apply", "NEW WORDS")
    assert t.new() == ["NEW WORDS"]
    keys = t.go()
    assert len(keys) == 1 and not t.new()
    assert t.go(True) == keys and t.new() == ["NEW WORDS"]
    t.w.call("text.replace_apply", "NUMBER 1", "NO 1", False)
    n = len(t.new())
    assert n > 5
    assert len(t.go()) == n - 1 and t.new() == ["NEW WORDS"]


def test_color_names_the_controls(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    from tests.test_pad354_color_undo import _open
    with web_app(tmp_path, mfr="stern") as w:
        _open(w, proj)
        w.call("color.set_params", {"gamma": [1.0, 1.0, 0.7]})
        t = Tab(w, "color")
        t.st()
        w.call("color.undo")
        a = t.st()["undo_mark"]
        w.call("color.undo", True)
        b = t.st()["undo_mark"]
        assert "gamma.2" in a["keys"] and a["keys"] == b["keys"] and b["seq"] == a["seq"] + 1
