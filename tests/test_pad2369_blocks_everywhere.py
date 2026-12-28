"""PAD-2369: every maker's games run the Blocks editor's blocks, or the palette says why one is left out."""
import glob
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "jjp_emu"))

from pinball_decryptor.plugins.jjp import block_modes as J  # noqa: E402
from tests.test_pad2039_spooky_blocks import standin, godot  # noqa: E402,F401

JJP_PORTS = os.path.join(ROOT, "tools", "jjp_emu", "modes", "ports")


def _read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


def _port(name):
    with open(os.path.join(JJP_PORTS, name + ".json"), encoding="utf-8") as f:
        return json.load(f)


def num(v):
    return {"k": "num", "v": v}


def prog(*do, **kw):
    return dict({"v": 1, "vars": [], "scripts": [{"hat": {"kind": "mode_start"}, "do": list(do)}]}, **kw)


# ------------------------------------------------------------ Jersey Jack
def test_a_jersey_jack_mode_draws_shows_the_gauge_the_number_and_online_counts():
    p = prog({"op": "show", "show": "burst"}, {"op": "show", "show": "burst"}, {"op": "show", "show": "sparkle"},
             {"op": "game_show", "name": "proc_leff_power_hit"}, {"op": "hud_gauge", "value": num(3), "count": 5},
             {"op": "hud_progress", "value": num(1234567)}, {"op": "online_add", "count": "rescued", "by": num(1)})
    assert J.problems(p, {"kit": "jjp", "game_shows": [{"name": "proc_leff_power_hit"}]}) == []
    c = J.to_cpp(p)
    assert c.count("static const struct jm_show_step jb_fx") == 2, "the same ready-made show makes one table"
    for call in ('jm_show(jb_fx0, ', 'jm_show(jb_fx1, ', 'jm_game_show("proc_leff_power_hit");', ", 5, 0xff7800);",
                 "jm_progress(", 'jm_online_add("rescued", '):
        assert call in c, call


def test_jersey_jack_says_what_is_wrong_with_these_blocks():
    out = " ".join(J.problems(prog({"op": "game_show", "name": "nope"}, {"op": "hud_gauge", "value": num(1), "count": 40},
                                   {"op": "online_add", "count": "a b", "by": num(1)}), {"kit": "jjp"}))
    assert "no light show of its own called nope" in out and "1 to 12 pips" in out and "online count" in out


def test_the_palette_offers_a_game_show_only_where_one_is_proven():
    gnr, wonka = _port("GunsNRoses-v03.03"), _port("Wonka-v03.03")
    assert "game_show" in J.catalogue(gnr)["ops"] and "game_show" not in J.catalogue(wonka)["ops"]
    assert {"show", "hud_gauge", "hud_progress", "online_add"} <= set(J.catalogue(wonka)["ops"])


def test_the_show_engine_and_the_editor_agree_on_their_numbers():
    h = _read("tools", "jjp_emu", "blkshow.h")
    got = [w.lower() for w in re.findall(r"\bBS_([A-Z_]+)", h[h.index("enum"):h.index("}", h.index("enum"))])]
    long = {"chase_ring": "chase", "fade_out": "fade"}               # the C names of two of them
    assert [long.get(w, w) for w in got] == list(J.FX_ORDER) + ["count"]
    from pinball_decryptor.plugins.jjp import custom_modes as JC
    assert "blkshow.h" in [os.path.basename(p) for p in JC.runtime_sources()]


def test_lamp_places_are_the_ones_on_the_playfield():
    import jjpport
    dev = {"lamps": [{"symbol": "lp_a", "placed": True, "x_in": 10.05, "y_in": 23.0},
                     {"symbol": "lp_back", "placed": True, "x_in": 1.0, "y_in": -6.0},
                     {"symbol": "lp_none", "placed": False, "x_in": 0, "y_in": 0},
                     {"symbol": "lp_other", "placed": True, "x_in": 1.0, "y_in": 1.0}]}
    assert jjpport.lamp_places(dev, ["lp_a", "lp_back", "lp_none"]) == {"lp_a": [150, 300]}
    p = jjpport.add_shows({"game": "X", "lamps": []}, old={"game_shows": ["s"], "lamp_xy": {"lp_a": [1, 2]}})
    assert p["game_shows"] == ["s"] and p["lamp_xy"] == {"lp_a": [1, 2]}, "a rebuilt report keeps what a game proved"


@pytest.mark.parametrize("name", [os.path.basename(f)[:-5] for f in glob.glob(os.path.join(JJP_PORTS, "*.json"))
                                  if ".live." not in f])
