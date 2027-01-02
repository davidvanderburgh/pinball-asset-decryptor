"""PAD-2078: the Split Flipper Battle's settings, presets, shot sides and battle.cfg."""
import os
import re
import sys

import pytest

from pinball_decryptor.plugins.stern import split_battle as sb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORTS = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "ports")


def _port(name):
    with open(os.path.join(PORTS, name), encoding="utf-8") as f:
        return f.read()


def _masks(port_text):
    out = {}
    for line in port_text.splitlines():
        p = line.split(None, 2)
        if len(p) == 3 and p[0] == "shot":
            out[p[2].strip()] = int(p[1], 16)
    return out


def test_godzilla_preset_has_ten_fighters_a_side():
    p = sb.preset("godzilla_le")
    assert p and sb.offered("godzilla_pro") and not sb.offered("no_such_title")
    assert [len(x) for x in p["fighters"]] == [10, 10]
    for side in p["fighters"]:
        for f in side:
            assert f["ability"]["kind"] in sb.ABILITIES
            assert len(f["name"]) <= sb.NAME_MAX and len(f["ability"]["name"]) <= sb.ABILITY_NAME_MAX
            assert len(f["bio"]) <= sb.BIO_MAX
    names = [f["name"] for f in p["fighters"][1]]
    assert "MEGALON" in names and "SPACEGODZILLA" in names
    assert len(p["locations"]) >= 3


@pytest.mark.parametrize("port,only", [("godzilla_le-1.16.port", "Shield target center"),
                                       ("godzilla_pro-1.16.port", "Right spinner")])
def test_sides_follow_the_inserts(port, only):
    p1, p2 = sb.default_sides(_port(port))
    assert "Right ramp" in p1 and "Big loop" in p1 and only in p1
    assert "Left ramp" in p2 and "Building" in p2 and "Left spinner" in p2
    assert not set(p1) & set(p2)
    for n in p1 + p2:
        assert "sling" not in n.lower() and "lane" not in n.lower() or n == "Mecha exit bottom"


def test_defaults_are_the_tickets_rounds():
    d = sb.defaults("godzilla_le", _port("godzilla_le-1.16.port"))
    assert [r["seconds"] for r in d["rounds"]] == [75, 60, 30] + [60] * 6      # round 23: 9 are kept,
    assert (d["n_rounds"], d["min_rounds"], sb.rounds_in_play(d)) == (3, 3, 3)       # 3 are played
    assert d["rounds"][0]["lit"] == "all"
    assert (d["rounds"][1]["lit"], d["rounds"][1]["count"], d["rounds"][1]["every"]) == ("rotate", 2, 10)
    assert (d["rounds"][1]["add_balls"], d["rounds"][1]["add_at"]) == (2, 30)
    assert d["rounds"][2]["lit"] == "random" and d["rounds"][2]["bonus"] == 1 and d["rounds"][2]["balls"] > 1
    assert d["combo"] == {"on": True, "count": 3, "first": 3, "grow": 1, "seconds": 3, "show": 3, "heal": 20,
                          "intro": 4, "pause": 3}
    assert not d["on"] and sb.problems(d) == []


def test_clean_keeps_values_in_range():
    c = sb.clean({"fighters": [[{"name": "x" * 40, "color": "red", "ability": {"kind": "nope", "value": 999}}], []],
                  "rounds": [{"seconds": 5, "lit": "rotate", "count": 0}], "health": -3})
    f = c["fighters"][0][0]
    assert f["name"] == "X" * sb.NAME_MAX and f["color"] == "#ffffff"
    assert f["ability"]["kind"] == "blast" and f["ability"]["value"] == 50
    assert c["rounds"][0]["seconds"] == 10 and c["rounds"][0]["count"] == 1 and c["rounds"][0]["every"] == 10
    assert c["health"] == 1 and len(c["rounds"]) == sb.ROUNDS_MAX == 9
    assert "Player 2 has no fighters to pick from." in sb.problems(c)


def test_save_load_and_tick(tmp_path):
    proj = str(tmp_path)
    port = _port("godzilla_le-1.16.port")
    assert not sb.is_on(proj)
    d = sb.load(proj, "godzilla_le", port)
    d["fighters"][0][0]["name"] = "BIG G"
    d["rounds"][0]["seconds"] = 90
    sb.save(proj, d)
    assert not sb.is_on(proj)
    assert sb.set_on(proj, True) is False and sb.is_on(proj)
    back = sb.load(proj, "godzilla_le", port)
    assert back["on"] and back["fighters"][0][0]["name"] == "BIG G" and back["rounds"][0]["seconds"] == 90
    assert sb.load(proj, "no_such_title", "") is None


def test_cfg_text_lines():
    port = _port("godzilla_le-1.16.port")
    masks = _masks(port)
    d = sb.defaults("godzilla_le", port)
    d["fighters"][0][0]["bio"] = "has | a bar\nand a break"
    txt = sb.cfg_text(d, masks, buttons={"left": 60, "right": 59, "action": 34, "start": 36, "lane": 62},
                      music={"intro": "0x1234 a b 30000"})
    lines = txt.splitlines()
    assert "battle on" in lines and "button left 60" in lines and "button action 34" in lines
    assert "round 1 75 all 0 0 0 1 0 0 2 blink hit 10 0 blink hit 10 0 blink hit 10" in lines and "card 5" in lines
    assert "round 2 60 rotate 2 10 0 1 2 30 2 blink hit 10 0 blink hit 10 0 blink hit 10" in lines
    assert "round 3 30 random 2 0 1 3 0 0 2 blink hit 10 0 blink hit 10 0 blink hit 10" in lines
    assert "numbers 1000 50 250" in lines and "rounds 3 3" in lines and "combo 1 3 3 1 3 3 20 4 3" in lines and "idle 60" in lines
    side1 = [x for x in lines if x.startswith("side 1 ")][0]
    m = int(side1.split()[2], 16)
    assert m & masks["Right ramp"] and not m & masks["Left ramp"]
    fl = [x for x in lines if x.startswith("fighter ")]
    assert len(fl) == 20
    assert fl[0].startswith("fighter 1 ") and " f1_1 SHODAIGOJI|" in fl[0]
    assert fl[0].endswith("|has a bar and a break|The rival loses 15% of their health at once.")   # round 16
    assert "music intro 0x1234 a b 30000" in lines
    assert any(x.startswith("place place_1 TOKYO") for x in lines)


def test_cfg_text_refuses_a_shot_the_game_lacks():
    port = _port("godzilla_pro-1.16.port")
    d = sb.defaults("godzilla_le", _port("godzilla_le-1.16.port"))
    with pytest.raises(sb.BattleError, match="Shield target center"):
        sb.cfg_text(d, _masks(port))


def test_edits_by_path_and_shot_moves(tmp_path):
    port = _port("godzilla_le-1.16.port")
    d = sb.defaults("godzilla_le", port)
    d2 = sb.set_path(d, "rounds.1.every", 7)
    assert d2["rounds"][1]["every"] == 7 and d["rounds"][1]["every"] == 10
    d3 = sb.set_path(d, "fighters.0.0.ability.kind", "freeze")
    assert d3["fighters"][0][0]["ability"] == dict(d["fighters"][0][0]["ability"], kind="freeze", value=5)
    d4 = sb.set_path(d, "fighters.1.10", {"name": "eleventh"})
    assert len(d4["fighters"][1]) == 10                 # ten a side at most
    d5 = sb.set_path(d, "locations.0", None)
    assert d5["locations"][0]["name"] == d["locations"][1]["name"]
    d6 = sb.set_path(d, "locations.%d" % len(d["locations"]), {"name": "kyoto"})
    assert d6["locations"][-1]["name"] == "KYOTO"
    with pytest.raises(sb.BattleError):
        sb.set_path(d, "rounds.10.seconds", 5)
    m = sb.move_shot(d, "Building", 0)
    assert "Building" in m["sides"][0]["shots"] and "Building" not in m["sides"][1]["shots"]
    assert "Building" not in sb.move_shot(d, "Building", -1)["sides"][1]["shots"]

    src = tmp_path / "me.PNG"
    src.write_bytes(b"\x89PNG")
    proj = tmp_path / "proj"
    proj.mkdir()
    kept = sb.store_file(str(proj), str(src), "fighters_0_0_picture")
    assert kept == "battle/fighters_0_0_picture.png" and sb.asset_path(str(proj), kept)
    with pytest.raises(sb.BattleError):
        sb.store_file(str(proj), str(tmp_path / "x.exe"), "music_intro")


def test_page_state():
    st = sb.page_state("", "godzilla_pro", _port("godzilla_pro-1.16.port"))
    assert st["offered"] and not st["on"] and st["problems"] == []
    assert "Right spinner" in st["shots"] and not any("sling" in s.lower() for s in st["shots"])
    assert [m["key"] for m in st["music_slots"]] == [s for s in sb.MUSIC_SLOTS if s[:5] != "round" or s[5:] in "123"]
    assert {a["key"] for a in st["abilities"]} == set(sb.ABILITIES)
    assert sb.page_state("", "no_such_title", "") == {"offered": False}


# --- PAD-2078: the battle built into a generated code mode (battle_build.py) ---------------------------------------

from pinball_decryptor.plugins.stern import battle_build as bb
from pinball_decryptor.plugins.stern import code_modes as cm


def _wav(path, seconds=0.2):
    import wave
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b"\0\0\0\0" * int(44100 * seconds))


@pytest.fixture
def gz_project(tmp_path, monkeypatch):
    port = _port("godzilla_le-1.16.port")
    monkeypatch.setattr(bb, "game_and_port", lambda _p: ("godzilla_le", port))
    proj = tmp_path / "proj"
    proj.mkdir()
    return str(proj)


def test_shot_masks_read_the_port():
    m = bb.shot_masks(_port("godzilla_le-1.16.port"))
    assert m["Left ramp"] and m["Right ramp"] and not m["Left ramp"] & m["Right ramp"]


def test_refresh_builds_the_code_mode_and_takes_it_away(gz_project, tmp_path):
    proj = gz_project
    assert bb.refresh(proj) is False                        # not ticked: nothing
    sb.set_on(proj, True)
    _wav(tmp_path / "a.wav")
    _wav(tmp_path / "b.wav")
    d = sb.load(proj, "godzilla_le", _port("godzilla_le-1.16.port"))
    d["music"]["intro"] = sb.store_file(proj, str(tmp_path / "a.wav"), "music_intro")
    d["music"]["ending"] = sb.store_file(proj, str(tmp_path / "b.wav"), "music_ending")
    sb.save(proj, d)
    assert bb.refresh(proj) is True
    out = bb.folder(proj)
    assert os.path.isfile(os.path.join(out, bb.GEN_DIR, bb.SLUG + ".padgfx"))
    assert bb.SLUG in cm.code_slugs(proj)
    spec = cm.load(proj, bb.SLUG)
    assert cm.validate(spec, out) == []
    assert spec.music == "music_intro.wav" and dict(spec.beds) == {"ending": "music_ending.wav"}
    src = open(os.path.join(out, bb.SLUG + ".c"), encoding="utf-8").read()
    assert '#define BATTLE_SLUG "kaiju_battle"' in src and '"music intro music\\n"' in src
    assert '"music ending ending\\n"' in src and "PM_REGISTER" in src
    assert '"flippers 5 2\\n"' in src                    # the preset's: both left flippers, the right one
    assert bb.refresh(proj) is False                        # nothing changed: nothing written
    d["rounds"][0]["seconds"] = 90
    sb.save(proj, d)
    assert bb.refresh(proj) is True
    assert '"round 1 90 ' in open(os.path.join(out, bb.SLUG + ".c"), encoding="utf-8").read()
    sb.set_on(proj, False)
    assert bb.refresh(proj) is True and not os.path.exists(out)


def test_refresh_leaves_an_owners_mode_alone(gz_project):
    proj = gz_project
    own = bb.folder(proj)
    os.makedirs(own)
    open(os.path.join(own, bb.SLUG + ".c"), "w").close()
    assert bb.refresh(proj) is False and os.path.isfile(os.path.join(own, bb.SLUG + ".c"))
    sb.set_on(proj, True)
    with pytest.raises(sb.BattleError, match="a mode of your own has it"):
        bb.refresh(proj)
    assert os.path.isfile(os.path.join(own, bb.SLUG + ".c"))


def test_only_wav_music_is_taken(tmp_path):
    (tmp_path / "song.mp3").write_bytes(b"x")
    with pytest.raises(sb.BattleError):
        sb.store_file(str(tmp_path / "p"), str(tmp_path / "song.mp3"), "music_intro")


def test_runtime_has_the_flipper_freeze():
    sdk = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
    h = open(os.path.join(sdk, "pad_mode.h"), encoding="utf-8").read()
    assert "int pm_flipper_freeze(unsigned mask);" in h and "unsigned pm_flippers_frozen(void);" in h
    c = open(os.path.join(sdk, "battle_mode.c"), encoding="utf-8").read()
    assert "pm_flipper_freeze(" in c and "pm_challenge_add(" in c


# ---- round 2: the fight screen (fighters over the place, their animations, the game's screen covered) -------------
def _gif(path, n=30, size=(200, 260)):
    from PIL import Image, ImageDraw
    frames = []
    for k in range(n):
        im = Image.new("RGBA", size, (0, 0, 0, 0))
        ImageDraw.Draw(im).rectangle([20 + k, 30, 120 + k, 230], fill=(200, 40, 40, 255))
        frames.append(im)
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=50, loop=0, disposal=2)


def test_sprite_settings_and_anim_lines():
    f = sb.clean_fighter({"name": "x", "sprite": {"hit": "battle/a.gif", "fps": 99, "flip": 1, "junk": 1}})
    assert f["sprite"] == {"idle": "", "hit": "battle/a.gif", "special": "", "hurt": "", "fps": 30, "flip": True,
                           "hold": 2, "shake": True, "front": False}
    assert sb.clean_fighter({})["sprite"]["fps"] == 0
    d = sb.defaults("godzilla_le", _port("godzilla_le-1.16.port"))
    masks = bb.shot_masks(_port("godzilla_le-1.16.port"))
    text = sb.cfg_text(d, masks, anims=[(0, 2, "hit", "s1_3_hit", 300, 378, 6, 24, 15.0, False)])
    assert "anim 1 3 hit s1_3_hit 300 378 6 24 15 0" in text.splitlines()
    assert ".mp4" in sb.SPRITE_EXTS and ".gif" in sb.SPRITE_EXTS


def test_sprite_frames_thin_fit_and_flip(tmp_path):
    _gif(tmp_path / "a.gif", n=40, size=(500, 600))
    frames, fps = bb.sprite_frames(str(tmp_path / "a.gif"))
    assert len(frames) == bb.SPRITE_FRAMES and fps == pytest.approx(20 * 24 / 40)   # 40 at 20 fps -> 24 at 12
    assert frames[0].size[0] <= bb.SPRITE_BOX[0] and frames[0].size[1] <= bb.SPRITE_BOX[1]
    flipped, _ = bb.sprite_frames(str(tmp_path / "a.gif"), fps=8, flip=True)
    assert _ == 8 * 24 / 40
    assert flipped[0].getbbox() != frames[0].getbbox() or flipped[0].tobytes() != frames[0].tobytes()


def test_refresh_packs_animations_and_place_skylines(gz_project, tmp_path):
    from PIL import Image
    from pinball_decryptor.plugins.stern import gfx_set
    proj = gz_project
    sb.set_on(proj, True)
    _gif(tmp_path / "hit.gif")
    Image.new("RGBA", (120, 200), (0, 200, 0, 255)).save(tmp_path / "stand.png")
    (tmp_path / "bad.gif").write_bytes(b"not a gif")
    d = sb.load(proj, "godzilla_le", _port("godzilla_le-1.16.port"))
    d["fighters"][0][0]["sprite"]["hit"] = sb.store_file(proj, str(tmp_path / "hit.gif"), "f1_hit")
    d["fighters"][1][2]["sprite"]["idle"] = sb.store_file(proj, str(tmp_path / "stand.png"), "f2_idle")
    d["fighters"][1][2]["sprite"]["special"] = sb.store_file(proj, str(tmp_path / "bad.gif"), "f2_special")
    sb.save(proj, d)
    said = []
    assert bb.refresh(proj, log=said.append) is True
    out = bb.folder(proj)
    with open(os.path.join(out, bb.GEN_DIR, bb.SLUG + ".padgfx"), "rb") as f:
        names = {p["name"] for p in gfx_set.read(f.read())["pictures"]}
    assert {"s1_1_hit", "s2_3_idle"} <= names and "s2_3_special" not in names
    assert {sb.place_picture_name(i) for i in range(len(d["locations"]))} <= names   # skylines, no files needed
    assert any("special animation" in m and "left out" in m for m in said)
    src = open(os.path.join(out, bb.SLUG + ".c"), encoding="utf-8").read()
    assert '"anim 1 1 hit s1_1_hit ' in src and '"anim 2 3 idle s2_3_idle ' in src and " 1\\n\"" in src
    d["fighters"][0][0]["sprite"]["fps"] = 6                # a speed change rebuilds (30 frames thinned to 24: 5)
    sb.save(proj, d)
    assert bb.refresh(proj) is True
    assert re.search(r'"anim 1 1 hit s1_1_hit \d+ \d+ \d+ \d+ 5 0\\n"',
                     open(os.path.join(out, bb.SLUG + ".c"), encoding="utf-8").read())


