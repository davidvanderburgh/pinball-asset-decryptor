"""PAD-2609: a project's own lamp colours - the maths and its copies, what is kept, and what the card's file says."""
import os
import re
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import lamp_colours as LC
from pinball_decryptor.plugins.stern import accessibility as AC

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
LIGHTFX = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "core", "lightfx.js")
SAMPLES = [(r << 16) | (g << 8) | b for r in range(0, 256, 17) for g in range(0, 256, 51) for b in range(0, 256, 15)]
MAPS = [{}, {"red": "#00b4a0", "yellow": "#ff5aa0", "white": "#ffb060"},
        {"red": "#ffffff", "green": "#002800", "purple": "#000000", "magenta": "#123456"},
        {k: "#%06x" % (0x2f1b77 * (i + 3) & 0xffffff) for i, k in enumerate(LC.COLOURS)}]


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _lift(text, head):
    i = text.index(head)
    depth = 0
    for k in range(text.index("{", i), len(text)):
        depth += {"{": 1, "}": -1}.get(text[k], 0)
        if depth == 0:
            return text[i:k + 1]
    raise AssertionError(head)


def test_no_map_changes_nothing():
    assert all(LC.remap(c, {}) == c for c in SAMPLES + list(LC.GAME_COLOURS.values()))


def test_each_game_colour_lands_on_its_pick_and_the_rest_stay():
    for m in MAPS:
        for k, c in LC.GAME_COLOURS.items():
            assert LC.remap(c, m) == (int(m[k][1:], 16) if k in m else c), (k, m)


def test_a_fade_follows_its_colour():
    m = MAPS[1]
    half = LC.remap(0x800000, m)
    want = LC.remap(0xff0000, m)
    assert all(abs(((half >> s) & 255) - ((want >> s) & 255) * 128 / 255) <= 1 for s in (16, 8, 0))
    assert LC.remap(0, m) == 0


def test_the_hues_are_the_runtimes():
    rt, js = _read(RUNTIME), _read(LIGHTFX)
    nums = lambda t: tuple(int(n, 0) for n in re.findall(r"0x[0-9a-f]+|\d+", t))          # noqa: E731
    assert nums(_lift(rt, "own_hue[9] =").split("=")[1]) == LC.HUES
    assert nums(_lift(rt, "own_game[9] =").split("=")[1]) == tuple(LC.GAME_COLOURS.values())
    assert nums(js.split("const OWN_HUES = [")[1].split("]")[0]) == LC.HUES
    assert nums(_lift(js, "export const LAMP_COLOURS =").split("=")[1]) == tuple(LC.GAME_COLOURS.values())


@pytest.mark.skipif(not shutil.which("node"), reason="no node")
def test_the_picture_copy_gives_the_same_bytes(tmp_path):
    import json
    js = _read(LIGHTFX)
    body = js[js.index("export const LAMP_COLOURS"):js.index("// PAD-1589: an RGB insert's color c")]
    script = tmp_path / "own.js"
    script.write_text(body.replace("export ", "") + "\nconst out = [];\nfor (const m of %s) for (const c of %s) "
                      "out.push(ownRemap(c, m));\nconsole.log(out.join(' '));\n" % (json.dumps(MAPS), SAMPLES),
                      encoding="utf-8")
    got = subprocess.run(["node", str(script)], capture_output=True, text=True, check=True).stdout.split()
    assert [int(x) for x in got] == [LC.remap(c, m) for m in MAPS for c in SAMPLES]


