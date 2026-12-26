"""PAD-2379: every current Spike 3 title's port lists the game's own modes, and what each needs to start."""
import glob
import os
import pathlib
import re

import pytest

from pinball_decryptor.plugins.stern import spike3_c_modes as M

SDK = os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk")
PORTS = sorted(glob.glob(os.path.join(SDK, "ports", "spike3", "*.port")))
PLAIN_C = ("ac_dc_remastered", "star_wars_elg", "walking_dead_remastered")
RUNTIME = os.path.join(SDK, "pad_mode_runtime.c")


def _rows(path):
    with open(path, encoding="utf-8") as f:
        return [ln.split() for ln in f if ln.strip() and not ln.startswith("#")]


@pytest.mark.parametrize("path", PORTS, ids=lambda p: os.path.basename(p)[:-5])
def test_every_port_lists_its_modes(path):
    rows = _rows(path)
    plain = os.path.basename(path).startswith(PLAIN_C)
    assert len([r for r in rows if r[0] == "rule"]) >= 7 or plain
    keys = {r[1] for r in rows if len(r) > 1}
    numbers = sorted(int(k.rsplit("_", 1)[1]) for k in keys if re.match(r"gmode_name_\d+$", k))
    assert bool(numbers) == plain
    assert numbers == list(range(1, len(numbers) + 1))
    for n in numbers:                       # each has a start the runtime can check and a way to tell it runs
        assert "gmode_start_%d" % n in keys
        assert any("gmode_%s_%d" % (k, n) in keys for k in ("flag", "proc", "on", "is")), n


def test_acdc_multiballs_carry_their_count():
    path = [p for p in PORTS if "ac_dc" in p][0]
    rows = {r[1]: r[2:] for r in _rows(path) if len(r) > 2}
    left = {" ".join(rows["gmode_name_" + k.rsplit("_", 1)[1]]) for k in rows if k.startswith("gmode_left_")}
    assert left == {"Album Multiball", "Jam Multiball", "Tour Multiball"}


def test_runtime_clears_the_count():
    with open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8") as f:
        src = f.read()
    body = src[src.index("static int gmode_start("):]
    body = body[:body.index("\n}")]
    assert body.index('gmode_at("left", n, 0)') < body.index("(o ? o : arg")
    # a start that only adds a hit: filled up before the call, the player's own hits put back after it
    assert body.index('gmode_at("count", n, 0)') < body.index("(o ? o : arg") < body.index("(unsigned char)was")


def test_star_wars_counted_multiballs_and_no_crossbow():
    rows = {r[1]: r[2:] for r in _rows([p for p in PORTS if "star_wars_elg" in p][0]) if len(r) > 2}
    counted = {" ".join(rows["gmode_name_" + k.rsplit("_", 1)[1]]): rows["gmode_count_bytes_" + k.rsplit("_", 1)[1]][0]
               for k in rows if re.match(r"gmode_count_\d+$", k)}
    assert counted == {"Main Multiball": "1", "Tie Fighter Multiball": "2"}
    for path in PORTS:                      # it fires what the player has earned, and is no mode to practise
        assert not any("Crossbow" in w for r in _rows(path) if len(r) > 1 and r[1].startswith("gmode_name_") for w in r), path


def test_terminus_is_called_with_tables_not_a_number():
    """A number in x0 is an address Terminus cannot read: the game stopped (emulator, 0.95)."""
    for path in PORTS:
        rows = {r[1]: r[2:] for r in _rows(path) if len(r) > 2}
        n = [k.rsplit("_", 1)[1] for k, v in rows.items() if k.startswith("gmode_name_") and v == ["Terminus"]]
        assert bool(n) == ("walking_dead" in path), path
        for i in n:
            assert rows["gmode_tables_" + i] == ["250000"] and "gmode_arg_" + i not in rows