def test_a_ports_lamp_places_name_its_own_lamps(name):
    p = _port(name)
    xy = p.get("lamp_xy") or {}
    assert set(xy) <= set(p.get("lamps") or ())
    assert all(0 <= x <= 320 and 0 <= y <= 620 for x, y in xy.values())


def test_the_light_shows_page_draws_jersey_jacks_lamps():
    from pinball_decryptor.webui.modes_jjp import JjpModesMixin, CM
    tab = JjpModesMixin.__new__(JjpModesMixin)
    label = next(lb for lb in CM.port_labels() if "GunsNRoses" in lb) if hasattr(CM, "port_labels") else "GunsNRoses-v03.03"
    tab._jjp_label = label
    pf = tab.jjp_blocks_playfield()
    assert len([i for i in pf["inserts"] if not i.get("sw")]) > 300 and pf["why_lights"] == "The game's lights at their places."


# ------------------------------------------------------------ Pinball Brothers
sys.path.insert(0, os.path.join(ROOT, "tools", "pb_modes"))
import pbblocks as PBB  # noqa: E402


def _pb(name):
    with open(os.path.join(ROOT, "tools", "pb_modes", "ports", name + ".json"), encoding="utf-8") as f:
        return json.load(f)


def _var_prog(*do):
    return {"v": 1, "vars": [{"name": "g", "reset": "mode"}], "scripts": [
        {"hat": {"kind": "var_changed", "var": "g", "test": "is", "value": 3, "when": "any"}, "do": list(do)}]}


def test_a_pinball_brothers_flippers_block_writes_the_flipper_buttons_without_a_menu():
    """Predator's runtime finds the flippers' drivers by their buttons: with none written it switched nothing off."""
    port = _pb("predator-1.0.1")
    lines = PBB.cfg_lines(_var_prog({"op": "flippers", "to": "off"},
                                    {"op": "online_add", "count": "VUKS", "by": {"k": "var", "n": "g"}}), port, [])
    left, right, _a = PBB.menu_buttons(port)
    assert left is not None and right is not None
    assert any(ln.startswith("bbuttons %d %d " % (left, right)) for ln in lines), lines
    bs = [ln for ln in lines if ln.startswith("bs ")][0]
    assert bs.startswith("bs vchg 0 1 3 ") and " flip 0" in bs and " onadd 'VUKS " in bs, bs
    assert not any(ln.startswith("bbuttons") for ln in PBB.cfg_lines(_var_prog({"op": "log", "text": "x"}), port, []))


def test_the_flippers_block_is_only_where_the_board_has_a_flipper_line():
    for p in glob.glob(os.path.join(ROOT, "tools", "pb_modes", "ports", "*.json")):
        name = os.path.basename(p)[:-5]
        port = _pb(name)
        assert ("flippers" in PBB.catalogue(port)["ops"]) == (port["proto"] == "fast"), name


def test_pinball_brothers_words_are_in_the_same_order_in_the_c():
    got = re.search(r"PB_W\[\][^{]*\{(.*?)\};", _read("tools", "padvm", "pbblocks.h"), re.S).group(1)
    got = re.findall(r'"([^"]+)"', got)
    assert got[-len(PBB.WORDS):] == list(PBB.WORDS) or got == list(PBB.WORDS)


# ============================================================================ Spooky, American Pinball, Dutch Pinball
def _load(name, *p):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *p))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SPK = _load("pad_mkspkmodes_t2369", "tools", "spooky_emu", "modes", "mkspkmodes.py")
SB = SPK.spk()
PBK = _load("pad_padblocks_proc_t2369", "tools", "spooky_emu", "modes", "proc", "padblocks_proc.py")
RM, AC = "rick_and_morty-2022.09.02", "alice_cooper-1.1.0.5"
PROC_DIRS = [os.path.join(ROOT, "tools", *d) for d in (("spooky_emu", "modes", "ports"), ("proc_modes", "ports"))]


def _proc_ports():
    for d in PROC_DIRS:
        for p in sorted(glob.glob(os.path.join(d, "*.json"))):
            with open(p, encoding="utf-8") as f:
                port = json.load(f)
            if port.get("engine") == "proc":
                yield os.path.basename(p)[:-5], port


class StandIn(object):
    """padblocks_proc.Host as the player sees it, with nothing behind it."""

    def __init__(self):
        self.said, self.calls, self.video, self.text = [], [], False, False

    def log(self, msg):
        self.said.append(msg)

    def playing(self):
        return True

    in_game = playing

    def balls(self):
        return 1

    def player_up(self):
        return 1

    def video_playing(self):
        return self.video

    def text_only(self):
        return self.text

    def clip(self, *a):
        self.calls.append(("clip",) + a[1:])
        return True

    def __getattr__(self, name):
        def call(*a):
            self.calls.append((name,) + tuple(x for x in a if not isinstance(x, dict)))
        return call


