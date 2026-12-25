"""PAD-2130: handicap and difficulty on Pinball Brothers (tools/padvm/pbmodes.h): the build writes title.cfg's
levels and the flipper buttons into padmodes.cfg, and the runtime scales each start and runs the operator's page."""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


def test_the_build_writes_the_levels_and_the_buttons():
    pb = _load("pad_mkpbmodes_t2130", "tools", "pb_modes", "mkpbmodes.py")
    port = pb.load_port("queen-2.1G")
    assert pb.level_lines([{"handicap": "1 -2", "difficulty": "hard"}], port) == [
        "levels 1 1 -2 0 0 1 3", "pbuttons %d %d" % (port["switch_ids"]["left_button"],
                                                      port["switch_ids"]["right_button"])]
    assert pb.level_lines([{"handicap": "off"}], port) == []
    assert pb.level_lines([{"difficulty": "on"}], port)[0] == "levels 0 0 0 0 0 1 2"


def test_the_runtime_matches_jjps_arithmetic_and_runs_the_page():
    h = _read("tools", "padvm", "pbmodes.h")
    mj = _load("pad_mkjjpmodes_t2130pb", "tools", "jjp_emu", "mkjjpmodes.py")
    assert "pl_hc_time[7] = {%s}" % ", ".join(map(str, mj.HANDICAP_TIME)) in h
    assert "pl_df_time[5] = {%s}" % ", ".join(map(str, mj.DIFFICULTY_TIME)) in h
    assert "((long)n * a * b + 5000) / 10000" in h
    for marker in ("pl_levels(m, up);", "int need = pl_need(m, up);", "pl_tick(g);", '"hc_off"', '"levels"',
                   '"pbuttons"', "pad_settings.cfg", "PL.down[sw] = (uint8_t)(on ? 1 : 0)", "s[0] != '/'",
                   "menu_hint[64]", "0x504d4438u"):
        assert marker in h, marker


def test_the_check_and_the_form_take_the_levels_on_pb():
    ms = _load("pad_mkspkmodes_t2130pb", "tools", "spooky_emu", "modes", "mkspkmodes.py")
    assert "freewpc" in ms.LEVEL_ENGINES
    assert not {"handicap", "difficulty", "use_handicap"} & ms.keys_not_here({"engine": "freewpc"})
