"""PAD-2028: on a JJP title with an Action button, Action starts the game picked on the attract game type
menu exactly as Start does (the game's own Start dispatch, so its credits check), and the menu's default
hint says so.  Proven on Godfather 02.03 with Kiss the Ring on the JJP rig; these tests hold the parts
together."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_jjp_mode_sdk import RIG  # noqa: E402

from pinball_decryptor.plugins.jjp import custom_modes as CM  # noqa: E402


def _src():
    with open(os.path.join(RIG, "jjpmodes.c"), encoding="utf-8") as f:
        return f.read()


def _func(src, head):
    i = src.index(head)
    return src[i:src.index("\n}\n", i) + 3]


def test_action_redirects_to_start_only_with_the_menu_open():
    src = _src()
    sw = _func(src, "static int gt_swallow(int si, unsigned a)")
    # Action's press only, and only while the menu is open
    assert "si != gt_act_si" in sw and "gt_open" in sw
    # the game's own Start dispatch is called in its place (its credits check), read at the press
    assert "gt_start_obj + 0x10" in sw and "start(a);" in sw and "return 1;" in sw
    # every wrapped switch asks it first, before the video mode's third button
    wrap = re.search(r"#define W\(b, k\).*", src).group(0)
    assert wrap.index("gt_swallow(") < wrap.index("vm_swallow(")


def test_action_is_wrapped_only_on_titles_with_an_action_button_and_a_start():
    src = _src()
    i = src.index("PAD-2028: Action starts the picked game too")
    block = src[i - 200:i + 700]
    assert 'sym("dswitch_action_button")' in block and 'sym("dswitch_start")' in block
    assert 'gt_act_si = sw_index("dswitch_action_button")' in block
    # set up before the shots are wrapped
    assert i < src.index("wsw[i].orig = orig;")


def test_default_hint_names_action_unless_title_cfg_sets_one():
    src = _src()
    assert '#define GT_HINT_ACTION "%s"' % CM.GAME_TYPE_HINT_ACTION in src
    assert "if (!gtl.hint_set) snprintf(gtl.hint, sizeof gtl.hint, \"%s\", GT_HINT_ACTION);" in src
    key = re.search(r'else if \(!strcmp\(k, "game_type_hint"\)\).*', src).group(0)
    assert "gtl.hint_set = 1" in key
    # the line fits where the default one does: drawn at the built-in font's 2.5 x 8 px in a 56 % wide menu
    assert len(CM.GAME_TYPE_HINT_ACTION) * 8 * 2.5 < 0.56 * 1920 * 0.95


def test_app_default_hint_follows_the_title(monkeypatch):
    ports = {"Godfather-v02.03": {"switches": [{"name": "dswitch_start"}, {"name": "dswitch_action_button"}]},
             "Wonka-v03.03": {"switches": ["dswitch_start", "dswitch_l_flipper_lo"]}}
    monkeypatch.setattr(CM, "load_port", lambda label: ports.get(label))
    assert CM.title_defaults("Godfather-v02.03")["game_type_hint"] == CM.GAME_TYPE_HINT_ACTION
    assert CM.title_defaults("Wonka-v03.03")["game_type_hint"] == CM.DEFAULTS["game_type_hint"]
    assert CM.title_defaults("") == CM.DEFAULTS
    assert CM.DEFAULTS["game_type_hint"] == "FLIPPERS TO CHOOSE - START TO PLAY"     # not changed in place


def test_shipped_port_reports_tell_the_titles_apart():
    """The real port reports: Godfather has an Action button, Wonka has only Start."""
    assert CM.title_defaults("Godfather-v02.03")["game_type_hint"] == CM.GAME_TYPE_HINT_ACTION
    assert CM.title_defaults("Wonka-v03.03")["game_type_hint"] == CM.DEFAULTS["game_type_hint"]


def test_modes_tab_uses_the_title_defaults():
    with open(os.path.join(os.path.dirname(CM.__file__), "..", "..", "webui", "modes_jjp.py"), encoding="utf-8") as f:
        src = f.read()
    def meth(head):
        i = src.index(head)
        return src[i:src.index("\n    def ", i + len(head))]
    fields, layout = meth("    def _jjp_fields(self):"), meth("    def _jjp_layout(self):")
    assert "CM.title_defaults(" in fields and "CM.DEFAULTS" not in fields
    assert "CM.title_defaults(" in layout and "CM.DEFAULTS" not in layout


def test_modes_md_says_action_starts_it():
    with open(os.path.join(RIG, "MODES.md"), encoding="utf-8") as f:
        md = f.read()
    assert "Action starts it too, exactly as\n  Start does" in md.replace("\r\n", "\n")
    assert "START OR ACTION TO PLAY on a title with an Action button" in md


def test_jjpdrive_absent_step():
    with open(os.path.join(RIG, "jjpdrive.py"), encoding="utf-8") as f:
        src = f.read()
    assert 'elif op == "absent":' in src and "absent <regex> <s>" in src


def test_the_default_hint_shrinks_to_fit_inside_the_menu():
    """The longer Action hint ran past the menu's sides in the built-in font (GNR 03.03 on the rig):
    the default hint is fitted into the lines' width, and the app's preview draws the same box."""
    src = _src()
    draw = src[src.index("static void draw_menu(void)"):]
    draw = draw[:draw.index("#undef GT_BOX")]
    assert "else if (plot_os && fh) GT_TEXT(fh, gtl.hint_rgba" in draw
    assert re.search(r"gx_text_box\(NULL, gtl\.hint_rgba, x0 \+ in, [^;]*x1 - x0 - 2 \* in, hh, gtl\.hint\)", draw)
    from pinball_decryptor.plugins.jjp import screen_layout as SL
    for n in (2, 3, 5):
        d = SL.menu_defaults(n)
        assert d["game_type_hint_at"][0] == d["game_type_lines_at"][0]
        assert d["game_type_hint_at"][2] == d["game_type_lines_at"][2]
