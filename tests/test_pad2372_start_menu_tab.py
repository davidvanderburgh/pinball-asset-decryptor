"""PAD-2372: the Start menu tab over a title's title.cfg: the practice menu's lines moved, put in folders, renamed and
left off, on every maker that keeps its modes there; and the preview, which walks the menu as the machine does."""
import json
import os
import random
import shutil
import subprocess

import pytest

from pinball_decryptor.core import practice_layout as PL
from pinball_decryptor.plugins import title_store as TS
from tests.test_pad2370_title_tabs import _ports, preview_on       # noqa: F401 - a fixture

MJ = TS.checker()
JS = os.path.join(os.path.dirname(TS.__file__), "..", "webui", "static", "js", "core", "menu_walk.js")
CANDS = [("mode", "1_a", "ALPHA"), ("mode", "2_b", "BRAVO"), ("mode", "3_c", "CHARLIE"), ("mode", "4_d", "DELTA")]


def _rows(*lines, cands=CANDS, group=False):
    return PL.editable(PL.rows(MJ, "\n".join(lines)), cands, group)


def _short(rows):
    return ["%s%s%s" % ("." * r["depth"], "-" if r["hide"] else "", r["name"] or r["label"]) for r in rows]


FOLDER = ("0 mode 1_a", "0 folder | F", "1 mode 2_b", "1 mode 3_c", "0 mode 4_d")


def test_no_rows_is_the_whole_menu():
    assert _short(_rows()) == ["ALPHA", "BRAVO", "CHARLIE", "DELTA"]
    assert [i["label"] for i in PL.resolve(_rows(), CANDS)] == [i["label"] for i in PL.resolve([], CANDS)]


def test_moving_a_line_and_a_folder():
    r = _rows(*FOLDER)
    assert _short(r) == ["ALPHA", "F", ".BRAVO", ".CHARLIE", "DELTA"]
    assert _short(PL.move(r, "mode:1_a", "folder:f", True)) == ["F", ".ALPHA", ".BRAVO", ".CHARLIE", "DELTA"]
    assert _short(PL.move(r, "mode:4_d", "mode:3_c", False)) == ["ALPHA", "F", ".BRAVO", ".DELTA", ".CHARLIE"]
    assert _short(PL.move(r, "folder:f", "mode:4_d", True)) == ["ALPHA", "DELTA", "F", ".BRAVO", ".CHARLIE"]
    assert _short(PL.move(r, "folder:f", "mode:1_a", False)) == ["F", ".BRAVO", ".CHARLIE", "ALPHA", "DELTA"]
    with pytest.raises(ValueError):
        PL.move(r, "folder:f", "mode:3_c", True)


def test_the_arrow_buttons():
    r = _rows(*FOLDER)
    assert _short(PL.step(r, "mode:4_d", -1)) == ["ALPHA", "DELTA", "F", ".BRAVO", ".CHARLIE"]
    assert _short(PL.step(r, "mode:1_a", 1)) == ["F", ".BRAVO", ".CHARLIE", "ALPHA", "DELTA"]
    assert _short(PL.step(r, "mode:3_c", 1)) == ["ALPHA", "F", ".BRAVO", "CHARLIE", "DELTA"]
    assert _short(PL.step(r, "mode:2_b", -1)) == ["ALPHA", "BRAVO", "F", ".CHARLIE", "DELTA"]
    assert PL.step(r, "mode:1_a", -1) == r and PL.step(r, "mode:4_d", 1) == r
    assert _short(PL.into(r, "mode:4_d")) == ["ALPHA", "F", ".BRAVO", ".CHARLIE", ".DELTA"]
    assert _short(PL.out_of(r, "mode:2_b")) == ["ALPHA", "F", ".CHARLIE", "BRAVO", "DELTA"]
    for bad in (lambda: PL.into(r, "mode:1_a"), lambda: PL.out_of(r, "mode:1_a"), lambda: PL.step(r, "mode:9", 1)):
        with pytest.raises(ValueError):
            bad()


