"""PAD-1715: Godzilla's video modes on the real machine - the start menu's MODE CHALLENGE entry walks folders (David:
"a drill down where you select the video mode first and then select one of the video modes from there"), and the
game's own mystery award is an event a mode can start on ("they should be started by a mystery award at the scoop")."""
from tests import stern_cards
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
RUNTIME = os.path.join(SDK, "pad_mode_runtime.c")
PORTS = os.path.join(SDK, "ports")
CC = shutil.which("gcc") or shutil.which("cc")
needs_cc = pytest.mark.skipif(not CC or os.name == "nt", reason="needs a C compiler (WSL or Linux)")
LE_CARD = stern_cards.card(r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")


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
    """Simon (2026-12-13): a mode's folder is a path - a folder inside a folder is one step of its parent."""
    src = _rt()
    code = "#include <stdio.h>\n#define N_OWN_CHALLENGE 96\n" \
        "static struct { int (*fn)(unsigned); char name[40]; char folder[64]; int stock; } own_challenge[N_OWN_CHALLENGE];\n" \
        + "\n".join(_lift(src, s) for s in (
            "static int str_eq(", "static void str_copy(", "static int challenge_frame_step(",
            "static int frame_path_under(", "static int challenge_frame_level(")) + r"""
static void show(const char *what, const int *items, int m)
{
    int k;
    printf("%s", what);
    for (k = 0; k < m; k++) printf(" %d", items[k]);
    printf("\n");
}
static char comp[N_OWN_CHALLENGE][40];
int main(void)
{
    /* 0-1 in no folder, 2-3 in A, 4-5 in A/B, 6 in C */
    static const char *path[7] = { "", "", "A", "A", "A/B", "A/B", "C" };
    int own[7], items[8], m, k, sub;
    unsigned eat;
    for (k = 0; k < 7; k++) { own[k] = k; str_copy(own_challenge[k].folder, 64, path[k], 64); }
    m = challenge_frame_level(7, own, 1, "", items, comp);
    show("top", items, m);
    printf("names %s %s\n", comp[2], comp[6]);
    m = challenge_frame_level(7, own, 1, "A", items, comp);
    show("in A", items, m);
    printf("names %s\n", comp[4]);
    m = challenge_frame_level(7, own, 1, "A/B", items, comp);
    show("in A/B", items, m);
    sub = 0;
    for (k = 0; k < 2; k++) {
        sub = challenge_frame_step(m, sub, 0, 1, &eat);
        printf("right %d %u\n", sub, eat);
    }
    printf("flat %d\n", challenge_frame_level(7, own, 0, "", items, comp));
    printf("under %d %d %d\n", frame_path_under("AB", "A", comp[0], 40), frame_path_under("A", "A", comp[0], 40),
           frame_path_under("A/B/C", "A", comp[0], 40));
    printf("comp %s\n", comp[0]);
    return 0;
}
"""
    (tmp_path / "t.c").write_text(code)
    r = subprocess.run([CC, "-std=gnu17", "-Wall", "-Werror", "-o", str(tmp_path / "t"), str(tmp_path / "t.c")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = subprocess.run([str(tmp_path / "t")], capture_output=True, text=True, timeout=30).stdout.splitlines()
    assert out[0] == "top 0 1 -3 -7"                  # two modes, then the folders A and C, each one step
    assert out[1] == "names A C"
    assert out[2] == "in A 2 3 -5"                    # A's modes, then its folder B
    assert out[3] == "names B"
    assert out[4] == "in A/B 4 5"
    assert out[5:7] == ["right 1 2", "right 1 0"]     # past the last: the press not eaten (the frame goes up)
    assert out[7] == "flat 7"                         # no Action button known: every mode a step of its own
    assert out[8] == "under 0 2 1" and out[9] == "comp B"


def test_the_frame_walks_the_folder_and_action_on_it_opens_it():
    src = _rt()
    frame = _lift(src, "static void challenge_menu_frame(")
    # folders only where the Action button is known (co-op's, else modeselect.cfg's), not a `moved` (Spike 3) menu
    assert "folders = !moved && frame_act_id() != 0u;" in frame
    # Simon (2026-12-14): the steps go round (a BACK step last in two styles); BACK climbs one level
    assert "else frame_sub = frame_wrap_step(m + (frame_backs() ? 1 : 0), frame_sub, lp, rp, &eat);" in frame
    assert "frame_path[cut] = 0;" in frame                                     # BACK: one level up
    assert "name = back_row ? pw_word(PW_BACK, \"BACK\") : item >= 0 ? own_challenge[own[item]].name" in frame   # (List: its BACK row)
    # a folder picks no mode (Simon, 2026-12-15: nor a co-op game - co-op's own start plays it)
    assert "own_pending = back_row || item < 0 || frame_shows_hold || frame_shows_coop ? -1 : frame_ver_pick(own[item]);" in frame
    assert "frame_folder = -1;                                   /* PAD-1715: off the entry" in frame
    assert "|| frame_resay ||" in frame                                           # the first mode of a new-opened folder said
    assert "sty_menu_hint(0);" in frame                                         # the hint line follows the folder
    # Action pressed on a folder is the folder's at the switch drain, before the style step's edge: kept
    # from the game until released (coop_hides), so Godzilla's menu never sees it and stays up - holding back the game
    # start it began left the menu for attract either way (emulator)
    edge = _lift(src, "static int challenge_frame_edge(")
    assert "if (id && id == frame_eat_id) frame_eat_id = 0;" in edge and "frame_eat_id = id;" in edge
    assert edge.index("if (!id || id != frame_act_id() || !challenge_frame_hint_kind()) return 0;") < edge.index(
        "frame_path[at++] = '/';") < edge.rindex("frame_resay = 1;")
    coop = _lift(src, "static void coop_edge(")
    assert coop.index("if (challenge_frame_edge(id, (level & 1u) == closed)) return;") < coop.index(
        "coop_go_edge(") < coop.index("sty_menu_edge(")
    hides = _lift(src, "static int coop_hides(unsigned id)")
    assert hides.index("if (id && id == frame_eat_id) return 1;") < hides.index("sty_menu_owns_action()")
    wrap = _lift(src, "static unsigned coop_start_game_wrap(")
    assert "challenge_frame_folder_held" not in src
    assert wrap.index("challenge_frame_stale();") < wrap.index("sty_menu_held()") < wrap.index("lb_start_game(")
    # Simon (2026-12-13): "Start always starts a normal game" - Start is never the folder's: on a folder, a
    # placeholder or the list's BACK row no mode is picked and the game begins its plain game (the old refusal gone)
    assert "challenge_frame_held" not in src and "frame_hold_ms" not in src and "frame_start_id" not in edge
    assert "challenge_menu_frame_poll" not in src and "DBG1715" not in src
    stale = _lift(src, "static void challenge_frame_stale(")
    assert "pm_ms() - (frame_ms & ~1ul) <= 3000ul" in stale and "own_pending = -1;" in stale
    hint = _lift(src, "static void sty_menu_hint(int chooser)")
    assert "if (!chooser && challenge_frame_hint_kind()) {" in hint
    assert _lift(src, "static const char *challenge_frame_hint_words(").count("USE FLIPPERS TO CHANGE / ACTION TO OPEN") == 1
    api = _lift(src, "int pm_challenge_folder(")
    assert "own_challenge[k].by != current" in api                              # the adder only
    with open(os.path.join(SDK, "pad_mode.h"), encoding="utf-8") as f:
        assert "int pm_challenge_folder(unsigned slot, const char *words);" in f.read()
    assert re.search(r"#define N_OWN_CHALLENGE 96\b", src)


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
