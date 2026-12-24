"""Simon and Nathan Hestley (2026-12-24): Start on CO-OP PLAY began a normal game, or the CHOOSE HOW TO PLAY card came up
at ball 1. "The game should just start with the DEFAULT which has been set in the service menu"; Action "should then show
the choices"; "the start button should be reserved for starting games and adding players"."""
import os
import re
import shutil
import subprocess

import pytest

from pinball_decryptor.plugins.stern import coop_play as CP
from pinball_decryptor.plugins.stern import practice_menu as P

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
CC = shutil.which("gcc") or shutil.which("cc")
needs_cc = pytest.mark.skipif(not CC or os.name == "nt", reason="needs a C compiler (WSL or Linux)")


def _src():
    with open(SRC, encoding="utf-8") as f:
        return f.read()


def _fn(src, head):
    a = src.index(head + "\n{")
    return src[a:src.index("\n}\n", a) + 3]


@pytest.fixture
def coop(monkeypatch, tmp_path):
    monkeypatch.setattr(CP, "load", lambda p: True)
    monkeypatch.setattr(CP, "load_characters", lambda p: {"pick": True, "list": ["x"]})
    monkeypatch.setattr(CP, "load_grid", lambda p: sum(CP.grid_bit(g, st) for g in ("coop", "teams")
                                                       for st in CP.STYLES_DEFAULT))
    return str(tmp_path)


def _entry(name, game, style):
    return dict(P._n(name, "coop"), game=game, coop_style=style)


# ---- the tab ---------------------------------------------------------------------------------------------------------

def test_only_start_starts_a_game_unless_the_owner_says_so():
    assert P.clean_options({})["action"] == "pick"
    for old in ("play", "none"):                        # kept by every layout before, set by its owner or not
        assert P.clean_options({"action": old})["action"] == "pick"
    assert "action_entry pick" in P.arrange("", [_entry("A", "coop", "normal")]).splitlines()
    assert "action_entry" not in P.arrange("", [_entry("A", "coop", "normal")], opts={"action": "start"})


def test_an_entry_that_asked_at_ball_1_opens_its_versions(coop):
    tree, _u = P.takeover_tree(coop, {"v": 2, "coop_added": True, "tree": [
        dict(_entry("PLAY TOGETHER", "coop", "ask"), help="TEAM UP"), _entry("TRIO", "2v1", "ask"),
        dict(_entry("SHORT", "coop", "ask"), times=[5]), _entry("ENHANCED", "standard", "ask")]})
    first, trio, short, std = tree[:4]
    assert (first["name"], first["kind"]) == ("PLAY TOGETHER", "folder")
    assert [n["coop_style"] for n in first["items"]] == list(CP.STYLES_DEFAULT)
    assert [n["game"] for n in trio["items"]] == ["2v1"] * 3
    assert (short["kind"], short["coop_style"]) == ("coop", "ask") == (std["kind"], std["coop_style"])
    again, _u = P.takeover_tree(coop, {"v": 2, "coop_added": True, "tree": tree})
    assert again == tree


def test_without_characters_there_is_nothing_to_open_yet(coop, monkeypatch):
    monkeypatch.setattr(CP, "load_characters", lambda p: {"pick": False, "list": []})
    n = P.versions_for_asked(coop, [_entry("CO-OP PLAY", "coop", "ask")])[0]
    assert (n["kind"], n["coop_style"], P.style_of(n)) == ("coop", "ask", "default")
    assert "coopgame |CO-OP PLAY|1|0" in P.arrange("", P.clean([n]))
    monkeypatch.setattr(CP, "load_characters", lambda p: {"pick": True, "list": ["x"]})
    assert len(P.versions_for_asked(coop, P.clean([n]))[0]["items"]) == 3        # ... and switched on later, there is
    assert "Ask at ball 1" not in str(P.COOP_STYLES)


def test_what_start_plays_on_a_folder_goes_on_the_card_and_survives_a_rename():
    game = _entry("CO-OP ENHANCED", "coop", "enhanced")
    f = dict(P._n("FUN", "folder", [P._n("DEEP", "folder", [game]), _entry("CO-OP NORMAL", "coop", "normal")]),
             start=P.play_key(game))
    lines = lambda n: [ln for ln in P.arrange("", P.clean([n])).splitlines() if ln.startswith("fstart")]   # noqa: E731
    assert lines(f) == ["fstart FUN|FUN/DEEP/CO-OP ENHANCED"]
    game["name"] = "SUPER"
    assert lines(f) == ["fstart FUN|FUN/DEEP/SUPER"]
    assert lines(dict(f, start="normal")) == ["fstart FUN|"]
    assert lines(dict(f, start="mode:GONE")) == []       # not in the folder any more: the folder's own default
    assert lines({k: v for k, v in f.items() if k != "start"}) == []


def test_the_lists_help_line_is_the_machines():
    """PR #113 review: inside a folder Action chooses, and the List's preview says so in the machine's own words."""
    said = P.list_help({})["choose"]
    assert said == "FLIPPERS: UP / DOWN   ACTION: SELECT   START: PLAY   HOLD BOTH FLIPPERS: BACK"
    assert '"%s"' % said.replace("   HOLD BOTH FLIPPERS: BACK", "") in _fn(_src(), "static const char *flist_help(int kind)")
    assert P.list_help({"words": {"help_entry": "GO"}})["choose"] == "GO"      # the owner's words are the whole line


