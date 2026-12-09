"""PAD-2002: co-op play's start-menu games on Spike 3.

The start menu's CO-OP PLAY and TEAM PLAY 2 VS 2 / 2 VS 1 / 3 VS 1 entries were left out of a Spike 3 card: the
runtime's team-menu hooks read 32-bit frames (the stack at r+14, 4-byte entry names, the pick's kind in r3, the count
always in the frame), and four Spike 3 ports carried no co-op lines. The hooks now read as the Prolonged Competition
ones do (PAD-1327), and every Spike 3 port carries co-op. Rig proof: docs/plans/spike3_modes.md, "PAD-2002". The
lifted C runs on a 64-bit host compiler: Spike 3's word size.
"""

import os
import pathlib
import re
import shutil
import subprocess

import pytest

from pinball_decryptor.plugins.stern import coop_play as CP
from pinball_decryptor.plugins.stern import mode_project as MP
from tests import test_spike2_mode_roster as R

ROOT = pathlib.Path(__file__).resolve().parents[1]
SDK = ROOT / "tools" / "spike2_emu" / "modes" / "sdk"
RUNTIME = SDK / "pad_mode_runtime.c"
PORTS = SDK / "ports" / "spike3"

#: the Spike 3 ports whose co-op lines were comments until PAD-2002 (each read off its own program)
CARRIED = {
    "pokemon_le-0.82.port": ("0x007a2830", "0x007a23f0", "0x031a0bc0", "0x032f4ba0", "1252"),
    "pokemon_pro-0.87.port": ("0x0083c430", "0x0083bff0", "0x03225770", "0x033a7970", "1256"),
    "star_wars_2025_le-0.96.port": ("0x00503bd0", "0x00503790", "0x008ba52e", "0x009c8240", "1252"),
    "star_wars_2025_pro-0.84.port": ("0x003c6d70", "0x003c6950", "0x00759286", "0x00818220", "1248"),
}


@pytest.mark.parametrize("name", sorted(CARRIED))
def test_the_port_carries_co_op_off_its_own_program(name):
    port = MP.read_port(PORTS / name)
    change, add, player, players, msg = CARRIED[name]
    assert port["site"]["coop_player_change"][0] == int(change, 16)
    assert port["site"]["coop_add_player"][0] == int(add, 16)
    assert port["data"]["coop_player"] == int(player, 16) and port["data"]["coop_players"] == int(players, 16)
    text = (PORTS / name).read_text(encoding="utf-8")
    assert re.search(r"^value\s+coop_ball_msg\s+%s\b" % msg, text, re.M)
    assert all(s in port["site"] for s in CP.PORT_SITES + ("switch_edge",))


def test_every_newest_spike3_port_carries_co_op():
    newest = ["fallout_le-0.82.port", "pokemon_le-0.82.port", "pokemon_pro-0.87.port", "star_wars_2025_le-0.96.port",
              "star_wars_2025_pro-0.84.port", "star_wars_elg-1.10.port", "transformers_mtmte_le-0.96.port",
              "walking_dead_remastered_le-0.92.port"]
    for name in newest:
        port = MP.read_port(PORTS / name)
        assert all(s in port["site"] for s in CP.PORT_SITES + ("switch_edge",)), name
        assert all(d in port["data"] for d in CP.PORT_DATA), name


def test_the_texts_say_the_start_menu_has_the_games():
    assert len(CP.MENU_HELP_A64) <= 63 and "start menu" in CP.MENU_HELP_A64
    assert "CO-OP PLAY" in CP.HOW_A64 and "TEAM PLAY 2 VS 2" in CP.HOW_A64
    assert "start menu" not in CP.A64_LEFT_OUT and "TEAM PLAY" not in CP.A64_LEFT_OUT