def test_animations_shrink_so_the_set_stays_under_the_machines_cap(gz_project, tmp_path, monkeypatch):
    """the runtime loads no picture set over GFX_FILE_MAX (96 MB) and the battle then shows no pictures at all:
    sprites for both sides once came to 103 MB on the rig"""
    from PIL import Image
    from pinball_decryptor.plugins.stern import coop_play as CP
    proj = gz_project
    sb.set_on(proj, True)
    assert bb.refresh(proj) is True
    gfx = os.path.join(bb.folder(proj), bb.GEN_DIR, bb.SLUG + ".padgfx")
    base = os.path.getsize(gfx)                             # every picture but the animations
    Image.new("RGBA", bb.SPRITE_BOX, (0, 200, 0, 255)).save(tmp_path / "stand.png")
    d = sb.load(proj, "godzilla_le", _port("godzilla_le-1.16.port"))
    for side in (0, 1):
        for i in range(3):
            d["fighters"][side][i]["sprite"]["idle"] = sb.store_file(proj, str(tmp_path / "stand.png"), "s%d%d" % (side, i))
    sb.save(proj, d)
    monkeypatch.setattr(CP, "DRAWN_SET_ROOM", 0)
    monkeypatch.setattr(CP, "DRAWN_SET_MAX", base + 600_000)   # room for about a fifth of the frames
    said = []
    assert bb.refresh(proj, log=said.append) is True
    assert os.path.getsize(gfx) <= base + 600_000
    assert any("stored at" in m and "fit in" in m for m in said), said
    src = open(os.path.join(bb.folder(proj), bb.SLUG + ".c"), encoding="utf-8").read()
    w, h = map(int, re.search(r'"anim 1 1 idle s1_1_idle (\d+) (\d+) ', src).groups())
    assert w < bb.SPRITE_BOX[0] and h < bb.SPRITE_BOX[1]    # the cfg has the frames' new size


def test_rounds_draw_the_fight_screen_over_the_games():
    src = open(bb.source_file(), encoding="utf-8").read()
    begin = src[src.index("static void round_begin"):src.index("static void drain_tick")]
    assert "pm_gfx_cover(1," in begin and "pm_gfx_cover(0" not in begin   # none of the game's city screen shows
    assert "case P_ROUND:  draw_stage(0); draw_hud();" in src
    assert "act(by, A_HIT);" in src and "act(s, A_SPECIAL);" in src


def _fn(src, name):
    import re
    m = re.search(r"static void %s\([^;{]*\)\s*\{" % name, src) or re.search(r" %s\([^;{]*\)\s*\{" % name, src)
    i = m.start()                                               # the definition, not a forward declaration
    return src[i:src.index("\n}\n", i)]


# ---- round 4: the next screen at once, hidden combos, abilities by themselves, the fighters in the ending -----------
def test_a_rounds_end_goes_straight_on_while_the_ball_drains():
    src = open(bb.source_file(), encoding="utf-8").read()
    assert "P_DRAIN" not in src                       # no screen that only waits for the ball (DoomWalrus666's pause)
    end = _fn(src, "round_end")
    assert "b.draining = 1;" in end and "round_next();" in end
    nxt = _fn(src, "round_next")                      # PAD-2844: what comes after it, past the round winner's screen
    assert "combo_start();" in nxt and "phase(P_READY);" in nxt and "ending(" in nxt
    tick = _fn(src, "on_tick")
    assert "drain_tick();" in tick and "round_begin();\n        break;" in tick and "!b.draining" in tick
    drain = _fn(src, "drain_tick")                    # a ball held in the scoop is home too, not a 40 s wait
    assert "PM_HELD_SCOOP" in drain and "25000u" in drain


def test_abilities_fire_by_themselves():
    src = open(bb.source_file(), encoding="utf-8").read()
    assert "PM_BTN_ACTION" not in _fn(src, "step_round")
    power = _fn(src, "power_up")
    assert "fire(s);" in power and "autofire" not in power
    d = sb.defaults("godzilla_le")
    assert "auto" not in d["fighters"][0][0]["ability"]
    old = dict(d, fighters=[[dict(f, ability=dict(f["ability"], auto=False)) for f in side] for side in d["fighters"]])
    assert "auto" not in sb.clean(old)["fighters"][1][2]["ability"]


def test_combos_show_then_hide_differ_and_heal_the_winner():
    src = open(bb.source_file(), encoding="utf-8").read()
    step = _fn(src, "step_combo")
    show = step[step.index("case C_SHOW:"):step.index("case C_RESULT:")]
    assert "return;" in show and "PM_BTN" not in show and "pm_input_reset();" in show   # no entry while it shows
    assert "combo_turn(1);" in step and "combo_over();" in step
    new = _fn(src, "combo_new")
    assert "combo_prev" in new and "!s_eq(b.combo_seq, b.combo_prev)" in new     # player 2's is never player 1's
    assert "combo_new();" in _fn(src, "combo_turn")
    assert "'?'" in _fn(src, "draw_combo")
    over = _fn(src, "combo_over")
    assert "cfg.combo_heal" in over and "b.health[w] += add;" in over and "harm(" not in step
    d = sb.defaults("godzilla_le")
    c = sb.clean(dict(d, combo={"on": True, "count": 2, "first": 5, "grow": 0, "seconds": 1, "show": 99,
                                "heal": 150}))["combo"]
    assert (c["seconds"], c["show"], c["heal"]) == (2, 10, 100)
    old = dict(d, combo={"on": True, "count": 5, "first": 4, "grow": 1, "seconds": 10}, combo_damage=5)
    cl = sb.clean(old)
    assert "combo_damage" not in cl and cl["combo"]["show"] == 3 and cl["combo"]["heal"] == 20


def test_the_ending_knocks_the_fighters_own_bodies():
    src = open(bb.source_file(), encoding="utf-8").read()
    end = _fn(src, "draw_ending")
    assert "portrait(" not in end and "body(l, " in end and "body(w, " in end
    assert "body(s, what" in _fn(src, "draw_fighter")


# ---- round 3: the mode's new name, and each fighter's intro video ----------------------------------------------------
def test_godzilla_battle_is_named_split_flipper_kaiju_battle(tmp_path):
    d = sb.defaults("godzilla_le")
    assert d["title"] == "SPLIT FLIPPER KAIJU BATTLE" and len(d["title"]) <= sb.TITLE_MAX
    proj = str(tmp_path)
    old = dict(d, title="KAIJU BATTLE")                     # saved before the rename: takes the new name
    sb.save(proj, old)
    assert sb.load(proj, "godzilla_le")["title"] == "SPLIT FLIPPER KAIJU BATTLE"
    sb.save(proj, dict(d, title="MONSTER MASH"))            # the owner's own title stays
    assert sb.load(proj, "godzilla_le")["title"] == "MONSTER MASH"
    src = open(bb.source_file(), encoding="utf-8").read()
    assert "char title[32]" in src and "s_cpy(t, sizeof t, cfg.title, 31);" in src


def test_intro_field_and_cfg_lines():
    d = sb.defaults("godzilla_le", _port("godzilla_le-1.16.port"))
    assert all(f["intro"] == "" for side in d["fighters"] for f in side)
    assert sb.intro_cue(0, 2) == "f1_3" and cm.CUE_RE.match(sb.intro_cue(1, 9))
    text = sb.cfg_text(d, _masks(_port("godzilla_le-1.16.port")), intros=[(0, 2), (1, 0)])
    assert "intro 1 3 f1_3\n" in text and "intro 2 1 f2_1\n" in text
    assert ".mp4" in sb.VIDEO_EXTS and ".mp4" in sb.SPRITE_EXTS


