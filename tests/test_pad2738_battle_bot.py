"""PAD-2738: the bot that plays the Split Flipper Battle (tools/battlebot_core.py), against a made-up game."""
import json
import os
import random
import types
import sys

import pytest

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
sys.path.insert(0, TOOLS)

import battlebot_core as B  # noqa: E402

SHOTS = {"Left ramp": "0x1", "Right ramp": "0x2", "Left spinner": "0x4", "Big loop": "0x8", "Pop bumper": "0x10"}
FOLDER = ["ONE", "SPLIT FLIPPER", "TWO"]


class Game:
    """The start menu, the picks, two rounds with a combo between, and the end, as battle_mode.c writes them."""

    def __init__(self, path, menu, inside=(), places=2, tour=False, freeze=False, letters=0, own=False, stands=False, deaf=0, shuts=0):
        self.path, self.menu, self.inside = path, menu, list(inside)
        self.places, self.tour, self.freeze = places, tour, freeze
        self.t, self.down, self.at, self.phase, self.hold = 0.0, set(), 0, "attract", None
        self.lit, self.letters = (0x2, 0x5), letters        # letters: a high score's, that come up late
        self.hits, self.keys, self.moves, self.picked = [], "", 0, []
        self.balls_out, self.lane, self.matches, self.since = 0, False, 0, 0.0
        self.own = 0
        self.begin, self.stands, self.deaf = own, stands, deaf      # deaf: holds of both flippers it misses
        self.setups = 0                             # how often a setup page was looked for
        self.shuts = shuts                          # how often the folder closes at a flipper
        open(path, "w").close()

    def log(self, text, tag="[BATTLE] battle: "):
        with open(self.path, "a") as f:
            f.write("%8d %s%s\n" % (self.t * 1000, tag, text))

    # the rig
    def now(self):
        return self.t

    def balls(self):
        return self.balls_out, self.lane

    def plunge(self):
        self.lane, self.balls_out = False, self.balls_out + 1

    def past_setup(self):
        self.setups += 1

    def drain(self):
        if self.balls_out:
            self.balls_out -= 1
            if self.phase == "round":
                self.lane = True

    def switch(self, sw, on):
        if sw in ("left", "right", "action", "start"):
            if on and sw not in self.down:
                self.down.add(sw)
                self._pressed(sw)
            elif not on:
                self.down.discard(sw)
            if {"left", "right"} <= self.down:
                self.hold = self.hold or self.t
            else:
                self.hold = None
        elif on:
            self.hits.append((sw, self.phase))

    def _list(self):
        return self.inside if self.phase == "folder" else self.menu

    def _show(self):
        self.log("challenge menu: MODE CHALLENGE shows %s%s (%d of %d)" % (
            self._list()[self.at], ", a folder - Action opens it" if self._list()[self.at] == "SPLIT FLIPPER" else "",
            self.at + 1, len(self._list())), "[pad] ")

    def _pressed(self, sw):
        p = self.phase
        if p in ("menu", "folder"):
            if sw in ("left", "right") and p == "folder" and self.shuts:
                self.shuts, self.phase, self.at = self.shuts - 1, "menu", self.menu.index("SPLIT FLIPPER")
                self._show()
            elif sw in ("left", "right"):
                self.at = (self.at + (1 if sw == "right" else -1)) % len(self._list())
                self._show()
            elif sw == "action" and p == "menu" and self.menu[self.at] == "SPLIT FLIPPER":
                self.phase, self.at = "folder", 0
                self._show()
            elif sw == "start" and self._list()[self.at] == "SPLIT FLIPPER":
                self._go("attract")
                self._pressed("action")
            elif sw == "start":
                self.name = self._list()[self.at]
                self.log("picked (challenge 41)")
                self.log("2 rounds, combo phase on, power bars and abilities on")
                self.log("%s begins - set 1, font 1, 3 + 2 fighters, %d places" % (self.name, self.places))
                self._go("pick0")
        elif p in ("pick0", "pick1"):
            if sw == "right":
                self.moves += 1
            elif sw in ("start", "action"):
                self.picked.append((int(p[-1]), self.moves))
                self.log("player %d picks X (Y blast 5)" % (int(p[-1]) + 1))
                self.left -= 1
                if self.left <= 0:
                    self._go("pick1" if p == "pick0" else "place" if self.places > 1 else "ready")
        elif p == "place" and sw in ("start", "action"):
            self.log("the fight is at HERE")
            self._go("ready")
        elif p == "attract" and sw == "action":             # the title's own game, as Godzilla does
            self.own += 1
            self.log("game: in_game 0 -> 1", "[mode] ")
            self.lane = True
            self._go("own")
        elif p == "letters" and sw == "action":
            self.letters -= 1
            if not self.letters:
                self.log("challenge scores: BATTLE's new high score 10, AAA", "[pad] ")
                self._go("attract")
        elif p == "enter":
            self.keys += {"left": "L", "right": "R", "action": "A"}.get(sw, "")

    def _go(self, phase):
        self.phase, self.since, self.moves = phase, self.t, 0
        if phase.startswith("pick"):
            self.left = 2 if self.tour else 1

    def step(self, dt):
        self.t += dt
        on = self.t - self.since
        if self.begin and self.t > 1:
            self.begin = False
            self._pressed("action")
        if self.phase == "attract" and self.hold and self.t - self.hold > 3 and self.deaf:
            self.deaf, self.hold = self.deaf - 1, self.t + 99
        elif self.phase == "attract" and self.hold and self.t - self.hold > 3 and self.t > 5:
            self._go("menu")
            self.at = 0
        elif self.phase == "attract" and self.matches and self.letters and on > 15:
            self._go("letters")
        elif self.phase == "own" and on > 3 and not self.lane and not self.balls_out:
            self.log("game: in_game 1 -> 0", "[mode] ")
            self._go("attract")
        elif self.phase == "ready" and on > 5:
            self.round = getattr(self, "round", 0) + 1
            self.log("round %d - 20 s, all lit" % self.round)
            self.log("lit 0x%x 0x%x, 2x 0x0, 3x 0x1, 4x 0x0" % self.lit)
            if self.freeze:
                self.log("player 1 fires ICE (freeze 20)")
            self.lane = True
            self._go("round")
        elif self.phase == "round" and on > 20:
            self.log("round %d over - the ball drains and stays in the trough" % self.round)
            if self.round == 1:
                self.log("player 1's turn at combo 1: LRA (shown 2 s, 4 s to enter)")
                self._go("show")
            else:
                self.log("the end (the last round is over) - health 1 / 10, player 2 wins")
                self._go("over")
        elif self.phase == "show" and on > 2:
            self._go("enter")
        elif self.phase == "enter" and on > 4:
            self._go("ready")
        elif self.phase == "over" and on > 9:
            self.log("over (the ending is over)")
            if self.letters or self.stands:
                self.log("challenge scores: BATTLE's own high score (9, AAA) in category 1's place for the game's end",
                         "[pad] ")
            if self.stands:
                self.log("challenge scores: BATTLE's high score stands", "[pad] ")
            self.log("game: in_game 1 -> 0", "[mode] ")
            self.round, self.matches = 0, self.matches + 1
            self._go("attract")