def test_left_off_put_back_and_a_folder_removed():
    r = PL.leave_off(_rows(*FOLDER), "mode:2_b")
    assert _short(r) == ["ALPHA", "F", ".CHARLIE", "DELTA", "-BRAVO"]
    assert _short(_rows(*PL.text(r).splitlines())) == _short(r)
    assert _short(PL.put_back(r, "mode:2_b")) == ["ALPHA", "F", ".CHARLIE", "DELTA", "BRAVO"]
    assert _short(PL.leave_off(r, "folder:f")) == ["ALPHA", "CHARLIE", "DELTA", "-BRAVO"]
    assert _short(_rows("0 hide mode 1_a", "0 mode 3_c")) == ["CHARLIE", "BRAVO", "DELTA", "-ALPHA"]


def test_folders_stop_at_four():
    r = _rows("0 folder | A", "1 folder | B", "2 folder | C", "3 folder | D", "0 folder | E", "1 mode 1_a")
    with pytest.raises(ValueError):
        PL.move(r, "folder:e", "folder:d", True)
    assert _short(PL.move(r, "mode:1_a", "folder:d", True))[:5] == ["A", ".B", "..C", "...D", "....ALPHA"]


def test_the_games_own_modes_as_one_line():
    r = _rows("0 game COMA SONG | THE COMA", "0 mode 4_d", group=True)
    assert _short(r) == ["THE COMA", "DELTA", "ALPHA", "BRAVO", "CHARLIE", PL.GROUP]
    assert [i["label"] for i in PL.preview(r, CANDS, True)][0] == "THE COMA"
    off = PL.leave_off(r, "games:")
    assert PL.GROUP not in [i["label"] for i in PL.preview(off, CANDS, True)]
    # and the machine, which knows the names, gets the same menu
    real = PL.resolve(PL.rows(MJ, PL.text(off)), CANDS + [("game", "COMA SONG", "COMA SONG"), ("game", "X", "X")])
    assert [i["label"] for i in real] == ["THE COMA", "DELTA", "ALPHA", "BRAVO", "CHARLIE"]


def test_any_run_of_edits_keeps_every_mode_once():
    rnd = random.Random(2372)
    for _ in range(300):
        r = _rows(*FOLDER)
        for _ in range(12):
            k, by = rnd.choice(r)["key"], rnd.choice(r)["key"]
            do = rnd.choice([lambda: PL.move(r, k, by, rnd.random() < .5) if k != by else r, lambda: PL.step(r, k, 1),
                             lambda: PL.step(r, k, -1), lambda: PL.into(r, k), lambda: PL.out_of(r, k),
                             lambda: PL.leave_off(r, k), lambda: PL.add_folder(r, "N")])
            try:
                new = do()
            except ValueError:
                continue
            r = _rows(*PL.text(new).splitlines())
            assert _short(r) == _short(new)                  # what is saved is what is read back
            assert sorted(x["id"] for x in r if x["kind"] == "mode") == [c[1] for c in CANDS]