def _mp4(path, seconds=1.5, sound=True):
    import subprocess
    from pinball_decryptor.plugins.stern import film_cut
    try:
        ff = film_cut._ffmpeg(None)
    except Exception:                                       # noqa: BLE001
        pytest.skip("no ffmpeg")
    cmd = [ff, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=30:duration=%s" % seconds]
    if sound:
        cmd += ["-f", "lavfi", "-i", "sine=frequency=440:duration=%s" % seconds]
    cmd += ["-pix_fmt", "yuv420p", "-shortest", str(path)]
    subprocess.run(cmd, check=True, capture_output=True)


def test_refresh_packs_intro_videos_as_clips_with_their_sound(gz_project, tmp_path):
    proj = gz_project
    sb.set_on(proj, True)
    _mp4(tmp_path / "gojira.mp4")
    _mp4(tmp_path / "rodan.mp4", sound=False)
    d = sb.load(proj, "godzilla_le", _port("godzilla_le-1.16.port"))
    d["fighters"][0][1]["intro"] = sb.store_file(proj, str(tmp_path / "gojira.mp4"), "fighters_0_1_intro")
    d["fighters"][1][3]["intro"] = sb.store_file(proj, str(tmp_path / "rodan.mp4"), "fighters_1_3_intro")
    sb.save(proj, d)
    said = []
    assert bb.refresh(proj, log=said.append) is True
    out = bb.folder(proj)
    spec = cm.load(proj, bb.SLUG)
    assert cm.validate(spec, out) == []
    assert dict(spec.clips) == {"f1_2": "intro_f1_2.mp4", "f2_4": "intro_f2_4.mp4"}
    assert dict(spec.calls) == {"f1_2": {"wav": "intro_f1_2.wav", "duck": False}}  # the silent video brings no call
    assert spec.call_noduck() == {"f1_2"}                   # round 10: the music stays up under an intro
    assert any("plays silent" in m for m in said)
    src = open(os.path.join(out, bb.SLUG + ".c"), encoding="utf-8").read()
    assert '"intro 1 2 f1_2\\n"' in src and '"intro 2 4 f2_4\\n"' in src
    assert bb.refresh(proj) is False
    d["fighters"][1][3]["intro"] = ""                       # taken off: its clip goes
    sb.save(proj, d)
    assert bb.refresh(proj) is True
    assert not os.path.exists(os.path.join(out, "intro_f2_4.mp4"))
    assert dict(cm.load(proj, bb.SLUG).clips) == {"f1_2": "intro_f1_2.mp4"}


def test_runtime_plays_player_1s_intro_then_player_2s():
    src = open(bb.source_file(), encoding="utf-8").read()
    step = src[src.index("static void step_clips"):src.index("static void step_select")]
    assert "pm_gfx_cover(0, 0);" in step and "pa_clip_full(&own, cue);" in step and "pa_call(&own, cue);" in step
    assert "!pm_clip_playing()" in step and "pm_clip_taken() != b.clip_taken" in step and "CLIP_MAX_MS" in step
    assert "b.clip_who++" in src and "if (b.clip_who >= 2) { phase(P_INTRO); return; }" in step
    # skipped by both flippers together, never by Start or Action (DoomWalrus666)
    assert 'both_flippers(in)) clip_done("skipped")' in step
    assert "PM_BTN_START" not in step and "PM_BTN_ACTION" not in step
    helper = src[src.index("static int both_flippers"):src.index("static void clip_done")]
    assert "l->down && r->down && (l->pressed || r->pressed)" in helper
    assert src.count("intros();") == 2                     # after the picks, or after the place


# ---- round 6: the ball at round 1, a proper end, bonus shots, the combo's intro and pauses, music modes, auto quit ---
def test_bonus_shots_clean_and_migrate():
    d = sb.defaults("godzilla_le")
    r = sb.clean(dict(d, rounds=[{"lit": "random", "double": True}]))["rounds"][0]
    assert r["bonus"] == 1 and "double" not in r
    r = sb.clean(dict(d, rounds=[{"bonus": 9, "bonus_x": 5, "bonus_look": "x", "bonus_move": "y",
                                  "bonus_every": 1}]))["rounds"][0]
    assert (r["bonus"], r["bonus_look"], r["bonus_move"]) == (sb.BONUS_MAX, "blink", "hit") and "bonus_x" not in r
    assert 2 <= r["bonus_every"] <= 60 and r["bonus3"] == 0
    # round 7: a round saved as one 3x group becomes the 3x group, and both groups can be lit at once
    r = sb.clean(dict(d, rounds=[{"bonus": 2, "bonus_x": 3, "bonus_look": "fade", "bonus_move": "both",
                                  "bonus_every": 7}]))["rounds"][0]
    assert (r["bonus"], r["bonus3"], r["bonus3_look"], r["bonus3_move"], r["bonus3_every"]) == (0, 2, "fade", "both", 7)
    r = sb.clean(dict(d, rounds=[{"bonus": 2, "bonus_look": "fade", "bonus_move": "time", "bonus_every": 5,
                                  "bonus3": 1, "bonus3_look": "blink", "bonus3_move": "hit"}]))["rounds"][0]
    port = _port("godzilla_le-1.16.port")
    d = sb.defaults("godzilla_le", port)
    txt = sb.cfg_text(sb.clean(dict(d, rounds=[dict(d["rounds"][0], **r)] + d["rounds"][1:])), _masks(port))
    assert [x for x in txt.splitlines() if x.startswith("round 1 ")][0].endswith(" 2 1 0 0 2 fade time 5 1 blink hit 10 0 blink hit 10")


def test_combo_intro_pause_and_idle_clean():
    d = sb.defaults("godzilla_le")
    c = sb.clean(dict(d, combo=dict(d["combo"], intro=99, pause=-3)))
    assert (c["combo"]["intro"], c["combo"]["pause"]) == (15, 0)
    assert sb.clean(dict(d, idle=33))["idle"] == 35 and sb.clean(dict(d, idle=999))["idle"] == sb.IDLE_MAX
    assert sb.clean(dict(d, idle=0))["idle"] == 0
    assert len(sb.IDLE_HELP) <= 63
    assert "setting 0x1234" in sb.idle_cfg_text(0x1234).splitlines()


def test_music_per_music_mode():
    assert sb.music_key("round1", 1) == "round1" and sb.music_key("round1", 2) == "round1@2"
    assert len(sb.MUSIC_KEYS) == len(sb.MUSIC_SLOTS) * sb.MUSIC_MODES_MAX
    d = sb.defaults("godzilla_le")
    m = sb.clean(dict(d, music={"round1@2": "battle/a.wav", "round1@9": "battle/b.wav", "bogus": "x"}))["music"]
    assert m.get("round1@2") == "battle/a.wav" and "round1@9" not in m and "bogus" not in m
    st = sb.set_path(d, "music.combo@3", "battle/c.wav")
    assert st["music"]["combo@3"] == "battle/c.wav"


def test_page_state_offers_the_new_lists(gz_project):
    st = sb.page_state(gz_project, "godzilla_le", _port("godzilla_le-1.16.port"))
    assert [m["value"] for m in st["music_modes"]] == [str(m) for m in range(1, 9)]
    assert set(st["music_slots"][0]["files"]) == {str(m) for m in range(1, 9)}
    assert [x["value"] for x in st["bonus_moves"]] == list(sb.BONUS_MOVES)
    assert [x["value"] for x in st["bonus_looks"]] == list(sb.BONUS_LOOKS)


def test_music_modes_build_their_own_beds_and_raise_the_music_mode_count(gz_project, tmp_path):
    from pinball_decryptor.plugins.stern import sound_modes as sm
    proj = gz_project
    sb.set_on(proj, True)
    _wav(tmp_path / "a.wav")
    d = sb.load(proj, "godzilla_le", _port("godzilla_le-1.16.port"))
    d["music"]["round1@3"] = sb.store_file(proj, str(tmp_path / "a.wav"), "music_round1@3")
    sb.save(proj, d)
    assert sm.battle_top(proj) == 3
    assert bb.refresh(proj) is True
    src = open(os.path.join(bb.folder(proj), bb.SLUG + ".c"), encoding="utf-8").read()
    assert '"music round1@3 ' in src
    sb.set_on(proj, False)
    assert sm.battle_top(proj) == 0


def test_battle_auto_quit_row():
    from pinball_decryptor.plugins.stern import engine as en
    from pinball_decryptor.plugins.stern import menu_settings as ms
    assert ms.BATTLE_IDLE in ms.SETTINGS and ms.CEILINGS[ms.BATTLE_IDLE] == sb.IDLE_VALUES
    menu = en._BattleIdleMenu(None, 60)
    key, n, names, extra = menu.wanted()
    assert key == "battle_idle" and n == sb.IDLE_VALUES and extra["default"] == 13 and extra["help_text"] == sb.IDLE_HELP


def test_runtime_serves_at_round_one_and_ends_without_a_bonus():
    src = open(bb.source_file(), encoding="utf-8").read()
    assert "pm_challenge_hold_serve((unsigned)slot_claimed, 1)" in src
    assert "pm_challenge_serve()" not in _fn(src, "ready_first") and "pm_challenge_serve()" in _fn(src, "round_begin") and "if (in_phase() > 6500u) ready_first();" in src
    end = src[src.index("static void ending(const char *why)\n{"):src.index("static int end_game(")]
    assert "decide();" in end and "pm_score_add(" in _fn(src, "decide")
    assert "pm_challenge_end_game()" in src[src.index("static int end_game("):]   # PAD-2222: the whole game
    assert "end_game(" in _fn(src, "on_ball_end") and '"the ending is over"' in _fn(src, "on_tick")


def test_runtime_bonus_shots_combo_pauses_music_modes_and_auto_quit():
    src = open(bb.source_file(), encoding="utf-8").read()
    shot = _fn(src, "on_shot")
    assert "b.bon[s][1] & hit" in shot and "pick_group(s, g, b.bon[s][g] & hit, 0)" in shot
    assert "r->g[gi]" in _fn(src, "parse") and "PM_LAMP_PULSE" in _fn(src, "light")
    assert "PM_LAMP_PULSE" in _fn(src, "light")
    step = _fn(src, "step_combo")
    assert "case C_INTRO:" in step and "case C_TURN:" in step and "cfg.combo_pause" in step
    assert "PLAYER %d - YOUR TURN" in _fn(src, "draw_combo")
    assert "pm_music_mode()" in _fn(src, "music")
    idle = _fn(src, "idle_tick")
    assert "PM_BTN_LEFT" in idle and "PM_BTN_RIGHT" in idle and "hold(1)" in idle and "end_game(" not in idle
    quit = _fn(src, "quit_tick")                 # the game ends once the ball is home, not with it out
    assert "pm_ball_in_shooter_lane()" in quit and "PM_HELD_SCOOP" in quit and "end_game(" in quit
    assert "nobody is playing - the ball drained" in _fn(src, "on_ball_end")
    assert 'pm_cfg_setting("battleidle.cfg", (int)cfg.idle)' in src


# ---- round 7: 2x and 3x bonus shots lit at once, fighter select music, music modes 5 to 8 ---------------------------
def test_round7_music_select_and_eight_music_modes():
    from pinball_decryptor.plugins.stern import sound_modes as SM, code_modes as CM, block_modes as BM
    assert sb.MUSIC_MODES_MAX == SM.MAX_MODES == 8
    assert sb.MUSIC_SLOTS[0] == "select" and sb.MUSIC_TIPS["select"]
    assert len(sb.MUSIC_KEYS) - 1 <= CM.MAX_BEDS == BM.MAX_BEDS     # every part in every music mode fits on beds
    hdr = open(os.path.join(os.path.dirname(bb.source_file()), "pad_mode_assets.h"), encoding="utf-8").read()
    assert re.search(r"#define PA_BEDS_MAX\s+%d\b" % CM.MAX_BEDS, hdr)
    port = _port("godzilla_le-1.16.port")
    d = sb.defaults("godzilla_le", port)
    txt = sb.cfg_text(sb.clean(d), _masks(port), music={"select": "music", "intro@6": "intro_m6"})
    assert "music select music" in txt and "music intro@6 intro_m6" in txt
    src = open(bb.source_file(), encoding="utf-8").read()
    assert '"ending", "select",' in src and "#define NMUSIC 8" in src
    assert "music(bed_of(M_SELECT)[0] ? M_SELECT : 0)" in src
    assert "if (bed_of(M_SELECT)[0]) music(0);" in _fn(src, "intros")


# ---- round 8: save the battle to a file and load it in another project ------------------------------------------

def test_battle_file_round_trip_to_another_project(tmp_path):
    import zipfile
    from PIL import Image
    le, pro = _port("godzilla_le-1.16.port"), _port("godzilla_pro-1.16.port")
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    _wav(tmp_path / "s.wav")
    Image.new("RGB", (20, 30), (200, 0, 0)).save(tmp_path / "f.png")
    d = sb.load(str(a), "godzilla_le", le)
    d["on"] = True
    d["title"] = "MONSTER MASH"
    d["fighters"][0][0]["name"] = "BIG G"
    d["fighters"][0][0]["picture"] = sb.store_file(str(a), str(tmp_path / "f.png"), "fighters_0_0_picture")
    d["music"]["select"] = sb.store_file(str(a), str(tmp_path / "s.wav"), "music_select")
    d["music"]["round1@6"] = sb.store_file(str(a), str(tmp_path / "s.wav"), "music_round1@6")
    d["locations"][0]["picture"] = "battle/gone.png"                       # named but its file is not there
    d["rounds"][2]["bonus3"] = 1
    d["sides"][0]["shots"] = d["sides"][0]["shots"] + ["NOT ON THIS GAME"]
    sb.save(str(a), d)
    out = str(tmp_path / ("mine" + sb.FILE_EXT))
    n, gone = sb.export_file(str(a), sb.load(str(a), "godzilla_le", le), out)
    assert n == 3 and gone == ["battle/gone.png"]
    with zipfile.ZipFile(out) as z:
        names = set(z.namelist())
    assert names == {"battle.json", "battle/fighters_0_0_picture.png", "battle/music_select.wav",
                     "battle/music_round1@6.wav"}
    assert not os.path.exists(out + ".part")
    sb.set_on(str(b), False)
    got = sb.import_file(str(b), "godzilla_pro", pro, out)
    assert got["files"] == 3 and got["gone"] == ["battle/gone.png"]
    assert "NOT ON THIS GAME" in got["shots_dropped"]
    c = sb.load(str(b), "godzilla_pro", pro)
    assert not c["on"]                                                      # on or off stays as the project had it
    assert c["title"] == "MONSTER MASH" and c["fighters"][0][0]["name"] == "BIG G" and c["rounds"][2]["bonus3"] == 1
    assert c["music"] == {"select": "battle/music_select.wav", "round1@6": "battle/music_round1@6.wav"}
    assert sb.asset_path(str(b), c["fighters"][0][0]["picture"]) and c["locations"][0]["picture"] == ""
    have = {x for x, _ in sb.port_shot_places(pro)}
    assert c["sides"][0]["shots"] and set(c["sides"][0]["shots"]) <= have


def test_battle_file_refuses_junk_and_stray_paths(tmp_path):
    import zipfile, json
    port = _port("godzilla_le-1.16.port")
    proj = tmp_path / "p"
    proj.mkdir()
    (tmp_path / "x.padbattle").write_bytes(b"not a zip")
    with pytest.raises(sb.BattleError):
        sb.import_file(str(proj), "godzilla_le", port, str(tmp_path / "x.padbattle"))
    with zipfile.ZipFile(tmp_path / "y.padbattle", "w") as z:
        z.writestr("other.json", "{}")
    with pytest.raises(sb.BattleError):
        sb.import_file(str(proj), "godzilla_le", port, str(tmp_path / "y.padbattle"))
    d = sb.load(str(proj), "godzilla_le", port)
    d["music"]["intro"] = "battle/../../evil.wav"
    d["fighters"][0][0]["picture"] = "battle/ok.png"
    with zipfile.ZipFile(tmp_path / "z.padbattle", "w") as z:
        z.writestr("battle.json", json.dumps({"format": 1, "settings": d}))
        z.writestr("battle/../../evil.wav", b"x")
        z.writestr("battle/ok.png", b"png")
        z.writestr("battle/run.exe", b"x")
    got = sb.import_file(str(proj), "godzilla_le", port, str(tmp_path / "z.padbattle"))
    assert got["files"] == 1 and not (tmp_path / "evil.wav").exists()
    assert sorted(os.listdir(proj / "battle")) == ["ok.png"]
    c = sb.load(str(proj), "godzilla_le", port)
    assert "intro" not in c["music"] and c["fighters"][0][0]["picture"] == "battle/ok.png"
    with zipfile.ZipFile(tmp_path / "f.padbattle", "w") as z:
        z.writestr("battle.json", json.dumps({"format": 99, "settings": d}))
    with pytest.raises(sb.BattleError):
        sb.import_file(str(proj), "godzilla_le", port, str(tmp_path / "f.padbattle"))
    assert sb.load(str(proj), "no_such_title", "") is None
    with pytest.raises(sb.BattleError):
        sb.import_file(str(proj), "no_such_title", "", str(tmp_path / "z.padbattle"))


def test_battle_page_has_save_and_load():
    with open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "battle_page.js"),
              encoding="utf-8") as f:
        js = f.read()
    with open(os.path.join(ROOT, "pinball_decryptor", "webui", "tabs", "playopts.py"), encoding="utf-8") as f:
        py = f.read()
    for name in ("battle_export", "battle_import"):
        assert 'call("playopts.%s")' % name in js and "def %s(self):" % name in py


# ---- round 9: shots that change hands between the players -----------------------------------------------------------

def test_swap_shots_clean_and_cfg_line():
    port = _port("godzilla_le-1.16.port")
    masks = _masks(port)
    d = sb.defaults("godzilla_le", port)
    assert all(r["swap"] == [] and r["swap_every"] == 10 and r["swap_first"] == 1 for r in d["rounds"])
    assert not any(x.startswith("swap ") for x in sb.cfg_text(d, masks).splitlines())
    d["rounds"][0].update(swap=["Right ramp", "Right ramp", ""], swap_every=1, swap_first="2")
    d["rounds"][1].update(swap=["Right ramp", "Left ramp"], swap_every=30, swap_first=7)
    c = sb.clean(d)
    assert c["rounds"][0]["swap"] == ["Right ramp"] and c["rounds"][0]["swap_every"] == 2
    assert c["rounds"][0]["swap_first"] == 2 and c["rounds"][1]["swap_first"] == 1
    assert sb.clean(dict(d, rounds=[dict(d["rounds"][0], swap_every=999)]))["rounds"][0]["swap_every"] == 120
    lines = sb.cfg_text(c, masks).splitlines()
    assert "swap 1 0x%x 2 2" % masks["Right ramp"] in lines
    assert "swap 2 0x%x 30 1" % (masks["Right ramp"] | masks["Left ramp"]) in lines
    assert lines.index("swap 1 0x%x 2 2" % masks["Right ramp"]) == lines.index(
        [x for x in lines if x.startswith("round 1 ")][0]) + 1
    c["rounds"][2]["swap"] = ["NOT ON THIS GAME"]
    assert any("Round 3's swapping shot NOT ON THIS GAME is not on this game" in p
               for p in sb.problems(c, list(masks)))


def test_battle_file_drops_swap_shots_the_game_lacks(tmp_path):
    le, pro = _port("godzilla_le-1.16.port"), _port("godzilla_pro-1.16.port")
    have = {x for x, _ in sb.port_shot_places(pro)}
    lacks = sorted({x for x, _ in sb.port_shot_places(le)} - have)
    assert lacks, "the LE has a shot the Pro lacks"
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    d = sb.load(str(a), "godzilla_le", le)
    d["rounds"][0].update(swap=["Right ramp", lacks[0]], swap_every=10, swap_first=2)
    d["rounds"][1].update(swap=["Right ramp"], swap_every=30)
    sb.save(str(a), d)
    out = str(tmp_path / ("s" + sb.FILE_EXT))
    sb.export_file(str(a), sb.load(str(a), "godzilla_le", le), out)
    got = sb.import_file(str(b), "godzilla_pro", pro, out)
    assert lacks[0] in got["shots_dropped"]
    c = sb.load(str(b), "godzilla_pro", pro)
    assert c["rounds"][0]["swap"] == ["Right ramp"] and c["rounds"][0]["swap_first"] == 2
    assert c["rounds"][1]["swap"] == ["Right ramp"] and c["rounds"][1]["swap_every"] == 30
    assert not sb.problems(c, [x for x, _ in sb.port_shot_places(pro)])


def test_runtime_and_page_swap_shots():
    with open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "battle_mode.c"), encoding="utf-8") as f:
        c = f.read()
    assert 's_eq(w, "swap")' in c and "b.swap_who = !b.swap_who" in c
    assert "SWAP IN %lu" in c and "%u %s EVERY %u SECONDS" in c and "SHOT SWAPS" in c and "shots 0x%llx swap to player %d" in c
    assert "b.lit[s] |= held;" in c                         # always lit for whoever holds them
    assert "r->swap && b.next_swap < b.round_t0 + b.round_ms" in c   # no swap as the round ends
    with open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "battle_page.js"),
              encoding="utf-8") as f:
        js = f.read()
    assert "rounds.${i}.swap`" in js and "rounds.${i}.swap_every" in js and "rounds.${i}.swap_first" in js
    assert "Shots that change hands" in js

def test_fighter_size_clean_cfg_and_battle_file(tmp_path):
    """Round 10 ("make the on-screen characters much larger"): the fighters' size, 200 % by default."""
    port = _port("godzilla_le-1.16.port")
    masks = _masks(port)
    d = sb.defaults("godzilla_le", port)
    c = sb.clean(d)
    assert c["size"] == sb.SIZE_DEFAULT == 200 and "size 200" in sb.cfg_text(c, masks).splitlines()
    assert sb.clean(dict(d, size=40))["size"] == 100 and sb.clean(dict(d, size=900))["size"] == 200
    assert sb.clean(dict(d, size="x"))["size"] == 200
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    d = sb.load(str(a), "godzilla_le", port)
    d["size"] = 150
    sb.save(str(a), d)
    assert sb.load(str(a), "godzilla_le", port)["size"] == 150
    out = str(tmp_path / ("s" + sb.FILE_EXT))
    sb.export_file(str(a), sb.load(str(a), "godzilla_le", port), out)
    sb.import_file(str(b), "godzilla_le", port, out)
    assert sb.load(str(b), "godzilla_le", port)["size"] == 150


def test_runtime_and_page_fighter_size():
    with open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "battle_mode.c"), encoding="utf-8") as f:
        c = f.read()
    assert 's_eq(w, "size")' in c and "cfg.size = 200;" in c
    assert "static float big(int s)" in c and "top = (FEET - 6) / FIGHTER_H" in c    # never taller than the screen
    assert "z = big(s), sc = z" in _fn(c, "draw_fighter") and "z = big(w), sc = z" in _fn(c, "draw_ending")
    assert "FIGHTER_WMAX / (float)an->fw" in _fn(c, "body")    # frames fit the box whatever size they were built
    assert "FIGHTER_H / (float)an->fh" in _fn(c, "body")       # round 12: by height, so a winged one is as tall
    assert bb.SPRITE_BOX == (600, 380)
    with open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "battle_page.js"),
              encoding="utf-8") as f:
        js = f.read()
    assert 'path="size"' in js and "Fighter size" in js


