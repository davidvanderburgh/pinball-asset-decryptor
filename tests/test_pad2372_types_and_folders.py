"""PAD-2372 with PAD-2367: game types and practice's lines on one start menu, laid out in folders by title.cfg's
practice_row lines.  The same layout is walked on every runtime (Python 3 P-ROC, Godot, Unity, Pinball Brothers) and
in the app's own tab."""
import os
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import practice_layout as PL
from pinball_decryptor.plugins import title_store as TS
from tests import test_pad2130_spooky_godot as G
from tests import test_pad2358_bof_godot as B
from tests import test_pad2367_types_godot as TG
from tests import test_pad2367_types_unity as TU
from tests.test_pad2367_types_proc import FINAL, PLAIN, Rig

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROWS = ["0 type PLAIN GAME | PLAIN ONE", "0 folder | CHALLENGES", "1 type FINAL BATTLE CHALLENGE", "1 mode 1_final"]
TITLE = "title = T\npractice = on\n" + "".join("practice_row = %s\n" % r for r in ROWS)
PAGE = ["NORMAL GAME", "PLAIN ONE", "CHALLENGES >", "PRACTICE: PLAIN"]
INSIDE = ["< BACK", "FINAL BATTLE CHALLENGE", "PRACTICE: FINAL"]
HINT = PL.HINT_FOLDERS


# ---------------------------------------------------------------- the P-ROC runtime
def _proc(tmp_path, monkeypatch, **title):
    x = Rig(tmp_path, monkeypatch)
    x.pm.load_practice(dict({"practice": "on", "practice_row": "\n".join(ROWS)}, **title))
    x.menu()
    return x


def _both(x):
    x.keys(True, True)
    x.keys(False, False)


def test_proc_walks_types_and_practice_in_folders(tmp_path, monkeypatch):
    x = _proc(tmp_path, monkeypatch)
    seen = [x.seen[-1]]
    for _ in PAGE[1:]:
        x.tap(False, True)
        seen.append(x.seen[-1])
    assert [s[1] for s in seen] == PAGE and seen[0][0] == "GAME TYPE  (1 of 4)"
    assert "BOTH" in seen[0][2]
    x.tap(True, False)
    _both(x)
    assert x.seen[-1][:2] == ("CHALLENGES  (2 of 3)", INSIDE[1])
    x.tap(False, True)
    assert x.seen[-1][1] == INSIDE[2]
    x.tap(False, True)
    assert x.seen[-1][1] == INSIDE[0]


@pytest.mark.parametrize("right,runs,challenge", [(0, "Final", True), (1, "Final", False)])
def test_proc_a_line_in_a_folder_starts_what_it_says(tmp_path, monkeypatch, right, runs, challenge):
    x = _proc(tmp_path, monkeypatch)
    x.tap(False, True)
    x.tap(False, True)
    _both(x)
    for _ in range(right):
        x.tap(False, True)
    x.g.ball = 1
    x.r.evt_game_starting()
    x.ball(1)
    assert x.mode(runs)["running"] and x.g.balls_per_game == 1
    assert bool(x.pm.TYPES["game"]) is challenge and bool(x.pm.PRACTICE["game"]) is not challenge


def test_proc_the_owners_heading_wins(tmp_path, monkeypatch):
    x = _proc(tmp_path, monkeypatch, practice_title="PICK ONE", practice_normal="JUST PLAY")
    assert x.seen[-1][:2] == ("PICK ONE  (1 of 4)", "JUST PLAY")


# ---------------------------------------------------------------- the Godot runtime
GODOT = TG.DRIVER.split("        # ---- the menu\n")[0] + """
        await keys(true, true)
        await wait(1.7)
        await keys(false, false)
        print("STORY head %s" % P.labels["title"].text)
        print("STORY hint %s" % P.labels["timer"].text)
        for i in 4:
            print("STORY page %s" % P.labels["value"].text)
            await tap(false, true)
        await tap(false, true)
        await tap(false, true)
        await tap(true, true)
        print("STORY folder %s" % P.labels["title"].text)
        for i in 3:
            print("STORY inside %s" % P.labels["value"].text)
            await tap(false, true)
        Events.game_started.emit()
        ball(1, 0)
        print("STORY challenge %s, balls %d, normal %s" % [mode("Final")["running"], Game.balls_per_game, P.pr_game == null])
        get_tree().quit()
"""


def test_godot_walks_types_and_practice_in_folders(tmp_path):
    godot = G._godot()
    if godot is None:
        pytest.skip("no Godot 4 here")
    more = {"modes.gd": TG.MODES, "switches.gd": TG.SWITCHES, "coils.gd": TG.COILS, "modes/title.cfg": TITLE,
            "modes/1_final.mode": FINAL.replace("slingRight", "spinner"),
            "modes/2_plain.mode": PLAIN.replace("slingRight", "spinner")}
    os.makedirs(str(tmp_path / "modes"))
    _root, lines, out = B.run_story(godot, str(tmp_path), GODOT, more)
    lines = [x.split("STORY ", 1)[-1] for x in lines]

    def said(w):
        return [x[len(w) + 1:] for x in lines if x.startswith(w + " ")]
    assert said("head") == ["GAME TYPE  (1 of 4)"], out
    assert said("page") == PAGE, out
    assert said("folder") == ["CHALLENGES  (2 of 3)"] and said("inside") == INSIDE[1:] + INSIDE[:1], out
    assert "BOTH" in said("hint")[0]
    assert said("challenge") == ["True, balls 1, normal True"] or said("challenge") == ["true, balls 1, normal true"], out


