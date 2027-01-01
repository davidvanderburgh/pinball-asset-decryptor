"""PAD-2645: a Jersey Jack game's score feed asks the players whether to send, and for their initials, after each game."""
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "jjp_emu"))

import mkjjpmodes as MK                                                # noqa: E402
from pinball_decryptor.plugins.jjp import custom_modes as CM           # noqa: E402
from pinball_decryptor.plugins.jjp import score_feed as JF             # noqa: E402
from pinball_decryptor.plugins.jjp import service_menu as SM           # noqa: E402

LABEL = "GunsNRoses-v03.03"
URL = "http://10.0.0.2:8080/scores"
ENGINE = os.path.join(ROOT, "pinball_decryptor", "core", "video_mode", "engine")
on_linux = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"), reason="needs gcc on Linux")


# ---- the machine's code ----------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    return _build(tmp_path_factory.mktemp("initials"))


@pytest.fixture(scope="module")
def stock_harness(tmp_path_factory):
    """The same, on a title with the game's own high score list."""
    return _build(tmp_path_factory.mktemp("stock"), "-DH_STOCK")


def _build(folder, *more):
    exe = str(folder / "harness")
    subprocess.run(["gcc", *more, "-O1", "-w", "-std=gnu11", "-rdynamic", "-Wl,--hash-style=both", "-I" + ENGINE, "-o", exe,
                    os.path.join(ROOT, "tests", "jjp_initials_harness.c"), os.path.join(ENGINE, "vm_engine.c"),
                    "-ldl", "-lpthread", "-lm"], check=True)
    return exe


@pytest.fixture
def play(harness, tmp_path):
    yield from _player(harness, tmp_path)


@pytest.fixture
def stock(stock_harness, tmp_path):
    yield from _player(stock_harness, tmp_path)


def _player(harness, tmp_path):
    """play(script, cfg lines, title.cfg) -> (the posts, the log)."""
    bodies = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *_a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def run(script, more="initials\n", title=""):
        (tmp_path / "scorefeed.cfg").write_text("feed http://127.0.0.1:%d/s\ntitle Guns N' Roses 03.03\nport GunsNRoses "
                                                "03.03\n%s" % (srv.server_port, more))
        if title:
            (tmp_path / "title.cfg").write_text(title)
        r = subprocess.run([harness, str(tmp_path)], input="\n".join(s.strip() for s in script.split(";")) + "\n", text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60,
                           env=dict(os.environ, JJP_MODS_LOG="/dev/stdout"))
        assert r.returncode == 0, r.stdout[-3000:]
        return bodies, r.stdout
    yield run
    srv.shutdown()


ONE = "start; score 1 1234567; attract; wait 800; "
TWO = "start; players 2; score 1 5000; score 2 7000; attract; wait 800; "
CONFIRM = "press; "


@on_linux
def test_yes_sends_the_score_with_the_initials(play):
    # J is nine to the right of A, then the letters go on from there; one left of A at the first letter is SPACE
    got, log = play(ONE + CONFIRM + "right; press; right; press; left; left; press; wait 400")
    one, game = got
    assert (one["event"], one["player"], one["score"], one["initials"]) == ("player_score", 1, 1234567, "BCA")
    assert game["names"] == ["BCA"] and game["scores"] == [1234567] and "event" not in game
    assert {k: v for k, v in one.items() if k in game} == {k: v for k, v in game.items() if k != "names"}
    assert "the game got Start" not in log                              # none of the presses started a game
    assert "SCREEN ask" in log and "SCREEN type 1" in log and "SCREEN sent" in log


@on_linux
@pytest.mark.parametrize("answer,says", [("right; press; wait 300", "said No"), ("wait 1700", "nobody answered")])
def test_no_or_no_answer_sends_nothing(play, answer, says):
    got, log = play(ONE + answer + "; wait 800; press")
    assert got == [] and says in log
    assert log.count("the game got Start") == 1                         # the machine is the players' again