def test_each_fighter_own_size(tmp_path):
    """Round 11 ("adjust different characters on-screen size ... Ghidorah bigger than Godzilla"): a Size per
    fighter, 100 by default, written as an fsize line only when it differs, kept in battle files."""
    port = _port("godzilla_le-1.16.port")
    masks = _masks(port)
    d = sb.defaults("godzilla_le", port)
    c = sb.clean(d)
    assert all(f["size"] == 100 for side in c["fighters"] for f in side)
    assert not any(ln.startswith("fsize ") for ln in sb.cfg_text(c, masks).splitlines())
    c = sb.set_path(c, "fighters.1.0.size", 130)
    c = sb.set_path(c, "fighters.0.0.size", 10)
    assert c["fighters"][1][0]["size"] == 130 and c["fighters"][0][0]["size"] == 50
    lines = sb.cfg_text(c, masks).splitlines()
    assert "fsize 2 1 130" in lines and "fsize 1 1 50" in lines
    assert sb.clean_fighter({"size": "x"})["size"] == 100 and sb.clean_fighter({"size": 999})["size"] == 150
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    sb.save(str(a), c)
    assert sb.load(str(a), "godzilla_le", port)["fighters"][1][0]["size"] == 130
    out = str(tmp_path / ("s" + sb.FILE_EXT))
    sb.export_file(str(a), sb.load(str(a), "godzilla_le", port), out)
    sb.import_file(str(b), "godzilla_le", port, out)
    assert sb.load(str(b), "godzilla_le", port)["fighters"][1][0]["size"] == 130
    with open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "battle_mode.c"), encoding="utf-8") as f:
        src = f.read()
    assert 's_eq(w, "fsize")' in src and "unsigned size; " in src
    bg = src[src.index("static float big(int s)"):]; bg = bg[:bg.index("\n}\n")]
    assert "if (most > top) k *= top / most;" in bg and "fsize(fig(s))" in bg     # the tallest kept on screen
    assert "0.85f * big(l)" in _fn(src, "draw_ending")                            # the loser at its own size
    with open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "battle_page.js"),
              encoding="utf-8") as f:
        js = f.read()
    assert 'path=${at("size")}' in js and "b.fsize_max" in js


# ---- round 10 -------------------------------------------------------------------------------------------------------

def test_one_colour_shots_name_the_mono_inserts():
    le = sb.one_colour_shots(_port("godzilla_le-1.16.port"))
    pro = sb.one_colour_shots(_port("godzilla_pro-1.16.port"))
    assert "Right spinner" in pro and "Godzilla target" in le
    assert "Left ramp" not in le and "Right ramp" not in pro


def test_pop_bumper_is_offered_but_not_a_default_shot():
    port = _port("godzilla_le-1.16.port")
    names = [n for n, _ in sb.port_shot_places(port)] if isinstance(sb.port_shot_places(port), list) else list(sb.port_shot_places(port))
    pops = [n for n in names if re.search(r"(?i)pop", n)]
    assert pops
    assert not sb._NOT_PICKED.search(pops[0])
    sides = sb.default_sides(port)
    flat = [n for s in sides for n in s] if isinstance(sides, (list, tuple)) else list(sides)
    assert not any(re.search(r"(?i)pop", str(n)) for n in flat)


def test_frame_is_cleaned_into_range():
    assert sb.clean_frame(None) == sb.FRAME_DEFAULT
    assert sb.clean_frame({"zoom": 999, "x": -5, "y": 200}) == {"zoom": 300, "x": 0, "y": 100}
    assert sb.clean_fighter({})["frame"] == sb.FRAME_DEFAULT


def test_framed_cuts_by_zoom_and_point():
    from PIL import Image
    im = Image.new("RGB", (200, 200), (0, 0, 255))
    im.paste((255, 0, 0), (0, 0, 100, 200))                 # left half red
    plain = bb.framed(im, (100, 100))
    left = bb.framed(im, (100, 100), {"zoom": 200, "x": 0, "y": 50})
    right = bb.framed(im, (100, 100), {"zoom": 200, "x": 100, "y": 50})
    assert plain.size == left.size == (100, 100)
    assert left.convert("RGB").getpixel((50, 50))[0] > 200
    assert right.convert("RGB").getpixel((50, 50))[2] > 200


def test_fighter_scale_follows_size_and_preview_draws(gz_project):
    cfg = sb.load(gz_project, "godzilla_le", _port("godzilla_le-1.16.port"))
    cfg["fighters"][0][0]["size"] = 100
    a = bb.fighter_scale(cfg, 0, 0)
    cfg["fighters"][0][0]["size"] = 50
    assert bb.fighter_scale(cfg, 0, 0) < a
    png = bb.preview(gz_project, cfg, 0, 0)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    from PIL import Image
    import io
    assert Image.open(io.BytesIO(png)).size == bb.SCREEN


def test_select_grid_matches_the_mode():
    """Round 11: the app's select screen preview lays the cards out as battle_mode.c draw_select does."""
    import re
    src = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "battle_mode.c"), encoding="utf-8").read()
    got = {k: float(v) for k, v in re.findall(r"#define SEL_([XYWH]) ([0-9.]+)f", src)}
    assert (got["X"], got["Y"], got["W"], got["H"]) == bb._SEL
    assert "#define SEL_ASPECT (144.0f / 184.0f)" in src and bb._SEL_ASPECT == 144.0 / 184.0
    assert "portrait(s, b.cur[s], 1090, 300, 260, 300," in _fn(src, "draw_select") and bb._SEL_BIG == (1090, 300, 260, 300)
    assert bb.select_grid(6)[:2] == (3, 2)
    assert bb.select_grid(1)[:2] == (1, 1)
    for n in range(1, 13):
        cols, rows, cw, ch, x0, y0 = bb.select_grid(n)
        assert cols * rows >= n and x0 >= bb._SEL[0] - 0.5 and y0 >= bb._SEL[1] - 0.5
        assert y0 + rows * (ch + 34) - 34 <= bb._SEL[1] + bb._SEL[3] + 0.5


def test_select_preview_shows_the_portrait_as_framed(gz_project, tmp_path, monkeypatch):
    """Round 11 ("I need to be able to preview the portrait"): the select screen preview cuts the portrait by its
    zoom and place, so moving Across moves what the big card shows."""
    import io
    from PIL import Image
    pic = tmp_path / "half.png"
    im = Image.new("RGB", (400, 400), (0, 0, 255))
    im.paste((255, 0, 0), (0, 0, 200, 400))                 # left half red, right half blue
    im.save(pic)
    cfg = sb.load(gz_project, "godzilla_le", _port("godzilla_le-1.16.port"))
    f = cfg["fighters"][0][0]
    f["picture"] = "half.png"
    monkeypatch.setattr(sb, "asset_path", lambda project, rel: str(pic) if rel == "half.png" else "")

    def big_card(x):
        f["frame"] = {"zoom": 200, "x": x, "y": 50}
        png = bb.select_preview(gz_project, cfg, 0, 0)
        shot = Image.open(io.BytesIO(png)).convert("RGB")
        assert shot.size == bb.SCREEN
        return shot.getpixel((1090, 300))
    left, right = big_card(0), big_card(100)
    assert left[0] > 200 and left[2] < 60
    assert right[2] > 200 and right[0] < 60


def test_special_hold_and_shake(gz_project):
    """Round 11 ("adjust how long the special attack image is held ... vibrated"): a fighter's special move holds 2 s
    and shakes by default, the owner's seconds kept to 1-6, and battle.cfg carries both."""
    assert sb.clean_sprite({}) ["hold"] == 2 and sb.clean_sprite({})["shake"] is True
    assert sb.clean_sprite({"hold": 99})["hold"] == 6 and sb.clean_sprite({"hold": 0})["hold"] == 1
    assert sb.clean_sprite({"shake": False})["shake"] is False
    cfg = sb.load(gz_project, "godzilla_le", _port("godzilla_le-1.16.port"))
    cfg = sb.set_path(cfg, "fighters.0.0.sprite.hold", 4)
    cfg = sb.set_path(cfg, "fighters.0.0.sprite.shake", False)
    assert cfg["fighters"][0][0]["sprite"]["hold"] == 4 and cfg["fighters"][0][0]["sprite"]["shake"] is False
    text = sb.cfg_text(cfg, _masks(_port("godzilla_le-1.16.port")))
    assert "special 1 1 4000 0" in text.splitlines() and "special 2 1 2000 1" in text.splitlines()
    src = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "battle_mode.c"), encoding="utf-8").read()
    assert 's_eq(w, "special")' in src and "hold_ms" in _fn(src, "act_len")
    assert "special_shake(s, now, z, 0)" in _fn(src, "draw_fighter")
    assert "special_shake(w, now, z, 0)" in _fn(src, "draw_ending")
    assert "if (!fig(s)->shake) return 0;" in src



def test_combo_ball_stays_in_the_trough():
    """Round 13 ("A ball should not be put into the shooter Lane during the combo battle"): the round before the
    combos keeps its drained ball in the trough (the drain answered as handled, no ball save armed), and round 3's
    start gives the drain back and serves. PAD-2844: every round does."""""
    sdk = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
    src = open(os.path.join(sdk, "battle_mode.c"), encoding="utf-8").read()
    end = _fn(src, "round_end")
    assert "if (!over || tie || pm_trough_end_known()) b.trough = pm_trough_hold(1);" in end
    held, free = end.split("if (b.trough) {")[1].split("} else {")
    assert "pm_ball_save_end();" in held and "pm_ball_save(30)" not in held
    assert "pm_drain_to_one()" in free and "pm_ball_save(30);" in free
    begin = _fn(src, "round_begin")
    assert begin.index("pm_trough_hold(0)") < begin.index("hold(0);")
    assert "kept = b.trough && pm_trough_kept();" in _fn(src, "drain_tick")
    rt = open(os.path.join(sdk, "pad_mode_runtime.c"), encoding="utf-8").read()
    def body(sig):
        i = rt.index(sig)
        return rt[i:rt.index("\n}\n", i)]
    assert "trh_on ? 2u : 1u" in body("static void og_drain_sync(void)\n{")
    patch = body("static int og_drain_patch(pm_addr at)\n{")
    assert "0x049d0004" in patch and "0xe2400001" in patch
    hold = body("\nint pm_trough_hold(int on)\n{")
    assert "og.hooked & (1u << OG_DRAIN)" in hold and "th_done(" in hold
    assert 'th_done("the mode ended")' in body("static void og_mode_ended(const struct pm_mode *m)\n{")
    assert 'th_done("the mode gave the game its rules back")' in rt
    dto = body("static void dto_tick(void)\n{")
    assert "the last ball stays in the trough" in dto and "kept in the trough" in dto
    hdr = open(os.path.join(sdk, "pad_mode.h"), encoding="utf-8").read()
    assert "int pm_trough_hold(int on);" in hdr and "int pm_trough_kept(void);" in hdr

def test_round10_mode_source():
    src = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "battle_mode.c"), encoding="utf-8").read()
    assert "static void flips_tick(" in src and "pm_flippers(0)" in _fn(src, "flips_tick")
    assert "#define END_MS (cfg.end_s * 1000u)" in src and "cfg.end_s = 8;" in src and "PRESS ACTION OR BOTH FLIPPERS" in src
    assert "static unsigned serve_secs(" in src and "SERVE_STOP_MS" in src
    assert "pm_multiball_start(" in src and "serve_secs(" in src
    assert "static uint64_t repeat_cut(" in src and "REPEAT_MS" in src
    assert "A_HURT" in src and '"hurt"' in src
    light = _fn(src, "light")
    assert "pm_lamp_release_all" not in light and "lit_now" in light
    assert "SEL_ASPECT" in _fn(src, "draw_select")


def test_round14_card_seconds_and_4x_group():
    """Round 14: the round card's seconds (5 by default, 2 to 15) and a 4x bonus group, both written for the mode."""
    port = _port("godzilla_le-1.16.port")
    d = sb.defaults("godzilla_le", port)
    assert d["card"] == sb.CARD_DEFAULT == 5
    assert sb.clean(dict(d, card=99))["card"] == sb.CARD[1] and sb.clean(dict(d, card=0))["card"] == sb.CARD[0]
    r = sb.clean(dict(d, rounds=[dict(d["rounds"][0], bonus4=2, bonus4_look="fade", bonus4_move="both",
                                      bonus4_every=6)]))
    assert (r["rounds"][0]["bonus4"], r["rounds"][0]["bonus4_look"]) == (2, "fade")
    assert sb.clean(dict(d, rounds=[dict(d["rounds"][0], bonus4=9)]))["rounds"][0]["bonus4"] == sb.BONUS_MAX
    txt = sb.cfg_text(dict(r, card=8), _masks(port))
    assert "card 8" in txt.splitlines()
    assert [x for x in txt.splitlines() if x.startswith("round 1 ")][0].endswith(" 2 fade both 6")
    src = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "battle_mode.c"), encoding="utf-8").read()
    assert 's_eq(w, "card")' in src and "in_phase() > cfg.card * 1000u" in src and "cfg.card = 3;" in src
    assert "#define NBG 3" in src and "struct bgrp g[NBG];" in src
    assert "pick_group(s, 2, avoid, fresh);" in _fn(src, "pick_bonus")
    assert "(b.bon[s][2] & hit) ? 2" in src


def test_round14_bio_wraps_and_fighter_colour_is_outlined():
    """Round 14: the bio wraps inside the select panel, and words in a fighter's colour get a white rim."""
    src = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "battle_mode.c"), encoding="utf-8").read()
    sel = _fn(src, "draw_select")
    assert "text_box(f->bio, 1090, 594, 420, 128, 22," in sel and "text(f->bio" not in sel
    assert "otext(f->name, 1090, 460," in sel
    assert 'pm_snprintf(line, sizeof line, "%s WINS!", fig(w)->name);\n        otext(line' in src
    assert not re.search(r"\btext\([^;]*(->rgb|fig\([^)]*\)->rgb)\s*[,:]", src.replace("otext(", "o_t(")), \
        "a fighter-coloured line without the white rim"
    width = lambda t, px: len(t) * px * 0.5                 # a stand-in measure: half the size a letter
    bio = "A three-headed golden dragon from space, pure evil incarnate, who levels cities with gravity beams"
    lines = bb.bio_lines(bio, width)
    assert len(lines) >= 2 and all(width(ln, px) <= 420 for ln, px in lines)
    assert " ".join(ln for ln, _p in lines) == bio
    assert len(lines) * lines[0][1] * 1.2 <= 128


def test_round14_playfield_diagram():
    """Round 14: the VS screen's playfield diagram - each player's shots as marks the mode tints, a swap shot as two
    halves, drawn from the port's lamp places."""
    port = _port("godzilla_le-1.16.port")
    cfg = sb.defaults("godzilla_le", port)
    cfg["rounds"][1]["swap"] = ["Left ramp"]
    spots = bb.shot_spots(port)
    assert "Left ramp" in spots and all(0 <= x <= 300 and 0 <= y <= 600 for x, y in spots.values())
    maps = dict(bb.playfield_maps(port, cfg))
    assert tuple(maps) == bb.MAP_NAMES and all(im.size == bb.MAP_SIZE for im in maps.values())
    k = bb.MAP_SIZE[0] / 300.0
    x, y = spots["Left ramp"]
    px, py = round(x * k), round(y * k)
    white = (255, 255, 255, 255)
    assert maps["pfmapw1"].getpixel((px - 6, py)) == white and maps["pfmapw1"].getpixel((px + 6, py))[3] == 0
    assert maps["pfmapw2"].getpixel((px + 6, py)) == white and maps["pfmapw2"].getpixel((px - 6, py))[3] == 0
    assert maps["pfmap1"].getpixel((px, py))[3] == 0 and maps["pfmap2"].getpixel((px, py))[3] == 0
    p1 = [n for n in cfg["sides"][0]["shots"] if n in spots and n != "Left ramp"][0]
    x, y = spots[p1]
    assert maps["pfmap1"].getpixel((round(x * k), round(y * k))) == (255, 255, 255, 255)
    assert bb.playfield_maps("", cfg) == []
    src = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "battle_mode.c"), encoding="utf-8").read()
    assert '"pfmap", "pfmap1", "pfmap2", "pfmapw1", "pfmapw2"' in src and "draw_map(" in _fn(src, "draw_intro")
    assert "playfield_maps(port_text, cfg)" in open(bb.__file__, encoding="utf-8").read()


def test_round14_victory_cover_waits_for_the_games_end_of_ball():
    """DoomWalrus666: the victory screen sometimes cut to the game's own screen before the match. Ended from the tick,
    the game's in-game flag drops at once but its end of ball waits for the ball to reach the drain: the cover stays
    up until that end of ball (the rig: 3 s; a real ball from the shooter lane: longer)."""
    src = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "battle_mode.c"), encoding="utf-8").read()
    eg = src[src.index("static int end_game("):]
    assert "b.wait_ball = 1;" in eg[:eg.index("\n}\n")]
    assert "if (!pm_in_game() && !b.wait_ball && !pm_ball_end_holding() && !more_balls()) { finish(\"the game ended\"); return; }" in _fn(src, "on_tick")   # PAD-2222: more_balls
    be = _fn(src, "on_ball_end")
    assert be.index("b.ended && b.wait_ball") < be.index("b.ended) return;")
    assert be.count("b.wait_ball = 0;") == 3       # the game's end of ball; and both ends made from a ball end
    assert "#define ENDED_MAX_MS 45000u" in src



def _mode_src():
    return open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "battle_mode.c"), encoding="utf-8").read()


