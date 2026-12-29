"""PAD-2630: a mode from a sentence on every maker with a Modes tab, not Stern's Spike 2 and 3 alone. The model's answers
are typed in here; tests/test_pad2607_mode_writer.py has the sentences themselves."""
import os
import re
import shutil
import subprocess
import sys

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


# ---- the New mode window's side ------------------------------------------------------------------------------------
#: maker and era in the app -> its page's prefix, and what of its titles has a box
PAGES = [("jjp", None, "jjp"), ("spooky", None, "spk"), ("bof", None, "bof"), ("pb", None, "pb"), ("ap", None, "apm"),
         ("dp", None, "dpm"), ("stern", "spike1", "s1m"), ("cgc", None, "cgm"), ("pedretti", None, "pgm")]


def _open_title(w, monkeypatch, key, tmp_path, n=0):
    """The page of the *n*-th title that has shots, its label."""
    labels = [t["label"] for t in MODS[key].titles() if t.get("can_run", True)
              and _shots(MW.Card(key, MODS[key], t["label"]))]
    label, svc = labels[n % len(labels)], w.window.service("modes")
    image = tmp_path / "card.img"
    image.write_bytes(b"")
    monkeypatch.setattr(MODS[key], "label_for_card", lambda _p, *_a, **_k: label)
    monkeypatch.setattr(svc, "_%s_card" % key, lambda: str(image))
    w.run(getattr(svc, key + "_refresh"))
    return svc, label


def _answer(monkeypatch, lines, gate=None):
    monkeypatch.setattr(mode_writer, "problem", lambda: "")
    monkeypatch.setattr(mode_writer, "download_size", lambda: 0)
    monkeypatch.setattr(mode_writer, "ensure", lambda *_a: "")
    real = MW.Card.write

    def write(self, text, on_text=None, cancel=None, run=None, trace=None):
        if gate:
            gate.wait(20)
        return real(self, text, on_text, cancel, lambda *_a: lines, trace)
    monkeypatch.setattr(MW.Card, "write", write)


def _finish(w, svc):
    job = svc._mw_job
    if job:
        job["thread"].join(30)
    w.drain()
    return w.state("modes")["words"]


@pytest.fixture(autouse=True)
def _any_machine(monkeypatch):
    monkeypatch.setattr("pinball_decryptor.webui.emulate_jjp_core.platform_ok", lambda: True)


@pytest.mark.parametrize("mfr, era, key", PAGES)
def test_the_box_makes_a_mode_on_every_makers_page(mfr, era, key, tmp_path, monkeypatch):
    from tests.webui_harness import web_app
    built = []
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        assert mode_writer.offered(w.window.current_mfr)
        svc, label = _open_title(w, monkeypatch, key, tmp_path)
        monkeypatch.setattr(svc, "jjp_build_code", lambda *_a: built.append(1), raising=False)
        card = MW.Card(key, MODS[key], label)
        a = _shots(card)[0]
        _answer(monkeypatch, "NAME Quick Shot\nTIME 30\nSTART %s x1\nON %s: score 5000000" % (card.start_shot(card.taken()), a))
        assert w.call("modes.words_open") is True
        box = w.state("modes")["words"]
        assert box["offered"] and box["form"] == (not card.blocks) and box["example"]
        before = set(card.mod.mode_files(label))
        assert w.call("modes.words_start", "30 seconds, the %s scores 5 million" % a.lower(), "") is True
        done = _finish(w, svc)
        assert done["state"] == "made", done
        fn, = set(card.mod.mode_files(label)) - before
        page = w.state("modes")[key]
        assert page["open"] == fn and done["name"] == card.mod.read_mode(label, fn)["name"]
        assert card.mod.read_mode(label, fn)["seconds"] == "30"
        assert bool(built) == (key == "jjp")