@on_linux
def test_each_player_in_turn_player_1_first(play):
    got, log = play("start; players 4; score 1 10; score 2 20; score 3 30; score 4 40; attract; wait 800; action; "
                    + "press; press; press; " + "right; action; action; action; " + "press; press; press; "
                    + "right; right; press; press; press; wait 500")
    assert [(g.get("player"), g.get("initials"), g.get("score")) for g in got] == [
        (1, "AAA", 10), (2, "BBB", 20), (3, "AAA", 30), (4, "CCC", 40), (None, None, None)]
    assert got[-1]["names"] == ["AAA", "BBB", "AAA", "CCC"] and got[-1]["players"] == 4
    assert "the game got Action" not in log


@on_linux
def test_a_letter_can_be_taken_back(play):
    got, _log = play(ONE + CONFIRM + "right; press; left; left; press; right; press; press; press; wait 400")
    assert got[0]["initials"] == "CCC"                                  # B, BACK takes it, then C three times


@on_linux
def test_a_name_typed_for_a_high_score_is_not_asked_again(play):
    got, log = play("start; players 2; score 1 5000; score 2 7000; entering 1; typed 2 SLASH; attract; wait 900; entering 0; "
                    "wait 200; press; press; press; press; wait 500")
    assert [g.get("initials") for g in got] == ["AAA", "SLASH", None] and got[-1]["names"] == ["AAA", "SLASH"]
    assert "SCREEN type 2" not in log
    assert log.index("> entering 0") < log.index("SCREEN ask")          # never over the game's own entry


@on_linux
def test_a_player_who_walks_off_is_sent_as_typed(play):
    got, _log = play(TWO + CONFIRM + "right; press; wait 1800; wait 1800; wait 400")
    assert [g.get("initials") for g in got] == ["B", "", None] and got[-1]["names"] == ["B", ""]


@on_linux
def test_a_new_game_or_the_service_menu_ends_the_asking(play):
    got, log = play(ONE + "start; wait 300; score 1 99; attract; wait 800; diag; wait 300")
    assert got == [] and "a new game started before anyone answered - not sent" in log
    assert "the service menu opened before anyone answered - not sent" in log


@on_linux
def test_after_yes_what_was_typed_is_kept(play):
    got, _log = play(TWO + CONFIRM + "press; press; press; diag; wait 500")
    assert [g.get("initials") for g in got] == ["AAA", "", None] and got[-1]["names"] == ["AAA", ""]


@on_linux
@pytest.mark.parametrize("more,title", [("", ""), ("initials\n", "stock_setting = scoreini | Off\n"),
                                        ("initials\nonline Hunt\nteam Red\nmachine M\n", "")])
def test_nobody_is_asked_with_the_tick_or_the_row_off_or_in_a_campaign(play, more, title):
    got, log = play(ONE + "press; wait 300", more, title)
    assert len(got) == 1 and got[0]["scores"] == [1234567] and "event" not in got[0] and "names" not in got[0]
    assert "SCREEN" not in log and "the game got Start" in log


# ---- a title with the game's own high score list: its own name page takes every name, once ----
END2 = "start; players 2; score 1 5000; score 2 7000; gameend %s; wait 400; "


@on_linux
def test_every_player_enters_one_name_on_the_games_own_page(stock):
    got, log = stock(END2 % "JIM BEAM,+SLASH" + "press; ended; wait 200; attract; wait 700")
    assert [(g.get("player"), g.get("score"), g.get("initials")) for g in got] == [
        (1, 5000, "JIM BEAM"), (2, 7000, "SLASH"), (None, None, None)]
    assert got[-1]["names"] == ["JIM BEAM", "SLASH"]
    assert "PAGE 1 YOUR SCORE 5000" in log and "PAGE 1 GRAND" not in log
    assert log.index("PAGE 2 GRAND CHAMPION") < log.index("PAGE 2 YOUR SCORE 7000") < log.index("NAME 2")
    assert log.count("NAME 1") == log.count("NAME 2") == 1              # nobody enters a name twice
    assert log.count("SCREEN ask") == 1 and "SCREEN type" not in log    # and not on a screen of ours
    assert log.index("SCREEN ask") < log.index("PAGE 1")
    assert "the game got Start" not in log