def test_the_preview_walks_as_the_machine_does():
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    items = PL.resolve(PL.rows(MJ, "\n".join(("0 folder | F", "1 mode 2_b", "1 folder | G", "2 mode 3_c",
                                             "0 mode 1_a"))), CANDS)
    rnd, menu, want, steps = random.Random(1), PL.Menu(items), [], []
    for _ in range(400):
        s = rnd.choice(["both", 1, -1])
        steps.append(s)
        menu.both() if s == "both" else menu.move(s)
        want.append([menu.heading(), menu.lines(), menu.sel, (menu.pick() or {}).get("label")])
    js = """const R = await import(%s); const items = %s; let at = R.START; const out = [];
      for (const s of %s) { at = s === "both" ? R.both(items, at) : R.move(items, at, s);
        const p = R.pick(items, at);
        out.push([R.heading(items, at, "PRACTICE"), R.lines(items, at, "NORMAL GAME", "< BACK"), at.sel, p ? p.label : null]); }
      console.log(JSON.stringify(out));""" % (
        json.dumps("file:///" + os.path.abspath(JS).replace("\\", "/").lstrip("/")), json.dumps(items), json.dumps(steps))
    r = subprocess.run([node, "--input-type=module", "-e", js], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == want


def test_every_title_says_what_its_menu_holds(tmp_path, monkeypatch):
    for key in TS.MAKERS:
        monkeypatch.setenv("PAD_%s_MODES_DIR" % key.upper(), str(tmp_path / key))
        for label in _ports(key):
            why, cands, group = TS.practice_menu(key, label, {})
            assert why or (group == (key == "jjp" and not label.startswith("WizardOfOz"))), (key, label)        # PAD-2745
            assert not why or not cands
            assert (key == "spooky" and "practice" not in TS.form(key, label)) == ("own board" in why)


@pytest.mark.parametrize("key,label", [("spooky", "halloween_78"), ("spooky", "rob_zombie"), ("pb", "queen"),
                                       ("bof", "dune"), ("ap", "houdini"), ("dp", "big_lebowski"), ("jjp", "GunsNRoses"),
                                       ("jjp", "Avatar")])
def test_the_tab_edits_title_cfg(tmp_path, preview_on, monkeypatch, key, label):       # noqa: F811
    from tests.webui_harness import web_app
    label = [x for x in _ports(key) if x.startswith(label)][-1]
    monkeypatch.setenv("PAD_%s_MODES_DIR" % key.upper(), str(tmp_path / "modes"))
    SM = TS.store(key)
    monkeypatch.setattr(SM, "label_for_card", lambda path: label if path else "")
    folder = SM.title_dir(label)
    for n in os.listdir(folder):
        if n.endswith(".mode"):
            os.remove(os.path.join(folder, n))
    for n in ("1_lane_rush", "2_last_call"):
        with open(os.path.join(folder, n + ".mode"), "w", encoding="utf-8") as f:
            f.write("name = %s\n" % n[2:].replace("_", " "))
    with web_app(tmp_path, mfr=key) as w:
        tabs = {t["ns"]: t for t in w.state("shell")["tabs"]}
        assert tabs["titlemenu"]["visible"] and not tabs["attractmenu"]["visible"]
        w.run(w.window.service("titlemenu").publish)
        assert w.state("titlemenu")["label"] == ""
        card = tmp_path / "card.pkg"
        card.write_bytes(b"x")
        w.run(lambda: w.window.extract_input_var.set(str(card)))
        w.drain()
        w.run(w.window.service("titlemenu").publish)
        s = w.state("titlemenu")
        assert s["label"] == label and not s["error"]
        if s["why"]:
            assert label.startswith(("rob_zombie", "Avatar"))
            assert not w.call("titlemenu.add_folder") and w.state("titlemenu")["error"]
            assert not SM.read_title(label).get("practice_row")
            return
        assert not s["edited"] and [r["key"] for r in s["rows"]][:2] == ["mode:1_lane_rush", "mode:2_last_call"]
        assert w.call("titlemenu.add_folder", "Finals")
        assert w.call("titlemenu.move", "mode:2_last_call", "folder:finals", True)
        assert w.call("titlemenu.rename", "mode:2_last_call", "THE END")
        assert w.call("titlemenu.leave_off", "mode:1_lane_rush")
        assert w.call("titlemenu.set_count", 45) and w.call("titlemenu.set_title", "PICK ONE")
        cfg = SM.read_title(label)
        assert cfg["practice_row"].splitlines()[:2] == ["0 folder | Finals", "1 mode 2_last_call | THE END"]
        assert cfg["practice_row"].splitlines()[-1] == "0 hide mode 1_lane_rush"
        assert cfg["practice_count"] == "45" and cfg["practice_title"] == "PICK ONE"
        s = w.state("titlemenu")
        assert s["edited"] and s["count"] == 45 and s["title"] == "PICK ONE" and s["hint"] == PL.HINT_FOLDERS
        assert [i["label"] for i in s["items"]][:2] == ["Finals", "THE END"] and len(s["unused"]) == 1
        assert not w.call("titlemenu.set_count", 5) and "countdown" in w.state("titlemenu")["error"]
        assert not w.call("titlemenu.rename", "folder:finals", "") and w.state("titlemenu")["error"]
        assert not w.call("titlemenu.move", "folder:finals", "mode:2_last_call", True)
        assert SM.read_title(label)["practice_row"] == cfg["practice_row"]
        assert w.call("titlemenu.set_practice", True) and SM.read_title(label)["practice"] == "on"
        if key == "jjp":
            assert w.call("titlemenu.add_game", "practice: coma song")
            assert "0 game COMA SONG" in SM.read_title(label)["practice_row"]
        assert w.call("titlemenu.reset")
        s = w.state("titlemenu")
        assert not s["edited"] and s["count"] == 30 and len(s["unused"]) == 0
        assert not [k for k in PL.KEYS if (SM.read_title(label).get(k) or "").strip()]