def test_a_part_it_cannot_do_makes_no_mode(tmp_path, monkeypatch):
    from tests.webui_harness import web_app
    with web_app(tmp_path, mfr="stern", era="spike1") as w:
        svc, label = _open_title(w, monkeypatch, "s1m", tmp_path)
        card = MW.Card("s1m", MODS["s1m"], label)
        a = _shots(card)[0]
        _answer(monkeypatch, "NAME Hurry\nTIME 30\nSTART %s x1\nON %s: score 5000000 falling" % (card.start_shot(card.taken()), a))
        before = card.mod.mode_files(label)
        w.call("modes.words_open")
        w.call("modes.words_start", "a 30 second hurry-up on the %s worth 5 million" % a.lower(), "")
        done = _finish(w, svc)
        assert done["state"] == "missing" and done["missing"] == ["A mode on this game can't count points down."]
        assert card.mod.mode_files(label) == before


def test_a_shake_the_game_has_not_is_said_as_that():
    key, label = next((k, lb) for k, lb in TITLES if k == "jjp" and _shots(MW.Card(k, MODS[k], lb)))
    card = MW.Card(key, MODS[key], label)
    said = "NAME Frenzy\nTIME 35\nON every shot: score 100000"
    made, missing, _notes = card.write("every shot scores 100k and shakes the machine", run=lambda *_a: said)
    assert made is None and missing == ["A mode on this game can't shake the cabinet."]


def test_another_game_picked_meanwhile_gets_no_mode(tmp_path, monkeypatch):
    import threading
    from tests.webui_harness import web_app
    with web_app(tmp_path, mfr="pb") as w:
        svc, label = _open_title(w, monkeypatch, "pb", tmp_path)
        card, gate = MW.Card("pb", MODS["pb"], label), threading.Event()
        a = _shots(card)[0]
        _answer(monkeypatch, "NAME Quick\nTIME 30\nSTART %s x1\nON %s: score 5000000" % (card.start_shot(card.taken()), a), gate)
        w.call("modes.words_open")
        w.call("modes.words_start", "30 seconds, the %s scores 5 million" % a.lower(), "")
        _svc, other = _open_title(w, monkeypatch, "pb", tmp_path, 1)
        assert other != label
        before = card.mod.mode_files(label), card.mod.mode_files(other)
        gate.set()
        done = _finish(w, svc)
        assert done["state"] == "missing" and "Write it again" in done["missing"][0]
        assert (card.mod.mode_files(label), card.mod.mode_files(other)) == before


def test_no_title_no_box(tmp_path):
    from tests.webui_harness import web_app
    with web_app(tmp_path, mfr="spooky") as w:
        assert w.call("modes.words_open") is False and w.state("modes")["words"] is None


# ---- played by what the games run ----------------------------------------------------------------------------------
needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"), reason="needs gcc on Linux")


def _made(key, label, said, lines):
    """A mode of the sentence with {a} {b} {c} filled in, saved -> (card, its file, the switches of the shots)."""
    card = MW.Card(key, MODS[key], label)
    names = _shots(card)
    at = dict(zip("abc", (n.lower() for n in names)), **dict(zip("ABC", names)))
    made, missing, _notes = card.write(said.format(**at), run=lambda *_a: lines.format(**at))
    assert made, missing
    return card, card.save("Played", made), [card.shots[W.Shots(list(card.shots)).real[n]] for n in names]


