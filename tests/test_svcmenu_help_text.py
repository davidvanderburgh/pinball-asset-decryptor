"""Simon (2026-12-10): "Currently we cannot alter the service menu helper text. We need to be able to do this ... A great
way to implement would simply be to click in the text areas on the red screen and be able to alter."

The owner's help line for a setting (sidecar ``service_menu.helps``) and for a folder (its page's ``help``): kept in the
project, carried by the layout saves, written by the Write in place of PAD's own, shown by the Service menu tab's
machine screen, and cut to the room the machine has (Godzilla 1.16: 63 characters for both). A stand-in row (nothing
set up behind it) keeps saying it does nothing.
"""
from tests import stern_cards
import json
import os

import pytest

from pinball_decryptor.plugins.stern import coop_play as CP
from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import service_menu as SM

ROOT = os.path.join(os.path.dirname(__file__), "..")
_JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "svcmenu.js")


def _log(*a, **k):
    pass


def _elf():
    card = stern_cards.in_library(os.environ.get("PAD494_CARDS", r"D:\Pinball\images\Stern\spike2"),
                        "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")
    if not os.path.isfile(card):
        pytest.skip("no %s on this machine" % os.path.basename(card))
    from pinball_decryptor.plugins.stern.explorer import CardImage
    from pinball_decryptor.plugins.stern.mode_tryit import card_title
    game, _version, part = card_title(card)
    with CardImage(card) as img:
        return img.preview(part, "/%s/game" % game, cap=256 << 20)


