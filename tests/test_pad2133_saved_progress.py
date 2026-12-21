"""PAD-2133: saved progress (PAD-1402's, Stern) on JJP and Pinball Brothers.

A blocks variable whose reset is "saved" (each player's) or "saved_all" (everyone's) is kept over games and power
cycles in a store file (tools/jjp_emu/padsaved.h, Stern's format), cleared by a SAVED PROGRESS row (Keep / Clear,
Clear by default).  The Spooky runtimes are pinned by tests/test_pad2133_spooky_saved.py.
"""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.plugins.jjp import block_modes as BM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, "tools", "jjp_emu")
PADVM = os.path.join(ROOT, "tools", "padvm")
sys.path.insert(0, EMU)
import mkjjpmodes as MK  # noqa: E402

needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"),
                               reason="compiles padsaved.h with gcc (Linux)")

LIFETIME = {"format": 1,
            "vars": [{"name": "drains", "reset": "saved"}, {"name": "total", "reset": "saved_all"},
                     {"name": "this run", "reset": "mode"}],
            "scripts": [{"hat": {"kind": "ball_end"}, "do": [
                {"op": "change", "var": "drains", "by": {"k": "player"}},
                {"op": "change", "var": "total", "by": {"k": "num", "v": 1}},
                {"op": "change", "var": "this run", "by": {"k": "num", "v": 1}}]}]}


def _read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8", errors="replace") as fh:
        return fh.read()


# ---------------------------------------------------------------- the shared format
def test_saved_resets_keys_and_which_vars():
    assert {"saved", "saved_all"} <= set(BM.RESETS) and set(BM.SAVED_RESETS) == {"saved", "saved_all"}
    assert BM.uses_saved(LIFETIME) and not BM.uses_saved({"vars": [{"name": "a", "reset": "kept"}]})
    assert BM.saved_key("1_Lifetime", "This Run!") == "1_lifetime:this_run_"
    assert len(BM.saved_key("x" * 40, "y" * 40)) == 47 and BM.saved_key("x" * 40, "y").startswith("x" * 22 + ":")
    assert BM.saved_vars(LIFETIME, "1_lifetime") == [(0, "1_lifetime:drains", False), (1, "1_lifetime:total", True)]


def test_the_editor_offers_both_saved_resets():
    js = _read("pinball_decryptor", "webui", "static", "js", "tabs", "modes_blocks.js")
    m = re.search(r"JJP_RESETS\s*=\s*(\[.*?\]);", js, re.S)
    assert m and '["saved",' in m.group(1) and '["saved_all",' in m.group(1)


# ---------------------------------------------------------------- JJP
def test_jjp_code_saves_through_a_guard_in_every_function():
    cpp = BM.to_cpp(LIFETIME, "LIFETIME", "1_lifetime")
    assert "jm_saved_put" in cpp and "jm_saved_get" in cpp and "jm_saved_stamp" in cpp
    assert '"1_lifetime:drains"' in cpp and '"1_lifetime:total"' in cpp and "1_lifetime:this_run" not in cpp
    assert "struct jb_sguard" in cpp and cpp.count("jb_sguard jb_sg;") >= 1
    plain = BM.to_cpp({"vars": [{"name": "a", "reset": "kept"}], "scripts": LIFETIME["scripts"][:0]}, "P", "p")
    assert "jm_saved" not in plain and "jb_sguard" not in plain


def test_jjp_sdk_is_api_17_with_the_three_calls():
    h = _read("tools", "jjp_emu", "modes", "sdk", "jjp_mode.h")
    assert int(re.search(r"#define JM_API (\d+) ", h).group(1)) >= 17   # 17 brought these; later APIs keep them
    for f in ("long long jm_saved_get(const char *key, int player, long long dflt);",
              "void jm_saved_put(const char *key, int player, long long v);", "unsigned jm_saved_stamp(void);"):
        assert f in h


def test_jjp_runtime_row_matches_the_preview():
    c = _read("tools", "jjp_emu", "jjpmodes.c")
    help_ = re.search(r'#define SV_HELP "([^"]+)"', c).group(1)
    assert help_ == MK.SAVED_ROW[2]
    assert 'saved | Saved Progress | Keep, Clear | Clear | " SV_HELP " Clear by default.' in c
    assert '#include "padsaved.h"' in c and '"jm_saved_put"' in c and '"HookGameStart_"' in c
    assert "/padmodes/saved.progress" in c and '"SAVED PROGRESS"' in c
    row = MK.saved_rows({}, True)[0]
    assert row["values"] == ["Keep", "Clear"] and row["default"] == "Clear" and row["label"] == "Saved Progress"
    assert len(row["help"]) <= MK.SETTING_HELP_MAX <= 63


def test_jjp_row_shows_for_a_saving_mode_or_title_cfg():
    assert MK.saved_rows({}) == [] and MK.saved_rows({}, True)
    assert MK.saved_rows({"saved_progress": "on"}) and MK.saved_rows({"saved_progress": "off"}, True) == []


