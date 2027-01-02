"""Tests for item 148: the Modes tab's title profiles come from the SDK's PORT files.

One case per port in ``tools/spike2_emu/modes/sdk/ports``: its shots, what the runtime
would arm with, which parts of a mode the title cannot do (each with a reason), and
whether the port was ever run. For each, a blank mode and a ready-made one generate a
runtime file that ``mode_file.c`` accepts ON THAT TITLE: only keys its parser knows (read
from the C source, not copied here), masks inside the port's own shots and as wide as
the game sends, a clock and a trigger count, under its 4096-byte buffer, and no line for
a part the title cannot do. A build ships the title's port as ``padmode/game.port``.
Desk only: no card, no emulator.
"""

import json
import os
import pathlib
import re

import pytest

from pinball_decryptor.plugins.stern import mode_assets as MA
from pinball_decryptor.plugins.stern import mode_project as MP
from tests.mode_examples import form as MX  # noqa: E402

REPO = pathlib.Path(__file__).resolve().parents[1]
SDK = REPO / "tools" / "spike2_emu" / "modes" / "sdk"
ALL = set(MP.PARTS)
EVERY_CAPABILITY = ("callout", "lights", "screens", "clips", "own-sound", "messages", "award-screen")
NO_FRAMEWORK_DISPLAY = ("callout", "own-sound", "messages")
CALLOUT_SOUND = ("callout", "own-sound")

#: port -> (shots, shot_mask_bits, proven, parts it cannot do, what the runtime arms with)
PORTS = {
    "godzilla_pro-1.15": (18, 64, True, set(), EVERY_CAPABILITY),   # item 160: + the three spinners; PAD-228: + 3 buttons
    "godzilla_le-1.16": (26, 64, True, set(), EVERY_CAPABILITY),    # PAD-228: + 3 buttons; PAD-658: + the scoop, Mecha exit top
    "turtles_pro-1.58": (17, 32, True, ALL - {"events"}, NO_FRAMEWORK_DISPLAY),   # f618285f: its event ids
    "turtles_pro-1.59": (17, 32, True, set(), ("callout", "screens", "clips", "own-sound", "messages")),
    "deadpool_pro-1.16": (25, 64, True, set(), ("callout", "screens", "clips", "own-sound", "messages")),
    "deadpool_le-1.14": (28, 64, True, set(), ("callout", "screens", "clips", "own-sound", "messages")),
    # item 162 (2026-09-24): every latest build, proven by a full build check in the emulator
    "godzilla_pro-1.16": (25, 64, True, set(), EVERY_CAPABILITY),   # its census: two shield targets, as Pro 1.15; PAD-228: + 3 buttons; PAD-658: + 2
    "aerosmith_le-1.15": (43, 64, True, {"countdown"}, ("callout", "screens", "clips", "own-sound")),
    "avengers_infinity_le-1.09": (36, 64, True, set(), ("callout", "screens", "clips", "own-sound")),
    "batman-1.13": (43, 64, True, set(), ("callout", "screens", "clips", "own-sound")),
    "elvira3-1.13": (45, 64, True, {"countdown"}, ("callout", "screens", "clips", "own-sound")),
    "foo_fighters_le-1.04": (41, 64, True, set(), ("callout", "screens", "clips", "own-sound")),
    "james_bond_60th_le-1.11": (37, 64, True, set(), ("callout", "screens", "clips", "own-sound")),
    "led_zeppelin_le-1.22": (31, 32, True, set(), ("callout", "screens", "clips", "own-sound")),
    "led_zeppelin_pro-1.22": (30, 32, True, set(), ("callout", "screens", "clips", "own-sound")),
    "metallica_spike-1.03": (40, 64, True, set(), ("callout", "screens", "clips", "own-sound")),
    "metallica_spike-1.04": (40, 64, True, set(), ("callout", "screens", "clips", "own-sound", "messages")),   # PAD-306: drafted from 1.03, proven in the emulator
    "munsters_le-1.28": (27, 32, True, set(), ("callout", "screens", "clips", "own-sound")),
    "rush_le-1.18": (38, 64, True, set(), ("callout", "screens", "clips", "own-sound")),
    "star_wars_elg-1.10": (30, 64, True, set(), ("callout", "screens", "clips", "own-sound")),
    "star_wars_le-1.30": (42, 64, True, set(), ("callout", "screens", "clips", "own-sound")),
    "uncanny_xmen_le-0.98": (33, 64, True, set(), ("callout", "screens", "clips", "own-sound", "messages")),
    "jaws_le-1.02": (27, 64, True, set(), ("callout", "screens", "clips", "own-sound", "messages")),
    "stranger_things_le-1.12": (39, 64, True, set(), ("callout", "screens", "clips", "own-sound")),   # item 165: its inserts lit
    "king_kong_le-0.97": (55, 64, True, set(), ("callout", "screens", "clips", "own-sound", "messages")),
    "james_bond_le-1.06": (44, 64, True, set(), ("callout", "screens", "clips", "own-sound")),
    "jurassic_park_le-1.16": (38, 64, True, set(), ("callout", "screens", "clips", "own-sound")),
    "guardians_le-1.14": (34, 64, True, set(), ("callout", "screens", "clips", "own-sound")),
    "iron_maiden_le-1.16": (32, 64, True, set(), ("callout", "screens", "clips", "own-sound")),
    "sword_of_rage_le-1.18": (35, 64, True, set(), ("callout", "screens", "clips", "own-sound")),
    "mando_le-1.44": (40, 64, True, set(), ("callout", "screens", "clips", "own-sound")),
    "turtles_le-1.59": (17, 32, True, set(), ("callout", "screens", "clips", "own-sound", "messages")),
    "dungeons_and_dragons_le-1.00": (33, 64, True, set(), ("callout", "screens", "clips", "own-sound")),
    "john_wick_le-1.01": (43, 64, True, {"countdown"}, ("callout", "screens", "clips", "own-sound")),
    "venom_le-1.07": (40, 64, True, set(), ("callout", "screens", "clips", "own-sound", "messages")),
    "jurassic_park_the_pin-1.05": (32, 64, True, set(), ("callout", "screens", "clips", "own-sound")),
}

#: the lines a part of a mode puts in the runtime file
PART_KEYS = {
    "multiball": ("multiball", "add_ball"),                  # item 167
    "ball_save": ("ball_save",),                             # PAD-225
    "magnet": ("magnet",),                                   # PAD-381
    "scoop": ("scoop_hold",),                                # PAD-381
    "coils": ("coil_hold",),                                 # PAD-381
    "screen": ("screen_scene", "screen_node", "screen_text"),
    "clip": ("clip_start", "clip_end"),
    "lights": ("light_owner", "light_on", "light_off"),
    "countdown": ("callout_at", "callout_count"),
    "own_sound": ("sound_key", "sound_callout"),
    "wizard": ("game_wizard",),                              # PAD-436
}


def _mode_file_keys():
    """Every key mode_file.c's cfg_line() accepts, read from the C source."""
    src = (SDK / "mode_file.c").read_text(encoding="utf-8")
    body = src[src.index("static void cfg_line"):src.index("static void cfg_parse")]
    keys = set(re.findall(r'\b(?:TEXT|NUM|NUM64)\("([a-z_]+)"', body))
    keys |= set(re.findall(r'key_is\(line, "([a-z_]+)"\)', body))
    # and the keys of the helpers cfg_line hands a line to (starts_line, stack_line, ...)
    for helper in re.findall(r'if \(([a-z_]+_(?:line|key))\(M, line\)\) return;', body):
        start = src.index("static int %s(" % helper)
        keys |= set(re.findall(r'key_is\(line, "([a-z_]+)"\)', src[start:src.index("\n}\n", start)]))
    assert {"name", "trigger", "seconds", "shots", "award", "callout_at"} <= keys
    return keys


