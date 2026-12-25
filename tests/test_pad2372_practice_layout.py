"""PAD-2372: every runtime lays the practice menu out as core/practice_layout.py does.

Each harness is the runtime's own layout code driven by one script: rows and what the machine can start, then the
flippers. After every step it prints the page on the screen, and that has to be Menu's, line for line."""
import os
import random
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "jjp_emu"))
import mkjjpmodes as MJ  # noqa: E402
from pinball_decryptor.core import practice_layout as PL  # noqa: E402

CANDS = [("type", "Free For All", "Free For All"), ("mode", "7_quiet_one", "Quiet One"),
         ("mode", "12_big", "Big Night"), ("game", "Kong Attack", "Kong Attack"), ("game", "Multiball", "Multiball"),
         ("mode", "3_last", "Last Stand"), ("game", "Kong Attack", "Kong Attack")]
#: no rows; the layout the rigs show; a hidden group; rows for modes that are gone, too deep, twice
FIXED = [
    [],
    ["0 mode 12_BIG | Party", "0 folder | Quick ones", "1 mode 7_quiet_one", "1 games", "0 hide mode 3_last"],
    ["0 hide games", "0 folder | Empty", "1 mode gone", "0 type free for all | All in"],
    ["3 mode 3_last", "0 folder | One", "1 folder | Two", "2 folder | Three", "3 folder | Four", "4 mode 12_big",
     "4 game Kong Attack", "2 game kong attack", "0 mode 12_big"],
]


def cases():
    r = random.Random(2372)
    out = [(rows, CANDS) for rows in FIXED]
    for _ in range(60):
        rows = []
        for _ in range(r.randrange(1, 12)):
            kind = r.choice(["folder", "folder", "mode", "mode", "type", "game", "games"])
            ident = {"folder": "", "games": "", "mode": r.choice(["7_quiet_one", "12_big", "3_last", "gone"]),
                     "type": r.choice(["Free For All", "Nope"]), "game": r.choice(["Kong Attack", "Multiball"])}[kind]
            name = " | N%d" % r.randrange(99) if kind == "folder" or kind != "games" and r.random() < .5 else ""
            hide = "hide " if kind != "folder" and r.random() < .2 else ""
            rows.append(" ".join(("%d %s%s %s" % (r.randrange(5), hide, kind, ident)).split()) + name)
        out.append((rows, r.sample(CANDS, r.randrange(len(CANDS) + 1))))
    return out


def presses(n):
    r = random.Random(n)
    return [r.choice("LRRB") for _ in range(40)]


def script(kinds=("type", "mode", "game")):
    """One input for a harness, and what it has to print."""
    said, want = [], []
    for n, (rows, cands) in enumerate(cases()):
        cands = [c for c in cands if c[0] in kinds]
        for r in rows:
            assert not MJ.parse_practice_row(r)[0], r
        said += ["new"] + ["row " + r for r in rows] + ["cand %s|%s|%s" % c for c in cands] + ["build"]
        menu = PL.Menu(PL.resolve(PL.rows(MJ, "\n".join(rows)), cands))
        page = lambda: "%s @%d %s" % (menu.heading(), menu.sel, " / ".join(menu.lines()))  # noqa: E731
        want.append(page())
        for p in presses(n):
            menu.both() if p == "B" else menu.move(-1 if p == "L" else 1)
            said.append("press " + p)
            want.append(page())
    return "\n".join(said) + "\n", want


def same(out, want):
    got = [x.rstrip("\r") for x in out.split("\n") if x.strip()]
    for n, (a, b) in enumerate(zip(got, want)):
        assert a == b, "step %d" % n
    assert len(got) == len(want)


C_MAIN = r"""
#include "padlayout.h"
static char hold[256][160]; static int nh;
static void page(int sel) {
    printf("%s @%d ", ml_heading("PRACTICE"), sel);
    for (int i = 0; i <= ml_count(); i++) printf("%s%s", i ? " / " : "", ml_label(i, "NORMAL GAME"));
    printf("\n");
}
int main(void) {
    char b[256]; int sel = 0, n = 0;
    while (fgets(b, sizeof b, stdin)) {
        b[strcspn(b, "\r\n")] = 0;
        if (!strcmp(b, "new")) { ml_nrow = 0; nh = 0; sel = 0; ml_begin(); n = 0; }
        else if (!strncmp(b, "row ", 4)) { if (!ml_add_row(b + 4)) printf("refused %s\n", b); }
        else if (!strncmp(b, "cand ", 5)) {
            char *h = strcpy(hold[nh++], b + 5), *id = strchr(h, '|'), *lab;
            *id++ = 0; lab = strchr(id, '|'); *lab++ = 0;
            ml_cand(!strcmp(h, "mode") ? ML_MODE : !strcmp(h, "type") ? ML_TYPE : ML_GAME, n++, id, lab);
        }
        else if (!strcmp(b, "build")) { ml_build(); page(sel); }
        else if (!strncmp(b, "press ", 6)) {
            int all = ml_count() + 1;
            sel = b[6] == 'B' ? ml_both(sel) : (sel + (b[6] == 'L' ? all - 1 : 1)) % all;
            page(sel);
            int i = ml_at(sel);                       /* the menu coming back on it finds the same line */
            if (i >= 0 && ml_it[i].kind != ML_FOLDER) {
                int was = ml_open, at = ml_goto(ml_it[i].kind, ml_it[i].ref);
                if (at != sel || ml_open != was) printf("goto %d, not %d\n", at, sel);
            }
        }
    }
    return 0;
}
"""


