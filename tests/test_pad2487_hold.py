"""PAD-2487: the game's own modes and multiballs are held off while a mode of ours runs (P-ROC titles), with a
stand-in game whose classes have the real games' names and methods."""
import importlib.util
import os
import re
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODES = os.path.join(ROOT, "tools", "spooky_emu", "modes")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


MK = _load("pad_mk_t2487", os.path.join(MODES, "mkspkmodes.py"))
GH = MK.GH


class _Sw:
    def __init__(self, name):
        self.name, self.number = name, 0


class _Mode(object):
    Game = 2

    def __init__(self, game=None, priority=0, mode_type=3):
        self.game = game

    def add_switch_handler(self, **k):
        pass

    def mode_tick(self):
        return None


class _Queue(list):
    def add(self, mode):
        self.append(mode)


class _Game:
    display_width, display_height = 1280, 720

    def __init__(self):
        self.switches = [types.SimpleNamespace(name=n, number=i) for i, n in enumerate(["lane", "scoop"])]
        self.player = types.SimpleNamespace(score=0)
        self.current_player_index, self.ball, self.game_tilted = 0, 1, False
        self.modes, self.state, self.lamps = _Queue(), {}, 0
        self.trough = types.SimpleNamespace(num_balls_in_play=1)
        self.sound = types.SimpleNamespace(sounds={})

    def current_player(self):
        return self.player

    def score(self, points):
        self.player.score += points

    def adjPlayerState(self, key, by):
        self.state[key] = self.state.get(key, 0) + by

    def update_lamps(self):
        self.lamps += 1


# ---- the games' classes, by the names the doors look for
def _cls(name, **body):
    return type(name, (object,), body)


BbqModeRamps, BbqModeLanes = _cls("BbqModeRamps"), _cls("BbqModeLanes")
MainMultiball, BonusMode = _cls("MainMultiball"), _cls("BonusMode")


class BbqModeQualifying(object):
    def __init__(self, game):
        self.game, self.mode_starting, self.mode_selected = game, False, 0
        self.MODE_GRID = ((BbqModeRamps(), "a"), (BbqModeLanes(), "b"))

    def is_mode_start_allowed(self):
        return True


class MainMultiballQualifying(object):
    def is_multiball_start_allowed(self):
        return True


class SideDish(object):
    def __init__(self, game):
        self.game, self.started = game, 0

    def start_sidedish_multiball(self):
        self.started += 1


class Challengers(object):
    def __init__(self):
        self.coma, self.ran, self.again = True, 0, []

    def is_meat_coma_qualified(self):
        return self.coma

    def delay_or_reset(self, delay, handler, name):
        self.again.append((delay, name))

    def queue_next_challenger(self, args=None):
        self.next_challenger_queued = False
        self.ran += 1


ORIG = dict((c, dict(c.__dict__)) for c in (BbqModeQualifying, MainMultiballQualifying, SideDish, Challengers))


@pytest.fixture(autouse=True)
def _doors_off():
    yield
    for c, d in ORIG.items():
        for k, v in d.items():
            if callable(v) and not k.startswith("__"):
                setattr(c, k, v)


def _rt(tmp_path, monkeypatch, *bodies, **kw):
    monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))
    pm = _load("pad_padmodes_proc_t2487", os.path.join(MODES, "proc", "padmodes_proc.py"))
    d = tmp_path / "m"
    d.mkdir()
    (d / "title.cfg").write_text("\n".join(GH.cfg_lines({"game": kw.get("game", "bbq")})) + "\n")
    for i, b in enumerate(bodies):
        (d / ("%d_m.mode" % (i + 1))).write_text("name = %s\nseconds = 30\npoints = 10\nshots = lane\n%s" % ("ABC"[i], b))
    game = _Game()
    modes, title = pm.load_modes(game, str(d))
    monkeypatch.setattr(pm, "panel_layer", lambda g, m, secs, scr=None: None)
    clock, balls = [1000.0], [1]
    monkeypatch.setattr(pm.time, "time", lambda: clock[0])
    monkeypatch.setattr(pm, "_balls_in_play", lambda g: balls[0])
    r = pm._runtime_class(_Mode)(game, modes, title)
    r.evt_game_starting()
    r.evt_ball_starting()
    r.clock, r.balls = clock, balls
    r.text = lambda: (tmp_path / "padmodes.log").read_text()
    return r


