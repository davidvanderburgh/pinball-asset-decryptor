"""PAD-2496: awards, characters and the game's own ball save on Spooky's and Barrels of Fun's Godot games: the real
pad_modes.gd and pad_blocks.gd in a stand-in game, and its sums and words against tools/jjp_emu/mkjjpmodes.py's."""
import importlib.util
import os
import re
import shutil
import sys
import uuid

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GODOT = os.path.join(ROOT, "tools", "spooky_emu", "modes", "godot")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def mj():
    return _load("pad_mj_for_2496_godot", os.path.join(ROOT, "tools", "jjp_emu", "mkjjpmodes.py"))


@pytest.fixture(scope="module")
def t2130():
    return _load("pad_t2130_godot_for_2496", os.path.join(ROOT, "tests", "test_pad2130_spooky_godot.py"))


@pytest.fixture(scope="module")
def gd():
    with open(os.path.join(GODOT, "pad_modes.gd"), encoding="utf-8") as f:
        return f.read()


def _strings(src, name):
    m = re.search(r"^const %s := \[(.*?)\]" % name, src, re.M | re.S)
    return tuple(re.findall(r'"([^"]*)"', m.group(1)))


def test_the_words_are_the_checkers(gd, mj):
    assert _strings(gd, "CD_KEYS") == mj.AWARD_KEYS
    assert _strings(gd, "CD_WORDS") == tuple(a[1] for a in mj.AWARDS)
    assert set(_strings(gd, "CD_ABILITIES")) == {a[0] for a in mj.ABILITIES}


DRIVER = """
    extends Node
    var P = null
    func press(n):
        Warden.sw_active.emit(n)
    func tap(n):
        press(n)
        Warden.sw_inactive.emit(n)
    func wait(s):
        await get_tree().create_timer(s).timeout
    func ball(p):
        Game.current_player_index = p
        Game.current_player = Game.players[p]
        Game.ball += 1
        Game.ball_started.emit(false)
    func head(tag):
        var v = null if P.blocks == null else P.blocks.menu_view()
        print("STORY %s %s" % [tag, "none" if v == null or v.is_empty() else v["title"]])
    func save(tag):
        var t = Modes.trough
        print("STORY save %s %s %.1f" % [tag, t.ball_save_active, t.ball_save_timer])
    func _ready():
        P = get_node("/root/PadModes")
        var t = Modes.trough
        Game.players = [Game.new_player(), Game.new_player()]
        Game.gameplay_active = true
        Game.game_started.emit()
        # player 1 turns to the second character and takes it with Start
        ball(0)
        t.ball_save_active = true
        t.ball_save_timer = 9.0
        await wait(0.1)
        head("one")
        save("waits")
        tap(82)
        await wait(0.1)
        head("two")
        tap(80)
        await wait(0.1)
        head("closed")
        save("one")
        # three shots to finish are two with the ace; 100 a shot
        tap(18)
        tap(22)
        tap(22)
        print("STORY running %s" % P.all[0]["running"])
        Game.players[0].data.score += 1000
        await wait(1.2)
        Game.ball_ending.emit()
        # player 2 launches with the third... the first one free showing: taken as the ball goes into play
        ball(1)
        t.ball_save_active = false
        t.ball_save_timer = 0.0
        await wait(0.1)
        head("three")
        tap(22)
        await wait(0.1)
        head("launched")
        tap(18)
        await wait(2.2)
        save("two")
        Game.players[1].data.score += 9000
        Game.ball_ending.emit()
        P.co_see()
        Game.gameplay_active = false
        Game.current_player = null
        Game.players = []
        Game.game_ended.emit()
        for i in 7:
            print("STORY card %s / %s / %s" % [P.labels["title"].text, P.labels["value"].text, P.labels["timer"].text])
            P.co_until = 0.001
            await wait(0.1)
        OS.execute("rm", ["-rf", OS.get_user_data_dir()])
        get_tree().quit()
"""
MODES = """
    extends Node
    class Trough:
        var num_balls_in_play := 1
        var ball_save_active := false
        var ball_save_timer := 0.0
        func start_ball_save(secs, _on := true):
            ball_save_active = true
            ball_save_timer = secs
        func disable_ball_save():
            ball_save_active = false
            ball_save_timer = 0.0
    var trough = Trough.new()
    var all_modes := {}
    var modes := []
    var pad_place = null
    var changed = null
    func access(n):
        return trough if n == "trough" else null
    func add(_n):
        pass
"""
MODE = "name = Carrot\nstart = spinner\nshots = inlane_left\ncomplete = 3\nseconds = 30\npoints = 100\n"
TITLE = ("coop = on\nhandicap = on\nhandicap_ball_save = -5 -3 -1 4 6 8\nawards = on, \ncharacters = on\n"
         "character_buttons = flipper_button_ul flipper_button_ur flipper_button_lr\n")


