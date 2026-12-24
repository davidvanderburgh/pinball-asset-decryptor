"""PAD-2367: panel_at / title_at / value_at / timer_at, multiball_until and start_at on the pinHeck games (the shipped
runtime on Unicorn), Pinball Brothers (the runtime's own source) and Barrels of Fun / Looney Tunes (Godot, headless)."""
import importlib.util
import os
import shutil
import struct
import subprocess
import sys
import uuid

import pytest

from pinball_decryptor.plugins.pb import custom_modes as PM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLACE = ("panel_at", "title_at", "value_at", "timer_at")


def _load(name, *p):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *p))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ------------------------------------------------------------------------------------------------ pinHeck
class Heck:
    """tests/test_spooky_modes_pinheck.py's game, with the text calls kept as they are made."""

    def __init__(self):
        pytest.importorskip("unicorn")
        self.t = _load("pad2367_heck", "tests", "test_spooky_modes_pinheck.py")
        self.ph = _load("pad2367_ph", "tools", "spooky_emu", "modes", "pinheck", "pinheck.py")
        self.hook = self.ph.H.HOOKS["JET_V004"]
        self.mk = _load("pad2367_mk0", "tools", "spooky_emu", "modes", "mkspkmodes.py")

    def game(self, *modes):
        from unicorn import UC_HOOK_CODE
        from unicorn.mips_const import UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3, UC_MIPS_REG_SP
        port = self.mk.load_port("jetsons-V004")
        g = self.t._game(self.ph, port, list(modes))
        g.texts = []

        def text(uc, at, size, ud):
            sp = uc.reg_read(UC_MIPS_REG_SP)
            p = struct.unpack("<I", uc.mem_read((sp + 16) & 0x1FFFFFFF, 4))[0]
            s = bytes(uc.mem_read(p & 0x1FFFFFFF, 40)).split(b"\0")[0].decode("latin1")
            g.texts.append((uc.reg_read(UC_MIPS_REG_A3), uc.reg_read(UC_MIPS_REG_A2), s))
        for at in {self.hook["text_str"], self.hook["text_str"] & 0x1FFFFFFF}:
            g.mu.hook_add(UC_HOOK_CODE, text, begin=at, end=at)
        return g


@pytest.fixture(scope="module")
def heck():
    return Heck()


def _written(g):
    """{line: [(column, text)]} of the panel's texts, blanks left out."""
    out = {}
    for line, x, s in g.texts:
        if s.strip() and (x, s) not in out.setdefault(line, []):
            out[line].append((x, s))
    return out


def test_pinheck_start_at_waits_for_a_ball(heck):
    g = heck.game(dict(file="w.mode", start="switch_20", start_count="2", seconds="20", start_at="switch_40 switch_20"))
    heck.t._ball(g)
    g.switch(40)
    g.switch(20)
    g.switch(20)
    assert "w: start earned: waits for a ball on start_at" in g.log and "w: STARTED" not in g.log
    g.switch(40)
    assert "w: a ball on start_at: starts here, switch 40" in g.log and "w: STARTED" in g.log


def test_pinheck_start_at_is_only_for_who_earned_it_and_a_new_game_forgets_it(heck):
    mode = dict(file="w.mode", start="switch_20", seconds="20", start_at="switch_40")
    g = heck.game(mode)
    heck.t._ball(g)
    g.switch(20)
    g.set8(g.t["player"], 2)
    g.tick(5)
    g.switch(40)
    assert "w: start dropped: earned by 1, up is 2" in g.log and "w: STARTED" not in g.log
    g = heck.game(mode)
    heck.t._ball(g)
    g.switch(20)
    g.set8(g.t["ball"], 0)
    g.tick(5)
    heck.t._ball(g)
    g.switch(40)
    assert "w: STARTED" not in g.log


@pytest.mark.parametrize("until,ends", [("last_ball", False), ("one_ball", True)])
def test_pinheck_multiball_until(heck, until, ends):
    g = heck.game(dict(file="m.mode", start="switch_20", multiball="2 4", seconds="0", multiball_until=until))
    g.hold(34, True)
    heck.t._ball(g)
    g.switch(20)
    g.mu.mem_write(g.t["ball_queue"] & 0x1FFFFFFF, b"\0\0")
    g.hold(34, False)
    g.tick(5000)
    g.hold(34, True)
    g.tick(6000)
    assert ("m: ended (one ball left)" in g.log) is ends
    assert g.log.count("m: one ball left: it plays on to the last ball") == (0 if ends else 1)
    if not ends:
        g.set8(g.t["ball_active"], 0)
        g.tick(3)
        assert "m: ended (the ball ended)" in g.log


