"""PAD-1671: the video mode editor's finish pass, the parts that live in Python.

  * crash safety: the app killed at any moment loses nothing that was saved. A process making edits is really
    killed, several times over, and each time the document on disk checks, holds every change the process said it
    had saved, and its whole undo history still walks back to the first document;
  * the three ways a kill can leave the two files (history a step ahead of the document, the cursor beside it after
    an undo, the history's last line cut short) each open onto the right step with nothing thrown away;
  * the History panel's moves: any step reached in one go, and the listing;
  * versions: kept, listed, named, pruned (only the app's own), removed;
  * a shared modes file does not carry a video mode's undo history or versions.
The editor's own behaviour in the page (menus, drops, keys, sizes) is driven in the app by scripts/proof_pad1671.py.
"""
import copy
import json
import os
import random
import subprocess
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from pinball_decryptor.core.video_mode import document as D, history as H, versions as V  # noqa: E402

EXAMPLE = os.path.join(ROOT, "pinball_decryptor", "core", "video_mode", "examples", "night_harbour.json")


def _doc():
    return D.load(EXAMPLE)


def _edit(doc, n):
    """Change ``n`` of a run of edits: a place moved, and the title counting the edits made."""
    doc = copy.deepcopy(doc)
    pl = doc["phases"][0]["place"][0]
    pl["x"] = 100 + (n * 7) % 900
    pl["y"] = 100 + (n * 13) % 500
    doc["title"] = "Edit %d" % n
    return doc


# ---- killed between the two writes ---------------------------------------------------------------------------
def test_history_ahead_of_the_document_finds_its_place(tmp_path):
    """Killed after the step was written and before the document: the file is one step behind the history. Opening
    puts the cursor on the file's step; the step that was being saved is a redo away."""
    path = str(tmp_path / D.FILE_NAME)
    d0 = _doc()
    D.save(path, d0)
    h = H.History(str(tmp_path)).open(d0)
    d1 = _edit(d0, 1)
    H.save_step(h, path, d0, d1, "one")
    d2 = _edit(d1, 2)
    h.push("two", d1, d2)                         # ...and the kill, before D.save(path, d2)
    on_disk = D.load(path)
    assert on_disk == d1
    h2 = H.History(str(tmp_path)).open(on_disk)
    assert (len(h2.steps), h2.pos) == (2, 1)
    assert h2.redo_label() == "two" and h2.undo_label() == "one"
    assert h2.redo(on_disk) == d2
    assert h2.undo(h2.undo(d2)) == d0


def test_cursor_beside_the_document_after_an_undo(tmp_path):
    """Killed after an undo moved the cursor and before the document was written back."""
    path = str(tmp_path / D.FILE_NAME)
    docs = [_doc()]
    D.save(path, docs[0])
    h = H.History(str(tmp_path)).open(docs[0])
    for n in range(1, 5):
        docs.append(_edit(docs[-1], n))
        H.save_step(h, path, docs[-2], docs[-1], "edit %d" % n)
    assert h.undo(docs[4]) == docs[3]             # the cursor line is written; the kill comes before the save
    h2 = H.History(str(tmp_path)).open(D.load(path))
    assert (len(h2.steps), h2.pos) == (4, 4)      # the file still holds edit 4: that is where the cursor is
    assert h2.undo(docs[4]) == docs[3]


def test_a_last_line_cut_short_is_dropped_not_the_history(tmp_path):
    path = str(tmp_path / D.FILE_NAME)
    docs = [_doc()]
    D.save(path, docs[0])
    h = H.History(str(tmp_path)).open(docs[0])
    for n in range(1, 4):
        docs.append(_edit(docs[-1], n))
        H.save_step(h, path, docs[-2], docs[-1], "edit %d" % n)
    with open(h.path, "a", encoding="utf-8", newline="\n") as f:
        f.write('{"label":"edit 4","ops":[{"p":["title"],"a":"Edit 3","b":"Ed')       # torn mid-line
    h2 = H.History(str(tmp_path)).open(D.load(path))
    assert (len(h2.steps), h2.pos) == (3, 3)
    with open(h2.path, encoding="utf-8") as f:
        assert all(json.loads(line) for line in f if line.strip())                    # the file is whole again
    doc = docs[3]
    for n in (2, 1, 0):
        doc = h2.undo(doc)
        assert doc == docs[n]