def _run(t2130, tmp_path, title):
    godot = t2130._godot()
    if godot is None:
        pytest.skip("no Godot 4 here (Linux: PAD_GODOT or godot on PATH; Windows: /opt/Godot_v4* in WSL Ubuntu)")
    root = str(tmp_path / "proj")
    t2130._project(root, "pad2496_t_%s" % uuid.uuid4().hex[:10])
    d = os.path.join(root, "pad", "modes")
    for fn in os.listdir(d):
        if fn.endswith(".mode"):
            os.remove(os.path.join(d, fn))
    shutil.copy(os.path.join(GODOT, "pad_blocks.gd"), os.path.join(root, "pad", "pad_blocks.gd"))
    for fn, text in {os.path.join(d, "title.cfg"): title, os.path.join(d, "1_carrot.mode"): MODE,
                     os.path.join(root, "driver.gd"): t2130._gd(DRIVER),
                     os.path.join(root, "stubs", "modes.gd"): t2130._gd(MODES)}.items():
        with open(fn, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    run, path = godot
    got = run({"PAD_MODES_LOG": "/dev/null"}, ["--headless", "--quit-after", "30000", "--path", path(root)])
    out = got.stdout + got.stderr
    bad = [ln for ln in out.splitlines() if "SCRIPT ERROR" in ln or "Parse Error" in ln]
    assert got.returncode == 0 and not bad, "\n".join(bad[:5])
    return out


def test_a_co_op_game_with_characters_and_awards(t2130, tmp_path):
    text = _run(t2130, tmp_path, TITLE.replace("on, ", "on"))
    assert "co-op: 4 award(s), 4 character(s)" in text, text
    assert "characters: player 1 picks from THE CLOCK, THE ACE, THE STAR, THE GUARD" in text, text
    assert "STORY one PLAYER 1: MODES LAST LONGER" in text and "STORY two PLAYER 1: MODES NEED FEWER SHOTS" in text, text
    assert "STORY save waits true 9.0" in text                 # nothing until the pick is done
    assert "characters: player 1 is THE ACE (fewer_shots)" in text and "STORY closed none" in text, text
    assert "STORY save one true 9.0" in text                   # level 0, no guard: as the game has it
    assert '"Carrot": THE ACE (fewer_shots): 30 s, shots to finish 2, ball save 0 s' in text, text
    assert "STORY running false" in text                       # two shots finished it
    # taken ones are not offered; launching takes the one shown
    assert "characters: player 2 picks from THE CLOCK, THE STAR, THE GUARD" in text
    assert "characters: player 2 is THE CLOCK (more_time)" in text and "STORY launched none" in text, text
    assert '"Carrot": THE CLOCK (more_time): 38 s, shots to finish 3, ball save 0 s' in text, text
    cards = re.findall(r"STORY card (.*)", text)
    assert cards[0].startswith("CO-OP 2 PLAYERS / "), cards
    assert cards[1:5] == ["MOST POINTS / PLAYER 2 / 9,000  THE CLOCK", "MOST MODES WON / PLAYER 1 / 1  THE ACE",
                          "MOST MODES STARTED / ALL PLAYERS / 1", "LONGEST BALL (SEC) / PLAYER 2 / 2  THE CLOCK"], cards


def test_the_games_own_save_by_character(t2130, tmp_path):
    title = TITLE.replace("on, ", "off") + "character1 = GUARD | ball_save |\ncharacter2 = STAR | double_points | twice\n"
    text = _run(t2130, tmp_path, title)
    assert "co-op: 0 award(s), 2 character(s)" in text, text
    assert "STORY one PLAYER 1: CHOOSE" in text and "STORY two PLAYER 1: TWICE" in text, text
    assert "characters: player 1 is STAR (double_points)" in text and "characters: player 2 is GUARD (ball_save)" in text
    # none seen 2 s into player 2's ball: PAD starts one of its own
    assert "ball save: player 2's is 10.0 s, the game's own 0.0 s and +10" in text, text
    assert "STORY save two true 10.0" in text


def test_nothing_without_the_co_op_row(t2130, tmp_path):
    text = _run(t2130, tmp_path, TITLE.replace("on, ", "on").replace("coop = on\n", ""))
    assert "the co-op row is off, so none show" in text and "characters: player" not in text, text