def test_round15_victory_seconds():
    """DoomWalrus666: "allowing for the adjustment of the length of the victory screen". The owner's seconds go on the
    card as an "end" line; a card from before has none and keeps 8 s."""
    assert sb.clean({})["victory"] == sb.VICTORY_DEFAULT == 8
    assert sb.clean({"victory": 99})["victory"] == sb.VICTORY[1]
    assert sb.clean({"victory": 1})["victory"] == sb.VICTORY[0]
    cfg = dict(sb.defaults("godzilla_le", _port("godzilla_le-1.16.port")), victory=15)
    assert "\nend 15\n" in sb.cfg_text(sb.clean(cfg), _masks(_port("godzilla_le-1.16.port")))
    src = _mode_src()
    assert 'else if (s_eq(w, "end"))' in src and "END_SECS" not in src
    assert "win_ms()" in _fn(src, "draw_count") and "in_phase() >= END_MS" in _fn(src, "quit_tick")


def test_round15_preset_colours():
    """"pre-selected colors ... that will all appear very distinct from each other on the playfield. 12 minimum"."""
    cols = [c for c, _n in sb.PRESET_COLOURS]
    assert len(cols) >= 12 and len(set(cols)) == len(cols)
    assert all(re.fullmatch(r"#[0-9a-f]{6}", c) for c in cols)
    import colorsys
    hues = sorted(colorsys.rgb_to_hsv(*(int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)))[0] * 360
                  for c in cols if c != "#ffffff")
    gaps = [b - a for a, b in zip(hues, hues[1:])] + [hues[0] + 360 - hues[-1]]
    assert min(gaps) >= 20                          # no two of them a near shade of the same hue
    page = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "battle_page.js"),
                encoding="utf-8").read()
    assert "b.colour_presets" in page and "bt-swatch" in page


def test_round15_fonts_per_part(tmp_path):
    """"different font options for the authors for different parts of the mode": titles, names and the other text
    each have a face of the computer's or a font file of the owner's; the set gets a font named after each part."""
    assert sb.clean({})["fonts"] == sb.FONT_DEFAULTS
    got = sb.clean({"fonts": {"title": "stencil", "name": "nope", "text": "battle/fonts_text.ttf"}})["fonts"]
    assert got == {"title": "stencil", "name": sb.FONT_DEFAULTS["name"], "text": "battle/fonts_text.ttf"}
    assert sb.clean({"fonts": {"text": "battle/../x.ttf"}})["fonts"]["text"] == "standard"
    assert sb.clean({"fonts": {"text": "battle/x.png"}})["fonts"]["text"] == "standard"
    assert "battle/fonts_text.ttf" in sb.file_refs({"fonts": got})
    assert sb._member_name("battle/fonts_text.ttf") == "battle/fonts_text.ttf"
    src = tmp_path / "Mine.TTF"
    src.write_bytes(b"x")
    assert sb.store_file(str(tmp_path / "p"), str(src), "fonts_title") == "battle/fonts_title.ttf"
    files = bb.font_files(str(tmp_path / "p"), {"fonts": {"title": "battle/fonts_title.ttf", "name": "standard"}})
    assert files["title"].endswith("fonts_title.ttf") and set(files) == {"title", "name", "text"}
    # a font file that does not load falls back to the standard face, named for its part
    _path, spec = bb._font(24, files["title"], name="title")
    assert spec is not None
    m = _mode_src()
    for part in ("title", "name", "text"):
        assert 'pm_gfx_font(set_h, "%s")' % part in m
    assert "if (!font_n) font_n = font;" in m
    assert "int f = use_f ? use_f : size >= 44.0f ? font_t : font_x, sm = 0;" in m
    assert m.count("notext(") >= 5 and m.count("ntext(") >= 3
    assert "pm_gfx_text_width(fnt(sm(size)), t, sm(size))" in m[m.index("static int wrap("):m.index("static void text_box(")]


def test_round15_more_insert_looks():
    """"Besides blinking and fading what other animations can we do with the LEDs": strobe, heartbeat, colour and white
    (painted by the mode at each step) and chase (the runtime's pattern)."""
    assert sb.BONUS_LOOKS == ("blink", "fade", "strobe", "beat", "white", "chase")
    r = sb.clean({"rounds": [{"bonus": 2, "bonus_look": "strobe", "bonus3": 1, "bonus3_look": "chase",
                              "bonus4": 1, "bonus4_look": "white", "count": 4}]})["rounds"][0]
    assert (r["bonus_look"], r["bonus3_look"], r["bonus4_look"]) == ("strobe", "chase", "white")
    cfg = sb.defaults("godzilla_le", _port("godzilla_le-1.16.port"))
    cfg["rounds"][0] = r
    line = [x for x in sb.cfg_text(sb.clean(cfg), _masks(_port("godzilla_le-1.16.port"))).splitlines() if x.startswith("round 1 ")][0]
    assert " strobe " in line and " chase " in line and " white " in line
    m = _mode_src()
    assert 'static const char *const look_word[LK_N] = { "blink", "fade", "strobe", "beat", "white", "chase" };' in m
    assert "g->look = look_of(w);" in m
    light = _fn(m, "light")
    assert "if (fx_paints(bg->look)) { fx_dirty = 1; continue; }" in light and "PM_LAMP_CHASE" in light
    fx = _fn(m, "fx_tick")
    assert "PM_LAMP_SOLID" in fx and "if (st == last && !fx_dirty) return;" in fx
    assert "    fx_tick();\n" in _fn(m, "on_tick")


# ---- round 16 (DoomWalrus666): outlines, the ability on the card, the HUD's ability line, skipping, fighter sounds --

def test_round16_outline_and_does_lines():
    port = _port("godzilla_le-1.16.port")
    d = sb.defaults("godzilla_le", port)
    assert d["outline"] == "black"                          # the reporter's pick: black by default
    assert sb.clean(dict(d, outline="pink"))["outline"] == "black"
    text = sb.cfg_text(d, _masks(port))
    assert "\noutline 000000\n" in text
    assert "\noutline ffffff\n" in sb.cfg_text(dict(d, outline="white"), _masks(port))
    f = d["fighters"][0][0]
    line = [ln for ln in text.splitlines() if ln.startswith("fighter 1 ")][0]
    assert line.endswith("|" + sb.does_text(f["ability"]["kind"], f["ability"]["value"]))
    assert sb.does_text("addball", 1) == "1 more ball joins the fight."
    assert sb.does_text("addball", 2) == "2 more balls join the fight."
    assert sb.does_text("freeze", 5) == "The rival's flipper goes dead for 5 seconds."
    assert "{v}" not in "".join(sb.does_text(k, v[2][1]) for k, v in sb.ABILITIES.items())
    assert len(max((sb.does_text(k, v[2][1]) for k, v in sb.ABILITIES.items()), key=len)) < 100   # C does[100]
    assert [k for k, _l, _h in sb.OUTLINES] == ["black", "white"]


def test_round16_fighter_sounds_clean_cfg_and_file_refs():
    d = sb.defaults("godzilla_le", _port("godzilla_le-1.16.port"))
    f = d["fighters"][0][2]
    assert f["sound_special"] == "" and f["sound_win"] == ""
    d["fighters"][0][2]["sound_special"] = "battle/fighters_0_2_sound_special.wav"
    d["fighters"][1][0]["sound_win"] = "battle/fighters_1_0_sound_win.wav"
    assert sb.clean(d)["fighters"][0][2]["sound_special"] == "battle/fighters_0_2_sound_special.wav"
    refs = sb.file_refs(sb.clean(d))
    assert "battle/fighters_0_2_sound_special.wav" in refs and "battle/fighters_1_0_sound_win.wav" in refs
    text = sb.cfg_text(d, _masks(_port("godzilla_le-1.16.port")), sounds=[(0, 2, "special", "s1_3"),
                                                                           (1, 0, "win", "w2_1")])
    assert "\nfsound 1 3 special s1_3\n" in text and "\nfsound 2 1 win w2_1\n" in text


def test_round16_refresh_packs_fighter_sounds_as_calls(gz_project, tmp_path):
    proj = gz_project
    sb.set_on(proj, True)
    _wav(tmp_path / "roar.wav")
    _wav(tmp_path / "win.wav", 0.5)
    d = sb.load(proj, "godzilla_le", _port("godzilla_le-1.16.port"))
    d["fighters"][0][0]["sound_special"] = sb.store_file(proj, str(tmp_path / "roar.wav"), "fighters_0_0_sound_special")
    d["fighters"][1][1]["sound_special"] = sb.store_file(proj, str(tmp_path / "roar.wav"), "fighters_1_1_sound_special")
    d["fighters"][0][0]["sound_win"] = sb.store_file(proj, str(tmp_path / "win.wav"), "fighters_0_0_sound_win")
    sb.save(proj, d)
    said = []
    assert bb.refresh(proj, log=said.append) is True
    out = bb.folder(proj)
    spec = cm.load(proj, bb.SLUG)
    assert cm.validate(spec, out) == []
    calls = dict(spec.calls)
    assert set(calls) == {"s1_1", "w1_1"}                   # the two fighters' copies of one roar: one call
    assert calls["s1_1"] == {"wav": "snd_s1_1.wav", "duck": False}
    src = open(os.path.join(out, bb.SLUG + ".c"), encoding="utf-8").read()
    for ln in ("fsound 1 1 special s1_1", "fsound 2 2 special s1_1", "fsound 1 1 win w1_1"):
        assert '"%s\\n"' % ln in src
    assert bb.refresh(proj) is False
    d["fighters"][0][0]["sound_win"] = ""                   # taken off: its call goes
    sb.save(proj, d)
    assert bb.refresh(proj) is True
    assert not os.path.exists(os.path.join(out, "snd_w1_1.wav"))
    assert "w1_1" not in dict(cm.load(proj, bb.SLUG).calls)


def test_round16_sounds_share_one_file_and_stop_at_the_call_cap(tmp_path):
    assert bb.CALLS_MAX == cm.MAX_CALLS
    _wav(tmp_path / "same.wav")
    out = tmp_path / "out"
    out.mkdir()
    (out / "snd_old.wav").write_bytes(b"x")
    import shutil
    shutil.copyfile(tmp_path / "same.wav", tmp_path / "copy.wav")   # the app keeps a copy per fighter: same sound
    plan = [(0, i, "special", "s1_%d" % (i + 1), str(tmp_path / ("same.wav" if i < 2 else "copy.wav")))
            for i in range(3)]
    for i in range(20):
        _wav(tmp_path / ("w%d.wav" % i), 0.3 + i * 0.01)
        plan.append((i // 10, i % 10, "win", "w%d_%d" % (i // 10 + 1, i % 10 + 1), str(tmp_path / ("w%d.wav" % i))))
    said = []
    calls, lines = bb.sound_files(str(out), plan, 10, said.append)
    assert len(calls) == 10 and not (out / "snd_old.wav").exists()
    assert [ln[3] for ln in lines[:3]] == ["s1_1"] * 3      # three fighters, one sound: one call
    assert len(lines) == 3 + 9 and len(said) == 20 - 9
    assert "player 2's fighter 10's victory sound is left out" in said[-1]


def test_round16_runtime_source():
    src = _mode_src()
    assert "char does[100];" in src and "field(s, f->does, sizeof f->does);" in src
    assert 's_eq(w, "outline")' in src and 's_eq(w, "fsound")' in src
    assert "cfg.outline = PM_RGB(255, 255, 255);" in src  # a card built before round 16 keeps its white rim
    assert "pm_gfx_text(f, s, x + ox[k] * t, y + oy[k] * t, size, align, ink(rim)," in _fn(src, "rtext")
    assert "rtext(s, x, y, size, align, word_rgb(rgb), cfg.outline, a, d);" in _fn(src, "otext")
    # a quad's tint 0 is "the picture's own colours" (white for a font): black words and rims are drawn as 1,1,1
    assert "static unsigned ink(unsigned rgb) { return rgb ? rgb : PM_RGB(1, 1, 1); }" in src
    assert "ink(rgb)" in _fn(src, "rtext") and "ink(rgb)" in _fn(src, "text")
    # words under SMALL_BELOW px come from the part's small bake, so heavy fonts stay open at name size
    i = src.index("static int fnt(float size)\n{")
    f = src[i:src.index("\n}\n", i)]
    assert "#define SMALL_BELOW 30.0f" in src and "if (size < SMALL_BELOW)" in f and "font_ns" in f
    for part in ("title", "name", "text"):
        assert 'pm_gfx_font(set_h, "%s_s")' % part in src
    t = _fn(src, "text")
    assert "rtext(" in t                # round 23: no player's word = white on a black rim
    # rims are 4 more quads a glyph: they draw from a per-frame budget so the words always fit the 2048-quad list
    o = _fn(src, "rtext")
    assert "size >= RIM_LEAST && cost <= rim_left" in o and "rim_left -= cost;" in o
    assert "#define RIM_QUADS 1000" in src
    assert "if (!pm_gfx_begin()) return;\n    rim_left = RIM_QUADS;" in src
    i = src.index("static void ending(const char *why)\n{")
    fire, ending = _fn(src, "fire"), src[i:src.index("\n}\n", i)]
    assert "fighter_sound(s, 0);" in fire and "fighter_sound(b.winner, 1);" in _fn(src, "victory")
    assert "phase(P_FINALE);" in ending                     # round 21: the calm end comes first
    assert "pa_call(&own," in _fn(src, "fighter_sound")
    sel = _fn(src, "draw_select")
    assert "text_box(f->does, 1090, 572, 420, 50, 19," in sel and "text_box(f->bio, 1090, 628, 420, 96, 20," in sel
    hud = _fn(src, "draw_hud")
    assert "s ? SW - 90 : 90, 100," in hud                  # the ability's own line under the power bar
    assert "350" not in hud.split("b.ability")[0] if "b.ability" in hud else True
    tick = _fn(src, "on_tick")
    assert "both_flippers(in)) { pm_log(\"battle: a player skips the VS screen\"); ready_first(); }" in tick
    assert "skipped == b.t0 + 1u" in tick
    assert "PRESS BOTH FLIPPERS TO SKIP" in _fn(src, "skip_hint")
    assert "skip_hint(" in _fn(src, "draw_intro") and "skip_hint(" in _fn(src, "draw_ready")


def test_round16_previews_draw(gz_project):
    d = sb.load(gz_project, "godzilla_le", _port("godzilla_le-1.16.port"))
    for outline in ("black", "white"):
        png = bb.font_preview(gz_project, dict(d, outline=outline))
        assert png[:8] == b"\x89PNG\r\n\x1a\n"
        assert bb.select_preview(gz_project, dict(d, outline=outline), 0, 0)[:4] == b"\x89PNG"
    white = dict(d, outline="white")
    assert bb.rim_of(d, 20, True)["stroke_fill"] == (0, 0, 0, 255)
    assert bb.rim_of(white, 20, True)["stroke_fill"] == (255, 255, 255, 255)
    assert bb.rim_of(white, 20)["stroke_fill"] == (0, 0, 0, 255)       # round 23: no player's word = white on black


def test_round16_page_has_outline_font_preview_and_sounds():
    js = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "battle_page.js"),
              encoding="utf-8").read()
    assert 'set("outline", x)' in js and "playopts.battle_font_preview" in js
    assert '"sound_special")} kind="sound"' in js and '"sound_win")} kind="sound"' in js
    py = open(os.path.join(ROOT, "pinball_decryptor", "webui", "tabs", "playopts.py"), encoding="utf-8").read()
    assert "def battle_font_preview(self)" in py and '"sound": (SB.MUSIC_EXTS, "sound", "Sounds")' in py


def test_round16_small_font_bakes_are_in_the_set(gz_project):
    from pinball_decryptor.plugins.stern import gfx_set
    sb.set_on(gz_project, True)
    assert bb.refresh(gz_project) is True
    with open(os.path.join(bb.folder(gz_project), bb.GEN_DIR, bb.SLUG + ".padgfx"), "rb") as f:
        fonts = {x["name"]: x for x in gfx_set.read(f.read())["fonts"]}
    for part, _label in sb.FONT_PARTS:
        assert part in fonts and part + "_s" in fonts
        assert fonts[part + "_s"]["size"] < fonts[part]["size"]


