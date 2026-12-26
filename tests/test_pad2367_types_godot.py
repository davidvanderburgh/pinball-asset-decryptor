"""PAD-2367: game_type, game_over and score_table in the Godot runtime, on a real Godot with stand-ins for a Barrels of
Fun game (test_pad2358_bof_godot.py). Skipped where there is no Godot."""
import pytest

from tests import test_pad2130_spooky_godot as G
from tests import test_pad2358_bof_godot as B
from tests.test_pad2367_mix_godot import COILS, MODES, SWITCHES

DRIVER = """
    extends Node
    var P = null
    func mode(n):
        for m in P.all:
            if m["name"] == n:
                return m
    func wait(s):
        await get_tree().create_timer(s).timeout
    func keys(l, r):
        P.page_down = {1: l, 2: r}
        await get_tree().process_frame
        await get_tree().process_frame
    func tap(l, r):
        await keys(l, r)
        await keys(false, false)
    func ball(n, p):
        Game.ball = n
        Game.current_player_index = p
        Game.current_player = Game.players[p]
        Events.ball_started.emit(false)
    func end_ball():
        Events.ball_ending.emit()
        Events.ball_ended.emit()
    func shot(n):
        if DisplayServer.get_name() == "headless":
            return
        await RenderingServer.frame_post_draw
        get_viewport().get_texture().get_image().save_png("user://%s.png" % n)
    func _ready():
        P = get_node("/root/PadModes")
        P.page_ready = true
        P.page_left = 1
        P.page_right = 2
        get_tree().root.size = Vector2i(1000, 500)
        Game.players = [Game.new_player(), Game.new_player()]
        Game.gameplay_active = true
        await get_tree().process_frame
        # ---- the menu
        await keys(true, true)
        await wait(1.7)
        await keys(false, false)
        print("STORY menu %s / %s" % [P.labels["title"].text, P.labels["value"].text])
        await tap(false, true)
        print("STORY right %s / %s" % [P.labels["value"].text, P.labels["timer"].text])
        await tap(false, true)
        print("STORY right again %s" % P.labels["value"].text)
        await tap(true, false)
        # ---- the challenge game: two players, a ball each
        Events.game_started.emit()
        ball(1, 0)
        print("STORY challenge runs %s, balls %d" % [mode("Final")["running"], Game.balls_per_game])
        Game.current_player.data["extra_balls_pending"] = 1
        await wait(0.1)
        mode("Final")["total"] = 5000
        P._stop(mode("Final"), "won")
        await wait(1.8)
        print("STORY over: flippers off %s, extra balls %d" % [P.pr_flip_off, Game.current_player.data["extra_balls_pending"]])
        end_ball()
        print("STORY flippers back %s" % [not P.pr_flip_off])
        ball(1, 1)
        print("STORY player 2 runs %s" % mode("Final")["running"])
        mode("Final")["total"] = 7000
        end_ball()
        Events.game_ended.emit()
        Game.balls_per_game = Game.balls_per_game
        print("STORY balls back %d, places made %d" % [Game.balls_per_game, P.st_new.size()])
        await wait(0.1)
        print("STORY ask %s / %s" % [P.labels["title"].text, P.labels["value"].text])
        await tap(false, true)
        await tap(true, true)
        await tap(true, false)
        await tap(true, true)
        print("STORY typed %s" % P.labels["value"].text)
        await tap(true, true)
        print("STORY next %s" % P.labels["title"].text)
        P.st_last -= 21.0
        await wait(0.1)
        print("STORY table %s: %s" % [P.labels["title"].text, P.lines_label.get_parsed_text().replace("\\n", " ").replace("\\t", " ")])
        await wait(0.2)
        print("STORY under it %d picture" % P.wz_nodes.size())
        print("STORY file %s" % FileAccess.get_file_as_string(P.st_tables[0]["path"]).split("\\n", false).slice(1))
        P.st_until = 0.0
        await wait(0.1)
        print("STORY away %s %d" % [P.panel.visible, P.wz_nodes.size()])
        P.st_tables[0]["next"] = 0.0
        P.st_gap = 0.0
        await wait(0.1)
        print("STORY attract %s" % (P.st_cur != null))
        # ---- a normal game posts nothing; a plain game type starts it on the first ball only
        Events.game_started.emit()
        ball(1, 0)
        print("STORY normal %s %s, table up %s" % [mode("Final")["running"], mode("Plain")["running"], P.st_cur != null])
        end_ball()
        Events.game_ended.emit()
        P.pr_show(null, "test")
        P.pr_menu.sel = 2
        Events.game_started.emit()
        ball(1, 0)
        print("STORY plain %s, balls %d" % [mode("Plain")["running"], Game.balls_per_game])
        end_ball()
        ball(2, 0)
        print("STORY plain ball 2 %s, places %d" % [mode("Plain")["running"], P.st_new.size()])
        end_ball()
        Events.game_ended.emit()
        print("STORY plain posts %d" % P.st_new.size())
        get_tree().quit()
"""