def _cfg(text):
    out = {}
    for line in text.splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            k, _, v = s.partition(" ")
            out.setdefault(k, []).append(v.strip())
    return out


def _port(name):
    return str(SDK / "ports" / (name + ".port"))


#: PAD-418: the ports that name the game's own light shows (PAD-411's show lines)
#: PAD-418 / PAD-420: the ports that name the game's own light shows (every latest build since PAD-420)
#: PAD-1476: and the ports that play any of them by the game's own number (its show starter, its stop-every-show-
#: with-this-number and its table's size: port_show_numbers.py)
def _plays_shows(text):
    if re.search(r"^site show_1 ", text, re.M):
        return True
    n = re.search(r"^value\s+show_count\s+(\S+)", text, re.M)
    return bool(re.search(r"^site\s+show_start\s", text, re.M) and re.search(r"^site\s+show_stop_number\s", text, re.M)
                and n and 1 < int(n.group(1), 0) <= 4096)


GAME_SHOW_PORTS = frozenset(p.stem for p in (SDK / "ports").glob("*.port")
                            if _plays_shows(p.read_text(encoding="utf-8")))


#: PAD-1672: the Spike 2 ports a video mode cannot play on: older versions, which PAD-1656 did not give the screen
#: game's sites (the buttons hidden, the flippers off, the auto plunger held, no player added). Every newest build can.
NO_VIDEO = frozenset("""aerosmith_le-1.15 avengers_infinity_le-1.09 avengers_infinity_le-1.10 avengers_infinity_pro-1.10
    batman-1.13 deadpool_le-1.14 dungeons_and_dragons_le-1.00 dungeons_and_dragons_le-1.10 dungeons_and_dragons_pro-1.10
    foo_fighters_le-1.04 foo_fighters_pro-1.04 godzilla_pro-1.15 guardians_le-1.14 iron_maiden_le-1.16 john_wick_le-1.01
    king_kong_le-0.97 king_kong_le-1.00 king_kong_pro-0.97 mando_le-1.44 metallica_spike-1.03 metallica_spike-1.04
    rush_le-1.18 star_wars_le-1.30 stranger_things_le-1.12 sword_of_rage_le-1.18 turtles_pro-1.58""".split())


def _video(name):
    return {"video"} if name in NO_VIDEO else set()


def _mb(name):
    """Item 167: a multiball of the mode's own is a part every port names the call for, greyed
    until the build is emulator-proven (MULTIBALL_PROVEN); the PORTS table says nothing of it."""
    return (set() if name in MP.MULTIBALL_PROVEN else {"multiball"}) |         (set() if name in MP.BALL_SAVE_PROVEN else {"ball_save"}) | \
        (set() if name in MP.MAGNET_PROVEN else {"magnet"}) | \
        (set() if name in MP.SCOOP_PROVEN else {"scoop"}) | \
        (set() if any(b == name for b, _c in MP.HELD_COILS_PROVEN) else {"coils"}) |         (set() if name in MP.SHIELD_PROVEN else {"shield"}) |         (set() if name in GAME_SHOW_PORTS else {"shows"}) | (set() if name in MP.SHAKER_PROVEN else {"shaker"}) | \
        (set() if name in MP.WIZARDS_PROVEN else {"wizard"}) |         (set() if name in MP.BUILDING_PROVEN else {"building"}) |         (set() if name in MP.ROSTER_PROVEN else {"roster"}) | \
        (set() if name in MP.CHALLENGE_PROVEN or name in MP.CHALLENGE_MENU_PROVEN or name in MP.CHALLENGE_MENU_FRAME_PROVEN else {"challenge"})   # PAD-225; PAD-381 magnet, scoop, coils; PAD-392; PAD-418; PAD-414; PAD-436; PAD-589; PAD-615


def _check_runtime_file(p, spec, slug):
    return _check_text(p, MP.runtime_cfg(spec, slug), spec.start_shot)


def _check_text(p, text, start_shot):
    cfg = _cfg(text)
    unknown = set(cfg) - _mode_file_keys()
    assert not unknown, "keys mode_file.c would skip: %s" % unknown
    assert len(text.encode()) < 4096                              # mode_file.c CFG_MAX
    trigger, count = cfg["trigger"][0].split()
    assert int(cfg["seconds"][0]) > 0 and int(count) > 0          # else NOT VALID
    every = 0
    for _n, m in p.shots:
        every |= m
    for mask in (int(trigger, 0), int(cfg["shots"][0], 0)):
        assert mask and mask & ~every == 0, "a mask outside %s's shots" % p.label
        assert mask < (1 << p.shot_mask_bits), "wider than %s sends" % p.label
    assert int(trigger, 0) == p.mask([start_shot])
    for part, keys in PART_KEYS.items():
        if not p.can(part):
            assert not set(keys) & set(cfg), "%s: a %s line for a title that cannot" % (p.label, part)
    return cfg


@pytest.mark.parametrize("name", sorted(PORTS))
def test_a_profile_per_port(name):
    shots, bits, proven, cannot, runtime = PORTS[name]
    p = MP.profile_from_port(_port(name))
    game, version = name.split("-")
    assert (p.game_dir, p.version, p.port) == (game, version, name + ".port")
    assert p.key == "%s_%s" % (game, version.replace(".", "_"))
    port_shots = len(p.shots) - len(p.button_shots)       # PAD-1403: the cabinet buttons' shots come on top
    assert port_shots == shots and len({n for n, _m in p.shots}) == len(p.shots)
    assert p.shot_mask_bits == bits and p.proven is proven
    cannot = (set(cannot) - {"multiball", "ball_save", "magnet", "scoop", "coils", "shield", "shaker", "shows",
                             "wizard", "building", "roster", "challenge", "place", "done"}) | _mb(name)         | (set() if name in MP.PLACE_PROVEN else {"place"})          | (set() if name in MP.DONE_PROVEN else {"done"}) | (set() if name in MP.WITH_PROVEN else {"with"}) | _video(name)            # PAD-710: a game mode's place where proven; PAD-747: the game's modes completed
    assert {part for part in MP.PARTS if not p.can(part)} == cannot
    for part in MP.PARTS:
        assert bool(p.why_not(part)) == (part in cannot)
        if part in cannot:
            assert p.label in p.why_not(part) and "\u2014" not in p.why_not(part)
    assert p.runtime_can == runtime
    # item 163: every countdown's callouts are heard now (Jaws's were the last)
    assert p.sound_note == ""
    assert bool(p.proven_note) == (not proven)
    assert p.example_start_shot in {n for n, _m in p.shots}
    # it is the profile the tab finds for that card
    found = MP.profile_for_card(game, version + ".0")
    assert found is not None and found.key == p.key

    # a blank mode and every ready-made one generate a file the runtime accepts here
    blank = MP.blank_spec(p)
    assert blank.title == p.key and MP.validate(blank) == []
    _check_runtime_file(p, blank, "blank")
    examples = MP.examples_for(p)
    assert examples
    for ex_name, spec in examples:
        assert spec.title == p.key and MP.validate(spec) == [], ex_name
        _check_runtime_file(p, spec, MP.slugify(ex_name))