def _project(tmp_path, data):
    p = str(tmp_path / "proj")
    os.makedirs(p, exist_ok=True)
    with open(os.path.join(p, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump(data, f)
    return p


HANDICAP_HELP = "Gives new players a head start of points"
FOLDER_HELP = "Who plays and how"


def _layout(tmp_path, **more):
    sm = {"pages": [{"id": "a", "name": "Players", "keys": ["handicap"], "under": "machine", "help": FOLDER_HELP},
                    {"id": "b", "name": "Co-op", "keys": ["alt_avail", "alt_pick"], "under": "machine"}],
          "helps": {"handicap": HANDICAP_HELP}}
    sm.update(more)
    return _project(tmp_path, {"service_menu": sm})


def _jobs(p):
    return SM.arrange(p, [E._AltRowMenu(k, n, h, d, _log) for k, n, h, d in [
        (MS.ALT_AVAIL, 4, CP.AVAIL_HELP, 4), (MS.ALT_PICK, 2, CP.PICK_HELP, 2)]] + [E._HandicapMenu(_log)])


def test_the_help_lines_live_in_the_sidecar(tmp_path):
    p = _project(tmp_path, {})
    data = SM.load(p)
    assert data["helps"] == {}
    data["helps"] = {"handicap": "  Head\tstart  for new players  ", "music_mode": "   "}
    data["pages"] = [{"name": "Players", "keys": ["handicap"], "help": " Who   plays ", "under": "machine"},
                     {"name": "Other", "keys": [], "under": "machine"}]
    SM.save(p, data)
    got = SM.load(p)
    assert got["helps"] == {"handicap": "Head start for new players"}       # spaces tidied, an empty one dropped
    assert got["pages"][0]["help"] == "Who plays" and "help" not in got["pages"][1]
    data = SM.load(p)
    data["helps"] = {"handicap": "x" * 200}
    SM.save(p, data)
    assert len(SM.load(p)["helps"]["handicap"]) == SM.HELP_MAX


def test_the_jobs_carry_the_owners_help(tmp_path):
    jobs = {j.KEY: j.wanted() for j in _jobs(_layout(tmp_path))}
    assert jobs["handicap"][3]["owner_help"] == HANDICAP_HELP
    assert "owner_help" not in jobs["alt_avail"][3]
    assert jobs["handicap"][3]["help_text"] != HANDICAP_HELP            # PAD's own is kept beside it (its ceiling)
    tree = jobs["handicap"][3]["tree"]
    assert tree[0][4] == FOLDER_HELP and tree[1][4] == ""


def test_a_stand_in_row_keeps_saying_it_does_nothing(tmp_path):
    p = _project(tmp_path, {"service_menu": {"on": ["online_coop"],
                                             "helps": {"online_coop": "Play with friends over the internet"}}})
    jobs = SM.placeholder_jobs(p, set(), _log)
    assert [j.KEY for j in jobs] == ["online_coop"]
    got = SM.arrange(p, jobs)[0].wanted()
    assert got[3].get("placeholder") and "owner_help" not in got[3]


def test_the_help_text_rule():
    assert MS._help_text(("A", "B"), 2, None, 63) == MS.help_line(["A", "B"], 63)
    assert MS._help_text(("A", "B"), 2, None, 63, "Mine") == "Mine"
    assert MS._help_text((), 2, "PAD's", 63, "Mine  is \t here") == "Mine is here"
    assert MS._help_text((), 2, "PAD's", 10, "A line far too long") == "A line far"


def test_the_write_puts_them_on_the_card(tmp_path):
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    t = AdjustmentTable(_elf())
    st, _w, _c, refused = MS.plan_many(t, [j.wanted() for j in _jobs(_layout(tmp_path))])
    assert not refused
    by = {s.key: s for s in st}
    assert by["handicap"].help == HANDICAP_HELP
    assert by["alt_avail"].help == MS._help_text((), 4, CP.AVAIL_HELP, 63)                 # PAD's own where none
    names = {nm: hp for _pg, _l, _h, nm, hp in next(s.pages[9][2] for s in st if MS.is_slot(s) and len(s.pages) > 9)}
    assert names["Players"] == FOLDER_HELP
    assert names["Co-op"] == "Modes Available, Style Selection"           # PAD's: what is in it
    text = MS.shared_cfg_text(st)
    assert HANDICAP_HELP in text and FOLDER_HELP in text


def test_the_preview_shows_them_and_the_room(tmp_path):
    got = SM.pages(_elf(), [j.wanted() for j in _jobs(_layout(tmp_path))])
    assert got["help_room"] == 63 and got["folder_help_room"] == MS.FOLDER_HELP_ROOM == 63
    sub = {x["name"]: x for x in got["pages"] if x.get("parent") is not None}
    assert next(r for r in sub["Players"]["rows"] if r.get("key") == "handicap")["help"] == HANDICAP_HELP
    assert next(x for x in got["machine_links"] if x["name"] == "Players")["help"] == FOLDER_HELP


class _Tab:
    """The Service menu tab with its page state faked."""

    def __new__(cls, p, layout=None):
        from pinball_decryptor.webui.tabs import svcmenu

        class Tab(svcmenu.ServiceMenuTab):
            def __init__(self):
                self.said = []

            def _project(self):
                return p

            def get(self, key, default=None):
                return {"layout": layout or {"help_room": 63, "folder_help_room": 63}}.get(key, default)

            def _save(self, project, data, what):
                SM.save(project, data)

            def toast(self, text, level="info"):
                self.said.append((level, text))
        return Tab()


def test_the_tab_sets_and_refuses_help(tmp_path):
    p = _layout(tmp_path)
    tab = _Tab(p)
    assert tab.set_help("alt_pick", "Lets players pick a style") is True
    assert SM.load(p)["helps"]["alt_pick"] == "Lets players pick a style"
    assert tab.set_help("alt_pick", "y" * 64) is False and tab.said[-1][0] == "error"
    assert tab.set_help("handicap", "") is True and "handicap" not in SM.load(p)["helps"]       # back to PAD's
    assert tab.set_folder_help("b", "Playing together") is True
    assert tab.set_folder_help("a", "") is True
    pages = {pg["id"]: pg for pg in SM.load(p)["pages"]}
    assert pages["b"]["help"] == "Playing together" and "help" not in pages["a"]
    assert tab.set_folder_help("nope", "x") is False


def test_a_folder_pad_made_becomes_the_owners(tmp_path):
    p = _project(tmp_path, {})
    lay = {"help_room": 63, "folder_help_room": 63, "home": [], "machine": [],
           "pages": [{"id": "special", "name": "Special Settings", "keys": [], "under": "machine"},
                     {"id": "auto0", "name": "Players", "keys": ["handicap"], "under": "machine", "in": "special"}]}
    tab = _Tab(p, lay)
    assert tab.set_folder_help("auto0", "Head starts") is True
    pages = SM.load(p)["pages"]
    assert [pg["name"] for pg in pages] == ["Special Settings", "Players"]
    assert pages[1]["help"] == "Head starts" and pages[1]["in"] == "special"


def test_the_layout_saves_keep_them(tmp_path):
    p = _layout(tmp_path)
    tab = _Tab(p, {"help_room": 63, "folder_help_room": 63, "rows_a_page": 3, "rows_ed": 3, "rows_no_ed": 3})
    tab.get_settings = None
    # a drag on the map sends the folders as it shows them: their help rides along
    assert tab.set_layout([], [{"id": "a", "name": "Players", "keys": ["handicap"], "under": "machine",
                                "help": FOLDER_HELP}], []) is True
    assert SM.load(p)["pages"][0]["help"] == FOLDER_HELP
    assert SM.load(p)["helps"] == {"handicap": HANDICAP_HELP}           # a drag leaves the settings' help alone


def test_the_machine_screen_edits_in_place():
    js = open(_JS, encoding="utf-8").read()
    assert "svcmenu.set_help" in js and "svcmenu.set_folder_help" in js
    assert "InPlace" in js and "HelpBox" in js and "help_room" in js and "folder_help_room" in js