def play(tmp_path, matches=1, want=None, limit=2000, seed=3, **kw):
    g = Game(str(tmp_path / "mode.log"), **kw)
    said, rng = [], random.Random(seed)
    can = {n: [n] for n in SHOTS}
    field = B.SwitchField(g, can, {n: n for n in ("left", "right", "action", "start")}, lambda: None, rng, real=g.now)
    w = {"skills": [[1.0, 0.0], [1.0, 0.0]], "shots": SHOTS, "titles": ["BATTLE"]}
    w.update(want or {})
    bot = B.Battle(field, B.Lines(g.path), w, can, said.append, rng, real=g.now)
    while g.matches < matches and g.t < limit:
        g.step(0.02)
        bot.tick()
    assert g.matches == matches, (g.phase, bot.step, said[-5:])
    return g, bot, said


def test_a_match_from_the_menu_to_its_end(tmp_path):
    g, bot, said = play(tmp_path, menu=["ONE", "BATTLE", "TWO"])
    steps = [d["battle"] for d in said if "battle" in d]
    assert steps == ["menu", "pick", "round", "combo", "round", "end"]
    assert g.name == "BATTLE" and g.keys == "LRA"
    # both players hit nothing but their own lit shots, and only while a round is on
    assert {sw for sw, _p in g.hits} == {"Right ramp", "Left ramp"} or {sw for sw, _p in g.hits} == {
        "Right ramp", "Left ramp", "Left spinner"}
    texts = [d["log"][2] for d in said if "log" in d]
    assert not any(t.startswith("lit ") for t in texts) and any(t.startswith("the end") for t in texts)
    assert len(texts) > 5 and all(len(d["log"]) == 3 for d in said if "log" in d)
    json.dumps(said)


def test_a_high_score_that_asks_for_its_letters_late(tmp_path):
    g, _bot, said = play(tmp_path, matches=2, menu=["ONE", "BATTLE", "TWO"], letters=4)
    assert g.matches == 2 and not any("error" in d for d in said)