@pytest.mark.parametrize("use,tables", [(0xA9400E62, True), (0xF90017F3, False)])      # ldp x2, x3, [x19] / str x19
def test_a_table_is_told_from_a_number(use, tables):
    assert M._takes_tables(_gated([0xA9BD53F3, 0xAA0003F3, use, 0xD65F03C0]), 0x10000) is tables


def test_the_pick_is_drawn_where_the_ball_line_is_not_shown():
    c = open(RUNTIME, encoding="utf-8").read()
    say = c[c.index("static void msel_pick_say(void)\n{"):]
    assert "msel_pick_draw(w);" in say[:say.index("\n}\n")]
    close = c[c.index("static void msel_pick_close("):]
    assert "msel_pick_draw(0);" in close[:close.index("prc_begin(")]


COUNTED = [0xF81F0FFE,                      # str  x30, [sp, #-16]!
           0xB0000013,                      # adrp x19, the next page
           0x91048273,                      # add  x19, x19, #0x120
           0x94000400,                      # bl   the player up (x19 outlives it)
           0x51000400,                      # sub  w0, w0, #1
           0x8B20C660,                      # add  x0, x19, w0, sxtw #1
           0x79408001,                      # ldrh w1, [x0, #0x40]
           0x11000421,                      # add  w1, w1, #1
           0x79008001,                      # strh w1, [x0, #0x40]
           0x79408017,                      # ldrh w23, [x0, #0x40]
           0x6B0002FF,                      # cmp  w23, w0
           0x5400008B]                      # b.lt out


def test_a_start_that_counts_hits_is_read():
    assert M._count(_gated(COUNTED), 0x10000) == (0x11000 + 0x120 + 0x40, 2)


@pytest.mark.parametrize("at,word", [(7, 0x11000821), (8, 0x79008401), (10, 0xD503201F), (11, 0xD503201F)])
def test_a_plain_tally_is_no_count(at, word):
    gate = list(COUNTED)
    gate[at] = word                         # adds 2, stores elsewhere, compares nothing, decides nothing
    assert M._count(_gated(gate), 0x10000) is None


class _Prog:
    """A program of just the words given, functions at the given places."""

    def __init__(self, words, starts):
        self.words, self.starts = words, sorted(starts)

    def word(self, va):
        return self.words.get(va)

    def next_start(self, va):
        return min([s for s in self.starts if s > va] or [va + 0x100])


GATE = [0xF81F0FFE,                         # str  x30, [sp, #-16]!
        0x94000400,                         # bl   the player up
        0x12001C00,                         # and  w0, w0, #0xff
        0xB0000001,                         # adrp x1, the next page
        0x91156021,                         # add  x1, x1, #0x558
        0x51000400,                         # sub  w0, w0, #1
        0x8B20C020,                         # add  x0, x1, w0, sxtw
        0x39402000,                         # ldrb w0, [x0, #8]
        0x34000080,                         # cbz  w0, on
        0x52800000]                         # mov  w0, #0


def _gated(gate):
    words = {0x10000 + 4 * i: w for i, w in enumerate(gate)}
    words[0x10100] = 0x97FFFFC0             # the start: bl 0x10000
    return _Prog(words, (0x10000, 0x10100))


def test_the_count_is_read_from_the_gate():
    assert M._left(_gated(GATE), 0x10100) == 0x11000 + 0x558 + 8


@pytest.mark.parametrize("at,word", [(7, 0x39002000), (8, 0x35000080), (9, 0x52800020), (5, 0x51000800)])
def test_another_shape_is_no_count(at, word):
    gate = list(GATE)
    gate[at] = word                         # a store, cbnz, an answer of 1, another subtraction
    assert M._left(_gated(gate), 0x10100) is None


def test_port_lines():
    mode = dict(key="ALBUM_MULTIBALL", name="Album Multiball", start=0x1000, proc=52, left=0x2008)
    out = M.port_lines([mode], lambda va: va)
    assert "site  gmode_start_1  0x00001000 0x00001000 0x00001004" in out
    assert "value gmode_proc_1  52" in out and "data  gmode_left_1  0x00002008" in out
    assert out[0] == M.BEGIN and out[-1] == M.END


