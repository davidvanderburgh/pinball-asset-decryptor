"""Simon (2026-12-02), on the shared MORE SETTINGS rows: "When you change 1 to 2 the line below changes. the problem is
is that the two do not appear to be be connected in any way."

MORE SETTINGS' help line names the setting its number picks ("2 = Style Selection: change it on the row below"): the
Write puts each line in settings.cfg (``selhelp`` / ``pick``) and the runtime writes it over MORE SETTINGS' help at
every pick, as it already does for the row under it; the Service menu tab shows the same words. The tab also numbers
the settings in the engine's own order, so its MORE SETTINGS 1 is the card's.
"""
import os
import re

from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import service_menu as SM

ROOT = os.path.join(os.path.dirname(__file__), "..")
_SRC = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")


def test_the_line_names_the_pick_and_fits_its_room():
    assert MS.pick_help(2, "Style Selection", 63) == "2 = Style Selection: change it on the row below"
    long = MS.pick_help(7, "A Very Long Setting Name Indeed", 40)
    assert len(long) <= 40 and long.startswith("7 = A Very") and long.endswith(": change it on the row below")


def test_the_runtime_writes_it_at_each_pick():
    src = open(_SRC, encoding="utf-8").read()
    assert 'str_eq(f[0], "selhelp")' in src and 'str_eq(f[0], "pick")' in src
    show = src[src.index("static void mset_show(unsigned k)"):]
    show = show[:show.index("\n}\n")]
    assert "mset_text(mset_sel_help, mset_sel_room, o->pick)" in show


def test_the_tab_numbers_them_as_the_engine_does():
    eng = open(os.path.join(ROOT, "pinball_decryptor", "plugins", "stern", "engine.py"), encoding="utf-8").read()
    call = eng[eng.index("_menu_list = _SvM.arrange(assets_dir, ["):]
    call = call[:call.index("], log)")]
    names = re.findall(r"\*?(\w+_menus?)\b", call.split("[", 1)[1])
    keys = {"music_menu": ["music_mode"], "gain_menus": ["music_gain_%d" % m for m in range(1, 9)],
            "profile_menu": ["audio_profile"], "edition_menu": ["edition"],
            "picture_menus": ["brightness", "contrast", "saturation"], "coop_menu": ["coop_play"],
            "alt_menus": ["alt_avail", "alt_style", "alt_pick"], "diff_menu": ["difficulty"], "hand_menu": ["handicap"], "theme_menu": ["themes"], "image_menu": ["image_set"],
            "saved_menu": ["saved_progress"], "video_menu": ["video_modes"], "cvd_menu": ["colour_blind"],
            "spk_menu": ["spoken_scores"], "cap_menu": ["captions"], "look_menus": ["caption_words", "caption_size", "caption_place", "caption_color", "caption_back"], "flip_menu": ["boot_flip"], "show_menu": ["boot_show"],
            "timer_menu": ["boot_timer"], "online_menu": ["online_coop"], "hist_menu": ["game_history"], "quiet_menu": ["quiet_hours"], "play_menu": ["play_times"], "race_menu": ["race_best"], "duel_menu": ["duel"], "timed_menu": ["timed_game"], "msel_menu": ["mode_select"], "psave_menu": ["practice_save"], "pidle_menu": ["practice_idle"], "bidle_menu": ["battle_idle"], "battle_menus": ["battle_menu", "battle_rounds", "battle_trounds", "battle_combo", "battle_power", "battle_allies", "battle_tourney", "battle_simple", "battle_helper"],
            "extra_menus": ["coop_awards", "coop_pick_time", "prolonged_comp"], "smenu_menus": ["menu_countdown", "custom_menus"], "standin_menus": []}
    assert [k for n in names for k in keys[n]] == list(SM.ENGINE_ORDER)