def test_the_c_runtimes(tmp_path):
    gcc = shutil.which("gcc")
    if not gcc:
        pytest.skip("no gcc here (runs under WSL)")
    (tmp_path / "m.c").write_text(C_MAIN)
    subprocess.run([gcc, "-std=gnu11", "-Wall", "-Werror", "-Wno-unused-function", "-fsanitize=address,undefined", "-I",
                    os.path.join(ROOT, "tools", "jjp_emu"), "-o", str(tmp_path / "m"), str(tmp_path / "m.c")], check=True)
    said, want = script()
    r = subprocess.run([str(tmp_path / "m")], input=said, capture_output=True, text=True, check=True)
    same(r.stdout, want)


# ---------------------------------------------------------------- the P-ROC runtime (also Python 2.7 on the machines)
def test_pinball_brothers_whole_runtime(tmp_path):
    """The PB runtime itself, its flipper switches on a made-up clock: the walk, the countdown, and both flippers let
    go in one tick, which must not count as a press as well."""
    cc = shutil.which("gcc")
    if not cc or not sys.platform.startswith("linux"):
        pytest.skip("no gcc here (runs under WSL)")
    exe = str(tmp_path / "pb")
    vm = tmp_path / "vm"
    vm.mkdir()
    (vm / "padmodes.cfg").write_text("\n".join([
        "pbuttons 77 78", "practice 1", "pcount 45", "prgame m 460d60 ENCORE", "prgame m 460d70 HUNTER",
        "prow 0 game HUNTER | LAST SHALL BE FIRST", "prow 0 folder | MY FOLDER", "prow 1 game ENCORE", "prow 0 hide mode 1_quiet",
        "mode", "file 1_quiet", "title QUIET"]) + "\n")
    eng = os.path.join(ROOT, "pinball_decryptor", "core", "video_mode", "engine")
    subprocess.run([cc, "-O1", "-w", "-I", eng, "-o", exe, os.path.join(ROOT, "scripts", "proof_pad2372_pb.c"),
                    os.path.join(eng, "vm_engine.c"), os.path.join(eng, "vm_host.c"), "-ldl", "-lpthread", "-lm"],
                   check=True)
    out = subprocess.run([exe], env=dict(os.environ, PADVM_DIR=str(vm)), cwd=str(tmp_path), check=True,
                         stdout=subprocess.PIPE, universal_newlines=True, timeout=60).stdout.splitlines()
    assert "closed after 45 s" in out, out
    seen = [x.split("|")[-1].strip() for x in out if x.startswith("root")]
    assert seen == ["NORMAL GAME", "LAST SHALL BE FIRST", "MY FOLDER >"]
    assert [x.split("|")[-1].strip() for x in out if x.startswith("both")] == ["ENCORE", "MY FOLDER >"], out
    assert out[-1] == "Start plays: ENCORE"


def test_the_proc_runtime():
    sys.path.insert(0, os.path.join(ROOT, "tools", "spooky_emu", "modes", "proc"))
    import padmodes_proc as PM
    said, want = script()
    out, menu, cands = [], None, []

    def page():
        out.append("%s @%d %s" % (menu.heading(), menu.sel, " / ".join(menu.label(i) for i in range(menu.count()))))
    for line in said.splitlines():
        word, _sp, rest = line.partition(" ")
        if word == "new":
            menu, cands = PM.PracticeMenu(), []
        elif word == "row":
            assert menu.add_row(rest), rest
        elif word == "cand":
            kind, ident, label = rest.split("|")
            cands.append((kind, object(), ident, label))
        elif word == "build":
            menu.build(cands)
            page()
        else:
            menu.both() if rest == "B" else menu.move(-1 if rest == "L" else 1)
            page()
            if menu.pick() is not None:                 # the menu coming back on it finds the same line
                was = menu.open, menu.sel
                menu.go_to(menu.pick())
                assert (menu.open, menu.sel) == was
    same("\n".join(out), want)