def test_a_document_changed_by_something_else_still_starts_afresh(tmp_path):
    path = str(tmp_path / D.FILE_NAME)
    d0 = _doc()
    D.save(path, d0)
    h = H.History(str(tmp_path)).open(d0)
    d1 = _edit(d0, 1)
    H.save_step(h, path, d0, d1, "one")
    other = _edit(d1, 99)
    D.save(path, other)                            # not the editor: no step for it
    h2 = H.History(str(tmp_path)).open(D.load(path))
    assert (len(h2.steps), h2.pos) == (0, 0)


def test_a_change_that_does_not_check_leaves_no_step(tmp_path):
    path = str(tmp_path / D.FILE_NAME)
    d0 = _doc()
    D.save(path, d0)
    h = H.History(str(tmp_path)).open(d0)
    bad = copy.deepcopy(d0)
    bad["phases"][0]["place"][0]["thing"] = "no such thing"
    with pytest.raises(D.VideoModeError):
        H.save_step(h, path, d0, bad, "bad")
    assert not h.steps and D.load(path) == d0


# ---- really killed, mid-edit -----------------------------------------------------------------------------------
CHILD = r'''
import copy, sys
sys.path.insert(0, %r)
from pinball_decryptor.core.video_mode import document as D, history as H
mode_dir, start = sys.argv[1], int(sys.argv[2])
path = mode_dir + "/" + D.FILE_NAME
doc = D.load(path)
hist = H.History(mode_dir).open(doc)
n = start
while True:
    n += 1
    after = copy.deepcopy(doc)
    pl = after["phases"][0]["place"][0]
    pl["x"] = 100 + (n * 7) %% 900
    pl["y"] = 100 + (n * 13) %% 500
    after["title"] = "Edit %%d" %% n
    H.save_step(hist, path, doc, after, "edit %%d" %% n)
    doc = after
    sys.stdout.write("%%d\n" %% n)
    sys.stdout.flush()
'''


def test_killed_mid_edit_nothing_saved_is_lost(tmp_path):
    """A process editing flat out is killed (not asked to stop) eight times. Every time: the document checks, it
    holds at least every edit the process had said was saved, the history still has every step, and undoing from
    where the file is walks all the way back to the first document."""
    mode_dir = str(tmp_path)
    path = os.path.join(mode_dir, D.FILE_NAME)
    first = _doc()
    D.save(path, first)
    child = tmp_path / "child.py"
    child.write_text(CHILD % ROOT, encoding="utf-8")
    rng = random.Random(1671)
    said = 0                                           # the last edit a child said it had saved
    for round_no in range(8):
        proc = subprocess.Popen([sys.executable, str(child), mode_dir, str(said)], stdout=subprocess.PIPE, text=True)
        want = said + rng.randrange(4, 40)
        deadline = time.time() + 60
        while said < want and time.time() < deadline:
            line = proc.stdout.readline()
            if not line:
                break
            said = int(line)
        time.sleep(rng.random() * 0.02)                 # somewhere inside the next edit or two
        proc.kill()
        rest = proc.stdout.read()
        proc.wait()
        if rest.strip():
            said = max(said, int(rest.split()[-1]))
        assert said >= want, "the child stopped by itself"
        doc = D.load(path)                              # checks, or raises
        on_disk = int(doc["title"].split()[1])
        assert on_disk >= said, "round %d: edit %d was said saved, the file holds %d" % (round_no, said, on_disk)
        assert not os.path.exists(path + ".part") or D.load(path) == doc
        h = H.History(mode_dir).open(doc)
        assert len(h.steps) >= on_disk and h.pos == on_disk, (round_no, len(h.steps), h.pos, on_disk)
        back = doc
        for _ in range(h.pos):
            back = h.undo(back)
        assert back == first
        # and forward again to where the file is, for the next round to carry on from
        assert h.goto(back, on_disk) == doc
        said = on_disk