def test_star_wars_eight_vader_modes_are_told_apart():
    """All eight are built on one constructor, then each stores its own vtable: eight modes, not one eight times."""
    ports = [p for p in PORTS if os.path.basename(p).startswith("star_wars_2025_")]
    assert len(ports) == 4
    for port in ports:
        with open(port, encoding="utf-8") as f:
            rows = [ln.strip().split(None, 3) for ln in f if ln.startswith("rule ")]
        vader = {r[3]: r[2] for r in rows if r[3].startswith("Vader ")}
        assert {"Vader Bounty Hunters", "Vader Lack Of Faith", "Vader Death Star II Plans"} <= set(vader), port
        assert len(set(vader.values())) == len(vader), port


def test_the_class_put_in_after_the_constructor_call_wins():
    from pinball_decryptor.plugins.stern import spike3_rules as R

    class Prog:
        ptrs = {0x20F08: 0x5000}

        def __init__(self, words):
            self.words = words

        def word(self, va):
            return self.words.get(va)
    # bl; adrp x3, +0x10000; ldr x3, [x3, #0xf08]; the next bl
    prog = Prog({0x10000: 0x94000010, 0x10004: 0x90000083, 0x10008: 0xF9478463, 0x1000C: 0x94000010})
    assert R._installed(prog, {0x5010: "cmode_mine"}, 0x10000) == "cmode_mine"
    prog.words[0x10004] = 0x94000010                      # the next call first: nothing was put in
    assert R._installed(prog, {0x5010: "cmode_mine"}, 0x10000) is None


def test_a_start_that_shows_a_moment_later_is_waited_for():
    with open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8") as f:
        src = f.read()
    body = src[src.index("static void on_startm_tick("):]
    body = body[:body.index("\n}\n")]
    assert "startm.pending = startm.called = 1;" in body and "STARTM_SEEN_MS" in body


def test_a_plain_c_port_names_the_shooter_lane_so_the_launch_starts_the_pick():
    """Star Wars ELG keeps its "ball in the plunger" flag up past the launch (emulator, run pelg3: the pick stayed on
    the screen and no mode started), so the port names the lane's own switch."""
    want = {"star_wars_elg-1.10": 53, "walking_dead_remastered_le-0.92": 34, "walking_dead_remastered_le-0.95": 34,
            "ac_dc_remastered-0.87": 36}
    got = {}
    for p in map(pathlib.Path, PORTS):
        text = p.read_text(encoding="utf-8")
        if "gmode_name_1 " in text:
            rows = re.findall(r"(?m)^value shooter_lane_switch\s+(\d+)", text)
            assert len(rows) == 1, p.name
            got[p.stem] = int(rows[0])
    assert got == want


def test_the_port_maker_takes_the_lane_and_not_the_upper_lane():
    import sys
    sys.path.insert(0, os.path.join(SDK, "..", "..", "..", "spike3_emu"))
    import s3port
    assert s3port.lane_switch({"UPPER SHOOTER LANE": 35, "SHOOTER LANE": 34}) == 34
    assert s3port.lane_switch({"SHOOTER LANE OPTO": 53}) == 53
    assert s3port.lane_switch({"UPPER SHOOTER LANE": 35}) is None
    assert s3port.GAME_VALUE.match("shooter_lane_switch")          # never carried over from the game ported from


def test_a_lane_switch_that_cannot_be_read_falls_back_to_the_games_own_flags():
    """Walking Dead has no switch-name table: read as "no ball in the lane", its practice pick never opened."""
    src = pathlib.Path(__file__).parent.parent.joinpath("tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c").read_text(encoding="utf-8")
    body = src.split("static int msel_lane(void)\n{", 1)[1].split("\n}", 1)[0]
    assert "edge64_rec[sw]) return edge64_held((unsigned)sw) > 0" in body
    assert "(level = sw_level(sw)) >= 0) return level" in body
    assert body.rstrip().endswith("return pm_ball_in_shooter_lane();")


