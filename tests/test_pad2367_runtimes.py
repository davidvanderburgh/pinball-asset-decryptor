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
    pm_earned(0, 1, "plain", 0); fprintf(stderr, "on %d\n", PM.m[0].on);
    setup("at");
    pm_earned(0, 1, "switch 7", 0); fprintf(stderr, "on %d\n", PM.m[0].on);
    pm_ball_at(8, 1); fprintf(stderr, "on %d\n", PM.m[0].on);
    pm_ball_at(9, 1); fprintf(stderr, "on %d pend %d\n", PM.m[0].on, PM.m[0].pend);
    setup("at");
    pm_earned(0, 1, "switch 7", 0);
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


WIZ_GD = """
    extends Node
    var P = null
    var a := RefCounted.new()
    var b := RefCounted.new()
    func ball(player):
        Game.current_player_index = player
        Game.ball += 1
        Game.ball_started.emit(false)
        look([])
    func look(now):
        Modes.modes = now
        P.rules_at = 0.0
        P._rules()
        P.wz_draw()
    func told(s):
        var m = P.all[0]
        print("STORY %s: running %s got %d board %d" % [s, m["running"], P.b_all_played(m), P.wz_nodes.size()])
    func _ready():
        P = get_node("/root/PadModes")
        get_tree().root.size = Vector2i(1280, 720)
        Modes.all_modes = {"Mode A": a, "b": b}
        Game.current_player = Game.new_player()
        Game.players = [Game.current_player, Game.new_player()]
        Game.gameplay_active = true
        Game.game_started.emit()
        ball(0)
        told("none")
        look([a])
        told("a runs")
        look([])
        told("a over")
        ball(1)
        told("player 2")
        ball(0)
        told("player 1 again")
        look([b])
        told("both")
        P._stop(P.all[0], "the test")
        print("STORY speed %d loud %d none %d" % [P.b_setting(P.all[0], "speed"), P.b_setting(P.all[0], "loud"),
            P.b_setting(P.all[0], "x")])
        var row = P.set_rows()[1]
        P.page_put(row, 2)
        P.page_row = P.page_rows().find(P.set_rows()[1])
        P.page_draw()
        print("STORY page %s [%s]" % [P.labels["title"].text, P.labels["value"].text])
        P.page_row = P.page_rows().find(P.set_rows()[0])
        P.page_draw()
        print("STORY help <%s>" % P.lines_label.text)
        print("STORY saved %s" % P.save_levels().begins_with("saved"))
        P.set_load({"setting": "speed | Speed | 5-15 by 5 | 10 | How fast"})
        print("STORY loud %d page ready %s" % [P.b_setting(P.all[0], "loud"), P.page_ready])
        get_tree().quit()
"""


def test_godot_start_all_and_settings(tmp_path):
    g2 = _load("pad2367_g3", "tests", "test_pad2130_spooky_godot.py")
    godot = g2._godot()
    if godot is None:
        pytest.skip("no Godot 4 here")
    g2.DRIVER = WIZ_GD
    g2.TITLE = "setting = speed | Speed | 5-15 by 5 | 10 | How fast\n"
    g2.MODES = {"1_a.mode": "name = Wiz\nstart_all = Mode A, b\nseconds = 30\nprogress = mode_a lit.png off.png 0 0 50 50\n"
                            "progress = b lit.png\nprogress_picture = off.png\nsetting = loud | Loud | Off, Low, High | |\n"}
    root = str(tmp_path / "p")
    g2._project(root, "pad2130_t_%s" % uuid.uuid4().hex[:10])
    where = next(d for d, _s, files in os.walk(root) if "1_a.mode" in files)
    for n in ("lit.png", "off.png"):
        shutil.copy(_png(tmp_path), os.path.join(where, n))
    text = "\n".join(g2._story(godot, root, "first"))
    for want in ("none: running false got 0 board 0", "a runs: running false got 1 board 0", "a over: running false got 1 board 2",
                 "player 2: running false got 0 board 0", "player 1 again: running false got 1 board 2",
                 "both: running true got 0 board 0", "speed 10 loud 0 none 0",
                 "page LOUD  (2 of 2) [High]", "HOW FAST", "Wiz: player 1 played mode_a", "saved true", "loud 2 page ready true"):
        assert want in text, (want, text[-3500:])


