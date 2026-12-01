"""PAD-1715: Godzilla's video modes on the real machine - the start menu's MODE CHALLENGE entry walks folders (David:
"a drill down where you select the video mode first and then select one of the video modes from there"), and the
game's own mystery award is an event a mode can start on ("they should be started by a mystery award at the scoop")."""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
RUNTIME = os.path.join(SDK, "pad_mode_runtime.c")
PORTS = os.path.join(SDK, "ports")
CC = shutil.which("gcc") or shutil.which("cc")
needs_cc = pytest.mark.skipif(not CC or os.name == "nt", reason="needs a C compiler (WSL or Linux)")
LE_CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"


def _rt():
    with open(RUNTIME, encoding="utf-8") as f:
        return f.read()


def _lift(src, signature):
    i = src.index(signature)
    while src.find(";", i) < src.find("{", i):
        i = src.index(signature, i + 1)
    depth = 0
    for k in range(src.index("{", i), len(src)):
        depth += {"{": 1, "}": -1}.get(src[k], 0)
        if depth == 0:
            return src[i:k + 1]
    raise AssertionError("unbalanced braces after " + signature)


@needs_cc
def test_the_entry_shows_a_folder_as_one_step_and_opens_it(tmp_path):
    src = _rt()
    code = "#include <stdio.h>\n" + "\n".join(_lift(src, s) for s in (
        "static int challenge_frame_step(", "static int challenge_frame_items(", "static int challenge_frame_shut(")) + r"""
static void show(const char *what, const int *items, int m)
{
    int k;
    printf("%s", what);
    for (k = 0; k < m; k++) printf(" %d", items[k]);
    printf("\n");
}
int main(void)
{
    /* thirteen modes in no folder, then four in one (its first at 13), then one more in none */
    int fold[18], items[18], top[18], m, mt, k, sub;
    unsigned eat;
    for (k = 0; k < 18; k++) fold[k] = k >= 13 && k < 17 ? 13 : -1;
    mt = challenge_frame_items(18, fold, -1, top);
    show("top", top, mt);
    m = challenge_frame_items(18, fold, 13, items);
    show("in", items, m);
    /* inside, from its first: three right presses step, the fourth goes past the end - out to the folder */
    sub = 0;
    for (k = 0; k < 4; k++) {
        sub = challenge_frame_step(m, sub, 0, 1, &eat);
        printf("right %d %u\n", sub, eat);
    }
    printf("shut %d\n", challenge_frame_shut(top, mt, 13));
    sub = challenge_frame_step(m, 0, 1, 0, &eat);      /* a left press on its first: past that end too */
    printf("left %d %u\n", sub, eat);
    /* no folders: every mode a step of its own, as before */
    for (k = 0; k < 18; k++) fold[k] = -1;
    printf("flat %d\n", challenge_frame_items(18, fold, -1, top));
    return 0;
}
"""
    (tmp_path / "t.c").write_text(code)
    r = subprocess.run([CC, "-std=gnu17", "-Wall", "-Werror", "-o", str(tmp_path / "t"), str(tmp_path / "t.c")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = subprocess.run([str(tmp_path / "t")], capture_output=True, text=True, timeout=30).stdout.splitlines()
    assert out[0].split()[1:] == [str(k) for k in range(13)] + ["-14", "17"]   # 15 steps: the folder one of them
    assert out[1].split()[1:] == ["13", "14", "15", "16"]
    assert out[2:6] == ["right 1 2", "right 2 2", "right 3 2", "right 3 0"]   # past the last: the press not eaten
    assert out[6] == "shut 13"                                                   # (the frame eats it, shuts it)
    assert out[7] == "left 0 0"
    assert out[8] == "flat 18"


def test_the_frame_walks_the_folder_and_action_on_it_opens_it():
    src = _rt()
    frame = _lift(src, "static void challenge_menu_frame(")
    # folders only where the Action button is known, not a `moved` (Spike 3) menu
    assert "if (moved || !coop_action || !own_challenge[own[k]].folder[0]) continue;" in frame
    assert "frame_sub = challenge_frame_step(m, frame_sub, lp, rp, &eat);" in frame
    assert "frame_sub = challenge_frame_shut(top, mt, frame_folder);" in frame      # past either end: out to it
    assert "name = item < 0 ? own_challenge[own[-1 - item]].folder : own_challenge[own[item]].name;" in frame
    assert "own_pending = item < 0 ? -1 : own[item];" in frame                  # a folder picks no mode
    assert "frame_folder = -1;                                   /* PAD-1715: off the entry" in frame
    assert "|| frame_resay)" in frame                                           # the first mode of a new-opened folder said
    assert "sty_menu_hint(0);" in frame                                         # the hint line follows the folder
    # Action (or Start) pressed on a folder is the folder's at the switch drain, before the style step's edge: kept
    # from the game until released (coop_hides), so Godzilla's menu never sees it and stays up - holding back the game
    # start it began left the menu for attract either way (emulator)
    edge = _lift(src, "static int challenge_frame_edge(")
    assert "if (id && id == frame_eat_id) frame_eat_id = 0;" in edge and "frame_eat_id = id;" in edge
    assert edge.index("frame_eat_id = id;") < edge.index("if (id != coop_action) {") < edge.index(
        "frame_folder = frame_shows_folder;") < edge.index("frame_resay = 1;")
    assert "!challenge_frame_hint_folder()) return 0;" in edge
    coop = _lift(src, "static void coop_edge(")
    assert coop.index("if (challenge_frame_edge(id, (level & 1u) == closed)) return;") < coop.index(
        "coop_go_edge(") < coop.index("sty_menu_edge(")
    hides = _lift(src, "static int coop_hides(unsigned id)")
    assert hides.index("if (id && id == frame_eat_id) return 1;") < hides.index("sty_menu_owns_action()")
    wrap = _lift(src, "static unsigned coop_start_game_wrap(")
    assert "challenge_frame_folder_held" not in src
    assert wrap.index("challenge_frame_stale();") < wrap.index("sty_menu_held()") < wrap.index("lb_start_game(")
    assert "challenge_menu_frame_poll" not in src and "DBG1715" not in src
    stale = _lift(src, "static void challenge_frame_stale(")
    assert "pm_ms() - (frame_ms & ~1ul) <= 3000ul" in stale and "own_pending = -1;" in stale
    hint = _lift(src, "static void sty_menu_hint(int chooser)")
    assert "if (!chooser && challenge_frame_hint_folder()) {" in hint
    assert _lift(src, "static const char *challenge_frame_hint_words(").count("USE FLIPPERS TO CHANGE / ACTION TO OPEN") == 1
    api = _lift(src, "int pm_challenge_folder(")
    assert "own_challenge[k].by != current" in api                              # the adder only
    with open(os.path.join(SDK, "pad_mode.h"), encoding="utf-8") as f:
        assert "int pm_challenge_folder(unsigned slot, const char *words);" in f.read()
    assert re.search(r"#define N_OWN_CHALLENGE 32\b", src)


def test_a_challenge_hat_names_its_folder():
    from pinball_decryptor.plugins.stern import block_modes as BM
    hat = {"kind": "challenge", "challenge": BM.CHALLENGE_NEW, "launch": "player", "folder": "  video   modes "}
    assert BM.challenge_folder(hat) == "video modes"
    assert BM.challenge_folder(dict(hat, challenge="Ahoy Mr. Bond")) == ""      # a game's own challenge: none
    prog = {"name": "BAY RUN", "seconds": 0, "vars": [], "timers": [],
            "scripts": [{"hat": hat, "do": [{"op": "start_mode"}]}]}
    c = BM.to_c(prog, "vm_bay_run")
    assert 'CHALLENGE_FOLDER[1] = { "video modes" }' in c and "pm_challenge_folder((unsigned)CHALLENGE_AT[i]" in c
    assert "pm_challenge_folder" not in BM.to_c(dict(prog, scripts=[{"hat": dict(hat, folder=""),
                                                                    "do": [{"op": "start_mode"}]}]), "vm_bay_run")
    assert BM.problems(prog) == []
    long = dict(prog, scripts=[{"hat": dict(hat, folder="X" * 24), "do": [{"op": "start_mode"}]}])
    assert any("menu folder is longer than 23" in p for p in BM.problems(long))
    odd = dict(prog, scripts=[{"hat": dict(hat, folder="VIDÉO"), "do": [{"op": "start_mode"}]}])
    assert any("cannot show" in p for p in BM.problems(odd))
    with open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "modes_blocks.js"),
              encoding="utf-8") as f:
        js = f.read()
    assert 'set("folder", v)' in js and "const FOLDER_TIP" in js