def test_the_service_menu_preview_has_the_section(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.jjp import custom_modes as CM
    from pinball_decryptor.plugins.jjp import service_menu as SM
    (tmp_path / "lifetime.blocks.json").write_text(json.dumps(LIFETIME))
    monkeypatch.setattr(CM, "title_dir", lambda label: str(tmp_path))
    assert SM.uses_saved("x")
    (tmp_path / "lifetime.blocks.json").write_text(json.dumps({"vars": [{"name": "a", "reset": "kept"}]}))
    assert not SM.uses_saved("x")
    assert SM.SAVED_HEADING == "SAVED PROGRESS"


# ---------------------------------------------------------------- Pinball Brothers
def test_pb_cfg_carries_kinds_keys_and_the_row(tmp_path):
    modes, vm = tmp_path / "modes", tmp_path / "vm"
    modes.mkdir()
    (modes / "1_lifetime.mode").write_text("name = Lifetime Drains\ntitle = LIFETIME DRAINS\nstart = left_ramp_made\n"
                                          "shots = left_ramp_made right_ramp_made\npoints = 500000\nseconds = 30\n")
    (modes / "1_lifetime.blocks.json").write_text(json.dumps(LIFETIME))
    subprocess.run([sys.executable, os.path.join(ROOT, "tools", "pb_modes", "mkpbmodes.py"), "cfg", str(modes),
                    "queen-2.1G", str(vm)], check=True, capture_output=True, text=True)
    lines = (vm / "padmodes.cfg").read_text().splitlines()
    assert "saved 1" in lines and "bvars 2 3 0" in lines
    assert "bsave 0 1_lifetime:drains" in lines and "bsave 1 1_lifetime:total" in lines


def test_pb_runtime_carries_the_store_and_row():
    h = _read("tools", "padvm", "pbmodes.h")
    assert "pad_saved.progress" in h and '{"Keep", "Clear"}' in h and '"saved"' in h
    with open(os.path.join(PADVM, "padvm_pbio.so"), "rb") as fh:
        so = fh.read()
    assert b"pad_saved.progress" in so and b"saved progress: cleared (SAVED PROGRESS read Clear" in so


def test_pb_game_over_ends_a_ball_only_when_it_reached_play():
    # Queen puts up "ball 6" of a 5-ball game as the game ends; that ball was never played, so the game over must
    # not count a sixth ball end (proven on the rig: 10 ball ends for a 2-player 5-ball game, not 11)
    h = _read("tools", "padvm", "pbmodes.h")
    assert "int ball_pf;" in h
    assert "(!g && PM.last_in_game && PM.ball_pf)" in h
    assert "PM.ball_pf = new_ball ? (g && pf) : PM.ball_pf || (g && pf);" in h


# ---------------------------------------------------------------- the store itself (gcc)
HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#define PS_LOG(...) (printf(__VA_ARGS__), printf("\n"))
#include "padsaved.h"
int main(int argc, char **argv)
{
    const char *f = argv[1];
    long t = 0;
    if (!strcmp(argv[2], "fill")) {
        ps_init(f);
        ps_put("a:one", 1, 3, t); ps_put("a:one", 2, 6, t); ps_put("a:all", 0, 9, t);
        ps_tick(t + 1000); printf("early %d\n", (int)ps_dirty);
        ps_tick(t + 2000);
        ps_put("a:one", 1, 4, t + 3000); ps_flush("now");
    } else if (!strcmp(argv[2], "read")) {
        ps_init(f);
        printf("p1 %lld p2 %lld m %lld p3 %lld\n", ps_get("a:one", 1, -1), ps_get("a:one", 2, -1),
               ps_get("a:all", 0, -1), ps_get("a:one", 3, -1));
        unsigned s = ps_stamp(); ps_clear("test"); printf("stamp %d now %lld\n", ps_stamp() != s, ps_get("a:one", 1, -1));
    } else {
        char k[48]; int i;
        ps_init(f);
        for (i = 0; i < 2000; i++) { snprintf(k, sizeof k, "m:k%05d", i); ps_put(k, 1, i, t); }
        ps_flush("full");
        printf("first %lld last %lld\n", ps_get("m:k00000", 1, -1), ps_get("m:k01999", 1, -1));
    }
    return 0;
}
"""


@needs_gcc
def test_the_store_writes_reads_clears_and_makes_room(tmp_path):
    (tmp_path / "h.c").write_text(HARNESS)
    exe = tmp_path / "h"
    subprocess.run(["gcc", "-std=gnu11", "-O1", "-Wall", "-Werror", "-Wno-unused-function", "-I", EMU,
                    str(tmp_path / "h.c"), "-o", str(exe)], check=True)
    store = tmp_path / "perm" / "saved.progress"
    out = subprocess.run([str(exe), str(store), "fill"], check=True, capture_output=True, text=True).stdout
    assert "nothing saved yet" in out and "early 1" in out and "written (3 values, changed)" in out
    assert store.read_text() == "p2 a:one 6\nm a:all 9\np1 a:one 4\n"       # a changed value moves to the end
    out = subprocess.run([str(exe), str(store), "read"], check=True, capture_output=True, text=True).stdout
    assert "3 values read" in out and "p1 4 p2 6 m 9 p3 -1" in out and "stamp 1 now -1" in out
    assert store.read_text() == ""
    out = subprocess.run([str(exe), str(store), "full"], check=True, capture_output=True, text=True).stdout
    assert "first -1 last 1999" in out and os.path.getsize(store) <= 16384