def _play(p, label=RM):
    """(the player, its host, the mode) of a program compiled for *label*'s game."""
    port = SPK.load_port(label)
    text = "\n".join(SB.blk_lines(p, port))
    m = {"name": "T", "running": 0, "seconds": 0, "left": 0, "blocks": PBK.Program(text)}
    h = StandIn()
    return PBK.Player(h, [m]), h, m


def _run(pl, m):
    m["running"] = 1
    pl.started(m)


def _tick(pl):
    pl.painted_at = 0.0
    pl.tick()


def _set(v, n):
    return {"op": "set", "var": v, "value": num(n)}


def test_a_variable_change_is_heard_once_and_a_restart_is_none():
    p = {"v": 1, "vars": [{"name": "g", "reset": "mode"}], "scripts": [
        {"hat": {"kind": "mode_start"}, "do": [_set("g", 3)]},
        {"hat": {"kind": "var_changed", "var": "g", "test": "is", "value": 3, "when": "any"},
         "do": [{"op": "online_add", "count": "VUKS", "by": num(2)}, {"op": "flippers", "to": "off"}]}]}
    pl, h, m = _play(p)
    _tick(pl)
    assert not h.calls
    _run(pl, m)
    _tick(pl)
    _tick(pl)
    assert [c for c in h.calls if c[0] == "online_add"] == [("online_add", "VUKS", 2)]
    assert pl.flippers_off()
    m["running"] = 0
    pl.ended(m)
    assert not pl.flippers_off()                         # the mode's end gives them back
    _tick(pl)
    assert len([c for c in h.calls if c[0] == "online_add"]) == 1


def _menu_prog(hold):
    return {"v": 1, "vars": [], "menus": [{"name": "REWARD", "title": "PICK", "items": ["A", "B", "C"], "hold": hold,
                                          "seconds": 5}],
            "scripts": [{"hat": {"kind": "mode_start"}, "do": [{"op": "menu_open", "menu": "REWARD"}]},
                        {"hat": {"kind": "menu_pick", "menu": "REWARD"},
                         "do": [{"op": "online_add", "count": "PICKED", "by": {"k": "menu_pick", "menu": "REWARD"}}]}]}


def test_a_menu_is_driven_with_the_flippers_and_picked_with_the_launch_button():
    pl, h, m = _play(_menu_prog("lane"))
    _run(pl, m)
    left, right, action = pl.menu["btn"]
    assert (left, right, action) == ("flipperLwL", "flipperLwR", "launchBall")
    assert pl.flippers_off() and pl.menu_view()[0] == "PICK"
    assert pl.menu_down(left) and pl.menu["sel"] == 2    # round the end
    assert pl.menu_down(right) and pl.menu_down(right) and pl.menu["sel"] == 1
    assert pl.menu_down(action) and pl.menu is None
    assert ("online_add", "PICKED", 2) in h.calls
    assert pl.menu_up(action) and not pl.menu_up(action)  # the game sees neither edge
    assert not pl.flippers_off()


def test_a_menu_that_holds_nothing_leaves_the_flippers_and_runs_out(monkeypatch):
    pl, h, m = _play(_menu_prog("none"))
    _run(pl, m)
    left, _r, action = pl.menu["btn"]
    assert not pl.flippers_off()
    assert not pl.menu_down(left)                        # the game flips too
    pl.menu["until"] = 0
    _tick(pl)
    assert pl.menu is None and ("online_add", "PICKED", 3) in h.calls


def test_an_open_menus_buttons_are_heard_before_the_games_own_modes(monkeypatch, tmp_path):
    """Houdini's switch monitor (priority 32767) adds a player on Start and stops the press there."""
    monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))
    pm = _load("pad_padmodes_proc_t2369k", "tools", "spooky_emu", "modes", "proc", "padmodes_proc.py")

    class Mode(object):
        System, Manual = 0, 3

        def __init__(self, game, priority, mode_type):
            self.priority, self.mode_type, self.handlers = priority, mode_type, {}

        def add_switch_handler(self, name, event_type, delay, handler):
            if name == "gone":
                raise ValueError(name)
            self.handlers[name, event_type] = handler

    class Rt(object):
        def pad_swallow(self, sw):
            return None

        def pad_menu_down(self, sw):
            return True

        def pad_menu_up(self, sw):
            return True

    k = pm._keys_class(Mode)(None, Rt(), ["fireButton"], ["startButton", "gone"])
    assert 32767 < k.priority < 99998
    assert k.mode_type == Mode.Manual                    # a System mode is added by the game at every reset too
    assert k.names == ["fireButton", "startButton"]
    assert k.handlers["startButton", "active"](None) is True and k.handlers["fireButton", "active"](None) is None