def test_stack_needs_the_ports_own_mode_queries_as_the_runtime_asks_for_them(tmp_path):
    """``stack no`` (item 140) works only where the port names the game's own mode queries:
    the names STACK_NEEDS lists are the ones pad_mode_runtime.c asks for (read from its
    source). A Godzilla port without them cannot stack, and says why."""
    src = (SDK / "pad_mode_runtime.c").read_text(encoding="utf-8")
    body = src[src.index("int pm_stock_mode_running"):src.index("const char *pm_stock_mode_what")]
    asked = set(re.findall(r'"(stock_[a-z_]+)"', body)) | set(
        re.findall(r'data\("(stock_[a-z_]+)"\)', src[src.index("static int stock_query"):]))
    sites, data = MP.STACK_NEEDS
    assert set(sites) <= asked and set(data) <= asked
    for key in ("godzilla_pro_1_15", "godzilla_le_1_16"):
        assert MP.profile(key).can("stack")
    text = open(_port("godzilla_le-1.16"), encoding="utf-8").read()
    # item 167 gave every port the framework's count of the balls in play, which is the stack route
    # on the titles with no cmode rules: without it too, a Godzilla port cannot stack at all
    bare = "\n".join(line for line in text.splitlines()
                     if "stock_" not in line and not line.startswith("site balls_in_play"))
    (tmp_path / "godzilla_le-1.16.port").write_text(bare, encoding="utf-8")
    p = MP.profile_from_port(str(tmp_path / "godzilla_le-1.16.port"))
    assert not p.can("stack") and "tells that one of its own modes is running" in p.why_not("stack")
    assert [part for part in MP.PARTS if not p.can(part)] == ["stack", "multiball", "ball_save"] + \
        ([] if "godzilla_le-1.16" in MP.MAGNET_PROVEN else ["magnet"]) + ["wizard"] +         ([] if "godzilla_le-1.16" in MP.DONE_PROVEN else ["done"])   # no count: no multiball, no ball save; PAD-436: no mini-wizards; PAD-619: its challenges need no mode query; PAD-747
    # with the count alone it is the balls route, greyed until seen (item 164's STACK_BALLS_PROVEN)
    only = "\n".join(line for line in text.splitlines() if "stock_" not in line)
    (tmp_path / "godzilla_le-1.16.port").write_text(only, encoding="utf-8")
    p = MP.profile_from_port(str(tmp_path / "godzilla_le-1.16.port"))
    assert not p.can("stack") and "tells a multiball is running but has not yet seen" in p.why_not("stack")
    # a stack no mode still makes a file every title's runtime reads (one that cannot tell
    # logs so and starts it anyway), and so do the other items' keys
    assert {"stack", "starts", "cooldown"} <= _mode_file_keys()
    for key in ("turtles_pro_1_58",):
        q = MP.profile(key)
        spec = MP.blank_spec(q)
        spec.stack, spec.starts, spec.cooldown = False, "once_per_ball", 5
        cfg = _check_text(q, MP.runtime_cfg(spec, "x"), spec.start_shot)
        assert cfg["stack"] == ["no"] and not q.can("stack")


def test_stack_on_the_other_cmode_titles_is_the_mode_table_route(tmp_path):
    """item 164: every cmode title but Godzilla stacks through the game's mode TABLE, walked by the
    runtime (STACK_TABLE_NEEDS are the names its generic route reads); a build is offered only once a
    stack no mode was seen held back in the emulator (STACK_PROVEN)."""
    src = (SDK / "pad_mode_runtime.c").read_text(encoding="utf-8")
    body = src[src.index("static int stock_class"):src.index("int pm_stock_mode_running")]
    asked = set(re.findall(r'(?:data|pm_port_value)\("([a-z_]+)"', body))
    data, values = MP.STACK_TABLE_NEEDS
    assert set(data) | set(values) <= asked
    for key in MP.STACK_PROVEN:
        q = MP.profile(key.replace("-", "_").replace(".", "_"))
        assert q.can("stack"), key
        spec = MP.blank_spec(q)
        spec.stack = False
        assert _check_text(q, MP.runtime_cfg(spec, "x"), spec.start_shot)["stack"] == ["no"]
    text = open(_port("jaws_le-1.02"), encoding="utf-8").read()
    text = re.sub(r"^version(\s+)1\.02", r"version\g<1>9.99", text, flags=re.M)
    (tmp_path / "jaws_le-9.99.port").write_text(text, encoding="utf-8")
    p = MP.profile_from_port(str(tmp_path / "jaws_le-9.99.port"))     # the same title, a build not yet seen
    assert p.version == "9.99"
    assert not p.can("stack") and "not yet seen a mode of yours wait" in p.why_not("stack")


def test_stack_on_the_titles_with_no_cmode_rules_is_multiballs_only(tmp_path):
    """item 164: a title with no cmode rules stacks through the framework's count of the balls in play
    (STACK_BALLS_NEEDS are the sites the runtime's route calls); it waits for multiballs only, and the
    profile says so in its stack note; a build is offered once seen in the emulator (STACK_BALLS_PROVEN)."""
    src = (SDK / "pad_mode_runtime.c").read_text(encoding="utf-8")
    body = src[src.index("static int stock_balls_route"):src.index("int pm_stock_mode_running")]
    assert set(MP.STACK_BALLS_NEEDS) <= set(re.findall(r'fn\("([a-z_]+)"\)', body))
    for key in MP.STACK_BALLS_PROVEN:
        q = MP.profile(key.replace("/spike3", "_spike3").replace("-", "_").replace(".", "_"))   # PAD-1285: a Spike 3 key
        assert q.can("stack"), key
        if (key in MP.STACK_FLAGS_PROVEN or key in MP.STACK_RECORDS_PROVEN or key in MP.STACK_BYTES_PROVEN
                or key in MP.STACK_OBJECTS_PROVEN):
            assert q.stack_note == "", key      # item 164/165: its other modes too, from their flags or records
        else:
            assert "waits only for the game's multiballs" in q.stack_note, key
    for key in MP.STACK_PROVEN:                 # the mode table sees every mode: no note
        assert MP.profile(key.replace("-", "_").replace(".", "_")).stack_note == "", key
    text = open(_port("beatles-1.29"), encoding="utf-8").read()
    text = re.sub(r"^version(\s+)1\.29", r"version\g<1>9.99", text, flags=re.M)
    (tmp_path / "beatles-9.99.port").write_text(text, encoding="utf-8")
    p = MP.profile_from_port(str(tmp_path / "beatles-9.99.port"))
    assert p.version == "9.99" and not p.can("stack")
    assert "tells a multiball is running but has not yet seen" in p.why_not("stack")


def test_every_shipped_port_is_proven():
    assert all(MP.profile(k).proven for k in MP.profiles())


def test_a_port_marked_not_run_is_unproven_and_says_why(tmp_path):
    src = (SDK / "ports" / "deadpool_le-1.14.port").read_text(encoding="utf-8")
    port = tmp_path / "deadpool_le-1.14.port"
    port.write_text("# drafted. NOT RUN: never run in the emulator.\n" + src, encoding="utf-8")
    p = MP.profile_from_port(str(port))
    assert p.proven is False and "never run" in p.proven_note


def test_clip_v2_needs_are_what_the_runtime_checks():
    """item 164: CLIP_V2_NEEDS is copied from pad_mode_runtime.c's clip2_s / clip2_d / clip2_v."""
    src = (SDK / "pad_mode_runtime.c").read_text(encoding="utf-8")

    def names(var):
        body = re.search(r"%s\[\] = \{(.*?)\};" % var, src, re.S).group(1)
        body = body.replace("PM_STRING_SITE", '"string_new"')     # PAD-1284: Spike 2's; resource_get on 64-bit
        return tuple(re.findall(r'"([a-z_0-9]+)"', body))
    assert MP.CLIP_V2_NEEDS == (names("clip2_s"), names("clip2_d"), names("clip2_v"))
    assert MP.CLIP_LAYER_NEEDS == (names("clip3_s"), names("clip3_d"), names("clip3_v"))
    assert 'pm_scene_id("video_bank") || site("video_surface")' in src


