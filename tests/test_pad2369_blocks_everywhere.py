"""PAD-2369: every maker's games run the Blocks editor's blocks, or the palette says why one is left out."""
import glob
import json
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "jjp_emu"))

from pinball_decryptor.plugins.jjp import block_modes as J  # noqa: E402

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
    assert "blkshow.h" in _read("pinball_decryptor", "plugins", "jjp", "custom_modes.py")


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
    assert len(pf["inserts"]) > 300 and pf["why"].endswith("from the list.")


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