@pytest.mark.skipif(not (shutil.which("gcc") or shutil.which("cc")), reason="no C compiler")
def test_the_runtimes_copy_gives_the_same_bytes(tmp_path):
    rt = _read(RUNTIME)
    src = ("#include <stdio.h>\nstatic struct { unsigned own[9]; } acc;\n"
           + _lift(rt, "static const unsigned own_game[9] =") + ";\n" + _lift(rt, "static const int own_hue[9] =") + ";\n"
           + _lift(rt, "static int own_delta(int k, int sh)") + "\n"
           + _lift(rt, "static unsigned own_remap(unsigned rgb)\n{")
           + "\nint main(void){static const unsigned s[]={%s};static const unsigned m[][9]={%s};unsigned i,p,k;"
             "for(p=0;p<sizeof m/sizeof m[0];p++){for(k=0;k<9;k++)acc.own[k]=m[p][k];"
             "for(i=0;i<sizeof s/sizeof s[0];i++)printf(\"%%u \",own_remap(s[i]));}return 0;}\n"
           % (",".join(map(str, SAMPLES)), ",".join("{%s}" % ",".join(map(str, LC.targets(m))) for m in MAPS)))
    c = tmp_path / "own.c"
    c.write_text(src, encoding="utf-8")
    exe = tmp_path / "own"
    subprocess.run([shutil.which("gcc") or shutil.which("cc"), "-O1", "-o", str(exe), str(c)], check=True)
    got = subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout.split()
    assert [int(x) for x in got] == [LC.remap(c, m) for m in MAPS for c in SAMPLES]


def test_an_insert_without_a_blue_light_keeps_the_games_colors():
    """Godzilla's BUILDING FIRE inserts have red and green lights only: a blue pick there would be a dark insert."""
    from pinball_decryptor.plugins.stern import mode_project as MP, playfield_art as PA
    places = {i["name"]: i for i in PA.insert_places(os.path.join(MP.PORTS_DIR, "godzilla_le-1.17.port"))}
    assert not places["BUILDING FIRE LEFT 1"]["full"] and not places["BUILDING FIRE LEFT 1"]["mono"]
    assert places["BIG LOOP"]["full"]
    with open(RUNTIME, encoding="utf-8") as f:
        c = f.read()
    assert "return !x->mono && x->light[0] && x->light[1] && x->light[2];" in c
    assert "own ? own_can(k) ? own_remap(rgb) : rgb" in c and "own_can(from) && own_can(to)" in c


@pytest.mark.skipif(not (shutil.which("gcc") or shutil.which("cc")), reason="no C compiler")
def test_a_light_no_layer_holds_shows_its_base_slot(tmp_path):
    """A light lit only from the slots under the layers, which the runtime once read as dark."""
    rt = _read(RUNTIME)
    src = ("#include <stdio.h>\n#include <string.h>\ntypedef unsigned long pm_addr;\n#define PM_PTR sizeof(pm_addr)\n"
           "static struct { unsigned char *group; } lamp_layer[2]; static int n_lamp_layers;\n"
           "static pm_addr heads[2], count = 8, blink; static pm_addr base[2];\n"
           "static unsigned char bs[8*40], ls[8*40], g[64];\n"
           "static pm_addr data(const char *n){return !strcmp(n,\"lamp_layers\")?(pm_addr)heads:!strcmp(n,\"light_count\")?"
           "(pm_addr)&count:!strcmp(n,\"lamp_base\")?(pm_addr)base:!strcmp(n,\"lamp_base_blink\")?(pm_addr)&blink:0;}\n"
           "static long pm_port_value(const char *n,long f){(void)n;return f;}\n"
           + "\n".join(_lift(rt, h) for h in (
               "static unsigned char *lamp_slot(unsigned char *group, unsigned light)",
               "static unsigned char *lamp_first_layer(void)", "static unsigned char *lamp_next_layer(unsigned char *g)",
               "static int stock_base_level(unsigned light)", "static int stock_game_level(unsigned light)"))
           + "\nint main(void){base[0]=(pm_addr)bs;*(pm_addr*)g=(pm_addr)ls;heads[1]=(pm_addr)g;"
             "bs[3*40+2]=200;printf(\"%d \",stock_game_level(3));"                     # no layer holds it: the base
             "ls[3*40+2]=90;printf(\"%d \",stock_game_level(3));"                      # a layer's level, alpha 0: still
             "ls[3*40+3]=255;printf(\"%d \",stock_game_level(3));"                     # the layer holds it
             "ls[3*40+2]=0;printf(\"%d \",stock_game_level(3));"                       # held dark: dark, not the base
             "ls[3*40+3]=0;bs[3*40+0x21]=1;printf(\"%d \",stock_game_level(3));"       # blinking, off
             "blink=1;printf(\"%d\",stock_game_level(3));return 0;}\n")
    c = tmp_path / "base.c"
    c.write_text(src, encoding="utf-8")
    exe = tmp_path / "base"
    subprocess.run([shutil.which("gcc") or shutil.which("cc"), "-O1", "-o", str(exe), str(c)], check=True)
    assert subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout.split() == [
        "200", "200", "90", "0", "0", "200"]


