"""PAD-2826: on a Spike 3 card the Modes tab says what starts each of the game's own modes, and shows the ball save
settings its modes hand to shared code.

The reader's value-following is checked on small hand-assembled functions; the answers for the real programs are
checked on the tables the app ships, and read again from the programs where PAD_S3_PROGRAMS names a folder holding
``<game>-<version with _>.elf`` files.
"""
import collections
import glob
import os
import re
from types import SimpleNamespace as NS

import pytest

from pinball_decryptor.plugins.stern import shipped_reads, spike3_starts as X, stock_modes as M
from pinball_decryptor.webui import modes_how as MH

RET = 0xD65F03C0
BASE = 0x1000


class Prog:
    a64 = True
    P = 8

    def __init__(self, words, ptrs=None, strings=None):
        self.w, self.ptrs, self.s = words, ptrs or {}, strings or {}

    def word(self, va):
        i = (va - BASE) // 4
        return self.w[i] if 0 <= i < len(self.w) else None

    def in_text(self, va):
        return bool(va) and BASE <= va < BASE + 4 * len(self.w)

    def cstring(self, va, cap=120):
        return self.s.get(va)


def flow(*words):
    return X.Flow(Prog(list(words)), BASE, BASE + 4 * len(words))


def first_arg(f):
    return {v for v in f.calls[0][2][0]}


def test_one_of_two_numbers_picked_by_a_condition():
    f = flow(0x52800440,                        # mov w0, #34
             0x52800481,                        # mov w1, #36
             0x7100005F,                        # cmp w2, #0
             0x1A810000,                        # csel w0, w0, w1, eq
             0x94000100, RET)                   # bl
    assert first_arg(f) == {X.const(34), X.const(36)}


def test_both_sides_of_a_branch_meet():
    f = flow(0x7100005F,                        # cmp w2, #0
             0x54000060,                        # b.eq +12
             0x52800440,                        # mov w0, #34
             0x14000002,                        # b +8
             0x52800480,                        # mov w0, #36
             0x94000100, RET)
    assert first_arg(f) == {X.const(34), X.const(36)}


def test_a_number_survives_a_loop_whose_way_in_is_read_first():
    """force_missions' helper: a block a later branch goes back to lost what it held, so 23 missions had no starter."""
    f = flow(0x52800440,                        # mov w0, #34
             0x7100005F,                        # cmp w2, #0          <- loop
             0x54000060,                        # b.eq out
             0x51000442,                        # sub w2, w2, #1
             0x17FFFFFD,                        # b loop
             RET)
    assert f.ret == frozenset({X.const(34)})


def test_an_argument_handed_on_is_still_the_argument():
    f = flow(0x94000100, RET)
    assert first_arg(f) == {("arg", 0)}


# ---- the ball save a virtual hands on ---------------------------------------------------------
ADJ = {212: {"name": "AD_MODE_PIKACHU_1_BALL_SAVE_TIMER", "default": 20, "min": 10, "max": 40},
       216: {"name": "AD_TEAM_ROCKET_MULTIBALL_1_BALL_SAVE_TIMER", "default": 20, "min": 10, "max": 40},
       233: {"name": "AD_MAGIKARP_MULTIBALL_BALL_SAVE_TIMER", "default": 25, "min": 5, "max": 40},
       7: {"name": "AD_REPLAY_SCORE", "default": 1, "min": 0, "max": 2}}


def _facts(**const):
    return {c: (None, [(k, 0x2000 + i, NS(calls=[]), (n, ("a64imm", 0x3000), [0x52800000]))])
            for i, (c, (k, n)) in enumerate(const.items())}


def test_only_a_virtual_that_mostly_names_ball_saves_is_one():
    facts = _facts(a=(100, 216), b=(100, 233), c=(100, 212), d=(100, 0))
    assert X.setting_slots(facts, ADJ) == {100}
    # a virtual whose numbers only happen to be settings' (a title number, a priority) is not
    assert X.setting_slots(_facts(a=(70, 216), b=(70, 3493), c=(70, 7), d=(70, 212)), ADJ) == set()
    assert X.setting_slots(_facts(a=(100, 216), b=(100, 233)), ADJ) == set()


def test_the_mode_gets_the_setting_as_a_row_shared_when_two_modes_use_it():
    rows = []
    m = NS(add=lambda *a: rows.append(a))
    fs = _facts(a=(100, 212))["a"][1]
    prog = NS(in_text=lambda va: False)
    X.setting_rows(prog, m, fs, {}, 0x9000, ADJ, {100}, {fs[0][1]: {"a", "b"}}, {"a", "b"})
    (key, value, kind, _words, klass, comment, shared), = rows
    assert (key, value, kind, klass, shared) == (
        "v100.adjustment", 20, ("adj", "AD_MODE_PIKACHU_1_BALL_SAVE_TIMER", 212), "adjustment", 2)
    assert "range 10..40" in comment


