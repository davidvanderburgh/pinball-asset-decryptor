"""Simon (2026-12-03, after a review of the co-op settings: "All five co-op settings please").

CO-OP AWARDS (Off / On), CHARACTER PICK TIME (seconds, 0 no limit, steps of 15) and CHARACTER ON BONUS (Off / On) ride
coop.cfg (``awards_row`` / ``pick_row`` / ``bonus_row``); PROLONGED COMPETITION (Off / On) rides comp.cfg (``setting``).
Each is ticked on its own on the Service menu tab; ticked with nothing behind it, it is a placeholder (NULL1, NULL2).
Idle Pause, the fifth, is the game's own ALLOW INACTIVITY TO PAUSE TIMERS, which the runtime already obeys."""
import inspect
import json
import os

from pinball_decryptor.plugins.stern import coop_play as CP
from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import mode_write as MW
from pinball_decryptor.plugins.stern import prolonged_comp as PCo
from pinball_decryptor.plugins.stern import service_menu as SM

ROOT = os.path.join(os.path.dirname(__file__), "..")
RUNTIME = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
KEYS = ("coop_awards", "coop_pick_time", "coop_char_bonus", "prolonged_comp")


def _project(tmp_path, data):
    p = str(tmp_path)
    os.makedirs(p, exist_ok=True)
    with open(os.path.join(p, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump(data, f)
    return p


def _src():
    return open(RUNTIME, encoding="utf-8").read()


def test_the_rows_are_settings_of_ours():
    assert MS.SETTINGS["coop_awards"][1:3] == ("CO-OP AWARDS", "Co-op Awards")
    assert MS.SETTINGS["coop_pick_time"][1:3] == ("CHARACTER PICK TIME", "Character Pick Time")
    assert MS.SETTINGS["coop_char_bonus"][1:3] == ("CHARACTER ON BONUS", "Character On Bonus")
    assert MS.SETTINGS["prolonged_comp"][1:3] == ("PROLONGED COMPETITION", "Prolonged Competition")
    assert MS.STEPS["coop_pick_time"] == 15 and CP.PICK_ROW_VALUES == 7      # 0, 15 ... 90
    for k in KEYS:
        assert k in SM.TICK_KEYS and k in SM.ENGINE_ORDER and k in MS.FIXED_OK
    folders = {n: (keys, subs) for n, keys, subs in SM.DEFAULT_FOLDERS}
    assert "prolonged_comp" in folders["Players"][0]
    assert dict(folders["Co-op & Teams"][1])["Characters & Awards"] == ("coop_pick_time", "coop_char_bonus",
                                                                       "coop_awards")


def test_ticked_and_set_up_they_are_wanted(tmp_path):
    p = _project(tmp_path, {"coop_play": {"on": True, "characters": {
        "pick": True, "time": 45, "bonus": True, "list": [{"name": "MOTHRA"}]}},
        "prolonged_comp": {"on": True}})
    assert SM.wanted(p) == [] or not {r[0] for r in SM.wanted(p)} & set(KEYS)     # unticked: none
    SM.save(p, {"on": list(KEYS)})
    got = {r[0]: r for r in SM.wanted(p)}
    assert got["coop_awards"][1:3] == (2, ()) and got["coop_awards"][3]["onoff"] and got["coop_awards"][3]["default"] == 2
    assert got["coop_pick_time"][1] == 7 and got["coop_pick_time"][3]["from_zero"]
    assert got["coop_pick_time"][3]["default"] == 4                  # 45 s: 0, 15, 30, 45
    assert got["coop_char_bonus"][3]["default"] == 2 and got["prolonged_comp"][3]["default"] == 2


def test_ticked_with_nothing_behind_them_they_are_placeholders(tmp_path):
    p = _project(tmp_path, {})
    SM.save(p, {"on": list(KEYS)})
    got = {r[0]: r for r in SM.wanted(p)}
    for k in KEYS:
        assert got[k][1:3] == (2, ["NULL1", "NULL2"])
    # awards: the ones ticked by default count; every one unticked is nothing
    q = _project(tmp_path / "q", {"coop_play": {"on": True}})
    assert CP.extra_set_up(q, "coop_awards") and not CP.extra_set_up(q, "coop_pick_time")
    r = _project(tmp_path / "r", {"coop_play": {"on": True, "awards": {"score": {"on": False},
                                                                        "time": {"on": False}}}})
    assert not CP.extra_set_up(r, "coop_awards")


def test_the_cfg_lines():
    rows = {"coop_awards": 0x1000, "coop_pick_time": 0x1004, "coop_char_bonus": 0x1008, "alt_avail": 0x100c}
    assert CP.extra_lines(rows) == "awards_row 0x00001000\npick_row 0x00001004\nbonus_row 0x00001008\n"
    assert CP.rows_text({"coop_awards": 0x1000}) == ""           # no "styles rows" from these alone
    assert "text += CP.extra_lines(rows)" in inspect.getsource(MW.coop_into)
    assert "setting=comp_setting" in inspect.getsource(MW.plan)
    assert "PCo.cfg_text(game_elf, only, setting=setting)" in inspect.getsource(MW.comp_into)
    src = inspect.getsource(PCo.cfg_text)
    assert '"setting 0x%08x\\n" % setting if setting else ""' in src
    eng = inspect.getsource(E)
    assert "comp_setting=comp_setting," in eng and "*extra_menus], log)" in eng


def test_the_runtime_reads_each_row():
    src = _src()
    for word in ("awards_row ", "pick_row ", "bonus_row "):
        assert 'str_starts(s, "%s")' % word in src
    assert 'str_starts(raw + i, "setting ")' in src and "comp_row = setting_addr(" in src
    end = src[src.index("static void coop_awards_end(unsigned n)"):]
    assert end.index("coop_row_word(coop.awards_row, 1u) == 0u") < end.index("for (i = 0; i < coop_aw_n; i++)")
    pick = src[src.index("static void coop_pick_open(unsigned t)"):]
    assert pick.index("coop_pick_time_from_row();") < pick.index("pk.left = coop_pick_ms;")
    bonus = src[src.index("static void on_coop_bonus_play(pm_reg *r)"):]
    assert bonus.index("coop_row_word(coop.bonus_row, 1u) == 0u") < bonus.index("if (!pm_in_game())")
    for fn in ("static void comp_menu_built(pm_reg *r)", "static void comp_menu_picked(pm_reg *r)",
               "static void comp_menu_frame(pm_reg *r)", "static void comp_menu_obj_built(pm_reg *r)",
               "static void comp_menu_obj_pick(pm_reg *r)", "static void comp_game_start(void)"):
        body = src[src.index(fn):]
        body = body[:body.index("\n}\n")]
        assert "comp_row_off()" in body, fn


def test_the_tab_lists_them(tmp_path):
    from pinball_decryptor.webui.tabs import svcmenu
    names = {k: n for k, n, _w in svcmenu.SETTINGS}
    assert [names[k] for k in KEYS] == ["Co-op Awards", "Character Pick Time", "Character On Bonus",
                                        "Prolonged Competition"]
    p = _project(tmp_path, {"prolonged_comp": {"on": True}})
    assert svcmenu._extra_set_up(p, "prolonged_comp") and not svcmenu._extra_set_up(p, "coop_awards")
    labels, default = svcmenu._values_of("coop_pick_time", svcmenu._switched_off("coop_pick_time", p))
    assert labels == ["0", "15", "30", "45", "60", "75", "90"] and default == 3           # 30 s to start
    js = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "svcmenu.js"),
              encoding="utf-8").read()
    for k in KEYS:
        assert "  %s: " % k in js