def test_every_port_with_lamp_layers_names_its_base_lights():
    from pinball_decryptor.plugins.stern import mode_project as MP, portgen
    seen = blinks = 0
    for f in sorted(os.listdir(MP.PORTS_DIR)):
        if not f.endswith(".port"):
            continue
        d = MP.read_port(os.path.join(MP.PORTS_DIR, f))["data"]
        if "lamp_layers" not in d or "light_count" not in d:
            assert f == "turtles_pro-1.58.port", f
            continue
        seen += 1
        assert d["lamp_base"] not in (d["lamp_layers"], d["light_count"]), f       # Godzilla LE 1.17: side by side
        if "lamp_base_blink" in d:
            blinks += 1
            assert d["lamp_base_blink"] - d["lamp_base"] in (0x710, 0x714, 0x718), f
    assert seen >= 80 and blinks >= 71
    assert portgen.generated("data", "lamp_base 0x0078d3ac") and portgen.generated("data", "lamp_base_blink 0x1")


def test_the_base_lights_are_found_in_a_builds_own_code():
    """A program with only the shape lampbase follows, the light count right before the record as on Godzilla LE 1.17."""
    from pinball_decryptor.plugins.stern import lampbase
    movw = lambda r, v: 0xE3000000 | (v >> 12 & 15) << 16 | r << 12 | v & 0xFFF
    movt = lambda r, v: movw(r, v >> 16) | 0x00400000
    bl = lambda at, to: 0xEB000000 | (to - at - 2) & 0xFFFFFF
    heads, count, rec = 0x7BE7AC, 0x7C55B8, 0x7C55BC
    w = [movw(3, heads), movt(3, heads), 0xE5930004, 0xE12FFF1E,                    # the getter
         0xE92D4FF0, movw(4, rec), movt(4, rec), movw(5, count), movt(5, count),    # push; the two addresses
         0xE594E000, 0xE08EE006, 0xE5943008, 0xE5953000,                            # [rec]; + slot; [rec+8]; [count]
         0xE5DE3021, 0xE3530000, 0x1A000001, bl(16, 0), 0xE8BD8FF0,                 # slot +0x21; bne; the getter; pop
         0xE5943714]                                                                # the flag
    w[15] = 0x1A000000 | (18 - 15 - 2)

    class Program:
        words = w
        _refs = {(heads, 400): [("movw", 0, 1)]}
        va = staticmethod(lambda i: 0x8000 + 4 * i)
        bl_index = staticmethod(lambda: {0x8000: [16]})
    assert lampbase.find(Program, heads, count) == (rec, rec + 0x714)
    assert lampbase.lines(Program, heads, count)[1:] == ["data lamp_base              0x007c55bc",
                                                         "data lamp_base_blink        0x007c5cd0"]


def test_what_a_map_may_hold():
    assert LC.clean({"red": "#FF0000", "blue": "#ABCDEF", "teal": "#000000", "green": "red", "white": 5}) == {"blue": "#abcdef"}
    assert LC.clean(None) == LC.clean([1]) == {}