def _host(tmp_path, code):
    """Build and run ``code`` on a 64-bit Linux compiler: the host's, or on Windows the PAD-Runtime distro's."""
    (tmp_path / "t.c").write_text(code, newline="\n")
    args = "gcc -std=gnu17 -Wall -Wno-unused-parameter -Wno-unused-function -o t t.c && ./t"
    if os.name == "nt":
        if not shutil.which("wsl.exe"):
            pytest.skip("no WSL to build the lifted C in")
        drive, rest = str(tmp_path).replace("\\", "/").split(":", 1)
        r = subprocess.run(["wsl.exe", "-d", "PAD-Runtime", "--cd", "/mnt/%s%s" % (drive.lower(), rest), "-e", "sh",
                            "-c", args], capture_output=True, text=True, timeout=120)
        if r.returncode and "gcc" in r.stderr and "not found" in r.stderr:
            pytest.skip("no gcc in PAD-Runtime")
    else:
        R._cc()
        r = subprocess.run(["sh", "-c", args], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    return r.stdout


TEAM_MAIN = r"""
#include <stdio.h>
#include <string.h>
#include <stdarg.h>
typedef unsigned long pm_addr;
typedef unsigned long pm_reg;
#define FULL_REG_LAST 28
#define FULL_SP(r) ((unsigned char *)(unsigned long)(r)[31])
#define HOOK_SP(r) ((unsigned char *)((r) + 10))
#define MENU_KIND_AT 0u
#define MENU_CAPTION_AT 4u
#define MENU_NAME_AT 8u
#define TEAM_KIND 0x300u
#define TEAM_KIND_LAST 6u
#define TEAM_TEAMS 9u
static struct { int pending; unsigned kind; unsigned long seen_ms; unsigned own; } tm;
static char team_name_2v2[] = "TEAM PLAY 2 VS 2", team_name_2v1[] = "TEAM PLAY 2 VS 1", team_name_coop[] = "CO-OP PLAY";
static char team_name_3v1[] = "TEAM PLAY 3 VS 1", team_name_std[] = "ENHANCED STANDARD";
static char team_name_ecoop[] = "ENHANCED CO-OP";
static char team_name_teams[] = "TEAM PLAY";
static long pm_port_value(const char *k, long d)
{
    if (!strcmp(k, "challenge_menu_count_reg")) return 22;
    if (!strcmp(k, "challenge_menu_list_at")) return 248;
    if (!strcmp(k, "challenge_menu_cap")) return 9;
    if (!strcmp(k, "challenge_menu_entry")) return 16;
    if (!strcmp(k, "challenge_menu_pick_reg")) return 1;
    return d;
}
static unsigned long pm_ms(void) { return 1234; }
static unsigned menu_off;
static unsigned team_menu_kinds_shown(unsigned *kinds)
{
    if (menu_off) return 0;
    kinds[0] = 1; kinds[1] = 4; kinds[2] = 3; kinds[3] = 5;
    return 4;
}
static unsigned own_said;
static unsigned sty_own_of_kind(unsigned kind, unsigned challenge_kind) { return kind + 100; }
static void sty_menu_own(unsigned own) { own_said = own; }
static void say(const char *f, ...) { va_list a; va_start(a, f); printf("say: "); vprintf(f, a); printf("\n"); va_end(a); }
@FNS@
static unsigned char frame[0x230] __attribute__((aligned(16)));
static void entry(int i, unsigned kind, unsigned short cap, const char *name)
{
    *(unsigned *)(frame + 248 + 16 * i) = kind;
    *(unsigned short *)(frame + 248 + 16 * i + 4) = cap;
    *(pm_addr *)(frame + 248 + 16 * i + 8) = (pm_addr)name;
}
int main(void)
{
    pm_reg a[32] = { 0 }, p[32] = { 0 };
    int i;
    memset(frame, 0xee, sizeof frame);
    entry(0, 1, 1919, "ALL RANDOMNESS REMOVED"); entry(1, 0, 1914, "NORMAL PLAY"); entry(2, 2, 1921, "CHALLENGE");
    menu_off = 1; a[22] = 3; a[31] = (pm_reg)frame;
    team_menu_built(a); printf("off %lu\n", a[22]);
    menu_off = 0; team_menu_built(a);
    printf("count %lu\n", a[22]);
    for (i = 3; i < 7; i++) {
        unsigned char *e = frame + 248 + 16 * i;
        printf("entry %d kind %#x caption %u name %s whole %d\n", i, *(unsigned *)e, *(unsigned short *)(e + 4),
               *(const char **)(e + 8), team_entry_at(e, 0, 8) == *(unsigned *)e - 0x300u);
    }
    printf("next %#x\n", frame[248 + 16 * 7]);
    team_menu_built(a); printf("again %lu\n", a[22]);      /* every frame: there already, nothing added */
    p[1] = 0x304; p[3] = 0x301; team_menu_picked(p);
    printf("pick 2v2 %d kind %u x1 %lu x3 %#lx\n", tm.pending, tm.kind, p[1], p[3]);
    p[1] = 2; team_menu_picked(p); printf("pick game's %d own %u x1 %lu\n", tm.pending, own_said, p[1]);
    entry(7, 0, 0, 0); a[22] = 7; for (i = 0; i < 16; i++) frame[248 + 16 * 3 + i] = 0;
    entry(3, 2, 1921, "THE GAME'S"); entry(4, 2, 1921, "THE GAME'S"); entry(5, 2, 1921, "THE GAME'S");
    entry(6, 2, 1921, "THE GAME'S"); entry(7, 2, 1921, "THE GAME'S");
    a[22] = 8; team_menu_built(a); printf("room %lu\n", a[22]);
    return 0;
}
"""


def test_the_team_entries_at_spike3s_word_size(tmp_path):
    src = RUNTIME.read_text(encoding="utf-8")
    fns = "\n".join(R._lift(src, s) for s in (
        "static const char *team_kind_name(unsigned k)\n{", "static unsigned team_kind_of(unsigned kind)\n{",
        "static unsigned team_entry_at(const unsigned char *ent, unsigned kat, unsigned nat)",
        "static unsigned *menu_count_of(pm_reg *r, unsigned char **fsp)", "static void team_menu_built(pm_reg *r)",
        "static void team_menu_picked(pm_reg *r)"))
    out = _host(tmp_path, TEAM_MAIN.replace("@FNS@", fns)).splitlines()
    assert "off 3" in out                                               # the row says Off: the game's menu alone
    assert "count 7" in out
    assert "entry 3 kind 0x301 caption 1914 name CO-OP PLAY whole 1" in out       # Standard's caption, 8-byte name
    assert "entry 4 kind 0x304 caption 1914 name TEAM PLAY 2 VS 2 whole 1" in out
    assert "entry 5 kind 0x303 caption 1914 name TEAM PLAY 2 VS 1 whole 1" in out
    assert "entry 6 kind 0x305 caption 1914 name TEAM PLAY 3 VS 1 whole 1" in out
    assert "next 0xee" in out                                           # nothing written past the last entry
    assert "again 7" in out
    assert "pick 2v2 1 kind 4 x1 0 x3 0x301" in out                     # the kind in w1 (not r3), played as Standard
    assert "pick game's 0 own 102 x1 2" in out                          # the game's own entry left alone
    assert "room 9" in out and any("room for 1 of our 4" in l for l in out)


def test_the_team_hooks_read_spike3_frames():
    src = RUNTIME.read_text(encoding="utf-8")
    frame = R._lift(src, "static void team_menu_frame(pm_reg *r)")
    assert "FULL_SP(r)" in frame and "r + 14" not in frame              # the stack pointer at hook_full's [31]
    assert "comp_menu_frame_list_reg" in frame and "comp_menu_frame_count_reg" in frame
    assert "comp_menu_frame_moved" in frame and "comp_menu_frame_last_at" in frame
    arm = R._lift(src, "static void team_menu_arm(void)\n{")
    assert "comp_menu_frame_count_reg" in arm                           # Fallout keeps its count in w22


def test_a_right_press_reaches_our_entries_where_the_game_wraps_early():
    """Star Wars 2025 Pro's right step wraps after the game's own index 1 whatever the count says (the loop compares
    the cursor with a constant): the right flipper never reached CO-OP PLAY / TEAM PLAY on the rig (16 steps, cursor
    0 and 1). The port names that index and the presses' register; the frame hook carries a right press on from it to
    our first entry, and sends a cursor past our last entry back to the first (it read past the list before)."""
    src = RUNTIME.read_text(encoding="utf-8")
    frame = R._lift(src, "static void team_menu_frame(pm_reg *r)\n{")
    assert 'pm_port_value("comp_menu_frame_wrap_at", -1)' in frame
    assert "all = *count + last;" in frame                     # ours counted: n is from before they went on
    assert "(r[breg] & 2u) && cursor_was == (unsigned)wrap_at && !cur && all > (unsigned)wrap_at + 1" in frame
    assert "else if (cur >= all)\n            cur = 0;" in frame
    assert frame.index("if (moved) {") < frame.index("sty_menu_walk(buttons")
    port = (PORTS / "star_wars_2025_pro-0.84.port").read_text(encoding="utf-8")
    assert re.search(r"^value comp_menu_frame_wrap_at\s+1\b", port, re.M)
    assert re.search(r"^value comp_menu_frame_buttons_reg\s+25\b", port, re.M)
    assert re.search(r"^value comp_menu_frame_moved\s+1\b", port, re.M)
