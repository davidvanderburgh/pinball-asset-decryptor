"""Rule cards (PAD-1665): when this happens, then do that.

Every event and every then-step has a golden replay here: a small custom phase with the card, played on set
buttons, held to what the card must do (the events, sound cues and draw lists it makes, to the step) and to a
draw list hash that the native engine and WebAssembly both reach. Then the budget check (cards that would spawn
without end, in plain words), the engine's own ceiling on card runs, the worked example made of cards only
(apple catch: won by the bot, lost with no buttons), and the C SDK's step hook.

Regenerate the goldens after a deliberate change to the cards:
    python tests/test_video_mode_rules.py --regenerate
"""

import copy
import json
import os
import subprocess
import sys
import tempfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pinball_decryptor.core.video_mode import compiler, document, harness, kinds, rules  # noqa: E402
import test_video_mode_engine as te  # noqa: E402  (its runners and helpers)

GOLDEN = os.path.join(te.DATA, "rules")
P = 90            # the first play step: the title card is steps 0..89
L, R, A = 1, 2, 4  # the input bits

SCORE, HURT, PHASE_START, PHASE_WON, PHASE_LOST = 6, 9, 3, 4, 5


# ---- a small custom phase to put one card on -------------------------------------------------------------
def base():
    doc, _ = kinds.new_doc("custom", "cards", "Cards")
    doc["assets"]["pictures"] += [
        {"id": "pic_hero", "file": "art/hero.png", "frame_w": 60, "frame_h": 60, "frames": 1, "hitbox": {"shape": "box", "x": -30, "y": -30, "w": 60, "h": 60}},
        {"id": "pic_rock", "file": "art/rock.png", "frame_w": 40, "frame_h": 40, "frames": 1, "hitbox": {"shape": "circle", "r": 20}},
        {"id": "pic_coin", "file": "art/coin.png", "frame_w": 40, "frame_h": 40, "frames": 2, "hitbox": {"shape": "circle", "r": 20},
         "animations": [{"id": "still", "frames": [0], "fps": 12}, {"id": "spin", "frames": [1], "fps": 12}]}]
    doc["assets"]["sounds"] = [{"id": "ding", "file": "ding.wav", "role": "effect"}]
    doc["things"] = [{"id": "hero", "picture": "pic_hero", "team": "player"},
                     {"id": "rock", "picture": "pic_rock", "team": "scenery"},
                     {"id": "coin", "picture": "pic_coin", "team": "scenery", "animation": "still"}]
    doc["values"] = [{"id": "m", "type": "meter", "start": 0, "max": 100},
                     {"id": "c", "type": "counter", "start": 0, "max": 999},
                     {"id": "t", "type": "timer", "start": 1}]
    ph = doc["phases"][0]
    ph["id"] = "main"
    ph["place"] = [{"thing": "hero", "x": 680, "y": 600}]
    ph["win"] = [{"when": "survive_s", "value": 20}]
    two = copy.deepcopy(ph)
    two.update({"id": "two", "title": "Two", "rules": []})
    doc["phases"].append(two)
    cards = doc["flow"]["cards"]
    cards[:] = [{"id": "c_main", "card": "phase", "phase": "main", "won": "c_two", "lost": "e_lost"},
                {"id": "c_two", "card": "phase", "phase": "two", "won": "e_won", "lost": "e_lost"}] + \
               [c for c in cards if c.get("card") == "end"]
    doc["flow"]["start"] = "c_main"
    return doc


def card(event, then, **when):
    w = {"event": event}
    w.update(when)
    return {"when": w, "then": then}


def score(n=1):
    return {"do": "score", "value": n}


def doc_with(cards, mutate=None):
    d = base()
    d["phases"][0]["rules"] = cards
    if mutate:
        mutate(d)
    probs = document.check(d)
    assert not probs, probs
    return d


def pack_of(d):
    res = compiler.compile_doc(d)
    assert res.ok, res.problems
    return res.pack


def press(steps, at, n=1, bits=A):
    """Inputs: `bits` held from step `at` for `n` steps (several (at, n, bits) runs may be given as a list)."""
    out = bytearray(steps)
    for (a, k, b) in (at if isinstance(at, list) else [(at, n, bits)]):
        for i in range(a, min(steps, a + k)):
            out[i] |= b
    return bytes(out)