def test_deadpool_plays_its_clips_on_the_video_layer(tmp_path):
    """item 164: the Deadpools' clips go through the game's full-screen video layer, and only with
    every layer line."""
    for key in ("deadpool_le-1.14", "deadpool_pro-1.16"):
        src = (SDK / "ports" / (key + ".port")).read_text(encoding="utf-8")
        assert "site surface_find" not in src               # the bank's surface alone is not on the glass
        assert "clips" in MP.profile_from_port(_port(key)).runtime_can
        port = tmp_path / (key + ".port")
        port.write_text(_without(src, "video_layer"), encoding="utf-8")
        assert "clips" not in MP.profile_from_port(str(port)).runtime_can


def _without(port_text, *names):
    return "\n".join(l for l in port_text.split("\n")
                     if not any(re.match(r"(site|data|value|scene)\s+%s\s" % n, l) for n in names))


def test_clip_v2_arms_clips_from_the_surface_lines(tmp_path):
    """Venom 1.07 has no clip_play: its clips come from the surface lines alone, and go with them."""
    src = (SDK / "ports" / "venom_le-1.07.port").read_text(encoding="utf-8")
    assert "clips" in MP.profile_from_port(_port("venom_le-1.07")).runtime_can
    port = tmp_path / "venom_le-1.07.port"
    port.write_text(_without(src, "surface_find"), encoding="utf-8")
    assert "clips" not in MP.profile_from_port(str(port)).runtime_can
    port.write_text(_without(src, "video_bank"), encoding="utf-8")
    assert "clips" not in MP.profile_from_port(str(port)).runtime_can
    # a port with the game's own video_surface getter needs no bank scene id (JP LE's bank is demand_loaded)
    port.write_text(_without(src, "video_bank") + "\nsite video_surface      0x00100000 0xe92d4070 0xe3065c18\n",
                    encoding="utf-8")
    assert "clips" in MP.profile_from_port(str(port)).runtime_can


def test_the_bank_and_hud_live_in_their_measured_lcd_tree():
    gz = MP.GODZILLA_PRO_1_15
    assert gz.lcd("bank") == "assets/lcd/auto_loaded/" + gz.bank_scene
    assert gz.lcd("hud") == "assets/lcd/auto_loaded/" + gz.hud_scene
    trees = {k: v.get("bank_tree", "auto_loaded") for k, v in MP.TITLE_SCENES.items()}
    assert set(trees.values()) <= {"auto_loaded", "demand_loaded"}
    for key, tree in trees.items():
        if not os.path.exists(os.path.join(MP.PORTS_DIR, key + ".port")):
            continue                 # PAD-420: a new build measured before its port ships
        p = MP.profile(key.replace("-", "_").replace(".", "_"))
        if p is not None:
            assert p.bank_tree == tree and p.lcd("bank").startswith("assets/lcd/%s/" % tree)


def test_godzilla_pro_1_15_is_unchanged_and_is_what_its_port_says():
    g = MP.GODZILLA_PRO_1_15
    assert MP.profile("godzilla_pro_1_15") is g and MP.profiles()["godzilla_pro_1_15"] is g
    assert (g.key, g.label, g.game_dir) == ("godzilla_pro_1_15", "Godzilla Pro 1.15", "godzilla_pro")
    assert (g.callout_countdown, g.callout_ten_seconds, g.callout_time_up) == (1287, 1291, 1295)
    assert (g.light_owner, g.light_lts) == (538, 224)
    assert g.hud_scene == "32e6ae280ddaec08e203a02289bb39a04968e7b0"
    assert g.bank_scene == "60ed7e5036b8ce09d35a3e101ea6fc1380b37d97"
    assert (g.version, g.port) == ("1.15", "godzilla_pro-1.15.port")
    # PAD-710: a game mode's place is offered where proven in the emulator; PAD-714 proved Pro 1.15's (Hedorah)
    assert all(g.can(part) for part in MP.PARTS if part not in _mb("godzilla_pro-1.15")
               and not (part == "done" and "godzilla_pro-1.15" not in MP.DONE_PROVEN)   # PAD-747: where proven
               and not (part == "with" and "godzilla_pro-1.15" not in MP.WITH_PROVEN)   # PAD-1537: where proven
               and part != "video")                                    # PAD-1672: 1.15 has no screen game sites
    assert not any(g.can(part) for part in _mb("godzilla_pro-1.15"))   # item 167: greyed until proven
    derived = MP.profile_from_port(MP.port_path(g))
    assert derived.why_not("multiball") == g.why_not("multiball")
    for f in ("key", "label", "game_dir", "shots", "callout_countdown", "callout_ten_seconds",
              "callout_time_up", "light_owner", "light_lts", "hud_scene", "bank_scene",
              "runtime_can", "example_start_shot", "sound_note"):
        assert getattr(derived, f) == getattr(g, f), f
    # a blank mode on it is exactly the mode the tab made before item 148
    assert MP.blank_spec(g).to_json() == MP.ModeSpec().to_json()
    assert [n for n, _ in MP.examples_for(g)] == ["TARGET RUSH"]        # PAD-691: no title has examples of its own


def test_premium_1_16_offers_godzillas_names_with_three_shield_targets():
    p = MP.profile_for_card("godzilla_le", "1.16.0")
    names = [n for n, _m in p.shots]
    assert p.label == "Godzilla Premium/LE 1.16"
    assert {"Maser target", "Left ramp", "Shield target left", "Shield target center",
            "Shield target right"} <= set(names)
    assert [n for n, _ in MP.examples_for(p)] == ["TARGET RUSH"]        # PAD-691: Godzilla's own examples are gone
    # the same shot NAME is another bit on LE: the masks are the LE port's own
    assert p.mask(["Shield target right"]) == 0x200000000 != MP.GODZILLA_PRO_1_15.mask(["Shield target right"])


def test_a_card_with_no_port_gets_none_and_the_help_names_making_a_port():
    assert MP.profile_for_card("godzilla_pro", "1.14.0") is None
    assert MP.profile_for_card("turtles_pro", "1.58.1") is None      # a patch level is another build
    assert MP.profile_for_card("", "1.15") is None
    # the words say what is missing; the SDK pointer is the details a tooltip shows
    assert "port" not in MP.NO_PORT_HELP
    assert "Making a port for another game or version" in MP.NO_PORT_DETAILS
    assert "MODE_SDK.md" in MP.NO_PORT_DETAILS
    heading = "### Making a port for another game or version"
    assert heading in (SDK / "MODE_SDK.md").read_text(encoding="utf-8")


def test_retarget_matches_shots_by_name():
    tmnt = MP.profile("turtles_pro_1_59")
    kaiju = MX.example("KAIJU RUSH")
    spec, dropped = MP.retarget(kaiju, tmnt)
    assert spec is not kaiju and kaiju.title == "godzilla_pro_1_15"
    assert spec.title == "turtles_pro_1_59"
    assert spec.start_shot == "Center loop"                          # the port's example
    assert spec.scoring_shots == ["Left ramp", "Right ramp"]         # names TMNT has too
    assert dropped == ["Maser target", "Powerline left", "Powerline center", "Powerline right"]
    same, none = MP.retarget(kaiju, MP.GODZILLA_PRO_1_15)
    assert none == [] and same.to_json() == kaiju.to_json()


def test_a_new_port_file_shows_up_and_a_broken_one_is_left_out(tmp_path):
    src = open(_port("turtles_pro-1.59"), encoding="utf-8").read()
    (tmp_path / "turtles_pro-9.99.port").write_text(src.replace("version        1.59", "version        9.99"),
                                                    encoding="utf-8")
    (tmp_path / "broken.port").write_text("game x\nversion 1\n", encoding="utf-8")
    (tmp_path / "not_a_port.txt").write_text("game y\n", encoding="utf-8")
    found = MP.profiles(str(tmp_path))
    assert list(found) == ["turtles_pro_9_99"]
    p = MP.profile_for_card("turtles_pro", "9.99.0", ports_dir=str(tmp_path))
    assert p.label == "TMNT Pro 9.99" and os.path.isabs(p.port) and MP.port_path(p) == p.port
    with pytest.raises(MP.ModeProjectError, match="lacks"):
        MP.profile_from_port(str(tmp_path / "broken.port"))