def test_the_gauge_and_a_clip_leave_with_the_mode():
    p = prog({"op": "hud_gauge", "count": 5, "value": num(9)}, {"op": "clip", "clip": "a.mp4", "where": "loop"})
    pl, h, m = _play(p)
    _run(pl, m)
    assert pl.gauge[1:] == (5, pl.gauge[2], 5) and ("clip", "a.mp4", True) in h.calls
    pl.ended(m)
    assert pl.gauge is None and pl.clip is None and ("clip", None, False) in h.calls


def test_a_text_only_screen_shows_the_gauge_as_a_line():
    pl, h, m = _play(prog({"op": "hud_gauge", "count": 5, "value": num(2)}), AC)
    h.text = True
    _run(pl, m)
    assert pl.screen(m)[2][PBK.LINE_GAUGE][0] == "O O - - -"


def test_a_video_modes_result_reaches_the_blocks():
    p = prog()
    p["scripts"] = [{"hat": {"kind": "video_done"}, "do": [
        {"op": "online_add", "count": "PAID", "by": {"k": "video_result", "what": "paid"}}]}]
    pl, h, m = _play(p)
    _run(pl, m)
    pl.video_done(m, True, 70, 500)
    assert ("online_add", "PAID", 500) in h.calls


def test_the_apps_checks_pass_a_mode_with_every_new_block(tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"x")
    p = _menu_prog("lane")
    p["vars"] = [{"name": "g", "reset": "mode"}]
    p["scripts"].append({"hat": {"kind": "var_changed", "var": "g", "test": "any", "when": "running"}, "do": [
        {"op": "hud_gauge", "count": 5, "value": num(2)}, {"op": "clip", "clip": "a.mp4", "where": "once"},
        {"op": "flippers", "to": "off"}, {"op": "online_add", "count": "VUKS", "by": num(1)}]})
    for label in (RM, "bbq"):
        ports = [q for n, q in _proc_ports() if n.startswith(label)]
        assert ports, label
        names = SPK.blocks_names(ports[0], str(tmp_path))
        assert SB.problems(p, names, ports[0]) == [], label


NEW = {"hats": ("var_changed", "menu_pick", "video_done"), "values": ("menu_pick", "video_result"),
       "ops": ("online_add", "menu_open", "menu_close", "hud_gauge", "clip", "flippers"), "conds": ("video_playing",)}


def test_every_p_roc_game_plays_the_new_blocks_or_says_why():
    from pinball_decryptor.core import block_reasons as R
    ports = dict(_proc_ports())
    assert len(ports) >= 8, sorted(ports)
    for label, port in ports.items():
        assert SB.menu_buttons(port), label
        cat = SB.catalogue(port)
        gone = {b for g in NEW for b in NEW[g] if b not in cat[g]}
        assert gone == ({"clip", "video_done", "video_result", "video_playing"} if label == AC else set()), label
        for g, attr in R.GROUPS:
            for b in getattr(J, attr):
                if b not in cat[g]:
                    assert R.why("proc", port, b) != R.FALLBACK, (label, b)


def test_a_clip_block_on_the_big_lebowski_gets_the_clip_format_it_plays(tmp_path, monkeypatch):
    """The form makes a picked video into the game's own format; a Blocks mode's clip does the same."""
    from pinball_decryptor.plugins import proc_modes
    monkeypatch.setenv("PAD_DP_MODES_DIR", str(tmp_path))
    M = proc_modes.maker("dp")
    label = "big_lebowski-1.15"
    folder = M.title_dir(label)
    for f in ("win.mp4", "own.cdmd"):
        open(os.path.join(folder, f), "wb").close()
    assert {"win.mp4", "own.cdmd"} <= set(M.blocks_names(M.load_port(label), folder)["own_clips"])
    monkeypatch.setattr(M, "own_file", lambda _label, _key, v: v[:-4] + ".cdmd")
    monkeypatch.setattr(M, "mode_kind", lambda *_a: "blocks")
    M.save_blocks(label, "a.mode", prog({"op": "if", "cond": None, "then": [{"op": "clip", "clip": "win.mp4", "where": "full"}]},
                                        {"op": "clip", "clip": "own.cdmd", "where": "full"},
                                        {"op": "clip", "clip": "gone.mp4", "where": "full"}))
    text = _read(M.blocks_path(label, "a.mode"))
    assert "win.cdmd" in text and "win.mp4" not in text and "own.cdmd" in text and "gone.mp4" in text