def test_kept_with_the_project(tmp_path):
    p = str(tmp_path)
    assert AC.lamp_colours(p) == {"on": False, "map": {}} and AC.load_lamp_colours(p) == {}
    AC.save_lamp_colours(p, True, MAPS[1])
    assert AC.load_lamp_colours(p) == MAPS[1]
    was = AC.save_lamp_colours(p, False, MAPS[1])
    assert was == {"on": True, "map": MAPS[1]}
    assert AC.load_lamp_colours(p) == {} and AC.lamp_colours(p)["map"] == MAPS[1]
    AC.save_lamp_colours(p, False, {})
    from pinball_decryptor.core import staged_changes
    assert AC.LAMP_COLOURS_KEY not in staged_changes.load(p)


def test_the_cards_file():
    plain = AC.cfg_text("red_green", 0x1234, only=True)
    assert "colors\t" not in plain and AC.cfg_text("red_green", 0x1234, only=True, colors={}) == plain
    line = [x for x in AC.cfg_text(colors=MAPS[1], only=True).splitlines() if x.startswith("colors\t")]
    assert line == ["colors\t0x00b4a0,0xff6000,0xff5aa0,0x00ff00,0x00ffff,0x0000ff,0x8000ff,0xff00ff,0xffb060"]


def _title(key):
    from pinball_decryptor.plugins.stern import mode_project as MP
    return next(p for k, p in sorted(MP.profiles().items()) if k.startswith(key))


def test_which_titles_take_it():
    assert AC.title_refusal(None, "colors") == AC.NO_TITLE
    assert AC.title_refusal(_title("godzilla_le"), "colors") == ""
    # PAD-2635: a Spike 3 title by its own port, as every other
    from pinball_decryptor.plugins.stern import mode_project as MP
    a64 = [p for p in MP.profiles().values() if getattr(p, "arch", "arm") == "a64"]
    assert a64 and "" in {AC.title_refusal(p, "colors") for p in a64}
    for p in a64:
        assert AC.title_refusal(p, "colors") == AC.title_refusal(p, "cvd"), p.key


def test_the_build_takes_a_map_alone(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import engine, handicap, mode_write
    prof = _title("godzilla_le")
    monkeypatch.setattr(handicap, "project_title", lambda *a, **k: prof)
    monkeypatch.setattr(mode_write, "host_refusal", lambda: "")
    p, said = str(tmp_path), []

    def build(device=False):
        return engine._access_for_build(p, device, lambda m, lv="info": said.append(m), ext4_available=lambda: (True, ""))

    assert build() == (None, "", False, False, {}) and not said
    AC.save_lamp_colours(p, True, {})
    assert build()[0] is None                           # ticked with nothing changed: nothing to write
    AC.save_lamp_colours(p, True, MAPS[1])
    assert build() == (prof, "", False, False, MAPS[1])
    assert build(True)[0] is None and said[-1].startswith("Lamp colors: left out")


def test_the_card_gets_the_file_for_a_map_alone(tmp_path):
    from pinball_decryptor.plugins.stern import mode_write
    result = SimpleNamespace(profile=_title("godzilla_le"), lines=[], access_file=None)
    mode_write.access_into(result, None, str(tmp_path / "s"), {"colors": MAPS[1]}, only=True)
    text = _read(result.access_file)
    assert "colors\t0x00b4a0," in text and "cvd" not in text and "only" in text


def test_the_write_page_sees_it(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import handicap
    from pinball_decryptor.webui import write_scan
    monkeypatch.setattr(handicap, "project_title", lambda *a, **k: _title("godzilla_le"))
    p, stern = str(tmp_path), SimpleNamespace(key="stern")
    assert write_scan.lamp_colour_rows(stern, p) == []
    a = write_scan.fingerprint(None, p, 0, True)
    AC.save_lamp_colours(p, True, MAPS[1])
    assert [r[0] for r in write_scan.lamp_colour_rows(stern, p)] == ["lamp colors: 3 changed"]
    assert write_scan.fingerprint(None, p, 0, True) != a
    AC.save_lamp_colours(p, False, MAPS[1])
    assert write_scan.lamp_colour_rows(stern, p) == []