# ---- the machine -----------------------------------------------------------------------------------------------------

def test_no_card_at_ball_1_from_pads_start_menu():
    src = _src()
    begin = _fn(src, "static void frame_coop_begin(void)")
    assert begin.index("style = frame_default_style(kind);") < begin.index("smn.go_ms = 0;  ")
    own = _fn(src, "static void sty_begin(unsigned kind)")
    assert own.index("if (msel_takeover && !sty.preset)") < own.index("sty_open(kind);")


@needs_cc
def test_start_on_a_closed_folder(tmp_path):
    src = _src()
    a = src.index("#define FSTARTS_N 64")
    b = src.index("static int frame_twin(int k);", a)
    code = r"""#include <stdio.h>
#include <string.h>
#include <stdarg.h>
#define FRAME_PATH_MAX 96
#define FRAME_HOLD_STOCK (-100)
#define FRAME_COOP_STOCK (-1000)
#define FRAME_IS_COOP(s) ((s) <= FRAME_COOP_STOCK && (s) > FRAME_COOP_STOCK - 100)
#define G(kind, style) (FRAME_COOP_STOCK - (kind) * 4 - (style))
static struct { const char *folder, *name; int stock; } own_challenge[16];
static unsigned char own_minutes[16];
static char frame_path[FRAME_PATH_MAX];
static unsigned dflt = 1;
static int pm_snprintf(char *d, unsigned n, const char *f, ...) { va_list v; va_start(v, f); int r = vsnprintf(d, n, f, v); va_end(v); return r; }
static int str_eq(const char *x, const char *y) { return !strcmp(x, y); }
static void str_copy(char *d, unsigned n, const char *s, unsigned m) { unsigned i = 0; while (i + 1 < n && i < m && s[i]) { d[i] = s[i]; i++; } d[i] = 0; }
""" + _fn(src, "static int frame_path_under(const char *path, const char *open, char *comp, unsigned cap)") + src[a:b] + r"""
static unsigned frame_default_style(unsigned kind) { return kind == 7 ? 1 : dflt; }
static int n; static int own[16];
static void add(const char *f, const char *nm, int s) { own_challenge[n].folder = f; own_challenge[n].name = nm; own_challenge[n].stock = s; own[n] = n; n++; }
static void show(const char *p) { int k = frame_folder_plays(n, own, p); printf("%s=%s\n", p, k < 0 ? "-" : own_challenge[k].name); }
int main(void) {
    add("CO-OP PLAY", "CO-OP NORMAL", G(1, 1)); add("CO-OP PLAY", "CO-OP CHARACTERS", G(1, 2)); add("CO-OP PLAY", "CO-OP ENHANCED", G(1, 3));
    add("TEAM PLAY/A", "2V2 NORMAL", G(4, 1)); add("TEAM PLAY/A", "2V2 ENHANCED", G(4, 3)); add("TEAM PLAY/B", "2V1 ENHANCED", G(3, 3));
    add("STANDARD", "STANDARD NORMAL", G(7, 1)); add("STANDARD", "STANDARD ENHANCED", G(7, 3));
    add("GAME MODES", "KING GHIDORAH", 5); add("ONE", "ONLY CO-OP", G(1, 3)); add("BLANK", "NOT YET", FRAME_HOLD_STOCK);
    show("CO-OP PLAY"); dflt = 3; show("CO-OP PLAY"); show("TEAM PLAY"); show("STANDARD"); show("GAME MODES"); show("BLANK");
    fstart_line("GAME MODES|GAME MODES/KING GHIDORAH"); fstart_line("STANDARD|"); fstart_line("CO-OP PLAY|CO-OP PLAY/CO-OP GONE");
    show("GAME MODES"); show("STANDARD"); show("CO-OP PLAY");
    printf("%d %d %d\n", frame_folder_lone(n, own, "ONE"), frame_folder_lone(n, own, "CO-OP PLAY"), frame_folder_lone(n, own, "GAME MODES"));
    return 0; }
"""
    c, exe = tmp_path / "t.c", tmp_path / "t"
    c.write_text(code, encoding="utf-8")
    subprocess.run([CC, "-w", "-o", str(exe), str(c)], check=True)
    out = subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout.splitlines()
    assert out == ["CO-OP PLAY=CO-OP NORMAL", "CO-OP PLAY=CO-OP ENHANCED", "TEAM PLAY=2V2 ENHANCED",
                   "STANDARD=STANDARD NORMAL", "GAME MODES=-", "BLANK=-", "GAME MODES=KING GHIDORAH", "STANDARD=-",
                   "CO-OP PLAY=CO-OP ENHANCED", "9 -1 -1"]


def test_a_folder_box_has_room_for_its_start_list():
    """The Start list sits in the box beside the name: without its own width in the sum, every folder's name is squeezed to nothing."""
    web = os.path.join(ROOT, "pinball_decryptor", "webui", "static")
    with open(os.path.join(web, "js", "tabs", "practice_map.js"), encoding="utf-8") as f:
        chrome = int(re.search(r"const FOLDER_CHROME = (\d+)", f.read()).group(1))
    with open(os.path.join(web, "css", "tabs", "playopts.css"), encoding="utf-8") as f:
        chip = int(re.search(r"^\.pm-board \.pm-style-chip \{ max-width: (\d+)px", f.read(), re.M).group(1))
    assert chrome >= 288 + chip + 6         # 288: all the rest of the box; 6: the gap before the chip