# ------------------------------------------------------------------------ start_all, its progress board, setting rows
WIZ_PB = r'''
#include "padvm_pbio.c"
static int player = 1;
static void told(const char *s)
{
    fprintf(stderr, "%s: on %d due %d got %x board %d mask %x\n", s, PM.m[0].on, PM.m[0].all_due, PM.m[0].all_got[0],
            (int)PM.sh->board, (unsigned)PM.sh->board_got);
}
int main(int argc, char **argv)
{
    role = 1;
    PM.player_up = (void *)&player;
    PM.sh = calloc(1, sizeof *PM.sh);
    PM.n = 2;
    for (int k = 0; k < 2; k++) {
        pm_mode_t *m = &PM.m[k];
        snprintf(m->title, sizeof m->title, k ? "OTHER" : "WIZ");
        m->inside = -1; m->coil[0] = m->coil[1] = m->coil[2] = m->hold_coil = -1;
        for (int i = 0; i < 4; i++) m->snd[i] = -1;
    }
    PM.ngm = 3;
    PM.m[0].all[0] = 0; PM.m[0].all[1] = 2; PM.m[0].nall = 2; PM.m[0].all_need = 2;
    pw_cfg(&PM.m[0], "0 0 0 100 100 lit.png off.png", 0);
    pw_cfg(&PM.m[0], "1 5 5 20 20 two.png -", 0);
    pw_ball(1); pw_tick(1, 1); told("none");
    pw_began(1, 1); told("not in the list");
    PM.gm[0].was = 1; pw_began(0, 1); pw_tick(1, 1); told("one runs");
    PM.gm[0].was = 0; pw_over(0, 1); pw_tick(1, 1); told("one over");
    pw_ball(2); told("player 2"); 
    pw_ball(1); pw_tick(1, 1); told("player 1 again");
    PM.m[1].on = 1; pw_began(2, 1); pw_tick(1, 1); told("two, ours runs");
    PM.m[1].on = 0; pw_tick(1, 1); told("ours over");
    ms_cfg("title.speed|1|1|5,10,15|Speed|How fast it goes");
    ms_cfg("1_a.loud|0|0|Off,Low,High|Loud|");
    PM.m[0].set[0].row = 0; strcpy(PM.m[0].set[0].key, "speed");
    PM.m[0].set[1].row = 1; strcpy(PM.m[0].set[1].key, "loud"); PM.m[0].nset = 2;
    fprintf(stderr, "speed %d loud %d\n", ms_value(&PM.m[0], "speed"), ms_value(&PM.m[0], "loud"));
    ms_load("set.1_a.loud = 2\n"); ms_load("set.title.speed = 9\n");
    fprintf(stderr, "speed %d loud %d none %d\n", ms_value(&PM.m[0], "speed"), ms_value(&PM.m[0], "loud"), ms_value(&PM.m[0], "x"));
    PL.row = pl_rows() - 2; pl_show();
    fprintf(stderr, "page %s [%s] %d of %d help <%s> <%s>\n", PM.sh->menu.title, PM.sh->menu.item[PM.sh->menu.sel],
            PM.sh->menu.sel, PM.sh->menu.n, PM.sh->menu_help, PM.sh->menu_hint);
    snprintf(PL.path, sizeof PL.path, "%s", argv[1]);
    pl_save();
    pb_t b = {0};
    PM.m[0].b = &b; PM.m[0].all_got[0] = 3;
    pb_cfg(&PM.m[0], "bset", "'loud 'speed");
    pb_cfg(&PM.m[0], "bs", "start logn st 1 'a");
    pb_x x = {0, &b, 0, b.ncode, 0};
    b.code[0] = PBW_ST; b.code[1] = 0; b.code[2] = PBW_AP; x.end = 3;
    fprintf(stderr, "st %d", (int)pb_val(&x)); fprintf(stderr, " ap %d\n", (int)pb_val(&x));
    return 0;
}
'''


def _c(tmp_path, src, *args):
    if not sys.platform.startswith("linux") or not shutil.which("gcc"):
        pytest.skip("needs gcc on Linux")
    (tmp_path / "w.c").write_text(src, encoding="utf-8")
    got = subprocess.run(["gcc", "-std=gnu11", "-O1", "-w", "-I", os.path.join(ROOT, "tools", "padvm"),
                          "-I", os.path.join(ROOT, "pinball_decryptor", "core", "video_mode", "engine"), "-o",
                          str(tmp_path / "w"), str(tmp_path / "w.c"), "-Wl,--unresolved-symbols=ignore-all", "-lpthread",
                          "-ldl", "-lm"], capture_output=True, text=True, timeout=120)
    assert got.returncode == 0, got.stderr[-2000:]
    ran = subprocess.run([str(tmp_path / "w")] + list(args), capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0, ran.stderr
    return ran.stderr


def test_pinball_brothers_start_all_and_settings(tmp_path):
    out = _c(tmp_path, WIZ_PB, str(tmp_path / "set.cfg"))
    for want in ("none: on 0 due 0 got 0 board 0", "not in the list: on 0 due 0 got 0", "one runs: on 0 due 0 got 1 board 0",
                 "one over: on 0 due 0 got 1 board 1 mask 1", "player 2: on 0", "player 1 again: on 0 due 0 got 1 board 1",
                 "two, ours runs: on 0 due 1 got 3 board 0", "ours over: on 1 due 0 got 0 board 0",
                 "speed 10 loud 0", "speed 10 loud 2 none 0", "page Speed [10] 1 of 3 help <How fast it goes>",
                 "st 2 ap 2", "WIZ started (2 of its 2 start_all modes played)"):
        assert want in out, (want, out)
    saved = (tmp_path / "set.cfg").read_text()
    assert "set.title.speed = 1\n" in saved and "set.1_a.loud = 2\n" in saved


def _mode(tmp_path, *lines, **files):
    (tmp_path / "1_a.mode").write_text("\n".join(lines) + "\n")
    for n in ("lit.png", "off.png", "back.png"):
        shutil.copy(os.path.join(ROOT, "pinball_decryptor", "gui", "assets", "icon.png")
                    if os.path.isfile(os.path.join(ROOT, "pinball_decryptor", "gui", "assets", "icon.png"))
                    else _png(tmp_path), str(tmp_path / n))


def _png(tmp_path):
    import zlib
    p = tmp_path / "_p.png"
    raw = b"".join(b"\0" + b"\xff\0\0" * 4 for _ in range(4))
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    p.write_bytes(b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0))
                  + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b""))
    return str(p)