# ---------------------------------------------------------------- American and Dutch Pinball: drawn light shows
def _proc_blocks():
    sys.path.insert(0, os.path.join(ROOT, "tools", "spooky_emu", "modes", "proc"))
    sys.path.insert(0, os.path.join(ROOT, "tools", "spooky_emu", "modes"))
    import padblocks_proc
    import spkblocks
    return padblocks_proc, spkblocks


def _proc_port(maker, label):
    from pinball_decryptor.plugins import proc_modes
    return proc_modes.maker(maker).load_port(label)


@pytest.mark.parametrize("maker,label,offered", [
    ("ap", "bbq-24.07.04", True), ("ap", "houdini-21.10.25", True), ("ap", "hot_wheels-21.10.24", True),
    ("ap", "oktoberfest-22.09.19", True), ("ap", "galactic_tank_force-26.07.27B", True),
    ("dp", "big_lebowski-1.15", True), ("ap", "legends_of_valhalla-26.08.22", False)])
def test_a_drawn_show_is_offered_only_where_the_lamps_have_places(maker, label, offered):
    _B, S = _proc_blocks()
    port = _proc_port(maker, label)
    xy = port.get("lamp_xy") or {}
    assert ("show" in S.catalogue(port)["ops"]) is offered
    assert set(xy) | set(port.get("lamp_gi") or ()) <= set(port["lamps"])
    assert all(0 <= x <= 300 and 0 <= y <= 600 for x, y in xy.values())
    assert not offered or len(set(map(tuple, xy.values()))) > 0.6 * len(xy)        # no pile of never-placed lamps


def test_a_drawn_show_takes_the_placed_lamps_and_gives_them_back():
    B, S = _proc_blocks()
    port = _proc_port("ap", "bbq-24.07.04")
    steps = [{"fx": "solid", "ms": 200, "a": "#ff0000", "gi": "dark"}, {"fx": "solid", "ms": 200, "a": "#00ff00"}]
    lines = S.blk_lines(prog({"op": "show", "show": "own", "steps": steps}), port)
    assert [x.split()[0] for x in lines if x.startswith(("bxy", "bgi", "bfx"))] == ["bxy", "bgi", "bfx"]
    b = B.Program("\n".join(lines))
    gi = port["lamp_gi"]
    assert len(b.xy) == len([n for n in port["lamp_xy"] if n not in gi]) and len(b.gi) == len(gi)
    lit, said = {}, []

    class Host(object):
        def paint(self, name, rgb):
            lit[name] = rgb
            if rgb is None:
                del lit[name]

        def log(self, t):
            said.append(t)
    p = B.Player.__new__(B.Player)
    p.host = Host()
    m = {"name": "M", "blocks": b, "running": True}
    t0 = 1000.0

    def at(ms):
        b.fx.painted = 0.0
        p.fx_tick(m, t0 + ms / 1000.0)
        for k, v in list(b.held.items()):
            p.paint_one(m, k, v, t0)
    p.fx_start(m, 0, t0)
    at(100)
    lamp = b.name_of("blamp", b.xy[0][0])
    assert lit[lamp] == 0xff0000 and lit[gi[0]] == 0
    at(300)
    assert lit[lamp] == 0x00ff00 and gi[0] not in lit      # the second step leaves the general lighting alone
    at(500)
    assert not lit and b.fx is None and "drawn light show over" in said[-1]


@pytest.mark.parametrize("maker,label,shows", [
    ("ap", "bbq-24.07.04", 186), ("ap", "houdini-21.10.25", 51), ("ap", "legends_of_valhalla-26.08.22", 73),
    ("dp", "big_lebowski-1.15", 36), ("spooky", "rick_and_morty-2022.09.02", 65), ("spooky", "alice_cooper-1.1.0.5", 80)])
def test_the_games_own_light_show_is_offered_with_its_names(maker, label, shows):
    _B, S = _proc_blocks()
    if maker == "spooky":
        from pinball_decryptor.plugins.spooky import custom_modes as M
        port = M.load_port(label)
    else:
        port = _proc_port(maker, label)
    assert len(port["game_shows"]) == shows and "game_show" in S.catalogue(port)["ops"]
    name = sorted(port["game_shows"])[-1]
    lines = S.blk_lines(prog({"op": "game_show", "name": name}), port)
    assert any(x.startswith("bgshow ") and port["game_shows"][name] in x for x in lines)
    assert any("gshow 0" in x for x in lines)
    assert "game_show" not in S.catalogue(dict(port, game_shows={}))["ops"]