def test_pinheck_texts_stand_where_they_were_put(heck):
    base = dict(file="p.mode", title="RUSH", start="switch_20", shots="switch_10", points="1000", seconds="30")
    g = heck.game(base)
    heck.t._ball(g)
    g.switch(20)
    plain = _written(g)
    assert plain[3] == [(14, "RUSH")] and list(plain) == [3, 4]                 # as before: the two middle lines
    g = heck.game(dict(base, panel_at="0 0 50 100", title_at="0 0 100 12", value_at="0 50 100 12", timer_at="0 88 100 12"))
    heck.t._ball(g)
    g.switch(20)
    g.switch(10)
    got = _written(g)
    assert got[0] == [(6, "RUSH")]                                              # the middle of the left half
    assert any(s == "1,000" for _x, s in got[4]) and got[7][0][1] == "0:30"
    assert sorted(got) == [0, 4, 7]
    g = heck.game(dict(base, panel_at="50 75 50 25"))                           # the panel alone: its two lines move
    heck.t._ball(g)
    g.switch(20)
    got = _written(g)
    assert got[6] == [(22, "RUSH")] and sorted(got) == [6, 7] and got[7][0][1].endswith("0:30")


def test_dominos_and_rob_zombie_say_why_a_text_cannot_be_placed(tmp_path):
    mk = _load("pad2367_mk", "tools", "spooky_emu", "modes", "mkspkmodes.py")
    import json
    for name, prg in (("dominos", "V006"), ("rob_zombie", "V026")):
        with open(os.path.join(ROOT, "tools", "spooky_emu", "modes", "ports", "%s-%s.json" % (name, prg)), encoding="utf-8") as f:
            port = json.load(f)
        assert set(PLACE) <= set(mk.keys_not_here(port))
        assert not {"start_at", "multiball_until"} & set(mk.keys_not_here(port))


# ------------------------------------------------------------------------------------------------ Pinball Brothers
@pytest.mark.parametrize("label", PM.labels())
def test_pinball_brothers_cfg_carries_the_keys(label, tmp_path):
    mk, port = PM.mk(), PM.load_port(label)
    sw = port["switches"]
    (tmp_path / "title.cfg").write_text("game = %s\n" % port.get("game", port["title"]).lower())
    (tmp_path / "1_a.mode").write_text(
        "name = A\nstart = %s\nseconds = 0\nmultiball = 2 5\nmultiball_until = last_ball\nstart_at = %s %s\n"
        "panel_at = 5 10 40 20\ntitle_at = 0 0 100 40\nvalue_at = 0 40 50 60\ntimer_at = 50 40 50 60\n" % tuple(sw[:3]))
    (tmp_path / "2_b.mode").write_text("name = B\nstart = %s\nmultiball = 2 5\nmultiball_until = one_ball\n" % sw[3])
    modes, problems = mk.check(str(tmp_path), port)
    assert problems == []
    a, b = [c.splitlines() for c in mk.cfg_text(modes, port).split("\nmode\n")[1:3]]
    i = port["switch_ids"]
    for want in ("panel_at 5 10 40 20", "title_at 0 0 100 40", "value_at 0 40 50 60", "timer_at 50 40 50 60",
                 "multiball_last 1", "start_at %s %s" % (i[sw[1]], i[sw[2]])):
        assert want in a, want
    assert not [ln for ln in b if ln.split()[0] in PLACE + ("multiball_last", "start_at")]


PB_C = r'''
#include "padvm_pbio.c"
static uint8_t balls = 1, one, zero;
static int player = 1;
static void setup(const char *more)
{
    pm_mode_t *m = &PM.m[0];
    memset(m, 0, sizeof *m);
    snprintf(m->title, sizeof m->title, "T");
    m->inside = -1; m->start[0] = 7; m->nstart = 1; m->start_count = 2; m->coil[0] = m->coil[1] = m->coil[2] = -1;
    for (int i = 0; i < 4; i++) m->snd[i] = -1;
    m->hold_coil = -1;
    if (*more) { m->start_at[0] = 9; m->nstart_at = 1; }
}
int main(void)
{
    role = 1;
    PM.n = 1;
    PM.player_up = (void *)&player; PM.live_balls = &balls;
    setup("");
    pm_earned(0, 1, "plain"); fprintf(stderr, "on %d\n", PM.m[0].on);
    setup("at");
    pm_earned(0, 1, "switch 7"); fprintf(stderr, "on %d\n", PM.m[0].on);
    pm_ball_at(8, 1); fprintf(stderr, "on %d\n", PM.m[0].on);
    pm_ball_at(9, 1); fprintf(stderr, "on %d pend %d\n", PM.m[0].on, PM.m[0].pend);
    setup("at");
    pm_earned(0, 1, "switch 7");
    pm_ball_at(9, 2); fprintf(stderr, "on %d pend %d\n", PM.m[0].on, PM.m[0].pend);
    return 0;
}
'''