@pytest.mark.parametrize("label", PM.labels())
def test_pinball_brothers_cfg_carries_start_all_and_settings(label, tmp_path):
    mk, port = PM.mk(), PM.load_port(label)
    one, two, three = sorted(port["game_modes"])[:3]
    (tmp_path / "title.cfg").write_text("game = %s\nsetting = speed | Speed | 5-15 by 5 | 10 | How fast\n"
                                        "setting = tone | Tone | Low, High\n" % port.get("game", port["title"]).lower())
    _mode(tmp_path, "name = A", "start_all = %s, %s %s" % (one, two, three), "start_all_count = 2",
          "progress = %s lit.png off.png 0 0 50 50" % one, "progress = %s lit.png" % two, "progress_picture = back.png",
          "progress_at = 10 10 80 80", "progress_seconds = 7", "setting = loud | Loud | Off, On | On |")
    modes, problems = mk.check(str(tmp_path), port)
    assert problems == []
    cfg = mk.cfg_text(modes, port, title=mk.read_title(str(tmp_path)))
    gm, pic = port["game_mode_addr"], mk.media_name
    kind = lambda n: "t" if gm[n][0] == "timed" else "m"
    for want in ["all %s %s %s" % (kind(n), gm[n][1], n) for n in (one, two, three)] + [
            "all_need 2", "board_pic 10 10 80 80 " + pic("back.png"), "board 0 0 0 50 50 %s %s" % (pic("lit.png"), pic("off.png")),
            "board 1 10 10 80 80 %s -" % pic("lit.png"), "board_ms 7000", "setrow title.speed|1|1|5,10,15|Speed|How fast",
            "setrow title.tone|0|0|Low,High|Tone|", "setrow 1_a.loud|1|0|Off,On|Loud|", "myset 0 speed", "myset 2 loud"]:
        assert want in cfg.splitlines(), (want, cfg)
    assert "pbuttons" in cfg
    assert {"lit.png", "off.png", "back.png"} <= {os.path.basename(f if isinstance(f, str) else f[-1])
                                                  for f in mk.media_files(modes)}
    _mode(tmp_path, "name = A", "start_all = %s nosuch" % one)
    assert any("nosuch" in p for p in mk.check(str(tmp_path), port)[1])


def test_the_check_says_what_a_wizard_mode_lacks(tmp_path):
    mk = _load("pad2367_mk", "tools", "spooky_emu", "modes", "mkspkmodes.py")
    port = mk.load_port("rick_and_morty-2022.09.02")
    a, b = "MeeseeksBox", "AdventureRoy"

    def said(*lines):
        _mode(tmp_path, "name = A", *lines)
        return [p for p in mk.check_modes(str(tmp_path), port)[1]]
    assert said("start_all = %s %s" % (a, b), "progress = %s lit.png off.png" % a, "setting = k | L | 1-3 | 2 | H") == []
    for lines, want in (
            (("start_all = %s" % a, "start_all_count = 2"), "start_all_count 2 is more than the 1"),
            (("start = scoop", "start_all_count = 2"), "start_all_count without a start_all line"),
            (("start_all = %s" % a, "progress = %s lit.png" % b), "not one of its start_all modes"),
            (("start_all = %s" % a, "progress = %s gone.png" % a), "there is no picture gone.png"),
            (("start_all = %s" % a, "progress_seconds = 5"), "need a progress line"),
            (("start_all = %s" % a, "setting = k | L | A, B", "setting = k | M | A, B"), "two setting lines have the key k"),
            (("start_all = Nope",), "not a game mode of"),
            (("start_all = %s" % a, "progress = %s" % a), "must be <game mode> <picture>"),
            (("title = X",), "or start_all")):
        got = said(*lines)
        assert any(want in p for p in got), (want, got)


@pytest.mark.parametrize("label,keys,why", [
    ("evil_dead", ("start_all", "progress"), "one list for the whole game"),
    ("alice", ("progress", "progress_at"), "only put text on the screen"),
    ("dominos", ("start_all", "progress", "setting"), None),
    ("jetsons", ("start_all", "setting"), None)])
def test_titles_that_cannot_say_why(label, keys, why):
    mk = _load("pad2367_mk", "tools", "spooky_emu", "modes", "mkspkmodes.py")
    name = next(p[:-5] for p in sorted(os.listdir(mk.PORTS)) if p.startswith(label))
    port = mk.load_port(name)
    for k in keys:
        assert k in mk.keys_not_here(port)
        said = mk._not_here(k, port)
        assert "yet" not in said and (why is None or why in said), said
