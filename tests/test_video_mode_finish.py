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