def test_pinball_brothers_start_at(tmp_path):
    if not sys.platform.startswith("linux") or not shutil.which("gcc"):
        pytest.skip("needs gcc on Linux")
    (tmp_path / "t.c").write_text(PB_C, encoding="utf-8")
    exe = str(tmp_path / "t")
    got = subprocess.run(["gcc", "-std=gnu11", "-O1", "-w", "-I", os.path.join(ROOT, "tools", "padvm"),
                          "-I", os.path.join(ROOT, "pinball_decryptor", "core", "video_mode", "engine"), "-o", exe,
                          str(tmp_path / "t.c"), "-Wl,--unresolved-symbols=ignore-all", "-lpthread", "-ldl", "-lm"],
                         capture_output=True, text=True, timeout=120)
    assert got.returncode == 0, got.stderr[-2000:]
    ran = subprocess.run([exe], capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0, ran.stderr
    said = [s.split("modes: ", 1)[-1] for s in ran.stderr.splitlines()]
    assert [s for s in said if s.startswith("on ")] == ["on 1", "on 0", "on 0", "on 1 pend 0", "on 0 pend 0"]
    assert "T: start (switch 7) waits for a ball on its start_at switch" in said
    assert "T: a ball on switch 9 - it starts here" in said
    assert "T: start (switch 7) dropped: player 1 earned it, player 2 is up" in said


# ------------------------------------------------------------------------------------------------ Godot
DRIVER = """
    extends Node
    var P = null
    class Trough:
        var num_balls_in_play := 1
    func tap(n):
        Warden.sw_active.emit(n)
        Warden.sw_inactive.emit(n)
    func ball(player):
        Game.current_player_index = player
        Game.ball += 1
        Game.ball_started.emit(false)
    func mode(n):
        for m in P.all:
            if m["name"] == n:
                return m
    func at(m, back):
        m["mb_at"] -= back
        m["one_since"] -= back if m["one_since"] > 0.0 else 0.0
        P._balls_tick(m, Time.get_ticks_msec() / 1000.0)
    func _ready():
        P = get_node("/root/PadModes")
        get_tree().root.size = Vector2i(1280, 720)
        Game.current_player = Game.new_player()
        Game.players = [Game.current_player, Game.new_player()]
        Game.gameplay_active = true
        Game.game_started.emit()
        ball(0)
        tap(18)
        print("STORY earned, running %s" % mode("Wait")["running"])
        tap(18)
        tap(22)
        print("STORY at the hole, running %s" % mode("Wait")["running"])
        P._stop(mode("Wait"), "the test")
        tap(18)
        ball(1)
        tap(22)
        print("STORY player 2, running %s" % mode("Wait")["running"])
        P._panel_box(mode("Wait")["cfg"])
        P.labels["title"].text = "A LONG TITLE THAT HAS TO SHRINK TO STAY IN ITS OWN BOX"
        P._fit(P.labels["title"])
        var v := get_viewport().get_visible_rect().size
        print("STORY box %s %s title %s %s" % [(P.box.position / v * 100).round(), (P.box.size / v * 100).round(),
            (P.labels["title"].position / P.box.size * 100).round(), (P.labels["title"].size / P.box.size * 100).round()])
        get_tree().quit()
"""


def test_godot_waits_for_the_ball_and_places_the_panel(tmp_path):
    g2 = _load("pad2367_g", "tests", "test_pad2130_spooky_godot.py")
    godot = g2._godot()
    if godot is None:
        pytest.skip("no Godot 4 here")
    g2.DRIVER = DRIVER
    g2.TITLE = ""
    g2.MODES = {"1_wait.mode": "name = Wait\nstart = spinner\nseconds = 30\nstart_at = inlane_left\n"
                               "panel_at = 5 60 40 20\ntitle_at = 10 0 80 50\n"}
    user = "pad2130_t_%s" % uuid.uuid4().hex[:10]
    root = str(tmp_path / "p")
    g2._project(root, user)
    text = "\n".join(g2._story(godot, root, "first"))
    assert "STORY earned, running false" in text and "waits for a ball on inlane_left" in text
    assert "a ball on inlane_left - it starts here" in text and "STORY at the hole, running true" in text
    assert "dropped: player 1 earned it, player 2 is up" in text and "STORY player 2, running false" in text
    assert "STORY box (5.0, 60.0) (40.0, 20.0) title (10.0, 0.0) (80.0, 50.0)" in text