# ---- the History panel -------------------------------------------------------------------------------------------
def test_goto_reaches_any_step_in_one_go(tmp_path):
    path = str(tmp_path / D.FILE_NAME)
    docs = [_doc()]
    D.save(path, docs[0])
    h = H.History(str(tmp_path)).open(docs[0])
    for n in range(1, 31):
        docs.append(_edit(docs[-1], n))
        H.save_step(h, path, docs[-2], docs[-1], "edit %d" % n)
    rng = random.Random(7)
    doc = docs[30]
    for _ in range(60):
        to = rng.randrange(0, 31)
        got = h.goto(doc, to)
        if to == h.pos and got is None:
            continue
        assert got == docs[to] and h.pos == to
        doc = got
    assert h.goto(doc, 99) is None and h.goto(doc, -1) is None
    rows = h.listing()
    assert [r["n"] for r in rows] == list(range(1, 31)) and rows[4]["label"] == "edit 5"
    assert all(r["t"] > 1_600_000_000 for r in rows)
    assert [r["n"] for r in h.listing(limit=5)] == [26, 27, 28, 29, 30]
    # the cursor's place survives a reload
    h2 = H.History(str(tmp_path)).open(doc)
    assert h2.pos == h.pos and len(h2.steps) == 30


# ---- versions ----------------------------------------------------------------------------------------------------
def test_versions_keep_list_name_remove(tmp_path):
    mode_dir = str(tmp_path)
    d0 = _doc()
    assert V.listing(mode_dir) == []
    a = V.keep(mode_dir, d0, "  Before   the boss  ")
    assert a["name"] == "Before the boss" and not a["auto"] and a["same"]
    d1 = _edit(d0, 1)
    b = V.keep(mode_dir, d1, auto=True)
    assert b["auto"] and V.keep(mode_dir, d1, auto=True) is None        # the same document: not kept twice
    rows = V.listing(mode_dir, d1)
    assert [r["id"] for r in rows] == [b["id"], a["id"]]
    assert [r["same"] for r in rows] == [True, False]
    assert rows[1]["phases"] == len(d0["phases"]) and rows[1]["things"] > 0
    assert V.load(mode_dir, a["id"])["doc"] == d0 and V.load(mode_dir, b["id"])["doc"] == d1
    assert V.load(mode_dir, "../../etc") is None and V.load(mode_dir, "12345") is None
    assert V.rename(mode_dir, b["id"], "Named now")
    assert not V.listing(mode_dir)[0]["auto"]                           # a named version is one to keep
    assert V.remove(mode_dir, a["id"]) and not V.remove(mode_dir, a["id"])
    assert [r["name"] for r in V.listing(mode_dir)] == ["Named now"]
    assert V.label({"name": "X", "t": 0}) == "X" and V.label({"name": "", "t": 86400 * 365})


def test_only_the_apps_own_versions_are_pruned(tmp_path, monkeypatch):
    mode_dir = str(tmp_path)
    monkeypatch.setattr(V, "AUTO_KEEP", 3)
    doc = _doc()
    V.keep(mode_dir, doc, "Mine")
    for n in range(1, 7):
        doc = _edit(doc, n)
        assert V.keep(mode_dir, doc, auto=True)
    rows = V.listing(mode_dir)
    assert len([r for r in rows if r["auto"]]) == 3 and [r["name"] for r in rows if not r["auto"]] == ["Mine"]
    assert V.load(mode_dir, rows[0]["id"])["doc"]["title"] == "Edit 6"