def play(runner, d, inputs, dump=False):
    args = ["--inputs", inputs, "--max", str(len(inputs))]
    if dump:
        args += ["--dump", "1"]
    out = te.run(runner, pack_of(d), *args).stdout
    ev = [tuple(int(v) for v in x.split()[1:6]) for x in out.splitlines() if x.startswith("E ")]
    cues = [tuple(int(v) for v in x.split()[1:6]) for x in out.splitlines() if x.startswith("C ")]
    lists = {}
    for x in out.splitlines():
        if x.startswith("D "):
            parts = x.split()
            lists[int(parts[1])] = [int(w, 16) for w in parts[2:]]
    return {"ev": ev, "cues": cues, "lists": lists, "end": te.end_of(out)}


def of(run, typ, a=None):
    return [e for e in run["ev"] if e[1] == typ and (a is None or e[2] == a)]


def quads(run, step, atlas):
    return [q for q in harness.entries(run["lists"][step]) if q["tag"] == "quad" and q["atlas"] == atlas]


HERO, ROCK, COIN = 0, 1, 2   # the pictures' atlases


# ---- each event, each then-step: (cards, mutate, inputs, check) -------------------------------------------
def _ev_phase_starts(r):
    assert [(e[0], e[2]) for e in of(r, SCORE)] == [(P, 5)]


def _ev_pressed(r):
    assert [e[0] for e in of(r, SCORE)] == [P + 10, P + 30]


def _ev_released(r):
    assert [e[0] for e in of(r, SCORE)] == [P + 15, P + 35]


def _ev_held_every(r):
    assert [e[0] for e in of(r, SCORE)] == list(range(P + 10, P + 20))


def _ev_held_for(r):
    assert [e[0] for e in of(r, SCORE)] == [P + 10 + 29]   # 30 steps (0.5 s) held; the short hold after: nothing


def _ev_mashed(r):
    assert [e[0] for e in of(r, SCORE)] == [P + 18]        # the third press within a second; slow ones never


def _ev_timer(r):
    assert [e[0] for e in of(r, SCORE)] == [P + 59, P + 89]   # 1 s, then set to 0.5 s again by the card


def _ev_crosses(r):
    # +30 a press: 30, 60 (over 50 going up: seen the next step), 90; then -40: 50 (down to 50: seen)
    assert [(e[0], e[2]) for e in of(r, SCORE)] == [(P + 21, 9), (P + 41, 4)]


def _ev_touch(r):
    s = of(r, SCORE)
    assert len(s) == 1 and P < s[0][0] < P + 120   # once, as it starts to overlap, though it overlaps for steps


def _ev_leaves(r):
    s = of(r, SCORE)
    assert len(s) == 1
    # placed at x 1300 moving right 300 px a second: wholly off (x - 20 > 1360) after 80 px, 16 steps
    assert s[0][0] == P + 16


def _act_health(r):
    assert [(e[0], e[2]) for e in of(r, HURT)] == [(P + 10, 2), (P + 30, 2)]   # -1, +1 (no event), -1


def _act_score(r):
    s = of(r, SCORE)
    assert [(e[2], e[3]) for e in s] == [(250, 250), (10, 160)]   # 250, then -100 (no event), then 10


def _act_spawn(r):
    q = quads(r, P, COIN)
    assert sorted((c["x"], c["y"]) for c in q) == [(200.0, 300.0)] * 3
    q2 = quads(r, P + 10, COIN)
    assert len(q2) == 5 and all(400 <= c["x"] <= 600 and c["y"] == 100.0 for c in q2[3:]) and len({c["x"] for c in q2[3:]}) == 2


def _act_remove(r):
    assert len(quads(r, P, ROCK)) == 3
    assert len(quads(r, P + 10, ROCK)) == 0       # remove every rock, on a press


def _act_remove_b(r):
    s = of(r, SCORE)
    assert len(s) == 1
    assert len(quads(r, s[0][0] - 1, ROCK)) == 1 and len(quads(r, s[0][0], ROCK)) == 0


def _act_move(r):
    xs = [quads(r, P + i, HERO)[0]["x"] for i in (9, 10, 11, 12)]
    assert xs == [680.0, 690.0, 700.0, 710.0]
    assert quads(r, P + 99, HERO)[0]["x"] == 1360.0     # kept on the stage