UNITY = ("beetlejuice-2026.09.15.11", "evil_dead-2026.07.15", "halloween_78-1.18.1", "scooby_doo-2025.12.01.09",
         "texas_chainsaw-1.00", "ultraman-1.18")


def _proof(monkeypatch, tmp_path, label, capsys, maker="spooky"):
    """proof_pad2369.py's two modes staged for *label* -> (the module, the staged mode folder, its switches)."""
    if not shutil.which("ffmpeg"):
        pytest.skip("no ffmpeg here")
    monkeypatch.syspath_prepend(os.path.join(ROOT, "tools", "spooky_emu", "modes", "proc"))
    import proof_pad2369 as P
    for k in ("SPOOKY", "AP", "DP", "BOF"):
        monkeypatch.setenv("PAD_%s_MODES_DIR" % k, str(tmp_path / "home"))     # put back after the test
    assert not P.main(label, str(tmp_path), maker)
    out = capsys.readouterr().out
    pad = out.split("PAD=")[1].splitlines()[0].strip()
    return P, os.path.join(pad, "modes"), out.split("SWITCHES='")[1].split("'")[0].split()


@pytest.mark.parametrize("label", UNITY)
def test_the_unity_runtime_plays_the_new_blocks(standin, monkeypatch, tmp_path, capsys, label):     # noqa: F811
    run, path, exe = standin
    P, modes, (start, _w, right, action, _w2, vid, _w3) = _proof(monkeypatch, tmp_path, label, capsys)
    assert os.path.isfile(os.path.join(modes, "clip.webm")) and not os.path.isfile(os.path.join(modes, "clip.mp4"))
    words = [start, "wait:1", "view", "wait:9", right, "view", action, "wait:3", vid, "video:on", "wait:3",
             "video:1:4200:1000", "wait:1"]
    got = run("mono '%s' '%s' GM %s" % (path(str(exe)), path(modes), " ".join("'%s'" % w for w in words)))
    assert got.returncode == 0, got.stderr
    text = got.stdout
    want = P.EXPECT + P.OWN + (
        "MENU PICK A REWARD | *BIG POINTS | MULTIBALL | EXTRA TIME | ", "GAUGE 1 of 8 ff6000", "NEW: online VUKS +4",
        "BUTTON %s hidden" % right, "MENU PICK A REWARD | BIG POINTS | *MULTIBALL | EXTRA TIME | ",
        "won, score 4200, paid 1000", "over, 10")
    assert [w for w in want if w not in text] == []
    assert "a block failed" not in text and "does not play" not in text
    assert text.count("HOLD on") == text.count("HOLD off") == 2
    assert text.count("FLIPPERS off") == text.count("FLIPPERS on") == 3       # two menus and the block
    assert text.strip().splitlines()[-1] == "END lamps 0 running 0 score 0"


GODOT = (("spooky", "legends_of_tera-2025.10.08"), ("spooky", "legends_of_tera-2025.03.01"), ("bof", "dune-2026.11.10"),
         ("bof", "labyrinth-2026.01.30"), ("bof", "winchester-2026.04.29"))


@pytest.mark.parametrize("maker,label", GODOT)
def test_the_godot_runtime_plays_the_new_blocks(godot, monkeypatch, tmp_path, capsys, maker, label):     # noqa: F811
    (run, path), proj = godot
    P, modes, (start, _w, right, action, _w2, vid, _w3) = _proof(monkeypatch, tmp_path, label, capsys, maker)
    assert os.path.isfile(os.path.join(modes, "clip.ogv")) and not os.path.isfile(os.path.join(modes, "clip.mp4"))
    here = os.path.join(ROOT, "tools", "spooky_emu", "modes", "godot")
    got = run(["--headless", "--path", path(str(proj)), "--script", path(os.path.join(here, "BlocksStandIn.gd")), "--",
               path(os.path.join(here, "pad_blocks.gd")), path(modes), "GM", start, "wait:1", "view", "wait:9", right, "view",
               action, "wait:3", vid, "video:on", "wait:3", "video:1:4200:1000", "wait:1"])
    text = got.stdout + got.stderr
    assert got.returncode == 0 and "SCRIPT ERROR" not in text and "Parse Error" not in text, text[-3000:]
    want = P.EXPECT + P.OWN + (
        "MENU PICK A REWARD | *BIG POINTS | MULTIBALL | EXTRA TIME | ", "GAUGE 1 of 8 ff6000", "NEW: online VUKS +4",
        "BUTTON %s" % right, "MENU PICK A REWARD | BIG POINTS | *MULTIBALL | EXTRA TIME | ",
        "won, score 4200, paid 1000", "over, 10")
    assert [w for w in want if w not in text] == [], text[-4000:]
    assert "a block failed" not in text and "does not play" not in text
    assert text.count("HOLD on") == text.count("HOLD off") == 2
    assert text.count("FLIPPERS off") == text.count("FLIPPERS on") == 3       # two menus and the block
    assert "END lamps 0 running 0 score 0" in text