def test_round16_a_full_roster_carries_every_sound(tmp_path):
    # 10 fighters a side: their intro videos' sounds and their own three each (round 17: the pick) fit the call
    # cap, none left out
    assert bb.INTRO_SOUNDS_MAX == 2 * sb.MAX_FIGHTERS
    assert bb.INTRO_SOUNDS_MAX + 2 * len(sb.FIGHTER_SOUNDS) * sb.MAX_FIGHTERS <= bb.CALLS_MAX == cm.MAX_CALLS
    out = tmp_path / "out"
    out.mkdir()
    plan = []
    for which, letter in (("special", "s"), ("win", "w"), ("pick", "p")):
        for k in range(2):
            for i in range(sb.MAX_FIGHTERS):
                w = tmp_path / ("%s%d_%d.wav" % (letter, k, i))
                _wav(w, 0.2 + 0.01 * (k * 10 + i) + {"special": 0, "win": 0.5, "pick": 1.0}[which])
                plan.append((k, i, which, "%s%d_%d" % (letter, k + 1, i + 1), str(w)))
    said = []
    calls, lines = bb.sound_files(str(out), plan, bb.CALLS_MAX - bb.INTRO_SOUNDS_MAX, said.append)
    assert len(calls) == 60 and len(lines) == 60 and said == []


def test_round16_header_holds_a_full_roster():
    h = open(os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk", "pad_mode_assets.h"),
             encoding="utf-8").read()
    num = lambda k: int(re.search(r"#define %s\s+(\d+)" % k, h).group(1))
    assert num("PA_CALLS_MAX") == cm.MAX_CALLS
    assert num("PA_SWAPS_MAX") >= num("PA_CALLS_MAX") + num("PA_BEDS_MAX")   # each call and bed its swap or sid
    assert num("PA_CLIPS_MAX") >= bb.INTRO_SOUNDS_MAX


def _shared_ctx(cands):
    params = [{"idx": 100 + r, "length": 44100 * 3, "chan": 1, "findkey": b"k"} for r in cands]
    params += [{"idx": 500 + n, "length": 44100 * 3, "chan": 1, "findkey": b"k"} for n in range(80)]
    return {"elf": b"", "head": b"", "params": params, "sites": None, "mask": 0,
            "byidx": {q["idx"]: q for q in params}, "located": {r: 100 + r for r in cands}, "by_mode": {},
            "reserved": set()}


def test_round16_a_mode_past_its_carriers_shares_them(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import engine as E
    monkeypatch.setattr(E, "_host_kept", lambda ident: None)
    monkeypatch.setattr(E, "_hosts_held", lambda ident: set())
    monkeypatch.setattr(E, "_host_note", lambda *a: None)
    cands = [1, 2, 3]
    ctx, edits, grows, mine, said = _shared_ctx(cands), {}, {}, set(), []
    got = []
    for n in range(7):
        w = tmp_path / ("c%d.wav" % n)
        _wav(w, 0.3)
        s = {"slug": "battle", "key": "call:c%d" % n, "wav": str(w), "swap": True, "candidates": list(cands)}
        got.append(E._mode_shared_sound(s, "call c%d" % n, ctx, edits, grows, mine, str(tmp_path),
                                        lambda m, *a: said.append(m)))
    assert all(got)                                         # past the 3 carriers: shared, none left off
    reqs = [u["request"] for u in got]
    assert sorted(reqs[:3]) == cands and sorted(reqs) == [1, 1, 1, 2, 2, 3, 3]   # the least used first
    assert len({u["idx"] for u in got}) == 7                # each its own recording
    assert sum("shares request" in m for m in said) == 4
    # music never shares: its carrier plays one bed at a time
    w = tmp_path / "m.wav"
    _wav(w, 0.3)
    ctx2 = _shared_ctx([1])
    ctx2["by_mode"]["battle"] = {1}
    assert E._mode_shared_sound({"slug": "battle", "key": "music", "wav": str(w), "swap": True, "music": True,
                                 "candidates": [1]}, "music", ctx2, {}, {}, set(), str(tmp_path),
                                lambda *a: None) is None


# --- PAD-2200: the owner's loading picture, and a Start in the battle adds no player --------------------------------

def test_loading_picture_setting(gz_project, tmp_path):
    from PIL import Image
    assert sb.clean_loading("battle/loading.png") == "battle/loading.png"
    for bad in ("", None, "battle/loading.exe", "battle/../x.png", "/etc/x.png", "elsewhere/loading.png"):
        assert sb.clean_loading(bad) == ""
    port = _port("godzilla_le-1.16.port")
    d = sb.defaults("godzilla_le", port)
    assert d["loading"] == "" and d["loading_secs"] == sb.LOADING_DEFAULT
    assert not any(x.startswith("loading") for x in sb.cfg_text(d, _masks(port)).splitlines())
    Image.new("RGB", (1920, 1080), (200, 0, 0)).save(tmp_path / "pic.png")
    d["loading"] = sb.store_file(gz_project, str(tmp_path / "pic.png"), "loading")
    d["loading_secs"] = 99
    d = sb.clean(d)
    assert d["loading"] == "battle/loading.png" and d["loading_secs"] == sb.LOADING[1]
    assert "loading 10" in sb.cfg_text(d, _masks(port)).splitlines()
    assert "battle/loading.png" in sb.file_refs(d)
    pics = bb.loading_picture(gz_project, d)
    assert [n for n, _ in pics] == ["loading"] and pics[0][1].size == bb.SCREEN
    assert bb.loading_picture(gz_project, dict(d, loading="")) == []
    assert sb.page_state(gz_project, "godzilla_le", port)["loading_max"] == 10


def test_loading_picture_runtime_and_page():
    sdk = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
    c = open(os.path.join(sdk, "battle_mode.c"), encoding="utf-8").read()
    assert "P_LOAD" in c and 'pm_gfx_picture(set_h, "loading")' in c and "pm_gfx_ready(set_h)" in c
    assert "LOAD_MAX_MS" in c and "pm_no_new_players(1)" in c
    rt = open(os.path.join(sdk, "pad_mode_runtime.c"), encoding="utf-8").read()
    assert "og.no_join && pm_in_game()" in rt and "int pm_no_new_players(int on)" in rt
    assert "pm_no_new_players" in open(os.path.join(sdk, "pad_mode.h"), encoding="utf-8").read()
    js = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "battle_page.js"),
              encoding="utf-8").read()
    assert 'path="loading"' in js and 'path="loading_secs"' in js


# --- round 17: a sound when a fighter is picked; the victory screen's building breaks, heaps up and burns ----------

def test_round17_pick_sound_in_model_cfg_and_build():
    assert sb.FIGHTER_SOUNDS == ("sound_special", "sound_win", "sound_pick")
    assert ("sound_pick", "pick", "p", "pick") in bb._SOUND_KINDS
    d = sb.clean({"fighters": [[{"name": "A", "sound_pick": "battle/p.wav"}], [{"name": "B"}]]})
    assert d["fighters"][0][0]["sound_pick"] == "battle/p.wav" and d["fighters"][1][0]["sound_pick"] == ""
    assert "battle/p.wav" in sb.file_refs(d)
    src = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "battle_mode.c"), encoding="utf-8").read()
    assert 's_eq(w, "pick") ? 2' in src and "char snd[2][NF][3][16];" in src
    sel = src[src.index("static void step_select"):]
    sel = sel[:sel.index("\n}\n")]
    assert "fighter_sound(s, 2);" in sel                         # on the pick, not on each move of the highlight
    js = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "battle_page.js"),
              encoding="utf-8").read()
    assert '"sound_pick")' in js and "Pick sound" in js


def test_round17_building_setting():
    assert sb.clean_building("battle/building.png") == "battle/building.png"
    for bad in ("", None, "battle/building.exe", "battle/../x.png", "/etc/x.png"):
        assert sb.clean_building(bad) == ""
    d = sb.clean({"building": "battle/building.jpg"})
    assert d["building"] == "battle/building.jpg" and "battle/building.jpg" in sb.file_refs(d)
    assert sb.clean({})["building"] == ""
    js = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "battle_page.js"),
              encoding="utf-8").read()
    assert 'path="building"' in js and "built-in city building" in js


def test_round17_ending_pictures(tmp_path):
    from PIL import Image
    pics = dict(bb.ending_pictures(str(tmp_path), {}))
    assert set(pics) == {"building", "flame", "smoke"}
    bld, fl, sm = pics["building"], pics["flame"], pics["smoke"]
    assert bld.size == bb.BUILDING and bld.mode == "RGBA"
    assert fl.size == (bb.FLAME[0] * bb.FLAME_FRAMES, bb.FLAME[1]) and sm.size == bb.SMOKE
    assert bld.getpixel((130, bb.BUILDING[1] - 200))[3] == 255          # the face is solid
    assert bld.getpixel((2, 2))[3] == 0                                  # the sky over the roof is clear
    assert len(bld.convert("RGB").getcolors(1 << 20)) > 500                  # brick, windows, light: not flat boxes
    assert sm.getpixel((0, 0))[3] == 0 and sm.getpixel((64, 64))[3] > 60
    frames = [fl.crop((n * bb.FLAME[0], 0, (n + 1) * bb.FLAME[0], bb.FLAME[1])) for n in range(bb.FLAME_FRAMES)]
    assert len({f.tobytes() for f in frames}) == bb.FLAME_FRAMES       # each frame a flicker on
    own = tmp_path / sb.ASSET_DIR
    own.mkdir()
    Image.new("RGB", (400, 1000), (10, 200, 30)).save(own / "building.png")
    mine = dict(bb.ending_pictures(str(tmp_path), {"building": "battle/building.png"}))["building"]
    assert mine.size == bb.BUILDING and mine.getpixel((100, 100))[:3] == (10, 200, 30)
    (own / "bad.png").write_bytes(b"not a picture")
    assert dict(bb.ending_pictures(str(tmp_path), {"building": "battle/bad.png"}))["building"].size == bb.BUILDING


def test_round17_refresh_puts_the_ending_in_the_set(gz_project):
    from pinball_decryptor.plugins.stern import gfx_set
    sb.set_on(gz_project, True)
    assert bb.refresh(gz_project) is True
    with open(os.path.join(bb.folder(gz_project), bb.GEN_DIR, bb.SLUG + ".padgfx"), "rb") as f:
        pics = {x["name"]: x for x in gfx_set.read(f.read())["pictures"]}
    assert (pics["building"]["w"], pics["building"]["h"]) == bb.BUILDING
    assert pics["flame"]["w"] == bb.FLAME[0] * bb.FLAME_FRAMES and "smoke" in pics


def test_round17_ending_source():
    src = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "battle_mode.c"), encoding="utf-8").read()
    assert 'pm_gfx_picture(set_h, "building")' in src and 'pm_gfx_picture(set_h, "flame")' in src
    assert 'pm_gfx_picture(set_h, "smoke")' in src
    assert re.search(r"#define FLAME_FRAMES (\d+)", src).group(1) == str(bb.FLAME_FRAMES)
    end = src[src.index("static void draw_ending(void)"):]
    end = end[:end.index("\n}\n")]
    assert "draw_building(" in end and "draw_fire(" in end
    assert "else for (i = 0; i < 9; i++)" in end                        # no building picture: the old boxes
    assert "rest = FEET - 85" in end                                     # the loser comes down into the heap


def test_own_game_leaves_switch_rules_alone_where_they_dispatch_the_shots():
    """Godzilla 1.17's port names both shot_dispatch and switch_spawn. Its switch rules are what call
    shot_dispatch, so refusing them at switch_spawn left a battle with no ramp or target shots (rig probe:
    "switch_spawn 3 refused", no shot callbacks all round). The own game skips switch_spawn there."""
    rt = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"),
              encoding="utf-8").read()
    at = rt.index("if (i == OG_SPAWN) {")
    body = rt[at:rt.index("og_rule_handlers_read()", at)]
    assert 'fn("shot_dispatch")' in body and "continue;" in body
    for v in ("godzilla_le-1.17", "godzilla_pro-1.17"):
        port = open(os.path.join(PORTS, v + ".port"), encoding="utf-8").read()
        assert re.search(r"(?m)^site shot_dispatch ", port) and re.search(r"(?m)^site switch_spawn ", port), v


# ---- round 18 (DoomWalrus666): Mind Control, allies, the tournament ------------------------------------------------
def test_mind_control_is_an_ability_and_the_runtime_remaps_the_flipper():
    assert "mind" in sb.ABILITIES and "mind" in sb.ALLY_KINDS and "power" in sb.ALLY_KINDS
    assert "power" not in sb.ABILITIES                    # a power boost is an ally's only
    sdk = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
    h = open(os.path.join(sdk, "pad_mode.h"), encoding="utf-8").read()
    assert "int pm_flipper_follow(unsigned flipper, int follows);" in h and "int pm_flipper_following(unsigned" in h
    rt = open(os.path.join(sdk, "pad_mode_runtime.c"), encoding="utf-8").read()
    done = _fn(rt, "fz_done")                             # ball end / tilt / mode end, frozen or not
    assert -1 < done.index("fw_done(why);") < done.index("if (!m) return;")
    assert "fw_tick();" in _fn(rt, "fl_tick")
    assert "pm_flipper_follow" in open(os.path.join(sdk, "MODE_PARAMETERS.md"), encoding="utf-8").read()
    src = open(os.path.join(sdk, "battle_mode.c"), encoding="utf-8").read()
    assert "pm_flipper_follow(" in _fn(src, "mind_apply")


def test_allies_and_tournament_stay_off_until_ticked():
    port = open(os.path.join(PORTS, "godzilla_le-1.17.port"), encoding="utf-8").read()
    d = sb.clean(sb.defaults("godzilla_le", port))
    assert d["allies_on"] is False and d["tournament"] is False
    assert [len(s) for s in d["allies"]] == [sb.MAX_ALLIES, sb.MAX_ALLIES]
    text = sb.cfg_text(d, bb.shot_masks(port))
    assert "\nallies off\n" in text and "\ntournament off\n" in text
    assert len(re.findall(r"(?m)^ally [12] [123] ", text)) == 6
    assert sb.row_keys_of.__doc__                         # the rows only with them on: test_pad2169_battle_rows


def test_an_ally_is_cleaned_and_takes_new_defaults():
    a = sb.clean_ally({"name": "a very long ally name", "kind": "nope", "trigger": "hits", "tvalue": 999, "uses": 9})
    assert a["name"] == "A VERY LONG ALLY NAME"[:sb.NAME_MAX]
    assert a["kind"] == "heal" and a["tvalue"] == sb.TRIGGERS["hits"][2][1] and a["uses"] == sb.ALLY_USES[1]
    port = open(os.path.join(PORTS, "godzilla_le-1.17.port"), encoding="utf-8").read()
    cfg = dict(sb.defaults("godzilla_le", port), allies_on=True)
    cfg = sb.set_path(cfg, "allies.0.0.kind", "mind")
    assert cfg["allies"][0][0]["value"] == sb.ALLY_KINDS["mind"][2][2]
    cfg = sb.set_path(cfg, "allies.0.0.trigger", "behind")
    assert cfg["allies"][0][0]["tvalue"] == sb.TRIGGERS["behind"][2][2]
    cfg = sb.set_path(cfg, "allies.1.2", None)
    assert len(cfg["allies"][1]) == 2
    text = sb.cfg_text(cfg, bb.shot_masks(port), ally_sounds=[(0, 0, "s1_1")])
    line = re.search(r"(?m)^ally 1 1 .*$", text).group(0)
    assert " mind 6 behind 25 " in line and " - s1_1 " in line   # no picture; the call it shares with a fighter
    assert line.count("|") == 2


def test_the_rows_help_fits_the_machine():
    for key in ("battle_allies", "battle_tourney", "battle_simple", "battle_helper"):
        caption, _l, cfg, values, default, opts, help_line, tip = sb.ROWS[key]
        assert len(help_line) <= 63 and values == 2 and default == 2 and opts.get("onoff") and tip


def test_battle_carries_the_tournament_and_allies():
    src = open(bb.source_file(), encoding="utf-8").read()
    sync = _fn(src, "tourney_sync")
    assert '#define TOURNEY_WORDS "SPLIT FLIPPER TOURNAMENT"' in src and "TOURNEY_WORDS" in sync and 'pm_cfg_setting("battletourney.cfg", 1)' in sync
    assert "pm_challenge_version(" not in src and "pm_challenge_folder(" in sync and "pm_challenge_release(" in sync
    assert "tourney_sync(" in _fn(src, "menu_sync")
    fight = _fn(src, "begin_fight")
    assert 'pm_cfg_setting("battleallies.cfg", 1)' in fight
    assert "b.tourney = slot_tourney >= 0 && slot == (unsigned)slot_tourney;" in _fn(src, "on_pick")
    assert "ally_check(" in _fn(src, "step_round") and "P_ALLY" in _fn(src, "on_tick")
    assert src.count("intros();") == 2                    # one way into the intro videos, ally or not


