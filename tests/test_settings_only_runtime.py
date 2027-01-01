"""A card whose only addition of ours is its service menu (settings.cfg) gets the mode runtime too.

Simon (2026-12-09): a fresh project's Write (the Example layout's stand-in rows, nothing else switched on) finished
with "[error] Modes: the mode runtime could not be put on the card's system partition" - mode_install refused
settings.cfg alone, so the rows went on with no runtime to turn them. The emulator's loader (cardmodes.sh) skipped
such a card the same way."""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _installer():
    path = os.path.join(ROOT, "tools", "spike2_emu", "mode_install.py")
    spec = importlib.util.spec_from_file_location("mode_install_settings_only", path)
    mi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mi)
    return mi


def test_settings_cfg_alone_is_an_install():
    mi = _installer()
    assert ("settings.cfg", 0o100644) in mi.EXTRA_FILES
    assert "settings.cfg" in mi.STANDALONE_FILES


def test_the_refusal_names_it_among_the_files_that_are_enough():
    src = open(os.path.join(ROOT, "tools", "spike2_emu", "mode_install.py"), encoding="utf-8").read()
    assert "no records.cfg and no settings.cfg - " in src


def test_the_emulator_runs_a_card_with_only_its_service_menu():
    cm = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "cardmodes.sh"), encoding="utf-8").read()
    assert 'SETROWS=$(grep -c "^option\t" "$S/settings.cfg" 2>/dev/null)' in cm
    assert 'then WHAT="the service menu settings"' in cm
    assert '[ "$MSELROW" = 0 ] && [ "$SETROWS" = 0 ] && [ "$SMENU" = 0 ] && [ "$ICN" = 0 ]; }; then' in cm


# ---- and it keeps Insider Connected: the service menu's settings score nothing ----------------------------------

RUNTIME = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")


def test_the_write_says_only_when_the_card_has_no_modes():
    import inspect
    from pinball_decryptor.plugins.stern import engine as E
    src = inspect.getsource(E)
    assert 'if settings_cfg and not (mode_list or code_list):' in src
    assert r'_sf.write("only\n")' in src
    # PAD-2339: quiet hours or the start menu countdown alone is no card of modes in the log either
    assert '"service_menu": any(getattr(mode_plan, f, "") for f in ("settings_file", "quiet_file", "playtimes_file", "race_file", "duel_file", "timed_file", "startmenu_file")),' in src


def test_the_runtime_arms_the_rows_and_nothing_else_on_such_a_card():
    src = open(RUNTIME, encoding="utf-8").read()
    assert 'if (n == 1 && str_eq(f[0], "only")) { mset_only = 1; return; }' in src
    assert "static int mset_cfg_only(void) { return mset_n && mset_only; }" in src
    gate = src[src.index("    mset_arm();                               /* PAD-1382"):src.index("if (!insider_arm()) {")]
    assert "|| acc_cfg_only() || mset_cfg_only() || smc_cfg_only() || icn_cfg_only()" in gate          # the "no modes" way out, before the score gate
    assert 'mset_cfg_only() ? "settings.cfg"' in gate
    # the armed line's slots match its arguments (20 %s: 19 names and the file; Simon 2026-12-14: + the start menu; PAD-2389: + the notice; PAD-2339: + quiet hours; PAD-2470: + play times; PAD-2461: + race your best; PAD-2600: + duel; PAD-2714: + speaker)
    line = gate[gate.index('say("armed: '):]
    assert line[:line.index("only (")].count("%s") == 19


def test_the_write_names_it_and_does_not_call_it_a_modes_card():
    import inspect
    from pinball_decryptor.plugins.stern import engine as E
    src = inspect.getsource(E._install_modes)
    assert 'else "Service menu settings")' in src
    assert 'or modes.get("service_menu"))' in src                   # not "Modes", so no Insider note
    assert 'or modes.get("service_menu")):   # nor is a service-menu-only one' in src


# ---- PR #80 review: MODE SELECT (Practice Mode) still arms on such a card -----------------------------------------
# A card with Practice Mode ticked and no modes of ours carries settings.cfg too (the rows are on the shared table), so
# its new "only" would stop the runtime at the no-modes gate before msel_arm - Practice Mode gone. modeselect.cfg
# naming modes takes the whole arming, as co-op, attract items and records do.

import shutil
import subprocess
import pytest

CC = shutil.which("gcc") or shutil.which("cc")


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


def test_mode_select_takes_the_whole_arming():
    src = open(RUNTIME, encoding="utf-8").read()
    assert "&& !attract_wanted() && !coop_wanted() && !rec_wanted() && !msel_wanted() && !tmg_wanted()) {" in src
    assert "static int msel_wanted(void) { return 0; }" not in src      # PAD-2141: Spike 3 has MODE SELECT too
    assert src.index("static int msel_wanted(void)\n") < src.index("static void pad_mode_start(void)")


@pytest.mark.skipif(not CC or os.name == "nt", reason="needs a C compiler (WSL or Linux)")
def test_mode_select_wanted_reads_its_mode_lines(tmp_path):
    src = open(RUNTIME, encoding="utf-8").read()
    cfg = tmp_path / "modeselect.cfg"
    code = r"""#include <stdio.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
static const char *MSEL_CFGS[] = { "%s" };
static long pm_read_file(const char *p, char *b, unsigned long cap)
{ int fd = open(p, O_RDONLY); long n; if (fd < 0) return -1; n = read(fd, b, cap); close(fd); return n; }
static int str_starts(const char *s, const char *p) { return strncmp(s, p, strlen(p)) == 0; }
""" % cfg + _lift(src, "static int msel_wanted(void)\n") + r"""
int main(void) { printf("%d\n", msel_wanted()); return 0; }
"""
    (tmp_path / "t.c").write_text(code)
    subprocess.run([CC, "-Wall", "-Werror", "-o", str(tmp_path / "t"), str(tmp_path / "t.c")], check=True)

    def run(text):
        if text is None:
            cfg.unlink(missing_ok=True)
        else:
            cfg.write_text(text)
        return subprocess.run([str(tmp_path / "t")], capture_output=True, text=True, check=True).stdout.strip()

    assert run(None) == "0"                                              # no file: nothing wanted
    assert run("row 0x1234\nonly\nleft 9\nright 10\n") == "0"           # no modes named: msel_arm arms nothing
    assert run("row 0x1234\nonly\nmode rule 12\tBattle vs Ebirah\n") == "1"
    assert run("mode\trule 3\tFoo") == "1"                              # first line, a tab, no newline at the end
    assert run("# modes\nmodes 3\n") == "0"