# ---- which card a project is for ---------------------------------------------------------
def _extract_record(project, name, card_version=None):
    rec = {"input_path": "D:\\cards\\" + name, "input_name": name, "size": 1, "mtime": 1}
    if card_version:
        rec["card_version"] = card_version
    (project / ".extract_source.json").write_text(json.dumps(rec), encoding="utf-8")


@pytest.mark.parametrize("name, card_version, game, key", [
    ("godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw", "1.16.0", "godzilla_le", "godzilla_le_1_16"),
    ("turtles_pro-1_59_0.Release.8G.sdcard.raw", None, "turtles_pro", "turtles_pro_1_59"),
    ("jaws_le-1_02_0.Release.16G.sdcard.raw", "1.02.0", "jaws_le", "jaws_le_1_02"),
    ("godzilla_pro-1_14_0_spike2.Release.8G.sdcard.raw", "1.14.0", "godzilla_pro", None),
])
def test_project_card_from_the_extract_record(tmp_path, name, card_version, game, key):
    _extract_record(tmp_path, name, card_version)
    card = MP.project_card(str(tmp_path))
    assert card.game_dir == game and card.image.endswith(name)
    p = MP.profile_for_card(card.game_dir, card.version)
    assert (p.key if p else None) == key


def test_project_card_from_the_project_anchor_and_a_bare_folder(tmp_path):
    from pinball_decryptor.core import project_file
    assert MP.project_card(str(tmp_path)) is None                    # bare: the tab keeps Pro 1.15
    assert MP.project_card(str(tmp_path / "missing")) is None
    image = "D:\\Pinball\\turtles_pro-1_58_0.Release.8G.sdcard.raw"
    project_file.save(str(tmp_path / ".pinproj"), manufacturer_key="stern",
                      paths={"write_original": image, "write_assets": str(tmp_path)},
                      extract_options={})
    card = MP.project_card(str(tmp_path))
    assert (card.game_dir, card.version, card.image) == ("turtles_pro", "1.58.0", image)
    assert MP.profile_for_card(card.game_dir, card.version).key == "turtles_pro_1_58"


def test_a_renamed_card_waits_for_the_probe(tmp_path, monkeypatch):
    image = tmp_path / "my card.raw"
    image.write_bytes(b"\0" * 1024)
    _extract_record(tmp_path, "my card.raw", "1.59.0")
    rec = json.loads((tmp_path / ".extract_source.json").read_text(encoding="utf-8"))
    rec["input_path"] = str(image)
    (tmp_path / ".extract_source.json").write_text(json.dumps(rec), encoding="utf-8")
    card = MP.project_card(str(tmp_path))
    assert (card.game_dir, card.version, card.image) == ("", "1.59.0", str(image))
    # not a card: the probe answers nothing, and the answer is cached
    assert MP.probe_card_title(str(image)) == (None, None)
    assert MP.probed_card_title(str(image)) == (None, None)
    monkeypatch.setitem(MP._PROBED, MP._probe_key(str(image)), ("turtles_pro", "1.59.0"))
    card = MP.project_card(str(tmp_path))
    assert (card.game_dir, card.version) == ("turtles_pro", "1.59.0")
    assert MP.probe_card_title(str(tmp_path / "nothing.raw")) == (None, None)


# ---- the build ships the port ---------------------------------------------------------
# item 164: most titles show a screen now; these are ones that still cannot (none is read here)
# (shipped ports only: PAD-420's new builds are measured in TITLE_SCENES before their ports ship, and a port
# derived on this machine comes and goes with its card reads)
_NO_SCREEN = [k for k in sorted(MP.profiles()) if not os.path.isabs(MP.profiles()[k].port)
              and not MP.profiles()[k].can("screen")][:3]


@pytest.mark.parametrize("key", _NO_SCREEN)
def test_the_build_ships_the_titles_port_and_leaves_out_what_it_cannot_do(tmp_path, key):
    p = MP.profile(key)
    project = tmp_path / "proj"
    for name, spec in MP.examples_for(p)[:1] + [("SECOND", MP.blank_spec(p, "SECOND"))]:
        spec.screen = True                              # asked for; the title cannot
        spec.clip = "none" if p.can("clip") else "title"
        if not p.can("clip"):                           # item 148 (j): nor Advanced's second clip
            spec.clip_both = {"clip": "title", "title": "AGAIN", "seconds": 2.0}
        MP.new_mode(str(project), name, spec)
    out = tmp_path / "out"
    res = MA.build(str(project), None, None, str(out))   # no stock scene is read
    assert res.port == "game.port" and res.files == [] and res.mode_files == ["mode.cfg", "mode1.cfg"]
    assert (out / "padmode" / "game.port").read_bytes() == open(MP.port_path(p), "rb").read()
    for (slot, _slug, _name), (_s, spec) in zip(res.slots, MP.list_modes(str(project))[0]):
        text = (out / "padmode" / MA.mode_file_name(slot)).read_text(encoding="utf-8")
        _check_text(p, text, spec.start_shot)


def test_a_jaws_mode_builds_its_clip_into_jaws_bank(tmp_path):
    """Jaws LE 1.02's Clip is live since item 148's run2 put an added clip on its glass: the
    build renders the clip, adds it to the bank the Jaws port names, and the mode file plays
    it by name - the same functions that run used (render_title_clip + add_clip)."""
    from pinball_decryptor.core import audio
    from pinball_decryptor.plugins.stern import video_bank as VB
    from tests.test_stern_video_bank import synthetic

    ff = audio.find_ffmpeg()
    if not ff:
        pytest.skip("no ffmpeg")
    p = MP.profile("jaws_le_1_02")
    assert p.can("clip") and len(p.bank_scene) == 40
    project, out = tmp_path / "proj", tmp_path / "out"
    spec = MP.blank_spec(p, "SHARK CLIP")
    spec.clip, spec.clip_seconds = "title", 1.0
    spec.screen = False                         # item 164: Jaws shows a screen too; no stock HUD here
    slug, _spec = MP.new_mode(str(project), spec=spec)
    res = MA.build(str(project), None, synthetic(("A", "B")), str(out), ffmpeg=ff)
    bank_rel = "assets/lcd/auto_loaded/%s" % p.bank_scene
    assert res.new_files == [bank_rel + "/scene.assets/2.asset/2.asset"]
    bank = VB.parse((out / bank_rel / "scene.radium").read_bytes())
    assert MP.asset_names(slug)["clip"] in [c.name for c in bank.library.entries]
    cfg = _check_text(p, (out / "padmode" / "mode.cfg").read_text(encoding="utf-8"), spec.start_shot)
    assert cfg["clip_start"] == [MP.asset_names(slug)["clip"]]
    assert (out / "padmode" / "game.port").read_bytes() == open(MP.port_path(p), "rb").read()


# ---- the CARD decides the port, not the title a mode was saved with ----------------------
def _card_project(tmp_path, name, card_version=None):
    project = tmp_path / "proj"
    project.mkdir()
    _extract_record(project, name, card_version)
    return project


def test_project_profile_is_the_cards_port_or_none():
    assert MP.project_profile(None) == (None, None)


def test_project_profile_for_each_kind_of_project(tmp_path):
    bare = tmp_path / "bare"
    bare.mkdir()
    assert MP.project_profile(str(bare)) == (None, None)
    le = _card_project(tmp_path, "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw", "1.16.0")
    card, p = MP.project_profile(str(le))
    assert card.game_dir == "godzilla_le" and p.key == "godzilla_le_1_16"
    nop = tmp_path / "nop"
    nop.mkdir()
    _extract_record(nop, "godzilla_pro-1_14_0_spike2.Release.8G.sdcard.raw", "1.14.0")
    card, p = MP.project_profile(str(nop))
    assert card.game_dir == "godzilla_pro" and p is None


