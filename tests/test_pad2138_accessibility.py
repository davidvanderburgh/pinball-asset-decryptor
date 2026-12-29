"""PAD-2138: accessibility (colour-blind inserts, spoken scores) on JJP, Spooky and Pinball Brothers. The maker-free
layer in core (Stern still re-exports it), the title.cfg keys and their checks, the operator rows, the spoken words in
the mode folder, pinHeck left out with its reason, the parity row and MODES.md."""
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools", "jjp_emu"))
sys.path.insert(0, os.path.join(ROOT, "tools", "spooky_emu", "modes"))

from pinball_decryptor.core import accessibility as AC          # noqa: E402
from pinball_decryptor.plugins.stern import accessibility as SA  # noqa: E402
import mkjjpmodes as MJ                                          # noqa: E402
import mkspkmodes as MS                                          # noqa: E402


def _src(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8", errors="replace") as f:
        return f.read().replace("\r\n", "\n")


def test_stern_still_has_the_same_names():
    for n in ("PRESETS", "PRESET_ORDER", "DEFAULT_PRESET", "remap", "preset_value", "WORDS", "number_words",
              "say_score", "NO_VOICE", "voice", "make_words", "trim_silence", "CVD_MENU_HELP", "SPOKEN_MENU_HELP"):
        assert getattr(SA, n) is getattr(AC, n), n


def test_offered():
    class M:
        def __init__(self, key, era=""):
            self.key, self._era = key, era
    for k in ("jjp", "spooky", "pb", "bof", "ap", "dp", "pedretti"):
        assert AC.offered(M(k))
    assert AC.offered(M("stern", "spike2")) and AC.offered(M("stern", "spike3"))
    assert AC.offered(M("stern", "spike1"))                                     # PAD-2513
    assert not AC.offered(M("cgc")) and not AC.offered(M("williams"))


def test_checker_words_match_core():
    assert tuple(MJ.SPEAK_WORDS) == tuple(AC.WORDS)
    assert [MJ.speak_file(i) for i in range(len(AC.WORDS))] == [n for _i, n in AC.word_files()]
    assert MJ.CVD_CHOICES == AC.CVD_CHOICES


def test_number_words():
    def says(n):
        return [AC.WORDS[i] for i in AC.number_words(n)]
    assert says(0) == ["zero"]
    assert says(1234567) == ["one", "million", "two", "hundred", "thirty", "four", "thousand",
                                        "five", "hundred", "sixty", "seven"]


@pytest.mark.parametrize("v,want", [("off", (None, 0)), ("", (None, 0)), ("red_green", (None, 1)),
                                    ("Blue-Yellow", (None, 2)), ("pink", ("must be off, red_green or blue_yellow",
                                                                          None))])
def test_parse_colour_blind(v, want):
    assert MJ.parse_colour_blind(v) == want


def test_title_keys_and_checks():
    kinds = dict(MJ.TITLE_KEYS)
    assert kinds["colour_blind"] == "colour_blind" and kinds["spoken_scores"] == "spoken_scores"
    assert dict(MS.TITLE_KEYS)["colour_blind"] == "colour_blind"
    assert MJ.check_value("colour_blind", "red_green") is None
    assert MJ.check_value("colour_blind", "purple")
    assert MJ.check_value("spoken_scores", "on") is None
    assert MJ.check_value("spoken_scores", "loud")


def test_rows_and_their_help():
    assert MJ.access_rows({}) == []
    rows = MJ.access_rows({"colour_blind": "blue_yellow", "spoken_scores": "on"})
    assert [r["key"] for r in rows] == ["colorblind", "spoken"]
    assert rows[0]["default"] == "Blue-Yellow" and rows[0]["values"] == ["Off", "Red-Green", "Blue-Yellow"]
    assert rows[1]["default"] == "Off" and rows[1]["values"] == ["Off", "On"]
    for r in rows:
        assert len(r["help"]) <= 63, r["help"]
    assert rows[0]["help"] == "Recolors inserts for color blindness. Blue-Yellow by default."
    assert rows[1]["help"] == "Says each player's score at ball end. Off by default."


def test_speak_files_all_or_none(tmp_path):
    d = tmp_path / "speak"
    d.mkdir()
    assert MJ.speak_files(str(tmp_path)) == []
    for i in range(len(AC.WORDS) - 1):
        (d / MJ.speak_file(i)).write_bytes(b"RIFF")
    assert MJ.speak_files(str(tmp_path)) == []          # one short: none ship
    (d / MJ.speak_file(len(AC.WORDS) - 1)).write_bytes(b"RIFF")
    got = MJ.speak_files(str(tmp_path))
    assert len(got) == 34 and got[0][0] == "speak/speak_00_zero.wav"


def test_access_on_builds_with_no_modes(tmp_path):
    assert not MJ.access_on(str(tmp_path))
    (tmp_path / "title.cfg").write_text("spoken_scores = on\n")
    assert MJ.access_on(str(tmp_path))


def test_pinheck_is_left_out_with_a_reason():
    assert "pinheck" not in MS.ACCESS_ENGINES
    for e in ("proc", "freewpc", "unity", "godot"):
        assert e in MS.ACCESS_ENGINES
    port = {"engine": "pinheck", "title": "The Jetsons"}
    assert {"colour_blind", "spoken_scores"} <= MS.keys_not_here(port)
    why = MS._not_here("colour_blind", port, "red_green")
    assert why and "one color each" in why and "own sounds" in why
    assert MS._not_here("colour_blind", port, "off") is None
    assert not ({"colour_blind", "spoken_scores"} & MS.keys_not_here({"engine": "godot"}))


def test_mode_access_sync(tmp_path, monkeypatch):
    from pinball_decryptor.plugins import mode_access as MA
    (tmp_path / "title.cfg").write_text("spoken_scores = off\n")
    (tmp_path / "speak").mkdir()
    (tmp_path / "speak" / "old.wav").write_bytes(b"x")
    assert not MA.sync(str(tmp_path), lambda *a, **k: None)
    assert not (tmp_path / "speak").exists()             # off: the words go

    def fake(cache, log=None):
        os.makedirs(cache, exist_ok=True)
        out = []
        for i, w in enumerate(AC.WORDS):
            p = os.path.join(cache, "%s.wav" % w)
            with open(p, "wb") as f:
                f.write(b"RIFF%d" % i)
            out.append((i, p))
        return out
    monkeypatch.setattr(MA.AC, "make_words", fake)
    (tmp_path / "title.cfg").write_text("spoken_scores = on\n")
    assert MA.sync(str(tmp_path), lambda *a, **k: None) == 34
    assert len(MJ.speak_files(str(tmp_path))) == 34


def test_service_menu_has_the_heading():
    s = _src("pinball_decryptor", "plugins", "jjp", "service_menu.py")
    assert 'ACCESS_HEADING = "ACCESSIBILITY"' in s and "access_rows(title_cfg)" in s


def test_forms_and_widgets():
    for mk in ("jjp", "spooky", "pb"):
        s = _src("pinball_decryptor", "plugins", mk, "custom_modes.py")
        assert '"colour_blind"' in s and '"spoken_scores"' in s, mk
    js = _src("pinball_decryptor", "webui", "static", "js", "tabs", "modes_jjp.js")
    assert 'm.kind === "colour_blind"' in js and 'm.kind === "spoken_scores"' in js


def test_parity_row():
    assert "| Accessibility |" in _src("docs", "guide", "parity.md")


def test_modes_md_documents_it():
    s = _src("tools", "jjp_emu", "MODES.md")
    i = s.index("## Accessibility (PAD-2138)")
    sec = s[i:s.index("\n## ", i + 5)]
    for k in ("`colour_blind = off | red_green | blue_yellow`", "`spoken_scores = on | off`", "speak/speak_NN_",
              "Color Blind", "Spoken Scores", "pinHeck", "ACCESSIBILITY"):
        assert k in sec, k
    assert "| `colour_blind` |" in s and "| `spoken_scores` |" in s


# ---- the C copies: Stern's remap byte for byte, and each runtime's own pieces run against core --------------------
def _cc():
    import shutil
    for c in ("gcc", "cc"):
        if shutil.which(c):
            return [shutil.which(c)]
    try:
        import ziglang  # noqa: F401
    except ImportError:
        return None
    return [sys.executable, "-m", "ziglang", "cc"]


def _lift(text, head):
    i = text.index(head)
    j = text.index("{", i)
    depth = 0
    for k in range(j, len(text)):
        depth += {"{": 1, "}": -1}.get(text[k], 0)
        if depth == 0:
            return text[i:k + 1]
    raise AssertionError(head)


def _stern_remap():
    c = _src("tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
    return _lift(c, "static const short acc_map[2][9][2]") + ";\n\n" + _lift(c, "static unsigned acc_remap(unsigned rgb, int preset)\n{")


def test_pb_remap_is_sterns():
    assert _stern_remap() in _src("tools", "padvm", "pbmodes.h")


#: 4-bit channels, as Pinball Brothers' lamp tables hold them
PB_SAMPLES = [(r << 16) | (g << 8) | b for r in range(16) for g in range(16) for b in range(16)]
SAY = [0, 7, 19, 20, 21, 99, 100, 101, 999, 1000, 1001, 20000, 123456, 1000000, 1234567, 40000000, 999999999,
       1000000000, 2147483647, 123456789012]


def _pb_expected(rgb, preset):
    x = AC.remap(sum(((rgb >> s) & 15) * 17 << s for s in (16, 8, 0)), preset)
    return sum(((((x >> s) & 255) * 15 + 127) // 255) << s for s in (16, 8, 0))


def _run_c(tmp_path, body, main):
    cc = _cc()
    if not cc:
        pytest.skip("no C compiler (gcc or pip ziglang)")
    c = tmp_path / "h.c"
    c.write_text("#include <stdio.h>\n#include <stdint.h>\n" + body + "\nint main(void)\n{\n" + main + "\n    return 0;\n}\n")
    exe = tmp_path / ("h.exe" if os.name == "nt" else "h")
    import subprocess
    r = subprocess.run(cc + ["-O1", "-o", str(exe), str(c)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    return subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout.split()


def test_pb_remap_and_words_run_as_core(tmp_path):
    h = _src("tools", "padvm", "pbmodes.h")
    body = ("#define AC_SAY_MAX 64\nstatic struct { int cvd_on, cvd, n; unsigned char q[AC_SAY_MAX]; } AC;\n"
            + _stern_remap() + "\n" + _src("tools", "padvm", "lamp_map.h") + "\n".join(_lift(h, head) for head in (
                "static uint32_t ac_pb(uint32_t rgb)", "static void ac_q(int w)", "static void ac_below_thousand(unsigned n)",
                "static void ac_number(unsigned long long n)")))
    nums = ", ".join("%dull" % n for n in SAY)
    main = ("    static const unsigned long long say[] = {%s};\n    AC.cvd_on = 1;\n"
            "    for (AC.cvd = 1; AC.cvd <= 2; AC.cvd++)\n        for (unsigned v = 0; v < 4096; v++)\n"
            "            printf(\"%%x\\n\", (unsigned)ac_pb((v >> 8 & 15u) << 16 | (v >> 4 & 15u) << 8 | (v & 15u)));\n"
            "    for (unsigned i = 0; i < sizeof say / sizeof *say; i++) {\n        AC.n = 0; ac_number(say[i]);\n"
            "        for (int k = 0; k < AC.n; k++) printf(\"%%d,\", AC.q[k]);\n        printf(\"\\n\");\n    }") % nums
    got = _run_c(tmp_path, body, main)
    want = ["%x" % _pb_expected(v, p) for p in AC.PRESET_ORDER for v in PB_SAMPLES]
    want += ["".join("%d," % w for w in AC.number_words(n)) for n in SAY]
    assert got[:len(want) - len(SAY)] == want[:len(want) - len(SAY)]
    assert got[len(want) - len(SAY):] == want[len(want) - len(SAY):]


def test_pb_writer_lines():
    sys.path.insert(0, os.path.join(ROOT, "tools", "pb_modes"))
    import mkpbmodes as PB
    port = {"lamp_ids": {"a": 3, "b": 120}, "switch_ids": {"left_button": 5, "right_button": 6}}
    assert PB.access_lines([], port, {"colour_blind": "blue_yellow", "spoken_scores": "on"}) == ["access 2 1 121"]
    assert PB.access_lines([{"spoken_scores": "on"}], port) == ["access 0 1 121"]
    assert PB.access_lines([{"colour_blind": "red_green"}], port) == ["access 1 0 121"]
    assert PB.access_lines([{}], port) == []
    assert PB.level_lines([], port, {"colour_blind": "red_green"}) == ["pbuttons 5 6"]


def test_pb_runtime_rows_and_hooks():
    h = _src("tools", "padvm", "pbmodes.h") + _src("tools", "padvm", "pbselect.h")
    for s in ('"COLOR BLIND"', '"SPOKEN SCORES"', '"colour_blind = %s\\n"', '"spoken_scores = %s\\n"',
              'strcmp(k, "access")', "speak/speak_%02d_%s.wav", "Mix_Playing", "ac_tick(g, ", "ac_set(0, l, rgb, 1)",
              "m->saved_rgb[k] = ac_orig(0, l)"):
        assert s in h, s
    words = h[h.index("ac_word[AC_WORDS] = {"):].split("}", 1)[0]
    assert [w.strip(' "') for w in words.split("{", 1)[1].split(",")] == list(AC.WORDS)
    with open(os.path.join(ROOT, "tools", "padvm", "padvm_pbio.so"), "rb") as f:
        so = f.read()
    for s in (b"COLOR BLIND", b"SPOKEN SCORES", b"spoken scores: the left flipper button held in attract",
              b"%s: lamp %d shown %06x for the game's %06x"):
        assert s in so, s


def test_jjp_runtime_compiles(tmp_path):
    """jjpmodes.c builds at Write time on the user's machine: a lost brace (PAD-2131's merge dropped one) breaks
    every JJP mode build, and no other test here compiled it without gcc."""
    cc = _cc()
    if cc and "ziglang" not in cc and not sys.platform.startswith("linux"):
        cc = None                         # a Mac's own clang has no Linux headers (elf.h): only zig can cross to the game
        try:
            import ziglang  # noqa: F401
            cc = [sys.executable, "-m", "ziglang", "cc"]
        except ImportError:
            pass
    if not cc:
        pytest.skip("no C compiler that builds for Linux")
    tgt = ["-target", "x86_64-linux-gnu"] if "ziglang" in cc else []
    eng = os.path.join(ROOT, "pinball_decryptor", "core", "video_mode", "engine")
    r = subprocess.run(cc + tgt + ["-c", "-fPIC", "-O0", "-std=gnu11", "-Werror=implicit-function-declaration",
                                   "-w", "-I", eng, "-o", str(tmp_path / "m.o"),
                                   os.path.join(ROOT, "tools", "jjp_emu", "jjpmodes.c")],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    assert r.returncode == 0, r.stdout[-2000:]


def _jjp_access():
    return _src("tools", "jjp_emu", "jjp_access.c")


def test_jjp_remap_is_sterns():
    a = _jjp_access()
    mine = _lift(a, "static const short ac_map[2][9][2]") + ";\n\n" + _lift(a, "static unsigned ac_remap(unsigned rgb, int preset)\n{")
    assert mine.replace("ac_map", "acc_map").replace("ac_remap", "acc_remap") == _stern_remap()


def test_jjp_words_run_as_core(tmp_path):
    a = _jjp_access()
    body = ("#define AC_SAY_MAX 128\nstatic struct { unsigned char q[AC_SAY_MAX]; int n, i; } ac_say;\n"
            + "\n".join(_lift(a, head) for head in ("static void ac_q(int w)", "static void ac_below_thousand(unsigned n)",
                                                     "static void ac_number(unsigned long long n)")))
    nums = ", ".join("%dull" % n for n in SAY)
    main = ("    static const unsigned long long say[] = {%s};\n"
            "    for (unsigned i = 0; i < sizeof say / sizeof *say; i++) {\n        ac_say.n = 0; ac_number(say[i]);\n"
            "        for (int k = 0; k < ac_say.n; k++) printf(\"%%d,\", ac_say.q[k]);\n        printf(\"\\n\");\n    }") % nums
    assert _run_c(tmp_path, body, main) == ["".join("%d," % w for w in AC.number_words(n)) for n in SAY]


def test_jjp_words_and_rows_match_the_checker():
    a = _jjp_access()
    words = a[a.index("ac_word[AC_WORDS] = {"):a.index("};", a.index("ac_word[AC_WORDS] = {"))]
    assert tuple(w.strip().strip('"') for w in words.split("{", 1)[1].replace("\n", " ").split(",")) == MJ.SPEAK_WORDS
    rows = MJ.access_rows({"colour_blind": "red_green", "spoken_scores": "on"})
    cvd, spk = rows
    assert '"%s | %s | %s | %%s | "' % (cvd["key"], cvd["label"], ", ".join(cvd["values"])) in a
    assert '"%s %%s by default."' % MJ.CVD_ROW[2] in a
    assert '"%s | %s | %s | %s | %s"' % (spk["key"], spk["label"], ", ".join(spk["values"]), spk["default"], spk["help"]) in a
    assert 'cc_value("", "%s"' % MJ.CVD_ROW[0] in a and 'cc_value("", "%s"' % MJ.SPOKEN_ROW[0] in a
    assert '"speak/speak_%02d_%s.wav"' in a and "speak/" + MJ.speak_file(0) == "speak/speak_%02d_%s.wav" % (0, MJ.SPEAK_WORDS[0])


def test_jjp_runtime_wiring():
    c = _src("tools", "jjp_emu", "jjpmodes.c")
    for line in ('#include "jjp_access.c"', "ac_frame();", "ac_rows();", "ac_media();", "ac_install();",
                 "want |= ac_spoken;", "!pr_on && !ac_wanted()", 'else ac_cfg(k, v);'):
        assert line in c, line
    a = _jjp_access()
    assert '"HookBallEndFinish_", (void *)hk_ac_ball_end' in a and "0x7fffffff, ac_lb_render" in a
    assert '!strcmp(r->key, "colorblind") || !strcmp(r->key, "spoken") ? "ACCESSIBILITY"' in c  # their heading


# ---- Spooky P-ROC (padmodes_proc.py): the same remap and words in Python, run against core ----------------------
def _proc():
    import importlib.util
    path = os.path.join(ROOT, "tools", "spooky_emu", "modes", "proc", "padmodes_proc.py")
    spec = importlib.util.spec_from_file_location("padmodes_proc_pad2138", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.log = lambda msg: None
    return m


def _colours():
    return [sum(((x >> s) & 15) * 17 << s for s in (16, 8, 0)) for x in range(0, 0x1000000, 0x10101 * 3 + 0x11)]


def test_proc_remap_and_words_are_cores():
    P = _proc()
    for preset, k in (("red_green", 1), ("blue_yellow", 2)):
        for c in _colours() + [0xff0000, 0x00ff00, 0x0000ff, 0xffd000, 0xff6000, 0x808080, 0xffffff, 0]:
            assert P.ac_remap(c, k) == AC.remap(c, preset), (hex(c), preset)
    assert tuple(P.AC_WORDS) == tuple(AC.WORDS) == MJ.SPEAK_WORDS
    for n in SAY:
        assert P.ac_number(n) == AC.number_words(n), n
    assert P.AC_CVD_KEYS == MJ.CVD_CHOICES and P.AC_CVD_NAMES == MJ.CVD_NAMES
    assert (P.AC_CVD_ROW, P.AC_SP_ROW) == (MJ.CVD_ROW[1], MJ.SPOKEN_ROW[1])


def test_proc_rows_saved_and_leds(tmp_path):
    P = _proc()
    P.LEVELS["path"] = str(tmp_path / "pad_settings.cfg")
    (tmp_path / "pad_settings.cfg").write_text("spoken_scores = on\n")
    P.load_access({"colour_blind": "blue_yellow", "spoken_scores": "on"}, str(tmp_path))
    assert [r[0] for r in P.access_rows()] == ["Color Blind"]          # PAD-2357: no words, no row
    (tmp_path / "speak").mkdir()
    for _i, n in AC.word_files():
        (tmp_path / "speak" / os.path.basename(n)).write_bytes(b"RIFF")
    P.load_access({"colour_blind": "blue_yellow", "spoken_scores": "on"}, str(tmp_path))
    assert (P.ACCESS["cvd"], P.ACCESS["sp"]) == (2, 1)                 # the title's choice; the saved On
    rows = P.access_rows()
    assert [r[0] for r in rows] == ["Color Blind", "Spoken Scores"] and rows[0][2] == 2
    rows[0][3](1)
    assert P.access_settings_text() == "colour_blind = red_green\nspoken_scores = on\n"
    P.load_access({}, str(tmp_path))
    assert not P.ac_any() and P.access_rows() == [] and P.access_settings_text() == ""
    P.load_access({"colour_blind": "red_green"}, str(tmp_path))       # nothing saved for it: the title's choice

    got = []

    class LED(object):
        def __init__(self, name):
            self.name = name

        def color(self, color):
            return self.color_with_fade(color, 0)                     # the driver's own nested call

        def color_with_fade(self, color, fadetime):
            got.append(color)

        def fade_to_color(self, color):
            got.append(color)

    class G(object):
        leds = [LED("L1"), LED("L2")]
    P.hook_leds(G())
    G.leds[0].color([255, 0, 0])
    G.leds[1].color_with_fade("00ff00", 100)
    G.leds[1].fade_to_color("#0000ff")
    r, g = AC.remap(0xff0000, "red_green"), AC.remap(0x00ff00, "red_green")
    assert got == [[r >> 16, r >> 8 & 255, r & 255], "%06x" % g, "%06x" % AC.remap(0x0000ff, "red_green")]
    P.ACCESS["cvd"] = 0                                                # the row at Off: the game's own colours
    del got[:]
    G.leds[0].color([255, 0, 0])
    assert got == [[255, 0, 0]]


def test_proc_wiring():
    s = _src("tools", "spooky_emu", "modes", "proc", "padmodes_proc.py")
    for line in ("    load_access(title, mode_dir or MODE_DIR)             # PAD-2138",
                 "        hook_leds(game)                                  # PAD-2138: the game's colours and ours",
                 "    text += access_settings_text()                                   # PAD-2138",
                 "    return rows + setting_rows() + access_rows() + theme_rows() + sound_rows()       # PAD-2497, PAD-2367, PAD-2138, PAD-2134",
                 "                    ac_tick(now, self)                      # PAD-2138",
                 "                ac_ball_end(self.game)                      # PAD-2138: said in the page's tick",
                 "or snd_rows_on() or th_rows_on() or ac_any()"):
        assert line in s, line
    # read before any row's boot save (Prolonged Competition's) writes pad_settings.cfg back without its lines
    i = s.index("    load_access(title, mode_dir or MODE_DIR)")
    assert s.index("    load_levels(title, mode_dir or MODE_DIR)") < i < s.index("    load_comp(title)")


# ------------------------------------------------------------------ Godot (Looney Tunes): a story on a real Godot
GD = os.path.join(ROOT, "tools", "spooky_emu", "modes", "godot", "pad_modes.gd")

#: Looney's Leds, cut down: its five colour writes (Leds.gd's own), a value of its own set in _ready
GD_LEDS = """
    extends Node
    const ORBIT_INNER := 1
    var kept := 0
    func _ready():
        kept = 42
    func enable(_n, _p, _o, _rgb, _a, _b):
        _set_color(_n, _rgb[0], _rgb[1], _rgb[2])
    func disable(_n, _p, _b):
        pass
    func _set_color(_num, _r, _g, _b):
        print("STUB set %s %s %s %s" % [_num, _r, _g, _b])
    func _blink(_num, _r, _g, _b, _speed):
        print("STUB blink %s %s %s %s %s" % [_num, _r, _g, _b, _speed])
    func _pulse(_num, _r, _g, _b):
        print("STUB pulse %s %s %s %s" % [_num, _r, _g, _b])
    func _set_color_12bit(_num, _r, _g, _b):
        print("STUB set12 %s %s %s %s" % [_num, _r, _g, _b])
    func _set_color_full_color(_num, _r, _g, _b):
        print("STUB full %s %s %s %s" % [_num, _r, _g, _b])
"""

GD_DRIVER = """
    extends Node
    var P = null
    func drain():
        for i in 200:
            if P.ac_q.is_empty():
                return
            P.ac_busy_to = 0.0
            P.ac_tick()
    func _ready():
        P = get_node("/root/PadModes")
        print("STORY kept %s" % Leds.kept)
        var cs := @CS@
        var r1 := []
        var r2 := []
        for c in cs:
            r1.append(P.ac_remap(c, 1))
            r2.append(P.ac_remap(c, 2))
        print("STORY remap1 %s" % JSON.stringify(r1))
        print("STORY remap2 %s" % JSON.stringify(r2))
        var w := []
        for n in @SAY@:
            w.append(P.ac_number(n))
        print("STORY words %s" % JSON.stringify(w))
        Leds._set_color(7, 255, 0, 0)
        Leds._blink(7, 0, 255, 0, 3)
        Leds._pulse(7, 0, 0, 255)
        Leds._set_color_12bit(7, 15, 0, 0)
        Leds._set_color_full_color(7, 128, 128, 128)
        P._led_on(9, [0, 255, 0])
        var names := []
        for row in P.page_rows():
            names.append("%s=%s" % [row[0], row[1][row[2]]])
        print("STORY rows %s" % ", ".join(names))
        P.ac_sp = 1
        Game.players = [Game.new_player(), Game.new_player()]
        Game.gameplay_active = true
        Game.game_started.emit()
        Game.current_player_index = 1
        Game.current_player = Game.players[1]
        Game.ball += 1
        Game.ball_started.emit(false)
        Game.players[0].data.score = 500
        Game.players[1].data.score = 12345
        Game.ball_ending.emit()
        P.ac_tick()
        drain()
        Game.ball_ending.emit()
        P.ac_tick()
        Game.ball_ended.emit()
        Game.gameplay_active = false
        Game.current_player = null
        Game.players = []
        Game.game_ended.emit()
        Warden.sw_active.emit(86)
        P.ac_tick()
        P.ac_hold_t0 -= 3.0
        P.ac_tick()
        drain()
        Warden.sw_inactive.emit(86)
        for row in P.page_rows():
            if row[0] == "Color Blind":
                P.page_put(row, 2)
        print("STORY %s" % P.save_levels())
        print("STORY file %s" % FileAccess.get_file_as_string("user://pad_settings.cfg").replace("\\n", "|"))
        OS.execute("rm", ["-rf", OS.get_user_data_dir()])
        get_tree().quit()
"""


def _wavs(d):
    import wave
    os.makedirs(d)
    for i, w in enumerate(AC.WORDS):
        with wave.open(os.path.join(d, "speak_%02d_%s.wav" % (i, w)), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(22050)
            f.writeframes(b"\0\0" * 1100)


def test_godot_story(tmp_path):
    import importlib.util
    import uuid
    sys.path.insert(0, os.path.join(ROOT, "tests"))
    spec = importlib.util.spec_from_file_location("pad_t2130_for_2138", os.path.join(ROOT, "tests",
                                                                                     "test_pad2130_spooky_godot.py"))
    t = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(t)
    g = t._godot()
    if g is None:
        pytest.skip("no Godot 4 here (Linux: PAD_GODOT or godot on PATH; Windows: /opt/Godot_v4* in WSL Ubuntu)")
    root = str(tmp_path / "proj")
    t._project(root, "pad2138_t_%s" % uuid.uuid4().hex[:10])
    with open(os.path.join(root, "stubs", "leds.gd"), "w", encoding="utf-8", newline="\n") as f:
        f.write(t._gd(GD_LEDS))
    d = os.path.join(root, "pad", "modes")
    with open(os.path.join(d, "title.cfg"), "w", encoding="utf-8", newline="\n") as f:
        f.write("colour_blind = red_green\nspoken_scores = on\n")
    _wavs(os.path.join(d, "speak"))
    cs = _colours() + [0xff0000, 0x00ff00, 0x0000ff, 0xffd000, 0xff6000, 0x808080, 0xffffff, 0]
    with open(os.path.join(root, "driver.gd"), "w", encoding="utf-8", newline="\n") as f:
        f.write(t._gd(GD_DRIVER).replace("@CS@", str(cs)).replace("@SAY@", str(SAY)))
    lines = t._story(g, root, "x")
    text = "\n".join(lines)

    def story(tag):
        return next(ln for ln in lines if ln.startswith("STORY " + tag + " "))[len("STORY " + tag + " "):]
    import json
    assert json.loads(story("remap1")) == [AC.remap(c, "red_green") for c in cs]
    assert json.loads(story("remap2")) == [AC.remap(c, "blue_yellow") for c in cs]
    assert json.loads(story("words")) == [AC.number_words(n) for n in SAY]
    assert story("kept") == "42"
    # the game's five colour writes and ours, each remapped once
    red, green, blue = (AC.remap(c, "red_green") for c in (0xff0000, 0x00ff00, 0x0000ff))
    b3 = lambda x: " ".join(str(x >> s & 255) for s in (16, 8, 0))
    assert "STUB set 7 %s" % b3(red) in text
    assert "STUB blink 7 %s 3" % b3(green) in text
    assert "STUB pulse 7 %s" % b3(blue) in text
    assert "STUB set12 7 %s" % " ".join(str(round((red >> s & 255) / 17)) for s in (16, 8, 0)) in text
    assert "STUB full 7 128 128 128" in text
    assert "STUB set 9 %s" % b3(green) in text
    assert "colour-blind inserts: res://stubs/leds.gd's _set_color/_blink/_pulse/_set_color_12bit/" \
           "_set_color_full_color remapped" in text
    assert "colour-blind inserts: Red-Green on the settings page" in text
    assert "spoken scores: Off on the settings page; 34 of 34 words in" in text
    assert "STORY rows Color Blind=Red-Green, Spoken Scores=Off" in text
    assert 'spoken scores: the ball ended - says "%s"' % AC.spoken(AC.say_score(2, 12345)) in text
    assert "spoken scores: player 2's ball ended again at the same score - said once" in text
    assert 'spoken scores: the left flipper button held in attract - says "%s %s"' % (
        AC.spoken(AC.say_score(1, 500)), AC.spoken(AC.say_score(2, 12345))) in text, \
        "\n".join(ln for ln in lines if "spoken" in ln or "settings page" in ln or "STORY" in ln)
    assert "spoken scores: %d words played" % len(AC.say_score(2, 12345)) in text
    assert "did not load" not in text
    assert "colour-blind inserts: Blue-Yellow" in text
    assert "colour_blind = blue_yellow|spoken_scores = on|" in story("file")


def test_godot_wiring():
    with open(GD, encoding="utf-8") as f:
        s = f.read()
    for pin in ("ac_load(title)      # PAD-2138", "text += ac_settings_text()      # PAD-2138",
                "rows += ac_rows()      # PAD-2138",
                "if row[3] == AC_CVD_ID or row[3] == AC_SP_ID:      # PAD-2138",
                "elif ac_any() or not settings.is_empty():     # PAD-2138", "ac_hook_leds()      # PAD-2138",
                "_Ev.ball_ending.connect(ac_ball_end)", "if ac_cvd_on or ac_sp_on:      # PAD-2138",
                'ac_player.bus = "voice"', "c if ac_hooked or ac_cvd == 0 else ac_rgb(n, c[0], c[1], c[2])"):
        assert pin in s, pin
    MJW = MJ.CVD_NAMES
    assert '["Off", "Red-Green", "Blue-Yellow"]' in s and tuple(MJW) == ("Off", "Red-Green", "Blue-Yellow")
    assert 'AC_CVD_ROW := "%s"' % MJ.CVD_ROW[1] in s and 'AC_SP_ROW := "%s"' % MJ.SPOKEN_ROW[1] in s


# ---- Spooky Unity: PadAccess.cs and each framework's glue --------------------------------------------------------
UNITY = os.path.join(ROOT, "tools", "spooky_emu", "modes", "unity")


def _unity(name):
    return _src("tools", "spooky_emu", "modes", "unity", name)


def _mono():
    """mcs and mono here, else Ubuntu's under WSL on Windows, else None."""
    import shutil
    if shutil.which("mcs") and shutil.which("mono"):
        return [], lambda p: p
    if os.name == "nt" and shutil.which("wsl"):
        try:
            ok = subprocess.run(["wsl", "-d", "Ubuntu", "-e", "which", "mcs", "mono"], capture_output=True,
                                timeout=60).returncode == 0
        except (OSError, subprocess.SubprocessError):
            ok = False
        if ok:
            def wpath(p):
                p = os.path.abspath(p).replace("\\", "/")
                return "/mnt/" + p[0].lower() + p[2:]
            return ["wsl", "-d", "Ubuntu", "-e"], wpath
    return None


def test_unity_remap_and_words_run_as_core(tmp_path):
    m = _mono()
    if m is None:
        pytest.skip("no mcs/mono")
    pre, wp = m
    a = _unity("PadAccess.cs")
    tables = a[a.index("    static readonly int[][,] Map"):a.index("    const float Hold")]
    code = a[a.index("    static int Posmod"):a.index("    public static string WordPath")]
    cols = _colours() + [0xff0000, 0x00ff00, 0x0000ff, 0xffd000, 0xff6000, 0x808080, 0xffffff, 0]
    src = ("using System;\nusing System.Collections.Generic;\npublic static class T {\n" + tables + code +
           "    public static void Main(string[] a) {\n"
           "        foreach (var s in a) {\n"
           "            if (s[0] == 'n') { Console.WriteLine(string.Join(\" \", Number(long.Parse(s.Substring(1))).ConvertAll(i => Words[i]).ToArray())); continue; }\n"
           "            int v = int.Parse(s); Console.WriteLine(Remap(v, 1) + \" \" + Remap(v, 2));\n"
           "        }\n    }\n}\n")
    cs = tmp_path / "t.cs"
    cs.write_text(src, encoding="utf-8")
    exe = tmp_path / "t.exe"
    r = subprocess.run(pre + ["mcs", "-out:" + wp(str(exe)), wp(str(cs))], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    r = subprocess.run(pre + ["mono", wp(str(exe))] + [str(c) for c in cols] + ["n%d" % n for n in SAY],
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    out = r.stdout.splitlines()
    for c, line in zip(cols, out):
        assert line == "%d %d" % (AC.remap(c, "red_green"), AC.remap(c, "blue_yellow")), hex(c)
    for n, line in zip(SAY, out[len(cols):]):
        assert line.split() == [AC.WORDS[i] for i in AC.number_words(n)], n
    assert len(out) == len(cols) + len(SAY)


def test_unity_words_and_rows_match_the_checker():
    a = _unity("PadAccess.cs")
    words = a[a.index("Words = {"):a.index("};", a.index("Words = {"))]
    assert [w.strip().strip('"') for w in words.split("{", 1)[1].replace("\n", " ").split(",")] == list(MJ.SPEAK_WORDS)
    assert 'CvdRow = "%s"' % MJ.CVD_ROW[1] in a and 'SpRow = "%s"' % MJ.SPOKEN_ROW[1] in a
    assert "Hold = 2f, Gap = 0.04f, Again = 30f" in a
    assert 'string.Format("speak_{0:00}_{1}.wav", i, Words[i])' in a


def test_unity_wiring():
    m = _unity("PadModes.cs")
    for pin in ("PadAccess.Load(title, modeDir);", "PadAccess.Saved(got);", "PadAccess.SaveLines(sb);",
                "PadAccess.AddRows(rows);", "PadAccess.Ready();", "PadAccess.Tick(this);",
                "PadAccess.BallEnd(Glue.Player(), Glue.PlayerScore());", "PadAccess.BallStart(Glue.Player(), ball);",
                "PadSounds.Rowed || PadThemes.Rowed || PadAccess.Any)) return;"):
        assert pin in m, pin
    assert m.count("PadAccess.Light(") >= 3 and "PadAccess.Light(" in _unity("PadLights.cs")
    assert '"$HERE/PadAccess.cs"' in _unity("build.sh")
    a = _unity("PadAccess.cs")
    assert "public static Color32 Ours(string led, Color32 c) { return Hooked || Cvd == 0 ? c : Colour(led, c); }" in a
    assert "if (inGame > 0 || (p == 0 && to == null)) return;" in a     # a game LED call inside another is remapped once


# each framework's detours: the game's lowest colour writes, by the names in its own code
UNITY_HOOKS = {
    "glue_scooby.cs": ['"set_led", "AcSet"', '"set_led_full_color", "AcFull"', '"set_led_12_bit", "AcTwelve"',
                       '"breathe_led", "AcBreathe"', '"chirp_led", "AcChirp"', '"blink_led", "AcBlink"',
                       '"set_n_leds", "AcSetN"', '"blink_n_leds", "AcBlinkN"', '"set_all_leds", "AcAll"',
                       '"crossfade_led", "AcFade"', "typeof(Warden)"],
    "glue_bj.cs": ['PadAccess.Hook(typeof(SerialWriteQueue), "updateLight", new[] { typeof(SerialLED) }, "AcUpdate", got)',
                   "light.needsWardenUpdate = false;", "Warden.set_led_full_color(n, c, false)"],
    "glue_ed.cs": ['"led_color_out", "AcSet"', '"blink_light_out", "AcBlink"', '"pulse_light_out", "AcPulse"',
                   '"set_all_leds", "AcAll"', "typeof(warden)"],
    "glue_pc.cs": ['"led_color_send", "AcSet"', '"pulseLightSend", "AcPulse"', '"blinkLightSend", "AcBlink"',
                   "typeof(pinAPI)", 'PadAccess.Hook(typeof(Pinotar), "pinotar_send", new[] { typeof(byte[]) }, "AcSend", got)',
                   "if (k == 0x3E && cmd[2] == 0xFB)", "if (c == cmd) c = (byte[])cmd.Clone();"],
}


@pytest.mark.parametrize("glue", sorted(UNITY_HOOKS))
def test_unity_glue_hooks(glue):
    g = _unity(glue)
    assert "public static string AccessHook()" in g
    for pin in UNITY_HOOKS[glue]:
        assert pin in g, pin
    # every replacement is a static method of Glue's, named as AccessHook asks for it
    import re
    for ours in re.findall(r'"(Ac[A-Z]\w*)"', g):
        assert re.search(r"static void %s\(" % ours, g), ours


def test_unity_prebuilts_have_it():
    for t in ("scooby_doo", "beetlejuice", "halloween_78", "ultraman", "texas_chainsaw", "evil_dead"):
        with open(os.path.join(UNITY, "prebuilt", t, "PadModes.dll"), "rb") as f:
            b = f.read()
        for name in (b"PadAccess", b"AccessHook", b"Color Blind", b"Spoken Scores"):
            assert name in b or name.decode().encode("utf-16-le") in b, (t, name)