@needs_gcc
@pytest.mark.parametrize("key, label", [(k, lb) for k, lb in TITLES if k in ("s1m", "cgm", "pgm")])
def test_a_form_mode_pays_what_the_sentence_says(key, label, tmp_path):
    """The rules core of Spike 1, Chicago Gaming and Pedretti (tools/padvm/padrules.h) plays the form."""
    from pinball_decryptor.core import padrules
    if not _shots(MW.Card(key, MODS[key], label)):
        return
    card, fn, (a, b, c) = _made(key, label, "hit the {a} twice to start, 45 seconds, the {b} scores 500,000 and the {c} 1 million",
                                "NAME Played\nTIME 45\nSTART {A} x2\nON {B}: score 500000\nON {C}: score 1000000")
    folder, port = card.mod.title_dir(label), card.port
    for other in card.mod.mode_files(label):
        if other != fn:
            card.mod.delete_mode(label, other)
    modes, problems = padrules.check(folder, port)
    assert not problems, problems
    port = padrules.checked_port(port)
    ids = port["switch_ids"]
    from tests.test_pad2162_padrules import _run
    out = _run(tmp_path, padrules.data_h(modes, port),
               "gs\nbs\nt 1000\nsw {b}\nt 2000\nsw {a}\nt 3000\nsw {a}\nt 4000\nsw {b}\nt 5000\nsw {c}\nt 6000\n"
               "sw {b}\nt 60000\nsw {c}\nt 61000\n".format(a=ids[a], b=ids[b], c=ids[c]))
    assert [ln for ln in out if ln.startswith("award")] == ["award 500000", "award 1000000", "award 500000"], out


PROC = [(k, lb) for k, lb in TITLES if k in ("spk", "apm", "dpm") and (MODS[k].load_port(lb) or {}).get("engine") == "proc"
        and MW.Card(k, MODS[k], lb).blocks]


@pytest.mark.parametrize("key, label", PROC)
def test_a_blocks_mode_plays_in_the_proc_games_player(key, label):
    """Spooky's, American Pinball's and Dutch Pinball's block player (tools/spooky_emu/modes/proc/padblocks_proc.py):
    the first shot pays each time, the second only on its third hit, and that one ends the mode."""
    from tests import test_pad2369_blocks_everywhere as B
    card, fn, (a, b, _c) = _made(key, label, "25 second mode, the {a} scores 1 million, the third {b} ends it with 3 million",
                                 "NAME Played\nTIME 25\nSTART {A} x1\nON {A}: score 1000000\nON {B} #3: score 3000000, end mode")
    ended = []

    class Host(B.StandIn):
        def award(self, n):
            self.calls.append(("award", n))
            return n

        def end(self, m, *a):
            ended.append(m["name"])
            m["running"] = 0

    m = {"name": "T", "running": 0, "seconds": 25, "left": 25, "total": 0, "file": fn,
         "blocks": B.PBK.Program("\n".join(B.SB.blk_lines(card.mod.read_blocks(label, fn), card.port)))}
    host = Host()
    player = B.PBK.Player(host, [m])
    B._run(player, m)
    for shot in (a, b, a, b, b):
        assert not ended
        player.switch(shot, {fn: True})
    assert [c[1] for c in host.calls if c[0] == "award"] == [1000000, 1000000, 3000000]


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("g++"), reason="needs g++ on Linux")
def test_every_rule_builds_as_a_jersey_jack_mode(tmp_path):
    from pinball_decryptor.plugins.jjp import block_modes as JB
    inc = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "jjp_emu", "modes", "sdk")
    label = next(lb for k, lb in TITLES if k == "jjp" and _shots(MW.Card(k, MODS[k], lb)))
    card = MW.Card("jjp", MODS["jjp"], label)
    for i, rule in enumerate(RULES):
        made, _missing, _notes, _need = _write(card, rule)
        if made:
            src = tmp_path / ("r%d.cpp" % i)
            src.write_text(JB.to_cpp(made["program"], "R%d" % i, "r%d" % i), encoding="utf-8")
            r = subprocess.run(["g++", "-std=c++11", "-fsyntax-only", "-I", inc, str(src)],
                               capture_output=True, text=True)
            assert r.returncode == 0, (rule, r.stderr[:2000])


def test_the_new_mode_step_draws_before_the_sentence_state_is_there():
    """The state's ``words`` comes after the step is first drawn: read bare, the step threw and stayed on the tiles."""
    tabs = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pinball_decryptor", "webui", "static", "js", "tabs")
    for name in ("modes_jjp.js", "modes_new.js"):
        with open(os.path.join(tabs, name), encoding="utf-8") as f:
            assert not re.findall(r"\bs\.words\.\w+", f.read()), name