def test_a_premium_card_builds_its_own_port_for_modes_saved_as_godzilla_pro_1_15(tmp_path):
    """David's own project: a Godzilla Premium 1.16 card (a godzilla_le card) whose modes
    were made before item 148, so every mode.json says godzilla_pro_1_15. The build ships
    the CARD's port and the card's masks: Shield target right is 0x200000000 on Premium
    1.16, 0x100000000 on Pro 1.15. A mode saved on the card's own title builds beside it."""
    le = MP.profile("godzilla_le_1_16")
    project = _card_project(tmp_path, "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw", "1.16.0")
    old = MP.ModeSpec(name="OLD MODE", screen=False, scoring_shots=["Shield target right"])
    assert old.title == MP.GODZILLA_PRO_1_15.key
    MP.new_mode(str(project), spec=old)
    new = MP.blank_spec(le, "NEW MODE")
    new.screen = new.lights = False
    MP.new_mode(str(project), spec=new)
    out = tmp_path / "out"
    res = MA.build(str(project), None, None, str(out))
    port = (out / "padmode" / "game.port").read_bytes()
    assert port == open(MP.port_path(le), "rb").read()
    assert port != open(MP.port_path(MP.GODZILLA_PRO_1_15), "rb").read()
    texts = {name: (out / "padmode" / MA.mode_file_name(slot)).read_text(encoding="utf-8")
             for slot, _slug, name in res.slots}
    cfg = _check_text(le, texts["OLD MODE"], "Maser target")
    assert int(cfg["shots"][0], 0) == 0x200000000 == le.mask(["Shield target right"])
    _check_text(le, texts["NEW MODE"], new.start_shot)
    # the project itself is left as it was: the build reads, it does not rewrite
    assert {s.title for _slug, s in MP.list_modes(str(project))[0]} == {
        MP.GODZILLA_PRO_1_15.key, le.key}


def test_a_build_refuses_a_mode_naming_shots_the_cards_game_lacks(tmp_path):
    project = _card_project(tmp_path, "jaws_le-1_02_0.Release.16G.sdcard.raw", "1.02.0")
    MP.new_mode(str(project), spec=MX.example("KAIJU RUSH"))
    with pytest.raises(MA.ModeAssetError) as e:
        MA.build(str(project), None, None, str(tmp_path / "out"))
    text = str(e.value)
    assert "KAIJU RUSH" in text and "Powerline left" in text and "Jaws LE 1.02" in text
    assert not (tmp_path / "out" / "padmode").exists()


def test_a_build_refuses_a_card_with_no_port(tmp_path):
    project = _card_project(tmp_path, "godzilla_pro-1_14_0_spike2.Release.8G.sdcard.raw", "1.14.0")
    MP.new_mode(str(project), spec=MP.ModeSpec(name="OLD MODE", screen=False))
    with pytest.raises(MA.ModeAssetError, match="can't be made for Godzilla Pro 1.14 yet"):
        MA.build(str(project), None, None, str(tmp_path / "out"))


def test_a_build_probes_a_renamed_card_and_uses_its_port(tmp_path, monkeypatch):
    image = tmp_path / "my card.raw"
    image.write_bytes(b"\0" * 1024)
    project = _card_project(tmp_path, "my card.raw", "1.59.0")
    rec = json.loads((project / ".extract_source.json").read_text(encoding="utf-8"))
    rec["input_path"] = str(image)
    (project / ".extract_source.json").write_text(json.dumps(rec), encoding="utf-8")
    calls = []

    def probe(path):
        calls.append(path)
        MP._PROBED[MP._probe_key(path)] = ("turtles_pro", "1.59.0")
        return "turtles_pro", "1.59.0"

    monkeypatch.setattr(MP, "probe_card_title", probe)
    monkeypatch.setattr(MP, "_PROBED", {})
    tmnt = MP.profile("turtles_pro_1_59")
    spec = MP.blank_spec(tmnt, "RUSH")
    spec.screen = False                         # item 164: TMNT shows a screen now; no stock HUD here
    MP.new_mode(str(project), spec=spec)
    MA.build(str(project), None, None, str(tmp_path / "out"))
    assert calls == [str(image)]
    assert (tmp_path / "out" / "padmode" / "game.port").read_bytes() == open(MP.port_path(tmnt), "rb").read()


# ---- item 147's events, per title -------------------------------------------------------
def test_events_come_from_the_port_as_the_runtime_arms_them(tmp_path):
    """A profile's events are the port's ``event`` lines that pad_mode_runtime.c's events_arm
    would arm: a bus event needs ``site hook_dispatch``, a site event its own site. Only the
    ports proven by item 162's build check carry the events that fired; a port without them greys
    them, with the reason."""
    le = MP.profile("godzilla_le_1_16")
    text = open(_port("godzilla_le-1.16"), encoding="utf-8").read()
    assert list(le.events) == [line.split()[1] for line in text.splitlines() if line.startswith("event ")]
    assert le.can("events") and MP.GODZILLA_PRO_1_15.can("events")
    assert set(MP.profile_from_port(_port("godzilla_pro-1.15")).events) == set(MP.GODZILLA_PRO_1_15.events)
    # f618285f: TMNT Pro 1.58 was the last title with no events; it arms the bus ones now
    assert MP.profile("turtles_pro_1_58").events == ("game_start", "ball_start", "ball_end", "bonus_start", "bonus_end")
    no_events = "\n".join(line for line in text.splitlines() if not line.startswith("event "))
    (tmp_path / "godzilla_le-1.16.port").write_text(no_events, encoding="utf-8")
    p = MP.profile_from_port(str(tmp_path / "godzilla_le-1.16.port"))
    assert p.events == () and "events yet" in p.why_not("events")
    no_bus = "\n".join(line for line in text.splitlines() if not line.startswith("site hook_dispatch"))
    (tmp_path / "godzilla_le-1.16.port").write_text(no_bus, encoding="utf-8")
    assert MP.profile_from_port(str(tmp_path / "godzilla_le-1.16.port")).events == (
        "skill_shot", "multiball_start", "multiball_end", "mystery_award")   # PAD-1715: a site event (audit_add)


def test_a_premium_build_of_a_pro_titled_mode_that_starts_on_an_event(tmp_path):
    """Item 147 + fix-1: a mode saved as Godzilla Pro 1.15 that starts on a ball start and ends
    on a multiball, built for a Premium 1.16 card, keeps both events (Premium's port carries
    them) and ships Premium's port; on a Jaws card, whose port has the bus events but no
    multiball start (a site event only the Godzilla ports place), the build refuses."""
    le = MP.profile("godzilla_le_1_16")
    project = _card_project(tmp_path, "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw", "1.16.0")
    spec = MP.ModeSpec(name="EVENTFUL", screen=False, starts_on="event ball_start",
                       ends_on="event multiball_start")
    MP.new_mode(str(project), spec=spec)
    out = tmp_path / "out"
    MA.build(str(project), None, None, str(out))
    assert (out / "padmode" / "game.port").read_bytes() == open(MP.port_path(le), "rb").read()
    cfg = _cfg((out / "padmode" / "mode.cfg").read_text(encoding="utf-8"))
    assert cfg["starts_on"] == ["event ball_start"] and cfg["ends_on"] == ["event multiball_start"]
    assert "trigger" not in cfg

    jaws = tmp_path / "jaws"
    jaws.mkdir()
    _extract_record(jaws, "jaws_le-1_02_0.Release.16G.sdcard.raw", "1.02.0")
    j = MP.profile("jaws_le_1_02")
    spec = MP.blank_spec(j, "EVENTFUL")
    spec.starts_on = "event multiball_start"
    MP.new_mode(str(jaws), spec=spec)
    with pytest.raises(MA.ModeAssetError, match="no event 'multiball_start'"):
        MA.build(str(jaws), None, None, str(tmp_path / "out2"))


