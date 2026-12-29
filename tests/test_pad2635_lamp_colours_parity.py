"""PAD-2635: Lamp colors on every maker's games - each runtime's copy of the maths, the title.cfg key, which titles take it
and which say why not, and what is left alone (a mode's own colours, a colour-blind preset's)."""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _module(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


from pinball_decryptor.core import lamp_colours as LC  # noqa: E402

A = _module("pad_t2138_for_2635", "tests", "test_pad2138_accessibility.py")     # its harnesses, a language each
MJ, MS, AC = A.MJ, A.MS, A.AC
_src, _lift, _run_c = A._src, A._lift, A._run_c
CS = [(r << 16) | (g << 8) | b for r in range(0, 256, 51) for g in range(0, 256, 51) for b in range(0, 256, 51)] \
    + [0x010203, 0x808080, 0xfefefe, 0x7f0040, 0x00ff80, 0xff6100, 0xff5f00, 0x8100ff] + list(LC.GAME_COLOURS.values())
MAPS = [{"red": "#ff8800", "blue": "#00ff40"}, {"red": "#00b4a0", "yellow": "#ff5aa0", "white": "#ffb060"},
        {"red": "#ffffff", "green": "#002800", "purple": "#000000", "magenta": "#123456"},
        {k: "#%06x" % (0x2f1b77 * (i + 3) & 0xffffff) for i, k in enumerate(LC.COLOURS)}]
VALUES = [LC.title_text(True, m) for m in MAPS]
WANT = [[LC.remap(c, m) for c in CS] for m in MAPS]
#: a value that asks for no map
NONE = ["", "on", "off", "off, red ff8800", "red ff0000", "pink ff8800", "red ff8800 blue"]


# ---- the key ----

@pytest.mark.parametrize("m", MAPS)
def test_the_key_round_trips(m):
    assert LC.title_map(MJ, LC.title_text(True, m)) == (True, LC.clean(m))
    assert LC.title_map(MJ, LC.title_text(False, m)) == (False, LC.clean(m))


def test_ticked_with_nothing_changed_and_none():
    assert LC.title_text(True, {}) == "on" and LC.title_text(False, {}) == ""
    assert LC.title_map(MJ, "on") == (True, {}) and LC.title_map(MJ, "") == (False, {})


def test_a_title_with_only_a_map_gets_the_runtime():
    from pinball_decryptor.plugins import mode_access as MA
    dp = _module("mkdpmulti_2635", "tools", "dp_emu", "mkdpmulti.py")
    assert "lamp_colours" in MA.ALONE_KEYS and "lamp_colours" in dp.ALONE_KEYS
    for v, on in ((VALUES[0], True), ("off, red ff8800", False), ("on", False), ("", False)):
        assert bool(MJ.lamp_colours_on({"lamp_colours": v})) is on, v


# ---- the maths, a copy a language ----

def test_c_copies_are_one_text():
    h, j = _src("tools", "padvm", "lamp_map.h"), _src("tools", "jjp_emu", "jjp_access.c")
    a, b = "/* ---- lamp colours (PAD-2635)", "/* ---- end of lamp colours ---- */"
    assert h[h.index(a):h.index(b)] == j[j.index(a):j.index(b)]


def test_c_runs_as_core(tmp_path):
    main = "    static const unsigned cs[] = {%s};\n    unsigned i;\n" % ", ".join("0x%xu" % c for c in CS)
    for v in VALUES + NONE:
        main += ('    lc_parse("%s"); printf("%%d\\n", lc_on);\n    if (lc_on) for (i = 0; i < sizeof cs / sizeof *cs; i++)'
                 ' printf("%%x\\n", lc_remap(cs[i]));\n') % v
    want = []
    for w in WANT:
        want += ["1"] + ["%x" % c for c in w]
    assert _run_c(tmp_path, _src("tools", "padvm", "lamp_map.h"), main) == want + ["0"] * len(NONE)


def test_proc_runs_as_core():
    P = A._proc()
    for v, w in zip(VALUES, WANT):
        to = P.lc_parse(v)
        assert [P.lc_remap(c, to) for c in CS] == w
    assert [P.lc_parse(v) for v in NONE + [None]] == [None] * (len(NONE) + 1)


def test_unity_runs_as_core(tmp_path):
    m = A._mono()
    if m is None:
        pytest.skip("no mcs/mono")
    pre, wp = m
    a = A._unity("PadAccess.cs")
    code = "\n".join(re.search(r"^.*\b%s = \{.*$" % n, a, re.M).group(0) for n in ("LcNames", "LcGame", "LcHues")) + "\n" + \
        _lift(a, "    public static int[] LcParse(string value)") + "\n" + _lift(a, "    public static int LcRemap(int rgb, int[] to)")
    src = ("using System;\nusing System.Linq;\npublic static class T {\n" + code + "\n    public static void Main() {\n"
           "        foreach (var v in new[] { @VS@ }) {\n            var to = LcParse(v);\n"
           "            Console.WriteLine(to == null ? \"none\" : string.Join(\" \", new[] { @CS@ }.Select(c => LcRemap(c, to).ToString()).ToArray()));\n"
           "        }\n    }\n}\n").replace("@VS@", ", ".join('"%s"' % v for v in VALUES + NONE)).replace("@CS@", ", ".join(map(str, CS)))
    (tmp_path / "t.cs").write_text(src, encoding="utf-8")
    exe = str(tmp_path / "t.exe")
    r = subprocess.run(pre + ["mcs", "-out:" + wp(exe), wp(str(tmp_path / "t.cs"))], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    r = subprocess.run(pre + ["mono", wp(exe)], capture_output=True, text=True, timeout=300)
    assert r.stdout.splitlines() == [" ".join(map(str, w)) for w in WANT] + ["none"] * len(NONE), r.stderr


def test_godot_runs_as_core(tmp_path):
    t = _module("pad_t2130_for_2635", "tests", "test_pad2130_spooky_godot.py")
    g = t._godot()
    if g is None:
        pytest.skip("no Godot 4 here")
    run, path = g
    s = _src("tools", "spooky_emu", "modes", "godot", "pad_modes.gd")
    funcs = s[s.index("static func lc_parse("):s.index("# rgb (0xRRGGBB) as colour-blind preset 1")]
    (tmp_path / "m.gd").write_text(
        "extends SceneTree\n" + "\n".join(re.findall(r"^const LC_.*$", s, re.M)) + "\n\n" + funcs +
        "\nfunc _init() -> void:\n\tfor v in %s:\n\t\tvar to := lc_parse(v)\n\t\tvar o := []\n"
        "\t\tif not to.is_empty():\n\t\t\tfor c in %s:\n\t\t\t\to.append(lc_remap(c, to))\n"
        "\t\tprint(\"MAP \" + JSON.stringify(o))\n\tquit()\n" % (json.dumps(VALUES + NONE), CS), encoding="utf-8", newline="\n")
    r = run({}, ["--headless", "--script", path(str(tmp_path / "m.gd"))])
    got = [json.loads(ln[4:]) for ln in r.stdout.splitlines() if ln.startswith("MAP ")]
    assert got == WANT + [[]] * len(NONE), r.stdout[-1500:] + r.stderr[-1500:]


@pytest.mark.skipif(sys.platform == "win32" or shutil.which("gcc") is None, reason="needs gcc")
def test_the_rules_core_carries_the_map(tmp_path):
    R = _module("pad_t2162_for_2635", "tests", "test_pad2162_padrules.py")
    script = "".join("map %06X\n" % c for c in CS)
    out = R._idle(tmp_path, script, title="lamp_colours = %s\n" % VALUES[3])
    assert [ln[4:] for ln in out if ln.startswith("map ")] == ["%06X" % c for c in WANT[3]]
    # a mode's own lamp keeps its colour with the map on
    assert "lamp 40 1 FF0000" in R._idle(tmp_path / "own", R.GO, title="lamp_colours = %s\n" % VALUES[0])


# ---- what is left alone ----

class _Led(object):
    def __init__(self, name, got):
        self.name, self.got = name, got

    def color_with_fade(self, color, fadetime):
        self.got.append((self.name, color))


def test_proc_a_preset_wins_and_a_modes_lamp_keeps_its_colour(tmp_path):
    P, got = A._proc(), []
    P.LEVELS["path"] = str(tmp_path / "pad_settings.cfg")
    P.load_access({"colour_blind": "red_green", "lamp_colours": VALUES[0]}, str(tmp_path))
    G = type("G", (), {"leds": [_Led("game", got), _Led("ours", got)]})
    P.hook_leds(G())
    G.leds[0].color_with_fade("ff0000", 0)
    assert got.pop() == ("game", "%06x" % AC.remap(0xff0000, "red_green"))
    P.ACCESS["cvd"] = 0                                 # COLOR BLIND Off: the map
    G.leds[0].color_with_fade("ff0000", 0)
    assert got.pop() == ("game", "ff8800")
    P.LC["ours"].add("ours")
    G.leds[1].color_with_fade("ff0000", 0)
    assert got.pop() == ("ours", "ff0000")
    P.ACCESS["cvd"] = 1                                 # a preset still changes ours, as before
    G.leds[1].color_with_fade("ff0000", 0)
    assert got.pop() == ("ours", "%06x" % AC.remap(0xff0000, "red_green"))


def test_proc_the_games_own_light_calls_still_work():
    """Houdini and Rick and Morty turn their lights off by keyword as a game starts: disable(LEDname=...)."""
    P, got = A._proc(), []

    class Ctl(object):
        def enable(self, LEDname, priority=0, color=None):
            got.append(("on", LEDname, priority))

        def disable(self, LEDname, priority=0, clear_all=False):
            got.append(("off", LEDname, clear_all))
    c = Ctl()
    P._lc_hold(c)
    c.disable(LEDname="a")
    c.enable("a", 3)
    c.enable(LEDname="b", priority=P.PRIORITY)
    assert got == [("off", "a", False), ("on", "a", 3), ("on", "b", P.PRIORITY)] and P.LC["ours"] == {"b"}
    c.disable("b", priority=P.PRIORITY)
    c.enable("b", priority=P.PRIORITY)
    c.disable(LEDname="b", clear_all=True)
    assert P.LC["ours"] == set()


def test_a_modes_lamps_light_on_a_game_without_an_led_controller():
    """The Big Lebowski has lights but no game.LEDs, so a mode's lamps stayed dark there."""
    P, wrote = A._proc(), []

    class Led(object):
        def __init__(self, name):
            self.name, self.addrs = name, (1, 2, 3)

        def color(self, c):
            wrote.append((self.name, "".join("%02x" % x for x in c)))

        def color_with_fade(self, c, ms):
            wrote.append((self.name, "".join("%02x" % x for x in c), ms))

    class Game(object):
        leds = [Led("a"), Led("b")]
    g = Game()
    a, b = g.leds
    P.LC["to"] = P.lc_parse("red 00ff00") if hasattr(P, "lc_parse") else None
    ctl = P.led_controller(g)
    assert P.led_controller(g) is ctl
    ctl.enable("a", priority=P.PRIORITY, color="ff2000")
    a.color([0, 0, 255])                            # the game's: kept back while the mode has the light
    b.color([0, 255, 0])
    assert wrote == [("a", "ff2000"), ("b", "00ff00")] and "a" in P.LC["ours"]
    ctl.stop_script("a", priority=P.PRIORITY)
    ctl.disable("a", priority=P.PRIORITY)
    assert wrote[2:] == [("a", "0000ff")] and "a" not in P.LC["ours"]
    ctl.run_script("b", [{"color": "ff0000", "time": 100, "fade": True}, {"color": "000000", "time": 100, "fade": False}],
                   priority=P.PRIORITY, repeat=True, blend=False)
    due = ctl.held["b"]["due"]
    ctl.tick(due - 0.05)
    ctl.tick(due)
    assert wrote[3:] == [("b", "ff0000", 100), ("b", "000000")]
    ctl.disable("b", priority=P.PRIORITY)
    assert wrote[5:] == [("b", "000000")]
    a.color([1, 2, 3])
    assert wrote[-1] == ("a", "010203")


def test_pb_a_colour_over_full_keeps_its_brightness(tmp_path):
    """15 is full on these boards and the games go over it: Predator's white is 121212."""
    _lift, _run_c, _src, _stern_remap = A._lift, A._run_c, A._src, A._stern_remap
    body = ("static struct { int cvd_on, cvd; } AC;\n" + _stern_remap() + "\n" + _src("tools", "padvm", "lamp_map.h")
            + _lift(_src("tools", "padvm", "pbmodes.h"), "static uint32_t ac_pb(uint32_t rgb)"))
    calls = "".join('    printf("%%06x\\n", (unsigned)ac_pb(%s));\n' % v for v in ("0x121212", "0x1e0000", "0x0f0f0f", "0x070000"))
    got = _run_c(tmp_path, body, '    lc_parse("red 00ff00, white ff8000");\n' + calls
                 + '    AC.cvd_on = AC.cvd = 1;\n    printf("%06x\\n", (unsigned)ac_pb(0x121212));')
    assert got == ["120900", "001e00", "0f0800", "000700", "121212"]


def test_a_map_adds_no_operator_row(tmp_path):
    P = A._proc()
    P.load_access({"lamp_colours": VALUES[0]}, str(tmp_path))
    assert P.access_rows() == [] and P.access_settings_text() == "" and P.LC["to"]


# ---- which titles ----

def test_one_colour_titles_say_why():
    port = {"engine": "pinheck", "title": "The Jetsons"}
    assert "lamp_colours" in MS.keys_not_here(port)
    assert "one color each" in MS._not_here("lamp_colours", port, VALUES[0])
    assert MS._not_here("lamp_colours", port, "off") is None
    for e in ("proc", "unity", "godot"):
        assert "lamp_colours" not in MS.keys_not_here({"engine": e})


def _ports(*path):
    d = os.path.join(ROOT, *path)
    out = []
    for f in sorted(os.listdir(d)):
        if f.endswith(".json"):
            with open(os.path.join(d, f), encoding="utf-8") as fh:
                p = json.load(fh)
            if isinstance(p, dict) and "rgb_lamps" in p:
                out.append((f, p))
    return out


def test_a_rules_title_takes_it_where_it_has_colour_inserts():
    from pinball_decryptor.core import padrules
    ports = _ports("tools", "padvm", "s1", "ports") + _ports("tools", "pedretti_emu", "modes", "ports") \
        + _ports("tools", "dp_emu", "modes", "ports")
    assert len(ports) > 5
    for f, p in ports:
        got = padrules.lamp_colours_value({"lamp_colours": VALUES[0]}, p)
        assert bool(got) == bool(p["rgb_lamps"]), f
        assert padrules.lamp_colours_value({"lamp_colours": "off, red ff8800"}, p) == "", f


def test_the_parity_page_has_every_maker():
    s = _src("docs", "guide", "parity.md")
    row = next(ln for ln in s.splitlines() if ln.startswith("| Lamp colors |"))
    head = next(ln for ln in s.splitlines() if ln.startswith("| ") and "Spike 2" in ln and "Pedretti" in ln)
    cell = dict(zip([c.strip() for c in head.split("|")], [c.strip() for c in row.split("|")]))
    for k in ("Spike 1", "Spike 2", "Spike 3", "JJP", "Spooky", "BoF", "PB", "AP", "DP", "Pedretti"):
        assert cell[k] == "\u2713", (k, cell)
    assert cell["CGC"] == "\u00b7"


# ---- Spike 3 ----

def test_every_spike_3_port_names_the_base_lights():
    d = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "ports", "spike3")
    for f in sorted(os.listdir(d)):
        t = _src(*os.path.relpath(os.path.join(d, f), ROOT).split(os.sep))
        at = {k: int(v, 16) for k, v in re.findall(r"^data (lamp_base|lamp_base_blink|lamp_layers|light_count)\s+(0x[0-9a-f]+)", t, re.M)}
        assert len(at) == 4, f
        assert at["lamp_base_blink"] - at["lamp_base"] in (0x824, 0x830, 0x834), f


def test_the_64_bit_reader_follows_the_compositor():
    """Star Wars ELG 1.10's own words, the ones the way there needs."""
    S = _module("s3port_2635", "tools", "spike3_emu", "s3port.py")

    def adrp(rd, pc, to):
        n = (to >> 12) - (pc >> 12)
        return 0x90000000 | (n & 3) << 29 | (n >> 2 & 0x7ffff) << 5 | rd

    class T:
        tva, words = 0x10000, [0xD503201F] * 200
    heads, rec = 0x735e68, 0x743c70
    w, va = T.words, lambda i: T.tva + 4 * i
    w[4], w[5], w[6] = adrp(0, va(4), heads), 0xF9400000 | (heads + 8 & 0xfff) >> 3 << 10, 0xD65F03C0
    w[100], w[101] = adrp(20, va(100), rec), 0xF9400000 | (rec & 0xfff) >> 3 << 10 | 20 << 5            # the base slots
    w[102], w[103] = 0x91000000 | (rec & 0xfff) << 10 | 20 << 5 | 1, 0xF9400000 | 1 << 10 | 1 << 5      # the mixed result
    w[110], w[111] = 0x91000000 | (rec & 0xfff) << 10 | 20 << 5 | 3, 0x39408400 | 1 << 5 | 4            # a slot's +0x21
    w[114] = 0xB9400000 | (0x834 >> 2) << 10 | 3 << 5                                                   # the flag
    w[120] = 0x94000000 | (4 - 120 & 0x3ffffff)
    assert S.lamp_base(T, heads) == (rec, rec + 0x834)
    w[130] = 0x94000000 | (4 - 130 & 0x3ffffff)                                                         # a second caller: not sure
    assert S.lamp_base(T, heads) == (None, None)


def test_a_spike_3_build_takes_a_map_alone(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import accessibility as SA, handicap, mode_project as MP, mode_write, spike3_modes
    prof = next(p for k, p in sorted(MP.profiles().items()) if getattr(p, "arch", "arm") == "a64"
                and not SA.title_refusal(p, "colors"))
    monkeypatch.setattr(handicap, "project_title", lambda *a, **k: prof)
    monkeypatch.setattr(mode_write, "spike3_host_refusal", lambda: "")
    assert spike3_modes.access_wanted(str(tmp_path), real_card=False) is None
    SA.save_lamp_colours(str(tmp_path), True, MAPS[0])
    opts, got = spike3_modes.access_wanted(str(tmp_path), real_card=False)
    assert got is prof and opts["colors"] == MAPS[0] and not opts["cvd"] and not opts["spoken"]