def test_a_broken_version_file_is_passed_over(tmp_path):
    mode_dir = str(tmp_path)
    V.keep(mode_dir, _doc(), "Good")
    with open(os.path.join(mode_dir, V.DIR_NAME, "1.json"), "w", encoding="utf-8") as f:
        f.write('{"v": 1, "doc": ')
    with open(os.path.join(mode_dir, V.DIR_NAME, "notes.txt"), "w", encoding="utf-8") as f:
        f.write("mine")
    assert [r["name"] for r in V.listing(mode_dir)] == ["Good"]


# ---- through the tab's own calls -------------------------------------------------------------------------------------
JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs")


def _project(tmp_path, doc=None):
    project = tmp_path / "proj"
    md = project / "modes" / "edit-me"
    md.mkdir(parents=True)
    if doc is None:
        doc = D.new("edit-me", "Edit me")
        doc["assets"]["pictures"] = json.load(open(EXAMPLE, encoding="utf-8"))["assets"]["pictures"]
        doc["things"] = [{"id": "boat", "picture": "boat", "team": "player"}]
        doc["phases"][0]["place"] = [{"thing": "boat", "x": 100, "y": 100}]
    D.save(str(md / D.FILE_NAME), doc)
    return project, md, doc


def _open(w, project):
    w.run(lambda: w.window.write_assets_var.set(str(project)))
    w.drain()
    assert w.call("vmodes.refresh") is True
    return w.call("vmodes.edit_open")


def _moved(doc, x):
    d = copy.deepcopy(doc)
    d["phases"][0]["place"][0]["x"] = x
    return d


def test_history_panel_moves_through_the_tab(tmp_path):
    """The panel's calls: the steps listed, any step reached in one call (the file follows), and a kill between the
    history's write and the file's leaves the tab opening onto the step the file holds."""
    from tests.webui_harness import web_app
    project, md, d0 = _project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        info = _open(w, project)
        assert info["ok"] and info["pack"]
        docs = [info["doc"]]
        for n in range(1, 7):
            docs.append(_moved(docs[-1], 100 + n * 10))
            assert w.call("vmodes.edit_commit", docs[-1], "Move %d" % n)["ok"]
        h = w.call("vmodes.edit_history")
        assert [x["label"] for x in h["steps"]] == ["Move %d" % n for n in range(1, 7)] and h["pos"] == 6
        r = w.call("vmodes.edit_goto", 2)
        assert r["ok"] and r["doc"] == docs[2] and r["history"]["pos"] == 2 and r["pack"]
        assert D.load(str(md / D.FILE_NAME)) == docs[2]
        assert w.call("vmodes.edit_goto", 6)["doc"] == docs[6]
        assert w.call("vmodes.edit_goto", 6)["ok"] is False and w.call("vmodes.edit_goto", 99)["ok"] is False
        assert w.call("vmodes.edit_goto", "x")["ok"] is False
        assert w.call("vmodes.edit_goto", 0)["doc"] == docs[0]
        assert w.call("vmodes.edit_redo")["doc"] == docs[1]