TABLES = DRIVER[:DRIVER.index("        # ---- the menu")] + """
        await keys(true, true)
        await wait(1.7)
        await keys(false, false)
        print("STORY tables %d, menu %s" % [P.st_tables.size(), P.pr_open])
        await game([["Hunt", 0, 5000], ["Hunt", 0, 3000], ["Dive", 0, 800], ["None", 0, 9999], ["Hunt", 1, 60], ["Dive", 1, 900]])
        print("STORY made %s" % [P.st_new.map(func(x): return [x["p"], x["at"].map(func(y): return [y[0]["m"]["name"], y[1], y[2]])])])
        for n in 2:
            await wait(0.1)
            print("STORY ask %s" % P.labels["title"].text)
            for i in 3:
                await tap(true, true)
        print("STORY table %s lit %d: %s" % [P.labels["title"].text, P.st_lit, P.st_tables[0]["rows"]])
        P.st_until = 0.0
        await wait(0.1)
        print("STORY then %s lit %d: %s" % [P.labels["title"].text, P.st_lit, P.st_tables[1]["rows"]])
        P.st_until = 0.0
        await wait(0.1)
        for t in P.st_tables:
            t["next"] = 0.0
        await wait(0.1)
        print("STORY gap %s" % [P.st_cur == null])
        P.st_gap = 0.0
        await wait(0.1)
        print("STORY turn %s lit %d" % [P.st_cur["m"]["name"], P.st_lit])
        P.gt_load({})
        print("STORY read back %s %s" % [P.st_tables[0]["rows"], P.st_tables[1]["rows"]])
        # ---- a place another player's total takes is not asked for, and a practice game posts nothing
        await game([["Hunt", 0, 60], ["Hunt", 1, 7000], ["Hunt", 0, 5500]])
        print("STORY pushed %s" % [P.st_new.map(func(x): return [x["p"], x["at"][0][2]])])
        while P.st_new != []:
            P.st_enter("test")
        await game([["Hunt", 0, 8000], ["Hunt", 1, 9000]], true)
        print("STORY practice %d" % P.st_new.size())
        await game([["Hunt", 0, 5600], ["Hunt", 1, 8000]])
        print("STORY lost %s" % [P.st_new.map(func(x): return [x["p"], x["at"][0][2]])])
        get_tree().quit()
    func game(runs, practice = false):
        Events.game_started.emit()
        if practice:
            P.pr_game = mode("Hunt")
        for r in runs:
            Game.ball = 1
            Game.current_player_index = r[1]
            Game.current_player = Game.players[r[1]]
            var m = mode(r[0])
            m["running"] = true
            m["run_player"] = r[1]
            m["total"] = r[2]
            P._stop(m, "time ran out")
        Events.game_ended.emit()
        await get_tree().process_frame
"""


def test_tables_of_modes_in_an_ordinary_game(tmp_path):
    """PAD-2491: no game_type anywhere: both modes keep their best runs, a player types the initials once."""
    godot = G._godot()
    if godot is None:
        pytest.skip("no Godot 4 here")
    more = {"modes.gd": MODES, "switches.gd": SWITCHES, "coils.gd": COILS, "modes/title.cfg": "title = LABYRINTH\n",
            "modes/1_hunt.mode": "name = Hunt\ntitle = HUNT\nshots = spinner\nscore_table = 2\n",
            "modes/2_dive.mode": "name = Dive\ntitle = DIVE\nshots = spinner\nscore_table = 3\n",
            "modes/3_none.mode": "name = None\ntitle = NONE\nshots = spinner\n"}
    _root, lines, out = B.run_story(godot, str(tmp_path), TABLES, more)
    text = "\n".join(lines)
    print(text)
    for want in ("tables 2, menu false", 'made [[0, [["Hunt", 5000, 0], ["Dive", 800, 1]]], [1, [["Dive", 900, 0], ["Hunt", 60, 1]]]]',
                 "ask PLAYER 1 - PLACE 1", "ask PLAYER 2 - PLACE 1",
                 'table HUNT HIGH SCORES lit 1: [[5000, "AAA"], [60, "AAA"]]',
                 'then DIVE HIGH SCORES lit 0: [[900, "AAA"], [800, "AAA"]]', "gap true", "turn Hunt lit -1",
                 'read back [[5000, "AAA"], [60, "AAA"]] [[900, "AAA"], [800, "AAA"]]', "pushed [[0, 1], [1, 0]]",
                 "practice 0", "lost [[1, 0]]"):
        assert want in text, (want, text, out[-1500:])


def test_game_types_and_a_score_table(tmp_path):
    godot = G._godot()
    if godot is None:
        pytest.skip("no Godot 4 here")
    from PIL import Image
    import io
    import os
    b = io.BytesIO()
    Image.new("RGB", (200, 100), (255, 0, 0)).save(b, "PNG")
    os.makedirs(str(tmp_path / "modes"))
    (tmp_path / "modes" / "p.png").write_bytes(b.getvalue())
    more = {
        "modes.gd": MODES, "switches.gd": SWITCHES, "coils.gd": COILS,
        "modes/title.cfg": "title = LABYRINTH\n",
        "modes/final.mode": "name = Final\ntitle = FINAL\nshots = spinner\ngame_type = FINAL BATTLE CHALLENGE\n"
                            "game_over = yes\nscore_table = 5\nscore_table_picture = p.png\n",
        "modes/plain.mode": "name = Plain\ntitle = PLAIN\nshots = spinner\ngame_type = PLAIN GAME\n",
    }
    _root, lines, out = B.run_story(godot, str(tmp_path), DRIVER, more)
    text = "\n".join(lines)
    print(text)
    for want in ("menu GAME TYPE  (1 of 3) / NORMAL GAME",
                 "right FINAL BATTLE CHALLENGE / FLIPPERS TO CHOOSE - START TO PLAY", "right again PLAIN GAME",
                 "challenge runs true, balls 1", "over: flippers off true, extra balls 0", "flippers back true",
                 "player 2 runs true", "balls back 3, places made 2", "ask PLAYER 1 - PLACE 2 / [A]  -  -",
                 "typed B  A  [A]", "next PLAYER 2 - PLACE 1", "table FINAL HIGH SCORES: 1.---7,0002.BAA5,000", "under it 1 picture",
                 'file ["7000 ---", "5000 BAA"]', "away false 0", "attract true",
                 "normal false false, table up false", "plain true, balls 3", "plain ball 2 false, places 0",
                 "plain posts 0"):
        assert want in text, (want, text, out[-1500:])