def test_every_port_with_the_mystery_event_hooks_the_audit_add():
    with_it = []
    for name in sorted(os.listdir(PORTS)):
        if not name.endswith(".port"):
            continue
        with open(os.path.join(PORTS, name), encoding="utf-8") as f:
            text = f.read()
        m = re.search(r"^event\s+mystery_award\s+site\s+audit_add\s+arg\s+(\d+)\s*$", text, re.M)
        if m:
            assert re.search(r"^site\s+audit_add\s+0x[0-9a-f]+ 0xe92d43f0 0xe2505000", text, re.M), name
            with_it.append((name, int(m.group(1))))
    names = dict(with_it)
    assert names["godzilla_le-1.16.port"] == 190 and names["godzilla_pro-1.16.port"] == 190
    assert names["godzilla_pro-1.15.port"] == 190                               # every Godzilla build
    assert len(with_it) >= 25                                                    # Avengers, Batman, Deadpool, Rush ...


def test_the_profile_offers_the_mystery_award_where_the_port_names_it():
    from pinball_decryptor.plugins.stern import mode_project as MP
    p = MP.profile("godzilla_le_1_16")
    assert "mystery_award" in p.events and MP.EVENT_LABELS["mystery_award"] == "a mystery award is given"
    assert "mystery_award" not in MP.profile("beatles_1_29").events              # (its game has no such audit)
    for lang in ("de", "es", "fr"):
        with open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "i18n", lang + ".json"),
                  encoding="utf-8") as f:
            assert json.load(f).get("a mystery award is given")