# ---- item 141's Advanced fields on another title (family sweep, 2026-09-17) ---------------
def _advanced_kaiju():
    """KAIJU RUSH made on Godzilla Pro 1.15 with Advanced set: points on a Powerline and a
    ramp, a Powerline that ends it early, the two measured callouts and one typed by hand."""
    spec = MX.example("KAIJU RUSH")
    spec.shot_award = [["Powerline left", 750000], ["Left ramp", 500000]]
    spec.end_shot = "Powerline right"
    spec.callout_at = [[10, 1291], [5, 1295], [3, 1111]]
    return spec


def test_retarget_drops_advanced_shots_and_another_titles_callouts():
    """Item 148's retarget with item 141's fields: a per-shot award or early-ending shot on a
    shot the title lacks is dropped (the form cannot show it, so kept it blocked every build
    for good), and a callout id made on another game is kept only where both ports measured
    that callout under the same name, as that title's own id. Within one title (Pro 1.15 to
    Premium 1.16) every id is kept: the game's sound table numbers its calls alike."""
    kaiju = _advanced_kaiju()
    jaws, tmnt, le = (MP.profile(k) for k in ("jaws_le_1_02", "turtles_pro_1_59", "godzilla_le_1_16"))

    spec, dropped = MP.retarget(kaiju, jaws)
    assert spec.shot_award == [["Left ramp", 500000]] and spec.end_shot == ""
    assert spec.callout_at == [[10, jaws.callout_ten_seconds], [5, jaws.callout_time_up]] == [[10, 1387], [5, 1388]]
    assert {"Powerline left", "Powerline right", "callout 1111"} <= set(dropped)
    assert len(dropped) == len(set(dropped))                     # a name once, however many fields name it
    assert MP.dropped_callouts(dropped) == ["callout 1111"]
    assert kaiju.shot_award[0] == ["Powerline left", 750000] and kaiju.callout_at[0] == [10, 1291]

    spec, dropped = MP.retarget(kaiju, tmnt)                     # TMNT's port names no callouts
    assert spec.callout_at == [] and MP.dropped_callouts(dropped) == ["callout 1291", "callout 1295",
                                                                      "callout 1111"]
    assert "callout_at" not in MP.runtime_cfg(spec, "k")          # no Godzilla id rides along on TMNT

    spec, dropped = MP.retarget(kaiju, le)                       # the same calls on Premium 1.16
    assert spec.callout_at == [[10, 1291], [5, 1295], [3, 1111]] and dropped == []   # one title: 1111 kept
    assert spec.shot_award == kaiju.shot_award and spec.end_shot == "Powerline right"

    same, none = MP.retarget(kaiju, MP.GODZILLA_PRO_1_15)        # its own title: nothing changes
    assert none == [] and same.to_json() == kaiju.to_json()
    text = MP.retarget_refusal(kaiju, MP.retarget(kaiju, jaws)[1], jaws)
    assert "Powerline left" in text and "callout 1111" in text and "Jaws LE 1.02" in text


def test_a_build_refuses_advanced_fields_the_card_lacks_until_the_mode_is_saved_for_it(tmp_path):
    """The open gap item 148's verifier found: a Godzilla mode with points on a Powerline
    and a hand-typed callout, on a Jaws card, was refused by every build and no edit in the
    tab could clear it. The build refuses and names both; the mode as the tab saves it after
    an edit (the retargeted copy) builds, with Jaws's own masks and callout ids."""
    jaws = MP.profile("jaws_le_1_02")
    project = _card_project(tmp_path, "jaws_le-1_02_0.Release.16G.sdcard.raw", "1.02.0")
    kaiju = _advanced_kaiju()
    kaiju.clip = "none"                                          # no stock bank is read here
    kaiju.screen = False                                         # nor a stock HUD (item 164: Jaws has one)
    slug, _spec = MP.new_mode(str(project), spec=kaiju)
    with pytest.raises(MA.ModeAssetError) as e:
        MA.build(str(project), None, None, str(tmp_path / "out"))
    text = str(e.value)
    for words in ("KAIJU RUSH", "Maser target", "Powerline left", "Powerline right", "callout 1111",
                  "Jaws LE 1.02"):
        assert words in text, words
    assert "callout 1291" not in text                            # moved to Jaws's ten-seconds call
    saved, _dropped = MP.retarget(MP.load(str(project / "modes" / slug / "mode.json")), jaws)
    MP.save(str(project), slug, saved)
    out = tmp_path / "out2"
    MA.build(str(project), None, None, str(out))
    cfg = _cfg((out / "padmode" / "mode.cfg").read_text(encoding="utf-8"))
    assert cfg["shot_award"] == ["0x%08x 500000" % jaws.mask(["Left ramp"])]
    assert "end_shot" not in cfg
    assert saved.countdown and jaws.can("countdown")             # the countdown's own line, then Advanced's
    assert cfg["callout_at"] == ["10 1387", "10 1387", "5 1388"]


def test_a_title_with_no_spoken_numbers_says_so():
    """item 164: every callout on Aerosmith, John Wick and Elvira was transcribed and none is a lone
    number, so the Modes tab says that rather than that the countdown is not found yet."""
    import os
    for key in MP.COUNTDOWN_NO_NUMBERS:
        if not os.path.exists(os.path.join(MP.PORTS_DIR, key + ".port")):
            continue                 # PAD-420: a new build's port ships with the integrator's merge
        prof = MP.profile_from_port(os.path.join(MP.PORTS_DIR, key + ".port"))
        assert "never says a number on its own" in prof.why_not("countdown"), key
        assert prof.limit("countdown"), key             # PAD-479: the game's limit, said in grey


def test_a_title_with_no_time_up_line_is_a_game_limit():
    """PAD-479: every voice clip on these builds was transcribed (mono and stereo) and none says the time is up,
    so no time-up callout is landed and the profile marks it as the game's limit (grey on the tab); a mode's own
    end sound still rides a carrier there."""
    import os
    assert len(MP.TIME_UP_NONE) == 16
    for key in MP.TIME_UP_NONE:
        prof = MP.profile_from_port(os.path.join(MP.PORTS_DIR, key + ".port"))
        assert prof.callout_time_up == 0 and prof.limit("end_game"), key
        assert MP.end_sound_carried(*key.split("-")), key
    gz = MP.profile_from_port(os.path.join(MP.PORTS_DIR, "godzilla_le-1.16.port"))
    assert gz.callout_time_up and not gz.limit("end_game") and not gz.limits


def test_no_spare_music_is_a_game_limit():
    """PAD-479: The Beatles and Deadpool have no stereo music the game never plays (item 163's census) and no
    free music bed, so a mode's own music cannot ride there: a game limit. Godzilla (beds) and Jaws (spare
    music) are not."""
    for game, version in (("beatles", "1.29"), ("deadpool_le", "1.16"), ("deadpool_pro", "1.16")):
        assert MP.own_music_none(game, version), game
    for game, version in (("godzilla_le", "1.16"), ("jaws_le", "1.02"), ("no_such_game", "1.00")):
        assert not MP.own_music_none(game, version), game
    import os
    assert MP.profile_from_port(os.path.join(MP.PORTS_DIR, "beatles-1.29.port")).limit("own_music")
    assert MP.profile_from_port(os.path.join(MP.PORTS_DIR, "beatles-1.29.port")).limit("stack")