def test_versions_through_the_tab(tmp_path):
    """Opening the editor keeps how the mode was; a version kept by hand is gone back to as one more undo step; a
    version whose picture file has gone still comes back, and says so."""
    from tests.webui_harness import web_app
    project, md, d0 = _project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        info = _open(w, project)
        h = w.call("vmodes.edit_history")
        assert len(h["versions"]) == 1 and h["versions"][0]["auto"] and h["versions"][0]["same"]
        d1 = _moved(info["doc"], 400)
        assert w.call("vmodes.edit_commit", d1, "Move")["ok"]
        k = w.call("vmodes.edit_version_keep", "Before the wreck")
        assert k["ok"] and k["version"]["name"] == "Before the wreck" and [v["name"] for v in k["versions"]][0] == "Before the wreck"
        d2 = copy.deepcopy(d1)
        d2["phases"][0]["place"] = []
        d2["title"] = "Wrecked"
        assert w.call("vmodes.edit_commit", d2, "Wreck it")["ok"]
        vid = k["version"]["id"]
        r = w.call("vmodes.edit_version_restore", vid)
        assert r["ok"] and r["doc"] == d1 and r["history"]["undo_label"] == "Go back to: Before the wreck"
        assert D.load(str(md / D.FILE_NAME)) == d1
        assert w.call("vmodes.edit_version_restore", vid)["ok"] is False          # it is that version already
        assert w.call("vmodes.edit_undo")["doc"] == d2                             # going back is itself undone
        assert w.call("vmodes.edit_version_restore", "777")["ok"] is False
        assert w.call("vmodes.edit_version_rename", vid, "Renamed")["versions"][0]["name"] == "Renamed"
        auto = [v for v in w.call("vmodes.edit_history")["versions"] if v["auto"]][0]
        assert w.call("vmodes.edit_version_remove", auto["id"])["ok"]
        assert [v["name"] for v in w.call("vmodes.edit_history")["versions"]] == ["Renamed"]


def test_dropped_files_become_pictures_things_and_sounds(tmp_path):
    """What the page's drop handler asks for, with the paths the app window would hand in: pictures (a numbered run
    as one), placed as things where they were dropped, as one undo step; what is not art is named, not brought in."""
    from PIL import Image
    from tests.webui_harness import web_app
    project, md, d0 = _project(tmp_path)
    drops = tmp_path / "drops"
    drops.mkdir()
    for name, size in (("gull.png", (40, 30)), ("flare_1.png", (16, 16)), ("flare_2.png", (16, 16)), ("flare_3.png", (16, 16))):
        Image.new("RGBA", size, (200, 40, 40, 255)).save(str(drops / name))
    (drops / "notes.txt").write_text("not art", encoding="utf-8")
    with web_app(tmp_path, mfr="stern") as w:
        info = _open(w, project)
        base = copy.deepcopy(info["doc"])            # the harness hands back the tab's own object: keep a copy
        n_pics = len(base["assets"]["pictures"])
        tab = w.window._by_ns["vmodes"]
        paths = [str(drops / n) for n in ("gull.png", "flare_2.png", "flare_1.png", "flare_3.png", "notes.txt")]
        r = w.run(lambda: tab._drop_paths(paths, "main", 300, 200))
        assert r["ok"] and r["added"] == ["gull", "flare"], r
        assert r["skipped"] == [{"name": "notes.txt", "why": "not a picture, a GIF, a video or a sound"}]
        doc = r["doc"]
        assert len(doc["assets"]["pictures"]) == n_pics + 2
        assert [p for p in doc["assets"]["pictures"] if p["id"] == "flare"][0]["frames"] == 3
        assert doc["phases"][0]["place"][-2:] == [{"thing": "gull", "x": 300.0, "y": 200.0}, {"thing": "flare", "x": 324.0, "y": 224.0}]
        assert r["placed"] == [1, 2] and r["pack"] and r["pictures"]
        assert r["history"]["undo_label"] == "Drop 2 pictures onto the stage"
        assert w.call("vmodes.edit_undo")["doc"] == base                           # the whole drop is one step
        # onto Assets (no place): pictures only
        r = w.run(lambda: tab._drop_paths([str(drops / "gull.png")]))
        assert r["ok"] and r["added"] == ["gull"] and r["placed"] == [] and r["doc"]["phases"][0]["place"] == base["phases"][0]["place"]
        # nothing usable: refused, in words, nothing changed
        before = D.load(str(md / D.FILE_NAME))
        r = w.run(lambda: tab._drop_paths([str(drops / "notes.txt")], "main", 10, 10))
        assert r["ok"] is False and "Nothing dropped could be brought in." in r["problems"] and D.load(str(md / D.FILE_NAME)) == before
        # a browser has no window to say where the files live: said, not guessed
        r = w.call("vmodes.drop_art", ["gull.png"], "main", 10, 10)
        assert r["ok"] is False and "could not tell where the dropped files are" in r["problems"][0]