def test_ally_pictures_and_sounds_reach_the_build(tmp_path):
    from PIL import Image
    proj = str(tmp_path)
    os.makedirs(os.path.join(proj, "battle"))
    Image.new("RGB", (300, 120), "red").save(os.path.join(proj, "battle", "medic.png"))
    open(os.path.join(proj, "battle", "medic.wav"), "wb").write(b"RIFF")
    cfg = sb.clean(dict(sb.defaults("godzilla_le"), allies_on=True))
    cfg["allies"][0][0].update(picture="battle/medic.png", sound="battle/medic.wav")
    pics = bb.ally_pictures(proj, cfg)
    assert [(n, im.size) for n, im in pics] == [(sb.ally_picture_name(0, 0), bb.ALLY_PIC)]
    assert [s[:4] for s in bb.ally_sound_plan(proj, cfg)] == [(0, 0, "ally", sb.ally_cue(0, 0))]
    assert bb.ally_pictures(proj, dict(cfg, allies_on=False)) == []      # allies off: nothing carried


def test_r18_rig_fixes_pinned():
    """Round 18's rig findings (Godzilla LE 1.17): a flipper record poke alone is not sent, so it re-asks the game;
    start-menu folders need no co-op; a tournament ended in a drain to one is over once the game is out."""
    sdk = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
    rt = open(os.path.join(sdk, "pad_mode_runtime.c"), encoding="utf-8").read()
    poke = rt[rt.index("static void fw_poke("):]
    poke = poke[:poke.index("\n}\n")]
    assert "(f & ~2u) | 1u | 4u" in poke and "fp.wait[i] = 1;" in poke   # round 23: the board drops the old rule first
    settle = rt[rt.index("static void fw_settle("):]
    settle = settle[:settle.index("\n}\n")]
    assert "fz_ask(bit);" in settle                         # then the game re-decides the flipper and sends its rule
    assert "if (pm_in_game() && !og.tilted" in settle       # never outside a game
    tick = rt[rt.index("static void fw_tick(void)\n{"):]
    tick = tick[tick.index("{"):]
    assert tick.index("fw_settle();") < tick.index("return")      # it finishes with nothing followed any more
    assert rt.index("static void fz_ask(") < rt.index("static void fw_settle(")
    assert "folders = !moved && frame_act_id() != 0u;" in rt   # a folder with buttons.cfg's Action, no co-op
    assert "frame_action() ? frame_action()" in rt              # (Simon: frame_act_id asks frame_action first)
    assert rt.count("else frame_edge_alone(id, level, flags, pol);") == 2
    src = open(os.path.join(sdk, "battle_mode.c"), encoding="utf-8").read()
    assert 'pm_log("battle: tournament round 1 - %s vs %s, health "' in src
    assert "(no end of ball came)" in src
    assert "if (!b.sg && pm_in_game() &&" in src              # no screen game asked for with no game


# ---- round 19: the Battle Tournament's own fight numbers ----------------------------------------------------------

def _tour_lines(txt):
    return [x[5:] for x in txt.splitlines() if x.startswith("tour ")]


def test_r19_tournament_set_starts_as_the_normal_one():
    port = _port("godzilla_le-1.16.port")
    masks = _masks(port)
    d = sb.defaults("godzilla_le", port)
    assert d["tour_set"] == {} and "tour " not in sb.cfg_text(d, masks)       # tournament off: no tour lines
    d = sb.set_path(d, "tournament", True)
    lines = sb.cfg_text(d, masks).splitlines()
    tour = _tour_lines("\n".join(lines))
    assert tour[:6] == ["numbers 1000 50 250", "rounds 3 3", "healths 0", "harm 0 0", "card 5", "end %d" % d["victory"]]
    assert [x for x in tour if x.startswith(("round ", "combo "))] == \
        [x for x in lines if x.startswith(("round ", "combo "))]
    assert lines.index("tournament on") < lines.index("tour numbers 1000 50 250")     # after the normal lines


def test_r19_tour_edits_touch_only_the_tournament():
    port = _port("godzilla_le-1.16.port")
    masks = _masks(port)
    d = sb.set_path(sb.defaults("godzilla_le", port), "tournament", True)
    d = sb.set_path(d, "tour.health", 60)
    d = sb.set_path(d, "tour.rounds.0.seconds", 25)
    d = sb.set_path(d, "tour.combo.on", False)
    assert d["health"] == 100 and d["rounds"][0]["seconds"] == 75 and d["combo"]["on"]
    assert d["tour_set"]["health"] == 60 and d["tour_set"]["rounds"][0]["seconds"] == 25
    lines = sb.cfg_text(d, masks).splitlines()
    assert "numbers 1000 50 250" in lines and "tour numbers 600 50 250" in lines
    assert any(x.startswith("round 1 75 ") for x in lines)
    assert any(x.startswith("tour round 1 25 ") for x in lines)
    assert any(x.startswith("combo 1 ") for x in lines) and any(x.startswith("tour combo 0 ") for x in lines)
    # a normal edit after the copy leaves the tournament's own value alone
    d = sb.set_path(d, "health", 150)
    assert sb.tour_of(d)["health"] == 60
    # unticked: the set is kept but not written
    off = sb.set_path(d, "tournament", False)
    assert off["tour_set"]["health"] == 60 and "tour " not in sb.cfg_text(off, masks)
    # back to the normal battle's numbers
    same = sb.set_path(d, "tour", None)
    assert same["tour_set"] == {} and sb.tour_of(same)["health"] == 150


def test_r19_tour_values_clamped_and_bad_paths_refused():
    d = sb.set_path(sb.defaults("godzilla_le"), "tour.health", 0)
    assert d["tour_set"]["health"] == 1
    d = sb.set_path(d, "tour.rounds.1.seconds", 9999)
    assert d["tour_set"]["rounds"][1]["seconds"] == 300
    for bad in ("tour.fighters.0.0.name", "tour.title", "tour"):
        with pytest.raises(sb.BattleError):
            sb.set_path(d, bad, "X")


def test_r19_tour_set_saved_and_loaded(tmp_path):
    port = _port("godzilla_le-1.16.port")
    proj = str(tmp_path)
    d = sb.set_path(sb.load(proj, "godzilla_le", port), "tour.card", 9)
    sb.save(proj, d)
    back = sb.load(proj, "godzilla_le", port)
    assert back["tour_set"]["card"] == 9 and back["card"] == d["card"]
    st = sb.page_state(proj, "godzilla_le", port)
    assert st["tour"]["card"] == 9 and st["tour_own"]


def test_r19_runtime_reads_tour_lines_into_its_own_set():
    src = open(os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk", "battle_mode.c"),
               encoding="utf-8").read()
    assert 'is_tour = s_eq(w, "tour")' in src
    assert "play_load(b.tourney ? &play_tour : &play_norm)" in src
    assert "if (!have_tour) play_tour = play_norm;" in src


def test_r19_battle_page_keeps_which_set_it_shows():
    """The page's Settings for drop-down needs its own state, declared before the page's early returns."""
    js = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pinball_decryptor", "webui",
                           "static", "js", "tabs", "battle_page.js"), encoding="utf-8").read()
    page = js[js.index("export function BattlePage"):]
    assert page.index('const [view, setView] = useState("normal")') < page.index("if (!b.offered)")
    assert "SetPicker" in page and 'pre = tour ? "tour." : ""' in page


# ---- round 20 (DoomWalrus666): one color per player, the helper text, the tournament as a step of the battle's entry

def _gz_cfg(**kw):
    port = open(os.path.join(PORTS, "godzilla_le-1.17.port"), encoding="utf-8").read()
    return sb.clean(dict(sb.defaults("godzilla_le", port), **kw)), bb.shot_masks(port)


def test_simple_colors_and_helper_text_stay_off_until_ticked():
    d, masks = _gz_cfg()
    assert d["simple_on"] is False and d["helper_on"] is False
    assert d["simple_colors"] == list(sb.SIMPLE_DEFAULTS)
    text = sb.cfg_text(d, masks)
    assert not re.search(r"(?m)^(simple|helper|spic) ", text)      # a battle kept before round 20 is written as it was


def test_simple_colors_reach_the_card():
    d, masks = _gz_cfg(simple_on=True, simple_colors=["#00FF00", "not a color"])
    assert d["simple_colors"] == ["#00ff00", sb.SIMPLE_DEFAULTS[1]]
    line = re.search(r"(?m)^simple (\S+) (\S+)$", sb.cfg_text(d, masks))
    assert line and line.group(1).lower().lstrip("#").replace("0x", "").endswith("00ff00")
    d = sb.set_path(d, "simple_colors.1", "#ff0000")
    assert d["simple_colors"][1] == "#ff0000"


def test_helper_text_is_one_message_a_player_and_the_first_stands_in():
    d, masks = _gz_cfg(helper_on=True, helper=[" SHOOT  FOR GREEN SHOTS", ""])
    text = sb.cfg_text(d, masks)
    assert "\nhelper 1 SHOOT FOR GREEN SHOTS\n" in text and "\nhelper 2 SHOOT FOR GREEN SHOTS\n" in text
    d = sb.set_path(d, "helper.1", "x" * 90)
    assert len(sb.helper_words(d)[1]) == sb.HELPER_MAX
    d, masks = _gz_cfg(helper_on=True, helper=["", ""])
    assert "\nhelper " not in sb.cfg_text(d, masks)               # no message: nothing on the card


def test_round20_battle_source():
    src = _mode_src()
    fight = _fn(src, "begin_fight")
    assert 'pm_cfg_setting("battlesimple.cfg", 1)' in fight and 'pm_cfg_setting("battlehelper.cfg", 1)' in fight
    assert "draw_helper(" in _fn(src, "draw_hud")
    assert "PM_RGB(255, 255, 255), 0, a, d); return; }" in _fn(src, "text") and "text(" in _fn(src, "draw_helper")      # a black rim whatever the battle's is


def test_round20_an_entrys_versions_are_a_step_of_it():
    """pm_challenge_version (no mode uses it since 2026-12-23, when the tournament became an entry of its own): Action on the entry opens NORMAL / TOURNAMENT; Start alone is NORMAL, and leaving the entry forgets the pick."""
    rt = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"), encoding="utf-8").read()
    i = rt.index("static int frame_ver_now(void)")
    assert "fver.open ? fver.at : fver.taken ? fver.taken - 1 : 0" in rt[i:i + 120]
    assert "fver.base = fver.open = fver.at = fver.taken = 0;" in _fn(rt, "frame_ver_reset")
    assert 'frame_ver_reset("another entry");' in _fn(rt, "frame_ver_entry")
    assert "&& !(!moved && frame_act_id() && frame_is_version(k))" in rt       # no Action button: an entry of its own
    assert "own_version_of[k] = 0;" in rt[rt.index("void pm_challenge_release("):][:900]


def test_one_press_reaches_the_start_menu_entry_once():
    """round 20 (rig): with a start menu map and no co-op, both frame_edge_alone and msel_edge passed Action on, so one
    press opened the version step and took NORMAL"""
    src = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"), encoding="utf-8").read()
    body = src[src.rindex("static void msel_edge("):]
    body = body[:body.index("\n}\n")]
    assert "challenge_frame_edge(" not in body
    assert src.count("    else frame_edge_alone(id, level, flags, pol);") == 2