@on_linux
@pytest.mark.parametrize("answer,says", [("right; press", "said No"), ("wait 1600", "nobody answered"),
                                         ("diag", "the service menu opened")])
def test_no_leaves_the_games_end_as_it_was(stock, answer, says):
    got, log = stock(END2 % "JIM,+SLASH" + answer + "; ended; attract; wait 800; press")
    assert got == [] and says in log
    assert "YOUR SCORE" not in log and "NAME 1" not in log and "NAME 2" in log       # a high score's own page stays
    assert log.count("SCREEN ask") == 1 and "the game got Start" in log


@on_linux
def test_a_blank_name_is_not_asked_for_again(stock):
    got, log = stock(END2 % " ,BEA" + "press; ended; attract; wait 800")
    assert [g.get("initials") for g in got] == ["", "BEA", None] and "SCREEN type" not in log


@on_linux
def test_each_game_is_asked_about_anew(stock):
    got, log = stock(END2 % "JIM,BEA" + "press; ended; attract; wait 600; start; score 1 99; gameend ,; wait 400; press; ended; "
                     "attract; wait 700")
    assert [g.get("initials") for g in got] == ["JIM", "BEA", None, "", None] and log.count("SCREEN ask") == 2


@on_linux
def test_a_game_whose_end_never_reached_the_list_is_asked_in_attract(stock):
    got, log = stock(ONE + "press; press; press; press; wait 400")
    assert [g.get("initials") for g in got] == ["AAA", None] and "SCREEN type 1" in log


@on_linux
@pytest.mark.parametrize("more,title", [("", ""), ("initials\n", "stock_setting = scoreini | Off\n")])
def test_the_games_end_is_untouched_with_the_tick_or_the_row_off(stock, more, title):
    got, log = stock("start; score 1 5000; gameend JIM; ended; attract; wait 700", more, title)
    assert len(got) == 1 and "names" not in got[0] and "SCREEN" not in log and "PAGE" not in log


@on_linux
def test_the_row_is_the_apps_word_for_word(play):
    _got, log = play("wait 10")
    row = MK.initials_rows("feed %s\ninitials\n" % URL)[0]
    assert "ROW %s | %s | %s" % (row["key"], row["label"], row["help"]) in log


# ---- the app's side --------------------------------------------------------------------------------------------------
@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(CM, "modes_root", lambda: str(tmp_path))
    return tmp_path


def test_the_tick_is_kept_in_scorefeed_cfg(folder):
    path = folder / LABEL / "scorefeed.cfg"
    JF.save(LABEL, True, URL)
    before = path.read_text(encoding="utf-8")
    assert "initials" not in before and not JF.initials_on(LABEL)       # off by default
    assert JF.save_initials(LABEL, True) is False
    assert path.read_text(encoding="utf-8").splitlines() == before.splitlines() + ["initials"]
    JF.save_live(LABEL, True)                                           # the other ticks keep it
    JF.save(LABEL, False)
    assert JF.initials_on(LABEL) and JF.load(LABEL) == (False, URL)
    JF.save(LABEL, True)
    JF.online_save(LABEL, on=True, url="http://10.0.0.3:8090/report", campaign="Hunt", team="Everyone", machine="M")
    text = path.read_text(encoding="utf-8")
    assert "# own %s live initials\n" % URL in text and "\ninitials\n" not in text
    assert JF.initials_on(LABEL) and JF.load(LABEL) == (True, URL) and SM.initials_rows(LABEL) == []
    JF.online_save(LABEL, on=False)
    JF.save_live(LABEL, False)
    assert JF.save_initials(LABEL, False) is True
    assert path.read_text(encoding="utf-8") == before