# ---- the words ------------------------------------------------------------------------------------
def _build(**starts):
    modes = {i: NS(cls=cls, name=cls[6:].title(), starts=lines) for i, (cls, lines) in enumerate(starts.values(), 1)}
    return NS(modes=modes)


def test_each_way_a_mode_starts_is_said_in_words():
    b = _build(a=("cmode_squirtle", ["start: v[50] of this mode called at 0x5e2f20, from a switch"]),
               b=("cmode_battle", ["start: v[50] of this mode called at 0x5c1e6c, picked by crule_areas"]),
               c=("cmode_yoda_4", ["start: v[30] of this mode called at 0x1,0x2, in cmode_yoda_4::v[4]"]),
               d=("cmode_catch", ["start: v[50] of this mode called at 0x3, in crule_area_discover::v[45]"]))
    assert [MH.start_words(b, b.modes[i]) for i in (1, 2, 3, 4)] == [
        ["Started by a playfield switch: the switch's own code starts it."],
        ["Picked by the game's Areas rule."],
        ["It starts itself: its own code decides when."],
        ["Started by the game's Area Discover rule (the code that counts its shots)."]]


def test_a_mode_started_by_another_of_its_class_does_not_start_itself():
    line = ["start: v[50] of this mode called at 0x3, in cmode_hunt::v[4]"]
    b = _build(a=("cmode_hunt", line), b=("cmode_hunt", line))
    assert MH.start_words(b, b.modes[1]) == ["Started by the game's own Hunt mode, while it runs."]


# ---- the real programs --------------------------------------------------------------------------------
#: how many of its modes each title names a starter for
WANT = {"pokemon_le": 25, "pokemon_pro": 25, "fallout_le": 11, "transformers_mtmte_le": 27, "star_wars_2025_le": 57,
        "star_wars_2025_pro": 57}


def _starts(text):
    out = collections.defaultdict(list)
    for mid, line in re.findall(r"^start (\d+) start: v\[\d+\] of this mode called at [0-9a-fx,]+, (.*)$", text, re.M):
        out[int(mid)].append(line)
    return out


def _check(game, text):
    st = _starts(text)
    assert len(st) >= WANT[game], (game, sorted(st))
    if game.startswith("pokemon"):
        for n in (10, 47, 48):
            assert st[n] == ["in crule_meowth_balloon::v[45]"]              # Team Rocket: the balloon
        for n in (20, 21, 22, 23):
            assert st[n] == ["from a switch"]                               # the team's feature
        for n in (41, 42, 43, 44, 49):
            assert st[n] == ["picked by crule_areas"]                       # the battles
        assert st[45] == ["in crule_area_discover::v[45]"]
        assert not st.get(50) and not st.get(51)                            # 0.88 never starts them: unsaid
        for mid, name in ((10, "TEAM_ROCKET_MULTIBALL_1"), (24, "MAGIKARP_MULTIBALL"), (30, "MODE_PIKACHU_1"),
                          (31, "MODE_PIKACHU_1")):
            assert re.search(r"^number %d v100\.adjustment \d+ adj AD_%s_BALL_SAVE_TIMER " % (mid, name), text, re.M)
    if game.startswith("star_wars"):
        classes = dict(re.findall(r"^mode (\d+) (\S+) ", text, re.M))
        assert len({classes[str(n)] for n in range(52, 60)}) == 8           # eight Vader modes, not one eight times
        assert st[25] == ["in crule_force_missions::v[6]"]


@pytest.mark.parametrize("game", sorted(WANT))
def test_the_shipped_table_names_what_starts_the_modes(game):
    text = next(e["table"] for e in shipped_reads.builds().values() if e["game"] == game)
    _check(game, text)
    assert M.parse(text)                                       # and the app reads it


PROGS = sorted(glob.glob(os.path.join(os.environ.get("PAD_S3_PROGRAMS") or "-", "*.elf")))


@pytest.mark.parametrize("path", PROGS)
def test_the_program_reads_the_same(path):
    from pinball_decryptor.plugins.stern import stock_reader
    game, ver = os.path.basename(path)[:-4].rsplit("-", 1)
    if game not in WANT:
        pytest.skip("not a C++ Spike 3 title")
    with open(path, "rb") as f:
        text = stock_reader.generate(f.read(), game, ver.replace("_", "."))[0]
    _check(game, text)