def _hit(r, name):
    r.pad_switch(_Sw(name))


def _rules(r, secs=0.2):
    r.clock[0] += secs
    r.pad_rules(r.clock[0])


# ------------------------------------------------------------------------------------------------ hold
def test_the_games_modes_do_not_start_while_ours_runs_and_do_again_after(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = scoop\n")
    g, a = r.game, r.pad_modes[0]
    q, mb, side = BbqModeQualifying(g), MainMultiballQualifying(), SideDish(g)
    assert q.is_mode_start_allowed() and mb.is_multiball_start_allowed()
    _hit(r, "scoop")
    assert a["running"]
    assert q.is_mode_start_allowed() is False and mb.is_multiball_start_allowed() is False
    side.start_sidedish_multiball()
    assert side.started == 0 and g.state["drop_sets_completed"] == -1         # the next drop bank earns it again
    assert r.text().count("A: the game's BbqModeRamps held off") == 1
    q.is_mode_start_allowed()
    assert r.text().count("A: the game's BbqModeRamps held off") == 1          # told once a run
    assert g.lamps == 1
    r.pad_stop(a, "time up")
    assert g.lamps == 2
    assert q.is_mode_start_allowed() and mb.is_multiball_start_allowed()
    side.start_sidedish_multiball()
    assert side.started == 1


def test_meat_coma_waits_the_way_the_game_waits(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = scoop\n")
    c = Challengers()
    _hit(r, "scoop")
    c.queue_next_challenger()
    assert c.ran == 0 and c.next_challenger_queued is True and c.again == [(0.1, "queue_challenger")]
    c.coma = False                              # a challenger is not one of the held ones
    c.queue_next_challenger()
    assert c.ran == 1


def test_ours_does_not_start_while_the_games_runs(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = scoop\n")
    a, lanes = r.pad_modes[0], BbqModeLanes()
    r.game.modes.add(BonusMode())               # not on the list: no matter
    r.game.modes.add(lanes)
    _hit(r, "scoop")
    assert not a["running"] and a["hits"] == 0 and "the game's BbqModeLanes is running" in r.text()
    r.game.modes.remove(lanes)
    _hit(r, "scoop")
    assert a["running"]


def test_a_mode_whose_intro_plays_counts_as_running(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = scoop\n")
    r.game.mode_BbqModeQualifying = q = BbqModeQualifying(r.game)
    q.mode_starting = True
    _hit(r, "scoop")
    assert not r.pad_modes[0]["running"]


def test_the_mode_queue_is_the_last_door(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = scoop\n")
    _hit(r, "scoop")
    r.game.modes.add(MainMultiball())
    r.game.modes.add(BonusMode())
    assert [type(m).__name__ for m in r.game.modes] == ["BonusMode"]


def test_multiballs_and_named_modes_can_be_let_through(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = scoop\nhold_multiballs = no\nallow_game_modes = BbqModeRamps\n")
    q, mb = BbqModeQualifying(r.game), MainMultiballQualifying()
    _hit(r, "scoop")
    assert mb.is_multiball_start_allowed() and q.is_mode_start_allowed()       # the arrow is on Ramps
    q.mode_selected = 1
    assert q.is_mode_start_allowed() is False                                 # and now on Lanes


@pytest.mark.parametrize("policy", ["ignore", "end"])
def test_the_other_two_policies_hold_nothing_off(tmp_path, monkeypatch, policy):
    r = _rt(tmp_path, monkeypatch, "start = scoop\ngame_modes = %s\n" % policy)
    a, q = r.pad_modes[0], BbqModeQualifying(r.game)
    _hit(r, "scoop")
    assert a["running"] and q.is_mode_start_allowed()
    r.game.modes.add(BbqModeRamps())
    _rules(r)
    assert a["running"] is (policy == "ignore")
    if policy == "end":
        assert "the game's BbqModeRamps started" in r.text()


# ------------------------------------------------------------------------------------------------ what was earned waits
def test_a_ball_waited_for_and_a_score_reached_wait_for_the_games_mode_to_end(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = lane\nstart_at = scoop\n", "start_score = 5000\n")
    a, b = r.pad_modes
    _hit(r, "lane")
    lanes = BbqModeLanes()
    r.game.modes.add(lanes)
    _hit(r, "scoop")
    assert a["pending"] and not a["running"]
    r.game.player.score = 6000
    _rules(r)
    assert not b["running"]
    r.game.modes.remove(lanes)
    _hit(r, "scoop")
    assert a["running"]
    _rules(r)
    assert b["running"]


def test_a_wizard_earned_by_the_games_modes_starts_when_the_last_one_ends(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start_all = BbqModeRamps, BbqModeLanes\n")
    a = r.pad_modes[0]
    _rules(r)
    for c in (BbqModeRamps, BbqModeLanes):
        md = c()
        r.game.modes.add(md)
        _rules(r)
        assert not a["running"]
        r.game.modes.remove(md)
        _rules(r)
    assert a["running"]


def test_multiball_end_waits_for_the_games_multiball_to_be_over(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start_on = multiball_end\n")
    a, mb = r.pad_modes[0], MainMultiball()
    r.game.modes.add(mb)
    r.balls[0] = 2
    _rules(r)
    _rules(r, 0.6)
    r.balls[0] = 1
    _rules(r)
    assert not a["running"]
    r.game.modes.remove(mb)
    _rules(r)
    assert a["running"]


def test_a_mode_of_ours_still_takes_a_game_modes_place(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = scoop\n", "in_place_of = BbqModeRamps\n")
    q = BbqModeQualifying(r.game)
    _hit(r, "scoop")
    assert q.is_mode_start_allowed()            # the game goes on to it, and ours takes it there
    r.game.modes.add(BbqModeRamps())
    assert r.pad_modes[1]["running"] and not r.game.modes
    q.mode_selected = 1
    assert q.is_mode_start_allowed() is False


def test_a_title_without_a_list_holds_nothing(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = scoop\n", game="nothing_such")
    r.game.modes.add(BbqModeRamps())
    _hit(r, "scoop")
    assert r.pad_modes[0]["running"]


# ------------------------------------------------------------------------------------------------ the table
def _ports():
    for d in ("tools/spooky_emu/modes/ports", "tools/proc_modes/ports"):
        for f in sorted(os.listdir(os.path.join(ROOT, d))):
            if f.endswith(".json"):
                yield os.path.join(ROOT, d, f)


#: modes these two make while the game runs, so the port's list (read from the files) has not got them
RUN_TIME = {"halloween_78": {"wizardMode", "TheNight", "firstkillMode"},
            "ultraman": {"wizardMode", "UltraBrothers", "Neronga"}}


def test_every_held_name_is_one_the_port_has():
    seen, newest = set(), {}
    for f in _ports():      # an older build can lack a mode a newer one has: the runtime skips it (pad_hold.gd)
        port = MK.load_port(f)
        newest[port["game"]] = max(newest.get(port["game"], ""), str(port.get("version")))
    for f in _ports():
        port = MK.load_port(f)
        if port["engine"] == "godot" and str(port.get("version")) != newest[port["game"]]:
            continue
        if not GH.offered(port):
            assert GH.why_not(port)
            continue
        seen.add(port["game"])
        if port["game"] in ("legends_of_valhalla", "big_lebowski"):     # the names are its flags, or families
            continue
        if port["game"] == "evil_dead":         # its port lists none: they are the titles of its mode classes
            continue
        have = {re.sub(r"<[^>]+>", "", n) for n in port.get("game_modes") or ()} | RUN_TIME.get(port["game"], set())
        assert [n for n in GH.names(port) if n not in have and not n.startswith("Film")] == [], f
    assert seen and seen <= set(GH.HOLDS)


def test_every_door_leads_to_a_name_on_the_list():
    ho = _load("pad_padhold_t2487", os.path.join(MODES, "proc", "padhold_proc.py"))
    for game, doors in ho.GATES.items():
        known = set(GH.names({"game": game}))
        for cls, meth, names, how in doors:
            assert callable(how) or how in ("no", "skip", "intro")
            if not callable(names):
                assert set(names) <= known, (game, cls, meth)
    assert set(ho._TENTS) <= set(GH.names({"game": "oktoberfest"}))


def test_the_godot_hold_has_a_door_for_every_name_on_the_lists():
    src = open(os.path.join(MODES, "godot", "pad_hold.gd"), encoding="utf-8").read()
    toons = set(re.findall(r'"(\w+)"', re.search(r"const TOONS := \[(.*?)\]", src, re.S).group(1)))
    for game in ("dune", "winchester", "labyrinth", "legends_of_tera"):
        body = re.search(r'^\t"%s": \{(.*?)^\t\}' % game, src, re.S | re.M).group(1)
        named = set(re.findall(r'"(\w+)"', " ".join(re.findall(r"\[(.*?)\]", body, re.S))))
        if game == "legends_of_tera":
            named |= toons
        assert named == set(GH.names({"game": game})), game


@pytest.mark.parametrize("game, src", [("halloween_78", "pc"), ("ultraman", "pc"), ("texas_chainsaw", "pc"),
                                       ("evil_dead", "ed"), ("beetlejuice", "bj"), ("scooby_doo", "scooby")])
def test_the_unity_hold_has_a_door_for_every_name_on_the_lists(game, src):
    with open(os.path.join(MODES, "unity", "hold_%s.cs" % src), encoding="utf-8-sig") as f:
        text = f.read()
    missing = [n for n in GH.names({"game": game}) if '"%s"' % n not in text and not re.search(
        r'"[^"\n]*(?:^|, ?|")%s(?:"|, ?)' % re.escape(n), text)]
    assert missing == []


def test_pinheck_holds_all_of_its_modes_or_none():
    ph = _load("pad_pinheck_t2487", os.path.join(MODES, "pinheck", "pinheck.py"))
    hooks = _load("pad_pinheck_hooks_t2487", os.path.join(MODES, "pinheck", "hooks.py"))
    ports = [MK.load_port(f) for f in _ports()]
    ports = [p for p in ports if p["engine"] == "pinheck"]
    assert sorted(set(p["game"] for p in ports)) == sorted(GH.WHOLE)
    for port in ports:
        assert "game_modes" not in MK.keys_not_here(port)
        for k in ("hold_multiballs", "allow_game_modes"):
            assert k in MK.keys_not_here(port) and "holds off all of them" in MK.why_not(k, port)
        t = hooks.HOOKS[port["prg"]]
        assert t["hold_status"] and t["hold_kind"] == ("enable" if port["game"] == "rob_zombie" else "mode")
        assert ph.runtime(port["prg"])[1]["gate"]


PB = os.path.join(ROOT, "tools", "pb_modes")
PB_PORTS = sorted(f[:-5] for f in os.listdir(os.path.join(PB, "ports")) if f.endswith(".json"))


def _pb(label):
    import json
    with open(os.path.join(PB, "ports", label + ".json"), encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def pbm():
    sys.path.insert(0, PB)
    try:
        import mkpbmodes
        import pbdoors
        yield mkpbmodes, pbdoors
    finally:
        sys.path.remove(PB)


@pytest.mark.parametrize("label", PB_PORTS)
def test_every_pinball_brothers_name_has_a_door_and_a_running_check(label):
    port = _pb(label)
    names = set(GH.names(port))
    doors, runs = port["hold_doors"], port["hold_running"]
    assert {d[0] for d in doors} - {""} == names
    assert {r[0] for r in runs} <= names
    # a mystery, a collect or a magic trick is over as soon as it is given: nothing of it runs
    assert names - {r[0] for r in runs} <= {"mystery", "mother", "magic", "mc1", "mc2", "mc3", "mc4", "song_mode",
                                            "chance"}
    for name, kind, at, length, fix, code in doors:
        assert kind in ("ask", "may", "start", "again", "busy", "no") and int(at, 16) > 0x10000
        assert len(code) == 2 * length and 5 <= length <= 24 and fix + 4 <= length      # room for the jump, copied whole
        assert (name == "") == (kind == "again")
        if kind in ("busy", "no"):
            assert code.startswith("e8") and length == 5
    spots = sorted((int(d[2], 16), d[3]) for d in doors)
    assert all(a + n <= b for (a, n), (b, _) in zip(spots, spots[1:]))                  # no two share a byte


def test_the_pinball_brothers_runtime_has_room_for_every_door():
    src = open(os.path.join(ROOT, "tools", "padvm", "pb_hold.h"), encoding="utf-8").read()
    doors, names = (int(re.search(r"#define %s (\d+)" % k, src).group(1)) for k in ("PH_DOORS", "PH_NAMES"))
    for label in PB_PORTS:
        port = _pb(label)
        assert len(port["hold_doors"]) <= doors
        assert len(GH.names(port)) <= names and len(port["hold_running"]) <= names


def test_what_a_pinball_brothers_mode_holds(pbm):
    mk, _doors = pbm
    port = _pb("queen-2.1G")
    names = [ln.split(" ", 2)[2] for ln in mk.hold_lines(port) if ln.startswith("holdname ")]
    assert set(names) == set(GH.names(port))

    def of(**m):
        lines = dict(ln.split(" ", 1) for ln in mk.hold_of(m, port))
        got = {k: {n for i, n in enumerate(names) if int(lines.get(k, "0"), 16) >> i & 1} for k in ("minds", "holds")}
        return got["minds"], got["holds"], lines.get("yields", "0") == "1"

    all_, multi = set(names), set(GH.HOLDS["queen"]["multiballs"])
    assert of() == (all_, all_, False)
    assert of(hold_multiballs="no")[1] == all_ - multi
    assert of(allow_game_modes="frenzy")[1] == all_ - {"frenzy"}
    assert of(game_modes="end") == (all_, set(), True)
    assert of(game_modes="ignore") == (set(), set(), False)


# ------------------------------------------------------------------ the Modes tab's rows
def _tabs():
    from pinball_decryptor.plugins import padrules_modes, proc_modes
    from pinball_decryptor.plugins.bof import custom_modes as bof
    from pinball_decryptor.plugins.pb import custom_modes as pb
    from pinball_decryptor.plugins.spooky import custom_modes as spooky
    ours = [spooky, pb, bof, proc_modes.maker("ap"), proc_modes.maker("dp")]
    return ours, [padrules_modes.maker(k) for k in padrules_modes.MAKERS]


def _rows(tab, port):
    from pinball_decryptor.plugins import game_modes_form as GF
    return tuple(k for _g, ks in tab.form_groups(port) for k in ks if k in GF.KEYS)


def test_every_title_offers_the_rows_its_game_can_honour():
    from pinball_decryptor.plugins import game_modes_form as GF
    ours, blind = _tabs()
    cannot = set()
    for tab in ours:
        for t in tab.titles():
            port = tab.load_port(t["label"])
            if not GH.offered(port):
                assert _rows(tab, port) == (), t["label"]
                cannot.add(port["game"])
                continue
            whole = t["label"].split("-")[0] in GH.WHOLE
            assert _rows(tab, port) == (GF.KEYS[:1] if whole else GF.KEYS), t["label"]
            assert bool(tab.names_for(port, "held")) != whole, t["label"]
    # PAD-2516: Alice's modes run on the rules engine, which can't see the game's own; Bon Jovi's songs have to run
    assert cannot == {"AAIW", "bonjovi"}
    for tab in blind:                                   # these can't see the game's own modes
        for t in tab.titles():
            assert _rows(tab, tab.load_port(t["label"])) == (), t["label"]


def test_the_rows_have_plain_words_for_every_choice():
    from pinball_decryptor.plugins import game_modes_form as GF
    meta = {"label": "x", "kind": "hold_policy", "choices": [], "default": "hold"}
    f = GF.field("game_modes", meta)
    assert f["kind"] == "choice" and f["choices"] == ["hold", "end", "ignore"]
    assert all(c in f["words"] for c in f["choices"] + ["pause"])
    assert GF.field("game_modes", meta, hold=False)["help"] == GF.HELP_NO_HOLD
    assert GF.field("allow_game_modes", meta)["kind"] == "held_names"
    assert GF.field("points", meta) is meta


def test_the_parity_table_ticks_the_makers_that_hold():
    parity = _load("pad_parity_t2487", os.path.join(ROOT, "scripts", "parity.py"))
    assert any(row[0] == "Hold off the game's own modes" for row in parity.CORE_ROWS)
    with open(os.path.join(ROOT, "docs", "guide", "parity.md"), encoding="utf-8") as f:
        text = f.read()
    assert "**Hold off the game's own modes** (CGC, Pedretti, Spike 1)" in text