def test_a_mode_too_big_for_a_machine_opens_and_can_be_cut_down(tmp_path):
    """100 phases and 2000 placed things: more than the engine holds. The editor's open still answers (no pack, the
    reasons, the stage's size and the engine), a change that leaves it too big is kept, and one that brings it within
    the limits compiles again. A mode that compiles is still never let slip into one that does not."""
    sys.path.insert(0, os.path.join(ROOT, "tests", "data", "video_mode"))
    from make_big_project import big_doc
    from tests.webui_harness import web_app
    big = big_doc(100, 20, "edit-me", "Edit me")
    project, md, _ = _project(tmp_path, big)
    with web_app(tmp_path, mfr="stern") as w:
        info = _open(w, project)
        assert info["ok"] and info["pack"] is None and info["stage"] == [1360, 768] and info["engine_wasm"].endswith("vm_engine.wasm")
        assert any("100 phases" in p for p in info["problems"]) and any("2000 placed things" in p for p in info["problems"])

        def cut(doc, n):
            d = copy.deepcopy(doc)
            keep = {p["id"] for p in d["phases"][:n]}
            d["phases"] = d["phases"][:n]
            d["flow"]["cards"] = [c for c in d["flow"]["cards"] if c["card"] != "phase" or c["phase"] in keep]
            ids = {c["id"] for c in d["flow"]["cards"]}
            for c in d["flow"]["cards"]:
                if c.get("won") and c["won"] not in ids:
                    c["won"] = "e_won"
            return d
        r = w.call("vmodes.edit_commit", cut(info["doc"], 60), "Cut to 60")
        assert r["ok"] and r["pack"] is None and any("60 phases" in p for p in r["problems"])      # kept, still too big
        r = w.call("vmodes.edit_commit", cut(info["doc"], 30), "Cut to 30")
        assert r["ok"] and r["pack"] and not r["problems"]
        assert len(D.load(str(md / D.FILE_NAME))["phases"]) == 30
        r = w.call("vmodes.edit_commit", cut(info["doc"], 60), "Back to 60")
        assert r["ok"] is False and any("60 phases" in p for p in r["problems"])                   # refused: it compiled
        assert w.call("vmodes.edit_undo")["ok"] and w.call("vmodes.edit_undo")["ok"]               # and every cut undoes
        assert len(D.load(str(md / D.FILE_NAME))["phases"]) == 100


def test_the_biggest_mode_a_machine_holds_stays_quick():
    """32 phases, 1024 placed things: checked, compiled, saved and one change diffed in well under the time a frame
    budget would notice (the app's own numbers are in docs/plans/video_mode_maker.md, section 9)."""
    import tempfile
    sys.path.insert(0, os.path.join(ROOT, "tests", "data", "video_mode"))
    from make_big_project import big_doc
    from pinball_decryptor.core.video_mode import compiler as C
    doc = big_doc(32, 32)
    assert sum(len(p["place"]) for p in doc["phases"]) == 1024 and D.check(doc) == []
    with tempfile.TemporaryDirectory() as td:
        t0 = time.perf_counter()
        comp = C.compile_doc(doc, td)
        D.save(os.path.join(td, D.FILE_NAME), doc)
        after = _edit(doc, 3)
        h = H.History(td).open(doc)
        H.save_step(h, os.path.join(td, D.FILE_NAME), doc, after, "move")
        took = time.perf_counter() - t0
    assert comp.ok, comp.problems
    assert len(h.steps[0]["ops"]) <= 3                      # a moved thing costs a few numbers, not the document
    assert took < 2.0, took


