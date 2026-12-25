"""PAD-2137: co-op play, teams and online co-op for JJP, Spooky and Pinball Brothers custom modes."""
import importlib.util
import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def mj():
    return _load("mkjjpmodes_2137", "tools", "jjp_emu", "mkjjpmodes.py")


def _src(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


# ---- the checker ------------------------------------------------------------------------------------------------
def test_coop_words(mj):
    assert mj.parse_coop("") == (None, (False, 1))
    assert mj.parse_coop("off") == (None, (False, 1))
    assert mj.parse_coop("on") == (None, (True, 1))
    assert mj.parse_coop("coop") == (None, (True, 1))
    assert mj.parse_coop("teams") == (None, (True, 2))
    assert mj.parse_coop("maybe")[1] is None


def test_sides(mj):
    assert [mj.coop_team(1, p) for p in (1, 2, 3, 4)] == [1, 1, 1, 1]
    assert [mj.coop_team(2, p) for p in (1, 2, 3, 4)] == [1, 2, 1, 2]
    assert [mj.coop_team(0, p) for p in (1, 2, 3, 4)] == [1, 2, 3, 4]


def test_the_row_fits_the_machine(mj):
    assert mj.coop_rows({}) == []
    for v, d in (("on", "Co-op"), ("teams", "Teams")):
        (row,) = mj.coop_rows({"coop": v})
        assert row["values"] == ["Off", "Co-op", "Teams"] and row["default"] == d
        assert row["help"].endswith("%s by default." % d) and len(row["help"]) <= 63


def test_the_runtimes_carry_the_checkers_help_word_for_word(mj):
    help_ = mj.COOP_ROW[2]
    assert '#define CO_HELP "%s"' % help_ in _src("tools", "jjp_emu", "jjpmodes.c")


def test_online_lines(mj):
    assert mj.parse_online("start starts 1") == (None, ("start", "starts", 1, ""))
    assert mj.parse_online("shot ramps -2 RIGHT_RAMP") == (None, ("shot", "ramps", -2, "RIGHT_RAMP"))
    assert mj.parse_online("won wins 0")[1] is None
    assert mj.parse_online("end ends 1 SW")[1] is None          # only a shot names a switch
    assert mj.ONLINE_WHEN == ("start", "shot", "won", "end")


def test_the_sdk_offers_the_online_calls():
    h = _src("tools", "jjp_emu", "modes", "sdk", "jjp_mode.h")
    for decl in ("int jm_online_add(const char *name, long long n);", "long long jm_online_count(const char *name);",
                 "int jm_online(void);"):
        assert decl in h


# ---- Spooky: which runtimes take it -------------------------------------------------------------------------------
def test_spooky_engines():
    sp = _load("mkspkmodes_2137", "tools", "spooky_emu", "modes", "mkspkmodes.py")
    for eng in ("unity", "godot", "proc", "freewpc"):
        assert not {"coop", "online"} & sp.keys_not_here({"engine": eng}), eng
    ph = {"engine": "pinheck", "title": "The Jetsons"}
    assert "coop" not in sp.keys_not_here(ph) and "online" in sp.keys_not_here(ph)
    assert "no network connection" in sp._not_here("online", ph, "start starts 1")


# ---- Pinball Brothers: the generator and the runtime ------------------------------------------------------------
def test_pb_lines():
    pb = _load("mkpbmodes_2137", "tools", "pb_modes", "mkpbmodes.py")
    port = {"switch_ids": {"left_button": 77, "right_button": 78, "right_ramp": 12}}
    assert pb.coop_lines([{}]) == [] and pb.coop_lines([{"coop": "teams"}]) == ["coop 2"]
    # co-op alone still gives the page its flipper buttons
    assert pb.level_lines([{"coop": "on"}], port) == ["pbuttons 77 78"]
    got = pb.online_lines({"online": "start starts 1\nshot ramps -1 right_ramp\nshot ramps 1 nowhere"}, port)
    assert got == ["online 0 starts 1 -1", "online 1 ramps -1 12"]


def test_pb_runtime_pins():
    h = _src("tools", "padvm", "pbmodes.h")
    assert "0x504d4438u" in h                                   # PMD7 since PAD-2134 (PMD6: the cfg layout grew)
    assert '"coop.scores"' in h or "coop.scores" in h
    assert "w >= 0 && w <= 3 && n && feed_count_name_ok(c)" in h
    assert '"cooperation"' in _src("tools", "padvm", "pb_feed.h")


# ---- the server: a team's points ---------------------------------------------------------------------------------
def test_server_points():
    from pinball_decryptor import online_coop_server as S
    goal = {"kind": "score"}
    assert S.game_points({"game_type": "cooperation", "scores": [500, 500]}, goal) == 500    # Stern: one shared
    assert S.game_points({"game_type": "cooperation", "scores": [300, 200]}, goal) == 500    # ours: the sum
    assert S.game_points({"game_type": "team", "scores": [300, 200]}, goal) == 500
    assert S.game_points({"game_type": "standard", "scores": [300, 200]}, goal) == 500


# ---- the mode folder's online co-op ------------------------------------------------------------------------------
class _CM:
    def __init__(self, root):
        self.root = root

    def modes_root(self):
        return self.root

    def title_dir(self, label):
        os.makedirs(os.path.join(self.root, label), exist_ok=True)

    def load_port(self, label):
        return {"game": "godfather"}

    def display_name(self, label, port):
        return "The Godfather"

    def list_modes(self, label):
        return [{"file": "a.mode"}]

    def read_mode(self, label, fn):
        return {"online": "start starts 1\nshot ramps 2 RIGHT_RAMP\nwon bad-name! 1"}


def test_mode_folder_online(tmp_path):
    from pinball_decryptor.plugins import mode_feed
    from pinball_decryptor.plugins.stern import online_coop as OC
    cm = _CM(str(tmp_path))
    feed = mode_feed.ModeFolderFeed(lambda: cm, lambda label, port: "1.0")
    feed.write("gf", True, "http://192.168.1.9:8000/feed", True)
    assert feed.online_counts("gf") == ["ramps", "starts"]
    assert feed.online_wanted("gf") is None

    d = OC.vanilla_design()
    feed.online_save("gf", on=True, url="http://192.168.1.50:8000/report", campaign="spring",
                     team=d["teams"][0]["name"], machine="gf1", design=d)
    cfg = open(feed.cfg_path("gf"), encoding="utf-8").read()
    assert "feed http://192.168.1.50:8000/report\n" in cfg and "online spring\n" in cfg
    assert "# own http://192.168.1.9:8000/feed live\n" in cfg
    assert feed.read("gf") == {"on": True, "url": "http://192.168.1.9:8000/feed", "live": True}
    assert feed.wanted("gf") == "http://192.168.1.50:8000/report"

    feed.online_save("gf", on=False)                             # the owner's own feed comes back
    cfg = open(feed.cfg_path("gf"), encoding="utf-8").read()
    assert "feed http://192.168.1.9:8000/feed\n" in cfg and "online" not in cfg and "live\n" in cfg


def test_the_title_makers_offer_online_coop():
    for mk in ("jjp", "spooky", "pb"):
        src = _src("pinball_decryptor", "plugins", mk, "score_feed.py")
        assert all(re.search(r"\b%s\b" % n, src) for n in ("online_load", "online_save", "online_wanted",
                                                          "online_counts")), mk