def test_no_game_of_the_titles_own_is_started(tmp_path):
    g, _bot, _said = play(tmp_path, matches=3, menu=["ONE", "BATTLE", "TWO"])
    assert g.own == 0


def test_a_menu_that_is_slow_to_open_starts_no_game(tmp_path):
    g, bot, _said = play(tmp_path, matches=1, menu=["ONE", "BATTLE", "TWO"], stands=True)
    g.deaf = 3
    while g.matches < 2 and g.t < 2000:
        g.step(0.02)
        bot.tick()
    assert g.matches == 2 and g.own == 0


def test_a_game_of_the_titles_own_runs_out(tmp_path):
    g, _bot, _said = play(tmp_path, matches=1, menu=["ONE", "BATTLE", "TWO"], own=True)
    assert g.own == 1


def test_the_balls_go_home_one_after_the_other():
    """Two in the trough at the same moment end the game's ball, and the match with it."""
    class Two(B.Field):
        t, gone = 0.0, []

        def now(self):
            return self.t

        def resting(self):
            return [(b, 0) for b in (1, 2, 3) if b not in [g[0] for g in self.gone]]

        def lose(self, ball, side):
            self.gone.append((ball, self.t))
    f = Two()
    bot = B.Battle(f, None, {"skills": [[1, 0], [1, 0]]}, {}, None, random.Random(1), real=f.now)
    while f.t < 8:
        f.t += 0.05
        bot._clear(f.t)
    assert [g[0] for g in f.gone] == [1, 2, 3]
    assert all(b[1] - a[1] >= 1.4 for a, b in zip(f.gone, f.gone[1:]))


def test_the_best_lit_shot_is_aimed_at(tmp_path):
    g, _bot, _said = play(tmp_path, menu=["BATTLE"])
    left = [sw for sw, _p in g.hits if sw != "Right ramp"]
    assert left and set(left) == {"Left ramp"}              # 3x on it; the spinner is lit too, at 1x


@pytest.mark.parametrize("tour,name", [(False, "BATTLE NORMAL"), (True, "BATTLE TOURNAMENT")])
def test_the_folder_with_both_versions(tmp_path, tour, name):
    g, _bot, _said = play(tmp_path, menu=FOLDER, inside=["BATTLE NORMAL", "BATTLE TOURNAMENT"], tour=tour,
                          want={"titles": ["BATTLE NORMAL", "BATTLE TOURNAMENT"], "folder": "SPLIT FLIPPER", "tour": tour})
    assert g.name == name
    assert len(g.picked) == (4 if tour else 2)              # a tournament: a fighter for each round


def test_a_folder_that_closes_is_opened_again(tmp_path):
    names = ["BATTLE NORMAL", "BATTLE TOURNAMENT"]
    g, _bot, _said = play(tmp_path, menu=FOLDER, inside=names, tour=True, shuts=1,
                          want={"titles": names, "folder": "SPLIT FLIPPER", "tour": True})
    assert g.name == names[1] and g.own == 0


def test_the_fighters_come_up_in_turn(tmp_path):
    g, _bot, _said = play(tmp_path, matches=6, limit=6000, menu=["BATTLE"], places=1)
    pairs = {(g.picked[i][1], g.picked[i + 1][1]) for i in range(0, 12, 2)}
    assert len(pairs) == 6                                  # 3 fighters against 2


def test_chosen_fighters_stay(tmp_path):
    g, _bot, _said = play(tmp_path, matches=2, limit=6000, menu=["BATTLE"], want={"fighters": [2, 1]})
    assert g.picked == [(0, 2), (1, 1)] * 2


def test_a_frozen_player_makes_no_aimed_shot(tmp_path):
    g, _bot, _said = play(tmp_path, menu=["BATTLE"], freeze=True, seed=5)
    assert {sw for sw, _p in g.hits} >= {"Right ramp"}
    play_, frozen = B.Battle.aim, []
    b = B.Battle(None, B.Lines(g.path), {"skills": [[1, 0], [1, 0]], "shots": SHOTS}, SHOTS, None, random.Random(1))
    b.lit, b.dead = [2, 4], [0, 100]
    frozen = [play_(b, 1, float(i), 1) for i in range(400)][:100]
    assert sum(do == "lose" for do, _n in frozen) > 40
    assert all(play_(b, 0, 200.0 + i, 1) == ("shoot", "Right ramp") for i in range(50))