def test_a_shared_modes_file_leaves_the_working_files_at_home(tmp_path):
    import zipfile
    from pinball_decryptor.plugins.stern import mode_project as MP
    project, md, doc = _project(tmp_path)
    h = H.History(str(md)).open(doc)
    H.save_step(h, str(md / D.FILE_NAME), doc, _moved(doc, 300), "move")
    V.keep(str(md), doc, "Kept")
    (md / (D.FILE_NAME + ".part")).write_text("{", encoding="utf-8")
    assert os.path.isfile(h.path) and os.path.isdir(md / V.DIR_NAME)
    z = tmp_path / "pad_modes.zip"
    assert MP.export_modes(str(project), str(z)) == ["edit-me"]
    names = zipfile.ZipFile(z).namelist()
    assert "modes/edit-me/video_mode.json" in names
    assert not [n for n in names if "/." in n or n.endswith(".part")], names


# ---- the page's own files --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["vmodes_more.js", "vmodes_story.js", "vmodes_timeline.js", "vmodes_rules.js", "vmodes_sound.js"])
def test_browser_modules_parse(tmp_path, name):
    import shutil
    node = shutil.which("node")
    if not node:
        pytest.skip("no Node")
    mod = tmp_path / (name[:-3] + ".mjs")
    mod.write_text(open(os.path.join(JS, name), encoding="utf-8").read(), encoding="utf-8")
    r = subprocess.run([node, "--check", str(mod)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr


def test_the_page_keeps_what_the_finish_pass_put_in():
    edit = open(os.path.join(JS, "vmodes_edit.js"), encoding="utf-8").read()
    for keys in ("F5 / Shift F5", "Ctrl H", "Right-click / Shift F10", "F6 / Shift F6", "Drop files from a folder"):
        assert '["%s"' % keys in edit, keys
    assert "onContextMenu=${stageMenu}" in edit and "this.adopt(r.doc)" in edit
    tab = open(os.path.join(JS, "vmodes.js"), encoding="utf-8").read()
    # the page's undo keys are a hook: it must come before the page's early returns, or its listener outlives them
    assert tab.index("// PAD-1667: undo / redo on the tab too") < tab.index("if (playing && canPlay) {")
    for name in ("vmodes_story.js", "vmodes_timeline.js", "vmodes_hud.js", "vmodes.js"):
        assert "onContextMenu" in open(os.path.join(JS, name), encoding="utf-8").read(), name
    css = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "css", "tabs", "vmodes.css"), encoding="utf-8").read()
    assert "container: vme / inline-size" in css and "@container vme (max-width: 1500px)" in css


def test_the_starter_cards_bring_their_own_stylesheet():
    """New video mode on the Video modes tab draws the starter cards. Their styles were in the Modes tab's sheet, which
    that tab does not load, so the window came up with bare, unstyled cards unless the Modes tab had been opened first.
    The module that draws the cards loads their sheet itself."""
    static = os.path.join(ROOT, "pinball_decryptor", "webui", "static")
    js = open(os.path.join(static, "js", "tabs", "modes_new.js"), encoding="utf-8").read()
    assert '"/static/css/tabs/starters.css"' in js and "export function StarterCards" in js
    sheet = open(os.path.join(static, "css", "tabs", "starters.css"), encoding="utf-8").read()
    for rule in (".nmw-starters {", ".nmw-starter {", ".nmw-starter.on {", ".nmw-starter-pic img {", ".nmw-starter-phase {"):
        assert rule in sheet, rule
    assert ".nmw-starter {" not in open(os.path.join(static, "css", "tabs", "modes.css"), encoding="utf-8").read()
    # every class the cards use has a rule in the sheet they bring
    import re
    used = set(re.findall(r"nmw-starter[a-z-]*", js[js.index("export function StarterCards"):]))
    assert used and all("." + c in sheet for c in used), sorted(c for c in used if "." + c not in sheet)