@pytest.mark.parametrize("maker,label", GODOT)
def test_a_godot_games_own_light_shows_and_menu_buttons(maker, label):
    _B, S = _proc_blocks()
    import importlib
    port = importlib.import_module("pinball_decryptor.plugins.%s.custom_modes" % maker).load_port(label)
    assert len(port["game_shows"]) >= 27 and "game_show" in S.catalogue(port)["ops"]
    assert len({S._key(n) for n in port["game_shows"]}) == len(port["game_shows"])
    assert "show" not in S.catalogue(port)["ops"]                              # its lamps have no places
    left, right, action = S.menu_buttons(port)
    assert (left, right) == ("flipper_button_ll", "flipper_button_lr") and action in ("action_button", "action", "launch")


def test_a_barrels_of_fun_clip_block_is_saved_in_the_format_the_game_plays(tmp_path, monkeypatch):
    if not shutil.which("ffmpeg"):
        pytest.skip("no ffmpeg here")
    from pinball_decryptor.plugins.bof import custom_modes as B
    monkeypatch.setenv("PAD_BOF_MODES_DIR", str(tmp_path))
    label = GODOT[2][1]
    fn = B.new_mode(label, "Clip", "blocks")
    subprocess.check_call(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=64x36:r=10:d=0.5",
                           os.path.join(B.title_dir(label), "a.mp4")])
    program = B.read_blocks(label, fn)
    program["scripts"].append({"hat": {"kind": "mode_start"}, "do": [{"op": "clip", "clip": "a.mp4", "where": "loop"}]})
    B.save_blocks(label, fn, program)
    assert B.read_blocks(label, fn)["scripts"][-1]["do"][0]["clip"] == "a.ogv"
    assert os.path.isfile(os.path.join(B.title_dir(label), "a.ogv"))


@pytest.mark.parametrize("label", UNITY)
def test_a_unity_games_own_light_shows_are_offered(label):
    _B, S = _proc_blocks()
    from pinball_decryptor.plugins.spooky import custom_modes as M
    port = M.load_port(label)
    assert len(port["game_shows"]) >= 90 and "game_show" in S.catalogue(port)["ops"]
    assert "show" not in S.catalogue(port)["ops"]                              # its lamps have no places