# ---------------------------------------------------------------- the Unity runtime
CS_MAIN = r"""
public static class Drive {
    static void Page(PadMenu m) {
        var l = new List<string>();
        for (int i = 0; i < m.Count; i++) l.Add(m.Label(i));
        Console.WriteLine(m.Heading + " @" + m.Sel + " " + string.Join(" / ", l.ToArray()));
    }
    public static void Main() {
        PadMenu m = null; string s; int n = 0; bool cleared = false;
        while ((s = Console.ReadLine()) != null) {
            int sp = s.IndexOf(' ');
            string w = sp < 0 ? s : s.Substring(0, sp), rest = sp < 0 ? "" : s.Substring(sp + 1);
            if (w == "new") { m = new PadMenu(); n = 0; cleared = false; }
            else if (w == "row") { if (!m.AddRow(rest)) Console.WriteLine("refused " + rest); }
            else if (w == "cand") { if (!cleared) { m.Clear(); cleared = true; } var p = rest.Split('|'); m.Offer(p[0], n++, p[1], p[2]); }
            else if (w == "build") { m.Build(); Page(m); }
            else if (w == "press") {
                if (rest == "B") m.Both(); else m.Move(rest == "L" ? -1 : 1);
                Page(m);
                int was = m.Sel, pick = m.Pick; string h = m.Heading;
                if (pick >= 0) { m.Goto(pick); if (m.Sel != was || m.Heading != h || m.Pick != pick) Console.WriteLine("goto went elsewhere"); }
            }
        }
    }
}
"""


def _block(path, start, end):
    src = open(os.path.join(ROOT, *path.split("/")), encoding="utf-8").read().replace("\r\n", "\n")
    return src[src.index(start):src.index(end)]


def test_the_unity_runtime(tmp_path):
    from tests.test_pad2039_spooky_blocks import _mono
    m = _mono()
    if m is None:
        pytest.skip("no mcs and mono here (WSL Ubuntu: apt install mono-mcs mono-runtime)")
    run, path = m
    body = _block("tools/spooky_emu/modes/unity/PadModes.cs", "public class PadMenu {", "public static class Practice {")
    (tmp_path / "m.cs").write_text("using System;\nusing System.Collections.Generic;\n" + body + CS_MAIN)
    said, want = script()
    (tmp_path / "in.txt").write_text(said, newline="\n")
    r = run("cd '%s' && mcs -out:m.exe m.cs && mono m.exe < in.txt" % path(str(tmp_path)))
    assert r.returncode == 0, r.stdout[-500:] + r.stderr[-2000:]
    same(r.stdout, want)


# ---------------------------------------------------------------- the Godot runtime
GD_MAIN = r"""extends SceneTree
const M = preload("res://menu.gd")
var out := []
func page(m) -> void:
	var l := []
	for i in m.count():
		l.append(m.label(i))
	out.append("%s @%d %s" % [m.title(), m.sel, " / ".join(PackedStringArray(l))])
func _init() -> void:
	var m = null
	var n := 0
	for s in FileAccess.get_file_as_string("res://in.txt").split("\n", false):
		var w: String = s.get_slice(" ", 0)
		var rest: String = s.substr(w.length() + 1)
		if w == "new":
			m = M.PrMenu.new()
			n = 0
		elif w == "row":
			if not m.add_row(rest):
				out.append("refused " + rest)
		elif w == "cand":
			var p := rest.split("|")
			n += 1
			m.offer(p[0], {"file": n}, p[1], p[2])
		elif w == "build":
			m.build()
			page(m)
		else:
			if rest == "B":
				m.both()
			else:
				m.move(-1 if rest == "L" else 1)
			page(m)
			if m.pick() != null:
				var was := [m.opened, m.sel]
				m.go_to(m.pick())
				if was != [m.opened, m.sel]:
					out.append("go_to went elsewhere")
	var f := FileAccess.open("res://out.txt", FileAccess.WRITE)
	f.store_string("\n".join(PackedStringArray(out)))
	f.close()
	quit(0)
"""


def test_the_godot_runtime(tmp_path):
    from tests.test_pad2039_spooky_blocks import _godot
    g = _godot()
    if g is None:
        pytest.skip("no Godot here")
    body = _block("tools/spooky_emu/modes/godot/pad_modes.gd", "class PrMenu:", "static func pr_step(")
    said, want = script()
    for name, text in (("menu.gd", "extends RefCounted\n" + body), ("main.gd", GD_MAIN), ("in.txt", said),
                       ("project.godot", "config_version=5\n")):
        (tmp_path / name).write_text(text, newline="\n")
    run, path = g
    r = run(["--headless", "--path", path(str(tmp_path)), "--script", "res://main.gd"])
    assert (tmp_path / "out.txt").is_file(), r.stdout[-1500:] + r.stderr[-1500:]
    same((tmp_path / "out.txt").read_text(), want)


def test_jersey_jack_menu_never_taller_than_the_screen():
    """Twelve lines at their own size are 114 % of the screen: the heading and the button line ran off it."""
    from pathlib import Path
    from pinball_decryptor.plugins.jjp import screen_layout as sl
    c = (Path(__file__).resolve().parent.parent / "tools" / "jjp_emu" / "jjpmodes.c").read_text(encoding="utf-8")
    assert "ph > H * %.2ff" % sl._MENU_MOST in c and "s = H * %.2ff / ph" % sl._MENU_MOST in c
    for n in range(1, 13):
        d = sl.menu_defaults(n)
        x, y, w, h = d["game_type_at"]
        assert y >= 0 and y + h <= 100, n
        x, y, w, h = d["game_type_hint_at"]
        assert y + h <= 100, n
    assert sl.menu_defaults(4)["game_type_at"][3] == 54.0       # a short menu keeps its size