def _act_animate(r):
    assert {(c["sx"], c["sy"]) for c in quads(r, P + 9, COIN)} == {(0, 0)}
    assert {(c["sx"], c["sy"]) for c in quads(r, P + 10, COIN)} == {(40, 0)}   # frame 1 of the sheet, from the press


def _act_sound(r):
    assert [(c[0], c[1], c[2]) for c in r["cues"]] == [(P + 10, 0, 0)]


def _act_shake(r):
    w = r["lists"]
    assert all(w[P + 5][3] == 0 and w[P + 5][4] == 0 for _ in [0])
    assert any(w[P + 10 + i][3] or w[P + 10 + i][4] for i in range(3))


def _act_flash(r):
    assert r["lists"][P + 5][5] == 0
    assert (r["lists"][P + 10][5] & 0xFFFFFF00) == 0x9ED0F000


def _act_set_value(r):
    assert [e[0] for e in of(r, SCORE)] == [P + 11]    # set to 70: over 50, seen the next step


def _act_go_to(r):
    assert [(e[0], e[2]) for e in of(r, PHASE_START)] == [(0, 0), (P + 10, 1)]


def _act_win(r):
    assert [e[0] for e in of(r, PHASE_WON)] == [P + 10]
    assert [(e[0], e[2]) for e in of(r, PHASE_START)] == [(0, 0), (P + 10 + 60, 1)]   # on to the next card, after CLEAR!


def _act_lose(r):
    assert [e[0] for e in of(r, PHASE_LOST)] == [P + 10] and r["end"]["outcome"] == "0"


def _place(things):
    def m(d):
        d["phases"][0]["place"] += things
    return m


def _mover(thing, mv):
    def m(d):
        next(t for t in d["things"] if t["id"] == thing)["mover"] = mv
    return m


def _both(*fs):
    def m(d):
        for f in fs:
            f(d)
    return m