def test_a_video_the_game_cannot_play_is_made_into_one_it_can(tmp_path):
    from pinball_decryptor.plugins.spooky import custom_modes as M
    if not shutil.which("ffmpeg"):
        pytest.skip("no ffmpeg here")
    subprocess.check_call(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=64x36:r=10:d=0.5", str(tmp_path / "a.mov")])
    port = M.load_port(UNITY[0])
    assert M.videos_to_pick(port, str(tmp_path)) == ["a.mov"]
    assert M.played_video(port, str(tmp_path), "a.mov") == "a.webm"
    assert sorted(os.listdir(tmp_path)) == ["a.mov", "a.webm"]
    assert M.videos_to_pick(port, str(tmp_path)) == ["a.webm"]                 # the made one, not both
    assert M.played_video(port, str(tmp_path), "a.webm") == "a.webm"
    with pytest.raises(ValueError):
        M.played_video(port, str(tmp_path), "gone.mov")


def test_the_games_own_light_show_ends_by_itself_or_with_the_mode():
    B, S = _proc_blocks()
    port = _proc_port("ap", "bbq-24.07.04")
    b = B.Program("\n".join(S.blk_lines(prog({"op": "game_show", "name": sorted(port["game_shows"])[0]}), port)))
    said, stops, overs = [], [], []

    class Host(object):
        fail = False

        def game_show(self, name, over):
            if self.fail:
                raise IOError("no such show")
            overs.append(over)
            return lambda: stops.append(name)

        def log(self, t):
            said.append(t)
    p = B.Player.__new__(B.Player)
    p.host = Host()
    m, name = {"name": "M", "blocks": b, "running": True}, b.name_of("bgshow", 0)
    p.game_show(m, name)
    overs[-1]()
    assert not b.gshows and not stops and " over, " in said[-1]
    p.game_show(m, name)
    p.game_show(m, name)                 # again while it runs: from its start
    assert stops == [name]
    p.game_shows_off(m)
    assert stops == [name, name] and not b.gshows and "stopped" in said[-1]
    p.host.fail = True
    p.game_show(m, name)                 # a show that cannot start never stops the mode
    assert not b.gshows and "did not start" in said[-1]


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"), reason="compiles blkshow.h with gcc")
def test_the_python_show_paints_what_the_c_one_paints(tmp_path):
    B, _S = _proc_blocks()
    cases = [(fx, ms, x, y, idx, t) for fx in range(21) for ms in (400, 1500) for x, y in
             ((0, 0), (150, 300), (299, 600), (37, 411), (210, 95)) for idx, t in ((0, 0), (5, 133), (9, 260), (2, 399))]
    (tmp_path / "t.c").write_text('''#include <stdio.h>
#include "blkshow.h"
int main(void)
{
    int f, m, x, y, i, t;
    while (scanf("%d %d %d %d %d %d", &f, &m, &x, &y, &i, &t) == 6) {
        bs_step_t s = {f, m, 140, 320, 90, 0, 0, 0xff8020, 0x1040c0};
        unsigned seed = 77;
        printf("%u\\n", bs_colour(&seed, &s, x, y, i, t));
    }
    return 0;
}
''')
    subprocess.run(["gcc", "-w", "-I", os.path.join(ROOT, "tools", "jjp_emu"), "-o", str(tmp_path / "t"),
                    str(tmp_path / "t.c")], check=True)
    out = subprocess.run([str(tmp_path / "t")], input="\n".join(" ".join(map(str, c)) for c in cases), text=True,
                         capture_output=True, check=True).stdout.split()
    assert len(out) == len(cases)
    for (fx, ms, x, y, idx, t), want in zip(cases, out):
        d = B.DrawnShow([(fx, ms, 0xff8020, 0x1040c0, 140, 320, 90, 0, 0)], 1, False, 0.0)
        d.seed = 77
        assert d.pattern(d.steps[0], x, y, idx, t) == int(want), (fx, ms, x, y, idx, t)


def test_the_godot_scripts_parse(godot, tmp_path):     # noqa: F811
    """Godot itself reads the three scripts a game loads; the stand-in loads only pad_blocks.gd."""
    run, path = godot[0]
    here = os.path.join(ROOT, "tools", "spooky_emu", "modes", "godot")
    (tmp_path / "project.godot").write_text('config_version=5\n[application]\nconfig/name="x"\n')
    for name in ("pad_blocks.gd", "pad_modes.gd", "pad_video.gd"):
        with open(os.path.join(here, name), encoding="utf-8") as f:
            text = f.read().replace("GameMode.PLAY_QUEUED", "0")      # the game's own class
        (tmp_path / name).write_text(text, encoding="utf-8")
        got = run(["--headless", "--path", path(str(tmp_path)), "--check-only", "--script", "res://" + name])
        out = got.stdout + got.stderr
        assert "SCRIPT ERROR" not in out and "Parse Error" not in out, name + out[-2000:]


def test_the_apps_list_of_online_counts_reads_the_blocks_too(tmp_path):
    import json
    from pinball_decryptor.plugins import mode_feed

    class CM(object):
        def modes_root(self):
            return str(tmp_path)

        def list_modes(self, label):
            return [{"file": "1_a.mode"}, {"file": "2_b.mode"}, {"file": "3_c.mode"}]

        def read_mode(self, label, fn):
            return {"1_a.mode": {"online": "start starts 1"}, "2_b.mode": {"code": "bcode"}}.get(fn, {})

    d = tmp_path / "gf"
    d.mkdir()
    add = {"op": "online_add", "count": "ramps", "by": {"k": "num", "v": 1}}
    (d / "bcode.blocks.json").write_text(json.dumps({"scripts": [{"hat": {"kind": "mode_start"}, "do": [
        {"op": "if", "cond": {}, "then": [add], "else": [dict(add, count="bad name!")]}]}]}), encoding="utf-8")
    (d / "3_c.blocks.json").write_text(json.dumps({"scripts": [{"hat": {}, "do": [dict(add, count="vuks")]}]}),
                                       encoding="utf-8")
    assert mode_feed.ModeFolderFeed(lambda: CM(), lambda label, port: "1").online_counts("gf") == \
        ["ramps", "starts", "vuks"]