def test_every_known_title_has_a_port():
    """PAD-2530: practice and sounds on shots reach every Spike 3 title the app knows, not a list of names."""
    from pinball_decryptor.plugins.stern.spike3_games import SPIKE3_DB
    ported = {os.path.basename(p).rsplit("-", 1)[0] for p in PORTS}
    assert set(SPIKE3_DB) == ported


@pytest.mark.parametrize("path", PORTS, ids=lambda p: os.path.basename(p)[:-5])
def test_every_port_passes_both_gates(path, monkeypatch):
    """PAD-2530: the app offers practice mode and sounds on shots on each build."""
    from pinball_decryptor.plugins.stern import clip_variants, mode_project, mode_write, sound_modes, spike3_menu
    prof = next(p for p in mode_project.profiles().values()
                if os.path.normcase(os.path.abspath(mode_project.port_path(p)))
                == os.path.normcase(os.path.abspath(path)))
    monkeypatch.setattr(clip_variants, "project_title", lambda project, probe=False: prof)
    monkeypatch.setattr(mode_write, "find_port", lambda p, raw: path)
    assert spike3_menu.practice_refusal("project", b"") == ""
    assert sound_modes.shot_refusal(prof) == ""
    assert sound_modes.game_modes(prof)


def test_a_picked_mode_the_player_has_not_lit_can_start():
    """PAD-2530: START asks the mode "may I start now?" first and gives up silently on a no (twelve of Star Wars
    2025's modes). Every title whose modes start that way names the question, asked before the running one."""
    seen = 0
    for path in PORTS:
        with open(path, encoding="utf-8") as f:
            v = dict(re.findall(r"(?m)^value stock_slot_(start|can|running)\s+(\d+)", f.read()))
        if not v:
            continue                                               # a plain-C title: a start function of its own
        seen += 1
        assert int(v["can"]) == int(v["start"]) - 1 and v["running"] not in (v["can"], v["start"]), path
    assert seen == 13


def test_the_answer_is_given_for_that_one_start_only():
    src = pathlib.Path(SDK, "pad_mode_runtime.c").read_text(encoding="utf-8")
    body = src.split("static int s3rule_start(", 1)[1].split("\n}", 1)[0]
    asked, way = body.index("can)(obj)"), body.index("if (*wiz64_way())")
    swap, back = body.index("&s3can_vt[2]"), body.index("(unsigned long)obj = vt;")
    assert asked < way < swap < body.index("f)(obj)", swap) < back        # another mode in the way: no still stands


def test_the_question_is_read_from_the_program():
    """With PAD_S3_PROGRAMS: the reader finds the same three slots every port names."""
    from pinball_decryptor.plugins.stern import spike3_rules
    progs = sorted(glob.glob(os.path.join(os.environ.get("PAD_S3_PROGRAMS", "") or "none", "*.game")))
    pairs = [(g, p) for g in progs for p in PORTS if os.path.basename(p)[:-5] == os.path.basename(g)[:-5]]
    if not pairs:
        pytest.skip("no Spike 3 program (PAD_S3_PROGRAMS)")
    for game, port in pairs:
        with open(game, "rb") as f:
            found = spike3_rules.read(f.read())
        if found is None:
            continue
        with open(port, encoding="utf-8") as f:
            rows = re.findall(r"(?m)^value stock_slot_(?:start|can|running) .*$", f.read())
        assert rows == spike3_rules.slot_lines(found), port


def test_only_the_games_numbered_modes_are_offered():
    """PAD-2530: Transformers' port listed two base classes (mode number 0) the game never builds, so a practice
    pick of "Mission" did nothing."""
    from pinball_decryptor.plugins.stern import game_mode_start as G
    seen = 0
    for port in [p for p in PORTS if "transformers_mtmte_le-" in p]:
        names = {row["label"] for row in G.modes_for_port(port)}
        assert "Transformers Multiball" in names and "Mission Microbots" in names
        assert not names & {"Transformers", "Mission"}, port.name
        seen += 1
    assert seen