RIGHT = {"type": "straight", "speed": 300, "direction": 0}
CASES = {
    # events
    "phase_starts": ([card("phase_starts", [score(5)])], None, press(P + 60, 0, 0), _ev_phase_starts),
    "pressed": ([card("pressed", [score()], button="left")], None,
                press(P + 60, [(P + 10, 5, L), (P + 30, 5, L)]), _ev_pressed),
    "released": ([card("released", [score()], button="left")], None,
                 press(P + 60, [(P + 10, 5, L), (P + 30, 5, L)]), _ev_released),
    "held_every_step": ([card("held", [score()], button="right", value=0)], None, press(P + 40, P + 10, 10, R),
                        _ev_held_every),
    "held_for_a_time": ([card("held", [score()], button="action", value=0.5)], None,
                        press(P + 120, [(P + 10, 70, A), (P + 90, 10, A)]), _ev_held_for),
    "mashed": ([card("mashed", [score()], button="action", value=3)], None,
               press(P + 300, [(P + 10, 2, A), (P + 14, 2, A), (P + 18, 2, A), (P + 100, 2, A), (P + 170, 2, A),
                               (P + 240, 2, A)]), _ev_mashed),
    "timer_ends": ([card("timer_ends", [score(), {"do": "set_value", "target": "t", "value": 0.5}], a="t")], None,
                   press(P + 100, 0, 0), _ev_timer),
    "value_crosses": ([card("pressed", [{"do": "change_value", "target": "m", "value": 30}], button="action"),
                       card("pressed", [{"do": "change_value", "target": "m", "value": -40}], button="left"),
                       card("value_crosses", [score(9)], a="m", dir="up", value=50),
                       card("value_crosses", [score(4)], a="m", dir="down", value=50)], None,
                      press(P + 60, [(P + 10, 2, A), (P + 20, 2, A), (P + 30, 2, A), (P + 40, 2, L)]), _ev_crosses),
    "touch": ([card("touch", [score()], a="hero", b="rock")],
              _both(_place([{"thing": "rock", "x": 520, "y": 600}]), _mover("rock", RIGHT)), press(P + 120, 0, 0), _ev_touch),
    "leaves_screen": ([card("leaves_screen", [score()], a="rock")],
                      _both(_place([{"thing": "rock", "x": 1300, "y": 200}]), _mover("rock", RIGHT)),
                      press(P + 60, 0, 0), _ev_leaves),
    # then-steps
    "add_health": ([card("pressed", [{"do": "add_health", "value": -1}], button="action"),
                    card("pressed", [{"do": "add_health", "value": 1}], button="left")], None,
                   press(P + 40, [(P + 10, 2, A), (P + 20, 2, L), (P + 30, 2, A)]), _act_health),
    "score": ([card("pressed", [score(250)], button="action"), card("pressed", [score(-100)], button="left"),
               card("pressed", [score(10)], button="right")], None,
              press(P + 40, [(P + 10, 2, A), (P + 20, 2, L), (P + 30, 2, R)]), _act_score),
    "spawn": ([card("phase_starts", [{"do": "spawn", "target": "coin", "at": "xy", "x": 200, "y": 300, "count": 3}]),
               card("pressed", [{"do": "spawn", "target": "coin", "at": "xy", "x": 500, "y": 100, "count": 2, "spread": 100}],
                    button="action")], None, press(P + 20, P + 9, 1, A), _act_spawn),
    "remove_all": ([card("pressed", [{"do": "remove", "on": "all", "target": "rock"}], button="action")],
                   _place([{"thing": "rock", "x": 100 + 100 * i, "y": 200} for i in range(3)]), press(P + 20, P + 9, 1, A),
                   _act_remove),
    "remove_touched": ([card("touch", [score(), {"do": "remove", "on": "b"}], a="hero", b="rock")],
                       _both(_place([{"thing": "rock", "x": 520, "y": 600}]), _mover("rock", RIGHT)),
                       press(P + 120, 0, 0), _act_remove_b),
    "move": ([card("held", [{"do": "move", "on": "all", "target": "hero", "x": 10, "y": 0}], button="right", value=0)], None,
             press(P + 100, P + 10, 90, R), _act_move),
    "animate": ([card("pressed", [{"do": "animate", "on": "all", "target": "coin", "animation": "spin"}], button="action")],
                _place([{"thing": "coin", "x": 300, "y": 300}]), press(P + 20, P + 10, 1, A), _act_animate),
    "sound": ([card("pressed", [{"do": "sound", "target": "ding"}], button="action")], None, press(P + 20, P + 10, 1, A),
              _act_sound),
    "shake": ([card("pressed", [{"do": "shake", "value": 12}], button="action")], None, press(P + 20, P + 10, 1, A), _act_shake),
    "flash": ([card("pressed", [{"do": "flash", "colour": "#9ed0f0"}], button="action")], None, press(P + 20, P + 10, 1, A),
              _act_flash),
    "set_value": ([card("pressed", [{"do": "set_value", "target": "m", "value": 70}], button="action"),
                   card("value_crosses", [score()], a="m", dir="up", value=50)], None, press(P + 20, P + 10, 1, A),
                  _act_set_value),
    "go_to": ([card("pressed", [{"do": "go_to", "target": "two"}], button="action")], None, press(P + 20, P + 10, 1, A),
              _act_go_to),
    "win": ([card("pressed", [{"do": "win"}], button="action")], None, press(P + 200, P + 10, 1, A), _act_win),
    "lose": ([card("pressed", [{"do": "lose"}], button="action")], None, press(P + 200, P + 10, 1, A), _act_lose),
}
# change_value is the value_crosses case's own step
COVERS = {"change_value": "value_crosses", "remove": "remove_all", "held": "held_every_step"}