def test_the_machine_puts_the_row_under_the_apps_heading():
    src = open(os.path.join(ROOT, "tools", "jjp_emu", "jjpmodes.c"), encoding="utf-8").read()
    assert '"scoreini") ? "%s"' % SM.INITIALS_HEADING in src


def test_the_service_menu_page_shows_the_row_while_it_asks(folder):
    JF.save(LABEL, True, URL)
    assert SM.initials_rows(LABEL) == []
    JF.save_initials(LABEL, True)
    [sec] = [s for s in SM.page(LABEL)["sections"] if s["heading"] == SM.INITIALS_HEADING]
    [row] = sec["rows"]
    assert (row["label"], row["values"], row["default"]) == ("Score Feed Initials", ["Off", "On"], "On")
    assert len(row["label"]) <= MK.SETTING_LABEL_MAX and len(row["help"]) <= MK.SETTING_HELP_MAX
    JF.save(LABEL, False)
    assert SM.initials_rows(LABEL) == []


def test_the_contract_shows_the_report_of_each_player():
    assert "players" not in JF.contract(URL)
    c = JF.contract(URL, True)
    one = json.loads(c["players"]["body"])
    assert one["event"] == "player_score" and one["initials"] == "JIM" and "names" not in one
    assert json.loads(c["body"])["names"] == ["JIM", "BEA"] and json.loads(c["live"]["body"])["event"] == "mode_start"


class _Tab:
    """The Modes tab's score feed calls around a stand-in window."""
    def __new__(cls):
        from pinball_decryptor.webui.tabs.modes import ModesTab
        t = types.SimpleNamespace(state={}, said=[], TITLE_STORES={}, FEED_URL_TIP="")
        t.set = lambda **kw: t.state.update(kw)
        t._say = t.said.append
        t._title_feed = lambda: (JF, LABEL)
        t._feed_published = lambda: None
        for n in ("_publish_feed_title", "_title_feed_changed", "title_changed", "set_score_feed_initials"):
            setattr(t, n, types.MethodType(getattr(ModesTab, n), t))
        return t


def test_the_network_tab_offers_the_tick(folder):
    JF.save(LABEL, True, URL)
    t = _Tab()
    t._publish_feed_title()
    assert t.state["feed_initials"] is False and t.state["feed_initials_label"] == JF.INITIALS_LABEL
    assert t.set_score_feed_initials(True) is True
    assert t.state["feed_initials"] is True and "players" in t.state["feed_contract"] and JF.initials_on(LABEL)


def test_a_maker_whose_machines_cannot_ask_has_no_tick(folder, monkeypatch):
    from pinball_decryptor.plugins.spooky import score_feed as SPF
    assert not hasattr(SPF, "initials_on")
    stub = types.SimpleNamespace(**{k: v for k, v in vars(JF).items() if "initials" not in k.lower()})
    t = _Tab()
    t._title_feed = lambda: (stub, LABEL)
    t._publish_feed_title()
    assert t.state["feed_initials"] is False and t.state["feed_initials_label"] == ""
    assert t.set_score_feed_initials(True) is False and not JF.initials_on(LABEL)


def test_a_changed_source_makes_a_new_runtime(folder):
    """The runtime is built again when any file it is made of changes: every #include in reach is in the list."""
    names = {os.path.basename(p) for p in CM.runtime_sources()}
    tools = os.path.join(ROOT, "tools", "jjp_emu")
    for fn in ("jjpmodes.c", "jjp_initials.c", "jjp_feed.c", "jjp_rules.c", "jjp_photos.c", "room_lights.h", "vm_engine.c",
               "jjp_mode.h", "buildmods.sh"):
        assert fn in names
    for p in CM.runtime_sources():
        with open(p, encoding="utf-8", errors="replace") as f:
            for inc in re.findall(r'^\s*#\s*include\s+"([^"]+)"', f.read(), flags=re.M):
                if any(os.path.isfile(os.path.join(d, inc)) for d in (os.path.dirname(p), tools, ENGINE)):
                    assert os.path.basename(inc) in names, "%s includes %s" % (p, inc)