# ---------------------------------------------------------------- the Unity runtime
play = TU.play                                             # the fixture: the menu's own classes on stand-ins


def test_unity_walks_types_and_practice_in_folders(play, tmp_path):      # noqa: F811
    out = play(tmp_path, "folders")
    say = [x[4:] for x in out.splitlines() if x.startswith("SAY ")]
    hint = " / " + HINT + "   30"
    assert say[:4] == ["GAME TYPE  (%d of 4) / %s%s" % (n + 1, x, hint) for n, x in enumerate(PAGE)], out
    assert say[4:7] == ["CHALLENGES  (%d of 3) / %s%s" % (n, x, hint)
                        for n, x in ((2, INSIDE[1]), (3, INSIDE[2]), (1, INSIDE[0]))], out
    assert say[7:] == ["type 1_final practice "], out


# ---------------------------------------------------------------- the Pinball Brothers runtime
def test_pinball_brothers_walks_types_and_practice_in_folders(tmp_path):
    cc = shutil.which("gcc")
    if not cc or not sys.platform.startswith("linux"):
        pytest.skip("no gcc here (runs under WSL)")
    exe, vm = str(tmp_path / "pb"), tmp_path / "vm"
    vm.mkdir()
    (vm / "padmodes.cfg").write_text("\n".join(
        ["pbuttons 77 78", "practice 1", "pcount 45"] + ["prow " + r for r in ROWS]
        + ["mode", "file 1_final", "title FINAL", "type FINAL BATTLE CHALLENGE", "type_over 1",
           "mode", "file 2_plain", "title PLAIN", "type PLAIN GAME"]) + "\n")
    eng = os.path.join(ROOT, "pinball_decryptor", "core", "video_mode", "engine")
    subprocess.run([cc, "-O1", "-w", "-I", eng, "-o", exe, os.path.join(ROOT, "scripts", "proof_pad2372_pb.c"),
                    os.path.join(eng, "vm_engine.c"), os.path.join(eng, "vm_host.c"), "-ldl", "-lpthread", "-lm"],
                   check=True)
    out = subprocess.run([exe], env=dict(os.environ, PADVM_DIR=str(vm)), cwd=str(tmp_path), check=True,
                         stdout=subprocess.PIPE, universal_newlines=True, timeout=60).stdout.splitlines()

    def said(w):
        return [x.split("|")[-1].strip() for x in out if x.startswith(w)]
    assert said("root") == PAGE, out
    assert "GAME TYPE" in [x for x in out if x.startswith("root")][0], out
    assert said("both") == [INSIDE[1], PAGE[2]] and said("right") == [INSIDE[2], INSIDE[0]], out
    assert "CHALLENGES" in [x for x in out if x.startswith("both")][0], out
    assert out[-1] == "Start plays: " + INSIDE[2], out


# ---------------------------------------------------------------- the app
@pytest.mark.parametrize("key,label", [("spooky", "halloween_78"), ("pb", "queen"), ("bof", "dune"), ("ap", "houdini"),
                                       ("dp", "big_lebowski")])
def test_the_app_offers_and_lays_out_the_same_menu(tmp_path, monkeypatch, key, label):
    monkeypatch.setenv("PAD_%s_MODES_DIR" % key.upper(), str(tmp_path / "modes"))
    from tests.test_pad2370_title_tabs import _ports
    label = [x for x in _ports(key) if x.startswith(label)][-1]
    folder = TS.store(key).title_dir(label)
    for n in os.listdir(folder):
        if n.endswith(".mode"):
            os.remove(os.path.join(folder, n))
    for n, s in (("1_final", FINAL), ("2_plain", PLAIN)):
        with open(os.path.join(folder, n + ".mode"), "w", encoding="utf-8") as f:
            f.write(s)
    why, cands, _group = TS.practice_menu(key, label, {})
    assert not why
    assert [c for c in cands if c[0] != "game"] == [
        ("type", "FINAL BATTLE CHALLENGE", "FINAL BATTLE CHALLENGE"), ("type", "PLAIN GAME", "PLAIN GAME"),
        ("mode", "1_final", "PRACTICE: FINAL"), ("mode", "2_plain", "PRACTICE: PLAIN")]
    ours = [c for c in cands if c[0] != "game"]
    menu = PL.Menu(PL.resolve(PL.rows(TS.checker(), "\n".join(ROWS)), ours))
    assert menu.lines() == PAGE
    menu.move(1)
    menu.move(1)
    menu.both()
    assert menu.heading() == "CHALLENGES" and menu.lines() == INSIDE and menu.pick()["label"] == INSIDE[1]