def test_a_battle_that_is_not_on_the_menu_is_said(tmp_path):
    g = Game(str(tmp_path / "mode.log"), menu=["ONE", "TWO"])
    said, rng = [], random.Random(1)
    f = B.SwitchField(g, {}, {n: n for n in ("left", "right", "action", "start")}, lambda: None, rng, real=g.now)
    b = B.Battle(f, B.Lines(g.path), {"skills": [[1, 0], [1, 0]], "titles": ["BATTLE"]}, {}, said.append, rng, real=g.now)
    while g.t < 2500 and not any("error" in d for d in said):
        g.step(0.05)
        b.tick()
    assert any(d.get("do") == "battle" and "start menu" in d["error"] for d in said)


def test_a_spinner_spins_and_a_ramp_does_not():
    rng = random.Random(2)
    assert min(B.closures("switch_left_spinner", rng) for _ in range(50)) >= 4
    assert B.closures("Left ramp", rng) == 1


def test_a_ball_comes_back_to_either_player():
    """Most of Godzilla's paths are drawn to end on the left flipper: player 1 won every match."""
    import collections
    import sys
    emu = os.path.join(TOOLS, "spike2_emu")
    if emu not in sys.path:
        sys.path.insert(0, emu)
    import modebot
    went = collections.Counter()

    class Routes:
        routes, data = {}, {"plunge": {"path": [], "to": "left"}}

        def route(self, _to):
            return {"from": "right", "path": [], "to": "left"}

    class Table:
        r, balls = Routes(), []

        def shoot(self, name, bid=None):
            went[self.r.routes[name]["to"]] += 1
    f = modebot.FlightField.__new__(modebot.FlightField)
    f.t, f.rng, f.fly = Table(), random.Random(1), {"Left ramp": "left_ramp"}
    for _ in range(400):
        f.shoot(0, 1, "Left ramp")
    assert set(went) == {"left", "right"} and min(went.values()) > 160


def test_the_setup_page_is_left_before_the_coins():
    """AC/DC sat on its Guided Setup while the bot tapped through the start menu it could not see."""
    text = open(os.path.join(TOOLS, "modebot_core.py"), encoding="utf-8").read()
    body = text.split("def _battle(self", 1)[1].split("\n    def ", 1)[0]
    assert body.index("self.r.past_setup()") < body.index("B.Battle(")


def test_a_spike3_run_is_ready_without_a_watched_mode(monkeypatch):
    """The battle is a program, not blocks: a Spike 3 run has no watch for it, and the bot waited for one for ever."""
    from types import SimpleNamespace

    from pinball_decryptor.webui import emulate_core
    from pinball_decryptor.webui.battle_bot import BattlePage
    monkeypatch.setattr(emulate_core, "linux_root_head", lambda: ["sudo", "-n"])   # a Linux that asks for a password has no command
    page = BattlePage(SimpleNamespace(_watch_s3=None, _s3_slot=lambda: 2, _tryit_live_now=lambda: None))
    assert page.has({"tried": True}) and page.has({"tried": False}) is None
    assert "2" in " ".join(page.command())


def test_the_emulator_run_of_a_battle_knows_the_buttons(tmp_path, monkeypatch):
    """A battle alone is code modes only, whose run no Write's set is made for: its buttons.cfg was left out, and on a
    title whose port names no button switches (Deadpool) nobody could pick a fighter."""
    from pinball_decryptor.plugins.stern import cabinet_buttons as CB, mode_tryit as MT, score_feed as SF, title_reader as TR
    prof = types.SimpleNamespace(label="Deadpool Pro", shots=[("Action button", 1 << 60)],
                                 button_shots=("Action button",))
    monkeypatch.setattr(TR, "game_program", lambda card: ("deadpool_pro", "1.16", b"elf"))
    monkeypatch.setattr(SF, "project_title", lambda p, probe=False: prof)
    monkeypatch.setattr(CB, "switch_ids", lambda elf: {"left": 60, "right": 59, "action": 61, "start": 28})
    src = tmp_path / "battle.c"
    src.write_text("int x;")
    stage = tmp_path / "stage"
    said = MT.buttons_into_stage(str(tmp_path), "card.raw", str(stage), [("battle", str(src))])
    text = (stage / "buttons.cfg").read_text()
    assert "input action 61" in text and "input left 60" in text and len(said) == 1
    monkeypatch.setattr(CB, "switch_ids", lambda elf: {})           # said, never a stop
    src.write_text('pm_shot("Action button")')
    assert "may not see the cabinet buttons" in MT.buttons_into_stage(
        str(tmp_path), "card.raw", str(stage), [("battle", str(src))])[0]