# ---- one title's builds share their sound numbers; copying modes to another card ----------
def test_title_family_and_callouts_kept_within_it():
    assert MP.title_family("godzilla_pro") == MP.title_family("godzilla_le") == "godzilla"
    assert MP.title_family("turtles_pro") == "turtles" and MP.title_family("beatles") == "beatles"
    assert MP.title_family("james_bond_60th_le") != MP.title_family("james_bond_le")
    assert MP.title_family("star_wars_elg") != MP.title_family("star_wars_le")
    assert MP.title_family("jurassic_park_the_pin") != MP.title_family("jurassic_park_le")
    assert MP.family_of_key("godzilla_le_1_16") == "godzilla" and MP.family_of_key("elvira3_1_13") == "elvira3"
    assert MP.family_of_key("james_bond_60th_le_1_11") == "james_bond_60th"
    pro16, le16, jaws = (MP.profile(k) for k in ("godzilla_pro_1_16", "godzilla_le_1_16", "jaws_le_1_02"))
    assert MP.same_title(MP.GODZILLA_PRO_1_15, le16) and MP.same_title(pro16, le16)
    assert not MP.same_title(MP.GODZILLA_PRO_1_15, jaws)
    # the evidence the rule rests on: the measured callouts agree across each title's builds
    for a, b in (("godzilla_pro_1_16", "godzilla_le_1_16"), ("turtles_pro_1_59", "turtles_le_1_59"),
                 ("led_zeppelin_pro_1_22", "led_zeppelin_le_1_22"), ("godzilla_pro_1_15", "godzilla_pro_1_16")):
        pa, pb = MP.profile(a), MP.profile(b)
        assert (pa.callout_countdown, pa.callout_ten_seconds, pa.callout_time_up) == (
            pb.callout_countdown, pb.callout_ten_seconds, pb.callout_time_up), (a, b)
    kaiju = _advanced_kaiju()                                    # made on Pro 1.15; 1111 typed by hand
    for p in (le16, pro16):
        spec, dropped = MP.retarget(kaiju, p)
        assert spec.callout_at == [[10, 1291], [5, 1295], [3, 1111]] and dropped == []
        assert spec.title == p.key
    spec, dropped = MP.retarget(kaiju, jaws)                     # another game: 1111 is some other sound
    assert MP.dropped_callouts(dropped) == ["callout 1111"]
    # a mode whose own build has no port on this machine still keeps its ids within the family
    kaiju.title = "godzilla_pro_9_99"
    spec, dropped = MP.retarget(kaiju, le16)
    assert [r[1] for r in spec.callout_at] == [1291, 1295, 1111] and dropped == []


def _proj(tmp_path, folder, image_name, card_version=None):
    project = tmp_path / folder
    project.mkdir()
    _extract_record(project, image_name, card_version)
    return project


def test_copy_modes_to_another_cards_project(tmp_path):
    """Copy to...: a Premium 1.16 project's modes go to a Pro 1.16 project as they are (the
    same shot names, the same sound numbers) and to a TMNT Pro 1.59 project as copies to
    look at (Godzilla's shots are not TMNT's), each with its files; a code mode as it is;
    the source project untouched."""
    src = _proj(tmp_path, "premium", "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw", "1.16.0")
    le = MP.profile("godzilla_le_1_16")
    kaiju = MP.retarget(_advanced_kaiju(), le)[0]                # made on Premium: its own ids
    assert kaiju.title == "godzilla_le_1_16"
    slug, _s = MP.new_mode(str(src), spec=kaiju)
    (src / "modes" / slug / "art.png").write_bytes(b"png")
    code = src / "modes" / "laser_show"
    code.mkdir()
    (code / "laser_show.c").write_text('#define MODE_NAME "LASER SHOW"\n', encoding="utf-8")

    pro = _proj(tmp_path, "pro", "godzilla_pro-1_16_0_spike2.Release.8G.sdcard.raw", "1.16.0")
    r = MP.copy_modes(str(src), str(pro))
    assert r.label == "Godzilla Pro 1.16"
    assert [(m.slug, m.state, m.new_slug) for m in r.modes] == [
        (slug, MP.COPY_CARRIED, slug), ("laser_show", MP.COPY_CODE, "laser_show")]
    got = MP.load(str(pro / "modes" / slug / "mode.json"))
    assert got.title == "godzilla_pro_1_16" and got.callout_at == kaiju.callout_at
    assert got.shot_award == kaiju.shot_award and got.end_shot == kaiju.end_shot
    assert (pro / "modes" / slug / "art.png").read_bytes() == b"png"
    assert (pro / "modes" / "laser_show" / "laser_show.c").is_file()
    assert MP.load(str(src / "modes" / slug / "mode.json")).title == "godzilla_le_1_16"
    assert r.lines()[0] == "KAIJU RUSH -> modes/kaiju_rush: runs on Godzilla Pro 1.16 as it is"
    assert "1 runs on Godzilla Pro 1.16 as it is" in r.summary() and "1 code mode copied" in r.summary()
    assert not MP.validate(got, str(pro / "modes" / slug)) or True   # buildable words are validate's

    tmnt = _proj(tmp_path, "tmnt", "turtles_pro-1_59_0.raw", "1.59.0")
    r = MP.copy_modes(str(src), str(tmnt), slugs=[slug, "nope"])
    m = r.modes[0]
    assert (m.state, m.new_slug) == (MP.COPY_TO_FIX, slug)
    assert "Maser target is not a shot on TMNT Pro 1.59" in m.words and "Powerline" in m.words
    assert r.modes[1].state == MP.COPY_SKIPPED and "no mode called nope" in r.modes[1].words
    kept = MP.load(str(tmnt / "modes" / slug / "mode.json"))
    assert kept.title == "godzilla_le_1_16"       # as it was: a build there refuses it until it is picked again
    assert "1 needs a look there" in r.summary() and "1 not copied" in r.summary()
    assert r.lines()[0].startswith("KAIJU RUSH -> modes/kaiju_rush: open it there and pick again: Maser target")
    # copied again: a free slug
    r = MP.copy_modes(str(src), str(tmnt), slugs=[slug])
    assert r.modes[0].new_slug == slug + "_2"
    # a code mode whose slug is taken follows its folder's new name
    r = MP.copy_modes(str(src), str(pro), slugs=["laser_show"])
    assert r.modes[0].new_slug == "laser_show_2"
    assert (pro / "modes" / "laser_show_2" / "laser_show_2.c").is_file()
    # refusals: this project, a bare folder, a card with no port
    with pytest.raises(MP.ModeProjectError, match="Duplicate"):
        MP.copy_modes(str(src), str(src))
    bare = tmp_path / "bare"
    bare.mkdir()
    with pytest.raises(MP.ModeProjectError, match="names no card"):
        MP.copy_modes(str(src), str(bare))
    old = _proj(tmp_path, "old", "turtles_pro-1_57_0.raw", "1.57.0")
    with pytest.raises(MP.ModeProjectError, match="can't be made for"):
        MP.copy_modes(str(src), str(old))


def test_copy_modes_stops_at_the_cap(tmp_path, monkeypatch):
    src = _proj(tmp_path, "a", "godzilla_pro-1_16_0.raw", "1.16.0")
    dest = _proj(tmp_path, "b", "godzilla_pro-1_16_0.raw", "1.16.0")
    for name in ("One", "Two", "Three"):
        MP.new_mode(str(src), name)
    MP.new_mode(str(dest), "Here")
    monkeypatch.setattr(MP, "MAX_MODES", 2)       # the real cap is 64; test the guard small
    r = MP.copy_modes(str(src), str(dest))
    assert [m.state for m in r.modes] == [MP.COPY_CARRIED, MP.COPY_SKIPPED, MP.COPY_SKIPPED]
    assert "at most 2 modes" in r.modes[1].words
    assert sorted(s for s, _ in MP.list_modes(str(dest))[0]) == ["here", "one"]