def goldens():
    path = os.path.join(GOLDEN, "golden.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)["runs"]


def _run_case(runner, name):
    cards, mutate, inputs, _ = CASES[name]
    return play(runner, doc_with(copy.deepcopy(cards), mutate), inputs, dump=True)


def test_every_event_and_step_has_a_golden_case():
    have = set(CASES) | set(COVERS)
    assert set(rules.EVENTS) <= have | {"leaves_screen", "phase_starts"}
    assert not [e for e in rules.EVENTS if e not in have], "events with no golden case"
    assert not [a for a in rules.ACTIONS if a not in have and a not in ("remove",)], "steps with no golden case"


@pytest.mark.parametrize("name", sorted(CASES))
def test_card_does_what_it_says_native(name):
    r = _run_case(te.native(), name)
    CASES[name][3](r)
    g = goldens().get(name)
    assert g, "no golden for %s: python tests/test_video_mode_rules.py --regenerate" % name
    assert r["end"]["hash"] == g["hash"], "%s plays differently from its golden" % name


@pytest.mark.parametrize("name", sorted(CASES))
def test_card_golden_wasm(name):
    cards, mutate, inputs, _ = CASES[name]
    r = play(te.wasm(), doc_with(copy.deepcopy(cards), mutate), inputs)
    assert r["end"]["hash"] == goldens()[name]["hash"]


def test_engine_codes_match_rules_py():
    alias = {"leaves": "leaves_screen"}
    want = [n[len("VM_RE_"):].lower() for n in te.header_enum("VM_RE_TOUCH")]
    assert [alias.get(w, w) for w in want] == rules.EVENTS
    assert [n[len("VM_RA_"):].lower() for n in te.header_enum("VM_RA_ADD_HEALTH")] == rules.ACTIONS
    h = open(te.HEADER, encoding="utf-8").read()
    for name, v in (("VM_MAX_RULES", rules.MAX_RULES), ("VM_MAX_ACTS", rules.MAX_ACTS), ("VM_MAX_TOUCH", rules.MAX_TOUCH),
                    ("VM_MAX_FIRES", rules.FIRES_A_STEP), ("VM_SPAWN_MAX", rules.MAX_COUNT)):
        assert "#define %-17s %d" % (name, v) in h or "#define %s %d" % (name, v) in h, name


def test_a_card_turned_off_does_nothing():
    c = card("pressed", [score()], button="action")
    c["off"] = True
    r = play(te.native(), doc_with([c]), press(P + 20, P + 10, 1, A))
    assert not of(r, SCORE)


def test_cards_are_checked_in_plain_words():
    d = base()
    d["phases"][0]["rules"] = [card("touch", [score()], a="hero", b="ghost"),
                               card("timer_ends", [score()], a="m"),
                               card("pressed", [{"do": "remove", "on": "a"}], button="left"),
                               card("pressed", [{"do": "go_to", "target": "nowhere"}], button="left"),
                               card("pressed", [{"do": "animate", "on": "all", "target": "coin", "animation": "dance"}], button="left")]
    probs = " | ".join(document.check(d))
    assert 'names "ghost", but there is no thing with that id' in probs
    assert '"m" is a meter, not a timer' in probs
    assert "works on the card's first thing, but a 'pressed' card has none" in probs
    assert 'names "nowhere", but there is no phase with that id' in probs
    assert "has no animation with that id (it has still, spin)" in probs


# ---- the budget check ------------------------------------------------------------------------------------
def _loops(cards, mutate=None):
    d = base()
    d["phases"][0]["rules"] = cards
    if mutate:
        mutate(d)
    assert not document.check(d), document.check(d)
    msgs = [m for _, m in rules.loops(d)]
    res = compiler.compile_doc(d)
    return msgs, res


def test_a_card_that_spawns_on_what_it_touches_is_caught():
    msgs, res = _loops([card("touch", [{"do": "spawn", "target": "rock", "at": "b"}], a="hero", b="rock")])
    assert len(msgs) == 1 and msgs[0].startswith("Card 1 spawns without end: each rock spawned lands on the hero"), msgs
    assert "Spawn it somewhere else, or remove the hero on the same card." in msgs[0]
    assert not res.ok and any("spawns without end" in p for p in res.problems)


def test_a_ring_of_touch_cards_is_caught():
    msgs, _ = _loops([card("touch", [{"do": "spawn", "target": "coin", "at": "a"}, {"do": "remove", "on": "b"}], a="hero", b="rock"),
                      card("touch", [{"do": "spawn", "target": "rock", "at": "b"}, {"do": "remove", "on": "b"}], a="hero", b="coin")])
    assert len(msgs) == 1 and msgs[0].startswith("Cards 1 and 2 spawn without end"), msgs


def test_leaving_cards_that_multiply_are_caught():
    msgs, _ = _loops([card("leaves_screen", [{"do": "spawn", "target": "rock", "at": "xy", "x": 100, "y": 100, "count": 2}], a="rock")])
    assert msgs and "brings 2 more, so they double and double" in msgs[0]
    msgs, _ = _loops([card("leaves_screen", [{"do": "spawn", "target": "rock", "at": "a"}], a="rock")])
    assert msgs and "off the stage and leaves at once, every step" in msgs[0]


def test_a_spawn_on_every_step_held_is_caught():
    msgs, _ = _loops([card("held", [{"do": "spawn", "target": "rock"}], button="action", value=0)])
    assert msgs and "every step while the Action button is held: 60 a second" in msgs[0]


def test_steady_cards_pass_the_budget_check():
    msgs, res = _loops([card("leaves_screen", [{"do": "spawn", "target": "rock", "at": "xy", "x": 100, "y": 100}], a="rock"),
                        card("touch", [{"do": "spawn", "target": "coin", "at": "xy", "x": 100, "y": 100}, {"do": "remove", "on": "b"}],
                             a="hero", b="rock"),
                        card("held", [{"do": "spawn", "target": "rock"}], button="action", value=0.5)])
    assert msgs == [] and res.ok, msgs
    doc, _ = rules.apple_catch()
    assert rules.loops(doc) == []


def test_the_engine_caps_card_runs_whatever_they_say():
    """200 coins land on the hero at once: at most VM_MAX_FIRES runs that step, the rest dropped, the play goes on."""
    d = doc_with([card("touch", [score()], a="hero", b="coin")], _place([{"thing": "coin", "x": 680, "y": 600}] * 200))
    r = play(te.native(), d, press(P + 30, 0, 0))
    assert int(r["end"]["score"]) == rules.FIRES_A_STEP     # 128 runs scored 1 each; the other 72 were dropped
    assert r["end"]["steps"] == str(P + 30)


def test_random_buttons_never_take_the_example_out_of_bounds():
    doc, _ = rules.apple_catch()
    out = te.run(te.native(), pack_of(doc), "--fuzz", "200000").stdout
    assert "FAIL" not in out and "bad" not in out.lower(), out[-400:]


@pytest.mark.skipif(not sys.platform.startswith("linux") or not __import__("shutil").which("gcc"), reason="sanitizers: gcc on Linux")
def test_cards_fuzz_under_the_address_and_undefined_behaviour_sanitizers():
    """Apple catch and every golden case's cards, random buttons, under ASan and UBSan."""
    build = harness._engine_build_dir()
    with tempfile.TemporaryDirectory() as td:
        try:
            exe = build.build_native(td, cc=["gcc"], extra=["-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"])
        except RuntimeError as e:
            pytest.skip("gcc has no sanitizers here: %s" % str(e)[-200:])
        doc, _ = rules.apple_catch()
        packs = [pack_of(doc)] + [pack_of(doc_with(copy.deepcopy(c), m)) for c, m, _, _ in CASES.values()]
        for i, pk in enumerate(packs):
            out = te.run([exe], pk, "--fuzz", 150000 if i == 0 else 20000, "--seed", 3).stdout
            assert " ok" in out, out


# ---- the worked example: apple catch, cards only -----------------------------------------------------------
def _example_runs(runner):
    doc, _ = rules.apple_catch()
    pk = pack_of(doc)
    bot = te.end_of(te.run(runner, pk, "--bot", "--quiet").stdout)
    idle = te.end_of(te.run(runner, pk, "--inputs", bytes(4000), "--max", "4000", "--quiet").stdout)
    return bot, idle


def test_apple_catch_is_won_by_the_bot_and_lost_with_no_buttons():
    bot, idle = _example_runs(te.native())
    assert bot["outcome"] == "1" and int(bot["score"]) >= 2000, bot
    assert idle["outcome"] == "0", idle
    g = goldens()
    assert bot["hash"] == g["apple_catch_bot"]["hash"] and idle["hash"] == g["apple_catch_idle"]["hash"]


def test_apple_catch_plays_the_same_on_webassembly():
    bot, idle = _example_runs(te.wasm())
    g = goldens()
    assert bot["hash"] == g["apple_catch_bot"]["hash"] and idle["hash"] == g["apple_catch_idle"]["hash"]


def test_apple_catch_is_only_a_custom_phase_things_and_cards():
    doc, _ = rules.apple_catch()
    ph = doc["phases"][0]
    assert ph["kind"] == "custom" and not ph.get("spawns") and not ph.get("tracks")
    assert [p["thing"] for p in ph["place"]] == ["basket"] and len(ph["rules"]) == 5
    assert ph["settings"] == {"health": 3} and ph["lose"] == [{"when": "health_gone"}]


def test_the_custom_kind_is_in_the_picker_and_starts_empty():
    cat = kinds.catalog()
    assert cat["kinds"]["custom"]["group"] == "Your own" and "Your own" in cat["groups"]
    doc, art = kinds.new_doc("custom", "x", "X")
    ph = doc["phases"][0]
    assert not ph.get("place") and not ph.get("rules") and not doc["things"] and not art
    assert compiler.compile_doc(doc).ok
    assert "touch" in [e["id"] for e in rules.catalog()["events"]]


# ---- the C SDK's own step ------------------------------------------------------------------------------------
HOOK_C = r'''
#include <stdio.h>
#include <stdlib.h>
#include "vm_engine.h"
static vm_engine E;
static int calls;
/* every press of Action spawns a coin and scores 7; at two seconds of play it wins */
static void step(vm_engine *e, int32_t phase, void *user)
{
    (void)user;
    calls++;
    if (vm_button_pressed(e, VM_BTN_ACTION)) { vm_spawn_thing(e, 2, 300 << 16, 300 << 16); vm_add_points(e, 7); }
    if (e->t >= 120) vm_end_phase(e, 1);
}
int main(int argc, char **argv)
{
    FILE *f = fopen(argv[1], "rb"); long n; unsigned char *b; int i;
    fseek(f, 0, SEEK_END); n = ftell(f); fseek(f, 0, SEEK_SET); b = malloc(n); fread(b, 1, n, f); fclose(f);
    if (vm_load(&E, b, (uint32_t)n)) { printf("LOAD %d\n", E.err); return 1; }
    vm_set_step_hook(step, 0);
    vm_start(&E, 1, 0);
    for (i = 0; i < 2000 && vm_step(&E, (i == 100 || i == 110) ? VM_IN_ACTION : 0); i++) {}
    printf("calls=%d score=%d outcome=%d\n", calls, E.score, E.outcome);
    return 0;
}
'''


def test_the_step_hook_runs_a_makers_own_c():
    eng = os.path.join(ROOT, "pinball_decryptor", "core", "video_mode", "engine")
    sys.path.insert(0, eng)
    build = harness._engine_build_dir()
    cc = build.native_cc()
    if not cc:
        pytest.skip("no C compiler")
    d = doc_with([])
    with tempfile.TemporaryDirectory() as td:
        src, exe, pk = os.path.join(td, "hook.c"), os.path.join(td, "hook.exe"), os.path.join(td, "m.pack")
        open(src, "w").write(HOOK_C)
        open(pk, "wb").write(pack_of(d))
        subprocess.run(cc + ["-O1", "-I", eng, "-o", exe, src, os.path.join(eng, "vm_engine.c")], check=True,
                       capture_output=True)
        out = subprocess.run([exe, pk], capture_output=True, text=True, check=True).stdout
    kv = dict(x.split("=") for x in out.split())
    assert kv == {"calls": "240", "score": "14", "outcome": "1"}, out   # 120 steps in each of the two phases


# ---- --regenerate ----------------------------------------------------------------------------------------
def regenerate():
    runs = {}
    for name in sorted(CASES):
        r = _run_case(harness.native_runner(), name)
        CASES[name][3](r)
        runs[name] = {"hash": r["end"]["hash"], "steps": int(r["end"]["steps"])}
    bot, idle = _example_runs(harness.native_runner())
    runs["apple_catch_bot"] = {"hash": bot["hash"], "score": int(bot["score"]), "outcome": int(bot["outcome"])}
    runs["apple_catch_idle"] = {"hash": idle["hash"], "score": int(idle["score"]), "outcome": int(idle["outcome"])}
    os.makedirs(GOLDEN, exist_ok=True)
    with open(os.path.join(GOLDEN, "golden.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"what": "PAD-1665 rule cards: one golden replay per event and then-step, and apple catch",
                   "runs": runs}, f, indent=2, sort_keys=True)
        f.write("\n")
    print("wrote %d goldens" % len(runs))


if __name__ == "__main__":
    if "--regenerate" in sys.argv:
        regenerate()
