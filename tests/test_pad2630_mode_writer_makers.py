"""PAD-2630: a mode from a sentence on every maker with a Modes tab, not Stern's Spike 2 and 3 alone. The model's answers
are typed in here; tests/test_pad2607_mode_writer.py has the sentences themselves."""
import re

import pytest

from pinball_decryptor.core import mode_shots, mode_writer
from pinball_decryptor.core import mode_words as W
from pinball_decryptor.plugins import mode_from_words as MW

ENVS = "JJP SPOOKY PB BOF AP DP S1M CGM PGM".split()


def _modules():
    from pinball_decryptor.plugins import padrules_modes, proc_modes
    from pinball_decryptor.plugins.bof import custom_modes as bof
    from pinball_decryptor.plugins.jjp import custom_modes as jjp
    from pinball_decryptor.plugins.pb import custom_modes as pb
    from pinball_decryptor.plugins.spooky import custom_modes as spk
    return {"jjp": jjp, "spk": spk, "bof": bof, "pb": pb, "apm": proc_modes.maker("ap"), "dpm": proc_modes.maker("dp"),
            "s1m": padrules_modes.maker("s1m"), "cgm": padrules_modes.maker("cgm"), "pgm": padrules_modes.maker("pgm")}


MODS = _modules()
TITLES = [(k, t["label"]) for k, m in MODS.items() for t in m.titles()]


@pytest.fixture(autouse=True)
def _folders(tmp_path, monkeypatch):
    for k in ENVS:
        monkeypatch.setenv("PAD_%s_MODES_DIR" % k, str(tmp_path / k.lower()))


def _shots(card):
    """Three shots a sentence can name, by what the player calls them."""
    s = W.Shots(list(card.shots))
    names = [n for n in s.aimed() if not re.search(r"\d", n) and len(s.words[n]) > 1 and s.matching(s.words[n])[0] == [n]]
    return names[:3] if len(names) > 2 else None


#: (sentence, the lines the model writes, what the mode needs beyond a form's own: "" plays on every game)
RULES = {
    "each": ("30 seconds, the {a} scores 5 million and the {b} scores 200k",
             "NAME X\nTIME 30\nSTART {A} x1\nON {A}: score 5000000\nON {B}: score 200000", ""),
    "third": ("hit the {a} twice to start, no timer, the third {a} scores 9 million and ends it",
              "NAME X\nTIME 0\nSTART {A} x2\nON {A} #3: score 9000000, end mode", ""),
    "ends": ("30 seconds, the {a} is 100k, the {b} is 2 million and ends the mode",
             "NAME X\nTIME 30\nSTART {A} x1\nON {A}: score 100000\nON {B}: score 2000000, end mode", ""),
    "every": ("20 seconds, every shot is 50k, start it with the {c}",
              "NAME X\nTIME 20\nSTART {C} x1\nON any shot: score 50000", ""),
    "grow": ("25 seconds, the {a} scores 1 million and grows by 1 million each time",
             "NAME X\nTIME 25\nSTART {A} x1\nON {A}: score 1000000 growing by 1000000", ""),
    "save": ("30 seconds with a 15 second ball save, the {a} scores 1 million",
             "NAME X\nTIME 30\nSTART {A} x1\nON start: ball save 15\nON {A}: score 1000000", "save"),
    "hurry": ("a 30 second hurry-up on the {a} worth 5 million",
              "NAME X\nTIME 30\nSTART {A} x1\nON {A}: score 5000000 falling, end mode", "blocks"),
    "all": ("40 seconds, make the {a}, the {b} and the {c} once each for 10 million",
            "NAME X\nTIME 40\nSTART {A} x1\nON all of {A} + {B} + {C}: score 10000000, end mode", "blocks"),
    "order": ("50 seconds, the {a} then the {b} then the {c} for 6 million",
              "NAME X\nTIME 50\nSTART {A} x1\nON in order {A} > {B} > {C}: score 6000000, end mode", "blocks"),
    "last": ("30 seconds, the {a} is 1 million but 4 million in the last 5 seconds",
             "NAME X\nTIME 30\nSTART {A} x1\nON {A} before 5 seconds left: score 1000000\n"
             "ON {A} after 5 seconds left: score 4000000", "blocks"),
    "add": ("30 seconds, the {a} scores 1 million and adds 5 seconds",
            "NAME X\nTIME 30\nSTART {A} x1\nON {A}: score 1000000, add 5 seconds", "blocks"),
    "say": ('30 seconds, the {a} scores 1 million and show "NICE" when it starts',
            'NAME X\nTIME 30\nSTART {A} x1\nON start: say "NICE"\nON {A}: score 1000000', "say"),
    "balls": ("hit the {a} to start a 2 ball multiball where the {b} is worth 400k, no timer",
              "NAME X\nTIME 0\nSTART {A} x1\nON start: multiball 2\nON {B}: score 400000", "multiball"),
}


def _write(card, rule):
    said, lines, need = RULES[rule]
    a, b, c = _shots(card)
    said = said.format(a=a.lower(), b=b.lower(), c=c.lower())
    return card.write(said, run=lambda *_a: lines.format(A=a, B=b, C=c)) + (need,)


@pytest.mark.parametrize("key, label", TITLES)
def test_only_what_a_ball_can_hit_has_a_name(key, label):
    mod = MODS[key]
    switches = mod.names_for(mod.load_port(label) or {}, "switches")
    said = mode_shots.spoken(switches)
    assert len(set(said.values())) == len(said) and set(said.values()) <= set(switches)
    for name in said:
        assert not re.search(r"(?i)\b(coin|trough|tilt|button|service|door switch|eos)\b", name), name
        assert name[:1].isupper() or name[:1].isdigit(), name
        assert W.Shots([name]).labels or not re.search("[a-z]{3}", name.lower()), name


@pytest.mark.parametrize("key, label", TITLES)
def test_every_rule_makes_a_mode_the_games_own_check_takes(key, label):
    card = MW.Card(key, MODS[key], label)
    if not card.shots:
        made, missing, _notes = card.write("30 seconds, the left ramp scores 5 million")
        assert made is None and missing == ["This game has no named shots a mode can use."]
        return
    assert _shots(card), "no three shots to name: %s" % sorted(card.shots)
    can = card.can()
    before = card.mod.mode_files(label)
    for rule in RULES:
        made, missing, _notes, need = _write(card, rule)
        plays = not need or need in can or (need == "blocks" and card.blocks)
        if not plays:
            assert made is None and missing and missing[0].startswith("A mode on this game can't "), (rule, missing)
            continue
        assert made, (rule, missing)
        fn = card.save("Rule %s" % rule, made)          # raises what the game's own check says
        got = card.mod.read_mode(label, fn)
        assert got["name"] == "Rule %s" % rule
        assert (made["program"] is not None) == card.blocks
        card.mod.delete_mode(label, fn)
    assert card.mod.mode_files(label) == before