@pytest.mark.skipif(not os.path.isfile(LE_CARD), reason="the Godzilla LE 1.16 card is not here")
def test_a_build_with_no_port_line_gets_it_from_its_own_program():
    from pinball_decryptor.plugins.stern import mode_framework as MF, spike1
    from pinball_decryptor.plugins.stern.formats import spike1_linux_partitions
    elf = spike1.read_game_elf(LE_CARD, spike1_linux_partitions(LE_CARD))
    with open(os.path.join(PORTS, "godzilla_le-1.16.port"), encoding="utf-8") as f:
        port = f.read()
    assert MF.mystery_lines(elf, port) == []                                     # the shipped port has it
    bare = "\n".join(ln for ln in port.splitlines() if "mystery_award" not in ln and "audit_add" not in ln)
    lines = MF.mystery_lines(elf, bare)
    assert lines[1] == "site  audit_add              0x00416040 0xe92d43f0 0xe2505000"
    assert lines[2] == "event mystery_award   site audit_add arg 190"


def test_the_script_writes_the_video_challenges_and_the_mystery(tmp_path):
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import make_pad1715_modes as M
    from pinball_decryptor.plugins.stern import block_modes as BM, mode_project as MP
    videos = tmp_path / "videos"
    for slug in M.VIDEOS:
        (videos / slug).mkdir(parents=True)
        (videos / slug / "video_mode.json").write_text(json.dumps({"title": "Godzilla: " + slug[3:].replace("_", " ")}))
    project = tmp_path / "proj"
    made = M.make(str(project), str(videos))
    assert [t for _s, t in made] == ["TOKYO TWILIGHT", "TITAN CLASH", "BLOCK CITY", "BAY RUN", "TORPEDO BAY", "BLOOD MOON"]
    events = list(MP.profile("godzilla_le_1_16").events)
    for slug in M.VIDEOS:
        d = project / "modes" / ("vm_" + slug[3:])
        prog = json.loads((d / "blocks.json").read_text(encoding="utf-8"))
        hat = prog["scripts"][0]["hat"]
        assert hat["challenge"] == BM.CHALLENGE_NEW and hat["folder"] == "VIDEO MODES" and hat["launch"] == "player"
        assert BM.uses_videos(prog) == [slug]
        assert (d / (d.name + ".c")).is_file() and (d / "assets.json").is_file()   # a mode to the build, not just blocks
        assert BM.problems(prog, events=events) == []
    prog = json.loads((project / "modes" / "vm_mystery" / "blocks.json").read_text(encoding="utf-8"))
    assert prog["scripts"][0]["hat"] == {"kind": "event", "event": "mystery_award", "when": "idle"}
    assert BM.uses_videos(prog) == list(M.VIDEOS)
    assert prog["vars"] == [{"name": "next", "reset": "saved"}]                  # the turn goes on game to game
    assert BM.problems(prog, events=events) == []
