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
    for k in ("jjp", "spooky", "pb"):
        assert AC.offered(M(k))
    assert AC.offered(M("stern", "spike2")) and AC.offered(M("stern", "spike3"))
    assert not AC.offered(M("stern", "spike1")) and not AC.offered(M("williams"))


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
            + _stern_remap() + "\n" + "\n".join(_lift(h, head) for head in (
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
    h = _src("tools", "padvm", "pbmodes.h")
    for s in ('"COLOR BLIND"', '"SPOKEN SCORES"', '"colour_blind = %s\\n"', '"spoken_scores = %s\\n"',
              'strcmp(k, "access")', "speak/speak_%02d_%s.wav", "Mix_Playing", "ac_tick(g, ", "ac_put(0, l, m->rgb)",
              "m->saved_rgb[k] = ac_orig(0,"):
        assert s in h, s
    words = h[h.index("ac_word[AC_WORDS] = {"):].split("}", 1)[0]
    assert [w.strip(' "') for w in words.split("{", 1)[1].split(",")] == list(AC.WORDS)
    with open(os.path.join(ROOT, "tools", "padvm", "padvm_pbio.so"), "rb") as f:
        so = f.read()
    for s in (b"COLOR BLIND", b"SPOKEN SCORES", b"spoken scores: the left flipper button held in attract",
              b"colour-blind inserts: lamp %d shown %06x for the game's %06x"):
        assert s in so, s


def test_jjp_runtime_compiles(tmp_path):
    """jjpmodes.c builds at Write time on the user's machine: a lost brace (PAD-2131's merge dropped one) breaks
    every JJP mode build, and no other test here compiled it without gcc."""
    cc = _cc()
    if not cc:
        pytest.skip("no C compiler")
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