@pytest.mark.skipif(sys.platform == "win32", reason="the rig's press tool runs on Linux (flock)")
def test_two_rig_presses_held_at_once_both_let_go(tmp_path):
    """The start menu is opened with both flippers held, which share a byte: whichever lets go first, neither is left
    down (a stuck one made the next press close the menu again)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "s3press_t", os.path.join(ROOT, "tools", "spike3_emu", "s3press.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    p = tmp_path / "nodesw"
    for order in ((24, 25), (25, 24)):
        p.write_bytes(bytes(128))
        with open(p, "r+b", buffering=0) as a, open(p, "r+b", buffering=0) as b:
            m.node_bit(a, 67, 24, True)
            m.node_bit(b, 67, 25, True)
            assert p.read_bytes()[67] == 3
            for bit in order:
                m.node_bit(a if bit == 24 else b, 67, bit, False)
        assert p.read_bytes() == bytes(128)


# ---- round 21 (DoomWalrus666): the calm end - the balls drain, the GI turns red, the winner glows, then the victory

def _runtime_src():
    return open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"), encoding="utf-8").read()


def test_round21_finale_values_are_cleaned():
    d = sb.clean({})
    assert (d["win_wait"], d["win_speed"]) == (2, 100)
    for key, (lo, hi) in (("win_wait", sb.WIN_WAIT), ("win_speed", sb.WIN_SPEED)):
        assert sb.clean({key: -5})[key] == lo and sb.clean({key: 9999})[key] == hi
        assert sb.clean({key: "x"})[key] == d[key]


def test_round21_finale_values_reach_the_card():
    cfg, masks = _gz_cfg(win_wait=3, win_speed=50)
    txt = sb.cfg_text(cfg, masks)
    assert "\nwinwait 3\n" in txt and "\nwinspeed 50\n" in txt
    src = _mode_src()
    assert 's_eq(w, "winwait")' in src and 's_eq(w, "winspeed")' in src
    assert "win_wait" in sb.TOUR_KEYS and "win_speed" in sb.TOUR_KEYS       # the tournament has its own


def test_round21_order_of_the_end():
    """"balls drain ... winning character glows and vibrates for 1-2 seconds ... the victory sequence should begin"."""
    src = _mode_src()
    over = _fn(src, "round_end")
    free = over.split("} else {")[1]                        # the games whose end needs the drain: every ball drains
    assert "if (over && !tie)" in free and "pm_drain_all()" in free
    step = _fn(src, "step_finale")
    assert step.index("b.draining && !b.home") < step.index("b.fin_t0 = now_set()") < step.index("victory();")
    assert "pm_gi_red(1)" in _fn(src, "gi_tick")
    end = src[src.index("static void on_ball_end(void)\n{"):]
    end = end[:end.index("\n}\n")]
    assert "finale_left()) + win_ms()" in end                # the game waits for both before its match


def test_round21_the_glow_is_never_over_as_it_begins():
    """The rig (AC/DC, Spike 3): the glow's start was kept as "now | 1", one ahead of now on every even ms, and the time
    since it wrapped: the victory screen came in the same ms. A time kept as "set" is never ahead of the clock."""
    src = _mode_src()
    assert "| 1ul" not in src and "return t ? t : 1ul;" in _fn(src, "now_set")
    assert "b.fin_t0 = now_set();" in _fn(src, "step_finale")


def test_round21_both_flippers_skip_while_the_games_end_is_held():
    """"should always be able to be skipped by pressing both flipper buttons" (the rig, Avengers: the presses were not
    counted, for the game says it is out of play while its end of ball is held)."""
    rt = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"), encoding="utf-8").read()
    assert "pm_ball_end_holding() && og_has_it()" in _fn(rt, "in_hears")
    assert "in_hears()" in _fn(rt, "btn_edge") and "playing = in_hears()" in _fn(rt, "in_tick")
    end = _fn(_mode_src(), "ended_tick")
    assert end.index("skip_pressed(in)") < end.index("pm_ball_end_release();")


def test_round21_a_long_ending_fits_the_hold():
    """The longest finale and victory the page allows, at the slowest push, is inside the runtime's own limit."""
    limit = int(re.search(r"#define BALL_END_HOLD_OWN_MS (\d+)u", _runtime_src()).group(1))
    longest = sb.WIN_WAIT[1] * 1000 + max(sb.VICTORY[1] * 1000, 4000 * 100 // sb.WIN_SPEED[0]) + 500
    assert longest <= limit


def test_round21_which_gi_turns_red(tmp_path):
    from tests import test_spike2_mode_roster as R
    src = _runtime_src()
    code = "#include <stdio.h>\n" + "".join(R._lift(src, s) + "\n" for s in (
        "static int ci_name_gi(const char *s)", "static int gi_red_word(const char *s, const char *w)",
        "static int gi_red_kind(const char *name, int mono, int has_red)")) + r"""
int main(void)
{
    printf("%d%d%d%d%d%d%d%d\n", gi_red_kind("LOWER PLAYFIELD GI-RED(X4)", 1, 0),
           gi_red_kind("UPPER PLAYFIELD GI-WHT(X12)", 1, 0), gi_red_kind("GI", 0, 1), gi_red_kind("GI", 0, 0),
           gi_red_kind("COIN DOOR GI", 1, 0), gi_red_kind("BACKBOX GI RED", 1, 0), gi_red_kind("TANK 1", 0, 1),
           gi_red_kind("GI REDUCED", 1, 0));
    return 0;
}
"""
    assert R._host_run(tmp_path, code).strip() == "21210001"


def test_round21_the_ball_save_is_found_in_the_serve_itself(tmp_path):
    """Most ports do not name the save's record. Without it a knockout's drained balls were served back until the
    round's save ran out. Its address is read from the serve's own words (Godzilla LE 1.17's here)."""
    from tests import test_spike2_mode_roster as R
    code = "#include <stdio.h>\n" + R._lift(
        _runtime_src(), "static unsigned dto_record_in(const volatile unsigned *w, int n)") + r"""
int main(void)
{
    unsigned gz[] = {0xe92d41f0, 0xe300e806, 0xe340e079, 0xe300c216, 0xe1dee0b0, 0xe24dd010, 0xe00cc00e, 0xe5dd7028,
                     0xe35c0000, 0xe5dd802c, 0x13a04000, 0x1a000007, 0xe3085750, 0xe340507b, 0xe1d541b0, 0xe3540000};
    printf("%x %x\n", dto_record_in(gz, 16), dto_record_in(gz, 14));
    return 0;
}
"""
    assert R._host_run(tmp_path, code).split() == ["7b8750", "0"]


# ---- round 22: every tournament round played, all three characters shown, the allies' own pictures -----------------

def test_round22_every_tournament_round_is_played(tmp_path):
    """The engine's own round count, run here: a 2-0 lead goes on to round 3, and each round's winner is kept."""
    from tests import test_spike2_mode_roster as R
    src = _mode_src()
    code = r"""
#include <stdio.h>
struct fighter { unsigned rgb; };
static struct fighter F[2];
#define fig(s) (&F[s])
#define PM_RGB(r, g, b) 0u
#define pm_log(...) ((void)0)
#define note(...) ((void)0)
#define pm_snprintf snprintf
#define NROUND 9
static struct { int health[2], hits[2], hits0[2], tot_health[2], wins[2], res[NROUND], round_won, full; unsigned round, nrounds; unsigned long note_until; } b;
static struct { unsigned rwin; } cfg;
""" + R._lift(src, "static int tourney_round_over(void)") + r"""
static void play(const char *w)
{
    int r;
    b.wins[0] = b.wins[1] = b.res[0] = b.res[1] = b.res[2] = 0; b.nrounds = 3; b.full = 10;
    for (r = 0; r < 3; r++) {
        b.round = (unsigned)r;
        b.health[0] = w[r] == '1' ? 9 : 5; b.health[1] = w[r] == '2' ? 9 : 5;
        printf("%d", tourney_round_over());
    }
    printf(":%d-%d:%d%d%d ", b.wins[0], b.wins[1], b.res[0], b.res[1], b.res[2]);
}
int main(void) { play("112"); play("122"); play("222"); play("1=2"); return 0; }
"""
    assert R._host_run(tmp_path, code).split() == ["001:2-1:112", "001:1-2:122", "001:0-3:222", "001:1-1:132"]
    fight = _fn(src, "begin_fight")
    assert 'b.tourney ? "battletrounds.cfg" : "battlerounds.cfg"' in fight      # round 23: a row of its own
    assert "for (i = 0; i < NROUND; i++) b.res[i] = 0;" in fight


def test_round22_all_three_characters_are_shown():
    src = _mode_src()
    assert "if (b.tourney) draw_lineup(t);" in _fn(src, "draw_intro")
    assert "b.picks[s][i]" in _fn(src, "draw_lineup")
    assert "draw_tally(" in _fn(src, "draw_ready")
    end = _fn(src, "draw_ending")
    assert "draw_ending_tour(t, bph); return;" in end
    tour = _fn(src, "draw_ending_tour")
    assert "for (n = 0; n < N; n++)" in tour and "draw_building(" in tour and "as_fighter(" in tour and "as_was(" in tour
    # a battle that is no tournament says which building it shows, and only a missing one says there is none
    said = end[end.index("b.bld_said = 1;"):]
    assert said.index("no building picture in the set") < said.index("if (tour) pm_log")


def test_round22_an_allys_own_pictures(tmp_path):
    from PIL import Image
    proj = str(tmp_path)
    os.makedirs(os.path.join(proj, "battle"))
    red, blue = Image.new("RGBA", (80, 200), "red"), Image.new("RGBA", (80, 200), "blue")
    red.save(os.path.join(proj, "battle", "medic.gif"), save_all=True, append_images=[blue], duration=100, loop=0)
    blue.save(os.path.join(proj, "battle", "heal.png"))
    d = dict(sb.defaults("godzilla_le"), allies_on=True)
    d["allies"][0][1].update(stand="battle/medic.gif", special="battle/heal.png", flip=True)
    cfg = sb.clean(d)
    ally = cfg["allies"][0][1]
    assert (ally["stand"], ally["special"], ally["flip"]) == ("battle/medic.gif", "battle/heal.png", True)
    assert {"battle/medic.gif", "battle/heal.png"} <= set(sb.file_refs(cfg))
    pics, anims, ally_anims = bb.sprite_sheets(proj, cfg)
    assert anims == [] and [a[:4] for a in ally_anims] == [(0, 1, "idle", "as1_2_idle"), (0, 1, "special", "as1_2_special")]
    assert [n for n, _im in pics] == ["as1_2_idle", "as1_2_special"] and ally_anims[0][7] == 2
    off = dict(cfg, allies_on=False)
    assert bb.sprite_sheets(proj, off) == ([], [], [])       # allies off: nothing carried
    src = _mode_src()
    assert 's_eq(w, "aanim")' in src and "draw_ally_in(0)" in _fn(src, "draw_stage")


def test_round22_the_ally_lines_and_the_portrait_kept_apart():
    port = _port("godzilla_le-1.16.port")
    cfg = sb.clean(dict(sb.defaults("godzilla_le", port), allies_on=True))
    line = (1, 2, "special", "as2_3_special", 100, 200, 4, 6, 12.0, True)
    text = sb.cfg_text(cfg, _masks(port), ally_anims=[line])
    assert "aanim 2 3 special as2_3_special 100 200 4 6 12 1" in text.splitlines()
    assert "aanim" not in sb.cfg_text(dict(cfg, allies_on=False), _masks(port), ally_anims=[line])
    # a battle from before this round has the picture it had, as the portrait
    old = sb.clean_ally({"name": "MEDIC", "picture": "battle/m.png"})
    assert old["picture"] == "battle/m.png" and old["stand"] == old["special"] == ""


# ---- round 23: how many rounds, health and harm of their own, the power bar, words that read --------------------------

def test_r23_rounds_1_to_9_and_the_fewest():
    d = sb.defaults("godzilla_le", _port("godzilla_le-1.16.port"))
    d = sb.set_path(d, "n_rounds", 7)
    assert sb.rounds_in_play(d) == 7 and d["rounds"][6] == d["rounds"][1]      # the added ones: round 2's options
    d = sb.set_path(d, "min_rounds", 9)
    assert d["min_rounds"] == 7                                                   # never more than are played
    d = sb.set_path(d, "rounds.6.seconds", 44)
    d = sb.set_path(sb.set_path(d, "n_rounds", 2), "n_rounds", 7)
    assert d["rounds"][6]["seconds"] == 44 and d["min_rounds"] <= 2                  # fewer rounds lose nothing
    assert sb.set_path(d, "n_rounds", 12)["n_rounds"] == 9 and sb.set_path(d, "n_rounds", 0)["n_rounds"] == 1
    masks = _masks(_port("godzilla_le-1.16.port"))
    lines = sb.cfg_text(d, masks).splitlines()
    assert "rounds 7 2" in lines and len([x for x in lines if x.startswith("round ")]) == 7
    # the tournament has its own
    d = sb.set_path(sb.set_path(d, "tournament", True), "tour.n_rounds", 5)
    assert (d["n_rounds"], sb.tour_of(d)["n_rounds"]) == (7, 5)
    assert len(_tour_lines(sb.cfg_text(d, masks))) and "tour rounds 5 2" in sb.cfg_text(d, masks)


def test_r23_warns_of_more_rounds_than_characters():
    d = sb.set_path(sb.defaults("godzilla_le"), "tournament", True)
    d["fighters"][0] = d["fighters"][0][:4]
    assert sb.warnings(d) == []
    d = sb.set_path(d, "tour.n_rounds", 9)
    assert len(sb.warnings(d)) == 1 and "9 rounds, but Player 1 has only 4 characters" in sb.warnings(d)[0]
    assert not any("characters" in p for p in sb.problems(d))                     # the card still builds
    assert sb.warnings(sb.set_path(d, "tournament", False)) == []
    js = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "battle_page.js"),
              encoding="utf-8").read()
    assert ".warnings" in js


def test_r23_older_saves_play_as_they_did(tmp_path):
    from pinball_decryptor.core import staged_changes
    proj = str(tmp_path)
    old = dict(sb.defaults("godzilla_le"), on=True, tournament=True, power=20, damage=5)
    for k in ("n_rounds", "min_rounds", "health_var", "round_health", "harm_var", "shot_harm", "power_fill"):
        old.pop(k)
    old["rounds"] = old["rounds"][:3]
    old["tour_set"] = {"power": 10, "damage": 4, "health": 60, "rounds": old["rounds"]}
    staged_changes.save(proj, {sb.STAGED_KEY: old})
    d = sb.load(proj, "godzilla_le")
    assert d["power_fill"] == 25 and sb.tour_of(d)["power_fill"] == 40               # as many shots as before fill it
    assert (d["n_rounds"], d["min_rounds"]) == (3, 1)                                # the operator's row went 1 to 3
    assert (sb.tour_of(d)["n_rounds"], sb.tour_of(d)["min_rounds"]) == (3, 3)          # a tournament was always 3


def test_r23_a_health_for_each_round():
    masks = _masks(_port("godzilla_le-1.16.port"))
    d = sb.set_path(sb.defaults("godzilla_le", _port("godzilla_le-1.16.port")), "n_rounds", 6)
    assert "healths 0" not in sb.cfg_text(d, masks).splitlines()[:0]
    d = sb.set_path(d, "health_var", True)
    assert len(d["round_health"]) == 9 and abs(sum(d["round_health"][:6]) - 100) <= 6    # starts as the same total
    for i, v in enumerate((10, 13, 10, 11, 15, 5)):
        d = sb.set_path(d, "round_health.%d" % i, v)
    line = [x for x in sb.cfg_text(d, masks).splitlines() if x.startswith("healths ")][0]
    got = [int(v) for v in line.split()[1:]]
    assert got[:6] == [100, 130, 100, 110, 150, 50] and sum(got[:5]) == 590 and sum(got[:3]) == 330    # his example
    # a tournament's characters each start with a whole health
    t = sb.set_path(sb.set_path(d, "tournament", True), "tour", None)
    t = sb.set_path(sb.set_path(sb.defaults("godzilla_le"), "tournament", True), "tour.health_var", True)
    assert set(sb.tour_of(t)["round_health"]) == {100} and not t["health_var"]


def test_r23_a_harm_for_a_shot():
    masks = _masks(_port("godzilla_le-1.16.port"))
    d = sb.defaults("godzilla_le", _port("godzilla_le-1.16.port"))
    shot = d["sides"][0]["shots"][0]
    d = sb.set_path(d, "shot_harm." + shot, 0.3)
    assert not [x for x in sb.cfg_text(d, masks).splitlines() if x.startswith("harm ") and x != "harm 0 0"]   # not ticked
    d = sb.set_path(d, "harm_var", True)
    assert "harm 0x%x 3" % masks[shot] in sb.cfg_text(d, masks).splitlines()
    assert sb.set_path(d, "shot_harm." + shot, 0.01)["shot_harm"][shot] == 0.1
    # No one's shot has none: the page lists only the players' shots, and a shot given to no one stops counting
    off = sb.move_shot(d, shot, -1)
    assert shot not in dict(sb.harm_shots(off)) and shot in dict(sb.harm_shots(d))
    assert not [x for x in sb.cfg_text(off, masks).splitlines() if x.startswith("harm 0x")]
    assert shot not in sb.set_path(d, "shot_harm." + shot, None)["shot_harm"]
    d = sb.set_path(d, "damage", 0.2)
    assert "numbers 1000 2 250" in sb.cfg_text(d, masks).splitlines()


def test_the_words_say_damage_not_harm():
    """DoomWalrus666: "replacing every instance of harm with damage", in the builder, on the machine and in its log. The
    saved keys (harm_var, shot_harm) keep their names, so a battle saved before still opens with its values."""
    import re
    word = re.compile(r"(?<![\w.])harm(s|ed|ing)?(?![\w(])", re.I)
    for table in (sb.ABILITIES, sb.ALLY_KINDS, sb.TRIGGERS):
        assert not [k for k, v in table.items() if word.search(" ".join(map(str, v)))]
    with open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "battle_page.js"),
              encoding="utf-8") as f:
        page = "\n".join(x for x in f.read().splitlines() if not x.lstrip().startswith("//"))
    assert not word.findall(page)
    assert "Lit shot damage" in page and 'label="Variable damage"' in page and "Damage of each shot" in page
    with open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "battle_mode.c"), encoding="utf-8") as f:
        src = re.sub(r"/\*.*?\*/", "", f.read(), flags=re.S)
    assert not [s for s in re.findall(r'"[^"\n]*"', src) if s != '"harm"' and word.search(s)]
    d = sb.set_path(sb.set_path(sb.defaults("godzilla_le"), "harm_var", True), "shot_harm.Left ramp", 2.0)
    assert sb.clean(d)["harm_var"] and sb.clean(d)["shot_harm"] == {"Left ramp": 2.0}


def test_r23_words_are_easy_to_read():
    d = sb.defaults("godzilla_le")
    for c in ("#404048", "#0000ff", "#8b0000", "#000000", "#c2183a", "#ffffff"):
        for outline in ("black", "white"):
            rim = "#ffffff" if outline == "white" else "#000000"
            assert sb.contrast(sb.readable(c, outline), rim) >= sb.READ_RATIO
    assert sb.readable("#f2c230") == "#f2c230"                                     # one that reads already is kept
    assert sb.word_colour(dict(d, text_colors="exact"), "#404048") == "#404048"
    masks = _masks(_port("godzilla_le-1.16.port"))
    d = sb.defaults("godzilla_le", _port("godzilla_le-1.16.port"))
    d = sb.set_path(d, "fighters.0.0.color", "#404048")
    ink = [x for x in sb.cfg_text(d, masks).splitlines() if x.startswith("ink ")]
    assert "ink 404048 %s" % sb.readable("#404048")[1:] in ink
    lines = sb.cfg_text(dict(d, text_colors="exact", text_back=False, text_small="large"), masks).splitlines()
    assert not [x for x in lines if x.startswith("ink ")] and "back 0" in lines and "small 125" in lines


def test_r23_engine_source():
    src = _mode_src()
    assert "static int full_health(void)" in src
    assert "#define NROUND %d " % sb.ROUNDS_MAX in src and "#define NSLOT %d " % len(sb.MUSIC_SLOTS) in src
    assert "picks[2][NROUND]" in src
    rt = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"), encoding="utf-8").read()
    assert "flippers: the board dropped flipper" in rt


def test_r23_the_rounds_rows_fit_every_menu():
    """Round 23: a game whose menu has no room for "Number of Rounds: Tournament" gets the longest name that fits, never one
    cut short, and a card an earlier version wrote is still known by its old name."""
    from pinball_decryptor.plugins.stern import menu_settings as ms, split_battle as sb
    assert ms.shown_caption("battle_trounds") == ms.shown_caption("battle_trounds", 28) == "Number of Rounds: Tournament"
    assert ms.shown_caption("battle_trounds", 27) == ms.shown_caption("battle_trounds", 23) == "# of Rounds: Tournament"
    assert ms.shown_caption("battle_trounds", 20) == "Rounds: Tournament"
    assert ms.shown_caption("battle_rounds", 24) == "Number of Rounds: Normal"
    assert ms.shown_caption("battle_rounds", 23) == "# of Rounds: Normal"
    assert "BATTLE ROUNDS" in ms.our_labels()
    # MORE SETTINGS holds every row of the battle's at once
    assert len(sb.ROW_KEYS) + 1 <= ms.MAX_SHARED == ms.CEILINGS[ms.MORE_SELECT] <= ms.MSET_MAX
